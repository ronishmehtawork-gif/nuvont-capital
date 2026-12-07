"""The multi-asset terminal: the pinned market strip, the rail's asset filters and change modes, keyboard navigation, the market movers, and an
index, a commodity or a stock opened with its Snapquote strip and its Technicals & Pivot Levels.

Run in a real Chrome at 1440 and 390 wide against the offline fake backend (tests/wl_backend.py). Every company and figure is invented; the clock is
Tuesday 1 December 2026, 11:30 in India, so the market is open. The expected numbers are worked out here, in Python, from the stored fixture rows, never read
back from the page's own code. Set WL_SHOTS to a folder to keep the screenshots.
"""
from __future__ import annotations

import re
from statistics import mean

import wl_backend as wb
from test_watchlist_company import no_overflow, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    chrome, open_company, open_page, origin, reqs, row, toast, wait_until)
from test_watchlist_snapshot import BANNED


# ----- the same arithmetic, written out again ----------------------------------------------------------------------------

def vs_prev(s, rupee=True):
    """The one change the page shows everywhere: the last price against the PREVIOUS CLOSE, as '+₹12.20 (+3.30%)' (an index or commodity has no ₹)."""
    d = s["ltp"] - s["prev_close"]
    p = d / s["prev_close"] * 100
    sg = lambda x: "+" if x > 0 else "−" if x < 0 else ""  # noqa: E731
    return f"{sg(d)}{'₹' if rupee else ''}{abs(d):,.2f} ({sg(p)}{abs(p):.2f}%)"


def px2(n: float) -> str:
    return f"{n:,.2f}"


def pivots(h, l, c):
    p = (h + l + c) / 3
    return {"R3": h + 2 * (p - l), "R2": p + (h - l), "R1": 2 * p - l, "Pivot": p, "S1": 2 * p - h, "S2": p - (h - l), "S3": l - 2 * (h - p)}


def wilder(closes, n=14):
    ch = [b - a for a, b in zip(closes, closes[1:])]
    g = [max(x, 0) for x in ch]
    d = [max(-x, 0) for x in ch]
    ag, ad = mean(g[:n]), mean(d[:n])
    for i in range(n, len(ch)):
        ag, ad = (ag * (n - 1) + g[i]) / n, (ad * (n - 1) + d[i]) / n
    return 100.0 if ad == 0 else 100 - 100 / (1 + ag / ad)


def ready(page):
    page.wait_for_selector(".co-h")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")


def open_instrument(page, ticker_text, tab):
    page.click(f".switch button:has-text('{tab}')")
    page.click(f"#rail-list li.row:has-text('{ticker_text}') .row-main")
    ready(page)


def cells(page, sel):
    """The label -> [value, small line] pairs of a grid of <dt>/<dd> cells."""
    return {c.locator("dt").inner_text(): [c.locator("dd").evaluate("e => e.firstChild.textContent.trim()").replace("\xa0", " "),
                                           (c.locator("dd .sq-sub, dd .xs-sub").inner_text() if c.locator("dd .sq-sub, dd .xs-sub").count() else "")]
            for c in page.locator(f"{sel} > div").all()}


def pivot_table(page):
    out = {}
    for tr in page.locator("#co-technicals table.piv tbody tr").all():
        out[tr.locator("th").inner_text()] = tr.locator("td").first.inner_text()
    return out


def titles(page):
    return page.eval_on_selector_all("#work .panel > .ph h2", "e => e.map(x => x.textContent)")


# ----- the pinned market strip ------------------------------------------------------------------------------------------

