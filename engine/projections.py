"""NBA player projection engine.

Uses only supplied per-game data. Projections are model estimates, not calibrated
betting probabilities. Missing opportunity/tracking inputs are never fabricated.
"""
import math
import pandas as pd

from .minutes import project_minutes

PROJECTION_API_VERSION = 17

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


def _shot_opportunity_projection(season_row, row10, row5, min_season, min10,
                                 min5, gp10, gp5, projected_minutes):
    """Project shot attempts and makes from consistently blended per-minute rates.

    A complete, internally coherent six-stat shooting profile is required. If any
    required component is absent or contradictory, callers must use the ordinary
    per-minute market baseline rather than silently treating missing shots as zero.
    """
    stats = ("FGA", "FG3A", "FGM", "FG3M", "FTA", "FTM")
    # Validate each provider window before blending. A bad season value must not
    # be hidden by a plausible recent sample (or vice versa).
    for source_row in (season_row, row10, row5):
        if source_row is None:
            continue
        source_values = {stat: num(source_row, stat) for stat in stats}
        for stat, value in source_values.items():
            if value is not None and value < 0:
                return {"status": "INCONSISTENT — PER-MINUTE FALLBACK"}
        fga, fg3a = source_values["FGA"], source_values["FG3A"]
        fgm, fg3m = source_values["FGM"], source_values["FG3M"]
        fta, ftm = source_values["FTA"], source_values["FTM"]
        if ((fga is not None and fg3a is not None and fg3a > fga + 1e-6)
                or (fga is not None and fgm is not None and fgm > fga + 1e-6)
                or (fg3a is not None and fg3m is not None and fg3m > fg3a + 1e-6)
                or (fgm is not None and fg3m is not None and fg3m > fgm + 1e-6)
                or (fta is not None and ftm is not None and ftm > fta + 1e-6)
                or (fga is not None and fg3a is not None and fgm is not None
                    and fg3m is not None and fgm - fg3m > fga - fg3a + 1e-6)):
            return {"status": "INCONSISTENT — PER-MINUTE FALLBACK"}
    rates = {}
    for stat in stats:
        rate, _, _, _ = _rate_projection(
            season_row, row10, row5, stat, min_season, min10, min5, gp10, gp5
        )
        if rate is None or rate < 0:
            return {"status": "INCOMPLETE — PER-MINUTE FALLBACK"}
        rates[stat] = rate

    # Check the blended rates before deriving twos; this catches provider schema
    # errors and impossible made/attempted combinations.
    tolerance = 1e-6
    if (rates["FG3A"] > rates["FGA"] + tolerance
            or rates["FGM"] > rates["FGA"] + tolerance
            or rates["FG3M"] > rates["FG3A"] + tolerance
            or rates["FG3M"] > rates["FGM"] + tolerance
            or rates["FTM"] > rates["FTA"] + tolerance):
        return {"status": "INCONSISTENT — PER-MINUTE FALLBACK"}

    two_pa_rate = rates["FGA"] - rates["FG3A"]
    two_pm_rate = rates["FGM"] - rates["FG3M"]
    if two_pm_rate > two_pa_rate + tolerance:
        return {"status": "INCONSISTENT — PER-MINUTE FALLBACK"}

    projected = {f"Projected {stat}": rates[stat] * projected_minutes for stat in stats}
    projected.update({
        "Projected 2PA": two_pa_rate * projected_minutes,
        "Projected 2PM": two_pm_rate * projected_minutes,
        "Projected 3PA": rates["FG3A"] * projected_minutes,
        "Projected 3PM": rates["FG3M"] * projected_minutes,
        "Projected FTM": rates["FTM"] * projected_minutes,
        "2P%": (100.0 * two_pm_rate / two_pa_rate) if two_pa_rate > 0 else None,
        "3P%": (100.0 * rates["FG3M"] / rates["FG3A"]) if rates["FG3A"] > 0 else None,
        "FT%": (100.0 * rates["FTM"] / rates["FTA"]) if rates["FTA"] > 0 else None,
        "status": "APPLIED — SHOT OPPORTUNITY DECOMPOSITION",
    })
    projected["Points from shots"] = (
        2.0 * projected["Projected 2PM"]
        + 3.0 * projected["Projected 3PM"]
        + projected["Projected FTM"]
    )
    return projected


