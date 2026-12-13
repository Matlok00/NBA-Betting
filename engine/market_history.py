"""Historical sportsbook-line validation for walk-forward NBA prop forecasts.

The importer accepts only timestamped pregame quotes. A quote is joined to an
out-of-sample forecast by exact player, event, and market identifiers. Synthetic
or post-tip lines are rejected; duplicate snapshots resolve to the latest
pre-tip quote per bookmaker/player/event/market.
"""
import math
import numpy as np
import pandas as pd

MARKET_HISTORY_VERSION = 2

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
    frame["PLAYER_ID"] = frame["PLAYER_ID"].fillna("").astype(str).str.strip()
    frame["EVENT_ID"] = frame["EVENT_ID"].fillna("").astype(str).str.strip()
    frame["Market"] = frame["Market"].fillna("").astype(str).str.upper().str.strip().str.strip()
    frame["Bookmaker"] = frame["Bookmaker"].fillna("").astype(str).str.strip()
    frame["Line"] = pd.to_numeric(frame["Line"], errors="coerce")
    frame["OverOdds"] = pd.to_numeric(frame["OverOdds"], errors="coerce")
    frame["UnderOdds"] = pd.to_numeric(frame["UnderOdds"], errors="coerce")
    frame["GAME_START_UTC"] = pd.to_datetime(frame["GAME_START_UTC"], utc=True, errors="coerce")
    frame["CAPTURED_AT_UTC"] = pd.to_datetime(frame["CAPTURED_AT_UTC"], utc=True, errors="coerce")

    valid = (
        frame["PLAYER_ID"].ne("") & frame["EVENT_ID"].ne("")
        & frame["Bookmaker"].ne("") & frame["Market"].isin(VALID_MARKETS)
        & frame["Line"].notna() & frame["Line"].ge(0)
        & frame["OverOdds"].notna() & frame["OverOdds"].gt(1.0) & frame["OverOdds"].le(1000)
        & frame["UnderOdds"].notna() & frame["UnderOdds"].gt(1.0) & frame["UnderOdds"].le(1000)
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
    frame["Market"] = frame["Market"].astype(str).str.upper()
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
        metrics.append({
            "Market": market, "Bookmaker": bookmaker,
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
