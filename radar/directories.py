"""IPO Platform's merchant-banker and anchor-investor tables, saved once a day for the Filings page.

Three public pages carry everything needed, and each holds the whole table in its own HTML (no hidden paging):
  * /merchant-bankers/sme        every SME merchant banker: IPOs managed, funds raised (Rs crore), average issue size,
                                 average listing gain, average subscription and city
  * /merchant-bankers/mainboard  the same for mainboard issues (no city)
  * /year-wise-anchor-investors  every anchor investor: IPOs, SME and mainboard split, amount invested and current
                                 value of those holdings (Rs crore)

Rules, shared with the rest of the radar:
  * Money stays in crores as published. IPO Platform groups digits the Indian way (5,47,949.37); each cell also carries
    the plain number in its data-order attribute, which is what is read, so a lakh/crore grouping can never be misread.
  * Nothing is estimated. A cell that is empty stays empty. Averages that IPO Platform does not publish are not worked out.
  * A page that fails, changes shape, or comes back with far fewer rows than before leaves the saved copy as it was,
    per table, so one broken page never takes the others down with it.
  * Firm names go through bankers.canon(), the same cleaning the filings use, so a firm on IPO Platform and the same
    firm in a draft prospectus end up as one row."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from . import bankers

BASE = "https://www.ipoplatform.com"
MB_PAGES = {"S": BASE + "/merchant-bankers/sme", "M": BASE + "/merchant-bankers/mainboard"}
AI_PAGE = BASE + "/year-wise-anchor-investors"
# A table with fewer rows than this is a stub or a changed page, never a real answer (live: 110 SME, 118 mainboard, 847 anchors).
MIN_ROWS = {"S": 60, "M": 60, "A": 300}
REFRESH_HOURS = 12
_HOSTS = {"www.ipoplatform.com", "ipoplatform.com"}


class DirectoryError(Exception):
    pass


# ----------------------------------------------------------------------------------------------------------- parsing


def _number(cell) -> float | None:
    """The plain number in a table cell: data-order when the page gives it, else the first number in the text."""
    raw = cell.get("data-order")
    text = raw if raw not in (None, "") else cell.get_text(" ", strip=True)
    m = re.search(r"-?\d[\d,]*\.?\d*|-?\.\d+", text or "")
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _count(cell) -> int | None:
    v = _number(cell)
    return int(round(v)) if v is not None and v >= 0 else None


def _link(cell, path: str) -> str:
    """The cell's link when it is an https page on IPO Platform under `path`; nothing else is ever passed on."""
    a = cell.find("a", href=True)
    if not a:
        return ""
    href = a["href"].strip()
    u = urlparse(href)
    return href if u.scheme == "https" and u.netloc in _HOSTS and u.path.startswith(path) else ""


def _table(html: str, headers: tuple[str, ...]):
    soup = BeautifulSoup(html or "", "html.parser")
    for t in soup.find_all("table"):
        first = t.find("tr")
        head = " ".join(c.get_text(" ", strip=True).lower() for c in first.find_all(["th", "td"])) if first else ""
        if all(h in head for h in headers):
            return t
    raise DirectoryError("the table was not found on the page")


def _columns(table, wanted: dict[str, str], required: set[str]) -> dict[str, int]:
    head = [c.get_text(" ", strip=True).lower() for c in table.find("tr").find_all(["th", "td"])]
    cols: dict[str, int] = {}
    for key, needle in wanted.items():
        for i, h in enumerate(head):
            if needle in h:
                cols[key] = i
                break
    missing = required - cols.keys()
    if missing:
        raise DirectoryError("the table has no " + ", ".join(sorted(missing)) + " column")
    return cols


