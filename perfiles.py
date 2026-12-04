"""Perfiles químicos de lotes con K-means.

Agrupa los vinos de la base por sus 11 mediciones (estandarizadas) en k perfiles. El número de
perfiles se elige automáticamente entre 3 y 6 con el coeficiente de silueta. Cada lote nuevo se
asigna al perfil cuyo centro está más cerca, y se muestra qué tan seguido ese perfil llega a
calidad alta en la base.

Esto no cambia la puntuación (la da el modelo de clasificación); sirve para comparar un lote con
vinos de composición parecida.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from calidad import VARIABLES

SEMILLA = 42
K_CANDIDATOS = range(3, 7)
# Concordancia en español: "acidez alta", "cloruros altos", "alcohol alto"
_TERMINACION = {
    "fixed_acidity": ("alta", "baja"), "volatile_acidity": ("alta", "baja"), "density": ("alta", "baja"),
    "chlorides": ("altos", "bajos"), "sulphates": ("altos", "bajos"),
}


@dataclass(frozen=True)
class Perfil:
    numero: int          # 1 = el perfil con más vinos de calidad alta
    rasgos: str          # p. ej. "Alcohol alto, densidad baja"
    n: int               # vinos de la base en este perfil
    pct_alta: float      # proporción con calidad >= corte
    calidad_media: float


class Perfiles:
    def __init__(self, df: pd.DataFrame, features, corte_alta=7, k=None):
        self.features = list(features)
        X = df[self.features].to_numpy(dtype=float)
        self.escala = StandardScaler().fit(X)
        Z = self.escala.transform(X)

        self.siluetas = {}
        if k is None:
            for kk in K_CANDIDATOS:
                etq = KMeans(kk, n_init=10, random_state=SEMILLA).fit_predict(Z)
                self.siluetas[kk] = float(silhouette_score(Z, etq, sample_size=min(2000, len(Z)),
                                                           random_state=SEMILLA))
            k = max(self.siluetas, key=self.siluetas.get)
        self.k = k
        self.kmeans = KMeans(k, n_init=10, random_state=SEMILLA).fit(Z)

        etiquetas = self.kmeans.labels_
        calidad = df["quality"].to_numpy()
        stats = []
        for c in range(k):
            m = etiquetas == c
            stats.append((c, int(m.sum()), float((calidad[m] >= corte_alta).mean()), float(calidad[m].mean())))
        stats.sort(key=lambda s: -s[2])  # numerar del perfil con más calidad alta al que menos
        self._por_cluster = {}
        for numero, (c, n, pct, media) in enumerate(stats, start=1):
            self._por_cluster[c] = Perfil(numero, self._rasgos(self.kmeans.cluster_centers_[c]), n, pct, media)
        self.silueta = self.siluetas.get(k)

    def _rasgos(self, centro_z, cuantos=2):
        """Las mediciones que más se alejan del promedio en el centro del perfil (en desviaciones estándar)."""
        orden = np.argsort(-np.abs(centro_z))[:cuantos]
        partes = []
        for j, i in enumerate(orden):
            f = self.features[i]
            nombre = VARIABLES[f][0]
            if j > 0 and f not in ("pH", "free_sulfur_dioxide", "total_sulfur_dioxide"):
                nombre = nombre[0].lower() + nombre[1:]
            alto = centro_z[i] > 0
            terminacion = _TERMINACION.get(f, ("alto", "bajo"))
            partes.append(f"{nombre} {terminacion[0] if alto else terminacion[1]}")
        return ", ".join(partes)

    def lista(self):
        return sorted(self._por_cluster.values(), key=lambda p: p.numero)

    def asignar(self, datos: dict) -> Perfil:
        z = self.escala.transform(np.array([[float(datos[f]) for f in self.features]]))
        return self._por_cluster[int(self.kmeans.predict(z)[0])]


def cargar_o_entrenar(df: pd.DataFrame, features, ruta, corte_alta=7) -> Perfiles:
    """Usa el K-means guardado en `ruta` si se entrenó con los mismos datos; si no, lo entrena y lo guarda."""
    import hashlib
    import pickle

    import joblib
    huella = hashlib.sha256(pd.util.hash_pandas_object(df[list(features) + ["quality"]], index=False)
                            .to_numpy().tobytes() + repr((list(features), corte_alta)).encode()).hexdigest()
    try:
        guardado = joblib.load(ruta)
        if guardado.get("huella") == huella:
            return guardado["perfiles"]
    except (OSError, EOFError, ImportError, pickle.UnpicklingError, KeyError, AttributeError, TypeError, ValueError):
        pass
    p = Perfiles(df, features, corte_alta)
    joblib.dump({"huella": huella, "perfiles": p}, ruta)
    return p
