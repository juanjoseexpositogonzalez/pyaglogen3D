# #341 — Auto-selección de dimers con Df alto

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#341](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/341)
(`status:approved`, 2026-11-16). Gate: si `needsDimers(target_df, target_kf)` es
verdadero, el seed type queda en `dimers` **aunque se haya elegido a mano**, en el
formulario individual y en el batch. Revierte a propósito la mitad de #311.

## Specs

**S1.** Con `target_df = 2.7` y `target_kf = 1.3`, sin tocar el desplegable: el control
muestra `dimers` **y el payload que sale lleva `dimers`**. Testigo de regresión: hoy ya
se cumple (`SimulationForm.tsx:829-833`).

**S2.** Con `target_df = 2.7` y `target_kf = 1.3`, tras elegir `monomers` **a mano**: el
desplegable vuelve a `dimers`, queda **deshabilitado**, y **el payload enviado lleva
`dimers`**. El testigo mira el cuerpo del request, no el estado interno.

**S3.** Con `target_df = 2.6`, o con `target_kf = 1.2` y `target_df = 2.7`: `monomers` se
respeta, el desplegable queda **habilitado** y **no** aparece el aviso.

**S4.** *(enmendada por L7)* En el batch, un barrido cuyo gate se cumple y cuya variación de
seed type **no incluye `dimers`** (sea `monomers`, `trimers` o una mezcla): la variación
**contiene `dimers`**. Los chips en conflicto quedan bloqueados mientras el gate los sostiene,
y marcar otro chip no puede soltar el `dimers` retenido en silencio.

**S7.** El gate decide sobre **el kf que el request lleva**, no sobre el slider. Con
distribución `fixed`, ese valor es el de la distribución; sin distribución, el slider; con una
distribución **abierta** (`normal`/`uniform`) el gate se **abstiene** y no fuerza nada, porque
no puede afirmar que el kf que viaja respete el piso. El mismo valor alimenta el gate y el
payload, y los testigos afirman `parameters.target_kf`.

**S5.** El aviso dice que la selección **se cambió**, no que se recomienda. Los números
medidos se conservan.

**S6.** Ningún testigo afirma el comportamiento viejo ("touching the dropdown wins over
the default"). Si alguno lo fija, se actualiza o se retira en este PR.

## Tasks

| ID | Qué | Specs | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | `DIMERS_ADVICE` pasa de recomendación a cambio explicado | S5 | `frontend/src/lib/seedTypeAdvice.ts` | — |
| T2 | Form individual: pisar siempre + deshabilitar en rango | S1, S2, S3, S6 | `frontend/src/components/forms/SimulationForm.tsx` + tests | — |
| T3 | Batch: seleccionar dimers en el sweep en vez de solo avisar | S4 | `frontend/src/components/batch/BatchSimulationForm.tsx` + tests | — |
| T4 | Checks: `npm test`, `npm run lint`, `npm run type-check` | S1-S6 | `frontend/` | — |

## Log

**L1** (pedido de la persona, verbatim): «Vamos por 332, la corrección de los dímeros
entró. Apunta para implementar en una issue que si la Df es tal que se recomienda usar
dímeros, que se seleccionen automáticamente»

**L2** (decisión de producto, verbatim): «Pisar: dimers siempre, aunque lo haya elegido a
mano»

**L3** (alcance, verbatim): «Sí: form individual + batch en la misma issue»

**L4** (aprobación, verbatim): «Apruebo #332 y #341»

**L5** (medición previa, `seedTypeAdvice.ts`): gate en Df 2.7 con kf ≥ 1.3 — medido con
los defaults del producto (N=100, kf 1.3, seed 42): monomers 2.526 / 2.515 / 2.362 /
2.493 / 2.479 contra dimers 2.465 / 2.669 / 2.745 / 2.857 / 2.907 en targets 2.5–2.9. El
gate **no se revisa** en este trabajo.

**L6** (estado de partida, medido en `develop` = `87ec4f3`): el form individual **ya**
cambia el `Select` a `dimers` cuando no se tocó el desplegable; lo que falta es el caso de
elección manual (S2) y el batch entero (`BatchSimulationForm.tsx:445,718`).

**L7** (enmienda de contrato tras el judgment day, aprobada por la persona, verbatim):
«Extender: match con el formulario individual». S4 pasa de `monomers`-only a **cualquier
variación sin `dimers`**: el batch no puede ser más indulgente que el formulario individual,
y dos jueces ciegos coincidieron en que la asimetría es visible para el lector (JD-A-001,
JD-B-003).

**L8** (decisión de diseño, JD-A-002 + JD-B-001, ambos *major*): el gate lee `params.target_kf`
(el slider) mientras el payload envía `targetKfDistribution.value`. Un testigo de este PR
(`respects monomers at kf 1.2`) aprobaba S3 mientras el request salía con kf 1.3 — el caso
que la tabla de `seedTypeAdvice.ts` marca como fallo. Se corrige aquí (S7) y **cierra #342**
dentro de este PR, porque un control bloqueado sobre un número que no se envía es peor que el
desvío de alcance.