def parse_merchant_bankers(html: str, segment: str) -> list[dict]:
    """[{n, u, i, r, a, g, x, c}]: name as published, IPO Platform page, IPOs, funds raised (Rs crore), average issue
    size (Rs crore), average listing gain (%), average subscription (times), city. Raises when the table is missing."""
    t = _table(html, ("merchant banker", "funds raised"))
    cols = _columns(t, {"i": "no of ipos", "r": "total funds raised", "a": "avg ipo size", "g": "avg listing gain",
                        "x": "avg subscription", "c": "location"}, {"i", "r"})
    rows: list[dict] = []
    for tr in t.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) <= max(cols.values()) or not cells[0].find("a", href=True):
            continue
        name = cells[0].get_text(" ", strip=True)
        ipos, raised = _count(cells[cols["i"]]), _number(cells[cols["r"]])
        if not name or ipos is None or ipos < 1 or raised is None or raised < 0:
            continue
        row = {"n": name, "u": _link(cells[0], "/merchant-banker/"), "i": ipos, "r": round(raised, 2)}
        for key in ("a", "g", "x"):
            v = _number(cells[cols[key]]) if key in cols else None
            row[key] = round(v, 2) if v is not None else None
        if row["a"] is not None and row["a"] < 0:
            row["a"] = None
        if row["x"] is not None and row["x"] < 0:
            row["x"] = None
        row["c"] = cells[cols["c"]].get_text(" ", strip=True) if "c" in cols else ""
        rows.append(row)
    return rows


def parse_anchor_investors(html: str) -> list[dict]:
    """[{n, u, t, s, m, v, cv}]: investor (or group), IPOs, SME IPOs, mainboard IPOs, amount invested and current value
    of those holdings (Rs crore). The return is not stored: the page works it out from the two crore figures."""
    t = _table(html, ("investor name", "amount invested"))
    cols = _columns(t, {"t": "total ipos", "s": "sme ipos", "m": "mainboard ipos", "v": "amount invested",
                        "cv": "current value"}, {"t", "v", "cv"})
    rows: list[dict] = []
    for tr in t.find_all("tr"):
        cells = tr.find_all("td")
        if len(cells) <= max(cols.values()):
            continue
        name = cells[0].get_text(" ", strip=True)
        total, invested, current = _count(cells[cols["t"]]), _number(cells[cols["v"]]), _number(cells[cols["cv"]])
        if not name or total is None or invested is None or current is None or invested < 0 or current < 0:
            continue
        sme = _count(cells[cols["s"]]) if "s" in cols else None
        main = _count(cells[cols["m"]]) if "m" in cols else None
        rows.append({"n": name, "u": _link(cells[0], "/investors/"), "t": total,
                     "s": sme if sme is not None else 0, "m": main if main is not None else 0,
                     "v": round(invested, 2), "cv": round(current, 2)})
    return rows


# ------------------------------------------------------------------------------------------------------ saved copy


