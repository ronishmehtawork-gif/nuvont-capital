"""Named holders (promoter entities, named funds and insurers, marquee public holders): read from Screener's investor answers for the latest period, kept
inside the stored shareholding, and filled in on a schedule. The parser, the fetch and the sync, against an in-memory database that answers the
JSON-path questions the way PostgREST does. Every company, fund and figure is invented."""
from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

from radar import watchlist_history as wh
from radar import watchlist_net as wn
from radar import watchlist_profile as wp
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_history_sync import history_run
from tests.test_watchlist_profile_sync import ProfStore, pages, prof_routes, prof_world
from tests.test_watchlist_sync import NOW, Web, run, stock
from tests.watchlist_fakes import FakeResp, FakeWeb

NOW_ISO = "2026-12-01T09:30:00+00:00"
sleepless = {"sleep": lambda _x: None}


def series(**kw):
    return dict(kw)


def payload(*holders, extra=None):
    """One Screener investor answer: {holder: {period label: "share%"}}; `extra` is added as a holder (e.g. the "setAttributes" bookkeeping key)."""
    out = {name: dict(s) for name, s in holders}
    out.update(extra or {})
    return out


GOOD = {
    "promoters": payload(("Demo Promoter Family Trust", {"Sep 2026": "38.40%", "Jun 2026": "38.40%"}), ("Demo Founder Holdings Pvt Ltd", {"Sep 2026": "22.60%", "Jun 2026": "22.70%"}),
                         ("Retired Entity", {"Sep 2026": "0%", "Jun 2026": "0.5%"}), extra={"setAttributes": {"a": 1}}),
    "foreign_institutions": payload(("Demo Growth Fund A", {"Sep 2026": "4.20%", "Jun 2026": "3.90%"}), ("Demo Small Fund", {"Sep 2026": "0.45%", "Jun 2026": "0.30%"}),
                                    ("Demo Overseas Fund", {"Sep 2026": "1.10%"})),
    "domestic_institutions": payload(("Demo Insurance Co Ltd", {"Sep 2026": "5.30%", "Jun 2026": "5.00%"}), ("Demo Mutual Fund B", {"Sep 2026": "2.10%", "Jun 2026": "2.40%"})),
    "government": payload(("Demo State Holding Corp", {"Sep 2026": "0.05%", "Jun 2026": "0.05%"})),
    "public": payload(("Demo Marquee Investor", {"Sep 2026": "1.80%", "Jun 2026": "1.50%"}), ("Demo Small Holder", {"Sep 2026": "0.20%"})),
}


# ------------------------------------------------------------------------------------------------- the parser ----

def test_labels_are_read_and_shifted_by_month_and_nothing_else_is_a_label():
    assert wp.shift_label("Sep 2026", -3) == "Jun 2026" and wp.shift_label("Mar 2026", -3) == "Dec 2025" and wp.shift_label("Jan 2026", -12) == "Jan 2025"
    assert wp.shift_label("Jan 2026", 1) == "Feb 2026" and wp.shift_label(" sep 2026 ", -1) == "Aug 2026", "case and spaces around a label are set aside"
    for bad in ("", "x", "Sept 2026", "2026 Sep", "Sep 26", "Foo 2026", None, 5, ["Sep 2026"], "Sep 2026 extra"):
        assert wp.shift_label(bad, -3) is None, bad
    assert wp.shift_label("Jan 0001", -3) is None, "never a negative year"


def test_the_latest_period_is_the_newest_label_and_the_bookkeeping_key_is_ignored():
    assert wp.latest_label(GOOD) == "Sep 2026"
    assert wp.latest_label({"promoters": payload(("A", {"Mar 2026": "1%", "Dec 2025": "1%"}))}) == "Mar 2026"
    assert wp.latest_label({"promoters": {"setAttributes": {"Dec 2030": "1%"}}, "public": payload(("B", {"Jun 2026": "2%"}))}) == "Jun 2026", "bookkeeping is not a holder"
    assert wp.latest_label({"promoters": {}, "public": {}}) is None
    for junk in ({}, {"promoters": None}, {"promoters": []}, {"promoters": {"A": []}}, {"promoters": {"A": {"soon": "1%"}}}):
        assert wp.latest_label(junk) is None, junk