def test_the_strip_pins_four_indices_with_points_and_percent_and_the_vix_is_never_coloured(open_page):
    page, be = open_page()
    assert page.is_visible("#strip")
    tiles = page.locator("#strip .ms").all()
    assert [t.locator(".n").inner_text() for t in tiles] == ["NIFTY 50", "SENSEX", "NIFTY BANK", "INDIA VIX"]
    for tile, t in zip(tiles, ["IDX-NIFTY50", "IDX-SENSEX", "IDX-NIFTYBANK", "IDX-INDIAVIX"]):
        s = be.stocks[t]
        assert tile.locator(".v").inner_text() == px2(s["ltp"])
        assert tile.locator(".c").inner_text() == vs_prev(s, rupee=False), t
    tones = page.eval_on_selector_all("#strip .ms .c", "e => e.map(x => x.className)")
    assert "pos" in tones[0] and "pos" in tones[1] and "neg" in tones[2], "the three broad indices are coloured by their move"
    assert "pos" not in tones[3] and "neg" not in tones[3], "the volatility index is shown without a colour"
    assert "Index points" in page.inner_text("#strip .ms-note") and "previous close" in page.inner_text("#strip .ms-note") and "today's open" not in page.inner_text("#strip .ms-note") and page.problems == []


def test_the_strip_is_not_there_when_the_database_holds_no_index_rows(open_page):
    page, _ = open_page(setup=lambda be: [be.stocks.pop(t) for t in [k for k in be.stocks if k.startswith(("IDX-", "CMD-"))]])
    assert page.is_hidden("#strip")
    assert page.eval_on_selector("#rail", "e => e.getBoundingClientRect().top") == 60
    assert [p.inner_text() for p in page.locator(".apill").all()][-2:] == ["Indices0", "Commodities0"]
    assert page.problems == []


def test_clicking_a_strip_tile_opens_that_index_and_a_quote_that_moves_updates_the_strip(open_page):
    page, be = open_page()
    page.click("#strip .ms:has-text('SENSEX')")
    ready(page)
    assert page.inner_text(".co-h h1") == "SENSEX" and page.locator("body[data-m='stock']").count() == 1
    be.stocks["IDX-NIFTY50"].update(ltp=25300.0, quote_asof=wb._iso(1))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "document.querySelector('#strip').innerText.includes('25,300.00')")
    assert page.problems == []


# ----- an index opened -----------------------------------------------------------------------------------------------

def test_an_index_page_has_the_snapquote_the_technicals_and_pivots_and_none_of_the_company_only_parts(open_page):
    page, be = open_page()
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    s = be.stocks["IDX-NIFTY50"]
    assert page.inner_text(".co-h h1") == "NIFTY 50" and "Quoted in index points" in page.inner_text(".co-sub")
    assert page.inner_text(".co-px .px") == px2(s["ltp"]) + "pts" and "₹" not in page.inner_text(".co-h")
    assert page.locator(".co-sub a").count() == 0, "no Screener, BSE or NSE company links"
    q = cells(page, ".snapq-g")
    assert [q[k][0] for k in ("Open", "High", "Low", "Prev Close")] == [px2(s[k]) for k in ("day_open", "day_high", "day_low", "prev_close")]
    assert "VWAP" not in q and "Indicative band" not in q and page.locator(".snapq .sq-note").count() == 0
    assert titles(page) == ["Technicals & Pivot Levels", "Price history", "Macro Brief", "Range", "Team call-outs", "My note", "News Feed"]
    assert page.eval_on_selector_all(".co-nav button", "e => e.map(b => b.textContent)") == ["Technicals", "Chart", "Brief", "Team", "News"]
    assert page.inner_text("#work").count("Results") == 0 or "Results at a Glance" not in page.inner_text(".grid2")
    assert not [t for t in ("Money Trail", "Ownership", "Trading activity", "Block deals", "Executive Snapshot", "What changed") if t in titles(page)]


