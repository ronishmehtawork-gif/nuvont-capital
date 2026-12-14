"""The Research Desk home in three lanes (Note complete, Being read, In line), shown as full-width rows whose cards run left to right, the objects of the offer drawn as a structure, the balance-sheet, cash-flow and valuation-range
charts, the icons and arrows, and saving a chart as a picture. Real browser, invented companies, the stand-in database."""
from __future__ import annotations

import copy
import os
import re
import struct

import pytest

import _research_fixture as fx
import wl_backend as wb
from radar import research_scan as sc
from test_research_filing_link import _full, _rows, QUICKSILVER, BAD_LINK, VINIR_ROWS
from test_research_ui import _add_live_peers, _open_research, _open_vinir, _vinir_row
from test_site import VIEWPORTS, _no_overflow, _shoot, _wait, chrome, gate, gate_site   # noqa: F401  (fixtures)


def _reading_row(name="Half Read Co Limited", blocks=14, part=True):
    row = copy.deepcopy(_vinir_row())
    slug = name.lower().replace(" ", "-")
    row.update(slug=slug, name=name, dossier_tier="DRHP_DISSECTION", ticker=None)
    row["source"] = {"auto": True, "pipeline": 10, "label": "DRHP scanned automatically", "card": {"blocks": blocks, "peers": 2, "stmts": 3, "p": ["FY24", "FY25"], "rev": [120.0, 150.0], "pat": [9.0, 12.0], "issue": 184.0},
                     **({"partial": {"passes": ["market"], "n": 1}} if part else {})}
    return row


def _site(gate_site, rows, extra=()):
    p = copy.deepcopy(gate_site.built.payload)
    p["companies"] = [_full(r) for r in list(VINIR_ROWS) + [QUICKSILVER, BAD_LINK, *extra]] + p["companies"]
    be = wb.Backend(wb.ANALYST)
    be.publish(p)
    be.research = [dict(r) for r in rows]
    return be


