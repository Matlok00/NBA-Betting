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



def test_parse_espn_alternate_schema_and_metric_aliases():
    payload = {
        "results": {
            "splits": {
                "categories": [
                    {"stats": [
                        {"name": "paceFactor", "displayName": "Pace Factor",
                         "per_game_value": "99.4"},
                        {"name": "defensiveEfficiency", "display_name": "Defensive Efficiency",
                         "per_game_display_value": "111.8"},
                        {"name": "pointsAgainst", "perGameDisplayValue": "108.2"},
                    ]}
                ]
            }
        }
    }
    team, opponent = parse_espn_team_context(payload, "DEN")
    assert team["PACE"] == pytest.approx(99.4)
    assert team["DEF_RATING"] == pytest.approx(111.8)
    assert opponent["OPP_PTS"] == pytest.approx(108.2)


def test_parser_does_not_use_generic_display_value_as_per_game():
    payload = {"stats": [
        {"name": "pace", "value": 99.1, "displayValue": "99.1"},
        {"name": "pointsAgainst", "value": 800, "displayValue": "800"},
    ]}
    team, opponent = parse_espn_team_context(payload, "MIA")
    assert "PACE" not in team
    assert "OPP_PTS" not in opponent



def test_parse_espn_labeled_per_game_values_when_generic_value_is_only_field():
    payload = {"results": {"stats": {"categories": [{"stats": [
        {"name": "assistsPerGame", "displayName": "Assists Per Game", "value": 27.4},
        {"name": "blocksPerGame", "displayName": "Blocks Per Game", "value": 5.2},
        {"name": "averageFieldGoalsAttempted", "displayName": "Average Field Goals Attempted", "value": 88.1},
        {"name": "threePointFieldGoalsMadePerGame", "displayName": "3-Point Field Goals Made Per Game", "value": 14.2},
    ]}]}}}
    team, opponent = parse_espn_team_context(payload, "BOS")
    assert team["TEAM_AST"] == pytest.approx(27.4)
    assert team["TEAM_BLK"] == pytest.approx(5.2)
    assert team["TEAM_FGA"] == pytest.approx(88.1)
    assert team["TEAM_FG3M"] == pytest.approx(14.2)
    assert list(opponent) == ["TEAM_ABBREVIATION"]


def test_parse_espn_never_uses_generic_value_without_explicit_rate_label():
    payload = {"stats": [
        {"name": "assists", "displayName": "Assists", "value": 700},
        {"name": "rebounds", "displayName": "Rebounds", "value": 1200},
    ]}
    team, opponent = parse_espn_team_context(payload, "NYK")
    assert "TEAM_AST" not in team
    assert "TEAM_REB" not in team
