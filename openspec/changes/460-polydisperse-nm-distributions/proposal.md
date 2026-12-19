# 460-polydisperse-nm-distributions

## Why

Issue #460 (owner, verbatim): «cuando se crean aglomerados polidispersos, hay que dejar sólo la distribución de tamaños en nm (normal, uniforme....) y quitar la de diámetro determinista. Y para los parámetros fractales, en caso de que el usuario los genere con distribuciones, lo mismo. En el resultado, habría que incluir cuál fue el parámetro que se introdujo por la distribución y cuál fue el que la simulación generó.»

Hoy conviven dos mecanismos solapados de tamaño de primaria: ratios adimensionales per-primaria (`radius_min`/`radius_max`, uniforme) y PYA-15 per-run (`dpo_distribution`, que pisa `radius_min/max` y muestrea una vez por run = «monodisperse per run»). El flujo polidisperso ofrecía «Determinista» además de Normal/Uniforme, y el resultado no distinguía de forma unificada la distribución introducida del valor generado para todos los algoritmos.

## What Changes

- `cc-tunable-aggregation` R12 / R14 / R15 are MODIFIED and a requirement `R-PRIMARY-SIZE` is ADDED: one per-primary `primary_size` distribution in nm (fixed/normal/uniform) for the 7 algorithms that sample primary radii (dla, cca, ballistic, ballistic_cc, tunable, tunable_cc, gcca; fracval keeps its lognormal `geometric_std`, aligned in reporting); when `primary_size` is given, the per-run dpo sampling is skipped (`dpo_used = center`) — `target_kf_distribution` stays per-run (a model parameter, one per run by nature). The engine stays dimensionless: the backend converts nm→engine once by the distribution's center (μ→1.0, σ→σ/μ) and re-scales realized radii to nm when reporting.
- Normal size distributions MUST satisfy `3σ < μ` in nm on **every** surface: engine `validate()`, backend boundary (readable 400) and the frontend submit gate.
- The result reports, per sampled parameter: the input spec (`primary_size_input` / `dpo_input` / `target_kf_input`, exposed by the binding as `distribution_inputs()`) and the realized values (`radii`, `dpo_used`, `target_kf_used`); the backend writes `metrics["distribution_audit"] = {primary_size: {input_nm (verbatim), center_nm, realized_nm: {min, max, mean}}, engine_specs}` (read defensively for wheels without `distribution_inputs`).
- `parameters.primary_size` (optional dict in nm) is additive: absent = legacy path untouched; `primary_particle_diameter_nm` is written as the distribution's center for the read-side shim (`rg-unit-contract`). `radius_min`/`radius_max` legacy remain valid.
- `batch-cc-tunable-parameter-parity` R2 is annotated (no semantic change): the batch study surface for primary size (`particle_radius_config` → `dpo_distribution`) is unchanged; `primary_size` is a direct-flow params key, not a new grid key.
- Entry points (frontend): the «Polydisperse» toggle + ad-hoc ratio section is removed; the primary-size selector in nm IS the mono/poly choice (Fixed nm = monodisperse, Normal/Uniform = per-primary); the `tunable_cc` per-run dpo selector is removed (kf per-run stays); the simulation detail shows a "Distribution audit" panel (introduced vs generated, in nm), hidden for legacy runs.
