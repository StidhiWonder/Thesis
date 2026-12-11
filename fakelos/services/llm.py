"""Client for the external language model.

Two wire formats are supported: the OpenAI chat-completions format (also
spoken by Azure OpenAI, Mistral, Ollama, LM Studio and others) and the
Anthropic messages format. The standard library's ``urllib`` is enough
for a single JSON request, so no SDK is required.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from flask import current_app

DEFAULT_URLS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
}


class LLMError(Exception):
    """The model could not be reached or returned an unusable answer."""


def is_configured() -> bool:
    cfg = current_app.config
    return bool(cfg["AI_API_KEY"]) and cfg["AI_PROVIDER"] in DEFAULT_URLS


def endpoint() -> str:
    cfg = current_app.config
    return cfg["AI_API_URL"] or DEFAULT_URLS.get(cfg["AI_PROVIDER"], "")


def describe() -> dict:
    """What the interface shows about the active engine."""
    cfg = current_app.config
    if not is_configured():
        return {"mode": "rules", "provider": None, "model": None, "host": None}
    return {"mode": "llm", "provider": cfg["AI_PROVIDER"], "model": cfg["AI_MODEL"],
            "host": urlsplit(endpoint()).hostname or endpoint()}


def complete(system_prompt: str, user_prompt: str) -> tuple[str, int]:
    """Send one request; return ``(answer text, duration in ms)``."""
    cfg = current_app.config
    if not is_configured():
        raise LLMError("not configured")

    if cfg["AI_PROVIDER"] == "anthropic":
        payload = {"model": cfg["AI_MODEL"], "max_tokens": 1000, "system": system_prompt,
                   "messages": [{"role": "user", "content": user_prompt}]}
        headers = {"Content-Type": "application/json", "x-api-key": cfg["AI_API_KEY"],
                   "anthropic-version": "2023-06-01"}
    else:
        payload = {"model": cfg["AI_MODEL"], "max_tokens": 1000, "temperature": 0,
                   "messages": [{"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt}]}
        headers = {"Content-Type": "application/json",
                   "Authorization": f"Bearer {cfg['AI_API_KEY']}"}

    request = urllib.request.Request(endpoint(), data=json.dumps(payload).encode("utf-8"),
                                     headers=headers, method="POST")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=cfg["AI_TIMEOUT"]) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise LLMError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"δεν υπήρξε απόκριση ({type(exc).__name__})") from exc
    except ValueError as exc:
        raise LLMError("μη έγκυρη απάντηση") from exc
    duration = int((time.monotonic() - started) * 1000)

    try:
        if cfg["AI_PROVIDER"] == "anthropic":
            text = "\n".join(block.get("text", "") for block in body.get("content", [])
                             if block.get("type") == "text")
        else:
            text = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise LLMError("μη αναμενόμενη μορφή απάντησης") from exc
    return text or "", duration


def parse_json(text: str) -> dict | None:
    """Pull the JSON object out of a model answer (tolerates code fences)."""
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    match = re.search(r"\{.*\}", cleaned, re.S)
    try:
        parsed = json.loads(match.group(0) if match else cleaned)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None