def test_named_holders_are_grouped_filtered_sorted_and_carry_the_share_a_quarter_earlier():
    n = wp.build_named(GOOD, NOW_ISO)
    assert n["p"] == "Sep 2026" and n["q"] == "Jun 2026" and n["at"] == NOW_ISO and "m" not in n
    g = n["g"]
    assert list(g) == ["Promoters", "FIIs", "DIIs", "Government", "Public"]
    assert g["Promoters"] == [["Demo Promoter Family Trust", 38.4, 38.4], ["Demo Founder Holdings Pvt Ltd", 22.6, 22.7]], "a promoter entity with no share now is left out, the rest by size"
    assert g["FIIs"] == [["Demo Growth Fund A", 4.2, 3.9], ["Demo Overseas Fund", 1.1, None]], "under 1% is left out; no earlier figure is None, never a guess"
    assert g["DIIs"] == [["Demo Insurance Co Ltd", 5.3, 5.0], ["Demo Mutual Fund B", 2.1, 2.4]]
    assert g["Government"] == [["Demo State Holding Corp", 0.05, 0.05]], "government and promoter entities are kept whatever their share"
    assert g["Public"] == [["Demo Marquee Investor", 1.8, 1.5]] and "setAttributes" not in json.dumps(n)


def test_a_group_with_nobody_is_absent_and_a_company_nobody_is_named_for_is_a_dated_empty_answer():
    n = wp.build_named({"promoters": {}, "foreign_institutions": {}, "domestic_institutions": {}, "government": {}, "public": payload(("Tiny", {"Jun 2026": "0.2%"}))}, NOW_ISO)
    assert n == {"p": "Jun 2026", "q": "Mar 2026", "at": NOW_ISO, "g": {}}, "dated, so it is not asked again at once; nothing at or above 1%"
    only = wp.build_named({"promoters": payload(("Solo Trust", {"Sep 2026": "74.5%"}))}, NOW_ISO)
    assert list(only["g"]) == ["Promoters"]


def test_the_tables_own_period_dates_the_holders_when_the_answers_carry_no_label():
    assert wp.build_named({"promoters": {}}, NOW_ISO) is None, "no period anywhere: nothing to say"
    assert wp.build_named({"promoters": {}}, NOW_ISO, "Sep 2026") == {"p": "Sep 2026", "q": "Jun 2026", "at": NOW_ISO, "g": {}}
    assert wp.build_named({"promoters": {}}, NOW_ISO, "nonsense") == {"p": "nonsense", "at": NOW_ISO, "g": {}}, "a fallback label that is not a month is carried as it is, with no earlier quarter claimed"
    for junk in (None, [], "x", 5):
        assert wp.build_named(junk, NOW_ISO) is None


def test_at_most_ten_a_group_largest_first_and_the_names_are_cut_and_cleaned():
    many = {f"Fund {i:02d}": {"Sep 2026": f"{20 - i * 0.5:.2f}%", "Jun 2026": f"{19 - i * 0.5:.2f}%"} for i in range(15)}
    n = wp.build_named({"foreign_institutions": many, "promoters": payload(("P", {"Sep 2026": "1%"}))}, NOW_ISO)
    rows = n["g"]["FIIs"]
    assert len(rows) == 10 and rows[0][0] == "Fund 00" and rows[-1][0] == "Fund 09" and [r[1] for r in rows] == sorted((r[1] for r in rows), reverse=True)
    hostile = wp.build_named({"promoters": payload(("  Tab\there\x00 and\n newline  ", {"Sep 2026": "5%"}), ("<img src=x onerror=1>" + "z" * 200, {"Sep 2026": "4%"}),
                                                    ("", {"Sep 2026": "3%"}), ("   ", {"Sep 2026": "2%"}))}, NOW_ISO)
    names = [r[0] for r in hostile["g"]["Promoters"]]
    assert names[0] == "Tab here and newline" and len(names[1]) == 80 and names[1].startswith("<img src=x onerror=1>") and len(names) == 2, "markup stays characters; blank names go"


