"""End-to-end smoke test of app.py on fake provider data (no network)."""
from pathlib import Path

import pandas as pd
import pytest

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import engine.sources as sources  # noqa: E402

STAT_NAMES = ["gamesPlayed", "avgMinutes", "avgPoints", "avgRebounds", "avgAssists",
              "avgFieldGoalsMade", "avgFieldGoalsAttempted",
              "avgThreePointFieldGoalsMade", "avgThreePointFieldGoalsAttempted",
              "avgFreeThrowsMade", "avgFreeThrowsAttempted"]

ROSTERS = {
    "13": {"abbr": "LAL", "players": [("1966", "LeBron James", 34.0, 24.0), ("111", "Austin Reaves", 32.0, 18.0)]},
    "7": {"abbr": "DEN", "players": [("3112335", "Nikola Jokić", 34.5, 26.0), ("222", "Jamal Murray", 33.0, 21.0)]},
}
POSITION_BY_PLAYER = {"1966": "SF", "111": "SG", "3112335": "C", "222": "PG"}
ATHLETES = {pid: (name, mins, pts) for r in ROSTERS.values() for pid, name, mins, pts in r["players"]}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def fake_requests_get(url, params=None, headers=None, timeout=None):
    if url.endswith("/roster"):
        team_id = url.split("/teams/")[1].split("/")[0]
        roster = ROSTERS[team_id]
        return FakeResponse({"team": {"abbreviation": roster["abbr"]},
                             "athletes": [{"id": pid, "fullName": name,
                                          "position": {"abbreviation": POSITION_BY_PLAYER[pid]}}
                                         for pid, name, _, _ in roster["players"]]})
    if "/athletes/" in url and url.endswith("/stats"):
        pid = url.split("/athletes/")[1].split("/")[0]
        _, mins, pts = ATHLETES[pid]
        values = [60, mins, pts, 6.0, 5.0, pts / 2.2, pts / 1.1, 2.0, 5.5, 4.0, 5.0]
        return FakeResponse({"categories": [{"name": "averages", "names": STAT_NAMES,
                                              "statistics": [{"stats": values}]}]})
    raise AssertionError("unexpected URL in smoke test: " + url)


def nba_recent(season, last_n_games=10):
    rows = [(2544, "LeBron James", "LAL", 36.0, 28.0), (1630559, "Austin Reaves", "LAL", 33.0, 20.0),
            (203999, "Nikola Jokic", "DEN", 35.0, 28.0), (1627750, "Jamal Murray", "DEN", 34.0, 22.0)]
    return pd.DataFrame([{
        "PLAYER_ID": pid, "PLAYER_NAME": name, "TEAM_ABBREVIATION": team, "GP": 10, "MIN": mins, "PTS": pts,
        "REB": 6.5, "AST": 5.5, "FGM": pts / 2.2, "FGA": pts / 1.1, "FG3M": 2.5, "FG3A": 6.5,
        "FTM": 4.0, "FTA": 5.0} for pid, name, team, mins, pts in rows])


INJURIES = {"injuries": [{"id": "13", "injuries": [
    {"status": "Out", "shortComment": "Knee", "athlete": {"id": "1966", "displayName": "LeBron James"}}]}]}


@pytest.fixture
def patched(monkeypatch):
    import requests
    import streamlit as st
    import engine.official_injuries as official_injuries
    st.cache_data.clear()
    monkeypatch.setattr(requests, "get", fake_requests_get)
    monkeypatch.setattr(official_injuries, "fetch_official_injury_report", lambda: (
        pd.DataFrame(columns=["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "STATUS_RAW",
                              "STATUS", "DETAIL", "SOURCE", "FETCHED_AT"]),
        {"status": "UNAVAILABLE", "fetched_at": "t", "rows": 0, "url": "", "error": "mocked"}))
    monkeypatch.setattr(sources, "fetch_espn_slate", lambda d: [
        {"away": "LAL", "home": "DEN", "away_id": "13", "home_id": "7", "status": "Scheduled", "start": ""}])
    monkeypatch.setattr(sources, "fetch_nba_player_recent_stats", nba_recent)
    monkeypatch.setattr(sources, "fetch_nba_player_tracking_stats", lambda season: pd.DataFrame())
    monkeypatch.setattr(sources, "fetch_nba_team_stats", lambda season: pd.DataFrame([
        {"TEAM_ABBREVIATION": "LAL", "PACE": 101.0}, {"TEAM_ABBREVIATION": "DEN", "PACE": 98.0},
        {"TEAM_ABBREVIATION": "BOS", "PACE": 94.0}]))   # third team so the league mean differs from this game
    monkeypatch.setattr(sources, "fetch_nba_team_opponent_stats", lambda season: pd.DataFrame([
        {"TEAM_ABBREVIATION": "LAL", "OPP_PTS": 118.0, "OPP_REB": 45.0, "OPP_AST": 26.0, "OPP_FG3M": 13.0},
        {"TEAM_ABBREVIATION": "DEN", "OPP_PTS": 112.0, "OPP_REB": 43.0, "OPP_AST": 25.0, "OPP_FG3M": 12.0}]))
    return monkeypatch


