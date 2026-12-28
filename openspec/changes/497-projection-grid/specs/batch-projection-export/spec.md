## MODIFIED Requirements

### Requirement: Mode Config Validation

The system MUST validate config per mode. `grid` MUST accept exactly one of two forms: the **count form** `{n_az, n_el}` with strict integers `1 ≤ n_az ≤ 360` and `2 ≤ n_el ≤ 181`, or the **step form** `{az_step, el_step}` with `1 ≤ step ≤ 360`. A `grid` config carrying keys from both forms MUST be rejected, and so MUST a half-specified form (one key of a pair without the other). `legacy` requires the step form `{az_step, el_step}` with `1 ≤ step ≤ 360` and MUST NOT accept the count form. `fibonacci` requires `{n: int, 1 ≤ n ≤ 1000}`. Unknown extra keys in config MUST be ignored — including count keys in a `legacy` config, which MUST NOT switch the sweep to the count grid.

The count caps are a correctness bound, not a budget: projection filenames round the direction to whole degrees, so 360 azimuths and 181 elevations (`[-90, 90]` inclusive) are exactly one point per degree, and anything finer produces colliding names.

#### Scenario: Grid with missing az_step

- WHEN POST with `mode: "grid", config: {el_step: 30}` (no `az_step`)
- THEN 400 response

#### Scenario: Fibonacci with n out of range

- WHEN POST with `mode: "fibonacci", config: {n: 0}`
- THEN 400 response

#### Scenario: Extra config keys ignored

- WHEN POST with `mode: "fibonacci", config: {n: 100, unknown_key: "x"}`
- THEN 202 Accepted (extra key silently ignored)

#### Scenario: Grid by point count

- WHEN POST with `mode: "grid", config: {n_az: 10, n_el: 5}`
- THEN 202 Accepted, and each simulation yields `10·(5−2)+2 = 32` projections with both poles emitted once

#### Scenario: Grid mixing both forms

- WHEN POST with `mode: "grid", config: {n_az: 10, n_el: 5, az_step: 30, el_step: 30}`
- THEN 400 response naming the ambiguity (either `n_az`/`n_el` or `az_step`/`el_step`, not both)

#### Scenario: Grid point counts above the name-collision caps

- WHEN POST with `mode: "grid", config: {n_az: 361, n_el: 5}` or `{n_az: 10, n_el: 182}`
- THEN 400 response naming the field that exceeds its cap

#### Scenario: Grid point counts must be whole numbers

- WHEN POST with `mode: "grid", config: {n_az: 10.6, n_el: 5}`
- THEN 400 response — the value is not truncated to 10

#### Scenario: Legacy config with stray point counts

- WHEN POST with `mode: "legacy", config: {az_step: 90, el_step: 90, n_az: 4, n_el: 3}`
- THEN 202 Accepted and the sweep is the step sweep (12 directions, no pole dedup), not the 6 directions the counts would give

---

### Requirement: Frontend Selection Panel

The system MUST render a "Export Projections" panel on the parametric study results view when at least one simulation is completed. The panel MUST include: per-sim checkboxes, select-all/deselect-all controls, a selected-count display, a mode selector reusing `ProjectionControls`, and a "Generate & Export" button disabled when zero sims are selected.

In `grid` mode the panel MUST offer a *Grid definition* selector with both forms (number of points / angle step) and MUST bound the point inputs at the backend's own caps (`n_az ≤ 360`, `n_el ≤ 181`), disabling submission and naming the violation rather than letting the request become a 400. Fractional point counts MUST be rounded, never truncated, so the grid previewed is the grid sent.

#### Scenario: Panel visibility

- GIVEN study has at least one completed sim
- WHEN user views parametric study results
- THEN "Export Projections" panel is visible/expandable

#### Scenario: Generate button disabled when none selected

- GIVEN panel is open, no checkboxes checked
- THEN "Generate & Export" button is disabled

#### Scenario: Select all

- GIVEN 5 completed sims visible
- WHEN user clicks "Select all"
- THEN all 5 checkboxes are checked and counter shows "5 of 5 selected"

#### Scenario: Grid definition selector

- GIVEN the panel is open in `grid` mode
- WHEN the user switches *Grid definition* to "Number of points"
- THEN the `n_az`/`n_el` inputs replace the step inputs and the POSTed config carries `{n_az, n_el}`

#### Scenario: Point counts past the caps are refused in the form

- GIVEN the panel is open in `grid` mode with the count form selected
- WHEN the user enters `n_az = 999999`
- THEN an error naming the cap is shown, "Generate & Export" is disabled, and no request is sent
