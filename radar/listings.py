"""New Listings (5-Session Debut Tracker): follows each newly listed IPO through its first 5 trading sessions.

Sources
  * Candidates: data/bankers_record.json + data/ipos.json (listing date within the last 14 calendar days).
  * Ticker resolution: manual overrides (data/listings_overrides.json), NSE's symbol master files (cached per segment
    for the day) matched by name and listing date, then a Yahoo search for BSE-only SMEs.
  * Prices while a session is open: Yahoo Finance, daily bars plus the 15-minute path.
  * Prices once a session has closed: NSE's own bhavcopy (radar/bhav.py), which replaces the feed figures with the
    official open, high, low, close, volume and traded value.

How a debut is kept whole
  * Sessions and 15-minute points are MERGED across runs, never rebuilt from the latest feed alone. Yahoo's daily
    series drops a new listing's first session and its 15-minute window rolls forward, so a rebuild loses Day 1.
  * A session's source is kept ("nse" official, "yh" Yahoo daily, "agg" built from 15-minute bars); a lower source
    never overwrites a higher one, and an official session is never touched again.
  * Day numbers count trading days from the listing date. When Day 1 was not captured the card says so and nothing is
    anchored on a later day's open.

Never invents or estimates a price. A figure that cannot be sourced stays empty. Keeps the last good data when a feed
fails."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from . import bhav

IST = timezone(timedelta(hours=5, minutes=30))

NSE_MAIN_CSV = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
# The /content/equities/ copy of the SME file is now a stub of a few rows; the emerge copy is the full list.
NSE_SME_CSVS = (
    "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
    "https://archives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
    "https://nsearchives.nseindia.com/content/equities/SME_EQUITY_L.csv",
)
MIN_MAIN_ROWS = 500   # a master with fewer rows is a stub, not the list
MIN_SME_ROWS = 50
YAHOO_SEARCH = "https://query1.finance.yahoo.com/v1/finance/search?q={q}&quotesCount=6&newsCount=0"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1mo&interval=1d"
YAHOO_INTRADAY = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=5d&interval=15m"

LOOKBACK_DAYS = 14
MAX_SESSIONS = 5
OFFICIAL_AFTER = dtime(17, 0)  # NSE publishes the day's bhavcopy in the evening
HOLIDAY_AFTER_MISSES = 3       # a past weekday whose official file is missing this often is treated as a holiday
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SRC_RANK = {"agg": 1, "yh": 2, "nse": 3}


def _plain(name: str) -> str:
    """Lower-case name without a trailing 'IPO' (one feed calls a company 'Hotel Polo Towers IPO', another 'Hotel Polo Towers')."""
    return re.sub(r"\s+ipo\s*$", "", (name or "").lower().strip())


def _key(name: str) -> str:
    s = re.sub(r"\b(limited|ltd|pvt|private|india|industries)\b", "", _plain(name))
    return re.sub(r"[^a-z0-9]+", "", s)


def _strict_key(name: str) -> str:
    s = re.sub(r"\b(limited|ltd|pvt|private)\b", "", _plain(name))
    return re.sub(r"[^a-z0-9]+", "", s)


_FILLER = {"limited", "ltd", "pvt", "private", "the", "ipo", "india", "industries", "industry", "ind", "co", "company", "corp", "corporation"}


def _name_tokens(name: str) -> list[str]:
    return [t for t in re.sub(r"[^a-z0-9]+", " ", _plain(name)).split() if t not in _FILLER]


def _names_match(a: str, b: str) -> bool:
    """Two company names that are the same company. Whole words only: the words of one are the words of the other, or its
    opening words (six letters or more), so 'EMS Limited' is never found inside 'Ecofuel Systems' nor 'ITI' inside
    'Govindah Nutrition'. Spacing is ignored ('Eco Fuel' = 'Ecofuel')."""
    if _strict_key(a) and _strict_key(a) == _strict_key(b):
        return True
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return False
    if "".join(ta) == "".join(tb):
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return long_[:len(short)] == short and len("".join(short)) >= 6


def _read_json(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: str, data: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------------------------- NSE symbol masters


def _listing_iso(raw: str) -> str:
    for fmt in ("%d-%b-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def _parse_nse_csv(text: str, segment: str) -> list[dict]:
    """Rows {s symbol, n name, sg segment, ls ISO listing date, se series}. Header names differ between the main and the
    SME files (spaces vs underscores, trailing commas), so they are normalised before use."""
    reader = csv.DictReader(io.StringIO((text or "").lstrip("﻿")))
    rows = []
    for raw in reader:
        r = {(k or "").strip().upper().replace("_", " "): (v or "").strip() for k, v in raw.items() if k}
        sym = r.get("SYMBOL", "").upper()
        name = r.get("NAME OF COMPANY", "")
        if not sym or not name or not re.fullmatch(r"[A-Z0-9&\-]{1,20}", sym):
            continue
        rows.append({"s": sym, "n": name, "sg": segment, "ls": _listing_iso(r.get("DATE OF LISTING", "")),
                     "se": r.get("SERIES", "").upper()})
    return rows


def _load_nse_master(fetcher, cache_path: str, today_iso: str, force: bool = False, stamp: str = "") -> list[dict]:
    """Main and SME symbol lists, each cached on its own for the day. A list that comes back as a stub is not cached and
    does not replace the last good one, so one bad file never empties the other segment. `force` reads them again even
    when today's copy is cached (a company that listed this morning is in NSE's file only once the file is republished)."""
    cache = _read_json(cache_path) or {}
    seg_cache = dict(cache.get("seg")) if isinstance(cache.get("seg"), dict) else {}
    if not seg_cache and isinstance(cache.get("rows"), list):  # older flat cache: keep it as a stale fallback
        for r in cache["rows"]:
            seg_cache.setdefault(r.get("sg") or "M", {"fetched": cache.get("fetched", ""), "rows": []})["rows"].append(r)
    changed = False
    for seg, urls, floor in (("M", (NSE_MAIN_CSV,), MIN_MAIN_ROWS), ("S", NSE_SME_CSVS, MIN_SME_ROWS)):
        cur = seg_cache.get(seg) or {}
        if not force and cur.get("fetched") == today_iso and len(cur.get("rows") or []) >= floor:
            continue
        for url in urls:
            res = fetcher.get(f"nse_master_{seg}", url)
            if not res.ok:
                continue
            rows = _parse_nse_csv(res.text, seg)
            if len(rows) >= floor:
                seg_cache[seg] = {"fetched": today_iso, "rows": rows, "at": stamp}
                changed = True
                break
    if changed:
        _write_json(cache_path, {"fetched": today_iso, "seg": seg_cache})
    return [r for seg in ("M", "S") for r in (seg_cache.get(seg) or {}).get("rows", [])]


MASTER_RECHECK_MINUTES = 90   # an unmatched debut makes the symbol lists be read again, at most this often


def _master_is_old(cache_path: str, now: datetime) -> bool:
    cache = _read_json(cache_path) or {}
    stamps = [(v or {}).get("at") for v in (cache.get("seg") or {}).values() if isinstance(v, dict)]
    try:
        newest = max(datetime.fromisoformat(x) for x in stamps if x)
    except ValueError:
        return True
    return (now - newest) >= timedelta(minutes=MASTER_RECHECK_MINUTES)


def _older_than_debut(nsym: str, ls_iso: str, nse_rows: list[dict]) -> bool:
    """True when NSE's own list gives this symbol a listing date far from the IPO's: a stock that has traded for years."""
    for row in nse_rows:
        if row["s"] == nsym and row.get("ls"):
            gap = _days_apart(row["ls"], ls_iso)
            return gap is not None and gap > DEBUT_WINDOW_DAYS
    return False


# --------------------------------------------------------------------------------------------------- Yahoo feeds


def _pos(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and v == v and v > 0 else None


def _parse_bars(text: str) -> list[dict]:
    """One dict per feed bar: ts (epoch), dt (IST), o h l c, v. Bars without a usable close are dropped."""
    result = json.loads(text)["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    q = result["indicators"]["quote"][0]
    n = len(stamps)
    cols = [q.get(k) or [None] * n for k in ("open", "high", "low", "close", "volume")]
    bars = []
    for st, o, h, l, c, v in zip(stamps, *cols):
        c = _pos(c)
        if c is None:
            continue
        o = _pos(o) or c
        h = _pos(h) or max(o, c)
        l = _pos(l) or min(o, c)
        vol = int(v) if isinstance(v, (int, float)) and v == v and v > 0 else 0
        bars.append({"ts": int(st), "dt": datetime.fromtimestamp(st, IST), "o": o, "h": h, "l": l, "c": c, "v": vol})
    return bars


def _aggregate(bars: list[dict]) -> dict[date, dict]:
    """Collapse bars into one OHLCV per IST date. `val` is the sum of bar close x bar volume, in rupees."""
    by: dict[date, dict] = {}
    for b in sorted(bars, key=lambda x: x["ts"]):
        d = b["dt"].date()
        cur = by.get(d)
        if cur is None:
            by[d] = {"d": d, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": b["v"], "val": b["c"] * b["v"]}
        else:
            cur["h"] = max(cur["h"], b["h"])
            cur["l"] = min(cur["l"], b["l"])
            cur["c"] = b["c"]
            cur["v"] += b["v"]
            cur["val"] += b["c"] * b["v"]
    return by


def _parse_ohlcv(text: str) -> list[dict]:
    by = _aggregate(_parse_bars(text))
    return [by[d] for d in sorted(by)]


def _traded_long_before(text: str, ls_date: date) -> bool:
    """True when the chart says the symbol's first trade was more than a few days before the listing date, so it is an old
    stock and cannot be this debut. Says False when the feed does not tell."""
    try:
        first = json.loads(text)["chart"]["result"][0]["meta"].get("firstTradeDate")
        return isinstance(first, (int, float)) and first > 0 and (ls_date - datetime.fromtimestamp(first, IST).date()).days > DEBUT_WINDOW_DAYS
    except (ValueError, KeyError, IndexError, TypeError):
        return False


def _fetch_symbol(fetcher, symbol: str, ls_date: date, issue_price: float | None, strict: bool = True):
    """(daily by date, 15-minute bars) for one Yahoo symbol, or None when it is not this company's debut. A symbol
    already tracked, or named in the overrides, skips the 'starts near the listing date' test because its window may
    have rolled past the first sessions."""
    enc = quote(symbol, safe="")
    daily: dict[date, dict] = {}
    m15: list[dict] = []
    res = fetcher.get("listing_chart", YAHOO_CHART.format(symbol=enc))
    res_chart_text = res.text if res.ok else ""
    if res.ok:
        try:
            daily = _aggregate(_parse_bars(res.text))
        except (ValueError, KeyError, IndexError, TypeError):
            daily = {}
    res = fetcher.get("listing_intraday", YAHOO_INTRADAY.format(symbol=enc))
    if res.ok:
        try:
            m15 = _parse_bars(res.text)
        except (ValueError, KeyError, IndexError, TypeError):
            m15 = []
    if _traded_long_before(res_chart_text, ls_date):
        return None
    daily = {d: v for d, v in daily.items() if d >= ls_date}
    m15 = [b for b in m15 if b["dt"].date() >= ls_date]
    days = sorted(set(daily) | {b["dt"].date() for b in m15})
    if not days:
        return None
    first = days[0]
    if strict and (first - ls_date).days > 4:
        return None
    ref = (daily.get(first) or {}).get("o") or next((b["o"] for b in m15 if b["dt"].date() == first), None)
    if issue_price and ref and not (0.2 <= ref / issue_price <= 5.0):
        return None
    return daily, m15


PRICE_TOLERANCE = 0.12   # the first official session's previous close is the issue price; a gap wider than this is another company


def _debut_consistent(sess: list[dict], ip) -> bool:
    """False when the first official session's previous close is nowhere near the issue price, the sign of a wrong ticker.
    True when it matches or cannot be told yet (no official session, no issue price)."""
    if not ip:
        return True
    for s in sess or []:
        pc = s.get("pc")
        if s.get("src") == "nse" and isinstance(pc, (int, float)) and pc > 0:
            return abs(pc - ip) / ip <= PRICE_TOLERANCE
    return True


def _fresh_from_feed(daily: dict[date, dict], m15: list[dict]) -> tuple[list[dict], list[list]]:
    """Sessions and 15-minute points from one Yahoo response. A date with a daily bar is 'yh'; a date known only from the
    15-minute bars is rebuilt from them ('agg'). Traded value is only ever summed from real 15-minute bars (bar close x
    bar volume) and is flagged `te` (estimate) until NSE's official figure replaces it."""
    agg = _aggregate(m15)
    sess = []
    for d in sorted(set(daily) | set(agg)):
        base, src = (daily[d], "yh") if d in daily else (agg[d], "agg")
        s = {"d": d.isoformat(), "o": round(base["o"], 2), "h": round(base["h"], 2), "l": round(base["l"], 2),
             "c": round(base["c"], 2), "v": int(base["v"]), "src": src}
        if d in agg and agg[d]["val"] > 0:
            s["t"], s["te"] = round(agg[d]["val"] / 1e7, 2), True
        sess.append(s)
    pts = []
    for b in m15:
        dt = b["dt"]
        pts.append([f"{dt.day} {MON[dt.month - 1]}, {dt.strftime('%H:%M')}", round(b["c"], 2), b["v"], b["ts"]])
    return sess, pts


