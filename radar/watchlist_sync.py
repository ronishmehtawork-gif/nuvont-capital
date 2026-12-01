"""The Team Watchlist's sync. Run by GitHub Actions, never by the page:

    python -m radar.watchlist_sync            every few minutes: prices, filings, news, AI summaries
    python -m radar.watchlist_sync --daily    once a day: the same, with larger budgets, plus the symbol list and clean-up

What it does, in order, for the union of every stock any member (or the desk) watches:
  1. seed the `stocks` table from data/nse_symbols.json when it is empty (daily: refresh it);
  2. prices: Yahoo for main-board stocks, the end-of-day bhavcopy for SME stocks and anything Yahoo could not price;
  3. NSE announcements (one dated request for every company), unless WATCHLIST_NSE_ANNOUNCEMENTS=off;
  4. the stalest Screener pages: fundamentals, sector, BSE announcements, and the price of a BSE-only company;
  5. news: four outlet feeds, then Google News for the stalest companies;
  6. the AI summary of what changed, only for stocks whose sources changed (and only with a GEMINI_API_KEY);
  7. daily: delete anything older than 180 days.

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
from . import watchlist_ai as ai
from . import watchlist_filings as wf
from . import watchlist_news as wnews
from . import watchlist_quotes as wq
from .watchlist_net import Net
from .watchlist_store import Store, StoreConfigError, StoreError

IST = timezone(timedelta(hours=5, minutes=30))
SYMBOLS = Path(__file__).resolve().parent.parent / "data" / "nse_symbols.json"
RETENTION_DAYS = 180
YAHOO_HOST, SCREENER_HOST, GOOGLE_HOST, GEMINI_HOST = "query1.finance.yahoo.com", "www.screener.in", "news.google.com", "generativelanguage.googleapis.com"
STOCK_COLUMNS = ("ticker,name,exchange,segment,screener_url,bse_code,sector,quote_source,quote_asof,sparkline_json,"
                 "screener_checked_at,news_checked_at,w52_high,w52_low")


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


REGULAR = Plan(daily=False, nse_days=2, screener_s=150, screener_min_age_h=4, google_max=25, google_min_age_h=3, ai_max=40)
DAILY = Plan(daily=True, nse_days=4, screener_s=900, screener_min_age_h=0, google_max=150, google_min_age_h=0, ai_max=120)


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


def yahoo_due(stock: dict, now: datetime) -> bool:
    """Does this main-board stock need a fresh Yahoo price? Every few minutes while the market is open; after the close,
    only until the closing price is in."""
    asof = _ts(stock.get("quote_asof"))
    if asof is None or stock.get("quote_source") != "yahoo":
        return True
    if cadence.session_open(now):
        return now - asof >= timedelta(minutes=5)
    return asof < last_close(now) - timedelta(seconds=90)


def seed_rows(data: dict) -> list[dict]:
    """`stocks` rows from the NSE symbol list. A symbol the table could not hold is skipped, never allowed to sink the batch:
    six digits would be read as a BSE code, and the table's rule forbids that on an NSE row."""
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
    arriving as exchange NSE)."""
    return {"ticker": stock["ticker"], "name": stock["name"], "exchange": stock["exchange"], "segment": stock["segment"]}


class Sync:
    def __init__(self, store: Store, net: Net, now: datetime, plan: Plan, env: dict, clock=time.monotonic):
        self.store, self.net, self.now, self.plan, self.clock = store, net, now, plan, clock
        self.nse_on = (env.get("WATCHLIST_NSE_ANNOUNCEMENTS") or "").strip().lower() != "off"
        self.gemini_key = (env.get("GEMINI_API_KEY") or "").strip()
        model = (env.get("GEMINI_MODEL") or "").strip() or ai.MODEL
        self.model = model if ai.MODEL_RE.match(model) else ai.MODEL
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
        self.note("seeded", self.put("stocks", seed_rows(data), "ticker"))

    def watched(self) -> list[dict]:
        items = self.store.select("watchlist_items", {"select": "ticker"})
        tickers = {i["ticker"] for i in items if isinstance(i.get("ticker"), str)}
        self.note("stocks_watched", len(tickers))
        return self.store.select_in("stocks", "ticker", tickers, {"select": STOCK_COLUMNS}) if tickers else []

    def quotes(self, stocks: list[dict]) -> None:
        rows, fallback = [], []
        mainboard = [s for s in stocks if s["segment"] == "M"]
        for i, s in enumerate(mainboard):
            if not yahoo_due(s, self.now):
                continue
            if YAHOO_HOST in self.net.refused:
                fallback.extend(x for x in mainboard[i:] if yahoo_due(x, self.now))
                break
            q = wq.fetch_yahoo(self.net, s["ticker"])
            if q is None:
                fallback.append(s)
                continue
            rows.append(self._apply(s, wq.to_row(s["ticker"], q)))
            self.note("quotes_yahoo")
        eod = [s for s in stocks if s["segment"] == "S"] + fallback
        if eod and wq.bhav_needed(eod, self.now):
            got = wq.fetch_bhav(self.net, self.now)
            if got:
                day, table = got
                for s in eod:
                    row = table.get(s["ticker"])
                    q = wq.quote_from_bhav(row, day, s.get("sparkline_json"), s.get("quote_asof")) if row else None
                    old = _ts(s.get("quote_asof"))
                    if q and (old is None or q["asof"] > old):
                        rows.append(self._apply(s, wq.to_row(s["ticker"], q)))
                        self.note("quotes_bhavcopy")
            else:
                self.note("bhavcopy_missing")
        self.put("stocks", rows, "ticker")

    def nse(self, stocks: list[dict]) -> None:
        if not self.nse_on:
            return
        watched = {s["ticker"] for s in stocks if s["exchange"] == "NSE"}
        if not watched:
            return
        rows, answered = wf.fetch_nse(self.net, self.now, watched, days=self.plan.nse_days)
        self.note("nse_answered" if answered else "nse_unavailable")
        self.note("filings_nse", self.put("announcements", rows, "source_hash", ignore=True))

    def screener(self, stocks: list[dict]) -> None:
        budget = Budget(self.plan.screener_s, self.clock)
        for s in sorted(stocks, key=lambda x: (x.get("screener_checked_at") or "", x["ticker"])):
            if not budget.has(wf.SCREENER_GAP + 15) or SCREENER_HOST in self.net.refused:
                break
            if _age_hours(s.get("screener_checked_at"), self.now) < self.plan.screener_min_age_h:
                break  # sorted stalest first, so every later stock is fresher still
            page, url, outcome = wf.fetch_screener(self.net, s["ticker"])
            if outcome == "failed":
                self.note("screener_failed")
                continue
            row = {**base(s), "screener_checked_at": self.iso}
            if outcome == "ok" and page is not None:
                row.update(self._screener_row(s, page, url))
                self._screener_announcements(s, page)
                self.note("screener_ok")
            else:
                self.note("screener_missing")
            self.put("stocks", [self._apply(s, row)], "ticker")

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
        for k in ("w52_high", "w52_low"):
            if k in r and s.get(k) is None:  # Yahoo's figure wins when there is one
                row[k] = r[k]
        if s["segment"] == "B":
            if page.get("name") and s["name"] == s["ticker"]:
                row["name"] = page["name"]
            q = wq.quote_from_price(r.get("ltp"), self.now, s.get("sparkline_json"), s.get("quote_asof"))
            if q:
                row.update(wq.to_row(s["ticker"], q))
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
        asked = 0
        for s in sorted(stocks, key=lambda x: (x.get("news_checked_at") or "", x["ticker"])):
            if asked >= self.plan.google_max or GOOGLE_HOST in self.net.refused:
                break
            if _age_hours(s.get("news_checked_at"), self.now) < self.plan.google_min_age_h:
                break
            got, ok = wnews.fetch_google(self.net, s["ticker"], s["name"], self.now)
            asked += 1
            if ok:
                rows.extend(got)
                checked.append(s)
        unique = list({r["source_hash"]: r for r in rows}.values())
        self.note("news_items", self.put("news_items", unique, "source_hash", ignore=True))
        self.put("stocks", [self._apply(s, {"news_checked_at": self.iso}) for s in checked], "ticker")
        self.note("google_searches", asked)

    def briefs(self, stocks: list[dict]) -> None:
        if not self.gemini_key or not stocks:
            return
        tickers = [s["ticker"] for s in stocks]
        since = (self.now - timedelta(days=ai.ANN_DAYS + 1)).astimezone(timezone.utc).isoformat(timespec="seconds")
        anns = self._by_ticker(self.store.select_in("announcements", "ticker", tickers, {
            "select": "id,ticker,title,detail,pdf_url,published_at", "published_at": f"gte.{since}", "order": "published_at.desc"}))
        news = self._by_ticker(self.store.select_in("news_items", "ticker", tickers, {
            "select": "id,ticker,outlet,title,snippet,url,published_at", "published_at": f"gte.{since}", "order": "published_at.desc"}))
        latest: dict[str, dict] = {}
        for b in self.store.select_in("stock_briefs", "ticker", tickers, {
                "select": "ticker,brief_date,input_hash,catalyst_tag", "brief_date": f"gte.{(self.today - timedelta(days=14)).isoformat()}",
                "order": "brief_date.desc"}):
            latest.setdefault(b["ticker"], b)
        rows, calls = [], 0
        for s in stocks:
            t = s["ticker"]
            keys = ai.source_keys(anns.get(t, []), news.get(t, []), self.now)
            digest = ai.input_hash(keys, self.model)
            prev = latest.get(t)
            if not keys:
                if prev and prev["catalyst_tag"] != "No Update":  # what the last brief covered has aged out
                    rows.append(ai.brief_row(t, self.today.isoformat(), "No Update", [], [], digest, self.model, self.now))
                continue
            if prev and prev["input_hash"] == digest:
                continue
            if calls >= self.plan.ai_max or GEMINI_HOST in self.net.refused:
                break
            sources = ai.collect_sources(anns.get(t, []), news.get(t, []), self.now)
            out = ai.make_brief(self.net, self.gemini_key, self.model, s["name"], t, sources)
            calls += 1
            if out is None:
                self.note("ai_unavailable")
                continue
            tag, bullets, _extracts, _outcome = out
            rows.append(ai.brief_row(t, self.today.isoformat(), tag, bullets, sources, digest, self.model, self.now))
        self.note("ai_calls", calls)
        self.note("briefs", self.put("stock_briefs", rows, "ticker,brief_date"))

    @staticmethod
    def _by_ticker(rows: list[dict]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["ticker"], []).append(r)
        return out

    def prune(self) -> None:
        cut = self.now - timedelta(days=RETENTION_DAYS)
        stamp = cut.astimezone(timezone.utc).isoformat(timespec="seconds")
        self.store.delete("announcements", {"published_at": f"lt.{stamp}"})
        self.store.delete("news_items", {"published_at": f"lt.{stamp}"})
        self.store.delete("stock_briefs", {"brief_date": f"lt.{cut.astimezone(IST).date().isoformat()}"})
        self.note("pruned_before_days", RETENTION_DAYS)

    # -- the run ------------------------------------------------------------------------------------------------
    def run(self) -> None:
        self.step("seed", self.seed)
        stocks: list[dict] = []
        try:
            stocks = self.watched()
        except StoreError as e:
            self._escalate(e)
            self.warn(f"reading the watchlists failed ({e})")
        if stocks:
            for name, fn in (("quotes", self.quotes), ("nse", self.nse), ("screener", self.screener), ("news", self.news), ("briefs", self.briefs)):
                self.step(name, fn, stocks)
        if self.plan.daily:
            self.step("prune", self.prune)


def summary(sync: Sync) -> str:
    counts = ", ".join(f"{k}={v}" for k, v in sorted(sync.count.items())) or "nothing to do"
    return f"watchlist sync ({'daily' if sync.plan.daily else 'regular'}): {counts}. {sync.net.summary()}"


def main(argv: list[str] | None = None, env: dict | None = None, now: datetime | None = None, store: Store | None = None,
         net: Net | None = None, clock=time.monotonic) -> int:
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
    sync = Sync(store, net or Net(), now or datetime.now(timezone.utc), DAILY if "--daily" in argv else REGULAR, env, clock)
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
