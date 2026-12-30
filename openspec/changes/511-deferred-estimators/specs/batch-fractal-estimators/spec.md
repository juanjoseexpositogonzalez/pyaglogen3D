## ADDED Requirements

### Requirement: R1. Deferred Run Request and Work Set

`POST /projects/{project_pk}/studies/{pk}/run-fractal-estimators/` MUST accept `{"estimators": [...], "force": false}`. The names MUST be validated as the study's `fractal_estimators` field is (#510): any of `ph0`, `ahlfors`, `sandbox`, `correlation`, `lacunarity`, without repeats; an unknown name, a repeat, a non-list, an empty or absent list, or a non-boolean `force` MUST answer 400 with an `error` naming the problem and MUST take no claim.

The work set MUST be the study's simulations with `status = "completed"` and a geometry. A simulation MUST be skipped when `metrics["fractal_estimators"]` already stores a block for every asked estimator (a stored refusal included), unless `force` is true. Only the missing names MUST be computed, with the function the inline path uses, and merged name by name into `metrics["fractal_estimators"]`, in storage order, so blocks the run does not recompute and the rest of `metrics` survive.

#### Scenario R1.1 — Only what is missing is computed

- GIVEN a completed simulation storing `sandbox` and another storing nothing
- WHEN the run asks for `["sandbox", "lacunarity"]` without `force`
- THEN the first keeps its `sandbox` block unchanged and gains `lacunarity`
- AND the second stores both

#### Scenario R1.2 — Force recomputes

- GIVEN every simulation stores `sandbox`
- WHEN the run asks for `["sandbox"]` with `force: true`
- THEN every simulation is processed and none is skipped

#### Scenario R1.3 — An invalid name is a 400

- GIVEN a body `{"estimators": ["fractal"]}`
- WHEN it is posted
- THEN the answer is 400 and its `error` names `'fractal'`
- AND the study's `fractal_estimators_task_*` fields are unchanged

### Requirement: R2. Execution Boundary and Own Claim

A work set of at most 30 simulations MUST run during the request and answer 200 `{status: "completed", message, results}` with `results = {total, processed, skipped, failed, errors, estimators}`. A larger work set MUST answer 202 `{task_id, total}` and dispatch the Celery task `run_fractal_estimators_async`.

The deferred run MUST keep its claim in `fractal_estimators_task_id`, `fractal_estimators_task_state`, `fractal_estimators_task_payload` and `fractal_estimators_task_reserved_at`, and MUST NOT read or write the `box_counting_task_*` fields. Admission MUST decide under a row lock: a `dispatched` claim younger than the queue lease (3600 s + 300 s) or a `running` claim younger than the Celery hard limit + 300 s MUST answer 409 with its `task_id` on both paths; any other claim MUST be superseded by a new task id. The worker MUST run only the delivery the row names in `dispatched`, MUST move it to `running`, and MUST write `finished` only while the claim is still live. A failure or a revocation MUST write `failed` on the delivery's own claim only. A failed publish MUST answer 503 and write `failed`.

#### Scenario R2.1 — 31 simulations dispatch a task

- GIVEN a study with 31 completed simulations
- WHEN the run is posted
- THEN the answer is 202 `{task_id, total: 31}`
- AND the row holds that task id in `dispatched`

#### Scenario R2.2 — Two simultaneous runs take one claim

- GIVEN real PostgreSQL row locks and two runs posted at once on a study above the boundary
- WHEN both are admitted
- THEN one answers 202 and the other 409, and one task is published

#### Scenario R2.3 — The two claims coexist

- GIVEN a live box-counting claim
- WHEN a fractal-estimators run is posted above the boundary
- THEN it answers 202 and the box-counting fields are unchanged
- AND a live fractal-estimators claim does not stop `run-box-counting`

### Requirement: R3. Status and Cancel

`GET .../run-fractal-estimators/status/` MUST answer the box-counting status payload `{status, progress, current, total, error?}` plus `task_id`, where `status` is `processing`, `done`, `failed` or `cancelled`, read from the study row; a finished run MUST also carry `processed`, `skipped` and `failed` when the task result has them, and a live claim past its lease MUST read as `failed`. An optional `?task_id=` that the row does not name, or a study without a claim, MUST answer 404.

`POST .../run-fractal-estimators/cancel/` MUST retire a live claim as `cancelled` under the row lock and revoke the task after the commit, terminating it only when it is running, answering 200 `{status: "cancelled", task_id}`. Without a live claim it MUST answer 409.

#### Scenario R3.1 — Cancel retires a running claim

- GIVEN a `running` claim
- WHEN cancel is posted
- THEN the answer is 200 and the row reads `cancelled`
- AND the task is revoked with `terminate=True` after the commit

#### Scenario R3.2 — A worker claim and a cancel cannot both win

- GIVEN real PostgreSQL row locks and a `dispatched` claim
- WHEN the worker claims it while cancel is posted
- THEN either the cancel retires it and the worker ignores the delivery, or the worker runs and the cancel ends `cancelled` or answers 409 on a `finished` row

### Requirement: R4. Summary and CSV Surface

`GET .../fractal-analysis/` MUST add, to every config, `ph0` (PH₀ dimension), `ahlfors_Q`, `ahlfors_regularity_ratio`, `correlation`, `sandbox` and `lacunarity_mean`, each with the box-counting estimator statistics, when some completed simulation of the study stores that estimator. A refusal (`measured: false`) or a missing value MUST count in `errors` and add no value. No estimator MUST be presented as the correct one.

The study CSV MUST append, before `Partial`, `PH0_Df` and `PH0_StdError` (when some completed simulation stores `ph0`), `Ahlfors_Q` and `Ahlfors_Ratio` (`ahlfors`), `Corr_Df` (`correlation`), `Sandbox_Df` (`sandbox`) and `Lacunarity_Mean` (`lacunarity`), formatted with 4 decimals (6 for `PH0_StdError`) under the user's CSV locale. A refusal or an absent block MUST be an empty cell. A study with no stored estimator MUST produce the summary and the CSV exactly as before.

#### Scenario R4.1 — A study without estimators keeps its output

- GIVEN a study whose simulations store no fractal estimators
- WHEN its summary and CSV are read
- THEN the summary keys are `rg`, `bc_legacy`, `bc_windowed` only
- AND the CSV header has no estimator column

#### Scenario R4.2 — A refusal is an error and an empty cell

- GIVEN one simulation storing a measured PH₀ and another storing a PH₀ refusal
- WHEN the summary and CSV are read
- THEN `ph0.values` holds one value and `ph0.errors` is 1
- AND the refusal's `PH0_Df` cell is empty

### Requirement: R5. Frontend Run Control

The Fractal Analysis tab MUST offer a "Run fractal estimators" control with one checkbox per estimator and a `force` checkbox; it MUST be disabled until an estimator is picked, MUST post the picked names in storage order, MUST follow an asynchronous run to its end showing its progress, MUST offer Cancel while that run is in flight, MUST show the request's error, and MUST refresh the study's results and distributions when the run ends. It MUST show a distribution panel for each stored-estimator key the summary carries and none for the others.

#### Scenario R5.1 — Names travel in storage order

- GIVEN `Lacunarity` and `PH₀` picked, in that order, and `force`
- WHEN the run is started
- THEN the body is `{"estimators": ["ph0", "lacunarity"], "force": true}`
