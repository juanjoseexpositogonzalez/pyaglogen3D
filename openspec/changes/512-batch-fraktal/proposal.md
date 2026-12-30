# #512 — Batch: FRAKTAL at simulation time (queued) and deferred for the whole study

## Why

The persona asked to run FRAKTAL on every batch simulation «tanto en el momento de simular el aglomerado como en diferido» (like box counting). Today the study analysis needs an explicit list of at most 50 simulations, cannot run at simulation time, does not skip what is already analyzed, and its result never reaches the study's summary or CSV.

## What Changes

- `ParametricStudy.fraktal_config` (migration simulations 0012): when set, each completed simulation enqueues one single-simulation FRAKTAL job; the simulation never waits for it.
- `analyze-simulations` accepts `"simulation_ids": "all"` and `force`; without `force` it skips simulations that already have a finished batch with the same configuration. Explicit lists keep their behaviour.
- `FraktalBatch` records its projection mode and config (migration fractal_analysis 0016) so "same configuration" can be checked; batches made before it count when their algorithm matches.
- The study summary gains `fraktal_df`/`fraktal_kf` and the CSV `Fraktal_Df`/`Fraktal_kf`, only when some simulation has a finished batch.
- Frontend: FRAKTAL configuration in the batch form, "every completed simulation" with re-analyze in the analyze panel, and median distributions in the Fractal Analysis tab.
