from datetime import datetime
import hashlib
from io import BytesIO
import traceback
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import requests

import importlib

# Load the shared team normalizer before any engine module that imports its
# functions directly. This avoids stale function references after Streamlit
# reruns/redeploys and keeps all providers on the same canonical team rules.
import engine.teams as teams_module
if getattr(teams_module, "TEAM_NORMALIZATION_VERSION", 0) < 3:
    importlib.reload(teams_module)

import engine.minutes as minutes_module
if getattr(minutes_module, "MINUTES_ENGINE_VERSION", 0) < 2:
    importlib.reload(minutes_module)
import engine.projections as projections_module
import engine.sources as source_module
if (not hasattr(source_module, "fetch_espn_player_recent_form")
        or not hasattr(source_module, "fetch_espn_rotation_game_logs")
        or not hasattr(source_module, "fetch_nba_player_tracking_stats")
        or not hasattr(source_module, "fetch_nba_season_matchups")
        or not hasattr(source_module, "fetch_nba_playtype_context")):
    importlib.reload(source_module)
from engine.budget import run_within_budget
import engine.data_quality as data_quality_module
if getattr(data_quality_module, "ROSTER_VALIDATION_VERSION", 0) < 2:
    importlib.reload(data_quality_module)
validate_player_roster = data_quality_module.validate_player_roster
import engine.injuries as injury_module
import engine.official_injuries as official_injury_module
import engine.team_context as team_context_module
if getattr(team_context_module, "ESPN_TEAM_CONTEXT_VERSION", 0) < 2:
    importlib.reload(team_context_module)
import engine.pbpstats_context as pbpstats_context_module
if (getattr(pbpstats_context_module, "PBPSTATS_CONTEXT_VERSION", 0) < 5
        or not hasattr(pbpstats_context_module, "fetch_pbpstats_opponent_totals")):
    importlib.reload(pbpstats_context_module)
if getattr(injury_module, "INJURY_RECONCILIATION_VERSION", 0) < 2:
    importlib.reload(injury_module)
if getattr(official_injury_module, "OFFICIAL_INJURY_ADAPTER_VERSION", 0) < 1:
    importlib.reload(official_injury_module)
apply_availability = injury_module.apply_availability
fetch_espn_injuries = injury_module.fetch_espn_injuries
reconcile_injury_sources = injury_module.reconcile_injury_sources
from engine.players import match_recent_to_espn
import engine.rotation as rotation_module
if getattr(rotation_module, "ROTATION_ENGINE_VERSION", 0) < 2:
    importlib.reload(rotation_module)
estimate_rotation_adjustments = rotation_module.estimate_rotation_adjustments
from engine.model import calculate_edges
from engine.backtest import walk_forward_backtest, apply_empirical_volatility
from engine.probability_validation import evaluate_probability_reliability
import engine.market_history as market_history_module
if getattr(market_history_module, "MARKET_HISTORY_VERSION", 0) < 5:
    importlib.reload(market_history_module)
evaluate_historical_line_reliability = market_history_module.evaluate_historical_line_reliability
from engine.line_state import line_input_signature
import engine.ranking as ranking_module
if getattr(ranking_module, "RANKING_ENGINE_VERSION", 0) < 2:
    importlib.reload(ranking_module)
build_candidate_shortlist = ranking_module.build_candidate_shortlist
import engine.pick_engine as pick_engine_module
if getattr(pick_engine_module, "PICK_ENGINE_VERSION", 0) < 2:
    importlib.reload(pick_engine_module)
classify_pick_candidates = pick_engine_module.classify_pick_candidates
from engine.matchups import (
    summarize_player_defenders, summarize_playtype_matchups, apply_matchup_enrichment,
    match_playtype_players_to_espn
)
from engine.position_defense import (
    build_position_defense_profile, attach_position_defense_context
)
import engine.defensive_opportunity as defensive_opportunity_module
if getattr(defensive_opportunity_module, "DEFENSIVE_OPPORTUNITY_VERSION", 0) < 1:
    importlib.reload(defensive_opportunity_module)
attach_defensive_opportunity_shadow = defensive_opportunity_module.attach_defensive_opportunity_shadow
from engine.defensive_profiles import (
    build_archetype_defense_profile, build_player_archetype_map,
    attach_archetype_defense_context, MARKET_MAP
)
import engine.rolling_defense as rolling_defense_module
if getattr(rolling_defense_module, "ROLLING_DEFENSE_VERSION", 0) < 3:
    importlib.reload(rolling_defense_module)
build_rolling_archetype_defense_profile = rolling_defense_module.build_rolling_archetype_defense_profile
attach_rolling_archetype_defense_context = rolling_defense_module.attach_rolling_archetype_defense_context
attach_defensive_trend_context = rolling_defense_module.attach_defensive_trend_context
import engine.team_defense_profiles as team_defense_profiles_module
if getattr(team_defense_profiles_module, "TEAM_DEFENSE_PROFILE_VERSION", 0) < 3:
    importlib.reload(team_defense_profiles_module)
build_team_defense_profile = team_defense_profiles_module.build_team_defense_profile
import engine.teams as teams_module
if getattr(teams_module, "TEAM_NORMALIZATION_VERSION", 0) < 3:
    importlib.reload(teams_module)
ESPN_TEAM_IDS = teams_module.ESPN_TEAM_IDS
TEAM_ABBR_BY_ESPN_ID = teams_module.TEAM_ABBR_BY_ESPN_ID
canonical_team_abbr = teams_module.canonical_team_abbr
canonicalize_team_column = teams_module.canonicalize_team_column

# data_quality imported canonical_team_abbr before teams_module was refreshed above.
# Reload and rebind it after the provider's canonical normalizer is current.
if getattr(data_quality_module, "ROSTER_VALIDATION_VERSION", 0) < 3:
    importlib.reload(data_quality_module)
validate_player_roster = data_quality_module.validate_player_roster

# Streamlit keeps imported modules in memory across redeploys, so an older engine.projections
# can survive an update and crash with a signature mismatch. Reload it if it is older than
# this app expects (no Streamlit calls here: set_page_config must stay the first one).
REQUIRED_PROJECTION_API = 17
if getattr(projections_module, "PROJECTION_API_VERSION", 0) < REQUIRED_PROJECTION_API:
    importlib.reload(projections_module)
build_player_projections = projections_module.build_player_projections

# Resolve adapters dynamically: an older Streamlit module snapshot must not crash app import.
fetch_espn_slate = getattr(source_module, "fetch_espn_slate", None)
fetch_espn_player_baselines = getattr(source_module, "fetch_espn_player_baselines", None)
season_for_date = getattr(source_module, "season_for_date", None)

# Total time the scan waits for all NBA Stats tables together (they run in parallel).
NBA_STATS_BUDGET_SECONDS = 14
ESPN_TEAM_CONTEXT_BUDGET_SECONDS = 12
NBA_STATS_SOURCE_VERSION = getattr(source_module, "NBA_STATS_ADAPTER_VERSION", "UNKNOWN")
fetch_espn_player_recent_form = getattr(source_module, "fetch_espn_player_recent_form", None)
fetch_espn_rotation_game_logs = getattr(source_module, "fetch_espn_rotation_game_logs", None)
fetch_nba_player_tracking_stats = getattr(source_module, "fetch_nba_player_tracking_stats", None)
fetch_nba_season_matchups = getattr(source_module, "fetch_nba_season_matchups", None)
fetch_nba_playtype_context = getattr(source_module, "fetch_nba_playtype_context", None)

# ESPN team IDs and abbreviation normalisation live in engine/teams.py. The ID map
# also repairs older cached slate adapters that omit away_id/home_id.
def resolve_team_id(game, side):
    direct = game.get(f"{side}_id")
    if direct:
        return str(direct)
    abbr = str(game.get(side, "")).upper().strip()
    return ESPN_TEAM_IDS.get(abbr, "")

def ensure_slate_team_ids(games):
    fixed = []
    for original in games or []:
        game = dict(original)
        game["away"] = canonical_team_abbr(game.get("away"))
        game["home"] = canonical_team_abbr(game.get("home"))
        game["away_id"] = resolve_team_id({**game, "away": game["away"]}, "away")
        game["home_id"] = resolve_team_id({**game, "home": game["home"]}, "home")
        fixed.append(game)
    return fixed



# Robust ESPN roster/stat adapter. Always use this local implementation so a stale
# Streamlit-imported engine.sources module cannot silently keep the old parser.
@st.cache_data(ttl=600, show_spinner=False)
def fetch_injuries_cached():
    return fetch_espn_injuries()

@st.cache_data(ttl=300, show_spinner=False)
def fetch_official_injuries_cached():
    return official_injury_module.fetch_official_injury_report()

@st.cache_data(ttl=1800, show_spinner=False)
def fetch_espn_player_baselines(team_ids, season_year):
    """Fetch roster and per-game stats with bounded parallelism and hard time limits."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    headers = {"User-Agent": "Mozilla/5.0 NBA-EDGE-ENGINE"}
    errors = []
    unique_team_ids = list(dict.fromkeys(str(x) for x in team_ids if x))

    def get_json(url, params=None):
        response = requests.get(url, params=params, headers=headers, timeout=(4, 9))
        response.raise_for_status()
        return response.json()

    def parse_stats(payload):
        out = {}
        aliases = {
            'gamesplayed':'GP', 'avgminutes':'MIN', 'minutes':'MIN',
            'avgpoints':'PTS', 'points':'PTS', 'avgrebounds':'REB', 'rebounds':'REB',
            'avgassists':'AST', 'assists':'AST', 'avgfieldgoalsmade':'FGM',
            'fieldgoalsmade':'FGM', 'avgfieldgoalsattempted':'FGA', 'fieldgoalsattempted':'FGA',
            'avgthreepointfieldgoalsmade':'FG3M', 'threepointfieldgoalsmade':'FG3M',
            'avgthreepointfieldgoalsattempted':'FG3A', 'threepointfieldgoalsattempted':'FG3A',
            'avgfreethrowsmade':'FTM', 'freethrowsmade':'FTM',
            'avgfreethrowsattempted':'FTA', 'freethrowsattempted':'FTA',
            'avgsteals':'STL', 'steals':'STL', 'avgblocks':'BLK', 'blocks':'BLK',
            'gp':'GP', 'min':'MIN', 'pts':'PTS', 'reb':'REB', 'ast':'AST',
            'fgm':'FGM', 'fga':'FGA', 'fg3m':'FG3M', 'fg3a':'FG3A',
            '3ptm':'FG3M', '3pm':'FG3M', '3pta':'FG3A', '3pa':'FG3A',
            'ftm':'FTM', 'fta':'FTA'
        }
        def put(label, raw):
            key = str(label).strip().lower().replace(' ', '').replace('_', '').replace('-', '')
            target = aliases.get(key)
            if target and raw is not None:
                try:
                    out[target] = float(str(raw).replace(',', ''))
                except (TypeError, ValueError):
                    pass
        for category in payload.get('categories') or payload.get('statCategories') or []:
            category_name = str(category.get('name', '')).strip().lower()
            if category_name not in ('averages', 'average', 'per game'):
                continue
            names = category.get('names') or []
            statistics = category.get('statistics') or []
            if isinstance(statistics, dict):
                statistics = [statistics]
            for block in statistics:
                for label, raw in zip(names, block.get('stats') or []):
                    put(label, raw)
        return out

    def fetch_roster(team_id):
        roster = get_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/roster")
        team_abbr = canonical_team_abbr((roster.get("team") or {}).get("abbreviation", ""))
        expected_team = TEAM_ABBR_BY_ESPN_ID.get(str(team_id))
        if expected_team and team_abbr != expected_team:
            raise ValueError(
                f"Roster team mismatch: requested ESPN team {team_id} ({expected_team}), "
                f"response returned {team_abbr or 'NO ABBREVIATION'}"
            )
        athletes = roster.get("athletes") or []
        found = []
        for athlete in athletes:
            pid = str(athlete.get("id") or "").strip()
            name = athlete.get("fullName") or athlete.get("displayName") or athlete.get("name")
            if pid and name:
                raw_position = athlete.get("position") or {}
                if isinstance(raw_position, dict):
                    position = (raw_position.get("abbreviation")
                                or raw_position.get("displayName")
                                or raw_position.get("name") or "")
                else:
                    position = str(raw_position)
                found.append((pid, name, canonical_team_abbr(team_abbr), position))
        if not athletes:
            raise ValueError("roster nie zawiera tablicy athletes")
        return found

    # Fetch all team rosters concurrently; no serial 25-second wait per team.
    athletes = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(unique_team_ids)))) as pool:
        futures = {pool.submit(fetch_roster, tid): tid for tid in unique_team_ids}
        for future in as_completed(futures):
            tid = futures[future]
            try:
                athletes.extend(future.result())
            except Exception as exc:
                errors.append(f"Team {tid}: {type(exc).__name__}: {exc}")

    # A traded player can briefly appear in two provider rosters. Never duplicate the
    # same ESPN athlete ID across teams: that would create conflicting team/opponent
    # assignments and contaminate injury/rotation joins.
    by_player_id = {}
    for item in athletes:
        by_player_id.setdefault(str(item[0]), []).append(item)
    conflicting_ids = {
        pid for pid, items in by_player_id.items()
        if len({canonical_team_abbr(item[2]) for item in items}) > 1
    }
    if conflicting_ids:
        errors.append(
            f"Roster identity conflict: {len(conflicting_ids)} ESPN player IDs appeared "
            "under multiple teams and were excluded."
        )
    athletes = [items[0] for pid, items in by_player_id.items() if pid not in conflicting_ids]

    season_start = int(str(season_year).split("-")[0])
    end_year = season_start + 1

    def fetch_player(item):
        pid, name, team_abbr, position = item
        url = f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{pid}/stats"
        try:
            try:
                payload = get_json(url, {"season": end_year})
            except requests.HTTPError:
                payload = get_json(url)
            stats = parse_stats(payload)
            if not any(k in stats for k in ("PTS", "REB", "AST", "MIN")):
                return None, f"{name} (ESPN ID {pid}): brak statystyk per-game."
            limits = {"MIN": 60, "PTS": 70, "REB": 40, "AST": 30, "FGM": 30,
                      "FGA": 50, "FG3M": 20, "FG3A": 35, "FTM": 30, "FTA": 40, "STL": 10, "BLK": 10}
            invalid = [k for k, limit in limits.items() if stats.get(k) is not None and stats[k] > limit]
            if invalid:
                return None, f"{name} (ESPN ID {pid}): odrzucono nierealistyczne wartości: " + ", ".join(invalid)
            return ({
                "PLAYER_ID": pid, "PLAYER_NAME": name, "TEAM_ABBREVIATION": team_abbr,
                "POSITION": position, "POSITION_SOURCE": "ESPN CURRENT ROSTER",
                "GP": stats.get("GP", 0), **stats
            }, None)
        except Exception as exc:
            return None, f"{name} (ESPN ID {pid}): {type(exc).__name__}: {exc}"

    rows = []
    # Player endpoints are the slow part: bounded concurrency reduces a multi-minute
    # serial scan to a short batch while each HTTP request has a strict connect/read timeout.
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(fetch_player, item) for item in athletes]
        for future in as_completed(futures):
            row, error = future.result()
            if row is not None:
                rows.append(row)
            if error:
                errors.append(error)

    frame = pd.DataFrame(rows)
    for col in ["MIN", "PTS", "REB", "AST", "FGM", "FGA", "FG3M", "FG3A", "FTM", "FTA", "STL", "BLK"]:
        if col not in frame.columns:
            frame[col] = pd.NA
    return frame, errors

st.set_page_config(page_title="NBA EDGE ENGINE", page_icon="🏀", layout="wide")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500&family=Manrope:wght@400;500;600;700;800&display=swap');
html,body,[class*="css"]{font-family:Manrope,sans-serif}
.stApp{background:radial-gradient(circle at 15% 0%,#24143c 0,#100b1a 42%,#050509 100%);color:#f3edff}
.block-container{max-width:1250px;padding-top:1.2rem;padding-bottom:3rem}
[data-testid="stSidebar"]{background:#09070f;border-right:1px solid #392451}
[data-testid="stMetric"]{background:linear-gradient(145deg,#241637,#120d1c);border:1px solid #49315f;padding:14px;border-radius:14px}
[data-testid="stMetricLabel"]{color:#c1afd8!important}
[data-testid="stMetricValue"]{color:#fff!important}
.hero{background:linear-gradient(115deg,rgba(48,27,73,.98),rgba(15,10,24,.98));border:1px solid #51366b;border-radius:20px;padding:24px;margin-bottom:18px}
.eyebrow{font-family:'DM Mono',monospace;color:#c69aff;letter-spacing:.14em;font-size:10px}
.hero-title{font-size:30px;font-weight:800;color:#fff;margin-top:5px}
.hero-sub{font-size:13px;color:#c3b4d5;margin-top:5px}
.stButton>button{background:linear-gradient(90deg,#6936a0,#44206c);border:1px solid #9a6ac7;color:white;font-weight:800;border-radius:10px;min-height:46px}
.stButton>button:hover{border-color:#d4a9ff;color:white}
.stSelectbox>div>div,.stDateInput>div>div{background:#171020}
hr{border-color:#39264d}
</style>
""", unsafe_allow_html=True)

