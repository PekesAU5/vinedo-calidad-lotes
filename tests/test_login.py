"""Login, sesión, CSRF, límite de intentos y encabezados de seguridad."""
from datetime import datetime, timedelta

import pytest

import auth
import config
import db
from conftest import ADMIN, CLAVE, ENC1, Navegador

MSG_NO_COINCIDE = "El correo o la contraseña no coinciden. Revisa ambos e intenta de nuevo."


def set_cookie_de(resp, nombre):
    return next(h for h in resp.headers.getlist("Set-Cookie") if h.startswith(nombre + "="))


# ---------- Inicio de sesión correcto ----------
def test_admin_entra_y_va_a_su_panel(datos, nav):
    r = nav.login(ADMIN)
    assert r.status_code == 200
    assert r.get_json()["destino"] == "/admin"


def test_encargado_entra_y_va_a_campo(datos, nav):
    r = nav.login(ENC1)
    assert r.status_code == 200
    assert r.get_json()["destino"] == "/campo"


def test_correo_ignora_mayusculas_y_espacios(datos, nav):
    assert nav.login("  ENC1@Pruebas.TEST ").status_code == 200


def test_cookie_de_sesion_es_httponly_secure_lax_y_caduca(datos, nav):
    r = nav.login(ADMIN)
    c = set_cookie_de(r, auth.COOKIE_SESION)
    assert "HttpOnly" in c and "Secure" in c and "SameSite=Lax" in c
    assert f"Max-Age={config.SESION_MAX_HORAS * 3600}" in c


def test_la_base_guarda_hash_argon2id_y_no_la_clave(datos):
    con = db.conectar()
    h = con.execute("SELECT hash FROM usuarios WHERE correo=?", (ADMIN,)).fetchone()[0]
    con.close()
    assert h.startswith("$argon2id$") and CLAVE not in h


def test_la_base_guarda_solo_el_sha256_del_token(datos, nav):
    nav.login(ADMIN)
    token = nav.cookie(auth.COOKIE_SESION)
    con = db.conectar()
    guardados = [r[0] for r in con.execute("SELECT token_sha256 FROM sesiones")]
    con.close()
    assert token not in guardados and auth._sha(token) in guardados


# ---------- Errores que no revelan nada ----------
def test_clave_incorrecta_y_correo_inexistente_dan_el_mismo_mensaje(datos):
    r1 = Navegador().login(ADMIN, "otra-clave-equivocada")
    r2 = Navegador().login("nadie@pruebas.test", "otra-clave-equivocada")
    assert r1.status_code == r2.status_code == 401
    assert r1.get_json() == r2.get_json() == {"error": MSG_NO_COINCIDE}


def test_campos_vacios_devuelven_400(datos, nav):
    nav.get("/login")
    r = nav.post("/api/login", json={"correo": "", "clave": ""}, csrf=False,
                 headers={"X-CSRF-Token": nav.cookie(auth.COOKIE_PRECSRF)})
    assert r.status_code == 400


def test_usuario_desactivado_no_entra(datos):
    con = db.conectar()
    con.execute("UPDATE usuarios SET activo=0 WHERE correo=?", (ENC1,))
    con.commit()
    try:
        r = Navegador().login(ENC1)
        assert r.status_code == 401 and r.get_json()["error"] == MSG_NO_COINCIDE
    finally:
        con.execute("UPDATE usuarios SET activo=1 WHERE correo=?", (ENC1,))
        con.commit()
        con.close()


# ---------- Límite de intentos ----------
def test_bloquea_tras_cinco_fallos_aunque_luego_acierte(datos):
    for _ in range(config.LOGIN_MAX_POR_CORREO):
        assert Navegador().login(ENC1, "clave-equivocada-123").status_code == 401
    r = Navegador().login(ENC1)  # clave correcta, pero ya está bloqueado
    assert r.status_code == 429
    assert "pausamos" in r.get_json()["error"]


def test_login_correcto_limpia_los_fallos_del_correo(datos):
    for _ in range(config.LOGIN_MAX_POR_CORREO - 1):
        Navegador().login(ENC1, "clave-equivocada-123")
    assert Navegador().login(ENC1).status_code == 200
    assert Navegador().login(ENC1, "clave-equivocada-123").status_code == 401  # contador reiniciado


