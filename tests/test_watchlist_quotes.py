"""Share prices for the Team Watchlist: Yahoo parsing, NSE end-of-day fallback, labelling."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from radar import watchlist_net as wn
from radar import watchlist_quotes as wq
from tests.watchlist_fakes import FakeResp, FakeWeb

IST = wq.IST


def epoch(d: date, h=15, m=30) -> int:
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=IST).timestamp())


def yahoo(days: list[date], closes: list, live=None, session: date | None = None, **meta) -> str:
    m = {"currency": "INR", "exchangeName": "NSI", "regularMarketPrice": live if live is not None else closes[-1],
         "regularMarketTime": epoch(session or days[-1], 14, 50), "regularMarketDayHigh": 1380.5, "regularMarketDayLow": 1360.0,
         "fiftyTwoWeekHigh": 1612.0, "fiftyTwoWeekLow": 1152.0, "regularMarketVolume": 7_654_321, **meta}
    n = len(days)
    return json.dumps({"chart": {"result": [{"meta": m, "timestamp": [epoch(d) for d in days],
                                             "indicators": {"quote": [{"open": [c and c - 1 for c in closes], "high": [c and c + 2 for c in closes],
                                                                       "low": [c and c - 3 for c in closes], "close": closes, "volume": [1] * n}]}}], "error": None}})


D = [date(2026, 11, 24) + timedelta(days=i) for i in range(5)]  # Tue 24 .. Sat 28 (the weekend is irrelevant to the parser)


def test_live_session_uses_the_bar_before_the_last_as_yesterday():
    q = wq.parse_yahoo(yahoo(D[:3], [1350.0, 1360.0, 1371.0], live=1372.4))
    assert q["ltp"] == 1372.4 and q["prev_close"] == 1360.0
    assert q["day_open"] == 1370.0 and q["day_high"] == 1380.5 and q["day_low"] == 1360.0
    assert (q["w52_high"], q["w52_low"], q["volume"], q["source"]) == (1612.0, 1152.0, 7_654_321, "yahoo")
    assert q["sparkline"] == [1350.0, 1360.0, 1372.4], "the chart ends on the live price"
    assert q["asof"].tzinfo is not None and q["asof"].astimezone(IST).date() == D[2]


def test_a_day_the_market_did_not_trade_keeps_the_last_close_as_previous():
    q = wq.parse_yahoo(yahoo(D[:3], [1350.0, 1360.0, 1371.0], live=1371.0, session=D[3]))
    assert q["prev_close"] == 1371.0 and q["day_open"] is None
    assert q["sparkline"][-1] == 1371.0


def test_a_new_listing_with_one_bar_has_no_previous_close():
    q = wq.parse_yahoo(yahoo(D[:1], [250.0]))
    assert q["ltp"] == 250.0 and q["prev_close"] is None


def test_chart_keeps_at_most_thirty_closes_and_skips_missing_bars():
    days = [date(2026, 10, 1) + timedelta(days=i) for i in range(45)]
    closes = [100.0 + i for i in range(45)]
    closes[10] = None
    q = wq.parse_yahoo(yahoo(days, closes))
    assert len(q["sparkline"]) == wq.SPARK_POINTS and None not in q["sparkline"]


def test_bad_answers_give_no_quote():
    for text in ("", "not json", "{}", json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}}),
                 yahoo(D[:2], [0.0, 0.0]), yahoo(D[:2], [10.0, 11.0], currency="USD"),
                 yahoo(D[:2], [5_000_000.0, 5_000_000.0], live=5_000_000.0)):
        assert wq.parse_yahoo(text) is None, text[:60]


def test_an_unusable_live_price_falls_back_to_the_last_good_close():
    for live in (-5, float("nan"), 0):
        q = wq.parse_yahoo(yahoo(D[:2], [10.0, 11.0], live=live))
        assert q and q["ltp"] == 11.0 and q["prev_close"] == 10.0
    q = wq.parse_yahoo(yahoo(D[:2], [10.0, 5_000_000.0], live=5_000_000.0))
    assert q["ltp"] == 10.0 and q["asof"].astimezone(IST).date() == D[0], "an older good bar is dated as itself, not as the bad live time"


def test_fetch_yahoo_escapes_the_symbol_and_is_paced():
    web = FakeWeb({"finance/chart/M%26M.NS": FakeResp(200, yahoo(D[:3], [1.0, 2.0, 3.0]))})
    net = wn.Net(web, sleep=lambda _x: None)
    assert wq.fetch_yahoo(net, "M&M")["ltp"] == 3.0
    assert wq.fetch_yahoo(net, "NOPE") is None


BHAV = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
        + "\n".join(f"S{i:04d}, EQ, 27-Nov-2026, 100.00, 101.00, 105.00, 99.00, 104.00, 103.50, 102.00, 50000, 51.00, 300, 20000, 40.0" for i in range(wq.MIN_BHAV_SYMBOLS + 5))
        + "\nSMARTEN, SM, 27-Nov-2026, 80.00, 81.00, 86.00, 79.50, 85.00, 84.90, 83.00, 12000, 10.00, 80, 5000, 41.6\n")


def test_bhavcopy_quote_appends_one_chart_point_per_session():
    day = date(2026, 11, 27)
    from radar.bhav import parse_bhav
    row = parse_bhav(BHAV, day)["SMARTEN"]
    q = wq.quote_from_bhav(row, day, [80.0, 82.0], "2026-11-26T10:00:00+00:00")
    assert q["ltp"] == 85.0 and q["prev_close"] == 80.0 and q["source"] == "bhavcopy"
    assert q["sparkline"] == [80.0, 82.0, 84.9] and q["volume"] == 12000
    again = wq.quote_from_bhav(row, day, q["sparkline"], q["asof"].isoformat())
    assert again["sparkline"] == [80.0, 82.0, 84.9], "the same session never adds a second point"
    assert q["asof"].astimezone(IST).hour == 15 and q["asof"].astimezone(IST).date() == day
    assert wq.quote_from_bhav({"last": None, "c": None}, day, None, None) is None


def test_52_week_figures_are_not_overwritten_by_a_source_without_them():
    q = {"ltp": 1.0, "prev_close": None, "day_open": None, "day_high": None, "day_low": None, "w52_high": None, "w52_low": None,
         "volume": None, "sparkline": [1.0], "asof": datetime(2026, 11, 27, 10, tzinfo=timezone.utc), "source": "bhavcopy"}
    row = wq.to_row("SMARTEN", q)
    assert "w52_high" not in row and "w52_low" not in row and row["quote_asof"].endswith("+00:00")
    q["w52_high"] = 9.0
    assert wq.to_row("SMARTEN", q)["w52_high"] == 9.0


def test_fetch_bhav_walks_back_to_the_newest_published_file_and_stops_when_refused():
    now = datetime(2026, 11, 28, 11, 0, tzinfo=IST)  # Saturday
    web = FakeWeb({"28112026": FakeResp(404, "no"), "27112026": FakeResp(200, BHAV, "text/csv")})
    got = wq.fetch_bhav(wn.Net(web, sleep=lambda _x: None), now)
    assert got and got[0] == date(2026, 11, 27) and "SMARTEN" in got[1]
    assert all("28112026" not in u for u, _ in web.calls), "a Saturday has no file to ask for"
    refused = FakeWeb({"sec_bhavdata_full": FakeResp(403, "no")})
    assert wq.fetch_bhav(wn.Net(refused, sleep=lambda _x: None), now) is None and len(refused.calls) == 1
    thin = FakeWeb({"sec_bhavdata_full": FakeResp(200, BHAV.split("\n")[0] + "\nA, EQ, 27-Nov-2026, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1\n")})
    assert wq.fetch_bhav(wn.Net(thin, sleep=lambda _x: None), now) is None, "a file with a handful of symbols is a broken one"


def test_bhav_needed():
    wed_noon = datetime(2026, 12, 2, 12, 0, tzinfo=IST)
    wed_night = datetime(2026, 12, 2, 19, 0, tzinfo=IST)
    sat = datetime(2026, 12, 5, 10, 0, tzinfo=IST)
    tue_close = datetime(2026, 12, 1, 15, 30, tzinfo=IST).astimezone(timezone.utc).isoformat()
    wed_close = datetime(2026, 12, 2, 15, 30, tzinfo=IST).astimezone(timezone.utc).isoformat()
    fri_close = datetime(2026, 12, 4, 15, 30, tzinfo=IST).astimezone(timezone.utc).isoformat()
    assert not wq.bhav_needed([], wed_noon)
    assert wq.bhav_needed([{"quote_asof": None}], wed_noon)
    assert not wq.bhav_needed([{"quote_asof": tue_close}], wed_noon), "Tuesday's file is the newest there is at noon on Wednesday"
    assert wq.bhav_needed([{"quote_asof": tue_close}], wed_night), "after the evening publish, Wednesday's file is due"
    assert not wq.bhav_needed([{"quote_asof": wed_close}], wed_night)
    assert not wq.bhav_needed([{"quote_asof": fri_close}], sat)
    assert wq.bhav_needed([{"quote_asof": "garbage"}], sat)
