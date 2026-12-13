import pandas as pd

from engine.position_defense import (
    normalize_position, build_position_defense_profile,
    attach_position_defense_context,
)


def test_normalize_position_accepts_espn_shapes_and_rejects_unknown():
    assert normalize_position({"abbreviation": "PG", "displayName": "Point Guard"}) == "PG"
    assert normalize_position("Center") == "C"
    assert normalize_position("Guard") is None


def sample_inputs():
    roster = pd.DataFrame([
        {"PLAYER_ID": "1", "POSITION": "C"},
        {"PLAYER_ID": "2", "POSITION": "C"},
        {"PLAYER_ID": "3", "POSITION": "C"},
        {"PLAYER_ID": "4", "POSITION": "PG"},
    ])
    rows = []
    for game in range(1, 7):
        for pid, pts, reb, ast in (("1", 20, 10, 2), ("2", 15, 8, 3), ("3", 12, 7, 1)):
            rows.append({
                "PLAYER_ID": pid, "EVENT_ID": f"DEN-{game}",
                "OPPONENT": "DEN", "PTS": pts, "REB": reb, "AST": ast,
                "FG3M": 1, "FGA": 12, "STL": 1, "BLK": 1,
            })
        rows.append({
            "PLAYER_ID": "4", "EVENT_ID": f"DEN-{game}",
            "OPPONENT": "DEN", "PTS": 10, "REB": 2, "AST": 8,
            "FG3M": 2, "FGA": 9, "STL": 2, "BLK": 0,
        })
    # Another opponent contributes to the same-position league baseline.
    for game in range(1, 7):
        rows.extend([
            {"PLAYER_ID": "1", "EVENT_ID": f"BOS-{game}", "OPPONENT": "BOS",
             "PTS": 10, "REB": 5, "AST": 1, "FG3M": 1, "FGA": 8, "STL": 1, "BLK": 0},
            {"PLAYER_ID": "4", "EVENT_ID": f"BOS-{game}", "OPPONENT": "BOS",
             "PTS": 8, "REB": 2, "AST": 4, "FG3M": 1, "FGA": 7, "STL": 1, "BLK": 0},
        ])
    return roster, pd.DataFrame(rows)


def test_position_defense_aggregates_team_game_allowed_and_uses_sample_gates():
    roster, logs = sample_inputs()
    profile, meta = build_position_defense_profile(logs, roster)
    den = profile[(profile["Opponent"] == "DEN") & (profile["Position"] == "C")].iloc[0]
    assert den["Team-games"] == 6
    assert den["Players"] == 3
    assert den["Observed REB/player-game"] == 8.333
    assert den["Status"] == "SUFFICIENT SLATE SAMPLE"
    assert meta["covered_rows"] >= 1


def test_position_defense_small_sample_is_not_promoted():
    roster, logs = sample_inputs()
    profile, _ = build_position_defense_profile(logs, roster, min_team_games=8)
    den = profile[(profile["Opponent"] == "DEN") & (profile["Position"] == "C")].iloc[0]
    assert den["Status"] == "INSUFFICIENT SAMPLE"


def test_attach_position_context_does_not_change_projection_value():
    roster, logs = sample_inputs()
    profile, _ = build_position_defense_profile(logs, roster)
    projections = pd.DataFrame([{
        "Player ID": "1", "Opponent": "DEN", "Market": "REB", "Projection": 9.5
    }])
    result = attach_position_defense_context(projections, roster, profile)
    assert result.iloc[0]["Projection"] == 9.5
    assert result.iloc[0]["Position"] == "C"
    assert result.iloc[0]["Position REB factor"] > 1


def test_position_profile_is_per_player_game_not_partial_roster_team_total():
    from tests.fixtures.defense_synthetic import make_full_league_defense_fixture

    roster, logs = make_full_league_defense_fixture()
    profile, meta = build_position_defense_profile(logs, roster, min_team_games=5, min_players=3)
    atl_center = profile[(profile["Opponent"] == "ATL") & (profile["Position"] == "C")].iloc[0]
    assert atl_center["Team-games"] == 8
    assert atl_center["Players"] == 24
    assert 10 <= atl_center["Observed REB/player-game"] <= 12
    assert "not full team totals" in meta["sample_scope"]



def test_position_profile_excludes_target_date_and_future_games():
    roster, logs = sample_inputs()
    logs["GAME_DATE"] = "2026-12-10"
    logs.loc[logs["EVENT_ID"].str.endswith("-6"), "GAME_DATE"] = "2026-12-13"
    profile, meta = build_position_defense_profile(
        logs, roster, as_of_date="2026-12-13"
    )
    den = profile[(profile["Opponent"] == "DEN") & (profile["Position"] == "C")].iloc[0]
    assert den["Team-games"] == 5
    assert meta["as_of_date_exclusive"] == "2026-12-13"


def test_position_profile_requires_game_date_for_as_of_filter():
    roster, logs = sample_inputs()
    profile, meta = build_position_defense_profile(
        logs, roster, as_of_date="2026-12-13"
    )
    assert profile.empty
    assert "GAME_DATE required" in meta["errors"][0]
