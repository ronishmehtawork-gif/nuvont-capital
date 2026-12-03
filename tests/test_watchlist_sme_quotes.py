"""SME stocks get a Yahoo price (about 15 minutes behind) under their SME names when Yahoo has one from today, and fall back cleanly to the
end-of-day file when it does not. Offline: a fake web, an in-memory database."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from radar import watchlist_quotes as wq
from radar import watchlist_sync as sync
from tests.test_watchlist_quotes import yahoo
from tests.test_watchlist_sync import IST, NOW, Web, FakeResp, routes, run, stock, world

TODAY = date(2026, 12, 1)          # NOW is Tuesday 1 December 2026, 15:00 IST, market open
SME_TODAY = yahoo([date(2026, 11, 27), date(2026, 11, 30), TODAY], [84.0, 85.0, 86.4], live=86.4, session=TODAY, regularMarketVolume=5400,
                  fiftyTwoWeekHigh=120.0, fiftyTwoWeekLow=60.0)
SME_OLD = yahoo([date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)], [80.0, 81.0, 99.0], live=99.0, session=date(2026, 11, 27))


def sme_calls(web):
    return [u.split("/chart/")[1].split("?")[0] for u, _ in web.calls if "SMARTEN" in u and "finance.yahoo.com" in u]


def at(h, m, d=1):
    return datetime(2026, 12, d, h, m, tzinfo=IST).astimezone(timezone.utc).isoformat()


# ------------------------------------------------------------------------------------------- the names Yahoo knows ----

def test_an_sme_stock_is_tried_as_symbol_sm_then_plain_and_a_main_board_stock_as_itself():
    assert wq.yahoo_names("SMARTEN", "S") == ["SMARTEN-SM", "SMARTEN"]
    assert wq.yahoo_names("SMARTEN", "S", "SM") == ["SMARTEN-SM", "SMARTEN"]
    assert wq.yahoo_names("SMARTEN", "S", "st") == ["SMARTEN-ST", "SMARTEN"], "the other SME series is tried first when the stock says so"
    assert wq.yahoo_names("SMARTEN", "S", "BE") == ["SMARTEN-SM", "SMARTEN"], "a series that is not an SME one is ignored"
    assert wq.yahoo_names("RELIANCE", "M") == ["RELIANCE"] and wq.yahoo_names("RELIANCE") == ["RELIANCE"]
    assert wq.yahoo_names("M&M", "M") == ["M&M"]


def test_only_a_price_from_todays_session_counts_as_live():
    now = NOW
    assert wq.is_today(wq.parse_yahoo(SME_TODAY), now) is True
    assert wq.is_today(wq.parse_yahoo(SME_OLD), now) is False
    assert wq.is_today(None, now) is False


# --------------------------------------------------------------------------------------------------- a run ----

def test_an_sme_stock_takes_the_yahoo_price_when_its_sme_name_has_one_from_today():
    db = world()
    web = Web(routes(**{"chart/SMARTEN-SM.NS": FakeResp(200, SME_TODAY)}))
    code, _ = run(db, web)
    sme = stock(db, "SMARTEN")
    assert code == 0
    assert (sme["quote_source"], sme["ltp"], sme["prev_close"], sme["volume"]) == ("yahoo", 86.4, 85.0, 5400)
    assert sme["w52_high"] == 120.0 and sme["sparkline_json"] == [84.0, 85.0, 86.4], "a month of closes, not one point a day"
    assert sme_calls(web) == ["SMARTEN-SM.NS"], "the first name answered, so the plain one is not asked"
    assert not any("sec_bhavdata" in u for u, _ in web.calls), "nobody needed the end-of-day file"


def test_it_tries_the_plain_symbol_when_the_sme_name_is_unknown_to_yahoo():
    db = world()
    web = Web(routes(**{"chart/SMARTEN.NS": FakeResp(200, SME_TODAY)}))
    run(db, web)
    assert sme_calls(web) == ["SMARTEN-SM.NS", "SMARTEN.NS"] and stock(db, "SMARTEN")["quote_source"] == "yahoo"


def test_the_other_sme_series_is_asked_for_first_when_the_stock_has_it():
    db = world()
    db.t["stocks"]["SMARTEN"]["series"] = "ST"
    web = Web(routes(**{"chart/SMARTEN-ST.NS": FakeResp(200, SME_TODAY)}))
    run(db, web)
    assert sme_calls(web) == ["SMARTEN-ST.NS"] and stock(db, "SMARTEN")["ltp"] == 86.4


def test_it_falls_back_to_the_end_of_day_file_when_yahoo_knows_neither_name():
    db = world()
    run(db, Web(routes()))
    sme = stock(db, "SMARTEN")
    assert (sme["quote_source"], sme["ltp"]) == ("bhavcopy", 85.0) and sme["sparkline_json"] == [84.9]


def test_an_old_yahoo_price_is_not_used_over_the_end_of_day_file():
    db = world()
    web = Web(routes(**{"chart/SMARTEN-SM.NS": FakeResp(200, SME_OLD), "chart/SMARTEN.NS": FakeResp(200, SME_OLD)}))
    run(db, web)
    sme = stock(db, "SMARTEN")
    assert (sme["quote_source"], sme["ltp"]) == ("bhavcopy", 85.0), "Yahoo's last session was days ago: the official file is better"
    assert sme_calls(web) == ["SMARTEN-SM.NS", "SMARTEN.NS"]


def test_a_refusal_from_yahoo_sends_every_stock_to_the_end_of_day_file(capsys):
    db = world()
    web = Web(routes(drop=("RELIANCE.NS",), **{"finance.yahoo.com": FakeResp(403, "no")}))
    code, _ = run(db, web)
    assert code == 0
    assert stock(db, "SMARTEN")["quote_source"] == "bhavcopy", "the SME stock gets the official end-of-day price"
    assert stock(db, "RELIANCE").get("quote_source") != "yahoo", "and nothing is taken from a host that refused"
    assert len(sme_calls(web)) <= 1, "after a refusal Yahoo is not asked again"


def test_an_sme_stock_that_already_holds_the_latest_official_close_is_not_asked_again():
    db = world()
    db.t["stocks"]["SMARTEN"].update(quote_source="bhavcopy", quote_asof=datetime(2026, 11, 30, 15, 30, tzinfo=IST).isoformat(), ltp=85.0, sparkline_json=[84.9])
    web = Web(routes(**{"chart/SMARTEN-SM.NS": FakeResp(200, SME_TODAY)}))
    run(db, web)
    assert sme_calls(web) == [] and stock(db, "SMARTEN")["quote_source"] == "bhavcopy"


def test_the_run_summary_counts_sme_prices_without_naming_a_stock(capsys):
    db = world()
    run(db, Web(routes(**{"chart/SMARTEN-SM.NS": FakeResp(200, SME_TODAY)})))
    out = capsys.readouterr().out
    assert "quotes_yahoo_sme=1" in out and "SMARTEN" not in out and "RELIANCE" not in out


# --------------------------------------------------------------------------------------- when Yahoo is asked ----

def test_an_sme_stock_is_due_until_it_holds_the_latest_session_s_price():
    s = lambda src, asof: {"segment": "S", "quote_source": src, "quote_asof": asof}
    assert sync.yahoo_due(s(None, None), NOW) and sync.yahoo_due(s("screener", at(15, 0)), NOW)
    # during the session: the official close of yesterday is old news, today's Yahoo price is refreshed every few minutes
    assert sync.yahoo_due(s("bhavcopy", datetime(2026, 11, 27, 15, 30, tzinfo=IST).isoformat()), NOW), "Friday's close is two sessions old"
    assert not sync.yahoo_due(s("bhavcopy", datetime(2026, 11, 30, 15, 30, tzinfo=IST).isoformat()), NOW), "Monday's official close is in"
    assert sync.yahoo_due(s("yahoo", at(14, 50)), NOW) and not sync.yahoo_due(s("yahoo", at(14, 58)), NOW)
    assert sync.yahoo_due(s("yahoo", datetime(2026, 11, 30, 15, 29, tzinfo=IST).isoformat()), NOW), "yesterday's Yahoo price is not today's"
    # after the close: a Yahoo price from today is final, even when the last trade was hours ago
    after = datetime(2026, 12, 1, 17, 0, tzinfo=IST)
    assert not sync.yahoo_due(s("yahoo", at(11, 5)), after) and sync.yahoo_due(s("yahoo", datetime(2026, 11, 30, 11, 5, tzinfo=IST).isoformat()), after)
    assert sync.yahoo_due(s("bhavcopy", datetime(2026, 11, 30, 15, 30, tzinfo=IST).isoformat()), after), "today's close is not in yet"
    # the weekend: Friday's price, from either source, is the latest
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=IST)
    assert not sync.yahoo_due(s("yahoo", datetime(2026, 12, 4, 13, 0, tzinfo=IST).isoformat()), sat)
    assert not sync.yahoo_due(s("bhavcopy", datetime(2026, 12, 4, 15, 30, tzinfo=IST).isoformat()), sat)


def test_the_main_board_rule_is_unchanged():
    m = lambda src, asof: {"segment": "M", "quote_source": src, "quote_asof": asof}
    assert sync.yahoo_due(m("bhavcopy", datetime(2026, 11, 30, 15, 30, tzinfo=IST).isoformat()), NOW), "a main-board stock on the end-of-day file is retried"