# ------------------------------------------------------------------------------------------------ symbol matching


DEBUT_WINDOW_DAYS = 7   # a debut's row in the NSE master carries a listing date within days of the IPO's own


def _days_apart(a: str, b: str) -> int | None:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except (TypeError, ValueError):
        return None


def _match_rows(name: str, ls_iso: str, nse_rows: list[dict], skip: set[str] | None = None) -> list[dict]:
    """NSE master rows that are this company and were listed around its listing date, the row listed on that very date first.
    A company of the same or a similar name that has traded for years is not the debut. Rights-entitlement and similar
    ancillary lines (IEML-RE1, ...) are never the equity. `skip` holds symbols already shown to be the wrong company."""
    hits = []
    for row in nse_rows:
        if re.search(r"-(RE|PP|W)\d*$", row["s"]) or (skip and row["s"] in skip):
            continue
        if not _names_match(name, row["n"]):
            continue
        gap = _days_apart(row.get("ls") or "", ls_iso)
        if row.get("ls") and gap is not None and gap > DEBUT_WINDOW_DAYS:
            continue
        hits.append((gap if gap is not None else DEBUT_WINDOW_DAYS + 1, row))
    hits.sort(key=lambda t: t[0])
    return [r for _, r in hits]


def _yahoo_symbols(rows: list[dict], seg: str, name: str, fetcher) -> list[str]:
    out: list[str] = []
    for row in rows:
        sym = row["s"]
        cands = (f"{sym}-SM.NS", f"{sym}.NS", f"{sym}-ST.NS") if (row["sg"] == "S" or seg == "S") else (f"{sym}.NS",)
        for cand in cands:
            if cand not in out:
                out.append(cand)
    if not out:
        res = fetcher.get("listing_search", YAHOO_SEARCH.format(q=quote(name)))
        if res.ok:
            try:
                quotes = json.loads(res.text).get("quotes") or []
            except ValueError:
                quotes = []
            for q in quotes:
                sym = (q.get("symbol") or "").upper()
                called = q.get("longname") or q.get("shortname") or ""
                if sym.endswith((".NS", ".BO")) and sym not in out and _names_match(name, called):   # a search hit for another company is no hit
                    out.append(sym)
    return out[:5]


