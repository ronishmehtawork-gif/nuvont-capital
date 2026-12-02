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
        self.fail: ws.StoreError | None = None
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
        return bool(self._filter(self.rows(table), where))

    def _filter(self, rows, params):
        out = list(rows)
        for k, v in (params or {}).items():
            if k in ("select", "order", "limit", "offset"):
                continue
            op, _, val = v.partition(".")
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


def test_when_sources_age_out_the_brief_says_no_update_without_calling_the_ai():
    db = world()
    run(db)
    web = Web(routes())
    run(db, web, now=NOW + timedelta(days=10))
    latest = {b["ticker"]: b for b in sorted(db.rows("stock_briefs"), key=lambda b: b["brief_date"])}
    assert all(b["catalyst_tag"] == "No Update" and b["bullets"] == [] for b in latest.values())
    assert not web.ai.calls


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
