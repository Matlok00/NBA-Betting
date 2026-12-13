import pandas as pd

from engine.rotation import build_rotation_history, estimate_rotation_adjustments
from engine.sources import _parse_espn_rotation_gamelog


def roster_frame():
    return pd.DataFrame([
        {"PLAYER_ID": "p1", "PLAYER_NAME": "Primary", "TEAM_ABBREVIATION": "AAA", "MIN": 30.0},
        {"PLAYER_ID": "p2", "PLAYER_NAME": "Absent Star", "TEAM_ABBREVIATION": "AAA", "MIN": 32.0},
        {"PLAYER_ID": "p3", "PLAYER_NAME": "Wing", "TEAM_ABBREVIATION": "AAA", "MIN": 24.0},
        {"PLAYER_ID": "p4", "PLAYER_NAME": "Big", "TEAM_ABBREVIATION": "AAA", "MIN": 22.0},
        {"PLAYER_ID": "p5", "PLAYER_NAME": "Guard", "TEAM_ABBREVIATION": "AAA", "MIN": 18.0},
        {"PLAYER_ID": "p6", "PLAYER_NAME": "Forward", "TEAM_ABBREVIATION": "AAA", "MIN": 16.0},
        {"PLAYER_ID": "p7", "PLAYER_NAME": "Bench", "TEAM_ABBREVIATION": "AAA", "MIN": 12.0},
    ])


def history_frame(absent_games=(6, 7, 8)):
    rows = []
    for game_no in range(1, 17):
        event_id = f"g{game_no}"
        date = f"2026-11-{game_no + 1:02d}T00:00:00Z"
        for player in roster_frame().to_dict("records"):
            pid = player["PLAYER_ID"]
            if pid == "p2" and game_no in absent_games:
                continue
            minutes = 38.0 if pid == "p1" and game_no in absent_games else player["MIN"]
            rows.append({
                "PLAYER_ID": pid, "PLAYER_NAME": player["PLAYER_NAME"],
                "TEAM_ABBREVIATION": "AAA", "EVENT_ID": event_id,
                "GAME_DATE": date, "OPPONENT": "BBB", "MIN": minutes,
            })
    return pd.DataFrame(rows)


def out_injury():
    return pd.DataFrame([{
        "PLAYER_ID": "p2", "PLAYER_NAME": "Absent Star",
        "TEAM_ABBREVIATION": "AAA", "STATUS": "OUT",
    }])


def test_rotation_history_marks_repeated_nonappearance_only_when_active_around_game():
    history = build_rotation_history(history_frame(), roster_frame(), as_of_date="2026-12-01")
    target = history[history["PLAYER_ID"] == "p1"]
    absent_count = sum("p2" in ids for ids in target["ABSENT_IDS"])
    assert absent_count == 3
    assert len(history[history["EVENT_ID"] == "g6"]) == 6


def test_rotation_estimator_requires_repeated_absence_and_presence_samples():
    adjustments, meta = estimate_rotation_adjustments(
        history_frame(), roster_frame(), out_injury(), as_of_date="2026-12-01"
    )
    assert "p1" in adjustments
    assert adjustments["p1"]["minutes"] > 0
    assert "PARTIALLY VERIFIED" in adjustments["p1"]["status"]
    assert meta["adjusted_players"] >= 1
    assert adjustments["p1"]["minutes"] <= 6.0


def test_rotation_estimator_does_not_infer_injury_when_feed_unavailable():
    adjustments, meta = estimate_rotation_adjustments(
        history_frame(), roster_frame(), out_injury(), as_of_date="2026-12-01",
        feed_ok=False
    )
    assert adjustments == {}
    assert meta["out_players"] == 0


def test_rotation_estimator_does_not_adjust_from_single_nonappearance():
    adjustments, _ = estimate_rotation_adjustments(
        history_frame(absent_games=(7,)), roster_frame(), out_injury(),
        as_of_date="2026-12-01"
    )
    assert adjustments == {}


def test_espn_rotation_parser_extracts_game_id_date_and_minutes():
    payload = {
        "labels": ["MIN", "FG", "3PT", "FT", "REB", "AST", "STL", "BLK", "PTS"],
        "events": {
            "401999001": {
                "id": "401999001", "gameDate": "2026-12-01T00:00Z",
                "opponent": {"abbreviation": "BOS"}
            }
        },
        "seasonTypes": [{
            "displayName": "2026-27 Regular Season",
            "categories": [{
                "events": [{
                    "eventId": "401999001", "stats": ["34:30", "8-16", "3-7", "3-4", "8", "6", "2", "1", "22"]
                }]
            }]
        }]
    }
    rows = _parse_espn_rotation_gamelog(payload, "p1", "Primary", "AAA")
    assert len(rows) == 1
    assert rows[0]["EVENT_ID"] == "401999001"
    assert rows[0]["MIN"] == 34.5
    assert rows[0]["GAME_DATE"] == "2026-12-01T00:00Z"
    assert rows[0]["OPPONENT"] == "BOS"
    assert rows[0]["FGA"] == 16
    assert rows[0]["FG3M"] == 3
    assert rows[0]["FG3A"] == 7
    assert rows[0]["FTA"] == 4
    assert rows[0]["STL"] == 2
    assert rows[0]["BLK"] == 1


def test_rotation_history_uses_nearest_before_and_after_within_window():
    logs = history_frame(absent_games=(6, 7, 8))
    # A short window excludes the distant boundary games, but preserves the
    # local non-appearance signal where the teammate is observed both sides.
    history = build_rotation_history(
        logs, roster_frame(), as_of_date="2026-12-01", active_window_days=4
    )
    target = history[history["PLAYER_ID"] == "p1"]
    absent_count = sum("p2" in ids for ids in target["ABSENT_IDS"])
    assert absent_count == 3


def test_rotation_engine_version_is_current():
    from engine.rotation import ROTATION_ENGINE_VERSION
    assert ROTATION_ENGINE_VERSION >= 2


def test_rotation_history_skips_same_day_appearance_when_finding_next_game():
    logs = history_frame(absent_games=(6, 7, 8))
    # A separate event on the same calendar date must not count as a "next"
    # appearance; the nearest strictly later date is used, as in the original rule.
    same_day = []
    for player in roster_frame().to_dict("records"):
        if player["PLAYER_ID"] == "p1":
            continue
        same_day.append({
            "PLAYER_ID": player["PLAYER_ID"], "PLAYER_NAME": player["PLAYER_NAME"],
            "TEAM_ABBREVIATION": "AAA", "EVENT_ID": "g6-extra",
            "GAME_DATE": "2026-11-07T00:00:00Z", "OPPONENT": "BBB",
            "MIN": player["MIN"],
        })
    logs = pd.concat([logs, pd.DataFrame(same_day)], ignore_index=True)
    history = build_rotation_history(logs, roster_frame(), as_of_date="2026-12-01")
    target = history[(history["EVENT_ID"] == "g6") & (history["PLAYER_ID"] == "p1")].iloc[0]
    assert "p2" in target["ABSENT_IDS"]
