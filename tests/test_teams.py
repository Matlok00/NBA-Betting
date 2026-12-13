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
