//! #523: the `matlab_compat` analysis mode — FRAKTAL (MATLAB) as written.
//!
//! Additive only. `analyze_granulated_2012` and `analyze_voxel_2018` are the
//! `Native` mode and do not change; the entry points here branch on
//! [`AnalysisMode`] and only the `MatlabCompat` branch is new.
//!
//! Every formula cites the line of `matlab_reference/fraktal/*.m` it
//! transcribes. Where MATLAB is wrong it is reproduced, not fixed (the
//! swapped fallback at `buscafractal2012.m:92`, decision S10 of #523).
//!
//! Scope (#523 S9): the granulated 2012 model only. The voxel model is
//! rejected in `MatlabCompat`, because FRAKTAL's voxel -> npo step
//! (`dimfrac2012.m:119-173`) is not ported.

use std::time::Instant;

use ndarray::{Array2, ArrayView2, Zip};

use super::bisection::BisectionSolver;
use super::granulated_2012::{
    analyze_granulated_2012, calculate_apo, calculate_jf, calculate_kf,
    calculate_prefactor_coefficients, calculate_zp_granulated, classify_quality, SOOT_DENSITY,
};
use super::image_processing::{calculate_geometry, color_segment, estimate_particles_and_dpo};
use super::params::{AnalysisMode, Granulated2012Params, Voxel2018Params};
use super::result::{AnalysisQuality, FailureReason, FraktalResult, FraktalStatus};
use super::voxel_2018::analyze_voxel_2018;

/// `fallo='-'`: no failure (`dimfrac2012.m:11`).
pub const FALLO_NONE: &str = "-";
/// `dimfrac2012.m:75` and `:81`.
pub const FALLO_DF_OUT_OF_RANGE: &str = "Df fuera rango";
/// `dimfrac2012.m:101`.
pub const FALLO_NO_CONVERGENCE: &str = "No hay convergencia";
/// `dimfrac2012.m:181`.
pub const FALLO_NPO_BELOW_LIMIT: &str = "npo<5";
/// Not a MATLAB text: the port's own reason for a corrected Rg <= 0 (#523
/// §2.6). MATLAB itself would carry a complex Rg into the search.
pub const FALLO_RG_NOT_POSITIVE: &str = "Rg<=0";

/// #523 §2.6: δ above 1 + 2.165/19.315 ≈ 1.112089 with the correction.
pub const WARN_NEGATIVE_COEFFICIENT: &str = "el coeficiente de la corrección de Rg es negativo";
/// #523 §2.6: correction on the voxel model.
pub const WARN_VOXEL_CORRECTION: &str =
    "FRAKTAL declara esta corrección no implementada para vóxeles";
/// #523 §2.6: correction factor Rg3D / Rg2D above 2.
pub const WARN_FACTOR_ABOVE_TWO: &str =
    "fuera del intervalo en que la corrección empírica es fiable";

/// Single start of the outer loop (`dimfrac2012.m:68`).
pub const NPO_START: f64 = 1_000_000.0;
/// Outer-loop stop on |ΔDf| (`incr=0.0001`, `dimfrac2012.m:12`).
pub const OUTER_INCR: f64 = 0.0001;
/// Outer loop runs while `contaux<50` (`dimfrac2012.m:71`).
pub const OUTER_MAX_CONTAUX: usize = 50;
/// `npolim=5`, compared unrounded (`dimfrac2012.m:10`, `:102`, `:180`).
pub const NPO_LIMIT: f64 = 5.0;
/// `filmin=10` (`dimfrac2012.m:9`).
pub const PIXEL_MIN: u8 = 10;
/// `filmax=240` (`dimfrac2012.m:8`).
pub const PIXEL_MAX: u8 = 240;

/// MATLAB's real δ bound, `delta>(2/sqrt(3))` (`salida_build.m:1709`); its
/// message says 1.15.
pub fn delta_max() -> f64 {
    2.0 / 3f64.sqrt()
}

