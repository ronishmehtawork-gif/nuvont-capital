"""A newly watched stock gets its first 90-day brief on the next regular run, a few per run at most. Offline: an in-memory database, a fake web and
a fake AI. Stocks that already have a brief keep the old rules: refreshed on a regular run only when a filing or headline landed in the last two days,
and on every daily run. Every company is invented."""
from __future__ import annotations

import pytest

from radar import watchlist_net as wn
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_sync import GEMINI, NOW, MemStore, SpyStore, Web, ai_reply, briefer, put_ann, put_news, routes, run

OLD = "2026-11-28"


def many(n: int, store=None, with_filing: bool = True, brief: bool = False):
    db = store or SpyStore()
    for i in range(n):
        t = f"NEW{i:02d}"
        db.stock(t, f"Newco {i:02d} Limited", "M").watch(t)
        if with_filing:
            put_ann(db, 100 + i, t, "Financial results for the quarter", 20)      # a month-old filing: nothing in the last two days
        if brief:
            db.t["stock_briefs"][(t, OLD)] = {"ticker": t, "brief_date": OLD, "input_hash": "0" * 64, "catalyst_tag": "Earnings", "bullets": []}
    return db


def regular(db, web=None):
    s, web = briefer(db, web=web, plan=sync.REGULAR)
    s.briefs(s.watched())
    return s, web


def briefed(db):
    return sorted(b["ticker"] for b in db.rows("stock_briefs") if b["brief_date"] != OLD)


def test_a_watched_stock_with_no_brief_gets_one_on_the_next_regular_run_even_with_nothing_recent():
    db = many(1)
    s, web = regular(db)
    assert len(web.ai.calls) == 1 and briefed(db) == ["NEW00"], "its only filing is a month old, yet it is briefed at once"
    assert s.count["ai_first_briefs"] == 1


def test_stocks_that_already_have_a_brief_are_left_alone_until_something_new_lands():
    db = many(3, brief=True)
    s, web = regular(db)
    assert not web.ai.calls and not briefed(db)
    assert not [r for r in db.reads if r[0] in ("announcements", "news_items") and "title" in r[2].get("select", "")], "not even read"
    put_news(db, 900, "NEW01", "Newco 01 signs a new order", 0, hours=2)
    s2, web2 = regular(db)
    assert len(web2.ai.calls) == 1 and briefed(db) == ["NEW01"], "refreshed because a headline landed in the last two days"
    assert "ai_first_briefs" not in s2.count, "and that is not a first brief"


def test_a_regular_run_writes_at_most_five_first_briefs_and_the_next_runs_carry_on():
    db = many(8)
    s, web = regular(db)
    assert len(web.ai.calls) == 5 and briefed(db) == [f"NEW{i:02d}" for i in range(5)]
    assert s.count["ai_first_briefs"] == 5 and s.count["ai_first_waiting"] == 3
    s2, web2 = regular(db)
    assert len(web2.ai.calls) == 3 and briefed(db) == [f"NEW{i:02d}" for i in range(8)] and s2.count["ai_first_briefs"] == 3 and "ai_first_waiting" not in s2.count
    s3, web3 = regular(db)
    assert not web3.ai.calls, "nothing left to do"


def test_the_cap_applies_only_to_first_briefs_a_refresh_is_never_held_back_by_it():
    db = many(6)
    # one more stock that already has a brief and has a headline from this morning
    db.stock("OLDCO", "Oldco Limited", "M").watch("OLDCO")
    put_ann(db, 500, "OLDCO", "Financial results for the quarter", 20)
    db.t["stock_briefs"][("OLDCO", OLD)] = {"ticker": "OLDCO", "brief_date": OLD, "input_hash": "0" * 64, "catalyst_tag": "Earnings", "bullets": []}
    put_news(db, 901, "OLDCO", "Oldco wins a large order", 0, hours=1)
    s, web = regular(db)
    got = briefed(db)
    assert len(web.ai.calls) == 6 and "OLDCO" in got and len([t for t in got if t.startswith("NEW")]) == 5
    assert s.count["ai_first_briefs"] == 5 and s.count["ai_first_waiting"] == 1


