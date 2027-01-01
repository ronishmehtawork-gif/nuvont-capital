"""Indices and commodities in the Team Watchlist worker: the list, Yahoo's chart answer, when a figure is due, which headlines
belong to a benchmark, and the sync steps that price them. Offline fixtures only: no network, no Supabase, and every company
named here is invented."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from radar import watchlist_ai as ai
from radar import watchlist_assets as wa
from radar import watchlist_net as wn
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_filings import screener_html
from tests.test_watchlist_history_sync import HistStore, hist_routes
from tests.test_watchlist_news import item, rss
from tests.test_watchlist_sync import NOW, MemStore, Web, ai_reply, routes, run, stock
from tests.watchlist_fakes import FakeResp

IST = timezone(timedelta(hours=5, minutes=30))
SQL = Path(__file__).resolve().parent.parent / "sql" / "watchlist_multi_asset.sql"


# ------------------------------------------------------------------------------------------------- fixtures ----

def weekdays(end: date, n: int) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def chart(closes, end=date(2026, 12, 1), offset=19800, currency="INR", live=None, volume=0, session: datetime | None = None, **meta):
    """Yahoo's chart answer for one benchmark: `closes` oldest first, one daily bar per weekday ending on `end`, each stamped at local noon."""
    days = weekdays(end, len(closes))
    ts = [int(datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp()) - offset for d in days]
    sess = session or datetime(end.year, end.month, end.day, 12, tzinfo=timezone.utc) - timedelta(seconds=offset)
    m = {"currency": currency, "gmtoffset": offset, "regularMarketPrice": live if live is not None else closes[-1],
         "regularMarketTime": int(sess.timestamp()), "regularMarketVolume": volume, **meta}
    q = {"close": closes, "open": [None if c is None else c - 1 for c in closes], "high": [None if c is None else c + 2 for c in closes],
         "low": [None if c is None else c - 3 for c in closes]}
    return json.dumps({"chart": {"result": [{"meta": m, "timestamp": ts, "indicators": {"quote": [q]}}], "error": None}})


def rising(n=25, start=24000.0, step=10.0):
    return [round(start + i * step, 2) for i in range(n)]


def bench_routes(now=NOW, n=25, **over):
    """A chart answer for every benchmark, stamped at `now`, with its own level so each can be told apart."""
    r = {}
    for i, a in enumerate(wa.CATALOG):
        base = 100.0 + i * 7 if a.kind == "COMMODITY" else 20000.0 + i * 100
        r[f"chart/{quote(a.yahoo, safe='')}?"] = FakeResp(200, chart(rising(n, base, 1.5), currency="USD" if a.kind == "COMMODITY" else "INR",
                                                                    offset=-18000 if a.kind == "COMMODITY" else 19800,
                                                                    session=now.astimezone(timezone.utc)))
    r.update(over)
    return r


def bench_db(store_cls=MemStore, multi=True):
    db = store_cls()
    db.multi = multi
    for r in wa.rows():
        db.stock(r["ticker"], r["name"], r["segment"], r["exchange"], asset_class=r["asset_class"], unit_label=r["unit_label"])
    return db


def yahoo_calls(web):
    return [u for u, _h in web.calls if "finance.yahoo.com/v8/finance/chart/" in u and re.search(r"chart/(%5E|[A-Z]{2,3}%3D)", u)]


# --------------------------------------------------------------------------------------------------- the list ----

def seed_rows_from_sql():
    text = SQL.read_text(encoding="utf-8")
    return re.findall(r"\('((?:IDX|CMD)-[A-Z0-9]+)',\s*'BENCH',\s*'X',\s*'([^']+)',\s*'(INDEX|COMMODITY)',\s*'([^']+)'\)", text)


def test_the_list_is_the_one_in_the_sql_file():
    sql = seed_rows_from_sql()
    assert len(sql) == 28 == len(wa.CATALOG)
    assert [(a.ticker, a.name, a.kind, a.unit) for a in wa.CATALOG] == sql
    assert (wa.INDEX_COUNT, wa.COMMODITY_COUNT) == (19, 9)


