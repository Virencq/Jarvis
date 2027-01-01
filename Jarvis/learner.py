"""Lightweight local self-learning engine for Jarvis (~/.jarvis/).

Zero extra dependencies. Tracks:
- aliases.json: voice-taught STT corrections ("correction: X means Y")
- habits.json: command frequency counts (capped at 200 keys)
- missed.log: rotated log of unmatched queries for self-audit
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

_MAX_HABITS = 200
_MAX_LOG_BYTES = 256 * 1024
_CORRECTION_RE = re.compile(
    r"^\s*(?:correction|fix)\s*[:,-]?\s+(.+?)\s+(?:means|should be|is)\s+(.+?)\s*$"
    r"|^\s*always\s+replace\s+(.+?)\s+with\s+(.+?)\s*$",
    re.I,
)


def _home() -> Path:
    path = Path(os.environ.get("JARVIS_HOME") or (Path.home() / ".jarvis"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


_ALIAS_CACHE: tuple[str, int, dict[str, str]] | None = None


def load_aliases() -> dict[str, str]:
    global _ALIAS_CACHE
    path = _home() / "aliases.json"
    key = str(path)
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        _ALIAS_CACHE = None
        return {}
    if _ALIAS_CACHE is not None and _ALIAS_CACHE[0] == key and _ALIAS_CACHE[1] == mtime:
        return _ALIAS_CACHE[2]
    raw = _load_json(path)
    parsed = {
        str(k).strip().lower(): str(v).strip()
        for k, v in raw.items()
        if str(k).strip() and str(v).strip()
    }
    _ALIAS_CACHE = (key, mtime, parsed)
    return parsed


def apply_aliases(text: str, aliases: dict[str, str] | None = None) -> str:
    table = load_aliases() if aliases is None else aliases
    if not table:
        return text
    out = text
    for src in sorted(table, key=len, reverse=True):
        out = re.sub(rf"\b{re.escape(src)}\b", table[src], out, flags=re.I)
    return out


def parse_correction(text: str) -> tuple[str, str] | None:
    m = _CORRECTION_RE.match(text)
    if not m:
        return None
    src = (m.group(1) or m.group(3) or "").strip(" .,!?'\"").lower()
    dst = (m.group(2) or m.group(4) or "").strip(" .,!?'\"").lower()
    if not src or not dst or src == dst:
        return None
    return src, dst


def learn_correction(src: str, dst: str) -> str:
    path = _home() / "aliases.json"
    table = load_aliases()
    table[src.strip().lower()] = dst.strip().lower()
    _save_json(path, table)
    return f"Got it. I will read '{src}' as '{dst}' from now on."


def _to_count(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    if isinstance(value, dict) and "count" in value:
        return _to_count(value.get("count"))
    return None


def record_command(name: str) -> None:
    key = name.strip().lower()
    if not key:
        return
    try:
        path = _home() / "habits.json"
        habits: dict[str, int] = {}
        for k, v in _load_json(path).items():
            cnt = _to_count(v)
            if cnt is not None:
                habits[str(k)] = cnt
        habits[key] = habits.get(key, 0) + 1
        if len(habits) > _MAX_HABITS:
            top = sorted(habits.items(), key=lambda kv: kv[1], reverse=True)[:_MAX_HABITS]
            habits = dict(top)
        _save_json(path, habits)
    except (OSError, ValueError, TypeError):
        pass


def record_miss(query: str) -> None:
    q = query.strip()
    if not q:
        return
    try:
        path = _home() / "missed.log"
        if path.exists() and path.stat().st_size > _MAX_LOG_BYTES:
            path.replace(path.with_suffix(".log.1"))
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {q[:120]}\n")
    except OSError:
        pass


def improve_report() -> str:
    home = _home()
    raw_habits = _load_json(home / "habits.json")
    habits: dict[str, int] = {}
    for k, v in raw_habits.items():
        cnt = _to_count(v)
        if cnt is not None:
            habits[str(k)] = cnt
    aliases = load_aliases()
    parts: list[str] = []

    if habits:
        top = sorted(habits.items(), key=lambda kv: kv[1], reverse=True)[:3]
        summary = ", ".join(f"{k} ({v}x)" for k, v in top)
        parts.append(f"Top commands: {summary}.")
    else:
        parts.append("No command habits logged yet.")

    parts.append(f"Learned corrections: {len(aliases)}.")

    miss_path = home / "missed.log"
    if miss_path.exists():
        counts: dict[str, int] = {}
        for line in miss_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-100:]:
            phrase = line.split(" ", 2)[-1].strip().lower()
            if phrase:
                counts[phrase] = counts.get(phrase, 0) + 1
        if counts:
            worst = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3]
            parts.append("Frequent misses: " + ", ".join(f"{k} ({v}x)" for k, v in worst) + ".")
    return " ".join(parts)
