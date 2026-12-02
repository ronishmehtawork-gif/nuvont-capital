"""NSE's own end-of-day files, used to replace feed estimates with official figures once a session has closed.

  * sec_bhavdata_full_ddmmyyyy.csv  one row per security and series (EQ, BE, SM, ST ...): official open, high, low, close,
    previous close, quantity traded, TURNOVER_LACS (traded value, in lakhs of rupees), NO_OF_TRADES, AVG_PRICE (the day's
    volume-weighted average price) and, where NSE publishes them, DELIV_QTY and DELIV_PER (delivered quantity and its share
    of the traded quantity). A field NSE leaves blank or prints as "-" is None here, never zero.
  * sec_list_ddmmyyyy.csv           the price band (per cent) each security trades under that day.

Nothing here guesses: a file that is missing, malformed or dated for another day yields nothing, and the caller keeps what
it already has. Traded value is converted from lakhs to crores here, once, so every figure downstream is in crores."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

BHAV_URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
BANDS_URL = "https://nsearchives.nseindia.com/content/equities/sec_list_{d:%d%m%Y}.csv"

# Where a symbol trades under more than one series on a day, the regular-trading series wins.
SERIES_RANK = {"EQ": 0, "SM": 1, "ST": 2, "BE": 3, "BZ": 4, "SZ": 5}


def _num(raw) -> float | None:
    try:
        v = float(str(raw).replace(",", "").strip())
    except ValueError:
        return None
    return v if v == v else None


def _vwap(avg: float | None, low: float, high: float) -> float | None:
    """The day's average price when it is a price and lies inside the day's range (a little slack for rounding)."""
    if avg is None or avg <= 0 or not (low * 0.995 <= avg <= high * 1.005):
        return None
    return round(avg, 2)


def _trades(n: float | None) -> int | None:
    """A trade count. A session with traded quantity has at least one trade, so zero here is a missing figure."""
    return int(n) if n is not None and n >= 1 else None


def _delivery(dq: float | None, dp: float | None, qty: int) -> tuple[int | None, float | None]:
    """(delivered quantity, delivered per cent), each None when blank, or impossible (more than was traded, or over 100%)."""
    q = int(dq) if dq is not None and 0 <= dq <= qty else None
    p = round(dp, 2) if dp is not None and 0 <= dp <= 100 else None
    return q, p


def _rank(series: str) -> int:
    return SERIES_RANK.get(series, 99)


def _header(cells: list[str]) -> dict[str, int]:
    return {c.strip().upper(): i for i, c in enumerate(cells)}


def parse_bhav(text: str, day: date) -> dict[str, dict]:
    """{symbol: official session} for `day`. Rows dated for another day, or without a usable open, high, low and close,
    are skipped. Values: o h l c (official close), last, pc (previous close), v (shares), t (traded value, Rs crore, 2 places;
    t4 the same to 4 places), trades, vwap (Rs per share), dq (delivered shares) and dp (delivered per cent)."""
    out: dict[str, dict] = {}
    head: dict[str, int] | None = None
    for row in csv.reader(io.StringIO((text or "").lstrip("﻿"))):
        if head is None:
            cand = _header(row)
            if {"SYMBOL", "SERIES", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY"} <= set(cand):
                head = cand
            continue
        if len(row) < len(head):
            continue
        cell = lambda k: row[head[k]].strip() if k in head else ""  # noqa: E731
        try:
            when = datetime.strptime(cell("DATE1"), "%d-%b-%Y").date()
        except ValueError:
            continue
        if when != day:
            continue
        sym, series = cell("SYMBOL").upper(), cell("SERIES").upper()
        o, h, l, c = (_num(cell(k)) for k in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE"))
        qty = _num(cell("TTL_TRD_QNTY"))
        if not sym or None in (o, h, l, c) or min(o, h, l, c) <= 0 or qty is None or qty <= 0:
            continue
        lacs = _num(cell("TURNOVER_LACS"))
        dq, dp = _delivery(_num(cell("DELIV_QTY")), _num(cell("DELIV_PER")), int(qty))
        rec = {
            "series": series, "o": o, "h": h, "l": l, "c": c, "v": int(qty),
            "last": _num(cell("LAST_PRICE")), "pc": _num(cell("PREV_CLOSE")),
            "t": round(lacs / 100.0, 2) if lacs is not None and lacs >= 0 else None,
            # the same traded value to four places, so a thinly traded SME stock's few lakh does not round to nothing
            "t4": round(lacs / 100.0, 4) if lacs is not None and lacs >= 0 else None,
            "trades": _trades(_num(cell("NO_OF_TRADES"))), "vwap": _vwap(_num(cell("AVG_PRICE")), l, h), "dq": dq, "dp": dp,
        }
        cur = out.get(sym)
        if cur is None or _rank(series) < _rank(cur["series"]):
            out[sym] = rec
    return out


def parse_bands(text: str) -> dict[str, float | None]:
    """{symbol: band per cent}; None where the file says the security has no band."""
    out: dict[str, tuple[int, float | None]] = {}
    head: dict[str, int] | None = None
    for row in csv.reader(io.StringIO((text or "").lstrip("﻿"))):
        if head is None:
            cand = _header(row)
            if {"SYMBOL", "SERIES", "BAND"} <= set(cand):
                head = cand
            continue
        if len(row) < len(head):
            continue
        sym, series = row[head["SYMBOL"]].strip().upper(), row[head["SERIES"]].strip().upper()
        raw = row[head["BAND"]].strip()
        band = _num(raw)
        if not sym or (band is None and "no band" not in raw.lower()):
            continue
        rank = _rank(series)
        if sym not in out or rank < out[sym][0]:
            out[sym] = (rank, band if band is None or band > 0 else None)
    return {s: b for s, (_, b) in out.items()}


def fetch_day(fetcher, day: date) -> dict[str, dict] | None:
    """Official sessions for `day`, or None when NSE has not published the file (not yet, or a market holiday)."""
    res = fetcher.get(f"nse_bhav_{day:%Y%m%d}", BHAV_URL.format(d=day))
    if not res.ok:
        return None
    rows = parse_bhav(res.text, day)
    return rows or None


def fetch_bands(fetcher, day: date) -> dict[str, float | None] | None:
    res = fetcher.get(f"nse_bands_{day:%Y%m%d}", BANDS_URL.format(d=day))
    if not res.ok:
        return None
    return parse_bands(res.text) or None
