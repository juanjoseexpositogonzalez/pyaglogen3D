//! Phase 0 measurement: which tunable-CC seed type reaches a target Df close
//! to 1 (1.0–1.4), below the low-Df fix band [1.4, 1.7] and far from the
//! high-Df dimers gate (Df >= 2.7, `frontend/src/lib/seedTypeAdvice.ts`).
//!
//! It measures the current engine without changing it, with the product
//! product default kf 1.3 and with kf 1.8 (a straight chain needs kf ≈ √3 at
//! Df = 1, so kf 1.3 may make the target unreachable), monodisperse. Each run has a watchdog; a timed-out or
//! failed run is counted, not hidden.
//!
//! Run:
//! `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 cargo run --release -p aglogen-engine --example cc_low_df_seed_type`

use std::sync::mpsc;
use std::thread;
use std::time::Duration;

use aglogen_engine::simulation::dpo_distribution::TargetKfDistribution;
use aglogen_engine::simulation::tunable_cc::{run_tunable_cc_internal, SeedType, TunableCcParams};

const KFS: [f64; 2] = [1.3, 1.8];
const WATCHDOG: Duration = Duration::from_secs(60);
const TARGETS: [f64; 5] = [1.0, 1.1, 1.2, 1.3, 1.4];
const PARTICLE_COUNTS: [usize; 2] = [100, 1_000];
const SEEDS: [u64; 3] = [42, 43, 44];
const SEED_TYPES: [(SeedType, &str); 3] = [
    (SeedType::Monomers, "monomers"),
    (SeedType::Dimers, "dimers"),
    (SeedType::Trimers, "trimers"),
];

enum Outcome {
    Df(f64),
    Failed,
    Timeout,
}

fn run(n: usize, df: f64, kf: f64, seed_type: SeedType, seed: u64) -> Outcome {
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let params = TunableCcParams {
            n_particles: n,
            target_df: df,
            target_kf: kf,
            // The engine samples kf from this distribution and overwrites
            // `target_kf` with it; setting only the scalar leaves kf at 1.3.
            target_kf_distribution: TargetKfDistribution::Fixed { value: kf },
            radius_min: 1.0,
            radius_max: 1.0,
            seed_type,
            ..Default::default()
        };
        let out = match run_tunable_cc_internal(params, seed, None) {
            Ok(r) if r.fractal_dimension.is_finite() => Outcome::Df(r.fractal_dimension),
            _ => Outcome::Failed,
        };
        let _ = tx.send(out);
    });
    rx.recv_timeout(WATCHDOG).unwrap_or(Outcome::Timeout)
}

fn main() {
    println!("# Tunable CC seed type near Df = 1 (Phase 0)\n");
    println!(
        "kf {KFS:?}, monodisperse, seeds {SEEDS:?}, watchdog {}s per run.",
        WATCHDOG.as_secs()
    );
    println!(
        "Cell: mean measured Df (min–max) over completed runs; failed / timed-out runs counted.\n"
    );
    println!("| kf | N | target | monomers | dimers | trimers |");
    println!("|---|---|---|---|---|---|");
    for &kf in &KFS {
        for &n in &PARTICLE_COUNTS {
            for &target in &TARGETS {
                let mut cells = Vec::new();
                for &(seed_type, _) in &SEED_TYPES {
                    let mut dfs = Vec::new();
                    let (mut failed, mut timeout) = (0, 0);
                    for &seed in &SEEDS {
                        match run(n, target, kf, seed_type, seed) {
                            Outcome::Df(v) => dfs.push(v),
                            Outcome::Failed => failed += 1,
                            Outcome::Timeout => timeout += 1,
                        }
                    }
                    let mut cell = if dfs.is_empty() {
                        "—".to_string()
                    } else {
                        let mean = dfs.iter().sum::<f64>() / dfs.len() as f64;
                        let lo = dfs.iter().cloned().fold(f64::INFINITY, f64::min);
                        let hi = dfs.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
                        format!("{mean:.3} ({lo:.3}–{hi:.3})")
                    };
                    if failed > 0 {
                        cell.push_str(&format!(" fail={failed}"));
                    }
                    if timeout > 0 {
                        cell.push_str(&format!(" timeout={timeout}"));
                    }
                    cells.push(cell);
                }
                println!("| {kf:.1} | {n} | {target:.1} | {} |", cells.join(" | "));
            }
        }
    }
}
