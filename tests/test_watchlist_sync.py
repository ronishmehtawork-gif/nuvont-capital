"""The Team Watchlist sync, end to end against an in-memory database and a fake web. No network, no Supabase."""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from radar import watchlist_ai as ai
from radar import watchlist_net as wn
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_filings import nse_row, ratio, num, screener_html
from tests.test_watchlist_news import item, rss
from tests.test_watchlist_quotes import BHAV, D, yahoo
from tests.watchlist_fakes import FakeGemini, FakeResp, FakeSupabase, FakeWeb

IST = sync.IST
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=IST)          # a Tuesday, market open
SECRET = "sb_secret_SENTINEL0123456789abcdef"
GEMINI = "AIza-SENTINEL-gemini-key-0123456789"
URL = "https://abcdefghijklmnop.supabase.co"
USER = str(uuid.uuid4())


# ------------------------------------------------------------------------------------------------ the database ----

class MemStore:
    """Just enough of Store, with the table rules that matter here: a row is checked as a whole before the database looks
    for an existing one, so a partial row is refused for a missing NOT NULL column or a failing CHECK."""

    KEYS = {"stocks": ("ticker",), "announcements": ("source_hash",), "news_items": ("source_hash",), "stock_briefs": ("ticker", "brief_date")}

    def __init__(self):
        self.t = {"stocks": {}, "watchlist_items": [], "announcements": {}, "news_items": {}, "stock_briefs": {}}
        self.puts: list[tuple[str, list[dict], bool]] = []
        self.deleted: list[tuple[str, dict]] = []
        self.rpcs: list[tuple[str, dict]] = []
        self.fail: ws.StoreError | None = None
        self.multi = False      # a database that has had sql/watchlist_multi_asset.sql applied (asset_class, board, unit_label); off = the older one
        self._id = 0

    # setup
    def stock(self, ticker, name, segment="M", exchange="NSE", **kw):
        self.t["stocks"][ticker] = {"ticker": ticker, "name": name, "segment": segment, "exchange": exchange, **kw}
        return self

    def watch(self, ticker, scope="personal"):
        self.t["watchlist_items"].append({"user_id": USER, "ticker": ticker, "list_scope": scope})
        return self

    def rows(self, table):
        if table not in self.t:  # PostgREST: "could not find the table in the schema cache"
            raise ws.StoreError(404, "PGRST205")
        v = self.t[table]
        return list(v.values()) if isinstance(v, dict) else v

    # the Store interface
    def has_rows(self, table, column, where=None):
        if "asset_class" in column and not self.multi:
            raise ws.StoreError(400, "42703")        # PostgREST: column stocks.asset_class does not exist
        return bool(self._filter(self.rows(table), where))

    def rpc(self, name, args):
        self.rpcs.append((name, dict(args)))
        return None

    def _filter(self, rows, params):
        out = list(rows)
        for k, v in (params or {}).items():
            if k in ("select", "order", "limit", "offset"):
                continue
            op, _, val = v.partition(".")
            if op == "eq":
                out = [r for r in out if str(r.get(k)) == val]
                continue
            out = [r for r in out if (str(r[k]) >= val if op == "gte" else str(r[k]) < val)]
        order = (params or {}).get("order")
        if order:
            col, _, way = order.partition(".")
            out.sort(key=lambda r: str(r[col]), reverse=way == "desc")
        return out

    def select(self, table, params=None):
        return [dict(r) for r in self._filter(self.rows(table), params)]

    def select_in(self, table, column, values, params=None, size=100):
        vals = set(values)
        return [r for r in self.select(table, params) if r[column] in vals]

    def _check(self, table, row):
        if self.fail:
            raise self.fail
        if table == "stocks":
            p = {"exchange": "NSE", "segment": "M", **row}
            if not p.get("name"):
                raise ws.StoreError(400, "23502")
            if (p["exchange"] == "BSE") != bool(re.fullmatch(r"[0-9]{6}", p["ticker"])) or (p["exchange"] == "BSE") != (p["segment"] == "B"):
                raise ws.StoreError(400, "23514")
            bench = p["exchange"] == "BENCH"                      # stocks_asset_shape: an index or a commodity says so on every row
            if bench != (p.get("asset_class") in ("INDEX", "COMMODITY")) or bench != (p["segment"] == "X") or (bench and not p.get("unit_label")):
                raise ws.StoreError(400, "23514")
            if not bench and p.get("unit_label"):
                raise ws.StoreError(400, "23514")
        else:
            if row["ticker"] not in self.t["stocks"]:
                raise ws.StoreError(409, "23503")
            if table == "announcements" and not re.fullmatch(r"[0-9a-f]{64}", row["source_hash"]):
                raise ws.StoreError(400, "23514")
            if table == "stock_briefs" and (row["catalyst_tag"] not in ai.TAGS or len(row["bullets"]) > 6):
                raise ws.StoreError(400, "23514")

    def upsert(self, table, rows, on_conflict, ignore_duplicates=False):
        self.puts.append((table, [dict(r) for r in rows], ignore_duplicates))
        for r in rows:  # the whole batch is refused if any row is
            self._check(table, r)
        store = self.t[table]
        for r in rows:
            key = tuple(r[k] for k in self.KEYS[table])
            key = key[0] if len(key) == 1 else key
            if key in store:
                if not ignore_duplicates:
                    store[key].update(r)
                continue
            if table in ("announcements", "news_items"):
                self._id += 1
                r = {**r, "id": self._id}
            store[key] = dict(r)
        return len(rows)

    def delete(self, table, params):
        if not params:
            raise ValueError("a delete needs a filter")
        self.deleted.append((table, dict(params)))


# ------------------------------------------------------------------------------------------------- the web ----

class Web(FakeWeb):
    """Public web (get) and the AI call (post) on one session, as the real Net sees them."""

    def __init__(self, routes, answers=None):
        super().__init__(routes)
        self.ai = FakeGemini(answers or [ai_reply()])

    def post(self, url, json=None, headers=None, timeout=None):
        return self.ai.post(url, json=json, headers=headers, timeout=timeout)


def ai_reply(*bullets, tag="Corporate Action"):
    bullets = bullets or ("The company published an update about its investor meeting.", "The filing is available from the exchange.")
    text = json.dumps({"catalyst_tag": tag, "bullets": [{"t": b, "c": [0]} for b in bullets]})
    return FakeResp(200, json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}))


BHAV_MON = BHAV.replace("27-Nov-2026", "30-Nov-2026")
YAHOO_RELIANCE = yahoo([date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)], [1350.0, 1360.0, 1372.4], live=1372.4, session=date(2026, 12, 1))
SCREENER_BSE_ONLY = screener_html(ratios=[ratio("Market Cap", f"₹ {num('420')} Cr."), ratio("Current Price", f" ₹ {num('88.5')} "),
                                          ratio("High / Low", f"₹ {num('120')} / {num('70')}"), ratio("Stock P/E", num("12.0")), ratio("ROCE", f"{num('15.0')} %")]).replace("Reliance Industries Ltd", "Orient Fabrics Ltd")


