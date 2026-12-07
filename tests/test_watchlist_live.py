"""Live prices on the watchlist page: the 20-second round and the instant quote of one company, index or commodity.

Real Chrome against the offline stand-in (tests/wl_backend.py), whose `/functions/v1/live-quotes` answers as the Supabase Edge Function does (its own tests are in
tests/test_live_quotes.py). The browser clock is a controllable one here (`page.clock`), started at a chosen moment in India, so a test moves 20 seconds or an hour in
no time. Every company and figure is invented. Set WL_SHOTS to a folder to keep the screenshots.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

import wl_backend as wb
from test_watchlist_company import no_overflow, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin)
    chrome, login, open_company, origin, reqs, row, wait_until)
from test_watchlist_terminal import vs_prev

def IST(y, mo, d, h, mi):
    """A moment given in India's time (UTC+5:30), as the clock the browser is started at."""
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


TUE_1130 = wb.NOW                       # Tuesday 1 December 2026, 11:30 in India: equities, indices and commodities are all trading
TUE_1700 = IST(2026, 12, 1, 17, 0)      # equities have closed; the MCX evening session is on
TUE_2345 = IST(2026, 12, 1, 23, 45)     # everything has closed
SAT_1130 = IST(2026, 12, 5, 11, 30)     # a Saturday

FORGE = {"ltp": 1290.00, "day_open": 1270.00, "day_high": 1295.50, "day_low": 1268.00, "prev_close": 1262.10, "w52_high": 1650.0, "w52_low": 820.0, "volume": 1950000}


@pytest.fixture
def open_live(chrome, origin):
    made = []

    def make(now=TUE_1130, deployed=True, prices=None, setup=None, viewport=(1440, 900), reason=None):
        be = wb.Backend()
        be.live.update(deployed=deployed, prices=prices if prices is not None else {}, reason=reason, now=now)
        ctx = chrome.new_context(viewport={"width": viewport[0], "height": viewport[1]}, accept_downloads=True)
        made.append(ctx)
        page = ctx.new_page()
        page.problems = []
        page.on("console", lambda m: page.problems.append(m.text) if m.type in ("error", "warning") and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: page.problems.append("PAGEERROR " + str(e)))
        page.clock.install(time=now)      # time flows as usual from `now`; run_for() moves it on at once
        wb.attach(page, be, origin)
        if setup:
            setup(be)
        page.goto(origin + "/watchlist.html")
        login(page)
        return page, be

    yield make
    for c in made:
        c.close()


def rounds(be):
    """The 20-second rounds: every batch question (a GET), as the page asked it."""
    return [c for c in be.live["calls"] if c["method"] == "GET"]


def asks(be):
    """The instant questions about named tickers (a POST), each with the tickers it named."""
    return [c["tickers"] for c in be.live["calls"] if c["method"] == "POST"]


def status(page):
    return page.inner_text("#fresh .l")


def chg(page, ticker):
    return " ".join(row(page, ticker).locator(".chg").inner_text().split())


def advance(page, be, ms):
    """Moves the browser clock on, and the moment the stand-in function answers at with it."""
    be.live["now"] = be.live["now"] + timedelta(milliseconds=ms)
    page.clock.run_for(ms)


def hide(page, hidden=True):
    """Makes the tab look hidden (or showing again) to the page, and tells it, as the browser does."""
    page.evaluate("""h => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => (h ? 'hidden' : 'visible') });
      Object.defineProperty(document, 'hidden', { configurable: true, get: () => h });
      document.dispatchEvent(new Event('visibilitychange'));
    }""", hidden)


# ----- the 20-second round ---------------------------------------------------------------------------------------------------------------

