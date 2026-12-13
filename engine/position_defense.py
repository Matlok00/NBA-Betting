"""Position-specific opponent defense from ESPN player game logs.

Each row represents one opponent-team / position / game. Player box-score lines
are summed within that game, then averaged across team-games. Position is the
player's current ESPN roster position, so this is a transparent proxy rather
than a historical lineup/position reconstruction. It is context only: no
projection adjustment is applied in this build.
"""
import math
import pandas as pd

from .teams import canonical_team_abbr

MARKETS = {
    "PTS": "PTS", "REB": "REB", "AST": "AST", "3PM": "FG3M",
    "FGA": "FGA", "STL": "STL", "BLK": "BLK",
}
MIN_TEAM_GAMES = 5
MIN_PLAYERS = 3


def normalize_position(value):
    """Map explicit ESPN position labels to PG/SG/SF/PF/C; unknown stays unknown."""
    if isinstance(value, dict):
        value = (value.get("abbreviation") or value.get("displayName")
                 or value.get("name") or "")
    text = str(value or "").strip().upper()
    aliases = {
        "PG": "PG", "POINT GUARD": "PG", "POINT-GUARD": "PG",
        "SG": "SG", "SHOOTING GUARD": "SG", "SHOOTING-GUARD": "SG",
        "SF": "SF", "SMALL FORWARD": "SF", "SMALL-FORWARD": "SF",
        "PF": "PF", "POWER FORWARD": "PF", "POWER-FORWARD": "PF",
        "C": "C", "CENTER": "C", "CENTRE": "C",
    }
    return aliases.get(text)


def _numeric(frame, columns):
    out = frame.copy()
    for col in columns:
        if col not in out:
            out[col] = pd.NA
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def build_position_defense_profile(game_logs, roster,
                                   min_team_games=MIN_TEAM_GAMES,
                                   min_players=MIN_PLAYERS,
                                   as_of_date=None):
    """Build opponent × position observed per-player-game rates, not team totals."""
    columns = ["Opponent", "Position", "Team-games", "Player-games", "Players",
               "Status"]
    for market in MARKETS:
        columns.extend([f"Observed {market}/player-game",
                        f"League {market}/player-game", f"{market} factor"])
    if (game_logs is None or game_logs.empty or roster is None or roster.empty
            or not {"PLAYER_ID", "POSITION"}.issubset(roster.columns)
            or not {"PLAYER_ID", "EVENT_ID", "OPPONENT"}.issubset(game_logs.columns)):
        return pd.DataFrame(columns=columns), {
            "status": "NO DATA", "log_rows": 0, "positioned_players": 0,
            "profile_rows": 0, "covered_rows": 0,
            "errors": ["Missing logs, roster positions or game identifiers."]
        }

    positions = roster[["PLAYER_ID", "POSITION"]].copy()
    positions["PLAYER_ID"] = positions["PLAYER_ID"].astype(str)
    positions["Position"] = positions["POSITION"].map(normalize_position)
    positions = positions.dropna(subset=["Position"]).drop_duplicates("PLAYER_ID")
    if positions.empty:
        return pd.DataFrame(columns=columns), {
            "status": "NO POSITION DATA", "log_rows": len(game_logs),
            "positioned_players": 0, "profile_rows": 0, "covered_rows": 0,
            "errors": ["ESPN roster did not provide recognised position labels."]
        }

    stats = list(MARKETS.values())
    logs = game_logs.copy()
    if as_of_date is not None:
        if "GAME_DATE" not in logs.columns:
            return pd.DataFrame(columns=columns), {
                "status": "NO DATA", "log_rows": int(len(logs)),
                "positioned_players": int(positions["PLAYER_ID"].nunique()),
                "profile_rows": 0, "covered_rows": 0,
                "as_of_date_exclusive": str(as_of_date),
                "errors": ["GAME_DATE required for strict as-of filtering."]
            }
        dates = pd.to_datetime(logs["GAME_DATE"], errors="coerce", utc=True)
        cutoff = pd.Timestamp(as_of_date)
        cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
        logs = logs.loc[dates < cutoff].copy()
    logs["PLAYER_ID"] = logs["PLAYER_ID"].astype(str)
    logs["OPPONENT"] = logs["OPPONENT"].fillna("").map(canonical_team_abbr)
    logs["EVENT_ID"] = logs["EVENT_ID"].astype(str)
    logs = logs.merge(positions[["PLAYER_ID", "Position"]], on="PLAYER_ID",
                      how="inner", validate="many_to_one")
    logs = logs[(logs["OPPONENT"].astype(str).str.len() > 0)
                & (logs["EVENT_ID"].str.len() > 0)].copy()
    if logs.empty:
        return pd.DataFrame(columns=columns), {
            "status": "NO MATCHED LOGS", "log_rows": len(game_logs),
            "positioned_players": int(positions["PLAYER_ID"].nunique()),
            "profile_rows": 0, "covered_rows": 0, "errors": []
        }

    logs = _numeric(logs, stats)
    logs = logs.drop_duplicates(["PLAYER_ID", "EVENT_ID"])
    # These are observed stats per sampled player-game, not full position totals:
    # current-slate rosters do not contain every player who faced the opponent.
    league = logs.groupby("Position")[stats].mean()
    rows = []
    for (opponent, position), group in logs.groupby(["OPPONENT", "Position"]):
        team_games = int(group["EVENT_ID"].nunique())
        player_games = int(len(group))
        player_ids = int(group["PLAYER_ID"].nunique())
        row = {
            "Opponent": opponent, "Position": position,
            "Team-games": team_games, "Player-games": player_games,
            "Players": player_ids,
            "Status": "SUFFICIENT SLATE SAMPLE" if team_games >= int(min_team_games)
                      and player_ids >= int(min_players) else "INSUFFICIENT SAMPLE",
        }
        means = group[stats].mean()
        baseline = league.loc[position]
        for market, stat in MARKETS.items():
            value, league_value = means.get(stat), baseline.get(stat)
            row[f"Observed {market}/player-game"] = (
                round(float(value), 3) if pd.notna(value) else math.nan
            )
            row[f"League {market}/player-game"] = (
                round(float(league_value), 3) if pd.notna(league_value) else math.nan
            )
            row[f"{market} factor"] = (
                round(float(value) / float(league_value), 4)
                if pd.notna(value) and pd.notna(league_value) and float(league_value) > 0
                else math.nan
            )
        rows.append(row)

    profile = pd.DataFrame(rows)
    covered = int((profile["Status"] == "SUFFICIENT SLATE SAMPLE").sum()) if not profile.empty else 0
    return profile, {
        "status": "OK" if covered else ("PARTIAL" if not profile.empty else "NO DATA"),
        "log_rows": int(len(logs)),
        "positioned_players": int(positions["PLAYER_ID"].nunique()),
        "profile_rows": int(len(profile)), "covered_rows": covered,
        "min_team_games": int(min_team_games), "min_players": int(min_players),
        "position_games": {
            str(k): int(v) for k, v in logs.groupby("Position")["EVENT_ID"].nunique().to_dict().items()
        },
        "sample_scope": "Current slate roster players only; per-player-game rates, not full team totals.",
        "position_definition": "Current ESPN roster position applied to historical player logs.",
        "as_of_date_exclusive": str(as_of_date) if as_of_date is not None else "NOT SET",
        "errors": [],
    }


