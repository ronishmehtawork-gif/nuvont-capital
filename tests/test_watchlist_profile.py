"""Company profile numbers read from a Screener page: book value, dividend yield, face value, shareholding, balance sheet and cash flow.

Pure parser tests on markup shaped like the live pages (row labels, units and layout as read on a non-bank and on a PSU bank, 3 Dec 2026).
Every company and figure is invented. The written "About" text is never read: a hostile paragraph sits in the fixture to prove it."""
from __future__ import annotations

import json

import pytest

from radar import watchlist_profile as wp
from tests.screener_pages import (BANK_BALANCE_ROWS, BALANCE_ROWS, CASH_ROWS, PERIODS_B, SHARE_Q_ROWS, balance_html, cash_html, profile_html,
                                  shareholding_html, results_html, company_info)
from tests.test_watchlist_filings import num, ratio, screener_html

NOW = "2026-12-03T12:00:00+00:00"


def page(extra: str, bank: bool = False) -> str:
    return screener_html().replace("</body>", company_info(1) + results_html() + extra + "</body>")


def test_the_three_top_figures_are_read():
    got = wp.parse_profile(page(""))
    assert (got["book_value"], got["dividend_yield_pct"], got["face_value"]) == (620.0, 0.41, 10.0)


def test_a_non_bank_page_gives_funding_lines_cash_flow_and_both_shareholding_tables():
    got = wp.parse_profile(page(profile_html()))
    assert got["balance"]["p"] == PERIODS_B and list(got["balance"]["r"]) == [
        "Equity Capital", "Reserves", "Borrowings", "Other Liabilities", "Total Liabilities", "Fixed Assets", "CWIP", "Investments", "Other Assets", "Total Assets"], "both sides of the sheet, in the page's order"
    assert got["balance"]["r"]["Reserves"] == [70875.0, 80100.5, 90200.0, 95000.0] and got["balance"]["r"]["Borrowings"] == [245.0, 300.0, 358.0, 310.0]
    assert got["cashflow"]["p"] == ["Mar 2024", "Mar 2025", "Mar 2026"]
    assert got["cashflow"]["r"] == {"Operating": [19109.0, 20500.0, 22000.0], "Investing": [-5010.0, -4000.0, -3500.0],
                                    "Financing": [-9666.0, -12000.0, -15000.0], "Net Cash Flow": [4433.0, 4500.0, 3500.0]}
    sh = got["shareholding"]
    assert sh["q"]["p"] == ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"] and sh["y"]["p"] == ["Mar 2024", "Mar 2025", "Mar 2026"]
    assert list(sh["q"]["r"]) == ["Promoters", "FIIs", "DIIs", "Government", "Public", "No. of Shareholders"]
    assert sh["q"]["r"]["Promoters"] == [72.41, 72.41, 72.41, 72.35]
    assert sh["q"]["r"]["No. of Shareholders"] == [2336016, 2300000, 2250000, 2203209], "Indian digit grouping read as one whole number"
    assert all(isinstance(v, int) for v in sh["q"]["r"]["No. of Shareholders"])
    assert sh["y"]["r"]["No. of Shareholders"][0] == 637799


def test_a_bank_page_keeps_deposits_and_borrowing_in_crore():
    got = wp.parse_profile(page(profile_html(bank=True)))
    assert list(got["balance"]["r"]) == ["Equity Capital", "Reserves", "Deposits", "Borrowing", "Other Liabilities", "Total Liabilities", "Fixed Assets", "Investments", "Total Assets"]
    assert got["balance"]["r"]["Deposits"][-1] == 6347305.0 and got["balance"]["r"]["Borrowing"][-1] == 741291.0 and "Borrowings" not in got["balance"]["r"]


def test_the_written_about_text_never_comes_through():
    got = wp.parse_profile(page(profile_html()))
    blob = json.dumps(got).lower()
    assert "about" not in blob and "ignore earlier" not in blob and "invented things" not in blob and "buy" not in blob
    full = wp.parse_page(page(profile_html()))
    assert "about" not in json.dumps(full, default=str).lower() and "invented things" not in json.dumps(full, default=str)


def test_rows_that_are_not_wanted_are_left_out_and_the_asset_side_is_kept():
    got = wp.parse_profile(page(profile_html()))
    for kept in ("Other Liabilities", "Fixed Assets", "CWIP", "Investments", "Other Assets", "Total Assets"):
        assert kept in got["balance"]["r"], "the asset side and the other liabilities are kept for the Balance Sheet tab"
    assert "Free Cash Flow" not in got["cashflow"]["r"] and not any("CFO" in k for k in got["cashflow"]["r"])


def test_lakh_and_thousand_units_become_crore_but_per_cent_and_counts_stay_as_printed():
    html = page(balance_html(sub="Consolidated Figures in Rs. Lakhs") + cash_html(sub="Figures in Rs. Thousands") + shareholding_html())
    got = wp.parse_profile(html)
    assert got["balance"]["r"]["Equity Capital"][0] == 1.96, "196 lakh is 1.96 crore"
    assert got["cashflow"]["r"]["Operating"][0] == pytest.approx(1.91, abs=0.01), "19,109 thousand is 1.91 crore"
    assert got["shareholding"]["q"]["r"]["Promoters"][0] == 72.41 and got["shareholding"]["q"]["r"]["No. of Shareholders"][0] == 2336016


