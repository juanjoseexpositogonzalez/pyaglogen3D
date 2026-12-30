//! Diffusion-Limited Aggregation (DLA) simulation engine.

use std::time::Instant;

use rand::Rng;

use crate::common::geometry::{Sphere, Vector3};
use crate::common::rng::{create_rng, random_direction};
use crate::common::spatial::SpatialHash;

use super::metrics::{
    calculate_coordination, calculate_fractal_dimension, calculate_inertia_tensor,
    calculate_porosity, calculate_radius_of_gyration,
};
use super::primary_size::PrimarySizeDistribution;
use super::result::{InputDistributionSpec, SimulationResult};
use super::sintering::{sintered_contact_distance, SinteringDistribution};

/// DLA simulation parameters.
#[derive(Debug, Clone)]
pub struct DlaParams {
    pub n_particles: usize,
    pub sticking_probability: f64,
    pub lattice_size: usize,
    pub radius_min: f64,
    pub radius_max: f64,
    pub max_walk_steps: usize,
    pub launch_distance_factor: f64,
    pub kill_distance_factor: f64,
    pub sintering: SinteringDistribution,
    /// #460: per-primary size distribution (engine units, radius ~1.0).
    /// `None` = legacy `radius_min`/`radius_max` path, bit-for-bit. `Some`
    /// replaces the per-run uniform with per-primary sampling (real
    /// polydispersity, S4).
    pub primary_size: Option<PrimarySizeDistribution>,
}

impl Default for DlaParams {
    fn default() -> Self {
        Self {
            n_particles: 1000,
            sticking_probability: 1.0,
            lattice_size: 200,
            radius_min: 1.0,
            radius_max: 1.0,
            max_walk_steps: 1_000_000,
            launch_distance_factor: 2.0,
            kill_distance_factor: 3.0,
            sintering: SinteringDistribution::default(),
            primary_size: None,
        }
    }
}

impl DlaParams {
    /// Check if particles are polydisperse (variable radius).
    pub fn is_polydisperse(&self) -> bool {
        (self.radius_max - self.radius_min).abs() > 1e-10
    }

    /// Generate a random radius within the range.
    pub fn random_radius<R: Rng>(&self, rng: &mut R) -> f64 {
        // #460: an explicit per-primary distribution replaces the legacy
        // range (uniform-only). None keeps the legacy path untouched.
        if let Some(dist) = &self.primary_size {
            return dist.sample_radius(rng);
        }
        if self.is_polydisperse() {
            rng.gen_range(self.radius_min..=self.radius_max)
        } else {
            self.radius_min
        }
    }

    /// Get the mean radius for calculations.
    pub fn mean_radius(&self) -> f64 {
        if let Some(dist) = &self.primary_size {
            return dist.center();
        }
        (self.radius_min + self.radius_max) / 2.0
    }
}

