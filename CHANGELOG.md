### ckf-prefactor-parity (unreleased)

Corrects `Ckf`, the third prefactor coefficient of the Fraktal 2012 (granulated) model
(issue #493). `buscafractal2012.m` reads `Ckf = npo / (dg2)^(3/2)` — the numerator's
parenthesis closes before the division — while the port applied `.powf(1.5)` to the whole
quotient. Since that numerator *is* npo, every analysis since 2026-02-18 used a prefactor
multiplied by exactly sqrt(npo). Same family as #450, which corrected the mirror-image
mistake in `Akf`.

### Fixed

- **`Ckf` grew as sqrt(npo) instead of tending to a constant** — the correct value tends to
  `(10/3)*(25/42)^(3/2) = 1.5308`; the port reached 1530 at npo = 1e6. Verified against
  closed-form geometry that owes nothing to MATLAB: a one-layer cuboctahedron is 13 spheres,
  so `Ckf = 13 / (3/5 + 4*(12/13))^(3/2) = 1.4618643739859412`.
- **The kf parabola sagged below zero** — measured over npo 6..2000 at delta = 1, the defect
  put 944 of the 998 npo values sampled (step 2) below zero somewhere in Df; corrected,
  0 of 998, minimum +1.459. Sampling every integer instead: 1888 of 1995, and the first
  npo with a negative band is 113 (114 on the step-2 grid). The "negative notch" the #433 solver documented as a property of
  the model was this defect; the 677-case reconstruction of the historical failure group converges
  now even without the full-range sweep #433 added as a safeguard — and across
  the whole 7502-case corpus the pre-cut and the sweep are bit-identical.
- **A unit test pinned the defect** — `test_prefactor_coefficients_match_matlab` asserted
  Akf and Bkf of the `.m` with `Ckf` multiplied by sqrt(6), and its comment claimed MATLAB
  provenance. Replaced with corrected values and an honest note about where they come from.
  Three new tests depend on no external reference at all: the cuboctahedron geometry, the
  large-npo limit, and `kf(Df) > 1.4` across npo 6..5000 — the last would have caught this.
- **A fixture's calibration contradicted its own image** —
  `test_scientific_variant_skips_otsu_binary_image` passed `dpo_hint = 25 nm` for monomers
  12 nm across, and only converged because the inflated prefactor manufactured a root. Its
  doc also claimed the Scientific path matches Otsu, which it cannot: Presentation clips at
  10..240 and a binary image is made of 0 and 255.

Evidence, including the port audit of all 11 division-with-exponent sites in the Fraktal
2012/2018 ports, is in `docs/validation/493/`.

### sintering-reaches-engine (unreleased)

Makes batch sintering actually reach the engine (SDD `sintering-reaches-engine`, issue #97,
AGLO-10). A batch study could ask for sintering and run with **none at all**, silently, answering
`201`. Four independent defects produced that same ending, and all four are now closed.

### Fixed

- **The declared mean reaches the engine (D5)** — a `normal` distribution's mean travelled in
  `sintering_mean`, a key nothing read, so the binding always received the `1.0` default, which
  means *no sintering*. The mean now travels in `sintering_coeff`, verified against the real
  engine binding: a child asked for `0.8` receives `0.8`, and the resulting geometry differs
  (2.0000 unsintered vs 1.2162 sintered).
- **One translation of the form's shape (D2)** — the batch form sent `{mode, mean, std}` while
  the backend expects `{distribution_type, …}`; the mismatch fell back to `fixed / 1.0`.
  `frontend/src/lib/sinteringShape.ts` now owns that translation in one place.
- **Seven input surfaces are validated before anything is written (D5b)** — including the two
  that are copied verbatim into each child. Validation runs the real generators as a dry run, so
  it cannot drift from what expansion actually does.
- **Sintering is offered only to the algorithms that consume it (D6)** — allow-list enforced on
  the API (POST and PATCH) and mirrored in the form, with a drift test that reads the backend
  constant.

### ⚠️ Action required: re-check earlier batch results

**Any batch study run with `normal` sintering before this change executed without sintering.**
Those numbers are valid as unsintered aggregates but do not answer the question they were asked;
they need re-running. Affected children are identifiable without recomputation: they still carry
the `sintering_mean` key in their `parameters`. The in-app warning is tracked in issue #131.

Thirteen further defects measured along the way are derived to issue #115, two of them pinned in
the suite as `xfail(strict=True)` so they report the day someone fixes them.

### cc-tunable-bc-alignment (unreleased)

Aligns the 3D box-counting estimator's fit-window bias (Cycle 3.2, SDD `cc-tunable-bc-alignment`,
PYA-17). The default path is untouched; a new **opt-in windowed estimator** repairs the systematic
Df undershoot at high `Df_target` caused by the legacy robust-fit heuristic (coarsest-4 anchor +
greedy extension picking a biased linear region on the 18-level precision space).

### Added

- **Windowed BC estimator (opt-in)** — `box_counting_3d_windowed(points, precision, (s, e))`
  (engine) computes plain OLS of `ln(1/box_size)` vs `ln(count)` restricted to the inclusive
  effective-level window `[s, e]` (count-valid levels ordered finest-first; design D1), with no
  saturation truncation and no greedy extension. Invalid windows (`s > e`, out of range, or fewer
  than 3 count-valid levels inside the window) return a validation error — never a panic (R29.2).
- **Python binding** — `box_counting_3d_windowed(coords, fit_window, precision=18)` plus additive
  `fit_window=None` keywords on `box_counting_3d` / `box_counting_agglomerate` (R29.3).
  **Param-order note:** pyo3 forbids a required positional parameter after an optional one, so the
  new binding's order deviates from the engine signature: `fit_window` precedes `precision`
  (design Log L3). Existing callers are unaffected.
- **Documented accuracy band (opt-in path, evidence-gated)** — Phase 0 diagnostic
  (`bc_window_alignment_audit`, 45 runs) and the T5 integration test on real CC-tunable
  agglomerates (N=500, Df_target ∈ {2.5, 2.7, 2.9}, seeds 1–3):
  `|BC_Df − Df_target| ≤ 0.35` per-config mean / `≤ 0.45` per-seed on the aligned window, vs
  legacy means up to 0.55 (Df 2.5) and 0.69 (Df 2.7) at N=500. The ±0.20 long-term target was
  **refuted by evidence and retired**: not reachable even at N=2000 with any fixed window
  (design Log L2, D4).
- Known coverage gap (design Log L4): at N=500 the effective level sequence holds only 3
  count-valid levels for the densest configs (all seeds at Df_target 2.9, seed 3 at 2.7), so the
  recommended `(1, last)` window returns `InsufficientLevels` there; the widest fit-admitting
  window `(0, last)` coincides with the legacy fit at those configs.

### Unchanged (non-regression, R29.1)

- **Default path is byte-identical**: `box_counting_3d(points, precision)` keeps its exact 2-arg
  signature (design D3 — a Result change was rejected to avoid rippling into every consumer) and
  reproduces pre-refactor outputs exactly (recorded f64 baselines + verbatim pre-refactor replica
  oracle; diagnostic re-run 45/45 byte-identical). Backend/CSV `sim_box_counting_df` values
  unchanged; Django backend untouched.
