//! #523 Phase 0 — FRAKTAL (MATLAB) vs pyAgloGen3D granulated-2012 formulas.
//!
//! AGENTS.md «Lección del ciclo 3»: the numbers come before the contract locks.
//! There is no MATLAB/Octave on this machine, so every MATLAB quantity below is
//! the TEXT of `matlab_reference/fraktal/*.m` transcribed by hand (module `m`),
//! with the `.m` line cited next to each formula. Nothing here touches the
//! engine source: the engine side is called only through its public API.
//!
//! Parts:
//!   A. Closed-form formula gaps (no images): Rg correction (D4/D6), the `m`
//!      table (D5), the §2.6 warning thresholds, the §6.2 pins, npo_limit (D14).
//!   B. The pre-cut floor (S9): the engine-side pre-cut of
//!      `docs/validation/493/precut_restaurado.patch` scanned over npo × δ.
//!   C. Production evidence: `docs/validation/493/recalculo_fraktal_2012.csv`,
//!      how many converged real images sit below the pre-cut floor.
//!   D. A deterministic mini-corpus (tunable CC, the #493 corpus views, true
//!      dpo = 25 nm): engine `native` vs a hand transcription of
//!      `dimfrac2012.m` + `buscafractal2012.m`, per case. Per-case CSV written
//!      to `docs/validation/523/phase0_cases.csv`.
//!
//! Run: cd aglogen_core && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 \
//!      cargo run --release -p aglogen-engine --example fraktal_matlab_parity_phase0

use std::fmt::Write as _;
use std::path::PathBuf;

use aglogen_engine::fractal::fraktal::image_processing::{
    apply_3d_correction_granulated, apply_3d_correction_voxel, calculate_geometry,
    calculate_m_exponent, color_segment,
};
use aglogen_engine::fractal::fraktal::result::FraktalStatus;
use aglogen_engine::fractal::fraktal::{analyze_granulated_2012, Granulated2012Params};
use aglogen_engine::projection::project_to_2d_internal;
use aglogen_engine::simulation::tunable_cc::{run_tunable_cc_internal, TunableCcParams};
use ndarray::Array2;

/// Hand transcription of the FRAKTAL `.m` files (read-only reference).
mod m {
    use std::f64::consts::PI;

    /// buscafractal2012.m:104-106
    pub fn alfa(delta: f64, j: f64) -> f64 {
        1.0 - j / 2.0 + j * (3.0 * delta.powi(2) - 1.0) / (4.0 * delta.powi(3))
    }
    /// buscafractal2012.m:108-110
    pub fn beta(delta: f64, j: f64) -> f64 {
        (delta.powi(5) * (8.0 - 4.0 * j) + j * (5.0 * delta.powi(4) - 1.0)) / (8.0 * delta.powi(5))
    }
    /// buscafractal2012.m:112-114
    pub fn mu(npo: f64, h: f64) -> f64 {
        (12.0 * npo - 3.0).sqrt() - h
    }

