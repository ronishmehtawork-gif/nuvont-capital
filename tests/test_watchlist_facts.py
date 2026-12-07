"""The "What changed" rules, run in Node on the very file the page carries (radar/watchlist_facts.js).

Every company, figure and title below is invented. Nothing here comes from the live database.
The clock is Tuesday 1 December 2026, 11:30 in India; amounts are in rupees crore, prices in rupees.
"""
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

FACTS = Path(__file__).resolve().parent.parent / "radar" / "watchlist_facts.js"
NODE = shutil.which("node") or "/opt/node22/bin/node"
pytestmark = pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")

NOW = int(datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc).timestamp() * 1000)
RUNNER = r"""
const F = require(process.argv[1]);
const jobs = JSON.parse(process.argv[2], (k, v) => v === "@Infinity" ? Infinity : v === "@-Infinity" ? -Infinity : v === "@NaN" ? NaN : v);
const out = jobs.map(j => {
  if (j.fn === "build") return F.build(j.ctx, j.opts);
  if (j.fn === "summary") return F.summary(j.rows);
  if (j.fn === "view") return F.summaryFromView(j.row);
  if (j.fn === "k") return F.K;
  if (j.fn === "pick") return F.pick(F.build(j.ctx, j.opts), j.n);
  throw new Error("unknown job");
});
console.log(JSON.stringify(out));
"""


