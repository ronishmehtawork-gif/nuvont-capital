"""The Team Watchlist workers' door into Supabase (PostgREST over plain HTTPS: `requests` and nothing else).

Identity and keys
  * The secret key (sb_secret_...) goes in the `apikey` header ONLY. It is not a JWT, so it is never sent as a Bearer
    token. The legacy service_role JWT and the publishable key are refused outright.
  * Requests carry their own User-Agent, NuvontWatchlistSync/1.0. A browser-style User-Agent (like the one the web
    scrapers use) makes Supabase answer 401 to a secret key, and must never be used here.
  * The key is held privately: it is not in repr(), not in any error, and nothing in this module prints it.

What goes in the public Actions log
  The log of a public repository is world-readable, and the rows here say what the research team watches. So errors
  carry only the HTTP status and PostgREST's short error code. Never a row, a ticker, a message or a hint (PostgREST
  puts the offending value in those).

Not configured is not an error: with SUPABASE_URL or SUPABASE_SECRET_KEY unset, from_env() returns None and the
caller does nothing.
"""
from __future__ import annotations

import json
import re
import time
from typing import Iterable
from urllib.parse import urlparse

import requests

USER_AGENT = "NuvontWatchlistSync/1.0"
URL_RE = re.compile(r"^https://[a-z0-9]{8,40}\.supabase\.co$")
KEY_RE = re.compile(r"^sb_secret_[A-Za-z0-9_-]{16,}$")
RETRY_STATUS = (429, 500, 502, 503, 504)
CHUNK = 400
PAGE = 1000


class StoreConfigError(Exception):
    """The settings are present but wrong. The message never contains a value."""


class StoreError(Exception):
    """A request failed. Carries the HTTP status and PostgREST's error code, nothing else."""

    def __init__(self, status: int | None, code: str = ""):
        self.status, self.code = status, code
        super().__init__("Supabase request failed" + (f" (HTTP {status}" + (f", {code}" if code else "") + ")" if status else " (no answer)"))


class Store:
    def __init__(self, url: str, key: str, session=None, sleep=time.sleep):
        base = (url or "").strip().rstrip("/")
        key = (key or "").strip()
        if not URL_RE.match(base):
            raise StoreConfigError("SUPABASE_URL must look like https://<project-ref>.supabase.co")
        if key.startswith("sb_publishable_"):
            raise StoreConfigError("SUPABASE_SECRET_KEY holds a publishable key; the workers need the secret key (sb_secret_...)")
        if key.startswith("eyJ"):
            raise StoreConfigError("SUPABASE_SECRET_KEY holds a legacy JWT key; use the new secret key (sb_secret_...)")
        if not KEY_RE.match(key):
            raise StoreConfigError("SUPABASE_SECRET_KEY is not a secret key (sb_secret_...)")
        self._base, self._key = base, key
        self._s = session or requests.Session()
        self._sleep = sleep

    def __repr__(self) -> str:  # a key must not leak through a debug print
        return "Store(<configured>)"

    @classmethod
    def from_env(cls, env=None, session=None) -> "Store | None":
        import os
        env = os.environ if env is None else env
        url, key = (env.get("SUPABASE_URL") or "").strip(), (env.get("SUPABASE_SECRET_KEY") or "").strip()
        if not url or not key:
            return None
        return cls(url, key, session=session)

    # -- plumbing -------------------------------------------------------------------------------------------------
    def _headers(self, prefer: str | None = None) -> dict:
        h = {"apikey": self._key, "User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"}
        if prefer:
            h["Prefer"] = prefer
        return h

    def _call(self, method: str, path: str, params: dict | None = None, body=None, prefer: str | None = None):
        url = f"{self._base}/rest/v1/{path}"
        data = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8") if body is not None else None
        last: StoreError = StoreError(None)
        for attempt in range(3):
            try:
                r = self._s.request(method, url, params=params, data=data, headers=self._headers(prefer), timeout=30)
            except requests.RequestException:
                last = StoreError(None)
            else:
                if r.status_code < 300:
                    return r
                code = ""
                try:
                    c = r.json().get("code")
                    code = c if isinstance(c, str) and re.fullmatch(r"[A-Za-z0-9]{1,12}", c) else ""
                except (ValueError, AttributeError):
                    pass
                last = StoreError(r.status_code, code)
                if r.status_code not in RETRY_STATUS:
                    raise last
            if attempt < 2:
                self._sleep(2 * (attempt + 1))
        raise last

    # -- reads ----------------------------------------------------------------------------------------------------
    def select(self, table: str, params: dict | None = None) -> list[dict]:
        """Every matching row (pages of 1000, which is what PostgREST returns at most)."""
        out: list[dict] = []
        offset = 0
        while True:
            q = dict(params or {})
            q["limit"], q["offset"] = PAGE, offset
            rows = self._call("GET", table, params=q).json()
            out.extend(rows)
            if len(rows) < PAGE:
                return out
            offset += PAGE

    def has_rows(self, table: str, column: str, where: dict | None = None) -> bool:
        """Is there at least one row (matching `where`, if given)? One tiny request, instead of reading the table to count it."""
        return bool(self._call("GET", table, params={**(where or {}), "select": column, "limit": 1}).json())

    def select_in(self, table: str, column: str, values: Iterable[str], params: dict | None = None, size: int = 100) -> list[dict]:
        vals = sorted(set(values))
        out: list[dict] = []
        for i in range(0, len(vals), size):
            q = dict(params or {})
            q[column] = "in.(" + ",".join(_quote(v) for v in vals[i:i + size]) + ")"
            out.extend(self.select(table, q))
        return out

    # -- writes ---------------------------------------------------------------------------------------------------
    def upsert(self, table: str, rows: list[dict], on_conflict: str, ignore_duplicates: bool = False) -> int:
        """Insert rows, merging into (or, with ignore_duplicates, leaving alone) any row with the same key. Rows with
        different column sets go in separate requests, so a missing column is never written as NULL by accident."""
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            groups.setdefault(tuple(sorted(row)), []).append(row)
        resolution = "ignore-duplicates" if ignore_duplicates else "merge-duplicates"
        for cols, group in groups.items():
            for i in range(0, len(group), CHUNK):
                self._call("POST", table, params={"on_conflict": on_conflict, "columns": ",".join(cols)},
                           body=group[i:i + CHUNK], prefer=f"resolution={resolution},return=minimal")
        return len(rows)

    def update(self, table: str, params: dict, values: dict) -> None:
        """Set `values` on every row matching `params` (a filter is required: an unfiltered update would touch every row)."""
        if not params or not values:
            raise ValueError("an update needs a filter and values")
        self._call("PATCH", table, params=params, body=values, prefer="return=minimal")

    def delete(self, table: str, params: dict) -> None:
        if not params:
            raise ValueError("a delete needs a filter")
        self._call("DELETE", table, params=params, prefer="return=minimal")

    def rpc(self, name: str, args: dict):
        return self._call("POST", f"rpc/{name}", body=args).json()


def _quote(v: str) -> str:
    """A value inside a PostgREST in.(...) list: quoted when it holds a character the list syntax uses."""
    v = str(v)
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"' if re.search(r'[,()"\\\s]', v) else v


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()