def test_every_benchmark_ticker_obeys_the_tables_rules_and_every_quote_symbol_is_its_own():
    for a in wa.CATALOG:
        assert re.fullmatch(r"(IDX|CMD)-[A-Z0-9]{2,20}", a.ticker) and a.ticker.startswith("IDX-" if a.kind == "INDEX" else "CMD-")
        assert a.kind == "INDEX" or a.unit != "pts"
        assert (a.kind == "INDEX") == (a.unit == "pts")
    assert len({a.ticker for a in wa.CATALOG}) == len({a.yahoo for a in wa.CATALOG}) == len({a.name for a in wa.CATALOG}) == 28
    assert all(s in wa.BY_TICKER for s in wa.STRIP) and len(wa.STRIP) == 4


def test_the_quote_symbol_is_sent_url_safe_and_never_reaches_the_database():
    assert wa.chart_url("IDX-NIFTY50", True).endswith("/%5ENSEI?range=1y&interval=1d")
    assert wa.chart_url("CMD-GOLD", False).endswith("/GC%3DF?range=5d&interval=1d")
    assert wa.page_url("CMD-GOLD") == "https://finance.yahoo.com/quote/GC%3DF"
    for r in wa.rows():
        assert not any(c in json.dumps(r) for c in "^=")


def test_a_stored_row_that_disagrees_with_the_list_is_noticed():
    ok = dict(wa.rows()[0])
    assert not wa.differs(ok) and wa.differs({**ok, "unit_label": "USD/oz"}) and wa.differs({**ok, "name": "NIFTY FIFTY"}) and not wa.differs({"ticker": "RELIANCE"})
    assert wa.base_columns({"ticker": "CMD-GOLD"}) == {"asset_class": "COMMODITY", "unit_label": "USD/oz"} and wa.base_columns({"ticker": "RELIANCE"}) == {}


# ------------------------------------------------------------------------------------------------- the chart ----

def test_an_index_chart_gives_a_quote_and_its_daily_closes():
    got = wa.parse_chart(chart(rising(25), live=24260.55, volume=0, fiftyTwoWeekHigh=26277.35, fiftyTwoWeekLow=21281.45))
    q = got["quote"]
    assert q["ltp"] == 24260.55 and q["prev_close"] == 24230.0, "the previous bar is the previous close"
    assert q["day_open"] == 24239.0 and q["day_high"] == 24242.0 and q["day_low"] == 24237.0
    assert (q["w52_high"], q["w52_low"]) == (26277.35, 21281.45) and q["volume"] is None, "an index has no volume, and 0 is not stored"
    assert q["source"] == "yahoo" and q["sparkline"][-1] == 24260.55 and len(q["sparkline"]) == 25
    assert got["bars"][-1][0] == date(2026, 12, 1) and got["bars"][0][0] == weekdays(date(2026, 12, 1), 25)[0]


def test_a_commodity_in_dollars_is_read_in_the_exchanges_own_time_zone():
    # a New York contract: the last bar is stamped 12:00 New York time, which is 22:30 the same day in India, not the next one
    got = wa.parse_chart(chart([2650.1, 2661.7, 2655.0] + rising(20, 2640, 1.0), offset=-18000, currency="USD", live=2701.9, volume=412000))
    assert got["quote"]["ltp"] == 2701.9 and got["quote"]["volume"] == 412000
    assert got["bars"][-1][0] == date(2026, 12, 1) and got["bars"][-2][0] == date(2026, 11, 30)


def test_a_live_price_from_a_day_that_has_no_bar_yet_takes_the_last_bar_as_the_previous_close_and_has_no_open():
    # the feed's live price is from Tuesday 1 December, but its last daily bar is Friday 27 November
    late = chart(rising(25), end=date(2026, 11, 27), live=24300.0, session=datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc))
    got = wa.parse_chart(late)
    assert got["quote"]["prev_close"] == 24240.0 and got["quote"]["day_open"] is None and got["quote"]["ltp"] == 24300.0
    assert got["bars"][-1][0] == date(2026, 11, 27) and got["quote"]["sparkline"][-1] == 24240.0


@pytest.mark.parametrize("bad", ["", "not json", "{}", json.dumps({"chart": {"result": None}}), json.dumps({"chart": {"result": []}}),
                                 json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [], "indicators": {"quote": [{}]}}]}}),
                                 json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [1], "indicators": {"quote": [{"close": [None]}]}}]}}),
                                 json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [1], "indicators": {"quote": [{"close": [-5.0]}]}}]}})])
def test_an_unusable_chart_gives_no_quote(bad):
    assert wa.parse_chart(bad) is None


