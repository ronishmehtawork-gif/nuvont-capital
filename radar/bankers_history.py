"""The complete IPO track record of every merchant banker, built from the banker pages on IPO Platform.

Each page, https://www.ipoplatform.com/merchant-banker/<slug>/<id>, carries that banker's whole deal list as JSON in
the page itself (<script id="mbd-data">): company, segment, listing date, issue size in crores, issue and listing price,
subscription, sector and the price IPO Platform last saw. This module reads those pages politely, keeps one record per
unique IPO (a deal several bankers managed is stored once and points at all of them), and hands the dashboard two things:

  * a small summary per banker, laid over the league table rows (IPOs, funds in crores, average listing gain, win rate);
  * docs/bankers_history.json, the deal-level list the tear-sheet fetches only when a banker is opened.

Rules, shared with the rest of the radar:
  * Nothing is estimated. A listing gain is worked out from the two published prices (listing price over issue price).
    IPO Platform's own "listing gain" column is never used: on many older mainboard rows it holds the listing price instead
    of a percentage, which is how Axis Capital came to show +246% instead of +17.7%. A missing price, a CMP of 0 or a
    subscription of 0 means "not published" and stays empty.
  * Money stays in crores as published; prices are per share, in rupees.
  * A page is saved only if it checks out against its own header (deal count and funds raised). A page that fails, is
    refused, or changed shape leaves the saved copy of that banker exactly as it was.
  * Polite: one page every few seconds, a small number of pages per run, never a retry after 403 or 429, and a banker
    is fetched again only when the published list changed or its copy is a month old. This runs once a day after the
    market closes, never inside the market-hour jobs.
  * Precedence when the same IPO is known from several places: a hand-typed seed row, then NSE's official figures from the
    New Listings tracker and the NSE price file, then IPO Platform's published figures, then the first price a feed saw.
    Weaker data never replaces stronger data."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from statistics import fmean
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from . import bankers, diag, directories
from .http import Fetcher

IST = ZoneInfo("Asia/Kolkata")
SCHEMA = 1
STORE_PATH = "data/bankers_history.json"
PUBLIC_PATH = "docs/bankers_history.json"
MAX_PAGES_PER_RUN = 40      # at 3 s apart a run takes a couple of minutes
PAUSE_SECONDS = 3.0
REFETCH_DAYS = 30           # a quiet banker is read again after this long, to refresh the price IPO Platform last saw
CHECKPOINT_EVERY = 5        # pages between saves, so a cut-off run keeps what it finished
STOP_AFTER_FAILURES = 5     # failed pages in a row that end the run
# Positions in each deal of docs/bankers_history.json (the page maps them back to names).
FIELDS = ["id", "n", "sg", "ls", "o", "sz", "ip", "lp", "lps", "cp", "cps", "cpd", "sub", "sec", "fc", "desk", "bk"]
# Where a figure came from. 0 means none.
SRC = {"": 0, "nse": 1, "feed": 2, "seed": 3, "pub": 4}

_BANK_URL = re.compile(r"^https://(?:www\.)?ipoplatform\.com/merchant-banker/[A-Za-z0-9_.-]+/(\d+)/?$")
_IPO_URL = re.compile(r"^https://(?:www\.)?ipoplatform\.com/ipo/[A-Za-z0-9_.-]+/(\d+)/?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class HistoryError(Exception):
    pass


# ----------------------------------------------------------------------------------------------------------- parsing


def bank_id(url: str) -> str:
    m = _BANK_URL.match(url or "")
    return m.group(1) if m else ""


def ipo_id(url: str) -> str:
    m = _IPO_URL.match(url or "")
    return m.group(1) if m else ""


def _num(v) -> float | None:
    """A positive number, or None. 0, '0.00', blanks and junk all mean 'not published'."""
    try:
        x = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return x if x == x and 0 < x < 1e9 else None


def _text(v, cap: int) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", v if isinstance(v, str) else "")
    return re.sub(r"\s+", " ", s).strip()[:cap]


def _date(v) -> str:
    if isinstance(v, str) and _DATE.match(v.strip()):
        try:
            return date.fromisoformat(v.strip()).isoformat()
        except ValueError:
            return ""
    return ""


def _deal(seg: str, raw) -> tuple[str, dict] | None:
    """One row of the page as (IPO id, deal). Rows without a real IPO page address or a name are skipped."""
    if not isinstance(raw, dict):
        return None
    iid, name = ipo_id(raw.get("u")), _text(raw.get("n"), 120)
    if not iid or not name:
        return None
    deal = {"n": name, "sg": seg}
    for key, val in (("y", _date(raw.get("y"))), ("sz", _num(raw.get("sz"))), ("op", _num(raw.get("op"))),
                     ("lp", _num(raw.get("lp"))), ("cmp", _num(raw.get("cmp"))), ("sub", _num(raw.get("sub"))),
                     ("sec", _text(raw.get("sec"), 60)), ("ex", _text(raw.get("ex"), 20))):
        if val not in (None, ""):
            deal[key] = round(val, 4) if isinstance(val, float) else val
    fv1, fv2 = _num(raw.get("fv1")), _num(raw.get("fv2"))
    deal["fc"] = 1 if fv1 and fv2 and fv1 == fv2 else 0  # face value unchanged since the IPO
    return iid, deal


def parse_page(html: str) -> dict:
    """{deals: {ipo id: deal}, rows, skipped, count, funds}; count and funds are the page's own header figures (or None).
    Raises HistoryError when the page has no deal data."""
    soup = BeautifulSoup(html or "", "html.parser")
    tag = soup.find("script", id="mbd-data")
    if tag is None:
        raise HistoryError("no deal data on the page")
    try:
        data = json.loads(tag.get_text())
    except ValueError:
        raise HistoryError("deal data is not JSON") from None
    if not isinstance(data, dict):
        raise HistoryError("deal data has an unexpected shape")
    deals: dict[str, dict] = {}
    rows = skipped = 0
    for key, seg in (("sme", "S"), ("mainboard", "M")):
        part = data.get(key)
        if part is None:
            continue
        if not isinstance(part, list):
            raise HistoryError("deal data has an unexpected shape")
        for raw in part:
            rows += 1
            got = _deal(seg, raw)
            if not got or got[0] in deals:  # unusable row, or the same IPO listed twice on one page
                skipped += 1
                continue
            deals[got[0]] = got[1]
    count = funds = None
    for li in soup.select("ul.mbd-hero-meta li"):
        text = li.get_text(" ", strip=True)
        m = re.match(r"Total IPOs:\s*([\d,]+)", text)
        if m:
            count = int(m.group(1).replace(",", ""))
        m = re.match(r"Fund Raised:\s*([\d,]+(?:\.\d+)?)", text)
        if m:
            funds = float(m.group(1).replace(",", ""))
    return {"deals": deals, "rows": rows, "skipped": skipped, "count": count, "funds": funds}


def check(parsed: dict) -> str:
    """'' when the page agrees with its own header, else the reason it is not trusted. Nothing is saved on a reason."""
    count, funds, deals = parsed["count"], parsed["funds"], parsed["deals"]
    if parsed["skipped"]:
        return f"{parsed['skipped']} unusable rows"
    if count is None and funds is None:
        return "page header missing, so the deal list cannot be checked"
    if count is not None and len(deals) != count:
        return f"{len(deals)} deals but the page says {count}"
    if funds is not None:
        sizes = [d.get("sz") for d in deals.values()]
        total, slack = sum(s for s in sizes if s), max(1.0, funds * 1e-4)
        missing = sum(1 for s in sizes if not s)
        if (not missing and abs(total - funds) > slack) or (missing and total > funds + slack):
            return f"issue sizes add up to {total:.2f} Cr but the page says {funds:.2f} Cr"
    return ""


# ------------------------------------------------------------------------------------------------------------ the store


def empty() -> dict:
    return {"v": SCHEMA, "updated": "", "banks": {}, "deals": {}}


def load(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("banks"), dict) or not isinstance(data.get("deals"), dict):
        return None
    return data


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def dumps(store: dict) -> str:
    """One line per banker and per deal, so a day's change reads as a short diff."""
    banks = ",\n".join(f"{_j(k)}:{_j(v)}" for k, v in sorted(store["banks"].items(), key=lambda kv: int(kv[0])))
    deals = ",\n".join(f"{_j(k)}:{_j(v)}" for k, v in sorted(store["deals"].items(), key=lambda kv: int(kv[0])))
    return f'{{"v":{SCHEMA},"updated":{_j(store.get("updated", ""))},\n"banks":{{\n{banks}}},\n"deals":{{\n{deals}}}}}\n'


