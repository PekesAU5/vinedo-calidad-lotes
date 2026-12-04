"""Gestión de cuentas (solo administración), Mi cuenta y datos del viñedo."""
import itertools

import pytest

import db
import gestion
from conftest import ADMIN, CLAVE, ENC1, Navegador

_n = itertools.count(1)


def correo_nuevo():
    return f"nuevo{next(_n)}@pruebas.test"


def crear(admin, datos, rol="encargado", correo=None):
    correo = correo or correo_nuevo()
    r = admin.post("/api/usuarios", json={"nombre": "Persona Nueva", "correo": correo, "rol": rol,
                                          "vinedo_id": datos["Viñedo A"]})
    assert r.status_code == 201, r.get_json()
    return correo, r.get_json()


# ---------- Solo administración ----------
@pytest.mark.parametrize("ruta", ["/admin/usuarios", "/admin/usuarios/nuevo", "/admin/usuarios/1",
                                  "/admin/vinedos/nuevo", "/admin/vinedos/1/editar"])
def test_encargado_no_ve_gestion(enc1, ruta):
    assert enc1.get(ruta).status_code == 403


def test_encargado_no_usa_api_de_gestion(enc1, datos):
    assert enc1.post("/api/usuarios", json={"nombre": "X", "correo": "x@x.mx", "rol": "admin"}).status_code == 403
    assert enc1.post(f"/api/usuarios/{datos[ADMIN]}/clave").status_code == 403
    assert enc1.post(f"/api/usuarios/{datos[ADMIN]}/estado", json={"activo": False}).status_code == 403
    assert enc1.put(f"/api/vinedos/{datos['Viñedo A']}", json={"nombre": "Mío"}).status_code == 403
    assert enc1.post("/api/vinedos", json={"nombre": "Otro"}).status_code == 403


def test_sin_sesion_no_hay_gestion(nav, datos):
    assert nav.get("/admin/usuarios").status_code in (302, 401)
    assert nav.post("/api/usuarios", json={}).status_code in (401, 403)


@pytest.mark.parametrize("ruta", ["/admin/usuarios", "/admin/usuarios/nuevo", "/cuenta", "/admin/vinedos/nuevo"])
def test_admin_ve_paginas_de_gestion(admin, ruta):
    assert admin.get(ruta).status_code == 200


def test_crear_usuario_exige_csrf(admin, datos):
    r = admin.post("/api/usuarios", csrf=False, json={"nombre": "Sin token", "correo": correo_nuevo(),
                                                      "rol": "encargado", "vinedo_id": datos["Viñedo A"]})
    assert r.status_code == 403


# ---------- Crear cuentas ----------
def test_crear_encargado_entra_con_clave_temporal_y_debe_cambiarla(admin, datos):
    correo, d = crear(admin, datos)
    assert len(d["clave"]) >= 16 and d["url"].startswith("/admin/usuarios/")
    n = Navegador()
    r = n.login(correo, d["clave"])
    assert r.status_code == 200 and r.get_json()["destino"] == "/cuenta"
    # Mientras no cambie la contraseña, todo lo demás lo manda a Mi cuenta
    assert n.get("/campo").status_code == 302
    assert n.get("/campo").headers["Location"].endswith("/cuenta")
    assert n.post("/api/lotes", json={}).status_code == 403
    r = n.post("/api/cuenta/clave", json={"actual": d["clave"], "nueva": "Mi-Frase-Propia-2026"})
    assert r.status_code == 200 and r.get_json()["destino"] == "/campo"
    assert n.get("/campo").status_code == 200


def test_validaciones_al_crear(admin, datos):
    base = {"nombre": "Alguien", "correo": correo_nuevo(), "rol": "encargado", "vinedo_id": datos["Viñedo A"]}
    for cambio, campo in (({"nombre": "  "}, "nombre"), ({"correo": "sin-arroba"}, "correo"),
                          ({"rol": "root"}, "rol"), ({"vinedo_id": 999999}, "vinedo"),
                          ({"correo": ENC1.upper()}, "correo")):
        r = admin.post("/api/usuarios", json={**base, **cambio})
        assert r.status_code == 400 and r.get_json()["campo"] == campo, cambio


