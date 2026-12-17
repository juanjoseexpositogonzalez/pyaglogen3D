# #450 — the Df estimator compresses toward ~2.0 (stronger than MATLAB)

Approved 2026-12-16 (`status:approved` on GitHub #450, Jira **AGLO-46**). Owner
blanket approval: «aprobados antes y tienes mi aprobación hasta que estén
entregados ambos».

## Specs

- **S1 — the finding (from #435's Phase 0, TRUE-scale corpus 7,161 projections):**
  the Df estimator compresses the range: mean df_est by target 1.5→1.853,
  2.5→2.046 (MATLAB's TFM reference: 1.30→2.23); corr(error_df, error_kf)
  −0.79 — the Df compression is the driver of the residual kf bias (#435 closed
  in parity).
- **S2 — investigate why the engine compresses more than the verbatim MATLAB
  port** (Fase 0 first — ciclo-3 lesson): candidate facults in the estimation
  path (npo seeds, root selection, outer loop, dpo). The verbatim port
  (`probe_434_buscafractal_port.py`, oracle) is the reference.
- **S3 — fix what the evidence proves** (or document the model-shared residual
  if the engine is shown faithful); no Df regression (MAPE 11.2% must not get
  worse).

## Tasks

- [x] **T1** (S2) — Phase 0: engine vs verbatim port on the np0=10 probe case:
  engine df 1.665 vs port 1.503. Patching the port with the rust-style Akf
  (`npo` also inside the numerator) reproduces [1.674, 5.61, 1.316] vs engine
  1.665/6/1.309 → the root cause is `calculate_prefactor_coefficients`'s Akf
  multiplying npo twice (MATLAB buscafractal2012.m:13 has `Akf = npo *
  ((3/5*(...))/denom)^(-1/2)` — no npo inside). Ckf verified NOT buggy (the
  `^(3/2)` applies to the whole fraction — paren-depth check).
- [x] **T2** (S3) — Fix: remove the inner `npo *` in `akf_numer`;
  `test_prefactor_coefficients_match_matlab` pinned to the port's MATLAB
  coefficients (npo=6, δ=1: RED→GREEN). Commit `f2c12cf`.
- [x] **T3** (S3) — Corpus validation (7,161 projections, real bbox scale,
  same seed): df by target 1.5: 1.853→1.824; 2.5: 2.046→2.050; Df MAPE
  11.2%→10.9%; kf 52.6%→52.9%; rg unchanged. Corpus-level port comparison
  (4 sizes × 31 views, δ=1.0): mean |Δdf| = 0.0042 (max 0.013) — the engine
  now matches the verbatim MATLAB algorithm on the same images; the remaining
  compression is model-shared.
- [x] **T4** (S3) — JD round-1 corrections: δ=1.1 pin (gamma≠0 — production
  default `params.rs:60`), odd task record (this file), corpus-level port
  comparison, commit-message RED value corrected (pre-fix akf = 0.9208/√6 =
  0.3759, not 0.414).
- [ ] **T5** — JD round 2 scoped + CI on the corrected head + merge + close
  #450 + Jira AGLO-46 (En curso → Finalizada) + cleanup.

## Log

- **L1 — user request, verbatim:** «aprobados antes y tienes mi aprobación
  hasta que estén entregados ambos» — #450 y #451 pasan a `status:approved`.
- **L2 — Fase 0 (T1):** engine ya coincide con el port tras el fix (np0=10
  vista 60/60: 1.487 vs 1.503; vista 0: 1.641 vs 1.651). Ckf correcto.
- **L3 — T2/T3:** fix `f2c12cf`; corpus post-fix `/tmp/df_full` vs
  `/tmp/rg_full2`; corpus-level port compare |Δdf| mean 0.0042.
- **L4 — JD round 1 (both judges, PR #452):** WARNINGs — missing δ≠1 pin
  (JD-B-001/JD-A-004), no ODD record (JD-A-001), corpus-level port claim only
  two spot views (JD-A-003), unversioned scripts (JD-A-002/JD-B-002),
  commit-message RED number inaccurate (JD-A-005), #449 consumer impact not
  noted in the PR (JD-B-003). All addressed in T4 (JD-A-002/JD-B-003 as
  documented dispositions: repo policy `.gitignore:75`; #449 refit is the
  peer's T5).
- **L5 — consumidor #449 (peer):** `npo_corrected` uses df as a calibrated
  feature — the peer refits the 4 coefficients + domain bounds in T5 after
  #452 merges (delta small: Df MAPE 10.9%).
