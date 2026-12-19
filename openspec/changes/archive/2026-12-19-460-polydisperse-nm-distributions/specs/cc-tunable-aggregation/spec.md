# Delta: cc-tunable-aggregation

## MODIFIED Requirements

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

## ADDED Requirements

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
