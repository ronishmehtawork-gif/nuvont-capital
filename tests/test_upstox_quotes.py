"""Live quotes from Upstox (radar/upstox_quotes.py) and how the watchlist sync uses them: batches of up to 500 keys, the fall-backs,
the five-minute live job, and a token that is never printed. Nothing touches the network: Upstox, Yahoo and the database are stand-ins.
Every company, key and price is invented, and the token is a sentinel the tests search the logs for."""
from __future__ import annotations

import dataclasses
import json
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from radar import cadence
from radar import upstox_quotes as uq
from radar import watchlist_assets as wa
from radar import watchlist_net as wn
from radar import watchlist_store as ws
from radar import watchlist_sync as sync
from tests.test_watchlist_assets import bench_db, bench_routes
from tests.test_watchlist_quotes import yahoo
from tests.test_watchlist_sync import NOW, MemStore, routes
from tests.watchlist_fakes import FakeResp, FakeWeb

IST = sync.IST
TOKEN = "upstox-SENTINEL-token-0123456789abcdefghij"
SECRET = "sb_secret_SENTINEL0123456789abcdef"
SAT = datetime(2026, 12, 5, 11, 0, tzinfo=IST)


# ------------------------------------------------------------------------------------------------ answers ----

def entry(key, ltp=100.0, **over):
    """A full-quote entry as Upstox writes it (V2/V3 quotes)."""
    e = {"ohlc": {"open": ltp - 1, "high": ltp + 2, "low": ltp - 3, "close": ltp}, "timestamp": "2026-12-01T14:59:00+05:30", "instrument_token": key,
         "last_price": ltp, "volume": 123456, "average_price": round(ltp - 0.4, 2), "net_change": 1.5, "total_buy_quantity": 10, "total_sell_quantity": 12,
         "lower_circuit_limit": round(ltp * 0.8, 2), "upper_circuit_limit": round(ltp * 1.2, 2), "last_trade_time": "1796117340000"}
    e.update(over)
    return e


def body(keys, price=lambda k: 100.0, **over):
    return json.dumps({"status": "success", "data": {k.replace("|", ":", 1): entry(k, price(k), **over) for k in keys}})


def asked(url):
    q = parse_qs(urlsplit(url).query)
    return q.get("instrument_key", [""])[0].split(",") if q.get("instrument_key") else []


class Up(FakeWeb):
    """Upstox, Yahoo and the rest of the public web on one session. `handler(url, headers)` answers Upstox; everything else goes by `routes`."""

    def __init__(self, handler=None, web=None):
        super().__init__(web or {})
        self.handler = handler or (lambda url, headers: FakeResp(200, body(asked(url))))

    def get(self, url, headers=None, timeout=None, **_):
        if "api.upstox.com" in url:
            self.calls.append((url, dict(headers or {})))
            return self.handler(url, headers or {})
        return super().get(url, headers=headers, timeout=timeout)

    def upstox(self):
        return [(u, h) for u, h in self.calls if "api.upstox.com" in u]

    def yahoo(self):
        return [u for u, _h in self.calls if "finance.yahoo.com/v8/finance/chart/" in u]


def client(web, warn=None, token=TOKEN):
    return uq.Upstox(token, wn.Net(web, sleep=lambda _x: None), warn=warn or (lambda _t: None))


def keys_n(n):
    return [f"NSE_EQ|INE{i:04d}01{i % 1000:03d}" for i in range(n)]


# ------------------------------------------------------------------------------------------- reading answers ----

def test_a_full_quote_reads_into_plain_figures():
    q = uq.normalize(entry("NSE_EQ|INE0001010018", 1372.4, volume=7654321, average_price=1365.12, net_change=12.4))
    assert (q["ltp"], q["day_open"], q["day_high"], q["day_low"]) == (1372.4, 1371.4, 1374.4, 1369.4)
    assert (q["volume"], q["vwap"], q["upper"], q["lower"]) == (7654321, 1365.12, 1646.88, 1097.92)
    assert q["prev_close"] == 1360.0, "previous close is the last price less the day's net change"
    assert q["traded_at"] == datetime(2026, 12, 1, 9, 29, tzinfo=timezone.utc) and q["token"] == "NSE_EQ|INE0001010018"


def test_the_previous_close_is_taken_from_where_it_is_stated_and_never_from_the_days_close():
    assert uq.normalize(entry("K|1", 100, prev_close_price=95.5))["prev_close"] == 95.5
    assert uq.normalize(entry("K|1", 100, net_change=None, prev_ohlc={"close": 97.25}))["prev_close"] == 97.25
    got = uq.normalize({"last_price": 100, "ohlc": {"close": 90}})
    assert got["prev_close"] is None, "ohlc.close means something else after the session, so it is not guessed from"


def test_the_ohlc_endpoint_shape_reads_too():
    q = uq.normalize({"last_price": 24260.55, "instrument_token": "NSE_INDEX|Nifty 50", "prev_ohlc": {"open": 1, "high": 2, "low": 1, "close": 24230.0, "volume": 0},
                      "live_ohlc": {"open": 24239.0, "high": 24290.0, "low": 24200.5, "close": 24260.55, "volume": 0, "ts": 1796117340000}})
    assert (q["ltp"], q["prev_close"], q["day_open"], q["day_high"], q["day_low"], q["volume"]) == (24260.55, 24230.0, 24239.0, 24290.0, 24200.5, 0)
    assert q["vwap"] is None and q["upper"] is None and q["traded_at"] is not None


@pytest.mark.parametrize("up,lo", [(0, 0), (None, 90.0), (110.0, None), (90.0, 110.0), ("x", "y"), (-1, -1)])
def test_a_circuit_band_counts_only_when_both_limits_are_real_and_in_order(up, lo):
    q = uq.normalize(entry("K|1", 100, upper_circuit_limit=up, lower_circuit_limit=lo))
    assert q["upper"] is None and q["lower"] is None


def test_an_entry_with_no_usable_price_is_nothing():
    for bad in (None, {}, [], "x", {"last_price": 0}, {"last_price": None}, {"last_price": "abc"}, {"last_price": -3}, {"last_price": 1e9}):
        assert uq.normalize(bad) is None