def run_scan(injury_result):
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    at.button[0].click().run()
    at.button[1].click().run()
    return at


def card_titles(at):
    return [m.value for m in at.markdown if " vs " in m.value and m.value.startswith("**")]


def test_full_flow_excludes_injured_player_and_applies_form_and_matchup(patched):
    import engine.injuries as injuries
    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        injuries.parse_espn_injuries(INJURIES), {"status": "OK", "fetched_at": "t", "rows": 1, "error": ""}))
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    titles = card_titles(at)
    debug_rows = at.session_state.get("projections", pd.DataFrame())
    debug_rows = debug_rows[debug_rows["Player"] == "Austin Reaves"].head(2).to_dict("records")
    assert any("Austin Reaves (LAL)" in t for t in titles), (
        f"titles={titles}; injury_meta={at.session_state.get('injury_meta')}; rows={debug_rows}"
    )
    assert not any("LeBron James (LAL)" in t for t in titles)          # OUT -> excluded from cards
    excluded = [df.value for df in at.dataframe if "Availability" in df.value.columns]
    assert excluded and "LeBron James" in set(excluded[0]["Player"])   # but listed in the excluded section
    proj = at.session_state["projections"]
    row = proj[(proj["Player"] == "Austin Reaves") & (proj["Market"] == "PTS")].iloc[0]
    assert "RECENT FORM BLENDED" in row["Data status"]          # ESPN<->NBA ids were reconciled
    assert row["Matchup status"] == "APPLIED" and row["Pace factor"] != 1.0
    assert "LeBron James" in row["Absent teammates"]
    assert "SHORTLIST ONLY" in row["Recommendation status"]
    assert "AVAILABILITY NOT CONFIRMED" in row["Recommendation status"]
    assert "ROTATION IMPACT NOT MODELED" in row["Recommendation status"]


def test_stale_projection_module_in_memory_is_reloaded(patched):
    import engine.projections as projections
    patched.setattr(projections, "PROJECTION_API_VERSION", 0)       # simulate an old copy left in memory
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error
    assert projections.PROJECTION_API_VERSION >= 13                  # app reloaded it
    assert "recent_stats_5" in projections.build_player_projections.__code__.co_varnames


def test_hanging_nba_stats_does_not_block_projections(patched):
    import time

    import engine.budget as budget
    import engine.injuries as injuries

    original = budget.run_within_budget
    patched.setattr(budget, "run_within_budget", lambda jobs, seconds: original(jobs, 0.5))
    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        pd.DataFrame(columns=injuries.COLUMNS), {"status": "OK", "fetched_at": "t", "rows": 0, "error": ""}))

    def hang(*args, **kwargs):
        time.sleep(4)
        return pd.DataFrame()

    for name in ("fetch_nba_player_recent_stats", "fetch_nba_team_stats", "fetch_nba_team_opponent_stats"):
        patched.setattr(sources, name, hang)

    started = time.monotonic()
    at = run_scan(None)
    assert time.monotonic() - started < 3.5            # did not wait for the 4 s hang
    assert not at.exception, [e.value for e in at.exception]
    proj = at.session_state["projections"]
    assert not proj.empty                              # projections are still produced from ESPN season data
    base_rows = proj[proj["Market"].isin(["PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK"])]
    assert all("SEASON BASELINE" in value for value in base_rows["Data status"])
    assert set(proj["Matchup status"]) == {"NO DATA"}
    warnings = " ".join(w.value for w in at.warning)
    assert "Brak dopasowanych danych L5/L10" in warnings and "NIE są stosowane" in warnings


