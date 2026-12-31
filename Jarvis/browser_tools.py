"""Lightweight browser helpers (zero extra dependencies)."""

from __future__ import annotations

import re
import webbrowser
from urllib.parse import quote_plus

_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$", re.I)


def search_youtube(query: str) -> str:
    q = query.strip()
    if not q:
        return "Say what to search on YouTube."
    webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(q)}")
    return f"Searching YouTube for {q}."


def open_url(target: str) -> str:
    raw = target.strip().rstrip(".,!?")
    if not raw:
        return "Say which website to open."
    if raw.startswith(("http://", "https://")):
        webbrowser.open(raw)
        return f"Opening {raw}."
    host = raw.split("/", 1)[0].strip()
    if not _DOMAIN_RE.match(host):
        return f"Invalid website: {raw}"
    webbrowser.open(f"https://{raw}")
    return f"Opening {host}."