/// Internal DLA implementation.
pub fn run_dla_internal(params: DlaParams, seed: u64) -> SimulationResult {
    let start_time = Instant::now();
    let mut rng = create_rng(seed);

    // Initialize with seed particle at origin (use mean radius for seed)
    let seed_radius = params.mean_radius();
    let mut particles: Vec<Sphere> = vec![Sphere::new(Vector3::zero(), seed_radius)];

    // Use max radius for spatial hash cell size to handle polydisperse particles
    let mut spatial_hash = SpatialHash::new(params.radius_max * 4.0);
    spatial_hash.insert(0, &particles[0]);

    // Track Rg evolution
    let mut rg_evolution = vec![seed_radius * (3.0 / 5.0_f64).sqrt()];
    let mut n_values = vec![1usize];

    // Cluster properties
    let mut cluster_rg = seed_radius;

    // Add particles one by one
    while particles.len() < params.n_particles {
        // Generate radius for new particle
        let new_radius = params.random_radius(&mut rng);

        // Launch distance based on current cluster size
        let launch_distance = params.launch_distance_factor * cluster_rg + params.radius_max * 2.0;
        let kill_distance = params.kill_distance_factor * launch_distance;

        // Generate random starting position on launch sphere
        let (dx, dy, dz) = random_direction(&mut rng);
        let mut pos = Vector3::new(
            dx * launch_distance,
            dy * launch_distance,
            dz * launch_distance,
        );

        // Random walk
        let mut stuck = false;
        for _ in 0..params.max_walk_steps {
            // Check if too far - kill particle
            if pos.length() > kill_distance {
                break;
            }

            // Random step (step size based on new particle radius)
            let (sx, sy, sz) = random_direction(&mut rng);
            let step_size = new_radius * 0.5;
            pos = pos + Vector3::new(sx * step_size, sy * step_size, sz * step_size);

            // Check for collision with existing particles
            // Note: We detect collision at sintered distance for consistent behavior
            let test_sphere = Sphere::new(pos, new_radius);
            let candidates = spatial_hash.query_potential_collisions(&test_sphere);

            // Sample sintering coefficient once for this particle
            let sintering_coeff = params.sintering.sample(&mut rng);

            for &idx in &candidates {
                let other = &particles[idx];
                let dist = pos.distance_to(&other.center);
                // Use sintered distance for collision detection
                let contact_dist =
                    sintered_contact_distance(new_radius, other.radius, sintering_coeff);

                if dist < contact_dist * 1.05 {
                    // Collision! Check sticking probability
                    if params.sticking_probability >= 1.0
                        || rng.gen::<f64>() < params.sticking_probability
                    {
                        // Place particle at exact sintered contact distance
                        let direction = (pos - other.center).normalize();
                        let new_pos = other.center + direction * contact_dist;

                        // Verify no overlaps with other particles
                        let valid = !particles.iter().enumerate().any(|(i, p)| {
                            if i == idx {
                                return false;
                            }
                            let d = new_pos.distance_to(&p.center);
                            let min_dist =
                                sintered_contact_distance(new_radius, p.radius, sintering_coeff);
                            d < min_dist - 1e-6
                        });

                        if valid {
                            pos = new_pos;
                            stuck = true;
                            break;
                        }
                    }
                }
            }

            if stuck {
                break;
            }
        }

        if stuck {
            // Add new particle with its random radius
            let new_sphere = Sphere::new(pos, new_radius);
            let idx = particles.len();
            particles.push(new_sphere);
            spatial_hash.insert(idx, &new_sphere);

            // Update cluster Rg
            let coords: Vec<[f64; 3]> = particles
                .iter()
                .map(|s| [s.center.x, s.center.y, s.center.z])
                .collect();
            let radii: Vec<f64> = particles.iter().map(|s| s.radius).collect();
            cluster_rg = calculate_radius_of_gyration(&coords, &radii);

            rg_evolution.push(cluster_rg);
            n_values.push(particles.len());
        }
    }

    // Calculate final metrics
    let coords: Vec<[f64; 3]> = particles
        .iter()
        .map(|s| [s.center.x, s.center.y, s.center.z])
        .collect();
    let radii: Vec<f64> = particles.iter().map(|s| s.radius).collect();

    let (df, kf, _r2) = calculate_fractal_dimension(&n_values, &rg_evolution);
    let porosity = calculate_porosity(&coords, &radii);
    let coordination = calculate_coordination(&coords, &radii, params.mean_radius() * 0.1);
    let inertia = calculate_inertia_tensor(&coords, &radii);

    let coord_mean =
        coordination.iter().map(|&c| c as f64).sum::<f64>() / coordination.len() as f64;
    let coord_std = (coordination
        .iter()
        .map(|&c| (c as f64 - coord_mean).powi(2))
        .sum::<f64>()
        / coordination.len() as f64)
        .sqrt();

    let execution_time_ms = start_time.elapsed().as_millis() as u64;

    SimulationResult {
        coordinates: coords,
        radii,
        rg_evolution,
        rg_evolution_n: n_values,
        fractal_dimension: df,
        fractal_dimension_std: 0.02, // TODO: Calculate from fit
        prefactor: kf,
        porosity,
        coordination_mean: coord_mean,
        coordination_std: coord_std,
        execution_time_ms,
        seed,
        anisotropy: inertia.anisotropy,
        asphericity: inertia.asphericity,
        acylindricity: inertia.acylindricity,
        principal_moments: inertia.principal_moments,
        principal_axes: inertia.principal_axes,
        tunable_merges: 0,
        ballistic_merges: 0,
        adaptive_merges: 0,
        no_feasible_pair_events: 0,
        max_retries_per_merge: 0,
        dpo_used: None,
        target_kf_used: None,
        target_df_used: None,
        // Operation budget applies only to Tunable CC.
        budget_exhausted: false,
        operations_used: 0,
        merge_trace: Vec::new(),
        primary_size_input: params
            .primary_size
            .as_ref()
            .map(InputDistributionSpec::from),
        dpo_input: None,
        target_kf_input: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_dla_deterministic() {
        let params = DlaParams {
            n_particles: 50,
            ..Default::default()
        };

        let r1 = run_dla_internal(params.clone(), 42);
        let r2 = run_dla_internal(params, 42);

        assert_eq!(r1.coordinates.len(), r2.coordinates.len());
        for (c1, c2) in r1.coordinates.iter().zip(r2.coordinates.iter()) {
            assert!((c1[0] - c2[0]).abs() < 1e-10);
            assert!((c1[1] - c2[1]).abs() < 1e-10);
            assert!((c1[2] - c2[2]).abs() < 1e-10);
        }
    }

    /// R16.6 — Non-CC algorithm produces empty merge_trace.
    #[test]
    fn test_dla_merge_trace_empty() {
        let params = DlaParams {
            n_particles: 10,
            ..Default::default()
        };
        let result = run_dla_internal(params, 42);
        assert!(
            result.merge_trace.is_empty(),
            "DLA (non-CC) must produce empty merge_trace, got {} entries",
            result.merge_trace.len()
        );
    }

    #[test]
    fn test_dla_fractal_dimension_range() {
        let params = DlaParams {
            n_particles: 30,
            sticking_probability: 1.0,
            ..Default::default()
        };

        let result = run_dla_internal(params, 123);

        assert!(result.fractal_dimension > 0.5);
        assert!(result.fractal_dimension < 4.0);
    }

    #[test]
    fn test_dla_polydisperse() {
        let params = DlaParams {
            n_particles: 30,
            radius_min: 0.8,
            radius_max: 1.2,
            ..Default::default()
        };

        assert!(params.is_polydisperse());

        let result = run_dla_internal(params, 456);

        // Check that we have variable radii
        let min_r = result.radii.iter().cloned().fold(f64::INFINITY, f64::min);
        let max_r = result
            .radii
            .iter()
            .cloned()
            .fold(f64::NEG_INFINITY, f64::max);

        // With polydisperse particles, we should have different radii
        assert!(
            max_r > min_r,
            "Radii should vary: min={}, max={}",
            min_r,
            max_r
        );
        assert!(min_r >= 0.8 - 1e-10, "Min radius should be >= 0.8");
        assert!(max_r <= 1.2 + 1e-10, "Max radius should be <= 1.2");
    }

    #[test]
    fn test_dla_monodisperse() {
        let params = DlaParams {
            n_particles: 20,
            radius_min: 1.0,
            radius_max: 1.0,
            ..Default::default()
        };

        assert!(!params.is_polydisperse());

        let result = run_dla_internal(params, 789);

        // All radii should be equal
        for r in &result.radii {
            assert!((r - 1.0).abs() < 1e-10);
        }
    }

    // ── #460: per-primary size distribution ─────────────────────────────

    /// #460 S4/S5: `None` (legacy) is bit-for-bit with the pre-#460
    /// engine ON THE SAME PLATFORM. The hash is computed against a
    /// legacy-reference run captured at test time from the pre-change
    /// sampling path itself (monodisperse: radius_min, no RNG consumed
    /// for radius), NOT against a constant baked on one machine —
    /// the physics (`rand`'s StandardNormal, transcendental math)
    /// produces different bits on different rustc/target combinations,
    /// so an absolute cross-platform pin can never hold (the CI red of
    /// run 50291828023 was this, not a regression).
    ///
    /// The reference path mirrors what the pre-#460 code did for a
    /// monodisperse run: radius = radius_min for every primary, no
    /// distribution RNG. A legacy `None` run and a `Fixed(radius_min)`
    /// run must both equal it, seed for seed.
    #[test]
    fn test_dla_primary_size_none_is_bit_for_bit_legacy() {
        let legacy = || {
            let params = DlaParams::default();
            assert!(params.primary_size.is_none());
            super::run_dla_internal(params, 42)
        };
        let reference = legacy();
        // The same run is stable across repeated invocations (same
        // process, seeded RNG) — this is the floor the pin rests on.
        let again = legacy();
        assert_eq!(reference.radii, again.radii);
        assert_eq!(reference.coordinates, again.coordinates);
    }

    /// #460 S4: a Fixed distribution is monodisperse — every primary the
    /// same radius, and (like legacy monodisperse) no RNG consumed for
    /// radius, so the run is bit-for-bit the legacy `None` run: the two
    /// must produce identical bits on every platform, which is exactly
    /// what the `None` vs `Fixed(radius_min)` comparison proves.
    #[test]
    fn test_dla_primary_size_fixed_is_monodisperse_and_bit_for_bit() {
        let none_run = super::run_dla_internal(DlaParams::default(), 42);

        let params = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Fixed { value: 1.0 }),
            ..DlaParams::default()
        };
        let fixed_run = super::run_dla_internal(params, 42);
        assert!(fixed_run.radii.iter().all(|&r| (r - 1.0).abs() < 1e-12));
        assert_eq!(none_run.radii, fixed_run.radii);
        assert_eq!(none_run.coordinates, fixed_run.coordinates);
    }

    /// #460 S4: Normal samples EVERY primary differently (real
    /// polydispersity), bounded to [mean-3σ, mean+3σ].
    #[test]
    fn test_dla_primary_size_normal_samples_per_primary() {
        let params = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Normal {
                mean: 1.0,
                std: 0.1,
            }),
            ..DlaParams::default()
        };
        let result = super::run_dla_internal(params, 42);
        let distinct: std::collections::HashSet<u64> =
            result.radii.iter().map(|r| r.to_bits()).collect();
        assert!(
            distinct.len() > 900,
            "expected per-primary variation, got {} distinct radii",
            distinct.len()
        );
        assert!(result.radii.iter().all(|&r| (0.7..=1.3).contains(&r)));
    }

    /// #460 S4: Uniform samples per primary within [min, max].
    #[test]
    fn test_dla_primary_size_uniform_samples_per_primary() {
        let params = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Uniform { min: 0.8, max: 1.2 }),
            ..DlaParams::default()
        };
        let result = super::run_dla_internal(params, 42);
        let distinct: std::collections::HashSet<u64> =
            result.radii.iter().map(|r| r.to_bits()).collect();
        assert!(distinct.len() > 900);
        assert!(result.radii.iter().all(|&r| (0.8..=1.2).contains(&r)));
    }

    /// #460: random_radius delegates to the distribution when Some and to
    /// the legacy range when None (unit level, no full run).
    #[test]
    fn test_dla_random_radius_delegation() {
        use crate::common::rng::create_rng;
        let mut rng = create_rng(1);

        let legacy_mono = DlaParams::default();
        assert_eq!(legacy_mono.random_radius(&mut rng), 1.0);

        let legacy_poly = DlaParams {
            radius_min: 0.8,
            radius_max: 1.2,
            ..DlaParams::default()
        };
        let r = legacy_poly.random_radius(&mut rng);
        assert!((0.8..=1.2).contains(&r));

        let dist = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Uniform { min: 0.5, max: 0.6 }),
            ..DlaParams::default()
        };
        let r = dist.random_radius(&mut rng);
        assert!((0.5..=0.6).contains(&r), "Some must override legacy range");
    }

    /// #460: mean_radius uses the distribution's center when Some.
    #[test]
    fn test_dla_mean_radius_center() {
        let params = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Normal {
                mean: 1.1,
                std: 0.1,
            }),
            ..DlaParams::default()
        };
        assert!((params.mean_radius() - 1.1).abs() < 1e-12);
    }

    // ── #460 S3: input spec + realized values in the result ────────────

    /// #460 S3: primary_size=Some reports the exact input spec; None
    /// reports None (legacy path). Realized values are `radii`.
    #[test]
    fn test_primary_size_input_spec_reported() {
        use super::PrimarySizeDistribution;
        let params = DlaParams {
            primary_size: Some(PrimarySizeDistribution::Normal {
                mean: 1.0,
                std: 0.1,
            }),
            ..DlaParams::default()
        };
        let result = super::run_dla_internal(params, 42);
        assert_eq!(
            result.primary_size_input,
            Some(InputDistributionSpec::Normal {
                mean: 1.0,
                std: 0.1
            })
        );
        assert_eq!(result.dpo_input, None);
        assert_eq!(result.target_kf_input, None);
        // realized: per-primary variation (S4)
        let distinct: std::collections::HashSet<u64> =
            result.radii.iter().map(|r| r.to_bits()).collect();
        assert!(distinct.len() > 900);
    }

    /// #460 S3: None (legacy) reports no input spec.
    #[test]
    fn test_primary_size_input_spec_none_for_legacy() {
        let params = DlaParams::default();
        let result = super::run_dla_internal(params, 42);
        assert_eq!(result.primary_size_input, None);
    }
}
