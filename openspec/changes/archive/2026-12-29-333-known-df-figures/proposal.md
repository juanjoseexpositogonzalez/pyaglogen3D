# 333-known-df-figures

## Why

Issue #333: the App should be able to draw figures of **known Df** and measure them
with box counting **progressively by layers**, showing how the measured Df converges
as the figure gains resolution — measured against the analytic truth, with the error
visible, never hidden. #331 (the image pipeline returning a real, windowed Df) is
closed, so the progression is no longer noise.

## What Changes

- `known-df-figures` (ADDED) `R1`: generators of known-Df figures with their analytic
  Df — 2D Sierpiński carpet (ln 8/ln 3) and triangle (ln 3/ln 2) as binary images;
  3D Menger sponge (ln 20/ln 3), Cantor dust (ln 8/ln 3), cube (3), plane (2), line (1)
  as point clouds.
- `R2`: the progressive-by-layers curve — for each layer of the carpet, the Df measured
  by 2D box counting (`min box 1, max box = side, 12 scales`) next to the analytic Df,
  the difference as an explicit error and the fit's R²; exposed as
  `GET /api/v1/projects/{project_pk}/fraktal/known-figures/progressive/?max_level=N`.
- `R3`: the frontend view `/projects/[id]/fraktal/known-figures` — layer selector,
  table (measured · theoretical · error · R²) and chart.
- `R4`: acceptance witnesses — the curve reproduces the issue table (±0.01), and a
  witness fails if the curve stops converging.
- S3 (2D projection of a real agglomerate, `create2DImages.m` style) is already
  served by the projection export pipeline (`docs/projections-export.md`,
  `create2DImages.m` parity: angles, resolution, canonical filename) — no new code.
