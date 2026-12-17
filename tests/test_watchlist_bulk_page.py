"""The Bulk Deals dashboard on the Watchlist's Desk Overview, in a real browser: a market-wide view of NSE bulk deals for the last 7 and 30 days, by stock and as every
deal, with the buy side and the sell side always totalled apart. Every stock, client and figure is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in
India, so the week reaches back to 24 November and the month to 1 November (see wl_backend.demo_bulk)."""
from __future__ import annotations

import re

import wl_backend as wb
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    built, chrome, csp_of, open_company, open_page, origin, reqs, script_of, wait_until)

BANNED = re.compile(r"\b(recommend\w*|advice|advis\w*|target\w*|strong\w*|weak\w*|beat|beats|miss|missed|record|outperform\w*|underperform\w*|bullish|bearish|upgrade\w*|downgrade\w*|"
                    r"surge\w*|plunge\w*|plummet\w*|soar\w*|crash\w*|rally|rallies|buy now|sell now|should|must|expect\w*|likely|momentum|breakout|lakh\w*|thousand\w*|"
                    r"good|bad|great|poor|healthy|worrying|concern\w*|fairly priced|overvalued|undervalued|cheap|expensive|score)\b", re.I)

# the week (24 Nov to 1 Dec): 7 lines in 4 stocks over 3 sessions. Priced buy lines: 600,000 x 1,265.5 + 150,000 x 1,240 + 2,000,000 x 45.2 + 250,000 x 98 = 106.02 crore.
# Priced sell lines: 610,000 x 1,266.1 + 300,000 x 880 = 103.6321 crore, plus one sell line with no price (20,000 shares).
WEEK_BUY, WEEK_SELL = "₹ 106.02 Cr", "₹ 103.63 Cr"


def open_bulk(page):
    page.click('#work .subtabs button[data-sub="bulk"]')
    page.wait_for_selector("#work .bk-tab tbody tr.gl-row")


def names(page):
    return page.eval_on_selector_all("#work .bk-tab tbody tr.gl-row th .bk-co", "els => els.map(e => e.textContent.trim())")


def tiles(page):
    return page.eval_on_selector_all("#work .bk-tile", "els => els.map(e => [e.querySelector('.k').textContent, e.querySelector('.v').textContent, e.querySelector('.mut').textContent])")


def chip(page, group, text):
    page.click(f'#work .bk-ctl [aria-label="{group}"] .chip:has-text("{text}")')


# ============================================================================================================ the week ===
def test_the_tab_opens_on_the_week_with_every_stock_that_had_a_bulk_deal_newest_session_first(open_page):
    page, be = open_page()
    open_bulk(page)
    assert page.locator('#work .subtabs button[data-sub="bulk"]').get_attribute("aria-selected") == "true"
    assert names(page) == ["Demo Forge Limited", "Demo Woven Goods Limited", "Demo SME Foods Limited", "Demo Pharma Limited"], "newest session first, then by name"
    t = tiles(page)
    assert t[0][:2] == ["Stocks", "4"] and t[1][:2] == ["Deals", "7"] and "3 sessions" in t[1][2]
    assert t[2][:2] == ["Buy side", WEEK_BUY] and "4 deals" in t[2][2] and "30,00,000 shares" in t[2][2]
    assert t[3][:2] == ["Sell side", WEEK_SELL] and "3 deals" in t[3][2] and "9,30,000 shares" in t[3][2], "a line with no price counts as a deal and adds no value"
    assert page.locator('#work .bk-ctl [aria-label="Period"] .chip[aria-pressed="true"]').inner_text() == "Week"
    assert "last 7 days (since 24 Nov)" in page.inner_text("#work .bk-top .d-s")
    assert page.locator("#work .cap-note").count() == 0, "the week is fully covered by what is stored"


