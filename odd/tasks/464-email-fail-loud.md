# #464 — Registro: el mail de verificación nunca se envía (fallo silencioso) y env de producción sin documentar

Approved 2026-12-18 (`status:approved` on GitHub #464, Jira **AGLO-51**).
Branch `fix/464-email-fail-loud`.

## Specs

- **P1 — no mentir sobre el envío**: cuando `EMAIL_DELIVERY_STRICT` está on
  (producción: default `true`) y `EMAIL_BACKEND` es de los que no entregan
  (`console`/`locmem`/`filebased`/`dummy`), registro y reenvío deben responder
  `verification_email_status: "failed"` con el mensaje existente y un warning en
  el log; sin crear/invalidar tokens que nunca se podrán usar.
  En dev/tests (`EMAIL_DELIVERY_STRICT = False` en `base.py`) el comportamiento
  actual se mantiene.
- **P2 — docs**: `DEPLOY_EASYPANEL.md` documenta `EMAIL_*` (incluido
  `EMAIL_BACKEND`), `AI_ENCRYPTION_KEY` (generación), cómo promover admin
  (`is_staff`) y cómo otorgar `has_ai_access`; `backend/.env.template` incluye
  `EMAIL_BACKEND`.
- **P3 (health check)** — fuera de alcance salvo pedido.

## Tasks

- [x] **T1** (P1) — `email_delivery_is_configured()` en `apps/accounts/views.py`
  con flag `EMAIL_DELIVERY_STRICT` (base `False`, production
  `config(..., default=True)`); gate en `RegisterView.create` (no crea token ni
  llama a `send_mail`) y en `ResendVerificationView` (no invalida tokens
  previos; 503 + `failed`).
- [x] **T2** (P1) — 3 witnesses nuevos: registro con backend de consola → 201 +
  `failed` + sin `send_mail` + sin token; reenvío con `locmem` → 503 + `failed`
  + token previo sigue `used=False`; con SMTP real → `sent` (no regresión).
  Los 5 tests previos siguen verdes (8/8).
- [x] **T3** (P2) — docs: `DEPLOY_EASYPANEL.md` + `backend/.env.template`.
- [ ] **T4** — gates, PR, JD dual, merge, cierre, AGLO-51, cleanup.

## Log

- **L1 — reporte de la persona, verbatim:** «me pasó con todos los mail el tema
  del registro aún no ha funcionado y había que aprobar a mano en el panel de
  admin» (la cuenta reportada se omite de este registro; quedó en la issue).
- **L2 — diagnóstico:** `EMAIL_BACKEND` default `console` (production.py sin
  override; `.env.template` sin `EMAIL_BACKEND`) → `send_mail` no falla y la API
  responde `sent`. El registro no bloquea login (`email_verified` informativo;
  sólo `is_active` bloquea): la aprobación manual era `has_ai_access`/`is_staff`.
  El link `/admin` depende de `user.is_staff`. `/ai/settings` requiere
  `has_ai_access` + `AI_ENCRYPTION_KEY`.
- **L3 — aprobación:** «aprobada la 464» → `status:approved`, AGLO-51 En curso.