def test_the_same_name_twice_stays_two_rows_nothing_is_merged_on_a_guess():
    n = wp.build_named({"foreign_institutions": payload(("Demo Fund", {"Sep 2026": "3%"}), ("Demo Fund - 2", {"Sep 2026": "2%"}))}, NOW_ISO)
    assert [r[0] for r in n["g"]["FIIs"]] == ["Demo Fund", "Demo Fund - 2"]


def test_shares_that_are_not_shares_are_dropped_never_repaired():
    n = wp.build_named({"foreign_institutions": payload(("Ok", {"Sep 2026": "3.126%", "Jun 2026": "172%"}), ("Over", {"Sep 2026": "172%"}), ("Neg", {"Sep 2026": "-2%"}),
                                                         ("Text", {"Sep 2026": "lots"}), ("Nested", {"Sep 2026": {"a": 1}}), ("None", {"Sep 2026": None}), ("Bool", {"Sep 2026": True}),
                                                         ("Num", {"Sep 2026": 2.5}))}, NOW_ISO)
    assert wp.build_named({"foreign_institutions": {"NotSeries": [1, 2], "Ok": {"Sep 2026": "3%"}}}, NOW_ISO)["g"]["FIIs"] == [["Ok", 3.0, None]], "a holder whose series is not a series is skipped"
    assert n["g"]["FIIs"] == [["Ok", 3.13, None], ["Num", 2.5, None]], "an impossible earlier share is None, an impossible share is a dropped row"


def test_the_stored_key_stays_under_its_size_cap_by_dropping_the_smallest_first():
    groups = {w: {f"{w[:3].title()} Holder With A Long Descriptive Name Number {i:02d} Investment Partners": {"Sep 2026": f"{30 - i}.50%", "Jun 2026": f"{29 - i}.25%"} for i in range(10)}
              for w in wh.HOLDER_GROUP_WORDS}
    n = wp.build_named(groups, NOW_ISO)
    size = len(json.dumps(n, separators=(",", ":"), ensure_ascii=False).encode())
    assert size <= wp.NAMED_BYTES and sum(len(r) for r in n["g"].values()) < 50, "some were dropped to fit"
    kept = [r[1] for rows in n["g"].values() for r in rows]
    dropped_floor = min(kept)
    full = wp.build_named({w: g for w, g in list(groups.items())[:1]}, NOW_ISO)
    assert full["g"] and len(json.dumps(full)) < wp.NAMED_BYTES, "a small answer is kept whole"
    assert dropped_floor >= 21, "the smallest went first, so what is left is the larger holders"


def test_a_company_screener_has_no_answer_for_is_marked_and_dated_not_left_blank():
    assert wp.missing_named("Sep 2026", NOW_ISO) == {"p": "Sep 2026", "q": "Jun 2026", "at": NOW_ISO, "g": {}, "m": 1}
    assert wp.missing_named(None, NOW_ISO) is None and wp.missing_named("", NOW_ISO) is None


def test_the_latest_share_period_is_the_newest_column_that_holds_a_share():
    sh = {"q": {"p": ["Jun 2026", "Sep 2026", "Dec 2026"], "r": {"Promoters": [60, 61, None], "Public": [40, 39, None], "No. of Shareholders": [1, 2, 3]}}}
    assert wp.latest_share_period(sh) == "Sep 2026", "a column with only a holder count is not a share"
    for junk in (None, {}, {"q": None}, {"y": {"p": ["Mar 2026"], "r": {"Promoters": [50]}}}, 5):
        assert wp.latest_share_period(junk) is None, junk


