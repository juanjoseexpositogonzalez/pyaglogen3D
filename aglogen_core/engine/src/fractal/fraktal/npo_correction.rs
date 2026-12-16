//! #449 — scale-free correction of the reported particle count.
//!
//! Phase 0 finding (#449, contract signed 2026-12-16): the reported
//! `n_particles_counted` in the batch path is the visual detector's
//! count (`npo_visual`), which systematically undercounts because 2D
//! projection overlap hides primaries — ratio npo_visual/np0 declines
//! 0.72 (np0=10) to 0.20 (np0=1000), zero overestimates in 7,161
//! TRUE-scale projections.
//!
//! The approved fix (option 2) is a 4-parameter scale-free correction
//! fitted out-of-sample on the #434 corpus (231 synthetic clusters,
//! monodisperse δ=1, Df 1.5–2.5, np0 10–1000, per-image TRUE render
//! scale, per-image dpo calibration):
//!
//! ```text
//! npo_corrected = npo_visual * exp(a0 + a1*x1 + a2*x2 + a3*x3)
//!   x1 = ln(Ap / (π·dpo²/4))   visible area in primary-diameter units
//!   x2 = ln(2·Rg2d / dpo)     cluster radius in primary-diameter units
//!   x3 = Df                   the analyzer's reported fractal dimension
//! ```
//!
//! `np0` never appears at inference — every feature is an observable of
//! the image/analysis, so the correction is non-circular. The model
//! layer (buscafractal2012 bisection) is untouched: df/kf/npodf keep
//! their MATLAB parity, `npo_visual` is reported unchanged, and
//! `npo_limit` remains the only rejection route (the correction is
//! applied only to successful analyses).
//!
//! DOMAIN GUARD: the coefficients are calibrated on the corpus domain.
//! Outside it (any feature outside its measured range) the correction
//! returns `None` and callers must report the count as uncalibrated.

/// Calibrated coefficients (full OLS precision, cluster-level even/odd
/// split, 116 train clusters; out-of-sample TEST MAPE 26.1/26.2/26.2%).
pub const A0: f64 = -2.984_212_252_946_876_6;
pub const A1: f64 = 0.835_302_939_976_820_5;
pub const A2: f64 = -0.921_553_088_528_770_7;
pub const A3: f64 = 1.313_470_381_761_113;

/// Calibration domain: measured feature ranges in the #434 corpus
/// (7,155 joined records). A feature outside its band means the input
/// is out-of-domain and the correction is not applicable.
pub const X1_MIN: f64 = 1.294_9;
pub const X1_MAX: f64 = 5.943_3;
pub const X2_MIN: f64 = 0.355_0;
pub const X2_MAX: f64 = 3.701_4;
pub const DF_MIN: f64 = 1.593_1;
pub const DF_MAX: f64 = 2.122_9;

/// Apply the #449 correction to a visual particle count.
///
/// Returns `None` when the input is outside the calibration domain or
/// the visual count is zero — the caller must then report the count as
/// uncalibrated (never silently raw).
#[allow(clippy::too_many_arguments)]
pub fn correct_npo_visual(
    npo_visual: u64,
    ap_nm2: f64,
    rg_2d_nm: f64,
    dpo_nm: f64,
    df: f64,
) -> Option<f64> {
    if npo_visual == 0 || ap_nm2 <= 0.0 || rg_2d_nm <= 0.0 || dpo_nm <= 0.0 {
        return None;
    }
    // Domain guard (see module docs): out-of-domain input means the
    // coefficients are not calibrated for it — report uncalibrated.
    if !(X1_MIN..=X1_MAX).contains(&x1(ap_nm2, dpo_nm))
        || !(X2_MIN..=X2_MAX).contains(&x2(rg_2d_nm, dpo_nm))
        || !(DF_MIN..=DF_MAX).contains(&df)
    {
        return None;
    }
    let exponent = A0
        + A1 * x1(ap_nm2, dpo_nm)
        + A2 * x2(rg_2d_nm, dpo_nm)
        + A3 * df;
    Some(npo_visual as f64 * exponent.exp())
}

/// x1 = ln(Ap / (π·dpo²/4)) — visible area in primary-diameter units.
fn x1(ap_nm2: f64, dpo_nm: f64) -> f64 {
    (ap_nm2 / (std::f64::consts::PI * dpo_nm * dpo_nm / 4.0)).ln()
}

/// x2 = ln(2·Rg2d / dpo) — cluster radius in primary-diameter units.
fn x2(rg_2d_nm: f64, dpo_nm: f64) -> f64 {
    (2.0 * rg_2d_nm / dpo_nm).ln()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Pure-formula pin: fixture computed independently from the
    /// published coefficients (Phase 0 instrument, full precision).
    /// ap=25_000 nm², rg2d=100 nm, dpo=20 nm, df=1.9, npo_visual=50
    /// → x1=4.376731, x2=2.302585, exponent=1.045323367
    /// → npo_corrected = 142.215907
    #[test]
    fn test_correction_inside_domain_returns_pinned_value() {
        let got = correct_npo_visual(50, 25_000.0, 100.0, 20.0, 1.9);
        let expected = 142.215_907;
        assert!(got.is_some(), "inside-domain input must be corrected");
        let got = got.unwrap();
        assert!(
            (got - expected).abs() / expected < 1e-6,
            "pinned value mismatch: got {got}, expected {expected}"
        );
    }

    #[test]
    fn test_correction_outside_domain_returns_none() {
        // x1 = ln(400/314.16) = 0.2416 < X1_MIN (tiny visible area)
        assert!(correct_npo_visual(10, 400.0, 100.0, 20.0, 1.9).is_none());
        // df below domain
        assert!(correct_npo_visual(50, 25_000.0, 100.0, 20.0, 1.2).is_none());
        // df above domain
        assert!(correct_npo_visual(50, 25_000.0, 100.0, 20.0, 2.5).is_none());
        // x2 above domain (huge cluster radius vs dpo)
        assert!(correct_npo_visual(50, 25_000.0, 2_000.0, 20.0, 1.9).is_none());
    }

    #[test]
    fn test_correction_zero_visual_count_returns_none() {
        assert!(correct_npo_visual(0, 25_000.0, 100.0, 20.0, 1.9).is_none());
    }

    #[test]
    fn test_correction_can_slightly_reduce_documented_case() {
        // The Phase 0 gates were measured on the RAW regression (no clamp):
        // 72/7,155 corpus records (1%, min exponent −0.38) get a slightly
        // negative exponent — records where the visual count was already
        // close to truth. Pinning the formula EXACTLY as calibrated is the
        // contract; a clamp would change the measured behavior.
        // Fixture: ap=2_500, rg2d=40, dpo=19, df=1.85, npo_visual=30
        // → exponent = −0.060874311 → npo_corrected = 28.228245
        let got = correct_npo_visual(30, 2_500.0, 40.0, 19.0, 1.85).unwrap();
        let expected = 28.228_245;
        assert!(
            (got - expected).abs() / expected < 1e-6,
            "raw-regression pin mismatch: got {got}, expected {expected}"
        );
    }
}
