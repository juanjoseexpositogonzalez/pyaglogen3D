# #506 — Recalcular los 247 lotes granulated_2012 de producción (Ckf corregido)

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#506](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/506)
(`status:approved`, 2026-12-29). Seguimiento Jira: **AGLO-67**. Rama: `feat/506-recalc-production`.

## Specs

S1 (R1): «R1: el recálculo usa el motor desplegado (post-#493), no una
reconstrucción histórica.»

S2 (R2): «R2: es escritura en producción: se ejecuta con respaldo previo y de
forma trazable (lote, motor, fecha por fila).»

S3 (R3): «R3: quien consulte un lote recalculado ve un aviso de que sus valores
cambiaron por la corrección de Ckf del 2026-12.»

S4 (R4): «R4: evidencia del antes/después conservada en `docs/validation/`
antes de escribir.»

S5 (R5): «R5: las 1816 no convergidas y las 611 que siguen sin converger tras la
corrección se reportan como tales — nunca se imputan.»

S6 (alcance): 247 lotes `granulated_2012` (7922 imágenes, 23 proyectos);
`voxel_2018` y otros cambios numéricos fuera de alcance.

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1, S2, S5, S6 | parent | command `recalculate_granulated_batches` (dry-run por defecto, `--write` explícito, `--batch-id`/`--project-id`, reporte antes/después por imagen y totales) + migración 0016 (`recalculated_at`/`recalc_reason`) |
| T2 | S3 | parent | aviso en `batch_list_view`/`batch_detail_view` (`recalculated_at`/`recalc_reason` en el payload) + tests del notice |
| T3 | S2, S4 | parent (operación) | coordinar respaldo + ejecución en producción con el propietario — nunca sin su orden explícita |
| T4 | S4 | parent (operación) | evidencia del dry-run productivo conservada en `docs/validation/506/` |

## Log

- L1 (2026-12-29, propietario): «aprobados de 506 a 508. Y vamos a implmenetar».
- L2 (2026-12-29, evidencia de implementación T1+T2): RED 5/5 (campos y command
  inexistentes) → GREEN. Command recalcula con `aglogen_core` desplegado
  (S1), reutiliza los inputs persistidos por fila (variante + escala per-image
  con fallback al broadcast, igual que `reanalyze_failed_images` y el script
  `validation_493_recalc.py`), estampa `engine_version` por fila (regla #508)
  y `recalculated_at`/`recalc_reason` por lote (S2). Dry-run por defecto con
  reporte antes/después por imagen (S4); `--write` explícito. Las no
  convergidas se reportan `still_failed`/`gained_df`/`lost_df`, nunca imputadas
  (S5). Suite 1242 passed; mypy 1642 sin delta; ruff limpio en lo nuevo.
- L3 (2026-12-29, entorno): el worktree nuevo necesitó wheel del engine;
  `uvx maturin build` con el `build.rs` de #508 hornea `version() == 0.2.0`.
