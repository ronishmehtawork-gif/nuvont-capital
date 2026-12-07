"""The Technicals and Pivot Levels, the indicative band, the change against the previous close and the Market Movers rules, run in Node on the very
file the page carries (radar/watchlist_facts.js). Every figure and ticker here is invented.

The clock is Tuesday 1 December 2026; the market is open from 09:15 to 15:30 India time.
"""
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

FACTS = Path(__file__).resolve().parent.parent / "radar" / "watchlist_facts.js"
NODE = shutil.which("node") or "/opt/node22/bin/node"
pytestmark = pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")

IST = timezone(timedelta(hours=5, minutes=30))
RUNNER = r"""
const F = require(process.argv[1]);
const jobs = JSON.parse(process.argv[2]);
console.log(JSON.stringify(jobs.map(j => F[j.fn](...j.args)), (k, v) => typeof v === "number" && !isFinite(v) ? null : v));
"""


def call(fn, *args):
    out = subprocess.run([NODE, "-e", RUNNER, str(FACTS), json.dumps([{"fn": fn, "args": list(args)}])], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)[0]


def day(n: int) -> int:
    """The nth weekday counting from Thursday 1 October 2026, as yyyymmdd."""
    d = datetime(2026, 10, 1)
    while n:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d.year * 10000 + d.month * 100 + d.day


def series(closes, with_range=False):
    s = {"d": [day(i) for i in range(len(closes))], "px": list(closes)}
    if with_range:
        s["h"] = [c + 2 for c in closes]
        s["l"] = [c - 3 for c in closes]
    return s


def ms(y, mo, d, h, mi):
    return int(datetime(y, mo, d, h, mi, tzinfo=IST).timestamp() * 1000)


# ----- RSI: Wilder, 14 days, plain arithmetic -----

def test_rsi_follows_wilders_smoothing_on_a_known_series():
    # the textbook series (Wilder / StockCharts): 15 closes give the first RSI, later ones are smoothed
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    got = call("rsi", series(closes))
    assert got["closes"] == 15 and got["value"] == pytest.approx(70.46, abs=0.05), "the first reading, as the textbook gives it"
    longer = closes + [46.00, 46.03, 46.41, 46.22, 45.64]
    assert call("rsi", series(longer))["value"] == pytest.approx(57.9, abs=0.5), "the smoothed reading a few sessions later"


def test_rsi_needs_fifteen_unbroken_daily_closes_and_says_no_value_below_that():
    assert call("rsi", series([100 + i for i in range(14)]))["value"] is None
    assert call("rsi", series([100 + i for i in range(15)]))["value"] == 100, "only gains: the index is 100, not infinity"
    assert call("rsi", series([100 - i for i in range(15)]))["value"] == 0
    assert call("rsi", series([100.0] * 15))["value"] == 50, "no change at all reads as the middle, never a division by zero"
    assert call("rsi", {"d": [], "px": []})["value"] is None and call("rsi", None)["value"] is None


def test_rsi_starts_after_a_gap_of_more_than_the_moving_average_gap():
    s = series([100 + (i % 3) for i in range(30)])
    s["d"] = [day(i) for i in range(10)] + [day(i + 30) for i in range(10, 30)]   # six weeks with no close, then the run resumes
    got = call("rsi", s)
    assert got["closes"] == 20, "only the unbroken run that ends the series counts"
    assert got["value"] is not None
    short = series([100 + (i % 3) for i in range(20)])
    short["d"] = [day(i) for i in range(10)] + [day(i + 30) for i in range(10, 20)]
    assert call("rsi", short)["value"] is None, "ten closes after the gap are too few, whatever came before it"


# ----- pivots -----

def test_classic_pivots_use_the_previous_sessions_high_low_and_close():
    p = call("pivots", 110, 100, 105)
    assert p == {"p": 105, "r1": 110, "s1": 100, "r2": 115, "s2": 95, "r3": 120, "s3": 90}
    odd = call("pivots", 24312.45, 24101.2, 24288.9)
    pv = (24312.45 + 24101.2 + 24288.9) / 3
    assert odd["p"] == pytest.approx(pv) and odd["r1"] == pytest.approx(2 * pv - 24101.2) and odd["s1"] == pytest.approx(2 * pv - 24312.45)
    assert odd["r3"] == pytest.approx(24312.45 + 2 * (pv - 24101.2)) and odd["s3"] == pytest.approx(24101.2 - 2 * (24312.45 - pv))


