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
- **L3 — diagnóstico §7 v2 (150 aglomerados + 5 figuras de Df conocida; CSV+figura en docs/validation/334/):**
  medias por Df objetivo (1.6/1.8/2.0/2.2/2.5):
  · **Rg-scaling (la ficha): 1.61/1.80/2.03/2.26/2.43**;
  · box-counting 3D: 1.48/1.59/1.71/1.75/1.94 — comprime fuerte (el problema de la issue);
  · **correlación ∫ (ventana C∈[0.01,0.5]): 1.57/1.80/2.01/2.24/2.43** — casi igual a Rg-scaling;
  · **sandbox (masa-radio): 1.60/1.81/2.03/2.21/2.39** — también casi igual (MISMA familia: M(r) sobre el centroide ≈ la ley N=kf(Rg/rp)^Df del Rg-scaling);
  · lacunaridad máx: 2.15/2.13/2.05/1.98/1.81 — complemento (no dimensión; decrece levemente con Df).
  Figuras de Df conocida (box-counting 3D las clava): Menger L2 bc 2.730 (teo 2.727), cubo 6 bc 3.000, plano 15 bc 2.000, recta 200 bc 1.000; la correlación subestima los fixtures discretos (cubo 2.30, Menger 2.46) y el sandbox sobreestima Menger (3.58); Cantor 3D L2 (64 pts) es demasiado chico para BC3D (0.0) y correlación (NaN).
- **L4 — decisión ficha vs diagnóstico (R5, reforzada tras el JD):** la ficha sigue mostrando la **Df de Rg-scaling** con el **box-counting 3D** de contraste; correlación, sandbox y lacunaridad quedan de **diagnóstico interno**. Tras la ventana de escalas, la **correlación** lee 1.57–2.43 — cerca de Rg-scaling y del objetivo — y es grid-free: es el único candidato a **árbitro** en la banda alta (donde box-counting se queda en 1.94 frente a 2.43 de Rg-scaling); el **sandbox NO es independiente** (masa-radio sobre el centroide = la misma familia que el ajuste de Rg-scaling; su concordancia no es evidencia aparte); la **lacunaridad** complementa (no es dimensión).
- **L5 — correcciones del JD ronda 1:** script versionado (excepción en .gitignore), R5 con escenario, lacunaridad con caja máxima = extent/2 (fin del artefacto Λ≈2), ventana de escalas en la correlación (ν≤3), validación del center del sandbox, NN por submuestra (O(400·N)), filas de figuras conocidas en §7, _safe por estimador, datos N/seeds documentados.
- **L2 — contexto:** la Df de la ficha NO sale de box-counting sino del ajuste
  de Rg (N = kf (Rg/rp)^Df); el box-counting es contraste (en la nube de 500
  con target 2.7: motor 2.815 vs box-counting 2.417); falta un tercero que
  arbitre.