def test_injury_feed_outage_is_loud_and_does_not_mark_players_healthy(patched):
    import engine.injuries as injuries
    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        pd.DataFrame(columns=injuries.COLUMNS),
        {"status": "UNAVAILABLE", "fetched_at": "t", "rows": 0, "error": "boom"}))
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["injury_meta"]["feed_available"] is False
    proj = at.session_state["projections"]
    assert set(proj["Availability"]) == {"NO DATA"}
    assert not proj["Eligible"].any()
    assert set(proj["Recommendation status"]) == {"EXCLUDED — AVAILABILITY"}


def test_diagnostic_report_is_visible_without_expanding_an_expander(patched):
    at = AppTest.from_file(str(APP_PATH), default_timeout=60)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Raport diagnostyczny NBA EDGE ENGINE" in item.value for item in at.subheader)
    assert any("NBA EDGE ENGINE — RAPORT DIAGNOSTYCZNY" in item.value for item in at.code)



def test_walk_forward_backtest_is_available_in_app(patched):
    def fake_logs(records, season_year, max_workers=24, budget_seconds=35):
        rows = []
        dates = pd.date_range("2026-11-01", periods=12, freq="D", tz="UTC")
        for pid, name, team in records:
            for i, date in enumerate(dates):
                rows.append({
                    "PLAYER_ID": pid, "PLAYER_NAME": name, "TEAM_ABBREVIATION": team,
                    "EVENT_ID": f"{pid}-{i}", "GAME_DATE": date.isoformat(),
                    "OPPONENT": "DEN" if team == "LAL" else "LAL",
                    "MIN": 30 + i % 3, "PTS": 18 + i % 5, "REB": 5 + i % 3,
                    "AST": 4 + i % 2, "FG3M": 2 + i % 2, "FGA": 14 + i % 4,
                    "STL": i % 2, "BLK": (i + 1) % 2,
                })
        frame = pd.DataFrame(rows)
        return frame, {"requested": len(records), "received": len(records),
                       "timed_out": 0, "errors": [], "status": "OK",
                       "game_rows": len(frame)}

    patched.setattr(sources, "fetch_espn_rotation_game_logs", fake_logs)
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    backtest_button = next(
        button for button in at.button
        if "URUCHOM WALK-FORWARD BACKTEST" in button.label
    )
    backtest_button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.session_state["backtest_metrics"].empty
    assert {"PTS", "REB", "AST", "PRA", "PR", "PA"}.issubset(
        set(at.session_state["backtest_metrics"]["Market"])
    )
    assert at.session_state["backtest_meta"]["volatility_updated"] > 0
    current_pra = at.session_state["projections"]
    current_pra = current_pra[current_pra["Market"] == "PRA"]
    assert current_pra["Estimated SD"].notna().any()
    assert current_pra["Volatility status"].astype(str).str.contains("HISTORICAL GAME-LOG SD").any()



def test_app_matches_and_uses_tracking_opportunities(patched):
    import engine.injuries as injuries

    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        pd.DataFrame(columns=injuries.COLUMNS),
        {"status": "OK", "fetched_at": "t", "rows": 0, "error": ""}))
    tracking = pd.DataFrame([
        {"PLAYER_ID": 1630559, "PLAYER_NAME": "Austin Reaves", "TEAM_ABBREVIATION": "LAL",
         "GP": 20, "MIN": 33.0, "POTENTIAL_AST": 8.0, "AST": 5.5},
    ])
    patched.setattr(sources, "fetch_nba_player_tracking_stats", lambda season: tracking.copy())
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    proj = at.session_state["projections"]
    ast = proj[(proj["Player"] == "Austin Reaves") & (proj["Market"] == "AST")].iloc[0]
    assert ast["Tracking status"] == "APPLIED — POTENTIAL ASSISTS"
    assert ast["Tracking blend weight %"] == 0
    assert ast["Opportunity research weight %"] > 0
    assert ast["Opportunity shadow projection"] > 0
    assert ast["Opportunity shadow status"] == "SHADOW ONLY — NOT VALIDATED OOS"
    assert at.session_state["tracking_meta"]["matched_players"] == 1



