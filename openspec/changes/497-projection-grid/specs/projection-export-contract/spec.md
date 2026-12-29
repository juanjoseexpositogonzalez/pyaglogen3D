## MODIFIED Requirements

### Requirement: R8. Mode rejection and validation

**GIVEN** a request with invalid or missing mode-specific parameters,
**WHEN** the backend validates the payload,
**THEN** it MUST respond with HTTP 400 and a JSON error body containing an explicit, field-level message identifying the violation (no silent coercion, no partial run).

`mode=grid` accepts exactly one of two forms: the **count form** `n_az`/`n_el` — which is R1, unchanged — or the **step form** `az_step`/`el_step`, a sweep over `az ∈ [0, 360)` and `el ∈ [-90, 90]` with no pole dedup. Supplying keys from both forms, or one key of a pair without the other, MUST be rejected. The count form MUST take strict integers within `1 ≤ n_az ≤ 360` and `2 ≤ n_el ≤ 181`: those bounds are one direction per whole degree, which is the point at which the R4 filenames — written at integer-degree resolution — begin to collide. A value that is not a whole number MUST be rejected, never truncated.

#### Scenario 8.1 — Grid missing `n_el`
- **Input**: `mode=grid, n_az=5` (no `n_el`)
- **Expected**: 400; error message mentions `n_el` is required for grid mode.

#### Scenario 8.2 — Fibonacci missing `n`
- **Input**: `mode=fibonacci` (no `n`)
- **Expected**: 400; error message mentions `n` is required for fibonacci mode.

#### Scenario 8.3 — Unknown mode
- **Input**: `mode=nonsense`
- **Expected**: 400; error message mentions `mode` is not one of the accepted values (`grid`, `fibonacci`, `legacy`).

#### Scenario 8.4 — `n_az` below minimum
- **Input**: `mode=grid, n_az=0, n_el=5`
- **Expected**: 400; error message says `n_az` must be ≥ 1.

#### Scenario 8.5 — `n_el` below minimum
- **Input**: `mode=grid, n_az=5, n_el=1`
- **Expected**: 400; error message says `n_el` must be ≥ 2 (both poles required; a single elevation is degenerate).

#### Scenario 8.6 — `n` above hard cap
- **Input**: `mode=fibonacci, n=10001`
- **Expected**: 400; error message says `n` exceeds the maximum of `10000` (cap chosen to bound server-side resource usage; see proposal §5.3 / Open Q2 for the concrete cap).

#### Scenario 8.7 — `n` below minimum
- **Input**: `mode=fibonacci, n=0`
- **Expected**: 400; error message says `n` must be ≥ 1.

#### Scenario 8.8 — Grid by angle step
- **Input**: `mode=grid, az_step=30, el_step=30`
- **Expected**: 200/202; the sweep's own count (12 azimuths × 7 elevations = 84), poles repeated per azimuth — R1's dedup does not apply to this form.

#### Scenario 8.9 — Grid mixing counts and steps
- **Input**: `mode=grid, n_az=10, n_el=5, az_step=30, el_step=30`
- **Expected**: 400; error message says the two forms are mutually exclusive.

#### Scenario 8.10 — Grid step without its pair
- **Input**: `mode=grid, az_step=30` (no `el_step`)
- **Expected**: 400; error message mentions `el_step`.

#### Scenario 8.11 — Point counts above the name-collision caps
- **Input**: `mode=grid, n_az=361, n_el=5`, or `mode=grid, n_az=10, n_el=182`
- **Expected**: 400; error message names the field and its cap (360 / 181).

#### Scenario 8.12 — Point counts must be whole numbers
- **Input**: `mode=grid, n_az=10.6, n_el=5`
- **Expected**: 400; the request is refused rather than truncated to `n_az=10`.

#### Scenario 8.13 — Legacy ignores stray point counts
- **Input**: `mode=legacy, az_step=90, el_step=90, n_az=4, n_el=3`
- **Expected**: the legacy sweep runs (12 directions, no dedup); the count keys are ignored extra keys and MUST NOT switch the sweep to the R1 grid.