def _write(path: str, text: str) -> bool:
    """Write only when the bytes changed (a quiet run must not cause a commit). True when it wrote."""
    target = Path(path)
    try:
        if target.exists() and target.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    return True


def save(path: str, store: dict) -> bool:
    return _write(path, dumps(store))


def ingest(store: dict, bid: str, parsed: dict, fetched: str) -> None:
    """Make the banker's saved list match its page. A deal is replaced by the freshest page that carries it, keeps the
    other bankers that point at it, and disappears only when no banker's page lists it any more."""
    deals = store["deals"]
    seen = parsed["deals"]
    for iid, deal in seen.items():
        old = deals.get(iid)
        new = dict(deal)
        if "cmp" in new:
            new["cd"] = fetched
        new["bk"] = sorted(set((old or {}).get("bk", [])) | {bid}, key=int)
        deals[iid] = new
    for iid in [i for i, d in deals.items() if bid in d.get("bk", []) and i not in seen]:
        deals[iid]["bk"] = [b for b in deals[iid]["bk"] if b != bid]
        if not deals[iid]["bk"]:
            del deals[iid]
    b = store["banks"][bid]
    b.update({"fetched": fetched, "count": len(seen), "funds": parsed["funds"], "fail": 0, "err": "", "fexp": b.get("exp")})


