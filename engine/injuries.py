"""Injury / availability layer.

Sources: ESPN injuries feed and the official NBA injury report. Matching designations
retain source provenance; disagreements become CONFLICTING and are excluded.
A missing row is never interpreted as AVAILABLE.

Policy (from the project spec): OUT, DOUBTFUL and QUESTIONABLE players are excluded
from recommendations until availability is confirmed. ESPN's "Day-To-Day" is ambiguous
and is treated like QUESTIONABLE. Unknown statuses are excluded and flagged rather than
assumed healthy. If the feed itself is unavailable nobody is silently marked healthy:
availability is reported as NO DATA.
"""
import re
from datetime import datetime, timezone

import pandas as pd
import requests

from .players import normalize_name
from .teams import TEAM_ABBR_BY_ESPN_ID, canonical_team_abbr

INJURY_RECONCILIATION_VERSION = 2

ESPN_INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NBAEdgeEngine/2.2)"}

COLUMNS = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "STATUS_RAW", "STATUS",
           "DETAIL", "SOURCE", "FETCHED_AT"]

STATUS_MAP = {
    "out": "OUT",
    "out-for-season": "OUT",
    "out-indefinitely": "OUT",
    "suspension": "OUT",
    "suspended": "OUT",
    "doubtful": "DOUBTFUL",
    "questionable": "QUESTIONABLE",
    "day-to-day": "DAY-TO-DAY",
    "probable": "PROBABLE",
    "available": "AVAILABLE",
    "active": "AVAILABLE",
}

# Statuses that remove a player from recommendations until availability is confirmed.
EXCLUDED_STATUSES = {"OUT", "DOUBTFUL", "QUESTIONABLE", "DAY-TO-DAY", "UNKNOWN", "NO DATA", "CONFLICTING"}

# When one player appears more than once, the most restrictive status wins.
SEVERITY = {"OUT": 5, "DOUBTFUL": 4, "QUESTIONABLE": 3, "DAY-TO-DAY": 3,
            "UNKNOWN": 3, "PROBABLE": 1, "AVAILABLE": 0}


def normalize_status(raw):
    key = re.sub(r"[\s_]+", "-", str(raw or "").strip().lower())
    return STATUS_MAP.get(key, "UNKNOWN")


def parse_espn_injuries(payload, fetched_at=None):
    """Turn the ESPN injuries JSON into a flat DataFrame (one row per listed player)."""
    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for block in (payload or {}).get("injuries", []) or []:
        team_id = str(block.get("id") or "")
        block_abbr = TEAM_ABBR_BY_ESPN_ID.get(team_id) or canonical_team_abbr(block.get("abbreviation"))
        for item in block.get("injuries", []) or []:
            athlete = item.get("athlete") or {}
            pid = str(athlete.get("id") or "").strip()
            name = (athlete.get("displayName") or athlete.get("fullName") or "").strip()
            if not pid and not name:
                continue
            athlete_team = (athlete.get("team") or {}).get("abbreviation")
            team = block_abbr or canonical_team_abbr(athlete_team)
            raw = item.get("status") or (item.get("type") or {}).get("description") or ""
            detail = (item.get("shortComment") or item.get("longComment")
                      or (item.get("details") or {}).get("detail") or "")
            rows.append({
                "PLAYER_ID": pid,
                "PLAYER_NAME": name,
                "TEAM_ABBREVIATION": team,
                "STATUS_RAW": str(raw),
                "STATUS": normalize_status(raw),
                "DETAIL": str(detail)[:300],
                "SOURCE": "ESPN injuries feed",
                "FETCHED_AT": fetched_at,
            })
    return pd.DataFrame(rows, columns=COLUMNS)


def fetch_espn_injuries(timeout=20):
    """Fetch and parse the ESPN injuries feed. Never raises.

    Returns ``(frame, meta)`` where ``meta["status"]`` is ``"OK"`` or ``"UNAVAILABLE"``.
    """
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        response = requests.get(ESPN_INJURIES_URL, headers=HEADERS, timeout=timeout)
        response.raise_for_status()
        frame = parse_espn_injuries(response.json(), fetched_at)
        return frame, {"status": "OK", "fetched_at": fetched_at, "rows": len(frame), "error": ""}
    except Exception as exc:  # network, HTTP, or JSON problems must not crash the scan
        return (pd.DataFrame(columns=COLUMNS),
                {"status": "UNAVAILABLE", "fetched_at": fetched_at, "rows": 0,
                 "error": f"{type(exc).__name__}: {exc}"})