def _home(gate, gate_site, viewport, rows, extra=(), peers=False):
    be = _site(gate_site, rows, extra)
    if peers:
        _add_live_peers(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-lane-done")
    return page, be


# ---------------------------------------------------------------------------------------------------------------- the three lanes ----
@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_home_lines_every_company_up_in_three_labelled_lanes(gate, gate_site, viewport):
    page, be = _home(gate, gate_site, viewport, [_vinir_row(), _reading_row()])
    heads = page.evaluate("[...document.querySelectorAll('.rd-lane .rd-lane-h h3')].map(h => h.textContent.trim())")
    assert heads == ["Note complete", "Being read", "In line"], heads
    tiles = page.evaluate("[...document.querySelectorAll('#rd-stats .rd-stat .rd-stat-l')].map(e => e.textContent.trim())")
    assert tiles == ["Note complete", "Being read", "In line", "Updated this week"], tiles
    assert page.locator("#rd-lane-done .rd-row").count() == 1 and "VINIR" in page.locator("#rd-lane-done .rd-row").first.inner_text().upper()
    reading = page.locator("#rd-lane-reading .rd-row")
    assert reading.count() == 1 and "Half Read Co Limited" in reading.first.inner_text()
    prog = reading.first.locator(".rd-prog")
    assert "14 of 39 sections read" in prog.inner_text() and "36%" in prog.inner_text() and "Reread 1 of 3 times so far" in prog.inner_text()
    assert prog.locator(".rv-track").get_attribute("aria-label") == "14 of 39 sections read"
    chips = page.evaluate("[...document.querySelectorAll('#rd-lane-line .rd-pos')].map(e => e.textContent.trim())")
    assert chips and chips[0] == "Next up" and all(c == "Next up" or c.startswith("No. ") for c in chips)
    nums = [int(c.split()[1]) for c in chips[1:]]
    assert nums == sorted(nums) and nums[0] == 2, nums
    assert "Quicksilver Forgings Limited" in page.locator("#rd-lane-line .rd-row").first.inner_text(), "newest filing is first in line"
    assert page.locator("#rd-lane-line .rd-lane-n").inner_text().strip().isdigit()
    box = lambda i: page.locator(".rd-lane").nth(i).bounding_box()
    a, b, c = box(0), box(1), box(2)
    assert abs(a["x"] - b["x"]) < 1 and abs(b["x"] - c["x"]) < 1 and a["y"] < b["y"] < c["y"], "the lanes are rows, one under another"
    assert a["width"] > min(viewport[0], 1320) * 0.8 and abs(a["width"] - c["width"]) < 1, "each row takes the full width"
    cards = page.locator("#rd-lane-line .rd-lane-b > .rd-row")
    if cards.count() > 1:
        p, q = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
        assert abs(p["y"] - q["y"]) < 2 and q["x"] > p["x"] + p["width"] - 1, "a row's cards run left to right"
        strip = page.locator("#rd-lane-line .rd-lane-b")
        assert strip.get_attribute("role") == "region" and strip.get_attribute("tabindex") == "0"
        assert page.evaluate("getComputedStyle(document.querySelector('#rd-lane-line .rd-lane-b')).overflowX") == "auto"
    # nothing pokes out of a row, except the cards inside the sideways scroller, which scroll
    over = page.evaluate("""() => [...document.querySelectorAll('.rd-lane *')].filter(e => !e.closest('.rd-lane-b > *')).filter(e => { const l = e.closest('.rd-lane').getBoundingClientRect(), r = e.getBoundingClientRect(); return r.width > 0 && r.right > l.right + 1; }).map(e => e.className + ' ' + e.tagName + ' ' + Math.round(e.getBoundingClientRect().right) + '>' + Math.round(e.closest('.rd-lane').getBoundingClientRect().right)).slice(0, 8)""")
    assert over == [], over
    bar = page.locator("#rd-stats").bounding_box()
    assert bar["height"] < (200 if viewport[0] < 600 else 110), "the summary is one slim bar, not big tiles"
    assert page.locator('.rd-chipset[aria-label="Show"]').count() == 0 and page.locator("#rd-find #rd-chips").count() == 1, "stage and sort share the search toolbar"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-lanes-{viewport[0]}")
    if os.environ.get("WL_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["WL_SHOTS"], f"research-lanes-{viewport[0]}-full.png"), full_page=True)


def test_a_lane_can_be_shown_alone_and_search_works_across_the_lanes(gate, gate_site):
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row(), _reading_row()])
    page.click('#rd-lane-reading .rd-lane-all:has-text("See all 1")')
    _wait(page, "document.querySelectorAll('.rd-lane').length === 1")
    assert page.locator("#rd-lane-reading .rd-row").count() == 1 and page.locator("#rd-lanes").get_attribute("class").endswith("is-one")
    page.click('#rd-lane-reading .rd-lane-all:has-text("Back to all rows")')
    _wait(page, "document.querySelectorAll('.rd-lane').length === 3")
    page.click('#rd-stats .rd-stat:has-text("In line")')
    _wait(page, "document.activeElement && document.activeElement.id === 'rd-lane-line-h'")
    page.fill("#rd-q", "half read")
    _wait(page, "document.querySelectorAll('#rd-lanes .rd-row').length === 1")
    assert "Half Read Co" in _rows(page)[0]
    page.fill("#rd-q", "zzzz")
    _wait(page, "document.querySelector('#rd-count').textContent.includes('No stored dossier or filing matches')")
    assert page.locator("#rd-lane-done .rd-empty").count() == 1
    assert page.problems == []


