"""Crea viñedos, usuarios de prueba y lotes de ejemplo.

Uso:
    python seed.py                 # lee seed.json si existe; si no, seed.example.json
    python seed.py --sin-lotes     # solo viñedos y usuarios
    python seed.py --claves-nuevas # para publicar: contraseñas aleatorias guardadas en credenciales.txt

Es idempotente: si un usuario o viñedo ya existe, actualiza sus datos (y la contraseña) sin duplicarlo.
Los lotes de ejemplo se crean solo en viñedos que aún no tienen lotes.
"""
import json
import os
import secrets
import sys
from datetime import datetime, timedelta

import joblib
import numpy as np
import pandas as pd

import auth
import db
from calidad import Calidad
from config import BASE, DB_PATH

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def cargar_seed():
    ruta = BASE / "seed.json"
    if not ruta.exists():
        ruta = BASE / "seed.example.json"
    print(f"Usando {ruta.name}")
    return json.loads(ruta.read_text(encoding="utf-8"))


def claves_nuevas(s):
    """Reemplaza las contraseñas de prueba por aleatorias y las deja solo en credenciales.txt (no en pantalla)."""
    lineas = ["Contraseñas generadas por seed.py --claves-nuevas. Guárdalas en un gestor y borra este archivo.", ""]
    for u in s["usuarios"]:
        u["clave"] = secrets.token_urlsafe(15)
        lineas.append(f"{u['rol']:<9}  {u['correo']}  {u['clave']}")
    ruta = BASE / "credenciales.txt"
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    print(f"Contraseñas nuevas guardadas en {ruta.name} (solo lectura para tu usuario).")


def main(con_lotes=True, nuevas=False):
    s = cargar_seed()
    if nuevas:
        claves_nuevas(s)
    metrics = json.loads((BASE / "metrics.json").read_text(encoding="utf-8"))
    con = db.conectar(DB_PATH)
    db.migrar(con, metrics["test"])
    t = db.ahora()
    ids_v = {}
    for v in s["vinedos"]:
        con.execute("""INSERT INTO vinedos(nombre, ubicacion, variedad, creado) VALUES(?,?,?,?)
                       ON CONFLICT(nombre) DO UPDATE SET ubicacion=excluded.ubicacion, variedad=excluded.variedad""",
                    (v["nombre"], v.get("ubicacion", ""), v.get("variedad", ""), t))
        ids_v[v["nombre"]] = con.execute("SELECT id FROM vinedos WHERE nombre=?", (v["nombre"],)).fetchone()[0]
    for u in s["usuarios"]:
        if u["rol"] not in ("admin", "encargado"):
            raise SystemExit(f"Rol no válido para {u['correo']}: {u['rol']}")
        if len(u["clave"]) < 12:
            raise SystemExit(f"La contraseña de {u['correo']} debe tener al menos 12 caracteres.")
        correo = auth.normalizar_correo(u["correo"])
        con.execute("""INSERT INTO usuarios(correo, nombre, rol, hash, activo, creado) VALUES(?,?,?,?,1,?)
                       ON CONFLICT(correo) DO UPDATE SET nombre=excluded.nombre, rol=excluded.rol,
                       hash=excluded.hash, activo=1""",
                    (correo, u["nombre"], u["rol"], auth.hashear(u["clave"]), t))
        uid = con.execute("SELECT id FROM usuarios WHERE correo=?", (correo,)).fetchone()[0]
        con.execute("DELETE FROM asignaciones WHERE usuario_id=?", (uid,))
        for nombre_v in u.get("vinedos", []):
            con.execute("INSERT INTO asignaciones VALUES(?, ?)", (uid, ids_v[nombre_v]))
        print(f"  {u['rol']:<9} {correo}")
    con.commit()
    if con_lotes and s.get("lotes_demo_por_vinedo"):
        crear_lotes_demo(con, ids_v, int(s["lotes_demo_por_vinedo"]))
    con.close()
    print("Listo.")


def crear_lotes_demo(con, ids_v, n):
    """Lotes de ejemplo: vinos reales de la base con ±3 % de variación para que no sean copias exactas."""
    b = joblib.load(BASE / "model.joblib")
    df = pd.read_csv(BASE / "data" / "data_wine_limpio.csv")
    cal = Calidad(b["model"], b["features"], b["base_rate"], b["threshold"], df)
    rng = np.random.default_rng(2026)
    decs = {"fixed_acidity": 1, "volatile_acidity": 2, "citric_acid": 2, "residual_sugar": 1, "chlorides": 3,
            "free_sulfur_dioxide": 0, "total_sulfur_dioxide": 0, "density": 4, "pH": 2, "sulphates": 2,
            "alcohol": 1}
    for k, (nombre_v, vid) in enumerate(ids_v.items()):
        if con.execute("SELECT 1 FROM lotes WHERE vinedo_id=? LIMIT 1", (vid,)).fetchone():
            continue
        autor = con.execute("SELECT usuario_id FROM asignaciones WHERE vinedo_id=? LIMIT 1", (vid,)).fetchone()
        variedad = con.execute("SELECT variedad FROM vinedos WHERE id=?", (vid,)).fetchone()[0]
        muestra = df.sample(n, random_state=100 + k)
        for i, (_, fila) in enumerate(muestra.iterrows()):
            datos = {f: round(float(fila[f]) * (1 + rng.normal(0, 0.03)), decs[f]) for f in b["features"]}
            ev = cal.evaluar(datos)
            creado = (datetime.now() - timedelta(days=(n - i) * 6, hours=int(rng.integers(0, 8))))
            con.execute("""INSERT INTO lotes(nombre, variedad, notas, creado, probabilidad, lectura, datos,
                           vinedo_id, creado_por, cata) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (f"Lote {creado.day} {MESES[creado.month - 1]}", variedad, "Lote de ejemplo",
                         creado.isoformat(timespec="seconds"), ev["probabilidad"], ev["nivel"].etiqueta,
                         json.dumps(datos), vid, autor[0] if autor else None,
                         float(fila["quality"]) if i < n // 2 else None))
        print(f"  {n} lotes de ejemplo en {nombre_v}")
    con.commit()


if __name__ == "__main__":
    main(con_lotes="--sin-lotes" not in sys.argv, nuevas="--claves-nuevas" in sys.argv)
