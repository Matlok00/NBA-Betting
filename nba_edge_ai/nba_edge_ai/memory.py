from __future__ import annotations

import sqlite3
from typing import Any

from .db import connect


def retrieve_memory(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Lightweight lexical retrieval for the MVP; replace with hybrid full-text/vector retrieval later."""
    terms = [t.strip(".,?!:;()[]{}\"'").lower() for t in query.split()]
    terms = [t for t in terms if len(t) >= 4][:12]
    if not terms:
        return []

    clauses = []
    params: list[Any] = []
    for term in terms:
        pattern = f"%{term}%"
        clauses.append("(player_name LIKE ? OR matchup_notes LIKE ? OR roster_notes LIKE ? OR risk_notes LIKE ?)")
        params.extend([pattern] * 4)

    sql = f"""
        SELECT id, game_date, player_name, team, opponent, market, line, odds,
               projection, recommendation, matchup_notes, roster_notes, risk_notes,
               data_quality, created_at
        FROM analyses
        WHERE {" OR ".join(clauses)}
        ORDER BY created_at DESC
        LIMIT ?
    """
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


def format_memory(records: list[dict[str, Any]]) -> str:
    if not records:
        return "Brak pasujących wcześniejszych analiz w bazie."
    blocks = []
    for r in records:
        blocks.append(
            f"Analiza #{r['id']} | {r.get('game_date') or 'data nieznana'} | "
            f"{r.get('player_name') or 'zawodnik nieznany'} | {r.get('market') or 'rynek nieznany'} "
            f"| linia={r.get('line')} | projekcja={r.get('projection')} "
            f"| status danych={r.get('data_quality')}\n"
            f"Rekomendacja: {r.get('recommendation') or 'brak'}\n"
            f"Matchup: {r.get('matchup_notes') or 'BRAK DANYCH'}\n"
            f"Kadra: {r.get('roster_notes') or 'BRAK DANYCH'}\n"
            f"Ryzyka: {r.get('risk_notes') or 'BRAK DANYCH'}"
        )
    return "\n\n".join(blocks)
