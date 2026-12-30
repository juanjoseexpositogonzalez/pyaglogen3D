//! #523 — `matlab_compat` analysis mode (FRAKTAL / MATLAB parity) and the
//! guarantee that the `native` mode is unchanged.
//!
//! Every MATLAB value pinned here was computed from the text of
//! `matlab_reference/fraktal/*.m` with the hand transcription of the #523
//! Phase 0 diagnostic (`examples/diagnostics/fraktal_matlab_parity_phase0.rs`,
//! module `m`), not from the engine. There is no MATLAB/Octave available.

use aglogen_engine::fractal::fraktal::matlab_compat::{
    apply_3d_correction_granulated_matlab, correct_rg_granulated_matlab, matlab_m_exponent,
    matlab_segment, Granulado, WARN_FACTOR_ABOVE_TWO, WARN_NEGATIVE_COEFFICIENT,
};
use aglogen_engine::fractal::fraktal::result::FraktalStatus;
use aglogen_engine::fractal::fraktal::{
    analyze_granulated_2012, AnalysisMode, Granulated2012Params,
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