def _most_restrictive(rows):
    return max(rows, key=lambda r: SEVERITY.get(r["STATUS"], 3))


def apply_availability(projections, injuries, players=None, feed_ok=True):
    """Annotate projections with availability and gate recommendations.

    Adds: ``Availability``, ``Availability note``, ``Availability source``,
    ``Eligible`` (bool), ``Absent teammates`` and ``Absent teammate MPG``.

    Players are matched by ESPN athlete ID (the ID system used by rosters and the
    injuries feed), falling back to normalised name + team. ``Absent teammates`` lists
    teammates listed OUT, with season minutes when ``players`` supplies them. It is
    context for the minutes analysis, not an automatic minutes adjustment.
    """
    if projections is None or projections.empty:
        return projections
    out = projections.copy()
    injuries = injuries if injuries is not None else pd.DataFrame(columns=COLUMNS)

    # The current ESPN roster is the team-identity authority for this slate.
    # A stale/traded team assignment must not mark the wrong player OUT or transfer
    # that absence to teammates.
    roster_team_by_id, roster_team_by_name = {}, {}
    if players is not None and not players.empty:
        for _, player in players.iterrows():
            player_id = str(player.get("PLAYER_ID", "") or "").strip()
            player_name = normalize_name(player.get("PLAYER_NAME"))
            player_team = canonical_team_abbr(player.get("TEAM_ABBREVIATION"))
            if player_id and player_team:
                roster_team_by_id[player_id] = player_team
            if player_name and player_team:
                roster_team_by_name[(player_name, player_team)] = player_team

    by_id, by_name_team = {}, {}
    for _, rec in injuries.iterrows():
        row = rec.to_dict()
        if row.get("PLAYER_ID"):
            by_id.setdefault(str(row["PLAYER_ID"]), []).append(row)
        key = (normalize_name(row.get("PLAYER_NAME")), canonical_team_abbr(row.get("TEAM_ABBREVIATION")))
        by_name_team.setdefault(key, []).append(row)

    minutes_by_id, minutes_by_name = {}, {}
    if players is not None and not players.empty and "MIN" in players.columns:
        for _, p in players.iterrows():
            mins = pd.to_numeric(p.get("MIN"), errors="coerce")
            if pd.isna(mins):
                continue
            minutes_by_id[str(p.get("PLAYER_ID", ""))] = float(mins)
            minutes_by_name[(normalize_name(p.get("PLAYER_NAME")),
                             canonical_team_abbr(p.get("TEAM_ABBREVIATION")))] = float(mins)

    out_by_team = {}
    out_rows = injuries[injuries["STATUS"] == "OUT"] if not injuries.empty else injuries
    for _, rec in out_rows.iterrows():
        team = canonical_team_abbr(rec["TEAM_ABBREVIATION"])
        injury_id = str(rec.get("PLAYER_ID", "") or "").strip()
        if players is not None and not players.empty:
            roster_team = roster_team_by_id.get(injury_id)
            if roster_team is None:
                roster_team = roster_team_by_name.get((normalize_name(rec.get("PLAYER_NAME")), team))
            if roster_team != team:
                continue  # Unmatched/conflicting OUT entry: do not assign it to this team.
        mpg = minutes_by_id.get(injury_id)
        if mpg is None:
            mpg = minutes_by_name.get((normalize_name(rec["PLAYER_NAME"]), team))
        out_by_team.setdefault(team, []).append(
            {"id": str(rec["PLAYER_ID"]), "name": rec["PLAYER_NAME"], "mpg": mpg})

    availability, notes, sources, eligible = [], [], [], []
    absent_text, absent_mpg = [], []
    for _, row in out.iterrows():
        pid = str(row.get("Player ID", "") or "")
        team = canonical_team_abbr(row.get("Team"))
        id_matches = by_id.get(pid, []) if pid else []
        team_matches = [m for m in id_matches
                        if canonical_team_abbr(m.get("TEAM_ABBREVIATION")) == team]
        id_conflict = bool(id_matches and not team_matches)
        matches = team_matches or (by_name_team.get((normalize_name(row.get("Player")), team))
                                    if not id_matches else [])
        if id_conflict:
            status, note, source = (
                "CONFLICTING",
                "ID zawodnika występuje w feedzie kontuzji, ale przypisana drużyna nie zgadza się z aktualnym rosterem ESPN.",
                "ESPN injuries feed + ESPN roster"
            )
        elif matches:
            hit = _most_restrictive(matches)
            status, note, source = hit["STATUS"], hit.get("DETAIL", ""), hit.get("SOURCE", "")
            raw_key = re.sub(r"[\s_-]+", "", str(hit.get("STATUS_RAW", "")).lower())
            if raw_key and raw_key != re.sub(r"[\s_-]+", "", status.lower()):
                note = (f'[{hit["STATUS_RAW"]}] ' + note).strip()
        elif feed_ok:
            status, note, source = "NOT LISTED", "", "ESPN injuries feed"
        else:
            status, note, source = "NO DATA", "Feed kontuzji niedostępny — status zawodnika nieznany.", ""
        availability.append(status)
        notes.append(note)
        sources.append(source)
        eligible.append(status not in EXCLUDED_STATUSES)

        mates = [m for m in out_by_team.get(team, []) if m["id"] != pid]
        absent_text.append(", ".join(
            f'{m["name"]} ({m["mpg"]:.0f} MPG)' if m["mpg"] is not None else f'{m["name"]} (MPG brak danych)'
            for m in mates))
        known = [m["mpg"] for m in mates if m["mpg"] is not None]
        absent_mpg.append(round(sum(known), 1) if known else 0.0)

    out["Availability"] = availability
    out["Availability note"] = notes
    out["Availability source"] = sources
    out["Eligible"] = pd.Series(eligible, index=out.index, dtype=bool)
    out["Absent teammates"] = absent_text
    out["Absent teammate MPG"] = absent_mpg

    # Rotation context is descriptive, not an automatic allocation of missing minutes.
    # A recent minutes increase is observable evidence; absent teammate MPG alone is not.
    rotation_status, observed_uplift, adjustment = [], [], []
    for _, row in out.iterrows():
        absent = str(row.get("Absent teammates", "") or "").strip()
        absent_total = float(row.get("Absent teammate MPG", 0.0) or 0.0)
        season_minutes = pd.to_numeric(row.get("Season minutes"), errors="coerce")
        projected_minutes = pd.to_numeric(row.get("Projected minutes"), errors="coerce")
        trend = pd.to_numeric(row.get("Minutes trend %"), errors="coerce")
        applied_rotation = pd.to_numeric(row.get("Injury minutes adjustment"), errors="coerce")
        applied_rotation = float(applied_rotation) if pd.notna(applied_rotation) else 0.0
        uplift = (max(0.0, float(projected_minutes) - applied_rotation - float(season_minutes))
                  if pd.notna(projected_minutes) and pd.notna(season_minutes) else None)
        observed_uplift.append(round(uplift, 1) if uplift is not None else None)
        adjustment.append(round(applied_rotation, 1))
        if not absent:
            rotation_status.append("NO LISTED OUT TEAMMATE")
        elif absent_total <= 0:
            rotation_status.append("OUT TEAMMATE — MPG UNKNOWN")
        elif pd.notna(trend) and float(trend) >= 8.0:
            rotation_status.append("OBSERVED MINUTES UPTICK — CAUSAL LINK UNVERIFIED")
        else:
            rotation_status.append("OPPORTUNITY UNCONFIRMED — NO CLEAR MINUTES UPTICK")
    out["Rotation opportunity status"] = rotation_status
    out["Projected minutes uplift vs season"] = observed_uplift
    out["Applied injury minutes adjustment"] = adjustment

    # Health eligibility is not the same as recommendation readiness.
    # A missing injury feed blocks the health gate; an unlisted player is not
    # treated as confirmed healthy. Partial projections remain visible as shortlist.
    recommendation_status = []
    for _, row in out.iterrows():
        status = str(row.get("Availability", "NO DATA"))
        if status in EXCLUDED_STATUSES:
            tier = "EXCLUDED — AVAILABILITY"
        else:
            reasons = []
            if status == "NOT LISTED":
                reasons.append("AVAILABILITY NOT CONFIRMED")
            availability_source = str(row.get("Availability source", ""))
            dual_source_status = ("ESPN" in availability_source
                                  and "NBA Official Injury Report" in availability_source)
            if status != "NOT LISTED" and not dual_source_status:
                reasons.append("SINGLE-SOURCE AVAILABILITY")
            if row.get("Projection quality") != "CONTEXTUAL — TRACKING NOT AVAILABLE":
                reasons.append("PROJECTION DATA INCOMPLETE")
            if row.get("Minutes confidence") != "HIGH — SEASON + L10":
                reasons.append("MINUTES CONFIDENCE NOT HIGH")
            if str(row.get("Absent teammates", "")).strip():
                reasons.append("ROTATION IMPACT NOT MODELED")
            tier = ("SHORTLIST ONLY — " + " · ".join(reasons)
                    if reasons else ("READY FOR BOOKMAKER LINE CHECK — DUAL SOURCE"
                                     if dual_source_status
                                     else "READY FOR BOOKMAKER LINE CHECK — PARTIALLY VERIFIED"))
        recommendation_status.append(tier)
    out["Recommendation status"] = recommendation_status
    return out



