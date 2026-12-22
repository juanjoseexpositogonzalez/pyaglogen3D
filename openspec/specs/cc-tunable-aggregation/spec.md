<!-- Last sync: 2026-05-29 from change cc-tunable-low-df-fix (R3, R4, R5, R19 MODIFIED; R22-R25 ADDED) -->

# Spec: cc-tunable-aggregation

## Purpose

Full specification for the Cluster-Cluster (CC) tunable aggregation algorithm. Covers the
COM-distance constraint equation, two-rotation particle positioning, geometric-failure retry
policy, seed-type modes, convergence tolerances, backward compatibility, and diagnostic metadata.

Context: see `../proposal.md` for scope; see `../../_explore-only/pya-10-cc-tunable-convergence.md`
for derivation and bug analysis.

This spec describes **observable behavior** — what callers see in API responses, simulation
results, and logged metadata — not internal implementation.

## Requirements

### Requirement: R1. COM-Distance Formula

The engine MUST compute the center-of-mass distance between two merging sub-clusters using:

```
d² = (n_po · rp_eff²) / (n_po1 · n_po2)
       · [ n_po·(n_po/kf)^(2/Df)
         − n_po1·(n_po1/kf)^(2/Df)
         − n_po2·(n_po2/kf)^(2/Df) ]
```

Where `n_po = n_po1 + n_po2`, `rp_eff = rp · sintering_coeff`, and `Df`, `kf` are the target
fractal parameters. The function MUST accept a `sintering_coeff: f64` parameter
(default `1.0` when the caller does not supply it). When `d² ≤ 0`, the engine MUST return
`None` and the retry policy (R3) takes over.

(Previously: formula used bare `rp` everywhere; no `sintering_coeff` parameter existed.)

#### Scenario 1.1 — Backward compat: coeff=1.0 identical to frente-10 baseline

- GIVEN `sintering_coeff = 1.0` and the same inputs used to produce a known frente-10 d value
- WHEN `calculate_com_distance` is called
- THEN the returned `d` MUST equal the frente-10 result to within 1e-10 relative tolerance
- AND `rp_eff = rp · 1.0 = rp` (mathematically identical substitution)

#### Scenario 1.2 — PC-equivalent case with sintering (n_po1 = n_po2 = 1)

- GIVEN `n_po1 = 1`, `n_po2 = 1`, `n_po = 2`, `sintering_coeff = 0.9`, valid `Df ∈ (1.0, 3.0)`, `kf > 0`
- WHEN `calculate_com_distance` is called
- THEN the returned `d` equals `rp_eff · sqrt(2·(2/kf)^(2/Df) − 2·(1/kf)^(2/Df))` where `rp_eff = rp · 0.9`
- AND `d` is strictly less than the coeff=1.0 result by factor 0.9 (effective contact reduced by 10%)

#### Scenario 1.3 — Asymmetric small-cluster merge with sintering (n_po1=2, n_po2=1)

- GIVEN `n_po1 = 2`, `n_po2 = 1`, `Df = 1.8`, `kf = 1.3`, `rp = 1.0`, `sintering_coeff = 0.9`
- WHEN `calculate_com_distance` is called
- THEN `d > 0` AND the value matches the analytic result using `rp_eff = 0.9` to within 1e-10

#### Scenario 1.4 — Extreme sintering (coeff=0.5) still produces positive d²

- GIVEN `n_po1 = n_po2 = 1`, `Df = 2.0`, `kf = 1.0`, `rp = 1.0`, `sintering_coeff = 0.5`
- WHEN `calculate_com_distance` is called
- THEN `d > 0` (formula produces finite, positive result for well-posed parameters)
- AND `d` is strictly positive and finite (not NaN, not zero)

#### Scenario 1.5 — Degenerate coeff=0.0 returns None

- GIVEN `sintering_coeff = 0.0` (fully collapsed: `rp_eff = 0`)
- WHEN `calculate_com_distance` is called
- THEN the function returns `None` (zero effective radius collapses `d²` to zero)
- AND no panic or NaN is produced

#### Scenario 1.6 — Impossible geometry still returns None

- GIVEN parameters where the formula yields `d² ≤ 0` (e.g., extremely high Df or cluster sizes incompatible with kf), regardless of sintering_coeff
- WHEN `calculate_com_distance` is called
- THEN the function returns `None`; it does NOT return a negative distance or NaN

#### Scenario 1.7 — Low-Df produces larger distance than high-Df (invariant preserved with sintering)

- GIVEN identical cluster sizes, kf, and `sintering_coeff = 0.9`, but `Df_low = 1.4` vs `Df_high = 2.2`
- WHEN `calculate_com_distance` is called for each
- THEN `d(Df_low) > d(Df_high)` (lower Df = more open aggregate = larger COM separation; sintering scales both uniformly)

---

### Requirement: R2. Two-Rotation Particle Positioning

When placing a merged cluster, the orientation of the impactor MUST be sampled using TWO
independent rotational degrees of freedom: azimuth `φ ∈ [0, 2π)` and elevation `θ ∈ [-π/2, π/2]`,
drawn with uniform spherical distribution. Single-axis rotation (old behavior) is replaced.

#### Scenario 2.1 — Azimuth and elevation are both sampled

- GIVEN a positioning call for any cluster pair
- WHEN the impactor CoM is placed on the sphere of radius `d`
- THEN the direction vector uses both azimuth and elevation components: `(cos θ·cos φ, cos θ·sin φ, sin θ)`
- AND neither axis is fixed or zero by default

#### Scenario 2.2 — Distribution is isotropic over many samples

- GIVEN 1000 independent positioning calls with the same cluster sizes and parameters but different random seeds
- WHEN the impactor CoM directions are collected
- THEN the empirical distribution of `(x, y, z)` components satisfies isotropy: each component's mean ∈ (−0.05, 0.05) and variance ∈ (0.28, 0.39) (i.e., consistent with uniform sphere sampling)

#### Scenario 2.3 — Positioning regression: fixed-seed snapshots are invalidated

- GIVEN any existing snapshot test that captures a specific aggregate geometry for a fixed seed
- WHEN the engine is updated with two-rotation positioning
- THEN those snapshots MUST be regenerated; the old positions are expected to differ
- AND this is documented as a known breaking change to seed-based regression artifacts

---

### Requirement: R3. Retry Policy on Geometric Merge Failure

When selecting a candidate pair (i, j) for a merge step, the engine MUST pre-screen pairs for
geometric feasibility before the retry loop. A pair is **feasible** when `required_distance >=
2 * max(rp_i, rp_j)` (the CC formula distance is large enough that the bounding spheres can
physically reach each other without overlap). The engine MUST pick uniformly at random from the
feasible subset when one exists; only when zero feasible pairs exist does the adaptive fallback
(R5 modified) engage.

(Previously: pair was selected uniformly at random from the full pool before checking feasibility;
retry loop exhausted 100 attempts on geometrically impossible pairs.)

Each retry independently samples fresh azimuth and elevation for the selected feasible pair.
Only after all retries on feasible pairs are exhausted does the adaptive fallback engage.

When the Phase 3 algorithm flag (R20) is `false`, behavior reverts to the current random
selection + undershoot ballistic policy.

#### Scenario 3.1 — First-attempt success

- GIVEN a merge where the first pair placement succeeds (no overlap, `d > 0`)
- WHEN the engine processes that step
- THEN exactly one attempt is made; retry counter is 0; adaptive fallback is NOT engaged

#### Scenario 3.2 — Success on retry attempt N (N > 1)

- GIVEN a merge where attempts 1 through N-1 fail and attempt N succeeds (all on the feasible set)
- WHEN the engine processes that step
- THEN the retry counter reaches N-1; the merge uses tunable geometry from attempt N; adaptive fallback is NOT engaged

#### Scenario 3.3 — All retries exhausted on feasible pairs → adaptive fallback

- GIVEN a merge where feasible pairs exist but all `max_merge_retries` placement attempts fail
- WHEN the engine processes that step
- THEN the adaptive fallback (R5) is used for that merge step
- AND the retry-exhaustion event is counted in simulation metadata (R7)

#### Scenario 3.4 — max_merge_retries is configurable

- GIVEN a caller that passes `max_merge_retries = 50`
- WHEN the engine is initialized with this parameter
- THEN the retry limit for every merge step in that simulation is 50, not the default 100
- AND the parameter is accepted without error for any positive integer value

#### Scenario 3.5 — No feasible pairs: skip retry loop, emit trace event, engage adaptive fallback

- GIVEN a merge step at late stage (N > 100) where ALL candidate pairs have `required_distance < 2 * max(rp_i, rp_j)`
- WHEN the engine evaluates the candidate pool
- THEN a `"no_feasible_pair"` event is emitted in `merge_trace` (separate non-merge entry with `step` and `pool_size` fields)
- AND the retry loop is skipped entirely (zero placement attempts)
- AND the adaptive fallback (R5) immediately engages

#### Scenario 3.6 — Feasible pre-screen backward compat for Df ≥ 2

- GIVEN `target_df >= 2.0` with a typical cluster pool (N = 350, dimers seed)
- WHEN the feasibility pre-screen runs across 5 seeds
- THEN ≥ 95% of merge steps find at least one feasible pair
- AND mean Df outcome is within ±5% of target (R21 non-regression)

#### Scenario 3.7 — formula returns None for candidate pair

- GIVEN a candidate pair where `calculate_com_distance` returns `None` (degenerate geometry)
- WHEN the feasibility pre-screen evaluates that pair
- THEN the pair is excluded from the feasible set (treated as infeasible)
- AND no panic or NaN is produced; the engine continues evaluating remaining candidates

---

### Requirement: R4. Seed Type Modes

The engine MUST accept a `seed_type` parameter with three modes controlling the initial
particle pool:

| `seed_type`   | Initial pool |
|---------------|-------------|
| `"monomers"`  | N independent monomers (default) |
| `"dimers"`    | ⌊N/2⌋ touching pairs (contact at `2·rp`); leftover 1 monomer when N is odd |
| `"trimers"`   | ⌊N/3⌋ linear trimers (3 monomers collinear at `2·rp` spacing); leftovers: `N mod 3` additional monomers |

#### Scenario 4.1 — Monomers: initial pool has N clusters of size 1

- GIVEN `seed_type = "monomers"` and `N = 10`
- WHEN the simulation initializes
- THEN the pool contains exactly 10 clusters each with 1 particle

#### Scenario 4.2 — Dimers: initial pool has ⌊N/2⌋ size-2 clusters

