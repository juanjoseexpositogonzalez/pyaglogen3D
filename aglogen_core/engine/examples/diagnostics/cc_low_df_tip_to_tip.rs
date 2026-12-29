//! #513 check: does tip-to-tip placement in `march_inward_merge` bring
//! tunable-CC Df closer to a target near 1?
//!
//! Run it twice and compare: once as is (tip-to-tip on, the #513 default for
//! Df < 1.5) and once with `CC_TUNABLE_USE_TIP_TO_TIP=false` (pre-#513). Conditions mirror the
//! production "Df sweep" study: N = 500, kf 1.3, monodisperse.
//!
//! `[CC_TUNABLE_USE_TIP_TO_TIP=false] PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 cargo run --release -p aglogen-engine --example cc_low_df_tip_to_tip`

use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use aglogen_engine::simulation::tunable_cc::{run_tunable_cc_internal, SeedType, TunableCcParams};

const WATCHDOG: Duration = Duration::from_secs(120);
const TARGETS: [f64; 9] = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 2.0];
const SEEDS: [u64; 4] = [42, 43, 44, 45];
const N: usize = 500;

fn main() {
    let proto = std::env::var("CC_TUNABLE_USE_TIP_TO_TIP").unwrap_or_default();
    println!("# Tip-to-tip check (CC_TUNABLE_USE_TIP_TO_TIP={proto:?})\n");
    println!(
        "N {N}, kf 1.3, seeds {SEEDS:?}. Cell: mean measured Df (mean error) [mean seconds].\n"
    );
    println!("| target | monomers | dimers |");
    println!("|---|---|---|");
    for &target in &TARGETS {
        let mut cells = Vec::new();
        for seed_type in [SeedType::Monomers, SeedType::Dimers] {
            let mut dfs = Vec::new();
            let mut secs = Vec::new();
            let mut lost = 0;
            for &seed in &SEEDS {
                let (tx, rx) = mpsc::channel();
                thread::spawn(move || {
                    let params = TunableCcParams {
                        n_particles: N,
                        target_df: target,
                        target_kf: 1.3,
                        radius_min: 1.0,
                        radius_max: 1.0,
                        seed_type,
                        ..Default::default()
                    };
                    let t = Instant::now();
                    let out = run_tunable_cc_internal(params, seed, None)
                        .ok()
                        .map(|r| r.fractal_dimension);
                    let _ = tx.send((out, t.elapsed().as_secs_f64()));
                });
                match rx.recv_timeout(WATCHDOG) {
                    Ok((Some(df), s)) if df.is_finite() => {
                        dfs.push(df);
                        secs.push(s);
                    }
                    _ => lost += 1,
                }
            }
            if dfs.is_empty() {
                cells.push(format!("— lost={lost}"));
                continue;
            }
            let mean = dfs.iter().sum::<f64>() / dfs.len() as f64;
            let s = secs.iter().sum::<f64>() / secs.len() as f64;
            let mut cell = format!("{mean:.3} ({:+.3}) [{s:.1}s]", mean - target);
            if lost > 0 {
                cell.push_str(&format!(" lost={lost}"));
            }
            cells.push(cell);
        }
        println!("| {target:.1} | {} |", cells.join(" | "));
    }
}
