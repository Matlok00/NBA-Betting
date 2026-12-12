from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import requests

import engine.sources as source_module
from engine.projections import build_player_projections

# Resolve adapters dynamically: an older Streamlit module snapshot must not crash app import.
fetch_espn_slate = getattr(source_module, "fetch_espn_slate", None)
fetch_espn_player_baselines = getattr(source_module, "fetch_espn_player_baselines", None)
season_for_date = getattr(source_module, "season_for_date", None)

# ESPN team IDs are stable. This local map also repairs older cached slate adapters
# that return team abbreviations but omit away_id/home_id.
ESPN_TEAM_IDS = {
    "ATL":"1","BOS":"2","BKN":"17","CHA":"30","CHI":"4","CLE":"5",
    "DAL":"6","DEN":"7","DET":"8","GSW":"9","HOU":"10","IND":"11",
    "LAC":"12","LAL":"13","MEM":"29","MIA":"14","MIL":"15","MIN":"16",
    "NOP":"3","NYK":"18","OKC":"25","ORL":"19","PHI":"20","PHX":"21",
    "POR":"22","SAC":"23","SAS":"24","TOR":"28","UTA":"26","WAS":"27"
}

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
        game["away_id"] = resolve_team_id(game, "away")
        game["home_id"] = resolve_team_id(game, "home")
        fixed.append(game)
    return fixed



