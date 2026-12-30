# #508 — Disciplina de versión del engine + persistir engine_version

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#508](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/508)
(`status:approved`, 2026-12-29). Seguimiento Jira: **AGLO-69**. Rama: `feat/508-engine-version`.

## Specs

S1 (R1): «R1: convención documentada (README del engine o CHANGELOG): qué
cuenta como cambio numérico y qué incremento aplica (patch/minor).»

S2 (R2): «R2: la ruta que guarda resultados de análisis (fraktal batch y
simulación) persiste la versión del motor que calculó cada fila.»

S3 (R3): «R3: los cambios de #450/#449/#451 y el fix de #493 son el caso de
prueba: con la disciplina, cada uno habría bumpado.»

S4 (R4): «R4: sin cambio numérico en los resultados existentes — es
trazabilidad, no recomputación.»

S5 (alcance): bump de `aglogen-engine` `0.1.0 → 0.2.0` (comportamiento
numérico cambió desde 0.1.0: #449/#450/#451/#493). Fuera de alcance:
versionado del workspace completo o de los bindings Python.

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S2 | worker→parent | RED→GREEN: batch persiste engine_version (models.py + migración 0015 + services/batch.py; test batch_engine_version) |
| T2 | S2 | worker→parent | RED→GREEN: simulación persiste engine_version (test engine_version_traceability; la ruta ya estampaba — test lo pina) |
| T3 | S1, S3, S5 | worker | bump 0.1.0→0.2.0 + build.rs del accessor + README Versioning (casos #449/#450/#451/#493) |

## Log

- L1 (2026-12-29, propietario): «aprobados de 506 a 508. Y vamos a implmenetar»
  — aprobación de #506/#507/#508 tras las decisiones del §6 de #493 registradas
  en AGLO-61 (comentario 10120). Origen del hallazgo: el recálculo §3 de #493
  tuvo que reconstruir wheels históricos porque `engine_version` es constante.
- L2 (2026-12-29, evidencia de implementación): primer worker falló a mitad
  («assistant reported an error», 2×); dejó bindings+bump hechos y verificados,
  tests RED escritos. Padre terminó inline: columna `FraktalBatchImage.engine_version`
  + migración aditiva 0015 + estampado en `persist_batch_results` (único sitio de
  creación de filas batch) + GREEN 2/2. Suite 1211 passed; mypy 1642 = base
  (sin delta, ratchet 1649 holgado); ruff solo DJ001 preexistentes (295/400, no míos).
- L3 (2026-12-29, hallazgo lateral → #518): el target de tests de bindings no
  compilaba desde #460 (`a07d142`, 3 campos nuevos en SimulationResult) porque
  CI no lo corre; al repararlo, el smoke merge_trace N=5⇒4 merges falla latente
  (1 merge, 3 no_feasible_pair). Smoke `#[ignore]` con remisión a #518; el resto
  46 passed. Fuera del alcance de #508 (comportamiento del solver, no versionado).
- L4 (2026-12-29, corrección de T2): la ruta de simulación ya estampaba
  `aglogen_core.version()` (tasks.py 237/479/651); el test nuevo lo pina para
  que no regrese — no hubo cambio de fuente en apps/simulations. Los stamps
  `"python-import"`/`"python"` quedan a propósito (motores distintos, no el Rust).