def test_bloqueo_por_ip_con_correos_distintos(datos):
    for i in range(config.LOGIN_MAX_POR_IP):
        Navegador().login(f"nadie{i}@pruebas.test", "clave-equivocada-123")
    assert Navegador().login(ADMIN).status_code == 429


# ---------- CSRF y origen ----------
def test_login_sin_token_precsrf_se_rechaza(datos, nav):
    r = nav.login(ADMIN, precsrf=False)
    assert r.status_code == 403


def test_login_desde_otro_origen_se_rechaza(datos, nav):
    nav.get("/login")
    r = nav.post("/api/login", json={"correo": ADMIN, "clave": CLAVE}, csrf=False, origen="https://malo.example",
                 headers={"X-CSRF-Token": nav.cookie(auth.COOKIE_PRECSRF)})
    assert r.status_code == 403


def test_peticion_sin_origin_ni_referer_se_rechaza(admin):
    r = admin.put("/api/lotes/1/cata", json={"cata": 7}, origen=None)
    assert r.status_code == 403


def test_peticion_con_token_csrf_equivocado_se_rechaza(admin, datos):
    r = admin.put(f"/api/lotes/{datos['lote Viñedo A']}/cata", json={"cata": 7}, csrf=False,
                  headers={"X-CSRF-Token": "token-falso"})
    assert r.status_code == 403


# ---------- Sesión: rotación, cierre y caducidad ----------
def test_un_nuevo_login_invalida_la_sesion_anterior(datos, nav):
    nav.login(ADMIN)
    viejo = nav.cookie(auth.COOKIE_SESION)
    # Con sesión abierta /login redirige; el token previo se siembra a mano (doble envío)
    nav.c.set_cookie(auth.COOKIE_PRECSRF, "previo-de-prueba", domain="localhost")
    r = nav.post("/api/login", json={"correo": ADMIN, "clave": CLAVE}, csrf=False,
                 headers={"X-CSRF-Token": "previo-de-prueba"})
    assert r.status_code == 200
    nuevo = nav.cookie(auth.COOKIE_SESION)
    assert viejo != nuevo
    otro = Navegador()
    otro.c.set_cookie(auth.COOKIE_SESION, viejo, domain="localhost")
    assert otro.get("/admin").status_code == 302


def test_cerrar_sesion_borra_la_sesion_en_el_servidor(datos, nav):
    nav.login(ADMIN)
    token = nav.cookie(auth.COOKIE_SESION)
    r = nav.post("/salir", data={"csrf": nav.csrf})
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    otro = Navegador()
    otro.c.set_cookie(auth.COOKIE_SESION, token, domain="localhost")
    assert otro.get("/admin").status_code == 302


def test_cerrar_sesion_sin_csrf_se_rechaza(admin):
    assert admin.post("/salir", csrf=False).status_code == 403
    assert admin.get("/admin").status_code == 200


@pytest.mark.parametrize("campo,delta", [("ultimo_uso", timedelta(minutes=config.SESION_INACTIVIDAD_MIN + 1)),
                                         ("expira", timedelta(seconds=-1))])
def test_sesion_caducada_pide_login_de_nuevo(datos, nav, campo, delta):
    nav.login(ADMIN)
    h = auth._sha(nav.cookie(auth.COOKIE_SESION))
    valor = datetime.now() - delta if campo == "ultimo_uso" else datetime.now() + delta
    con = db.conectar()
    con.execute(f"UPDATE sesiones SET {campo}=? WHERE token_sha256=?", (valor.isoformat(timespec="seconds"), h))
    con.commit()
    r = nav.get("/admin")
    quedan = con.execute("SELECT COUNT(*) FROM sesiones WHERE token_sha256=?", (h,)).fetchone()[0]
    con.close()
    assert r.status_code == 302 and quedan == 0


def test_sin_sesion_paginas_redirigen_y_api_responde_401(datos, nav):
    r = nav.get("/admin")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert nav.post("/api/lotes", json={}).status_code == 401


def test_cookie_de_sesion_inventada_no_sirve(datos, nav):
    nav.c.set_cookie(auth.COOKIE_SESION, "x" * 43, domain="localhost")
    assert nav.get("/campo").status_code == 302


# ---------- Encabezados ----------
def test_encabezados_de_seguridad(datos, nav):
    r = nav.get("/login")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "same-origin"
    assert r.headers["Cache-Control"] == "no-store"
