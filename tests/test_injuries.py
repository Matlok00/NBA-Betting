import pandas as pd

from engine.injuries import (COLUMNS, apply_availability, normalize_status,
                             parse_espn_injuries)

PAYLOAD = {
    "injuries": [
        {"id": "13", "displayName": "Los Angeles Lakers", "injuries": [
            {"status": "Out", "shortComment": "Knee soreness",
             "athlete": {"id": "1966", "displayName": "LeBron James"}},
            {"status": "Questionable", "shortComment": "Ankle",
             "athlete": {"id": "111", "displayName": "Austin Reaves"}},
            {"status": "Day-To-Day", "shortComment": "Illness",
             "athlete": {"id": "222", "displayName": "Rui Hachimura"}},
        ]},
        {"id": "27", "displayName": "Washington Wizards", "injuries": [
            {"status": "Probable", "shortComment": "Rest",
             "athlete": {"id": "333", "displayName": "Jordan Poole"}},
            {"status": "Suspension", "shortComment": "League suspension",
             "athlete": {"id": "444", "displayName": "Bilal Coulibaly"}},
            {"status": "Gibberish", "athlete": {"id": "555", "displayName": "Mystery Man"}},
        ]},
    ]
}


def proj(player, pid, team, market="PTS"):
    return {"Player ID": pid, "Player": player, "Team": team, "Opponent": "XXX",
            "Market": market, "Projection": 20.0}


