"""NBA player projection engine.

Uses only supplied per-game data. Projections are model estimates, not calibrated
betting probabilities. Missing opportunity/tracking inputs are never fabricated.
"""
import math
import pandas as pd

from .minutes import project_minutes

PROJECTION_API_VERSION = 11

MARKETS = ["PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK", "PRA", "PR", "PA"]
MARKET_COLS = {"PTS": "PTS", "REB": "REB", "AST": "AST", "3PM": "FG3M", "FGA": "FGA", "STL": "STL", "BLK": "BLK"}
OPP_COLS = {"PTS": "OPP_PTS", "REB": "OPP_REB", "AST": "OPP_AST", "3PM": "OPP_FG3M", "FGA": "OPP_FGA", "STL": "OPP_STL", "BLK": "OPP_BLK"}
# Conservative caps: opponent per-game totals are only a proxy for a true matchup.
MATCHUP_CAP = 0.05
PACE_CAP = 0.05
MIN_MINUTES, MAX_MINUTES = 1.0, 48.0


def num(row, key):
    try:
        value = float(row.get(key))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, AttributeError):
        return None


def _weighted(values, weights):
    pairs = [(float(v), float(w)) for v, w in zip(values, weights)
             if v is not None and math.isfinite(float(v)) and w > 0]
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / total


def _lookup(frame, key):
    if frame is None or frame.empty or key not in frame.columns:
        return {}
    return {str(row[key]): row for _, row in frame.iterrows() if pd.notna(row[key])}


def _per_min(row, stat, minutes):
    value = num(row, stat)
    if value is None or minutes is None or minutes <= 0:
        return None
    return value / minutes


def _recent_weight(gp10, gp5):
    """Cap recent-form influence; L5 overlaps L10 and is not an independent sample."""
    n10 = max(0.0, min(10.0, gp10 or 0.0))
    n5 = max(0.0, min(5.0, gp5 or 0.0))
    return min(0.45, 0.30 * n10 / 10.0 + 0.15 * n5 / 5.0)


def _rate_projection(season_row, row10, row5, stat, min_season, min10, min5,
                     gp10, gp5):
    season_rate = _per_min(season_row, stat, min_season)
    rate10 = _per_min(row10, stat, min10)
    rate5 = _per_min(row5, stat, min5)
    recent = _weighted([rate10, rate5], [0.70, 0.30])
    weight = _recent_weight(gp10, gp5)
    if season_rate is None:
        # Without a season baseline, recent form is the entire estimate.
        # Report that honestly instead of displaying a 45% blend weight.
        return recent, (1.0 if recent is not None else 0.0), season_rate, recent
    if recent is None:
        return season_rate, 0.0, season_rate, None
    return season_rate * (1.0 - weight) + recent * weight, weight, season_rate, recent


def _shot_profile(row, minutes):
    if row is None or minutes is None or minutes <= 0:
        return {}
    fga, fg3a = num(row, "FGA"), num(row, "FG3A")
    fgm, fg3m = num(row, "FGM"), num(row, "FG3M")
    fta, ftm = num(row, "FTA"), num(row, "FTM")
    result = {}
    if fga is not None and fg3a is not None and fgm is not None and fg3m is not None:
        two_pa = max(0.0, fga - fg3a)
        two_pm = max(0.0, fgm - fg3m)
        result["two_pa_rate"] = two_pa / minutes
        result["two_pct"] = two_pm / two_pa if two_pa > 0 else None
        result["three_pa_rate"] = max(0.0, fg3a) / minutes
        result["three_pct"] = fg3m / fg3a if fg3a > 0 else None
    if fta is not None:
        result["fta_rate"] = max(0.0, fta) / minutes
        result["ft_pct"] = ftm / fta if ftm is not None and fta > 0 else None
    return result


def _blend_profiles(profiles, weights):
    keys = set().union(*(p.keys() for p in profiles if p))
    return {key: _weighted([p.get(key) for p in profiles], weights) for key in keys}


