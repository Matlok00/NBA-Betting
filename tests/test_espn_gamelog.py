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
