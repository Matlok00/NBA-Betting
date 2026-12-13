import pandas as pd

from engine.players import match_recent_to_espn
from engine.projections import build_player_projections


def espn_players():
    return pd.DataFrame([{
        "PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL", "GP": 20,
        "MIN": 34.0, "PTS": 24.0, "REB": 7.0, "AST": 8.0, "FGM": 9.0, "FGA": 18.0,
        "FG3M": 2.0, "FG3A": 5.5, "FTM": 4.0, "FTA": 5.5, "STL": 1.2, "BLK": 0.8,
    }])


def nba_recent(pid=2544, pts=30.0):
    return pd.DataFrame([{
        "PLAYER_ID": pid, "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL", "GP": 10,
        "MIN": 36.0, "PTS": pts, "REB": 8.0, "AST": 9.0, "FGM": 11.0, "FGA": 20.0,
        "FG3M": 3.0, "FG3A": 7.0, "FTM": 5.0, "FTA": 6.0, "STL": 1.5, "BLK": 1.0,
    }])


def team_stats():
    return pd.DataFrame([
        {"TEAM_ABBREVIATION": "LAL", "PACE": 104.0},
        {"TEAM_ABBREVIATION": "DEN", "PACE": 100.0},
        {"TEAM_ABBREVIATION": "BOS", "PACE": 96.0},
    ])


def opponent_stats():
    return pd.DataFrame([
        {"TEAM_ABBREVIATION": "DEN", "OPP_PTS": 125.0, "OPP_REB": 48.0, "OPP_AST": 29.0, "OPP_FG3M": 15.0},
        {"TEAM_ABBREVIATION": "BOS", "OPP_PTS": 105.0, "OPP_REB": 41.0, "OPP_AST": 22.0, "OPP_FG3M": 10.0},
        {"TEAM_ABBREVIATION": "LAL", "OPP_PTS": 115.0, "OPP_REB": 44.0, "OPP_AST": 25.0, "OPP_FG3M": 12.0},
    ])


def pts_row(df):
    return df[df["Market"] == "PTS"].iloc[0]


def test_unmatched_nba_ids_leave_recent_form_unused():
    # Original bug: NBA Stats ids never equal ESPN ids, so recent form was silently ignored.
    df = build_player_projections(espn_players(), recent_stats_10=nba_recent(), recent_stats_5=nba_recent(),
                                  opponent_by_team={"LAL": "DEN"})
    assert "SEASON BASELINE" in pts_row(df)["Data status"]


def test_recent_form_is_applied_after_player_matching():
    recent, report = match_recent_to_espn(espn_players(), nba_recent())
    assert report["matched"] == 1
    df = build_player_projections(espn_players(), recent_stats_10=recent, recent_stats_5=recent,
                                  opponent_by_team={"LAL": "DEN"})
    row = pts_row(df)
    assert "RECENT FORM BLENDED" in row["Data status"]
    assert row["Recent 10 avg"] == 30.0
    assert row["Player ID"] == "1966"
    assert row["Minutes confidence"] == "HIGH — SEASON + L10"
    assert row["Minutes recent weight %"] == 45.0
    assert row["Injury minutes adjustment"] == 0.0


def test_pace_and_matchup_factors_apply_when_team_tables_are_supplied():
    recent, _ = match_recent_to_espn(espn_players(), nba_recent())
    common = dict(recent_stats_10=recent, recent_stats_5=recent, opponent_by_team={"LAL": "DEN"})
    without = pts_row(build_player_projections(espn_players(), **common))
    with_data = pts_row(build_player_projections(espn_players(), team_stats=team_stats(),
                                                 opponent_stats=opponent_stats(), **common))
    assert without["Pace factor"] == 1.0 and without["Matchup status"] == "NO DATA"
    assert with_data["Pace factor"] != 1.0
    assert with_data["Matchup factor"] > 1.0            # DEN allows more points than the league average
    assert with_data["Projection"] > without["Projection"]


