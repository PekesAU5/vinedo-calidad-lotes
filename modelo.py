"""Reentrenamiento con lotes propios calificados en cata."""
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                             precision_score, recall_score, roc_auc_score)
from sklearn.model_selection import train_test_split

CLS = {"Random Forest": RandomForestClassifier, "Extra Trees": ExtraTreesClassifier}


def _make(m):
    p = dict(m["params"])
    mf = p["max_features"]
    mf = float(mf) if mf.replace(".", "", 1).isdigit() else mf
    return CLS[m["algoritmo"]](n_estimators=m["n_arboles"], min_samples_leaf=int(p["min_samples_leaf"]),
                               max_features=mf, random_state=42, n_jobs=-1)


def reentrenar(m, df, propios, thr, peso):
    """m: metricas actuales. propios: lotes con 'datos' y 'cata'. Devuelve (modelo_final, metricas_nuevas)."""
    corte = m["alta_calidad_desde"]
    feats = [c for c in df.columns if c != "quality"]
    X, y = df[feats], (df["quality"] >= corte).astype(int)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.3, random_state=42, stratify=y)
    Xp = pd.DataFrame([p["datos"] for p in propios], columns=feats)
    yp = pd.Series([int(p["cata"] >= corte) for p in propios])
    w = lambda n: np.r_[np.ones(n), np.full(len(Xp), peso)]
    # Evaluacion: base train + lotes propios, medido en los mismos vinos de prueba de siempre
    ev = _make(m).fit(pd.concat([Xtr, Xp], ignore_index=True), pd.concat([ytr, yp], ignore_index=True),
                      sample_weight=w(len(Xtr)))
    p = ev.predict_proba(Xte)[:, 1]
    pred = (p >= thr).astype(int)
    tn, fp, fn, tp = confusion_matrix(yte, pred).ravel()

    def tier(lo, hi):
        k = (p >= lo) & (p < hi)
        return {"n": int(k.sum()), "pct_alta": float(yte[k].mean()) if k.any() else None}

    nuevo = {
        "test": {"accuracy": accuracy_score(yte, pred), "precision": precision_score(yte, pred),
                 "recall": recall_score(yte, pred), "f1": f1_score(yte, pred), "auc": roc_auc_score(yte, p),
                 "baseline_accuracy": 1 - float(yte.mean()),
                 "matriz": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)}},
        "lecturas": {"riesgoso": tier(0, m["tasa_base"]), "dudoso": tier(m["tasa_base"], thr),
                     "prometedor": tier(thr, 1.01)},
        "importancias": sorted([{"variable": f, "valor": float(v)} for f, v in zip(feats, ev.feature_importances_)],
                               key=lambda d: -d["valor"]),
    }
    # Modelo de produccion: toda la base + lotes propios
    final = _make(m).fit(pd.concat([X, Xp], ignore_index=True), pd.concat([y, yp], ignore_index=True),
                         sample_weight=w(len(X)))
    return final, feats, nuevo
