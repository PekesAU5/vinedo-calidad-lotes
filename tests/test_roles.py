"""Control de acceso por rol y aislamiento entre viñedos, validado en el servidor."""
import pytest

from conftest import ENC2, Navegador, fila_valida


def nuevo_lote(vinedo_id, **cambios):
    body = {"vinedo_id": vinedo_id, "nombre": "Lote de prueba", "notas": "", "datos": fila_valida(5)}
    body.update(cambios)
    return body


# ---------- Administrador ----------
@pytest.mark.parametrize("ruta", ["/admin", "/admin/lotes", "/admin/modelo", "/admin/lotes?q=Lote&calidad=buena"])
def test_admin_ve_sus_pantallas(admin, ruta):
    assert admin.get(ruta).status_code == 200


def test_admin_ve_cualquier_vinedo_y_lote(admin, datos):
    for v in ("Viñedo A", "Viñedo B", "Viñedo C"):
        assert admin.get(f"/admin/vinedos/{datos[v]}").status_code == 200
        assert admin.get(f"/admin/lotes/{datos['lote ' + v]}").status_code == 200


@pytest.mark.parametrize("ruta", ["/campo", "/campo/nuevo"])
def test_admin_no_entra_a_pantallas_de_campo(admin, ruta):
    assert admin.get(ruta).status_code == 403


def test_admin_no_captura_lotes(admin, datos):
    assert admin.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"])).status_code == 403


def test_admin_califica_cata_y_valida_rango(admin, datos):
    url = f"/api/lotes/{datos['lote Viñedo A']}/cata"
    assert admin.put(url, json={"cata": "7,5"}).get_json() == {"cata": 7.5}
    for malo in (11, -1, "abc", "nan", "inf"):
        assert admin.put(url, json={"cata": malo}).status_code == 400
    assert admin.put(url, json={"cata": ""}).get_json() == {"cata": None}
    assert admin.put("/api/lotes/999999/cata", json={"cata": 5}).status_code == 404


def test_admin_borra_lote_y_luego_da_404(admin, datos, enc1):
    r = enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"]))
    lote = r.get_json()["id"]
    assert admin.delete(f"/api/lotes/{lote}").status_code == 204
    assert admin.delete(f"/api/lotes/{lote}").status_code == 404
    assert admin.get(f"/admin/lotes/{lote}").status_code == 404


# ---------- Encargado: nunca llega a lo del administrador ----------
@pytest.mark.parametrize("ruta", ["/admin", "/admin/lotes", "/admin/modelo", "/admin/vinedos/1",
                                  "/admin/vinedos/1?tab=historial", "/admin/lotes/1"])
def test_encargado_no_entra_a_vistas_de_admin(enc1, ruta):
    assert enc1.get(ruta).status_code == 403


def test_encargado_no_usa_acciones_de_admin(enc1, datos):
    lote = datos["lote Viñedo A"]
    assert enc1.put(f"/api/lotes/{lote}/cata", json={"cata": 9}).status_code == 403
    assert enc1.delete(f"/api/lotes/{lote}").status_code == 403
    assert enc1.post("/api/reentrenar").status_code == 403


# ---------- Encargado: solo sus viñedos, aunque cambie la URL ----------
def test_encargado_ve_su_vinedo_y_su_lote(enc1, datos):
    assert enc1.get(f"/campo?v={datos['Viñedo A']}").status_code == 200
    assert enc1.get(f"/campo/lotes/{datos['lote Viñedo A']}").status_code == 200


def test_encargado_no_ve_otro_vinedo_cambiando_la_url(enc1, datos):
    otro = datos["Viñedo B"]
    assert enc1.get(f"/campo?v={otro}").status_code == 404
    assert enc1.get(f"/campo/nuevo?v={otro}").status_code == 404
    assert enc1.get(f"/campo/lotes/{datos['lote Viñedo B']}").status_code == 404


def test_inicio_del_encargado_no_menciona_otros_vinedos(enc1):
    html = enc1.get("/campo").get_data(as_text=True)
    assert "Viñedo A" in html
    assert "Viñedo B" not in html and "Viñedo C" not in html


def test_encargado_con_dos_vinedos_ve_ambos_y_no_el_tercero(datos):
    n = Navegador()
    assert n.login(ENC2).status_code == 200
    assert n.get(f"/campo?v={datos['Viñedo B']}").status_code == 200
    assert n.get(f"/campo?v={datos['Viñedo C']}").status_code == 200
    assert n.get(f"/campo?v={datos['Viñedo A']}").status_code == 404


def test_encargado_no_registra_lotes_en_otro_vinedo(enc1, datos):
    assert enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo B"])).status_code == 403
    assert enc1.post("/api/lotes", json=nuevo_lote(999999)).status_code == 403
    assert enc1.post("/api/lotes", json=nuevo_lote("1 OR 1=1")).status_code == 403


def test_encargado_registra_lote_en_su_vinedo(enc1, datos):
    r = enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"], nombre="<script>x</script>"))
    assert r.status_code == 201
    cuerpo = r.get_json()
    assert 0 <= cuerpo["puntuacion"] <= 100 and cuerpo["nivel"] in {"Excelente", "Buena", "Regular", "Baja"}
    html = enc1.get(cuerpo["url"]).get_data(as_text=True)
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html  # autoescape de Jinja


def test_lote_con_datos_invalidos_devuelve_400(enc1, datos):
    d = fila_valida(5)
    d["pH"] = 9
    r = enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"], datos=d))
    assert r.status_code == 400 and "pH" in r.get_json()["error"]
    assert enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"], nombre="  ")).status_code == 400
    assert enc1.post("/api/lotes", data="no es json", content_type="application/json").status_code == 400


def test_crear_lote_sin_csrf_se_rechaza(enc1, datos):
    r = enc1.post("/api/lotes", json=nuevo_lote(datos["Viñedo A"]), csrf=False)
    assert r.status_code == 403
