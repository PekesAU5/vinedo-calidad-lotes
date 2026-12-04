"""Entrena y evalua el modelo. Ejecutar: python train.py
Salidas: model.joblib y metrics.json (todas las cifras de la pagina salen de aqui)."""
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import (StratifiedKFold, cross_val_predict,
                                     cross_val_score, train_test_split)

SEED = 42
HIGH_QUALITY = 7  # calidad >= 7 se considera alta (igual que los cuadernos)

df = pd.read_csv("data/data_wine_limpio.csv")
FEATURES = [c for c in df.columns if c != "quality"]
X, y = df[FEATURES], (df["quality"] >= HIGH_QUALITY).astype(int)

# Misma particion que los cuadernos: 70/30 estratificada, semilla 42
Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.3, random_state=SEED, stratify=y)
cv = StratifiedKFold(5, shuffle=True, random_state=SEED)

# Busqueda de hiperparametros con validacion cruzada solo sobre train (criterio: AUC)
candidates = []
for name, cls in (("Random Forest", RandomForestClassifier), ("Extra Trees", ExtraTreesClassifier)):
    for leaf in (1, 2, 3):
        for mf in ("sqrt", 0.5):
            m = cls(n_estimators=400, min_samples_leaf=leaf, max_features=mf,
                    random_state=SEED, n_jobs=-1)
            auc = cross_val_score(m, Xtr, ytr, cv=cv, scoring="roc_auc", n_jobs=-1).mean()
            candidates.append((auc, name, cls, dict(min_samples_leaf=leaf, max_features=mf)))
auc_cv, algo, cls, params = max(candidates, key=lambda c: c[0])
make = lambda: cls(n_estimators=300, random_state=SEED, n_jobs=-1, **params)
print("Elegido:", algo, params, "AUC CV %.4f" % auc_cv)

# Umbral de decision: el que maximiza F1 en predicciones fuera de bolsa (solo train)
oof = cross_val_predict(make(), Xtr, ytr, cv=cv, method="predict_proba")[:, 1]
grid = np.arange(0.20, 0.71, 0.01)
thr = float(grid[np.argmax([f1_score(ytr, oof >= t) for t in grid])])

# Evaluacion honesta: modelo entrenado solo con train, medido en test
model = make().fit(Xtr, ytr)
p = model.predict_proba(Xte)[:, 1]
pred = (p >= thr).astype(int)
tn, fp, fn, tp = confusion_matrix(yte, pred).ravel()
base_rate = float(y.mean())

# Lecturas del veredicto: riesgoso < tasa base, dudoso < umbral, prometedor >= umbral
def tier_stats(lo, hi):
    mask = (p >= lo) & (p < hi)
    n = int(mask.sum())
    return {"n": n, "pct_alta": float(yte[mask].mean()) if n else None}

metrics = {
    "algoritmo": algo, "params": {k: str(v) for k, v in params.items()}, "n_arboles": 300,
    "umbral": thr, "tasa_base": base_rate, "alta_calidad_desde": HIGH_QUALITY,
    "registros": int(len(df)), "n_train": int(len(Xtr)), "n_test": int(len(Xte)),
    "test": {
        "accuracy": accuracy_score(yte, pred), "precision": precision_score(yte, pred),
        "recall": recall_score(yte, pred), "f1": f1_score(yte, pred),
        "auc": roc_auc_score(yte, p),
        "baseline_accuracy": 1 - float(yte.mean()),
        "matriz": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    },
    "auc_validacion_cruzada": float(auc_cv),
    "lecturas": {"riesgoso": tier_stats(0, base_rate),
                 "dudoso": tier_stats(base_rate, thr),
                 "prometedor": tier_stats(thr, 1.01)},
    "importancias": sorted(
        [{"variable": f, "valor": float(v)} for f, v in zip(FEATURES, model.feature_importances_)],
        key=lambda d: -d["valor"]),
    "referencia": {f: {"min": float(df[f].min()), "max": float(df[f].max()),
                       "mediana": float(df[f].median()),
                       "media_alta": float(df.loc[y == 1, f].mean()),
                       "media_resto": float(df.loc[y == 0, f].mean())} for f in FEATURES},
}
json.dump(metrics, open("metrics.json", "w"), indent=2, ensure_ascii=False)

# Modelo de produccion: mismos hiperparametros, entrenado con todos los datos
joblib.dump({"model": make().fit(X, y), "features": FEATURES, "threshold": thr,
             "base_rate": base_rate}, "model.joblib", compress=9)
print(json.dumps({k: metrics[k] for k in ("umbral", "test", "lecturas")}, indent=1))
