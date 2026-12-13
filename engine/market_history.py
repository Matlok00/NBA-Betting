"""Historical sportsbook-line validation for walk-forward NBA prop forecasts.

The importer accepts only timestamped pregame quotes. A quote is joined to an
out-of-sample forecast by exact player, event, and market identifiers. Synthetic
or post-tip lines are rejected; duplicate snapshots resolve to the latest
pre-tip quote per bookmaker/player/event/market.
"""
import math
import numpy as np
import pandas as pd

MARKET_HISTORY_VERSION = 5

REQUIRED_LINE_COLUMNS = {
    "PLAYER_ID", "EVENT_ID", "GAME_START_UTC", "CAPTURED_AT_UTC",
    "Market", "Line", "OverOdds", "UnderOdds", "Bookmaker",
}
FORECAST_KEYS = {"PLAYER_ID", "EVENT_ID", "Market", "Projection", "Predicted SD", "Actual"}
VALID_MARKETS = {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK", "PRA", "PR", "PA"}


def validate_historical_lines(lines):
    """Validate a CSV/DataFrame of timestamped bookmaker quotes.

    Returns (clean_lines, diagnostics). Quotes must be captured strictly before
    the scheduled game start. For repeated snapshots, retain the latest valid
    pregame quote per bookmaker/player/event/market.
    """
    empty = pd.DataFrame()
    if lines is None or not isinstance(lines, pd.DataFrame) or lines.empty:
        return empty, {"status": "NO DATA", "input_rows": 0, "valid_rows": 0,
                       "rejected_rows": 0, "errors": ["Brak wierszy z liniami."]}
    missing = sorted(REQUIRED_LINE_COLUMNS - set(lines.columns))
    if missing:
        return empty, {"status": "INVALID SCHEMA", "input_rows": len(lines),
                       "valid_rows": 0, "rejected_rows": len(lines),
                       "errors": ["Brak kolumn: " + ", ".join(missing)]}

    frame = lines.copy()
    null_tokens = {"", "nan", "none", "null", "<na>", "nat"}
    for column in ("PLAYER_ID", "EVENT_ID", "Bookmaker"):
        frame[column] = frame[column].fillna("").astype(str).str.strip()
        frame.loc[frame[column].str.lower().isin(null_tokens), column] = ""
    frame["Market"] = frame["Market"].fillna("").astype(str).str.upper().str.strip()
    frame["Line"] = pd.to_numeric(frame["Line"], errors="coerce")
    frame["OverOdds"] = pd.to_numeric(frame["OverOdds"], errors="coerce")
    frame["UnderOdds"] = pd.to_numeric(frame["UnderOdds"], errors="coerce")
    frame["GAME_START_UTC"] = pd.to_datetime(frame["GAME_START_UTC"], utc=True, errors="coerce")
    frame["CAPTURED_AT_UTC"] = pd.to_datetime(frame["CAPTURED_AT_UTC"], utc=True, errors="coerce")

    valid = (
        frame["PLAYER_ID"].ne("") & frame["EVENT_ID"].ne("")
        & frame["Bookmaker"].ne("") & frame["Market"].isin(VALID_MARKETS)
        & frame["Line"].notna() & np.isfinite(frame["Line"]) & frame["Line"].ge(0)
        & frame["OverOdds"].notna() & np.isfinite(frame["OverOdds"])
        & frame["OverOdds"].gt(1.0) & frame["OverOdds"].le(1000)
        & frame["UnderOdds"].notna() & np.isfinite(frame["UnderOdds"])
        & frame["UnderOdds"].gt(1.0) & frame["UnderOdds"].le(1000)
        & frame["GAME_START_UTC"].notna() & frame["CAPTURED_AT_UTC"].notna()
        & frame["CAPTURED_AT_UTC"].lt(frame["GAME_START_UTC"])
    )
    rejected = int((~valid).sum())
    frame = frame.loc[valid].copy()
    if frame.empty:
        return frame, {"status": "NO VALID PREGAME LINES", "input_rows": len(lines),
                       "valid_rows": 0, "rejected_rows": rejected,
                       "errors": ["Odrzucono wszystkie wiersze: wymagane są poprawne identyfikatory, rynek, linia, kurs i znacznik czasu sprzed rozpoczęcia meczu."]}
    keys = ["PLAYER_ID", "EVENT_ID", "Market", "Bookmaker"]
    frame = frame.sort_values("CAPTURED_AT_UTC").drop_duplicates(keys, keep="last")
    frame["GAME_DATE"] = frame["GAME_START_UTC"].dt.strftime("%Y-%m-%d")
    return frame.reset_index(drop=True), {
        "status": "OK" if rejected == 0 else "PARTIAL",
        "input_rows": int(len(lines)), "valid_rows": int(len(frame)),
        "rejected_rows": rejected,
        "bookmakers": sorted(frame["Bookmaker"].unique().tolist()),
        "markets": sorted(frame["Market"].unique().tolist()),
        "latest_quote_rule": "LATEST VALID PRE-GAME SNAPSHOT PER BOOKMAKER/PLAYER/EVENT/MARKET",
        "errors": [],
    }


def _binary_probability_metrics(probabilities, outcomes, bins=10):
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-6, 1 - 1e-6)
    y = np.asarray(outcomes, dtype=float)
    if len(p) == 0 or len(p) != len(y):
        return {"brier": math.nan, "log_loss": math.nan, "ece": math.nan}
    edges = np.linspace(0.0, 1.0, int(max(2, bins)) + 1)
    ece = 0.0
    for i in range(len(edges) - 1):
        mask = (p >= edges[i]) & (p <= edges[i + 1] if i == len(edges) - 2 else p < edges[i + 1])
        if mask.any():
            ece += float(mask.mean()) * abs(float(p[mask].mean()) - float(y[mask].mean()))
    return {"brier": float(np.mean((p-y)**2)), "log_loss": float(-np.mean(y*np.log(p)+(1-y)*np.log(1-p))), "ece": float(ece)}