def test_nombre_con_html_se_muestra_escapado(admin, datos):
    r = admin.post("/api/usuarios", json={"nombre": "<script>alert(1)</script>", "correo": correo_nuevo(),
                                          "rol": "encargado", "vinedo_id": datos["Viñedo A"]})
    html = admin.get(r.get_json()["url"]).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


# ---------- Restablecer y desactivar ----------
def test_restablecer_clave_cierra_sesiones_y_pide_cambio(admin, datos):
    correo, d = crear(admin, datos)
    n = Navegador()
    n.login(correo, d["clave"])
    n.post("/api/cuenta/clave", json={"actual": d["clave"], "nueva": "Otra-Frase-Larga-99"})
    uid = d["url"].rsplit("/", 1)[1]
    r = admin.post(f"/api/usuarios/{uid}/clave")
    assert r.status_code == 200
    assert n.get("/campo").status_code in (302, 401)  # su sesión se cerró
    assert Navegador().login(correo, "Otra-Frase-Larga-99").status_code == 401
    r2 = Navegador().login(correo, r.get_json()["clave"])
    assert r2.status_code == 200 and r2.get_json()["destino"] == "/cuenta"


def test_desactivar_impide_entrar_y_reactivar_lo_permite(admin, datos):
    correo, d = crear(admin, datos)
    uid = d["url"].rsplit("/", 1)[1]
    assert admin.post(f"/api/usuarios/{uid}/estado", json={"activo": False}).get_json() == {"activo": False}
    assert Navegador().login(correo, d["clave"]).status_code == 401
    assert admin.post(f"/api/usuarios/{uid}/estado", json={"activo": True}).status_code == 200
    assert Navegador().login(correo, d["clave"]).status_code == 200
    assert admin.post(f"/api/usuarios/{uid}/estado", json={"activo": "no"}).status_code == 400


def test_no_se_desactiva_ni_restablece_a_si_mismo(admin, datos):
    assert admin.post(f"/api/usuarios/{datos[ADMIN]}/estado", json={"activo": False}).status_code == 400
    assert admin.post(f"/api/usuarios/{datos[ADMIN]}/clave").status_code == 400


def test_no_se_desactiva_la_ultima_cuenta_de_administracion(tmp_path):
    import cuentas
    con = db.conectar(tmp_path / "admins.db")
    db.migrar(con)
    uno, _ = cuentas.crear_usuario(con, "Uno", "uno@pruebas.test", "admin")
    dos, _ = cuentas.crear_usuario(con, "Dos", "dos@pruebas.test", "admin")
    cuentas.fijar_activo(con, dos, False)          # queda una activa: se permite
    with pytest.raises(cuentas.ErrorValidacion):
        cuentas.fijar_activo(con, uno, False)      # sería la última: se rechaza
    assert cuentas.admins_activos(con) == 1
    con.close()


def test_usuario_inexistente_da_404(admin):
    assert admin.get("/admin/usuarios/999999").status_code == 404
    assert admin.post("/api/usuarios/999999/clave").status_code == 404


def test_busqueda_de_usuarios(admin, datos):
    html = admin.get("/admin/usuarios?q=enc1%40").get_data(as_text=True)
    assert ENC1 in html and ADMIN not in html
    assert "Ningún usuario coincide" in admin.get("/admin/usuarios?q=%25_zz").get_data(as_text=True)