def routes(drop=(), **over):
    r = {
        "finance.yahoo.com/v8/finance/chart/RELIANCE.NS": FakeResp(200, YAHOO_RELIANCE),
        "corporate-announcements": FakeResp(200, json.dumps([nse_row("RELIANCE", "1"), nse_row("SMARTEN", "2", text="Board meeting intimation"), nse_row("NOTWATCHED", "3")])),
        "sec_bhavdata_full_01122026": FakeResp(404, "not yet"),
        "sec_bhavdata_full_30112026": FakeResp(200, BHAV_MON, "text/csv"),
        "screener.in/company/RELIANCE/consolidated": FakeResp(200, screener_html()),
        "screener.in/company/500325/consolidated": FakeResp(200, SCREENER_BSE_ONLY),
        "livemint.com": FakeResp(200, rss(item("Reliance Industries Q2 profit rises", link="https://livemint.com/1", when=NOW - timedelta(hours=3))), "application/xml"),
        "news.google.com": FakeResp(200, rss(item("Reliance Industries shares rise after results", link="https://news.example.com/x", when=NOW - timedelta(hours=2))), "application/xml"),
    }
    r = {k: v for k, v in r.items() if not any(d in k for d in drop)}
    r.update(over)
    return r


def world():
    db = MemStore()
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S")
    db.stock("500325", "500325", "B", "BSE", screener_url="https://www.screener.in/company/500325/")
    for t in ("RELIANCE", "SMARTEN", "500325"):
        db.watch(t)
    return db


def run(db, web=None, argv=(), env=None, now=NOW, clock=None):
    web = web or Web(routes())
    environ = {"GEMINI_API_KEY": GEMINI, **(env or {})}
    net = wn.Net(web, sleep=lambda _x: None)
    code = sync.main(list(argv), env=environ, now=now, store=db, net=net, **({"clock": clock} if clock else {}))
    return code, web


def stock(db, t):
    return db.t["stocks"][t]


# ---------------------------------------------------------------------------------------------- off and wrong ----

def test_it_does_nothing_without_the_settings(capsys):
    class Boom:
        def get(self, *a, **k):
            raise AssertionError("the network must not be touched")
        post = get
        headers: dict = {}
    for env in ({}, {"SUPABASE_URL": URL}, {"SUPABASE_SECRET_KEY": SECRET}, {"SUPABASE_URL": "  ", "SUPABASE_SECRET_KEY": "  "}):
        assert sync.main([], env=env, net=wn.Net(Boom())) == 0
    out = capsys.readouterr().out
    assert out.count("sync is off") == 4


def test_a_wrong_key_fails_loudly_and_never_prints_it(capsys):
    for key in ("sb_publishable_ABCDEFGHIJKLMNOPQRSTUV", "eyJhbGciOiJIUzI1NiJ9.payload.sig", "not-a-key-at-all-0000000000"):
        assert sync.main([], env={"SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": key}) == 1
    out = capsys.readouterr().out
    assert out.count("::error::") == 3 and "sb_publishable_ABC" not in out and "eyJ" not in out and "not-a-key" not in out


def test_a_refused_key_stops_the_run_with_a_clear_message(capsys):
    db = world()
    db.fail = ws.StoreError(401, "")
    code, _ = run(db)
    out = capsys.readouterr().out
    assert code == 1 and "::error::Supabase refused the secret key (HTTP 401)" in out


# ----------------------------------------------------------------------------------------------- a full run ----

def test_a_full_run_updates_prices_filings_news_and_briefs(capsys):
    db = world()
    code, web = run(db)
    assert code == 0
    rel, sme, bse = stock(db, "RELIANCE"), stock(db, "SMARTEN"), stock(db, "500325")
    # prices: Yahoo for the main board, the previous session's bhavcopy for the SME stock, Screener for the BSE-only one
    assert (rel["quote_source"], rel["ltp"]) == ("yahoo", 1372.4) and rel["prev_close"] == 1360.0
    assert (sme["quote_source"], sme["ltp"]) == ("bhavcopy", 85.0) and sme["sparkline_json"] == [84.9]
    assert (bse["quote_source"], bse["ltp"]) == ("screener", 88.5) and bse["name"] == "Orient Fabrics Ltd", "a placeholder name is replaced"
    # fundamentals: Screener quotes crore, which is what is stored
    assert rel["market_cap_cr"] == 1857425.0 and rel["pe"] == 23.4 and rel["roce_pct"] == 9.4 and rel["sector"] == "Petroleum Products"
    assert rel["screener_url"] == "https://www.screener.in/company/RELIANCE/consolidated/" and rel["bse_code"] == "500325"
    assert bse["market_cap_cr"] == 420.0 and sme.get("screener_checked_at") and "market_cap_cr" not in sme, "an unfound page is remembered, not filled"
    assert rel["w52_high"] == 1612.0 and rel["w52_low"] == 1152.0, "Yahoo's 52-week range stands"
    # filings: the NSE API's, plus Screener's BSE links; its NSE-hosted link is skipped because the NSE API has those
    anns = db.rows("announcements")
    assert {a["ticker"] for a in anns} == {"RELIANCE", "SMARTEN", "500325"}
    assert not any(a["ticker"] == "NOTWATCHED" for a in anns)
    assert sorted(a["source"] for a in anns if a["ticker"] == "RELIANCE") == ["bse", "bse", "nse"], "two BSE links; the Screener NSE link is left to the NSE feed"
    assert all(a["pdf_url"].startswith("https://") for a in anns)
    # news
    news = db.rows("news_items")
    assert {n["ticker"] for n in news} == {"RELIANCE"} and {n["outlet"] for n in news} >= {"Mint"}
    assert all(stock(db, t).get("news_checked_at") for t in ("RELIANCE", "SMARTEN", "500325"))
    # briefs: one per stock that has sources, each citing its own sources
    briefs = {b["ticker"]: b for b in db.rows("stock_briefs")}
    assert set(briefs) == {"RELIANCE", "SMARTEN", "500325"} and briefs["RELIANCE"]["brief_date"] == "2026-12-01"
    assert briefs["RELIANCE"]["catalyst_tag"] == "Corporate Action" and len(briefs["RELIANCE"]["sources_json"]) >= 3
    assert len(web.ai.calls) == 3
    out = capsys.readouterr().out
    assert "watchlist sync (regular)" in out and "quotes_yahoo=1" in out and "ai_calls=3" in out


def test_every_stock_row_carries_the_columns_the_database_checks_first():
    db = world()
    run(db)
    for table, rows, _ in db.puts:
        if table == "stocks":
            for r in rows:
                assert {"ticker", "name", "exchange", "segment"} <= set(r), "a partial stock row would be refused before the update is attempted"
    assert stock(db, "500325")["exchange"] == "BSE" and stock(db, "500325")["segment"] == "B"


