"""Tareas de administración desde la consola (por ejemplo, la consola Bash de PythonAnywhere).

Uso:
    python gestion.py usuarios                      # lista las cuentas
    python gestion.py clave CORREO                  # pide una contraseña nueva para esa cuenta
    python gestion.py un-vinedo [--nombre NOMBRE]   # deja un solo viñedo con todos los lotes
    python gestion.py recalcular                    # tras python train.py: recalifica los lotes guardados

Las contraseñas se escriben con getpass (no se ven en pantalla ni quedan en el historial).
"""
import argparse
import getpass
import json
import sys

import auth
import cuentas
import db
from config import BASE, DB_PATH


def _conectar():
    con = db.conectar(DB_PATH)
    metrics = json.loads((BASE / "metrics.json").read_text(encoding="utf-8"))
    db.migrar(con, metrics["test"])
    return con


def cmd_usuarios(_args):
    con = _conectar()
    filas = con.execute("""SELECT u.correo, u.nombre, u.rol, u.activo, u.debe_cambiar,
                                  GROUP_CONCAT(v.nombre, ', ') AS vinedos
                           FROM usuarios u LEFT JOIN asignaciones a ON a.usuario_id=u.id
                           LEFT JOIN vinedos v ON v.id=a.vinedo_id
                           GROUP BY u.id ORDER BY u.rol, u.nombre""").fetchall()
    if not filas:
        print("No hay cuentas. Crea la primera con: python seed.py --claves-nuevas")
    for r in filas:
        estado = "desactivada" if not r["activo"] else ("contraseña temporal" if r["debe_cambiar"] else "activa")
        donde = "todos los viñedos" if r["rol"] == "admin" else (r["vinedos"] or "sin viñedo")
        print(f"{r['rol']:<9}  {r['correo']:<32}  {r['nombre']}  ({estado}; {donde})")
    con.close()


def cmd_clave(args):
    con = _conectar()
    correo = auth.normalizar_correo(args.correo)
    u = con.execute("SELECT id, nombre FROM usuarios WHERE correo=?", (correo,)).fetchone()
    if u is None:
        sys.exit(f"No hay ninguna cuenta con el correo {correo}. Revisa la lista con: python gestion.py usuarios")
    print(f"Contraseña nueva para {u['nombre']} ({correo}). Al menos {cuentas.MIN_CLAVE} caracteres; no se mostrará.")
    nueva = getpass.getpass("Contraseña nueva: ")
    if getpass.getpass("Repítela: ") != nueva:
        sys.exit("Las dos contraseñas no coinciden. No cambiamos nada; vuelve a intentarlo.")
    try:
        cuentas.validar_clave(nueva, correo)
    except cuentas.ErrorValidacion as e:
        sys.exit(f"{e} No cambiamos nada.")
    con.execute("UPDATE usuarios SET hash=?, debe_cambiar=0, activo=1 WHERE id=?", (auth.hashear(nueva), u["id"]))
    con.execute("DELETE FROM sesiones WHERE usuario_id=?", (u["id"],))
    auth.limpiar_fallos(con, correo)
    con.commit()
    con.close()
    print("Listo: la cuenta ya puede entrar con la contraseña nueva. Sus sesiones anteriores se cerraron.")


