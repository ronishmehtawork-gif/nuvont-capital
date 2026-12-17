"""NSE block deals for the Team Watchlist: the large negotiated trades the exchange reports after each session.

Where it comes from
  NSE's public daily archive file for block deals, `block.csv` on the same archive host the end-of-day price file comes
  from. It is one small file for the whole market. One request a run is all this module ever makes, through the same
  polite client as every other source (radar/watchlist_net.py): a refusal (403, 429) is final for the run, nothing is
  retried or worked around, and no login or cookie is involved.

What the file is believed to hold (the layout is NOT confirmed against a live file from here, so nothing depends on column
order and the module says so rather than guessing): a header row, then one row per client leg of a deal with a date, the
symbol, the security name, the client name, a Buy/Sell flag, the quantity traded and the trade price in rupees. Columns are
found by their heading words. A file whose headings cannot be recognised stores nothing and reports "layout", because
reading the wrong column as a price is worse than showing no deal.

What is kept, per row (table `block_deals`, sql/watchlist_blocks.sql)
  ticker, deal date, client name, side as the exchange reports it ("BUY" or "SELL"), quantity (shares), trade price (rupees
  per share) and deal value in rupees CRORE = quantity x price / 1,00,00,000, worked out here with exact decimals and rounded
  half-up to four places (the database re-checks the same sum). The value is always computed here, whatever the file carries.
  A price that is missing or "-" is NULL and so is the value: never zero, never a guess.

One deal can be listed twice, once for its buyer and once for its seller. Rows are kept exactly as listed; the page shows the
buy side and the sell side separately and never adds them together.

Nothing here talks to the database: radar/watchlist_sync.py decides when to ask and what to write.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from . import watchlist_filings as wf
from .watchlist_net import Net

BLOCK_URL = "https://nsearchives.nseindia.com/content/equities/block.csv"
# NSE's dated report (Historical Data > Bulk Deals / Block Deals): the same eight columns as the daily file, for any range of days, as CSV.
# The daily file holds the newest session only; this is what lets the week and the month be filled in, and what heals a session a run missed.
HISTORY_URL = "https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType={kind}_deals&from={a}&to={b}&csv=true"
HISTORY_REFERER = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"
HISTORY_WINDOW = 7                   # calendar days one request asks for: a full week of bulk deals is about 1,500 lines, well under MAX_ROWS
HISTORY_GAP = 2.0                    # seconds between requests to NSE's site
HISTORY_DAYS = 35                    # block deals: the daily run reads this many days of the dated report (bulk deals: watchlist_bulk.HISTORY_DAYS)
KEEP_DAYS = 180                      # deals older than this are deleted by the daily run
MAX_ROWS = 3000                      # rows read from one file; a real day holds a few dozen
MAX_CLIENT = 160                     # characters of a client name (the table's limit too)
MAX_NAME = 160                       # characters of a security name (a bulk-deal row)
MAX_QTY = 100_000_000_000            # shares; more than that is a typing error, not a deal
MAX_PRICE = Decimal(10_000_000)      # rupees per share
MAX_VALUE_CR = Decimal(100_000)      # rupees crore: ten times the largest deal India has seen, so only an error exceeds it
CRORE = Decimal(10_000_000)
PAST_DAYS = 400                      # a deal dated before this, or in the future, is not read
MISSING = {"", "-", "--", "na", "n/a", "n.a.", "nil", "null"}


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)
    rejected: int = 0                # rows that could not be read as a deal
    layout: bool = False             # were the columns recognised at all?


def value_cr(quantity: int, price: Decimal) -> Decimal:
    """Deal value in rupees crore, four places, rounded half-up. Exact: no floating point is involved."""
    return (Decimal(quantity) * price / CRORE).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _head(cell) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(cell or "").lower()).strip()


def _columns(cells: list[str]) -> dict[str, int] | None:
    """Which column holds what, from the heading words; None unless the date, symbol, side and quantity are all there."""
    found: dict[str, int] = {}
    for i, raw in enumerate(cells):
        h = _head(raw)
        if h in ("date", "deal date", "trade date", "business date") and "date" not in found:
            found["date"] = i
        elif h in ("symbol", "security symbol", "ticker") and "symbol" not in found:
            found["symbol"] = i
        elif h in ("security name", "company name", "company") and "name" not in found:
            found["name"] = i
        elif "client" in h and "client" not in found:
            found["client"] = i
        elif "buy" in h and "sell" in h and "side" not in found:
            found["side"] = i
        elif (h.startswith("quantity") or h in ("qty", "quantity")) and "qty" not in found:
            found["qty"] = i
        elif "price" in h and "price" not in found:
            found["price"] = i
    return found if all(k in found for k in ("date", "symbol", "side", "qty")) else None


def _day(raw) -> date | None:
    s = re.sub(r"\s+", "", str(raw or ""))
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _side(raw) -> str | None:
    s = str(raw or "").strip().upper()
    return "BUY" if s in ("BUY", "B", "PURCHASE", "BOUGHT") else "SELL" if s in ("SELL", "S", "SOLD") else None


def _whole(raw) -> int | None:
    s = str(raw or "").strip().replace(",", "")
    return int(s.split(".")[0]) if re.fullmatch(r"\d{1,15}(\.0+)?", s) else None


def _price(raw) -> Decimal | None:
    """A rupee price to two places, or None when the file gave none ('-', blank), or something that is not a price."""
    s = str(raw or "").strip().replace(",", "")
    if s.lower() in MISSING or not re.fullmatch(r"\d{1,9}(\.\d{1,6})?", s):
        return None
    p = Decimal(s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return p if 0 < p <= MAX_PRICE else None


def _client(raw) -> str | None:
    c = wf.clean_text(raw, MAX_CLIENT)
    return None if c.lower() in MISSING else c


def parse_blocks(text: str, today: date, kind: str = "block") -> Parsed:
    """Block deals from NSE's daily file. A row that cannot be read as a deal is counted and left out; the rest are kept. The bulk-deal file
    (radar/watchlist_bulk.py) has the same layout, so `kind="bulk"` reads it with the same care: its lines hash under their own name, so a bulk
    deal and a block deal can never collide, and each carries the security name the file prints (a bulk deal is shown market-wide, where no
    stock row is at hand to name it)."""
    out = Parsed()
    reader = csv.reader(io.StringIO((text or "").lstrip("﻿")))
    cols: dict[str, int] | None = None
    seen: dict[tuple, int] = {}
    lo, hi = today - timedelta(days=PAST_DAYS), today + timedelta(days=1)
    for n, cells in enumerate(reader):
        if cols is None:
            if n >= 12:
                break                                   # no heading row near the top: not a file this module can read
            cols = _columns(cells)
            continue
        if not any(c.strip() for c in cells):
            continue
        if len(out.rows) + out.rejected >= MAX_ROWS:
            break
        get = lambda k: cells[cols[k]] if k in cols and cols[k] < len(cells) else ""   # noqa: E731
        sym, day, side, qty = get("symbol").strip().upper(), _day(get("date")), _side(get("side")), _whole(get("qty"))
        if not wf.TICKER_RE.match(sym) or re.fullmatch(r"[0-9]{6}", sym) or day is None or not lo <= day <= hi or side is None or not qty or qty > MAX_QTY:
            out.rejected += 1
            continue
        price = _price(get("price"))
        val = value_cr(qty, price) if price is not None else None
        if val is not None and val > MAX_VALUE_CR:
            out.rejected += 1
            continue
        client = _client(get("client"))
        key = (day.isoformat(), sym, (client or "").casefold(), side, qty, str(price))
        seen[key] = seen.get(key, 0) + 1                  # two identical rows in one file are two entries, so each gets its own hash
        out.rows.append({"ticker": sym, "deal_on": day.isoformat(), "client": client, "side": side, "quantity": qty,
                         "price": float(price) if price is not None else None, "value_cr": float(val) if val is not None else None,
                         "source_hash": wf.source_hash(kind, sym, "|".join(map(str, key)) + f"|{seen[key]}"),
                         **({"name": wf.clean_text(get("name"), MAX_NAME) or None} if kind == "bulk" else {})})
    out.layout = cols is not None
    return out


def fetch(net: Net, today: date, url: str = BLOCK_URL, kind: str = "block") -> tuple[Parsed | None, str]:
    """(parsed file, outcome). Outcome: 'ok'; 'empty' (the file is there and holds no deal); 'missing' (404); 'layout' (a file whose
    columns were not recognised, which is stored as nothing); 'failed' (refused, unreachable or a server fault: ask again later)."""
    r = net.get(url, gap=1.0)
    if r.status == 404:
        return None, "missing"
    if r.status is None or not 200 <= r.status < 300:
        return None, "failed"
    if not r.text.strip():
        return None, "empty"
    parsed = parse_blocks(r.text, today, kind)
    if not parsed.layout:
        return None, "layout"
    return (parsed, "ok") if parsed.rows else (parsed, "empty")


@dataclass
class History:
    rows: list[dict] = field(default_factory=list)
    rejected: int = 0
    asked: int = 0                   # windows asked for
    answered: int = 0                # windows NSE answered with a readable file (an empty one counts)
    unreadable: int = 0              # windows whose answer was a file with no recognisable columns
    refused: bool = False            # NSE said no (403 or 429): nothing more is asked this run


def history_windows(today: date, days: int) -> list[tuple[date, date]]:
    """The calendar windows that cover the last `days` days up to and including today, newest first, each at most HISTORY_WINDOW days.
    Whole days only, so one day's lines are never split between two files."""
    out, end, first = [], today, today - timedelta(days=max(1, days) - 1)
    while end >= first:
        start = max(first, end - timedelta(days=HISTORY_WINDOW - 1))
        out.append((start, end))
        end = start - timedelta(days=1)
    return out


