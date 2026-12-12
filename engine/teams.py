"""Shared team identifiers and abbreviation normalisation.

ESPN and NBA Stats disagree on some abbreviations (ESPN: WSH, UTAH, NO, NY, SA,
GS; NBA Stats: WAS, UTA, NOP, NYK, SAS, GSW). Everything in the app is
normalised to the NBA Stats style so that frames from both sources can be joined.
"""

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
    abbr = str(value or "").upper().strip()
    return TEAM_ALIASES.get(abbr, abbr)


def canonicalize_team_column(frame, column="TEAM_ABBREVIATION"):
    """Return a copy of ``frame`` with ``column`` normalised; None -> empty frame."""
    if frame is None:
        import pandas as pd
        return pd.DataFrame()
    if frame.empty or column not in frame.columns:
        return frame
    out = frame.copy()
    out[column] = out[column].map(canonical_team_abbr)
    return out