# -------------------------------------------------------------------------------------------------- what to fetch next


def pages_from(raw: dict | None) -> dict[str, dict]:
    """Every banker page the two IPO Platform tables point at: {bank id: {n, u, k, cn, exp, expr}}. A firm that is in both
    tables is one page; exp and expr are the IPOs and funds (crores) the tables publish for it, SME and mainboard added."""
    out: dict[str, dict] = {}
    for seg in ("S", "M"):
        for row in (((raw or {}).get("mb") or {}).get(seg) or {}).get("rows") or []:
            bid = bank_id(row.get("u"))
            if not bid:
                continue
            name, key = directories.firm(row.get("n") or "")
            if not key:
                continue
            e = out.setdefault(bid, {"n": row["n"], "u": row["u"], "k": key, "cn": name, "exp": 0, "expr": 0.0})
            e["exp"] += int(row.get("i") or 0)
            e["expr"] = round(e["expr"] + float(row.get("r") or 0), 2)
    return out


def register(store: dict, pages: dict[str, dict]) -> None:
    """Every page the tables name gets an entry (unfetched until read), so the store always knows what is still missing."""
    for bid, p in pages.items():
        b = store["banks"].setdefault(bid, {"fetched": ""})
        b.update({"n": p["n"], "u": p["u"], "k": p["k"], "cn": p["cn"], "exp": p["exp"], "expr": p["expr"]})


