# 334-alternative-estimators

## Why

Issue #334: the app's reported Df comes from the Rg-scaling fit; box counting is an
independent contrast. In the high-Df band the two disagree (a 500-particle cloud at
target 2.7: engine 2.815 vs box counting 2.417) and today no third estimator
arbitrates. Three complementary estimators are added — correlation integral, sandbox
(mass-radius) and lacunarity — with the correlation dimension as the candidate arbiter
(grid-free, so no alignment bias).

## What Changes

- `fractal-estimators-alternative` (ADDED) `R1`: correlation integral
  `C(r) = 2/(N(N−1)) Σ_{i<j} Θ(r − d_ij) ~ r^ν`, summed by spatial cells (O(N) per
  radius) with the direct O(N²) sum as the exact parity witness.
- `R2`: sandbox / mass-radius — `M(r)` = centres within `r` of the cloud's centroid,
  fitted as `M ~ r^D`.
- `R3`: lacunarity per box scale — `Λ(s) = <m²>/<m>²` over the occupied boxes (`Λ = 1`
  for a uniform fill; it is not a dimension, it complements them).
- `R4`: the engine exposes them via pyo3 (`correlation_dimension`, `sandbox_dimension`,
  `lacunarity` → dicts) and a comparative diagnostic (§7) runs the five estimators on a
  grid of real agglomerates plus known-Df 3D figures.
- `R5`: a written decision on which estimator is shown in the simulation sheet and
  which stays a diagnostic.
