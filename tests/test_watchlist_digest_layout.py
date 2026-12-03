"""The Market Digest's cards: columns that cannot overflow, a price row at the same height on every card, a pill that agrees with the line
beneath it, honest empty wording, and derivatives chatter kept out of Orders and capex on the page itself.

Real Chrome against the stand-in Supabase, invented "Demo" companies, a fixed clock (Tuesday 1 December 2026, 11:30 in India)."""
from __future__ import annotations

import pytest

import wl_backend as wb
from test_watchlist_company import no_overflow, shot
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    ann_row, chrome, open_page, origin, script_of, wait_until)

WIDTHS = [(1440, 900), (1280, 800), (1024, 768), (768, 900), (390, 844)]

CARDS = """() => {
  const grid = document.querySelector('#work .cards'), wrap = document.querySelector('#work .cards-wrap');
  const g = grid.getBoundingClientRect(), out = {cols: getComputedStyle(grid).gridTemplateColumns.split(' ').length, wrap: wrap.getBoundingClientRect().width, cards: []};
  for (const c of grid.querySelectorAll('.card')) {
    const r = c.getBoundingClientRect(), pad = parseFloat(getComputedStyle(c).paddingRight), p = c.querySelector('.c-p'), sp = c.querySelector('svg.spark');
    let worst = 0;
    for (const d of c.querySelectorAll('*')) { const b = d.getBoundingClientRect(); if (b.width && b.right > r.right - pad + 0.5) worst = Math.max(worst, b.right - (r.right - pad)); }
    out.cards.push({name: c.querySelector('.c-n').textContent, top: Math.round(r.top), left: r.left, right: r.right, height: r.height,
      inGrid: r.right <= g.right + 0.5 && r.left >= g.left - 0.5, inner: c.scrollWidth <= c.clientWidth + 1, bleed: worst,
      pTop: p ? Math.round((p.getBoundingClientRect().top - r.top) * 2) / 2 : null, spTop: sp ? Math.round((sp.getBoundingClientRect().top - r.top) * 2) / 2 : null,
      spW: sp ? sp.getBoundingClientRect().width : null, text: c.innerText});
  }
  return out;
}"""


def cards(page):
    page.wait_for_selector("#work .cards .card")
    return page.evaluate(CARDS)


@pytest.mark.parametrize("w,h", WIDTHS)
def test_no_card_or_chart_passes_a_border_at_any_width(open_page, w, h):
    page, be = open_page(viewport=(w, h))
    if w < 900:
        page.click("#m-digest")
    got = cards(page)
    want = 3 if got["wrap"] >= 920 else 2 if got["wrap"] >= 620 else 1
    assert got["cols"] == want, f"the columns follow the width the cards are given ({got['wrap']:.0f}px)"
    assert len(got["cards"]) == 10 and no_overflow(page)
    for c in got["cards"]:
        assert c["inGrid"] and c["inner"] and c["bleed"] <= 0.5, c["name"]
        assert c["spW"] is None or 40 <= c["spW"] <= 140.5, "the chart scales inside its card: " + c["name"]
    shot(page, f"digest-{w}")
    assert page.problems == []


@pytest.mark.parametrize("w,h", [(1440, 900), (390, 844)])
def test_the_price_and_the_chart_sit_at_the_same_height_on_every_card_in_a_row(open_page, w, h):
    def sparse(be):
        # one card has nothing recent at all: no filing, no headline and no brief
        be.anns[:] = [a for a in be.anns if a["ticker"] != "DEMOTEXT"]
        be.news[:] = [n for n in be.news if n["ticker"] != "DEMOTEXT"]
        be.briefs[:] = [b for b in be.briefs if b["ticker"] != "DEMOTEXT"]
    page, _ = open_page(setup=sparse, viewport=(w, h))
    if w < 900:
        page.click("#m-digest")
    got = cards(page)
    rows: dict[int, list] = {}
    for c in got["cards"]:
        if c["pTop"] is not None:
            rows.setdefault(c["top"], []).append(c)
    assert rows
    texts = {c["name"]: c["text"] for c in got["cards"]}
    assert "No filings or headlines in the last 3 days." in texts["Demo Textiles Ltd"], "the empty card is really the sparse one"
    populated = [c for c in got["cards"] if c["pTop"] is not None and "No filings or headlines" not in c["text"]]
    assert populated, "and the others have filings"
    if w >= 900:
        assert any(len(v) > 1 for v in rows.values()), "cards share a row"
        for same_row in rows.values():
            assert len({c["pTop"] for c in same_row}) == 1, f"the price row starts at the same height: {[(c['name'], c['pTop']) for c in same_row]}"
            assert len({c["spTop"] for c in same_row}) == 1, "and so does the chart"
    # on any layout, a card with nothing recent starts its price row where a card with a filing and facts does
    everyone = {c["pTop"] for c in got["cards"] if c["pTop"] is not None and "No price yet" not in c["text"]}
    assert len(everyone) == 1, everyone
    shot(page, f"digest-sparse-{w}")
    assert page.problems == []


def test_the_title_is_market_digest(open_page):
    page, _ = open_page()
    assert page.inner_text(".digest .d-t") == "Market Digest" and "Marketplace" not in page.inner_text("#work")


