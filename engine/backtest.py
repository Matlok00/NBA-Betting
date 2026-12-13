"""Chronological walk-forward validation for NBA player prop projections.

Every game prediction uses only that player's earlier games. Volatility scaling
uses only forecast errors observed before the target game date. This is a
historical baseline validator, not a proof of betting profitability.
"""
import math
import numpy as np
import pandas as pd

BASE_MARKETS = {
    "PTS": "PTS", "REB": "REB", "AST": "AST", "3PM": "FG3M",
    "FGA": "FGA", "STL": "STL", "BLK": "BLK",
}
COMPOSITES = {"PRA": ("PTS", "REB", "AST"), "PR": ("PTS", "REB"), "PA": ("PTS", "AST")}
Z80 = 1.2815515655
Z90 = 1.644853627


def _finite_series(frame, column):
    if column not in frame.columns:
        return pd.Series(dtype=float)
    values = pd.to_numeric(frame[column], errors="coerce")
    return values[np.isfinite(values)]


def _market_history(history, market):
    if market in BASE_MARKETS:
        return _finite_series(history, BASE_MARKETS[market])
    components = COMPOSITES.get(market)
    if not components or not all(c in history.columns for c in components):
        return pd.Series(dtype=float)
    frame = history[list(components)].apply(pd.to_numeric, errors="coerce")
    return frame.sum(axis=1, min_count=len(components)).dropna()


def _project_from_history(history, market, window):
    """Estimate per-minute production and minutes from prior games only."""
    sample = history.tail(window).copy()
    if "MIN" not in sample:
        return None
    minutes = _finite_series(sample, "MIN")
    if len(minutes) < 2:
        return None
    stat_values = _market_history(sample, market)
    paired = pd.concat([minutes.rename("MIN"), stat_values.rename("STAT")], axis=1).dropna()
    paired = paired[paired["MIN"] > 0]
    if len(paired) < 2:
        return None
    last5 = paired.tail(5)
    rate10 = paired["STAT"].sum() / paired["MIN"].sum()
    rate5 = last5["STAT"].sum() / last5["MIN"].sum()
    minute10 = paired["MIN"].mean()
    minute5 = last5["MIN"].mean()
    rate = 0.60 * rate10 + 0.40 * rate5
    projected_minutes = 0.60 * minute10 + 0.40 * minute5
    projection = max(0.0, rate * projected_minutes)
    outcome_values = paired["STAT"]
    base_sd = float(outcome_values.std(ddof=1)) if len(outcome_values) >= 2 else math.nan
    if not math.isfinite(base_sd) or base_sd <= 0:
        base_sd = max(0.5, math.sqrt(max(projection, 0.0)))
    else:
        base_sd = max(0.5, base_sd)
    return {
        "Projection": projection,
        "Projected minutes": projected_minutes,
        "Base SD": base_sd,
        "History games": int(len(paired)),
    }