def _priority(b: dict, today: date):
    """None when the banker needs nothing today, else a sort key: never fetched (largest first), then bankers whose
    published list changed, then the stalest copies."""
    if b.get("fail"):
        try:
            tried = date.fromisoformat(b.get("tried") or "")
        except ValueError:
            tried = None
        if tried and (today - tried).days < min(2 ** (int(b["fail"]) - 1), 14):
            return None  # a page that keeps failing is tried less and less often
    if not b.get("fetched"):
        return (0, -int(b.get("exp") or 0), b.get("k", ""))
    if b.get("exp") != b.get("fexp"):
        return (1, b["fetched"], b.get("k", ""))
    try:
        age = (today - date.fromisoformat(b["fetched"])).days
    except ValueError:
        return (1, "", b.get("k", ""))
    return (2, b["fetched"], b.get("k", "")) if age >= REFETCH_DAYS else None


def queue(store: dict, today: date) -> list[str]:
    todo = [(p, bid) for bid, b in store["banks"].items() if b.get("u") and (p := _priority(b, today)) is not None]
    return [bid for _, bid in sorted(todo)]


def refresh(fetcher, store_path: str, directories_path: str, now: datetime, limit: int = MAX_PAGES_PER_RUN,
            pause: float = PAUSE_SECONDS, sleep=time.sleep) -> dict:
    """Read up to `limit` banker pages, saving what checks out. Never raises."""
    info: dict = {"ok": True, "tried": 0, "saved": 0, "failed": 0, "blocked": False}
    try:
        pages = pages_from(directories.raw(directories_path))
        store = load(store_path) or empty()
        if not pages and not store["banks"]:
            return {**info, "ok": False, "note": "the merchant banker tables have not been fetched yet"}
        register(store, pages)
        today, stamp = now.date(), now.date().isoformat()
        todo = queue(store, today)
        info["queued"] = len(todo)
        notes: list[str] = []
        stop = ""
        streak = 0
        for n, bid in enumerate(todo[:limit]):
            if n:
                sleep(pause)
            b = store["banks"][bid]
            res = fetcher.get(f"banker_{bid}", b["u"])
            info["tried"] += 1
            if res.status in (403, 429):  # never push through a refusal: stop the whole run and say so
                info["blocked"] = True
                stop = f"IPO Platform answered {res.status}; stopped without retrying"
                break
            problem = "" if res.ok else (res.error or "no answer")
            parsed = None
            if not problem:
                try:
                    parsed = parse_page(res.text)
                    problem = check(parsed)
                except HistoryError as e:
                    problem = str(e)
                except Exception as e:  # noqa: BLE001 - one odd page must not stop the others
                    problem = type(e).__name__
            if problem:
                b["fail"], b["tried"], b["err"] = int(b.get("fail") or 0) + 1, stamp, problem[:120]
                info["failed"] += 1
                notes.append(f"{b.get('cn') or bid}: {problem}"[:160])
                streak += 1
                if streak >= STOP_AFTER_FAILURES:
                    stop = f"{STOP_AFTER_FAILURES} failures in a row; stopped"
                    break
            else:
                ingest(store, bid, parsed, stamp)
                info["saved"] += 1
                streak = 0
            if info["tried"] % CHECKPOINT_EVERY == 0:
                store["updated"] = now.isoformat(timespec="seconds")
                save(store_path, store)
        store["updated"] = now.isoformat(timespec="seconds") if info["tried"] else store.get("updated", "")
        save(store_path, store)
        banks = store["banks"]
        info.update({"banks": len(banks), "complete": sum(1 for b in banks.values() if b.get("fetched")),
                     "pending": len(queue(store, today)), "deals": len(store["deals"])})
        shown = ([stop] if stop else []) + notes[:3]
        if shown:
            info["note"] = "; ".join(shown) + (f" (+{len(notes) - 3} more)" if len(notes) > 3 else "")
        info["ok"] = not (notes or stop)
    except Exception as e:  # noqa: BLE001 - a history problem must never stop the radar
        print(f"banker history failed: {type(e).__name__}", file=sys.stderr)
        info.update({"ok": False, "note": type(e).__name__})
    return info


