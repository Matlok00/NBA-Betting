"""Transparent pre-line shortlist ranking.

This ranks matchup/context candidates, not bets. Without a real bookmaker line
and odds it cannot claim edge or recommend an OVER/UNDER wager.
"""
import math
import pandas as pd

RANKING_ENGINE_VERSION = 3

BASE_MARKETS = {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK"}


def _number(value, default=None):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _eligible(value):
    """Parse eligibility conservatively; non-empty strings like 'False' are not truthy."""
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.isfinite(float(value)) and float(value) == 1.0
    return str(value).strip().lower() in {"true", "1"}


def _identity(value):
    text = str(value).strip()
    return text if text.lower() not in {"", "nan", "none", "null", "<na>", "nat"} else ""


def build_candidate_shortlist(projections, limit=10, max_per_player=2):
    if projections is None or projections.empty:
        return pd.DataFrame()
    required = {"Player", "Team", "Opponent", "Market", "Projection", "Eligible"}
    if not required.issubset(projections.columns):
        return pd.DataFrame()
    frame = projections.copy()
    frame["_eligible_validated"] = frame["Eligible"].map(_eligible)
    frame["_player_validated"] = frame["Player"].map(_identity)
    frame["_team_validated"] = frame["Team"].map(_identity)
    frame["_opponent_validated"] = frame["Opponent"].map(_identity)
    frame["_market_validated"] = frame["Market"].map(lambda value: str(value).strip().upper())
    frame["_projection_validated"] = pd.to_numeric(frame["Projection"], errors="coerce")
    frame = frame[
        frame["_eligible_validated"]
        & frame["_player_validated"].ne("")
        & frame["_team_validated"].ne("")
        & frame["_opponent_validated"].ne("")
        & frame["_market_validated"].isin(BASE_MARKETS)
        & frame["_projection_validated"].map(
            lambda value: pd.notna(value) and math.isfinite(float(value)) and float(value) >= 0
        )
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
        playtype_factor = _number(row.get("Playtype matchup factor"))
        playtype_applied = str(row.get("Playtype matchup status", "")).upper().startswith("APPLIED")
        playtype_score = (
            min(1.5, abs(playtype_factor - 1.0) * 50.0)
            if playtype_factor is not None and playtype_applied else 0.0
        )
        raw_defender_name = row.get("Historical top defender", "")
        defender_name = "" if pd.isna(raw_defender_name) else str(raw_defender_name)
        defender_minutes = _number(row.get("Historical matchup minutes"))
        defender_possessions = _number(row.get("Historical matchup possessions"))
        score = (minute_score + quality_score + min(5.0, matchup_strength)
                 + min(2.0, pace_strength) + tracking_score + playtype_score)
        if matchup_applied and matchup is not None and matchup >= 1.01:
            direction = "OVER LEAN — TEAM DEFENSE"
        elif matchup_applied and matchup is not None and matchup <= 0.99:
            direction = "UNDER LEAN — TEAM DEFENSE"
        elif playtype_applied and playtype_factor is not None and playtype_factor >= 1.01:
            direction = "OVER LEAN — PLAY-TYPE"
        elif playtype_applied and playtype_factor is not None and playtype_factor <= 0.99:
            direction = "UNDER LEAN — PLAY-TYPE"
        else:
            direction = "NO CLEAR DIRECTION"
        reasons = []
        if matchup_applied and matchup is not None:
            reasons.append(f"Team-level matchup factor {matchup:.3f}x")
        else:
            reasons.append("no verified matchup input")

        # Position / archetype profiles are valuable matchup evidence, but remain
        # descriptive until their incremental value is proven in chronological OOS tests.
        position_status = str(row.get("Position defense status", "NO DATA"))
        position_factor = _number(row.get(f"Position {market} factor"))
        position_games = int(_number(row.get("Position defense team-games"), 0.0) or 0)
        position_players = int(_number(row.get("Position defense players"), 0.0) or 0)
        position_valid = position_status == "SUFFICIENT SLATE SAMPLE" and position_factor is not None
        archetype_status = str(row.get("Archetype defense status", "NO DATA"))
        archetype_factor = _number(row.get(f"Archetype {market} factor"))
        archetype_games = int(_number(row.get("Archetype defense team-games"), 0.0) or 0)
        archetype_players = int(_number(row.get("Archetype defense players"), 0.0) or 0)
        archetype_valid = archetype_status == "SUFFICIENT SLATE SAMPLE" and archetype_factor is not None
        recent_archetype_status = str(row.get("Recent archetype defense status", "NO DATA"))
        recent_archetype_factor = _number(row.get(f"Recent Archetype {market} factor"))
        recent_archetype_games = int(_number(row.get("Recent archetype defense games"), 0.0) or 0)
        recent_archetype_players = int(_number(row.get("Recent archetype defense players"), 0.0) or 0)
        recent_archetype_valid = recent_archetype_status == "SUFFICIENT SAMPLE" and recent_archetype_factor is not None
        if position_valid:
            reasons.append(
                f"position defense {position_factor:.3f}x vs league "
                f"({position_games} team-games, {position_players} players; SUPPORTING ONLY, NOT SCORED)"
            )
        if archetype_valid:
            reasons.append(
                f"archetype defense {archetype_factor:.3f}x vs league "
                f"({archetype_games} team-games, {archetype_players} players; SUPPORTING ONLY, NOT SCORED)"
            )
        if recent_archetype_valid:
            reasons.append(
                f"recent archetype defense {recent_archetype_factor:.3f}x vs league "
                f"({recent_archetype_games} games, {recent_archetype_players} players; SUPPORTING ONLY, NOT SCORED)"
            )
        if pace_applied and pace is not None:
            reasons.append(f"pace factor {pace:.3f}x")
        else:
            reasons.append("pace unavailable")
        reasons.append(f"minutes confidence: {minute_text or 'NO DATA'}")
        reasons.append(f"projection quality: {quality_text or 'NO DATA'}")
        opportunity_status = str(row.get("Opportunity shadow status", "NO TRACKING DATA"))
        opportunity_shadow = _number(row.get("Opportunity shadow projection"))
        opportunity_delta = _number(row.get("Opportunity shadow delta"))
        opportunity_weight = _number(row.get("Opportunity research weight %"), 0.0) or 0.0
        if opportunity_shadow is not None:
            reasons.append(
                f"opportunity shadow {opportunity_shadow:.2f} "
                f"(delta {opportunity_delta if opportunity_delta is not None else 0.0:+.2f}; "
                f"{opportunity_status}; NOT USED IN RANKING)"
            )
        if tracking_weight > 0:
            reasons.append(
                f"{tracking_status}; tracking sample {tracking_games} GP; "
                f"tracking blend {tracking_weight:.1f}%"
            )
        else:
            reasons.append(f"tracking: {tracking_status}")
        if playtype_applied and playtype_factor is not None:
            reasons.append(
                f"Synergy opponent play-type factor {playtype_factor:.3f}x "
                f"({row.get('Playtype coverage list', 'coverage not listed')})"
            )
        else:
            reasons.append("no verified Synergy play-type matchup")
        if defender_name and defender_name != "nan":
            reasons.append(
                f"historical top defender: {defender_name} "
                f"({defender_minutes or 0:.1f} matchup min, "
                f"{defender_possessions or 0:.1f} partial poss)"
            )
        sd = _number(row.get("Estimated SD"))
        rows.append({
            "Player": row["_player_validated"], "Team": row["_team_validated"],
            "Opponent": row["_opponent_validated"], "Market": row["_market_validated"],
            "Eligible": bool(row.get("Eligible", False)),
            "Availability status": str(row.get("Availability", "NO DATA")),
            "Minutes confidence": minute_text or "NO DATA",
            "Projection quality": quality_text or "NO DATA",
            "Direction signal": direction,
            "Projection": float(row["_projection_validated"]),
            "Model reference line": _number(row.get("Fair line")),
            "Estimated SD": sd,
            "Minutes": _number(row.get("Projected minutes")),
            "Minutes confidence": minute_text or "NO DATA",
            "Projection quality": quality_text or "NO DATA",
            "Matchup factor": matchup,
            "Pace factor": pace,
            "Position": str(row.get("Position", "NO DATA")),
            "Position defense status": position_status,
            "Position defense factor": position_factor,
            "Position defense team-games": position_games,
            "Position defense players": position_players,
            "Archetype": str(row.get("Archetype", "NO DATA")),
            "Archetype defense status": archetype_status,
            "Archetype defense factor": archetype_factor,
            "Archetype defense team-games": archetype_games,
            "Archetype defense players": archetype_players,
            "Recent archetype defense status": recent_archetype_status,
            "Recent archetype defense factor": recent_archetype_factor,
            "Recent archetype defense games": recent_archetype_games,
            "Recent archetype defense players": recent_archetype_players,
            "Tracking status": tracking_status,
            "Tracking sample games": tracking_games,
            "Tracking blend weight %": tracking_weight,
            "Opportunity shadow status": opportunity_status,
            "Opportunity shadow projection": opportunity_shadow,
            "Opportunity shadow delta": opportunity_delta,
            "Opportunity research weight %": opportunity_weight,
            "Opportunity sample alignment": str(row.get("Opportunity sample alignment", "NO DATA")),
            "Opportunity rate per 36": _number(row.get("Opportunity rate per 36")),
            "Actual stat rate per 36": _number(row.get("Actual stat rate per 36")),
            "Opportunity conversion %": _number(
                row.get("Potential assist conversion %") if str(row.get("Market")) == "AST"
                else row.get("Rebound chance conversion %") if str(row.get("Market")) == "REB"
                else None
            ),
            "Historical top defender": defender_name if defender_name != "nan" else "NO DATA",
            "Historical matchup minutes": defender_minutes,
            "Historical matchup possessions": defender_possessions,
            "Historical matchup FG%": _number(row.get("Historical matchup FG%")),
            "Playtype matchup factor": playtype_factor,
            "Playtype matchup status": str(row.get("Playtype matchup status", "NO DATA")),
            "Playtype coverage list": str(row.get("Playtype coverage list", "NO DATA")),
            "Context score": round(score, 3),
            "Candidate status": (
                "TEAM + PLAY-TYPE PROXIES — NO BOOKMAKER LINE"
                if matchup_applied and playtype_applied else
                "SYNERGY PLAY-TYPE PROXY — NO BOOKMAKER LINE"
                if playtype_applied else
                "TEAM-LEVEL PROXY — NO BOOKMAKER LINE"
                if matchup_applied else "LIMITED CONTEXT — NO BOOKMAKER LINE"
            ),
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
