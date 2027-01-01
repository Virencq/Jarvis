"""OpenAI-compatible AI service access."""

from __future__ import annotations

import os

import requests

_SESSION = requests.Session()


def chat_completion(settings: dict[str, str], messages: list[dict[str, str]], **options: object) -> str | None:
    api_key = (
        os.environ.get("JARVIS_AI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or settings.get("api_key")
        or ""
    ).strip()
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    base = settings["base_url"].rstrip("/")
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    try:
        response = _SESSION.post(
            url,
            headers=headers,
            json={"model": settings["model"], "messages": messages, **options},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()
    except requests.exceptions.HTTPError as exc:
        body = (exc.response.text[:200] if exc.response is not None else "").strip()
        print(f"[ai] HTTP {exc.response.status_code if exc.response is not None else '?'} from {url}: {body}")
        return None
    except (requests.exceptions.RequestException, KeyError, IndexError, ValueError) as exc:
        print(f"[ai] failed ({url}): {exc}")
        return None