def test_gaps_in_the_closes_are_skipped_not_read_as_zero():
    closes = rising(25)
    closes[10] = None
    closes[11] = 0
    got = wa.parse_chart(chart(closes))
    assert len(got["bars"]) == 23 and all(c > 0 for _d, c in got["bars"])


def test_a_year_of_closes_becomes_one_history_row_with_its_extremes():
    bars = [(d, c) for d, c in zip(weekdays(date(2026, 12, 1), 30), [100 + i % 7 for i in range(30)])]
    cols = wa.history_columns(bars)
    assert cols["points"] == 30 and cols["first_on"] == bars[0][0].isoformat() and cols["last_on"] == "2026-12-01"
    assert cols["ath"] == 106 and cols["atl"] == 100 and cols["closes"]["d"][-1] == 20261201 and len(cols["closes"]["c"]) == 30
    assert wa.history_columns(bars[:19]) is None, "too few days to draw anything from"
    with_range = wa.history_columns(bars, {d: (c + 2.0, c - 3.0) for d, c in bars if d != bars[3][0]})["closes"]
    assert len(with_range["h"]) == len(with_range["l"]) == 30 and with_range["h"][0] == bars[0][1] + 2.0 and with_range["l"][0] == bars[0][1] - 3.0
    assert with_range["h"][3] is None and with_range["l"][3] is None, "a day the feed gave no high or low carries a null, never a guess"


def test_the_chart_answer_carries_each_days_high_and_low_for_the_pivot_levels():
    got = wa.parse_chart(chart(rising(25), live=24260.55))
    d = got["bars"][-1][0]
    assert got["range"][d] == (24242.0, 24237.0) and len(got["range"]) == 25


# ------------------------------------------------------------------------------------------------ the timing ----

def test_a_quote_is_due_every_seven_minutes_while_the_market_is_open():
    row = {"quote_source": "yahoo", "quote_asof": NOW.astimezone(timezone.utc).isoformat()}
    assert not wa.quote_due(row, NOW + timedelta(minutes=6)) and wa.quote_due(row, NOW + timedelta(minutes=7))
    assert wa.quote_due({}, NOW) and wa.quote_due({"quote_source": "bhavcopy", "quote_asof": row["quote_asof"]}, NOW)


def test_after_the_close_a_benchmark_is_looked_at_once_for_the_final_figure_then_every_few_hours():
    t = datetime(2026, 12, 1, 17, 0, tzinfo=IST)
    mid_session = datetime(2026, 12, 1, 14, 0, tzinfo=IST).astimezone(timezone.utc).isoformat()
    final = datetime(2026, 12, 1, 15, 50, tzinfo=IST).astimezone(timezone.utc).isoformat()
    assert wa.quote_due({"quote_source": "yahoo", "quote_asof": mid_session}, t), "the closing figure is not in yet"
    assert not wa.quote_due({"quote_source": "yahoo", "quote_asof": final}, t)
    assert not wa.quote_due({"quote_source": "yahoo", "quote_asof": final}, datetime(2026, 12, 1, 18, 30, tzinfo=IST))
    assert wa.quote_due({"quote_source": "yahoo", "quote_asof": final}, datetime(2026, 12, 1, 18, 55, tzinfo=IST)), "a commodity keeps trading"
    sat = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
    assert wa.last_close(sat) == datetime(2026, 12, 4, 15, 45, tzinfo=IST)


def test_a_year_of_closes_is_due_when_there_is_none_or_it_is_a_day_old():
    assert wa.history_due(None, NOW) and wa.history_due({"checked_at": None}, NOW)
    fresh = (NOW - timedelta(hours=5)).isoformat()
    assert not wa.history_due({"checked_at": fresh}, NOW) and wa.history_due({"checked_at": (NOW - timedelta(hours=21)).isoformat()}, NOW)


# ------------------------------------------------------------------------------------------------ the news ----

