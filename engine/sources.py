import io
import re
import requests
import time
import pandas as pd
import streamlit as st
from datetime import date

# NBA EDGE ENGINE source adapter — projection MVP sync marker
NBA_STATS_ADAPTER_VERSION = "espn-gamelog-fallback-v2"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/1.1)"}
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
NBA_SCOREBOARD = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"


def _nba_stats_frames(endpoint_class, attempts=2, timeout_seconds=18, **kwargs):
    """Call NBA Stats with bounded retries that fit inside the app's shared scan budget.

    Four NBA Stats tables are requested concurrently. A 60-second timeout multiplied
    by three retries could outlive the app's 45-second budget, leaving abandoned calls
    running while the user starts duplicate requests. Two 18-second attempts plus a
    short backoff keep each provider job bounded below that shared budget.
    """
    last_error = None
    for attempt in range(attempts):
        try:
            endpoint = endpoint_class(timeout=timeout_seconds, **kwargs)
            return endpoint.get_data_frames()
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(1)
    raise RuntimeError(
        f"NBA Stats nie odpowiedział po {attempts} próbach "
        f"(timeout {timeout_seconds} s na próbę). Ostatni błąd: {last_error}"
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
    keep = [c for c in ["PLAYER_ID","PLAYER_NAME","TEAM_ABBREVIATION","GP","MIN","PTS","REB","AST","FGM","FGA","FG_PCT","FG3M","FG3A","FG3_PCT","FTM","FTA","FT_PCT","STL","BLK","TOV","USG_PCT"] if c in df.columns]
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
    keep = [c for c in ["PLAYER_ID","PLAYER_NAME","TEAM_ABBREVIATION","GP","MIN","PTS","REB","AST","FGM","FGA","FG_PCT","FG3M","FG3A","FG3_PCT","FTM","FTA","FT_PCT","STL","BLK","TOV","USG_PCT"] if c in df.columns]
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
        "OPP_REB", "OPP_AST", "OPP_FG3A", "OPP_FG3M", "OPP_FG3_PCT", "OPP_STL", "OPP_BLK"
    ] if c in df.columns]
    return df[keep]




def _parse_espn_gamelog_payload(payload, player_id, player_name, team_abbr, last_n_games):
    """Parse ESPN Web API v3 NBA athlete gamelog into a per-game stat average row."""
    labels = payload.get("labels") or payload.get("names") or []
    label_keys = [str(x).strip().upper() for x in labels]
    event_rows = []
    events = payload.get("events")
    if isinstance(events, list):
        event_rows = [(event, event.get("stats") or []) for event in events if isinstance(event, dict)]
    elif isinstance(events, dict):
        for season_type in payload.get("seasonTypes") or []:
            display = str(season_type.get("displayName", "")).lower()
            if display and "regular" not in display:
                continue
            for category in season_type.get("categories") or []:
                for item in category.get("events") or []:
                    event_id = str(item.get("eventId", ""))
                    event_rows.append((events.get(event_id, {}), item.get("stats") or []))

    parsed = []
    aliases = {
        "MIN": "MIN", "MINUTES": "MIN", "REB": "REB", "REBOUNDS": "REB",
        "AST": "AST", "ASSISTS": "AST", "STL": "STL", "STEALS": "STL",
        "BLK": "BLK", "BLOCKS": "BLK", "PTS": "PTS", "POINTS": "PTS",
        "FG": "FG", "3PT": "3PT", "3P": "3PT", "FT": "FT",
    }
    for event, raw_stats in event_rows:
        if not isinstance(raw_stats, (list, tuple)) or not raw_stats:
            continue
        row_labels = label_keys[-len(raw_stats):]
        if len(row_labels) != len(raw_stats):
            continue
        values = {}
        for label, raw in zip(row_labels, raw_stats):
            key = aliases.get(label)
            try:
                if key in ("FG", "3PT", "FT"):
                    made, attempted = str(raw).split("-", 1)
                    values[key + "M"] = float(made)
                    values[key + "A"] = float(attempted)
                elif key == "MIN":
                    minute_text = str(raw).strip()
                    if ":" in minute_text:
                        minute_part, second_part = minute_text.split(":", 1)
                        values[key] = float(minute_part) + float(second_part) / 60.0
                    else:
                        values[key] = float(minute_text.replace(",", ""))
                elif key:
                    values[key] = float(str(raw).replace(",", ""))
            except (TypeError, ValueError):
                continue
        if values.get("MIN", 0) <= 0:
            continue
        parsed.append({"date": event.get("date") or event.get("gameDate") or "", **values})

    parsed.sort(key=lambda x: str(x.get("date", "")), reverse=True)
    parsed = parsed[:max(1, int(last_n_games))]
    if not parsed:
        return None

    stats = ["MIN", "PTS", "REB", "AST", "STL", "BLK", "FGM", "FGA",
             "3PTM", "3PTA", "FTM", "FTA"]
    out = {"PLAYER_ID": str(player_id), "PLAYER_NAME": player_name,
           "TEAM_ABBREVIATION": team_abbr, "GP": len(parsed)}
    for stat in stats:
        vals = [row[stat] for row in parsed if stat in row]
        out[{"3PTM": "FG3M", "3PTA": "FG3A"}.get(stat, stat)] = (
            sum(vals) / len(vals) if vals else pd.NA
        )
    return out


