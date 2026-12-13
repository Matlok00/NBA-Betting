import pytest

from engine.pbpstats_context import parse_pbpstats_team_context


def test_parse_pbpstats_team_and_opponent_context():
    team_payload = {"results": [
        {"team_id": "1610612738", "team_name": "BOS", "ppp": 1.16, "spp": 14.4},
        {"team_id": "1610612747", "team_name": "LAL", "ppp": 1.12, "spp": 15.0},
    ]}
    opponent_payload = {"results": [
        {"team_id": "1610612738", "team_name": "BOS", "ppp": 1.08, "spp": 14.5},
        {"team_id": "1610612747", "team_name": "LAL", "ppp": 1.10, "spp": 15.0},
    ]}

    team, opponent = parse_pbpstats_team_context(
        team_payload, opponent_payload, ["BOS", "LAL"]
    )
    bos_pace = 1440 / 14.4
    assert team.loc[team.TEAM_ABBREVIATION == "BOS", "PACE"].iloc[0] == pytest.approx(bos_pace)
    assert team.loc[team.TEAM_ABBREVIATION == "BOS", "OFF_RATING"].iloc[0] == pytest.approx(116.0)
    bos_opp = opponent.loc[opponent.TEAM_ABBREVIATION == "BOS"].iloc[0]
    assert bos_opp["DEF_RATING"] == pytest.approx(108.0)
    assert bos_opp["OPP_PTS"] == pytest.approx(1.08 * bos_pace)


def test_pbpstats_parser_filters_unrequested_teams_and_invalid_values():
    team_payload = {"results": [
        {"team_name": "BOS", "ppp": 1.1, "spp": 14.0},
        {"team_name": "LAL", "ppp": 1.1, "spp": 14.0},
        {"team_name": "XYZ", "ppp": 1.1, "spp": 14.0},
        {"team_name": "NYK", "ppp": 9.0, "spp": 1.0},
    ]}
    opponent_payload = {"results": [
        {"team_name": "BOS", "ppp": 1.05, "spp": 14.0},
        {"team_name": "XYZ", "ppp": 1.05, "spp": 14.0},
    ]}
    team, opponent = parse_pbpstats_team_context(
        team_payload, opponent_payload, ["BOS"]
    )
    assert team["TEAM_ABBREVIATION"].tolist() == ["BOS"]
    assert opponent["TEAM_ABBREVIATION"].tolist() == ["BOS"]
    assert "PACE" not in team.columns or team["PACE"].notna().all()


def test_pbpstats_parser_does_not_invent_values_from_missing_fields():
    team, opponent = parse_pbpstats_team_context(
        {"results": [{"team_name": "BOS", "ppp": None, "spp": None}]},
        {"results": [{"team_name": "BOS", "ppp": None, "spp": None}]},
        ["BOS"],
    )
    assert team.empty
    assert opponent.empty
