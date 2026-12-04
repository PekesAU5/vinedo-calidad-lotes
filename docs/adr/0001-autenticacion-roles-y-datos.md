# ADR-0001: Autenticación con sesiones en servidor, roles y modelo de datos por viñedo

**Status:** Accepted
**Date:** 2026-12-03
**Deciders:** Responsable del proyecto

## Context

La aplicación evalúa lotes de vino con un modelo de scikit-learn servido por Flask, y guarda los lotes en SQLite (`lotes.db`). Hasta ahora no había usuarios: cualquiera que abriera la página podía crear, calificar y borrar lotes, o reentrenar el modelo.

Se necesitan dos roles:

- **Administrador:** ve todos los viñedos, compara su calidad, califica catas, reentrena el modelo y borra lotes. No captura datos.
- **Encargado de viñedo:** usa el teléfono al aire libre. Solo ve y registra lotes de los viñedos que tiene asignados.

Restricciones:

- Un solo servidor y pocos usuarios (decenas como mucho).
- El equipo ya conoce Python y Flask.
- Instalación local sencilla, con `pip install` y nada más.
- El encargado no debe poder ver datos de otro viñedo cambiando la URL ni llamando a la API directamente.

### Requisitos no funcionales

| Requisito | Objetivo |
|---|---|
| Usuarios concurrentes | < 50 |
| Latencia de una página | < 300 ms en local (la predicción del modelo tarda unos 50 ms) |
| Disponibilidad | Un solo nodo; respaldo = copiar `lotes.db` |
| Seguridad | OWASP ASVS nivel 1 para autenticación, sesiones y control de acceso |

## Decision

1. **Mantener Flask + SQLite** y ampliar el esquema. No se agregan un framework de frontend ni otra base de datos.
2. **Sesiones guardadas en el servidor.** La sesión vive en la tabla `sesiones`. La cookie `vin_sesion` solo lleva un token aleatorio de 256 bits, y la tabla guarda su SHA-256, no el token. La cookie es `HttpOnly`, `Secure` y `SameSite=Lax`. La sesión caduca por inactividad (2 h) y por duración total (12 h). Al cerrar sesión, la fila se borra.
3. **Contraseñas con argon2id** (`argon2-cffi`, parámetros por defecto RFC 9106). Si los parámetros cambian, el hash se rehace al iniciar sesión.
4. **Control de acceso en el servidor, en dos capas:**
   - Rol por ruta: el decorador `requiere_rol("admin" | "encargado")` protege cada página y cada endpoint.
   - Pertenencia por registro: `vinedos_permitidos(usuario)` filtra todas las consultas del encargado. Si un encargado pide un recurso de otro viñedo, recibe **404**, no 403, para no confirmar que el recurso existe.
5. **CSRF:**
   - Token de sincronización por sesión: va en `<meta name="csrf-token">` y se envía en `X-CSRF-Token`.
   - El servidor verifica `Origin`/`Referer` en cada petición que cambia datos.
   - El login usa un token previo, de doble envío, en la cookie `vin_precsrf`.
6. **Límite de intentos de login** guardado en SQLite (tabla `intentos_login`): 5 fallos por correo y 20 por IP en 15 minutos. El error es el mismo exista o no el correo. Si el correo no existe, se verifica contra un hash señuelo para que el tiempo de respuesta sea igual.
7. **Encabezados de seguridad** en cada respuesta: CSP estricta, `frame-ancestors 'none'` y `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` y COOP. HSTS se activa con `VINEDO_HSTS=1`, cuando el sitio se sirve por HTTPS.
8. **Páginas renderizadas en el servidor con Jinja**, que escapa la salida automáticamente. JavaScript solo mejora la interacción (validación, asistente de captura, confirmaciones). Los datos sensibles nunca llegan al cliente si el rol no los puede ver.

### Modelo de datos

```
usuarios(id PK, correo UNIQUE NOCASE, nombre, rol CHECK(admin|encargado),
         hash, activo, creado)
vinedos(id PK, nombre UNIQUE, ubicacion, variedad, creado)
asignaciones(usuario_id FK, vinedo_id FK, PK(usuario_id, vinedo_id))
sesiones(token_sha256 PK, usuario_id FK, csrf, creado, ultimo_uso, expira)
intentos_login(id PK, clave, ts)           -- clave = "correo:<x>" | "ip:<x>"
lotes(id PK, vinedo_id FK NULL, creado_por FK NULL, nombre, variedad, notas,
      creado, probabilidad, lectura, datos JSON, cata, entrenado)
modelos(version PK, ...)                   -- sin cambios
```

