# #334 — Estimadores alternativos de dimensión fractal 3D (correlación, sandbox, lacunaridad)

Approved 2026-12-19 (`status:approved` on GitHub #334, Jira **AGLO-54**),
decisión de implementación: **engine Rust + pyo3** (misma opción A que #467),
sin dependencias nuevas. Rama `feat/334-estimators`.

## Specs (de la issue #334)

- **S1 — integral de correlación**: `C(r) = 2/(N(N−1)) Σ_{i<j} Θ(r − d_ij) ~ r^ν`;
  sin rejilla (no sufre el sesgo de alineamiento); implementación por **celdas
  O(N log N)** con **testigo contra el cálculo directo O(N²)** en una nube chica.
- **S2 — sandbox / masa-radio**: `M(r)` = nº de centros dentro de esferas de
  radio `r` desde el centro del aglomerado; `M ~ r^D` (ajuste log-log).
- **S3 — lacunaridad**: distribución del hueco por escala (Λ(r) = <m²>/<m>², o
  equivalente) — no es una dimensión: complementa (distingue objetos con la
  misma Df).
- **S4 — diagnóstico comparativo (§7)**: para la misma nube (y figuras de Df
  conocida: Menger D=ln20/ln3≈2.727, Cantor 3D k=8 D=ln8/ln3≈1.893, cubo 3,
  plano 2, recta 1), tabla con Rg-scaling (el existente), box-counting 3D
  (existente), correlación, sandbox y lacunaridad, con error; arbitrar la banda
  Df alto (2.5–2.9, donde Rg-scaling ~2.8 y box-counting ~2.4 en la nube de 500
  con target 2.7).
- **S5 — decisión escrita** sobre cuál se muestra en la ficha y cuál queda como
  diagnóstico interno.

## Tasks

- [ ] **T1** (S1) — `aglogen_core/engine/src/fractal/correlation.rs` con
  `correlation_dimension` (celdas + directo; testigo de paridad).
- [ ] **T2** (S2, S3) — `sandbox_dimension` + `lacunarity` (mismo módulo o
  `estimators.rs`).
- [ ] **T3** (S4) — tests con figuras de Df conocida + bindings pyo3.
- [ ] **T4** (S4) — script de diagnóstico comparativo (nube 500–2000, Df alto).
- [ ] **T5** — docs/OpenSpec, gates, PR, JD dual, merge, cierre, AGLO-54.

## Log

- **L1 — aprobación:** «vamos con 334» → `status:approved`, AGLO-54 En curso.
- **L2 — contexto:** la Df de la ficha NO sale de box-counting sino del ajuste
  de Rg (N = kf (Rg/rp)^Df); el box-counting es contraste (en la nube de 500
  con target 2.7: motor 2.815 vs box-counting 2.417); falta un tercero que
  arbitre.