def test_holders_are_due_when_none_are_stored_the_table_has_moved_on_or_the_read_is_old():
    fresh = {"p": "Sep 2026", "at": (NOW - timedelta(days=10)).isoformat(), "g": {}}
    assert wp.holders_due(None, "Sep 2026", NOW_ISO, 80) and wp.holders_due({}, "Sep 2026", NOW_ISO, 80) and wp.holders_due({"p": ""}, "Sep 2026", NOW_ISO, 80)
    assert not wp.holders_due(fresh, "Sep 2026", NOW.isoformat(), 80), "stored, the same period, ten days old"
    assert wp.holders_due(fresh, "Dec 2026", NOW.isoformat(), 80), "the table has a later period than the holders"
    assert not wp.holders_due(fresh, "Jun 2026", NOW.isoformat(), 80) and not wp.holders_due(fresh, None, NOW.isoformat(), 80), "an older table period never makes them due"
    assert wp.holders_due({**fresh, "at": (NOW - timedelta(days=80)).isoformat()}, "Sep 2026", NOW.isoformat(), 80) and not wp.holders_due({**fresh, "at": (NOW - timedelta(days=79)).isoformat()}, "Sep 2026", NOW.isoformat(), 80)
    for bad_at in (None, "soon", 5):
        assert wp.holders_due({**fresh, "at": bad_at}, "Sep 2026", NOW.isoformat(), 80), bad_at


def test_a_profile_refresh_puts_the_stored_holders_back_and_touches_nothing_else():
    row = {"ticker": "X", "shareholding": {"q": {"p": ["Sep 2026"], "r": {"Promoters": [60]}}}, "book_value": 5.0}
    n = {"p": "Sep 2026", "at": NOW_ISO, "g": {}}
    out = wp.with_holders(row, n)
    assert out is row and row["shareholding"]["n"] == n and row["shareholding"]["q"]["r"]["Promoters"] == [60] and row["book_value"] == 5.0
    assert wp.with_holders({"ticker": "X", "book_value": 1.0}, n) == {"ticker": "X", "book_value": 1.0}, "no shareholding in the row: nothing to put back into"
    assert wp.with_holders(None, n) is None and wp.with_holders({"ticker": "X", "shareholding": {"q": 1}}, None) == {"ticker": "X", "shareholding": {"q": 1}}


# ---------------------------------------------------------------------------------------------------- the fetch ----

def holder_routes(cid, groups=None, **over):
    """The five investor answers for one company id; `groups` maps a group word to a payload (default GOOD), a FakeResp or None for a 404."""
    groups = GOOD if groups is None else groups
    out = {}
    for word in wh.HOLDER_GROUP_WORDS:
        g = groups.get(word)
        out[f"/api/3/{cid}/investors/{word}/quarterly/"] = g if isinstance(g, FakeResp) else FakeResp(404, "nf") if g is None else FakeResp(200, json.dumps(g))
    out.update(over)
    return out


def test_the_five_investor_questions_are_asked_for_one_company_with_the_ajax_headers():
    web = FakeWeb(holder_routes(2726))
    raw, outcome = wh.fetch_holders(wn.Net(web, **sleepless), 2726)
    assert outcome == "ok" and set(raw) == set(wh.HOLDER_GROUP_WORDS) and raw["public"]["Demo Marquee Investor"]["Sep 2026"] == "1.80%"
    urls = [u for u, _ in web.calls]
    assert urls == [f"https://www.screener.in/api/3/2726/investors/{w}/quarterly/" for w in wh.HOLDER_GROUP_WORDS], "five requests, in the table's order, nothing else"
    assert all(h.get("X-Requested-With") == "XMLHttpRequest" and h.get("Accept") == "application/json" and h.get("Referer") == "https://www.screener.in/" for _, h in web.calls)
    assert not [u for u in urls if "company/" in u or "http://" in u], "never a company page, always https"


