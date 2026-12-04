"""Share prices for the Team Watchlist.

Where each price comes from, and how it is labelled:
  * Main-board NSE stocks: Yahoo's chart feed, about 15 minutes behind the market. 30 daily closes make the chart.
  * SME stocks: Yahoo too, under its SME names (SYMBOL-SM.NS, then SYMBOL.NS), but only when Yahoo has a price from today's session.
    Otherwise, like anything else Yahoo does not carry: NSE's own end-of-day file (bhavcopy), labelled End of day.
    The end-of-day chart is built up one closing price per day, since there is no history feed for these.
  * BSE-only companies: Screener's current price (set in radar/watchlist_screener.py), also End of day.

Prices are rupees per share. Nothing here guesses: a malformed answer gives no quote and the old figures stay.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from urllib.parse import quote

from .bhav import BHAV_URL, parse_bhav
from .watchlist_net import Net

IST = timezone(timedelta(hours=5, minutes=30))
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}{sfx}?range=1mo&interval=1d"
YAHOO_GAP = 0.15
SPARK_POINTS = 30
BHAV_BACK_DAYS = 6
MIN_BHAV_SYMBOLS = 500          # a smaller file is a broken one
MAX_PRICE = 1_000_000.0         # no Indian share costs more than this; more means a data fault


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _price(v) -> float | None:
    f = _num(v)
    return round(f, 2) if f is not None and 0 < f < MAX_PRICE else None


def _ist_date(epoch: float) -> date:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone(IST).date()


def parse_yahoo(text: str) -> dict | None:
    """One stock's quote from Yahoo's 1-month daily chart answer, or None when it is not a usable NSE answer."""
    try:
        res = json.loads(text)["chart"]["result"][0]
        meta, stamps = res["meta"], res["timestamp"]
        q = res["indicators"]["quote"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    if meta.get("currency") not in (None, "INR"):
        return None
    raw = [(t, c, q.get("open", [None] * len(stamps))[i], q.get("high", [None] * len(stamps))[i], q.get("low", [None] * len(stamps))[i])
           for i, (t, c) in enumerate(zip(stamps, q.get("close") or [])) if _price(c) is not None and _num(t) is not None]
    # One bar per trading day: a later bar of the same day (Yahoo sometimes adds a live one) replaces the earlier, but the day's OPEN is the first
    # one Yahoo gave, so a day's open is never a later bar's. Yahoo's own multi-day "chartPreviousClose" is never read: it is the close before the
    # first bar of the whole range, not yesterday's.
    by_day: dict[date, tuple] = {}
    first_open: dict[date, object] = {}
    for b in sorted(raw, key=lambda x: x[0]):
        d = _ist_date(b[0])
        first_open.setdefault(d, b[2])
        by_day[d] = b
    bars = [(b[0], b[1], first_open[d], b[3], b[4]) for d, b in sorted(by_day.items())]
    live = _price(meta.get("regularMarketPrice"))
    ltp = live or (_price(bars[-1][1]) if bars else None)
    if ltp is None or not bars:
        return None
    # The time stamp belongs to the price used: Yahoo's live time for its live price, the bar's own time otherwise.
    session_epoch = (_num(meta.get("regularMarketTime")) if live else None) or bars[-1][0]
    session_day, last_day = _ist_date(session_epoch), _ist_date(bars[-1][0])
    today_bar = last_day == session_day
    closes = [round(float(c), 2) for _t, c, *_ in bars]
    # The previous close is the close of the newest trading day BEFORE the session's day, whether or not today's bar is in the list yet.
    earlier = [round(float(b[1]), 2) for b in bars if _ist_date(b[0]) < session_day]
    prev = earlier[-1] if earlier else None
    spark = closes[-SPARK_POINTS:]
    if today_bar:
        spark[-1] = ltp
    t, _c, o, h, lo = bars[-1]
    return {
        "ltp": ltp, "prev_close": prev,
        "day_open": _price(o) if today_bar else None,
        "day_high": _price(meta.get("regularMarketDayHigh")) or (_price(h) if today_bar else None),
        "day_low": _price(meta.get("regularMarketDayLow")) or (_price(lo) if today_bar else None),
        "w52_high": _price(meta.get("fiftyTwoWeekHigh")), "w52_low": _price(meta.get("fiftyTwoWeekLow")),
        "volume": int(v) if (v := _num(meta.get("regularMarketVolume"))) is not None and v >= 0 else None,
        "sparkline": spark,
        "asof": datetime.fromtimestamp(session_epoch, tz=timezone.utc),
        "source": "yahoo",
    }


SME_SERIES = ("SM", "ST")


def yahoo_names(ticker: str, segment: str | None = None, series: str | None = None) -> list[str]:
    """The names Yahoo may know one NSE stock by, best guess first, without the ".NS". A main-board stock is just its symbol. An
    SME stock is listed as SYMBOL-SM (or -ST for the other SME series) and sometimes plain, so both are tried, in that order."""
    if segment != "S":
        return [ticker]
    first = series.upper() if isinstance(series, str) and series.upper() in SME_SERIES else "SM"
    return [f"{ticker}-{first}", ticker]


def yahoo_bse_names(bse_symbol: str | None, code: str | None) -> list[str]:
    """The names Yahoo may know a BSE stock by, without the ".BO": its BSE symbol, then its six-digit scrip code. Only what the table
    allows (capitals, digits, & . -) is ever put in an address."""
    out: list[str] = []
    for n in (bse_symbol, code):
        if isinstance(n, str) and re.fullmatch(r"[A-Z0-9&.-]{1,40}", n.strip().upper()) and n.strip().upper() not in out:
            out.append(n.strip().upper())
    return out


def is_today(q: dict | None, now: datetime) -> bool:
    """Is this Yahoo quote from today's session (IST)? Only such a quote beats the end-of-day file, which is a day behind."""
    return bool(q) and _ist_date(q["asof"].timestamp()) == now.astimezone(IST).date()


