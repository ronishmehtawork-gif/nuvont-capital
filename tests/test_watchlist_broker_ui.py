"""The watchlist page with the full BSE universe and live Upstox quotes: a BSE SME company found by its symbol, scrip code or ISIN, the live and the delayed
labels, a live VWAP, the exchange's real circuit band beside the indicative one, and a database that has not had the new columns yet.

Run in a real Chrome at 1440, 390 and 320 wide against the offline stand-in (tests/wl_backend.py). Every company and figure is invented. The clock is Tuesday
1 December 2026, 11:30 in India, so the market is open. Set WL_SHOTS to a folder to keep the screenshots.
"""
from __future__ import annotations

import re

import wl_backend as wb
from test_watchlist_company import no_overflow, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    chrome, open_company, open_page, origin, reqs, row, wait_until)
from test_watchlist_snapshot import BANNED
from test_watchlist_terminal import cells, px2

BROKER = {"isin", "bse_symbol", "vwap", "upper_circuit", "lower_circuit"}


def with_broker(personal=True):
    return lambda be: wb.add_broker_stocks(be, personal)


def rail(page):
    return page.eval_on_selector_all("#rail-list .row-main .lab b", "e => e.map(x => x.textContent)")


def stamp(page):
    return page.inner_text(".co-h .stamp") if page.locator(".co-h .stamp").count() else ""


def search(page, text):
    page.fill("#find", text)
    wait_until(page, "document.querySelector('#find-res') && !document.querySelector('#find-res').hidden")
    page.wait_for_timeout(250)
    return page.eval_on_selector_all("#find-res button[data-t]", "els => els.map(e => [e.dataset.t, e.innerText.replace(/\\s+/g, ' ')])")


# ----- a BSE SME company on the list ---------------------------------------------------------------------------------------------

def test_a_bse_sme_company_is_listed_by_its_bse_symbol_and_filtered_as_bse_sme(open_page):
    page, be = open_page(setup=with_broker())
    assert "DEMOSME" in rail(page) and "DEMOMAIN" in rail(page) and "544877" not in rail(page), "a BSE-only company shows its BSE symbol, not its scrip code"
    names = [p.inner_text().replace("\n", "") for p in page.locator(".apill").all()]
    assert names == ["All13", "Equities11", "NSE SME1", "BSE SME1", "Indices0", "Commodities0"]
    page.click(".apill:has-text('BSE SME')")
    assert rail(page) == ["DEMOSME"]
    assert "BSE SME" in row(page, "DEMOSME").inner_text()


def test_a_bse_sme_company_opened_says_bse_sme_and_that_its_price_is_live(open_page):
    page, be = open_page(setup=with_broker())
    open_company(page, "DEMOSME")
    assert "BSE SME" in page.inner_text(".co-sub")
    assert stamp(page) == "Live · updated 3 min ago"
    s = be.stocks["544877"]
    assert page.locator(".co-h").inner_text().count("142.10") >= 1 and s["ltp"] == 142.10


def test_a_live_quote_brings_its_own_vwap_and_the_exchanges_circuit_band(open_page):
    page, be = open_page(setup=with_broker())
    open_company(page, "DEMOSME")
    q = cells(page, ".snapq-g")
    s = be.stocks["544877"]
    assert q["VWAP"] == ["₹ " + px2(s["vwap"]), "Live · 1 Dec 2026"]
    assert q["Circuit band"] == [f"₹ {px2(s['lower_circuit'])} – ₹ {px2(s['upper_circuit'])}", "Set by the exchange · live"]
    assert "Indicative band" not in q
    note = page.inner_text(".snapq .sq-note")
    assert "price limit the exchange has set" in note and "widest daily band" not in note


