# Tasks — 497-projection-grid

## T1 — Backend: both grid forms, one validator

- [x] `parse_points_grid` in `apps/simulations/services/projection.py`: strict
      integers, `1 ≤ n_az ≤ 360`, `2 ≤ n_el ≤ 181`, shared by the three entry
      points (analyses, batch serializer, single-simulation export).
- [x] `_compute_directions` grows a count branch that replicates
      `aglogen_core.generate_direction_grid` exactly, gated on `mode == "grid"`
      so a `legacy` config carrying stray counts stays a sweep.
- [x] `_parse_config` / `_view_count` in
      `apps/fractal_analysis/views_analyze_simulations.py` accept both forms and
      reject a mixed or half-specified one.
- [x] `BatchProjectionExportRequestSerializer` accepts the count form; step
      bounds unified to `[1, 360]` for `grid` and `legacy`.

## T2 — Frontend: the choice, in all three screens

- [x] *Grid definition* selector in `ProjectionControls`,
      `BatchProjectionExportPanel`, `AnalyzeSimulationsPanel` and
      `AnalyzeSimulationProjectionsPanel`; defaults unchanged.
- [x] `GRID_MAX_AZ` / `GRID_MAX_EL` and `validatePointsGrid` live once, in
      `lib/projection-grid.ts`, and bound all four panels.
- [x] Point counts are rounded, not truncated, before preview and payload.
- [x] `computeGridDirections` expands the count form with R1's own rule;
      `modeConfigToGridConfig` no longer flattens counts into steps.

## T3 — Evidence

- [x] Backend: engine witness (`_compute_directions` ≡
      `generate_direction_grid` for four shapes), caps, strict integers,
      legacy gate, batch end-to-end 10×5 → 32 distinct PNGs per simulation.
- [x] Frontend: hemisphere expansion including the even-`n_el` case, caps and
      rounding per panel, step-count parity when the step does not divide the
      span (70/45, 7).
- [x] OpenSpec deltas for `batch-projection-export`,
      `projection-export-contract` and `hemisphere-grid-viz`.
- [ ] Gates: pytest / ruff / mypy / vitest / eslint / tsc, then adversarial
      review round 2 and CI.