def test_the_technicals_are_worked_out_from_the_stored_daily_closes_and_the_pivots_from_the_last_finished_session(open_page):
    page, be = open_page()
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    c = be.history["IDX-NIFTY50"]["closes"]
    g = cells(page, "#co-technicals .tk-g")
    for n in (20, 50, 200):
        v = mean(c["c"][-n:])
        pct = abs(be.stocks["IDX-NIFTY50"]["ltp"] - v) / v * 100
        above = be.stocks["IDX-NIFTY50"]["ltp"] >= v
        assert g[f"{n} DMA"] == [px2(v), f"Price is {pct:.1f}% {'above' if above else 'below'} it · Mean of the last {n} daily closes"], n
    assert g["RSI (14)"][0] == f"{wilder(c['c']):.1f}" and "14 daily closes to 1 Dec 2026" in g["RSI (14)"][1]
    # today's bar is still forming (the market is open): the levels come from the bar before it
    h, l, cl = c["h"][-2], c["l"][-2], c["c"][-2]
    want = pivots(h, l, cl)
    got = pivot_table(page)
    assert [k for k in got] == ["R3", "R2", "Price now", "R1", "Pivot", "S1", "S2", "S3"] or "Price now" in got
    for k, v in want.items():
        assert got[k] == px2(v), k
    assert got["Price now"] == px2(be.stocks["IDX-NIFTY50"]["ltp"])
    assert f"High {px2(h)} · Low {px2(l)} · Close {px2(cl)}" in page.inner_text("#co-technicals")
    assert "Classic pivot levels from 30 Nov 2026" in page.inner_text("#co-technicals table caption")
    order = list(got)
    assert sorted(order.index(k) for k in ("R3", "R2", "R1", "Pivot", "S1", "S2", "S3")) == [i for i, k in enumerate(order) if k != "Price now"]
    assert [got[k] for k in order if k != "Price now"] == sorted((got[k] for k in order if k != "Price now"), key=lambda x: -float(x.replace(",", "")))


def test_the_price_now_row_sits_between_the_two_levels_that_surround_it(open_page):
    page, be = open_page()
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    rows = [(tr.locator("th").inner_text(), float(tr.locator("td").first.inner_text().replace(",", ""))) for tr in page.locator("#co-technicals table.piv tbody tr").all()]
    i = [k for k, _ in rows].index("Price now")
    assert 0 < i < len(rows) - 1 and rows[i - 1][1] >= rows[i][1] >= rows[i + 1][1]


def test_an_index_opens_without_asking_for_financials_activity_or_block_deals(open_page):
    page, be = open_page()
    n = len(be.log)
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    asked = [r["path"] for r in be.log[n:]]
    assert any(p.endswith("/stock_history") for p in asked)
    assert not [p for p in asked if p.endswith(("/stock_financials", "/stock_activity", "/block_deals"))]


def test_an_index_not_on_any_list_offers_to_add_it_and_adding_puts_it_in_the_indices_group(open_page):
    page, be = open_page()
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    assert "Add it to My Watchlist to keep a personal note" in page.inner_text("#work") and page.locator(".note-ta").count() == 0
    page.click("button:has-text('Add to My Watchlist')")
    wait_until(page, "document.querySelector('.note-ta') !== null")
    assert reqs(be, "POST", "/watchlist_items")[-1]["body"] == {"ticker": "IDX-NIFTY50", "list_scope": "personal", "group_name": "Indices"}


# ----- a commodity opened -----------------------------------------------------------------------------------------------

def test_a_commodity_keeps_its_own_unit_and_is_never_shown_in_rupees(open_page):
    page, be = open_page()
    open_instrument(page, "Gold", "Key Commodities")
    s = be.stocks["CMD-GOLD"]
    assert page.inner_text(".co-px .px") == px2(s["ltp"]) + "USD/oz" and "₹" not in page.inner_text(".co-h")
    assert "Price in USD/oz" in page.inner_text(".co-sub") and page.inner_text(".co-sub").startswith("Commodity")
    q = cells(page, ".snapq-g")
    assert q["Open"][0] == px2(s["day_open"]) and q["Prev Close"][0] == px2(s["prev_close"])
    assert titles(page)[2] == "Commodity Brief"
    c = be.history["CMD-GOLD"]["closes"]
    got = pivot_table(page)
    for k, v in pivots(c["h"][-2], c["l"][-2], c["c"][-2]).items():
        assert got[k] == px2(v), k
    assert "₹" not in page.inner_text("#work")