- GIVEN `seed_type = "dimers"` and `N = 10`
- WHEN the simulation initializes
- THEN the pool contains exactly 5 clusters each with 2 particles
- AND each dimer's inter-particle distance is `2·rp` (touching spheres)

#### Scenario 4.3 — Dimers: odd N has one leftover monomer

- GIVEN `seed_type = "dimers"` and `N = 9`
- WHEN the simulation initializes
- THEN the pool contains 4 dimers and 1 monomer (total 9 particles)

#### Scenario 4.4 — Trimers: initial pool has ⌊N/3⌋ size-3 clusters

- GIVEN `seed_type = "trimers"` and `N = 12`
- WHEN the simulation initializes
- THEN the pool contains exactly 4 clusters each with 3 particles
- AND particles within each trimer are collinear with spacing `2·rp`

#### Scenario 4.5 — Trimers: leftover handling for non-divisible N

- GIVEN `seed_type = "trimers"` and `N = 11`
- WHEN the simulation initializes
- THEN the pool contains 3 trimers and 2 additional monomers (total 11 particles)
- AND no error or warning is raised

#### Scenario 4.6 — Default seed_type when param omitted

- GIVEN a caller that does not supply `seed_type`
- WHEN the simulation runs
- THEN behavior is identical to `seed_type = "monomers"`

---

### Requirement: R5. Convergence to Target

For target parameters `(Df_target, kf_target)` and `N ≥ 100`, the engine MUST produce
aggregates whose mean Df and kf over ≥ 5 independent runs (different seeds) satisfy:

- `|mean(Df) − Df_target| / Df_target < 0.05`  (±5% relative) for `Df_target >= 2.0`
- `|mean(Df) − Df_target| / Df_target < 0.10`  (±10% relative) for `Df_target ∈ [1.4, 2.0)`
- `|mean(kf) − kf_target| / kf_target < 0.10`  (±10% relative)

**When `read_low_df_fix_flag()` is `true`** and `Df_target ∈ [1.5, 1.7]` with `N ≥ 2000` and seeds `≥ 3`, the engine MUST satisfy `mean(Df) / Df_target ∈ [0.90, 1.10]`, `result.prefactor >= 1.0` per run, and R25 BC sanity. **Df_target = 1.4** uses the weaker best-effort contract: mean Df < 1.8 with `prefactor >= 1.0`.

**When `read_high_df_fix_flag()` is `true`** and `Df_target ∈ [2.5, 2.9]` with `N ≥ 100` and seeds `≥ 3`, the engine MUST satisfy:

- `|mean(result.fractal_dimension) − Df_target| ≤ 0.15` (absolute tolerance — wider than ±5% because the band sits at the edge of geometric feasibility)
- `result.prefactor >= 1.0` for every individual run
- R27.5 BC sanity (`|BC_Df − result.fractal_dimension| ≤ 0.90` at N ≥ 500; long-term target ±0.20 per Cycle 3) holds for every run

When the adaptive fallback (Path B) engages, it MUST overshoot the required distance (never undershoot). When Path B triggers, the engine MUST:
1. Compute `max_achievable_distance` — the largest COM distance satisfying all geometric constraints (no overlap, bounding sphere preserved, sintering contact).
2. Emit the merge with `actual_distance = max_achievable_distance`.
3. Tag the merge with `merge_type ∈ {"adaptive", "adaptive_high_df_floor"}` — distinct from `"tunable"` and `"ballistic"`. The `"adaptive_high_df_floor"` tag is emitted exclusively when R27's physical-contact guard rejects every candidate pair; otherwise the existing `"adaptive"` tag applies. The two tags MUST NOT be aliased.
4. Ensure `actual_distance >= required_distance` (overshoot contract, never undershoot).

These bounds are verified by the integration test suite using `cargo test`.

(Previously: low-Df band [1.5, 1.7] enforced via R22 fix; high-Df band [2.5, 2.9] was not covered — measured Df silently capped at ~2.4 due to unscreened geometric impossibility per explore.md §4.B H_B2. The new R26-gated extension adds a ±0.15 absolute tolerance for `Df_target ∈ [2.5, 2.9]` and adds the `"adaptive_high_df_floor"` merge type alongside the existing `"adaptive"` tag.)

#### Scenario 5.1 — Primary convergence target (Df=1.6, kf=1.7, N=350)

- GIVEN 5 runs with seeds 1–5 and target `Df=1.6, kf=1.7, N=350, seed_type="dimers"`
- WHEN each run completes and Df/kf are measured from the output aggregate
- THEN `mean(Df) ∈ [1.44, 1.76]` (±10%) and `mean(kf) ∈ [1.53, 1.87]`

#### Scenario 5.2 — Medium Df target (Df=1.8, kf=1.4, N=350)

- GIVEN 5 runs with seeds 1–5 and target `Df=1.8, kf=1.4, N=350`
- WHEN runs complete
- THEN `mean(Df) ∈ [1.71, 1.89]` and `mean(kf) ∈ [1.26, 1.54]`

#### Scenario 5.3 — High Df target (Df=2.0, kf=1.0, N=100)

- GIVEN 5 runs with seeds 1–5 and target `Df=2.0, kf=1.0, N=100`
- WHEN runs complete
- THEN `mean(Df) ∈ [1.90, 2.10]` and `mean(kf) ∈ [0.90, 1.10]`

#### Scenario 5.4 — Out-of-tolerance triggers CI failure

- GIVEN a formula regression where `calculate_com_distance` reverts to the buggy form
- WHEN the Scenario 5.1 integration test runs
- THEN the assertion fails because `mean(Df) > 1.76`
- AND CI is red — this is the guard against regression

#### Scenario 5.5 — Adaptive fallback overshoot contract

- GIVEN a merge step where adaptive fallback triggers (no feasible pair OR retries exhausted)
- WHEN `max_achievable_distance` is computed and the merge executes
- THEN `actual_distance >= required_distance` (overshoot, never undershoot)
- AND `merge_type ∈ {"adaptive", "adaptive_high_df_floor"}` in the trace entry

#### Scenario 5.6 — Undershoot rate drops below 5%