def _fit_platt_scaling(probabilities, outcomes, max_iter=100):
    p = np.clip(np.asarray(probabilities, dtype=float), 1e-5, 1 - 1e-5)
    y = np.asarray(outcomes, dtype=float)
    if len(p) < 2 or len(np.unique(y)) < 2:
        return None
    x = np.log(p / (1.0-p))
    intercept, slope = 0.0, 1.0
    for _ in range(int(max_iter)):
        z = np.clip(intercept + slope*x, -30, 30)
        q = 1.0 / (1.0 + np.exp(-z))
        w = np.maximum(q*(1.0-q), 1e-8)
        g0, g1 = float(np.sum(q-y)), float(np.sum((q-y)*x))
        h00, h01, h11 = float(np.sum(w)), float(np.sum(w*x)), float(np.sum(w*x*x))
        determinant = h00*h11-h01*h01
        if not math.isfinite(determinant) or determinant <= 1e-12:
            return None
        step0 = (h11*g0-h01*g1)/determinant
        step1 = (h00*g1-h01*g0)/determinant
        next_intercept, next_slope = intercept-step0, slope-step1
        if not math.isfinite(next_intercept+next_slope):
            return None
        if abs(next_intercept-intercept)+abs(next_slope-slope) < 1e-7:
            intercept, slope = next_intercept, next_slope
            break
        intercept, slope = next_intercept, next_slope
    return {"intercept": float(intercept), "slope": float(slope)}


