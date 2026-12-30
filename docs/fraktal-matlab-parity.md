# Paridad FRAKTAL: MATLAB ↔ pyaglogen3D — qué es idéntico, qué difiere y por qué

Documento de referencia para redacción (TFM). Explica por qué el análisis
fractal de la plataforma puede dar números distintos a la referencia MATLAB
aunque «sea el mismo algoritmo», con la evidencia numérica medida en este
repositorio, y establece qué comparaciones son legítimas y cuáles no.

Todos los números citados están medidos sobre código versionado de este repo;
las fuentes (issues, PRs, instrumentos de Fase 0) se listan al final.

---

## 1. Resumen ejecutivo

El **núcleo matemático** del análisis FRAKTAL en pyaglogen3D es un *port*
línea a línea de la referencia MATLAB (`dimfrac2012.m`, `buscafractal2012.m`)
y, hoy, **produce resultados idénticos con entrada idéntica**: mismos bytes
de imagen + mismo `dpo` + mismo criterio de umbral → mismos `df`, `kf`,
`npodf`, `rg` (dentro de la tolerancia del punto flotante).

Las diferencias que se observan entre «el FRAKTAL de siempre» y «el análisis
fractal de la plataforma» no salen del modelo ni de la imagen. La imagen está
**descartada como fuente de divergencia** (matización del owner, 2026-12-17):
ambas plataformas generan las proyecciones de la misma manera, y ambas admiten
además **fotografías externas** con la misma determinación de bordes, en
principio. Quedan tres capas que rodean al cálculo:

1. **Cómo se calibra** (`dpo` automático vs. fijo);
2. **Qué campo se reporta** (la plataforma reporta el conteo del detector
   visual, no el `npodf` del modelo);
3. **La física compartida del problema 2D** (solapamiento de primarias),
   que subestima el conteo **también en MATLAB**: eso no es una divergencia,
   es el fenómeno que #449 corrigió del lado del reporting.

