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
  range; documented deliberate divergence from MATLAB). The `correction_3d`
  default flip is **deferred** (out of the delivered PR, see T3/L5).
- **S4 — effect on Df/npo in the production path:** mixed per size, better on
  the across-size mean (see T1 numbers — no "no regression" claim).

## Tasks

- [x] **T1** (S2, S3) — Phase 0 measurement, flag off vs on (new formula) on the
  production single-analysis path (31 views × 4 sizes np0∈{10,100,300,1000},
  same per-image dpo):

  | np0 | rg ratio off→on | rg MAPE off→on | df MAPE off→on | kf MAPE off→on |
  |---|---|---|---|---|
  | 10 | 0.862 → 1.056 | 13.8% → 12.0% | 10.6% → 8.5% | 12.6% → 11.2% |
  | 100 | 0.816 → 0.999 | 18.4% → 9.3% | 9.2% → 4.9% | 13.4% → 15.5% |
  | 300 | 0.824 → 1.009 | 17.6% → 8.1% | 1.5% → 2.1% | 30.2% → 10.4% |
  | 1000 | 0.833 → 1.020 | 16.7% → 7.2% | 7.1% → 9.3% | 114.3% → 58.0% |

  Rg bias (nm): −6.7/−23.9/−31.2/−46.6 → +2.7/−0.1/+1.6/+5.5. Rg MAPE mean
  16.6% → 9.2%. df MAPE mean 7.1% → 6.2% (degrades at np0=300 and 1000, see
  S4); npo unchanged (10.0→9.7, 76.8→74.8, 141.5→138.4, 305.7→301.2).
- [x] **T2** (S3) — `apply_3d_correction_granulated(rg_2d) = rg_2d * sqrt(3/2)`
  (delta parameter removed; doc comment records the divergence and the
  approximation caveat). Tests: helper pin (RED→GREEN), wiring test
  `test_correction_3d_scales_reported_rg` (reported `r.rg` scales by √(3/2))
  and `test_calculate_m_exponent_modes` (m switch pinned).
- [x] **T3** (S3) — default `correction_3d` stays `False` everywhere: the field
  is shared by granulated_2012 and voxel_2018, so flipping the default would
  silently enable the old divergent empirical formula on voxel_2018
  (unnamed/unmeasured); the batch path does not consume `correction_3d`, so
  the batch Rg bias stays (documented follow-up). Model/frontend untouched.
- [ ] **T4** (S4) — full gates, PR, dual JD, merge, close, Jira AGLO-48,
  cleanup.

## Log

- **L1 — owner decision:** «Corrección geométrica isótropa √(3/2)» — Rg3D =
  Rg2D×√(3/2). The option's quoted numbers (14.9→10.7%, bias −30.8→+5.1 nm)
  came from a post-hoc multiplication of the #436 corpus records; the
  production-path measurement (T1, includes the m switch and per-image dpo)
  is the authoritative one (mean 16.6→9.2%).
- **L2 — T1 evidence:** measured on the worktree build; artifact
  `/tmp/phase451_effect.json` (unversioned local instrument, repo policy).
- **L3 — consumer note (#449 peer):** batch does not consume `correction_3d`,
  so the peer's corpus features are unaffected.
- **L4 — out of scope:** voxel_2018 keeps its own `apply_3d_correction_voxel`
  paper formula (granulated-only decision).
- **L5 — JD round 1 (judge A, pi-CLI fallback):** JD-A-001 HIGH — shared
  `correction_3d` field: the default flip would turn the divergent empirical
  formula on by default for voxel_2018 → default flip reverted (T3);
  JD-A-002 WARNING — three inconsistent defaults + batch Rg bias left unfixed
  → recorded in T3; JD-A-003/004 WARNING — "no Df regression" claim and doc
  comment numbers did not match the T1 table → corrected here and in the code
  comment; JD-A-005 SUGGESTION — √(3/2) is exact for mass-weighted projection,
  the binary-mask estimator is an approximation → doc comment reworded;
  JD-A-006 SUGGESTION — no wiring test for `r.rg` nor for the m switch →
  `test_correction_3d_scales_reported_rg` + `test_calculate_m_exponent_modes`.
