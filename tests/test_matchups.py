import pandas as pd
import pytest

from engine.matchups import (
    apply_matchup_enrichment,
    match_playtype_players_to_espn,
    summarize_player_defenders,
    summarize_playtype_matchups,
)


def roster():
    return pd.DataFrame([
        {"PLAYER_ID": "p1", "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS"},
        {"PLAYER_ID": "p2", "PLAYER_NAME": "Player Two", "TEAM_ABBREVIATION": "BOS"},
    ])


def matchup_rows():
    return pd.DataFrame([
        {"OFF_PLAYER_NAME": "Player One", "OFF_TEAM_ABBREVIATION": "BOS",
         "DEF_PLAYER_ID": 101, "DEF_PLAYER_NAME": "Top Defender",
         "DEF_TEAM_ABBREVIATION": "NYK", "MATCHUP_MIN": "25:30",
         "PARTIAL_POSS": 30, "GP": 5, "MATCHUP_FGM": 4,
         "MATCHUP_FGA": 10, "MATCHUP_FG3M": 1, "MATCHUP_FG3A": 4},
        {"OFF_PLAYER_NAME": "Player One", "OFF_TEAM_ABBREVIATION": "BOS",
         "DEF_PLAYER_ID": 102, "DEF_PLAYER_NAME": "Second Defender",
         "DEF_TEAM_ABBREVIATION": "NYK", "MATCHUP_MIN": "14:00",
         "PARTIAL_POSS": 17, "GP": 4, "MATCHUP_FGM": 5,
         "MATCHUP_FGA": 9, "MATCHUP_FG3M": 2, "MATCHUP_FG3A": 4},
        {"OFF_PLAYER_NAME": "Player Two", "OFF_TEAM_ABBREVIATION": "BOS",
         "DEF_PLAYER_ID": 103, "DEF_PLAYER_NAME": "Low Sample Defender",
         "DEF_TEAM_ABBREVIATION": "NYK", "MATCHUP_MIN": "2:00",
         "PARTIAL_POSS": 3, "GP": 1, "MATCHUP_FGM": 1,
         "MATCHUP_FGA": 2, "MATCHUP_FG3M": 0, "MATCHUP_FG3A": 1},
    ])


def playtype_inputs():
    offense = pd.DataFrame([
        {"PLAYER_ID": "p1", "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
         "PLAY_TYPE": "PRBallHandler", "POSS": 40, "POSS_PCT": 0.4},
        {"PLAYER_ID": "p1", "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
         "PLAY_TYPE": "PRRollman", "POSS": 30, "POSS_PCT": 0.3},
        {"PLAYER_ID": "p1", "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
         "PLAY_TYPE": "Transition", "POSS": 30, "POSS_PCT": 0.3},
    ])
    defense = pd.DataFrame([
        {"TEAM_ABBREVIATION": team, "PLAY_TYPE": play, "POSS": 100,
         "PPP": ppp}
        for play, nyk, lal in [
            ("PRBallHandler", 1.15, 0.95),
            ("PRRollman", 1.10, 0.90),
            ("Transition", 1.20, 1.00),
        ]
        for team, ppp in (("NYK", nyk), ("LAL", lal))
    ])
    projections = pd.DataFrame([
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "PTS", "Projection": 20.0,
         "Fair line": 20.0, "Model note": "core", "Projection quality": "CONTEXTUAL",
         "Data status": "OK"},
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "REB", "Projection": 5.0,
         "Fair line": 5.0, "Model note": "core", "Projection quality": "CONTEXTUAL",
         "Data status": "OK"},
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "AST", "Projection": 6.0,
         "Fair line": 6.0, "Model note": "core", "Projection quality": "CONTEXTUAL",
         "Data status": "OK"},
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "PRA", "Projection": 31.0,
         "Fair line": 31.0, "Model note": "composite", "Projection quality": "CONTEXTUAL",
         "Data status": "COMPOSITE"},
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "PR", "Projection": 25.0,
         "Fair line": 25.0, "Model note": "composite", "Projection quality": "CONTEXTUAL",
         "Data status": "COMPOSITE"},
        {"Player ID": "p1", "Player": "Player One", "Team": "BOS",
         "Opponent": "NYK", "Market": "PA", "Projection": 26.0,
         "Fair line": 26.0, "Model note": "composite", "Projection quality": "CONTEXTUAL",
         "Data status": "COMPOSITE"},
    ])
    return offense, defense, projections


