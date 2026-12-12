import numpy as np
import pandas as pd
from math import erf, sqrt

def _cdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))

def calculate_edges(df):
    required = ["Player","Team","Opponent","Market","Side","Line","Odds","Projection","StdDev"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError("Brakuje wymaganych kolumn: " + ", ".join(missing))
    d = df.copy()
    for c in ["Line","Odds","Projection","StdDev"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["Line","Odds","Projection","StdDev"])
    if (d["Odds"] <= 1).any() or (d["StdDev"] <= 0).any():
        raise ValueError("Kurs musi być > 1, a StdDev musi być > 0.")
    probs = []
    for _, r in d.iterrows():
        z = (r["Line"] + 0.5 - r["Projection"]) / r["StdDev"]
        p_over = 1 - _cdf(z)
        probs.append(1-p_over if str(r["Side"]).upper()=="UNDER" else p_over)
    d["Model probability"] = probs
    d["Implied probability"] = 1/d["Odds"]
    d["Edge (pp)"] = (d["Model probability"] - d["Implied probability"])*100
    d["EV / 1u"] = d["Model probability"]*d["Odds"] - 1
    d["Data status"] = d.get("Data status", pd.Series(["UNVERIFIED — import ręczny"]*len(d), index=d.index))
    return d.sort_values("Edge (pp)", ascending=False)

def backtest_metrics(df):
    if not {"Actual","Projection"}.issubset(df.columns):
        raise ValueError("Plik musi zawierać Actual i Projection.")
    d=df.copy()
    d["Error"]=pd.to_numeric(d["Projection"],errors="coerce")-pd.to_numeric(d["Actual"],errors="coerce")
    d=d.dropna(subset=["Error"])
    metrics={"N":len(d),"MAE":d["Error"].abs().mean(),"RMSE":np.sqrt((d["Error"]**2).mean()),"Bias":d["Error"].mean()}
    return metrics,d