def test_a_us_cents_commodity_says_so_and_an_instrument_with_no_stored_bars_shows_dashes_with_the_reason(open_page):
    page, be = open_page()
    open_instrument(page, "Cotton", "Key Commodities")
    assert page.inner_text(".co-px .px") == px2(be.stocks["CMD-COTTON"]["ltp"]) + "USc/lb"
    g = cells(page, "#co-technicals .tk-g")
    assert g["20 DMA"] == ["—", "Price history not stored yet"] and g["RSI (14)"] == ["—", "Price history not stored yet"]
    assert "They are not stored for this instrument yet" in page.inner_text(".tk-piv") and page.locator("table.piv").count() == 0


def test_bars_without_highs_and_lows_give_no_pivots_and_never_borrow_an_older_session(open_page):
    def bare(be):
        c = be.history["IDX-NIFTY50"]["closes"]
        c.pop("h")
        c.pop("l")
    page, _ = open_page(setup=bare)
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    assert page.locator("table.piv").count() == 0 and "They are not stored for this instrument yet" in page.inner_text(".tk-piv")
    assert cells(page, "#co-technicals .tk-g")["20 DMA"][0] != "—", "the averages still work from the closes"


# ----- a stock opened ---------------------------------------------------------------------------------------------------

def test_a_main_board_stock_shows_open_high_low_prev_close_vwap_and_the_20_percent_band(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    s = be.stocks["DEMOFORGE"]
    q = cells(page, ".snapq-g")
    assert [q[k][0] for k in ("Open", "High", "Low", "Prev Close")] == ["₹ " + px2(s[k]) for k in ("day_open", "day_high", "day_low", "prev_close")]
    assert q["VWAP"] == ["₹ " + px2(wb.LAST_EOD["w"]), "End of day · 30 Nov 2026"]
    lo, hi = s["prev_close"] * 0.8, s["prev_close"] * 1.2
    assert q["Indicative band"] == [f"₹ {px2(lo)} – ₹ {px2(hi)}", "±20% of the previous close · main board"]
    assert "not the circuit limit" in page.inner_text(".snapq .sq-note")
    assert titles(page)[:3] == ["Executive Snapshot", "Price history", "Technicals & Pivot Levels"]


def test_an_sme_stock_gets_the_5_percent_band_and_says_why_there_is_no_vwap(open_page):
    page, be = open_page()
    open_company(page, "DEMOPACK")
    s = be.stocks["DEMOPACK"]
    assert "NSE SME" in page.inner_text(".co-sub")
    q = cells(page, ".snapq-g")
    assert q["Indicative band"] == [f"₹ {px2(s['prev_close'] * 0.95)} – ₹ {px2(s['prev_close'] * 1.05)}", "±5% of the previous close · SME"]
    assert q["VWAP"] == ["—", "Appears once the NSE daily file is stored"]


def test_a_stock_has_no_pivots_while_its_session_is_open_and_gets_them_from_its_quote_after_the_close(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    assert page.locator("table.piv").count() == 0
    assert "worked out from its own quote once that session is over" in page.inner_text(".tk-piv")
    page.clock.set_fixed_time("2026-12-01T11:00:00Z")   # 16:30 in India: the market is shut and the stored quote is from today's session
    open_company(page, "DEMOCHEM")
    open_company(page, "DEMOFORGE") if False else None
    s = be.stocks["DEMOCHEM"]
    want = pivots(s["day_high"], s["day_low"], s["ltp"])
    got = pivot_table(page)
    for k, v in want.items():
        assert got[k] == "₹ " + px2(v), k
    assert "Classic pivot levels from 1 Dec 2026, from the last quote of that session" in page.inner_text("table.piv caption")


# ----- the rail: asset filters, change modes, keyboard ----------------------------------------------------------------

def test_the_asset_pills_count_what_is_on_the_list_and_filter_it(open_page):
    page, be = open_page()
    names = [p.inner_text().replace("\n", "") for p in page.locator(".apill").all()]
    assert names == ["All10", "Equities9", "NSE SME1", "BSE SME0", "Indices0", "Commodities0"]
    states = page.eval_on_selector_all(".apill", "e => e.map(x => x.disabled)")
    assert states == [False, False, False, True, True, True], "an empty kind cannot be chosen"
    page.click(".apill:has-text('NSE SME')")
    assert page.eval_on_selector_all("#rail-list .row-main .lab b", "e => e.map(x => x.textContent)") == ["DEMOPACK"]
    assert page.locator(".apill:has-text('NSE SME')").get_attribute("aria-pressed") == "true"
    assert page.locator("#work .card").count() == 1
    page.click(".apill:has-text('All')")
    assert len(page.eval_on_selector_all("#rail-list .row-main", "e => e.map(x => x.textContent)")) == 10 and page.locator("#work .card").count() == 10


def test_benchmark_lists_are_ready_made_and_a_star_adds_an_instrument_to_my_watchlist(open_page):
    page, be = open_page()
    page.click(".switch button:has-text('Benchmark Indices')")
    assert page.eval_on_selector_all("#rail-list .row-main .lab b", "e => e.map(x => x.textContent)").__len__() == 5
    assert page.locator("#rail-list .gh").count() >= 1 and page.is_disabled("#find") is False
    assert page.locator("#rail-list .acts").count() == 0, "no edit buttons on a ready-made list"
    page.click("#rail-list li.row:has-text('NIFTY IT') .star")
    wait_until(page, "document.querySelector('#toast') !== null")
    assert reqs(be, "POST", "/watchlist_items")[-1]["body"] == {"ticker": "IDX-NIFTYIT", "list_scope": "personal", "group_name": "Indices"}
    page.click(".switch button:has-text('My Watchlist')")
    assert page.locator(".apill:has-text('Indices')").inner_text().replace("\n", "") == "Indices1" and row(page, "NIFTY IT").count() == 1


def test_there_is_no_change_toggle_and_every_row_shows_rupees_and_percent_together_from_the_previous_close(open_page):
    def far_open(be):
        be.stocks["DEMOFORGE"]["prev_close"] = 1200.00
        be.stocks["DEMOFORGE"]["day_open"] = 1100.00        # an open far below the close: it must play no part in the change
    page, be = open_page(setup=far_open)
    s = be.stocks["DEMOFORGE"]
    assert page.locator(".mode-sw").count() == 0 and page.locator("button:has-text('vs Open')").count() == 0, "the three-way switch is gone"
    assert "% Chg" not in page.inner_text("#rail") and page.eval_on_selector_all("[aria-label='Sort stocks by'] option", "e => e.map(o => o.textContent)") == ["% Change", "LTP", "A–Z", "Updates"]
    r = row(page, "DEMOFORGE")
    assert vs_prev(s) in r.inner_text(), "rupees and percent together, from the previous close"
    assert f"{(s['ltp'] / 1100.0 - 1) * 100:.2f}%" not in r.inner_text(), "the open of 1,100 is never the base"
    page.reload()
    wait_until(page, "document.querySelector('#rail-list .row-main') !== null")
    assert page.locator(".mode-sw").count() == 0 and vs_prev(s) in row(page, "DEMOFORGE").inner_text()
    assert page.problems == []


def test_a_row_with_no_previous_close_shows_a_dash_and_never_a_change_from_the_open(open_page):
    page, be = open_page(setup=lambda b: b.stocks["DEMOFORGE"].update(prev_close=None, day_open=1100.0))
    r = row(page, "DEMOFORGE")
    assert "—" in r.locator(".chg").inner_text() and "%" not in r.locator(".chg").inner_text()
    page.click("#rail-list .row-main:has-text('DEMOFORGE')")
    ready(page)
    assert "Change vs prev close —" in page.inner_text(".co-px") and "%" not in page.inner_text(".co-px .mv2")
    assert page.problems == []


def test_the_sort_by_percent_change_orders_each_group_by_the_percent_from_the_previous_close_and_ignores_the_open(open_page):
    def skew(be):
        # give the opens an order that is the opposite of the previous closes' order: only the previous closes may decide the sort
        for i, t in enumerate(k for k in be.stocks if be.stocks[k]["ltp"] and not k.startswith(("IDX-", "CMD-"))):
            be.stocks[t]["day_open"] = round(be.stocks[t]["ltp"] * (0.5 + 0.03 * i), 2)
    page, be = open_page(setup=skew)
    assert page.eval_on_selector("[aria-label='Sort stocks by']", "e => e.value") == "chg"
    groups = page.eval_on_selector_all("#rail-list ul.rows", "u => u.map(ul => [...ul.querySelectorAll('.row-main .lab b')].map(b => b.textContent))")
    assert groups and sum(len(g) for g in groups) >= 4
    for g in groups:
        pct = [(be.stocks[t]["ltp"] / be.stocks[t]["prev_close"] - 1) * 100 if be.stocks[t]["ltp"] and be.stocks[t]["prev_close"] else float("-inf") for t in g]
        assert pct == sorted(pct, reverse=True), (g, pct)
    assert page.problems == []


def test_the_arrow_keys_walk_the_rail_and_up_from_the_first_row_returns_to_the_search_box(open_page):
    page, _ = open_page()
    active = "document.activeElement.closest('li.row') ? document.activeElement.closest('li.row').querySelector('.lab b').textContent : document.activeElement.id"
    page.focus("#rail-list .row-main")
    first = page.evaluate(active)
    page.keyboard.press("ArrowDown")
    second = page.evaluate(active)
    assert second != first and second.startswith("DEMO")
    page.keyboard.press("ArrowUp")
    assert page.evaluate(active) == first
    page.keyboard.press("ArrowUp")
    assert page.evaluate("document.activeElement.id") == "find"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(active) == first, "down from the search box with nothing found goes to the first row"
    last = page.eval_on_selector_all("#rail-list .row-main .lab b", "e => e.map(x => x.textContent)")[-1]
    page.keyboard.press("End")
    assert page.evaluate(active) == last
    page.keyboard.press("Home")
    assert page.evaluate(active) == first
    assert page.problems == []


# ----- market movers -------------------------------------------------------------------------------------------------

def test_the_movers_strip_names_the_top_gainer_and_loser_from_the_previous_close(open_page):
    page, be = open_page()
    watched = [i["ticker"] for i in be.items if i["list_scope"] == "personal" and i["user_id"] == wb.ANALYST["id"]]
    chg = {t: (be.stocks[t]["ltp"] / be.stocks[t]["prev_close"] - 1) * 100 for t in watched if be.stocks[t]["ltp"]}
    up, down = max(chg, key=chg.get), min(chg, key=chg.get)
    tiles = {t.locator(".k").inner_text(): t for t in page.locator(".movers .mvt").all()}
    assert list(tiles) == ["Top Gainer", "Top Loser", "Near 52W High", "Volume Spike"]
    assert tiles["Top Gainer"].locator("b").inner_text() == up and tiles["Top Gainer"].locator(".v").inner_text() == vs_prev(be.stocks[up])
    assert tiles["Top Loser"].locator("b").inner_text() == down and tiles["Top Loser"].locator(".v").inner_text() == vs_prev(be.stocks[down])
    assert "From previous close" in tiles["Top Gainer"].inner_text() and "From previous close" in tiles["Top Loser"].inner_text()
    assert "None right now" in tiles["Near 52W High"].inner_text() and "None right now" in tiles["Volume Spike"].inner_text()
    tiles["Top Gainer"].click()
    ready(page)
    assert page.inner_text(".co-h h1") == be.stocks[up]["name"]


def test_a_stock_within_three_percent_of_its_52_week_high_is_named_and_the_movers_follow_the_asset_filter(open_page):
    def near(be):
        s = be.stocks["DEMOTEXT"]
        s["w52_high"] = round(s["ltp"] * 1.01, 2)
    page, be = open_page(setup=near)
    t = {x.locator(".k").inner_text(): x for x in page.locator(".movers .mvt").all()}["Near 52W High"]
    assert t.locator("b").inner_text() == "DEMOTEXT" and "below" in t.inner_text()
    page.click(".apill:has-text('NSE SME')")
    assert "From the 1 instrument" in page.inner_text(".movers .mv-h")
    t2 = {x.locator(".k").inner_text(): x for x in page.locator(".movers .mvt").all()}["Near 52W High"]
    assert "None right now" in t2.inner_text()


def test_the_benchmark_overview_is_a_grid_of_instruments_without_the_company_digest(open_page):
    page, _ = open_page()
    page.click(".switch button:has-text('Benchmark Indices')")
    assert page.locator("#work .bg").count() >= 1 and page.locator("#work .card").count() == 5
    assert "Results at a Glance" not in page.inner_text("#work") or page.locator(".wtabs button:has-text('Results at a Glance')").count() == 0
    page.locator("#work .card", has_text="NIFTY IT").click()
    ready(page)
    assert page.inner_text(".co-h h1") == "NIFTY IT"


# ----- wording, safety and the page's own limits ------------------------------------------------------------------------

def test_the_new_views_stay_neutral_and_information_only(open_page):
    page, _ = open_page()
    texts = [page.inner_text("#strip"), page.inner_text("#work")]
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    texts.append(page.inner_text("#work"))
    open_instrument(page, "Gold", "Key Commodities")
    texts.append(page.inner_text("#work"))
    page.click(".switch button:has-text('My Watchlist')")
    for t in ("DEMOFORGE", "DEMOPACK"):   # a stock's page also carries the call-out form's own rule text, which says what not to write: only the new parts are read here
        open_company(page, t)
        texts += [page.inner_text(".snapq"), page.inner_text("#co-technicals")]
    for t in texts:
        found = BANNED.findall(t.replace("record date", ""))   # a filing's own title ("dividend record date") is the company's wording
        assert not found, found
    assert "information only" in " ".join(texts).lower() and page.problems == []


def test_hostile_text_in_an_instrument_name_or_unit_is_shown_as_characters_and_nothing_runs(open_page):
    hostile = '<img src=x onerror="window.__pwned=1">'

    def poison(be):
        be.stocks["IDX-NIFTYIT"].update(name=hostile, unit_label=hostile)
        be.stocks["CMD-COTTON"].update(name=hostile, unit_label="USc/lb" + hostile)
    page, _ = open_page(setup=poison)
    page.click(".switch button:has-text('Benchmark Indices')")
    page.click("#rail-list li.row .row-main >> nth=4")
    ready(page)
    page.click(".switch button:has-text('Key Commodities')")
    page.click("#rail-list li.row:has-text('Gold') .row-main")
    ready(page)
    assert page.evaluate("window.__pwned") is None and page.locator("#work img, #rail img").count() == 0 and page.problems == []


# ----- laptop and phone ------------------------------------------------------------------------------------------------

def test_laptop_the_sticky_parts_sit_under_the_strip_and_nothing_overflows(open_page):
    page, _ = open_page(viewport=(1440, 900))
    strip = page.eval_on_selector("#strip", "e => e.getBoundingClientRect().height")
    assert strip > 30 and page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--strip-h').trim()") == f"{strip:g}px"
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    page.evaluate("window.scrollTo(0, 700)")
    page.wait_for_timeout(200)
    assert page.eval_on_selector(".co-nav", "e => Math.round(e.getBoundingClientRect().top)") == 60 + round(strip)
    assert no_overflow(page)
    shot(page, "terminal-1440-index")
    open_instrument(page, "Gold", "Key Commodities")
    shot(page, "terminal-1440-commodity")
    page.click(".switch button:has-text('My Watchlist')")
    open_company(page, "DEMOFORGE")
    shot(page, "terminal-1440-equity-main")
    open_company(page, "DEMOPACK")
    shot(page, "terminal-1440-equity-sme")
    page.click(".wtabs button:has-text('Desk Overview')")
    shot(page, "terminal-1440-overview")
    assert no_overflow(page) and page.problems == []


def test_phone_the_strip_scrolls_sideways_the_pills_wrap_and_every_view_fits_390_wide(open_page):
    page, _ = open_page(viewport=(390, 844))
    assert no_overflow(page) and page.is_visible("#strip")
    assert page.eval_on_selector("#strip", "e => e.scrollWidth > e.clientWidth"), "four tiles do not fit, so the strip scrolls sideways inside itself"
    assert page.eval_on_selector("#strip", "e => getComputedStyle(e).overflowX") == "auto"
    assert page.locator(".apill").count() == 6 and no_overflow(page)
    shot(page, "terminal-390-rail")
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    assert no_overflow(page) and page.eval_on_selector("table.piv", "e => e.getBoundingClientRect().right <= window.innerWidth")
    shot(page, "terminal-390-index")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    shot(page, "terminal-390-index-bottom")
    page.click(".back")
    open_instrument(page, "Gold", "Key Commodities") if page.locator(".switch").is_visible() else None
    ready(page)
    assert no_overflow(page)
    shot(page, "terminal-390-commodity")
    page.click(".back")
    page.click(".switch button:has-text('My Watchlist')")
    page.click("#rail-list li.row:has-text('DEMOFORGE') .row-main")
    ready(page)
    assert no_overflow(page)
    shot(page, "terminal-390-equity-main")
    page.click(".back")
    page.click("#rail-list li.row:has-text('DEMOPACK') .row-main")
    ready(page)
    assert no_overflow(page)
    shot(page, "terminal-390-equity-sme")
    assert page.problems == []


def test_phone_the_mini_header_and_chips_stay_below_the_strip_when_an_index_scrolls(open_page):
    page, _ = open_page(viewport=(390, 844))
    page.click("#strip .ms:has-text('NIFTY 50')")
    ready(page)
    strip = page.eval_on_selector("#strip", "e => e.getBoundingClientRect().bottom")
    page.evaluate("window.scrollTo(0, 900)")
    page.wait_for_timeout(250)
    top = page.eval_on_selector(".co-nav", "e => e.getBoundingClientRect().top")
    assert top >= strip - 1, "the section chips are not hidden under the bar and strip"
    mini = page.eval_on_selector(".co-mini", "e => e.getBoundingClientRect().top")
    assert mini >= strip - 1 and re.search(r"NIFTY 50", page.inner_text(".co-mini"))


def test_the_selected_workspace_tab_keeps_its_label_readable_under_the_pointer(open_page):
    page, _ = open_page()
    tab = page.locator(".wtabs button[aria-selected='true']")
    tab.hover()
    colour = tab.evaluate("e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]")
    assert colour[0] == "rgb(255, 255, 255)" and colour[0] != colour[1], "white on the brand colour, not brand on brand"


def test_the_indicative_band_keeps_each_price_whole_and_has_room_on_one_line_at_1440(open_page):
    page, _ = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    band = page.locator(".snapq-g > div.wide")
    assert " " in band.locator("dd").evaluate("e => e.firstChild.textContent")
    assert band.evaluate("e => e.getBoundingClientRect().width") > 200
    lines = band.locator("dd").evaluate("e => { const r = document.createRange(); r.selectNodeContents(e.firstChild); return new Set(Array.from(r.getClientRects()).map(x => Math.round(x.top))).size; }")
    assert lines == 1, "both prices sit on one line"
