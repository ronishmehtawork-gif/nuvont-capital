"""A second reader for the Research Desk: OpenAI's chat API, used only when Gemini's free daily quota is spent.

The worker builds every request in Gemini's shape (radar/research_scan.py request()). This module turns that same request into a chat
request, sends it, and reads the JSON answer the same way, so every pass, every check on the numbers and every rule about what may be
written stay exactly as they are: whoever the reader is, an amount is kept only when the document itself prints it.

It is off unless OPENAI_API_KEY is set, it is asked only after both Gemini models have said their daily quota is gone, and it makes at most
RESEARCH_OPENAI_MAX_CALLS calls in a run (see research_worker.py), so the bill has a ceiling. A request that carries a PDF (the one pass that
sends the file itself) is not sent: that pass is an optional second chance and simply stays undone."""
from __future__ import annotations

import json
import re

from .watchlist_ai import _close_json, _json_from

ENDPOINT = "https://api.openai.com/v1/chat/completions"
HOST = "api.openai.com"
DEFAULT_MODEL = "gpt-4.1-mini"      # a small, inexpensive model that takes a temperature and a JSON reply; OPENAI_MODEL overrides it
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-_:]{2,59}$")
GAP = 1.0
REASONING = re.compile(r"^(o\d|gpt-[5-9])")    # these (the gpt-5 and gpt-6 families, Luna included) take no temperature and count their thinking against the token limit


def to_chat(model: str, body: dict) -> dict | None:
    """A chat request from a Gemini-shaped one, or None when it cannot be sent (it carries a file, not text)."""
    try:
        system = "".join(p.get("text", "") for p in (body.get("systemInstruction") or {}).get("parts", []))
        user = []
        for c in body["contents"]:
            for p in c.get("parts", []):
                if "text" not in p:
                    return None
                user.append(p["text"])
        tokens = int((body.get("generationConfig") or {}).get("maxOutputTokens") or 4096)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if "json" not in (system + " ".join(user)).lower():
        system += " Reply with JSON only."          # the API refuses a JSON reply unless the word is in the request
    chat: dict = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(user)}],
                  "response_format": {"type": "json_object"}}
    if REASONING.match(model):
        chat["max_completion_tokens"] = tokens * 3
    else:
        chat["max_completion_tokens"] = tokens
        chat["temperature"] = float((body.get("generationConfig") or {}).get("temperature", 0.1))
    return chat


def call_openai(net, key: str, model: str, body: dict, timeout: int = 60) -> tuple[dict | None, str]:
    """(parsed JSON the model wrote or None, short outcome word): ok, refused (403 or 429), failed, unreadable, unsupported, bad-model-name.
    The outcome never contains the key or any text."""
    if not MODEL_RE.match(model or ""):
        return None, "bad-model-name"
    chat = to_chat(model, body)
    if chat is None:
        return None, "unsupported"
    r = net.post_json(ENDPOINT, chat, gap=GAP, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, timeout=timeout)
    if r.status in (403, 429):
        return None, "refused"
    if not r.ok:
        return None, "failed"
    try:
        choice = json.loads(r.text)["choices"][0]
        text = choice["message"]["content"] or ""
        finish = str(choice.get("finish_reason") or "")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None, "unreadable"
    # say why an answer had no usable text in the words the worker already acts on: a filtered answer is never asked again, a cut-off one is kept whole
    why = {"length": "MAX_TOKENS", "content_filter": "SAFETY"}.get(finish, "")
    if why and isinstance(getattr(net, "last", None), dict):
        net.last["finish"] = why
    obj = _json_from(text)
    if obj is None and why == "MAX_TOKENS":
        obj = _json_from(_close_json(text))
    return (obj, "ok") if obj is not None else (None, "unreadable")


def quota_kind(note: str) -> str:
    """'billing' when the account has no credit or has hit its spending limit (waiting does not help), otherwise 'rate' (a limit per minute: wait and ask again)."""
    return "billing" if re.search(r"insufficient_quota|billing|exceeded your current quota|hard limit", str(note or ""), re.I) else "rate"
