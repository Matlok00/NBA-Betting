"""Player identity matching between ESPN (rosters, season stats) and NBA Stats (recent form).

ESPN and NBA Stats use unrelated numeric player IDs, so ``PLAYER_ID`` values cannot be
compared directly. Players are matched by normalised name and team instead, in tiers
from strictest to loosest. Every match is unique-only: an ambiguous candidate is left
unmatched and reported, never guessed.
"""
import re
import unicodedata

import pandas as pd

from .teams import canonical_team_abbr

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_TRANSLATE = str.maketrans({"đ": "d", "ł": "l", "ø": "o", "æ": "ae", "ß": "ss"})


def normalize_name(name):
    """Lowercase, accent-free, punctuation-free name without generational suffix."""
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.translate(_TRANSLATE)
    text = text.replace("'", "").replace("’", "").replace(".", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    tokens = text.split()
    if len(tokens) > 1 and tokens[-1] in _SUFFIXES:
        tokens = tokens[:-1]
    return " ".join(tokens)


def _first_last(norm):
    tokens = norm.split()
    if not tokens:
        return "", ""
    return tokens[0], tokens[-1]


def _empty_report(espn_total=0, nba_total=0):
    return {
        "espn_players": espn_total,
        "nba_rows": nba_total,
        "matched": 0,
        "by_method": {},
        "espn_unmatched": [],
        "nba_unmatched_on_slate": 0,
    }


def match_recent_to_espn(espn_players, nba_frame):
    """Re-key an NBA Stats frame onto ESPN player IDs.

    Returns ``(matched_frame, report)``. ``matched_frame`` holds only the NBA Stats
    rows that were matched to exactly one ESPN player; its ``PLAYER_ID`` is the ESPN
    ID (string) and the original is kept in ``NBA_PLAYER_ID``. ``MATCH_METHOD``
    records which tier matched. ``report`` lists ESPN players left without form data.
    """
    espn_total = 0 if espn_players is None else len(espn_players)
    nba_total = 0 if nba_frame is None else len(nba_frame)
    report = _empty_report(espn_total, nba_total)
    needed_e = {"PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"}
    needed_n = {"PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION"}
    if (espn_players is None or espn_players.empty or nba_frame is None or nba_frame.empty
            or not needed_e.issubset(espn_players.columns)
            or not needed_n.issubset(nba_frame.columns)):
        report["espn_unmatched"] = [] if espn_players is None or espn_players.empty else [
            f'{r.get("PLAYER_NAME", "?")} ({r.get("TEAM_ABBREVIATION", "?")})'
            for _, r in espn_players.iterrows()
        ]
        return pd.DataFrame(), report

    e = espn_players.reset_index(drop=True).copy()
    n = nba_frame.reset_index(drop=True).copy()
    e["_name"] = e["PLAYER_NAME"].map(normalize_name)
    e["_team"] = e["TEAM_ABBREVIATION"].map(canonical_team_abbr)
    n["_name"] = n["PLAYER_NAME"].map(normalize_name)
    n["_team"] = n["TEAM_ABBREVIATION"].map(canonical_team_abbr)

    assigned = {}      # nba row index -> (espn row index, method)
    used_espn = set()

    def groups(frame, keyfunc):
        out = {}
        for idx, row in frame.iterrows():
            out.setdefault(keyfunc(row), []).append(idx)
        return out

    def run_tier(method, keyfunc, accept=None):
        e_groups = groups(e, keyfunc)
        n_groups = groups(n, keyfunc)
        for key, n_idx in n_groups.items():
            n_free = [i for i in n_idx if i not in assigned]
            e_free = [i for i in e_groups.get(key, []) if i not in used_espn]
            if len(n_free) != 1 or len(e_free) != 1:
                continue
            ni, ei = n_free[0], e_free[0]
            if accept is not None and not accept(e.loc[ei, "_name"], n.loc[ni, "_name"]):
                continue
            assigned[ni] = (ei, method)
            used_espn.add(ei)

    def first_name_prefix(a, b):
        fa, _ = _first_last(a)
        fb, _ = _first_last(b)
        return bool(fa and fb and len(min(fa, fb, key=len)) >= 2
                    and (fa.startswith(fb) or fb.startswith(fa)))

    # 1. same normalised name and same team
    run_tier("name+team", lambda r: (r["_name"], r["_team"]))
    # 2. same normalised name, team differs (trade not yet reflected in one source)
    run_tier("name", lambda r: r["_name"])
    # 3. same team and surname, first name is a prefix of the other (Nic/Nicolas, Cam/Cameron)
    run_tier("team+surname+first-name-prefix",
             lambda r: (r["_team"], _first_last(r["_name"])[1]),
             accept=first_name_prefix)

    rows = []
    for ni, (ei, method) in assigned.items():
        row = n.loc[ni].copy()
        row["NBA_PLAYER_ID"] = row["PLAYER_ID"]
        row["PLAYER_ID"] = str(e.loc[ei, "PLAYER_ID"])
        row["MATCH_METHOD"] = method
        rows.append(row)
    matched = pd.DataFrame(rows).drop(columns=["_name", "_team"], errors="ignore")
    matched = matched.reset_index(drop=True)

    by_method = {}
    for _, method in assigned.values():
        by_method[method] = by_method.get(method, 0) + 1
    slate_teams = set(e["_team"])
    report.update({
        "matched": len(assigned),
        "by_method": by_method,
        "espn_unmatched": [
            f'{e.loc[i, "PLAYER_NAME"]} ({e.loc[i, "_team"]})'
            for i in e.index if i not in used_espn
        ],
        "nba_unmatched_on_slate": int(sum(
            1 for i in n.index if i not in assigned and n.loc[i, "_team"] in slate_teams
        )),
    })
    return matched, report