def stamp():
    return datetime.now(ZoneInfo("Europe/Warsaw")).strftime("%Y-%m-%d %H:%M:%S %Z")

def reset_diagnostics():
    defaults = {
        "data_quality": {}, "injury_meta": {}, "rotation_meta": {},
        "recent5_count": 0, "recent10_count": 0, "recent_match": {},
        "recent_fallback_meta": {}, "team_stats_count": 0, "opponent_stats_count": 0,
        "team_data_errors": [], "team_context_meta": {}, "nba_timings": {}, "recent_errors": [],
        "source_errors": [], "player_count": 0, "team_id_count": 0,
        "tracking_meta": {"status": "NOT RUN", "matched_players": 0, "passing_players": 0, "rebounding_players": 0},
        "matchup_meta": {}, "position_defense_meta": {},
        "position_defense_profile": pd.DataFrame(),
        "archetype_defense_meta": {}, "archetype_defense_profile": pd.DataFrame(),
        "rolling_defense_meta": {}, "rolling_defense_profile": pd.DataFrame(),
        "team_defense_profile": pd.DataFrame(), "team_defense_meta": {},
        "pbpstats_opponent_totals_frame": pd.DataFrame(), "team_stats_context": pd.DataFrame(),
        "player_columns": [], "unresolved_teams": [],
    }
    for key, value in defaults.items():
        st.session_state[key] = value.copy() if isinstance(value, (dict, list)) else value


st.markdown('<div class="hero"><div class="eyebrow">PLAYER PROPS • MATCHUP PROJECTIONS</div><div class="hero-title">🏀 NBA EDGE ENGINE</div><div class="hero-sub">Skan kolejki • statystyki ESPN • projekcje modelu</div></div>', unsafe_allow_html=True)
st.caption("Build 3.54 • Shared Team Module Load Order")
if getattr(projections_module, "PROJECTION_API_VERSION", 0) < REQUIRED_PROJECTION_API:
    st.error("Moduł projekcji w pamięci jest nieaktualny i nie dał się przeładować. "
             "Użyj „Manage app” → „Reboot app” w menu Streamlit.")
    st.stop()
if fetch_espn_slate is None or season_for_date is None:
    st.error("Moduł źródeł jest nieaktualny lub niekompletny. Wykryte funkcje: " + ", ".join(k for k,v in [("fetch_espn_slate",fetch_espn_slate),("season_for_date",season_for_date)] if v is not None))
    st.stop()
game_date=st.date_input("Data kolejki", value=datetime.now(ZoneInfo("Europe/Warsaw")).date())

if "games" not in st.session_state: st.session_state.games=[]
if "projections" not in st.session_state: st.session_state.projections=pd.DataFrame()
if "generation_attempted" not in st.session_state: st.session_state.generation_attempted=False

if st.button("⚡ SKANUJ CAŁĄ KOLEJKĘ",use_container_width=True):
    reset_diagnostics()
    st.session_state.projections = pd.DataFrame()
    st.session_state.generation_attempted = False
    st.session_state["current_roster"] = pd.DataFrame()
    st.session_state["backtest_forecasts"] = pd.DataFrame()
    st.session_state["backtest_metrics"] = pd.DataFrame()
    st.session_state["backtest_meta"] = {}
    st.session_state["bulk_edge_results"] = pd.DataFrame()
    st.session_state["matchup_meta"] = {}
    st.session_state["matchup_details"] = pd.DataFrame()
    st.session_state["matchup_playtype_details"] = pd.DataFrame()
    try:
        st.session_state.games=ensure_slate_team_ids(fetch_espn_slate(game_date.strftime("%Y%m%d")))
        st.session_state.projections=pd.DataFrame()
        st.session_state.generation_attempted=False
        st.session_state.source_errors=[]
        st.session_state.player_count=0
        st.session_state.scan_error=""
    except Exception as exc:
        st.session_state.games=[]
        st.session_state.scan_error=str(exc)

if st.session_state.get("scan_error"):
    st.error("Błąd terminarza ESPN: "+st.session_state.scan_error)