def _read(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def raw(path: str) -> dict | None:
    """The saved tables as fetched (one row per published line, before firms are merged), or None."""
    return _read(path)


def _write(path: str, data: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def _due(now: datetime, saved: dict | None) -> bool:
    if not saved or not (saved.get("mb") or saved.get("ai")):
        return True
    try:
        updated = datetime.fromisoformat(saved["updated"])
    except (KeyError, ValueError, TypeError):
        return True
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=now.tzinfo)
    return (now - updated).total_seconds() >= REFRESH_HOURS * 3600


def _counts(data: dict | None) -> dict:
    d = data or {}
    return {"S": len(((d.get("mb") or {}).get("S") or {}).get("rows") or []),
            "M": len(((d.get("mb") or {}).get("M") or {}).get("rows") or []),
            "A": len((d.get("ai") or {}).get("rows") or [])}


def refresh(fetcher, path: str, now: datetime, force: bool = False) -> tuple[dict | None, dict]:
    """Fetch the three tables when the saved copy is older than REFRESH_HOURS and save what came back sound. Never raises."""
    saved = _read(path)
    if not force and not _due(now, saved):
        return saved, {"ok": True, "skipped": True, "rows": _counts(saved)}
    data = saved or {}
    mb = dict(data.get("mb") or {})
    ai = data.get("ai")
    notes: list[str] = []
    changed = False
    today = now.date().isoformat()

    def fetch(key: str, url: str, parse, floor: int):
        res = fetcher.get(key, url)
        if not res.ok:
            raise DirectoryError(res.error or "no answer")
        rows = parse(res.text)
        if len(rows) < floor:
            raise DirectoryError(f"only {len(rows)} rows, expected at least {floor}")
        return rows

    for seg, url in MB_PAGES.items():
        try:
            mb[seg] = {"asof": today, "rows": fetch(f"mb_{seg}", url, lambda h, s=seg: parse_merchant_bankers(h, s), MIN_ROWS[seg])}
            changed = True
        except Exception as e:  # noqa: BLE001 - one broken table must not stop the others, the filings or the page build
            notes.append(f"merchant bankers {seg}: {e if isinstance(e, DirectoryError) else type(e).__name__}")
    try:
        ai = {"asof": today, "rows": fetch("anchors", AI_PAGE, parse_anchor_investors, MIN_ROWS["A"])}
        changed = True
    except Exception as e:  # noqa: BLE001
        notes.append(f"anchor investors: {e if isinstance(e, DirectoryError) else type(e).__name__}")

    if changed:
        data = {"source": "IPO Platform", "unit": "Rs crore", "updated": now.isoformat(timespec="seconds"), "mb": mb, "ai": ai}
        _write(path, data)
    info = {"ok": not notes, "rows": _counts(data)}
    if notes:
        info["note"] = "kept previous data where needed: " + "; ".join(notes)
    return (data if (data.get("mb") or data.get("ai")) else None), info


# ------------------------------------------------------------------------------------------------- what the page gets


def _combine(a: dict, b: dict) -> dict:
    """Two published rows that clean to one firm in the same segment (a bank and its capital-markets arm, say): IPOs and
    funds add up exactly; averages are weighted by IPO count over the rows that publish them."""
    out = {"i": a["i"] + b["i"], "r": round(a["r"] + b["r"], 2)}
    out["a"] = round(out["r"] / out["i"], 2) if out["i"] else None
    for k in ("g", "x"):
        have = [(row[k], row["i"]) for row in (a, b) if row.get(k) is not None]
        out[k] = round(sum(v * w for v, w in have) / sum(w for _, w in have), 2) if have else None
    return out


def firm(raw_name: str) -> tuple[str, str]:
    """The clean display name and the join key of one merchant banker, exactly as the league table uses them."""
    name = bankers.canon(raw_name) or raw_name
    if name == name.lower():  # 'kunvarji finstock' arrives all lower case
        name = name.title()
    return name, re.sub(r"[^a-z0-9]+", "", name.lower())


def merge_merchant_bankers(data: dict) -> list[dict]:
    """One row per firm across both segments: {n, k, u, c, S, M}; S and M are {i, r, a, g, x} or None."""
    out: dict[str, dict] = {}
    for seg in ("S", "M"):
        for row in ((data.get("mb") or {}).get(seg) or {}).get("rows") or []:
            name, key = firm(row["n"])
            if not key:
                continue
            ent = out.setdefault(key, {"n": name, "k": key, "u": "", "c": "", "S": None, "M": None})
            stats = {k: row.get(k) for k in ("i", "r", "a", "g", "x")}
            ent[seg] = _combine(ent[seg], stats) if ent[seg] else stats
            ent["u"] = ent["u"] or row.get("u") or ""
            ent["c"] = ent["c"] or row.get("c") or ""
    return sorted(out.values(), key=lambda e: (-sum((e[s] or {}).get("i", 0) for s in ("S", "M")), e["n"]))


def load(path: str) -> dict | None:
    """The page's copy: {updated, mb: merged firms, ai: anchor investors, asof}, or None before the first good fetch."""
    data = _read(path)
    if not data:
        return None
    mb = merge_merchant_bankers(data)
    ai = (data.get("ai") or {}).get("rows") or []
    if not mb and not ai:
        return None
    asof = max([(data.get("ai") or {}).get("asof", "")] + [((data.get("mb") or {}).get(s) or {}).get("asof", "") for s in ("S", "M")])
    return {"updated": data.get("updated", ""), "asof": asof, "mb": mb, "ai": ai}
