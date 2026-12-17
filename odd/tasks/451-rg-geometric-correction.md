# #451 — Rg 2D→3D correction: isotropic geometric factor √(3/2) (product decision)

Approved 2026-12-16 (`status:approved` on GitHub #451, Jira **AGLO-48**). Owner
chose the isotropic geometric correction over MATLAB's empirical paper formula.

## Specs

- **S1 — the finding (from #436's Phase 0, TRUE-scale corpus 7,161 projections):**
  the Rg bias (−30.8 nm, est/gen ratio 0.84 constant across the whole range) is
  2D projection geometry: the engine reports the 2D projected Rg because
  `correction_3d` is off by default (model and batch).
- **S2 — the MATLAB formula oscillates inside its validity range:** with
  `correction_3d` on, `Rg_3D = Rg_2D + (2.165−19.315(δ−1))·10⁻⁵·Rg_2D^(2.928+5.414(δ−1))`
  fixes small N (ratio 0.88→1.00 up to np0≈100) but diverges at large N
  (ratio 1.16 at 200 → 2.6 at 1000; bias +883 nm).
- **S3 — owner decision:** replace the empirical formula with the isotropic
  geometric projection factor `Rg_3D = Rg_2D × √(3/2)` (valid across the whole
  range; documented deliberate divergence from MATLAB) and turn the
  `correction_3d` default on.
- **S4 — no Df/npo regression** on the same corpus.

## Tasks

- [x] **T1** (S2, S3) — Phase 0 measurement of flag off vs on (new formula) on
  the production path (31 views × 4 sizes np0∈{10,100,300,1000}, same
  per-image dpo): Rg ratio 0.82–0.86 → 1.00–1.06 across all sizes; Rg MAPE
  13.8/18.4/17.6/16.7% → 12.0/9.3/8.1/7.2%; df MAPE 10.6/9.2/1.5/7.1 →
  8.5/4.9/2.1/9.3 (mean 7.1→6.2); npo unchanged; kf comparable.
- [x] **T2** (S3) — `apply_3d_correction_granulated(rg_2d) = rg_2d * sqrt(3/2)`
  (delta parameter removed; doc comment records the divergence); test pin
  updated to the exact factor (RED→GREEN: 1.224744871391589).
- [x] **T3** (S3) — default `correction_3d=True`: Django model + migration
  `0014_default_correction_3d_true.py`, frontend form default + its two
  witnesses. Batch path untouched (no `correction_3d` there — corpus features
  for #449 unchanged).
- [ ] **T4** (S4) — full gates (cargo engine suite + check python, backend
  pytest/ruff/mypy, frontend vitest/lint/type-check), PR, dual JD, merge,
  close, Jira AGLO-48, cleanup.

## Log

- **L1 — owner decision:** «Corrección geométrica isótropa √(3/2)» — Rg3D =
  Rg2D×√(3/2) (MAPE 14,9→10,7%, sesgo −30,8→+5,1 nm, uniforme en todo el
  rango; divergencia documentada de MATLAB).
- **L2 — T1 evidence:** see T1 numbers (measured on the worktree build,
  `/tmp/phase451_effect.json`).
- **L3 — consumer note (#449 peer):** batch does not consume `correction_3d`,
  so the peer's features/refit are unaffected; single-analysis UI now defaults
  to 3D-corrected Rg.
- **L4 — out of scope:** voxel_2018 keeps its own `apply_3d_correction_voxel`
  paper formula (granulated-only decision; noted for a follow-up).
