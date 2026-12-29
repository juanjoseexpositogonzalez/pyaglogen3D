# #510 — Batch: 3D fractal estimators computed after each simulation

## Why

A batch study could only run box counting after each simulation. PH₀ and Ahlfors existed only on demand for one simulation, and sandbox, correlation and lacunarity only as diagnostics. The persona asked to run «Ahlfors y demás también, tanto en el momento de simulación, como después». Phase 0 (`estimator_cost_budget.rs`) measured the five together at about 50 s for N = 100 000, which is less than generating the agglomerate, so they run inline.

## What Changes

- `ParametricStudy.fractal_estimators` (list, default `[]`) selects any of `ph0`, `ahlfors`, `sandbox`, `correlation`, `lacunarity`. It is validated in the serializer, which answers 400 naming the offending value.
- After box counting, every simulation of such a study stores the listed blocks in `metrics["fractal_estimators"]`. A refusal or an error becomes `measured: false` and never fails the run.
- The batch form gets a selector for the estimators, and the sintering relaunch copies the field.
- The R5 requirements of `fractal-estimators-ph0-ahlfors` and `fractal-estimators-alternative` are modified. The single-simulation endpoint still persists nothing.
