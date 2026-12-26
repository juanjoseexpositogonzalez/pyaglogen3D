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

Las 1816 sin Df **se cuentan en el denominador** de todo lo que sigue.

## 1. Validación previa: el «antes» se reprodujo, no se supuso

Un recálculo solo significa algo si el motor reproduce lo guardado. Se
comprobó, y **la primera comprobación falló**, lo que destapó un hallazgo.

Con el motor actual sin el fix (`341bbe6`) reproducían 420/420 imágenes de
simulación pero solo 4 de 7502 externas. Causa: los 242 lotes externos se
calcularon el 9 y 10 de diciembre, y entre esa fecha y `341bbe6` el motor
cambió varias veces. Reconstruido el motor del 10 de diciembre (`8f66ec6`):

| Comprobación | Resultado |
| --- | --- |
| **Valores guardados reproducidos** | **6106 / 6106** |
| **Estados reproducidos** (incluye las 1816 que no convergen) | **7922 / 7922** |

Las dos cifras se dan **separadas a propósito**: 1816 filas no tienen valor
que comparar, solo estado, y sumarlas al conteo de valores lo inflaría.

La comprobación **se deriva fila a fila** en el CSV (columna
`reproduce_guardado`), comparando cada valor guardado contra el pase cuyo
motor lo calculó (`motor_que_reproduce`). No es una etiqueta asignada por
variante: una fila que no reprodujera saldría marcada `NO`.

### Dos hallazgos colaterales que el propietario debe conocer

1. **Producción despliega `develop`, no `main`.** #449/#450/#451 están en
   `develop` y **no** en `main`; los lotes del 23 de diciembre los llevan
   dentro. `main` no describe lo que corre en el VPS.
2. **`engine_version` no permitió saber qué motor calculó cada fila**: es la
   constante `0.1.0` (ya documentado en `trazabilidad.md`). La atribución
   obligó a reconstruir motores históricos.

## 2. Atribución por medición, no por adjudicación

El intervalo `8f66ec6 → 341bbe6` **no contiene solo** #449/#450/#451: también
entraron **#433 A1/A2** (calibración por imagen, barrido completo del rango de
Df y rechazo de raíces *fallback*) y los estimadores aditivos de #467/#334.
Para no adjudicar efectos a quien no los causó, se recalculó también con un
**motor intermedio** (`650e047`, posterior a #433 A1/A2 y anterior a
#450/#449/#451), y cada tramo se mide por separado:

| Tramo | Qué contiene | Rescata | Pierde | Δ Df en las que ya convergían |
| --- | --- | --- | --- | --- |
| `8f66ec6 → 650e047` | **#433 A1/A2** | **+992** | 0 | 17 filas, \|Δ\| = 1.2e-05 |
| `650e047 → 341bbe6` | #450/#449/#451 (+#467/#334) | +94 | −67 | 7024 filas, mediana −0.0018 |
| `341bbe6 → fcc4be5` | **el fix de `Ckf`** | **+193** | −7 | 7118 filas, mediana **−0.109** |

Lo que esto corrige de la versión anterior de este documento: **los rescates
no son de #449/#450/#451, son de #433** (su barrido completo encuentra raíces
que el pre-cut escondía), y ese cambio **casi no mueve** los valores ya
convergidos. Son dos efectos distintos y antes estaban mezclados.

## 3. Efecto aislado del fix de `Ckf`

Mismo motor, una línea de diferencia. Sobre las 7118 imágenes que convergen
antes y después:

| Métrica | Media | Mediana | p5 | p95 | \|máx\| |
| --- | --- | --- | --- | --- | --- |
| Δ Df | **−0.106** | **−0.109** | −0.417 | +0.216 | 0.632 |
| Δ kf | **+0.330** | +0.276 | −0.591 | +1.326 | 1.798 |

**Ninguna imagen queda igual.** De los 247 lotes, 246 tienen alguna imagen
comparable y **ninguno queda intacto**; el lote restante (`76db94b5`, 31
imágenes) no tiene ninguna imagen comparable porque no converge ni antes ni
después. Materialidad: \|Δ Df\| > 0.05 en el **85.6 %**, > 0.1 en el
**70.4 %**, > 0.3 en el **21.0 %**.

Por tramo de npo, **bandeado con el npo recalculado** (`npo_antes`) y no con
el guardado: usar el guardado dejaba 1037 imágenes fuera de la tabla solo
porque producción no había convergido en ellas, que es condicionar la banda
al resultado que se está midiendo.