    /// buscafractal2012.m:11-34 -> (akf, bkf, ckf) of kf(Df) = akf·Df² + bkf·Df + ckf.
    pub fn kf_coefficients(npo: f64, d: f64) -> (f64, f64, f64) {
        let a = |j: f64| alfa(d, j);
        let b = |j: f64| beta(d, j);
        let mu_ = |h: f64| mu(npo, h);
        let gamma = 5.0 / 4.0 * (1.0 - 1.0 / d).powi(2) / (2.0 - 1.0 / d);
        let g2 = gamma * gamma;
        let d2 = d * d;

        // :13-15  Akf = npo*( X / Y )^(-1/2)
        let x = 3.0 / 5.0 * ((npo - 2.0) * b(2.0) + 2.0 * (b(1.0) - 3.0 / 5.0 * a(1.0) * g2))
            + 1.0 / (3.0 * d2) * (npo - 1.0) * (npo - 2.0) * (npo - 3.0) * a(2.0)
            + 2.0 * a(1.0) * ((npo - 1.0) / d + 3.0 / 5.0 * gamma).powi(2);
        let y = (npo - 2.0) * a(2.0) + 2.0 * a(1.0);
        let akf_ = npo * (x / y).powf(-0.5);

        // :17-21
        let num = npo * ((npo - mu_(3.0)) * a(6.0) + 6.0 * a(3.0) + mu_(9.0) * a(4.0));
        let den = 3.0 / 5.0
            * ((npo - mu_(3.0)) * b(6.0)
                + 6.0 * (b(3.0) - 12.0 / 5.0 * a(3.0) * g2)
                + mu_(9.0) * (b(4.0) - 9.0 / 5.0 * a(4.0) * g2))
            + a(6.0) / (108.0 * d2) * mu_(3.0) * mu_(9.0) * (5.0 * npo - 5.0 * mu_(3.0) + 1.0)
            + 2.0 / (3.0 * d2) * a(3.0) * mu_(3.0).powi(2)
            + a(4.0) / (54.0 * d2) * 5.0 * mu_(3.0) * mu_(9.0) * mu_(21.0 / 5.0);
        let bkf_ = num / den;

        // :24
        let t = 3.0 / 20.0 * npo + 1.0 / 120.0 * (324.0 * npo * npo + 343.0 / 15.0).sqrt();
        let i_n = t.powf(1.0 / 3.0) - 7.0 / 60.0 * t.powf(-1.0 / 3.0) - 0.5;

        // :26-32  Ckf = N / ( G / H )^(3/2)  (the 3/2 is the denominator's alone, #493)
        let n = 1.0 + 10.0 / 3.0 * i_n.powi(3) + 5.0 * i_n.powi(2) + 11.0 / 3.0 * i_n;
        let g = 3.0 / 5.0
            * ((10.0 / 3.0 * i_n.powi(3) - 5.0 * i_n.powi(2) + 11.0 / 3.0 * i_n - 1.0) * b(12.0)
                + (24.0 * (i_n - 1.0)) * (b(7.0) - 27.0 / 5.0 * a(7.0) * g2)
                + 12.0 * (b(5.0) - (27.0 + 12.0 * 2f64.sqrt()) / 5.0 * a(5.0) * g2)
                + (4.0 * i_n.powi(2) - 12.0 * i_n + 8.0) * (b(9.0) - 6.0 / 5.0 * a(9.0) * g2)
                + 6.0 * (i_n - 1.0).powi(2) * (b(8.0) - 24.0 / 5.0 * a(8.0) * g2))
            + 4.0 / d2
                * (a(12.0)
                    * (7.0 / 5.0 * i_n.powi(5) - 7.0 / 2.0 * i_n.powi(4) + 4.0 * i_n.powi(3)
                        - 5.0 / 2.0 * i_n.powi(2)
                        + 3.0 / 5.0 * i_n)
                    + 12.0 * a(5.0) * i_n.powi(2)
                    + a(7.0) * (20.0 * i_n.powi(3) - 24.0 * i_n.powi(2) + 4.0 * i_n)
                    + a(9.0) * (3.0 * i_n.powi(4) - 10.0 * i_n.powi(3) + 9.0 * i_n.powi(2) - 2.0 * i_n)
                    + a(8.0) * (4.0 * i_n.powi(4) - 10.0 * i_n.powi(3) + 8.0 * i_n.powi(2) - 2.0 * i_n));
        let h = a(12.0) / 3.0 * (2.0 * i_n - 1.0) * (5.0 * i_n.powi(2) - 5.0 * i_n + 3.0)
            + (24.0 * (i_n - 1.0)) * a(7.0)
            + 12.0 * a(5.0)
            + (4.0 * i_n.powi(2) - 12.0 * i_n + 8.0) * a(9.0)
            + 6.0 * (i_n - 1.0).powi(2) * a(8.0);
        let ckf_ = n / (g / h).powf(1.5);

        // :34
        (
            akf_ / 2.0 - bkf_ + ckf_ / 2.0,
            -5.0 / 2.0 * akf_ + 4.0 * bkf_ - 3.0 / 2.0 * ckf_,
            3.0 * akf_ - 3.0 * bkf_ + ckf_,
        )
    }

    /// dimfrac2012.m:40 — granulated correction, δ-dependent.
    pub fn rg_corr_granulated(rg2d: f64, delta: f64) -> f64 {
        rg2d + ((2.165 - 19.315 * (delta - 1.0)) * 1e-5) * rg2d.powf(2.928 + 5.414 * (delta - 1.0))
    }
    /// dimfrac2012.m:44 and :48 — voxel and non-granulated correction.
    pub fn rg_corr_voxel(rg2d: f64) -> f64 {
        rg2d + (2.165e-5) * rg2d.powf(2.928)
    }
    /// dimfrac2012.m:38-62 — the m table. `granulado` is "Si", "Si_voxel" or "No".
    pub fn m_exponent(correccion: bool, granulado: &str, delta: f64) -> f64 {
        match (correccion, granulado) {
            (true, "Si") => 1.86 - 1.3 * (delta - 1.0),
            (true, "Si_voxel") | (true, "No") | (false, "Si_voxel") | (false, "No") => 1.0,
            _ => 1.95, // :58-59 else-branch == (No, Si)
        }
    }

    pub struct Busca {
        pub df: f64,
        pub npodf: f64,
        pub kf: f64,
        pub fun_aprox: f64,
        pub used_fallback: bool,
    }