def test_a_group_screener_has_none_for_is_empty_and_the_rest_still_count():
    raw, outcome = wh.fetch_holders(wn.Net(FakeWeb(holder_routes(7, {"promoters": GOOD["promoters"]})), **sleepless), 7)
    assert outcome == "ok" and raw["foreign_institutions"] == {} and raw["promoters"]


def test_every_group_a_404_means_screener_has_no_such_answer_for_this_company():
    assert wh.fetch_holders(wn.Net(FakeWeb(holder_routes(7, {})), **sleepless), 7) == (None, "missing")


@pytest.mark.parametrize("bad", [FakeResp(429, "slow"), FakeResp(500, "oops"), FakeResp(200, "<html>Please log in</html>"), FakeResp(200, "[1, 2]"), FakeResp(200, "null")])
def test_a_refusal_an_error_or_something_that_is_not_the_answer_stores_nothing_and_stops_asking(bad):
    web = FakeWeb(holder_routes(7, {"promoters": GOOD["promoters"], "foreign_institutions": bad}))
    assert wh.fetch_holders(wn.Net(web, **sleepless), 7) == (None, "failed")
    asked = [u for u, _ in web.calls]
    assert asked[0].endswith("/promoters/quarterly/") and not [u for u in asked if "domestic_institutions" in u or "government" in u or "/public/" in u], "it does not go on to the other groups after a failure"


# ---------------------------------------------------------------------------------------------------- the sync ----

def with_ids(db, ids=None):
    for t, cid in (ids or {"RELIANCE": 2726, "SMARTEN": 3001, "ABC": 4002, "XYZ": 5003}).items():
        db.t["stocks"][t]["screener_company_id"] = cid
    return db


def holder_world(**kw):
    return with_ids(prof_world(**kw))


def with_shares(db, tickers=("RELIANCE", "SMARTEN", "ABC", "XYZ"), n=None):
    """Give stocks a stored shareholding table (latest Sep 2026) and, if given, named holders."""
    for t in tickers:
        sh = {"q": {"p": ["Jun 2026", "Sep 2026"], "r": {"Promoters": [60.0, 61.0], "Public": [40.0, 39.0]}}}
        if n is not None:
            sh["n"] = n
        db.t["stock_financials"][t] = {"ticker": t, "quarterly": {"p": ["Sep 2026"], "r": {"Net Profit": [1.0]}}, "annual": None, "fetched_at": "x", "shareholding": sh}
        db.t["stocks"][t]["profile_checked_at"] = (NOW - timedelta(days=1)).isoformat()      # the profile is fresh: only the holders step has work to do
    return db


def investor_calls(web):
    return [u for u, _ in web.calls if "/investors/" in u]


def all_routes(ids=None, groups=None):
    r = prof_routes()
    for cid in (ids or (2726, 3001, 4002, 5003)):
        r.update(holder_routes(cid, groups))
    return r


def n_of(db, t):
    return (db.t["stock_financials"].get(t, {}).get("shareholding") or {}).get("n")


def test_a_watched_stock_gets_its_named_holders_from_the_visit_the_sync_already_makes():
    db = holder_world(history_done=False)
    code, web = run(db, Web(all_routes()))
    n = n_of(db, "RELIANCE")
    assert code == 0 and n["p"] == "Sep 2026" and n["g"]["FIIs"][0] == ["Demo Growth Fund A", 4.2, 3.9] and n["at"] == NOW.astimezone(sync.timezone.utc).isoformat(timespec="seconds")
    assert db.t["stock_financials"]["RELIANCE"]["shareholding"]["q"]["r"]["Promoters"][-1] == 72.35, "the table is still the page's table"
    assert len([u for u in investor_calls(web) if "/2726/" in u]) == 5 and pages(web).count("RELIANCE") == 1