def test_app_runs_advanced_direct_matchup_and_synergy_enrichment(patched):
    import engine.injuries as injuries

    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        pd.DataFrame(columns=injuries.COLUMNS),
        {"status": "OK", "fetched_at": "t", "rows": 0, "error": ""}))
    direct = pd.DataFrame([{
        "OFF_PLAYER_ID": 1630559, "OFF_PLAYER_NAME": "Austin Reaves",
        "OFF_TEAM_ABBREVIATION": "LAL", "DEF_PLAYER_ID": 203932,
        "DEF_PLAYER_NAME": "Aaron Gordon", "DEF_TEAM_ABBREVIATION": "DEN",
        "GP": 5, "MATCHUP_MIN": "25:30", "PARTIAL_POSS": 30,
        "MATCHUP_FGM": 4, "MATCHUP_FGA": 10, "MATCHUP_FG3M": 1,
        "MATCHUP_FG3A": 4,
    }])
    direct.attrs.update({"status": "OK", "requested_pairs": 2,
                         "received_pairs": 2, "errors": []})
    offense = pd.DataFrame([
        {"PLAYER_ID": 1630559, "PLAYER_NAME": "Austin Reaves",
         "TEAM_ABBREVIATION": "LAL", "PLAY_TYPE": play, "GP": 20,
         "POSS": poss, "PPP": 1.0, "POSS_PCT": share}
        for play, poss, share in (
            ("PRBallHandler", 40, 0.4), ("PRRollman", 30, 0.3),
            ("Transition", 30, 0.3),
        )
    ])
    defense = pd.DataFrame([
        {"TEAM_ID": team_id, "TEAM_NAME": team, "TEAM_ABBREVIATION": abbr,
         "PLAY_TYPE": play, "GP": 20, "POSS": 100, "PPP": ppp,
         "POSS_PCT": 0.2}
        for team_id, team, abbr, play, ppp in (
            (1610612743, "Denver Nuggets", "DEN", "PRBallHandler", 1.15),
            (1610612743, "Denver Nuggets", "DEN", "PRRollman", 1.10),
            (1610612743, "Denver Nuggets", "DEN", "Transition", 1.20),
            (1610612747, "Los Angeles Lakers", "LAL", "PRBallHandler", 0.95),
            (1610612747, "Los Angeles Lakers", "LAL", "PRRollman", 0.90),
            (1610612747, "Los Angeles Lakers", "LAL", "Transition", 1.00),
        )
    ])
    patched.setattr(sources, "fetch_nba_season_matchups", lambda *args, **kwargs: direct.copy())
    patched.setattr(sources, "fetch_nba_playtype_context", lambda *args, **kwargs: {
        "player_offense": offense.copy(), "team_defense": defense.copy(),
        "meta": {"status": "OK", "requested": 10, "received": 10,
                 "play_types": ["PRBallHandler", "PRRollman", "Transition"], "errors": []},
    })
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    from engine.matchups import match_playtype_players_to_espn
    manual_match, manual_report = match_playtype_players_to_espn(
        at.session_state["current_roster"], offense.copy()
    )
    assert len(manual_match) == 3, (
        f"expected all three Synergy play-type rows for the one matched player; "
        f"rows={len(manual_match)}, report={manual_report}"
    )
    assert manual_match["PLAYER_ID"].astype(str).nunique() == 1
    assert manual_match["PLAYER_ID"].astype(str).iloc[0] == "111"
    assert manual_report["matched"] == 1
    before = at.session_state["projections"]
    before_pts = before[(before["Player"] == "Austin Reaves") & (before["Market"] == "PTS")].iloc[0]["Projection"]
    matchup_button = next(
        button for button in at.button
        if "ANALIZUJ MATCHUPY DEFENSYWNE" in button.label
    )
    matchup_button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    after = at.session_state["projections"]
    pts = after[(after["Player"] == "Austin Reaves") & (after["Market"] == "PTS")].iloc[0]
    assert pts["Projection"] > before_pts, (
        f"before={before_pts}, row={pts.to_dict()}, meta={at.session_state.get('matchup_meta')}"
    )
    assert pts["Historical top defender"] == "Aaron Gordon"
    assert pts["Playtype matchup factor"] > 1.0
    assert at.session_state["matchup_meta"]["defender_players"] == 1
    assert at.session_state["matchup_meta"]["playtype_players"] == 1