games=st.session_state.games
if games:
    st.success(f"Znaleziono {len(games)} meczów.")
    st.dataframe(pd.DataFrame([{"Mecz":f"{g.get('away','?')} @ {g.get('home','?')}","Status":g.get("status",""),"Start":g.get("start","")} for g in games]),use_container_width=True,hide_index=True)
    st.divider()
    if st.button("GENERUJ PROJEKCJE DLA TEJ KOLEJKI",use_container_width=True):
        reset_diagnostics()
        st.session_state.generation_attempted=True
        st.session_state.projections=pd.DataFrame()
        team_ids=[]
        for game in games:
            team_ids.extend([game.get("away_id"),game.get("home_id")])
        team_ids=list(dict.fromkeys(str(x) for x in team_ids if x))
        st.session_state.team_id_count=len(team_ids)
        st.session_state.team_ids_debug=team_ids
        st.session_state.unresolved_teams=[f"{g.get('away','?')} / {g.get('home','?')}" for g in games if not g.get("away_id") or not g.get("home_id")]
        season_year=season_for_date(game_date)
        if not team_ids:
            st.session_state.source_errors=["Nie udało się rozpoznać identyfikatorów ESPN dla wszystkich drużyn. Nierozpoznane mecze: "+", ".join(st.session_state.get("unresolved_teams",[]))]
            st.session_state.player_count=0
        else:
            with st.spinner(f"Pobieram składy i statystyki ESPN dla {len(team_ids)} drużyn. To może potrwać..."):
                generation_stage = "ESPN roster and season-stat retrieval"
                generation_checkpoints = []
                def record_generation_checkpoint(stage, **metrics):
                    generation_checkpoints.append({"stage": stage, **metrics})
                try:
                    generation_stage = "ESPN roster and season-stat retrieval"
                    players,errors=fetch_espn_player_baselines(team_ids,season_year)
                    st.session_state.player_count=len(players)
                    st.session_state.player_columns=list(players.columns) if hasattr(players,"columns") else []
                    record_generation_checkpoint("ESPN season stats fetched", players=len(players),
                                                  columns=len(st.session_state.player_columns))
                    opponents={}
                    for game in games:
                        if game.get("away") and game.get("home"):
                            opponents[canonical_team_abbr(game["away"])]=canonical_team_abbr(game["home"])
                            opponents[canonical_team_abbr(game["home"])]=canonical_team_abbr(game["away"])
                    if players is None or players.empty:
                        errors=list(errors or [])
                        errors.insert(0,"ESPN nie zwrócił żadnych statystyk zawodników. Sprawdź format odpowiedzi ESPN lub pobieranie rosterów.")
                        st.session_state.source_errors=errors
                    else:
                        # Validate the roster as a whole before joining injuries, recent form or opponents.
                        # Unexpected teams and duplicate/invalid ESPN IDs are excluded, not silently trusted.
                        expected_teams = sorted(set(
                            [canonical_team_abbr(g.get("away")) for g in games] +
                            [canonical_team_abbr(g.get("home")) for g in games]
                        ) - {""})
                        generation_stage = "roster validation"
                        players, roster_quality = validate_player_roster(players, expected_teams)
                        if players.empty:
                            raise RuntimeError("Po walidacji rosterów nie pozostały żadne poprawne rekordy zawodników.")
                        record_generation_checkpoint("roster validated", players=len(players),
                                                      teams=int(players["TEAM_ABBREVIATION"].nunique()))
                        st.session_state["current_roster"] = players.copy()
                        st.session_state["backtest_forecasts"] = pd.DataFrame()
                        st.session_state["backtest_metrics"] = pd.DataFrame()
                        st.session_state["backtest_meta"] = {}
                        st.session_state["bulk_edge_results"] = pd.DataFrame()
                        st.session_state["matchup_meta"] = {}
                        st.session_state["matchup_details"] = pd.DataFrame()
                        st.session_state["matchup_playtype_details"] = pd.DataFrame()
                        team_counts = players.groupby("TEAM_ABBREVIATION")["PLAYER_ID"].nunique().sort_values(ascending=False).to_dict()
                        st.session_state.data_quality = {
                            **roster_quality,
                            "unique_players": int(players["PLAYER_ID"].nunique()),
                            "teams_found": int(players["TEAM_ABBREVIATION"].nunique()),
                            "team_counts": team_counts
                        }
                        # NBA Stats can be slow or unreachable from the cloud, so its four tables (form L10/L5,
                        # team pace, opponent defence) are fetched in parallel under ONE shared time budget.
                        # A miss means "no data" for that part, never a hanging scan.
                        nba_labels = {"L10": "Ostatnie 10 meczów", "L5": "Ostatnie 5 meczów",
                                      "TEAM": "Tempo drużyn", "OPP": "Obrona drużyn",
                                      "TRACK": "Tracking — potential assists / rebound chances"}
                        nba_jobs = {}
                        for label, fn_name, fn_kwargs in [
                            ("L10", "fetch_nba_player_recent_stats", {"last_n_games": 10}),
                            ("L5", "fetch_nba_player_recent_stats", {"last_n_games": 5}),
                            ("TEAM", "fetch_nba_team_stats", {}),
                            ("OPP", "fetch_nba_team_opponent_stats", {}),
                            ("TRACK", "fetch_nba_player_tracking_stats", {}),
                        ]:
                            nba_fn = getattr(source_module, fn_name, None)
                            if nba_fn is not None:
                                nba_jobs[label] = (lambda nba_fn=nba_fn, fn_kwargs=fn_kwargs: nba_fn(season_year, **fn_kwargs))
                        generation_stage = "NBA Stats batch retrieval"
                        with st.spinner(f"Pobieram dane NBA Stats (forma, tempo, obrona) — limit {NBA_STATS_BUDGET_SECONDS} s..."):
                            nba_data, nba_errors, nba_timings = run_within_budget(nba_jobs, NBA_STATS_BUDGET_SECONDS)
                        st.session_state.nba_timings = nba_timings
                        recent_errors = [f"{nba_labels[k]}: {v}" for k, v in nba_errors.items() if k in ("L10", "L5")]
                        team_errors = [f"{nba_labels[k]}: {v}" for k, v in nba_errors.items() if k in ("TEAM", "OPP")]

                        # ESPN and NBA Stats use unrelated player IDs: re-key recent form onto ESPN IDs.
                        generation_stage = "NBA Stats recent-form matching"
                        recent5, match5 = match_recent_to_espn(players, nba_data.get("L5"))
                        recent10, match10 = match_recent_to_espn(players, nba_data.get("L10"))
                        record_generation_checkpoint("NBA Stats batch completed",
                                                      l5_rows=len(nba_data.get("L5", pd.DataFrame())),
                                                      l10_rows=len(nba_data.get("L10", pd.DataFrame())),
                                                      team_rows=len(nba_data.get("TEAM", pd.DataFrame())),
                                                      opponent_rows=len(nba_data.get("OPP", pd.DataFrame())))
                        recent_fallback_meta = {"used": False, "requested": 0, "received": 0,
                                                "timed_out": 0, "errors": []}
                        # If NBA Stats fails or matches only part of the slate, use ESPN's
                        # per-athlete game logs as a second independent path for the missing IDs.
                        if fetch_espn_player_recent_form is not None and not players.empty:
                            all_ids = set(players["PLAYER_ID"].astype(str))
                            ids5 = set(recent5["PLAYER_ID"].astype(str)) if not recent5.empty else set()
                            ids10 = set(recent10["PLAYER_ID"].astype(str)) if not recent10.empty else set()
                            missing_ids = (all_ids - ids5) | (all_ids - ids10)
                            if missing_ids:
                                missing_players = players[players["PLAYER_ID"].astype(str).isin(missing_ids)]
                                records = tuple(
                                    (str(row["PLAYER_ID"]), str(row["PLAYER_NAME"]),
                                     str(row["TEAM_ABBREVIATION"]))
                                    for _, row in missing_players.iterrows()
                                )
                                generation_stage = "ESPN Game Logs fallback retrieval and merge"
                                with st.spinner(f"Uzupełniam brakującą formę z ESPN Game Logs ({len(records)} zawodników)..."):
                                    fallback5, fallback10, recent_fallback_meta = fetch_espn_player_recent_form(
                                        records, season_year, max_workers=24, budget_seconds=24
                                    )
                                recent_fallback_meta["used"] = True
                                if not fallback5.empty:
                                    existing = set(recent5["PLAYER_ID"].astype(str)) if not recent5.empty else set()
                                    recent5 = pd.concat(
                                        [recent5, fallback5[~fallback5["PLAYER_ID"].astype(str).isin(existing)]],
                                        ignore_index=True
                                    )
                                if not fallback10.empty:
                                    existing = set(recent10["PLAYER_ID"].astype(str)) if not recent10.empty else set()
                                    recent10 = pd.concat(
                                        [recent10, fallback10[~fallback10["PLAYER_ID"].astype(str).isin(existing)]],
                                        ignore_index=True
                                    )
                        # Build final coverage reports AFTER the ESPN Game Logs merge.
                        # The original match_recent_to_espn reports describe NBA Stats only;
                        # showing their unmatched lists here incorrectly labels fallback users
                        # as having no recent form even though the model receives their rows.
                        final_recent_reports = {}
                        for label, frame, original_report in (
                            ("L5", recent5, match5), ("L10", recent10, match10)
                        ):
                            final_ids = set(frame["PLAYER_ID"].astype(str)) if not frame.empty else set()
                            final_missing = players[~players["PLAYER_ID"].astype(str).isin(final_ids)]
                            report = dict(original_report)
                            report["nba_stats_matched"] = int(original_report.get("matched", 0))
                            report["fallback_matched"] = max(0, len(final_ids) - report["nba_stats_matched"])
                            report["matched"] = len(final_ids)
                            report["espn_unmatched"] = [
                                f'{row.get("PLAYER_NAME", "?")} ({row.get("TEAM_ABBREVIATION", "?")})'
                                for _, row in final_missing.iterrows()
                            ]
                            report["by_method"] = dict(original_report.get("by_method", {}))
                            if report["fallback_matched"]:
                                report["by_method"]["ESPN Game Logs"] = report["fallback_matched"]
                            final_recent_reports[label] = report

                        record_generation_checkpoint("recent form merged",
                                                      l5_players=len(recent5), l10_players=len(recent10),
                                                      fallback_players=int(recent_fallback_meta.get("received", 0)))
                        st.session_state.recent_fallback_meta = recent_fallback_meta
                        st.session_state.recent_match = final_recent_reports

                        # Tracking opportunities are supplied by NBA optical tracking, not ESPN.
                        # Match by unique player name/team because ESPN and NBA Stats IDs differ.
                        generation_stage = "tracking data matching"
                        tracking_raw = nba_data.get("TRACK", pd.DataFrame())
                        tracking_stats, tracking_match = match_recent_to_espn(players, tracking_raw)
                        tracking_status = (
                            tracking_raw.attrs.get("status", "PARTIAL")
                            if isinstance(tracking_raw, pd.DataFrame) and not tracking_raw.empty
                            else ("UNAVAILABLE" if "TRACK" in nba_errors else "NO DATA")
                        )
                        tracking_meta = {
                            "status": tracking_status,
                            "requested": int(len(players)),
                            "received": int(len(tracking_raw)) if isinstance(tracking_raw, pd.DataFrame) else 0,
                            "matched_players": int(tracking_match.get("matched", 0)),
                            "passing_players": int(
                                tracking_stats["POTENTIAL_AST"].notna().sum()
                            ) if not tracking_stats.empty and "POTENTIAL_AST" in tracking_stats else 0,
                            "rebounding_players": int(
                                tracking_stats["REB_CHANCES"].notna().sum()
                            ) if not tracking_stats.empty and "REB_CHANCES" in tracking_stats else 0,
                            "errors": list(tracking_raw.attrs.get("source_errors", {}).items())
                                if isinstance(tracking_raw, pd.DataFrame) else [],
                            "budget_error": str(nba_errors.get("TRACK", "")),
                        }
                        st.session_state.tracking_meta = tracking_meta

                        # Team pace and opponent defence drive the pace and matchup corrections.
                        generation_stage = "team-context normalization"
                        team_stats = canonicalize_team_column(nba_data.get("TEAM"))
                        opponent_stats = canonicalize_team_column(nba_data.get("OPP"))

                        # ESPN is an independent fallback for team context. Only explicit
                        # per-game fields are accepted; missing pace/defence stays missing.
                        team_context_meta = {"status": "NOT NEEDED", "requested": 0,
                                             "received": 0, "timed_out": 0,
                                             "team_metrics": [], "opponent_metrics": [], "team_rate_metrics": [], "errors": [],
                                             "pbpstats": {"status": "NOT NEEDED", "errors": []}}
                        team_context_incomplete = (
                            len(team_stats) < len(expected_teams)
                            or len(opponent_stats) < len(expected_teams)
                        )
                        if team_context_incomplete:
                            team_records = []
                            for game in games:
                                for side in ("away", "home"):
                                    abbr = canonical_team_abbr(game.get(side))
                                    team_id = resolve_team_id(game, side)
                                    if abbr and team_id:
                                        team_records.append((str(team_id), abbr))
                            team_records = tuple(dict.fromkeys(team_records))
                            try:
                                with st.spinner("Uzupełniam tempo i defensywę z ESPN Team Statistics..."):
                                    espn_team, espn_opp, team_context_meta = (
                                        team_context_module.fetch_espn_team_context(
                                            team_records, max_workers=8,
                                            budget_seconds=ESPN_TEAM_CONTEXT_BUDGET_SECONDS
                                        )
                                    )
                                if not espn_team.empty:
                                    primary = team_stats.set_index("TEAM_ABBREVIATION") if not team_stats.empty else pd.DataFrame()
                                    fallback = espn_team.set_index("TEAM_ABBREVIATION")
                                    team_stats = primary.combine_first(fallback).reset_index() if not primary.empty else espn_team
                                if not espn_opp.empty:
                                    primary = opponent_stats.set_index("TEAM_ABBREVIATION") if not opponent_stats.empty else pd.DataFrame()
                                    fallback = espn_opp.set_index("TEAM_ABBREVIATION")
                                    opponent_stats = primary.combine_first(fallback).reset_index() if not primary.empty else espn_opp
                            except Exception as exc:
                                team_context_meta = {"status": "ERROR", "requested": len(team_records),
                                                     "received": 0, "timed_out": 0, "errors": [str(exc)]}

                        # PBP Stats is the next independent retrieval path when NBA Stats + ESPN
                        # still lack pace or opponent scoring efficiency. It uses PPP/SPP fields,
                        # not guessed team averages, and fills only cells missing upstream.
                        team_stats = canonicalize_team_column(team_stats)
                        opponent_stats = canonicalize_team_column(opponent_stats)
                        pace_covered = set(
                            team_stats.loc[pd.to_numeric(team_stats.get("PACE", pd.Series(dtype=float)), errors="coerce").notna(),
                                           "TEAM_ABBREVIATION"].astype(str)
                        ) if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns else set()
                        defense_covered = set(
                            opponent_stats.loc[pd.to_numeric(opponent_stats.get("OPP_PTS", pd.Series(dtype=float)), errors="coerce").notna(),
                                               "TEAM_ABBREVIATION"].astype(str)
                        ) if not opponent_stats.empty and "TEAM_ABBREVIATION" in opponent_stats.columns else set()
                        missing_context_teams = set(expected_teams) - (pace_covered & defense_covered)
                        pbp_meta = {"status": "NOT NEEDED", "requested": len(expected_teams),
                                    "received": 0, "team_pace_received": 0,
                                    "opponent_defense_received": 0, "errors": []}
                        if missing_context_teams:
                            try:
                                with st.spinner("Uzupełniam brakujące tempo i defensywę z PBP Stats..."):
                                    pbp_team, pbp_opp, pbp_meta = (
                                        pbpstats_context_module.fetch_pbpstats_team_context(
                                            season_year, tuple(sorted(expected_teams)),
                                            timeout_seconds=8
                                        )
                                    )
                                if not pbp_team.empty:
                                    primary = team_stats.set_index("TEAM_ABBREVIATION") if not team_stats.empty else pd.DataFrame()
                                    fallback = pbp_team.set_index("TEAM_ABBREVIATION")
                                    team_stats = primary.combine_first(fallback).reset_index() if not primary.empty else pbp_team
                                if not pbp_opp.empty:
                                    primary = opponent_stats.set_index("TEAM_ABBREVIATION") if not opponent_stats.empty else pd.DataFrame()
                                    fallback = pbp_opp.set_index("TEAM_ABBREVIATION")
                                    opponent_stats = primary.combine_first(fallback).reset_index() if not primary.empty else pbp_opp
                            except Exception as exc:
                                pbp_meta = {"status": "ERROR", "requested": len(expected_teams),
                                            "received": 0, "errors": [f"{type(exc).__name__}: {exc}"]}
                        # Coalesce provider columns after the NBA/ESPN/PBP summary merges.
                        # A duplicate metric label makes DataFrame[metric] two-dimensional and
                        # can crash both coverage checks and the downstream projection stage.
                        team_stats = canonicalize_team_column(team_stats)
                        opponent_stats = canonicalize_team_column(opponent_stats)

                        # PBP Stats get-totals provides opponent box-score totals and possession
                        # counts. Normalize counts to a pace-equivalent per-game rate and use them
                        # only for market columns still missing after NBA Stats / ESPN / PBP summary.
                        market_defense_columns = [
                            "OPP_REB", "OPP_AST", "OPP_FG3M", "OPP_FGA",
                            "OPP_STL", "OPP_BLK", "OPP_TOV", "OPP_OREB", "OPP_DREB", "OPP_FTA"
                        ]
                        current_market_coverage = {
                            col: int(opponent_stats[col].notna().sum())
                            if not opponent_stats.empty and col in opponent_stats.columns else 0
                            for col in market_defense_columns
                        }
                        pbp_totals = pd.DataFrame()
                        pbp_totals_meta = {"status": "NOT NEEDED", "requested_teams": len(expected_teams),
                                           "received_teams": 0, "recognized_provider_fields": [],
                                           "output_metrics": [], "observed_columns": [], "errors": []}
                        if any(current_market_coverage[col] < len(expected_teams)
                               for col in market_defense_columns):
                            try:
                                with st.spinner("Pobieram rozszerzoną defensywę rywali z PBP Stats (zbiórki, asysty, rzuty, straty, przechwyty, bloki)..."):
                                    pbp_totals, pbp_totals_meta = (
                                        pbpstats_context_module.fetch_pbpstats_opponent_totals(
                                            season_year, team_stats, tuple(sorted(expected_teams)),
                                            timeout_seconds=8
                                        )
                                    )
                                if not pbp_totals.empty:
                                    primary = opponent_stats.set_index("TEAM_ABBREVIATION") if not opponent_stats.empty else pd.DataFrame()
                                    fallback = pbp_totals.set_index("TEAM_ABBREVIATION")
                                    opponent_stats = primary.combine_first(fallback).reset_index() if not primary.empty else pbp_totals
                            except Exception as exc:
                                pbp_totals_meta = {"status": "ERROR", "requested_teams": len(expected_teams),
                                                   "received_teams": 0, "errors": [f"{type(exc).__name__}: {exc}"]}
                        # PBP opponent totals are another merge boundary; normalize again
                        # before any metric coverage reads or projection inputs are assembled.
                        team_stats = canonicalize_team_column(team_stats)
                        opponent_stats = canonicalize_team_column(opponent_stats)
                        st.session_state["pbpstats_opponent_totals_frame"] = pbp_totals.copy()
                        st.session_state["team_stats_context"] = team_stats.copy()
                        team_context_meta["pbpstats"] = pbp_meta
                        team_context_meta["pbpstats_opponent_totals"] = pbp_totals_meta
                        team_context_meta["market_defense_coverage"] = {
                            col: int(opponent_stats[col].notna().sum())
                            if not opponent_stats.empty and col in opponent_stats.columns else 0
                            for col in market_defense_columns
                        }
                        final_pace_covered = set(
                            team_stats.loc[pd.to_numeric(team_stats.get("PACE", pd.Series(dtype=float)), errors="coerce").notna(),
                                           "TEAM_ABBREVIATION"].astype(str)
                        ) if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns else set()
                        final_defense_covered = set(
                            opponent_stats.loc[pd.to_numeric(opponent_stats.get("OPP_PTS", pd.Series(dtype=float)), errors="coerce").notna(),
                                               "TEAM_ABBREVIATION"].astype(str)
                        ) if not opponent_stats.empty and "TEAM_ABBREVIATION" in opponent_stats.columns else set()
                        team_context_meta["final_pace_coverage"] = len(final_pace_covered)
                        team_context_meta["final_defense_coverage"] = len(final_defense_covered)
                        team_context_meta["final_missing_pace"] = sorted(set(expected_teams) - final_pace_covered)
                        team_context_meta["final_missing_defense"] = sorted(set(expected_teams) - final_defense_covered)
                        team_context_meta["source_order"] = "NBA Stats → ESPN Team Stats → PBP Stats (missing cells only)"
                        st.session_state.team_context_meta = team_context_meta
                        record_generation_checkpoint("team context normalized",
                                                      pace_teams=len(final_pace_covered),
                                                      defense_teams=len(final_defense_covered),
                                                      opponent_rows=len(opponent_stats))
                        st.session_state.team_data_errors = team_errors
                        st.session_state.team_stats_count = (
                            int(team_stats["PACE"].notna().sum())
                            if not team_stats.empty and "PACE" in team_stats.columns else 0
                        )
                        opp_columns = [c for c in opponent_stats.columns if c.startswith("OPP_")]
                        st.session_state.opponent_stats_count = (
                            int(opponent_stats[opp_columns].notna().any(axis=1).sum())
                            if not opponent_stats.empty and opp_columns else 0
                        )

                        # Current availability is fetched before projection so only confirmed OUT
                        # teammates can trigger a historical rotation scenario.
                        generation_stage = "injury-source retrieval and reconciliation"
                        with st.spinner("Weryfikuję kontuzje w ESPN i oficjalnym raporcie NBA..."):
                            from concurrent.futures import ThreadPoolExecutor
                            with ThreadPoolExecutor(max_workers=2) as injury_pool:
                                espn_future = injury_pool.submit(fetch_injuries_cached)
                                official_future = injury_pool.submit(fetch_official_injuries_cached)
                                espn_injuries, espn_injury_meta = espn_future.result()
                                official_injuries, official_injury_meta = official_future.result()
                        injuries = reconcile_injury_sources(espn_injuries, official_injuries)
                        espn_ok = espn_injury_meta.get("status") == "OK"
                        official_ok = official_injury_meta.get("status") == "OK"
                        injury_available = espn_ok or official_ok
                        injury_meta = {
                            "status": ("DUAL SOURCE" if espn_ok and official_ok
                                       else "PARTIALLY VERIFIED" if injury_available else "UNAVAILABLE"),
                            "feed_available": injury_available,
                            "espn_status": espn_injury_meta.get("status", "UNAVAILABLE"),
                            "official_status": official_injury_meta.get("status", "UNAVAILABLE"),
                            "official_url": official_injury_meta.get("url", ""),
                            "official_discovery": official_injury_meta.get("discovery", ""),
                            "fetched_at": espn_injury_meta.get("fetched_at", ""),
                            "official_fetched_at": official_injury_meta.get("fetched_at", ""),
                            "rows": len(injuries),
                            "error": " | ".join(x for x in [
                                espn_injury_meta.get("error", ""),
                                official_injury_meta.get("error", "")
                            ] if x),
                            "game_date": game_date.isoformat(),
                        }
                        record_generation_checkpoint("injury sources reconciled",
                                                      injury_rows=len(injuries),
                                                      feeds_available=int(injury_available))
                        st.session_state.injury_meta = injury_meta

                        rotation_adjustments, rotation_meta = {}, {
                            "status": "NO CURRENT OUT TEAMMATES", "history_rows": 0,
                            "team_games": 0, "teams_with_history": 0,
                            "adjusted_players": 0, "out_players": 0,
                            "method": "Rotation history is fetched only when a current OUT teammate is confirmed.",
                        }
                        if injury_meta.get("feed_available") and not injuries.empty and not players.empty:
                            roster_teams = set(players["TEAM_ABBREVIATION"].astype(str).str.upper())
                            out_teams = set(injuries.loc[
                                injuries["STATUS"].astype(str).str.upper() == "OUT",
                                "TEAM_ABBREVIATION"
                            ].dropna().astype(str).str.upper()) & roster_teams
                            if out_teams and fetch_espn_rotation_game_logs is not None:
                                rotation_players = players[
                                    players["TEAM_ABBREVIATION"].astype(str).str.upper().isin(out_teams)
                                ].drop_duplicates("PLAYER_ID")
                                rotation_records = tuple(
                                    (str(row["PLAYER_ID"]), str(row["PLAYER_NAME"]),
                                     str(row["TEAM_ABBREVIATION"]))
                                    for _, row in rotation_players.iterrows()
                                    if str(row.get("PLAYER_ID", "")).strip()
                                )
                                with st.spinner(f"Analizuję historyczne rotacje ESPN ({len(rotation_records)} zawodników z drużyn z absencjami)..."):
                                    rotation_logs, rotation_fetch_meta = fetch_espn_rotation_game_logs(
                                        rotation_records, season_year, max_workers=24, budget_seconds=22
                                    )
                                rotation_adjustments, rotation_meta = estimate_rotation_adjustments(
                                    rotation_logs, players, injuries, as_of_date=game_date,
                                    feed_ok=True
                                )
                                rotation_meta = dict(rotation_meta)
                                rotation_meta["fetch"] = rotation_fetch_meta
                            elif out_teams:
                                rotation_meta["status"] = "ROTATION SOURCE UNAVAILABLE"
                        if not injury_meta.get("feed_available"):
                            rotation_meta["status"] = "NO DATA — INJURY FEEDS UNAVAILABLE"
                        record_generation_checkpoint("rotation analysis completed",
                                                      adjustments=len(rotation_adjustments),
                                                      history_rows=int(rotation_meta.get("history_rows", 0)))
                        st.session_state.rotation_meta = rotation_meta

                        generation_stage = "main player projection calculation"
                        record_generation_checkpoint("projection inputs ready",
                                                      players=len(players), l5_players=len(recent5),
                                                      l10_players=len(recent10), team_rows=len(team_stats),
                                                      opponent_rows=len(opponent_stats),
                                                      tracking_players=len(tracking_stats),
                                                      rotation_adjustments=len(rotation_adjustments))
                        result=build_player_projections(
                            players, recent_stats_5=recent5, recent_stats_10=recent10,
                            team_stats=team_stats, opponent_by_team=opponents,
                            opponent_stats=opponent_stats,
                            minute_adjustments=rotation_adjustments,
                            tracking_stats=tracking_stats
                        )

                        record_generation_checkpoint("base projections created",
                                                      projection_rows=len(result),
                                                      projected_players=int(result["Player ID"].nunique()) if not result.empty and "Player ID" in result else 0)
                        # Availability gate: injury statuses and historical rotation evidence stay separate.
                        generation_stage = "availability and recommendation eligibility mapping"
                        result = apply_availability(result, injuries, players=players,
                                                    feed_ok=injury_meta.get("feed_available", False))

                        st.session_state.recent5_count = len(recent5)
                        st.session_state.recent10_count = len(recent10)
                        st.session_state.recent_errors = recent_errors
                        st.session_state.recent_errors.extend(recent_fallback_meta.get("errors", [])[:5])
                        st.session_state.projections=result
                        st.session_state["matchup_meta"] = {}
                        st.session_state["matchup_details"] = pd.DataFrame()
                        st.session_state["matchup_playtype_details"] = pd.DataFrame()
                        st.session_state.source_errors=list(errors or [])
                        record_generation_checkpoint("availability mapped",
                                                      projection_rows=len(result),
                                                      eligible_rows=int(result["Eligible"].sum()) if not result.empty and "Eligible" in result else 0)
                        st.session_state.generation_error = {
                            "status": "SUCCESS", "stage": "complete",
                            "players_received": len(players), "projections_created": len(result),
                            "checkpoints": generation_checkpoints,
                        }
                        if result.empty:
                            st.session_state.source_errors.insert(0,"Pobrano zawodników, ale model nie utworzył projekcji. Najczęstsza przyczyna: brak MIN (średniej minut) lub brak rozpoznanych statystyk.")
                except Exception as exc:
                    st.session_state.projections=pd.DataFrame()
                    fetched_count = len(players) if "players" in locals() and isinstance(players, pd.DataFrame) else 0
                    st.session_state.player_count = fetched_count
                    trace = traceback.format_exc(limit=8)
                    st.session_state.generation_error = {
                        "status": "FAILED", "stage": generation_stage,
                        "exception_type": type(exc).__name__, "message": str(exc),
                        "players_received": fetched_count, "traceback": trace[-5000:],
                        "checkpoints": generation_checkpoints,
                    }
                    st.session_state.source_errors = [
                        f"Błąd generowania na etapie [{generation_stage}]: {type(exc).__name__}: {exc}",
                        "TRACEBACK (ostatnie ramki): " + trace[-5000:],
                    ]

