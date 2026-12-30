//! #523: the `matlab_compat` analysis mode — FRAKTAL (MATLAB) as written.
//!
//! Additive only. `analyze_granulated_2012` and `analyze_voxel_2018` are the
//! `Native` mode and do not change.
//!
//! Every formula cites the line of `matlab_reference/fraktal/*.m` it
//! transcribes. Where MATLAB is wrong it is reproduced, not fixed.

use ndarray::{Array2, ArrayView2, Zip};

use super::image_processing::color_segment;

/// #523 §2.6: δ above 1 + 2.165/19.315 ≈ 1.112089 with the correction.
pub const WARN_NEGATIVE_COEFFICIENT: &str = "el coeficiente de la corrección de Rg es negativo";
/// #523 §2.6: correction on the voxel model.
pub const WARN_VOXEL_CORRECTION: &str =
    "FRAKTAL declara esta corrección no implementada para vóxeles";
/// #523 §2.6: correction factor Rg3D / Rg2D above 2.
pub const WARN_FACTOR_ABOVE_TWO: &str =
    "fuera del intervalo en que la corrección empírica es fiable";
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
