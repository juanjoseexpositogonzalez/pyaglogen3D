# #493 — corpus before/after (FRAKTAL 2012, Ckf fix)

`docs/validation/493/` — validation of the `Ckf` fix (`5d7494a`, PR of #493).
Companion deliverables §1 (`referencia_matlab.txt`), §4 (`trazabilidad.md`)
and §5 (`auditoria_port.md`) belong to the fix branch. §3 (`recalculo_*`)
and §6 (`correo.md`) are blocked / drafted, see the end of this file.

## Method

- **Corpus**: the reproducible #433 D1 corpus — 242 tunable-CC agglomerates
  (22 sizes × 11, `np0` 10..1000, target Df 1.5..2.5, `kf ~ N(1.3, 0.2)`,
  Dp0 = 25 nm, sintering delta = 1.0) × 31 projections (`az × el 0:30:150`,
  break `az=90`) = **7 502 cases**, deterministic seed 20261212, rendered once
  through the app's matplotlib path (`scripts/phase0_493_corpus.py`, cache in
  `/tmp/corpus_493`).
- **Route**: the **batch per-image** path
  (`analyze_fraktal_batch_per_image_scale`, `autocalibrate_dpo=true`,
  `dpo_hint=25`, `algorithm=granulated_2012`) — the route #433's 691 failures
  came from. (Its `Granulated2012Params::default()` runs with **delta = 1.1**,
  `correction_3d = false`, `npo_limit = 5`, `escala = 100`. `delta_sim = 1.0`
  records the corpus generation condition; `delta = 1.1` is the value that
  enters `Ckf`.)
- **Wheels**: `antes` = develop `341bbe6`; `despues` = fix `5d7494a`;
  `sin_barrido` = `5d7494a` + the pre-#445 pre-cut restored (the
  `df_min_valid` scan from 3.0 downward in `granulated_2012.rs`), i.e. the
  #433 A1 search window without the full [1,3] sweep.

## Columns

`corpus_antes_despues.csv` (7 502 rows) and `corpus_691_sin_barrido.csv`
(677 rows + the same columns + `*_sin_barrido`):

`id, cluster_id, npo(=np0), delta(=1.1), delta_sim(=1.0), target_df, px_per_100nm,
estado_*, motivo_*, razon_*, df_*, kf_*, dpo_*, npo_contado_*, grupo_691`

`estado` ∈ {success, failed}; `motivo` = engine message; `razon` =
`failure_reason` enum (`no_sign_change` or empty).

## Results

| | antes (341bbe6) | después (5d7494a) |
| --- | --- | --- |
| success | 7 500 | 7 483 |
| failed | 2 (both `npo < npo_limit`, legitimate) | 19 = 1 `npo < npo_limit` + 18 `no_sign_change` (11 bisection, 7 Df outside 1.0–3.0) |
| transitions | — | **17 success → failed, 0 failed → success** |

Deltas over the 7 483 cases that succeed in both (fix minus before):
`df` median **−0.088** (p5 −0.402, p95 +0.243, min −0.544, max +0.515);
`kf` median **+0.207** (p5 −0.498, p95 +1.297, min −0.948, max +1.649).

### The `grupo_691`

The historical «691 residual failures (all at np0 >= 125)» is a number in a
code comment of #433; it is **not reproducible exactly** on a regenerated
corpus with today's engine (#450 Akf, #451 Rg changed the analysis since).
Rebuilding the A1 state with the historical wheel (`0d2d63a`) on this corpus
gives **679 failures, 677 of them with `np0 >= 125`** → `grupo_691` flags
those **677** cases (the criterion is the A1-equivalent failure set at
`np0 >= 125`, not the literal number 691).

### `sin_barrido` over the 677 (hypothesis test)

**677/677 converge** with the fix and the pre-cut restored (mean df 1.538,
identical to the fix with the sweep; with the bug they averaged 1.92).
So the negative notch of the kf polynomial — caused by the inflated `Ckf` —
was the symptom, and the full-range sweep of #433 was carrying that class of
failures rather than the prefactor being right.

### `sin_barrido` over the WHOLE corpus (7 502 cases, closes the scope)

The same pre-cut + fix run was repeated over **all 7 502 cases** (not only the
677): **7 483 success / 19 failed — the same 19 cases as with the sweep — and
max |Δdf| = 0.0 over the cases that converge in both**. With the corrected
`Ckf` the pre-cut and the full sweep are bit-identical on the whole corpus, so
the #433 safeguard has no work left anywhere in it (removal remains the
owner's decision; the evidence covers the full corpus, not just the 677).

