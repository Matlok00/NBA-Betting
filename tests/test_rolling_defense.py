import pandas as pd

from engine.rolling_defense import (
    build_rolling_archetype_defense_profile,
    attach_rolling_archetype_defense_context,
)
from tests.fixtures.defense_synthetic import make_full_league_defense_fixture


def test_rolling_profile_uses_only_pre_date_games_and_finds_matchup_signal():
    roster, logs = make_full_league_defense_fixture()
    # Append a deliberately extreme future game; it must not enter the profile.
    future = logs.iloc[[0]].copy()
    future["EVENT_ID"] = "FUTURE-ATL"
    future["GAME_DATE"] = "2026-12-20"
    future["OPPONENT"] = "ATL"
    future["REB"] = 100.0
    logs = pd.concat([logs, future], ignore_index=True)
    profile, meta = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=6,
        min_team_games=5, min_players=3
    )
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert atl["Recent REB raw factor"] > 1.15
    assert atl["Games in window"] == 6
    assert meta["future_rows_excluded"] == 1
    assert meta["as_of_date_exclusive"] == "2026-12-01"


def test_rolling_profile_limits_each_opponent_to_last_n_games():
    roster, logs = make_full_league_defense_fixture()
    profile, _ = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=3,
        min_team_games=2, min_players=3
    )
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert atl["Games in window"] == 3
    assert atl["Window start"] == "2026-11-06"
    assert atl["Window end"] == "2026-11-08"


def test_rolling_profile_rejects_missing_dates_and_does_not_guess():
    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_rolling_archetype_defense_profile(
        logs.drop(columns=["GAME_DATE"]), roster, as_of_date="2026-12-01"
    )
    assert profile.empty
    assert meta["status"] == "NO DATA"


def test_rolling_profile_requires_minimum_historical_sample():
    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=4,
        min_team_games=5, min_players=3
    )
    assert (profile["Status"] == "INSUFFICIENT MATCHUP SAMPLE").all()
    assert meta["covered_rows"] == 0


def test_attach_recent_defense_is_idempotent_and_does_not_change_projection():
    roster, logs = make_full_league_defense_fixture()
    profile, _ = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=6,
        min_team_games=5, min_players=3
    )
    role_rows = roster[["PLAYER_ID"]].copy()
    role_rows["Archetype"] = "RIM_PROTECTOR"
    target = pd.DataFrame([{
        "Player ID": "000402", "Opponent": "ATL", "Projection": 12.5
    }])
    first = attach_rolling_archetype_defense_context(target, role_rows, profile)
    second = attach_rolling_archetype_defense_context(first, role_rows, profile)
    assert first["Projection"].iloc[0] == 12.5
    assert second["Projection"].iloc[0] == 12.5
    assert first["Recent Archetype REB factor"].iloc[0] == second["Recent Archetype REB factor"].iloc[0]


def test_attach_recent_defense_reuses_existing_archetype_column():
    roster, logs = make_full_league_defense_fixture()
    profile, _ = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=6,
        min_team_games=5, min_players=3
    )
    target = pd.DataFrame([{
        "Player ID": "000402", "Opponent": "ATL",
        "Archetype": "RIM_PROTECTOR", "Projection": 12.5
    }])
    attached = attach_rolling_archetype_defense_context(
        target, roster.assign(Archetype="RIM_PROTECTOR"), profile
    )
    assert "Archetype" in attached.columns
    assert "Archetype_x" not in attached.columns
    assert "Archetype_y" not in attached.columns
    assert attached["Recent archetype defense status"].iloc[0] == "SUFFICIENT SAMPLE"



def test_recent_defense_requires_broad_league_baseline_coverage():
    roster, logs = make_full_league_defense_fixture()
    # Restrict the comparison baseline to four opponents while retaining
    # enough recent games and players against ATL itself.
    logs = logs[logs["OPPONENT"].isin(["ATL", "BOS", "BKN", "CHA"])].copy()
    profile, meta = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=6,
        min_team_games=5, min_players=3
    )
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert atl["Games in window"] == 6
    assert atl["Players"] == 3
    assert atl["Baseline opponents"] == 4
    assert atl["Status"] == "LIMITED LEAGUE BASELINE"
    assert meta["baseline_opponents_by_archetype"]["RIM_PROTECTOR"] == 4


def test_full_league_fixture_meets_baseline_coverage_gate():
    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_rolling_archetype_defense_profile(
        logs, roster, as_of_date="2026-12-01", window_games=6,
        min_team_games=5, min_players=3
    )
    atl = profile[(profile["Opponent"] == "ATL")
                  & (profile["Archetype"] == "RIM_PROTECTOR")].iloc[0]
    assert atl["Baseline opponents"] == 30
    assert atl["Status"] == "SUFFICIENT SAMPLE"