def test_a_long_queue_shows_twelve_at_a_time(gate, gate_site):
    extra = [{"n": f"Queue Co {i:02d} Limited", "g": "M", "x": "BSE", "d": f"2026-11-{i + 1:02d}", "st": ["filed"], "sec": "Textiles", "docs": [["DRHP (PDF)", f"https://www.bseindia.com/q{i}.pdf"]], "p": []} for i in range(20)]
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row()], extra)
    assert page.locator("#rd-lane-line .rd-row").count() == 12
    total = int(page.locator("#rd-lane-line .rd-lane-n").inner_text().strip())
    end = page.locator("#rd-lane-line .rd-lane-end")
    assert end.count() == 1 and end.inner_text().startswith("See all " + str(total)) and str(total - 12) + " more" in end.inner_text()
    nxt = page.locator('#rd-lane-line .rd-lane-go[data-d="1"]')
    assert page.locator('#rd-lane-line .rd-lane-go[data-d="-1"]').is_disabled() and not nxt.is_disabled()
    nxt.click()
    _wait(page, "document.querySelector('#rd-lane-line .rd-lane-b').scrollLeft > 0")
    end.click()
    _wait(page, "document.querySelectorAll('#rd-lane-line .rd-row').length === Math.min(24, " + str(total) + ")")
    assert page.locator("#rd-lanes").get_attribute("class").endswith("is-one") and page.locator(".rd-lane").count() == 1
    if total > 24:
        more = page.locator("#rd-lane-line .rd-more")
        assert more.count() == 1 and more.inner_text().startswith("Show ")
        more.click()
        _wait(page, "document.querySelectorAll('#rd-lane-line .rd-row').length === Math.min(36, " + str(total) + ")")
    assert page.problems == []


def test_each_card_carries_a_sector_picture_and_the_hero_a_large_faint_one(gate, gate_site):
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row()])
    assert page.locator("#rd-lane-done .rd-row .rd-row-ic svg").count() == 1
    page.locator("#rd-lane-done .rd-row").first.click()
    page.wait_for_selector("#rd-title")
    assert page.locator(".rh-pic svg path").count() >= 2 and page.get_attribute(".rh-pic svg", "aria-hidden") == "true"
    assert page.problems == []


# ---------------------------------------------------------------------------------------------------------- objects of the offer ----
def _offer_block():
    raw = fx.GOOD_OBJECTS["blocks"]["objects"]
    b = sc.build_offer(raw, None)
    b.update(id="objects", no=8, group="The offer", title="Objects of the offer", kind="offer", question="What will the money raised be used for, who is selling, and on what terms?",
             tag="[D p.9]", why="The uses decide how much of the issue reaches the business.", verify="The objects section of the offer document.")
    return b


def _row_with_offer():
    row = copy.deepcopy(_vinir_row())
    row["research"]["blocks"] = [_offer_block() if b["id"] == "objects" else b for b in row["research"]["blocks"]]
    return row


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_objects_of_the_offer_are_drawn_as_issue_tiles_use_bars_a_year_table_sellers_reservation_terms_and_plain_facts(gate, gate_site, viewport):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_row_with_offer()]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    blk = page.locator("#rb-objects")
    blk.scroll_into_view_if_needed()
    assert blk.locator(".rd-bh h3").inner_text() == "Objects of the offer"
    tiles = blk.locator(".rv-itile").all_inner_texts()
    assert len(tiles) == 3 and "₹ 244.00 Cr" in tiles[0] and "₹ 184.00 Cr" in tiles[1] and "75.4% of the offer" in tiles[1] and "₹ 60.00 Cr" in tiles[2] and "24.6% of the offer" in tiles[2]
    assert blk.locator(".rv-offer > .rv-stack").count() == 2, "one bar for fresh versus sale, one for the purposes"
    uses = blk.locator(".rv-use")
    assert uses.count() == 3
    first = uses.first.inner_text()
    assert "Capital expenditure" in first and "₹ 95.00 Cr · 51.6%" in first and "₹ 10.00 Cr already deployed" in first
    assert uses.first.locator("svg.rv-ic").count() == 1 and uses.first.locator(".rv-track i").count() == 1
    yr = blk.locator("table").first
    heads = yr.locator("thead th").all_inner_texts()
    assert heads[:1] == ["Object"] and "FY27" in heads and "FY28" in heads and heads[-1] == "Scheduled"
    assert "Total scheduled" not in yr.inner_text(), "a single scheduled object has no total row"
    assert "A Promoter" in blk.locator(".rv-sellers").inner_text() and "₹ 60.00 Cr" in blk.locator(".rv-sellers").inner_text()
    resv = blk.locator(".rv-resv .rv-bar-i").all_inner_texts()
    assert len(resv) == 2 and "Qualified institutional buyers" in resv[0] and "50.0%" in resv[0]
    assert "Lot size" in blk.locator(".rv-kvgrid").inner_text() and "100 shares" in blk.locator(".rv-kvgrid").inner_text()
    facts = blk.locator(".rv-facts li")
    assert facts.count() == len(_offer_block()["checks"]) >= 4 and "shall not exceed 25% of the gross proceeds" in blk.locator(".rv-facts").inner_text()
    text = blk.inner_text().lower()
    for banned in (r"target price", r"undervalued", r"subscribe", r"\bavoid\b", r"\bbuy\b", r"\bsell\b"):
        assert not re.search(banned, text), banned
    assert blk.locator("details.rv-raw summary").inner_text() == "Show the table"
    assert blk.locator(".rv-pic-b").count() >= 1
    assert page.evaluate("document.querySelector('#rb-objects').scrollWidth <= document.querySelector('#rb-objects').clientWidth + 1"), "nothing in the block spills sideways"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-objects-{viewport[0]}")


