"""The Filings search bar: one wide bar over the table that stays in view, with suggestions, words matched in any order, the typed words
picked out in the rows, filter chips, and a one-click way to include filings the period hides.

The first test needs no browser. The rest open the real page in Chrome (skipped, not failed, on a machine without one) with the
invented companies of the dashboard tests, at laptop and phone width. The page is served from a local folder; nothing here touches the
network. Fixed time is 26 Nov 2026, so the default 90 days reach back to 28 Aug: Old Steel (1 Aug) and Ancient (2024) are outside it."""
from __future__ import annotations

import time

import pytest

import wl_backend as wb
from radar.site import build_site
from test_dashboard_upgrades import NOW, build_index, chrome, no_overflow, open_page, origin  # noqa: F401  (fixtures)
from test_site import entry


def rows(page):
    return page.eval_on_selector_all("#tbl tbody tr", "els => els.map(e => e.innerText.replace(/\\s+/g, ' ').trim())")


def type_in(page, text):
    page.click("#c-q")
    page.keyboard.type(text, delay=15)
    page.wait_for_timeout(260)            # the page waits a moment after the last key before it filters


def settle(page):
    page.wait_for_timeout(260)


def ptext(page, sel):
    return page.inner_text(sel).replace("\n", " ").strip()


# ----- the markup

def test_the_search_bar_is_above_the_table_and_the_header_keeps_only_the_column_filters(tmp_path):
    html = build_index(tmp_path / "i.html", False)
    assert html.index('id="c-q"') < html.index('id="triage"') < html.index('id="tbl"'), "the bar is the first thing over the table"
    head = html[html.index('<tr class="cf">'):html.index("</thead>")]
    assert 'id="c-q"' not in head and 'id="c-s"' in head and 'id="c-b"' in head, "the table header holds column filters only"
    assert 'role="combobox"' in html and 'aria-controls="fs-list"' in html and 'role="listbox"' in html


# ----- laptop

