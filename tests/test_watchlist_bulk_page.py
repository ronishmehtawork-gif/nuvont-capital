"""The Bulk Deals dashboard on the Watchlist's Desk Overview, in a real browser: a market-wide view of NSE bulk deals for the last 7 and 30 days, as cards by stock, by client
and as every deal, with the buy side and the sell side always totalled apart. Every stock, client and figure is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in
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
    page.wait_for_selector("#work .bk-cards .bk-card")


def names(page):
    return page.eval_on_selector_all("#work .bk-cards .bk-card .bk-n .bk-co", "els => els.map(e => e.textContent.trim())")


def tiles(page):
    return page.eval_on_selector_all("#work .bk-tile", "els => els.map(e => [e.querySelector('.k').textContent, e.querySelector('.v').textContent, e.querySelector('.mut').textContent])")


def highlights(page):
    return page.eval_on_selector_all("#work .bk-h", "els => els.map(e => [e.querySelector('.k').textContent, e.querySelector('.n').textContent, e.querySelector('.mut').textContent])")


def chip(page, group, text):
    page.click(f'#work .bk-ctl [aria-label="{group}"] .chip:has-text("{text}")')


def card(page, text):
    return page.locator("#work .bk-cards .bk-card", has_text=text)


def side(c, which):
    """One side of a card: its heading, its value and its facts as a dictionary."""
    box = c.locator(f".bk-side.{which}")
    facts = box.evaluate("e => Object.fromEntries([...e.querySelectorAll('dt')].map(dt => [dt.textContent, dt.nextElementSibling.textContent]))")
    return {"k": box.locator(".bk-sk").inner_text(), "v": box.locator(".bk-sv").inner_text(), **facts}


def flat(text):
    return re.sub(r"\s+", " ", text).strip()


def details(be):
    """The invented extra facts the stocks table can add: series and listing date for every stock, sector, industry and market cap for the ones that have them."""
    be.stocks["DEMOFORGE"].update(series="EQ", listed_on="1995-03-14")
    be.stocks["DEMOPHARMA"].update(series="EQ", listed_on="2003-09-01")
    be.stocks["DEMOWOVEN"] = wb._stock("DEMOWOVEN", "Demo Woven Goods Limited", None, None, "Textiles", "Fabrics", 412.3, None, None, None)
    be.stocks["DEMOWOVEN"].update(series="BE", listed_on="2012-07-02")
    be.stocks["DEMOSME"] = wb._stock("DEMOSME", "Demo SME Foods Limited", None, None, None, None, None, None, None, None, segment="S")
    be.stocks["DEMOSME"].update(series="SM", listed_on="2024-02-19")


# ============================================================================================================ the week ===
def test_the_tab_opens_on_the_week_with_a_card_for_every_stock_that_had_a_bulk_deal_newest_session_first(open_page):
    page, be = open_page()
    open_bulk(page)
    assert page.locator('#work .subtabs button[data-sub="bulk"]').get_attribute("aria-selected") == "true"
    assert names(page) == ["Demo Forge Limited", "Demo Woven Goods Limited", "Demo SME Foods Limited", "Demo Pharma Limited"], "newest session first, then by name"
    assert page.locator("#work .bk-tab, #work table").count() == 0, "cards, not a table"
    t = tiles(page)
    assert t[0][:2] == ["Stocks", "4"] and t[1][:2] == ["Deals", "7"] and "3 sessions" in t[1][2] and "7 clients" in t[1][2]
    assert t[2][:2] == ["Buy side", WEEK_BUY] and "4 deals" in t[2][2] and "30,00,000 shares" in t[2][2]
    assert t[3][:2] == ["Sell side", WEEK_SELL] and "3 deals" in t[3][2] and "9,30,000 shares" in t[3][2], "a line with no price counts as a deal and adds no value"
    assert page.locator('#work .bk-ctl [aria-label="Period"] .chip[aria-pressed="true"]').inner_text() == "Week"
    assert page.locator('#work .bk-ctl [aria-label="View"] .chip[aria-pressed="true"]').inner_text() == "By stock"
    assert "last 7 days (since 24 Nov)" in page.inner_text("#work .bk-top .d-s")
    assert page.locator("#work .cap-note").count() == 0, "the week is fully covered by what is stored"


def test_each_side_of_a_card_is_totalled_on_its_own_and_never_added_or_netted(open_page):
    page, be = open_page()
    open_bulk(page)
    c = card(page, "Demo Forge Limited")
    buy, sell = side(c, "buy"), side(c, "sell")
    assert buy["k"] == "Buy side" and buy["v"] == "₹ 94.53 Cr" and buy["Deals"] == "2" and buy["Shares"] == "7,50,000"
    assert buy["Average price"] == "₹ 1,260.40" and buy["Price range"] == "1,240.00 – 1,265.50", "the average is weighted by shares, the range runs over the prices given"
    assert buy["Clients"] == "2" and buy["Largest"] == "Demo Growth Fund A"
    assert sell["k"] == "Sell side" and sell["v"] == "₹ 77.23 Cr" and sell["Deals"] == "1" and sell["Shares"] == "6,10,000" and sell["Average price"] == "₹ 1,266.10"
    assert "Price range" not in sell and sell["Client"] == "Demo Capital Partners LLP"
    text = flat(c.inner_text())
    assert "171" not in text and "17.4" not in text, "no sum of the two sides and no difference between them"
    assert "Latest 30 Nov · 3 deals in 2 sessions" in text
    sme = card(page, "Demo SME Foods Limited")
    assert side(sme, "buy")["v"] == "₹ 2.45 Cr"
    s = side(sme, "sell")
    assert s["v"] == "—" and s["Deals"] == "1" and s["Without a price"] == "1" and s["Average price"] == "—", "a sell line with no price shows a dash, never zero"
    none = side(card(page, "Demo Pharma Limited"), "buy")
    assert none["v"] == "—" and "No deals" in card(page, "Demo Pharma Limited").locator(".bk-side.buy").inner_text()


def test_the_four_plain_facts_name_the_largest_side_and_say_so_when_there_is_a_tie(open_page):
    page, be = open_page()
    open_bulk(page)
    h = highlights(page)
    assert h[0] == ["Largest buy side", "Demo Forge Limited", "₹ 94.53 Cr · DEMOFORGE"]
    assert h[1] == ["Largest sell side", "Demo Forge Limited", "₹ 77.23 Cr · DEMOFORGE"]
    assert h[2] == ["Most active client", "7 clients", "Level: 1 deal in 1 stock each"], "seven clients with one deal each: no one is named the busiest"
    assert h[3][:2] == ["Busiest session", "30 Nov"] and "level with 1 other session" in h[3][2], "two sessions with three deals each: said, not settled by date"

    def busy(be):
        be.bulk = [wb._bulk(1, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "BUY", 1000, 10.0, "Demo Busy Fund"),
                   wb._bulk(2, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "SELL", 1000, 10.0, "Demo Busy Fund"),
                   wb._bulk(3, "DEMOWOVEN", "Demo Woven Goods Limited", "2026-11-27", "BUY", 5000, 20.0, "Demo Busy Fund"),
                   wb._bulk(4, "DEMOWOVEN", "Demo Woven Goods Limited", "2026-11-27", "BUY", 5000, 20.0, "Demo Quiet Fund"),
                   wb._bulk(5, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "BUY", 2000, 10.0, "Demo Quiet Fund")]
    page2, _ = open_page(setup=busy)
    open_bulk(page2)
    h = highlights(page2)
    assert h[2] == ["Most active client", "Demo Busy Fund", "3 deals in 2 stocks"]
    assert h[3] == ["Busiest session", "30 Nov", "3 deals · buy ₹ 0.0030 Cr · sell ₹ 0.0010 Cr"]


def test_a_client_on_both_sides_of_one_stock_is_counted_and_never_netted(open_page):
    def both(be):
        be.bulk = [wb._bulk(1, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "BUY", 100_000, 100.0, "Demo Dual Fund"),
                   wb._bulk(2, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "SELL", 50_000, 101.0, "Demo Dual Fund"),
                   wb._bulk(3, "DEMOFORGE", "Demo Forge Limited", "2026-11-27", "BUY", 10_000, 100.0, "Demo Other Fund")]
    page, be = open_page(setup=both)
    open_bulk(page)
    c = card(page, "Demo Forge Limited")
    assert side(c, "buy")["v"] == "₹ 1.10 Cr" and side(c, "sell")["v"] == "₹ 0.5050 Cr", "under one crore the figure keeps four decimals; nothing is netted"
    note = flat(c.locator(".bk-note").inner_text())
    assert note == "1 client appears on both sides in this period. Each side is totalled on its own."
    assert page.locator("#work .bk-note").count() == 1


def test_the_by_session_chart_draws_two_bars_a_day_from_zero_and_says_the_same_in_words(open_page):
    page, be = open_page()
    open_bulk(page)
    cols = page.locator("#work .bk-col")
    assert cols.count() == 3 and cols.first.locator(".bk-d").inner_text() == "26 Nov" and cols.last.locator(".bk-d").inner_text() == "30 Nov"
    label = page.get_attribute("#work .bk-sess", "aria-label")
    assert "30 Nov buy ₹ 84.97 Cr, sell ₹ 77.23 Cr" in label and "buy and sell shown separately" in label
    assert "26 Nov buy no value, sell ₹ 26.40 Cr" in label, "a side with nothing priced is said in words, not as zero"
    h = page.eval_on_selector_all("#work .bk-col:last-child .bk-bar", "els => els.map(e => e.style.height)")
    assert h == ["100%", "91%"] or len(h) == 2 and all(x.endswith("%") for x in h)
    assert "bars start at zero" in page.inner_text("#work .bk-key")


def test_each_stock_card_has_its_own_small_chart_from_zero_with_the_same_words(open_page):
    page, be = open_page()
    open_bulk(page)
    c = card(page, "Demo Forge Limited")
    label = c.locator(".bk-mini").get_attribute("aria-label")
    assert label == ("Value by session for Demo Forge Limited, buy and sell shown separately: 27 Nov buy ₹ 18.60 Cr, sell no value; 30 Nov buy ₹ 75.93 Cr, sell ₹ 77.23 Cr")
    assert c.locator(".bk-mini").get_attribute("role") == "img"
    h = c.locator(".bk-mp .bk-pair").last.evaluate("e => [...e.querySelectorAll('.bk-bar')].map(b => b.style.height)")
    assert h == ["98%", "100%"], "bars are scaled to the card's own largest value and start at zero"
    blank = card(page, "Demo SME Foods Limited")
    assert "27 Nov buy ₹ 2.45 Cr, sell no value" in blank.locator(".bk-mini").get_attribute("aria-label")

    def unpriced(be):
        be.bulk = [wb._bulk(1, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "SELL", 20_000, None, "Demo Quiet Fund")]
    page2, _ = open_page(setup=unpriced)
    open_bulk(page2)
    assert "No price was given" in page2.inner_text("#work .bk-mini") and page2.locator("#work .bk-mini .bk-bar").count() == 0


def test_a_card_s_small_chart_labels_each_session_up_to_six_and_only_the_ends_beyond_that_without_spilling(open_page):
    page, be = open_page()
    open_bulk(page)
    labels = card(page, "Demo Forge Limited").locator(".bk-pd").all_inner_texts()
    assert labels == ["27 Nov", "30 Nov"] and card(page, "Demo Forge Limited").locator(".bk-me").count() == 0

    def twelve(be):
        be.bulk = [wb._bulk(400 + i, "DEMOFORGE", "Demo Forge Limited", f"2026-11-{30 - i:02d}", "BUY" if i % 2 else "SELL", 1000 * (i + 1), 10.0, f"Demo Fund {i}") for i in range(12)]
    page2, _ = open_page(setup=twelve)
    open_bulk(page2)
    chip(page2, "Period", "Month")
    wait_until(page2, "document.querySelectorAll('#work .bk-pair').length === 12")
    c = card(page2, "Demo Forge Limited")
    assert c.locator(".bk-pd").count() == 0 and c.locator(".bk-me span").all_inner_texts() == ["19 Nov", "30 Nov"]
    assert page2.evaluate("[...document.querySelectorAll('#work .bk-card')].every(c => c.scrollWidth <= c.clientWidth + 1)") and page2.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


# =========================================================================================================== more detail ===
def test_a_card_adds_board_series_listing_date_and_where_stored_sector_industry_and_market_cap(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    reads = [r for r in be.log if r["path"].endswith("/stocks") and "series" in (r["query"].get("select") or "")]
    assert len(reads) == 1 and reads[0]["method"] == "GET", "one read for all the stocks that appear"
    assert reads[0]["query"]["select"] == "ticker,exchange,segment,board,series,listed_on,sector,industry,market_cap_cr"
    forge = flat(card(page, "Demo Forge Limited").locator(".bk-who").inner_text())
    assert "DEMOFORGE · Series EQ · Listed 14 Mar 1995" in forge and "Capital Goods · Industrial Machinery" in forge and "Cr market cap" in forge
    woven = flat(card(page, "Demo Woven Goods Limited").locator(".bk-who").inner_text())
    assert "DEMOWOVEN · Series BE · Listed 2 Jul 2012" in woven and "Textiles · Fabrics · ₹ 412.30 Cr market cap" in woven, "a stock off every list still shows what the stocks table stores"
    sme = card(page, "Demo SME Foods Limited")
    assert "DEMOSME · Series SM · Listed 19 Feb 2024" in flat(sme.locator(".bk-who").inner_text())
    assert sme.locator(".tag", has_text="SME").count() == 1 and card(page, "Demo Forge Limited").locator(".tag", has_text="SME").count() == 0
    assert "market cap" not in flat(sme.locator(".bk-who").inner_text()), "nothing is shown for what is not stored"


def test_a_stock_on_a_list_compares_its_last_price_with_each_side_s_average_without_a_verdict(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    forge = card(page, "Demo Forge Limited")
    line = flat(forge.locator(".bk-px").inner_text())
    assert line == "Last price ₹ 1,284.55 · 1.9% above the buy side average · 1.5% above the sell side average"
    assert card(page, "Demo Woven Goods Limited").locator(".bk-px").count() == 0, "no live price is stored for a stock off the lists"
    assert forge.locator(".bk-go").inner_text() == "On your list · open" and card(page, "Demo Woven Goods Limited").locator(".bk-go").count() == 0
    assert page.locator("#work .bk-go").count() == 2


def test_if_the_extra_read_fails_the_cards_still_show_every_deal(open_page):
    page, be = open_page(setup=lambda b: b.missing_columns.setdefault("stocks", set()).add("series"))
    open_bulk(page)
    assert names(page) == ["Demo Forge Limited", "Demo Woven Goods Limited", "Demo SME Foods Limited", "Demo Pharma Limited"]
    assert tiles(page)[1][1] == "7" and "Series" not in page.inner_text("#work .bk-cards") and "Listed" not in page.inner_text("#work .bk-cards")
    assert flat(card(page, "Demo Forge Limited").locator(".bk-who").inner_text()).startswith("Demo Forge Limited DEMOFORGE")
    assert page.problems == []


# ======================================================================================================== the other views ===
def test_by_client_gives_each_client_a_card_with_the_stocks_they_traded_and_their_own_sides(open_page):
    page, be = open_page()
    open_bulk(page)
    chip(page, "View", "By client")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-client').length === 7")
    assert names(page) == ["Demo Capital Partners LLP", "Demo Growth Fund A", "Demo Overseas Fund", "Demo Insurance Co Ltd", "Demo Trading LLP", "Demo Trading LLP (price not given)", "Demo Mutual Fund B"]
    c = card(page, "Demo Growth Fund A")
    text = flat(c.inner_text())
    assert "1 stock · latest 30 Nov · 1 deal in 1 session" in text and "Stocks traded: Demo Forge Limited" in text
    assert side(c, "buy")["v"] == "₹ 75.93 Cr" and side(c, "buy")["Stocks"] == "1" and "No deals" in c.locator(".bk-side.sell").inner_text()
    assert "7 clients · last 7 days" in flat(page.inner_text("#work"))
    chip(page, "Side", "Sell side")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-client').length === 3")
    assert names(page) == ["Demo Capital Partners LLP", "Demo Trading LLP (price not given)", "Demo Mutual Fund B"]


def test_all_deals_gives_each_line_a_card_newest_first_with_the_stock_the_client_the_side_and_the_figures(open_page):
    page, be = open_page()
    open_bulk(page)
    chip(page, "View", "All deals")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-deal').length === 7")
    cards = page.eval_on_selector_all("#work .bk-card.bk-deal", "els => els.map(e => e.innerText.replace(/\\s+/g, ' ').trim())")
    assert cards[0].startswith("30 Nov Buy Demo Woven Goods Limited") and cards[-1].startswith("26 Nov Sell") and "Demo Pharma Limited" in cards[-1]
    woven = card(page, "Demo Overseas Fund")
    assert "Shares 20,00,000" in flat(woven.inner_text()) and "Price ₹ 45.20" in flat(woven.inner_text()) and "Value ₹ 9.04 Cr" in flat(woven.inner_text())
    blank = next(c for c in cards if "price not given" in c)
    assert "Shares 20,000" in blank and "Value —" in blank, "no price, no value: a dash"
    assert all(("On your list" in c) == ("Demo Forge Limited" in c or "Demo Pharma Limited" in c) for c in cards), "only a stock on a list says so"


def test_a_card_opens_to_its_own_deals_and_the_keyboard_stays_on_its_button(open_page):
    page, be = open_page()
    open_bulk(page)
    c = card(page, "Demo Forge Limited")
    t = c.locator(".bk-tg")
    assert t.inner_text() == "Show 3 deals" and t.get_attribute("aria-expanded") == "false" and t.get_attribute("aria-controls") is None
    t.click()
    page.wait_for_selector("#work .bk-lines .bk-ln")
    c = card(page, "Demo Forge Limited")
    t = c.locator(".bk-tg")
    assert t.inner_text() == "Hide deals" and t.get_attribute("aria-expanded") == "true" and page.locator(f"#{t.get_attribute('aria-controls')}").count() == 1
    assert page.evaluate("document.activeElement.classList.contains('bk-tg')") and page.evaluate("document.activeElement.dataset.k") == "DEMOFORGE"
    lines = [flat(x) for x in c.locator(".bk-lines .bk-ln").all_inner_texts()]
    assert len(lines) == 3 and lines[0].startswith("30 Nov Sell Demo Capital Partners LLP") and "6,10,000 shares" in lines[0] and "at ₹ 1,266.10" in lines[0] and lines[0].endswith("₹ 77.23 Cr")
    assert lines[1].startswith("30 Nov Buy Demo Growth Fund A") and lines[2].startswith("27 Nov Buy Demo Insurance Co Ltd")
    assert card(page, "Demo Pharma Limited").locator(".bk-lines").count() == 0, "only the opened card shows its deals"
    t.click()
    wait_until(page, "!document.querySelector('#work .bk-lines')")
    chip(page, "View", "By client")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-client').length === 7")
    card(page, "Demo Trading LLP (price not given)").locator(".bk-tg").click()
    page.wait_for_selector("#work .bk-lines .bk-ln")
    assert "Demo SME Foods Limited" in flat(page.inner_text("#work .bk-lines")) and "price not given" in flat(page.inner_text("#work .bk-lines")) and "—" in page.inner_text("#work .bk-lines")


def test_a_long_list_of_deals_inside_one_card_stops_at_forty_and_says_so(open_page):
    def many(be):
        be.bulk = [wb._bulk(100 + i, "DEMOFORGE", "Demo Forge Limited", "2026-11-30", "BUY", 1000 + i, 10.0, f"Demo Fund {i}") for i in range(55)]
    page, be = open_page(setup=many)
    open_bulk(page)
    card(page, "Demo Forge Limited").locator(".bk-tg").click()
    page.wait_for_selector("#work .bk-lines .bk-ln")
    assert page.locator("#work .bk-lines .bk-ln").count() == 41 and "Showing the latest 40 of 55 deals." in page.inner_text("#work .bk-lines")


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
    assert "Showing the latest" not in note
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
    stock_reads = [r for r in be.log if r["path"].endswith("/stocks") and "series" in (r["query"].get("select") or "")]
    assert len(stock_reads) == 1, "one stock appears, so one small read for its details"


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
    wait_until(page, "document.querySelectorAll('#work .bk-cards .bk-card').length === 2")
    assert names(page) == ["Demo Forge Limited", "Demo Pharma Limited"]
    chip(page, "List", "All stocks")
    page.click("#work .bk-q")
    page.keyboard.type("overseas")
    wait_until(page, "document.querySelectorAll('#work .bk-cards .bk-card').length === 1")
    assert names(page) == ["Demo Woven Goods Limited"] and page.evaluate("document.activeElement.classList.contains('bk-q')"), "typing never drops the cursor"
    page.fill("#work .bk-q", "woven")
    wait_until(page, "document.querySelectorAll('#work .bk-cards .bk-card').length === 1")
    page.fill("#work .bk-q", "zzzz")
    wait_until(page, "document.querySelector('#work .empty-work')")
    assert "Nothing in this view" in page.inner_text("#work .empty-work")
    assert len([r for r in be.log if "/bulk_deals" in r["path"]]) == loads, "filters work on what is loaded"


def test_a_stock_on_the_list_opens_in_the_selected_stock_view(open_page):
    page, be = open_page()
    open_bulk(page)
    assert page.locator('#work .bk-co[data-t="DEMOWOVEN"]').count() == 1 and page.locator("#work .bk-go").count() == 2, "only stocks on a list offer to open"
    assert page.locator('#work .bk-co[data-t="DEMOFORGE"]').evaluate("e => e.tagName") == "SPAN", "the name is text; the button is the link"
    card(page, "Demo Forge Limited").locator(".bk-go").click()
    page.wait_for_selector("#work .co-h")
    assert "Demo Forge" in page.inner_text("#work .co-h")


def test_sorting_by_a_menu_and_a_direction_button_says_which_way_and_keeps_the_keyboard_where_it_was(open_page):
    page, be = open_page()
    open_bulk(page)
    opts = page.eval_on_selector_all('#work [data-bk="sort"] option', "els => els.map(e => e.textContent)")
    assert opts == ["Latest session", "Number of deals", "Buy side value", "Sell side value", "Name"]
    assert page.get_attribute('#work [data-bk="sort"]', "aria-label") is not None or page.locator('#work label:has([data-bk="sort"])').inner_text().startswith("Sort by")
    page.select_option('#work [data-bk="sort"]', "sell")
    wait_until(page, "document.querySelector('#work [data-bk=\"sort\"]').value === 'sell'")
    assert names(page) == ["Demo Forge Limited", "Demo Pharma Limited", "Demo SME Foods Limited", "Demo Woven Goods Limited"], "a side with nothing priced goes last, then by name"
    assert page.evaluate("document.activeElement.dataset.bk") == "sort"
    d = page.locator('#work [data-bk="dir"]')
    assert d.inner_text() == "↓" and "highest first" in d.get_attribute("aria-label")
    d.click()
    wait_until(page, "document.querySelector('#work [data-bk=\"dir\"]').textContent === '↑'")
    assert names(page) == ["Demo SME Foods Limited", "Demo Woven Goods Limited", "Demo Pharma Limited", "Demo Forge Limited"]
    assert "lowest first" in page.get_attribute('#work [data-bk="dir"]', "aria-label") and page.evaluate("document.activeElement.dataset.bk") == "dir"
    page.select_option('#work [data-bk="sort"]', "name")
    wait_until(page, "document.querySelector('#work [data-bk=\"sort\"]').value === 'name'")
    assert names(page) == ["Demo Forge Limited", "Demo Pharma Limited", "Demo SME Foods Limited", "Demo Woven Goods Limited"] and "A to Z" in page.get_attribute('#work [data-bk="dir"]', "aria-label")
    chip(page, "View", "All deals")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-deal').length === 7")
    assert page.eval_on_selector_all('#work [data-bk="sort"] option', "els => els.map(e => e.textContent)") == ["Date", "Value", "Shares"]
    assert page.get_attribute('#work [data-bk="sort"]', "value") is None and page.evaluate("document.querySelector('#work [data-bk=\"sort\"]').value") == "latest", "a new view starts newest first"
    page.select_option('#work [data-bk="sort"]', "value")
    wait_until(page, "document.querySelector('#work .bk-card.bk-deal .bk-co').textContent === 'Demo Forge Limited'")
    first = flat(page.locator("#work .bk-card.bk-deal").first.inner_text())
    assert "Demo Capital Partners LLP" in first and "Value ₹ 77.23 Cr" in first
    last = flat(page.locator("#work .bk-card.bk-deal").last.inner_text())
    assert "price not given" in last, "a line with no value goes last when sorted by value"


def test_a_long_list_is_shown_twenty_four_cards_at_a_time(open_page):
    def lots(be):
        be.bulk = [wb._bulk(200 + i, f"DEMO{i:03d}", f"Demo Stock {i:03d} Limited", "2026-11-30", "BUY", 1000, 10.0, "Demo Fund") for i in range(60)]
    page, be = open_page(setup=lots)
    open_bulk(page)
    assert len(names(page)) == 24 and "Show 24 more of 36 remaining" in page.inner_text("#work .bk-tb")
    stock_reads = [r for r in be.log if r["path"].endswith("/stocks") and "series" in (r["query"].get("select") or "")]
    assert len(stock_reads) == 1 and stock_reads[0]["query"]["ticker"].count(",") == 59, "all sixty stocks are asked for in one read of at most a hundred"
    page.click("#work .bk-more-btn")
    wait_until(page, "document.querySelectorAll('#work .bk-cards .bk-card').length === 48")
    assert "Show 12 more of 12 remaining" in page.inner_text("#work .bk-tb")
    page.click("#work .bk-more-btn")
    wait_until(page, "document.querySelectorAll('#work .bk-cards .bk-card').length === 60")
    assert page.locator("#work .bk-more-btn").count() == 0


def test_more_than_a_hundred_stocks_ask_for_their_details_a_hundred_at_a_time(open_page):
    def lots(be):
        be.bulk = [wb._bulk(300 + i, f"DEMO{i:03d}", f"Demo Stock {i:03d} Limited", "2026-11-30", "BUY", 1000, 10.0, "Demo Fund") for i in range(230)]
    page, be = open_page(setup=lots)
    open_bulk(page)
    reads = [r for r in be.log if r["path"].endswith("/stocks") and "series" in (r["query"].get("select") or "")]
    assert [r["query"]["limit"] for r in reads] == ["100", "100", "100"] and sum(r["query"]["ticker"].count(",") + 1 for r in reads) == 230
    assert page.problems == []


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
    page.wait_for_selector("#work .bk-cards .bk-card")
    assert page.problems == []


def test_an_empty_table_says_so_in_words(open_page):
    page, be = open_page(setup=lambda b: setattr(b, "bulk", []))
    page.click('#work .subtabs button[data-sub="bulk"]')
    wait_until(page, "document.querySelector('#work .empty-work') && document.querySelector('#work .empty-work').textContent.includes('No bulk deals stored yet')")
    assert "No bulk deals stored yet" in page.inner_text("#work") and page.locator("#work .bk-cards").count() == 0
    assert not [r for r in be.log if r["path"].endswith("/stocks") and "series" in (r["query"].get("select") or "")], "nothing to describe, so nothing is asked"


def test_hostile_or_broken_rows_are_shown_as_plain_text_or_left_out(open_page):
    def hostile(be):
        be.bulk = [wb._bulk(1, "DEMOEVIL", "<img src=x onerror=alert(1)> Demo Evil Limited", "2026-11-30", "BUY", 1000, 10.0, "<script>window.pwned=1</script> Demo Fund"),
                   {**wb._bulk(2, "DEMOEVIL", "x", "2026-11-30", "BUY", 1000, 10.0, "c"), "side": "HOLD"},
                   {**wb._bulk(3, "DEMOEVIL", "x", "2026-11-30", "BUY", 1000, 10.0, "c"), "quantity": "lots"},
                   {**wb._bulk(4, "DEMOEVIL", "x", "garbage", "BUY", 1000, 10.0, "c")},
                   wb._bulk(5, "DEMOLONG", "N" * 400, "2026-11-30", "SELL", 5, 1.0, "C" * 400)]
        be.stocks["DEMOEVIL"] = {**wb._stock("DEMOEVIL", "x", None, None, '<b onmouseover="window.pwned=1">Sector</b>', "<i>Industry</i>", 5.0, None, None, None), "series": "<u>EQ</u>", "listed_on": "<script>"}
    page, be = open_page(setup=hostile)
    open_bulk(page)
    assert page.evaluate("window.pwned") is None and page.locator("#work img").count() == 0 and page.locator("#work script").count() == 0 and page.locator("#work .bk-who b, #work .bk-who i, #work .bk-who u").count() == 0
    assert tiles(page)[1][1] == "2", "only the two well-formed lines are counted"
    assert "<img" in page.inner_text("#work .bk-cards") and max(len(n) for n in names(page)) <= 160
    assert "<b onmouseover" in page.inner_text("#work .bk-cards") and "Listed" not in page.inner_text("#work .bk-cards"), "a listing date that is not a date is left out"
    chip(page, "View", "By client")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-client').length === 2")
    assert max(len(n) for n in names(page)) <= 160
    chip(page, "View", "All deals")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-deal').length === 2")
    assert page.evaluate("window.pwned") is None and page.problems == []


def test_nothing_is_written_and_every_word_is_plain_neutral_wording_in_crores(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    texts = [page.inner_text("#work")]
    card(page, "Demo Forge Limited").locator(".bk-tg").click()
    page.wait_for_selector("#work .bk-lines .bk-ln")
    texts.append(page.inner_text("#work"))
    chip(page, "View", "By client")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-client').length === 7")
    texts.append(page.inner_text("#work"))
    chip(page, "View", "All deals")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-deal').length === 7")
    texts.append(page.inner_text("#work"))
    for text in texts:
        assert not BANNED.search(text), BANNED.search(text).group(0)
        assert "lakh" not in text.lower() and " Cr" in text and "million" not in text.lower() and "billion" not in text.lower()
    assert "₹ crore" in texts[-1] and "Information only" in texts[-1] and "never added or netted" in texts[-1]
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert all(r["method"] == "GET" for r in rest) and not be.foreign and page.problems == []


def test_sign_out_clears_what_was_loaded_and_the_next_sign_in_loads_afresh(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    n = len([r for r in be.log if "/bulk_deals" in r["path"]])
    page.click("#signout") if page.locator("#signout").count() else page.click("text=Sign out")
    page.wait_for_selector("#login:not([hidden])")
    assert page.evaluate("document.body.innerText.includes('Demo Forge Limited')") is False
    assert n == 1


# =============================================================================================== design and small screens ===
def test_the_cards_use_the_brand_colours_type_tabular_numerals_and_no_red_or_green_for_buy_or_sell(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    css = page.evaluate("""() => {
        const q = s => getComputedStyle(document.querySelector(s));
        return { font: q('.bk-card').fontFamily, num: q('.bk-card').fontVariantNumeric, name: q('.bk-n').color, bg: q('.bk-card').backgroundColor, line: q('.bk-card').borderTopColor,
                 sv: q('.bk-side.buy .bk-sv').color, svF: q('.bk-side.buy .bk-sv').fontFamily, topBuy: q('.bk-side.buy').borderTopColor, topSell: q('.bk-side.sell').borderTopColor,
                 tile: q('.bk-tile').backgroundColor, tileV: q('.bk-tile .v').color, tileF: q('.bk-tile .v').fontFamily, buy: q('.bk-bar.buy').backgroundColor, sell: q('.bk-bar.sell').backgroundColor,
                 tab: q('.subtabs button[aria-selected="true"]').color, radius: q('.bk-card').borderTopLeftRadius }
    }""")
    assert "IBM Plex Sans" in css["font"] and "tabular-nums" in css["num"] and "Instrument Serif" in css["tileF"] and "Instrument Serif" in css["svF"]
    assert css["name"] == "rgb(6, 54, 49)" and css["bg"] == "rgb(255, 255, 255)" and css["line"] == "rgb(226, 218, 205)" and css["tile"] == "rgb(255, 255, 255)" and css["tileV"] == "rgb(6, 54, 49)"
    assert css["sv"] == "rgb(6, 54, 49)"
    assert css["buy"] == "rgb(6, 54, 49)" and css["sell"] == "rgb(100, 144, 139)", "the two sides are two greens of the brand, never red and green"
    assert css["topBuy"] == "rgb(6, 54, 49)" and css["topSell"] == "rgb(100, 144, 139)"
    assert css["tab"] == "rgb(6, 54, 49)"
    assert page.evaluate("[...document.styleSheets].every(s => [...s.cssRules].every(r => !/gradient|neon|box-shadow:[^;]*rgba\\(0, ?0, ?0/.test(r.cssText)))")


def test_on_a_laptop_nothing_spills_sideways_and_the_cards_sit_in_columns(open_page):
    page, be = open_page(setup=details)
    open_bulk(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    work = page.locator("#work").bounding_box()
    boxes = [b.bounding_box() for b in page.locator("#work .bk-cards .bk-card").all()]
    assert len(boxes) == 4
    for b in boxes:
        assert b["x"] >= work["x"] - 1 and b["x"] + b["width"] <= work["x"] + work["width"] + 1
    assert len({round(b["x"]) for b in boxes}) >= 2, "more than one card across on a laptop"
    tl = [b.bounding_box() for b in page.locator("#work .bk-tile").all()]
    assert len({round(b["y"]) for b in tl}) == 1 and len(tl) == 4, "four tiles in one row on a laptop"
    hl = [b.bounding_box() for b in page.locator("#work .bk-h").all()]
    assert len({round(b["y"]) for b in hl}) == 1 and len(hl) == 4, "four plain facts in one row on a laptop"
    assert page.problems == []


def test_on_a_phone_the_tiles_make_two_rows_each_card_fills_the_width_and_nothing_scrolls_sideways(open_page):
    page, be = open_page(viewport=(390, 844), setup=details)
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .subtabs")
    open_bulk(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    tl = [b.bounding_box() for b in page.locator("#work .bk-tile").all()]
    assert len({round(b["y"]) for b in tl}) == 2
    hl = [b.bounding_box() for b in page.locator("#work .bk-h").all()]
    assert len({round(b["y"]) for b in hl}) == 4, "the four plain facts stack one above the other on a phone, so a long name has the whole width"
    for e in page.locator("#work .bk-top, #work .bk-ctl > *, #work .subtabs, #work .bk-tile, #work .bk-card, #work .bk-side").all():
        b = e.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 391
    cards = [b.bounding_box() for b in page.locator("#work .bk-cards .bk-card").all()]
    assert len({round(b["x"]) for b in cards}) == 1, "one card across on a phone"
    assert page.evaluate("[...document.querySelectorAll('#work .bk-card')].every(c => c.scrollWidth <= c.clientWidth + 1)")
    card(page, "Demo Forge Limited").locator(".bk-tg").click()
    page.wait_for_selector("#work .bk-lines .bk-ln")
    chip(page, "View", "All deals")
    wait_until(page, "document.querySelectorAll('#work .bk-card.bk-deal').length === 7")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []


def test_on_a_very_narrow_phone_the_two_sides_stack_and_nothing_spills(open_page):
    page, be = open_page(viewport=(360, 740), setup=details)
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .subtabs")
    open_bulk(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    c = card(page, "Demo Forge Limited")
    b, s = c.locator(".bk-side.buy").bounding_box(), c.locator(".bk-side.sell").bounding_box()
    assert page.evaluate("window.innerWidth") >= 360 and (abs(b["x"] - s["x"]) <= 1 or b["x"] + b["width"] <= s["x"] + 1), "the two sides sit one above the other or one beside the other, never over each other"
    assert page.problems == []
