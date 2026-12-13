import pandas as pd

from engine.line_state import line_input_signature


def sample():
    return pd.DataFrame([
        {"Player": "A", "Market": "PTS", "Side": "OVER", "Line": 24.5, "Odds": 1.9},
        {"Player": "B", "Market": "REB", "Side": "UNDER", "Line": 8.5, "Odds": 1.8},
    ])


def test_signature_is_stable_for_identical_inputs():
    assert line_input_signature(sample(), "2026-12-13", "DUAL SOURCE", True) == (
        line_input_signature(sample(), "2026-12-13", "DUAL SOURCE", True)
    )


def test_signature_changes_when_line_side_or_odds_change():
    original = line_input_signature(sample(), "2026-12-13", "DUAL SOURCE", True)
    changed = sample()
    changed.loc[0, "Line"] = 25.5
    assert line_input_signature(changed, "2026-12-13", "DUAL SOURCE", True) != original
    changed = sample()
    changed.loc[0, "Side"] = "UNDER"
    assert line_input_signature(changed, "2026-12-13", "DUAL SOURCE", True) != original
    changed = sample()
    changed.loc[0, "Odds"] = 2.05
    assert line_input_signature(changed, "2026-12-13", "DUAL SOURCE", True) != original


def test_signature_changes_when_confirmation_injury_or_slate_changes():
    frame = sample()
    original = line_input_signature(frame, "2026-12-13", "DUAL SOURCE", True)
    assert line_input_signature(frame, "2026-12-13", "SINGLE SOURCE", True) != original
    assert line_input_signature(frame, "2026-12-13", "DUAL SOURCE", False) != original
    assert line_input_signature(frame, "2026-12-14", "DUAL SOURCE", True) != original


def test_missing_values_are_stable():
    frame = pd.DataFrame([{"Player": "A", "Line": None, "Odds": float("nan")}])
    assert line_input_signature(frame, "date", "NO DATA", False) == (
        line_input_signature(frame.copy(), "date", "NO DATA", False)
    )