def test_pivots_refuse_figures_that_cannot_be_one_session_and_drop_levels_below_zero():
    assert call("pivots", 100, 110, 105) is None, "high below low"
    assert call("pivots", 110, 100, 120) is None, "close above the high"
    assert call("pivots", 110, 100, 95) is None, "close below the low"
    assert call("pivots", 110, 0, 100) is None and call("pivots", None, 100, 105) is None
    wide = call("pivots", 10, 1, 1.2)
    assert wide["r1"] is not None and wide["s1"] is None and wide["s2"] is None and wide["s3"] is None, "a level at or below zero is not a price"


# ----- the latest completed session -----

NOW_OPEN = ms(2026, 12, 1, 11, 30)
NOW_SHUT = ms(2026, 12, 1, 18, 0)


def test_the_last_session_for_an_index_is_yesterdays_bar_while_the_market_is_open_and_todays_after_it_shuts():
    s = series([100, 101, 102], True)
    s["d"] = [20261127, 20261130, 20261201]
    assert call("lastSession", {}, s, NOW_OPEN, True) == {"h": 103, "l": 98, "c": 101, "day": 20261130, "src": "bars"}
    assert call("lastSession", {}, s, NOW_SHUT, False)["day"] == 20261201


def test_a_nearly_round_the_clock_market_never_uses_its_newest_bar():
    s = series([100, 101, 102], True)
    s["d"] = [20261127, 20261130, 20261201]
    got = call("lastSession", {}, s, NOW_SHUT, False, True)
    assert got["day"] == 20261130 and got["c"] == 101, "the bar before the newest, whatever the Indian clock says"
    assert call("lastSession", {}, series([100]), NOW_SHUT, False, True) is None, "one bar alone has no earlier session"


def test_the_last_session_never_falls_back_to_an_older_bar_when_the_newest_has_no_high_or_low():
    s = series([100, 101, 102], True)
    s["d"] = [20261127, 20261130, 20261201]
    s["h"][1] = None
    assert call("lastSession", {}, s, NOW_OPEN, True) is None
    assert call("lastSession", {}, s, NOW_SHUT, False)["day"] == 20261201, "after the close the newest bar is complete and used"


def test_an_equity_uses_its_own_quote_only_once_that_session_is_over():
    stock = {"day_high": 210, "day_low": 198, "ltp": 205, "quote_asof": "2026-12-01T10:00:00Z"}
    plain = series([200, 201, 202])
    assert call("lastSession", stock, plain, NOW_OPEN, True) is None, "today's quote is not a finished session while the market is open"
    got = call("lastSession", stock, plain, NOW_SHUT, False)
    assert got == {"h": 210, "l": 198, "c": 205, "day": 20261201, "src": "quote"}
    older = dict(stock, quote_asof="2026-11-30T10:00:00Z")
    assert call("lastSession", older, plain, NOW_OPEN, True)["day"] == 20261130, "a quote from an earlier day is a finished session"
    assert call("lastSession", {"ltp": 205}, plain, NOW_SHUT, False) is None


# ----- the indicative band -----

def test_the_indicative_band_is_five_percent_for_sme_and_twenty_for_the_main_board():
    assert call("band", 100, True) == {"pct": 5, "lo": 95, "hi": 105}
    assert call("band", 250.5, False) == {"pct": 20, "lo": pytest.approx(200.4), "hi": pytest.approx(300.6)}
    assert call("band", None, False) is None and call("band", 0, True) is None and call("band", -3, False) is None


# ----- change modes -----

