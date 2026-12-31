//! #523 — `matlab_compat` analysis mode (FRAKTAL / MATLAB parity) and the
//! guarantee that the `native` mode is unchanged.
//!
//! Every MATLAB value pinned here was computed from the text of
//! `matlab_reference/fraktal/*.m` with the hand transcription of the #523
//! Phase 0 diagnostic (`examples/diagnostics/fraktal_matlab_parity_phase0.rs`,
//! module `m`), not from the engine. There is no MATLAB/Octave available.

use aglogen_engine::fractal::fraktal::matlab_compat::{
    analyze_granulated_2012_with_mode, analyze_voxel_2018_with_mode,
    apply_3d_correction_granulated_matlab, buscafractal2012_matlab, correct_rg_granulated_matlab,
    dimfrac2012_granulated_matlab, matlab_m_exponent, matlab_segment, Granulado,
    FALLO_DF_OUT_OF_RANGE, FALLO_NONE, FALLO_NO_CONVERGENCE, FALLO_NPO_BELOW_LIMIT,
    FALLO_RG_NOT_POSITIVE, NPO_START, WARN_FACTOR_ABOVE_TWO, WARN_NEGATIVE_COEFFICIENT,
    WARN_VOXEL_CORRECTION,
};
use aglogen_engine::fractal::fraktal::result::FraktalStatus;
use aglogen_engine::fractal::fraktal::{
    analyze_granulated_2012, analyze_voxel_2018, AnalysisMode, Granulated2012Params,
    Voxel2018Params,
};
use aglogen_engine::fractal::fraktal::{AnalysisQuality, FraktalResult};
use ndarray::Array2;

const BG: u8 = 255;
const FACE: u8 = 76;

/// Deterministic cluster of `n` touching disks of radius `r_px` (LCG random
/// walk), drawn as FACE on a white background, centred in a `size` image.
fn cluster_image(size: usize, n: usize, r_px: f64, seed: u64) -> Array2<u8> {
    let mut state = seed;
    let mut next = || {
        state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        ((state >> 11) as f64) / ((1u64 << 53) as f64)
    };
    let mut centers: Vec<(f64, f64)> = vec![(0.0, 0.0)];
    while centers.len() < n {
        let k = (next() * centers.len() as f64) as usize;
        let a = next() * std::f64::consts::TAU;
        let (cx, cy) = centers[k];
        let cand = (cx + 1.9 * r_px * a.cos(), cy + 1.9 * r_px * a.sin());
        let clear = centers
            .iter()
            .all(|&(x, y)| ((x - cand.0).powi(2) + (y - cand.1).powi(2)).sqrt() >= 1.5 * r_px);
        if clear {
            centers.push(cand);
        }
    }
    let mx = centers.iter().map(|c| c.0).sum::<f64>() / n as f64;
    let my = centers.iter().map(|c| c.1).sum::<f64>() / n as f64;
    let h = size as f64 / 2.0;
    let mut img = Array2::<u8>::from_elem((size, size), BG);
    for &(x, y) in &centers {
        let (pc, pr) = (x - mx + h, y - my + h);
        for row in 0..size {
            for col in 0..size {
                let d = ((col as f64 + 0.5 - pc).powi(2) + (row as f64 + 0.5 - pr).powi(2)).sqrt();
                if d <= r_px {
                    img[[row, col]] = FACE;
                }
            }
        }
    }
    img
}

/// 40 disks of 6 px radius; with npix = 48 px/100 nm a disk is 25 nm wide.
fn fixture() -> (Array2<u8>, Granulated2012Params) {
    let img = cluster_image(256, 40, 6.0, 523);
    let params = Granulated2012Params {
        npix: 48.0,
        dpo: 25.0,
        delta: 1.1,
        correction_3d: true,
        pixel_min: 10,
        pixel_max: 240,
        npo_limit: 5,
        escala: 100.0,
        auto_threshold: true,
    };
    (img, params)
}

// ---------------------------------------------------------------------------
// §0 rule 1: the native mode does not change. These bits were captured from
// `analyze_granulated_2012` at db88052, before any #523 engine change.
// ---------------------------------------------------------------------------

