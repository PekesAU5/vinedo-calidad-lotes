"""Servidor Flask. Ejecutar: python app.py  (abre http://localhost:5000)

Roles:
  admin      -> /admin/...  panel general de todos los viñedos
  encargado  -> /campo/...  captura y consulta de sus viñedos asignados
Toda ruta valida sesión y rol en el servidor (auth.requiere_rol) y cada consulta
del encargado se filtra por sus viñedos asignados (auth.vinedos_permitidos).
"""
import json
import logging
import math
import secrets
import shutil
import threading
from datetime import datetime, timedelta

import joblib
import numpy as np
import pandas as pd
from flask import Flask, abort, g, jsonify, make_response, redirect, render_template, request, url_for
from markupsafe import Markup
from werkzeug.middleware.proxy_fix import ProxyFix

import auth
import config
import cuentas
import db
import seguridad
from calidad import LIMITES, NIVELES, VARIABLES, Calidad, validar_datos
from modelo import reentrenar
from perfiles import cargar_o_entrenar as cargar_perfiles

BASE = config.BASE
MIN_LOTES = 5      # lotes con cata mínimos para reentrenar
PESO_PROPIOS = 3   # cada lote propio pesa 3 veces un vino de la base
POR_PAGINA = 20
log = logging.getLogger("vinedo")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
_reentrenando = threading.Lock()

if not (BASE / "model_original.joblib").exists():
    shutil.copy(BASE / "model.joblib", BASE / "model_original.joblib")

DF_REF = pd.read_csv(BASE / "data" / "data_wine_limpio.csv")
_cache_factores = {}


def cargar_modelo():
    global MODEL, FEATURES, THR, BASE_RATE, METRICS, CAL
    b = joblib.load(BASE / "model.joblib")
    MODEL, FEATURES, THR, BASE_RATE = b["model"], b["features"], b["threshold"], b["base_rate"]
    METRICS = json.loads((BASE / "metrics.json").read_text(encoding="utf-8"))
    CAL = Calidad(MODEL, FEATURES, BASE_RATE, THR, DF_REF, METRICS.get("alta_calidad_desde", 7))
    _cache_factores.clear()


cargar_modelo()
# K-means: perfiles químicos de la base (ver perfiles.py). Se guarda en perfiles.joblib.
PERFILES = cargar_perfiles(DF_REF, FEATURES, BASE / "perfiles.joblib", METRICS.get("alta_calidad_desde", 7))


def crear_app():
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config.update(MAX_CONTENT_LENGTH=32 * 1024, JSON_AS_ASCII=False, SESSION_COOKIE_HTTPONLY=True)
    if config.CONFIAR_PROXY:  # solo detrás de un proxy inverso de confianza
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    with db.conectar() as con:
        db.migrar(con, METRICS["test"])
    app.teardown_appcontext(db.cerrar_db)
    app.before_request(auth.cargar_sesion)
    app.before_request(auth.verificar_csrf)
    app.after_request(seguridad.aplicar_encabezados)
    registrar_plantillas(app)
    registrar_rutas(app)
    return app


# ====================================================================== utilidades
def _ahora():
    return datetime.now().isoformat(timespec="seconds")


def nivel_de(p):
    pts = CAL.puntuacion(p)
    return pts, CAL.nivel(pts)


def lote_dict(r):
    pts, niv = nivel_de(r["probabilidad"])
    d = dict(r)
    d["datos"] = json.loads(r["datos"])
    d["puntuacion"], d["nivel"] = pts, niv
    return d


def factores_de(lote):
    clave = lote["id"]  # los lotes no se editan y la caché se vacía al reentrenar
    if clave not in _cache_factores:
        if len(_cache_factores) > 500:
            _cache_factores.clear()
        _cache_factores[clave] = CAL.factores(lote["datos"])
    return _cache_factores[clave]


def rango_prob(clave_nivel):
    """Intervalo [p_min, p_max) de probabilidad que corresponde a un nivel de calidad (para filtrar en SQL)."""
    cortes = {"excelente": (79.5, 101), "buena": (59.5, 79.5), "regular": (39.5, 59.5), "baja": (-1, 39.5)}
    lo, hi = cortes[clave_nivel]
    inv = lambda s: float(np.interp(s, CAL._fp, CAL._xp)) if 0 <= s <= 100 else (-1.0 if s < 0 else 2.0)
    return inv(lo), inv(hi)


