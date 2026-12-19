# #460 — Polidisperse: distribuciones de tamaño en nm + reporte entrada vs generado

Issue: https://github.com/juanjoseexpositogonzalez/pyaglogen3D/issues/460 (type:feat, status:approved)
Branch: feat/460-polydisperse-distributions (desde develop@1048839)
Worktree: .pi-worktrees/460-polydisperse

## Header

Unificar el tamaño de primaria en UNA especificación en nm con muestreo
per-primaria (polidispersidad real) para todos los algoritmos; quitar la
opción determinista del flujo polidisperso; y reportar en el resultado la
distribución introducida y los valores que la simulación generó.

## Specs

- **S1** (owner, verbatim): «cuando se crean aglomerados polidispersos, hay
  que dejar sólo la distribución de tamaños en nm (normal, uniforme....) y
  quitar la de diámetro determinista.» — El flujo polidisperso ofrece
  únicamente distribuciones reales en nm (Normal(μ,σ), Uniforme[min,max]).
  El diámetro fijo es el flujo monodisperse (y sigue existiendo ahí).
- **S2** (owner, verbatim): «Y para los parámetros fractales, en caso de que
  el usuario los genere con distribuciones, lo mismo.» — target_kf con
  distribuciones: mismas reglas UX (solo distribuciones reales cuando se
  genera con distribución).
- **S3** (owner, verbatim): «En el resultado, habría que incluir cuál fue el
  parámetro que se introdujo por la distribución y cuál fue el que la
  simulación generó.» — El resultado reporta, por parámetro muestreado:
  (a) la distribución de entrada (tipo + parámetros, en nm) y (b) el valor
  generado/realizado (target_kf_used para kf; para tamaño: los diámetros
  per-primaria realizados con resumen en nm).
- **S4** (owner, decisión 2026-12-17): la distribución muestrea el diámetro
  de CADA primaria — polidispersidad real per-primaria, no un escalar
  por run. La semántica per-run de PYA-15 (dpo_distribution que pisaba
  radius_min/max, "monodisperse per run") se sustituye.
- **S5** (owner, decisión 2026-12-17): alcance TODOS los algoritmos que hoy
  usan radius_min/max per-primaria (dla, cca, ballistic, ballistic_cc,
  tunable, tunable_cc, gcca; fracval mantiene su geometric_std lognormal,
  alineado en reporte).

## Decisiones de diseño (arquitectura, evidencia en tareas)

