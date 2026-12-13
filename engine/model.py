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
    """Evaluate every supplied row and retain invalid rows with explicit diagnostics.

    Missing or malformed inputs are never silently dropped. Valid rows receive
    model probabilities/EV; invalid rows remain visible with NaN calculations
    and a row-level Calculation status.
    """
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("Brakuje wymaganych kolumn: " + ", ".join(missing))
    d = df.copy().reset_index(drop=True)
    numeric_columns = ["Line", "Odds", "Projection", "StdDev"]
    for column in numeric_columns:
        d[column] = pd.to_numeric(d[column], errors="coerce")

    calculated = []
    for _, row in d.iterrows():
        issues = []
        values = {}
        for column in numeric_columns:
            value = row.get(column)
            if pd.isna(value) or not math.isfinite(float(value)):
                issues.append(f"brak lub nieprawidłowa wartość: {column}")
            else:
                values[column] = float(value)

        if "Odds" in values and values["Odds"] <= 1:
            issues.append("kurs musi być większy niż 1.00")
        if "StdDev" in values and values["StdDev"] <= 0:
            issues.append("SD musi być dodatnie")
        if "Projection" in values and values["Projection"] < 0:
            issues.append("projekcja nie może być ujemna")
        if "Line" in values and values["Line"] < 0:
            issues.append("linia nie może być ujemna")

        market = str(row.get("Market", "")).upper().strip()
        side = str(row.get("Side", "")).upper().strip()
        if market not in COUNT_MARKETS and market not in COMPOSITE_MARKETS:
            issues.append(f"nieobsługiwany rynek: {market or 'PUSTY'}")
        if side not in {"OVER", "UNDER"}:
            issues.append(f"nieprawidłowa strona: {side or 'PUSTA'}")

        result = {
            "Over win probability": math.nan,
            "Under win probability": math.nan,
            "Push probability": math.nan,
            "Model probability": math.nan,
            "Implied probability": math.nan,
            "Fair odds": math.nan,
            "Edge (pp)": math.nan,
            "EV / 1u": math.nan,
            "Distribution": "NOT CALCULATED",
            "Probability status": "NOT CALCULATED — INVALID ROW",
            "Calculation status": "INVALID — " + "; ".join(issues) if issues else "VALID",
        }
        if not issues:
            try:
                outcome = outcome_probabilities(
                    market, values["Projection"], values["StdDev"], values["Line"]
                )
                win = outcome[f"{'Over' if side == 'OVER' else 'Under'} win probability"]
                lose = outcome[f"{'Under' if side == 'OVER' else 'Over'} win probability"]
                push = outcome["Push probability"]
                decisive = win + lose
                probability = win / decisive if decisive > 0 else 0.0
                odds = values["Odds"]
                vol_status = str(row.get("Volatility status", "")).upper()
                calibrated = (
                    vol_status.startswith("CALIBRATED")
                    and not vol_status.startswith("NOT CALIBRATED")
                )
                result.update({
                    "Over win probability": outcome["Over win probability"],
                    "Under win probability": outcome["Under win probability"],
                    "Push probability": push,
                    "Model probability": probability,
                    "Implied probability": 1.0 / odds,
                    "Fair odds": 1.0 / probability if probability > 0 else math.inf,
                    "Edge (pp)": (probability - 1.0 / odds) * 100.0,
                    "EV / 1u": win * (odds - 1.0) - lose,
                    "Distribution": outcome["Distribution"],
                    "Probability status": (
                        "CALIBRATED INPUT — verify backtest scope" if calibrated
                        else "NOT CALIBRATED — volatility input is not verified"
                    ),
                    "Calculation status": "VALID",
                })
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                result["Calculation status"] = "INVALID — " + str(exc)
        calculated.append(result)

    result_frame = pd.DataFrame(calculated, index=d.index)
    for column in result_frame.columns:
        d[column] = result_frame[column]
    if "Data status" not in d.columns:
        d["Data status"] = "UNVERIFIED — imported line and odds"
    d["_calculation_order"] = d["Calculation status"].eq("VALID").astype(int)
    d = d.sort_values(
        ["_calculation_order", "EV / 1u", "Edge (pp)"],
        ascending=[False, False, False], na_position="last"
    )
    return d.drop(columns="_calculation_order").reset_index(drop=True)


def backtest_metrics(df):
    """Descriptive projection errors only; this function does not fit/calibrate a model."""
    if not {"Actual", "Projection"}.issubset(df.columns):
        raise ValueError("Plik musi zawierać Actual i Projection.")
    d = df.copy()
    d["Error"] = pd.to_numeric(d["Projection"], errors="coerce") - pd.to_numeric(d["Actual"], errors="coerce")
    d = d.dropna(subset=["Error"])
    return {"N": len(d), "MAE": d["Error"].abs().mean(),
            "RMSE": np.sqrt((d["Error"] ** 2).mean()), "Bias": d["Error"].mean()}, d
