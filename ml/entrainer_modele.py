"""Entraîne le modèle de prévision (+15 min) et l'exporte en JSON pour Django.

Entrées : la température actuelle et celles d'il y a 5, 10 et 15 minutes (ce que le capteur fournit).
Usage : python ml/entrainer_modele.py   (demande pandas et scikit-learn ; l'application, elle, non)
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

ICI = Path(__file__).resolve().parent
ENTREES = ["Temperature", "Temp_5min", "Temp_10min", "Temp_15min"]

df = pd.read_csv(ICI / "cold_chain.csv")
for k in (5, 10, 15):
    df[f"Temp_{k}min"] = df.Temperature.shift(k)
df["Target"] = df.Temperature.shift(-15)
df = df.dropna().reset_index(drop=True)
n = int(len(df) * 0.8)
train, test = df.iloc[:n - 15], df.iloc[n:]

foret = RandomForestRegressor(n_estimators=20, max_depth=8, min_samples_leaf=5, random_state=42, n_jobs=-1)
foret.fit(train[ENTREES].to_numpy(), train.Target)
mae = float(np.abs(foret.predict(test[ENTREES].to_numpy()) - test.Target).mean())

# Un arbre = une liste de noeuds : [entrée, seuil, gauche, droite] ou [valeur] pour une feuille
arbres = []
for estimateur in foret.estimators_:
    t = estimateur.tree_
    arbres.append([
        [round(float(t.value[i][0][0]), 4)] if t.children_left[i] == -1
        else [int(t.feature[i]), round(float(t.threshold[i]), 5), int(t.children_left[i]), int(t.children_right[i])]
        for i in range(t.node_count)])

modele = {
    "horizon_min": 15,
    "plage": [2.0, 8.0],  # plage de l'enceinte simulée dans le dataset
    "temp_min": float(df.Temperature.min()),
    "temp_max": float(df.Temperature.max()),
    "mae": round(mae, 3),
    "arbres": arbres,
}
sortie = ICI.parent / "DHT" / "modele_prevision.json"
sortie.write_text(json.dumps(modele, separators=(",", ":")), encoding="utf-8")
print(f"MAE {mae:.3f} °C, {sortie.name} : {sortie.stat().st_size // 1024} Ko")
