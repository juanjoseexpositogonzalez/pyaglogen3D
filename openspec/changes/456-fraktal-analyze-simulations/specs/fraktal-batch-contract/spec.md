# Delta: fraktal-batch-contract

## ADDED Requirements

### Requirement: R-DELTA-S. Direct simulation FRAKTAL analysis (server-side projections)

**GIVEN** a project with a study whose simulations are completed and carry geometry,
**WHEN** the authenticated owner POSTs `simulation_ids`, `mode` (`grid` | `fibonacci`), `config` (`img_size`, plus `az_step`/`el_step` for grid or `n` for fibonacci) and optionally `algorithm` to `/api/v1/projects/{project_pk}/studies/{study_pk}/fraktal/analyze-simulations/`,
**THEN** the endpoint MUST return 202 with `{job_id, status: "queued", total_sims, total_images}` and enqueue one async job,
**AND** MUST return 400 for an empty `simulation_ids`, simulations outside the study, simulations not completed or without geometry, an invalid mode/config, more than 50 simulations, or more than 2000 total projections,
**AND** the job MUST render each simulation's projections server-side with the same pipeline as the study export (`render_projection_dual_png`, directions from `_compute_directions`, per-image `pixels_per_100nm = 100 * img_size / (max(bbox_w, bbox_h) * 1.04 * scale_factor_nm)` with `get_scale_factor_nm`),
**AND** the job MUST analyze those images through the same batch path as a ZIP upload (`analyze_fraktal_batch_per_image_scale` + `persist_batch_results`, scientific PNG as engine input when present),
**AND** MUST create ONE `FraktalBatch` per simulation with `origin="simulation"`, `sim_id` set, and `dpo_used` resolved from `sim_dpo_nm = get_primary_particle_diameter_nm(parameters)` with auto-calibration OFF,
**AND** MUST report per-simulation progress and isolate per-simulation failures in `failed_sims` without aborting the remaining simulations,
**AND** the created batches MUST be readable through the existing batch views (drill-down, PNG, CSV, distributions) unchanged.

#### Scenario: Happy path — two simulations, one batch each

- GIVEN two completed simulations with geometry in the study
- WHEN POST with `{simulation_ids: [a, b], mode: "fibonacci", config: {n: 4, img_size: 64}}`
- THEN 202 with `total_sims: 2`, `total_images: 8`
- AND the job creates two `FraktalBatch` rows, one per simulation, both `origin="simulation"` with their `sim_id`, each with 4 `FraktalBatchImage` rows carrying positive `pixels_per_100nm`

#### Scenario: Foreign simulation rejected

- WHEN POST includes a simulation that does not belong to the study
- THEN 400 with `Some simulation_ids do not belong to study <study_pk>`

#### Scenario: Size caps

- WHEN POST lists more than 50 simulations, or the requested views exceed 2000 total images
- THEN 400 with an explicit cap message

#### Scenario: Partial failure isolation

- GIVEN two simulations where one has unreadable geometry
- WHEN the job runs
- THEN the readable simulation still produces its batch and the failing one appears in `failed_sims`

#### Scenario: Unauthenticated

- WHEN POST without auth
- THEN 401/403