    /// buscafractal2012.m, with the sweep grid starting at `df_lo`
    /// (MATLAB: 1.0, `dfmat=1:0.05:3`, :6). `df_lo > 1` is the engine-side
    /// pre-cut variant (S9), not MATLAB text.
    pub fn buscafractal2012(dp: f64, dpo: f64, npo: f64, ap: f64, m_: f64, delta: f64, df_lo: f64) -> Busca {
        let incr = 0.00001; // :5
        let (akf, bkf, ckf) = kf_coefficients(npo, delta);
        let (ja, jb, jc, jd, ea, eb, ec, ed) = (1.85, 0.0191, 1.45, 1.5, 17.0, 3.609, -0.3901, 6.2); // :37
        let azp = npo.ln() / (0.8488 * npo + 0.1512).ln(); // :41
        let bzp = 1.5 / (1.0 + 0.3005 / npo.ln());
        let kf = |df: f64| akf * df * df + bkf * df + ckf;
        let jf = |df: f64| {
            let k = kf(df);
            2.0 + jd * (delta - 1.0) * (df - 1.0)
                + (ja + jb * k.powf(eb) + jc * npo.powf(ec)) * 1e-8 * df.powf(ea + ed * (delta - 1.0))
        };
        let ac = (1.0 / delta).acos();
        let apo = |df: f64| {
            let j = jf(df);
            0.25 * dpo * dpo * (PI - j * ac + j / delta * ac.sin())
        }; // :47
        let zp = |df: f64| azp - 1.0 + (bzp + 1.0 - azp).powf(((df - 1.0) / 2.0).powf(m_)); // :48
        let f = |df: f64| kf(df) * (dp / dpo).powf(df) - (ap / apo(df)).powf(zp(df)); // :49

        // grid: MATLAB colon operator, lo + k*0.05 up to 3
        let n_pts = ((3.0 - df_lo) / 0.05 + 1e-9).floor() as usize + 1;
        let grid: Vec<f64> = (0..n_pts).map(|k| df_lo + 0.05 * k as f64).collect();
        let sgn = |v: f64| if v > 0.0 { 1.0 } else if v < 0.0 { -1.0 } else { 0.0 };

        let mut dfc = 0.0;
        let mut kfc = 0.0;
        for w in grid.windows(2) {
            let (mut dfa, mut dfb) = (w[0], w[1]);
            let mut funa = f(dfa);
            let funb = f(dfb);
            if sgn(funa) != sgn(funb) {
                while (dfa - dfb).abs() > incr {
                    dfc = (dfa + dfb) / 2.0;
                    kfc = kf(dfc);
                    let func = f(dfc);
                    if sgn(funa) == sgn(func) {
                        dfa = dfc;
                        funa = func;
                    } else {
                        dfb = dfc;
                    }
                }
            }
            if dfc != 0.0 {
                break; // :74-77
            }
        }
        let mut fun_aprox = 0.0;
        let mut used_fallback = false;
        if dfc == 0.0 {
            // :80-97 — fminbnd(|f|, lo, 3). fminbnd is approximated by golden
            // section (TolX 1e-4, fminbnd's default); only its location vs
            // (1.001, 2.999) and the residual below matter here.
            used_fallback = true;
            let x = golden_min(|d| f(d).abs(), df_lo, 3.0, 1e-4);
            if x > 1.001 && x < 2.999 {
                dfc = x;
                kfc = kf(dfc);
                // :92 — NOTE the .m swaps Azp/Bzp here relative to :85.
                let zpc = (bzp - 1.0) + (azp + 1.0 - bzp).powf(((dfc - 1.0) / 2.0).powf(m_));
                fun_aprox = kfc * (dp / dpo).powf(dfc) - (ap / apo(dfc)).powf(zpc);
            } else {
                dfc = 0.0;
            }
        }
        let npodf = if dfc == 0.0 { 0.0 } else { kfc * (dp / dpo).powf(dfc) }; // :100
        Busca { df: dfc, npodf, kf: kfc, fun_aprox, used_fallback }
    }

    fn golden_min(f: impl Fn(f64) -> f64, mut a: f64, mut b: f64, tol: f64) -> f64 {
        let r = (5f64.sqrt() - 1.0) / 2.0;
        let mut c = b - r * (b - a);
        let mut d = a + r * (b - a);
        while (b - a).abs() > tol {
            if f(c) < f(d) {
                b = d;
            } else {
                a = c;
            }
            c = b - r * (b - a);
            d = a + r * (b - a);
        }
        (a + b) / 2.0
    }

    #[derive(Clone, Debug)]
    pub struct Dimfrac {
        pub fallo: String,
        pub df: f64,
        pub kf: f64,
        pub npo: f64,
        pub calls: usize,
        pub outer_converged: bool,
        pub any_fallback: bool,
    }

    /// dimfrac2012.m:37-62 (granulado = 'Si') + :66-82 + :100-102, :180-181.
    /// `npo0` is the start (MATLAB: 1e6, :68). Rg ≤ 0 stops before the search
    /// (the §2.6 rule; MATLAB itself would go complex there).
    pub fn dimfrac2012_granulated(
        rg2d: f64, ap: f64, dpo: f64, delta: f64, correccion: bool, npo0: f64, df_lo: f64,
    ) -> Dimfrac {
        let m_ = m_exponent(correccion, "Si", delta);
        let rg = if correccion { rg_corr_granulated(rg2d, delta) } else { rg2d };
        let mut out = Dimfrac {
            fallo: "-".into(), df: 0.0, kf: 0.0, npo: 0.0, calls: 0,
            outer_converged: false, any_fallback: false,
        };
        if !(rg > 0.0) {
            out.fallo = "Rg<=0".into();
            return out;
        }
        let dp = rg * 2.0;
        let incr = 0.0001; // :12
        let mut r = buscafractal2012(dp, dpo, npo0, ap, m_, delta, df_lo);
        out.calls = 1;
        out.any_fallback |= r.used_fallback;
        if r.df != 0.0 {
            let mut df1 = r.df + 0.05;
            let mut contaux = 1;
            while (df1 - r.df).abs() > incr && contaux < 50 {
                df1 = r.df;
                let npo1 = r.npodf;
                r = buscafractal2012(dp, dpo, npo1, ap, m_, delta, df_lo);
                out.calls += 1;
                out.any_fallback |= r.used_fallback;
                if r.df == 0.0 {
                    out.fallo = "Df fuera rango".into();
                    break;
                }
                contaux += 1;
            }
            out.outer_converged = (df1 - r.df).abs() <= incr;
        } else {
            out.fallo = "Df fuera rango".into();
        }
        if r.fun_aprox != 0.0 {
            out.fallo = "No hay convergencia".into();
        } else if r.npodf >= 5.0 {
            out.df = r.df;
            out.kf = r.kf;
            out.npo = r.npodf;
        } else if r.npodf < 5.0 && r.npodf != 0.0 {
            out.fallo = "npo<5".into();
            out.npo = r.npodf;
        }
        out
    }
}

