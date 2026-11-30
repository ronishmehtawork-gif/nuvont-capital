"""The JSON feeds behind the mobile app: docs/api/*.json, published with the dashboard on GitHub Pages.

They are built from the same payload that is embedded in docs/index.html, so the app and the website cannot disagree.
Every feed is {"schema": 1, "data": ...}. Seven feeds pass the page's data through in the page's own shape; filings.json
is the one with readable keys and a stable id per company (the same id the push alerts carry, so a tapped alert opens the
right company). meta.json lists each feed with a content hash, so the app can skip a feed that has not changed.

A feed is rewritten only when its bytes change (keys are written in sorted order, so two jobs holding the same data in a
different order still agree), and run-time stamps that move without the data moving (the fetch time
of the FII/DII report, of the listings, of the directory tables) are left out; each feed's `changed` time in meta.json
says when its content last changed. meta.json is itself rewritten only when something in it changes. Nothing secret
is ever written here: the folder is public."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from .models import company_ids

SCHEMA = 1
FEEDS = ("filings", "ipos", "listings", "market", "flows", "bankers", "directories", "sectors")
# Stamps that change on every fetch even when the data does not. The page shows them; the feeds leave them out.
VOLATILE = {"flows": ("updated",), "listings": ("updated",), "directories": ("updated",), "sectors": ("updated",)}
SEGMENT = {"M": "mainboard", "S": "sme", "U": "unknown"}


def filings_feed(rows: list[dict]) -> list[dict]:
    """One readable item per company from build_companies(..., with_keys=True), newest first as the page lists them."""
    ids = company_ids(r["k"] for r in rows)
    out = []
    for r in rows:
        page = r.get("p") or []
        out.append({
            "id": ids[r["k"]],
            "name": r["n"],
            "segment": SEGMENT.get(r["g"], "unknown"),
            "exchange": r["x"],
            "date": r["d"],
            "status": r["st"],
            "sector": r["sec"],
            "city": r["c"],
            "managers": r["b"],
            "managers_hidden": r["bm"],
            "documents": [{"title": t, "url": u} for t, u in r["docs"]],
            "page": {"label": page[0], "url": page[1]} if len(page) == 2 else None,
            "new_on": r["new"],
        })
    return out


def _data(name: str, payload: dict, rows: list[dict]):
    if name == "filings":
        return filings_feed(rows)
    part = payload.get(name)
    if isinstance(part, dict):
        part = {k: v for k, v in part.items() if k not in VOLATILE.get(name, ())}
    return part


def feed_bytes(data, sort_keys: bool = True) -> bytes:
    """Keys are sorted so the same content is always the same bytes: the hourly job holds the sector table as it was just
    fetched and the market job reads it back from state.json (which is sorted), and they must not rewrite each other's file.
    filings.json is built here in a fixed, readable order, so it keeps that order."""
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=sort_keys)
    return f'{{"schema":{SCHEMA},"data":{body}}}\n'.encode("utf-8")  # schema stays first so a person reading it sees it first


def write_if_changed(path: Path, content: bytes) -> bool:
    """Writes the file only when its bytes differ, through a temporary file so a reader never sees half of it."""
    try:
        if path.read_bytes() == content:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(content)
    os.replace(tmp, path)
    return True


def _count(data):
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return len(data["items"])
    return None


def _asof(data):
    return data.get("asof") if isinstance(data, dict) and isinstance(data.get("asof"), str) else None


def _previous(path: Path) -> dict:
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return old.get("feeds") if isinstance(old, dict) and isinstance(old.get("feeds"), dict) else {}


def write_api(api_dir: str, payload: dict, rows: list[dict], now: datetime, site_url: str = "") -> list[str]:
    """Writes the feeds and meta.json under api_dir. Returns the names of the files that actually changed."""
    root = Path(api_dir)
    before = _previous(root / "meta.json")
    stamp = now.isoformat(timespec="seconds")
    written, feeds = [], {}
    for name in FEEDS:
        data = _data(name, payload, rows)
        content = feed_bytes(data, sort_keys=name != "filings")
        if write_if_changed(root / f"{name}.json", content):
            written.append(f"{name}.json")
        sha = hashlib.sha256(content).hexdigest()[:16]
        old = before.get(name) if isinstance(before.get(name), dict) else {}
        entry = {"file": f"{name}.json", "sha": sha, "bytes": len(content),
                 "changed": old["changed"] if old.get("sha") == sha and old.get("changed") else stamp}
        for key, value in (("count", _count(data)), ("asof", _asof(data))):
            if value is not None:
                entry[key] = value
        feeds[name] = entry
    wa = payload.get("whatsapp")
    meta = {"schema": SCHEMA, "site": site_url if site_url.startswith("https://") else "", "feeds": feeds,
            "health": payload.get("health") or [], "whatsapp": wa if isinstance(wa, dict) else None}
    if write_if_changed(root / "meta.json", (json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")):
        written.append("meta.json")
    return written
