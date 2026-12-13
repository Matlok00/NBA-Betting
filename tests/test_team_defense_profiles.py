import pandas as pd
import pytest

from engine.team_defense_profiles import build_team_defense_profile


def sample_totals():
    rows = []
    for i, team in enumerate(["BOS", "LAL", "DEN", "NYK", "MIA", "ATL"]):
        rows.append({
            "TEAM_ABBREVIATION": team,
            "OPPONENT_STATS_GAMES_PLAYED": 20 + i,
            "OPPONENT_STATS_DENOMINATOR": "GamesPlayed",
            "OPP_PACE": 100.0,
            "OPP_PTS": 110.0 + (10 if team == "ATL" else 0),
            "OPP_REB": 44.0 + (8 if team == "ATL" else 0),
            "OPP_AST": 25.0,
            "OPP_FG3M": 13.0,
            "OPP_FG3A": 36.0,
            "OPP_FGA": 88.0,
            "OPP_STL": 7.0,
            "OPP_BLK": 5.0,
            "OPP_TOV": 14.0,
        })
    return pd.DataFrame(rows)


def sample_team_stats():
    return pd.DataFrame([
        {"TEAM_ABBREVIATION": team, "PACE": 100.0}
        for team in ["BOS", "LAL", "DEN", "NYK", "MIA", "ATL"]
    ])


def test_build_team_defense_profile_detects_market_specific_weakness():
    profile, meta = build_team_defense_profile(sample_totals(), sample_team_stats())
    atl_reb = profile[(profile["Opponent"] == "ATL") & (profile["Market"] == "REB")].iloc[0]
    atl_pts = profile[(profile["Opponent"] == "ATL") & (profile["Market"] == "PTS")].iloc[0]
    assert atl_reb["Raw defense factor"] > 1.0
    assert atl_pts["Raw defense factor"] > 1.0
    assert atl_reb["Shrunk defense factor"] > 1.0
    assert meta["projection_adjustment"] is False
    assert meta["backtest_eligible"] is False


def test_team_defense_profile_is_pace_normalized():
    totals = sample_totals()
    totals.loc[totals["TEAM_ABBREVIATION"] == "ATL", "OPP_PACE"] = 110.0
    totals.loc[totals["TEAM_ABBREVIATION"] == "ATL", "OPP_PTS"] = 121.0
    profile, _ = build_team_defense_profile(totals, sample_team_stats())
    atl = profile[(profile["Opponent"] == "ATL") & (profile["Market"] == "PTS")].iloc[0]
    assert atl["Pace-normalized allowed"] == pytest.approx(110.0)


def test_team_defense_profile_rejects_missing_provider_games_played():
    totals = sample_totals().drop(columns=["OPPONENT_STATS_GAMES_PLAYED"])
    profile, meta = build_team_defense_profile(totals, sample_team_stats())
    assert profile.empty
    assert meta["status"] == "SCHEMA MISMATCH"


def test_team_defense_profile_rejects_small_samples():
    totals = sample_totals()
    totals["OPPONENT_STATS_GAMES_PLAYED"] = 4
    profile, meta = build_team_defense_profile(totals, sample_team_stats())
    assert profile.empty
    assert meta["status"] == "NO QUALIFIED SAMPLE"


def test_team_defense_profile_marks_snapshot_not_historical():
    profile, meta = build_team_defense_profile(sample_totals(), sample_team_stats())
    assert profile["Status"].str.contains("SNAPSHOT").all()
    assert "NOT HISTORICAL AS-OF" in meta["time_scope"]


def test_team_defense_profile_caps_and_shrinks_extreme_factor():
    totals = sample_totals()
    totals.loc[totals["TEAM_ABBREVIATION"] == "ATL", "OPP_REB"] = 100.0
    profile, _ = build_team_defense_profile(totals, sample_team_stats())
    atl = profile[(profile["Opponent"] == "ATL") & (profile["Market"] == "REB")].iloc[0]
    assert atl["Raw defense factor"] <= 1.25
    assert atl["Shrunk defense factor"] <= 1.05



def test_team_defense_profile_ranks_weaknesses_by_market():
    totals = sample_totals()
    # Give the profile full 20-team coverage so strength/weakness labels are allowed.
    teams = [f"T{i:02d}" for i in range(20)]
    extra = pd.DataFrame([{
        "TEAM_ABBREVIATION": team,
        "OPPONENT_STATS_GAMES_PLAYED": 25,
        "OPPONENT_STATS_DENOMINATOR": "GamesPlayed",
        "OPP_PACE": 100.0,
        "OPP_PTS": 110.0,
        "OPP_REB": 44.0,
    } for team in teams])
    totals = pd.concat([totals, extra], ignore_index=True)
    stats = pd.DataFrame([
        {"TEAM_ABBREVIATION": team, "PACE": 100.0}
        for team in list(totals["TEAM_ABBREVIATION"])
    ])
    profile, meta = build_team_defense_profile(totals, stats)
    atl = profile[(profile["Opponent"] == "ATL") & (profile["Market"] == "REB")].iloc[0]
    assert atl["Defense rank"] == 1
    assert atl["Defense label"] == "WEAKNESS"
    assert meta["league_coverage_by_market"]["REB"] == 26


def test_small_league_coverage_does_not_claim_weakness_or_strength():
    profile, _ = build_team_defense_profile(sample_totals(), sample_team_stats())
    assert profile["Defense label"].str.contains("LIMITED LEAGUE COVERAGE").all()



def test_zero_league_baseline_does_not_crash_or_claim_a_weakness():
    totals = sample_totals()
    totals["OPP_STL"] = 0.0
    profile, _ = build_team_defense_profile(totals, sample_team_stats())
    steals = profile[profile["Market"] == "STL"]
    assert steals["Raw defense factor"].eq(1.0).all()
    assert steals["Defense label"].eq("NO LEAGUE BASELINE").all()


def test_team_defense_profile_excludes_conflicting_duplicate_team_rows():
    totals = sample_totals()
    duplicate = totals[totals["TEAM_ABBREVIATION"] == "ATL"].copy()
    duplicate["OPP_REB"] = 999.0
    totals = pd.concat([totals, duplicate], ignore_index=True)
    profile, meta = build_team_defense_profile(totals, sample_team_stats())
    assert "ATL" in meta["conflicting_duplicate_teams"]
    assert "ATL" not in set(profile["Opponent"])


def test_team_defense_profile_rejects_unverified_denominator():
    totals = sample_totals()
    totals.loc[totals["TEAM_ABBREVIATION"] == "ATL", "OPPONENT_STATS_DENOMINATOR"] = "UNKNOWN"
    profile, meta = build_team_defense_profile(totals, sample_team_stats())
    assert "ATL" in meta["invalid_denominator_teams"]
    assert "ATL" not in set(profile["Opponent"])


def test_team_defense_profile_rejects_missing_denominator_schema():
    totals = sample_totals().drop(columns=["OPPONENT_STATS_DENOMINATOR"])
    profile, meta = build_team_defense_profile(totals, sample_team_stats())
    assert profile.empty
    assert meta["status"] == "SCHEMA MISMATCH"