@pytest.mark.parametrize("ticker,text,hit", [
    ("IDX-NIFTY50", "Nifty 50 ends higher as banks rally", True), ("IDX-NIFTY50", "Nifty closes at a record", True),
    ("IDX-NIFTY50", "Nifty Bank slips 1%", False), ("IDX-NIFTY50", "Nifty 500 gains", False), ("IDX-NIFTY50", "Nifty IT index falls", False),
    ("IDX-NIFTYBANK", "Bank Nifty weekly expiry moves", True), ("IDX-SENSEX", "Sensex jumps 400 points", True), ("IDX-SENSEX", "Sensex Ltd results", True),
    ("IDX-INDIAVIX", "India VIX falls to a two-month low", True), ("IDX-NIFTYMID100", "Nifty Midcap 100 hits a high", True),
    ("CMD-GOLD", "Gold prices rise on a weaker dollar", True), ("CMD-GOLD", "Spot gold hits a record", True),
    ("CMD-GOLD", "Gold Limited reports profit", False), ("CMD-GOLD", "Goldman Sachs holds its forecast", False),
    ("CMD-BRENT", "Brent crude steadies near a low", True), ("CMD-CRUDEWTI", "WTI futures climb", True), ("CMD-NATGAS", "Natural gas slides on mild weather", True),
    ("CMD-COPPER", "Copper futures rally on supply worries", True), ("CMD-COTTON", "Cotton prices firm up", True), ("CMD-SOYBEAN", "Soybeans futures fall", True),
    ("CMD-ALUMINIUM", "Aluminium rates ease", True)])
def test_a_headline_is_kept_for_the_benchmark_it_is_about_and_for_no_other(ticker, text, hit):
    assert wa.headline_hit(ticker)(text) is hit


def test_a_benchmarks_news_search_is_a_market_phrase_never_a_company_name():
    q = wa.news_query("IDX-NIFTY50", 90)
    assert q == "%22Nifty+50+index%22+when%3A90d" and "%22Gold+price+commodity%22" in wa.news_query("CMD-GOLD")


def test_the_news_step_searches_a_watched_benchmark_by_its_phrase_and_keeps_only_its_headlines():
    db = bench_db()
    db.watch("IDX-NIFTY50")
    feed = rss(item("Nifty 50 ends higher as banks rally", link="https://news.example.com/n1", when=NOW - timedelta(hours=2)),
               item("Nifty Bank slips on profit taking", link="https://news.example.com/n2", when=NOW - timedelta(hours=3)),
               item("Gold prices rise on a weaker dollar", link="https://news.example.com/n3", when=NOW - timedelta(hours=1)))
    web = Web({**routes(drop=("news.google.com", "livemint")), **bench_routes(), "news.google.com": FakeResp(200, feed, "application/xml")})
    code, _ = run(db, web, env={"GEMINI_API_KEY": ""})
    assert code == 0
    got = [n for n in db.rows("news_items") if n["ticker"] == "IDX-NIFTY50"]
    assert [n["title"] for n in got] == ["Nifty 50 ends higher as banks rally"]
    gcalls = [u for u, _h in web.calls if "news.google.com/rss/search" in u]
    assert gcalls and "Nifty+50+index" in gcalls[0] and "Reliance" not in gcalls[0]
    assert stock(db, "IDX-NIFTY50")["news_checked_at"], "looked at, and written with the columns an index must carry"


# --------------------------------------------------------------------------------------------- the quotes ----

