# #456 — FRAKTAL directly on simulations (server-side projections)

Approved 2026-12-17 (`status:approved` on GitHub #456, Jira **AGLO-49**). Branch
`feat/456-fraktal-analyze-simulations`.

## Specs

- **D1 — entry points (both pages):** `/projects/[id]/batch` and
  `/projects/[id]/fraktal/batch` get the new flow; the existing export-ZIP and
  upload-ZIP panels are untouched.
- **D2 — granularity:** one `FraktalBatch` per simulation (`origin="simulation"`,
  `sim_id=<sim>`).
- **D3 — projections configurable:** the form asks the views with the existing
  options: `grid` (az/el step, 30/30), `fibonacci` (n, 50), `img_size` (512),
  `algorithm` (`granulated_2012`). (`delta` was listed in the issue text but the
  engine batch path has no delta parameter, same as the ZIP upload flow; it is
  not part of the API — see L4.)
- **R1** — `POST /api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/`
  `{simulation_ids, mode, config, algorithm?}` → 202
  `{job_id, status: "queued", total_sims, total_images}` + Celery task. 400 for
  empty list / foreign sims / non-completed or geometry-less sims / invalid
  config; 401 unauthenticated.
- **R2** — render + analyze server-side with the export pipeline
  (`render_projection_dual_png`, per-image `pixels_per_100nm` from the render
  bbox × `get_scale_factor_nm`) and the `analyze_batch` persistence path,
  `origin="simulation"`, `sim_id`, `sim_dpo_nm = get_primary_particle_diameter_nm`.
- **R3** — N sims → N batches; the job result lists the created batch ids.
- **R4** — progress + `failed_sims` partial failure (other sims continue).
- **R5** — caps: ≤50 sims, ≤2000 total images (400 explicit).
- **R6** — frontend panel on both pages with progress/error/links.
- **R7** — results land in the existing batch views unchanged.
- **R8** — OpenSpec delta + backend/frontend tests + docs.

## Tasks

- [x] **T1** (R1, R2, R3, R4) — backend: `services/simulation_projections.py`
  (directions + dual render + per-image scale), `tasks.analyze_simulations_task`,
  `views.analyze_simulations_view`, URL.
- [x] **T2** (R1, R3, R4, R5) — backend tests.
- [x] **T3** (R8) — OpenSpec delta.
- [x] **T4** (R6) — frontend: api client (`triggerAnalyzeSimulations` /
  `pollAnalyzeSimulationsStatus`), `AnalyzeSimulationsPanel`,
  `AnalyzeSimulationsStudySection` (study picker) wired into `/batch` and
  `/fraktal/batch`; 5 panel tests + the two page suites updated.
- [ ] **T5** — PR chain (backend, frontend), CI, dual JD, merge, close, AGLO-49,
  cleanup.
  - Backend PR #457: merged `ec1ded4` (2 JD rounds; round 1 fixed
    calibration_source, view-count cap, progress/stage, polling batches
    forwarding, shared scale function, delta doc, e2e assertions, broker
    fallback, study scoping, single decode; round 2 fixed the exact
    view-count replay, the <=30 sync fallback cap and added progress/status
    witnesses).
  - Frontend PR #458: round 1 fixed stale selection on study change,
    api-client/panel/section tests, results-error and zero-studies
    callouts, "0 of 0" progress, client caps, NaN-safe inputs, sim_id in
    the outcome; round 2 fixed the el_step mirror (exact backend
    accumulation) and the poll AbortSignal/unmount cleanup, plus prune and
    abort witnesses.

## Log

- **L1 — user request, verbatim:** «Ahora quiero que me incluyas una
  funcionalidad para poder sacar las proyecciones directamente al ejecutar el
  análisis FRAKTAL en pyaglogen3D, sin tener que generarlas y subirlas.»
- **L2 — product decisions (owner, ask):** D1 «En ambas»; D2 «Un batch FRAKTAL
  por simulación»; D3 custom: «Se pregunta al usuario, consistente con las que
  ya existen en la app».
- **L3 — approval:** «aprobda y vamos a por ello» → `status:approved`, AGLO-49
  En curso.
- **L4 — contract deviation (delta):** the issue config text listed `delta`
  (1.1); the batch engine path (`analyze_fraktal_batch_per_image_scale`) has no
  delta parameter and the ZIP upload flow does not expose it either, so the
  endpoint omits it (documented in the OpenSpec delta and in #456).
- **L5 — JD round 1 (both judges):** HIGH — calibration_source must be
  "manual" for the sim-dpo default (R-DELTA-E3); grid step unbounded before the
  cap → hangs the worker. WARNING — progress never reaches 1.0 + stage outside
  the polling union; the polling endpoint did not expose batches/failed_sims;
  duplicated scale formula vs the single source of truth; delta record
  mismatch; the e2e test used a non-resolver dpo key and missed the E3.1
  assertions; `delay()` without OperationalError handling. SUGGESTIONS — dead
  uuid check, double PNG decode. All fixed in the round-1 correction commit.