- GIVEN 5 runs with seeds 1–5 and target `Df=1.7, kf=1.3, N=350, seed_type="dimers"`
- WHEN adaptive merges (both tags) are collected from `merge_trace`
- THEN `count(actual_distance < required_distance) / count(adaptive_merges) < 0.05`
- AND baseline was 89.9% undershoot (from explore #569); Phase 3 + Cycle 1 + Cycle 2 MUST keep this reduced

#### Scenario 5.7 — Empty cluster pool error

- GIVEN a state where the cluster pool has zero candidates (degenerate simulation state)
- WHEN the engine attempts to select a merge pair
- THEN an explicit error is returned (not a panic); simulation terminates gracefully
- AND the error is observable from the Python binding as an exception with a descriptive message

#### Scenario 5.8 — Low-Df band convergence with low-Df fix ON

- GIVEN low-Df flag ON, `Df_target ∈ {1.5, 1.6, 1.7}`, `target_kf=1.3`, `N=2000`, seeds `{1, 2, 3}`, `seed_type="monomers"`
- WHEN each (Df_target, seed) combination completes
- THEN `mean(result.fractal_dimension) / Df_target ∈ [0.90, 1.10]` for each Df_target
- AND `result.prefactor >= 1.0` for every individual run (no `kf < 1.0` reports)
- AND R25 BC sanity (`|BC_Df − fractal_dimension| ≤ 0.20`) holds for every run

#### Scenario 5.9 — Df=1.4 best-effort guarantee with low-Df fix ON

- GIVEN low-Df flag ON, `Df_target=1.4`, `target_kf=1.3`, `N=2000`, seeds `{1, 2, 3}`, `seed_type="monomers"`
- WHEN runs complete
- THEN `mean(result.fractal_dimension) < 1.8` (proves the fix recovers from the pre-fix ~2.7 failure mode)
- AND `result.prefactor >= 1.0` for every individual run
- AND the strict ±10% bound does NOT apply (Df=1.4 sits at the floor)

#### Scenario 5.10 — High-Df band convergence with high-Df fix ON

- GIVEN high-Df flag ON, `Df_target ∈ {2.5, 2.7, 2.9}`, `target_kf=1.3`, `N=100`, seeds `{1, 2, 3}`, `seed_type="dimers"`
- WHEN each (Df_target, seed) combination completes
- THEN `|mean(result.fractal_dimension) − Df_target| ≤ 0.15` for each `Df_target` (absolute tolerance, per R27.4)
- AND `result.prefactor >= 1.0` for every individual run
- AND R27.5 BC sanity holds for every run

#### Scenario 5.11 — Mid-band non-regression with high-Df fix ON (unconditional guard)

- GIVEN high-Df flag ON AND low-Df flag ON, `Df_target ∈ {1.8, 2.0, 2.2, 2.4}`, `target_kf=1.3`, `N=350`, seeds `{1, 2, 3}`, `seed_type="dimers"`
- WHEN each (Df_target, seed) combination completes
- THEN each Df_target meets its existing tolerance tier (R5 first bullet for `>= 2.0`; second bullet for `< 2.0`)
- AND `adaptive_high_df_floor` merge ratio MUST NOT exceed 10% in any individual run (mid-band protection per locked decision #1)

#### Scenario 5.12 — `adaptive_high_df_floor` lands at physical floor

- GIVEN high-Df flag ON, a merge step where R27 rejects every candidate
- WHEN the fallback engages
- THEN `merge_type == "adaptive_high_df_floor"`
- AND `actual_distance == 2 * max(rp_i, rp_j)` for the chosen pair (no off-by-epsilon undershoot)

---

### Requirement: R6. Backward Compatibility

The `seed_type` parameter MUST be optional in all call sites (engine, API, frontend).
Existing callers that omit it continue to work without modification or error.

#### Scenario 6.1 — Legacy API call without seed_type

- GIVEN a POST to the CC-tunable simulation endpoint with no `seed_type` field in the body
- WHEN the backend deserializes the request
- THEN the field defaults to `"monomers"` and the simulation runs normally; no 400 or 422 error

#### Scenario 6.2 — Legacy frontend form submission

- GIVEN a frontend that does not include the seed-type dropdown (e.g., older deployed version or direct API call)
- WHEN it submits a CC-tunable simulation form without `seed_type`
- THEN the API accepts the request; no client-visible error

#### Scenario 6.3 — Existing simulations retain monomers behavior

- GIVEN historical simulation records stored in the DB where `parameters.seed_type` is absent
- WHEN those records are read or re-displayed
- THEN the system treats them as `seed_type = "monomers"` without migration or error

---

### Requirement: R7. Diagnostic Metadata

The engine MUST include retry and fallback counters in the simulation result metadata, extended
with Phase 3 adaptive merge tracking. These values appear in the result payload returned to the
backend.

(Previously: only `tunable_merges`, `ballistic_merges`, `max_retries_per_merge` were tracked;
no adaptive merge type existed.)

| Field | Description |
|-------|-------------|
| `tunable_merges` | Count of merge steps completed via tunable geometry |
| `ballistic_merges` | Count of legacy ballistic merges (Phase 2 flag off OR explicit ballistic path) |
| `adaptive_merges` | Count of merge steps completed via adaptive fallback (Phase 3) |
| `no_feasible_pair_events` | Count of steps where zero feasible pairs existed |
| `max_retries_per_merge` | Highest retry count observed across all merge steps |

#### Scenario 7.1 — Low retry rate (algorithm working well)

- GIVEN a well-posed target (e.g., Df=1.8, kf=1.3, N=100)
- WHEN the simulation completes
- THEN `tunable_merges / (tunable_merges + adaptive_merges + ballistic_merges) > 0.80`
- AND `max_retries_per_merge` is present in the metadata

#### Scenario 7.2 — High retry rate (geometry constrained)

- GIVEN a target near the feasibility limit (e.g., Df=1.7, kf=1.3, N=350, dimers)
- WHEN the simulation completes
- THEN `adaptive_merges > 0` AND present in metadata
- AND the result is still returned (no crash)

#### Scenario 7.3 — Metadata always present regardless of outcome

- GIVEN any completed CC-tunable simulation (successful or with fallback merges)
- WHEN the result is returned
- THEN all five metadata fields are present and non-null

#### Scenario 7.4 — Phase 2 flag off: no adaptive_merges

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM = false`
- WHEN the simulation completes
- THEN `adaptive_merges == 0` and `ballistic_merges` reflects the full fallback count

---

### Requirement: R8. Sintering Contact Consistency

Both the tunable merge path AND the ballistic fallback MUST use `rp · sintering_coeff` as the
effective contact distance when placing merged clusters and checking inter-particle contact.
This ensures all primaries in the aggregate have consistent sintered gaps; a batch where some
merges use tunable geometry and others use ballistic fallback MUST NOT produce an aggregate with
mixed contact distances (some at `rp`, others at `rp · sintering_coeff`).

This requirement is a no-op when `sintering_coeff = 1.0`.

#### Scenario 8.1 — All-tunable batch: all contacts at sintered distance

- GIVEN a simulation where all merge steps succeed via tunable geometry (no ballistic fallback), `sintering_coeff = 0.9`
- WHEN the simulation completes
- THEN every inter-particle contact distance in the aggregate is `≤ 2 · rp · sintering_coeff + ε` (where ε accounts for floating-point tolerance)
- AND no particle pair has a contact gap exceeding `2 · rp` (bare, unsintered contact)

#### Scenario 8.2 — Mixed batch (some ballistic fallback): ballistic also respects sintering

- GIVEN a simulation where some merge steps fall back to ballistic, `sintering_coeff = 0.9`
- WHEN the simulation completes
- THEN ALL inter-particle contact distances in the aggregate satisfy `≤ 2 · rp · sintering_coeff + ε`
- AND the ballistic fallback path uses `rp · sintering_coeff` as effective radius, not bare `rp`

#### Scenario 8.3 — Pure ballistic (impossible tunable target): aggregate uses sintered contact

- GIVEN a target where all merge steps fall back to ballistic (e.g., Df=3.0), `sintering_coeff = 0.8`
- WHEN the simulation completes
- THEN all contacts in the resulting aggregate use `rp_eff = rp · sintering_coeff`
- AND the aggregate is not a single monomer (N particles present)

---

### Requirement: R9. Convergence with Sintering

For target parameters `(Df_target, kf_target)`, `N ≥ 100`, and `sintering_coeff < 1.0`, the engine
MUST produce aggregates whose mean Df and kf over ≥ 5 independent seeded runs satisfy:

- `|mean(Df) − Df_target| / Df_target < 0.05`  (±5% relative)
- `|mean(kf) − kf_target| / kf_target < 0.10`  (±10% relative)

The aggregate MUST contain N ≈ N_requested particles (i.e., the algorithm MUST NOT collapse to a
single monomer or a handful of clusters). The known Df < 1.8 limitation from R5 applies here too:
convergence is only guaranteed for `Df_target ≥ 1.8` (see PYA-14 for lower Df).

#### Scenario 9.1 — Primary sintered target (Df=2.0, kf=1.0, N=350, coeff=0.9)

- GIVEN 5 runs with seeds 1–5 and target `Df=2.0, kf=1.0, N=350, sintering_coeff=0.9`
- WHEN each run completes
- THEN each aggregate has exactly 350 particles (not 1, not collapsed)
- AND `mean(Df) ∈ [1.90, 2.10]` and `mean(kf) ∈ [0.90, 1.10]`

#### Scenario 9.2 — Medium Df sintered target (Df=1.8, kf=1.4, N=350, coeff=0.9)

- GIVEN 5 runs with seeds 1–5 and target `Df=1.8, kf=1.4, N=350, sintering_coeff=0.9`
- WHEN runs complete
- THEN each aggregate has exactly 350 particles
- AND `mean(Df) ∈ [1.71, 1.89]` and `mean(kf) ∈ [1.26, 1.54]`

#### Scenario 9.3 — Low Df (Df=1.6) not enforced for sintering (known limitation)

- GIVEN `Df_target = 1.6` and `sintering_coeff = 0.9`
- WHEN runs complete
- THEN the aggregate has N particles (not collapsed) — collapse prevention is required
- BUT convergence within ±5% Df is NOT required for `Df_target < 1.8` (deferred to PYA-14)

---

### Requirement: R10. Backward Compatibility for Pre-Sintering Callers

The `sintering_coeff` parameter MUST be optional in all call sites (engine, Python bindings,
backend API). Callers that do not supply it receive `sintering_coeff = 1.0` implicitly. Existing
simulation results from before this cycle MUST remain valid and reproducible without
modification.

#### Scenario 10.1 — Python call without sintering_coeff defaults to 1.0

- GIVEN a Python caller that invokes the CC-tunable binding without supplying `sintering_coeff`
- WHEN the simulation runs
- THEN behavior is identical to `sintering_coeff = 1.0` (bare rp contact distance)
- AND no error, deprecation warning, or changed output occurs

#### Scenario 10.2 — Backend API request without sintering_coeff field

- GIVEN a POST to the CC-tunable simulation endpoint with no `sintering_coeff` field in the body
- WHEN the backend deserializes the request
- THEN `sintering_coeff` defaults to `1.0`; the simulation runs normally; no 400 or 422 error

#### Scenario 10.3 — Existing DB records without sintering_coeff remain valid

- GIVEN historical simulation records where `parameters.sintering_coeff` is absent (pre-PYA-11)
- WHEN those records are read or re-run
- THEN the system treats them as `sintering_coeff = 1.0`; results are unchanged from frente-10 output

---

### Requirement: R11. `target_kf` Parametric Input

Modifies **the implicit `target_kf` scalar contract assumed by R1, R5, R6, and R10** of this spec.

The algorithm MUST accept `target_kf` as either:

| Mode | Type | Meaning |
|------|------|---------|
| `Fixed(v)` | scalar `f64` | Deterministic — identical to current behaviour |
| `Normal { mean, std }` | two `f64` | Gaussian sample truncated to [μ − 3σ, μ + 3σ] (see R13) |
| `Uniform { min, max }` | two `f64` | Uniform sample over `[min, max]` |

Default: `Fixed` wrapping the existing scalar value. The sampled value MUST be drawn **once at
run start** using the simulation's seeded RNG. It is stored as `target_kf_used: Option<f64>` in
the result (Some for CC-tunable; None for algorithms that don't use `kf`).

Validation MUST reject: `std ≤ 0` for Normal; `max ≤ min` for Uniform; any non-positive value.

(Previously: `target_kf` was a bare `f64` scalar read once at line 869 of `tunable_cc.rs`;
no distribution config or sampling existed.)

#### Scenario 11.1 — Fixed mode: identical to current behaviour (regression)

- GIVEN `target_kf = Fixed(1.3)`, seed `42`, `N=100`, `Df=1.8`
- WHEN the simulation runs
- THEN `result.target_kf_used = Some(1.3)` and aggregate Df/kf match the pre-cycle baseline for seed 42
- AND no statistical variance is introduced

#### Scenario 11.2 — Normal mode: sampled value within ±3σ

- GIVEN `target_kf = Normal { mean: 1.3, std: 0.1 }`, seed `42`
- WHEN the simulation runs
- THEN `result.target_kf_used = Some(v)` where `v ∈ [1.0, 1.6]` (μ ± 3σ)
- AND the physics uses `v` as the effective `kf` for all merge steps

#### Scenario 11.3 — Uniform mode: sampled value within bounds

- GIVEN `target_kf = Uniform { min: 1.1, max: 1.5 }`, seed `7`
- WHEN the simulation runs
- THEN `result.target_kf_used = Some(v)` where `v ∈ [1.1, 1.5]`

#### Scenario 11.4 — Fixed seed → reproducible sample

- GIVEN `target_kf = Normal { mean: 1.3, std: 0.1 }`, same seed used twice
- WHEN both simulations run independently
- THEN both `result.target_kf_used` are equal (deterministic sampling from seeded RNG)

#### Scenario 11.5 — Validation: non-positive std rejected

- GIVEN `target_kf = Normal { mean: 1.3, std: -0.1 }` or `std: 0.0`
- WHEN the simulation is submitted (backend serializer or engine param validation)
- THEN an error is returned describing the invalid parameter; no simulation is started

#### Scenario 11.6 — Validation: Uniform with max ≤ min rejected

- GIVEN `target_kf = Uniform { min: 1.5, max: 1.1 }` or `min == max`
- WHEN submitted
- THEN validation rejects with a descriptive error; no simulation is started

---

### Requirement: R12. `dpo` Parametric Input (CC-Tunable Only)

The CC-tunable algorithm MUST accept a `dpo_distribution` parameter governing how engine-level
`radius_min`/`radius_max` are sampled:

| Mode | Type | Meaning |
|------|------|---------|
| `Fixed(v)` | scalar `f64` | Deterministic — applies `radius_min = v`, `radius_max = v` (monodisperse) |
| `Normal { mean, std }` | two `f64` | Gaussian sample truncated to [μ − 3σ, μ + 3σ]; same value for min and max |
| `Uniform { min, max }` | two `f64` | Uniform sample; result used as both `radius_min` and `radius_max` |

Default: `Fixed` wrapping the existing scalar `radius_min` value. The sampled value MUST be
drawn **once at run start** using the seeded RNG. It is stored as `dpo_used: f64` in the result.

Validation MUST reject: `mean ≤ 0`, `std ≤ 0` for Normal; `min ≤ 0`, `max ≤ min` for Uniform.
The constraint `dpo > 0` MUST be enforced for all modes since `radius_min` must be positive.

Scope: this distribution applies **exclusively** to `TunableCcParams`. Other algorithm structs
(`DlaParams`, `BallisticParams`, etc.) are unchanged in this cycle.

**#460 amendment (per-primary primary size).** When a `primary_size` per-primary distribution is given (see added requirement `R-PRIMARY-SIZE`), the per-run `dpo_distribution` sampling of this requirement is SKIPPED: the primary radii come from the per-primary distribution, and `dpo_used` is reported as the distribution's center. `dpo_distribution` remains accepted as the batch-study surface for the parity contract; `target_kf_distribution` keeps its per-run semantics (R11) because kf is a model parameter, one per run by nature.

#### Scenario 12.1 — Fixed mode: identical to current behaviour (regression)

- GIVEN `dpo_distribution = Fixed(1.0)`, seed `42`, `N=100`
- WHEN the simulation runs
- THEN `result.dpo_used = 1.0` and the aggregate matches the pre-cycle baseline for seed 42

#### Scenario 12.2 — Normal mode: sampled dpo within ±3σ

- GIVEN `dpo_distribution = Normal { mean: 1.0, std: 0.05 }`, seed `42`
- WHEN the simulation runs
- THEN `result.dpo_used ∈ [0.85, 1.15]` (μ ± 3σ)
- AND the physics uses this sampled value as the effective `radius_min/max`

#### Scenario 12.3 — Uniform mode: sampled value within [min, max]

- GIVEN `dpo_distribution = Uniform { min: 0.8, max: 1.2 }`, seed `7`
- WHEN the simulation runs
- THEN `result.dpo_used ∈ [0.8, 1.2]`

#### Scenario 12.4 — Validation: non-positive mean or std rejected

- GIVEN `dpo_distribution = Normal { mean: -1.0, std: 0.1 }` or `mean: 0.0`
- WHEN submitted
- THEN validation rejects with a descriptive error

#### Scenario 12.5 — Validation: non-positive Uniform bounds rejected

- GIVEN `dpo_distribution = Uniform { min: -0.5, max: 0.5 }` or `min: 0.0, max: 1.0` where min ≤ 0
- WHEN submitted
- THEN validation rejects; no simulation is started

### Requirement: R13. Truncated Normal Sampling

When `Normal { mean: μ, std: σ }` is specified for any parametric input, the system MUST
sample from a **truncated Normal** distribution bounded to `[μ − 3σ, μ + 3σ]`:

1. Draw a candidate from `Normal(μ, σ)` using the seeded RNG.
2. If the candidate falls outside `[μ − 3σ, μ + 3σ]`, reject it and re-draw.
3. Repeat up to **10 re-draw attempts** total.
4. If all 10 attempts fall outside the bounds, return **μ** (the mean) as the final value.

The RNG state advances for each drawn candidate (rejected or accepted), ensuring reproducibility.

#### Scenario 13.1 — Sample within bounds on first draw

- GIVEN `Normal { mean: 1.3, std: 0.1 }`, seed that produces a within-bounds first draw
- WHEN sampling is performed
- THEN the returned value `v ∈ [1.0, 1.6]` with no re-draws

#### Scenario 13.2 — No sample escapes the ±3σ bound across many draws

- GIVEN `Normal { mean: 1.3, std: 0.1 }` and 1000 independent seeds
- WHEN each seed samples once
- THEN all 1000 sampled values are in `[1.0, 1.6]`
- AND no value equals exactly 1.3 from a guaranteed fallback (statistically implausible)

#### Scenario 13.3 — Fallback to mean after 10 failed attempts

- GIVEN a degenerate case where the first 10 draws all fall outside ±3σ (can be forced in unit tests)
- WHEN sampling is performed
- THEN the returned value is exactly μ
- AND no panic or error is raised

#### Scenario 13.4 — Reproducibility: same seed → same sample

- GIVEN `Normal { mean: 1.3, std: 0.1 }` and seed `42` used twice, independently
- WHEN sampling is performed in each run
- THEN both runs return the same value

---

### Requirement: R14. Result Fields `dpo_used` and `target_kf_used`

The `SimulationResult` returned by the CC-tunable algorithm MUST include:

| Field | Type | Populated |
|-------|------|-----------|
| `dpo_used` | `f64` | Always; equals the sampled or fixed dpo value used in that run |
| `target_kf_used` | `Option<f64>` | `Some(v)` for CC-tunable; `None` for algorithms without kf |

Both fields MUST be serialized in the API response payload and included in CSV exports.

**#460 amendment (input vs generated).** `SimulationResult` MUST additionally report, for every sampled parameter, the distribution it was GIVEN as input — `primary_size_input`, `dpo_input` and `target_kf_input` (`Option<InputDistributionSpec>`: `Fixed | Normal | Uniform | Lognormal`, engine units) — surfaced to Python as `distribution_inputs()`; `None` means the run used the legacy path. The realized values stay as listed above (`dpo_used`, `target_kf_used`, and the per-primary `radii`). The backend re-scales the realized radii to nm and writes `metrics["distribution_audit"]` (see `R-PRIMARY-SIZE`).

#### Scenario 14.1 — Fixed mode: `dpo_used` equals the configured value

- GIVEN `dpo_distribution = Fixed(1.0)` and any seed
- WHEN the simulation completes
- THEN `result.dpo_used == 1.0` exactly

#### Scenario 14.2 — Normal mode: `dpo_used` equals the actual sampled value

- GIVEN `dpo_distribution = Normal { mean: 1.0, std: 0.05 }`, seed `42`
- WHEN the simulation completes
- THEN `result.dpo_used` equals the value drawn from the distribution (not the mean)
- AND `result.dpo_used ∈ [0.85, 1.15]`

#### Scenario 14.3 — `target_kf_used` is None for non-kf algorithms

- GIVEN any algorithm that is NOT CC-tunable (e.g., DLA, Ballistic)
- WHEN the simulation completes
- THEN `result.target_kf_used == None`
- AND the API response serializes this field as `null`

#### Scenario 14.4 — Both fields present in API response and CSV

- GIVEN a completed CC-tunable simulation
- WHEN the API result is fetched OR CSV is exported
- THEN `dpo_used` and `target_kf_used` appear in the payload/row
- AND neither field is absent or null (for CC-tunable runs, `target_kf_used` is non-null)

### Requirement: R15. Python Binding Backward Compatibility

The `run_tunable_cc` Python binding MUST accept 10 new optional keyword arguments for
distribution configuration (5 per parameter):

| Param | Args |
|-------|------|
| `dpo` | `dpo_mode: str`, `dpo_value: f64`, `dpo_mean: f64`, `dpo_std: f64`, `dpo_min: f64`, `dpo_max: f64` |
| `kf` | `kf_mode: str`, `kf_value: f64`, `kf_mean: f64`, `kf_std: f64`, `kf_min: f64`, `kf_max: f64` |

When any of these kwargs are absent, the binding MUST fall back to the existing scalar
`radius_min` / `target_kf` positional arguments (Fixed mode). Existing callers are unaffected.

Valid `mode` strings: `"fixed"` (default), `"normal"`, `"uniform"`.

**#460 amendment (`primary_size` kwarg).** The 7 algorithm bindings that sample primary radii (`run_dla`, `run_cca`, `run_ballistic`, `run_ballistic_cc`, `run_tunable`, `run_tunable_cc`, `run_gcca`) MUST additionally accept an optional `primary_size: dict | None` keyword argument (`{mode: "fixed", value}` | `{mode: "normal", mean, std}` | `{mode: "uniform", min, max}`, engine units). `None` (default) keeps the legacy path bit-for-bit. Invalid shapes/modes raise `ValueError` before any simulation logic runs.

#### Scenario 15.1 — Legacy caller: no new kwargs → Fixed fallback works

- GIVEN a Python call to `run_tunable_cc(radius_min=1.0, target_kf=1.3, ...)`  without any `dpo_*` or `kf_*` kwargs
- WHEN the call executes
- THEN `result.dpo_used == 1.0` and `result.target_kf_used == Some(1.3)`
- AND behavior is bit-for-bit identical to the pre-cycle version for the same seed

#### Scenario 15.2 — New kwargs: Normal mode via Python

- GIVEN `run_tunable_cc(..., dpo_mode="normal", dpo_mean=1.0, dpo_std=0.05, kf_mode="fixed", kf_value=1.3)`
- WHEN the call executes
- THEN `result.dpo_used ∈ [0.85, 1.15]` and `result.target_kf_used == Some(1.3)`

#### Scenario 15.3 — Invalid mode string rejected

- GIVEN `dpo_mode="gaussian"` (not a valid mode string)
- WHEN the call executes
- THEN a `ValueError` or equivalent is raised before any simulation logic runs

#### Scenario 15.4 — Uniform mode via Python

- GIVEN `run_tunable_cc(..., kf_mode="uniform", kf_min=1.1, kf_max=1.5)`
- WHEN the call executes
- THEN `result.target_kf_used = Some(v)` where `v ∈ [1.1, 1.5]`

### Requirement: R16 (MODIFIED — Cycle 14 / PYA-14 Phase 1+2) — Per-step merge diagnostic trace

The CC tunable algorithm (`run_tunable_cc_internal`) MUST emit a
`merge_trace` field on `SimulationResult`. The trace is a list of
`MergeTraceEntry` records, one per successful merge step (tunable OR
ballistic fallback). Non-CC algorithms emit an empty list.

#### `MergeTraceEntry` structure

| Field | Type | Description |
| --- | --- | --- |
| `step` | usize | 0-indexed merge counter (0 = first merge, N-2 = last). |
| `n1` | usize | Particle count of the impacted sub-cluster at merge time. |
| `n2` | usize | Particle count of the impactor sub-cluster at merge time. |
| `required_distance` | f64 | COM-COM distance computed by `calculate_com_distance` for the candidate fragment pair using the canonical CC formula. MUST be populated for BOTH tunable and ballistic entries; MUST NOT be hardcoded to `0.0`. |
| `actual_distance` | f64 | Measured COM-COM distance after positioning + contact resolution. |
| `rg_after` | f64 | Measured radius of gyration of the merged cluster. |
| `rg_target` | f64 | Target Rg for the merged cluster: `rp · ((n1 + n2) / kf)^(1/Df)`. |
| `merge_type` | string | `"tunable"` if `calculate_com_distance` produced a valid d AND `can_clusters_connect` passed; `"ballistic"` if the algorithm fell back to `merge_ballistic`. |
| `retries` | usize | Number of placement attempts (rotations / pair re-picks) before this merge succeeded. |
| `bounding_check_passed` | bool | `true` when `bounding_radius1 + bounding_radius2 >= required_distance` at first attempt; `false` when the algorithm had to fall back. |

#### Scenarios

**Scenario R16.1 — Trace length matches merge count**

- GIVEN a CC tunable simulation with N particles seeded as monomers
- WHEN the simulation completes
- THEN `result.merge_trace.len() == N - 1`

**Scenario R16.2 — Tunable merges discriminated**

- GIVEN a CC tunable run where every merge succeeds via the formula
- WHEN the simulation completes
- THEN every entry in `result.merge_trace` has `merge_type == "tunable"` and `bounding_check_passed == true`

**Scenario R16.3 — Ballistic fallback flagged**

- GIVEN a CC tunable run where some merges fall back to ballistic (e.g. low Df target)
- WHEN the simulation completes
- THEN at least one entry has `merge_type == "ballistic"` AND that entry has `bounding_check_passed == false`

**Scenario R16.4 — Required vs actual distance**

- GIVEN a successful tunable merge
- WHEN the entry is recorded
- THEN `actual_distance` is within ±10% of `required_distance` (the contact-resolution tolerance)

**Scenario R16.5 — Rg comparison**

- GIVEN a successful merge
- WHEN the entry is recorded
- THEN `rg_after > 0` AND `rg_target > 0` AND both reflect the cluster after `update_properties()`

**Scenario R16.6 — Non-CC algorithm produces empty trace**

- GIVEN a ballistic-only or DLA simulation
- WHEN the simulation completes
- THEN `result.merge_trace == []`

**Scenario R16.7 — Trace persists through binding to result dict**

- GIVEN a CC tunable simulation invoked via the Python binding
- WHEN the result dict is built
- THEN `result["merge_trace"]` is a list of dicts with the 10 fields above (correct keys and primitive types)

**Scenario R16.8 — Backwards compat for legacy results**

- GIVEN a legacy `Simulation.result` JSON document stored before this cycle
- WHEN the API serialises the result
- THEN the response treats missing `merge_trace` as `[]` (or omits the key); existing clients are unaffected

**Scenario R16.9 — Retries reflect actual attempts**

- GIVEN a tunable merge that requires multiple particle-pair selection attempts before producing a valid placement
- WHEN the entry is recorded
- THEN `retries` equals the number of attempts that occurred before the final placement

**Scenario R16.10 — No behaviour change at coeff=1.0 / default config**

- GIVEN identical seed and parameters before and after this cycle
- WHEN both simulations run with default sintering and default distributions
- THEN the final aggregate's particle positions are bitwise-identical (the trace is purely additive observation)

**Scenario R16.11 — Ballistic entry populates required_distance from CC formula**

- GIVEN a merge step that exhausted all retries and fell back to `merge_ballistic`
- WHEN the `MergeTraceEntry` is recorded
- THEN `required_distance` MUST equal the value returned by `calculate_com_distance(n1, n2, rp, df, kf, sintering_coeff)` called for that candidate pair BEFORE the ballistic merge executes
- AND `merge_type == "ballistic"`

**Scenario R16.12 — Degenerate distance sets required_distance to 0.0 with warning**

- GIVEN a ballistic fallback merge where `calculate_com_distance` returns `None` (e.g., negative argument under sqrt due to degenerate cluster sizes or parameters)
- WHEN the `MergeTraceEntry` is recorded
- THEN `required_distance` is set to `0.0`
- AND a tracing/log warning is emitted identifying the degenerate pair (n1, n2, step)
- AND no panic or error is raised; the ballistic merge proceeds normally

#### Backwards compatibility

- `merge_trace` is additive on `SimulationResult` and on the result dict / JSONField. Default value: empty list.
- Pre-cycle 14 results stored without the field deserialise gracefully (treated as `[]`).
- No DB migration. No frontend changes.

---

### Requirement: R17 — Seed Type Parameter Routing

The simulation API MUST accept `seed_type` as a value inside the `parameters` JSON object (nested) and route it to the engine, in addition to the existing top-level field.

The system MUST resolve `seed_type` using the following precedence:

1. If `parameters.seed_type` is present -> use that value (nested wins).
2. Else if top-level `seed_type` is present -> use that value (legacy fallback).
3. Else -> default to `"monomers"`.

The persisted `Simulation.seed_type` field MUST reflect the value actually sent to the engine, NOT the DRF serializer default. After persistence, `parameters` SHOULD NOT contain a `seed_type` key (it is lifted via `pop()`).

Valid values: `"monomers"`, `"dimers"`, `"trimers"`. Any other value MUST be rejected with a 400 error before creating a simulation record.

**The batch path (`ParametricStudy.create_simulation()` in `views.py:1761-1802`) MUST also apply this routing**: when `seed_type` appears in child sim params (from grid expansion or `base_parameters`), the helper MUST pop it from params and set it on the `Simulation` model field. This ensures batch-created sims have the correct `seed_type` model field, not the default `"monomers"`.

(Previously: R17 covered only the single-sim serializer path. The batch `create_simulation()` helper did not set `seed_type` on the model field — all batch sims defaulted to `"monomers"` regardless of intent. See bug #634.)

#### Scenario R17.1 — Nested seed_type wins over absent top-level

- GIVEN a POST with `parameters.seed_type = "dimers"` and no top-level `seed_type`
- WHEN the serializer processes the request
- THEN the engine receives `seed_type = "dimers"`
- AND `Simulation.seed_type == "dimers"` in the DB
- AND `parameters` does not contain a `seed_type` key after persistence

#### Scenario R17.2 — Legacy top-level seed_type used when nested absent

- GIVEN a POST with top-level `seed_type = "trimers"` and no `parameters.seed_type`
- WHEN the serializer processes the request
- THEN the engine receives `seed_type = "trimers"`
- AND `Simulation.seed_type == "trimers"` in the DB

#### Scenario R17.3 — Nested wins when both top-level and nested present

- GIVEN a POST with `parameters.seed_type = "dimers"` AND top-level `seed_type = "monomers"`
- WHEN the serializer processes the request
- THEN the engine receives `seed_type = "dimers"` (nested wins)
- AND `Simulation.seed_type == "dimers"` in the DB

#### Scenario R17.4 — Default to monomers when neither present

- GIVEN a POST with no `seed_type` at top-level and no `parameters.seed_type`
- WHEN the serializer processes the request
- THEN the engine receives `seed_type = "monomers"`
- AND `Simulation.seed_type == "monomers"` in the DB

#### Scenario R17.5 — Invalid nested value rejected with 400

- GIVEN a POST with `parameters.seed_type = "foo"`
- WHEN the serializer validates the request
- THEN a 400 response is returned with a descriptive validation error
- AND no `Simulation` record is created

#### Scenario R17.6 — Batch create_simulation sets model field from grid params

- GIVEN a ParametricStudy with `parameter_grid.seed_type = ["dimers", "trimers"]`
- WHEN `create_simulation()` creates a child sim with `sim_params` containing `seed_type = "dimers"`
- THEN `create_simulation()` pops `seed_type` from `sim_params`
- AND passes `seed_type="dimers"` as a model kwarg to `Simulation.objects.create()`
- AND the resulting `Simulation.seed_type == "dimers"` in the DB
- AND `sim.parameters` does NOT contain `seed_type`

#### Scenario R17.7 — Batch create_simulation defaults when seed_type absent from params

- GIVEN a ParametricStudy where `parameter_grid` has no `seed_type` key
- WHEN `create_simulation()` creates a child sim
- THEN `Simulation.seed_type` uses the model default (`"monomers"`)
- AND behavior is identical to pre-change (backward compat)

#### Scenario R17.8 — Batch seed_type from base_parameters

- GIVEN a ParametricStudy with `base_parameters.seed_type = "trimers"` and no grid `seed_type`
- WHEN `create_simulation()` creates child sims
- THEN each child sim has `Simulation.seed_type == "trimers"` (popped from base_parameters)

---

### Requirement: R18. merge_trace Schema Extension

The `MergeTraceEntry` schema MUST be extended with Phase 3 fields. Existing consumers reading
`merge_trace` MUST accept `"adaptive"` as a valid `merge_type`; schema additions are optional
fields (no breaking change for older consumers).

A `"no_feasible_pair"` event is a non-merge trace entry: it records that a step was reached but
no merge occurred at that step via the normal path, triggering the adaptive fallback.

| New Field | Type | Present On | Description |
|-----------|------|-----------|-------------|
| `merge_type` value `"adaptive"` | string | adaptive entries | Distinct from `"tunable"` and `"ballistic"` |
| `overshoot_pct` | f64 | adaptive entries | `(actual_distance - required_distance) / required_distance`; 0.0 if equal |
| event `"no_feasible_pair"` | trace entry | when pool has zero feasible pairs | `step` + `pool_size` fields; no merge occurred |

#### Scenario R18.1 — Adaptive entry has overshoot_pct populated

- GIVEN a merge step tagged `merge_type = "adaptive"`
- WHEN the `MergeTraceEntry` is recorded
- THEN `overshoot_pct` is present and equals `(actual - required) / required`
- AND `overshoot_pct >= 0.0` (overshoot contract from R5)

#### Scenario R18.2 — no_feasible_pair event carries step and pool_size

- GIVEN a step where all candidate pairs failed feasibility pre-screen
- WHEN the trace entry is emitted
- THEN the entry has `step` (the 0-indexed merge counter) and `pool_size` (number of clusters at that step)
- AND the entry does NOT have `actual_distance`, `rg_after`, or `merge_type` fields
- AND a separate merge entry IS subsequently emitted for the adaptive merge that occurred at that step

#### Scenario R18.3 — Legacy consumers accept "adaptive" merge_type

- GIVEN a consumer that previously checked `merge_type in ["tunable", "ballistic"]`
- WHEN it reads a trace with `"adaptive"` entries
- THEN it does NOT crash; unknown merge_type values are treated as non-breaking
- AND `overshoot_pct` (absent in old entries) is treated as optional (None / absent)

#### Scenario R18.4 — Existing trace fields unchanged

- GIVEN any merge step regardless of type
- WHEN the trace entry is recorded
- THEN all existing R16 fields (`step`, `n1`, `n2`, `required_distance`, `actual_distance`, `rg_after`, `rg_target`, `retries`, `bounding_check_passed`) remain present and semantically unchanged

---

### Requirement: R19. Convergence Guarantee for Extended Df Range

WHEN running CC tunable with `target_df ∈ [1.4, 2.9]`, `target_kf ∈ [1.0, 1.5]`, `n_particles ∈ [100, 1000]`, `seed_type = "dimers"`, the engine MUST produce aggregates within tolerance over ≥ 3 independent RNG seeds per parameter combination:

| Band                     | Tolerance contract                                                                           |
|--------------------------|----------------------------------------------------------------------------------------------|
| `target_df ∈ [1.4, 2.0)` | `\|df_measured − target_df\| / target_df ≤ 0.10`                                              |
| `target_df ∈ [2.0, 2.5)` | `\|df_measured − target_df\| / target_df ≤ 0.05` (R21)                                        |
| `target_df ∈ [2.5, 2.9]` | `\|df_measured − target_df\| ≤ 0.15` (absolute) **when `read_high_df_fix_flag()` is `true`**  |

When the high-Df fix is OFF (rollback), `target_df ∈ [2.5, 2.9]` retains the pre-Cycle-2 behavior and is NOT subject to the high-Df convergence guarantee (pre-Cycle-2 silently capped at Df ≈ 2.4 per explore.md §4.B H_B2).

**When `read_low_df_fix_flag()` is `true`**, the convergence guarantee MUST also hold for `seed_type = "monomers"` across the same parameter ranges. With the low-Df flag OFF (rollback), `seed_type = "monomers"` retains the pre-Cycle-1 behavior and is NOT subject to the low-Df convergence guarantee — only `seed_type = "dimers"` is.

If `Df_target < 1.3` is found to be physically infeasible (no valid aggregate geometry exists), this MUST be documented as an explicit exclusion with a warning emitted at simulation start.

(Previously: convergence was guaranteed for `target_df ∈ [1.4, 2.5]` only; `target_df ∈ (2.5, 2.9]` was outside the guarantee band — pre-Cycle-2 capped silently near Df ≈ 2.4 due to the unscreened geometric impossibility. The new R26-gated high-Df extension activates the guarantee for `target_df ∈ [2.5, 2.9]` with a ±0.15 absolute tolerance.)

#### Scenario R19.1 — Parametric sweep covers required range

- GIVEN the parametric test sweep with combinations: Df ∈ {1.4, 1.6, 1.7, 1.8, 2.0, 2.5, 2.7, 2.9}, kf ∈ {1.0, 1.3, 1.5}, N ∈ {100, 350}, seeds {1, 2, 3}, seed_type="dimers"
- WHEN all combinations run
- THEN every (Df, kf, N) combination meets its respective tolerance tier (R19 table)
- AND the sweep is automated (CI-runnable, not manual)

#### Scenario R19.2 — Low Df = 1.4 within ±10%

- GIVEN `target_df=1.4`, `target_kf=1.3`, `N=350`, seeds 1–3, `seed_type="dimers"`
- WHEN runs complete
- THEN `mean(df_measured) ∈ [1.26, 1.54]` (±10%)

#### Scenario R19.3 — Df < 1.3 emits infeasibility warning

- GIVEN `target_df = 1.2` (below guaranteed range)
- WHEN the simulation starts
- THEN a warning is logged/returned indicating potential physical infeasibility
- AND the simulation still runs (warning only, not an error); the result MAY not converge

#### Scenario R19.4 — NaN in formula → graceful handling

- GIVEN a degenerate parameter set where the CC formula produces NaN for some candidate pairs
- WHEN the feasibility pre-screen processes those pairs
- THEN NaN-producing pairs are excluded from the feasible set (treated as infeasible)
- AND no panic or NaN propagates into the merge result or trace

#### Scenario R19.5 — Low-Df flag ON: monomers pool also converges in low-Df band

- GIVEN low-Df flag ON, `target_df ∈ {1.4, 1.5, 1.6, 1.7}`, `target_kf=1.3`, `N=350`, seeds {1, 2, 3}, `seed_type="monomers"`
- WHEN runs complete
- THEN `|mean(df_measured) − target_df| / target_df ≤ 0.10` for each `target_df`
- AND `result.prefactor >= 1.0` for every individual run

#### Scenario R19.6 — Low-Df flag OFF: monomers pool excluded from low-Df guarantee

- GIVEN low-Df flag OFF, `target_df=1.5`, `seed_type="monomers"`, `N=350`
- WHEN runs complete
- THEN the convergence guarantee does NOT apply; measured Df MAY diverge significantly from target
- AND this is the documented rollback behavior, not a regression

#### Scenario R19.7 — High-Df flag ON: [2.5, 2.9] band converges within ±0.15 absolute

- GIVEN high-Df flag ON, `target_df ∈ {2.5, 2.7, 2.9}`, `target_kf=1.3`, `N=100`, seeds {1, 2, 3}, `seed_type="dimers"`
- WHEN runs complete
- THEN `|mean(df_measured) − target_df| ≤ 0.15` for each `target_df`
- AND `result.prefactor >= 1.0` for every individual run

#### Scenario R19.8 — High-Df flag OFF: [2.5, 2.9] band excluded from guarantee

- GIVEN high-Df flag OFF, `target_df=2.7`, `N=100`, seeds {1, 2, 3}, `seed_type="dimers"`
- WHEN runs complete
- THEN the ±0.15 convergence guarantee does NOT apply; measured Df MAY cap near 2.4
- AND this is the documented rollback behavior (R26.4 byte-identity), not a regression

---

### Requirement: R20. Phase 3 Feature Flag for Rollback

The smart pair selection + adaptive fallback behavior MUST be gated behind a compile-time
Rust constant or runtime env var named `CC_TUNABLE_USE_PHASE3_ALGORITHM`.

Default: `true` (Phase 3 active). When `false`, behavior reverts exactly to the Phase 2
algorithm (random pair selection + undershoot ballistic fallback), with no behavioral difference
observable in any integration test targeting pre-Phase-3 behavior.

#### Scenario R20.1 — Flag true: Phase 3 algorithm active

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM = true` (default)
- WHEN a simulation with `target_df=1.7, N=350, seed_type="dimers"` runs
- THEN feasibility pre-screen is active, adaptive merges may appear in trace, R19 tolerance met

#### Scenario R20.2 — Flag false: Phase 2 algorithm active (no regression)

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM = false`
- WHEN a simulation with any target runs
- THEN behavior is bit-for-bit identical to Phase 2 implementation (same merge sequence for same seed)
- AND `adaptive_merges == 0` and no `"no_feasible_pair"` events appear in trace

#### Scenario R20.3 — Flag readable from env var without recompile

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM=false` set as an environment variable
- WHEN the engine initializes
- THEN Phase 2 behavior is active without recompilation

#### Scenario R20.4 — Flag default is true (opt-out, not opt-in)

- GIVEN neither compile-time constant nor env var is set
- WHEN the engine initializes
- THEN Phase 3 algorithm is active (`CC_TUNABLE_USE_PHASE3_ALGORITHM` defaults to `true`)

---

### Requirement: R21. Non-Regression for Df ≥ 2.0

WHEN Phase 3 algorithm is active AND `target_df >= 2.0`, cases that converged in Phase 2 MUST
still converge in Phase 3 within the tighter ±5% tolerance.

(Baseline from explore #569: early-stage ballistic rate 4.2% — these cases were working; Phase 3
MUST NOT introduce regression.)

#### Scenario R21.1 — Df=2.0 non-regression (unit level)

- GIVEN Phase 3 active, `target_df=2.0`, `target_kf=1.0`, `N=350`, seeds 1–5
- WHEN runs complete
- THEN `mean(Df) ∈ [1.90, 2.10]` (±5% — same bound as Phase 2 R5 Scenario 5.3)
- AND `tunable_merges / total_merges` does not drop more than 5 percentage points vs Phase 2

#### Scenario R21.2 — Df=2.5 non-regression

- GIVEN Phase 3 active, `target_df=2.5`, `target_kf=1.3`, `N=350`, seeds 1–3
- WHEN runs complete
- THEN `mean(Df) ∈ [2.375, 2.625]` (±5%)

#### Scenario R21.3 — Phase 2 flag off produces identical results to Phase 2

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM = false`, same seed and params as R21.1
- WHEN the simulation runs
- THEN `df_measured` is within floating-point tolerance of the Phase 2 reference value
- AND this serves as the regression baseline to detect inadvertent Phase 3 contamination

---

### Requirement: R26. High-Df Fix Feature Flag

The engine MUST read the env var `CC_TUNABLE_USE_HIGH_DF_FIX` ONCE per simulation invocation via a helper `read_high_df_fix_flag()` that mirrors `read_low_df_fix_flag()` (R22). Default when absent: `true` (fix active). Accepted off-values (case-insensitive): `"false"`, `"0"`, `"no"`. Any other non-empty value is treated as `true`.

The flag is orthogonal to `CC_TUNABLE_USE_LOW_DF_FIX` (R22) and `CC_TUNABLE_USE_PHASE3_ALGORITHM` (R20). The three flags MUST NOT alias, share state, or implicitly toggle each other.

#### Scenario R26.1 — Default ON when env var absent

- GIVEN the env var `CC_TUNABLE_USE_HIGH_DF_FIX` is not set
- WHEN `read_high_df_fix_flag()` is called at simulation start
- THEN it returns `true`

#### Scenario R26.2 — Off-values disable the fix

- GIVEN the env var is set to any of `"false"`, `"0"`, `"no"`, `"False"`, `"FALSE"`, `"NO"`
- WHEN `read_high_df_fix_flag()` is called
- THEN it returns `false`

#### Scenario R26.3 — Orthogonal to R20 and R22

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM=true`, `CC_TUNABLE_USE_LOW_DF_FIX=true`, `CC_TUNABLE_USE_HIGH_DF_FIX=false`
- WHEN the engine initializes
- THEN Phase 3 is ON, low-Df fix is ON (gamma/2 + PC seeds), high-Df guard is OFF
- AND no flag implicitly forces another

#### Scenario R26.4 — Rollback byte-identity (Cycle 1-only baseline)

- GIVEN any `TunableCcParams` and seed `s`, run with `CC_TUNABLE_USE_HIGH_DF_FIX=false` and `CC_TUNABLE_USE_LOW_DF_FIX=true`
- WHEN the simulation completes
- THEN `result.coordinates`, `result.radii`, `result.fractal_dimension`, `result.prefactor` are bit-identical (`to_bits()` equality) to the Cycle 1-only reference snapshot for `(params, s)` across at least 3 fixture configs

---

### Requirement: R27. Physical-Contact Feasibility Guard

When `read_high_df_fix_flag()` returns `true`, `find_feasible_pairs` MUST exclude any candidate pair whose CC-formula `required_distance` is **geometrically impossible** — i.e. smaller than the minimum contact distance for the two bounding spheres. The guard is `required_distance >= 2 * max(rp_i, rp_j)` evaluated per-particle (MATLAB-aligned).

This guard is **unconditional** on `Df_target` and is applied in addition to (logically AND) the Cycle 1 R22-gated bounding-sum threshold (`bounding_sum >= required_distance * 0.5`). A pair is feasible only when BOTH conditions hold.

When zero candidate pairs pass the guard for a merge step, the adaptive fallback (R5) MUST engage with:
- `merge_type = "adaptive_high_df_floor"` (distinct from `"adaptive"` to aid audit, per locked decision #3),
- `actual_distance = 2 * max(rp_i, rp_j)` (the physical floor — guaranteed overshoot of the impossible target).

When `read_high_df_fix_flag()` is `false`, the guard MUST NOT be evaluated; behavior reverts to Cycle 1-only (R3 + R22 bounding threshold), preserving R26.4.

For `Df_target ∈ [2.5, 2.9]` with `N ≥ 100`, seeds ≥ 3, flag ON, the final aggregate MUST satisfy a box-counting cross-check against the Rg-scaling fractal dimension within `|BC_Df − result.fractal_dimension| ≤ 0.90` (per R27.5 locked decision #4; note: achievable tolerance at N=500 is ±0.90 due to BC estimator bias; the former ±0.20 target was retired in Cycle 3.2 after diagnostic evidence — see R29 for the opt-in windowed estimator with documented band ±0.35/±0.45).

#### Scenario R27.1 — Geometrically impossible pair excluded

- GIVEN flag ON, a candidate pair where `calculate_com_distance` returns `Some(d)` with `d < 2 * max(rp_i, rp_j)`
- WHEN `find_feasible_pairs` evaluates that pair
- THEN the pair is excluded from the feasible set
- AND no placement attempt is made for it

#### Scenario R27.2 — Zero-feasible triggers `adaptive_high_df_floor`

- GIVEN flag ON, a late-stage merge step where every candidate pair fails the physical-contact guard
- WHEN the merge executes
- THEN a `"no_feasible_pair"` event is emitted in `merge_trace` (per R3 Scenario 3.5)
- AND the merge entry has `merge_type == "adaptive_high_df_floor"`
- AND `actual_distance == 2 * max(rp_i, rp_j)` for the chosen pair
- AND `actual_distance >= required_distance` (overshoot contract, R5 Scenario 5.5)

#### Scenario R27.3 — Guard is additive to Cycle 1 R22 threshold

- GIVEN flag ON AND `read_low_df_fix_flag() == true`, a candidate pair with `bounding_sum = 0.6 * required_distance` AND `required_distance = 1.8 * max(rp_i, rp_j)`
- WHEN `find_feasible_pairs` evaluates the pair
- THEN the pair is excluded (passes R22 gamma/2 but fails R27 physical-contact guard)

#### Scenario R27.4 — High-Df convergence with fix ON

- GIVEN flag ON, `Df_target ∈ {2.5, 2.7, 2.9}`, `target_kf=1.3`, `N=100`, seeds `{1, 2, 3}`, `seed_type="dimers"`
- WHEN each (Df_target, seed) run completes
- THEN `|mean(result.fractal_dimension) − Df_target| ≤ 0.15` for each `Df_target`
- AND `mean(result.prefactor) ≥ 1.0` for each `Df_target ∈ {2.5, 2.7}`
- AND `mean(result.prefactor) ≥ 0.85` for `Df_target = 2.9` (ACCEPTED DEVIATION — see note below)

#### Accepted deviation note (R27.4, Df_target = 2.9 — added by cc-tunable-rg-fit-fix, Cycle 3.1)

`mean(prefactor) ≈ 0.93` at `Df_target = 2.9` (observed 0.929 at N=100 and 0.941 at N=500) is an
accepted deviation caused by finite-N geometric feasibility at the extreme high-Df edge: the R27
physical-contact guard (correctly) lands fallback merges at `rg_after < rg_target`, so the large-N
tail of the Rg-evolution sits below the ideal `N = kf·(Rg/rp)^Df` line and any global fit inherits
the deficit.

**Evidence** (Phase 0 diagnostic `rg_fit_variants_audit`, Cycle 3.1, commit `6e13c5f`): neither the
unweighted OLS (0.929/0.941), an N-weighted OLS (0.879/0.941), nor a tail-restricted fit
(0.921/0.990) reaches `kf ≥ 1.0`; N-weighting is strictly worse at Df=2.9. The deficit is a
property of the recorded point cloud, not of the fit methodology — changing the estimator cannot
recover it. This supersedes the informal Cycle 2 D3 CHANGELOG note and its incorrect claim that
"kf rises above 1.0 at N=500+". A geometry-level change (relaxing R27's physical floor) is out of
scope and not planned.

#### Scenario R27.5 — BC sanity in the high-Df band

- GIVEN flag ON, `Df_target ∈ {2.5, 2.7, 2.9}`, `N ≥ 100`, seeds `{1, 2, 3}`
- WHEN each run completes
- THEN every (Df_target, seed) pair satisfies `|BC_Df(coordinates) − result.fractal_dimension| ≤ 0.90` (at N ≥ 500; DEFAULT path tolerance, unchanged)
- AND no seed produces NaN, infinite, or negative `BC_Df`
- AND the ±0.20 aspiration is RETIRED as a target (Cycle 3.2, `cc-tunable-bc-alignment`): the Phase 0 diagnostic (`bc_window_alignment_audit`) refuted it — not reachable even at N=2000 with any fixed window. The OPT-IN windowed estimator (R29) carries the documented evidence band ±0.35 per-config mean / ±0.45 per-seed; the default path keeps ±0.90 unconditionally

#### Scenario R27.6 — Flag OFF: guard inactive, Cycle 1 behavior preserved

- GIVEN flag OFF, `Df_target = 2.7`, any seed
- WHEN `find_feasible_pairs` runs
- THEN no `required_distance >= 2 * max(rp_i, rp_j)` check is performed
- AND no merge is tagged `"adaptive_high_df_floor"`
- AND results are bit-identical to Cycle 1-only baseline (R26.4)

#### Scenario R27.7 — Mid-band non-regression (locked: unconditional guard)

- GIVEN flag ON AND `read_low_df_fix_flag() == true`, `Df_target ∈ {1.8, 2.0, 2.2, 2.4}`, `target_kf=1.3`, `N=350`, seeds `{1, 2, 3}`, `seed_type="dimers"`
- WHEN each (Df_target, seed) run completes
- THEN convergence MUST still hold within the existing R5 / R19 tolerance tier for each `Df_target`
- AND `adaptive_high_df_floor` rate MUST NOT exceed 10% of total merges in any single run

---

### Requirement: R29. Matlab-Aligned Windowed Box-Counting Estimator (opt-in — added by cc-tunable-bc-alignment, Cycle 3.2)

The 3D box-counting estimator SHALL accept an optional inclusive level-index fit window
`fit_window: Option<(usize, usize)>` in effective-sequence indices (0 = finest count-valid
level; design D1 + Log L2). Default `None` preserves the legacy robust-fit path
**byte-identically**. The windowed path computes plain OLS of `ln(box_size)` vs `ln(box_count)`
restricted to levels `[start, end]`, skips the saturation-truncation step, and reports
`linear_region_start = start`.

#### Scenario R29.1 — Default path byte-identity

- GIVEN any fixed coordinate set
- WHEN `box_counting_3d(points, precision)` is called before and after the change
- THEN the returned result fields (`dimension`, `r_squared`, `std_error`, `linear_region_start`, …) are byte-identical (D5 cleanup is a no-op)

#### Scenario R29.2 — Windowed path semantics

- GIVEN a fixed coordinate set and `fit_window = (s, e)` with `0 ≤ s ≤ e < levels`
- WHEN the windowed estimator runs
- THEN the regression uses exactly the level counts in `[s, e]` (no greedy extension, no coarse anchor)
- AND out-of-range, empty, or fit-inadmissible windows produce a validation error (`BoxCountingError`: `EmptyWindow` / `WindowOutOfRange` / `InsufficientLevels`), never a panic

#### Scenario R29.3 — Python bindings additive-only

- GIVEN existing callers of `box_counting_3d(coords, precision)` and `box_counting_agglomerate(...)`
- WHEN called without the new optional argument
- THEN results are identical to pre-change; with `fit_window=...` the windowed path engages
- AND the new binding `box_counting_3d_windowed(coords, fit_window, precision=18)` uses the pyo3-required parameter order (required positional before optional; documented deviation from the Rust signature)

#### Scenario R29.4 — Aligned-window accuracy (evidence-gated)

- GIVEN CC-tunable agglomerates at the Phase 0 diagnostic configs and the diagnostic-selected window `(s*, e*)` = (1, last effective level), clamped to the widest fit-admitting window from the same sweep when the locked window holds < 3 count-valid levels (dense configs)
- WHEN the windowed estimator runs
- THEN `|BC_Df − Df_target|` improves over the default path on the per-config mean across seeds where the window differs from the legacy fit, and satisfies the documented band ±0.35 per-config mean / ±0.45 per-seed locked by the Phase 0 evidence
- AND seeds where no fit-admitting window exists are refused with a validation error (`InsufficientLevels`), never a panic

### Requirement: R22. Low-Df Fix Feature Flag

The engine MUST read the env var `CC_TUNABLE_USE_LOW_DF_FIX` ONCE per simulation invocation
via a helper `read_low_df_fix_flag()` that mirrors `read_phase3_flag()`. Default value when the
variable is absent: `true` (fix active). Accepted off-values (case-insensitive): `"false"`,
`"0"`, `"no"`. Any other non-empty value is treated as `true`.

The flag is orthogonal to `CC_TUNABLE_USE_PHASE3_ALGORITHM` (R20). The two flags MUST NOT alias,
share state, or implicitly toggle each other.

#### Scenario R22.1 — Default ON when env var absent

- GIVEN the env var `CC_TUNABLE_USE_LOW_DF_FIX` is not set in the process environment
- WHEN `read_low_df_fix_flag()` is called at simulation start
- THEN it returns `true`

#### Scenario R22.2 — Off-values disable the fix

- GIVEN the env var is set to one of `"false"`, `"0"`, `"no"`, `"False"`, `"FALSE"`, `"NO"`
- WHEN `read_low_df_fix_flag()` is called
- THEN it returns `false`

#### Scenario R22.3 — Independent of Phase 3 flag

- GIVEN `CC_TUNABLE_USE_PHASE3_ALGORITHM = false` and `CC_TUNABLE_USE_LOW_DF_FIX = true`
- WHEN the engine initializes
- THEN Phase 3 algorithm is OFF (random pair selection, undershoot fallback)
- AND the low-Df fix is ON (PC-seeded pool, gamma/2 bounding threshold)

---

### Requirement: R23. PC-Generated Default Seed Pool

When `read_low_df_fix_flag()` returns `true` AND `seed_type == "monomers"`, the engine MUST
build the initial pool as `floor(N / PC_SEED_SIZE)` PC-generated sub-clusters of
`PC_SEED_SIZE = 4` particles each, plus `N mod PC_SEED_SIZE` leftover monomers appended to the
pool. When the flag is `false`, the existing monomer pool behavior (R4) applies unchanged.

The PC-seed builder MUST consume RNG draws from a **separate stream** derived from the main
seed via XOR with a fixed salt `PC_SEED_RNG_SALT = 0x5a7d_3f1e_8b2c_9604`. The main RNG state
MUST NOT be advanced by any PC-seed work. The salt value MUST be a `const` so that the same
seed reproduces the same PC-seed pool across runs and machines.

Each PC-seed cluster MUST be physically connected (no isolated particles within the cluster).
Across all seeds, every particle MUST belong to exactly one initial cluster (no duplicates, no
gaps).

#### Scenario R23.1 — N divisible by PC_SEED_SIZE: no leftover monomers

- GIVEN `seed_type = "monomers"`, `N = 20`, flag ON
- WHEN the simulation initializes
- THEN the pool contains exactly 5 PC-seed clusters of 4 particles each
- AND 0 leftover monomers
- AND total particle count is 20

#### Scenario R23.2 — Non-divisible N: leftover monomers appended

- GIVEN `seed_type = "monomers"`, `N = 21`, flag ON
- WHEN the simulation initializes
- THEN the pool contains 5 PC-seed clusters of 4 particles each AND 1 leftover monomer
- AND total particle count is 21

#### Scenario R23.3 — Flag OFF: monomer pool unchanged

- GIVEN `seed_type = "monomers"`, `N = 20`, flag OFF
- WHEN the simulation initializes
- THEN the pool contains exactly 20 monomer clusters (1 particle each)
- AND no PC-seed work is performed

#### Scenario R23.4 — Separate RNG stream: main draws unaffected

- GIVEN same `seed` and same `TunableCcParams` with `seed_type = "monomers"`, flag ON
- WHEN the simulation runs twice in two fresh processes
- THEN both runs produce identical SimulationResult.coordinates (deterministic salt + separate stream)
- AND the sequence of main-RNG draws after `initialize_seed_clusters` is bit-identical between any two runs that share the seed

#### Scenario R23.5 — `seed_type ∈ {"dimers", "trimers"}` unaffected by the flag

- GIVEN `seed_type = "dimers"` (or `"trimers"`), flag ON
- WHEN the simulation initializes
- THEN the pool is built by the existing dimers/trimers branch (R4) — PC-seed builder is NOT invoked
- AND the pool composition matches R4.2 / R4.4 exactly

---

### Requirement: R24. Rollback Byte-Identity Guarantee

When `read_low_df_fix_flag()` returns `false`, the code path executed by
`run_tunable_cc_internal` MUST be byte-identical to the pre-fix algorithm: same RNG draw order,
same RNG consumers, same `find_feasible_pairs` threshold (`bounding_sum >= required_distance`,
full gamma), same seed pool construction. No new RNG streams are created in the flag-off path.

For any `(seed, TunableCcParams)` pair, running with `CC_TUNABLE_USE_LOW_DF_FIX=false` MUST
produce a `SimulationResult` that is **bit-identical in-memory** to the pre-patch reference,
verified by `examples/diagnostics/r24_in_memory_check` (two consecutive runs compared via
`to_bits()`).

When verifying against JSON-stored fixture files, tolerance is governed by the
**`serde_json` round-trip artifact** (≤ 1 ULP for ~14% of f64 values in arrays;
single-scalar values preserved exactly). This is a property of the storage format, not the
simulation. See `examples/diagnostics/r24_json_roundtrip` for the empirical bounds and
`design.md` for the rationale.

#### Scenario R24.1 — Flag-off reproduces pre-patch coordinates

- GIVEN any `TunableCcParams` (any `seed_type`, any `target_df`, any `N ≤ 500`) and any seed `s`
- WHEN the simulation runs with `CC_TUNABLE_USE_LOW_DF_FIX=false`
- THEN `result.coordinates` matches a recorded pre-patch JSON snapshot for `(params, s)` within ≤ 1 ULP per coordinate value
- AND `result.radii` matches within ≤ 1 ULP

#### Scenario R24.2 — Flag-off reproduces pre-patch fractal metrics

- GIVEN the same `(params, s)` as R24.1
- WHEN the simulation runs with the flag OFF
- THEN `result.fractal_dimension` and `result.prefactor` match the pre-patch JSON snapshot bit-for-bit (`to_bits() == to_bits()`, single scalars preserved exactly by `serde_json`)
- AND `result.rg_evolution` (entire sequence) matches within ≤ 1 ULP per element

#### Scenario R24.3 — Flag-off creates no additional RNG streams

- GIVEN any simulation with the flag OFF
- WHEN execution reaches the end of `initialize_seed_clusters`
- THEN no RNG state was forked via the `PC_SEED_RNG_SALT` (no separate stream exists)
- AND the main RNG advance count equals the pre-patch advance count at the same point

---

### Requirement: R25. Box-Counting Sanity in the Low-Df Band

When `read_low_df_fix_flag()` returns `true`, for any run with `target_df ∈ [1.4, 1.7]`,
`N ≥ 2000`, `seeds ≥ 3`, the final aggregate MUST satisfy a box-counting cross-check against
the Rg-scaling fractal dimension:

```
| BC_Df(coordinates, max_resolution=18) − result.fractal_dimension | ≤ 0.20
```

The tolerance accounts for documented finite-N box-counting bias (~0.2) observed in the
generator across all algorithms. **N=2000 is the calibration floor**: empirical N-sensitivity
scan (see `examples/diagnostics/r25_n_sensitivity`) shows max delta 0.1789 at N=2000 vs
0.2564 at N=1000. Running R25 at N<2000 produces finite-N artifacts beyond the 0.20 bound.

#### Scenario R25.1 — BC-vs-Rg agreement at Df=1.5

- GIVEN `target_df=1.5`, `target_kf=1.3`, `N=2000`, seeds `{1, 2, 3}`, `seed_type="monomers"`, flag ON
- WHEN each run completes
- THEN for each seed, `|BC_Df − result.fractal_dimension| ≤ 0.20`
- AND no seed produces a BC_Df value that is NaN, infinite, or negative

#### Scenario R25.2 — BC sanity holds across the low-Df band

- GIVEN `target_df ∈ {1.4, 1.5, 1.6, 1.7}`, `target_kf=1.3`, `N=2000`, seeds `{1, 2, 3}`
- WHEN each combination runs with flag ON
- THEN every (target_df, seed) pair satisfies `|BC_Df − result.fractal_dimension| ≤ 0.20`

---

### Requirement: R-PRIMARY-SIZE. Per-primary primary size distribution in nm

The system MUST unify the primary-particle size in ONE distribution sampled **per primary particle** (real polydispersity), specified in nm at the boundaries and dimensionless in the engine (D1: converted once by the distribution's center — `fixed` → value, `normal` → mean, `uniform` → midpoint; μ→1.0, σ→σ/μ, endpoints→ratios), for the 7 algorithms that sample primary radii (`dla`, `cca`, `ballistic`, `ballistic_cc`, `tunable`, `tunable_cc`, `gcca`); `fracval` keeps its lognormal `geometric_std`, aligned in reporting.

| Mode (nm) | Shape |
|-----------|-------|
| `fixed` | `{mode: "fixed", value}` — monodisperse: every primary gets `value` (bit-for-bit legacy when equal to the old radius) |
| `normal` | `{mode: "normal", mean, std}` — truncated Gaussian per primary in [μ − 3σ, μ + 3σ] |
| `uniform` | `{mode: "uniform", min, max}` — per-primary uniform sample over [min, max] |

Validation MUST reject non-positive centers/values, a `uniform` with `min > max`, and — for `normal` — `3σ ≥ μ` **on every surface**: engine `validate()`, backend boundary (a readable 400, never a worker error or a panic) and the frontend submit gate. `parameters.primary_size` is additive: absent means the legacy path is untouched, and `primary_particle_diameter_nm` is written as the distribution's center for the read-side shim.

The result MUST report what was introduced and what was generated: the input spec (`primary_size_input` via `distribution_inputs()`) and the realized per-primary radii; the backend writes `metrics["distribution_audit"] = {primary_size: {input_nm (verbatim), center_nm, realized_nm: {min, max, mean}}, engine_specs}` (read defensively for wheels without `distribution_inputs`).

#### Scenario PS.1 — Per-primary sampling, not per-run

- GIVEN a `primary_size = {mode: "normal", mean: 20, std: 2}` (nm) on any of the 7 algorithms
- WHEN the simulation runs
- THEN the particles of the run do NOT all share one radius: the realized radii differ per primary and lie within [μ − 3σ, μ + 3σ]
- AND `metrics["distribution_audit"]["primary_size"]["input_nm"]` equals the distribution introduced, verbatim

#### Scenario PS.2 — 3σ < μ refused on every surface

- GIVEN `primary_size = {mode: "normal", mean: 10, std: 4}` (3σ = 12 ≥ 10)
- WHEN submitted to the serializer, to the engine binding, or from the frontend form
- THEN the backend answers 400 naming the constraint, the engine raises before simulating, and the frontend blocks the submit with a readable nm message

#### Scenario PS.3 — Legacy path untouched

- GIVEN a simulation without `primary_size`
- WHEN the simulation runs
- THEN every particle uses the legacy `radius_min`/`radius_max` path, bit-for-bit identical to before the change
- AND `distribution_audit` is absent

#### Scenario PS.4 — Precedence over the per-run dpo

- GIVEN `primary_size` (any mode) AND a legacy `dpo_distribution` (PYA-15) on `tunable_cc`
- WHEN the simulation runs
- THEN the per-primary distribution wins (real polydispersity); the per-run dpo pin is skipped and `dpo_used` reports the distribution's center
- AND `target_kf_distribution` keeps its per-run sampling (`target_kf_used` in range)
