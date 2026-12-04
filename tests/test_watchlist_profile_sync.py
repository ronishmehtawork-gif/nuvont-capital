"""Company profiles in the sync: stored from the Screener visit the workers already make, stamped on `stocks`, and filled gradually (a
bounded slice of every scheduled history run) for the stocks that have none. Against an in-memory database that has the new columns and
one that does not (the SQL file not applied yet), which must behave exactly as before. Every company and figure is invented."""
from __future__ import annotations

import json
import re
from datetime import timedelta

from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.screener_pages import chart_json, company_info, profile_html, results_html
from tests.test_watchlist_filings import screener_html
from tests.test_watchlist_history_sync import PRICES, HistStore, history_run
from tests.test_watchlist_sync import NOW, Web, routes, run, stock
from tests.watchlist_fakes import FakeResp

PROFILE_KEYS = ("book_value", "dividend_yield_pct", "face_value", "shareholding", "balance", "cashflow", "profile_fetched_at")


class ProfStore(HistStore):
    def __init__(self, columns: bool = True):
        super().__init__()
        self.has_profile_columns = columns

    def has_rows(self, table, column, where=None):
        if not self.has_profile_columns and "profile_" in column:
            raise ws.StoreError(400, "42703")
        return super().has_rows(table, column, where)

    @staticmethod
    def _path(row, key):
        """PostgREST's `column->a->b` / `column->a->>b` read from a row: (found, value). The last `->>` gives text, as the database does."""
        parts = re.split(r"->>|->", key)
        v = row.get(parts[0])
        for step in parts[1:]:
            v = v.get(step) if isinstance(v, dict) else None
        if v is not None and "->>" in key and not isinstance(v, str):
            v = json.dumps(v, separators=(",", ":"))
        return v

    def _filter(self, rows, params):
        out, rest = list(rows), {}
        for k, v in (params or {}).items():
            if "->" in k and isinstance(v, str):
                if v == "is.null":
                    out = [r for r in out if self._path(r, k) is None]
                elif v == "not.is.null":
                    out = [r for r in out if self._path(r, k) is not None]
                elif v.startswith("lt."):
                    out = [r for r in out if self._path(r, k) is not None and str(self._path(r, k)) < v[3:]]
                else:
                    raise AssertionError(f"the stand-in database does not know the JSON-path filter {k}={v}")
            elif isinstance(v, str) and v.startswith("lt."):
                out = [r for r in out if r.get(k) is not None and str(r[k]) < v[3:]]
            else:
                rest[k] = v
        return super()._filter(out, rest)

    def select(self, table, params=None):
        """A `select` that names JSON paths (`shareholding->n`, `shareholding->n->>at`) returns only those, each under its last name, as PostgREST does."""
        rows = super().select(table, params)
        cols = [c for c in str((params or {}).get("select") or "").split(",") if c]
        if not any("->" in c for c in cols):
            return rows
        return [{(re.split(r"->>|->", c)[-1] if "->" in c else c): (self._path(r, c) if "->" in c else r.get(c)) for c in cols} for r in rows]

    def upsert(self, table, rows, on_conflict, ignore_duplicates=False):
        if not self.has_profile_columns:
            assert not any(k in r for r in rows for k in PROFILE_KEYS + ("profile_checked_at",)), "the database has no such column"
        return super().upsert(table, rows, on_conflict, ignore_duplicates)


def prof_world(columns=True, history_done=True):
    db = ProfStore(columns)
    db.stock("RELIANCE", "Reliance Industries Limited", "M").stock("SMARTEN", "Smarten Power Systems Limited", "S")
    db.stock("ABC", "Abc Limited", "M").stock("XYZ", "Xyz Limited", "S")
    db.watch("RELIANCE").watch("SMARTEN")
    if history_done:
        for t in db.t["stocks"].values():
            t["history_checked_at"] = "2026-12-02T10:00:00+00:00"
    return db


def page_for(name, cid, with_results=True, with_profile=True):
    return screener_html().replace("Reliance Industries Ltd", name).replace(
        "</body>", company_info(cid) + (results_html() if with_results else "") + (profile_html() if with_profile else "") + "</body>")


def prof_routes(drop=(), **over):
    r = routes(drop=drop)
    r = {k: v for k, v in r.items() if "screener.in" not in k}
    for t, cid in {"RELIANCE": 2726, "SMARTEN": 3001, "ABC": 4002, "XYZ": 5003}.items():
        r[f"screener.in/company/{t}/consolidated"] = FakeResp(200, page_for(t.title(), cid))
        r[f"screener.in/api/company/{cid}/chart/"] = FakeResp(200, chart_json(PRICES))
    r.update(over)
    return r


def pages(web):
    return [re.search(r"/company/([A-Z]+)/", u).group(1) for u, _ in web.calls if "screener.in/company/" in u]


