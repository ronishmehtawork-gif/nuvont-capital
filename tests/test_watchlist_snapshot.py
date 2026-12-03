"""Executive Snapshot, the full-width chart's neighbours and the AI Market Brief cards.

Part one runs the new figure rules in Node on the very file the page carries (radar/watchlist_facts.js): the 20/50/200-day averages, the
trailing-twelve-month sums, the distance from the 52-week high, the 20-session average volume and the delivery comparison, including
a recent listing with too little history and hostile input. Part two opens the page in a real Chrome at 1440 and 390 wide and checks what
the person sees: the two panes, the 2x2 cards, the card grid of the brief, the closed Sources drawer, neutral wording and the policy hash.

Every company and figure is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in India; amounts are in rupees crore and
prices in rupees. Set WL_SHOTS to a folder to keep the screenshots."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

import wl_backend as wb
from radar import watchlist_site as ws
from test_watchlist_company import box, lands_under_the_chips, no_overflow, scroll_to, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    built, chrome, csp_of, indian, open_company, open_page, origin, script_of, wait_until)

FACTS = Path(ws.FACTS)
NODE = shutil.which("node") or "/opt/node22/bin/node"
BANNED = re.compile(r"\b(recommend\w*|advice|advis\w*|target\w*|strong\w*|weak\w*|beat|beats|miss|missed|record|outperform\w*|underperform\w*|bullish|bearish|upgrade\w*|downgrade\w*|"
                    r"surge\w*|plunge\w*|plummet\w*|soar\w*|crash\w*|rally|rallies|buy now|sell now|should|must|expect\w*|likely|momentum|breakout|lakh\w*|thousand\w*|"
                    r"good|bad|great|poor|healthy|worrying|concern\w*|fairly priced|overvalued|undervalued|cheap|expensive|score)\b", re.I)

RUNNER = r"""
const F = require(process.argv[1]);
const jobs = JSON.parse(process.argv[2], (k, v) => v === "@NaN" ? NaN : v === "@Infinity" ? Infinity : v === "@-Infinity" ? -Infinity : v);
console.log(JSON.stringify(jobs.map(j => F[j.fn](...(j.args || []))), (k, v) => typeof v === "number" && !Number.isFinite(v) ? "@" + String(v) : v));
"""
needs_node = pytest.mark.skipif(not (shutil.which("node") or Path("/opt/node22/bin/node").exists()), reason="node is not installed")


def call(fn, *args):
    out = subprocess.run([NODE, "-e", RUNNER, str(FACTS), json.dumps([{"fn": fn, "args": list(args)}])], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)[0]


def ymd(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


def weekdays(n: int, end: date = date(2026, 11, 30)) -> list[int]:
    """The last n weekdays up to `end`, oldest first, as yyyymmdd (the longest gap between two is the 3 days of a weekend)."""
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(ymd(d))
        d -= timedelta(days=1)
    return out[::-1]


def ramp(n: int) -> list[float]:
    return [round(100 + i * 0.37 + (i % 7) * 0.11, 2) for i in range(n)]


def series(n: int):
    return {"d": weekdays(n), "px": ramp(n)}


def mean(xs):
    return sum(xs) / len(xs)


def vals(r):
    return [it["value"] for it in r["items"]]


# ============================================================================================ 20 / 50 / 200 day averages ===

@needs_node
def test_each_average_is_the_plain_mean_of_the_last_n_daily_closes():
    s = series(260)
    r = call("dma", s)
    assert [it["n"] for it in r["items"]] == [20, 50, 200]
    for it in r["items"]:
        assert it["value"] == pytest.approx(mean(s["px"][-it["n"]:]), abs=1e-9), it["n"]
        assert it["closes"] == it["n"]
    assert r["run"] == 260 and r["asof"] == s["d"][-1], "the run is the unbroken daily stretch and the average is as of its last day"


@needs_node
def test_a_short_history_gives_the_averages_it_can_and_a_dash_for_the_rest():
    for n, want in ((19, [None, None, None]), (20, [True, None, None]), (49, [True, None, None]), (50, [True, True, None]), (199, [True, True, None]), (200, [True, True, True])):
        r = call("dma", series(n))
        assert [v is not None for v in vals(r)] == [w is True for w in want], n
        assert [it["closes"] for it in r["items"]] == [min(n, k) for k in (20, 50, 200)], "it says how many closes there were"
    r = call("dma", series(30))
    assert r["items"][0]["value"] == pytest.approx(mean(series(30)["px"][-20:]), abs=1e-9)


@needs_node
def test_a_recent_listing_has_no_averages_at_all_rather_than_one_over_a_few_days():
    for n in (0, 1, 5, 12):
        r = call("dma", series(n))
        assert vals(r) == [None, None, None] and r["run"] == n
    assert vals(call("dma", None)) == [None, None, None]


@needs_node
def test_weekly_closes_are_never_averaged_in_so_a_window_cannot_reach_into_the_weekly_past():
    fridays = [ymd(date(2026, 1, 2) + timedelta(days=7 * i)) for i in range(36)]          # weekly closes up to 4 Sep 2026
    daily = weekdays(40, date(2026, 11, 30))                                             # then 40 daily closes from 5 Oct 2026
    s = {"d": fridays + daily, "px": ramp(76)}
    r = call("dma", s)
    assert r["run"] == 40, "only the daily stretch at the end counts"
    assert r["items"][0]["value"] == pytest.approx(mean(s["px"][-20:]), abs=1e-9)
    assert r["items"][1]["value"] is None and r["items"][2]["value"] is None, "76 points are stored, but only 40 are daily"
    # weekly points that run right up to the end give nothing
    assert vals(call("dma", {"d": fridays, "px": ramp(40)})) == [None, None, None]


@needs_node
def test_a_gap_of_more_than_five_days_ends_the_daily_run_but_a_holiday_week_does_not():
    d = weekdays(60)
    px = ramp(60)
    assert call("dma", {"d": d, "px": px})["run"] == 60
    friday, wednesday = date(2026, 10, 2), date(2026, 10, 7)
    ok = [ymd(friday - timedelta(days=i)) for i in range(40, 0, -1) if (friday - timedelta(days=i)).weekday() < 5] + [ymd(friday), ymd(wednesday)]
    assert call("dma", {"d": ok, "px": ramp(len(ok))})["run"] == len(ok), "a 5-day gap (holidays on Monday and Tuesday) is still daily"
    broken = ok[:-1] + [ymd(friday + timedelta(days=6))]                                 # Saturday-to-Friday style gap of 6
    r = call("dma", {"d": broken, "px": ramp(len(broken))})
    assert r["run"] == 1, "a gap of six days ends the run"


@needs_node
def test_bad_closes_dates_or_shapes_never_throw_and_never_give_a_made_up_average():
    good = series(60)

    def with_tail(bad):
        s = {"d": list(good["d"]), "px": list(good["px"])}
        s["px"][-1] = bad
        return s
    for bad in (None, "x", 0, -5, "@NaN", "@Infinity", [], {}, True):
        r = call("dma", with_tail(bad))
        assert r["run"] == 0 and vals(r) == [None, None, None], repr(bad)
    d_bad = {"d": list(good["d"]), "px": list(good["px"])}
    d_bad["d"][-1] = 20261345
    assert call("dma", d_bad)["run"] == 0
    dup = {"d": good["d"][:-1] + [good["d"][-2]], "px": good["px"]}
    assert call("dma", dup)["run"] == 1, "a repeated or backwards day ends the run"
    for s in ({}, {"d": "x", "px": 5}, {"d": [1, 2], "px": [1]}, {"d": [], "px": []}, [], "text", 7, {"d": None, "px": None}):
        r = call("dma", s)
        assert vals(r) == [None, None, None] and r["run"] == 0, s
    huge = {"d": weekdays(210), "px": [1e300] * 210}
    assert all(v is None or isinstance(v, (int, float)) for v in vals(call("dma", huge)))


# ================================================================================================ latest results (TTM) ===

QS = ["Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
FORGE = {"Sales": [310, 325, 340.5, 352, 366, 371.25, 389, 402], "Net Profit": [26.25, 27.4, 31.9, 32.9, 37.9, 35.6, 40.3, 43.9],
         "OPM %": [15.5, 15.7, 16.3, 16.5, 17.2, 16.5, 17.2, 17.7], "EPS in Rs": [5.1, 5.3, 6.2, 6.4, 7.4, 6.9, 7.8, -0.5]}


def fin(rows, p=QS, state="ok"):
    return {"state": state, "asof": "2026-11-30T10:00:00Z", "p": p, "rows": rows}


@needs_node
def test_four_consecutive_quarters_are_summed_and_each_figure_says_which_quarters():
    r = call("latestResults", fin(FORGE))
    assert r["state"] == "ok" and r["period"] == "Sep 2026" and r["topKey"] == "Sales"
    assert r["top"] == {"value": pytest.approx(366 + 371.25 + 389 + 402), "basis": "ttm", "period": "Sep 2026"}
    assert r["np"]["value"] == pytest.approx(37.9 + 35.6 + 40.3 + 43.9) and r["np"]["basis"] == "ttm"
    assert r["eps"]["value"] == pytest.approx(7.4 + 6.9 + 7.8 - 0.5) and r["eps"]["basis"] == "ttm"
    assert r["marginKey"] == "OPM %" and r["margin"] == {"value": 17.7, "basis": "quarter", "period": "Sep 2026"}, "a margin is the latest quarter's, never a sum"


@needs_node
def test_a_broken_run_of_quarters_or_a_missing_value_falls_back_to_the_latest_quarter_alone():
    gap = QS[:-3] + ["Mar 2026", "Jun 2026", "Dec 2026"]                                    # Sep 2026 is missing from the labels
    r = call("latestResults", fin(FORGE, gap))
    assert r["top"]["basis"] == "quarter" and r["top"]["value"] == 402 and r["top"]["period"] == "Dec 2026"
    holes = {**FORGE, "Sales": [310, 325, 340.5, 352, 366, None, 389, 402]}
    r = call("latestResults", fin(holes))
    assert r["top"] == {"value": 402, "basis": "quarter", "period": "Sep 2026"} and r["np"]["basis"] == "ttm", "each figure decides for itself"
    short = call("latestResults", fin({"Sales": [389, 402], "Net Profit": [40.3, 43.9]}, ["Jun 2026", "Sep 2026"]))
    assert short["top"]["basis"] == "quarter" and short["eps"] is None and short["margin"] is None and short["marginKey"] == ""
    last_blank = call("latestResults", fin({**FORGE, "Net Profit": FORGE["Net Profit"][:-1] + [None]}))
    assert last_blank["np"] is None, "no stored latest quarter means no figure, not an older one"


@needs_node
def test_a_bank_reports_revenue_and_financing_margin_and_a_negative_profit_is_kept_with_its_sign():
    bank = {"Revenue": [1210, 1260, 1305, 1342], "Financing Margin %": [34, 34, 34, 34], "Net Profit": [122, 131, -140, 148]}
    r = call("latestResults", fin(bank, QS[-4:]))
    assert r["topKey"] == "Revenue" and r["top"]["value"] == pytest.approx(5117) and r["marginKey"] == "Financing Margin %" and r["margin"]["value"] == 34
    assert r["np"]["value"] == pytest.approx(122 + 131 - 140 + 148)
    neg = call("latestResults", fin({"Sales": [10, 10, 10, 10], "Net Profit": [-1, -2, -3, -4]}, QS[-4:]))
    assert neg["np"]["value"] == -10


@needs_node
def test_no_usable_results_gives_none_and_hostile_tables_never_throw():
    for bad in (None, {}, [], "x", fin(FORGE, state="unsupported"), fin(FORGE, state="none"), fin(FORGE, p=[]), fin(FORGE, p="Sep 2026"), fin("rows"), fin(None), fin(FORGE, p=["", "", "", "", "", "", "", ""])):
        r = call("latestResults", bad)
        assert r["state"] in ("none", "ok"), bad
        if r["state"] == "ok":
            assert r["top"] is None or r["top"]["basis"] == "quarter"
    weird = call("latestResults", fin({"Sales": ["a", None, {}, [], "@NaN", "@Infinity", 1, 2], "Net Profit": "text", "OPM %": [1] * 3, "EPS in Rs": None}))
    assert weird["state"] == "ok" and weird["np"] is None and weird["eps"] is None and weird["margin"] is None


# ============================================================================== from the high, volume and delivery ===

@needs_node
def test_the_distance_below_the_52_week_high_is_worked_from_the_stored_high_and_price():
    r = call("fromHigh", 1300, 800, 1170)
    assert r["at"] is False and r["pct"] == pytest.approx(10.0)
    assert call("fromHigh", 1300, 800, 1300) == {"pct": 0, "at": True}
    assert call("fromHigh", 1300, 800, 1350) == {"pct": 0, "at": True}, "at or above the stored high"
    for bad in ((None, 800, 1000), (1300, None, 1000), (1300, 800, None), (0, 800, 1000), (700, 800, 750), (1300, 800, -1), ("1300", 800, 1000), ("@NaN", 800, 1000)):
        assert call("fromHigh", *bad) is None, bad


def sessions(n, vol=1000, p=40.0):
    days = weekdays(n)
    return [{"day": d, "v": vol + i, "p": p + (i % 5)} for i, d in enumerate(days)]


@needs_node
def test_average_volume_is_the_mean_of_the_latest_20_sessions_and_needs_all_20():
    rows = sessions(30)
    r = call("avgVolume", rows)
    assert r["value"] == pytest.approx(mean([x["v"] for x in rows[-20:]])) and r["sessions"] == 20 and r["through"] == rows[-1]["day"]
    assert call("avgVolume", sessions(19)) is None
    holes = sessions(25)
    holes[-3]["v"] = None
    assert call("avgVolume", holes) is None, "a missing volume among the 20 means no average"
    for bad in (None, [], "x", {}, 5, [None] * 25):
        assert call("avgVolume", bad) is None, bad


@needs_node
def test_delivery_compares_the_latest_session_with_the_mean_of_the_20_before_it():
    rows = sessions(30)
    r = call("delivery", rows)
    assert r["day"] == rows[-1]["day"] and r["p"] == rows[-1]["p"] and r["sessions"] == 20
    assert r["avgP"] == pytest.approx(mean([x["p"] for x in rows[-21:-1]]))
    assert call("delivery", sessions(20))["avgP"] is None, "20 sessions is the latest and only 19 before it"
    gap = sessions(30)
    gap[-5]["p"] = None
    assert call("delivery", gap)["avgP"] is None
    bad_p = sessions(30)
    bad_p[-1]["p"] = 140
    assert call("delivery", bad_p)["p"] is None, "a percentage above 100 is not shown"
    for bad in (None, [], "x", {}, [None], [{"day": "x"}]):
        assert call("delivery", bad) is None, bad


@needs_node
def test_the_engine_still_carries_no_markup_outside_address_or_unit_words_after_the_new_rules():
    code = FACTS.read_text(encoding="utf-8")
    assert "</script" not in code.lower() and not re.search(r"https?://", code) and "innerHTML" not in code and "eval(" not in code
    assert "lakh" not in code.lower() and "thousand" not in code.lower()


# ========================================================================================================== the page ===

def snap(page):
    """The grid's cells as {label: (value, note)}."""
    return page.locator(".xs-grid > div").evaluate_all(
        "ds => Object.fromEntries(ds.map(d => [d.querySelector('dt').textContent, [d.querySelector('dd').childNodes[0].textContent.trim(), (d.querySelector('.xs-sub') || {}).textContent || '']]))")


