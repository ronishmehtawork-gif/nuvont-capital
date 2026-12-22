"""The Research Desk company page as white cards: every section a card like the financials, text read as points, the glossary of the company's own terms, arrows on the tables,
the deeper-sections note, and the pictures copied from the offer document. Real browser, an invented company, the stand-in database."""
from __future__ import annotations

import base64
import copy
import io

import pytest

from test_research_ui import _backend, _open_research, _scanned_row
from test_site import VIEWPORTS, _no_overflow, _shoot, chrome, gate, gate_site   # noqa: F401  (fixtures)

SLUG = "test-co-limited"


def _jpeg(seed: int) -> str:
    PIL = pytest.importorskip("PIL.Image")
    img = PIL.new("RGB", (420, 280), (30 + seed * 40 % 200, 90, 110))
    for x in range(0, 420, 12):
        for y in range(0, 280, 12):
            img.putpixel((x, y), ((x * seed) % 256, (y * 3) % 256, 200))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return base64.b64encode(out.getvalue()).decode("ascii")


def _row(**src):
    row = copy.deepcopy(_scanned_row())
    row["source"].update(src)
    return row


def _open(gate, gate_site, viewport, row, images=()):
    be = _backend(gate_site, [row])
    be.research_images = [dict(i) for i in images]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=" + SLUG)
    page.wait_for_selector("#rd-title")
    page.wait_for_selector("#rb-company")
    return page