- **D1**: el engine sigue ADIMENSIONAL (radius ~1.0); el nm vive en los
  límites (frontend/backend), como hoy (tasks.py:1882-1891: "the Rust engine
  is dimensionless... it is a display/export scale"). La distribución nm del
  usuario se convierte a ratios engine (μ→1.0, σ→σ/μ) y los valores
  realizados se re-escalan a nm al reportar.
- **D2**: el mecanismo de ratios radius_min/max (uniforme per-primaria) se
  GENERALIZA a un enum de distribución per-primaria (Fixed | Normal |
  Uniform) en unidades engine; PYA-15 per-run desaparece como mecanismo de
  tamaño (kf conserva per-run: es parámetro del modelo, uno por run por
  naturaleza).
- **D3**: UX: la especificación de tamaño ES la elección mono/poly —
  "Determinista" (fijo en nm) = monodisperse; Normal/Uniforme = polydisperse.
  El toggle "Polydisperse" + sección de ratios se elimina.

## Tasks

- T1 (S4,S5,D1,D2) — Engine: enum `PrimaryRadiusDistribution` per-primaria
  (Fixed/Normal/Uniform, unidades engine) + muestreo en los 7 algoritmos
  (reemplaza RadiusRange uniform-only); test-first RED por algoritmo.
- T2 (S3) — Engine: resultado reporta spec de entrada + realizados (kf:
  input spec + target_kf_used — ya existe el campo, falta el input spec;
  tamaño: resumen nm de los radios per-primaria realizados).
- T3 (S1,S3) — Backend: schema de params (distribución nm serializada),
  conversión nm↔engine, payload de resultado con input/realized.
- T4 (S1,S2,D3) — Frontend: DistributionSelector en nm con allowedTypes
  por modo (sin Determinista en poly), eliminación del toggle/ratios,
  display de input vs generado.
- T5 — Suites + OpenSpec deltas + docs; gates del repo.
- T6 — JD dual → PR (type:feat) → CI → merge → close → registro → Jira.

## Log

- L1 (2026-12-17): owner aprueba («aprobado y vamos a por ello»); issue #460
  con status:approved. Decisiones de diseño del owner: muestreo per-primaria
  (polidispersidad real) y alcance todos los algoritmos.
- L2 (2026-12-17): exploración completa — dos mecanismos solapados hoy:
  (1) ratios adimensionales per-primaria (radius_min/max, random_radius(),
  7 algoritmos), (2) PYA-15 dpo_distribution/target_kf_distribution per-run
  (tunable_cc:1329-1336, PISA radius_min/max = "monodisperse per run" —
  destruye la per-primaria). dpo_used/target_kf_used ya se reportan
  (tunable_cc.rs:2081-2082). El nm es escala de display
  (get_scale_factor_nm), el engine es adimensional (tasks.py:1882-1891).
  FracVAL ya muestrea per-primaria lognormal (fracval.rs:105-121).
- L3 (2026-12-17, T1 core GREEN): `PrimarySizeDistribution` (primary_size.rs, 7 tests GREEN: Fixed/Normal/Uniform per-primaria, degenerate=mono, validate #292-class, reproducible) integrado en los 7 algoritmos: Dla/Cca/Ballistic/BallisticCc/Tunable/TunableCc como campo `primary_size: Option<...>` con delegación en `random_radius()` (None=legacy bit-for-bit) y `mean_radius()`→center; TunableCc con precedencia S4 (`Some` se salta el pin per-run radius_min=max=dpo_used de PYA-15 — dpo_distribution queda como superficie del estudio paramétrico); Gcca como argumento `Option` de `run_gcca_internal` (binding pasa None hasta T1b). Pin de compatibilidad: dla seed=42 None/Fixed(1.0) → hash 16144861791095775378 (capturado PRE-cambio, bit-for-bit). Suite engine: 439 passed 0 failed. Pendiente T1b: bindings pyo3 (primary_size kwarg + parser) y tests de delegación en los otros 6 algoritmos.
- L4 (2026-12-17, T1 COMPLETE — bindings + delegación + precedencia, suite 446 GREEN): pyo3 `primary_size` kwarg (Option<PyDict>, parser `parse_primary_size` con validate — mode/value|mean+std|min+max, errores PyValueError descriptivos) en los 7 bindings (dla/cca/ballistic/ballistic_cc/tunable/tunable_cc/gcca — None default = legacy). Tests de delegación en los 6 algoritmos restantes (None muestrea rango legacy, Some(Uniform 0.5-0.6) lo pisa, mean_radius→center). **RED→GREEN con hallazgo real**: el test de precedencia S4 (primary_size Normal + dpo_distribution Uniform per-run) falló con 120 radios idénticos — causa raíz: el atajo R23 (low-Df fix ON por defecto) construye semillas con `build_pc_seeds(n, mean_radius(), ...)` — un ESCALAR monodisperso, no muestreo per-primaria. Fix: el atajo solo aplica con primary_size.is_none() (None mantiene byte-identity R23/R24; Some cae al path estándar de monómeros que muestrea per-primaria). Test de integración gcca (60 partículas, Normal → >50 radios distintos). Suite engine completa: 446 passed 0 failed (397 lib + 49 integration). Pendiente T2: reporte input-spec + realizados.
- L5 (2026-12-17, T2 COMPLETE — commit 5f805c3, suite 459 GREEN): InputDistributionSpec (Fixed/Normal/Uniform/Lognormal) en result.rs con From de las tres distribuciones; SimulationResult gana primary_size_input/dpo_input/target_kf_input (None=legacy); los 8 sitios de construcción reportan (7 algoritmos + box_rfa None); fracval reporta Lognormal/Fixed según geometric_std (S5). pyo3: PySimulationResult lleva las specs y expone distribution_inputs() (dict mode+params por parámetro; unidades engine, el re-escalado nm es del backend). Realizados ya viajaban: radii per-primaria, dpo_used, target_kf_used. 13 tests nuevos GREEN (pins de spec exacta Some/None por algoritmo, realizados per-primaria, tunable_cc con las tres specs + kf en rango, fracval lognormal-vs-fijo). Fix estructural colateral: derive(Clone) huérfano y doc-comment colgante en result.rs (restos de una eliminación previa) — limpiados.
- L6 (2026-12-17, T3 COMPLETE — backend nm schema + conversión + audit S3, suite 2278 GREEN): services/params.py gana primary_size_center_nm (μ/midpoint/value — la referencia de conversión, D1) y primary_size_nm_to_engine (μ→1.0, σ→σ/μ, endpoints→ratios; ValueError legible en frontera, clase #292 nunca panic del engine). Worker (tasks.py): primary_size (nm) → engine units UNA vez antes del branch de algoritmo; kwarg threaded a los 7 bindings (fracval excluido por diseño S5 — su mecanismo es geometric_std). metrics["distribution_audit"]: input_nm VERBATIM (lo introducido), center_nm, realized_nm {min,max,mean} (per-primaria re-escalada a nm), engine_specs (distribution_inputs() del binding, lectura defensiva para wheels pre-#460). Serializer: validate_parameters valida primary_size temprano (400 legible, no ValueError del worker) — guard isinstance porque value puede no ser dict (cazado por test pre-existente de #290: RED→GREEN). Tests: 16 (11 conversión + 2 worker end-to-end con wheel real + 3 serializer). Suite backend 2278 passed; mypy delta 0 (guard center_nm None); ruff delta 0 (I001 import sort mío fixeado; 276 vs 275 es pre-existente de develop, verificado con stash). Pendiente T4: frontend.
- L7 (2026-12-18, INCIDENTE line-endings cazado y corregido — commit 431c3e6): 91f063d reescribió tasks.py/serializers.py a LF (python open() escribe \n) inflando el diff ~8500 líneas de ruido CRLF↔LF; varios archivos de apps/simulations se almacenan CRLF en el repo. Restaurados a CRLF con el contenido #460 intacto (diff --ignore-cr-at-eol vacío; diff real de T3: 353+/5−). Lección: en este repo, verificar `git ls-files --eol <path>` ANTES de editar archivos de apps/simulations con scripts — y commitear mirando --stat.
- L8 (2026-12-18, 3σ HARDENING — defecto T1 cazado mapeando la paridad de validación del frontend): sample_truncated_normal acepta muestras en [μ−3σ, μ+3σ]; con 3σ ≥ μ el soporte incluye cero y radiios no-positivos (Fixed/Uniform ya los rechazaban; Normal era el agujero). Fix dual commit 76d773b: engine validate() rechaza 3σ ≥ μ (borde estricto incluido) + boundary del backend espejo en nm (400 legible, no error de task). RED→GREEN ambos.
- L9 (2026-12-18, T4 COMPLETE — frontend nm, S1/S2/S4/S5/D3): SimulationForm: el toggle Polydisperse + sección de ratios se ELIMINA; el selector DistributionSelector "Primary particle size (nm)" ES la elección mono/poly (fixed nm = monodisperse; Normal/Uniforme = per-primaria S4). primarySize.ts: PRIMARY_SIZE_ALGORITHMS (los 7, S5 — gcca GANA el selector que el toggle excluía), primarySizeCenterNm (espejo del reference del backend D1), primarySizeError (reglas shape + paridad 3σ < μ con mensaje legible en nm). Payload: primary_size (nm) + primary_particle_diameter_nm = center del spec; ratios radius_min/max fuera del form. tunable_cc: selector dpo per-run REMOVIDO (S4/D2 lo sustituye); kf per-run conservado (parámetro de modelo). Página de detalle: panel "Distribution audit" (S3) — introduced (spec legible) vs generated (min/max/mean en nm), oculto en runs legacy. types.ts: primary_size opcional en 6 interfaces + distribution_audit en SimulationMetrics. 3 tests viejos de PYA-15 actualizados al contrato nuevo (selector dpo gone; radius aliases gone; primary_size in). Suite frontend 1668 passed (137 files), type-check + lint limpios. Commits: 76d773b (3σ), luego el T4.
- L10 (2026-12-18, INCIDENTE CRLF repetido en frontend — commit de restauración tras 650df3c): SimulationForm.tsx/types.ts/page.tsx se almacenan CRLF en el repo (frontend TAMBIÉN tiene archivos CRLF, no solo apps/simulations). Mis ediciones python los pasaron a LF (mismo mecanismo que L7). Restaurados; diff semántico real de T4: 427+/124− (git diff -w). REGLA (segunda vez): NUNCA editar con python open() texto en este repo sin verificar antes `git ls-files --eol <path>`; o usar el tool edit() del harness que preserva endings.
- L11 (2026-12-18, T5 OpenSpec — deltas de la hermana importados + TRAMPA MECÁNICA del archive cazada): change 460-polydisperse-nm-distributions (proposal + cc-tunable-aggregation R12/R14/R15 MODIFIED con enmienda + R-PRIMARY-SIZE ADDED PS.1–PS.4 + batch-parity R2 anotado). La revisión spec-vs-code del delta cazó un bug REAL: tunable_cc seguía muestreando dpo_distribution per-run con primary_size activo (muestra inerte pero dpo_used la reportaba); fix commit previo: muestreo saltado, dpo_used = center (RED→GREEN, suite 413). TRAMPA verificada mecánicamente (archive real en copia /tmp): una enmienda colocada TRAS el último escenario del bloque MODIFIED la absorbe el rawText de ese escenario y al archivar aterriza DENTRO del escenario, no como prosa del requisito — validador verde igual (clase regla 8). Arreglo: enmienda movida a la prosa (antes del primer #### Scenario), como el precedente 2026-10-25-sintering-reaches-engine. Re-verificado: regla 8 verbatim (prosa+escenarios), validate --strict OK, archive de prueba aterriza las 4 enmiendas en prosa. rg-unit-contract NO se toca (verificado: el shim lee igual; el form escribe el center en la misma clave; R-PRIMARY-SIZE ya lo documenta).
- L12 (2026-12-18, JD RONDA 1 — 14 hallazgos (A: 9, B: 5), triage y corrección): CONVERGENCIA REAL en 3 HIGH. (A-001/B-001) SimulationForm pisaba el diameter typed para fracval/limiting/box_rfa con el center del primarySize OCULTO (25 default) → Rg/CSV 4x fuera. (A-002/B-002) primary_size viajaba para TODOS los algoritmos → el worker auditaría distribuciones que fracval nunca vio (viola PS.1/PS.3). (A-003/B-003) tunable_cc dimers/trimers sembraban con el ESCALAR center — el gate #311 fuerza dimers a Df≥2.7, ruta rutinaria que descartaba la distribución S4. FIXES: form — activePrimarySize scoped al algoritmo (payload + gate); serializer — PRIMARY_SIZE_ALGORITHMS gate (400 nombrando fracval/geometric_std) + single-prefix (A-008); worker — conversion solo para los 7 + audit target_kf {input, realized} (A-007/B-005); engine — build_dimers/trimers_per_primary (r1+r2 tocan, chain r1+2r2+r3), None delega byte-identical. WARNING restantes: A-004 → tunable_cc validate()? (convención PYA-15, Err legible, test) + residual documentado en los otros 6 (retorno plano SIN validación pre-existente ni para los escalares legacy — la superficie Python está pineada); A-005/B-004 → non-dict/empty primary_size = ValueError (antes None silencioso = legacy sin avisar); A-006 → cubierto por el scope del gate (stale spec bajo fracval ya no bloquea). SUGGESTION A-009 → Default de InputDistributionSpec REMOVIDO (inventaba Fixed{0.0}). RED→GREEN en engine (3 tests nuevos: dimers, trimers, validate-err) y backend (10 tests JD) y frontend (3 tests JD).
- L13 (2026-12-18, JD RONDA 2 — VEREDICTO: A 13 verified + 1 corroborated, B 14/14 verified, 0 regresiones ambos. 6 filas nuevas de A (3 WARNING + 3 SUGGESTION), todas corregidas): (2-A-001) import InputDistributionSpec sin uso en box_rfa.rs — dropeado. (2-A-002) el gate de completitud `!isComplete(primarySize)` seguía incondicional mientras el mensaje ya estaba scoped — botón muerto sin explicación bajo fracval con caja vaciada oculta; gate ahora sigue el mismo scope (RED→GREEN con test del switch). (2-A-003) I001 import sort en serializers — fixeado (ruff 276 = baseline). (2-A-004) PATCH sin repetir algorithm: initial_data.get('algorithm')=None → 400 sin sentido; ahora cae a self.instance.algorithm (los otros checks de scope del método hacen skip cuando es None — misma convención). (2-A-005) doc-comments desplazados de build_dimers — restaurados. (2-A-006) el 400 nombraba geometric_std para todo algoritmo rechazado; ahora nombra el mecanismo propio (fracval → geometric_std; box_rfa/limiting/imported → carries no per-primary size distribution). Extra: 2 unused-variables míos en primary_size.rs (center/is_polydisperse destructuraban sin usar) — fixeados. JD #460 CERRADO con este lote: suite engine 465+, backend 34/34 del archivo #460, frontend 12/12 del archivo #460, mypy/ruff delta 0.