def test_app_runs_position_and_archetype_defense_analysis(patched):
    import engine.injuries as injuries

    patched.setattr(injuries, "fetch_espn_injuries", lambda: (
        pd.DataFrame(columns=injuries.COLUMNS),
        {"status": "OK", "fetched_at": "t", "rows": 0, "error": ""}))

    def fake_position_logs(records, season_year, max_workers=24, budget_seconds=35):
        stat_by_id = {
            "1966": (24, 8, 8, 2, 6, 16, 6, 1, .5),
            "111": (18, 4, 6, 3, 7, 14, 4, 1, .2),
            "3112335": (26, 12, 9, 1, 3, 18, 6, .8, 2),
            "222": (21, 4, 6, 3, 7, 15, 4, 1, .2),
        }
        rows = []
        for game in range(1, 7):
            for pid, name, team in records:
                pts, reb, ast, fg3m, fg3a, fga, fta, stl, blk = stat_by_id[pid]
                opponent = "DEN" if team == "LAL" else "LAL"
                rows.append({
                    "PLAYER_ID": pid, "PLAYER_NAME": name, "TEAM_ABBREVIATION": team,
                    "EVENT_ID": f"{opponent}-{game}", "GAME_DATE": f"2026-11-{game:02d}",
                    "OPPONENT": opponent, "MIN": 30, "PTS": pts, "REB": reb,
                    "AST": ast, "FG3M": fg3m, "FG3A": fg3a, "FGA": fga,
                    "FTA": fta, "STL": stl, "BLK": blk,
                })
        frame = pd.DataFrame(rows)
        return frame, {"requested": len(records), "received": len(records),
                       "timed_out": 0, "errors": [], "status": "OK",
                       "game_rows": len(frame)}

    patched.setattr(sources, "fetch_espn_rotation_game_logs", fake_position_logs)
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    before = at.session_state["projections"].copy()
    before_pts = before[(before["Player"] == "Austin Reaves") & (before["Market"] == "PTS")].iloc[0]["Projection"]
    button = next(
        button for button in at.button
        if "ANALIZUJ OBRONĘ: POZYCJE + ARCHETYPY" in button.label
    )
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["position_defense_meta"]["game_rows"] == 24
    assert "archetype_defense_meta" in at.session_state
    after = at.session_state["projections"]
    after_pts = after[(after["Player"] == "Austin Reaves") & (after["Market"] == "PTS")].iloc[0]["Projection"]
    assert after_pts == before_pts
    assert "Position defense status" in after.columns
    assert "Archetype defense status" in after.columns



def test_projection_assertion_failure_is_reported_with_stage_and_keeps_roster(patched):
    import engine.projections as projection_module

    def fail_projection(*args, **kwargs):
        raise AssertionError("synthetic projection failure")

    patched.setattr(projection_module, "build_player_projections", fail_projection)
    at = run_scan(None)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["projections"].empty
    assert at.session_state["player_count"] == 4
    failure = at.session_state["generation_error"]
    assert failure["status"] == "FAILED"
    assert failure["stage"] == "main player projection calculation"
    assert failure["exception_type"] == "AssertionError"
    assert "synthetic projection failure" in failure["traceback"]
    checkpoint_stages = [item["stage"] for item in failure["checkpoints"]]
    assert "roster validated" in checkpoint_stages
    assert "recent form merged" in checkpoint_stages
    assert "projection inputs ready" in checkpoint_stages
    assert "base projections created" not in checkpoint_stages
    report = next(item.value for item in at.code if "NBA EDGE ENGINE — RAPORT DIAGNOSTYCZNY" in item.value)
    assert "Etap generowania: main player projection calculation" in report
    assert "roster validated" in report and "projection inputs ready" in report
    assert "AssertionError" in report


def test_full_scan_survives_duplicate_team_context_metric_columns(patched):
    def duplicate_team_stats(season):
        return pd.DataFrame(
            [["LAL", 101.0, None], ["DEN", None, 98.0], ["BOS", 94.0, None]],
            columns=["TEAM_ABBREVIATION", "PACE", "PACE"],
        )

    def duplicate_opponent_stats(season):
        return pd.DataFrame(
            [["LAL", 118.0, None, 45.0, None],
             ["DEN", None, 112.0, None, 43.0]],
            columns=["TEAM_ABBREVIATION", "OPP_PTS", "OPP_PTS", "OPP_REB", "OPP_REB"],
        )

    patched.setattr(sources, "fetch_nba_team_stats", duplicate_team_stats)
    patched.setattr(sources, "fetch_nba_team_opponent_stats", duplicate_opponent_stats)
    at = run_scan(None)

    assert not at.exception, [e.value for e in at.exception]
    assert not at.session_state["projections"].empty
    assert at.session_state["generation_error"]["status"] == "SUCCESS"
    team_context = at.session_state["team_stats_context"]
    assert not team_context.columns.duplicated().any()
    assert team_context.set_index("TEAM_ABBREVIATION").loc["LAL", "PACE"] == 101.0
