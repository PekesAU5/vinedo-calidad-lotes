"""Cálculo de calidad: escala 0-100, niveles, validación de mediciones y factores."""
import math

import numpy as np
import pytest

import app as app_mod
from calidad import LIMITES, Calidad, validar_datos
from conftest import fila_valida

FEATURES = app_mod.FEATURES
TASA, UMBRAL = 0.21, 0.29


class ModeloFijo:
    """Modelo falso: la probabilidad depende solo del alcohol (bajo = mala, alto = buena)."""

    def predict_proba(self, X):
        p = np.where(X["alcohol"].to_numpy() >= 11.0, 0.60, 0.10)
        return np.column_stack([1 - p, p])


@pytest.fixture(scope="module")
def cal():
    return Calidad(ModeloFijo(), FEATURES, TASA, UMBRAL, app_mod.DF_REF)


# ---------- Escala 0-100 ----------
@pytest.mark.parametrize("p,esperado", [(0.0, 0), (TASA, 40), (UMBRAL, 60), (0.5, 80), (1.0, 100)])
def test_anclas_de_la_escala(cal, p, esperado):
    assert cal.puntuacion(p) == esperado


def test_interpola_entre_anclas(cal):
    assert cal.puntuacion((TASA + UMBRAL) / 2) == 50
    assert cal.puntuacion(0.75) == 90


def test_probabilidades_fuera_de_rango_se_recortan(cal):
    assert cal.puntuacion(-0.3) == 0
    assert cal.puntuacion(1.7) == 100


def test_la_escala_nunca_baja_cuando_sube_la_probabilidad(cal):
    pts = [cal.puntuacion(p) for p in np.linspace(0, 1, 1001)]
    assert all(b >= a for a, b in zip(pts, pts[1:]))


def test_anclas_incoherentes_se_rechazan():
    with pytest.raises(ValueError):
        Calidad(ModeloFijo(), FEATURES, 0.4, 0.3, app_mod.DF_REF)
    with pytest.raises(ValueError):
        Calidad(ModeloFijo(), FEATURES, 0.2, 0.6, app_mod.DF_REF)


# ---------- Niveles ----------
@pytest.mark.parametrize("puntos,clave", [(100, "excelente"), (80, "excelente"), (79, "buena"), (60, "buena"),
                                          (59, "regular"), (40, "regular"), (39, "baja"), (0, "baja")])
def test_umbrales_de_nivel(puntos, clave):
    assert Calidad.nivel(puntos).clave == clave


def test_cada_nivel_tiene_icono_y_texto():
    for pts in (90, 70, 50, 10):
        n = Calidad.nivel(pts)
        assert n.icono and n.etiqueta


def test_evaluar_es_coherente(cal):
    d = fila_valida(0)
    d["alcohol"] = 12.0
    ev = cal.evaluar(d)
    assert ev["probabilidad"] == pytest.approx(0.60)
    assert ev["puntuacion"] == cal.puntuacion(0.60)
    assert ev["nivel"] == Calidad.nivel(ev["puntuacion"])


# ---------- Validación de las 11 mediciones ----------
def test_fila_real_es_valida():
    datos, errores = validar_datos(fila_valida(0), FEATURES)
    assert errores == [] and set(datos) == set(FEATURES)


def test_acepta_coma_decimal_y_texto_numerico():
    crudo = {f: str(v).replace(".", ",") for f, v in fila_valida(0).items()}
    datos, errores = validar_datos(crudo, FEATURES)
    assert errores == [] and datos["alcohol"] == pytest.approx(fila_valida(0)["alcohol"])


@pytest.mark.parametrize("malo", [None, "", "  ", "abc", True, False, float("nan"), float("inf"), "nan", "-inf", [1]])
def test_rechaza_valores_que_no_son_numeros_validos(malo):
    crudo = fila_valida(0)
    crudo["pH"] = malo
    datos, errores = validar_datos(crudo, FEATURES)
    assert "pH" not in datos and len(errores) == 1 and "pH" in errores[0]


@pytest.mark.parametrize("f", sorted(LIMITES))
def test_respeta_limites_fisicos(f):
    lo, hi = LIMITES[f]
    for v, ok in ((lo, True), (hi, True), (lo - 0.001, False), (hi + 0.001, False)):
        crudo = fila_valida(0)
        crudo[f] = v
        _, errores = validar_datos(crudo, FEATURES)
        assert (errores == []) is ok, (f, v)


def test_faltan_campos_o_no_es_diccionario():
    assert len(validar_datos({}, FEATURES)[1]) == len(FEATURES)
    assert len(validar_datos("texto", FEATURES)[1]) == len(FEATURES)


# ---------- ¿Qué está afectando la calidad? ----------
def test_factor_detectado_con_valor_rango_e_impacto(cal):
    d = {f: cal.ideal[f]["mediana"] for f in FEATURES}
    d["alcohol"] = 9.0  # bajo: el modelo falso da 0.10
    fs = cal.factores(d)
    assert [f["variable"] for f in fs] == ["alcohol"]
    f = fs[0]
    assert f["direccion"] == "bajo"
    assert f["impacto"] == cal.puntuacion(0.60) - cal.puntuacion(0.10)
    assert f["valor"] == 9.0 and f["min_ideal"] <= f["max_ideal"]
    assert f["recomendacion"]


def test_lote_en_rango_ideal_no_tiene_factores(cal):
    d = {f: cal.ideal[f]["mediana"] for f in FEATURES}
    assert cal.factores(d) == []


def test_fuera_de_rango_sin_impacto_no_se_muestra(cal):
    d = {f: cal.ideal[f]["mediana"] for f in FEATURES}
    d["chlorides"] = 0.5  # muy alto, pero el modelo falso no lo toma en cuenta
    assert cal.factores(d) == []


@pytest.mark.parametrize("i", range(0, 400, 40))
def test_factores_con_el_modelo_real(i):
    cal_real = app_mod.CAL
    d = fila_valida(i)
    fs = cal_real.factores(d)
    assert len(fs) <= 5
    assert [f["impacto"] for f in fs] == sorted((f["impacto"] for f in fs), reverse=True)
    for f in fs:
        assert f["impacto"] >= 1
        assert not (f["min_ideal"] <= f["valor"] <= f["max_ideal"])
        assert f["direccion"] == ("bajo" if f["valor"] < f["min_ideal"] else "alto")
        assert not math.isnan(f["valor"])
