# Correo final — incidencia #493

**Por qué está aquí en vez de enviado:** el pliego pide un correo a
jjeg1979@gmail.com al terminar. Ninguna de las dos sesiones tiene
herramienta de correo configurada (solo `mail`/`sendmail` de macOS sin
configurar, que no entrega). Queda redactado para enviarlo a mano. Si hay
una vía de envío disponible, se usa y se marca aquí.

**Los huecos `<...>` se rellenan cuando cierren los entregables que faltan.**

---

**Para:** jjeg1979@gmail.com
**Asunto:** pyAgloGen3D: corrección de Ckf completada (incidencia 493)

Hola:

Queda corregido el `Ckf` del modelo Fraktal 2012 (granulado) y generada la
evidencia. Resumen por los puntos que pediste.

**1. Dónde está**

- Cambio fusionado: `<enlace al PR>` (commit `5d7494a`).
- Evidencia: `docs/validation/493/` en el repositorio.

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

**Bloqueado.** No hay PostgreSQL accesible en esta máquina (conexión
rechazada), ni volcado, ni credenciales de producción. La metodología queda
escrita para ejecutarla en cuanto haya un volcado.

Lo que sí se puede decir del tamaño del cambio, medido sobre el corpus de
7502 casos: la mediana de la variación de `df` es **−0.088** (p5 −0.402,
p95 +0.243) y la de `kf` **+0.207** (p5 −0.498, p95 +1.297). No es
cosmético: los resultados guardados cambian de verdad.

**5. Cambios de estado**

Sobre el corpus de 7502 casos: **17 pasan de converger a no converger, y
ninguno al revés**.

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

- **Recálculo de la base de datos (§3)**: bloqueado por falta de volcado o
  acceso. Hace falta que lo proporciones.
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
`precut_restaurado.patch`, `recalculo_resumen.md`, `trazabilidad.md` y
`auditoria_port.md`. Falta `recalculo_fraktal_2012.csv`, que depende del
acceso a los datos (ver punto 4).