# ----------------------------------------------------------------------------------------- merging with the IPO Desk


def _days(a: str, b: str) -> int | None:
    """Days from a to b (both ISO dates), or None when either is not a date."""
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def _gap(r: dict, d: dict) -> int | None:
    """How far a Desk issue is from a history deal of the same name, or None when they cannot be the same IPO: the listing
    dates agree within a week, or (no listing date yet) the deal listed within a month of the issue opening."""
    if r.get("ls"):
        g = _days(d["ls"], r["ls"]) if d["ls"] else None
        return abs(g) if g is not None and abs(g) <= 7 else None
    g = _days(r["o"], d["ls"]) if r.get("o") and d["ls"] else None
    return 7 if g is not None and 0 <= g <= 30 else None


def _pick(*options):
    """The first (value, source) whose value is present."""
    for val, src in options:
        if val not in (None, ""):
            return val, src
    return None, ""


def merge(store: dict | None, record: dict | None) -> list[dict]:
    """Every IPO once: IPO Platform's history with the IPO Desk record laid over it by company name and listing date.

    A deal: {id, n, sg, ls, o, sz, ip, lp, lps, cp, cps, cpd, sub, sec, fc, desk, bk}. ls is the listing date, o the open
    date (Desk issues only), lps / cps say where the listing price / current price came from (a SRC key: nse, feed, seed,
    pub), fc is 1 when the face value is unchanged since the IPO, desk is 1 for an issue on the IPO Desk, bk the join keys
    of its lead managers. Issues still open or upcoming are included (they have no listing date yet)."""
    store = store or empty()
    key_of = lambda name: re.sub(r"[^a-z0-9]+", "", (name or "").lower())  # noqa: E731 - the league table's join key
    deals: list[dict] = []
    by_name: dict[str, list[dict]] = {}
    for iid, h in store["deals"].items():
        d = {"id": iid, "n": h["n"], "sg": h.get("sg", ""), "ls": h.get("y", ""), "o": "", "sz": h.get("sz"), "ip": h.get("op"),
             "lp": h.get("lp"), "lps": "pub" if h.get("lp") else "", "cp": h.get("cmp"), "cps": "pub" if h.get("cmp") else "",
             "cpd": h.get("cd", "") if h.get("cmp") else "", "sub": h.get("sub"), "sec": h.get("sec", ""), "fc": h.get("fc", 0),
             "desk": 0, "bk": sorted({store["banks"][b]["k"] for b in h.get("bk", []) if b in store["banks"]})}
        deals.append(d)
        by_name.setdefault(bankers._key(h["n"]), []).append(d)
    for r in (record or {}).get("ipos") or []:
        seeded = set(r.get("seeded") or [])
        near = None
        for d in by_name.get(bankers._key(r.get("n", "")), []):
            g = _gap(r, d)
            if g is not None and (near is None or g < near[0]):
                near = (g, d)
        rkeys = {key_of(n) for n in r.get("bk") or []}
        if near is None:
            d = {"id": "", "n": r["n"], "sg": r.get("sg", ""), "ls": r.get("ls", ""), "o": r.get("o", ""), "sz": r.get("sz"),
                 "ip": r.get("ip"), "lp": r.get("lp"), "lps": r.get("lps") or ("feed" if r.get("lp") else ""), "cp": r.get("cp"),
                 "cps": "nse" if r.get("cp") and r.get("cpd") else ("seed" if r.get("cp") else ""), "cpd": r.get("cpd", ""),
                 "sub": None, "sec": "", "fc": 0, "desk": 1, "bk": sorted(rkeys)}
            deals.append(d)
            continue
        d = near[1]
        d["desk"], d["o"] = 1, r.get("o", "")
        d["bk"] = sorted(set(d["bk"]) | rkeys)
        d["ls"] = _pick((r.get("ls") if "ls" in seeded else None, "seed"), (r.get("ls") if r.get("lps") == "nse" else None, "nse"),
                        (d["ls"], "pub"), (r.get("ls"), "feed"))[0] or ""
        d["sz"] = _pick((r.get("sz") if "sz" in seeded else None, "seed"), (d["sz"], "pub"), (r.get("sz"), "feed"))[0]
        d["ip"] = _pick((r.get("ip") if "ip" in seeded else None, "seed"), (d["ip"], "pub"), (r.get("ip"), "feed"))[0]
        d["lp"], d["lps"] = _pick((r.get("lp") if "lp" in seeded else None, "seed"), (r.get("lp") if r.get("lps") == "nse" else None, "nse"),
                                  (d["lp"], "pub"), (r.get("lp"), "feed"))
        ledger_close = r.get("cp") if r.get("cpd") and r["cpd"] >= (d["cpd"] or "") else None  # NSE's close, if it is the newer price
        d["cp"], d["cps"] = _pick((r.get("cp") if "cp" in seeded else None, "seed"), (ledger_close, "nse"), (d["cp"], "pub"),
                                  (r.get("cp"), "nse" if r.get("cpd") else "seed"))
        if d["cps"] == "nse":
            d["cpd"] = r.get("cpd", "")
        elif d["cps"] == "seed":
            d["cpd"] = ""
    deals.sort(key=lambda d: (d["ls"] or d["o"] or "9999", d["n"]), reverse=True)
    return deals


