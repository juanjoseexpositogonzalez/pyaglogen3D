# Feature: #434 — np0 sobrestimado en N pequeño (bracketing)

Fix the primary-particle count estimation for small clusters (np0 ≤ 100), where the
fixed bisection seed list `[50, 100, 200, geom…]` cannot bracket a small cluster.
Engine change in `aglogen_core/engine/src/fractal/fraktal/`, measured on the TFM
comparative corpus. Approved issue: #434 (`status:approved`, `type:bug`).

## Specs

- S1: «MAPE de np0 en np0 ≤ 100 reducido de ~149% a ≤ ~35% (paridad con MATLAB 27–36%), medido sobre el corpus reproducible de la Fase 0 de #433.»
- S2: «Sin regresión en N ≥ 700 (nuestro MAPE 19–28% es hoy el mejor de ambos).»
- S3: «`npo_limit` sigue siendo la única vía de rechazo por debajo del rango del modelo.»
- S4: «Esta issue NO añade un parámetro nuevo: verifica que el flujo del usuario lo alcanza y que su semántica es la pedida, y corrige la ESTIMACIÓN para que el umbral sea la única razón de rechazo en N pequeño.» — the user decision verbatim: «el umbral quiero que se pueda definir en el análisis».
- S5 (out of scope, guard): «Tasa de fallo de proyecciones (#433), sesgo de kf (#435), sesgo de Rg (re-medición).»

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1-S2 | Phase 0: diagnostic in `engine/examples/diagnostics/` — measure np0 error by N bucket on the corpus, verify the seed-list hypothesis, lock the fix design | — |
| T2 | S1, S3 | Engine fix in `granulated_2012.rs` (seeding/bracketing), RED/GREEN witnesses | — |
| T3 | S4 | npo_limit flow verification: form → API → engine rejection semantics | — |
| T4 | S1-S2 | Corpus measurement pre/post with the T1 instrument (evidence for the PR) | — |
| T5 | all | JD dual, PR < 400 lines, merge, close with evidence, cleanup | — |

## Log

- T1 COMPLETE (2026-12-16): see L5–L8. T2–T5 DROPPED by the owner decision (L9): the contract was closed as overtaken, no code change. Cycle closed end-to-end: evidence comment, #434 CLOSED, follow-up issue #449 filed.

- L9 (2026-12-16, OWNER DECISION + close-out): the person chose «Cerrar como sobrepasada por la evidencia» with the optional follow-up issue. Executed: #434 CLOSED with the full evidence comment (refutation chain + what the investigation delivered); **#449** created ("the model underestimates npo growing with N — projection overlap beyond zp, shared with MATLAB", `status:needs-approval`, `type:feat`) with the TRUE-scale evidence, the design space (multi-view estimator / overlap correction on npo_visual / zp calibration), and the explicit MATLAB-parity trade-off the owner must decide when approving. Instruments preserved in the ROOT clone `backend/scripts/` (`phase0_434_np0_estimation.py`, `probe_434_mechanism.py`, `probe_434_buscafractal_port.py`) — scripts are gitignored (.gitignore:75) and lived only in the worktree. Worktree `.pi-worktrees/434-np0-small-n` removed (clean, zero own commits — branch identical to develop); branch `fix/434-np0-small-n` deleted. No develop changes; corpus artifacts persist at `/tmp/np0_true_base/` (7,161 records). The sister notified for the Jira registry (no code delivery — her "closed by evidence" record); she already registered the scale-artifact note in #436.

- L1 (2026-12-16, user): «si puedes arrancarlo sin interferir en la hermana, hazlo» — following the status report of the FRAKTAL investigation (#434 is next in the approved queue).

- L2 (2026-12-16, context): Sister session 01a22714 owns the fractal lane; her queue (#442 frontend dpo render) is disjoint from this engine surface. Notified via intercom; asked for her A1/A2 JD-ledger context on npo seeding and the corpus instrument paths. Worktree `.pi-worktrees/434-np0-small-n`, branch `fix/434-np0-small-n` from develop@d7fbb16 (includes her #447 merge).

- L3 (2026-12-16, sister context for T1, from her #441/#445 JD ledgers):
  - Small-N seeding is UNMEASURED territory: her A2 seeding change was reverted whole (all 691 residual failures lived at np0≥125 where the old gate always seeded well; sweep-only ablation 496/496). The np0<100 regime starts from zero.
  - Concrete trap (her JD-A-005/JD-B-004): seeding raw `v`, `v*2.0` for npo_visual in 1..4 → at npo=1 `calculate_zp_granulated` yields 0/0=NaN (0.8488·1+0.1512 == 1.0 exact in f64 → ln(1)/ln(1)); objective NaN burns 50 outer iterations. The old code clamped `.max(5.0)` — any new seeding from small visuals MUST keep that floor.
  - Current base seeding: `if npo_visual > 5 { 0.7v max 5, v, 1.3v }` + UNCONDITIONAL `extend_from_slice([50, 100, 200, min(500,geom), min(1000,geom), geom])`; `npo_from_geometry = (ap / (PI/4·dpo²)).max(10).min(100_000)`.
  - D1 forensics: at failures npo_visual was CORRECT (np0=10 clusters → visual 4..9), npo=0 at failure, flat across views, 76% at Df<2.0.
  - Key geometry: np0=10 with fixed dpo 25 → dp/dpo = 0.744 < 1 — absurd geometry where NOT converging is honest (MATLAB also fails 24.6% at np0=10); A1's per-image calibration solved the production path. #434 targets the ESTIMATION (MAPE 149% at np0≤100, mean 24.9 for np0=10, overestimates 199/222), not convergence.
  - From A2: 1272-regime probe found no double-root combos → the root is unique; `!bracket_found` guard rejects golden-section minima.
  - Instruments (gitignored, root clone only): `backend/scripts/phase0_d1_failure_taxonomy.py` (corpus generator + taxonomy; `--sizes 10,100 --limit-size N --fixed-dpo 25.0` for batch-faithful) and `backend/scripts/phase0_a1_batch_perimage_validation.py` (STALE copy pre-650e047: `npo` field uses `r.get("fractal_dimension") and r["n_particles_counted"]` → None/False when df is 0/None, and lacks `df_abs_err` — fix both in my copy). Artifacts in /tmp: d1_full/ (3.1%), d1_full_fixed25/ (19.5%: 887 npo_limit + 579 bisection), a1_full/ (9.3%), a2_full/ (BUILT FROM 0d0c483 pre-revert — NOT current code), a2_ablation/ (only post-revert artifact). For #434 baselines run FRESH from this worktree's build.

- L4 (2026-12-16, environment, T1): maturin build in a fresh worktree must pin the interpreter with `-i <worktree>/.venv/bin/python` — the root venv's maturin otherwise resolves Homebrew's python 3.15 while the venv is 3.14, and the cdylib link fails with exit 101. Needs PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 (the documented suite flag). Install with `uv pip install --python .venv/bin/python` (uv venvs have no pip).

- L5 (2026-12-16, T1 Phase 0 findings — scale protocol artifact + regime change):
  - **The #433 corpus instruments (D1/A1/A2) declare a scale that is NOT the render's true scale.** They draw px/100nm from the study's per-size range, but `create2DImages.m:90` shows the STUDY measured each rendered figure's true px-per-unit (`escala = AxPosPix(3)/xsize·xresol/xres`) and converted via the primary radius. Engine coordinates are in PRIMARY-RADIUS units (radii == 1.0; Dp0=25 → 12.5nm/unit); the study's values close exactly (np0=100: 1200px/28.5u/12.5nm·100 = 336 ≈ median 335 ✓).
  - **Measured impact** (probe `probe_434_mechanism.py`, np0=100 view az60/el60): true render scale 188 px/100nm vs drawn 432.9 → lengths shrink ×2.3 → rg 29.3nm instead of 71nm → the npo fixed point collapses (npo=7 at drawn vs 49 at TRUE, dpo=25). The full corpus MAPE story measured at the drawn scale is an artifact.
  - **The seed list is NOT the cause** (issue's hypothesis refuted for current code): at fixed dpo the outer loop converges to the same fixed point from every seed (50/100/200 included). The issue's 149%-overestimation premise was PRE-A1 (fixed dpo, old code); A1/A2 changed the regime.
  - **Current state at TRUE scale** (smoke, 4 clusters × 31 views, TRUE-scale instrument `phase0_434_np0_estimation.py`): S1 MAPE 33.1% — np0=10 at 19.7% (ratio 0.80), np0=100 at 46.6% (ratio 0.53), zero failures. The remaining S1 problem is MID-SIZE underestimation (np0~100), not small-N overestimation.
  - **Mechanism**: the per-image calibration aligns npo to npo_visual, and the visual detector undercounts overlapping primaries (visual 40-49 for np0=100); the npo fixed point at TRUE dpo also lands at ~0.5·np0. Production npo ≈ npo_visual dressed through the dpo sweep.
  - **Open question for T2**: is our npo fixed point faithful to `buscafractal2012.m` at the same inputs (npo=49 vs the study's MATLAB ~30% MAPE at np0≤100)? The direct port comparison (Python port of buscafractal fed the same Ap/dp/dpo) is the next T1 step.

- L6 (2026-12-16, T1 — the decisive faithfulness check, `probe_434_buscafractal_port.py`): a verbatim Python port of buscafractal2012.m (prefactor Akf/Bkf/Ckf via alfa/beta/mu, sign sweep 1:0.05:3, bisection incr 1e-5, smallest root) + dimfrac2012.m's granulado-Si outer loop (first call npo=1e6, re-feed, |df1-df2|<1e-4, max 50), fed the SAME image-derived inputs (Ap from the PIXEL_MIN..PIXEL_MAX mask, radio_giro 2D, the same 3D correction, dpo=25, TRUE scale), REPRODUCES the engine's npo: np0=10→5.5 vs 6; np0=100 Df1.8→55.5 vs 55; np0=100 Df2.1→60.9 vs 60. **The engine is faithful to the MATLAB algorithm. The ~46% np0=100 underestimation is the model's shared behavior, not a port bug.** Caveat: the port uses the engine's |kf| floor convention for Jf (MATLAB-literal would go complex in the kf<0 notch — the notch has no roots per A2, so root-finding is unaffected).

- L7 (2026-12-16, T1 — full TRUE-scale corpus, /tmp/np0_true_base, 7161 projections): S1 aggregate MAPE 45.7% (np0=10: 28.0%, np0=20: 36.4%, ..., np0=100: 55.1%), S2 78.7% (ratio 0.21), mid 67.6%. Systematic UNDERESTIMATION everywhere (mean ratio 0.72 at np0=10 declining monotonically to 0.20 at np0=1000; over% = 0.0 at every size). Near-zero failures (6/7161: 5 legit npo_limit, 1 other) — the TRUE-scale protocol nearly eliminates the failure classes the drawn-scale corpus measured.
  - The A1 calibration is NOT the driver at TRUE scale: fixed-dpo 25 (no autocal) gives the same ratios (np0=100: 0.45 both; np0=10: 0.79 fixed vs 0.72 cal) — the fixed point of the npo map itself lands there.
  - Resolution-invariance verified: the same cluster rendered at 512px vs 1200px (TRUE scale declared per render) gives npo 6/5 (np0=10) and 49/48 (np0=100), rg identical — render size is NOT a confound; the study's 1200px protocol is not the gap either.
  - The study's absolute profile (np0=10 → 2.49x overestimate, np0=1000 → 732 = ratio 0.73) is NOT reproducible under ANY protocol constructible from the repo (drawn scale, TRUE scale, fixed dpo, A1 cal, 512px, 1200px). Its provenance (MATLAB-rendered 1200px TIFs, study-measured scales, the app version at study time) is not in the repo.

- L8 (2026-12-16, T1 CONCLUSION — the contract needs an owner decision): (1) the issue's premise is refuted: the seed list is not causal (same fixed point from every seed), and the 149% overestimate was pre-A1 code + the drawn-scale artifact; at TRUE scale current code UNDER-estimates. (2) MATLAB parity in estimation is PROVEN in the strongest sense: a verbatim port of buscafractal2012.m + dimfrac2012.m's outer loop reproduces the engine's npo within 1-9% on identical inputs — our estimation IS MATLAB's estimation on the same images, so at TRUE scale BOTH engines score the same S1 45.7%. (3) The absolute gates (S1 ≤35%, S2 guard 19-28%) reference the study's protocol, which is unreproducible from repo evidence. Per AGENTS.md (contract change needs new approval): stopped before T2; decision options presented to the owner: (A) close as overtaken-by-evidence + evidence comment (+ optional new issue for the model-level overlap undercount, which is shared with MATLAB), (B) rescope the gates to a reproducible TRUE-scale protocol with new numbers, (C) pursue a model/app change to beat the model's own undercount (new science: overlap correction beyond zp).