#[test]
fn native_output_is_unchanged_for_a_fixed_input() {
    let (img, params) = fixture();
    let r = analyze_granulated_2012(img.view(), &params);
    assert_native_pins(&r);
}

fn assert_native_pins(r: &FraktalResult) {
    assert_eq!(r.status, FraktalStatus::Success);
    assert_eq!(r.rg.to_bits(), 0x4055dea246d3d457);
    assert_eq!(r.rg2d.to_bits(), 0x4051db43f354ec60);
    assert_eq!(r.ap.to_bits(), 0x40d2a30ce38e38e5);
    assert_eq!(r.df.to_bits(), 0x3ffaee399999999e);
    assert_eq!(r.kf.to_bits(), 0x4000fbe73228f098);
    assert_eq!(r.zf.to_bits(), 0x3ff170a462992e44);
    assert_eq!(r.jf.map(f64::to_bits), Some(0x4000d25954ed6a51));
    assert_eq!(r.volume.to_bits(), 0x411bacb5949adc52);
    assert_eq!(r.mass.to_bits(), 0x3fead7b12226a7d4);
    assert_eq!(r.surface_area.to_bits(), 0x40f85600dfa6f084);
    assert_eq!((r.npo, r.npo_visual), (56, 39));
    assert_eq!(r.dpo_estimated.to_bits(), 0x4038d03f03f03f06);
    assert_eq!(r.bisection_iterations, Some(13));
    assert_eq!(
        r.bisection_residual.map(f64::to_bits),
        Some(4556855703777968128)
    );
    assert_eq!(r.quality, AnalysisQuality::Converged);
}

#[test]
fn native_mode_through_the_mode_entry_point_is_the_same_analysis() {
    let (img, params) = fixture();
    let r = analyze_granulated_2012_with_mode(img.view(), &params, AnalysisMode::Native);
    assert_native_pins(&r);
    assert_eq!(r.analysis_mode, AnalysisMode::Native);
    assert_eq!(r.matlab_fallo, None);
    assert!(r.warnings.is_empty());

    let vp = Voxel2018Params {
        npix: 48.0,
        ..Voxel2018Params::default()
    };
    let a = analyze_voxel_2018(img.view(), &vp);
    let b = analyze_voxel_2018_with_mode(img.view(), &vp, AnalysisMode::Native);
    assert_eq!(a.status, b.status);
    assert_eq!(a.df.to_bits(), b.df.to_bits());
    assert_eq!(a.kf.to_bits(), b.kf.to_bits());
    assert_eq!(a.npo, b.npo);
    assert_eq!(b.analysis_mode, AnalysisMode::Native);
}

// ---------------------------------------------------------------------------
// §2.1 selector
// ---------------------------------------------------------------------------

#[test]
fn analysis_mode_defaults_to_native_and_has_stable_tags() {
    assert_eq!(AnalysisMode::default(), AnalysisMode::Native);
    assert_eq!(FraktalResult::default().analysis_mode, AnalysisMode::Native);
    assert_eq!(AnalysisMode::Native.as_str(), "native");
    assert_eq!(AnalysisMode::MatlabCompat.as_str(), "matlab_compat");
    assert_eq!(AnalysisMode::parse("native"), Some(AnalysisMode::Native));
    assert_eq!(
        AnalysisMode::parse("matlab_compat"),
        Some(AnalysisMode::MatlabCompat)
    );
    assert_eq!(AnalysisMode::parse("matlab"), None);
}

// ---------------------------------------------------------------------------
// §6.2 Rg correction, granulated: dimfrac2012.m:40, all digits
// ---------------------------------------------------------------------------

#[test]
fn granulated_rg_correction_matches_dimfrac2012_line_40() {
    for (rg2d, delta, expected) in [
        (50.0, 1.0, 52.04193575282013),
        (121.0, 1.0, 148.1552287140776),
        (200.0, 1.0, 318.26976339800893),
        (100.0, 1.05, 129.94399400364836),
        (100.0, 1.10, 120.28088418064381),
        (50.0, 1.15, 33.44317366162419),
        (100.0, 1.15, -121.23782505402448),
    ] {
        let got = apply_3d_correction_granulated_matlab(rg2d, delta);
        assert!(
            (got - expected).abs() < 1e-9,
            "Rg2D={rg2d} delta={delta}: {got} vs {expected}"
        );
    }
}