/// The engine-side pre-cut of `docs/validation/493/precut_restaurado.patch`:
/// scan kf from Df = 3.0 downward in 0.05 steps (40 steps), stop at the first
/// kf <= 0.01, floor = last good + 0.05, capped at 2.5.
fn precut_floor(npo: f64, delta: f64) -> f64 {
    let (a, b, c) = m::kf_coefficients(npo, delta);
    let mut df_min_valid = 3.0;
    for i in 0..40 {
        let t = 3.0 - 0.05 * i as f64;
        if a * t * t + b * t + c > 0.01 {
            df_min_valid = t;
        } else {
            break;
        }
    }
    (df_min_valid + 0.05).min(2.5)
}

fn rule(title: &str) {
    println!("\n{}\n{}", title, "=".repeat(title.chars().count()));
}

// --------------------------------------------------------------------------
// Part A
// --------------------------------------------------------------------------
fn part_a() {
    rule("A0. Transcription check: kf coefficients vs the engine's pinned MATLAB values");
    for &(npo, d, ea, eb, ec) in &[
        (6.0, 1.0, -0.1402891926587807, 0.43666894759814356, 1.4167409672211198),
        (100.0, 1.1, -0.2267185341321144, 0.936256348216185, 1.1953753721511753),
        (253.0, 1.1, -0.22225713216862475, 0.9307308583032898, 1.1966732051305862),
    ] {
        let (a, b, c) = m::kf_coefficients(npo, d);
        let err = (a - ea).abs().max((b - eb).abs()).max((c - ec).abs());
        println!("npo={npo:>5} delta={d}: max |diff| vs granulated_2012.rs pins = {err:.3e}");
        assert!(err < 1e-12, "transcription of buscafractal2012.m:11-34 disagrees with the engine pins");
    }

    rule("A1. Rg correction, granulated: MATLAB dimfrac2012.m:40 vs engine Rg*sqrt(1.5) (#451)");
    let deltas = [1.0, 1.05, 1.10, 1.112, 1.15, 2.0 / 3f64.sqrt()];
    let rgs = [10.0, 25.0, 50.0, 75.0, 100.0, 121.0, 150.0, 200.0, 300.0, 400.0, 500.0];
    print!("{:>8} {:>10}", "Rg2D nm", "engine");
    for d in deltas {
        print!(" {:>16}", format!("MATLAB d={d:.4}"));
    }
    println!();
    for rg in rgs {
        let e = apply_3d_correction_granulated(rg);
        print!("{rg:>8.1} {e:>10.3}");
        for d in deltas {
            let v = m::rg_corr_granulated(rg, d);
            print!(" {:>16}", format!("{v:.3} (x{:.3})", v / rg));
        }
        println!();
    }
    println!("engine factor is constant x{:.6}", 1.5f64.sqrt());

    rule("A2. Closed-form thresholds per delta (A = (2.165-19.315(d-1))e-5, B = 2.928+5.414(d-1))");
    println!("{:>8} {:>12} {:>16} {:>18} {:>18}", "delta", "A", "Rg2D: x=sqrt1.5", "Rg2D: factor>2", "Rg2D: Rg3D<=0");
    for d in [1.0, 1.05, 1.10, 1.112, 1.1121, 1.12, 1.15, 2.0 / 3f64.sqrt()] {
        let a = (2.165 - 19.315 * (d - 1.0)) * 1e-5;
        let b = 2.928 + 5.414 * (d - 1.0);
        // factor = 1 + A·Rg^(B-1)
        let cross = if a > 0.0 { format!("{:.3}", ((1.5f64.sqrt() - 1.0) / a).powf(1.0 / (b - 1.0))) } else { "never".into() };
        let two = if a > 0.0 { format!("{:.3}", (1.0 / a).powf(1.0 / (b - 1.0))) } else { "never (A<0)".into() };
        let neg = if a < 0.0 { format!("{:.3}", (-1.0 / a).powf(1.0 / (b - 1.0))) } else { "never (A>=0)".into() };
        println!("{d:>8.4} {a:>12.4e} {cross:>16} {two:>18} {neg:>18}");
    }
    println!("coefficient zero at delta = 1 + 2.165/19.315 = {:.6}", 1.0 + 2.165 / 19.315);
    println!("MATLAB delta upper bound 2/sqrt(3) = {:.6} (salida_build.m:1709)", 2.0 / 3f64.sqrt());

    rule("A3. Issue §6.2 pins recomputed from dimfrac2012.m:40");
    for (rg, d, spec) in [
        (50.0, 1.0, "52.04"), (121.0, 1.0, "148.2"), (200.0, 1.0, "318.3"), (100.0, 1.05, "129.9"),
        (100.0, 1.10, "120.3"), (50.0, 1.15, "33.4"), (100.0, 1.15, "negative"),
    ] {
        println!("Rg2D={rg:>5} delta={d:<4} -> {:>14.6}  (spec: {spec})", m::rg_corr_granulated(rg, d));
    }

    rule("A4. Rg correction, voxel / non-granulated: MATLAB dimfrac2012.m:44,48 vs engine apply_3d_correction_voxel");
    let mut max_gap: f64 = 0.0;
    for k in 1..=1000 {
        let rg = k as f64;
        max_gap = max_gap.max((m::rg_corr_voxel(rg) - apply_3d_correction_voxel(rg)).abs());
    }
    println!("max |MATLAB - engine| over Rg2D = 1..1000 nm: {max_gap:.3e}");

    rule("A5. m table: dimfrac2012.m:38-62 vs engine calculate_m_exponent / Voxel2018Params default");
    for d in [1.0, 1.1, 1.15] {
        for (corr, gran) in [(true, "Si"), (true, "Si_voxel"), (true, "No"), (false, "Si_voxel"), (false, "No"), (false, "Si")] {
            let mat = m::m_exponent(corr, gran, d);
            let eng = match gran {
                "Si" => calculate_m_exponent(corr, true, d),
                "No" => calculate_m_exponent(corr, false, d),
                _ => 1.0, // voxel_2018 takes params.m_exponent, default 1.0 (params.rs)
            };
            println!("delta={d:<4} correccion={:<2} granulado={gran:<8} MATLAB m={mat:.4} engine m={eng:.4} gap={:.1e}",
                if corr { "Si" } else { "No" }, (mat - eng).abs());
        }
    }

    rule("A6. npo_limit: MATLAB npo2>=5 unrounded (dimfrac2012.m:102,180) vs engine round(npo)<5");
    for npo in [4.4, 4.5, 4.75, 4.99, 5.0] {
        let mat_ok = npo >= 5.0;
        let eng_ok = (npo as f64).round() as u64 >= 5;
        println!("npo={npo:<5} MATLAB accepts={mat_ok:<5} engine accepts={eng_ok:<5}{}", if mat_ok != eng_ok { "  <- differ" } else { "" });
    }
}

