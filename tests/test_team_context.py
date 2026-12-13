import pytest

from engine.team_context import parse_espn_team_context


def test_parse_only_explicit_per_game_team_and_opponent_metrics():
    payload = {
        "results": {
            "stats": {
                "categories": [
                    {
                        "name": "team",
                        "stats": [
                            {"name": "pace", "displayName": "Pace", "perGameValue": "98.7"},
                            {"name": "offensiveRating", "perGameValue": "115.2"},
                            {"name": "defensiveRating", "perGameValue": "112.4"},
                            {"name": "pointsAgainst", "perGameValue": "109.8"},
                            {"name": "reboundsAgainst", "perGameValue": "43.1"},
                        ],
                    }
                ]
            }
        }
    }
    team, opponent = parse_espn_team_context(payload, "BOS")
    assert team["TEAM_ABBREVIATION"] == "BOS"
    assert team["PACE"] == pytest.approx(98.7)
    assert team["OFF_RATING"] == pytest.approx(115.2)
    assert team["DEF_RATING"] == pytest.approx(112.4)
    assert opponent["OPP_PTS"] == pytest.approx(109.8)
    assert opponent["OPP_REB"] == pytest.approx(43.1)


def test_season_totals_are_not_mistaken_for_per_game_averages():
    payload = {
        "statistics": [
            {"name": "pointsAgainst", "value": 812, "displayValue": "812"},
            {"name": "pace", "value": 98.2},
        ]
    }
    team, opponent = parse_espn_team_context(payload, "NYK")
    assert "PACE" not in team
    assert "OPP_PTS" not in opponent


def test_unknown_or_missing_metrics_remain_missing():
    team, opponent = parse_espn_team_context(
        {"stats": [{"name": "randomMetric", "perGameValue": 12.0}]}, "LAL"
    )
    assert list(team) == ["TEAM_ABBREVIATION"]
    assert list(opponent) == ["TEAM_ABBREVIATION"]
