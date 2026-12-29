# #507 — Retirar la salvaguarda de barrido de #433 (pre-cut restaurado)

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#507](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/507)
(`status:approved`, 2026-12-29). Seguimiento Jira: **AGLO-68**. Rama: `feat/507-precut-sweep`.

## Specs

S1 (R1): «R1: el retiro va en su propio cambio/PR, citando esta evidencia en la
descripción.» — la evidencia es la de `docs/validation/493/`: corpus sintético
completo (7502 casos) pre-cut vs barrido **bit-idénticos** con la corrección
(mismos 19 fallos, diferencia máxima en Df de 0.0); grupo histórico 677/677
convergen con pre-cut; los 17 que dejan de converger no convergen con ninguno
de los dos métodos (no hay raíz en [1, 3]).

S2 (R2): «R2: la suite del motor (`cargo test -p aglogen-engine --release`)
verde, incluidos los tests de #433 adaptados al comportamiento esperado actual.»

S3 (R3): «R3: si algún test de #433 verificaba el barrido como comportamiento,
se retira junto con la salvaguarda — no se deja test muerto.»

S4 (alcance): solo el solver de `buscafractal2012` del engine; sin tocar
bindings Python ni backend.

## Tasks

| ID | Specs | Route | Commit |
| --- | --- | --- | --- |
| T1 | S1, S4 | worker | `fix(engine): remove the #433 full-range sweep, restore pre-cut` |
| T2 | S2, S3 | worker | (parte de T1: tests de #433 adaptados/retirados, suite verde) |

## Log

- L1 (2026-12-29, propietario): «aprobados de 506 a 508. Y vamos a implmenetar»
  — aprobación de #506/#507/#508 tras las decisiones del §6 de #493 registradas
  en AGLO-61 (comentario 10120). Evidencia bit-identidad: PR #495
  (`docs/validation/493/`, incl. `precut_restaurado.patch`).
