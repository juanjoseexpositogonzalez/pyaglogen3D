# fractal-estimators-alternative Specification

## Purpose
Three estimators that complement the Rg-scaling fit and box counting: the correlation integral (the grid-free candidate arbiter where those two disagree), the sandbox (mass-radius) dimension and lacunarity per box scale, with their pyo3 bindings and a comparative diagnostic. Introduced by #334.

## Requirements

### Requirement: R1. Correlation dimension with a cell sum and a direct witness

The engine SHALL compute the correlation dimension `ν` from
`C(r) = 2/(N(N−1)) Σ_{i<j} Θ(r − d_ij) ~ r^ν` and SHALL offer two sums that must give
identical counts: spatial cells (O(N) per radius) and the direct O(N²) sum.

#### Scenario: Cells and direct agree exactly

- GIVEN a 300-point cloud and six radii
- WHEN the correlation integral is summed by cells and directly
- THEN `log C(r)` is identical for both at every radius and the fitted ν is identical

#### Scenario: Reads the reference dimensions

- GIVEN a uniform cube (3000 points) the correlation dimension reads 3 within ±0.25
- GIVEN a 3D Cantor dust (k=8) it reads ln 8/ln 3 within ±0.25

### Requirement: R2. Sandbox (mass-radius) dimension

The engine SHALL fit `M(r) ~ r^D` where `M(r)` is the number of centres within `r` of
the cloud's centroid (default; overridable).

#### Scenario: Reads cube, plane and line

- GIVEN a 10^3 grid cube, a 50^2 grid plane and a 500-point line
- WHEN the sandbox dimension is computed
- THEN it reads 3 (±0.3), 2 (±0.25) and 1 (±0.15) respectively

### Requirement: R3. Lacunarity per box scale

The engine SHALL compute, per box side `s` aligned to the cloud's minimum corner,
`Λ(s) = <m²>/<m>²` over the occupied boxes.

#### Scenario: Uniform fill vs clumped cloud

- GIVEN a uniform grid cube at its own cell size
- THEN Λ is close to 1 (±0.5)
- GIVEN a dense clump plus sparse points
- THEN Λ is clearly above 1 (>1.5)

### Requirement: R4. Pyo3 bindings and the comparative diagnostic

The three estimators SHALL be callable from Python as dict results, and a diagnostic
SHALL measure all five estimators (Rg-scaling, box counting 3D, correlation, sandbox,
lacunarity) on the same agglomerates (target Df × N × 10) producing a CSV and a figure.

#### Scenario: The diagnostic runs on the grid

- GIVEN target Df in {1.6, 1.8, 2.0, 2.2, 2.5}, N in {256, 1024, 4096}, 10 replicates
- WHEN the diagnostic runs
- THEN the CSV carries the five estimator columns per agglomerate and the figure
  plots estimate vs target Df with one curve per N

### Requirement: R5. Sheet vs diagnostic decision

The change SHALL record which estimator is shown on the simulation sheet and which
stays a diagnostic-only view.

#### Scenario: The decision names an independent arbiter or says there is none

- GIVEN the §7 table of the five estimators
- WHEN the decision is written
- THEN the sheet keeps Rg-scaling, the three new estimators stay diagnostic, and a
  mass-radius estimator (sandbox) is NOT claimed to independently arbitrate the
  Rg-scaling-vs-box-counting dispute (same mass-radius family).
