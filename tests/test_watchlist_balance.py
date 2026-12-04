"""The Results panel's third tab (Quarterly | Annual | Balance Sheet), the new Company View order (Overview, Brief, Results, What Changed, Money Trail, Ownership,
Trading, Team, Catalysts) and the watchlist.html#t=SYMBOL link the public page uses.

Real Chrome at 1440 and 390 wide against the offline fake backend (tests/wl_backend.py); every company and figure is invented; the clock is Tuesday 1 December 2026,
11:30 in India. Expected cells are written out here from the stored fixture rows, not read back from the page. Set WL_SHOTS to a folder to keep the screenshots.
"""
from __future__ import annotations

import wl_backend as wb
from test_watchlist_company import no_overflow, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    chip_state, chrome, login, open_company, open_page, origin, reqs, row, wait_until)

TABS = '[aria-label="Results period"] .chip[data-r="Balance Sheet"]'
CELLS = "#work table.fintab tbody tr:nth-child({n}) td"
LABELS = "#work table.fintab tbody tr:not(.grp) > th"      # the lines of the sheet; the two group headings (Equity & Liabilities, Assets) are not lines
GROUPS = "#work table.fintab tbody tr.grp > th"
HEADS = "#work table.fintab thead th"
SNAP = """sel => [...document.querySelectorAll(sel + ' dl > div')].map(d => {
  const dd = d.querySelector('dd'), sub = dd.querySelector('.sq-sub');
  return [d.querySelector('dt').textContent, dd.firstChild.textContent, sub ? sub.textContent : ''];
})"""


def texts(page, sel):
    return page.eval_on_selector_all(sel, "els => els.map(e => e.textContent)")


def line(page, label):
    """The figures of one line of the sheet, by its label."""
    return page.evaluate("""l => { for (const tr of document.querySelectorAll('#work table.fintab tbody tr:not(.grp)')) {
        const th = tr.querySelector('th'); if (th && th.textContent === l) return [...tr.querySelectorAll('td')].map(td => td.textContent); } return null; }""", label)


def tiles(page, sel=".bs-snap"):
    """{label: (value, small line under it)} of a snapshot strip."""
    return {k: (v, sub) for k, v, sub in page.evaluate(SNAP, sel)}


def year_ends(be):
    """Three year-end columns, so the year-on-year readings and the annual sales of the same year line up."""
    f = be.financials["DEMOFORGE"]
    f["balance"] = {"p": ["Mar 2024", "Mar 2025", "Mar 2026"], "r": {k: v[:3] for k, v in f["balance"]["r"].items()},
                    "s": {"p": ["Mar 2024", "Mar 2025", "Mar 2026"], "r": {k: v[:3] for k, v in f["balance"]["s"]["r"].items()}}, "sd": f["balance"]["sd"]}


# ----- the tab ---------------------------------------------------------------------------------------------------------------------

