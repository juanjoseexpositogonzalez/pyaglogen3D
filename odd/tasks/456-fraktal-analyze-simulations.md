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
  `delta` (1.1), `algorithm` (`granulated_2012`).
- **R1** — `POST /api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/`
  `{simulation_ids, mode, config, delta?, algorithm?}` → 202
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

- [ ] **T1** (R1, R2, R3, R4) — backend: `services/simulation_projections.py`
  (directions + dual render + per-image scale), `tasks.analyze_simulations_task`,
  `views.analyze_simulations_view`, URL.
- [ ] **T2** (R1, R3, R4, R5) — backend tests.
- [ ] **T3** (R8) — OpenSpec delta.
- [ ] **T4** (R6) — frontend: api client, `AnalyzeSimulationsPanel`, wire both
  pages + tests.
- [ ] **T5** — PR chain (backend, frontend), CI, dual JD, merge, close, AGLO-49,
  cleanup.

## Log

- **L1 — user request, verbatim:** «Ahora quiero que me incluyas una
  funcionalidad para poder sacar las proyecciones directamente al ejecutar el
  análisis FRAKTAL en pyaglogen3D, sin tener que generarlas y subirlas.»
- **L2 — product decisions (owner, ask):** D1 «En ambas»; D2 «Un batch FRAKTAL
  por simulación»; D3 custom: «Se pregunta al usuario, consistente con las que
  ya existen en la app».
- **L3 — approval:** «aprobda y vamos a por ello» → `status:approved`, AGLO-49
  En curso.