# ------------------------------------------------------------------------------------------- what the dashboard reads


def _segment(items: list[dict]) -> dict | None:
    if not items:
        return None
    sizes = [d["sz"] for d in items if d.get("sz")]
    gains = [(d["lp"] / d["ip"] - 1) * 100 for d in items if d.get("lp") and d.get("ip")]
    subs = [d["sub"] for d in items if d.get("sub")]
    funds = round(sum(sizes), 2)
    return {"i": len(items), "r": funds, "a": round(funds / len(items), 2),
            "g": round(fmean(gains), 2) if gains else None,
            "w": round(100 * sum(1 for g in gains if g > 0) / len(gains), 1) if gains else None, "gc": len(gains),
            "x": round(fmean(subs), 2) if subs else None, "xc": len(subs), "v": 1}


def aggregate(deals: list[dict], today: str) -> dict[str, dict]:
    """{banker key: {S, M}} counted over unique IPOs that have listed by `today`, never over co-managers' own copies."""
    acc: dict[str, dict[str, list]] = {}
    for d in deals:
        if not d["ls"] or d["ls"] > today or d["sg"] not in ("S", "M"):
            continue
        for k in d["bk"]:
            acc.setdefault(k, {"S": [], "M": []})[d["sg"]].append(d)
    return {k: {"S": _segment(v["S"]), "M": _segment(v["M"])} for k, v in acc.items()}


def complete_keys(store: dict | None) -> set[str]:
    """Banker keys whose every page (a bank and its capital-markets arm can be two) has been read and checked."""
    state: dict[str, bool] = {}
    for b in ((store or {}).get("banks") or {}).values():
        if b.get("k"):
            state[b["k"]] = state.get(b["k"], True) and bool(b.get("fetched"))
    return {k for k, ok in state.items() if ok}


def apply(directories_payload: dict | None, store: dict | None, deals: list[dict], today: str) -> dict | None:
    """The league table rows with figures worked out from the deals. A banker whose pages are all read gets exact IPO counts,
    funds (crores), average listing gain and win rate from unique IPOs. For anyone else the published average listing gain
    is dropped: it is wrong on many rows at the source, so a blank is better than a wrong number."""
    if not directories_payload or not directories_payload.get("mb"):
        return directories_payload
    agg = aggregate(deals, today) if store and store.get("deals") else {}
    done = complete_keys(store) if agg else set()
    rows = []
    for e in directories_payload["mb"]:
        e = dict(e)
        if e["k"] in done:
            got = agg.get(e["k"]) or {}
            e["S"], e["M"] = got.get("S"), got.get("M")
        else:
            for seg in ("S", "M"):
                if e.get(seg):
                    e[seg] = dict(e[seg], g=None)
        rows.append(e)
    return {**directories_payload, "mb": rows}


