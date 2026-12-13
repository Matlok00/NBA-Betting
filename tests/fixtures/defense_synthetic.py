"""Deterministic 30-team synthetic NBA-like defensive test corpus.

Five role archetypes × three players per role × eight historical games per
franchise. All values are synthetic and exist only for tests.
"""
import pandas as pd

TEAMS = [
    "ATL","BOS","BKN","CHA","CHI","CLE","DAL","DEN","DET","GSW",
    "HOU","IND","LAC","LAL","MEM","MIA","MIL","MIN","NOP","NYK",
    "OKC","ORL","PHI","PHX","POR","SAC","SAS","TOR","UTA","WAS",
]
ROLES = {
    "PRIMARY_CREATOR": ("PG", {"PTS": 22, "REB": 4, "AST": 8, "FG3M": 2, "FG3A": 6, "FGA": 17, "FTA": 5, "STL": 1.4, "BLK": .2, "MIN": 34}),
    "PERIMETER_SHOOTER": ("SG", {"PTS": 18, "REB": 4, "AST": 2, "FG3M": 3.2, "FG3A": 8, "FGA": 15, "FTA": 2, "STL": .8, "BLK": .2, "MIN": 31}),
    "RIM_ATTACKER": ("SF", {"PTS": 20, "REB": 6, "AST": 3, "FG3M": 1, "FG3A": 3, "FGA": 14, "FTA": 6, "STL": 1, "BLK": .5, "MIN": 32}),
    "REBOUNDER": ("PF", {"PTS": 13, "REB": 10, "AST": 2, "FG3M": 1, "FG3A": 3, "FGA": 10, "FTA": 2, "STL": .7, "BLK": .8, "MIN": 29}),
    "RIM_PROTECTOR": ("C", {"PTS": 14, "REB": 9, "AST": 2, "FG3M": 0, "FG3A": .2, "FGA": 9, "FTA": 4, "STL": .5, "BLK": 2, "MIN": 28}),
}


def make_full_league_defense_fixture():
    roster_rows, log_rows = [], []
    for team_idx, team in enumerate(TEAMS):
        for role_idx, (role, (position, base)) in enumerate(ROLES.items()):
            for player_idx in range(3):
                pid = f"{team_idx:02d}{role_idx:02d}{player_idx:02d}"
                roster_rows.append({"PLAYER_ID": pid, "TEAM_ABBREVIATION": team,
                                    "POSITION": position, "PLAYER_NAME": f"{team}-{role}-{player_idx}"})
                for game_idx in range(8):
                    opponent = TEAMS[(team_idx + game_idx + 1) % len(TEAMS)]
                    # The target team (ATL) allows elevated rebounds to centers and
                    # suppresses assists against creators: deliberate signal fixtures.
                    mult = 1.25 if opponent == "ATL" and role == "RIM_PROTECTOR" else 1.0
                    ast_mult = .75 if opponent == "ATL" and role == "PRIMARY_CREATOR" else 1.0
                    values = {k: v * mult for k, v in base.items()}
                    values["AST"] *= ast_mult
                    log_rows.append({
                        "PLAYER_ID": pid, "PLAYER_NAME": f"{team}-{role}-{player_idx}",
                        "TEAM_ABBREVIATION": team, "EVENT_ID": f"{opponent}-{game_idx}",
                        "GAME_DATE": f"2026-11-{1 + game_idx:02d}",
                        "OPPONENT": opponent, **values,
                    })
    return pd.DataFrame(roster_rows), pd.DataFrame(log_rows)
