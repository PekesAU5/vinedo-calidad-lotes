"""Autenticación, sesiones en servidor, CSRF, límite de intentos y control de acceso por rol.

Decisión documentada en docs/adr/0001-autenticacion-roles-y-datos.md.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import abort, g, jsonify, redirect, request, url_for

import config
from db import ahora, get_db

COOKIE_SESION = "vin_sesion"
COOKIE_PRECSRF = "vin_precsrf"
METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS"}
ENDPOINTS_CAMBIO_CLAVE = {"cuenta", "api_cuenta_clave"}

_ph = PasswordHasher()  # argon2id con los parámetros recomendados por RFC 9106
_HASH_SENUELO = _ph.hash(secrets.token_urlsafe(16))  # iguala tiempos cuando el correo no existe


# ---------- Contraseñas ----------
def hashear(clave: str) -> str:
    return _ph.hash(clave)


def verificar(hash_guardado: str, clave: str) -> bool:
    try:
        return _ph.verify(hash_guardado, clave)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# ---------- Utilidades ----------
def _sha(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def ip_cliente() -> str:
    # Con VINEDO_CONFIAR_PROXY=1, ProxyFix (en app.py) ya puso aquí la IP real del cliente.
    return (request.remote_addr or "desconocida")[:64]


def normalizar_correo(c) -> str:
    return str(c or "").strip().lower()[:254]


# ---------- Límite de intentos ----------
def _desde():
    return (datetime.now() - timedelta(minutes=config.LOGIN_VENTANA_MIN)).isoformat(timespec="seconds")


def bloqueado(con, correo: str, ip: str) -> bool:
    desde = _desde()
    n_correo = con.execute("SELECT COUNT(*) FROM intentos_login WHERE clave=? AND ts>=?",
                           ("correo:" + correo, desde)).fetchone()[0]
    n_ip = con.execute("SELECT COUNT(*) FROM intentos_login WHERE clave=? AND ts>=?",
                       ("ip:" + ip, desde)).fetchone()[0]
    return n_correo >= config.LOGIN_MAX_POR_CORREO or n_ip >= config.LOGIN_MAX_POR_IP


def registrar_fallo(con, correo: str, ip: str):
    t = ahora()
    con.executemany("INSERT INTO intentos_login(clave, ts) VALUES(?, ?)", [("correo:" + correo, t), ("ip:" + ip, t)])
    # Limpieza de registros viejos para que la tabla no crezca sin límite
    con.execute("DELETE FROM intentos_login WHERE ts < ?",
                ((datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"),))
    con.commit()


def limpiar_fallos(con, correo: str):
    con.execute("DELETE FROM intentos_login WHERE clave=?", ("correo:" + correo,))
    con.commit()


# ---------- Login / sesiones ----------
def autenticar(con, correo: str, clave: str):
    """Devuelve el usuario si correo y contraseña coinciden y está activo; si no, None.
    Siempre ejecuta una verificación argon2 para no revelar por tiempo si el correo existe."""
    u = con.execute("SELECT * FROM usuarios WHERE correo=?", (correo,)).fetchone()
    if u is None:
        verificar(_HASH_SENUELO, clave)
        return None
    if not verificar(u["hash"], clave) or not u["activo"]:
        return None
    if _ph.check_needs_rehash(u["hash"]):
        con.execute("UPDATE usuarios SET hash=? WHERE id=?", (hashear(clave), u["id"]))
        con.commit()
    return u


def crear_sesion(con, usuario_id: int):
    token = secrets.token_urlsafe(32)
    t = datetime.now()
    con.execute("INSERT INTO sesiones VALUES(?,?,?,?,?,?)",
                (_sha(token), usuario_id, secrets.token_urlsafe(32), t.isoformat(timespec="seconds"),
                 t.isoformat(timespec="seconds"),
                 (t + timedelta(hours=config.SESION_MAX_HORAS)).isoformat(timespec="seconds")))
    con.execute("DELETE FROM sesiones WHERE expira < ?", (t.isoformat(timespec="seconds"),))
    con.commit()
    return token


def poner_cookie_sesion(resp, token: str):
    resp.set_cookie(COOKIE_SESION, token, max_age=config.SESION_MAX_HORAS * 3600, path="/",
                    httponly=True, secure=config.COOKIE_SECURE, samesite="Lax")
    resp.delete_cookie(COOKIE_PRECSRF, path="/", secure=config.COOKIE_SECURE, samesite="Strict")


def borrar_cookie_sesion(resp):
    resp.delete_cookie(COOKIE_SESION, path="/", httponly=True, secure=config.COOKIE_SECURE, samesite="Lax")


def cerrar_sesion(con, token: str):
    if token:
        con.execute("DELETE FROM sesiones WHERE token_sha256=?", (_sha(token),))
        con.commit()


def cargar_sesion():
    """before_request: deja en g.usuario y g.csrf la sesión válida, o None."""
    g.usuario, g.csrf, g.vinedos = None, None, None
    token = request.cookies.get(COOKIE_SESION)
    if not token or len(token) > 100:
        return
    con = get_db()
    fila = con.execute(
        """SELECT s.token_sha256, s.csrf, s.ultimo_uso, s.expira, u.id, u.correo, u.nombre, u.rol, u.activo,
                  u.debe_cambiar
           FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id WHERE s.token_sha256=?""",
        (_sha(token),)).fetchone()
    if fila is None:
        return
    t = datetime.now()
    inactiva = datetime.fromisoformat(fila["ultimo_uso"]) + timedelta(minutes=config.SESION_INACTIVIDAD_MIN) < t
    if inactiva or datetime.fromisoformat(fila["expira"]) < t or not fila["activo"]:
        con.execute("DELETE FROM sesiones WHERE token_sha256=?", (fila["token_sha256"],))
        con.commit()
        return
    if (t - datetime.fromisoformat(fila["ultimo_uso"])).total_seconds() > 60:  # no escribir en cada petición
        con.execute("UPDATE sesiones SET ultimo_uso=? WHERE token_sha256=?",
                    (t.isoformat(timespec="seconds"), fila["token_sha256"]))
        con.commit()
    g.usuario = {"id": fila["id"], "correo": fila["correo"], "nombre": fila["nombre"], "rol": fila["rol"],
                 "debe_cambiar": bool(fila["debe_cambiar"])}
    g.csrf = fila["csrf"]


# ---------- CSRF ----------
def origen_valido() -> bool:
    """Origin (o Referer si no hay Origin) debe ser este mismo sitio."""
    origen = request.headers.get("Origin") or request.headers.get("Referer")
    if not origen:
        return False
    p = urlsplit(origen)
    return f"{p.scheme}://{p.netloc}" == request.host_url.rstrip("/")


def nuevo_precsrf() -> str:
    return secrets.token_urlsafe(32)


def precsrf_valido() -> bool:
    cookie = request.cookies.get(COOKIE_PRECSRF, "")
    enviado = request.headers.get("X-CSRF-Token", "")
    return bool(cookie) and hmac.compare_digest(cookie, enviado)


def verificar_csrf():
    """before_request para métodos que cambian datos, excepto el login (que usa precsrf)."""
    if request.method in METODOS_SEGUROS:
        return None
    if not origen_valido():
        return jsonify(error="No pudimos confirmar que la petición viene de esta página. Recarga e intenta de nuevo."), 403
    if request.endpoint == "api_login":
        return None
    if g.usuario is None:
        return None  # las rutas protegidas responderán 401
    enviado = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
    if not hmac.compare_digest(g.csrf or "", enviado):
        return jsonify(error="Tu sesión cambió en otra pestaña. Recarga la página e intenta de nuevo."), 403
    return None


# ---------- Control de acceso ----------
def _es_api():
    return request.path.startswith("/api/")


def requiere_rol(*roles):
    """Protege una ruta: exige sesión válida y uno de los roles indicados. Se valida en el servidor."""
    def deco(fn):
        @wraps(fn)
        def envuelta(*a, **kw):
            if g.usuario is None:
                if _es_api():
                    return jsonify(error="Tu sesión terminó. Inicia sesión de nuevo."), 401
                return redirect(url_for("login_page"))
            if g.usuario["debe_cambiar"] and request.endpoint not in ENDPOINTS_CAMBIO_CLAVE:
                # Contraseña temporal: solo puede ir a Mi cuenta hasta que la cambie
                if _es_api():
                    return jsonify(error="Cambia tu contraseña temporal en Mi cuenta para continuar."), 403
                return redirect(url_for("cuenta"))
            if g.usuario["rol"] not in roles:
                if _es_api():
                    return jsonify(error="Esta acción no está disponible para tu cuenta."), 403
                abort(403)
            return fn(*a, **kw)
        return envuelta
    return deco


def vinedos_permitidos():
    """IDs de viñedos que el usuario puede ver. None = todos (administrador)."""
    if g.usuario is None:
        return set()
    if g.usuario["rol"] == "admin":
        return None
    if g.vinedos is None:
        g.vinedos = {r[0] for r in get_db().execute(
            "SELECT vinedo_id FROM asignaciones WHERE usuario_id=?", (g.usuario["id"],))}
    return g.vinedos


def puede_ver_vinedo(vinedo_id) -> bool:
    permitidos = vinedos_permitidos()
    return permitidos is None or vinedo_id in permitidos


def destino_por_rol(rol: str, debe_cambiar=False) -> str:
    if debe_cambiar:
        return url_for("cuenta")
    return url_for("admin_inicio") if rol == "admin" else url_for("campo_inicio")