def test_the_bar_is_wide_alone_and_over_the_table(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    box = page.locator("#c-q").bounding_box()
    panel = page.locator("#c-q").evaluate("e => e.closest('.panel').getBoundingClientRect().width")
    assert box["height"] >= 44 and box["width"] >= panel * 0.8, (box, panel)
    assert page.locator("#tbl #c-q").count() == 0
    assert page.get_attribute("#c-q", "placeholder") == "Search a company, sector, city or lead manager"
    assert page.locator("#fs-x").is_hidden() and page.locator(".fs-key").is_visible(), "an empty bar shows the / hint and no clear button"
    assert page.problems == []


def test_the_bar_stays_in_view_while_the_rows_scroll(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    page.evaluate("window.scrollTo(0, 700)")
    page.wait_for_timeout(150)
    top, bottom = page.evaluate("[document.querySelector('#fs').getBoundingClientRect().top, document.querySelector('.appbar').getBoundingClientRect().bottom]")
    assert abs(top - bottom) <= 1.5, "stuck just under the top bar"
    assert page.locator("#c-q").is_visible()


def test_every_typed_word_must_be_found_in_any_order_and_in_any_column(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    assert len(rows(page)) == 5
    type_in(page, "steel rhp")
    assert len(rows(page)) == 1 and "Rhp Steel" in rows(page)[0]
    page.fill("#c-q", "")
    type_in(page, "rhp steel")
    assert len(rows(page)) == 1 and "Rhp Steel" in rows(page)[0], "order does not matter"
    page.fill("#c-q", "")
    type_in(page, "engineering fresh")                         # a sector word and a name word
    assert len(rows(page)) == 1 and "Fresh Engineering" in rows(page)[0]
    page.fill("#c-q", "")
    type_in(page, "  FRESH   limited  ")                      # case and spacing do not matter
    assert len(rows(page)) == 2
    page.fill("#c-q", "")
    type_in(page, "fresh zzzzz")
    assert rows(page) == ["No filings match these filters. Widen the period or reset the filters."]
    assert "Try fewer words" in ptext(page, "#fs-info")
    assert page.problems == []


def test_the_typed_words_are_picked_out_in_name_sector_and_lead_manager(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    type_in(page, "axis hotels")
    marks = page.eval_on_selector_all("#tbl tbody mark", "els => els.map(e => e.textContent)")
    assert sorted(m.lower() for m in marks) == ["axis", "hotels"], marks
    assert len(rows(page)) == 1 and "Foodlink" in rows(page)[0]
    page.fill("#c-q", "")
    type_in(page, "fresh")
    assert [m.lower() for m in page.eval_on_selector_all("#tbl tbody td.co .co-n mark", "els => els.map(e => e.textContent)")] == ["fresh", "fresh"]
    assert page.problems == []


def test_suggestions_group_companies_sectors_and_lead_managers_and_a_company_is_picked_with_the_keyboard(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    type_in(page, "steel")
    assert page.locator("#fs-pop").is_visible() and page.get_attribute("#c-q", "aria-expanded") == "true"
    groups = page.eval_on_selector_all("#fs-list .fs-g", "els => els.map(e => e.textContent)")
    assert groups == ["Companies", "Sectors"], groups
    opts = page.eval_on_selector_all("#fs-list .fs-o", "els => els.map(e => e.querySelector('b').textContent)")
    assert sorted(opts) == ["Old Steel Limited", "Rhp Steel Limited", "Steel"], opts
    page.fill("#c-q", "")
    type_in(page, "rhp")
    assert page.eval_on_selector_all("#fs-list .fs-o b", "els => els.map(e => e.textContent)") == ["Rhp Steel Limited"]
    page.keyboard.press("ArrowDown")
    assert page.get_attribute("#fs-o0", "aria-selected") == "true" and page.get_attribute("#c-q", "aria-activedescendant") == "fs-o0"
    page.keyboard.press("Enter")
    settle(page)
    assert page.input_value("#c-q") == "Rhp Steel Limited" and page.locator("#fs-pop").is_hidden()
    assert page.get_attribute("#c-q", "aria-expanded") == "false"
    assert len(rows(page)) == 1 and "Rhp Steel" in rows(page)[0]
    assert page.evaluate("document.activeElement.id") == "c-q", "the cursor stays in the bar"
    assert page.problems == []


def test_picking_a_sector_or_a_lead_manager_sets_that_filter_and_empties_the_words(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    type_in(page, "hotel")
    page.click('#fs-list .fs-o:has-text("Hotels")')
    settle(page)
    assert page.input_value("#c-q") == "" and page.input_value("#c-s") == "Hotels"
    assert "Sector:" in ptext(page, "#fs-chips") and "Hotels" in ptext(page, "#fs-chips")
    assert len(rows(page)) == 1 and "Foodlink" in rows(page)[0]
    page.click('#fs-chips .fc:has-text("Sector")')
    settle(page)
    assert page.input_value("#c-s") == "all" and len(rows(page)) == 5
    type_in(page, "axis")
    assert page.eval_on_selector_all("#fs-list .fs-g", "els => els.map(e => e.textContent)") == ["Lead managers"]
    page.click('#fs-list .fs-o:has-text("Axis Capital")')
    settle(page)
    assert page.input_value("#c-b") == "Axis Capital" and page.input_value("#c-q") == ""
    assert "Lead manager:" in ptext(page, "#fs-chips") and len(rows(page)) == 1
    assert page.problems == []


def test_escape_closes_the_list_then_clears_the_words_and_the_clear_button_does_the_same(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    type_in(page, "steel")
    assert page.locator("#fs-pop").is_visible() and page.locator("#fs-x").is_visible() and page.locator(".fs-key").is_hidden()
    page.keyboard.press("Escape")
    assert page.locator("#fs-pop").is_hidden() and page.input_value("#c-q") == "steel"
    page.keyboard.press("Escape")
    settle(page)
    assert page.input_value("#c-q") == "" and len(rows(page)) == 5 and page.locator("#fs-x").is_hidden()
    type_in(page, "fresh")
    assert len(rows(page)) == 2
    page.click("#fs-x")
    settle(page)
    assert page.input_value("#c-q") == "" and len(rows(page)) == 5 and page.evaluate("document.activeElement.id") == "c-q"
    assert page.problems == []


def test_the_slash_key_jumps_to_the_bar_unless_another_box_has_the_cursor(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    page.locator("body").click(position={"x": 5, "y": 400})
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement.id") == "c-q" and page.input_value("#c-q") == "", "the slash itself is not typed"
    page.click("#c-b")
    page.keyboard.type("a/b")
    assert page.input_value("#c-b") == "a/b" and page.evaluate("document.activeElement.id") == "c-b"
    page.fill("#c-b", "")
    page.click('#f-mode button[data-v="bankers"]')
    page.locator("body").click(position={"x": 5, "y": 400})
    page.keyboard.press("/")
    assert page.evaluate("document.activeElement.id") != "c-q", "not on the other views"


def test_filings_the_period_hides_are_offered_in_one_click(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    assert "Period:" in ptext(page, "#fs-chips") and ptext(page, "#fs-info") == "", "nothing to say until something is searched"
    type_in(page, "old steel")
    assert rows(page) == ["No filings match these filters. Widen the period or reset the filters."]
    info = ptext(page, "#fs-info")
    assert info.startswith("0 matches, last 90 days") and "Include 1 earlier filing" in info
    page.keyboard.press("Escape")                              # the suggestions cover the line until they are put away
    page.click('#fs-info button:has-text("Include 1 earlier filing")')
    settle(page)
    assert page.input_value("#c-r") == "all" and len(rows(page)) == 1 and "Old Steel" in rows(page)[0]
    assert "Period:" not in ptext(page, "#fs-chips") and "earlier" not in ptext(page, "#fs-info")
    page.fill("#c-q", "")
    type_in(page, "steel")
    assert ptext(page, "#fs-info") == "2 matches", "with every period in, nothing is left to include"
    assert page.problems == []


def test_a_search_that_finds_some_and_misses_some_says_how_many_are_outside_the_period(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    type_in(page, "steel")
    info = ptext(page, "#fs-info")
    assert info.startswith("1 match, last 90 days") and "Include 1 earlier filing" in info, info
    assert len(rows(page)) == 1 and "Rhp Steel" in rows(page)[0]


def test_chips_name_every_filter_that_is_on_and_each_one_takes_its_filter_off(open_page):
    page = open_page("on", "#v=filings")
    page.wait_for_selector("#c-q")
    page.select_option("#c-k", "rhp")
    page.select_option("#c-l", "g:M")
    settle(page)
    chips = page.eval_on_selector_all("#fs-chips .fc", "els => els.map(e => e.textContent.replace(/\\s+/g, ' ').trim())")
    assert chips == ["Period: Last 90 days", "Listing: Mainboard", "Status: RHP filed"], chips
    assert page.eval_on_selector_all("#fs-chips .fc", "els => els.map(e => e.getAttribute('aria-label'))")[2] == "Remove filter Status: RHP filed"
    page.click('#fs-chips .fc:has-text("Status")')
    settle(page)
    assert page.input_value("#c-k") == "all" and page.input_value("#c-l") == "g:M"
    page.click('#fs-chips .fc:has-text("Period")')
    settle(page)
    assert page.input_value("#c-r") == "all"
    page.click('#fs-chips button:has-text("Reset all")')
    settle(page)
    assert page.input_value("#c-r") == "90" and page.input_value("#c-l") == "all" and page.input_value("#c-q") == ""
    assert page.problems == []


def test_a_link_with_words_in_it_opens_with_the_bar_filled_and_the_rows_filtered(open_page):
    page = open_page("on", "#v=filings&q=rhp+steel")
    page.wait_for_selector("#c-q")
    assert page.input_value("#c-q") == "rhp steel" and page.locator("#fs-x").is_visible()
    assert len(rows(page)) == 1 and "Rhp Steel" in rows(page)[0]
    type_in(page, " limited")
    assert "q=rhp+steel+limited" in page.evaluate("location.hash")
    assert page.problems == []


def test_a_company_name_made_of_markup_stays_text_in_the_rows_and_the_suggestions(chrome, tmp_path):
    state = {"seen": {}}
    for name, key in (("<img src=x onerror=window.__pwn=1> Hostile Limited", "h"), ("Plain Limited", "p")):
        state["seen"][f"{key}|drhp_filed|2026-11-24"] = entry(name, "drhp_filed", filed_on="2026-11-24", first_seen="2026-11-24T10:00:00+05:30", info={"sector": "Tools"})
    root = tmp_path / "evil"
    root.mkdir()
    build_site(state, str(root / "index.html"), NOW, force_open=True)
    (root / "assets").symlink_to(wb.REPO / "docs" / "assets")
    server, url = wb.serve(root)
    try:
        ctx = chrome.new_context(viewport={"width": 1440, "height": 900}, timezone_id="Asia/Kolkata")
        page = ctx.new_page()
        problems = []
        page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") and "Failed to load resource" not in m.text else None)
        page.clock.set_fixed_time(NOW)
        page.goto(url + "/index.html#v=filings")
        page.wait_for_selector("#c-q")
        page.click("#c-q")
        page.keyboard.type("img src", delay=15)
        page.wait_for_timeout(300)
        assert page.locator("#fs-list img, #tbl img").count() == 0 and page.evaluate("window.__pwn") is None
        assert page.locator("#fs-list .fs-o").count() == 1 and "<img" in page.inner_text("#fs-list .fs-o b")
        assert [m.lower() for m in page.eval_on_selector_all("#tbl mark", "els => els.map(e => e.textContent)")] == ["img", "src"]
        time.sleep(0.2)
        assert problems == []
        ctx.close()
    finally:
        server.shutdown()


# ----- phone

def test_the_bar_fits_a_phone_sticks_under_its_taller_top_bar_and_keeps_text_big_enough_not_to_zoom(open_page):
    page = open_page("on", "#v=filings", (390, 844))
    page.wait_for_selector("#c-q")
    assert no_overflow(page)
    assert page.get_attribute("#c-q", "placeholder") == "Search filings"
    box = page.locator("#c-q").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 391 and box["width"] >= 300 and box["height"] >= 44, box
    assert float(page.evaluate("parseFloat(getComputedStyle(document.querySelector('#c-q')).fontSize)")) >= 16
    type_in(page, "steel")
    pop = page.locator("#fs-pop").bounding_box()
    assert pop["x"] >= 0 and pop["x"] + pop["width"] <= 391 and no_overflow(page)
    page.keyboard.press("Escape")
    page.evaluate("window.scrollTo(0, 900)")
    page.wait_for_timeout(150)
    top, bottom = page.evaluate("[document.querySelector('#fs').getBoundingClientRect().top, document.querySelector('.appbar').getBoundingClientRect().bottom]")
    assert abs(top - bottom) <= 1.5 and page.locator("#c-q").is_visible(), (top, bottom)
    assert page.problems == []
