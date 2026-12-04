# Evaluador de calidad de lotes de vino

Flask + SQLite + un modelo de scikit-learn. Cada lote recibe una puntuación de calidad de 0 a 100,
un nivel (Excelente, Buena, Regular, Baja) y la lista de mediciones que más la están bajando.
Las decisiones de autenticación, roles y datos están en `docs/adr/0001-autenticacion-roles-y-datos.md`.

Requiere Python 3.10 o superior.

## Puesta en marcha

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env
.venv\Scripts\python seed.py
.venv\Scripts\python app.py
```

Abre http://localhost:5000.

- `seed.py` crea los viñedos, los usuarios de prueba y 8 lotes de ejemplo por viñedo. Puedes correrlo
  otra vez sin duplicar nada. Con `--sin-lotes` crea solo viñedos y usuarios.
- `python train.py` (opcional) reentrena desde cero y regenera `model.joblib` y `metrics.json`.
- La fuente Inter y los iconos Lucide están dentro de `static/`; la página no llama a servicios externos.

## Usuarios de prueba

Están en `seed.example.json`, no en el código. Para cambiar correos o contraseñas, copia ese archivo
a `seed.json` (ignorado por git), edítalo y vuelve a correr `seed.py`. Las contraseñas deben tener
al menos 12 caracteres. No uses estas contraseñas fuera de tu equipo.

| Rol | Correo | Contraseña | Qué ve |
| --- | --- | --- | --- |
| Administrador | admin@vinedo.test | Admin-Prueba-2026 | Todos los viñedos, comparaciones, historial, calificación de cata y reentrenamiento. No captura lotes. |
| Encargado | encargado1@vinedo.test | Campo-Prueba-2026 | Solo Viñedo El Mirador. Registra lotes desde el celular. |
| Encargado | encargado2@vinedo.test | Campo-Prueba-2026 | Solo Viñedo Los Encinos y Viñedo Santa Rosa. |

Al entrar, el administrador llega a `/admin` y el encargado a `/campo`.

## Cómo se calcula la calidad

1. El modelo estima `p`, la probabilidad de que la cata del lote dé 7 o más.
2. `p` se convierte en puntos con cortes fijos, interpolando en línea recta entre ellos:
   `p = 0` → 0, tasa base de la base de vinos (≈ 0.21) → 40, umbral del modelo (≈ 0.29) → 60,
   `p = 0.5` → 80, `p = 1` → 100.
3. Nivel: Excelente desde 80, Buena desde 60, Regular desde 40 y Baja por debajo de 40.
4. **¿Qué está afectando la calidad?** Para cada medición fuera del rango ideal (P25 a P75 de los vinos
   con calidad 7 o más) se recalcula la puntuación poniendo solo esa medición en la mediana de esos
   vinos. La diferencia es el impacto en puntos. Se muestran hasta 5, de mayor a menor impacto, con el
   valor actual, el rango ideal y una recomendación.

## Configuración (.env)

Todas las variables están explicadas en `.env.example`. `.env` está en `.gitignore`.

- `VINEDO_COOKIE_SECURE=1` por defecto. Chrome, Edge y Firefox aceptan cookies `Secure` en
  `http://localhost`. Safari puede rechazarlas; si no logras iniciar sesión en Safari, pon
  `VINEDO_COOKIE_SECURE=0` solo en tu equipo.
- `VINEDO_HSTS=1` solo cuando el sitio se sirva por HTTPS.
- `VINEDO_CONFIAR_PROXY=1` solo detrás de un proxy inverso de confianza (nginx, Caddy).

## Pruebas y auditoría

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m pip_audit -r requirements.txt
```

Las pruebas usan una base temporal y no tocan `lotes.db`. Cubren el inicio de sesión (mensajes que no
revelan si el correo existe, límite de intentos, CSRF, rotación y caducidad de sesión), el control de
acceso por rol y por viñedo, y el cálculo de calidad (escala, niveles, validación y factores).

## Producción

Guía paso a paso para el plan gratuito de PythonAnywhere: [docs/despliegue-pythonanywhere.md](docs/despliegue-pythonanywhere.md).

`python app.py` usa el servidor de desarrollo de Flask. Para publicar en otro servidor:

- Sirve la app con un servidor WSGI (por ejemplo `waitress-serve --host 127.0.0.1 --port 5000 app:app`)
  detrás de un proxy con HTTPS, y activa `VINEDO_HSTS=1` y `VINEDO_CONFIAR_PROXY=1`.
- Crea los usuarios con `python seed.py --claves-nuevas` (contraseñas aleatorias en `credenciales.txt`)
  o con un `seed.json` propio; no uses las contraseñas de `seed.example.json`.
- Respalda `lotes.db` con regularidad.
