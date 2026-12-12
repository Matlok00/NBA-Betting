from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

from engine.sources import (
    fetch_espn_slate, fetch_nba_scoreboard, fetch_nba_player_stats,
    fetch_nba_team_stats, fetch_official_injury_report, season_for_date
)
import engine.sources as source_module
from engine.validation import compare_schedules, validate_observations, quality_summary

# Optional projection feeds are resolved dynamically so an older deployed
# sources.py cannot prevent the entire Streamlit app from starting.
fetch_nba_player_recent_stats = getattr(source_module, "fetch_nba_player_recent_stats", None)
fetch_nba_team_opponent_stats = getattr(source_module, "fetch_nba_team_opponent_stats", None)

st.set_page_config(page_title="NBA EDGE ENGINE", page_icon="🏀", layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500&family=Manrope:wght@400;500;600;700;800&display=swap');
html,body,[class*="css"]{font-family:Manrope,sans-serif}
.stApp{background:radial-gradient(circle at 15% 0%,#152944 0,#0b1422 38%,#070c14 100%);color:#eaf1fa}
.block-container{max-width:1500px;padding-top:1.2rem;padding-bottom:3rem}
[data-testid="stSidebar"]{background:#0b1524;border-right:1px solid #263b55}
[data-testid="stMetric"]{background:linear-gradient(145deg,#172941,#101b2c);border:1px solid #2a405b;padding:15px;border-radius:14px}
[data-testid="stMetricLabel"]{color:#9db1c8!important}
[data-testid="stMetricValue"]{color:#f3f7ff!important}
.hero{background:linear-gradient(115deg,rgba(26,52,80,.97),rgba(14,27,45,.97));border:1px solid #304a69;border-radius:20px;padding:24px 28px;margin-bottom:18px}
.eyebrow{font-family:'DM Mono',monospace;color:#69e0bd;letter-spacing:.14em;font-size:10px}
.hero-title{font-size:32px;font-weight:800;letter-spacing:-.06em;color:#f4f8ff;margin-top:5px}
.hero-sub{font-size:13px;color:#a8bbd0;margin-top:5px}
.panel{background:#101d2e;border:1px solid #2a405a;border-radius:15px;padding:16px}
.smallcap{font-family:'DM Mono',monospace;color:#91a9c4;font-size:10px;letter-spacing:.13em;text-transform:uppercase}
.stButton>button{background:linear-gradient(90deg,#187a6b,#176a7d);border:1px solid #3c8c8a;color:white;font-weight:800;border-radius:10px;min-height:44px}
.stButton>button:hover{border-color:#6ce4c1;color:white}
div[data-testid="stDataFrame"]{border:1px solid #2a405a;border-radius:12px;overflow:hidden}
hr{border-color:#263b55}
</style>
""", unsafe_allow_html=True)

def hero(kicker, title, sub):
    st.markdown(f'<div class="hero"><div class="eyebrow">{kicker}</div><div class="hero-title">{title}</div><div class="hero-sub">{sub}</div></div>', unsafe_allow_html=True)

def stamp():
    return datetime.now(ZoneInfo("Europe/Warsaw")).strftime("%Y-%m-%d %H:%M:%S %Z")

pages = ["Dashboard", "Full Slate Scan", "Multi-Source Validation", "Player & Team Data", "Betting Edge", "Backtesting", "Data Quality"]

with st.sidebar:
    st.markdown('<div class="eyebrow">ANALYTICS CONTROL ROOM</div>', unsafe_allow_html=True)
    st.markdown("## 🏀 NBA EDGE ENGINE")
    st.divider()
    st.caption("Balanced • Minutes first • Source-aware")
    st.caption("Build 1.4 — NBA Stats retry60 verification")
    st.caption("Adapter źródła NBA: " + str(getattr(source_module, "NBA_STATS_ADAPTER_VERSION", "BRAK — stary moduł sources.py")))
    st.caption("Źródła: retry60-v1")

st.markdown("### NAWIGACJA")
page = st.selectbox("Wybierz sekcję aplikacji", pages, index=0, label_visibility="collapsed")

if "scan" not in st.session_state:
    st.session_state.scan = {}
if "edge_df" not in st.session_state:
    st.session_state.edge_df = pd.DataFrame()
if "projections" not in st.session_state:
    st.session_state.projections = pd.DataFrame()

if page == "Dashboard":
    hero("NBA PLAYER PROPS • MULTI-SOURCE ANALYTICS", "NBA EDGE ENGINE", "Automatyczny skan kolejki z kontrolą źródeł, konfliktów i jakości danych.")
    c1,c2,c3 = st.columns(3)
    c1.metric("Źródła weryfikacji", "2+")
    c2.metric("Zasada modelu", "No blind trust")
    c3.metric("Strategia", "BALANCED")
    st.markdown("### Zasada działania")
    st.markdown("""
    <div class="panel">
    <b>Jedna informacja — kilka źródeł.</b><br/>
    <span style="color:#a8bbd0">Aplikacja zapisuje źródło, czas pobrania, wartość i status. Gdy źródła są sprzeczne, nie uśrednia faktów i nie zatwierdza automatycznie rekomendacji zależnej od tej informacji.</span>
    </div>""", unsafe_allow_html=True)
    st.markdown("### Uruchom skan całej kolejki")
    d = st.date_input("Data NBA", value=datetime.now(ZoneInfo("Europe/Warsaw")).date())
    if st.button("▶ ANALIZUJ CAŁĄ KOLEJKĘ", use_container_width=True):
        result = {"date": d.isoformat(), "fetched_at": stamp(), "errors": []}
        with st.spinner("Pobieranie danych z dostępnych źródeł..."):
            try:
                result["espn_slate"] = fetch_espn_slate(d.strftime("%Y%m%d"))
            except Exception as e:
                result["errors"].append(f"ESPN schedule: {e}")
                result["espn_slate"] = []
            try:
                result["nba_slate"] = fetch_nba_scoreboard(d)
            except Exception as e:
                result["errors"].append(f"NBA scoreboard: {e}")
                result["nba_slate"] = []
            try:
                result["injuries"] = fetch_official_injury_report()
            except Exception as e:
                result["errors"].append(f"NBA injury report: {e}")
                result["injuries"] = {"rows": [], "status": "UNAVAILABLE", "detail": str(e)}
            result["schedule_validation"] = compare_schedules(result["espn_slate"], result["nba_slate"])
        st.session_state.scan = result
        st.rerun()
    if st.session_state.scan:
        st.success(f"Ostatni skan: {st.session_state.scan.get('date')} • {st.session_state.scan.get('fetched_at')}")
        st.caption("Szczegóły w sekcjach Full Slate Scan i Multi-Source Validation.")
    st.markdown("### Moduły")
    cols = st.columns(3)
    modules = [("01","Availability & Rotation"),("02","Matchup Engine"),("03","Opportunity Engine"),("04","Projection Engine"),("05","Market Edge"),("06","Backtesting")]
    for i,(n,t) in enumerate(modules):
        with cols[i%3]:
            st.markdown(f'<div class="panel"><div class="eyebrow">{n}</div><b>{t}</b></div>', unsafe_allow_html=True)

elif page == "Full Slate Scan":
    hero("AUTOMATED DAILY WORKFLOW", "FULL SLATE SCAN", "Terminarz całej kolejki i kontrola zgodności źródeł.")
    scan = st.session_state.scan
    if not scan:
        st.info("Najpierw uruchom skan na Dashboard.")
    else:
        espn = scan.get("espn_slate", [])
        nba = scan.get("nba_slate", [])
        st.metric("Mecze znalezione przez ESPN", len(espn))
        if espn:
            st.dataframe(pd.DataFrame(espn), use_container_width=True, hide_index=True)
        else:
            st.warning("ESPN nie zwrócił terminarza dla tej daty.")
        st.markdown("### Porównanie terminarza")
        st.dataframe(pd.DataFrame(scan.get("schedule_validation", [])), use_container_width=True, hide_index=True)
        if scan.get("errors"):
            with st.expander("Błędy pobierania"):
                for e in scan["errors"]:
                    st.write("• " + e)
        st.caption("Terminarz z dwóch źródeł jest porównywany po parach drużyn. Niezgodność wymaga ręcznej kontroli.")

        st.divider()
        st.markdown("### Projekcje zawodników")
        st.write("Model tworzy wstępną shortlistę na podstawie statystyk sezonowych, ostatnich 10 spotkań, przewidywanych minut, tempa oraz statystyk produkcji dopuszczanej przez rywala.")
        if st.button("⚡ GENERUJ PROJEKCJE DLA TEJ KOLEJKI", use_container_width=True):
            from engine.projections import build_player_projections
            projection_season = season_for_date(datetime.fromisoformat(scan.get("date")).date())
            errors = []
            with st.spinner("Pobieranie statystyk sezonowych, ostatnich 10 meczów i danych drużyn..."):
                try:
                    players = fetch_nba_player_stats(projection_season)
                    try:
                        recent = fetch_nba_player_recent_stats(projection_season, 10)
                    except Exception as e:
                        recent = pd.DataFrame()
                        errors.append("Ostatnie 10 meczów: " + str(e))
                    try:
                        teams = fetch_nba_team_stats(projection_season)
                    except Exception as e:
                        teams = pd.DataFrame()
                        errors.append("Tempo drużyn: " + str(e))
                    try:
                        opponent_stats = fetch_nba_team_opponent_stats(projection_season)
                    except Exception as e:
                        opponent_stats = pd.DataFrame()
                        errors.append("Statystyki dopuszczane przez rywali: " + str(e))
                    opponents = {}
                    for game in espn:
                        away, home = game.get("away", ""), game.get("home", "")
                        if away and home:
                            opponents[away] = home
                            opponents[home] = away
                    if not opponents:
                        raise RuntimeError("Brak potwierdzonego terminarza ESPN — nie generuję shortlisty dla nieznanej kolejki.")
                    st.session_state.projections = build_player_projections(
                        players, recent, teams, opponents, opponent_stats
                    )
                    st.session_state.projection_season = projection_season
                    st.session_state.projection_errors = errors
                except Exception as e:
                    st.session_state.projection_errors = [str(e)]
                    st.session_state.projections = pd.DataFrame()
            st.rerun()

        projections = st.session_state.projections
        if not projections.empty:
            st.success(f"Utworzono {len(projections)} projekcji • sezon {st.session_state.get('projection_season','')}")
            st.caption("Shortlista pokazuje maksymalnie 2 kandydatów na rynek. Projekcje są niekalibrowane i nie stanowią jeszcze prawdopodobieństwa trafienia linii.")
            for market in ["PTS", "REB", "AST", "3PM"]:
                market_df = projections[projections["Market"] == market].sort_values("Projection", ascending=False).head(2)
                if market_df.empty:
                    continue
                st.markdown(f"#### {market} — kandydaci do dalszej analizy")
                for _, candidate in market_df.iterrows():
                    with st.expander(f"{candidate['Player']} ({candidate['Team']} vs {candidate['Opponent']}) • projekcja {candidate['Projection']}"):
                        m1, m2, m3 = st.columns(3)
                        m1.metric("Projekcja modelu", candidate["Projection"])
                        m2.metric("Przewidywane minuty", candidate["Projected minutes"])
                        m3.metric("Średnia sezonowa", candidate["Season avg"] if pd.notna(candidate["Season avg"]) else "NO DATA")
                        st.write("**Dlaczego kandydat?** Projekcja łączy średnią sezonową z ostatnimi 10 meczami, skaluje produkcję do przewidywanych minut i uwzględnia współczynnik tempa oraz ostrożną korektę na podstawie średniej liczby punktów, zbiórek, asyst lub celnych trójek dopuszczanych przez rywala.")
                        st.write("**Dane użyte przez model**")
                        detail_cols = ["Season avg", "Recent avg", "Projected minutes", "Baseline", "Projected FGA", "Projected 3PA", "Projected FTA", "2P%", "3P%", "FT%", "Pace factor", "Opponent allowed avg", "Matchup factor", "Data status", "Model note"]
                        st.dataframe(pd.DataFrame([candidate[detail_cols]]), use_container_width=True, hide_index=True)
            if st.session_state.get("projection_errors"):
                st.warning("Część źródeł dodatkowych była niedostępna: " + " | ".join(st.session_state.projection_errors))
            st.info("W tej wersji nie są jeszcze automatycznie korygowane minuty i usage na podstawie absencji. Tracking (potential assists, rebound chances, dokładne próby dopuszczane według stref) również nie jest dostępny w podłączonych źródłach. Te dane nie są zastępowane zgadywaniem.")
        elif st.session_state.get("projection_errors"):
            st.error("Nie udało się wygenerować projekcji: " + " | ".join(st.session_state.projection_errors))

elif page == "Multi-Source Validation":
    hero("DATA GOVERNANCE", "MULTI-SOURCE VALIDATION", "Porównywanie tych samych faktów, a nie bezrefleksyjne sumowanie źródeł.")
    scan = st.session_state.scan
    if not scan:
        st.info("Uruchom skan z Dashboard, aby pobrać aktualne dane.")
    else:
        st.markdown("### Wynik weryfikacji terminarza")
        sched = pd.DataFrame(scan.get("schedule_validation", []))
        if not sched.empty:
            st.dataframe(sched, use_container_width=True, hide_index=True)
        else:
            st.warning("Brak wystarczających danych do porównania terminarza.")
        injuries = scan.get("injuries", {})
        st.markdown("### Oficjalny raport kontuzji NBA")
        st.write(f"Status: **{injuries.get('status','UNKNOWN')}**")
        st.caption(injuries.get("detail",""))
        if injuries.get("rows"):
            st.dataframe(pd.DataFrame(injuries["rows"]), use_container_width=True, hide_index=True)
        st.markdown("### Reguły rozstrzygania konfliktów")
        st.write("- Status zdrowotny: oficjalny raport NBA ma pierwszeństwo; drugie źródło służy do wykrywania rozbieżności.")
        st.write("- Terminarz: porównujemy ESPN i NBA Stats; mecz obecny tylko w jednym źródle otrzymuje status CONFLICTING / NEEDS REVIEW.")
        st.write("- Statystyki: porównujemy wyłącznie te same definicje, zakresy czasu i jednostki.")
        st.write("- Tracking: jeśli metryka występuje tylko w jednym wiarygodnym źródle, oznaczamy ją PARTIALLY VERIFIED, nie VERIFIED.")
        st.write("- Nie uśredniamy statusów OUT/QUESTIONABLE ani innych faktów kategorycznych.")

elif page == "Player & Team Data":
    hero("PLAYER BASELINES", "PLAYER & TEAM DATA", "Statystyki sezonowe i ostatnie 10 spotkań z NBA Stats.")
    season = st.text_input("Sezon NBA (format 2025-26)", value="2026-27")
    a,b = st.columns(2)
    if a.button("Pobierz statystyki zawodników"):
        with st.spinner("Pobieranie NBA Stats..."):
            try:
                st.session_state.player_stats = fetch_nba_player_stats(season)
                st.success(f"Pobrano {len(st.session_state.player_stats)} zawodników.")
            except Exception as e:
                st.error(str(e))
    if b.button("Pobierz statystyki drużyn"):
        with st.spinner("Pobieranie NBA Stats..."):
            try:
                st.session_state.team_stats = fetch_nba_team_stats(season)
                st.success(f"Pobrano {len(st.session_state.team_stats)} drużyn.")
            except Exception as e:
                st.error(str(e))
    if "player_stats" in st.session_state:
        st.markdown("### Zawodnicy")
        st.dataframe(st.session_state.player_stats, use_container_width=True, hide_index=True)
    if "team_stats" in st.session_state:
        st.markdown("### Drużyny")
        st.dataframe(st.session_state.team_stats, use_container_width=True, hide_index=True)
    st.warning("NBA Stats jest źródłem bazowym tych tabel. Dopóki niezależny drugi dostawca nie zwróci porównywalnej definicji tej samej metryki, dane mają status PARTIALLY VERIFIED.")

elif page == "Betting Edge":
    hero("MARKET VS MODEL", "BETTING EDGE", "Import linii, kursów i własnych projekcji — bez wymyślania brakujących kursów.")
    st.markdown("Wymagane kolumny CSV: `Player,Team,Opponent,Market,Side,Line,Odds,Projection,StdDev`")
    sample = pd.DataFrame([["DEMO PLAYER","TEAM","OPP","PTS","OVER",20.5,1.90,22.0,5.5]], columns=["Player","Team","Opponent","Market","Side","Line","Odds","Projection","StdDev"])
    st.download_button("Pobierz szablon CSV", sample.to_csv(index=False).encode(), "nba_edge_template.csv", "text/csv")
    up = st.file_uploader("Wgraj linie i projekcje", type=["csv"])
    if up:
        try:
            from engine.model import calculate_edges
            st.session_state.edge_df = calculate_edges(pd.read_csv(up))
        except Exception as e:
            st.error(str(e))
    if not st.session_state.edge_df.empty:
        st.dataframe(st.session_state.edge_df, use_container_width=True, hide_index=True)
        st.download_button("Eksport rankingu", st.session_state.edge_df.to_csv(index=False).encode(), "nba_edge_ranked.csv", "text/csv")
        st.warning("EV i prawdopodobieństwo zależą od jakości Projection i StdDev. Przed użyciem wymagają backtestu i kalibracji.")

elif page == "Backtesting":
    hero("MODEL VALIDATION", "BACKTESTING LAB", "Testujemy prognozy na historii — nie pokazujemy fikcyjnego ROI.")
    up = st.file_uploader("Historia CSV z kolumnami Actual, Projection", type=["csv"])
    if up:
        try:
            from engine.model import backtest_metrics
            metrics, frame = backtest_metrics(pd.read_csv(up))
            st.dataframe(pd.DataFrame([metrics]), use_container_width=True, hide_index=True)
            st.dataframe(frame.head(100), use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(str(e))
    st.info("Docelowo dodamy Brier score, kalibrację prawdopodobieństw, CLV i ROI po zebraniu archiwalnych linii.")

elif page == "Data Quality":
    hero("SOURCE QUALITY CONTROL", "DATA QUALITY", "Status jest przypisywany do konkretnej informacji, nie tylko całemu źródłu.")
    st.markdown("### Statusy")
    st.dataframe(pd.DataFrame([
        ["VERIFIED","Co najmniej dwa niezależne, zgodne źródła; świeże dane; ta sama definicja."],
        ["PARTIALLY VERIFIED","Jedno źródło albo brak niezależnego potwierdzenia."],
        ["UNVERIFIED","Dane ręczne, niepotwierdzone lub bez wiarygodnego pochodzenia."],
        ["CONFLICTING","Źródła podają sprzeczne wartości."],
        ["STALE","Dane starsze niż dozwolone okno świeżości."],
        ["NO DATA / NO LINE","Brak danych. Nie wolno zastępować domysłem."],
    ], columns=["Status","Kryterium"]), use_container_width=True, hide_index=True)
    st.markdown("### Niezależność źródeł")
    st.warning("Dwa serwisy kopiujące tę samą bazę nie liczą się jako dwa niezależne potwierdzenia. Rejestr źródeł powinien przechowywać dostawcę pierwotnego, czas pobrania i definicję metryki.")
    st.markdown("### Aktualne połączenia w tej wersji")
    st.write("- ESPN scoreboard: terminarz i status meczu.")
    st.write("- NBA Stats scoreboard: niezależna kontrola terminarza.")
    st.write("- NBA Stats player/team endpoints: statystyki bazowe.")
    st.write("- Oficjalny NBA injury report: próba pobrania najnowszego PDF; jeśli parser lub dostęp zawiedzie, status UNAVAILABLE.")
    st.write("- Kursy Betclic/Superbet: import CSV; brak stabilnego bezpłatnego, oficjalnego feedu.")
