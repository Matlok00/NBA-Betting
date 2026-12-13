"""Rolling historical opponent defense by player archetype.

Uses only player-game logs strictly before the target slate date. Rates are
observed per-player-game, not full team totals, because the available log set
may contain only players on current slate rosters. This is diagnostic context:
it never changes the primary projection or betting probability.
"""
import math
import pandas as pd

from .defensive_profiles import MARKET_MAP, STAT_COLUMNS, classify_archetype
from .teams import canonical_team_abbr

ROLLING_DEFENSE_VERSION = 3
DEFAULT_WINDOW_GAMES = 10
MIN_WINDOW_GAMES = 5
MIN_PLAYERS = 3
MIN_BASELINE_OPPONENTS = 8
MAX_RAW_DEVIATION = 0.25
MAX_SHRUNK_DEVIATION = 0.06


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else math.nan
    except (TypeError, ValueError):
        return math.nan


def build_rolling_archetype_defense_profile(
    game_logs, roster, as_of_date, window_games=DEFAULT_WINDOW_GAMES,
    min_team_games=MIN_WINDOW_GAMES, min_players=MIN_PLAYERS,
    min_classification_games=5,
    min_baseline_opponents=MIN_BASELINE_OPPONENTS,
):
    """Build opponent × archetype profile over each opponent's last N games.

    All logs on/after as_of_date are excluded before classification and profile
    construction. Each opponent contributes at most N distinct historical games.
    """
    columns = [
        "Opponent", "Archetype", "Games in window", "Player-games", "Players",
        "Baseline opponents", "Window start", "Window end", "Status", "Sample reliability",
    ]
    for market in MARKET_MAP:
        columns.extend([
            f"Recent observed {market}/player-game",
            f"Recent league {market}/player-game",
            f"Recent {market} raw factor",
            f"Recent {market} shrunk factor",
        ])
    empty_meta = {
        "status": "NO DATA", "log_rows": 0, "profile_rows": 0,
        "covered_rows": 0, "window_games": int(window_games),
        "as_of_date_exclusive": str(as_of_date),
        "sample_scope": "Observed player-game rates from current slate roster players only.",
        "errors": [],
    }
    if (game_logs is None or game_logs.empty or roster is None or roster.empty
            or not {"PLAYER_ID", "EVENT_ID", "OPPONENT", "GAME_DATE"}.issubset(game_logs.columns)
            or "PLAYER_ID" not in roster.columns):
        empty_meta["errors"] = ["Missing game logs, roster IDs, event IDs, opponent or game dates."]
        return pd.DataFrame(columns=columns), empty_meta
    try:
        window_games = int(window_games)
        min_team_games = int(min_team_games)
        min_players = int(min_players)
        min_baseline_opponents = int(min_baseline_opponents)
        if (window_games < 1 or min_team_games < 1 or min_players < 1
                or min_baseline_opponents < 1):
            raise ValueError
    except (TypeError, ValueError):
        empty_meta["status"] = "INVALID CONFIGURATION"
        empty_meta["errors"] = ["Window and sample thresholds must be positive integers."]
        return pd.DataFrame(columns=columns), empty_meta

    logs = game_logs.copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    logs["EVENT_ID"] = logs["EVENT_ID"].astype(str)
    logs["OPPONENT"] = logs["OPPONENT"].fillna("").map(canonical_team_abbr)
    dates = pd.to_datetime(logs["GAME_DATE"], errors="coerce", utc=True)
    cutoff = pd.Timestamp(as_of_date)
    cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
    logs = logs.loc[dates.notna() & (dates < cutoff)].copy()
    logs["GAME_DATE"] = dates.loc[logs.index]
    roster_use = roster[["PLAYER_ID"]].copy()
    roster_use["PLAYER_ID"] = roster_use["PLAYER_ID"].astype(str)
    roster_use = roster_use.drop_duplicates("PLAYER_ID")
    logs = logs.merge(roster_use, on="PLAYER_ID", how="inner", validate="many_to_one")
    logs = logs.drop_duplicates(["PLAYER_ID", "EVENT_ID"])
    logs = logs.loc[
        logs["OPPONENT"].astype(str).str.len().gt(0)
        & logs["EVENT_ID"].astype(str).str.len().gt(0)
    ].copy()
    if logs.empty:
        empty_meta.update({"status": "NO PRE-DATE LOGS", "errors": []})
        return pd.DataFrame(columns=columns), empty_meta

    for stat in STAT_COLUMNS:
        logs[stat] = pd.to_numeric(logs[stat], errors="coerce") if stat in logs else float("nan")
    player_stats = logs.groupby("PLAYER_ID")[STAT_COLUMNS].mean()
    player_stats["GP"] = logs.groupby("PLAYER_ID")["EVENT_ID"].nunique()
    player_stats = player_stats.loc[player_stats["GP"] >= int(min_classification_games)]
    if player_stats.empty:
        empty_meta.update({"status": "NO CLASSIFIABLE PLAYERS", "log_rows": int(len(logs))})
        return pd.DataFrame(columns=columns), empty_meta
    player_stats["Archetype"] = player_stats.apply(classify_archetype, axis=1)
    player_stats = player_stats.loc[player_stats["Archetype"] != "UNKNOWN"]
    if player_stats.empty:
        empty_meta.update({"status": "NO CLASSIFIABLE PLAYERS", "log_rows": int(len(logs))})
        return pd.DataFrame(columns=columns), empty_meta

    logs = logs.merge(
        player_stats[["Archetype"]], left_on="PLAYER_ID", right_index=True,
        how="inner", validate="many_to_one"
    )
    metrics = list(MARKET_MAP.values())
    keys = ["OPPONENT", "Archetype", "EVENT_ID"]
    game_rows = logs.groupby(keys).agg(
        **{stat: (stat, "mean") for stat in metrics},
        **{"Game date": ("GAME_DATE", "min"), "Player count": ("PLAYER_ID", "nunique")}
    ).reset_index()
    game_rows = game_rows.sort_values("Game date")
    # Select N distinct opponent games first, then retain every archetype row
    # belonging to those games. Tail(N) on game_rows would incorrectly count
    # archetype rows rather than actual games.
    opponent_events = (
        game_rows[["OPPONENT", "EVENT_ID", "Game date"]]
        .drop_duplicates(["OPPONENT", "EVENT_ID"])
        .sort_values("Game date")
    )
    selected_events = []
    for _, group in opponent_events.groupby("OPPONENT", sort=False):
        selected_events.append(group.tail(window_games))
    event_frame = pd.concat(selected_events, ignore_index=True) if selected_events else pd.DataFrame()
    recent = game_rows.merge(
        event_frame[["OPPONENT", "EVENT_ID"]].drop_duplicates(),
        on=["OPPONENT", "EVENT_ID"], how="inner", validate="many_to_one"
    ) if not event_frame.empty else pd.DataFrame()
    if recent.empty:
        empty_meta.update({"status": "NO RECENT GAMES", "log_rows": int(len(logs))})
        return pd.DataFrame(columns=columns), empty_meta

    league = recent.groupby("Archetype")[metrics].mean()
    baseline_opponents = recent.groupby("Archetype")["OPPONENT"].nunique().to_dict()
    rows = []
    for (opponent, archetype), group in recent.groupby(["OPPONENT", "Archetype"]):
        games = int(group["EVENT_ID"].nunique())
        event_ids = set(group["EVENT_ID"].astype(str))
        player_mask = (
            (logs["OPPONENT"] == opponent) & (logs["Archetype"] == archetype)
            & logs["EVENT_ID"].astype(str).isin(event_ids)
        )
        recent_player_logs = logs.loc[player_mask]
        player_ids = int(recent_player_logs["PLAYER_ID"].nunique())
        baseline_n = int(baseline_opponents.get(archetype, 0))
        enough_matchup = games >= min_team_games and player_ids >= min_players
        enough_baseline = baseline_n >= min_baseline_opponents
        row = {
            "Opponent": opponent,
            "Archetype": archetype,
            "Games in window": games,
            "Player-games": int(len(recent_player_logs)),
            "Players": player_ids,
            "Baseline opponents": baseline_n,
            "Window start": str(group["Game date"].min().date()),
            "Window end": str(group["Game date"].max().date()),
            "Status": (
                "SUFFICIENT SAMPLE" if enough_matchup and enough_baseline
                else "LIMITED LEAGUE BASELINE" if enough_matchup
                else "INSUFFICIENT MATCHUP SAMPLE"
            ),
            "Sample reliability": round(
                min(1.0, games / float(window_games))
                * min(1.0, player_ids / float(min_players))
                * min(1.0, baseline_n / float(min_baseline_opponents)), 3
            ),
        }
        baseline = league.loc[archetype]
        for market, stat in MARKET_MAP.items():
            value = _number(group[stat].mean())
            base = _number(baseline.get(stat))
            row[f"Recent observed {market}/player-game"] = round(value, 3) if math.isfinite(value) else math.nan
            row[f"Recent league {market}/player-game"] = round(base, 3) if math.isfinite(base) else math.nan
            raw = value / base if math.isfinite(value) and math.isfinite(base) and base > 0 else math.nan
            if math.isfinite(raw):
                raw = min(1.0 + MAX_RAW_DEVIATION, max(1.0 - MAX_RAW_DEVIATION, raw))
                shrunk = 1.0 + (raw - 1.0) * 0.25 * row["Sample reliability"]
                shrunk = min(1.0 + MAX_SHRUNK_DEVIATION, max(1.0 - MAX_SHRUNK_DEVIATION, shrunk))
            else:
                shrunk = math.nan
            row[f"Recent {market} raw factor"] = round(raw, 4) if math.isfinite(raw) else math.nan
            row[f"Recent {market} shrunk factor"] = round(shrunk, 4) if math.isfinite(shrunk) else math.nan
        rows.append(row)

    profile = pd.DataFrame(rows, columns=columns)
    covered = int((profile["Status"] == "SUFFICIENT SAMPLE").sum())
    meta = {
        "status": "OK" if covered else "PARTIAL",
        "log_rows": int(len(logs)),
        "classified_players": int(player_stats.shape[0]),
        "profile_rows": int(len(profile)),
        "covered_rows": covered,
        "window_games": window_games,
        "min_team_games": min_team_games,
        "min_players": min_players,
        "min_baseline_opponents": min_baseline_opponents,
        "baseline_opponents_by_archetype": {
            str(k): int(v) for k, v in baseline_opponents.items()
        },
        "as_of_date_exclusive": str(as_of_date),
        "sample_scope": "Observed per-player-game rates; current slate roster players only, not full team totals.",
        "future_rows_excluded": int((pd.to_datetime(game_logs["GAME_DATE"], errors="coerce", utc=True) >= cutoff).sum()),
        "errors": [],
    }
    return profile.sort_values(["Opponent", "Archetype"]).reset_index(drop=True), meta


