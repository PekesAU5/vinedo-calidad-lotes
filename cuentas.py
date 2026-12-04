"""Gestión de cuentas: crear usuarios, contraseñas temporales, desactivar y cambiar contraseña.

Lo usan las rutas del administrador (app.py) y la consola (gestion.py). Todas las consultas son
parametrizadas y las contraseñas se guardan solo como hash argon2id (auth.hashear).
"""
import re
import secrets

import auth
from db import ahora

ROLES = {"admin": "Administración", "encargado": "Encargado de viñedo"}
MIN_CLAVE = 12
MAX_CLAVE = 256
RE_CORREO = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class ErrorValidacion(ValueError):
    def __init__(self, mensaje, campo=None):
        super().__init__(mensaje)
        self.campo = campo


def limpiar(v, maximo):
    """Texto sin caracteres de control, recortado. El escape HTML lo hace Jinja al mostrarlo."""
    s = "".join(ch for ch in str(v or "") if ord(ch) >= 32)
    return s.strip()[:maximo]


def clave_temporal() -> str:
    return secrets.token_urlsafe(12)  # 16 caracteres, ~96 bits


def validar_clave(clave: str, correo: str = ""):
    if len(clave) < MIN_CLAVE:
        raise ErrorValidacion(f"Usa al menos {MIN_CLAVE} caracteres. Una frase corta que recuerdes funciona bien.", "nueva")
    if len(clave) > MAX_CLAVE:
        raise ErrorValidacion(f"Usa como máximo {MAX_CLAVE} caracteres.", "nueva")
    if correo and clave.strip().lower() == correo.strip().lower():
        raise ErrorValidacion("Elige una contraseña distinta de tu correo.", "nueva")


def _cerrar_sesiones(con, usuario_id, excepto_token=None):
    if excepto_token:
        con.execute("DELETE FROM sesiones WHERE usuario_id=? AND token_sha256<>?",
                    (usuario_id, auth._sha(excepto_token)))
    else:
        con.execute("DELETE FROM sesiones WHERE usuario_id=?", (usuario_id,))


def _validar_datos(con, nombre, correo, rol, vinedo_id, usuario_id=None):
    nombre = limpiar(nombre, 80)
    correo = auth.normalizar_correo(correo)
    if not nombre:
        raise ErrorValidacion("Escribe el nombre de la persona.", "nombre")
    if not RE_CORREO.match(correo):
        raise ErrorValidacion("Escribe un correo con el formato nombre@dominio.mx.", "correo")
    if rol not in ROLES:
        raise ErrorValidacion("Elige un rol: Administración o Encargado de viñedo.", "rol")
    otro = con.execute("SELECT id FROM usuarios WHERE correo=?", (correo,)).fetchone()
    if otro and otro[0] != usuario_id:
        raise ErrorValidacion("Ya existe una cuenta con ese correo. Búscala en la lista de usuarios.", "correo")
    if rol == "encargado":
        if vinedo_id is None or not con.execute("SELECT 1 FROM vinedos WHERE id=?", (vinedo_id,)).fetchone():
            raise ErrorValidacion("Elige el viñedo que va a registrar esta persona.", "vinedo")
    return nombre, correo


def crear_usuario(con, nombre, correo, rol, vinedo_id=None):
    """Crea la cuenta con una contraseña temporal. Devuelve (id, clave_temporal)."""
    nombre, correo = _validar_datos(con, nombre, correo, rol, vinedo_id)
    clave = clave_temporal()
    cur = con.execute(
        "INSERT INTO usuarios(correo, nombre, rol, hash, activo, creado, debe_cambiar) VALUES(?,?,?,?,1,?,1)",
        (correo, nombre, rol, auth.hashear(clave), ahora()))
    uid = cur.lastrowid
    if rol == "encargado":
        con.execute("INSERT INTO asignaciones VALUES(?, ?)", (uid, vinedo_id))
    con.commit()
    return uid, clave


def editar_usuario(con, usuario_id, nombre, correo, rol, vinedo_id=None, propio=False):
    """Cambia nombre, correo, rol y viñedo asignado. Nadie se quita su propio rol de administración,
    y no se puede dejar el sistema sin una cuenta de administración activa."""
    u = con.execute("SELECT rol, activo FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    if propio and rol != u["rol"]:
        raise ErrorValidacion("No puedes cambiar tu propio rol. Pídelo a otra cuenta de administración.", "rol")
    if u["rol"] == "admin" and rol != "admin" and u["activo"] and admins_activos(con) <= 1:
        raise ErrorValidacion("Es la única cuenta de administración activa. Crea otra antes de cambiarle el rol.", "rol")
    nombre, correo = _validar_datos(con, nombre, correo, rol, vinedo_id, usuario_id)
    con.execute("UPDATE usuarios SET nombre=?, correo=?, rol=? WHERE id=?", (nombre, correo, rol, usuario_id))
    con.execute("DELETE FROM asignaciones WHERE usuario_id=?", (usuario_id,))
    if rol == "encargado":
        con.execute("INSERT INTO asignaciones VALUES(?, ?)", (usuario_id, vinedo_id))
    if rol != u["rol"]:
        _cerrar_sesiones(con, usuario_id)  # entra de nuevo y llega a la pantalla de su nuevo rol
    con.commit()


def restablecer_clave(con, usuario_id):
    """Nueva contraseña temporal; la anterior deja de servir y se cierran sus sesiones."""
    clave = clave_temporal()
    con.execute("UPDATE usuarios SET hash=?, debe_cambiar=1 WHERE id=?", (auth.hashear(clave), usuario_id))
    _cerrar_sesiones(con, usuario_id)
    correo = con.execute("SELECT correo FROM usuarios WHERE id=?", (usuario_id,)).fetchone()[0]
    con.execute("DELETE FROM intentos_login WHERE clave=?", ("correo:" + correo,))
    con.commit()
    return clave


def admins_activos(con) -> int:
    return con.execute("SELECT COUNT(*) FROM usuarios WHERE rol='admin' AND activo=1").fetchone()[0]


def fijar_activo(con, usuario_id, activo: bool):
    u = con.execute("SELECT rol, activo FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    if not activo and u["rol"] == "admin" and u["activo"] and admins_activos(con) <= 1:
        raise ErrorValidacion("Es la única cuenta de administración activa. Crea otra antes de desactivar esta.")
    con.execute("UPDATE usuarios SET activo=? WHERE id=?", (1 if activo else 0, usuario_id))
    if not activo:
        _cerrar_sesiones(con, usuario_id)
    con.commit()


def cambiar_clave(con, usuario_id, nueva, correo="", token_actual=None):
    """Guarda la contraseña nueva y cierra las demás sesiones del usuario (la actual sigue abierta)."""
    validar_clave(nueva, correo)
    con.execute("UPDATE usuarios SET hash=?, debe_cambiar=0 WHERE id=?", (auth.hashear(nueva), usuario_id))
    _cerrar_sesiones(con, usuario_id, excepto_token=token_actual)
    con.commit()