def cmd_un_vinedo(args):
    con = _conectar()
    nombre = cuentas.limpiar(args.nombre, 80)
    if not nombre:
        sys.exit("Escribe un nombre para el viñedo con --nombre.")
    vinedos = con.execute("""SELECT v.id, v.nombre, COUNT(l.id) AS n FROM vinedos v
                             LEFT JOIN lotes l ON l.vinedo_id=v.id
                             GROUP BY v.id ORDER BY n DESC, v.id""").fetchall()
    if not vinedos:
        con.execute("INSERT INTO vinedos(nombre, creado) VALUES(?, ?)", (nombre, db.ahora()))
        con.commit()
        print(f"No había viñedos; creamos «{nombre}».")
        return
    queda = vinedos[0]
    otros = [v for v in vinedos[1:]]
    print(f"Se quedará un solo viñedo, llamado «{nombre}».")
    print(f"  Se conserva: {queda['nombre']} ({queda['n']} lotes)")
    for v in otros:
        print(f"  Se une a él: {v['nombre']} ({v['n']} lotes pasan al viñedo que se conserva)")
    print("  Se borran la ubicación y la variedad (podrás escribirlas en Editar viñedo).")
    print("  Los encargados quedan asignados a este viñedo. No se borra ningún lote ni ninguna cuenta.")
    if not args.si and input("¿Continuar? Escribe si: ").strip().lower() not in ("si", "sí"):
        sys.exit("Cancelado. No cambiamos nada.")
    with con:
        ids_otros = [v["id"] for v in otros]
        for vid in ids_otros:
            con.execute("UPDATE lotes SET vinedo_id=? WHERE vinedo_id=?", (queda["id"], vid))
        con.execute("UPDATE lotes SET vinedo_id=? WHERE vinedo_id IS NULL", (queda["id"],))
        con.execute("UPDATE lotes SET variedad='' WHERE vinedo_id=?", (queda["id"],))
        encargados = [r[0] for r in con.execute("SELECT id FROM usuarios WHERE rol='encargado'")]
        con.execute("DELETE FROM asignaciones")
        for uid in encargados:
            con.execute("INSERT INTO asignaciones VALUES(?, ?)", (uid, queda["id"]))
        for vid in ids_otros:
            con.execute("DELETE FROM vinedos WHERE id=?", (vid,))
        con.execute("UPDATE vinedos SET nombre=?, ubicacion='', variedad='' WHERE id=?", (nombre, queda["id"]))
    total = con.execute("SELECT COUNT(*) FROM lotes WHERE vinedo_id=?", (queda["id"],)).fetchone()[0]
    con.close()
    print(f"Listo: «{nombre}» tiene {total} lotes y {len(encargados)} "
          f"{'encargado' if len(encargados) == 1 else 'encargados'}. Recarga la app web.")


def cmd_recalcular(_args):
    """Vuelve a calificar los lotes guardados con el model.joblib actual (por ejemplo, tras cambiar de algoritmo)."""
    import shutil

    import joblib
    import pandas as pd

    from calidad import Calidad
    b = joblib.load(BASE / "model.joblib")
    m = json.loads((BASE / "metrics.json").read_text(encoding="utf-8"))
    df = pd.read_csv(BASE / "data" / "data_wine_limpio.csv")
    cal = Calidad(b["model"], b["features"], b["base_rate"], b["threshold"], df, m.get("alta_calidad_desde", 7))
    con = _conectar()
    filas = con.execute("SELECT id, datos FROM lotes").fetchall()
    with con:
        for r in filas:
            ev = cal.evaluar(json.loads(r["datos"]))
            con.execute("UPDATE lotes SET probabilidad=?, lectura=? WHERE id=?",
                        (ev["probabilidad"], ev["nivel"].etiqueta, r["id"]))
        t = m["test"]
        con.execute("""UPDATE modelos SET accuracy=?, precision=?, recall=?, f1=?, auc=?, nota=?
                       WHERE version=1""",
                    (t["accuracy"], t["precision"], t["recall"], t["f1"], t["auc"], f"Modelo original ({m['algoritmo']})"))
    con.close()
    shutil.copy(BASE / "model.joblib", BASE / "model_original.joblib")
    print(f"Listo: {len(filas)} lotes recalificados con {m['algoritmo']}. Recarga la app web.")


def main(argv=None):
    p = argparse.ArgumentParser(description="Tareas de administración del evaluador de calidad.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("usuarios", help="Lista las cuentas.").set_defaults(f=cmd_usuarios)
    c = sub.add_parser("clave", help="Pone una contraseña nueva a una cuenta.")
    c.add_argument("correo")
    c.set_defaults(f=cmd_clave)
    u = sub.add_parser("un-vinedo", help="Deja un solo viñedo con todos los lotes.")
    u.add_argument("--nombre", default="Viñedo principal")
    u.add_argument("--si", action="store_true", help="No pedir confirmación.")
    u.set_defaults(f=cmd_un_vinedo)
    sub.add_parser("recalcular", help="Recalifica los lotes guardados con el modelo actual.").set_defaults(
        f=cmd_recalcular)
    args = p.parse_args(argv)
    args.f(args)


if __name__ == "__main__":
    main()
