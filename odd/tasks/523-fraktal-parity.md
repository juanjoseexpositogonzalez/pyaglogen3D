# #523 — FRAKTAL/MATLAB parity: `matlab_compat` mode, additive exports

Branch `feat/523-fraktal-parity` (from develop). Delivery: chained PRs, at most 400 changed lines each. Runners: cargo test (engine), pytest (backend), vitest (frontend).

## Specs

S1–S8 are the sections §0–§8 of issue #523, quoted verbatim below; S9 is the persona's decisions of 2026-12-30, and S10 the decisions after Phase 0 (they override §2.2 «ya restaurado en #507», the #507 prerequisite, the §6.7 tolerance, and reparto item 11).

# Especificación: paridad con FRAKTAL (MATLAB) y modo de compatibilidad

Fecha: 29 de diciembre de 2026. Revisado sobre `develop` en `482ba76`.

### 0. Reglas de este cambio

1. **No se quita ni se modifica nada de lo que hay.** El comportamiento actual pasa a llamarse modo `native` y sigue siendo el valor por defecto. Ningún resultado existente debe cambiar.
2. **Todo es aditivo**: un modo nuevo `matlab_compat`, campos nuevos, columnas nuevas al final de los CSV existentes y un exportador nuevo.
3. `matlab_reference/` sigue siendo de solo lectura.
4. Antes de implementar, abrir incidencia con este texto y decir en ella qué puntos no se pueden cumplir.
5. No hay MATLAB ni Octave en la máquina. Las pruebas de paridad se escriben contra las fórmulas del `.m` evaluadas a mano, y se deja preparado el hueco para los valores que aporte Magín (apartado 7).

### 1. Diferencias encontradas (estado actual)