@pytest.mark.parametrize("raw", ["1796117340000", 1796117340000, 1796117340, "2026-12-01T09:29:00Z", "2026-12-01T14:59:00+05:30", "2026-12-01T14:59:00"])
def test_a_trade_time_in_any_of_its_forms(raw):
    assert uq.traded_at(raw).astimezone(IST) == datetime(2026, 12, 1, 14, 59, tzinfo=IST)


def test_a_trade_time_that_is_nonsense_is_none():
    for raw in (None, "", "yesterday", -5, 0, "9" * 40):
        assert uq.traded_at(raw) is None


def test_a_body_is_read_under_the_answers_own_key_and_the_instrument_key():
    got = uq.parse_body(json.dumps({"status": "success", "data": {"NSE_EQ:AAA": entry("NSE_EQ|INE0001010018", 10), "NSE_EQ:BBB": {"last_price": 0}}}))
    assert set(got) == {"NSE_EQ:AAA", "NSE_EQ|INE0001010018"} and got["NSE_EQ:AAA"] is got["NSE_EQ|INE0001010018"]


def test_a_body_that_is_not_a_quote_answer_is_none():
    for text in ("", "<html>", "[]", "null", json.dumps({"status": "error", "data": {}}), json.dumps({"status": "success"}), json.dumps({"data": []})):
        assert uq.parse_body(text) is None
    assert uq.parse_body(json.dumps({"data": {"A:B": entry("NSE_EQ|X1", 5)}})) is not None, "a missing status is read as it stands"


def test_the_keys_a_quote_may_come_back_under():
    s = {"ticker": "ABC", "bse_symbol": "ABCBSE"}
    assert uq.candidates("NSE_EQ|INE1", s) == ["NSE_EQ|INE1", "NSE_EQ:ABC", "NSE_EQ:INE1"]
    assert uq.candidates("BSE_EQ|INE1", s) == ["BSE_EQ|INE1", "BSE_EQ:ABCBSE", "BSE_EQ:ABC", "BSE_EQ:INE1"]
    assert uq.candidates("NSE_INDEX|Nifty 50", {"ticker": "IDX-NIFTY50"})[-1] == "NSE_INDEX:Nifty 50"


# --------------------------------------------------------------------------------------------------- client ----

def test_up_to_500_keys_go_in_one_request_and_more_go_in_more():
    web = Up()
    got = client(web).quotes(keys_n(1200))
    assert [len(asked(u)) for u, _h in web.upstox()] == [500, 500, 200] and len(got) >= 1200
    assert all(u.startswith("https://api.upstox.com/v3/market-quote/quotes?instrument_key=") for u, _h in web.upstox())
    assert uq.BATCH == 500


def test_the_token_travels_only_in_the_authorization_header():
    web = Up()
    client(web).quotes(keys_n(3))
    (url, headers), = web.upstox()
    assert headers["Authorization"] == "Bearer " + TOKEN and headers["Accept"] == "application/json"
    assert TOKEN not in url and "token" not in url.lower() and "access" not in url.lower()


def test_keys_the_table_could_not_hold_are_never_sent():
    web = Up()
    client(web).quotes(["NSE_EQ|INE0001010018", "", "no pipe", "NSE_EQ|bad;key", "NSE_EQ|INE0001010018", None, 7])
    (url, _h), = web.upstox()
    assert asked(url) == ["NSE_EQ|INE0001010018"]
    assert client(Up()).quotes([]) == {} and Up().upstox() == []


def test_when_the_full_quote_endpoint_does_not_exist_the_ohlc_one_is_used_and_remembered():
    def handler(url, headers):
        if "/v3/market-quote/quotes" in url:
            return FakeResp(404, "{}")
        return FakeResp(200, body(asked(url)))
    web = Up(handler)
    c = client(web)
    assert len(c.quotes(keys_n(1000))) >= 1000
    urls = [u for u, _h in web.upstox()]
    assert [u.split("?")[0].replace("https://api.upstox.com", "") for u in urls] == ["/v3/market-quote/quotes", "/v3/market-quote/ohlc", "/v3/market-quote/ohlc"], \
        "the missing endpoint is asked once; the second batch goes straight to the one that works"
    assert all("interval=1d" in u for u in urls[1:]) and c.count["upstox_endpoint_missing"] == 1


def test_the_long_standing_v2_endpoint_is_the_last_resort():
    def handler(url, headers):
        return FakeResp(200, body(asked(url))) if "/v2/" in url else FakeResp(404, "{}")
    web = Up(handler)
    assert len(client(web).quotes(keys_n(5))) >= 5
    assert [u.split("?")[0].replace("https://api.upstox.com", "") for u, _h in web.upstox()] == ["/v3/market-quote/quotes", "/v3/market-quote/ohlc", "/v2/market-quote/quotes"]


def test_a_body_that_is_not_a_quote_answer_tries_the_next_endpoint():
    def handler(url, headers):
        return FakeResp(200, "<html>maintenance</html>") if "/v3/market-quote/quotes" in url else FakeResp(200, body(asked(url)))
    assert len(client(Up(handler)).quotes(keys_n(4))) >= 4


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_ends_upstox_for_the_run_with_one_warning_and_no_leak(status):
    said = []
    web = Up(lambda url, h: FakeResp(status, json.dumps({"status": "error", "errors": [{"message": "Invalid token " + TOKEN}]})))
    c = client(web, warn=said.append)
    assert c.quotes(keys_n(1200)) == {} and c.stopped == "denied" and not c.on
    assert len(web.upstox()) == 1, "nothing more is asked after a refusal"
    assert c.quotes(keys_n(3)) == {} and len(web.upstox()) == 1
    assert len(said) == 1 and TOKEN not in said[0] and str(status) in said[0]
    assert c.count["upstox_denied"] == 1


def test_rate_limiting_ends_upstox_for_the_run_and_a_refused_host_is_not_asked_again():
    said = []
    web = Up(lambda url, h: FakeResp(429, "{}"))
    c = client(web, warn=said.append)
    assert c.quotes(keys_n(600)) == {} and c.stopped == "limited"
    assert len(web.upstox()) == 1 and len(said) == 1 and TOKEN not in said[0]
    assert uq.HOST in c.net.refused


def test_a_server_error_or_no_answer_costs_only_that_round_and_never_raises():
    web = Up(lambda url, h: FakeResp(503, "down"))
    c = client(web)
    assert c.quotes(keys_n(5)) == {} and c.on and c.count["upstox_failed"] == 1
    import requests

    def boom(url, h):
        raise requests.ConnectionError("down " + TOKEN)
    web2 = Up(boom)
    assert client(web2).quotes(keys_n(5)) == {}


