//! Batch FRAKTAL analysis: per-image dpo calibration + per-image analyzer loop.
//!
//! Wraps the existing single-image analyzers (`analyze_granulated_2012`,
//! `analyze_voxel_2018`) so the caller can process N images with
//! **per-image** `pixels_per_100nm` scales (`Vec<f64>`) and — under
//! `autocalibrate_dpo` — a **per-image** resolved `dpo` (#433: a dpo
//! calibrated on one projection does not serve the others; the Phase 0
//! corpus measured the shared-dpo policy at 19.5% projection failures
//! vs 3.1% per-image).
//!
//! Use [`analyze_batch_broadcast`] to expand a single scalar to all
//! images (backward-compatible legacy path).
//!
//! Spec: `fraktal-batch-contract` (R3 per-image dpo, R6 per-image shape)
//! + `fraktal-batch-contract-delta` R-DELTA-C (per-image scale).
//!
//! ## Design note on inputs
//!
//! The batch API takes already-decoded grayscale images (`Array2<u8>`),
//! matching what the existing analyzers consume. PNG decoding is the
//! caller's responsibility (performed in the backend service layer via
//! Pillow before calling into the PyO3 binding). This keeps the engine
//! crate free of image-format dependencies.

use ndarray::Array2;

use super::image_processing::{estimate_particles_and_dpo, smart_segment};
use super::npo_correction::correct_npo_visual;
use super::params::{Granulated2012Params, Voxel2018Params};
use super::result::{FraktalResult, FraktalStatus};
use super::{analyze_granulated_2012, analyze_voxel_2018};

/// Whether the input image is a presentation PNG (with AA halo) or a
/// scientific PNG (binary-thresholded, no halo).
///
/// When `Scientific`, the engine skips Otsu segmentation and treats the
/// image as already binary (pixel ≥ 128 → foreground).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum ImageInputVariant {
    /// Presentation PNG — typical TEM-style image requiring Otsu
    /// segmentation (the default, backward-compatible path).
    #[default]
    Presentation,
    /// Scientific (binary-thresholded) PNG — skip Otsu, treat as binary.
    Scientific,
}

/// Which batch algorithm to run.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BatchAlgorithm {
    Granulated2012,
    Voxel2018,
}

/// Where the dpo value used for the batch came from.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AutocalibrateSource {
    /// dpo was supplied by the caller (no autocalibrate attempted).
    Manual,
    /// autocalibrate succeeded on image[0].
    Image0,
    /// image[0] autocalibrate failed, succeeded on image[N/2].
    ImageNHalf,
    /// Every image was calibrated independently (#433 A1): each
    /// image's dpo comes from its own particle estimation (falling
    /// back to `dpo_hint` for images whose particles cannot be
    /// resolved).
    PerImage,
}

impl AutocalibrateSource {
    /// Stable string tag for Python/JSON payloads.
    pub fn as_str(&self) -> &'static str {
        match self {
            AutocalibrateSource::Manual => "manual",
            AutocalibrateSource::Image0 => "image0",
            AutocalibrateSource::ImageNHalf => "image_n_half",
            AutocalibrateSource::PerImage => "per_image",
        }
    }

    /// Which image index (0-based) was used for autocalibrate, when
    /// applicable. Returns `None` for `Manual`.
    pub fn image_index(&self, n: usize) -> Option<usize> {
        match self {
            AutocalibrateSource::Manual => None,
            AutocalibrateSource::Image0 => Some(0),
            AutocalibrateSource::ImageNHalf => Some(n / 2),
            AutocalibrateSource::PerImage => None,
        }
    }
}

/// Input to `analyze_batch`.
///
/// `images` are pre-decoded grayscale frames. For `Voxel2018`, `dpo_hint`
/// and `autocalibrate_dpo` are accepted for API symmetry but the voxel
/// analyzer does not consume dpo; the value is still tracked in the
/// output for traceability.
pub struct BatchInput {
    pub images: Vec<Array2<u8>>,
    /// Pixels-per-100nm scale — one value per image. Length must equal
    /// `images.len()`. Use [`analyze_batch_broadcast`] to expand a
    /// single scalar to all images.
    pub pixels_per_100nm: Vec<f64>,
    /// Per-image input variant. When empty, defaults to `Presentation`
    /// for all images (backward-compatible). When non-empty, length
    /// must equal `images.len()`.
    pub input_variants: Vec<ImageInputVariant>,
    /// If true, calibrate dpo per image per R3 (#433): each image
    /// resolves its own dpo from its own particles; otherwise use
    /// `dpo_hint` as-is for every image.
    pub autocalibrate_dpo: bool,
    /// Manual dpo value (nm): the fixed dpo when `autocalibrate_dpo` is
    /// false, and the per-image fallback when an image's calibration
    /// cannot resolve particles (#433).
    pub dpo_hint: f64,
    pub algorithm: BatchAlgorithm,
}

/// Per-image result. Fields are `Option` so a failure on image[i] does
/// not kill the batch — the error message is captured in `error`.
#[derive(Debug, Clone)]
pub struct BatchImageResult {
    pub index: usize,
    pub fractal_dimension: Option<f64>,
    pub prefactor: Option<f64>,
    /// Always `None` for the current FRAKTAL analyzers (they use an
    /// iterative bisection, not a linear regression, so there is no
    /// coefficient of determination). Kept in the shape for future
    /// compatibility and to match the spec's R6 field list.
    pub r_squared: Option<f64>,
    pub n_particles_counted: Option<u64>,
    pub dpo_used: f64,
    /// The pixels-per-100nm scale actually used for this image.
    pub pixels_per_100nm_used: f64,
    /// Radius of gyration in nm, surfaced from `FraktalResult.rg`.
    /// `None` when the image failed analysis.
    pub rg_nm: Option<f64>,
    pub error: Option<String>,
    // ── Bisection diagnostic fields (PYA-13 fraktal-bisection-ux) ──
    /// Quality classification of the analysis result. Always populated.
    pub quality: Option<String>,
    /// Number of bisection iterations performed.
    pub bisection_iterations: Option<usize>,
    /// Final bisection residual |f(Df)|.
    pub bisection_residual: Option<f64>,
    /// Categorized failure reason (None when analysis succeeded).
    pub failure_reason: Option<String>,
    /// Best Df estimate even when not converged.
    pub df_estimate: Option<f64>,
    /// #449: scale-free correction of the reported visual count
    /// (`n_particles_counted`), fitted out-of-sample on the #434 corpus.
    /// `Some` only for successful granulated-2012 analyses whose
    /// features fall inside the calibration domain; `None` otherwise
    /// (voxel-2018, failures, out-of-domain) — callers must report the
    /// count as uncalibrated when `None`. `n_particles_counted` is
    /// unchanged; `npo_limit` remains the only rejection route.
    pub npo_corrected: Option<f64>,
}