def test_the_partial_row_trap_is_real_in_the_stand_in():
    db = MemStore().stock("RELIANCE", "Reliance Industries Limited")
    with pytest.raises(ws.StoreError):
        db.upsert("stocks", [{"ticker": "RELIANCE", "ltp": 1.0}], "ticker")
    with pytest.raises(ws.StoreError):
        db.upsert("stocks", [{"ticker": "500325", "name": "X", "ltp": 1.0}], "ticker")


def test_a_second_run_changes_nothing_and_asks_the_ai_nothing():
    db = world()
    run(db)
    snapshot = json.dumps({t: db.rows(t) for t in ("announcements", "news_items", "stock_briefs")}, sort_keys=True, default=str)
    web = Web(routes())
    run(db, web, now=NOW + timedelta(minutes=10))
    assert json.dumps({t: db.rows(t) for t in ("announcements", "news_items", "stock_briefs")}, sort_keys=True, default=str) == snapshot
    assert not web.ai.calls, "same sources, same brief: no new AI call"
    assert not any("screener.in" in u or "news.google" in u for u, _ in web.calls), "pages looked at an hour ago are left alone"


def test_a_new_headline_regenerates_only_that_stocks_brief():
    db = world()
    run(db)
    web = Web(routes(**{"livemint.com": FakeResp(200, rss(item("Reliance Industries wins a big order", link="https://livemint.com/9", when=NOW + timedelta(minutes=5))), "application/xml")}))
    run(db, web, now=NOW + timedelta(minutes=10))
    assert len(web.ai.calls) == 1 and "Reliance Industries Limited" in web.ai.calls[0]["body"]["contents"][0]["parts"][0]["text"]


def test_a_regular_run_leaves_a_quiet_stocks_brief_alone():
    db = world()
    run(db)
    before = json.dumps(db.rows("stock_briefs"), sort_keys=True, default=str)
    web = Web(routes())
    run(db, web, now=NOW + timedelta(days=10))
    assert not web.ai.calls, "the sources are still inside the 90-day review, and nothing new came in"
    assert json.dumps(db.rows("stock_briefs"), sort_keys=True, default=str) == before


def test_when_everything_ages_out_of_the_ninety_days_the_daily_run_says_no_update_without_calling_the_ai():
    db = world()
    run(db)
    web = Web(routes())
    run(db, web, argv=("--daily",), now=NOW + timedelta(days=95))
    latest = {b["ticker"]: b for b in sorted(db.rows("stock_briefs"), key=lambda b: b["brief_date"])}
    assert all(b["catalyst_tag"] == "No Update" and b["bullets"] == [] for b in latest.values())
    assert all(b["sources_json"] == [{"k": "win", "d": "2026-12-06", "e": "2027-03-06", "ipo": False}] for b in latest.values()), "the review period is recorded"
    assert not web.ai.calls


# ------------------------------------------------------------------------------------- the 90-day brief ----

class SpyStore(MemStore):
    def __init__(self):
        super().__init__()
        self.reads: list[tuple[str, tuple, dict]] = []

    def select_in(self, table, column, values, params=None, size=100):
        self.reads.append((table, tuple(sorted(values)), dict(params or {})))
        return super().select_in(table, column, values, params, size)


def put_ann(db, i, ticker, title, days, source="nse", hours=0):
    t = (NOW - timedelta(days=days, hours=hours)).astimezone(timezone.utc).isoformat(timespec="seconds")
    db.t["announcements"][(f"{i:064x}",)] = {"id": i, "ticker": ticker, "source": source, "source_hash": f"{i:064x}", "title": title, "category": None,
                                             "detail": None, "pdf_url": "https://www.nseindia.com/a.pdf", "published_at": t}


def put_news(db, i, ticker, title, days, hours=0, outlet="Mint"):
    t = (NOW - timedelta(days=days, hours=hours)).astimezone(timezone.utc).isoformat(timespec="seconds")
    db.t["news_items"][(f"{i:064x}",)] = {"id": i, "ticker": ticker, "source_hash": f"{i:064x}", "outlet": outlet, "title": title, "snippet": None,
                                         "url": "https://livemint.com/n", "published_at": t}


def put_history(db, ticker, first_on, days=40, last_on=None, start_px=100.0):
    last = date(2026, 12, 1)
    pts = [(last - timedelta(days=days - 1 - i), start_px + i) for i in range(days)]
    db.t.setdefault("stock_history", {})[(ticker,)] = {
        "ticker": ticker, "first_on": first_on, "last_on": last_on or last.isoformat(),
        "closes": {"d": [int(d.strftime("%Y%m%d")) for d, _ in pts], "c": [c for _, c in pts]}}
    db.KEYS = {**MemStore.KEYS, "stock_history": ("ticker",)}


def briefer(db, web=None, plan=sync.DAILY, now=NOW, history=False):
    web = web or Web(routes())
    s = sync.Sync(db, wn.Net(web, sleep=lambda _x: None), now, plan, {"GEMINI_API_KEY": GEMINI})
    s.history_on = history
    return s, web


def request_of(web, n=0):
    return json.loads(web.ai.calls[n]["body"]["contents"][0]["parts"][0]["text"])


def test_the_brief_reads_the_last_ninety_days_and_records_the_period():
    db = MemStore().stock("RELIANCE", "Reliance Industries Limited", "M").watch("RELIANCE")
    put_ann(db, 1, "RELIANCE", "Financial results for the quarter", 3)
    put_ann(db, 2, "RELIANCE", "Dividend declared by the board", 45, source="bse")
    put_ann(db, 3, "RELIANCE", "Order received from a utility", 80)
    put_ann(db, 4, "RELIANCE", "Results for the earlier quarter", 100)
    put_news(db, 5, "RELIANCE", "Reliance wins a contract", 60)
    put_news(db, 6, "RELIANCE", "A story from long ago", 120)
    s, web = briefer(db)
    s.briefs(s.watched())
    [call] = web.ai.calls
    user = json.loads(call["body"]["contents"][0]["parts"][0]["text"])
    assert user["review_period"] == {"from": "2026-09-02", "to": "2026-12-01", "basis": "the last 90 days"}
    assert len(user["sources"]) == 4 and {x["kind"] for x in user["sources"]} == {"exchange filing", "news"}
    [row] = db.rows("stock_briefs")
    assert [x["id"] for x in row["sources_json"] if x["k"] != "win"] == [1, 2, 3, 5]
    assert row["sources_json"][-1] == {"k": "win", "d": "2026-09-02", "e": "2026-12-01", "ipo": False}
    assert all(x["w"] and x["d"] for x in row["sources_json"][:-1]) and {x["w"] for x in row["sources_json"][:-1]} >= {"NSE filing", "BSE filing", "Mint"}
    assert len(row["bullets"]) == 2 and all(b["g"] and b["g"][0]["d"] == "2026-11-28" for b in row["bullets"]), "tagged with the date and source of the filing cited"


