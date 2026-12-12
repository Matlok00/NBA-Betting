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
                             opponent_by_team=None, opponent_stats=None, recent_weight=0.40):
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
    opponent_stats = opponent_stats if opponent_stats is not None else pd.DataFrame()

    recent_lookup = {}
    if not recent_stats.empty and "PLAYER_ID" in recent_stats.columns:
        recent_lookup = {str(r["PLAYER_ID"]): r for _, r in recent_stats.iterrows()}

    team_lookup = {}
    if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns:
        team_lookup = {str(r["TEAM_ABBREVIATION"]): r for _, r in team_stats.iterrows()}

    league_pace = pd.to_numeric(team_stats.get("PACE", pd.Series(dtype=float)), errors="coerce").mean()
    league_def = pd.to_numeric(team_stats.get("DEF_RATING", pd.Series(dtype=float)), errors="coerce").mean()
    opponent_lookup = {}
    if not opponent_stats.empty and "TEAM_ABBREVIATION" in opponent_stats.columns:
        opponent_lookup = {str(r["TEAM_ABBREVIATION"]): r for _, r in opponent_stats.iterrows()}
    opponent_league_avgs = {}
    for col in ["OPP_PTS", "OPP_FGA", "OPP_REB", "OPP_AST", "OPP_FG3A", "OPP_FG3M"]:
        if col in opponent_stats.columns:
            opponent_league_avgs[col] = pd.to_numeric(opponent_stats[col], errors="coerce").mean()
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

        allowed_row = opponent_lookup.get(str(opponent), {})

        for market, col in [("PTS", "PTS"), ("REB", "REB"), ("AST", "AST"), ("3PM", "FG3M")]:
            season_rate = _number(player, col)
            recent_rate = _number(recent, col) if hasattr(recent, "get") else None
            blended_rate = _weighted(season_rate, recent_rate, recent_weight)
            if blended_rate is None:
                continue
            base = blended_rate
            detail_inputs = {}
            if market in ["PTS", "3PM"] and season_min:
                def shot_components(row, minutes):
                    if not hasattr(row, "get") or not minutes or minutes <= 0:
                        return None
                    fga, fg3a = _number(row, "FGA"), _number(row, "FG3A")
                    fgm, fg3m = _number(row, "FGM"), _number(row, "FG3M")
                    fta, ftm = _number(row, "FTA"), _number(row, "FTM")
                    if None in (fga, fg3a, fgm, fg3m):
                        return None
                    two_pa = max(0.0, fga - fg3a)
                    two_pm = max(0.0, fgm - fg3m)
                    return {
                        "two_pa_rate": two_pa / minutes,
                        "two_pct": two_pm / two_pa if two_pa > 0 else None,
                        "three_pa_rate": fg3a / minutes,
                        "three_pct": fg3m / fg3a if fg3a > 0 else None,
                        "fta_rate": fta / minutes if fta is not None else None,
                        "ft_pct": ftm / fta if fta is not None and ftm is not None and fta > 0 else None,
                    }
                season_shots = shot_components(player, season_min)
                recent_shots = shot_components(recent, recent_min)
                if season_shots:
                    blended = {}
                    for key in season_shots:
                        sv, rv = season_shots[key], recent_shots.get(key) if recent_shots else None
                        blended[key] = _weighted(sv, rv, recent_weight)
                    if market == "PTS" and all(blended.get(k) is not None for k in ["two_pa_rate", "two_pct", "three_pa_rate", "three_pct"]):
                        ft_component = (blended.get("fta_rate") or 0) * (blended.get("ft_pct") or 0)
                        base = projected_min * (2 * blended["two_pa_rate"] * blended["two_pct"] + 3 * blended["three_pa_rate"] * blended["three_pct"] + ft_component)
                    elif market == "3PM" and blended.get("three_pa_rate") is not None and blended.get("three_pct") is not None:
                        base = projected_min * blended["three_pa_rate"] * blended["three_pct"]
                    detail_inputs = {
                        "Projected FGA": round(projected_min * ((blended.get("two_pa_rate") or 0) + (blended.get("three_pa_rate") or 0)), 1),
                        "Projected 3PA": round(projected_min * (blended.get("three_pa_rate") or 0), 1),
                        "Projected FTA": round(projected_min * (blended.get("fta_rate") or 0), 1),
                        "2P%": round(blended["two_pct"] * 100, 1) if blended.get("two_pct") is not None else "NO DATA",
                        "3P%": round(blended["three_pct"] * 100, 1) if blended.get("three_pct") is not None else "NO DATA",
                        "FT%": round(blended["ft_pct"] * 100, 1) if blended.get("ft_pct") is not None else "NO DATA",
                    }
            if not detail_inputs and season_min:
                season_per_min = season_rate / season_min if season_rate is not None and season_min else None
                recent_per_min = recent_rate / recent_min if recent_rate is not None and recent_min else None
                per_min = _weighted(season_per_min, recent_per_min, recent_weight)
                if per_min is not None:
                    base = per_min * projected_min

            allowed_col = {"PTS": "OPP_PTS", "REB": "OPP_REB", "AST": "OPP_AST", "3PM": "OPP_FG3M"}.get(market)
            allowed_value = _number(allowed_row, allowed_col) if allowed_col and hasattr(allowed_row, "get") else None
            league_allowed = opponent_league_avgs.get(allowed_col) if allowed_col else None
            matchup_factor = 1.0
            if allowed_value is not None and league_allowed and league_allowed > 0:
                matchup_factor = max(0.96, min(1.04, 1 + (allowed_value - league_allowed) / league_allowed * 0.15))
            projection = base * pace_factor * matchup_factor
            output.append({
                "Player": player.get("PLAYER_NAME", "Unknown"),
                "Team": team,
                "Opponent": opponent or "NOT MAPPED",
                "Market": market,
                "Season avg": round(season_rate, 2) if season_rate is not None else None,
                "Recent avg": round(recent_rate, 2) if recent_rate is not None else None,
                "Projected minutes": round(projected_min, 1),
                "Baseline": round(base, 2),
                **{k: detail_inputs.get(k, "NOT APPLICABLE") for k in ["Projected FGA", "Projected 3PA", "Projected FTA", "2P%", "3P%", "FT%"]},
                "Pace factor": round(pace_factor, 3),
                "Opponent allowed avg": round(allowed_value, 2) if allowed_value is not None else "NO DATA",
                "Matchup factor": round(matchup_factor, 3) if allowed_value is not None else "NOT APPLIED",
                "Projection": round(projection, 2),
                "Data status": "PARTIALLY VERIFIED — season/recent baseline; team-level allowed data where available; tracking unavailable",
                "Model note": "Uncalibrated projection; no bookmaker line or probability inferred."
            })

    return pd.DataFrame(output).sort_values(["Market", "Projection"], ascending=[True, False]) if output else pd.DataFrame()