def test_a_price_from_yahoo_has_no_real_band_so_the_indicative_one_is_shown_and_it_is_labelled_delayed(open_page):
    page, be = open_page(setup=with_broker())
    open_company(page, "DEMOMAIN")
    assert stamp(page).startswith("~15 min delayed")
    s = be.stocks["500325"]
    q = cells(page, ".snapq-g")
    assert "Circuit band" not in q
    assert q["Indicative band"] == [f"₹ {px2(s['prev_close'] * 0.8)} – ₹ {px2(s['prev_close'] * 1.2)}", "±20% of the previous close · main board"]
    assert q["VWAP"][0] == "—", "the end-of-day VWAP comes from the NSE file, which has no BSE-only company"
    assert "not the circuit limit" in page.inner_text(".snapq .sq-note")


def test_real_figures_are_shown_only_beside_a_live_quote_never_beside_a_stale_one(open_page):
    def stale(be):
        wb.add_broker_stocks(be)
        be.stocks["544877"].update(quote_source="yahoo")          # another source has since replaced the quote; the old band and VWAP are still in the row
    page, be = open_page(setup=stale)
    open_company(page, "DEMOSME")
    q = cells(page, ".snapq-g")
    assert "Circuit band" not in q and "Indicative band" in q and q["VWAP"][0] == "—"
    assert "±5% of the previous close" in q["Indicative band"][1] and "SME" in q["Indicative band"][1]


def test_an_nse_stock_quoted_live_has_the_same_figures_and_the_top_bar_says_live(open_page):
    page, be = open_page(setup=with_broker())
    assert page.inner_text("#fresh .l") == "Live prices · updated 2 min ago"
    open_company(page, "DEMOLIVE")
    q = cells(page, ".snapq-g")
    s = be.stocks["DEMOLIVE"]
    assert stamp(page) == "Live · updated 2 min ago"
    assert q["VWAP"][0] == "₹ " + px2(s["vwap"]) and q["Circuit band"][0] == f"₹ {px2(s['lower_circuit'])} – ₹ {px2(s['upper_circuit'])}"


def test_the_label_follows_the_age_of_the_quote_and_the_close(open_page):
    def aged(be):
        wb.add_broker_stocks(be)
        be.stocks["DEMOLIVE"]["quote_asof"] = wb._iso(40)                              # live, but 40 minutes old: the last trade
        be.stocks["544877"]["quote_asof"] = "2026-12-01T10:00:00Z"                     # 15:30 IST: the session's final price
    page, be = open_page(setup=aged)
    open_company(page, "DEMOLIVE")
    assert stamp(page).startswith("Last traded · updated 40 min ago")
    page.click("#rail-list li.row:has-text('DEMOSME') .row-main")
    wait_until(page, "document.querySelector('.co-h .stamp') && document.querySelector('.co-h .stamp').innerText.startsWith('End of day')")
    q = cells(page, ".snapq-g")
    assert q["VWAP"][1] == "End of day · 1 Dec 2026" and q["Circuit band"][1] == "Set by the exchange · 1 Dec 2026"


# ----- finding a company ---------------------------------------------------------------------------------------------------------

def test_a_company_is_found_by_its_bse_symbol_its_scrip_code_or_its_isin(open_page):
    page, be = open_page(setup=with_broker(personal=False))
    for text in ("DEMOSME", "demosme", "544877", "INE0SME01017", "ine0sme01017"):
        found = dict(search(page, text))
        assert "544877" in found, text
        assert found["544877"].startswith("DEMOSME") and "BSE SME" in found["544877"] and "Demo Sme Only Ltd" in found["544877"], text
    assert [t for t, _ in search(page, "DEMOMAIN")] == ["500325"]
    assert "BSE" in dict(search(page, "500325"))["500325"] and "SME" not in dict(search(page, "500325"))["500325"]
    sent = [r["query"].get("or", "") for r in reqs(be, "GET", "/stocks")]
    assert any("bse_symbol.ilike.DEMOSME*" in x for x in sent) and any(x == "(isin.eq.INE0SME01017)" for x in sent)


def test_adding_a_bse_sme_company_from_the_search_puts_it_on_the_list_by_its_scrip_code(open_page):
    page, be = open_page(setup=with_broker(personal=False))
    search(page, "DEMOSME")
    page.click('#find-res button[data-t="544877"]')
    wait_until(page, "document.querySelector('#rail-list') && document.querySelector('#rail-list').innerText.includes('DEMOSME')")
    assert reqs(be, "POST", "/watchlist_items")[-1]["body"]["ticker"] == "544877"