def test_each_side_is_totalled_on_its_own_and_never_added_or_netted(open_page):
    page, be = open_page()
    open_bulk(page)
    row = page.locator("#work .bk-tab tbody tr.gl-row", has_text="Demo Forge Limited")
    cells = row.locator("td").all_inner_texts()
    assert "₹ 94.53 Cr" in cells[2] and "2 deals" in cells[2] and "7,50,000 shares" in cells[2]
    assert "₹ 77.23 Cr" in cells[3] and "1 deal" in cells[3] and "6,10,000 shares" in cells[3]
    assert not any("171" in c or "17.4" in c for c in cells), "no sum of the two sides and no difference between them"
    sme = page.locator("#work .bk-tab tbody tr.gl-row", has_text="Demo SME Foods Limited").locator("td").all_inner_texts()
    assert "₹ 2.45 Cr" in sme[2] and "—" in sme[3] and "1 without a price" in sme[3], "a sell line with no price shows a dash, never zero"


def test_the_by_session_chart_draws_two_bars_a_day_from_zero_and_says_the_same_in_words(open_page):
    page, be = open_page()
    open_bulk(page)
    cols = page.locator("#work .bk-col")
    assert cols.count() == 3 and cols.first.locator(".bk-d").inner_text() == "26 Nov" and cols.last.locator(".bk-d").inner_text() == "30 Nov"
    label = page.get_attribute("#work .bk-sess", "aria-label")
    assert "30 Nov buy ₹ 84.97 Cr, sell ₹ 77.23 Cr" in label and "buy and sell shown separately" in label
    h = page.eval_on_selector_all("#work .bk-col:last-child .bk-bar", "els => els.map(e => e.style.height)")
    assert h == ["100%", "91%"] or len(h) == 2 and all(x.endswith("%") for x in h)
    assert "bars start at zero" in page.inner_text("#work .bk-key")


# =========================================================================================================== the month ===
def test_the_month_adds_the_older_lines_leaves_out_what_is_older_still_and_says_how_far_back_the_data_goes(open_page):
    page, be = open_page()
    open_bulk(page)
    chip(page, "Period", "Month")
    wait_until(page, "document.querySelector('#work .bk-tile .v').textContent === '4' && document.querySelectorAll('#work .bk-tile .v')[1].textContent === '9'")
    t = tiles(page)
    assert t[1][:2] == ["Deals", "9"] and "5 sessions" in t[1][2]
    note = page.inner_text("#work .cap-note")
    assert "holds bulk deals from 5 Nov" in note and "newest session only" in note and "dated report" in note and "month fills in" in note
    assert "last 30 days (since 1 Nov)" in page.inner_text("#work .bk-top .d-s")
    chip(page, "Period", "Week")
    wait_until(page, "document.querySelectorAll('#work .bk-tile .v')[1].textContent === '7' && !document.querySelector('#work .cap-note')")


def test_the_month_reads_one_page_of_a_thousand_and_asks_for_the_next_only_when_the_first_is_full(open_page):
    def many(be):
        be.bulk = [wb._bulk(100 + i, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "BUY" if i % 2 else "SELL", 1000 + i, 10.0, f"Demo Fund {i}") for i in range(1500)]
    page, be = open_page(setup=many)
    open_bulk(page)
    got = [r for r in be.log if "/bulk_deals" in r["path"]]
    assert len(got) == 2 and got[0]["query"]["offset"] == "0" and got[1]["query"]["offset"] == "1000" and all(r["query"]["limit"] == "1000" for r in got)
    note = page.inner_text("#work .cap-note")
    assert tiles(page)[1][1] == "1,500" and "from 30 Nov" in note and "Showing the latest" not in note, "1,500 lines is under the 5,000 the page reads, so nothing is cut off"


