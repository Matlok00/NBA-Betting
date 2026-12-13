import pandas as pd

from engine import sources


def test_season_matchup_adapter_fetches_both_team_ids_and_keeps_matchup_fields(monkeypatch):
    captured = {}

    def fake_frames(endpoint_class, **kwargs):
        captured.update(kwargs)
        return [pd.DataFrame([{
            "OFF_PLAYER_ID": 1, "OFF_PLAYER_NAME": "Offensive Player",
            "DEF_PLAYER_ID": 2, "DEF_PLAYER_NAME": "Defender",
            "GP": 5, "MATCHUP_MIN": "12:30", "PARTIAL_POSS": 20,
            "MATCHUP_FGM": 4, "MATCHUP_FGA": 10,
            "MATCHUP_FG_PCT": 0.4, "MATCHUP_FG3M": 1,
            "MATCHUP_FG3A": 3, "MATCHUP_FG3_PCT": 0.333,
        }])]

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_season_matchups.clear()
    result = sources.fetch_nba_season_matchups((("BOS", "NYK"),), "2026-27")
    assert captured["off_team_id_nullable"] == 1610612738
    assert captured["def_team_id_nullable"] == 1610612752
    assert captured["season"] == "2026-27"
    assert result.iloc[0]["OFF_TEAM_ABBREVIATION"] == "BOS"
    assert result.iloc[0]["DEF_TEAM_ABBREVIATION"] == "NYK"
    assert result.iloc[0]["MATCHUP_MIN"] == "12:30"
    assert result.attrs["status"] == "OK"


def test_season_matchup_adapter_returns_partial_data_on_one_failed_pair(monkeypatch):
    def fake_frames(endpoint_class, **kwargs):
        if kwargs["off_team_id_nullable"] == 1610612738:
            return [pd.DataFrame([{
                "OFF_PLAYER_ID": 1, "OFF_PLAYER_NAME": "Offensive Player",
                "DEF_PLAYER_ID": 2, "DEF_PLAYER_NAME": "Defender",
                "GP": 5, "MATCHUP_MIN": 12.5, "PARTIAL_POSS": 20,
            }])]
        raise RuntimeError("blocked")

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_season_matchups.clear()
    result = sources.fetch_nba_season_matchups(
        (("BOS", "NYK"), ("NYK", "BOS")), "2026-27", budget_seconds=5
    )
    assert len(result) == 1
    assert result.attrs["status"] == "PARTIAL"
    assert result.attrs["received_pairs"] == 1


def test_synergy_adapter_separates_player_offense_and_team_defense(monkeypatch):
    def fake_frames(endpoint_class, **kwargs):
        play = kwargs["play_type_nullable"]
        if kwargs["player_or_team_abbreviation"] == "P":
            frame = pd.DataFrame([{
                "PLAYER_ID": 1, "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
                "PLAY_TYPE": play, "TYPE_GROUPING": "offensive", "GP": 20,
                "POSS": 40, "PPP": 1.1, "POSS_PCT": 0.25,
                "PTS": 44, "FGA": 35, "FGM": 18, "FGMX": 17,
            }])
        else:
            frame = pd.DataFrame([{
                "TEAM_ID": 1610612738, "TEAM_NAME": "Boston Celtics",
                "TEAM_ABBREVIATION": "BOS", "PLAY_TYPE": play,
                "TYPE_GROUPING": "defensive", "GP": 20,
                "POSS": 100, "PPP": 1.0, "POSS_PCT": 0.25,
                "PTS": 100, "FGA": 90, "FGM": 40, "FGMX": 50,
            }])
        return [frame]

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_playtype_context.clear()
    result = sources.fetch_nba_playtype_context(
        "2026-27", play_types=("PRBallHandler",), budget_seconds=5
    )
    assert len(result["player_offense"]) == 1
    assert len(result["team_defense"]) == 1
    assert result["player_offense"].iloc[0]["TYPE_GROUPING"] == "offensive"
    assert result["team_defense"].iloc[0]["TYPE_GROUPING"] == "defensive"
    assert result["meta"]["status"] == "OK"
    assert result["meta"]["received"] == 2


def test_synergy_adapter_keeps_partial_data_when_one_group_fails(monkeypatch):
    def fake_frames(endpoint_class, **kwargs):
        if kwargs["player_or_team_abbreviation"] == "P":
            return [pd.DataFrame([{
                "PLAYER_ID": 1, "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
                "PLAY_TYPE": "PRBallHandler", "TYPE_GROUPING": "offensive", "GP": 20,
                "POSS": 40, "PPP": 1.1, "POSS_PCT": 0.25,
            }])]
        raise RuntimeError("blocked")

    monkeypatch.setattr(sources, "_nba_stats_frames", fake_frames)
    sources.fetch_nba_playtype_context.clear()
    result = sources.fetch_nba_playtype_context(
        "2026-27", play_types=("PRBallHandler",), budget_seconds=5
    )
    assert len(result["player_offense"]) == 1
    assert result["team_defense"].empty
    assert result["meta"]["status"] == "PARTIAL"
