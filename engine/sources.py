import io
import re
import requests
import time
import pandas as pd
import streamlit as st
from datetime import date

# NBA EDGE ENGINE source adapter — projection MVP sync marker
NBA_STATS_ADAPTER_VERSION = "retry60-diagnostic-1"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/1.1)"}
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
NBA_SCOREBOARD = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"


def _nba_stats_frames(endpoint_class, attempts=3, **kwargs):
    """Call NBA Stats with a longer timeout and bounded retries."""
    last_error = None
    for attempt in range(attempts):
        try:
            endpoint = endpoint_class(timeout=60, **kwargs)
            return endpoint.get_data_frames()
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(
        f"NBA Stats nie odpowiedział po {attempts} próbach (timeout 60 s). "
        f"Ostatni błąd: {last_error}"
    ) from last_error

def _get(url, params=None, timeout=20):
    r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r

@st.cache_data(ttl=300, show_spinner=False)
def fetch_espn_slate(date_yyyymmdd):
    data = _get(ESPN_SCOREBOARD, {"dates": date_yyyymmdd}).json()
    rows = []
    for event in data.get("events", []):
        comp = (event.get("competitions") or [{}])[0]
        teams = comp.get("competitors", [])
        home = next((t for t in teams if t.get("homeAway") == "home"), {})
        away = next((t for t in teams if t.get("homeAway") == "away"), {})
        rows.append({
            "away": away.get("team",{}).get("abbreviation",""),
            "home": home.get("team",{}).get("abbreviation",""),
            "away_id": away.get("team",{}).get("id",""),
            "home_id": home.get("team",{}).get("id",""),
            "event_id": event.get("id",""),
            "status": event.get("status",{}).get("type",{}).get("detail",""),
            "start": event.get("date",""),
            "source": "ESPN"
        })
    return rows

@st.cache_data(ttl=300, show_spinner=False)
def fetch_nba_scoreboard(day: date):
    # NBA's live scoreboard endpoint represents the current date; it cannot reliably query arbitrary historic/future dates.
    # We therefore only use it for the current local/UTC date and mark unsupported dates unavailable.
    from datetime import datetime, timezone
    utc_day = datetime.now(timezone.utc).date()
    if day != utc_day:
        raise RuntimeError("Oficjalny live scoreboard NBA obsługuje bieżącą datę. Dla innych dat brak drugiego feedu scoreboard w tym adapterze.")
    payload = _get(NBA_SCOREBOARD).json()
    games = payload.get("scoreboard", {}).get("games", [])
    rows = []
    for g in games:
        rows.append({
            "away": g.get("awayTeam",{}).get("teamTricode",""),
            "home": g.get("homeTeam",{}).get("teamTricode",""),
            "status": g.get("gameStatusText",""),
            "start": g.get("gameTimeUTC",""),
            "source": "NBA Stats"
        })
    return rows

def season_for_date(day):
    y = day.year
    # NBA season begins in autumn; Dec 2026 belongs to 2026-27.
    start = y if day.month >= 10 else y - 1
    return f"{start}-{str(start+1)[-2:]}"

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_player_stats(season):
    from nba_api.stats.endpoints import leaguedashplayerstats
    df = _nba_stats_frames(
        leaguedashplayerstats.LeagueDashPlayerStats,
        season=season, per_mode_detailed="PerGame", measure_type_detailed_defense="Base"
    )[0]
    keep = [c for c in ["PLAYER_ID","PLAYER_NAME","TEAM_ABBREVIATION","GP","MIN","PTS","REB","AST","FGM","FGA","FG_PCT","FG3M","FG3A","FG3_PCT","FTM","FTA","FT_PCT","TOV","USG_PCT"] if c in df.columns]
    return df[keep].sort_values("MIN", ascending=False)

@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_team_stats(season):
    from nba_api.stats.endpoints import leaguedashteamstats
    df = _nba_stats_frames(
        leaguedashteamstats.LeagueDashTeamStats,
        season=season, per_mode_detailed="PerGame", measure_type_detailed_defense="Advanced"
    )[0]
    keep = [c for c in ["TEAM_NAME","TEAM_ABBREVIATION","GP","PACE","OFF_RATING","DEF_RATING","NET_RATING","AST_PCT","REB_PCT","EFG_PCT"] if c in df.columns]
    return df[keep].sort_values("NET_RATING", ascending=False)