# ---------- Mi cuenta ----------
def test_cambiar_clave_exige_la_actual_y_cierra_otras_sesiones(datos):
    correo = correo_nuevo()
    con = db.conectar()
    import auth
    con.execute("INSERT INTO usuarios(correo, nombre, rol, hash, activo, creado) VALUES(?,?,?,?,1,?)",
                (correo, "Cambia", "encargado", auth.hashear(CLAVE), db.ahora()))
    con.commit()
    con.close()
    a, b = Navegador(), Navegador()
    a.login(correo)
    b.login(correo)
    r = a.post("/api/cuenta/clave", json={"actual": "incorrecta", "nueva": "Frase-Nueva-Larga-1"})
    assert r.status_code == 400 and r.get_json()["campo"] == "actual"
    r = a.post("/api/cuenta/clave", json={"actual": CLAVE, "nueva": "corta"})
    assert r.status_code == 400 and r.get_json()["campo"] == "nueva"
    r = a.post("/api/cuenta/clave", json={"actual": CLAVE, "nueva": correo})
    assert r.status_code == 400
    assert a.post("/api/cuenta/clave", json={"actual": CLAVE, "nueva": "Frase-Nueva-Larga-1"}).status_code == 200
    assert a.get("/cuenta").status_code == 200          # la sesión actual sigue
    assert b.get("/cuenta").status_code in (302, 401)   # la otra se cerró
    assert Navegador().login(correo, "Frase-Nueva-Larga-1").status_code == 200


def test_cambiar_clave_tiene_limite_de_intentos(datos):
    n = Navegador()
    n.login(ENC1)
    for _ in range(5):
        n.post("/api/cuenta/clave", json={"actual": "mal", "nueva": "Frase-Nueva-Larga-1"})
    assert n.post("/api/cuenta/clave", json={"actual": CLAVE, "nueva": "Frase-Nueva-Larga-1"}).status_code == 429


# ---------- Viñedos ----------
def test_editar_vinedo(admin, datos):
    vid = datos["Viñedo A"]
    assert admin.get(f"/admin/vinedos/{vid}/editar").status_code == 200
    r = admin.put(f"/api/vinedos/{vid}", json={"nombre": "Viñedo A", "ubicacion": "Parras", "variedad": "Merlot"})
    assert r.status_code == 200 and "guardado=1" in r.get_json()["url"]
    assert "Guardaste los datos del viñedo" in admin.get(r.get_json()["url"]).get_data(as_text=True)
    assert admin.put(f"/api/vinedos/{vid}", json={"nombre": "viñedo b"}).status_code == 400  # duplicado
    assert admin.put(f"/api/vinedos/{vid}", json={"nombre": " "}).get_json()["campo"] == "nombre"
    assert admin.put("/api/vinedos/999999", json={"nombre": "X"}).status_code == 404
    admin.put(f"/api/vinedos/{vid}", json={"nombre": "Viñedo A", "ubicacion": "Ubicación", "variedad": "Chenin blanc"})


def test_un_solo_vinedo_desde_la_consola(tmp_path, monkeypatch, datos):
    """gestion.py un-vinedo une todo en un viñedo sin borrar lotes ni cuentas."""
    ruta = tmp_path / "copia.db"
    origen = db.conectar()
    destino = db.conectar(ruta)
    origen.backup(destino)
    origen.close()
    antes = destino.execute("SELECT COUNT(*) FROM lotes").fetchone()[0]
    destino.close()
    monkeypatch.setattr(gestion, "DB_PATH", ruta)
    gestion.main(["un-vinedo", "--nombre", "Viñedo principal", "--si"])
    con = db.conectar(ruta)
    assert [r[0] for r in con.execute("SELECT nombre FROM vinedos")] == ["Viñedo principal"]
    vid = con.execute("SELECT id FROM vinedos").fetchone()[0]
    assert con.execute("SELECT COUNT(*) FROM lotes WHERE vinedo_id=?", (vid,)).fetchone()[0] == antes
    enc = con.execute("SELECT COUNT(*) FROM usuarios WHERE rol='encargado'").fetchone()[0]
    assert con.execute("SELECT COUNT(*) FROM asignaciones WHERE vinedo_id=?", (vid,)).fetchone()[0] == enc
    con.close()


