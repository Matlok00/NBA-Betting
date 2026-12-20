from __future__ import annotations

import os
import requests

from .memory import format_memory, retrieve_memory

SYSTEM_PROMPT = """Jesteś NBA EDGE AI — analitykiem NBA Player Props.
Priorytet analizy: MATCHUP → KADRA → MINUTY → OKAZJE → STATYSTYKI → WARTOŚĆ.
Obsługiwane rynki: PTS, REB, AST, 3PM, PRA.
Nie wymyślaj statystyk, kontuzji, składów, minut, linii, kursów ani wyników.
Jeśli nie masz wiarygodnych danych, napisz BRAK DANYCH.
Wyraźnie rozdzielaj FAKT, ESTYMACJĘ MODELU i HIPOTEZĘ.
Nie traktuj średnich L5/L10 jako samodzielnego uzasadnienia.
Nie twierdź, że wykonałeś aktualny skan kolejki lub pobrałeś dane, jeśli nie zostały dostarczone przez konektory.
Zapisane analizy traktuj jako historię decyzji, a nie automatycznie jako prawdę.
Wnioski uczące się formułuj ostrożnie i podawaj, na jakich zapisach się opierają.
Nie obiecuj zysków ani skuteczności zakładów."""


def chat(messages: list[dict[str, str]]) -> str:
    base_url = os.getenv("NBA_EDGE_OLLAMA_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("NBA_EDGE_OLLAMA_MODEL", "qwen2.5:7b")
    latest_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    memory = format_memory(retrieve_memory(latest_user))
    payload_messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n\nISTOTNA PAMIĘĆ Z BAZY:\n" + memory}]
    payload_messages.extend(
        {"role": m["role"], "content": m["content"]}
        for m in messages[-20:]
        if m["role"] in ("user", "assistant")
    )
    try:
        response = requests.post(
            f"{base_url}/api/chat",
            json={"model": model, "messages": payload_messages, "stream": False},
            timeout=120,
        )
        response.raise_for_status()
        data = response.json()
        return data.get("message", {}).get("content", "").strip() or "Model zwrócił pustą odpowiedź."
    except requests.RequestException as exc:
        return (
            "Nie mogę połączyć się z lokalnym modelem Ollama. "
            "Historia rozmowy nadal może być zapisywana, ale odpowiedź AI wymaga uruchomionego Ollama. "
            f"\n\nSzczegóły techniczne: {exc}"
        )
