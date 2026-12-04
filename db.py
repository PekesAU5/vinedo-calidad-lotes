"""Conexión a SQLite, esquema y migraciones. Todas las consultas del proyecto son parametrizadas."""
import sqlite3
from datetime import datetime

from flask import g

import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    correo TEXT NOT NULL UNIQUE COLLATE NOCASE,
    nombre TEXT NOT NULL,
    rol TEXT NOT NULL CHECK (rol IN ('admin', 'encargado')),
    hash TEXT NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1,
    creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vinedos(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    ubicacion TEXT NOT NULL DEFAULT '',
    variedad TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS asignaciones(
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    vinedo_id INTEGER NOT NULL REFERENCES vinedos(id) ON DELETE CASCADE,
    PRIMARY KEY (usuario_id, vinedo_id));
CREATE TABLE IF NOT EXISTS sesiones(
    token_sha256 TEXT PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    csrf TEXT NOT NULL,
    creado TEXT NOT NULL,
    ultimo_uso TEXT NOT NULL,
    expira TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intentos_login(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clave TEXT NOT NULL,
    ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_intentos_clave_ts ON intentos_login(clave, ts);
CREATE TABLE IF NOT EXISTS lotes(
    id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT, variedad TEXT, notas TEXT,
    creado TEXT, probabilidad REAL, lectura TEXT, datos TEXT, cata REAL, entrenado INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS modelos(
    version INTEGER PRIMARY KEY, creado TEXT, lotes_propios INTEGER, accuracy REAL,
    precision REAL, recall REAL, f1 REAL, auc REAL, nota TEXT);
"""


def ahora():
    return datetime.now().isoformat(timespec="seconds")


def conectar(ruta=None):
    con = sqlite3.connect(ruta or config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def migrar(con, metrics_test=None):
    con.executescript(ESQUEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(lotes)")}
    for col, tipo in (("cata", "REAL"), ("entrenado", "INTEGER DEFAULT 0"),
                      ("vinedo_id", "INTEGER REFERENCES vinedos(id) ON DELETE SET NULL"),
                      ("creado_por", "INTEGER REFERENCES usuarios(id) ON DELETE SET NULL")):
        if col not in cols:
            con.execute(f"ALTER TABLE lotes ADD COLUMN {col} {tipo}")  # nombres fijos, no vienen del usuario
    con.execute("CREATE INDEX IF NOT EXISTS ix_lotes_vinedo ON lotes(vinedo_id, id)")
    if "debe_cambiar" not in {r[1] for r in con.execute("PRAGMA table_info(usuarios)")}:
        # 1 = entra con contraseña temporal y debe cambiarla antes de usar el sistema
        con.execute("ALTER TABLE usuarios ADD COLUMN debe_cambiar INTEGER NOT NULL DEFAULT 0")
    if metrics_test and not con.execute("SELECT 1 FROM modelos").fetchone():
        t = metrics_test
        con.execute("INSERT INTO modelos VALUES(1,?,0,?,?,?,?,?,?)",
                    (ahora(), t["accuracy"], t["precision"], t["recall"], t["f1"], t["auc"], "Modelo original"))
    con.commit()


def get_db():
    """Una conexión por petición, cerrada en teardown."""
    if "db" not in g:
        g.db = conectar()
    return g.db


def cerrar_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()
