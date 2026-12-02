"""All-time data in the sync: the watched stocks' history on every Screener visit, and the one-time load for every stock
(--history). Against an in-memory database that knows the two new tables, and against one that does not (the SQL file
not applied yet), which must behave exactly as before."""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.screener_pages import chart_json, company_info, results_html
from tests.test_watchlist_filings import nse_row, num, ratio, screener_html
from tests.test_watchlist_sync import NOW, MemStore, Web, routes, run, stock, world
from tests.watchlist_fakes import FakeResp

PRICES = [("2005-04-01", "64.14"), ("2010-06-01", "900.5"), ("2026-11-27", "1382.60"), ("2026-12-01", "1349.10")]


class HistStore(MemStore):
    KEYS = {**MemStore.KEYS, "stock_history": ("ticker",), "stock_financials": ("ticker",)}

    def __init__(self):
        super().__init__()
        self.t["stock_history"], self.t["stock_financials"] = {}, {}
        self.updates: list[tuple[str, dict, dict]] = []

    def _filter(self, rows, params):
        out, rest = list(rows), {}
        for k, v in (params or {}).items():
            if v == "is.null":
                out = [r for r in out if r.get(k) is None]
            elif v == "not.is.null":
                out = [r for r in out if r.get(k) is not None]
            else:
                rest[k] = v
        return super()._filter(out, rest)

    def update(self, table, params, values):
        if not params or not values:
            raise ValueError("an update needs a filter and values")
        self.updates.append((table, dict(params), dict(values)))
        for r in self._filter(self.rows(table), params):
            r.update(values)


def hist_world():
    db = HistStore()
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S")
    db.stock("ABC", "Abc Limited", "M").stock("XYZ", "Xyz Limited", "S")
    db.watch("RELIANCE").watch("SMARTEN")
    return db


def page_for(name, cid):
    return screener_html().replace("Reliance Industries Ltd", name).replace("</body>", company_info(cid) + results_html() + "</body>")


def hist_routes(cids=None, drop=(), **over):
    cids = cids or {"RELIANCE": 2726, "SMARTEN": 3001, "ABC": 4002, "XYZ": 5003}
    r = routes(drop=drop)
    r = {k: v for k, v in r.items() if "screener.in" not in k}
    for t, cid in cids.items():
        r[f"screener.in/company/{t}/consolidated"] = FakeResp(200, page_for(t.title(), cid))
        r[f"screener.in/api/company/{cid}/chart/"] = FakeResp(200, chart_json(PRICES))
    r.update(over)
    return r


def stocks_done(db):
    return sorted(t for t, s in db.t["stocks"].items() if s.get("history_checked_at"))


def chart_calls(web):
    return [u for u, _ in web.calls if "screener.in/api/company/" in u]


# ---------------------------------------------------------------------------------- the SQL file not applied yet ----

def test_without_the_history_tables_the_sync_carries_on_as_before_and_says_so_once(capsys):
    db = world()
    web = Web(routes())
    code, _ = run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and out.count("price and results history is off") == 1 and "history_off=1" in out
    assert "sql/watchlist_history.sql" in out
    assert not chart_calls(web) and stock(db, "RELIANCE")["market_cap_cr"] > 0, "the ordinary Screener step still ran"
    assert "screener_company_id" not in stock(db, "RELIANCE")


def test_the_history_load_does_nothing_and_says_why_without_the_history_tables(capsys):
    db = world()
    web = Web(routes())
    code, _ = run(db, web, argv=["--history"])
    out = capsys.readouterr().out
    assert code == 0 and "needs sql/watchlist_history.sql" in out
    assert not web.calls, "no request of any kind"


def test_a_database_outage_while_checking_for_the_tables_leaves_history_off_without_hiding_it(capsys):
    db = hist_world()
    real = db.has_rows

    def flaky(table, column, where=None):
        if table == "stock_history":
            raise ws.StoreError(503, "")
        return real(table, column, where)
    db.has_rows = flaky
    code, _ = run(db, Web(hist_routes()))
    out = capsys.readouterr().out
    assert code == 0 and "history_check: the database did not take it" in out and "history is off" not in out