@st.cache_data(ttl=1800, show_spinner=False)
def fetch_espn_player_recent_form(player_records, season_year, max_workers=24, budget_seconds=24):
    """Fetch ESPN per-player game logs as fallback for NBA Stats L5/L10 failures."""
    from concurrent.futures import ThreadPoolExecutor, wait

    season_end_year = int(str(season_year).split("-")[0]) + 1
    records = list(player_records or [])
    if not records:
        return pd.DataFrame(), pd.DataFrame(), {"requested": 0, "received": 0, "timed_out": 0, "errors": []}

    def fetch_one(record):
        player_id, name, team = record
        url = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{player_id}/gamelog"
        response = requests.get(
            url, params={"season": season_end_year, "seasontype": 2},
            headers={"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/1.1)"},
            timeout=(3, 8)
        )
        response.raise_for_status()
        payload = response.json()
        return (
            _parse_espn_gamelog_payload(payload, player_id, name, team, 5),
            _parse_espn_gamelog_payload(payload, player_id, name, team, 10)
        )

    rows5, rows10, errors = [], [], []
    pool = ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 32)))
    futures = {pool.submit(fetch_one, record): record for record in records}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    for future in done:
        record = futures[future]
        try:
            row5, row10 = future.result()
            if row5:
                rows5.append(row5)
            if row10:
                rows10.append(row10)
        except Exception as exc:
            errors.append(f"{record[1]} ({record[0]}): {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    return (
        pd.DataFrame(rows5), pd.DataFrame(rows10),
        {"requested": len(records), "received": len(rows10),
         "timed_out": len(pending), "errors": errors[:20]}
    )