def test_a_regular_run_reads_the_filings_of_only_a_few_stocks_without_a_brief():
    db = many(25)
    s, web = regular(db)
    wide = [r for r in db.reads if r[0] == "announcements" and "title" in r[2].get("select", "")]
    assert wide and len(wide[0][1]) == sync.FIRST_LOOK_MAX == 15, "no more than the look cap is read in one run"
    assert len(web.ai.calls) == sync.FIRST_BRIEFS_MAX == 5
    assert s.count["ai_first_waiting"] == 20, "ten were not read, ten were read but wait for the next run"


def test_a_stock_with_nothing_at_all_in_the_review_period_is_settled_not_re_read_forever():
    db = many(1, with_filing=False)
    s, web = regular(db)
    rows = db.rows("stock_briefs")
    assert not web.ai.calls and len(rows) == 1 and rows[0]["catalyst_tag"] == "No Update" and rows[0]["bullets"] == [], "an honest 'nothing to summarise', no AI call"
    assert "ai_first_briefs" not in s.count, "and it did not use up a first-brief slot"
    db.reads.clear()
    s2, web2 = regular(db)
    assert not [r for r in db.reads if r[0] == "announcements" and "title" in r[2].get("select", "")], "it has a brief row now, so it is not read again"
    put_news(db, 902, "NEW00", "Newco 00 wins an order", 0, hours=1)
    s3, web3 = regular(db)
    assert len(web3.ai.calls) == 1, "a headline re-opens it, as for any stock with a brief"


def test_nothing_in_the_window_does_not_block_the_stocks_behind_it():
    db = many(7, with_filing=True)
    db.stock("AAA", "Aaa Limited", "M").watch("AAA")           # sorts first, has nothing at all
    s, web = regular(db)
    assert len(web.ai.calls) == 5 and len(briefed(db)) == 6 and "AAA" in briefed(db), "AAA is settled for free, five others are briefed"


def test_the_daily_run_is_unchanged_every_stock_is_looked_at_and_there_is_no_first_brief_cap():
    db = many(8)
    s, web = briefer(db, plan=sync.DAILY)
    s.briefs(s.watched())
    assert len(web.ai.calls) == 8 and len(briefed(db)) == 8
    assert "ai_first_briefs" not in s.count and "ai_first_waiting" not in s.count


def test_a_database_that_cannot_say_which_stocks_have_a_brief_means_no_first_briefs_this_run():
    class Refuses(SpyStore):
        def select_in(self, table, column, values, params=None, size=100):
            if table == "stock_briefs" and (params or {}).get("select") == "ticker":
                raise ws.StoreError(400, "bad")
            return super().select_in(table, column, values, params, size)
    db = many(3, store=Refuses())
    s, web = regular(db)
    assert not web.ai.calls and not briefed(db)


def test_a_database_outage_while_asking_still_stops_the_step_as_before():
    class Down(SpyStore):
        def select_in(self, table, column, values, params=None, size=100):
            if table == "stock_briefs" and (params or {}).get("select") == "ticker":
                raise ws.StoreError(503, "down")
            return super().select_in(table, column, values, params, size)
    db = many(2, store=Down())
    s, web = briefer(db, plan=sync.REGULAR)
    with pytest.raises(ws.StoreError):
        s.briefs(s.watched())


def test_when_the_ai_is_unavailable_first_briefs_are_attempted_within_the_cap_and_retried_next_run():
    from tests.watchlist_fakes import FakeResp
    db = many(7)
    web = Web(routes())
    web.ai.answers = [FakeResp(500, "down")]
    s, web = regular(db, web)
    assert not briefed(db) and s.count["ai_first_briefs"] == sync.FIRST_BRIEFS_MAX and s.count["ai_unavailable"] == sync.FIRST_BRIEFS_MAX
    web.ai.answers = [ai_reply()]
    s2, web2 = regular(db, web)
    assert len(briefed(db)) == sync.FIRST_BRIEFS_MAX, "the next run tries again, and again only five at a time"


def test_the_log_carries_counts_only_no_ticker_and_no_name(capsys):
    db = many(7)
    db.t["stocks"]["NEW00"]["name"] = "Newco 00 Limited"
    code, _ = run(db, Web(routes(), answers=[ai_reply()]))
    out = capsys.readouterr().out
    assert code == 0 and "ai_first_briefs=5" in out and "ai_first_waiting=2" in out
    for secret in ("NEW0", "Newco", "Limited", GEMINI):
        assert secret not in out