def fetch_yahoo(net: Net, symbol: str, suffix: str = ".NS") -> dict | None:
    """One Yahoo chart: NSE names end ".NS" (the default), BSE names ".BO"."""
    if suffix not in (".NS", ".BO"):
        raise ValueError("Yahoo knows NSE as .NS and BSE as .BO")
    r = net.get(YAHOO.format(sym=quote(symbol, safe=""), sfx=suffix), gap=YAHOO_GAP, headers={"Accept": "application/json"})
    return parse_yahoo(r.text) if r.ok else None


def last_sessions(now: datetime, back: int = BHAV_BACK_DAYS) -> list[date]:
    """Weekdays, newest first, starting today (NSE publishes the day's file in the evening)."""
    d, out = now.astimezone(IST).date(), []
    for _ in range(back + 4):
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
        if len(out) >= back:
            break
    return out


def fetch_bhav(net: Net, now: datetime) -> tuple[date, dict] | None:
    """The newest published end-of-day file, as (session date, {symbol: row}). A missing file is normal until the evening."""
    for day in last_sessions(now):
        r = net.get(BHAV_URL.format(d=day), gap=1.0)
        if r.status in (403, 429):
            return None
        if not r.ok:
            continue
        rows = parse_bhav(r.text, day)
        if len(rows) >= MIN_BHAV_SYMBOLS:
            return day, rows
    return None


def quote_from_bhav(row: dict, day: date, old_spark: list | None, old_asof: str | None) -> dict | None:
    """An end-of-day quote. The chart gains one point per session: appended only when this session is new."""
    ltp = _price(row.get("last")) or _price(row.get("c"))
    close = _price(row.get("c")) or ltp
    if ltp is None or close is None:
        return None
    asof = datetime.combine(day, dtime(15, 30), tzinfo=IST).astimezone(timezone.utc)
    spark = [x for x in (old_spark or []) if _num(x) is not None][-SPARK_POINTS:]
    seen = (old_asof or "")[:10]
    if not spark or seen != asof.astimezone(IST).date().isoformat():
        spark = (spark + [close])[-SPARK_POINTS:]
    else:
        spark[-1] = close
    vol = _num(row.get("v"))
    return {
        "ltp": ltp, "prev_close": _price(row.get("pc")),
        "day_open": _price(row.get("o")), "day_high": _price(row.get("h")), "day_low": _price(row.get("l")),
        "w52_high": None, "w52_low": None,
        "volume": int(vol) if vol is not None and vol >= 0 else None,
        "sparkline": spark, "asof": asof, "source": "bhavcopy",
    }


def _ist_day(iso: str | None) -> date | None:
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(IST).date()


def quote_from_price(ltp, now: datetime, old_spark: list | None, old_asof: str | None, source: str = "screener") -> dict | None:
    """A quote that is only a price (Screener's, for a BSE-only company). The day's range and volume are unknown, so they
    are left empty rather than carrying yesterday's. The chart gains one point per day, like the end-of-day quote."""
    price = _price(ltp)
    if price is None:
        return None
    spark = [x for x in (old_spark or []) if _num(x) is not None][-SPARK_POINTS:]
    if spark and _ist_day(old_asof) == now.astimezone(IST).date():
        spark[-1] = price
    else:
        spark = (spark + [price])[-SPARK_POINTS:]
    return {"ltp": price, "prev_close": None, "day_open": None, "day_high": None, "day_low": None,
            "w52_high": None, "w52_low": None, "volume": None, "sparkline": spark, "asof": now.astimezone(timezone.utc), "source": source}


def to_row(ticker: str, q: dict) -> dict:
    """A quote as the `stocks` row to merge. 52-week figures are left out when the source did not have them, so a
    figure Screener filled in earlier is not wiped by a bhavcopy update."""
    row = {
        "ticker": ticker, "ltp": q["ltp"], "prev_close": q["prev_close"], "day_open": q["day_open"],
        "day_high": q["day_high"], "day_low": q["day_low"], "volume": q["volume"],
        "sparkline_json": q["sparkline"], "quote_source": q["source"],
        "quote_asof": q["asof"].astimezone(timezone.utc).isoformat(timespec="seconds"),
    }
    for k in ("w52_high", "w52_low"):
        if q.get(k) is not None:
            row[k] = q[k]
    return row


def newest_published(now: datetime) -> date:
    """The newest session whose end-of-day file can be out by `now`: today's after the evening publish (18:30 IST), else the
    last weekday before today. A market holiday is not known here: its file simply never appears."""
    t = now.astimezone(IST)
    sessions = last_sessions(now, 2)
    return sessions[0] if (t.time() >= dtime(18, 30) or sessions[0] != t.date()) else (sessions[1] if len(sessions) > 1 else sessions[0])


def bhav_needed(stocks: list[dict], now: datetime) -> bool:
    """Worth downloading the end-of-day file? Only when some stock that relies on it has not got the latest session:
    that is every SME stock, every stock Yahoo could not price, and (after the evening publish) the main-board lot."""
    if not stocks:
        return False
    newest_possible = newest_published(now)
    for s in stocks:
        asof = (s.get("quote_asof") or "")[:19]
        if not asof:
            return True
        try:
            have = datetime.fromisoformat(asof.replace("Z", "+00:00"))
            have = (have if have.tzinfo else have.replace(tzinfo=timezone.utc)).astimezone(IST).date()
        except ValueError:
            return True
        if have < newest_possible:
            return True
    return False
