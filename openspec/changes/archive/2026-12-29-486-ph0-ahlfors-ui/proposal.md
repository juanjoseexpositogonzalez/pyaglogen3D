# 486-ph0-ahlfors-ui

## Why

#467 delivered PH₀ and the Ahlfors regularity diagnostic to the engine and its pyo3 bindings, with payload and UI integration explicitly out of scope. The consequence is that nothing in the application shows them: they are reachable only from Python. #486 brings them to the place a user asks the question — the simulation's own page.

Phase 0 (recorded in the issue) measured two things that shape this delta. Both estimators run in ≤0.01 s on this repository's sizes, so the endpoint answers synchronously; and with the §7 defaults PH₀ needs roughly 200 primaries and Ahlfors roughly 300, so on a 100–150 particle run — the everyday size here — both refuse. The owner's decision (option 2) was to expose the parameters that govern those refusals, with a warning attached to any result taken away from the validated defaults.

## What Changes

- `fractal-estimators-ph0-ahlfors` gains `R5` (ADDED): `POST /api/v1/projects/{project_pk}/simulations/{pk}/fractal-estimators/` computes both estimators synchronously over the simulation's stored geometry and returns each one's result or its refusal independently; the simulation page renders them with the Ahlfors `regularity_ratio` in the reading, a refusal shown as the engine's own sentence, and the four exposed parameters (`m_min`, `max_fraction`, `min_count`, `r_max_factor`) behind an advanced control that warns whenever a value leaves the §7 defaults.
- Nothing is persisted: no model change, no migration, no entry in `metrics`, no CSV column. The estimators stay a measurement taken on request.
- Note: #467's change is still pending archive, so this delta adds to a capability that becomes canonical when that change is archived.
