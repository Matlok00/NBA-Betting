import pandas as pd
from engine.data_quality import validate_player_roster


def test_roster_validation_drops_invalid_duplicate_and_unexpected_records():
    players = pd.DataFrame([
        {"PLAYER_ID": "1", "PLAYER_NAME": "A", "TEAM_ABBREVIATION": "LAL", "MIN": 30},
        {"PLAYER_ID": "2", "PLAYER_NAME": "B", "TEAM_ABBREVIATION": "DEN", "MIN": 28},
        {"PLAYER_ID": "2", "PLAYER_NAME": "B duplicate", "TEAM_ABBREVIATION": "DEN", "MIN": 28},
        {"PLAYER_ID": "3", "PLAYER_NAME": "C", "TEAM_ABBREVIATION": "BOS", "MIN": 20},
        {"PLAYER_ID": "", "PLAYER_NAME": "No ID", "TEAM_ABBREVIATION": "LAL", "MIN": 10},
    ])
    clean, report = validate_player_roster(players, ["LAL", "DEN"])
    assert set(clean["PLAYER_ID"]) == {"1"}
    assert report["duplicate_ids"] == 1 and report["invalid_ids"] == 1
    assert report["unexpected_teams"] == ["BOS"]
    assert report["unexpected_rows_dropped"] == 1
    assert report["missing_teams"] == ["DEN"]
    assert report["rows_dropped"] == 4


def test_roster_validation_normalizes_aliases_and_keeps_complete_slate():
    players = pd.DataFrame([
        {"PLAYER_ID": "1", "PLAYER_NAME": "A", "TEAM_ABBREVIATION": "NO", "MIN": 30, "PTS": 20, "REB": 5, "AST": 4},
        {"PLAYER_ID": "2", "PLAYER_NAME": "B", "TEAM_ABBREVIATION": "WSH", "MIN": 28, "PTS": 18, "REB": 4, "AST": 6},
    ])
    clean, report = validate_player_roster(players, ["NOP", "WAS"])
    assert set(clean["TEAM_ABBREVIATION"]) == {"NOP", "WAS"}
    assert report["missing_teams"] == [] and report["rows_dropped"] == 0
    assert report["missing_core_values"] == 0


def test_empty_roster_reports_all_slate_teams_missing():
    clean, report = validate_player_roster(pd.DataFrame(), ["LAL", "DEN"])
    assert clean.empty and report["missing_teams"] == ["DEN", "LAL"]



def test_roster_validation_rejects_literal_null_player_ids():
    players = pd.DataFrame([
        {"PLAYER_ID": "nan", "PLAYER_NAME": "Null text", "TEAM_ABBREVIATION": "LAL"},
        {"PLAYER_ID": "None", "PLAYER_NAME": "None text", "TEAM_ABBREVIATION": "LAL"},
        {"PLAYER_ID": "<NA>", "PLAYER_NAME": "NA text", "TEAM_ABBREVIATION": "DEN"},
        {"PLAYER_ID": "10", "PLAYER_NAME": "Valid", "TEAM_ABBREVIATION": "LAL"},
    ])
    clean, report = validate_player_roster(players, ["LAL", "DEN"])
    assert clean["PLAYER_ID"].tolist() == ["10"]
    assert report["invalid_ids"] == 3
    assert report["rows_dropped"] == 3
    assert report["missing_teams"] == ["DEN"]


def test_roster_validation_rejects_null_like_team_identity():
    import numpy as np

    players = pd.DataFrame([
        {"PLAYER_ID": "1", "PLAYER_NAME": "Valid", "TEAM_ABBREVIATION": "LAL"},
        {"PLAYER_ID": "2", "PLAYER_NAME": "Pandas NA", "TEAM_ABBREVIATION": pd.NA},
        {"PLAYER_ID": "3", "PLAYER_NAME": "Numpy NaN", "TEAM_ABBREVIATION": np.nan},
        {"PLAYER_ID": "4", "PLAYER_NAME": "Null token", "TEAM_ABBREVIATION": " null "},
    ])
    clean, report = validate_player_roster(players, ["LAL"])
    assert clean["PLAYER_ID"].tolist() == ["1"]
    assert report["invalid_ids"] == 3
    assert report["rows_dropped"] == 3
    assert report["unexpected_teams"] == []
