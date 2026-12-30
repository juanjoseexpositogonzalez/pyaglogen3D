## MODIFIED Requirements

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
**AND** (#512) `simulation_ids` MAY be the string `"all"`, which MUST take every simulation of the study that is `completed` and carries geometry, in creation order; the caps of 50 simulations and 2000 total projections MUST apply only to an explicit list; with `"all"` the 2000-projection cap MUST apply per simulation (400 `Too many projections per simulation`), as for a study's `fraktal_config`, and the job MUST work in tandas of 50 simulations, a failure loading a tanda failing only that tanda's simulations,
**AND** (#512) an optional boolean `force` MUST be accepted (400 for a non-boolean); with `force: false` — the default for `"all"` — a simulation that already has a finished batch with the same configuration MUST be skipped, where *finished* means an `origin="simulation"` batch with at least one successful projection and *same configuration* means the same algorithm, projection mode and normalized config, a batch made before #512 (no stored config) counting when its algorithm matches; an explicit list without `force` MUST behave exactly as before #512,
**AND** (#512) a request using `"all"` or sending `force` MUST report `skipped` (the number of simulations skipped) in its response, and when nothing is left to analyze MUST answer 200 `{status: "done", batches: [], failed_sims: [], total_sims: 0, successful_sims: 0, total_images: 0, skipped}` without enqueuing a job.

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

#### Scenario: The whole study, skipping what is analyzed

- GIVEN a study with three completed simulations, one already analyzed with the requested configuration and one analyzed before #512 with the requested algorithm
- WHEN POST with `{simulation_ids: "all", mode: "grid", config: {...}}`
- THEN 202 with `skipped: 2` and a job over the remaining simulation only
- AND the same request with `force: true` answers `skipped: 0` and a job over all three

#### Scenario: An explicit list is unchanged

- GIVEN an explicit `simulation_ids` list without `force`
- WHEN POST
- THEN the response is exactly the pre-#512 `{job_id, status, total_sims, total_images}`, with no `skipped` key, and analyzed simulations are not skipped

## ADDED Requirements

### Requirement: R-DELTA-T. FRAKTAL queued after each batch simulation (#512)

`ParametricStudy.fraktal_config` MUST be either null (the default) or `{algorithm, mode, config}`, validated with the R-DELTA-S rules (algorithm `granulated_2012` | `voxel_2018`, mode `grid` | `fibonacci`, config normalized by the same parser, both grid forms of #497) and at most 2000 projections per simulation; an invalid value MUST be a 400 naming `fraktal_config`. When a simulation of such a study completes, the system MUST enqueue one R-DELTA-K analysis per distinct `fraktal_config` among its studies, with the study's project and its owner, and MUST NOT wait for it: the simulation is `completed` before the analysis runs, and neither a broker failure nor a FRAKTAL failure changes its status. A study whose `fraktal_config` is null MUST enqueue nothing.

#### Scenario: A configured study queues one analysis per simulation

- GIVEN a study with `fraktal_config = {algorithm: "granulated_2012", mode: "grid", config: {...}}`
- WHEN one of its simulations completes
- THEN one single-simulation FRAKTAL job is enqueued for it with that configuration
- AND the simulation is already `completed`

#### Scenario: Over 2000 projections is refused

- GIVEN `fraktal_config` with `mode: "grid"`, `az_step: 1`, `el_step: 1`
- WHEN the study is created
- THEN 400 naming `fraktal_config` and the 2000 limit

### Requirement: R-DELTA-U. FRAKTAL medians in the study summary and CSV (#512)

For a study with a `fraktal_config`, each simulation reads its latest finished `origin="simulation"` batch for that configuration (same configuration as in R-DELTA-S); a study without one MUST show no FRAKTAL, so batches of different configurations are never mixed. The study's `fractal-analysis` summary MUST add, to every config, `fraktal_df` (the batch's median Df over its successful projections) and `fraktal_kf` (the median kf of those projections), with the estimator statistics, when some completed simulation has such a batch; a batch whose projections carry no kf MUST count as a `fraktal_kf` error. The study CSV MUST add `Fraktal_Df` and `Fraktal_kf` (4 decimals, the user's CSV locale) before `Partial` under the same condition, with empty cells for a simulation without such a batch. A study without any such batch MUST produce its summary and CSV exactly as before.

#### Scenario: A study without FRAKTAL keeps its output

- GIVEN a study without `fraktal_config`, or none of whose simulations has a finished simulation batch for it
- WHEN its summary and CSV are read
- THEN no `fraktal_df`/`fraktal_kf` key and no `Fraktal_Df`/`Fraktal_kf` column appear
