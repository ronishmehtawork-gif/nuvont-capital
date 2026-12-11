"""Polite HTTP for the Team Watchlist's public-web sources (Yahoo, NSE, Screener, news feeds).

The rules, in one place:
  * Each host gets its own minimum gap between requests.
  * A 403 or 429 means "no": that host is not asked again for the rest of the run. Nothing here retries a refusal,
    rotates a disguise or tries another route to the same page.
  * A server error (5xx) gets one more try after a short pause. Anything else is reported once and left alone.
  * Answers are capped in size, and never raise: the caller always gets a Resp to look at.
  * It never talks to Supabase. The database client has its own identity (radar/watchlist_store.py), and a scraper's
    browser-style User-Agent must never reach it (Supabase answers 401 to a secret key sent with a browser UA).
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from .http import USER_AGENT

REFUSED = (403, 429)
MAX_BYTES = 6_000_000


@dataclass
class Resp:
    status: int | None
    text: str = ""
    error: str = ""
    url: str = ""      # where the answer finally came from, after any redirect

    @property
    def ok(self) -> bool:
        return self.status is not None and 200 <= self.status < 300 and bool(self.text)


class Net:
    def __init__(self, session=None, sleep=time.sleep, clock=time.monotonic, max_bytes: int = MAX_BYTES):
        self.s = session or requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"})
        self.sleep, self.clock, self.max_bytes = sleep, clock, max_bytes
        self._last: dict[str, float] = {}
        self.refused: set[str] = set()
        self.tally: dict[str, Counter] = {}
        self.last: dict = {}      # the latest answer's status and, for an error, a short note from the server (never the request, so never a key)

    def get(self, url: str, gap: float = 1.0, headers: dict | None = None, timeout: int = 20) -> Resp:
        return self._send("GET", url, gap, headers, timeout, None)

    def post_json(self, url: str, body: dict, gap: float = 1.0, headers: dict | None = None, timeout: int = 60) -> Resp:
        """POST a JSON body (used for the AI summary call). Same pacing, refusal and size rules as get()."""
        return self._send("POST", url, gap, headers, timeout, body)

    def _send(self, method: str, url: str, gap: float, headers: dict | None, timeout: int, body: dict | None) -> Resp:
        host = (urlparse(url).hostname or "").lower()
        if host == "supabase.co" or host.endswith(".supabase.co"):
            raise ValueError("the scraper client never talks to Supabase")
        if host in self.refused:
            return self._note(host, Resp(None, error="skipped: this host refused earlier in the run"))
        result = Resp(None, error="no attempt")
        for attempt in range(2):
            wait = gap - (self.clock() - self._last.get(host, float("-inf")))
            if wait > 0:
                self.sleep(wait)
            self._last[host] = self.clock()
            try:
                if method == "GET":
                    r = self.s.get(url, headers=headers, timeout=timeout)
                else:
                    r = self.s.post(url, json=body, headers=headers, timeout=timeout)
            except requests.RequestException as e:
                result = Resp(None, error=type(e).__name__)
                break
            if len(r.content or b"") > self.max_bytes:
                result = Resp(r.status_code, error="answer too large")
                break
            result = Resp(r.status_code, r.text or "", "" if r.ok else f"HTTP {r.status_code}", str(getattr(r, "url", "") or ""))
            if r.status_code in REFUSED:
                self.refused.add(host)
                break
            if r.status_code < 500:
                break
            self.sleep(2)
        self.last = {"status": result.status, "error": result.error, "note": (result.text or "")[:1500] if (result.status or 0) >= 400 else ""}
        return self._note(host, result)

    def _note(self, host: str, r: Resp) -> Resp:
        self.tally.setdefault(host, Counter())[r.status if r.status is not None else "none"] += 1
        return r

    def summary(self) -> str:
        """Request counts per host and status. Hosts and numbers only: nothing a team member watches."""
        return "; ".join(f"{h}: " + ", ".join(f"{k}x{v}" for k, v in sorted(c.items(), key=str)) for h, c in sorted(self.tally.items()))
