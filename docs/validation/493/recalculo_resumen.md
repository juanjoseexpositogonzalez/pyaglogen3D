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

### Un hallazgo colateral, y una afirmación anterior que era falsa

1. **`engine_version` no permitió saber qué motor calculó cada fila**: es la
   constante `0.1.0` (ya documentado en `trazabilidad.md`). La atribución
   obligó a reconstruir motores históricos.
2. **Corrección (2026-12-26): producción despliega `main`, no `develop`.**
   Una versión anterior de este documento afirmaba lo contrario. Era falso, y
   se comprobó **inspeccionando el VPS**: el árbol desplegado en
   `/etc/easypanel/projects/pyaglogen/*/code` tiene
   `granulated_2012.rs` con sha1 `c71ece8b`, el mismo que `origin/main`
   (`fb7b85f`), y **no** contiene `docs/validation/493/`, que solo existe en
   `develop`.

   El error tenía dos causas, y las dos son del mismo tipo que este informe
   denuncia en otros sitios: la ascendencia se comprobó contra el ref **local**
   `main`, desactualizado en `729b36b` (14 de diciembre), cuando `origin/main`
   sí contiene #449/#450/#451; y el argumento de apoyo —que los lotes del 23
   de diciembre reproducen con `341bbe6`— **no distingue** `main` de `develop`,
   porque ese fichero es byte-idéntico en ambas ramas. Se infirió de una
   evidencia que no discriminaba.

   Nada de lo medido en este informe depende de esa afirmación: la
   reproducción se validó por commit y por huella del binario, no por rama.

## 2. Atribución por medición, no por adjudicación

El intervalo `8f66ec6 → 341bbe6` **no contiene solo** #449/#450/#451. Todo lo
que cambió el motor en esa ventana, enumerado entero y no solo lo que
conviene a la tesis:

- **#433 A1/A2** (`97bd1cb`, `e13edf7`, `0d0c483`, `fac12c2`, `650e047`):
  calibración de `dpo` por imagen, barrido completo del rango de Df y rechazo
  de raíces *fallback*.
- **#450** (`f2c12cf`), **#449** (`6477c0e`, `acb68d3`) y **#451** (`7f200da`,
  `bf7fc1c`): prefactor `Akf`, npo corregido por oclusión y Rg isótropo.
- **#467, #334 y #333** (`f75e95b`, `8718864`, `8d49431`, `42af881`,
  `03ca988`): estimadores PH₀/Ahlfors, dimensión de correlación, sandbox y
  lacunaridad.

Para no adjudicar efectos a quien no los causó se recalculó con **dos motores
intermedios** (`650e047` y `83305fa`) y cada tramo se mide por separado:

| Tramo | Qué contiene | Rescata | Pierde | Δ Df en las que ya convergían |
| --- | --- | --- | --- | --- |
| `8f66ec6 → 650e047` | **#433 A1/A2** | **+992** | 0 | 17 filas, \|Δ\| = 1.2e-05 |
| `650e047 → 83305fa` | #450/#449/#451 | +94 | −67 | 7024 filas, mediana −0.0018 |
| `83305fa → 341bbe6` | #467/#334/#333 | 0 | 0 | **0 filas: efecto nulo medido** |
| `341bbe6 → fcc4be5` | **el fix de `Ckf`** | **+193** | −7 | 7118 filas, mediana **−0.109** |