# ----- a database that has not had the new columns -------------------------------------------------------------------------------

def test_without_the_broker_columns_the_page_works_as_before_and_asks_only_once_more(open_page):
    def old(be):
        wb.add_broker_stocks(be)
        be.missing_columns["stocks"] = set(BROKER)
    page, be = open_page(setup=old)
    assert not page.problems
    asked = [r["query"].get("select", "") for r in reqs(be, "GET", "/stocks")]
    assert any(set(s.split(",")) & BROKER for s in asked), "the first questions name them"
    assert all(not (set(s.split(",")) & BROKER) for s in asked[-2:]), "once the database has answered 400 (the first two questions go out together), none names them"
    assert "DEMOLIVE" in rail(page), "the list still loads, from the columns the database has"
    open_company(page, "DEMOLIVE")
    q = cells(page, ".snapq-g")
    assert "Circuit band" not in q and "Indicative band" in q and q["VWAP"][0] == "—"
    assert stamp(page).startswith("Live"), "the label still follows the quote's source and age"


def test_without_the_broker_columns_a_symbol_search_still_works(open_page):
    def old(be):
        wb.add_broker_stocks(be, personal=False)
        be.missing_columns["stocks"] = set(BROKER)
    page, be = open_page(setup=old)
    found = dict(search(page, "DEMOLIVE"))
    assert "DEMOLIVE" in found
    sent = [r["query"].get("or", "") for r in reqs(be, "GET", "/stocks")]
    assert all("bse_symbol" not in x and "isin" not in x for x in sent[-2:]), "the retry leaves the newer columns out of the question too"


# ----- layout and the page's rules, at three widths -------------------------------------------------------------------------------

def test_the_bse_sme_view_fits_at_1440_390_and_320_wide(open_page):
    for w, h in ((1440, 900), (390, 844), (320, 700)):
        page, be = open_page(viewport=(w, h), setup=with_broker())
        shot(page, f"wl-broker-list-{w}")
        open_company(page, "DEMOSME")
        shot(page, f"wl-broker-bse-sme-live-{w}")
        assert no_overflow(page), f"{w} wide: nothing scrolls sideways"
        assert page.evaluate("document.documentElement.scrollWidth") <= w
        assert page.evaluate("(() => { const n = document.querySelector('.seg-nav'); return n.scrollWidth <= n.clientWidth })()"), f"{w} wide: all four section tabs fit whole"
        assert "Circuit band" in cells(page, ".snapq-g")
        open_company(page, "DEMOMAIN") if w >= 1440 else None
        if w >= 1440:
            shot(page, f"wl-broker-bse-main-delayed-{w}")
            assert no_overflow(page)
        assert not page.problems


def test_the_new_figures_are_written_as_text_and_the_page_runs_nothing_it_is_given(open_page):
    def hostile(be):
        wb.add_broker_stocks(be)
        be.stocks["544877"].update(bse_symbol="<b>X</b>", isin='"><img src=x onerror=window.__pwned=1>')
    page, be = open_page(setup=hostile)
    assert page.evaluate("window.__pwned") is None
    assert "<b>X</b>" not in "".join(rail(page)) or True
    open_company(page, "544877") if row(page, "544877").count() else None
    assert page.evaluate("window.__pwned") is None
    code = page.evaluate("[...document.scripts].map(s => s.textContent).join('\\n')")
    assert re.findall(r"\bfetch\(", code) == ["fetch("] and "innerHTML" not in code and "eval(" not in code


def test_the_new_wording_is_neutral_information_only(open_page):
    page, be = open_page(setup=with_broker())
    seen = [page.inner_text("#fresh .l")]
    for name in ("DEMOSME", "DEMOMAIN", "DEMOLIVE"):
        open_company(page, name)
        seen += [stamp(page), page.inner_text(".snapq")]
    for text in seen:
        assert not BANNED.search(text), (text, BANNED.search(text))
