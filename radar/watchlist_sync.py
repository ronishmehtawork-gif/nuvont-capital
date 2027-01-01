"""The Team Watchlist's sync. Run by GitHub Actions, never by the page:

    python -m radar.watchlist_sync            every few minutes: prices, filings, news, AI summaries
    python -m radar.watchlist_sync --daily    once a day: the same, with larger budgets, plus the symbol list and clean-up
    python -m radar.watchlist_sync --deals    only NSE's bulk and block deal files, started by the radar on weekday evenings (see below)
    python -m radar.watchlist_sync --history  the one-time load of all-time data for every stock (price history, results
                                              history, a year of exchange announcements); run until nothing is left to do

What it does, in order, for the union of every stock any member (or the desk) watches:
  1. seed the `stocks` table from data/nse_symbols.json when it is empty (daily: refresh it);
  2. prices: Yahoo for main-board stocks, the end-of-day bhavcopy for SME stocks and anything Yahoo could not price;
  3. NSE announcements (one dated request for every company), unless WATCHLIST_NSE_ANNOUNCEMENTS=off;
  4. the stalest Screener pages: fundamentals, sector, BSE announcements, and the price of a BSE-only company;
  5. news: four outlet feeds, then Google News for the stalest companies;
  6. the AI summary of what changed, only for stocks whose sources changed (and only with a GEMINI_API_KEY);
  7. block deals: NSE's daily block-deal file (one small request, after the evening publish; the daily run always asks),
     kept for 180 days; a stock's deals appear in its company view and as a cue on the Desk Overview;
  7b. bulk deals: NSE's daily bulk-deal file (newest session only), same rules, kept 180 days; the daily run for both kinds also reads NSE's
      dated report for the last 35 days, which fills in the week and the month and puts back a session an evening run missed;
      `--deals` is the light job behind both: it does nothing else, asks NSE nothing when the newest session is already stored, and reads the
      dated report only for the days since the newest session it held before (see .github/workflows/watchlist-deals.yml, radar/cadence.deals_due);
  8. daily: delete news and summaries older than 180 days, block and bulk deals older than 180 days, and announcements older than a year.

Price and results history (sql/watchlist_history.sql) is switched on only when the database has its tables: without them
the run behaves exactly as before and says so once. Trading activity (sql/watchlist_volume.sql: volume, traded value in
crore, trades, average price and delivery for the last year of sessions, from NSE's daily files) works the same way: a
stock's row is topped up by the regular run, and the history run loads every stock once. Block deals (sql/watchlist_blocks.sql)
also wait for their table: the regular and daily runs read NSE's block-deal file and keep each deal with its value in crore.

Live quotes from Upstox (radar/upstox_quotes.py) are optional: with the repository secret UPSTOX_ANALYTICS_TOKEN and the broker columns
(sql/watchlist_broker_and_gate.sql) the price step asks Upstox first, in batches of up to 500 instrument keys, and everything it does not
answer for (no token, a refusal, a rate limit, a stock with no Upstox key, a global commodity) is priced from Yahoo and the end-of-day
file exactly as before. `--live` runs only that price step every five minutes while the market is open (see .github/workflows/watchlist-live.yml).

It does nothing, and exits cleanly, when SUPABASE_URL or SUPABASE_SECRET_KEY is not set. A source that fails is
reported and skipped; the others carry on. The log holds counts and host names only: no tickers, no people, no keys.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

from . import cadence
from . import watchlist_activity as wa
from . import watchlist_ai as ai
from . import watchlist_assets as wassets
from . import watchlist_blocks as wb
from . import watchlist_bulk as wk
from . import watchlist_filings as wf
from . import watchlist_history as wh
from . import watchlist_news as wnews
from . import watchlist_profile as wp
from . import upstox_quotes as uq
from . import watchlist_quotes as wq
from .watchlist_net import Net
from .watchlist_store import Store, StoreConfigError, StoreError

IST = timezone(timedelta(hours=5, minutes=30))
SYMBOLS = Path(__file__).resolve().parent.parent / "data" / "nse_symbols.json"
RETENTION_DAYS = 180           # news and AI summaries
ANNOUNCEMENT_DAYS = 365        # exchange announcements are kept for a year, so the page can show older filings
FILINGS_BACKFILL_DAYS = 360
MARKET_DAYS_DAILY = 4   # days of all-company NSE announcements read by the daily run (a regular run reads today only)
MARKET_LOOKBACK = 45    # the daily run also looks this many days back for weekdays whose whole-market read is missing...
MARKET_THIN = 100       # ...a weekday with fewer filings stored than this has not had it (an ordinary one has several hundred)
MARKET_CATCHUP_MAX = 14 # at most this many such days are read in one run, newest first, so a long gap closes over a few days
CHART_MIN_AGE_H = 20           # a stock's price history is reloaded about once a day
MISSING_STREAK = 25            # this many "no such company" answers in a row means Screener is not serving pages
NSE_HOST = "www.nseindia.com"
YAHOO_HOST, SCREENER_HOST, GOOGLE_HOST, GEMINI_HOST = "query1.finance.yahoo.com", "www.screener.in", "news.google.com", "generativelanguage.googleapis.com"
STOCK_COLUMNS = ("ticker,name,exchange,segment,screener_url,bse_code,sector,quote_source,quote_asof,sparkline_json,"
                 "screener_checked_at,news_checked_at,w52_high,w52_low,series,listed_on")
HISTORY_COLUMNS = ",screener_company_id,history_checked_at"
BROKER_COLUMNS = ",upstox_key,bse_symbol"            # sql/watchlist_broker_and_gate.sql: the Upstox key of a stock and its BSE symbol
BROKER_PROBE = "ticker,upstox_key,bse_symbol,upper_circuit,lower_circuit,vwap"
MULTI_COLUMNS = ",asset_class,board,unit_label"      # sql/watchlist_multi_asset.sql: what kind of instrument a row is, its board, its price unit
UPSTOX_FRESH_MIN = 4          # an Upstox quote struck within this many minutes is left alone (the live job asks every five)
UPSTOX_SKIP_YAHOO_MIN = 10    # and one this recent is better than anything Yahoo, about 15 minutes behind, would add
LIVE_EVERY_S = 300            # the live job's rhythm while the market is open
LIVE_MAX_S = 20_700           # a live job stops after five hours and 45 minutes (a job may run six); the radar starts the next one
LIVE_FROM, LIVE_TO = dtime(9, 14), dtime(15, 40)    # IST: from just before the open to just after the close (the last round brings in the closing price)
ACTIVE_DAYS = 2               # a regular run revisits only stocks with a filing or headline published this recently
FIRST_BRIEFS_MAX = 5          # a regular run writes at most this many FIRST briefs (stocks that have none), so adding many stocks never stalls it
FIRST_LOOK_MAX = 15           # and reads the filings and headlines of at most this many such stocks, the rest wait for a later run
FIRST_NEWS_DAYS = 90          # the first news search for a stock reaches back over the whole review period
ACTIVITY_STALE_DAYS = 28      # the history run tops up a stock nobody watches only when its activity is this old
PROFILE_STALE_DAYS = 40       # a stock's profile (shareholding changes each quarter) is read again when it is this old
SCHEDULES_STALE_DAYS = 90     # a watched stock's balance sheet breakdowns (up to four more Screener requests) are read again when this old, or when a newer year is on the sheet
HOLDERS_STALE_DAYS = 80       # a stock's named holders (up to five more Screener requests) are read again when this old, or when its table moves on
ACTIVITY_BATCH = 40           # rows per write: each carries a year of sessions
BLOCKS_AFTER = dtime(18, 30)  # NSE publishes the day's block and bulk deals after the close; a regular run asks only from here on
BLOCK_DELETE_CHUNK = 50       # hashes per delete request


@dataclass(frozen=True)
class Plan:
    """How much one run may do."""
    daily: bool
    nse_days: int          # how many days back the NSE announcements question reaches
    screener_s: int        # seconds spent on Screener pages
    screener_min_age_h: int  # a page looked at more recently than this is left alone
    google_max: int        # Google News searches
    google_min_age_h: int
    ai_max: int            # AI summaries
    history_s: int = 0     # seconds the all-time backfill may run; 0 means this is not a history run
    activity_files: int = 0  # NSE daily files one run may read for trading activity
    activity_s: int = 0      # and the seconds it may spend on them
    blocks: bool = False     # read NSE's block-deal file (the history run does not)
    bulk: bool = False       # and NSE's bulk-deal file (the history run does not)
    profile_s: int = 0       # seconds a history run may spend filling company profiles (book value, shareholding, balance sheet, cash flow)
    holders_s: int = 0       # seconds a history run may spend filling named shareholders (promoter entities, named funds, marquee holders)
    live_s: int = 0          # a live-quotes run: seconds it may keep asking for prices every five minutes; 0 means this is not one
    deals: bool = False      # a deals-only run: the two deal files and nothing else (no prices, filings, news, summaries or clean-up)


REGULAR = Plan(daily=False, nse_days=2, screener_s=150, screener_min_age_h=4, google_max=25, google_min_age_h=3, ai_max=40, activity_files=4, activity_s=120, blocks=True, bulk=True)
DAILY = Plan(daily=True, nse_days=4, screener_s=900, screener_min_age_h=0, google_max=150, google_min_age_h=0, ai_max=120, activity_files=80, activity_s=900, blocks=True, bulk=True)
LIVE = Plan(daily=False, nse_days=0, screener_s=0, screener_min_age_h=4, google_max=0, google_min_age_h=0, ai_max=0, live_s=LIVE_MAX_S)
DEALS = Plan(daily=False, nse_days=0, screener_s=0, screener_min_age_h=4, google_max=0, google_min_age_h=0, ai_max=0, blocks=True, bulk=True, deals=True)
HISTORY = Plan(daily=False, nse_days=2, screener_s=0, screener_min_age_h=4, google_max=0, google_min_age_h=0, ai_max=0, history_s=19_500,
               activity_files=300, activity_s=3_000, profile_s=1_800, holders_s=1_200)


class Abort(Exception):
    """Supabase refused our key. Nothing else this run could do would work either."""


class Budget:
    def __init__(self, seconds: float, clock=time.monotonic):
        self._clock, self._end = clock, clock() + seconds

    def has(self, seconds: float = 0) -> bool:
        return self._end - self._clock() > seconds


def _ts(iso) -> datetime | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _age_hours(iso, now: datetime) -> float:
    t = _ts(iso)
    return 1e9 if t is None else (now - t).total_seconds() / 3600


def last_close(now: datetime) -> datetime:
    """The most recent 15:30 IST close of a weekday, not after `now`."""
    t = now.astimezone(IST)
    day = t.date()
    if t.weekday() >= 5 or t.time() < dtime(15, 30):
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime(day.year, day.month, day.day, 15, 30, tzinfo=IST)


def is_small(stock: dict) -> bool:
    """An SME stock: on NSE's SME platform, or on BSE's (its board says so)."""
    return stock.get("segment") == "S" or (stock.get("exchange") == "BSE" and stock.get("board") == "SME")


def session_start(now: datetime) -> datetime:
    """When the current trading session began (09:15 IST on a weekday), or the latest one's, when the market is shut."""
    t = now.astimezone(IST)
    if t.weekday() < 5 and t.time() >= dtime(9, 15):
        return t.replace(hour=9, minute=15, second=0, microsecond=0)
    return last_close(now).replace(hour=9, minute=15)