// --------------------------------------------------------------------------
// Part B
// --------------------------------------------------------------------------
fn part_b() {
    rule("B. Pre-cut floor (precut_restaurado.patch) over npo x delta, and min kf on [1,3]");
    let mut npos: Vec<f64> = (5..=2000).map(|n| n as f64).collect();
    npos.extend_from_slice(&[5_000.0, 1e4, 1e5, 1e6]);
    println!("{:>8} {:>10} {:>10} {:>14} {:>12}", "delta", "floor min", "floor max", "min kf[1,3]", "at npo");
    for d in [1.0, 1.05, 1.10, 1.15, 2.0 / 3f64.sqrt()] {
        let (mut lo, mut hi, mut kmin, mut kat) = (f64::MAX, f64::MIN, f64::MAX, 0.0);
        for &n in &npos {
            let fl = precut_floor(n, d);
            lo = lo.min(fl);
            hi = hi.max(fl);
            let (a, b, c) = m::kf_coefficients(n, d);
            for k in 0..=200 {
                let t = 1.0 + 0.01 * k as f64;
                let v = a * t * t + b * t + c;
                if v < kmin {
                    kmin = v;
                    kat = n;
                }
            }
        }
        println!("{d:>8.4} {lo:>10.4} {hi:>10.4} {kmin:>14.6} {kat:>12}");
    }
    println!("MATLAB itself has no pre-cut: buscafractal2012.m:6 sweeps dfmat=1:0.05:3 from Df=1.");
}

// --------------------------------------------------------------------------
// Part C
// --------------------------------------------------------------------------
fn split_csv(line: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut q = false;
    let mut chars = line.chars().peekable();
    while let Some(ch) = chars.next() {
        match ch {
            '"' if q && chars.peek() == Some(&'"') => {
                cur.push('"');
                chars.next();
            }
            '"' => q = !q,
            ',' if !q => out.push(std::mem::take(&mut cur)),
            _ => cur.push(ch),
        }
    }
    out.push(cur);
    out
}

fn part_c(path: &PathBuf) {
    rule("C. Production (recalculo_fraktal_2012.csv): converged images below the pre-cut floor");
    let Ok(text) = std::fs::read_to_string(path) else {
        println!("cannot read {}", path.display());
        return;
    };
    let mut lines = text.lines();
    let hdr = split_csv(lines.next().unwrap());
    let col = |n: &str| hdr.iter().position(|h| h == n).unwrap_or_else(|| panic!("no column {n}"));
    let (c_df, c_var, c_q) = (col("df_despues"), col("variante"), col("quality_despues"));
    let (mut rows, mut with_df, mut b110, mut b105, mut b110_sci) = (0, 0, 0, 0, 0);
    let mut minv = f64::MAX;
    let mut quals: std::collections::BTreeMap<String, usize> = Default::default();
    for l in lines {
        let f = split_csv(l);
        rows += 1;
        let Some(df) = f.get(c_df).and_then(|s| s.parse::<f64>().ok()) else { continue };
        with_df += 1;
        minv = minv.min(df);
        if df < 1.10 {
            b110 += 1;
            if f[c_var] == "scientific" {
                b110_sci += 1;
            }
            *quals.entry(f[c_q].clone()).or_default() += 1;
        }
        if df < 1.05 {
            b105 += 1;
        }
    }
    println!("rows={rows}  with Df (current engine, df_despues)={with_df}  min Df={minv:.4}");
    println!("Df < 1.10 (below the pre-cut floor): {b110}  (scientific: {b110_sci}, presentation: {})", b110 - b110_sci);
    println!("Df < 1.05 (below the first MATLAB grid interval [1,1.05]): {b105}");
    println!("quality of the Df<1.10 rows: {quals:?}");
}

