"""Stable signatures for manual bookmaker line editor state."""
import pandas as pd


def line_input_signature(frame, slate_date, injury_status, confirmed):
    """Return a deterministic signature for all inputs that affect line evaluation."""
    if frame is None:
        return (str(slate_date), str(injury_status), bool(confirmed), (), ())
    columns = tuple(str(column) for column in frame.columns)
    rows = []
    for values in frame.itertuples(index=False, name=None):
        normalized = []
        for value in values:
            try:
                missing = pd.isna(value)
            except (TypeError, ValueError):
                missing = False
            normalized.append(None if missing else str(value))
        rows.append(tuple(normalized))
    return (
        str(slate_date),
        str(injury_status),
        bool(confirmed),
        columns,
        tuple(rows),
    )
