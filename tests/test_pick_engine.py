import pandas as pd

from engine.pick_engine import classify_pick_candidates


def base_row(**overrides):
    row = {
        "Player": "Test Player", "Team": "BOS", "Opponent": "NYK",
        "Market": "PTS", "Side": "OVER", "Line": 24.5, "Odds": 1.90,
        "Projection": 28.0, "StdDev": 5.0, "Edge (pp)": 5.0, "EV / 1u": 0.08,
        "Probability status": "CALIBRATED PROBABILITY — MARKET-SPECIFIC OOS RELIABILITY PASSED",
        "Volatility status": "CALIBRATED — PRIOR OOS RESIDUALS",
        "Projection quality": "CONTEXTUAL — VERIFIED",
        "Minutes confidence": "HIGH — SEASON + L10",
        "Eligible": True, "Injury verification": "DUAL SOURCE",
        "Availability status": "AVAILABLE", "Data status": "VERIFIED — USER LINE",
    }
    row.update(overrides)
    return row


def test_all_verified_gates_create_review_candidate_not_bet_instruction():
    result = classify_pick_candidates(pd.DataFrame([base_row()]))
    assert result.iloc[0]["Pick decision"] == "PICK CANDIDATE — MANUAL REVIEW"
    assert result.iloc[0]["Pick blockers"] == "NONE"


def test_uncalibrated_volatility_fails_closed_even_with_positive_edge():
    result = classify_pick_candidates(pd.DataFrame([
        base_row(**{"Volatility status": "NOT CALIBRATED — PROXY"})
    ]))
    assert result.iloc[0]["Pick decision"] == "WATCHLIST — NOT A PICK"
    assert "nie jest skalibrowana OOS" in result.iloc[0]["Pick blockers"]


def test_missing_injury_or_availability_verification_blocks_pick():
    result = classify_pick_candidates(pd.DataFrame([
        base_row(**{"Injury verification": "SINGLE SOURCE", "Availability status": "NO DATA"})
    ]))
    assert result.iloc[0]["Pick decision"] == "WATCHLIST — NOT A PICK"
    assert "dwa źródła" in result.iloc[0]["Pick blockers"]
    assert "AVAILABLE/PROBABLE" in result.iloc[0]["Pick blockers"]


def test_low_odds_or_low_edge_is_not_promoted():
    result = classify_pick_candidates(pd.DataFrame([
        base_row(Odds=1.55, **{"Edge (pp)": 1.0})
    ]))
    assert result.iloc[0]["Pick decision"] == "NO BET"


def test_missing_quality_fields_fail_closed():
    row = base_row()
    for key in ["Projection quality", "Minutes confidence", "Data status"]:
        row.pop(key)
    result = classify_pick_candidates(pd.DataFrame([row]))
    assert result.iloc[0]["Pick decision"] == "WATCHLIST — NOT A PICK"



def test_calibrated_sd_input_alone_does_not_authorize_pick():
    result = classify_pick_candidates(pd.DataFrame([
        base_row(**{"Probability status": "CALIBRATED INPUT — verify backtest scope"})
    ]))
    assert result.iloc[0]["Pick decision"] == "WATCHLIST — NOT A PICK"
    assert "rozkład prawdopodobieństwa nie przeszedł kalibracji OOS" in result.iloc[0]["Pick blockers"]



def test_invalid_raw_numeric_inputs_cannot_bypass_calculation_gate():
    bad_rows = [
        base_row(Line=None),
        base_row(Projection=-1),
        base_row(StdDev=0),
        base_row(**{"Calculation status": "INVALID — missing line"}),
    ]
    result = classify_pick_candidates(pd.DataFrame(bad_rows))
    assert not result["Pick decision"].eq("PICK CANDIDATE — MANUAL REVIEW").any()
    assert result["Pick blockers"].str.contains(
        "linia|projekcja|odchylenie|walidacji obliczeń", regex=True
    ).all()


def test_invalid_identity_market_or_side_cannot_be_pick_candidate():
    bad_rows = [
        base_row(Player=" "),
        base_row(Team=""),
        base_row(Market="FG3A"),
        base_row(Side="MAYBE"),
    ]
    result = classify_pick_candidates(pd.DataFrame(bad_rows))
    assert not result["Pick decision"].eq("PICK CANDIDATE — MANUAL REVIEW").any()
    assert result["Pick blockers"].str.contains(
        "identyfikacji|nieobsługiwany|strona", regex=True
    ).all()


def test_odds_at_or_below_one_is_rejected():
    result = classify_pick_candidates(pd.DataFrame([base_row(Odds=1.0)]))
    assert result.iloc[0]["Pick decision"] == "NO BET"
    assert "kurs poniżej minimum" in result.iloc[0]["Pick blockers"]