| Tramo npo | n | Δ Df media | Δ Df mediana |
| --- | --- | --- | --- |
| < 50 | 612 | −0.124 | −0.143 |
| 50–125 | 1742 | −0.187 | −0.217 |
| 125–500 | 2775 | −0.094 | −0.083 |
| > 500 | 1989 | −0.048 | −0.025 |

**Corrección respecto a la versión anterior:** allí se afirmaba que el signo
se invertía por encima de 500 primarias (+0.112). Era un artefacto del
bandeo por npo guardado. Con el npo recalculado **el efecto es negativo en
todos los tramos** y se atenúa al crecer el agregado.

## 4. Cambios de convergencia

| Transición (solo `Ckf`) | n |
| --- | --- |
| Sin cambio (converge antes y después) | 7118 |
| **Pasa a converger** | **193** |
| **Deja de converger** | **7** |
| Sigue sin converger | 604 |

De las **1216** imágenes que hoy no tienen Df y lo tendrían tras redesplegar,
**179 son mérito exclusivo del fix de `Ckf`** y **1037 ya convergían antes de
él** (944 por #433, 93 por #450/#449/#451). La partición es 179 + 1037, no
193 + 1038: 193 y 1038 se solapan en 15 filas y sumarlos cuenta de más.

**Las 611 que siguen sin Df tras el fix**: 583 por `no_sign_change` (no hay
cambio de signo en el rango, o sea no hay raíz) y 28 por número de primarias
bajo el umbral mínimo. El motivo de cada una está en `motivo_transicion`.

## 5. Señal de que el fix mejora, y un matiz que no se exagera

| Columna | n | mín | mediana | máx |
| --- | --- | --- | --- | --- |
| kf guardado | 6106 | +0.581 | 1.948 | 3.299 |
| kf antes (sin fix) | 7125 | +0.230 | 1.844 | **8.136** |
| **kf después** | 7311 | **+1.866** | 2.144 | **2.180** |

**Matiz honesto:** el corpus sintético mostraba `kf < 0` en 944 de 998 npo con
el defecto. **En estos datos reales no hay un solo `kf` negativo** en ninguna
de las tres columnas. El daño en producción es un Df y un kf desplazados, no
un cambio de signo. La severidad se describe por lo medido aquí: **la
distribución de npo de producción (mediana 165) no equivale a la del corpus
sintético** y las dos no se mezclan.

## 6. Comprobaciones de integridad del propio recálculo

- **Misma población en los cuatro pases**: el merge compara los conjuntos de
  `img_id` y **aborta** si difieren, o si dos pases comparten motor. Un lote
  creado o borrado entre pases cambiaría la población en silencio, que es
  justo el sesgo de selección que el §3 debe excluir.
- **Procedencia del motor grabada en cada fila** (`motor_sha256`), hasheando
  la extensión compilada. Hashear `aglogen_core.__file__` **no sirve**: es un
  `__init__.py` de 131 bytes idéntico en todos los builds, y con él los cuatro
  motores distintos daban la misma huella.
- **La ruta de subida inline (≤30 imágenes) no se usó en ningún lote**: el
  lote más pequeño de producción tiene 31 imágenes. Queda descartada la duda
  de si esa ruta calcula distinto.
- `calibration_source` y `autocalibrate_source` se conservan en el CSV: son
  lo que respalda que el recálculo usó el `dpo` guardado sin autocalibrar.

## 7. Qué NO se ha hecho

- **No se ha escrito nada en producción.** Todo el §3 es de solo lectura sobre
  una copia local; los temporales del VPS se borraron.
- **No se ha redesplegado** ni se ha tocado ningún lote guardado. Si recalcular
  los 247 lotes en producción es deseable, y con qué aviso a los usuarios, es
  decisión del propietario.
- No se retiró la salvaguarda de rango de #433 (documentado aparte).

## 8. Reproducibilidad

- Harness: `backend/scripts/validation_493_recalc.py <etiqueta> <csv> [dsn]`.
- Unión y descomposición: `backend/scripts/validation_493_merge_recalc.py <csv> [dir]`.
- Motores y huellas sha256 de la extensión compilada:

| Etiqueta | Commit | sha256 (16) |
| --- | --- | --- |
| `dec10` | `8f66ec6` | `54b7b82b3be1f117` |
| `dec14` | `650e047` | `d8802f46b2e59b8a` |
| `antes` | `341bbe6` | `d192d083d05fa5e4` |
| `despues` | `fcc4be5` | `7513bbe09c898b9c` |
