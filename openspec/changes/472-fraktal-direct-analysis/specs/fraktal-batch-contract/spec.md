## ADDED Requirements

### Requirement: R-DELTA-K. Direct single-simulation FRAKTAL analysis (server-side projections, no study)

The API MUST provide `POST /api/v1/projects/{project_pk}/simulations/{sim_pk}/fraktal/analyze-projections/` accepting `{mode, config, algorithm}` with the same options the export panel offers (`grid` with `az_step`/`el_step`, `fibonacci` with `n`, plus `img_size`; defaults 30°/30°/50/512, `granulated_2012`), validated and counted by the same helpers as the #456 study flow, and returning `202 {job_id, status: "queued", total_views}`.

The enqueued task MUST render the projections of that ONE simulation server-side with the export pipeline (`render_projection_dual_png`, same per-image scale rule), and create exactly one `FraktalBatch` through the study-agnostic single-simulation path with `origin="simulation"`, `sim_id` = the simulation's UUID and `sim_dpo_nm = get_primary_particle_diameter_nm(params)` — the scalar `primary_particle_diameter_nm` key, where the application mirrors the #460 distribution center for polydisperse runs (falling back to legacy radius × 2, then a 50 nm default) — with autocalibrate OFF (R-DELTA-E3 semantics).

The task MUST report per-view PROGRESS states in the #456 shape (`{stage: "analyzing", current, total, progress}`) driven by an optional additive progress callback on the render service (the #456 study flow is unchanged), reaching `progress = 1.0` on success.

The endpoint MUST refuse before enqueueing: `404` when the project is unknown to the requester or the simulation does not exist in that project, `400` when the simulation is not completed or has no geometry, when `mode`/`config`/`algorithm` are invalid, or when the view count exceeds the 2000 cap (R5 adapted to one simulation). A broker outage MUST mirror #456: `503` above the 30-view inline limit, a synchronous run returning the same outcome shape below it.

#### Scenario: K.1 — 202 contract with the total view count

- GIVEN a completed simulation with geometry in project `P`, owned by the requester
- WHEN `POST .../simulations/{sim_pk}/fraktal/analyze-projections/` runs with `{"mode": "fibonacci", "config": {"n": 4, "img_size": 64}, "algorithm": "voxel_2018"}`
- THEN the response is `202` with `job_id`, `status: "queued"` and `total_views: 4`
- AND the task is enqueued with exactly those parameters plus the project and user ids

#### Scenario: K.2 — Guards refuse before any work

- WHEN the same request names a simulation of another project, a project the requester does not own (404), a not-completed simulation or one without geometry (400)
- THEN the guard fires before the task is enqueued and no `FraktalBatch` is created

#### Scenario: K.3 — View-count cap

- GIVEN a grid config spanning more than 2000 views (e.g. az/el step 1°/1°)
- WHEN the request runs
- THEN the response is `400` naming the cap and nothing is enqueued

#### Scenario: K.4 — Per-view progress reaching one

- GIVEN the single-simulation task running with a job id
- WHEN the render loop completes views
- THEN each PROGRESS state carries `{stage: "analyzing", current, total, progress}` with `current` advancing per view
- AND the final `progress: 1.0` state is emitted only once the `FraktalBatch` has been created — never at render completion, which precedes the analysis phase

#### Scenario: K.5 — The batch carries the simulation origin and polydisperse dpo

- GIVEN a completed polydisperse simulation whose parameters carry `primary_particle_diameter_nm: 42.0` as the #460 distribution center
- WHEN the task succeeds
- THEN exactly one `FraktalBatch` exists with `origin: "simulation"`, `sim_id` = the simulation's UUID, `calibration_source: "manual"` and `dpo_used: 42.0`

#### Scenario: K.6 — Broker outage mirrors the study flow

- GIVEN the Celery broker unavailable
- WHEN the request exceeds the 30-view inline limit
- THEN the response is `503` with a retryable message and no batch is created
- WHEN instead the request is within the inline limit
- THEN it runs synchronously and returns the same outcome shape as the polled path

## MODIFIED Requirements

### Requirement: R-DELTA-I. Simulation detail page exposes "Analyze projections" entry point

**GIVEN** a simulation detail page at `/projects/{projectId}/simulations/{simId}/`,
**WHEN** the simulation has completed,
**THEN** the page MUST render an "Analyze projections" button,
**AND** `{simId}` MUST be the UUID of the current simulation,
**AND** the panel's analysis action is only offered when the simulation has stored geometry (the projections render from it; the endpoint refuses otherwise — R-DELTA-K),
**AND** clicking the button MUST open the direct-analysis panel on the same page (a client-side toggle with `aria-expanded`, no route transition),
**AND** the panel MUST offer the same options the projection export offers — `grid` (az/el step, defaults 30°/30°) or `fibonacci` (n, default 50), `img_size` (default 512) and `algorithm` (default `granulated_2012`) —
**AND** launching from the panel MUST submit to the single-simulation endpoint (R-DELTA-K), poll the job's per-view progress and link each created batch at `/projects/{projectId}/fraktal/batch/{batchId}`,
**AND** the ZIP upload flow MUST remain unchanged on its own page (for external images and photographs): the button no longer navigates there.

#### Scenario I.1 — Happy path: button navigates with correct params

- GIVEN a completed simulation with `sim_id = "abc-123"`
- WHEN the user clicks "Analyze projections"
- THEN the panel opens on the simulation page scoped to exactly that simulation: `projectId` and `abc-123` (the UUID of the current simulation — the "correct params" of the title)
- AND no route transition occurs (the historical title is kept verbatim per the archive rule; the "navigation" it names is the panel opening, not a route change)

#### Scenario I.2 — Button absent when simulation not yet complete

- GIVEN a simulation whose status is "running" or "pending"
- WHEN the simulation detail page renders
- THEN the "Analyze projections" button is NOT shown
- AND no analysis panel is offered

#### Scenario I.3 — Button present for completed simulation

- GIVEN a simulation with status "completed"
- WHEN the simulation detail page renders
- THEN the "Analyze projections" button IS visible and carries `aria-expanded` reflecting the panel state

#### Scenario I.4 — Panel launches the direct job and shows per-view progress

- GIVEN the panel open on a completed simulation
- WHEN the user launches the analysis
- THEN the request goes to the R-DELTA-K endpoint and the panel shows "Analyzing view {current} of {total}" while the job runs
- AND on success the panel links the created batch at `/projects/{projectId}/fraktal/batch/{batchId}`

#### Scenario I.5 — Errors surface in the panel

- GIVEN the panel open
- WHEN the request fails (guard, network or job error)
- THEN the panel shows the error message and the button becomes usable again
- AND no navigation to the batch upload page occurs
