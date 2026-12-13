import pandas as pd

from engine.defensive_profiles import (
    classify_archetype, build_archetype_defense_profile, build_player_archetype_map,
)
from tests.fixtures.defense_synthetic import make_full_league_defense_fixture, ROLES


def test_synthetic_corpus_covers_all_30_teams_and_five_archetypes():
    roster, logs = make_full_league_defense_fixture()
    assert roster["TEAM_ABBREVIATION"].nunique() == 30
    assert roster["PLAYER_ID"].nunique() == 450
    assert len(logs) == 3600
    assert set(roster["POSITION"]) == {"PG", "SG", "SF", "PF", "C"}


def test_archetype_classifier_identifies_five_roles_and_unknown():
    expected = {
        "PRIMARY_CREATOR": {"AST": 8, "FGA": 17, "FG3A": 6, "FTA": 5, "REB": 4, "BLK": .2, "GP": 20},
        "PERIMETER_SHOOTER": {"AST": 2, "FGA": 15, "FG3A": 8, "FTA": 2, "REB": 4, "BLK": .2, "GP": 20},
        "RIM_ATTACKER": {"AST": 3, "FGA": 14, "FG3A": 3, "FTA": 6, "REB": 6, "BLK": .5, "GP": 20},
        "REBOUNDER": {"AST": 2, "FGA": 10, "FG3A": 3, "FTA": 2, "REB": 10, "BLK": .8, "GP": 20},
        "RIM_PROTECTOR": {"AST": 2, "FGA": 9, "FG3A": .2, "FTA": 4, "REB": 9, "BLK": 2, "GP": 20},
    }
    for role, stats in expected.items():
        assert classify_archetype(stats) == role
    assert classify_archetype({**expected["PRIMARY_CREATOR"], "GP": 2}) == "UNKNOWN"


def test_full_league_archetype_defense_finds_injected_matchup_signals():
    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", min_team_games=5, min_players=3
    )
    assert meta["status"] == "OK"
    assert meta["classified_players"] == 450
    atl_center = profile[(profile["Opponent"] == "ATL")
                         & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    atl_creator = profile[(profile["Opponent"] == "ATL")
                          & (profile["Archetype"] == "PRIMARY_CREATOR")].iloc[0]
    assert atl_center["Archetype REB factor"] > 1.15
    assert atl_creator["AST factor"] < .85
    assert atl_center["Status"] == "SUFFICIENT SLATE SAMPLE"


def test_archetype_profile_excludes_target_date_and_future_games():
    roster, logs = make_full_league_defense_fixture()
    future = logs.copy()
    future["GAME_DATE"] = "2026-12-05"
    future["PLAYER_ID"] = "future-only"
    future["OPPONENT"] = "ATL"
    future["PTS"] = 999
    future["REB"] = 999
    roster = pd.concat([roster, pd.DataFrame([{
        "PLAYER_ID": "future-only", "TEAM_ABBREVIATION": "BOS", "POSITION": "C"
    }])], ignore_index=True)
    logs = pd.concat([logs, future], ignore_index=True)
    profile, meta = build_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", min_team_games=5, min_players=3
    )
    assert "future-only" not in build_player_archetype_map(
        logs, as_of_date="2026-12-01"
    )["PLAYER_ID"].tolist()
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert atl["Observed REB/player-game"] < 100
    assert meta["as_of_date_exclusive"] == "2026-12-01"


def test_small_samples_and_missing_dates_are_not_promoted():
    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_archetype_defense_profile(
        logs.iloc[:20], roster, as_of_date="2026-12-01", min_team_games=10, min_players=4
    )
    assert meta["status"] in {"PARTIAL", "NO DATA", "NO CLASSIFIABLE PLAYERS"}
    assert profile.empty or set(profile["Status"]) <= {"INSUFFICIENT SAMPLE"}
    no_dates = logs.drop(columns=["GAME_DATE"])
    result, no_date_meta = build_archetype_defense_profile(
        no_dates, roster, as_of_date="2026-12-01"
    )
    assert result.empty
    assert "GAME_DATE required" in no_date_meta["errors"][0]