def rs(v):
    return f"₹ {v:,.2f}"


def test_laptop_the_grid_holds_the_stored_figures_with_the_basis_of_each_in_a_small_line(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    g = snap(page)
    assert list(g) == ["Market cap", "P/E", "ROE", "ROCE", "Sales", "Net profit", "OPM %", "EPS", "20-day avg volume", "52W low", "52W high", "From 52W high", "20 DMA", "50 DMA", "200 DMA", "Book value", "Dividend yield", "Face value"]
    assert g["Market cap"][0] == "₹ 18,421 Cr" and g["P/E"][0] == "31.4" and g["ROE"][0] == "17.2%" and g["ROCE"][0] == "22.8%"
    assert g["Sales"] == ["₹ 1,528 Cr", "TTM to Sep 2026"] and g["Net profit"] == ["₹ 158 Cr", "TTM to Sep 2026"]
    assert g["OPM %"] == ["17.7%", "Quarter ended Sep 2026"] and g["EPS"] == ["₹ 21.60", "TTM to Sep 2026"]
    st = be.stocks["DEMOFORGE"]
    assert g["52W low"][0] == rs(float(st["w52_low"])) and g["52W high"][0] == rs(float(st["w52_high"]))
    below = (float(st["w52_high"]) - float(st["ltp"])) / float(st["w52_high"]) * 100
    assert g["From 52W high"][0] == f"{below:.1f}% below high"
    v = be.activity["DEMOFORGE"]["sessions"]["v"][-20:]
    assert g["20-day avg volume"] == [indian(sum(v) / 20), "Shares · 20 sessions to 30 Nov 2026"]
    assert "Fundamentals as of 30 Nov 2026" in page.inner_text(".top-stack > .panel:nth-child(1) .ph")
    assert page.problems == []


def test_laptop_the_three_averages_are_the_means_of_the_stored_daily_closes(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    px = be.history["DEMOFORGE"]["closes"]["c"]
    g = snap(page)
    for n in (20, 50, 200):
        assert g[f"{n} DMA"] == [rs(mean(px[-n:])), f"Mean of the last {n} daily closes"], n
    assert "Averages are means of daily closes to " in page.inner_text(".xs-note") and "TTM is the sum of the latest four quarters" in page.inner_text(".xs-note")


def test_a_recent_listing_shows_the_averages_it_has_and_a_dash_with_the_reason_for_the_rest(open_page):
    def thirty(be):
        c = be.history["DEMOPHARMA"]["closes"]
        c["d"], c["c"] = c["d"][-30:], c["c"][-30:]
    page, be = open_page(setup=thirty, viewport=(1440, 900))
    open_company(page, "DEMOPHARMA")
    px = be.history["DEMOPHARMA"]["closes"]["c"]
    assert len(px) == 30
    g = snap(page)
    assert g["20 DMA"] == [rs(mean(px[-20:])), "Mean of the last 20 daily closes"]
    assert g["50 DMA"] == ["—", "Needs 50 daily closes · 30 stored"] and g["200 DMA"] == ["—", "Needs 200 daily closes · 30 stored"]
    assert page.problems == []


def test_about_ten_weeks_of_daily_closes_give_the_20_and_50_day_averages_and_a_dash_for_the_200(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOPHARMA")
    px = be.history["DEMOPHARMA"]["closes"]["c"]
    n = len(px)
    assert 50 <= n < 200
    g = snap(page)
    assert g["20 DMA"][0] == rs(mean(px[-20:])) and g["50 DMA"][0] == rs(mean(px[-50:]))
    assert g["200 DMA"] == ["—", f"Needs 200 daily closes · {n} stored"]
    shot(page, "snapshot_1440_short_history")
    assert page.problems == []


def test_a_bse_only_company_and_one_with_nothing_stored_show_dashes_and_say_why(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFAB")
    g = snap(page)
    assert g["20-day avg volume"][0] == "—" and "BSE-only" in g["20-day avg volume"][1]
    assert g["20 DMA"][0] == "—" and g["Market cap"][0] == "—" and g["P/E"][0] == "—"
    assert "Delivery · End of day" in page.inner_text(".xs-deliv") and "BSE-only" in page.inner_text(".xs-deliv")
    open_company(page, "DEMOBANK")
    g = snap(page)
    assert "Sales" not in g and g["Revenue"] == ["₹ 5,117 Cr", "TTM to Sep 2026"]
    assert g["Financing Margin %"] == ["34.0%", "Quarter ended Sep 2026"] and g["EPS"][0] == "—" and g["EPS"][1] == "Not in the stored results"
    assert page.problems == []


def fill_the_blank_delivery(be):
    be.activity["DEMOFORGE"]["sessions"]["p"][-6] = 41.5          # the demo file leaves one delivery % blank; with it blank there is, rightly, no 20-session average


def test_laptop_the_delivery_strip_sits_under_the_grid_and_says_end_of_day(open_page):
    page, be = open_page(setup=fill_the_blank_delivery, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    t = " ".join(page.inner_text(".xs-deliv").split())
    p = be.activity["DEMOFORGE"]["sessions"]["p"]
    assert t.startswith("Delivery · End of day · 30 Nov 2026 42.5%") and f"Average of the previous 20 sessions {mean(p[-21:-1]):.1f}%" in t
    grid, strip = box(page, ".xs-grid"), box(page, ".xs-deliv")
    assert strip["t"] >= grid["b"] - 1 and abs(strip["l"] - grid["l"]) < 1 and abs(strip["w"] - grid["w"]) < 1, "a compact strip under the grid, as wide as it"
    assert strip["h"] < 60


def test_a_blank_delivery_among_the_previous_20_sessions_means_no_average_is_claimed(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    t = " ".join(page.inner_text(".xs-deliv").split())
    assert "42.5%" in t and "20-session average not available" in t and "Average of the previous" not in t
    assert "20-session average not available" in page.inner_text(".xs-cards .xs-card:nth-child(2)")


def test_laptop_the_snapshot_has_a_left_grid_and_a_right_pane_of_four_cards_in_two_rows_of_two(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    body = box(page, ".xs-body")
    left, cards = box(page, ".xs-left"), box(page, ".xs-cards")
    assert left["r"] <= cards["l"] + 1 and left["w"] > cards["w"] * 0.8 and left["l"] >= body["l"] - 1 and cards["r"] <= body["r"] + 1, "two panes side by side"
    cols = page.evaluate("getComputedStyle(document.querySelector('.xs-grid')).gridTemplateColumns.split(' ').length")
    assert cols == 3, "a tight three-column grid"
    heads = [h.inner_text() for h in page.locator(".xs-card h3").all()]
    assert heads == ["Latest Results", "Trading & Delivery", "90-Day Catalysts", "Block Deals & Team"]
    c = [box(page, f".xs-cards .xs-card:nth-child({i})") for i in (1, 2, 3, 4)]
    assert abs(c[0]["t"] - c[1]["t"]) < 1 and abs(c[2]["t"] - c[3]["t"]) < 1, "two cards a row"
    assert abs(c[0]["l"] - c[2]["l"]) < 1 and abs(c[1]["l"] - c[3]["l"]) < 1 and c[0]["r"] <= c[1]["l"] + 1, "in two columns"
    assert c[2]["t"] >= max(c[0]["b"], c[1]["b"]) - 1, "the second row is under the first"
    assert abs(c[0]["w"] - c[1]["w"]) < 1 and abs(c[2]["w"] - c[3]["w"]) < 1
    for x in c:
        assert x["l"] >= cards["l"] - 1 and x["r"] <= cards["r"] + 1, "no card spills out of its pane"
    assert abs(c[0]["h"] - c[1]["h"]) < 2 and abs(c[2]["h"] - c[3]["h"]) < 2, "cards in a row are the same height"
    assert no_overflow(page)
    shot(page, "snapshot_1440")


def test_laptop_the_four_cards_say_only_what_is_stored_and_each_links_to_its_section(open_page):
    page, be = open_page(setup=fill_the_blank_delivery, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    card = lambda n: " ".join(page.locator(f".xs-cards .xs-card:nth-child({n})").inner_text().split())  # noqa: E731
    r = card(1)
    assert "Latest Results Quarter ended Sep 2026" in r and "YoY +14.2% · QoQ +3.3%" in r and "YoY +33.4% · QoQ +8.9%" in r
    assert "₹ 402 Cr" in r and "₹ 43.90 Cr" in r
    t = card(2)
    assert "Trading & Delivery End of day · 30 Nov 2026" in t and f"{indian(2468135)} shares" in t and "₹ 312.46 Cr" in t
    assert "Delivery 42.5%" in t and "Average of the previous 20 sessions" in t
    k = card(3)
    assert "90-Day Catalysts Last 90 days" in k and "Important" in k and "Newest important" in k and "Open Catalysts" in k
    b = card(4)
    assert "Block Deals & Team" in b and "in 7 days" in b and "in 30 days" in b and "Team call-outs" in b
    assert page.locator(".xs-card .xs-go").all_inner_texts() == ["Open Results", "Open Trading", "Open Catalysts", "Open Catalysts", "Open Team"]
    # each link takes the page to its section, which starts just under the pinned chips
    for label, key in (("Open Results", "results"), ("Open Trading", "trading"), ("Open Catalysts", "catalysts"), ("Open Team", "team")):
        scroll_to(page, 0)
        page.locator(".xs-card .xs-go", has_text=label).first.click()
        page.wait_for_timeout(250)
        assert lands_under_the_chips(page, key), key
    assert page.problems == []


def test_every_snapshot_word_is_plain_and_neutral_with_no_score_no_verdict_and_no_lakh_or_thousand(open_page):
    page, be = open_page(viewport=(1440, 900))
    for t in ("DEMOFORGE", "DEMOPHARMA", "DEMOBANK", "DEMOFAB"):
        open_company(page, t)
        text = page.inner_text(".top-stack > .panel:nth-child(1)")
        assert not BANNED.search(text), (t, BANNED.search(text))
        assert not re.search(r"\b(Strong|Weak|Fairly Priced|Buy|Sell|Hold|Outperform|Positive|Negative)\b", text.replace("buy and sell lines", "")), t
        assert not re.search(r"\b(lakh|lac|thousand)\b", text, re.I) and "18,420.6" not in text, "amounts are in crores"
    assert page.problems == []


def test_laptop_hostile_figures_show_dashes_and_never_break_or_run_anything(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def evil(be):
        be.stocks["DEMOFORGE"].update(market_cap_cr=hostile, pe="NaN", roe_pct=-1e308, roce_pct=None, w52_high="x", w52_low=hostile, ltp=0)
        be.financials["DEMOFORGE"]["quarterly"]["r"]["Sales"] = [hostile, None, "x", {}, [], 5, 6, 7]
        be.financials["DEMOFORGE"]["quarterly"]["r"]["EPS in Rs"] = "oops"
        be.history["DEMOFORGE"]["closes"]["c"][-3] = hostile
        be.activity["DEMOFORGE"]["sessions"]["v"][-2] = hostile
        be.activity["DEMOFORGE"]["sessions"]["p"][-1] = 4e9
    page, be = open_page(setup=evil, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    page.wait_for_timeout(200)
    assert page.evaluate("window.__pwned") is None and page.locator("#work img").count() == 0 and page.locator("#work script").count() == 0
    g = snap(page)
    assert g["Market cap"][0] == "—" and g["P/E"][0] == "—" and g["52W low"][0] == "—" and g["52W high"][0] == "—" and g["From 52W high"][0] == "—"
    assert g["20-day avg volume"][0] == "—" and g["EPS"][0] == "—"
    good = [x for x in be.history["DEMOFORGE"]["closes"]["c"] if isinstance(x, (int, float)) and x > 0]
    assert g["20 DMA"][0] == rs(mean(good[-20:])), "one unreadable close is left out like a market holiday, and the mean is of the 20 readable ones"
    assert no_overflow(page)
    assert [p for p in page.problems if "Failed to load" not in p] == []


def test_a_stretch_of_unreadable_closes_ends_the_daily_run_so_no_average_reaches_across_it(open_page):
    def broken(be):
        c = be.history["DEMOFORGE"]["closes"]["c"]
        for i in range(-12, -2):
            c[i] = "n/a"
    page, be = open_page(setup=broken, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    g = snap(page)
    assert g["20 DMA"] == ["—", "Needs 20 daily closes · 2 stored"] and g["50 DMA"][0] == "—" and g["200 DMA"][0] == "—"
    assert page.problems == []


def test_laptop_a_stock_with_no_stored_detail_yet_says_loading_in_every_card_not_a_zero(open_page):
    page, be = open_page(viewport=(1440, 900))
    page.route("**/rest/v1/stock_history*", lambda route: route.fulfill(status=200, content_type="application/json", body="[]"))
    open_company(page, "DEMOFORGE")
    g = snap(page)
    assert g["20 DMA"][0] == "—" and g["200 DMA"][0] == "—"
    assert not re.search(r"(?<![\d,.])0\.00", " ".join(v[0] for v in g.values())), "no figure is a stray zero (a face value of ten is not one)"


# --------------------------------------------------------------------------------------------------- AI Market Brief ---

POOL = {"Results", "Orders and capex", "Concall and presentation", "Governance and legal", "Corporate action", "Credit rating", "Exchange clarification",
        "Block deal", "News", "Routine", "Price history", "Exchange filing", "Summary"}


def cards(page):
    return page.locator(".brief .bc-card").evaluate_all(
        "ls => ls.map(l => ({pill: l.querySelector('.bc-pill').textContent, date: (l.querySelector('.bc-date') || {}).textContent || '', body: l.querySelector('.bc-body').textContent,"
        " srcs: [...l.querySelectorAll('.bc-foot .bc-src')].map(a => [a.tagName, a.textContent, a.href || ''])}))")


def test_laptop_the_brief_is_called_ai_market_brief_and_each_highlight_is_a_card_with_topic_date_body_and_sources(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert "AI Market Brief" in [h.inner_text() for h in page.locator("#work .panel > .ph h2").all()] and "Marketplace" not in page.inner_text("#work")
    got = cards(page)
    assert len(got) == 3 and all(c["pill"] in POOL for c in got), [c["pill"] for c in got]
    assert got[0]["pill"] == "Orders and capex" and got[0]["date"] == "1 Dec 2026" and got[0]["body"].startswith("The board noted new orders of Rs 120 Cr")
    assert [c["date"] for c in got] == ["1 Dec 2026", "1 Dec 2026", "30 Nov 2026"]
    for c in got:
        assert c["srcs"] and all(s[0] == "A" and s[2].startswith("https://") for s in c["srcs"]), "a verified https source pill in the footer"
    assert "[1]" not in " ".join(c["body"] for c in got), "the numbered footnotes are not in the body copy"
    assert page.locator(".brief li .src").count() == 0, "and not under each card either"


def test_laptop_the_cards_are_in_a_two_column_grid_with_aligned_edges(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    page.locator(".brief .bc-grid").scroll_into_view_if_needed()
    grid = box(page, ".brief .bc-grid")
    c = [page.locator(".brief .bc-card").nth(i).evaluate("e => { const b = e.getBoundingClientRect(); return { l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height }; }") for i in range(3)]
    assert page.evaluate("getComputedStyle(document.querySelector('.bc-grid')).gridTemplateColumns.split(' ').length") == 2
    assert abs(c[0]["t"] - c[1]["t"]) < 1 and c[0]["r"] <= c[1]["l"] + 1 and abs(c[0]["w"] - c[1]["w"]) < 1 and abs(c[0]["h"] - c[1]["h"]) < 2
    assert abs(c[2]["l"] - c[0]["l"]) < 1 and c[2]["t"] >= c[0]["b"] - 1, "the third starts the second row"
    assert all(x["l"] >= grid["l"] - 1 and x["r"] <= grid["r"] + 1 for x in c), "nothing spills out of the grid"
    for sel in (".bc-pill", ".bc-date", ".bc-foot"):
        box_ = page.locator(f".brief .bc-card:first-child {sel}").first.bounding_box()
        assert box_ and box_["x"] >= c[0]["l"] - 1 and box_["x"] + box_["width"] <= c[0]["r"] + 1, sel
    top = page.locator(".brief .bc-card:first-child .bc-top").bounding_box()
    assert page.locator(".brief .bc-card:first-child .bc-pill").bounding_box()["y"] < top["y"] + top["height"], "the topic and date are the top row"
    assert no_overflow(page)
    shot(page, "brief_1440")


def test_the_numbered_sources_sit_in_a_drawer_that_is_closed_until_opened(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    dr = page.locator(".brief details.bc-drawer")
    assert dr.count() == 1 and dr.get_attribute("open") is None and dr.locator("summary").inner_text() == "Sources (4)"
    assert page.locator(".brief .bc-grid").evaluate("g => g.nextElementSibling.matches('details.bc-drawer')"), "it sits directly under the grid"
    assert not dr.locator(".src").is_visible(), "the raw '[2] ...' lines are hidden while it is closed"
    dr.locator("summary").click()
    assert dr.evaluate("d => d.open") and dr.locator(".src").is_visible()
    rows = [" ".join(t.split()) for t in dr.locator(".src > div").all_inner_texts()]
    assert len(rows) == 4 and rows[0].startswith("[1] ") and rows[1].startswith("[2] ") and rows[-1].startswith("[4] ")
    assert [a.get_attribute("href") for a in dr.locator(".src a").all()][0].startswith("https://")
    dr.locator("summary").click()
    assert not dr.evaluate("d => d.open")
    assert page.problems == []


def test_a_brief_with_no_source_list_has_cards_but_no_drawer_and_a_non_https_source_is_plain_text(open_page):
    def plain(be):
        be.briefs[0]["sources_json"] = [{"k": "win", "d": "2026-09-02", "e": "2026-12-01"}]
        for b in be.briefs[0]["bullets"]:
            b["c"] = []
        be.briefs[0]["bullets"][0]["g"] = [{"d": "2026-12-01", "w": "Plain http source", "u": "http://example.com/x"}]
        be.briefs[0]["bullets"][1]["g"] = [{"d": "2026-12-01", "w": "Script source", "u": "javascript:alert(1)"}]
    page, be = open_page(setup=plain, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert page.locator(".brief details").count() == 0 and page.locator(".brief .bc-card").count() == 3
    got = cards(page)
    assert got[0]["srcs"] == [["SPAN", "1 Dec 2026 · Plain http source", ""]] and got[1]["srcs"][0][0] == "SPAN", "a link that is not https is text, never a link"
    assert page.problems == []


def test_hostile_text_in_a_brief_is_shown_as_characters_and_huge_text_is_cut(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def evil(be):
        be.briefs[0]["bullets"][0]["t"] = hostile + " " + "word " * 600
        be.briefs[0]["bullets"][1]["c"] = ["x", None, 999, -1, 1.5, {}, [0]]
        be.briefs[0]["sources_json"][1]["l"] = hostile
        be.briefs[0]["bullets"].append({"t": 5, "c": [0]})
        be.briefs[0]["bullets"].append("junk")
    page, be = open_page(setup=evil, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    page.wait_for_timeout(200)
    assert page.evaluate("window.__pwned") is None and page.locator("#work img").count() == 0 and page.locator("#work script").count() == 0
    got = cards(page)
    assert len(got) == 3 and hostile in got[0]["body"] and len(got[0]["body"]) <= 700, "shown as the characters it is made of, and cut at 700"
    assert got[1]["pill"] in POOL and no_overflow(page)
    assert page.problems == []


def test_a_card_never_claims_a_topic_the_cited_headlines_do_not_carry(open_page):
    def only_price(be):
        be.briefs[0]["bullets"] = [{"t": "Closing price rose 12.0% from Rs 1,150.00 to Rs 1,288.00.", "c": [3], "g": []}]
    page, be = open_page(setup=only_price, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert [c["pill"] for c in cards(page)] == ["Price history"]


# --------------------------------------------------------------------------------------------------------------- phone ---

def test_phone_everything_stacks_in_one_column_with_no_sideways_scroll(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    assert no_overflow(page)
    snapb, chart = box(page, ".top-stack > .panel:nth-child(1)"), box(page, ".top-stack > .panel:nth-child(2)")
    assert snapb["b"] <= chart["t"] and snapb["w"] <= 390 and chart["w"] <= 390, "snapshot above chart, both inside the screen"
    left, cards_ = box(page, ".xs-left"), box(page, ".xs-cards")
    assert cards_["t"] >= left["b"] - 1 and abs(left["l"] - cards_["l"]) < 1, "the cards stack under the grid"
    c = [box(page, f".xs-cards .xs-card:nth-child({i})") for i in (1, 2, 3, 4)]
    assert all(abs(c[0]["l"] - x["l"]) < 1 and abs(c[0]["w"] - x["w"]) < 1 for x in c), "one clean column of equal cards"
    assert all(c[i]["b"] <= c[i + 1]["t"] + 1 for i in range(3))
    cols = page.evaluate("getComputedStyle(document.querySelector('.xs-grid')).gridTemplateColumns.split(' ').length")
    assert cols == 2
    # every cell of the grid fits inside the screen and inside the grid, text included
    over = page.evaluate("""() => { const g = document.querySelector('.xs-grid').getBoundingClientRect();
      return [...document.querySelectorAll('.xs-grid > div')].filter(d => { const b = d.getBoundingClientRect(); return b.left < g.left - 1 || b.right > g.right + 1 || d.scrollWidth > d.clientWidth + 1; }).length; }""")
    assert over == 0, "no cell clips its text"
    assert page.evaluate("getComputedStyle(document.querySelector('.top-stack svg.chart')).display") != "none"
    assert box(page, ".top-stack svg.chart")["w"] <= 390
    shot(page, "snapshot_390")


def test_phone_the_brief_cards_are_one_column_and_the_drawer_works(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    page.locator(".brief .bc-grid").scroll_into_view_if_needed()
    assert page.evaluate("getComputedStyle(document.querySelector('.bc-grid')).gridTemplateColumns.split(' ').length") == 1
    c = [page.locator(".brief .bc-card").nth(i).bounding_box() for i in range(3)]
    assert all(abs(c[0]["x"] - x["x"]) < 1 and abs(c[0]["width"] - x["width"]) < 1 for x in c) and c[0]["y"] + c[0]["height"] <= c[1]["y"] + 1 and c[1]["y"] + c[1]["height"] <= c[2]["y"] + 1
    assert all(x["x"] >= 0 and x["x"] + x["width"] <= 390 for x in c)
    assert no_overflow(page)
    dr = page.locator(".brief details.bc-drawer")
    dr.locator("summary").click()
    assert dr.evaluate("d => d.open") and no_overflow(page), "an opened drawer does not widen the page"
    shot(page, "brief_390")
    assert page.problems == []


def test_phone_the_mini_header_and_chips_still_work_with_the_snapshot_on_top(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    assert page.evaluate("Array.from(document.querySelectorAll('.top-stack > .panel > .ph h2')).map(h => h.textContent)") == ["Executive Snapshot", "Price history", "Technicals & Pivot Levels"]
    page.click('.co-nav button[data-s="results"]')
    page.wait_for_timeout(250)
    assert lands_under_the_chips(page, "results")
    assert page.problems == []


# ----------------------------------------------------------------------------------------------------- the built page ---

def test_the_published_page_is_the_current_build_and_its_policy_hash_matches_the_script(tmp_path):
    html = built(tmp_path)
    published = (Path(__file__).resolve().parent.parent / "docs" / "watchlist.html").read_text(encoding="utf-8")
    assert published == html or script_of(published) == script_of(html), "docs/watchlist.html carries the current script (rebuild it after a change)"
    code = script_of(html)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
    assert csp_of(html)["script-src"] == f"'{digest}'"
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|eval\(|new Function", code)
    assert "AI Marketplace Brief" not in code and "AI Market Brief" in code
    csp = csp_of(html)
    for d, v in csp.items():
        assert "unsafe-eval" not in v and "*" not in v and "http:" not in v, d
    assert csp["default-src"] == "'none'"
    for host in set(re.findall(r"https?://[^\s'\"<>)]+", code)):
        assert host.startswith("https://") or host == "http://www.w3.org/2000/svg", host   # the one http string is the SVG namespace name, not an address
