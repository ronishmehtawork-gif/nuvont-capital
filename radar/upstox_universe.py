"""The stock universe from Upstox's public instrument files, for the Team Watchlist.

    python -m radar.upstox_universe             read the three files, then fill in and seed `stocks`
    python -m radar.upstox_universe --dry-run   the same, but write nothing: it prints what it would do, as counts

Upstox publishes one gzipped JSON file per exchange every morning, with no sign-in and no key:

    https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz
    https://assets.upstox.com/market-quote/instruments/exchange/BSE.json.gz
    https://assets.upstox.com/market-quote/instruments/exchange/MCX.json.gz

This module needs nothing but the standard library (gzip, json) and `requests`, and never sends a token: the files are public, so
the one-time sync works before UPSTOX_ANALYTICS_TOKEN exists. What it does, in this order:

  1. Match every NSE stock already in `stocks` to its NSE instrument (by symbol, then by ISIN) and store its isin and upstox_key.
  2. Where the same ISIN is also on BSE, store the BSE scrip code (bse_code) and BSE symbol (bse_symbol) on that same row.
  3. Seed every active BSE-only company, main board and BSE SME, as a lightweight master row (exchange BSE, segment B, ticker = the
     six-digit scrip code), so it is searchable and watchable at once. Nothing is read from Screener here: that happens on demand,
     when somebody watches the stock.
  4. Store the Upstox key of each index in the benchmark list (the 19 indices), and of the front-month MCX future of each commodity that
     trades on MCX (Gold, Silver, Crude Oil, Natural Gas, Copper, Aluminium, Cotton): the nearest contract not within two days of its
     expiry. The key rolls to the next month with the daily sync. Such a commodity is quoted in rupees per the contract's unit (its row
     carries that unit while the MCX quote is the one stored); Brent and Soybean are not on MCX and stay on Yahoo's US-dollar futures.

A company is identified by its ISIN and by nothing else, so a company listed on both exchanges is one row, never two. If either
the NSE or the BSE file is missing or looks wrong, nothing is written: with half the picture every dual-listed company would look
BSE-only and be added twice.

Which BSE companies are on the SME platform comes from the group letter on the BSE instrument (M, MT, MS). A letter this module does
not know leaves the board empty, and the Screener step fills it in the first time that company is read ("BSE - SME" in its header).

The log holds counts only: no symbols, no company names, no keys.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import requests

from . import watchlist_assets as wassets
from .http import USER_AGENT
from .watchlist_store import Store, StoreConfigError, StoreError

BASE_URL = "https://assets.upstox.com/market-quote/instruments/exchange/{name}.json.gz"
FILES = ("NSE", "BSE", "MCX")
MAX_PACKED = 120_000_000       # bytes on the wire
MAX_RAW = 900_000_000          # bytes once unzipped (the NSE file holds every derivative contract, so it is by far the largest)
MIN_NSE_EQUITIES = 1_000       # a smaller list is a broken file
MIN_BSE_EQUITIES = 1_500
KEY_RE = re.compile(r"^[A-Z_]{5,12}[|][A-Za-z0-9 &._-]{1,48}$")      # the table's own rule for upstox_key
ISIN_RE = re.compile(r"^IN[E9][0-9A-Z]{4}01[0-9A-Z]{3}$")            # an equity share: "01" in the eighth and ninth places
CODE_RE = re.compile(r"^[0-9]{6}$")
SERIES_TAIL = re.compile(r"-(?:EQ|BE|BZ|SM|ST|BL|BT|IL|GB|GS|N[0-9])$")
SME_GROUPS = frozenset({"M", "MT", "MS"})                           # BSE SME platform (MT is the trade-for-trade group)
MAIN_GROUPS = frozenset({"A", "B", "T", "X", "XT", "Z"})             # BSE main board
WRITE_COLUMNS = "ticker,name,exchange,segment,isin,bse_code,bse_symbol,upstox_key,board,asset_class,unit_label"


# ------------------------------------------------------------------------------------------------- the files ----

def fetch_file(name: str, session=None) -> bytes | None:
    """One instrument file as bytes, or None. No key or token is sent. A failure of any kind, or a file over the size cap, gives None."""
    if name not in FILES:
        raise ValueError("unknown instrument file")
    s = session or requests.Session()
    try:
        r = s.get(BASE_URL.format(name=name), headers={"User-Agent": USER_AGENT, "Accept": "*/*"}, timeout=(15, 180), stream=True)
    except requests.RequestException:
        return None
    try:
        if r.status_code != 200:
            return None
        out, size = [], 0
        for chunk in r.iter_content(262_144):
            size += len(chunk)
            if size > MAX_PACKED:
                return None
            out.append(chunk)
        return b"".join(out) or None
    except requests.RequestException:
        return None
    finally:
        r.close()


def read_instruments(blob: bytes | None) -> list[dict] | None:
    """The instruments in a file's bytes, or None when they are not a list of objects. The file is gzipped; a server that has already
    unzipped it on the way (some do) gives plain JSON, which is read just the same."""
    if not blob:
        return None
    try:
        if blob[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(blob)) as f:
                raw = f.read(MAX_RAW + 1)
            if len(raw) > MAX_RAW:
                return None
        else:
            raw = blob
        data = json.loads(raw)
    except (OSError, EOFError, ValueError, MemoryError):
        return None
    if isinstance(data, dict):
        data = data.get("data") if isinstance(data.get("data"), list) else None
    if not isinstance(data, list):
        return None
    return [x for x in data if isinstance(x, dict)]


# --------------------------------------------------------------------------------------------- instruments ----

@dataclass(frozen=True)
class Equity:
    key: str        # the Upstox instrument key, e.g. NSE_EQ|<ISIN>
    symbol: str     # the exchange's own trading symbol
    name: str
    isin: str
    token: str      # the exchange's token: on BSE it is the six-digit scrip code
    group: str      # the instrument type or group letter (EQ, SM, ... on NSE; A, B, M, ... on BSE)
    board: str | None = None


def _text(v, limit: int = 160) -> str:
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def board_of(row: dict) -> str | None:
    """'SME' or 'MAIN' from a BSE instrument's group letter, or None when it says neither (the Screener step settles it later)."""
    vals = {_text(row.get(k), 12).upper() for k in ("instrument_type", "series", "group", "security_type")}
    if vals & SME_GROUPS or "SME" in vals:
        return "SME"
    if vals & MAIN_GROUPS:
        return "MAIN"
    return None


