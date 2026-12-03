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
    assert titles.index("Money Trail") == titles.index("Results") + 1 and titles.index("Ownership") == titles.index("Money Trail") + 1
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
    assert [k.replace("\n", " ") for k in keys] == ["Promoters 61.00%", "FIIs 15.10%", "DIIs 11.90%", "Government 0.05%", "Public 11.95%"], "named in words, not colour alone"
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
