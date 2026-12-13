"""Transparent pre-line shortlist ranking.

This ranks matchup/context candidates, not bets. Without a real bookmaker line
and odds it cannot claim edge or recommend an OVER/UNDER wager.
"""
import math
import pandas as pd

BASE_MARKETS = {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK"}


def _number(value, default=None):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def build_candidate_shortlist(projections, limit=10, max_per_player=2):
    if projections is None or projections.empty:
        return pd.DataFrame()
    required = {"Player", "Team", "Opponent", "Market", "Projection", "Eligible"}
    if not required.issubset(projections.columns):
        return pd.DataFrame()
    frame = projections.copy()
    frame = frame[
        frame["Eligible"].fillna(False).astype(bool)
        & frame["Market"].astype(str).isin(BASE_MARKETS)
    ].copy()
    if frame.empty:
        return pd.DataFrame()

    rows = []
    for _, row in frame.iterrows():
        matchup = _number(row.get("Matchup factor"))
        pace = _number(row.get("Pace factor"))
        matchup_applied = str(row.get("Matchup status", "")).upper() == "APPLIED"
        pace_applied = str(row.get("Pace status", "")).upper() == "APPLIED"
        minute_text = str(row.get("Minutes confidence", "")).upper()
        minute_score = 3.0 if minute_text.startswith("HIGH") else (
            2.0 if minute_text.startswith("MEDIUM") else (
                1.0 if minute_text.startswith("LOW") else 0.0
            )
        )
        quality_text = str(row.get("Projection quality", "")).upper()
        quality_score = 2.0 if quality_text.startswith("CONTEXTUAL") else (
            1.0 if quality_text.startswith(("PARTIAL", "LIMITED")) else 0.0
        )
        matchup_strength = abs(matchup - 1.0) * 100.0 if matchup is not None and matchup_applied else 0.0
        pace_strength = abs(pace - 1.0) * 50.0 if pace is not None and pace_applied else 0.0
        tracking_weight = _number(row.get("Tracking blend weight %"), 0.0) or 0.0
        tracking_games = int(_number(row.get("Tracking sample games"), 0.0) or 0)
        tracking_status = str(row.get("Tracking status", "NO TRACKING DATA"))
        tracking_score = min(1.0, max(0.0, tracking_weight / 50.0))
        score = (minute_score + quality_score + min(5.0, matchup_strength)
                 + min(2.0, pace_strength) + tracking_score)
        if matchup_applied and matchup is not None and matchup >= 1.01:
            direction = "OVER LEAN — MATCHUP"
        elif matchup_applied and matchup is not None and matchup <= 0.99:
            direction = "UNDER LEAN — MATCHUP"
        else:
            direction = "NO CLEAR DIRECTION"
        reasons = []
        if matchup_applied and matchup is not None:
            reasons.append(f"Team-level matchup factor {matchup:.3f}x")
        else:
            reasons.append("no verified matchup input")
        if pace_applied and pace is not None:
            reasons.append(f"pace factor {pace:.3f}x")
        else:
            reasons.append("pace unavailable")
        reasons.append(f"minutes confidence: {minute_text or 'NO DATA'}")
        reasons.append(f"projection quality: {quality_text or 'NO DATA'}")
        if tracking_weight > 0:
            reasons.append(
                f"{tracking_status}; tracking sample {tracking_games} GP; "
                f"tracking blend {tracking_weight:.1f}%"
            )
        else:
            reasons.append(f"tracking: {tracking_status}")
        sd = _number(row.get("Estimated SD"))
        rows.append({
            "Player": str(row["Player"]), "Team": str(row["Team"]),
            "Opponent": str(row["Opponent"]), "Market": str(row["Market"]),
            "Direction signal": direction,
            "Projection": _number(row.get("Projection")),
            "Model reference line": _number(row.get("Fair line")),
            "Estimated SD": sd,
            "Minutes": _number(row.get("Projected minutes")),
            "Minutes confidence": minute_text or "NO DATA",
            "Projection quality": quality_text or "NO DATA",
            "Matchup factor": matchup,
            "Pace factor": pace,
            "Tracking status": tracking_status,
            "Tracking sample games": tracking_games,
            "Tracking blend weight %": tracking_weight,
            "Context score": round(score, 3),
            "Candidate status": "TEAM-LEVEL PROXY — NO BOOKMAKER LINE" if matchup_applied
                else "LIMITED CONTEXT — NO BOOKMAKER LINE",
            "Why selected": "; ".join(reasons),
            "Volatility status": str(row.get("Volatility status", "NO DATA")),
        })
    ranked = pd.DataFrame(rows).sort_values(
        ["Context score", "Minutes", "Player"],
        ascending=[False, False, True]
    )
    selected = []
    counts = {}
    for _, row in ranked.iterrows():
        player = row["Player"]
        if counts.get(player, 0) >= int(max_per_player):
            continue
        selected.append(row)
        counts[player] = counts.get(player, 0) + 1
        if len(selected) >= max(1, int(limit)):
            break
    if not selected:
        return pd.DataFrame()
    return pd.DataFrame(selected).reset_index(drop=True)
