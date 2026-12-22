"""The Research Desk's dossier contract: what a company's research and financial pack looks like, how it is checked, and which tier it earns.

One module, three users: the seed (data/research/*.json -> sql/research_desk.sql), the Gemini worker (radar/research_worker.py) and the
tests. A pack that passes `classify` as COMPLETE_DOSSIER has all three financial statements, the key research sections and a named peer
set; anything less is a DRHP_DISSECTION. Listed coverage is never stored: the browser builds it on demand from tables that already exist.

Pack shape (all amounts in Rs crore, per-share values in rupees, ratios in %):

    {"slug", "name", "stage": "DRHP" | "RHP" | "LISTED", "sector", "ticker"?,
     "source": {"doc", "label", "date"},
     "research": {"blocks": [{"id", "no"?, "group", "title", "kind", ...kind fields..., "tag"?}]},
     "financials": {"entity": "corporate" | "bank" | "nbfc", "periods": ["FY24", ...], "pl": [row], "bs": [row], "cf": [row], "notes": [str]},
     "peers": [{"name", "ticker"?, "products", "end_markets": [str], "figures"?: {...}, "tag"?}],
     "valuation": {...}}
    row = {"k": key, "label", "v": [number | null per period], "kind": "line" | "sub" | "total" | "head", "tag"?}
"""
from __future__ import annotations

import re
from typing import Any

TIERS = ("COMPLETE_DOSSIER", "DRHP_DISSECTION", "LISTED_COVERAGE")
STAGES = ("DRHP", "RHP", "LISTED")
ENTITIES = ("corporate", "bank", "nbfc")
BLOCK_KINDS = ("text", "list", "table", "steps", "milestones", "chain", "questions", "kv", "offer", "terms", "catalysts")

SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TICKER = re.compile(r"^[A-Z0-9&.-]{1,30}$")
PERIOD = re.compile(r"^(FY|H1 FY|H2 FY|Q[1-4] FY)\d{2}$|^[A-Za-z]{3} \d{4}$")

# The statements every complete dossier carries, and the lines the browser's maths cannot do without.
REQUIRED = {
    "pl": ("rev_ops", "pbt", "tax", "pat"),
    "bs": ("total_assets", "total_equity", "total_el"),
    "cf": ("cfo", "cfi", "cff"),
}
KEY_BLOCKS = ("business", "industry")
ANY_OF = (("capacity", "objects", "facilities"), ("certifications", "risks"))
MIN_BLOCKS = 8
MIN_PEERS = 3
LIMITS = {"blocks": 56, "rows": 90, "peers": 16, "periods": 8, "text": 4000, "cells": 400}


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) < 1e13