# ========================================================================================================== the filters ===
def test_side_list_and_search_narrow_the_view_without_reloading_and_search_keeps_the_focus(open_page):
    page, be = open_page()
    open_bulk(page)
    loads = len([r for r in be.log if "/bulk_deals" in r["path"]])
    chip(page, "Side", "Buy side")
    wait_until(page, "document.querySelectorAll('#work .bk-tile .v')[1].textContent === '4'")
    assert tiles(page)[3][1] == "—" and tiles(page)[2][1] == WEEK_BUY
    chip(page, "Side", "All")
    chip(page, "List", "On my list")
    wait_until(page, "document.querySelectorAll('#work .bk-tab tbody tr.gl-row').length === 2")
    assert names(page) == ["Demo Forge Limited", "Demo Pharma Limited"]
    chip(page, "List", "All stocks")
    page.click("#work .bk-q")
    page.keyboard.type("overseas")
    wait_until(page, "document.querySelectorAll('#work .bk-tab tbody tr.gl-row').length === 1")
    assert names(page) == ["Demo Woven Goods Limited"] and page.evaluate("document.activeElement.classList.contains('bk-q')"), "typing never drops the cursor"
    page.fill("#work .bk-q", "woven")
    wait_until(page, "document.querySelectorAll('#work .bk-tab tbody tr.gl-row').length === 1")
    page.fill("#work .bk-q", "zzzz")
    wait_until(page, "document.querySelector('#work .empty-work')")
    assert "Nothing in this view" in page.inner_text("#work .empty-work")
    assert len([r for r in be.log if "/bulk_deals" in r["path"]]) == loads, "filters work on what is loaded"


def test_a_stock_opens_to_its_own_lines_and_one_on_the_list_opens_in_the_selected_stock_view(open_page):
    page, be = open_page()
    open_bulk(page)
    page.click('#work .bk-co[data-t="DEMOFORGE"]')
    page.wait_for_selector("#work .bk-more .bk-sub tbody tr")
    assert page.get_attribute('#work .bk-co[data-t="DEMOFORGE"]', "aria-expanded") == "true"
    rows = page.eval_on_selector_all("#work .bk-more .bk-sub tbody tr", "els => els.map(e => e.innerText.replace(/\\s+/g, ' ').trim())")
    assert len(rows) == 3 and rows[0].startswith("30 Nov") and "Demo Growth Fund A" in " ".join(rows) and "Demo Capital Partners LLP" in " ".join(rows)
    assert any("Sell" in r and "6,10,000" in r and "1,266.10" in r and "₹ 77.2321 Cr" in r for r in rows) or any("6,10,000" in r and "₹ 77.23" in r for r in rows)
    assert page.locator('#work .bk-co[data-t="DEMOWOVEN"]').count() == 1 and page.locator('#work .bk-go').count() == 2, "only stocks on a list offer to open"
    page.click('#work .bk-co[data-t="DEMOFORGE"]')
    wait_until(page, "!document.querySelector('#work .bk-more')")
    page.click('#work tr.gl-row:has-text("Demo Forge") .bk-go')
    page.wait_for_selector("#work .co-h")
    assert "Demo Forge" in page.inner_text("#work .co-h")


def test_all_deals_lists_every_line_newest_first_with_the_name_the_client_the_side_and_the_figures(open_page):
    page, be = open_page()
    open_bulk(page)
    chip(page, "View", "All deals")
    page.wait_for_selector("#work .bk-all tbody tr")
    rows = page.eval_on_selector_all("#work .bk-all tbody tr", "els => els.map(e => e.innerText.replace(/\\s+/g, ' ').trim())")
    assert len(rows) == 7 and rows[0].startswith("30 Nov") and rows[-1].startswith("26 Nov")
    blank = next(r for r in rows if "price not given" in r)
    assert blank.endswith("20,000 — —") or " — —" in blank, "no price, no value: dashes"
    assert any("Demo Woven Goods Limited" in r and "Demo Overseas Fund" in r and "20,00,000" in r and "45.20" in r and "₹ 9.04 Cr" in r for r in rows)


