"""Fixtures compartidas.

Las pruebas usan una base SQLite temporal: VINEDO_DB se fija ANTES de importar la app,
así nunca tocan lotes.db. Los usuarios de prueba se crean aquí con contraseñas propias
de las pruebas (no son las de seed.example.json).
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="vinedo-pruebas-"))
os.environ["VINEDO_DB"] = str(_TMP / "pruebas.db")
os.environ["VINEDO_COOKIE_SECURE"] = "1"
os.environ["VINEDO_CONFIAR_PROXY"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

import app as app_mod  # noqa: E402
import auth  # noqa: E402
import db  # noqa: E402

ORIGEN = "https://localhost"
CLAVE = "Clave-De-Prueba-Larga-1"
ADMIN = "admin@pruebas.test"
ENC1 = "enc1@pruebas.test"   # asignado a Viñedo A
ENC2 = "enc2@pruebas.test"   # asignado a Viñedo B y Viñedo C


def fila_valida(i=0):
    """Una fila real de la base de vinos, como dict de las 11 mediciones."""
    r = app_mod.DF_REF.iloc[i]
    return {f: float(r[f]) for f in app_mod.FEATURES}


@pytest.fixture(scope="session")
def datos():
    """Viñedos, usuarios y un lote por viñedo. Devuelve los ids."""
    con = db.conectar()
    t = db.ahora()
    ids = {}
    for nombre in ("Viñedo A", "Viñedo B", "Viñedo C"):
        con.execute("INSERT INTO vinedos(nombre, ubicacion, variedad, creado) VALUES(?,?,?,?)",
                    (nombre, "Ubicación", "Chenin blanc", t))
        ids[nombre] = con.execute("SELECT id FROM vinedos WHERE nombre=?", (nombre,)).fetchone()[0]
    usuarios = [(ADMIN, "Admin", "admin", []), (ENC1, "Uno", "encargado", ["Viñedo A"]),
                (ENC2, "Dos", "encargado", ["Viñedo B", "Viñedo C"])]
    for correo, nombre, rol, vins in usuarios:
        con.execute("INSERT INTO usuarios(correo, nombre, rol, hash, activo, creado) VALUES(?,?,?,?,1,?)",
                    (correo, nombre, rol, auth.hashear(CLAVE), t))
        uid = con.execute("SELECT id FROM usuarios WHERE correo=?", (correo,)).fetchone()[0]
        ids[correo] = uid
        for v in vins:
            con.execute("INSERT INTO asignaciones VALUES(?, ?)", (uid, ids[v]))
    for i, nombre in enumerate(("Viñedo A", "Viñedo B", "Viñedo C")):
        d = fila_valida(i)
        ev = app_mod.CAL.evaluar(d)
        cur = con.execute(
            """INSERT INTO lotes(nombre, variedad, notas, creado, probabilidad, lectura, datos, vinedo_id, creado_por)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (f"Lote de {nombre}", "Chenin blanc", "", t, ev["probabilidad"], ev["nivel"].etiqueta,
             json.dumps(d), ids[nombre], None))
        ids["lote " + nombre] = cur.lastrowid
    con.commit()
    con.close()
    return ids


@pytest.fixture(autouse=True)
def limpiar_intentos():
    """Cada prueba empieza sin intentos fallidos registrados."""
    con = db.conectar()
    con.execute("DELETE FROM intentos_login")
    con.commit()
    con.close()
    yield


class Navegador:
    """Cliente de prueba que se comporta como la página: HTTPS, mismo Origin y token CSRF."""

    def __init__(self):
        self.c = app_mod.app.test_client()
        self.csrf = None

    def _pedir(self, metodo, url, csrf=True, origen=ORIGEN, **kw):
        headers = dict(kw.pop("headers", {}) or {})
        if origen:
            headers.setdefault("Origin", origen)
        if csrf and self.csrf:
            headers.setdefault("X-CSRF-Token", self.csrf)
        return self.c.open(url, method=metodo, base_url=ORIGEN, headers=headers, **kw)

    def get(self, url, **kw):
        return self._pedir("GET", url, **kw)

    def post(self, url, **kw):
        return self._pedir("POST", url, **kw)

    def put(self, url, **kw):
        return self._pedir("PUT", url, **kw)

    def delete(self, url, **kw):
        return self._pedir("DELETE", url, **kw)

    def cookie(self, nombre):
        c = self.c.get_cookie(nombre, domain="localhost")
        return c.value if c else None

    def login(self, correo, clave=CLAVE, precsrf=True):
        self.get("/login")
        headers = {"X-CSRF-Token": self.cookie(auth.COOKIE_PRECSRF) if precsrf else ""}
        r = self.post("/api/login", json={"correo": correo, "clave": clave}, csrf=False, headers=headers)
        if r.status_code == 200:
            pagina = self.get(r.get_json()["destino"]).get_data(as_text=True)
            m = re.search(r'name="csrf-token" content="([^"]+)"', pagina)
            self.csrf = m.group(1) if m else None
        return r


@pytest.fixture
def nav():
    return Navegador()


@pytest.fixture
def admin(datos):
    n = Navegador()
    assert n.login(ADMIN).status_code == 200
    return n


@pytest.fixture
def enc1(datos):
    n = Navegador()
    assert n.login(ENC1).status_code == 200
    return n