// --------------------------------------------------------------------------
// Part D
// --------------------------------------------------------------------------
const IMG: usize = 512;
const FACE: u8 = 76; // red face (0.299*255) of render_projection_png
const EDGE: u8 = 0; // black edge
const BG: u8 = 255;
const DPO_NM: f64 = 25.0;

/// Disks painted in order (face + 1 px black ring), like the app's matplotlib
/// render; returns the image and the px-per-sim-unit scale.
fn render(x: &[f64], y: &[f64], r: &[f64]) -> (Array2<u8>, f64) {
    let (mut x0, mut x1, mut y0, mut y1) = (f64::MAX, f64::MIN, f64::MAX, f64::MIN);
    for i in 0..x.len() {
        x0 = x0.min(x[i] - r[i]);
        x1 = x1.max(x[i] + r[i]);
        y0 = y0.min(y[i] - r[i]);
        y1 = y1.max(y[i] + r[i]);
    }
    let s = 0.9 * IMG as f64 / (x1 - x0).max(y1 - y0);
    let (cx, cy) = ((x0 + x1) / 2.0, (y0 + y1) / 2.0);
    let mut img = Array2::<u8>::from_elem((IMG, IMG), BG);
    let h = IMG as f64 / 2.0;
    for i in 0..x.len() {
        let pc = (x[i] - cx) * s + h; // column
        let pr = h - (y[i] - cy) * s; // row
        let rp = r[i] * s;
        let (c0, c1) = (((pc - rp - 1.0).floor().max(0.0)) as usize, ((pc + rp + 1.0).ceil().min(IMG as f64 - 1.0)) as usize);
        let (r0, r1) = (((pr - rp - 1.0).floor().max(0.0)) as usize, ((pr + rp + 1.0).ceil().min(IMG as f64 - 1.0)) as usize);
        for row in r0..=r1 {
            for c in c0..=c1 {
                let d = ((c as f64 + 0.5 - pc).powi(2) + (row as f64 + 0.5 - pr).powi(2)).sqrt();
                if d <= rp - 1.0 {
                    img[[row, c]] = FACE;
                } else if d <= rp {
                    img[[row, c]] = EDGE;
                }
            }
        }
    }
    (img, s)
}

fn status_str(s: &FraktalStatus) -> String {
    match s {
        FraktalStatus::Success => "success".into(),
        FraktalStatus::DfOutOfRange => "df_out_of_range".into(),
        FraktalStatus::NpoTooSmall => "npo_too_small".into(),
        FraktalStatus::NoConvergence => "no_convergence".into(),
        FraktalStatus::Error(e) => format!("error:{e}"),
    }
}

#[derive(Default)]
struct Tally {
    n: usize,
    both_ok: usize,
    max_ddf: f64,
    max_dkf: f64,
    sum_ddf: f64,
    status_mismatch: usize,
}

impl Tally {
    fn add(&mut self, a_ok: bool, a_df: f64, a_kf: f64, b_ok: bool, b_df: f64, b_kf: f64) {
        self.n += 1;
        if a_ok != b_ok {
            self.status_mismatch += 1;
        }
        if a_ok && b_ok {
            self.both_ok += 1;
            let d = (a_df - b_df).abs();
            self.max_ddf = self.max_ddf.max(d);
            self.sum_ddf += d;
            self.max_dkf = self.max_dkf.max((a_kf - b_kf).abs());
        }
    }
    fn line(&self, label: &str) {
        let mean = if self.both_ok > 0 { self.sum_ddf / self.both_ok as f64 } else { 0.0 };
        println!(
            "{label:<58} n={:<5} both ok={:<5} status differ={:<4} max|dDf|={:.3e} mean|dDf|={:.3e} max|dkf|={:.3e}",
            self.n, self.both_ok, self.status_mismatch, self.max_ddf, mean, self.max_dkf
        );
    }
}