def test_a_recent_ipo_is_reviewed_from_its_listing_day_with_everything_since():
    listed = (NOW.astimezone(IST).date() - timedelta(days=30)).isoformat()
    db = MemStore().stock("NEWCO", "Newco Limited", "M", listed_on=listed).watch("NEWCO")
    put_ann(db, 1, "NEWCO", "Draft offer document filed", 60)
    put_ann(db, 2, "NEWCO", "Listing of equity shares on the exchange", 30)
    put_ann(db, 3, "NEWCO", "Financial results for the half year", 4)
    put_news(db, 4, "NEWCO", "Newco IPO subscribed many times", 45)
    put_news(db, 5, "NEWCO", "Newco shares list at a premium", 29)
    s, web = briefs_for(db)
    user = request_of(web)
    assert user["review_period"] == {"from": listed, "to": "2026-12-01", "basis": "since the listing day"}
    [row] = db.rows("stock_briefs")
    assert sorted(x["id"] for x in row["sources_json"] if x["k"] != "win") == [2, 3, 5], "nothing from before the listing day"
    assert row["sources_json"][-1] == {"k": "win", "d": listed, "e": "2026-12-01", "ipo": True}


def briefs_for(db, **kw):
    s, web = briefer(db, **kw)
    s.briefs(s.watched())
    return s, web


def test_a_stock_without_a_listing_date_uses_the_first_day_of_its_price_history():
    first = (NOW.astimezone(IST).date() - timedelta(days=20)).isoformat()
    db = MemStore().stock("NEWCO", "Newco Limited", "M").watch("NEWCO")
    put_ann(db, 1, "NEWCO", "Draft offer document filed", 50)
    put_ann(db, 2, "NEWCO", "Financial results for the half year", 4)
    put_history(db, "NEWCO", first, days=20)
    _s, web = briefs_for(db, history=True)
    assert request_of(web)["review_period"]["basis"] == "since the listing day"
    assert [x["id"] for x in db.rows("stock_briefs")[0]["sources_json"] if x["k"] == "ann"] == [2]
    old = MemStore().stock("OLDCO", "Oldco Limited", "M").watch("OLDCO")
    put_ann(old, 1, "OLDCO", "Financial results for the half year", 4)
    put_history(old, "OLDCO", "2010-01-04", days=60)
    _s, web = briefs_for(old, history=True)
    assert request_of(web)["review_period"]["basis"] == "the last 90 days", "a long-listed stock is not mistaken for an IPO"


def test_the_price_move_is_one_more_numbered_source_and_the_brief_follows_the_price_week():
    db = MemStore().stock("RELIANCE", "Reliance Industries Limited", "M", screener_url="https://www.screener.in/company/RELIANCE/consolidated/").watch("RELIANCE")
    put_ann(db, 1, "RELIANCE", "Financial results for the quarter", 3)
    put_history(db, "RELIANCE", "2010-01-04", days=40)
    s, web = briefs_for(db, history=True)
    user = request_of(web)
    assert [x["kind"] for x in user["sources"]] == ["exchange filing", "price history"]
    assert "Closing price rose 39.0% from Rs 100.00 on 23 Oct 2026 to Rs 139.00 on 1 Dec 2026" in user["sources"][1]["text"]
    [row] = db.rows("stock_briefs")
    px = [x for x in row["sources_json"] if x["k"] == "px"][0]
    assert px["u"] == "https://www.screener.in/company/RELIANCE/consolidated/" and px["w"] == "Price history" and px["d"] == "2026-12-01"
    # the same day: nothing changed, so no second call
    s2, web2 = briefs_for(db, history=True)
    assert not web2.ai.calls
    # a later price week (same filings): the brief is refreshed so its price summary is not stale
    db.t["stock_history"][("RELIANCE",)]["last_on"] = "2026-12-08"
    s3, web3 = briefs_for(db, history=True)
    assert len(web3.ai.calls) == 1


def test_without_history_tables_no_price_source_is_asked_for():
    db = SpyStore().stock("RELIANCE", "Reliance Industries Limited", "M").watch("RELIANCE")
    put_ann(db, 1, "RELIANCE", "Financial results for the quarter", 3)
    _s, web = briefs_for(db, history=False)
    assert [x["kind"] for x in request_of(web)["sources"]] == ["exchange filing"]
    assert not [r for r in db.reads if r[0] == "stock_history"]


def test_a_failing_price_read_costs_only_the_price_summary():
    class Flaky(MemStore):
        def select_in(self, table, column, values, params=None, size=100):
            if table == "stock_history" and "closes" in (params or {}).get("select", ""):
                raise ws.StoreError(400, "bad")
            return super().select_in(table, column, values, params, size)
    db = Flaky().stock("RELIANCE", "Reliance Industries Limited", "M").watch("RELIANCE")
    put_ann(db, 1, "RELIANCE", "Financial results for the quarter", 3)
    put_history(db, "RELIANCE", "2010-01-04", days=40)
    _s, web = briefs_for(db, history=True)
    assert [x["kind"] for x in request_of(web)["sources"]] == ["exchange filing"] and db.rows("stock_briefs")


def test_a_regular_run_only_reads_ninety_days_for_stocks_with_something_new():
    db = SpyStore().stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S")
    db.watch("RELIANCE").watch("SMARTEN")
    for i, t in enumerate(("RELIANCE", "SMARTEN")):
        put_ann(db, 10 + i, t, "Financial results for the quarter", 20)
        db.t["stock_briefs"][(t, "2026-11-28")] = {"ticker": t, "brief_date": "2026-11-28", "input_hash": "0" * 64, "catalyst_tag": "Earnings", "bullets": []}   # both already have a brief
    s, web = briefer(db, plan=sync.REGULAR)
    s.briefs(s.watched())
    assert not web.ai.calls and len(db.rows("stock_briefs")) == 2, "a quiet regular run does not even read the 90 days"
    assert not [r for r in db.reads if "title" in r[2].get("select", "")]
    put_news(db, 20, "SMARTEN", "Smarten bags a new order", 0, hours=2)
    db.reads.clear()
    s, web = briefer(db, plan=sync.REGULAR)
    s.briefs(s.watched())
    wide = [r for r in db.reads if r[0] in ("announcements", "news_items") and "title" in r[2].get("select", "")]
    assert wide and all(r[1] == ("SMARTEN",) for r in wide), "only the stock with something new"
    assert len(web.ai.calls) == 1 and sorted((b["ticker"], b["brief_date"]) for b in db.rows("stock_briefs")) == [("RELIANCE", "2026-11-28"), ("SMARTEN", "2026-11-28"), ("SMARTEN", "2026-12-01")]
    new = [b for b in db.rows("stock_briefs") if b["brief_date"] == "2026-12-01"][0]
    assert len([x for x in new["sources_json"] if x["k"] == "ann"]) == 1, "its filing from 20 days ago is part of the review"