def equities(rows: list[dict], segment: str) -> list[Equity]:
    """The equity shares of one segment (NSE_EQ or BSE_EQ). Anything without an equity-share ISIN (a fund, a bond, a right, a note) is
    left out, as is an entry whose key or token the table would refuse."""
    out: list[Equity] = []
    for r in rows:
        if _text(r.get("segment"), 12).upper() != segment:
            continue
        isin, key = _text(r.get("isin"), 12).upper(), _text(r.get("instrument_key"), 60)
        symbol, name, token = _text(r.get("trading_symbol"), 40), _text(r.get("name") or r.get("short_name")), _text(r.get("exchange_token"), 12)
        if not ISIN_RE.match(isin) or not KEY_RE.match(key) or not symbol or not name:
            continue
        group = _text(r.get("instrument_type"), 12).upper()
        out.append(Equity(key, symbol, name, isin, token, group, board_of(r) if segment == "BSE_EQ" else None))
    return out


def _rank(e: Equity) -> tuple:
    """Which of two instruments with the same ISIN to keep: a plain equity group before a trade-for-trade one, then the lower token."""
    return (e.group not in ("EQ", "A", "B", "M"), e.group not in ("EQ", "A", "B", "M", "T", "X", "MT"), e.token or "~", e.symbol)


def by_isin(items: list[Equity]) -> dict[str, Equity]:
    """One instrument per ISIN (the preferred one), so a company can never be counted twice."""
    out: dict[str, Equity] = {}
    for e in items:
        if e.isin not in out or _rank(e) < _rank(out[e.isin]):
            out[e.isin] = e
    return out


