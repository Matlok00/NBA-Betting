"""Historical defender and Synergy play-type matchup enrichment.

These are supporting context signals. A season matchup leader is not assumed to be
the defender who will guard a player in the next game, and play-type PPP is shrunk
heavily before it can adjust a points projection.
"""
import math
import pandas as pd

from .players import normalize_name, match_recent_to_espn
from .teams import canonical_team_abbr


def _num(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _minutes(value):
    if value is None:
        return None
    text = str(value).strip()
    try:
        if ":" in text:
            minutes, seconds = text.split(":", 1)
            result = float(minutes) + float(seconds) / 60.0
        else:
            result = float(text)
        return result if math.isfinite(result) and result >= 0 else None
    except (TypeError, ValueError):
        return None


def summarize_player_defenders(matchup_rows, roster, min_matchup_minutes=8.0,
                               min_partial_possessions=10.0, top_n=3):
    """Return one top-defender summary per roster player plus a filtered detail table."""
    empty = pd.DataFrame()
    required_matchup = {
        "OFF_PLAYER_NAME", "OFF_TEAM_ABBREVIATION", "DEF_PLAYER_ID",
        "DEF_PLAYER_NAME", "MATCHUP_MIN", "PARTIAL_POSS",
    }
    required_roster = {"PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"}
    if (matchup_rows is None or matchup_rows.empty
            or not required_matchup.issubset(matchup_rows.columns)
            or roster is None or roster.empty
            or not required_roster.issubset(roster.columns)):
        return empty, empty

    roster_keys = {}
    for _, player in roster.iterrows():
        key = (normalize_name(player["PLAYER_NAME"]),
               canonical_team_abbr(player["TEAM_ABBREVIATION"]))
        roster_keys.setdefault(key, []).append(str(player["PLAYER_ID"]))

    frame = matchup_rows.copy()
    for col in ("GP", "MATCHUP_FGM", "MATCHUP_FGA", "MATCHUP_FG3M",
                "MATCHUP_FG3A", "MATCHUP_AST", "MATCHUP_TOV", "MATCHUP_BLK"):
        if col not in frame.columns:
            frame[col] = pd.NA
    frame["OFF_TEAM_ABBREVIATION"] = frame["OFF_TEAM_ABBREVIATION"].map(canonical_team_abbr)
    frame["PLAYER_ID"] = [
        roster_keys.get((normalize_name(name), team), [None])[0]
        if len(roster_keys.get((normalize_name(name), team), [])) == 1 else None
        for name, team in zip(frame["OFF_PLAYER_NAME"], frame["OFF_TEAM_ABBREVIATION"])
    ]
    frame = frame.dropna(subset=["PLAYER_ID", "DEF_PLAYER_ID", "DEF_PLAYER_NAME"]).copy()
    if frame.empty:
        return empty, empty

    frame["MATCHUP_MIN_NUM"] = frame["MATCHUP_MIN"].map(_minutes)
    for col in ("PARTIAL_POSS", "GP", "MATCHUP_FGM", "MATCHUP_FGA",
                "MATCHUP_FG3M", "MATCHUP_FG3A", "MATCHUP_AST", "MATCHUP_TOV",
                "MATCHUP_BLK"):
        if col in frame:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    keys = ["PLAYER_ID", "DEF_PLAYER_ID", "DEF_PLAYER_NAME", "DEF_TEAM_ABBREVIATION"]
    aggregations = {
        "MATCHUP_MIN_NUM": "sum",
        "PARTIAL_POSS": "sum",
        "GP": "max",
        "MATCHUP_FGM": "sum",
        "MATCHUP_FGA": "sum",
        "MATCHUP_FG3M": "sum",
        "MATCHUP_FG3A": "sum",
        "MATCHUP_AST": "sum",
        "MATCHUP_TOV": "sum",
        "MATCHUP_BLK": "sum",
    }
    aggregations = {k: v for k, v in aggregations.items() if k in frame.columns}
    detail = frame.groupby(keys, dropna=False).agg(aggregations).reset_index()
    detail = detail.rename(columns={
        "MATCHUP_MIN_NUM": "Historical matchup minutes",
        "PARTIAL_POSS": "Historical matchup possessions",
        "GP": "Historical matchup games",
        "MATCHUP_FGM": "Matchup FGM", "MATCHUP_FGA": "Matchup FGA",
        "MATCHUP_FG3M": "Matchup FG3M", "MATCHUP_FG3A": "Matchup FG3A",
    })
    detail = detail[
        (detail["Historical matchup minutes"] >= float(min_matchup_minutes))
        & (detail["Historical matchup possessions"] >= float(min_partial_possessions))
    ].copy()
    if detail.empty:
        return empty, detail
    detail["Historical matchup FG%"] = (
        100.0 * detail["Matchup FGM"] / detail["Matchup FGA"].replace(0, pd.NA)
    )
    detail["Historical matchup 3P%"] = (
        100.0 * detail["Matchup FG3M"] / detail["Matchup FG3A"].replace(0, pd.NA)
    )
    detail = detail.sort_values(
        ["PLAYER_ID", "Historical matchup minutes", "Historical matchup possessions"],
        ascending=[True, False, False]
    )
    detail["Historical defender rank"] = detail.groupby("PLAYER_ID").cumcount() + 1
    top = detail[detail["Historical defender rank"] == 1].copy()
    top = top.rename(columns={
        "DEF_PLAYER_NAME": "Historical top defender",
        "DEF_TEAM_ABBREVIATION": "Historical defender team",
    })
    summary_cols = [
        "PLAYER_ID", "Historical top defender", "Historical defender team",
        "Historical matchup minutes", "Historical matchup possessions",
        "Historical matchup games", "Historical matchup FG%",
        "Historical matchup 3P%",
    ]
    summary = top[summary_cols].copy()
    summary["Historical matchup status"] = (
        "HISTORICAL DIRECT MATCHUP — NOT A PROJECTED DEFENDER ASSIGNMENT"
    )
    detail = detail.rename(columns={
        "DEF_PLAYER_NAME": "Defender",
        "DEF_TEAM_ABBREVIATION": "Defender team",
    })
    return summary.reset_index(drop=True), detail.reset_index(drop=True)


def match_playtype_players_to_espn(roster, player_offense):
    """Match one unique Synergy identity row per player, then re-key all play-type rows.

    The general recent-form matcher is intentionally unique-only. Synergy has several
    rows per player (one per play type), so passing the full table directly would make
    every player appear ambiguous. This adapter matches the identity table first and
    maps the confirmed ESPN ID back onto every play-type row.
    """
    if player_offense is None or player_offense.empty:
        return pd.DataFrame(), {
            "espn_players": 0 if roster is None else len(roster),
            "nba_rows": 0, "matched": 0, "by_method": {},
            "espn_unmatched": [], "nba_unmatched_on_slate": 0,
        }
    identity_cols = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"]
    if not set(identity_cols).issubset(player_offense.columns):
        return pd.DataFrame(), {
            "espn_players": 0 if roster is None else len(roster),
            "nba_rows": len(player_offense), "matched": 0, "by_method": {},
            "espn_unmatched": [], "nba_unmatched_on_slate": len(player_offense),
        }
    identities = player_offense[identity_cols].drop_duplicates().copy()
    matched, report = match_recent_to_espn(roster, identities)
    if matched.empty:
        return pd.DataFrame(), report
    mapping = matched[["NBA_PLAYER_ID", "PLAYER_ID", "TEAM_ABBREVIATION"]].copy()
    mapping["NBA_PLAYER_ID"] = mapping["NBA_PLAYER_ID"].astype(str)
    mapping = mapping.rename(columns={"PLAYER_ID": "ESPN_PLAYER_ID"})
    mapping = mapping.drop_duplicates(["NBA_PLAYER_ID", "TEAM_ABBREVIATION"])
    out = player_offense.copy()
    out["PLAYER_ID"] = out["PLAYER_ID"].astype(str)
    out["TEAM_ABBREVIATION"] = out["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    mapping["TEAM_ABBREVIATION"] = mapping["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    out = out.merge(
        mapping, left_on=["PLAYER_ID", "TEAM_ABBREVIATION"],
        right_on=["NBA_PLAYER_ID", "TEAM_ABBREVIATION"],
        how="inner", validate="many_to_one"
    )
    out["PLAYER_ID"] = out["ESPN_PLAYER_ID"].astype(str)
    out = out.drop(columns=["NBA_PLAYER_ID", "ESPN_PLAYER_ID"], errors="ignore")
    return out.reset_index(drop=True), report


def summarize_playtype_matchups(player_offense, team_defense, projections,
                                min_player_possessions=15.0,
                                min_defense_possessions=30.0,
                                min_playtypes=3):
    """Build a shrunk opponent PPP context factor from a player's actual play-type mix."""
    empty = pd.DataFrame()
    required_player = {"PLAYER_ID", "PLAY_TYPE", "POSS", "POSS_PCT"}
    required_defense = {"TEAM_ABBREVIATION", "PLAY_TYPE", "POSS", "PPP"}
    required_projection = {"Player ID", "Team", "Opponent"}
    if (player_offense is None or player_offense.empty
            or team_defense is None or team_defense.empty
            or projections is None or projections.empty
            or not required_player.issubset(player_offense.columns)
            or not required_defense.issubset(team_defense.columns)
            or not required_projection.issubset(projections.columns)):
        return empty

    offense = player_offense.copy()
    defense = team_defense.copy()
    offense["PLAYER_ID"] = offense["PLAYER_ID"].astype(str)
    defense["TEAM_ABBREVIATION"] = defense["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    for frame, cols in (
        (offense, ["POSS", "POSS_PCT", "PPP"]),
        (defense, ["POSS", "PPP"]),
    ):
        for col in cols:
            if col in frame:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
    defense = defense.dropna(subset=["TEAM_ABBREVIATION", "PLAY_TYPE", "POSS", "PPP"])
    league = defense[defense["POSS"] >= float(min_defense_possessions)].groupby("PLAY_TYPE")["PPP"].mean()
    if league.empty:
        return empty

    rows = []
    unique_players = projections[["Player ID", "Team", "Opponent"]].drop_duplicates()
    for _, player in unique_players.iterrows():
        pid = str(player["Player ID"])
        opponent = canonical_team_abbr(player["Opponent"])
        player_types = offense[
            (offense["PLAYER_ID"] == pid)
            & (offense["POSS"] >= float(min_player_possessions))
        ].copy()
        if "TEAM_ABBREVIATION" in player_types.columns:
            player_types = player_types[
                player_types["TEAM_ABBREVIATION"].map(canonical_team_abbr)
                == canonical_team_abbr(player["Team"])
            ]
        opponent_types = defense[defense["TEAM_ABBREVIATION"] == opponent]
        valid = player_types.merge(
            opponent_types[["PLAY_TYPE", "POSS", "PPP"]].rename(
                columns={"POSS": "DEF_POSS", "PPP": "OPP_DEF_PPP"}
            ),
            on="PLAY_TYPE", how="inner"
        )
        valid = valid.merge(league.rename("LEAGUE_DEF_PPP"), on="PLAY_TYPE", how="inner")
        valid = valid[
            (valid["DEF_POSS"] >= float(min_defense_possessions))
            & valid["POSS"].notna()
            & valid["OPP_DEF_PPP"].gt(0)
            & valid["LEAGUE_DEF_PPP"].gt(0)
        ].copy()
        if len(valid) < int(min_playtypes):
            continue
        weights = pd.to_numeric(valid["POSS_PCT"], errors="coerce")
        if weights.isna().all() or float(weights.fillna(0).sum()) <= 0:
            weights = pd.to_numeric(valid["POSS"], errors="coerce")
        weights = weights.fillna(0).clip(lower=0)
        if float(weights.sum()) <= 0:
            continue
        weights = weights / float(weights.sum())
        opponent_ppp = float((weights * valid["OPP_DEF_PPP"]).sum())
        league_ppp = float((weights * valid["LEAGUE_DEF_PPP"]).sum())
        raw_ratio = opponent_ppp / league_ppp if league_ppp > 0 else math.nan
        if not math.isfinite(raw_ratio):
            continue
        # The play-type feed is a contextual proxy, not a calibrated causal effect.
        applied_factor = max(0.98, min(1.02, 1.0 + (raw_ratio - 1.0) * 0.20))
        rows.append({
            "Player ID": pid, "Opponent": opponent,
            "Playtype matchup raw ratio": round(raw_ratio, 4),
            "Playtype matchup factor": round(applied_factor, 4),
            "Playtype weighted opponent PPP": round(opponent_ppp, 3),
            "Playtype weighted league PPP": round(league_ppp, 3),
            "Playtype coverage": int(len(valid)),
            "Playtype player possessions": round(float(valid["POSS"].sum()), 1),
            "Playtype defense possessions": round(float(valid["DEF_POSS"].sum()), 1),
            "Playtype coverage list": ", ".join(sorted(valid["PLAY_TYPE"].astype(str).unique())),
            "Playtype matchup status": "APPLIED — SYNERGY PPP PROXY, SHRUNK 80%",
        })
    return pd.DataFrame(rows)


def apply_matchup_enrichment(projections, defender_summary=None, playtype_summary=None):
    """Attach historical defender evidence and apply a small, sample-gated PTS PPP factor."""
    if projections is None or projections.empty:
        return pd.DataFrame() if projections is None else projections.copy(), {
            "defender_players": 0, "playtype_players": 0, "pts_adjusted": 0,
            "status": "NO PROJECTIONS",
        }
    result = projections.copy()
    if defender_summary is not None and not defender_summary.empty:
        defenders = defender_summary.copy()
        defenders["PLAYER_ID"] = defenders["PLAYER_ID"].astype(str)
        result["Player ID"] = result["Player ID"].astype(str)
        result = result.merge(defenders, left_on="Player ID", right_on="PLAYER_ID",
                              how="left", validate="many_to_one")
        result = result.drop(columns=["PLAYER_ID"], errors="ignore")
    else:
        for col in (
            "Historical top defender", "Historical defender team",
            "Historical matchup minutes", "Historical matchup possessions",
            "Historical matchup games", "Historical matchup FG%",
            "Historical matchup 3P%", "Historical matchup status",
        ):
            result[col] = pd.NA

    if playtype_summary is not None and not playtype_summary.empty:
        playtypes = playtype_summary.copy()
        playtypes["Player ID"] = playtypes["Player ID"].astype(str)
        result["Player ID"] = result["Player ID"].astype(str)
        result = result.merge(playtypes, on=["Player ID", "Opponent"], how="left",
                              validate="many_to_one")
    else:
        for col in (
            "Playtype matchup raw ratio", "Playtype matchup factor",
            "Playtype weighted opponent PPP", "Playtype weighted league PPP",
            "Playtype coverage", "Playtype player possessions",
            "Playtype defense possessions", "Playtype coverage list",
            "Playtype matchup status",
        ):
            result[col] = pd.NA

    if "Playtype matchup factor" not in result:
        result["Playtype matchup factor"] = pd.NA
    result["Projection before playtype"] = pd.to_numeric(result["Projection"], errors="coerce")
    factors = pd.to_numeric(result["Playtype matchup factor"], errors="coerce")
    applicable = (
        result["Market"].eq("PTS")
        & factors.notna()
        & factors.between(0.98, 1.02)
        & result["Playtype matchup status"].astype(str).str.startswith("APPLIED")
    )
    result.loc[applicable, "Projection"] = (
        result.loc[applicable, "Projection before playtype"] * factors[applicable]
    ).round(2)
    result["Playtype projection adjustment %"] = (
        (pd.to_numeric(result["Projection"], errors="coerce")
         / result["Projection before playtype"].replace(0, pd.NA) - 1.0) * 100.0
    ).round(2)
    result["Fair line"] = (
        pd.to_numeric(result["Projection"], errors="coerce") * 2.0
    ).round() / 2.0

    # Composite props must follow the adjusted PTS component; keep their paired
    # historical SD separate and never infer an independent variance here.
    composite_sets = {"PRA": ("PTS", "REB", "AST"),
                      "PR": ("PTS", "REB"), "PA": ("PTS", "AST")}
    for pid, group in result.groupby("Player ID", sort=False):
        indexes = {str(row["Market"]): index for index, row in group.iterrows()}
        for composite, components in composite_sets.items():
            if composite not in indexes or not all(c in indexes for c in components):
                continue
            idx = indexes[composite]
            component_rows = [result.loc[indexes[c]] for c in components]
            result.at[idx, "Projection"] = round(
                sum(float(row["Projection"]) for row in component_rows), 2
            )
            result.at[idx, "Fair line"] = round(
                float(result.at[idx, "Projection"]) * 2.0
            ) / 2.0
            result.at[idx, "Projection before playtype"] = round(
                sum(float(row["Projection before playtype"]) for row in component_rows), 2
            )
            result.at[idx, "Playtype projection adjustment %"] = (
                (float(result.at[idx, "Projection"])
                 / float(result.at[idx, "Projection before playtype"]) - 1.0) * 100.0
                if float(result.at[idx, "Projection before playtype"]) > 0 else 0.0
            )

    applied_players = int(result.loc[applicable, "Player ID"].nunique())
    defender_players = (
        int(result["Historical top defender"].notna().groupby(result["Player ID"]).any().sum())
        if "Historical top defender" in result else 0
    )
    playtype_players = int(result.loc[applicable, "Player ID"].nunique())
    result["Model note"] = result["Model note"].astype(str)
    result.loc[applicable, "Model note"] = (
        result.loc[applicable, "Model note"]
        + " Historical opponent play-type PPP is applied as a shrunk ±2% points-only proxy."
    )
    result.loc[applicable, "Projection quality"] = (
        result.loc[applicable, "Projection quality"].astype(str)
        + " · PLAYTYPE CONTEXT APPLIED"
    )
    result.loc[applicable, "Data status"] = (
        result.loc[applicable, "Data status"].astype(str)
        + " · SYNERGY PLAYTYPE APPLIED"
    )
    status = "APPLIED" if applied_players or defender_players else "NO MATCHUP DATA"
    return result, {
        "status": status, "defender_players": defender_players,
        "playtype_players": playtype_players, "pts_adjusted": applied_players,
    }