def fetch_history(net: Net, today: date, days: int, kind: str = "block") -> History:
    """Every deal NSE's dated report lists for the last `days` days, read a week at a time through the same polite client as the daily file.
    A window that fails or cannot be read is counted and skipped; a refusal ends the loop. The rows are exactly what parse_blocks makes of
    the daily file (the same hash for the same line), so a day already stored is not stored twice. Nothing is written here."""
    out, seen = History(), {}
    for a, b in history_windows(today, days):
        out.asked += 1
        url = HISTORY_URL.format(kind=kind, a=a.strftime("%d-%m-%Y"), b=b.strftime("%d-%m-%Y"))
        r = net.get(url, gap=HISTORY_GAP, headers={"Referer": HISTORY_REFERER, "Accept": "text/csv,*/*"}, timeout=45)
        if r.status in (403, 429) or "refused earlier" in r.error:      # NSE said no (now, or to an earlier request this run): ask no more
            out.refused = True
            break
        if not r.ok:
            continue
        parsed = parse_blocks(r.text, today, kind)
        if not parsed.layout:
            out.unreadable += 1
            continue
        out.answered += 1
        out.rejected += parsed.rejected
        for row in parsed.rows:
            seen[row["source_hash"]] = row
    out.rows = list(seen.values())
    return out
