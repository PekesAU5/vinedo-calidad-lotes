"""Configuración leída de variables de entorno (.env). Ver .env.example."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")


def _bool(nombre, defecto):
    v = os.environ.get(nombre)
    return defecto if v is None else v.strip().lower() in ("1", "true", "si", "sí", "yes")


def _int(nombre, defecto):
    try:
        return int(os.environ.get(nombre, defecto))
    except ValueError:
        return defecto


DB_PATH = Path(os.environ.get("VINEDO_DB", "lotes.db"))
if not DB_PATH.is_absolute():  # relativo a la carpeta del proyecto, no a donde se lance el servidor
    DB_PATH = BASE / DB_PATH
HOST = os.environ.get("VINEDO_HOST", "127.0.0.1")
PORT = _int("VINEDO_PORT", 5000)

# Cookies Secure: los navegadores las aceptan en http://localhost y 127.0.0.1.
# Solo se desactiva para depurar en otra IP de la red local sin HTTPS.
COOKIE_SECURE = _bool("VINEDO_COOKIE_SECURE", True)
HSTS = _bool("VINEDO_HSTS", False)  # activar solo cuando el sitio se sirva por HTTPS

SESION_INACTIVIDAD_MIN = _int("VINEDO_SESION_INACTIVIDAD_MIN", 120)
SESION_MAX_HORAS = _int("VINEDO_SESION_MAX_HORAS", 12)

LOGIN_VENTANA_MIN = _int("VINEDO_LOGIN_VENTANA_MIN", 15)
LOGIN_MAX_POR_CORREO = _int("VINEDO_LOGIN_MAX_POR_CORREO", 5)
LOGIN_MAX_POR_IP = _int("VINEDO_LOGIN_MAX_POR_IP", 20)

# Solo para detrás de un proxy inverso de confianza (nginx, Caddy): usa X-Forwarded-For.
CONFIAR_PROXY = _bool("VINEDO_CONFIAR_PROXY", False)
