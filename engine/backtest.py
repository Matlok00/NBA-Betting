"""Chronological walk-forward validation for NBA player prop projections.

Every game prediction uses only that player's earlier games. Volatility scaling
uses only forecast errors observed before the target game date. This is a
historical baseline validator, not a proof of betting profitability.
"""
import math
import numpy as np
import pandas as pd

from .minutes import project_minutes
from .projections import _rate_projection, _shot_opportunity_projection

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


def _aggregate_player_window(history):
    """Create the same per-game aggregate rows consumed by the live projection engine."""
    numeric = history.select_dtypes(include=["number"])
    if numeric.empty:
        return pd.Series(dtype=float)
    row = numeric.mean()
    row["GP"] = len(history)
    return row


def _project_from_history(history, market, window):
    """Replay the live rate/minutes/shot core using only games before the target date.

    Historical opponent pace/allowance, injury states and optical tracking are not
    reconstructed here; they are explicitly excluded from this player-only replay.
    """
    if history is None or history.empty or "MIN" not in history.columns:
        return None

    if market in COMPOSITES:
        components = COMPOSITES[market]
        estimates = [_project_from_history(history, component, window)
                     for component in components]
        if any(estimate is None for estimate in estimates):
            return None
        paired_values = _market_history(history, market)
        if len(paired_values) < 2:
            return None
        return {
            "Projection": sum(estimate["Projection"] for estimate in estimates),
            "Season baseline projection": sum(estimate["Season baseline projection"] for estimate in estimates),
            "Recent10 baseline projection": sum(estimate["Recent10 baseline projection"] for estimate in estimates),
            "Projected minutes": float(np.mean([x["Projected minutes"] for x in estimates])),
            "Base SD": max(0.5, float(paired_values.tail(window).std(ddof=1))),
            "History games": min(estimate["History games"] for estimate in estimates),
            "Projection method": "LIVE CORE COMPONENT REPLAY — PAIRED COMPOSITE OUTCOMES",
        }

    stat = BASE_MARKETS.get(market)
    if not stat or stat not in history.columns:
        return None
    valid = history.copy()
    for column in ("MIN", stat):
        valid[column] = pd.to_numeric(valid[column], errors="coerce")
    valid = valid.dropna(subset=["MIN", stat])
    valid = valid[valid["MIN"] > 0]
    if len(valid) < 2:
        return None

    season_row = _aggregate_player_window(valid)
    recent10 = _aggregate_player_window(valid.tail(10))
    recent5 = _aggregate_player_window(valid.tail(5))
    season_minutes = float(season_row["MIN"])
    min10, min5 = float(recent10["MIN"]), float(recent5["MIN"])
    gp10, gp5 = float(recent10["GP"]), float(recent5["GP"])
    minutes = project_minutes(
        season_minutes, min10, min5,
        float(season_row["GP"]), gp10, gp5
    )["projected_minutes"]
    if minutes is None or minutes <= 0:
        return None

    rate, _, _, _ = _rate_projection(
        season_row, recent10, recent5, stat,
        season_minutes, min10, min5, gp10, gp5
    )
    if rate is None or not math.isfinite(rate) or rate < 0:
        return None
    projection = rate * minutes
    # Transparent baselines isolate the value of the blended rate model from
    # a simple season-only or recent-10 per-minute estimate.
    season_baseline_rate = float(season_row[stat]) / season_minutes if season_minutes > 0 else math.nan
    recent10_baseline_rate = (
        float(recent10[stat]) / min10 if min10 > 0 and gp10 >= 3 else math.nan
    )
    season_baseline_projection = season_baseline_rate * minutes
    recent10_baseline_projection = recent10_baseline_rate * minutes
    method = "LIVE CORE RATE + MINUTES REPLAY"
    if market in {"PTS", "3PM", "FGA"}:
        shot = _shot_opportunity_projection(
            season_row, recent10, recent5, season_minutes, min10, min5,
            gp10, gp5, minutes
        )
        if shot.get("status") == "APPLIED — SHOT OPPORTUNITY DECOMPOSITION":
            shot_key = {"PTS": "Points from shots", "3PM": "Projected 3PM",
                        "FGA": "Projected FGA"}[market]
            projection = float(shot[shot_key])
            method = "LIVE CORE SHOT + RATE + MINUTES REPLAY"
        else:
            method += " — SHOT PROFILE FALLBACK"

    values = _finite_series(valid.tail(window), stat)
    sd = float(values.std(ddof=1)) if len(values) >= 2 else math.nan
    if not math.isfinite(sd) or sd <= 0:
        sd = max(0.5, math.sqrt(max(projection, 0.0)))
    return {
        "Projection": max(0.0, float(projection)),
        "Season baseline projection": max(0.0, float(season_baseline_projection)),
        "Recent10 baseline projection": (
            max(0.0, float(recent10_baseline_projection))
            if math.isfinite(recent10_baseline_projection) else math.nan
        ),
        "Projected minutes": float(minutes),
        "Base SD": max(0.5, sd),
        "History games": int(len(values)),
        "Projection method": method,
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
    duplicate_mask = logs.duplicated(["PLAYER_ID", "EVENT_ID"], keep="first")
    duplicate_rows_removed = int(duplicate_mask.sum())
    if duplicate_rows_removed:
        # Keep one canonical observation per player/game. Removing every member
        # of a duplicate group would silently erase valid games from the backtest.
        logs = logs.loc[~duplicate_mask].copy()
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
                    "Season baseline projection": estimate["Season baseline projection"],
                    "Recent10 baseline projection": estimate["Recent10 baseline projection"],
                    "Actual": float(actual),
                    "Error": estimate["Projection"] - float(actual),
                    "Season baseline error": estimate["Season baseline projection"] - float(actual),
                    "Recent10 baseline error": (
                        estimate["Recent10 baseline projection"] - float(actual)
                        if math.isfinite(estimate["Recent10 baseline projection"]) else math.nan
                    ),
                    "Projected minutes": estimate["Projected minutes"],
                    "Actual minutes": float(target["MIN"]),
                    "Base SD": estimate["Base SD"],
                    "Predicted SD": predicted_sd,
                    "Calibration scale": scale,
                    "Calibration sample": len(prior_errors),
                    "Volatility status": volatility_status,
                    "History games": estimate["History games"],
                    "Projection method": estimate.get("Projection method", "PLAYER-ONLY REPLAY"),
                    "Context replay status": "NOT REPLAYED — HISTORICAL OPPONENT / INJURY / TRACKING DATA UNAVAILABLE",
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
        season_errors = pd.to_numeric(group["Season baseline error"], errors="coerce").dropna()
        recent_errors = pd.to_numeric(group["Recent10 baseline error"], errors="coerce").dropna()
        model_mae = float(errors.abs().mean())
        season_mae = float(season_errors.abs().mean()) if not season_errors.empty else math.nan
        recent_mae = float(recent_errors.abs().mean()) if not recent_errors.empty else math.nan
        metric_rows.append({
            "Market": market,
            "N": int(len(group)),
            "MAE": model_mae,
            "RMSE": float(np.sqrt(np.mean(errors ** 2))),
            "Bias": float(errors.mean()),
            "Season baseline N": int(len(season_errors)),
            "Season baseline MAE": season_mae,
            "MAE improvement vs season %": (
                (season_mae - model_mae) / season_mae * 100.0
                if math.isfinite(season_mae) and season_mae > 0 else math.nan
            ),
            "Model beats season baseline %": (
                float((errors.abs().to_numpy() < season_errors.abs().to_numpy()).mean() * 100.0)
                if len(season_errors) == len(errors) and len(errors) else math.nan
            ),
            "Recent10 baseline N": int(len(recent_errors)),
            "Recent10 baseline MAE": recent_mae,
            "MAE improvement vs recent10 %": (
                (recent_mae - model_mae) / recent_mae * 100.0
                if math.isfinite(recent_mae) and recent_mae > 0 else math.nan
            ),
            "80% interval coverage": float(group["Covered 80%"].mean()),
            "90% interval coverage": float(group["Covered 90%"].mean()),
            "Average predicted SD": float(group["Predicted SD"].mean()),
            "Calibrated forecasts": int(group["Volatility status"].str.startswith("CALIBRATED").sum()),
            "Calibration coverage": float(group["Calibration sample"].ge(min_calibration_n).mean()),
            "Duplicate input rows removed": duplicate_rows_removed,
            "Replay scope": "LIVE CORE RATE/MINUTES/SHOT — NO HISTORICAL MATCHUP / INJURY / TRACKING",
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