# ------------------------------------------------------------------------------------ the regular visit ----

def test_a_watched_stock_gets_its_profile_from_the_screener_visit_the_sync_already_makes():
    db = prof_world(history_done=False)
    code, web = run(db, Web(prof_routes()))
    fin = db.t["stock_financials"]["RELIANCE"]
    assert code == 0 and (fin["book_value"], fin["dividend_yield_pct"], fin["face_value"]) == (620.0, 0.41, 10.0)
    assert fin["shareholding"]["q"]["r"]["Promoters"][-1] == 72.35 and fin["shareholding"]["q"]["r"]["No. of Shareholders"][-1] == 2203209
    assert fin["balance"]["r"]["Borrowings"][-1] == 310.0 and fin["cashflow"]["r"]["Operating"][-1] == 22000.0 and fin["profile_fetched_at"]
    assert fin["quarterly"]["r"]["Net Profit"] and fin["annual"], "the results came from the same visit, as before"
    assert stock(db, "RELIANCE")["profile_checked_at"] == fin["profile_fetched_at"]
    assert pages(web).count("RELIANCE") == 1, "one page, not two"


def test_the_quote_row_the_page_polls_gains_nothing_but_the_stamp():
    db = prof_world(history_done=False)
    run(db, Web(prof_routes()))
    row = stock(db, "RELIANCE")
    assert not {"book_value", "shareholding", "balance", "cashflow", "about"} & set(row) and "profile_checked_at" in row


def test_without_the_new_columns_the_sync_carries_on_exactly_as_before(capsys):
    db = prof_world(columns=False, history_done=False)
    code, _ = run(db, Web(prof_routes()), argv=["--daily"])
    out = capsys.readouterr().out
    assert code == 0 and "profile_off=1" in out and "run sql/watchlist_profile.sql" in out
    assert db.t["stock_financials"]["RELIANCE"]["quarterly"] and "profile_checked_at" not in stock(db, "RELIANCE")
    code, _ = run(prof_world(columns=False, history_done=False), Web(prof_routes()))
    assert code == 0 and "run sql/watchlist_profile.sql" not in capsys.readouterr().out, "the frequent run is quiet about it"


def test_a_page_with_no_results_still_stores_the_profile_and_leaves_stored_results_alone():
    db = prof_world(history_done=False)
    db.t["stock_financials"]["RELIANCE"] = {"ticker": "RELIANCE", "quarterly": {"p": ["Sep 2026"], "r": {"Net Profit": [26000.0]}}, "annual": None, "fetched_at": "2026-12-02T10:00:00+00:00"}
    run(db, Web(prof_routes(**{"screener.in/company/RELIANCE/consolidated": FakeResp(200, page_for("Reliance", 2726, with_results=False))})))
    fin = db.t["stock_financials"]["RELIANCE"]
    assert fin["quarterly"]["r"]["Net Profit"] == [26000.0] and fin["book_value"] == 620.0 and fin["balance"]


def test_a_page_with_nothing_to_store_is_still_stamped_so_it_is_not_asked_again_at_once():
    db = prof_world(history_done=False)
    bare = screener_html().replace("</body>", company_info(2726) + "</body>")
    bare = re.sub(r'<li class="flex flex-space-between" data-source="default"> <span class="name"> (Book Value|Dividend Yield|Face Value) </span>.*?</li>', "", bare, flags=re.S)
    run(db, Web(prof_routes(**{"screener.in/company/RELIANCE/consolidated": FakeResp(200, bare)})))
    assert stock(db, "RELIANCE").get("profile_checked_at") and "RELIANCE" not in db.t["stock_financials"]


# --------------------------------------------------------------------------------- the gradual backfill ----

def test_a_history_run_fills_the_profiles_one_page_a_stock_watched_first_then_main_board_then_sme():
    db = prof_world()
    for t in ("RELIANCE", "SMARTEN", "ABC", "XYZ"):
        db.t["stock_financials"][t] = {"ticker": t, "quarterly": {"p": ["Sep 2026"], "r": {"Net Profit": [1.0]}}, "annual": None, "fetched_at": "x"}
    web = Web(prof_routes())
    code, _ = history_run(db, web)
    assert code == 0 and pages(web) == ["RELIANCE", "SMARTEN", "ABC", "XYZ"]
    assert not [u for u, _ in web.calls if "/api/company/" in u and "/schedules/" not in u], "no chart is fetched: only the company page and, for a watched stock, its breakdowns"
    asked = {re.search(r"/api/company/(\d+)/schedules/", u).group(1) for u, _ in web.calls if "/schedules/" in u}
    assert asked == {"2726", "3001"}, "the balance sheet breakdowns are asked for the two watched stocks only, in the same visit"
    for t in ("RELIANCE", "SMARTEN", "ABC", "XYZ"):
        assert db.t["stock_financials"][t]["book_value"] == 620.0 and db.t["stock_financials"][t]["quarterly"]["r"]["Net Profit"] == [1.0], "results are untouched"
        assert stock(db, t)["profile_checked_at"]
    web2 = Web(prof_routes())
    history_run(db, web2)
    assert not web2.calls, "nothing left to do"