def test_an_older_objects_table_without_the_new_structure_still_draws_as_before(gate, gate_site):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_vinir_row()]
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    assert page.locator("#rb-objects .rv-bar-i").count() == 7 and page.locator("#rb-objects .rv-offer").count() == 0
    assert page.problems == []


# ---------------------------------------------------------------------------------------------------------- financial charts ----
@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_financials_side_has_icons_arrows_balance_sheet_and_cash_flow_charts_and_a_valuation_range(gate, gate_site, viewport):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_vinir_row()]
    _add_live_peers(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page, "&rt=f")
    page.wait_for_selector(".rd-kpis")
    assert page.locator(".rd-kpis .rd-tl svg").count() == 9
    delta = page.locator(".rd-kpis .rv-delta").first
    assert delta.inner_text().strip()[0] in "▲▼▬" and ("is-up" in delta.get_attribute("class") or "is-down" in delta.get_attribute("class") or "is-flat" in delta.get_attribute("class"))
    st = page.locator(".rv-st")
    st.scroll_into_view_if_needed()
    assert st.locator(".rv-panel").count() == 2 and st.locator("svg.rv-st-chart").count() == 2
    periods = page.evaluate("document.querySelectorAll('.rv-st .rv-panel')[0].querySelectorAll('svg text.rv-xt').length")
    assert periods >= 2
    assert st.locator(".rv-panel").nth(0).locator("rect.rv-stseg").count() >= periods and st.locator(".rv-panel").nth(1).locator("rect.rv-stseg").count() >= periods
    assert "Borrowings" in st.inner_text() and "Operating" in st.inner_text()
    assert st.locator("details.rv-raw table tbody tr").count() >= 5
    assert page.locator("svg.rv-fin-chart").count() == 1, "the growth and margins chart is unchanged"
    assert page.locator(".rv-fin .rv-pic-b").count() >= 3
    page.click('.rd-subtabs button[data-k="pc"]')
    page.wait_for_selector(".rv-vr")
    vr = page.locator(".rv-vr")
    vr.scroll_into_view_if_needed()
    assert "median" in vr.inner_text() and vr.locator("svg path").count() >= 1 and "P/E" in vr.inner_text()
    vtext = vr.inner_text().lower()
    assert "only the peer range and median are drawn" in vtext or "price band" in vtext
    for banned in (r"target price", r"undervalued", r"overvalued", r"subscribe", r"\bbuy\b", r"\bavoid\b"):
        assert not re.search(banned, vtext), banned
    assert page.locator(".rv-peerbars .rv-pic-b").count() >= 1 and page.locator(".rv-peerbars h3").inner_text() == "Peers against the company"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-valuation-range-{viewport[0]}")
    page.click('.rd-subtabs button[data-k="s"]')
    page.locator(".rv-st").scroll_into_view_if_needed()
    _shoot(page, f"research-statement-charts-{viewport[0]}")


def _png_size(data: bytes):
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "a real PNG"
    return struct.unpack(">II", data[16:24])


