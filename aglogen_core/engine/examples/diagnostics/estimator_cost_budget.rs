//! Phase 0 measurement: wall-clock cost of the 3D fractal estimators on real
//! agglomerates, to decide which can run inline at the end of a batch
//! simulation and which need their own queued task.
//!
//! This measures the current engine without changing it. Each step runs in its
//! own worker thread with a watchdog; a timed-out worker is detached and the
//! table records the timeout and moves on.
//!
//! Estimator arguments mirror the production call sites:
//! PH0 and Ahlfors as in `backend/apps/simulations/services/fractal_estimators.py`
//! (its DEFAULTS), and correlation / sandbox / lacunarity with the pyo3 binding
//! defaults (`n_radii = 10`, `use_cells = true`, `n_sizes = 10`). The box-counting
//! column is `box_counting_3d_morton` on the centres (precision 18): a reference,
//! and a lower bound of the production `box_counting_agglomerate`, which samples
//! points on each sphere.
//!
//! Run:
//! `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 cargo run --release -p aglogen-engine --example estimator_cost_budget`

use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use aglogen_engine::fractal::ahlfors::ahlfors_regularity;
use aglogen_engine::fractal::box_counting_3d::box_counting_3d_morton;
use aglogen_engine::fractal::estimators::{correlation_dimension, lacunarity, sandbox_dimension};
use aglogen_engine::fractal::ph0::ph0_dimension;
use aglogen_engine::simulation::tunable::{run_tunable_internal, TunableParams};

const GEN_WATCHDOG: Duration = Duration::from_secs(300);
const EST_WATCHDOG: Duration = Duration::from_secs(120);
const PARTICLE_COUNTS: [usize; 5] = [500, 2_000, 10_000, 50_000, 100_000];
const TARGET_DFS: [f64; 2] = [1.8, 2.5];
const SEED: u64 = 497_001;

type Points = Vec<[f64; 3]>;

/// Runs `job` in a worker thread; `None` means the watchdog fired.
fn timed<T: Send + 'static>(
    watchdog: Duration,
    job: impl FnOnce() -> T + Send + 'static,
) -> Option<(f64, T)> {
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let start = Instant::now();
        let out = job();
        let _ = tx.send((start.elapsed().as_secs_f64(), out));
    });
    rx.recv_timeout(watchdog).ok()
}

fn cell(outcome: Option<(f64, String)>) -> String {
    match outcome {
        Some((secs, value)) => format!("{secs:>8.3}s {value:<8}"),
        None => format!("{:>9} {:<8}", "TIMEOUT", ""),
    }
}

fn row(df: f64, n: usize, gen_secs: f64, points: Points) -> String {
    let mut cells = Vec::new();

    let p = points.clone();
    cells.push(cell(timed(EST_WATCHDOG, move || {
        format!("{:.3}", box_counting_3d_morton(&p, 18).dimension)
    })));

    let p = points.clone();
    cells.push(cell(timed(EST_WATCHDOG, move || {
        match ph0_dimension(&p, 1.0, None, 7, 30, 0.2, 10, Some(SEED)) {
            Ok(r) => format!("{:.3}", r.dimension),
            Err(_) => "refused".to_string(),
        }
    })));

    let p = points.clone();
    cells.push(cell(timed(EST_WATCHDOG, move || {
        match ahlfors_regularity(&p, None, 8, 10, 0.5, true, Some(500), None, Some(SEED)) {
            Ok(r) => format!("Q={:.2}", r.q),
            Err(_) => "refused".to_string(),
        }
    })));

    let p = points.clone();
    cells.push(cell(timed(EST_WATCHDOG, move || {
        match correlation_dimension(&p, None, 10, true) {
            Ok(r) => format!("{:.3}", r.dimension),
            Err(_) => "refused".to_string(),
        }
    })));

    let p = points.clone();
    cells.push(cell(timed(EST_WATCHDOG, move || match sandbox_dimension(&p, None, 10, None) {
        Ok(r) => format!("{:.3}", r.dimension),
        Err(_) => "refused".to_string(),
    })));

    let p = points;
    cells.push(cell(timed(EST_WATCHDOG, move || match lacunarity(&p, None, 10) {
        Ok(r) => format!("n={}", r.lacunarity.len()),
        Err(_) => "refused".to_string(),
    })));

    format!("| {df:.1} | {n:>7} | {gen_secs:>8.2}s | {} |", cells.join(" | "))
}

fn main() {
    println!("# Estimator cost budget (Phase 0)\n");
    println!(
        "Watchdogs: generation {}s, each estimator {}s. Seed {SEED}. Tunable PC, kf 1.3, monodisperse.\n",
        GEN_WATCHDOG.as_secs(),
        EST_WATCHDOG.as_secs()
    );
    println!("| Df | N | generation | BC morton (ref) | PH0 | Ahlfors | correlation | sandbox | lacunarity |");
    println!("|---|---|---|---|---|---|---|---|---|");

    for &df in &TARGET_DFS {
        for &n in &PARTICLE_COUNTS {
            let params = TunableParams { n_particles: n, target_df: df, ..Default::default() };
            match timed(GEN_WATCHDOG, move || run_tunable_internal(params, SEED).coordinates) {
                Some((gen_secs, points)) => {
                    let got = points.len();
                    let line = row(df, got, gen_secs, points);
                    println!("{line}");
                }
                None => println!("| {df:.1} | {n:>7} | TIMEOUT | — | — | — | — | — | — |"),
            }
        }
    }
}