def has_session_price(stock: dict, now: datetime) -> bool:
    """Does the stock already hold an Upstox or Yahoo price from the current (or latest) session? Screener's page figure, which carries
    no day range, VWAP or volume, never replaces one."""
    asof = _ts(stock.get("quote_asof"))
    return stock.get("quote_source") in ("upstox", "yahoo") and asof is not None and asof >= session_start(now)


def yahoo_due(stock: dict, now: datetime) -> bool:
    """Does this stock need a fresh Yahoo price? Every few minutes while the market is open; after the close,
    only until the closing price is in. An SME stock is asked about only while it has no price from the latest session:
    one that already holds that session's official close, or a Yahoo price from it, is left alone. A live Upstox quote this recent
    (or, after the close, the session's final one) is better than anything Yahoo has, so Yahoo is not asked."""
    if uq.fresh(stock, now, UPSTOX_SKIP_YAHOO_MIN):
        return False
    asof = _ts(stock.get("quote_asof"))
    if is_small(stock):
        return _sme_yahoo_due(stock, asof, now)
    if asof is None or stock.get("quote_source") != "yahoo":
        return True
    if cadence.session_open(now):
        return now - asof >= timedelta(minutes=5)
    return asof < last_close(now) - timedelta(seconds=90)


def _sme_yahoo_due(stock: dict, asof: datetime | None, now: datetime) -> bool:
    if asof is None or stock.get("quote_source") not in ("yahoo", "bhavcopy"):
        return True
    close = last_close(now)
    if stock.get("quote_source") == "bhavcopy":
        return asof < close - timedelta(seconds=90)      # the latest session's end-of-day price is already in
    if cadence.session_open(now):
        return asof.astimezone(IST).date() != now.astimezone(IST).date() or now - asof >= timedelta(minutes=5)
    return asof.astimezone(IST).date() < close.date()     # a Yahoo price from the last session is final once the market is shut


def seed_rows(data: dict, board: bool = False) -> list[dict]:
    """`stocks` rows from the NSE symbol list. A symbol the table could not hold is skipped, never allowed to sink the batch:
    six digits would be read as a BSE code, and the table's rule forbids that on an NSE row. With `board` the row also says which NSE board it
    trades on (MAIN or SME), for a database that has the column."""
    rows, seen = [], set()
    for seg in ("M", "S"):
        block = (data.get("seg") or {}).get(seg) or {}
        for r in block.get("rows") or []:
            if not isinstance(r, dict):
                continue
            ticker = str(r.get("s") or "").strip().upper()
            name = wf.clean_text(r.get("n"), 160)
            if not wf.TICKER_RE.match(ticker) or re.fullmatch(r"[0-9]{6}", ticker) or ticker in seen or not name:
                continue
            seen.add(ticker)
            row = {"ticker": ticker, "exchange": "NSE", "name": name, "segment": seg}
            if board:
                row["board"] = "SME" if seg == "S" else "MAIN"
            series = str(r.get("se") or "").strip().upper()
            if re.fullmatch(r"[A-Z0-9]{1,4}", series):
                row["series"] = series
            try:
                row["listed_on"] = date.fromisoformat(str(r.get("ls") or "")).isoformat()
            except ValueError:
                pass
            rows.append(row)
    return rows


def base(stock: dict) -> dict:
    """The columns every `stocks` row we send must carry. The database checks a row's NOT NULL and CHECK rules before it
    notices the row already exists, so a price-only update would be refused (no name) or rejected (a BSE-only company
    arriving as exchange NSE, or an index arriving as an equity)."""
    return {"ticker": stock["ticker"], "name": stock["name"], "exchange": stock["exchange"], "segment": stock["segment"],
            **wassets.base_columns(stock)}      # an index or a commodity must say so on every write, or the table reads it as an equity