Además, dos divergencias que **sí eran bugs del port** (Akf con npo
duplicado, y la corrección geométrica de rg) fueron detectadas, medidas y
corregidas (#452, #453), y hoy están pineadas por tests. La historia completa
está en §5.

**Regla práctica para el TFM**: cualquier comparación MATLAB ↔ plataforma
parte de la misma imagen (proyección generada — idéntica por construcción —
o la misma fotografía) y solo es interpretable si se declara explícitamente
**(a)** qué `dpo` usa cada lado y **(b)** qué campo se compara (`npo_visual`
vs `npodf` vs `npo_corrected`). Sin esas dos declaraciones, «distinto» no
significa nada.

---

## 2. Arquitectura: quién es quién

```text
matlab_reference/        La ESPECIFICACIÓN (read-only, no se toca)
  FRAKTAL.m                  app original (GUI MATLAB)
  buscafractal2012.m         bisección df/kf (modelo granulado 2012)
  buscafractal2018.m         variante voxel 2018
  dimfrac2012.m              el modelo: alfa/beta/mu/Akf/Ckf/npodf
  create2DImages.m           render de proyecciones del estudio

aglogen_core/            EL PORT (workspace Rust)
  engine/…/granulated_2012.rs   port de dimfrac2012 + buscafractal2012
  engine/…/voxel_2018.rs        port de buscafractal2018
  engine/…/npo_correction.rs    #449: corrección del conteo reportado (aditiva)
  python/ (pyo3)                bindings: el motor se usa desde Python

backend/ (Django)        render de proyecciones, calibración, persistencia,
                         API.        frontend/ (Next.js) — visualización.
```

El contrato del repo es explícito: `matlab_reference/` es la especificación;
el engine Rust mantiene paridad con ella; nada del modelo se «mejora» sin
una decisión registrada (preservar la paridad fue condición firmada de #449).

---

## 3. El contrato de paridad: qué es idéntico

**Condiciones exactas para resultados idénticos:**

1. **La misma imagen a ambos lados** — garantizado por construcción cuando
   la proyección la generan las plataformas (ambas generan igual), o cuando
   es la misma fotografía externa (ambas la admiten igual).
2. **Mismo `dpo`** (diámetro de primaria, en nm) y mismo modo de calibración.
3. **La misma vía de entrada** (proyección generada o fotografía externa):
   los detalles de determinación de bordes son, en principio, los mismos en
   ambas plataformas.

Bajo esas condiciones, `df`, `kf`, `npodf` y `rg` coinciden con MATLAB dentro
de la tolerancia del punto flotante. Una precisión honesta para el TFM: no
esperes *bit-identical* — f64 con las mismas fórmulas, pero `pow`, orden de
operaciones e implementaciones de libm pueden diferir en los últimos dígitos.

Lo que NO cubre la paridad (por diseño, §4): `npo_corrected` no existe en
MATLAB (es corrección aditiva del reporting, #449); `npo_visual` coincide con
MATLAB en la misma imagen **y ambos subestiman el npo real** (§4.4); y el
box-counting mide otra cosa (§6).

---

## 4. Las cuatro capas de divergencia, con números medidos

### 4.1 Capa 1 — La imagen: DESCARTADA como divergencia

Matización del owner (2026-12-17): **ambas plataformas generan las
proyecciones de la misma manera**, y ambas admiten además **fotografías
externas** (p. ej. microscopía) con los detalles de determinación de bordes,
en principio, idénticos. La imagen que entra al motor no es fuente de
divergencia MATLAB↔plataforma: mismo aglomerado + mismo ángulo → mismos
píxeles a ambos lados; una misma fotografía la ven igual las dos.

Lo que sí queda documentado como historia INTERNA de la plataforma (no como
divergencia entre plataformas):

- **Fix del detector (PYA-9)**: el dpo autocalibrado sobre PNG de
  presentación se sobreestimaba ~×2.16 (halo AA ~×1.2, fusión NMS ~×2,
  selección top-30% ~×1.3 → dpo real 25 nm reportado como ~54 nm). Es sesgo
  de la CAPA 2 (autocalibración) dentro de la plataforma, no de la imagen
  en sí; con dpo conocido o PNG científico desaparece
  (docs/fraktal-detector-fix.md).
- **Modos de escala de render**: los *ratios adimensionales* son
  invariantes a la escala (verificado < 1e-12); los absolutos en nm
  requieren el mismo modo de escala
  (docs/projection-scale-and-render-modes.md).

**Consecuencia**: la comparación MATLAB↔plataforma sobre las mismas imágenes
es legítima de entrada; no hay «efecto fotografía» ni «efecto bordes».

### 4.2 Capa 2 — La calibración no es la misma (dpo)

El estudio usa un `dpo` fijo y conocido. La plataforma autocalibra por imagen
o por batch. La autocalibración es **sensible a N**: cuando las primarias se
solapan, los blobs fusionados engañan al detector, que infla el `dpo`
estimado — medido en el corpus #449: `dpo_used` crece de ~19.7 nm (N=10) a
~32.2 nm (N=1000) para un mismo `dpo` real. El modelo es idéntico, pero se
alimenta con un parámetro distinto y creciente.

Para batchs originados en simulación, la plataforma permite (y por defecto
usa) el `dpo` conocido de la simulación (`?origin=simulation&sim_dpo_nm=X`,
`calibration_source="manual"`), que es exactamente la condición de paridad.

### 4.3 Capa 3 — Qué campo se reporta

Frente a la misma imagen, el modelo produce **dos conteos**:

- `npodf` — el conteo del modelo granulado (lo que reporta la app MATLAB);
- `npo_visual` — el conteo del detector visual sobre píxeles.

El endpoint batch de la plataforma reporta `n_particles_counted = npo_visual`
(el conteo visual). No es «otro resultado del algoritmo»: es otro **campo**.
Comparar `n_particles_counted` de la plataforma contra `npodf` de MATLAB es
comparar peras con manzanas aunque la imagen y el dpo coincidan.

### 4.4 Capa 4 — La física compartida: el solapamiento 2D

En proyección 2D, las primarias que se tapan esconden área: `Ap` crece
sub-linealmente con N, y el exponente de solapamiento `zp` del modelo no lo
captura del todo para la geometría de clusters tuneable-CC (kf ≈ 1.3). El
detector visual sufre el mismo solapamiento.

**Esto NO es una divergencia MATLAB↔plataforma**: el undercount lo sufre
cualquier pipeline 2D, incluida la referencia. Medido sobre el corpus
reproducible de #449 (7.161 proyecciones a escala verdadera, 231 clusters,
21 tamaños × 11 Df):

| np0 real | ratio npo/np0 mediana | MAPE del npo reportado |
|---|---|---|
| 10 | 0.72 | 28.0% (dentro de la banda del propio estudio MATLAB) |
| 50–100 | ~0.5 | 46–55% |
| 1000 | 0.20 | 80.4% |

Cero sobreestimaciones en las 7.161 proyecciones: el sesgo es sistemático,
monótono en N, y compartido con MATLAB. Ese es el fenómeno que #449 corrige
del lado del reporting (§5.2), **sin tocar el modelo** (condición firmada).

### 4.5 Lo que SÍ eran bugs del port (y ya está corregido)

Que «casi todo es capas» no significa que el port fuera inmune. Dos
divergencias legítimas se encontraron, se midieron y se corrigieron — y el
método es parte del mensaje para el TFM: **diagnóstico con números reales
antes de lockear nada** (Fase 0).

- **#450 → PR #452 (bug Akf, «doble npo»)**: el cálculo de Akf usaba npo dos
  veces, comprimiendo el rango de df reportado. Síntoma medible: el dominio
  de df del corpus cambió de [1.5931, 2.1229] a [1.3760, 2.1454] tras el fix
  (la df se «descomprimió»). Corregido y pineado.
- **#493 → PR pendiente (bug Ckf, «exponente alrededor del cociente»)**: el
  tercer coeficiente del prefactor es `Ckf = npo / (dg²/dpo²)^(3/2)`, y en
  `buscafractal2012.m:26-32` el paréntesis del numerador cierra **antes** de
  la división: el `^(3/2)` es del denominador. El port aplicaba `.powf(1.5)`
  al cociente entero, calculando `npo^(3/2)/dg³` — el valor correcto
  **multiplicado por √npo**, exactamente, porque ese numerador *es* npo.
  Mismo patrón que #450 pero en el otro sentido: en Akf el exponente sí
  envuelve el cociente, y copiar esa forma sin releer los paréntesis es
  justamente lo que produjo el fallo. Síntoma medible: con el defecto, 944
  de los 998 valores de npo muestreados (6..2000 con paso 2, delta = 1)
  tenían `kf < 0` en algún Df — 1888 de 1995 si se muestrean todos los
  enteros — y el primer npo con banda negativa era 113 (114 en la rejilla
  de paso 2); corregidos, 0 de 998, con un mínimo de +1.459. La «negative notch» que el solver de #433 documentaba
  como propiedad del modelo era el síntoma de este error: los 677 casos
  históricos que fallaban convergen ahora **incluso sin** el barrido de
  rango completo que #433 añadió como salvaguarda. Evidencia completa en
  `docs/validation/493/`.
Tras ambos fixes, la suite del engine (424 tests) y la paridad pineada están
verdes en CI.

**#451 → PR #453 no fue un bug del port; fue una divergencia deliberada.**
Una versión anterior de este apartado decía que `apply_3d_correction_granulated`
«aplicaba la proyección sin el factor √(3/2)». No es así. MATLAB nunca usó
√(3/2). Su corrección del Rg granulado es un ajuste empírico que depende de δ:

`Rg₃D = Rg₂D + (2.165 − 19.315(δ−1))·10⁻⁵·Rg₂D^(2.928 + 5.414(δ−1))`
(`matlab_reference/fraktal/dimfrac2012.m:40`)

pyAgloGen3D la **sustituyó** por `Rg₂D·√1.5` (factor constante 1,224745),
validada en la Fase 0 de #451. La corrección sigue bajo el flag
`correction_3d`, que vale `False` por defecto en todas las capas, y el lote no
la consume. El campo `rg2d` (#449) guarda el radio **antes** de la corrección.

Fase 0 de #523, medida con
`aglogen_core/engine/examples/diagnostics/fraktal_matlab_parity_phase0.rs`
(evidencia en `docs/validation/523/`):

| Aspecto | MATLAB | pyAgloGen3D | Diferencia medida |
| --- | --- | --- | --- |
| Rg granulado (D4) | `dimfrac2012.m:40` | `Rg₂D·√1.5` | Con δ = 1 coinciden sólo en Rg₂D = 121,09 nm. Factor MATLAB ×1,041 en 50 nm, ×1,591 en 200 nm y ×3,250 en 400 nm |
| Rg vóxel y no granulado (D6) | `dimfrac2012.m:44`, `:48` | `apply_3d_correction_voxel` | 0 en Rg₂D = 1..1000 nm |
| Exponente `m` (D5) | `dimfrac2012.m:38-62` | `calculate_m_exponent` | 0 en las 6 ramas, con δ = 1, 1,1 y 1,15 |
| Límite de npo (D14) | `npo2>=5` sin redondear (`dimfrac2012.m:102`, `:180`) | `round(npo)<5` | Difieren cuando npo está en [4,5; 5) |
| Búsqueda de Df | barrido `dfmat=1:0.05:3` desde Df = 1 (`buscafractal2012.m:6`), sin corte previo | barrido completo [1, 3] (#433) | Mismo barrido. El corte previo de `precut_restaurado.patch` pone el piso siempre en 1,10 y no es de MATLAB |

Cinco hechos que salen de la medición:

- El coeficiente `2.165 − 19.315(δ−1)` se anula en δ = 1,112089. Con
  δ = 1,15, el Rg₃D es ≤ 0 a partir de Rg₂D = 74,84 nm.
- En el mini-corpus (992 casos, δ = 1,10, dpo = 25 nm) y con la corrección
  activada, la fórmula de MATLAB lleva a 148 casos a `Df fuera rango`, todos
  con factor ≥ 2,19. Con √1,5 los 992 convergen. En los casos que convergen
  con las dos, |ΔDf| es de 0,211 de media y llega a 0,605.
- Con δ = 1,15 sólo 124 de 992 casos dan resultado: 668 tienen Rg₃D ≤ 0.
- El respaldo `fminbnd` de `buscafractal2012.m:87-96` calcula `zpc` (línea 92)
  con `Azp` y `Bzp` intercambiados respecto a la línea 85. Cuando no hay
  cambio de signo, el respaldo nunca da resultado: si `fminbnd` cae fuera de
  (1,001; 2,999), `dfc = 0` y `dimfrac2012.m:69-82` informa `Df fuera rango`;
  sólo si cae en un punto interior `fun_aprox ≠ 0` y `dimfrac2012.m:100`
  informa `No hay convergencia`. Con δ = 1,10 los 148 fallos son
  `Df fuera rango`; con δ = 1,15 hay 179 `No hay convergencia` y 21
  `Df fuera rango`, un reparto que depende de que la Fase 0 sustituye
  `fminbnd` por una búsqueda de sección áurea.
- En producción hay 20 imágenes con Df < 1,10, que convergen con el motor
  actual (mínimo 1,0074). Por la lectura de la línea 6 (sin corte previo) y por
  los resultados del motor, el barrido de MATLAB debería encontrarlas; es una
  extrapolación, no una medición (MATLAB no se ejecutó sobre esas imágenes).
  El corte previo las perdería.

**«Idéntico a MATLAB» vale hoy sólo con estas condiciones:** la corrección
desactivada, la segmentación fija 10–240, el `dpo` fijo y el mismo δ. Aun
así, el Df difiere hasta 1,2·10⁻⁵ (medido: máx. |ΔDf| = 1,221·10⁻⁵, media
1,083·10⁻⁶). El punto de arranque solo produce una diferencia del mismo
máximo (MATLAB desde npo = 10⁶ frente a MATLAB desde npo = 50: 1,221·10⁻⁵).
MATLAB arranca en npo = 10⁶ (`dimfrac2012.m:68`) y el motor prueba varios
arranques. La tolerancia de 10⁻⁴ sale del criterio de parada de la iteración
(`incr = 10⁻⁴`): los dos paran cuando |ΔDf| < 10⁻⁴.

En D1–D4 el lado MATLAB recibe Rg₂D y Ap de `calculate_geometry` y
`color_segment` del propio motor, no de una transcripción de
`dimfrac2012.m:14-32`. D1 valida el solucionador, no la paridad de geometría ni
de segmentación.

---

## 5. Ejemplo trabajado completo (np0 = 100, escala verdadera)

Paso a paso por todas las capas, con los números del corpus #449:

1. **Realidad**: aglomerado con 100 primarias (np0 = 100), kf ≈ 1.3, df
   objetivo dentro del rango tuneable.
2. **Proyección 2D**: ~49 de las 100 primarias siguen «visibles» tras el
   solapamiento; el detector visual cuenta ~40–49 (capa 4).
3. **Calibración**: los blobs fusionados engañan al autocalibrador; el dpo
   estimado sube respecto del real (capa 2; a N=100 el MAPE del npo reportado
   ya está en 46–55%).
4. **Modelo (idéntico a MATLAB)**: con la misma imagen y el mismo dpo, df/kf/
   npodf coinciden con `dimfrac2012.m`. La divergencia observada hasta aquí
   viene de 1–3, no del modelo.
5. **Reporting**: la plataforma reporta `n_particles_counted = 40–49`
   (capa 3) y, desde #449, además `npo_corrected`:
   `npo_corrected = npo_visual · exp(A0 + A1·x1 + A2·x2 + A3·df)` con
   A0 = −1.803072660436069, A1 = +0.9327529053341171,
   A2 = −1.0784452535177451, A3 = +0.6769901278558698;
   dominio x1 ∈ [1.2949, 5.9433], x2 ∈ [0.3550, 3.7014],
   df ∈ [1.3760, 2.1454]; fuera de dominio → `null` (nunca un número falso,
   nunca rechazo: `npo_limit` sigue siendo la única vía de rechazo).
6. **Resultado medido** (gates T5 end-to-end sobre el batch path real, corpus
   completo de 21 tamaños, refit post-#452):

| Banda | MAPE sin corrección (b0) | MAPE con `npo_corrected` | view-mean corregido |
|---|---|---|---|
| S1 (N chico) | 45.6% | 26.8% | 16.1% |
| intermedio | 66.2% | 25.2% | 17.1% |
| S2 (N grande) | 79.2% | 26.2% | 18.4% |

Es decir: del 80.4% de error sistemático en N grande se baja a ~26% por vista
y ~16–18% por aglomerado (media de vistas), con cobertura de dominio
99.9–100% en condiciones de producción. La corrección es **aditiva**:
`npo_visual` se sigue reportando sin cambio, y el modelo MATLAB no se tocó.

**Lo que MATLAB haría con las mismas imágenes**: exactamente lo mismo que el
engine en los pasos 4–5 (`npodf`/`npo_visual` idénticos); MATLAB no tiene
`npo_corrected` (la corrección vive solo en la capa de reporting de la
plataforma).

---

## 6. Qué NO comparar (confusiones frecuentes)

- **FRAKTAL vs. box-counting**: miden cosas distintas (ajuste de ley de
  potencias sobre el conteo de primarias vs. escalamiento de cajas sobre la
  proyección binaria). Sus df pueden diferir legítimamente; hay un análisis
  dedicado en `docs/box_counting_comparison.md`.
- **Granulado 2012 vs. voxel 2018**: son dos algoritmos distintos de la
  propia referencia (`buscafractal2012.m` vs `buscafractal2018.m`); la
  plataforma los expone como `algorithm` y nunca mezcla sus poblaciones
  (regla: `npo_corrected` es `null` para voxel por contrato).
- **Absolutos en nm entre renders distintos**: solo los ratios adimensionales
  son invariantes a la escala de render (verificado < 1e-12); los absolutos
  requieren el mismo modo de escala de render (interna de la plataforma,
  docs/projection-scale-and-render-modes.md — no una divergencia entre
  plataformas).

## 7. Cómo reproducir las comparaciones (instrumentos)

Los instrumentos de Fase 0 viven sin versionar en `backend/scripts/`
(gitignored por diseño) sobre el checkout principal:

- `phase0_434_np0_estimation.py` — corpus reproducible y estimación npo/np0
  (la tabla de §4.4).
- `phase0_449_*` — set #449: corpus, refit OLS, recuperación multi-vista,
  zp inverso, y `phase0_449_t5_end2end_gates.py` (los gates G1–G4 de §5 con
  el artefacto compilado, no fórmulas en Python).
- Suite del motor (la paridad): 
  `cd aglogen_core && PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 cargo test -p aglogen-engine --release`

Salidas preservadas de la entrega #449: `/tmp/np0_449_t5_v2/gates.json`
(gates sobre el artefacto final) y `/tmp/np0_true_base/` (corpus post-#452).

## 8. Tabla resumen para el TFM

| Comparación | ¿Válida? | Resultado esperado |
|---|---|---|
| Misma imagen (proyección o fotografía) + mismo dpo: df/kf/npodf | Sí | Idénticos (tolerancia float); bugs históricos Akf/rg ya corregidos (#452/#453) |
| `npo_visual` plataforma vs. conteo visual MATLAB | Sí | Idénticos en la misma imagen; **ambos** subestiman np0 (física 2D) |
| `npo_corrected` vs. MATLAB | No aplica | MATLAB no lo tiene: corrección aditiva de reporting (#449), fuera del modelo |
| Fotografías reales (microscopía) vs. proyecciones sintéticas del estudio | Solo con declaración explícita | Naturaleza de imagen distinta y dpo verdadero desconocido (autocalibración obligada); el algoritmo es el mismo |
| dpo autocalibrado vs. dpo fijo | Solo con declaración explícita | Difiere; la autocalibración crece con N (19.7→32.2 nm) |
| FRAKTAL vs. box-counting | No | Algoritmos distintos midiendo cosas distintas |
| Granulado 2012 vs. voxel 2018 | No | Algoritmos distintos de la propia referencia |

## 9. Fuentes (todo en este repo)

- **Issues**: #434 (corpus y estimación, cerrada por superada), #449
  (contrato firmado de la corrección + evidencia completa en comentarios),
  #450 (diagnóstico Akf), #451 (rg).
- **PRs**: #452 (fix Akf), #453 (fix rg), #454 (entrega #449: `npo_corrected`
  end-to-end, gates T5, JD dual).
- **Docs**: `docs/fraktal-detector-fix.md` (cuantificación AA/NMS/top-30%),
  `docs/projection-scale-and-render-modes.md`, `docs/box_counting_comparison.md`,
  `docs/parametric-values-dpo-and-kf.md`.
- **Registro de evidencia**: `odd/tasks/449-npo-undercount.md` (L1–L22:
  desde el hallazgo hasta la entrega, con los números de cada paso).
- **Especificación MATLAB**: `matlab_reference/fraktal/` (`dimfrac2012.m`,
  `buscafractal2012.m`, `create2DImages.m`) — read-only.
