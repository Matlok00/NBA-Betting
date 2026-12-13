"""PBP Stats fallback for team pace and opponent scoring efficiency.

The public PBP Stats API exposes team/opponent points per possession (PPP) and
seconds per possession (SPP). Pace is derived as 1,440 / SPP (48-minute team
possessions); opponent points allowed per game is opponent PPP multiplied by
the team's pace. Only explicit provider fields are accepted.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone

import pandas as pd
import requests
import streamlit as st

from .teams import canonical_team_abbr

PBPSTATS_CONTEXT_VERSION = 5
API_URL = "https://api.pbpstats.com/get-pace-efficiency-summary/nba"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/3.20)"}


def _number(value):
    try:
        number = float(value)
        if pd.notna(number):
            return number
    except (TypeError, ValueError):
        pass
    return None


def _results(payload):
    if isinstance(payload, dict):
        rows = payload.get("results")
        if isinstance(rows, list):
            return rows
    return []


def parse_pbpstats_team_context(team_payload, opponent_payload, expected_teams=None):
    """Return team pace/off-rating and opponent allowed points/def-rating frames."""
    expected = {
        canonical_team_abbr(team) for team in (expected_teams or [])
        if canonical_team_abbr(team)
    }
    team_by_abbr = {}
    team_rows = []
    for item in _results(team_payload):
        if not isinstance(item, dict):
            continue
        abbr = canonical_team_abbr(item.get("team_name") or item.get("team_abbreviation"))
        if not abbr or (expected and abbr not in expected):
            continue
        ppp, spp = _number(item.get("ppp")), _number(item.get("spp"))
        row = {"TEAM_ABBREVIATION": abbr, "SOURCE": "PBP Stats"}
        if ppp is not None and 0.70 <= ppp <= 1.50:
            row["OFF_RATING"] = ppp * 100.0
        if spp is not None and 10.0 <= spp <= 22.0:
            pace = 1440.0 / spp
            if 70.0 <= pace <= 115.0:
                row["PACE"] = pace
                team_by_abbr[abbr] = pace
        if len(row) > 2:
            team_rows.append(row)

    opponent_rows = []
    for item in _results(opponent_payload):
        if not isinstance(item, dict):
            continue
        abbr = canonical_team_abbr(item.get("team_name") or item.get("team_abbreviation"))
        if not abbr or (expected and abbr not in expected):
            continue
        ppp = _number(item.get("ppp"))
        if ppp is None or not 0.70 <= ppp <= 1.50:
            continue
        pace = team_by_abbr.get(abbr)
        if pace is None:
            spp = _number(item.get("spp"))
            if spp is not None and 10.0 <= spp <= 22.0:
                candidate = 1440.0 / spp
                pace = candidate if 70.0 <= candidate <= 115.0 else None
        row = {
            "TEAM_ABBREVIATION": abbr,
            "DEF_RATING": ppp * 100.0,
            "SOURCE": "PBP Stats",
        }
        if pace is not None:
            allowed = ppp * pace
            if 60.0 <= allowed <= 160.0:
                row["OPP_PTS"] = allowed
        opponent_rows.append(row)

    return pd.DataFrame(team_rows), pd.DataFrame(opponent_rows)


@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_pbpstats_team_context_cached(season, expected_teams=(), timeout_seconds=8):
    """Fetch team and opponent pace-efficiency tables concurrently from PBP Stats."""
    expected = tuple(sorted({
        canonical_team_abbr(team) for team in (expected_teams or [])
        if canonical_team_abbr(team)
    }))
    params_base = {"Season": str(season), "SeasonType": "Regular Season"}

    def fetch(kind):
        params = {**params_base, "Type": kind}
        response = requests.get(API_URL, params=params, headers=HEADERS,
                                timeout=(3, max(3, int(timeout_seconds))))
        response.raise_for_status()
        payload = response.json()
        rows = _results(payload)
        if not rows:
            raise ValueError(f"PBP Stats {kind}: brak tablicy results")
        return payload

    pool = ThreadPoolExecutor(max_workers=2)
    futures = {
        pool.submit(fetch, "Team"): "Team",
        pool.submit(fetch, "Opponent"): "Opponent",
    }
    done, pending = wait(futures, timeout=max(3, int(timeout_seconds)) + 2)
    payloads, errors = {}, []
    for future in done:
        kind = futures[future]
        try:
            payloads[kind] = future.result()
        except Exception as exc:
            errors.append(f"{kind}: {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
        errors.append(f"{futures[future]}: TIMEOUT")
    pool.shutdown(wait=False, cancel_futures=True)

    team_df, opponent_df = parse_pbpstats_team_context(
        payloads.get("Team", {}), payloads.get("Opponent", {}), expected
    )
    team_count = int(team_df.get("PACE", pd.Series(dtype=float)).notna().sum())
    opponent_count = int(opponent_df.get("OPP_PTS", pd.Series(dtype=float)).notna().sum())
    requested = len(expected)
    received = min(team_count, opponent_count) if requested else max(team_count, opponent_count)
    if team_count >= requested and opponent_count >= requested and requested:
        status = "OK"
    elif team_count or opponent_count:
        status = "PARTIAL"
    else:
        status = "UNAVAILABLE"
    meta = {
        "provider": "PBP Stats",
        "status": status,
        "requested": requested,
        "team_pace_received": team_count,
        "opponent_defense_received": opponent_count,
        "received": received,
        "team_rows": len(team_df),
        "opponent_rows": len(opponent_df),
        "errors": errors,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "definitions": {
            "PACE": "1440 / PBP Stats seconds per possession (SPP)",
            "OPP_PTS": "opponent points per possession (PPP) × team possessions per 48 minutes",
            "DEF_RATING": "opponent PPP × 100",
        },
    }
    # Streamlit caches successful returns, but not raised exceptions. Never
    # cache an outage as a valid empty result for the full 30-minute TTL.
    if status == "UNAVAILABLE":
        raise RuntimeError("; ".join(errors) or "PBP Stats returned no usable team context")
    return team_df, opponent_df, meta


def fetch_pbpstats_team_context(season, expected_teams=(), timeout_seconds=8):
    """Fetch context; transient failures remain retryable instead of being cached."""
    try:
        return _fetch_pbpstats_team_context_cached(season, expected_teams, timeout_seconds)
    except Exception as exc:
        expected = tuple(sorted({
            canonical_team_abbr(team) for team in (expected_teams or ())
            if canonical_team_abbr(team)
        }))
        return pd.DataFrame(), pd.DataFrame(), {
            "provider": "PBP Stats", "status": "UNAVAILABLE",
            "requested": len(expected), "team_pace_received": 0,
            "opponent_defense_received": 0, "received": 0,
            "team_rows": 0, "opponent_rows": 0,
            "errors": [f"{type(exc).__name__}: {exc}"],
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "definitions": {},
            "retryable": True,
        }


TOTALS_API_URL = "https://api.pbpstats.com/get-totals/nba"

# PBP Stats get-totals returns season totals. These aliases are explicit fields
# documented by the provider's team totals tables; each count is converted to
# a per-game-equivalent rate using opponent offensive possessions and team pace.
_OPPONENT_TOTAL_ALIASES = {
    "Points": "OPP_PTS", "Rebounds": "OPP_REB", "Assists": "OPP_AST",
    "FG3M": "OPP_FG3M", "FG3A": "OPP_FG3A", "FG2M": "OPP_FG2M",
    "FG2A": "OPP_FG2A", "Steals": "OPP_STL", "Blocks": "OPP_BLK",
    "Turnovers": "OPP_TOV", "OffRebounds": "OPP_OREB",
    "DefRebounds": "OPP_DREB", "FTA": "OPP_FTA",
    "PtsPutbacks": "OPP_PUTBACK_PTS",
    "SecondChancePoints": "OPP_SECOND_CHANCE_PTS",
}
_OPPONENT_TOTAL_RANGES = {
    "OPP_PTS": (60.0, 160.0), "OPP_REB": (20.0, 75.0),
    "OPP_AST": (5.0, 45.0), "OPP_FG3M": (0.0, 30.0),
    "OPP_FG3A": (0.0, 60.0), "OPP_FG2M": (0.0, 50.0),
    "OPP_FG2A": (0.0, 100.0), "OPP_STL": (0.0, 20.0),
    "OPP_BLK": (0.0, 20.0), "OPP_TOV": (0.0, 30.0),
    "OPP_OREB": (0.0, 30.0), "OPP_DREB": (0.0, 60.0),
    "OPP_FTA": (0.0, 50.0), "OPP_PUTBACK_PTS": (0.0, 50.0),
    "OPP_SECOND_CHANCE_PTS": (0.0, 60.0),
}


def _table_rows(payload):
    if not isinstance(payload, dict):
        return []
    rows = payload.get("multi_row_table_data")
    return rows if isinstance(rows, list) else []


def parse_pbpstats_opponent_totals(payload, team_stats, expected_teams=None):
    """Convert opponent totals to per-game rates, preferring provider GamesPlayed.

    GamesPlayed is the direct denominator for per-game allowed stats and avoids
    depending on the separate pace-summary endpoint. Only if it is absent do
    we use OffPoss plus independently supplied pace.
    """
    expected = {
        canonical_team_abbr(team) for team in (expected_teams or [])
        if canonical_team_abbr(team)
    }
    pace_by_team = {}
    if isinstance(team_stats, pd.DataFrame) and not team_stats.empty:
        for _, row in team_stats.iterrows():
            abbr = canonical_team_abbr(row.get("TEAM_ABBREVIATION"))
            pace = _number(row.get("PACE"))
            if abbr and pace is not None and 70.0 <= pace <= 115.0:
                pace_by_team[abbr] = pace

    def first_number(item, keys):
        for key in keys:
            value = _number(item.get(key))
            if value is not None:
                return value
        return None

    output, observed_keys, recognised = [], set(), set()
    normalization_by_team = {}
    for item in _table_rows(payload):
        if not isinstance(item, dict):
            continue
        observed_keys.update(str(key) for key in item.keys())
        abbr = canonical_team_abbr(
            item.get("TeamAbbreviation") or item.get("team_abbreviation")
            or item.get("team_name") or item.get("Team")
        )
        if not abbr or (expected and abbr not in expected):
            continue

        games_played = first_number(item, ("GamesPlayed", "games_played", "GP", "Games", "GameCount"))
        possessions = first_number(item, ("OffPoss", "off_poss"))
        pace = pace_by_team.get(abbr)
        if games_played is not None and games_played > 0:
            denominator_mode = "GamesPlayed"
            per_game = lambda value: value / games_played
            if possessions is not None and possessions > 0:
                pace = possessions / games_played
        elif possessions is not None and possessions > 0 and pace is not None:
            denominator_mode = "OffPoss × verified PACE"
            per_game = lambda value: value / possessions * pace
        else:
            continue

        row = {
            "TEAM_ABBREVIATION": abbr,
            "SOURCE_OPPONENT_STATS": "PBP Stats get-totals",
            "OPPONENT_STATS_DENOMINATOR": denominator_mode,
            "OPPONENT_STATS_GAMES_PLAYED": games_played if games_played is not None and games_played > 0 else pd.NA,
        }
        if pace is not None and 70.0 <= pace <= 115.0:
            row["OPP_PACE"] = pace
        for provider_key, target in _OPPONENT_TOTAL_ALIASES.items():
            value = first_number(item, (provider_key, provider_key.lower()))
            if value is None or value < 0:
                continue
            rate = per_game(value)
            lower, upper = _OPPONENT_TOTAL_RANGES[target]
            if lower <= rate <= upper:
                row[target] = rate
                recognised.add(provider_key)

        points = first_number(item, ("Points", "points", "PTS"))
        if points is not None and possessions is not None and possessions > 0:
            defensive_rating = 100.0 * points / possessions
            if 80.0 <= defensive_rating <= 140.0:
                row["DEF_RATING"] = defensive_rating
        if "OPP_FGA" not in row and "OPP_FG2A" in row and "OPP_FG3A" in row:
            row["OPP_FGA"] = row["OPP_FG2A"] + row["OPP_FG3A"]
        if "OPP_FGM" not in row and "OPP_FG2M" in row and "OPP_FG3M" in row:
            row["OPP_FGM"] = row["OPP_FG2M"] + row["OPP_FG3M"]
        if row.get("OPP_FG3A", 0) > 0 and "OPP_FG3M" in row:
            row["OPP_FG3_PCT"] = 100.0 * row["OPP_FG3M"] / row["OPP_FG3A"]
        if row.get("OPP_FGA", 0) > 0 and "OPP_FGM" in row:
            row["OPP_FG_PCT"] = 100.0 * row["OPP_FGM"] / row["OPP_FGA"]
        has_defensive_metric = any(
            key.startswith("OPP_") and key != "OPP_PACE"
            for key in row
        ) or "DEF_RATING" in row
        if has_defensive_metric:
            output.append(row)
            normalization_by_team[abbr] = denominator_mode

    frame = pd.DataFrame(output)
    received = int(frame["TEAM_ABBREVIATION"].nunique()) if not frame.empty else 0
    covered = len(set(frame["TEAM_ABBREVIATION"]) & expected) if not frame.empty else 0
    meta = {
        "provider": "PBP Stats get-totals Type=Opponent",
        "status": "OK" if expected and covered == len(expected) else ("PARTIAL" if not frame.empty else "UNAVAILABLE"),
        "requested_teams": len(expected),
        "received_teams": received,
        "teams_with_games_played": sum(v == "GamesPlayed" for v in normalization_by_team.values()),
        "teams_with_possession_fallback": sum(v != "GamesPlayed" for v in normalization_by_team.values()),
        "normalization_by_team": normalization_by_team,
        "recognized_provider_fields": sorted(recognised),
        "output_metrics": sorted(c for c in frame.columns if c.startswith("OPP_") or c == "DEF_RATING"),
        "observed_columns": sorted(observed_keys)[:100],
        "errors": [],
    }
    return frame, meta

@st.cache_data(ttl=1800, show_spinner=False)
def _fetch_pbpstats_opponent_totals_cached(season, team_stats, expected_teams=(), timeout_seconds=8):
    """Fetch league-wide opponent totals and normalize them using verified team pace."""
    expected = tuple(sorted({
        canonical_team_abbr(team) for team in (expected_teams or [])
        if canonical_team_abbr(team)
    }))
    params = {
        "Season": str(season), "SeasonType": "Regular Season",
        "Type": "Opponent", "StarterState": "All",
    }
    response = requests.get(
        TOTALS_API_URL, params=params, headers=HEADERS,
        timeout=(3, max(3, int(timeout_seconds)))
    )
    response.raise_for_status()
    payload = response.json()
    rows = _table_rows(payload)
    if not rows:
        raise ValueError(
            "PBP Stats get-totals: brak multi_row_table_data; "
            f"pola odpowiedzi={sorted(payload.keys()) if isinstance(payload, dict) else type(payload).__name__}"
        )
    frame, meta = parse_pbpstats_opponent_totals(payload, team_stats, expected)
    if frame.empty:
        raise ValueError("PBP Stats get-totals returned no usable opponent metrics")
    meta["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return frame, meta


def fetch_pbpstats_opponent_totals(season, team_stats, expected_teams=(), timeout_seconds=8):
    """Fetch opponent totals; outages/schema failures are not cached."""
    try:
        return _fetch_pbpstats_opponent_totals_cached(
            season, team_stats, expected_teams, timeout_seconds
        )
    except Exception as exc:
        expected = tuple(sorted({
            canonical_team_abbr(team) for team in (expected_teams or ())
            if canonical_team_abbr(team)
        }))
        return pd.DataFrame(), {
            "provider": "PBP Stats get-totals Type=Opponent",
            "status": "UNAVAILABLE", "requested_teams": len(expected),
            "received_teams": 0, "recognized_provider_fields": [],
            "output_metrics": [], "observed_columns": [],
            "errors": [f"{type(exc).__name__}: {exc}"],
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "retryable": True,
        }