/// `dimfrac2012.m:40` — granulated Rg correction, δ-dependent. Reproduced
/// as is: it goes negative for δ > 1.112089 at large Rg2D (#523 §1).
pub fn apply_3d_correction_granulated_matlab(rg_2d: f64, delta: f64) -> f64 {
    rg_2d + ((2.165 - 19.315 * (delta - 1.0)) * 1e-5) * rg_2d.powf(2.928 + 5.414 * (delta - 1.0))
}

/// FRAKTAL's `Granulado` setting (`dimfrac2012.m:35`).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Granulado {
    /// `'Si'`: granulated.
    Si,
    /// `'Si_voxel'`: granulated, voxel conversion.
    SiVoxel,
    /// `'No'`: not granulated.
    No,
}

/// `dimfrac2012.m:38-62` — the `m` exponent table, all six branches.
pub fn matlab_m_exponent(correccion: bool, granulado: Granulado, delta: f64) -> f64 {
    match (correccion, granulado) {
        (true, Granulado::Si) => 1.86 - 1.3 * (delta - 1.0), // :38-39
        (true, Granulado::SiVoxel) => 1.0,                   // :42-43
        (true, Granulado::No) => 1.0,                        // :46-47
        (false, Granulado::SiVoxel) => 1.0,                  // :50-51
        (false, Granulado::No) => 1.0,                       // :54-55
        (false, Granulado::Si) => 1.95,                      // :58-59 (else)
    }
}

/// FRAKTAL's fixed segmentation: the pre-mask
/// `i2d=uint8(double(img).*double(roicolor(img,0,240)))`
/// (`GeneralExe2012individual.m:32`, `GeneralExe2012grupo.m:32`), then
/// `roicolor(i2d,filmin,filmax)` (`dimfrac2012.m:14`). No Otsu.
pub fn matlab_segment(image: ArrayView2<u8>) -> Array2<bool> {
    let pre = color_segment(image, 0, PIXEL_MAX);
    let mut i2d = Array2::<u8>::zeros(image.raw_dim());
    Zip::from(&mut i2d)
        .and(&image)
        .and(&pre)
        .for_each(|out, &v, &keep| *out = if keep { v } else { 0 });
    color_segment(i2d.view(), PIXEL_MIN, PIXEL_MAX)
}

/// Rg after FRAKTAL's correction choice, with the §2.6 warnings.
#[derive(Debug, Clone, PartialEq)]
pub struct RgCorrection {
    /// Rg used by the search (nm).
    pub rg: f64,
    /// rg / rg2d (1.0 without the correction).
    pub factor: f64,
    /// §2.6 warnings raised by this correction.
    pub warnings: Vec<String>,
}

/// Granulated Rg: `dimfrac2012.m:40` with the correction, `:60` without.
pub fn correct_rg_granulated_matlab(rg2d: f64, delta: f64, correction_3d: bool) -> RgCorrection {
    if !correction_3d {
        return RgCorrection {
            rg: rg2d,
            factor: 1.0,
            warnings: Vec::new(),
        };
    }
    let rg = apply_3d_correction_granulated_matlab(rg2d, delta);
    let factor = rg / rg2d;
    let mut warnings = Vec::new();
    // The coefficient of :40 itself, so the warning never fires while it is
    // still positive (δ in (1.112, 1.112089]).
    if 2.165 - 19.315 * (delta - 1.0) < 0.0 {
        warnings.push(WARN_NEGATIVE_COEFFICIENT.to_string());
    }
    if factor > 2.0 {
        warnings.push(WARN_FACTOR_ABOVE_TWO.to_string());
    }
    RgCorrection {
        rg,
        factor,
        warnings,
    }
}