def test_the_daily_run_looks_at_every_watched_stock():
    db = SpyStore().stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S")
    db.watch("RELIANCE").watch("SMARTEN")
    for i, t in enumerate(("RELIANCE", "SMARTEN")):
        put_ann(db, 10 + i, t, "Financial results for the quarter", 20)
    _s, web = briefs_for(db)
    assert len(web.ai.calls) == 2 and {b["ticker"] for b in db.rows("stock_briefs")} == {"RELIANCE", "SMARTEN"}


def test_a_database_without_the_listing_date_column_still_gets_its_briefs():
    class NoListing(MemStore):
        def select_in(self, table, column, values, params=None, size=100):
            if table == "stocks" and "listed_on" in (params or {}).get("select", ""):
                raise ws.StoreError(400, "42703")
            return super().select_in(table, column, values, params, size)
    db = NoListing().stock("RELIANCE", "Reliance Industries Limited", "M", listed_on="2026-11-10").watch("RELIANCE")
    put_ann(db, 1, "RELIANCE", "Financial results for the quarter", 3)
    s, web = briefer(db)
    stocks = s.watched()
    assert [x["ticker"] for x in stocks] == ["RELIANCE"] and s.count["listing_dates_unavailable"] == 1 and "listed_on" not in s.columns
    s.briefs(stocks)
    assert len(web.ai.calls) == 1
    other = NoListing().stock("X", "X Limited", "M").watch("X")
    other.fail = None
    class Down(NoListing):
        def select_in(self, table, column, values, params=None, size=100):
            if table == "stocks":
                raise ws.StoreError(503, "")
            return super().select_in(table, column, values, params, size)
    s2, _ = briefer(Down().stock("X", "X Limited", "M").watch("X"))
    with pytest.raises(ws.StoreError):
        s2.watched()


def test_the_ai_budget_still_caps_the_calls_in_a_run():
    db = MemStore()
    for i in range(5):
        t = f"STK{i}"
        db.stock(t, f"Stock {i} Limited", "M").watch(t)
        put_ann(db, 100 + i, t, "Financial results for the quarter", 5)
    s, web = briefer(db, plan=sync.Plan(daily=True, nse_days=4, screener_s=0, screener_min_age_h=0, google_max=0, google_min_age_h=0, ai_max=2))
    s.briefs(s.watched())
    assert len(web.ai.calls) == 2 and len(db.rows("stock_briefs")) == 2


def test_the_first_news_search_for_a_stock_reaches_back_ninety_days_and_later_ones_three():
    db = world()
    web = Web(routes())
    run(db, web)
    first = [u for u, _ in web.calls if "news.google.com" in u]
    assert first and all("when%3A90d" in u for u in first)
    web2 = Web(routes())
    run(db, web2, now=NOW + timedelta(hours=5))
    later = [u for u, _ in web2.calls if "news.google.com" in u]
    assert later and all("when%3A3d" in u for u in later)


CONSENT = FakeResp(200, "<html><head><title>Before you continue</title></head><body><form>Accept all</form></body></html>", "text/html")
NO_HEADLINES = FakeResp(200, rss(), "application/xml")


def news_stamps(db):
    return {t: stock(db, t).get("news_checked_at") for t in ("RELIANCE", "SMARTEN", "500325")}


def google_rows(db):
    return [n for n in db.rows("news_items") if n["outlet"] != "Mint"]


def test_a_google_reply_that_is_not_a_feed_does_not_mark_the_stock_checked_and_it_is_asked_again_next_run(capsys):
    db = world()
    web = Web(routes(**{"news.google.com": CONSENT}))
    code, _ = run(db, web)
    out = capsys.readouterr().out
    assert code == 0
    assert not any(news_stamps(db).values()), "an unreadable answer is not a look-up, so no stock is stamped"
    assert not google_rows(db)
    first = [u for u, _ in web.calls if "news.google.com" in u]
    assert first and all("when%3A90d" in u for u in first)
    assert "google_unreadable=2" in out and "google_checked=0" in out and "google_failed=2" in out and "google_searches=2" in out, "it stops after two unreadable answers in a row"
    # the next run, Google answering properly: every stock is still new to the news search, so the wide search is made
    web2 = Web(routes())
    run(db, web2, now=NOW + timedelta(hours=5))
    again = [u for u, _ in web2.calls if "news.google.com" in u]
    assert len(again) == 3 and all("when%3A90d" in u for u in again)
    assert all(news_stamps(db).values()) and google_rows(db)


def test_a_stock_already_checked_keeps_its_old_stamp_when_the_next_answer_is_not_a_feed():
    db = world()
    old = (NOW - timedelta(hours=10)).isoformat()
    for t in ("RELIANCE", "SMARTEN", "500325"):
        stock(db, t)["news_checked_at"] = old
    web = Web(routes(**{"news.google.com": CONSENT}))
    run(db, web)
    assert set(news_stamps(db).values()) == {old}
    assert all("when%3A3d" in u for u, _ in web.calls if "news.google.com" in u), "an earlier check means the short window"


def test_a_readable_feed_with_no_headlines_still_marks_the_stock_checked(capsys):
    db = world()
    web = Web(routes(**{"news.google.com": NO_HEADLINES}))
    code, _ = run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and all(news_stamps(db).values()), "looked and found none is a real result"
    assert not google_rows(db)
    assert "google_checked=3" in out and "google_failed=0" in out and "google_headlines=0" in out and "google_unreadable" not in out
    # and the next run uses the short window, since each stock has now had its first search
    web2 = Web(routes(**{"news.google.com": NO_HEADLINES}))
    run(db, web2, now=NOW + timedelta(hours=5))
    assert all("when%3A3d" in u for u, _ in web2.calls if "news.google.com" in u)


def test_a_refused_google_search_is_a_failed_check_and_the_stock_is_not_stamped(capsys):
    db = world()
    code, _ = run(db, Web(routes(**{"news.google.com": FakeResp(429, "slow down", "text/plain")})))
    out = capsys.readouterr().out
    assert code == 0 and not any(news_stamps(db).values())
    assert "google_checked=0" in out and "google_failed=1" in out and "google_unreadable" not in out


def test_one_odd_google_answer_does_not_stop_the_other_stocks_being_checked(capsys):
    db = world()
    seen = []

    def sometimes_consent(url, headers):
        seen.append(url)
        return CONSENT if len(seen) == 1 else FakeResp(200, rss(item("Reliance Industries shares rise after results", link="https://news.example.com/x", when=NOW - timedelta(hours=2))), "application/xml")

    run(db, Web(routes(**{"news.google.com": sometimes_consent})))
    out = capsys.readouterr().out
    stamps = news_stamps(db)
    assert sum(1 for v in stamps.values() if v) == 2 and sum(1 for v in stamps.values() if not v) == 1, "only the stock whose answer was unreadable stays unstamped"
    assert "google_searches=3" in out and "google_checked=2" in out and "google_failed=1" in out and "google_unreadable=1" in out
    # that stock is the first asked next run, with the wide search, because it has never had a readable answer
    web2 = Web(routes())
    run(db, web2, now=NOW + timedelta(hours=5))
    wide = [u for u, _ in web2.calls if "news.google.com" in u and "when%3A90d" in u]
    assert len(wide) == 1 and all(news_stamps(db).values())


