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



def test_parse_pbpstats_opponent_totals_normalizes_full_market_defense():
    import pandas as pd
    from engine.pbpstats_context import parse_pbpstats_opponent_totals

    team_stats = pd.DataFrame([
        {"TEAM_ABBREVIATION": "BOS", "PACE": 100.0},
        {"TEAM_ABBREVIATION": "LAL", "PACE": 98.0},
    ])
    payload = {"multi_row_table_data": [
        {
            "TeamAbbreviation": "BOS", "GamesPlayed": 70, "OffPoss": 7000,
            "Points": 7700, "Rebounds": 3150, "Assists": 2100,
            "FG3M": 980, "FG3A": 2800, "FG2M": 1800, "FG2A": 3500,
            "Steals": 700, "Blocks": 350, "Turnovers": 1050,
            "OffRebounds": 700, "DefRebounds": 2450, "FTA": 1400,
            "PtsPutbacks": 350, "SecondChancePoints": 700,
        },
        {"TeamAbbreviation": "LAL", "GamesPlayed": 70, "OffPoss": 6800, "Points": 7000},
        {"TeamAbbreviation": "XYZ", "OffPoss": 7000, "Points": 7700},
    ]}
    frame, meta = parse_pbpstats_opponent_totals(payload, team_stats, ["BOS", "LAL"])
    bos = frame.loc[frame.TEAM_ABBREVIATION == "BOS"].iloc[0]
    assert bos["OPP_PTS"] == pytest.approx(110.0)
    assert bos["OPP_REB"] == pytest.approx(45.0)
    assert bos["OPP_AST"] == pytest.approx(30.0)
    assert bos["OPP_FGA"] == pytest.approx(90.0)
    assert bos["OPP_FG3M"] == pytest.approx(14.0)
    assert bos["OPP_STL"] == pytest.approx(10.0)
    assert bos["OPP_BLK"] == pytest.approx(5.0)
    assert bos["OPP_TOV"] == pytest.approx(15.0)
    assert bos["OPP_OREB"] == pytest.approx(10.0)
    assert bos["OPP_DREB"] == pytest.approx(35.0)
    assert bos["OPP_FTA"] == pytest.approx(20.0)
    assert meta["received_teams"] == 2


def test_pbpstats_opponent_totals_uses_games_played_without_pace():
    import pandas as pd
    from engine.pbpstats_context import parse_pbpstats_opponent_totals

    payload = {"multi_row_table_data": [
        {"TeamAbbreviation": "BOS", "GamesPlayed": 70, "OffPoss": 7000,
         "Points": 7700, "Rebounds": 3150, "Assists": 2100},
        {"TeamAbbreviation": "LAL", "GamesPlayed": 0, "OffPoss": 0, "Points": 7000},
    ]}
    frame, meta = parse_pbpstats_opponent_totals(
        payload, pd.DataFrame([{"TEAM_ABBREVIATION": "BOS", "PACE": None}]), ["BOS", "LAL"]
    )
    bos = frame.loc[frame.TEAM_ABBREVIATION == "BOS"].iloc[0]
    assert bos["OPP_PTS"] == pytest.approx(110.0)
    assert bos["OPP_REB"] == pytest.approx(45.0)
    assert bos["OPP_AST"] == pytest.approx(30.0)
    assert bos["OPP_PACE"] == pytest.approx(100.0)
    assert bos["OPPONENT_STATS_DENOMINATOR"] == "GamesPlayed"
    assert meta["received_teams"] == 1
    assert meta["teams_with_games_played"] == 1


def test_pbpstats_opponent_totals_does_not_infer_unknown_or_invalid_columns():
    import pandas as pd
    from engine.pbpstats_context import parse_pbpstats_opponent_totals

    payload = {"multi_row_table_data": [
        {"TeamAbbreviation": "BOS", "OffPoss": 7000, "MysteryMetric": 999999},
    ]}
    frame, meta = parse_pbpstats_opponent_totals(
        payload, pd.DataFrame([{"TEAM_ABBREVIATION": "BOS", "PACE": 100.0}]), ["BOS"]
    )
    assert frame.empty
    assert meta["recognized_provider_fields"] == []
    assert meta["output_metrics"] == []


def test_pbpstats_opponent_totals_keeps_verified_pace_fallback_when_games_missing():
    import pandas as pd
    from engine.pbpstats_context import parse_pbpstats_opponent_totals

    payload = {"multi_row_table_data": [
        {"TeamAbbreviation": "BOS", "OffPoss": 7000, "Points": 7700, "Rebounds": 3150},
    ]}
    frame, meta = parse_pbpstats_opponent_totals(
        payload, pd.DataFrame([{"TEAM_ABBREVIATION": "BOS", "PACE": 100.0}]), ["BOS"]
    )
    bos = frame.iloc[0]
    assert bos["OPP_PTS"] == pytest.approx(110.0)
    assert bos["OPP_REB"] == pytest.approx(45.0)
    assert bos["OPPONENT_STATS_DENOMINATOR"] == "OffPoss × verified PACE"
    assert meta["teams_with_possession_fallback"] == 1



def test_pbpstats_team_context_outage_is_not_cached(monkeypatch):
    import requests
    from engine import pbpstats_context

    calls = {"count": 0}

    def fail(*args, **kwargs):
        calls["count"] += 1
        raise requests.exceptions.ReadTimeout("temporary outage")

    monkeypatch.setattr(pbpstats_context.requests, "get", fail)
    for _ in range(2):
        team, opponent, meta = pbpstats_context.fetch_pbpstats_team_context(
            "2099-retry-test", ["BOS"], timeout_seconds=3
        )
        assert team.empty and opponent.empty
        assert meta["status"] == "UNAVAILABLE"
        assert meta["retryable"] is True
    assert calls["count"] == 4  # Team + Opponent request retried on both invocations.


def test_pbpstats_opponent_totals_outage_is_not_cached(monkeypatch):
    import requests
    import pandas as pd
    from engine import pbpstats_context

    calls = {"count": 0}

    def fail(*args, **kwargs):
        calls["count"] += 1
        raise requests.exceptions.ReadTimeout("temporary outage")

    monkeypatch.setattr(pbpstats_context.requests, "get", fail)
    for _ in range(2):
        frame, meta = pbpstats_context.fetch_pbpstats_opponent_totals(
            "2099-retry-test", pd.DataFrame(), ["BOS"], timeout_seconds=3
        )
        assert frame.empty
        assert meta["status"] == "UNAVAILABLE"
        assert meta["retryable"] is True
    assert calls["count"] == 2