def test_pbp_team_context_marks_market_specific_gaps_without_claiming_pace_missing():
    recent, _ = match_recent_to_espn(espn_players(), nba_recent())
    pbp_opponent = pd.DataFrame([
        {"TEAM_ABBREVIATION": "DEN", "OPP_PTS": 112.0, "DEF_RATING": 110.0}
    ])
    result = build_player_projections(
        espn_players(),
        recent_stats_5=recent,
        recent_stats_10=recent,
        team_stats=team_stats(),
        opponent_stats=pbp_opponent,
        opponent_by_team={"LAL": "DEN"},
    )
    pts = result[result["Market"] == "PTS"].iloc[0]
    reb = result[result["Market"] == "REB"].iloc[0]
    assert pts["Pace status"] in ("APPLIED", "NEUTRAL")
    assert pts["Matchup status"] == "APPLIED"
    assert reb["Pace status"] in ("APPLIED", "NEUTRAL")
    assert reb["Matchup status"] == "NO DATA"
    assert reb["Projection quality"] == "PARTIAL — MARKET MATCHUP DATA MISSING"
    assert "PACE DATA MISSING" not in reb["Projection quality"]


def test_stingy_defense_lowers_the_projection():
    recent, _ = match_recent_to_espn(espn_players(), nba_recent())
    common = dict(recent_stats_10=recent, recent_stats_5=recent, team_stats=team_stats(),
                  opponent_stats=opponent_stats())
    vs_den = pts_row(build_player_projections(espn_players(), opponent_by_team={"LAL": "DEN"}, **common))
    vs_bos = pts_row(build_player_projections(espn_players(), opponent_by_team={"LAL": "BOS"}, **common))
    assert vs_bos["Matchup factor"] < 1.0 < vs_den["Matchup factor"]
    assert vs_bos["Projection"] < vs_den["Projection"]



def test_identical_inputs_produce_identical_projections():
    inputs = dict(opponent_by_team={"LAL": "DEN"})
    first = build_player_projections(espn_players(), **inputs)
    second = build_player_projections(espn_players(), **inputs)
    pd.testing.assert_frame_equal(first, second)


def test_recent_form_changes_projection_when_recent_rate_differs():
    season_only = pts_row(build_player_projections(
        espn_players(), opponent_by_team={"LAL": "DEN"}))
    recent, _ = match_recent_to_espn(espn_players(), nba_recent(pts=30.0))
    with_recent = pts_row(build_player_projections(
        espn_players(), recent_stats_10=recent, opponent_by_team={"LAL": "DEN"}))
    assert with_recent["Recent form weight %"] > 0
    assert with_recent["Projection"] != season_only["Projection"]



def test_market_without_season_baseline_is_marked_recent_only():
    players = espn_players().copy()
    players["FG3M"] = pd.NA
    players["FG3A"] = pd.NA
    recent, _ = match_recent_to_espn(players, nba_recent())
    df = build_player_projections(
        players, recent_stats_10=recent, recent_stats_5=recent,
        opponent_by_team={"LAL": "DEN"}
    )
    row = df[df["Market"] == "3PM"].iloc[0]
    assert pd.isna(row["Season avg"])
    assert row["Recent form weight %"] == 100.0
    assert "RECENT ONLY — NO SEASON BASELINE" in row["Data status"]
    assert row["Projection"] > 0
    assert row["Projection quality"] == "LIMITED — RECENT ONLY"



def test_projection_quality_marks_small_recent_sample():
    players = espn_players().copy()
    players["FG3M"] = pd.NA
    players["FG3A"] = pd.NA
    recent = nba_recent()
    recent["GP"] = 3
    # NBA Stats and ESPN use different player IDs; match the sample onto the
    # ESPN roster before testing the projection-quality classification.
    recent, report = match_recent_to_espn(players, recent)
    assert report["matched"] == 1
    df = build_player_projections(
        players, recent_stats_10=recent, recent_stats_5=recent,
        opponent_by_team={"LAL": "DEN"}
    )
    row = df[df["Market"] == "3PM"].iloc[0]
    assert row["Recent sample games"] == 3
    assert row["Projection quality"] == "INSUFFICIENT — RECENT SAMPLE <5"