fn part_d(csv_out: &PathBuf) {
    rule("D. Mini-corpus: engine native vs dimfrac2012.m/buscafractal2012.m transcription");
    let sizes = [10usize, 30, 50, 100, 200, 300, 500, 1000];
    let dfs = [1.5, 1.8, 2.1, 2.4];
    let mut views = Vec::new(); // the #493 corpus views (scripts/phase0_493_corpus.py)
    for az in (0..=150).step_by(30) {
        for el in (0..=150).step_by(30) {
            if az == 90 && el > 0 {
                break;
            }
            views.push((az as f64, el as f64));
        }
    }
    assert_eq!(views.len(), 31);

    let mut csv = String::from(
        "case,np0,target_df,az,el,npix,rg2d_nm,ap_nm2,rg_engine_corr,rg_matlab_d1.10,rg_matlab_d1.15,\
         factor_matlab_d1.10,factor_matlab_d1.15,eng_status,eng_df,eng_kf,eng_auto_status,eng_auto_df,eng_auto_rg2d,\
         mat_fallo,mat_df,mat_kf,mat_npo,mat_calls,mat_outer_conv,mat_fallback,mat50_df,matpc_fallo,matpc_df,\
         engcorr_status,engcorr_df,matcorr_fallo,matcorr_df,matcorr115_fallo,matcorr115_df\n",
    );
    let (mut t_nat, mut t_start, mut t_pc, mut t_corr, mut t_seg) =
        (Tally::default(), Tally::default(), Tally::default(), Tally::default(), Tally::default());
    let (mut n_cases, mut skipped, mut rg_le0_115, mut fac2_110, mut fac2_115, mut mat_below_110, mut mat_nonconv_outer) =
        (0usize, 0usize, 0usize, 0usize, 0usize, 0usize, 0usize);
    let mut band_45_5 = 0usize;
    let mut mat_fallos: std::collections::BTreeMap<String, usize> = Default::default();
    let mut mcorr_fallos: std::collections::BTreeMap<String, usize> = Default::default();
    let mut mcorr115_fallos: std::collections::BTreeMap<String, usize> = Default::default();
    let (mut rg2d_min, mut rg2d_max) = (f64::MAX, f64::MIN);
    let delta = 1.10;
    // D3 explanation: the case with the largest |dkf| between full sweep and pre-cut.
    let mut d3_worst: Option<(f64, String)> = None;
    let mut d3_calls_differ = 0usize;
    let mut d3_npo_max_rel = 0.0f64;

    for (ci, &np0) in sizes.iter().enumerate() {
        for (di, &tdf) in dfs.iter().enumerate() {
            let seed = 20261230u64 + (ci * 10 + di) as u64;
            let params = TunableCcParams {
                n_particles: np0,
                target_df: tdf,
                target_kf: 1.3,
                radius_min: 1.0,
                radius_max: 1.0,
                ..TunableCcParams::default()
            };
            let sim = match run_tunable_cc_internal(params, seed, None) {
                Ok(s) => s,
                Err(e) => {
                    println!("skip np0={np0} df={tdf}: {e}");
                    skipped += 1;
                    continue;
                }
            };
            for &(az, el) in &views {
                let p = project_to_2d_internal(&sim.coordinates, &sim.radii, az, el);
                let (img, s) = render(&p.x, &p.y, &p.radii);
                // true dpo: one primary (diameter 2 sim units) = 25 nm
                let nm_per_px = DPO_NM / (2.0 * s);
                let npix = 100.0 / nm_per_px; // px per escala (100 nm)
                let bin = color_segment(img.view(), 10, 240); // dimfrac2012.m:14
                let Some(g) = calculate_geometry(bin.view(), npix, 100.0) else { continue };
                n_cases += 1;
                let rg2d = g.radius_of_gyration_nm;
                let ap = g.projected_area_nm2;
                rg2d_min = rg2d_min.min(rg2d);
                rg2d_max = rg2d_max.max(rg2d);

                let base = Granulated2012Params {
                    npix, dpo: DPO_NM, delta, correction_3d: false, pixel_min: 10, pixel_max: 240,
                    npo_limit: 5, escala: 100.0, auto_threshold: false,
                };
                let e = analyze_granulated_2012(img.view(), &base);
                let ea = analyze_granulated_2012(img.view(), &Granulated2012Params { auto_threshold: true, ..base.clone() });
                let ec = analyze_granulated_2012(img.view(), &Granulated2012Params { correction_3d: true, ..base.clone() });

                let mt = m::dimfrac2012_granulated(rg2d, ap, DPO_NM, delta, false, 1e6, 1.0);
                let m50 = m::dimfrac2012_granulated(rg2d, ap, DPO_NM, delta, false, 50.0, 1.0);
                let mpc = m::dimfrac2012_granulated(rg2d, ap, DPO_NM, delta, false, 1e6, 1.10);
                let mc = m::dimfrac2012_granulated(rg2d, ap, DPO_NM, delta, true, 1e6, 1.0);
                let mc115 = m::dimfrac2012_granulated(rg2d, ap, DPO_NM, 1.15, true, 1e6, 1.0);

                let ok = |f: &m::Dimfrac| f.fallo == "-";
                let eok = |s: &FraktalStatus| matches!(s, FraktalStatus::Success);
                t_nat.add(eok(&e.status), e.df, e.kf, ok(&mt), mt.df, mt.kf);
                t_start.add(ok(&mt), mt.df, mt.kf, ok(&m50), m50.df, m50.kf);
                t_pc.add(ok(&mt), mt.df, mt.kf, ok(&mpc), mpc.df, mpc.kf);
                t_corr.add(eok(&ec.status), ec.df, ec.kf, ok(&mc), mc.df, mc.kf);
                t_seg.add(eok(&e.status), e.df, e.kf, eok(&ea.status), ea.df, ea.kf);

                if ok(&mt) && ok(&mpc) {
                    if mt.calls != mpc.calls {
                        d3_calls_differ += 1;
                    }
                    d3_npo_max_rel = d3_npo_max_rel.max(((mt.npo - mpc.npo) / mt.npo).abs());
                    let dkf = (mt.kf - mpc.kf).abs();
                    if d3_worst.as_ref().map_or(true, |w| dkf > w.0) {
                        d3_worst = Some((
                            dkf,
                            format!(
                                "np0={np0} df={tdf} az={az} el={el}: full df={:.15} kf={:.9} npo={:.9} calls={} | pre-cut df={:.15} kf={:.9} npo={:.9} calls={}",
                                mt.df, mt.kf, mt.npo, mt.calls, mpc.df, mpc.kf, mpc.npo, mpc.calls
                            ),
                        ));
                    }
                }
                *mat_fallos.entry(mt.fallo.clone()).or_default() += 1;
                *mcorr_fallos.entry(mc.fallo.clone()).or_default() += 1;
                *mcorr115_fallos.entry(mc115.fallo.clone()).or_default() += 1;
                if mc115.fallo == "Rg<=0" {
                    rg_le0_115 += 1;
                }
                let f110 = m::rg_corr_granulated(rg2d, 1.10) / rg2d;
                let f115 = m::rg_corr_granulated(rg2d, 1.15) / rg2d;
                if f110 > 2.0 {
                    fac2_110 += 1;
                }
                if f115 > 2.0 {
                    fac2_115 += 1;
                }
                if ok(&mt) && mt.df < 1.10 {
                    mat_below_110 += 1;
                }
                if mt.calls >= 50 && !mt.outer_converged {
                    mat_nonconv_outer += 1;
                }
                if mt.npo >= 4.5 && mt.npo < 5.0 {
                    band_45_5 += 1;
                }

                let _ = writeln!(
                    csv,
                    "c{ci}{di}_n{np0}_df{tdf},{np0},{tdf},{az},{el},{npix:.6},{rg2d:.6},{ap:.6},{:.6},{:.6},{:.6},{f110:.6},{f115:.6},\
                     {},{:.9},{:.9},{},{:.9},{:.6},{},{:.9},{:.9},{:.4},{},{},{},{:.9},{},{:.9},{},{:.9},{},{:.9},{},{:.9}",
                    apply_3d_correction_granulated(rg2d),
                    m::rg_corr_granulated(rg2d, 1.10),
                    m::rg_corr_granulated(rg2d, 1.15),
                    status_str(&e.status), e.df, e.kf,
                    status_str(&ea.status), ea.df, ea.rg2d,
                    mt.fallo, mt.df, mt.kf, mt.npo, mt.calls, mt.outer_converged, mt.any_fallback,
                    m50.df, mpc.fallo, mpc.df,
                    status_str(&ec.status), ec.df, mc.fallo, mc.df, mc115.fallo, mc115.df,
                );
            }
        }
    }

    println!("cases={n_cases} (clusters skipped: {skipped}), analysis delta={delta}, dpo={DPO_NM} nm (true), fixed segmentation 10-240");
    println!("Rg2D range over the mini-corpus: {rg2d_min:.2} .. {rg2d_max:.2} nm");
    t_nat.line("D1 engine native (corr off) vs MATLAB transcription");
    t_start.line("D2 MATLAB start npo=1e6 vs start npo=50 (arranque, D10)");
    t_pc.line("D3 MATLAB full sweep vs pre-cut floor 1.10 (S9)");
    if let Some((dkf, desc)) = &d3_worst {
        println!("  D3 worst |dkf| = {dkf:.3e}: {desc}");
        println!("  D3 cases where the outer-loop call count differs: {d3_calls_differ}; max relative |dnpo| = {d3_npo_max_rel:.3e}");
    }
    t_corr.line("D4 engine corr on (sqrt1.5, m) vs MATLAB corr on (:40, m)");
    t_seg.line("D5 engine fixed 10-240 vs engine Otsu (synthetic render)");
    println!("MATLAB fallo, corr off, d=1.10: {mat_fallos:?}");
    println!("MATLAB fallo, corr on,  d=1.10: {mcorr_fallos:?}");
    println!("MATLAB fallo, corr on,  d=1.15: {mcorr115_fallos:?}");
    println!("§2.6 warnings: factor>2 at d=1.10: {fac2_110}/{n_cases}; at d=1.15: {fac2_115}/{n_cases}; Rg<=0 at d=1.15: {rg_le0_115}/{n_cases}");
    println!("MATLAB converged (corr off) with Df < 1.10: {mat_below_110}");
    println!("MATLAB outer loop hit contaux=50 without |dDf|<=1e-4: {mat_nonconv_outer}");
    println!("MATLAB npo in [4.5,5) (engine would accept by rounding): {band_45_5}");

    if let Some(dir) = csv_out.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    std::fs::write(csv_out, csv).expect("write per-case CSV");
    println!("per-case CSV: {}", csv_out.display());
}

fn main() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
    // Print repo-relative paths so the committed output is machine-independent.
    std::env::set_current_dir(&root).expect("chdir to repo root");
    let root = PathBuf::new();
    let prod = root.join("docs/validation/493/recalculo_fraktal_2012.csv");
    let out = root.join("docs/validation/523/phase0_cases.csv");
    part_a();
    part_b();
    part_c(&prod);
    part_d(&out);
}
