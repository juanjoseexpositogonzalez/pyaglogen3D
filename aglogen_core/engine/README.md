# aglogen-engine

Pure Rust engine for 3D agglomerate simulation and fractal analysis. This
crate is the port of the MATLAB reference in `matlab_reference/`: it computes
agglomerate generation (DLA, tunable CC, sintered chains/planes/spheres),
FRAKTAL image analysis (granulated 2012, voxel 2018), and fractal estimators
(box counting, sandbox, correlation, lacunarity, multifractal Dq). It is
exposed to Python by the sibling `aglogen-python` (PyO3) bindings crate, which
report this crate's version through `aglogen_core.version()`.

## Versioning

**The crate version bumps whenever the engine's numerical behavior changes.**
The version is not API metadata — it is the traceability stamp persisted as
`engine_version` on every saved result row (the backend's batch analysis and
simulation routes store `aglogen_core.version()`), so a stored number can be
traced to the exact engine that computed it. A version that stays flat while
the numbers change is a silent lie: the recalculation in #493 §3 had to
rebuild historical wheels per commit precisely because `engine_version` was
a constant that traced nothing.

What counts as a numerical change, and which increment applies:

- **Minor** (`0.1.0 → 0.2.0`): a change to a formula, algorithm, or any
  behavior that alters computed values — new or modified fit procedures,
  corrections, thresholding, occlusion corrections, estimator windows,
  changes to acceptance/rejection of results. If a saved row computed before
  the change would differ from one computed after, it is a minor bump.
- **Patch** (`0.2.0 → 0.2.1`): a change that only tightens or adjusts
  tolerances, numerical bounds, or diagnostic thresholds without altering
  the formulas — behavior shifts within the tolerance's declared margin.
- **No bump**: pure refactors, performance work, logging, docs, or any
  change that provably leaves every computed value bit-identical.

Case studies — each of these changed numerical behavior and would have
bumped under this discipline (this is why the crate moved `0.1.0 → 0.2.0`):

- **#449**: FRAKTAL's occlusion-corrected npo (the model underestimated npo
  growing with N — projection overlap beyond zp), additive next to the raw
  detector count.
- **#450**: the Df estimator's compression toward ~2.0 (target 1.5 → 1.85,
  2.5 → 2.05), stronger than MATLAB and the cause of the kf residual.
- **#451**: the product decision on the default of `correction_3d` and the
  validity range of the 2D→3D Rg correction (which diverged at large N).
- **#493**: the Ckf fix — the port was left multiplied by √npo relative to
  the MATLAB reference.

Together those four shipped under a flat `0.1.0`, which is the defect this
discipline closes: from `0.2.0` on, the version travels with every row.