def test_only_the_latest_periods_are_kept():
    many = [f"{m} {y}" for y in range(2010, 2027) for m in ("Mar",)]       # 17 yearly periods
    rows = [("Equity Capital", [str(100 + i) for i in range(17)], False), ("Reserves", [str(1000 + i) for i in range(17)], False)]
    got = wp.parse_profile(page(balance_html(rows, many)))
    assert got["balance"]["p"] == many[-8:] and got["balance"]["r"]["Equity Capital"] == [float(100 + i) for i in range(9, 17)]
    q = [(f"{m} {y}") for y in range(2020, 2027) for m in ("Mar", "Jun", "Sep", "Dec")][:24]
    prom = ("Promoters", ["70%"] * 24, True)
    got = wp.parse_profile(page(shareholding_html(quarterly=[prom], q_periods=q)))
    assert got["shareholding"]["q"]["p"] == q[-12:] and len(got["shareholding"]["q"]["r"]["Promoters"]) == 12


def test_impossible_figures_are_left_blank_not_guessed():
    rows = [("Promoters", ["72.41%", "172.5%", "-3%", "72.0%"], True), ("FIIs", ["", "", "", ""], True), ("No. of Shareholders", ["100", "-5", "2,00,000", "x"], False)]
    got = wp.parse_profile(page(shareholding_html(quarterly=rows)))
    assert got["shareholding"]["q"]["r"]["Promoters"] == [72.41, None, None, 72.0] and "FIIs" not in got["shareholding"]["q"]["r"], "an empty row is not kept"
    assert got["shareholding"]["q"]["r"]["No. of Shareholders"] == [100, None, 200000, None]
    huge = [("Equity Capital", ["196", "5e12", "9,999,999,999,999", "196"], False), ("Reserves", ["1", "2", "3", "4"], False)]
    got = wp.parse_profile(page(balance_html(huge)))
    assert got["balance"]["r"]["Equity Capital"] == [196.0, None, None, 196.0]


def test_a_page_with_none_of_it_gives_nothing_and_never_breaks():
    assert wp.parse_profile("") == {} and wp.parse_profile("<html>login</html>") == {} and wp.parse_profile(None) == {}
    bare = screener_html(ratios=[ratio("Market Cap", f"₹ {num('1')} Cr."), ratio("Current Price", f"₹ {num('2')}"), ratio("Stock P/E", num("3"))])
    assert wp.parse_profile(bare) == {}, "no book value, yield or face value on the page: nothing is invented"
    only = wp.parse_profile(page(balance_html()))
    assert set(only) >= {"balance"} and "shareholding" not in only and "cashflow" not in only


def test_a_shareholding_section_without_tab_wrappers_is_read_by_order():
    got = wp.parse_profile(page(shareholding_html(wrappers=False)))
    assert got["shareholding"]["q"]["p"][0] == "Dec 2025" and got["shareholding"]["y"]["p"][0] == "Mar 2024"


def test_hostile_markup_in_a_label_or_a_cell_is_just_ignored():
    rows = [('<img src=x onerror="1">Promoters', ["1%"] * 4, True), ("Promoters", ["<script>alert(1)</script>72%", "72%", "72%", "72%"], True), ("Public", ["5%"] * 4, True)]
    got = wp.parse_profile(page(shareholding_html(quarterly=rows)))
    assert got["shareholding"]["q"]["r"]["Promoters"] == [None, 72.0, 72.0, 72.0] or got["shareholding"]["q"]["r"]["Promoters"][1:] == [72.0, 72.0, 72.0]
    assert "script" not in json.dumps(got).lower() and "onerror" not in json.dumps(got).lower()


def test_a_period_head_that_is_not_a_period_gives_no_table():
    got = wp.parse_profile(page(balance_html(periods=["Mar 2024", "Mar 2025", "weird", "Sep 2026"])))
    assert "balance" not in got, "one odd head costs the table, as with the results tables"


def test_the_row_sends_only_what_was_found_and_never_the_results_columns():
    got = wp.parse_profile(page(balance_html()))
    row = wp.profile_row("ABC", got, NOW)
    assert row["ticker"] == "ABC" and row["profile_fetched_at"] == NOW and "balance" in row and "book_value" in row
    assert not ({"quarterly", "annual", "fetched_at", "about"} & set(row)) and "shareholding" not in row and "cashflow" not in row
    assert wp.profile_row("ABC", {}, NOW) is None and wp.profile_row("ABC", None, NOW) is None


def test_the_ordinary_page_parse_still_gives_everything_it_gave_before():
    full = wp.parse_page(page(profile_html()))
    assert full["recognised"] and full["company_id"] == 1 and full["results"]["quarterly"] and full["profile"]["balance"]