def test_a_regular_run_prices_every_benchmark_even_when_nobody_watches_one():
    db = bench_db()
    code, web = run(db, Web(bench_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and len(yahoo_calls(web)) == 28 and all("range=5d" in u for u in yahoo_calls(web)), "no history table: the short answer is enough"
    nifty, gold = stock(db, "IDX-NIFTY50"), stock(db, "CMD-GOLD")
    assert nifty["quote_source"] == "yahoo" and nifty["ltp"] > 0 and nifty["asset_class"] == "INDEX" and nifty["unit_label"] == "pts"
    assert gold["asset_class"] == "COMMODITY" and gold["unit_label"] == "USD/oz" and gold["exchange"] == "BENCH" and gold["segment"] == "X"
    assert all(stock(db, a.ticker).get("ltp") for a in wa.CATALOG) and all(stock(db, a.ticker)["quote_asof"] for a in wa.CATALOG)
    assert not any("screener.in" in u or "sec_bhavdata" in u or "corporate-announcements" in u for u, _h in web.calls), "no equity source is asked about a benchmark"


def test_a_figure_that_is_still_fresh_is_not_asked_for_again_but_a_stale_one_is():
    db = bench_db()
    run(db, Web(bench_routes()), env={"GEMINI_API_KEY": ""})
    _, again = run(db, Web(bench_routes()), now=NOW + timedelta(minutes=3), env={"GEMINI_API_KEY": ""})
    assert yahoo_calls(again) == []
    later = NOW + timedelta(minutes=8)
    _, third = run(db, Web(bench_routes(now=later)), now=later, env={"GEMINI_API_KEY": ""})
    assert len(yahoo_calls(third)) == 28


def test_a_database_without_the_new_columns_is_left_exactly_as_it_was(capsys):
    db = bench_db(multi=False)
    before = {a.ticker: dict(db.t["stocks"][a.ticker]) for a in wa.CATALOG}
    code, web = run(db, Web(bench_routes()), argv=["--daily"], env={"GEMINI_API_KEY": ""})
    out = capsys.readouterr().out
    assert code == 0 and yahoo_calls(web) == [] and {a.ticker: db.t["stocks"][a.ticker] for a in wa.CATALOG} == before
    assert not any(r.get("board") for t, r in db.t["stocks"].items() if r["exchange"] == "NSE"), "no board is written to a database that has no such column"
    assert "sql/watchlist_multi_asset.sql" in out and "assets_off=1" in out


def test_when_yahoo_refuses_the_rest_are_not_asked_and_the_old_figures_stay():
    db = bench_db()
    old = {"ltp": 24000.0, "quote_source": "yahoo", "quote_asof": (NOW - timedelta(hours=1)).astimezone(timezone.utc).isoformat()}
    db.t["stocks"]["IDX-NIFTY50"].update(old)
    web = Web({"finance.yahoo.com": FakeResp(403, "denied"), **bench_routes()})
    code, _ = run(db, web, env={"GEMINI_API_KEY": ""})
    assert code == 0 and len(yahoo_calls(web)) == 1
    assert stock(db, "IDX-NIFTY50")["ltp"] == 24000.0 and stock(db, "CMD-GOLD").get("ltp") is None


def test_an_unreadable_answer_for_one_benchmark_costs_only_that_benchmark():
    db = bench_db()
    web = Web(bench_routes(**{"chart/%5ENSEI?": FakeResp(200, "<html>maintenance</html>")}))
    code, _ = run(db, web, env={"GEMINI_API_KEY": ""})
    assert code == 0 and stock(db, "IDX-NIFTY50").get("ltp") is None and stock(db, "IDX-SENSEX")["ltp"] > 0


def test_an_older_answer_never_replaces_a_newer_stored_quote():
    db = bench_db()
    db.t["stocks"]["IDX-NIFTY50"].update({"ltp": 99999.0, "quote_source": "yahoo", "quote_asof": (NOW - timedelta(minutes=30)).astimezone(timezone.utc).isoformat()})
    web = Web(bench_routes(**{"chart/%5ENSEI?": FakeResp(200, chart(rising(25), session=NOW.astimezone(timezone.utc) - timedelta(hours=2)))}))
    run(db, web, env={"GEMINI_API_KEY": ""})
    assert stock(db, "IDX-NIFTY50")["ltp"] == 99999.0


def test_a_missing_benchmark_row_is_put_back_with_the_columns_the_table_requires():
    db = bench_db()
    del db.t["stocks"]["CMD-COPPER"]
    db.t["stocks"]["IDX-SENSEX"]["unit_label"] = "USD/oz"
    code, _ = run(db, Web(bench_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and stock(db, "CMD-COPPER")["unit_label"] == "USD/lb" and stock(db, "IDX-SENSEX")["unit_label"] == "pts"


def test_an_index_is_never_sent_to_the_equity_price_sources():
    db = bench_db()
    db.stock("RELIANCE", "Reliance Industries Limited", "M").watch("RELIANCE").watch("IDX-NIFTY50").watch("CMD-GOLD")
    web = Web({**routes(), **bench_routes()})
    run(db, web, env={"GEMINI_API_KEY": ""})
    equity = [u for u, _h in web.calls if re.search(r"chart/(IDX|CMD)|company/(IDX|CMD)|%5EIDX|-SM\.NS", u)]
    assert equity == [] and stock(db, "RELIANCE")["quote_source"] == "yahoo"
    assert not any(a["ticker"].startswith(("IDX-", "CMD-")) for a in db.rows("announcements"))


# ------------------------------------------------------------------------------------- history and briefs ----

def test_a_year_of_closes_is_stored_once_a_day_and_marks_the_row_so_no_backfill_wants_it():
    db = bench_db(HistStore)
    _, web = run(db, Web(bench_routes()), env={"GEMINI_API_KEY": ""})
    assert all("range=1y" in u for u in yahoo_calls(web)) and len(db.t["stock_history"]) == 28
    h = db.t["stock_history"]["IDX-NIFTY50"]
    assert h["points"] == 25 and h["closes"]["d"][-1] == 20261201 and h["last_on"] == "2026-12-01" and h["checked_at"]
    assert all(stock(db, a.ticker).get("history_checked_at") for a in wa.CATALOG)
    later = NOW + timedelta(minutes=8)
    _, quick = run(db, Web(bench_routes(now=later)), now=later, env={"GEMINI_API_KEY": ""})
    assert all("range=5d" in u for u in yahoo_calls(quick)) and len(yahoo_calls(quick)) == 28
    next_day = NOW + timedelta(hours=21)
    _, daily = run(db, Web(bench_routes(now=next_day)), now=next_day, env={"GEMINI_API_KEY": ""})
    assert all("range=1y" in u for u in yahoo_calls(daily)), "reloaded about once a day"


def test_the_history_load_never_asks_screener_about_an_index_or_a_commodity():
    db = bench_db(HistStore)
    db.stock("ABC", "Abc Limited", "M")
    web = Web({**hist_routes(cids={"ABC": 4002}), **bench_routes()})
    code, _ = run(db, web, argv=["--history"], env={"GEMINI_API_KEY": ""})
    assert code == 0 and not any(re.search(r"(IDX|CMD)-", u) for u, _h in web.calls)
    assert stock(db, "ABC").get("history_checked_at")


def test_a_watched_benchmark_gets_a_macro_brief_in_its_own_unit_and_a_company_tag_becomes_sector_news():
    db = bench_db(HistStore)
    db.watch("IDX-NIFTY50").watch("CMD-GOLD")
    feed = rss(item("Nifty 50 ends higher as banks rally", link="https://news.example.com/n1", when=NOW - timedelta(hours=2)),
               item("Gold prices rise on a weaker dollar", link="https://news.example.com/n3", when=NOW - timedelta(hours=1)))
    reply = ai_reply("The index closed higher in the session, as reported by the outlet.", "The move was reported alongside a rally in banking shares.", tag="Earnings")
    web = Web({**routes(drop=("news.google.com", "livemint")), **bench_routes(), "news.google.com": FakeResp(200, feed, "application/xml")}, answers=[reply])
    code, _ = run(db, web)
    assert code == 0
    briefs = {b["ticker"]: b for b in db.rows("stock_briefs")}
    assert set(briefs) == {"IDX-NIFTY50", "CMD-GOLD"} and all(b["catalyst_tag"] in ("Sector News", "Regulatory") for b in briefs.values())
    assert all("benchmark" in json.dumps(c["body"]) and "systemInstruction" in c["body"] for c in web.ai.calls)
    assert "market benchmark" in web.ai.calls[0]["body"]["systemInstruction"]["parts"][0]["text"]
    px = [s for s in briefs["CMD-GOLD"]["sources_json"] if "USD/oz" in json.dumps(s)]
    assert px and "Rs " not in json.dumps(px) and "finance.yahoo.com/quote/GC%3DF" in json.dumps(briefs["CMD-GOLD"]["sources_json"])


def test_the_price_source_speaks_in_index_points_or_the_commodities_unit_and_never_in_rupees():
    closes = {"d": [int((date(2026, 11, 2) + timedelta(days=i)).strftime("%Y%m%d")) for i in range(25)], "c": [100 + i for i in range(25)]}
    pts = ai.price_source(closes, date(2026, 11, 1), date(2026, 12, 1), "https://finance.yahoo.com/quote/%5ENSEI", "pts")
    usd = ai.price_source(closes, date(2026, 11, 1), date(2026, 12, 1), "https://finance.yahoo.com/quote/GC%3DF", "USD/oz")
    eq = ai.price_source(closes, date(2026, 11, 1), date(2026, 12, 1), "https://www.screener.in/company/ABC/")
    assert "Index level rose" in pts["x"] and "Rs" not in pts["x"] and "pts" not in pts["x"]
    assert "USD/oz" in usd["x"] and "Rs" not in usd["x"] and "Rs " in eq["x"]


@pytest.mark.parametrize("text", ["The index looks bullish this week.", "A bearish tone dominated the session."])
def test_a_brief_never_carries_a_sentiment_word(text):
    assert ai.ADVICE.search(text)


# ---------------------------------------------------------------- boards, filings and one company two listings ----

def sme_page(code="544877"):
    return screener_html().replace("BSE: 500325", f"BSE - SME: {code}").replace("/500325/", f"/{code}/")


def test_the_board_comes_from_the_label_of_the_bse_link_in_the_page_header():
    from radar import watchlist_filings as wf
    assert wf.parse_screener(sme_page())["board"] == "SME" and wf.parse_screener(screener_html())["board"] == "MAIN"
    assert wf.parse_screener(screener_html().replace("BSE: 500325", "NSE: ABC").replace("bseindia.com/stock-share-price", "nseindia.com/x"))["board"] is None


def test_a_bse_row_learns_its_board_from_the_page_and_an_nse_row_learns_its_bse_code():
    db = HistStore()
    db.multi = True
    db.stock("544877", "544877", "B", "BSE", screener_url="https://www.screener.in/company/544877/").watch("544877")
    db.stock("RELIANCE", "Reliance Industries Limited", "M", board="MAIN").watch("RELIANCE")
    r = {**hist_routes(cids={"RELIANCE": 2726}), "screener.in/company/544877/": FakeResp(200, sme_page())}
    code, _ = run(db, Web(r), env={"GEMINI_API_KEY": ""})
    assert code == 0 and stock(db, "544877")["board"] == "SME" and stock(db, "RELIANCE")["bse_code"] == "500325" and stock(db, "RELIANCE")["board"] == "MAIN"


def test_the_nse_step_asks_the_sme_feed_as_well_as_the_main_board_feed():
    db = world_with_sme()
    _, web = run(db, Web(routes()), env={"GEMINI_API_KEY": ""})
    feeds = [u for u, _h in web.calls if "corporate-announcements" in u]
    assert len(feeds) == 4, "the watched stocks' two questions, then the whole market's two for today"
    assert "index=equities" in feeds[0] and "index=sme" in feeds[1] and "index=equities" in feeds[2] and "index=sme" in feeds[3]
    assert "from_date=29-11-2026" in feeds[0] and "from_date=01-12-2026&to_date=01-12-2026" in feeds[2] and "from_date=01-12-2026&to_date=01-12-2026" in feeds[3]


def world_with_sme():
    db = MemStore()
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S").watch("RELIANCE").watch("SMARTEN")
    return db


def two_listings(bse_has_id=True, nse_has_id=False, other_exchange="NSE"):
    db = HistStore()
    db.multi = True
    db.stock("500325", "500325", "B", "BSE", screener_url="https://www.screener.in/company/500325/", board="MAIN", **({"screener_company_id": 2726} if bse_has_id else {}))
    if other_exchange == "NSE":
        db.stock("RELIANCE", "Reliance Industries Limited", "M", board="MAIN", **({"screener_company_id": 2726} if nse_has_id else {}))
    return db


def merge_routes():
    """Screener answers one company id, 2726, for the NSE symbol and for the BSE scrip code alike."""
    return hist_routes(cids={"RELIANCE": 2726, "500325": 2726})


def test_a_bse_listing_that_turns_out_to_be_an_nse_company_is_folded_into_it_and_written_no_more():
    db = two_listings(bse_has_id=False, nse_has_id=True).watch("500325")
    code, _ = run(db, Web(merge_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and ("merge_duplicate_stock", {"source_ticker": "500325", "target_ticker": "RELIANCE"}) in db.rpcs
    assert not stock(db, "500325").get("screener_checked_at"), "nothing more is written for the row that is gone"
    assert not [n for n in db.rows("news_items") if n["ticker"] == "500325"] and not [b for b in db.rows("stock_briefs") if b["ticker"] == "500325"]


def test_an_nse_stock_whose_company_a_bse_row_already_holds_takes_that_row_in_and_carries_on():
    db = two_listings(bse_has_id=True, nse_has_id=False).watch("RELIANCE")
    code, _ = run(db, Web(merge_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and db.rpcs == [("merge_duplicate_stock", {"source_ticker": "500325", "target_ticker": "RELIANCE"})]
    assert stock(db, "RELIANCE")["screener_checked_at"] and stock(db, "RELIANCE")["screener_company_id"] == 2726


def test_two_nse_rows_with_one_company_id_are_left_alone_and_the_second_does_not_claim_it():
    db = HistStore()
    db.multi = True
    db.stock("ABC", "Abc Limited", "M", screener_company_id=2726).stock("RELIANCE", "Reliance Industries Limited", "M").watch("RELIANCE")
    code, _ = run(db, Web(merge_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and db.rpcs == [] and stock(db, "RELIANCE").get("screener_company_id") is None and stock(db, "RELIANCE")["screener_checked_at"]


def test_a_refused_merge_costs_the_company_id_only_and_the_run_carries_on():
    db = two_listings(bse_has_id=False, nse_has_id=True).watch("500325")

    def refuse(name, args):
        raise ws.StoreError(400, "P0001")
    db.rpc = refuse
    code, _ = run(db, Web(merge_routes()), env={"GEMINI_API_KEY": ""})
    assert code == 0 and stock(db, "500325").get("screener_company_id") is None and stock(db, "500325")["screener_checked_at"]


# ------------------------------------------------------------------------- a second quote symbol, when the first is empty ----

def _net(routes):
    from tests.watchlist_fakes import FakeWeb
    web = FakeWeb(routes)
    return wn.Net(session=web, sleep=lambda s: None), web


def test_only_midcap_100_and_financial_services_carry_a_second_symbol():
    alts = {a.ticker: a.alt for a in wa.CATALOG if a.alt}
    assert alts == {"IDX-NIFTYMID100": "NIFTY_MIDCAP_100.NS", "IDX-NIFTYFINSERV": "NIFTY_FIN_SERVICE.NS"}
    assert wa.BY_TICKER["IDX-NIFTYMID100"].yahoo == "^CRSMID" and wa.BY_TICKER["IDX-NIFTYFINSERV"].yahoo == "^CNXFIN"


@pytest.mark.parametrize("ticker, first, second", [("IDX-NIFTYMID100", "%5ECRSMID", "NIFTY_MIDCAP_100.NS"),
                                                   ("IDX-NIFTYFINSERV", "%5ECNXFIN", "NIFTY_FIN_SERVICE.NS")])
def test_an_empty_first_symbol_falls_back_to_the_second_and_the_answer_is_used(ticker, first, second):
    net, web = _net({first: FakeResp(404, "not found", "text/plain"), second: FakeResp(200, chart(rising(25), live=61000.5), "application/json")})
    got = wa.fetch(net, ticker, False)
    assert got and got["quote"]["ltp"] == 61000.5
    urls = [u for u, _ in web.calls]
    assert len(urls) == 2 and first in urls[0] and second in urls[1]


def test_a_chart_with_no_usable_bars_also_counts_as_empty_for_the_first_symbol():
    empty = json.dumps({"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found"}}})
    net, web = _net({"%5ECRSMID": FakeResp(200, empty, "application/json"), "NIFTY_MIDCAP_100.NS": FakeResp(200, chart(rising(25)), "application/json")})
    assert wa.fetch(net, "IDX-NIFTYMID100", False) is not None
    assert len(web.calls) == 2


def test_a_working_first_symbol_is_the_only_request_made():
    net, web = _net({"%5ECRSMID": FakeResp(200, chart(rising(25)), "application/json")})
    assert wa.fetch(net, "IDX-NIFTYMID100", True) is not None
    assert len(web.calls) == 1 and "%5ECRSMID" in web.calls[0][0]


def test_both_symbols_empty_gives_nothing_and_stops_at_two_requests():
    net, web = _net({})
    assert wa.fetch(net, "IDX-NIFTYFINSERV", False) is None
    assert len(web.calls) == 2


def test_a_refusal_is_final_so_the_second_symbol_is_not_tried():
    net, web = _net({"%5ECRSMID": FakeResp(429, "slow down", "text/plain"), "NIFTY_MIDCAP_100.NS": FakeResp(200, chart(rising(25)), "application/json")})
    assert wa.fetch(net, "IDX-NIFTYMID100", False) is None
    assert len(web.calls) == 1


def test_a_benchmark_without_a_second_symbol_is_asked_once_only():
    net, web = _net({})
    assert wa.fetch(net, "IDX-NIFTY50", False) is None
    assert len(web.calls) == 1
