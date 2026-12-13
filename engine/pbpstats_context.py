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

API_URL = "https://api.pbpstats.com/get-pace-efficiency-summary/nba"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/3.15)"}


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
def fetch_pbpstats_team_context(season, expected_teams=(), timeout_seconds=8):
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
    return team_df, opponent_df, {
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
