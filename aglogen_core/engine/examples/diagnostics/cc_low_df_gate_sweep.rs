//! Phase 0 for #513 T1: where should the low-Df dimers gate start, and does
//! it depend on kf? Measures monomers vs dimers with tip-to-tip placement on (the #513 default).
//!
//! Grid: kf ∈ {1.0, 1.3, 1.6, 1.8}, N ∈ {100, 500, 1000}, target Df 1.0–1.5
//! step 0.1, 4 seeds, monodisperse. Runs are spread over the available cores.
//!
//! `PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 cargo run --release -p aglogen-engine --example cc_low_df_gate_sweep`

use std::collections::BTreeMap;
use std::sync::{mpsc, Arc, Mutex};
use std::thread;

use aglogen_engine::simulation::dpo_distribution::TargetKfDistribution;
use aglogen_engine::simulation::tunable_cc::{run_tunable_cc_internal, SeedType, TunableCcParams};

const KFS: [f64; 4] = [1.0, 1.3, 1.6, 1.8];
const NS: [usize; 3] = [100, 500, 1000];
const TARGETS: [f64; 6] = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5];
const SEEDS: [u64; 4] = [42, 43, 44, 45];

type Key = (u32, usize, u32, u8); // (kf*10, n, df*10, seed type)

fn main() {
    let mut jobs = Vec::new();
    for &kf in &KFS {
        for &n in &NS {
            for &df in &TARGETS {
                for st in 0u8..2 {
                    for &seed in &SEEDS {
                        jobs.push((kf, n, df, st, seed));
                    }
                }
            }
        }
    }
    let queue = Arc::new(Mutex::new(jobs));
    let (tx, rx) = mpsc::channel::<(Key, Option<f64>)>();
    let workers = thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4);
    for _ in 0..workers {
        let queue = Arc::clone(&queue);
        let tx = tx.clone();
        thread::spawn(move || loop {
            let job = queue.lock().unwrap().pop();
            let Some((kf, n, df, st, seed)) = job else {
                break;
            };
            let params = TunableCcParams {
                n_particles: n,
                target_df: df,
                target_kf: kf,
                target_kf_distribution: TargetKfDistribution::Fixed { value: kf },
                radius_min: 1.0,
                radius_max: 1.0,
                seed_type: if st == 0 {
                    SeedType::Monomers
                } else {
                    SeedType::Dimers
                },
                ..Default::default()
            };
            let out = run_tunable_cc_internal(params, seed, None)
                .ok()
                .map(|r| r.fractal_dimension)
                .filter(|d| d.is_finite());
            let key = (
                (kf * 10.0).round() as u32,
                n,
                (df * 10.0).round() as u32,
                st,
            );
            let _ = tx.send((key, out));
        });
    }
    drop(tx);
    let mut acc: BTreeMap<Key, (Vec<f64>, usize)> = BTreeMap::new();
    for (key, out) in rx {
        let e = acc.entry(key).or_default();
        match out {
            Some(d) => e.0.push(d),
            None => e.1 += 1,
        }
    }
    let proto = std::env::var("CC_TUNABLE_USE_TIP_TO_TIP").unwrap_or_default();
    println!("# Low-Df gate sweep (CC_TUNABLE_USE_TIP_TO_TIP={proto:?})\n");
    println!("Cell: mean error vs target (max |error| over seeds); failed runs counted.\n");
    println!("| kf | N | target | monomers | dimers |");
    println!("|---|---|---|---|---|");
    for &kf in &KFS {
        for &n in &NS {
            for &df in &TARGETS {
                let mut cells = Vec::new();
                for st in 0u8..2 {
                    let key = (
                        (kf * 10.0).round() as u32,
                        n,
                        (df * 10.0).round() as u32,
                        st,
                    );
                    let (v, failed) = acc.get(&key).cloned().unwrap_or_default();
                    let mut cell = if v.is_empty() {
                        "—".to_string()
                    } else {
                        let mean = v.iter().sum::<f64>() / v.len() as f64 - df;
                        let max = v.iter().map(|d| (d - df).abs()).fold(0.0, f64::max);
                        format!("{mean:+.3} ({max:.3})")
                    };
                    if failed > 0 {
                        cell.push_str(&format!(" fail={failed}"));
                    }
                    cells.push(cell);
                }
                println!("| {kf:.1} | {n} | {df:.1} | {} |", cells.join(" | "));
            }
        }
    }
}