/// Outcome of `dimfrac2012.m` for `granulado='Si'`.
#[derive(Debug, Clone, PartialEq)]
pub struct MatlabDimfrac {
    /// FRAKTAL's failure text (one of the `FALLO_*` constants).
    pub fallo: &'static str,
    /// Rg used by the search (nm), corrected or not.
    pub rg: f64,
    /// Exponent `m` (`dimfrac2012.m:38-62`).
    pub m: f64,
    /// `Df2012` (0 unless `fallo == "-"`, `:64`, `:103`).
    pub df: f64,
    /// `kf2012` (0 unless `fallo == "-"`).
    pub kf: f64,
    /// `npo2012 = npo2`, unrounded (0 unless `fallo == "-"`, `:113`).
    pub npo: f64,
    /// `df2` of the last `buscafractal2012` call (diagnostic).
    pub df_last: f64,
    /// `npo2` of the last call (diagnostic; carries the value behind `npo<5`).
    pub npo_last: f64,
    /// Number of `buscafractal2012` calls (0 when the search did not run).
    pub calls: usize,
    /// Bisection iterations of the last call.
    pub last_iterations: usize,
    /// |f| at the last call's point (unswapped objective, `:49`).
    pub last_residual: f64,
    /// Whether the last call found a sign change (else fminbnd ran).
    pub last_bracket_found: bool,
    /// `fun_aprox` of the last call.
    pub last_fun_aprox: f64,
    /// §2.6 warnings.
    pub warnings: Vec<String>,
}

/// Outputs of one `buscafractal2012` call
/// (`[dfractal,npodf,kf,fun_aprox]`, `buscafractal2012.m:1`) plus the
/// solver's diagnostics.
#[derive(Debug, Clone, PartialEq)]
pub struct Buscafractal2012 {
    /// `dfractal` (0 when no root and fminbnd lands outside (1.001, 2.999)).
    pub df: f64,
    /// `npodf = kfc*(dp/dpo)^dfc` (`:100`).
    pub npodf: f64,
    /// `kf` at `df`.
    pub kf: f64,
    /// `fun_aprox`: 0 after a bracketed root; after an interior fminbnd
    /// point, the objective with the swapped `zpc` of `:92`.
    pub fun_aprox: f64,
    /// Bisection (or golden-section) iterations.
    pub iterations: usize,
    /// |f| at `df` with the unswapped objective (`:49`).
    pub residual: f64,
    /// Whether the sweep found a sign change (else fminbnd ran).
    pub bracket_found: bool,
}

/// `buscafractal2012.m` (whole file).
///
/// The sweep `dfmat=1:0.05:3` (`:6`, `:43-78`), the bisection to `incr=1e-5`
/// (`:5`, `:58-72`) and the `fminbnd(fun,1,3)` stand-in (`:80-88`) are the
/// engine's `BisectionSolver`, the same full sweep from Df 1.0 that `Native`
/// uses (#523 S9: MATLAB has no pre-cut). fminbnd itself is replaced by the
/// solver's golden section; only where it lands matters (`:88`).
pub fn buscafractal2012_matlab(
    dp: f64,
    dpo: f64,
    npo: f64,
    ap: f64,
    m: f64,
    delta: f64,
) -> Buscafractal2012 {
    let (akf, bkf, ckf) = calculate_prefactor_coefficients(npo, delta); // :11-34
    let objective = |df: f64| {
        let kf = calculate_kf(df, akf, bkf, ckf); // :45
        let jf = calculate_jf(df, kf, npo, delta); // :46, kf as is (Native clamps |kf|)
        let apo = calculate_apo(dpo, jf, delta); // :47
        let zp = calculate_zp_granulated(npo, df, m); // :41, :48
        (kf * (dp / dpo).powf(df) - (ap / apo).powf(zp), kf) // :49
    };
    let r = BisectionSolver::default().solve(objective, 1.0, 3.0);
    let mut out = Buscafractal2012 {
        df: r.df,
        npodf: 0.0,
        kf: r.kf,
        fun_aprox: 0.0, // :5
        iterations: r.iterations,
        residual: r.function_value.abs(),
        bracket_found: r.bracket_found,
    };
    if r.df == 0.0 {
        // :94-95 (fminbnd outside (1.001, 2.999)): dfc = 0, kfc = 0, so
        // npodf = 0*(dp/dpo)^0 = 0 (:100).
        out.kf = 0.0;
        return out;
    }
    if !r.bracket_found {
        // :89-93 — fminbnd landed inside (1.001, 2.999). Line :92 computes
        // zpc with Azp and Bzp SWAPPED relative to :48 / :85. Reproduced as
        // is (#523 S10): fun_aprox is then != 0 and dimfrac2012.m:100
        // reports «No hay convergencia». A MATLAB bug, kept for parity.
        let dfc = r.df;
        let kfc = calculate_kf(dfc, akf, bkf, ckf); // :89
        let jfc = calculate_jf(dfc, kfc, npo, delta); // :90
        let apoc = calculate_apo(dpo, jfc, delta); // :91
        let azp = npo.ln() / (0.8488 * npo + 0.1512).ln(); // :41
        let bzp = 1.5 / (1.0 + 0.3005 / npo.ln()); // :41
        let zpc = (bzp - 1.0) + (azp + 1.0 - bzp).powf(((dfc - 1.0) / 2.0).powf(m)); // :92
        out.kf = kfc;
        out.fun_aprox = kfc * (dp / dpo).powf(dfc) - (ap / apoc).powf(zpc); // :93
    }
    out.npodf = out.kf * (dp / dpo).powf(out.df); // :100
    out
}

