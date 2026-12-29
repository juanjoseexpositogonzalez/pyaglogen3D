## ADDED Requirements

### Requirement: R30. Low-Df Tip-to-Tip Placement

For `target_df < 1.5` the engine MUST, in `march_inward_merge`, make half of its placement attempts align the long axis of both clusters with the merge direction (contact at their tips), tilting the merge direction away from cluster A's long axis by 0°, 9°, …, 81° across those attempts, and MUST keep the existing selection of the attempt whose centre-of-mass distance is closest to the required one. The behaviour MUST be controlled by the env var `CC_TUNABLE_USE_TIP_TO_TIP`, read ONCE per simulation invocation: absent → on; `"false"`, `"0"` or `"no"` (case-insensitive) → off. With the flag off, or for `target_df >= 1.5`, the output MUST be byte-identical to the engine before this requirement; any new random draw MUST happen only inside the gate.

With the flag on, for `seed_type = "dimers"`, `target_kf = 1.3`, monodisperse, the mean measured Df over seeds MUST lie within ±0.05 of each target in `{1.0, 1.2, 1.4}` (N=200, seeds 42–45), which is the CI witness of the Phase 0 acceptance sweep (N=500, Df 1.0–2.0, |mean error| ≤ 0.03).

#### Scenario R30.1 — Dimers reach targets near 1

- GIVEN `CC_TUNABLE_USE_TIP_TO_TIP` absent, `seed_type="dimers"`, `N=200`, `target_kf=1.3`, seeds 42–45
- WHEN the engine runs at `target_df ∈ {1.0, 1.2, 1.4}`
- THEN for each target `|mean(fractal_dimension) − target_df| ≤ 0.05`

#### Scenario R30.2 — Targets from 1.5 are untouched

- GIVEN `target_df ∈ {1.5, 1.8}`, `seed_type="dimers"`, `N=100`, seed 42
- WHEN the engine runs with the flag absent and again with `CC_TUNABLE_USE_TIP_TO_TIP=false`
- THEN `coordinates` and `fractal_dimension` are bit-identical between the two runs

#### Scenario R30.3 — The flag restores the previous floor

- GIVEN `CC_TUNABLE_USE_TIP_TO_TIP=false`, `seed_type="dimers"`, `N=200`, `target_df=1.1`, seeds 42–45
- WHEN the engine runs
- THEN `mean(fractal_dimension) > 1.35`
- AND the same run with the flag absent lands closer to 1.1

#### Scenario R30.4 — A single sphere has no long axis

- GIVEN a cluster of one sphere
- WHEN its long axis is requested
- THEN none is returned and that attempt falls back to random placement
