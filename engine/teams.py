"""Shared team identifiers and abbreviation normalisation.

ESPN and NBA Stats disagree on some abbreviations (ESPN: WSH, UTAH, NO, NY, SA,
GS; NBA Stats: WAS, UTA, NOP, NYK, SAS, GSW). Everything in the app is
normalised to the NBA Stats style so that frames from both sources can be joined.
"""

TEAM_NORMALIZATION_VERSION = 4

# ESPN team IDs are stable.
ESPN_TEAM_IDS = {
    "ATL": "1", "BOS": "2", "BKN": "17", "CHA": "30", "CHI": "4", "CLE": "5",
    "DAL": "6", "DEN": "7", "DET": "8", "GSW": "9", "HOU": "10", "IND": "11",
    "LAC": "12", "LAL": "13", "MEM": "29", "MIA": "14", "MIL": "15", "MIN": "16",
    "NOP": "3", "NYK": "18", "OKC": "25", "ORL": "19", "PHI": "20", "PHX": "21",
    "POR": "22", "SAC": "23", "SAS": "24", "TOR": "28", "UTA": "26", "WAS": "27",
}

TEAM_ALIASES = {
    "SA": "SAS", "NO": "NOP", "GS": "GSW", "NY": "NYK", "PHO": "PHX",
    "WSH": "WAS", "UTAH": "UTA",
}

# Aliases resolve to the same ESPN ID as their canonical abbreviation.
for _alias, _canonical in TEAM_ALIASES.items():
    ESPN_TEAM_IDS[_alias] = ESPN_TEAM_IDS[_canonical]

TEAM_ABBR_BY_ESPN_ID = {
    team_id: abbr
    for abbr, team_id in ESPN_TEAM_IDS.items()
    if abbr not in TEAM_ALIASES
}


def canonical_team_abbr(value):
    """Normalize a scalar team label; null-like values stay empty, never 'NAN'."""
    import pandas as pd

    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    abbr = str(value).upper().strip()
    if abbr.lower() in {"", "nan", "none", "null", "<na>", "nat"}:
        return ""
    return TEAM_ALIASES.get(abbr, abbr)


def _coalesce_duplicate_columns(frame):
    """Collapse duplicate labels, keeping the first non-null value per row."""
    import pandas as pd

    if frame is None:
        return pd.DataFrame()
    if not frame.columns.duplicated().any():
        return frame.copy()
    data = {}
    for label in dict.fromkeys(frame.columns):
        positions = [i for i, current in enumerate(frame.columns) if current == label]
        values = frame.iloc[:, positions[0]].copy()
        for position in positions[1:]:
            values = values.where(values.notna(), frame.iloc[:, position])
        data[label] = values
    return pd.DataFrame(data, index=frame.index)


def canonicalize_team_column(frame, column="TEAM_ABBREVIATION"):
    """Return a deduplicated copy with canonical team abbreviations; None -> empty."""
    if frame is None:
        import pandas as pd
        return pd.DataFrame()
    out = _coalesce_duplicate_columns(frame)
    if out.empty or column not in out.columns:
        return out
    out[column] = out[column].map(canonical_team_abbr)
    return out


def teams_with_metric(frame, metric):
    """Return canonical teams with a finite, non-null value for one metric."""
    import pandas as pd

    normalized = canonicalize_team_column(frame)
    if (normalized.empty or metric not in normalized.columns
            or "TEAM_ABBREVIATION" not in normalized.columns):
        return set()
    values = pd.to_numeric(normalized[metric], errors="coerce")
    valid = values.notna() & normalized["TEAM_ABBREVIATION"].ne("")
    return set(normalized.loc[valid, "TEAM_ABBREVIATION"].astype(str))