def test_a_signed_in_tab_asks_for_live_quotes_at_once_and_then_every_20_seconds_and_says_how_fresh_they_are(open_live):
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    assert len(rounds(be)) == 1, "one round at sign-in"
    assert re.fullmatch(r"Live · \d+s ago", status(page))
    s = be.stocks["DEMOFORGE"]
    assert chg(page, "DEMOFORGE") == vs_prev(s), "the quote merged into the rail: the last price against the previous close, rupees and per cent together"
    assert chg(page, "DEMOFORGE") == "+₹27.90 (+2.21%)"
    be.live["prices"]["DEMOFORGE"] = {**FORGE, "ltp": 1300.00}
    advance(page, be, 19_000)
    assert len(rounds(be)) == 1, "not before 20 seconds"
    advance(page, be, 2_000)
    wait_until(page, "document.querySelector('#rail-list').innerText.includes('+₹37.90')")
    assert len(rounds(be)) == 2 and chg(page, "DEMOFORGE") == "+₹37.90 (+3.00%)"
    advance(page, be, 20_000)
    page.wait_for_timeout(300)
    assert len(rounds(be)) == 3
    assert page.problems == [] and not be.foreign


def test_the_round_asks_for_the_watched_stocks_the_indices_and_the_commodities_in_one_question(open_live):
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE), "IDX-NIFTY50": {"ltp": 25234.60, "day_open": 25184.20, "day_high": 25260.0, "day_low": 25150.0, "prev_close": 25061.20},
                                 "CMD-GOLD": {"ltp": 2660.0, "day_open": 2650.0, "day_high": 2664.0, "day_low": 2644.0, "prev_close": 2631.9}})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    asked = set(rounds(be)[0]["tickers"])
    assert {"DEMOFORGE", "DEMOPHARMA", "IDX-NIFTY50", "IDX-SENSEX", "CMD-GOLD"} <= asked, "stocks, indices and commodities travel together"
    strip = " ".join(page.inner_text("#strip").split())
    assert "+173.40 (+0.69%)" in strip, "the Nifty 50 on the pinned strip: points and per cent against the previous close"
    assert len([r for r in be.log if r["path"] == "/functions/v1/live-quotes"]) == 1, "one request for all of them"


def test_every_request_carries_the_members_token_and_the_publishable_key_and_no_cookie(open_live):
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    r = [x for x in be.log if x["path"] == "/functions/v1/live-quotes"][0]
    assert (r["auth"] or "").startswith("Bearer ") and r["apikey"] == wb.PUBLISHABLE and r["auth"] != "Bearer " + wb.PUBLISHABLE, "a signed-in member's token, not the public key"
    assert not be.foreign


def test_a_hidden_tab_asks_for_nothing_and_asks_at_once_when_it_shows_again(open_live):
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    hide(page, True)
    n = len(rounds(be))
    advance(page, be, 5 * 60_000)
    assert len(rounds(be)) == n, "nothing is asked while the tab is hidden"
    hide(page, False)
    page.wait_for_timeout(300)
    assert len(rounds(be)) == n + 1, "and a round goes out the moment it shows"


def test_nothing_is_asked_before_sign_in_or_after_sign_out(open_live):
    page, be = open_live()
    page.click("#signout")
    page.wait_for_selector("#login:not([hidden]), #login-form")
    n = len(be.live["calls"])
    advance(page, be, 2 * 60_000)
    assert len(be.live["calls"]) == n, "signed out: the timer is stopped"


# ----- the market clock ----------------------------------------------------------------------------------------------------------------

def test_on_a_saturday_the_page_never_asks_for_the_round(open_live):
    page, be = open_live(now=SAT_1130, prices={"DEMOFORGE": dict(FORGE)})
    advance(page, be, 3 * 60_000)
    assert rounds(be) == []
    assert not status(page).startswith("Live")
    assert chg(page, "DEMOFORGE") == vs_prev(be.stocks["DEMOFORGE"]) and be.stocks["DEMOFORGE"]["ltp"] == 1284.55, "the stored quote stays"


