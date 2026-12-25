# Recálculo de los análisis guardados en producción — §3 (#493)

Fecha de ejecución: 2026-12-25. Datos de producción del VPS, en copia local y
de solo lectura. CSV por imagen: `recalculo_fraktal_2012.csv` (7922 filas).

## 0. El sujeto del §3 no es el que el pliego suponía

El pliego pedía recalcular los `FraktalAnalysis` guardados. **Esa tabla está
vacía en producción: 0 filas.** Lo que existe y está afectado son los lotes:

| | |
| --- | --- |
| Proyectos | 23 |
| Lotes `granulated_2012` | **247** (242 externos + 5 de simulación) |
| Imágenes | **7922** (7502 `presentation` + 420 `scientific`) |
| Con Df guardado | 6106 |
| **Sin Df guardado** (no convergieron) | **1816** |
| Lotes `voxel_2018` | 1 lote / 84 imágenes — **no afectado** |
| Ventana | 2026-12-09 a 2026-12-23 |

Las 1816 sin Df **se cuentan en el denominador** de todo lo que sigue: son
parte del resultado que la persona tiene hoy, no un hueco que se descarta.

## 1. Validación previa: el «antes» se reprodujo, no se supuso

Un recálculo solo significa algo si el motor reproduce lo que hay guardado.
Se comprobó, y **la primera comprobación falló**, lo que destapó un hallazgo.

Con el motor actual sin el fix (`341bbe6`): reproducían 420/420 imágenes de
simulación pero solo 4 de 7502 externas. La causa, verificada por fechas **y
después por reproducción**: los 242 lotes externos se calcularon el 9 y 10 de
diciembre, y las correcciones **#450 (Akf), #449 (npo por oclusión) y #451
(Rg)** entraron en el motor el 16 y 17 de diciembre, *después*.

Reconstruido el motor tal como estaba el 10 de diciembre (`8f66ec6`):

| Ruta | Motor que la reproduce | Resultado |
| --- | --- | --- |
| 7502 externas (`presentation`) | `8f66ec6` (10-dic) | **7502/7502 idénticas**, delta 0.0, incluidas las 1816 que no convergen |
| 420 de simulación (`scientific`) | `341bbe6` (develop sin fix) | **420/420 idénticas** |

**7922 de 7922 filas de producción reproducidas exactamente.** El montaje
queda validado, y con él la decodificación PNG→gris y los parámetros
reusados (`dpo_used`, escala por imagen, `autocalibrate` desactivado).

### Dos hallazgos colaterales que el propietario debe conocer

1. **Producción despliega `develop`, no `main`.** #449/#450/#451 están en
   `develop` y **no** en `main`; los lotes del 23 de diciembre los llevan
   dentro. `main` no describe lo que corre en el VPS.
2. **`engine_version` no permitió saber qué motor calculó cada fila**: es la
   constante `0.1.0` (ya documentado en `trazabilidad.md`). La atribución hubo
   que hacerla por fecha de lote y confirmarla reconstruyendo motores
   históricos. Esto dejó de ser una observación y tuvo coste real aquí.

## 2. El cambio, descompuesto — no todo es de `Ckf`

Comparar lo guardado contra el motor corregido mezcla **cuatro** cambios
(#450, #449, #451 y #493) y le atribuiría a `Ckf` lo que no es suyo. Por eso
el CSV lleva tres columnas y el efecto se reporta separado:

- `df_antes` / `kf_antes`: motor actual **sin** el fix.
- `df_despues` / `kf_despues`: motor actual **con** el fix.
- `df_guardado` / `kf_guardado`: lo que la persona ve hoy en la aplicación.

### 2.1 Efecto aislado del fix de `Ckf` (mismo motor, una línea de diferencia)

Sobre las 7118 imágenes comparables (convergen antes y después):

| Métrica | Mediana | p5 | p95 | \|máx\| |
| --- | --- | --- | --- | --- |
| Δ Df | **−0.109** | −0.417 | +0.216 | 0.632 |
| Δ kf | **+0.276** | −0.591 | +1.326 | — |

**Ninguna imagen queda igual**: 0 de 7118 con Δ Df nulo, y **0 de 246 lotes
sin cambio**. Materialidad: \|Δ Df\| > 0.05 en el **85.6 %**, > 0.1 en el
**70.4 %**, > 0.3 en el **21.0 %**.

Por tramo de npo guardado:

| Tramo npo | n | Δ Df mediana | \|máx\| |
| --- | --- | --- | --- |
| < 50 | 612 | −0.143 | 0.376 |
| 50–125 | 1742 | −0.217 | 0.435 |
| 125–500 | 2519 | −0.054 | 0.478 |
| ≥ 500 | 1208 | **+0.112** | 0.421 |
| sin npo (no convergían antes) | 1037 | −0.308 | 0.632 |

El signo **se invierte** en los agregados grandes: por debajo de 500
primarias el Df baja, por encima sube. No es un desplazamiento uniforme.

### 2.2 Cambios de convergencia, por causa

| Transición | Solo `Ckf` | Las otras tres (#449/#450/#451) |
| --- | --- | --- |
| Pasa a converger | **+193** | +1038 |
| Deja de converger | −7 | −19 |

De las 1216 imágenes que hoy no tienen Df y lo tendrían tras redesplegar,
**solo 193 son mérito de este fix**; 1038 vienen de las otras tres
correcciones ya mergeadas. Las 11 que dejan de converger en el total se
concentran en npo bajo (10 en < 50, 1 en 50–125).

### 2.3 Deriva total (lo que vería la persona al redesplegar)

Sobre las 6095 comparables: Δ Df mediana **−0.079** (p5 −0.417, p95 +0.230).

## 3. Señal de que el fix mejora, y un matiz que no se exagera

El `kf` corregido cae en una banda física estrecha, frente a la dispersión
previa:

| Columna | n | mín | mediana | máx |
| --- | --- | --- | --- | --- |
| kf guardado | 6106 | +0.581 | 1.948 | 3.299 |
| kf antes (sin fix) | 7125 | +0.230 | 1.844 | **8.136** |
| **kf después** | 7311 | **+1.866** | 2.144 | **2.180** |

**Matiz honesto:** el corpus sintético mostraba `kf < 0` en 944 de 998 npo con
el defecto. **En estos datos reales no hay un solo `kf` negativo** en ninguna
de las tres columnas. El daño en producción no es un cambio de signo, sino un
Df y un kf desplazados. La severidad se describe por lo medido aquí, no por
extrapolación del corpus: **la distribución de npo de producción (mediana 165)
no equivale a la del corpus sintético** y los dos no se mezclan.

## 4. Qué NO se ha hecho

- **No se ha escrito nada en producción.** Todo el §3 es de solo lectura sobre
  una copia local; los temporales del VPS se borraron.
- **No se ha redesplegado** ni se ha tocado ningún lote guardado. Si recalcular
  los 247 lotes en producción es deseable, y con qué aviso a los usuarios, es
  decisión del propietario.
- No se retiró la salvaguarda de rango de #433 (documentado aparte, sin
  ejecutar: es su propio cambio).

## 5. Reproducibilidad

- Harness: `backend/scripts/validation_493_recalc.py` (recorre la BD y vuelve a
  analizar cada imagen por la misma ruta que la aplicación).
- Unión y descomposición: `backend/scripts/validation_493_merge_recalc.py`.
- Motores: `8f66ec6` (10-dic), `341bbe6` (develop sin fix), `fcc4be5` (con fix).
  Los tres se verificaron distinguibles entre sí con una imagen de control
  (kf = 3.9098 / 3.9043 / 2.1314) antes de usarlos.
