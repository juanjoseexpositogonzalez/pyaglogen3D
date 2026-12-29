# #197 — Un importado en nm se dibuja multiplicado por su radio medio

Contrato aprobado en la issue [juanjoseexpositogonzalez/pyaglogen3D#197](https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/197)
(`status:approved`). Un importado cuyas coordenadas **ya vienen en nm** se dibuja, se tabula
y se exporta multiplicado por su propio radio medio: 12 nm se leen como 144.

## Replanteo: por qué no la salida «leer la unidad y no escalar»

El primer intento (rama descartada, PR #348 cerrado) añadió el guard **solo** al shim de
TypeScript. El judgment day encontró un defecto crítico, verificado: `units.ts:7-9` exige
coincidir **byte a byte** con `params.py`, y el backend usa el mismo factor en la exportación
CSV (`views.py:1189,1299,2288`), en `scale_factor_nm` (`views.py:173`) y en el
`pixels_per_100nm` de las proyecciones (`tasks.py:2743-2745`). Resultado: la pantalla decía 1
y el export seguía diciendo 12 — **un número equivocado nuevo**, dentro de un fichero nm.

Regla que sale de ahí y gobierna este trabajo: **el shim se toca en los dos lados o no se toca.**

## Specs

**S1.** El factor de escala tiene un valor explícito y opcional, `scale_nm`, que **manda sobre
todo lo demás** cuando es un número positivo y finito, en **ambos** shims y en el mismo orden:
`params.scale_nm` → `primary_particle_diameter_nm` → `primary_particle_radius_nm × 2` →
50.0. El invariante de paridad TS↔Python se mantiene: mismos casos, mismo resultado.

**S2.** La importación estampa `scale_nm = 1.0` cuando la geometría **ya está en nm**:
- **CSV** cuya unidad declarada no es `"dimensionless"` (el parser pone `unit = "nm"` por
  defecto cuando falta).
- **`.mat`**, cuya convención documentada en `mat_parser.py:24-27` es que «todas las
  distancias están en la misma unidad que la columna de radio», o sea la unidad física del
  fichero.

`primary_particle_diameter_nm` **sigue siendo el diámetro físico real** (`2 × mean_radius`),
así que el panel de parámetros no miente.

**S3.** Un import **adimensional** (`unit = "dimensionless"`) **no** lleva `scale_nm` y sigue
cayendo al diámetro por defecto: es arbitrario pero consistente, y el contrato lo dice.

**S4.** Testigo de valor en las **dos** superficies, porque el bug estaba en las dos:
- pantalla: importado en nm de radio uniforme 12 → la primera fila de «Show values» dice `12.0nm`;
- export: la columna `radius_nm` del CSV exportado dice `12`, no `144`.

**S5.** Paridad de shims: por cada caso nuevo del shim de TypeScript hay un caso en
`backend/apps/simulations/tests/test_params_shim.py` con el mismo resultado. Es la prueba
que el primer intento no tenía y que habría atrapado el crítico.

**S6.** Delta de OpenSpec en la capability `rg-unit-contract`, que hoy exige
«`rg_engine × (D_nm/2)`» y «los importados se resuelven por el mismo shim **sin casos
especiales**». Con `scale_nm` no hay caso especial: hay un campo de entrada más, igual en los
dos lados. El delta tiene que decir eso, y cumplir las reglas 1-8 del `AGENTS.md` (bloque
`MODIFIED` reconstruido **desde el canónico**, comparado texto a texto, no de memoria).

## Tasks

| ID | Qué | Specs |
| --- | --- | --- |
| T1 | `scale_nm` como primera prioridad en `params.py` y en `units.ts`, simultáneamente | S1, S5 |
| T2 | El import estampa `scale_nm = 1.0` (CSV y `.mat`), sin tocar el diámetro físico | S2, S3 |
| T3 | Testigos: paridad de shims, valor en pantalla y valor en el export CSV | S4, S5 |
| T4 | Delta de OpenSpec en `rg-unit-contract` | S6 |

## Log

**L1** (contrato de la issue, verbatim): «Un aglomerado **importado por CSV cuyas coordenadas
ya vienen en nanómetros** se dibuja y se tabula **multiplicado por su propio radio medio**.»

**L2** (cadena medida): `get_scale_factor_nm = diámetro / 2` en ambos shims; el import estampa
`primary_particle_diameter_nm = 2 × mean_radius`; el frontend multiplica por ese factor.

**L3** (primer intento, descartado): guard solo en TS → pantalla y export discrepan. PR #348
cerrado sin mergear; análisis completo en el comentario `6927055916` de la issue.

**L4** (hallazgos del judgment day que este replanteo absorbe): invariante de paridad roto
(crítico); spec `rg-unit-contract` sin delta; `.mat` sin arreglar **ni declarar**; sensibilidad
a mayúsculas mal justificada porque el parser solo normaliza cuando la unidad falta; y eran
**nueve** consumidores, no ocho.

**L5** (decisión de enfoque): de las tres salidas del contrato, **la tercera** —separar la
unidad del array del diámetro de partícula— es la única que no puede desincronizar los shims,
porque el campo nuevo entra con el mismo orden en los dos lados.