#[test]
fn negative_corrected_rg_is_a_controlled_failure_without_df_search() {
    let r = dimfrac2012_granulated_matlab(100.0, 10_000.0, 25.0, 1.15, true);
    assert_eq!(r.fallo, FALLO_RG_NOT_POSITIVE);
    assert_eq!(r.calls, 0, "no buscafractal2012 call when Rg <= 0");
    assert_eq!((r.df, r.kf, r.npo), (0.0, 0.0, 0.0));
}

// ---------------------------------------------------------------------------
// §6.3 m table: dimfrac2012.m:38-62, the six branches
// ---------------------------------------------------------------------------

#[test]
fn m_table_has_the_six_branches_of_dimfrac2012() {
    for delta in [1.0, 1.1, 1.15] {
        let si_si = 1.86 - 1.3 * (delta - 1.0); // :39
        assert_eq!(matlab_m_exponent(true, Granulado::Si, delta), si_si);
        assert_eq!(matlab_m_exponent(true, Granulado::SiVoxel, delta), 1.0); // :43
        assert_eq!(matlab_m_exponent(true, Granulado::No, delta), 1.0); // :47
        assert_eq!(matlab_m_exponent(false, Granulado::SiVoxel, delta), 1.0); // :51
        assert_eq!(matlab_m_exponent(false, Granulado::No, delta), 1.0); // :55
        assert_eq!(matlab_m_exponent(false, Granulado::Si, delta), 1.95); // :59
    }
}

// ---------------------------------------------------------------------------
// §6.4 segmentation: roicolor(img,0,240) pre-mask, then roicolor(i2d,10,240)
// ---------------------------------------------------------------------------

#[test]
fn fixed_segmentation_matches_roicolor() {
    let img = Array2::from_shape_vec((1, 6), vec![0u8, 9, 10, 240, 241, 255]).unwrap();
    let mask = matlab_segment(img.view());
    assert_eq!(
        mask.iter().copied().collect::<Vec<_>>(),
        vec![false, false, true, true, false, false]
    );
}

// ---------------------------------------------------------------------------
// §2.6 warnings
// ---------------------------------------------------------------------------

#[test]
fn warning_negative_coefficient_above_delta_1_112089() {
    // The coefficient 2.165-19.315(δ-1) is zero at δ = 1.112089 (Phase 0 A2).
    let below = correct_rg_granulated_matlab(50.0, 1.112, true);
    assert!(!below
        .warnings
        .iter()
        .any(|w| w == WARN_NEGATIVE_COEFFICIENT));
    let above = correct_rg_granulated_matlab(50.0, 1.1121, true);
    assert!(above
        .warnings
        .iter()
        .any(|w| w == WARN_NEGATIVE_COEFFICIENT));
    assert_eq!(
        WARN_NEGATIVE_COEFFICIENT,
        "el coeficiente de la corrección de Rg es negativo"
    );
    // Without the correction there is no coefficient and no warning.
    let off = correct_rg_granulated_matlab(50.0, 1.15, false);
    assert!(off.warnings.is_empty());
    assert_eq!(off.rg, 50.0);
}

#[test]
fn warning_correction_factor_above_two() {
    // δ = 1: factor > 2 from Rg2D = 262.64 nm (Phase 0 A2).
    let at_250 = correct_rg_granulated_matlab(250.0, 1.0, true);
    assert!(at_250.warnings.is_empty(), "{:?}", at_250.warnings);
    let at_270 = correct_rg_granulated_matlab(270.0, 1.0, true);
    assert!(at_270.factor > 2.0);
    assert_eq!(at_270.warnings, vec![WARN_FACTOR_ABOVE_TWO.to_string()]);
    assert_eq!(
        WARN_FACTOR_ABOVE_TWO,
        "fuera del intervalo en que la corrección empírica es fiable"
    );
}

