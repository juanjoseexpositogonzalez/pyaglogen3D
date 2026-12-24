# #473 — Admin panel: verify an account's email by hand

Issue: juanjoseexpositogonzalez/pyaglogen3D#473 (`status:approved`, `type:feat`).

## Specs

- **S1** (persona, verbatim): «Vale y anota el tema de verificación de usuarios y añadir en el panel de admin un botón para verificar.»
- **S2** (verbatim): «**Backend**: incluir `email_verified` en los campos que `AdminUserDetailView` (PATCH `/api/v1/auth/admin/users/<uuid:user_id>/`) permite editar por staff (con el mismo patrón de guardas que el resto: no afecta a la propia cuenta, audit en log).»
- **S3** (verbatim): «**Frontend (`/admin`)**: control para verificar/desverificar una cuenta — un botón «Verify email» junto a la pill «Unverified» (o un toggle con el resto de flags del usuario expandido), que haga PATCH de `email_verified` y refresque la lista; mensajes/estado coherentes con el kit existente.»
- **S4** (verbatim): «**Tests**: backend (PATCH de `email_verified` por staff OK; por no-staff 403/404; no permitido en la propia cuenta si aplica la regla) y frontend (el botón envía el PATCH y actualiza la UI).»
- **S5** (verbatim): «Fuera de alcance: cambiar el flujo de verificación por correo (#464 lo dejó honesto) ni el de OAuth.»

## Tasks

- T1 (S2, S4) Backend: `email_verified` en `allowed_fields` de `AdminUserDetailView.patch` + `logger.info` de auditoría al cambiar; tests en `backend/tests/test_admin_user_verification.py` — commit `feat(admin): ...`
- T2 (S3, S4) Frontend: botón «Verify email» junto a la pill «Unverified» + switch «Email verified» en el formulario de edición; `adminApi.updateUser` acepta `email_verified`; tests en `app/admin/__tests__/page.test.tsx` — commit `feat(admin): ...`
- T3 (S1–S5) ODD + PR + JD dual + merge.

## Log

- **L1 — pedido (issue #473, verbatim):** «Vale y anota el tema de verificación de usuarios y añadir en el panel de admin un botón para verificar.» Contexto: tras el incidente de correo de #464 hubo que «aprobar a mano» cuentas desde `/admin`; hoy el panel muestra `email_verified` como pill («Unverified») pero `AdminUserDetailView` solo acepta `["first_name", "last_name", "is_staff", "is_active"]` y `AdminUserSerializer` declara `email_verified` de solo lectura → verificar una cuenta exige `manage.py shell`.
- **L2 — exploración:** `backend/apps/accounts/views.py:404` `AdminUserDetailView.patch` (guarda de auto-degradación de `is_staff`; sin guarda para `is_active`), `AdminUserSerializer` (campos), `frontend/src/app/admin/page.tsx` (UserCard con edit form de switches, pill «Unverified» en la cabecera), `frontend/src/lib/api.ts` `adminApi.updateUser`. `IsEmailVerified` (`apps/accounts/permissions.py:75`) no está usada por ninguna vista; `email_verified` solo se consulta en el modelo/adapters y en la UI. No hay spec canónica de admin/auth en `openspec/specs/` → no hay delta que escribir.
- **L3 — decisión sobre la guarda de cuenta propia (S2/S4):** `is_staff`/`is_active` tienen guarda de cuenta propia porque pueden dejarte fuera del panel; marcar tu propio email como verificado no puede bloquear a nadie (amplía acceso) y es exactamente la salida manual que necesita un admin cuyo correo no llega. Por eso `email_verified` se permite también en la propia cuenta, con un test que lo fija (`test_staff_verifies_own_account`), y la guarda existente de auto-degradación de `is_staff` se conserva cubierta por `test_self_demotion_guard_still_refuses`.
- **L4 — decisión de UX (S3):** doble acceso: (a) botón «Verify email» (con `aria-label="Verify email for <nombre>"`) junto a la pill «Unverified», visible solo si `!email_verified` y fuera del modo edición, con `stopPropagation` para no abrir la lista de proyectos al pulsarlo; (b) switch «Email verified» en el formulario de edición para poder desverificar. Error de verificación rechazada en su propio `Callout` junto a la tarjeta (patrón de #265).
- **L5 — gates:** backend `makemigrations --check` sin cambios; `pytest -q` 2347 passed / 5 skipped; `ruff check` 275 (= baseline); `mypy .` 1645 local (≤ baseline 1649 en CI; mi archivo nuevo mypy-limpio). Frontend `vitest run` 1713 passed; `eslint` 8 warnings / 0 errors (= baseline); `tsc --noEmit` limpio.