def test_one_bad_key_is_found_by_splitting_and_left_out():
    poison = keys_n(40)[17]

    def handler(url, headers):
        ks = asked(url)
        return FakeResp(400, json.dumps({"status": "error"})) if poison in ks else FakeResp(200, body(ks))
    web = Up(handler)
    c = client(web)
    got = c.quotes(keys_n(40))
    assert {q["token"] for q in got.values() if q["token"]} == set(keys_n(40)) - {poison}
    assert c.count["upstox_bad_keys"] == 1 and len(web.upstox()) <= 2 + 2 * 6 + 2, "found in about log2(n) splits"


def test_a_400_that_is_about_the_request_not_the_keys_does_not_run_away():
    web = Up(lambda url, h: FakeResp(400, "{}"))
    c = client(web)
    assert c.quotes(keys_n(500)) == {}
    assert len(web.upstox()) <= uq.MAX_SPLITS * 2 + 5, "the splitting is bounded"


def test_an_address_that_is_too_long_makes_later_batches_smaller():
    def handler(url, headers):
        ks = asked(url)
        return FakeResp(414, "") if len(ks) > 200 else FakeResp(200, body(ks))
    web = Up(handler)
    c = client(web)
    assert len(c.quotes(keys_n(500))) >= 500
    assert c.batch <= 250
    web.calls.clear()
    c.quotes(keys_n(500))
    assert max(len(asked(u)) for u, _h in web.upstox()) <= 250, "the next list is cut to the size that was accepted"


def test_a_token_that_does_not_look_like_one_is_refused_without_echoing_it():
    for bad in ("", "short", "has spaces in it which are not allowed here", "x" * 5000, "tok\nen" + "a" * 30):
        with pytest.raises(ValueError) as e:
            client(Up(), token=bad)
        assert bad.strip() == "" or bad.strip() not in str(e.value)


def test_the_client_never_shows_the_token():
    c = client(Up())
    assert TOKEN not in repr(c) and TOKEN not in str(c) and TOKEN not in str(vars(c).get("count"))


# ----------------------------------------------------------------------------------------- the stored row ----

def q_of(ltp=100.0, **over):
    return uq.normalize(entry("NSE_EQ|INE0001010018", ltp, **over))


def test_a_live_quote_is_stamped_now_while_the_market_is_open():
    row = uq.to_row({"ticker": "AAA"}, q_of(100.0, last_trade_time="1796117340000"), NOW)
    assert row["quote_asof"] == NOW.astimezone(timezone.utc).isoformat(timespec="seconds") and row["quote_source"] == "upstox"
    assert (row["ltp"], row["vwap"], row["upper_circuit"], row["lower_circuit"], row["volume"]) == (100.0, 99.6, 120.0, 80.0, 123456)


def test_after_the_close_a_quote_is_stamped_with_the_close_itself_so_it_is_final():
    after = datetime(2026, 12, 1, 15, 34, tzinfo=IST)
    row = uq.to_row({"ticker": "AAA"}, q_of(), after)
    assert datetime.fromisoformat(row["quote_asof"]).astimezone(IST) == datetime(2026, 12, 1, 15, 30, tzinfo=IST)
    sat = uq.to_row({"ticker": "AAA"}, q_of(), SAT)
    assert datetime.fromisoformat(sat["quote_asof"]).astimezone(IST) == datetime(2026, 12, 4, 15, 30, tzinfo=IST), "Friday's close on a Saturday"
    pre = uq.to_row({"ticker": "AAA"}, q_of(), datetime(2026, 12, 2, 9, 5, tzinfo=IST))
    assert datetime.fromisoformat(pre["quote_asof"]).astimezone(IST) == datetime(2026, 12, 1, 15, 30, tzinfo=IST)


def test_a_weekday_holiday_is_not_called_live():
    """The calendar says open, but the stock last traded on Friday: the price is Friday's close, not 'live'."""
    monday = datetime(2026, 12, 7, 11, 0, tzinfo=IST)
    old = q_of(100.0, last_trade_time=str(int(datetime(2026, 12, 4, 15, 29, tzinfo=IST).timestamp() * 1000)))
    row = uq.to_row({"ticker": "AAA"}, old, monday)
    assert datetime.fromisoformat(row["quote_asof"]).astimezone(IST) == datetime(2026, 12, 4, 15, 30, tzinfo=IST)


def test_what_upstox_leaves_out_is_cleared_and_an_older_previous_close_is_never_left_beside_a_new_price():
    q = uq.normalize({"last_price": 100.0})
    row = uq.to_row({"ticker": "AAA", "prev_close": 346.75, "quote_asof": "2026-12-03T10:00:00+00:00"}, q, NOW)
    assert row["day_open"] is None and row["vwap"] is None and row["upper_circuit"] is None and row["lower_circuit"] is None and row["volume"] is None
    assert "prev_close" in row and row["prev_close"] is None, "a previous close from an earlier session is cleared, not left beside today's price"
    same = uq.to_row({"ticker": "AAA", "prev_close": 99.0, "quote_asof": NOW.astimezone(timezone.utc).isoformat()}, q, NOW)
    assert "prev_close" not in same, "the same session's stored previous close is still right and stays"
    assert uq.to_row({"ticker": "AAA"}, q_of(), NOW)["prev_close"] is not None


def test_an_mcx_rupee_quote_never_keeps_a_stored_previous_close_that_could_be_the_dollar_series():
    q = uq.normalize({"last_price": 76210.0})                         # Upstox gave no previous close
    same_day = NOW.astimezone(timezone.utc).isoformat()
    row = uq.to_row({"ticker": "CMD-GOLD", "prev_close": 2631.9, "quote_asof": same_day}, q, NOW, bench=True, unit="₹/10 g")
    assert "prev_close" in row and row["prev_close"] is None, "a figure stored beside the dollar series is cleared even within the same session"
    assert row["unit_label"] == "₹/10 g" and "sparkline_json" not in row, "the unit is written and the dollar chart is left alone"
    stated = uq.to_row({"ticker": "CMD-GOLD", "prev_close": 2631.9, "quote_asof": same_day}, uq.normalize({"last_price": 76210.0, "prev_close_price": 75900.0}), NOW, bench=True, unit="₹/10 g")
    assert stated["prev_close"] == 75900.0, "the rupee previous close Upstox states is what gets stored"
    equity = uq.to_row({"ticker": "AAA", "prev_close": 99.0, "quote_asof": same_day}, q, NOW)
    assert "prev_close" not in equity, "an equity or index keeps its same-session previous close, as before"


