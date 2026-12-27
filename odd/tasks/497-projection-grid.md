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