Que los estimadores de #467/#334/#333 no tocan la ruta granulada **no se
supone: se midió** — 0 diferencias en 7125 imágenes comparables y ninguna
transición de convergencia.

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
comparable y **ninguno queda intacto**. El lote restante (`76db94b5`, 31
imágenes) no tiene ninguna imagen **comparable** —comparar exige que converja
a los dos lados—, pero eso no significa que no converja nunca: su imagen
`3807` **sí converge antes del fix** (Df 2.8954) y es **una de las 7 que el
fix hace perder**. Materialidad: \|Δ Df\| > 0.05 en el **85.6 %**, > 0.1 en el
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
él** (944 por #433, 93 por #450/#449/#451).

La partición es 179 + 1037 y **no** 193 + 1038. Una versión anterior de este
documento explicaba la diferencia como «un solape de 15 filas», y **era
falso**: los dos conjuntos son **disjuntos** (intersección 0). El exceso son
filas que no pertenecen a las 1216:

- **14** de las 193 **ya tenían Df guardado**, así que no están entre las
  «hoy sin Df»: el fix las recupera de un `antes` que no convergía.
- **1** de las 1038 la rescata un cambio previo y **el fix la vuelve a
  perder**, así que tampoco acaba con Df.

Los totales eran correctos; la explicación no.

**Las 611 que siguen sin Df tras el fix**: 583 por `no_sign_change` (no hay
cambio de signo en el rango, o sea no hay raíz) y 28 por número de primarias
bajo el umbral mínimo. El motivo de cada una está en `motivo_transicion`.

### Deriva total: lo que vería la persona al redesplegar

Lo anterior aísla el fix. Esto es el cambio **completo** entre lo que hay hoy
guardado y lo que saldría con el motor corregido, que es lo que el pliego
pide y lo que la persona percibiría:

| | |
| --- | --- |
| Comparables (con Df a los dos lados) | 6095 |
| Δ Df media / mediana | **−0.089 / −0.079** |
| Δ Df p5 / p95 | −0.417 / +0.230 |
| **Ganan Df** | **1216** |
| **Pierden Df** (hoy lo tienen y lo perderían) | **11** |
| **Neto** | **+1205** |

Las 11 que se perderían no son ruido a ocultar: 6 las pierde el fix de `Ckf`
y 5 ya no convergían antes de él. Están identificadas fila a fila en el CSV.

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
- **Procedencia del motor grabada en cada fila**, hasheando la extensión
  compilada: cada CSV de pase lleva `motor_sha256`, y el CSV entregado lleva
  `motor_sha_que_reproduce`, la huella del motor contra el que se validó esa
  fila. Hashear `aglogen_core.__file__` **no sirve**: es un `__init__.py` de
  131 bytes idéntico en todos los builds, y con él los cinco motores
  distintos daban la misma huella.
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

## 8. Columnas del CSV que no se explican solas

| Columna | Qué es |
| --- | --- |
| `jf_dec10`, `jf_dec14`, `jf_dec18`, `jf_antes`, `jf_despues` | El `jf` del pliego. **No existe con ese nombre en el `.m`**: es el residuo de la bisección que el motor expone como `bisection_residual`. Se nombra así en vez de inventar una fórmula. |
| `jf_guardado_na` | Constante `no persistido`. Producción **nunca guardó** el residuo, así que no hay «jf antes» que comparar, y se dice en vez de dejar la columna vacía como si faltara el dato. |
| `delta_dpo_px` | El `delta` del `.m`: el diámetro de primaria en píxeles, `dpo_used × px_per_100nm / 100`. |
| `reproduce_guardado` | Derivado fila a fila: compara el valor guardado contra el motor que lo calculó. |
| `motor_que_reproduce`, `motor_sha_que_reproduce` | Qué motor es ése, por commit y por huella de la extensión compilada. |
| `ddf_433`, `ddf_450_449_451`, `ddf_467_334`, `ddf_ckf` | Las cuatro diferencias consecutivas de la sección 2. |
| `ddf_total`, `dkf_total` | Guardado → motor corregido: la deriva completa. |
| `transicion_ckf`, `motivo_transicion` | Cambio de convergencia por el fix y, cuando no converge, el motivo que da el motor. |

## 9. Reproducibilidad

- Harness: `backend/scripts/validation_493_recalc.py <etiqueta> <csv> [dsn]`.
- Unión y descomposición: `backend/scripts/validation_493_merge_recalc.py <csv> [dir]`.
- Motores y huellas sha256 de la extensión compilada:

| Etiqueta | Commit | sha256 (16) |
| --- | --- | --- |
| `dec10` | `8f66ec6` | `54b7b82b3be1f117` |
| `dec14` | `650e047` | `d8802f46b2e59b8a` |
| `dec18` | `83305fa` | `be2fc893ffaf3437` |
| `antes` | `341bbe6` | `d192d083d05fa5e4` |
| `despues` | `fcc4be5` | `7513bbe09c898b9c` |

El merge **aborta** si dos pases comparten huella: cinco etiquetas distintas
con el mismo motor serían cinco copias del mismo resultado.