def _tracking_opportunity_projection(tracking_row, market, projected_minutes, season_row=None):
    """Project AST/REB from tracking chances and an explicit conversion baseline.

    Tracking endpoints do not consistently expose made AST/REB alongside chance
    totals. If absent, use the matching ESPN season per-game stat as the conversion
    numerator; never infer conversion from the opportunity count itself.
    """
    if tracking_row is None or projected_minutes is None:
        return {"status": "NO TRACKING DATA"}
    if market == "AST":
        opportunities = num(tracking_row, "POTENTIAL_AST")
        minutes = num(tracking_row, "TRACKING_MIN_PASSING")
        games = num(tracking_row, "TRACKING_GP_PASSING")
        actual = num(tracking_row, "AST")
        actual_source = "NBA TRACKING AST"
        if actual is None:
            actual = num(season_row, "AST")
            actual_source = "ESPN SEASON AST" if actual is not None else "NO ACTUAL STAT"
        label = "POTENTIAL ASSISTS"
    elif market == "REB":
        opportunities = num(tracking_row, "REB_CHANCES")
        minutes = num(tracking_row, "TRACKING_MIN_REBOUNDING")
        games = num(tracking_row, "TRACKING_GP_REBOUNDING")
        actual = num(tracking_row, "REB")
        actual_source = "NBA TRACKING REB"
        if actual is None:
            actual = num(season_row, "REB")
            actual_source = "ESPN SEASON REB" if actual is not None else "NO ACTUAL STAT"
        label = "REBOUND CHANCES"
    else:
        return {"status": "NOT APPLICABLE"}
    if minutes is None:
        minutes = num(tracking_row, "TRACKING_MIN") or num(tracking_row, "MIN")
    if games is None:
        games = num(tracking_row, "TRACKING_GP") or num(tracking_row, "GP")
    if (opportunities is None or actual is None or minutes is None
            or games is None or minutes < 8 or minutes > 48 or games < 10
            or opportunities <= 0 or actual < 0 or actual > opportunities * 1.05):
        return {"status": f"INSUFFICIENT / INVALID {label}", "actual_source": actual_source}

    # The NBA tracking endpoint and ESPN fallback must describe comparable
    # season samples. Mixing materially different GP/minute windows distorts
    # opportunity conversion, so fail closed rather than manufacture a rate.
    season_games = num(season_row, "GP") if season_row is not None else None
    season_minutes = num(season_row, "MIN") if season_row is not None else None
    if actual_source == "ESPN SEASON " + ("AST" if market == "AST" else "REB"):
        if season_games is None or season_games < 10:
            return {"status": f"INSUFFICIENT ACTUAL-STAT SAMPLE — {label}",
                    "actual_source": actual_source}
        gp_gap = abs(float(games) - season_games)
        if gp_gap > max(3.0, 0.25 * max(float(games), season_games)):
            return {"status": f"TRACKING / ESPN SAMPLE MISMATCH — {label}",
                    "actual_source": actual_source}
        if season_minutes and abs(minutes - season_minutes) / season_minutes > 0.20:
            return {"status": f"TRACKING / ESPN MINUTES MISMATCH — {label}",
                    "actual_source": actual_source}

    conversion = actual / opportunities
    if not (0.0 <= conversion <= 1.0):
        return {"status": f"INVALID {label} CONVERSION", "actual_source": actual_source}
    opportunities_per_36 = opportunities / minutes * 36.0
    actual_per_36 = actual / minutes * 36.0
    if not (0.0 < opportunities_per_36 <= 40.0 and 0.0 <= actual_per_36 <= 30.0):
        return {"status": f"IMPLAUSIBLE RATE — {label}", "actual_source": actual_source}
    projected_opportunities = (opportunities / minutes) * projected_minutes
    opportunity_projection = projected_opportunities * conversion
    # Research weight is a reliability descriptor only; never applied to main projection.
    reliability_weight = min(0.35, 0.50 * float(games) / (float(games) + 10.0))
    return {
        "status": f"APPLIED — {label}",
        "sample_games": int(games),
        "opportunities_per_game": opportunities,
        "opportunities_per_36": opportunities_per_36,
        "actual_per_36": actual_per_36,
        "projected_opportunities": projected_opportunities,
        "conversion_pct": conversion * 100.0,
        "opportunity_projection": opportunity_projection,
        "blend_weight": reliability_weight,
        "actual_source": actual_source,
        "tracking_minutes": minutes,
        "season_games": season_games,
        "sample_alignment": "ALIGNED" if season_games is not None else "TRACKING STAT PROVIDED",
    }


