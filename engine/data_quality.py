"""Roster-level data integrity checks before player/stat joins.

The slate roster is the allowed team universe. Records with invalid IDs, duplicate
player IDs, or teams outside that universe are excluded rather than guessed.
"""
import pandas as pd

from .teams import canonical_team_abbr

ROSTER_VALIDATION_VERSION = 3


def validate_player_roster(players, expected_teams):
    if players is None or players.empty:
        expected = sorted(set(expected_teams or []))
        return pd.DataFrame(), {"expected_teams": expected, "found_teams": [],
            "missing_teams": expected, "unexpected_teams": [], "duplicate_ids": 0,
            "invalid_ids": 0, "unexpected_rows_dropped": 0, "rows_dropped": 0,
            "missing_core_values": 0}

    frame = players.copy()
    expected = {canonical_team_abbr(x) for x in (expected_teams or []) if canonical_team_abbr(x)}
    if "PLAYER_ID" not in frame.columns or "TEAM_ABBREVIATION" not in frame.columns:
        raise ValueError("ESPN roster missing required PLAYER_ID or TEAM_ABBREVIATION column")
    frame["PLAYER_ID"] = frame["PLAYER_ID"].fillna("").astype(str).str.strip()
    null_id_tokens = {"", "nan", "none", "null", "<na>", "nat"}
    invalid_player_id = frame["PLAYER_ID"].str.lower().isin(null_id_tokens)
    frame.loc[invalid_player_id, "PLAYER_ID"] = ""
    frame["TEAM_ABBREVIATION"] = frame["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    invalid_mask = frame["PLAYER_ID"].eq("") | frame["TEAM_ABBREVIATION"].eq("")
    invalid_ids = int(invalid_mask.sum())
    frame = frame.loc[~invalid_mask].copy()
    duplicate_mask = frame["PLAYER_ID"].duplicated(keep=False)
    duplicate_ids = int(frame.loc[duplicate_mask, "PLAYER_ID"].nunique())
    frame = frame.loc[~duplicate_mask].copy()
    unexpected_mask = ~frame["TEAM_ABBREVIATION"].isin(expected)
    unexpected_teams = sorted(frame.loc[unexpected_mask, "TEAM_ABBREVIATION"].unique().tolist())
    unexpected_rows_dropped = int(unexpected_mask.sum())
    frame = frame.loc[~unexpected_mask].copy()
    found = sorted(frame["TEAM_ABBREVIATION"].dropna().unique().tolist())
    missing = sorted(expected - set(found))
    core = [c for c in ("MIN", "PTS", "REB", "AST") if c in frame.columns]
    missing_core_values = int(frame[core].isna().sum().sum()) if core else 0
    rows_dropped = len(players) - len(frame)
    return frame.reset_index(drop=True), {
        "expected_teams": sorted(expected), "found_teams": found, "missing_teams": missing,
        "unexpected_teams": unexpected_teams, "duplicate_ids": duplicate_ids,
        "invalid_ids": invalid_ids, "unexpected_rows_dropped": unexpected_rows_dropped,
        "rows_dropped": rows_dropped, "missing_core_values": missing_core_values}
