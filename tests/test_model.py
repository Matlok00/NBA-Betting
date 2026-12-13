import math
import pandas as pd
import pytest
from engine.model import calculate_edges, outcome_probabilities


def test_poisson_for_low_variance_count_market():
    r = outcome_probabilities("STL", 1.0, 1.0, 0.5)
    assert r["Distribution"] == "POISSON"
    assert r["Over win probability"] == pytest.approx(1 - math.exp(-1), rel=1e-6)
    assert r["Push probability"] == 0


def test_negative_binomial_for_overdispersed_counts():
    r = outcome_probabilities("BLK", 2.0, 2.0, 1.5)
    assert r["Distribution"] == "NEGATIVE BINOMIAL"
    assert r["Over win probability"] + r["Under win probability"] == pytest.approx(1)


def test_integer_line_has_push_probability():
    r = outcome_probabilities("REB", 5.0, 3.0, 5.0)
    assert r["Push probability"] > 0
    assert sum(r[k] for k in ("Over win probability", "Under win probability", "Push probability")) == pytest.approx(1)


def test_half_point_line_has_no_push():
    r = outcome_probabilities("PTS", 20.0, 5.0, 20.5)
    assert r["Push probability"] == 0
    assert r["Over win probability"] + r["Under win probability"] == pytest.approx(1)


def test_composites_are_explicitly_approximate():
    assert outcome_probabilities("PRA", 35, 9, 34.5)["Distribution"] == "NORMAL APPROXIMATION — COMPOSITE"


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        outcome_probabilities("PTS", -1, 2, 10.5)
    with pytest.raises(ValueError):
        outcome_probabilities("PTS", 10, 0, 10.5)


def test_ev_correctly_accounts_for_pushes():
    df = pd.DataFrame([{"Player":"A","Team":"AAA","Opponent":"BBB","Market":"REB",
        "Side":"OVER","Line":5.0,"Odds":2.0,"Projection":5.0,"StdDev":3.0}])
    row = calculate_edges(df).iloc[0]
    assert row["EV / 1u"] == pytest.approx(row["Over win probability"] - row["Under win probability"])
    assert row["Push probability"] > 0


def test_sorting_by_expected_value_and_invalid_side():
    df = pd.DataFrame([
        {"Player":"A","Team":"AAA","Opponent":"BBB","Market":"PTS","Side":"OVER","Line":10.5,"Odds":1.8,"Projection":13,"StdDev":3},
        {"Player":"B","Team":"CCC","Opponent":"DDD","Market":"PTS","Side":"OVER","Line":10.5,"Odds":2.2,"Projection":11,"StdDev":3},
    ])
    result = calculate_edges(df)
    assert result.iloc[0]["EV / 1u"] >= result.iloc[1]["EV / 1u"]
    df.loc[0, "Side"] = "MAYBE"
    invalid = calculate_edges(df)
    row = invalid[invalid["Player"] == "A"].iloc[0]
    assert row["Calculation status"].startswith("INVALID")
    assert "nieprawidłowa strona" in row["Calculation status"]
    assert pd.isna(row["Model probability"])


def test_bad_numeric_rows_are_not_replaced_with_zero():
    df = pd.DataFrame([{"Player":"A","Team":"AAA","Opponent":"BBB","Market":"PTS",
        "Side":"OVER","Line":"bad","Odds":1.9,"Projection":20,"StdDev":5}])
    result = calculate_edges(df)
    assert len(result) == 1
    assert result.iloc[0]["Calculation status"].startswith("INVALID")
    assert pd.isna(result.iloc[0]["Model probability"])



def test_composite_whole_number_line_has_push_bucket():
    r = outcome_probabilities("PRA", 35, 9, 35)
    assert r["Push probability"] > 0
    assert sum(r[k] for k in ("Over win probability", "Under win probability", "Push probability")) == pytest.approx(1)


def test_composite_half_point_line_has_no_push():
    r = outcome_probabilities("PRA", 35, 9, 35.5)
    assert r["Push probability"] == pytest.approx(0)
    assert r["Over win probability"] + r["Under win probability"] == pytest.approx(1)


def test_unknown_market_is_rejected():
    with pytest.raises(ValueError):
        outcome_probabilities("FG3A", 8, 3, 7.5)



def test_invalid_bulk_rows_are_retained_with_explicit_reason():
    df = pd.DataFrame([
        {"Player": "A", "Team": "AAA", "Opponent": "BBB", "Market": "PTS",
         "Side": "OVER", "Line": 20.5, "Odds": 1.9, "Projection": 22, "StdDev": 4},
        {"Player": "B", "Team": "CCC", "Opponent": "DDD", "Market": "REB",
         "Side": "UNDER", "Line": None, "Odds": 1.8, "Projection": 8, "StdDev": 2},
        {"Player": "C", "Team": "EEE", "Opponent": "FFF", "Market": "AST",
         "Side": "OVER", "Line": 5.5, "Odds": 1.0, "Projection": 6, "StdDev": 2},
    ])
    result = calculate_edges(df)
    assert len(result) == 3
    assert result.iloc[0]["Calculation status"] == "VALID"
    invalid = result[result["Calculation status"].str.startswith("INVALID")]
    assert len(invalid) == 2
    assert invalid["Model probability"].isna().all()
    assert invalid["Calculation status"].str.contains("Line|kurs").all()


def test_invalid_market_and_side_are_row_level_errors():
    df = pd.DataFrame([{
        "Player": "A", "Team": "AAA", "Opponent": "BBB", "Market": "FG3A",
        "Side": "MAYBE", "Line": 5.5, "Odds": 1.9, "Projection": 6, "StdDev": 2,
    }])
    result = calculate_edges(df)
    assert result.iloc[0]["Calculation status"].startswith("INVALID")
    assert "nieobsługiwany rynek" in result.iloc[0]["Calculation status"]
    assert "nieprawidłowa strona" in result.iloc[0]["Calculation status"]