def test_a_stock_the_history_load_has_just_visited_is_not_visited_again_for_its_profile():
    db = prof_world(history_done=False)
    web = Web(prof_routes())
    history_run(db, web)
    assert sorted(pages(web)) == ["ABC", "RELIANCE", "SMARTEN", "XYZ"], "one page each: the load carried the profile"
    assert all(db.t["stock_financials"][t]["book_value"] == 620.0 for t in db.t["stocks"])


def test_each_run_spends_a_bounded_slice_on_profiles():
    db = prof_world()
    ticks = iter(range(0, 10**9, 1_000))      # every look at the clock is a thousand seconds later: the 1,800-second slice fits two stocks at most
    history_run(db, clock=lambda: next(ticks))
    done = sorted(t for t, s in db.t["stocks"].items() if s.get("profile_checked_at"))
    assert 1 <= len(done) <= 2 and "RELIANCE" in done, done
    history_run(db)
    assert len([t for t, s in db.t["stocks"].items() if s.get("profile_checked_at")]) == 4, "the next run carries on"


def test_a_profile_is_read_again_only_when_it_is_old():
    db = prof_world()
    old = (NOW - timedelta(days=50)).isoformat()
    fresh = (NOW - timedelta(days=10)).isoformat()
    db.t["stocks"]["RELIANCE"]["profile_checked_at"] = old
    db.t["stocks"]["SMARTEN"]["profile_checked_at"] = fresh
    db.t["stocks"]["ABC"]["profile_checked_at"] = fresh
    db.t["stocks"]["XYZ"]["profile_checked_at"] = fresh
    web = Web(prof_routes())
    history_run(db, web)
    assert pages(web) == ["RELIANCE"] and stock(db, "RELIANCE")["profile_checked_at"] > old


def test_unknown_companies_are_stamped_only_once_a_real_page_proves_screener_is_answering(capsys):
    db = prof_world()
    web = Web(prof_routes(**{"screener.in/company/RELIANCE/consolidated": FakeResp(404, "nf"), "screener.in/company/SMARTEN/consolidated": FakeResp(404, "nf"),
                             "screener.in/company/RELIANCE/": FakeResp(404, "nf"), "screener.in/company/SMARTEN/": FakeResp(404, "nf")}))
    history_run(db, web)
    assert all(db.t["stocks"][t].get("profile_checked_at") for t in db.t["stocks"]), "stamped once ABC answered"
    assert set(db.t["stock_financials"]) == {"ABC", "XYZ"}
    assert "profile_missing=2" in capsys.readouterr().out


def test_when_every_answer_is_no_such_company_nothing_is_stamped(capsys):
    db = ProfStore()
    for i in range(40):
        db.stock(f"S{i:02d}", f"Stock {i}", "M")
        db.t["stocks"][f"S{i:02d}"]["history_checked_at"] = "2026-12-02T10:00:00+00:00"
    web = Web({"screener.in": FakeResp(200, "<html><body>Please log in to continue</body></html>")})
    history_run(db, web)
    out = capsys.readouterr().out
    assert not any(s.get("profile_checked_at") for s in db.t["stocks"].values()) and "profile_blocked=1" in out and "stopping so nothing is wrongly stamped" in out


def test_a_refusal_from_screener_stops_the_profile_load():
    db = prof_world()
    web = Web(prof_routes(**{"screener.in/company/SMARTEN/consolidated": FakeResp(429, "slow")}))
    history_run(db, web)
    assert stock(db, "RELIANCE").get("profile_checked_at") and not stock(db, "SMARTEN").get("profile_checked_at") and not stock(db, "ABC").get("profile_checked_at")


def test_no_profile_work_without_the_columns_and_the_history_run_says_nothing_new(capsys):
    db = prof_world(columns=False)
    web = Web(prof_routes())
    code, _ = history_run(db, web)
    assert code == 0 and not web.calls and "profile_todo" not in capsys.readouterr().out


def test_the_log_carries_counts_only(capsys):
    db = prof_world()
    history_run(db, Web(prof_routes()))
    out = capsys.readouterr().out
    assert "profile_done=4" in out and "profile_stored=4" in out and "profile_todo=4" in out
    for secret in ("RELIANCE", "SMARTEN", "620", "72.35", "Reliance Industries"):
        assert secret not in out