/// Full batch output.
#[derive(Debug, Clone)]
pub struct BatchOutput {
    pub results: Vec<BatchImageResult>,
    pub dpo_used: f64,
    pub autocalibrate_source: AutocalibrateSource,
    /// #449: mean of the per-image `npo_corrected` values over the
    /// images that carry one (the view-mean aggregation of the signed
    /// contract). `None` when no image carries a correction.
    pub npo_corrected_mean: Option<f64>,
}

/// Scale reference in nm — matches the default in `Granulated2012Params` /
/// `Voxel2018Params` (the `escala` field).
const ESCALA_NM: f64 = 100.0;

/// Run a FRAKTAL batch with per-image scale.
///
/// `pixels_per_100nm` must have exactly one entry per image. Use
/// [`analyze_batch_broadcast`] to expand a single scalar.
///
/// Returns `Err(msg)` only for batch-level failures:
///   1. empty input,
///   2. `images.len() != pixels_per_100nm.len()` (scale vector mismatch),
///   3. `input_variants.len() != images.len()` (variant vector mismatch).
///
/// Calibration never fails the batch (#433): an image whose particles
/// cannot be resolved falls back to `dpo_hint` (or carries a per-image
/// error when no valid hint exists), captured per R6.
///
/// Per-image analyzer failures are captured in the corresponding
/// `BatchImageResult.error` and do NOT short-circuit the batch.
pub fn analyze_batch(input: BatchInput) -> Result<BatchOutput, String> {
    if input.images.is_empty() {
        return Err("batch requires at least one image".to_string());
    }

    if input.images.len() != input.pixels_per_100nm.len() {
        return Err(format!(
            "scale vector length mismatch: got {} scales for {} images",
            input.pixels_per_100nm.len(),
            input.images.len(),
        ));
    }

    // Resolve input_variants: empty → default all to Presentation.
    let variants = if input.input_variants.is_empty() {
        vec![ImageInputVariant::Presentation; input.images.len()]
    } else if input.input_variants.len() != input.images.len() {
        return Err(format!(
            "input_variants length mismatch: got {} input_variants for {} images",
            input.input_variants.len(),
            input.images.len(),
        ));
    } else {
        input.input_variants.clone()
    };

    let (dpo, source) = if input.autocalibrate_dpo {
        // #433 A1: per-image calibration. A single batch-wide dpo
        // (the old one-shot policy) cannot serve images whose
        // particles render at different pixel sizes — the Phase 0
        // corpus measured 19.5% failures with one dpo for all 31
        // views where per-image calibration gives 3.1% (the single
        // path has always swept per image). Each image resolves its
        // own dpo from its own particles; images whose particles
        // cannot be resolved fall back to `dpo_hint` (the batch
        // reports what each image actually used via
        // `BatchImageResult::dpo_used`).
        (input.dpo_hint, AutocalibrateSource::PerImage)
    } else {
        (input.dpo_hint, AutocalibrateSource::Manual)
    };

    let mut results = Vec::with_capacity(input.images.len());
    for (i, img) in input.images.iter().enumerate() {
        let scale_i = input.pixels_per_100nm[i];
        let variant_i = variants[i];
        let dpo_i = if input.autocalibrate_dpo {
            let pre_thresh_i = variant_i == ImageInputVariant::Scientific;
            match try_autocalibrate(img, scale_i, pre_thresh_i) {
                Ok(d) => d,
                Err(e) => {
                    if input.dpo_hint > 0.0 {
                        input.dpo_hint
                    } else {
                        // #433 round-1 JD fix (JD-B-008): no valid hint
                        // to fall back to — say WHY this image failed
                        // instead of running the analyzer with dpo=0
                        // (which produced an opaque NaN-path error).
                        results.push(BatchImageResult {
                            index: i,
                            fractal_dimension: None,
                            prefactor: None,
                            r_squared: None,
                            n_particles_counted: None,
                            dpo_used: input.dpo_hint,
                            pixels_per_100nm_used: scale_i,
                            rg_nm: None,
                            error: Some(format!(
                                "autocalibration failed ({e}) and no \
                                 valid dpo_hint to fall back to — \
                                 supply a positive dpo_hint"
                            )),
                            quality: Some("failed".to_string()),
                            bisection_iterations: None,
                            bisection_residual: None,
                            failure_reason: None,
                            df_estimate: None,
                            npo_corrected: None,
                        });
                        continue;
                    }
                }
            }
        } else {
            dpo
        };
        let res = run_one_image(i, img, scale_i, dpo_i, input.algorithm, variant_i);
        results.push(res);
    }

    // #449: batch-level view-mean aggregate over corrected images.
    let corrected: Vec<f64> = results.iter().filter_map(|r| r.npo_corrected).collect();
    let npo_corrected_mean = if corrected.is_empty() {
        None
    } else {
        Some(corrected.iter().sum::<f64>() / corrected.len() as f64)
    };

    Ok(BatchOutput {
        results,
        dpo_used: dpo,
        autocalibrate_source: source,
        npo_corrected_mean,
    })
}

