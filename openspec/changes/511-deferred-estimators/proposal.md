# #511 — Batch: deferred 3D fractal estimators, in the fractal-analysis summary and the CSV

## Why

#510 computes a study's 3D estimators inline, after each simulation, but only for studies that listed them before running. The persona asked for them «tanto en el momento de simulación, como después (en diferido, igual que el Box Count)». A study that has already run had no way to get them, and the stored blocks did not appear in the study's distributions or its CSV.

## What Changes

- `POST studies/{id}/run-fractal-estimators/` with `{"estimators": [...], "force": false}` computes the asked estimators over the completed simulations, with #510's function. It skips a simulation that stores every asked estimator unless `force`, and merges what it computes name by name.
- It has the box-counting execution boundary: up to 30 simulations answer 200 now, and more answer 202 with a Celery task. `run-fractal-estimators/status/` and `run-fractal-estimators/cancel/` mirror the box-counting payloads.
- The run keeps a lightweight claim of its own in `fractal_estimators_task_*` (migration 0011), so it and a box-counting run never share state.
- `fractal-analysis` adds the keys `ph0`, `ahlfors_Q`, `ahlfors_regularity_ratio`, `correlation`, `sandbox` and `lacunarity_mean`. The study CSV adds `PH0_Df`, `PH0_StdError`, `Ahlfors_Q`, `Ahlfors_Ratio`, `Corr_Df`, `Sandbox_Df` and `Lacunarity_Mean`. Each key or column appears only when a completed simulation stores that estimator.
- The Fractal Analysis tab gets a "Run fractal estimators" control and the new distributions.
- New capability `batch-fractal-estimators`. The box-counting requirements are unchanged.
