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
- **L3 — diagnóstico §7 v3 (150 aglomerados + 5 figuras de Df conocida; CSV+figura en docs/validation/334/):**
  medias por Df objetivo (1.6/1.8/2.0/2.2/2.5), con `n_points` REAL (no la N pedida):
  · **Rg-scaling (la ficha): 1.61/1.80/2.03/2.26/2.43** — casi exacta al objetivo;
  · box-counting 3D: 1.48/1.59/1.71/1.75/1.94 — comprime fuerte (el problema de la issue);
  · **correlación ∫ (sin ventana, todos los radios con pares): 1.82/2.07/2.31/2.61/2.89** — sobreestima +0.2–0.45 y supera el techo R³ (máx 3.12) SOLO en las nubes colapsadas de N=4096 (108–204 puntos reales);
  · **sandbox (masa-radio): 1.60/1.81/2.03/2.21/2.39** — casi idéntico a Rg-scaling (MISMA familia: M(r) sobre el centroide ≈ la ley N=kf(Rg/rp)^Df del Rg-scaling);
  · lacunaridad máx: 2.15/2.13/2.05/1.98/1.81 — complemento (no dimensión; decrece levemente con Df).
  Colapso de `tunable_cc` visible en el CSV: con N=4096 pedida quedan 472–796 pts (df 1.6), 340–564 (1.8), 264–452 (2.0), 188–288 (2.2), 108–204 (2.5) — el mismo fenómeno que #467/#486.
  Figuras de Df conocida: box-counting 3D las clava (Menger 2.730 vs 2.727, cubo 3.000, plano 2.000, recta 1.000); correlación Menger 2.837 (bien), cubo 2.30 y plano 1.75 (bajos en redes discretas chicas), recta 1.028; sandbox sobreestima Menger (3.58); Cantor 3D L2 (64 pts) es demasiado chico para BC3D (0.0) y correlación (NaN).
- **L4 — decisión ficha vs diagnóstico (R5, reforzada tras el JD):** la ficha sigue mostrando la **Df de Rg-scaling** con el **box-counting 3D** de contraste; correlación, sandbox y lacunaridad quedan de **diagnóstico interno**. Arbitraje: box-counting (1.48–1.94) queda muy por debajo del objetivo y Rg-scaling (1.61–2.43) casi lo clava; el **sandbox NO es independiente** (masa-radio sobre el centroide = la misma familia que el ajuste de Rg-scaling; su concordancia no es evidencia aparte); la **correlación**, único estimador grid-free aparte, sobreestima acá (+0.2–0.45) y supera el techo R³ en 6 filas de nubes chicas (máx 3.12; 108–152 pts reales — el rango 108–204 es toda la celda colapsada de df 2.5/N=4096) → no se usa como árbitro de ficha, es diagnóstico; la **lacunaridad** complementa (no es dimensión). Límite conocido del estimador: el techo R³ se documenta, no se filtra (ver L5 ronda 2).
- **L5 — correcciones del JD ronda 1:** script versionado (.gitignore), R5 con escenario, lacunaridad caja máxima = extent/2 (fin del artefacto Λ≈2), validación del center del sandbox, NN por submuestra (O(400·N)), figuras conocidas en §7, _safe por estimador, datos N/seeds documentados.
- **L6 — correcciones del JD ronda 2 (regresión JD3342-A-001):** la ventana C(r)∈[0.01,0.5] añadida por A-005 recortaba la región de escalas (cubo uniforme 2.66 vs 2.81, rompía `correlation_reads_uniform_cube_volume`) → **revertida**, se fitea sobre todos los radios con pares; el techo R³ (máx 3.12) se documenta como límite de nubes chicas, no se filtra; §7 v3 con `n_points` real (el colapso de tunable_cc queda a la vista).
- **L2 — contexto:** la Df de la ficha NO sale de box-counting sino del ajuste
  de Rg (N = kf (Rg/rp)^Df); el box-counting es contraste (en la nube de 500
  con target 2.7: motor 2.815 vs box-counting 2.417); falta un tercero que
  arbitre.