def test_holders_already_stored_and_fresh_are_put_back_and_not_asked_for_again():
    db = holder_world(history_done=False)
    stored = {"p": "Sep 2026", "q": "Jun 2026", "at": (NOW - timedelta(days=5)).astimezone(sync.timezone.utc).isoformat(timespec="seconds"), "g": {"Promoters": [["Kept Trust", 50.0, 50.0]]}}
    with_shares(db, ("RELIANCE",), n=stored)
    code, web = run(db, Web(all_routes()))
    assert code == 0 and n_of(db, "RELIANCE") == stored, "a profile refresh rewrites the whole shareholding, so the holders must survive it"
    assert not [u for u in investor_calls(web) if "/2726/" in u]
    assert db.t["stock_financials"]["RELIANCE"]["shareholding"]["q"]["r"]["Promoters"][-1] == 72.35, "while the table itself is the fresh one"


def test_holders_are_asked_for_again_when_the_table_has_moved_to_a_later_period():
    db = holder_world(history_done=False)
    old = {"p": "Jun 2026", "q": "Mar 2026", "at": (NOW - timedelta(days=5)).astimezone(sync.timezone.utc).isoformat(timespec="seconds"), "g": {"Promoters": [["Old Trust", 50.0, 50.0]]}}
    with_shares(db, ("RELIANCE",), n=old)
    run(db, Web(all_routes()))
    assert n_of(db, "RELIANCE")["p"] == "Sep 2026" and n_of(db, "RELIANCE")["g"]["Promoters"][0][0] == "Demo Promoter Family Trust"


def test_a_failed_read_keeps_what_was_stored_and_stores_nothing_new(capsys):
    db = holder_world(history_done=False)
    old = {"p": "Jun 2026", "q": "Mar 2026", "at": (NOW - timedelta(days=100)).astimezone(sync.timezone.utc).isoformat(timespec="seconds"), "g": {"Promoters": [["Old Trust", 50.0, 50.0]]}}
    with_shares(db, ("RELIANCE",), n=old)
    code, _ = run(db, Web(all_routes(groups={"promoters": FakeResp(429, "slow")})))
    assert code == 0 and n_of(db, "RELIANCE") == old, "the stored holders, as they were"
    assert "holders_failed=" in capsys.readouterr().out


def test_when_the_visit_has_no_time_left_the_holders_wait_for_a_later_run():
    db = holder_world(history_done=False)
    ticks = iter(range(0, 10**9, 100))               # each look at the clock is 100 s later: the 150-second slice is gone after the first page
    code, web = run(db, Web(all_routes()), clock=lambda: next(ticks))
    assert code == 0 and not investor_calls(web), "five more requests would not fit; none were made"
    assert n_of(db, "RELIANCE") is None and db.t["stock_financials"]["RELIANCE"]["shareholding"]


def test_screener_having_no_answer_is_not_stored_as_none_listed_until_another_read_shows_it_is_answering():
    db = holder_world(history_done=False)
    code, web = run(db, Web(all_routes(groups={})), argv=["--daily"])
    assert code == 0 and n_of(db, "RELIANCE") is None and n_of(db, "SMARTEN") is None, "all 404: could be a block; nothing stored, asked again at the next visit"
    db2 = holder_world(history_done=False)
    routes_ = all_routes(ids=(2726,), groups={})
    routes_.update(holder_routes(3001))                         # the second watched stock's holders are readable
    run(db2, Web(routes_), argv=["--daily"])
    assert n_of(db2, "SMARTEN")["g"], "read"
    assert n_of(db2, "RELIANCE") is None, "the first is not stored retroactively by the visit (the backfill does that)"


