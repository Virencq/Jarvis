"""Lightweight SQLite personal memory for Jarvis (zero extra dependencies)."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path

_STOP = {
    "a", "an", "the", "is", "are", "was", "were", "my", "me", "i", "you", "to",
    "of", "in", "on", "for", "with", "that", "this", "what", "about", "do", "does",
}


def db_path() -> Path:
    home = Path(os.environ.get("JARVIS_HOME") or (Path.home() / ".jarvis"))
    home.mkdir(parents=True, exist_ok=True)
    return home / "memory.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.execute(
        "CREATE TABLE IF NOT EXISTS facts ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "text TEXT NOT NULL UNIQUE, "
        "created_at REAL NOT NULL)"
    )
    return conn


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in _STOP}


def save_fact(text: str) -> str:
    clean = text.strip()
    if not clean:
        return "Tell me what to remember."
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO facts (text, created_at) VALUES (?, ?)",
            (clean, time.time()),
        )
    return f"Saved to memory: {clean}."


def search_facts(query: str, limit: int = 5) -> list[str]:
    q_tokens = _tokens(query)
    with _connect() as conn:
        rows = conn.execute("SELECT text, created_at FROM facts ORDER BY created_at DESC LIMIT 200").fetchall()
    if not q_tokens:
        return [r[0] for r in rows[:limit]]
    scored: list[tuple[int, float, str]] = []
    for text, created in rows:
        overlap = len(q_tokens & _tokens(text))
        if overlap:
            scored.append((overlap, float(created), text))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


def forget_fact(query: str) -> str:
    q = query.strip().lower()
    if not q:
        return "Tell me which memory to forget."
    with _connect() as conn:
        cur = conn.execute("DELETE FROM facts WHERE lower(text) LIKE ?", (f"%{q}%",))
        deleted = cur.rowcount
    return f"Forgot {deleted} matching memory item(s)." if deleted else "No matching memory found."
