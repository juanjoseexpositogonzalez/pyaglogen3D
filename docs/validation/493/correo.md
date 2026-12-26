# Correo final — incidencia #493

**Por qué está aquí en vez de enviado:** el pliego pide un correo a
jjeg1979@gmail.com al terminar. Ninguna de las dos sesiones tiene
herramienta de correo configurada (solo `mail`/`sendmail` de macOS sin
configurar, que no entrega). Queda redactado para enviarlo a mano. Si hay
una vía de envío disponible, se usa y se marca aquí.

**Estado: completo.** Ya no quedan huecos por rellenar: los siete puntos
están cerrados con sus cifras definitivas y los enlaces a los PR fusionados.
El texto de abajo, desde «Para:», es el correo tal cual se envía.

---

**Para:** jjeg1979@gmail.com
**Asunto:** pyAgloGen3D: corrección de Ckf completada (incidencia 493)

Hola:

Queda corregido el `Ckf` del modelo Fraktal 2012 (granulado) y generada la
evidencia. Resumen por los puntos que pediste.

**1. Dónde está**

- Corrección fusionada: **PR #494** (commit del fix `5d7494a`, merge
  `fcc4be5`).
- Evidencia del recálculo en producción: **PR #495** (merge `e21a3c2`).
- Todos los ficheros: `docs/validation/493/` en el repositorio.

**2. Valores de referencia de MATLAB u Octave**

**No ha sido posible ejecutarlos.** En la máquina no hay MATLAB ni Octave
instalados, y se dijo en la issue antes de implementar. Los valores de
`referencia_matlab.txt` salen de evaluar el **texto** de
`buscafractal2012.m` con sus reglas de precedencia, y coinciden dígito a
dígito con los que aportaste en el informe — lo cual es una comprobación
cruzada, no una fuente independiente: ambos evalúan el mismo texto.

Para no depender de eso, tres de las pruebas nuevas no usan ninguna
referencia externa: la geometría cerrada del cuboctaedro
(`13 / (3/5 + 4·(12/13))^{3/2} = 1.4618643739859412`; ojo a la convención: `dg = 2·Rg`, así que quien rehaga la cuenta con `Rg²` en vez de `dg²` obtiene 11.69 y creerá que el árbitro está mal), el límite para npo
grande (`(10/3)·(25/42)^{3/2} = 1.5308`) y la positividad de `kf(Df)`. Si
ejecutas el `.m` y algo difiere en más de 1e-10 relativo, la tabla está
mal y la geometría cerrada es el árbitro.

**3. Los casos históricos sin el barrido de #433**

**677 de 677 convergen** con la corrección y con el pre-cut restaurado
(sin el barrido de rango completo). Df medio 1.538, frente a 1.92 que daban
con el defecto. **Tu hipótesis queda confirmada**: la «negative notch» era
el síntoma de este error, no una propiedad del modelo, y la salvaguarda de
rango que añadió #433 ya no hace falta para esos casos.

