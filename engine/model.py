"""NBA prop probability and value calculations.

Count markets use Poisson or negative-binomial distributions from the supplied
mean and SD. Composite markets use a normal approximation and must have a
separately supplied joint SD. Outputs are not calibrated unless the input
volatility is explicitly marked CALIBRATED by an out-of-sample process.
"""
import math
import numpy as np
import pandas as pd

COUNT_MARKETS = {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK"}
COMPOSITE_MARKETS = {"PRA", "PR", "PA"}
REQUIRED = ["Player", "Team", "Opponent", "Market", "Side", "Line", "Odds", "Projection", "StdDev"]


def _normal_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _count_pmf(mean, variance):
    if mean < 0 or variance < 0 or not math.isfinite(mean + variance):
        raise ValueError("Mean i wariancja muszą być skończone i nieujemne.")
    if mean == 0:
        return [1.0], "DETERMINISTIC ZERO"
    if variance <= mean + 1e-9:
        family, pmf = "POISSON", [math.exp(-mean)]
        k = 0
        while k < 2000:
            k += 1
            pmf.append(pmf[-1] * mean / k)
            if k > mean and 1.0 - sum(pmf) < 1e-12:
                break
        else:
            raise ValueError("Nie udało się domknąć rozkładu Poissona.")
    else:
        family = "NEGATIVE BINOMIAL"
        r = mean * mean / (variance - mean)
        p = r / (r + mean)
        pmf = [math.exp(r * math.log(p))]
        k = 0
        while k < 2000:
            pmf.append(pmf[-1] * ((k + r) / (k + 1.0)) * (1.0 - p))
            k += 1
            if k > mean and 1.0 - sum(pmf) < 1e-12:
                break
        else:
            raise ValueError("Nie udało się domknąć rozkładu ujemnego dwumianowego.")
    total = sum(pmf)
    if not math.isfinite(total) or total <= 0:
        raise ValueError("Nieprawidłowy rozkład prawdopodobieństwa.")
    return [v / total for v in pmf], family


def outcome_probabilities(market, projection, stddev, line):
    """Return mutually exclusive over/under/push probabilities."""
    projection, stddev, line = map(float, (projection, stddev, line))
    if not all(map(math.isfinite, (projection, stddev, line))):
        raise ValueError("Projekcja, SD i linia muszą być skończone.")
    if projection < 0 or stddev <= 0:
        raise ValueError("Projekcja musi być nieujemna, a SD dodatnie.")
    market = str(market).upper().strip()
    if market not in COUNT_MARKETS and market not in COMPOSITE_MARKETS:
        raise ValueError(f"Nieobsługiwany rynek: {market}")
    if market in COMPOSITE_MARKETS:
        # Continuity-corrected normal approximation. For whole-number lines,
        # the interval around the integer is an explicit push bucket.
        under_boundary = math.ceil(line) - 0.5
        over_boundary = math.floor(line) + 0.5
        under = _normal_cdf((under_boundary - projection) / stddev)
        over = 1.0 - _normal_cdf((over_boundary - projection) / stddev)
        push = max(0.0, 1.0 - under - over)
        total = over + under + push
        if total > 0:
            over, under, push = over / total, under / total, push / total
        return {"Over win probability": over, "Under win probability": under,
                "Push probability": push, "Distribution": "NORMAL APPROXIMATION — COMPOSITE"}

    pmf, family = _count_pmf(projection, stddev * stddev)
    whole = round(line)
    is_whole = abs(line - whole) < 1e-9
    push = pmf[whole] if is_whole and 0 <= whole < len(pmf) else 0.0
    under_max = math.ceil(line) - 1
    under = sum(pmf[:max(0, under_max + 1)]) if line >= 0 else 0.0
    over = max(0.0, 1.0 - under - push)
    total = over + under + push
    if total > 0:
        over, under, push = over / total, under / total, push / total
    return {"Over win probability": over, "Under win probability": under,
            "Push probability": push, "Distribution": family}


def calculate_edges(df):
    """Evaluate entered bookmaker lines/odds; EV handles pushes and margin is not removed."""
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("Brakuje wymaganych kolumn: " + ", ".join(missing))
    d = df.copy()
    for col in ["Line", "Odds", "Projection", "StdDev"]:
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.dropna(subset=["Line", "Odds", "Projection", "StdDev"]).copy()
    if d.empty:
        for col in ["Model probability", "Edge (pp)", "EV / 1u"]:
            d[col] = pd.Series(dtype=float)
        return d
    if (d["Odds"] <= 1).any() or (d["StdDev"] <= 0).any() or (d["Projection"] < 0).any():
        raise ValueError("Kurs musi być > 1, SD dodatnie, a projekcja nieujemna.")

    calculated = []
    for _, row in d.iterrows():
        outcome = outcome_probabilities(row["Market"], row["Projection"], row["StdDev"], row["Line"])
        side = str(row["Side"]).upper().strip()
        if side not in {"OVER", "UNDER"}:
            raise ValueError(f"Nieznana strona zakładu: {row['Side']}")
        win = outcome[f"{'Over' if side == 'OVER' else 'Under'} win probability"]
        lose = outcome[f"{'Under' if side == 'OVER' else 'Over'} win probability"]
        push = outcome["Push probability"]
        decisive = win + lose
        p_cond = win / decisive if decisive > 0 else 0.0
        odds = float(row["Odds"])
        vol_status = str(row.get("Volatility status", "")).upper()
        calibrated = vol_status.startswith("CALIBRATED") and not vol_status.startswith("NOT CALIBRATED")
        calculated.append({
            "Over win probability": outcome["Over win probability"],
            "Under win probability": outcome["Under win probability"],
            "Push probability": push,
            "Model probability": p_cond,
            "Implied probability": 1.0 / odds,
            "Fair odds": 1.0 / p_cond if p_cond > 0 else math.inf,
            "Edge (pp)": (p_cond - 1.0 / odds) * 100.0,
            "EV / 1u": win * (odds - 1.0) - lose,
            "Distribution": outcome["Distribution"],
            "Probability status": "CALIBRATED INPUT — verify backtest scope" if calibrated
                else "NOT CALIBRATED — volatility input is not verified",
        })
    result = pd.DataFrame(calculated, index=d.index)
    for col in result.columns:
        d[col] = result[col]
    if "Data status" not in d.columns:
        d["Data status"] = "UNVERIFIED — imported line and odds"
    return d.sort_values(["EV / 1u", "Edge (pp)"], ascending=False)


def backtest_metrics(df):
    """Descriptive projection errors only; this function does not fit/calibrate a model."""
    if not {"Actual", "Projection"}.issubset(df.columns):
        raise ValueError("Plik musi zawierać Actual i Projection.")
    d = df.copy()
    d["Error"] = pd.to_numeric(d["Projection"], errors="coerce") - pd.to_numeric(d["Actual"], errors="coerce")
    d = d.dropna(subset=["Error"])
    return {"N": len(d), "MAE": d["Error"].abs().mean(),
            "RMSE": np.sqrt((d["Error"] ** 2).mean()), "Bias": d["Error"].mean()}, d
