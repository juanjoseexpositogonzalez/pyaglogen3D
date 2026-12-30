## MODIFIED Requirements

### Requirement: R5. Sheet vs diagnostic decision

The change SHALL record which estimator is shown on the simulation sheet and which
stays a diagnostic-only view.

On the sheet the three estimators stay diagnostic. In the batch (#510) a study MAY list
`sandbox`, `correlation` and `lacunarity` in `fractal_estimators`; each listed one MUST
then be computed after every simulation with the binding defaults and stored in
`metrics["fractal_estimators"][<name>]` — `dimension`, `stderr`, `r2` for sandbox and
correlation; `box_sizes`, `lacunarity`, `occupied_boxes` and the scalar
`lacunarity_mean` (mean of Λ over the measured scales) for lacunarity. Storing them does
not change the decision below: sandbox still does not arbitrate between Rg-scaling and
box counting.

#### Scenario: The decision names an independent arbiter or says there is none

- GIVEN the §7 table of the five estimators
- WHEN the decision is written
- THEN the sheet keeps Rg-scaling, the three new estimators stay diagnostic, and a
  mass-radius estimator (sandbox) is NOT claimed to independently arbitrate the
  Rg-scaling-vs-box-counting dispute (same mass-radius family).

#### Scenario: A batch study stores the listed estimators only

- GIVEN a study with `fractal_estimators` `["sandbox", "lacunarity"]`
- WHEN one of its simulations completes
- THEN `metrics["fractal_estimators"]` holds exactly `sandbox` and `lacunarity`, and `lacunarity_mean` equals the mean of the stored `lacunarity` list