fn record(out: &mut MatlabDimfrac, b: &Buscafractal2012) {
    out.calls += 1;
    out.df_last = b.df;
    out.npo_last = b.npodf;
    out.last_iterations = b.iterations;
    out.last_residual = b.residual;
    out.last_bracket_found = b.bracket_found;
    out.last_fun_aprox = b.fun_aprox;
}

/// `dimfrac2012.m` for `granulado='Si'`, from the measured Rg2D (nm) and Ap
/// (nm²): Rg and `m` (`:37-62`), the outer loop with its single start
/// (`:66-82`) and the failure texts (`:100-182`). A corrected Rg <= 0 ends
/// before the search (#523 §2.6).
pub fn dimfrac2012_granulated_matlab(
    rg2d: f64,
    ap: f64,
    dpo: f64,
    delta: f64,
    correction_3d: bool,
) -> MatlabDimfrac {
    let m = matlab_m_exponent(correction_3d, Granulado::Si, delta);
    let corr = correct_rg_granulated_matlab(rg2d, delta, correction_3d);
    let mut out = MatlabDimfrac {
        fallo: FALLO_NONE,
        rg: corr.rg,
        m,
        df: 0.0,
        kf: 0.0,
        npo: 0.0,
        df_last: 0.0,
        npo_last: 0.0,
        calls: 0,
        last_iterations: 0,
        last_residual: 0.0,
        last_bracket_found: false,
        last_fun_aprox: 0.0,
        warnings: corr.warnings,
    };
    if corr.rg.is_nan() || corr.rg <= 0.0 {
        out.fallo = FALLO_RG_NOT_POSITIVE;
        return out;
    }
    let dp = corr.rg * 2.0; // :41

    let mut r = buscafractal2012_matlab(dp, dpo, NPO_START, ap, m, delta); // :68
    record(&mut out, &r);
    if r.df != 0.0 {
        // :69
        let mut df1 = r.df + 0.05; // :70
        let mut contaux = 1;
        while (df1 - r.df).abs() > OUTER_INCR && contaux < OUTER_MAX_CONTAUX {
            // :71
            df1 = r.df; // :72
            let npo1 = r.npodf;
            r = buscafractal2012_matlab(dp, dpo, npo1, ap, m, delta); // :73
            record(&mut out, &r);
            if r.df == 0.0 {
                out.fallo = FALLO_DF_OUT_OF_RANGE; // :74-76
                break;
            }
            contaux += 1; // :78
        }
    } else {
        out.fallo = FALLO_DF_OUT_OF_RANGE; // :80-81
    }

    if r.fun_aprox != 0.0 {
        out.fallo = FALLO_NO_CONVERGENCE; // :100-101
    } else if r.npodf >= NPO_LIMIT {
        // :102-104, :113 (unrounded comparison)
        out.df = r.df;
        out.kf = r.kf;
        out.npo = r.npodf;
    } else if r.npodf < NPO_LIMIT && r.npodf != 0.0 {
        out.fallo = FALLO_NPO_BELOW_LIMIT; // :180-181
    }
    out
}

