import pandas as pd

from engine.probability_validation import evaluate_probability_reliability


def forecast_frame(n=40):
    rows = []
    for i in range(n):
        rows.append({
            "PLAYER_ID": f"p{i % 8}",
            "EVENT_ID": f"game{i:03d}",
            "Market": "PTS" if i % 2 == 0 else "PRA",
            "Projection": 20.0 + (i % 5),
            "Predicted SD": 5.0 + (i % 3),
            "Actual": 18.0 + (i % 9),
        })
    return pd.DataFrame(rows)


def test_probability_validation_uses_three_predeclared_synthetic_thresholds():
    scenarios, metrics = evaluate_probability_reliability(forecast_frame())
    assert len(scenarios) == 120
    assert scenarios.groupby(["PLAYER_ID", "EVENT_ID"]).size().eq(3).all()
    assert set(scenarios["Threshold offset SD"].unique()) == {-0.5, 0.0, 0.5}
    assert set(metrics["Market"]) == {"PTS", "PRA"}


def test_probability_validation_is_explicitly_not_bookmaker_calibration():
    _, metrics = evaluate_probability_reliability(forecast_frame(), min_forecasts=10)
    assert metrics["Probability validation status"].str.startswith(
        "RESEARCH ONLY — SYNTHETIC THRESHOLDS"
    ).all()


def test_probability_validation_requires_enough_unique_player_games():
    _, metrics = evaluate_probability_reliability(forecast_frame(12), min_forecasts=100)
    assert metrics["Probability validation status"].str.startswith(
        "INSUFFICIENT OOS FORECASTS"
    ).all()


def test_actual_results_do_not_change_generated_probabilities_or_lines():
    original = forecast_frame()
    altered = original.copy()
    altered.loc[altered.index[-1], "Actual"] = 10000
    first, _ = evaluate_probability_reliability(original)
    second, _ = evaluate_probability_reliability(altered)
    columns = ["PLAYER_ID", "EVENT_ID", "Market", "Threshold offset SD",
               "Synthetic line", "Predicted OVER probability"]
    pd.testing.assert_frame_equal(first[columns], second[columns])


def test_invalid_and_empty_inputs_fail_closed():
    scenarios, metrics = evaluate_probability_reliability(pd.DataFrame())
    assert scenarios.empty and metrics.empty
    bad = forecast_frame().drop(columns=["Predicted SD"])
    scenarios, metrics = evaluate_probability_reliability(bad)
    assert scenarios.empty and metrics.empty
