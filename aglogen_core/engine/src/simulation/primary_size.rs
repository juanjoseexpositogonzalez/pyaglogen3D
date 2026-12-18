//! Per-primary size distribution (#460).
//!
//! One `PrimarySizeDistribution` replaces the legacy `radius_min`/`radius_max`
//! uniform-only mechanism AND the PYA-15 per-run `DpoDistribution` as the
//! primary-particle size mechanism: the distribution is sampled **per
//! primary particle** (real polydispersity), in engine units (radius ~1.0;
//! nm conversion lives at the read boundaries).
//!
//! - `Fixed`: monodisperse — every primary gets `value` (bit-for-bit legacy
//!   when `value == radius_min == radius_max`).
//! - `Normal`: truncated Gaussian per primary, bounded to
//!   [mean - 3*std, mean + 3*std].
//! - `Uniform`: per-primary sample over [min, max].
//!
//! `TargetKfDistribution` (PYA-15) keeps its per-run semantics — kf is a
//! model parameter, one per run by nature — and gains the input-spec
//! reporting of #460 S3.

use rand::Rng;
use rand_distr::{Distribution, StandardNormal};

/// Per-primary radius distribution, engine units (#460 S4/S5).
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum PrimarySizeDistribution {
    /// Monodisperse — always `value`.
    Fixed { value: f64 },
    /// Truncated Gaussian N(mean, std) bounded to [mean - 3*std, mean + 3*std].
    Normal { mean: f64, std: f64 },
    /// Per-primary uniform sample over [min, max].
    Uniform { min: f64, max: f64 },
}

impl Default for PrimarySizeDistribution {
    fn default() -> Self {
        PrimarySizeDistribution::Fixed { value: 1.0 }
    }
}

impl PrimarySizeDistribution {
    /// Sample ONE primary's radius. Called once per primary particle.
    pub fn sample_radius<R: Rng>(&self, rng: &mut R) -> f64 {
        match self {
            Self::Fixed { value } => *value,
            Self::Normal { mean, std } => sample_truncated_normal(rng, *mean, *std),
            Self::Uniform { min, max } => rng.gen_range(*min..=*max),
        }
    }

    /// The radius a scalar consumer should use when it cannot sample
    /// per-primary (defaults/estimates): the distribution's center.
    pub fn center(&self) -> f64 {
        match self {
            Self::Fixed { value } => *value,
            Self::Normal { mean, std } => *mean,
            Self::Uniform { min, max } => (min + max) / 2.0,
        }
    }

    /// Monodisperse iff every sample equals `center()` (Fixed, or a
    /// degenerate Normal/Uniform): the legacy `is_polydisperse` semantics.
    pub fn is_polydisperse(&self) -> bool {
        match self {
            Self::Fixed { .. } => false,
            Self::Normal { mean, std } => *std > 1e-10,
            Self::Uniform { min, max } => (max - min).abs() > 1e-10,
        }
    }

    /// Reject the configurations `sample_radius` cannot serve (#292 class:
    /// `gen_range` panics on an empty range and the panic reaches Python as
    /// a `PanicException` no `except Exception` catches).
    pub fn validate(&self) -> Result<(), String> {
        match self {
            Self::Fixed { value } => {
                if !value.is_finite() || *value <= 0.0 {
                    return Err(format!(
                        "primary size: fixed value must be positive, got {value}"
                    ));
                }
            }
            Self::Normal { mean, std } => {
                if !mean.is_finite() || !std.is_finite() || *mean <= 0.0 || *std < 0.0 {
                    return Err(format!(
                        "primary size: normal mean must be positive and std non-negative (mean {mean}, std {std})"
                    ));
                }
                // The truncated normal samples inside [mean - 3*std,
                // mean + 3*std]; once 3*std >= mean that window reaches
                // zero and non-positive radii become possible. Fixed and
                // Uniform already refuse non-positive sizes — Normal must
                // not be the hole (#460).
                if 3.0 * *std >= *mean {
                    return Err(format!(
                        "primary size: normal 3*std must stay below mean so the truncated support [mean-3*std, mean+3*std] stays positive (mean {mean}, std {std})"
                    ));
                }
            }
            Self::Uniform { min, max } => {
                if !min.is_finite() || !max.is_finite() || *min <= 0.0 || min > max {
                    return Err(format!(
                        "primary size: uniform range must be positive and non-empty (min {min}, max {max})"
                    ));
                }
            }
        }
        Ok(())
    }
}

