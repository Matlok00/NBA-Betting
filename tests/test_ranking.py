import pandas as pd

from engine.ranking import build_candidate_shortlist


def sample():
    return pd.DataFrame([
        {"Player":"A","Team":"BOS","Opponent":"NYK","Market":"PTS","Projection":25,
         "Eligible":True,"Matchup factor":1.04,"Matchup status":"APPLIED",
         "Pace factor":1.02,"Pace status":"APPLIED","Minutes confidence":"HIGH — SEASON + L10",
         "Projection quality":"CONTEXTUAL — TRACKING NOT AVAILABLE","Projected minutes":36,
         "Fair line":24.5,"Estimated SD":6.0,"Volatility status":"NOT CALIBRATED"},
        {"Player":"B","Team":"LAL","Opponent":"DEN","Market":"REB","Projection":8,
         "Eligible":True,"Matchup factor":0.95,"Matchup status":"APPLIED",
         "Pace factor":1.0,"Pace status":"NEUTRAL","Minutes confidence":"MEDIUM",
         "Projection quality":"PARTIAL","Projected minutes":30,
         "Fair line":7.5,"Estimated SD":3.0,"Volatility status":"NOT CALIBRATED"},
        {"Player":"C","Team":"MIA","Opponent":"CHI","Market":"AST","Projection":6,
         "Eligible":False,"Matchup factor":1.1,"Matchup status":"APPLIED",
         "Pace factor":1.1,"Pace status":"APPLIED","Minutes confidence":"HIGH",
         "Projection quality":"CONTEXTUAL","Projected minutes":34},
        {"Player":"A","Team":"BOS","Opponent":"NYK","Market":"PRA","Projection":40,
         "Eligible":True,"Matchup factor":1.1,"Matchup status":"APPLIED"},
    ])


def test_shortlist_excludes_ineligible_and_composite_markets():
    result = build_candidate_shortlist(sample(), limit=10)
    assert set(result["Player"]) == {"A", "B"}
    assert set(result["Market"]) == {"PTS", "REB"}


def test_shortlist_explains_matchup_direction_and_missing_bookmaker_line():
    result = build_candidate_shortlist(sample(), limit=10)
    a = result[result["Player"] == "A"].iloc[0]
    b = result[result["Player"] == "B"].iloc[0]
    assert a["Direction signal"].startswith("OVER LEAN")
    assert b["Direction signal"].startswith("UNDER LEAN")
    assert "NO BOOKMAKER LINE" in a["Candidate status"]
    assert "1.040x" in a["Why selected"]


def test_shortlist_limits_duplicate_markets_per_player():
    frame = pd.concat([sample().iloc[[0]], sample().iloc[[0]].assign(Market="FGA")])
    result = build_candidate_shortlist(frame, limit=10, max_per_player=1)
    assert len(result) == 1


def test_shortlist_returns_empty_without_confirmed_availability():
    frame = sample()
    frame["Eligible"] = False
    assert build_candidate_shortlist(frame).empty



def test_tracking_evidence_is_visible_and_contributes_to_shortlist_score():
    frame = sample().iloc[[0]].copy()
    frame["Tracking status"] = "APPLIED — POTENTIAL ASSISTS"
    frame["Tracking sample games"] = 24
    frame["Tracking blend weight %"] = 50.0
    result = build_candidate_shortlist(frame)
    row = result.iloc[0]
    assert row["Tracking status"] == "APPLIED — POTENTIAL ASSISTS"
    assert row["Tracking sample games"] == 24
    assert row["Tracking blend weight %"] == 50.0
    assert "tracking sample 24 GP" in row["Why selected"]
    baseline = build_candidate_shortlist(sample().iloc[[0]])
    assert row["Context score"] > baseline.iloc[0]["Context score"]


def test_opportunity_shadow_is_exposed_but_does_not_change_ranking_score():
    base = pd.DataFrame([{
        "Player": "A", "Team": "AAA", "Opponent": "BBB", "Market": "AST",
        "Projection": 8.0, "Eligible": True, "Projected minutes": 34,
        "Minutes confidence": "HIGH", "Projection quality": "CONTEXTUAL",
        "Matchup factor": 1.02, "Matchup status": "APPLIED",
        "Pace factor": 1.0, "Pace status": "NEUTRAL",
        "Tracking status": "APPLIED — POTENTIAL ASSISTS", "Tracking sample games": 20,
        "Tracking blend weight %": 0.0, "Opportunity shadow status": "SHADOW ONLY",
        "Opportunity shadow projection": 9.0, "Opportunity shadow delta": 1.0,
        "Opportunity research weight %": 30.0, "Opportunity sample alignment": "ALIGNED",
        "Opportunity rate per 36": 15.9, "Actual stat rate per 36": 9.0,
        "Potential assist conversion %": 56.7,
    }])
    result = build_candidate_shortlist(base)
    assert len(result) == 1
    assert result.iloc[0]["Opportunity shadow projection"] == 9.0
    assert result.iloc[0]["Opportunity sample alignment"] == "ALIGNED"
    assert "NOT USED IN RANKING" in result.iloc[0]["Why selected"]


def test_shortlist_rejects_string_false_eligibility():
    frame = sample().iloc[[0]].copy()
    frame["Eligible"] = "False"
    assert build_candidate_shortlist(frame).empty


def test_shortlist_accepts_explicit_true_string_and_normalizes_market():
    frame = sample().iloc[[0]].copy()
    frame["Eligible"] = " true "
    frame["Market"] = " pts "
    result = build_candidate_shortlist(frame)
    assert len(result) == 1
    assert result.iloc[0]["Market"] == "PTS"


def test_shortlist_rejects_null_like_identity_and_nonfinite_projection():
    frame = pd.concat([
        sample().iloc[[0]].assign(Player="nan"),
        sample().iloc[[0]].assign(Team="None"),
        sample().iloc[[0]].assign(Opponent="<NA>"),
        sample().iloc[[0]].assign(Projection=float("inf")),
        sample().iloc[[0]].assign(Projection=-1),
    ], ignore_index=True)
    assert build_candidate_shortlist(frame).empty


def test_position_and_archetype_defense_are_visible_but_not_scored():
    frame = sample().iloc[[0]].copy()
    frame["Position"] = "PG"
    frame["Position defense status"] = "SUFFICIENT SLATE SAMPLE"
    frame["Position PTS factor"] = 1.12
    frame["Position defense team-games"] = 9
    frame["Position defense players"] = 8
    frame["Archetype"] = "PRIMARY_CREATOR"
    frame["Archetype defense status"] = "SUFFICIENT SLATE SAMPLE"
    frame["Archetype PTS factor"] = 1.08
    frame["Archetype defense team-games"] = 7
    frame["Archetype defense players"] = 5
    frame["Recent archetype defense status"] = "SUFFICIENT SAMPLE"
    frame["Recent Archetype PTS factor"] = 1.04
    frame["Recent archetype defense games"] = 6
    frame["Recent archetype defense players"] = 4

    result = build_candidate_shortlist(frame)
    baseline = build_candidate_shortlist(sample().iloc[[0]])
    row = result.iloc[0]
    assert row["Position defense factor"] == 1.12
    assert row["Archetype defense factor"] == 1.08
    assert row["Recent archetype defense factor"] == 1.04
    assert "SUPPORTING ONLY, NOT SCORED" in row["Why selected"]
    assert row["Context score"] == baseline.iloc[0]["Context score"]