def test_archetype_profile_is_per_player_game_not_false_team_total():
    roster, logs = make_full_league_defense_fixture()
    profile, _ = build_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01"
    )
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert 8 <= atl["Observed REB/player-game"] <= 12


def test_archetype_context_attaches_explainable_factors_without_changing_projection():
    from engine.defensive_profiles import attach_archetype_defense_context

    roster, logs = make_full_league_defense_fixture()
    role_map = build_player_archetype_map(logs, as_of_date="2026-12-01")
    roster = roster.merge(role_map, on="PLAYER_ID", how="left", validate="one_to_one")
    profile, _ = build_archetype_defense_profile(logs, roster, as_of_date="2026-12-01")
    player_id = "290400"  # WAS rim-protector vs ATL in the synthetic corpus
    projections = pd.DataFrame([{
        "Player ID": player_id, "Opponent": "ATL", "Market": "REB", "Projection": 9.5
    }])
    first = attach_archetype_defense_context(projections, roster, profile)
    second = attach_archetype_defense_context(first, roster, profile)
    assert first.iloc[0]["Archetype"] == "RIM_PROTECTOR"
    assert first.iloc[0]["Archetype REB factor"] > 1.15
    assert first.iloc[0]["Projection"] == 9.5
    assert second.iloc[0]["Projection"] == 9.5
    assert second.iloc[0]["Archetype REB factor"] == first.iloc[0]["Archetype REB factor"]


def test_archetype_classifier_fallback_is_explicit_two_way_wing():
    stats = {"AST": 2, "FGA": 10, "FG3A": 2, "FTA": 2,
             "REB": 5, "BLK": .5, "GP": 20}
    assert classify_archetype(stats) == "TWO_WAY_WING"


def test_static_synthetic_csv_corpus_matches_expected_scale():
    from pathlib import Path

    fixture_dir = Path(__file__).parent / "fixtures"
    roster = pd.read_csv(fixture_dir / "defense_synthetic_roster.csv")
    logs = pd.read_csv(fixture_dir / "defense_synthetic_gamelogs.csv")
    assert roster["TEAM_ABBREVIATION"].nunique() == 30
    assert roster["PLAYER_ID"].nunique() == 450
    assert logs["PLAYER_ID"].nunique() == 450
    assert len(logs) == 3600
    assert logs["EVENT_ID"].nunique() == 240


def test_missing_optional_stat_columns_fail_closed_without_crashing():
    roster, logs = make_full_league_defense_fixture()
    logs = logs.drop(columns=["FG3A", "FTA"])
    profile, meta = build_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01"
    )
    assert profile.empty
    assert meta["status"] == "NO CLASSIFIABLE PLAYERS"


def test_player_archetype_map_rejects_missing_event_identifier():
    roster, logs = make_full_league_defense_fixture()
    logs = logs.drop(columns=["EVENT_ID"])
    result = build_player_archetype_map(logs, as_of_date="2026-12-01")
    assert result.empty



def test_attach_archetype_context_uses_prefixed_factor_columns():
    roster, logs = make_full_league_defense_fixture()
    profile, _ = build_archetype_defense_profile(logs, roster, as_of_date="2026-12-20")
    roles = build_player_archetype_map(logs, as_of_date="2026-12-20")
    roster_with_roles = roster.merge(roles, on="PLAYER_ID", how="left")
    projections = pd.DataFrame([{
        "Player ID": str(roster.iloc[0]["PLAYER_ID"]),
        "Opponent": "ATL", "Market": "PTS", "Projection": 20.0,
    }])
    from engine.defensive_profiles import attach_archetype_defense_context
    result = attach_archetype_defense_context(projections, roster_with_roles, profile)
    assert "Archetype PTS factor" in result.columns
    assert "PTS factor" not in result.columns
