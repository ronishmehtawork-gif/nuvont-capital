"""The live-quotes Edge Function (supabase/functions/live-quotes), run in Node on the very file Deno serves (core.ts).

Everything it talks to is invented in tests/live_quotes_harness.mjs: a Supabase (Auth + REST), Upstox's V3 quote API and Yahoo's chart API.
No tickers, names, prices or tokens here are real. Friday 4 December 2026, 10:30 in India is "now" unless a case says otherwise.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "tests" / "live_quotes_harness.mjs"
FN = ROOT / "supabase" / "functions" / "live-quotes"
NODE = shutil.which("node") or "/opt/node22/bin/node"
pytestmark = pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")


@pytest.fixture(scope="module")
def R():
    out = subprocess.run([NODE, "--experimental-strip-types", "--no-warnings", str(HARNESS)], capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ------------------------------------------------------------------------------------------------- who may ask ----
def test_only_a_signed_in_member_is_answered(R):
    a = R["auth_refused"]
    assert a["none"] == 401 and a["none_body"] == {"error": "sign_in_required"}
    assert a["pub"] == 401, "the publishable key is not a member"
    assert a["anon"] == 401, "an anonymous sign-in is not a member"
    assert a["bad"] == 401, "a token Supabase Auth does not know is refused"
    assert a["put"] == 405
    assert a["upstream_after_refusals"] == 0, "a refused caller must never cost an Upstox, Yahoo or database call"
    assert a["opt"] == 204 and "authorization" in a["opt_cors"]


def test_a_members_token_is_checked_once_a_minute_not_once_a_poll(R):
    m = R["auth_member"]
    assert m["first"] == m["second"] == 200
    assert m["auth_calls"] == 1
    assert m["auth_calls_after_minute"] == 2


def test_the_upstox_token_never_leaves_the_function(R):
    b = R["batch"]
    assert b["token_in_body"] is False and b["secret_in_body"] is False
    assert b["upstox_bearer"] is True and b["upstox_in_url"] is False, "the token travels in Upstox's Authorization header only"
    assert b["rest_apikey_secret"] is True and b["rest_has_bearer"] is False, "the secret key goes in the apikey header only; it is not a JWT"
    assert R["batch_denied"]["token_in_body"] is False and R["ondemand_upstox"]["token_in_body"] is False
    assert b["cache_control"] == "no-store"


# ------------------------------------------------------------------------------------------------- batch mode ----
def test_batch_asks_upstox_once_for_every_watched_equity_index_and_commodity(R):
    b = R["batch"]
    assert b["status"] == 200 and b["ok"] is True and b["upstox_calls"] == 1
    assert b["upstox_url_path"] == "/v3/market-quote/quotes"
    assert b["keys"] == ["MCX_FO|477904", "NSE_EQ|INE000A01011", "NSE_EQ|INE000B01012", "NSE_INDEX|Nifty 50"], "watched equities with a key, plus benchmarks with a key; a stock without one is not sent"
    assert b["tickers"] == ["ACME", "BETA", "CMD-GOLD", "IDX-NIFTY50"]
    assert b["count"] == 4 and b["wrote"] == 4


def test_a_batch_answer_holds_only_what_the_caller_may_see_never_another_members_list(R):
    p = R["batch_privacy"]
    assert p["a"] == ["ACME", "CMD-GOLD", "IDX-NIFTY50"] and p["a_count"] == 3, "the desk list and own list of this member, plus the indices and commodities"
    assert p["b"] == ["BETA", "CMD-GOLD", "IDX-NIFTY50"] and p["b_cached"] is True, "a second member, same cache: their own list, not the first member's"
    assert p["upstox_calls"] == 1, "one Upstox call served both members"
    assert p["other_in_body"] is False, "the other member's ticker is nowhere in the first member's answer"
    assert p["upserted"] == ["ACME", "BETA", "CMD-GOLD", "IDX-NIFTY50"], "the database still gets every watched stock's quote: it is shared market data"
    assert p["failed"] == ["CMD-GOLD", "IDX-NIFTY50"] and p["failed_ok"] is True, "when the member's own list cannot be read, only the indices and commodities are answered"
    m = R["batch_member_reads"]
    assert m["n"] == 1 and m["only_lists"] and m["bearer_is_member"], "the list is read with the member's own token, so row-level security decides, never with the secret key"


def test_batch_maps_the_upstox_fields_the_page_needs(R):
    q = R["batch"]["acme"]
    assert (q["ltp"], q["day_open"], q["day_high"], q["day_low"], q["prev_close"]) == (379.95, 370, 381.5, 368.2, 364)
    assert (q["volume"], q["vwap"], q["upper_circuit"], q["lower_circuit"], q["w52_high"], q["w52_low"]) == (125000, 374.1, 400, 328, 410, 250)
    assert q["quote_source"] == "upstox" and q["quote_updated_at"] == q["quote_asof"]
    g = R["batch"]["gold"]
    assert g["ltp"] == 126500 and g["day_open"] == 126000 and g["unit_label"] == "₹/10 g" and g["volume"] is None
    n = R["batch"]["nifty"]
    assert n["ltp"] == 26050.4 and n["day_open"] == 26000 and n["unit_label"] == "pts" and n["vwap"] is None and n["upper_circuit"] is None


def test_batch_rows_carry_what_the_table_checks(R):
    rows = {r["ticker"]: r for r in R["batch"]["rows"]}
    assert rows["ACME"]["name"] and rows["ACME"]["exchange"] == "NSE" and rows["ACME"]["segment"] == "M"
    assert rows["ACME"].get("unit_label") is None and rows["ACME"].get("asset_class") is None, "an equity row is left to the table's EQUITY default"
    for t, cls, unit in (("IDX-NIFTY50", "INDEX", "pts"), ("CMD-GOLD", "COMMODITY", "₹/10 g")):
        assert (rows[t]["asset_class"], rows[t]["unit_label"], rows[t]["exchange"], rows[t]["segment"]) == (cls, unit, "BENCH", "X"), "the table checks a row as a whole before it notices it exists"
    assert all(r["quote_source"] == "upstox" for r in rows.values())


def test_batch_is_cached_ten_seconds_and_written_back_at_most_every_two_minutes(R):
    c = R["batch_cache"]
    assert c["cached_flag"] is True and c["upstox_after_cache"] == 1, "5 s later: served from the cache, no Upstox call"
    assert c["upstox_after_expiry"] == 2, "11 s later: a fresh Upstox call"
    assert c["batches_after_expiry"] == R["batch"]["upsert_batches"] and c["wrote_after_expiry"] == 0, "but the database is not written again inside two minutes"
    assert c["batches_after_two_minutes"] == 2 * R["batch"]["upsert_batches"] and c["wrote_after_two_minutes"] == 4


def test_batch_falls_back_to_the_ohlc_endpoint_and_says_so_when_upstox_refuses(R):
    f = R["batch_ohlc_fallback"]
    assert f["ok"] is True and f["count"] == 4 and f["paths"] == ["/v3/market-quote/quotes", "/v3/market-quote/ohlc"] and f["interval"] is True
    d = R["batch_denied"]
    assert d["ok"] is False and d["reason"] == "upstox_denied" and d["writes"] == 0
    u = R["batch_unconfigured"]
    assert u["ok"] is False and u["reason"] == "not_configured" and u["upstox_calls"] == 0, "no secret set: the page falls back to the stored quotes"


# --------------------------------------------------------------------------------------------- on-demand mode ----
def test_on_demand_returns_and_saves_the_quote_at_once(R):
    o = R["ondemand_upstox"]
    assert o["ok"] is True and o["mode"] == "ondemand" and o["tickers"] == ["ACME", "CMD-GOLD", "IDX-NIFTY50"], "lower case is accepted; stock, index and commodity alike"
    assert o["upstox_calls"] == 1 and o["yahoo_calls"] == 0 and o["upserts"] >= 1
    r = o["row_acme"]
    assert (r["ltp"], r["day_open"], r["day_high"], r["day_low"], r["prev_close"], r["w52_high"], r["w52_low"], r["volume"], r["vwap"], r["upper_circuit"], r["lower_circuit"]) == (
        379.95, 370, 381.5, 368.2, 364, 410, 250, 125000, 374.1, 400, 328)
    assert r["quote_source"] == "upstox" and r["quote_asof"].endswith("Z")
    assert o["row_gold"]["unit_label"] == "₹/10 g" and o["row_nifty"]["unit_label"] == "pts"


def test_on_demand_after_hours_shows_the_last_sessions_price_stamped_with_its_close(R):
    w = R["ondemand_weekend"]
    assert w["ok"] is True and w["ltp"] == 379.95
    assert w["asof"] == "2026-12-04T10:00:00.000Z", "Saturday: the price is Friday's, stamped 15:30 IST, never 'now'"
    e = R["ondemand_mcx_evening"]
    assert e["acme_asof"] == "2026-12-04T10:00:00.000Z", "16:00 IST: equities have closed"
    assert e["gold_asof"] == "2026-12-04T10:30:00.000Z", "16:00 IST: MCX is still trading, so its price is current"


def test_on_demand_goes_to_yahoo_for_what_upstox_has_no_key_for(R):
    y = R["ondemand_yahoo"]
    assert y["upstox_calls"] == 0, "none of these has an Upstox key"
    assert y["yurls"] == ["NOKEY.NS", "SMEX-SM.NS", "BSETEST.BO", "^CNXIT", "BZ=F"], "NSE .NS, SME -SM.NS, BSE {symbol}.BO, then the benchmark's own Yahoo symbol"
    assert y["got"] == ["500999", "CMD-BRENT", "IDX-NIFTYIT", "NOKEY", "SMEX"] and y["missing"] == ["NOSUCH"]
    r = y["row_nokey"]
    assert (r["ltp"], r["day_open"], r["prev_close"], r["quote_source"]) == (379.95, 370, 364, "yahoo")
    assert y["stale_chart_previous_close_used"] is False, "Yahoo's multi-day chartPreviousClose is never the previous close"
    assert y["row_brent"]["unit_label"] == "USD/bbl" and y["row_brent"]["asset_class"] == "COMMODITY"
    assert y["row_idx"]["unit_label"] == "pts" and y["row_bse"]["exchange"] == "BSE"


def test_on_demand_falls_back_to_yahoo_when_upstox_is_busy(R):
    d = R["ondemand_upstox_down"]
    assert d["ok"] is True and d["source"] == "yahoo" and d["ltp"] == 379.95 and d["upstox_calls"] == 1 and d["yahoo_calls"] == 1


def test_on_demand_caches_each_ticker_for_ten_seconds(R):
    c = R["ondemand_cache"]
    assert c["a"] == {"up": 1, "batches": 2}
    assert c["b"]["up"] == 1 and c["b"]["batches"] == 2 and c["b"]["cached"] is True and c["b"]["got"] == ["ACME"], "4 s later: nothing is fetched or written"
    assert c["c"]["up"] == 2 and c["c"]["cached"] is False, "11 s later: fetched again"


def test_on_demand_takes_at_most_twenty_tickers_and_refuses_nonsense(R):
    l = R["ondemand_limits"]
    assert l["status"] == 200 and l["asked_in_query"] == 20 and l["missing_count"] == 20
    assert l["bad_status"] == 400 and l["empty_status"] == 400
    assert l["unk_missing"] == ["NOSUCH"] and l["unk_quotes"] == {}
    assert l["parse"] == ["A", "B", "C", "D"], "the query string and the body are merged, upper-cased, de-duplicated"


# --------------------------------------------------------------------------------------------------- the pieces ----
def test_upstox_entries_are_read_under_every_name_and_bad_ones_are_dropped(R):
    n = R["normalize"]
    assert n["keys"] == ["NSE_EQ:ACME", "NSE_EQ|INE000A01011"], "each quote is found under its symbol key and its instrument token; a zero price is dropped"
    a = n["acme"]
    assert a["prev_close"] == 98 and a["day_open"] == 98, "previous close derived from the change when it is not given; open from the ohlc block"
    assert a["upper"] is None and a["lower"] is None, "an upper limit below the lower one is nonsense and is not stored"
    assert n["error_body"] is None and n["not_json"] is None


def test_market_hours_and_the_stamp_follow_india_time(R):
    c = R["clock"]
    assert c["open_fri_1030"] is True and c["open_sat"] is False and c["eq_fri_1600"] is False
    assert c["mcx_fri_1600"] is True and c["mcx_sat"] is False
    assert c["last_close_sat"] == c["last_close_fri_1600"] == "2026-12-04T10:00:00.000Z" and c["last_close_mcx_sat"] == "2026-12-04T18:00:00.000Z"


def test_yahoo_symbols_and_the_yahoo_reader(R):
    n = R["yahoo_names"]
    assert n["sme"] == {"names": ["SMEX-SM", "SMEX"], "suffix": ".NS"} and n["main"] == {"names": ["NOKEY"], "suffix": ".NS"}
    assert n["bse"] == {"names": ["BSETEST", "500999"], "suffix": ".BO"} and n["idx"]["names"] == ["^NSEI"] and n["cmd"]["names"] == ["BZ=F"]
    p = R["parse_yahoo"]
    y = p["yq"]
    assert (y["ltp"], y["prev_close"], y["day_open"]) == (379.95, 364, 370), "the previous close is the prior day's close even with a duplicated live bar and a stale chartPreviousClose of 346.75"
    assert p["usd_refused_for_equity"] is None and p["usd_ok_for_bench"] is True and p["junk"] is None


# ------------------------------------------------------------------------------- how it is deployed and wired ----
def test_the_entrypoint_is_thin_and_reads_its_keys_from_the_platforms_environment():
    src = (FN / "index.ts").read_text(encoding="utf-8")
    assert "Deno.serve" in src and 'from "./core.ts"' in src
    for name in ("UPSTOX_ANALYTICS_TOKEN", "SUPABASE_SECRET_KEYS", "SUPABASE_PUBLISHABLE_KEYS", "SUPABASE_URL"):
        assert name in src
    assert "console." not in src and "console." not in (FN / "core.ts").read_text(encoding="utf-8"), "nothing about a request, a ticker or a secret is ever logged"


def test_the_function_has_no_runtime_specific_code_in_its_core():
    core = (FN / "core.ts").read_text(encoding="utf-8")
    assert "Deno." not in core and "import " not in core.replace("// ", ""), "the same core runs under Deno and Node"
    assert "innerHTML" not in core and "eval(" not in core


def test_supabase_config_keeps_the_jwt_check_in_code():
    cfg = ROOT / "supabase" / "config.toml"
    assert cfg.exists()
    text = cfg.read_text(encoding="utf-8")
    assert "[functions.live-quotes]" in text and "verify_jwt = false" in text
