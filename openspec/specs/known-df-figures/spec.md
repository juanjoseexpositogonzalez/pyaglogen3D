# known-df-figures Specification

## Purpose
Figures of known fractal dimension (analytic Df) that the app can generate and measure with box counting progressively by layers, so the measured Df is shown converging against the analytic truth as resolution grows, with the error visible. Introduced by #333.

## Requirements

### Requirement: R1. Known-Df figure generators with analytic dimension

The engine SHALL provide generators of figures whose fractal dimension is known
analytically, each served with that theoretical Df.

#### Scenario: 2D binary figures

- GIVEN the Sierpiński carpet at level L
- WHEN generated
- THEN its side is 3^L and its analytic Df is ln 8 / ln 3 = 1.8927892607…
- AND the Sierpiński triangle at level L has side 2^L and Df ln 3 / ln 2

#### Scenario: 3D point clouds

- GIVEN the Menger sponge at level L
- WHEN generated
- THEN it has 20^L points and analytic Df ln 20 / ln 3
- AND the 3D Cantor dust has 8^L points and Df ln 8 / ln 3
- AND cube / plane / line generators carry Df 3 / 2 / 1

### Requirement: R2. Progressive-by-layers curve

The system SHALL measure a known-Df 2D figure by box counting layer by layer and
report, per layer, the measured Df next to the theoretical Df, the difference as an
explicit error, and the fit's R², exposed at
`GET /api/v1/projects/{project_pk}/fraktal/known-figures/progressive/?figure=<name>&max_level=N`.

Known figures: `sierpinski_carpet` (levels 1..=7, default) and `sierpinski_triangle`
(levels 1..=6).

#### Scenario: The issue table is reproduced

- GIVEN `max_level=5`
- WHEN the endpoint is called by the project owner
- THEN the measured Df per layer is 1.7967, 1.6955, 1.7758, 1.7984, 1.8523 within ±0.01
- AND each point carries the theoretical Df 1.8927892607… and error = measured − theoretical

#### Scenario: Guards

- WHEN `max_level` is not an integer, is negative, or is outside the figure's range
  (1..7 carpet, 1..6 triangle), or `figure` is unknown
- THEN 400
- AND a project not owned by the caller answers 404; unauthenticated 401/403

### Requirement: R3. Progressive view in the app

The app SHALL render `/projects/[id]/fraktal/known-figures` with a layer selector, a
table (layer · measured Df · theoretical Df · error · R²) and a measured-vs-theoretical
chart; the theoretical Df sits beside the measured one and the error is shown, never
hidden.

#### Scenario: Table shows theory and error beside the measurement

- GIVEN the endpoint answers the 5-layer table
- WHEN the page renders
- THEN row L=5 shows measured 1.8523, theoretical 1.8928 and error 0.0405

### Requirement: R4. Convergence witnesses

Tests SHALL fail if the progressive curve stops converging.

#### Scenario: Convergence from below

- GIVEN the carpet curve up to L=5
- WHEN the witness compares L=2 and L=5
- THEN |error(L=5)| < |error(L=2)|, R² grows, and the error is negative at L=5