def _factor(value, lower, upper):
    if value is None or not math.isfinite(value):
        return 1.0
    return max(lower, min(upper, value))


def build_player_projections(player_stats, recent_stats=None, team_stats=None,
                             opponent_by_team=None, opponent_stats=None,
                             recent_stats_5=None, recent_stats_10=None,
                             minute_adjustments=None, tracking_stats=None):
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
    tracking_stats = tracking_stats if tracking_stats is not None else pd.DataFrame()
    tracking_l = _lookup(tracking_stats, "PLAYER_ID")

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
        tracking_row = tracking_l.get(pid)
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
            "Minutes input quality": minute_model.get("input_quality", "NO DATA"),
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
            shot_model = _shot_opportunity_projection(
                player, row10, row5, season_min, min10, min5, gp10, gp5, minutes
            )
            shot_info = {
                "Shot model status": shot_model.get("status", "NO DATA"),
                "Projected FGA": round(shot_model["Projected FGA"], 1) if "Projected FGA" in shot_model else "NO DATA",
                "Projected 2PA": round(shot_model["Projected 2PA"], 1) if "Projected 2PA" in shot_model else "NO DATA",
                "Projected 2PM": round(shot_model["Projected 2PM"], 1) if "Projected 2PM" in shot_model else "NO DATA",
                "Projected 3PA": round(shot_model["Projected 3PA"], 1) if "Projected 3PA" in shot_model else "NO DATA",
                "Projected 3PM": round(shot_model["Projected 3PM"], 1) if "Projected 3PM" in shot_model else "NO DATA",
                "Projected FTA": round(shot_model["Projected FTA"], 1) if "Projected FTA" in shot_model else "NO DATA",
                "Projected FTM": round(shot_model["Projected FTM"], 1) if "Projected FTM" in shot_model else "NO DATA",
                "2P%": round(shot_model["2P%"], 1) if shot_model.get("2P%") is not None else "NO DATA",
                "3P%": round(shot_model["3P%"], 1) if shot_model.get("3P%") is not None else "NO DATA",
                "FT%": round(shot_model["FT%"], 1) if shot_model.get("FT%") is not None else "NO DATA",
                "Points from shots": round(shot_model["Points from shots"], 2) if "Points from shots" in shot_model else "NO DATA",
            }
            if shot_model.get("status") == "APPLIED — SHOT OPPORTUNITY DECOMPOSITION":
                if market == "PTS":
                    base = shot_model["Points from shots"]
                elif market == "3PM":
                    base = shot_model["Projected 3PM"]
                elif market == "FGA":
                    base = shot_model["Projected FGA"]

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
            opportunity_info = {
                "Tracking status": "NO TRACKING DATA",
                "Tracking sample games": 0,
                "Potential assists per game": pd.NA,
                "Projected potential assists": pd.NA,
                "Potential assist conversion %": pd.NA,
                "Rebound chances per game": pd.NA,
                "Projected rebound chances": pd.NA,
                "Rebound chance conversion %": pd.NA,
                "Tracking blend weight %": 0.0,
                "Opportunity research weight %": 0.0,
                "Opportunity shadow projection": pd.NA,
                "Opportunity shadow delta": pd.NA,
                "Opportunity shadow status": "NO TRACKING DATA",
                "Opportunity conversion source": "NO DATA",
                "Opportunity sample alignment": "NO DATA",
                "Opportunity rate per 36": pd.NA,
                "Actual stat rate per 36": pd.NA,
                "Opportunity-based projection": pd.NA,
            }
            if market in ("AST", "REB"):
                opportunity = _tracking_opportunity_projection(
                    tracking_row, market, minutes, season_row=player
                )
                opportunity_info["Tracking status"] = opportunity.get("status", "NO TRACKING DATA")
                opportunity_info["Tracking sample games"] = opportunity.get("sample_games", 0)
                opportunity_info["Opportunity conversion source"] = opportunity.get("actual_source", "NO DATA")
                if market == "AST" and opportunity.get("status") == "APPLIED — POTENTIAL ASSISTS":
                    projected_opportunity = opportunity["opportunity_projection"] * pace_factor * matchup_factor
                    weight = opportunity["blend_weight"]
                    adjusted_chances = opportunity["projected_opportunities"] * pace_factor * matchup_factor
                    opportunity_info.update({
                        "Potential assists per game": round(opportunity["opportunities_per_game"], 2),
                        "Projected potential assists": round(adjusted_chances, 2),
                        "Potential assist conversion %": round(opportunity["conversion_pct"], 1),
                        "Opportunity rate per 36": round(opportunity["opportunities_per_36"], 2),
                        "Actual stat rate per 36": round(opportunity["actual_per_36"], 2),
                        "Opportunity-based projection": round(adjusted_chances * opportunity["conversion_pct"] / 100.0, 2),
                        "Tracking blend weight %": 0.0,
                        "Opportunity research weight %": round(weight * 100, 1),
                        "Opportunity shadow projection": round(projected_opportunity, 2),
                        "Opportunity shadow delta": round(projected_opportunity - projection, 2),
                        "Opportunity shadow status": "SHADOW ONLY — NOT VALIDATED OOS",
                    })
                elif market == "REB" and opportunity.get("status") == "APPLIED — REBOUND CHANCES":
                    projected_opportunity = opportunity["opportunity_projection"] * pace_factor * matchup_factor
                    weight = opportunity["blend_weight"]
                    adjusted_chances = opportunity["projected_opportunities"] * pace_factor * matchup_factor
                    opportunity_info.update({
                        "Rebound chances per game": round(opportunity["opportunities_per_game"], 2),
                        "Projected rebound chances": round(adjusted_chances, 2),
                        "Rebound chance conversion %": round(opportunity["conversion_pct"], 1),
                        "Opportunity rate per 36": round(opportunity["opportunities_per_36"], 2),
                        "Actual stat rate per 36": round(opportunity["actual_per_36"], 2),
                        "Opportunity-based projection": round(adjusted_chances * opportunity["conversion_pct"] / 100.0, 2),
                        "Tracking blend weight %": 0.0,
                        "Opportunity research weight %": round(weight * 100, 1),
                        "Opportunity shadow projection": round(projected_opportunity, 2),
                        "Opportunity shadow delta": round(projected_opportunity - projection, 2),
                        "Opportunity shadow status": "SHADOW ONLY — NOT VALIDATED OOS",
                    })
            # Volatility remains empirical/proxy-based and is not a calibrated probability.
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
            data_status.append("TRACKING APPLIED" if opportunity_info["Tracking blend weight %"] > 0 else "TRACKING NO DATA")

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
            elif pace_status == "NO DATA":
                projection_quality = "PARTIAL — PACE DATA MISSING"
            elif matchup_status != "APPLIED":
                projection_quality = "PARTIAL — MARKET MATCHUP DATA MISSING"
            elif opportunity_info["Opportunity shadow status"] == "SHADOW ONLY — NOT VALIDATED OOS":
                projection_quality = "CONTEXTUAL — OPPORTUNITY SHADOW ONLY"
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
                **opportunity_info,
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
                "Model note": ("Minutes-first projection with season-shrunk L10/L5 rates, pace and pace-normalised opponent allowance. "
                               "PTS/3PM/FGA use a complete, consistency-checked shot-opportunity decomposition when available; otherwise they fall back to per-minute rates. "
                               "AST/REB incorporate player potential-assist and rebound-chance tracking when a 10+ game sample is available. " 
                               "Tracking is not a player-vs-defender assignment or play-type matchup model. " 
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
