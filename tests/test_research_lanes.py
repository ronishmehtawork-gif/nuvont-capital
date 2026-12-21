"""The Research Desk home (a search bar, the latest prepared dossiers newest first, and one small desk panel of what is being read and what is in line), the objects of the offer drawn as a structure, the balance-sheet, cash-flow and valuation-range
charts, the icons and arrows, and the offer checklist and side cards. Real browser, invented companies, the stand-in database."""
from __future__ import annotations

import copy
import os
import re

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
    page.wait_for_selector("#rd-feed .rd-fr, #rd-feed .rd-empty")
    return page, be


# ---------------------------------------------------------------------------------------------------------------- the home ----
def _prepared_row(name, updated):
    row = copy.deepcopy(_vinir_row())
    row.update(slug=name.lower().replace(" ", "-"), name=name, ticker=None, updated_at=updated)
    return row


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_home_is_a_search_bar_the_prepared_dossiers_and_one_small_desk_panel(gate, gate_site, viewport):
    page, be = _home(gate, gate_site, viewport, [_vinir_row(), _reading_row()])
    assert page.locator(".rd-lane, #rd-stats, #rd-chips, .rd-chipset").count() == 0, "no lanes, no tiles, no filters: just the search bar"
    assert page.locator("#rd-find #rd-q").is_visible()
    rows = page.locator("#rd-feed .rd-fr")
    assert rows.count() == 1 and "VINIR" in rows.first.inner_text().upper(), "only a prepared dossier is listed; the half-read one is not"
    assert "Half Read Co Limited" not in page.locator("#rd-feed").inner_text()
    link = rows.first.locator("a.rd-go")
    assert link.inner_text().strip() == "Research ↗" and link.get_attribute("href") == "#v=research&c=vinir-engineering-limited"
    assert "DRHP" in rows.first.inner_text() and "2026" in rows.first.inner_text(), "stage and filing date sit on the row"
    desk = page.locator("#rd-deskhost .rd-desk")
    assert desk.locator("h3").inner_text() == "Desk status"
    heads = page.evaluate("[...document.querySelectorAll('#rd-deskhost .rd-ds h4')].map(h => h.textContent.trim())")
    assert heads == ["Working on", "In line"], heads
    work = desk.locator(".rd-w")
    assert work.count() == 1 and "Half Read Co Limited" in work.first.inner_text() and "14 of 39" in work.first.inner_text()
    assert work.first.locator(".rv-track").get_attribute("aria-label") == "Half Read Co Limited: 14 of 39 sections read"
    queue = page.evaluate("[...document.querySelectorAll('#rd-deskhost .rd-q li')].map(li => [li.querySelector('.rd-q-n').textContent, li.querySelector('b').textContent])")
    assert queue and queue[0] == ["1", "Quicksilver Forgings Limited"], "the newest filing is first in line"
    assert [int(n) for n, _ in queue] == list(range(1, len(queue) + 1))
    assert "New filings are read first" in desk.inner_text()
    f, d = page.locator("#rd-feed").bounding_box(), desk.bounding_box()
    if viewport[0] > 900:
        assert d["x"] > f["x"] + f["width"] - 1 and d["width"] < 360, "the panel is a small column beside the list"
    else:
        assert d["y"] < f["y"], "on a phone the panel sits above the list"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-home-{viewport[0]}")
    if os.environ.get("WL_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["WL_SHOTS"], f"research-home-{viewport[0]}-full.png"), full_page=True)


def test_the_list_runs_newest_filing_first_the_link_opens_the_dossier_and_search_narrows_it(gate, gate_site):
    rows = [_vinir_row(), _prepared_row("Newer Dossier Co Limited", "2026-12-01T10:00:00+00:00"), _prepared_row("Oldest Dossier Co Limited", "2026-01-15T10:00:00+00:00"), _reading_row()]
    page, be = _home(gate, gate_site, (1440, 900), rows)
    names = page.evaluate("[...document.querySelectorAll('#rd-feed .rd-fr-main b')].map(b => b.textContent)")
    assert names == ["Newer Dossier Co Limited", "VINIR Engineering Limited", "Oldest Dossier Co Limited"], names
    assert "3 prepared dossiers" in page.locator("#rd-count").inner_text()
    page.fill("#rd-q", "oldest")
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 1")
    assert "Oldest Dossier" in page.locator("#rd-feed .rd-fr").first.inner_text()
    page.fill("#rd-q", "half read")
    _wait(page, "document.querySelector('#rd-feed .rd-empty')")
    assert "Half Read Co Limited" in page.locator("#rd-deskhost .rd-w").first.inner_text(), "a half-read match is found in the desk panel"
    page.fill("#rd-q", "zzzz")
    _wait(page, "document.querySelector('#rd-count').textContent.includes('No prepared dossier matches')")
    assert "Nothing in line matches" in page.locator("#rd-deskhost").inner_text()
    page.fill("#rd-q", "")
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 3")
    page.locator("#rd-feed .rd-fr").nth(1).locator("a.rd-go").click()
    page.wait_for_selector("#rd-title")
    assert "VINIR" in page.locator("#rd-title").inner_text().upper()
    assert page.problems == []


def test_a_long_queue_shows_six_and_says_how_many_more_and_a_long_list_shows_twelve_at_a_time(gate, gate_site):
    extra = [{"n": f"Queue Co {i:02d} Limited", "g": "M", "x": "BSE", "d": f"2026-11-{i + 1:02d}", "st": ["filed"], "sec": "Textiles", "docs": [["DRHP (PDF)", f"https://www.bseindia.com/q{i}.pdf"]], "p": []} for i in range(20)]
    done = [_prepared_row(f"Ready Co {i:02d} Limited", f"2026-09-{i + 1:02d}T10:00:00+00:00") for i in range(15)]
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row()] + done, extra)
    assert page.locator("#rd-deskhost .rd-q li").count() == 6
    assert "more in line" in page.locator("#rd-deskhost .rd-desk").inner_text()
    assert page.locator("#rd-feed .rd-fr").count() == 12
    more = page.locator("#rd-feed .rd-more")
    assert more.count() == 1 and more.inner_text().startswith("Show 4 more of 4 remaining")
    more.click()
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 16")
    assert page.locator("#rd-feed .rd-more").count() == 0
    assert page.problems == []


