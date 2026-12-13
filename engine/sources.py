import io
import re
import requests
import time
import pandas as pd
import streamlit as st
from datetime import date

from .teams import canonical_team_abbr

# NBA EDGE ENGINE source adapter — projection MVP sync marker
NBA_STATS_ADAPTER_VERSION = "tracking-defender-matchups-synergy-v5"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/1.1)"}
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
NBA_SCOREBOARD = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"


def _nba_stats_frames(endpoint_class, attempts=1, timeout_seconds=8, **kwargs):
    """Call NBA Stats with bounded retries that fit inside the app's shared scan budget.

    Four NBA Stats tables are requested concurrently. Cloud-hosted requests have
    repeatedly timed out, so fail fast after one bounded attempt and let independent
    ESPN adapters fill only fields they can verify.
    """
    last_error = None
    for attempt in range(attempts):
        try:
            endpoint = endpoint_class(timeout=timeout_seconds, **kwargs)
            return endpoint.get_data_frames()
        except Exception as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.5)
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
    """Backward-compatible entry point for the dynamic official NBA report adapter."""
    from .official_injuries import fetch_official_injury_report as fetch_dynamic
    return fetch_dynamic()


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




@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_player_tracking_stats(season, budget_seconds=9):
    """Fetch season per-game optical tracking opportunities for passing and rebounding.

    NBA tracking is a separate provider from ESPN. Each measure is fetched
    independently so a partial response remains usable and explicitly labelled.
    """
    from concurrent.futures import ThreadPoolExecutor, wait
    from nba_api.stats.endpoints import leaguedashptstats

    measures = {
        "PASSING": {
            "POTENTIAL_AST", "PASSES_MADE", "PASSES_RECEIVED", "AST_ADJ",
            "SECONDARY_AST", "AST_TO_PASS_PCT", "AST_TO_PASS_PCT_ADJ",
        },
        "REBOUNDING": {
            "REB_CHANCES", "OREB_CHANCES", "DREB_CHANCES",
            "REB_CHANCE_PCT", "OREB_CHANCE_PCT", "DREB_CHANCE_PCT",
            "REB_CHANCE_PCT_ADJ", "REB_CONTEST", "REB_UNCONTEST",
        },
    }

    def fetch_measure(name):
        frame = _nba_stats_frames(
            leaguedashptstats.LeagueDashPtStats,
            timeout_seconds=8,
            season=season,
            season_type_all_star="Regular Season",
            per_mode_simple="PerGame",
            player_or_team="Player",
            pt_measure_type=name.title(),
        )[0]
        if frame is None or frame.empty:
            return pd.DataFrame()
        required_identity = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"]
        if not set(required_identity).issubset(frame.columns):
            raise ValueError(f"{name}: brak kolumn identyfikacyjnych gracza")
        keep = required_identity + ["GP", "MIN"] + sorted(
            col for col in measures[name] if col in frame.columns
        )
        result = frame[[col for col in keep if col in frame.columns]].copy()
        result["PLAYER_ID"] = result["PLAYER_ID"].astype(str)
        if result["PLAYER_ID"].duplicated().any():
            duplicate_ids = result.loc[result["PLAYER_ID"].duplicated(False), "PLAYER_ID"].unique()
            raise ValueError(f"{name}: zduplikowane PLAYER_ID: {', '.join(duplicate_ids[:5])}")
        for col in result.columns:
            if col not in required_identity:
                result[col] = pd.to_numeric(result[col], errors="coerce")
        return result

    pool = ThreadPoolExecutor(max_workers=2)
    futures = {pool.submit(fetch_measure, measure): measure for measure in measures}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    frames, errors = {}, {}
    for future in done:
        measure = futures[future]
        try:
            frames[measure] = future.result()
        except Exception as exc:
            errors[measure] = f"{type(exc).__name__}: {exc}"
    for future in pending:
        future.cancel()
        errors[futures[future]] = "TIMEOUT"
    pool.shutdown(wait=False, cancel_futures=True)

    passing = frames.get("PASSING", pd.DataFrame())
    rebounding = frames.get("REBOUNDING", pd.DataFrame())
    if passing.empty and rebounding.empty:
        raise RuntimeError("NBA Tracking niedostępny: " + " | ".join(
            f"{key}: {value}" for key, value in errors.items()
        ))

    identity = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"]
    if not passing.empty and not rebounding.empty:
        left = passing.rename(columns={"GP": "TRACKING_GP_PASSING", "MIN": "TRACKING_MIN_PASSING"})
        right = rebounding.rename(columns={"GP": "TRACKING_GP_REBOUNDING", "MIN": "TRACKING_MIN_REBOUNDING"})
        right = right.drop(columns=["PLAYER_NAME", "TEAM_ABBREVIATION"], errors="ignore")
        result = left.merge(right, on="PLAYER_ID", how="outer", validate="one_to_one")
        for col in ("PLAYER_NAME", "TEAM_ABBREVIATION"):
            if col + "_x" in result:
                result[col] = result[col + "_x"].combine_first(result.get(col + "_y"))
                result = result.drop(columns=[col + "_x", col + "_y"])
        if "TRACKING_GP_PASSING" not in result and "GP" in result:
            result = result.rename(columns={"GP": "TRACKING_GP_PASSING"})
    else:
        result = passing.copy() if not passing.empty else rebounding.copy()
        result = result.rename(columns={"GP": "TRACKING_GP", "MIN": "TRACKING_MIN"})
    result["TRACKING_PASSING_AVAILABLE"] = not passing.empty
    result["TRACKING_REBOUNDING_AVAILABLE"] = not rebounding.empty
    result.attrs["source_errors"] = errors
    result.attrs["status"] = (
        "OK" if not errors and not passing.empty and not rebounding.empty else "PARTIAL"
    )
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_season_matchups(team_matchups, season, max_workers=12, budget_seconds=10):
    """Fetch historical offensive-player vs defensive-player matchup rows for slate pairings."""
    from concurrent.futures import ThreadPoolExecutor, wait
    from nba_api.stats.endpoints import leagueseasonmatchups
    from nba_api.stats.static import teams as nba_teams

    team_id_by_abbr = {
        canonical_team_abbr(team.get("abbreviation")): int(team["id"])
        for team in nba_teams.get_teams()
    }
    pairs = []
    for offense, defense in team_matchups or ():
        offense, defense = canonical_team_abbr(offense), canonical_team_abbr(defense)
        if offense and defense and offense != defense:
            pairs.append((offense, defense))
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return pd.DataFrame()

    def fetch_pair(pair):
        offense, defense = pair
        if offense not in team_id_by_abbr or defense not in team_id_by_abbr:
            raise ValueError(f"Brak NBA team ID dla {offense} / {defense}")
        frame = _nba_stats_frames(
            leagueseasonmatchups.LeagueSeasonMatchups,
            timeout_seconds=8,
            season=season,
            season_type_playoffs="Regular Season",
            per_mode_simple="Totals",
            off_team_id_nullable=team_id_by_abbr[offense],
            def_team_id_nullable=team_id_by_abbr[defense],
        )[0]
        if frame is None or frame.empty:
            return pd.DataFrame()
        required = {"OFF_PLAYER_ID", "OFF_PLAYER_NAME", "DEF_PLAYER_ID",
                    "DEF_PLAYER_NAME", "MATCHUP_MIN", "PARTIAL_POSS"}
        if not required.issubset(frame.columns):
            raise ValueError("LeagueSeasonMatchups: brak wymaganych kolumn matchupowych")
        result = frame.copy()
        result["OFF_TEAM_ABBREVIATION"] = offense
        result["DEF_TEAM_ABBREVIATION"] = defense
        numeric = [
            "GP", "PARTIAL_POSS", "PLAYER_PTS", "TEAM_PTS",
            "MATCHUP_AST", "MATCHUP_TOV", "MATCHUP_BLK", "MATCHUP_FGM",
            "MATCHUP_FGA", "MATCHUP_FG_PCT", "MATCHUP_FG3M", "MATCHUP_FG3A",
            "MATCHUP_FG3_PCT", "HELP_BLK", "HELP_FGM", "HELP_FGA",
            "HELP_FG_PERC", "MATCHUP_FTM", "MATCHUP_FTA", "SFL",
        ]
        for col in numeric:
            if col in result.columns:
                result[col] = pd.to_numeric(result[col], errors="coerce")
        return result

    pool = ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 16)))
    futures = {pool.submit(fetch_pair, pair): pair for pair in pairs}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    frames, errors = [], []
    for future in done:
        pair = futures[future]
        try:
            frame = future.result()
            if not frame.empty:
                frames.append(frame)
        except Exception as exc:
            errors.append(f"{pair[0]} vs {pair[1]}: {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
        errors.append(f"{futures[future][0]} vs {futures[future][1]}: TIMEOUT")
    pool.shutdown(wait=False, cancel_futures=True)
    result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not result.empty:
        result = result.drop_duplicates(
            ["OFF_TEAM_ABBREVIATION", "DEF_TEAM_ABBREVIATION",
             "OFF_PLAYER_ID", "DEF_PLAYER_ID"], keep="last"
        )
    result.attrs["status"] = "OK" if len(frames) == len(pairs) and not errors else (
        "PARTIAL" if not result.empty else "UNAVAILABLE"
    )
    result.attrs["requested_pairs"] = len(pairs)
    result.attrs["received_pairs"] = len(frames)
    result.attrs["errors"] = errors[:20]
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_nba_playtype_context(season, play_types=None, max_workers=10, budget_seconds=10):
    """Fetch player offensive and team defensive Synergy PPP by play type."""
    from concurrent.futures import ThreadPoolExecutor, wait
    from nba_api.stats.endpoints import synergyplaytypes

    selected = tuple(play_types or (
        "PRBallHandler", "PRRollman", "Transition", "Spotup", "Isolation"
    ))
    jobs = [(play_type, grouping, entity) for play_type in selected
            for grouping, entity in (("offensive", "P"), ("defensive", "T"))]

    def fetch_one(job):
        play_type, grouping, entity = job
        frame = _nba_stats_frames(
            synergyplaytypes.SynergyPlayTypes,
            timeout_seconds=8,
            season=season,
            season_type_all_star="Regular Season",
            per_mode_simple="Totals",
            player_or_team_abbreviation=entity,
            type_grouping_nullable=grouping,
            play_type_nullable=play_type,
        )[0]
        if frame is None or frame.empty:
            return grouping, play_type, pd.DataFrame()
        identity = (["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"]
                    if entity == "P" else ["TEAM_ID", "TEAM_NAME", "TEAM_ABBREVIATION"])
        required = set(identity + ["GP", "POSS", "PPP", "POSS_PCT"])
        if not required.issubset(frame.columns):
            raise ValueError(
                f"Synergy {grouping}/{play_type}: brak kolumn "
                + ", ".join(sorted(required - set(frame.columns)))
            )
        keep = identity + ["PLAY_TYPE", "TYPE_GROUPING", "GP", "POSS", "PPP",
                           "POSS_PCT", "PTS", "FGA", "FGM", "FGMX"]
        result = frame[[col for col in keep if col in frame.columns]].copy()
        result["PLAY_TYPE"] = play_type
        result["TYPE_GROUPING"] = grouping
        for col in ("GP", "POSS", "PPP", "POSS_PCT", "PTS", "FGA", "FGM", "FGMX"):
            if col in result.columns:
                result[col] = pd.to_numeric(result[col], errors="coerce")
        return grouping, play_type, result

    pool = ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), 20)))
    futures = {pool.submit(fetch_one, job): job for job in jobs}
    done, pending = wait(futures, timeout=max(1, int(budget_seconds)))
    offense_frames, defense_frames, errors = [], [], []
    for future in done:
        job = futures[future]
        try:
            grouping, _, frame = future.result()
            if not frame.empty:
                (offense_frames if grouping == "offensive" else defense_frames).append(frame)
        except Exception as exc:
            errors.append(f"{job[0]} {job[1]}: {type(exc).__name__}: {exc}")
    for future in pending:
        future.cancel()
        errors.append(f"{futures[future][0]} {futures[future][1]}: TIMEOUT")
    pool.shutdown(wait=False, cancel_futures=True)
    offense = pd.concat(offense_frames, ignore_index=True) if offense_frames else pd.DataFrame()
    defense = pd.concat(defense_frames, ignore_index=True) if defense_frames else pd.DataFrame()
    expected = len(jobs)
    received = len(offense_frames) + len(defense_frames)
    meta = {
        "status": "OK" if received == expected and not errors else (
            "PARTIAL" if received else "UNAVAILABLE"
        ),
        "requested": expected,
        "received": received,
        "play_types": list(selected),
        "errors": errors[:20],
    }
    return {"player_offense": offense, "team_defense": defense, "meta": meta}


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
               "STL": "STL", "STEALS": "STL", "BLK": "BLK", "BLOCKS": "BLK",
               "FG": "FG", "FIELD GOALS": "FG", "3PT": "3PT", "3P": "3PT",
               "3PM": "FG3M", "3PA": "FG3A", "FGM": "FGM", "FGA": "FGA",
               "FT": "FT", "FTM": "FTM", "FTA": "FTA",
               "GS": "GS", "STARTS": "GS"}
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
                    prefix = {"FG": "FG", "3PT": "FG3", "FT": "FT"}[key]
                    values[prefix + "M"] = float(made)
                    values[prefix + "A"] = float(attempted)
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
            "STL": values.get("STL"), "BLK": values.get("BLK"),
            "FGM": values.get("FGM"), "FGA": values.get("FGA"),
            "FG3M": values.get("FG3M"), "FG3A": values.get("FG3A"),
            "FTM": values.get("FTM"), "FTA": values.get("FTA"),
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
