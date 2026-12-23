# Fractal estimators: PH₀ dimension and Ahlfors regularity (#467)

Two geometry-level fractal estimators computed from the monomer centers of an aggregate, implemented in the Rust engine (`aglogen_core/engine/src/fractal/ph0.rs`, `ahlfors.rs`) and exposed by the Python bindings as `aglogen_core.ph0_dimension(...)` and `aglogen_core.ahlfors_regularity(...)`. Issue #467; Jira AGLO-52.

They complement — not replace — the existing estimators:

| Estimator | Input | Bias vs target Df (real agglomerates, §7) |
|---|---|---|
| Box-counting 3D | centers | compresses the high-Df end (1.47–1.98 for targets 1.6–2.5) |
| **PH₀** | centers (EMST) | positive bias, closest to target (1.72–2.53) |
| **Ahlfors slope_mean** | centers (counts) | close to PH₀ (1.67–2.50) |

## PH₀ dimension (degree-0 persistent homology)

Schweinhart (arXiv:1802.00533, arXiv:1808.02196); Jaquette & Schweinhart (arXiv:1907.11182). For a point set `x` of `m` samples:

```
E⁰_α(x) = Σ_{e ∈ EMST(x)} |e|^α ~ m^{(d−α)/d}
```

so plotting `log E⁰_α` against `log m` over a range of subsample sizes gives a slope `b`, and

```
D_PH0 = α / (1 − b),      σ_D = α·σ_b / (1−b)²
```

Under Ahlfors regularity of the measure, `D_PH0` equals the Hausdorff dimension — the theoretical guarantee the box-counting family lacks.

**Saturation rule (mandatory):** the regression draws subsample sizes `m ≪ N` (default up to `max_fraction = 0.2` of the points, `n_m = 7` sizes from `m_min = 30`, `n_reps = 10` random subsamples per size). A sample with `m ≈ N` measures the monomer scale (~2a), not the aggregate; the function warns when `max_fraction > 0.3`, when caller-supplied `m_values` top out above `0.3 × N` (explicit sizes run the same saturated regime), when `N < 500`, and when `α ≥ D`.

**EMST without dependencies (owner decision, option A):** Prim's algorithm over the complete graph, O(m²). The MST of the complete graph IS the EMST of the point set — identical to the Delaunay-based route, with no triangulation crate (and none of the Qhull coplanar degeneracies).

Refusals (readable `Err`/`ValueError`, before any compute): `alpha ≤ 0` or non-finite, `N < 50`, non-finite coordinates, a coordinate span above `1e153` on any axis (squared distances would overflow f64; the estimator is scale-free, rescale the cloud), `max_fraction ∉ (0,1]`, `n_reps < 2`, fewer than 4 distinct `m` values, a non-finite fitted slope (overflowed edge energies), fitted `b ≥ 1`.

Result dict: `dimension`, `dimension_stderr`, `slope`, `intercept`, `r2`, `alpha`, `m_values`, `log_e_mean`, `log_e_std`, `n_points`, `n_reps`, `warnings`.

## Ahlfors regularity diagnostic (Ahlfors–David)

The hypothesis the PH₀ guarantee rests on, reported as numbers — never as a boolean "is regular":

- For each center `x`: `N(x, r)` (excluding the point itself) over a geometric ladder of `n_radii = 8` radii, from a **global** `r_min` — the median over candidate centers of the `min_count`-th nearest-neighbour distance (a common ladder so the per-radius medians of `N(x, r)` are comparable across centers) — up to `r_max = r_max_factor × Rg` (`0.5` by default), `interior_only = true`, `n_centers = 500` subsampled centers. By construction ~half the centers carry `N(x, r_min) < min_count = 10`; the ladder anchors the medians, not each center.
- Global exponent `Q`: median of `log N` vs `log r`.
- Local slopes per center: `slope_mean`, `slope_std`, `slope_p05`, `slope_p95`.
- Normalized constants: `ρ = N / r^D` (D = the measured Ahlfors `Q` by default; pass `d` — e.g. the PH₀ dimension — to normalize against a caller-supplied exponent), `c` = 5th percentile, `C` = 95th percentile, `regularity_ratio = C/c` (and its minmax variant). Zero-count `(x, r)` pairs enter `ρ` as `0` — the strongest violation of the `c·r^Q` lower bound is kept, never filtered; a cloud whose `c` lands at 0 reports the honest infinite ratio.

**Honest negatives:** a center whose count is `0` at some radius of the ladder has no log-log slope and is dropped (`n_centers_dropped`); the rest are measured. When the whole cloud has no scale range (`r_min ≥ r_max/2` — compact clusters with no interior centers), the call refuses with a readable error instead of reporting a NaN as if measured. In the §7 validation both estimators refuse on real agglomerates, and every refusal is recorded as NaN, never imputed:

| Condition | PH₀ | Ahlfors |
|---|---|---|
| (1.8, 256) | measures 10/10 | 4/10 no range |
| (2.0, 256) | measures 10/10 | 10/10 no range |
| (2.0, 4096) | measures 10/10 | 6/10 no range |
| (2.2, 256) | measures 10/10 | 10/10 no range |
| (2.2, 4096) | measures 10/10 | 10/10 no range |
| (2.5, 256) | measures 10/10 | 10/10 no range |
| (2.5, 4096) | **9/10 ValueError** — `fewer than 4 distinct m values` (the agglomerate collapses to ~110–200 distinct primaries) | 10/10 no range |