# --------------------------------------------------------------------------- watched stocks, on every Screener visit ----

def test_a_watched_stock_gets_its_company_id_results_and_price_history_from_its_screener_visit(capsys):
    db = hist_world()
    web = Web(hist_routes())
    code, _ = run(db, web)
    assert code == 0
    s = stock(db, "RELIANCE")
    assert s["screener_company_id"] == 2726 and s["history_checked_at"].startswith("2026-12-01")
    h = db.t["stock_history"]["RELIANCE"]
    assert h["points"] == 4 and h["ath"] == 1382.6 and h["ath_on"] == "2026-11-27" and h["atl"] == 64.14 and h["atl_on"] == "2005-04-01"
    f = db.t["stock_financials"]["RELIANCE"]
    assert f["quarterly"]["r"]["Sales"][0] == 231886.0 and f["annual"]["p"][-1] == "TTM"
    assert "history_off" not in capsys.readouterr().out
    assert "stock_history" not in db.t["stocks"]["RELIANCE"] and "closes" not in s, "prices live in their own table, not on the stock row"


def test_price_history_is_reloaded_about_once_a_day_and_results_on_every_visit():
    db = hist_world()
    web = Web(hist_routes())
    run(db, web)
    assert len(chart_calls(web)) == 4, "RELIANCE and SMARTEN, a long and a recent history each"
    first_fin = db.t["stock_financials"]["RELIANCE"]["fetched_at"]
    run(db, web, now=NOW + timedelta(hours=5))
    assert len(chart_calls(web)) == 4, "the Screener page is due again after 4 hours, the chart is not due until 20"
    assert db.t["stock_financials"]["RELIANCE"]["fetched_at"] != first_fin
    run(db, web, now=NOW + timedelta(hours=21))
    assert len(chart_calls(web)) == 8


def test_a_refused_chart_keeps_the_page_data_and_leaves_the_history_to_be_asked_again():
    db = hist_world()
    web = Web(hist_routes(**{"screener.in/api/company/2726/chart/": FakeResp(429, "slow")}))
    code, _ = run(db, web)
    s = stock(db, "RELIANCE")
    assert code == 0 and s["screener_company_id"] == 2726 and s.get("history_checked_at") is None
    assert s["market_cap_cr"] > 0 and "RELIANCE" in db.t["stock_financials"] and "RELIANCE" not in db.t["stock_history"]


def test_a_company_screener_holds_no_prices_for_is_not_asked_again_today():
    db = hist_world()
    web = Web(hist_routes(**{"screener.in/api/company/2726/chart/": FakeResp(200, '{"datasets": []}')}))
    run(db, web)
    assert stock(db, "RELIANCE")["history_checked_at"] and "RELIANCE" not in db.t["stock_history"]


def test_the_log_carries_counts_only(capsys):
    db = hist_world()
    run(db, Web(hist_routes()))
    out = capsys.readouterr().out
    assert "charts=" in out and "financials=" in out
    for secret in ("RELIANCE", "SMARTEN", "2726", "Reliance Industries"):
        assert secret not in out


# ------------------------------------------------------------------------------------------- the backfill ----

def history_run(db, web=None, env=None, clock=None, **kw):
    return run(db, web or Web(hist_routes()), argv=["--history"], env={"WATCHLIST_NSE_ANNOUNCEMENTS": "off", **(env or {})}, clock=clock, **kw)