| # | Aspecto | FRAKTAL (MATLAB) | pyAgloGen3D hoy | Tipo |
|---|---|---|---|---|
| D1 | δ en lotes | Se pasa a cada imagen | Fijo en 1,1 (`Granulated2012Params::default()` en `batch.rs`), sin exponer | Carencia |
| D2 | Estudio paramétrico de δ | `delta_inicio`, `delta_fin`, `delta_intervalo`; una tabla por valor | No existe | Carencia |
| D3 | Rango y valor inicial de δ | 1 a 1,15; inicial 1 | 1,0 a 1,5; inicial 1,1 | Divergencia |
| D4 | Corrección de Rg, granulado | `Rg + (2.165-19.315(δ-1))·1e-5·Rg^(2.928+5.414(δ-1))` (`dimfrac2012.m:40`) | `Rg·sqrt(1.5)` (#451) | Divergencia deliberada |
| D5 | Exponente `m` con corrección | `1.86-1.3(δ-1)` | Igual, pero acompañando a otra corrección de Rg | A validar |
| D6 | Corrección de Rg, vóxel | La interfaz la declara no implementada; el código tiene la rama `Rg + 2.165e-5·Rg^2.928` | Permitida, misma fórmula | A decidir |
| D7 | Corrección en lotes | Según elija el usuario | Siempre desactivada | Carencia |
| D8 | Segmentación | Fija: `roicolor(img,0,240)` y después `roicolor(i2d,10,240)` | Otsu automático por defecto (`auto_threshold=true`) | Divergencia |
| D9 | `dpo` | Fijo, dado por el usuario | Fijo o autocalibrado | Ya documentado |
| D10 | Arranque de la iteración | `npo = 1e6`, un solo arranque, 50 iteraciones, `incr = 1e-4` | Varios arranques (recuento visual, 50, 100, 200, geometría) | Divergencia |
| D11 | Recuento exportado | `round(npo)` del modelo | Lote: recuento visual y `npo_corrected` | Ya documentado |
| D12 | Columnas exportadas | 14 campos (apartado 4) | Faltan varias (apartado 3) | Carencia |
| D13 | Estadísticos del export | Media, desviación típica y nº de ejecuciones con éxito, de todas las columnas | Solo de Df | Carencia |
| D14 | Mensajes de fallo | `-`, `Df fuera rango`, `No hay convergencia`, `npo<5` | `quality`, `failure_reason`, residuo | Ampliación |

Notas sobre la fórmula de MATLAB (D4), comprobadas evaluándola:

- Con δ = 1 coincide con `sqrt(1.5)` en Rg₂D ≈ 121 nm. Por debajo corrige menos y por encima mucho más (factor 1,59 en 200 nm y 3,25 en 400 nm).
- El coeficiente `2.165-19.315(δ-1)` se anula en δ = 1,112. Por encima es negativo.
- Con δ = 1,15 el Rg corregido es **negativo** a partir de Rg₂D ≈ 75 nm.

El modo de compatibilidad debe reproducir esto tal cual y avisar (apartado 2.6). No se corrige.

### 2. Modo `matlab_compat`

### 2.1 Selector

- Campo nuevo `analysis_mode` con valores `native` (por defecto) y `matlab_compat`, en `FraktalAnalysis`, `FraktalBatch`, parámetros del motor, bindings de Python, serializadores y formularios.
- En la interfaz: selector "Modo de cálculo" con las opciones "pyAgloGen3D" y "FRAKTAL (MATLAB)", con una línea de ayuda que diga que el segundo existe para comparar con el programa original.
- El modo se guarda con el resultado y aparece en pantalla y en todos los CSV.

### 2.2 Qué fija el modo `matlab_compat`

| Aspecto | Valor |
|---|---|
| Corrección de Rg, granulado | Fórmula de `dimfrac2012.m:40`, dependiente de δ |
| Corrección de Rg, vóxel y no granulado | `Rg + 2.165e-5·Rg^2.928` |
| `m` | Tabla de `dimfrac2012.m:38-62` completa, incluido 1,95 para granulado sin corrección |
| Segmentación | Fija 10 a 240, con la máscara previa 0 a 240; sin Otsu |
| `dpo` | Fijo; la autocalibración se desactiva y se rechaza la petición si llega activada |
| Arranque | `npo = 1e6`, un solo arranque, 50 iteraciones, `incr = 1e-4` |
| Búsqueda de Df | La de `buscafractal2012.m` y `buscafractal2018.m`, con el corte previo (ya restaurado en #507) |
| δ | Rango 1 a 1,15; inicial 1 |
| Recuento | `round(npo)` del modelo; no se calcula `npo_corrected` |
| `npo_limit` | 5 |
| Fallo | Texto de MATLAB (D14), además de los diagnósticos propios |

Implementación sugerida: una función nueva `apply_3d_correction_granulated_matlab(rg_2d, delta)` junto a la actual, y una rama por modo en el punto donde hoy se elige la corrección. La función actual no se toca.

### 2.3 δ en lotes y corrección en lotes (los dos modos)

- `delta` y `correction_3d` pasan a ser parámetros del lote, guardados en `FraktalBatch`.
- Valores por defecto en `native`: los actuales (1,1 y desactivada), para no cambiar resultados.
- Los lotes ya guardados se migran con `delta = 1.1` y `correction_3d = false`, que es lo que se usó.

### 2.4 Estudio paramétrico de δ (los dos modos)

- Entrada: inicio, final e intervalo. Un lote por valor de δ, agrupados en un estudio.
- Salida: tabla con una fila por imagen y valor de δ, y gráfica de Df, kf y J frente a δ.

### 2.5 Comparación directa

- Acción "Comparar con FRAKTAL (MATLAB)" sobre un análisis o un lote: ejecuta el otro modo sobre las mismas imágenes y el mismo `dpo`.
- Vista y CSV con las dos series y la diferencia en Rg, Ap, n_po, Df, kf, zf, J, volumen, masa y área, más el estado de cada una.
- Si los modos usan δ o segmentación distintos, se indica en la cabecera qué difiere.

### 2.6 Avisos obligatorios en `matlab_compat`

- δ > 1,112 con corrección: "el coeficiente de la corrección de Rg es negativo".
- Rg corregido menor o igual que cero: el análisis termina como fallo con motivo propio, sin llegar a la búsqueda de Df.
- Corrección en vóxel: "FRAKTAL declara esta corrección no implementada para vóxeles".
- Factor de corrección mayor que 2: "fuera del intervalo en que la corrección empírica es fiable".

### 3. Exportación actual: correcciones sin romper nada

Columnas nuevas **al final**, sin cambiar el orden ni el nombre de las existentes.

CSV de una imagen (`build_single_image_csv`):

- **Fallo**: `n_particles_counted` lee `results["n_particles"]`, que no existe; el resultado se guarda como `npo`. Rellenar la columna con `npo`.
- Añadir: `npo_visual`, `zf`, `jf`, `delta`, `correction_3d`, `analysis_mode`, `rg2d`, `m_exponent`, `engine_version`.
- `r_squared` no se calcula en estos modelos: dejarla, vacía, y documentarlo.

CSV de lote (`build_batch_csv`):

- Guardar por imagen lo que el motor ya calcula y hoy se descarta: `ap`, `npo` del modelo, `zf`, `jf`, `volume`, `mass`, `surface_area`, `rg2d`. Requiere ampliar `BatchImageResult` y `FraktalBatchImage` (migración con nulos para lo antiguo).
- Añadir columnas: `rg_nm` (ya se guarda y no se exporta), las anteriores, `delta`, `correction_3d`, `analysis_mode`, `engine_version`.
- `scale_factor_nm` se calcula como `pixels_per_100nm * 100`, que no es una longitud. No se cambia la columna; se añade `nm_per_pixel = 100 / pixels_per_100nm` y se documenta.
- Fila de resumen: añadir media y desviación típica de todas las magnitudes numéricas, calculadas solo sobre las imágenes con éxito.

### 4. Exportador con el formato de FRAKTAL

Exportador nuevo (CSV y XLSX), disponible en los dos modos, que reproduce `fnc_salida` de `salida_build.m`:

- Fila 1: `Coef. aplastamiento= <δ>` (vacía en el estudio paramétrico).
- Fila 3, cabeceras, en este orden: `nº foto`, `Índice`, `Radio de giro`, `Área proyectada`, `nº partículas primarias`, `Dimensión fractal`, `Prefactor`, `Exponente de solape`, `Índice de coordinación`, `Volumen del aglomerado`, `Masa del aglomerado`, `Área superficial del aglomerado`, `Coef. Aplastamiento` (solo en el estudio), `Fallo`.
- Fila 4, unidades: `nm`, `nm^2`, `-`, `-`, `-`, `-`, `-`, `nm^3`, masa (ver nota), `nm^2`, `-`, `-`.
- Filas de datos desde la 5.
- Al final: `Media`, `Desviación típica` y `nº ejecuciones exitosas`, con el mismo criterio que MATLAB (se excluyen las filas con `npo = 0`).

Nota sobre la masa: MATLAB rotula `pg`, pero `1.85e-06·vol` con el volumen en nm³ da fg. Hasta que Magín decida, el exportador escribe `fg` y deja una opción `matlab_unit_labels=true` que escribe `pg` literal.

### 5. Documentación

- `docs/fraktal-matlab-parity.md`: el apartado 4.5 describe #451 como un fallo del port ("sin el factor √(3/2)"). No lo era: MATLAB usa una fórmula empírica distinta y pyAgloGen3D la sustituyó de forma deliberada. Corregir el texto, añadir la tabla del apartado 1 y precisar que "idéntico a MATLAB" vale hoy con la corrección desactivada, segmentación fija, `dpo` fijo y el mismo δ.
- Documento nuevo `docs/fraktal-modo-matlab.md` con el modo, los avisos y el formato de exportación.

### 6. Pruebas

1. **No regresión**: el modo `native` da resultados idénticos bit a bit a los de `develop` sobre el corpus de #493 (7502 casos) y sobre los lotes de producción ya recalculados.
2. **Fórmulas del modo**: corrección de Rg en (Rg₂D, δ) = (50, 1), (121, 1), (200, 1), (100, 1.05), (100, 1.10), (50, 1.15), (100, 1.15), con los valores `52.04`, `148.2`, `318.3`, `129.9`, `120.3`, `33.4` y negativo (fallo controlado). Recalcular con todas las cifras a partir del `.m`.
3. **Tabla de `m`**: las seis ramas.
4. **Segmentación**: la máscara coincide con `roicolor` en una imagen sintética con valores 0, 9, 10, 240, 241 y 255.
5. **Exportador FRAKTAL**: comparación de cabeceras, orden, unidades y filas de estadísticos con una salida de referencia escrita a mano.
6. **CSV actuales**: las columnas antiguas conservan posición y nombre; `n_particles_counted` ya no sale vacía.
7. **Comparación**: los dos modos sobre la misma imagen con corrección desactivada, segmentación fija, δ igual y `dpo` fijo dan Df y kf iguales dentro de 1e-9.

### 7. Lo que se pide a Magín (no bloquea la implementación)

- Ejecutar FRAKTAL sobre un conjunto de 10 imágenes del corpus con δ = 1, 1,05, 1,10 y 1,15, con y sin corrección, y devolver los Excel. Dejar preparado `docs/validation/<n>/matlab/` y una prueba que se active cuando existan.
- Decisiones abiertas: validez de la corrección de Rg en δ, exponente `m` con la corrección geométrica, corrección en vóxeles, rango de δ, unidad de la masa.

### 8. Entregables y cierre

1. PR con el modo, las migraciones y las pruebas.
2. `docs/validation/<n>/`: informe de no regresión, tabla de fórmulas, un CSV de comparación entre modos sobre el corpus y un ejemplo del export con formato FRAKTAL.
3. `engine_version` incrementada.
4. Resumen final en `docs/validation/<n>/correo.md`, dirigido a jjeg1979@gmail.com, y enviado si hay medio de envío. Debe decir qué quedó sin hacer y por qué.

---

### Qué no se puede cumplir tal como está escrito (regla 4)

Lo comprobé contra `origin/develop` (≥ `482ba76`). Cada punto lleva su evidencia.

1. **§2.2, búsqueda de Df «con el corte previo ya restaurado en #507»:** #507 **no entró**. Su PR #509 está cerrado sin merge y el commit `113c2aa` sólo existe en `feat/507-precut-sweep`. `develop` sigue con el barrido de rango completo de #433 (`granulated_2012.rs:333`). Hay que reabrir #507 como requisito previo o redefinir la búsqueda en `matlab_compat`.
2. **§6.1, no regresión «sobre los lotes de producción ya recalculados»:** no están recalculados. #506 está aprobada, pero no escribió nada en producción (`odd/tasks/506-recalc-production.md`). Las imágenes sólo existen en la base de datos de producción, a la que hay acceso de **solo lectura** por SSH, así que ningún test ni el CI pueden usarlas.
3. **§6.1, bit a bit sobre el corpus de #493 (7502 casos):** las imágenes no están en el repo. `docs/validation/493/` sólo tiene CSV redondeados a 5 decimales, que no sirven para comparar bit a bit. El corpus se puede reconstruir de forma determinista con `scripts/phase0_493_corpus.py build` (242 × 31 vistas), pero es una corrida offline pesada, no un test. Propuesta: la corrida offline como evidencia, con un informe en `docs/validation/<n>/`, más un test bit a bit sobre una muestra fija que sí vive en el repo.
4. **§2.2, segmentación fija 10–240 sin Otsu en las imágenes «scientific» del lote:** el lote binariza esas imágenes a 0/255 (`batch.rs:395-400`), y R-DELTA-D prefiere justamente las scientific. Sobre una imagen 0/255, `roicolor(10,240)` no selecciona nada y fallan todas. Hay que decidir: en `matlab_compat`, forzar la variante de presentación o rechazar los lotes scientific.
5. **§2.2, recuento `round(npo)` en el modelo vóxel granulado:** MATLAB convierte vóxeles en `npo` por bisección sobre J (5–1000) con `fminbnd` (`dimfrac2012.m:120-173`). `voxel_2018.rs` no tiene ese paso ni `dpo`. Para tener paridad en ese modelo hace falta portarlo, y la especificación no lo menciona.
6. **§2.2, arranque `npo = 1e6`:** vale sólo para el modelo granulado. MATLAB arranca el vóxel y el no granulado en `1e8` (`dimfrac2012.m:87`), y pyAgloGen3D ya hace eso con un solo arranque (`voxel_2018.rs:100`).
7. **§4, XLSX:** el backend no tiene librería de xlsx (ni openpyxl ni xlsxwriter en `pyproject.toml` ni en `uv.lock`). Hace falta agregar una dependencia. Propuesta: `openpyxl`.
8. **§8.4, enviar el correo:** es una acción hacia fuera. Dejo `correo.md` redactado y sólo lo envío con confirmación expresa del destinatario y del contenido.
9. **§8.1, «PR» en singular:** la estimación ronda las **3.500–4.500 líneas**, y `AGENTS.md` limita cada PR a menos de 400 líneas. Va como una cadena de unos diez PRs; el reparto propuesto está abajo.
10. **§3, columna `engine_version`:** depende de #508 (PR #519, todavía abierto).

### Imprecisiones del texto (con el valor correcto)

- **D3:** el límite real de MATLAB es `1 ≤ δ ≤ 2/√3 ≈ 1,1547` (`salida_build.m:1709`); el 1,15 sale sólo del mensaje.
- **§4, disposición del fichero:** las filas 1, 3, 4 y 5+ son las de la celda de `fnc_salida`. `xlswrite` escribe 4 líneas de cabecera en A1–A4 y la tabla empieza en A6. Además:
  - todas las columnas son opcionales;
  - `Índice` sólo aparece si `grupo==1`;
  - `Media` y `Desviación típica` son opcionales (`media_check`, `desv_tip_check`);
  - hay una fila final más, `nº ejecuciones fallidas`;
  - se excluyen las filas con `round(npo)==0`, no las que tienen `npo = 0`.
- **D14 / `npo_limit`:** MATLAB compara `npo2>=5` sin redondear (`dimfrac2012.m:102`, `:180`), y pyAgloGen3D compara `round(npo)<5` (`granulated_2012.rs:453-456`). Difieren cuando npo está en [4,5; 5).
- **D8:** la máscara previa 0–240 está en `GeneralExe2012*.m:32` y se aplica multiplicando; la de 10–240 está en `dimfrac2012.m:14`. El efecto neto es una máscara 10–240.
- **§3, `rg2d` y `m_exponent`:** `rg2d` existe en el resultado de Rust (`result.rs:107`), pero no en los bindings ni en `analysis.results`. `m_exponent` no se guarda en ningún sitio. En las filas antiguas las dos columnas quedan vacías.
- **§3, arreglo de `n_particles_counted`:** confirmado (`csv_export.py:93` frente a `tasks.py:636`). Producción tiene 0 filas de `FraktalAnalysis`, así que no afecta a datos guardados.

**Fórmula D4:** los siete valores del §6.2 son correctos (52,0419; 148,1552; 318,2698; 129,9440; 120,2809; 33,4432; −121,2378). También se confirman los otros datos del §1: el cruce con √1,5 en 121,09 nm, los factores 1,5913 y 3,2502, la anulación del coeficiente en δ = 1,11209 y el cambio de signo a partir de 74,84 nm con δ = 1,15.

### Specs canónicas que necesitan delta

- `fraktal-batch-contract` R6: cada entrada «MUST contain exactly» sus campos, así que agregar campos por imagen requiere un delta.
- R-DELTA-E3: la autocalibración viene activada por defecto en los lotes externos, y `matlab_compat` la tiene que rechazar.
- R-DELTA-D: la preferencia por imágenes scientific choca con el punto 4.
- `csv-export-locale` R3/R4: añadir columnas al final es compatible, pero las listas cerradas hay que enmendarlas.

### Reparto propuesto (cadena de PRs, cada uno < 400 líneas)

1. Fase 0 (diagnóstico de la fórmula y de los avisos) y corrección de `docs/fraktal-matlab-parity.md` §4.5.
2. Motor: `analysis_mode`, la función de Rg de MATLAB, los avisos, el arranque único, la segmentación fija, los textos de fallo, y `m` y `rg2d` en el resultado.
3. Bindings y `FraktalAnalysis`: campo, migración, serializer y arreglos del CSV de una imagen.
4. Lote: δ, `correction_3d` y el modo en el motor, el modelo y la migración.
5. `BatchImageResult` y `FraktalBatchImage` ampliados, columnas del CSV de lote y estadísticos de resumen.
6. Exportador con formato FRAKTAL: CSV y después XLSX (dependencia nueva).
7. Frontend: selector de modo y presentación.
8–9. Estudio paramétrico de δ: backend; frontend (tabla y gráfica).
10. Comparación entre modos (en dos PRs).
11. Opcional: portar el paso vóxel → `npo` (punto 5).
12. Evidencia: no regresión sobre el corpus reconstruido, `docs/validation/<n>/` y `correo.md`.

Requisitos previos: #507 (búsqueda de Df) y #508 (`engine_version`).

### Decisiones de la persona (2026-12-30)

- **Punto 1, búsqueda de Df:** `matlab_compat` usa el barrido desde Df = 1,0 de `buscafractal2012.m:6` (`dfmat=1:0.05:3`), que es el mismo barrido completo de #433 que ya usa `native`. **No hay corte previo en MATLAB**: el piso de 1,10 venía del port (cierre de #509). La Fase 0 midió una diferencia de Df ≤ 8,9·10⁻¹⁶ entre los dos barridos en 992 casos. #507 sigue cerrada, y las 20 imágenes de producción con Df < 1,10 siguen convergiendo. Esto sustituye al «ya restaurado en #507» de §2.2 y al requisito previo #507 del reparto.
- **Punto 4, imágenes scientific:** en `matlab_compat` se fuerza la variante de presentación (la imagen en grises que recibía MATLAB). La variante usada queda registrada en el lote.
- **Punto 5, vóxel → `npo`:** queda fuera de esta issue. `matlab_compat` cubre el modelo granulado de 2012; con el vóxel granulado, el modo se rechaza con un mensaje claro. El paso vóxel → `npo` irá en otra issue, con su propio diagnóstico de Fase 0. El reparto deja de incluir su punto 11 (opcional).
- **Punto 7, XLSX:** se agrega `openpyxl` como dependencia del backend (`pyproject.toml` y `uv.lock`).

### Decisiones tras la Fase 0 (2026-12-30, evidencia en `docs/validation/523/`)

- **§6.7, tolerancia entre modos:** 10⁻⁴ en lugar de 10⁻⁹. La diferencia medida entre `native` y `matlab_compat` llega a 1,221·10⁻⁵; el punto de arranque solo (MATLAB desde `npo = 1e6` frente a MATLAB desde `npo = 50`) produce una diferencia del mismo máximo, aunque las medias difieren (1,083·10⁻⁶ frente a 1,120·10⁻⁶). 10⁻⁴ sale del criterio de parada de la propia iteración (`incr = 1e-4`).
- **Fallback de `buscafractal2012.m:92`:** `matlab_compat` lo reproduce tal cual. MATLAB intercambia `Azp` y `Bzp` respecto de la línea 85, así que el respaldo nunca da resultado: si `fminbnd` cae fuera de (1,001; 2,999), `dfc = 0` y el fallo es «Df fuera rango» (`dimfrac2012.m:69-82`); sólo si cae en un punto interior es «No hay convergencia». El reparto medido (δ = 1,10: 148 «Df fuera rango»; δ = 1,15: 179 «No hay convergencia» y 21 «Df fuera rango») depende de la sección áurea que sustituye a `fminbnd` en la Fase 0. La documentación de paridad lo marca como un bug de MATLAB, citando la línea. `native` no cambia.

## Tasks

| ID | Reparto item | Route | Status | Commit |
|---|---|---|---|---|
| T1 | 1. Fase 0 (diagnóstico) + `docs/fraktal-matlab-parity.md` §4.5 | delegated (context backstop) | done | 2fd71bf |
| T2 | 2. Motor: `analysis_mode`, Rg de MATLAB, avisos, arranque único, segmentación fija, textos de fallo, `m` y `rg2d`; búsqueda de Df: el barrido desde 1,0 que ya existe (S9); fallback de `buscafractal2012.m:92` reproducido tal cual (S10) | pending | pending | |
| T3 | 3. Bindings y `FraktalAnalysis` | pending | pending | |
| T4 | 4. Lote: δ, `correction_3d`, modo; presentación forzada en `matlab_compat` (S9) | pending | pending | |
| T5 | 5. `BatchImageResult` / `FraktalBatchImage` ampliados, CSV de lote | pending | pending | |
| T6 | 6. Exportador FRAKTAL: CSV y XLSX (`openpyxl`, S9) | pending | pending | |
| T7 | 7. Frontend: selector de modo y presentación | pending | pending | |
| T8 | 8–9. Estudio paramétrico de δ (backend, frontend) | pending | pending | |
| T9 | 10. Comparación entre modos | pending | pending | |
| T10 | 12. Evidencia: corpus, `docs/validation/<n>/`, `correo.md` | pending | pending | |

## Log

- **L1 — Request (2026-12-29, verbatim):** «Para cuando podáis, ir añadiendo esto:» followed by the pasted spec «Especificación: paridad con FRAKTAL (MATLAB) y modo de compatibilidad», filed as #523.
- **L2 — Approval (2026-12-30):** «aprobado, vamos con eso». Decisions: «Búsqueda propia (Recomendado)» (after the first answer, «Reabrir #507», was withdrawn: #507/#509 were abandoned on 2026-12-29 because the pre-cut breaks 20 production images with Df < 1.10), «Forzar presentación (Recomendado)», «Fuera por ahora (Recomendado)», «Sí, openpyxl (Recomendado)».
- **L3 — Route.** Parent context is past the long-session backstop: each task goes to one bounded writer; the parent verifies, commits and slices.
- **L4 — T1 Phase 0 (2fd71bf).** Diagnostic `examples/diagnostics/fraktal_matlab_parity_phase0.rs`, output in `docs/validation/523/`. Findings:
  - `buscafractal2012.m` has no pre-cut; it sweeps from Df 1.0, like native (ΔDf ≤ 8.9e-16 over 992 cases).
  - native vs a MATLAB solver copy (same Rg2D/Ap from the engine) differ by ≤ 1.221e-5; the start point alone gives a gap of the same maximum (D2), and the 1e-4 tolerance follows from `incr = 1e-4`.
  - The granulated Rg correction `dimfrac2012.m:40` vs √1.5: 148/992 MATLAB failures at δ = 1.10.
  - The fallback `:92` swaps Azp/Bzp: it never succeeds, but ends in «Df fuera rango» when `fminbnd` lands outside (1.001, 2.999) and in «No hay convergencia» only at an interior point (fminbnd is a golden-section stand-in in the diagnostic).
  - D3 kf gap (1.0e-7 with ΔDf 8.9e-16) explained: Df is bisection-quantized, npo carries a ≤ 5.4e-8 relative residue from a different first iteration.
  - 20/7311 production Df < 1.10; that MATLAB's sweep finds them is an extrapolation from line 6, not a measurement.
  - §4.5 of the parity doc corrected.
  - Engine 515 passed.
- **L5 — Decisions after Phase 0 (2026-12-30):** «Barrido desde 1,0 (Recomendado)», «Comparar a 1e-4 (Recomendado)», «Reproducirlo (Recomendado)». Issue body updated (point 1 rewritten, new section «Decisiones tras la Fase 0»).
- **L6 — PR 1 delivered.** #548 merged (b43fa7c). JD: 8 findings fixed in db88052, re-judgment APPROVED by both judges; W1 (D3 mechanism is a hypothesis) left as info. CI green. T2 delegated (engine `matlab_compat`).
- **L7 — T2 done (fca963c, 5d91794, 831940c; +1143/−7).** Engine 534 passed (parent re-ran). JD on T2: both judges APPROVE, no severe findings. Persona decision 2026-12-30: «Al código MATLAB (Recomendado)» — δ ∈ [1, 2/√3] (salida_build.m:1709) and the negative-coefficient warning at δ > 1.112089. Warnings kept as info: golden-section stand-in for fminbnd; `contaux<50` untested; NaN npodf falls through as MATLAB does.
