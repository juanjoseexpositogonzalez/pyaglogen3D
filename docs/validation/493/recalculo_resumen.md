# Recálculo de `FraktalAnalysis` guardados en BD — §3 (#493)

## Estado: BLOQUEADO

No hay base de datos con datos accesibles desde esta máquina:

- PostgreSQL local: `backend/.env` apunta a `localhost:5433`; la conexión es
  rechazada (`connection refused`), no hay servicio corriendo.
- No hay volcado (`*.sql`, `*.dump`) en el repositorio ni en el entorno, ni
  credenciales de producción.

Por eso `recalculo_fraktal_2012.csv` **no existe todavía**. Este fichero
registra el estado y la metodología lista para ejecutarla el día que haya
volcado o acceso.

## Metodología (lista para correr)

1. **Selección de filas** — `FraktalAnalysis` con `algorithm = granulated_2012`
   (el voxel 2018 no está afectado: no comparte la expresión de `Ckf`, ver
   `auditoria_port.md`). **No sirve filtrar por `engine_version`**: se rellena
   con `CARGO_PKG_VERSION` = `0.1.0` constante y la ruta batch ni lo escribe
   (ver `trazabilidad.md`), así que la selección es por **fecha**
   (anterior al merge del fix) **+ algoritmo**.
2. **Recálculo** — para cada fila, reconstruir su entrada (imagen/parámetros de
   análisis) y volver a ejecutar `fraktal_granulated_2012` con el wheel del
   fix (`5d7494a`), con los mismos parámetros guardados (`npix`, `dpo`,
   `delta`, `correction_3d`, `pixel_min/max`, `npo_limit`, `escala`).
3. **Columnas** del CSV (según el pliego): `id`, `proyecto`, `source_type`,
   `npo`, `delta`, `df_antes`, `kf_antes`, `npo_antes`, `jf_antes`,
   `estado_antes`, `df_despues`, `kf_despues`, `npo_despues`, `jf_despues`,
   `estado_despues`.
4. **Resumen**: número de análisis afectados y recalculados; distribución del
   cambio en `df` y `kf` (media, mediana, p5, p95, máximo) por tramos de
   `npo` (<50, 50–125, 125–500, >500); cambios de estado en cada sentido con
   su motivo; filas no recalculables y por qué.

## Qué esperar (medido en el corpus, no en BD)

Sobre los 7 483 casos que convergen antes y después (ver
`corpus_antes_despues.csv`):

- **Δdf**: mediana **−0.088**, p5 −0.402, p95 +0.243, mínimo −0.544,
  máximo +0.515.
- **Δkf**: mediana **+0.207**, p5 −0.498, p95 +1.297, mínimo −0.948,
  máximo +1.649.
- **Cambios de estado**: 17 casos pasan de `success` a `failed` (NoSignChange
  honesto: raíces que el prefactor inflado fabricaba; también fallan sin el
  barrido), 0 al revés. De los 2 fallos previos (ambos `npo < npo_limit`), uno
  sigue siendo `npo < npo_limit` y el otro pasa a fallar por Df fuera de rango
  (no_sign_change). Los 19 fallos tras el fix: 11 bisection + 7 Df fuera de
  rango + 1 `npo < npo_limit`.

No es cosmético: los análisis guardados cambian de verdad (colas de ±0.5).