def _nse_symbol(yahoo_symbol: str) -> str:
    """NSE's own symbol from a Yahoo one (WATRANA-SM.NS -> WATRANA); empty for a BSE-only line, which has no NSE file."""
    s = (yahoo_symbol or "").upper()
    if not s.endswith(".NS"):
        return ""
    return re.sub(r"-(SM|ST|BE|BZ|SZ)$", "", s[:-3])


# ---------------------------------------------------------------------------------------------------- merging


def _label_ts(label: str, ls_date: date) -> int:
    """Epoch for an older 15-minute label ('27 Nov, 09:15') that was stored without one."""
    m = re.fullmatch(r"(\d{1,2}) ([A-Za-z]{3}), (\d{2}):(\d{2})", label or "")
    if not m or m.group(2) not in MON:
        return 0
    month = MON.index(m.group(2)) + 1
    year = ls_date.year + (1 if month < ls_date.month else 0)
    try:
        return int(datetime(year, month, int(m.group(1)), int(m.group(3)), int(m.group(4)), tzinfo=IST).timestamp())
    except ValueError:
        return 0


def _merge_pts(prev_pts: list, fresh_pts: list, ls_date: date) -> list[list]:
    """Union of stored and fresh 15-minute points keyed by their label (one bar per label inside the window); a fresh
    bar replaces the stored one, so the still-forming bar updates. Sorted by time."""
    by: dict[str, list] = {}
    for p in prev_pts or []:
        if not isinstance(p, list) or len(p) < 3:
            continue
        ts = p[3] if len(p) > 3 and isinstance(p[3], (int, float)) else _label_ts(p[0], ls_date)
        if ts:
            by[p[0]] = [p[0], p[1], p[2], int(ts)]
    for p in fresh_pts:
        by[p[0]] = p
    return sorted(by.values(), key=lambda p: p[3])


