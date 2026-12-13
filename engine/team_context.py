"""ESPN team-stat fallback for NBA Stats outages.

Only explicit per-game fields are accepted. Missing pace/defensive metrics stay missing;
this adapter never derives possessions or opponent allowances from unrelated statistics.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import requests
import pandas as pd
import streamlit as st

ESPN_TEAM_CONTEXT_VERSION = 2
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/3.31)"}

# Keys are deliberately conservative: only labels with an unambiguous meaning map.
_TEAM_ALIASES = {
    "pace": "PACE", "pacefactor": "PACE", "paceper48": "PACE",
    "offrating": "OFF_RATING",
    "offensiverating": "OFF_RATING",
    "defrating": "DEF_RATING", "defensiveefficiency": "DEF_RATING", "defensiverating": "DEF_RATING",
    "netrating": "NET_RATING",
    "pointspergame": "TEAM_PTS", "points": "TEAM_PTS",
    "reboundspergame": "TEAM_REB", "rebounds": "TEAM_REB",
    "assistspergame": "TEAM_AST", "assists": "TEAM_AST",
    "stealspergame": "TEAM_STL", "steals": "TEAM_STL",
    "blockspergame": "TEAM_BLK", "blocks": "TEAM_BLK",
    "fieldgoalsattemptedpergame": "TEAM_FGA", "averagefieldgoalsattempted": "TEAM_FGA",
    "fieldgoalsmadepergame": "TEAM_FGM", "averagefieldgoalsmade": "TEAM_FGM",
    "threepointfieldgoalsattemptedpergame": "TEAM_FG3A",
    "averagethreepointfieldgoalsattempted": "TEAM_FG3A",
    "threepointfieldgoalsmadepergame": "TEAM_FG3M",
    "averagethreepointfieldgoalsmade": "TEAM_FG3M",
    "freethrowsattemptedpergame": "TEAM_FTA", "averagefreethrowsattempted": "TEAM_FTA",
    "freethrowsmadepergame": "TEAM_FTM", "averagefreethrowsmade": "TEAM_FTM",
    "turnoverspergame": "TEAM_TOV", "turnovers": "TEAM_TOV",
}
_OPP_ALIASES = {
    "opppoints": "OPP_PTS", "pointsagainst": "OPP_PTS",
    "opponentpoints": "OPP_PTS", "avgpointsagainst": "OPP_PTS",
    "opprebounds": "OPP_REB", "reboundsagainst": "OPP_REB",
    "opponentrebounds": "OPP_REB", "avgreboundsagainst": "OPP_REB",
    "oppassists": "OPP_AST", "assistsagainst": "OPP_AST",
    "opponentassists": "OPP_AST", "avgassistsagainst": "OPP_AST",
    "oppfieldgoalsattempted": "OPP_FGA", "fieldgoalsattemptedagainst": "OPP_FGA",
    "oppthreepointfieldgoalsmade": "OPP_FG3M", "threepointfieldgoalsmadeagainst": "OPP_FG3M",
    "oppsteals": "OPP_STL", "stealsagainst": "OPP_STL",
    "oppblocks": "OPP_BLK", "blocksagainst": "OPP_BLK",
}

def _key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())

def _walk_stats(node):
    if isinstance(node, dict):
        if any(k in node for k in ("name", "abbreviation", "displayName", "display_name", "shortDisplayName", "short_display_name")):
            yield node
        for value in node.values():
            yield from _walk_stats(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_stats(value)

def parse_espn_team_context(payload, team_abbr):
    """Parse only per-game or explicitly average values from ESPN team statistics."""
    team = {"TEAM_ABBREVIATION": str(team_abbr).upper()}
    opponent = {"TEAM_ABBREVIATION": str(team_abbr).upper()}
    seen = set()
    for item in _walk_stats(payload):
        labels = [item.get(k) for k in ("name", "abbreviation", "displayName", "display_name", "shortDisplayName", "short_display_name")]
        target = None
        for label in labels:
            key = _key(label)
            if key in _TEAM_ALIASES:
                target = ("team", _TEAM_ALIASES[key])
                break
            if key in _OPP_ALIASES:
                target = ("opponent", _OPP_ALIASES[key])
                break
        if not target:
            continue
        # Do not use season totals. ESPN's perGameValue is the accepted field.
        raw = item.get("perGameValue")
        if raw is None:
            raw = item.get("per_game_value")
        if raw is None:
            raw = item.get("perGameDisplayValue")
        if raw is None:
            raw = item.get("per_game_display_value")
        if raw is None:
            raw = item.get("average")
        explicit_rate_label = any(
            ("pergame" in _key(label) or _key(label).startswith("average"))
            for label in labels if label is not None
        )
        if raw is None and explicit_rate_label:
            raw = item.get("value")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if not pd.notna(value) or value < 0:
            continue
        dest, column = target
        marker = (dest, column)
        if marker in seen:
            continue
        seen.add(marker)
        (team if dest == "team" else opponent)[column] = value
    return team, opponent

@st.cache_data(ttl=1800, show_spinner=False)
def fetch_espn_team_context(team_records, max_workers=8, budget_seconds=12):
    """Fetch ESPN team statistics for (ESPN team ID, abbreviation) pairs."""
    from concurrent.futures import wait
    records = list(team_records or [])
    if not records:
        return pd.DataFrame(), pd.DataFrame(), {
            "status": "NO DATA", "requested": 0, "received": 0, "timed_out": 0, "errors": []
        }

    def fetch_one(record):
        team_id, abbr = record
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/statistics"
        response = requests.get(url, headers=HEADERS, timeout=(3, 6))
        response.raise_for_status()
        payload = response.json()
        team, opponent = parse_espn_team_context(payload, abbr)
        # ESPN has changed its statistics response shape more than once. Keep a
        # compact list of observed stat labels so a successful but unrecognised
        # payload is diagnosable rather than silently reported as a timeout.
        labels = sorted({str(item.get(k)) for item in _walk_stats(payload)
                         for k in ("name", "abbreviation", "displayName", "display_name")
                         if item.get(k) is not None})
        if len(team) == 1 and len(opponent) == 1:
            raise ValueError("ESPN returned HTTP 200 but no recognised per-game team metrics; labels="
                             + ", ".join(labels[:30]))
        return team, opponent

    rows_team, rows_opp, errors = [], [], []
    pool = ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 12)))
    futures = {pool.submit(fetch_one, record): record for record in records}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    for future in done:
        record = futures[future]
        try:
            team, opponent = future.result()
            if len(team) > 1:
                rows_team.append(team)
            if len(opponent) > 1:
                rows_opp.append(opponent)
        except Exception as exc:
            errors.append(f"{record[1]} ({record[0]}): {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    team_df, opp_df = pd.DataFrame(rows_team), pd.DataFrame(rows_opp)
    received = len(set(team_df.get("TEAM_ABBREVIATION", pd.Series(dtype=str)).tolist()) |
                   set(opp_df.get("TEAM_ABBREVIATION", pd.Series(dtype=str)).tolist()))
    pace_received = int(team_df.get("PACE", pd.Series(dtype=float)).notna().sum())
    defense_received = int(pd.DataFrame({
        "OPP_PTS": pd.to_numeric(opp_df.get("OPP_PTS", pd.Series(index=opp_df.index, dtype=float)), errors="coerce"),
        "DEF_RATING": pd.to_numeric(opp_df.get("DEF_RATING", pd.Series(index=opp_df.index, dtype=float)), errors="coerce"),
    }).notna().any(axis=1).sum()) if not opp_df.empty else 0
    complete_context = (
        len(records) > 0 and pace_received >= len(records)
        and defense_received >= len(records)
    )
    return team_df, opp_df, {
        "status": "OK" if complete_context else ("PARTIAL" if received else "UNAVAILABLE"),
        "requested": len(records), "received": received, "timed_out": len(pending),
        "pace_received": pace_received, "defense_received": defense_received,
        "team_metrics": sorted(c for c in team_df.columns if c != "TEAM_ABBREVIATION"),
        "opponent_metrics": sorted(c for c in opp_df.columns if c != "TEAM_ABBREVIATION"),
        "team_rate_metrics": sorted(c for c in team_df.columns if c.startswith("TEAM_")),
        "errors": errors[:20],
    }
