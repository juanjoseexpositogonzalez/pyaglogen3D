# #351 — Las dos ventanas: publicar la aplicada y nombrar las distintas

Contrato aprobado en la issue [#351](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/351).
**Decisión de la persona (2026-11-18): (a) + (b) juntas, y (c) fuera de este paso.**

## Los hechos verificados que encuadran el problema

1. El backend **le pasa** la ventana al engine (`run_windowed_bc(..., result.effective_levels, ...)` →
   `derive_fit_window`, criterio **D2**), no la recibe.
2. El **Df que se ve por defecto** es el **legacy** (`metrics["box_counting"]`); el windowed va aparte
   en `metrics["box_counting_windowed"]` y **sí se muestra** en `FractalAnalysisTab` con su `bc_delta`.
3. Desde #350 el engine publica la ventana que **realmente aplicó** (`fit_window`) y su origen
   (`window_source`), también en el camino legacy. Ese era el dato que faltaba.
4. `metrics` es un `JSONField` que el serializer expone tal cual: publicar es añadir claves donde se
   construye el dict.

## Specs

**S1 (a).** El bloque `box_counting` —el del Df que se muestra— incluye `fit_window` y
`window_source`, tomados del resultado del engine. Para el Df legacy, `window_source` es
`"legacy"` y la ventana es la que el ajuste robusto usó, traducida a la secuencia efectiva.

**S2 (b).** El bloque del camino windowed publica además **`requested_window`** (la ventana que se le
pidió al estimador, hoy en `fit_window_used`). **`fit_window_used` se conserva** para los registros
ya guardados: la UI lee `requested_window ?? fit_window_used`. No se renombra de forma destructiva
porque hay histórico que no se puede migrar.

**S3.** La UI del análisis muestra la ventana y su origen junto al Df, y en la pestaña del batch se
distingue **pedida** de **aplicada** cuando el camino windowed está en juego.

**S4.** **Ningún número cambia**: `dimension`, `r_squared`, `std_error`, `bc_delta` y los Df
históricos idénticos. Testigos de valor antes y después.

**S5.** Un registro histórico sin los campos nuevos sigue renderizando: no aparece `undefined`,
`NaN` ni «(null, null)». Es el caso que más importa, porque la base ya tiene filas viejas.

## Tasks

| ID | Qué | Specs | Ruta |
| --- | --- | --- | --- |
| W1 | Backend: `fit_window` + `window_source` en el bloque legacy; `requested_window` en el windowed, conservando `fit_window_used` | S1, S2 | `backend/apps/simulations/tasks.py` |
| W2 | Backend: testigos de que los números no cambian y de que los bloques viejos siguen leyéndose | S4, S5 | `backend/apps/simulations/tests/` |
| W3 | Frontend: tipos, tarjeta del análisis y pestaña del batch con pedida/aplicada | S3, S5 | `frontend/src/lib/types.ts`, `frontend/src/components/analysis/BoxCountingAnalysis.tsx`, `frontend/src/components/batch/FractalAnalysisTab.tsx` |

## Fuera de alcance, explícito

- **(c) no se hace**: el Df que se muestra **sigue siendo el legacy**. Cambiarlo a windowed es una
  decisión científica aparte, con su propio tratamiento de los históricos.
- No se toca el engine: ya publica lo necesario desde `97d1b00`.
- No se migran datos: se añaden claves y se conserva la vieja.

## Log

**L1** (decisión de la persona, verbatim): «Confimo tu recomendación» — sobre (a)+(b) juntas y (c) fuera.

**L2** (por qué (a) resuelve el problema real): un Df sin la ventana sobre la que se leyó no se puede
comparar entre corridas ni auditar; y el engine ya sabe cuál usó. Publicarla **no mueve el número**,
que es lo que permite hacerlo hoy y no en tres meses.

**L3** (por qué (b) no es cosmético): `fit_window_used` (lo pedido) y `fit_window` (lo aplicado)
pueden coincidir en el camino windowed y **no existir** en el legacy. Dos momentos distintos del
flujo con el mismo nombre es exactamente cómo se pierde la auditoría.

**L4** (por qué no se renombra `fit_window_used`): la base tiene filas con esa clave y el repo no
migra datos de análisis por un renombre. Se añade `requested_window` y la lectura cae al viejo.