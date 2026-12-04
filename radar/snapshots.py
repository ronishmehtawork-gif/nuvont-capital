"""Publish the dashboard's data behind the sign-in: one row per file in public.dashboard_snapshots.

The public page (docs/index.html, see radar/site.py) carries no market, IPO or filings data. The workers that build it also upsert the
same data here, with the Supabase secret key, and the page reads it after a team member signs in (the table is readable by signed-in
members only: sql/watchlist_broker_and_gate.sql).

  id 'latest'           the bundle the page draws: companies, sectors, market, IPOs, listings, flows, bankers, directories, health and the
                        WhatsApp link. About half a megabyte; replaced in place, so the table never grows.
  id 'bankers_history'  the long banker deal history, which the page fetches only when a banker's tear-sheet is opened.

Nothing here can stop a run: a missing secret, a refusal or a network error is reported in one line (a status code, never a value) and the
run goes on. Nothing is sent unless SUPABASE_URL and SUPABASE_SECRET_KEY are both set."""
from __future__ import annotations

import json
from typing import Any

from .watchlist_store import Store, StoreConfigError, StoreError

LATEST, HISTORY = "latest", "bankers_history"
MAX_BYTES = 3_500_000   # the table refuses a row over 4,000,000 bytes: stay clear of it so a bigger day is reported here, not refused there


def _size(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def rows_for(payload: dict, history: dict | None) -> list[dict]:
    """The rows to publish. A snapshot only exists when Supabase is configured, so the page is told the Watchlist Desk exists."""
    rows = [{"id": LATEST, "payload": {**payload, "watchlist": True}}]
    if history:
        rows.append({"id": HISTORY, "payload": history})
    return rows


def publish(build, env=None, store: Store | None = None) -> dict:
    """Upsert the build's data. Returns {"ok": bool, "rows": n, "bytes": n, "note": str}; never raises."""
    try:
        store = store or Store.from_env(env)
    except StoreConfigError as e:
        return _say({"ok": False, "rows": 0, "bytes": 0, "note": str(e)})
    if store is None:
        return {"ok": False, "rows": 0, "bytes": 0, "note": "not configured"}
    rows = rows_for(build.payload, build.history)
    total = 0
    for r in rows:
        n = _size(r["payload"])
        total += n
        if n > MAX_BYTES:
            return _say({"ok": False, "rows": 0, "bytes": total, "note": f"the {r['id']} row is {n:,} bytes, over the {MAX_BYTES:,} limit"})
    try:
        store.upsert("dashboard_snapshots", rows, on_conflict="id")
    except StoreError as e:
        return _say({"ok": False, "rows": 0, "bytes": total, "note": str(e)})
    except Exception as e:  # noqa: BLE001 - a snapshot that cannot be sent never stops the run
        return _say({"ok": False, "rows": 0, "bytes": total, "note": type(e).__name__})
    return _say({"ok": True, "rows": len(rows), "bytes": total, "note": ""})


def _say(info: dict) -> dict:
    """One line for the run log: counts and a status, nothing from the data."""
    print("dashboard snapshot:", "published " + f"{info['rows']} row(s), {info['bytes']:,} bytes" if info["ok"] else "not published (" + info["note"] + ")")
    return info