/// Sample from a truncated Normal bounded to [mean - 3*std, mean + 3*std].
///
/// Draws from StandardNormal, scales by `std` and shifts by `mean`.
/// If the sample falls outside bounds, re-draws up to 10 times.
/// After 10 failed attempts, returns `mean` as a safe fallback.
/// (Same policy as `dpo_distribution::sample_truncated_normal`.)
fn sample_truncated_normal<R: Rng>(rng: &mut R, mean: f64, std: f64) -> f64 {
    let lower = mean - 3.0 * std;
    let upper = mean + 3.0 * std;
    for _ in 0..10 {
        let z: f64 = StandardNormal.sample(rng);
        let x = mean + std * z;
        if x >= lower && x <= upper {
            return x;
        }
    }
    mean
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::rng::create_rng;

    // ── sampling semantics (#460 S4: per-primary real polydispersity) ──

    #[test]
    fn test_fixed_is_monodisperse_and_exact() {
        let dist = PrimarySizeDistribution::Fixed { value: 1.0 };
        let mut rng = create_rng(42);
        for _ in 0..100 {
            assert_eq!(dist.sample_radius(&mut rng), 1.0);
        }
        assert!(!dist.is_polydisperse());
        assert_eq!(dist.center(), 1.0);
    }

    #[test]
    fn normal_with_support_crossing_zero_is_refused() {
        // The truncated normal samples inside [mean - 3*std, mean + 3*std];
        // once 3*std >= mean that window includes non-positive radii.
        // Fixed and Uniform already refuse non-positive sizes — Normal must
        // not be the hole (#460, found during T4 frontend exploration).
        let bad = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 0.4,
        };
        assert!(bad.validate().is_err(), "3*std >= mean must be refused");

        let edge = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 1.0 / 3.0,
        };
        assert!(
            edge.validate().is_err(),
            "the strict edge 3*std == mean is refused too (the window would touch zero)"
        );
    }

    #[test]
    fn normal_just_inside_the_edge_keeps_every_sample_positive() {
        let dist = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 0.32,
        };
        assert!(dist.validate().is_ok());
        let mut rng = create_rng(7);
        for _ in 0..10_000 {
            let r = dist.sample_radius(&mut rng);
            assert!(r > 0.0, "sampled radius {r} must stay positive");
        }
    }

    #[test]
    fn test_normal_samples_vary_within_bounds() {
        // Real polydispersity: distinct samples across primaries.
        let dist = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 0.1,
        };
        let mut rng = create_rng(42);
        let mut distinct = std::collections::HashSet::new();
        for _ in 0..500 {
            let r = dist.sample_radius(&mut rng);
            assert!(
                (0.7..=1.3).contains(&r),
                "sample {r} outside [mean-3*std, mean+3*std]"
            );
            distinct.insert(r.to_bits());
        }
        assert!(dist.is_polydisperse());
        assert!(
            distinct.len() > 400,
            "expected per-primary variation, got {}",
            distinct.len()
        );
    }

    #[test]
    fn test_uniform_samples_vary_within_range() {
        let dist = PrimarySizeDistribution::Uniform { min: 0.8, max: 1.2 };
        let mut rng = create_rng(7);
        let mut min_seen = f64::INFINITY;
        let mut max_seen = f64::NEG_INFINITY;
        for _ in 0..500 {
            let r = dist.sample_radius(&mut rng);
            assert!((0.8..=1.2).contains(&r));
            min_seen = min_seen.min(r);
            max_seen = max_seen.max(r);
        }
        assert!(dist.is_polydisperse());
        assert!(
            max_seen - min_seen > 0.1,
            "expected spread, got [{min_seen}, {max_seen}]"
        );
        assert_eq!(dist.center(), 1.0);
    }

    #[test]
    fn test_degenerate_distributions_are_monodisperse() {
        let n = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 0.0,
        };
        let u = PrimarySizeDistribution::Uniform { min: 1.0, max: 1.0 };
        assert!(!n.is_polydisperse());
        assert!(!u.is_polydisperse());
    }

    #[test]
    fn test_reproducible_per_seed() {
        let dist = PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: 0.1,
        };
        let mut a = create_rng(123);
        let mut b = create_rng(123);
        for _ in 0..50 {
            assert_eq!(a.gen::<f64>(), b.gen::<f64>());
        }
        let _ = dist.sample_radius(&mut a); // (distribution unused in this pin)
    }

    // ── validate: #292 class — bad configs must Err, never panic ──

    #[test]
    fn test_validate_rejects_bad_configs() {
        assert!(PrimarySizeDistribution::Fixed { value: 0.0 }
            .validate()
            .is_err());
        assert!(PrimarySizeDistribution::Fixed { value: -1.0 }
            .validate()
            .is_err());
        assert!(PrimarySizeDistribution::Uniform { min: 1.2, max: 0.8 }
            .validate()
            .is_err());
        assert!(PrimarySizeDistribution::Uniform { min: 0.0, max: 1.0 }
            .validate()
            .is_err());
        assert!(PrimarySizeDistribution::Normal {
            mean: -1.0,
            std: 0.1
        }
        .validate()
        .is_err());
        assert!(PrimarySizeDistribution::Normal {
            mean: 1.0,
            std: -0.1
        }
        .validate()
        .is_err());
    }

    #[test]
    fn test_validate_accepts_good_configs() {
        assert!(PrimarySizeDistribution::Fixed { value: 1.0 }
            .validate()
            .is_ok());
        assert!(PrimarySizeDistribution::Normal {
            mean: 20.0,
            std: 5.0
        }
        .validate()
        .is_ok());
        assert!(PrimarySizeDistribution::Uniform {
            min: 15.0,
            max: 25.0
        }
        .validate()
        .is_ok());
    }
}
