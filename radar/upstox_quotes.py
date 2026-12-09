"""Live quotes from Upstox's market-data API, for the Team Watchlist. Optional: everything works without it.

The repository secret UPSTOX_ANALYTICS_TOKEN switches this on. Without it (or while Upstox refuses it, or is out of breath) the watchlist
carries on exactly as before: Yahoo Finance for prices, the exchange's end-of-day file and Screener behind it. A run never fails because
of anything in this file, and the token is never printed, logged, put in a URL or kept anywhere but the one Authorization header.

What it asks for. Up to 500 instrument keys (stocks.upstox_key, e.g. NSE_EQ|<ISIN>) go in one GET:

    https://api.upstox.com/v3/market-quote/quotes                    full quote: last price, day range, volume, average price (VWAP),
                                                                     previous close, and the exchange's own upper and lower circuit limits
    https://api.upstox.com/v3/market-quote/ohlc?interval=1d          if that answers "no such endpoint": last price, day range, previous close
    https://api.upstox.com/v2/market-quote/quotes                    last resort, the long-standing full-quote endpoint

The answer is read defensively (the fields are looked up under every name Upstox is known to use), because a quote that is not understood
must cost nothing but a fall-back to Yahoo. A batch the API refuses for what is in it is split in halves until the one bad key is found
and left out. A 401 or 403 (the token is wrong or the segment is not active yet) or a 429 (too many requests) ends Upstox for the rest
of the run; the stocks it did not answer for are priced from Yahoo. A quote saved from Upstox carries quote_source 'upstox'; the page
labels it "Live" while the market is open.

A year of daily candles for one index (V3 historical-candle) is also read here, only when Yahoo gave no chart for it.

Prices and circuit limits are rupees per share; index values are points.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from . import watchlist_quotes as wq
from .watchlist_net import Net

IST = timezone(timedelta(hours=5, minutes=30))
HOST = "api.upstox.com"
V3_QUOTES = f"https://{HOST}/v3/market-quote/quotes"
V3_OHLC = f"https://{HOST}/v3/market-quote/ohlc"
V2_QUOTES = f"https://{HOST}/v2/market-quote/quotes"
V3_HISTORY = f"https://{HOST}/v3/historical-candle"     # /<key>/days/1/<to>/<from>: the second source for an index Yahoo has no chart for
BATCH = 500                 # instrument keys per request
MIN_BATCH = 25              # never split a long list below this on a "too long" answer
GAP = 0.25                  # seconds between requests
MAX_SPLITS = 60             # requests one list may spend finding the bad keys in it
KEY_RE = re.compile(r"^[A-Z_]{5,12}[|][A-Za-z0-9 &._-]{1,48}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9._~+/=-]{20,4000}$")


# ------------------------------------------------------------------------------------------------ reading ----

def _num(v) -> float | None:
    return wq._num(v)


def _price(v) -> float | None:
    return wq._price(v)


def _first(*vals):
    return next((v for v in vals if v is not None), None)


def _obj(v) -> dict:
    return v if isinstance(v, dict) else {}


def traded_at(v) -> datetime | None:
    """A trade time as Upstox writes it: epoch milliseconds (as a number or a string), epoch seconds, or an ISO time."""
    if v is None or v == "":
        return None
    n = _num(v)
    try:
        if n is not None:
            return datetime.fromtimestamp(n / 1000 if n > 1e11 else n, tz=timezone.utc) if n > 0 else None
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=IST)
    except (ValueError, OverflowError, OSError):
        return None


def normalize(v) -> dict | None:
    """One instrument's entry as plain figures, or None when it has no usable last price. Previous close is taken from where it is
    stated (prev_close_price, prev_ohlc.close) or worked out from the day's net change; it is never guessed from the day's close, which
    means something else after the session. The circuit limits count only when both are positive and in order: a stock with no price
    band (some report 0) has none."""
    v = _obj(v)
    ltp = _price(_first(v.get("last_price"), v.get("ltp")))
    if ltp is None:
        return None
    live = _obj(v.get("live_ohlc")) or _obj(v.get("ohlc"))
    prev = _obj(v.get("prev_ohlc"))
    change = _num(v.get("net_change"))
    prev_close = _first(_price(v.get("prev_close_price")), _price(prev.get("close")),
                        _price(ltp - change) if change is not None else None)
    volume = _num(_first(v.get("volume"), live.get("volume")))
    upper, lower = _price(v.get("upper_circuit_limit")), _price(v.get("lower_circuit_limit"))
    if upper is None or lower is None or upper < lower:
        upper = lower = None
    return {
        "ltp": ltp, "prev_close": prev_close,
        "day_open": _price(live.get("open")), "day_high": _price(live.get("high")), "day_low": _price(live.get("low")),
        "volume": int(volume) if volume is not None and volume >= 0 else None,
        "vwap": _price(v.get("average_price")), "upper": upper, "lower": lower,
        "traded_at": traded_at(_first(v.get("last_trade_time"), v.get("timestamp"), live.get("ts"))),
        "token": v.get("instrument_token") if isinstance(v.get("instrument_token"), str) else None,
    }


def parse_body(text: str) -> dict[str, dict] | None:
    """{the answer's own key: normalised quote} for every instrument in a successful answer, or None when the answer is not one. Each
    quote is also reachable under its instrument key (the pipe form), which the answer carries in instrument_token."""
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(body, dict) or body.get("status") not in (None, "success"):
        return None
    data = body.get("data")
    if not isinstance(data, dict):
        return None
    out: dict[str, dict] = {}
    for k, entry in data.items():
        q = normalize(entry)
        if q is None or not isinstance(k, str):
            continue
        out[k] = q
        if q["token"] and KEY_RE.match(q["token"]):
            out[q["token"]] = q
    return out


def candidates(key: str, stock: dict) -> list[str]:
    """The keys a stock's quote may come back under: the instrument key itself (the answer's instrument_token), then the answer's own
    SEGMENT:SYMBOL form, with the NSE symbol or the BSE symbol, then the instrument key written with a colon (how indices are keyed)."""
    seg = key.split("|", 1)[0]
    names = [n for n in (stock.get("bse_symbol") if seg.startswith("BSE") else stock.get("ticker"), stock.get("ticker")) if isinstance(n, str) and n]
    return [key] + [f"{seg}:{n}" for n in dict.fromkeys(names)] + [key.replace("|", ":", 1)]


# ------------------------------------------------------------------------------------------------- client ----

class Upstox:
    """One run's conversation with Upstox. `quotes()` never raises: it answers with what it got, which may be nothing."""

    def __init__(self, token: str, net: Net, warn=print):
        token = (token or "").strip()
        if not TOKEN_RE.match(token):
            raise ValueError("UPSTOX_ANALYTICS_TOKEN does not look like an access token")
        self._token, self.net, self._warn = token, net, warn
        self.stopped = ""                       # "denied" or "limited": nothing more is asked this run
        self.dead: set[str] = set()             # endpoints that said they do not exist
        self.batch = BATCH
        self.count: dict[str, int] = {}
        self._said: set[str] = set()

    def __repr__(self) -> str:  # a token must not leak through a debug print
        return "Upstox(<configured>)"

    @property
    def on(self) -> bool:
        return not self.stopped

    def _note(self, key: str, n: int = 1) -> None:
        self.count[key] = self.count.get(key, 0) + n

    def _say(self, key: str, text: str) -> None:
        if key not in self._said:
            self._said.add(key)
            self._warn(text)

    def _endpoints(self) -> list[str]:
        return [e for e in (V3_QUOTES, V3_OHLC, V2_QUOTES) if e not in self.dead]

    def _get(self, endpoint: str, keys: list[str]):
        q = ",".join(quote(k, safe="|") for k in keys)
        url = f"{endpoint}?instrument_key={q}" + ("&interval=1d" if endpoint == V3_OHLC else "")
        self._note("upstox_requests")
        return self.net.get(url, gap=GAP, headers={"Accept": "application/json", "Authorization": "Bearer " + self._token}, timeout=30)

    def quotes(self, keys: list[str]) -> dict[str, dict]:
        """{instrument key: normalised quote} for the keys Upstox answered for."""
        keys = sorted({k for k in keys if isinstance(k, str) and KEY_RE.match(k)})
        out: dict[str, dict] = {}
        for i in range(0, len(keys), self.batch):
            if not self.on:
                break
            out.update(self._ask(keys[i:i + self.batch], [MAX_SPLITS]))
        return out

    def _ask(self, keys: list[str], budget: list[int]) -> dict[str, dict]:
        for endpoint in self._endpoints():
            if not self.on:
                return {}
            r = self._get(endpoint, keys)
            s = r.status
            if s in (401, 403):
                self.stopped = "denied"
                self._note("upstox_denied")
                self._say("denied", f"Upstox refused the token (HTTP {s}): live quotes are off for this run and Yahoo is used instead. "
                                    "Check UPSTOX_ANALYTICS_TOKEN and that the segment is active.")
                return {}
            if s == 429 or HOST in self.net.refused:
                self.stopped = "limited"
                self._note("upstox_limited")
                self._say("limited", "Upstox is limiting requests (HTTP 429): Yahoo is used for the rest of this run.")
                return {}
            if s is not None and 200 <= s < 300:
                got = parse_body(r.text)
                if got is not None:
                    self._note("upstox_batches")
                    return {k: q for k, q in got.items() if KEY_RE.match(k)}
                continue                                       # a body that is not a quote answer: try the next endpoint
            if s in (404, 405, 410):
                self.dead.add(endpoint)                        # this endpoint does not exist: not asked again this run
                self._note("upstox_endpoint_missing")
                continue
            if s in (400, 414, 431, 422) and len(keys) > 1 and budget[0] > 0:
                return self._split(keys, budget, too_long=s in (414, 431))
            if s in (400, 422) and len(keys) == 1:
                self._note("upstox_bad_keys")                  # the one key Upstox will not take
                return {}
            self._note("upstox_failed")                        # a 5xx or no answer: leave it to Yahoo this round
            return {}
        return {}

    def daily_bars(self, key: str, today: date, days: int = 380) -> list[tuple[date, float, float | None, float | None]] | None:
        """About a year of daily candles for one instrument, as (day, close, high, low), oldest first; None when Upstox gave nothing usable.
        It is the second source for an index whose Yahoo symbol gives no chart. Never raises, never asks again once Upstox refused the token or
        said it is limiting requests, and never returns a day twice, a day after `today`, or a price that is not a positive number."""
        if not self.on or not isinstance(key, str) or not KEY_RE.match(key):
            return None
        url = f"{V3_HISTORY}/{quote(key, safe='|')}/days/1/{today.isoformat()}/{(today - timedelta(days=days)).isoformat()}"
        self._note("upstox_history_requests")
        r = self.net.get(url, gap=GAP, headers={"Accept": "application/json", "Authorization": "Bearer " + self._token}, timeout=30)
        s = r.status
        if s in (401, 403):
            self.stopped = "denied"
            self._note("upstox_denied")
            return None
        if s == 429 or HOST in self.net.refused:
            self.stopped = "limited"
            self._note("upstox_limited")
            return None
        if s is None or not 200 <= s < 300:
            self._note("upstox_history_failed")
            return None
        try:
            candles = json.loads(r.text)["data"]["candles"]
        except (ValueError, KeyError, TypeError):
            self._note("upstox_history_failed")
            return None
        by_day: dict[date, tuple[float, float | None, float | None]] = {}
        for c in candles if isinstance(candles, list) else []:
            if not isinstance(c, (list, tuple)) or len(c) < 5:
                continue
            try:
                d = datetime.fromisoformat(str(c[0]).replace("Z", "+00:00")).date()
            except ValueError:
                continue
            close, high, low = _price(c[4]), _price(c[2]), _price(c[3])
            if close is None or d > today:
                continue
            by_day[d] = (close, high, low)
        if not by_day:
            self._note("upstox_history_failed")
            return None
        self._note("upstox_history_bars", len(by_day))
        return [(d, *by_day[d]) for d in sorted(by_day)]

    def _split(self, keys: list[str], budget: list[int], too_long: bool) -> dict[str, dict]:
        if too_long and len(keys) > MIN_BATCH:
            self.batch = max(MIN_BATCH, len(keys) // 2)        # the address was too long: smaller batches from now on
        budget[0] -= 2
        mid = len(keys) // 2
        out = self._ask(keys[:mid], budget)
        out.update(self._ask(keys[mid:], budget))
        return out


# --------------------------------------------------------------------------------------------- the stored row ----

def _day(d: datetime):
    return d.astimezone(IST).date()


MCX_OPEN, MCX_CLOSE = (9, 0), (23, 30)       # an MCX commodity trades 09:00 to 23:30 IST on weekdays; equities and indices 09:15 to 15:30


def market_open(now: datetime, mcx: bool = False) -> bool:
    """The trading session itself: 09:15 to 15:30 IST on a weekday (an MCX commodity: 09:00 to 23:30). (cadence.session_open runs to 15:45, to catch the
    day's final bar.)"""
    from datetime import time as dtime
    t = now.astimezone(IST)
    lo, hi = (dtime(*MCX_OPEN), dtime(*MCX_CLOSE)) if mcx else (dtime(9, 15), dtime(15, 30))
    return t.weekday() < 5 and lo <= t.time() < hi


def stamp(q: dict, now: datetime, mcx: bool = False) -> datetime:
    """When the price counts as being from. While the market is open and the stock has traded today (or nothing says otherwise), the
    price is live: now. Otherwise (the market is shut, or it is a weekday holiday and nothing has traded today) it is the close of the
    last session, so a quote fetched just after 15:30 is the day's final one and is not asked for again."""
    t = q.get("traded_at")
    if market_open(now, mcx) and (t is None or _day(t) == _day(now)):
        return now
    return last_close(now, mcx)


def last_close(now: datetime, mcx: bool = False) -> datetime:
    from datetime import time as dtime
    t = now.astimezone(IST)
    h, m = MCX_CLOSE if mcx else (15, 30)
    day = t.date()
    if t.weekday() >= 5 or t.time() < dtime(h, m):
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def to_row(stock: dict, q: dict, now: datetime, bench: bool = False, unit: str | None = None) -> dict:
    """The `stocks` columns for an Upstox quote. The day's range, volume, VWAP and circuit limits are written as Upstox gave them, empty
    included, so yesterday's never stays beside today's price. The previous close is written only when Upstox said it. The chart's last
    point follows the price during the day and a new point is added on a new day. `unit` marks an MCX commodity quote: its price is in rupees
    per the contract's unit, so the row carries that unit and its chart (a US-dollar series) is left exactly as it is."""
    asof = stamp(q, now, unit is not None)
    old = wq._ist_day(stock.get("quote_asof"))
    row = {
        "ticker": stock["ticker"], "ltp": q["ltp"], "day_open": q["day_open"], "day_high": q["day_high"], "day_low": q["day_low"],
        "volume": None if bench else q["volume"], "vwap": None if bench else q["vwap"],
        "upper_circuit": None if bench else q["upper"], "lower_circuit": None if bench else q["lower"],
        "quote_source": "upstox", "quote_asof": asof.astimezone(timezone.utc).isoformat(timespec="seconds"),
    }
    if unit is not None:
        row["unit_label"] = unit
    else:
        spark = [x for x in (stock.get("sparkline_json") or []) if _num(x) is not None][-wq.SPARK_POINTS:]
        if spark and old == _day(asof):
            spark[-1] = q["ltp"]
        else:
            spark = (spark + [q["ltp"]])[-wq.SPARK_POINTS:]
        row["sparkline_json"] = spark
    # The previous close is the base of every change the page shows, so it is written whenever Upstox states it. When it does not, a stored one is
    # kept only if it was struck in this same session (it is then still the right figure); an older one is cleared, so a figure from an earlier day
    # is never left beside today's price. An MCX rupee quote never keeps one: a stored figure could be the US-dollar series' close.
    if q["prev_close"] is not None:
        row["prev_close"] = q["prev_close"]
    elif old != _day(asof) or unit is not None:
        row["prev_close"] = None
    return row


def fresh(stock: dict, now: datetime, minutes: int, mcx: bool = False) -> bool:
    """Is the stored quote an Upstox one that is as current as this moment needs? While the market is open: struck within `minutes`.
    Otherwise: it was fetched after the last session's close (stamped with the close itself), so it is that session's final price."""
    if stock.get("quote_source") != "upstox":
        return False
    asof = _ts(stock.get("quote_asof"))
    if asof is None:
        return False
    if market_open(now, mcx):
        return now - asof < timedelta(minutes=minutes)
    return asof >= last_close(now, mcx)


def _ts(iso) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
