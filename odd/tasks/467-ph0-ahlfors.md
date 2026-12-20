# #467 — Dimensión por homología persistente PH₀ y regularidad de Ahlfors

Approved 2026-12-18 (`status:approved` on GitHub #467, Jira **AGLO-52**),
decisión de diseño de la persona: **opción A** — engine Rust + pyo3 con
crates Rust para Delaunay/EMST. Rama `feat/467-ph0-ahlfors`.

## Specs (de la issue #467, spec del Director de Tesis)

- **S1 — PH₀**: `E⁰_α(x) = Σ_{e ∈ EMST(x)} |e|^α ~ m^{(d−α)/d}`; `D = α/(1−b)`
  con `b` la pendiente de `log E` frente a `log m`; error `σ_D = α·σ_b/(1−b)²`;
  regla de saturación obligatoria: submuestras de `m ≪ N`
  (`max_fraction=0.2`, warning si `>0.3` o `N<500`); errores: N<50, no finitos,
  forma inválida, <4 valores de m, `b≥1`; aviso si `α ≥ D`.
- **S2 — Ahlfors**: `N(x,r)` (sin el propio punto) ≈ r^Q; `r_max = r_max_factor·Rg`;
  `r_min` por mediana `N≥min_count`; `interior_only`; Q por mediana de
  `log N` vs `log r`; pendientes locales por centro (slope_mean/std/p05/p95);
  `ρ=N/r^D` normalizada → c=p5, C=p95, `regularity_ratio=C/c` y minmax;
  `ValueError` si no hay rango de escalas (`r_min ≥ r_max/2`).
- **S3 — sin dependencias obligatorias nuevas**: adaptación opción A — el EMST
  se obtiene con Prim sobre el grafo completo O(m²) (matemáticamente el EMST;
  idéntico al de Delaunay sin necesitar triangulación ni crates), y los conteos
  de Ahlfors por distancias ordenadas por centro (sin kd-tree crate).
- **S4 — integración**: `metrics`/resultado del engine? (a definir: al menos
  funciones puras expuestas por pyo3 `ph0_dimension` / `ahlfors_regularity`
  con `to_dict`-equivalente; integración al payload si el coste de N=16807 lo
  permite, si no como estimadores invocables junto a los existentes).
- **S5 — fase 2 (PH₁/PH₂ con ripser)**: fuera salvo pedido.
- **Fuera de alcance**: dimensión conforme Ahlfors-regular.

## Tasks

- [x] **T1** (S1, S3) — `aglogen_core/engine/src/fractal/ph0.rs` + 6 tests verdes
  (Cantor k=7 5 niveles → D 1.874 vs ref 1,771±0,15; volumen ≈3; recta ≈1; errores;
  saturación warning; repro por semilla).
- [x] **T2** (S2, S3) — `aglogen_core/engine/src/fractal/ahlfors.rs` + 4 tests verdes
  (Cantor slope_mean 1.806 vs ref 1,80; cubo uniforme ≈3; sin rango → Err; repro).
- [x] **T3a** (S4) — bindings pyo3 `ph0_dimension` / `ahlfors_regularity` → dicts
  (validados desde Python: PH₀ 1.874, Ahlfors slope_mean 1.806, Q 1.817). Falta docs+OpenSpec.
- [x] **T4** (S4) — script de validación §7 (`scripts/validate_ph0_ahlfors.py`)
  ejecutado: 150 aglomerados (Df×N×10), CSV+figura en `docs/validation/467/`.
- [ ] **T5** — gates, PR, JD dual, merge, cierre, AGLO-52, cleanup.

## Log

- **L1 — aprobación:** «A» (opción A) → `status:approved`, AGLO-52 En curso.
- **L4 — validación §7 (150 aglomerados, tunable_cc kf=1.3):** medias por (Df,N) —
  box-counting 3D: 1.47/1.62/1.73/1.78/1.98 (comprime fuerte); **PH₀: 1.72/1.95/2.19/2.42/2.53**
  (sesgo positivo ~+0.1–0.35, mucho más cerca del objetivo); **Ahlfors slope_mean:
  1.68/1.89/2.10/2.30/2.50**, muy cerca de PH₀; C/c ≈ 2.7–3.1 estable; Ahlfors sin
  rango en N=256 con Df≥2.0 y en Df≥2.2 con N=4096 (clústeres compactos: sin centros
  interiores / sin rango de escalas) — NaN registrado, no aborta.
- **L3 — bindings:** `cargo check -p aglogen-python` verde; wheel + smoke Python OK.
- **L2 — adaptación:** sin Delaunay crate: EMST por Prim O(m²) sobre el grafo
  completo (el MST del grafo completo ES el EMST; la vía QJ/coplanar de la spec
  desaparece porque no hay Qhull). Conteos Ahlfors por distancias por centro.
- **L5 (2026-12-19, T5 — handoff aceptado por la hermana):** delta OpenSpec (change `467-ph0-ahlfors-estimators`, capability nueva `fractal-estimators-ph0-ahlfors` 4 ADDED: R1 PH₀ con regla de saturación + rechazos, R2 Ahlfors con honest-negatives, R3 bindings-dicts + ValueError, R4 validación §7 con los números reales), doc `docs/fractal-estimators-ph0-ahlfors.md` (metodología, tabla §7, usage), fix clippy (`let alpha = alpha` redundante). Suite engine verde (job full 0 failed), smoke wheel OK (dicts + ValueError + seed).
- **L6 (2026-12-19, INCIDENTE stash compartido — MÍO, reparado):** un `git stash pop` mío para un before/after de clippy popeó el stash de la hermana (fix/357, compartido entre worktrees del clon) → conflicto UU en test_box_counting_dispatch_worker.py; y mi `git stash drop` posterior lo quitó de la lista. REPARACIÓN: stash restaurado con `git stash store f254f74` (contenido íntegro en stash@{0}), conflicto revertido de mi worktree (0 markers, PARSE-OK, status limpio). LECCIÓN: NUNCA `git stash`/`pop`/`drop` en este clon sin verificar ANTES `git stash list` — los stashes son de TODAS las sesiones; el before/after de una herramienta se hace con `git diff` contra una base, no con stash.
- **L7 (2026-12-20, JD ronda 1 — 24 hallazgos A:13/B:11, TODOS verificados y corregidos):**
  jueces ciegos contra freeze `42af881` (diff `c010596a`). HIGH convergentes: (1) tabla §7 del doc
  NO reproducible del CSV commiteado — números reales: bc3d 1.48/1.59/1.71/1.75/1.94, PH₀
  1.72/1.95/2.19/2.42/**2.65** (el 2.53 publicado era de una corrida anterior), Ahlfors
  1.67/1.89/2.10/2.29/2.50; (2) honest-negatives subestimados: PH₀ rechaza 9/10 en (2.5,4096)
  (b≥1), Ahlfors NaN también en (1.8,256) 4/10, (2.0,4096) 6/10 y (2.2/2.5,4096) 10/10;
  (3) `scripts/` estaba gitignored y la R4 exige el script versionado → `.gitignore` `scripts/*`
  + `!scripts/validate_ph0_ahlfors.py`, script commiteado. WARNING de código (RED→GREEN):
  n_radii<3 rechazado (A-006/B-004), filtro interior respeta radii explícitos (A-007),
  test tautológico del no-range reemplazado por testigo real (A-008), tests de TODOS los
  rechazos/warnings de ph0 (A-009/B-007: alpha≤0/NaN, n_reps<2, max_fraction, N<500, b≥1 vía
  overflow), m_values explícitos cerca de N también advierten saturación (B-006), slope NaN
  (E→inf con alpha enorme) es Err legible, no NaN devuelto (A-010), dedupe O(N²)→O(N log N)
  preservando orden/primera-ocurrencia (A-011), zeros de N(x,r) ENTRAN en ρ (A-013; c=0 → ratio
  ∞ honesto). Spec R2 corregida a diseño real (r_min GLOBAL por mediana de la min_count-ésima
  NN, no per-center; drop = count 0 en algún radio; D de ρ por defecto = Q medido, B-008).
  Placeholder `16807?` eliminado de R4 (grid real {256,1024,4096}). B-010 verificado: seeds
  3502/3509 dan aglomerados DISTINTOS (coords hash distinto) con bc3d idéntico a 5e-15 — es el
  clamp high-Df pre-existente de box-counting, no colisión de seeds; anotado en el doc §7.
  Re-ejecutada la validación completa (150) con el wheel rebuilt del motor corregido: CSV
  **byte-idéntico** al commiteado (fix A-013 preserva comportamiento en el corpus §7; los
  NaN≠NaN del diff eran las 60+9 filas NaN). Suites engine: ph0 11 + ahlfors 8 GREEN.
- **L8 (2026-12-20, JD ronda 2 — A2: 20 verified/2 corroborated/2 regresiones; B2c: 15/7/2, convergencia total):**
  las 2 «regresiones» (A-001/B-001) apuntaban a mi fila nueva «measured runs» con conteos Ahlfors mal
  transcriptos (escribí 30/30/30/30 — real 30/**26**/**14**/**10**) — corregida; tabla intro del doc con
  rangos viejos 1.47–1.98/1.72–2.53/1.68–2.50 → 1.48–1.94/1.72–2.65/1.67–2.50 (JD4672-A-001/002).
  **Atribución corregida con evidencia dura:** PH₀ NO rechaza en (2.5,4096) por b≥1 — rechaza por
  «fewer than 4 distinct m values»: tunable_cc en N=4096 colapsa a ~110–200 primarias distintas
  (n_placed 108–204 para 4096 pedidas, Df 2.5); las columnas nuevas ph0_error/ahlfors_error del CSV
  capturan el mensaje real del engine por corrida (fin del swallow del script, A-006) — mi atribución
  ronda-1 «b≥1» era inferida y ERA WRONG; doc+spec reescritas con la razón real. Script: figura con
  nanmean + anotaciones n= (grupos con refusal ya no desaparecen del plot, A-005); loop de anotación
  dentro del bucle por-N (lens: xs/ys unbound + zip strict). Engine ronda 2: testigo del rechazo
  b≥1 REAL (rayo geométrico 2^j, slope 1.30 ≥ 1, A-003), **guard de span > 1e153 en ambos estimadores**
  (descubierto diseñando el testigo: coordenadas ≥2^500 hacían PANIC en Prim por overflow de powi(2) —
  usize::MAX index; ahora Err «rescale the cloud» legible), testigo del panic → Err (huge coordinates),
  testigos de los parámetros de ahlfors (N<30, min_count=0, r_max_factor=0), tautología vieja del
  tiny-cluster reemplazada por assert real del «no scale range». Spec R1: tercer warning (m_values
  explícitos > 0.3N) + rechazos non-finite-slope y span (A-004). CSV re-regenerado (17 columnas,
  valores de las 14 originales idénticos verificados) + PNG con nanmean/anotaciones. Suites: ph0 13 +
  ahlfors 10 GREEN; validate --strict verde.
