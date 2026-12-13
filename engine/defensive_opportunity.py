"""Defensive opportunity shadow model.

Combines position- and archetype-specific opponent allowance evidence into a
small, sample-shrunk adjustment shown beside the primary projection. It never
overwrites the official projection: this is a parallel diagnostic until
walk-forward validation demonstrates incremental value.
"""
import math
import pandas as pd

MARKET_STATS = {
    "PTS": "PTS", "REB": "REB", "AST": "AST",
    "3PM": "3PM", "FGA": "FGA", "STL": "STL", "BLK": "BLK",
}
COMPOSITES = {
    "PRA": ("PTS", "REB", "AST"),
    "PR": ("PTS", "REB"),
    "PA": ("PTS", "AST"),
}
MIN_TEAM_GAMES = 5
MIN_PLAYERS = 3
MAX_SOURCE_SHRINK = 0.25
MAX_TOTAL_ADJUSTMENT = 0.06
DEFENSIVE_OPPORTUNITY_VERSION = 1


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _source_signal(row, prefix, market):
    status = str(row.get(f"{prefix} defense status", ""))
    games = _number(row.get(f"{prefix} defense team-games"))
    players = _number(row.get(f"{prefix} defense players"))
    raw = _number(row.get(f"{prefix} {market} factor"))
    if (status != "SUFFICIENT SLATE SAMPLE" or games is None or players is None
            or games < MIN_TEAM_GAMES or players < MIN_PLAYERS
            or raw is None or raw <= 0):
        return None
    reliability = min(1.0, games / 12.0) * min(1.0, players / 5.0)
    bounded_raw = min(1.25, max(0.75, raw))
    shrunk = 1.0 + (bounded_raw - 1.0) * MAX_SOURCE_SHRINK * reliability
    return {
        "factor": shrunk,
        "reliability": reliability,
        "games": int(games),
        "players": int(players),
    }


def attach_defensive_opportunity_shadow(projections):
    """Add an idempotent shadow projection; leave primary Projection unchanged."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy()
    result = projections.copy()
    for col in (
        "Defensive opportunity factor", "Defensive opportunity adjustment %",
        "Role-adjusted shadow projection", "Defensive opportunity status",
        "Defensive evidence sources", "Position defense reliability",
        "Archetype defense reliability",
    ):
        result = result.drop(columns=[col], errors="ignore")

    factors, adjustments, shadows, statuses, sources = [], [], [], [], []
    position_reliability, archetype_reliability = [], []
    for _, row in result.iterrows():
        market = str(row.get("Market", ""))
        projection = _number(row.get("Projection"))
        stat = MARKET_STATS.get(market)
        if stat is None or projection is None:
            factors.append(1.0); adjustments.append(0.0)
            shadows.append(projection if projection is not None else math.nan)
            statuses.append("NOT APPLICABLE")
            sources.append("NONE")
            position_reliability.append(0.0); archetype_reliability.append(0.0)
            continue

        signals = []
        p = _source_signal(row, "Position", stat)
        a = _source_signal(row, "Archetype", stat)
        if p:
            signals.append(("POSITION", p))
        if a:
            signals.append(("ARCHETYPE", a))
        if not signals:
            factor = 1.0
            status = "NO QUALIFIED ROLE SAMPLE"
            source_names = "NONE"
        else:
            total_weight = sum(item["reliability"] for _, item in signals)
            log_factor = sum(
                math.log(item["factor"]) * item["reliability"]
                for _, item in signals
            ) / total_weight
            factor = math.exp(log_factor)
            factor = min(1.0 + MAX_TOTAL_ADJUSTMENT,
                         max(1.0 - MAX_TOTAL_ADJUSTMENT, factor))
            source_names = "+".join(name for name, _ in signals)
            status = "SHADOW ONLY — " + source_names
        factors.append(factor)
        adjustments.append((factor - 1.0) * 100.0)
        shadows.append(projection * factor)
        statuses.append(status)
        sources.append(source_names)
        position_reliability.append(p["reliability"] if p else 0.0)
        archetype_reliability.append(a["reliability"] if a else 0.0)

    result["Defensive opportunity factor"] = factors
    result["Defensive opportunity adjustment %"] = adjustments
    result["Role-adjusted shadow projection"] = shadows
    result["Defensive opportunity status"] = statuses
    result["Defensive evidence sources"] = sources
    result["Position defense reliability"] = position_reliability
    result["Archetype defense reliability"] = archetype_reliability

    # Composite shadow lines are derived from the corresponding component shadows.
    if "Player ID" in result.columns:
        for index, row in result.iterrows():
            components = COMPOSITES.get(str(row.get("Market", "")))
            if not components:
                continue
            player_id = str(row.get("Player ID", ""))
            opponent = str(row.get("Opponent", ""))
            mask = (
                result["Player ID"].astype(str).eq(player_id)
                & result["Opponent"].astype(str).eq(opponent)
                & result["Market"].astype(str).isin(components)
            )
            component_rows = result.loc[mask]
            by_market = {str(item["Market"]): item for _, item in component_rows.iterrows()}
            if not all(name in by_market for name in components):
                continue
            shadow = sum(_number(by_market[name].get("Role-adjusted shadow projection")) or 0.0
                         for name in components)
            primary = _number(row.get("Projection"))
            factor = shadow / primary if primary and primary > 0 else 1.0
            result.at[index, "Role-adjusted shadow projection"] = shadow
            result.at[index, "Defensive opportunity factor"] = factor
            result.at[index, "Defensive opportunity adjustment %"] = (factor - 1.0) * 100.0
            result.at[index, "Defensive opportunity status"] = "DERIVED FROM COMPONENT SHADOWS"
            result.at[index, "Defensive evidence sources"] = "COMPONENTS"
    return result
