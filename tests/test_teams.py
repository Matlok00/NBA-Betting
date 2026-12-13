"""Team identifier and merged-frame normalization tests."""
import pandas as pd

from engine.teams import canonicalize_team_column


def test_canonicalize_team_column_coalesces_duplicate_metric_and_team_columns():
    frame = pd.DataFrame(
        [["WSH", None, 98.0, None], ["UTAH", "UTA", None, 101.5]],
        columns=["TEAM_ABBREVIATION", "TEAM_ABBREVIATION", "PACE", "PACE"],
    )
    result = canonicalize_team_column(frame)
    assert not result.columns.duplicated().any()
    assert result["TEAM_ABBREVIATION"].tolist() == ["WAS", "UTA"]
    assert result["PACE"].tolist() == [98.0, 101.5]


def test_canonicalize_team_column_keeps_first_non_null_duplicate_value():
    frame = pd.DataFrame(
        [["LAL", 100.0, 99.0], ["DEN", None, 97.0]],
        columns=["TEAM_ABBREVIATION", "PACE", "PACE"],
    )
    result = canonicalize_team_column(frame)
    assert result["PACE"].tolist() == [100.0, 97.0]


def test_canonical_team_abbr_keeps_null_like_values_empty():
    import numpy as np
    from engine.teams import canonical_team_abbr

    for value in (None, np.nan, pd.NA, "nan", " None ", "null", "<NA>", "NaT"):
        assert canonical_team_abbr(value) == ""


def test_canonicalize_team_column_does_not_create_fake_nan_team():
    import numpy as np

    frame = pd.DataFrame(
        {"TEAM_ABBREVIATION": ["LAL", pd.NA, np.nan, "WSH"]}
    )
    result = canonicalize_team_column(frame)
    assert result["TEAM_ABBREVIATION"].tolist() == ["LAL", "", "", "WAS"]


def test_teams_with_metric_checks_values_not_row_count():
    from engine.teams import teams_with_metric

    team_frame = pd.DataFrame([
        {"TEAM_ABBREVIATION": "LAL", "PACE": 101.0},
        {"TEAM_ABBREVIATION": "DEN", "PACE": pd.NA},
        {"TEAM_ABBREVIATION": "BOS", "PACE": 98.0},
    ])
    defense_frame = pd.DataFrame([
        {"TEAM_ABBREVIATION": "LAL", "OPP_PTS": 112.0},
        {"TEAM_ABBREVIATION": "DEN", "OPP_PTS": float("nan")},
        {"TEAM_ABBREVIATION": "BOS", "OPP_PTS": 108.0},
    ])
    assert teams_with_metric(team_frame, "PACE") == {"LAL", "BOS"}
    assert teams_with_metric(defense_frame, "OPP_PTS") == {"LAL", "BOS"}
    assert "DEN" not in teams_with_metric(team_frame, "MISSING_METRIC")