def _chronological_calibration_holdout(group, bins=10, min_train=200, min_test=100, min_train_dates=20, min_test_dates=10):
    decisive = group.dropna(subset=["Observed OVER", "GAME_DATE"]).copy()
    dates = sorted(decisive["GAME_DATE"].astype(str).unique())
    if len(dates) < 2:
        return {"Calibration train N": len(decisive), "Calibration holdout N": 0, "Calibration holdout status": "INSUFFICIENT DISTINCT DATES"}
    split = max(1, min(len(dates)-1, int(math.floor(len(dates)*0.60))))
    train_dates, test_dates = set(dates[:split]), set(dates[split:])
    train = decisive[decisive["GAME_DATE"].astype(str).isin(train_dates)]
    test = decisive[decisive["GAME_DATE"].astype(str).isin(test_dates)]
    base = {"Calibration train N": int(len(train)), "Calibration holdout N": int(len(test)), "Calibration train last date": max(train_dates), "Calibration holdout first date": min(test_dates)}
    base["Calibration train dates"] = int(len(train_dates))
    base["Calibration holdout dates"] = int(len(test_dates))
    if (len(train) < min_train or len(test) < min_test
            or len(train_dates) < min_train_dates or len(test_dates) < min_test_dates):
        return {**base, "Calibration holdout status":
                f"INSUFFICIENT CHRONOLOGICAL SAMPLE — TRAIN {len(train)}/{min_train} ON {len(train_dates)}/{min_train_dates} DATES; "
                f"HOLDOUT {len(test)}/{min_test} ON {len(test_dates)}/{min_test_dates} DATES"}
    fitted = _fit_platt_scaling(train["Predicted OVER probability"], train["Observed OVER"])
    if fitted is None:
        return {**base, "Calibration holdout status": "CALIBRATION FIT FAILED — BOTH OUTCOMES REQUIRED"}
    p = np.clip(test["Predicted OVER probability"].to_numpy(dtype=float), 1e-5, 1-1e-5)
    y = test["Observed OVER"].to_numpy(dtype=float)
    x = np.log(p/(1-p))
    calibrated = 1.0/(1.0+np.exp(-np.clip(fitted["intercept"]+fitted["slope"]*x, -30, 30)))
    raw = _binary_probability_metrics(p, y, bins)
    cal = _binary_probability_metrics(calibrated, y, bins)
    improvement = (raw["brier"]-cal["brier"])/raw["brier"]*100 if raw["brier"] > 0 else math.nan
    improved = math.isfinite(improvement) and improvement > 0 and cal["ece"] <= raw["ece"]+0.01
    return {**base, "Platt intercept (train only)": fitted["intercept"], "Platt slope (train only)": fitted["slope"], "Holdout raw Brier": raw["brier"], "Holdout calibrated Brier": cal["brier"], "Holdout Brier improvement %": improvement, "Holdout raw log loss": raw["log_loss"], "Holdout calibrated log loss": cal["log_loss"], "Holdout raw ECE": raw["ece"], "Holdout calibrated ECE": cal["ece"], "Calibration holdout status": "HOLDOUT IMPROVEMENT — RESEARCH ONLY; NOT DEPLOYABLE" if improved else "NO VERIFIED HOLDOUT IMPROVEMENT — NOT DEPLOYABLE"}