def entero(v, defecto=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return defecto


def texto(v, maximo):
    """Texto de usuario: sin caracteres de control y con longitud máxima. El escape lo hace Jinja al mostrarlo."""
    s = "".join(ch for ch in str(v or "") if ch == "\n" or ord(ch) >= 32)
    return s.strip()[:maximo]


def vinedos_de_usuario(con):
    permitidos = auth.vinedos_permitidos()
    filas = con.execute("SELECT * FROM vinedos ORDER BY nombre").fetchall()
    return [dict(v) for v in filas if permitidos is None or v["id"] in permitidos]


def ultimo_lote(con, vinedo_id):
    r = con.execute("SELECT * FROM lotes WHERE vinedo_id=? ORDER BY creado DESC, id DESC LIMIT 1", (vinedo_id,)).fetchone()
    return lote_dict(r) if r else None


def lote_permitido(con, lote_id):
    """Lote visible para el usuario actual, o 404 (no revela si existe en otro viñedo)."""
    r = con.execute(
        """SELECT l.*, v.nombre AS vinedo_nombre, u.nombre AS autor
           FROM lotes l LEFT JOIN vinedos v ON v.id = l.vinedo_id
           LEFT JOIN usuarios u ON u.id = l.creado_por WHERE l.id=?""", (lote_id,)).fetchone()
    if r is None:
        abort(404)
    permitidos = auth.vinedos_permitidos()
    if permitidos is not None and r["vinedo_id"] not in permitidos:
        abort(404)
    return lote_dict(r)


def agregar_factores(lotes):
    """Combina los factores de varios lotes (último de cada viñedo) para el panel general."""
    acum = {}
    for lote in lotes:
        for f in factores_de(lote):
            a = acum.setdefault(f["variable"], {**f, "impactos": [], "valores": [], "vinedos": []})
            a["impactos"].append(f["impacto"])
            a["valores"].append(f["valor"])
            a["vinedos"].append(lote.get("vinedo_nombre") or "")
    salida = []
    for a in acum.values():
        a["valor"] = sum(a["valores"]) / len(a["valores"])
        a["impacto"] = round(sum(a["impactos"]) / len(a["impactos"]))
        a["total"] = sum(a["impactos"])
        a["direccion"] = "bajo" if a["valor"] < a["min_ideal"] else "alto"
        salida.append(a)
    salida.sort(key=lambda d: (-d["impacto"], -len(d["vinedos"])))
    return salida[:4]


# ====================================================================== plantillas
ICONOS = {"log-in", "log-out", "mail", "lock", "eye", "eye-off", "grape", "wine", "plus", "chevron-left",
          "chevron-right", "check", "circle-check", "circle-alert", "triangle-alert", "octagon-alert", "star",
          "history", "chart-column", "layout-dashboard", "map-pin", "user", "refresh-cw", "trash-2", "x", "info",
          "flask-conical", "loader-circle", "clipboard-list", "save", "arrow-right", "arrow-left", "list", "sprout",
          "search", "sliders-horizontal", "pencil", "circle-minus", "users", "user-plus", "user-x",
          "user-check", "circle-user", "key-round", "copy"}
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def icono(nombre, clase=""):
    if nombre not in ICONOS:
        raise ValueError(f"Icono desconocido: {nombre}")
    return Markup(f'<svg class="i {clase}" aria-hidden="true" focusable="false"><use href="#i-{nombre}"></use></svg>')


def medidor(puntos, tam="grande"):
    """Geometría del medidor semicircular (0-100) con 4 tramos de calidad."""
    cx, cy, r = 120, 120, 96

    def punto(v):
        a = math.pi * (1 - v / 100)
        return cx + r * math.cos(a), cy - r * math.sin(a)

    def arco(v0, v1):
        (x0, y0), (x1, y1) = punto(v0), punto(v1)
        return f"M{x0:.2f} {y0:.2f} A{r} {r} 0 0 1 {x1:.2f} {y1:.2f}"

    tramos = [("baja", arco(0, 39.2)), ("regular", arco(40.8, 59.2)),
              ("buena", arco(60.8, 79.2)), ("excelente", arco(80.8, 100))]
    marcas = []
    for v in (0, 40, 60, 80, 100):
        a = math.pi * (1 - v / 100)
        marcas.append({"v": v, "x": cx + (r + 22) * math.cos(a), "y": cy - (r + 22) * math.sin(a) + 4})
    if puntos is None:
        return {"tramos": tramos, "marcas": marcas, "aguja": None, "tam": tam}
    x, y = punto(min(max(puntos, 0), 100))
    return {"tramos": tramos, "marcas": marcas, "aguja": (x, y), "tam": tam}


def fecha(iso, hora=True):
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    s = f"{d.day} {MESES[d.month - 1]} {d.year}"
    return f"{s}, {d:%H:%M}" if hora else s


def num(v, dec=2):
    if v is None:
        return "—"
    return f"{v:,.{dec}f}"


def pct(v, dec=0):
    return f"{v * 100:.{dec}f} %"


def registrar_plantillas(app):
    app.jinja_env.globals.update(icono=icono, medidor=medidor, NIVELES=NIVELES, VARIABLES=VARIABLES, MIN_LOTES=MIN_LOTES,
                               N_PERFILES=PERFILES.k)
    app.jinja_env.filters.update(fecha=fecha, num=num, pct=pct)
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    @app.context_processor
    def ctx():
        return {"usuario": g.get("usuario"), "csrf_token": g.get("csrf")}


# ====================================================================== rutas
def registrar_rutas(app):
    # ---------------- comunes
    @app.get("/")
    def raiz():
        if g.usuario:
            return redirect(auth.destino_por_rol(g.usuario["rol"], g.usuario["debe_cambiar"]))
        return redirect(url_for("login_page"))

    @app.get("/favicon.ico")
    def favicon():
        return "", 204

    @app.get("/login")
    def login_page():
        if g.usuario:
            return redirect(auth.destino_por_rol(g.usuario["rol"], g.usuario["debe_cambiar"]))
        token = auth.nuevo_precsrf()
        resp = make_response(render_template("login.html", precsrf=token,
                                             salio=request.args.get("salio") == "1",
                                             expiro=request.args.get("expiro") == "1"))
        resp.set_cookie(auth.COOKIE_PRECSRF, token, max_age=3600, path="/", httponly=True,
                        secure=config.COOKIE_SECURE, samesite="Strict")
        return resp

    @app.post("/api/login")
    def api_login():
        if not auth.precsrf_valido():
            return jsonify(error="La página de inicio de sesión caducó. Recárgala e intenta de nuevo."), 403
        body = request.get_json(silent=True) or {}
        correo = auth.normalizar_correo(body.get("correo"))
        clave = str(body.get("clave") or "")[:256]
        if not correo or not clave:
            return jsonify(error="Escribe tu correo y tu contraseña."), 400
        con = db.get_db()
        ip = auth.ip_cliente()
        if auth.bloqueado(con, correo, ip):
            log.warning("Login bloqueado por límite de intentos: ip=%s", ip)
            return jsonify(error=f"Por seguridad pausamos el acceso con este correo durante "
                                 f"{config.LOGIN_VENTANA_MIN} minutos. Intenta después o pide ayuda "
                                 f"a quien administra el sistema."), 429
        u = auth.autenticar(con, correo, clave)
        if u is None:
            auth.registrar_fallo(con, correo, ip)
            log.warning("Login fallido: ip=%s", ip)
            return jsonify(error="El correo o la contraseña no coinciden. Revisa ambos e intenta de nuevo."), 401
        auth.limpiar_fallos(con, correo)
        auth.cerrar_sesion(con, request.cookies.get(auth.COOKIE_SESION))  # rota: nunca reutilizar una sesión previa
        token = auth.crear_sesion(con, u["id"])
        log.info("Login correcto: usuario=%s rol=%s ip=%s", u["id"], u["rol"], ip)
        resp = jsonify(destino=auth.destino_por_rol(u["rol"], bool(u["debe_cambiar"])))
        auth.poner_cookie_sesion(resp, token)
        return resp

    @app.post("/salir")
    def salir():
        auth.cerrar_sesion(db.get_db(), request.cookies.get(auth.COOKIE_SESION))
        resp = redirect(url_for("login_page", salio=1))
        auth.borrar_cookie_sesion(resp)
        return resp

    # ---------------- administrador
    @app.get("/admin")
    @auth.requiere_rol("admin")
    def admin_inicio():
        con = db.get_db()
        vinedos = [dict(v) for v in con.execute("SELECT * FROM vinedos ORDER BY nombre")]
        ultimos = []
        for v in vinedos:
            v["ultimo"] = ultimo_lote(con, v["id"])
            if v["ultimo"]:
                v["ultimo"]["vinedo_nombre"] = v["nombre"]
                ultimos.append(v["ultimo"])
        promedio = round(sum(l["puntuacion"] for l in ultimos) / len(ultimos)) if ultimos else None
        hace30 = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        recientes = [lote_dict(r) for r in con.execute(
            "SELECT probabilidad, datos, id FROM lotes WHERE creado>=?", (hace30,))]
        kpis = {
            "lotes_30": len(recientes),
            "buenos_30": (sum(1 for l in recientes if l["puntuacion"] >= 60) / len(recientes)) if recientes else None,
            "sin_cata": con.execute("SELECT COUNT(*) FROM lotes WHERE cata IS NULL").fetchone()[0],
            "vinedos": len(vinedos),
            "total": con.execute("SELECT COUNT(*) FROM lotes").fetchone()[0],
        }
        if len(vinedos) == 1:
            vinedos[0]["encargados"] = [r[0] for r in con.execute(
                """SELECT u.nombre FROM asignaciones a JOIN usuarios u ON u.id=a.usuario_id
                   WHERE a.vinedo_id=? AND u.activo=1 ORDER BY u.nombre""", (vinedos[0]["id"],))]
        tabla = [lote_dict(r) for r in con.execute(
            """SELECT l.*, v.nombre AS vinedo_nombre FROM lotes l LEFT JOIN vinedos v ON v.id=l.vinedo_id
               ORDER BY l.creado DESC, l.id DESC LIMIT 6""")]
        vinedos.sort(key=lambda v: -(v["ultimo"]["puntuacion"] if v["ultimo"] else -1))
        return render_template("admin_inicio.html", vinedos=vinedos, promedio=promedio,
                               nivel=CAL.nivel(promedio) if promedio is not None else None,
                               factores=agregar_factores(ultimos), n_con_lotes=len(ultimos),
                               kpis=kpis, tabla=tabla, seccion="inicio")

    @app.get("/admin/vinedos/<int:vinedo_id>")
    @auth.requiere_rol("admin")
    def admin_vinedo(vinedo_id):
        con = db.get_db()
        v = con.execute("SELECT * FROM vinedos WHERE id=?", (vinedo_id,)).fetchone()
        if v is None:
            abort(404)
        v = dict(v)
        encargados = [r["nombre"] for r in con.execute(
            """SELECT u.nombre FROM asignaciones a JOIN usuarios u ON u.id=a.usuario_id
               WHERE a.vinedo_id=? AND u.activo=1 ORDER BY u.nombre""", (vinedo_id,))]
        lotes = [lote_dict(r) for r in con.execute(
            "SELECT * FROM lotes WHERE vinedo_id=? ORDER BY creado DESC, id DESC LIMIT 100", (vinedo_id,))]
        tab = "historial" if request.args.get("tab") == "historial" else "resumen"
        ultimo = lotes[0] if lotes else None
        return render_template("admin_vinedo.html", v=v, encargados=encargados, lotes=lotes, tab=tab,
                               ultimo=ultimo, factores=factores_de(ultimo) if ultimo else [],
                               tendencia=list(reversed([l["puntuacion"] for l in lotes[:12]])),
                               guardado=request.args.get("guardado") == "1", seccion="inicio")

    @app.get("/admin/lotes")
    @auth.requiere_rol("admin")
    def admin_lotes():
        con = db.get_db()
        q = texto(request.args.get("q"), 80)
        f_vinedo = entero(request.args.get("vinedo"))
        f_nivel = request.args.get("calidad") if request.args.get("calidad") in {n[1] for n in NIVELES} else None
        pagina = max(1, entero(request.args.get("pagina"), 1))
        where, params = [], []
        if q:
            where.append("(l.nombre LIKE ? ESCAPE '\\' OR l.variedad LIKE ? ESCAPE '\\' OR v.nombre LIKE ? ESCAPE '\\')")
            patron = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [patron] * 3
        if f_vinedo is not None:
            if f_vinedo == 0:
                where.append("l.vinedo_id IS NULL")
            else:
                where.append("l.vinedo_id = ?")
                params.append(f_vinedo)
        if f_nivel:
            lo, hi = rango_prob(f_nivel)
            where.append("l.probabilidad >= ? AND l.probabilidad < ?")
            params += [lo, hi]
        sql_where = (" WHERE " + " AND ".join(where)) if where else ""
        base_sql = " FROM lotes l LEFT JOIN vinedos v ON v.id = l.vinedo_id" + sql_where
        total = con.execute("SELECT COUNT(*)" + base_sql, params).fetchone()[0]
        paginas = max(1, math.ceil(total / POR_PAGINA))
        pagina = min(pagina, paginas)
        filas = [lote_dict(r) for r in con.execute(
            "SELECT l.*, v.nombre AS vinedo_nombre" + base_sql + " ORDER BY l.creado DESC, l.id DESC LIMIT ? OFFSET ?",
            params + [POR_PAGINA, (pagina - 1) * POR_PAGINA])]
        vinedos = [dict(r) for r in con.execute("SELECT id, nombre FROM vinedos ORDER BY nombre")]
        hay_sin_vinedo = con.execute("SELECT 1 FROM lotes WHERE vinedo_id IS NULL LIMIT 1").fetchone() is not None
        filtros = {"q": q, "vinedo": f_vinedo, "calidad": f_nivel}
        return render_template("admin_lotes.html", filas=filas, total=total, pagina=pagina, paginas=paginas,
                               vinedos=vinedos, hay_sin_vinedo=hay_sin_vinedo, filtros=filtros,
                               eliminado=request.args.get("eliminado") == "1", seccion="lotes")

    @app.get("/admin/lotes/<int:lote_id>")
    @auth.requiere_rol("admin")
    def admin_lote(lote_id):
        lote = lote_permitido(db.get_db(), lote_id)
        return render_template("lote.html", lote=lote, factores=factores_de(lote), perfil=PERFILES.asignar(lote["datos"]), rol="admin", seccion="lotes",
                               corte=METRICS["alta_calidad_desde"])

    @app.get("/admin/modelo")
    @auth.requiere_rol("admin")
    def admin_modelo():
        con = db.get_db()
        cal = con.execute("SELECT COUNT(*) FROM lotes WHERE cata IS NOT NULL").fetchone()[0]
        nuevos = con.execute("SELECT COUNT(*) FROM lotes WHERE cata IS NOT NULL AND entrenado=0").fetchone()[0]
        versiones = [dict(r) for r in con.execute("SELECT * FROM modelos ORDER BY version DESC")]
        return render_template("admin_modelo.html", m=METRICS, versiones=versiones, calificados=cal,
                               nuevos=nuevos, minimo=MIN_LOTES, peso=PESO_PROPIOS, seccion="modelo",
                               perfiles=PERFILES)

    # ---------------- cuentas (administrador)
    def _usuario_o_404(con, usuario_id):
        u = con.execute("SELECT id, correo, nombre, rol, activo, creado, debe_cambiar FROM usuarios WHERE id=?",
                        (usuario_id,)).fetchone()
        if u is None:
            abort(404)
        u = dict(u)
        u["vinedos"] = [r[0] for r in con.execute(
            """SELECT v.nombre FROM asignaciones a JOIN vinedos v ON v.id=a.vinedo_id
               WHERE a.usuario_id=? ORDER BY v.nombre""", (usuario_id,))]
        return u

    @app.get("/admin/usuarios")
    @auth.requiere_rol("admin")
    def admin_usuarios():
        con = db.get_db()
        q = texto(request.args.get("q"), 80)
        sql = "SELECT id FROM usuarios"
        params = []
        if q:
            patron = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            sql += " WHERE nombre LIKE ? ESCAPE '\\' OR correo LIKE ? ESCAPE '\\'"
            params = [patron, patron]
        sql += " ORDER BY activo DESC, rol, nombre"
        usuarios = [_usuario_o_404(con, r[0]) for r in con.execute(sql, params)]
        return render_template("admin_usuarios.html", usuarios=usuarios, q=q, roles=cuentas.ROLES,
                               seccion="usuarios")

    @app.get("/admin/usuarios/nuevo")
    @auth.requiere_rol("admin")
    def admin_usuario_nuevo():
        vinedos = [dict(r) for r in db.get_db().execute("SELECT id, nombre FROM vinedos ORDER BY nombre")]
        return render_template("admin_usuario_nuevo.html", u=None, vinedos=vinedos, roles=cuentas.ROLES,
                               seccion="usuarios")

    @app.get("/admin/usuarios/<int:usuario_id>/editar")
    @auth.requiere_rol("admin")
    def admin_usuario_editar(usuario_id):
        con = db.get_db()
        u = _usuario_o_404(con, usuario_id)
        u["vinedo_id"] = next(iter(r[0] for r in con.execute(
            "SELECT vinedo_id FROM asignaciones WHERE usuario_id=? ORDER BY vinedo_id", (usuario_id,))), None)
        vinedos = [dict(r) for r in con.execute("SELECT id, nombre FROM vinedos ORDER BY nombre")]
        return render_template("admin_usuario_nuevo.html", u=u, vinedos=vinedos, roles=cuentas.ROLES,
                               propio=u["id"] == g.usuario["id"], seccion="usuarios")

    @app.put("/api/usuarios/<int:usuario_id>")
    @auth.requiere_rol("admin")
    def api_editar_usuario(usuario_id):
        con = db.get_db()
        _usuario_o_404(con, usuario_id)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="No recibimos los datos de la cuenta. Intenta de nuevo."), 400
        try:
            cuentas.editar_usuario(con, usuario_id, body.get("nombre"), body.get("correo"), body.get("rol"),
                                   entero(body.get("vinedo_id")), propio=usuario_id == g.usuario["id"])
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        log.info("Cuenta editada: usuario=%s por admin=%s", usuario_id, g.usuario["id"])
        return jsonify(url=url_for("admin_usuario", usuario_id=usuario_id, guardado=1))

    @app.get("/admin/usuarios/<int:usuario_id>")
    @auth.requiere_rol("admin")
    def admin_usuario(usuario_id):
        con = db.get_db()
        u = _usuario_o_404(con, usuario_id)
        return render_template("admin_usuario.html", u=u, roles=cuentas.ROLES, propio=u["id"] == g.usuario["id"],
                               unico_admin=u["rol"] == "admin" and u["activo"] and cuentas.admins_activos(con) <= 1,
                               guardado=request.args.get("guardado") == "1", seccion="usuarios")

    def _error_validacion(e):
        return jsonify(error=str(e), campo=e.campo), 400

    @app.post("/api/usuarios")
    @auth.requiere_rol("admin")
    def api_crear_usuario():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="No recibimos los datos de la cuenta. Intenta de nuevo."), 400
        try:
            uid, clave = cuentas.crear_usuario(db.get_db(), body.get("nombre"), body.get("correo"),
                                               body.get("rol"), entero(body.get("vinedo_id")))
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        log.info("Cuenta creada: usuario=%s por admin=%s", uid, g.usuario["id"])
        return jsonify(id=uid, clave=clave, url=url_for("admin_usuario", usuario_id=uid)), 201

    @app.post("/api/usuarios/<int:usuario_id>/clave")
    @auth.requiere_rol("admin")
    def api_restablecer_clave(usuario_id):
        con = db.get_db()
        _usuario_o_404(con, usuario_id)
        if usuario_id == g.usuario["id"]:
            return jsonify(error="Para tu propia cuenta usa Mi cuenta."), 400
        clave = cuentas.restablecer_clave(con, usuario_id)
        log.info("Contraseña restablecida: usuario=%s por admin=%s", usuario_id, g.usuario["id"])
        return jsonify(clave=clave)

    @app.post("/api/usuarios/<int:usuario_id>/estado")
    @auth.requiere_rol("admin")
    def api_estado_usuario(usuario_id):
        con = db.get_db()
        _usuario_o_404(con, usuario_id)
        activo = (request.get_json(silent=True) or {}).get("activo")
        if not isinstance(activo, bool):
            return jsonify(error="No recibimos el estado de la cuenta. Intenta de nuevo."), 400
        if usuario_id == g.usuario["id"]:
            return jsonify(error="No puedes desactivar tu propia cuenta."), 400
        try:
            cuentas.fijar_activo(con, usuario_id, activo)
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        log.info("Cuenta %s: usuario=%s por admin=%s", "activada" if activo else "desactivada", usuario_id,
                 g.usuario["id"])
        return jsonify(activo=activo)

    # ---------------- Mi cuenta (ambos roles)
    @app.get("/cuenta")
    @auth.requiere_rol("admin", "encargado")
    def cuenta():
        return render_template("cuenta.html", roles=cuentas.ROLES, min_clave=cuentas.MIN_CLAVE,
                               seccion="cuenta")

    @app.post("/api/cuenta/clave")
    @auth.requiere_rol("admin", "encargado")
    def api_cuenta_clave():
        body = request.get_json(silent=True) or {}
        actual = str(body.get("actual") or "")[:cuentas.MAX_CLAVE]
        nueva = str(body.get("nueva") or "")
        con = db.get_db()
        clave_limite = "cuenta:" + str(g.usuario["id"])
        if auth.bloqueado(con, clave_limite, auth.ip_cliente()):
            return jsonify(error=f"Por seguridad pausamos los cambios de contraseña durante "
                                 f"{config.LOGIN_VENTANA_MIN} minutos. Intenta después."), 429
        h = con.execute("SELECT hash FROM usuarios WHERE id=?", (g.usuario["id"],)).fetchone()[0]
        if not auth.verificar(h, actual):
            auth.registrar_fallo(con, clave_limite, auth.ip_cliente())
            return jsonify(error="La contraseña actual no coincide. Revísala e intenta de nuevo.", campo="actual"), 400
        try:
            cuentas.cambiar_clave(con, g.usuario["id"], nueva, g.usuario["correo"],
                                  token_actual=request.cookies.get(auth.COOKIE_SESION))
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        auth.limpiar_fallos(con, clave_limite)
        log.info("Contraseña cambiada: usuario=%s", g.usuario["id"])
        return jsonify(destino=auth.destino_por_rol(g.usuario["rol"]))

    # ---------------- viñedos (administrador)
    @app.get("/admin/vinedos/nuevo")
    @auth.requiere_rol("admin")
    def admin_vinedo_nuevo():
        return render_template("admin_vinedo_form.html", v=None, seccion="inicio")

    @app.get("/admin/vinedos/<int:vinedo_id>/editar")
    @auth.requiere_rol("admin")
    def admin_vinedo_editar(vinedo_id):
        v = db.get_db().execute("SELECT * FROM vinedos WHERE id=?", (vinedo_id,)).fetchone()
        if v is None:
            abort(404)
        return render_template("admin_vinedo_form.html", v=dict(v), seccion="inicio")

    def _datos_vinedo(con, body, vinedo_id=None):
        nombre = texto(body.get("nombre"), 80)
        if not nombre:
            raise cuentas.ErrorValidacion("Escribe el nombre del viñedo.", "nombre")
        otro = con.execute("SELECT id FROM vinedos WHERE nombre=? COLLATE NOCASE", (nombre,)).fetchone()
        if otro and otro[0] != vinedo_id:
            raise cuentas.ErrorValidacion("Ya hay un viñedo con ese nombre. Usa otro.", "nombre")
        return nombre, texto(body.get("ubicacion"), 120), texto(body.get("variedad"), 80)

    @app.post("/api/vinedos")
    @auth.requiere_rol("admin")
    def api_crear_vinedo():
        con = db.get_db()
        try:
            nombre, ubicacion, variedad = _datos_vinedo(con, request.get_json(silent=True) or {})
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        cur = con.execute("INSERT INTO vinedos(nombre, ubicacion, variedad, creado) VALUES(?,?,?,?)",
                          (nombre, ubicacion, variedad, _ahora()))
        con.commit()
        return jsonify(url=url_for("admin_vinedo", vinedo_id=cur.lastrowid, guardado=1)), 201

    @app.put("/api/vinedos/<int:vinedo_id>")
    @auth.requiere_rol("admin")
    def api_editar_vinedo(vinedo_id):
        con = db.get_db()
        if con.execute("SELECT 1 FROM vinedos WHERE id=?", (vinedo_id,)).fetchone() is None:
            return jsonify(error="Ese viñedo ya no existe. Recarga la página."), 404
        try:
            nombre, ubicacion, variedad = _datos_vinedo(con, request.get_json(silent=True) or {}, vinedo_id)
        except cuentas.ErrorValidacion as e:
            return _error_validacion(e)
        con.execute("UPDATE vinedos SET nombre=?, ubicacion=?, variedad=? WHERE id=?",
                    (nombre, ubicacion, variedad, vinedo_id))
        con.commit()
        return jsonify(url=url_for("admin_vinedo", vinedo_id=vinedo_id, guardado=1))

    # ---------------- encargado de viñedo
    @app.get("/campo")
    @auth.requiere_rol("encargado")
    def campo_inicio():
        con = db.get_db()
        vinedos = vinedos_de_usuario(con)
        if not vinedos:
            return render_template("campo_inicio.html", vinedos=[], actual=None)
        elegido = entero(request.args.get("v"), vinedos[0]["id"])
        actual = next((v for v in vinedos if v["id"] == elegido), None)
        if actual is None:
            abort(404)
        ultimo = ultimo_lote(con, actual["id"])
        lotes = [lote_dict(r) for r in con.execute(
            "SELECT * FROM lotes WHERE vinedo_id=? ORDER BY creado DESC, id DESC LIMIT 5", (actual["id"],))]
        return render_template("campo_inicio.html", vinedos=vinedos, actual=actual, ultimo=ultimo, lotes=lotes,
                               factores=factores_de(ultimo)[:3] if ultimo else [])

    @app.get("/campo/nuevo")
    @auth.requiere_rol("encargado")
    def campo_nuevo():
        con = db.get_db()
        vinedos = vinedos_de_usuario(con)
        if not vinedos:
            return redirect(url_for("campo_inicio"))
        elegido = entero(request.args.get("v"), vinedos[0]["id"])
        actual = next((v for v in vinedos if v["id"] == elegido), None)
        if actual is None:
            abort(404)
        previos = {}
        for v in vinedos:
            u = ultimo_lote(con, v["id"])
            if u:
                previos[str(v["id"])] = {"datos": u["datos"], "creado": fecha(u["creado"], hora=False)}
        return render_template("campo_nuevo.html", vinedos=vinedos, actual=actual, features=FEATURES,
                               previos=previos, limites=LIMITES, sugerido=f"Lote {fecha(_ahora(), hora=False)}")

    @app.get("/campo/lotes/<int:lote_id>")
    @auth.requiere_rol("encargado")
    def campo_lote(lote_id):
        lote = lote_permitido(db.get_db(), lote_id)
        return render_template("lote.html", lote=lote, factores=factores_de(lote), perfil=PERFILES.asignar(lote["datos"]), rol="encargado",
                               nuevo=request.args.get("nuevo") == "1", corte=METRICS["alta_calidad_desde"])

    # ---------------- API
    @app.post("/api/lotes")
    @auth.requiere_rol("encargado")
    def api_crear_lote():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="No recibimos los datos del lote. Intenta guardar de nuevo."), 400
        con = db.get_db()
        vinedo_id = entero(body.get("vinedo_id"))
        if vinedo_id is None or not auth.puede_ver_vinedo(vinedo_id):
            return jsonify(error="Elige uno de tus viñedos asignados."), 403
        v = con.execute("SELECT * FROM vinedos WHERE id=?", (vinedo_id,)).fetchone()
        if v is None:
            return jsonify(error="Elige uno de tus viñedos asignados."), 403
        nombre = texto(body.get("nombre"), 80)
        if not nombre:
            return jsonify(error="Escribe un nombre para el lote.", campo="nombre"), 400
        datos, errores = validar_datos(body.get("datos"), FEATURES)
        if errores:
            return jsonify(error=errores[0], errores=errores), 400
        ev = CAL.evaluar(datos)
        cur = con.execute(
            """INSERT INTO lotes(nombre, variedad, notas, creado, probabilidad, lectura, datos, vinedo_id, creado_por)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (nombre, v["variedad"], texto(body.get("notas"), 300), _ahora(), ev["probabilidad"],
             ev["nivel"].etiqueta, json.dumps(datos), vinedo_id, g.usuario["id"]))
        con.commit()
        return jsonify(id=cur.lastrowid, puntuacion=ev["puntuacion"], nivel=ev["nivel"].etiqueta,
                       url=url_for("campo_lote", lote_id=cur.lastrowid, nuevo=1)), 201

    @app.put("/api/lotes/<int:lote_id>/cata")
    @auth.requiere_rol("admin")
    def api_cata(lote_id):
        v = (request.get_json(silent=True) or {}).get("cata")
        try:
            v = None if v in (None, "") else float(str(v).replace(",", "."))
        except (TypeError, ValueError):
            return jsonify(error="Escribe la calificación como número de 0 a 10."), 400
        if v is not None and (not math.isfinite(v) or not 0 <= v <= 10):
            return jsonify(error="Escribe una calificación de 0 a 10."), 400
        con = db.get_db()
        cur = con.execute("UPDATE lotes SET cata=?, entrenado=0 WHERE id=?", (v, lote_id))
        con.commit()
        if cur.rowcount == 0:
            return jsonify(error="Ese lote ya no existe. Recarga la lista."), 404
        return jsonify(cata=v)

    @app.delete("/api/lotes/<int:lote_id>")
    @auth.requiere_rol("admin")
    def api_borrar(lote_id):
        con = db.get_db()
        cur = con.execute("DELETE FROM lotes WHERE id=?", (lote_id,))
        con.commit()
        if cur.rowcount == 0:
            return jsonify(error="Ese lote ya no existe. Recarga la lista."), 404
        return "", 204

    @app.post("/api/reentrenar")
    @auth.requiere_rol("admin")
    def api_reentrenar():
        if not _reentrenando.acquire(blocking=False):
            return jsonify(error="Ya hay un reentrenamiento en curso. Espera a que termine."), 409
        try:
            return _reentrenar()
        finally:
            _reentrenando.release()

    def _reentrenar():
        global METRICS
        con = db.get_db()
        rows = con.execute("SELECT * FROM lotes WHERE cata IS NOT NULL").fetchall()
        if len(rows) < MIN_LOTES:
            return jsonify(error=f"Califica al menos {MIN_LOTES} lotes en cata para reentrenar."), 400
        propios = [{"datos": json.loads(r["datos"]), "cata": r["cata"], "entrenado": r["entrenado"], "id": r["id"]}
                   for r in rows]
        corte = METRICS["alta_calidad_desde"]
        if len({p["cata"] >= corte for p in propios}) < 2:
            return jsonify(error=f"Hace falta al menos un lote con cata de {corte} o más y otro con menos "
                                 f"para que el modelo aprenda la diferencia."), 400
        nuevos = [p for p in propios if not p["entrenado"]]
        previo = None
        if nuevos:
            X = pd.DataFrame([p["datos"] for p in nuevos], columns=FEATURES)
            pred = MODEL.predict_proba(X)[:, 1] >= THR
            real = [p["cata"] >= corte for p in nuevos]
            previo = {"n": len(nuevos), "aciertos": int(sum(a == b for a, b in zip(pred, real)))}
        final, feats, nuevo = reentrenar(METRICS, DF_REF, propios, THR, PESO_PROPIOS)
        f1_ant, f1_new = METRICS["test"]["f1"], nuevo["test"]["f1"]
        if f1_new < f1_ant - 0.03:  # protección: no publicar un modelo claramente peor
            return jsonify(aceptado=False, f1_anterior=f1_ant, f1_nuevo=f1_new, previo=previo)
        shutil.copy(BASE / "model.joblib", BASE / "model_anterior.joblib")
        joblib.dump({"model": final, "features": feats, "threshold": THR, "base_rate": BASE_RATE},
                    BASE / "model.joblib", compress=9)
        ver = con.execute("SELECT MAX(version) FROM modelos").fetchone()[0] + 1
        METRICS = {**METRICS, **nuevo, "version_modelo": ver}
        (BASE / "metrics.json").write_text(json.dumps(METRICS, indent=2, ensure_ascii=False), encoding="utf-8")
        t = nuevo["test"]
        con.execute("INSERT INTO modelos VALUES(?,?,?,?,?,?,?,?,?)",
                    (ver, _ahora(), len(propios), t["accuracy"], t["precision"], t["recall"], t["f1"], t["auc"],
                     "Reentrenado con lotes propios"))
        con.execute("UPDATE lotes SET entrenado=1 WHERE cata IS NOT NULL")
        con.commit()
        cargar_modelo()
        return jsonify(aceptado=True, version=ver, lotes=len(propios), f1_anterior=f1_ant, f1_nuevo=f1_new,
                       previo=previo)

    # ---------------- errores
    @app.errorhandler(403)
    def e403(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="Esta acción no está disponible para tu cuenta."), 403
        return render_template("error.html", codigo=403), 403

    @app.errorhandler(404)
    def e404(_e):
        if request.path.startswith("/api/"):
            return jsonify(error="No encontramos lo que buscas."), 404
        return render_template("error.html", codigo=404), 404

    @app.errorhandler(413)
    def e413(_e):
        return jsonify(error="La petición es demasiado grande. Revisa los datos e intenta de nuevo."), 413

    @app.errorhandler(500)
    def e500(e):
        ref = secrets.token_hex(4)
        log.exception("Error %s en %s", ref, request.path, exc_info=getattr(e, "original_exception", e))
        if request.path.startswith("/api/"):
            return jsonify(error="Algo falló de nuestro lado. Intenta de nuevo en un momento.", ref=ref), 500
        return render_template("error.html", codigo=500, ref=ref), 500


app = crear_app()

if __name__ == "__main__":
    print(f"Abre http://localhost:{config.PORT}")
    app.run(host=config.HOST, port=config.PORT, debug=False)