def _parse_espn_rotation_gamelog(payload, player_id, player_name, team_abbr):
    """Return one row per played game from ESPN's athlete Web API v3 gamelog."""
    labels = [str(x).strip().upper() for x in (payload.get("labels") or payload.get("names") or [])]
    events_payload = payload.get("events") or {}
    event_rows = []
    if isinstance(events_payload, dict):
        for season_type in payload.get("seasonTypes") or []:
            display = str(season_type.get("displayName", "")).lower()
            if display and "regular" not in display:
                continue
            for category in season_type.get("categories") or []:
                for item in category.get("events") or []:
                    event_id = str(item.get("eventId") or "")
                    event_rows.append((event_id, events_payload.get(event_id) or {}, item.get("stats") or []))
    elif isinstance(events_payload, list):
        event_rows = [(str(event.get("id") or event.get("eventId") or ""),
                       event, event.get("stats") or [])
                      for event in events_payload if isinstance(event, dict)]

    aliases = {"MIN": "MIN", "MINUTES": "MIN", "PTS": "PTS", "POINTS": "PTS",
               "REB": "REB", "REBOUNDS": "REB", "AST": "AST", "ASSISTS": "AST",
               "STL": "STL", "BLK": "BLK", "FG": "FG", "3PT": "3PT", "3P": "3PT",
               "FT": "FT", "GS": "GS", "STARTS": "GS"}
    rows = []
    for event_id, event, raw_stats in event_rows:
        if not event_id or not isinstance(raw_stats, (list, tuple)) or not raw_stats:
            continue
        row_labels = labels[-len(raw_stats):]
        if len(row_labels) != len(raw_stats):
            continue
        values = {}
        for label, raw in zip(row_labels, raw_stats):
            key = aliases.get(label)
            try:
                if key == "MIN":
                    minute_text = str(raw).strip()
                    if ":" in minute_text:
                        minute_part, second_part = minute_text.split(":", 1)
                        values["MIN"] = float(minute_part) + float(second_part) / 60.0
                    else:
                        values["MIN"] = float(minute_text.replace(",", ""))
                elif key in ("FG", "3PT", "FT"):
                    made, attempted = str(raw).split("-", 1)
                    values[key + "M"] = float(made)
                    values[key + "A"] = float(attempted)
                elif key:
                    values[key] = float(str(raw).replace(",", ""))
            except (TypeError, ValueError):
                continue
        if values.get("MIN", 0) <= 0:
            continue
        opponent = event.get("opponent") or {}
        rows.append({
            "PLAYER_ID": str(player_id), "PLAYER_NAME": str(player_name),
            "TEAM_ABBREVIATION": str(team_abbr).upper(),
            "EVENT_ID": event_id,
            "GAME_DATE": event.get("gameDate") or event.get("date") or "",
            "OPPONENT": opponent.get("abbreviation") or opponent.get("displayName") or "",
            "MIN": values.get("MIN"),
            "PTS": values.get("PTS"), "REB": values.get("REB"), "AST": values.get("AST"),
            "GS": values.get("GS"),
        })
    return rows


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_espn_rotation_game_logs(player_records, season_year, max_workers=24,
                                  budget_seconds=35):
    """Fetch current-season per-game logs for rotation history; partial data is explicit."""
    from concurrent.futures import ThreadPoolExecutor, wait

    end_year = int(str(season_year).split("-")[0]) + 1
    records = list(player_records or [])
    if not records:
        return pd.DataFrame(), {"requested": 0, "received": 0, "timed_out": 0,
                                "errors": [], "status": "NO DATA"}

    def fetch_one(record):
        player_id, name, team = record
        url = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{player_id}/gamelog"
        response = requests.get(
            url, params={"season": end_year, "seasontype": 2},
            headers={"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/3.1)"},
            timeout=(3, 8)
        )
        response.raise_for_status()
        return _parse_espn_rotation_gamelog(response.json(), player_id, name, team)

    rows, errors = [], []
    pool = ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 32)))
    futures = {pool.submit(fetch_one, record): record for record in records}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    received = 0
    for future in done:
        record = futures[future]
        try:
            player_rows = future.result()
            rows.extend(player_rows)
            if player_rows:
                received += 1
        except Exception as exc:
            errors.append(f"{record[1]} ({record[0]}): {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    frame = pd.DataFrame(rows)
    return frame, {
        "requested": len(records), "received": received, "timed_out": len(pending),
        "errors": errors[:20],
        "status": "OK" if received == len(records) else ("PARTIAL" if received else "UNAVAILABLE"),
        "game_rows": len(frame),
    }


# ESPN roster/stat parsing is implemented in app.py for the mobile MVP.
# Keep this adapter available for other imports, using the same validated ESPN response shape.
ESPN_WEB = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"

@st.cache_data(ttl=1800, show_spinner=False)
def fetch_espn_player_baselines(team_ids, season_year):
    rows, errors = [], []
    aliases = {
        "GP":"GP","MIN":"MIN","PTS":"PTS","REB":"REB","AST":"AST",
        "FGM":"FGM","FGA":"FGA","FG3M":"FG3M","FG3A":"FG3A","FTM":"FTM","FTA":"FTA",
        "STL":"STL","BLK":"BLK"
    }
    def get_json(url, params=None):
        return _get(url, params=params, timeout=25).json()
    def parse(payload):
        out = {}
        def put(label, raw):
            key = str(label).strip().upper()
            target = aliases.get(key)
            if target and raw is not None:
                try: out[target] = float(raw)
                except (TypeError, ValueError): pass
            split = {"FG":("FGM","FGA"),"3PT":("FG3M","FG3A"),"FT":("FTM","FTA")}.get(key)
            if split and isinstance(raw,str) and "-" in raw:
                try: out[split[0]],out[split[1]]=map(float,raw.split("-",1))
                except (TypeError,ValueError): pass
        for cat in payload.get("categories",[]) or []:
            for label,raw in zip(cat.get("labels",[]) or [],cat.get("totals",[]) or []): put(label,raw)
        return out
    for team_id in dict.fromkeys(str(x) for x in team_ids if x):
        try:
            roster=get_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/roster")
            team_abbr=(roster.get("team") or {}).get("abbreviation","")
            athletes=roster.get("athletes") or []
            if not athletes:
                errors.append(f"Team {team_id}: brak athletes[] w rosterze")
                continue
            for athlete in athletes:
                pid=str(athlete.get("id") or "")
                name=athlete.get("fullName") or athlete.get("displayName") or "Unknown"
                if not pid: continue
                try:
                    url=f"{ESPN_WEB}/athletes/{pid}/stats"
                    try: payload=get_json(url,{"season":(int(str(season_year).split("-")[0]) + 1)})
                    except requests.HTTPError: payload=get_json(url)
                    values=parse(payload)
                    if any(k in values for k in ("MIN","PTS","REB","AST")):
                        rows.append({"PLAYER_ID":pid,"PLAYER_NAME":name,"TEAM_ABBREVIATION":team_abbr,**values})
                except Exception as exc: errors.append(f"{name} (ESPN ID {pid}): {exc}")
        except Exception as exc: errors.append(f"Team {team_id}: {exc}")
    frame=pd.DataFrame(rows)
    for col in ["MIN","PTS","REB","AST","FGM","FGA","FG3M","FG3A","FTM","FTA"]:
        if col not in frame.columns: frame[col]=pd.NA
    return frame,errors
