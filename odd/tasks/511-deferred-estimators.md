# 511 — Deferred fractal estimators for a study, in the fractal-analysis summary and the CSV

Objective: issue #511 (contract). Branch `feat/511-deferred-estimators` from develop dcefa03 (contains #510).
Delivery: chained PRs to develop, each < 400 changed lines (AGENTS.md). Runners: pytest (backend), vitest (frontend).

## Specs

- **S1 — Action.** «Nueva acción `POST studies/{id}/run-fractal-estimators/` con el cuerpo `{"estimators": [...], "force": false}`. Los nombres son los mismos y se validan igual que en #510.»
- **S2 — Skip.** «Recorre las simulaciones `completed` del estudio. Salta las que ya tienen guardado `metrics["fractal_estimators"][<nombre>]` para cada estimador pedido, salvo que `force=true`.»
- **S3 — Threshold.** «Mismo umbral de ejecución que `run-box-counting`: con 30 simulaciones o menos responde 200 con el resultado; con más devuelve 202 y lanza una tarea Celery.»
- **S4 — Status/cancel.** «Estado y cancelación con la misma forma que los de BC: `run-fractal-estimators/status` y `run-fractal-estimators/cancel`.»
- **S5 — Own claim.** «El claim de la tarea va en campos `fractal_estimators_task_*` propios. **No se reutilizan** los de BC, para que las dos tareas puedan convivir sin pisarse.» Decision (persona, 2026-12-30): lightweight claim — lease + supersede an expired claim, no legacy adoption, no same-id recovery, with its own PostgreSQL lock witness for concurrent admission.
- **S6 — Same function.** «Cada simulación se procesa con la misma función de #510, así que el resultado es idéntico en los dos caminos.»
- **S7 — Summary.** «`fractal_analysis_summary` añade por configuración estos estimadores: `ph0`, `ahlfors_Q`, `ahlfors_regularity_ratio`, `correlation`, `sandbox` y `lacunarity_mean`, con `_estimator_stats`. Las negativas se cuentan en `errors`.» «**No se elige ningún estimador como «correcto»**».
- **S8 — CSV.** «`export_csv` añade una columna por estimador guardado: `PH0_Df`, `PH0_StdError`, `Ahlfors_Q`, `Ahlfors_Ratio`, `Corr_Df`, `Sandbox_Df` y `Lacunarity_Mean`.» «Las columnas aparecen si **alguna** simulación completada tiene ese estimador» «Una celda sin medición o con negativa va vacía.»
- **S9 — Frontend.** «`FractalAnalysisTab` muestra las distribuciones nuevas y ofrece un botón «Run fractal estimators» con la selección de estimadores y `force`.»
- **S10 — Spec.** «Se añaden los requisitos de la acción, el resumen y el CSV, en la capability `batch-box-counting` o en una nueva capability `batch-fractal-estimators`» following rules 1–8.
- **S11 — Tests.** «procesa solo lo que falta. Con `force` recalcula todo. Devuelve 202 a partir de 31 simulaciones. El estado y la cancelación funcionan. Con un nombre inválido devuelve 400. Un BC y unos estimadores en marcha a la vez no se pisan el claim.» «En un estudio sin estimadores, la salida queda **byte a byte igual** que hoy.» «`run-box-counting`, su estado y su cancelación no cambian.»

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S2, S5, S6 | inline | done | 835fd37 |
| T2 | S1, S3, S4, S5, S11 | inline | done | f52af93 |
| T3 | S7, S8, S11 | inline | done | 904d7b7 |
| T4 | S9 | inline | done | f6a3d92 |
| T5 | S10 | inline | done | (this commit) |

- T1: model fields + migration 0011; per-name merge of stored blocks; `run_fractal_estimators_for_study` loop; Celery task with claim/finish/burial.
- T2: view actions (run / status / cancel) + urls + tests + PG lock witness + ci.yml.
- T3: summary keys + CSV columns + tests.
- T4: FractalAnalysisTab button + distributions + api/types + tests.
- T5: OpenSpec change `511-deferred-estimators` (new capability `batch-fractal-estimators`).

## Log

- **L1 (2026-12-29, issue #511 body):** «…y habría que añadir Ahlfors y demás también, tanto en el momento de simulación, como después (en diferido, igual que el Box Count)»
- **L2 (2026-12-30):** persona: «arranca». Explorer map: the BC deferred dispatch is ~1350 lines (lease, recovery, legacy adoption, backend reservation, PG witnesses). Question asked; persona chose «Claim ligero (Recomendado)».
- **L3:** Finding — `run_fractal_estimators_if_configured` replaces the whole `metrics["fractal_estimators"]` dict; a deferred run needs a per-name merge so it keeps blocks it does not recompute.
- **L4 — T1 (835fd37):** RED = import errors on the new symbols; GREEN 19 tests (skip, merge, force, same block as inline, work set, broken geometry, soft limit, progress, worker claim/ignore/finish fence/burial/revocation scope, BC claim untouched). #510 + BC suites 126 passed; mypy 1642 = develop.
- **L5 — T2 (f52af93):** API tests 34 (validation 400s with no claim, sync 200, skip/force, 202 at 31, 409 on live claim on both paths, supersede of expired/ended claims, 503 on publish failure, status per state, 404s, 403 for another user (the viewset's permission gate answers before the action, as for every study action), cancel + revoke after commit, coexistence with BC). PG witnesses 3 in an own throwaway container (`pg-511-witness`, port 55511): RED proven — removing `select_for_update` from admission fails the two-producers witness. Added to `ci.yml`. Backend 2453 passed / 8 skipped.
- **L6 — T3 (904d7b7):** 8 tests; existing summary/CSV/locale tests unchanged. Backend 2461 passed.
- **L7 — T4 (f6a3d92):** RED = missing module; GREEN 8 tests (panel: disabled until picked, storage-order body + force, async poll to done, cancel in flight, error; tab: stored panels only, today's panels kept, refresh after run). Frontend 149 files / 1771 tests; type-check clean; lint 0 errors.
- **L8 — T5:** `openspec/changes/511-deferred-estimators` (new capability `batch-fractal-estimators`, 5 ADDED requirements; no MODIFIED so rule 8 does not apply). `openspec validate --strict` valid.
- **L9 — Judgment day (184105c vs dcefa03):** A approve, B request_changes. Confirmed by both: a box-counting run in flight with the estimators run wrote its start-of-loop `metrics` snapshot back and erased stored estimator blocks (A WARNING, B HIGH); the panel lost an in-flight run on remount/reload and kept polling after unmount (both WARNING). Single-judge: no refresh after a failed run (A), the 400 named `fractal_estimators` for the `estimators` key (B). Info only: the ≤30 sync path takes no claim (mirrors box counting). Persona chose «Todo lo barato (Recomendado)». Fixes: the box-counting loop re-reads `metrics` before writing and changes only its own keys (RED: the new race test fails on the previous loop; BC-related suites 165 passed unchanged); the panel picks up a `processing` run on mount with progress and Cancel, aborts polling on unmount (RED: both new tests fail on the previous panel), refreshes after a failure; the 400 names `estimators`. The existing tab tests reused one mocked `Response` for every call; the harness now returns a fresh one per call (assertions unchanged). Backend 2462 passed; frontend 149 files / 1773 tests; PG witnesses 8 passed; ruff 274, mypy 1642 = develop.
