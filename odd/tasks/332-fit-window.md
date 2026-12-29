# #332 — El box-counting no elige ni publica la ventana de ajuste

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#332](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/332)
(`status:approved`, 2026-11-16). Seguimiento Jira: **AGLO-15**.

El número depende de la ventana más que de cualquier otra decisión: la misma nube da entre
**1.03 y 2.45** cambiando solo la ventana, y la app usa la que da el número más alto.

## Specs (criterio de aceptación, enmendado por L7: publicar la ventana, sin promesa de ±0.20)

**S1.** *(hecho)* El diagnóstico corre sobre una nube del motor y sobre la alfombra de Sierpinski
y **reproduce la tabla** de pendientes locales por nivel del cuerpo de la issue. Entregado en
D1 y verificado en dos corridas independientes.

**S2.** *(enmendada y LACKEADA en L9)* Existe una **función pura** (testeable) que devuelve la ventana elegida dado un conjunto de conteos, con sus **casos límite** (2 niveles, curva monótona, curva saturada). **Criterio: R5 del diagnóstico** — ventana sobre los índices efectivos `1..=último` (excluye solo la transición de saturación del índice 0) cuando hay ≥3 niveles desde el índice 1; si no los hay, devuelve la ventana actual **y una marca de no fiable**. El criterio se eligió midiendo cinco reglas, no inventando.

**Evidencia de la elección** (nubes del motor, max y media de |Δ|): R5 **0.359 / 0.185** — la mejor de las cinco, y su media mejora la del propio oráculo (0.306). R4 (R² ajustado) quedó **refutada**: retrocede a 3 niveles en 14/22 y en fractales el ajuste de 3 puntos da R²=1.00000, así que la penalización por grados de libertad vale cero justo donde vive la degeneración. R5 **rechaza en 9/24** (todas las N=100) y ahí se comporta como el camino actual (0.461): **no puede empeorar nada**. Limitación declarada: 0.372 en `cantor_dust_3d(4)`, cuya curva no es monótona hacia coarse.

**S3.** `FractalResult` **expone la ventana usada** en ambos caminos, y hay testigo de que un
cambio de ventana cambia el número. No depende de qué regla gane.

**S4.** *(nuevo)* La ventana publicada viaja hasta el cliente: la respuesta del API y la UI
muestran sobre qué niveles se ajustó el Df, o el número no se puede comparar entre corridas
ni auditar.

**Lo que NO se promete**: ±0.20. El techo medido es ≈±0.31 con oráculo y ≈±0.35/±0.45 en el
design lockeado.

## Tasks

| ID | Qué | Specs | Ruta | Commit |
| --- | --- | --- | --- | --- |
| D1 | Diagnóstico de la curva local: pendiente por nivel sobre nube del motor y Sierpinski, y evaluación de reglas candidatas de ventana | S1 | `aglogen_core/engine/examples/diagnostics/` + `engine/Cargo.toml` | — |
| T2 | Selector adaptativo de ventana como función pura, con casos límite | S2 | `engine/src/fractal/` | — |
| T3 | Publicar la ventana usada en `FractalResult`, ambos caminos (3D y 2D) | S3 | `engine/src/fractal/`, bindings | — |

**D1 es diagnóstico puro**: no modifica el estimador. T2 y T3 esperan el diseño que salga de D1.

## Restricciones de partida (medidas, no supuestas)

- **Ninguna ventana fija alcanza ±0.20** a N=2000 en todo el rango de Df. Del design lockeado
  en `openspec/changes/archive/2026-10-18-cc-tunable-bc-alignment` (D4): Df 2.5 se queda en
  ≈−0.29…−0.34, y Df ≥ 2.7 apenas admite `start ≤ 1` (4 niveles efectivos). Banda alcanzable
  en el camino opt-in: **≈±0.35 por config / ±0.45 por semilla**.
- El camino windowed **ya existe**: `box_counting_3d_windowed` (`box_counting_3d.rs:147`), con
  validación y semántica de índices inclusivos sobre la **secuencia efectiva**.
