import pytest

from engine.minutes import project_minutes


def test_minutes_projection_uses_season_shrunk_recent_trend():
    result = project_minutes(
        season_minutes=34.0, recent10_minutes=36.0, recent5_minutes=38.0,
        season_games=20, recent10_games=10, recent5_games=5
    )
    # L10/L5 are overlapping; recent rate is 70/30 and capped at 45% weight.
    assert result["projected_minutes"] == pytest.approx(35.2, abs=0.1)
    assert result["recent_weight_pct"] == 45.0
    assert result["role_signal"] == "MINUTES STABLE"
    assert result["confidence"] == "HIGH — SEASON + L10"


def test_minutes_recent_weight_shrinks_with_small_sample():
    result = project_minutes(
        season_minutes=30.0, recent10_minutes=36.0, recent5_minutes=38.0,
        season_games=20, recent10_games=3, recent5_games=2
    )
    assert result["recent_weight_pct"] == 15.0
    assert result["projected_minutes"] < 32.0
    assert result["confidence"] == "MEDIUM — PARTIAL SAMPLE"


def test_minutes_recent_only_is_explicitly_limited():
    result = project_minutes(
        season_minutes=None, recent10_minutes=34.0, recent5_minutes=36.0,
        recent10_games=8, recent5_games=5
    )
    assert result["projected_minutes"] == pytest.approx(34.6)
    assert result["recent_weight_pct"] == 100.0
    assert result["confidence"] == "LIMITED — RECENT ONLY"


def test_minutes_without_any_baseline_returns_no_projection():
    result = project_minutes(None, None, None)
    assert result["projected_minutes"] is None
    assert result["confidence"] == "NO DATA"


def test_injury_minutes_are_never_fabricated_by_minutes_baseline():
    result = project_minutes(32.0, 38.0, 39.0, 20, 10, 5)
    assert result["injury_adjustment_minutes"] == 0.0


def test_invalid_negative_and_over_48_minute_inputs_are_ignored():
    result = project_minutes(
        season_minutes=52.0, recent10_minutes=34.0, recent5_minutes=-4.0,
        season_games=20, recent10_games=10, recent5_games=5
    )
    assert result["projected_minutes"] == 34.0
    assert result["recent_weight_pct"] == 100.0
    assert result["confidence"] == "LIMITED — RECENT ONLY"
    assert result["input_quality"] == "PARTIAL — INVALID MINUTES IGNORED: season, L5"


def test_all_invalid_minute_sources_produce_no_projection():
    result = project_minutes(
        season_minutes=-2.0, recent10_minutes=55.0, recent5_minutes=0.0,
        season_games=20, recent10_games=10, recent5_games=5
    )
    assert result["projected_minutes"] is None
    assert result["confidence"] == "NO DATA"
    assert "INVALID MINUTES IGNORED" in result["input_quality"]


def test_invalid_recent_window_does_not_inflate_recent_blend_weight():
    result = project_minutes(
        season_minutes=30.0, recent10_minutes=35.0, recent5_minutes=-4.0,
        season_games=20, recent10_games=10, recent5_games=5
    )
    assert result["recent_weight_pct"] == 30.0
    assert result["projected_minutes"] == 31.5
    assert "L5" in result["input_quality"]
