"""Perfiles químicos con K-means."""
import app as app_mod
from conftest import fila_valida
from perfiles import K_CANDIDATOS, Perfil, Perfiles

P = app_mod.PERFILES


def test_elige_k_entre_los_candidatos_con_la_mejor_silueta():
    assert P.k in K_CANDIDATOS
    assert P.silueta == max(P.siluetas.values())


def test_todos_los_vinos_quedan_en_un_perfil():
    assert sum(p.n for p in P.lista()) == len(app_mod.DF_REF)


def test_perfiles_numerados_de_mas_a_menos_calidad_alta():
    lista = P.lista()
    assert [p.numero for p in lista] == list(range(1, P.k + 1))
    assert [p.pct_alta for p in lista] == sorted((p.pct_alta for p in lista), reverse=True)
    assert all(p.rasgos for p in lista)


def test_asignar_es_determinista_y_coincide_con_kmeans():
    d = fila_valida(3)
    assert isinstance(P.asignar(d), Perfil)
    assert P.asignar(d) == P.asignar(dict(d))
    z = P.escala.transform([[d[f] for f in P.features]])
    assert P.asignar(d) == P._por_cluster[int(P.kmeans.predict(z)[0])]


def test_k_fijo_respeta_el_valor():
    p = Perfiles(app_mod.DF_REF.head(600), app_mod.FEATURES, k=3)
    assert p.k == 3 and len(p.lista()) == 3 and p.silueta is None


def test_la_pagina_del_lote_muestra_su_perfil(enc1, datos):
    html = enc1.get(f"/campo/lotes/{datos['lote Viñedo A']}").get_data(as_text=True)
    assert "Perfil químico" in html and f"de {P.k}:" in html


def test_la_pagina_del_modelo_lista_los_perfiles(admin):
    html = admin.get("/admin/modelo").get_data(as_text=True)
    assert "Perfiles químicos (K-means)" in html
    assert html.count("<th scope=\"row\">Perfil ") == P.k