def test_the_change_is_always_the_last_price_against_the_previous_close_in_rupees_and_percent_together():
    s = {"ltp": 379.95, "prev_close": 364.0, "day_open": 370.0}
    got = call("dayChange", s)
    assert got["abs"] == pytest.approx(15.95) and got["pct"] == pytest.approx(15.95 / 364 * 100), "both figures come from the one previous close"
    big = {"ltp": 24300.5, "prev_close": 24200.0, "day_open": 24250.0}
    got = call("dayChange", big)
    assert got["abs"] == pytest.approx(100.5) and got["pct"] == pytest.approx(100.5 / 24200 * 100)
    # numbers that arrive as text from the database are read, not guessed at
    got = call("dayChange", {"ltp": "105.50", "prev_close": "100.00"})
    assert got["abs"] == pytest.approx(5.5) and got["pct"] == pytest.approx(5.5)


def test_todays_open_is_never_the_base_of_the_change_and_a_missing_previous_close_says_nothing():
    # the same figures NSE and every broker print: previous close 364.00 and last price 379.95 read +4.38%; the open of 370.00 would read +2.69%
    s = {"ltp": 379.95, "prev_close": 364.0, "day_open": 370.0}
    assert call("dayChange", s)["pct"] == pytest.approx(4.381, abs=0.001) and abs(call("dayChange", s)["pct"] - 2.69) > 1
    assert call("dayChange", {"ltp": 105, "day_open": 100}) is None, "no previous close: no change, and the open is not a fallback"
    assert call("dayChange", {"ltp": 105, "day_open": 100, "prev_close": None}) is None
    assert call("dayChange", {"ltp": 105, "prev_close": 0}) is None and call("dayChange", {"ltp": 105, "prev_close": -4}) is None
    assert call("dayChange", {"ltp": None, "prev_close": 100}) is None and call("dayChange", {"ltp": "", "prev_close": 100}) is None
    assert call("dayChange", {"ltp": 0, "prev_close": 100}) is None or call("dayChange", {"ltp": 0, "prev_close": 100})["pct"] == pytest.approx(-100.0)
    assert call("dayChange", None) is None and call("dayChange", {}) is None
    out = subprocess.run([NODE, "-e", "console.log(JSON.stringify(Object.keys(require(process.argv[1]))))", str(FACTS)], capture_output=True, text=True, timeout=60)
    keys = json.loads(out.stdout)
    assert "dayChange" in keys and "vsOpen" not in keys and "move" not in keys, "one change helper, against the previous close"


# ----- market movers -----

def row(t, chg=None, ltp=None, hi=None, lo=None, vol=None, avg=None):
    return {"t": t, "chg": chg, "ltp": ltp, "hi": hi, "lo": lo, "vol": vol, "avg": avg}


def test_movers_pick_the_top_gainer_top_loser_nearest_the_high_and_the_biggest_volume_spike():
    m = call("movers", [row("AAA", 2.5, 98, 100, 50, 300, 100), row("BBB", -4.1, 60, 100, 50, 100, 100), row("CCC", 1.1, 99.5, 100, 50),
                        row("DDD", 0.0, 70, 100, 50, 450, 100), row("EEE", -0.2, 40, 100, 50, 120, 100)])
    assert m["gainer"]["t"] == "AAA" and m["loser"]["t"] == "BBB"
    assert m["near"]["t"] == "CCC" and m["near"]["pct"] == pytest.approx(0.5)
    assert m["spike"]["t"] == "DDD" and m["spike"]["times"] == pytest.approx(4.5)


def test_movers_never_name_a_stock_that_did_not_move_or_one_with_missing_figures():
    flat = call("movers", [row("AAA", 0.0, 50, 100, 50), row("BBB", None), row("CCC", None, 90, 100, 50, 10, 0)])
    assert flat["gainer"] is None and flat["loser"] is None and flat["spike"] is None
    assert flat["near"] is None, "90 on a 100 high is 10 percent away, outside the 3 percent window"
    assert call("movers", []) == {"gainer": None, "loser": None, "near": None, "spike": None} and call("movers", None)["gainer"] is None


def test_a_tie_goes_to_the_smaller_symbol_and_a_spike_needs_twice_the_average():
    m = call("movers", [row("ZZZ", 3.0), row("AAA", 3.0), row("MMM", -2.0), row("BBB", -2.0)])
    assert m["gainer"]["t"] == "AAA" and m["loser"]["t"] == "BBB"
    k = call("movers", [row("AAA", None, None, None, None, 199, 100)])
    assert k["spike"] is None, "1.99 times the average is below the spike line"
