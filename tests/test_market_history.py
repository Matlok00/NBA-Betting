import pandas as pd

from engine.market_history import validate_historical_lines, evaluate_historical_line_reliability


def lines_frame():
    return pd.DataFrame([
        {"PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_START_UTC": "2026-12-10T01:00:00Z",
         "CAPTURED_AT_UTC": "2026-12-10T00:30:00Z", "Market": "PTS", "Line": 24.5,
         "OverOdds": 1.91, "UnderOdds": 1.91, "Bookmaker": "Betclic"},
        {"PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_START_UTC": "2026-12-10T01:00:00Z",
         "CAPTURED_AT_UTC": "2026-12-10T00:50:00Z", "Market": "PTS", "Line": 25.5,
         "OverOdds": 1.85, "UnderOdds": 1.87, "Bookmaker": "Betclic"},
        {"PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_START_UTC": "2026-12-10T01:00:00Z",
         "CAPTURED_AT_UTC": "2026-12-10T01:05:00Z", "Market": "PTS", "Line": 26.5,
         "OverOdds": 1.80, "UnderOdds": 1.90, "Bookmaker": "Betclic"},
    ])


def test_latest_valid_pregame_quote_is_selected_and_post_tip_quote_rejected():
    clean, meta = validate_historical_lines(lines_frame())
    assert len(clean) == 1
    assert clean.iloc[0]["Line"] == 25.5
    assert meta["rejected_rows"] == 1
    assert meta["status"] == "PARTIAL"


def test_invalid_schema_fails_closed():
    clean, meta = validate_historical_lines(pd.DataFrame([{"PLAYER_ID": "p1"}]))
    assert clean.empty
    assert meta["status"] == "INVALID SCHEMA"


def test_bad_odds_market_and_timestamp_are_rejected():
    frame = lines_frame().iloc[[0]].copy()
    frame.loc[frame.index[0], "OverOdds"] = 1.0
    clean, meta = validate_historical_lines(frame)
    assert clean.empty
    assert meta["rejected_rows"] == 1


def test_forecast_matches_exact_event_player_market_and_uses_actual_line():
    forecasts = pd.DataFrame([{
        "PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_DATE": "2026-12-10",
        "Market": "PTS", "Projection": 27.0, "Predicted SD": 5.0, "Actual": 29.0,
    }])
    clean, _ = validate_historical_lines(lines_frame().iloc[[0]])
    detail, metrics, meta = evaluate_historical_line_reliability(forecasts, clean, min_forecasts=1)
    assert len(detail) == 1
    assert detail.iloc[0]["Line"] == 24.5
    assert detail.iloc[0]["Observed OVER"] == 1
    assert metrics.iloc[0]["Bookmaker"] == "Betclic"
    assert metrics.iloc[0]["Validation status"].startswith("RESEARCH ONLY")
    assert meta["matched"] == 1


def test_no_matching_event_does_not_fall_back_to_player_name_or_date_only():
    forecasts = pd.DataFrame([{
        "PLAYER_ID": "p1", "EVENT_ID": "different", "GAME_DATE": "2026-12-10",
        "Market": "PTS", "Projection": 27.0, "Predicted SD": 5.0, "Actual": 29.0,
    }])
    detail, metrics, meta = evaluate_historical_line_reliability(forecasts, lines_frame().iloc[[0]])
    assert detail.empty and metrics.empty
    assert meta["matched"] == 0


def test_integer_line_push_is_not_counted_as_binary_over_under_outcome():
    forecasts = pd.DataFrame([{
        "PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_DATE": "2026-12-10",
        "Market": "PTS", "Projection": 25.0, "Predicted SD": 5.0, "Actual": 25.0,
    }])
    frame = lines_frame().iloc[[0]].copy()
    frame.loc[frame.index[0], "Line"] = 25.0
    detail, metrics, _ = evaluate_historical_line_reliability(forecasts, frame)
    assert pd.isna(detail.iloc[0]["Observed OVER"])
    assert metrics.iloc[0]["Pushes"] == 1
    assert metrics.iloc[0]["Decisive outcomes"] == 0



def test_over_and_under_ev_use_their_own_recorded_odds():
    forecasts = pd.DataFrame([{
        "PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_DATE": "2026-12-10",
        "Market": "PTS", "Projection": 27.0, "Predicted SD": 5.0, "Actual": 29.0,
    }])
    frame = lines_frame().iloc[[0]].copy()
    frame.loc[frame.index[0], "OverOdds"] = 1.80
    frame.loc[frame.index[0], "UnderOdds"] = 2.10
    detail, _, _ = evaluate_historical_line_reliability(forecasts, frame)
    assert detail.iloc[0]["OverOdds"] == 1.80
    assert detail.iloc[0]["UnderOdds"] == 2.10
    assert detail.iloc[0]["OVER EV / 1u"] != detail.iloc[0]["UNDER EV / 1u"]


def test_null_identifiers_are_rejected_not_stringified_as_nan():
    frame = lines_frame().iloc[[0]].copy()
    frame.loc[frame.index[0], "PLAYER_ID"] = None
    clean, meta = validate_historical_lines(frame)
    assert clean.empty
    assert meta["rejected_rows"] == 1


def test_duplicate_forecast_keys_fail_closed_without_many_to_many_merge():
    forecasts = pd.DataFrame([
        {"PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_DATE": "2026-12-10",
         "Market": "PTS", "Projection": 27.0, "Predicted SD": 5.0, "Actual": 29.0},
        {"PLAYER_ID": "p1", "EVENT_ID": "g1", "GAME_DATE": "2026-12-10",
         "Market": "PTS", "Projection": 28.0, "Predicted SD": 5.0, "Actual": 29.0},
    ])
    detail, metrics, meta = evaluate_historical_line_reliability(forecasts, lines_frame().iloc[[0]])
    assert detail.empty and metrics.empty
    assert meta["status"] == "DUPLICATE FORECAST KEYS"
