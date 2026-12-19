# Delta: fractal-estimators-ph0-ahlfors

## ADDED Requirements

### Requirement: R1. PH₀ dimension estimator (engine)

The engine MUST provide `ph0_dimension(points, alpha, m_values?, n_m, m_min, max_fraction, n_reps, seed?)` computing the degree-0 persistent-homology dimension of a point set (Schweinhart: `E⁰_α(x) = Σ_{e ∈ EMST(x)} |e|^α ~ m^{(d−α)/d}`, so `D = α/(1−b)` with `b` the slope of `log E` against `log m`), where the EMST is computed with Prim's algorithm over the complete graph — the MST of the complete graph IS the EMST of the point set, so no Delaunay triangulation or external crate is needed (owner decision: option A, no new mandatory dependencies).

The saturation rule MUST hold: the regression draws `n_m` sizes `m` from `m_min` up to `max_fraction × N` (defaults `n_m=7`, `m_min=30`, `max_fraction=0.2`, `n_reps=10` random subsamples per size), because an `m ≈ N` sample measures the monomer scale, not the aggregate; a warning MUST be emitted when `max_fraction > 0.3` or `N < 500`.

The function MUST refuse with a readable `Err`: non-finite or non-positive `alpha`, fewer than 50 points, non-finite coordinates, `max_fraction` outside `(0, 1]`, `n_reps < 2`, fewer than 4 distinct `m` values, and a fitted `b ≥ 1` (which would give `D ≤ 0`); it MUST emit a warning when `alpha ≥ D`.

The result MUST carry: `dimension`, `dimension_stderr` (α·σ_b/(1−b)²), `slope`, `intercept`, `r2`, `alpha`, the `m_values` used, per-`m` `log_e_mean`/`log_e_std`, `n_points`, `n_reps`, and `warnings`.

#### Scenario: Cantor dust recovers the reference dimension

- GIVEN the random 3D Cantor dust generator (k=7, 5 levels → N=16807, reference D=1.7712) as the point set
- WHEN `ph0_dimension` runs with its defaults and a fixed seed
- THEN the returned dimension is within the reference tolerance (1.7712 ± 0.15, measured: ≈1.874) and the same seed reproduces the same numbers

#### Scenario: a solid volume measures ≈3, a straight segment ≈1

- GIVEN uniformly random points in the unit cube (volume)
- WHEN `ph0_dimension` runs
- THEN the dimension is ≈3
- AND GIVEN points along a line segment, the dimension is ≈1

#### Scenario: the saturation rule is enforced and warned

- GIVEN a caller passing `max_fraction = 0.5` on a 1000-point set
- WHEN `ph0_dimension` runs
- THEN the result carries a warning naming the saturation rule (`max_fraction > 0.3`)

#### Scenario: invalid inputs are refused before any compute

- GIVEN 40 points (below the 50 floor), or `alpha = 0`, or non-finite coordinates
- WHEN `ph0_dimension` runs
- THEN a readable `Err` names the violated constraint and no computation happens

---

### Requirement: R2. Ahlfors regularity diagnostic (engine)

The engine MUST provide `ahlfors_regularity(points, radii?, n_radii, min_count, r_max_factor, interior_only, n_centers?, d?, seed?)` computing the Ahlfors–David regularity numbers of a point set: for each center, `N(x, r)` (excluding the point itself) over a geometric ladder of `n_radii` radii from `r_min` to `r_max = r_max_factor × Rg` (defaults `n_radii=8`, `min_count=10`, `r_max_factor=0.5`, `interior_only=true`, `n_centers=500` subsampled centers), with `r_min` set per center so `N ≥ min_count`.

It MUST report: the global exponent `Q` (median of `log N` vs `log r`), the per-center local slopes summarized as `slope_mean/std/p05/p95`, and the normalized regularity constants `c` (5th percentile) and `C` (95th percentile) of `ρ = N/r^D` with `regularity_ratio = C/c` and its minmax variant. No boolean "is regular" MUST be produced — only the numbers.

The function MUST refuse with a readable `Err` when a usable scale range does not exist (`r_min ≥ r_max / 2`: compact clusters with no interior centers have no range to measure) — the caller sees the reason instead of a silent NaN; when only SOME centers lack a range, they MUST be dropped (`n_centers_dropped`) with the rest still measured.

#### Scenario: Cantor dust slopes match the reference

- GIVEN the same random 3D Cantor dust (k=7, 5 levels)
- WHEN `ahlfors_regularity` runs with a fixed seed
- THEN `slope_mean` is ≈1.8 (reference 1.80, measured: 1.806) and the same seed reproduces it

#### Scenario: a uniform cube reports the volume exponent

- GIVEN uniformly random points in the unit cube
- WHEN `ahlfors_regularity` runs
- THEN `slope_mean` is ≈3

#### Scenario: no scale range is a readable refusal

- GIVEN a point set whose centers all lack an interior scale range (compact blob)
- WHEN `ahlfors_regularity` runs
- THEN a readable `Err` names the missing scale range and nothing is reported as if measured

---

### Requirement: R3. Python bindings expose both estimators as dicts

The pyo3 surface MUST expose `ph0_dimension` and `ahlfors_regularity` as module functions taking a `(N,3)` float array of centers (plus the engine parameters, with the same defaults) and returning plain dicts with the result fields of R1/R2; invalid inputs MUST raise `ValueError` with the engine's readable message before any compute, and both functions MUST be reproducible from a caller-supplied seed.

#### Scenario: smoke from Python with the reference numbers

- GIVEN the Cantor dust point set from Python via the wheel
- WHEN `ph0_dimension(...)` and `ahlfors_regularity(...)` are called with fixed seeds
- THEN the dicts carry the reference values (dimension ≈1.874, slope_mean ≈1.806, Q ≈1.817)

#### Scenario: engine refusals surface as Python ValueError

- GIVEN 40 points passed to `ph0_dimension`
- WHEN the call executes
- THEN a `ValueError` naming the 50-point floor is raised and no computation runs

---

### Requirement: R4. Validation on real agglomerates (§7 evidence)

The estimators MUST be validated on real pyAgloGen3D agglomerates — not only synthetic references — with the run recorded as reproducible artifacts: 150 agglomerates (5 target Df values 1.6/1.8/2.0/2.2/2.5 × N ∈ {256, 1024, 4096, 16807?} × 10 seeds, tunable_cc kf=1.3), the per-agglomerate table and the summary figure stored under `docs/validation/467/`, and the validation script versioned at `scripts/validate_ph0_ahlfors.py`.

The recorded evidence MUST include the honest negatives: Ahlfors produces no scale range on compact clusters (N=256 at Df ≥ 2.0; Df ≥ 2.2 at N=4096) — recorded as NaN/absent in the table, never as a fabricated measurement.

#### Scenario: the validation table exists and is honest

- GIVEN `docs/validation/467/validation.csv`
- WHEN the validation is inspected
- THEN it carries the 150 rows with per-agglomerate `bc3d_df`, `ph0_df` and Ahlfors columns, and the no-range runs appear as NaN (not zero, not imputed)

#### Scenario: the estimators sit closer to the target than box-counting on real agglomerates

- GIVEN the §7 summary (means per target Df)
- WHEN comparing the three estimators
- THEN PH₀ (1.72/1.95/2.19/2.42/2.53) and Ahlfors slope_mean (1.68/1.89/2.10/2.30/2.50) sit closer to the target (1.6–2.5) than 3D box-counting (1.47/1.62/1.73/1.78/1.98), which compresses the high-Df end
