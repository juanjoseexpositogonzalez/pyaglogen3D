# #510 — Batch: 3D fractal estimators computed after each simulation

Contract: GitHub issue #510 (`status:approved`). Branch `feat/510-batch-fractal-estimators` from develop `482ba76`. Delivery: stacked PRs to `develop` if > 400 lines (persona's choice for #513, cached). Runners: backend `pytest` (SQLite), frontend `vitest`.

## Specs

- **S1** `ParametricStudy.fractal_estimators` (JSON, default `[]`): the estimators to compute after each simulation. Only `{"ph0", "ahlfors", "sandbox", "correlation", "lacunarity"}`, no duplicates. "Cualquier otro valor se rechaza con 400 y un mensaje que lo nombre." `ParametricStudySerializer` exposes and validates it; `include_box_counting` and `box_counting_params` unchanged.
- **S2** `BatchSimulationForm` adds a multi-select «Fractal estimators (computed after each simulation)» next to the box-counting checkbox; with no selection it sends `[]`.
- **S3** After `run_box_counting_if_configured`, `run_simulation_task` calls `run_fractal_estimators_if_configured(simulation_id)`, which computes the chosen estimators inline on `geometry_centers`: PH₀ and Ahlfors with the same arguments as `compute_estimators`; correlation, sandbox and lacunarity with the binding defaults.
- **S4** Each result goes to `metrics["fractal_estimators"][<name>]`. A refusal stores `{"measured": false, "error": "<engine sentence>"}`. "Una negativa no hace fallar la simulación." An unexpected exception is logged and stored as `{"measured": false, "error": ...}`; the simulation stays `completed`.
- **S5** Stored fields: `ph0`: `dimension`, `dimension_stderr`, `r2`, `warnings`. `ahlfors`: `Q`, `slope_mean`, `slope_std`, `c`, `C`, `regularity_ratio`, `n_centers_dropped`, `warnings`. `correlation`, `sandbox`: `dimension`, `stderr`, `r2`. `lacunarity`: `box_sizes`, `lacunarity`, `occupied_boxes` and the scalar `lacunarity_mean` (mean of Λ over the measured scales — the issue's proposal, taken as approved with the label).
- **S6** Spec: `fractal-estimators-ph0-ahlfors` R5 — in the batch the result is stored in `metrics["fractal_estimators"]`; the single-simulation endpoint still stores nothing. `fractal-estimators-alternative` R5 — still diagnostics on the single page, computed and stored in the batch when the study asks; the sandbox warning is kept. Rule 8 for the MODIFIED blocks.
- **S7** Tests (issue): serializer accepts a valid list and `[]`, rejects an unknown name, a duplicate and a non-list with 400, absent field unchanged; task with `["ph0","sandbox"]` stores those two blocks only; a refusal stores `measured: false` and the simulation is `completed`; a study without the field writes no `metrics["fractal_estimators"]`; BC at simulate unchanged; the single endpoint still stores nothing; the form sends the selection, `[]` when empty.
- **S8** (assumption, follows the relaunch's own rule "Copying only the obvious fields produces a study that is not comparable"): the sintering relaunch copies `fractal_estimators`.

## Tasks

- T1 (S1, S7) Model field + migration + serializer validation + tests. Route: inline. Status: done (L5).
- T2 (S3, S4, S5, S7) `run_fractal_estimators_if_configured` + both call sites + tests. Route: inline. Status: done (L5).
- T3 (S2, S8, S7) Frontend selector, types, relaunch copy + tests. Route: inline. Status: done (L6).
- T4 (S6) OpenSpec deltas (rule 8). Route: inline. Status: done (L7).
- T5 PR(s), CI, judgment day, merge, close #510. Route: inline + JD agents. Status: pending.

## Log

- **L1 (2026-12-29, persona):** «ahora en el batch simulation, ¿se puede lanzar un fraktal analysis en cada simulación? tanto en el momento de simular el aglomerado como en diferido? (como el Df por BC) y habría que añadir Ahlfors y demás también, tanto en el momento de simulación, como después (en diferido, igual que el Box Count)» — «sí, también entran» (sandbox, correlation, lacunarity); estimators inline (Phase 0, `estimator_cost_budget.rs`).
- **L2 (2026-12-29, persona):** «perfecto, vamos a ello. No hay que tocar nada, vamos a por todo y luego merge a main para desplegar y probar» — #510, #511, #512 in sequence, then release develop → main.
- **L3:** Local env: backend tests use SQLite in memory; the venv's `aglogen_core` wheel was stale (only `ph0_dimension`), rebuilt from develop with `maturin develop --release`. `models.py` and `serializers.py` are CRLF.
- **L4 (2026-12-29, persona):** new request filed as #517 (Df/kf distribution-only inputs, Df distribution in the engine, clearable numeric fields), «sí» to `status:approved`; queued after #512, before the release to main.
- **L5 — T1+T2 backend:** field + migration 0010, `validate_estimator_names` (400 names the value), `compute_selected_estimators` (PH₀/Ahlfors via `compute_estimators(centers, DEFAULTS, seed=42)`, the single page's call; each estimator guarded, panics included), `run_fractal_estimators_if_configured` after BC at both call sites, re-reading `metrics` before saving so BC blocks survive. RED: collection ImportError; wiring test fails with the call removed. GREEN: 17 new tests; backend suite 2395 passed / 5 skipped; `makemigrations --check` clean; ruff 274 = develop; mypy 1642 = develop (same local versions). `tasks.py` is CRLF too.
- **L6 — T3 frontend:** `lib/fractalEstimators.ts` (names in backend order), a «Fractal estimators (computed after each simulation)» fieldset after the box-counting panel, `fractal_estimators` always in the payload, relaunch copies it. RED: 5 new tests; two byte-for-byte payload pins and the panel list updated for the intended new key/panel. GREEN: vitest 148/148 files (1763 tests), type-check clean, lint no errors.
- **L7 — T4 OpenSpec:** change `510-batch-fractal-estimators`: MODIFIED R5 in both capabilities, each block extracted programmatically from the canonical and extended (one paragraph + one scenario). `validate --strict` valid; rule-8 text diff: zero canonical lines missing in either block.