def _factor(value, lower, upper):
    if value is None or not math.isfinite(value):
        return 1.0
    return max(lower, min(upper, value))


def build_player_projections(player_stats, recent_stats=None, team_stats=None,
                             opponent_by_team=None, opponent_stats=None,
                             recent_stats_5=None, recent_stats_10=None,
                             minute_adjustments=None):
    """Build per-player/per-market projections from season, L10/L5 and team context."""
    if player_stats is None or player_stats.empty:
        return pd.DataFrame()

    recent_stats_5 = recent_stats_5 if recent_stats_5 is not None else pd.DataFrame()
    recent_stats_10 = (recent_stats_10 if recent_stats_10 is not None
                       else recent_stats if recent_stats is not None else pd.DataFrame())
    team_stats = team_stats if team_stats is not None else pd.DataFrame()
    opponent_stats = opponent_stats if opponent_stats is not None else pd.DataFrame()
    opponents = opponent_by_team if isinstance(opponent_by_team, dict) else {}
    minute_adjustments = minute_adjustments if isinstance(minute_adjustments, dict) else {}

    l5, l10 = _lookup(recent_stats_5, "PLAYER_ID"), _lookup(recent_stats_10, "PLAYER_ID")
    team_l = _lookup(team_stats, "TEAM_ABBREVIATION")
    opp_l = _lookup(opponent_stats, "TEAM_ABBREVIATION")

    pace_values = pd.to_numeric(team_stats.get("PACE", pd.Series(dtype=float)), errors="coerce")
    league_pace = float(pace_values.mean()) if not pace_values.empty and pd.notna(pace_values.mean()) else None
    # League comparison is normalized to a common pace as well; comparing a
    # pace-adjusted opponent with a raw league average would bias the factor.
    pace_by_team = {}
    if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns:
        for _, team_row in team_stats.iterrows():
            pace_value = num(team_row, "PACE")
            if pace_value and pace_value > 0:
                pace_by_team[str(team_row.get("TEAM_ABBREVIATION"))] = pace_value
    league_allowed = {}
    for col in set(OPP_COLS.values()):
        normalized_values = []
        if col in opponent_stats.columns and "TEAM_ABBREVIATION" in opponent_stats.columns:
            for _, defense_row in opponent_stats.iterrows():
                allowed_value = num(defense_row, col)
                team_abbr = str(defense_row.get("TEAM_ABBREVIATION", ""))
                team_pace_value = pace_by_team.get(team_abbr)
                if allowed_value is None:
                    continue
                if team_pace_value and league_pace and league_pace > 0:
                    normalized_values.append(allowed_value / (team_pace_value / league_pace))
                else:
                    normalized_values.append(allowed_value)
        league_allowed[col] = (sum(normalized_values) / len(normalized_values)
                               if normalized_values else None)

    output = []
    for _, player in player_stats.iterrows():
        pid = str(player.get("PLAYER_ID", ""))
        team = str(player.get("TEAM_ABBREVIATION", "") or "")
        opponent = str(opponents.get(team, "") or "")
        if opponents and team not in opponents:
            continue

        row5, row10 = l5.get(pid), l10.get(pid)
        season_min = num(player, "MIN")
        min10, min5 = num(row10, "MIN"), num(row5, "MIN")
        gp10, gp5 = num(row10, "GP"), num(row5, "GP")
        minute_model = project_minutes(
            season_min, min10, min5, num(player, "GP"), gp10, gp5
        )
        base_minutes = minute_model["projected_minutes"]
        rotation = minute_adjustments.get(pid, {})
        rotation_adjustment = num(rotation, "minutes") if isinstance(rotation, dict) else None
        rotation_adjustment = max(0.0, rotation_adjustment or 0.0)
        minutes = min(MAX_MINUTES, base_minutes + rotation_adjustment) if base_minutes is not None else None
        minute_model["projected_minutes"] = round(minutes, 1) if minutes is not None else None
        minute_model["injury_adjustment_minutes"] = round(minutes - base_minutes, 1) if minutes is not None and base_minutes is not None else 0.0
        if minutes is None or not (MIN_MINUTES <= minutes <= MAX_MINUTES):
            continue
        minute_trend = (minute_model["trend_pct"] / 100.0
                        if minute_model["trend_pct"] is not None else None)

        team_row = team_l.get(team, {})
        opponent_team_row = team_l.get(opponent, {})
        team_pace = num(team_row, "PACE")
        opponent_pace = num(opponent_team_row, "PACE")
        pace_factor = 1.0
        if team_pace and opponent_pace and league_pace and league_pace > 0:
            pace_factor = _factor(((team_pace + opponent_pace) / 2.0) / league_pace,
                                  1.0 - PACE_CAP, 1.0 + PACE_CAP)

        opponent_row = opp_l.get(opponent, {})
        output_context = {
            "Player ID": pid, "Player": player.get("PLAYER_NAME", "Unknown"),
            "Team": team, "Opponent": opponent or "NOT MAPPED",
            "Projected minutes": minute_model["projected_minutes"],
            "Season minutes": minute_model["season_minutes"],
            "Recent 10 minutes": minute_model["recent10_minutes"],
            "Recent 5 minutes": minute_model["recent5_minutes"],
            "Minutes trend %": minute_model["trend_pct"],
            "Minutes recent weight %": minute_model["recent_weight_pct"],
            "Minutes sample games": minute_model["sample_games"],
            "Minutes season games": minute_model["season_games"],
            "Minutes confidence": minute_model["confidence"],
            "Minutes role signal": minute_model["role_signal"],
            "L5-L10 minutes gap": minute_model["l5_l10_gap"],
            "Injury minutes adjustment": minute_model["injury_adjustment_minutes"],
            "Rotation adjustment status": rotation.get("status", "NO HISTORICAL SIGNAL") if isinstance(rotation, dict) else "NO HISTORICAL SIGNAL",
            "Rotation evidence": rotation.get("evidence", "") if isinstance(rotation, dict) else "",
            "Rotation OUT teammates": rotation.get("out_teammates", "") if isinstance(rotation, dict) else "",
            "Rotation method": "Historical same-player minutes with teammate absent vs present; heavily shrunk and capped." if rotation_adjustment > 0 else "No supported historical uplift applied.",
            "Minutes method": minute_model["method"],
            "Pace factor": round(pace_factor, 3),
            "Pace status": "APPLIED" if pace_factor != 1.0 else ("NO DATA" if not (team_pace and opponent_pace and league_pace) else "NEUTRAL"),
        }

        for market, stat in MARKET_COLS.items():
            season_avg = num(player, stat)
            recent10_avg = num(row10, stat)
            recent5_avg = num(row5, stat)
            rate, recent_weight, season_rate, recent_rate = _rate_projection(
                player, row10, row5, stat, season_min, min10, min5, gp10, gp5
            )
            if rate is None:
                continue

            base = rate * minutes
            shot_info = {}
            profile = _blend_profiles(
                [_shot_profile(player, season_min), _shot_profile(row10, min10), _shot_profile(row5, min5)],
                [0.55, 0.30, 0.15]
            )
            if market in ("PTS", "3PM") and profile:
                two_rate = profile.get("two_pa_rate")
                two_pct = profile.get("two_pct")
                three_rate = profile.get("three_pa_rate")
                three_pct = profile.get("three_pct")
                ft_rate = profile.get("fta_rate")
                ft_pct = profile.get("ft_pct")
                if market == "PTS" and all(x is not None for x in (two_rate, two_pct, three_rate, three_pct)):
                    base = minutes * (2 * two_rate * two_pct + 3 * three_rate * three_pct
                                      + (ft_rate or 0.0) * (ft_pct or 0.0))
                elif market == "3PM" and three_rate is not None and three_pct is not None:
                    base = minutes * three_rate * three_pct
                shot_info = {
                    "Projected FGA": round(minutes * ((two_rate or 0.0) + (three_rate or 0.0)), 1),
                    "Projected 3PA": round(minutes * (three_rate or 0.0), 1),
                    "Projected FTA": round(minutes * (ft_rate or 0.0), 1),
                    "2P%": round(two_pct * 100, 1) if two_pct is not None else "NO DATA",
                    "3P%": round(three_pct * 100, 1) if three_pct is not None else "NO DATA",
                    "FT%": round(ft_pct * 100, 1) if ft_pct is not None else "NO DATA",
                }

            # Opponent totals are pace-normalised before comparing to league average.
            allowed_col = OPP_COLS[market]
            allowed = num(opponent_row, allowed_col)
            league_avg = league_allowed.get(allowed_col)
            opponent_pace_factor = (opponent_pace / league_pace
                                    if opponent_pace and league_pace and league_pace > 0 else None)
            normalized_allowed = (allowed / opponent_pace_factor
                                  if allowed is not None and opponent_pace_factor and opponent_pace_factor > 0
                                  else None)
            matchup_factor = 1.0
            matchup_status = "NO DATA"
            if normalized_allowed is not None and league_avg is not None and league_avg > 0:
                matchup_factor = _factor(1.0 + ((normalized_allowed - league_avg) / league_avg) * 0.15,
                                         1.0 - MATCHUP_CAP, 1.0 + MATCHUP_CAP)
                matchup_status = "APPLIED"

            projection = max(0.0, base * pace_factor * matchup_factor)
            # Volatility is a conservative market-level proxy until actual player game logs
            # are available. Never expose it as a calibrated probability.
            cv = {"PTS": 0.28, "REB": 0.34, "AST": 0.40, "3PM": 0.58, "FGA": 0.24, "STL": 0.75, "BLK": 0.85}[market]
            estimated_sd = max(0.8, projection * cv)
            fair_line = round(projection * 2.0) / 2.0
            recent_change = ((recent_rate / season_rate) - 1.0) if recent_rate is not None and season_rate else None
            if season_rate is None and recent_rate is not None:
                form_status = "RECENT ONLY — NO SEASON BASELINE"
            elif recent_weight > 0 and recent_change is not None:
                form_status = "RECENT FORM BLENDED"
            elif season_rate is not None:
                form_status = "SEASON BASELINE"
            else:
                form_status = "NO BASELINE"

            data_status = []
            data_status.append(form_status)
            data_status.append("PACE APPLIED" if pace_factor != 1.0 else "PACE NEUTRAL/NO DATA")
            data_status.append("MATCHUP APPLIED" if matchup_status == "APPLIED" else "MATCHUP NO DATA")
            data_status.append("TRACKING NO DATA")

            pace_status = output_context["Pace status"]
            recent_sample = max(gp10 or 0, gp5 or 0)
            season_games = num(player, "GP") or 0.0
            if season_rate is None and recent_sample < 5:
                projection_quality = "INSUFFICIENT — RECENT SAMPLE <5"
            elif season_rate is None:
                projection_quality = "LIMITED — RECENT ONLY"
            elif season_games < 10:
                projection_quality = "LIMITED — SEASON SAMPLE <10"
            elif recent_rate is None:
                projection_quality = "SEASON ONLY — NO RECENT FORM"
            elif recent_sample < 5:
                projection_quality = "PARTIAL — SMALL RECENT SAMPLE"
            elif pace_status == "NO DATA" or matchup_status != "APPLIED":
                projection_quality = "PARTIAL — PACE/MATCHUP DATA MISSING"
            else:
                projection_quality = "CONTEXTUAL — TRACKING NOT AVAILABLE"

            row = {
                **output_context,
                "Market": market,
                "Season avg": round(season_avg, 2) if season_avg is not None else None,
                "Recent 5 avg": round(recent5_avg, 2) if recent5_avg is not None else None,
                "Recent 10 avg": round(recent10_avg, 2) if recent10_avg is not None else None,
                "Recent trend %": round(recent_change * 100, 1) if recent_change is not None else None,
                "Recent form weight %": round(recent_weight * 100, 1),
                "Recent sample games": int(recent_sample),
                "Baseline": round(base, 2),
                **shot_info,
                "Opponent allowed avg": round(allowed, 2) if allowed is not None else "NO DATA",
                "Opponent pace-normalized allowed": round(normalized_allowed, 2) if normalized_allowed is not None else "NO DATA",
                "League allowed avg": round(league_avg, 2) if league_avg is not None else "NO DATA",
                "Matchup factor": round(matchup_factor, 3),
                "Matchup status": matchup_status,
                "Projection": round(projection, 2),
                "Fair line": fair_line,
                "Estimated SD": round(estimated_sd, 2),
                "Volatility status": "PROXY — NOT BACKTESTED",
                "Data status": " · ".join(data_status),
                "Projection quality": projection_quality,
                "Model note": ("Minutes × per-minute production, sample-aware minutes baseline and season-shrunk L10/L5 form, pace and pace-normalised opponent allowance. "
                               "Injury absences are contextual only; no unsupported minute redistribution is applied."),
            }
            output.append(row)

    if not output:
        return pd.DataFrame()

    frame = pd.DataFrame(output)
    # Composite props are sums of independently projected base components.
    # No composite probability is estimated without composite-specific backtesting.
    component_sets = {"PRA": ("PTS", "REB", "AST"), "PR": ("PTS", "REB"), "PA": ("PTS", "AST")}
    composites = []
    quality_rank = {"INSUFFICIENT": 0, "LIMITED": 1, "PARTIAL": 2, "SEASON ONLY": 2, "CONTEXTUAL": 3}
    for player_id, player_rows in frame.groupby("Player ID", sort=False):
        by_market = {str(row["Market"]): row for _, row in player_rows.iterrows()}
        for composite, components in component_sets.items():
            if not all(component in by_market for component in components):
                continue
            source_rows = [by_market[component] for component in components]
            row = source_rows[0].to_dict()
            projection = sum(float(item["Projection"]) for item in source_rows)
            qualities = [str(item.get("Projection quality", "NO DATA")) for item in source_rows]
            worst_quality = min(qualities, key=lambda value: min(
                (rank for token, rank in quality_rank.items() if token in value), default=-1
            ))
            row.update({
                "Market": composite,
                "Projection": round(projection, 2),
                "Fair line": round(projection * 2.0) / 2.0,
                "Baseline": round(sum(float(item.get("Baseline", 0) or 0) for item in source_rows), 2),
                "Estimated SD": pd.NA,
                "Volatility status": "NO DATA — COMPOSITE DISTRIBUTION NOT CALIBRATED",
                "Data status": "COMPOSITE — sum of " + " + ".join(components),
                "Model note": "Composite projection is the sum of component projections. No independent composite variance or probability is estimated.",
                "Projection quality": worst_quality,
                "Recent form weight %": pd.NA,
                "Recent trend %": pd.NA,
            })
            for field in ("Season avg", "Recent 5 avg", "Recent 10 avg"):
                vals = [pd.to_numeric(item.get(field), errors="coerce") for item in source_rows]
                row[field] = round(sum(vals), 2) if all(pd.notna(value) for value in vals) else pd.NA
            composites.append(row)
    if composites:
        frame = pd.concat([frame, pd.DataFrame(composites)], ignore_index=True, sort=False)
    return frame.sort_values(["Market", "Projection"], ascending=[True, False]).reset_index(drop=True)