def statement_problems(fin: dict, key: str, periods: list, lenient: bool = False) -> list[str]:
    rows = fin.get(key)
    out: list[str] = []
    if not isinstance(rows, list) or not rows:
        return [f"{key}: no rows"]
    if len(rows) > LIMITS["rows"]:
        out.append(f"{key}: more than {LIMITS['rows']} rows")
    seen: set[str] = set()
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("label"), str):
            out.append(f"{key}: a row has no label")
            continue
        k = r.get("k")
        if k is not None:
            if not isinstance(k, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", k):
                out.append(f"{key}: bad key {k!r}")
            elif k in seen:
                out.append(f"{key}: key {k} repeated")
            seen.add(str(k))
        v = r.get("v")
        if v is None and r.get("kind") == "head":
            continue
        if not isinstance(v, list) or len(v) != len(periods) or not all(x is None or _num(x) for x in v):
            out.append(f"{key}: row {r.get('label')!r} does not have one number or null per period")
    for need in REQUIRED[key]:
        if need not in seen and not lenient:
            out.append(f"{key}: missing {need}")
    return out


def balance_gap(fin: dict) -> float | None:
    """Largest relative gap between total assets and total equity and liabilities across periods, or None if it cannot be tested."""
    rows = {r.get("k"): r for r in fin.get("bs", []) if isinstance(r, dict) and r.get("k")}
    a, b = rows.get("total_assets"), rows.get("total_el")
    if not a or not b or not isinstance(a.get("v"), list) or not isinstance(b.get("v"), list):
        return None
    gap = 0.0
    for x, y in zip(a["v"], b["v"]):
        if _num(x) and _num(y) and x:
            gap = max(gap, abs(x - y) / abs(x))
    return gap


def validate(pack: Any, lenient: bool = False) -> list[str]:
    """Every structural problem found. An empty list means the pack is safe to store and to draw. lenient=True is the scanner's own check on a statement it read from a document: a key line
    the document did not print is not a reason to throw the whole statement away (the dossier's tier says it is not complete), only a malformed row or period is."""
    if not isinstance(pack, dict):
        return ["pack is not an object"]
    p: list[str] = []
    slug = pack.get("slug")
    if not isinstance(slug, str) or not SLUG.fullmatch(slug) or len(slug) > 80:
        p.append("slug must be lower-case words joined by hyphens")
    if not isinstance(pack.get("name"), str) or not 1 <= len(pack["name"]) <= 160:
        p.append("name is required (1 to 160 characters)")
    if pack.get("stage") not in STAGES:
        p.append("stage must be DRHP, RHP or LISTED")
    if pack.get("ticker") is not None and not (isinstance(pack["ticker"], str) and TICKER.fullmatch(pack["ticker"])):
        p.append("ticker is not a valid NSE/BSE symbol")
    blocks = (pack.get("research") or {}).get("blocks", [])
    if not isinstance(blocks, list) or len(blocks) > LIMITS["blocks"]:
        p.append("research.blocks must be a list of at most %d blocks" % LIMITS["blocks"])
        blocks = []
    ids: set[str] = set()
    for b in blocks:
        if not isinstance(b, dict) or b.get("kind") not in BLOCK_KINDS or not isinstance(b.get("title"), str) or not isinstance(b.get("id"), str):
            p.append("a research block lacks id, title or a known kind")
            continue
        if b["id"] in ids:
            p.append(f"block id {b['id']} repeated")
        ids.add(b["id"])
    peers = pack.get("peers", [])
    if not isinstance(peers, list) or len(peers) > LIMITS["peers"]:
        p.append("peers must be a list of at most %d" % LIMITS["peers"])
    else:
        for q in peers:
            if not isinstance(q, dict) or not isinstance(q.get("name"), str) or not q["name"].strip():
                p.append("a peer has no name")
            elif q.get("ticker") is not None and not (isinstance(q["ticker"], str) and TICKER.fullmatch(q["ticker"])):
                p.append(f"peer {q['name']}: bad ticker")
    fin = pack.get("financials") or {}
    if fin:
        if fin.get("entity", "corporate") not in ENTITIES:
            p.append("financials.entity must be corporate, bank or nbfc")
        periods = fin.get("periods")
        if not isinstance(periods, list) or not 1 <= len(periods) <= LIMITS["periods"] or len(set(periods)) != len(periods) \
                or not all(isinstance(x, str) and PERIOD.fullmatch(x) for x in periods):
            p.append("financials.periods must be 1 to %d distinct labels like FY26" % LIMITS["periods"])
        else:
            for key in ("pl", "bs", "cf"):
                if key in fin:
                    p += [x for x in statement_problems(fin, key, periods, lenient) if not x.endswith("no rows")] if fin[key] else []
    return p


def classify(pack: dict) -> tuple[str, list[str]]:
    """(tier, reasons it is not a complete dossier). LISTED packs are coverage-only; they are never stored with a dossier tier above that."""
    if pack.get("stage") == "LISTED":
        return "LISTED_COVERAGE", []
    why: list[str] = []
    fin = pack.get("financials") or {}
    periods = fin.get("periods") if isinstance(fin.get("periods"), list) else []
    if len(periods) < 2:
        why.append("fewer than two financial periods")
    for key, label in (("pl", "profit and loss"), ("bs", "balance sheet"), ("cf", "cash flow")):
        bad = statement_problems(fin, key, periods) if periods else [f"{key}: no periods"]
        if bad:
            why.append(f"{label} did not parse cleanly ({bad[0]})")
    gap = balance_gap(fin)
    if gap is not None and gap > 0.005:
        why.append(f"balance sheet does not balance (gap {gap * 100:.2f}%)")
    blocks = (pack.get("research") or {}).get("blocks", [])
    ids = {b.get("id") for b in blocks if isinstance(b, dict)}
    if len(blocks) < MIN_BLOCKS:
        why.append(f"only {len(blocks)} research blocks (need {MIN_BLOCKS})")
    for need in KEY_BLOCKS:
        if need not in ids:
            why.append(f"research section {need} missing")
    for group in ANY_OF:
        if not ids & set(group):
            why.append("none of " + "/".join(group) + " present")
    peers = [q for q in pack.get("peers", []) if isinstance(q, dict) and q.get("name") and (q.get("products") or q.get("figures"))]
    if len(peers) < MIN_PEERS:
        why.append(f"only {len(peers)} peers with product or figure comparisons (need {MIN_PEERS})")
    return ("DRHP_DISSECTION" if why else "COMPLETE_DOSSIER"), why


def row_map(rows: list[dict]) -> dict[str, dict]:
    return {r["k"]: r for r in rows if isinstance(r, dict) and r.get("k")}