#[test]
fn voxel_model_is_rejected_in_matlab_compat() {
    let (img, _) = fixture();
    let vp = Voxel2018Params {
        npix: 48.0,
        correction_3d: true,
        ..Voxel2018Params::default()
    };
    let r = analyze_voxel_2018_with_mode(img.view(), &vp, AnalysisMode::MatlabCompat);
    assert!(
        matches!(&r.status, FraktalStatus::Error(m) if m.contains("matlab_compat") && m.contains("voxel")),
        "{:?}",
        r.status
    );
    assert_eq!(r.analysis_mode, AnalysisMode::MatlabCompat);
    assert_eq!(r.warnings, vec![WARN_VOXEL_CORRECTION.to_string()]);
    assert_eq!(
        WARN_VOXEL_CORRECTION,
        "FRAKTAL declara esta corrección no implementada para vóxeles"
    );
}

// ---------------------------------------------------------------------------
// D14 failure texts and the single start (dimfrac2012.m:66-82, :100-182)
// ---------------------------------------------------------------------------

#[test]
fn success_text_and_single_start_at_npo_1e6() {
    // Phase 0 case c00_n10_df1.5 (az 0, el 0), δ = 1.10, correction off.
    let r = dimfrac2012_granulated_matlab(42.225895, 3825.238537, 25.0, 1.10, false);
    assert_eq!(r.fallo, FALLO_NONE);
    assert_eq!(FALLO_NONE, "-");
    assert_eq!(NPO_START, 1e6);
    // The transcription started at npo = 50 ends at Df 1.2799987792968754:
    // these pins only hold for the single start at 1e6.
    assert!((r.df - 1.2799865722656252).abs() < 1e-9, "df={}", r.df);
    assert!((r.kf - 1.9807439234136213).abs() < 1e-9, "kf={}", r.kf);
    assert!((r.npo - 9.408434418084589).abs() < 1e-7, "npo={}", r.npo);
    assert_eq!(r.calls, 5);
}

#[test]
fn failure_text_df_fuera_rango() {
    // δ = 1.10 with the correction: factor ≥ 2.19, no bracket, fminbnd lands
    // outside (1.001, 2.999) -> dfc = 0 (buscafractal2012.m:88-96).
    let r = dimfrac2012_granulated_matlab(212.780479, 27140.9738, 25.0, 1.10, true);
    assert_eq!(r.fallo, FALLO_DF_OUT_OF_RANGE);
    assert_eq!(FALLO_DF_OUT_OF_RANGE, "Df fuera rango");
    assert_eq!(r.calls, 1);
    let r = dimfrac2012_granulated_matlab(72.368894, 15920.986637, 25.0, 1.15, true);
    assert_eq!(r.fallo, FALLO_DF_OUT_OF_RANGE);
}

#[test]
fn failure_text_no_hay_convergencia_from_the_swapped_fallback() {
    // buscafractal2012.m:92 swaps Azp/Bzp: an interior fminbnd point leaves
    // fun_aprox != 0, so dimfrac2012.m:100 reports «No hay convergencia».
    let r = dimfrac2012_granulated_matlab(65.556172, 9294.921926, 25.0, 1.15, true);
    assert_eq!(r.fallo, FALLO_NO_CONVERGENCE);
    assert_eq!(FALLO_NO_CONVERGENCE, "No hay convergencia");
    assert_eq!((r.df, r.kf), (0.0, 0.0));
}

#[test]
fn failure_text_npo_below_5_compares_unrounded() {
    let r = dimfrac2012_granulated_matlab(14.0, 1000.0, 25.0, 1.10, false);
    assert_eq!(r.fallo, FALLO_NPO_BELOW_LIMIT);
    assert_eq!(FALLO_NPO_BELOW_LIMIT, "npo<5");
    // npo2012 stays 0 (dimfrac2012.m:64); npo2 is kept as a diagnostic.
    assert_eq!(r.npo, 0.0);
    assert!(
        (r.npo_last - 2.3017571091017466).abs() < 1e-7,
        "npo2={}",
        r.npo_last
    );
    // npo2 = 4.69 rounds to 5, but dimfrac2012.m:102 compares npo2>=5 unrounded.
    let r = dimfrac2012_granulated_matlab(19.0, 1850.0, 25.0, 1.10, false);
    assert_eq!(r.fallo, FALLO_NPO_BELOW_LIMIT);
    assert!(
        (r.npo_last - 4.692237177241536).abs() < 1e-7,
        "npo2={}",
        r.npo_last
    );
}