def attach_rolling_archetype_defense_context(projections, roster_with_roles, profile):
    """Attach recent matchup evidence as read-only columns; do not alter projections."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy()
    result = projections.copy()
    derived = [
        "Recent archetype defense status", "Recent archetype defense games",
        "Recent archetype defense players", "Recent archetype baseline opponents",
    ] + [f"Recent Archetype {market} factor" for market in MARKET_MAP]
    result = result.drop(columns=derived, errors="ignore")
    if profile is None or profile.empty:
        result["Recent archetype defense status"] = "NO DATA"
        return result
    # The main archetype enrichment runs immediately before this function in the app.
    # Reuse its Archetype column to avoid creating Archetype_x / Archetype_y on merge.
    if "Archetype" not in result.columns:
        if "Archetype" not in roster_with_roles.columns:
            result["Recent archetype defense status"] = "NO ROLE MAPPING"
            return result
        roles = roster_with_roles[["PLAYER_ID", "Archetype"]].copy()
        roles["Player ID"] = roles["PLAYER_ID"].astype(str)
        roles = roles[["Player ID", "Archetype"]].drop_duplicates("Player ID")
        if "Player ID" not in result.columns:
            result["Recent archetype defense status"] = "NO PLAYER ID"
            return result
        result["Player ID"] = result["Player ID"].astype(str)
        result = result.merge(roles, on="Player ID", how="left", validate="many_to_one")
    factors = [f"Recent {market} shrunk factor" for market in MARKET_MAP]
    use = profile[[
        "Opponent", "Archetype", "Games in window", "Players", "Status", *factors
    ]].rename(columns={
        "Games in window": "Recent archetype defense games",
        "Players": "Recent archetype defense players",
        "Status": "Recent archetype defense status",
        **{f"Recent {market} shrunk factor": f"Recent Archetype {market} factor"
           for market in MARKET_MAP},
    })
    result = result.merge(use, on=["Opponent", "Archetype"], how="left", validate="many_to_one")
    result["Recent archetype defense status"] = result["Recent archetype defense status"].fillna("NO MATCHUP SAMPLE")
    return result



TREND_DELTA_THRESHOLD = 0.04


def attach_defensive_trend_context(projections, rolling_profile, season_profile):
    """Compare recent and season opponent factors; descriptive only, no projection changes."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy()
    result = projections.copy()
    derived = ["Defensive trend status"] + [
        name for market in MARKET_MAP
        for name in (f"Defensive trend {market} delta", f"Defensive trend {market} label")
    ]
    result = result.drop(columns=derived, errors="ignore")
    if "Opponent" not in result.columns or "Archetype" not in result.columns:
        result["Defensive trend status"] = "NO MATCHUP KEYS"
        return result
    if rolling_profile is None or rolling_profile.empty or season_profile is None or season_profile.empty:
        result["Defensive trend status"] = "NO COMPARABLE HISTORY"
        return result

    recent_factors = [f"Recent {market} raw factor" for market in MARKET_MAP]
    season_factors = [f"{market} factor" for market in MARKET_MAP]
    recent = rolling_profile[[
        "Opponent", "Archetype", "Status", "Games in window", "Players",
        "Baseline opponents", *recent_factors,
    ]].rename(columns={
        "Status": "_recent_status",
        "Games in window": "_recent_games",
        "Players": "_recent_players",
        "Baseline opponents": "_recent_baseline_opponents",
        **{f"Recent {market} raw factor": f"_recent_{market}" for market in MARKET_MAP},
    })
    season = season_profile[[
        "Opponent", "Archetype", "Status", "Team-games", "Players", *season_factors,
    ]].rename(columns={
        "Status": "_season_status",
        "Team-games": "_season_games",
        "Players": "_season_players",
        **{f"{market} factor": f"_season_{market}" for market in MARKET_MAP},
    })
    context = recent.merge(
        season, on=["Opponent", "Archetype"], how="inner", validate="one_to_one"
    )
    result = result.merge(
        context, on=["Opponent", "Archetype"], how="left", validate="many_to_one"
    )
    enough = (
        result["_recent_status"].eq("SUFFICIENT SAMPLE")
        & result["_season_status"].eq("SUFFICIENT SLATE SAMPLE")
    )
    labels = []
    for market in MARKET_MAP:
        delta_col = f"Defensive trend {market} delta"
        label_col = f"Defensive trend {market} label"
        recent_col, season_col = f"_recent_{market}", f"_season_{market}"
        delta = pd.to_numeric(result[recent_col], errors="coerce") - pd.to_numeric(
            result[season_col], errors="coerce"
        )
        valid = enough & delta.notna()
        result[delta_col] = delta.where(valid).round(4)
        result[label_col] = "NO COMPARABLE SAMPLE"
        result.loc[valid & (delta >= TREND_DELTA_THRESHOLD), label_col] = "DEFENSE WORSENING"
        result.loc[valid & (delta <= -TREND_DELTA_THRESHOLD), label_col] = "DEFENSE IMPROVING"
        result.loc[valid & (delta.abs() < TREND_DELTA_THRESHOLD), label_col] = "STABLE"
        labels.append(label_col)
    result["Defensive trend status"] = (
        "COMPARABLE HISTORY" if bool(enough.any()) else "INSUFFICIENT COMPARABLE HISTORY"
    )
    result = result.drop(columns=[
        col for col in result.columns if col.startswith("_recent_") or col.startswith("_season_")
    ], errors="ignore")
    return result