def _merge_sessions(prev: list[dict], fresh: list[dict], today_iso: str) -> dict[str, dict]:
    """Stored sessions plus fresh ones, by date. Official beats feed; among feeds a higher source beats a lower one; the
    session being traded today is always taken from the newest feed because it is still moving."""
    by = {s["d"]: dict(s) for s in prev or [] if s.get("d")}
    for s in fresh:
        cur = by.get(s["d"])
        if cur is None:
            by[s["d"]] = dict(s)
        elif cur.get("src") == "nse":
            continue
        elif s.get("src") == "nse" or s["d"] == today_iso:
            by[s["d"]] = dict(s)
        elif SRC_RANK.get(s.get("src"), 0) >= SRC_RANK.get(cur.get("src", "yh"), 2):
            by[s["d"]] = dict(s)
    return by


def _weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def _holidays(of_miss: dict, today: date) -> set[str]:
    return {d for d, n in (of_miss or {}).items() if n >= HOLIDAY_AFTER_MISSES and d < today.isoformat()}


def _overlay_official(by: dict[str, dict], nsym: str, ls_date: date, ip, now: datetime, of_miss: dict, day_rows) -> None:
    """Replace feed sessions with NSE's official ones wherever the file is published. Past weekdays are always tried
    (backfilling a Day 1 the feeds lost); today only after the evening publication. A weekday whose file stays missing
    is counted, and after a few misses is treated as an exchange holiday."""
    if not nsym:
        return
    ist = now.astimezone(IST)
    today = ist.date()
    have = sum(1 for s in by.values() if s.get("src") == "nse")
    for d in _weekdays(ls_date, min(today, ls_date + timedelta(days=14))):
        if have >= MAX_SESSIONS:
            break
        iso = d.isoformat()
        if (by.get(iso) or {}).get("src") == "nse":
            continue
        if d == today and ist.time() < OFFICIAL_AFTER:
            continue
        if d < today and of_miss.get(iso, 0) >= HOLIDAY_AFTER_MISSES:
            continue
        rows = day_rows(d)
        if rows is None:
            of_miss[iso] = of_miss.get(iso, 0) + 1
            continue
        rec = rows.get(nsym)
        if not rec:
            continue
        if d == ls_date and ip and not (0.2 <= rec["o"] / ip <= 5.0):
            continue  # same symbol, different security: not this debut
        s = {"d": iso, "o": round(rec["o"], 2), "h": round(rec["h"], 2), "l": round(rec["l"], 2),
             "c": round(rec["c"], 2), "v": int(rec["v"]), "src": "nse"}
        if rec.get("t") is not None:
            s["t"] = rec["t"]
        if rec.get("pc"):
            s["pc"] = round(rec["pc"], 2)
        by[iso] = s
        have += 1