def evaluate_historical_line_reliability(forecasts, lines, min_forecasts=100, bins=10):
    """Evaluate forecast probabilities at actual archived pregame sportsbook lines.

    Push outcomes are excluded from binary calibration metrics and reported
    separately. EV uses the recorded decimal odds and push refund convention.
    No market-specific calibrated status is emitted by this diagnostic alone.
    """
    if forecasts is None or forecasts.empty or not FORECAST_KEYS.issubset(forecasts.columns):
        return pd.DataFrame(), pd.DataFrame(), {"status": "NO FORECASTS", "matched": 0}
    clean, line_meta = validate_historical_lines(lines)
    if clean.empty:
        return pd.DataFrame(), pd.DataFrame(), {**line_meta, "matched": 0}
    from .model import outcome_probabilities

    frame = forecasts.copy()
    frame["PLAYER_ID"] = frame["PLAYER_ID"].fillna("").astype(str).str.strip()
    frame["EVENT_ID"] = frame["EVENT_ID"].fillna("").astype(str).str.strip()
    frame["Market"] = frame["Market"].astype(str).str.upper().str.strip()
    if "GAME_DATE" in frame.columns:
        frame["GAME_DATE"] = pd.to_datetime(frame["GAME_DATE"], utc=True, errors="coerce").dt.strftime("%Y-%m-%d")
    else:
        return pd.DataFrame(), pd.DataFrame(), {**line_meta, "status": "INVALID FORECAST SCHEMA",
                                                "errors": ["Brak GAME_DATE w prognozach."], "matched": 0}
    for column in ("Projection", "Predicted SD", "Actual"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["Projection", "Predicted SD", "Actual", "GAME_DATE"])
    finite = np.isfinite(frame[["Projection", "Predicted SD", "Actual"]]).all(axis=1)
    frame = frame.loc[finite & frame["Predicted SD"].gt(0)].copy()
    forecast_keys = ["PLAYER_ID", "EVENT_ID", "Market", "GAME_DATE"]
    if frame.duplicated(forecast_keys).any():
        return pd.DataFrame(), pd.DataFrame(), {
            **line_meta, "status": "DUPLICATE FORECAST KEYS", "matched": 0,
            "errors": ["Prognozy zawierają powielone klucze zawodnik/mecz/rynek/data; dopasowanie zatrzymane."],
        }
    # Forecasts are player-game-market unique. If multiple quote sources exist,
    # each bookmaker is evaluated separately, never pooled as independent data.
    joined = frame.merge(clean, on=["PLAYER_ID", "EVENT_ID", "Market", "GAME_DATE"], how="inner",
                         suffixes=("", "_line"), validate="one_to_many")
    if joined.empty:
        return pd.DataFrame(), pd.DataFrame(), {**line_meta, "status": "NO MATCHING FORECASTS",
                                                "matched": 0}
    rows = []
    for _, row in joined.iterrows():
        try:
            outcome = outcome_probabilities(
                row["Market"], float(row["Projection"]), float(row["Predicted SD"]), float(row["Line"])
            )
            over = float(outcome["Over win probability"])
            under = float(outcome["Under win probability"])
            push = float(outcome.get("Push probability", 0.0))
            decisive = over + under
            if decisive <= 0 or not math.isfinite(decisive):
                continue
            p_over = min(1.0, max(0.0, over / decisive))
            actual = float(row["Actual"])
            line = float(row["Line"])
            observed = 1 if actual > line else 0 if actual < line else None
            over_odds = float(row["OverOdds"])
            under_odds = float(row["UnderOdds"])
            ev_over = over * (over_odds - 1.0) - under
            ev_under = under * (under_odds - 1.0) - over
            rows.append({
                "PLAYER_ID": row["PLAYER_ID"], "EVENT_ID": row["EVENT_ID"],
                "GAME_DATE": row["GAME_DATE"], "Market": row["Market"],
                "Bookmaker": row["Bookmaker"], "Line": line,
                "OverOdds": over_odds, "UnderOdds": under_odds,
                "Actual": actual, "Predicted OVER probability": p_over,
                "Observed OVER": observed, "Push probability": push,
                "OVER EV / 1u": ev_over, "UNDER EV / 1u": ev_under,
            })
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
    detail = pd.DataFrame(rows)
    if detail.empty:
        return detail, pd.DataFrame(), {**line_meta, "status": "NO USABLE MATCHES", "matched": 0}
    metrics = []
    edges = np.linspace(0.0, 1.0, int(max(2, bins)) + 1)
    for (market, bookmaker), group in detail.groupby(["Market", "Bookmaker"]):
        decisive = group.dropna(subset=["Observed OVER"])
        p = decisive["Predicted OVER probability"].to_numpy(dtype=float)
        y = decisive["Observed OVER"].to_numpy(dtype=float)
        if len(p):
            clipped = np.clip(p, 1e-6, 1 - 1e-6)
            brier = float(((p - y) ** 2).mean())
            log_loss = float(-(y * np.log(clipped) + (1-y) * np.log(1-clipped)).mean())
            ece = 0.0
            nonempty = 0
            for i in range(len(edges)-1):
                mask = (p >= edges[i]) & (p <= edges[i+1] if i == len(edges)-2 else p < edges[i+1])
                if mask.any():
                    nonempty += 1
                    ece += float(mask.mean()) * abs(float(p[mask].mean()) - float(y[mask].mean()))
        else:
            brier = log_loss = ece = math.nan
            nonempty = 0
        n = len(decisive)
        holdout = _chronological_calibration_holdout(group, bins=bins)
        metrics.append({
            "Market": market, "Bookmaker": bookmaker,
            **holdout,
            "Matched quotes": int(len(group)), "Decisive outcomes": int(n),
            "Pushes": int(group["Observed OVER"].isna().sum()),
            "Brier score": brier, "Log loss": log_loss,
            "Expected calibration error": ece,
            "Mean predicted OVER probability": float(p.mean()) if n else math.nan,
            "Observed OVER rate": float(y.mean()) if n else math.nan,
            "Mean OVER EV / 1u": float(group["OVER EV / 1u"].mean()),
            "Mean UNDER EV / 1u": float(group["UNDER EV / 1u"].mean()),
            "Validation status": (
                "RESEARCH ONLY — NEEDS INDEPENDENT HOLDOUT"
                if n >= int(min_forecasts) else f"INSUFFICIENT MATCHED OUTCOMES — {n}/{int(min_forecasts)}"
            ),
        })
    return detail, pd.DataFrame(metrics).sort_values(["Market", "Bookmaker"]).reset_index(drop=True), {
        **line_meta, "status": "RESEARCH ONLY — HISTORICAL LINES MATCHED",
        "matched": int(len(detail)), "bookmakers_evaluated": sorted(detail["Bookmaker"].unique().tolist()),
    }
