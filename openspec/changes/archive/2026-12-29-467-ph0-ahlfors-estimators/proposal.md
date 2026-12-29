# 467-ph0-ahlfors-estimators

## Why

Issue #467 (owner-approved; Jira AGLO-52; spec prepared by the thesis
Director): pyAgloGen3D measures fractal dimension with box-counting (2D
projections) and the Rg-law — but the Director's methodology asks for two
geometry-level estimators from the monomer centers:

- **PH₀ dimension** (Schweinhart 2019/2020; Jaquette & Schweinhart 2020):
  `E⁰_α(x) = Σ_{e ∈ EMST(x)} |e|^α ~ m^{(d−α)/d}` ⇒ `D = α/(1−b)` with `b`
  the slope of `log E` vs `log m`, over saturated subsamples `m ≪ N`.
  Under Ahlfors regularity, `D_PH0 = dim_H` — a dimension estimate with a
  theoretical guarantee the box-counting family does not have.
- **Ahlfors regularity diagnostic** (Ahlfors–David): the hypothesis the
  guarantee rests on, as numbers — per-center `N(x,r) ≈ r^Q`, local slopes,
  and the regularity constants `c`/`C` (5th/95th percentile of the
  normalized `ρ = N/r^D`). No boolean "is regular": the numbers decide
  whether to trust the PH₀ estimate.

Owner decision (2026-12-18, issue): **option A** — implement both in the
Rust engine, exposed via pyo3, with **no new mandatory dependencies**: the
EMST is computed with Prim over the complete graph O(m²) (mathematically
the EMST of the point set; identical to the Delaunay-based route without
needing triangulation crates), and the Ahlfors counts use per-center
sorted distances (no kd-tree crate).

## What Changes

- One new capability `fractal-estimators-ph0-ahlfors` (ADDED; no existing
  canonical is modified — the estimators are new additive functions):
  requirements for the PH₀ estimator (R1: the scaling law + saturation
  rule + validation errors), the Ahlfors diagnostic (R2: the counting
  scheme, global/local slopes, constants, and the no-scale-range refusal),
  the pyo3 surface (R3: both exposed as dicts, ValueError before any
  compute, seed-reproducible), and the validation evidence (R4: the §7 run
  on 150 real agglomerates, CSV + figure under docs/validation/467/).
- `aglogen_core/engine/src/fractal/{ph0.rs,ahlfors.rs}` + `mod.rs` wiring;
  bindings `ph0_dimension` / `ahlfors_regularity` in
  `aglogen_core/python/src/lib.rs`.
- No changes to the simulation result payload, backend, or frontend:
  S4 keeps the estimators as invocable analysis functions beside the
  existing ones (payload integration is out of scope for #467; the §7
  script drives them from stored geometry).