def test_equities_are_asked_for_from_09_15_to_15_30_in_india(open_live):
    page, be = open_live(now=IST(2026, 12, 1, 9, 14), prices={"DEMOFORGE": dict(FORGE)})
    advance(page, be, 40_000)
    assert rounds(be) == [], "09:14:40: the market has not opened"
    advance(page, be, 40_000)
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    assert len(rounds(be)) >= 1, "09:16: it has"
    page, be = open_live(now=IST(2026, 12, 1, 15, 29), prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    n = len(rounds(be))
    advance(page, be, 2 * 60_000)
    assert len(rounds(be)) <= n + 2, "two rounds at most in the last minute and a half"
    n = len(rounds(be))
    advance(page, be, 5 * 60_000)
    assert len(rounds(be)) == n, "after 15:30 nothing more is asked"


def test_the_mcx_evening_is_asked_for_only_while_a_commodity_is_on_screen(open_live):
    gold = {"ltp": 2660.0, "day_open": 2650.0, "day_high": 2664.0, "day_low": 2644.0, "prev_close": 2631.9}
    page, be = open_live(now=TUE_1700, prices={"CMD-GOLD": gold, "DEMOFORGE": dict(FORGE)})
    advance(page, be, 60_000)
    assert rounds(be) == [], "17:00: equities are shut and no commodity is being watched"
    page.click(".switch button:has-text('Key Commodities')")
    advance(page, be, 21_000)
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    assert len(rounds(be)) == 1 and re.fullmatch(r"Live · MCX · \d+s ago", status(page))
    assert chg(page, "Gold") == "+28.10 (+1.07%)", "commodities carry no rupee sign here"
    assert be.stocks["CMD-GOLD"]["ltp"] == 2660.0


def test_the_mcx_session_ends_at_23_30(open_live):
    page, be = open_live(now=TUE_2345, prices={"CMD-GOLD": {"ltp": 2660.0, "day_open": 2650.0, "prev_close": 2631.9}})
    page.click(".switch button:has-text('Key Commodities')")
    advance(page, be, 2 * 60_000)
    assert rounds(be) == []


# ----- when the function is not there, or does not say yes --------------------------------------------------------------------------------

def test_a_function_that_is_not_deployed_leaves_the_stored_quotes_and_is_asked_again_only_every_ten_minutes(open_live):
    page, be = open_live(deployed=False)
    page.wait_for_timeout(300)
    assert len(rounds(be)) == 1, "one try at sign-in"
    advance(page, be, 9 * 60_000)
    assert len(rounds(be)) == 1, "not asked again for ten minutes"
    advance(page, be, 2 * 60_000)
    page.wait_for_timeout(300)
    assert len(rounds(be)) == 2
    assert not status(page).startswith("Live") and chg(page, "DEMOFORGE") == vs_prev(be.stocks["DEMOFORGE"])
    assert page.problems == []
    assert not page.is_visible("#toast"), "silent"


def test_a_function_that_fails_is_backed_off_and_the_page_carries_on_with_the_stored_quotes(open_live):
    page, be = open_live(reason="upstox_failed", prices={"DEMOFORGE": dict(FORGE)})
    page.wait_for_timeout(300)
    advance(page, be, 4 * 60_000)
    page.wait_for_timeout(300)
    assert 2 <= len(rounds(be)) <= 6, "it backs off instead of asking every 20 seconds"
    assert not status(page).startswith("Live") and be.stocks["DEMOFORGE"]["ltp"] == 1284.55
    assert page.problems == [] and not page.is_visible("#toast")


def test_an_expired_token_is_refreshed_once_and_the_round_is_asked_again(open_live):
    def expired(be):
        be.live["force"] = [401]            # the first question is refused, as an expired token is
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE)}, setup=expired)
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    assert len(rounds(be)) == 2, "refused once, asked once more with the fresh token"
    assert [r for r in reqs(be, "POST", "/token") if r["query"].get("grant_type") == "refresh_token"], "the sign-in was refreshed in between"
    assert page.problems == []


# ----- one company, index or commodity at once --------------------------------------------------------------------------------------------

PULSED = """() => { window.__pulsed = false;
  new MutationObserver(() => { if (document.querySelector('.pulse')) window.__pulsed = true; })
    .observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] }); }"""
FAB = {"ltp": 61.40, "day_open": 60.00, "day_high": 62.10, "day_low": 59.50, "prev_close": 59.80, "w52_high": 80.0, "w52_low": 40.0, "volume": 123456}


