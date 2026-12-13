"""Out-of-sample probability reliability diagnostics.

Uses walk-forward forecasts and synthetic half-point thresholds around each
forecast. These thresholds are diagnostic scenarios, NOT historical bookmaker
lines. Results must never be treated as market-specific betting calibration.
"""
import math
import numpy as np
import pandas as pd

from .model import outcome_probabilities, COUNT_MARKETS, COMPOSITE_MARKETS

MARKETS = COUNT_MARKETS | COMPOSITE_MARKETS
OFFSETS_SD = (-0.5, 0.0, 0.5)


def evaluate_probability_reliability(forecasts, min_forecasts=100, bins=10):
    """Evaluate probability reliability on OOS forecast rows at synthetic lines.

    For each player-game forecast, evaluate three half-point thresholds located
    around the forecast mean (-0.5 SD, mean, +0.5 SD). Since thresholds are
    generated without looking at the actual result, this is a valid diagnostic
    of distribution shape, but it is not equivalent to calibration at real
    sportsbook lines.
    """
    required = {"Market", "Projection", "Predicted SD", "Actual", "PLAYER_ID", "EVENT_ID"}
    if forecasts is None or forecasts.empty or not required.issubset(forecasts.columns):
        return pd.DataFrame(), pd.DataFrame()

    frame = forecasts.copy()
    for col in ("Projection", "Predicted SD", "Actual"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.dropna(subset=["Projection", "Predicted SD", "Actual", "PLAYER_ID", "EVENT_ID"])
    frame = frame[
        frame["Market"].astype(str).isin(MARKETS)
        & frame["Projection"].ge(0)
        & frame["Predicted SD"].gt(0)
    ].copy()
    if frame.empty:
        return pd.DataFrame(), pd.DataFrame()

    scenarios = []
    for _, row in frame.iterrows():
        market = str(row["Market"])
        projection = float(row["Projection"])
        sd = float(row["Predicted SD"])
        actual = float(row["Actual"])
        for offset in OFFSETS_SD:
            target = projection + offset * sd
            # Half-point thresholds avoid push outcomes for integer-count stats.
            line = math.floor(max(0.0, target)) + 0.5
            try:
                outcome = outcome_probabilities(market, projection, sd, line)
            except (ValueError, OverflowError):
                continue
            over = float(outcome["Over win probability"])
            under = float(outcome["Under win probability"])
            decisive = over + under
            if decisive <= 0 or not math.isfinite(decisive):
                continue
            probability = min(1.0, max(0.0, over / decisive))
            observed = 1.0 if actual > line else 0.0
            scenarios.append({
                "PLAYER_ID": str(row["PLAYER_ID"]),
                "EVENT_ID": str(row["EVENT_ID"]),
                "Market": market,
                "Threshold offset SD": offset,
                "Synthetic line": line,
                "Predicted OVER probability": probability,
                "Observed OVER": observed,
            })

    scenario_frame = pd.DataFrame(scenarios)
    if scenario_frame.empty:
        return scenario_frame, pd.DataFrame()

    metric_rows = []
    for market, group in scenario_frame.groupby("Market"):
        p = group["Predicted OVER probability"].to_numpy(dtype=float)
        y = group["Observed OVER"].to_numpy(dtype=float)
        n = len(group)
        unique_forecasts = group[["PLAYER_ID", "EVENT_ID"]].drop_duplicates().shape[0]
        clipped = np.clip(p, 1e-6, 1 - 1e-6)
        brier = float(np.mean((p - y) ** 2))
        log_loss = float(-np.mean(y * np.log(clipped) + (1 - y) * np.log(1 - clipped)))
        prevalence = float(np.mean(y))
        baseline_brier = prevalence * (1.0 - prevalence)
        brier_skill = (
            (baseline_brier - brier) / baseline_brier
            if baseline_brier > 0 else math.nan
        )
        edges = np.linspace(0.0, 1.0, int(max(2, bins)) + 1)
        ece = 0.0
        nonempty_bins = 0
        for index in range(len(edges) - 1):
            mask = (p >= edges[index]) & (
                p <= edges[index + 1] if index == len(edges) - 2 else p < edges[index + 1]
            )
            if not np.any(mask):
                continue
            nonempty_bins += 1
            ece += float(np.mean(mask)) * abs(float(np.mean(p[mask])) - float(np.mean(y[mask])))
        status = (
            "RESEARCH ONLY — SYNTHETIC THRESHOLDS; NOT BOOKMAKER CALIBRATED"
            if unique_forecasts >= int(min_forecasts)
            else f"INSUFFICIENT OOS FORECASTS — {unique_forecasts}/{int(min_forecasts)}"
        )
        metric_rows.append({
            "Market": market,
            "Unique OOS player-games": int(unique_forecasts),
            "Synthetic threshold scenarios": int(n),
            "Brier score": brier,
            "Brier skill vs prevalence": brier_skill,
            "Log loss": log_loss,
            "Expected calibration error": float(ece),
            "Non-empty reliability bins": int(nonempty_bins),
            "Observed OVER rate": prevalence,
            "Mean predicted OVER probability": float(np.mean(p)),
            "Probability validation status": status,
        })

    return scenario_frame, pd.DataFrame(metric_rows).sort_values("Market").reset_index(drop=True)