def players_frame():
    return pd.DataFrame([
        {"PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "LAL", "MIN": 34.5},
        {"PLAYER_ID": "111", "PLAYER_NAME": "Austin Reaves", "TEAM_ABBREVIATION": "LAL", "MIN": 32.0},
        {"PLAYER_ID": "999", "PLAYER_NAME": "Healthy Guy", "TEAM_ABBREVIATION": "LAL", "MIN": 20.0},
    ])


def test_normalize_status():
    assert normalize_status("Out") == "OUT"
    assert normalize_status("Day-To-Day") == "DAY-TO-DAY"
    assert normalize_status("day to day") == "DAY-TO-DAY"
    assert normalize_status("Suspension") == "OUT"
    assert normalize_status("Probable") == "PROBABLE"
    assert normalize_status("???") == "UNKNOWN"
    assert normalize_status(None) == "UNKNOWN"


def test_parse_espn_injuries_flattens_payload():
    df = parse_espn_injuries(PAYLOAD, fetched_at="2026-12-13T00:00:00+00:00")
    assert list(df.columns) == COLUMNS
    assert len(df) == 6
    lebron = df[df["PLAYER_ID"] == "1966"].iloc[0]
    assert lebron["STATUS"] == "OUT" and lebron["TEAM_ABBREVIATION"] == "LAL"
    assert lebron["DETAIL"] == "Knee soreness"
    # ESPN team id 27 -> canonical NBA-style abbreviation
    assert df[df["PLAYER_ID"] == "333"].iloc[0]["TEAM_ABBREVIATION"] == "WAS"
    assert df[df["PLAYER_ID"] == "555"].iloc[0]["STATUS"] == "UNKNOWN"


def test_parse_handles_empty_or_malformed_payload():
    assert parse_espn_injuries({}).empty
    assert parse_espn_injuries(None).empty
    assert parse_espn_injuries({"injuries": [{"id": "13", "injuries": [{"status": "Out"}]}]}).empty


def test_out_doubtful_questionable_and_unknown_are_excluded():
    inj = parse_espn_injuries(PAYLOAD)
    projections = pd.DataFrame([
        proj("LeBron James", "1966", "LAL"),
        proj("Austin Reaves", "111", "LAL"),
        proj("Rui Hachimura", "222", "LAL"),
        proj("Jordan Poole", "333", "WAS"),
        proj("Bilal Coulibaly", "444", "WAS"),
        proj("Mystery Man", "555", "WAS"),
        proj("Healthy Guy", "999", "LAL"),
    ])
    out = apply_availability(projections, inj, players=players_frame())
    by_name = out.set_index("Player")
    assert not by_name.loc["LeBron James", "Eligible"]
    assert not by_name.loc["Austin Reaves", "Eligible"]
    assert not by_name.loc["Rui Hachimura", "Eligible"]       # Day-To-Day treated as questionable
    assert by_name.loc["Jordan Poole", "Eligible"]            # Probable stays eligible, but is labelled
    assert by_name.loc["Jordan Poole", "Availability"] == "PROBABLE"
    assert not by_name.loc["Bilal Coulibaly", "Eligible"]     # suspension -> OUT
    assert not by_name.loc["Mystery Man", "Eligible"]         # unknown status is not assumed healthy
    assert by_name.loc["Healthy Guy", "Availability"] == "NOT LISTED"
    assert by_name.loc["Healthy Guy", "Eligible"]
    assert out["Eligible"].dtype == bool


def test_absent_teammates_report_minutes_and_exclude_self():
    inj = parse_espn_injuries(PAYLOAD)
    out = apply_availability(pd.DataFrame([proj("Healthy Guy", "999", "LAL"),
                                           proj("LeBron James", "1966", "LAL")]),
                             inj, players=players_frame())
    healthy = out[out["Player"] == "Healthy Guy"].iloc[0]
    assert "LeBron James (34 MPG)" in healthy["Absent teammates"] or "LeBron James (35 MPG)" in healthy["Absent teammates"]
    assert healthy["Absent teammate MPG"] == 34.5
    lebron = out[out["Player"] == "LeBron James"].iloc[0]
    assert lebron["Absent teammates"] == ""                   # a player is not his own absent teammate


def test_feed_unavailable_is_reported_as_no_data_not_healthy():
    out = apply_availability(pd.DataFrame([proj("Healthy Guy", "999", "LAL")]),
                             pd.DataFrame(columns=COLUMNS), feed_ok=False)
    row = out.iloc[0]
    assert row["Availability"] == "NO DATA"
    assert "niedostępny" in row["Availability note"]


def test_falls_back_to_name_and_team_when_id_is_missing():
    inj = parse_espn_injuries(PAYLOAD)
    out = apply_availability(pd.DataFrame([proj("Luka Dončić", "", "LAL"),
                                           proj("Lebron James", "", "LAL")]), inj)
    # exact normalised-name match works ("Lebron" vs "LeBron" differ only by case)
    assert out[out["Player"] == "Lebron James"].iloc[0]["Availability"] == "OUT"
    assert out[out["Player"] == "Luka Dončić"].iloc[0]["Availability"] == "NOT LISTED"


def test_most_restrictive_status_wins_for_duplicate_entries():
    inj = pd.DataFrame([
        {"PLAYER_ID": "1", "PLAYER_NAME": "A B", "TEAM_ABBREVIATION": "LAL", "STATUS_RAW": "Probable",
         "STATUS": "PROBABLE", "DETAIL": "", "SOURCE": "s", "FETCHED_AT": "t"},
        {"PLAYER_ID": "1", "PLAYER_NAME": "A B", "TEAM_ABBREVIATION": "LAL", "STATUS_RAW": "Doubtful",
         "STATUS": "DOUBTFUL", "DETAIL": "", "SOURCE": "s", "FETCHED_AT": "t"},
    ])
    out = apply_availability(pd.DataFrame([proj("A B", "1", "LAL")]), inj)
    assert out.iloc[0]["Availability"] == "DOUBTFUL" and not out.iloc[0]["Eligible"]



def test_injury_team_conflict_is_excluded_and_not_assigned_as_teammate():
    injuries = pd.DataFrame([
        {"PLAYER_ID": "999", "PLAYER_NAME": "Healthy Guy", "TEAM_ABBREVIATION": "BOS",
         "STATUS_RAW": "Out", "STATUS": "OUT", "DETAIL": "", "SOURCE": "ESPN", "FETCHED_AT": "t"},
        {"PLAYER_ID": "1966", "PLAYER_NAME": "LeBron James", "TEAM_ABBREVIATION": "BOS",
         "STATUS_RAW": "Out", "STATUS": "OUT", "DETAIL": "", "SOURCE": "ESPN", "FETCHED_AT": "t"},
    ])
    projections = pd.DataFrame([
        proj("Healthy Guy", "999", "LAL"),
        proj("Austin Reaves", "111", "LAL"),
    ])
    out = apply_availability(projections, injuries, players=players_frame())
    healthy = out[out["Player"] == "Healthy Guy"].iloc[0]
    reaves = out[out["Player"] == "Austin Reaves"].iloc[0]
    assert healthy["Availability"] == "CONFLICTING"
    assert not healthy["Eligible"]
    assert reaves["Absent teammates"] == ""


def test_empty_projections_pass_through():
    assert apply_availability(pd.DataFrame(), pd.DataFrame(columns=COLUMNS)).empty
    assert apply_availability(None, None) is None


def test_rotation_opportunity_reports_observed_uptick_without_fabricating_adjustment():
    inj = parse_espn_injuries(PAYLOAD)
    projection = pd.DataFrame([{
        **proj("Healthy Guy", "999", "LAL"),
        "Season minutes": 20.0, "Projected minutes": 23.0, "Minutes trend %": 15.0,
    }])
    out = apply_availability(projection, inj, players=players_frame())
    row = out.iloc[0]
    assert row["Rotation opportunity status"] == "OBSERVED MINUTES UPTICK — CAUSAL LINK UNVERIFIED"
    assert row["Projected minutes uplift vs season"] == 3.0
    assert row["Applied injury minutes adjustment"] == 0.0


def test_readiness_requires_high_confidence_minutes_and_confirmed_availability():
    injuries = parse_espn_injuries({"injuries": [{"id": "13", "injuries": [
        {"status": "Available", "athlete": {"id": "999", "displayName": "Healthy Guy"}}
    ]}]})
    base = {
        **proj("Healthy Guy", "999", "LAL"),
        "Projection quality": "CONTEXTUAL — TRACKING NOT AVAILABLE",
        "Minutes confidence": "HIGH — SEASON + L10",
    }
    ready = apply_availability(pd.DataFrame([base]), injuries, feed_ok=True).iloc[0]
    assert ready["Recommendation status"].startswith("SHORTLIST ONLY")
    assert "SINGLE-SOURCE AVAILABILITY" in ready["Recommendation status"]
    base["Minutes confidence"] = "MEDIUM — PARTIAL SAMPLE"
    limited = apply_availability(pd.DataFrame([base]), injuries, feed_ok=True).iloc[0]
    assert "MINUTES CONFIDENCE NOT HIGH" in limited["Recommendation status"]
    assert limited["Recommendation status"].startswith("SHORTLIST ONLY")



def test_single_source_availability_cannot_be_ready_for_bookmaker_check():
    base = {
        **proj("Healthy Guy", "999", "LAL"),
        "Projection quality": "CONTEXTUAL — TRACKING NOT AVAILABLE",
        "Minutes confidence": "HIGH — SEASON + L10",
    }
    injuries = pd.DataFrame([{
        "PLAYER_ID": "999", "PLAYER_NAME": "Healthy Guy", "TEAM_ABBREVIATION": "LAL",
        "STATUS_RAW": "Available", "STATUS": "AVAILABLE", "DETAIL": "",
        "SOURCE": "ESPN injuries feed", "FETCHED_AT": "t",
    }])
    row = apply_availability(pd.DataFrame([base]), injuries, feed_ok=True).iloc[0]
    assert row["Recommendation status"].startswith("SHORTLIST ONLY")
    assert "SINGLE-SOURCE AVAILABILITY" in row["Recommendation status"]


def test_matching_dual_source_availability_can_reach_line_check():
    base = {
        **proj("Healthy Guy", "999", "LAL"),
        "Projection quality": "CONTEXTUAL — TRACKING NOT AVAILABLE",
        "Minutes confidence": "HIGH — SEASON + L10",
    }
    injuries = pd.DataFrame([{
        "PLAYER_ID": "999", "PLAYER_NAME": "Healthy Guy", "TEAM_ABBREVIATION": "LAL",
        "STATUS_RAW": "Available", "STATUS": "AVAILABLE", "DETAIL": "",
        "SOURCE": "ESPN + NBA Official Injury Report", "FETCHED_AT": "t",
    }])
    row = apply_availability(pd.DataFrame([base]), injuries, feed_ok=True).iloc[0]
    assert row["Recommendation status"] == "READY FOR BOOKMAKER LINE CHECK — DUAL SOURCE"