def _weekday_number(ls_date: date, d: date, holidays: set[str]) -> int:
    return sum(1 for x in _weekdays(ls_date, d) if x.isoformat() not in holidays)


def _finalize(by: dict[str, dict], ls_date: date, holidays: set[str]) -> tuple[list[dict], bool]:
    """Ordered sessions numbered by trading day from the listing date, kept to the first MAX_SESSIONS. Returns
    (sessions, Day 1 captured)."""
    sess = [by[d] for d in sorted(by) if d >= ls_date.isoformat() and date.fromisoformat(d).weekday() < 5]
    for s in sess:
        s["n"] = _weekday_number(ls_date, date.fromisoformat(s["d"]), holidays)
    sess = [s for s in sess if s["n"] <= MAX_SESSIONS]
    d1 = bool(sess) and sess[0]["d"] == ls_date.isoformat()
    for i, s in enumerate(sess):
        ref = s["o"] if i == 0 else sess[i - 1]["c"]
        s["chg"] = round((s["c"] / ref - 1.0) * 100, 2) if ref > 0 else 0.0
        s.setdefault("src", "yh")
    return sess, d1


# ------------------------------------------------------------------------------------------------- derived figures


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _circuit_flag(sess: list[dict], ip, band) -> str:
    """Upper or lower circuit when the latest session sits on the exchange's price-band limit. The band comes from NSE's
    own list; with no band known nothing is flagged."""
    if not sess or not band:
        return ""
    last = sess[-1]
    prev = last.get("pc") or (sess[-2]["c"] if len(sess) > 1 else None) or ip
    if not prev or prev <= 0:
        return ""
    ub, lb = _tick(prev * (1 + band / 100.0)), _tick(prev * (1 - band / 100.0))
    c, h, l = last["c"], last["h"], last["l"]
    if abs(c - ub) < 0.03 and h <= ub + 0.03:
        return "upper_lock"
    if abs(c - lb) < 0.03 and l >= lb - 0.03:
        return "lower_lock"
    return ""


def _trend_label(pts: list[list], sess: list[dict]) -> str:
    """Short directional read from the latest ~1 hour of 15-min bars (or the session change as a fallback)."""
    if len(pts) >= 2:
        ref = pts[max(0, len(pts) - 5)][1]
        cur = pts[-1][1]
        if ref > 0:
            pct = (cur / ref - 1.0) * 100
            if pct >= 0.4:
                return "Heading up"
            if pct <= -0.4:
                return "Heading down"
            return "Consolidating"
    if sess:
        chg = sess[-1]["chg"]
        return "Heading up" if chg >= 0.4 else "Heading down" if chg <= -0.4 else "Consolidating"
    return ""


def _status(ist: datetime, ls_iso: str, sess: list[dict]) -> str:
    today = ist.date()
    if not sess:
        if ls_iso == today.isoformat() and dtime(9, 0) <= ist.time() < dtime(10, 0):
            return "preopen"
        return "awaiting"
    latest = sess[-1]
    start = dtime(10, 0) if latest["n"] == 1 and ls_iso == today.isoformat() else dtime(9, 15)
    live = ist.weekday() < 5 and start <= ist.time() < dtime(15, 45) and latest["d"] == today.isoformat()
    if latest["n"] >= MAX_SESSIONS and not live:
        return "completed"
    return "live" if live else "active"


