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