// ---------------------------------------------------------------------------
// Image entry point in matlab_compat
// ---------------------------------------------------------------------------

#[test]
fn matlab_compat_image_analysis_reports_mode_m_rg2d_and_rounded_npo() {
    let (img, _) = fixture();
    let params = Granulated2012Params::matlab_compat(48.0, 25.0, 1.1, false);
    assert!(!params.auto_threshold);
    assert_eq!(
        (params.pixel_min, params.pixel_max, params.npo_limit),
        (10, 240, 5)
    );
    let r = analyze_granulated_2012_with_mode(img.view(), &params, AnalysisMode::MatlabCompat);
    assert_eq!(r.status, FraktalStatus::Success, "{:?}", r.status);
    assert_eq!(r.analysis_mode, AnalysisMode::MatlabCompat);
    assert_eq!(r.matlab_fallo.as_deref(), Some(FALLO_NONE));
    assert_eq!(r.m_exponent, Some(1.95));
    assert!(r.rg2d > 0.0 && r.rg == r.rg2d);
    let core = dimfrac2012_granulated_matlab(r.rg2d, r.ap, 25.0, 1.1, false);
    assert_eq!(r.df, core.df);
    assert_eq!(r.npo, core.npo.round() as u64);
    assert!(r.jf.is_some() && r.volume > 0.0 && r.mass > 0.0 && r.surface_area > 0.0);
}

#[test]
fn matlab_compat_rg_not_positive_fails_before_the_search() {
    // 5 nm/px: Rg2D well above 74.84 nm, so δ = 1.15 makes Rg3D negative.
    let (img, _) = fixture();
    let params = Granulated2012Params::matlab_compat(20.0, 60.0, 1.15, true);
    let r = analyze_granulated_2012_with_mode(img.view(), &params, AnalysisMode::MatlabCompat);
    assert!(r.rg2d > 74.84, "rg2d={}", r.rg2d);
    assert!(
        matches!(r.status, FraktalStatus::Error(_)),
        "{:?}",
        r.status
    );
    assert_eq!(r.matlab_fallo.as_deref(), Some(FALLO_RG_NOT_POSITIVE));
    assert_eq!(r.bisection_iterations, None);
    assert!(r.warnings.iter().any(|w| w == WARN_NEGATIVE_COEFFICIENT));
}

#[test]
fn matlab_compat_rejects_options_it_does_not_honour() {
    let (img, _) = fixture();
    let ok = Granulated2012Params::matlab_compat(48.0, 25.0, 1.1, false);
    for (label, p) in [
        (
            "auto_threshold",
            Granulated2012Params {
                auto_threshold: true,
                ..ok.clone()
            },
        ),
        (
            "pixel_min",
            Granulated2012Params {
                pixel_min: 20,
                ..ok.clone()
            },
        ),
        (
            "pixel_max",
            Granulated2012Params {
                pixel_max: 200,
                ..ok.clone()
            },
        ),
        (
            "npo_limit",
            Granulated2012Params {
                npo_limit: 3,
                ..ok.clone()
            },
        ),
        (
            "delta",
            Granulated2012Params {
                delta: 0.99,
                ..ok.clone()
            },
        ),
        (
            "delta",
            Granulated2012Params {
                delta: 1.16,
                ..ok.clone()
            },
        ),
    ] {
        let r = analyze_granulated_2012_with_mode(img.view(), &p, AnalysisMode::MatlabCompat);
        assert!(
            matches!(&r.status, FraktalStatus::Error(m) if m.contains(label)),
            "{label}: {:?}",
            r.status
        );
        assert_eq!(r.analysis_mode, AnalysisMode::MatlabCompat);
    }
    // 2/sqrt(3) is MATLAB's real upper bound (salida_build.m:1709).
    let edge = Granulated2012Params {
        delta: 2.0 / 3f64.sqrt(),
        ..ok
    };
    let r = analyze_granulated_2012_with_mode(img.view(), &edge, AnalysisMode::MatlabCompat);
    assert!(
        !matches!(&r.status, FraktalStatus::Error(m) if m.contains("delta")),
        "{:?}",
        r.status
    );
}

