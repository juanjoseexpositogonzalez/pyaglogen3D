# #493 — `Ckf` mal portado desde MATLAB (queda ×√npo)

Corregir el tercer coeficiente del prefactor del modelo Fraktal 2012
(granulado) y entregar la evidencia que pide el pliego del propietario.

## Specs

- **S1 (informe, resumen):** «En `buscafractal2012.m` el exponente `^(3/2)`
  afecta solo al denominador. En el port a Rust, `.powf(1.5)` se aplica al
  cociente completo, con el numerador dentro. Eso calcula
  `(npo / dg²)^(3/2) = npo^(3/2) / dg³`, es decir, **el valor correcto
  multiplicado por √npo**.»
- **S2 (corrección):** `let ckf_dg2 = (p1 + p2) / p3; let ckf = ckf_numer /
  ckf_dg2.powf(1.5);` — «No hay que tocar `akf` ni `bkf`: coinciden con
  MATLAB con todos los dígitos.»
- **S3 (pruebas):** actualizar `test_prefactor_coefficients_match_matlab`
  («hoy fija el valor erróneo»), añadir un caso con `delta ≠ 1`, y tres
  pruebas sin referencia externa: geometría exacta del cuboctaedro
  (13, δ=1 → 1.4618643739859412, tol 1e-12), límite (npo=1e6 → 1.5308 ±
  0.001) y positividad (`kf(Df) > 1.4` para npo 6..5000, Df ∈ [1,3]) —
  «Es la prueba que habría detectado el error.»
- **S4 (criterio de referencia):** «Los valores de referencia de las
  pruebas proceden de MATLAB u Octave y el comentario lo dice.»
- **S5 (entregables, pliego):** cinco artefactos versionados en
  `docs/validation/493/` — referencia MATLAB, corpus antes/después, los 691
  sin barrido, recálculo de BD, trazabilidad y auditoría del port — más un
  correo final a jjeg1979@gmail.com con siete puntos. «Si algún paso falla
  o queda bloqueado, enviar el correo igualmente.»
- **S6 (fuera de alcance):** `kf_analytic` (modo cuboctaedro) y añadir nodos
  intermedios a la interpolación de `kf(Df)`.

## Tasks

- [x] **T1** — Verificar el defecto antes de tocar nada. Commit `5d7494a`.
- [x] **T2** — S2 + S3: fix y pruebas. Commit `5d7494a`.
- [x] **T3** — S5: `referencia_matlab.txt`, `trazabilidad.md`,
      `auditoria_port.md`; docs de paridad y CHANGELOG.
- [ ] **T4** — S5: corpus antes/después y los 677 sin barrido (sesión
      hermana, carril B).
- [ ] **T5** — S5: recálculo de BD — **bloqueado**, sin volcado.
- [ ] **T6** — PR, juicio cruzado, correo final.

## Log

- **L1 — verificación antes de implementar (5 vías):** paréntesis del `.m`
  leídos cierre a cierre; los seis casos del informe reproducidos (cociente
  Rust/MATLAB = √npo a seis decimales); `ckf_numer == npo` con error ≤
  3.4e-16, que es lo que hace el factor *exactamente* √npo; geometría
  cerrada del cuboctaedro (13/4.29231^1.5 = 1.4618643739859412, coincide
  con MATLAB y no con el port); y el límite (correcto → 1.5308; el port
  crecía hasta 1530 en npo = 1e6). El informe del propietario era correcto
  en todo.

- **L2 — censo del daño, medido:** con el defecto, 944 de los 998 valores de
  npo muestreados (6..2000 con paso 2, δ=1) tienen `kf < 0` en algún Df;
  corregido, 0 de 998, con mínimo +1.459. Muestreando todos los enteros:
  1888 de 1995. El primer npo con banda negativa es **113** con paso 1 (114
  en la rejilla de paso 2); el comentario
  de #433 dice «all at np0 >= 125». La hipótesis del propietario —que la
  «negative notch» era el síntoma y no una propiedad del modelo— quedó
  sostenida aquí y **confirmada** después por el corpus: los 677 casos
  históricos convergen con el fix *incluso con el pre-cut restaurado*
  (677/677, df medio 1.538 frente a 1.92 con el bug).

- **L3 — el test que fijaba el fallo:** `test_prefactor_coefficients_match_matlab`
  afirmaba en su comentario venir de MATLAB, y sus tres números se
  reproducen exactamente con `Akf`, `Bkf` del `.m` y `Ckf × √6`. La
  referencia venía de un port que ya tenía el fallo. Corregido el valor y
  el comentario. **Lección:** un test puede estar verde durante diez meses
  y estar certificando el error, si su referencia se tomó del propio código.

- **L4 — S4 no se pudo cumplir como está escrita:** no hay MATLAB ni Octave
  en esta máquina (comprobado y dicho en la issue antes de implementar).
  Los valores de paridad salen de evaluar el **texto** del `.m` en
  binary64, y el fichero lo dice sin adornos; el árbitro real son las tres
  pruebas que no dependen de ninguna referencia externa. Si el propietario
  ejecuta el `.m`, se regeneran.

- **L5 — una regresión que no era del fix:** `test_scientific_variant_skips_otsu_binary_image`
  dejó de converger. Causa medida: su `dpo_hint` era 25 nm para una imagen
  cuyos monómeros miden 12 nm (discos de 3 px a 50 px/100 nm), y sólo
  «convergía» porque el prefactor inflado fabricaba una raíz (kf(3) = 13.70
  frente a 1.94). Con un dpo coherente resuelve a Df = 2.66. Además su doc
  afirmaba que la variante Scientific da resultados idénticos a Otsu: no
  puede, porque Presentation analiza con ventana 10..240 que recorta
  justamente los 0 y 255 de una binaria — que es por lo que Scientific la
  ensancha. Corregidos test y doc; no se debilitó nada.

- **L6 — `engine_version` no sirve para trazar esto:** se rellena con
  `aglogen_core.version()` = `CARGO_PKG_VERSION` = «0.1.0», constante desde
  siempre, y la ruta de batch ni lo escribe. Un análisis de antes y otro de
  después llevan el mismo valor. Para seleccionar qué recalcular hay que ir
  por fecha + algoritmo. Recomendación aparte: subir la versión del crate
  cuando cambie el comportamiento numérico.

- **L7 — hallazgo de la auditoría, sin tocar código:** `buscafractal2012.m`
  define `zp` de dos formas distintas en el mismo archivo — líneas 48/55/64
  usan `Azp-1+(Bzp+1-Azp)`, la 92 invierte a `(Bzp-1)+(Azp+1-Bzp)`. Solo
  afecta al residuo `fun_aprox`, no a Df ni a kf. El port usa la forma que
  resuelve. Copiar la 92 sería propagar lo que probablemente es una errata
  del original; queda señalado para decisión del propietario.