def test_historical_rotation_uplift_changes_minutes_and_player_projections():
    base = pts_row(build_player_projections(
        espn_players(), opponent_by_team={"LAL": "DEN"}
    ))
    adjusted = pts_row(build_player_projections(
        espn_players(), opponent_by_team={"LAL": "DEN"},
        minute_adjustments={"1966": {
            "minutes": 3.0,
            "status": "HISTORICAL NON-APPEARANCE SIGNAL — PARTIALLY VERIFIED",
            "evidence": "out teammate: 3 absent / 8 present",
            "out_teammates": "out teammate",
        }}
    ))
    assert adjusted["Projected minutes"] == base["Projected minutes"] + 3.0
    assert adjusted["Injury minutes adjustment"] == 3.0
    assert adjusted["Rotation adjustment status"].startswith("HISTORICAL NON-APPEARANCE")
    assert adjusted["Projection"] > base["Projection"]


def test_small_season_sample_cannot_be_labeled_contextual():
    players = espn_players().copy()
    players["GP"] = 6
    recent, _ = match_recent_to_espn(players, nba_recent())
    df = build_player_projections(
        players, recent_stats_10=recent, recent_stats_5=recent,
        team_stats=team_stats(), opponent_stats=opponent_stats(),
        opponent_by_team={"LAL": "DEN"}
    )
    row = pts_row(df)
    assert row["Projection quality"] == "LIMITED — SEASON SAMPLE <10"