def reconcile_injury_sources(espn_injuries, official_injuries):
    """Combine ESPN and NBA official designations without silently resolving conflicts.

    A status mismatch for the same normalised player/team is marked CONFLICTING and
    therefore excluded by the existing availability gate. Missing rows in either feed
    are not interpreted as AVAILABLE.
    """
    import pandas as pd

    espn = espn_injuries.copy() if espn_injuries is not None else pd.DataFrame(columns=COLUMNS)
    official = official_injuries.copy() if official_injuries is not None else pd.DataFrame(columns=COLUMNS)
    for frame in (espn, official):
        for column in COLUMNS:
            if column not in frame.columns:
                frame[column] = ""
    def key(row):
        name = str(row.get("PLAYER_NAME", "") or "").strip()
        # NBA's PDF tables use "Last, First"; ESPN uses "First Last".
        if "," in name:
            last, first = [part.strip() for part in name.split(",", 1)]
            if first:
                name = first + " " + last
        return (normalize_name(name), canonical_team_abbr(row.get("TEAM_ABBREVIATION")))

    records = {}
    for source_frame in (espn, official):
        for _, series in source_frame.iterrows():
            row = series.to_dict()
            k = key(row)
            if not k[0] or not k[1]:
                continue
            if k not in records:
                records[k] = row
                continue
            current = records[k]
            current_status = str(current.get("STATUS", "UNKNOWN")).upper()
            new_status = str(row.get("STATUS", "UNKNOWN")).upper()
            if current_status != new_status:
                current["STATUS_RAW"] = (
                    f'ESPN: {current.get("STATUS_RAW", current_status)} | '
                    f'NBA: {row.get("STATUS_RAW", new_status)}'
                )
                current["STATUS"] = "CONFLICTING"
                current["DETAIL"] = "Sprzeczne statusy ESPN i oficjalnego raportu NBA."
                current["SOURCE"] = "ESPN + NBA Official Injury Report"
            else:
                current["SOURCE"] = "ESPN + NBA Official Injury Report"
                if not current.get("DETAIL"):
                    current["DETAIL"] = row.get("DETAIL", "")
                # Keep the most recent timestamp for audit display.
                current["FETCHED_AT"] = max(
                    str(current.get("FETCHED_AT", "")), str(row.get("FETCHED_AT", ""))
                )
            if not current.get("PLAYER_ID") and row.get("PLAYER_ID"):
                current["PLAYER_ID"] = row["PLAYER_ID"]
            records[k] = current
    return pd.DataFrame(list(records.values()), columns=COLUMNS)
