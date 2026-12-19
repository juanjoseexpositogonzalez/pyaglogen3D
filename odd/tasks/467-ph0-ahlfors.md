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
- [ ] **T4** (S4) — script de validación §7 (aglomerados reales, CSV+figura).
- [ ] **T5** — gates, PR, JD dual, merge, cierre, AGLO-52, cleanup.

## Log

- **L1 — aprobación:** «A» (opción A) → `status:approved`, AGLO-52 En curso.
- **L3 — bindings:** `cargo check -p aglogen-python` verde; wheel + smoke Python OK.
- **L2 — adaptación:** sin Delaunay crate: EMST por Prim O(m²) sobre el grafo
  completo (el MST del grafo completo ES el EMST; la vía QJ/coplanar de la spec
  desaparece porque no hay Qhull). Conteos Ahlfors por distancias por centro.
