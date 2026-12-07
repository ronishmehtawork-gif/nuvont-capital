"""Company View layout, in a real browser: the quote strip, the sticky section chips, the Executive Snapshot and the full-width chart under them,
What changed as a band of cards, the two columns below on a laptop and the single column with a mini header on a phone, and Catalysts last of all.

Every company and figure is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in India. Set WL_SHOTS to a folder to keep
the screenshots these tests take at 1440 and 390."""
from __future__ import annotations

import os

import wl_backend as wb
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    chrome, open_company, open_page, origin, wait_until)

BOX = """(sel) => { const e = document.querySelector(sel); if (!e) return null; const b = e.getBoundingClientRect();
  return { l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height }; }"""
TITLES = """(i) => Array.from(document.querySelector('.grid2').children[i].querySelectorAll(':scope > .panel > .ph h2')).map(h => h.textContent)"""
CHIPS = """() => Array.from(document.querySelectorAll('.co-nav button')).map(b => [b.dataset.s, b.textContent, b.getAttribute('aria-current')])"""
TOP = ["Executive Snapshot", "Price history", "Technicals & Pivot Levels"]
LEFT = ["AI Market Brief", "Results", "What changed", "Money Trail", "Ownership"]
RIGHT = ["Range", "Trading activity", "Block deals", "Team call-outs", "My note"]
KEYS = ["overview", "brief", "results", "changed", "money", "ownership", "trading", "team", "catalysts"]
LABELS = ["Overview", "Brief", "Results", "What Changed", "Money Trail", "Ownership", "Trading", "Team", "Catalysts"]


def box(page, sel):
    return page.evaluate(BOX, sel)


def shot(page, name):
    folder = os.environ.get("WL_SHOTS")
    if folder:
        os.makedirs(folder, exist_ok=True)
        page.screenshot(path=os.path.join(folder, name + ".png"))


def scroll_to(page, y):
    y = min(y, page.evaluate("document.documentElement.scrollHeight - window.innerHeight"))
    page.evaluate(f"window.scrollTo(0, {y})")
    wait_until(page, f"Math.abs(window.scrollY - {y}) < 2")
    page.wait_for_timeout(120)  # the page reads the scroll position on the next frame


def lands_under_the_chips(page, key):
    """The section starts just under the pinned bars, or, when it is too near the end of the page to get that high, the page is scrolled to its end."""
    tgt, nav = box(page, "#co-" + key), box(page, ".co-nav")
    at_end = page.evaluate("window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2")
    return nav["b"] <= tgt["t"] and (tgt["t"] < nav["b"] + 40 or at_end)