def test_expanded_markets_and_composites_are_generated_from_components():
    recent, _ = match_recent_to_espn(espn_players(), nba_recent())
    df = build_player_projections(
        espn_players(), recent_stats_5=recent, recent_stats_10=recent,
        opponent_by_team={"LAL": "DEN"}
    )
    markets = set(df["Market"])
    assert {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK", "PRA", "PR", "PA"}.issubset(markets)
    rows = {row["Market"]: row for _, row in df.iterrows()}
    assert abs(rows["PRA"]["Projection"] - sum(rows[m]["Projection"] for m in ("PTS", "REB", "AST"))) < 0.01
    assert abs(rows["PR"]["Projection"] - sum(rows[m]["Projection"] for m in ("PTS", "REB"))) < 0.01
    assert abs(rows["PA"]["Projection"] - sum(rows[m]["Projection"] for m in ("PTS", "AST"))) < 0.01
    assert rows["FGA"]["Projection"] > 0
    assert rows["STL"]["Projection"] > 0
    assert rows["BLK"]["Projection"] > 0
    assert pd.isna(rows["PRA"]["Estimated SD"])
    assert "NOT CALIBRATED" in rows["PRA"]["Volatility status"]


def test_composite_markets_are_not_created_when_component_is_missing():
    players = espn_players().copy()
    players["AST"] = pd.NA
    df = build_player_projections(players, opponent_by_team={"LAL": "DEN"})
    assert "PRA" not in set(df["Market"])
    assert "PA" not in set(df["Market"])
    assert "PR" in set(df["Market"])



def test_shot_decomposition_calculates_points_from_projected_makes():
    df = build_player_projections(
        espn_players(), recent_stats_10=nba_recent(), recent_stats_5=nba_recent(),
        opponent_by_team={"LAL": "DEN"}
    )
    row = pts_row(df)
    expected = 2 * row["Projected 2PM"] + 3 * row["Projected 3PM"] + row["Projected FTM"]
    assert row["Shot model status"] == "APPLIED — SHOT OPPORTUNITY DECOMPOSITION"
    assert abs(row["Baseline"] - expected) < 0.02
    assert abs(row["Projected FGA"] - row["Projected 2PA"] - row["Projected 3PA"]) < 0.11
    assert row["Projected FTA"] > 0
    assert row["2P%"] != "NO DATA" and row["3P%"] != "NO DATA" and row["FT%"] != "NO DATA"


def test_shot_decomposition_falls_back_when_required_attempts_are_missing():
    players = espn_players().copy()
    players["FTA"] = pd.NA
    players["FTM"] = pd.NA
    df = build_player_projections(players, opponent_by_team={"LAL": "DEN"})
    row = pts_row(df)
    assert row["Shot model status"] == "INCOMPLETE — PER-MINUTE FALLBACK"
    assert row["Projection"] > 0
    assert row["Projected FGA"] == "NO DATA"
    assert row["Points from shots"] == "NO DATA"


def test_shot_decomposition_rejects_impossible_made_attempted_inputs():
    players = espn_players().copy()
    players["FG3M"] = 8.0
    players["FG3A"] = 5.5
    df = build_player_projections(players, opponent_by_team={"LAL": "DEN"})
    row = pts_row(df)
    assert row["Shot model status"] == "INCONSISTENT — PER-MINUTE FALLBACK"
    assert row["Projection"] > 0


def test_fga_and_three_point_makes_use_same_shot_model_when_available():
    df = build_player_projections(espn_players(), opponent_by_team={"LAL": "DEN"})
    rows = {r["Market"]: r for _, r in df.iterrows()}
    assert rows["FGA"]["Shot model status"] == "APPLIED — SHOT OPPORTUNITY DECOMPOSITION"
    assert rows["3PM"]["Shot model status"] == "APPLIED — SHOT OPPORTUNITY DECOMPOSITION"
    assert abs(rows["FGA"]["Baseline"] - rows["PTS"]["Projected FGA"]) < 0.06
    assert abs(rows["3PM"]["Baseline"] - rows["PTS"]["Projected 3PM"]) < 0.06



def test_player_tracking_opportunities_are_shadow_only_until_oos_validation():
    players = espn_players()
    base = build_player_projections(players, opponent_by_team={"LAL": "DEN"})
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "TRACKING_GP_PASSING": 20, "TRACKING_MIN_PASSING": 34.0,
        "POTENTIAL_AST": 15.0, "AST": 8.5,
        "TRACKING_GP_REBOUNDING": 19, "TRACKING_MIN_REBOUNDING": 33.5,
        "REB_CHANCES": 14.0, "REB": 7.0, "REB_CHANCE_PCT": 50.0,
        "TRACKING_PASSING_AVAILABLE": True, "TRACKING_REBOUNDING_AVAILABLE": True,
    }])
    with_tracking = build_player_projections(
        players, opponent_by_team={"LAL": "DEN"}, tracking_stats=tracking
    )
    base_rows = {r["Market"]: r for _, r in base.iterrows()}
    track_rows = {r["Market"]: r for _, r in with_tracking.iterrows()}
    ast, reb = track_rows["AST"], track_rows["REB"]
    assert ast["Tracking status"] == "APPLIED — POTENTIAL ASSISTS"
    assert reb["Tracking status"] == "APPLIED — REBOUND CHANCES"
    assert ast["Projected potential assists"] > 0
    assert ast["Potential assist conversion %"] == 56.7
    assert reb["Projected rebound chances"] > 0
    assert reb["Rebound chance conversion %"] == 50.0
    assert ast["Tracking blend weight %"] == 0
    assert reb["Tracking blend weight %"] == 0
    assert ast["Opportunity research weight %"] > 0
    assert reb["Opportunity research weight %"] > 0
    assert ast["Opportunity shadow projection"] > 0
    assert reb["Opportunity shadow projection"] > 0
    assert ast["Opportunity shadow status"] == "SHADOW ONLY — NOT VALIDATED OOS"
    assert reb["Opportunity shadow status"] == "SHADOW ONLY — NOT VALIDATED OOS"
    assert ast["Projection"] == base_rows["AST"]["Projection"]
    assert reb["Projection"] == base_rows["REB"]["Projection"]
    assert ast["Opportunity shadow status"] == "SHADOW ONLY — NOT VALIDATED OOS"


def test_tracking_with_insufficient_sample_does_not_change_projection():
    players = espn_players()
    baseline = build_player_projections(players, opponent_by_team={"LAL": "DEN"})
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "TRACKING_GP_PASSING": 6, "TRACKING_MIN_PASSING": 34,
        "POTENTIAL_AST": 20, "AST": 8,
        "TRACKING_GP_REBOUNDING": 6, "TRACKING_MIN_REBOUNDING": 34,
        "REB_CHANCES": 20, "REB": 7,
    }])
    actual = build_player_projections(
        players, opponent_by_team={"LAL": "DEN"}, tracking_stats=tracking
    )
    for market in ("AST", "REB"):
        b = baseline[baseline["Market"] == market].iloc[0]
        a = actual[actual["Market"] == market].iloc[0]
        assert a["Projection"] == b["Projection"]
        assert a["Tracking blend weight %"] == 0
        assert "INSUFFICIENT" in a["Tracking status"]