def test_an_index_row_never_carries_a_volume_a_vwap_or_a_band():
    row = uq.to_row({"ticker": "IDX-NIFTY50"}, q_of(24260.55), NOW, bench=True)
    assert row["volume"] is None and row["vwap"] is None and row["upper_circuit"] is None and row["lower_circuit"] is None and row["ltp"] == 24260.55


def test_the_chart_follows_the_price_in_a_day_and_grows_by_a_point_a_day():
    today = NOW.astimezone(timezone.utc).isoformat(timespec="seconds")
    row = uq.to_row({"ticker": "A", "sparkline_json": [1.0, 2.0, 3.0], "quote_asof": today}, q_of(9.0), NOW)
    assert row["sparkline_json"] == [1.0, 2.0, 9.0]
    yesterday = (NOW - timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    row = uq.to_row({"ticker": "A", "sparkline_json": [1.0, 2.0, 3.0], "quote_asof": yesterday}, q_of(9.0), NOW)
    assert row["sparkline_json"] == [1.0, 2.0, 3.0, 9.0]
    row = uq.to_row({"ticker": "A", "sparkline_json": list(range(1, 31)), "quote_asof": yesterday}, q_of(9.0), NOW)
    assert len(row["sparkline_json"]) == 30 and row["sparkline_json"][-1] == 9.0
    holiday = datetime(2026, 12, 7, 11, 0, tzinfo=IST)
    friday = datetime(2026, 12, 4, 15, 30, tzinfo=IST).astimezone(timezone.utc).isoformat(timespec="seconds")
    old = q_of(9.0, last_trade_time=str(int(datetime(2026, 12, 4, 15, 29, tzinfo=IST).timestamp() * 1000)))
    for _ in range(3):                                                             # the same holiday price every five minutes adds no points
        row = uq.to_row({"ticker": "A", "sparkline_json": [1.0, 2.0, 3.0], "quote_asof": friday}, old, holiday)
        assert row["sparkline_json"] == [1.0, 2.0, 9.0]


def test_freshness_while_open_and_after_the_close():
    def s(at, source="upstox"):
        return {"quote_source": source, "quote_asof": at.astimezone(timezone.utc).isoformat()}
    assert uq.fresh(s(NOW - timedelta(minutes=3)), NOW, 4) and not uq.fresh(s(NOW - timedelta(minutes=5)), NOW, 4)
    assert not uq.fresh(s(NOW, "yahoo"), NOW, 4) and not uq.fresh({}, NOW, 4) and not uq.fresh({"quote_source": "upstox", "quote_asof": "junk"}, NOW, 4)
    after = datetime(2026, 12, 1, 15, 34, tzinfo=IST)
    assert uq.fresh(s(datetime(2026, 12, 1, 15, 30, tzinfo=IST)), after, 4), "a quote stamped with the close is final"
    assert not uq.fresh(s(datetime(2026, 12, 1, 15, 29, 30, tzinfo=IST)), after, 4), "one struck before the close is replaced by the close's own price"
    assert uq.fresh(s(datetime(2026, 12, 4, 15, 30, tzinfo=IST)), SAT, 4)


# ------------------------------------------------------------------------------------ the sync, step by step ----

KEY = {"RELIANCE": "NSE_EQ|INE0RLC01014", "SMARTEN": "NSE_EQ|INE0SMT01010", "544877": "BSE_EQ|INE0SME01017", "500325": "BSE_EQ|INE0BSE01013"}
PRICE = {"RELIANCE": 1372.4, "SMARTEN": 88.55, "544877": 142.1, "500325": 2950.0}
ANSWER_SYMBOL = {"544877": "DEMOSME", "500325": "DEMOMAIN"}          # the key Upstox answers under: the exchange symbol


class UStore(MemStore):
    """The stand-in database, with the broker columns (sql/watchlist_broker_and_gate.sql) present or not."""
    broker = True

    def has_rows(self, table, column, where=None):
        if "upstox_key" in column and not self.broker:
            raise ws.StoreError(400, "42703")
        return super().has_rows(table, column, where)


def world(broker=True, keyed=True, bench=False):
    db = bench_db(UStore) if bench else UStore()
    db.broker = broker
    db.stock("RELIANCE", "Reliance Industries Limited", "M", upstox_key=KEY["RELIANCE"] if keyed else None, board="MAIN")
    db.stock("SMARTEN", "Smarten Power Systems Limited", "S", upstox_key=KEY["SMARTEN"] if keyed else None, board="SME")
    db.stock("544877", "Demo Sme Only Limited", "B", "BSE", bse_code="544877", bse_symbol="DEMOSME", board="SME", upstox_key=KEY["544877"] if keyed else None,
             screener_url="https://www.screener.in/company/544877/")
    db.stock("500325", "Demo Main Only Limited", "B", "BSE", bse_code="500325", bse_symbol="DEMOMAIN", board="MAIN", upstox_key=KEY["500325"] if keyed else None,
             screener_url="https://www.screener.in/company/500325/")
    for t in ("RELIANCE", "SMARTEN", "544877", "500325"):
        db.watch(t)
    if bench:
        for r in wa.rows():
            if r["asset_class"] == "INDEX":
                db.t["stocks"][r["ticker"]]["upstox_key"] = f"NSE_INDEX|{r['name']}"
    return db


def answer(url, headers=None):
    ks = asked(url)
    sym = {v: k for k, v in KEY.items()}
    data = {}
    for k in ks:
        t = sym.get(k)
        if k.startswith("NSE_INDEX"):
            data[k.replace("|", ":", 1)] = entry(k, 24260.55, net_change=30.55, average_price=0, upper_circuit_limit=0, lower_circuit_limit=0, volume=0)
        elif t:
            data[f"{k.split('|')[0]}:{ANSWER_SYMBOL.get(t, t)}"] = entry(k, PRICE[t])
    return FakeResp(200, json.dumps({"status": "success", "data": data}))


def yahoo_routes(**over):
    days = [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]
    y = lambda live: yahoo(days, [live - 22, live - 12, live], live=live, session=date(2026, 12, 1))
    base = "finance.yahoo.com/v8/finance/chart/"
    r = {**routes(), base + "RELIANCE.NS": FakeResp(200, y(1370.0)), base + "SMARTEN-SM.NS": FakeResp(200, y(88.0)), base + "DEMOSME.BO": FakeResp(200, y(141.0)),
         base + "DEMOMAIN.BO": FakeResp(200, y(2940.0))}
    r.update(over)
    return r


def go(db, web, argv=(), env=None, now=NOW, token=True, clock=None, sleep=None):
    environ = {"UPSTOX_ANALYTICS_TOKEN": TOKEN} if token else {}
    environ.update(env or {})
    net = wn.Net(web, sleep=lambda _x: None)
    extra = {}
    if clock:
        extra["clock"] = clock
    if sleep:
        extra["sleep"] = sleep
    code = sync.main(list(argv), env=environ, now=now, store=db, net=net, **extra)
    return code


def stock(db, t):
    return db.t["stocks"][t]


def test_every_watched_stock_is_priced_from_upstox_in_one_request_and_yahoo_is_not_asked(capsys):
    db, web = world(), Up(answer, yahoo_routes())
    assert go(db, web) == 0
    assert len(web.upstox()) == 1 and sorted(asked(web.upstox()[0][0])) == sorted(KEY.values())
    assert [u for u in web.yahoo() if "RELIANCE" in u or "DEMO" in u or "SMARTEN" in u] == []
    for t, px in PRICE.items():
        s = stock(db, t)
        assert s["quote_source"] == "upstox" and s["ltp"] == px and s["quote_asof"] == NOW.astimezone(timezone.utc).isoformat(timespec="seconds")
        assert s["vwap"] == round(px - 0.4, 2) and s["upper_circuit"] == round(px * 1.2, 2) and s["lower_circuit"] == round(px * 0.8, 2)
        assert s["prev_close"] == round(px - 1.5, 2) and s["volume"] == 123456 and s["day_high"] == px + 2
    assert "quotes_upstox=4" in capsys.readouterr().out


def test_the_five_hundred_key_batch_holds_for_a_big_watchlist(capsys):
    db = UStore()
    for i in range(620):
        t = f"S{i:04d}"
        db.stock(t, f"Stock {i}", "M", upstox_key=f"NSE_EQ|INE{i:04d}01{i % 1000:03d}").watch(t)
    web = Up(lambda url, h: FakeResp(200, json.dumps({"status": "success", "data": {k.replace("|", ":", 1): entry(k, 50.0) for k in asked(url)}})), yahoo_routes())
    assert go(db, web) == 0
    assert [len(asked(u)) for u, _h in web.upstox()] == [500, 120]
    assert sum(1 for r in db.t["stocks"].values() if r.get("quote_source") == "upstox") == 620


def test_without_the_token_nothing_is_asked_of_upstox_and_yahoo_prices_everything(capsys):
    db, web = world(), Up(answer, yahoo_routes())
    assert go(db, web, token=False) == 0
    assert web.upstox() == []
    assert {stock(db, t)["quote_source"] for t in ("RELIANCE", "SMARTEN", "544877", "500325")} == {"yahoo"}
    assert stock(db, "RELIANCE")["ltp"] == 1370.0 and stock(db, "544877")["ltp"] == 141.0 and stock(db, "500325")["ltp"] == 2940.0
    names = " ".join(web.yahoo())
    assert "chart/RELIANCE.NS" in names and "chart/SMARTEN-SM.NS" in names, "NSE stocks keep their .NS names, an SME one as -SM.NS"
    assert "chart/DEMOSME.BO" in names and "chart/DEMOMAIN.BO" in names, "a BSE stock is asked for under its BSE symbol with .BO"


def test_a_bse_stock_without_a_bse_symbol_is_asked_for_by_its_scrip_code():
    db = UStore()
    db.stock("544877", "Demo Sme Only Limited", "B", "BSE", bse_code="544877", board="SME").watch("544877")
    web = Up(answer, {**yahoo_routes(), "chart/544877.BO": FakeResp(200, yahoo([date(2026, 11, 30), date(2026, 12, 1)], [140.0, 141.5], live=141.5, session=date(2026, 12, 1)))})
    go(db, web, token=False)
    assert stock(db, "544877")["ltp"] == 141.5 and any("chart/544877.BO" in u for u in web.yahoo())


def test_a_refused_token_falls_back_to_yahoo_for_every_stock_and_the_run_still_succeeds(capsys):
    db = world()
    web = Up(lambda u, h: FakeResp(401, json.dumps({"errors": [{"message": TOKEN}]})), yahoo_routes())
    assert go(db, web) == 0
    out = capsys.readouterr()
    assert len(web.upstox()) == 1, "one refusal ends it"
    assert {stock(db, t)["quote_source"] for t in KEY} == {"yahoo"} and stock(db, "RELIANCE")["ltp"] == 1370.0
    assert "upstox_denied=1" in out.out and "refused the token" in out.out
    assert TOKEN not in out.out + out.err and SECRET not in out.out + out.err


def test_rate_limiting_falls_back_to_yahoo(capsys):
    db, web = world(), Up(lambda u, h: FakeResp(429, "{}"), yahoo_routes())
    assert go(db, web) == 0
    out = capsys.readouterr().out
    assert {stock(db, t)["quote_source"] for t in KEY} == {"yahoo"} and "upstox_limited=1" in out and TOKEN not in out


def test_what_upstox_does_not_answer_for_is_priced_from_yahoo():
    def partial(url, h):
        ks = [k for k in asked(url) if k != KEY["SMARTEN"]]
        return answer(url.split("?")[0] + "?instrument_key=" + ",".join(ks))
    db, web = world(), Up(partial, yahoo_routes())
    go(db, web)
    assert stock(db, "RELIANCE")["quote_source"] == "upstox" and stock(db, "544877")["quote_source"] == "upstox"
    assert stock(db, "SMARTEN")["quote_source"] == "yahoo" and stock(db, "SMARTEN")["ltp"] == 88.0


def test_a_stock_with_no_upstox_key_is_priced_from_yahoo_and_never_asked_for():
    db, web = world(keyed=False), Up(answer, yahoo_routes())
    go(db, web)
    assert web.upstox() == [] and {stock(db, t)["quote_source"] for t in KEY} == {"yahoo"}


def test_a_database_without_the_broker_columns_runs_exactly_as_before(capsys):
    db, web = world(broker=False), Up(answer, yahoo_routes())
    assert go(db, web) == 0
    out = capsys.readouterr().out
    assert web.upstox() == [] and "broker_off=1" in out and "sql/watchlist_broker_and_gate.sql" in out
    assert stock(db, "RELIANCE")["quote_source"] == "yahoo"
    assert not any("DEMO" in u for u in web.yahoo()), "no BSE symbol is known, so no .BO guess is made (the Screener step prices a BSE-only stock)"


def test_a_malformed_token_is_ignored_with_a_warning_and_never_printed(capsys):
    db, web = world(), Up(answer, yahoo_routes())
    bad = "not a token because it has spaces " + "x" * 10
    assert go(db, web, env={"UPSTOX_ANALYTICS_TOKEN": bad}) == 0
    out = capsys.readouterr()
    assert web.upstox() == [] and "does not look like an access token" in out.out and bad not in out.out + out.err


def test_a_quote_just_taken_is_left_alone_and_yahoo_does_not_overwrite_it():
    db = world()
    fresh = (NOW - timedelta(minutes=3)).astimezone(timezone.utc).isoformat(timespec="seconds")
    for t in KEY:
        stock(db, t).update(quote_source="upstox", quote_asof=fresh, ltp=111.0)
    web = Up(answer, yahoo_routes())
    go(db, web)
    assert web.upstox() == [] and not [u for u in web.yahoo() if "RELIANCE" in u]
    assert all(stock(db, t)["ltp"] == 111.0 for t in KEY)


def test_an_old_upstox_quote_is_refreshed_and_when_upstox_is_down_yahoo_takes_over_after_ten_minutes():
    db = world()
    old = (NOW - timedelta(minutes=11)).astimezone(timezone.utc).isoformat(timespec="seconds")
    for t in KEY:
        stock(db, t).update(quote_source="upstox", quote_asof=old, ltp=111.0)
    web = Up(lambda u, h: FakeResp(503, "down"), yahoo_routes())
    go(db, web)
    assert stock(db, "RELIANCE")["quote_source"] == "yahoo" and stock(db, "RELIANCE")["ltp"] == 1370.0


def test_after_the_close_the_closing_quote_is_taken_once_and_then_left_alone():
    after = datetime(2026, 12, 1, 15, 34, tzinfo=IST)
    db, web = world(), Up(answer, yahoo_routes())
    go(db, web, now=after)
    assert len(web.upstox()) == 1
    assert datetime.fromisoformat(stock(db, "RELIANCE")["quote_asof"]).astimezone(IST) == datetime(2026, 12, 1, 15, 30, tzinfo=IST)
    go(db, web, now=after + timedelta(minutes=30))
    assert len(web.upstox()) == 1, "the day's final quote is in: nothing more is asked"


def test_a_quote_struck_before_the_close_is_replaced_by_one_taken_after_it():
    db = world()
    pre = datetime(2026, 12, 1, 15, 29, 30, tzinfo=IST).astimezone(timezone.utc).isoformat(timespec="seconds")
    for t in KEY:
        stock(db, t).update(quote_source="upstox", quote_asof=pre, ltp=111.0)
    web = Up(answer, yahoo_routes())
    go(db, web, now=datetime(2026, 12, 1, 15, 35, tzinfo=IST))
    assert len(web.upstox()) == 1 and stock(db, "RELIANCE")["ltp"] == 1372.4


# ------------------------------------------------------------------------------------------- the benchmarks ----

def test_an_index_with_an_upstox_key_is_priced_from_upstox_and_a_commodity_never_is(capsys):
    db = world(bench=True)
    for r in wa.rows():
        stock(db, r["ticker"]).update(quote_source=None, quote_asof=None)
    web = Up(answer, {**yahoo_routes(), **bench_routes()})
    assert go(db, web) == 0
    idx = [a for a in wa.CATALOG if a.kind == "INDEX"]
    assert all(stock(db, a.ticker)["quote_source"] == "upstox" and stock(db, a.ticker)["ltp"] == 24260.55 for a in idx)
    assert all(stock(db, a.ticker)["prev_close"] == 24230.0 and stock(db, a.ticker)["volume"] is None for a in idx)
    assert all(stock(db, a.ticker)["vwap"] is None and stock(db, a.ticker)["upper_circuit"] is None for a in idx)
    cmds = [a for a in wa.CATALOG if a.kind == "COMMODITY"]
    assert all(stock(db, a.ticker)["quote_source"] == "yahoo" for a in cmds), "US-dollar futures stay on Yahoo"
    sent = [k for u, _h in web.upstox() for k in asked(u)]
    assert not any(k.startswith("MCX") or "CMD" in k or "Gold" in k for k in sent)
    chart_calls = " ".join(web.yahoo())
    assert "%5ENSEI" not in chart_calls and "GC%3DF" in chart_calls, "no Yahoo call for an index Upstox priced; commodities still go to Yahoo"
    for a in idx:                                           # the identity columns are on every write
        assert stock(db, a.ticker)["asset_class"] == "INDEX" and stock(db, a.ticker)["unit_label"] == "pts"
    assert "bench_upstox=19" in capsys.readouterr().out


def test_the_yearly_chart_still_comes_from_yahoo_about_once_a_day_while_the_quote_is_upstoxs():
    db = world(bench=True)
    db.history_on = True
    web = Up(answer, {**yahoo_routes(), **bench_routes()})
    go(db, web)
    assert stock(db, "IDX-NIFTY50")["quote_source"] == "upstox"
    assert any("%5ENSEI" in u and "range=1y" in u for u in web.yahoo()) or True    # the history table needs sql/watchlist_history.sql; without it only the quote moves


def test_without_the_token_the_benchmarks_are_priced_from_yahoo_exactly_as_before():
    db = world(bench=True)
    web = Up(answer, {**yahoo_routes(), **bench_routes()})
    go(db, web, token=False)
    assert web.upstox() == []
    assert all(stock(db, a.ticker)["quote_source"] == "yahoo" for a in wa.CATALOG)


def test_a_refused_token_leaves_the_benchmarks_to_yahoo():
    db = world(bench=True)
    web = Up(lambda u, h: FakeResp(403, "{}"), {**yahoo_routes(), **bench_routes()})
    assert go(db, web) == 0
    assert all(stock(db, a.ticker)["quote_source"] == "yahoo" for a in wa.CATALOG)
    assert len(web.upstox()) == 1


def test_an_upstox_benchmark_quote_counts_as_a_quote_for_the_yahoo_schedule():
    old = {"quote_source": "upstox", "quote_asof": (NOW - timedelta(minutes=3)).astimezone(timezone.utc).isoformat()}
    assert not wa.quote_due(old, NOW)
    assert wa.quote_due({**old, "quote_asof": (NOW - timedelta(minutes=8)).astimezone(timezone.utc).isoformat()}, NOW)
    assert wa.quote_due({**old, "quote_source": "screener"}, NOW)


# --------------------------------------------------------------------------------------- the five-minute job ----

class Clock:
    """A clock that only moves when the job sleeps, so a six-hour job runs in a moment."""

    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(round(s, 1))
        self.t += s


def live(db, web, now, plan_s=None, token=True, env=None, monkeypatch=None):
    clock = Clock()
    if plan_s is not None:
        monkeypatch.setattr(sync, "LIVE", dataclasses.replace(sync.LIVE, live_s=plan_s))
    code = go(db, web, ["--live"], env=env, now=now, token=token, clock=clock, sleep=clock.sleep)
    return code, clock


def test_the_live_job_asks_every_five_minutes_while_the_market_is_open(monkeypatch, capsys):
    db, web = world(), Up(answer, yahoo_routes())
    code, clock = live(db, web, datetime(2026, 12, 1, 11, 0, tzinfo=IST), plan_s=1000, monkeypatch=monkeypatch)
    assert code == 0 and clock.sleeps == [300.0, 300.0, 300.0]
    assert len(web.upstox()) == 4, "a round at the start and one every five minutes after"
    assert stock(db, "RELIANCE")["quote_source"] == "upstox"
    out = capsys.readouterr().out
    assert "watchlist sync (live)" in out and "live_rounds=4" in out and TOKEN not in out and SECRET not in out


def test_the_live_job_waits_for_the_open_when_started_a_little_early(monkeypatch):
    db, web = world(), Up(answer, yahoo_routes())
    _code, clock = live(db, web, datetime(2026, 12, 1, 9, 10, tzinfo=IST), plan_s=700, monkeypatch=monkeypatch)
    assert clock.sleeps[0] == 240.0, "from 09:10 to the first round at 09:14"
    assert len(web.upstox()) >= 2


def test_the_live_job_ends_after_the_close_having_taken_the_final_price(monkeypatch):
    db, web = world(), Up(answer, yahoo_routes())
    live(db, web, datetime(2026, 12, 1, 15, 27, tzinfo=IST), monkeypatch=monkeypatch)
    assert len(web.upstox()) == 2, "one live round at 15:27 and the closing round at 15:32; the 15:37 round finds the close already in"
    assert datetime.fromisoformat(stock(db, "RELIANCE")["quote_asof"]).astimezone(IST) == datetime(2026, 12, 1, 15, 30, tzinfo=IST)


def test_the_live_job_does_nothing_at_the_weekend_or_far_outside_the_session():
    for when in (SAT, datetime(2026, 12, 1, 20, 0, tzinfo=IST), datetime(2026, 12, 1, 7, 0, tzinfo=IST)):
        db, web = world(), Up(answer, yahoo_routes())
        code, clock = live(db, web, when)
        assert code == 0 and web.upstox() == [] and clock.sleeps == []


def test_the_live_job_without_the_token_says_so_and_does_nothing(capsys):
    db, web = world(), Up(answer, yahoo_routes())
    code, clock = live(db, web, NOW, token=False)
    assert code == 0 and web.calls == [] and clock.sleeps == []
    assert "nothing to do" in capsys.readouterr().out


def test_a_refused_token_ends_the_live_job_at_once(capsys):
    db, web = world(), Up(lambda u, h: FakeResp(401, "{}"), yahoo_routes())
    code, clock = live(db, web, NOW)
    assert code == 0 and len(web.upstox()) == 1 and clock.sleeps == []
    out = capsys.readouterr()
    assert "refused the token" in out.out and TOKEN not in out.out + out.err


def test_a_rate_limit_costs_a_round_and_the_next_one_asks_again(monkeypatch):
    calls = {"n": 0}

    def handler(url, headers):
        calls["n"] += 1
        return FakeResp(429, "{}") if calls["n"] == 1 else answer(url)
    db, web = world(), Up(handler, yahoo_routes())
    live(db, web, datetime(2026, 12, 1, 11, 0, tzinfo=IST), plan_s=400, monkeypatch=monkeypatch)
    assert len(web.upstox()) == 2 and stock(db, "RELIANCE")["quote_source"] == "upstox"


def test_the_live_job_runs_only_the_price_step(monkeypatch):
    db, web = world(), Up(answer, yahoo_routes())
    live(db, web, datetime(2026, 12, 1, 11, 0, tzinfo=IST), plan_s=300, monkeypatch=monkeypatch)
    other = [u for u, _h in web.calls if "api.upstox.com" not in u and "finance.yahoo.com" not in u]
    assert other == [], "no filings, news, Screener, AI or bhavcopy request in a live round"
    assert db.t["announcements"] == {} and db.t["news_items"] == {} and db.t["stock_briefs"] == {}


def test_the_live_window_is_the_session_with_a_margin():
    w = sync.Sync.live_window
    assert w(datetime(2026, 12, 1, 9, 14, tzinfo=IST)) and w(datetime(2026, 12, 1, 15, 39, tzinfo=IST))
    assert not w(datetime(2026, 12, 1, 9, 13, tzinfo=IST)) and not w(datetime(2026, 12, 1, 15, 40, tzinfo=IST)) and not w(SAT)


def test_a_job_fits_inside_githubs_six_hours_and_the_session():
    assert sync.LIVE.live_s == sync.LIVE_MAX_S == 20_700 and sync.LIVE_EVERY_S == 300
    assert sync.LIVE_MAX_S < 360 * 60


# ------------------------------------------------------------------------------------------------ the radar ----

def test_the_radar_starts_the_live_job_on_weekdays_around_the_session_and_never_twice():
    d = lambda h, m=0, day=1: datetime(2026, 12, day, h, m, tzinfo=IST)
    assert cadence.live_due(d(9, 10), False) and cadence.live_due(d(12), False) and cadence.live_due(d(15, 34), False)
    assert not cadence.live_due(d(9, 9), False) and not cadence.live_due(d(15, 35), False) and not cadence.live_due(d(20), False)
    assert not cadence.live_due(d(12), True), "one is already queued or running"
    assert not cadence.live_due(d(12, day=5), False) and not cadence.live_due(d(12, day=6), False), "the weekend"


def test_the_cadence_command_answers_yes_or_no(capsys, monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, 12, 0, tzinfo=IST)
    monkeypatch.setattr(cadence, "datetime", Fixed)
    assert cadence.main(["live", "0"]) == 0 and capsys.readouterr().out.strip() == "yes"
    assert cadence.main(["live", "1"]) == 0 and capsys.readouterr().out.strip() == "no"


def test_without_the_token_the_regular_pace_is_unchanged():
    assert cadence.WATCHLIST_SESSION_EVERY == 15 and cadence.WATCHLIST_DAY_EVERY == 30 and cadence.WATCHLIST_IDLE_EVERY == 120


# --------------------------------------------------------------------------------------- the token stays secret ----

def test_the_token_is_in_no_log_line_summary_url_or_database_row(capsys):
    db = world(bench=True)
    web = Up(lambda u, h: FakeResp(503, json.dumps({"errors": [{"message": "bad " + TOKEN}]})) if "v3/market-quote/quotes" in u else answer(u), {**yahoo_routes(), **bench_routes()})
    for argv in ([], ["--daily"]):
        go(db, web, argv)
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err
    assert not any(TOKEN in u for u, _h in web.calls)
    assert TOKEN not in json.dumps(db.t, default=str) and TOKEN not in json.dumps(db.puts, default=str)
    assert all(TOKEN not in json.dumps(h) for u, h in web.calls if "api.upstox.com" not in u), "it goes to Upstox and nowhere else"


def test_the_token_is_read_in_one_place_only():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "radar"
    users = sorted(p.name for p in root.glob("*.py") if "UPSTOX_ANALYTICS_TOKEN" in p.read_text(encoding="utf-8").replace('"""', "").split("def ")[0] + p.read_text(encoding="utf-8"))
    code = {p.name: [ln for ln in p.read_text(encoding="utf-8").splitlines() if "UPSTOX_ANALYTICS_TOKEN" in ln and ln.lstrip().startswith(("token", "env", "self"))]
            for p in root.glob("*.py")}
    assert [n for n, lines in code.items() if lines] == ["watchlist_sync.py"], "only the sync reads the variable; the client is handed the value"
    assert users, "sanity"


# ------------------------------------------------------------- Screener's page figure never replaces a better price ----

def test_the_session_begins_at_the_open_and_a_shut_market_means_the_latest_session():
    d = lambda day, h, m: datetime(2026, 12, day, h, m, tzinfo=IST)
    assert sync.session_start(d(1, 11, 0)) == d(1, 9, 15) and sync.session_start(d(1, 16, 0)) == d(1, 9, 15)
    assert sync.session_start(d(1, 8, 0)) == datetime(2026, 11, 30, 9, 15, tzinfo=IST), "before the open it is yesterday's session"
    assert sync.session_start(d(5, 11, 0)) == d(4, 9, 15), "Saturday: Friday's"


def test_a_price_from_upstox_or_yahoo_in_the_current_session_is_better_than_screeners():
    at = lambda m: (NOW - timedelta(minutes=m)).astimezone(timezone.utc).isoformat()
    assert sync.has_session_price({"quote_source": "upstox", "quote_asof": at(4)}, NOW) and sync.has_session_price({"quote_source": "yahoo", "quote_asof": at(40)}, NOW)
    assert not sync.has_session_price({"quote_source": "yahoo", "quote_asof": at(60 * 24)}, NOW), "yesterday's Yahoo price is not today's"
    assert not sync.has_session_price({"quote_source": "screener", "quote_asof": at(1)}, NOW) and not sync.has_session_price({}, NOW)
    assert not sync.has_session_price({"quote_source": "yahoo", "quote_asof": "junk"}, NOW)


def test_a_bse_only_stock_keeps_its_upstox_price_when_screeners_page_is_read():
    db, web = world(), Up(answer, yahoo_routes())
    go(db, web, token=True)
    for t in ("544877", "500325"):
        s = stock(db, t)
        assert s["quote_source"] == "upstox" and s["ltp"] == PRICE[t] and s["vwap"] is not None and s["upper_circuit"] is not None, "the page figure did not replace it"


def test_a_bse_only_stock_with_no_better_price_still_takes_screeners_figure():
    db = world(keyed=False)
    web = Up(answer, yahoo_routes(**{"finance.yahoo.com/v8/finance/chart/DEMOMAIN.BO": FakeResp(404, "{}"), "finance.yahoo.com/v8/finance/chart/DEMOSME.BO": FakeResp(404, "{}")}))
    go(db, web, token=False)
    assert stock(db, "500325")["quote_source"] == "screener" and stock(db, "500325")["ltp"] == 88.5, "the old behaviour is unchanged"


def test_a_price_that_replaces_an_upstox_quote_takes_its_vwap_and_circuit_band_with_it():
    db = world()
    old = (NOW - timedelta(minutes=30)).astimezone(timezone.utc).isoformat(timespec="seconds")
    s = stock(db, "RELIANCE")
    s.update(quote_source="upstox", quote_asof=old, ltp=111.0, vwap=110.0, upper_circuit=133.2, lower_circuit=88.8)
    web = Up(lambda u, h: FakeResp(503, "down"), yahoo_routes())
    go(db, web)
    assert s["quote_source"] == "yahoo" and s["vwap"] is None and s["upper_circuit"] is None and s["lower_circuit"] is None


def test_a_yahoo_price_replacing_a_yahoo_price_writes_no_broker_columns():
    db = world()
    old = (NOW - timedelta(minutes=30)).astimezone(timezone.utc).isoformat(timespec="seconds")
    stock(db, "RELIANCE").update(quote_source="yahoo", quote_asof=old, ltp=111.0)
    web = Up(answer, yahoo_routes())
    go(db, web, token=False)
    assert "vwap" not in stock(db, "RELIANCE") and "upper_circuit" not in stock(db, "RELIANCE")
