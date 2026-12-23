# #333 — Figuras de Df conocida en la App y Df progresiva por capas

Approved 2026-12-20 (`status:approved` on GitHub #333, Jira **AGLO-59**).
Rama `feat/333-known-df`. Dependencia #331 ya cerrada (el pipeline de análisis de
imágenes devuelve la Df real, con ventana).

## Specs (de la issue #333)

- **S1 — generador de figuras de Df conocida** con su Df teórica adjunta,
  servible como imagen binaria: alfombra de Sierpinski (ln8/ln3 = 1.8928),
  triángulo de Sierpinski (ln3/ln2 = 1.5850), Menger (ln20/ln3 = 2.7268),
  Cantor 3D (k=8 → ln8/ln3 = 1.8928), y triviales: cubo (3), plano (2), recta (1).
- **S2 — vista de Df progresiva**: la misma figura a L = 1..n capas, curva de
  Df medida vs teórica, con R² / niveles en cada punto.
- **S3 — proyección 2D de un aglomerado real** al estilo `create2DImages.m`
  (ángulos, resolución, nombre de fichero) para comparar la figura dibujada con
  la nube que la produjo.
- **Aceptación**: con las figuras de S1 la vista reproduce la tabla de
  convergencia de la issue (±0.01); la Df teórica aparece al lado de la medida y
  la diferencia se muestra como error, no se esconde; un testigo falla si la
  curva deja de converger (p.ej. si se vuelve a «ajustar todas las escalas» sin
  ventana).

Tabla de convergencia de la alfombra (referencia de la issue): L=1 1.7967
(R² 0.889), L=2 1.6955 (0.936), L=3 1.7758 (0.985), L=4 1.7984 (0.994),
L=5 1.8523 (0.998) — error −0.041 en L=5.

## Tasks

- [ ] **T1** (S1) — generadores en el engine Rust (imagen binaria por capas) +
  tests con la Df teórica; proyección 2D del aglomerado (ángulos/resolución).
- [ ] **T2** (S2) — endpoint/API de la vista progresiva (capas → Df medida,
  R², niveles, error vs teórica) reutilizando `box_counting` 2D existente.
- [ ] **T3** (S2) — frontend: vista de Df progresiva (curva medida vs teórica,
  error visible, R²/niveles) + selector de figura y capas.
- [ ] **T4** (Aceptación) — testigos: reproduce la tabla ±0.01; el testigo falla
  si la curva deja de converger; gates, PR, JD, merge, cierre, AGLO-59.

## Log

- **L1 — aprobación:** «apruebo 333, 92, 93 64» → `status:approved`, AGLO-59.
- **L2 — dependencia resuelta:** #331 cerrada (el pipeline de imágenes devuelve
  la Df real con ventana).
- **L3 — arranque:** worktree `feat/333-known-df` (2ª pasada, tras cerrar
  release #479, #92/#93 y #64).