- Full engine suite: 372 passed / 0 failed (`cargo test -p aglogen-engine --release`); `cargo check
  -p aglogen-python` (PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1) clean. Note: a bare
  `cargo build -p aglogen-python` fails at the final cdylib LINK step — pre-existing environmental
  property of pyo3 0.23 + `extension-module` on macOS (maturin supplies the missing linker flag);
  unrelated to this change.

## cc-tunable-high-df-fix (unreleased)

Fixes systematic convergence failure in the CC tunable algorithm for `Df_target ∈ [2.5, 2.9]`
(`seed_type = "dimers"`). Before this fix, all three high-Df targets silently capped near
`sim_Df ≈ 2.4` regardless of target — a root-cause geometric impossibility (H_B2): the
`calculate_com_distance` formula returned valid `Some(d)` values where `d < 2·rp_max`
(physically impossible contact distance), passing the bounding check but exhausting every
placement retry. This is Cycle 2 of 2 — Cycle 1 (`cc-tunable-low-df-fix`) fixed the
`Df ∈ [1.4, 1.7]` band.

### Before / After Comparison (N=100, seeds 1–3, kf=1.3, Dimers, with fix ON)

| Df_target | Before (sim_Df mean) | After (sim_Df mean) | abs_err | kf_mean |
|-----------|----------------------|---------------------|---------|---------|
| 2.50      | ~2.399               | 2.439               | 0.061   | 1.260   |
| 2.70      | ~2.396               | 2.802               | 0.102   | 1.060   |
| 2.90      | ~2.427               | 2.932               | 0.032   | 0.929 ⚠️ |

Pre-fix: all three targets capped at ~2.4 (H_B2 bug). After fix: all targets satisfy
`|mean(Df) − Df_target| ≤ 0.15` (spec R27.4).

#### ⚠️ Note on kf at Df=2.9 / N=100

The measured mean `kf = 0.929` at `Df_target = 2.9` falls below the `≥ 1.0` target (spec R27.4).
**This is a finite-N Rg-evolution estimator artifact**, not a guard defect:

- At N=100 and `Df = 2.9` (near the geometric feasibility ceiling), the Rg-evolution sequence
  has a short tail that slightly underestimates the final aggregate Rg, biasing the
  power-law prefactor fit downward.
- The Df convergence itself is correct (`abs_err = 0.032 ≤ 0.15`).
- At larger N the deficit persists: the Cycle 3.1 diagnostic `rg_fit_variants_audit` measured
  mean `kf = 0.941` at `Df_target = 2.9 / N = 500` (vs 0.929 at N=100) — the earlier claim that
  "kf rises above 1.0 at N=500+" was incorrect.
- The R27.4 `kf ≥ 1.0` assertion is enforced only for `Df_target ≤ 2.7` in the N=100 test
  (see `cc_tunable_high_df_test.rs`). At `Df_target = 2.9`, an accepted-deviation floor of
  `mean(prefactor) ≥ 0.85` applies (see canonical spec R27.4 accepted-deviation note).
- **Root cause refined (Cycle 3.1, commit `6e13c5f`)**: the deficit is NOT a fit-methodology
  artifact. The Phase 0 diagnostic compared the unweighted OLS against an N-weighted OLS and a
  tail-restricted fit on identical Rg-evolution points: no variant reaches `kf ≥ 1.0`
  (0.929/0.941 unweighted, 0.879/0.941 weighted, 0.921/0.990 tail-restricted), and weighting
  toward large-N makes it *worse*. The large-N tail sits genuinely below the ideal scaling line
  because the R27 physical-contact guard (correctly) lands fallback merges at
  `rg_after < rg_target` — finite-N geometric feasibility at the extreme high-Df edge.

**Follow-up RESOLVED (Cycle 3.1, `cc-tunable-rg-fit-fix`)**: the planned estimator overhaul was
investigated and closed with no estimator change — the diagnostic proved the deficit is a
property of the recorded point cloud, not of the fit. Canonical R27.4 now documents the accepted
deviation with the ≥ 0.85 floor. Cycle 3.2 (`cc-tunable-bc-alignment`) targets the box-counting
estimator instead, which has a separately documented, fixable fit-window bias.

### Fixed

- **CC tunable high-Df convergence** — `Df_target ∈ [2.5, 2.9]` with `seed_type = "dimers"`
  now satisfies `|mean(Df) − Df_target| ≤ 0.15` (R27.4, R5 S5.10). Root cause: the
  CC formula returned geometrically impossible required-distances (`d < 2·rp_max`) that
  passed the bounding check but made every placement attempt fail, forcing ballistic fallback
  which caps Df at ~2.4.

### Added

- **`CC_TUNABLE_USE_HIGH_DF_FIX` feature flag** (default `true`): controls the physical-contact
  guard added to `find_feasible_pairs`. When ON, pairs where `required_distance < 2·max(rp_i, rp_j)`
  are excluded from the feasible set before the bounding check. This prevents geometrically
  impossible merges from exhausting placement retries and falling back to ballistic.

- **`"adaptive_high_df_floor"` merge type** in `merge_trace`: emitted when the guard rejects
  all candidate pairs and the adaptive fallback places the merge at the physical contact floor
  (`actual_distance = 2·rp_max`). Distinct from `"adaptive"` to enable precise audit of
  floor-triggered vs bounding-triggered fallbacks. See `high_df_feasibility_audit` diagnostic.

- **`high_df_feasibility_audit` diagnostic example** (`examples/diagnostics/high_df_feasibility_audit.rs`):
  before/after comparison for `Df_target ∈ {2.7, 2.9}` showing guard activations and Df improvement.
  Run: `cargo run --release --example high_df_feasibility_audit -p aglogen-engine`

### Rollback / Escape Hatch

Set `CC_TUNABLE_USE_HIGH_DF_FIX=false` to restore the **Cycle-1-only algorithm bit-identically**
(same RNG draws, same results as with only `CC_TUNABLE_USE_LOW_DF_FIX=true` active). Accepted
off-values (case-insensitive): `"false"`, `"0"`, `"no"`.

```bash
# Rollback to Cycle 1 only (LOW_DF_FIX active, HIGH_DF_FIX disabled)
CC_TUNABLE_USE_HIGH_DF_FIX=false cargo run ...

# Full rollback to pre-Cycle-1 behavior (both fixes disabled — monomers, full gamma)
CC_TUNABLE_USE_HIGH_DF_FIX=false CC_TUNABLE_USE_LOW_DF_FIX=false cargo run ...
```

### Notes

- No API or `SimulationResult` field changes. Drop-in compatible.
- The physical-contact guard is **unconditional** on `Df_target` and purely **additive**
  to the Cycle 1 bounding-sum threshold. It cannot degrade Cycle 1 correctness — it only
  removes pairs that would have exhausted retries and fallen back to ballistic anyway.
- Mid-band (`Df ∈ {1.8, 2.0, 2.2, 2.4}`) non-regression confirmed empirically with
  `adaptive_high_df_floor` rate ≤ 10% in all runs (R27.7 hard gate).
- `kf` convergence for `Df=2.9 / N=100` is a known finite-N estimator limitation.
  See ⚠️ note above and planned Cycle 3 (`cc-tunable-estimator-overhaul`).

---

## cc-tunable-low-df-fix (unreleased)