st.subheader("📋 Raport diagnostyczny NBA EDGE ENGINE")
st.caption("Raport techniczny po skanowaniu. Kopiowanie: kliknij ikonę w prawym górnym rogu bloku tekstowego.")
_diag_proj = st.session_state.get("projections")
if not isinstance(_diag_proj, pd.DataFrame):
    _diag_proj = pd.DataFrame()
_diag_dq = st.session_state.get("data_quality", {}) or {}
_diag_rotation = st.session_state.get("rotation_meta", {}) or {}
_diag_injury = st.session_state.get("injury_meta", {}) or {}
_diag_recent = st.session_state.get("recent_match", {}) or {}
_diag_fallback = st.session_state.get("recent_fallback_meta", {}) or {}
_diag_timing = st.session_state.get("nba_timings", {}) or {}
_diag_lines = [
    "NBA EDGE ENGINE — RAPORT DIAGNOSTYCZNY",
    "Data raportu: " + datetime.now().astimezone().isoformat(timespec="seconds"),
    "Build: 3.51",
    "Generowanie: " + ("TAK" if not _diag_proj.empty else ("NIEUDANE / BRAK PROJEKCJI" if st.session_state.get("generation_attempted") else "NIE URUCHOMIONO")),
    "Mecze w terminarzu: " + str(len(st.session_state.get("games", []) or [])),
    "Zawodnicy pobrani: " + str(st.session_state.get("player_count", 0)),
    "Zawodnicy po walidacji rosteru: " + str(_diag_dq.get("unique_players", 0)),
    "Drużyny oczekiwane / znalezione: " + str(len(_diag_dq.get("expected_teams", []))) + " / " + str(len(_diag_dq.get("found_teams", []))),
    "Brakujące drużyny: " + (", ".join(_diag_dq.get("missing_teams", [])) or "BRAK"),
    "Nieoczekiwane drużyny: " + (", ".join(_diag_dq.get("unexpected_teams", [])) or "BRAK"),
    "Odrzucone rekordy rosteru: " + str(_diag_dq.get("rows_dropped", 0)),
    "Duplikaty ID / niepoprawne ID: " + str(_diag_dq.get("duplicate_ids", 0)) + " / " + str(_diag_dq.get("invalid_ids", 0)),
    "Dane formy L5 / L10: " + str(st.session_state.get("recent5_count", 0)) + " / " + str(st.session_state.get("recent10_count", 0)),
    "ESPN fallback użyty: " + str(_diag_fallback.get("used", False)) + " | pobrano: " + str(_diag_fallback.get("received", 0)) + "/" + str(_diag_fallback.get("requested", 0)) + " | timeout: " + str(_diag_fallback.get("timed_out", 0)),
    "Drużyny z danymi tempa: " + str(st.session_state.get("team_stats_count", 0)),
    "Drużyny z danymi obrony: " + str(st.session_state.get("opponent_stats_count", 0)),
    "ESPN Team Context: " + str((st.session_state.get("team_context_meta", {}) or {}).get("status", "NO DATA")) + " | pobrano: " + str((st.session_state.get("team_context_meta", {}) or {}).get("received", 0)) + "/" + str((st.session_state.get("team_context_meta", {}) or {}).get("requested", 0)) + " | timeout: " + str((st.session_state.get("team_context_meta", {}) or {}).get("timed_out", 0)),
    "ESPN Team Context pokrycie pace/defense: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pace_received", 0)) + "/" + str((st.session_state.get("team_context_meta", {}) or {}).get("defense_received", 0))
        + " | statystyki per-game drużyny: " + str((st.session_state.get("team_context_meta", {}) or {}).get("team_rate_metrics", [])),
    "ESPN Team Context błędy/schema: " + str((st.session_state.get("team_context_meta", {}) or {}).get("errors", [])),
    "PBP Stats opponent totals: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("status", "NOT RUN"))
        + " | drużyny: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("received_teams", 0))
        + " | denominator: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("normalization_by_team", {}))
        + " | pola rozpoznane: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("recognized_provider_fields", []))
        + " | metryki: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("output_metrics", []))
        + " | retryable: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("retryable", False))
        + " | błędy: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats_opponent_totals", {}).get("errors", [])),
    "Pokrycie defensywy rynkowej PBP: " + str((st.session_state.get("team_context_meta", {}) or {}).get("market_defense_coverage", {})),
    "PBP Stats Team Context: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats", {}).get("status", "NOT RUN"))
        + " | pace: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats", {}).get("team_pace_received", 0))
        + " | defense: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats", {}).get("opponent_defense_received", 0))
        + " | błędy: " + str((st.session_state.get("team_context_meta", {}) or {}).get("pbpstats", {}).get("errors", [])),
    "Końcowe pokrycie tempa / obrony: " + str((st.session_state.get("team_context_meta", {}) or {}).get("final_pace_coverage", 0))
        + " / " + str((st.session_state.get("team_context_meta", {}) or {}).get("final_defense_coverage", 0))
        + " drużyn | brak tempa: " + str((st.session_state.get("team_context_meta", {}) or {}).get("final_missing_pace", []))
        + " | brak obrony: " + str((st.session_state.get("team_context_meta", {}) or {}).get("final_missing_defense", [])),
    "Pokrycie matchupów w projekcjach: " + str((int((_diag_proj.get("Matchup status", pd.Series(dtype=str)) == "APPLIED").sum()) if isinstance(_diag_proj, pd.DataFrame) and not _diag_proj.empty else 0))
        + " / " + str(len(_diag_proj) if isinstance(_diag_proj, pd.DataFrame) else 0)
        + " rekordów rynkowych | pokrycie tempa: " + str((int(_diag_proj.get("Pace status", pd.Series(dtype=str)).isin(["APPLIED", "NEUTRAL"]).sum()) if isinstance(_diag_proj, pd.DataFrame) and not _diag_proj.empty else 0))
        + " | brak matchupów rynkowych: " + str((int((_diag_proj.get("Matchup status", pd.Series(dtype=str)) != "APPLIED").sum()) if isinstance(_diag_proj, pd.DataFrame) and not _diag_proj.empty else 0)),
    "Metryki ESPN team: pace/defense = " + str((st.session_state.get("team_context_meta", {}) or {}).get("team_metrics", [])) + " / " + str((st.session_state.get("team_context_meta", {}) or {}).get("opponent_metrics", [])),
    "NBA Tracking: " + str((st.session_state.get("tracking_meta", {}) or {}).get("status", "NO DATA"))
        + " | dopasowani: " + str((st.session_state.get("tracking_meta", {}) or {}).get("matched_players", 0))
        + " | potential AST: " + str((st.session_state.get("tracking_meta", {}) or {}).get("passing_players", 0))
        + " | rebound chances: " + str((st.session_state.get("tracking_meta", {}) or {}).get("rebounding_players", 0)),
    "NBA Tracking błędy: " + str((st.session_state.get("tracking_meta", {}) or {}).get("errors", []))
        + " | budżet: " + str((st.session_state.get("tracking_meta", {}) or {}).get("budget_error", "NONE")),
    "NBA Stats adapter: " + str(NBA_STATS_SOURCE_VERSION),
    "Bezpośrednie matchupy: " + str((st.session_state.get("matchup_meta", {}) or {}).get("direct", {}).get("status", "NOT RUN"))
        + " | wiersze: " + str((st.session_state.get("matchup_meta", {}) or {}).get("direct", {}).get("rows", 0))
        + " | gracze z obrońcą: " + str((st.session_state.get("matchup_meta", {}) or {}).get("defender_players", 0)),
    "Synergy play-types: " + str((st.session_state.get("matchup_meta", {}) or {}).get("playtype", {}).get("status", "NOT RUN"))
        + " | PTS skorygowane: " + str((st.session_state.get("matchup_meta", {}) or {}).get("pts_adjusted", 0)),
    "Obrona według pozycji: " + str((st.session_state.get("position_defense_meta", {}) or {}).get("status", "NOT RUN"))
        + " | logi: " + str((st.session_state.get("position_defense_meta", {}) or {}).get("game_rows", 0))
        + " | profile: " + str((st.session_state.get("position_defense_meta", {}) or {}).get("profile_rows", 0))
        + " | próbki wystarczające: " + str((st.session_state.get("position_defense_meta", {}) or {}).get("covered_rows", 0)),
    "Obrona według archetypów: " + str((st.session_state.get("archetype_defense_meta", {}) or {}).get("status", "NOT RUN"))
        + " | sklasyfikowani gracze: " + str((st.session_state.get("archetype_defense_meta", {}) or {}).get("classified_players", 0))
        + " | profile: " + str((st.session_state.get("archetype_defense_meta", {}) or {}).get("profile_rows", 0))
        + " | próbki wystarczające: " + str((st.session_state.get("archetype_defense_meta", {}) or {}).get("covered_rows", 0)),
    "Status kontuzji: " + str(_diag_injury.get("status", "NO DATA")) + " | ESPN: " + str(_diag_injury.get("espn_status", "NO DATA")) + " | NBA Official: " + str(_diag_injury.get("official_status", "NO DATA")) + " | rekordy: " + str(_diag_injury.get("rows", 0)),
    "Rotacja historyczna: " + str(_diag_rotation.get("status", "NO DATA")) + " | team-games: " + str(_diag_rotation.get("team_games", 0)) + " | player-games: " + str(_diag_rotation.get("history_rows", 0)) + " | skorygowani: " + str(_diag_rotation.get("adjusted_players", 0)),
    "Czasówki źródeł: " + (str(_diag_timing) if _diag_timing else "NO DATA"),
    "Etap generowania: " + str((st.session_state.get("generation_error", {}) or {}).get("stage", "NOT RECORDED"))
        + " | status: " + str((st.session_state.get("generation_error", {}) or {}).get("status", "NO DATA"))
        + " | wyjątek: " + str((st.session_state.get("generation_error", {}) or {}).get("exception_type", "NONE"))
        + " | gracze zachowani: " + str((st.session_state.get("generation_error", {}) or {}).get("players_received", st.session_state.get("player_count", 0))),
    "Etapy pipeline: " + " -> ".join(
        str(item.get("stage", "?")) + " " + str({k: v for k, v in item.items() if k != "stage"})
        for item in (st.session_state.get("generation_error", {}) or {}).get("checkpoints", [])
    ) if (st.session_state.get("generation_error", {}) or {}).get("checkpoints") else "Etapy pipeline: NO CHECKPOINTS",
    "Liczba projekcji: " + str(len(_diag_proj)),
    "Walk-forward backtest: " + str((st.session_state.get("backtest_meta", {}) or {}).get("status", "NOT RUN"))
        + " | prognozy OOS: " + str((st.session_state.get("backtest_meta", {}) or {}).get("forecast_rows", 0)),
    "Empiryczna zmienność SD: " + str((st.session_state.get("backtest_meta", {}) or {}).get("volatility_updated", 0))
        + " rynków | zawodnicy: " + str((st.session_state.get("backtest_meta", {}) or {}).get("volatility_players", 0)),
]
if not _diag_proj.empty:
    if "Market" in _diag_proj.columns:
        _diag_market_counts = _diag_proj.groupby("Market").size().to_dict()
        _diag_lines.append("Projekcje według rynku: " + ", ".join(f"{k}={v}" for k, v in sorted(_diag_market_counts.items())))
    if "Projection quality" in _diag_proj.columns:
        _diag_quality = _diag_proj["Projection quality"].fillna("NO DATA").value_counts().to_dict()
        _diag_lines.append("Jakość projekcji: " + ", ".join(f"{k}={v}" for k, v in _diag_quality.items()))
    if "Recommendation status" in _diag_proj.columns:
        _diag_status = _diag_proj["Recommendation status"].fillna("NO DATA").value_counts().to_dict()
        _diag_lines.append("Status rekomendacji: " + ", ".join(f"{k}={v}" for k, v in _diag_status.items()))
    if "Minutes confidence" in _diag_proj.columns:
        _diag_minutes = _diag_proj["Minutes confidence"].fillna("NO DATA").value_counts().to_dict()
        _diag_lines.append("Wiarygodność minut: " + ", ".join(f"{k}={v}" for k, v in _diag_minutes.items()))
    _diag_adjustments = pd.to_numeric(_diag_proj.get("Injury minutes adjustment", pd.Series(dtype=float)), errors="coerce").fillna(0)
    _diag_lines.append("Projekcje z korektą minut >0.1: " + str(int((_diag_adjustments.abs() > 0.1).sum())))
for _diag_period, _diag_report in _diag_recent.items():
    _diag_lines.append("Pokrycie " + str(_diag_period) + ": " + str(_diag_report.get("matched", 0)) + "/" + str(_diag_report.get("espn_players", 0)) + " | NBA Stats: " + str(_diag_report.get("nba_stats_matched", 0)) + " | ESPN logs: " + str(_diag_report.get("fallback_matched", 0)))
for _diag_error in (st.session_state.get("source_errors", []) or [])[:12]:
    _diag_lines.append("BŁĄD ŹRÓDŁA: " + str(_diag_error))
for _diag_error in (st.session_state.get("recent_errors", []) or [])[:8]:
    _diag_lines.append("BŁĄD FORMY: " + str(_diag_error))
for _diag_error in (st.session_state.get("team_data_errors", []) or [])[:8]:
    _diag_lines.append("BŁĄD DANYCH DRUŻYN: " + str(_diag_error))
if st.session_state.get("scan_error"):
    _diag_lines.append("BŁĄD SKANU: " + str(st.session_state.get("scan_error")))
st.code("\n".join(_diag_lines), language=None)