def test_each_row_carries_no_picture_clutter_and_the_hero_a_large_faint_one(gate, gate_site):
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row()])
    page.locator("#rd-feed .rd-fr a.rd-go").first.click()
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
def test_objects_of_the_offer_show_issue_tiles_a_checklist_use_bars_a_year_table_and_side_cards(gate, gate_site, viewport):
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
    # does the issue add up? every line says what was compared and whether it matched, in words
    chk = blk.locator(".rv-chk li")
    assert chk.count() == 7
    rows = {r.locator("b").inner_text(): r.inner_text() for r in chk.all()}
    assert "Matches" in rows["Fresh issue plus offer for sale"] and "₹ 244.00 Cr" in rows["Fresh issue plus offer for sale"]
    assert "Matches" in rows["Objects against the fresh issue"] and "the whole fresh issue" in rows["Objects against the fresh issue"]
    assert "Matches" in rows["General corporate purposes"] and "within the ceiling of ₹ 46.00 Cr" in rows["General corporate purposes"]
    assert "Not listed" in rows["Offer expenses"]
    assert "Matches" in rows["Selling holders against the offer for sale"] and "Matches" in rows["Year-wise schedules"]
    assert "Does not match" in rows["Reserved portions"] and "85.0%" in rows["Reserved portions"], "only two reserved portions were read, so they do not add to 100%"
    assert blk.locator(".rv-ochk-v").inner_text() == "1 of 6 checks does not match the document's figures."
    uses = blk.locator(".rv-use")
    assert uses.count() == 3
    first = uses.first.inner_text()
    assert "Capital expenditure" in first and "₹ 95.00 Cr · 51.6%" in first and "₹ 10.00 Cr already deployed" in first
    assert uses.first.locator("svg.rv-ic").count() == 1 and uses.first.locator(".rv-track i").count() == 1
    assert blk.locator(".rv-use-gap").count() == 0 and blk.locator(".rv-seg-gap").count() == 0, "nothing is left unmatched, so no open segment is drawn"
    yr = blk.locator("table").first
    heads = yr.locator("thead th").all_inner_texts()
    assert heads[:1] == ["Object"] and "FY27" in heads and "FY28" in heads and heads[-1] == "Scheduled"
    assert "Total scheduled" not in yr.inner_text(), "a single scheduled object has no total row"
    side = blk.locator(".rv-oside .rv-ocard")
    assert side.count() == 4, "who is selling, how it is reserved, the issue terms and the limit on general corporate purposes"
    assert "A Promoter" in blk.locator(".rv-sellers").inner_text() and "₹ 60.00 Cr" in blk.locator(".rv-sellers").inner_text()
    resv = blk.locator(".rv-resv .rv-bar-i").all_inner_texts()
    assert len(resv) == 2 and "Qualified institutional buyers" in resv[0] and "50.0%" in resv[0]
    assert "Lot size" in blk.locator(".rv-kvgrid").inner_text() and "100 shares" in blk.locator(".rv-kvgrid").inner_text()
    assert "shall not exceed 25% of the gross proceeds" in blk.locator(".rv-ogcp-t").inner_text()
    text = blk.inner_text().lower()
    for banned in (r"target price", r"undervalued", r"subscribe", r"\bavoid\b", r"\bbuy\b", r"\bsell\b"):
        assert not re.search(banned, text), banned
    assert blk.locator("details.rv-raw summary").inner_text() == "Show the table"
    assert blk.locator(".rv-pic-b").count() == 0
    assert page.evaluate("document.querySelector('#rb-objects').scrollWidth <= document.querySelector('#rb-objects').clientWidth + 1"), "nothing in the block spills sideways"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-objects-{viewport[0]}")