def test_a_history_run_fills_the_named_holders_watched_first_then_main_board_then_sme_a_stock_at_a_time(capsys):
    db = with_shares(holder_world())
    web = Web(all_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    asked = [re.search(r"/api/3/(\d+)/", u).group(1) for u in investor_calls(web)][::5]
    assert code == 0 and asked == ["2726", "3001", "4002", "5003"], "watched first, then the main board (ABC), then SME (XYZ)"
    assert len(investor_calls(web)) == 20 and "holders_todo=4" in out and "holders_stored=4" in out
    for t in ("RELIANCE", "SMARTEN", "ABC", "XYZ"):
        sh = db.t["stock_financials"][t]["shareholding"]
        assert sh["n"]["g"]["DIIs"][0][0] == "Demo Insurance Co Ltd" and sh["q"]["r"]["Promoters"] == [60.0, 61.0], "the table is untouched; only `n` is added"
        assert db.t["stock_financials"][t]["quarterly"]["r"]["Net Profit"] == [1.0], "and so are the results"
    web2 = Web(all_routes())
    history_run(db, web2)
    assert not investor_calls(web2), "every stock has its holders now: nothing left to do"


def test_a_history_run_only_goes_after_stocks_without_holders_and_those_whose_read_is_old():
    fresh = {"p": "Sep 2026", "q": "Jun 2026", "at": (NOW - timedelta(days=10)).astimezone(sync.timezone.utc).isoformat(timespec="seconds"), "g": {}}
    old = {**fresh, "at": (NOW - timedelta(days=90)).astimezone(sync.timezone.utc).isoformat(timespec="seconds")}
    db = holder_world()
    with_shares(db, ("RELIANCE",), n=fresh)
    with_shares(db, ("SMARTEN",), n=old)
    with_shares(db, ("ABC",))
    with_shares(db, ("XYZ",), n=fresh)
    web = Web(all_routes())
    history_run(db, web)
    asked = sorted({re.search(r"/api/3/(\d+)/", u).group(1) for u in investor_calls(web)})
    assert asked == ["3001", "4002"], "the 90-day-old read and the one with none; not the two fresh ones"
    assert n_of(db, "SMARTEN")["at"] > old["at"] and n_of(db, "RELIANCE") == fresh


def test_each_history_run_spends_a_bounded_slice_on_holders_and_the_next_run_carries_on():
    db = with_shares(holder_world())
    ticks = iter(range(0, 10**9, 500))              # 500 s a look: the 1,200-second slice fits a couple of stocks at most
    history_run(db, clock=lambda: next(ticks))
    first = [t for t in db.t["stock_financials"] if n_of(db, t)]
    assert 0 <= len(first) <= 2, first
    web = Web(all_routes())
    history_run(db, web)
    assert all(n_of(db, t) for t in db.t["stock_financials"]), "the next run finishes the rest"


def test_stocks_without_a_stored_screener_company_id_or_shareholding_are_left_alone():
    db = prof_world()                                  # no company ids stored
    with_shares(db)
    web = Web(all_routes())
    history_run(db, web)
    assert not investor_calls(web) and not any(n_of(db, t) for t in db.t["stock_financials"])
    db2 = holder_world()
    db2.t["stock_financials"]["RELIANCE"] = {"ticker": "RELIANCE", "quarterly": {"p": ["Sep 2026"], "r": {"Net Profit": [1.0]}}, "annual": None, "fetched_at": "x"}
    for t in db2.t["stocks"]:
        db2.t["stocks"][t]["profile_checked_at"] = (NOW - timedelta(days=1)).isoformat()
    web2 = Web(all_routes())
    history_run(db2, web2)
    assert not investor_calls(web2), "no stored shareholding table: no holders to put beside it"


def test_none_listed_answers_wait_for_a_proving_read_and_are_then_stored_for_the_stocks_that_had_none():
    db = with_shares(holder_world())
    r = all_routes(ids=(2726, 3001), groups={})
    r.update(holder_routes(4002))                      # the third stock answers; the first two had no answer at all
    r.update(holder_routes(5003, {}))
    web = Web(r)
    history_run(db, web)
    assert n_of(db, "ABC")["g"] and all(n_of(db, t) and n_of(db, t).get("m") == 1 for t in ("RELIANCE", "SMARTEN", "XYZ")), "once Screener is shown to answer, 'lists none' is believed"
    assert n_of(db, "RELIANCE")["g"] == {}


def test_when_screener_answers_nothing_for_company_after_company_nothing_is_stored_and_the_run_says_so(capsys):
    db = ProfStore()
    for i in range(40):
        t = f"S{i:02d}"
        db.stock(t, f"Stock {i}", "M")
        db.t["stocks"][t].update(history_checked_at="2026-12-02T10:00:00+00:00", profile_checked_at="2026-12-02T10:00:00+00:00", screener_company_id=9000 + i)
    with_shares(db, tuple(db.t["stocks"]))
    web = Web({"screener.in": FakeResp(404, "nf")})
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and not any(n_of(db, t) for t in db.t["stocks"]), "nothing 'lists none' was stored without a proving read"
    assert len(investor_calls(web)) == 5 * sync.MISSING_STREAK and "Screener has stopped answering the investor questions" in out and "holders_missing=" in out


def test_a_refusal_stops_the_holder_load_and_stores_nothing(capsys):
    db = with_shares(holder_world())
    web = Web(all_routes(groups={"promoters": FakeResp(429, "slow")}))
    history_run(db, web)
    assert not any(n_of(db, t) for t in db.t["stock_financials"]) and "holders_failed=" in capsys.readouterr().out


def test_a_database_that_refuses_the_json_path_questions_switches_the_step_off_and_says_so_once(capsys):
    db = with_shares(holder_world())
    real = db.select

    def strict(table, params=None):
        if any("->>" in k for k in (params or {})):
            raise ws.StoreError(400, "PGRST100")
        return real(table, params)
    db.select = strict
    web = Web(all_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and not investor_calls(web) and out.count("named holders: the database did not accept the question") == 1 and "holders_off=1" in out
    assert all(db.t["stocks"][t].get("profile_checked_at") for t in db.t["stocks"]), "the rest of the run was not disturbed"


def test_a_database_outage_is_reported_as_a_failed_step_not_as_the_step_being_off(capsys):
    db = with_shares(holder_world())
    real = db.select

    def down(table, params=None):
        if any("->>" in k for k in (params or {})):
            raise ws.StoreError(503, "")
        return real(table, params)
    db.select = down
    web = Web(all_routes())
    code, _ = history_run(db, web)
    out = capsys.readouterr().out
    assert code == 0 and "holders_backfill: the database did not take it" in out and "steps_failed=1" in out and "holders_off" not in out
    assert not investor_calls(web) and not any(n_of(db, t) for t in db.t["stock_financials"])


def test_a_profile_refresh_of_a_stock_with_holders_keeps_them_in_the_history_backfill_too():
    db = holder_world()
    stored = {"p": "Sep 2026", "q": "Jun 2026", "at": (NOW - timedelta(days=5)).astimezone(sync.timezone.utc).isoformat(timespec="seconds"), "g": {"Promoters": [["Kept Trust", 50.0, 50.0]]}}
    with_shares(db, n=stored)
    for t in db.t["stocks"]:
        db.t["stocks"][t]["profile_checked_at"] = (NOW - timedelta(days=200)).isoformat()      # old: the profile backfill reads the page again
    web = Web(all_routes())
    history_run(db, web)
    assert all(n_of(db, t) == stored for t in db.t["stock_financials"]), "the refresh rewrote the table and put the holders back"
    assert all(db.t["stock_financials"][t]["shareholding"]["q"]["r"]["Promoters"][-1] == 72.35 for t in db.t["stock_financials"]), "with the fresh table"
    assert not investor_calls(web)


def test_without_the_profile_columns_the_holder_step_does_nothing_and_asks_nothing(capsys):
    db = with_ids(prof_world(columns=False))
    web = Web(all_routes())
    history_run(db, web)
    assert not investor_calls(web) and "holders_todo" not in capsys.readouterr().out


def test_the_log_carries_counts_only_never_a_name_or_a_ticker(capsys):
    db = with_shares(holder_world())
    history_run(db, Web(all_routes()))
    out = capsys.readouterr().out
    for word in ("Demo Promoter", "Demo Growth Fund", "RELIANCE", "SMARTEN", "Reliance", "Smarten"):
        assert word not in out, word
    assert re.search(r"holders_stored=4", out)
