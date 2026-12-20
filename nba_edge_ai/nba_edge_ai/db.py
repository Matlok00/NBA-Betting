from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "nba_edge_ai.sqlite3"


def db_path() -> Path:
    return Path(os.getenv("NBA_EDGE_DB_PATH", str(DEFAULT_DB)))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    schema = """
    CREATE TABLE IF NOT EXISTS conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL DEFAULT 'Nowa rozmowa',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES conversations(id),
        role TEXT NOT NULL CHECK(role IN ('user','assistant','system')),
        content TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS analysis_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER REFERENCES conversations(id),
        event_type TEXT NOT NULL DEFAULT 'chat_analysis',
        user_request TEXT NOT NULL,
        assistant_response TEXT NOT NULL,
        source_status TEXT NOT NULL DEFAULT 'NOT_CONNECTED',
        structured_payload TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS analyses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER REFERENCES conversations(id),
        game_date TEXT,
        player_name TEXT,
        team TEXT,
        opponent TEXT,
        market TEXT,
        line REAL,
        odds REAL,
        projection REAL,
        probability_over REAL,
        probability_under REAL,
        recommendation TEXT,
        matchup_notes TEXT,
        roster_notes TEXT,
        minutes_notes TEXT,
        opportunity_notes TEXT,
        statistical_notes TEXT,
        risk_notes TEXT,
        data_quality TEXT NOT NULL DEFAULT 'UNKNOWN',
        source_snapshot TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        immutable_before_game INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS candidates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        analysis_id INTEGER REFERENCES analyses(id),
        player_name TEXT NOT NULL,
        team TEXT,
        opponent TEXT,
        market TEXT NOT NULL,
        line REAL,
        odds REAL,
        projection REAL,
        status TEXT NOT NULL DEFAULT 'SHORTLIST_ONLY',
        rejection_reason TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS picks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        analysis_id INTEGER REFERENCES analyses(id),
        candidate_id INTEGER REFERENCES candidates(id),
        player_name TEXT NOT NULL,
        team TEXT,
        opponent TEXT,
        game_date TEXT,
        market TEXT NOT NULL,
        selection TEXT NOT NULL,
        line REAL NOT NULL,
        odds REAL,
        stake REAL,
        source TEXT,
        accepted_by_user INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS game_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pick_id INTEGER REFERENCES picks(id),
        actual_value REAL,
        result TEXT NOT NULL,
        player_minutes REAL,
        settled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        source TEXT,
        notes TEXT
    );
    CREATE TABLE IF NOT EXISTS source_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_name TEXT NOT NULL,
        entity_type TEXT NOT NULL,
        entity_key TEXT,
        observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        status TEXT NOT NULL,
        payload TEXT,
        error TEXT
    );
    CREATE TABLE IF NOT EXISTS learning_observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        related_analysis_id INTEGER REFERENCES analyses(id),
        category TEXT NOT NULL,
        observation TEXT NOT NULL,
        evidence TEXT,
        confidence TEXT NOT NULL DEFAULT 'UNVERIFIED',
        applied_to_knowledge INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS model_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        model_name TEXT NOT NULL,
        model_version TEXT,
        market TEXT,
        train_window TEXT,
        test_window TEXT,
        metrics_json TEXT,
        baseline_metrics_json TEXT,
        approved INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
    CREATE INDEX IF NOT EXISTS idx_analysis_events_conversation ON analysis_events(conversation_id, id);
    CREATE INDEX IF NOT EXISTS idx_analyses_player_date ON analyses(player_name, game_date);
    CREATE INDEX IF NOT EXISTS idx_picks_date ON picks(game_date);
    CREATE INDEX IF NOT EXISTS idx_learning_category ON learning_observations(category, created_at);
    """
    with connect() as conn:
        conn.executescript(schema)


def create_conversation(title: str = "Nowa rozmowa") -> int:
    with connect() as conn:
        cur = conn.execute("INSERT INTO conversations(title) VALUES (?)", (title,))
        return int(cur.lastrowid)


def list_conversations(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def save_message(conversation_id: int, role: str, content: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO messages(conversation_id, role, content) VALUES (?,?,?)",
            (conversation_id, role, content),
        )
        conn.execute(
            "UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (conversation_id,),
        )


def save_analysis_event(conversation_id: int, user_request: str, assistant_response: str,
                        event_type: str = "chat_analysis",
                        source_status: str = "NOT_CONNECTED") -> int:
    """Persist the complete AI analysis turn, including responses that are not picks."""
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO analysis_events
            (conversation_id, event_type, user_request, assistant_response, source_status)
            VALUES (?,?,?,?,?)""",
            (conversation_id, event_type, user_request, assistant_response, source_status),
        )
        return int(cur.lastrowid)


def get_messages(conversation_id: int, limit: int = 60) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]


def save_learning_observation(category: str, observation: str, evidence: str = "",
                              related_analysis_id: int | None = None,
                              confidence: str = "UNVERIFIED") -> int:
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO learning_observations
            (related_analysis_id, category, observation, evidence, confidence)
            VALUES (?,?,?,?,?)""",
            (related_analysis_id, category, observation, evidence, confidence),
        )
        return int(cur.lastrowid)


def recent_learning(limit: int = 12) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT category, observation, evidence, confidence, created_at
            FROM learning_observations ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def counts() -> dict[str, int]:
    tables = ("analysis_events", "analyses", "candidates", "picks", "game_results", "learning_observations")
    with connect() as conn:
        return {table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) for table in tables}