def test_the_run_summary_counts_news_searches_without_naming_a_stock_a_headline_or_a_company(capsys):
    db = world()
    code, _ = run(db)
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("watchlist sync ("))
    assert code == 0
    # three searches, all readable; the one headline that names a company is kept and the other two searches' headline is dropped
    assert "google_searches=3" in line and "google_checked=3" in line and "google_failed=0" in line
    assert "google_headlines=1" in line and "google_unmatched=2" in line
    for secret in ("RELIANCE", "SMARTEN", "500325", "NOTWATCHED", "Reliance", "Smarten", "Orient", "Industries", "shares rise", "after results",
                   "news.example.com", "livemint.com/1", "Power Systems"):
        assert secret not in out, f"{secret!r} must never reach the public log"
    # the counts are all plain integers
    assert all(re.fullmatch(r"google_\w+=\d+", part.strip()) for part in line.split(". ")[0].split(", ") if part.strip().startswith("google_"))


def test_the_summary_log_stays_free_of_tickers_when_google_fails_too(capsys):
    db = world()
    run(db, Web(routes(**{"news.google.com": CONSENT})))
    out = capsys.readouterr().out
    for secret in ("RELIANCE", "SMARTEN", "500325", "Reliance", "Smarten", "Before you continue", "Accept all"):
        assert secret not in out


def test_without_a_gemini_key_nothing_is_summarised_and_nothing_is_asked():
    db = world()
    web = Web(routes())
    code = sync.main([], env={}, now=NOW, store=db, net=wn.Net(web, sleep=lambda _x: None))
    assert code == 0 and not db.rows("stock_briefs") and not web.ai.calls and db.rows("announcements")


def test_the_nse_switch_turns_off_the_nse_request_and_keeps_screeners_nse_links():
    db = world()
    code, web = run(db, env={"WATCHLIST_NSE_ANNOUNCEMENTS": "off"})
    assert code == 0 and not any("corporate-announcements" in u for u, _ in web.calls)
    rel = [a for a in db.rows("announcements") if a["ticker"] == "RELIANCE"]
    assert sorted(a["source"] for a in rel) == ["bse", "bse", "nse"] and not any("nseindia.in" in (a["pdf_url"] or "") for a in rel)
    assert any("nsearchives.nseindia.com" in a["pdf_url"] for a in rel), "the Screener NSE-hosted link stands in"


# --------------------------------------------------------------------------------- failure and politeness ----

def test_one_failing_step_does_not_stop_the_others_and_never_prints_its_message(monkeypatch, capsys):
    def boom(self, stocks):
        raise RuntimeError(f"secret detail {SECRET}")
    monkeypatch.setattr(sync.Sync, "news", boom)
    db = world()
    code, web = run(db)
    out = capsys.readouterr().out
    assert code == 0 and "::warning::news: failed (RuntimeError)" in out and "steps_failed=1" in out
    assert SECRET not in out and "secret detail" not in out
    assert db.rows("stock_briefs") and stock(db, "RELIANCE")["ltp"] == 1372.4


def test_a_database_outage_in_one_step_is_reported_and_the_run_continues(capsys):
    class Flaky(MemStore):
        def upsert(self, table, rows, on_conflict, ignore_duplicates=False):
            if table == "news_items":
                raise ws.StoreError(503, "")
            return super().upsert(table, rows, on_conflict, ignore_duplicates)
    db = Flaky()
    db.t = world().t
    code, _ = run(db)
    out = capsys.readouterr().out
    assert code == 0 and "::warning::news: the database did not take it (Supabase request failed (HTTP 503))" in out and db.rows("stock_briefs")


def test_one_rejected_row_costs_only_itself():
    db = MemStore().stock("RELIANCE", "Reliance Industries Limited")
    s = sync.Sync(db, wn.Net(Web({})), NOW, sync.REGULAR, {})
    good = {"ticker": "RELIANCE", "name": "Reliance Industries Limited", "exchange": "NSE", "segment": "M", "ltp": 5.0}
    bad = {"ticker": "RELIANCE", "ltp": 6.0}
    assert s.put("stocks", [good, bad, {**good, "ltp": 7.0}], "ticker") == 2
    assert s.count["rows_rejected"] == 1 and stock(db, "RELIANCE")["ltp"] == 7.0


def test_a_refused_scraper_host_is_not_asked_again_and_the_run_still_finishes():
    db = world()
    web = Web(routes(drop=("screener.in", "finance.yahoo.com"), **{"screener.in": FakeResp(403, "no"), "finance.yahoo.com": FakeResp(429, "slow")}))
    code, _ = run(db, web)
    assert code == 0
    assert sum("screener.in" in u for u, _ in web.calls) == 1, "one refusal and Screener is left alone"
    assert sum("finance.yahoo.com" in u for u, _ in web.calls) == 1
    assert stock(db, "RELIANCE").get("ltp") is None or stock(db, "RELIANCE")["quote_source"] != "yahoo"


def test_screener_pages_are_fetched_stalest_first_within_the_time_budget():
    db = world()
    stock(db, "RELIANCE")["screener_checked_at"] = (NOW - timedelta(hours=9)).astimezone(timezone.utc).isoformat()
    stock(db, "SMARTEN")["screener_checked_at"] = (NOW - timedelta(hours=30)).astimezone(timezone.utc).isoformat()
    stock(db, "500325")["screener_checked_at"] = (NOW - timedelta(hours=20)).astimezone(timezone.utc).isoformat()

    class Tick:
        t = 0.0

        def __call__(self):
            v, self.t = self.t, self.t + 60
            return v
    web = Web(routes())
    run(db, web, clock=Tick())
    asked = [re.search(r"company/([A-Z0-9]+)", u).group(1) for u, _ in web.calls if "screener.in/company/" in u]
    assert set(asked) == {"SMARTEN", "500325"}, "the two stalest pages fit the budget; the freshest is left for the next run"
    assert asked[0] == "SMARTEN", "stalest first"


def test_secrets_stay_where_they_belong_and_the_log_names_no_stock_or_person(capsys):
    db = world()
    code, web = run(db)
    out, err = capsys.readouterr()
    text = out + err
    for secret in (SECRET, GEMINI, "sb_secret_", "AIza"):
        assert secret not in text
    for private in ("RELIANCE", "SMARTEN", "500325", USER, "Reliance Industries"):
        assert private not in text, "the log holds counts and host names only"
    assert not any(GEMINI in u or GEMINI in json.dumps(h) for u, h in web.calls), "the scrapers never see the AI key"
    assert not any(SECRET in u or SECRET in json.dumps(h) for u, h in web.calls)
    assert all(c["headers"].get("x-goog-api-key") == GEMINI for c in web.ai.calls) and not any(GEMINI in c["url"] for c in web.ai.calls)


