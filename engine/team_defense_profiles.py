"""Current-season team defensive profile from PBP Stats opponent totals.

This is descriptive context, not a historical as-of feed. It must not be used
for historical backtests or to alter projections unless a dated snapshot is
available and independently validated.
"""
import math
import pandas as pd

from .teams import canonical_team_abbr

TEAM_DEFENSE_PROFILE_VERSION = 3
MIN_GAMES = 10
FULL_SAMPLE_GAMES = 30
MAX_RAW_FACTOR_DEVIATION = 0.25
MAX_SHRUNK_DEVIATION = 0.05

MARKETS = {
    "PTS": "OPP_PTS",
    "REB": "OPP_REB",
    "AST": "OPP_AST",
    "3PM": "OPP_FG3M",
    "3PA": "OPP_FG3A",
    "FGA": "OPP_FGA",
    "STL": "OPP_STL",
    "BLK": "OPP_BLK",
    "TOV": "OPP_TOV",
    "OREB": "OPP_OREB",
    "DREB": "OPP_DREB",
    "FTA": "OPP_FTA",
    "PUTBACK_PTS": "OPP_PUTBACK_PTS",
    "SECOND_CHANCE_PTS": "OPP_SECOND_CHANCE_PTS",
}


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def build_team_defense_profile(opponent_totals, team_stats=None):
    """Build pace-normalized league-relative opponent allowance profile.

    Input rows must come from the PBP Stats Type=Opponent get-totals response.
    GamesPlayed is required for sample quality. Rates are descriptive current-
    season snapshot values; the function never pretends they are historical.
    """
    columns = [
        "Opponent", "Market", "Allowed per game", "Pace-normalized allowed",
        "League pace-normalized average", "Raw defense factor",
        "Shrunk defense factor", "Games played", "Sample reliability",
        "Status", "Source", "Denominator", "Defense rank", "League percentile", "Defense label",
    ]
    if not isinstance(opponent_totals, pd.DataFrame) or opponent_totals.empty:
        return pd.DataFrame(columns=columns), {
            "status": "NO DATA", "teams": 0, "profile_rows": 0,
            "covered_markets": [], "errors": ["PBP Stats opponent totals unavailable."],
            "time_scope": "CURRENT SEASON SNAPSHOT — NOT HISTORICAL AS-OF",
        }

    frame = opponent_totals.copy()
    required = {"TEAM_ABBREVIATION", "OPPONENT_STATS_GAMES_PLAYED", "OPPONENT_STATS_DENOMINATOR"}
    if not required.issubset(frame.columns):
        missing = sorted(required - set(frame.columns))
        return pd.DataFrame(columns=columns), {
            "status": "SCHEMA MISMATCH", "teams": 0, "profile_rows": 0,
            "covered_markets": [],
            "errors": ["Missing required provider fields: " + ", ".join(missing)
                       + "; denominator/sample claims are not trusted."],
            "time_scope": "CURRENT SEASON SNAPSHOT — NOT HISTORICAL AS-OF",
        }
    frame["TEAM_ABBREVIATION"] = frame["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    frame["OPPONENT_STATS_GAMES_PLAYED"] = pd.to_numeric(
        frame["OPPONENT_STATS_GAMES_PLAYED"], errors="coerce"
    )
    frame = frame.dropna(subset=["TEAM_ABBREVIATION"]).copy()

    # Identical duplicate records are harmless; conflicting team rows are excluded.
    conflict_fields = ["OPPONENT_STATS_GAMES_PLAYED", "OPP_PACE"] + list(MARKETS.values())
    conflict_fields = [col for col in conflict_fields if col in frame.columns]
    conflicting_duplicates = []
    deduplicated = []
    for team, group in frame.groupby("TEAM_ABBREVIATION", sort=False):
        if len(group) > 1:
            comparable = group[conflict_fields].apply(
                lambda series: pd.to_numeric(series, errors="coerce")
            )
            if len(comparable.drop_duplicates()) > 1:
                conflicting_duplicates.append(team)
                continue
        deduplicated.append(group.iloc[0])
    frame = pd.DataFrame(deduplicated, columns=frame.columns)

    accepted_denominators = {"GamesPlayed", "OffPoss × verified PACE"}
    frame["OPPONENT_STATS_DENOMINATOR"] = frame["OPPONENT_STATS_DENOMINATOR"].astype(str).str.strip()
    invalid_denominator_teams = sorted(frame.loc[
        ~frame["OPPONENT_STATS_DENOMINATOR"].isin(accepted_denominators),
        "TEAM_ABBREVIATION"
    ].astype(str).unique().tolist())
    frame = frame[frame["OPPONENT_STATS_DENOMINATOR"].isin(accepted_denominators)].copy()
    pace_map = {}
    if isinstance(team_stats, pd.DataFrame) and not team_stats.empty:
        for _, row in team_stats.iterrows():
            team = canonical_team_abbr(row.get("TEAM_ABBREVIATION"))
            pace = _number(row.get("PACE"))
            if team and pace is not None and 70 <= pace <= 115:
                pace_map[team] = pace
    pace_values = list(pace_map.values())
    league_pace = sum(pace_values) / len(pace_values) if pace_values else None

    raw_rows = []
    for _, row in frame.iterrows():
        team = row["TEAM_ABBREVIATION"]
        games = _number(row.get("OPPONENT_STATS_GAMES_PLAYED"))
        if games is None or games < MIN_GAMES:
            continue
        pace = _number(row.get("OPP_PACE")) or pace_map.get(team)
        if pace is None or not 70 <= pace <= 115:
            continue
        for market, col in MARKETS.items():
            allowed = _number(row.get(col))
            if allowed is None or allowed < 0:
                continue
            normalized = allowed / (pace / league_pace) if league_pace else allowed
            raw_rows.append({
                "Opponent": team, "Market": market,
                "Allowed per game": allowed,
                "Pace-normalized allowed": normalized,
                "Games played": int(games),
                "Sample reliability": min(1.0, games / FULL_SAMPLE_GAMES),
                "Source": "PBP Stats get-totals Type=Opponent",
                "Denominator": str(row.get("OPPONENT_STATS_DENOMINATOR", "UNKNOWN")),
            })
    base = pd.DataFrame(raw_rows)
    if base.empty:
        return pd.DataFrame(columns=columns), {
            "status": "NO QUALIFIED SAMPLE", "teams": 0, "profile_rows": 0,
            "covered_markets": [],
            "errors": ["No market has valid per-game totals, verified denominator, pace and at least 10 provider GamesPlayed."],
            "conflicting_duplicate_teams": conflicting_duplicates,
            "invalid_denominator_teams": invalid_denominator_teams,
            "time_scope": "CURRENT SEASON SNAPSHOT — NOT HISTORICAL AS-OF",
        }
    league = base.groupby("Market")["Pace-normalized allowed"].mean().to_dict()
    base["League pace-normalized average"] = base["Market"].map(league)
    base["Raw defense factor"] = base.apply(
        lambda r: r["Pace-normalized allowed"] / r["League pace-normalized average"]
        if r["League pace-normalized average"] > 0 else 1.0, axis=1
    )
    base["Raw defense factor"] = base["Raw defense factor"].clip(
        1.0 - MAX_RAW_FACTOR_DEVIATION, 1.0 + MAX_RAW_FACTOR_DEVIATION
    )
    base["Shrunk defense factor"] = 1.0 + (
        base["Raw defense factor"] - 1.0
    ) * 0.20 * base["Sample reliability"]
    base["Shrunk defense factor"] = base["Shrunk defense factor"].clip(
        1.0 - MAX_SHRUNK_DEVIATION, 1.0 + MAX_SHRUNK_DEVIATION
    )
    base["Defense rank"] = base.groupby("Market")["Raw defense factor"].rank(
        method="min", ascending=False
    ).astype(int)
    base["League percentile"] = base.groupby("Market")["Raw defense factor"].rank(
        method="average", pct=True, ascending=False
    )
    league_coverage = base.groupby("Market")["Opponent"].nunique().to_dict()
    base["Defense label"] = base.apply(
        lambda r: (
            "NO LEAGUE BASELINE" if r["League pace-normalized average"] <= 0
            else "WEAKNESS" if league_coverage.get(r["Market"], 0) >= 20 and r["League percentile"] <= 0.25
            else "STRENGTH" if league_coverage.get(r["Market"], 0) >= 20 and r["League percentile"] >= 0.75
            else "AVERAGE / LIMITED LEAGUE COVERAGE"
        ), axis=1
    )
    base["Status"] = "CURRENT SEASON SNAPSHOT — DESCRIPTIVE ONLY"
    covered = sorted(base["Market"].unique().tolist())
    teams = int(base["Opponent"].nunique())
    return base[columns].sort_values(["Market", "Shrunk defense factor"], ascending=[True, False]).reset_index(drop=True), {
        "status": "OK" if teams >= 20 else "PARTIAL",
        "teams": teams,
        "profile_rows": int(len(base)),
        "covered_markets": covered,
        "markets_with_full_league_coverage": sorted(
            market for market, count in league_coverage.items() if count >= 20
        ),
        "league_coverage_by_market": league_coverage,
        "league_pace": round(league_pace, 2) if league_pace else None,
        "min_games": MIN_GAMES,
        "errors": [],
        "conflicting_duplicate_teams": conflicting_duplicates,
        "invalid_denominator_teams": invalid_denominator_teams,
        "time_scope": "CURRENT SEASON SNAPSHOT — NOT HISTORICAL AS-OF",
        "projection_adjustment": False,
        "backtest_eligible": False,
    }
