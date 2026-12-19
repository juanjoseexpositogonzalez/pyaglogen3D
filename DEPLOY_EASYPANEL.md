# Deploy en Easypanel / VPS

Guía mínima para este branch (`build/easypanel-deploy`) usando `docker-compose.prod.yml`.

## 1. Crear los archivos reales de entorno

Estos archivos NO se versionan y SON obligatorios:

- `backend/.env`
- `frontend/.env`

```bash
cp backend/.env.template backend/.env
cp frontend/.env.template frontend/.env
```

### Importante

- `backend/.env` lo consumen `db`, `backend`, `worker` y `beat`.
- `frontend/.env` se usa en build-time para Next.js. Si cambiás `NEXT_PUBLIC_API_URL`, tenés que reconstruir la imagen del frontend.

Si vas a levantar con Docker Compose en la VPS, exportá primero ambas variables de entorno para que Compose también pueda interpolar `NEXT_PUBLIC_API_URL` durante el build:

```bash
set -a
. backend/.env
. frontend/.env
set +a
docker compose -f docker-compose.prod.yml up -d --build
```

## 2. Variables mínimas

### `backend/.env`

Verificá especialmente:

- `SECRET_KEY`
- `DATABASE_URL`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `ALLOWED_HOSTS`
- `CSRF_TRUSTED_ORIGINS`
- `CORS_ORIGINS`
- `FRONTEND_URL`

`DATABASE_URL` debe coincidir con las credenciales `POSTGRES_*` del mismo archivo.

#### Email (registro / verificación) — #464

Sin `EMAIL_BACKEND` Django usa el backend de **consola**: el mail se imprime en el
log y nunca se envía. En producción (`EMAIL_DELIVERY_STRICT` es `true` por
default) los endpoints de verificación responden `verification_email_status:
"failed"` en ese caso, en vez de decir «sent» (el registro con 201 + `failed`;
el reenvío con 503). `EMAIL_DELIVERY_STRICT=false` en el `.env` es la válvula de
escape para staging, donde el backend de consola puede ser deliberado.

- `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`
- `EMAIL_HOST`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=true`
- `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`
- `DEFAULT_FROM_EMAIL`

#### Asistente IA — #464

- `AI_ENCRYPTION_KEY` — clave Fernet para cifrar las API keys de los proveedores.
  Generala con
  `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
  Si está vacía, guardar una API key en `/ai/settings` falla con
  `AI_ENCRYPTION_KEY must be set in environment`.

#### Cuentas: admin y acceso al asistente IA — #464

- El link **Users** del panel (`/admin`) sólo aparece si la cuenta tiene
  `is_staff=true` (`AppShell` → `Sidebar`); la página `/admin` también redirige
  sin ese flag.
- El asistente IA (`/ai`, `/ai/settings`) requiere `has_ai_access`: staff siempre
  lo tiene; el resto se otorga por cuenta desde `/admin`.
- Promover un admin desde el contenedor backend:

  ```bash
  docker compose -f docker-compose.prod.yml exec backend python manage.py shell -c \
    "from apps.accounts.models import User; print(list(User.objects.filter(email='tu@email').values('is_staff','is_active','email_verified'))); User.objects.filter(email='tu@email').update(is_staff=True)"
  ```

### `frontend/.env`

Variable clave:

- `NEXT_PUBLIC_API_URL`

Ejemplos válidos:

- Subdominios separados: `https://api.tudominio.com/api/v1`
- Mismo dominio con proxy por path: `https://app.tudominio.com/api/v1`

## 3. Routing / proxy esperado

### Opción recomendada: subdominios separados

- Frontend → `frontend:3000`
- Backend API → `backend:8080`

Ejemplo público:

- `https://app.tudominio.com` → servicio frontend
- `https://api.tudominio.com` → servicio backend
- `NEXT_PUBLIC_API_URL=https://api.tudominio.com/api/v1`

### Opción alternativa: mismo dominio con path proxy

- `/` → frontend
- `/api/` → backend
- `NEXT_PUBLIC_API_URL=https://app.tudominio.com/api/v1`

Si usás esta opción, el proxy de Easypanel/Nginx tiene que reenviar `/api/` al backend sin romper el prefijo.

## 4. Primer deploy: migraciones

Después del primer `up -d --build`, corré migraciones antes de dar por válido el deploy:

```bash
docker compose -f docker-compose.prod.yml exec backend python manage.py migrate
```

Opcional:

```bash
docker compose -f docker-compose.prod.yml exec backend python manage.py createsuperuser
```

## 5. Nota sobre healthcheck del backend

La imagen del backend trae un `HEALTHCHECK` hacia `/api/v1/health/`, pero esa ruta no existe hoy en Django. En este compose se desactiva explícitamente para evitar falsos negativos en Easypanel/VPS.