def test_opening_a_company_with_no_price_shows_what_is_stored_at_once_and_a_quote_snaps_in(open_live):
    page, be = open_live(now=SAT_1130, prices={"DEMOFAB": dict(FAB)})
    page.evaluate(PULSED)
    row(page, "DEMOFAB").locator(".row-main").click()
    page.wait_for_selector(".co-h")
    wait_until(page, "document.querySelector('.co-h').innerText.includes('61.40')")
    assert asks(be) == [["DEMOFAB"]], "one question, naming only this company"
    assert " ".join(page.inner_text(".co-h").split()).count("+₹1.60 (+2.68%)") >= 1, "61.40 against the previous close of 59.80"
    assert page.evaluate("window.__pulsed") is True, "a soft pulse showed while it was being fetched"
    assert page.locator(".pulse").count() == 0, "and is gone"
    assert be.stocks["DEMOFAB"]["ltp"] == 61.40 and be.stocks["DEMOFAB"]["quote_source"] == "upstox"
    assert rounds(be) == [] and page.problems == []
    assert chg(page, "DEMOFAB") == "+₹1.60 (+2.68%)", "the rail row has it too"


def test_reopening_the_same_company_inside_15_seconds_does_not_ask_again(open_live):
    page, be = open_live(now=SAT_1130, prices={"DEMOFAB": dict(FAB)})
    row(page, "DEMOFAB").locator(".row-main").click()
    wait_until(page, "document.querySelector('.co-h') && document.querySelector('.co-h').innerText.includes('61.40')")
    row(page, "DEMOFORGE").locator(".row-main").click()      # to another company and back
    page.wait_for_selector(".co-h")
    row(page, "DEMOFAB").locator(".row-main").click()
    page.wait_for_timeout(300)
    assert asks(be) == [["DEMOFAB"]], "asked once; the second opening is inside the 15-second cooldown"


def test_a_company_whose_stored_quote_is_complete_is_not_asked_for_when_the_market_is_shut(open_live):
    page, be = open_live(now=SAT_1130, prices={"DEMOFORGE": dict(FORGE)})
    open_company(page, "DEMOFORGE")
    page.wait_for_timeout(300)
    assert asks(be) == [] and rounds(be) == []


def test_a_quote_with_no_previous_close_is_asked_for_because_the_change_is_measured_from_it(open_live):
    def no_prev(be):
        be.stocks["DEMOFORGE"]["prev_close"] = None
    page, be = open_live(now=SAT_1130, prices={"DEMOFORGE": dict(FORGE)}, setup=no_prev)
    assert "—" in row(page, "DEMOFORGE").locator(".chg").inner_text(), "no previous close stored: a dash, never a change from some other price"
    open_company(page, "DEMOFORGE")
    wait_until(page, "document.querySelector('#rail-list').innerText.includes('+₹27.90')")
    assert asks(be) == [["DEMOFORGE"]]


def test_opening_an_index_or_a_commodity_asks_for_it_when_its_quote_is_blank(open_live):
    def blank(be):
        for t in ("IDX-NIFTY50", "CMD-GOLD"):
            be.stocks[t].update(ltp=None, prev_close=None, quote_asof=None)
    page, be = open_live(now=SAT_1130, setup=blank, prices={"IDX-NIFTY50": {"ltp": 25234.60, "day_open": 25184.20, "prev_close": 25061.20}, "CMD-GOLD": {"ltp": 2660.0, "day_open": 2650.0, "prev_close": 2631.9}})
    page.click(".switch button:has-text('Benchmark Indices')")
    page.click("#rail-list li.row:has-text('NIFTY 50') .row-main")
    wait_until(page, "document.querySelector('.co-h') && document.querySelector('.co-h').innerText.includes('25,234.60')")
    assert asks(be) == [["IDX-NIFTY50"]]
    page.click(".switch button:has-text('Key Commodities')")
    page.click("#rail-list li.row:has-text('Gold') .row-main")
    wait_until(page, "document.querySelector('.co-h') && document.querySelector('.co-h').innerText.includes('2,660.00')")
    assert asks(be) == [["IDX-NIFTY50"], ["CMD-GOLD"]]
    assert "+28.10 (+1.07%)" in " ".join(page.inner_text(".co-h").split())