// ---------------------------------------------------------------------------
// §6.7 (S10: tolerance 1e-4) native vs matlab_compat, correction off, fixed
// segmentation, same δ, fixed dpo
// ---------------------------------------------------------------------------

#[test]
fn both_modes_agree_within_1e_4_with_correction_off() {
    let (img, _) = fixture();
    let m = Granulated2012Params::matlab_compat(48.0, 25.0, 1.1, false);
    let native = analyze_granulated_2012_with_mode(img.view(), &m.clone(), AnalysisMode::Native);
    let compat = analyze_granulated_2012_with_mode(img.view(), &m, AnalysisMode::MatlabCompat);
    assert_eq!(native.status, FraktalStatus::Success);
    assert_eq!(compat.status, FraktalStatus::Success);
    assert!(
        (native.df - compat.df).abs() < 1e-4,
        "{} vs {}",
        native.df,
        compat.df
    );
    assert!(
        (native.kf - compat.kf).abs() < 1e-4,
        "{} vs {}",
        native.kf,
        compat.kf
    );
}
#[test]
fn fallback_fun_aprox_uses_the_swapped_zpc_of_line_92() {
    // First call of the «No hay convergencia» case above: no sign change,
    // fminbnd lands inside (1.001, 2.999).
    let (delta, dpo, npo, ap) = (1.15, 25.0, NPO_START, 9294.921926);
    let dp = 2.0 * apply_3d_correction_granulated_matlab(65.556172, delta);
    let m = 1.86 - 1.3 * (delta - 1.0);
    let b = buscafractal2012_matlab(dp, dpo, npo, ap, m, delta);
    assert!(!b.bracket_found && b.df > 1.001 && b.df < 2.999, "{b:?}");

    // buscafractal2012.m:90-93, by hand, from the returned dfc and kfc.
    let (dfc, kfc) = (b.df, b.kf);
    let jfc = 2.0
        + 1.5 * (delta - 1.0) * (dfc - 1.0)
        + (1.85 + 0.0191 * kfc.powf(3.609) + 1.45 * npo.powf(-0.3901))
            * 1e-8
            * dfc.powf(17.0 + 6.2 * (delta - 1.0));
    let ac = (1.0 / delta).acos();
    let apoc = 0.25 * dpo * dpo * (std::f64::consts::PI - jfc * ac + jfc / delta * ac.sin());
    let azp = npo.ln() / (0.8488 * npo + 0.1512).ln();
    let bzp = 1.5 / (1.0 + 0.3005 / npo.ln());
    let swapped = (bzp - 1.0) + (azp + 1.0 - bzp).powf(((dfc - 1.0) / 2.0).powf(m)); // :92
    let unswapped = (azp - 1.0) + (bzp + 1.0 - azp).powf(((dfc - 1.0) / 2.0).powf(m)); // :85
    let lhs = kfc * (dp / dpo).powf(dfc);
    let expected = lhs - (ap / apoc).powf(swapped);
    assert!(
        (b.fun_aprox - expected).abs() < 1e-9 * expected.abs(),
        "{} vs {expected}",
        b.fun_aprox
    );
    let unswapped_value = lhs - (ap / apoc).powf(unswapped);
    assert!(
        (b.fun_aprox - unswapped_value).abs() > 1.0,
        "the swap must be observable"
    );
    assert!(
        (b.npodf - lhs).abs() < 1e-12 * lhs,
        "npodf = kfc*(dp/dpo)^dfc (:100)"
    );
}