/// Granulated 2012 analysis in the requested mode. `Native` is exactly
/// [`analyze_granulated_2012`].
pub fn analyze_granulated_2012_with_mode(
    image: ArrayView2<u8>,
    params: &Granulated2012Params,
    mode: AnalysisMode,
) -> FraktalResult {
    match mode {
        AnalysisMode::Native => analyze_granulated_2012(image, params),
        AnalysisMode::MatlabCompat => analyze_granulated_2012_matlab(image, params),
    }
}

/// Voxel 2018 analysis in the requested mode. `Native` is exactly
/// [`analyze_voxel_2018`]; `MatlabCompat` is rejected (#523 S9).
pub fn analyze_voxel_2018_with_mode(
    image: ArrayView2<u8>,
    params: &Voxel2018Params,
    mode: AnalysisMode,
) -> FraktalResult {
    match mode {
        AnalysisMode::Native => analyze_voxel_2018(image, params),
        AnalysisMode::MatlabCompat => {
            let warnings = if params.correction_3d {
                vec![WARN_VOXEL_CORRECTION.to_string()]
            } else {
                Vec::new()
            };
            rejected(
                "matlab_compat does not support the voxel model: FRAKTAL converts voxels \
                 into npo by a bisection over J (dimfrac2012.m:119-173), which is not ported; \
                 matlab_compat covers the granulated 2012 model only"
                    .to_string(),
                "voxel_2018",
                warnings,
                Instant::now(),
            )
        }
    }
}

fn rejected(msg: String, model: &str, warnings: Vec<String>, start: Instant) -> FraktalResult {
    FraktalResult {
        status: FraktalStatus::Error(msg),
        execution_time_ms: start.elapsed().as_millis() as u64,
        model: model.to_string(),
        quality: AnalysisQuality::Failed,
        analysis_mode: AnalysisMode::MatlabCompat,
        warnings,
        ..Default::default()
    }
}

/// Options FRAKTAL fixes; a different value is refused, never ignored.
fn validate_matlab_params(p: &Granulated2012Params) -> Option<String> {
    if p.auto_threshold {
        return Some(
            "matlab_compat: auto_threshold (Otsu) must be false; FRAKTAL segments at a fixed \
             10-240 (dimfrac2012.m:8-9, :14)"
                .to_string(),
        );
    }
    if p.pixel_min != PIXEL_MIN {
        return Some(format!(
            "matlab_compat: pixel_min must be {PIXEL_MIN} (filmin, dimfrac2012.m:9), got {}",
            p.pixel_min
        ));
    }
    if p.pixel_max != PIXEL_MAX {
        return Some(format!(
            "matlab_compat: pixel_max must be {PIXEL_MAX} (filmax, dimfrac2012.m:8), got {}",
            p.pixel_max
        ));
    }
    if p.npo_limit != NPO_LIMIT as usize {
        return Some(format!(
            "matlab_compat: npo_limit must be 5 (npolim, dimfrac2012.m:10), got {}",
            p.npo_limit
        ));
    }
    if !(p.delta >= 1.0 && p.delta <= delta_max()) {
        return Some(format!(
            "matlab_compat: delta must be between 1 and 2/sqrt(3) = {:.6} (salida_build.m:1709, \
             «El valor de delta debe de estar entre 1 y 1.15»), got {}",
            delta_max(),
            p.delta
        ));
    }
    None
}