projections=st.session_state.projections
if not projections.empty:
    st.success(f"Utworzono {len(projections)} projekcji dla {st.session_state.player_count} zawodników.")
    roster_quality = st.session_state.get("data_quality", {})
    if roster_quality.get("missing_teams") or roster_quality.get("rows_dropped", 0):
        st.warning(
            "Kontrola rosterów wykryła niepełne lub odrzucone dane. "
            + ("Brakujące drużyny: " + ", ".join(roster_quality.get("missing_teams", [])) + ". "
               if roster_quality.get("missing_teams") else "")
            + "Odrzucone rekordy: " + str(roster_quality.get("rows_dropped", 0))
            + ". Nie traktuj shortlisty jako pełnego skanu kolejki."
        )
    inj_meta = st.session_state.get("injury_meta", {})
    team_ready = st.session_state.get("team_stats_count", 0) > 0 and st.session_state.get("opponent_stats_count", 0) > 0
    st.warning(
        "Linia fair jest punktem odniesienia modelu, a nie linią bukmachera ani rekomendacją OVER/UNDER. SD może pochodzić z empirycznych logów zawodnika, ale nadal nie jest skalibrowane OOS dla kontekstowego silnika. "
        + ("Korekty tempa i pace-normalized matchup są stosowane. " if team_ready
           else "Dane tempa/obrony drużyn nie zostały pobrane — korekty tempa i matchupu NIE są stosowane. ")
        + "Minutes Engine uwzględnia trend minut. AST/REB mogą wykorzystywać potential assists i rebound chances z NBA optical tracking, jeśli źródło zwróci dane i próbka wynosi co najmniej 10 meczów. Tracking nie identyfikuje indywidualnego obrońcy ani schematu PnR. Brak danych nie jest zastępowany szacunkiem."
    )
    recent5_n = st.session_state.get("recent5_count", 0)
    recent10_n = st.session_state.get("recent10_count", 0)
    if recent10_n == 0 and recent5_n == 0:
        st.warning("Brak dopasowanych danych L5/L10 — projekcje opierają się na bazie sezonowej ESPN. "
                   "NBA Stats ma teraz ograniczone do dwóch prób po 18 s, aby nie pozostawiać długich zapytań w tle. "
                   "Sprawdź szczegóły w „Kontroli jakości pobranych danych”.")
    elif recent10_n == 0 or recent5_n == 0:
        st.info(f"Forma częściowo dostępna: L5={recent5_n} zawodników, L10={recent10_n} zawodników. "
                "Brakujący zakres nie jest uzupełniany fikcyjnymi wartościami.")
    if not inj_meta.get("feed_available"):
        st.error("Nie udało się pobrać ani ESPN injuries feed, ani oficjalnego raportu NBA. Statusy dostępności są NIEZNANE (NO DATA). "
                 + (("Szczegóły: " + inj_meta["error"]) if inj_meta.get("error") else ""))
    else:
        today_pl = datetime.now(ZoneInfo("Europe/Warsaw")).date().isoformat()
        stale_note = (" Wybrana data różni się od dzisiejszej — źródła pokazują bieżący stan i mogą nie odpowiadać wybranemu dniowi."
                      if inj_meta.get("game_date") != today_pl else "")
        st.caption(
            "Kontuzje: ESPN=" + str(inj_meta.get("espn_status", "NO DATA"))
            + " · NBA Official=" + str(inj_meta.get("official_status", "NO DATA"))
            + " · status łączny=" + str(inj_meta.get("status", "NO DATA"))
            + " · rekordy=" + str(inj_meta.get("rows", 0))
            + " · pobrano ESPN=" + str(inj_meta.get("fetched_at", "?"))
            + " UTC · raport NBA=" + str(inj_meta.get("official_fetched_at", "?"))
            + " · metoda=" + str(inj_meta.get("official_discovery", "n/d")) + stale_note
        )
        if inj_meta.get("official_url"):
            st.markdown("[Otwórz pobrany oficjalny raport NBA](" + inj_meta["official_url"] + ")")
        if inj_meta.get("status") != "DUAL SOURCE":
            st.warning("Dostępne jest tylko jedno źródło statusów kontuzji. Dane mają status PARTIALLY VERIFIED; sprawdź oficjalny raport przed wyborem typu.")
    dq = st.session_state.get("data_quality", {})
    with st.expander("Kontrola jakości pobranych danych", expanded=False):
        if dq:
            q1, q2, q3, q4 = st.columns(4)
            q1.metric("Unikalni zawodnicy", dq.get("unique_players", 0))
            q2.metric("Zduplikowane ID", dq.get("duplicate_ids", 0))
            q3.metric("Brakujące wartości bazowe", dq.get("missing_core_values", 0))
            q4.metric("Drużyny w danych", dq.get("teams_found", 0))
            if dq.get("duplicate_ids", 0) or dq.get("invalid_ids", 0) or dq.get("unexpected_rows_dropped", 0) or dq.get("missing_teams"):
                st.warning("Roster wymaga uwagi: odrzucone rekordy=" + str(dq.get("rows_dropped", 0))
                           + ", brakujące drużyny=" + str(len(dq.get("missing_teams", [])))
                           + ". Projekcje obejmują wyłącznie rekordy z poprawnym ID i drużyną z terminarza.")
            else:
                st.success("Kontrola tożsamości rosterów przeszła: ID są unikalne, a drużyny zgodne z terminarzem. To nie jest niezależna weryfikacja statystyk.")
            if dq.get("unexpected_teams"):
                st.error("Odrzucono zawodników z drużyn spoza terminarza: " + ", ".join(dq["unexpected_teams"]))
            if dq.get("invalid_ids") or dq.get("duplicate_ids"):
                st.warning("Niepoprawne lub powielone ID ESPN: " + str(dq.get("invalid_ids", 0) + dq.get("duplicate_ids", 0)))
            st.write("**Zawodnicy z formą po połączeniu NBA Stats + ESPN Game Logs:** L5: " + str(st.session_state.get("recent5_count", 0)) + " · L10: " + str(st.session_state.get("recent10_count", 0)))
            st.caption("Adapter NBA Stats: " + str(NBA_STATS_SOURCE_VERSION) + " · wspólny limit skanu: " + str(NBA_STATS_BUDGET_SECONDS) + " s.")
            rotation_meta = st.session_state.get("rotation_meta", {})
            if rotation_meta:
                st.write("**Historyczna analiza rotacji ESPN:** "
                         + str(rotation_meta.get("status", "NO DATA"))
                         + " · mecze: " + str(rotation_meta.get("team_games", 0))
                         + " · rekordy gracz/mecz: " + str(rotation_meta.get("history_rows", 0))
                         + " · zawodnicy z korektą: " + str(rotation_meta.get("adjusted_players", 0)))
                rotation_fetch = rotation_meta.get("fetch", {})
                if rotation_fetch:
                    st.caption("Pobrane dzienniki ESPN: " + str(rotation_fetch.get("received", 0))
                               + " / " + str(rotation_fetch.get("requested", 0))
                               + " zawodników · timeout: " + str(rotation_fetch.get("timed_out", 0))
                               + " · status: " + str(rotation_fetch.get("status", "NO DATA")))
                st.caption("Nieobecność w historycznym box score jest tylko proxy — nie potwierdza kontuzji. Korekta minut jest silnie zmniejszana i ograniczana.")
            fallback_meta = st.session_state.get("recent_fallback_meta", {})
            if fallback_meta.get("used"):
                st.write("**Awaryjne źródło formy ESPN Game Logs:** "
                         + str(fallback_meta.get("received", 0)) + " / "
                         + str(fallback_meta.get("requested", 0)) + " zawodników · timeout: "
                         + str(fallback_meta.get("timed_out", 0)))
            for recent_error in st.session_state.get("recent_errors", []):
                st.warning("Forma niedostępna: " + str(recent_error))
            for label, report in (st.session_state.get("recent_match") or {}).items():
                st.write(f"**Pokrycie formy {label} po połączeniu źródeł:** {report['matched']} z {report['espn_players']} zawodników · NBA Stats: {report.get('nba_stats_matched', 0)} · ESPN Game Logs: {report.get('fallback_matched', 0)}"
                         + (" · metody: " + ", ".join(f"{k}: {v}" for k, v in report["by_method"].items()) if report["by_method"] else ""))
                if report["espn_unmatched"]:
                    with st.expander(f"Zawodnicy bez danych formy {label} ({len(report['espn_unmatched'])}) — projekcja oparta tylko na sezonie"):
                        st.write(", ".join(report["espn_unmatched"]))
            st.write(f"**Dane drużyn z NBA Stats:** tempo: {st.session_state.get('team_stats_count', 0)} drużyn · obrona rywali: {st.session_state.get('opponent_stats_count', 0)} drużyn")
            for team_error in st.session_state.get("team_data_errors", []):
                st.warning("Dane drużyn niedostępne: " + str(team_error))
            timings = st.session_state.get("nba_timings") or {}
            if timings:
                st.write("**Czas odpowiedzi NBA Stats (s):** " + " · ".join(f"{k}: {v}" for k, v in sorted(timings.items())))
            if inj_meta:
                st.write(f"**Kontuzje:** status feedu {inj_meta.get('status', '?')} · wpisów: {inj_meta.get('rows', 0)}")
            st.write("**Drużyny oczekiwane z terminarza:** " + ", ".join(dq.get("expected_teams", [])))
            st.write("**Drużyny znalezione w rosterach:** " + ", ".join(dq.get("found_teams", [])))
            if dq.get("missing_teams"):
                st.error("Brak rosteru dla drużyn: " + ", ".join(dq["missing_teams"]))
            if dq.get("unexpected_teams"):
                st.warning("Wykryto zawodników spoza drużyn z terminarza: " + ", ".join(dq["unexpected_teams"]))
            market_counts = projections.groupby("Market").size().to_dict() if "Market" in projections.columns else {}
            st.write("**Liczba projekcji według rynku:** " + " · ".join(f"{k}: {v}" for k, v in sorted(market_counts.items())))
            if dq.get("team_counts"):
                st.dataframe(pd.DataFrame([{"Drużyna": k, "Zawodnicy": v} for k, v in dq["team_counts"].items()]), use_container_width=True, hide_index=True)

    market_labels = {
        "PTS": "Punkty (PTS)",
        "REB": "Zbiórki (REB)",
        "AST": "Asysty (AST)",
        "3PM": "Celne rzuty za 3 (3PM)",
        "FGA": "Próby rzutów z gry (FGA)",
        "STL": "Przechwyty (STL)",
        "BLK": "Bloki (BLK)",
        "PRA": "Punkty + zbiórki + asysty (PRA)",
        "PR": "Punkty + zbiórki (PR)",
        "PA": "Punkty + asysty (PA)"
    }
    st.info("Ranking pokazuje shortlistę według projekcji, nie gotowe typy. Status rekomendacji rozdziela filtr zdrowia od jakości modelu. Nawet status READY oznacza wyłącznie gotowość do sprawdzenia rzeczywistej linii i kursu — nie zatwierdzony zakład.")

    has_gate = "Eligible" in projections.columns
    shown = projections[projections["Eligible"]] if has_gate else projections
    excluded = projections[~projections["Eligible"]] if has_gate else projections.iloc[0:0]
    if not excluded.empty:
        excluded_players = excluded.drop_duplicates(subset=["Player ID", "Player"])[
            ["Player", "Team", "Opponent", "Availability", "Availability note"]]
        with st.expander(f"Wykluczeni z rekomendacji — kontuzje / niepewny status ({len(excluded_players)})"):
            st.caption("OUT, DOUBTFUL i QUESTIONABLE są wyłączeni do czasu potwierdzenia dostępności. "
                       "Day-To-Day i nieznane statusy są traktowane jak QUESTIONABLE.")
            st.dataframe(excluded_players, use_container_width=True, hide_index=True)

    for market in ["PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK", "PRA", "PR", "PA"]:
        subset = shown[shown["Market"] == market].sort_values("Projection", ascending=False).head(8)
        if subset.empty:
            continue
        st.subheader(market_labels.get(market, market))
        for rank, (_, p) in enumerate(subset.iterrows(), start=1):
            player_name = str(p.get("Player", "Unknown"))
            team_name = str(p.get("Team", ""))
            opponent_name = str(p.get("Opponent", ""))
            st.markdown(f"**{player_name} ({team_name}) vs {opponent_name}**")
            if rank <= 3:
                st.markdown(f":orange[★ WYSOKA PROJEKCJA — miejsce {rank} wśród pokazanych zawodników]")
            a, b, c, d = st.columns(4)
            a.metric("PROJEKCJA MODELU: " + market_labels.get(market, market), round(float(p["Projection"]), 1))
            b.metric("Przewidywane minuty", p["Projected minutes"])
            c.metric("Wiarygodność minut", str(p.get("Minutes confidence", "NO DATA")).split(" — ")[0])
            d.metric("Średnia sezonowa: " + market, p["Season avg"] if pd.notna(p["Season avg"]) else "NO DATA")
            st.metric("Linia odniesienia modelu", f'{p["Fair line"]:.1f}' if pd.notna(p.get("Fair line")) else "BRAK")
            st.caption("To linia fair modelu, nie linia bukmachera. Status: " + str(p.get("Recommendation status", "SHORTLIST ONLY")) + ". READY oznacza tylko gotowość do porównania z linią i kursem.")
            avail = p.get("Availability")
            if avail and avail != "NOT LISTED":
                st.caption(f"Dostępność: {avail}" + (f" — {p.get('Availability note')}" if p.get("Availability note") else ""))
            if p.get("Absent teammates"):
                st.caption("Nieobecni koledzy (OUT): " + str(p["Absent teammates"]))
            st.caption("Rotacja: " + str(p.get("Rotation opportunity status", "NO DATA"))
                       + " · korekta historyczna: " + str(p.get("Injury minutes adjustment", 0.0)) + " min")
            st.caption("Dowód redystrybucji: " + str(p.get("Rotation adjustment status", "NO HISTORICAL SIGNAL")))
            with st.expander("Pełne statystyki i szczegóły modelu"):
                st.write("**Statystyka, której dotyczy projekcja:** " + market_labels.get(market, market))
                st.write("**Dane zawodnika i obliczenia dostępne w modelu:**")
                detail = p.to_dict()
                detail_labels = {
                    "Season avg": "Średnia sezonowa dla tego rynku",
                    "Recent avg": "Średnia z ostatnich meczów (jeśli dostępna)",
                    "Recent 5 avg": "Średnia z ostatnich 5 meczów",
                    "Recent 10 avg": "Średnia z ostatnich 10 meczów",
                    "Recent trend %": "Zmiana tempa produkcji względem sezonu (%)",
                    "Recent form weight %": "Waga formy L5/L10 w projekcji (%)",
                    "Recent sample games": "Liczba meczów w próbie ostatniej formy",
                    "Season minutes": "Średnia minut sezonu",
                    "Recent 10 minutes": "Minuty w ostatnich 10 meczach",
                    "Recent 5 minutes": "Minuty w ostatnich 5 meczach",
                    "Minutes trend %": "Zmiana minut względem sezonu (%)",
                    "Minutes recent weight %": "Waga ostatnich minut w prognozie (%)",
                    "Minutes sample games": "Liczba ostatnich meczów wykorzystanych do oceny minut",
                    "Minutes season games": "Liczba meczów w sezonowej bazie minut",
                    "Minutes confidence": "Wiarygodność prognozy minut na podstawie wielkości próby",
                    "Minutes role signal": "Sygnał zmiany roli na podstawie trendu minut",
                    "L5-L10 minutes gap": "Różnica średnich minut L5 i L10",
                    "Injury minutes adjustment": "Korekta minut z absencji na podstawie historii rotacji",
                    "Rotation adjustment status": "Status historycznej korekty rotacji",
                    "Rotation evidence": "Liczba historycznych meczów z nieobecnością i obecnością kolegi",
                    "Rotation OUT teammates": "Potwierdzeni nieobecni koledzy wykorzystani w analizie",
                    "Rotation method": "Metoda szacowania redystrybucji minut",
                    "Minutes method": "Metoda obliczania minut",
                    "Rotation opportunity status": "Ocena okazji rotacyjnej po absencjach",
                    "Projected minutes uplift vs season": "Prognozowany wzrost minut względem sezonu, bez korekty kontuzji",
                    "Applied injury minutes adjustment": "Korekta minut z absencji zastosowana przez model historyczny",
                    "Opponent pace-normalized allowed": "Statystyka rywala po korekcie tempa",
                    "League allowed avg": "Średnia ligowa statystyki dopuszczanej",
                    "Matchup status": "Status korekty matchupowej",
                    "Pace status": "Status korekty tempa",
                    "Estimated SD": "Szacowana zmienność (proxy lub empiryczna; status poniżej)",
                    "Tracking status": "Status trackingu okazji AST/REB",
                    "Tracking sample games": "Liczba meczów w próbie trackingowej",
                    "Potential assists per game": "Potential assists na mecz",
                    "Projected potential assists": "Prognozowane potential assists",
                    "Potential assist conversion %": "Konwersja potential assists na AST",
                    "Rebound chances per game": "Rebound chances na mecz",
                    "Projected rebound chances": "Prognozowane rebound chances",
                    "Rebound chance conversion %": "Konwersja rebound chances na REB",
                    "Tracking blend weight %": "Rzeczywista waga trackingu w głównej projekcji (obecnie 0%)",
                    "Opportunity research weight %": "Eksperymentalna waga do testów (nieużywana w głównej projekcji)",
                    "Opportunity shadow projection": "Projekcja AST/REB z okazji — SHADOW",
                    "Opportunity shadow delta": "Różnica shadow względem głównej projekcji",
                    "Opportunity shadow status": "Status projekcji okazji (bez wpływu na typy)",
                    "Opportunity conversion source": "Źródło danych konwersji okazji",
                    "Opportunity sample alignment": "Zgodność prób tracking/ESPN",
                    "Opportunity rate per 36": "Okazje na 36 minut",
                    "Actual stat rate per 36": "Statystyka na 36 minut",
                    "Opportunity-based projection": "Projekcja z okazji przed połączeniem z bazą",
                    "Defensive opportunity factor": "Korekta defensywna archetypu/pozycji",
                    "Position PTS factor": "Obrona pozycji — punkty",
                    "Position REB factor": "Obrona pozycji — zbiórki",
                    "Position AST factor": "Obrona pozycji — asysty",
                    "Position 3PM factor": "Obrona pozycji — celne trójki",
                    "Position FGA factor": "Obrona pozycji — próby rzutów",
                    "Position STL factor": "Obrona pozycji — przechwyty",
                    "Position BLK factor": "Obrona pozycji — bloki",
                    "Archetype PTS factor": "Obrona archetypu — punkty",
                    "Archetype REB factor": "Obrona archetypu — zbiórki",
                    "Archetype AST factor": "Obrona archetypu — asysty",
                    "Archetype 3PM factor": "Obrona archetypu — celne trójki",
                    "Archetype 3PA factor": "Obrona archetypu — próby za 3",
                    "Archetype FGA factor": "Obrona archetypu — próby rzutów",
                    "Archetype FTA factor": "Obrona archetypu — wolne",
                    "Archetype STL factor": "Obrona archetypu — przechwyty",
                    "Archetype BLK factor": "Obrona archetypu — bloki",
                    "Defensive opportunity adjustment %": "Zmiana shadow względem głównej projekcji (%)",
                    "Role-adjusted shadow projection": "Projekcja shadow po korekcie roli i pozycji",
                    "Defensive opportunity status": "Status sygnału defensywnego",
                    "Defensive evidence sources": "Źródła sygnału defensywnego",
                    "Position defense reliability": "Wiarygodność próbki pozycyjnej",
                    "Archetype defense reliability": "Wiarygodność próbki archetypu",
                    "Fair line": "Linia odniesienia modelu — nie linia bukmachera",
                    "Volatility status": "Status zmienności",
                    "Projected minutes": "Przewidywane minuty",
                    "Baseline": "Projekcja bazowa przed korektami",
                    "Projected FGA": "Przewidywane próby rzutów z gry",
                    "Projected 3PA": "Przewidywane próby za 3",
                    "Projected FTA": "Przewidywane próby wolnych",
                    "2P%": "Skuteczność za 2",
                    "3P%": "Skuteczność za 3",
                    "FT%": "Skuteczność wolnych",
                    "Pace factor": "Korekta tempa",
                    "Opponent allowed avg": "Średnia statystyka dopuszczana przez rywala",
                    "Matchup factor": "Korekta matchupowa",
                    "Projection": "Końcowa projekcja",
                    "Data status": "Jakość i kompletność danych",
                    "Projection quality": "Poziom jakości projekcji",
                    "Recommendation status": "Status rekomendacji",
                    "Model note": "Ograniczenia modelu",
                    "Player ID": "ID zawodnika (ESPN)",
                    "Availability": "Status dostępności",
                    "Availability note": "Komentarz do statusu",
                    "Availability source": "Źródło statusu",
                    "Eligible": "Przeszedł filtr dostępności",
                    "Absent teammates": "Nieobecni koledzy (OUT)",
                    "Absent teammate MPG": "Minuty nieobecnych kolegów (MPG)"
                }
                readable = {detail_labels.get(k, k): v for k, v in detail.items()}
                st.dataframe(pd.DataFrame([readable]), use_container_width=True, hide_index=True)
                st.caption("NO DATA / NOT APPLIED oznacza brak wejścia do korekty. Sugerowane linie opierają się na przybliżonej zmienności rynku — nie są potwierdzonym value bet.")
