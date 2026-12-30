# 472-fraktal-direct-analysis

## Why

Issue #472 (approved): the #456 flow made FRAKTAL analysis direct (server-side projections, no ZIP round trip), but only from the study pages and only for simulations inside a parametric study. A loose simulation (e.g. a polydisperse #460 run outside any study) has no direct entry: its "Analyze projections" button still navigates to the ZIP upload page. The user is already looking at the simulation's projections on its own page — this change brings the direct flow to exactly that place: one action, no export, no upload.

## What Changes

- `fraktal-batch-contract` gains `R-DELTA-K` (ADDED): `POST /api/v1/projects/{project_pk}/simulations/{sim_pk}/fraktal/analyze-projections/` → 202 `{job_id, status: "queued", total_views}` + Celery task for ONE simulation, no study required. Server-side rendering with the same export pipeline and options (`grid` az/el step, `fibonacci` n, `img_size`; same `_parse_config`/`_view_count` as #456); analysis through the study-agnostic `_analyze_one_simulation` with `origin="simulation"`, `sim_id`, `sim_dpo_nm` from `get_primary_particle_diameter_nm` (the #460 distribution center — polydisperse-safe) and autocalibrate OFF (R-DELTA-E3 semantics); per-view PROGRESS states in the #456 shape driven by an optional additive `progress_callback` on the render service; guards: 404 unknown project/simulation, 400 not-completed/no-geometry/invalid mode/config/algorithm, total-views cap of 2000 (R5 adapted to one simulation), broker outage mirrors #456 (503 above the 30-view inline limit, synchronous fallback below).
- `R-DELTA-I` is MODIFIED: the "Analyze projections" button on the simulation page no longer navigates to the ZIP upload page — it opens the projection-config panel and launches the direct job. The ZIP upload flow itself stays intact on its page (for external images and photographs).
- Frontend scenarios for the panel (S1/S6) land with the stacked frontend PR; this delta carries the backend contract and the modified entry point. Deviation disclosure: none — the contract matches the issue text.
