# #472 — FRAKTAL analysis directly from the simulation page (no ZIP)

Deliver the approved issue #472: the "Analyze projections" button on a completed
simulation's page opens a projection-config panel and launches a server-side
FraktalBatch in one action — no ZIP export, no upload. 5 tasks (T1–T5).

## Specs

- **S1 (D1, entry point):** «el botón \"Analyze projections\" de la página de una simulación completada abre un panel/diálogo con la configuración de proyecciones: `grid` (paso az/el, default 30°/30°) o `fibonacci` (N, default 50), `img_size` (default 512) y `algorithm` (default `granulated_2012`) — las mismas opciones que ya ofrece el export de esa pantalla.»
- **S2 (D2, one action):** «al lanzar, el servidor renderiza las proyecciones de esa simulación con el mismo pipeline del export (`render_projection_dual_png`, misma escala por imagen) y crea **un `FraktalBatch`** con `origin=\"simulation\"`, `sim_id`, `sim_dpo_nm = get_primary_particle_diameter_nm(params)` (reutilizando `_analyze_one_simulation` de #456, que ya es study-agnostic). **Sin exportar, sin subir.** El resultado lleva a la vista de batches existente (drill-down, PNG, CSV, distribuciones).»
- **S3 (D3, async):** «patrón 202 + polling de #456 (`job_id`, progreso por vistas, error legible), mismo tope de vistas totales.»
- **S4 (D4, guards):** «400 si la simulación no existe en el proyecto, no está completada o no tiene geometría; tope de vistas totales (mismo límite que R5 de #456, adaptado a una sola simulación).»
- **S5 (R1, endpoint):** «`POST /api/v1/projects/{project_pk}/simulations/{sim_pk}/fraktal/analyze-projections/` con `{mode, config, algorithm}` → 202 `{job_id, status: \"queued\", total_views}`; task Celery reutilizando el pipeline de #456 para UNA simulación (sin estudio).»
- **S6 (R2, frontend):** «el botón \"Analyze projections\" abre el panel (D1) y lanza el job (D2–D3); el flujo de subida de ZIP sigue existiendo intacto en su página (para imágenes externas y fotografías).»
- **S7 (R3, polydispersity):** «el `sim_dpo_nm` del batch es el `primary_particle_diameter_nm` que #460 escribe como centro de la distribución — el flujo funciona directo para simulaciones polidispersas.»
- **S8 (R4, spec+tests+docs):** «delta de la capability correspondiente + tests backend (endpoint, task, guardas) y frontend (panel, submit, progreso), docs.»
- **S9 (out of scope):** «Cambiar el motor FRAKTAL / el modelo de estimación», «Tocar el flujo de exportar ZIP ni el de subir ZIP», «Análisis de imágenes externas desde esta ruta».

## Tasks

- [x] **T1** — S5, S4: backend endpoint + guards (pytest RED→GREEN, test-first). Commit `d9f1a4b`.
- [x] **T2** — S2, S3, S7: per-view progress + task behaviour (pytest RED→GREEN). Commits `d9f1a4b` (task core, T1) + `f1f7454` (progress + behaviour tests).
- [ ] **T3** — S1, S6, S3: frontend panel + submit + progress (vitest; ZIP flow untouched). Route: inline.
- [x] **T4** — S8: OpenSpec delta + docs. Commits `e52c3af` + `8a95009`.
- [ ] **T5** — JD dual (hermana lanza jueces) → PR → CI → merge → close #472 → Jira → cleanup.

## Log

- **L5 (2026-12-22, JD ronda 1 — mis hallazgos corregidos):** A:8/B:5 hallazgos; los 3 HIGH eran
  del frontend (hermana los corrige). MÍOS, todos verificados contra código antes de tocar:
  **A-002** (el estado progress=1.0 se emitía al terminar el render, ANTES de la fase de análisis
  → UI al 100% mientras el engine corría): testigo RED (el batch debe existir cuando se registra
  1.0 — falló contra el código viejo) → fix: el closure suprime la emisión done==total y el task
  emite el 1.0 final tras crear el FraktalBatch; secuencia pineada [0.5, 1.0]. **B-004** (docstring
  decía «reads the distribution center» — impreciso): docstring y prosa R-DELTA-K ahora dicen la
  resolución real (key escalar primary_particle_diameter_nm donde la app espeja el centro #460 →
  legacy radius×2 → default 50nm; params con solo primary_size reciben el fallback). **A-003/B-003**
  (fallback sync 200 sin test — rama 2 de K.6): test con broker caído + n=2 vistas → tarea real
  inline → 200 con shape #456 + FraktalBatch origin=simulation. **A-005** (regla 8 sobre MI delta):
  cayeron 2 cláusulas NO-ZIP — restaurada «{simId} MUST be the UUID of the current simulation» y
  la precondición de disponibilidad adaptada al flujo directo (geometría almacenada); body de I.1
  coherente con su título verbatim; K.4 pinea CUÁNDO llega el 1.0. Regla-8 re-check: ausente =
  solo prosa ZIP. Gates: suite app 432 passed, ruff limpio, `mypy .` 1647 < 1649 con 0 errores
  propios, `validate --strict` verde. **INCIDENTE ENV:** cienv449 (mypy py3.11 de #449) perdió
  paquetes (mypy borrado, django vacío — degradación de /tmp del host, 3ª manifestación del
  problema de FS) → reconstruido como cienv472 con uv + pins exactos del workflow (mypy 1.19.1,
  django-stubs 6.1.2, openai 3.68.0, -e backend[dev]) + wheel cp311 rebuild.

- **L4 (2026-12-22, T4 CERRADO + INCIDENTE FS en el worktree):** delta `472-fraktal-direct-analysis`:
  R-DELTA-K ADDED (endpoint 202 + task + progreso por vistas + guardas + dpo polidisperso, 6 escenarios)
  y R-DELTA-I MODIFIED (botón abre panel, no navega a ZIP; títulos I.1-I.3 verbatim, I.4-I.5 nuevos)
  — regla 8 verificada MECÁNICAMENTE: diff texto-a-texto vs canónico, lo único ausente es la prosa
  del flujo ZIP (reemplazo intencional); `validate --strict` verde; `show --json` lee 2 deltas
  (ADDED+MODIFIED); el delta describe la implementación REAL de la hermana (leí su PR #477: toggle
  aria-expanded, opciones grid/fibonacci/img_size/algoritmo, defaults 30/30/50/512, «Analyzing view
  X of Y», link al batch). Docs: sección «Direct analysis from the simulation page» en
  `docs/fraktal-batch.md`. **INCIDENTE FS:** durante la escritura del delta, el archivo
  `spec.md` FLICKEREABA en el worktree (ventanas de ENOENT de segundos, `ls` lo veía y `os.stat`
  no, en la MISMA invocación) — algo borraba/restauraba la copia del worktree; el contenido nunca
  se corrompió y git siempre lo tuvo (blob 9e1f7f00 = copia /tmp byte-idéntica). Mitigación:
  copia de seguridad en /tmp + retry-loop para stage + commit inmediato + PUSH. Causa bajo
  investigación (candidata: otro proceso del clon compartido tocando el worktree — coordinar
  con la hermana).

- **L3 (2026-12-21, T2 GREEN + gates + PARALELIZACIÓN):** la persona pidió coordinar con la hermana → split de superficies disjuntas: yo T2 backend (`backend/apps/fractal_analysis/**`), ella T3 frontend (`frontend/**`) en worktree propio `472-fraktal-frontend` (rama `feat/472-fraktal-frontend`), PR frontend **stacked** sobre mi PR backend. RED 2/7 (callback inexistente; sin estados de progreso) → callback aditivo `progress_callback(done, total)` en `render_simulation_projections` (tras cada vista, nunca antes de la primera, exactamente una por vista) + kwarg aditivo en `_analyze_one_simulation` (primera tentativa con monkey-patch de módulos DESCARTADA — enrevesada y con función muerta; el grep final no encuentra restos) → GREEN 7/7 + suite #456 intacta 27/27. Tests S2/S7: FraktalBatch origin=simulation + sim_id + project, calibration_source manual, dpo_used = centro #460 (42 nm en sim polidispersa), guards del task (not-completed, proyecto ajeno). Gates: app 431 passed, ruff limpio, mypy 1647 < 1649 con 0 errores propios. Commit `f1f7454`.
- **L2 (2026-12-20, T1 GREEN + gates):** RED 13/13 (NoReverseMatch) antes de implementar → view
  `views_analyze_projection_single.py` (reusa `_parse_config`/`_view_count`/`MAX_*` de #456) + task
  `analyze_projection_single_task` (re-scope por proyecto + guards + `_analyze_one_simulation`,
  shape #456) + ruta `project-fraktal-analyze-projections`. 2 fallos intermedios eran MI diseño de
  tests (auth posteaba URL inexistente; unknown-project usaba proyecto del mismo usuario) →
  corregidos → 13/13. Gates: suite app 424/424; suite backend completa 2314 passed / 0 failed
  (tras rebuild del wheel — el venv principal tenía uno del 18-nov, stale, que hacía fallar
  `test_pyo3_batch_binding` por artefacto, no por el diff); ruff limpio en tocados (47 errores
  pre-existentes en el resto, sin cambios); `mypy .` **1647 < base 1649** con **0 errores en los
  archivos nuevos** (cienv449 py3.11). Commit work-unit `d9f1a4b`.
- **L1 — aprobación (2026-12-19/20):** issue #472 creada con el contrato D1–D4/R1–R4 (título: «FRAKTAL: análisis directo desde la página de la simulación — sin exportar ni subir ZIP»), etiquetas `type:feat` + `status:approved`. La persona diagnosticó el problema real: «el botón navega al flujo de subida de ZIP (diseño antiguo); el flujo directo existe pero solo para estudios». No hay issue AGLO asignada todavía — confirmar con la hermana (dueña de Jira) al PR.
