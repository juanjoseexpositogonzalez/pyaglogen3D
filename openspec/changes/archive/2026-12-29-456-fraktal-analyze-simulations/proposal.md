# 456-fraktal-analyze-simulations

## Why

Issue #456 (approved): today the FRAKTAL analysis of simulation projections is two manual steps — the study export produces a ZIP of PNGs + metadata that the researcher downloads, and the FRAKTAL batch page requires uploading that ZIP back. The projections can be rendered server-side from the simulation geometry, so the export→upload round trip is removable: pick simulations, choose the views (the same options the export panel already offers), and the server renders the projections and runs the FRAKTAL batch analysis in one async job — one `FraktalBatch` per simulation.

## What Changes

- `fraktal-batch-contract` gains `R-DELTA-S` (ADDED): `POST /api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/` → 202 `{job_id, status: "queued", total_sims, total_images}` + Celery task; server-side rendering with the export pipeline (direction modes grid/fibonacci, img_size, per-image `pixels_per_100nm` from the render bbox × `get_scale_factor_nm`); analysis through the same `analyze_fraktal_batch_per_image_scale` + `persist_batch_results` path with `origin="simulation"`, `sim_id`, `sim_dpo_nm` from the simulation parameters and autocalibrate OFF (R-DELTA-E3 semantics); one batch per simulation; `failed_sims` partial-failure isolation; caps of 50 simulations and 2000 total images; results land in the existing batch views unchanged.
- Deviation from the issue text: the issue listed `delta` in the config; the engine batch path has no delta parameter (same as the ZIP upload flow) so the endpoint neither accepts nor rejects it — unknown config keys are ignored.
- Entry points (frontend, D1): the `/projects/[id]/batch` and `/projects/[id]/fraktal/batch` pages get the panel; the existing export-ZIP and upload-ZIP panels are untouched.