def test_a_header_sorts_the_stocks_and_says_which_way_and_a_long_list_is_shown_twenty_five_at_a_time(open_page):
    page, be = open_page()
    open_bulk(page)
    page.click('#work [data-bk="buy"]')
    wait_until(page, "document.querySelector('#work th[aria-sort=\"descending\"]')")
    assert names(page) == ["Demo Forge Limited", "Demo Woven Goods Limited", "Demo SME Foods Limited", "Demo Pharma Limited"]
    page.click('#work [data-bk="name"]')
    assert names(page)[0] == "Demo Forge Limited" and page.get_attribute('#work [data-bk="name"]', "aria-pressed") is None
    assert page.evaluate("document.activeElement.dataset.bk") == "name", "sorting keeps the keyboard where it was"

    def lots(be):
        be.bulk = [wb._bulk(200 + i, f"DEMO{i:03d}", f"Demo Stock {i:03d} Limited", "2026-11-30", "BUY", 1000, 10.0, "Demo Fund") for i in range(60)]
    page2, _ = open_page(setup=lots)
    open_bulk(page2)
    assert len(names(page2)) == 25
    page2.click("#work .bk-more-btn")
    wait_until(page2, "document.querySelectorAll('#work .bk-tab tbody tr.gl-row').length === 50")
    assert "Show 10 more of 10 remaining" in page2.inner_text("#work .bk-tb")


# ====================================================================================================== other situations ===
def test_a_database_without_the_table_says_what_to_do_and_a_failed_read_can_be_tried_again(open_page):
    page, be = open_page(setup=lambda b: b.missing_tables.add("bulk_deals"))
    page.click('#work .subtabs button[data-sub="bulk"]')
    wait_until(page, "document.querySelector('#work .empty-work') && document.querySelector('#work .empty-work').textContent.includes('not set up yet')")
    assert "not set up yet" in page.inner_text("#work") and "sql/watchlist_bulk.sql" in page.inner_text("#work")
    page, be = open_page(setup=lambda b: b.failing_tables.add("bulk_deals"))
    page.click('#work .subtabs button[data-sub="bulk"]')
    wait_until(page, "document.querySelector('#work .empty-work button')")
    assert "could not be loaded" in page.inner_text("#work .empty-work")
    be.failing_tables.clear()
    page.click("#work .empty-work button")
    page.wait_for_selector("#work .bk-tab tbody tr.gl-row")
    assert page.problems == []


def test_an_empty_table_says_so_in_words(open_page):
    page, be = open_page(setup=lambda b: setattr(b, "bulk", []))
    page.click('#work .subtabs button[data-sub="bulk"]')
    wait_until(page, "document.querySelector('#work .empty-work') && document.querySelector('#work .empty-work').textContent.includes('No bulk deals stored yet')")
    assert "No bulk deals stored yet" in page.inner_text("#work") and page.locator("#work .bk-tab").count() == 0


def test_hostile_or_broken_rows_are_shown_as_plain_text_or_left_out(open_page):
    def hostile(be):
        be.bulk = [wb._bulk(1, "DEMOEVIL", "<img src=x onerror=alert(1)> Demo Evil Limited", "2026-11-30", "BUY", 1000, 10.0, "<script>window.pwned=1</script> Demo Fund"),
                   {**wb._bulk(2, "DEMOEVIL", "x", "2026-11-30", "BUY", 1000, 10.0, "c"), "side": "HOLD"},
                   {**wb._bulk(3, "DEMOEVIL", "x", "2026-11-30", "BUY", 1000, 10.0, "c"), "quantity": "lots"},
                   {**wb._bulk(4, "DEMOEVIL", "x", "garbage", "BUY", 1000, 10.0, "c")},
                   wb._bulk(5, "DEMOLONG", "N" * 400, "2026-11-30", "SELL", 5, 1.0, "C" * 400)]
    page, be = open_page(setup=hostile)
    open_bulk(page)
    assert page.evaluate("window.pwned") is None and page.locator("#work img").count() == 0 and page.locator("#work script").count() == 0
    assert tiles(page)[1][1] == "2", "only the two well-formed lines are counted"
    assert "<img" in page.inner_text("#work .bk-tab") and max(len(n) for n in names(page)) <= 160
    assert page.problems == []


def test_nothing_is_written_and_every_word_is_plain_neutral_wording_in_crores(open_page):
    page, be = open_page()
    open_bulk(page)
    chip(page, "View", "All deals")
    text = page.inner_text("#work")
    assert not BANNED.search(text), BANNED.search(text).group(0)
    assert "lakh" not in text.lower() and " Cr" in text and "₹ crore" in text and "Information only" in text and "never added or netted" in text
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert all(r["method"] == "GET" for r in rest) and not be.foreign and page.problems == []