def fetch_official_injury_report():
    """
    Best-effort official PDF discovery. NBA's public report filenames are date/time-stamped
    and can change. If discovery/parsing fails, return UNAVAILABLE rather than guessing.
    """
    urls = [
        "https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-12_06_00PM.pdf",
        "https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-12_05_00PM.pdf",
    ]
    errors = []
    for url in urls:
        try:
            r = _get(url, timeout=15)
            if r.headers.get("content-type","").lower().find("pdf") < 0 and not r.content.startswith(b"%PDF"):
                continue
            import pdfplumber
            rows = []
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                text = "\n".join(p.extract_text() or "" for p in pdf.pages)
            for line in text.splitlines():
                if any(s in line.upper() for s in ["OUT","QUESTIONABLE","DOUBTFUL","PROBABLE"]):
                    rows.append({"Report line": line[:300]})
            return {"rows": rows, "status": "PARTIALLY VERIFIED", "detail": "Pobrano oficjalny PDF NBA. Parser tekstu może nie odczytać wszystkich tabel; zweryfikuj raport źródłowy.", "url": url}
        except Exception as e:
            errors.append(str(e))
    return {"rows": [], "status": "UNAVAILABLE", "detail": "Nie udało się odnaleźć/pobrać aktualnego oficjalnego PDF. Nie użyto zastępczych statusów. " + " | ".join(errors[:2])}


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_nba_player_recent_stats(season, last_n_games=10):
    """Recent per-game baseline. Tracking opportunities are not supplied by this endpoint."""
    from nba_api.stats.endpoints import leaguedashplayerstats
    df = _nba_stats_frames(
        leaguedashplayerstats.LeagueDashPlayerStats,
        season=season, last_n_games=last_n_games, per_mode_detailed="PerGame",
        measure_type_detailed_defense="Base"
    )[0]
    keep = [c for c in ["PLAYER_ID","PLAYER_NAME","TEAM_ABBREVIATION","GP","MIN","PTS","REB","AST","FGM","FGA","FG_PCT","FG3M","FG3A","FG3_PCT","FTM","FTA","FT_PCT","TOV","USG_PCT"] if c in df.columns]
    return df[keep]


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_team_opponent_stats(season):
    """Opponent production allowed per game by team, from NBA Stats."""
    from nba_api.stats.endpoints import leaguedashteamstats
    df = _nba_stats_frames(
        leaguedashteamstats.LeagueDashTeamStats,
        season=season, per_mode_detailed="PerGame",
        measure_type_detailed_defense="Opponent"
    )[0]
    keep = [c for c in [
        "TEAM_ABBREVIATION", "OPP_PTS", "OPP_FGA", "OPP_FG_PCT",
        "OPP_REB", "OPP_AST", "OPP_FG3A", "OPP_FG3M", "OPP_FG3_PCT"
    ] if c in df.columns]
    return df[keep]


# ESPN-only fallback: avoids stats.nba.com entirely for player baselines.
ESPN_WEB = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"

def _espn_json(url, params=None):
    response = _get(url, params=params, timeout=25)
    return response.json()

def _walk_espn_stats(payload):
    """Extract named numeric stats from ESPN's nested athlete stats payload."""
    found = {}
    def walk(node):
        if isinstance(node, dict):
            name = node.get("name") or node.get("abbreviation")
            value = node.get("value")
            if name is not None and value is not None:
                try:
                    found[str(name).lower()] = float(value)
                except (TypeError, ValueError):
                    pass
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(payload)
    aliases = {
        "pts":"PTS", "points":"PTS", "avgpoints":"PTS",
        "reb":"REB", "rebounds":"REB", "avgrebounds":"REB",
        "ast":"AST", "assists":"AST", "avgassists":"AST",
        "min":"MIN", "minutes":"MIN", "avgminutes":"MIN", "gp":"GP", "gamesplayed":"GP",
        "fgm":"FGM", "fieldgoalsmade":"FGM",
        "fga":"FGA", "fieldgoalsattempted":"FGA",
        "fg3m":"FG3M", "threepointfieldgoalsmade":"FG3M",
        "fg3a":"FG3A", "threepointfieldgoalsattempted":"FG3A",
        "ftm":"FTM", "freethrowsmade":"FTM",
        "fta":"FTA", "freethrowsattempted":"FTA",
        "stl":"STL", "steals":"STL", "blk":"BLK", "blocks":"BLK"
    }
    return {aliases[k]:v for k,v in found.items() if k in aliases}

@st.cache_data(ttl=1800, show_spinner=False)
def fetch_espn_player_baselines(team_ids, season_year):
    """Fetch roster-based player stats from ESPN, one team/player at a time."""
    rows, errors = [], []
    for team_id in dict.fromkeys(str(x) for x in team_ids if x):
        try:
            roster = _espn_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/roster")
            team_abbr = roster.get("team", {}).get("abbreviation", "") if isinstance(roster, dict) else ""
            athletes = []
            def collect(node):
                if isinstance(node, dict):
                    if node.get("id") and (node.get("fullName") or node.get("displayName")):
                        athletes.append(node)
                    for v in node.values(): collect(v)
                elif isinstance(node, list):
                    for v in node: collect(v)
            collect(roster)
            seen = set()
            for athlete in athletes:
                pid = str(athlete.get("id"))
                if pid in seen: continue
                seen.add(pid)
                try:
                    stats = _espn_json(f"{ESPN_WEB}/athletes/{pid}/stats", {"season":season_year})
                    values = _walk_espn_stats(stats)
                    if not values or not any(k in values for k in ("PTS","REB","AST")):
                        continue
                    rows.append({
                        "PLAYER_ID":pid,
                        "PLAYER_NAME":athlete.get("fullName") or athlete.get("displayName") or "Unknown",
                        "TEAM_ABBREVIATION":athlete.get("team",{}).get("abbreviation",team_abbr),
                        "GP":values.get("GP",0), **values
                    })
                except Exception as exc:
                    errors.append(f"{athlete.get('fullName',pid)}: {exc}")
        except Exception as exc:
            errors.append(f"Team {team_id}: {exc}")
    frame = pd.DataFrame(rows)
    if not frame.empty:
        for col in ["MIN","PTS","REB","AST","FGM","FGA","FG3M","FG3A","FTM","FTA"]:
            if col not in frame: frame[col] = pd.NA
    return frame, errors
