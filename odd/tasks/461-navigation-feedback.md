# #461 — "Back to <project>" no responde en tablet: feedback de navegación suave

Approved 2026-12-18 (`status:approved` on GitHub #461, Jira **AGLO-50**).
Branch `fix/461-navigation-feedback`.

## Reporte

Después de ejecutar una simulación, en la página de detalle
(`/projects/[id]/simulations/[simId]`), tocar «← Back to Tesis» (breadcrumb) o
el crumb «Tesis» de la barra superior no responde en la tablet: no cambia la
URL ni la pantalla. Long-press sí muestra el menú de enlace y «abrir en
pestaña nueva» navega bien. En escritorio / otra persona no se reportó.

## Diagnóstico

- El enlace es un `<Link href="/projects/{id}">` de Next normal: `<a>` real,
  sin `onClick`/`preventDefault`/overlays/handlers táctiles; long-press lo
  encuentra (hit-test llega al anchor).
- La app **no tiene ningún `loading.tsx`**: en Next 14 App Router la URL y la
  pantalla cambian recién cuando llega la respuesta RSC del destino; en una
  tablet lenta el toque no produce feedback visible → se lee como «no
  responde».
- El breadcrumb es texto de 12px `inline-flex` (~18px de alto): hit-area muy
  chica para dedo.

## Specs

- **S1** — la navegación suave hacia `/projects/[id]` muestra un estado de
  carga inmediato (`loading.tsx` de la ruta).
- **S2** — el breadcrumb tiene un área táctil de ~42px sin mover el texto ni
  el ritmo vertical (padding compensado con márgenes negativos).
- **S3** — sin cambio de comportamiento en escritorio; los paneles y la
  navegación existente no cambian. El `<a href>` plano (opcional en la issue)
  queda fuera.

## Tasks

- [x] **T1** (S1) — `frontend/src/app/projects/[id]/loading.tsx` +
  witness `__tests__/loading.test.tsx`.
- [x] **T2** (S2) — hit-area `-mt-3 mb-2 -mx-2 px-2 py-3 rounded` en los 9
  breadcrumbs con el mismo patrón (incluye el de la página de la simulación);
  witness de `py-3` en el test de página de la simulación (mock de `next/link`
  ahora propaga `className`).
- [x] **T3** (S3) — gates: suite frontend, `tsc`, lint.
- [ ] **T4** — PR, JD dual, merge, cierre, AGLO-50, cleanup.

## Log

- **L1 — reporte de la persona, verbatim:** «cuando he ejecutado una simulación
  y quiero volver al proyecto (por ejemplo, proyecto Tesis). Al darle a "Back to
  Tesis" no responde.»
- **L2 — respuestas de la persona (ask):** «Nada: ni cambia la URL ni la
  pantalla»; «El «← Back to Tesis» de la página de la simulación»; y luego:
  «cuando hago long press aparece el menú de enlace, tanto en "Back to Tesis"
  como en el crumb, y si abro nueva pestaña, lo hace. Miguel no me ha dicho que
  no le funcione, así que sospecho que es cosa de la Tablet, mira si se puede
  hacer algo, si no, lo postergamos.»
- **L3 — aprobación:** «aprobada» → `status:approved`, AGLO-50 En curso.
- **L4 — JD ronda 1 (A: 3 WARNING + 1 SUGGESTION · B: 1 WARNING + 1 SUGGESTION):**
  A-001 el loading.tsx de un segmento también envuelve los hijos → copy neutro
  «Loading...»; A-002/B-002 el witness de `py-3` cubría 1 de 9 sitios y no
  cubría la compensación → receta única `BREADCRUMB_LINK_CLASS` usada por los
  9 breadcrumbs + test de tokens + asserts de `className` en las páginas
  (mocks de next/link propagan className); A-003 `rounded` inerte → hover/
  active bg; A-004 el witness corre en build cliente, la compatibilidad
  server-component la ejerce `next build` (no está en CI) — anotado.
- **L5 — JD-B-001:** los crumbs «Back to Projects» navegan a `/projects`, que
  no tenía fallback → se agrega `frontend/src/app/projects/loading.tsx` con la
  misma copy neutra + witness.
- **L6 — JD ronda 2 (ambos jueces):** 6/6 verified, 0 regresiones; nueva fila
  común: el breadcrumb «Back to {project}» de `projects/[id]/batch` seguía con
  la receta vieja → pasa a `BREADCRUMB_LINK_CLASS` con assert en su test.