Los lotes que ya existían quedan con `vinedo_id NULL`. Solo el administrador los ve, bajo "Sin viñedo".

```
Navegador ──cookie vin_sesion──▶ Flask
   │                              ├─ before_request: cargar sesión, renovar actividad
   │                              ├─ requiere_rol(...) en cada ruta
   │                              ├─ vinedos_permitidos() en cada consulta
   │                              ├─ calidad.py: probabilidad → puntuación 0-100, factores
   │                              └─ after_request: encabezados de seguridad
   └──────────────────────────────▶ SQLite (lotes.db), consultas parametrizadas
```

## Options Considered

### Opción A: Sesiones en servidor con Flask + SQLite (elegida)

| Dimensión | Evaluación |
|---|---|
| Complejidad | Baja |
| Costo | Nulo |
| Escalabilidad | Suficiente para < 50 usuarios en un nodo |
| Familiaridad | Alta (el código ya es Flask) |

**Pros:** cerrar sesión invalida de verdad la sesión, que se puede revocar en el servidor. No depende de servicios externos. Solo dos dependencias nuevas.
**Cons:** una consulta a SQLite por petición. Con varios nodos habría que mover las sesiones a un almacén compartido.

### Opción B: JWT en cookie, sin estado

| Dimensión | Evaluación |
|---|---|
| Complejidad | Media |
| Costo | Nulo |
| Escalabilidad | Alta |
| Familiaridad | Media |

**Pros:** no consulta la base para validar la sesión.
**Cons:** revocar un token al cerrar sesión o al desactivar un usuario requiere una lista negra, que vuelve a tener estado. Hay que rotar la clave y es fácil configurar mal el algoritmo. Su ventaja de escala no se necesita aquí.

### Opción C: Flask-Login + Flask-WTF + Flask-Limiter

| Dimensión | Evaluación |
|---|---|
| Complejidad | Baja-media |
| Costo | Nulo |
| Escalabilidad | Igual que A |
| Familiaridad | Media |

**Pros:** son piezas conocidas.
**Cons:** suma tres dependencias. Flask-Login usa por defecto la sesión firmada del cliente, que no se puede revocar en el servidor. El límite de intentos guarda su estado en memoria y se pierde al reiniciar. El código propio de la opción A es corto (unas 200 líneas) y está cubierto por pruebas.

### Opción D: Proveedor externo (Auth0, Supabase Auth)

**Cons:** requiere internet, una cuenta y una configuración OAuth, para pocos usuarios internos. Se descarta por ahora.

## Trade-off Analysis

La opción A cambia escalabilidad horizontal, que no se necesita, por revocación inmediata, cero servicios externos y código pequeño y fácil de auditar. Su riesgo es mantener código de seguridad propio. Se mitiga con pruebas automáticas de login, roles, CSRF y límite de intentos (`tests/`) y revisando las dependencias con `pip-audit`.

## Consequences

- **Más fácil:** desactivar a un usuario corta sus sesiones al instante. Las pruebas verifican el aislamiento entre viñedos con peticiones reales.
- **Más difícil:** escalar a varios servidores exigiría mover `sesiones` e `intentos_login` a un almacén compartido, como Redis o Postgres.
- **Revisar cuando crezca:**
  - Agregar una pantalla de administración de usuarios y viñedos (hoy se usa `seed.py`).
  - Agregar recuperación de contraseña por correo.
  - Agregar un segundo factor (2FA) para administradores.
  - Servir con waitress o gunicorn detrás de HTTPS y activar HSTS.

## Action Items

1. [x] Esquema y migración en `db.py`.
2. [x] `auth.py`: hash, sesiones, CSRF, límite de intentos, decoradores.
3. [x] `seguridad.py`: encabezados.
4. [x] `seed.py` con `seed.example.json`.
5. [x] Pruebas en `tests/`.
6. [ ] Desplegar detrás de HTTPS y activar `VINEDO_HSTS=1`.
