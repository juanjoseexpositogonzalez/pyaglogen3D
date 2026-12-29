# #332 S3 — Publicar la ventana usada, sin conectar R5

Contrato: issue [#332](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/332) (`status:approved`)
y `odd/tasks/332-fit-window.md` (S3). Decisión de la persona (2026-11-17): **publicar primero,
conectar después con marca de versión**. Los números que la app muestra **no cambian** en este paso.

## Por qué así

El selector R5 está mergeado (`e7d4b89`) pero **nadie lo llama**: es código correcto y muerto.
Conectarlo cambiaría los Df que la app publica (error medio 0.185 donde puede elegir, frente a
0.461 del camino actual) y dejaría incoherentes los análisis ya guardados. Eso es una decisión
aparte, con marca de versión, y no se toma aquí.

Lo que sí se gana ahora: **auditabilidad**. Un Df sin la ventana sobre la que se leyó no se puede
comparar entre corridas ni auditar.

## Specs

**S1.** `BoxCountingResult3D` publica `fit_window: Option<(usize, usize)>`: los índices
**inclusivos** de la secuencia **efectiva** (la que indexa `box_counting_3d_windowed`, no niveles
Morton crudos) sobre los que el ajuste se hizo. Añadido aditivo: ningún consumidor existente
cambia de comportamiento.

**S2.** En el **camino por defecto (legacy)** la ventana publicada es la que ese camino realmente ajustó, en
índices de la secuencia **efectiva**:

```text
fit_window = (truncation_offset + linear_region_start, truncation_offset + fitted_len - 1)
```

donde `truncation_offset` son los niveles **finos** que descartó la truncación del paso 4b (cero si no
truncó) y `fitted_len` es la longitud de la secuencia ya truncada. El offset se recupera de campos
públicos como `effective_levels - log_scales.len()`.

**Corrección importante, medida al implementar:** el **fin** traducido siempre coincide con
`effective_levels - 1`, no es una coordenada que distinga nada. El paso 4b descarta el extremo
**fino** (`log_scales[truncate_before..]`) y el ajuste robusto llega siempre hasta el nivel más
grueso, así que el último índice efectivo ajustado es el último de la secuencia efectiva. **La
coordenada que la truncación mueve es el inicio**: `linear_region_start` es un índice de la
secuencia truncada, y publicarlo sin el offset daría `0` donde corresponde `13`.

**S3.** Una marca dice de dónde sale la ventana, y por tanto si es una elección medida:
`window_source: "legacy" | "r5"`. En este paso **siempre** `"legacy"`. Cuando S3b conecte R5,
donde R5 pueda elegir será `"r5"`, y donde se abstenga (`reliable = false`) seguirá siendo
`"legacy"`. Un lector tiene que poder distinguir un número medido de uno heredado **sin leer código**.

**S4.** **Los números no cambian.** Con una batería de configuraciones, el `dimension`, `r_squared`
y `std_error` del camino por defecto son **idénticos** a los de `develop` antes de este cambio.
Es el testigo que impide que «publicar» se convierta en «cambiar».

**S5.** La ventana y su origen llegan hasta el consumidor Python (binding) **y** al resultado del API.
El binding se entrega en este PR. La mitad del **API** queda **condicionada** a una decisión previa y se
declara aquí en vez de improvisarse: hoy el resultado del box-counting *legacy* **no se serializa**
(`linear_region_start` no aparece fuera de `tasks.py`); lo que el API publica es `fit_window_used` del
bloque del batch, poblado por `derive_fit_window` con el criterio D2 de un ciclo anterior. Publicar la
ventana del engine exige antes decidir **cuál de las dos manda**, que es la unificación que esta tarea
prohíbe. Ver L7.

**S7.** El **camino 2D** (análisis de imágenes) publica también su ventana y su origen. Ahí el
ajuste usa **todos** los tamaños con conteo positivo —`linear_region_start: 0`, documentado como
«2D box-counting uses all points»— así que la ventana es `(0, n-1)` sobre la secuencia de escalas.

**S8.** `window_source` gana un tercer valor, **`"all_levels"`**, porque el 2D no es ni el camino
legacy del 3D ni una elección medida: es «no hay selección», y publicarlo es exactamente el dato
que la issue necesita — el Df de una imagen depende de todos los tamaños, sin criterio, y ahora se
puede ver.

**S9.** Los números del 2D tampoco cambian: `dimension`, `r_squared` y `std_error` idénticos a los
de `develop`, y con menos de dos escalas la ventana es `None` sin `panic`.

## Tasks

| ID | Qué | Specs |
| --- | --- | --- |
| P1 | `fit_window` + `window_source` en `BoxCountingResult3D` y en el camino legacy | S1, S2, S3 |
| P2 | Exponer ambos en el binding Python (hecho) y en la serialización del backend — **condicionado a #351**, que decide qué ventana manda en el API | S5 |
| P3 | Testigos: no-regresión numérica, la ventana describe el tramo ajustado, y un fixture con `truncation_offset > 0` **y** `linear_region_start > 0` a la vez | S4, S6 |
| P4 | Camino **2D**: `fit_window` + `window_source = "all_levels"` en `FractalResult` | S7, S8, S9 |

## Fuera de alcance, explícito

- **No** conectar R5 al camino por defecto (números intactos).
- **No** tocar `select_fit_window` ni sus tests.
- **No** UI.
- El **2D** sí entra (P4), con sus propios testigos: esta tarea es ese paso.

## Log

**L1** (decisión de la persona, verbatim): «vale, vamos con tu recomendación» — sobre la
recomendación de publicar primero y conectar después con marca de versión.

**L2** (estado medido): `select_fit_window` existe y está testeado (7 tests, judgment day
*does not block*) pero **no tiene llamador**. `BoxCountingResult3D` ya expone `effective_levels` y
`linear_region_start`; falta el fin de la ventana y el origen.

**L3** (por qué el fin no se deduce del camino legacy): el ajuste por defecto corre sobre la
secuencia **truncada** por saturación (paso 4b), así que los índices ajustados hay que traducirlos
de vuelta a la secuencia efectiva sumando `truncation_offset`.

**L4** (corrección de L3, medida al implementar): la traducción afecta **al inicio**, no al fin.
El paso 4b descarta el extremo **fino** y `linear_regression_robust` ajusta siempre hasta el nivel
más grueso, así que el fin traducido es `effective_levels - 1` por construcción. Un testigo que
exija que el fin *no* sea `effective_levels - 1` es **insatisfacible** y se retiró; el testigo útil
es que el **inicio** reportado sea `truncation_offset + linear_region_start` y que cortar la
secuencia efectiva por esa ventana reproduzca la dimensión (mientras que la ventana sin traducir
no lo hace).

**L5** (baseline de no-regresión, para que el testigo no sea circular): los valores pineados
(`dimension`, `r_squared`, `std_error` en cuatro fixtures) se capturaron **antes** de tocar el
fichero, con una corrida previa impresa por un test temporal. Prueba independiente de que no
movieron: el diff contra `develop` tiene **cero borrados** y todas las líneas añadidas están
fuera del camino numérico. El test por sí solo no puede distinguir «capturado antes» de
«regenerado después» — un cambio silencioso más un re-pin pasarían igual —, así que la prueba
del cero-borrados es la que sostiene la afirmación.

**L6** (hueco de cobertura detectado en revisión): todos los fixtures con truncación tienen
`linear_region_start = 0`, así que la **suma** `offset + linear_start` solo se ejercita como
`13 + 0`. Falta un caso con las dos componentes no nulas. **Resuelto**: `duplicated_lcg_fixture`
da 16 niveles efectivos, offset **9** y `linear_region_start` **3**, y el testigo fija la ventana
`(12, 15)` con el inicio como suma de dos términos no nulos.

**L7** (la mitad «API» de S5, descubierta al ir a implementarla): no existe hoy un punto de
serialización donde publicar esta ventana, porque el resultado del camino legacy no se expone —lo
que el API entrega es el bloque del batch con `fit_window_used`, calculado por
`derive_fit_window(effective_levels)` en `tasks.py:1004` con el criterio D2 `(max(0, min(1, eff-3)),
eff-1)`. Son **dos** ventanas con dos criterios, y este PR no las unifica. Publicar la del engine en
el API requiere decidir cuál manda: es una decisión de producto y de física, no un detalle de
serialización, y va en su propia issue.