elif st.session_state.get("generation_attempted"):
    st.error("Generowanie nie utworzyło projekcji. Szczegóły diagnostyczne poniżej.")
    st.write(f"**Drużyny do pobrania:** {st.session_state.get('team_id_count',0)} · **Zawodnicy pobrani z ESPN:** {st.session_state.get('player_count',0)}")
    if st.session_state.get("unresolved_teams"):
        st.write("**Nierozpoznane drużyny:** "+", ".join(st.session_state.unresolved_teams))
    if st.session_state.get("player_columns"):
        st.caption("Kolumny otrzymane z ESPN: "+", ".join(st.session_state.player_columns))
    with st.expander("Diagnostyka źródeł",expanded=True):
        for error in st.session_state.get("source_errors",[])[:30]: st.write("• "+str(error))
elif games:
    st.info("Terminarz jest gotowy. Kliknij „Generuj projekcje”, aby pobrać dane zawodników.")
else:
    st.info("Kliknij „Skanuj całą kolejkę”, aby pobrać mecze na wybrany dzień.")

if not st.session_state.get("projections", pd.DataFrame()).empty:
    st.download_button(
        "POBIERZ PEŁNE PROJEKCJE CSV",
        data=st.session_state["projections"].to_csv(index=False).encode("utf-8-sig"),
        file_name=f"nba_edge_projections_{game_date.isoformat()}.csv",
        mime="text/csv", use_container_width=True, key="download_projections_csv"
    )
    edge_pool = st.session_state["projections"].copy()
    if "Eligible" in edge_pool.columns:
        edge_pool = edge_pool[edge_pool["Eligible"] == True]
    if edge_pool.empty:
        st.info("Brak zawodników z potwierdzoną dostępnością do kalkulatora.")
    else:
        st.divider()
        st.subheader("Zaawansowana analiza defensywy i matchupów")
        st.caption("Analizy historyczne z logów ESPN. Pozycje i role pochodzą z próby zawodników bieżącej kolejki; nie są pełną ligową rekonstrukcją defensywy.")
        position_meta = st.session_state.get("position_defense_meta", {}) or {}
        if st.button("ANALIZUJ OBRONĘ: POZYCJE + ARCHETYPY", use_container_width=True):
            roster_for_positions = st.session_state.get("current_roster", pd.DataFrame())
            try:
                records = tuple(
                    (str(row["PLAYER_ID"]), str(row["PLAYER_NAME"]), str(row["TEAM_ABBREVIATION"]))
                    for _, row in roster_for_positions.drop_duplicates("PLAYER_ID").iterrows()
                    if str(row.get("PLAYER_ID", "")).strip()
                )
                position_log_fetch = getattr(source_module, "fetch_espn_rotation_game_logs", None) or fetch_espn_rotation_game_logs
                if position_log_fetch is None:
                    raise RuntimeError("Adapter historycznych logów ESPN jest niedostępny.")
                with st.spinner(f"Pobieram logi ESPN do analizy obrony pozycyjnej ({len(records)} zawodników)..."):
                    position_logs, position_fetch_meta = position_log_fetch(
                        records, season_for_date(game_date), max_workers=24, budget_seconds=45
                    )
                position_profile, position_profile_meta = build_position_defense_profile(
                    position_logs, roster_for_positions, min_team_games=5, min_players=3,
                    as_of_date=game_date
                )
                archetype_profile, archetype_meta = build_archetype_defense_profile(
                    position_logs, roster_for_positions, as_of_date=game_date,
                    min_classification_games=5, min_team_games=5, min_players=3
                )
                role_map = build_player_archetype_map(
                    position_logs, as_of_date=game_date, min_classification_games=5
                )
                roster_with_roles = roster_for_positions.copy()
                roster_with_roles["PLAYER_ID"] = roster_with_roles["PLAYER_ID"].astype(str)
                if not role_map.empty:
                    role_map["PLAYER_ID"] = role_map["PLAYER_ID"].astype(str)
                    roster_with_roles = roster_with_roles.merge(
                        role_map, on="PLAYER_ID", how="left", validate="one_to_one"
                    )
                else:
                    roster_with_roles["Archetype"] = "UNKNOWN"
                current_projections = st.session_state.get("projections", pd.DataFrame())
                enriched_positions = attach_position_defense_context(
                    current_projections, roster_for_positions, position_profile
                )
                enriched_positions = attach_archetype_defense_context(
                    enriched_positions, roster_with_roles, archetype_profile
                )
                rolling_profile, rolling_meta = build_rolling_archetype_defense_profile(
                    position_logs, roster_for_positions, as_of_date=game_date,
                    window_games=10, min_team_games=5, min_players=3,
                    min_classification_games=5
                )
                enriched_positions = attach_rolling_archetype_defense_context(
                    enriched_positions, roster_with_roles, rolling_profile
                )
                enriched_positions = attach_defensive_trend_context(
                    enriched_positions, rolling_profile, archetype_profile
                )
                st.session_state["rolling_defense_profile"] = rolling_profile
                st.session_state["rolling_defense_meta"] = {
                    **rolling_meta, "fetch": position_fetch_meta,
                }
                enriched_positions = attach_defensive_opportunity_shadow(enriched_positions)
                shadow_rows = enriched_positions[
                    enriched_positions.get("Defensive opportunity status", pd.Series(dtype=str)).astype(str).str.startswith("SHADOW ONLY")
                ] if not enriched_positions.empty else pd.DataFrame()
                st.session_state["defensive_opportunity_meta"] = {
                    "status": "OK" if not shadow_rows.empty else "NO QUALIFIED ROLE SAMPLE",
                    "shadow_rows": int(len(shadow_rows)),
                    "mean_adjustment_pct": round(float(shadow_rows["Defensive opportunity adjustment %"].mean()), 2) if not shadow_rows.empty else 0.0,
                    "max_abs_adjustment_pct": round(float(shadow_rows["Defensive opportunity adjustment %"].abs().max()), 2) if not shadow_rows.empty else 0.0,
                    "primary_projection_changed": False,
                    "as_of_date_exclusive": str(game_date),
                }
                st.session_state["projections"] = enriched_positions
                st.session_state["position_defense_profile"] = position_profile
                st.session_state["position_defense_meta"] = {
                    **position_profile_meta, "fetch": position_fetch_meta,
                    "game_rows": int(len(position_logs)),
                }
                st.session_state["archetype_defense_profile"] = archetype_profile
                team_defense_profile, team_defense_meta = build_team_defense_profile(
                    st.session_state.get("pbpstats_opponent_totals_frame", pd.DataFrame()),
                    st.session_state.get("team_stats_context", pd.DataFrame())
                )
                st.session_state["team_defense_profile"] = team_defense_profile
                st.session_state["team_defense_meta"] = team_defense_meta
                st.session_state["archetype_defense_meta"] = {
                    **archetype_meta, "fetch": position_fetch_meta,
                    "role_mapped_players": int(role_map["PLAYER_ID"].nunique()) if not role_map.empty else 0,
                }
                st.rerun()
            except Exception as exc:
                st.session_state["position_defense_meta"] = {
                    "status": "ERROR", "errors": [f"{type(exc).__name__}: {exc}"]
                }
        position_meta = st.session_state.get("position_defense_meta", {}) or {}
        if position_meta:
            p1, p2, p3, p4 = st.columns(4)
            fetch_meta = position_meta.get("fetch", {})
            p1.metric("Logi meczowe", position_meta.get("game_rows", 0))
            p2.metric("Gracze z pozycją", position_meta.get("positioned_players", 0))
            p3.metric("Profile matchupów", position_meta.get("profile_rows", 0))
            p4.metric("Próbki wystarczające", position_meta.get("covered_rows", 0))
            st.caption(
                "Status: " + str(position_meta.get("status", "NO DATA"))
                + " · logi: " + str(fetch_meta.get("received", 0)) + "/" + str(fetch_meta.get("requested", 0))
                + " · timeout: " + str(fetch_meta.get("timed_out", 0))
                + " · minimum: 5 team-games i 3 zawodników"
            )
            position_profile = st.session_state.get("position_defense_profile", pd.DataFrame())
            if not position_profile.empty:
                with st.expander("Defensywa przeciwnika według pozycji — statystyki dozwolone", expanded=True):
                    shown = position_profile.sort_values(
                        ["Opponent", "Position"], kind="stable"
                    )
                    st.dataframe(shown.round(3), use_container_width=True, hide_index=True)
            if position_meta.get("errors") or fetch_meta.get("errors"):
                with st.expander("Błędy analizy pozycyjnej"):
                    for error in (position_meta.get("errors", []) + fetch_meta.get("errors", []))[:20]:
                        st.write("• " + str(error))
            st.info("Dane pozycyjne są średnimi na zawodnikomecz z próby bieżącego rosteru, a nie pełnymi sumami dozwolonymi przez drużynę. Nie zmieniają projekcji.")
        rolling_meta = st.session_state.get("rolling_defense_meta", {}) or {}
        if rolling_meta:
            st.subheader("Historyczny matchup defensywny — ostatnie 10 meczów")
            st.caption(
                "Wyłącznie mecze przed datą kolejki · ostatnie 10 dostępnych meczów rywala · "
                "średnie na zawodnikomecz z próby aktualnych rosterów. Nie zmienia projekcji."
            )
            rm1, rm2, rm3 = st.columns(3)
            rm1.metric("Profile matchupów", rolling_meta.get("profile_rows", 0))
            rm2.metric("Próbki wystarczające", rolling_meta.get("covered_rows", 0))
            rm3.metric("Wykluczone przyszłe logi", rolling_meta.get("future_rows_excluded", 0))
            rolling_profile = st.session_state.get("rolling_defense_profile", pd.DataFrame())
            if not rolling_profile.empty:
                with st.expander("Ostatnia forma obrony według archetypu", expanded=True):
                    rolling_market = st.selectbox(
                        "Rynek historyczny",
                        options=list(MARKET_MAP.keys()),
                        key="rolling_defense_market_filter"
                    )
                    show = rolling_profile[[
                        "Opponent", "Archetype", "Games in window", "Players",
                        "Baseline opponents", "Window start", "Window end", "Status",
                        f"Recent observed {rolling_market}/player-game",
                        f"Recent league {rolling_market}/player-game",
                        f"Recent {rolling_market} raw factor",
                        f"Recent {rolling_market} shrunk factor",
                    ]].copy()
                    projection_context = st.session_state.get("projections", pd.DataFrame())
                    trend_columns = [
                        "Opponent", "Archetype", "Defensive trend status",
                        f"Defensive trend {rolling_market} delta",
                        f"Defensive trend {rolling_market} label",
                    ]
                    if not projection_context.empty and set(trend_columns).issubset(projection_context.columns):
                        trend_view = projection_context[trend_columns].drop_duplicates(
                            ["Opponent", "Archetype"]
                        )
                        show = show.merge(
                            trend_view, on=["Opponent", "Archetype"], how="left",
                            validate="one_to_one"
                        )
                    else:
                        show["Defensive trend status"] = "NO PROJECTION CONTEXT"
                        show[f"Defensive trend {rolling_market} delta"] = float("nan")
                        show[f"Defensive trend {rolling_market} label"] = "NO DATA"
                    st.dataframe(show.round(3), use_container_width=True, hide_index=True)
            if rolling_meta.get("errors"):
                for error in rolling_meta.get("errors", [])[:5]:
                    st.caption(str(error))
        team_defense_meta = st.session_state.get("team_defense_meta", {}) or {}
        if team_defense_meta:
            st.subheader("Profil defensywny drużyn — PBP Stats")
            st.caption(
                str(team_defense_meta.get("time_scope", "CURRENT SEASON SNAPSHOT"))
                + " · dane opisowe, bez korekty projekcji i bez użycia w backteście."
            )
            td1, td2, td3 = st.columns(3)
            td1.metric("Drużyny", team_defense_meta.get("teams", 0))
            td2.metric("Profile rynek × drużyna", team_defense_meta.get("profile_rows", 0))
            td3.metric("Rynki pokryte", len(team_defense_meta.get("covered_markets", [])))
            team_profile = st.session_state.get("team_defense_profile", pd.DataFrame())
            if not team_profile.empty:
                with st.expander("Pełny profil obrony — wartości na mecz i względem ligi", expanded=True):
                    market_choice = st.selectbox(
                        "Rynek defensywny", options=sorted(team_profile["Market"].unique().tolist()),
                        key="team_defense_market_filter"
                    )
                    selected_profile = team_profile[team_profile["Market"] == market_choice].copy()
                    selected_profile["Odchylenie od ligi %"] = (
                        (selected_profile["Raw defense factor"] - 1.0) * 100.0
                    ).round(1)
                    st.dataframe(
                        selected_profile[[
                            "Opponent", "Allowed per game", "Pace-normalized allowed",
                            "League pace-normalized average", "Odchylenie od ligi %",
                            "Shrunk defense factor", "Defense rank", "League percentile",
                            "Defense label", "Games played", "Sample reliability", "Status"
                        ]].round(3).sort_values("Raw defense factor", ascending=False),
                        use_container_width=True, hide_index=True
                    )
            if team_defense_meta.get("errors"):
                for error in team_defense_meta.get("errors", [])[:5]:
                    st.caption(str(error))
        archetype_meta = st.session_state.get("archetype_defense_meta", {}) or {}
        if archetype_meta:
            a1, a2, a3 = st.columns(3)
            a1.metric("Role rozpoznane", archetype_meta.get("classified_players", 0))
            a2.metric("Profile archetypów", archetype_meta.get("profile_rows", 0))
            a3.metric("Próbki wystarczające", archetype_meta.get("covered_rows", 0))
            st.caption(
                "Archetypy: " + str(archetype_meta.get("status", "NO DATA"))
                + " · mapowanie graczy: " + str(archetype_meta.get("role_mapped_players", 0))
                + " · cutoff: " + str(archetype_meta.get("as_of_date_exclusive", "NOT SET"))
            )
            archetype_profile = st.session_state.get("archetype_defense_profile", pd.DataFrame())
            if not archetype_profile.empty:
                with st.expander("Defensywa według archetypu zawodnika", expanded=True):
                    st.dataframe(
                        archetype_profile.sort_values(["Opponent", "Archetype"], kind="stable").round(3),
                        use_container_width=True, hide_index=True
                    )
            if archetype_meta.get("errors"):
                for error in archetype_meta["errors"][:10]:
                    st.warning(str(error))
            st.info("Role są wyznaczane z wcześniejszych meczów. Statystyki defensywne to średnie na zawodnikomecz w dostępnej próbie, bez korekty projekcji.")
        defensive_opportunity_meta = st.session_state.get("defensive_opportunity_meta", {}) or {}
        if defensive_opportunity_meta:
            st.caption(
                "Defensive Opportunity Engine: " + str(defensive_opportunity_meta.get("status", "NO DATA"))
                + " · wiersze shadow: " + str(defensive_opportunity_meta.get("shadow_rows", 0))
                + " · średnia korekta: " + str(defensive_opportunity_meta.get("mean_adjustment_pct", 0.0)) + "%"
                + " · maks. korekta: " + str(defensive_opportunity_meta.get("max_abs_adjustment_pct", 0.0)) + "%"
                + " · cutoff: " + str(defensive_opportunity_meta.get("as_of_date_exclusive", "NOT SET"))
            )
            st.info("Role-adjusted shadow projection jest równoległą projekcją testową. Nie zmienia głównej projekcji ani shortlisty do czasu walidacji walk-forward.")
        matchup_meta = st.session_state.get("matchup_meta", {}) or {}
        matchup_disabled = matchup_meta.get("status") == "APPLIED"
        if st.button("ANALIZUJ MATCHUPY DEFENSYWNE", use_container_width=True,
                     disabled=matchup_disabled):
            team_matchups = []
            for game in st.session_state.get("games", []):
                away = canonical_team_abbr(game.get("away"))
                home = canonical_team_abbr(game.get("home"))
                if away and home:
                    team_matchups.extend([(away, home), (home, away)])
            roster_for_matchups = st.session_state.get("current_roster", pd.DataFrame())
            try:
                direct_fetch = getattr(source_module, "fetch_nba_season_matchups", None) or fetch_nba_season_matchups
                playtype_fetch = getattr(source_module, "fetch_nba_playtype_context", None) or fetch_nba_playtype_context
                with st.spinner("Pobieram bezpośrednie matchup-y i Synergy play-type defense..."):
                    from concurrent.futures import ThreadPoolExecutor
                    with ThreadPoolExecutor(max_workers=2) as matchup_pool:
                        direct_future = matchup_pool.submit(
                            direct_fetch, tuple(team_matchups),
                            season_for_date(game_date), max_workers=12, budget_seconds=10
                        )
                        playtype_future = matchup_pool.submit(
                            playtype_fetch, season_for_date(game_date),
                            max_workers=10, budget_seconds=10
                        )
                        direct_matchups = direct_future.result()
                        playtype_payload = playtype_future.result()
                    defender_summary, defender_details = summarize_player_defenders(
                        direct_matchups, roster_for_matchups,
                        min_matchup_minutes=8, min_partial_possessions=10, top_n=3
                    )
                    player_offense = playtype_payload.get("player_offense", pd.DataFrame())
                    team_defense_playtypes = playtype_payload.get("team_defense", pd.DataFrame())
                    matched_playtype, playtype_match_report = match_playtype_players_to_espn(
                        roster_for_matchups, player_offense
                    )
                    playtype_summary = summarize_playtype_matchups(
                        matched_playtype, team_defense_playtypes,
                        st.session_state.get("projections", pd.DataFrame()),
                        min_player_possessions=15, min_defense_possessions=30,
                        min_playtypes=3
                    )
                    enriched, enrichment_meta = apply_matchup_enrichment(
                        st.session_state.get("projections", pd.DataFrame()),
                        defender_summary, playtype_summary
                    )
                    direct_meta = {
                        "status": direct_matchups.attrs.get("status", "NO DATA"),
                        "requested_pairs": direct_matchups.attrs.get("requested_pairs", 0),
                        "received_pairs": direct_matchups.attrs.get("received_pairs", 0),
                        "rows": int(len(direct_matchups)),
                        "errors": direct_matchups.attrs.get("errors", []),
                    }
                    playtype_meta = playtype_payload.get("meta", {})
                    st.session_state["projections"] = enriched
                    st.session_state["matchup_details"] = defender_details
                    st.session_state["matchup_playtype_details"] = playtype_summary
                    st.session_state["matchup_meta"] = {
                        **enrichment_meta,
                        "status": enrichment_meta.get("status", "NO MATCHUP DATA"),
                        "direct": direct_meta,
                        "playtype": playtype_meta,
                        "playtype_players_matched": int(playtype_match_report.get("matched", 0)),
                        "player_playtype_rows": int(len(player_offense)),
                        "team_playtype_rows": int(len(team_defense_playtypes)),
                    }
                    st.rerun()
            except Exception as exc:
                st.session_state["matchup_meta"] = {
                    "status": "ERROR", "errors": [f"{type(exc).__name__}: {exc}"]
                }
        matchup_meta = st.session_state.get("matchup_meta", {}) or {}
        if matchup_meta:
            m1, m2, m3, m4 = st.columns(4)
            direct_meta = matchup_meta.get("direct", {})
            playtype_meta = matchup_meta.get("playtype", {})
            m1.metric("Matchup rows", direct_meta.get("rows", 0))
            m2.metric("Gracze z historycznym obrońcą", matchup_meta.get("defender_players", 0))
            m3.metric("Gracze z Synergy", matchup_meta.get("playtype_players_matched", 0))
            m4.metric("PTS z korektą PPP", matchup_meta.get("pts_adjusted", 0))
            st.caption(
                "Źródło direct matchup: " + str(direct_meta.get("status", "NO DATA"))
                + " · Synergy: " + str(playtype_meta.get("status", "NO DATA"))
                + " · dopasowanie graczy: " + str(matchup_meta.get("playtype_players_matched", 0))
            )
            if direct_meta.get("errors") or playtype_meta.get("errors") or matchup_meta.get("errors"):
                with st.expander("Błędy źródeł matchupowych"):
                    for error in (direct_meta.get("errors", []) + playtype_meta.get("errors", [])
                                  + matchup_meta.get("errors", []))[:20]:
                        st.write("• " + str(error))
            matchup_details = st.session_state.get("matchup_details", pd.DataFrame())
            if not matchup_details.empty:
                with st.expander("Bezpośrednie historyczne matchup-y obrońca–atakujący", expanded=True):
                    st.dataframe(
                        matchup_details[[
                            "PLAYER_ID", "Defender", "Defender team",
                            "Historical matchup minutes", "Historical matchup possessions",
                            "Historical matchup games", "Historical matchup FG%",
                            "Historical matchup 3P%", "Historical defender rank"
                        ]].round(2),
                        use_container_width=True, hide_index=True
                    )
            playtype_details = st.session_state.get("matchup_playtype_details", pd.DataFrame())
            if not playtype_details.empty:
                with st.expander("Synergy — obrona rywala według play-type"):
                    st.dataframe(
                        playtype_details[[
                            "Player ID", "Opponent", "Playtype coverage list",
                            "Playtype weighted opponent PPP", "Playtype weighted league PPP",
                            "Playtype matchup raw ratio", "Playtype matchup factor",
                            "Playtype player possessions", "Playtype defense possessions"
                        ]].round(3),
                        use_container_width=True, hide_index=True
                    )
            st.warning("Top defender oznacza obrońcę z największym historycznym czasem matchupowym, a nie potwierdzonego kryjącego na dzisiejszy mecz. Synergy wpływa wyłącznie na PTS, z korektą ograniczoną do ±2%; nie jest to skalibrowany efekt przyczynowy. Dane drop/switch nie są dostępne w tym feedzie.")
        st.divider()
        st.subheader("Ranking matchupów — shortlist 10 kandydatów")
        shortlist = build_candidate_shortlist(st.session_state["projections"], limit=10)
        if shortlist.empty:
            st.info("Brak kandydatów spełniających filtr dostępności i jakości danych.")
        else:
            shortlist_columns = ["Player", "Team", "Opponent", "Market", "Direction signal",
                                 "Projection", "Model reference line", "Minutes",
                                 "Minutes confidence", "Matchup factor", "Pace factor",
                                 "Tracking status", "Tracking sample games", "Tracking blend weight %",
                                 "Opportunity shadow status", "Opportunity shadow projection",
                                 "Opportunity shadow delta", "Opportunity sample alignment",
                                 "Opportunity rate per 36", "Actual stat rate per 36",
                                 "Opportunity conversion %",
                                 "Historical top defender", "Historical matchup minutes",
                                 "Historical matchup possessions", "Historical matchup FG%",
                                 "Playtype matchup factor", "Playtype matchup status",
                                 "Playtype coverage list", "Context score", "Candidate status",
                                 "Why selected"]
            st.dataframe(shortlist[shortlist_columns].round(3), use_container_width=True, hide_index=True)
            st.caption("Ranking wyłapuje korzystne/niekorzystne sygnały matchupowe i jakość minut. Kierunek OVER/UNDER to wyłącznie sygnał matchupowy — bez linii bukmachera nie ma edge ani rekomendacji zakładu.")
            bulk_editor = shortlist[["Player", "Team", "Opponent", "Market", "Projection",
                                     "Estimated SD", "Volatility status", "Minutes confidence",
                                     "Projection quality", "Eligible", "Availability status",
                                     "Direction signal"]].copy()
            # Matchup context is not a bet direction. Require the user to select OVER/UNDER.
            bulk_editor["Side"] = "WYBIERZ"
            bulk_editor["Bookmaker line"] = None
            bulk_editor["Odds"] = None
            candidate_editor_key = (
                f"bulk_candidate_lines_{game_date.isoformat()}_"
                f"{hash(tuple(tuple(str(value) for value in row) for row in bulk_editor.itertuples(index=False, name=None)))}"
            )
            edited_candidates = st.data_editor(
                bulk_editor,
                key=candidate_editor_key,
                use_container_width=True,
                hide_index=True,
                num_rows="fixed",
                disabled=["Player", "Team", "Opponent", "Market", "Projection",
                          "Estimated SD", "Volatility status", "Minutes confidence",
                          "Projection quality", "Eligible", "Availability status",
                          "Direction signal"],
                column_config={
                    "Side": st.column_config.SelectboxColumn("Strona", options=["WYBIERZ", "OVER", "UNDER"]),
                    "Bookmaker line": st.column_config.NumberColumn("Linia bukmachera", min_value=0.0, step=0.5, format="%.1f"),
                    "Odds": st.column_config.NumberColumn("Kurs dziesiętny", min_value=1.01, step=0.01, format="%.2f"),
                },
            )
            line_confirmation = st.checkbox(
                "Potwierdzam, że wpisane linie i kursy są aktualne i przepisane z wybranego bukmachera.",
                key="confirm_bulk_bookmaker_lines"
            )
            current_line_signature = line_input_signature(
                edited_candidates, game_date.isoformat(),
                inj_meta.get("status", "NO DATA"), line_confirmation
            )
            stored_line_signature = st.session_state.get("bulk_edge_signature")
            if ("bulk_edge_results" in st.session_state
                    and stored_line_signature != current_line_signature):
                st.session_state.pop("bulk_edge_results", None)
                st.session_state.pop("bulk_pick_results", None)
                st.session_state.pop("bulk_edge_signature", None)
                st.info("Wykryto zmianę linii, kursu, strony, kolejki lub potwierdzenia. Poprzednie porównanie zostało unieważnione — uruchom je ponownie.")
            if st.button("PORÓWNAJ WSZYSTKIE WPROWADZONE LINIE", use_container_width=True):
                valid_rows = edited_candidates[edited_candidates["Side"].isin(["OVER", "UNDER"])]
                if valid_rows.empty:
                    st.session_state.pop("bulk_edge_results", None)
                    st.session_state.pop("bulk_pick_results", None)
                    st.session_state.pop("bulk_edge_signature", None)
                    st.warning("Wybierz OVER/UNDER dla co najmniej jednego kandydata. Niekompletne wiersze zostaną pokazane jako INVALID zamiast zniknąć.")
                else:
                    bulk_input = pd.DataFrame([{
                        "Player": row["Player"], "Team": row["Team"], "Opponent": row["Opponent"],
                        "Market": row["Market"], "Side": row["Side"],
                        "Line": row["Bookmaker line"], "Odds": row["Odds"],
                        "Projection": row["Projection"], "StdDev": row["Estimated SD"],
                        "Volatility status": row["Volatility status"],
                        "Minutes confidence": row["Minutes confidence"],
                        "Projection quality": row["Projection quality"],
                        "Eligible": bool(row["Eligible"]),
                        "Availability status": row["Availability status"],
                        "Injury verification": inj_meta.get("status", "NO DATA"),
                        "Data status": ("VERIFIED — USER CONFIRMED CURRENT BOOKMAKER LINE"
                                        if line_confirmation else "UNVERIFIED — MANUAL LINE NOT CONFIRMED"),
                    } for _, row in valid_rows.iterrows()])
                    try:
                        bulk_results = calculate_edges(bulk_input)
                        st.session_state["bulk_edge_results"] = bulk_results
                        st.session_state["bulk_edge_signature"] = current_line_signature
                    except Exception as exc:
                        st.session_state.pop("bulk_edge_results", None)
                        st.session_state.pop("bulk_pick_results", None)
                        st.session_state.pop("bulk_edge_signature", None)
                        st.error("Błąd porównania linii: " + str(exc))
            bulk_results = st.session_state.get("bulk_edge_results", pd.DataFrame())
            if not bulk_results.empty:
                st.markdown("**Porównanie wprowadzonych linii i kursów**")
                classified_results = classify_pick_candidates(bulk_results)
                st.session_state["bulk_pick_results"] = classified_results
                st.dataframe(
                    classified_results[["Player", "Team", "Opponent", "Market", "Side", "Line",
                                        "Odds", "Projection", "Model probability", "Fair odds",
                                        "Edge (pp)", "EV / 1u", "Push probability",
                                        "Calculation status", "Pick decision", "Pick blockers",
                                        "Probability status"]].round(3),
                    use_container_width=True, hide_index=True
                )
                st.caption("PICK CANDIDATE oznacza wyłącznie kandydata do ręcznego przeglądu. Brak choć jednego potwierdzonego warunku blokuje typ; dodatnie EV z niekalibrowanego rozkładu nie jest przewagą.")
                st.download_button(
                    "POBIERZ PORÓWNANIE LINII CSV",
                    data=bulk_results.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"nba_edge_line_comparison_{game_date.isoformat()}.csv",
                    mime="text/csv", use_container_width=True, key="download_bulk_edges_csv"
                )
                st.warning("Wyniki są eksperymentalne, dopóki zmienność nie zostanie skalibrowana na rzeczywistych danych OOS. Nie traktuj dodatniego EV jako potwierdzonej przewagi.")
        st.divider()
        st.subheader("Kalkulator linii i kursu — Player Props")
        st.caption("Wpisz rzeczywistą linię i kurs z bukmachera. Silnik nie pobiera ich automatycznie. Wynik jest wstępny, ponieważ zmienność nie przeszła jeszcze walidacji out-of-sample.")
        player_options = edge_pool[["Player", "Team", "Opponent"]].drop_duplicates()
        player_options["Choice"] = player_options.apply(
            lambda x: f'{x["Player"]} ({x["Team"]}) vs {x["Opponent"]}', axis=1
        )
        choice_map = dict(zip(player_options["Choice"], player_options["Player"]))
        with st.form("edge_calculator_form"):
            selected_choice = st.selectbox("Zawodnik", list(choice_map))
            selected_player = choice_map[selected_choice]
            player_markets = edge_pool[edge_pool["Player"] == selected_player]
            market_options = sorted(player_markets["Market"].dropna().unique().tolist())
            selected_market = st.selectbox("Rynek", market_options)
            projection_row = player_markets[player_markets["Market"] == selected_market].iloc[0]
            side = st.selectbox("Strona", ["OVER", "UNDER"])
            default_line = projection_row.get("Fair line")
            default_line = float(default_line) if pd.notna(default_line) else round(float(projection_row["Projection"]) * 2) / 2
            bookmaker_line = st.number_input("Linia bukmachera", value=default_line, step=0.5)
            bookmaker_odds = st.number_input("Kurs dziesiętny", min_value=1.01, value=1.90, step=0.01)
            submitted_edge = st.form_submit_button("OBLICZ PRAWDOPODOBIEŃSTWO I EV", use_container_width=True)
        if submitted_edge:
            sd_value = pd.to_numeric(pd.Series([projection_row.get("Estimated SD")]), errors="coerce").iloc[0]
            if pd.isna(sd_value) or float(sd_value) <= 0:
                st.warning("Brak wiarygodnej zmienności dla tego rynku. Nie wyliczam prawdopodobieństwa ani EV.")
            else:
                edge_input = pd.DataFrame([{
                    "Player": projection_row["Player"], "Team": projection_row["Team"],
                    "Opponent": projection_row["Opponent"], "Market": selected_market,
                    "Side": side, "Line": bookmaker_line, "Odds": bookmaker_odds,
                    "Projection": float(projection_row["Projection"]), "StdDev": float(sd_value),
                    "Volatility status": projection_row.get("Volatility status", "NOT CALIBRATED"),
                    "Data status": projection_row.get("Data status", "NO DATA"),
                }])
                try:
                    edge_result = calculate_edges(edge_input).iloc[0]
                    win_key = "Over win probability" if side == "OVER" else "Under win probability"
                    e1, e2, e3, e4 = st.columns(4)
                    e1.metric("Szansa wygranej modelu", f'{edge_result[win_key] * 100:.1f}%')
                    e2.metric("Kurs fair", f'{edge_result["Fair odds"]:.2f}')
                    e3.metric("EV / 1 jednostkę", f'{edge_result["EV / 1u"] * 100:.1f}%')
                    e4.metric("Push", f'{edge_result["Push probability"] * 100:.1f}%')
                    st.write(f'**Edge vs surowe implied odds:** {edge_result["Edge (pp)"]:+.1f} pp')
                    st.caption("Rozkład: " + str(edge_result["Distribution"]) + " · status: " + str(edge_result["Probability status"]))
                    st.caption("EV uwzględnia zwrot przy pushu. Edge jest porównany z surowym prawdopodobieństwem implied i nie usuwa marży bukmachera.")
                    st.warning("To nie jest zatwierdzony typ. Dopóki SD nie zostanie skalibrowane na rzeczywistych danych historycznych, prawdopodobieństwo i EV są eksperymentalne.")
                except Exception as exc:
                    st.error("Nie udało się policzyć wartości: " + str(exc))

