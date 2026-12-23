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

- [x] **T1** (S1) — `aglogen_core/engine/src/fractal/correlation.rs` con
  `correlation_dimension` (celdas + directo; testigo de paridad).
- [x] **T2** (S2, S3) — `sandbox_dimension` + `lacunarity` (mismo módulo o
  `estimators.rs`).
- [x] **T3** (S4) — tests con figuras de Df conocida + bindings pyo3.
- [x] **T4** (S4) — script de diagnóstico comparativo (nube 500–2000, Df alto).
- [ ] **T5** — docs/OpenSpec, gates, PR, JD dual, merge, cierre, AGLO-54.

## Log

- **L1 — aprobación:** «vamos con 334» → `status:approved`, AGLO-54 En curso.
- **L3 — diagnóstico §7 (150 aglomerados, tunable_cc kf=1.3; CSV+figura en docs/validation/334/):**
  medias por Df objetivo (1.6/1.8/2.0/2.2/2.5):
  · **Rg-scaling (la ficha): 1.61/1.80/2.03/2.26/2.43** — sigue el objetivo;
  · box-counting 3D: 1.48/1.59/1.71/1.75/1.94 — comprime fuerte (el problema de la issue);
  · **correlación ∫: 1.82/2.06/2.31/2.60/2.88** — sesgo positivo ~+0.2–0.4 (cae por encima de Rg-scaling, no entre);
  · **sandbox (masa-radio): 1.60/1.81/2.03/2.21/2.39** — casi idéntico a Rg-scaling y al objetivo;
  · lacunaridad máx: 2.23/2.25/2.30/2.48/2.43 — complemento (no dimensión; apenas discrimina por Df).
- **L4 — decisión ficha vs diagnóstico (R5):** la ficha sigue mostrando la **Df de Rg-scaling** (la
  del motor; el box-counting 3D queda de contraste). Correlación, sandbox y lacunaridad
  quedan como **diagnóstico interno**; si se quiere un tercer árbitro, el mejor candidato
  es **sandbox** (más cerca de Rg-scaling y del objetivo que la correlación, que sobreestima).
- **L2 — contexto:** la Df de la ficha NO sale de box-counting sino del ajuste
  de Rg (N = kf (Rg/rp)^Df); el box-counting es contraste (en la nube de 500
  con target 2.7: motor 2.815 vs box-counting 2.417); falta un tercero que
  arbitre.
