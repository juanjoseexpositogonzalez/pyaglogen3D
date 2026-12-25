# Trazabilidad — incidencia #493 (`Ckf` multiplicado por √npo)

## Commit que introdujo la línea

```
8815236caad414ff46b5112af4647d99ba77a545
2026-02-18 08:14:53 +0100
Juan José Expósito González
feat: FRAKTAL fractal analysis integration (#12)
```

La línea **nació ya con el fallo**. En el diff de ese commit aparece
literalmente:

```rust
+    let ckf = (ckf_numer / ((ckf_denom_part1 + ckf_denom_part2) / ckf_denom_part3)).powf(1.5);
```

No hubo una versión correcta que luego se rompiera: el port se escribió así
desde el primer día. El commit `0330621` (2026-04-17, *refactor: split
aglogen_core into workspace*) solo movió el archivo de sitio, y por eso
aparece en una búsqueda ingenua restringida a la ruta actual.

Corregida en `5d7494a` (rama `fix/493-ckf-prefactor`).

## Versiones publicadas que lo incluyen

**Todas, desde el 18 de febrero de 2026.** El repositorio no usa etiquetas
de versión (`git tag` está vacío), así que una "versión publicada" es un
merge a `main`: hay **338** merges a `main` posteriores a ese commit, y
todos arrastran la línea. En la práctica: cualquier análisis Fraktal 2012
(granulado) ejecutado en producción desde entonces usó el `Ckf` erróneo.

El algoritmo **voxel 2018 no está afectado**: no comparte esta expresión
(ver `auditoria_port.md`).

## `engine_version`: existe, pero no sirve para discriminar

El campo está declarado en los dos modelos
(`fractal_analysis/models.py:79` y `:210`) y **sí se rellena** en tres
puntos de `fractal_analysis/tasks.py` (líneas 237, 479, 651) con
`aglogen_core.version()`.

El problema es qué devuelve esa función:

```rust
// aglogen_core/python/src/lib.rs:2039
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}
```

y `CARGO_PKG_VERSION` ha sido **`0.1.0` constante** durante toda la vida del
proyecto (`aglogen_core/engine/Cargo.toml:3` y `python/Cargo.toml:3`). Por
tanto:

- Un análisis guardado antes de esta corrección y otro posterior llevan
  **exactamente el mismo `engine_version`: `0.1.0`**.
- El campo **no permite** separar lo calculado con el defecto de lo
  calculado sin él, ni marcar lo ya recalculado.
- Además, la ruta de **batch** (`services/batch.py`) **no escribe el campo
  en absoluto**, así que los análisis de lote ni siquiera lo llevan.

**Consecuencia práctica para el recálculo (§3 del pliego):** no se puede
usar `engine_version` como criterio de selección ni como marca de "ya
recalculado". Hay que discriminar por **fecha** (todo lo anterior al
despliegue de este fix está afectado) y por **algoritmo**
(`granulated_2012`; el voxel 2018 no lo está).

**Recomendación**, para que el próximo incidente sea trazable: subir la
versión del crate en el mismo PR que cambia el comportamiento numérico, o
añadir a la respuesta un identificador del build (el SHA corto del commit
del motor). Es trabajo aparte de esta incidencia y merece su propia
decisión.

## Proyectos con análisis afectados

**No se ha podido obtener. Bloqueado por falta de acceso a datos.**

El recuento exige consultar la tabla `FraktalAnalysis` de producción
(o un volcado), y en esta máquina:

- no hay PostgreSQL escuchando (conexión rechazada en el puerto 5433),
- no hay ningún volcado de la base de datos,
- no hay credenciales de producción.

Lo que se puede afirmar sin la base de datos: están afectados **todos** los
análisis con `algorithm = granulated_2012` creados antes del despliegue de
`5d7494a`, sin excepción, porque el defecto es determinista y no depende de
la entrada. El criterio de selección queda escrito arriba para ejecutarlo en
cuanto haya volcado o acceso.
