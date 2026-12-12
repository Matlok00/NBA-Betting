"""Transparent NBA player projection helpers.

The first version deliberately uses only fields supplied by the data adapters.
It does not invent tracking metrics (potential assists, rebound chances or
defender shot-profile data). Missing matchup inputs are reported as unavailable.
"""
import math
import pandas as pd

MARKETS = ["PTS", "REB", "AST", "3PM"]


def _number(row, key, default=None):
    value = row.get(key, default)
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def _weighted(season_value, recent_value, recent_weight=0.40):
    if season_value is None and recent_value is None:
        return None
    if season_value is None:
        return recent_value
    if recent_value is None:
        return season_value
    return (1 - recent_weight) * season_value + recent_weight * recent_value


def build_player_projections(player_stats, recent_stats=None, team_stats=None,
                             opponent_by_team=None, recent_weight=0.40):
    """Return one row per player/market with projection and auditable inputs.

    This is a baseline MVP, not a calibrated betting probability model.
    Minutes are estimated from season/recent minutes. Pace adjustment is
    modest and only applied when both team and opponent pace are available.
    """
    if player_stats is None or player_stats.empty:
        return pd.DataFrame()

    recent_stats = recent_stats if recent_stats is not None else pd.DataFrame()
    team_stats = team_stats if team_stats is not None else pd.DataFrame()
    opponent_by_team = opponent_by_team or {}

    recent_lookup = {}
    if not recent_stats.empty and "PLAYER_ID" in recent_stats.columns:
        recent_lookup = {str(r["PLAYER_ID"]): r for _, r in recent_stats.iterrows()}

    team_lookup = {}
    if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns:
        team_lookup = {str(r["TEAM_ABBREVIATION"]): r for _, r in team_stats.iterrows()}

    league_pace = pd.to_numeric(team_stats.get("PACE", pd.Series(dtype=float)), errors="coerce").mean()
    league_def = pd.to_numeric(team_stats.get("DEF_RATING", pd.Series(dtype=float)), errors="coerce").mean()
    output = []

    for _, player in player_stats.iterrows():
        pid = str(player.get("PLAYER_ID", ""))
        recent = recent_lookup.get(pid, {})
        team = str(player.get("TEAM_ABBREVIATION", ""))
        opponent = opponent_by_team.get(team, "")
        if opponent_by_team and team not in opponent_by_team:
            continue
        team_row = team_lookup.get(team, {})
        opp_row = team_lookup.get(str(opponent), {})

        season_min = _number(player, "MIN")
        recent_min = _number(recent, "MIN") if hasattr(recent, "get") else None
        projected_min = _weighted(season_min, recent_min, recent_weight)
        if projected_min is None or projected_min <= 0:
            continue

        pace_factor = 1.0
        team_pace = _number(team_row, "PACE") if hasattr(team_row, "get") else None
        opp_pace = _number(opp_row, "PACE") if hasattr(opp_row, "get") else None
        if team_pace and opp_pace and league_pace and league_pace > 0:
            pace_factor = max(0.94, min(1.06, ((team_pace + opp_pace) / 2) / league_pace))

        opponent_def = _number(opp_row, "DEF_RATING") if hasattr(opp_row, "get") else None
        defense_factor = 1.0
        if opponent_def is not None and league_def and league_def > 0:
            # Higher opponent DEF_RATING means weaker defense; keep adjustment conservative.
            defense_factor = max(0.96, min(1.04, 1 + (opponent_def - league_def) / league_def * 0.20))

        for market, col in [("PTS", "PTS"), ("REB", "REB"), ("AST", "AST"), ("3PM", "FG3M")]:
            season_rate = _number(player, col)
            recent_rate = _number(recent, col) if hasattr(recent, "get") else None
            blended_rate = _weighted(season_rate, recent_rate, recent_weight)
            if blended_rate is None:
                continue
            # Per-minute production scaled to the projected minutes, then adjusted for pace.
            base = blended_rate
            if season_min and recent_min and recent_rate is not None:
                season_per_min = season_rate / season_min if season_rate is not None and season_min else None
                recent_per_min = recent_rate / recent_min if recent_min else None
                per_min = _weighted(season_per_min, recent_per_min, recent_weight)
                if per_min is not None:
                    base = per_min * projected_min
            elif season_min:
                base = blended_rate * projected_min / season_min

            applied_defense = defense_factor if market == "PTS" else 1.0
            projection = base * pace_factor * applied_defense
            output.append({
                "Player": player.get("PLAYER_NAME", "Unknown"),
                "Team": team,
                "Opponent": opponent or "NOT MAPPED",
                "Market": market,
                "Season avg": round(season_rate, 2) if season_rate is not None else None,
                "Recent avg": round(recent_rate, 2) if recent_rate is not None else None,
                "Projected minutes": round(projected_min, 1),
                "Baseline": round(base, 2),
                "Pace factor": round(pace_factor, 3),
                "Opponent defense factor": round(applied_defense, 3) if market == "PTS" else "NOT APPLIED",
                "Projection": round(projection, 2),
                "Data status": "PARTIALLY VERIFIED — baseline + recent stats; tracking/matchup detail unavailable",
                "Model note": "Uncalibrated projection; no bookmaker line or probability inferred."
            })

    return pd.DataFrame(output).sort_values(["Market", "Projection"], ascending=[True, False]) if output else pd.DataFrame()