Nota sobre el número: el grupo histórico son **677**, no 691. El 691 venía
de un comentario en el código de #433 y no es reproducible hoy — el motor
cambió desde entonces (#450 en Akf, #451 en rg). El grupo se reconstruyó
ejecutando el wheel histórico y quedándose con los fallos con np0 ≥ 125.

**4. Recálculo de los análisis guardados**

**Hecho**, con el acceso que diste al servidor. Resultados en
`recalculo_fraktal_2012.csv` (una fila por imagen) y `recalculo_resumen.md`.

Primero, un aviso sobre el alcance: **la tabla `fraktal_analyses` está vacía
en producción (0 filas)**. Lo que existe y está afectado son **247 lotes
`granulated_2012`: 7922 imágenes en 23 proyectos**. De ellas, **1816 nunca
convergieron**, y van contadas en todos los porcentajes de abajo. El lote
`voxel_2018` (84 imágenes) no está afectado.

Antes de medir nada se comprobó que el montaje reproduce lo que tienes
guardado, **y la primera vez falló**: reproducía las 420 imágenes de
simulación pero solo 4 de las 7502 externas. El motivo resultó ser que tus
lotes externos se calcularon el 9 y 10 de diciembre, y el motor cambió varias
veces después. Reconstruido el motor tal como estaba el 10 de diciembre,
reproduce **6106 de 6106 valores guardados** y **7922 de 7922 estados**
(las otras 1816 imágenes nunca convergieron: no tienen valor que comparar,
solo estado). Con eso la comparación significa algo.

Eso obliga a separar los efectos, porque mezclarlos da una cifra falsa. Para
no adjudicar a ojo, se recalculó también con un motor intermedio y cada
cambio se midió por separado. **Lo que cambia por la corrección de `Ckf`
sola** (mismo motor, una línea de diferencia): `df` se mueve una media de
**−0.106** y una mediana de **−0.109** (p5 −0.417, p95 +0.216). **Ninguna
imagen queda igual, y de tus 247 lotes ninguno queda intacto**; el 70 %
cambia más de 0.1. El `kf` corregido cae en una banda estrecha, **[1.87,
2.18]**, frente a [0.23, 8.14] sin la corrección.

Un matiz que conviene no exagerar: en el corpus sintético el defecto producía
`kf` **negativos** en 944 de 998 casos, pero **en tus datos reales no hay ni
un solo `kf` negativo**. Aquí el daño es un desplazamiento de `df` y `kf`, no
un cambio de signo.

**5. Cambios de estado**

En tus datos de producción, separando las causas con motores intermedios:
**la corrección de `Ckf` hace converger 193 imágenes que no convergían
inmediatamente antes de ella, y deja de converger 7**.

Si redespliegas, el balance completo es este: pasarían a tener Df **1216**
imágenes, y **11 de las que hoy lo tienen lo perderían** — neto **+1205**.

De esas 1216, **179 son mérito exclusivo de esta corrección** (las otras 14
de las 193 ya tenían Df guardado) y **1037 ya convergen sin ella**: 944
gracias al barrido completo que trajo #433 —tu hipótesis sobre la «negative
notch»— y 93 a #450/#449/#451. Lo digo así de separado a propósito: si
alguien lee «1216 imágenes pasan a converger» y se lo apunta a esta
incidencia, se equivoca en 1037.

Y el cambio que percibirías en las que ya tienen Df: sobre las 6095
comparables, `df` se mueve una mediana de **−0.079** (p5 −0.417, p95 +0.230).

De las que siguen sin converger tras la corrección (**611**), 583 es porque
no hay cambio de signo en el rango —no hay raíz que encontrar— y 28 porque el
número de partículas primarias queda bajo el umbral mínimo.

Sobre el corpus sintético de 7502 casos: **17 pasan de converger a no
converger, y ninguno al revés**.

Se ejecutaron también sin el barrido, que es lo que decide si son una
pérdida o una limpieza: **0 de 17 convergen** (11 «Bisection method failed
to converge» y 6 «Fractal dimension outside valid range»). Fallan igual con
barrido y sin él, o sea que **no hay raíz en [1, 3]** y el barrido tampoco
los salvaba. Son agregados pequeños y compactos (np0 10–125 con Df objetivo
2.3–2.5) cuyas raíces las fabricaba el prefactor inflado: con la física
correcta, «no converge» es la respuesta honesta y no una regresión. La
tabla caso a caso está en `corpus_resumen.md`.

**Recomendación, que no hemos ejecutado porque es decisión tuya:** la
salvaguarda de rango completo que añadió #433 ya no tiene trabajo. En el
corpus completo de **7502 casos** se comprobó que, con la corrección,
pre-cut y barrido dan resultados **bit-idénticos**: los mismos 19 fallos y
máxima diferencia en Df de 0.0. En el grupo histórico el pre-cut da 677/677
igual que el barrido, y en los 17 no encuentra nada ninguno de los dos. Si
se retira, conviene hacerlo en su propio cambio y con esta evidencia citada.

**6. Auditoría del port**

**11 sitios revisados, 1 erróneo** — el de esta incidencia, ya corregido.
Los otros diez están bien, incluido `Akf`, donde el exponente **sí** envuelve
el cociente: ése es justamente el contraste que explica cómo se coló el
fallo en `Ckf`.

Un hallazgo extra, que no es un error del port: `buscafractal2012.m` define
`zp` de dos formas distintas en el mismo archivo (líneas 48/55/64 frente a
la 92, con `Azp` y `Bzp` intercambiados). Solo afecta al residuo informado,
no a `Df` ni a `kf`. **No se ha tocado**: si la línea 92 es intencionada,
nuestro residuo difiere del de MATLAB; si es una errata, copiarla sería
propagar un fallo. Decisión tuya.

**7. Lo que queda pendiente**

- **Recálculo de la base de datos (§3)**: hecho (punto 4). **No se ha escrito
  nada en producción**: todo se hizo sobre una copia de solo lectura, y los
  temporales que se dejaron en el servidor ya están borrados. **Recalcular o
  no los 247 lotes guardados, y con qué aviso a quien los consulte, es
  decisión tuya.**
- **Qué corre en el servidor**: producción despliega `main`. Se comprobó
  inspeccionando el VPS —el árbol desplegado coincide con `main` fichero a
  fichero— después de que una versión anterior de este informe afirmara lo
  contrario por un ref local desactualizado. Importa para esto: **la
  corrección no está en producción hasta que `develop` se fusione en `main`
  y se redespliegue**.
- **Valores de MATLAB/Octave (§1)**: bloqueado por no tener ninguno de los
  dos instalados. Si prefieres que se instale Octave, se hace.
- **Este correo**: enviado a mano por no haber herramienta de correo.
- Dos cosas que han aparecido y merecen decisión aparte: la inconsistencia
  de `zp` en el `.m`, y que **`engine_version` no sirve para trazar nada**
  — se rellena con `CARGO_PKG_VERSION`, que es «0.1.0» constante desde el
  primer día, y la ruta de batch ni lo escribe. Convendría subir la versión
  del crate cuando cambie el comportamiento numérico.

Un saludo.

---

**Adjuntos:** `referencia_matlab.txt`, `corpus_antes_despues.csv`,
`corpus_691_sin_barrido.csv`, `corpus_resumen.md`, `grupo_691_fallos_a1.csv`,
`precut_restaurado.patch`, `recalculo_resumen.md`,
**`recalculo_fraktal_2012.csv`** (7922 filas, una por imagen),
`trazabilidad.md` y `auditoria_port.md`.
