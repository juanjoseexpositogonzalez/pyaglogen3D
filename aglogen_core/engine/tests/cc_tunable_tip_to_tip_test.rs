//! #513 — tunable CC reaches a target Df near 1.
//!
//! Before #513, `march_inward_merge` placed clusters at random and low targets
//! floored near Df ≈ 1.45 (production sweep, dimers, N = 500). Tip-to-tip
//! placement for `target_df < 1.5` brings the measured Df to the target. These
//! tests pin the acceptance bound, the gate (Df ≥ 1.5 untouched) and the
//! `CC_TUNABLE_USE_TIP_TO_TIP=false` escape hatch.

use aglogen_engine::simulation::tunable_cc::{run_tunable_cc_internal, SeedType, TunableCcParams};

// Tests in this binary run in parallel; any test reading or writing the flag
// holds this lock so the process-global env var cannot change under it.
static ENV_MUTEX: std::sync::Mutex<()> = std::sync::Mutex::new(());

const SEEDS: [u64; 4] = [42, 43, 44, 45];

fn measured_df(n: usize, target_df: f64, seed_type: SeedType, seed: u64) -> f64 {
    let params = TunableCcParams {
        n_particles: n,
        target_df,
        target_kf: 1.3,
        radius_min: 1.0,
        radius_max: 1.0,
        seed_type,
        ..Default::default()
    };
    run_tunable_cc_internal(params, seed, None)
        .expect("tunable_cc runs for a valid payload")
        .fractal_dimension
}

fn mean_df(n: usize, target_df: f64, seed_type: SeedType) -> f64 {
    SEEDS
        .iter()
        .map(|&s| measured_df(n, target_df, seed_type, s))
        .sum::<f64>()
        / SEEDS.len() as f64
}

/// S5: dimers, N = 200, kf 1.3 — per target |mean error| ≤ 0.05 at Df 1.0, 1.2, 1.4.
#[test]
fn dimers_reach_targets_near_one() {
    let _guard = ENV_MUTEX.lock().unwrap_or_else(|e| e.into_inner());
    std::env::remove_var("CC_TUNABLE_USE_TIP_TO_TIP");
    for target in [1.0, 1.2, 1.4] {
        let mean = mean_df(200, target, SeedType::Dimers);
        assert!(
            (mean - target).abs() <= 0.05,
            "target {target}: mean measured Df {mean:.3}, error {:+.3} exceeds 0.05",
            mean - target
        );
    }
}

/// The gate: at and above Df 1.5 the flag changes nothing, byte for byte.
#[test]
fn targets_from_one_and_a_half_are_unchanged() {
    let _guard = ENV_MUTEX.lock().unwrap_or_else(|e| e.into_inner());
    for target in [1.5, 1.8] {
        let run = || {
            run_tunable_cc_internal(
                TunableCcParams {
                    n_particles: 100,
                    target_df: target,
                    seed_type: SeedType::Dimers,
                    ..Default::default()
                },
                42,
                None,
            )
            .unwrap()
        };
        std::env::remove_var("CC_TUNABLE_USE_TIP_TO_TIP");
        let on = run();
        std::env::set_var("CC_TUNABLE_USE_TIP_TO_TIP", "false");
        let off = run();
        std::env::remove_var("CC_TUNABLE_USE_TIP_TO_TIP");
        assert_eq!(
            on.coordinates, off.coordinates,
            "target {target}: geometry changed"
        );
        assert_eq!(
            on.fractal_dimension.to_bits(),
            off.fractal_dimension.to_bits()
        );
    }
}

/// Escape hatch: `CC_TUNABLE_USE_TIP_TO_TIP=false` restores the pre-#513 floor.
#[test]
fn flag_off_restores_the_pre_fix_floor() {
    let _guard = ENV_MUTEX.lock().unwrap_or_else(|e| e.into_inner());
    std::env::set_var("CC_TUNABLE_USE_TIP_TO_TIP", "false");
    let off = mean_df(200, 1.1, SeedType::Dimers);
    std::env::remove_var("CC_TUNABLE_USE_TIP_TO_TIP");
    let on = mean_df(200, 1.1, SeedType::Dimers);
    assert!(
        off > 1.35,
        "flag off should floor above 1.35 at target 1.1, got {off:.3}"
    );
    assert!(
        (on - 1.1).abs() < (off - 1.1).abs(),
        "flag on ({on:.3}) must be closer than off ({off:.3})"
    );
}
