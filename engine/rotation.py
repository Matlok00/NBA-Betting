"""Historical NBA rotation signals from ESPN player game logs.

Non-appearance is only a proxy: it does not identify whether a player was injured,
rested, suspended, or a coach's DNP. The estimator therefore requires repeated samples,
shrinks effects heavily, and caps the total minutes redistributed.
"""
import math
from bisect import bisect_left, bisect_right
import pandas as pd

ROTATION_ENGINE_VERSION = 2


def _safe_float(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def build_rotation_history(game_logs, roster, as_of_date=None, min_players_per_game=5,
                           active_window_days=45):
    """Build team-game rows with reliable active-roster/non-appearance proxies.

    A teammate is considered active around a historical game only when they appeared
    for the same team within the configured window both before and after that game.
    Team-games with fewer than min_players_per_game observed roster appearances are
    discarded to reduce false absences from incomplete player-log coverage.
    """
    required_logs = {"PLAYER_ID", "TEAM_ABBREVIATION", "EVENT_ID", "GAME_DATE", "MIN"}
    required_roster = {"PLAYER_ID", "TEAM_ABBREVIATION"}
    if game_logs is None or game_logs.empty or not required_logs.issubset(game_logs.columns):
        return pd.DataFrame()
    if roster is None or roster.empty or not required_roster.issubset(roster.columns):
        return pd.DataFrame()

    logs = game_logs.copy()
    players = roster.copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    logs["TEAM_ABBREVIATION"] = logs["TEAM_ABBREVIATION"].astype(str).str.upper()
    logs["EVENT_ID"] = logs["EVENT_ID"].astype(str)
    logs["GAME_DATE"] = pd.to_datetime(logs["GAME_DATE"], utc=True, errors="coerce").dt.tz_convert(None)
    logs["MIN"] = pd.to_numeric(logs["MIN"], errors="coerce")
    logs = logs.dropna(subset=["GAME_DATE", "MIN"])
    logs = logs[(logs["MIN"] > 0) & (logs["EVENT_ID"] != "")]
    if as_of_date is not None:
        cutoff = pd.Timestamp(as_of_date)
        if cutoff.tzinfo is not None:
            cutoff = cutoff.tz_convert(None)
        logs = logs[logs["GAME_DATE"] < cutoff.normalize()]
    if logs.empty:
        return pd.DataFrame()

    players["PLAYER_ID"] = players["PLAYER_ID"].astype(str)
    players["TEAM_ABBREVIATION"] = players["TEAM_ABBREVIATION"].astype(str).str.upper()
    roster_pairs = set(zip(players["TEAM_ABBREVIATION"], players["PLAYER_ID"]))
    logs = logs[[ (team, pid) in roster_pairs for team, pid in zip(logs["TEAM_ABBREVIATION"], logs["PLAYER_ID"]) ]]
    if logs.empty:
        return pd.DataFrame()

    game_groups = []
    for (team, event_id), group in logs.groupby(["TEAM_ABBREVIATION", "EVENT_ID"]):
        if group["PLAYER_ID"].nunique() < int(min_players_per_game):
            continue
        game_date = group["GAME_DATE"].min()
        if pd.isna(game_date):
            continue
        game_groups.append({
            "team": team, "event_id": event_id, "game_date": game_date,
            "appeared_ids": set(group["PLAYER_ID"].astype(str)),
            "minutes_by_id": dict(zip(group["PLAYER_ID"].astype(str), group["MIN"].astype(float))),
        })

    if not game_groups:
        return pd.DataFrame()
    game_groups.sort(key=lambda x: (x["team"], x["game_date"], x["event_id"]))

    by_team = {}
    for game in game_groups:
        by_team.setdefault(game["team"], []).append(game)

    rows = []
    window = pd.Timedelta(days=int(active_window_days))
    for team, games in by_team.items():
        team_roster_ids = {pid for t, pid in roster_pairs if t == team}
        # Index each player's observed game dates once. The previous implementation
        # rescanned every team game for every player-game row (O(G^2 * P)).
        # A sorted date index reduces this to O(G * P * log G) without changing
        # the strict before/after window semantics.
        appearance_dates = {pid: [] for pid in team_roster_ids}
        for observed_game in games:
            for pid in observed_game["appeared_ids"]:
                if pid in appearance_dates:
                    appearance_dates[pid].append(observed_game["game_date"])
        for pid, dates in appearance_dates.items():
            appearance_dates[pid] = sorted(set(dates))

        for game in games:
            nearby_before, nearby_after = {}, {}
            for teammate_id in team_roster_ids:
                dates = appearance_dates.get(teammate_id, [])
                split = bisect_left(dates, game["game_date"])
                has_before = (
                    split > 0
                    and pd.Timedelta(0) < game["game_date"] - dates[split - 1] <= window
                )
                after_split = bisect_right(dates, game["game_date"])
                has_after = (
                    after_split < len(dates)
                    and pd.Timedelta(0) < dates[after_split] - game["game_date"] <= window
                )
                if has_before and has_after:
                    nearby_before[teammate_id] = dates[split - 1]
                    nearby_after[teammate_id] = dates[after_split]
            active_ids = set(nearby_before) & set(nearby_after)
            active_ids |= (game["appeared_ids"] & team_roster_ids)
            absent_ids = active_ids - game["appeared_ids"]
            for player_id in game["appeared_ids"]:
                rows.append({
                    "TEAM_ABBREVIATION": team,
                    "EVENT_ID": game["event_id"],
                    "GAME_DATE": game["game_date"],
                    "PLAYER_ID": player_id,
                    "MIN": game["minutes_by_id"][player_id],
                    "APPEARED_IDS": tuple(sorted(game["appeared_ids"])),
                    "ACTIVE_IDS": tuple(sorted(active_ids)),
                    "ABSENT_IDS": tuple(sorted(absent_ids)),
                })
    return pd.DataFrame(rows)


def estimate_rotation_adjustments(game_logs, roster, injuries, as_of_date=None,
                                  feed_ok=True, min_absent_games=2,
                                  min_present_games=5):
    """Estimate conservative minutes uplift for current OUT teammates.

    The historical comparison is same-player minutes with a teammate absent versus
    present. It is a non-appearance proxy, not a confirmed injury/on-off causal effect.
    """
    empty_meta = {"status": "NO DATA", "history_rows": 0, "team_games": 0,
                  "teams_with_history": 0, "adjusted_players": 0, "out_players": 0,
                  "method": "No verified rotation history"}
    if roster is None or roster.empty:
        return {}, empty_meta
    history = build_rotation_history(game_logs, roster, as_of_date=as_of_date)
    if history.empty:
        return {}, empty_meta

    players = roster.copy()
    players["PLAYER_ID"] = players["PLAYER_ID"].astype(str)
    players["TEAM_ABBREVIATION"] = players["TEAM_ABBREVIATION"].astype(str).str.upper()
    mpg_by_id = {str(r["PLAYER_ID"]): _safe_float(r.get("MIN"))
                 for _, r in players.iterrows()}
    team_by_id = {str(r["PLAYER_ID"]): str(r["TEAM_ABBREVIATION"])
                  for _, r in players.iterrows()}

    out_by_team = {}
    if feed_ok and injuries is not None and not injuries.empty:
        for _, injury in injuries.iterrows():
            if str(injury.get("STATUS", "")).upper() != "OUT":
                continue
            pid = str(injury.get("PLAYER_ID", "") or "")
            team = str(injury.get("TEAM_ABBREVIATION", "") or "").upper()
            if pid and team and team_by_id.get(pid) == team:
                out_by_team.setdefault(team, set()).add(pid)

    adjustments = {}
    for team, out_ids in out_by_team.items():
        team_history = history[history["TEAM_ABBREVIATION"] == team]
        if team_history.empty:
            continue
        candidates = []
        for player_id in team_history["PLAYER_ID"].astype(str).unique():
            if player_id in out_ids:
                continue
            player_games = team_history[team_history["PLAYER_ID"].astype(str) == player_id]
            contributions = []
            evidence = []
            for absent_id in out_ids:
                relevant = player_games[player_games["ACTIVE_IDS"].apply(
                    lambda ids: absent_id in ids
                )]
                absent = relevant[relevant["ABSENT_IDS"].apply(lambda ids: absent_id in ids)]
                present = relevant[relevant["APPEARED_IDS"].apply(lambda ids: absent_id in ids)]
                n_abs, n_pres = len(absent), len(present)
                evidence.append(f"{absent_id}: {n_abs} bez / {n_pres} z")
                if n_abs < int(min_absent_games) or n_pres < int(min_present_games):
                    continue
                mean_abs = float(absent["MIN"].mean())
                mean_pres = float(present["MIN"].mean())
                raw_delta = mean_abs - mean_pres
                if raw_delta <= 0:
                    continue
                reliability = (n_abs / (n_abs + 4.0)) * (n_pres / (n_pres + 8.0))
                contributions.append(raw_delta * reliability)
            if contributions:
                uplift = min(6.0, sum(contributions))
                candidates.append({
                    "player_id": player_id, "uplift": uplift,
                    "evidence": "; ".join(evidence),
                })

        if not candidates:
            continue
        absent_mpg = sum(max(0.0, mpg_by_id.get(pid) or 0.0) for pid in out_ids)
        redistribution_pool = min(absent_mpg * 0.75, 20.0)
        requested = sum(c["uplift"] for c in candidates)
        scale = min(1.0, redistribution_pool / requested) if requested > 0 else 0.0
        for candidate in candidates:
            applied = round(candidate["uplift"] * scale, 1)
            if applied <= 0:
                continue
            adjustments[candidate["player_id"]] = {
                "minutes": applied,
                "status": "HISTORICAL NON-APPEARANCE SIGNAL — PARTIALLY VERIFIED",
                "evidence": candidate["evidence"],
                "out_teammates": ", ".join(sorted(out_ids)),
            }

    meta = {
        "status": "PARTIAL" if adjustments else "HISTORY FOUND — NO RELIABLE UPLIFT",
        "history_rows": int(len(history)),
        "team_games": int(history[["TEAM_ABBREVIATION", "EVENT_ID"]].drop_duplicates().shape[0]),
        "teams_with_history": int(history["TEAM_ABBREVIATION"].nunique()),
        "adjusted_players": int(len(adjustments)),
        "out_players": int(sum(len(v) for v in out_by_team.values())),
        "method": "Same-player minutes with active teammate absent vs present; minimum 2 absent / 5 present; shrinkage and team-level cap.",
    }
    return adjustments, meta