def _date_of(ts) -> str:
    return datetime.fromtimestamp(ts, IST).date().isoformat()


def _build_entry(base: dict, symbol: str, nsym: str, sess: list[dict], pts: list[list], d1: bool, band, now: datetime) -> dict:
    ist = now.astimezone(IST)
    ls_iso = base["ls"]
    ip, sz = base.get("ip"), base.get("sz")
    gmp, gmp_pct = base.get("gmp"), base.get("gmp_pct")
    if gmp_pct is None and gmp is not None and ip:
        gmp_pct = round(gmp / ip * 100, 2)

    out = {
        "n": base["n"], "sg": base.get("sg") or "M", "x": base.get("x") or "",
        "sc": base.get("sc") or "", "bk": base.get("bk") or [], "ls": ls_iso,
        "sym": symbol, "nsym": nsym, "ip": ip, "sz": sz, "gmp": gmp, "gmp_pct": gmp_pct,
        "day": 0, "status": _status(ist, ls_iso, sess), "sess": [], "pts": [], "trend": "", "d1": False,
    }
    if not sess:
        return out

    allowed = {s["d"] for s in sess}
    pts = [p for p in pts if _date_of(p[3]) in allowed]
    last = sess[-1]
    day_pts = [p for p in pts if _date_of(p[3]) == last["d"]]
    official = last.get("src") == "nse"
    ltp = last["c"] if (official or not day_pts) else day_pts[-1][1]
    lo_open = sess[0]["o"] if d1 else (base.get("lp") or None)  # the listing price is Day 1's open, nothing later
    hi5, lo5 = max(s["h"] for s in sess), min(s["l"] for s in sess)
    rpos = round((ltp - lo5) / (hi5 - lo5) * 100, 1) if hi5 > lo5 else 50.0

    traded = [s["t"] for s in sess if s.get("t") is not None]
    cum_turn = round(sum(traded), 2) if traded else None
    cum_vol = sum(s["v"] for s in sess if s.get("v"))
    issue_shares = sz * 1e7 / ip if (sz and ip and sz > 0 and ip > 0) else None
    churn = round(cum_vol / issue_shares * 100, 1) if (issue_shares and cum_vol) else None
    v1 = sess[0]["v"] if d1 else 0
    vol_vs_d1 = round(last["v"] / v1 * 100, 1) if (d1 and len(sess) > 1 and v1 > 0) else None

    lg_rs = round(lo_open - ip, 2) if (ip and lo_open) else None
    lg_pct = round((lo_open / ip - 1.0) * 100, 2) if (ip and lo_open) else None
    tg_pct = round((ltp / ip - 1.0) * 100, 2) if ip else None
    o2c_pct = round((ltp / lo_open - 1.0) * 100, 2) if lo_open else None
    # a premium of exactly zero is "no quote" as often as "flat", so the listing is not measured against it
    gmp_diff = round(lg_pct - gmp_pct, 2) if (lg_pct is not None and gmp_pct) else None

    verdict = ""
    if ip and lo_open:
        if ltp >= lo_open and ltp >= ip:
            verdict = "Holding above open"
        elif ltp < lo_open and ltp >= ip:
            verdict = "Fading from pop"
        elif ltp >= lo_open and ltp < ip:
            verdict = "Recovering below issue"
        else:
            verdict = "Broken issue price"

    out.update({
        "day": last["n"], "d1": d1, "off": official, "lo": lo_open, "ltp": ltp,
        "lg_rs": lg_rs, "lg_pct": lg_pct, "tg_pct": tg_pct, "o2c_pct": o2c_pct,
        "gmp_diff": gmp_diff, "verdict": verdict,
        "hi5": hi5, "lo5": lo5, "rpos": rpos, "circ": _circuit_flag(sess, ip, band),
        "turn_cr": cum_turn, "turn_off": all(s.get("src") == "nse" and s.get("t") is not None for s in sess),
        "churn": churn, "vol_d1": vol_vs_d1,
        "sess": sess, "pts": pts, "trend": _trend_label(pts, sess),
    })
    return out


# ------------------------------------------------------------------------------------------------------ refresh