def _row_with_gap():
    row = copy.deepcopy(_row_with_offer())
    for b in row["research"]["blocks"]:
        if b["id"] == "objects":
            b["uses"] = b["uses"][:2]      # general corporate purposes were not read
            b["gcp_limit"] = "General corporate purposes shall not exceed 15% of the gross proceeds of the issue or ₹ 10.00 crore, whichever is lesser"
    return row


@pytest.mark.parametrize("viewport", [(1440, 900), (390, 844)])
def test_an_issue_with_objects_missing_says_how_much_is_not_matched_and_leaves_that_part_open(gate, gate_site, viewport):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_row_with_gap()]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    blk = page.locator("#rb-objects")
    blk.scroll_into_view_if_needed()
    rows = {r.locator("b").inner_text(): r.inner_text() for r in blk.locator(".rv-chk li").all()}
    assert "Does not match" in rows["Objects against the fresh issue"] and "₹ 145.00 Cr of the ₹ 184.00 Cr fresh issue (78.8%)" in rows["Objects against the fresh issue"] and "₹ 39.00 Cr (21.2%) is not matched" in rows["Objects against the fresh issue"]
    assert "Not stated" in rows["General corporate purposes"] and "up to ₹ 10.00 Cr" in rows["General corporate purposes"]
    assert "Not accounted for" in rows["Amount still unmatched"] and "₹ 29.00 Cr" in rows["Amount still unmatched"]
    assert blk.locator(".rv-seg-gap").count() == 1 and blk.locator(".rv-use-gap").count() == 1 and "₹ 39.00 Cr · 21.2%" in blk.locator(".rv-use-gap").inner_text()
    assert blk.locator(".rv-ochk-v.is-gap").count() == 1
    assert page.locator(".rd-rail .rr-meter").inner_text().strip().startswith("₹ 145.00 Cr of ₹ 184.00 Cr (78.8%) is matched to objects")
    assert _no_overflow(page) and page.problems == [] and be.foreign == []