def norm(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


# ------------------------------------------------------------------------------------------------ benchmarks ----

# Other normalised names Upstox may use for an index in the benchmark list (the list's own name is always tried first).
INDEX_ALIASES: dict[str, tuple[str, ...]] = {
    "IDX-SENSEX": ("SENSEX", "BSESENSEX", "SPBSESENSEX"),
    "IDX-NIFTYSML100": ("NIFTYSMLCAP100", "NIFTYSMALLCAP100"),
    "IDX-NIFTYBANK": ("BANKNIFTY",),
    "IDX-NIFTYFINSERV": ("NIFTYFINANCIALSERVICES", "NIFTYFINSERVICE", "FINNIFTY"),
    "IDX-NIFTYINFRA": ("NIFTYINFRASTRUCTURE",),
    "IDX-NIFTYNXT50": ("NIFTYNEXT50", "NIFTYJUNIOR"),
}


def index_keys(*files: list[dict]) -> dict[str, str]:
    """{benchmark ticker: Upstox key} for the indices in the benchmark list that the files carry (an index is looked up by its normalised
    name). A name that matches more than one entry takes the first in file order; one the files lack is simply absent."""
    found: dict[str, str] = {}
    for rows in files:
        for r in rows:
            if _text(r.get("segment"), 14).upper() not in ("NSE_INDEX", "BSE_INDEX"):
                continue
            key = _text(r.get("instrument_key"), 60)
            if not KEY_RE.match(key):
                continue
            for n in {norm(_text(r.get("name"))), norm(_text(r.get("trading_symbol"))), norm(_text(r.get("short_name")))} - {""}:
                found.setdefault(n, key)
    out: dict[str, str] = {}
    for a in wassets.CATALOG:
        if a.kind != "INDEX":
            continue
        for n in (norm(a.name),) + INDEX_ALIASES.get(a.ticker, ()):
            if n in found:
                out[a.ticker] = found[n]
                break
    return out


def mcx_counts(rows: list[dict] | None) -> dict[str, int]:
    """Counts only: how many MCX futures the file lists and how many underlyings they cover."""
    if not rows:
        return {}
    futures = [r for r in rows if _text(r.get("segment"), 12).upper() == "MCX_FO" and _text(r.get("instrument_type"), 8).upper() == "FUT"]
    return {"mcx_futures": len(futures), "mcx_underlyings": len({_text(r.get("underlying_symbol"), 30).upper() for r in futures} - {""})}


ROLL_DAYS = 2        # a contract that expires within this many days is passed over for the next one: liquidity has moved on before the last day


def _expiry(r: dict) -> datetime | None:
    """A contract's expiry as Upstox writes it (epoch milliseconds, as a number or a string; or an ISO date), in UTC; None when unreadable."""
    v = r.get("expiry")
    try:
        n = float(v)
        return datetime.fromtimestamp(n / 1000 if n > 1e11 else n, tz=timezone.utc) if n > 0 else None
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def mcx_front(rows: list[dict] | None, now: datetime) -> dict[str, str]:
    """{benchmark ticker: MCX instrument key} of the front-month future of each commodity that trades on MCX (wassets.MCX): of that underlying's
    futures that have not expired, the nearest one that is still at least ROLL_DAYS from expiry (else the nearest there is). The underlying must
    match exactly, so GOLD never picks GOLDM or GOLDPETAL. Run with each daily sync, so the key rolls to the next month by itself."""
    if not rows:
        return {}
    out: dict[str, str] = {}
    for ticker, (under, _unit) in wassets.MCX.items():
        want = norm(under)
        found: list[tuple[datetime, str]] = []
        for r in rows:
            if _text(r.get("segment"), 12).upper() != "MCX_FO" or _text(r.get("instrument_type"), 8).upper() != "FUT":
                continue
            if norm(_text(r.get("underlying_symbol"), 30)) != want:
                continue
            key, exp = _text(r.get("instrument_key"), 60), _expiry(r)
            if KEY_RE.match(key) and exp is not None and exp > now:
                found.append((exp, key))
        found.sort()
        pick = next((c for c in found if c[0] - now >= timedelta(days=ROLL_DAYS)), found[0] if found else None)
        if pick:
            out[ticker] = pick[1]
    return out


# ------------------------------------------------------------------------------------------------- the plan ----

@dataclass
class Plan:
    updates: list[dict] = field(default_factory=list)     # existing rows with identifiers to fill in
    seeds: list[dict] = field(default_factory=list)       # new BSE-only master rows
    bench: list[dict] = field(default_factory=list)       # benchmark rows with their Upstox key
    count: Counter = field(default_factory=Counter)


def _row(stock: dict) -> dict:
    """The columns every write must carry (the database checks a row as a whole before it notices the row exists)."""
    return {"ticker": stock["ticker"], "name": stock["name"], "exchange": stock["exchange"], "segment": stock["segment"],
            **wassets.base_columns(stock)}


def _changed(stock: dict, want: dict) -> dict:
    return {k: v for k, v in want.items() if v is not None and stock.get(k) != v}


def bse_seed(e: Equity) -> dict:
    return {"ticker": e.token, "exchange": "BSE", "segment": "B", "name": e.name, "bse_code": e.token, "bse_symbol": e.symbol[:40],
            "isin": e.isin, "upstox_key": e.key, "screener_url": f"https://www.screener.in/company/{e.token}/",
            **({"board": e.board} if e.board else {})}


def build_plan(stocks: list[dict], nse_rows: list[dict], bse_rows: list[dict], mcx_rows: list[dict] | None = None, now: datetime | None = None) -> Plan:
    """What to write, from what is stored and what the files say. Pure: no network, no database."""
    plan, n = Plan(), Counter()
    nse_all, bse_all = equities(nse_rows, "NSE_EQ"), equities(bse_rows, "BSE_EQ")
    nse_isin, bse_isin = by_isin(nse_all), by_isin(bse_all)
    by_symbol: dict[str, Equity] = {}
    for e in sorted(nse_all, key=_rank, reverse=True):            # the preferred instrument is written last, so it wins
        by_symbol[e.symbol] = e
        tail = SERIES_TAIL.sub("", e.symbol)
        if tail != e.symbol:
            by_symbol.setdefault(tail, e)
    bse_token = {e.token: e for e in bse_all if CODE_RE.match(e.token)}
    n["nse_instruments"], n["bse_instruments"] = len(nse_isin), len(bse_isin)
    claimed: set[str] = {s["isin"] for s in stocks if s.get("isin")}   # ISINs already on a stored row
    seen_isin: set[str] = set()

    for s in stocks:
        cls = s.get("asset_class") or "EQUITY"
        if cls != "EQUITY" or s.get("exchange") not in ("NSE", "BSE"):
            continue
        if s["exchange"] == "NSE":
            e = by_symbol.get(s["ticker"]) or by_symbol.get(SERIES_TAIL.sub("", s["ticker"])) or (nse_isin.get(s["isin"]) if s.get("isin") else None)
            if e is None:
                n["nse_rows_unmatched"] += 1
                continue
            n["nse_rows_matched"] += 1
            seen_isin.add(e.isin)
            want: dict = {"isin": e.isin, "upstox_key": nse_isin.get(e.isin, e).key}
            b = bse_isin.get(e.isin)
            if b is not None and CODE_RE.match(b.token):
                want.update({"bse_code": b.token, "bse_symbol": b.symbol[:40]})
                n["dual_listed"] += 1
            ch = _changed(s, want)
            if ch:
                plan.updates.append({**_row(s), **ch})
                n["nse_rows_updated"] += 1
        else:
            b = bse_token.get(s["ticker"])
            if b is None:
                n["bse_rows_unmatched"] += 1
                continue
            n["bse_rows_matched"] += 1
            seen_isin.add(b.isin)
            ch = _changed(s, {"isin": b.isin, "bse_symbol": b.symbol[:40], "upstox_key": b.key, "board": b.board})
            if ch:
                plan.updates.append({**_row(s), **ch})
                n["bse_rows_updated"] += 1

    have_ticker = {s["ticker"] for s in stocks}
    for isin, b in sorted(bse_isin.items(), key=lambda kv: (kv[1].token, kv[0])):
        if isin in nse_isin:
            if isin not in seen_isin:
                n["dual_listed_without_nse_row"] += 1        # the NSE row arrives with the next symbol refresh; the next sync links it
            continue                                          # dual-listed: one company, already one row
        if isin in claimed or isin in seen_isin or b.token in have_ticker:
            continue                                          # already stored (by ISIN or by scrip code)
        if not CODE_RE.match(b.token):
            n["bse_bad_scrip_code"] += 1
            continue
        plan.seeds.append(bse_seed(b))
        n["bse_only_new"] += 1
        n["bse_only_sme" if b.board == "SME" else "bse_only_main" if b.board == "MAIN" else "bse_only_board_unknown"] += 1
    n["bse_duplicate_isin_dropped"] = len(bse_all) - len(bse_isin)
    n["nse_duplicate_isin_dropped"] = len(nse_all) - len(nse_isin)

    keys = index_keys(nse_rows, bse_rows)
    ident = {r["ticker"]: r for r in wassets.rows()}
    have = {s["ticker"]: s for s in stocks if wassets.is_bench(s)}
    for ticker, key in sorted(keys.items()):
        if (have.get(ticker) or {}).get("upstox_key") != key:
            plan.bench.append({**ident[ticker], "upstox_key": key})
    n["index_keys_mapped"] = len(keys)
    mcx = mcx_front(mcx_rows, now or datetime.now(timezone.utc))
    for ticker, key in sorted(mcx.items()):
        cur = have.get(ticker) or {}
        if cur.get("upstox_key") != key:
            plan.bench.append({**ident[ticker], **({"unit_label": cur["unit_label"]} if cur.get("unit_label") in wassets.allowed_units(ticker) else {}), "upstox_key": key})
    n["commodities_mapped"] = len(mcx)
    plan.count = n
    return plan


# ----------------------------------------------------------------------------------------------- the run ----

def _escalate(e: StoreError) -> None:
    if e.status in (401, 403):
        raise SystemExit("Supabase refused the secret key (HTTP %s). Check the SUPABASE_SECRET_KEY secret." % e.status)
    if e.status is None or e.status == 429 or e.status >= 500:
        raise e


def put(store: Store, rows: list[dict], counts: Counter, key: str) -> None:
    """Write rows in batches; if the database rejects a batch for what is in it, write that batch row by row so one bad row costs only itself."""
    for i in range(0, len(rows), 400):
        chunk = rows[i:i + 400]
        try:
            store.upsert("stocks", chunk, "ticker")
            counts[key] += len(chunk)
            continue
        except StoreError as e:
            _escalate(e)
        for r in chunk:
            try:
                store.upsert("stocks", [r], "ticker")
                counts[key] += 1
            except StoreError as e:
                _escalate(e)
                counts["rows_rejected"] += 1


def run(store: Store, session=None, dry_run: bool = False, out=print) -> int:
    try:
        store.has_rows("stocks", "ticker,isin,bse_symbol,upstox_key,board")
    except StoreError as e:
        _escalate(e)
        out("::error::the stocks table does not have the broker columns yet. Run sql/watchlist_broker_and_gate.sql in the Supabase SQL Editor first.")
        return 1
    files = {name: read_instruments(fetch_file(name, session)) for name in FILES}
    nse, bse = files["NSE"], files["BSE"]
    if nse is None or bse is None:
        out("::error::the Upstox NSE or BSE instrument file could not be read; nothing was written")
        return 1
    if len(by_isin(equities(nse, "NSE_EQ"))) < MIN_NSE_EQUITIES or len(by_isin(equities(bse, "BSE_EQ"))) < MIN_BSE_EQUITIES:
        out("::error::an Upstox instrument file is far smaller than expected; nothing was written")
        return 1
    stocks = store.select("stocks", {"select": WRITE_COLUMNS, "order": "ticker"})
    plan = build_plan(stocks, nse, bse, files["MCX"], datetime.now(timezone.utc))
    counts: Counter = Counter(plan.count)
    counts.update(mcx_counts(files["MCX"]))
    if files["MCX"] is None:
        counts["mcx_file_missing"] = 1
    if not dry_run:
        put(store, plan.updates, counts, "rows_filled")
        put(store, plan.seeds, counts, "bse_rows_seeded")
        put(store, plan.bench, counts, "benchmarks_keyed")
    out(("upstox universe (dry run, nothing written): " if dry_run else "upstox universe: ") + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 0


def main(argv: list[str] | None = None, env: dict | None = None, store: Store | None = None, session=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    env = dict(os.environ) if env is None else env
    try:
        store = store or Store.from_env(env)
    except StoreConfigError as e:
        print(f"::error::{e}")
        return 1
    if store is None:
        print("The Upstox universe sync is off: SUPABASE_URL and SUPABASE_SECRET_KEY are not both set.")
        return 0
    try:
        return run(store, session, dry_run="--dry-run" in argv)
    except StoreError as e:
        print(f"::error::Supabase could not be reached ({e})")
        return 1


if __name__ == "__main__":
    sys.exit(main())