class Sync:
    def __init__(self, store: Store, net: Net, now: datetime, plan: Plan, env: dict, clock=time.monotonic, sleep=time.sleep):
        self.store, self.net, self.now, self.plan, self.clock, self.sleep = store, net, now, plan, clock, sleep
        self.now0, self.t0 = now, clock()
        self.nse_on = (env.get("WATCHLIST_NSE_ANNOUNCEMENTS") or "").strip().lower() != "off"
        self.gemini_key = (env.get("GEMINI_API_KEY") or "").strip()
        model = (env.get("GEMINI_MODEL") or "").strip() or ai.MODEL
        self.model = model if ai.MODEL_RE.match(model) else ai.MODEL
        self.history_on = False
        self.assets_on = False            # the database has asset_class, board and unit_label (sql/watchlist_multi_asset.sql)
        self.profile_on = False
        self.holders_off = False          # set when Screener stops answering the named-holder questions, so the rest of the run does not keep asking
        self._holders_missing = 0         # companies in a row it had no investor answer for
        self._holders_proven = False      # some company's holders have been read this run, so Screener is answering and a "lists none" is believable
        self.activity_on = False
        self.blocks_on = False
        self.bulk_on = False
        self.catchup: dict[str, int] = {}   # a deals-only run: per table, how many days back the dated report is read (0 or absent: not at all)
        self._bhav_days: dict[date, dict] = {}   # the end-of-day file the price step has already read, for the activity step
        self.columns = STOCK_COLUMNS
        self.broker_on = False            # the database has upstox_key, bse_symbol and the circuit columns (sql/watchlist_broker_and_gate.sql)
        self.upstox: uq.Upstox | None = None
        self._uc: uq.Upstox | None = None  # the client, ready once the secret is set; it is switched on when the database has the columns
        token = (env.get("UPSTOX_ANALYTICS_TOKEN") or "").strip()
        if token:
            try:
                self._uc = uq.Upstox(token, net, warn=self.warn)
            except ValueError:
                self.warn("UPSTOX_ANALYTICS_TOKEN does not look like an access token; Upstox is not used and Yahoo prices everything")
        self._bench_refused_noted = False
        try:
            self.filings_days = min(400, max(30, int((env.get("WATCHLIST_FILINGS_DAYS") or "").strip() or FILINGS_BACKFILL_DAYS)))
        except ValueError:
            self.filings_days = FILINGS_BACKFILL_DAYS
        self.count: Counter = Counter()
        self.iso = now.astimezone(timezone.utc).isoformat(timespec="seconds")
        self.today = now.astimezone(IST).date()

    # -- helpers ------------------------------------------------------------------------------------------------
    def note(self, key: str, n: int = 1) -> None:
        self.count[key] += n

    def warn(self, text: str) -> None:
        print(f"::warning::{text}")

    def put(self, table: str, rows: list[dict], on_conflict: str, ignore: bool = False) -> int:
        """Write rows. If the database rejects the batch for what is in it, write the rows one by one so a single bad row
        costs only itself. A refused key stops the run; an outage is passed up to the step."""
        if not rows:
            return 0
        try:
            self.store.upsert(table, rows, on_conflict, ignore_duplicates=ignore)
            return len(rows)
        except StoreError as e:
            self._escalate(e)
        done = 0
        for r in rows:
            try:
                self.store.upsert(table, [r], on_conflict, ignore_duplicates=ignore)
                done += 1
            except StoreError as e:
                self._escalate(e)
                self.note("rows_rejected")
        return done

    @staticmethod
    def _apply(stock: dict, changes: dict) -> dict:
        """The row to write for a stock, and the in-memory record brought up to date with it, so a later step in the same
        run never writes back a name or a price an earlier step has just replaced."""
        row = {**base(stock), **changes}
        stock.update(row)
        return row

    def _plain(self, stock: dict, row: dict) -> dict:
        """A price from Yahoo, the exchange's file or Screener replaces an Upstox quote: the VWAP and circuit band were struck for the old
        price, so they are cleared with it (the page shows them only beside an Upstox price in any case)."""
        if self.broker_on and stock.get("quote_source") == "upstox":
            row.update(vwap=None, upper_circuit=None, lower_circuit=None)
        return row

    @staticmethod
    def _escalate(e: StoreError) -> None:
        if e.status in (401, 403):
            raise Abort("Supabase refused the secret key (HTTP %s). Check the SUPABASE_SECRET_KEY secret." % e.status)
        if e.status is None or e.status == 429 or e.status >= 500:
            raise e

    def step(self, name: str, fn, *args) -> None:
        try:
            fn(*args)
        except Abort:
            raise
        except StoreError as e:
            self.note("steps_failed")
            self.warn(f"{name}: the database did not take it ({e})")
        except Exception as e:  # one source failing must not stop the others; the type is enough to diagnose
            self.note("steps_failed")
            self.warn(f"{name}: failed ({type(e).__name__})")

    # -- steps --------------------------------------------------------------------------------------------------
    def seed(self) -> None:
        if not self.plan.daily and self.store.has_rows("stocks", "ticker"):
            return
        try:
            data = json.loads(SYMBOLS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.warn("the NSE symbol list could not be read; the stock search will be empty until it can")
            return
        self.note("seeded", self.put("stocks", seed_rows(data, self.assets_on), "ticker"))

    def probe_assets(self) -> None:
        """Indices, commodities and the board of each stock are switched on only when the database has their columns, so a run before
        sql/watchlist_multi_asset.sql has been applied carries on exactly as it always did. The daily run says so once."""
        try:
            self.store.has_rows("stocks", "ticker" + MULTI_COLUMNS)
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("assets_off")
                if self.plan.daily:
                    self.warn("indices, commodities and boards are off: the database does not have their columns yet (run sql/watchlist_multi_asset.sql in Supabase)")
                return
            raise
        self.assets_on = True
        self.columns = STOCK_COLUMNS + MULTI_COLUMNS

    def probe_broker(self) -> None:
        """Upstox keys, BSE symbols and the Yahoo .BO fallback for BSE stocks are switched on only when the database has the columns, so a
        run before sql/watchlist_broker_and_gate.sql has been applied carries on exactly as it always did."""
        try:
            self.store.has_rows("stocks", BROKER_PROBE)
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("broker_off")
                if self._uc is not None or self.plan.daily:
                    self.warn("Upstox keys and BSE symbols are off: the database does not have their columns yet (run sql/watchlist_broker_and_gate.sql in Supabase)")
                return
            raise
        self.broker_on = True
        self.columns += BROKER_COLUMNS
        self.upstox = self._uc

    def probe_history(self) -> None:
        """Turn the history work on only when the database has what it needs, so a sync that runs before the SQL file has
        been applied carries on exactly as it always did."""
        try:
            self.store.has_rows("stock_history", "ticker")
            self.store.has_rows("stock_financials", "ticker")
            self.store.has_rows("stocks", "ticker" + HISTORY_COLUMNS + ",filings_history_at")
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("history_off")
                self.warn("price and results history is off: the database does not have its tables yet (run sql/watchlist_history.sql in Supabase)")
                return
            raise
        self.history_on = True
        self.columns = STOCK_COLUMNS + HISTORY_COLUMNS + (MULTI_COLUMNS if self.assets_on else "")

    def probe_activity(self) -> None:
        """Trading activity is switched on only when its table exists, so a run before sql/watchlist_volume.sql has been
        applied carries on exactly as it always did. The daily and history runs say so; the frequent ones stay quiet."""
        try:
            self.store.has_rows("stock_activity", "ticker,through_on")
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("activity_off")
                if self.plan.daily or self.plan.history_s:
                    self.warn("trading activity is off: the database does not have its table yet (run sql/watchlist_volume.sql in Supabase)")
                return
            raise
        self.activity_on = True

    def probe_blocks(self) -> None:
        """Block deals are switched on only when their table exists, so a run before sql/watchlist_blocks.sql has been applied
        carries on exactly as it always did. The daily run says so once; the frequent ones stay quiet."""
        self.blocks_on = self._probe_deals(self.plan.blocks, "block_deals", "blocks", "block deals", "sql/watchlist_blocks.sql")

    def probe_bulk(self) -> None:
        """Bulk deals the same way: on only when sql/watchlist_bulk.sql has been applied."""
        self.bulk_on = self._probe_deals(self.plan.bulk, "bulk_deals", "bulk", "bulk deals", "sql/watchlist_bulk.sql")

    def _probe_deals(self, wanted: bool, table: str, label: str, words: str, sql: str) -> bool:
        if not wanted:
            return False
        try:
            self.store.has_rows(table, "ticker")
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note(label + "_off")
                if self.plan.daily:
                    self.warn(f"{words} are off: the database does not have their table yet (run {sql} in Supabase)")
                return False
            raise
        return True

    def watched(self) -> list[dict]:
        items = self.store.select("watchlist_items", {"select": "ticker"})
        tickers = {i["ticker"] for i in items if isinstance(i.get("ticker"), str)}
        self.note("stocks_watched", len(tickers))
        if not tickers:
            return []
        try:
            return self.store.select_in("stocks", "ticker", tickers, {"select": self.columns})
        except StoreError as e:
            if e.status != 400 or ",listed_on" not in self.columns:
                raise
            # A database without the listing-date column still gets everything else; only the recent-IPO window is lost.
            self.columns = self.columns.replace(",listed_on", "")
            self.note("listing_dates_unavailable")
            return self.store.select_in("stocks", "ticker", tickers, {"select": self.columns})

    def _yahoo_quote(self, s: dict) -> dict | None:
        """Yahoo's price for one stock, or None. An NSE stock is tried under each of its Yahoo names (an SME stock as SYMBOL-SM.NS, then
        SYMBOL.NS); a BSE stock as BSESYMBOL.BO, then SCRIPCODE.BO. An SME price counts only when it is from today's session: an older
        one is no better than the end-of-day file (NSE) or Screener's figure (BSE), so that is used."""
        small = is_small(s)
        if s["exchange"] == "BSE":
            names, suffix = wq.yahoo_bse_names(s.get("bse_symbol") if self.broker_on else None, s.get("bse_code") or s["ticker"]), ".BO"
        else:
            names, suffix = wq.yahoo_names(s["ticker"], s.get("segment"), s.get("series")), ".NS"
        for name in names:
            if YAHOO_HOST in self.net.refused:
                break
            q = wq.fetch_yahoo(self.net, name, suffix)
            if q is not None and (not small or wq.is_today(q, self.now)):
                return q
        return None

    def _upstox_round(self, items: list[dict]) -> dict[str, dict]:
        """{ticker: Upstox quote} for the stocks in `items` that Upstox answered for: one request per 500 keys. Empty when there is no
        token, the database lacks the columns, Upstox refused the token or is rate-limiting, or none of the stocks has an Upstox key; the
        callers then price the stocks from Yahoo."""
        up = self.upstox
        if up is None or not up.on:
            return {}
        keys = {s["upstox_key"]: s for s in items if isinstance(s.get("upstox_key"), str) and s["upstox_key"]}
        if not keys:
            return {}
        got = up.quotes(list(keys))
        out: dict[str, dict] = {}
        for key, s in keys.items():
            for c in uq.candidates(key, s):
                if c in got:
                    out[s["ticker"]] = got[c]
                    break
        self.note("upstox_quoted", len(out))
        for k, v in up.count.items():            # the client's own tally, running for the whole run
            self.count[k] = v
        return out

    def quotes(self, stocks: list[dict]) -> None:
        rows, fallback = [], []
        listed = [s for s in stocks if s["segment"] in ("M", "S", "B") and not wassets.is_bench(s)]
        live = self._upstox_round([s for s in listed if not uq.fresh(s, self.now, UPSTOX_FRESH_MIN)])
        for i, s in enumerate(listed):
            q = live.get(s["ticker"])
            if q is not None:
                rows.append(self._apply(s, uq.to_row(s, q, self.now)))
                self.note("quotes_upstox")
                continue
            if not yahoo_due(s, self.now):
                continue
            if YAHOO_HOST in self.net.refused:
                fallback.extend(x for x in listed[i:] if x["ticker"] not in live and yahoo_due(x, self.now))
                break
            q = self._yahoo_quote(s)
            if q is None:
                fallback.append(s)
                self.note("quotes_sme_eod" if is_small(s) else "quotes_yahoo_missing")
                continue
            rows.append(self._apply(s, self._plain(s, wq.to_row(s["ticker"], q))))
            self.note("quotes_yahoo_sme" if is_small(s) else "quotes_yahoo")
        eod = [s for s in fallback if s["exchange"] == "NSE"]          # the end-of-day file is NSE's; a BSE-only stock falls back to Screener's price
        if eod and wq.bhav_needed(eod, self.now):
            got = wq.fetch_bhav(self.net, self.now)
            if got:
                day, table = got
                self._bhav_days = {day: table}
                for s in eod:
                    row = table.get(s["ticker"])
                    q = wq.quote_from_bhav(row, day, s.get("sparkline_json"), s.get("quote_asof")) if row else None
                    old = _ts(s.get("quote_asof"))
                    if q and (old is None or q["asof"] > old):
                        rows.append(self._apply(s, self._plain(s, wq.to_row(s["ticker"], q))))
                        self.note("quotes_bhavcopy")
            else:
                self.note("bhavcopy_missing")
        self.put("stocks", rows, "ticker")

    # -- indices and commodities: quotes every few minutes, a year of closes about once a day, whoever watches them ------
    def benchmarks(self) -> None:
        """Quote the 28 indices and commodities from Yahoo's chart feed (about 15 minutes behind the market). Each is looked at when its
        figure is due (every few minutes while the Indian market is open) and its year of daily closes is reloaded about once a day, for the
        chart, the 52-week range, the moving averages and the pivot levels. They are priced whether or not anyone watches them, so the
        Desk's header strip is always current; nothing here touches a watchlist. A refused or unreadable answer leaves the old figure."""
        if not self.assets_on:
            return
        cols = ("ticker,name,exchange,segment,asset_class,unit_label,quote_source,quote_asof,sparkline_json"
                + (",history_checked_at" if self.history_on else "") + (",upstox_key" if self.broker_on else ""))
        have = {r["ticker"]: r for r in self.store.select_in("stocks", "ticker", [a.ticker for a in wassets.CATALOG], {"select": cols})}
        heal = [r for r in wassets.rows() if r["ticker"] not in have or wassets.differs(have[r["ticker"]])]
        heal = [{**r, "unit_label": (have.get(r["ticker"]) or {}).get("unit_label")} if (have.get(r["ticker"]) or {}).get("unit_label") in wassets.allowed_units(r["ticker"]) else r for r in heal]
        if heal:
            self.note("bench_identity", self.put("stocks", heal, "ticker"))
            for r in heal:
                have[r["ticker"]] = {**have.get(r["ticker"], {}), **r}
        # An index that has an Upstox key is quoted from Upstox when the token works, in the same batch as the equities. So is each commodity that
        # trades on MCX and has a front-month contract key (wassets.MCX): its quote is then in rupees per the contract's unit and its row says so.
        # Brent and Soybean, and any commodity without a key, stay on Yahoo's US-dollar futures. Yahoo still brings the year of closes about once a
        # day, for the chart, the 52-week range and the technicals, which stay in US dollars (the page says so beside a rupee quote).
        mcx = lambda a, u=True: wassets.MCX[a.ticker][1] if u and a.ticker in wassets.MCX else None   # noqa: E731
        ups = self._upstox_round([have[a.ticker] for a in wassets.CATALOG if (a.kind == "INDEX" or a.ticker in wassets.MCX)
                                  and not uq.fresh(have[a.ticker], self.now, UPSTOX_FRESH_MIN, a.ticker in wassets.MCX)])
        rows, history = [], []
        for a in wassets.CATALOG:
            cur = have[a.ticker]
            u = ups.get(a.ticker)
            if u is None and not wassets.quote_due(cur, self.now):
                continue
            long = self.history_on and wassets.history_due({"checked_at": cur.get("history_checked_at")}, self.now)
            if u is not None and not long:
                rows.append(self._apply(cur, uq.to_row(cur, u, self.now, bench=True, unit=mcx(a))))
                self.note("bench_upstox")
                continue
            if YAHOO_HOST in self.net.refused:
                if u is not None:
                    row = self._apply(cur, uq.to_row(cur, u, self.now, bench=True, unit=mcx(a)))
                    self.note("bench_upstox")
                    if long and self._bench_history_from_upstox(a, cur, row, history):
                        self.note("bench_history_upstox")
                    rows.append(row)
                elif not self._bench_refused_noted:
                    self._bench_refused_noted = True
                    self.note("bench_refused")
                continue
            got = wassets.fetch(self.net, a.ticker, long)
            if got is None:
                if u is not None:                      # Yahoo did not answer, but the quote did: a year of closes comes from Upstox when it can
                    row = self._apply(cur, uq.to_row(cur, u, self.now, bench=True, unit=mcx(a)))
                    self.note("bench_upstox")
                    if long and self._bench_history_from_upstox(a, cur, row, history):
                        self.note("bench_history_upstox")
                    rows.append(row)
                else:
                    row = self._apply(cur, {})
                    if long and self._bench_history_from_upstox(a, cur, row, history):    # Upstox's quote was fresh, so only the year of closes is missing
                        self.note("bench_history_upstox")
                        rows.append(row)
                    else:
                        self.note("bench_failed")
                continue
            q = got["quote"]
            old = _ts(cur.get("quote_asof"))
            if u is None and old is not None and q["asof"] < old:
                self.note("bench_older")           # the feed answered with something older than what is stored: keep the stored figure
                continue
            row = self._apply(cur, uq.to_row(cur, u, self.now, bench=True, unit=mcx(a)) if u is not None
                              else {**self._plain(cur, wq.to_row(a.ticker, q)), "unit_label": a.unit})      # a Yahoo quote is in the list's own unit
            if u is not None:
                self.note("bench_upstox")
            if long:
                cols_h = wassets.history_columns(got["bars"], got.get("range"))
                if cols_h:
                    history.append(wh.history_row(a.ticker, cols_h, self.iso))
                    row["history_checked_at"] = self.iso
                elif self._bench_history_from_upstox(a, cur, row, history):      # Yahoo's chart had too few days: Upstox is the second source
                    self.note("bench_history_upstox")
            rows.append(row)
        self.note("bench_quotes", self.put("stocks", rows, "ticker"))
        if history:
            self.note("bench_history", self.put("stock_history", history, "ticker"))

    def _bench_history_from_upstox(self, a, cur: dict, row: dict, history: list[dict]) -> bool:
        """A year of daily closes for an index from Upstox, for the one that Yahoo has no usable chart for. Adds the history row and stamps the
        stock row, and says whether it did. Upstox being off, refusing, or answering with too few days leaves everything as it was. Only an
        index asks: a commodity's chart stays the US-dollar series from Yahoo, which an Indian-rupee contract's candles would not match."""
        up = self.upstox
        key = cur.get("upstox_key")
        if up is None or not up.on or a.kind != "INDEX" or not isinstance(key, str) or not key:
            return False
        bars = up.daily_bars(key, self.now.astimezone(IST).date())
        if not bars:
            return False
        cols_h = wassets.history_columns([(d, c) for d, c, _h, _l in bars], {d: (h, lo) for d, _c, h, lo in bars})
        if not cols_h:
            return False
        history.append(wh.history_row(a.ticker, cols_h, self.iso))
        row["history_checked_at"] = self.iso
        for k, v in up.count.items():
            self.count[k] = v
        return True

    def activity(self, stocks: list[dict]) -> None:
        """Top up the watched stocks' activity with the sessions published since their last one. A stock with no row yet
        needs a whole year, not a few days, so it waits for the history run."""
        if not self.activity_on or not self.plan.activity_files:
            return
        newest = wq.newest_published(self.now)
        tickers = [s["ticker"] for s in stocks if s.get("exchange") == "NSE"]
        if not tickers:
            return
        rows = self.store.select_in("stock_activity", "ticker", tickers, {"select": "ticker,through_on"})
        start = {r["ticker"]: d + timedelta(days=1) for r in rows if (d := wa.iso_day(r.get("through_on"))) and d < newest}
        if start:
            budget = Budget(self.plan.activity_s, self.clock)
            self._activity_load(sorted(start), start, set(start), newest, self.plan.activity_files, budget.has)

    def activity_backfill(self, budget: Budget) -> None:
        """Every NSE stock's last year of activity, once, from NSE's daily files (about 260 requests for all of them). Also
        tops up a stock nobody watches when its row has fallen ACTIVITY_STALE_DAYS behind, and finishes a load a shorter
        run left half done. Stocks are marked by the session they were read up to, so a cut-short run just carries on."""
        if not self.activity_on:
            return
        newest = wq.newest_published(self.now)
        try:
            universe = self.store.select("stocks", {"select": "ticker,exchange,listed_on"})
        except StoreError as e:
            if e.status != 400:
                raise
            universe = self.store.select("stocks", {"select": "ticker,exchange"})   # no listing dates: the whole window for everyone
        have = {r["ticker"]: wa.iso_day(r.get("through_on")) for r in self.store.select("stock_activity", {"select": "ticker,through_on"})}
        window = newest - timedelta(days=wa.WINDOW_DAYS)
        stale = newest - timedelta(days=ACTIVITY_STALE_DAYS)
        start: dict[str, date] = {}
        existing: set[str] = set()
        for s in universe:
            t = s.get("ticker")
            if not isinstance(t, str) or s.get("exchange") != "NSE":
                continue
            done = have.get(t)
            if done is None:
                listed = wa.iso_day(s.get("listed_on"))
                start[t] = max(window, listed) if listed else window
            elif done < stale:
                start[t] = done + timedelta(days=1)
                existing.add(t)
        start = {t: d for t, d in start.items() if d <= newest}
        self.note("activity_todo", len(start))
        if not start:
            return
        mine = Budget(self.plan.activity_s, self.clock)
        self._activity_load(sorted(start), start, existing, newest, self.plan.activity_files, lambda sec: budget.has(sec) and mine.has(sec))

    def _activity_load(self, tickers: list[str], start: dict[str, date], existing: set[str], newest: date, max_files: int, has) -> None:
        """Read NSE's daily files from the earliest starting day up to `newest` (at most `max_files`, oldest first) and fold
        each stock's sessions into its row. A weekday with no file is skipped only when a later file exists (a holiday); a
        refusal or a fault stops the run at that day, so no day is ever skipped by mistake. A stock is marked read up to the
        last file that was read, whether or not it traded that day."""
        if not start:
            return
        wanted: dict[str, list[tuple[date, dict]]] = {t: [] for t in tickers}
        last_ok: date | None = None
        for day in wa.weekdays(min(start.values()), newest)[:max_files]:
            if not has(wf.NSE_GAP + 30) or wa.BHAV_HOST in self.net.refused:
                break
            table = self._bhav_days.get(day)
            outcome = "ok"
            if table is None:
                table, outcome = wa.fetch_day(self.net, day)
            if outcome == "failed":
                self.note("activity_days_failed")
                break
            if outcome == "missing":
                self.note("activity_days_missing")
                continue
            self.note("activity_days")
            last_ok = day
            for t in tickers:
                if start[t] <= day:
                    rec = wa.record(table.get(t))
                    if rec:
                        wanted[t].append((day, rec))
        if last_ok is None:
            return
        ready = [t for t in tickers if start[t] <= last_ok]
        old: dict[str, dict | None] = {}
        keep = sorted(t for t in ready if t in existing)
        if keep:
            for r in self.store.select_in("stock_activity", "ticker", keep, {"select": "ticker,sessions"}):
                old[r["ticker"]] = wa.parse_sessions(r.get("sessions"))
        rows = [wa.row_for(t, wa.merge(old.get(t), wanted[t]), last_ok, self.iso) for t in ready]
        for i in range(0, len(rows), ACTIVITY_BATCH):
            self.note("activity_rows", self.put("stock_activity", rows[i:i + ACTIVITY_BATCH], "ticker"))

    # -- block deals and bulk deals: NSE's daily files, market-wide, kept for 180 days ------------------------------------------------
    def blocks(self) -> None:
        """Read NSE's block-deal file and keep each deal whose symbol is a stock we hold. One small request. A regular run asks
        only after the evening publish and only while it does not yet hold the newest session's deals; the daily run always asks,
        which is how a later revision of a day's deals is picked up. A refusal or a fault changes nothing and is tried again later."""
        self._deal_file(self.blocks_on, "block_deals", "blocks", "block deals", wb.fetch)
        self._deal_history(self.blocks_on, "block_deals", "blocks", "block deals", lambda net, today, days: wb.fetch_history(net, today, days, "block"))

    def bulk(self) -> None:
        """The same for NSE's bulk-deal file, which holds the newest session only: read once a day after the close, and every row kept
        with the security name the file prints. The daily run then also reads NSE's dated report for the last wk.HISTORY_DAYS days, which is how
        the week and the month are filled in, and how a session an evening run missed is put back."""
        self._deal_file(self.bulk_on, "bulk_deals", "bulk", "bulk deals", wk.fetch)
        self._deal_history(self.bulk_on, "bulk_deals", "bulk", "bulk deals", wk.fetch_history)

    def _deal_file(self, on: bool, table: str, label: str, words: str, fetch) -> None:
        if not on:
            return
        t = self.now.astimezone(IST)
        if not self.plan.daily and t.time() < BLOCKS_AFTER:
            return
        held = self.store.select(table, {"select": "deal_on", "order": "deal_on.desc", "limit": 1})
        have = wa.iso_day(held[0].get("deal_on")) if held else None
        if not self.plan.daily and have is not None and have >= wq.newest_published(self.now):
            self.note(label + "_current")
            return
        parsed, outcome = fetch(self.net, self.today)
        self.note(label + "_" + outcome)
        if outcome == "layout":
            self.warn(f"{words}: the file's columns were not recognised, so nothing was stored")
            return
        if parsed is None or not parsed.rows:
            return
        self._keep_deals(table, label, parsed.rows, parsed.rejected)
        if self.plan.deals:
            self.catchup[table] = self._catchup_days(have, parsed.rows)

    def _catchup_days(self, have, rows: list[dict]) -> int:
        """A deals-only run reads NSE's dated report only to put back sessions it can see are missing: how many days back it must look, or 0.
        The daily file lists one session; if the newest session held before it was the weekday before, nothing lies between and nothing is asked
        (a weekend is not a gap). A weekday in between (a missed evening, or a market holiday, which costs one small request) or an empty table
        reads from the day after the newest session held, at most wk.HISTORY_DAYS back."""
        newest = max((wa.iso_day(r["deal_on"]) for r in rows if wa.iso_day(r["deal_on"])), default=None)
        if newest is None:
            return 0
        if have is None:
            return wb.HISTORY_DAYS
        between = [have + timedelta(days=i) for i in range(1, (newest - have).days)]
        if not any(d.weekday() < 5 for d in between):
            return 0
        return min(wb.HISTORY_DAYS, (self.today - have).days + 1)

    def _deal_history(self, on: bool, table: str, label: str, words: str, fetch) -> None:
        """NSE's daily file holds the newest session only, so on its own it can never fill a week or a month, and a session an evening run
        missed would be gone for good. The daily run therefore also reads NSE's dated report for the last few weeks and keeps every line it
        lists that is not stored yet (a line already stored has the same hash and adds nothing; a revised day is corrected as for the daily file).
        A deals-only run reads it only for a gap it found (see _catchup_days). A refusal or an unreadable answer changes nothing and is tried again
        by the next daily run."""
        days = wb.HISTORY_DAYS if self.plan.daily else self.catchup.get(table, 0) if self.plan.deals else 0
        if not on or not days:
            return
        h = fetch(self.net, self.today, days)
        self.note(label + "_history_windows", h.asked)
        self.note(label + "_history_answered", h.answered)
        if h.refused:
            self.note(label + "_history_refused")
            self.warn(f"{words}: NSE's dated report refused the request, so earlier sessions were not checked this run")
        elif h.answered < h.asked:
            self.warn(f"{words}: NSE's dated report answered {h.answered} of {h.asked} requests ({h.unreadable} unreadable), so some earlier sessions were not checked this run")
        if h.rows:
            self._keep_deals(table, label + "_history", h.rows, h.rejected)

    def _keep_deals(self, table: str, label: str, parsed_rows: list[dict], rejected: int) -> None:
        """Store the deals of a file or a report that are for stocks we hold, and correct any day whose lines were revised."""
        self.note(label + "_rejected", rejected)
        known = {s["ticker"] for s in self.store.select_in("stocks", "ticker", {r["ticker"] for r in parsed_rows}, {"select": "ticker"})}
        rows = [r for r in parsed_rows if r["ticker"] in known]
        self.note(label + "_unmatched", len(parsed_rows) - len(rows))
        by_day: dict[str, set[str]] = {}
        for r in rows:
            by_day.setdefault(r["deal_on"], set()).add(r["source_hash"])
        held = {day: {r["source_hash"] for r in self.store.select(table, {"select": "source_hash", "deal_on": f"eq.{day}"})} for day in by_day}
        self.note(label + "_rows", self.put(table, rows, "source_hash", ignore=True))
        for day, fresh in sorted(by_day.items()):
            self._deals_revised(table, label, day, held[day], fresh)

    def _deals_revised(self, table: str, label: str, day: str, old: set[str], fresh: set[str]) -> None:
        """NSE says a day's deals can be revised after publication. A revised deal arrives with a new hash, so the old row would
        sit beside it and be counted twice. `old` is what was stored for the day before this file was written, `fresh` is what the
        file lists. Stored rows the file no longer lists are removed only when the file brought at least as many new rows: that is a
        correction. A file that simply lacks rows (an early or partial one) removes nothing, so a deal NSE withdraws outright is
        kept until it ages out: the file alone cannot tell a withdrawal from a short file."""
        gone, new = old - fresh, fresh - old
        if not gone or len(new) < len(gone):
            if gone:
                self.note(label + "_kept_unlisted", len(gone))
            return
        hashes = sorted(gone)
        for i in range(0, len(hashes), BLOCK_DELETE_CHUNK):
            self.store.delete(table, {"source_hash": "in.(" + ",".join(hashes[i:i + BLOCK_DELETE_CHUNK]) + ")"})
        self.note(label + "_revised", len(gone))

    def _blocks_revised(self, day: str, old: set[str], fresh: set[str]) -> None:
        self._deals_revised("block_deals", "blocks", day, old, fresh)

    def nse(self, stocks: list[dict]) -> None:
        if not self.nse_on:
            return
        watched = {s["ticker"] for s in stocks if s["exchange"] == "NSE"}
        if not watched:
            return
        rows, answered = wf.fetch_nse(self.net, self.now, watched, days=self.plan.nse_days)
        self.note("nse_answered" if answered else "nse_unavailable")
        self.note("filings_nse", self.put("announcements", rows, "source_hash", ignore=True))

    def nse_market(self) -> None:
        """Every company's announcements, not only the watched ones. The whole-market feed (about 450 to 900 filings a day) came from the
        one-off backfill and stopped growing when it ended; NSE answers one dated question for all companies, so today (and, on the daily
        run, the three days before it) is two requests per day, main board and SME, filtered to the stocks the database knows. A line
        already stored has the same hash and is ignored, so repeating this is harmless. Only counts are noted, never tickers."""
        if not self.nse_on:
            return
        if NSE_HOST in self.net.refused:
            self.note("filings_market_failed")     # NSE said no to an earlier question in this run: not asked again
            return
        tickers = {x["ticker"] for x in self.store.select("stocks", {"select": "ticker,exchange"})
                   if isinstance(x.get("ticker"), str) and x.get("exchange") != "BENCH"}      # the indices and commodities are not companies
        if not tickers:
            return
        stored = failed = 0
        days = [self.today - timedelta(days=back) for back in range(MARKET_DAYS_DAILY if self.plan.daily else 1)]
        if self.plan.daily:
            days += self._thin_days()
        for day in days:
            for index in ("equities", "sme"):
                if NSE_HOST in self.net.refused:
                    failed += 1
                    continue
                rows, answered = wh.fetch_nse_day(self.net, self.now, day, tickers, index)
                if not answered:
                    failed += 1
                    continue
                stored += self.put("announcements", rows, "source_hash", ignore=True)
        self.note("filings_market", stored)
        if failed:
            self.note("filings_market_failed", failed)

    def _thin_days(self) -> list[date]:
        """Weekdays before the daily window whose stored filings are too few to be a whole-market read, newest first (at most
        MARKET_CATCHUP_MAX). It closes the gap after an outage by itself; a market holiday is asked again each day, which costs two requests."""
        since = (self.now - timedelta(days=MARKET_LOOKBACK + 1)).astimezone(timezone.utc).isoformat(timespec="seconds")
        per: Counter = Counter()
        for r in self.store.select("announcements", {"select": "published_at", "published_at": f"gte.{since}"}):
            try:
                per[datetime.fromisoformat(str(r["published_at"]).replace("Z", "+00:00")).astimezone(IST).date()] += 1
            except (KeyError, ValueError):
                continue
        out = [d for d in (self.today - timedelta(days=b) for b in range(MARKET_DAYS_DAILY, MARKET_LOOKBACK + 1))
               if d.weekday() < 5 and per[d] < MARKET_THIN]
        return out[:MARKET_CATCHUP_MAX]

    def probe_profile(self) -> None:
        """The company profile figures are stored only when the database has their columns (sql/watchlist_profile.sql); until then the
        sync carries on exactly as before."""
        if not self.history_on:
            return
        try:
            self.store.has_rows("stock_financials", "ticker,profile_fetched_at")
            self.store.has_rows("stocks", "ticker,profile_checked_at")
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("profile_off")
                if self.plan.daily:
                    self.warn("company profiles are off: the database does not have their columns yet (run sql/watchlist_profile.sql in Supabase)")
                return
            raise
        self.profile_on = True

    def screener(self, stocks: list[dict]) -> None:
        budget = Budget(self.plan.screener_s, self.clock)
        parse = wp.parse_page if self.history_on else wf.parse_screener
        for s in sorted((x for x in stocks if not wassets.is_bench(x)), key=lambda x: (x.get("screener_checked_at") or "", x["ticker"])):
            if not budget.has(wf.SCREENER_GAP + 15) or SCREENER_HOST in self.net.refused:
                break
            if not any(x is s for x in stocks):
                continue  # folded into another listing earlier in this run: the row is gone, writing it would bring it back
            if _age_hours(s.get("screener_checked_at"), self.now) < self.plan.screener_min_age_h:
                break  # sorted stalest first, so every later stock is fresher still
            page, url, outcome = wf.fetch_screener(self.net, s["ticker"], parse=parse)
            if outcome == "failed":
                self.note("screener_failed")
                continue
            row = {**base(s), "screener_checked_at": self.iso}
            if outcome == "ok" and page is not None:
                row.update(self._screener_row(s, page, url))
                self._screener_announcements(s, page)
                if self.history_on:
                    row.update(self._history_columns(s, page, budget))
                    if "screener_company_id" in row and not self._claim_company(s, row, stocks):
                        continue          # this row was folded into the company's other listing: nothing more to write for it
                    cid = row.get("screener_company_id") or s.get("screener_company_id")
                    if cid and _age_hours(s.get("history_checked_at"), self.now) >= CHART_MIN_AGE_H and budget.has(2 * wf.SCREENER_GAP + 15):
                        if self._chart(s, cid):
                            row["history_checked_at"] = self.iso
                self.note("screener_ok")
            else:
                self.note("screener_missing")
            self.put("stocks", [self._apply(s, row)], "ticker")

    # -- one company, two listings: a BSE row and an NSE row that turn out to be the same Screener company -------------
    def _claim_company(self, s: dict, row: dict, stocks: list[dict] | None = None) -> bool:
        """Before a stock stores its Screener company id: if another stock already holds that id, the two rows are one company. A BSE row
        and an NSE row are folded into the NSE one by the database (merge_duplicate_stock moves the watchlist entries, filings, headlines and
        history across and deletes the BSE row); the id is then stored on the NSE row. Returns False when `s` itself no longer exists.
        Two rows that cannot be folded (both NSE, say) are left as they are and the id is simply not stored on the second."""
        cid = row.get("screener_company_id")
        try:
            other = [r for r in self.store.select("stocks", {"select": "ticker,exchange", "screener_company_id": f"eq.{cid}"}) if r.get("ticker") != s["ticker"]]
        except StoreError as e:
            self._escalate(e)
            row.pop("screener_company_id", None)
            return True
        if not other:
            return True
        o = other[0]
        pair = None
        if s["exchange"] == "BSE" and o.get("exchange") == "NSE":
            pair = (s["ticker"], o["ticker"])
        elif s["exchange"] == "NSE" and o.get("exchange") == "BSE":
            pair = (o["ticker"], s["ticker"])
        if pair is None:
            row.pop("screener_company_id", None)
            self.note("company_id_clash")
            return True
        try:
            self.store.rpc("merge_duplicate_stock", {"source_ticker": pair[0], "target_ticker": pair[1]})
        except StoreError as e:
            self._escalate(e)
            row.pop("screener_company_id", None)
            self.note("merge_failed")
            return True
        self.note("merged_duplicates")
        gone = pair[0]
        if stocks is not None:
            stocks[:] = [x for x in stocks if x["ticker"] != gone]
        return gone != s["ticker"]

    # -- history: price history and results history, for the watched stocks (here) and for every stock (backfill) ---
    def _history_columns(self, s: dict, page: dict, budget: Budget | None = None, sched: Budget | None = None) -> dict:
        """Store the results tables from a Screener page; return the `stocks` columns this page adds. With a `budget` (the watched stocks' visit) the
        named holders are read too when they are due; without one the stored holders are only carried forward. `sched` is the run's budget for a
        watched stock met in the backfill: its balance sheet breakdowns are read in this same visit, so the page is not read a second time for them."""
        cols: dict = {}
        cid = page.get("company_id")
        if cid and cid != s.get("screener_company_id"):
            cols["screener_company_id"] = cid
        fin = wh.financials_row(s["ticker"], page.get("results"), self.iso)
        prof = wp.profile_row(s["ticker"], page.get("profile"), self.iso) if self.profile_on else None
        if prof and "shareholding" in prof:
            wp.with_holders(prof, self._holders_for(s["ticker"], cid or s.get("screener_company_id"), prof["shareholding"], budget))
        if prof and "balance" in prof and (budget is not None or sched is not None):   # a watched stock's visit: its balance sheet breakdowns are read when due
            self._schedules_into(s["ticker"], cid or s.get("screener_company_id"), page, prof, budget if budget is not None else sched)
        if fin or prof:
            self.note("financials", self.put("stock_financials", [{**(fin or {}), **(prof or {}), "ticker": s["ticker"]}], "ticker"))
            if prof:
                self.note("profiles", 1)
        if self.profile_on:
            cols["profile_checked_at"] = self.iso     # looked at, whether or not the page held any figures
        return cols

    # -- balance sheet breakdowns: cash, receivables, inventories, borrowings, payables, gross block; watched stocks only, kept inside `balance` ---
    def _stored_schedules(self, ticker: str) -> tuple[dict | None, str | None]:
        """The breakdowns and the day they were read, already stored for a stock, so a profile refresh (which rewrites the whole balance sheet) can put them back."""
        rows = self.store.select_in("stock_financials", "ticker", [ticker], {"select": "ticker,balance->s,balance->sd"})
        r = rows[0] if rows else {}
        s, d = r.get("s"), r.get("sd")
        return (s if isinstance(s, dict) and s.get("p") is not None else None), (d if isinstance(d, str) else None)

    def _schedules_into(self, ticker: str, cid, page: dict, prof: dict, budget: Budget | None) -> None:
        """Read the stock's balance sheet breakdowns when due (and the budget and Screener allow), then put them, or the stored ones, inside the
        fresh balance sheet in `prof`. An answer Screener does not have (every question a 404) is stored as an empty block, so it is asked again
        only after a week, not at every visit. A refusal stores nothing and is asked again at the next visit."""
        stored, day = self._stored_schedules(ticker)
        block, read_on = stored, day
        if (cid and budget is not None and SCREENER_HOST not in self.net.refused and budget.has(4 * wf.SCREENER_GAP + 15)
                and wp.schedules_due(stored, day, prof["balance"], self.today.isoformat(), SCHEDULES_STALE_DAYS)):
            raw, outcome = wh.fetch_schedules(self.net, cid, bool(page.get("consolidated")))
            if outcome == "failed":
                self.note("schedules_failed")
            else:
                built = wp.build_schedules(raw, page.get("balance_unit") or "") if raw else None
                block, read_on = built or {"p": [], "r": {}}, self.today.isoformat()
                self.note("schedules_read" if built else "schedules_none")
        wp.with_schedules(prof, block, read_on)

    # -- named holders: who holds the shares, by name, kept inside the stored shareholding (no column of their own) ---
    def _stored_holders(self, ticker: str) -> dict | None:
        """The named holders already stored for a stock, so a profile refresh (which rewrites the whole shareholding) can put them back."""
        rows = self.store.select_in("stock_financials", "ticker", [ticker], {"select": "ticker,shareholding->n"})
        n = rows[0].get("n") if rows else None
        return n if isinstance(n, dict) and n.get("p") else None

    def _holders_for(self, ticker: str, cid, shareholding: dict, budget: Budget | None) -> dict | None:
        """The holders to store with this stock's fresh shareholding: read now when due and the budget allows, else the stored ones."""
        stored = self._stored_holders(ticker)
        period = wp.latest_share_period(shareholding)
        if (cid and budget is not None and not self.holders_off and period and budget.has(5 * wf.SCREENER_GAP + 15)
                and wp.holders_due(stored, period, self.iso, HOLDERS_STALE_DAYS)):
            n = self._read_holders(cid, period)
            if n is not None and n.get("m") and not self._holders_proven:
                return stored      # "Screener lists none" is not stored before a read has shown Screener is answering; asked again at the next visit
            return n or stored
        return stored

    def _read_holders(self, cid, period: str | None) -> dict | None:
        """Ask Screener for the holders of one company (up to five requests) and build the stored key; None when it could not be read (stored
        nothing, asked again later)."""
        raw, outcome = wh.fetch_holders(self.net, cid)
        if outcome == "failed":
            self.note("holders_failed")
            return None
        if outcome == "missing":
            self._holders_missing += 1
            self.note("holders_missing")
            if self._holders_missing >= MISSING_STREAK:
                self.holders_off = True
                self.warn("named holders: Screener has stopped answering the investor questions; stopping, and no 'lists none' was stored without a proving read")
            return wp.missing_named(period, self.iso)
        self._holders_missing = 0
        self._holders_proven = True
        n = wp.build_named(raw, self.iso, period)
        self.note("holders_read" if n and n["g"] else "holders_none")
        return n

    def holders_backfill(self, budget: Budget) -> None:
        """Fill the named holders of every stock whose shareholding has none, gradually: each scheduled history run spends at most `holders_s` seconds
        on it (up to five Screener requests a stock), watched stocks first, then the main board, then SME, and then re-reads those whose holders are
        HOLDERS_STALE_DAYS old. Needs no new column: the holders go into the stored shareholding. If the database refuses the JSON-path questions the step
        switches itself off with a note and the watched stocks still fill during their ordinary visits."""
        if not (self.profile_on and self.plan.holders_s):
            return
        cap = Budget(self.plan.holders_s, self.clock)
        stale_before = (self.now - timedelta(days=HOLDERS_STALE_DAYS)).astimezone(timezone.utc).isoformat(timespec="seconds")
        base = {"select": "ticker,shareholding->n->>at", "shareholding": "not.is.null", "order": "ticker.asc"}
        try:
            todo = self.store.select("stock_financials", {**base, "shareholding->n->>at": "is.null"})
            old = self.store.select("stock_financials", {**base, "shareholding->n->>at": f"lt.{stale_before}"})
        except StoreError as e:
            self._escalate(e)
            if e.status is not None and e.status < 500 and e.status != 429:
                self.note("holders_off")
                self.warn(f"named holders: the database did not accept the question about which stocks have none ({e}); only watched stocks will fill")
                return
            raise
        info = {r["ticker"]: r for r in self.store.select("stocks", {"select": "ticker,segment,screener_company_id"}) if isinstance(r.get("ticker"), str)}
        watched = {w["ticker"] for w in self.store.select("watchlist_items", {"select": "ticker"}) if isinstance(w.get("ticker"), str)}
        todo.sort(key=lambda x: (x["ticker"] not in watched, (info.get(x["ticker"]) or {}).get("segment") != "M", x["ticker"]))
        order = [r["ticker"] for r in todo + old]
        self.note("holders_todo", len(order))
        pending: list[tuple[str, dict, dict]] = []     # "Screener lists none" answers, held until a read shows Screener is answering at all
        for t in order:
            if not (cap.has(5 * wf.SCREENER_GAP + 15) and budget.has(5 * wf.SCREENER_GAP + 15)) or SCREENER_HOST in self.net.refused or self.holders_off:
                break
            cid = (info.get(t) or {}).get("screener_company_id")
            if not cid:
                continue
            cur = self.store.select_in("stock_financials", "ticker", [t], {"select": "ticker,shareholding"})
            sh = cur[0].get("shareholding") if cur else None
            if not isinstance(sh, dict):
                continue
            n = self._read_holders(cid, wp.latest_share_period(sh))
            if n is None:
                continue
            if n.get("m") and not self._holders_proven:
                pending.append((t, sh, n))
                continue
            self.put("stock_financials", [{"ticker": t, "shareholding": {**sh, "n": n}}], "ticker")
            self.note("holders_stored")
            if self._holders_proven and pending:
                for pt, psh, pn in pending:
                    self.put("stock_financials", [{"ticker": pt, "shareholding": {**psh, "n": pn}}], "ticker")
                    self.note("holders_stored")
                pending.clear()

    def _chart(self, s: dict, company_id: int) -> bool | None:
        """Fetch and store one stock's whole price history. True: stored, or Screener holds none (do not ask again soon).
        None: Screener did not answer (ask again later)."""
        chart, outcome = wh.fetch_chart(self.net, company_id)
        if outcome == "failed":
            self.note("charts_failed")
            return None
        if chart:
            self.note("charts", self.put("stock_history", [wh.history_row(s["ticker"], chart, self.iso)], "ticker"))
        else:
            self.note("charts_empty")
        return True

    def history_backfill(self, budget: Budget) -> None:
        """Load price history and results history for every stock that has none yet, watched ones first, then main-board,
        then SME. A stock is marked done only once Screener has answered for it, so a run that is cut short, refused or
        killed simply carries on from the same place next time."""
        todo = self.store.select("stocks", {"select": "ticker,name,exchange,segment,screener_company_id,history_checked_at",
                                            "history_checked_at": "is.null", "order": "ticker.asc"})
        watched = {w["ticker"] for w in self.store.select("watchlist_items", {"select": "ticker"}) if isinstance(w.get("ticker"), str)}
        todo = [x for x in todo if not wassets.is_bench(x)]     # an index or a commodity has no Screener page
        todo.sort(key=lambda x: (x["ticker"] not in watched, x["segment"] != "M", x["ticker"]))
        self.note("history_todo", len(todo))
        unmarked: list[dict] = []   # "no such company" answers, written only once a real page proves Screener is serving
        for s in todo:
            if not budget.has(4 * wf.SCREENER_GAP + 40) or SCREENER_HOST in self.net.refused:
                break
            page, _url, outcome = wf.fetch_screener(self.net, s["ticker"], parse=wp.parse_page)
            if outcome == "failed":
                self.note("history_failed")
                continue
            if outcome != "ok" or page is None:
                unmarked.append(s)
                if len(unmarked) >= MISSING_STREAK:
                    self.warn("history: Screener has stopped answering with company pages; stopping so nothing is wrongly marked")
                    self.note("history_blocked")
                    return
                continue
            if unmarked:
                self.put("stocks", [self._apply(x, {"history_checked_at": self.iso}) for x in unmarked], "ticker")
                self.note("history_missing", len(unmarked))
                unmarked = []
            row = self._history_columns(s, page, sched=budget if s["ticker"] in watched else None)
            if "screener_company_id" in row and not self._claim_company(s, row):
                self.note("history_merged")
                continue
            cid = row.get("screener_company_id") or s.get("screener_company_id")
            if cid and self._chart(s, cid) is None:
                self.put("stocks", [self._apply(s, row)], "ticker") if row else None
                continue   # the page was fine but the chart was not: leave the stock to be tried again
            self.put("stocks", [self._apply(s, {**row, "history_checked_at": self.iso})], "ticker")
            self.note("history_done")

    def profile_backfill(self, budget: Budget) -> None:
        """Fill the company profile of every stock that has none, gradually: each scheduled history run spends at most `profile_s`
        seconds on it (one Screener page a stock), watched stocks first, then the main board, then SME, and then re-reads the ones whose
        profile is PROFILE_STALE_DAYS old. A stock the history load has just visited is already stamped, so no page is read twice.
        Only the profile columns are written, so a stock's results are never touched."""
        if not (self.profile_on and self.plan.profile_s):
            return
        cap = Budget(self.plan.profile_s, self.clock)
        watched = {w["ticker"] for w in self.store.select("watchlist_items", {"select": "ticker"}) if isinstance(w.get("ticker"), str)}
        stale_before = (self.now - timedelta(days=PROFILE_STALE_DAYS)).astimezone(timezone.utc).isoformat(timespec="seconds")
        cols = "ticker,name,exchange,segment,profile_checked_at,bse_code"
        todo = self.store.select("stocks", {"select": cols, "profile_checked_at": "is.null", "order": "ticker.asc"})
        old = self.store.select("stocks", {"select": cols, "profile_checked_at": f"lt.{stale_before}", "order": "profile_checked_at.asc"})
        todo = [x for x in todo if not wassets.is_bench(x)]
        old = [x for x in old if not wassets.is_bench(x)]
        todo.sort(key=lambda x: (x["ticker"] not in watched, x["segment"] != "M", x["ticker"]))
        todo += old
        # A watched stock whose balance sheet has no breakdowns yet (or only the older, shorter sheet) is read again now, once, whatever its profile's age.
        if watched:
            fin = self.store.select_in("stock_financials", "ticker", watched, {"select": "ticker,balance->p,balance->sd"})
            want = {r["ticker"] for r in fin if isinstance(r.get("p"), list) and r["p"] and not r.get("sd")} - {x["ticker"] for x in todo}
            if want:
                todo = [x for x in self.store.select_in("stocks", "ticker", want, {"select": cols}) if not wassets.is_bench(x)] + todo
        self.note("profile_todo", len(todo))
        unmarked: list[dict] = []   # "no such company" answers, stamped only once a real page proves Screener is serving
        for s in todo:
            if not (cap.has(wf.SCREENER_GAP + 15) and budget.has(wf.SCREENER_GAP + 15)) or SCREENER_HOST in self.net.refused:
                break
            page, _url, outcome = wf.fetch_screener(self.net, s["ticker"], parse=wp.parse_page)
            if outcome == "failed":
                self.note("profile_failed")
                continue
            if outcome != "ok" or page is None:
                unmarked.append(s)
                if len(unmarked) >= MISSING_STREAK:
                    self.warn("profiles: Screener has stopped answering with company pages; stopping so nothing is wrongly stamped")
                    self.note("profile_blocked")
                    return
                continue
            if unmarked:
                self.put("stocks", [self._apply(x, {"profile_checked_at": self.iso}) for x in unmarked], "ticker")
                self.note("profile_missing", len(unmarked))
                unmarked = []
            prof = wp.profile_row(s["ticker"], page.get("profile"), self.iso)
            if prof:
                if "shareholding" in prof:
                    wp.with_holders(prof, self._stored_holders(s["ticker"]))
                if "balance" in prof and s["ticker"] in watched:
                    self._schedules_into(s["ticker"], page.get("company_id"), page, prof, cap)
                self.put("stock_financials", [prof], "ticker")
                self.note("profile_stored")
            stamp = {"profile_checked_at": self.iso}
            if page.get("bse_code") and s["exchange"] == "NSE" and not s.get("bse_code"):
                stamp["bse_code"] = page["bse_code"]       # the page names the company's BSE scrip code: kept, so a BSE listing can be matched to it
            self.put("stocks", [self._apply(s, stamp)], "ticker")
            self.note("profile_done")

    def filings_backfill(self, budget: Budget) -> None:
        """A year of exchange announcements for every stock, once. NSE answers one dated question for all companies, so this
        is about two requests (main board, SME) per day. Done when every day has been answered; then every stock is marked
        and this never runs again. A refusal or a shortage of time just leaves it for the next run (repeats are ignored)."""
        if self.store.has_rows("stocks", "ticker", {"filings_history_at": "not.is.null"}):
            return
        tickers = {x["ticker"] for x in self.store.select("stocks", {"select": "ticker"}) if isinstance(x.get("ticker"), str)}
        complete = True
        for back in range(self.filings_days + 1):
            day = self.today - timedelta(days=back)
            for index in ("equities", "sme"):
                if not budget.has(wf.NSE_GAP + 70) or NSE_HOST in self.net.refused:
                    complete = False
                    break
                rows, answered = wh.fetch_nse_day(self.net, self.now, day, tickers, index)
                if not answered:
                    complete = False
                    self.note("filings_days_failed")
                    continue
                self.note("filings_backfilled", self.put("announcements", rows, "source_hash", ignore=True))
            else:
                continue
            break
        self.note("filings_backfill_complete" if complete else "filings_backfill_partial")
        if complete:
            self.store.update("stocks", {"filings_history_at": "is.null"}, {"filings_history_at": self.iso})

    def _screener_row(self, s: dict, page: dict, url: str | None) -> dict:
        r = page["ratios"]
        row: dict = {"fundamentals_asof": self.today.isoformat()}
        if url:
            row["screener_url"] = url
        for k in ("market_cap_cr", "pe", "roe_pct", "roce_pct"):
            if k in r:
                row[k] = r[k]
        if page.get("sector"):
            row["sector"] = page["sector"][:80]
        if page.get("industry"):
            row["industry"] = page["industry"][:120]
        if page.get("bse_code") and s["exchange"] == "NSE" and not s.get("bse_code"):
            row["bse_code"] = page["bse_code"]
        if self.assets_on and s["exchange"] == "BSE" and page.get("board") in ("MAIN", "SME") and s.get("board") != page["board"]:
            row["board"] = page["board"]       # Screener's header says "BSE - SME" or "BSE"; an NSE row's board comes from NSE's own list
        for k in ("w52_high", "w52_low"):
            if k in r and s.get(k) is None:  # Yahoo's figure wins when there is one
                row[k] = r[k]
        if s["segment"] == "B":
            if page.get("name") and s["name"] == s["ticker"]:
                row["name"] = page["name"]
            q = None if has_session_price(s, self.now) else wq.quote_from_price(r.get("ltp"), self.now, s.get("sparkline_json"), s.get("quote_asof"))
            if q:
                row.update(self._plain(s, wq.to_row(s["ticker"], q)))
                self.note("quotes_screener")
        return row

    def _screener_announcements(self, s: dict, page: dict) -> None:
        keep_nse_links = not self.nse_on or s["exchange"] == "BSE"  # otherwise the NSE feed already has them
        rows = []
        for a in page.get("announcements") or []:
            if a["source"] == "nse" and not keep_nse_links:
                continue
            if a["source"] not in ("bse", "nse"):
                continue
            key = a["pdf_url"] or f"{a['title']}|{a['published_at']}"
            rows.append({"ticker": s["ticker"], "source": a["source"], "source_hash": wf.source_hash(a["source"], s["ticker"], key),
                         "title": a["title"], "category": None, "detail": a.get("detail"), "pdf_url": a["pdf_url"],
                         "published_at": a["published_at"]})
        self.note("filings_screener", self.put("announcements", rows, "source_hash", ignore=True))

    def news(self, stocks: list[dict]) -> None:
        feeds, answered = wnews.fetch_outlets(self.net, self.now)
        self.note("news_feeds_answered", answered)
        rows = wnews.match_outlets(feeds, stocks)
        checked = []
        asked = headlines = unmatched = unreadable_run = 0
        for s in sorted(stocks, key=lambda x: (x.get("news_checked_at") or "", x["ticker"])):
            if asked >= self.plan.google_max or GOOGLE_HOST in self.net.refused:
                break
            if _age_hours(s.get("news_checked_at"), self.now) < self.plan.google_min_age_h:
                break
            first = not s.get("news_checked_at")
            found = wnews.search_google(self.net, s["ticker"], s["name"], self.now, FIRST_NEWS_DAYS if first else wnews.GOOGLE_DAYS)
            asked += 1
            unreadable_run = unreadable_run + 1 if found.state == "unreadable" else 0
            if found.state == "ok":  # only a readable feed counts as a look-up; a stock whose answer was not one is asked again next run
                rows.extend(found.rows)
                checked.append(s)
                headlines += len(found.rows)
                unmatched += max(found.seen - len(found.rows), 0)
            elif found.state == "unreadable":
                self.note("google_unreadable")
                if unreadable_run >= 2:
                    # Two answers in a row that are not a feed (a consent or block page, say): Google is not serving this
                    # worker. Asking more is not polite and will not help; the stocks left over are asked next run. One odd
                    # answer alone does not stop the others.
                    break
        unique = list({r["source_hash"]: r for r in rows}.values())
        self.note("news_items", self.put("news_items", unique, "source_hash", ignore=True))
        self.put("stocks", [self._apply(s, {"news_checked_at": self.iso}) for s in checked], "ticker")
        self.note("google_searches", asked)
        self.note("google_checked", len(checked))
        self.note("google_headlines", headlines)      # headlines that name the stock, kept
        self.note("google_unmatched", unmatched)      # headlines Google returned that do not name it, dropped
        self.note("google_failed", asked - len(checked))

    def briefs(self, stocks: list[dict]) -> None:
        """One review per stock covering the last 90 days (or since the listing day for a stock listed less than 90 days ago):
        its filings, its headlines and a summary of its price history. The daily run looks at every stock; the other runs only
        at stocks with a filing or headline published in the last two days, so the wide read stays small, and at stocks that
        have no brief at all yet (a newly added stock gets its first one on the next run, not the next day), at most
        FIRST_BRIEFS_MAX of those per run."""
        if not self.gemini_key or not stocks:
            return
        by_t = {s["ticker"]: s for s in stocks}
        first: set[str] = set()      # stocks with no brief yet that a regular run takes up, in ticker order
        if self.plan.daily:
            todo = list(by_t)
        else:
            recent = (self.now - timedelta(days=ACTIVE_DAYS)).astimezone(timezone.utc).isoformat(timespec="seconds")
            active: set[str] = set()
            for table in ("announcements", "news_items"):
                active |= {r["ticker"] for r in self.store.select_in(table, "ticker", list(by_t), {"select": "ticker", "published_at": f"gte.{recent}"})}
            have = self._have_brief(list(by_t))
            without = sorted(t for t in by_t if t not in have)
            first = set(without[:FIRST_LOOK_MAX])
            if len(without) > len(first):
                self.note("ai_first_waiting", len(without) - len(first))   # not even read this run
            todo = [t for t in by_t if t in active or t in first]
        if not todo:
            self.note("ai_calls", 0)
            return
        hist: dict[str, dict] = {}
        if self.history_on:
            try:  # the dates only, not the prices: the prices are read below for the stocks that need a new brief
                hist = {r["ticker"]: r for r in self.store.select_in("stock_history", "ticker", todo, {"select": "ticker,first_on,last_on"})}
            except StoreError as e:
                self._escalate(e)
        windows = {t: ai.window_start(self.now, by_t[t].get("listed_on") or (hist.get(t) or {}).get("first_on")) for t in todo}
        since = ai.since_iso(min(w[0] for w in windows.values()))
        anns = self._by_ticker(self.store.select_in("announcements", "ticker", todo, {
            "select": "id,ticker,source,category,title,detail,pdf_url,published_at", "published_at": f"gte.{since}", "order": "published_at.desc"}))
        news = self._by_ticker(self.store.select_in("news_items", "ticker", todo, {
            "select": "id,ticker,outlet,title,snippet,url,published_at", "published_at": f"gte.{since}", "order": "published_at.desc"}))
        latest: dict[str, dict] = {}
        for b in self.store.select_in("stock_briefs", "ticker", todo, {
                "select": "ticker,brief_date,input_hash,catalyst_tag", "brief_date": f"gte.{(self.today - timedelta(days=ai.WINDOW_DAYS + 10)).isoformat()}",
                "order": "brief_date.desc"}):
            latest.setdefault(b["ticker"], b)
        rows, calls, firsts = [], 0, 0
        for t in todo:
            start, ipo = windows[t]
            win = ai.window_meta(start, self.today, ipo)
            keys = ai.source_keys(anns.get(t, []), news.get(t, []), self.now, start)
            digest = ai.input_hash(keys, self.model, ai.digest_extra(start, ipo, (hist.get(t) or {}).get("last_on")))
            prev = latest.get(t)
            if not keys:
                if prev is None or prev["catalyst_tag"] != "No Update":  # nothing in the window: either no brief yet, or what the last brief covered has aged out
                    rows.append(ai.brief_row(t, self.today.isoformat(), "No Update", [], [], digest, self.model, self.now, win))
                continue
            if prev and prev["input_hash"] == digest:
                continue
            if calls >= self.plan.ai_max or GEMINI_HOST in self.net.refused:
                break
            if prev is None and not self.plan.daily:
                if firsts >= FIRST_BRIEFS_MAX:          # a regular run writes only a few first briefs; the rest wait for the next run
                    self.note("ai_first_waiting")
                    continue
                firsts += 1
            price = self._price(by_t[t], start) if t in hist else None
            sources = ai.collect_sources(anns.get(t, []), news.get(t, []), self.now, start, price)
            kind = by_t[t].get("asset_class") if wassets.is_bench(by_t[t]) else None
            out = ai.make_brief(self.net, self.gemini_key, self.model, by_t[t]["name"], t, sources, start, self.today, ipo, kind)
            calls += 1
            if out is None:
                self.note("ai_unavailable")
                continue
            tag, bullets, _extracts, _outcome = out
            rows.append(ai.brief_row(t, self.today.isoformat(), tag, bullets, sources, digest, self.model, self.now, win))
        self.note("ai_calls", calls)
        if firsts:
            self.note("ai_first_briefs", firsts)
        self.note("briefs", self.put("stock_briefs", rows, "ticker,brief_date"))

    def _have_brief(self, tickers: list[str]) -> set[str]:
        """The stocks that already have a brief from the review period (the same window the briefs step reads its latest one from).
        If the database cannot answer (other than an outage or a refused key, which stop the run), no stock is treated as new."""
        since = (self.today - timedelta(days=ai.WINDOW_DAYS + 10)).isoformat()
        try:
            return {r["ticker"] for r in self.store.select_in("stock_briefs", "ticker", tickers, {"select": "ticker", "brief_date": f"gte.{since}"})}
        except StoreError as e:
            self._escalate(e)
            return set(tickers)

    def _price(self, stock: dict, start) -> dict | None:
        """The price-move source for one stock's brief, from the daily closes on file; None when there are none to use."""
        t = stock["ticker"]
        try:
            got = self.store.select_in("stock_history", "ticker", [t], {"select": "ticker,closes"})
        except StoreError as e:
            self._escalate(e)
            return None
        if wassets.is_bench(stock) and t in wassets.BY_TICKER:
            return ai.price_source(got[0].get("closes") if got else None, start, self.today, wassets.page_url(t), wassets.BY_TICKER[t].unit) if got else None
        url = str(stock.get("screener_url") or "")
        if not url.startswith("https://www.screener.in/"):
            url = f"https://www.screener.in/company/{t}/" if wf.TICKER_RE.match(t) else ""
        return ai.price_source(got[0].get("closes"), start, self.today, url) if got else None

    @staticmethod
    def _by_ticker(rows: list[dict]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["ticker"], []).append(r)
        return out

    def prune(self) -> None:
        cut = self.now - timedelta(days=RETENTION_DAYS)
        stamp = cut.astimezone(timezone.utc).isoformat(timespec="seconds")
        ann_cut = (self.now - timedelta(days=ANNOUNCEMENT_DAYS)).astimezone(timezone.utc).isoformat(timespec="seconds")
        self.store.delete("announcements", {"published_at": f"lt.{ann_cut}"})
        self.store.delete("news_items", {"published_at": f"lt.{stamp}"})
        self.store.delete("stock_briefs", {"brief_date": f"lt.{cut.astimezone(IST).date().isoformat()}"})
        self.note("pruned_before_days", RETENTION_DAYS)
        if self.blocks_on:
            self.store.delete("block_deals", {"deal_on": f"lt.{(self.today - timedelta(days=wb.KEEP_DAYS)).isoformat()}"})
            self.note("blocks_pruned_before_days", wb.KEEP_DAYS)
        if self.bulk_on:
            self.store.delete("bulk_deals", {"deal_on": f"lt.{(self.today - timedelta(days=wk.KEEP_DAYS)).isoformat()}"})
            self.note("bulk_pruned_before_days", wk.KEEP_DAYS)


    # -- the run ------------------------------------------------------------------------------------------------
    def run(self) -> None:
        if self.plan.deals:
            self.run_deals()
            return
        self.step("assets_check", self.probe_assets)
        self.step("broker_check", self.probe_broker)
        if self.plan.live_s:
            self.run_live()
            return
        self.step("seed", self.seed)
        self.step("history_check", self.probe_history)
        self.step("profile_check", self.probe_profile)
        self.step("activity_check", self.probe_activity)
        self.step("blocks_check", self.probe_blocks)
        self.step("bulk_check", self.probe_bulk)
        if self.plan.history_s:
            self.run_history()
            return
        self.step("benchmarks", self.benchmarks)
        stocks: list[dict] = []
        try:
            stocks = self.watched()
        except StoreError as e:
            self._escalate(e)
            self.warn(f"reading the watchlists failed ({e})")
        if stocks:
            for name, fn in (("quotes", self.quotes), ("activity", self.activity), ("nse", self.nse), ("screener", self.screener), ("news", self.news), ("briefs", self.briefs)):
                self.step(name, fn, stocks)
        self.step("nse_market", self.nse_market)
        self.step("blocks", self.blocks)
        self.step("bulk", self.bulk)
        if self.plan.daily:
            self.step("prune", self.prune)

    # -- the deals job: only NSE's bulk and block deals, started by the radar on weekday evenings ------------------------------------
    def run_deals(self) -> None:
        """Keep the bulk and block deals up to date without touching anything else, so it stays short and never holds up the other syncs: two
        table checks, then for each kind one read of what is stored and, only when the newest session is not stored yet, one request to NSE
        (plus the dated report for a gap, see _catchup_days). The regular sync still tries them too, which is harmless: a line already stored
        has the same hash and is ignored."""
        self.step("blocks_check", self.probe_blocks)
        self.step("bulk_check", self.probe_bulk)
        self.step("blocks", self.blocks)
        self.step("bulk", self.bulk)

    # -- the live job: prices every five minutes while the market is open ------------------------------------------------------
    def set_time(self, now: datetime) -> None:
        self.now, self.iso, self.today = now, now.astimezone(timezone.utc).isoformat(timespec="seconds"), now.astimezone(IST).date()

    @staticmethod
    def live_window(now: datetime) -> bool:
        t = now.astimezone(IST)
        return t.weekday() < 5 and LIVE_FROM <= t.time() < LIVE_TO

    def live_round(self) -> None:
        self.note("live_rounds")
        self.step("benchmarks", self.benchmarks)
        stocks = self.watched()
        if stocks:
            self.step("quotes", self.quotes, stocks)

    def run_live(self) -> None:
        """Ask for prices every five minutes (LIVE_EVERY_S) until the window ends: the end of LIVE_FROM..LIVE_TO on a weekday, or LIVE_MAX_S
        after the start, whichever comes first. Needs the token and the broker columns: without them there is nothing live to do, and the
        regular sync keeps pricing every stock from Yahoo. Each round is the same price step the regular run uses, so a stock Upstox does
        not answer for is priced from Yahoo in it. A refused token ends the job at once; a rate limit ends only that round."""
        if self.upstox is None:
            self.warn("live quotes need the UPSTOX_ANALYTICS_TOKEN secret and the broker columns; nothing to do (the regular sync prices from Yahoo)")
            return
        start, first, k = self.clock(), None, 0
        while True:
            t = self.clock()
            now = self.now0 + timedelta(seconds=t - start)
            if not self.live_window(now):
                local = now.astimezone(IST)
                opens = datetime.combine(local.date(), LIVE_FROM, tzinfo=IST)
                if first is None and local.weekday() < 5 and local < opens and opens - local <= timedelta(minutes=20):
                    self.sleep((opens - local).total_seconds())       # started a little before the open: wait for it
                    continue
                break
            if self.upstox.stopped == "limited":                       # a rate limit is for a moment, not for the day
                self.upstox.stopped = ""
                self.net.refused.discard(uq.HOST)
            first = t if first is None else first
            self.set_time(now)
            try:
                self.live_round()
            except StoreError as e:
                self._escalate(e)
                self.note("steps_failed")
                self.warn(f"live round: the database did not take it ({e})")
            if self.upstox.stopped == "denied":
                break
            k += 1
            nxt = first + k * LIVE_EVERY_S
            if nxt - start >= self.plan.live_s or not self.live_window(self.now0 + timedelta(seconds=nxt - start)):
                break
            self.sleep(max(0.0, nxt - self.clock()))

    def run_history(self) -> None:
        if not self.history_on:
            self.warn("the history load needs sql/watchlist_history.sql to be applied first; nothing was done")
            return
        budget = Budget(self.plan.history_s, self.clock)
        if self.nse_on:
            self.step("filings_backfill", self.filings_backfill, budget)
        self.step("activity_backfill", self.activity_backfill, budget)
        self.step("history_backfill", self.history_backfill, budget)
        self.step("profile_backfill", self.profile_backfill, budget)
        self.step("holders_backfill", self.holders_backfill, budget)


def summary(sync: Sync) -> str:
    counts = ", ".join(f"{k}={v}" for k, v in sorted(sync.count.items())) or "nothing to do"
    kind = "history" if sync.plan.history_s else "live" if sync.plan.live_s else "deals" if sync.plan.deals else "daily" if sync.plan.daily else "regular"
    return f"watchlist sync ({kind}): {counts}. {sync.net.summary()}"


def main(argv: list[str] | None = None, env: dict | None = None, now: datetime | None = None, store: Store | None = None,
         net: Net | None = None, clock=time.monotonic, sleep=time.sleep) -> int:
    argv = sys.argv[1:] if argv is None else argv
    env = dict(os.environ) if env is None else env
    try:
        store = store or Store.from_env(env)
    except StoreConfigError as e:
        print(f"::error::{e}")
        return 1
    if store is None:
        print("Team Watchlist sync is off: SUPABASE_URL and SUPABASE_SECRET_KEY are not both set.")
        return 0
    plan = HISTORY if "--history" in argv else LIVE if "--live" in argv else DEALS if "--deals" in argv else DAILY if "--daily" in argv else REGULAR
    sync = Sync(store, net or Net(), now or datetime.now(timezone.utc), plan, env, clock, sleep)
    try:
        sync.run()
    except Abort as e:
        print(f"::error::{e}")
        return 1
    except StoreError as e:
        print(f"::error::Supabase could not be reached ({e})")
        return 1
    print(summary(sync))
    return 0


if __name__ == "__main__":
    sys.exit(main())
