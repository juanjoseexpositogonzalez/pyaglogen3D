## MODIFIED Requirements

### Requirement: R5. On-demand PH₀ + Ahlfors for one simulation (API and page)

The API MUST provide `POST /api/v1/projects/{project_pk}/simulations/{pk}/fractal-estimators/` computing both estimators over the simulation's stored geometry and answering **synchronously** — Phase 0 measured both at ≤0.01 s on this repository's sizes, so no job is created and nothing is polled. The request MUST be refused with `400` when the simulation is not completed or carries no geometry, and with `400` naming the field when a parameter falls outside its bounds.

The response MUST carry each estimator independently: PH₀ with `dimension`, `dimension_stderr`, `r2` and its `warnings`; Ahlfors with `Q`, `slope_mean`, `slope_std`, `c`, `C` and `regularity_ratio`. One estimator refusing MUST NOT suppress the other.

A refusal MUST be reported as a refusal and not as a failure: the response is `200`, the estimator is marked unmeasured, its numeric fields are `null` — never `0` and never an imputed value — and the engine's own message travels with it. This is the ordinary case below roughly 200 primaries for PH₀ and 300 for Ahlfors with the default parameters, which is where this project's everyday simulations sit.

Four parameters MUST be exposed to the caller — `m_min` and `max_fraction` for PH₀, `min_count` and `r_max_factor` for Ahlfors — defaulting to the values the §7 validation of #467 was run with, and the response MUST report both the parameters used and whether they are the defaults.

The simulation page MUST render the result beside the existing 3D box-counting analysis, with the Ahlfors `regularity_ratio` presented as the number that decides whether to trust the PH₀ estimate, a refusal shown with its reason, and the exposed parameters behind an advanced control. Whenever a parameter leaves its default the page MUST state, next to the numbers, that the estimate approaches the monomer scale — what #467's saturation rule exists to avoid — and is no longer comparable with the §7 validation.

Nothing MUST be persisted: no model field, no migration, no `metrics` entry and no CSV column. The estimators are a measurement taken on request.

The single exception is the batch (#510): when a `ParametricStudy` lists `ph0` or `ahlfors` in its `fractal_estimators` field, each of its simulations MUST compute them inline after it completes, with the same call this endpoint makes (default parameters, seed 42), and MUST store each listed block in `metrics["fractal_estimators"][<name>]` with the fields above, plus `n_centers_dropped` and `warnings` for Ahlfors. A refusal or an unexpected error MUST be stored as `{"measured": false, "error": <message>}` and MUST NOT fail the simulation. The endpoint itself still persists nothing.

#### Scenario: R5.1 — Both estimators measured on a large enough aggregate

- GIVEN a completed simulation whose geometry carries enough distinct primaries
- WHEN the endpoint runs with the default parameters
- THEN the response is `200` with both estimators marked measured, PH₀ carrying `dimension`/`dimension_stderr`/`r2` and Ahlfors carrying `Q`, the local-slope summary and `regularity_ratio`
- AND the reported parameters equal the §7 defaults with `defaults` true

#### Scenario: R5.2 — A refusal is an answer, with the engine's reason

- GIVEN a completed simulation of ~120 primaries
- WHEN the endpoint runs with the default parameters
- THEN the response is `200`, PH₀ is marked unmeasured with `dimension` `null` and the engine's message (`fewer than 4 distinct m values …`) in its `error`
- AND no numeric field is filled with `0` or any substitute value

#### Scenario: R5.3 — One estimator refusing leaves the other intact

- GIVEN a point set PH₀ can measure and Ahlfors cannot
- WHEN the endpoint runs
- THEN PH₀ reports its numbers and Ahlfors reports its refusal, in the same `200`

#### Scenario: R5.4 — Moving a parameter is allowed and disclosed

- GIVEN a simulation PH₀ refuses with the defaults
- WHEN the endpoint runs with `m_min` lowered
- THEN PH₀ measures, the response reports the parameters used and `defaults` false
- AND the page shows, beside the numbers, that the estimate approaches the monomer scale and is no longer comparable with the §7 validation

#### Scenario: R5.5 — Guards and bounds

- WHEN the simulation is not completed, carries no geometry, or a parameter falls outside its documented bounds
- THEN the response is `400` and nothing is computed

#### Scenario: R5.6 — A batch study that asks for them stores them

- GIVEN a study with `fractal_estimators` `["ph0"]`
- WHEN one of its simulations completes
- THEN its `metrics["fractal_estimators"]["ph0"]` carries the same `dimension` the endpoint returns for that geometry
- AND a study without the field writes no `fractal_estimators` entry, and the endpoint called on the same simulation leaves `metrics` unchanged