def test_the_real_store_talks_to_supabase_with_its_own_identity_only():
    fake = FakeSupabase()
    store = ws.Store(URL, SECRET, session=fake, sleep=lambda _x: None)
    code = sync.main([], env={"GEMINI_API_KEY": GEMINI}, now=NOW, store=store, net=wn.Net(Web({})))
    assert code == 0 and fake.calls
    for c in fake.calls:
        assert c["url"].startswith(URL + "/rest/v1/") and c["headers"]["apikey"] == SECRET
        assert c["headers"]["User-Agent"] == "NuvontWatchlistSync/1.0" and "Authorization" not in c["headers"]


# ---------------------------------------------------------------------------------------------------- daily ----

def test_the_daily_run_reaches_further_prunes_old_rows_and_refreshes_the_symbols(monkeypatch, tmp_path):
    f = tmp_path / "symbols.json"
    f.write_text(json.dumps({"seg": {"M": {"rows": [{"s": "RELIANCE", "n": "Reliance Industries Limited", "se": "EQ", "ls": "1995-11-29"}]}, "S": {"rows": []}}}))
    monkeypatch.setattr(sync, "SYMBOLS", f)
    db = world()
    code, web = run(db, argv=["--daily"])
    assert code == 0
    assert any("from_date=27-11-2026" in u for u, _ in web.calls), "four days back, not two"
    cut = (NOW - timedelta(days=180)).astimezone(timezone.utc).isoformat(timespec="seconds")
    year = (NOW - timedelta(days=365)).astimezone(timezone.utc).isoformat(timespec="seconds")
    assert ("announcements", {"published_at": f"lt.{year}"}) in db.deleted, "filings are kept for a year"
    assert ("news_items", {"published_at": f"lt.{cut}"}) in db.deleted
    assert ("stock_briefs", {"brief_date": "lt.2026-06-04"}) in db.deleted
    assert any(t == "stocks" and r[0].get("series") == "EQ" for t, r, _ in db.puts), "the daily run refreshes the symbol list"
    regular = world()
    run(regular)
    assert not regular.deleted and not any(r[0].get("series") for t, r, _ in regular.puts if t == "stocks" and r and "series" in r[0])


def test_the_table_is_seeded_once_when_empty(monkeypatch, tmp_path):
    f = tmp_path / "symbols.json"
    f.write_text(json.dumps({"seg": {"M": {"rows": [{"s": "ABC", "n": "Abc Limited", "se": "EQ"}]}, "S": {"rows": [{"s": "XYZ", "n": "Xyz Limited", "se": "ST", "ls": "2026-11-27"}]}}}))
    monkeypatch.setattr(sync, "SYMBOLS", f)
    db = MemStore()
    code, _ = run(db)
    assert code == 0 and set(db.t["stocks"]) == {"ABC", "XYZ"} and stock(db, "XYZ")["segment"] == "S" and stock(db, "XYZ")["listed_on"] == "2026-11-27"
    puts_before = len(db.puts)
    run(db)
    assert len(db.puts) == puts_before, "a table that has rows is not seeded again on a regular run"


# ------------------------------------------------------------------------------------------------- the helpers ----

def test_seed_rows_skip_what_the_table_could_not_hold():
    data = {"seg": {"M": {"rows": [
        {"s": "OK1", "n": "Fine Limited", "se": "EQ", "ls": "2020-01-02"}, {"s": "ok2", "n": "Lower Limited"},
        {"s": "500325", "n": "Six Digits Limited"}, {"s": "BAD/1", "n": "Slash"}, {"s": "NONAME", "n": ""}, "junk", {"s": "M&M", "n": "Mahindra &amp; Mahindra Limited", "se": "EQ"},
        {"s": "LONGSERIES", "n": "Long Series Limited", "se": "TOOLONG", "ls": "not-a-date"}, {"s": "OK1", "n": "Duplicate"}]},
        "S": {"rows": [{"s": "OK1", "n": "Same symbol in SME"}, {"s": "SME1", "n": "Sme Limited", "se": "ST"}]}}}
    got = {r["ticker"]: r for r in sync.seed_rows(data)}
    assert sorted(got) == ["LONGSERIES", "M&M", "OK1", "OK2", "SME1"]
    assert got["OK1"]["name"] == "Fine Limited" and got["OK1"]["segment"] == "M" and got["OK1"]["listed_on"] == "2020-01-02"
    assert "series" not in got["LONGSERIES"] and "listed_on" not in got["LONGSERIES"] and got["SME1"]["segment"] == "S"
    assert sync.seed_rows({}) == [] and sync.seed_rows({"seg": {"M": None}}) == []


def test_the_real_symbol_file_seeds_cleanly():
    from pathlib import Path
    data = json.loads(Path(sync.SYMBOLS).read_text(encoding="utf-8"))
    rows = sync.seed_rows(data)
    assert len(rows) > 3000
    db = MemStore()
    db.upsert("stocks", rows, "ticker")
    assert len(db.t["stocks"]) == len(rows)
    assert all(len(r["name"]) <= 160 and re.fullmatch(r"[A-Z0-9&.-]{1,30}", r["ticker"]) for r in rows)


def test_yahoo_is_due_often_in_the_session_and_until_the_close_is_in():
    def at(h, m, s=0, d=1):
        return datetime(2026, 12, d, h, m, s, tzinfo=IST).astimezone(timezone.utc).isoformat()
    y = lambda asof: {"quote_source": "yahoo", "quote_asof": asof}
    assert sync.yahoo_due({}, NOW) and sync.yahoo_due({"quote_source": "bhavcopy", "quote_asof": at(15, 0)}, NOW)
    assert sync.yahoo_due(y(at(14, 50)), NOW) and not sync.yahoo_due(y(at(14, 58)), NOW)
    after = datetime(2026, 12, 1, 16, 30, tzinfo=IST)
    assert not sync.yahoo_due(y(at(15, 29, 40)), after) and sync.yahoo_due(y(at(15, 0)), after)
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=IST)
    assert not sync.yahoo_due(y(at(15, 29, 50, d=4)), sat) and sync.yahoo_due(y(at(15, 0, d=3)), sat)
    assert sync.last_close(sat) == datetime(2026, 12, 4, 15, 30, tzinfo=IST)
    assert sync.last_close(datetime(2026, 12, 1, 8, 0, tzinfo=IST)) == datetime(2026, 11, 30, 15, 30, tzinfo=IST)
    assert sync.last_close(datetime(2026, 12, 7, 8, 0, tzinfo=IST)) == datetime(2026, 12, 4, 15, 30, tzinfo=IST), "Monday morning looks back to Friday"