def _row_with_unit_slip(kind):
    """An issue size stored in the wrong unit: ₹ thousand read as crore ("scale"), or an issue that disagrees with the filing summary ("conflict")."""
    row = copy.deepcopy(_row_with_offer())
    for b in row["research"]["blocks"]:
        if b["id"] == "objects":
            b["issue"] = {"fresh": 18400.0} if kind == "scale" else {"fresh": 1840.0, "ofs": 200.0, "total": 2040.0}
            b["uses"] = b["uses"][:2]
    row["valuation"] = dict(row.get("valuation") or {}, **({"fresh_issue_cr": 184.0} if kind == "conflict" else {}))
    return row


@pytest.mark.parametrize("kind", ["scale", "conflict"])
def test_an_issue_size_in_the_wrong_unit_is_not_shown_and_the_page_says_it_is_being_read_again(gate, gate_site, kind):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_row_with_unit_slip(kind)]
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    blk = page.locator("#rb-objects")
    blk.scroll_into_view_if_needed()
    note = blk.locator(".rv-odoubt")
    assert note.count() == 1 and "The issue size is being read again" in note.inner_text() and "held back" in note.inner_text()
    assert blk.locator(".rv-itiles").count() == 0 and blk.locator(".rv-chk").count() == 0 and blk.locator(".rv-seg-gap").count() == 0, "no tiles, checks or open bar are drawn from a wrong unit"
    assert "18,400" not in blk.inner_text() and "1,840" not in blk.inner_text(), "the mis-scaled issue size is not printed"
    assert blk.locator(".rv-use").count() == 2, "the objects themselves are still listed"
    rail = page.locator(".rd-rail").first.inner_text()
    assert "does not agree with the other figures" in rail and "18,400" not in rail and page.locator(".rd-rail .rr-meter").count() == 0
    assert _no_overflow(page) and page.problems == [] and be.foreign == []


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_dossier_has_a_column_of_side_cards_that_fills_the_right_of_the_page_on_wide_screens(gate, gate_site, viewport):
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [_row_with_offer()]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    rail = page.locator(".rd-res.has-rail > .rd-rail")
    assert rail.count() == 1
    heads = [h.strip() for h in rail.locator(".rr-h").all_inner_texts()]
    assert heads[0] == "The offer at a glance" and heads[1].startswith("Balance sheet and cash, FY") and "How this was read" in heads
    assert "₹ 244.00 Cr" in rail.inner_text() and "Net worth" in rail.inner_text()
    assert "Save as picture" not in page.inner_text("body")
    if viewport[0] >= 1280:
        box, body = rail.bounding_box(), page.locator(".rd-res > .rd-blocks").bounding_box()
        assert box["x"] > body["x"] + body["width"] - 2, "on a wide screen the cards stand to the right of the sections"
        assert box["x"] + box["width"] <= viewport[0] + 1
    else:
        box, body = rail.bounding_box(), page.locator(".rd-res > .rd-blocks").bounding_box()
        assert box["y"] >= body["y"] + body["height"] - 2, "on a narrower screen the cards sit under the sections"
    read = page.locator("#rb-business .rd-read .rd-read-row")
    if read.count() >= 2:
        a, b = read.nth(0).bounding_box(), read.nth(1).bounding_box()
        assert a["y"] == pytest.approx(b["y"], abs=2) or viewport[0] < 560, "the read-through cards sit side by side"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    # the offer card's link jumps to the checks, and the financials link opens the Financials tab
    rail.locator("a.rr-link", has_text="See every check").click()
    assert page.evaluate("location.hash").startswith("#v=research")
    rail.locator("button.rr-link", has_text="Open all the financials").click()
    page.wait_for_selector(".rd-kpis")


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
    assert page.locator(".rv-pic-b").count() == 0 and "Save as picture" not in page.inner_text("body") and "Copy as picture" not in page.inner_text("body"), "the picture buttons are gone"
    page.click('.rd-subtabs button[data-k="pc"]')
    page.wait_for_selector(".rv-vr")
    vr = page.locator(".rv-vr")
    vr.scroll_into_view_if_needed()
    assert "median" in vr.inner_text() and vr.locator("svg path").count() >= 1 and "P/E" in vr.inner_text()
    vtext = vr.inner_text().lower()
    assert "only the peer range and median are drawn" in vtext or "price band" in vtext
    for banned in (r"target price", r"undervalued", r"overvalued", r"subscribe", r"\bbuy\b", r"\bavoid\b"):
        assert not re.search(banned, vtext), banned
    assert page.locator(".rv-peerbars h3").inner_text() == "Peers against the company"
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-valuation-range-{viewport[0]}")
    page.click('.rd-subtabs button[data-k="s"]')
    page.locator(".rv-st").scroll_into_view_if_needed()
    _shoot(page, f"research-statement-charts-{viewport[0]}")


