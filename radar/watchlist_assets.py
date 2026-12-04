"""Indices and commodities for the Team Watchlist: the list of benchmarks, how each is priced, and what to search for its news.

A benchmark is a row in `stocks` like any other, but read-only and never a company: asset_class INDEX or COMMODITY, exchange BENCH,
segment X, and a ticker made safe for the table (IDX-NIFTY50, CMD-GOLD). The table's ticker rule has no room for ^NSEI or GC=F, so the
quote symbol lives here, in code, and nowhere in the database.

Prices come from Yahoo's chart feed, about 15 minutes behind the market, the same feed the equity prices use. One request per
benchmark answers both questions: today's quote (from the feed's meta block and last bar) and, once a day, a year of daily closes for
the chart, the 52-week range and the moving averages. Indices are in points and commodities in the unit the exchange quotes them in
(USD/oz, USD/bbl, ...); nothing is converted. A malformed answer gives no quote and the old figures stay.

The list below is the one in sql/watchlist_multi_asset.sql; a test keeps the two equal.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, quote_plus, urlsplit

from . import cadence
from .watchlist_net import Net
from .watchlist_quotes import SPARK_POINTS, _num, _price

IST = timezone(timedelta(hours=5, minutes=30))
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d"
YAHOO_GAP = 0.15
YEAR, WEEK = "1y", "5d"        # the long answer (quote and a year of closes) and the short one (quote only)
HISTORY_MIN_AGE_H = 20         # a benchmark's year of closes is reloaded about once a day
QUOTE_EVERY_MIN = 7            # while the Indian market is open
IDLE_EVERY_H = 3               # a commodity trades after the Indian close, so it is looked at now and then
EXCHANGE, SEGMENT = "BENCH", "X"
NEWS_QUERY_DAYS = 3


@dataclass(frozen=True)
class Asset:
    ticker: str
    name: str
    kind: str          # INDEX or COMMODITY
    unit: str          # pts, USD/oz, ...
    yahoo: str         # the quote symbol
    news_q: str        # the Google News phrase
    news_re: str       # a headline must match this to be kept
    alt: str = ""      # a second quote symbol, tried only when the first one gives no usable chart


def _near(word: str, *near: str) -> str:
    """A headline that has the word AND one of the market words, in either order (so a company called Gold something is left out)."""
    n = "|".join(near)
    return rf"\b{word}\b.{{0,80}}\b(?:{n})\b|\b(?:{n})\b.{{0,80}}\b{word}\b"


_MKT = ("price", "prices", "rate", "rates", "futures", "ounce", "bullion", "comex", "mcx", "rally", "slump", "falls", "rises", "hits", "per")
_SECT = r"(?!\s?(?:bank|it|auto|pharma|fmcg|metal|energy|realty|psu|fin|infra|media|next|midcap|smallcap|\d{3})\b)"

CATALOG: tuple[Asset, ...] = (
    Asset("IDX-NIFTY50",      "NIFTY 50",           "INDEX", "pts", "^NSEI",      "Nifty 50 index",       r"\bnifty(?:\s?50)?\b" + _SECT),
    Asset("IDX-SENSEX",       "BSE SENSEX",         "INDEX", "pts", "^BSESN",     "Sensex",               r"\bsensex\b"),
    Asset("IDX-NIFTYNXT50",   "NIFTY NEXT 50",      "INDEX", "pts", "^NSMIDCP",   "Nifty Next 50",        r"nifty\s?next\s?50"),
    Asset("IDX-NIFTY100",     "NIFTY 100",          "INDEX", "pts", "^CNX100",    "Nifty 100 index",      r"nifty\s?100\b"),
    Asset("IDX-NIFTYMID100",  "NIFTY MIDCAP 100",   "INDEX", "pts", "^CRSMID",    "Nifty Midcap 100",     r"nifty\s?midcap|midcap\s?100", alt="NIFTY_MIDCAP_100.NS"),
    Asset("IDX-NIFTYSML100",  "NIFTY SMALLCAP 100", "INDEX", "pts", "^CNXSC",     "Nifty Smallcap 100",   r"nifty\s?smallcap|smallcap\s?100"),
    Asset("IDX-INDIAVIX",     "INDIA VIX",          "INDEX", "pts", "^INDIAVIX",  "India VIX",            r"india\s?vix|volatility index"),
    Asset("IDX-NIFTYBANK",    "NIFTY BANK",         "INDEX", "pts", "^NSEBANK",   "Bank Nifty",           r"bank\s?nifty|nifty\s?bank"),
    Asset("IDX-NIFTYIT",      "NIFTY IT",           "INDEX", "pts", "^CNXIT",     "Nifty IT index",       r"nifty\s?it\b"),
    Asset("IDX-NIFTYAUTO",    "NIFTY AUTO",         "INDEX", "pts", "^CNXAUTO",   "Nifty Auto index",     r"nifty\s?auto"),
    Asset("IDX-NIFTYPHARMA",  "NIFTY PHARMA",       "INDEX", "pts", "^CNXPHARMA", "Nifty Pharma index",   r"nifty\s?pharma"),
    Asset("IDX-NIFTYFMCG",    "NIFTY FMCG",         "INDEX", "pts", "^CNXFMCG",   "Nifty FMCG index",     r"nifty\s?fmcg"),
    Asset("IDX-NIFTYMETAL",   "NIFTY METAL",        "INDEX", "pts", "^CNXMETAL",  "Nifty Metal index",    r"nifty\s?metal"),
    Asset("IDX-NIFTYENERGY",  "NIFTY ENERGY",       "INDEX", "pts", "^CNXENERGY", "Nifty Energy index",   r"nifty\s?energy"),
    Asset("IDX-NIFTYREALTY",  "NIFTY REALTY",       "INDEX", "pts", "^CNXREALTY", "Nifty Realty index",   r"nifty\s?realty"),
    Asset("IDX-NIFTYPSUBANK", "NIFTY PSU BANK",     "INDEX", "pts", "^CNXPSUBANK", "Nifty PSU Bank index", r"nifty\s?psu\s?bank|psu\s?bank\s?index"),
    Asset("IDX-NIFTYFINSERV", "NIFTY FIN SERVICE",  "INDEX", "pts", "^CNXFIN",    "Nifty Financial Services", r"nifty\s?fin(?:ancial)?\s?services?|fin\s?nifty", alt="NIFTY_FIN_SERVICE.NS"),
    Asset("IDX-NIFTYINFRA",   "NIFTY INFRA",        "INDEX", "pts", "^CNXINFRA",  "Nifty Infra index",    r"nifty\s?infra"),
    Asset("IDX-NIFTYMEDIA",   "NIFTY MEDIA",        "INDEX", "pts", "^CNXMEDIA",  "Nifty Media index",    r"nifty\s?media"),
    Asset("CMD-GOLD",      "GOLD",          "COMMODITY", "USD/oz",   "GC=F", "Gold price commodity",          _near("gold", *_MKT)),
    Asset("CMD-SILVER",    "SILVER",        "COMMODITY", "USD/oz",   "SI=F", "Silver price commodity",        _near("silver", *_MKT)),
    Asset("CMD-CRUDEWTI",  "CRUDE OIL WTI", "COMMODITY", "USD/bbl",  "CL=F", "WTI crude oil price",           r"\bwti\b|west texas"),
    Asset("CMD-BRENT",     "BRENT CRUDE",   "COMMODITY", "USD/bbl",  "BZ=F", "Brent crude oil price",         r"\bbrent\b"),
    Asset("CMD-NATGAS",    "NATURAL GAS",   "COMMODITY", "USD/MMBtu", "NG=F", "Natural gas price commodity",  r"natural\s?gas|nat\s?gas|\blng\b.{0,40}price"),
    Asset("CMD-COPPER",    "COPPER",        "COMMODITY", "USD/lb",   "HG=F", "Copper price commodity",        _near("copper", *_MKT)),
    Asset("CMD-ALUMINIUM", "ALUMINIUM",     "COMMODITY", "USD/t",    "ALI=F", "Aluminium price commodity",    _near("alumin(?:i)?um", *_MKT)),
    Asset("CMD-COTTON",    "COTTON",        "COMMODITY", "USc/lb",   "CT=F", "Cotton price commodity",        _near("cotton", *_MKT)),
    Asset("CMD-SOYBEAN",   "SOYBEAN",       "COMMODITY", "USc/bu",   "ZS=F", "Soybean price commodity",       _near("soy(?:a)?beans?", *_MKT)),
)
BY_TICKER = {a.ticker: a for a in CATALOG}
# The seven commodities that trade on MCX: the underlying's name in Upstox's MCX instrument file, and the unit its rupee quote is in. Brent and Soybean
# are not traded on MCX and stay on Yahoo's US-dollar futures. A commodity quoted from MCX carries the rupee unit; its chart, 52-week range and
# technicals stay the US-dollar series from Yahoo, and the page says so beside them.
MCX: dict[str, tuple[str, str]] = {
    "CMD-GOLD": ("GOLD", "₹/10 g"), "CMD-SILVER": ("SILVER", "₹/kg"), "CMD-CRUDEWTI": ("CRUDEOIL", "₹/bbl"), "CMD-NATGAS": ("NATURALGAS", "₹/mmBtu"),
    "CMD-COPPER": ("COPPER", "₹/kg"), "CMD-ALUMINIUM": ("ALUMINIUM", "₹/kg"), "CMD-COTTON": ("COTTON", "₹/bale"),
}


def allowed_units(ticker: str) -> set[str]:
    """The units a benchmark's stored quote may be in: the list's own (index points, or the US-dollar unit) and, for an MCX commodity, its rupee unit."""
    a = BY_TICKER.get(ticker)
    return set() if a is None else {a.unit} | ({MCX[ticker][1]} if ticker in MCX else set())
INDEX_COUNT = sum(1 for a in CATALOG if a.kind == "INDEX")
COMMODITY_COUNT = sum(1 for a in CATALOG if a.kind == "COMMODITY")
STRIP = ("IDX-NIFTY50", "IDX-SENSEX", "IDX-NIFTYBANK", "IDX-INDIAVIX")      # what the Desk header shows


def is_bench(stock: dict) -> bool:
    """A benchmark row. The column says so; a row read without it is judged by its ticker (the table's rule keeps the two in step)."""
    cls = stock.get("asset_class")
    if cls:
        return cls in ("INDEX", "COMMODITY")
    return str(stock.get("ticker") or "") in BY_TICKER


def rows() -> list[dict]:
    """The identity columns of every benchmark's `stocks` row, as the table wants them."""
    return [{"ticker": a.ticker, "exchange": EXCHANGE, "segment": SEGMENT, "name": a.name, "asset_class": a.kind, "unit_label": a.unit}
            for a in CATALOG]


def base_columns(stock: dict) -> dict:
    """The extra columns a benchmark's row must carry on every write: the table checks a row as a whole before it notices the row exists,
    and an INDEX or COMMODITY row without them would be read as an equity and refused."""
    a = BY_TICKER.get(str(stock.get("ticker") or ""))
    if not a:
        return {}
    unit = stock.get("unit_label")
    return {"asset_class": a.kind, "unit_label": unit if unit in allowed_units(a.ticker) else a.unit}   # the stored unit follows the stored quote (rupees from MCX, dollars from Yahoo)


def differs(stock: dict) -> bool:
    """Does a stored benchmark row disagree with the list (a new name, another unit)?"""
    a = BY_TICKER.get(str(stock.get("ticker") or ""))
    return bool(a) and (stock.get("name") != a.name or stock.get("unit_label") not in allowed_units(a.ticker) or stock.get("asset_class") != a.kind
                        or stock.get("exchange") != EXCHANGE or stock.get("segment") != SEGMENT)


def chart_url(ticker: str, long: bool, alt: bool = False) -> str:
    a = BY_TICKER[ticker]
    return CHART.format(sym=quote((a.alt if alt and a.alt else a.yahoo), safe=""), rng=YEAR if long else WEEK)


def page_url(ticker: str) -> str:
    """Yahoo Finance's page for the benchmark: the link under the price summary in an AI brief."""
    return "https://finance.yahoo.com/quote/" + quote(BY_TICKER[ticker].yahoo, safe="")


# --------------------------------------------------------------------------------------------------- the chart ----

def _local_day(epoch: float, offset: int) -> date:
    return (datetime.fromtimestamp(epoch, tz=timezone.utc) + timedelta(seconds=offset)).date()


def parse_chart(text: str) -> dict | None:
    """{"quote": the columns of a quote (as watchlist_quotes.parse_yahoo gives), "bars": [(day, close), ...] oldest first}, or None
    when the answer is not a usable one. Days are read in the exchange's own time zone (the feed says its offset), so a futures
    contract that closes in the evening in New York is not given the next Indian day."""
    try:
        res = json.loads(text)["chart"]["result"][0]
        meta, stamps = res["meta"], res["timestamp"]
        q = res["indicators"]["quote"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    off = int(_num(meta.get("gmtoffset")) or 0)
    closes, opens, highs, lows = (q.get(k) or [] for k in ("close", "open", "high", "low"))
    by_day: dict[date, tuple] = {}
    for i, t in enumerate(stamps):
        c = _price(closes[i]) if i < len(closes) else None
        if c is None or _num(t) is None:
            continue
        pick = lambda arr: _price(arr[i]) if i < len(arr) else None   # noqa: E731
        by_day[_local_day(float(t), off)] = (float(t), c, pick(opens), pick(highs), pick(lows))
    if not by_day:
        return None
    days = sorted(by_day)
    bars = [(d, by_day[d][1]) for d in days]
    rng = {d: (by_day[d][3], by_day[d][4]) for d in days}
    live = _price(meta.get("regularMarketPrice"))
    ltp = live or bars[-1][1]
    session_epoch = (_num(meta.get("regularMarketTime")) if live else None) or by_day[days[-1]][0]
    today_bar = _local_day(session_epoch, off) == days[-1]
    closes_only = [c for _d, c in bars]
    prev = closes_only[-2] if today_bar and len(closes_only) >= 2 else (None if today_bar else closes_only[-1])
    spark = closes_only[-SPARK_POINTS:]
    if today_bar:
        spark[-1] = ltp
    _t, _c, o, h, lo = by_day[days[-1]]
    vol = _num(meta.get("regularMarketVolume"))
    return {"quote": {
        "ltp": ltp, "prev_close": prev,
        "day_open": o if today_bar else None,
        "day_high": _price(meta.get("regularMarketDayHigh")) or (h if today_bar else None),
        "day_low": _price(meta.get("regularMarketDayLow")) or (lo if today_bar else None),
        "w52_high": _price(meta.get("fiftyTwoWeekHigh")), "w52_low": _price(meta.get("fiftyTwoWeekLow")),
        "volume": int(vol) if vol is not None and vol > 0 else None,
        "sparkline": spark, "asof": datetime.fromtimestamp(session_epoch, tz=timezone.utc), "source": "yahoo"},
        "bars": bars, "range": rng}


def history_columns(bars: list[tuple[date, float]], rng: dict | None = None) -> dict | None:
    """The columns of a `stock_history` row (everything except ticker and time), from a year of daily closes; None when there are too few.
    With `rng` (each day's high and low) the stored closes also carry "h" and "l", level with "d" and "c" (null for a day the feed gave no
    figure), which the page uses for the previous session's pivot levels."""
    if len(bars) < 20:
        return None
    days = [d for d, _c in bars][-4000:]
    closes = [c for _d, c in bars][-4000:]
    hi = max(range(len(closes)), key=lambda i: (closes[i], i))
    lo = min(range(len(closes)), key=lambda i: (closes[i], -i))
    stored = {"d": [int(d.strftime("%Y%m%d")) for d in days], "c": closes}
    if rng:
        stored["h"] = [(rng.get(d) or (None, None))[0] for d in days]
        stored["l"] = [(rng.get(d) or (None, None))[1] for d in days]
    return {"closes": stored, "points": len(days),
            "first_on": days[0].isoformat(), "last_on": days[-1].isoformat(),
            "ath": closes[hi], "ath_on": days[hi].isoformat(), "atl": closes[lo], "atl_on": days[lo].isoformat()}


def _chart(net: Net, ticker: str, long: bool, alt: bool) -> dict | None:
    r = net.get(chart_url(ticker, long, alt), gap=YAHOO_GAP, headers={"Accept": "application/json"})
    return parse_chart(r.text) if r.ok else None


def fetch(net: Net, ticker: str, long: bool) -> dict | None:
    """The chart for one benchmark. A benchmark with a second symbol (a few Yahoo index symbols are unreliable) is asked a second time
    with it only when the first gave nothing usable, and never once Yahoo has refused the run: a refusal is final, not a wrong symbol."""
    got = _chart(net, ticker, long, False)
    if got is None and BY_TICKER[ticker].alt and urlsplit(chart_url(ticker, long, True)).hostname not in net.refused:
        got = _chart(net, ticker, long, True)
    return got


# ------------------------------------------------------------------------------------------------------ timing ----

def _ts(iso) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def last_close(now: datetime) -> datetime:
    """The latest 15:45 IST on a weekday at or before `now` (the moment the Indian day's figure is final)."""
    t = now.astimezone(IST)
    day = t.date()
    if t.weekday() >= 5 or t.time() < cadence.SESSION_CLOSE:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime(day.year, day.month, day.day, cadence.SESSION_CLOSE.hour, cadence.SESSION_CLOSE.minute, tzinfo=IST)


def quote_due(stock: dict, now: datetime) -> bool:
    """Does this benchmark need a new quote? Every few minutes while the Indian market is open. After the close, once the day's closing
    figure is in (a quote taken after the close) and then every few hours, because a commodity keeps trading."""
    asof = _ts(stock.get("quote_asof"))
    if asof is None or stock.get("quote_source") not in ("yahoo", "upstox"):      # an Upstox quote (sync.py) is as good a quote as Yahoo's
        return True
    age = now - asof
    if cadence.session_open(now):
        return age >= timedelta(minutes=QUOTE_EVERY_MIN)
    return asof < last_close(now) or age >= timedelta(hours=IDLE_EVERY_H)


def history_due(history: dict | None, now: datetime) -> bool:
    """Is a year of closes needed? When there is none, or the stored one is about a day old."""
    if not history:
        return True
    at = _ts(history.get("checked_at"))
    return at is None or now - at >= timedelta(hours=HISTORY_MIN_AGE_H)


# ---------------------------------------------------------------------------------------------------------- news ----

def news_query(ticker: str, days: int = NEWS_QUERY_DAYS) -> str:
    """The Google News search for one benchmark, URL-encoded: a macro or commodity phrase, never a company."""
    return quote_plus(f'"{BY_TICKER[ticker].news_q}" when:{int(days)}d')


def headline_hit(ticker: str):
    """A function(text) -> bool: does this headline talk about this benchmark?"""
    rx = re.compile(BY_TICKER[ticker].news_re, re.I)
    return lambda text: bool(rx.search(text or ""))