def test_tracking_opportunity_uses_season_actual_when_provider_omits_made_stat():
    players = espn_players()
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "TRACKING_GP_PASSING": 20, "TRACKING_MIN_PASSING": 34.0, "POTENTIAL_AST": 15.0,
        "TRACKING_GP_REBOUNDING": 19, "TRACKING_MIN_REBOUNDING": 33.5, "REB_CHANCES": 14.0,
    }])
    result = build_player_projections(players, tracking_stats=tracking, opponent_by_team={"LAL": "DEN"})
    rows = {r["Market"]: r for _, r in result.iterrows()}
    assert rows["AST"]["Tracking status"] == "APPLIED — POTENTIAL ASSISTS"
    assert rows["REB"]["Tracking status"] == "APPLIED — REBOUND CHANCES"
    assert rows["AST"]["Opportunity conversion source"] == "ESPN SEASON AST"
    assert rows["REB"]["Opportunity conversion source"] == "ESPN SEASON REB"
    assert rows["AST"]["Opportunity-based projection"] > 0
    assert rows["REB"]["Opportunity-based projection"] > 0


def test_tracking_opportunity_exposes_context_adjusted_chance_volume():
    players = espn_players()
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL",
        "TRACKING_GP_PASSING": 20, "TRACKING_MIN_PASSING": 34.0, "POTENTIAL_AST": 15.0, "AST": 8.5,
        "TRACKING_GP_REBOUNDING": 19, "TRACKING_MIN_REBOUNDING": 33.5, "REB_CHANCES": 14.0, "REB": 7.0,
    }])
    result = build_player_projections(players, tracking_stats=tracking, opponent_by_team={"LAL": "DEN"})
    rows = {r["Market"]: r for _, r in result.iterrows()}
    assert rows["AST"]["Projected potential assists"] > 0
    assert rows["AST"]["Opportunity-based projection"] > 0
    assert rows["REB"]["Projected rebound chances"] > 0
    assert rows["REB"]["Opportunity-based projection"] > 0
    assert rows["AST"]["Opportunity conversion source"] == "NBA TRACKING AST"


def test_tracking_opportunity_rejects_mismatched_tracking_and_espn_samples():
    players = espn_players().copy()
    players["GP"] = 20
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "TRACKING_GP_PASSING": 40, "TRACKING_MIN_PASSING": 34.0,
        "POTENTIAL_AST": 15.0, "TRACKING_GP_REBOUNDING": 40,
        "TRACKING_MIN_REBOUNDING": 33.5, "REB_CHANCES": 14.0,
    }])
    result = build_player_projections(players, tracking_stats=tracking,
                                      opponent_by_team={"LAL": "DEN"})
    rows = {r["Market"]: r for _, r in result.iterrows()}
    assert "SAMPLE MISMATCH" in rows["AST"]["Tracking status"]
    assert "SAMPLE MISMATCH" in rows["REB"]["Tracking status"]
    assert pd.isna(rows["AST"]["Opportunity shadow projection"])
    assert pd.isna(rows["REB"]["Opportunity shadow projection"])


def test_tracking_opportunity_rejects_implausible_minutes_and_rates():
    players = espn_players()
    tracking = pd.DataFrame([{
        "PLAYER_ID": "1966", "TRACKING_GP_PASSING": 20, "TRACKING_MIN_PASSING": 60.0,
        "POTENTIAL_AST": 15.0, "TRACKING_GP_REBOUNDING": 20,
        "TRACKING_MIN_REBOUNDING": 33.5, "REB_CHANCES": 80.0,
    }])
    result = build_player_projections(players, tracking_stats=tracking,
                                      opponent_by_team={"LAL": "DEN"})
    rows = {r["Market"]: r for _, r in result.iterrows()}
    assert "INVALID" in rows["AST"]["Tracking status"]
    assert "IMPLAUSIBLE RATE" in rows["REB"]["Tracking status"]