def _ipo(name, st="open", **kw):
    base = {"n": name, "u": "https://ipowatch.in/x/", "sg": "M", "x": "", "ex": "BSE, NSE", "st": st, "o": "2026-12-11", "c": "2026-12-19", "lo": 120.0, "hi": 127.0, "sz": 485.5, "sc": "Industrial Products", "bk": ["Avendus Capital"], "sub": {"t": 12.5}}
    if st == "upcoming":
        base.update(o="2026-12-22", c="2026-12-24", sub=None)
    base.update(kw)
    return base


def _home_with_ipos(gate, gate_site, viewport, rows, ipos, extra=()):
    p = copy.deepcopy(gate_site.built.payload)
    p["companies"] = [_full(r) for r in list(VINIR_ROWS) + [QUICKSILVER, BAD_LINK, *extra]] + p["companies"]
    p["ipos"] = list(ipos)
    be = wb.Backend(wb.ANALYST)
    be.publish(p)
    be.research = [dict(r) for r in rows]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-feed .rd-fr, #rd-feed .rd-empty")
    return page, be


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_live_ipos_show_as_cards_with_the_state_of_their_research(gate, gate_site, viewport):
    ipos = [_ipo("VINIR Engineering Ltd."), _ipo("Half Read Co Ltd.", sg="S", x="NSE Emerge"), _ipo("Quicksilver Forgings Ltd.", "upcoming"), _ipo("Nobody Has Read Us Ltd.", "upcoming", o="2026-12-30", c="2027-01-02"),
            _ipo("Closed Long Ago Ltd.", "closed")]
    page, be = _home_with_ipos(gate, gate_site, viewport, [_vinir_row(), _reading_row()], ipos)
    sec = page.locator("#rd-live")
    assert sec.is_visible() and sec.locator("h3").inner_text() == "Live IPOs" and "2 open, 2 upcoming" in sec.inner_text()
    names = page.evaluate("[...document.querySelectorAll('#rd-live .rd-ip h4')].map(h => h.textContent)")
    assert names[:2] == ["VINIR Engineering Ltd.", "Half Read Co Ltd."] and "Closed Long Ago Ltd." not in names, names
    assert names.index("Quicksilver Forgings Ltd.") < names.index("Nobody Has Read Us Ltd."), "open first, then upcoming by opening date"
    card = lambda n: page.locator("#rd-live .rd-ip", has=page.locator("h4", has_text=n))
    v = card("VINIR Engineering")
    assert "Open, closes 19 Dec" in v.inner_text() and "Subscribed 12.50x" in v.inner_text() and "Issue ₹" in v.inner_text()
    assert v.locator("a.rd-ip-go").get_attribute("href") == "#v=research&c=vinir-engineering-limited" and v.locator("a.rd-ip-go").inner_text().strip() == "Research ↗"
    h = card("Half Read Co")
    assert h.locator("a").count() == 0 and "Research being read" in h.inner_text() and "14 of 39" in h.inner_text(), "a half-read dossier is shown as progress, not a link"
    assert "SME" in h.inner_text()
    q = card("Quicksilver")
    assert "Research in line, No. 1" in q.inner_text() and q.locator("a").count() == 0
    assert "No research yet" in card("Nobody Has Read Us").inner_text()
    assert _no_overflow(page) and page.problems == [] and be.foreign == []
    _shoot(page, f"research-live-ipos-{viewport[0]}")
    if os.environ.get("WL_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["WL_SHOTS"], f"research-live-ipos-{viewport[0]}-full.png"), full_page=True)


def test_live_ipos_follow_the_search_the_card_link_opens_the_dossier_and_the_section_hides_when_none_are_live(gate, gate_site):
    page, be = _home_with_ipos(gate, gate_site, (1440, 900), [_vinir_row()], [_ipo("VINIR Engineering Ltd."), _ipo("Other Open Ltd.", sc="Textiles")])
    page.fill("#rd-q", "textiles")
    _wait(page, "document.querySelectorAll('#rd-live .rd-ip').length === 1")
    assert "Other Open" in page.locator("#rd-live .rd-ip").inner_text()
    page.fill("#rd-q", "zzzz")
    _wait(page, "document.querySelector('#rd-live').hidden")
    page.fill("#rd-q", "")
    _wait(page, "document.querySelectorAll('#rd-live .rd-ip').length === 2")
    page.locator("#rd-live .rd-ip a.rd-ip-go").first.click()
    page.wait_for_selector("#rd-title")
    assert "VINIR" in page.locator("#rd-title").inner_text().upper()
    page2, be2 = _home_with_ipos(gate, gate_site, (1440, 900), [_vinir_row()], [_ipo("Old One Ltd.", "closed")])
    assert page2.locator("#rd-live").is_hidden() and page2.problems == []
    assert page.problems == []


def test_more_than_six_live_ipos_can_all_be_shown(gate, gate_site):
    ipos = [_ipo(f"Open Co {i} Ltd.", c=f"2026-12-{10 + i}") for i in range(7)] + [_ipo("Late SME Ltd.", "upcoming", sg="S", x="BSE SME")]
    page, be = _home_with_ipos(gate, gate_site, (1440, 900), [_vinir_row()], ipos)
    assert page.locator("#rd-live .rd-ip").count() == 6 and "Late SME" not in page.locator("#rd-live").inner_text()
    page.click('#rd-live .rd-more:has-text("Show all 8 live IPOs")')
    _wait(page, "document.querySelectorAll('#rd-live .rd-ip').length === 8")
    assert "Late SME Ltd." in page.locator("#rd-live").inner_text() and "SME" in page.locator("#rd-live .rd-ip", has_text="Late SME").inner_text()
    page.click('#rd-live .rd-more:has-text("Show fewer")')
    _wait(page, "document.querySelectorAll('#rd-live .rd-ip').length === 6")
    assert page.problems == []


def test_the_panel_lists_up_to_three_dossiers_being_read_and_counts_the_rest(gate, gate_site):
    reading = [_reading_row(n, b) for n, b in [("Half Read Co Limited", 14), ("Copper Ridge Limited", 24), ("Bluebell Foods Limited", 9), ("Fourth Co Limited", 5)]]
    page, be = _home(gate, gate_site, (1440, 900), [_vinir_row()] + reading)
    assert page.locator("#rd-deskhost .rd-w").count() == 3 and "+ 1 more being read" in page.locator("#rd-deskhost").inner_text()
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