Reproducibility files: `precut_restaurado.patch` (applies to `5d7494a`,
restores the `df_min_valid` pre-cut) and `grupo_691_fallos_a1.csv` (the 679
failures of the historical-A1 wheel `0d2d63a` on this corpus, 677 of them at
`np0 >= 125` — the `grupo_691` derivation). `corpus_antes_despues.csv` carries
the `*_sin_barrido` columns for all 7 502 rows.

### The 17 new failures

Cases that converged with the inflated prefactor and fail honestly with the
fix (and also fail **without** the sweep: 0/17 converge — there is no root in
[1,3], so `failed` is the honest answer and the sweep was not saving them
either):

| id | np0 | target_df | px/100nm | df_antes | kf_antes | motivo_despues | sin_barrido |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `c003_n10_df2.1_v13` | 10 | 2.1 | 991.6 | 2.126 | 2.219 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c016_n20_df2.5_v12` | 20 | 2.5 | 489.3 | 2.113 | 2.358 | Bisection method failed to converge | failed |
| `c016_n20_df2.5_v13` | 20 | 2.5 | 776.4 | 2.131 | 2.273 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c016_n20_df2.5_v18` | 20 | 2.5 | 591.1 | 2.132 | 2.296 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c021_n20_df2.4_v00` | 20 | 2.4 | 556.0 | 2.135 | 2.369 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c021_n20_df2.4_v01` | 20 | 2.4 | 844.9 | 2.112 | 2.265 | Bisection method failed to converge | failed |
| `c026_n30_df2.3_v00` | 30 | 2.3 | 682.2 | 2.126 | 2.295 | Bisection method failed to converge | failed |
| `c026_n30_df2.3_v19` | 30 | 2.3 | 708.2 | 2.112 | 2.235 | Bisection method failed to converge | failed |
| `c026_n30_df2.3_v20` | 30 | 2.3 | 296.0 | 2.154 | 2.374 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c027_n30_df2.5_v06` | 30 | 2.5 | 295.2 | 2.109 | 2.412 | Bisection method failed to converge | failed |
| `c027_n30_df2.5_v12` | 30 | 2.5 | 773.7 | 2.150 | 2.437 | Fractal dimension outside valid range (1.0-3.0) | failed |
| `c032_n30_df2.4_v02` | 30 | 2.4 | 581.9 | 2.110 | 2.460 | Bisection method failed to converge | failed |
| `c032_n30_df2.4_v29` | 30 | 2.4 | 641.5 | 2.110 | 2.368 | Bisection method failed to converge | failed |
| `c054_n50_df2.4_v02` | 50 | 2.4 | 402.8 | 2.115 | 2.564 | Bisection method failed to converge | failed |
| `c071_n70_df2.5_v23` | 70 | 2.5 | 284.0 | 2.118 | 2.410 | Bisection method failed to converge | failed |
| `c093_n90_df2.5_v13` | 90 | 2.5 | 407.0 | 2.109 | 2.583 | Bisection method failed to converge | failed |
| `c115_n125_df2.5_v20` | 125 | 2.5 | 230.5 | 2.110 | 2.579 | Bisection method failed to converge | failed |

## Single route (footnote, not the group's route)

The D1 script's own route (`fraktal_granulated_2012` with the 4-dpo
per-image sweep, `delta=1.0`, `correction_3d=true`) gives on the same corpus:
develop 7 185 success / 317 failures (`Bisection method failed to converge`);
historical A1 wheel 229 failures (the 3.1% "single con autocalibración" row of
#433). That route is not where the 691 came from and is reported only for
completeness (`/tmp/corpus_493/analysis_*_batch` vs `analysis_develop.jsonl`).

## Blocked deliverables

- **§3 `recalculo_fraktal_2012.csv` + `recalculo_resumen.md`** — BLOCKED: no
  Postgres with data locally (port 5433 connection refused), no dump, no
  production credentials. `recalculo_resumen.md` records the BLOCKED status
  and the ready method (select by date + algorithm, never by `engine_version`
  which is the constant «0.1.0»); `recalculo_fraktal_2012.csv` does not exist
  until a dump is available. Deltas to expect from the corpus: median ddf
  −0.088, dkf +0.207.
- **§6 `correo.md`** — drafted here (no verified mail tool in either session):
  the owner sends it to jjeg1979@gmail.com.
