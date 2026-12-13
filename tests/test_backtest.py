import pandas as pd

from engine.backtest import walk_forward_backtest


def sample_logs(n=14):
    rows = []
    for i in range(n):
        rows.append({
            "PLAYER_ID": "p1", "PLAYER_NAME": "Player One", "TEAM_ABBREVIATION": "BOS",
            "OPPONENT": "NYK", "EVENT_ID": f"g{i:02d}",
            "GAME_DATE": f"2026-11-{i+1:02d}T00:00:00Z",
            "MIN": 30 + (i % 3), "PTS": 20 + (i % 5), "REB": 5 + (i % 3),
            "AST": 4 + (i % 2), "FG3M": 2 + (i % 2), "FGA": 15 + (i % 4),
            "STL": i % 2, "BLK": (i + 1) % 2,
        })
    return pd.DataFrame(rows)


def test_walk_forward_uses_only_games_before_prediction_date():
    logs = sample_logs()
    forecasts, _ = walk_forward_backtest(logs, min_history=5)
    target = forecasts[forecasts["GAME_DATE"] == pd.Timestamp("2026-11-06T00:00:00Z")]
    assert not target.empty
    assert target["History games"].max() == 5


def test_future_game_changes_cannot_change_earlier_predictions():
    original = sample_logs()
    altered = original.copy()
    altered.loc[altered["EVENT_ID"] == "g13", "PTS"] = 1000
    base, _ = walk_forward_backtest(original, min_history=5)
    changed, _ = walk_forward_backtest(altered, min_history=5)
    base_early = base[base["GAME_DATE"] < pd.Timestamp("2026-11-14T00:00:00Z")]
    changed_early = changed[changed["GAME_DATE"] < pd.Timestamp("2026-11-14T00:00:00Z")]
    pd.testing.assert_frame_equal(
        base_early.reset_index(drop=True), changed_early.reset_index(drop=True)
    )


def test_same_day_results_do_not_leak_between_players():
    logs = sample_logs()
    second = logs.copy()
    second["PLAYER_ID"] = "p2"
    second["PLAYER_NAME"] = "Player Two"
    second.loc[second["GAME_DATE"] == "2026-11-14T00:00:00Z", "PTS"] = 999
    combined = pd.concat([logs, second], ignore_index=True)
    forecasts, _ = walk_forward_backtest(combined, min_history=5)
    first_player = forecasts[
        (forecasts["PLAYER_ID"] == "p1")
        & (forecasts["GAME_DATE"] == pd.Timestamp("2026-11-14T00:00:00Z"))
        & (forecasts["Market"] == "PTS")
    ].iloc[0]
    assert first_player["Projection"] < 100


def test_composite_markets_use_paired_game_outcomes():
    forecasts, metrics = walk_forward_backtest(sample_logs(), min_history=5)
    row = forecasts[(forecasts["Market"] == "PRA")].iloc[0]
    assert row["Actual"] == row["Projection"] + row["Error"] * -1
    assert {"PRA", "PR", "PA"}.issubset(set(metrics["Market"]))


def test_calibration_only_uses_prior_out_of_sample_errors():
    forecasts, _ = walk_forward_backtest(sample_logs(30), min_history=5, min_calibration_n=3)
    calibrated = forecasts[forecasts["Volatility status"].str.startswith("CALIBRATED")]
    assert not calibrated.empty
    assert (calibrated["GAME_DATE"] > pd.Timestamp("2026-11-01T00:00:00Z")).all()
    assert calibrated["Calibration sample"].ge(3).all()


def test_invalid_or_empty_input_returns_empty_outputs():
    forecasts, metrics = walk_forward_backtest(pd.DataFrame())
    assert forecasts.empty and metrics.empty



def test_empirical_volatility_uses_paired_composite_game_logs_and_cutoff():
    from engine.backtest import apply_empirical_volatility

    logs = sample_logs(14)
    projections = pd.DataFrame([
        {"Player ID":"p1","Market":"PTS","Estimated SD":7.0,"Volatility status":"PROXY"},
        {"Player ID":"p1","Market":"PRA","Estimated SD":pd.NA,
         "Volatility status":"NO DATA — COMPOSITE"},
    ])
    cutoff = "2026-11-11T00:00:00Z"
    result, meta = apply_empirical_volatility(
        projections, logs, as_of_date=cutoff, min_games=8, window=20
    )
    eligible = logs[pd.to_datetime(logs["GAME_DATE"], utc=True) < pd.Timestamp(cutoff)]
    expected_pra_sd = (eligible["PTS"] + eligible["REB"] + eligible["AST"]).std(ddof=1)
    composite = result[result["Market"] == "PRA"].iloc[0]
    assert composite["Estimated SD"] == round(expected_pra_sd, 2)
    assert "NOT OOS CALIBRATED" in composite["Volatility status"]
    assert meta["updated"] == 2


def test_empirical_volatility_does_not_use_future_games():
    from engine.backtest import apply_empirical_volatility

    logs = sample_logs(14)
    projections = pd.DataFrame([
        {"Player ID":"p1","Market":"PTS","Estimated SD":7.0,"Volatility status":"PROXY"}
    ])
    first, _ = apply_empirical_volatility(
        projections, logs, as_of_date="2026-11-11T00:00:00Z", min_games=8
    )
    altered = logs.copy()
    altered.loc[altered["EVENT_ID"] == "g13", "PTS"] = 10000
    second, _ = apply_empirical_volatility(
        projections, altered, as_of_date="2026-11-11T00:00:00Z", min_games=8
    )
    assert first.loc[0, "Estimated SD"] == second.loc[0, "Estimated SD"]


def test_empirical_volatility_keeps_proxy_when_sample_is_too_small():
    from engine.backtest import apply_empirical_volatility

    projections = pd.DataFrame([
        {"Player ID":"p1","Market":"PTS","Estimated SD":6.5,"Volatility status":"PROXY"}
    ])
    result, meta = apply_empirical_volatility(
        projections, sample_logs(5), min_games=8
    )
    assert result.loc[0, "Estimated SD"] == 6.5
    assert result.loc[0, "Volatility status"] == "PROXY"
    assert meta["updated"] == 0
