from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

import engine.sources as source_module
from engine.projections import build_player_projections

# Resolve adapters dynamically: an older Streamlit module snapshot must not crash app import.
fetch_espn_slate = getattr(source_module, "fetch_espn_slate", None)
fetch_espn_player_baselines = getattr(source_module, "fetch_espn_player_baselines", None)
season_for_date = getattr(source_module, "season_for_date", None)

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
if fetch_espn_slate is None or fetch_espn_player_baselines is None or season_for_date is None:
    st.error("Moduł źródeł jest nieaktualny lub niekompletny. Wykryte funkcje: " + ", ".join(k for k,v in [("fetch_espn_slate",fetch_espn_slate),("fetch_espn_player_baselines",fetch_espn_player_baselines),("season_for_date",season_for_date)] if v is not None))
    st.stop()
game_date=st.date_input("Data kolejki", value=datetime.now(ZoneInfo("Europe/Warsaw")).date())

if "games" not in st.session_state: st.session_state.games=[]
if "projections" not in st.session_state: st.session_state.projections=pd.DataFrame()

if st.button("⚡ SKANUJ CAŁĄ KOLEJKĘ",use_container_width=True):
    try:
        st.session_state.games=fetch_espn_slate(game_date.strftime("%Y%m%d"))
        st.session_state.projections=pd.DataFrame()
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
        team_ids=[]
        for game in games:
            team_ids.extend([game.get("away_id"),game.get("home_id")])
        team_ids=[x for x in team_ids if x]
        season_year=season_for_date(game_date).split("-")[0]
        with st.spinner("Pobieram składy i statystyki ESPN kolejno dla drużyn i zawodników..."):
            try:
                players,errors=fetch_espn_player_baselines(team_ids,season_year)
                opponents={}
                for game in games:
                    if game.get("away") and game.get("home"):
                        opponents[game["away"]]=game["home"]
                        opponents[game["home"]]=game["away"]
                st.session_state.projections=build_player_projections(players,pd.DataFrame(),pd.DataFrame(),opponents,pd.DataFrame())
                st.session_state.source_errors=errors
                st.session_state.player_count=len(players)
            except Exception as exc:
                st.session_state.projections=pd.DataFrame()
                st.session_state.source_errors=[str(exc)]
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
elif st.session_state.get("source_errors"):
    st.error("Nie udało się utworzyć projekcji na podstawie zwróconych danych.")
    with st.expander("Diagnostyka źródeł"):
        for error in st.session_state.source_errors[:30]: st.write("• "+str(error))
elif games:
    st.info("Terminarz jest gotowy. Kliknij „Generuj projekcje”, aby pobrać dane zawodników.")
else:
    st.info("Kliknij „Skanuj całą kolejkę”, aby pobrać mecze na wybrany dzień.")

st.caption("Dane ESPN są pobierane osobno dla drużyn i zawodników. Brak danych nie jest zastępowany szacunkami. Projekcje nie są jeszcze skalibrowanymi prawdopodobieństwami.")