st.divider()
st.subheader("Walidacja historyczna — Walk-forward Backtest")
st.caption("Test odtwarza chronologicznie ten sam rdzeń co projekcja live: model minut, tempo produkcji na minutę i dekompozycję rzutów PTS/3PM/FGA. Każda prognoza używa wyłącznie wcześniejszych meczów. Nowość: każda projekcja jest porównywana z prostym baseline sezonowym i L10, aby sprawdzić, czy złożony model rzeczywiście dodaje wartość. Historyczny matchup, status kontuzji i tracking nie są rekonstruowane. Kalibracja SD używa wyłącznie wcześniejszych błędów OOS; nie oznacza jeszcze kalibracji prawdopodobieństw OVER/UNDER.")
roster_for_backtest = st.session_state.get("current_roster", pd.DataFrame())
if roster_for_backtest is None or roster_for_backtest.empty:
    st.info("Najpierw wygeneruj projekcje dla kolejki, aby przygotować roster do pobrania logów historycznych.")
else:
    if st.button("URUCHOM WALK-FORWARD BACKTEST", use_container_width=True):
        records = tuple(
            (str(row["PLAYER_ID"]), str(row["PLAYER_NAME"]), str(row["TEAM_ABBREVIATION"]))
            for _, row in roster_for_backtest.drop_duplicates("PLAYER_ID").iterrows()
            if str(row.get("PLAYER_ID", "")).strip()
        )
        with st.spinner(f"Pobieram historyczne logi ESPN dla {len(records)} zawodników i wykonuję backtest..."):
            try:
                logs, fetch_meta = fetch_espn_rotation_game_logs(
                    records, season_for_date(game_date), max_workers=24, budget_seconds=45
                )
                forecasts, metrics = walk_forward_backtest(
                    logs, min_history=5, window=10, min_calibration_n=20
                )
                probability_scenarios, probability_metrics = evaluate_probability_reliability(
                    forecasts, min_forecasts=100, bins=10
                )
                updated_projections, volatility_meta = apply_empirical_volatility(
                    st.session_state.get("projections", pd.DataFrame()),
                    logs, as_of_date=game_date, min_games=8, window=20
                )
                st.session_state["projections"] = updated_projections
                st.session_state["backtest_forecasts"] = forecasts
                st.session_state["backtest_metrics"] = metrics
                st.session_state["backtest_probability_scenarios"] = probability_scenarios
                st.session_state["backtest_probability_metrics"] = probability_metrics
                st.session_state.pop("historical_line_detail", None)
                st.session_state.pop("historical_line_metrics", None)
                st.session_state.pop("historical_line_signature", None)
                st.session_state["backtest_meta"] = {
                    **fetch_meta, "game_rows": int(len(logs)),
                    "players_with_logs": int(logs["PLAYER_ID"].nunique()) if not logs.empty else 0,
                    "forecast_rows": int(len(forecasts)),
                    "markets": sorted(forecasts["Market"].unique().tolist()) if not forecasts.empty else [],
                    "volatility_updated": volatility_meta.get("updated", 0),
                    "volatility_players": volatility_meta.get("players", 0),
                    "volatility_status": volatility_meta.get("status", "NO DATA"),
                }
                st.rerun()
            except Exception as exc:
                st.session_state["backtest_forecasts"] = pd.DataFrame()
                st.session_state["backtest_metrics"] = pd.DataFrame()
                st.session_state["backtest_probability_scenarios"] = pd.DataFrame()
                st.session_state["backtest_probability_metrics"] = pd.DataFrame()
                st.session_state["backtest_meta"] = {"status": "ERROR", "errors": [f"{type(exc).__name__}: {exc}"]}
    backtest_meta = st.session_state.get("backtest_meta", {})
    if backtest_meta:
        b1, b2, b3, b4 = st.columns(4)
        b1.metric("Zawodnicy z logami", backtest_meta.get("players_with_logs", 0))
        b2.metric("Mecze zawodników", backtest_meta.get("game_rows", 0))
        b3.metric("Prognozy OOS", backtest_meta.get("forecast_rows", 0))
        b4.metric("Status źródła", backtest_meta.get("status", "NO DATA"))
        st.caption(
            f"Empiryczne SD podmienione w projekcjach: {backtest_meta.get('volatility_updated', 0)} rynków / "
            f"{backtest_meta.get('volatility_players', 0)} zawodników · {backtest_meta.get('volatility_status', 'NO DATA')}. "
            "To historyczna zmienność z logów, nie kalibracja OOS modelu kontekstowego."
        )
        if backtest_meta.get("timed_out"):
            st.warning(f"Timeouty pobierania: {backtest_meta['timed_out']} / {backtest_meta.get('requested', 0)}.")
        if backtest_meta.get("errors"):
            with st.expander("Błędy pobierania logów"):
                for error in backtest_meta["errors"][:20]:
                    st.write("• " + str(error))
    backtest_metrics_frame = st.session_state.get("backtest_metrics", pd.DataFrame())
    if not backtest_metrics_frame.empty:
        st.markdown("**Wyniki poza próbą treningową (OOS)**")
        st.dataframe(backtest_metrics_frame.round(3), use_container_width=True, hide_index=True)
        st.caption("MAE modelu zestawiamy z MAE prostego baseline sezonowego i L10. Dodatnia poprawa oznacza mniejszy błąd niż baseline; ujemna oznacza, że prostsza metoda była lepsza. 80% / 90% coverage to empiryczny odsetek wyników w przedziale prognozy. Metryki oceniają player-only replay rdzenia live; nie walidują historycznych korekt matchupowych, kontuzji ani trackingu i nie są skutecznością kuponów. Sama kalibracja SD nie kalibruje jeszcze rozkładu prawdopodobieństwa zakładu.")
        probability_metrics_frame = st.session_state.get("backtest_probability_metrics", pd.DataFrame())
        if not probability_metrics_frame.empty:
            st.markdown("**Diagnostyka prawdopodobieństw — scenariusze syntetycznych linii**")
            st.dataframe(probability_metrics_frame.round(3), use_container_width=True, hide_index=True)
            st.caption("Brier, log loss i ECE oceniają kształt rozkładu na progach wyznaczonych z projekcji i SD, bez użycia wyniku meczu do wyboru linii. To diagnostyka OOS, a NIE kalibracja na historycznych liniach Betclic ani podstawa do zatwierdzenia typu.")
        st.markdown("**Walidacja na rzeczywistych historycznych liniach bukmacherskich + test kalibracji OOS**")
        st.caption("CSV musi zawierać PLAYER_ID, EVENT_ID, GAME_START_UTC, CAPTURED_AT_UTC, Market, Line, OverOdds, UnderOdds i Bookmaker. CAPTURED_AT_UTC musi być wcześniejszy niż rozpoczęcie meczu. Przy wielu snapshotach silnik wybiera ostatni kurs przedmeczowy dla danego bukmachera i rynku. Dodatkowo wykonuje chronologiczny podział 60/40: Platt jest dopasowywany wyłącznie na wcześniejszych datach, a wynik oceniany na późniejszym holdoucie. Wymagane minimum: 200 obserwacji treningowych na co najmniej 20 datach i 100 holdout na co najmniej 10 późniejszych datach na rynek/bukmachera. Wynik pozostaje badawczy i nie odblokowuje typów.")
        historical_template_columns = [
            "PLAYER_ID", "EVENT_ID", "GAME_START_UTC", "CAPTURED_AT_UTC",
            "Market", "Line", "OverOdds", "UnderOdds", "Bookmaker",
        ]
        st.download_button(
            "POBIERZ PUSTY SZABLON ARCHIWUM LINII CSV",
            data=pd.DataFrame(columns=historical_template_columns).to_csv(index=False).encode("utf-8-sig"),
            file_name="nba_edge_historical_bookmaker_lines_template.csv",
            mime="text/csv", use_container_width=True,
            key="download_historical_lines_template",
        )
        historical_lines_file = st.file_uploader(
            "Importuj archiwum linii przedmeczowych CSV",
            type=["csv"], key="historical_bookmaker_lines_csv"
        )
        if historical_lines_file is not None:
            try:
                historical_bytes = historical_lines_file.getvalue()
                historical_signature = hashlib.sha256(historical_bytes).hexdigest()
                if st.session_state.get("historical_line_signature") != historical_signature:
                    historical_input = pd.read_csv(BytesIO(historical_bytes))
                    detail, historical_metrics, historical_meta = evaluate_historical_line_reliability(
                        st.session_state.get("backtest_forecasts", pd.DataFrame()),
                        historical_input, min_forecasts=100, bins=10
                    )
                    st.session_state["historical_line_detail"] = detail
                    st.session_state["historical_line_metrics"] = historical_metrics
                    st.session_state["historical_line_meta"] = historical_meta
                    st.session_state["historical_line_signature"] = historical_signature
                historical_meta = st.session_state.get("historical_line_meta", {})
                st.write("**Import:** " + str(historical_meta.get("status", "NO DATA"))
                         + " · wiersze poprawne: " + str(historical_meta.get("valid_rows", 0))
                         + " · odrzucone: " + str(historical_meta.get("rejected_rows", 0))
                         + " · dopasowane prognozy: " + str(historical_meta.get("matched", 0)))
                historical_metrics = st.session_state.get("historical_line_metrics", pd.DataFrame())
                if not historical_metrics.empty:
                    st.dataframe(historical_metrics.round(3), use_container_width=True, hide_index=True)
                    st.caption("To walidacja na rzeczywistych historycznych liniach i kursach. Chronologiczny holdout jest liczony osobno po dacie; mimo poprawy wynik pozostaje badawczy, nie odblokowuje typów i wymaga potwierdzenia na kolejnych okresach. Wiele snapshotów tego samego rynku nie jest liczone jako niezależne obserwacje.")
                historical_detail = st.session_state.get("historical_line_detail", pd.DataFrame())
                if not historical_detail.empty:
                    st.download_button(
                        "POBIERZ DOPASOWANE LINIE I WYNIKI CSV",
                        data=historical_detail.to_csv(index=False).encode("utf-8-sig"),
                        file_name="nba_edge_historical_line_validation.csv",
                        mime="text/csv", use_container_width=True, key="download_historical_line_validation"
                    )
            except Exception as exc:
                st.session_state.pop("historical_line_detail", None)
                st.session_state.pop("historical_line_metrics", None)
                st.session_state.pop("historical_line_signature", None)
                st.error("Błąd importu archiwum linii: " + str(exc))
        with st.expander("Szczegóły prognoz historycznych"):
            st.dataframe(
                st.session_state["backtest_forecasts"].sort_values("GAME_DATE", ascending=False).head(300),
                use_container_width=True, hide_index=True
            )
            st.download_button(
                "POBIERZ PEŁNY BACKTEST CSV",
                data=st.session_state["backtest_forecasts"].to_csv(index=False).encode("utf-8-sig"),
                file_name=f"nba_edge_walk_forward_{game_date.isoformat()}.csv",
                mime="text/csv", use_container_width=True, key="download_backtest_csv"
            )
    elif backtest_meta:
        st.warning("Brak wystarczających danych do backtestu. Sprawdź dostępność ESPN i liczbę pobranych meczów.")

st.caption("Dane ESPN są pobierane osobno dla drużyn i zawodników. Brak danych nie jest zastępowany szacunkami. Projekcje nie są jeszcze skalibrowanymi prawdopodobieństwami.")