// NOTE (#433 A1): the one-shot dpo policy (`resolve_dpo` — image[0],
// retry image[N/2], fatal on double failure) was removed with the
// per-image calibration contract change; the R3 delta records why.

/// Convenience wrapper: broadcast a single `pixels_per_100nm` scalar
/// to all images, then run `analyze_batch`.
///
/// This is the backward-compatible entry point — existing callers
/// passing a single float use this function, and it internally expands
/// to `vec![scale; images.len()]`.
pub fn analyze_batch_broadcast(
    images: Vec<Array2<u8>>,
    pixels_per_100nm: f64,
    autocalibrate_dpo: bool,
    dpo_hint: f64,
    algorithm: BatchAlgorithm,
) -> Result<BatchOutput, String> {
    let n = images.len();
    analyze_batch(BatchInput {
        images,
        pixels_per_100nm: vec![pixels_per_100nm; n],
        input_variants: vec![],
        autocalibrate_dpo,
        dpo_hint,
        algorithm,
    })
}

/// Segment the image and run `estimate_particles_and_dpo`, translating
/// "no particles detected" into an `Err` so the caller can decide the
/// per-image fallback (#433: the batch falls back to `dpo_hint` for
/// this image, or records a clear per-image error when no positive
/// hint exists).
fn try_autocalibrate(
    image: &Array2<u8>,
    pixels_per_100nm: f64,
    pre_thresholded: bool,
) -> Result<f64, String> {
    // Use the same segmentation defaults as the single-image analyzers.
    let (binary, _threshold, _inverted) =
        smart_segment(image.view(), 10, 240, true, pre_thresholded);
    let length_per_pixel = ESCALA_NM / pixels_per_100nm;
    let (count, dpo, _avg_radius) = estimate_particles_and_dpo(binary.view(), length_per_pixel);
    if count == 0 || !dpo.is_finite() || dpo <= 0.0 {
        return Err("no primary particles detected".to_string());
    }
    Ok(dpo)
}

/// Build a BatchImageResult from a FraktalResult, populating diagnostic
/// fields on both success and failure paths (PYA-13).
fn build_batch_image_result(
    index: usize,
    r: &FraktalResult,
    dpo: f64,
    pixels_per_100nm: f64,
) -> BatchImageResult {
    let is_success = r.status == FraktalStatus::Success;
    BatchImageResult {
        index,
        fractal_dimension: if is_success { Some(r.df) } else { None },
        prefactor: if is_success { Some(r.kf) } else { None },
        r_squared: None,
        n_particles_counted: if is_success { Some(r.npo_visual) } else { None },
        dpo_used: dpo,
        pixels_per_100nm_used: pixels_per_100nm,
        rg_nm: if is_success { Some(r.rg) } else { None },
        error: if is_success {
            None
        } else {
            Some(r.status.message())
        },
        quality: Some(r.quality.as_str().to_string()),
        bisection_iterations: r.bisection_iterations,
        bisection_residual: r.bisection_residual,
        failure_reason: r.failure_reason.map(|fr| fr.as_str().to_string()),
        df_estimate: r.df_estimate,
        // #449: the granulated-2012 caller overwrites this after the
        // build (see run_one_image); every other path stays None.
        npo_corrected: None,
    }
}

