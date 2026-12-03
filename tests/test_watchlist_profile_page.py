"""Book value, dividend yield and face value on the Executive Snapshot, and the Money Trail and Ownership panels, in a real Chrome against the
stand-in Supabase. Invented "Demo" companies, a fixed clock (Tuesday 1 December 2026, 11:30 in India). Amounts are rupees crore, shares in per cent,
shareholders a whole number with Indian digit grouping. Set WL_SHOTS to a folder to keep the screenshots."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import wl_backend as wb
from radar import watchlist_site as ws
from test_watchlist_company import no_overflow, scroll_to, shot
from test_watchlist_snapshot import BANNED, NODE, call, needs_node, snap  # noqa: F401
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    built, chrome, csp_of, indian, open_company, open_page, origin, script_of, wait_until)

PANEL = "xpath=//section[.//h2[normalize-space()='%s']]"


def panel(page, title):
    return page.locator(PANEL % title).first


def cells(sec):
    """{label: (value, note)} for the grid cells inside a panel."""
    return sec.locator(".mt-grid > div").evaluate_all(
        "ds => Object.fromEntries(ds.map(d => [d.querySelector('dt').textContent, [d.querySelector('dd').childNodes[0].textContent.trim(), (d.querySelector('.xs-sub') || {}).textContent || '']]))")


def table(sec, which=0):
    t = sec.locator("table.ptab").nth(which)
    heads = t.locator("thead th").all_inner_texts()[1:]
    rows = {tr.locator("th").inner_text(): tr.locator("td").all_inner_texts() for tr in t.locator("tbody tr").all()}
    return heads, rows


# ------------------------------------------------------------------------------------------------ the rules (Node) ----

@needs_node
def test_funding_is_borrowings_against_equity_capital_plus_reserves_and_a_bank_shows_deposits():
    f = call("funding", {"p": ["Mar 2026", "Sep 2026"], "r": {"Equity Capital": [100, 100], "Reserves": [900, 1900], "Borrowings": [50, 200], "Total Liabilities": [2000, 3000]}})
    assert f["state"] == "ok" and f["bank"] is False and f["period"] == "Sep 2026" and f["latest"]["worth"] == 2000 and f["deState"] == "ok"
    assert f["latest"]["de"] == pytest.approx(0.1) and f["rows"][0]["de"] == pytest.approx(0.05)
    b = call("funding", {"p": ["Mar 2026"], "r": {"Equity Capital": [10], "Reserves": [90], "Deposits": [5000], "Borrowing": [700]}})
    assert b["bank"] is True and b["latest"]["deposits"] == 5000 and b["latest"]["borrowings"] == 700 and b["latest"]["de"] is None and b["deState"] == "bank"
    nm = call("funding", {"p": ["Mar 2026"], "r": {"Equity Capital": [100], "Reserves": [-300], "Borrowings": [50]}})
    assert nm["deState"] == "nm" and nm["latest"]["de"] is None, "no ratio on equity that is not positive"
    zero = call("funding", {"p": ["Mar 2026"], "r": {"Equity Capital": [100], "Reserves": [-100], "Borrowings": [50]}})
    assert zero["deState"] == "nm"


@needs_node
def test_operating_cash_flow_is_set_against_the_same_years_profit_only_when_both_are_positive():
    cash = {"p": ["Mar 2025", "Mar 2026"], "r": {"Operating": [100, 200], "Investing": [-5, -6], "Financing": [-1, -2], "Net Cash Flow": [1, 2]}}
    annual = {"p": ["Mar 2025", "Mar 2026", "TTM"], "r": {"Net Profit": [80, 160, 170]}}
    c = call("cashTrail", cash, annual)
    assert c["period"] == "Mar 2026" and c["latest"]["ratio"] == pytest.approx(1.25) and c["ratioState"] == "ok" and c["rows"][0]["ratio"] == pytest.approx(1.25)
    assert call("cashTrail", {**cash, "r": {**cash["r"], "Operating": [100, -200]}}, annual)["ratioState"] == "nm"
    assert call("cashTrail", cash, {"p": ["Mar 2026"], "r": {"Net Profit": [-5]}})["ratioState"] == "nm"
    assert call("cashTrail", cash, {"p": ["Mar 2024"], "r": {"Net Profit": [9]}})["ratioState"] == "na", "the same year's profit is not stored"
    assert call("cashTrail", cash, None)["ratioState"] == "na"


@needs_node
def test_ownership_reads_the_latest_split_and_refuses_impossible_shares():
    o = call("ownership", {"q": {"p": ["Mar 2026", "Sep 2026"], "r": {"Promoters": [70, 71.5], "FIIs": [10, 10], "DIIs": [10, 9], "Government": [0.5, 0.5], "Public": [9.5, 9],
                                                                       "No. of Shareholders": [100, 2203209]}}})
    assert o["state"] == "ok" and o["period"] == "Sep 2026" and o["view"] == "q" and o["total"] == 100 and o["holders"] == 2203209
    assert [x["k"] for x in o["parts"]] == ["Promoters", "FIIs", "DIIs", "Government", "Public"]
    hostile = call("ownership", {"q": {"p": ["Sep 2026"], "r": {"Promoters": [172], "FIIs": [-4], "Public": ["x"]}}})
    assert hostile["state"] == "none"
    only_y = call("ownership", {"y": {"p": ["Mar 2026"], "r": {"Promoters": [50], "Public": [50]}}})
    assert only_y["view"] == "y" and only_y["holders"] is None
    for junk in (None, 5, "x", [], {"q": 5}, {"q": {"p": [], "r": {}}}, {"q": {"p": ["a"], "r": []}}, {"q": {"p": [1], "r": {"Promoters": [50]}}}, {"q": {"p": ["a"], "r": {"Promoters": [50, 60]}}}):
        assert call("ownership", junk)["state"] == "none", junk


# ----------------------------------------------------------------------------------------------- the snapshot ----

def test_the_snapshot_shows_book_value_dividend_yield_and_face_value(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    g = snap(page)
    assert g["Book value"][0] == "₹ 412.35" and g["Dividend yield"][0] == "0.85%" and g["Face value"][0] == "₹ 10.00"
    assert all(g[k][1].startswith("Screener · 3 Dec") or g[k][1].startswith("Screener · 1 Dec") for k in ("Book value", "Dividend yield", "Face value")), g
    assert page.problems == []


def test_a_stock_whose_profile_has_not_been_read_shows_dashes_and_says_why(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOPHARMA")
    g = snap(page)
    assert [g[k] for k in ("Book value", "Dividend yield", "Face value")] == [["—", "Appears once the profile is read"]] * 3


# ---------------------------------------------------------------------------------------------- money trail ----

def test_money_trail_follows_results_and_shows_debt_equity_and_cash_flow(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    titles = page.eval_on_selector_all("#work h2", "els => els.map(e => e.textContent)")
    assert titles.index("What changed") == titles.index("Results") + 1 and titles.index("Money Trail") == titles.index("What changed") + 1 and titles.index("Ownership") == titles.index("Money Trail") + 1
    mt = panel(page, "Money Trail")
    assert mt.locator("h2 + *, .ttl, .sub").first.count() >= 0 and "₹ crore" in mt.inner_text()
    heads = mt.locator("h3").all_inner_texts()
    assert heads == ["Debt and equity · Sep 2026", "Cash flow · year to Mar 2026"]
    fund = mt.locator(".mt-sec").nth(0)
    assert cells(fund) == {"Borrowings": ["₹ 48.00 Cr", ""], "Equity capital + reserves": ["₹ 878 Cr", ""], "Debt to equity": ["0.05×", "Borrowings ÷ (equity capital + reserves)"]}
    h, rows = table(fund)
    assert h == ["Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"]
    assert rows["Equity capital + reserves"] == ["658", "739", "828", "878"], "a row shows whole crores once a figure reaches 100, as in Results"
    assert rows["Borrowings"] == ["45.00", "60.50", "52.00", "48.00"], "and two decimals while every figure in the row is under 100"
    assert rows["Total liabilities"] == ["1,100", "1,250", "1,390", "1,450"]
    cash = mt.locator(".mt-sec").nth(1)
    got = cells(cash)
    assert got["Operating"][0] == "₹ 138 Cr" and got["Investing"][0] == "−₹ 85.00 Cr" and got["Financing"][0] == "−₹ 45.00 Cr" and got["Net cash flow"][0] == "₹ 8.00 Cr"
    assert got["Net profit, same year"][0] == "₹ 138 Cr" and got["Operating cash flow ÷ net profit"] == ["1.00×", "Same year"]
    ch, crows = table(cash)
    assert ch == ["Mar 2024", "Mar 2025", "Mar 2026"] and crows["Operating"] == ["94", "116", "138"] and crows["Investing"][0].startswith("−")
    assert crows["Operating ÷ net profit"][-1] == "1.00×"
    assert no_overflow(page) and page.problems == []
    shot(page, "money-1440")


def test_a_bank_shows_deposits_and_borrowing_and_no_debt_to_equity(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOBANK")
    mt = panel(page, "Money Trail")
    assert mt.locator("h3").first.inner_text() == "Deposits and borrowing · Sep 2026"
    fund = mt.locator(".mt-sec").nth(0)
    assert cells(fund) == {"Deposits": ["₹ 69,000 Cr", ""], "Borrowing": ["₹ 9,800 Cr", ""], "Equity capital + reserves": ["₹ 10,520 Cr", ""]}
    assert "Debt to equity" not in mt.inner_text()
    got = cells(mt.locator(".mt-sec").nth(1))
    assert got["Net profit, same year"][0] == "—" and got["Operating cash flow ÷ net profit"] == ["—", "Needs the same year's net profit"], "the bank has no stored annual results"
    assert page.problems == []


def test_a_ratio_that_does_not_mean_anything_says_n_m(open_page):
    def awkward(be):
        fin = be.financials["DEMOFORGE"]
        fin["cashflow"]["r"]["Operating"] = [94, 116, -20]
        fin["balance"]["r"]["Reserves"] = [-100, -100, -100, -100]
    page, _ = open_page(setup=awkward, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    mt = panel(page, "Money Trail")
    assert cells(mt.locator(".mt-sec").nth(0))["Debt to equity"] == ["n.m.", "Equity capital + reserves is not positive"]
    assert cells(mt.locator(".mt-sec").nth(1))["Operating cash flow ÷ net profit"] == ["n.m.", "Shown only when both are positive"]
    assert page.problems == []


def test_an_unread_stock_gets_an_honest_empty_state_in_both_panels(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOPHARMA")
    assert "have not been read from Screener yet" in panel(page, "Money Trail").inner_text()
    assert "has not been read from Screener yet" in panel(page, "Ownership").inner_text()
    assert page.problems == []


def test_a_database_without_the_new_columns_still_shows_the_results(open_page):
    def old_database(be):
        be.missing_columns["stock_financials"] = {"book_value", "dividend_yield_pct", "face_value", "shareholding", "balance", "cashflow", "profile_fetched_at"}
    page, _ = open_page(setup=old_database, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert panel(page, "Results").locator("table.fintab").count() == 1, "the results still arrive"
    assert "have not been read from Screener yet" in panel(page, "Money Trail").inner_text() and snap(page)["Book value"][0] == "—"
    assert page.problems == []


# ------------------------------------------------------------------------------------------------- ownership ----

def test_ownership_shows_a_stacked_bar_a_legend_and_a_quarterly_table_with_indian_grouping(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    assert "As at Sep 2026" in ow.inner_text() and "Quarter ended" not in ow.inner_text()
    label = ow.locator(".ow-bar").get_attribute("aria-label")
    assert label == "Shareholding at Sep 2026: Promoters 61.00%, FIIs 15.10%, DIIs 11.90%, Government 0.05%, Public 11.95%"
    assert ow.locator(".ow-bar").get_attribute("role") == "img"
    widths = ow.locator(".ow-seg").evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")
    total = ow.locator(".ow-bar").evaluate("e => e.getBoundingClientRect().width")
    assert len(widths) == 5 and widths[0] > widths[1] > widths[2] and sum(widths) <= total + 0.5 and sum(widths) > total * 0.95
    keys = ow.locator(".ow-key li").all_inner_texts()
    assert [" ".join(k.split()) for k in keys] == ["Promoters 61.00% QoQ −0.10 pp", "FIIs 15.10% QoQ +0.20 pp", "DIIs 11.90% QoQ −0.10 pp", "Government 0.05% QoQ 0.00 pp", "Public 11.95% QoQ 0.00 pp"], \
        "named in words and signs, not colour alone: the demo table has no Sep 2025 column, so no year-on-year figure is made up"
    assert "No. of shareholders 22,03,209" in ow.inner_text()
    h, rows = table(ow)
    assert h == ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"] and rows["Promoters"] == ["61.20%", "61.20%", "61.10%", "61.00%"]
    assert rows["No. of Shareholders"] == ["23,36,016", "23,00,000", "22,50,000", "22,03,209"]
    ow.get_by_role("button", name="Yearly").click()
    h2, rows2 = table(ow)
    assert h2 == ["Mar 2024", "Mar 2025", "Mar 2026"] and rows2["No. of Shareholders"][0] == "19,00,000"
    assert ow.get_by_role("button", name="Yearly").get_attribute("aria-pressed") == "true"
    assert no_overflow(page) and page.problems == []
    shot(page, "ownership-1440")


def test_hostile_profile_figures_are_shown_as_characters_or_left_out(open_page):
    def evil(be):
        fin = be.financials["DEMOFORGE"]
        fin["shareholding"]["q"]["r"]["Promoters"] = [61.2, 172.0, "<img src=x onerror=window.__p=1>", None]
        fin["shareholding"]["q"]["p"] = ["Dec 2025", "Mar 2026", "<b>Jun 2026</b>", "Sep 2026"]
        fin["balance"]["r"]["Borrowings"] = [45, "x", 1e30, 48]
        fin["book_value"] = "<script>window.__p=2</script>"
        fin["dividend_yield_pct"] = 1e30
    page, _ = open_page(setup=evil, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert page.evaluate("window.__p") is None and page.locator("#work img").count() == 0 and page.locator("#work script").count() == 0
    g = snap(page)
    assert g["Book value"][0] == "—" and g["Dividend yield"][0] == "—"
    assert no_overflow(page) and page.problems == []


def test_a_total_that_is_not_a_hundred_is_said_so_plainly(open_page):
    def off(be):
        be.financials["DEMOFORGE"]["shareholding"]["q"]["r"]["Public"] = [5, 5, 5, 5.0]
    page, _ = open_page(setup=off, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert "The figures Screener prints add up to 93.05%." in panel(page, "Ownership").inner_text()


def test_stock_with_only_a_yearly_table_still_shows_ownership(open_page):
    def only_y(be):
        be.financials["DEMOFORGE"]["shareholding"].pop("q")
    page, _ = open_page(setup=only_y, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    assert "As at Mar 2026" in ow.inner_text() and "Year ended" not in ow.inner_text() and ow.get_by_role("button", name="Quarterly").count() == 0
    assert page.problems == []


# --------------------------------------------------------------------------------- phone, wording, security ----

def test_phone_the_panels_fit_with_no_sideways_scroll(open_page):
    page, _ = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    assert no_overflow(page)
    for title in ("Money Trail", "Ownership"):
        sec = panel(page, title)
        sec.scroll_into_view_if_needed()
        box = sec.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 391, title
    assert page.eval_on_selector("#work .mt-grid", "e => getComputedStyle(e).gridTemplateColumns.split(' ').length") == 2
    shot(page, "profile-390")
    assert page.problems == []


def test_the_new_panels_use_neutral_wording_and_no_banned_word(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    text = panel(page, "Money Trail").inner_text() + " " + panel(page, "Ownership").inner_text()
    assert not BANNED.search(text), BANNED.search(text)
    open_company  # noqa: B018
    page2, _ = open_page(viewport=(1440, 900))
    open_company(page2, "DEMOPHARMA")
    assert not BANNED.search(panel(page2, "Money Trail").inner_text() + panel(page2, "Ownership").inner_text())


def test_the_published_page_still_carries_one_hashed_script_and_no_new_host(tmp_path):
    html = built(tmp_path)
    assert html.count("<script") == 2, "the data block and the one script"
    assert "sha256-" in str(csp_of(html)) and "innerHTML" not in script_of(html) and "eval(" not in script_of(html)
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", script_of(html)))
    assert not (hosts - {"www.screener.in", "www.bseindia.com", "www.nseindia.com", "www.w3.org", "fonts.googleapis.com", "fonts.gstatic.com"}), hosts


def test_ownership_dates_the_split_as_at_the_column_screener_prints_even_when_it_is_not_a_quarter_end(open_page):
    def october(be):
        be.financials["DEMOFORGE"]["shareholding"]["q"]["p"][-1] = "Oct 2026"
    page, _ = open_page(setup=october, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    assert ow.locator(".ow-when").inner_text() == "As at Oct 2026"
    assert ow.locator(".ow-bar").get_attribute("aria-label").startswith("Shareholding at Oct 2026:")
    assert not BANNED.search(ow.inner_text()) and page.problems == []



# ======================================================================================== ownership: changes, named holders, block deals ===

NOW_MS = int(wb.NOW.timestamp() * 1000)
SQ = ["Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]


@needs_node
def test_ownership_changes_are_percentage_points_against_the_column_a_quarter_and_a_year_earlier_found_by_label():
    sh = {"q": {"p": SQ, "r": {"Promoters": [62.0, 61.8, 61.5, 61.4, 61.0], "FIIs": [10.0, 11.0, 12.0, 12.5, 13.25], "DIIs": [9.0, 9.0, 9.0, 9.0, 9.0], "Government": [0.5] * 5,
                                "Public": [18.5, 18.2, 17.5, 17.1, 16.25]}}}
    o = call("ownership", sh)
    by = {x["k"]: x for x in o["parts"]}
    assert by["Promoters"]["qoq"] == {"d": -0.4, "base": 61.4, "label": "Jun 2026"} and by["Promoters"]["yoy"] == {"d": -1.0, "base": 62.0, "label": "Sep 2025"}
    assert by["FIIs"]["qoq"]["d"] == 0.75 and by["FIIs"]["yoy"]["d"] == 3.25 and by["Public"]["qoq"]["d"] == -0.85 and by["Public"]["yoy"]["d"] == -2.25
    assert by["DIIs"]["qoq"]["d"] == 0 and by["Government"]["yoy"]["d"] == 0, "no change is zero, not missing"
    # columns are found by their label, never by position: with the quarter before missing there is no quarter-on-quarter change, and none is invented
    gap = call("ownership", {"q": {"p": ["Sep 2025", "Dec 2025", "Mar 2026", "Sep 2026"], "r": {"Promoters": [62.0, 61.8, 61.5, 61.0], "Public": [38.0, 38.2, 38.5, 39.0]}}})
    g = {x["k"]: x for x in gap["parts"]}
    assert g["Promoters"]["qoq"] is None and g["Promoters"]["yoy"]["d"] == -1.0
    # a blank in either column, or an impossible share, gives no change
    blank = call("ownership", {"q": {"p": SQ, "r": {"Promoters": [62.0, 61.8, 61.5, None, 61.0], "FIIs": [None, 1, 1, 1, 2], "Public": [38.0, 38.2, 38.5, 172.0, 39.0]}}})
    b = {x["k"]: x for x in blank["parts"]}
    assert b["Promoters"]["qoq"] is None and b["Promoters"]["yoy"]["d"] == -1.0 and b["FIIs"]["yoy"] is None and b["FIIs"]["qoq"]["d"] == 1.0 and b["Public"]["qoq"] is None
    # a yearly-only table has a year-on-year change (the column twelve months before) and no quarter-on-quarter one
    yr = call("ownership", {"y": {"p": ["Mar 2024", "Mar 2025", "Mar 2026"], "r": {"Promoters": [62.0, 61.5, 61.2], "Public": [38.0, 38.5, 38.8]}}})
    y = {x["k"]: x for x in yr["parts"]}
    assert y["Promoters"]["qoq"] is None and y["Promoters"]["yoy"] == {"d": -0.3, "base": 61.5, "label": "Mar 2025"}
    # the quarterly period labels may be odd ("Oct 2026"): the earlier label is worked out from the month, and absent means no claim
    odd = call("ownership", {"q": {"p": ["Jul 2026", "Oct 2026"], "r": {"Promoters": [60.0, 61.0], "Public": [40.0, 39.0]}}})
    assert {x["k"]: x["qoq"]["d"] for x in odd["parts"]} == {"Promoters": 1.0, "Public": -1.0}
    junk = call("ownership", {"q": {"p": ["x", "<b>Sep 2026</b>"], "r": {"Promoters": [60.0, 61.0], "Public": [40.0, 39.0]}}})
    assert all(x["qoq"] is None and x["yoy"] is None for x in junk["parts"])


@needs_node
def test_named_holders_are_read_back_bounded_cleaned_and_never_repaired():
    big = [[f"Demo Holder {i:02d}", 20 - i * 0.5, 20 - i * 0.5 - 0.25] for i in range(15)]
    n = {"p": "Sep 2026", "q": "Jun 2026", "at": "2026-12-01T05:00:00+00:00", "g": {
        "Promoters": [["Demo Promoter " + "x" * 200, 40.5, 40.0], ["<b>Bold</b> Trust", 10, None], ["", 5, 5], ["No Share", None, 1], ["Too Much", 172, 1], [5, 5, 5], "junk", ["Short"]],
        "FIIs": big, "DIIs": [["Demo Fund", 3.5, 3.75]], "Public": "not a list", "Other": [["Ignored", 1, 1]]}}
    o = call("ownership", {"q": {"p": ["Sep 2026"], "r": {"Promoters": [60.0], "Public": [40.0]}}, "n": n})["named"]
    g = {x["k"]: x["rows"] for x in o["groups"]}
    assert list(g) == ["Promoters", "FIIs", "DIIs"], "Government, Public and anything unknown are left out, in the table's order"
    assert o["p"] == "Sep 2026" and o["q"] == "Jun 2026" and o["at"].startswith("2026-12-01")
    assert [r["name"] for r in g["Promoters"]] == ["Demo Promoter " + "x" * 66, "<b>Bold</b> Trust"] and len(g["Promoters"][0]["name"]) == 80, "cut to 80, markup kept as plain characters"
    assert g["Promoters"][0]["d"] == 0.5 and g["Promoters"][1]["d"] is None and g["Promoters"][1]["base"] is None
    assert len(g["FIIs"]) == 10 and g["FIIs"][0]["name"] == "Demo Holder 00", "at most ten a group, in the order stored"
    assert g["DIIs"][0] == {"name": "Demo Fund", "pct": 3.5, "base": 3.75, "d": -0.25}
    assert o["total"] == 13 and o["missing"] is False
    # nothing stored, junk stored, no period, no groups: no named holders, not an error
    for bad in (None, 5, "x", [], {}, {"p": "", "g": {}}, {"p": "Sep 2026"}, {"p": "Sep 2026", "g": []}, {"p": "Sep 2026", "g": "x"}):
        assert call("ownership", {"q": {"p": ["Sep 2026"], "r": {"Promoters": [60.0], "Public": [40.0]}}, "n": bad})["named"] is None, bad
    none = call("ownership", {"q": {"p": ["Sep 2026"], "r": {"Promoters": [60.0], "Public": [40.0]}}, "n": {"p": "Sep 2026", "at": "2026-12-01T05:00:00+00:00", "g": {}}})["named"]
    assert none["total"] == 0 and none["groups"] == [] and none["missing"] is False
    miss = call("ownership", {"q": {"p": ["Sep 2026"], "r": {"Promoters": [60.0], "Public": [40.0]}}, "n": {"p": "Sep 2026", "g": {}, "m": 1}})["named"]
    assert miss["missing"] is True and miss["total"] == 0


@needs_node
def test_block_deals_for_ownership_are_the_last_90_days_each_side_apart_and_matched_to_a_holder_only_by_an_identical_name():
    named = call("namedHolders", {"p": "Sep 2026", "g": {"FIIs": [["Demo Growth Fund A", 4.2, 3.9]], "DIIs": [["The Demo Insurance Co. Ltd", 5.3, None]], "Promoters": [["Demo Trust", 30, 30]]}})
    rows = [
        {"day": "2026-11-30", "side": "BUY", "client": "Demo Growth Fund A", "qty": 1000, "px": 10.0, "val": 0.001},
        {"day": "2026-11-30", "side": "SELL", "client": "demo growth fund a.", "qty": 500, "px": 10.0, "val": 0.0005},
        {"day": "2026-11-12", "side": "BUY", "client": "Demo Insurance Co Ltd", "qty": 300, "px": None, "val": None},
        {"day": "2026-11-11", "side": "BUY", "client": "Demo Growth Fund B", "qty": 200, "px": 5.0, "val": 0.0001},
        {"day": "2026-09-02", "side": "SELL", "client": "Demo Trust", "qty": 100, "px": 1.0, "val": 0.00001},         # exactly 90 days before 1 Dec 2026: inside
        {"day": "2026-09-01", "side": "BUY", "client": "Old", "qty": 1, "px": 1.0, "val": 0.0},                         # 91 days: outside
    ]
    w = call("blockWindow", rows, NOW_MS, 90, named)
    assert w["days"] == 90 and w["total"] == 5 and [d["day"] for d in w["deals"]] == [20261130, 20261130, 20261112, 20261111, 20260902], "newest first"
    assert w["sums"]["BUY"] == {"n": 3, "q": 1500, "v": 0.0011, "blank": 1} and w["sums"]["SELL"]["n"] == 2 and w["sums"]["SELL"]["q"] == 600, "each side totalled apart, a deal without a value counted"
    m = {d["client"]: d["match"] for d in w["deals"]}
    assert m["Demo Growth Fund A"] == {"group": "FIIs", "pct": 4.2} and m["Demo Trust"] == {"group": "Promoters", "pct": 30}
    assert m["Demo Insurance Co Ltd"] == {"group": "DIIs", "pct": 5.3}, "case, punctuation and a leading 'The' are set aside"
    assert m["demo growth fund a."] == {"group": "FIIs", "pct": 4.2}, "case and a final full stop are set aside"
    assert m["Demo Growth Fund B"] is None, "a name that differs by a letter is not the same holder"
    # no named holders: nothing is matched; hostile rows and a hostile window are dropped, never repaired
    plain = call("blockWindow", rows, NOW_MS, 90, None)
    assert plain["total"] == 5 and all(d["match"] is None for d in plain["deals"])
    hostile = [None, 5, "x", {"day": "soon", "side": "BUY", "qty": 5}, {"day": "2026-11-30", "side": "HOLD", "qty": 5}, {"day": "2026-11-30", "side": "BUY", "qty": -5},
               {"day": "2026-11-30", "side": "BUY", "qty": "1e999"}, {"day": "2026-11-30", "side": "BUY", "qty": 5, "client": "<img src=x onerror=1>" + "y" * 400, "px": "<b>", "val": {"a": 1}}]
    h = call("blockWindow", hostile, NOW_MS, 90, named)
    assert h["total"] == 1 and len(h["deals"][0]["client"]) == 160 and h["deals"][0]["px"] is None and h["deals"][0]["val"] is None
    for days in (0, -5, 1000, "90", 1.5, None):
        assert call("blockWindow", rows, NOW_MS, days, named)["days"] == 90, days
    assert call("blockWindow", "not rows", NOW_MS, 90, named) is None and call("blockWindow", [], NOW_MS, 90, named)["total"] == 0


def named_of(page):
    """The Named Holders drawer as {group: [(name, share text, change badge text)]}."""
    return page.locator("#work .panel:has(h2:text-is('Ownership')) details.ow-sec").first.evaluate("""d => Object.fromEntries([...d.querySelectorAll('.ow-grp')].map(g => [g.querySelector('h4').textContent,
        [...g.querySelectorAll('li')].map(li => [li.querySelector('.ow-nm').textContent, li.querySelector('.ow-pc').textContent, li.querySelector('.ow-d') ? li.querySelector('.ow-d').textContent : ''])]))""")


def test_ownership_shows_change_badges_beside_each_holder_group_with_the_earlier_column_on_hover_and_no_year_on_year_when_there_is_no_such_column(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    badges = ow.locator(".ow-key li").evaluate_all("lis => lis.map(li => [li.querySelector('span').textContent, [...li.querySelectorAll('.ow-d')].map(b => [b.textContent, b.title, b.className])])")
    assert [b[0] for b in badges] == ["Promoters", "FIIs", "DIIs", "Government", "Public"]
    assert badges[1][1] == [["QoQ +0.20 pp", "Against Jun 2026 (14.90%)", "ow-d up"]], "FIIs: up, against the Jun 2026 column"
    assert badges[0][1][0][2] == "ow-d down" and badges[3][1][0][2] == "ow-d", "no change points nowhere"
    assert "YoY" not in ow.locator(".ow-key").inner_text()
    assert "QoQ and YoY are changes in percentage points against the previous quarter and the same quarter a year earlier, shown where the table below has that column." in ow.inner_text()
    assert no_overflow(page) and page.problems == []


def test_ownership_adds_a_year_on_year_badge_when_the_table_has_that_column(open_page):
    def wide(be):
        sh = be.financials["DEMOFORGE"]["shareholding"]["q"]
        sh["p"] = ["Sep 2025"] + sh["p"]
        for k, v in list(sh["r"].items()):
            sh["r"][k] = [{"Promoters": 62.0, "FIIs": 13.0, "DIIs": 12.0, "Government": 0.05, "Public": 12.95, "No. of Shareholders": 2000000}[k]] + v
    page, _ = open_page(setup=wide, viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    keys = [" ".join(k.split()) for k in panel(page, "Ownership").locator(".ow-key li").all_inner_texts()]
    assert keys == ["Promoters 61.00% QoQ −0.10 pp YoY −1.00 pp", "FIIs 15.10% QoQ +0.20 pp YoY +2.10 pp", "DIIs 11.90% QoQ −0.10 pp YoY −0.10 pp",
                    "Government 0.05% QoQ 0.00 pp YoY 0.00 pp", "Public 11.95% QoQ 0.00 pp YoY −1.00 pp"]


def test_named_holders_open_into_groups_with_their_share_and_quarter_on_quarter_change(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    dr = ow.locator("details.ow-sec").first
    assert dr.locator("summary").inner_text() == "Named Holders (≥ 1%)" and dr.get_attribute("open") is None, "closed until asked for"
    dr.locator("summary").click()
    assert named_of(page) == {
        "Promoters": [["Demo Promoter Family Trust", "38.40%", "QoQ 0.00 pp"], ["Demo Founder Holdings Pvt Ltd", "22.60%", "QoQ −0.10 pp"]],
        "FIIs": [["Demo Growth Fund A", "4.20%", "QoQ +0.30 pp"], ["Demo Sovereign Fund", "2.75%", "QoQ 0.00 pp"], ["Demo Overseas Fund", "1.10%", ""]],
        "DIIs": [["Demo Insurance Co Ltd", "5.30%", "QoQ +0.30 pp"], ["Demo Mutual Fund B", "2.10%", "QoQ −0.30 pp"]],
        "Public": [["Demo Marquee Investor", "1.80%", "QoQ +0.30 pp"]]}, "no badge where the earlier quarter had no figure"
    sub = dr.locator(".ow-sub").first.inner_text()
    assert sub.startswith("As at Sep 2026 · change in percentage points against Jun 2026 · read ") and "listed from 1% upward" in sub and "promoters and government holders are listed whatever their share" in sub
    assert no_overflow(page) and page.problems == []
    shot(page, "ownership-named-1440")


def test_a_stock_with_no_named_holders_stored_says_they_are_added_on_a_schedule_and_one_screener_has_none_for_says_so(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOBANK")                                   # the demo bank has none stored
    dr = panel(page, "Ownership").locator("details.ow-sec").first
    dr.locator("summary").click()
    assert "have not been read from Screener yet. They are added on a schedule." in dr.inner_text()
    def none_listed(be):
        be.financials["DEMOFORGE"]["shareholding"]["n"] = {"p": "Sep 2026", "at": wb._iso(60), "g": {}, "m": 1}
    page2, _ = open_page(setup=none_listed, viewport=(1440, 900))
    open_company(page2, "DEMOFORGE")
    d2 = panel(page2, "Ownership").locator("details.ow-sec").first
    d2.locator("summary").click()
    assert "Screener lists no named holders for this stock." in d2.inner_text()
    def nobody(be):
        be.financials["DEMOFORGE"]["shareholding"]["n"] = {"p": "Sep 2026", "at": wb._iso(60), "g": {}}
    page3, _ = open_page(setup=nobody, viewport=(1440, 900))
    open_company(page3, "DEMOFORGE")
    d3 = panel(page3, "Ownership").locator("details.ow-sec").first
    d3.locator("summary").click()
    assert "Screener names no holder at or above 1% for this period." in d3.inner_text()


def test_hostile_named_holders_are_plain_characters_and_never_run(open_page):
    def evil(be):
        be.financials["DEMOFORGE"]["shareholding"]["n"] = {"p": "Sep 2026", "q": "<b>x</b>", "at": "<img src=x>", "g": {
            "FIIs": [["<img src=x onerror=window.__p=1> Fund", 3.2, 3.0], ["<script>window.__p=2</script>", 2.0, "x"], ["Long " + "z" * 500, 1.5, None]],
            "Public": [["<b onmouseover=window.__p=3>Marquee</b>", 1.2, 99999]]}}
    page, _ = open_page(setup=evil, viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    dr = panel(page, "Ownership").locator("details.ow-sec").first
    dr.locator("summary").click()
    assert page.evaluate("window.__p") is None and page.locator("#work img, #work script").count() == 0
    got = named_of(page)
    assert got["FIIs"][0][0] == "<img src=x onerror=window.__p=1> Fund" and got["FIIs"][1][2] == "" and len(got["FIIs"][2][0]) == 80
    assert got["Public"][0][2] == "", "an impossible earlier share gives no change"
    assert no_overflow(page) and page.problems == []


def test_the_block_deal_subsection_totals_each_side_for_90_days_marks_matched_holders_and_says_anchor_books_are_not_stored(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    sec = panel(page, "Ownership").locator("div.ow-sec").last
    assert sec.locator("h3").inner_text() == "Institutional Block Deals & Anchor Investors"
    # 90 days back from 1 Dec 2026 is 2 Sep 2026: the 15 Aug deal is out, the other eleven are in
    want = [d for d in be.blocks if d["ticker"] == "DEMOFORGE" and d["deal_on"] >= "2026-09-02"]
    buy = [d for d in want if d["side"] == "BUY"]; sell = [d for d in want if d["side"] == "SELL"]
    sums = sec.locator(".blk-sum > div").evaluate_all("ds => ds.map(d => [d.querySelector('.k').textContent, d.querySelector('.v').textContent, d.querySelector('.mut').textContent])")
    assert sums[0][0] == "Buy side" and sums[1][0] == "Sell side"
    assert sums[0][2] == f"{len(buy)} deals · {indian(sum(d['quantity'] for d in buy))} shares · 1 without a price" and sums[1][2].startswith(f"{len(sell)} deals · {indian(sum(d['quantity'] for d in sell))} shares")
    assert sums[0][1] == "₹ " + f"{sum(d['value_cr'] or 0 for d in buy):,.2f}" + " Cr" or sums[0][1].startswith("₹ 218.59")
    rows = sec.locator(".ow-blk-list li").evaluate_all("lis => lis.map(li => [li.querySelector('.ow-dt').textContent, li.querySelector('.ow-nm').textContent, li.querySelector('.ow-pc').textContent, li.querySelector('.ow-ms').textContent])")
    assert len(rows) == 8 and rows[0][:3] == ["30 Nov 2026", "Demo Capital Partners LLP", "Sell ₹ 158.19 Cr"] and rows[1][:3] == ["30 Nov 2026", "Demo Growth Fund A", "Buy ₹ 158.19 Cr"]
    assert rows[1][3] == "12,50,000 shares at ₹ 1,265.50 · also a named FIIs holder at 4.20%" and rows[2][3].endswith("also a named DIIs holder at 5.30%")
    assert rows[3][1] == "Demo Promoter Family Trust" and rows[3][3].endswith("also a named Promoters holder at 38.40%")
    assert not any("also a named" in r[3] for r in rows if r[1] in ("Demo Capital Partners LLP", "Demo Small Fund 6")), "a deal is marked only when the client is a named holder"
    text = sec.inner_text()
    assert "Showing the latest 8 of 11 deals. All of them are in the Catalysts feed at the bottom of this page." in text
    assert "Anchor investor books are not stored for individual stocks, so none are listed here." in text and "only when the two names are identical" in text
    assert no_overflow(page) and page.problems == []


def test_a_stock_with_no_block_deals_in_90_days_says_so_and_still_names_why_no_anchor_book_is_listed(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOCHEM")
    sec = panel(page, "Ownership").locator("div.ow-sec").last if panel(page, "Ownership").locator("div.ow-sec").count() else None
    if sec is None:                                       # no shareholding stored for this demo stock: the panel is the short "not read yet" one
        assert "has not been read from Screener yet" in panel(page, "Ownership").inner_text()
        return
    assert "No block deals stored for this stock in the last 90 days." in sec.inner_text() and "Anchor investor books are not stored" in sec.inner_text()


def test_ownership_adds_no_request_and_no_write_and_no_new_host(open_page):
    page, be = open_page(viewport=(1440, 900))
    be.log.clear()
    open_company(page, "DEMOFORGE")
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert all(r["method"] == "GET" for r in rest) and len([r for r in rest if r["path"].endswith("/block_deals")]) == 1 and len([r for r in rest if r["path"].endswith("/stock_financials")]) == 1
    assert not [r for r in be.log if "screener" in r["path"]], "the page never calls Screener"


def test_phone_ownership_with_named_holders_and_block_deals_fits_the_screen_and_reads_in_one_column(open_page):
    page, _ = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    ow.scroll_into_view_if_needed()
    ow.locator("details.ow-sec").first.locator("summary").click()
    assert no_overflow(page)
    pb = ow.bounding_box()
    assert pb["x"] >= 0 and pb["x"] + pb["width"] <= 391
    for sel in (".ow-key li", ".ow-rows li", ".ow-blk-list li", ".ow-d"):
        assert ow.locator(sel).evaluate_all("els => els.every(e => e.scrollWidth <= e.clientWidth + 1)"), sel
        inside = ow.locator(sel).evaluate_all("els => els.every(e => { const b = e.getBoundingClientRect(); return b.left >= 0 && b.right <= 391; })")
        assert inside, sel
    shot(page, "ownership-named-390")
    assert page.problems == []


def test_the_ownership_additions_use_neutral_wording_and_the_house_palette(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    ow = panel(page, "Ownership")
    ow.locator("details.ow-sec").first.locator("summary").click()
    text = ow.inner_text()
    assert not BANNED.search(text), BANNED.search(text)
    css = ow.evaluate("""p => { const q = s => getComputedStyle(p.querySelector(s));
        return { dot: getComputedStyle(p.querySelector('.ow-d.up'), '::before').backgroundColor, down: getComputedStyle(p.querySelector('.ow-d.down'), '::before').backgroundColor,
                 pill: q('.ow-d').backgroundColor, h4: q('.ow-grp h4').fontFamily, pc: q('.ow-pc').color, hero: q('.blk-sum .v').fontFamily }; }""")
    assert css["dot"] == "rgb(6, 54, 49)" and css["down"] == "rgb(164, 84, 63)" and css["pill"] == "rgb(244, 238, 230)"
    assert "Instrument Serif" in css["h4"] and css["pc"] == "rgb(6, 54, 49)" and "Instrument Serif" in css["hero"]