def summary(store: dict | None, today: str) -> dict | None:
    """What the page needs to know about the lazy file: whether it exists, how complete it is, and when it was read."""
    if not store or not store.get("deals"):
        return None
    banks = store["banks"].values()
    return {"asof": max((b.get("fetched") or "" for b in banks), default=""), "banks": sum(1 for b in banks if b.get("fetched")),
            "of": len(store["banks"]), "deals": len(store["deals"]), "file": "bankers_history.json"}


def bank_names(store: dict | None, record: dict | None) -> dict[str, str]:
    """{banker key: display name}: the league table's name where the tables know the firm, else the IPO Desk's clean name."""
    names: dict[str, str] = {}
    for r in (record or {}).get("ipos") or []:
        for n in r.get("bk") or []:
            names.setdefault(re.sub(r"[^a-z0-9]+", "", n.lower()), n)
    for b in ((store or {}).get("banks") or {}).values():
        if b.get("k"):
            names[b["k"]] = b.get("cn") or b["k"]
    return names


def public(store: dict | None, record: dict | None, deals: list[dict]) -> str:
    """docs/bankers_history.json: {v, asof, f: field names, b: banker names, bk: their keys, s: sectors, d: deals as lists in
    `f` order}. A deal's last field holds positions in b."""
    names = bank_names(store, record)
    order = sorted(names)
    pos = {k: i for i, k in enumerate(order)}
    sectors = sorted({d["sec"] for d in deals if d["sec"]})
    spos = {s: i for i, s in enumerate(sectors)}
    rows = []
    for d in deals:
        rows.append([int(d["id"]) if d["id"] else 0, d["n"], d["sg"], d["ls"], d["o"], d["sz"], d["ip"], d["lp"], SRC[d["lps"]],
                     d["cp"], SRC[d["cps"]], d["cpd"], d["sub"], spos[d["sec"]] if d["sec"] else -1, d["fc"], d["desk"],
                     [pos[k] for k in d["bk"]]])
    asof = max((b.get("fetched") or "" for b in ((store or {}).get("banks") or {}).values()), default="")
    return _j({"v": SCHEMA, "asof": asof, "f": FIELDS, "b": [names[k] for k in order], "bk": order, "s": sectors, "d": rows}) + "\n"


def write_public(path: str, store: dict | None, record: dict | None, deals: list[dict]) -> bool:
    """Write the lazy file when there is history to show and its bytes changed. True when it wrote."""
    if not store or not store.get("deals"):
        return False
    return _write(path, public(store, record, deals))


# ---------------------------------------------------------------------------------------------------------- the job


def main() -> None:
    """One polite batch of banker pages, saved to data/bankers_history.json. Only the page build publishes the lazy file and the
    summary the league table shows, so the two always come from the same moment and can never disagree."""
    now = datetime.now(IST)
    limit = max(1, min(80, int(os.getenv("RADAR_HISTORY_PAGES") or MAX_PAGES_PER_RUN)))
    info = refresh(Fetcher(), os.getenv("RADAR_HISTORY", STORE_PATH), os.getenv("RADAR_DIRECTORIES", "data/directories.json"), now, limit,
                   pause=float(os.getenv("RADAR_HISTORY_PAUSE") or PAUSE_SECONDS))
    diag.record("bankers_history", info)
    print("bankers history:", info)
    if info.get("tried") and not info.get("saved"):
        sys.exit(1)  # every page this run failed: make the run visible in red


if __name__ == "__main__":
    main()