def test_the_backfill_loads_every_stock_watched_first_then_main_board_then_sme(capsys):
    db = hist_world()
    web = Web(hist_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and stocks_done(db) == ["ABC", "RELIANCE", "SMARTEN", "XYZ"]
    asked = [re.search(r"/company/([A-Z]+)/", u).group(1) for u, _ in web.calls if "screener.in/company/" in u]
    assert asked == ["RELIANCE", "SMARTEN", "ABC", "XYZ"], "watched stocks first, then the main board, then SME"
    assert set(db.t["stock_history"]) == set(db.t["stock_financials"]) == {"RELIANCE", "SMARTEN", "ABC", "XYZ"}
    assert "history_done=4" in out and "history_todo=4" in out and "RELIANCE" not in out


def test_a_second_run_has_nothing_left_to_do_and_asks_for_nothing():
    db = hist_world()
    history_run(db)
    web = Web(hist_routes())
    history_run(db, web)
    assert not web.calls


def test_a_run_that_is_out_of_time_stops_cleanly_and_the_next_run_carries_on_where_it_left_off():
    db = hist_world()
    ticks = iter(range(0, 10**9, 10_000))  # every look at the clock is ten thousand seconds later: the 19,500-second budget lasts one stock
    history_run(db, clock=lambda: next(ticks))
    assert stocks_done(db) == ["RELIANCE"], "one stock fitted in the budget, the watched one that comes first"
    history_run(db)
    assert stocks_done(db) == ["ABC", "RELIANCE", "SMARTEN", "XYZ"]


def test_a_stock_whose_chart_is_refused_is_left_undone_not_marked(capsys):
    db = hist_world()
    web = Web(hist_routes(**{"screener.in/api/company/3001/chart/": FakeResp(500, "oops")}))
    history_run(db, web)
    assert "SMARTEN" not in stocks_done(db) and stock(db, "SMARTEN")["screener_company_id"] == 3001
    assert "SMARTEN" in db.t["stock_financials"], "what the page held is kept"
    assert stocks_done(db) == ["ABC", "RELIANCE", "XYZ"]
    assert "charts_failed=" in capsys.readouterr().out


def test_a_refusal_by_screener_stops_the_load_and_marks_nothing_it_did_not_see():
    db = hist_world()
    web = Web(hist_routes(**{"screener.in/company/SMARTEN/consolidated": FakeResp(429, "slow")}))
    code, _ = history_run(db, web)
    assert code == 0 and stocks_done(db) == ["RELIANCE"], "after the refusal the host is not asked again"


def test_companies_screener_does_not_know_are_marked_only_once_a_real_page_proves_it_is_answering():
    db = hist_world()
    web = Web(hist_routes(**{"screener.in/company/RELIANCE/consolidated": FakeResp(404, "nf"), "screener.in/company/SMARTEN/consolidated": FakeResp(404, "nf")}))
    history_run(db, web)
    assert stocks_done(db) == ["ABC", "RELIANCE", "SMARTEN", "XYZ"], "two unknown names ahead of a real page are marked once ABC answers"
    assert set(db.t["stock_history"]) == {"ABC", "XYZ"}


def test_when_every_answer_is_no_such_company_nothing_is_marked_and_the_run_says_so(capsys):
    db = HistStore()
    for i in range(40):
        db.stock(f"S{i:02d}", f"Stock {i}", "M")
    web = Web({"screener.in": FakeResp(200, "<html><body>Please log in to continue</body></html>")})
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and stocks_done(db) == [] and "history_blocked=1" in out and "stopping so nothing is wrongly marked" in out
    assert len([u for u, _ in web.calls]) < 40 * 2, "it stopped after the streak"


def test_a_standalone_only_company_is_found_through_the_standalone_page():
    db = hist_world()
    blank = screener_html(ratios=[ratio("Market Cap", f"₹ {num('')} Cr."), ratio("Current Price", f"₹ {num('')}"), ratio("Stock P/E", num(""))])
    web = Web(hist_routes(**{"screener.in/company/XYZ/consolidated": FakeResp(200, blank.replace("</body>", company_info(9999) + "</body>")),
                             "screener.in/company/XYZ/": FakeResp(200, page_for("Xyz", 5003))}))
    history_run(db, web)
    assert stock(db, "XYZ")["screener_company_id"] == 5003 and "XYZ" in db.t["stock_history"]


# --------------------------------------------------------------------------------------- a year of filings ----

def nse_by_day(url, _headers):
    d = re.search(r"from_date=(\d\d)-(\d\d)-(\d{4})", url)
    index = "sme" if "index=sme" in url else "equities"
    day = f"{d.group(3)}{d.group(2)}{d.group(1)}"
    sym = "SMARTEN" if index == "sme" else "RELIANCE"
    when = f"{d.group(3)}-{d.group(2)}-{d.group(1)} 10:00:00"
    return FakeResp(200, json.dumps([nse_row(sym, f"{index}{day}", when=when, text=f"Filing on {when}"), nse_row("NOTAKNOWNSTOCK", f"x{day}", when=when)]))


def test_the_filings_backfill_asks_for_every_day_in_both_indexes_and_stores_what_is_new_for_known_stocks():
    db = hist_world()
    web = Web(hist_routes(**{"corporate-announcements": nse_by_day}))
    code, _ = run(db, web, argv=["--history"], env={"WATCHLIST_FILINGS_DAYS": "30"})
    urls = [u for u, _ in web.calls if "corporate-announcements" in u]
    assert code == 0 and len(urls) == 31 * 2
    assert sum("index=sme" in u for u in urls) == 31 and "from_date=01-11-2026" in " ".join(urls) and "from_date=01-12-2026" in " ".join(urls)
    anns = db.rows("announcements")
    assert len(anns) == 62 and {a["ticker"] for a in anns} == {"RELIANCE", "SMARTEN"}
    assert min(a["published_at"] for a in anns).startswith("2026-11-01") and all(a["source"] == "nse" for a in anns)
    assert all(s.get("filings_history_at") for s in db.t["stocks"].values()), "every stock is marked once the whole range has been answered"
    assert stocks_done(db) == ["ABC", "RELIANCE", "SMARTEN", "XYZ"], "and the price and results history ran in the same go"


def test_once_the_filings_are_loaded_they_are_never_asked_for_again():
    db = hist_world()
    run(db, Web(hist_routes(**{"corporate-announcements": nse_by_day})), argv=["--history"], env={"WATCHLIST_FILINGS_DAYS": "30"})
    web = Web(hist_routes(**{"corporate-announcements": nse_by_day}))
    run(db, web, argv=["--history"], env={"WATCHLIST_FILINGS_DAYS": "30"})
    assert not [u for u, _ in web.calls if "corporate-announcements" in u]


def test_a_refusal_from_nse_leaves_the_filings_load_for_next_time_and_the_rest_carries_on(capsys):
    db = hist_world()
    web = Web(hist_routes(**{"corporate-announcements": FakeResp(403, "denied")}))
    code, _ = run(db, web, argv=["--history"], env={"WATCHLIST_FILINGS_DAYS": "30"})
    out = capsys.readouterr().out
    assert code == 0 and "filings_backfill_partial=1" in out and not any(s.get("filings_history_at") for s in db.t["stocks"].values())
    assert len([u for u, _ in web.calls if "corporate-announcements" in u]) == 1, "a refused host is not asked again"
    assert len(stocks_done(db)) == 4


def test_the_filings_range_is_bounded_and_a_nonsense_setting_falls_back():
    for given, expect in (("", 360), ("abc", 360), ("5", 30), ("9999", 400), ("120", 120)):
        s = sync.Sync(HistStore(), None, NOW, sync.HISTORY, {"WATCHLIST_FILINGS_DAYS": given})
        assert s.filings_days == expect, given


def test_filings_are_kept_for_a_year_and_news_for_half_of_one():
    db = hist_world()
    run(db, Web(hist_routes()), argv=["--daily"])
    cuts = dict((t, p["published_at"]) for t, p in db.deleted if "published_at" in p)
    assert cuts["announcements"] < cuts["news_items"], "older cut-off for filings"
    assert cuts["announcements"].startswith("lt.2025-12-01")