def walk_forward_backtest(game_logs, min_history=5, window=10,
                          min_calibration_n=20):
    """Return (predictions, metrics) with strict date-ordered out-of-sample forecasts.

    All players' predictions on a given date are made before any actual result
    from that date is added to the calibration history. This prevents same-day
    leakage between teammates/opponents and future observations.
    """
    required = {"PLAYER_ID", "GAME_DATE", "EVENT_ID", "MIN"}
    if game_logs is None or game_logs.empty or not required.issubset(game_logs.columns):
        return pd.DataFrame(), pd.DataFrame()
    logs = game_logs.copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    logs["GAME_DATE"] = pd.to_datetime(logs["GAME_DATE"], utc=True, errors="coerce")
    logs["MIN"] = pd.to_numeric(logs["MIN"], errors="coerce")
    logs = logs.dropna(subset=["PLAYER_ID", "GAME_DATE", "MIN"])
    logs = logs[logs["MIN"] > 0].copy()
    logs = logs.sort_values(["GAME_DATE", "PLAYER_ID", "EVENT_ID"])
    if logs.empty:
        return pd.DataFrame(), pd.DataFrame()

    # Build paired composite values on the original rows, not from marginal averages.
    available = [m for m, c in BASE_MARKETS.items() if c in logs.columns]
    for market, components in COMPOSITES.items():
        if all(c in logs.columns for c in components):
            logs[market] = logs[list(components)].apply(
                pd.to_numeric, errors="coerce"
            ).sum(axis=1, min_count=len(components))
            available.append(market)

    calibration = {market: [] for market in available}
    predictions = []
    dates = sorted(logs["GAME_DATE"].dropna().unique())
    for game_date in dates:
        day = logs[logs["GAME_DATE"] == game_date]
        day_predictions = []
        for _, target in day.iterrows():
            player_history = logs[
                (logs["PLAYER_ID"] == target["PLAYER_ID"])
                & (logs["GAME_DATE"] < game_date)
            ].sort_values("GAME_DATE")
            if len(player_history) < int(min_history):
                continue
            for market in available:
                actual_col = BASE_MARKETS.get(market, market)
                actual = pd.to_numeric(pd.Series([target.get(actual_col)]), errors="coerce").iloc[0]
                if pd.isna(actual):
                    continue
                estimate = _project_from_history(player_history, market, int(window))
                if estimate is None or estimate["History games"] < int(min_history):
                    continue
                prior_errors = calibration[market]
                if len(prior_errors) >= int(min_calibration_n):
                    numerator = np.mean([err * err for err, _ in prior_errors])
                    denominator = np.mean([base * base for _, base in prior_errors])
                    scale = math.sqrt(numerator / denominator) if denominator > 0 else 1.0
                    scale = max(0.65, min(2.0, scale))
                    volatility_status = "CALIBRATED — PRIOR OOS RESIDUALS"
                else:
                    scale = 1.0
                    volatility_status = f"NOT CALIBRATED — {len(prior_errors)}/{int(min_calibration_n)} PRIOR OOS ERRORS"
                predicted_sd = estimate["Base SD"] * scale
                row = {
                    "PLAYER_ID": target["PLAYER_ID"],
                    "PLAYER_NAME": target.get("PLAYER_NAME", ""),
                    "TEAM_ABBREVIATION": target.get("TEAM_ABBREVIATION", ""),
                    "OPPONENT": target.get("OPPONENT", ""),
                    "EVENT_ID": target["EVENT_ID"],
                    "GAME_DATE": game_date,
                    "Market": market,
                    "Projection": estimate["Projection"],
                    "Actual": float(actual),
                    "Error": estimate["Projection"] - float(actual),
                    "Projected minutes": estimate["Projected minutes"],
                    "Actual minutes": float(target["MIN"]),
                    "Base SD": estimate["Base SD"],
                    "Predicted SD": predicted_sd,
                    "Calibration scale": scale,
                    "Calibration sample": len(prior_errors),
                    "Volatility status": volatility_status,
                    "History games": estimate["History games"],
                    "Absolute error": abs(estimate["Projection"] - float(actual)),
                    "Covered 80%": abs(estimate["Projection"] - float(actual)) <= Z80 * predicted_sd,
                    "Covered 90%": abs(estimate["Projection"] - float(actual)) <= Z90 * predicted_sd,
                }
                day_predictions.append(row)
        predictions.extend(day_predictions)
        # Only after all forecasts for this date are complete are today's errors
        # made available to forecasts on later dates.
        for row in day_predictions:
            calibration[row["Market"]].append(
                (row["Actual"] - row["Projection"], row["Base SD"])
            )

    forecast_frame = pd.DataFrame(predictions)
    if forecast_frame.empty:
        return forecast_frame, pd.DataFrame()
    metric_rows = []
    for market, group in forecast_frame.groupby("Market"):
        errors = group["Projection"] - group["Actual"]
        metric_rows.append({
            "Market": market,
            "N": int(len(group)),
            "MAE": float(errors.abs().mean()),
            "RMSE": float(np.sqrt(np.mean(errors ** 2))),
            "Bias": float(errors.mean()),
            "80% interval coverage": float(group["Covered 80%"].mean()),
            "90% interval coverage": float(group["Covered 90%"].mean()),
            "Average predicted SD": float(group["Predicted SD"].mean()),
            "Calibrated forecasts": int(group["Volatility status"].str.startswith("CALIBRATED").sum()),
            "Calibration coverage": float(group["Calibration sample"].ge(min_calibration_n).mean()),
        })
    return forecast_frame, pd.DataFrame(metric_rows).sort_values("Market").reset_index(drop=True)