def _pics(n=2):
    return [{"slug": SLUG, "idx": i, "page": 4 + i, "width": 420, "height": 280, "mime": "image/jpeg", "caption": f"Offer document, page {4 + i}", "b64": _jpeg(i + 1)} for i in range(n)]


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_every_section_is_a_white_card_like_the_financials(gate, gate_site, viewport):
    page = _open(gate, gate_site, viewport, _row())
    look = page.evaluate("""() => [...document.querySelectorAll('.rd-block')].map(e => { const c = getComputedStyle(e); return [c.backgroundColor, c.borderTopWidth, parseFloat(c.borderTopLeftRadius) > 0, parseFloat(c.paddingLeft) >= 12]; })""")
    assert len(look) >= 30 and all(x == ["rgb(255, 255, 255)", "1px", True, True] for x in look), look[:3]
    gap = page.evaluate("() => { const a = document.querySelector('#rb-business').getBoundingClientRect(), b = document.querySelector('#rb-journey').getBoundingClientRect(); return b.top - a.bottom; }")
    assert gap >= 8, "the cards are separate, not one long sheet"
    assert _no_overflow(page)
    page.locator("#rb-business").scroll_into_view_if_needed()
    _shoot(page, f"research-cards-business-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_text_is_read_as_points_not_paragraphs(gate, gate_site, viewport):
    row = _row()
    biz = next(b for b in row["research"]["blocks"] if b["id"] == "business")
    biz["paras"] = ["The company makes forged shafts and machined housings. It sells to defence, energy and railway customers. Unit I at Pune has 12,000 MT of installed capacity. "
                    "Rs. 95.00 crore of the offer is for capital expenditure. The founder holds 70.2% of the shares before the offer. Mr. A. Founder is the chairman. "
                    "Exports were Rs. 6.55 crore in FY26. The company has two units."]
    page = _open(gate, gate_site, viewport, row)
    assert page.locator("#rb-business .rv-lead").count() == 1 and page.locator("#rb-business .rd-p").count() == 0
    assert page.locator("#rb-business .rv-points li").count() == 7 and page.locator("#rb-business details.rv-fold li").count() == 2, "eight points: a lead, five in the list and two behind the fold"
    assert page.locator("#rb-business details.rv-fold").count() == 1 and "more point" in page.locator("#rb-business details.rv-fold summary").inner_text()
    text = page.locator("#rb-business").inner_text()
    assert "Rs. 95.00 crore of the offer is for capital expenditure." in text and "Mr. A. Founder is the chairman." in text, "abbreviations and initials do not split a point"
    assert page.locator("#rb-business .rv-points").first.evaluate("e => getComputedStyle(e.querySelector('li'), '::before').width") == "7px"
    assert _no_overflow(page)
    _shoot(page, f"research-cards-points-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_glossary_holds_only_the_companys_own_terms_in_cards_that_can_be_filtered(gate, gate_site, viewport):
    row = _row()
    items = next(b for b in row["research"]["blocks"] if b["id"] == "glossary")["items"]
    page = _open(gate, gate_site, viewport, row)
    cards = page.locator("#rb-glossary .rv-term")
    assert cards.count() == len(items) >= 3 and "Terms unique to this company" in page.locator("#v-research").inner_text()
    names = page.evaluate("[...document.querySelectorAll('#rb-glossary .rv-term h4')].map(e => e.textContent)")
    assert names == sorted(names, key=str.lower), "listed A to Z"
    assert "Closed-die forging" in names and "Made-up Brand" not in names
    bar = page.locator("#rb-glossary .rv-gl-f")
    assert bar.count() >= 2 and bar.first.get_attribute("aria-pressed") == "true"
    kinds = {i["k"] for i in items}
    one = sorted(kinds)[0]
    page.locator(f"#rb-glossary .rv-gl-f[data-k='{one}']").click()
    visible = page.locator("#rb-glossary .rv-term:visible").count()
    assert visible == len([i for i in items if i["k"] == one]) < len(items)
    page.locator("#rb-glossary .rv-gl-f[data-k='']").click()
    assert page.locator("#rb-glossary .rv-term:visible").count() == len(items)
    assert _no_overflow(page)
    page.locator("#rb-glossary").scroll_into_view_if_needed()
    _shoot(page, f"research-cards-glossary-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_tables_carry_arrows_for_the_change_from_the_previous_period(gate, gate_site, viewport):
    row = _row()
    row["research"]["blocks"].append({"id": "arrows_probe", "no": 40, "group": "Terms unique to this company", "title": "Arrow probe", "kind": "table",
                                      "cols": ["Line", "FY24", "FY25", "FY26", "Growth"],
                                      "rows": [["Revenue", "80", "100", "120", "20.0%"], ["Costs", "90", "100", "80", "-20.0%"], ["Flat", "50", "60", "60", "0.0%"],
                                               ["Margin", "10.0%", "12.0%", "15.5%", "n.a."], ["Notes", "a", "b", "c", "d"], ["Base zero", "0", "0", "5", "–"]]})
    page = _open(gate, gate_site, viewport, row)
    sel = "#rb-arrows_probe"
    rev, cost, flat, margin = (page.locator(f"{sel} tbody tr").nth(i) for i in range(4))
    assert "▲" in rev.inner_text() and "+20.0%" in rev.inner_text() and rev.locator(".rv-delta.is-up").count() == 2, "an arrow on the latest period and one in the growth column"
    assert "▼" in cost.inner_text() and "20.0%" in cost.inner_text() and cost.locator(".rv-delta.is-down").count() == 2
    assert flat.locator(".rv-delta.is-flat").count() == 2 and "▬" in flat.inner_text()
    assert "+3.5 pp" in margin.inner_text() and margin.locator(".rv-delta.is-up").count() == 1, "a percentage row moves in percentage points"
    assert page.locator(f"{sel} tbody tr").nth(4).locator(".rv-delta").count() == 0 and page.locator(f"{sel} tbody tr").nth(5).locator(".rv-delta").count() == 0, "text rows and a zero base get no arrow"
    assert "show the change from the previous period" in page.locator(sel).inner_text()
    colours = page.evaluate("() => [...document.querySelectorAll('#rb-arrows_probe .rv-delta')].map(e => getComputedStyle(e).color)")
    assert len(set(colours)) == 3, "up, down and flat read differently"
    real = page.locator("#rb-kpis .rv-delta.is-up")
    assert real.count() >= 1 and "▲" in real.first.inner_text(), "the real return-on-net-worth row moves up"
    assert _no_overflow(page)
    page.locator(sel).scroll_into_view_if_needed()
    _shoot(page, f"research-cards-arrows-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_pictures_from_the_offer_document_sit_after_the_business_card_and_open_larger(gate, gate_site, viewport):
    page = _open(gate, gate_site, viewport, _row(), _pics(3) + [{**_pics(1)[0], "idx": 5, "b64": "<script>" + "A" * 200}])
    page.wait_for_selector("#rb-pictures")
    figs = page.locator("#rb-pictures .rv-gal-fig")
    assert figs.count() == 3, "the row with markup in it is dropped"
    order = page.evaluate("[...document.querySelectorAll('.rd-block')].map(e => e.id)")
    assert order.index("rb-pictures") == order.index("rb-business") + 1
    assert "Pictures from the offer document" in page.locator("#rb-pictures h3").inner_text() and "Offer document, page 4" in page.locator("#rb-pictures").inner_text()
    assert "not described or checked here" in page.locator("#rb-pictures .rd-intro").inner_text()
    assert page.locator(".rd-index a", has_text="Pictures from the offer document").count() == 1
    page.locator("#rb-pictures").scroll_into_view_if_needed()   # the pictures load lazily, so they are brought into view before they are checked
    for _ in range(40):   # the page forbids evaluated strings, so wait with a plain loop
        if page.evaluate("[...document.querySelectorAll('#rb-pictures img')].every(i => i.complete && i.naturalWidth > 0)"):
            break
        page.wait_for_timeout(100)
    assert page.evaluate("[...document.querySelectorAll('#rb-pictures img')].every(i => i.naturalWidth > 0 && i.src.startsWith('data:image/jpeg;base64,'))")
    assert _no_overflow(page)
    _shoot(page, f"research-cards-pictures-{viewport[0]}")
    page.locator("#rb-pictures .rv-gal-btn").first.click()
    z = page.locator(".rv-zoom")
    assert z.count() == 1 and z.get_attribute("role") == "dialog" and z.locator("img").get_attribute("src").startswith("data:image/jpeg")
    _shoot(page, f"research-cards-zoom-{viewport[0]}")
    page.keyboard.press("Escape")
    assert page.locator(".rv-zoom").count() == 0
    page.locator("#rb-pictures .rv-gal-btn").nth(1).click()
    page.locator(".rv-zoom-x").click()
    assert page.locator(".rv-zoom").count() == 0


def test_a_dossier_without_pictures_or_not_read_automatically_has_no_gallery_card(gate, gate_site):
    page = _open(gate, gate_site, VIEWPORTS[0], _row())
    page.wait_for_timeout(400)
    assert page.locator("#rb-pictures").count() == 0 and not page.locator(".rd-index a", has_text="Pictures").count()


def test_the_deeper_sections_note_shows_until_every_deeper_pass_has_run(gate, gate_site):
    page = _open(gate, gate_site, VIEWPORTS[0], _row(late=["glossary", "deep_a"]))
    assert page.locator(".rd-deepnote").count() == 1 and "still being read" in page.locator(".rd-deepnote").inner_text()
    full = _open(gate, gate_site, VIEWPORTS[0], _row())
    assert full.locator(".rd-deepnote").count() == 0
