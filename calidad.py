"""Puntuación de calidad (0-100) y factores que la afectan.

El modelo estima p = probabilidad de que el lote alcance calidad alta (cata >= 7).
La puntuación es una transformación monótona de p, anclada en cortes que ya usa el modelo:

    p = 0            ->   0
    p = tasa base    ->  40   (por debajo, el lote es menos prometedor que un vino promedio de la base)
    p = umbral       ->  60   (umbral de decisión que maximiza F1 en entrenamiento)
    p = 0.50         ->  80   (el modelo ve más probable calidad alta que lo contrario)
    p = 1            -> 100

Etiquetas: Excelente >= 80, Buena >= 60, Regular >= 40, Baja < 40.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

P_EXCELENTE = 0.50

NIVELES = [  # (mínimo, clave, etiqueta, icono)
    (80, "excelente", "Excelente", "star"),
    (60, "buena", "Buena", "circle-check"),
    (40, "regular", "Regular", "circle-minus"),
    (0, "baja", "Baja", "triangle-alert"),
]

# Nombre, unidad y decimales para mostrar cada variable
VARIABLES = {
    "fixed_acidity": ("Acidez fija", "g/L", 1),
    "volatile_acidity": ("Acidez volátil", "g/L", 2),
    "citric_acid": ("Ácido cítrico", "g/L", 2),
    "residual_sugar": ("Azúcar residual", "g/L", 1),
    "chlorides": ("Cloruros", "g/L", 3),
    "free_sulfur_dioxide": ("SO₂ libre", "mg/L", 0),
    "total_sulfur_dioxide": ("SO₂ total", "mg/L", 0),
    "density": ("Densidad", "g/cm³", 4),
    "pH": ("pH", "", 2),
    "sulphates": ("Sulfatos", "g/L", 2),
    "alcohol": ("Alcohol", "% vol.", 1),
}

# Límites físicos aceptados en la captura (fuera de esto es un error de dedo, no un lote real)
LIMITES = {
    "fixed_acidity": (2, 20), "volatile_acidity": (0, 2), "citric_acid": (0, 3),
    "residual_sugar": (0, 100), "chlorides": (0, 1), "free_sulfur_dioxide": (0, 400),
    "total_sulfur_dioxide": (0, 600), "density": (0.95, 1.1), "pH": (2, 5),
    "sulphates": (0, 2.5), "alcohol": (5, 20),
}

# Qué hacer si el valor está por debajo / por encima del rango ideal
RECOMENDACION = {
    "alcohol": ("Cosecha con más madurez o confirma que la fermentación terminó.",
                "Cosecha antes o mezcla con un lote de menor graduación."),
    "density": ("Repite la medición: una densidad tan baja es poco común.",
                "Suele indicar azúcar sin fermentar. Confirma que la fermentación terminó."),
    "volatile_acidity": ("Valor bajo, sin acción necesaria.",
                         "Revisa la higiene de tanques y barricas y reduce el contacto con oxígeno."),
    "chlorides": ("Valor bajo, sin acción necesaria.",
                  "Revisa el agua de riego y de limpieza: los cloruros altos suelen venir de agua o suelo salino."),
    "free_sulfur_dioxide": ("Ajusta el sulfitado para proteger el vino de la oxidación.",
                            "Reduce la próxima adición de sulfito."),
    "total_sulfur_dioxide": ("Revisa el plan de sulfitado; el vino puede quedar poco protegido.",
                             "Reduce las adiciones de sulfito: ya hay protección de sobra."),
    "pH": ("Revisa si la uva se cosechó demasiado pronto.",
           "Considera corregir la acidez con ácido tartárico para bajar el pH."),
    "residual_sugar": ("Normal en vinos secos. Revísalo solo si buscabas un estilo semiseco.",
                       "Deja que la fermentación termine o ajusta el estilo del vino."),
    "fixed_acidity": ("Considera una corrección con ácido tartárico.",
                      "Considera desacidificar o cosechar con más madurez."),
    "citric_acid": ("Valor bajo. Revisa la acidez total antes de corregir.",
                    "Evita adiciones de ácido cítrico en este lote."),
    "sulphates": ("Revisa la nutrición de la viña y el uso de metabisulfito.",
                  "Reduce el metabisulfito en las próximas adiciones."),
}


@dataclass(frozen=True)
class Nivel:
    clave: str
    etiqueta: str
    icono: str


class Calidad:
    def __init__(self, modelo, features, tasa_base, umbral, df_referencia, corte_alta=7):
        if not 0 < tasa_base < umbral < P_EXCELENTE < 1:
            raise ValueError("Se esperaba 0 < tasa base < umbral < 0.5 para anclar la escala de calidad.")
        self.modelo, self.features = modelo, list(features)
        self._xp = np.array([0.0, tasa_base, umbral, P_EXCELENTE, 1.0])
        self._fp = np.array([0.0, 40.0, 60.0, 80.0, 100.0])
        alta = df_referencia[df_referencia["quality"] >= corte_alta]
        self.ideal = {f: {"p25": float(alta[f].quantile(.25)), "mediana": float(alta[f].median()),
                          "p75": float(alta[f].quantile(.75))} for f in self.features}

    # --- escala ---
    def puntuacion(self, p: float) -> int:
        return int(round(float(np.interp(min(max(p, 0.0), 1.0), self._xp, self._fp))))

    @staticmethod
    def nivel(puntos: int) -> Nivel:
        for minimo, clave, etiqueta, icono in NIVELES:
            if puntos >= minimo:
                return Nivel(clave, etiqueta, icono)
        raise AssertionError("inalcanzable")

    def probabilidad(self, datos: dict) -> float:
        return float(self.modelo.predict_proba(pd.DataFrame([datos], columns=self.features))[0, 1])

    # --- factores ---
    def factores(self, datos: dict, limite=5):
        """Variables que más bajan la puntuación, ordenadas de mayor a menor impacto.

        Impacto = puntos que ganaría el lote si solo esa variable estuviera en la mediana de los vinos
        de calidad alta (contrafactual de una variable a la vez, evaluado con el mismo modelo)."""
        base = pd.DataFrame([datos], columns=self.features)
        filas = pd.concat([base] * (len(self.features) + 1), ignore_index=True)
        for i, f in enumerate(self.features, start=1):
            filas.loc[i, f] = self.ideal[f]["mediana"]
        ps = self.modelo.predict_proba(filas)[:, 1]
        actual = self.puntuacion(float(ps[0]))
        salida = []
        for i, f in enumerate(self.features, start=1):
            v, r = float(datos[f]), self.ideal[f]
            fuera = v < r["p25"] or v > r["p75"]
            impacto = self.puntuacion(float(ps[i])) - actual
            if impacto < 1 or not fuera:
                continue
            nombre, unidad, dec = VARIABLES[f]
            bajo = v < r["p25"]
            salida.append({
                "variable": f, "nombre": nombre, "unidad": unidad, "decimales": dec,
                "valor": v, "min_ideal": r["p25"], "max_ideal": r["p75"],
                "direccion": "bajo" if bajo else "alto", "impacto": impacto,
                "recomendacion": RECOMENDACION[f][0 if bajo else 1],
            })
        salida.sort(key=lambda d: -d["impacto"])
        return salida[:limite]

    def evaluar(self, datos: dict) -> dict:
        p = self.probabilidad(datos)
        pts = self.puntuacion(p)
        return {"probabilidad": p, "puntuacion": pts, "nivel": self.nivel(pts)}


def validar_datos(crudo: dict, features) -> tuple[dict, list[str]]:
    """Convierte y valida las 11 mediciones. Devuelve (datos, errores por campo)."""
    datos, errores = {}, []
    crudo = crudo if isinstance(crudo, dict) else {}
    for f in features:
        nombre = VARIABLES[f][0]
        v = crudo.get(f)
        try:
            if isinstance(v, bool) or v is None or (isinstance(v, str) and not v.strip()):
                raise ValueError
            x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
        except (TypeError, ValueError):
            errores.append(f"Escribe un número en {nombre}.")
            continue
        lo, hi = LIMITES[f]
        if not np.isfinite(x) or not lo <= x <= hi:
            errores.append(f"{nombre} debe estar entre {lo} y {hi}.")
            continue
        datos[f] = x
    return datos, errores
