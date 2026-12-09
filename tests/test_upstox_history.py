"""A year of daily closes from Upstox for an index whose Yahoo symbol gives no chart (radar/upstox_quotes.py daily_bars and the benchmark
step of the watchlist sync). Nothing touches the network; every index, key and price is invented, and the token is a sentinel."""
from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import quote

from radar import upstox_quotes as uq
from radar import watchlist_assets as wa
from tests.test_upstox_quotes import KEY as EQUITY_KEYS, Up, UStore, answer, client, go, stock, yahoo_routes
from tests.test_watchlist_assets import bench_db
from tests.test_watchlist_history_sync import HistStore
from tests.test_watchlist_assets import bench_routes
from tests.watchlist_fakes import FakeResp

TODAY = date(2026, 12, 1)
KEY = "NSE_INDEX|Nifty Fin Service"


class HUStore(UStore, HistStore):
    """The stand-in database with both the broker columns and the history tables."""


def world(history=True):
    db = bench_db(HUStore)
    db.broker = True
    db.stock("RELIANCE", "Reliance Industries Limited", "M", upstox_key=EQUITY_KEYS["RELIANCE"], board="MAIN").watch("RELIANCE")
    for r in wa.rows():
        if r["asset_class"] == "INDEX":
            db.t["stocks"][r["ticker"]]["upstox_key"] = f"NSE_INDEX|{r['name']}"
    return db


def candle(d: date, close: float, hi=None, lo=None):
    return [f"{d.isoformat()}T00:00:00+05:30", close - 1, hi if hi is not None else close + 2, lo if lo is not None else close - 3, close, 0, 0]


def candles(n=40, newest_first=True):
    days = [TODAY - timedelta(days=i) for i in range(n)]
    rows = [candle(d, 20000.0 + (n - i)) for i, d in enumerate(days)]
    return rows if newest_first else rows[::-1]


def hist(url, headers):
    return FakeResp(200, json.dumps({"status": "success", "data": {"candles": candles()}}))


def web_for(history, quotes=answer, **over):
    def handler(url, headers):
        return history(url, headers) if "historical-candle" in url else quotes(url, headers)
    return Up(handler, {**yahoo_routes(), **bench_routes(), **over})


def no_chart(*names):
    """A Yahoo answer that is not a chart, for the indices named."""
    return {f"chart/{quote(a.yahoo, safe='')}?": FakeResp(404, "{}") for a in wa.CATALOG if a.ticker in names}


# --------------------------------------------------------------------------------------------- the client ----

def test_the_candles_come_back_oldest_first_once_per_day_whichever_way_upstox_orders_them():
    for newest_first in (True, False):
        web = Up(lambda url, h: FakeResp(200, json.dumps({"status": "success", "data": {"candles": candles(30, newest_first)}})))
        bars = client(web).daily_bars(KEY, TODAY)
        assert [b[0] for b in bars] == sorted({b[0] for b in bars}) and len(bars) == 30
        assert bars[-1][0] == TODAY and bars[-1][1] == 20030.0 and bars[-1][2] == 20032.0 and bars[-1][3] == 20027.0


def test_the_request_names_the_key_the_days_in_the_order_upstox_wants_them_and_carries_the_token_only_in_the_header():
    web = Up(hist)
    client(web).daily_bars(KEY, TODAY)
    (url, headers), = web.upstox()
    assert url.startswith("https://api.upstox.com/v3/historical-candle/NSE_INDEX|Nifty%20Fin%20Service/days/1/2026-12-01/")
    assert url.endswith((TODAY - timedelta(days=380)).isoformat())
    assert headers["Authorization"].startswith("Bearer ") and "Bearer" not in url


def test_a_future_day_a_repeated_day_and_a_price_that_is_not_a_number_are_left_out():
    rows = candles(25) + [candle(TODAY + timedelta(days=1), 99999.0), candle(TODAY, 1.0), candle(TODAY - timedelta(days=3), 0), ["bad"], "x", [None, 1, 2, 3, "abc"]]
    web = Up(lambda url, h: FakeResp(200, json.dumps({"data": {"candles": rows}})))
    bars = client(web).daily_bars(KEY, TODAY)
    assert max(b[0] for b in bars) == TODAY and all(b[1] > 0 for b in bars) and len({b[0] for b in bars}) == len(bars)


def test_nothing_usable_is_none_and_a_refused_token_or_a_limit_ends_the_asking():
    for status, text in ((200, "not json"), (200, json.dumps({"data": {}})), (200, json.dumps({"data": {"candles": []}})), (500, ""), (404, "")):
        assert client(Up(lambda url, h, s=status, t=text: FakeResp(s, t))).daily_bars(KEY, TODAY) is None
    for status, why in ((401, "denied"), (403, "denied"), (429, "limited")):
        up = client(Up(lambda url, h, s=status: FakeResp(s, "")))
        assert up.daily_bars(KEY, TODAY) is None and up.stopped == why and up.daily_bars(KEY, TODAY) is None
    bad = client(Up(hist))
    assert bad.daily_bars("not a key", TODAY) is None and bad.daily_bars(None, TODAY) is None


# ----------------------------------------------------------------------------------------- the sync worker ----

def test_an_index_with_no_yahoo_chart_gets_its_year_of_closes_from_upstox(capsys):
    db = world()
    web = web_for(hist, **no_chart("IDX-NIFTYFINSERV", "IDX-NIFTYMEDIA"))
    assert go(db, web) == 0
    for t in ("IDX-NIFTYFINSERV", "IDX-NIFTYMEDIA"):
        h = db.t["stock_history"][t]
        assert h["points"] == 40 and h["last_on"] == TODAY.isoformat() and len(h["closes"]["c"]) == 40 and len(h["closes"]["h"]) == 40
        assert stock(db, t)["history_checked_at"], "the index is stamped, so it is not asked again for about a day"
    assert "bench_history_upstox=2" in capsys.readouterr().out


def test_an_index_yahoo_does_chart_never_asks_upstox_for_history():
    db = world()
    web = web_for(hist)
    go(db, web)
    assert not [u for u, _h in web.upstox() if "historical-candle" in u]
    assert db.t["stock_history"]["IDX-NIFTY50"]["points"] >= 20


def test_a_commodity_never_takes_an_indian_rupee_history_from_upstox():
    db = world()
    web = web_for(hist, **no_chart("CMD-GOLD"))
    go(db, web)
    assert "CMD-GOLD" not in db.t.get("stock_history", {})
    assert not [u for u, _h in web.upstox() if "historical-candle" in u and "MCX" in u]


def test_when_upstox_has_too_few_days_or_is_refused_the_index_keeps_what_it_had(capsys):
    db = world()
    few = lambda url, h: FakeResp(200, json.dumps({"data": {"candles": candles(5)}}))     # noqa: E731
    go(db, web_for(few, **no_chart("IDX-NIFTYFINSERV")))
    assert "IDX-NIFTYFINSERV" not in db.t.get("stock_history", {}) and not stock(db, "IDX-NIFTYFINSERV").get("history_checked_at")
    db2 = world()
    go(db2, web_for(lambda url, h: FakeResp(403, ""), **no_chart("IDX-NIFTYFINSERV")))
    assert "IDX-NIFTYFINSERV" not in db2.t.get("stock_history", {})
    assert "TOKEN" not in capsys.readouterr().out