def apply_empirical_volatility(projections, game_logs, as_of_date=None,
                               min_games=8, window=20):
    """Replace market-CV SD proxies with per-player game-log SD where supported.

    Composite SD is computed from paired per-game totals, preserving covariance.
    Only games strictly before as_of_date are eligible. This is empirical
    dispersion, not out-of-sample calibration.
    """
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy(), {
            "updated": 0, "players": 0, "status": "NO PROJECTIONS"
        }
    result = projections.copy()
    result["Volatility sample games"] = 0
    result["Volatility source"] = "MARKET CV PROXY / NO GAME-LOG SD"
    if game_logs is None or game_logs.empty or "PLAYER_ID" not in game_logs.columns:
        return result, {"updated": 0, "players": 0, "status": "NO GAME LOGS"}
    logs = game_logs.copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    if "GAME_DATE" in logs.columns:
        logs["GAME_DATE"] = pd.to_datetime(logs["GAME_DATE"], utc=True, errors="coerce")
        if as_of_date is not None:
            cutoff = pd.Timestamp(as_of_date)
            if cutoff.tzinfo is None:
                cutoff = cutoff.tz_localize("UTC")
            else:
                cutoff = cutoff.tz_convert("UTC")
            logs = logs[logs["GAME_DATE"] < cutoff]
        logs = logs.sort_values("GAME_DATE")
    grouped = {pid: group.tail(int(window)) for pid, group in logs.groupby("PLAYER_ID")}
    updated = 0
    updated_players = set()
    for index, row in result.iterrows():
        pid = str(row.get("Player ID", ""))
        player_logs = grouped.get(pid)
        if player_logs is None or player_logs.empty:
            continue
        market = str(row.get("Market", ""))
        if market in BASE_MARKETS:
            values = _finite_series(player_logs, BASE_MARKETS[market])
        elif market in COMPOSITES:
            components = COMPOSITES[market]
            if not all(c in player_logs.columns for c in components):
                continue
            component_frame = player_logs[list(components)].apply(pd.to_numeric, errors="coerce")
            values = component_frame.sum(axis=1, min_count=len(components)).dropna()
        else:
            continue
        values = values[np.isfinite(values)]
        n = len(values)
        if n < int(min_games):
            result.at[index, "Volatility sample games"] = n
            continue
        sd = float(values.std(ddof=1))
        if not math.isfinite(sd):
            continue
        result.at[index, "Estimated SD"] = round(max(0.5, sd), 2)
        result.at[index, "Volatility status"] = (
            f"HISTORICAL GAME-LOG SD — NOT OOS CALIBRATED (n={n})"
        )
        result.at[index, "Volatility sample games"] = n
        result.at[index, "Volatility source"] = "ESPN PAIRED PER-GAME LOGS"
        updated += 1
        updated_players.add(pid)
    return result, {
        "updated": int(updated), "players": int(len(updated_players)),
        "status": "PARTIAL" if updated else "INSUFFICIENT HISTORY",
        "min_games": int(min_games), "window": int(window),
        "as_of_date": str(as_of_date) if as_of_date is not None else "UNRESTRICTED",
    }