def test_direct_matchups_summarize_actual_historical_defender_with_sample_gate():
    summary, details = summarize_player_defenders(matchup_rows(), roster())
    assert len(summary) == 1
    row = summary.iloc[0]
    assert row["PLAYER_ID"] == "p1"
    assert row["Historical top defender"] == "Top Defender"
    assert row["Historical matchup minutes"] == pytest.approx(25.5)
    assert row["Historical matchup possessions"] == 30
    assert row["Historical matchup FG%"] == 40.0
    assert "NOT A PROJECTED DEFENDER ASSIGNMENT" in row["Historical matchup status"]
    assert len(details) == 2


def test_ambiguous_offensive_player_identity_is_not_guessed():
    duplicate_roster = pd.concat([roster(), roster().iloc[[0]]], ignore_index=True)
    summary, details = summarize_player_defenders(matchup_rows(), duplicate_roster)
    assert summary.empty
    assert details.empty


def test_synergy_playtype_factor_is_shrunk_and_uses_player_mix():
    offense, defense, projections = playtype_inputs()
    summary = summarize_playtype_matchups(offense, defense, projections)
    assert len(summary) == 1
    row = summary.iloc[0]
    assert row["Playtype coverage"] == 3
    assert row["Playtype matchup raw ratio"] > 1
    assert 1.0 < row["Playtype matchup factor"] <= 1.02
    assert "PRBallHandler" in row["Playtype coverage list"]


def test_playtype_enrichment_changes_pts_and_rebuilds_composites_only():
    offense, defense, projections = playtype_inputs()
    playtype = summarize_playtype_matchups(offense, defense, projections)
    defenders, _ = summarize_player_defenders(matchup_rows(), roster())
    enriched, meta = apply_matchup_enrichment(projections, defenders, playtype)
    rows = {r["Market"]: r for _, r in enriched.iterrows()}
    assert rows["PTS"]["Projection"] > 20.0
    assert rows["REB"]["Projection"] == 5.0
    assert rows["AST"]["Projection"] == 6.0
    assert rows["PRA"]["Projection"] == pytest.approx(
        rows["PTS"]["Projection"] + rows["REB"]["Projection"] + rows["AST"]["Projection"]
    )
    assert rows["PR"]["Projection"] == pytest.approx(rows["PTS"]["Projection"] + 5.0)
    assert rows["PA"]["Projection"] == pytest.approx(rows["PTS"]["Projection"] + 6.0)
    assert rows["PTS"]["Historical top defender"] == "Top Defender"
    assert rows["PTS"]["Playtype matchup status"].startswith("APPLIED")
    assert meta["defender_players"] == 1
    assert meta["playtype_players"] == 1


def test_playtype_adjustment_is_skipped_when_coverage_is_insufficient():
    offense, defense, projections = playtype_inputs()
    offense = offense.iloc[:2]
    summary = summarize_playtype_matchups(offense, defense, projections)
    assert summary.empty
    enriched, meta = apply_matchup_enrichment(projections, None, summary)
    pts = enriched[enriched["Market"] == "PTS"].iloc[0]
    assert pts["Projection"] == 20.0
    assert meta["pts_adjusted"] == 0



def test_multi_row_synergy_player_data_is_matched_once_then_rekeyed():
    offense = pd.DataFrame([
        {"PLAYER_ID": 1630559, "PLAYER_NAME": "Player One",
         "TEAM_ABBREVIATION": "BOS", "PLAY_TYPE": play, "POSS": 25,
         "POSS_PCT": 0.25}
        for play in ("PRBallHandler", "PRRollman", "Transition")
    ])
    matched, report = match_playtype_players_to_espn(roster(), offense)
    assert len(matched) == 3
    assert set(matched["PLAYER_ID"]) == {"p1"}
    assert report["matched"] == 1
    assert set(matched["PLAY_TYPE"]) == {"PRBallHandler", "PRRollman", "Transition"}


def test_multi_row_synergy_identity_does_not_guess_ambiguous_roster_player():
    duplicate_roster = pd.concat([roster(), roster().iloc[[0]]], ignore_index=True)
    offense = pd.DataFrame([
        {"PLAYER_ID": 1630559, "PLAYER_NAME": "Player One",
         "TEAM_ABBREVIATION": "BOS", "PLAY_TYPE": play, "POSS": 25,
         "POSS_PCT": 0.25}
        for play in ("PRBallHandler", "PRRollman", "Transition")
    ])
    matched, report = match_playtype_players_to_espn(duplicate_roster, offense)
    assert matched.empty
    assert report["matched"] == 0
