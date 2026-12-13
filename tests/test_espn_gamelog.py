import pandas as pd

from engine.sources import _parse_espn_gamelog_payload


def test_parse_espn_gamelog_builds_l5_and_l10_averages_and_skips_dnp():
    payload = {
        "labels": ["DATE", "OPP", "RESULT", "MIN", "FG", "3PT", "FT", "REB", "AST", "STL", "BLK", "PTS"],
        "events": [
            {"id": "g3", "date": "2026-12-12T00:00Z",
             "stats": ["36", "10-20", "3-8", "5-6", "8", "7", "2", "1", "28"]},
            {"id": "g2", "date": "2026-12-10T00:00Z",
             "stats": ["30", "8-16", "2-5", "4-4", "6", "5", "1", "0", "22"]},
            {"id": "g1", "date": "2026-12-08T00:00Z",
             "stats": ["0", "0-0", "0-0", "0-0", "0", "0", "0", "0", "0"]},
        ],
    }

    row5 = _parse_espn_gamelog_payload(payload, "123", "Test Player", "BOS", 5)
    row10 = _parse_espn_gamelog_payload(payload, "123", "Test Player", "BOS", 10)

    assert row5["PLAYER_ID"] == "123"
    assert row5["GP"] == 2
    assert row5["MIN"] == 33
    assert row5["PTS"] == 25
    assert row5["REB"] == 7
    assert row5["AST"] == 6
    assert row5["FG3M"] == 2.5
    assert row10 == row5


def test_parse_espn_gamelog_returns_no_data_for_empty_payload():
    assert _parse_espn_gamelog_payload(
        {"labels": ["MIN", "PTS"], "events": []}, "123", "Test Player", "BOS", 5
    ) is None



def test_parse_espn_gamelog_supports_minutes_with_seconds():
    payload = {
        "labels": ["DATE", "OPP", "RESULT", "MIN", "FG", "3PT", "FT", "REB", "AST", "STL", "BLK", "PTS"],
        "events": [{
            "id": "g1", "date": "2026-12-12T00:00Z",
            "stats": ["35:30", "9-18", "3-7", "4-4", "8", "6", "1", "1", "25"],
        }],
    }
    row = _parse_espn_gamelog_payload(payload, "123", "Test Player", "BOS", 5)
    assert row is not None
    assert row["MIN"] == 35.5
    assert row["PTS"] == 25



def test_tracking_source_merges_passing_and_rebounding_by_nba_player_id(monkeypatch):
    from engine import sources

    passing = pd.DataFrame([{
        "PLAYER_ID": 1, "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "GP": 20, "MIN": 34.0, "POTENTIAL_AST": 15.0, "AST": 8.5,
        "PASSES_MADE": 55.0,
    }])
    rebounding = pd.DataFrame([{
        "PLAYER_ID": 1, "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "GP": 19, "MIN": 33.5, "REB_CHANCES": 14.0, "REB": 7.0,
        "REB_CHANCE_PCT": 50.0, "OREB_CHANCES": 2.0, "DREB_CHANCES": 12.0,
    }])

    def fake_frames(endpoint_class, **kwargs):
        return [passing.copy() if kwargs["pt_measure_type"] == "Passing" else rebounding.copy()]

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_player_tracking_stats.clear()
    result = sources.fetch_nba_player_tracking_stats("2026-27")
    assert len(result) == 1
    row = result.iloc[0]
    assert row["POTENTIAL_AST"] == 15.0
    assert row["REB_CHANCES"] == 14.0
    assert row["TRACKING_GP_PASSING"] == 20
    assert row["TRACKING_GP_REBOUNDING"] == 19
    assert bool(row["TRACKING_PASSING_AVAILABLE"])
    assert bool(row["TRACKING_REBOUNDING_AVAILABLE"])


def test_tracking_source_returns_partial_measure_without_fabricating_other_data(monkeypatch):
    from engine import sources

    passing = pd.DataFrame([{
        "PLAYER_ID": 1, "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "GP": 20, "MIN": 34.0, "POTENTIAL_AST": 15.0, "AST": 8.5,
    }])

    def fake_frames(endpoint_class, **kwargs):
        if kwargs["pt_measure_type"] == "Passing":
            return [passing.copy()]
        raise RuntimeError("blocked")

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_player_tracking_stats.clear()
    result = sources.fetch_nba_player_tracking_stats("2026-27")
    assert len(result) == 1
    assert bool(result.iloc[0]["TRACKING_PASSING_AVAILABLE"])
    assert not bool(result.iloc[0]["TRACKING_REBOUNDING_AVAILABLE"])
    assert pd.isna(result.iloc[0].get("REB_CHANCES"))