def test_long_unbroken_text_stays_inside_its_card(open_page):
    blob = "X" * 400

    def evil(be):
        be.stocks["DEMOFORGE"]["name"] = "Demo Forge " + blob[:80]
        be.stocks["DEMOFORGE"]["sector"] = blob[:90]
        be.anns.append(ann_row(9001, "DEMOFORGE", "Demo Forge: orders worth " + blob, "Bagging/Receiving of orders/contracts", 1, detail=blob))
        be.briefs[0]["bullets"][0]["t"] = blob
        be.briefs[0]["catalyst_tag"] = "Earnings"
    for w, h in ((1440, 900), (390, 844)):
        page, _ = open_page(setup=evil, viewport=(w, h))
        if w < 900:
            page.click("#m-digest")
        got = cards(page)
        assert no_overflow(page) and all(c["inGrid"] and c["inner"] and c["bleed"] <= 0.5 for c in got["cards"]), w
        page.click("#work .imp-sw button:has-text('All')")
        got = cards(page)
        assert no_overflow(page) and all(c["inGrid"] and c["inner"] and c["bleed"] <= 0.5 for c in got["cards"]), w
        assert page.problems == []


# ----- the pill and the line agree ----------------------------------------------------------------------------------------------------

def test_the_pill_names_the_topic_of_the_line_beneath_it_even_when_the_brief_carries_another_tag(open_page):
    def mismatch(be):
        for b in be.briefs:
            if b["ticker"] == "DEMOFORGE":
                b["catalyst_tag"] = "Earnings"          # the brief's own tag says Earnings; the newest important filing is about orders
    page, _ = open_page(setup=mismatch)
    forge = page.locator("#work .card", has_text="Demo Forge")
    assert forge.locator(".c-h .tag").inner_text() == "Orders and capex"
    assert forge.locator(".ai-src").inner_text().split(" · ")[1] == "Orders and capex"
    # every card that shows both reads the same topic twice
    for i in range(page.locator("#work .card").count()):
        c = page.locator("#work .card").nth(i)
        if c.locator(".c-h .tag").count() and c.locator(".ai-src").count():
            parts = c.locator(".ai-src").inner_text().split(" · ")
            if len(parts) == 3:
                assert c.locator(".c-h .tag").inner_text() == parts[1], c.inner_text()


def test_a_card_with_nothing_important_does_not_carry_a_topic_pill(open_page):
    page, _ = open_page()
    green = page.locator("#work .card", has_text="Demo Green Energy")
    assert "Nothing important in the last 3 days." in green.inner_text() and green.locator(".c-h .tag").count() == 0


def test_an_empty_card_says_three_days_because_that_is_what_the_overview_reads(open_page):
    def empty(be):
        for t in ("DEMOTEXT",):
            be.anns[:] = [a for a in be.anns if a["ticker"] != t]
            be.news[:] = [n for n in be.news if n["ticker"] != t]
            be.briefs[:] = [b for b in be.briefs if b["ticker"] != t]
    page, _ = open_page(setup=empty)
    text = page.locator("#work .card", has_text="Demo Textiles").inner_text()
    assert "No filings or headlines in the last 3 days." in text and "3 months" not in text


def test_a_stock_without_a_brief_says_so_in_its_company_view(open_page):
    def none(be):
        be.briefs[:] = [b for b in be.briefs if b["ticker"] != "DEMOTEXT"]
    page, _ = open_page(setup=none)
    page.locator("#rail-list li.row", has_text="DEMOTEXT").locator(".row-main").click()
    page.wait_for_selector(".brief")
    wait_until(page, "!document.querySelector('.brief').innerText.includes('Loading')")
    assert page.inner_text(".brief") == "No 90-day brief has been written for this stock yet. It is added by a later sync run."


# ----- derivatives chatter is not an order, on the page too -----------------------------------------------------------------------

def test_derivatives_headlines_are_not_important_and_genuine_orders_still_are(open_page):
    def chatter(be):
        be.news[:] = [n for n in be.news if n["ticker"] != "DEMOTEXT"]
        be.news.append({"id": 8001, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": "Demo Textiles call contracts see heavy open interest at the 320 strike",
                        "snippet": "", "url": None, "published_at": wb._iso(5)})
        be.news.append({"id": 8002, "ticker": "DEMOTEXT", "outlet": "Demo Wire", "title": "F&O watch: Demo Textiles put contracts added",
                        "snippet": "", "url": None, "published_at": wb._iso(4)})
        be.news.append({"id": 8003, "ticker": "DEMOAUTO", "outlet": "Demo Wire", "title": "Demo Auto Components wins EPC contract worth Rs 300 crore",
                        "snippet": "", "url": None, "published_at": wb._iso(3)})
    page, _ = open_page(setup=chatter)
    textile = page.locator("#work .card", has_text="Demo Textiles").inner_text()
    assert "Nothing important in the last 3 days." in textile and "open interest" not in textile, "derivatives chatter is routine news"
    auto = page.locator("#work .card", has_text="Demo Auto").inner_text()
    assert "EPC contract" in auto and "Orders and capex" in auto, "genuine work stays important"
    page.click("#work .imp-sw button:has-text('All')")
    assert "Headlines only, no filings in the last 3 days." in page.locator("#work .card", has_text="Demo Textiles").inner_text()
    assert page.problems == []