# ---------- Editar cuentas ----------
def test_editar_encargado_cambia_datos_y_vinedo(admin, datos):
    correo, d = crear(admin, datos)
    uid = int(d["url"].rsplit("/", 1)[1])
    assert admin.get(f"/admin/usuarios/{uid}/editar").status_code == 200
    nuevo = correo_nuevo()
    r = admin.put(f"/api/usuarios/{uid}", json={"nombre": "Nombre Cambiado", "correo": nuevo,
                                                "rol": "encargado", "vinedo_id": datos["Viñedo B"]})
    assert r.status_code == 200 and "guardado=1" in r.get_json()["url"]
    html = admin.get(r.get_json()["url"]).get_data(as_text=True)
    assert "Nombre Cambiado" in html and nuevo in html and "Viñedo B" in html
    assert Navegador().login(correo, d["clave"]).status_code == 401   # el correo viejo ya no sirve
    n = Navegador()
    assert n.login(nuevo, d["clave"]).status_code == 200
    n.post("/api/cuenta/clave", json={"actual": d["clave"], "nueva": "Frase-Del-Encargado-1"})
    assert n.get(f"/campo?v={datos['Viñedo B']}").status_code == 200
    assert n.get(f"/campo?v={datos['Viñedo A']}").status_code == 404  # ya no ve su viñedo anterior


def test_editar_valida_y_protege_roles(admin, datos):
    correo, d = crear(admin, datos)
    uid = int(d["url"].rsplit("/", 1)[1])
    base = {"nombre": "X", "correo": correo, "rol": "encargado", "vinedo_id": datos["Viñedo A"]}
    assert admin.put(f"/api/usuarios/{uid}", json={**base, "correo": ENC1}).get_json()["campo"] == "correo"
    assert admin.put(f"/api/usuarios/{uid}", json={**base, "rol": "root"}).status_code == 400
    assert admin.put(f"/api/usuarios/{uid}", json={**base, "vinedo_id": None}).get_json()["campo"] == "vinedo"
    # Nadie se quita su propio rol de administración
    r = admin.put(f"/api/usuarios/{datos[ADMIN]}", json={"nombre": "Admin", "correo": ADMIN, "rol": "encargado",
                                                       "vinedo_id": datos["Viñedo A"]})
    assert r.status_code == 400 and r.get_json()["campo"] == "rol"
    assert admin.put(f"/api/usuarios/{datos[ADMIN]}", json={"nombre": "Admin", "correo": ADMIN,
                                                          "rol": "admin"}).status_code == 200
    assert admin.put("/api/usuarios/999999", json=base).status_code == 404


def test_encargado_no_edita_cuentas(enc1, datos):
    assert enc1.get(f"/admin/usuarios/{datos[ENC1]}/editar").status_code == 403
    assert enc1.put(f"/api/usuarios/{datos[ENC1]}", json={"nombre": "Yo", "correo": ENC1, "rol": "admin"}).status_code == 403


def test_cambiar_rol_cierra_sus_sesiones(admin, datos):
    correo, d = crear(admin, datos)
    uid = int(d["url"].rsplit("/", 1)[1])
    n = Navegador()
    n.login(correo, d["clave"])
    admin.put(f"/api/usuarios/{uid}", json={"nombre": "Ascendido", "correo": correo, "rol": "admin"})
    assert n.get("/cuenta").status_code in (302, 401)
    con = db.conectar()
    assert con.execute("SELECT COUNT(*) FROM asignaciones WHERE usuario_id=?", (uid,)).fetchone()[0] == 0
    con.execute("UPDATE usuarios SET activo=0 WHERE id=?", (uid,))  # no dejar admins extra para otras pruebas
    con.commit()
    con.close()