def test_an_instant_quote_works_with_the_function_undeployed_by_leaving_the_page_as_it_was(open_live):
    page, be = open_live(now=SAT_1130, deployed=False)
    row(page, "DEMOFAB").locator(".row-main").click()
    page.wait_for_selector(".co-h")
    page.wait_for_timeout(400)
    assert asks(be) == [["DEMOFAB"]] and page.locator(".pulse").count() == 0
    assert page.problems == [] and "—" in page.inner_text(".co-h")


# ----- a company added to the watchlist gets its price at once -----------------------------------------------------------------------------

def test_a_new_bse_code_added_from_the_search_gets_a_quote_at_once_and_joins_the_next_round(open_live):
    new = {"ltp": 88.80, "day_open": 87.00, "day_high": 89.2, "day_low": 86.5, "prev_close": 86.0}
    page, be = open_live(prices={"543999": new})
    page.fill("#find", "543999")
    page.wait_for_selector("#find-res .bse")
    page.click("text=Add BSE company")
    page.wait_for_selector("#rail-list li.row:has-text('543999')")
    wait_until(page, "document.querySelector('#rail-list').innerText.includes('88.80')")
    assert ["543999"] in asks(be)
    assert chg(page, "543999") == "+₹2.80 (+3.26%)"
    assert not page.is_visible("#toast") or "Prices appear after the next sync" not in page.inner_text("#toast")
    advance(page, be, 21_000)
    page.wait_for_timeout(300)
    assert "543999" in rounds(be)[-1]["tickers"], "the new ticker is in the next 20-second round"


def test_a_new_nse_symbol_the_function_has_no_quote_for_says_prices_come_after_the_next_sync(open_live):
    page, be = open_live(prices={})
    page.fill("#find", "NEWCOIND")
    page.wait_for_selector("#find-res .bse")
    page.click("text=Add NSE company")
    page.wait_for_selector("#rail-list li.row:has-text('NEWCOIND')")
    wait_until(page, "document.querySelector('#toast') && document.querySelector('#toast').innerText.includes('Prices appear after the next sync')")
    assert ["NEWCOIND"] in asks(be)


def test_a_company_added_from_the_search_list_is_asked_for_by_its_ticker_only(open_live):
    page, be = open_live(now=SAT_1130, prices={"DEMOMETAL": {"ltp": 229.40, "day_open": 226.00, "day_high": 230.0, "day_low": 225.5, "prev_close": 225.1}})
    page.fill("#find", "DEMOMETAL")
    page.wait_for_selector('#find-res button[data-t="DEMOMETAL"]')
    page.click('#find-res button[data-t="DEMOMETAL"]')
    page.wait_for_selector("#rail-list li.row:has-text('DEMOMETAL')")
    wait_until(page, "document.querySelector('#rail-list').innerText.includes('+₹4.30')")
    assert asks(be)[-1] == ["DEMOMETAL"] and chg(page, "DEMOMETAL") == "+₹4.30 (+1.91%)"


# ----- the page's rules --------------------------------------------------------------------------------------------------------------------

def test_the_live_round_adds_no_host_and_no_other_way_out(open_live):
    page, be = open_live(prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    assert not be.foreign, "nothing outside the project address was contacted"
    csp = page.evaluate("document.querySelector('meta[http-equiv=\"Content-Security-Policy\"]').content")
    assert f"connect-src 'self' {wb.URL}" in csp and "wss" not in csp


def test_the_live_figures_fit_at_390_wide(open_live):
    page, be = open_live(viewport=(390, 844), prices={"DEMOFORGE": dict(FORGE)})
    wait_until(page, "document.querySelector('#fresh .l').textContent.startsWith('Live')")
    shot(page, "wl-live-390")
    assert no_overflow(page)