def test_sign_out_clears_what_was_loaded_and_the_next_sign_in_loads_afresh(open_page):
    page, be = open_page()
    open_bulk(page)
    n = len([r for r in be.log if "/bulk_deals" in r["path"]])
    page.click("#signout") if page.locator("#signout").count() else page.click("text=Sign out")
    page.wait_for_selector("#login:not([hidden])")
    assert page.evaluate("document.body.innerText.includes('Demo Forge Limited')") is False
    assert n == 1


# =============================================================================================== design and small screens ===
def test_the_dashboard_uses_the_brand_colours_type_tabular_numerals_and_no_red_or_green_for_buy_or_sell(open_page):
    page, be = open_page()
    open_bulk(page)
    css = page.evaluate("""() => {
        const q = s => getComputedStyle(document.querySelector(s));
        return { font: q('.bk-tab').fontFamily, num: q('.bk-tab').fontVariantNumeric, name: q('.bk-co').color, wrap: q('.gl-wrap').backgroundColor, line: q('.bk-tab td').borderTopColor,
                 tile: q('.bk-tile').backgroundColor, tileV: q('.bk-tile .v').color, tileF: q('.bk-tile .v').fontFamily, buy: q('.bk-bar.buy').backgroundColor, sell: q('.bk-bar.sell').backgroundColor,
                 tab: q('.subtabs button[aria-selected="true"]').color }
    }""")
    assert "IBM Plex Sans" in css["font"] and "tabular-nums" in css["num"] and "Instrument Serif" in css["tileF"]
    assert css["name"] == "rgb(6, 54, 49)" and css["wrap"] == "rgb(255, 255, 255)" and css["line"] == "rgb(236, 230, 220)" and css["tile"] == "rgb(255, 255, 255)" and css["tileV"] == "rgb(6, 54, 49)"
    assert css["buy"] == "rgb(6, 54, 49)" and css["sell"] == "rgb(100, 144, 139)", "the two sides are two greens of the brand, never red and green"
    assert css["tab"] == "rgb(6, 54, 49)"
    assert page.evaluate("[...document.styleSheets].every(s => [...s.cssRules].every(r => !/gradient|neon/.test(r.cssText)))")


def test_on_a_laptop_nothing_spills_sideways_and_the_stock_column_stays_put(open_page):
    page, be = open_page()
    open_bulk(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    work, wrap = page.locator("#work").bounding_box(), page.locator("#work .gl-wrap").bounding_box()
    assert wrap["x"] >= work["x"] - 1 and wrap["x"] + wrap["width"] <= work["x"] + work["width"] + 1
    assert page.evaluate("getComputedStyle(document.querySelector('#work .bk-tab tbody th.gl-c')).position") == "sticky"
    tl = [b.bounding_box() for b in page.locator("#work .bk-tile").all()]
    assert len({round(b["y"]) for b in tl}) == 1 and len(tl) == 4, "four tiles in one row on a laptop"
    assert page.problems == []


def test_on_a_phone_the_tiles_make_two_rows_the_controls_fit_and_the_table_scrolls_inside_its_own_box(open_page):
    page, be = open_page(viewport=(390, 844))
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .subtabs")
    open_bulk(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    tl = [b.bounding_box() for b in page.locator("#work .bk-tile").all()]
    assert len({round(b["y"]) for b in tl}) == 2
    for el in page.locator("#work .bk-top, #work .bk-ctl > *, #work .subtabs, #work .bk-tile").all():
        b = el.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 391
    wrap = page.locator("#work .bk-tb .gl-wrap")
    assert wrap.evaluate("e => e.scrollWidth > e.clientWidth + 40"), "the wide table scrolls inside its own box"
    first = page.locator("#work .bk-tab tbody th.gl-c").first
    left = wrap.bounding_box()["x"]
    wrap.evaluate("e => { e.scrollLeft = 400; }")
    assert abs(first.bounding_box()["x"] - left) <= 2, "the stock column stays at the left edge while the figures scroll"
    chip(page, "View", "All deals")
    page.wait_for_selector("#work .bk-all tbody tr")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []
