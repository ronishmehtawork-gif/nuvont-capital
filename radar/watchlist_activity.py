"""Trading activity for the Team Watchlist: how much of a stock traded each session, and how much of it was delivered.

Where it comes from
  NSE's own end-of-day file (the "bhavcopy", parsed in radar/bhav.py), one file per session for every security. It is
  official, it covers SME stocks that no free price feed carries, and one small request serves every stock, so a whole
  year for every stock costs about 260 requests once and one a day after that. Yahoo's chart answer also carries volume,
  but only for main-board stocks and without traded value, trades or delivery, so it is not stored here: the page shows
  Yahoo's figure for the session in progress, labelled as delayed, and these end-of-day figures once the file is out.

What is kept, per stock, in one row of `stock_activity` (sql/watchlist_volume.sql): the last MAX_SESSIONS sessions as
parallel arrays, oldest first, the same length, with null for a figure NSE did not publish (never zero):
  d  session date as yyyymmdd        v  shares traded            t  traded value, Rs crore (4 places)
  n  number of trades                w  volume-weighted average price, Rs per share
  q  shares delivered                p  delivered, per cent of the shares traded

Money is stored in crore (NSE prints lakh; radar/bhav.py converts). Prices are rupees per share, delivery is per cent.
Nothing here talks to the network or the database: radar/watchlist_sync.py decides when to run it and writes the rows.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .bhav import BHAV_URL, parse_bhav
from .watchlist_net import Net

MAX_SESSIONS = 260        # a little over a year of sessions: the table's own limit too
WINDOW_DAYS = 372         # how far back the first load reaches, in calendar days
MIN_SYMBOLS = 500         # a file with fewer securities is a broken one
FIELDS = ("v", "t", "n", "w", "q", "p")
BHAV_HOST = "nsearchives.nseindia.com"


def record(row: dict | None) -> dict | None:
    """One session's figures for one stock from a parsed bhavcopy row ({"v","t","n","w","q","p"}), or None when the row
    holds no traded quantity. A figure the file did not carry is None."""
    if not row:
        return None
    v = row.get("v")
    if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
        return None
    return {"v": v, "t": row.get("t4"), "n": row.get("trades"), "w": row.get("vwap"), "q": row.get("dq"), "p": row.get("dp")}


def day_int(d: date) -> int:
    return int(d.strftime("%Y%m%d"))


def int_day(n: int) -> date | None:
    try:
        return date(n // 10000, n // 100 % 100, n % 100)
    except (ValueError, TypeError):
        return None


def parse_sessions(raw) -> dict | None:
    """The stored `sessions` value as {"d": [...], "v": [...], ...} (every array the same length, dates ascending), or
    None when it is not that. A damaged row is rebuilt from the files rather than trusted."""
    if not isinstance(raw, dict):
        return None
    d = raw.get("d")
    if not isinstance(d, list) or len(d) > MAX_SESSIONS or not all(isinstance(x, int) and not isinstance(x, bool) and int_day(x) for x in d):
        return None
    if d != sorted(set(d)):
        return None
    out = {"d": list(d)}
    for f in FIELDS:
        col = raw.get(f)
        if not isinstance(col, list) or len(col) != len(d):
            return None
        out[f] = list(col)
    return out


def merge(existing: dict | None, new: list[tuple[date, dict]]) -> dict:
    """The stored sessions plus new ones, oldest first, the newest MAX_SESSIONS kept. A day in both takes the new figures."""
    by_day: dict[int, dict] = {}
    if existing:
        for i, d in enumerate(existing["d"]):
            by_day[d] = {f: existing[f][i] for f in FIELDS}
    for day, rec in new:
        by_day[day_int(day)] = {f: rec.get(f) for f in FIELDS}
    days = sorted(by_day)[-MAX_SESSIONS:]
    return {"d": days, **{f: [by_day[d][f] for d in days] for f in FIELDS}}


def row_for(ticker: str, sessions: dict, through: date, now_iso: str) -> dict:
    """The `stock_activity` row. `through_on` is the last session the files have been read up to, whether or not the stock
    traded that day: it is what tells a later run where to carry on from."""
    d = sessions["d"]
    first, last = (int_day(d[0]), int_day(d[-1])) if d else (None, None)
    return {"ticker": ticker, "sessions": sessions, "points": len(d), "first_on": first.isoformat() if first else None,
            "last_on": last.isoformat() if last else None, "through_on": through.isoformat(), "checked_at": now_iso}


def weekdays(start: date, end: date) -> list[date]:
    """Monday to Friday between two dates, both included, oldest first. A weekday without a file was a market holiday."""
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def fetch_day(net: Net, day: date) -> tuple[dict | None, str]:
    """(parsed file, outcome) for one session. Outcome: 'ok'; 'missing' (NSE has no file: a holiday, or not out yet, or a
    file that holds nothing usable); 'failed' (refused, unreachable or a server fault: ask again later, do not skip the day)."""
    r = net.get(BHAV_URL.format(d=day), gap=1.0)
    if r.status == 404:
        return None, "missing"
    if not r.ok:
        return None, "failed"
    rows = parse_bhav(r.text, day)
    return (rows, "ok") if len(rows) >= MIN_SYMBOLS else (None, "missing")


def iso_day(value) -> date | None:
    """A date from a database value ('2026-12-01' or an ISO timestamp), or None."""
    try:
        return datetime.fromisoformat(str(value)[:10]).date()
    except ValueError:
        return None