Refusals: `N < 30`, non-finite coordinates, a coordinate span above `1e153` on any axis (same overflow rationale as PH₀), `min_count` outside `1..N`, `r_max_factor ≤ 0`, `n_radii < 3` (or explicit `radii` with fewer than 3 values), and the no-scale-range case above.

Result dict: `Q`, `local_slopes`, `slope_mean`, `slope_std`, `slope_p05`, `slope_p95`, `c`, `C`, `regularity_ratio`, `regularity_ratio_minmax`, `radii`, `n_centers`, `n_centers_dropped`, `warnings`.

## Reference checks (synthetic)

| Fixture | PH₀ | Ahlfors slope_mean |
|---|---|---|
| Random 3D Cantor dust (k=7, 5 levels, N=16807; reference D=1.7712) | ≈1.874 | ≈1.806 (reference 1.80) |
| Uniform cube (volume) | ≈3 | ≈3 |
| Straight segment | ≈1 | — |

## Validation on real agglomerates (§7)

`scripts/validate_ph0_ahlfors.py` — 150 agglomerates (target Df 1.6/1.8/2.0/2.2/2.5 × N ∈ {256, 1024, 4096} × 10 seeds, tunable_cc kf=1.3). Artifacts: `docs/validation/467/validation.csv` (per-agglomerate, including `n_placed` and the per-run `ph0_error`/`ahlfors_error` refusal messages — every NaN is evidenced, never inferred) and `validation.png` (survivor means with `n=` annotations).

Means per target Df (box-counting 3D / PH₀ / Ahlfors slope_mean):

| Df target | 1.6 | 1.8 | 2.0 | 2.2 | 2.5 |
|---|---|---|---|---|---|
| box-counting 3D | 1.48 | 1.59 | 1.71 | 1.75 | 1.94 |
| PH₀ | 1.72 | 1.95 | 2.19 | 2.42 | 2.65 |
| Ahlfors slope_mean | 1.67 | 1.89 | 2.10 | 2.29 | 2.50 |
| measured runs (PH₀ / Ahlfors) | 30/30 | 30/26 | 30/14 | 30/10 | 21/10 |

The means are recomputed per target Df over the non-NaN rows of `validation.csv` (never over the full grid: a NaN mean would impute a measurement that never happened).

Reading: box-counting compresses the high-Df end — at (Df=2.5, N=4096) two independent seeds (3502/3509) yield `bc3d_df` agreeing to 5e-15 on *different* agglomerates, which is the pre-existing high-Df clamp of the box-counting estimator, not a seed collision; PH₀ and Ahlfors carry a positive bias (~+0.1–0.35) but stay much closer to the target, and PH₀ ↔ Ahlfors agree with each other — the Ahlfors `regularity_ratio` (C/c ≈ 2.8–3.0, stable) is the number that decides whether to trust a given PH₀ estimate. The PH₀ mean at Df=2.5 is a survivor mean (21/30 runs): 9 runs refused with `fewer than 4 distinct m values` (tunable_cc at N=4096 collapses to ~110–200 distinct primaries — the `n_placed` column of `validation.csv` records it), and survivors-only averaging is itself a caution the honest-negatives table above spells out.

## In the application (#486)

The simulation page carries a **PH₀ and Ahlfors estimators** panel beside the 3D
box-counting analysis. It computes on request —
`POST /api/v1/projects/{project_pk}/simulations/{pk}/fractal-estimators/` — and
answers synchronously: both estimators were measured at ≤0.01 s on this
repository's sizes, so there is no job to poll. Nothing is persisted; the
numbers are a measurement taken when asked for.

What the panel shows, and why it is shaped this way:

- The Ahlfors `regularity_ratio` leads the Ahlfors reading. It is the number
  that decides whether to trust the PH₀ estimate, so it does not hide behind
  the exponent.
- A refusal is shown as a refusal: **"No measurement"** followed by the
  engine's own sentence. Never a dash standing in for a number, never a zero.
- With the defaults above — the ones §7 was validated with — PH₀ needs
  roughly **200 primaries** and Ahlfors roughly **300**. Below that both
  refuse, which on a 100–150 particle run is the whole answer. The arithmetic
  for PH₀ is plain: the grid runs from `m_min = 30` to `max_fraction × N`, so
  under ~200 there are not four distinct sizes to regress on.
- Four parameters sit behind an advanced control — `m_min`, `max_fraction`,
  `min_count`, `r_max_factor` — so a smaller aggregate can be measured
  deliberately. The moment any of them leaves its default, the result carries
  a warning: the estimate approaches the monomer scale, which the saturation
  rule exists to avoid, and stops being comparable with the §7 table above.

## Usage

```python
import aglogen_core

r = aglogen_core.ph0_dimension(centers, seed=42)        # (N,3) float array
a = aglogen_core.ahlfors_regularity(centers, d=r["dimension"], seed=42)
```

Out of scope (#467): PH₁/PH₂ with `ripser` (optional phase 2); the conformal Ahlfors-regular dimension (theoretical object, no practical estimator); payload integration into the simulation result (the estimators are invocable analysis functions beside the existing ones).