Fixes systematic convergence failure in the CC tunable algorithm for `Df_target ∈ [1.4, 1.7]`
(`seed_type = "monomers"`). Before this fix, the engine reported `sim_Df ≈ 2.72` for
`Df_target = 1.5` with monomers — a 81% relative error caused by: (a) an overly strict
bounding-sum feasibility threshold that rejected valid low-Df candidate pairs, pushing them
into the ballistic fallback; and (b) N independent monomer starting clusters that provided
insufficient structural diversity for the CC merge loop to converge at low Df.

### Before / After Comparison (N=1000, seeds 1–3, kf=1.3, Monomers)

| Df_target | Before fix (sim_Df) | After fix (sim_Df) | After fix (BC_Df) |
|-----------|---------------------|--------------------|-------------------|
| 1.50      | 2.72                | 1.55               | 1.44              |
| 1.80      | 1.80                | 1.79               | 1.63              |
| 2.00      | 2.00                | 2.01               | 1.80              |
| 2.20      | 2.21                | 2.25               | 1.91              |
| 2.50      | 2.39                | 2.45               | 2.21              |
| 2.70      | 2.35                | 2.45               | 2.18              | ← still below target — fix cycle 2 pending
| 2.90      | 2.42                | 2.39               | 2.06              | ← still below target — fix cycle 2 pending

### Fixed

- **CC tunable low-Df convergence** — `Df_target ∈ [1.4, 1.7]` with `seed_type = "monomers"`
  now converges within ±10% (R5.8, R19). Before: systematic failure (`sim_Df ≈ 2.72` for
  `target = 1.5`). Root cause: monomer-only starting pool + strict bounding threshold (full
  `gamma`) rejected ~90% of candidate pairs at low Df.

### Added

- **`CC_TUNABLE_USE_LOW_DF_FIX` feature flag** (default `true`): controls the two-part low-Df fix:
  1. PC-seed pool: `floor(N/4)` pre-built 4-particle sub-clusters replace N independent monomers
     when `seed_type = "monomers"` and the flag is ON.
  2. Relaxed bounding threshold: `bounding_sum ≥ required_distance × 0.5` (MATLAB `gamma/2`)
     replaces the previous strict `bounding_sum ≥ required_distance`.

### Rollback / Escape Hatch

Set `CC_TUNABLE_USE_LOW_DF_FIX=false` to restore the **pre-fix algorithm bit-identically**
(same RNG draws, same seed pool, same bounding threshold). Accepted off-values (case-insensitive):
`"false"`, `"0"`, `"no"`.

```bash
# Disable the fix — bit-identical rollback to pre-fix behavior
CC_TUNABLE_USE_LOW_DF_FIX=false cargo run ...
```

### Notes

- No API or `SimulationResult` field changes. Drop-in compatible.
- `seed_type ∈ {"dimers", "trimers"}` is unaffected by the flag (R23.5).
- High-Df band (`Df ≥ 2.5`) still undershoots — cycle 2 (`cc-tunable-high-df-fix`) is pending.
- `kf` convergence for high `kf_target` (e.g. `kf=1.7`) is a separate outstanding issue.

## batch-cc-tunable-parameter-parity (unreleased)

### Added
- 4 new keys for `parameter_grid` in parametric studies:
  - `kf_distribution`: list of distribution configs (fixed/uniform/normal) to vary kf across batch sims
  - `particle_radius_config`: list of distribution configs for polydispersity (std/mean ≤ 0.3 enforced)
  - `sintering_config`: list of sintering distribution configs (overrides study-level when present)
  - `seed_type`: list of seed types ("monomers" | "dimers" | "trimers")
- `DistributionGridInput` frontend component for managing arrays of distribution configs
- Enhanced `DistributionSelector` with `allowedTypes` filter and `error` prop
- Live "projected simulation count" indicator in batch form; warning at >200; hard reject at >1000

