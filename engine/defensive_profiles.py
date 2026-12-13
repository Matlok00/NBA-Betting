"""Opponent defensive profiles by player archetype.

Archetypes are assigned from each player's pre-cutoff per-game production. The
opponent profile reports observed opponent-facing player-game rates, not team
totals: this remains valid when only a subset of each historical opponent roster
is present (as in the current-slate ESPN roster sample).
"""
import math
import pandas as pd

from .teams import canonical_team_abbr

STAT_COLUMNS = ["PTS", "REB", "AST", "FG3M", "FG3A", "FGA", "FTA", "STL", "BLK", "MIN"]
MARKET_MAP = {
    "PTS": "PTS", "REB": "REB", "AST": "AST", "3PM": "FG3M",
    "3PA": "FG3A", "FGA": "FGA", "FTA": "FTA", "STL": "STL", "BLK": "BLK",
}
MIN_CLASSIFICATION_GAMES = 5
MIN_PROFILE_TEAM_GAMES = 5
MIN_PROFILE_PLAYERS = 3


def _safe_num(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else math.nan
    except (TypeError, ValueError):
        return math.nan


def classify_archetype(stats):
    """Return one transparent primary role from per-game averages; unknown if weak."""
    ast = _safe_num(stats.get("AST"))
    fga = _safe_num(stats.get("FGA"))
    fg3a = _safe_num(stats.get("FG3A"))
    fta = _safe_num(stats.get("FTA"))
    reb = _safe_num(stats.get("REB"))
    blk = _safe_num(stats.get("BLK"))
    gp = _safe_num(stats.get("GP"))
    if not all(math.isfinite(x) for x in (ast, fga, fg3a, fta, reb, blk, gp)):
        return "UNKNOWN"
    if gp < MIN_CLASSIFICATION_GAMES or fga < 1:
        return "UNKNOWN"
    three_rate = fg3a / fga
    if ast >= 5.0 and ast / max(fga, 1.0) >= 0.35:
        return "PRIMARY_CREATOR"
    if blk >= 1.4 and reb >= 5.0:
        return "RIM_PROTECTOR"
    if reb >= 8.0 and blk < 1.4:
        return "REBOUNDER"
    if fta >= 4.0 and three_rate <= 0.28 and fga >= 9.0:
        return "RIM_ATTACKER"
    if fg3a >= 5.0 and three_rate >= 0.38:
        return "PERIMETER_SHOOTER"
    return "TWO_WAY_WING"


def build_archetype_defense_profile(game_logs, roster, as_of_date=None,
                                    min_classification_games=MIN_CLASSIFICATION_GAMES,
                                    min_team_games=MIN_PROFILE_TEAM_GAMES,
                                    min_players=MIN_PROFILE_PLAYERS):
    """Build opponent × archetype player-game allowed rates using pre-date data only."""
    empty = pd.DataFrame()
    meta = {"status": "NO DATA", "log_rows": 0, "classified_players": 0,
            "profile_rows": 0, "covered_rows": 0, "errors": []}
    required_roster = {"PLAYER_ID"}
    required_logs = {"PLAYER_ID", "EVENT_ID", "OPPONENT"}
    if (game_logs is None or game_logs.empty or roster is None or roster.empty
            or not required_roster.issubset(roster.columns)
            or not required_logs.issubset(game_logs.columns)):
        meta["errors"] = ["Missing game logs, roster or event identifiers."]
        return empty, meta
    if "GAME_DATE" not in game_logs.columns and as_of_date is not None:
        meta["errors"] = ["GAME_DATE required for strict as-of filtering."]
        return empty, meta

    logs = game_logs.copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    logs["EVENT_ID"] = logs["EVENT_ID"].astype(str)
    logs["OPPONENT"] = logs["OPPONENT"].fillna("").map(canonical_team_abbr)
    if "GAME_DATE" in logs.columns:
        dates = pd.to_datetime(logs["GAME_DATE"], errors="coerce", utc=True)
        if as_of_date is not None:
            cutoff = pd.Timestamp(as_of_date)
            cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
            logs = logs.loc[dates < cutoff].copy()
            dates = dates.loc[logs.index]
        logs["GAME_DATE"] = dates
    elif as_of_date is not None:
        meta["errors"] = ["GAME_DATE required for strict as-of filtering."]
        return empty, meta

    roster_columns = ["PLAYER_ID"] + (["POSITION"] if "POSITION" in roster.columns else [])
    roster_use = roster[roster_columns].copy()
    roster_use["PLAYER_ID"] = roster_use["PLAYER_ID"].astype(str)
    logs = logs.merge(roster_use, on="PLAYER_ID", how="inner", validate="many_to_one")
    for col in STAT_COLUMNS:
        logs[col] = pd.to_numeric(logs[col], errors="coerce") if col in logs else float("nan")
    logs = logs.drop_duplicates(["PLAYER_ID", "EVENT_ID"])
    logs = logs.loc[logs["OPPONENT"].astype(str).str.len().gt(0)
                    & logs["EVENT_ID"].str.len().gt(0)].copy()
    if logs.empty:
        meta.update({"status": "NO MATCHED LOGS", "log_rows": 0})
        return empty, meta

    player_stats = logs.groupby("PLAYER_ID")[STAT_COLUMNS].mean()
    player_gp = logs.groupby("PLAYER_ID")["EVENT_ID"].nunique()
    player_stats["GP"] = player_gp
    player_stats = player_stats.loc[player_stats["GP"] >= int(min_classification_games)]
    player_stats["Archetype"] = player_stats.apply(classify_archetype, axis=1)
    player_stats = player_stats.loc[player_stats["Archetype"] != "UNKNOWN"]
    if player_stats.empty:
        meta.update({"status": "NO CLASSIFIABLE PLAYERS", "log_rows": int(len(logs))})
        return empty, meta

    logs = logs.merge(player_stats[["Archetype"]], left_on="PLAYER_ID", right_index=True,
                      how="inner", validate="many_to_one")
    metrics = list(MARKET_MAP.values())
    keys = ["OPPONENT", "Archetype", "EVENT_ID"]
    game_rows = logs.groupby(keys)[metrics].mean().reset_index()
    game_rows["Player count"] = logs.groupby(keys)["PLAYER_ID"].nunique().values

    league = game_rows.groupby("Archetype")[metrics].mean()
    rows = []
    for (opponent, archetype), group in game_rows.groupby(["OPPONENT", "Archetype"]):
        player_ids = logs.loc[
            (logs["OPPONENT"] == opponent) & (logs["Archetype"] == archetype), "PLAYER_ID"
        ].nunique()
        team_games = int(group["EVENT_ID"].nunique())
        row = {
            "Opponent": opponent, "Archetype": archetype,
            "Team-games": team_games, "Player-games": int(
                logs.loc[(logs["OPPONENT"] == opponent) & (logs["Archetype"] == archetype)].shape[0]
            ),
            "Players": int(player_ids),
            "Status": "SUFFICIENT SLATE SAMPLE" if team_games >= int(min_team_games)
                      and player_ids >= int(min_players) else "INSUFFICIENT SAMPLE",
        }
        means = group[metrics].mean()
        baseline = league.loc[archetype]
        for market, stat in MARKET_MAP.items():
            value, base = means.get(stat), baseline.get(stat)
            row[f"Observed {market}/player-game"] = round(float(value), 3) if pd.notna(value) else math.nan
            row[f"League {market}/player-game"] = round(float(base), 3) if pd.notna(base) else math.nan
            row[f"{market} factor"] = (
                round(float(value) / float(base), 4)
                if pd.notna(value) and pd.notna(base) and float(base) > 0 else math.nan
            )
        rows.append(row)

    profile = pd.DataFrame(rows)
    covered = int((profile["Status"] == "SUFFICIENT SLATE SAMPLE").sum())
    meta.update({
        "status": "OK" if covered else "PARTIAL",
        "log_rows": int(len(logs)),
        "classified_players": int(player_stats.shape[0]),
        "profile_rows": int(len(profile)), "covered_rows": covered,
        "as_of_date_exclusive": str(as_of_date) if as_of_date is not None else "NOT SET",
        "classification_min_games": int(min_classification_games),
        "profile_min_team_games": int(min_team_games),
        "profile_min_players": int(min_players),
        "sample_scope": "Current slate roster players only; per-player-game rates, not full team totals.",
        "errors": [],
    })
    return profile, meta


def attach_archetype_defense_context(projections, roster, profile):
    """Attach archetype matchup fields for inspection; never alters projections."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy()
    result = projections.copy()
    derived = ["Archetype", "Archetype defense status", "Archetype defense team-games",
               "Archetype defense player-games", "Archetype defense players"]
    derived += [f"Archetype {market} factor" for market in MARKET_MAP]
    result = result.drop(columns=derived, errors="ignore")
    if roster is None or roster.empty or profile is None or profile.empty:
        result["Archetype"] = "UNKNOWN"
        result["Archetype defense status"] = "NO DATA"
        return result
    if "PLAYER_ID" not in roster.columns:
        result["Archetype"] = "UNKNOWN"
        result["Archetype defense status"] = "NO PLAYER ID"
        return result
    # Archetype is supplied by the profile's classified player table in the caller.
    # This function only joins an explicitly prepared player-role mapping.
    if "Archetype" not in roster.columns:
        result["Archetype"] = "UNKNOWN"
        result["Archetype defense status"] = "NO ROLE MAPPING"
        return result
    roles = roster[["PLAYER_ID", "Archetype"]].copy()
    roles["Player ID"] = roles["PLAYER_ID"].astype(str)
    roles = roles[["Player ID", "Archetype"]].drop_duplicates("Player ID")
    result["Player ID"] = result["Player ID"].astype(str)
    result = result.merge(roles, on="Player ID", how="left", validate="many_to_one")
    factors = [f"{market} factor" for market in MARKET_MAP]
    keep = ["Opponent", "Archetype", "Team-games", "Player-games", "Players", "Status"] + factors
    use = profile[keep].rename(columns={
        f"{market} factor": f"Archetype {market} factor" for market in MARKET_MAP
    })
    result = result.merge(use, on=["Opponent", "Archetype"], how="left",
                          validate="many_to_one")
    result = result.rename(columns={
        "Team-games": "Archetype defense team-games",
        "Player-games": "Archetype defense player-games",
        "Players": "Archetype defense players",
        "Status": "Archetype defense status",
    })
    result["Archetype defense status"] = result["Archetype defense status"].fillna("NO MATCHUP SAMPLE")
    return result


def build_player_archetype_map(game_logs, as_of_date=None,
                               min_classification_games=MIN_CLASSIFICATION_GAMES):
    """Return player-ID → archetype map, using only logs before the optional cutoff."""
    if (game_logs is None or game_logs.empty
            or not {"PLAYER_ID", "EVENT_ID"}.issubset(game_logs.columns)):
        return pd.DataFrame(columns=["PLAYER_ID", "Archetype"])
    logs = game_logs.copy()
    if as_of_date is not None:
        if "GAME_DATE" not in logs:
            return pd.DataFrame(columns=["PLAYER_ID", "Archetype"])
        dates = pd.to_datetime(logs["GAME_DATE"], errors="coerce", utc=True)
        cutoff = pd.Timestamp(as_of_date)
        cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
        logs = logs.loc[dates < cutoff].copy()
    for col in STAT_COLUMNS:
        logs[col] = pd.to_numeric(logs[col], errors="coerce") if col in logs else float("nan")
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    stats = logs.groupby("PLAYER_ID")[STAT_COLUMNS].mean()
    stats["GP"] = logs.groupby("PLAYER_ID")["EVENT_ID"].nunique()
    stats = stats.loc[stats["GP"] >= int(min_classification_games)]
    stats["Archetype"] = stats.apply(classify_archetype, axis=1)
    return stats.reset_index()[["PLAYER_ID", "Archetype"]]