def run(*jobs):
    out = subprocess.run([NODE, "-e", RUNNER, str(FACTS), json.dumps(list(jobs))], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def build(ctx, **opts):
    return run({"fn": "build", "ctx": ctx, "opts": opts or None})[0]


def ids(ctx, **opts):
    return [f["id"] for f in build(ctx, **opts)]


def ctx(**kw):
    return {"now": NOW, **kw}


def text_of(facts):
    return " | ".join(" ".join([f["head"], f["short"], *f["lines"], f["src"]["text"], f.get("note", ""), f.get("badge", ""), f["hero"]["v"], f["hero"]["k"], f["ctx"]]) for f in facts)


# ---------- results ----------
QS = ["Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
ASOF = "2026-11-30T10:00:00Z"


def fin(rows, p=QS, state="ok"):
    return {"state": state, "asof": ASOF, "p": p, "rows": rows}


def results(rows, p=QS):
    got = [f for f in build(ctx(fin=fin(rows, p))) if f["id"] == "results"]
    return got[0] if got else None


INDUSTRIAL = {"Sales": [310, 325, 340.5, 352, 366, 371.25, 389, 402], "Net Profit": [26.25, 27.4, 31.9, 32.9, 37.9, 35.6, 40.3, 43.9],
              "OPM %": [15.5, 15.7, 16.3, 16.5, 17.2, 16.5, 17.2, 17.7]}


def test_results_show_both_amounts_in_crores_with_year_on_year_and_quarter_on_quarter():
    f = results(INDUSTRIAL)
    assert f["head"] == "Results for the quarter ended Sep 2026"
    assert f["lines"] == [
        "Sales ₹ 402 Cr · YoY 14.2% higher (₹ 352 Cr, Sep 2025) · QoQ 3.3% higher (₹ 389 Cr, Jun 2026)",
        "Net profit ₹ 43.90 Cr · YoY 33.4% higher (₹ 32.90 Cr, Sep 2025) · QoQ 8.9% higher (₹ 40.30 Cr, Jun 2026)",
        "OPM 17.7% · YoY 1.2 percentage points higher (16.5%, Sep 2025) · QoQ 0.5 percentage points higher (17.2%, Jun 2026)",
    ]
    assert f["src"]["text"] == "Screener quarterly results · updated 30 Nov 2026"


def test_a_fall_is_lower_and_no_change_is_unchanged():
    rows = {"Sales": [0, 0, 0, 200, 0, 0, 200, 190], "Net Profit": [0, 0, 0, 10, 0, 0, 10, 10], "OPM %": [0, 0, 0, 9, 0, 0, 8, 8]}
    f = results(rows)
    assert f["lines"][0] == "Sales ₹ 190 Cr · YoY 5.0% lower (₹ 200 Cr, Sep 2025) · QoQ 5.0% lower (₹ 200 Cr, Jun 2026)"
    assert f["lines"][1] == "Net profit ₹ 10.00 Cr · YoY unchanged (₹ 10.00 Cr, Sep 2025) · QoQ unchanged (₹ 10.00 Cr, Jun 2026)"
    assert f["lines"][2] == "OPM 8.0% · YoY 1.0 percentage points lower (9.0%, Sep 2025) · QoQ unchanged (8.0%, Jun 2026)"


def test_banks_and_finance_companies_use_revenue_and_financing_margin():
    q = QS[-4:]
    f = results({"Revenue": [1210, 1260, 1305, 1342], "Financing Profit": [410, 433, 450, 462], "Financing Margin %": [34, 34, 34, 34], "Net Profit": [122, 131, 140, 148]}, q)
    assert f["lines"] == [
        "Revenue ₹ 1,342 Cr · QoQ 2.8% higher (₹ 1,305 Cr, Jun 2026)",          # no Sep 2025 column: no year-on-year, and none is invented
        "Net profit ₹ 148 Cr · QoQ 5.7% higher (₹ 140 Cr, Jun 2026)",
        "Financing margin 34.0% · QoQ unchanged (34.0%, Jun 2026)",
    ]
    # Sales wins over Revenue when a table has both; OPM wins over Financing Margin
    both = results({"Sales": [1] * 8, "Revenue": [2] * 8, "Net Profit": [1] * 8, "OPM %": [5] * 8, "Financing Margin %": [6] * 8})
    assert both["lines"][0].startswith("Sales ") and both["lines"][2].startswith("OPM ")


def test_not_meaningful_when_the_earlier_figure_is_zero_negative_or_missing_or_the_figure_turned_negative():
    rows = {"Sales": [0, 0, 0, 0, 0, 0, None, 402], "Net Profit": [0, 0, 0, -4.1, 0, 0, 40.3, -5], "OPM %": [0] * 8}
    f = results(rows)
    # zero base (year ago) and missing base (previous quarter): both amounts, "n.m." and a dash for the one that is missing
    assert f["lines"][0] == "Sales ₹ 402 Cr · YoY n.m. (₹ 0.00 Cr, Sep 2025) · QoQ n.m. (—, Jun 2026)"
    # negative base, and a figure that fell below zero from a positive base
    assert f["lines"][1] == "Net profit ₹ −5.00 Cr · YoY n.m. (₹ −4.10 Cr, Sep 2025) · QoQ n.m. (₹ 40.30 Cr, Jun 2026)"
    assert "n.m." in f["note"]
    # a missing latest figure leaves that line out rather than printing a zero
    g = results({"Sales": [1] * 7 + [None], "Net Profit": [1] * 7 + [3]})
    assert [x.split(" ")[0] for x in g["lines"]] == ["Net"]


def test_quarters_are_found_by_their_label_not_by_position():
    p = ["Sep 2025", "Jun 2026", "Sep 2026"]                      # gaps in between: the positions are no help, the labels are
    f = results({"Sales": [100, 120, 150], "Net Profit": [10, 12, 15]}, p)
    assert f["lines"][0] == "Sales ₹ 150 Cr · YoY 50.0% higher (₹ 100 Cr, Sep 2025) · QoQ 25.0% higher (₹ 120 Cr, Jun 2026)"
    g = results({"Sales": [100, 120, 150], "Net Profit": [10, 12, 15]}, ["Dec 2025", "Jun 2026", "Sep 2026"])   # no Sep 2025 column
    assert " YoY " not in g["lines"][0] and "QoQ 25.0% higher" in g["lines"][0]
    h = results({"Sales": [100, 120, 150], "Net Profit": [10, 12, 15]}, ["Dec 2025", "Mar 2026", "Sep 2026"])      # neither earlier column
    assert h["lines"][0] == "Sales ₹ 150 Cr"
    odd = results({"Sales": [100, 120, 150], "Net Profit": [10, 12, 15]}, ["a", "b", "latest quarter"])
    assert odd["head"] == "Results for the quarter ended latest quarter" and odd["lines"][0] == "Sales ₹ 150 Cr"


def test_an_unsupported_or_broken_layout_says_so_and_no_layout_says_nothing():
    plain = "Results layout not supported yet"
    # no Net Profit row
    assert results({"Sales": [1] * 8, "Premium": [2] * 8})["head"] == plain
    # a column whose length does not match the periods is not a column
    assert results({"Sales": [1] * 7, "Net Profit": [1] * 8})["head"] == plain
    f = [x for x in build(ctx(fin={"state": "unsupported", "asof": ASOF})) if x["id"] == "results"][0]
    assert f["head"] == plain and f["lines"] == []
    assert build(ctx(fin={"state": "none"})) == [] and build(ctx(fin=None)) == []
    assert build(ctx(fin={"state": "ok", "p": [], "rows": {}})) [0]["head"] == plain
    assert results({"Sales": [None] * 8, "Net Profit": [None] * 8}) is None                        # nothing usable in the latest quarter: no fact


def test_results_ignore_anything_that_is_not_a_finite_number():
    rows = {"Sales": [310, 325, 340.5, "352", "@NaN", None, "@Infinity", 402], "Net Profit": [1e300, 2, 3, 4, 5, 6, [7], 8], "OPM %": [1, 1, 1, True, 1, 1, 1, 17.7]}
    f = results(rows)
    assert f["lines"][0] == "Sales ₹ 402 Cr · YoY n.m. (—, Sep 2025) · QoQ n.m. (—, Jun 2026)"          # text, NaN, null, Infinity: all "missing"
    assert f["lines"][1] == "Net profit ₹ 8.00 Cr · YoY 100.0% higher (₹ 4.00 Cr, Sep 2025) · QoQ n.m. (—, Jun 2026)"   # [7] is not a figure
    assert f["lines"][2] == "OPM 17.7% · QoQ 16.7 percentage points higher (1.0%, Jun 2026)"              # true is not a figure either
    huge = results({"Sales": [1e300] * 8, "Net Profit": [1] * 8})
    assert huge["lines"] == ["Net profit ₹ 1.00 Cr · YoY unchanged (₹ 1.00 Cr, Sep 2025) · QoQ unchanged (₹ 1.00 Cr, Jun 2026)"]
    assert results({"Sales": "oops", "Net Profit": {"a": 1}}) ["head"] == "Results layout not supported yet"
    long = results(INDUSTRIAL, QS[:-1] + ["x" * 5000])
    assert len(long["head"]) < 80


def test_large_amounts_use_indian_digit_grouping_in_crores_never_lakhs():
    f = results({"Sales": [1000000, 1000000, 1000000, 1000000, 1000000, 1000000, 1000000, 1234567.8], "Net Profit": [1] * 8})
    assert f["lines"][0].startswith("Sales ₹ 12,34,568 Cr")
    assert "lakh" not in text_of([f]).lower() and "thousand" not in text_of([f]).lower()


# ---------- price ----------
def quote(ltp, prev=100.0, hi=None, lo=None, asof="2026-12-01T05:50:00Z", label="End of day", open="same"):
    """`prev` is the day's base: the day move is measured from the PREVIOUS CLOSE, and today's open (`open`, a plain price) is never used for it."""
    return {"ltp": ltp, "prev": prev, "open": 100.0 if open == "same" else open, "hi": hi, "lo": lo, "asof": asof, "label": label}


def only(facts, fid):
    got = [f for f in facts if f["id"] == fid]
    return got[0] if got else None


def test_a_day_move_of_five_percent_or_more_is_a_fact_in_either_direction():
    assert only(build(ctx(quote=quote(104.99))), "move") is None
    up = only(build(ctx(quote=quote(105))), "move")
    assert up["head"] == "Day move: 5.0% higher than the previous close" and up["lines"] == ["Latest price ₹ 105.00 against a previous close of ₹ 100.00."]
    assert up["src"]["text"] == "Quote · End of day · 1 Dec 2026"
    assert only(build(ctx(quote=quote(95.01))), "move") is None
    assert only(build(ctx(quote=quote(95))), "move")["head"] == "Day move: 5.0% lower than the previous close"
    assert only(build(ctx(quote=quote(318.75, 300))), "move")["head"] == "Day move: 6.3% higher than the previous close"
    # thresholds hold even where binary arithmetic would round the wrong way
    assert only(build(ctx(quote=quote(1050.0, 1000.0))), "move") is not None
    assert only(build(ctx(quote=quote(1262.10 * 1.05, 1262.10))), "move") is not None


def test_a_day_move_is_measured_from_the_previous_close_and_never_from_todays_open():
    # the open sits far from the previous close: a quote with an open of 70 and a previous close of 100 must read +5%, not +50%
    q = {"ltp": 105, "open": 70.0, "prev": 100.0, "hi": None, "lo": None, "asof": "2026-12-01T05:50:00Z", "label": "End of day"}
    m = only(build(ctx(quote=q)), "move")
    assert m["head"] == "Day move: 5.0% higher than the previous close"
    # a previous close that is not there (or is zero) gives no move at all: the open is never the fallback
    assert only(build(ctx(quote=quote(120, prev=None, open=70.0))), "move") is None
    assert only(build(ctx(quote=quote(120, prev=0, open=70.0))), "move") is None
    assert only(build(ctx(quote={"ltp": 120, "open": 70.0, "hi": None, "lo": None, "asof": "2026-12-01T05:50:00Z", "label": "x"})), "move") is None


def test_a_day_move_needs_a_real_previous_close_and_a_fresh_quote():
    for q in (quote(120, prev=None), quote(120, prev=0), quote(120, prev=-5), quote(0, prev=100), quote(-3, prev=100), quote("120"), None,
              quote(120, asof="2026-11-23T05:50:00Z"),            # eight days old
              quote(120, asof="2026-12-05T05:50:00Z"),            # from the future
              quote(120, asof="not a date"), quote(120, asof="")):
        assert only(build(ctx(quote=q)), "move") is None, q
    assert only(build(ctx(quote=quote(120, asof="2026-11-24T06:00:00Z"))), "move") is not None      # exactly seven days old still counts


def test_within_one_percent_of_the_52_week_high_or_low():
    hi, lo = 200.0, 100.0
    assert only(build(ctx(quote=quote(198, 198, hi, lo))), "w52")["head"] == "Within 1% of its 52-week high of ₹ 200.00"
    assert only(build(ctx(quote=quote(198, 198, hi, lo))), "w52")["lines"] == ["Latest price ₹ 198.00; 52-week high ₹ 200.00; 1.0% below the high."]
    assert only(build(ctx(quote=quote(197.9, 197.9, hi, lo))), "w52") is None
    assert only(build(ctx(quote=quote(200, 200, hi, lo))), "w52")["head"] == "At or above its 52-week high of ₹ 200.00"
    assert only(build(ctx(quote=quote(203, 203, hi, lo))), "w52")["head"] == "At or above its 52-week high of ₹ 200.00"
    assert only(build(ctx(quote=quote(101, 101, hi, lo))), "w52")["head"] == "Within 1% of its 52-week low of ₹ 100.00"
    assert only(build(ctx(quote=quote(101, 101, hi, lo))), "w52")["lines"] == ["Latest price ₹ 101.00; 52-week low ₹ 100.00; 1.0% above the low."]
    assert only(build(ctx(quote=quote(101.1, 101.1, hi, lo))), "w52") is None
    assert only(build(ctx(quote=quote(100, 100, hi, lo))), "w52")["head"] == "At or below its 52-week low of ₹ 100.00"
    assert only(build(ctx(quote=quote(98, 98, hi, lo))), "w52")["head"] == "At or below its 52-week low of ₹ 100.00"
    assert only(build(ctx(quote=quote(150, 150, hi, lo))), "w52") is None


def test_the_52_week_rule_needs_a_sane_range_and_a_fresh_quote():
    for hi, lo in ((None, 100), (200, None), (100, 200), (200, 200), (200, 0), (200, -5), (101, 100), ("200", 100)):
        assert only(build(ctx(quote=quote(hi if isinstance(hi, (int, float)) else 100, 100, hi, lo))), "w52") is None, (hi, lo)
    assert only(build(ctx(quote=quote(199, 199, 200, 100, asof="2026-11-20T05:50:00Z"))), "w52") is None


def closes(n, last, step=1.0, base=100.0, end=20261130, dip=False):
    """n daily closes ending on `end` (consecutive calendar days are enough for the rule): rising by `step`, then `last`."""
    from datetime import date, timedelta
    e = date(end // 10000, end // 100 % 100, end % 100)
    d = [int((e - timedelta(days=n - 1 - i)).strftime("%Y%m%d")) for i in range(n)]
    px = [base + step * i for i in range(n - 1)] + [last]
    return {"d": d, "px": px}


def test_highest_and_lowest_close_in_the_stored_history():
    top = only(build(ctx(series=closes(150, 400.0))), "hist")
    assert top["side"] == "high" and top["head"] == "Latest close is the highest close in the stored price history"
    assert top["lines"][0].startswith("Latest close ₹ 400.00 on 30 Nov 2026, against every earlier stored close from ")
    assert top["src"]["text"].startswith("Stored price history · ") and top["src"]["text"].endswith(" to 30 Nov 2026")
    low = only(build(ctx(series=closes(150, 50.0))), "hist")
    assert low["side"] == "low" and low["head"] == "Latest close is the lowest close in the stored price history"
    assert only(build(ctx(series=closes(150, 120.0))), "hist") is None                      # inside the range
    assert only(build(ctx(series=closes(150, 100 + 148.0))), "hist") is None                 # a tie with the previous high is not a new high
    assert only(build(ctx(series=closes(150, 100 + 148.01))), "hist") is not None


def test_the_history_rule_needs_enough_clean_fresh_dated_closes():
    assert only(build(ctx(series=closes(119, 400.0))), "hist") is None
    assert only(build(ctx(series=closes(120, 400.0))), "hist") is not None
    assert only(build(ctx(series=closes(150, 400.0, end=20261122))), "hist") is None         # latest stored close is nine days old
    assert only(build(ctx(series=closes(150, 400.0, end=20261124))), "hist") is not None     # seven days old
    s = closes(150, 400.0); s["px"][40] = None
    assert only(build(ctx(series=s)), "hist") is None                                        # a gap in the closes: say nothing
    s = closes(150, 400.0); s["d"][60] = s["d"][59]
    assert only(build(ctx(series=s)), "hist") is None                                        # dates not strictly increasing
    s = closes(150, 400.0); s["d"][5] = 20261399
    assert only(build(ctx(series=s)), "hist") is None
    s = closes(150, 400.0); s["px"][-1] = "@NaN"
    assert only(build(ctx(series=s)), "hist") is None
    s = closes(150, 400.0); s["d"].pop()
    assert only(build(ctx(series=s)), "hist") is None                                        # lengths differ
    assert only(build(ctx(series={"d": [], "px": []})), "hist") is None and only(build(ctx(series=None)), "hist") is None


def test_an_older_stored_all_time_figure_blocks_a_false_high_or_low():
    # the series (weekly far back) no longer holds the old peak, but the stored all-time high does
    s = closes(150, 400.0); s["ath"] = 650.0; s["atl"] = 90.0
    assert only(build(ctx(series=s)), "hist") is None
    s["ath"] = 400.0                                       # the worker's all-time high includes the latest close
    assert only(build(ctx(series=s)), "hist")["side"] == "high"
    low = closes(150, 50.0); low["atl"] = 20.0
    assert only(build(ctx(series=low)), "hist") is None
    low["atl"] = 50.0
    assert only(build(ctx(series=low)), "hist")["side"] == "low"


def test_the_stored_extreme_says_it_once_instead_of_the_52_week_line_on_the_same_side():
    c = ctx(series=closes(150, 400.0), quote=quote(400, 400, 400, 200))
    assert ids(c) == ["hist"]
    # the other side of the range is left alone
    c = ctx(series=closes(150, 400.0), quote=quote(201, 201, 400, 200))
    assert ids(c) == ["hist", "w52"]


# ---------- volume and delivery ----------
def sessions(n=25, v=1000, p=40.0, last_v=2000, last_p=55.0, day=20261130):
    from datetime import date, timedelta
    e = date(day // 10000, day // 100 % 100, day % 100)
    rows = [{"day": int((e - timedelta(days=n - 1 - i)).strftime("%Y%m%d")), "v": v, "p": p} for i in range(n)]
    rows[-1] = {"day": day, "v": last_v, "p": last_p}
    return rows


def summary(rows):
    return run({"fn": "summary", "rows": rows})[0]


def test_volume_at_twice_the_average_of_the_previous_20_sessions_and_delivery_15_points_above():
    s = summary(sessions())
    assert s == {"day": 20261130, "v": 2000, "avgV": 1000, "p": 55.0, "avgP": 40.0}
    f = build(ctx(activity=s))
    assert [x["id"] for x in f] == ["vol", "deliv"]
    assert f[0]["head"] == "End-of-day volume 2.0 times the average of the previous 20 sessions"
    assert f[0]["short"].endswith("(30 Nov 2026)")
    assert f[0]["lines"] == ["Volume on 30 Nov 2026 was 2,000 shares against an average of 1,000 shares over the previous 20 sessions."]
    assert f[0]["src"]["text"] == "NSE end-of-day file · End of day · 30 Nov 2026"
    assert f[1]["head"] == "End-of-day delivery 15.0 percentage points higher than its average of the previous 20 sessions"
    assert f[1]["lines"] == ["Delivery on 30 Nov 2026 was 55.0% of traded shares against an average of 40.0% over the previous 20 sessions."]
    assert f[1]["src"]["text"] == "NSE end-of-day file · End of day · 30 Nov 2026"


def test_volume_and_delivery_thresholds_are_exact_and_work_with_decimals():
    assert ids(ctx(activity=summary(sessions(last_v=1999)))) == ["deliv"]
    assert ids(ctx(activity=summary(sessions(last_p=54.9)))) == ["vol"]
    assert ids(ctx(activity=summary(sessions(last_v=1999, last_p=54.99)))) == []
    # 62.51 against an average of 47.51 is 15 points, whatever the last binary digit says
    assert ids(ctx(activity=summary(sessions(p=47.51, last_p=62.51)))) == ["vol", "deliv"]
    # delivery falling and volume falling are not facts
    assert ids(ctx(activity=summary(sessions(last_v=100, last_p=10.0)))) == []


def test_the_average_is_the_previous_20_sessions_only_and_the_latest_one_is_not_in_it():
    rows = sessions(30, v=1000, last_v=2000)
    for r in rows[:9]:
        r["v"] = 10**9                                      # old sessions outside the 20-session window must not count
    assert summary(rows)["avgV"] == 1000
    rows = sessions(21, v=1000, last_v=2000)
    assert summary(rows)["avgV"] == 1000
    assert summary(sessions(20)) is None and summary([]) is None and summary(None) is None   # fewer than 21 sessions: no average


def test_one_missing_or_bad_session_figure_means_no_average_rather_than_a_guess():
    rows = sessions(); rows[10]["v"] = None
    s = summary(rows)
    assert s["avgV"] is None and s["avgP"] == 40.0
    assert ids(ctx(activity=s)) == ["deliv"]
    rows = sessions(); rows[10]["p"] = "40"
    assert summary(rows)["avgP"] is None
    rows = sessions(); rows[-1]["v"] = None
    assert ids(ctx(activity=summary(rows))) == ["deliv"]
    zero = summary(sessions(v=0, last_v=500))
    assert ids(ctx(activity=zero)) == ["deliv"]             # an average of zero is not a base for "times"


def test_a_session_that_is_not_recent_is_not_what_changed():
    assert ids(ctx(activity=summary(sessions(day=20261124)))) == ["vol", "deliv"]       # exactly seven days back
    assert ids(ctx(activity=summary(sessions(day=20261123)))) == []
    assert ids(ctx(activity=summary(sessions(day=20261205)))) == []                     # a future date
    bad = sessions(); bad[-1]["day"] = 20261301
    assert summary(bad) is None


def test_the_optional_database_view_gives_the_same_facts():
    row = {"ticker": "DEMOFORGE", "session_on": "2026-11-30", "volume": 2000, "avg_volume_20": "1000.0", "delivery_pct": "55.00", "avg_delivery_20": 40}
    s = run({"fn": "view", "row": row})[0]
    assert s == {"day": 20261130, "v": 2000, "avgV": 1000, "p": 55, "avgP": 40}
    assert ids(ctx(activity=s)) == ["vol", "deliv"]
    for bad in ({**row, "session_on": "soon"}, {**row, "session_on": None}, {**row, "session_on": "2026-13-45"}, None, "x", []):
        assert run({"fn": "view", "row": bad})[0] is None, bad
    s = run({"fn": "view", "row": {**row, "avg_volume_20": None, "delivery_pct": 140, "avg_delivery_20": -3}})[0]
    assert s["avgV"] is None and s["p"] is None and s["avgP"] is None
    s = run({"fn": "view", "row": {**row, "volume": "", "avg_volume_20": "abc", "delivery_pct": [1]}})[0]
    assert s["v"] is None and s["avgV"] is None and s["p"] is None


# ---------- block deals ----------
def deal(day, side, qty, val):
    return {"day": day, "side": side, "qty": qty, "val": val}


def test_block_deals_in_the_last_seven_days_are_totalled_by_side():
    rows = [deal("2026-11-30", "BUY", 1_250_000, 158.1875), deal("2026-11-30", "SELL", 1_250_000, 158.1875), deal("2026-11-27", "BUY", 400_000, 49.6),
            deal("2026-11-24", "SELL", 75_000, 9.0769), deal("2026-11-23", "BUY", 999, 1.0)]          # the last one is outside the window
    f = only(build(ctx(blocks=rows)), "blocks")
    assert f["head"] == "Block deals in the last 7 days · latest 30 Nov 2026"
    assert f["lines"] == ["Buy side: 2 deals · 16,50,000 shares · ₹ 207.79 Cr", "Sell side: 2 deals · 13,25,000 shares · ₹ 167.26 Cr"]
    assert "one trade can be listed" in f["note"] and f["src"]["text"] == "NSE block deals file"


def test_block_deal_edges_a_missing_price_an_invalid_row_a_wider_window_and_no_deals():
    rows = [deal("2026-11-30", "BUY", 20_000, None), deal("2026-11-30", "BUY", 10_000, 1.2), deal("2026-11-29", "SELL", 5, None),
            deal("2026-11-30", "HOLD", 100, 1.0), deal("2026-11-30", "BUY", 0, 1.0), deal("2026-11-30", "BUY", -5, 1.0), deal("2026-11-30", "BUY", "7", 1.0),
            deal("bad", "BUY", 100, 1.0), deal("2026-11-30", "SELL", 100, -2.0), None, "x", 5]
    f = only(build(ctx(blocks=rows)), "blocks")
    assert f["lines"] == ["Buy side: 2 deals · 30,000 shares · ₹ 1.20 Cr · 1 without a price", "Sell side: 2 deals · 105 shares · ₹ 0.00 Cr · 1 without a price"] or \
        f["lines"][1].startswith("Sell side: 2 deals · 105 shares")
    only_blank = only(build(ctx(blocks=[deal("2026-11-30", "SELL", 5, None)])), "blocks")
    assert only_blank["lines"] == ["Sell side: 1 deal · 5 shares · value not given"]
    small = only(build(ctx(blocks=[deal("2026-11-30", "BUY", 10, 0.0012)])), "blocks")
    assert small["lines"] == ["Buy side: 1 deal · 10 shares · ₹ 0.0012 Cr"]
    assert only(build(ctx(blocks=[])), "blocks") is None and only(build(ctx(blocks=None)), "blocks") is None and only(build(ctx(blocks={})), "blocks") is None
    old = [deal("2026-11-10", "BUY", 100, 1.0)]
    assert only(build(ctx(blocks=old)), "blocks") is None
    assert only(build(ctx(blocks=old, blockDays=30)), "blocks")["head"] == "Block deals in the last 30 days · latest 10 Nov 2026"
    assert only(build(ctx(blocks=old, blockDays=0)), "blocks") is None                         # an unusable setting falls back to seven days
    assert only(build(ctx(blocks=[deal("2026-11-24", "BUY", 5, 1.0)])), "blocks") is not None   # the seventh day back, in Indian time, counts
    assert only(build(ctx(blocks=[deal("2026-11-23", "BUY", 5, 1.0)])), "blocks") is None


# ---------- results filings ----------
def filing(hours_ago, title="Demo Forge: unaudited financial results for the quarter ended 30 Sep 2026", nse=True, href="https://nsearchives.nseindia.in/corporate/demo.pdf"):
    iso = datetime.fromtimestamp((NOW - hours_ago * 3600_000) / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"iso": iso, "title": title, "href": href, "nse": nse}


def test_a_results_filing_in_the_last_seven_days_is_newly_reported():
    f = only(build(ctx(filings=[filing(30)])), "resnew")
    assert f["badge"] == "Newly reported" and f["head"] == "Results filing dated 30 Nov 2026"
    assert f["short"] == "Newly reported: results filing dated 30 Nov 2026"
    assert f["lines"] == ["Demo Forge: unaudited financial results for the quarter ended 30 Sep 2026"]
    assert f["src"] == {"text": "NSE filing · 30 Nov 2026", "href": "https://nsearchives.nseindia.in/corporate/demo.pdf"}
    assert only(build(ctx(filings=[filing(24 * 7)])), "resnew") is not None               # exactly seven days
    assert only(build(ctx(filings=[filing(24 * 7 + 1)])), "resnew") is None
    assert only(build(ctx(filings=[filing(-30)])), "resnew") is None                       # dated in the future
    assert only(build(ctx(filings=[])), "resnew") is None and only(build(ctx(filings=None)), "resnew") is None


def test_the_newest_results_filing_is_named_and_the_count_is_stated():
    many = [filing(100, "Older results filing"), filing(5, "Newest results filing", nse=False), filing(60, "Middle results filing")]
    f = only(build(ctx(filings=many)), "resnew")
    assert f["lines"] == ["Newest results filing", "3 results filings in the last 7 days"] and f["src"]["text"].startswith("BSE filing")
    odd = only(build(ctx(filings=[{**filing(5), "nse": None}])), "resnew")
    assert odd["src"]["text"].startswith("Exchange filing")


def test_filing_text_is_plain_and_bounded_whatever_it_holds():
    nasty = '<img src=x onerror="window.__pwned=1">  Results\n\n for the   quarter ' + "x" * 400
    f = only(build(ctx(filings=[filing(5, nasty)])), "resnew")
    assert len(f["lines"][0]) <= 160 and "\n" not in f["lines"][0] and "  " not in f["lines"][0]
    assert f["lines"][0].startswith('<img src=x onerror="window.__pwned=1"> Results for the quarter')   # text only: the page draws it with textContent
    for bad in (None, 5, "x", [], {"iso": 5}, {"iso": "nope", "title": "t"}, {"iso": filing(5)["iso"], "title": None}):
        got = build(ctx(filings=[bad]))
        assert all(g["id"] != "resnew" or g["lines"][0] == "Results filing" for g in got)


# ---------- the list ----------
FULL = ctx(
    filings=[filing(5)], fin=fin(INDUSTRIAL), quote=quote(318.75, 300, 320, 200), series=closes(150, 400.0),
    activity=summary(sessions()), blocks=[deal("2026-11-30", "BUY", 100, 1.0)], blockDays=7)


def test_facts_come_in_a_fixed_order_and_the_page_shows_at_most_three_or_two():
    assert ids(FULL) == ["resnew", "results", "move", "hist", "vol", "deliv", "blocks"]     # the 52-week line on the same side is folded into the history one
    assert [f["id"] for f in run({"fn": "pick", "ctx": FULL, "opts": None, "n": 3})[0]] == ["resnew", "results", "move"]
    assert [f["id"] for f in run({"fn": "pick", "ctx": FULL, "opts": None, "n": 2})[0]] == ["resnew", "results"]
    assert run({"fn": "k"})[0]["COMPANY_MAX"] == 3 and run({"fn": "k"})[0]["CARD_MAX"] == 2
    no_hist = {**FULL, "series": None}
    assert ids(no_hist) == ["resnew", "results", "move", "w52", "vol", "deliv", "blocks"]


def test_a_skip_list_leaves_facts_out_so_the_overview_card_can_keep_its_own_cues():
    assert ids(FULL, skip=["blocks", "results", "hist"]) == ["resnew", "move", "vol", "deliv"]
    assert ids(FULL, skip=[]) == ids(FULL) and ids(FULL, skip="nope") == ids(FULL)


def test_nothing_in_means_nothing_out_and_hostile_input_never_breaks_the_engine():
    assert build(ctx()) == [] and build({}) == [] and build(None) == [] and build("x") == [] and build([]) == []
    assert build({"now": "x", "quote": quote(120)}) == [] and build({"now": "@NaN", "quote": quote(120)}) == []
    hostile = ctx(quote=[], series="x", fin=5, activity=[], blocks="y", filings={"a": 1})
    assert build(hostile) == []
    hostile = ctx(quote={"ltp": {"a": 1}, "prev": [], "hi": "@Infinity", "lo": "@NaN", "asof": 5, "label": 7}, activity={"day": "x", "v": "@Infinity"},
                  fin={"state": "ok", "p": "not a list", "rows": 7}, series={"d": "x", "px": 5})
    assert isinstance(build(hostile), list)
    assert [f["id"] for f in build(ctx(quote=quote(120, label="x" * 500)))] == ["move"]
    assert len(build(ctx(quote=quote(120, label="x" * 500)))[0]["src"]["text"]) < 80


# ---------- wording ----------
BANNED = re.compile(r"\b(recommend\w*|advice|advis\w*|target\w*|strong\w*|weak\w*|beat|beats|miss|missed|record|outperform\w*|underperform\w*|bullish|bearish|upgrade\w*|downgrade\w*|"
                    r"surge\w*|plunge\w*|plummet\w*|soar\w*|crash\w*|rally|rallies|buy now|sell now|should|must|expect\w*|likely|momentum|breakout|lakh\w*|thousand\w*|"
                    r"good|bad|great|poor|healthy|worrying|concern\w*)\b", re.I)


def test_every_fact_is_plain_neutral_wording_with_no_advice_and_no_verdict():
    facts = build(FULL) + build({**FULL, "quote": quote(95, 100, 200, 94), "series": closes(150, 50.0), "fin": fin({"Sales": [0] * 8, "Net Profit": [0] * 7 + [-3]})})
    facts += build(ctx(fin=fin({"Revenue": [5] * 8, "Net Profit": [4] * 8, "Financing Margin %": [30] * 8}), quote=quote(201, 201, 400, 200)))
    facts += build(ctx(fin={"state": "unsupported"}))
    text = text_of(facts)
    assert text and not BANNED.search(text), BANNED.search(text)
    # the direction words used are the neutral ones
    assert "higher" in text and "lower" in text
    # "Buy side" and "Sell side" are the exchange's own column names for a block deal, never a call to act
    plain = text.replace("Buy side", "").replace("Sell side", "").replace("Buy and sell sides", "")
    assert not re.search(r"\b(buy|sell)\b", plain, re.I), re.search(r"\b(buy|sell)\b", plain, re.I)


def test_the_engine_file_itself_has_no_markup_no_outside_address_and_no_unit_words_we_do_not_show():
    code = FACTS.read_text(encoding="utf-8")
    assert "</script" not in code.lower() and "<!--" not in code
    assert not re.search(r"https?://", code) and "innerHTML" not in code and "eval(" not in code and "Function(" not in code and "localStorage" not in code and "fetch(" not in code
    assert "lakh" not in code.lower() and "thousand" not in code.lower()


# ---------- the card figures: a hero metric with a direction, and one context line ----------
def hero(f):
    return f["hero"]["v"], f["hero"]["k"], f["hero"]["tone"]


def test_the_results_card_leads_with_year_on_year_sales_then_profit_then_the_quarter_on_quarter_figures():
    f = results(INDUSTRIAL)
    assert hero(f) == ("+14.2%", "YoY Sales", "up")
    assert f["ctx"] == "Quarter ended Sep 2026 · Sales ₹ 402 Cr · Net profit ₹ 43.90 Cr · OPM 17.7%"
    fall = results({"Sales": [0, 0, 0, 200, 0, 0, 200, 190], "Net Profit": [0, 0, 0, 10, 0, 0, 10, 10], "OPM %": [0, 0, 0, 9, 0, 0, 8, 8]})
    assert hero(fall) == ("−5.0%", "YoY Sales", "down")
    flat = results({"Sales": [0, 0, 0, 200, 0, 0, 200, 200], "Net Profit": [0, 0, 0, 10, 0, 0, 10, 10]})
    assert hero(flat) == ("0.0%", "YoY Sales", "flat"), "a change that rounds to nothing points nowhere"
    # sales year on year is not meaningful (zero base): the next meaningful comparison leads
    nm_sales = results({"Sales": [0, 0, 0, 0, 0, 0, 380, 400], "Net Profit": [0, 0, 0, 20, 0, 0, 21, 22]})
    assert hero(nm_sales) == ("+10.0%", "YoY Net profit", "up")
    # a bank with four quarters has no year-on-year column: quarter on quarter leads, never a made-up year-on-year
    q = QS[-4:]
    bank = results({"Revenue": [1210, 1260, 1305, 1342], "Financing Profit": [410, 433, 450, 462], "Financing Margin %": [34, 34, 34, 34], "Net Profit": [122, 131, 140, 148]}, q)
    assert hero(bank) == ("+2.8%", "QoQ Revenue", "up")
    # nothing to compare with at all: the latest amount itself, pointing nowhere
    alone = results({"Sales": [100, 120, 150], "Net Profit": [10, 12, 15]}, ["Dec 2025", "Mar 2026", "Sep 2026"])
    assert hero(alone) == ("₹ 150 Cr", "Sales, quarter ended Sep 2026", "flat")
    both_nm = results({"Sales": [0] * 7 + [402], "Net Profit": [0] * 7 + [-5]})
    assert hero(both_nm) == ("₹ 402 Cr", "Sales, quarter ended Sep 2026", "flat")
    assert hero(results({"Sales": [1] * 8, "Premium": [2] * 8})) == ("—", "Results", "flat") and results({"Sales": [1] * 8, "Premium": [2] * 8})["ctx"] == "Results layout not supported yet"


def test_a_day_move_card_leads_with_the_signed_move_and_a_52_week_card_with_the_distance_or_the_price():
    up, down = only(build(ctx(quote=quote(105))), "move"), only(build(ctx(quote=quote(95))), "move")
    assert hero(up) == ("+5.0%", "Day move", "up") and hero(down) == ("−5.0%", "Day move", "down")
    assert up["ctx"] == "Latest price ₹ 105.00 against a previous close of ₹ 100.00."
    near_hi = only(build(ctx(quote=quote(198, 198, 200.0, 100.0))), "w52")
    assert hero(near_hi) == ("1.0%", "off its 52W high", "flat") and near_hi["ctx"] == "Latest price ₹ 198.00; 52-week high ₹ 200.00; 1.0% below the high."
    near_lo = only(build(ctx(quote=quote(101, 101, 200.0, 100.0))), "w52")
    assert hero(near_lo) == ("1.0%", "above its 52W low", "flat")
    at_hi = only(build(ctx(quote=quote(200, 200, 200.0, 100.0))), "w52")
    assert hero(at_hi) == ("₹ 200.00", "at or above its 52W high", "flat")
    at_lo = only(build(ctx(quote=quote(99, 99, 200.0, 100.0))), "w52")
    assert hero(at_lo) == ("₹ 99.00", "at or below its 52W low", "flat")
    top = only(build(ctx(series=closes(150, 400.0))), "hist")
    assert hero(top) == ("₹ 400.00", "highest stored close", "flat") and top["ctx"] == top["lines"][0]
    low = only(build(ctx(series=closes(150, 50.0))), "hist")
    assert hero(low) == ("₹ 50.00", "lowest stored close", "flat")


def test_volume_and_delivery_cards_lead_with_the_multiple_and_the_points_above_the_average():
    f = build(ctx(activity=summary(sessions())))
    assert hero(f[0]) == ("2.0x", "20D volume", "up") and hero(f[1]) == ("+15.0 pp", "delivery vs 20D avg", "up")
    assert f[0]["ctx"] == f[0]["lines"][0] and f[1]["ctx"] == f[1]["lines"][0]
    assert hero(only(build(ctx(activity=summary(sessions(last_v=2840)))), "vol"))[0] == "2.8x"


def test_a_block_deal_card_leads_with_one_sides_own_total_never_the_two_added():
    rows = [deal("2026-11-30", "BUY", 1_250_000, 158.1875), deal("2026-11-30", "SELL", 1_250_000, 158.1875), deal("2026-11-27", "BUY", 400_000, 49.6),
            deal("2026-11-24", "SELL", 75_000, 9.0769)]
    f = only(build(ctx(blocks=rows)), "blocks")
    assert hero(f) == ("₹ 207.79 Cr", "Buy side block deals", "flat"), "the larger side's own total (158.19 + 49.60), not 375"
    assert f["ctx"] == "Last 7 days, latest 30 Nov 2026 · Buy side 2 deals, Sell side 2 deals"
    sell_bigger = only(build(ctx(blocks=[deal("2026-11-30", "BUY", 10, 1.0), deal("2026-11-30", "SELL", 10, 5.0)])), "blocks")
    assert hero(sell_bigger) == ("₹ 5.00 Cr", "Sell side block deals", "flat")
    no_value = only(build(ctx(blocks=[deal("2026-11-30", "BUY", 20_000, None)])), "blocks")
    assert hero(no_value) == ("1", "block deal, value not given", "flat") and no_value["ctx"] == "Last 7 days, latest 30 Nov 2026 · Buy side 1 deal"
    one_side = only(build(ctx(blocks=[deal("2026-11-30", "SELL", 5, 0.5), deal("2026-11-29", "SELL", 5, 0.5)])), "blocks")
    assert one_side["ctx"] == "Last 7 days, latest 30 Nov 2026 · Sell side 2 deals" and hero(one_side) == ("₹ 1.00 Cr", "Sell side block deals", "flat")


def test_a_new_results_filing_card_leads_with_its_date_and_says_the_filing_title():
    f = only(build(ctx(filings=[filing(30)])), "resnew")
    assert hero(f) == ("30 Nov 2026", "Results filing", "flat") and f["ctx"] == "Demo Forge: unaudited financial results for the quarter ended 30 Sep 2026"


def test_every_fact_has_a_hero_a_tone_and_a_context_line_and_only_a_move_or_a_change_in_results_points_anywhere():
    facts = build(FULL)
    assert [f["id"] for f in facts] == ["resnew", "results", "move", "hist", "vol", "deliv", "blocks"]
    for f in facts:
        assert set(f["hero"]) == {"v", "k", "tone"} and f["hero"]["tone"] in ("up", "down", "flat") and f["hero"]["v"] and f["hero"]["k"] and f["ctx"], f["id"]
    assert {f["id"] for f in facts if f["hero"]["tone"] != "flat"} == {"results", "move", "vol", "deliv"}
    assert all(f["hero"]["tone"] == "flat" for f in facts if f["id"] in ("resnew", "hist", "w52", "blocks"))