def _candidates(ledger_path: str, ipos: dict | None, companies: list[dict] | None, today: date) -> dict[str, dict]:
    today_iso = today.isoformat()
    cutoff_iso = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    comp_by = {_strict_key(c["n"]): c for c in (companies or []) if c.get("n")}
    cands: dict[str, dict] = {}
    for row in (_read_json(ledger_path) or {}).get("ipos") or []:
        ls = row.get("ls") or ""
        if ls and cutoff_iso <= ls <= today_iso:
            cands[_strict_key(row["n"])] = {
                "n": row["n"], "sg": row.get("sg") or "M", "bk": row.get("bk") or [],
                "sz": row.get("sz"), "ip": row.get("ip"), "ls": ls,
                "gmp": row.get("gmp"), "gmp_pct": row.get("gmp_pct"), "x": "", "sc": "",
                "lp": row.get("lp") if row.get("lps") == "nse" else None,  # only an official Day-1 open is trusted
            }
    for row in (ipos or {}).get("items") or []:
        ls = row.get("ls") or ""
        if ls and cutoff_iso <= ls <= today_iso:
            cur = cands.setdefault(_strict_key(row["n"]), {"n": row["n"], "sg": row.get("sg") or "M", "bk": [], "ls": ls})
            for src, dst in (("sz", "sz"), ("hi", "ip"), ("gmp", "gmp"), ("pct", "gmp_pct"), ("sc", "sc")):
                if row.get(src) is not None and cur.get(dst) in (None, ""):
                    cur[dst] = row[src]
            if row.get("bk") and not cur.get("bk"):
                cur["bk"] = list(row["bk"])
            cur["x"] = row.get("x") or row.get("ex") or cur.get("x") or ""
    for k, cur in cands.items():
        co = comp_by.get(k)
        if co:
            if not cur.get("sc") and co.get("sec"):
                cur["sc"] = co["sec"]
            if not cur.get("x") and co.get("x"):
                cur["x"] = co["x"]
    return cands