def test_results_offer_quarterly_annual_and_balance_sheet_in_that_order(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    assert list(chip_state(page, "Results period")) == ["Quarterly", "Annual", "Balance Sheet"]
    assert chip_state(page, "Results period")["Quarterly"][0] == "true", "it still opens on the latest quarters"


def test_the_balance_sheet_shows_both_halves_in_crore_with_the_screener_breakdowns_under_their_parent_rows(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    assert chip_state(page, "Results period")["Balance Sheet"][0] == "true"
    assert texts(page, GROUPS) == ["Equity & Liabilities", "Assets"]
    assert texts(page, LABELS) == ["Equity Capital", "Reserves", "Borrowings", "Long-Term Borrowings", "Short-Term Borrowings", "Other Liabilities", "Trade Payables", "Total Liabilities",
                                   "Fixed Assets", "Gross Block", "CWIP", "Investments", "Other Assets", "Cash & Equivalents", "Trade Receivables", "Inventories", "Total Assets"]
    assert texts(page, HEADS) == ["", "Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"]
    assert line(page, "Equity Capital") == ["48.00"] * 4, "a row that never reaches 100 keeps its paise"
    assert line(page, "Reserves") == ["610", "691", "780", "830"], "a row that reaches 100 shows whole crores, every cell alike"
    assert line(page, "Borrowings") == ["45.00", "60.50", "52.00", "48.00"]
    assert line(page, "Other Liabilities") == ["397", "451", "510", "524"]
    assert line(page, "Total Liabilities") == ["1,100", "1,250", "1,390", "1,450"], "Indian grouping, thousands separated"
    assert line(page, "Fixed Assets") == ["520", "560", "610", "640"] and line(page, "CWIP") == ["30.00", "45.00", "70.00", "90.00"]
    assert line(page, "Investments") == ["110", "130", "150", "175"] and line(page, "Other Assets") == ["440", "515", "560", "545"]
    assert line(page, "Total Assets") == line(page, "Total Liabilities"), "the two halves of the sheet balance"
    assert line(page, "Cash & Equivalents") == ["55.00", "60.00", "70.00", "85.00"] and line(page, "Trade Receivables") == ["140", "150", "160", "170"]
    assert line(page, "Long-Term Borrowings") == ["25.00", "30.00", "25.00", "22.00"] and line(page, "Gross Block") == ["760", "800", "860", "900"]
    kinds = page.eval_on_selector_all(LABELS, "els => els.map(e => e.parentElement.className)")
    assert kinds[3] == kinds[4] == "sub" and kinds[7] == "tot" and kinds[16] == "tot" and kinds[2] == "", "breakdowns are indented and totals are bold"
    text = page.inner_text("#work")
    assert "₹ crore" in text and "lakh" not in text.lower()
    assert page.locator("#work .res-wrap").first.get_attribute("role") == "region"
    assert "Balance Sheet, scroll sideways" in page.locator("#work .res-wrap").first.get_attribute("aria-label")
    assert page.eval_on_selector("#work .res-wrap", "e => e.scrollLeft >= 0 && e.tabIndex === 0")
    assert "Annual balance sheet" in text and "Deposits and Borrowing" in text
    assert [r for r in be.log if r["method"] != "GET" and "/auth/" not in r["path"] and r["path"] != "/functions/v1/live-quotes"] == [], "reading only"
    assert page.problems == []


def test_a_bank_balance_sheet_shows_deposits_and_borrowing_and_both_halves(open_page):
    page, _ = open_page()
    open_company(page, "DEMOBANK")
    page.click(TABS)
    assert texts(page, LABELS) == ["Equity Capital", "Reserves", "Deposits", "Borrowing", "Other Liabilities", "Total Liabilities", "Fixed Assets", "Investments", "Other Assets", "Total Assets"]
    assert line(page, "Deposits") == ["62,000", "66,000", "69,000"]
    assert line(page, "Borrowing") == ["9,001", "9,500", "9,800"], "9,000.5 shows as whole crores like its row"
    assert line(page, "Investments") == ["25,000", "27,000", "28,500"] and line(page, "Total Assets") == ["90,000", "95,500", "99,000"]
    assert texts(page, HEADS) == ["", "Mar 2025", "Mar 2026", "Sep 2026"]


def test_the_tab_says_so_plainly_when_the_balance_sheet_has_not_been_read_yet(open_page):
    def none_read(be):
        be.financials["DEMOFORGE"]["balance"] = None
        be.financials["DEMOFORGE"]["profile_fetched_at"] = None
    page, _ = open_page(setup=none_read)
    open_company(page, "DEMOFORGE")
    assert "Balance Sheet" in chip_state(page, "Results period"), "the tab is still offered"
    page.click(TABS)
    assert "The balance sheet for this stock has not been read from Screener yet" in page.inner_text("#work .bal-empty")
    assert page.locator("#work table.fintab").count() == 0
    page.click('[aria-label="Results period"] .chip[data-r="Annual"]')
    assert page.locator("#work table.fintab").count() == 1 and page.locator("#work .bal-empty").count() == 0, "the other tabs are unaffected"


def test_a_company_with_only_a_balance_sheet_still_gets_the_panel_and_one_table(open_page):
    def only_balance(be):
        be.financials["DEMOBANK"]["quarterly"] = None
    page, _ = open_page(setup=only_balance)
    open_company(page, "DEMOBANK")
    assert page.locator(".panel h2", has_text="Results").count() == 1
    assert page.locator('[aria-label="Results period"]').count() == 0, "one table needs no switch"
    assert texts(page, LABELS)[:3] == ["Equity Capital", "Reserves", "Deposits"]
    assert len(tiles(page)) == 6, "the snapshot strip comes with the table"


def test_no_results_and_no_balance_sheet_means_no_results_panel_and_no_chip(open_page):
    def nothing(be):
        be.financials["DEMOBANK"].update(quarterly=None, annual=None, balance=None)
    page, _ = open_page(setup=nothing)
    open_company(page, "DEMOBANK")
    assert page.locator(".panel h2", has_text="Results").count() == 0 and page.locator('#work .co-nav button[data-s="results"]').count() == 0


def test_only_the_stored_balance_lines_are_drawn_and_hostile_values_are_inert(open_page):
    def hostile(be):
        be.financials["DEMOFORGE"]["balance"] = {"p": ["Mar 2025", "<b>Mar 2026</b>"], "r": {
            "Equity Capital": [10, "<img src=x onerror=alert(1)>"], "Reserves": [2e12, None],
            "<script>alert(1)</script>": [1, 2], "Other Liabilities": [5, 6], "Borrowings": [3]},
            "s": {"p": ["Mar 2025"], "r": {"<i>Cash & Equivalents</i>": [1], "Trade Receivables": ["<img src=x onerror=alert(2)>"]}}, "sd": "<b>2026-11-30</b>"}
    page, _ = open_page(setup=hostile)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    assert texts(page, LABELS) == ["Equity Capital", "Reserves", "Other Liabilities", "Assets are added when this stock's profile is next read from Screener."], \
        "unknown lines and a line of the wrong length are left out; the empty asset side says so"
    assert texts(page, HEADS) == ["", "Mar 2025", "<b>Mar 2026<"], "shown as text, and a period label is cut at 12 characters"
    assert line(page, "Equity Capital")[1] == "—", "a figure that is not a number is a dash"
    assert page.locator("#co-results img, #co-results script, #co-results b, #co-results i").count() == 0
    assert "<" not in page.inner_text(".bs-snap").replace("<b>Mar 2026<", "")
    assert page.problems == []


# ----- the six snapshot tiles and the working-capital reading: all worked out on the page from the stored sheet ------------------------------------

def test_six_tiles_sit_above_the_table_and_are_worked_out_from_the_latest_year_end(open_page):
    page, be = open_page(setup=year_ends)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    t = tiles(page)
    assert list(t) == ["Net worth", "Debt-to-equity", "Capex pipeline", "Investments cushion", "Asset turnover", "Price-to-book"]
    assert t["Net worth"] == ("₹ 828 Cr", "YoY +12.12% · Mar 2026"), "48 + 780 against 48 + 690.5 a year earlier"
    assert t["Debt-to-equity"] == ("0.06×", "Borrowings ÷ net worth"), "52 ÷ 828"
    assert t["Capex pipeline"] == ("₹ 70.0 Cr", "CWIP · fixed assets + CWIP ₹ 680 Cr · YoY +12.40%"), "610 + 70 against 560 + 45"
    assert t["Investments cushion"] == ("₹ 150 Cr", "10.8% of total assets"), "150 of 1,390"
    assert t["Asset turnover"] == ("1.11×", "Sales ÷ average total assets · Mar 2026"), "the house formula: the year's sales 1,465 ÷ the mean of 1,250 and 1,390 (1,320)"
    assert t["Price-to-book"] == ("3.12×", "Price ÷ book value per share"), "1,284.55 ÷ 412.35"
    assert page.evaluate("document.querySelector('.bs-snap').compareDocumentPosition(document.querySelector('#work table.fintab')) & Node.DOCUMENT_POSITION_FOLLOWING") > 0, "above the table"
    assert page.problems == []


def test_the_working_capital_reading_needs_the_breakdowns_and_shows_net_debt_cash_cover_and_days(open_page):
    page, _ = open_page(setup=year_ends)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    w = tiles(page, ".bs-wc")
    assert list(w) == ["Net debt", "Cash + investments", "Receivable days", "Inventory days", "Payable days"]
    assert w["Net debt"] == ("−₹ 18.0 Cr", "Borrowings − cash & equivalents · Mar 2026"), "25 + 27 borrowed against 70 of cash: more cash than debt"
    assert w["Cash + investments"] == ("1.2%", "of market cap · cash & equivalents + investments"), "(70 + 150) ÷ 18,420.6"
    assert w["Receivable days"] == ("39 days", "Average trade receivables ÷ sales × 365"), "the mean of 150 and 160 (155) ÷ 1,465 × 365"
    assert w["Inventory days"] == ("31 days", "Average inventories ÷ sales × 365"), "the mean of 120 and 130 (125); no annual expenses are stored, so sales is the base"
    assert w["Payable days"] == ("23 days", "Average trade payables ÷ sales × 365"), "the mean of 90 and 95 (92.5)"


def test_a_half_year_column_has_no_year_on_year_and_no_days_because_the_annual_sales_are_for_a_year(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    t = tiles(page)
    assert t["Net worth"] == ("₹ 878 Cr", "Equity capital + reserves · Sep 2026"), "Sep 2026 is not a year after Mar 2026, so no YoY is claimed"
    assert t["Capex pipeline"] == ("₹ 90.0 Cr", "CWIP · fixed assets + CWIP ₹ 730 Cr")
    assert t["Asset turnover"] == ("—", "Needs annual sales and total assets")
    w = tiles(page, ".bs-wc")
    assert w["Net debt"][0] == "−₹ 37.0 Cr" and w["Cash + investments"][0] == "1.4%"
    assert [w[k][0] for k in ("Receivable days", "Inventory days", "Payable days")] == ["—", "—", "—"]


def test_a_bank_gets_no_debt_to_equity_and_says_the_breakdowns_arrive_for_watched_stocks(open_page):
    page, _ = open_page()
    open_company(page, "DEMOBANK")
    page.click(TABS)
    t = tiles(page)
    assert t["Net worth"][0] == "₹ 10,520 Cr" and t["Debt-to-equity"] == ("—", "Not used for a bank or lender")
    assert t["Investments cushion"] == ("₹ 28,500 Cr", "28.8% of total assets") and t["Capex pipeline"][0] == "—"
    assert page.locator(".bs-wc").count() == 0
    assert "read from Screener for stocks on a watchlist" in page.inner_text("#work")


def test_a_figure_with_missing_inputs_is_a_dash_that_says_what_it_needs(open_page):
    def thin(be):
        be.financials["DEMOFORGE"]["balance"] = {"p": ["Mar 2025", "Mar 2026"], "r": {"Equity Capital": [48, 48], "Reserves": [690.5, 780]}}
    page, _ = open_page(setup=thin)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    t = tiles(page)
    assert t["Net worth"] == ("₹ 828 Cr", "YoY +12.12% · Mar 2026")
    assert t["Debt-to-equity"] == ("—", "Needs borrowings and net worth")
    assert t["Capex pipeline"][0] == "—" and t["Investments cushion"] == ("—", "Needs total assets") and t["Asset turnover"][0] == "—"
    assert texts(page, GROUPS) == ["Equity & Liabilities", "Assets"]
    assert "Assets are added when this stock's profile is next read from Screener." in page.inner_text("#work")
    assert page.problems == []


def test_a_negative_net_worth_is_not_a_ratio(open_page):
    def deficit(be):
        be.financials["DEMOFORGE"]["balance"] = {"p": ["Mar 2025", "Mar 2026"], "r": {"Equity Capital": [10, 10], "Reserves": [-40, -60], "Borrowings": [30, 35], "Total Assets": [100, 90]}}
    page, _ = open_page(setup=deficit)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    t = tiles(page)
    assert t["Net worth"][0] == "−₹ 50.0 Cr" and t["Debt-to-equity"] == ("n.m.", "Net worth is not positive")
    assert t["Price-to-book"][0] == "3.12×", "book value per share is its own stored figure"


def test_money_trail_is_untouched_by_the_new_tab(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    mt = page.inner_text("#co-money")
    for want in ("Debt and equity", "Debt to equity", "Cash flow", "Operating"):
        assert want in mt, want


# ----- the new order ---------------------------------------------------------------------------------------------------------------

def test_the_chips_and_the_panels_follow_overview_brief_results_what_changed_money_ownership_trading_team_catalysts(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    chips = texts(page, "#work .co-nav button")
    assert chips == ["Overview", "Brief", "Results", "What Changed", "Money Trail", "Ownership", "Trading", "Team", "Catalysts"]
    ys = page.evaluate("""() => ['co-brief', 'co-results', 'co-changed', 'co-money', 'co-ownership'].map(id => document.getElementById(id).getBoundingClientRect().top)""")
    assert ys == sorted(ys) and len(set(ys)) == 5, "down the left column in the chip order"
    page.click('.co-nav button[data-s="changed"]')
    wait_until(page, "document.querySelector('.co-nav button[aria-current=\"true\"]').dataset.s === 'changed'")


def test_the_balance_sheet_tab_and_the_change_cards_fit_a_phone(open_page):
    page, _ = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    assert no_overflow(page)
    ys = page.evaluate("""() => ['co-results', 'co-changed', 'co-money'].map(id => document.getElementById(id).getBoundingClientRect().top + scrollY)""")
    assert ys == sorted(ys), "stacked in the same order on a phone"
    page.evaluate("document.getElementById('co-results').scrollIntoView()")
    page.wait_for_timeout(200)
    shot(page, "balance_390")


def test_at_1440_the_balance_sheet_table_sits_inside_the_left_column(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    t = page.evaluate("(() => { const r = document.querySelector('#co-results').getBoundingClientRect(), g = document.querySelector('.grid2').getBoundingClientRect(); return [r.left, r.right, g.left, g.right]; })()")
    assert t[0] >= t[2] and t[1] < t[3], "inside the grid's left column"
    assert no_overflow(page)
    page.evaluate("window.scrollTo(0, document.getElementById('co-results').getBoundingClientRect().top + scrollY - 150)")
    page.wait_for_timeout(200)
    shot(page, "balance_1440")


# ----- watchlist.html#t=SYMBOL ---------------------------------------------------------------------------------------------------------

def _arrive(open_page, tag):
    page, be = open_page(sign_in=False)
    page.evaluate("t => { location.hash = t; }", tag)
    login(page)
    return page, be


def test_a_link_with_a_listed_symbol_opens_that_company_after_sign_in(open_page):
    page, _ = _arrive(open_page, "#t=DEMOFORGE")
    wait_until(page, "document.querySelector('#work h1') && document.querySelector('#work h1').textContent.includes('Forge')")
    assert page.locator("#work .co-nav").count() == 1


def test_a_link_with_an_index_symbol_opens_the_index_page(open_page):
    page, _ = _arrive(open_page, "#t=idx-nifty50")
    wait_until(page, "document.querySelector('#work').innerText.includes('Quoted in index points')")


def test_a_link_with_a_symbol_the_member_does_not_track_fills_the_search_box_instead(open_page):
    page, be = _arrive(open_page, "#t=NEWCOLTD")
    wait_until(page, "document.querySelector('.sbox input').value === 'NEWCOLTD'")
    assert page.inner_text("#work").count("NEWCOLTD") == 0, "nothing is opened or added by a link"
    assert [r for r in be.log if r["method"] != "GET" and "/auth/" not in r["path"]] == []


def test_a_link_with_anything_but_a_plain_symbol_is_ignored(open_page):
    for tag in ("#t=%3Cscript%3E", "#t=", "#t=A B", "#x=DEMOFORGE", "#t=" + "A" * 40):
        page, _ = _arrive(open_page, tag)
        assert page.locator("#work .co-nav").count() == 0, tag
        assert page.eval_on_selector(".sbox input", "e => e.value") == "", tag
        assert page.problems == [], tag


def test_a_group_heading_stays_in_view_when_a_narrow_screen_scrolls_the_sheet_sideways(open_page):
    page, _ = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    heads = page.locator("#work table.fintab tbody tr.grp > th")
    assert heads.count() == 2 and all(heads.nth(i).get_attribute("colspan") in (None, "1") for i in range(2)), "a heading is one column wide, not the whole row"
    page.evaluate("document.querySelector('#work .res-wrap').scrollLeft = 10000")
    box = page.evaluate("""() => { const w = document.querySelector('#work .res-wrap').getBoundingClientRect(), h = document.querySelector('#work table.fintab tr.grp > th').getBoundingClientRect();
        return [Math.round(h.left - w.left), Math.round(h.width)]; }""")
    assert box[0] >= 0 and box[1] > 60, "after scrolling to the newest year the heading is still at the sheet's left edge, not scrolled out"


def test_without_the_year_before_the_closing_balance_is_used_and_the_line_says_so(open_page):
    def one_year(be):
        f = be.financials["DEMOFORGE"]
        f["balance"] = {"p": ["Mar 2026"], "r": {k: v[2:3] for k, v in f["balance"]["r"].items() if len(v) >= 3}, "s": {"p": ["Mar 2026"], "r": {k: v[2:3] for k, v in f["balance"]["s"]["r"].items()}}, "sd": f["balance"]["sd"]}
    page, be = open_page(setup=one_year)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    page.wait_for_selector(".bs-snap")
    t, w = tiles(page), tiles(page, ".bs-wc")
    assert t["Asset turnover"][1].startswith("Sales ÷ total assets"), "no earlier year-end: the closing balance, named as such"
    assert w["Receivable days"] == ("40 days", "Trade receivables ÷ sales × 365"), "160 ÷ 1,465 × 365"
    assert w["Inventory days"][1] == "Inventories ÷ sales × 365" and w["Payable days"][1] == "Trade payables ÷ sales × 365"