- La alfombra de Sierpinski **ya existe**: `sierpinski_triangle_3d(depth)` (`fractals.rs:76`),
  Df conocida 1.893 a 4 capas.
- El patrón para generar nubes del motor está en `bc_vs_sim_real.rs`:
  `run_tunable_cc_internal(TunableCcParams, seed, None)`.
- `BoxCountingResult3D` publica `effective_levels` pero **no la ventana usada**.

## Log

**L1** (pedido de la persona, verbatim): «Vamos por 332, la corrección de los dímeros entró.
Apunta para implementar en una issue que si la Df es tal que se recomienda usar dímeros, que se
seleccionen automáticamente» — de ahí salió #341; #332 es la corrección de la ventana.

**L2** (aprobación, verbatim): «Apruebo #332 y #341».

**L3** (decisión de enfoque, del hallazgo de Fase 0): el selector **no puede ser una constante
ni un rango fijo**. Las ventanas fijas ya están refutadas con evidencia (L4 abajo). La ventana
util depende de `log2 N`, así que tiene que derivarse de **los conteos de esa corrida**.

**L4** (evidencia ya pagada, no repetir): `bc_window_alignment_audit.rs` y
`archive/2026-10-18-cc-tunable-bc-alignment` midieron ventanas fijas `start ∈ {0..5}` ×
`end ∈ {precision-2..precision-4}` sobre Df_target ∈ {1.5…2.9} × N ∈ {100,500,2000} × 3 semillas.
Resultado: techo ≈±0.35/±0.45. Comentado en la issue
(comment 6913456972).

**L5** (orden de trabajo, verbatim): «release a producción primero, luego fase 0 de 332».
El release `develop` → `main` cerró en `ca0029c` antes de arrancar D1.

**L6** (resultado de D1, medido dos veces): R1 plataforma max|Δ|=0.323 y no dispara en 21/24;
R2 mejor R² max|Δ|=0.485 y **degenera a 3 niveles** (ancho 3.0/3.0/3.0, no crece con N);
R3 codo max|Δ|=0.485 e **invertida** respecto a la tabla 2D de la issue. **El oráculo excede
±0.20 en 11 de 16 corridas** (max 0.989, mejor medio 0.306) → el gap BC-vs-Rg **no es
artefacto de ventana**. Publicado en la issue (comment 6920750026).

**L7** (enmienda de contrato, aprobada por la persona, verbatim): «Reorientar #332: publicar
la ventana, sin promesa de ±0.20». La issue pasa de «la ventana acercará el número» a «la
ventana se elige con criterio explícito y se publica siempre». S4 se añade: la ventana viaja
hasta el cliente.

**L8** (siguiente paso decidido, no inventado): medir **R4** (R² ajustado por grados de
libertad, porque la degeneración de R2 viene de premiar ajustes de 3 puntos) y **R5** (ventana
coarse desde el nivel 1 hasta el último efectivo, porque la orientación de la secuencia
efectiva del engine es la contraria de la tabla 2D). Si ninguna mejora, se elige la que menos
mienta sobre su propio criterio y se publica igual.

**L9** (criterio lockeado, aprobado por la persona, verbatim): «Lockear R5 con fallback
declarado». Medidas las cinco reglas: **R4 refutada** (retrocede a 3 niveles en 14/22; en
fractales `R²raw = 1.00000 → R²adj = 1.00000`, la penalización vale cero donde vive la
degeneración), **R5 gana** con max|Δ| 0.359 y media 0.185 —mejor que la media del oráculo,
0.306—, ancho creciente con N (3.0 en N=500 → 3.5 en N=2000) y acierto del oráculo en los 6
casos Df 2.7 con N≥500. **Fallback declarado**: donde R5 rechaza (9/24, todas las N=100) se
comporta como el camino actual (0.461) y publica la ventana **marcada como no fiable**; por
eso no puede empeorar nada. Limitación declarada: 0.372 en `cantor_dust_3d(4)`.
