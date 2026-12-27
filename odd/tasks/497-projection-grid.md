# #497 — Elegir la grilla de proyecciones por nº de puntos (n_az × n_el) o por paso de ángulo (az_step / el_step)

Issue: juanjoseexpositogonzalez/pyaglogen3D#497 (`status:approved`, `type:feat`).

## Specs

- **S1 (persona, verbatim):** «A la hora de analizar proyecciones. En la pantalla principal está el número de puntos en elevación y azimuth que queremos, mientras que si analizamos proyecciones en batch está de forma diferente (con pasos de ángulo). Revisa y pon para que el usuario pueda elegir las dos.»
- **S2 (decisión de la persona, 2026-12-26):** al elegir «por número de puntos» (n_az × n_el) la grilla se **unifica con polos deduplicados** — `n_az·(n_el−2)+2`, igual que la pantalla principal (R1) — también en los análisis y el export batch.
- **S3 (decisión):** las dos formas se ofrecen **en las tres pantallas**: export principal (`ProjectionControls`), export batch (`BatchProjectionExportPanel`) y análisis de proyecciones (estudio y simulación).
- **S4:** la forma «por pasos» (az_step/el_step) queda **como hoy** (sin dedup de polos).
- **S5 (fuera de alcance):** no se añade dedup a la grilla por pasos; `fibonacci` y `legacy` intactos; R1 de `projection-export-contract` sin cambios.

## Tasks

- T1 (S1–S4) Backend: `fractal_analysis/views_analyze_simulations.py` `_parse_config`/`_view_count`, `simulations/services/projection.py::_compute_directions`, `simulations/serializers.py` (export batch), `simulations/views.py` `_export_projections_modern`; tests en los 3 archivos.
- T2 (S1–S4) Frontend: selector **Grid definition** (Number of points / Angle step) en `ProjectionControls`, `AnalyzeSimulationsPanel`, `AnalyzeSimulationProjectionsPanel`, `BatchProjectionExportPanel`; `api.ts` tipos; `projection-grid.ts` (`deriveGeneratedDirections`); tests.
- T3 (S1–S5) ODD + PR + JD dual + gates.

## Log

- **L1 — pedido (verbatim):** «A la hora de analizar proyecciones. En la pantalla principal está el número de puntos en elevación y azimuth que queremos, mientras que si analizamos proyecciones en batch está de forma diferente (con pasos de ángulo). Revisa y pon para que el usuario pueda elegir las dos.»
- **L2 — exploración:** pantalla principal (`ProjectionControls.tsx`) en `grid` pide `n_az`/`n_el` (fórmula R1 `n_az·(n_el−2)+2`, polos deduplicados; backend `simulations/views.py` → `aglogen_core.generate_direction_grid`); los paneles de análisis (`AnalyzeSimulationsPanel.tsx`, `AnalyzeSimulationProjectionsPanel.tsx`) y el export batch (`BatchProjectionExportPanel.tsx`) piden `az_step`/`el_step` (bucle `az 0..<360`, `el −90..90` sin dedup; `services/projection.py::_compute_directions`; `fractal_analysis/views_analyze_simulations.py::_parse_config`/`_view_count`; `simulations/serializers.py`). Las grillas no son equivalentes (30°/30° = 84 direcciones con polos repetidos vs 62 con n_az=12, n_el=7).
- **L3 — decisiones de la persona (2026-12-26):** «por puntos» unificado con polos deduplicados (R1) también en análisis y export batch; «por pasos» sin cambios; ofrecer las dos en las tres pantallas; las gráficas con opciones mal visibles van en #498.
- **L4 — implementación backend:** `_parse_config` acepta en `grid` `{n_az,n_el}` (enteros, n_az≥1, n_el≥2) o `{az_step,el_step}` (1..360) con default por pasos sin cambios; rechaza config ambigua (ambas formas) e incompleta; `_view_count` y `_compute_directions` replican R1 exactamente (`generate_direction_grid`) — testigo de igualdad contra `aglogen_core.generate_direction_grid`; el serializer del batch acepta puntos en `grid` (legacy sigue solo pasos); `_export_projections_modern` acepta pasos en `grid` (misma semántica que análisis) y rechaza mezcla/parcial.
- **L5 — implementación frontend:** selector «Grid definition» en los 4 paneles; por defecto no cambia nada (export principal en puntos 10×5; análisis y export batch en pasos 30/30); `computeStepGridCount` replicando el bucle del backend para el preview; `api.ts` tipos; `deriveGeneratedDirections` entiende `grid`+pasos.
- **L6 — gates:** pytest 2364 passed / 5 skipped (con wheel de develop); ruff 275 (= baseline; dos B904 nuevos corregidos con `from None`); mypy 1648 (< 1649 CI); vitest 1725 passed; eslint 0 errores (8 warnings = base); tsc limpio.
- **L7 — JD ronda 1 (8cacc16): A request_changes (1 HIGH + 6 WARNING + 3 SUGGESTION), B request_changes (2 HIGH + 1 WARNING + 2 SUGGESTION).** Hallazgos y estado:
  · **A-001 HIGH** colisiones de nombre en grillas finas de puntos (filenames redondean a grados enteros: n_az>360 o n_el>181 colisionan) → **corregido**: topes `GRID_MAX_AZ=360`, `GRID_MAX_EL=181` en `parse_points_grid` compartido.
  · **B-001 HIGH** sin tope superior en batch (651k renders con n_az=999999) → corregido con los mismos topes; los pasos quedan acotados a [1,360] en el serializer (antes `>0`).
  · **B-002/A-002 (HIGH/W)** la rama de puntos de `_compute_directions` no estaba gateada a `mode=="grid"` (legacy con n_az/n_el devolvía la grilla de puntos) → **corregido** con `mode == "grid"` + test `test_legacy_extra_point_keys_do_not_switch_the_sweep`.
  · **A-004/B-004** `int()` truncaba floats (10.6→10) y aceptaba strings/bools → `_grid_int` estricto (rechaza no enteros) en `parse_points_grid`, con tests.
  · **A-005** CRLF de 5 archivos (views.py, serializers.py, services/projection.py, BatchProjectionExportPanel.tsx, api.ts) → **restaurado**.
  · **A-006** specs/docstrings desactualizados → **pendiente** (docstrings de `_export_projections_modern` ya actualizado; faltan: serializer class docstring, `views_analyze_simulations` module docstring, OpenSpec change para `batch-projection-export` y `projection-export-contract`).
  · **A-007** `modeConfigToGridConfig` usaba `el_step = 90/(n_el−1)` (la mitad del span real 180/(n_el−1)) → **pendiente** en frontend + tests de `projection-grid.test.ts` (los que esperan 22.5/15).
  · **A-008** faltan tests: paridad con pasos no enteros en `computeStepGridCount` (p.ej. 70/45), batch E2E de 10×5 = 32 PNGs, legacy+puntos → **pendiente**.
  · **A-009** handling inconsistente de input inválido entre paneles (clamp silencioso vs error inline vs 400) → pendiente de decisión; **A-010/B-003/B-005** sugerencias (dedupe helpers, viz del hemisferio deduplica el polo en pasos — pre-existente, helper de servicio público) → pendientes de revisión.
  · Frontend topes: `max` de inputs (n_az 360, n_el 181) y redondeo consistente de puntos (`Math.round`) → **pendiente**.
  · Tests backend agregados y verdes (76 en los 3 archivos; falta re-gate completo y ronda 2).
