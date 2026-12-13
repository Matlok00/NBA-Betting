import pandas as pd
import pytest

from engine.backtest import walk_forward_backtest
from engine.projections import build_player_projections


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



def test_walk_forward_replays_live_minutes_rate_and_shot_projection_core():
    logs = sample_logs(13)
    logs["FGM"] = [7 + (i % 2) for i in range(len(logs))]
    logs["FG3A"] = [5 + (i % 2) for i in range(len(logs))]
    logs["FTA"] = [4 + (i % 2) for i in range(len(logs))]
    logs["FTM"] = [2 + (i % 2) for i in range(len(logs))]
    history = logs.iloc[:-1].copy()
    forecasts, _ = walk_forward_backtest(logs, min_history=5, window=10)
    target_date = pd.Timestamp("2026-11-13T00:00:00Z")
    replay = forecasts[forecasts["GAME_DATE"] == target_date]
    season = history.select_dtypes(include=["number"]).mean().to_dict()
    season.update({
        "PLAYER_ID": "p1", "PLAYER_NAME": "Player One",
        "TEAM_ABBREVIATION": "BOS", "GP": len(history),
    })
    recent10 = history.tail(10).select_dtypes(include=["number"]).mean().to_dict()
    recent10.update({"PLAYER_ID": "p1", "PLAYER_NAME": "Player One",
                     "TEAM_ABBREVIATION": "BOS", "GP": 10})
    recent5 = history.tail(5).select_dtypes(include=["number"]).mean().to_dict()
    recent5.update({"PLAYER_ID": "p1", "PLAYER_NAME": "Player One",
                    "TEAM_ABBREVIATION": "BOS", "GP": 5})
    live_core = build_player_projections(
        pd.DataFrame([season]), recent_stats_10=pd.DataFrame([recent10]),
        recent_stats_5=pd.DataFrame([recent5]), opponent_by_team={"BOS": "NYK"}
    )
    for market in ("PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK", "PRA", "PR", "PA"):
        expected = live_core[live_core["Market"] == market]["Projection"].iloc[0]
        actual = replay[replay["Market"] == market]["Projection"].iloc[0]
        assert actual == pytest.approx(expected, abs=0.02), market


def test_walk_forward_removes_duplicate_player_event_rows():
    logs = sample_logs(13)
    duplicate = logs.iloc[[5]].copy()
    duplicate["PTS"] = 9999
    combined = pd.concat([logs, duplicate], ignore_index=True)
    forecasts, metrics = walk_forward_backtest(combined, min_history=5)
    assert metrics["Duplicate input rows removed"].eq(1).all()
    early = forecasts[forecasts["GAME_DATE"] < pd.Timestamp("2026-11-13T00:00:00Z")]
    assert early["Actual"].max() < 100



def test_walk_forward_reports_season_and_recent10_baselines_per_market():
    forecasts, metrics = walk_forward_backtest(sample_logs(24), min_history=5)
    assert {"Season baseline projection", "Recent10 baseline projection",
            "Season baseline error", "Recent10 baseline error"}.issubset(forecasts.columns)
    assert {"Season baseline MAE", "MAE improvement vs season %",
            "Model beats season baseline %", "Recent10 baseline MAE",
            "MAE improvement vs recent10 %"}.issubset(metrics.columns)
    pts = forecasts[forecasts["Market"] == "PTS"]
    assert pts["Season baseline projection"].notna().all()
    assert pts["Recent10 baseline projection"].notna().all()
    assert metrics.loc[metrics["Market"] == "PTS", "Season baseline N"].iloc[0] == len(pts)


def test_composite_benchmarks_are_sums_of_paired_component_baselines():
    forecasts, _ = walk_forward_backtest(sample_logs(20), min_history=5)
    by_date = forecasts.pivot(index="GAME_DATE", columns="Market",
                              values="Season baseline projection")
    pra = forecasts[forecasts["Market"] == "PRA"].set_index("GAME_DATE")
    common = pra.index.intersection(by_date.dropna(subset=["PTS", "REB", "AST"]).index)
    assert len(common) > 0
    expected = by_date.loc[common, ["PTS", "REB", "AST"]].sum(axis=1)
    pd.testing.assert_series_equal(
        pra.loc[common, "Season baseline projection"].sort_index(),
        expected.sort_index(), check_names=False
    )


def test_benchmark_metrics_do_not_use_future_game_outcomes():
    original = sample_logs(24)
    altered = original.copy()
    altered.loc[altered["EVENT_ID"] == "g23", ["PTS", "REB", "AST"]] = [1000, 1000, 1000]
    base, _ = walk_forward_backtest(original, min_history=5)
    changed, _ = walk_forward_backtest(altered, min_history=5)
    target_date = pd.Timestamp("2026-11-23T00:00:00Z")
    base_early = base[base["GAME_DATE"] < target_date].reset_index(drop=True)
    changed_early = changed[changed["GAME_DATE"] < target_date].reset_index(drop=True)
    pd.testing.assert_frame_equal(base_early, changed_early)
