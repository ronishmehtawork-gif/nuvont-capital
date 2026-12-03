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
LABELS = "#work table.fintab tbody th"
HEADS = "#work table.fintab thead th"


def texts(page, sel):
    return page.eval_on_selector_all(sel, "els => els.map(e => e.textContent)")


# ----- the tab ---------------------------------------------------------------------------------------------------------------------

def test_results_offer_quarterly_annual_and_balance_sheet_in_that_order(open_page):
    page, _ = open_page()
    open_company(page, "DEMOFORGE")
    assert list(chip_state(page, "Results period")) == ["Quarterly", "Annual", "Balance Sheet"]
    assert chip_state(page, "Results period")["Quarterly"][0] == "true", "it still opens on the latest quarters"


def test_a_company_balance_sheet_shows_its_four_lines_in_crore_in_the_same_scrolling_table(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    assert chip_state(page, "Results period")["Balance Sheet"][0] == "true"
    assert texts(page, LABELS) == ["Equity Capital", "Reserves", "Borrowings", "Total Liabilities"]
    assert texts(page, HEADS) == ["", "Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"]
    assert texts(page, CELLS.format(n=1)) == ["48.00"] * 4, "a row that never reaches 100 keeps its paise"
    assert texts(page, CELLS.format(n=2)) == ["610", "691", "780", "830"], "a row that reaches 100 shows whole crores, every cell alike"
    assert texts(page, CELLS.format(n=3)) == ["45.00", "60.50", "52.00", "48.00"]
    assert texts(page, CELLS.format(n=4)) == ["1,100", "1,250", "1,390", "1,450"], "Indian grouping, thousands separated"
    text = page.inner_text("#work")
    assert "₹ crore" in text and "lakh" not in text.lower()
    assert page.locator("#work .res-wrap").first.get_attribute("role") == "region"
    assert "Balance Sheet, scroll sideways" in page.locator("#work .res-wrap").first.get_attribute("aria-label")
    assert page.eval_on_selector("#work .res-wrap", "e => e.scrollLeft >= 0 && e.tabIndex === 0")
    assert "Annual balance sheet" in text and "Deposits and Borrowing" in text
    assert [r for r in be.log if r["method"] != "GET" and "/auth/" not in r["path"]] == [], "reading only"
    assert page.problems == []


def test_a_bank_balance_sheet_shows_deposits_and_borrowing(open_page):
    page, _ = open_page()
    open_company(page, "DEMOBANK")
    page.click(TABS)
    assert texts(page, LABELS) == ["Equity Capital", "Reserves", "Deposits", "Borrowing", "Total Liabilities"]
    assert texts(page, CELLS.format(n=3)) == ["62,000", "66,000", "69,000"]
    assert texts(page, CELLS.format(n=4)) == ["9,001", "9,500", "9,800"], "9,000.5 shows as whole crores like its row"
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
            "<script>alert(1)</script>": [1, 2], "Other Liabilities": [5, 6], "Borrowings": [3]}}
    page, _ = open_page(setup=hostile)
    open_company(page, "DEMOFORGE")
    page.click(TABS)
    assert texts(page, LABELS) == ["Equity Capital", "Reserves"], "unknown lines and a line of the wrong length are left out"
    assert texts(page, HEADS) == ["", "Mar 2025", "<b>Mar 2026</b>"], "shown as text"
    assert texts(page, CELLS.format(n=1))[1] == "—", "a figure that is not a number is a dash"
    assert page.locator("#co-results img, #co-results script, #co-results b").count() == 0
    assert page.problems == []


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