def attach_position_defense_context(projections, roster, profile):
    """Attach position matchup evidence to projections without changing projections."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy()
    result = projections.copy()
    derived = ["Position", "Position defense status", "Position defense team-games",
               "Position defense player-games", "Position defense players"]
    derived += [f"Position {market} factor" for market in MARKETS]
    result = result.drop(columns=derived, errors="ignore")
    if roster is None or roster.empty or profile is None or profile.empty:
        result["Position"] = pd.NA
        result["Position defense status"] = "NO DATA"
        return result

    pos = roster[["PLAYER_ID", "POSITION"]].copy()
    pos["Player ID"] = pos["PLAYER_ID"].astype(str)
    pos["Position"] = pos["POSITION"].map(normalize_position)
    pos = pos[["Player ID", "Position"]].drop_duplicates("Player ID")
    result["Player ID"] = result["Player ID"].astype(str)
    result = result.merge(pos, on="Player ID", how="left", validate="many_to_one")
    use = profile.copy()
    factor_cols = [f"{market} factor" for market in MARKETS]
    keep = ["Opponent", "Position", "Team-games", "Player-games", "Players", "Status"] + factor_cols
    use = use[keep].rename(columns={
        f"{market} factor": f"Position {market} factor" for market in MARKETS
    })
    result = result.merge(use, on=["Opponent", "Position"], how="left",
                          validate="many_to_one")
    result = result.rename(columns={
        "Team-games": "Position defense team-games",
        "Player-games": "Position defense player-games",
        "Players": "Position defense players",
        "Status": "Position defense status",
    })
    result["Position defense status"] = result["Position defense status"].fillna("NO MATCHUP SAMPLE")
    return result