def no_overflow(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def current(page):
    return [c[0] for c in page.evaluate(CHIPS) if c[2] == "true"]


# ----- laptop, 1440 -----------------------------------------------------------------------------------------------------------------

def test_laptop_quote_strip_is_one_row_with_name_links_price_change_and_freshness_and_no_day_range(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    t = " ".join(page.inner_text(".co-h").split())
    for want in ["Demo Forge Industries Ltd", "DEMOFORGE · NSE", "Screener", "₹ 1,284.55", "+₹22.45 (+1.78%) vs prev close", "~15 min delayed · 1 Dec, 11:19 AM"]:
        assert want in t, want
    assert "Day range" not in t and "₹ 1,246.95" not in t and "₹ 1,299.96" not in t, "today's range is not in the quote strip"
    assert page.locator(".co-day").count() == 0 and page.locator(".co-h .track").count() == 0
    strip, ident, px = (box(page, s) for s in (".co-h", ".co-id", ".co-px"))
    assert ident["r"] <= px["l"], "name and price sit side by side"
    assert all(strip["l"] <= b["l"] and b["r"] <= strip["r"] for b in (ident, px)), "nothing spills out of the strip"
    assert strip["h"] < 170, "one compact row"
    assert page.locator("#work .track i").count() == 2, "today's and the 52-week range stay in the Range panel"
    assert no_overflow(page)
    shot(page, "company_1440_top")


def test_laptop_snapshot_chart_and_technicals_sit_under_the_chips_above_two_columns_with_the_change_cards_under_results_and_catalysts_closes_the_page(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert page.evaluate("Array.from(document.querySelectorAll('.top-stack > .panel > .ph h2')).map(h => h.textContent)") == TOP
    nav, snap, chart, tech, grid = (box(page, s) for s in (".co-nav", ".top-stack > .panel:nth-child(1)", ".top-stack > .panel:nth-child(2)", ".top-stack > .panel:nth-child(3)", ".grid2"))
    assert nav["b"] <= snap["t"] < snap["b"] <= chart["t"] < chart["b"] <= tech["t"] < tech["b"] <= grid["t"], "chips, snapshot, chart, technicals, then the two columns"
    res, chg, money = (box(page, s) for s in ("#co-results", "#co-changed", "#co-money"))
    assert res["b"] <= chg["t"] < chg["b"] <= money["t"] and abs(res["l"] - chg["l"]) < 1 and abs(res["w"] - chg["w"]) < 1, "What changed sits directly under Results, in the same column and width, above Money Trail"
    strip = box(page, ".co-h")
    assert abs(snap["l"] - strip["l"]) < 1 and abs(snap["w"] - strip["w"]) < 1 and abs(chart["w"] - strip["w"]) < 1, "snapshot and chart are as wide as the strip"
    svg = box(page, ".top-stack svg.chart")
    assert svg["w"] > 900 and svg["w"] <= chart["w"], "the price line uses the whole panel, not a side-by-side half"
    assert abs(box(page, ".top-stack svg.volbars")["w"] - svg["w"]) < 1, "the volume bars share the line's width"
    assert page.evaluate("document.querySelector('.top-stack svg.chart').getBoundingClientRect().height") < 330
    assert [h.inner_text() for h in page.locator(".top-stack .stats dt").all()] == ["Over 1Y", "All-time high", "All-time low"], "the since / high / low strip sits under the chart"
    assert box(page, ".top-stack .stats")["t"] > svg["b"]
    assert page.evaluate(TITLES, 0) == LEFT and page.evaluate(TITLES, 1) == RIGHT
    g = page.evaluate("Array.from(document.querySelector('.grid2').children).map(c => { const b = c.getBoundingClientRect(); return [b.left, b.top, b.width]; })")
    assert g[0][0] < g[1][0] and g[0][2] > g[1][2] > 300, "the left column is the wider one"
    assert abs(g[0][1] - g[1][1]) < 1, "both start at the same height"
    s = box(page, ".co-h")
    assert g[1][0] + g[1][2] <= s["r"] + 1, "the columns stay inside the strip's width"
    cols_end = max(box(page, ".grid2 > .stack:nth-child(1)")["b"], box(page, ".grid2 > .stack:nth-child(2)")["b"])
    team, note = box(page, "#co-team"), page.locator(".grid2 .panel:has(h2:text-is('My note'))").bounding_box()
    cat = box(page, "#co-catalysts")
    assert page.evaluate("Array.from(document.querySelectorAll('#work > div > .panel > .ph h2, #work > .panel > .ph h2')).map(h => h.textContent).slice(-1)[0]") == "Catalysts"
    assert cat["t"] >= cols_end and cat["t"] >= team["b"] and cat["t"] >= note["y"] + note["height"] - 1, "Catalysts starts below Team call-outs and My note"
    assert abs(cat["w"] - strip["w"]) < 1 and abs(cat["l"] - strip["l"]) < 1, "and runs across both columns"
    assert page.evaluate("(() => { const all = [...document.querySelectorAll('#work .panel')].map(p => p.getBoundingClientRect().bottom); return Math.max(...all) <= document.querySelector('#co-catalysts').getBoundingClientRect().bottom + 1; })()"), "nothing is below it"
    assert page.evaluate(CHIPS) == [[k, lab, "true" if k == "overview" else None] for k, lab in zip(KEYS, LABELS)]
    assert page.evaluate("getComputedStyle(document.querySelector('#co-mini')).display") == "none", "the mini header is for phones"
    assert no_overflow(page)


def test_laptop_chips_stay_under_the_app_bar_and_jump_to_their_sections(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    bar = box(page, ".appbar")["b"]
    first = box(page, ".co-nav")["t"]
    assert first > bar + 100, "at the top of the page the chips sit under the strip"
    scroll_to(page, 1300)
    nav = box(page, ".co-nav")
    assert abs(nav["t"] - bar) < 1.5 and nav["h"] == 44, "stuck right under the app bar"
    assert abs(box(page, ".co-nav")["l"] - box(page, ".co-h")["l"]) < 1 and abs(nav["w"] - box(page, ".co-h")["w"]) < 1, "as wide as the strip"
    assert page.evaluate("getComputedStyle(document.querySelector('.co-nav')).backgroundColor") == "rgb(244, 238, 230)"
    n = len(be.log)
    for key in ["changed", "brief", "results", "money", "ownership", "trading", "team", "catalysts"]:
        page.click(f'.co-nav button[data-s="{key}"]')
        page.wait_for_timeout(150)
        assert lands_under_the_chips(page, key), f"{key}: the section starts just under the chips"
        assert current(page) == [key]
        if key in ("catalysts", "team", "ownership", "changed"):
            shot(page, "company_1440_" + key)
    page.click('.co-nav button[data-s="overview"]')
    wait_until(page, "window.scrollY === 0")
    page.wait_for_timeout(150)
    assert current(page) == ["overview"]
    assert len(be.log) == n, "chips and scrolling cost no requests"


def test_laptop_the_current_chip_follows_the_scroll(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert current(page) == ["overview"]
    top_of = lambda sel: page.evaluate(f"document.querySelector('{sel}').getBoundingClientRect().top + window.scrollY")  # noqa: E731
    scroll_to(page, int(top_of("#co-changed") - 100))
    assert current(page) == ["changed"]
    scroll_to(page, int(top_of("#co-ownership") - 100))
    assert current(page) == ["ownership"]
    scroll_to(page, int(top_of("#co-trading") - 100))
    assert current(page) == ["trading"]
    scroll_to(page, int(top_of("#co-catalysts") - 100))
    assert current(page) == ["catalysts"]
    scroll_to(page, 0)
    assert current(page) == ["overview"]
    scroll_to(page, 100000)
    assert current(page) == ["catalysts"], "at the very end the last chip is the current one, and the last panel is Catalysts"


def test_the_results_chip_is_left_out_when_a_company_has_no_results_table(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    assert [c[0] for c in page.evaluate(CHIPS)] == KEYS
    page.click("#rail-list li.row:has-text('DEMOCHEM') .row-main")
    wait_until(page, "document.querySelector('#work h1') && document.querySelector('#work h1').textContent.includes('Chem')")
    wait_until(page, "document.querySelector('#work').innerText.includes('Loading') === false")
    keys = [c[0] for c in page.evaluate(CHIPS)]
    has = page.locator("#co-results").count() == 1
    assert ("results" in keys) == has, "a chip only for a section that is on the page"
    assert keys[0] == "overview" and keys[-1] == "catalysts"
    assert keys == [k for k in KEYS if k != "results" or has], "the others keep the agreed order"


def test_chips_move_below_the_connection_banner_when_it_shows(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    be.offline = True
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner:not([hidden])")
    scroll_to(page, 1300)
    ban, nav = box(page, "#banner"), box(page, ".co-nav")
    assert abs(nav["t"] - ban["b"]) < 1.5, "stuck under the banner, not behind it"
    be.offline = False
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner", state="hidden")
    page.wait_for_timeout(200)
    scroll_to(page, 1250)
    assert abs(box(page, ".co-nav")["t"] - box(page, ".appbar")["b"]) < 1.5


def test_the_team_panel_keeps_its_place_in_the_right_column_and_opens_with_the_form_and_the_reminder(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    t = " ".join(page.inner_text("#co-team").split())
    assert t.startswith("Team call-outs Shared with the team Topic Results Orders")
    assert "Do not write what anyone should do with a share" in t and "No call-outs on this stock in the last 30 days." in t


def test_the_active_chip_uses_the_house_colours(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    css = page.evaluate("""() => { const b = getComputedStyle(document.querySelector('.co-nav button[aria-current="true"]'));
      const s = getComputedStyle(document.querySelector('.co-h')); return [b.color, b.borderBottomColor, s.backgroundColor, s.borderTopColor]; }""")
    assert css == ["rgb(6, 54, 49)", "rgb(4, 79, 72)", "rgb(255, 255, 255)", "rgb(226, 218, 205)"]


# ----- phone, 390 -------------------------------------------------------------------------------------------------------------------

def test_phone_is_one_column_in_the_agreed_order_and_nothing_overflows(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    assert no_overflow(page)
    assert page.evaluate(TITLES, 0) == LEFT and page.evaluate(TITLES, 1) == RIGHT
    assert page.evaluate("Array.from(document.querySelectorAll('.top-stack > .panel > .ph h2')).map(h => h.textContent)") == TOP
    xs = page.evaluate("Array.from(document.querySelectorAll('.top-stack > .panel, .grid2 > .stack > .panel')).map(p => { const b = p.getBoundingClientRect(); return [Math.round(b.left), Math.round(b.width), b.top + window.scrollY]; })")
    assert len({(x[0], x[1]) for x in xs}) == 1 and xs[0][1] <= 362, "one column"
    assert [x[2] for x in xs] == sorted(x[2] for x in xs), "stacked left column first, then the right column"
    strip = box(page, ".co-h")
    assert strip["l"] >= 0 and strip["r"] <= 390
    for s in (".co-id", ".co-px"):
        b = box(page, s)
        assert strip["l"] <= b["l"] and b["r"] <= strip["r"], s
    nav = page.evaluate("(() => { const n = document.querySelector('.co-nav'); return [n.scrollWidth, n.clientWidth]; })()")
    assert nav[0] > nav[1], "nine chips do not fit a phone: the strip scrolls sideways by itself"
    assert no_overflow(page), "while the page itself never does"
    shot(page, "company_390_top")


def test_phone_mini_header_appears_with_the_chips_once_the_strip_has_gone(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    assert page.evaluate("getComputedStyle(document.querySelector('#co-mini')).visibility") == "hidden"
    assert page.get_attribute("#co-mini", "aria-hidden") == "true"
    h0 = page.evaluate("document.documentElement.scrollHeight")
    scroll_to(page, 900)
    bar, mini, nav = box(page, ".appbar")["b"], box(page, "#co-mini"), box(page, ".co-nav")
    assert page.evaluate("getComputedStyle(document.querySelector('#co-mini')).visibility") == "visible"
    assert abs(mini["t"] - bar) < 1.5 and mini["h"] == 44, "the mini header sits right under the app bar"
    assert abs(nav["t"] - mini["b"]) < 1.5, "the chips sit right under the mini header"
    assert " ".join(page.inner_text("#co-mini").split()) == "Demo Forge Industries Ltd ₹ 1,284.55 +₹22.45 (+1.78%)"
    assert page.evaluate("document.documentElement.scrollHeight") == h0, "showing it does not move the page"
    assert no_overflow(page)
    shot(page, "company_390_scrolled")
    scroll_to(page, 0)
    assert page.evaluate("getComputedStyle(document.querySelector('#co-mini')).visibility") == "hidden"


def test_phone_chips_jump_to_sections_that_start_below_the_mini_header_and_chips_and_the_current_chip_stays_in_view(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    n = len(be.log)
    for key in ["changed", "brief", "results", "money", "ownership", "trading", "team", "catalysts"]:
        page.click(f'.co-nav button[data-s="{key}"]')
        page.wait_for_timeout(150)
        assert lands_under_the_chips(page, key), f"{key}: the section starts under the pinned bars"
        assert page.evaluate("getComputedStyle(document.querySelector('#co-mini')).visibility") == "visible"
        assert current(page) == [key]
        chip, strip = box(page, f'.co-nav button[data-s="{key}"]'), box(page, ".co-nav")
        assert strip["l"] - 1 <= chip["l"] and chip["r"] <= strip["r"] + 1, f"{key}: its chip is inside the strip"
        assert no_overflow(page)
    shot(page, "company_390_catalysts")
    page.click('.co-nav button[data-s="overview"]')
    wait_until(page, "window.scrollY === 0")
    assert len(be.log) == n


def test_phone_chips_stay_under_a_visible_banner(open_page):
    page, be = open_page(viewport=(390, 844))
    open_company(page, "DEMOFORGE")
    be.offline = True
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner:not([hidden])")
    scroll_to(page, 900)
    ban, mini, nav = box(page, "#banner"), box(page, "#co-mini"), box(page, ".co-nav")
    assert abs(mini["t"] - ban["b"]) < 1.5 and abs(nav["t"] - mini["b"]) < 1.5
    assert no_overflow(page)


def test_the_company_view_never_writes_and_opens_no_socket(open_page):
    page, be = open_page(viewport=(1440, 900))
    open_company(page, "DEMOFORGE")
    for key in KEYS:
        page.click(f'.co-nav button[data-s="{key}"]')
    # reading and scrolling only: the one request that is not a GET is the on-demand quote of the opened company, which asks the live-quotes function and writes nothing itself
    other = [r for r in be.log if r["method"] != "GET" and "/auth/" not in r["path"]]
    assert all(r["path"] == "/functions/v1/live-quotes" for r in other), other
    assert page.evaluate("typeof WebSocket === 'function'") and not page.problems


# ----- hostile and extreme data -----------------------------------------------------------------------------------------------------

def test_a_very_long_unbroken_name_and_large_numbers_do_not_break_the_strip_on_a_phone_or_a_laptop(open_page):
    def long_name(be):
        s = be.stocks["DEMOFORGE"]
        s["name"] = "Demo" + "Forge" * 30 + "IndustriesLimited"
        s["ltp"], s["prev_close"], s["day_low"], s["day_high"] = 123456789.5, 123456000.25, 123450000.0, 123459999.0
        s["sector"] = "Capital Goods and Industrial Machinery and Allied Heavy Engineering Services"

    for vp, shot_name in [((390, 844), "company_390_long"), ((1440, 900), "company_1440_long")]:
        page, be = open_page(viewport=vp, setup=long_name)
        open_company(page, "DEMOFORGE")
        assert no_overflow(page), vp
        strip = box(page, ".co-h")
        for s in (".co-id", ".co-px"):
            b = box(page, s)
            assert strip["l"] - 1 <= b["l"] and b["r"] <= strip["r"] + 1, (vp, s)
        scroll_to(page, 900)
        mini = box(page, "#co-mini")
        if vp[0] < 500:
            assert mini["r"] <= 390 and page.evaluate("(() => { const n = document.querySelector('#co-mini .n'); return n.scrollWidth > n.clientWidth; })()"), "the name is cut with an ellipsis, price and change stay whole"
            assert "₹ 12,34,56,789.50" in page.inner_text("#co-mini")
        assert no_overflow(page)
        shot(page, shot_name)