# Local fallback: keep the app independent of a stale cached engine.sources module.
if fetch_espn_player_baselines is None:
    @st.cache_data(ttl=1800, show_spinner=False)
    def fetch_espn_player_baselines(team_ids, season_year):
        rows, errors = [], []
        headers = {"User-Agent": "Mozilla/5.0 NBA-EDGE-ENGINE"}
        def get_json(url, params=None):
            response = requests.get(url, params=params, headers=headers, timeout=20)
            response.raise_for_status()
            return response.json()
        aliases = {
            "pts":"PTS","points":"PTS","reb":"REB","rebounds":"REB",
            "ast":"AST","assists":"AST","min":"MIN","minutes":"MIN",
            "gp":"GP","gamesplayed":"GP","fgm":"FGM","fga":"FGA",
            "fg3m":"FG3M","fg3a":"FG3A","ftm":"FTM","fta":"FTA"
        }
        def extract(payload):
            values = {}
            def walk(node):
                if isinstance(node, dict):
                    name = node.get("name") or node.get("abbreviation")
                    raw = node.get("value")
                    if name is not None and raw is not None:
                        try: values[str(name).lower().replace(" ","")] = float(raw)
                        except (TypeError,ValueError): pass
                    for child in node.values(): walk(child)
                elif isinstance(node,list):
                    for child in node: walk(child)
            walk(payload)
            return {aliases[k]:v for k,v in values.items() if k in aliases}
        for team_id in dict.fromkeys(str(x) for x in team_ids if x):
            try:
                roster=get_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/roster")
                team_abbr=(roster.get("team") or {}).get("abbreviation","")
                athletes=[]
                def collect(node):
                    if isinstance(node,dict):
                        if node.get("id") and (node.get("fullName") or node.get("displayName")): athletes.append(node)
                        for child in node.values(): collect(child)
                    elif isinstance(node,list):
                        for child in node: collect(child)
                collect(roster)
                seen=set()
                for athlete in athletes:
                    pid=str(athlete.get("id"))
                    if pid in seen: continue
                    seen.add(pid)
                    try:
                        payload=get_json(f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{pid}/stats",{"season":season_year})
                        stats=extract(payload)
                        if not any(k in stats for k in ("PTS","REB","AST")): continue
                        rows.append({"PLAYER_ID":pid,"PLAYER_NAME":athlete.get("fullName") or athlete.get("displayName") or "Unknown","TEAM_ABBREVIATION":team_abbr,"GP":stats.get("GP",0),**stats})
                    except Exception as exc: errors.append(f"{athlete.get('fullName',pid)}: {exc}")
            except Exception as exc: errors.append(f"Team {team_id}: {exc}")
        frame=pd.DataFrame(rows)
        for col in ["MIN","PTS","REB","AST","FGM","FGA","FG3M","FG3A","FTM","FTA"]:
            if col not in frame: frame[col]=pd.NA
        return frame,errors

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

st.markdown('<div class="hero"><div class="eyebrow">PLAYER PROPS • MATCHUP PROJECTIONS</div><div class="hero-title">🏀 NBA EDGE ENGINE</div><div class="hero-sub">Skan kolejki • statystyki ESPN • projekcje modelu</div></div>', unsafe_allow_html=True)
st.caption("Build 2.1 • ESPN-first • import-safe")
if fetch_espn_slate is None or season_for_date is None:
    st.error("Moduł źródeł jest nieaktualny lub niekompletny. Wykryte funkcje: " + ", ".join(k for k,v in [("fetch_espn_slate",fetch_espn_slate),("season_for_date",season_for_date)] if v is not None))
    st.stop()
game_date=st.date_input("Data kolejki", value=datetime.now(ZoneInfo("Europe/Warsaw")).date())

if "games" not in st.session_state: st.session_state.games=[]
if "projections" not in st.session_state: st.session_state.projections=pd.DataFrame()
if "generation_attempted" not in st.session_state: st.session_state.generation_attempted=False

if st.button("⚡ SKANUJ CAŁĄ KOLEJKĘ",use_container_width=True):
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
        st.session_state.generation_attempted=True
        st.session_state.projections=pd.DataFrame()
        team_ids=[]
        for game in games:
            team_ids.extend([game.get("away_id"),game.get("home_id")])
        team_ids=list(dict.fromkeys(str(x) for x in team_ids if x))
        st.session_state.team_id_count=len(team_ids)
        st.session_state.team_ids_debug=team_ids
        st.session_state.unresolved_teams=[f"{g.get('away','?')} / {g.get('home','?')}" for g in games if not g.get("away_id") or not g.get("home_id")]
        season_year=season_for_date(game_date).split("-")[0]
        if not team_ids:
            st.session_state.source_errors=["Nie udało się rozpoznać identyfikatorów ESPN dla wszystkich drużyn. Nierozpoznane mecze: "+", ".join(st.session_state.get("unresolved_teams",[]))]
            st.session_state.player_count=0
        else:
            with st.spinner(f"Pobieram składy i statystyki ESPN dla {len(team_ids)} drużyn. To może potrwać..."):
                try:
                    players,errors=fetch_espn_player_baselines(team_ids,season_year)
                    st.session_state.player_count=len(players)
                    st.session_state.player_columns=list(players.columns) if hasattr(players,"columns") else []
                    opponents={}
                    for game in games:
                        if game.get("away") and game.get("home"):
                            opponents[game["away"]]=game["home"]
                            opponents[game["home"]]=game["away"]
                    if players is None or players.empty:
                        errors=list(errors or [])
                        errors.insert(0,"ESPN nie zwrócił żadnych statystyk zawodników. Sprawdź format odpowiedzi ESPN lub pobieranie rosterów.")
                        st.session_state.source_errors=errors
                    else:
                        result=build_player_projections(players,pd.DataFrame(),pd.DataFrame(),opponents,pd.DataFrame())
                        st.session_state.projections=result
                        st.session_state.source_errors=list(errors or [])
                        if result.empty:
                            st.session_state.source_errors.insert(0,"Pobrano zawodników, ale model nie utworzył projekcji. Najczęstsza przyczyna: brak MIN (średniej minut) lub brak rozpoznanych statystyk.")
                except Exception as exc:
                    st.session_state.projections=pd.DataFrame()
                    st.session_state.source_errors=[f"Błąd generowania: {type(exc).__name__}: {exc}"]
                    st.session_state.player_count=0

projections=st.session_state.projections
if not projections.empty:
    st.success(f"Utworzono {len(projections)} projekcji dla {st.session_state.player_count} zawodników.")
    st.warning("Wersja ESPN-first: projekcje bazowe. Ostatnie 10 meczów, matchup defensywny i wpływ absencji nie są jeszcze uwzględnione, jeśli źródło ich nie dostarczyło.")
    for market in ["PTS","REB","AST","3PM"]:
        subset=projections[projections["Market"]==market].sort_values("Projection",ascending=False).head(8)
        if subset.empty: continue
        st.subheader(market+" • kandydaci")
        for _,p in subset.iterrows():
            st.markdown(f"**{p['Player']} ({p['Team']}) vs {p['Opponent']}**")
            a,b,c=st.columns(3)
            a.metric("Projekcja",round(float(p["Projection"]),1))
            b.metric("Minuty",p["Projected minutes"])
            c.metric("Średnia sezonowa",p["Season avg"] if pd.notna(p["Season avg"]) else "NO DATA")
            with st.expander("Szczegóły modelu"):
                st.dataframe(pd.DataFrame([p]),use_container_width=True,hide_index=True)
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

st.caption("Dane ESPN są pobierane osobno dla drużyn i zawodników. Brak danych nie jest zastępowany szacunkami. Projekcje nie są jeszcze skalibrowanymi prawdopodobieństwami.")