fn analyze_granulated_2012_matlab(
    image: ArrayView2<u8>,
    params: &Granulated2012Params,
) -> FraktalResult {
    let start = Instant::now();
    if let Some(msg) = validate_matlab_params(params) {
        return rejected(msg, "granulated_2012", Vec::new(), start);
    }

    let binary = matlab_segment(image);
    let Some(geometry) = calculate_geometry(binary.view(), params.npix, params.escala) else {
        return rejected(
            "No object pixels found".to_string(),
            "granulated_2012",
            Vec::new(),
            start,
        );
    };
    // dimfrac2012.m:16-32 (centroid-relative, so 0- vs 1-based indices agree).
    let rg2d = geometry.radius_of_gyration_nm;
    let ap = geometry.projected_area_nm2;
    // Not MATLAB: the visual count is kept as a diagnostic column only.
    let (npo_visual, dpo_estimated, _) =
        estimate_particles_and_dpo(binary.view(), geometry.length_per_pixel);

    let core =
        dimfrac2012_granulated_matlab(rg2d, ap, params.dpo, params.delta, params.correction_3d);
    let searched = core.calls > 0;
    let mut result = FraktalResult {
        rg: core.rg,
        rg2d,
        ap,
        npo_visual: npo_visual as u64,
        dpo_estimated,
        model: "granulated_2012".to_string(),
        bisection_iterations: searched.then_some(core.last_iterations),
        bisection_residual: searched.then_some(core.last_residual),
        df_estimate: (core.df_last != 0.0).then_some(core.df_last),
        analysis_mode: AnalysisMode::MatlabCompat,
        m_exponent: Some(core.m),
        warnings: core.warnings.clone(),
        matlab_fallo: Some(core.fallo.to_string()),
        ..Default::default()
    };
    let no_sign_change =
        (searched && !core.last_bracket_found).then_some(FailureReason::NoSignChange);

    match core.fallo {
        FALLO_RG_NOT_POSITIVE => {
            result.status = FraktalStatus::Error(format!(
                "matlab_compat: corrected Rg = {} nm <= 0 (dimfrac2012.m:40, delta = {}); \
                 the Df search was not run",
                core.rg, params.delta
            ));
            result.quality = AnalysisQuality::Failed;
        }
        FALLO_DF_OUT_OF_RANGE | FALLO_NO_CONVERGENCE => {
            result.status = if core.fallo == FALLO_DF_OUT_OF_RANGE {
                FraktalStatus::DfOutOfRange
            } else {
                FraktalStatus::NoConvergence
            };
            result.failure_reason = no_sign_change;
            result.quality = classify_quality(core.last_residual, no_sign_change);
        }
        FALLO_NPO_BELOW_LIMIT => {
            result.status = FraktalStatus::NpoTooSmall;
            result.quality = classify_quality(core.last_residual, None);
        }
        _ => {
            // fallo == "-": dimfrac2012.m:112-118 with the unrounded npo2;
            // the reported count is round(npo) (#523 §2.2).
            let (df, kf, npo, delta, dpo) = (core.df, core.kf, core.npo, params.delta, params.dpo);
            let jf = calculate_jf(df, kf, npo, delta); // :115
            let zf = calculate_zp_granulated(npo, df, core.m); // :114
            let vol = npo
                * ((1.0 / 6.0 * std::f64::consts::PI * dpo.powi(3))
                    * (1.0
                        - jf * ((4.0 * delta.powi(3) - 6.0 * delta.powi(2) + 2.0)
                            / (8.0 * delta.powi(3))))); // :116
            let asup = npo
                * ((std::f64::consts::PI * dpo.powi(2))
                    * (1.0 - jf * ((delta - 1.0) / (2.0 * delta)))); // :118
            let npo_rounded = npo.round() as u64;
            let npo_ratio = if npo_visual > 0 {
                npo_rounded as f64 / npo_visual as f64
            } else {
                0.0
            };
            result.df = df;
            result.kf = kf;
            result.npo = npo_rounded;
            result.zf = zf;
            result.jf = Some(jf);
            result.volume = vol;
            result.mass = SOOT_DENSITY * vol; // :117
            result.surface_area = asup;
            result.npo_ratio = npo_ratio;
            result.npo_aligned = (0.5..=2.0).contains(&npo_ratio);
            result.status = FraktalStatus::Success;
            result.quality = classify_quality(core.last_residual, None);
        }
    }
    result.execution_time_ms = start.elapsed().as_millis() as u64;
    result
}