### Fixed
- **Latent bug**: batch `create_simulation()` now correctly sets `seed_type` on the Simulation model field. Previously, all batch sims defaulted to "monomers" regardless of `seed_type` in `base_parameters`. (Discovered via engram #634 during exploration of this cycle.)

### Notes
- Backward compatible: existing parametric studies without new grid keys behave identically
- No DB migration required
- Engine handles distribution sampling internally (no engine changes needed)
- Cartesian product of all grid keys × `seeds_per_combination` = total child sims

## contacts-graph-viz (unreleased)

### Added
- Force-directed graph visualization for the simulation's Topology Analysis section (replaces the previous list-based explorer)
- Interactive node click → inline detail panel below the graph showing position, radius, coordination, distance from CDG, and clickable neighbor buttons
- Hover highlighting of nodes and their connecting edges
- Stabilization spinner overlay during initial physics simulation
- Theme-aware colors (light/dark mode)
- Large-graph warning when N>1000 nodes
- New helpers: `lib/graphUtils.ts` (data transformation), 3 new presentational components (StatsBanner, NetworkCanvas, NodeDetailPanel)
- New dependencies: `vis-network@^10.0.3`, `vis-data@^8.0.4` (~170KB gzip)

### Changed
- `NeighborGraph` component body replaced: the particle-explorer button list and coordination-distribution pills are GONE. Coordination distribution is now encoded visually via node color and size in the graph. Particle navigation now happens by clicking graph nodes.
- Component name and props interface preserved (`data`, `isLoading`, `onExportAdjacency`) — no `page.tsx` changes required.

### Notes
- Bundle size increased by ~170KB gzip (acceptable given Three.js + Plotly already present)
- For N>1000 nodes, expect 2-5s stabilization time (no hard cap, just a warning)
- The `onExportAdjacency` prop is still optional and not yet wired in the page — preserved for a future cycle

## batch-projection-export (unreleased)

### Added
- New endpoint `POST /api/v1/projects/{p}/studies/{s}/export-projections/` — async batch projection generation across multiple simulations of a parametric study
- New frontend panel "Export Projections" in the parametric study results view — checkbox per simulation, select-all/deselect-all, mode selector (grid/fibonacci/legacy), progress polling, auto-download
- New Celery task `build_batch_projections_zip` — packs all projections into a single ZIP organized by simulation, includes `manifest.json` with export metadata
- Render-or-reuse efficiency: PNG files already on disk are reused without re-rendering (deterministic filenames)

### Changed
- `projections-status/{job_id}/` polling endpoint now surfaces `current`, `total`, `current_sim_id` from task meta (backward compatible — single-sim consumers ignore unknown fields)
- `projections-status/{job_id}/download/` now uses custom filename from task result when present (e.g. `study_{study_id}_projections_{date}.zip` for batch exports)

### Notes
- Max 50 simulations per batch export
- Per-simulation failures don't abort the batch — failed sims listed in manifest.json, ZIP includes successful ones
- No DB migration

## projection-hemisphere-viz (unreleased)

### Added
- 2D stereographic hemisphere visualization in simulation results — shows projection direction discretization grid with parallels and meridians
- Generated projections highlighted on the hemisphere; selected projection has a distinctive ring
- Click on a generated dot switches the preview to that projection
- Hover tooltip shows precise (Az, El) values
- Supports all 3 projection modes: grid, fibonacci, legacy
- New helpers: `lib/stereographic.ts` (math), `lib/projection-grid.ts` (grid generation)
- New component: `components/projection/HemisphereGrid.tsx`

### Notes
- Pure frontend change, no backend impact
- No new dependencies

## coordination-export-and-histogram (unreleased)

### Added
- Per-particle coordination data in `Simulation.metrics.coordination.per_particle` — list of `{particle_id, n_contacts, contact_neighbors}` for every particle
- Coordination distribution histogram in `Simulation.metrics.coordination.distribution` — keyed by coordination number, value = particle count
- 2 new sections in per-simulation CSV export (`/api/v1/projects/{p}/simulations/{s}/export/`):
  - `# section: coordination_per_particle`
  - `# section: coordination_distribution`
- 2 new columns in parametric study batch CSV export: `Coord_Mode`, `Coord_Max`
- New service `apps/simulations/services/coordination.py` — single source of truth for contact computation

### Changed
- **Contact threshold unified** across the codebase to `(r_i + r_j) * 1.01` (1% tolerance, matching neighbor_graph endpoint). Previously: tasks.py used `2.1 * radius` (monodisperse) and `(r_i+r_j)*1.05` (polydisperse). Historical `coordination.mean` and `coordination.std` values may differ ~3-5% from previous releases. One-time correction for consistency.
- `neighbor_graph` endpoint now returns cached per-particle data when available (faster, identical results to export).

### Migration
- No DB migration. New fields persist in existing JSONField.
- Historical simulations remain valid; their `coordination` field has only `{mean, std}` (frontend treats new fields as Optional).

## pya-14-phase3-df-convergence (unreleased)

### Fixed

- **CC tunable Df convergence for Df<2** — was systematically biased +16.4% (Df_target=1.7 → Df_measured≈1.98), now within ±10% for Df ∈ {1.4, 1.6, 1.7, 1.8} and ±5% for Df ≥ 2.0 (Df=1.7 → 1.707, error 0.4%).

### Added

- **Smart pair selection** — feasibility pre-screen filters geometrically impossible pairs before retry loop (R3 modified).
- **Adaptive merge with march-inward placement** — analytical sphere-sphere contact solver replaces undershoot ballistic for the no-feasible-pair case (R5 modified, R18 added).
- **`merge_type="adaptive"`** value + `overshoot_pct` field in merge_trace entries (R18).
- **Feature flag `CC_TUNABLE_USE_PHASE3_ALGORITHM`** env var for production rollback (default `true`, R20).

### Closes

- Jira **PYA-14** fully — Phase 1 (instrumentation), Phase 2 (bug fixes Bug A + Bug B), Phase 3 (algorithmic convergence) all shipped.

## ai-provider-model-catalog (unreleased)

### Added

- **Dynamic model catalog per provider** (Anthropic / OpenAI / Groq / xAI): populated automatically via `POST /api/v1/ai/providers/{id}/test_connection/` and refreshable on demand via new `POST /api/v1/ai/providers/{id}/refresh_models/` endpoint.
- **`available_models` and `models_refreshed_at` fields** on `AIProviderConfig` model — persists last-fetched catalog per provider.
- **Frontend dynamic model picker** with empty-state CTA ("Test connection to load available models"), ⭐ recommended badge, stale-model warning, and "Refreshed X ago" relative timestamp.

### Migration

- `0004_add_model_catalog_fields` — additive only (two new nullable/default fields), no data migration required. Reversible.

### NOT closed

- No Jira ticket — user-requested feature, no prior issue.

## pya-14-phase2-seed-type-fix (unreleased)

### Fixed

- **`seed_type` parameter ignored** (`backend/apps/simulations/serializers.py`): The DRF serializer's `create()` method did not lift `parameters.seed_type` from the nested params blob into the top-level model field, so the DRF default `"monomers"` always won. Every simulation requesting `dimers` or `trimers` actually ran with monomers. Now nested wins, top-level falls back as legacy. ⚠️ **Historical impact**: any tunable_cc simulation created before this fix that requested non-monomer seeds actually ran as monomers — the persisted `Simulation.seed_type` shows `"monomers"` while `Simulation.parameters.seed_type` shows the requested value. Re-run if you depend on that data.
- **Ballistic merge_trace `required_distance` always 0.0** (`aglogen_core/engine/src/simulation/tunable_cc.rs`): The ballistic fallback branch hardcoded `required_distance: 0.0` in the trace entry, hiding what the CC formula asked for in the cases that fell back. Now calls `calculate_com_distance` and stores the actual target; degenerate inputs fall back to 0.0 with a stderr warning.

### Fixed (incidental)

- `backend/apps/accounts/migrations/0003_fix_legacy_user_fk.py`: PostgreSQL-only DDL replaced with vendor-aware `RunPython` to unblock SQLite test runner.

### Closes

- Jira **PYA-14**: CC tunable seed_type + ballistic required_distance (Phase 2 — algorithmic fix).

## cc-tunable-merge-trace (unreleased)

### Added

- **Per-step merge diagnostic trace** for CC tunable algorithm. `SimulationResult` and `Simulation.metrics` JSONField gain `merge_trace`: list of dicts with 10 fields per merge step (step, n1, n2, required_distance, actual_distance, rg_after, rg_target, merge_type tunable|ballistic, retries, bounding_check_passed).
- **Drill-down API** returns merge_trace transparently when present (no serializer change needed — `metrics` is JSONField).
- Foundation for PYA-14 Phase 2 (algorithmic fix). The trace lets us choose between Path B "adaptive d" and Path D "smart pair selection" with evidence.

### Changed

- `SimulationResult` (engine) gains `merge_trace: Vec<MergeTraceEntry>` field. Default empty for non-CC algorithms.
- `tasks.py::run_simulation_task` extracts `merge_trace` from engine result into `Simulation.metrics`.
- Python binding (`PySimulationResult`) exposes `merge_trace` as `PyList[PyDict]`.

### Migration

NO migration. Trace lives inside existing JSONField.

### Backward compatibility

- Legacy `Simulation` documents without `merge_trace` in metrics: API returns metrics dict without the key (treat as empty list).
- Existing engine callers without trace handling: receive empty list (never None).
- Storage: ~80 bytes per merge entry × N merges. Document as known overhead for large simulations.

### NOT closed

- Jira **PYA-14** stays OPEN. This cycle is Phase 1 (instrumentation). Phase 2 (algorithmic fix) is a separate cycle that will close the bug.

### Known limitations

- Trace not yet exposed in CSV export. Defer to follow-up.
- No frontend visualisation. Defer to Phase 2.
- For very large N (>1000), trace size grows linearly. Acceptable for current use cases.

## parametric-values-dpo-and-kf (unreleased)

### Added

- **Polidispersión de `dpo` y `target_kf`**: cada uno acepta 3 modos independientes — Determinista (valor fijo, comportamiento actual), Normal (μ, σ con truncado a ±3σ), Uniforme [min, max].
- **`DistributionSelector` reusable component** en frontend con dropdown de modo + inputs condicionales.
- **`DistributionField` DRF custom field** en backend con validación per-mode.
- **`expand_distribution_kwargs` helper** en tasks.py para expandir config de distribución a kwargs del engine.
- **`DpoDistribution` y `TargetKfDistribution` enums** en engine Rust con `.sample(&mut Rng)` method (truncated Normal, retries, mean fallback).
- **Result fields `dpo_used` y `target_kf_used`** propagados engine → binding → backend → API → CSV. Útil para estudios paramétricos.

### Changed

- **`run_tunable_cc` Python binding** acepta 12 nuevos kwargs opcionales (6 por param: mode, value, mean, std, min, max). Cuando ausentes, fallback a scalar legacy.
- **`SimulationSerializer`** acepta `dpo_distribution` y `target_kf_distribution` (opcionales). Validación per-mode.
- **`TunableCcParams`** gana fields `dpo_distribution` y `target_kf_distribution` (Default Fixed con valores legacy → backward compat).
- **`run_tunable_cc_internal`** samples ONCE al inicio del run usando el seeded RNG (reproducibilidad garantizada).

### Migration

No DB migration. Distribution configs viven dentro del JSONField `parameters` de Simulation.

### Backward compatibility

- Payload sin `dpo_distribution` / `target_kf_distribution` → scalar fallback (legacy).
- `mode=fixed` produce resultados bit-for-bit identical al pre-frente-13.
- Result fields `dpo_used` / `target_kf_used` son siempre populated en CC tunable.

### Closes

- Jira **PYA-15**: feature pedido por el usuario para estudios paramétricos.

### Known limitations

- Per-particle polydispersity NO implementada — sampling es monodisperse-per-run (un valor por simulación).
- Polidispersión solo en CC tunable. Otros algoritmos (ballistic, DLA, etc.) que usan radii mantienen dpo determinista.

## fraktal-bisection-ux (unreleased)

### Added

- **3 distinguishable failure categories** for FRAKTAL bisection: `no_sign_change` (limitación física del modelo Granulated 2012), `kf_negative` (resultado no físico), `iteration_limit` (ruido o calidad de imagen).
- **4 quality states** per analyzed image: `converged` 🟢, `approximate` 🟡 (residual 0.1-1.0, Df reportado con warning), `excluded` ⚪ (residual >1.0 o no_sign_change), `failed` 🔴.
- **Per-image diagnostic data** persisted on `FraktalBatchImage`: `bisection_iterations`, `bisection_residual`, `failure_reason`, `df_estimate`, `quality`.
- **Per-batch quality counters**: `n_converged`, `n_approximate`, `n_excluded`, `n_failed` in batch detail response.
- **`mean_df_inclusive`** (and equivalents para kf, rg, npo) — mean computed over converged + approximate.
- **5 new columns in CSV exports** (single-image and batch): `quality`, `bisection_iterations`, `bisection_residual`, `failure_reason`, `df_estimate`. Appended at end (backwards-compatible with parsers that ignore unknown columns). Locale-aware formatting for floats.
- **Frontend `<QualityBadge>`** reusable component (4 colored states).
- **Distinguished drill-down UI** per quality category con mensajes específicos.
- **Quality column** sortable en results table.
- **Yellow overlay** para approximate values en distribution histograms.
- **Dual-mean display**: muestra `mean_df` (primary) + `mean_df_inclusive` (secondary) cuando difieren.
- **Quality count subtitle** en histograms ("X converged · Y approximate").

### Changed

- **`mean_df` semantic shift** (BREAKING para consumidores externos): ahora cuenta SOLO converged. Antes contaba todos los exitosos (lo que ahora sería converged + approximate). Para el comportamiento legacy usar `mean_df_inclusive`.
- **Drill-down detail response** gains 5 new diagnostic fields.
- **Voxel 2018** algorithm también recibe el surfacing pattern (parity con granulated_2012).

### Migration

- `python manage.py migrate fractal_analysis 0011` después del deploy. Additive nullable, reversible. Legacy rows default a `quality="converged"` (asunción optimista).

### Backward compatibility

- Legacy `FraktalBatchImage` rows: 5 nuevos campos NULL/default; CSV exporta vacíos; frontend renderiza como `converged` (sin badge).
- External CSV parsers que ignoran columnas desconocidas siguen funcionando (5 columnas appended at end).
- Engine results sin los 5 campos manejados por backend safety net (`error → quality=failed` override en `persist_batch_results`).

### Closes

- Jira **PYA-13**: FRAKTAL bisección UX (cycle B post-PYA-9). Distinguishes failure categories, allows graceful degradation, exposes diagnostic data.

### Known limitations

- Algorithmic improvements (search range expansion para `no_sign_change` cases) deferred a un futuro cycle.
- Geometric domain limitation del modelo Granulated 2012 permanece: vistas extremas de aggregates planares fundamentalmente fuera del dominio solvable.
- `EXCLUDED_RESIDUAL_THRESHOLD = 1.0` es teórico; puede necesitar tuning empírico post-deploy.
- Per-bucket quality split en histograms implementado a nivel chart-level (subtitle), no per-bucket.

## sintering-cc-fix (unreleased)

### Fixed

- **CC tunable + sintering collapse**: when sintering_coeff < 1.0, the CC tunable algorithm produced single-monomer aggregates (`n_particles=1`, `Rg=0`) regardless of the requested `n_particles`. Three bugs were responsible:
  - `calculate_com_distance` (introduced by frente 10) ignored `sintering_coeff`, so the fractal-law required position fell outside the sintered contact zone and every tunable merge was rejected.
  - `select_contact_particles` used bare contact distance (`r1 + r2`) for validation, applying the same incorrect threshold.
  - `merge_ballistic`'s march step (hardcoded `min_radius * 0.5`) was tuned for the bare contact window and skipped through the narrower sintered snap window — 0/200 ballistic merges succeeded at coeff=0.9.
- All three fixes share the same principle: `rp_eff = rp · sintering_coeff` (linear scaling of contact distance).

### Changed

- `calculate_com_distance` signature gains `sintering_coeff: f64`. Math identity at coeff=1.0 (bitwise-equivalent regression test).
- `merge_ballistic` march step now derives from the snap window width: `step = max(contact_dist · 0.055, min_radius · 0.05)`. Strictly finer than the old 0.5 at coeff=1.0 (no regression).

### Migration

- No DB migration required. `sintering_coeff` was already wired through `Simulation` model and serializer prior to this cycle.

### Backward compatibility

- Aggregates generated with `sintering_coeff=1.0` are bitwise-identical to the frente 10 baseline (verified by `test_sintering_e2e_coeff_1_0_identical_to_baseline` regression test).
- All existing simulation results remain valid.

### Closes

- Jira **PYA-11**: CC tunable + sintering collapses to single sphere.

### Known limitations

- For target Df < 1.8, the iterative-drift caveat from PYA-14 still applies regardless of sintering. This fix only addresses the sintering-specific bug.

## cc-tunable-formula-fix (unreleased)

### Fixed

- **CC tunable Df/kf convergence**: corrected 3 bugs in `calculate_com_distance` (wrong leading factor, single-cluster term, spurious 3/5 constant) that caused systematic bias toward the ballistic limit (Df≈1.91 regardless of target). Empirical pre-fix: target Df=1.6 produced Df 1.87-2.07. Post-fix: convergence within ±5% Df / ±10% kf for Df≥1.8 targets; low-Df targets (1.6) still affected by excessive ballistic fallback (known limitation, needs algorithmic follow-up).

### Added

- **`seed_type` field on Simulation model** with choices `monomers` (default), `dimers`, `trimers`. Configurable via simulation creation form and API.
- **Two-rotation positioning** in CC tunable algorithm (uniform spherical sampling, was single-axis).
- **Retry policy** for geometric merge failures: up to `max_merge_retries` attempts (default 100) with new sub-cluster pair selection per retry; ballistic fallback only after exhaustion.
- **Diagnostic metadata** in simulation result: `tunable_merges`, `ballistic_merges`, `max_retries_per_merge`.

### Changed

- `SeedStrategy::TunablePc` marked `#[deprecated]` (preserved for backward compat with legacy `seed_cluster_size` Python binding callers; new code should use `seed_type` directly).

### Migration

- Run `python manage.py migrate simulations 0006` after deploy. Additive nullable, reversible.

### Backward compatibility

- Existing simulations untouched.
- Legacy API callers without `seed_type` default to `monomers`.
- Legacy Python binding callers via `seed_cluster_size` still work (mapped to `Monomers` via deprecated path).

### Closes

- Jira **PYA-10**: CC tunable does not converge to target Df/kf (formula portion).

### Known limitations

- **Target Df < 1.8**: even with the formula fix, low-Df targets (e.g. Df=1.6) still produce mean Df ≈ 2.0 across all seed types. Diagnostic shows `seed_type=Dimers` raises tunable merge success from 21% to 78%, but Df stays near 2.0 → root cause is iterative invariant drift in `position_clusters_for_contact`, NOT the formula. Tracked separately as Jira **PYA-14**. Workaround until PYA-14 lands: target Df ≥ 1.8 or use a different algorithm.

## fraktal-batch-distributions-and-entry (unreleased)

### Added

- **`rg_nm`** (radius of gyration in nm) on per-image batch results: the engine `BatchImageResult` surfaces `rg_nm` from the underlying `FraktalResult.rg`, the binding exposes it in both `analyze_fraktal_batch` and `analyze_fraktal_batch_per_image_scale`, and the backend persists it on `FraktalBatchImage.rg_nm` (additive nullable migration `0010`).
- **Aggregate stats per metric** in batch detail response: `stats.df`, `stats.kf`, `stats.rg`, `stats.npo` each carry `{mean, std, median, min, max}`. Computed at request time, excludes failed images. Legacy `mean_df`/`std_df`/etc. fields preserved for backward compat.
- **`FraktalBatchDistributions`** component: 4 Plotly histograms (Df, kf, Rg, npo) in a responsive 2×2 grid. Sturges' rule bucket count clamped to [3, 30]. Per-metric "Not enough data" placeholder for < 5 successes; global "No data" card when all images failed. Mounted in `FraktalBatchSummaryPage` between header and table — distributions are now persistent on every revisit (was "fresh-only" before).
- **Rg column** in `FraktalBatchResultsView` (sortable, between kf and R²): format `fmt(rg_nm, 1)` decimals nm, null → "—".
- **"Analyze projections" button** (BarChart3 icon) in `SimulationDetailPage` action bar, visible when `simulation.status === 'completed'`. Click navigates to `/projects/{id}/fraktal/batch?origin=simulation&sim_id={simId}`, finally surfacing the sim-origin Path A pre-fill that frente 8 P5 implemented but left unreachable.

### Changed

- `FraktalBatchPage` (batch upload route) reads `useSearchParams()` and, when `origin=simulation` + `sim_id` are present, fetches the simulation and propagates `origin`/`simulation` props to `FraktalBatchUpload`. Soft fallback to external mode on sim 404 with a warning banner (does NOT block the user).

### Migration

- Run `python manage.py migrate fractal_analysis 0010` after deploy. Additive, nullable, reversible.

### Backward compatibility

- Legacy DB rows without `rg_nm`: API returns `rg_nm: null`; table shows "—"; histograms exclude the row.
- Legacy server responses without `stats.{kf,rg,npo}`: frontend computes stats client-side as fallback.
- External ZIP uploads keep prior behavior — `autocalibrate=ON` default, manual dpo input.

### Closes

- Frente 8 P5 reachability gap (sim-origin Path A pre-fill was implemented but had no UI trigger).
- User-reported "Df distribution disappears when I navigate back" — now persistent in the route-driven summary view.

### Known limitations

- Pure binary 2D projections fed through `input_variants=["scientific"]` may produce `n_particles_counted=1` and identical `rg_nm` across different geometries (engine detector behavior on bypass-Otsu binary inputs). Does NOT affect production pipelines on real projection PNGs. Tracked in engram backlog.

## fraktal-detector-fix (unreleased)

### Added

- **`analysis_input_variant`** field on `FraktalBatchImage`: records whether `"scientific"` or `"presentation"` PNG was fed to the FRAKTAL engine for each image.
- **`origin`** field on `FraktalBatch`: tracks batch provenance (`"simulation"` or `"external"`).
- **`?origin=simulation&sim_dpo_nm=X`** params on batch upload endpoint: sim-origin batches default to `autocalibrate=OFF` with known dpo.
- **Toggle UI** for sim-origin batches in upload form: "Using known dpo = X nm from simulation. Override?"
- **Badge** in drill-down showing analysis input variant ("Scientific (binary)" or "Presentation").

### Changed

- **NMS radius factor 2.0 → 1.0**: resolves packed primaries at delta=1.1 separation that were fused into single peaks.
- **Peak radius via median over ALL peaks** (was top-30%): eliminates upward bias from fused outliers.
- **Detector accepts pre-thresholded scientific PNG as input**: when available, skips Otsu segmentation and uses binary image directly (no AA halo).
- **Sim-origin batches default to `autocalibrate=OFF`**: uses `dpo` from simulation parameters instead of running the detector.

### Migration

- Run `python manage.py migrate fractal_analysis 0008 0009` after deploy.

### Backward compatibility

- Legacy ZIPs without scientific PNGs fall back to presentation (with NMS=1.0 + median, still more accurate than before).
- External ZIP uploads keep `autocalibrate=ON` default.
- Legacy batch rows: `analysis_input_variant` defaults to `"presentation"`, `origin` defaults to `"external"`.

### Closes

- Jira **PYA-9**: FRAKTAL detector dpo overestimation (~2-3x) caused by AA halo + NMS fusion + top-30% selection bias.
- Mitigates **PYA-13** (bisection failures on Df<2 geometries) but does NOT fully resolve — separate cycle pending for graceful degradation.

## projection-scale-and-render-modes (unreleased)

### Added

- **Per-image `pixels_per_100nm`** in `metadata.json`: each projection direction now stamps its own scale computed from the 2D projected bounding box via `compute_2d_bbox` (Rust). Formula: `pixels_per_100nm = (100 * img_size) / (max(bbox_2d_w, bbox_2d_h) * 1.04)`.
- **Dual PNG render**: each direction produces both a presentation PNG (red fill, black edge, alpha 1.0 — aglogen3D MATLAB parity) and a scientific PNG (solid black, no edge, post-render binary threshold `>127→255, ≤127→0`).
- **`?variant=` query param** on PNG endpoint: `GET .../images/{i}/png/?variant=presentation|scientific`. Default is presentation; scientific falls back to presentation when `png_scientific_bytes` is NULL.
- **`has_scientific_png`** flag in drill-down detail response.
- **Frontend toggle UI**: Presentation/Scientific radio buttons in drill-down, disabled when `has_scientific_png=false`.
- Cross-cutting integration test covering full pipeline from ZIP build through PNG variant endpoints.
- User guide at `docs/projection-scale-and-render-modes.md`.

### Changed

- **Presentation render** now matches aglogen3D MATLAB parity: `edgecolor=black` (was `darkred`), `alpha=1.0` (was `0.9`).
- **Celery projection task** reordered: render ALL → measure per-image scale → stamp `metadata.json` ONCE at end. Per-direction inline stamping removed.

### Migration

- Run `python manage.py migrate fractal_analysis 0007` after deploy to add `png_scientific_bytes` column (additive, nullable, no data loss).

### Backward compatibility

- Legacy single-PNG ZIPs and legacy single-scale metadata still work via broadcast + endpoint fallback.
- Existing `FraktalBatchImage` rows have `png_scientific_bytes=NULL` and the endpoint falls back to presentation.

### Closes

- Jira **PYA-8**: rasterizer 1.43× inflation root cause (3D AABB ≠ 2D projected bbox) + per-image scale fix.

## 2026-04-24 — Hotfix: FRAKTAL + Legacy ZIP metadata

### Fixed

- **FRAKTAL single-image from simulation**: the task path previously raised `TypeError: project_to_2d() got an unexpected keyword argument 'resolution'` because the call site passed `resolution=...` / `format="raw"` kwargs that the Rust binding doesn't accept, then tried to read a non-existent `.image` attribute. The path now calls `project_to_2d` with supported kwargs only and rasterizes the geometric projection to a grayscale `uint8` array via a new `_rasterize_projection_to_grayscale` helper — identical shape to what the batch FRAKTAL path feeds the analyzer after PIL decoding.
- **TIFF/BMP preview in FraktalAnalysisForm**: browsers can't natively decode TIFF or BMP, so the old `<img src={blobURL}>` just rendered a broken-image icon. The form now detects the MIME type and shows an informative placeholder (filename, format, size) for non-renderable formats while still accepting them for analysis.

### Changed (additive, backwards-compatible)

- **Projection ZIP exports in legacy mode** now include a `metadata.json` file with `parameters.pixels_per_100nm`, bringing legacy mode to parity with `grid`/`fibonacci` modes for FRAKTAL batch auto-calibration. Existing consumers that iterate PNG files are unaffected — PNG filenames and bytes are preserved (R3).
- **R3 spec clause** softened: `metadata.json` MAY be present in legacy ZIPs as an additive file. Pre-existing parsers that ignore unknown ZIP entries continue to work.

## fraktal-drilldown-and-csv (unreleased)

### Added

- **Drill-down route**: `/projects/{id}/fraktal/batch/{batchId}/image/{index}` — per-image detail with PNG preview, metrics cards, prev/next navigation (← → keyboard shortcuts).
- **Per-image PNG endpoint**: `GET /api/v1/projects/{pk}/fraktal/batches/{batchId}/images/{index}/png/` — streams DB-persisted PNG bytes. `Cache-Control: public, max-age=31536000, immutable`.
- **Re-analyze endpoint**: `POST .../images/{index}/reanalyze/` — creates a persistent `FraktalAnalysis` row from cached PNG + inherited batch dpo (no fresh autocalibrate). Multiple re-analyses create independent rows.
- **Delete batch endpoint**: `DELETE /api/v1/projects/{pk}/fraktal/batches/{batchId}/` — cascade deletes batch + images; any re-analyzed `FraktalAnalysis` rows survive.
- **CSV export (single-image)**: `GET /api/v1/projects/{pk}/fraktal/{analysisId}/csv/` — header + 1 data row, locale-aware (decimal/delimiter from user prefs).
- **CSV export (batch)**: `GET .../batches/{batchId}/csv/` — header + N image rows + blank line + SUMMARY row with mean/std/median/min/max + sim comparison columns. Locale-aware.
- `batch_id` (uuid) added to polling SUCCESS payload (`GET /api/v1/fraktal-status/{job_id}/`).
- `batch_id` added to sync batch 200 response.
- Project-scoped batch endpoint: `POST /api/v1/projects/{pk}/fraktal/analyze-batch/`.
- User guide at `docs/fraktal-drilldown-csv.md`.

### Changed

- **FRAKTAL batch results now DB-backed**: `FraktalBatch` + `FraktalBatchImage` models replace JSON-on-disk (`fraktal_batches/*.json`). Old batch JSON files are no longer written by the Celery task. New batches use DB persistence exclusively.
- **`analyzeBatch` migrated to project-scoped URL**: `POST /api/v1/projects/{pk}/fraktal/analyze-batch/` (old global URL still works but is deprecated).
- **Polling response gains `batch_id`**: on `status: "done"`, the payload includes `batch_id` (uuid) and `results_url` pointing at the DB-backed batch detail endpoint.
- **csv_locale helpers hoisted to `apps/core/services/`**: `get_user_csv_locale` and `write_localized_row` moved from `apps/simulations/views.py` to `apps/core/services/csv_locale.py`. Backward-compatible aliases remain.

### Deprecated

- **`var/batch_results/` JSON-on-disk directory**: no longer written. Manual cleanup recommended after confirming no in-flight jobs reference old files.

### Migration notes

- Run `python manage.py migrate fractal_analysis` after deploy to create `FraktalBatch` and `FraktalBatchImage` tables.

## fraktal-batch-analysis (unreleased)

### Added

- **Batch FRAKTAL analysis** — upload a projection ZIP, analyze all images at once.
- **Auto-calibration** from `metadata.parameters.pixels_per_100nm` when the ZIP comes from the pyaglogen3D projection export. Automatic fallback to manual scale for legacy/external uploads.
- **One-shot dpo** autocalibrate: analyze image[0] once, reuse for all N images (with image[N/2] retry on failure). Saves 4× Rust calls.
- **Async execution** for N > 30 images via Celery, with per-stage progress reporting (autocalibrate → analyzing → aggregating).
- **Results UI**: batch summary card, sortable per-image table, Df histogram (Freedman-Diaconis ≥10, Sturges 5–9, hidden <5), Sorensen comparison card linking FRAKTAL batch mean Df + simulation target_df + simulation 3D box-counting Df.
- **Comparison card** auto-links ZIP filename (`{uuid}_projections.zip`) to the source Simulation; manual `sim_id` override supported.
- New endpoints:
  - `POST /api/v1/fraktal/analyze-batch/` (multipart ZIP)
  - `GET /api/v1/fraktal-status/{job_id}/` (polling)
  - `GET /api/v1/fraktal-status/{job_id}/results/` (download)
- New Rust module `aglogen_core::fractal::fraktal::batch` with `analyze_batch` orchestrator.
- New Python binding `aglogen_core.analyze_fraktal_batch`.
- New component `FraktalBatchUpload` with client-side metadata detection via JSZip.
- New component `FraktalBatchResultsView` with Plotly histogram.
- New component `FraktalComparisonCard` with fixed Sorensen 1992 note.
- New routes: `/projects/{id}/fraktal/batch` and `/projects/{id}/fraktal/batch/{jobId}`.
- CTA link on the single-image FRAKTAL page.
- User guide at `docs/fraktal-batch.md`.

### Unchanged

- Legacy single-image FRAKTAL endpoint and UI — byte-for-byte backwards compatible.

### Dependencies

- Frontend: `jszip ^3.10.1` (client-side metadata pre-parse).

## projections-export-fix (unreleased)

### Added

- **Grid mode** — uniform azimuth × elevation sampling with automatic pole deduplication. Emits exactly `n_az * (n_el − 2) + 2` projections.
- **Fibonacci lattice mode** — exact N uniform projections via golden-angle spiral. Mathematically optimal sphere coverage.
- **metadata.json** inside every export ZIP with per-projection `{index, filename, azimuth, elevation}` records.
- **Async Celery path** for N > 200 projections: endpoint returns `202 {job_id}`, frontend polls `/projections-status/{job_id}/` and downloads when ready.
- User guide at `docs/projections-export.md`.

### Changed — silent projection drops FIXED

- The old export silently emitted fewer projections than the UI promised (e.g., "generate 24" but ZIP contained 19). Root cause: a half-baked pole dedup in `projection/mod.rs` only fired when elevations landed exactly on ±90° AND skipped non-first azimuths — partial, fragile, and mismatched with the UI count formula.
- Fix: dedicated `generate_direction_grid` (Rust) with correct pole math + frontend preview formula that matches backend output exactly.

### Fixed

- Matplotlib figure leak risk in large batches (N > 200) — single rendering helper with `plt.close(fig)` in `finally`.

### Infrastructure

- New Rust module `aglogen_core::projection::directions` with `Direction` struct + `generate_grid` + `generate_fibonacci`.
- Python bindings: `aglogen_core.generate_direction_grid(n_az, n_el)`, `aglogen_core.generate_direction_fibonacci(n)`, `aglogen_core.project_directions(coords, radii, directions)`.
- Backend service `apps.simulations.services.projections` (pure Python) for ZIP + metadata assembly.
- Endpoints: extended `POST /projection/batch/` with `mode` dispatch; new `GET /projections-status/{job_id}/` polling + `/projections-status/{job_id}/download/` streaming.
- Celery task `build_projections_zip_task` with progress reporting every 10 projections.
- 50 new tests: 7 Rust unit (directions.rs), 28 backend (services + integration + polling), 20 frontend (ProjectionControls + api polling).

## visualize-multiple (unreleased)

### Added

- **Compare multiple aggregates** — new `/projects/[id]/compare?sims=...` route
- **Checkbox selection** on project page simulation list (2–9 sims) + sticky "Compare" button
- **Grid mode** (default): responsive grid of 3D viewers (1×2 → 3×3) with synchronised cameras
- **Overlay mode**: all aggregates merged into single scene with CoM alignment + distinct colors
- **Synchronised cameras**: rotating one viewer rotates all (toggle to independent)
- **Metrics comparison table**: Df / Kf / Rg (nm) / N particles / Algorithm per sim
- **Multi-series Rg evolution chart**: log-log, one series per sim, missing data noted
- **Deterministic color palette** (Tableau10) assigned by sorted sim ID
- **Missing-sim banner** for 404/403 sims in shared URLs (renders survivors)
- **Processing banner** for sims whose geometry is still being computed
- `docs/visualize-multiple.md` user guide

### Changed

- `viewerStore.ts` — camera state scoped by key (`"single"` default + compare session scopes), preserving single-sim backwards compat via write-through mirror
- `Particles.tsx` — new optional `uniformColor` prop (default preserves existing behavior)
- `AgglomerateViewer.tsx` — new optional `colorOverride` + `cameraSource` props
- `RgEvolutionChart.tsx` — accepts alternative `series` prop shape for multi-series rendering (single-series API unchanged)

### Infrastructure

- New `frontend/src/components/compare/` module (7 files + tests)
- New `frontend/src/lib/compare-utils.ts` with palette, layout, URL parse helpers
- 53 new frontend tests (73 → 126)
# Changelog

All notable changes to this project are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to conventional commits.

## import-aggregate (unreleased)

### Added
- **"Import Aggregate" button** on project pages — top-level action alongside "New Simulation".
- **MATLAB `.mat` importer** (single-agglomerate, v7 or earlier). Multi-agglomerate files rejected.
- **CSV metadata lines**: `#key=value` preamble for unit, source, explicit diameter, generated_at.
- **CSV locale auto-detection**: decimal (`.`/`,`) and delimiter (`,`/`;`) detected from first 5 data rows. Manual override in upload dialog.
- **CSV export locale preferences**: new fields on user profile (Settings → CSV Export Preferences).
- **`radius_nm` column** on CSV exports, alongside existing (unitless) `radius`.
- `docs/import-aggregate.md` user-facing guide.

### Changed — IMPORT METRICS CORRECTNESS
- **CSV/MATLAB imports** now compute fractal dimension via **box-counting**, not via the CSV row order power-law fit. The previous implementation silently used deposition order — unreliable for static geometries. **Historical imports will have stale/incorrect `fractal_dimension` values until re-computed.** A `recompute metrics` action is out of scope for this release.
- Imports now stamp `parameters.primary_particle_diameter_nm` (honoring the `rg-unit-contract` from verify-rg). CSV exports of imports use the correct diameter instead of silently defaulting to 25 nm.
- `.dat` file extension explicitly rejected on upload with a clear error (previously they would be parsed as plain text and produce garbage metrics).
- Minimum particles for box-counting Df: **50**. Below this, `fractal_dimension` is `null` with a note.

### Removed
- `metrics.sequential_df` / `metrics.sequential_kf` / `metrics.rg_evolution` for imported simulations (order-dependent, misleading for static data).

### Tests
- Backend: +36 tests (CSV contract, box-counting fixtures, .mat parser, locale import/export). Total 83 simulation tests.
- Frontend: +22 tests (csv-locale lib, ImportAggregateDialog). Total 57 frontend tests.
- Engine: unchanged at 165.

## verify-rg (unreleased)

### Changed — UNIT CONVENTION UPDATED (observable to all users)

- Rg values displayed in the UI and CSV exports are now in **nm**, scaled
  from the dimensionless engine value by `primary_particle_diameter_nm / 2`.
- CSV exports: single-sim export uses `Unit = "nm"` (was `"particle radii"`);
  batch export renames the `Rg` column to `Rg_nm`.
- Simulations previously displayed had Rg at **2×** the correct nm value
  due to a long-standing naming bug (field called "radius" stored as diameter).
  **Stored data is unchanged**; only the display scaling is corrected.

### Added

- `parameters_schema_version` field on `Simulation.parameters` (`"v1"` legacy,
  `"v2"` current). Read-side shim handles both; writes always use `v2`.
- UnitConventionBanner on simulation detail and project list pages for
  legacy (v1) simulations. Dismissable per-user.
- `docs/unit-convention.md` — contributor reference.

### Fixed

- Rg display inconsistency across 5 surfaces (detail page, project page,
  AI sidebar, batch table, evolution chart).
- RgEvolutionChart axis label now reads `log10(Rg/nm)` (was `log10(Rg)`).

### Tests

- 5 engine Rg correctness tests (scaling, translation, dimer, chain, hex).
- 25 Python shim + 32 TypeScript shim tests (byte-for-byte parity).
- 6 serializer + 3 tasks.py mapping + 4 CSV export integration tests.
- 6 UnitConventionBanner component tests.

Total: ~81 new tests.