def test_a_chart_is_saved_as_a_png_picture_that_carries_its_title(gate, gate_site, tmp_path):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_vinir_row()]
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_vinir(page, "&rt=f")
    page.wait_for_selector(".rv-st")
    btn = page.locator(".rv-st .rv-panel").nth(0).locator(".rv-pic-b", has_text="Save as picture")
    btn.scroll_into_view_if_needed()
    with page.expect_download(timeout=8000) as dl:
        btn.click()
    d = dl.value
    assert d.suggested_filename == "balance-sheet-vinir-engineering-limited.png"
    path = tmp_path / d.suggested_filename
    d.save_as(str(path))
    data = path.read_bytes()
    w, h = _png_size(data)
    assert w >= 700 and h >= 400 and len(data) > 8_000, (w, h, len(data))
    assert "Saved as balance-sheet-vinir-engineering-limited.png" in page.locator(".rv-st .rv-panel").nth(0).inner_text()
    # the growth chart and the offer bars use the same path
    with page.expect_download(timeout=8000) as dl2:
        page.locator(".rv-fin:not(.rv-st) .rv-pic-b", has_text="Save as picture").first.click()
    assert dl2.value.suggested_filename == "growth-and-margins-vinir-engineering-limited.png"
    assert page.problems == [] and be.foreign == []


def test_a_picture_can_also_be_drawn_for_the_offer_bars_and_peer_bars(gate, gate_site, tmp_path):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_row_with_offer()]
    _add_live_peers(be)
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    b = page.locator("#rb-objects .rv-pic-b", has_text="Save as picture").first
    b.scroll_into_view_if_needed()
    with page.expect_download(timeout=8000) as dl:
        b.click()
    p = tmp_path / "o.png"
    dl.value.save_as(str(p))
    w, h = _png_size(p.read_bytes())
    assert dl.value.suggested_filename == "objects-of-the-offer.png" and w >= 600 and h >= 150
    page.evaluate("location.hash = '#v=research&c=vinir-engineering-limited&rt=f&rf=pc'")
    page.wait_for_selector(".rv-peerbars")
    with page.expect_download(timeout=8000) as dl2:
        page.locator(".rv-peerbars .rv-pic-b", has_text="Save as picture").click()
    p2 = tmp_path / "p.png"
    dl2.value.save_as(str(p2))
    w2, h2 = _png_size(p2.read_bytes())
    assert dl2.value.suggested_filename == "peers-vinir-engineering-limited.png" and w2 >= 600 and h2 >= 200
    assert page.problems == []


def test_a_card_reread_more_than_three_times_says_so_plainly(gate, gate_site):
    row = _reading_row(name="Many Tries Co Limited", blocks=17)
    row["source"]["partial"]["n"] = 4
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row(), row])
    prog = page.locator("#rd-lane-reading .rd-row .rd-prog").first.inner_text()
    assert "Reread 4 times so far" in prog and "of 3 times" not in prog, prog
    assert page.problems == []


@pytest.mark.skipif(not os.environ.get("WL_SHOTS"), reason="preview pictures only, when WL_SHOTS names a folder")
@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_preview_pictures_of_a_fuller_home(gate, gate_site, viewport):
    names = ["Harbour Polymers Limited", "Kestrel Logistics Limited", "Saffron Agro Foods Limited", "Northgate Cables Limited", "Lotus Diagnostics Limited", "Pinewood Textiles Limited"]
    done = [_vinir_row()]
    for i, n in enumerate(names):
        r = copy.deepcopy(_vinir_row()); r.update(slug=n.lower().replace(" ", "-"), name=n, ticker=None)
        done.append(r)
    reading = [_reading_row(n, b) for n, b in [("Half Read Co Limited", 14), ("Copper Ridge Limited", 24), ("Bluebell Foods Limited", 9)]]
    page, be = _home(gate, gate_site, viewport, done + reading)
    page.screenshot(path=os.path.join(os.environ["WL_SHOTS"], f"preview-home-{viewport[0]}.png"), full_page=True)
    assert page.problems == []