def refresh(fetcher, path: str, now: datetime, ledger_path: str = "data/bankers_record.json",
            ipos: dict | None = None, companies: list[dict] | None = None,
            overrides_path: str = "data/listings_overrides.json",
            symbols_path: str = "data/nse_symbols.json") -> tuple[dict | None, dict]:
    """Build or refresh 5-session debut tracking for newly listed IPOs. Never raises."""
    ist = now.astimezone(IST)
    today = ist.date()
    today_iso = today.isoformat()
    previous = load(path)
    prev_by = {_strict_key(i["n"]): i for i in (previous or {}).get("items", []) if i.get("n")}
    overrides = _read_json(overrides_path) or {}
    cands = _candidates(ledger_path, ipos, companies, today)

    if not cands:
        payload = {"updated": ist.isoformat(timespec="seconds"), "items": []}
        _write_json(path, payload)
        return payload, {"ok": True, "tracked": 0, "priced": 0, "note": "no debuts in window"}

    bhav_cache: dict[date, dict | None] = {}
    bands_cache: dict[date, dict | None] = {}

    def day_rows(d: date):
        if d not in bhav_cache:
            bhav_cache[d] = bhav.fetch_day(fetcher, d)
        return bhav_cache[d]

    def day_bands(d: date):
        if d not in bands_cache:
            bands_cache[d] = bhav.fetch_bands(fetcher, d)
        return bands_cache[d]

    try:
        nse_rows = _load_nse_master(fetcher, symbols_path, today_iso, stamp=ist.isoformat(timespec="seconds"))
        if any(b["ls"] <= today_iso and not _match_rows(b["n"], b["ls"], nse_rows) for b in cands.values()) and _master_is_old(symbols_path, ist):
            nse_rows = _load_nse_master(fetcher, symbols_path, today_iso, force=True, stamp=ist.isoformat(timespec="seconds"))
        items: list[dict] = []
        priced, awaiting, no_day1 = 0, [], []
        rejected = 0

        def resolve(base: dict, prev: dict, bad: set[str], k: str) -> dict:
            """One debut's symbol, sessions and 15-minute points, from the stored debut (`prev`) and the feeds. `bad` holds
            symbols already shown to be another company: they are never tried again."""
            ls_date = date.fromisoformat(base["ls"])
            of_miss = dict(prev.get("of_miss") or {})
            prev_sess = prev.get("sess") or []
            done = (len(prev_sess) >= MAX_SESSIONS and prev.get("status") == "completed"
                    and all(s.get("src") == "nse" for s in prev_sess))
            sym, feed = "", None
            nsym = prev.get("nsym") or ""
            rows = _match_rows(base["n"], base["ls"], nse_rows, skip=bad)
            if rows and not nsym:
                nsym = rows[0]["s"]
            if not done:
                raw_ov = overrides.get(k) or overrides.get(_key(base["n"]))
                trusted = list(raw_ov) if isinstance(raw_ov, list) else ([raw_ov] if isinstance(raw_ov, str) and raw_ov else [])
                if prev.get("sym") and prev["sym"] not in trusted:
                    trusted.append(prev["sym"])
                for cand_sym in trusted:
                    feed = _fetch_symbol(fetcher, cand_sym, ls_date, base.get("ip"), strict=False)
                    if feed:
                        sym = cand_sym
                        break
                if feed is None:
                    for cand_sym in _yahoo_symbols(rows, base["sg"], base["n"], fetcher):
                        if cand_sym in trusted or cand_sym in bad or _nse_symbol(cand_sym) in bad:
                            continue
                        feed = _fetch_symbol(fetcher, cand_sym, ls_date, base.get("ip"))
                        if feed:
                            sym = cand_sym
                            break
            sym = sym or prev.get("sym", "")
            nsym = nsym or _nse_symbol(sym)
            fresh_sess, fresh_pts = _fresh_from_feed(*feed) if feed else ([], [])
            by = _merge_sessions(prev_sess, fresh_sess, today_iso)
            if not done:
                _overlay_official(by, nsym, ls_date, base.get("ip"), now, of_miss, day_rows)
            sess, d1 = _finalize(by, ls_date, _holidays(of_miss, today))
            pts = _merge_pts(prev.get("pts"), fresh_pts, ls_date)
            return {"sym": sym, "nsym": nsym, "sess": sess, "d1": d1, "pts": pts, "of_miss": of_miss}

        for k, base in cands.items():
            prev = prev_by.get(k) or {}
            if prev.get("gmp") is not None and base.get("gmp") is None:
                base["gmp"], base["gmp_pct"] = prev.get("gmp"), prev.get("gmp_pct")
            bad = {x for x in (prev.get("bad") or []) if isinstance(x, str)}
            # a stored debut that belongs to another company (an old stock, or a first-day previous close that is not the
            # issue price) is forgotten with its symbol, so a wrong ticker is never kept for good
            stored = {x for x in (prev.get("nsym"), prev.get("sym"), _nse_symbol(prev.get("sym") or "")) if x}
            if prev and (not _debut_consistent(prev.get("sess") or [], base.get("ip"))
                         or (prev.get("nsym") and _older_than_debut(prev["nsym"], base["ls"], nse_rows))):
                bad |= stored
                rejected += 1
                prev = {f: prev[f] for f in ("sc", "x") if prev.get(f)}
            res = resolve(base, prev, bad, k)
            if not _debut_consistent(res["sess"], base.get("ip")):   # the feeds just showed it: try the next candidate once
                bad |= {x for x in (res["nsym"], res["sym"], _nse_symbol(res["sym"])) if x}
                rejected += 1
                res = resolve(base, {f: prev[f] for f in ("sc", "x") if prev.get(f)}, bad, k)
                if not _debut_consistent(res["sess"], base.get("ip")):
                    bad |= {x for x in (res["nsym"], res["sym"], _nse_symbol(res["sym"])) if x}
                    res = {"sym": "", "nsym": "", "sess": [], "d1": False, "pts": [], "of_miss": {}}
            sym, nsym, sess, d1, pts, of_miss = res["sym"], res["nsym"], res["sess"], res["d1"], res["pts"], res["of_miss"]

            band, band_d = prev.get("bd"), prev.get("bd_d")
            if sess and nsym and band_d != sess[-1]["d"]:
                got = day_bands(date.fromisoformat(sess[-1]["d"]))
                if got and nsym in got:
                    band, band_d = got[nsym], sess[-1]["d"]
            use_band = band if (sess and band_d == sess[-1]["d"]) else None  # a band is only valid for its own session
            if not base.get("ip") and sess and sess[0].get("src") == "nse" and sess[0]["d"] == base["ls"] and (sess[0].get("pc") or 0) > 0:
                # no source gave the issue price, but the exchange's base price on the listing day is the issue price
                base = {**base, "ip": sess[0]["pc"]}
            entry = _build_entry(base, sym, nsym, sess, pts, d1, use_band, now)
            entry["of_miss"] = of_miss
            if bad:
                entry["bad"] = sorted(bad)
            if band_d and sess:
                entry["bd"], entry["bd_d"] = band, band_d
            for fld in ("sc", "x"):
                entry[fld] = entry.get(fld) or prev.get(fld) or ""
            if entry["sess"]:
                priced += 1
                if not entry["d1"]:
                    no_day1.append(entry["n"])
            elif base["ls"] < today_iso:
                awaiting.append(entry["n"])
            items.append(entry)
        items.sort(key=lambda r: (r["ls"], r["n"]), reverse=True)
        payload = {"updated": ist.isoformat(timespec="seconds"), "items": items}
        _write_json(path, payload)
        info = {"ok": True, "tracked": len(items), "priced": priced, "note": "saved",
                "official": sum(1 for i in items if i.get("off")), "awaiting_price": awaiting, "day1_missing": no_day1,
                "wrong_symbols_dropped": rejected}
        return payload, info
    except Exception as e:  # noqa: BLE001
        return previous, {"ok": False, "note": f"kept previous data: {type(e).__name__}: {str(e)[:120]}"}


def load(path: str) -> dict | None:
    data = _read_json(path)
    return data if data and isinstance(data.get("items"), list) else None