/// Run a single image through the selected analyzer, capturing per-image
/// errors in the result rather than propagating them.
fn run_one_image(
    index: usize,
    image: &Array2<u8>,
    pixels_per_100nm: f64,
    dpo: f64,
    algorithm: BatchAlgorithm,
    variant: ImageInputVariant,
) -> BatchImageResult {
    // When Scientific, pre-threshold to clean binary (0/255) and widen
    // pixel_min/pixel_max to 0/255 so the analyzers' Otsu path handles
    // the bimodal image correctly (no clipping at 240).
    let (image, pmin, pmax) = match variant {
        ImageInputVariant::Scientific => {
            let clean = image.mapv(|v| if v >= 128 { 255u8 } else { 0u8 });
            (clean, 0u8, 255u8)
        }
        ImageInputVariant::Presentation => (image.clone(), 10u8, 240u8),
    };

    match algorithm {
        BatchAlgorithm::Granulated2012 => {
            let params = Granulated2012Params {
                npix: pixels_per_100nm,
                dpo,
                escala: ESCALA_NM,
                pixel_min: pmin,
                pixel_max: pmax,
                ..Granulated2012Params::default()
            };
            let r = analyze_granulated_2012(image.view(), &params);
            let mut b = build_batch_image_result(index, &r, dpo, pixels_per_100nm);
            // #449: correct the reported visual count. Calibrated for
            // granulated-2012 only, and only for successful analyses;
            // the domain guard inside `correct_npo_visual` returns None
            // for out-of-domain inputs. Uses `r.rg2d` — the projected
            // 2D Rg the calibration measured — NOT `r.rg`, which would
            // silently change meaning if a product decision (#451)
            // flips the `correction_3d` default.
            b.npo_corrected = if r.status == FraktalStatus::Success {
                correct_npo_visual(r.npo_visual, r.ap, r.rg2d, dpo, r.df)
            } else {
                None
            };
            b
        }
        BatchAlgorithm::Voxel2018 => {
            let params = Voxel2018Params {
                npix: pixels_per_100nm,
                escala: ESCALA_NM,
                pixel_min: pmin,
                pixel_max: pmax,
                ..Voxel2018Params::default()
            };
            let r = analyze_voxel_2018(image.view(), &params);
            build_batch_image_result(index, &r, dpo, pixels_per_100nm)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ndarray::Array2;

    /// Build a synthetic grayscale image with a soft-edged disk cluster
    /// that the Otsu segmenter and adaptive particle detector can
    /// reliably locate.
    fn make_particle_image(size: usize, centers: &[(usize, usize)], radius: f64) -> Array2<u8> {
        // Light background, dark particles — matches typical TEM layout.
        let mut img = Array2::<u8>::from_elem((size, size), 220);
        for (cy, cx) in centers {
            for i in 0..size {
                for j in 0..size {
                    let dy = i as f64 - *cy as f64;
                    let dx = j as f64 - *cx as f64;
                    let d = (dy * dy + dx * dx).sqrt();
                    if d <= radius {
                        img[[i, j]] = 30;
                    }
                }
            }
        }
        img
    }

    /// Uniform-noise image that segmentation cannot resolve into
    /// primary particles — exercises the autocalibrate failure path.
    fn make_noise_image(size: usize, value: u8) -> Array2<u8> {
        Array2::<u8>::from_elem((size, size), value)
    }

    // ── Phase 1: rg_nm field in BatchImageResult ────────────────────

    #[test]
    fn test_batch_image_result_default_rg_nm_is_none() {
        // T1.4: default BatchImageResult should have rg_nm = None.
        let result = BatchImageResult {
            index: 0,
            fractal_dimension: None,
            prefactor: None,
            r_squared: None,
            n_particles_counted: None,
            dpo_used: 0.0,
            pixels_per_100nm_used: 0.0,
            error: None,
            rg_nm: None,
            quality: None,
            bisection_iterations: None,
            bisection_residual: None,
            failure_reason: None,
            df_estimate: None,
            npo_corrected: None,
        };
        assert!(result.rg_nm.is_none(), "default rg_nm must be None");
    }

    #[test]
    fn test_successful_batch_has_rg_nm_some() {
        // T1.4: a successful batch run should produce rg_nm = Some(value)
        // matching the underlying FraktalResult.rg (which is in nm).
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.results.len(), 1);
        let r = &out.results[0];
        assert!(
            r.fractal_dimension.is_some(),
            "analysis must succeed for rg_nm to be meaningful"
        );
        assert!(
            r.rg_nm.is_some(),
            "successful analysis must produce rg_nm = Some(_)"
        );
        let rg = r.rg_nm.unwrap();
        assert!(
            rg > 0.0,
            "rg_nm must be positive for a valid analysis, got {}",
            rg
        );
    }

    #[test]
    fn test_failed_image_has_rg_nm_none() {
        // T1.4: a failed image (e.g. all-white = no object pixels)
        // should produce rg_nm = None.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        let blank = Array2::<u8>::from_elem((64, 64), 255);
        let input = BatchInput {
            images: vec![good, blank],
            pixels_per_100nm: vec![50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.results.len(), 2);
        // First image succeeds → rg_nm = Some
        assert!(out.results[0].rg_nm.is_some(), "good image must have rg_nm");
        // Second image fails → rg_nm = None
        assert!(
            out.results[1].rg_nm.is_none(),
            "failed image must have rg_nm = None"
        );
    }

    // ── PYA-13: diagnostic fields in BatchImageResult ──────────────

    #[test]
    fn test_successful_batch_has_quality_converged() {
        // A successful analysis should produce quality = "converged"
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        let r = &out.results[0];
        assert!(r.fractal_dimension.is_some(), "analysis must succeed");
        assert_eq!(
            r.quality.as_deref(),
            Some("converged"),
            "successful analysis should be converged"
        );
        assert!(
            r.bisection_iterations.is_some(),
            "iterations must be surfaced"
        );
        assert!(r.bisection_residual.is_some(), "residual must be surfaced");
        assert!(r.df_estimate.is_some(), "df_estimate must be surfaced");
        assert!(r.failure_reason.is_none(), "no failure_reason on success");
    }

    #[test]
    fn test_failed_batch_has_quality_and_diagnostics() {
        // A blank image (no object) → failure path, but diagnostics populated
        let blank = Array2::<u8>::from_elem((64, 64), 255);
        let input = BatchInput {
            images: vec![blank],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed even with failed images");
        let r = &out.results[0];
        assert!(r.error.is_some(), "blank image should produce error");
        // Quality must be populated even on failure
        assert!(r.quality.is_some(), "quality must be populated on failure");
    }

    // ── Phase 2 (P2): ImageInputVariant + scientific PNG input ─────

    #[test]
    fn test_image_input_variant_default_is_presentation() {
        let variant = ImageInputVariant::default();
        assert_eq!(variant, ImageInputVariant::Presentation);
    }

    #[test]
    fn test_image_input_variant_debug_clone_copy() {
        let v = ImageInputVariant::Scientific;
        let v2 = v; // Copy
        let v3 = v.clone(); // Clone
        assert_eq!(v, v2);
        assert_eq!(v2, v3);
        assert_eq!(format!("{:?}", v), "Scientific");
    }

    #[test]
    fn test_input_variants_length_mismatch_rejected() {
        // T2.2: 3 images, 2 input_variants → error mentioning mismatch.
        let img = make_noise_image(40, 200);
        let input = BatchInput {
            images: vec![img.clone(), img.clone(), img],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![
                ImageInputVariant::Presentation,
                ImageInputVariant::Scientific,
            ],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let err = analyze_batch(input).unwrap_err();
        assert!(
            err.contains("input_variants"),
            "error should mention input_variants: {}",
            err
        );
    }

    /// T2.4: the Scientific variant analyses a true binary image without
    /// Otsu interfering.
    ///
    /// #493 corrected two things here. The doc used to claim the result was
    /// "identical to processing the same binary through Otsu"; it is not,
    /// because the Presentation path clips at 10..240 and a binary image is
    /// made of 0 and 255 — which is precisely why Scientific widens the
    /// window. And `dpo_hint` was 25 nm for a fixture whose monomers are
    /// 12 nm across (3 px radius at 50 px/100 nm); the analysis only
    /// "converged" under the old Ckf defect, which inflated the prefactor at
    /// Df -> 3 and manufactured a root.
    #[test]
    fn test_scientific_variant_skips_otsu_binary_image() {
        // Build a binary image: white circles on black background
        // (pixel values: 0 or 255 only — no anti-aliasing).
        let size = 64;
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let mut img = Array2::<u8>::from_elem((size, size), 0);
        for (cy, cx) in &centers {
            for i in 0..size {
                for j in 0..size {
                    let dy = i as f64 - *cy as f64;
                    let dx = j as f64 - *cx as f64;
                    if (dy * dy + dx * dx).sqrt() <= 3.0 {
                        img[[i, j]] = 255;
                    }
                }
            }
        }

        // #493: dpo_hint is the monomer diameter, and for THIS fixture it is
        // 12 nm, not 25 — the disks have radius 3 px, so 6 px across, and the
        // scale is 50 px per 100 nm. The old 25 contradicted the image it was
        // describing, and the analysis only "converged" because the Ckf defect
        // inflated the prefactor at Df -> 3 (kf(3) = 13.70 instead of 1.94),
        // manufacturing a root that the physics does not have. With the
        // corrected prefactor and a dpo that matches the fixture, the solve is
        // honest: Df = 2.66, kf = 2.11.
        let scientific = BatchInput {
            images: vec![img.clone()],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![ImageInputVariant::Scientific],
            autocalibrate_dpo: false,
            dpo_hint: 12.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(scientific).expect("scientific variant batch must succeed");
        assert_eq!(out.results.len(), 1);
        assert!(
            out.results[0].fractal_dimension.is_some(),
            "scientific variant should produce a valid Df, got error: {:?}",
            out.results[0].error
        );

        // The two variants are NOT interchangeable here, and that is the
        // point of the Scientific path rather than an accident: Presentation
        // analyses with the pixel window 10..240 (line 401), which on a TRUE
        // binary image clips away the very values the image is made of — 0
        // and 255. Scientific widens the window to 0..255 for exactly that
        // reason (see the comment above `let (image, pmin, pmax)`). Measured
        // on this fixture: Scientific solves to Df = 2.66, Presentation does
        // not converge at all. Asserting equality here would pin a claim the
        // code never makes; what is pinned is that the binary image survives
        // the Scientific path.
        // JD A-005: pin the numbers the comment above claims, not a band wide
        // enough to hold any plausible answer. These are what the corrected
        // engine solves for this fixture; under the old Ckf defect the
        // prefactor at Df -> 3 was 13.70 and the analysis "converged"
        // somewhere else entirely.
        let df = out.results[0].fractal_dimension.expect("Scientific must solve");
        let kf = out.results[0].prefactor.expect("Scientific must report kf");
        assert!(
            (df - 2.657).abs() < 1e-3,
            "Df should be 2.657 for this fixture, got {df}"
        );
        assert!(
            (kf - 2.112).abs() < 1e-3,
            "kf should be 2.112 for this fixture, got {kf}"
        );

        // And the other half of the claim: Presentation really does NOT
        // converge here, because its 10..240 window clips the 0 and 255 the
        // image is made of. If this ever starts converging, the comment
        // above is wrong and must be rewritten rather than this line
        // deleted.
        let presentation = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![ImageInputVariant::Presentation],
            autocalibrate_dpo: false,
            dpo_hint: 12.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let presentation_out = analyze_batch(presentation).expect("presentation variant batch must run");
        assert!(
            presentation_out.results[0].fractal_dimension.is_none(),
            "Presentation is expected not to converge on a clipped binary, got {:?}",
            presentation_out.results[0].fractal_dimension
        );
    }

    /// T2.6: Presentation variant with AA-halo image behaves exactly
    /// like before P2 — same as empty input_variants (backward compat).
    #[test]
    fn test_presentation_variant_unchanged_from_pre_p2() {
        // Standard TEM-style image (dark particles on light background
        // with soft edges = AA halo).
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);

        // Run with explicit Presentation variant.
        let input_explicit = BatchInput {
            images: vec![img.clone()],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![ImageInputVariant::Presentation],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out_explicit =
            analyze_batch(input_explicit).expect("explicit Presentation must succeed");

        // Run with empty input_variants (default path).
        let input_default = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out_default = analyze_batch(input_default).expect("default path must succeed");

        // Both must produce identical results.
        assert_eq!(
            out_explicit.results[0].fractal_dimension, out_default.results[0].fractal_dimension,
            "Presentation variant must produce same Df as default"
        );
        assert_eq!(
            out_explicit.results[0].prefactor, out_default.results[0].prefactor,
            "Presentation variant must produce same kf as default"
        );
    }

    /// T2.6 triangulation: autocalibrate path with Presentation handles
    /// AA-halo images (P1 changes are not affected by P2).
    #[test]
    fn test_presentation_autocalibrate_aa_halo_unchanged() {
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);

        let input = BatchInput {
            images: vec![img.clone(), img.clone(), img],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![
                ImageInputVariant::Presentation,
                ImageInputVariant::Presentation,
                ImageInputVariant::Presentation,
            ],
            autocalibrate_dpo: true,
            dpo_hint: 0.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("presentation autocalibrate must succeed");
        assert_eq!(
            out.autocalibrate_source,
            AutocalibrateSource::PerImage,
            "per-image calibration is the R3 contract (#433)"
        );
        // Per-image calibration: each result carries its own positive
        // dpo (the batch-level field is the starting hint, #433).
        for r in &out.results {
            assert!(r.dpo_used > 0.0, "per-image dpo must be positive");
        }
    }

    /// T2.4 triangulation: Scientific variant through autocalibrate path.
    #[test]
    fn test_scientific_variant_autocalibrate_path() {
        let size = 64;
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let mut img = Array2::<u8>::from_elem((size, size), 0);
        for (cy, cx) in &centers {
            for i in 0..size {
                for j in 0..size {
                    let dy = i as f64 - *cy as f64;
                    let dx = j as f64 - *cx as f64;
                    if (dy * dy + dx * dx).sqrt() <= 3.0 {
                        img[[i, j]] = 255;
                    }
                }
            }
        }

        // Autocalibrate with Scientific variant.
        let input = BatchInput {
            images: vec![img.clone(), img.clone(), img],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![
                ImageInputVariant::Scientific,
                ImageInputVariant::Scientific,
                ImageInputVariant::Scientific,
            ],
            autocalibrate_dpo: true,
            dpo_hint: 0.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("autocalibrate with scientific variant must succeed");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::PerImage);
        // Per-image calibration: each result carries its own positive
        // dpo (the batch-level field is the starting hint, #433).
        for r in &out.results {
            assert!(r.dpo_used > 0.0, "per-image dpo must be positive");
        }
    }

    #[test]
    fn test_input_variants_default_all_presentation() {
        // T2.2: when input_variants is empty, defaults to Presentation for all.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img.clone(), img],
            pixels_per_100nm: vec![50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out =
            analyze_batch(input).expect("empty input_variants should default to Presentation");
        assert_eq!(out.results.len(), 2);
    }

    #[test]
    fn test_batch_empty_input_rejected() {
        let input = BatchInput {
            images: vec![],
            pixels_per_100nm: vec![],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let err = analyze_batch(input).unwrap_err();
        assert!(err.contains("at least one image"));
    }

    #[test]
    fn test_batch_single_image_edge_case() {
        // N=1 with manual dpo — no autocalibrate path, no retry.
        let img = make_particle_image(40, &[(20, 20)], 5.0);
        let input = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 20.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.results.len(), 1);
        assert_eq!(out.results[0].index, 0);
        assert_eq!(out.dpo_used, 20.0);
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::Manual);
    }

    #[test]
    fn test_batch_autocalibrate_identical_images_share_calibration() {
        // R3 per-image (#433): every image calibrates its own dpo. With
        // identical images each calibration yields the same value — the
        // happy path degenerates to the old shared-dpo observable.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![good.clone(), good.clone(), good],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 0.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("per-image autocalibrate should work");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::PerImage);
        assert_eq!(out.results.len(), 3);
        // Identical images → identical per-image calibrations.
        for r in &out.results {
            assert!(r.dpo_used > 0.0, "per-image dpo must be positive");
            assert_eq!(r.dpo_used, out.results[0].dpo_used);
        }
    }

    #[test]
    fn test_batch_autocalibrate_noise_image_falls_back_to_hint() {
        // R3 per-image (#433): a noise image no longer poisons the
        // batch — it falls back to dpo_hint while its calibrable
        // sibling calibrates its own dpo. The old one-shot retry on
        // image[N/2] is superseded: every image gets its own chance.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        let bad = make_noise_image(64, 200);
        let input = BatchInput {
            images: vec![bad.clone(), good.clone(), bad],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("per-image calibration must not fail on noise");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::PerImage);
        // The good image calibrated its own positive dpo.
        assert!(out.results[1].dpo_used > 0.0);
        // The noise images fell back to the hint.
        assert!((out.results[0].dpo_used - 25.0).abs() < 1e-12);
        assert!((out.results[2].dpo_used - 25.0).abs() < 1e-12);
    }

    #[test]
    fn test_batch_autocalibrate_all_noise_completes_with_hint_fallback() {
        // R3 per-image (#433): double calibration failure no longer
        // errors the batch — each unresolvable image falls back to the
        // hint and the batch completes (the images will fail in the
        // analyzer with captured per-image errors, not a batch error).
        let bad = make_noise_image(64, 200);
        let input = BatchInput {
            images: vec![bad.clone(), bad.clone(), bad.clone(), bad],
            pixels_per_100nm: vec![50.0, 50.0, 50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("per-image fallback must complete the batch");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::PerImage);
        assert_eq!(out.results.len(), 4);
        for r in &out.results {
            assert!((r.dpo_used - 25.0).abs() < 1e-12);
        }
    }

    #[test]
    fn test_batch_per_image_error_does_not_fail_batch() {
        // Batch of 3: images 0 and 2 have clusters, image 1 is blank.
        // The blank one's analyzer call fails ("No object pixels
        // found"); the batch still returns 3 entries.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        // Fully light image — segmentation produces zero object pixels.
        let blank = Array2::<u8>::from_elem((64, 64), 255);

        let input = BatchInput {
            images: vec![good.clone(), blank, good],
            pixels_per_100nm: vec![50.0, 50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("per-image failure must not kill the batch");
        assert_eq!(out.results.len(), 3);
        assert_eq!(out.results[1].index, 1);
        assert!(
            out.results[1].error.is_some(),
            "image 1 should have a captured error"
        );
        assert!(out.results[1].fractal_dimension.is_none());
        // Indices preserved and stable.
        assert_eq!(out.results[0].index, 0);
        assert_eq!(out.results[2].index, 2);
    }

    #[test]
    fn test_autocalibrate_source_image_index() {
        assert_eq!(AutocalibrateSource::Manual.image_index(10), None);
        assert_eq!(AutocalibrateSource::Image0.image_index(10), Some(0));
        assert_eq!(AutocalibrateSource::ImageNHalf.image_index(10), Some(5));
        assert_eq!(AutocalibrateSource::ImageNHalf.image_index(3), Some(1));
    }

    // ── Phase 2: per-image scale tests ─────────────────────────────

    #[test]
    fn test_vec_scale_per_image_used() {
        // T2.1 + T2.3: 3 images with 3 different scales.
        // Each image should use its OWN pixels_per_100nm for the
        // analyzer (npix field in params). We verify by checking that
        // per-image `pixels_per_100nm_used` reflects each scale.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let scales = vec![30.0, 50.0, 70.0];
        let input = BatchInput {
            images: vec![img.clone(), img.clone(), img],
            pixels_per_100nm: scales.clone(),
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("per-image scale batch must succeed");
        assert_eq!(out.results.len(), 3);
        // Each result must report the scale that was used for that image.
        assert_eq!(out.results[0].pixels_per_100nm_used, 30.0);
        assert_eq!(out.results[1].pixels_per_100nm_used, 50.0);
        assert_eq!(out.results[2].pixels_per_100nm_used, 70.0);
    }

    #[test]
    fn test_length_mismatch_rejected() {
        // T2.4: 3 images with 2 scales → descriptive error.
        let img = make_noise_image(40, 200);
        let input = BatchInput {
            images: vec![img.clone(), img.clone(), img],
            pixels_per_100nm: vec![30.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let err = analyze_batch(input).unwrap_err();
        assert!(
            err.contains("mismatch"),
            "expected 'mismatch' in error: {}",
            err
        );
        assert!(
            err.contains("3") && err.contains("2"),
            "expected image count (3) and scale count (2) in error: {}",
            err
        );
    }

    #[test]
    fn test_broadcast_single_scale_to_all_images() {
        // T2.2: pass single f64 via broadcast wrapper, verify all images
        // use the same scale internally.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let out = analyze_batch_broadcast(
            vec![img.clone(), img.clone(), img],
            42.5,
            false,
            25.0,
            BatchAlgorithm::Granulated2012,
        )
        .expect("broadcast batch must succeed");

        assert_eq!(out.results.len(), 3);
        for r in &out.results {
            assert_eq!(
                r.pixels_per_100nm_used, 42.5,
                "broadcast must expand single scale to all images"
            );
        }
    }

    #[test]
    fn test_per_image_scale_changes_bisection_result() {
        // T2.5 scenario: same image analyzed with very different scales
        // should produce different fractal dimension results, because
        // the scale (npix) changes the bisection parameters.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);

        // Run same image with two very different scales.
        let input_low = BatchInput {
            images: vec![img.clone()],
            pixels_per_100nm: vec![20.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let input_high = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![80.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out_low = analyze_batch(input_low).expect("low-scale batch");
        let out_high = analyze_batch(input_high).expect("high-scale batch");

        // With the same dpo but very different scales, the internal
        // dpo_pixels = dpo * pixels_per_100nm / escala differs
        // significantly, affecting the bisection coverage and thus Df.
        // We just assert they are NOT equal (different scales →
        // different analysis).
        let df_low = out_low.results[0].fractal_dimension;
        let df_high = out_high.results[0].fractal_dimension;
        // At least one must succeed for meaningful comparison.
        assert!(
            df_low.is_some() || df_high.is_some(),
            "at least one scale must produce a valid Df"
        );
        if let (Some(dfl), Some(dfh)) = (df_low, df_high) {
            assert!(
                (dfl - dfh).abs() > 1e-6,
                "different scales should produce different Df: low={} high={}",
                dfl,
                dfh
            );
        }
    }

    // ── #433 Phase 0 / A1: per-image dpo autocalibration ────────────

    /// The SAME physical particles rendered at two scales (#433
    /// round-1 JD fix, JD-A-009): particles with a physical dpo of
    /// 3 nm. At 400 px/100nm (0.25 nm/px) that is a 6-px radius; at
    /// 200 px/100nm (0.5 nm/px) a 3-px radius. Per-image calibration
    /// must recover the SAME dpo (~3 nm) from BOTH rasterizations —
    /// the pin that scale is respected per image (applying image[0]'s
    /// scale to the low-res one would report ~6 nm).
    fn make_same_particles_two_scales() -> (Array2<u8>, Array2<u8>, f64, f64) {
        // 4x4 grid, 16-px spacing: radius 6 (high) / 3 (low) both
        // resolve without overlap (2r < spacing at both scales).
        let centers: Vec<(usize, usize)> = (0..4)
            .flat_map(|r| (0..4).map(move |c| (8 + r * 16, 8 + c * 16)))
            .collect();
        let high_res = make_particle_image(64, &centers, 6.0);
        let low_res = make_particle_image(64, &centers, 3.0);
        (high_res, low_res, 400.0, 200.0)
    }

    #[test]
    fn test_autocalibrate_uses_per_image_dpo() {
        // The SAME physical particles (dpo = 3 nm) rasterized at 400 and
        // 200 px/100nm. Per-image calibration must recover the same
        // physical dpo from both (#433 round-1 JD fix, JD-A-009): this
        // fails if the engine applies one image's scale to the other
        // (the low-res one would report ~6 nm) and if it returns the
        // hint (25.0) instead of a calibration.
        let (high_res, low_res, scale_hi, scale_lo) = make_same_particles_two_scales();
        let input = BatchInput {
            images: vec![high_res, low_res],
            pixels_per_100nm: vec![scale_hi, scale_lo],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.results.len(), 2);
        let d0 = out.results[0].dpo_used;
        let d1 = out.results[1].dpo_used;
        // Both calibrations recover the physical dpo ~3 nm (detector
        // tolerance: within 50% of 3.0), NOT the hint, NOT each
        // other's scale.
        for (name, d) in [("high-res", d0), ("low-res", d1)] {
            assert!(
                (d - 3.0).abs() <= 1.5,
                "{} calibration must recover the physical dpo (~3 nm), got {}",
                name,
                d
            );
            assert!(
                (d - 25.0).abs() > 1e-9,
                "{} calibration must not be the hint fallback",
                name
            );
        }
    }

    #[test]
    fn test_autocalibrate_source_reports_per_image() {
        // With per-image calibration the batch-level source becomes
        // PerImage (each image calibrated its own dpo).
        let (high_res, low_res, scale_hi, scale_lo) = make_same_particles_two_scales();
        let input = BatchInput {
            images: vec![high_res, low_res],
            pixels_per_100nm: vec![scale_hi, scale_lo],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::PerImage);
    }

    #[test]
    fn test_manual_mode_unchanged_by_per_image_calibration() {
        // autocalibrate_dpo=false keeps the exact previous behavior:
        // dpo_hint applied to every image, source Manual.
        let (high_res, low_res, scale_hi, scale_lo) = make_same_particles_two_scales();
        let input = BatchInput {
            images: vec![high_res, low_res],
            pixels_per_100nm: vec![scale_hi, scale_lo],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert_eq!(out.autocalibrate_source, AutocalibrateSource::Manual);
        assert!((out.dpo_used - 25.0).abs() < 1e-12);
        for r in &out.results {
            assert!((r.dpo_used - 25.0).abs() < 1e-12);
        }
    }

    #[test]
    fn test_autocalibrate_unresolvable_image_without_hint_names_the_cause() {
        // #433 round-1 JD fix (JD-B-008): an image whose particles
        // cannot be resolved AND no valid dpo_hint — the per-image
        // error must NAME the cause (calibration failed, no hint),
        // not the opaque NaN-path error a dpo=0 analyzer run produced.
        let bad = make_noise_image(64, 200);
        let input = BatchInput {
            images: vec![bad],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 0.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must complete per-image");
        let r = &out.results[0];
        let err = r.error.as_deref().unwrap_or("");
        assert!(
            err.contains("autocalibration failed"),
            "error must name the calibration failure: got {err:?}"
        );
        assert!(
            err.contains("dpo_hint"),
            "error must point at the missing hint: got {err:?}"
        );
    }

    #[test]
    fn test_autocalibrate_unresolvable_image_falls_back_to_hint() {
        // An image whose particles cannot be resolved (noise) must not
        // kill the batch nor the sibling image: per-image calibration
        // falls back to dpo_hint for that image and the batch source
        // still reflects calibration where it worked.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        let noise = make_noise_image(64, 200);
        let input = BatchInput {
            images: vec![good, noise],
            pixels_per_100nm: vec![400.0, 400.0],
            input_variants: vec![],
            autocalibrate_dpo: true,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        // The noise image falls back to the hint.
        assert!((out.results[1].dpo_used - 25.0).abs() < 1e-12);
        // The good image calibrated its own dpo (different from hint in
        // pixels at this scale — the visual estimator sees 6px-radius
        // particles at 400px/100nm).
        assert!(out.results[0].dpo_used > 0.0);
    }

    // ── #449: npo_corrected in the batch path ───────────────────────

    #[test]
    fn test_granulated_success_npo_corrected() {
        // #449: a successful granulated-2012 analysis must expose the
        // scale-free correction of the reported visual count (Some when
        // in-domain), and must NOT alter n_particles_counted.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        let r = &out.results[0];
        assert!(r.fractal_dimension.is_some(), "analysis must succeed");
        // npo_visual unchanged (contract: additive fields only)
        let visual = r.n_particles_counted.expect("visual count present");
        // correction present and positive (fixture is in-domain)
        let corrected = r.npo_corrected.expect("in-domain fixture must correct");
        assert!(corrected > 0.0, "corrected count must be positive");
        assert_ne!(
            corrected, visual as f64,
            "fixture correction must actually differ from the raw count"
        );
    }

    #[test]
    fn test_voxel_batch_npo_corrected_is_none() {
        // The correction is calibrated for granulated-2012 only.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img],
            pixels_per_100nm: vec![50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Voxel2018,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert!(
            out.results[0].npo_corrected.is_none(),
            "voxel-2018 must report npo_corrected = None (uncalibrated)"
        );
    }

    #[test]
    fn test_failed_image_npo_corrected_is_none() {
        // A failed image must never carry a correction — the fix applies
        // only to successful analyses (npo_limit stays the only rejection).
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let good = make_particle_image(64, &centers, 3.0);
        let blank = Array2::<u8>::from_elem((64, 64), 255);
        let input = BatchInput {
            images: vec![good, blank],
            pixels_per_100nm: vec![50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert!(
            out.results[1].npo_corrected.is_none(),
            "failed image must have npo_corrected = None"
        );
    }

    #[test]
    fn test_npo_corrected_mean_aggregates_and_is_none_when_empty() {
        // #449 contract: batch-level view-mean aggregate over the images
        // that carry a correction; None when none do.
        let centers: Vec<(usize, usize)> = (0..6)
            .flat_map(|r| (0..6).map(move |c| (8 + r * 8, 8 + c * 8)))
            .collect();
        let img_a = make_particle_image(64, &centers, 3.0);
        let img_b = make_particle_image(64, &centers, 3.0);
        let input = BatchInput {
            images: vec![img_a, img_b],
            pixels_per_100nm: vec![50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        let vals: Vec<f64> =
            out.results.iter().filter_map(|r| r.npo_corrected).collect();
        let mean = out.npo_corrected_mean.expect("two good images -> mean");
        assert_eq!(vals.len(), 2, "both images must carry the correction");
        assert!((mean - vals.iter().sum::<f64>() / 2.0).abs() < 1e-12);

        // All-failed batch -> None
        let blank_a = Array2::<u8>::from_elem((64, 64), 255);
        let blank_b = Array2::<u8>::from_elem((64, 64), 255);
        let input = BatchInput {
            images: vec![blank_a, blank_b],
            pixels_per_100nm: vec![50.0, 50.0],
            input_variants: vec![],
            autocalibrate_dpo: false,
            dpo_hint: 25.0,
            algorithm: BatchAlgorithm::Granulated2012,
        };
        let out = analyze_batch(input).expect("batch must succeed");
        assert!(
            out.npo_corrected_mean.is_none(),
            "no corrected images -> npo_corrected_mean = None"
        );
    }

    #[test]
    fn test_batch_image_result_default_npo_corrected_is_none() {
        let result = BatchImageResult {
            index: 0,
            fractal_dimension: None,
            prefactor: None,
            r_squared: None,
            n_particles_counted: None,
            dpo_used: 0.0,
            pixels_per_100nm_used: 0.0,
            error: None,
            rg_nm: None,
            quality: None,
            bisection_iterations: None,
            bisection_residual: None,
            failure_reason: None,
            df_estimate: None,
            npo_corrected: None,
        };
        assert!(result.npo_corrected.is_none(), "default must be None");
    }
}