def test_quote_from_price_keeps_one_chart_point_a_day_and_leaves_the_day_range_empty():
    from radar import watchlist_quotes as wq
    q = wq.quote_from_price("88.5", NOW, [80.0], "2026-11-30T09:00:00+00:00")
    assert q["sparkline"] == [80.0, 88.5] and q["day_high"] is None and q["volume"] is None and q["source"] == "screener"
    again = wq.quote_from_price(90, NOW + timedelta(hours=1), q["sparkline"], q["asof"].isoformat())
    assert again["sparkline"] == [80.0, 90.0], "the same day replaces its point instead of adding one"
    assert wq.quote_from_price(None, NOW, [1.0], None) is None and wq.quote_from_price(-3, NOW, [1.0], None) is None
    late = datetime(2026, 12, 1, 1, 0, tzinfo=IST)  # 19:30 UTC the day before: still a new IST day
    assert wq.quote_from_price(5, late, [4.0], "2026-11-30T09:00:00+00:00")["sparkline"] == [4.0, 5.0]


def test_the_workflow_files_never_pass_the_secret_to_the_scrapers():
    from pathlib import Path
    for p in Path(__file__).resolve().parent.parent.glob("radar/watchlist_*.py"):
        text = p.read_text(encoding="utf-8")
        if p.name in ("watchlist_store.py", "watchlist_sync.py"):
            continue
        assert "SUPABASE_SECRET_KEY" not in text and "sb_secret_" not in text.replace("sb_secret_...", ""), p.name


# ------------------------------------------------------------------------------ the whole market's filings, not only the watched ----

def market_world():
    db = world()
    db.stock("OTHERCO", "Other Company Limited", "M").stock("TINYSME", "Tiny Sme Limited", "S")    # known to the database, on nobody's watchlist
    return db


def by_index(url, headers=None):
    sym = "TINYSME" if "index=sme" in url else "OTHERCO"
    day = re.search(r"from_date=(\d\d)-(\d\d)-(\d{4})", url)
    when = f"{day.group(3)}-{day.group(2)}-{day.group(1)} 10:00:00"
    return FakeResp(200, json.dumps([nse_row(sym, f"{sym}{day.group(0)}", when=when), nse_row("NEVERHEARD", "z", when=when)]))


def test_the_regular_run_also_stores_today_s_filings_of_stocks_nobody_watches():
    db = market_world()
    code, web = run(db, Web(routes(**{"corporate-announcements": by_index})))
    asked = [u for u, _ in web.calls if "corporate-announcements" in u and "from_date=01-12-2026&to_date=01-12-2026" in u]
    assert code == 0 and sum("index=sme" in u for u in asked) == 1 and sum("index=sme" not in u for u in asked) >= 1
    anns = db.rows("announcements")
    assert {"OTHERCO", "TINYSME"} <= {a["ticker"] for a in anns} and "NEVERHEARD" not in {a["ticker"] for a in anns}, "only stocks the database knows"
    assert all(a["source"] == "nse" for a in anns if a["ticker"] in ("OTHERCO", "TINYSME"))


def test_the_daily_run_reads_four_days_of_the_whole_market_in_both_indexes(monkeypatch, tmp_path):
    f = tmp_path / "symbols.json"
    f.write_text(json.dumps({"seg": {"M": {"rows": []}, "S": {"rows": []}}}))
    monkeypatch.setattr(sync, "SYMBOLS", f)
    db = market_world()
    code, web = run(db, Web(routes(**{"corporate-announcements": by_index})), argv=["--daily"])
    urls = [u for u, _ in web.calls if "corporate-announcements" in u]
    for d in ("01-12-2026", "30-11-2026", "29-11-2026", "28-11-2026"):
        for idx in ("index=equities", "index=sme"):
            assert any(f"from_date={d}&to_date={d}" in u and idx in u for u in urls), (d, idx)
    assert code == 0 and len({a["ticker"] for a in db.rows("announcements")} & {"OTHERCO", "TINYSME"}) == 2


def test_a_repeat_of_the_market_wide_read_adds_nothing_new():
    db = market_world()
    run(db, Web(routes(**{"corporate-announcements": by_index})))
    first = len(db.rows("announcements"))
    run(db, Web(routes(**{"corporate-announcements": by_index})))
    assert len(db.rows("announcements")) == first


def test_nse_refusing_the_market_wide_read_does_not_fail_the_run(capsys):
    db = market_world()
    code, web = run(db, Web(routes(**{"corporate-announcements": FakeResp(403, "denied")})))
    out = capsys.readouterr().out
    assert code == 0 and "filings_market_failed" in out and "nse_unavailable=1" in out
    assert len([u for u, _ in web.calls if "corporate-announcements" in u]) == 1, "a refused host is not asked again"


def test_the_nse_switch_also_turns_off_the_market_wide_read():
    db = market_world()
    code, web = run(db, Web(routes(**{"corporate-announcements": by_index})), env={"WATCHLIST_NSE_ANNOUNCEMENTS": "off"})
    assert code == 0 and not any("corporate-announcements" in u for u, _ in web.calls)
    assert not {"OTHERCO", "TINYSME"} & {a["ticker"] for a in db.rows("announcements")}


def test_the_daily_run_also_reads_weekdays_before_its_window_that_never_got_the_whole_market(monkeypatch, tmp_path):
    f = tmp_path / "symbols.json"
    f.write_text(json.dumps({"seg": {"M": {"rows": []}, "S": {"rows": []}}}))
    monkeypatch.setattr(sync, "SYMBOLS", f)
    db = market_world()
    full = [{"source_hash": f"h{i}", "ticker": "OTHERCO", "published_at": "2026-11-23T08:00:00+00:00", "title": "t", "source": "nse"} for i in range(150)]
    db.t["announcements"] = {r["source_hash"]: r for r in full}       # Monday 23 Nov already holds a whole day; the other weekdays do not
    code, web = run(db, Web(routes(**{"corporate-announcements": by_index})), argv=["--daily"])
    asked = {re.search(r"from_date=(\S+?)&", u).group(1) for u, _ in web.calls if "corporate-announcements" in u}
    assert code == 0 and "23-11-2026" not in asked, "a day that holds a whole market read is not asked again"
    assert {"20-11-2026", "19-11-2026", "27-11-2026"} <= asked, "thin weekdays just before the four-day window are read"
    assert "21-11-2026" not in asked and "22-11-2026" not in asked, "Saturdays and Sundays before the window are not asked for"
    assert len({d for d in asked if d not in ("01-12-2026", "30-11-2026", "29-11-2026", "28-11-2026")}) == sync.MARKET_CATCHUP_MAX, "and no more than the cap in one run"
    assert any("index=sme" in u and "from_date=27-11-2026" in u for u, _ in web.calls)
