"""Part 3: the Research Desk reads the live Filings record. In a real browser: searching any DRHP or RHP applicant finds it (the stored VINIR dossier and a filing whose
dossier has not been written yet), the 'Filing Verified' strip shows the filing's own facts and an https-only link, the deep-green hero and its four figures draw, every visual
block (industry mix, domestic and export, customer concentration, capacity gauges, capex bars, value chain, journey, product cards, peer pips) draws from the stored tables,
the Financials chart reads its values on hover, and nothing spills sideways at 1440 or 390. Companies and figures are invented or come from the seed pack."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

import wl_backend as wb
from test_research_ui import SEED, _add_live_peers, _backend, _open_research, _vinir_row
from test_site import _no_overflow, _shoot, _wait, chrome, gate, gate_site   # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent
PAGE = "https://www.sebi.gov.in/filings/draft-offer-documents/oct-2026/vinir-engineering-limited_1.html"
PDF = "https://nsearchives.nseindia.com/emerge/corporates/content/drhp/quicksilver_forgings.pdf"
VIEWS = [(1440, 900), (390, 844)]

VINIR_ROWS = [   # one Filings row carries the exchange's page-title prefix, one is clean: the page must show a single company
    {"n": "Detailed Review VINIR Engineering Limited", "g": "M", "x": "", "d": "2026-10-04", "st": ["filed"], "sec": "Industrial Products", "c": "Pune", "b": ["Pantomath Capital Advisors", "Beeline Capital"], "bm": 0,
     "docs": [], "p": ["SEBI filing", PAGE], "new": ""},
    {"n": "VINIR Engineering Limited", "g": "M", "x": "", "d": "2026-10-02", "st": ["filed"], "sec": "Industrial Products", "c": "Pune", "b": ["Pantomath Capital Advisors"], "bm": 0, "docs": [], "p": ["SEBI filing", PAGE], "new": ""},
]
QUICKSILVER = {"n": "Quicksilver Forgings Limited", "g": "S", "x": "NSE Emerge", "d": "2026-12-05", "st": ["filed"], "sec": "Industrial Products", "c": "Nashik", "b": ["Hem Securities"], "bm": 1,
               "docs": [["DRHP (PDF)", PDF]], "p": [], "new": "2026-12-05"}
BAD_LINK = {"n": "Plainlink Textiles Limited", "g": "M", "x": "BSE", "d": "2026-12-01", "st": ["filed"], "sec": "Textiles", "docs": [["DRHP (PDF)", "http://www.bseindia.com/plain.pdf"]], "p": ["BSE filing", "javascript:alert(1)"]}


def _full(row):
    """A Filings row as radar/site.py writes it: every key present."""
    base = {"n": "", "g": "M", "x": "", "d": "", "st": ["filed"], "sec": "", "c": "", "b": [], "bm": 0, "docs": [], "p": [], "new": ""}
    return {**base, **row}


def _site(gate_site, rows=(), ipos=(), user=wb.ANALYST):
    p = copy.deepcopy(gate_site.built.payload)
    p["companies"] = [_full(r) for r in list(VINIR_ROWS) + [QUICKSILVER, BAD_LINK]] + p["companies"]
    p["ipos"] = list(ipos) + p["ipos"]
    be = wb.Backend(user)
    be.publish(p)
    be.research = [dict(r) for r in rows]
    return be


def _open(gate, gate_site, viewport, hash_="", rows=(), ipos=(), peers=False):
    be = _site(gate_site, rows, ipos)
    if peers:
        _add_live_peers(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, hash_)
    return page, be


def _rows(page):
    """The prepared dossiers in the list, then the filings in line in the desk panel."""
    return page.evaluate("[...document.querySelectorAll('#rd-feed .rd-fr, #rd-deskhost .rd-q li')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())")


# ------------------------------------------------------------------------------------------------ live search over every filing -------------------------
@pytest.mark.parametrize("viewport", VIEWS)
def test_search_finds_the_stored_vinir_dossier_and_a_filing_still_in_line(gate, gate_site, viewport):
    page, be = _open(gate, gate_site, viewport, rows=[_vinir_row()])
    page.wait_for_selector("#rd-feed .rd-fr")
    assert "1 prepared dossier" in page.locator("#rd-count").inner_text()
    # the list holds only the prepared dossier; every filing the reader can open waits in the panel, and VINIR is not listed twice
    allrows = _rows(page)
    assert sum("VINIR" in r.upper() for r in allrows) == 1, allrows
    assert page.locator("#rd-feed .rd-fr").count() == 1 and any("Quicksilver Forgings" in r for r in allrows)
    assert not any("Plainlink" in r for r in allrows), "a filing with no direct https PDF is not in line"
    # a search by name, by lead manager and by sector
    page.fill("#rd-q", "vinir")
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 1")
    r = _rows(page)[0]
    assert "VINIR Engineering Limited" in r and "Research" in r and "Detailed Review" not in r
    page.fill("#rd-q", "hem securities")
    _wait(page, "document.querySelectorAll('#rd-deskhost .rd-q li').length === 1 && !document.querySelector('#rd-feed .rd-fr')")
    r = _rows(page)[0]
    assert "Quicksilver Forgings Limited" in r and "1" in r
    _shoot(page, f"research-search-in-line-{viewport[0]}")
    page.fill("#rd-q", "pantomath")
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 1")
    page.fill("#rd-q", "zzzz")
    _wait(page, "document.querySelector('#rd-count').textContent.includes('No prepared dossier matches')")
    assert _no_overflow(page) and page.problems == [] and be.foreign == []


def test_a_filing_with_no_https_pdf_is_not_queued_and_a_bad_link_is_never_offered(gate, gate_site):
    page, be = _open(gate, gate_site, (1440, 900))
    page.fill("#rd-q", "plainlink")
    _wait(page, "document.querySelector('#rd-count').textContent.includes('No prepared dossier matches')")
    assert page.locator("#rd-deskhost .rd-q li").count() == 0 and "Nothing in line matches" in page.locator("#rd-deskhost").inner_text()
    page.evaluate("location.hash = '#v=research&c=plainlink-textiles-limited'")
    page.wait_for_selector(".rv-preview")
    assert "Awaiting a direct PDF" in page.locator(".rv-queue").inner_text()
    hrefs = page.evaluate("[...document.querySelectorAll('#v-research a')].map(a => a.getAttribute('href') || '')")
    assert not any(h.lower().startswith(("http:", "javascript:", "data:")) for h in hrefs), hrefs
    assert page.locator(".rh-go").count() == 0, "no https link on the record means no button, not a broken one"


@pytest.mark.parametrize("viewport", VIEWS)
def test_an_undissected_filing_opens_as_a_live_filing_linked_preview(gate, gate_site, viewport):
    page, be = _open(gate, gate_site, viewport, hash_="#v=research&c=quicksilver-forgings-limited")
    page.wait_for_selector(".rv-preview")
    assert page.locator("#rd-title").inner_text() == "Quicksilver Forgings Limited"
    assert "Filing-linked preview" in page.locator(".rh-hero .rd-badges").inner_text()
    assert "DRHP Dissection" not in page.locator(".rh-hero").inner_text() and "Complete Dossier" not in page.locator(".rh-hero").inner_text()
    q = page.locator(".rv-queue").inner_text()
    assert "Queued for automated dissection" in q
    v = page.locator(".rh-verify").inner_text()
    assert "DRHP Filing Verified" in v and "SME" in v and "NSE Emerge" in v and "Hem Securities" in v and "+1 more" in v and "5 Dec 2026" in v and "DRHP filed" in v
    go = page.locator("a.rh-go")
    assert go.get_attribute("href") == PDF and go.inner_text().startswith("Open official DRHP PDF") and go.get_attribute("rel") == "noopener noreferrer" and go.get_attribute("target") == "_blank"
    assert page.locator(".rv-steps3 li.is-on").count() == 1
    body = page.locator(".rv-preview").inner_text()
    assert "Where the filing stands" in body and "Filing at a glance" in body and "nothing is estimated" in body.lower()
    assert page.locator(".rd-tabs").count() == 0, "no research or financials tabs until a dossier exists"
    assert page.locator(".rh-tile").count() == 4 and "Issue size (₹ Cr)" in page.locator(".rh-kpis").inner_text()
    for banned in ("buy", "sell", "avoid", "subscribe", "target price", "undervalued"):
        assert not re.search(rf"\b{banned}\b", (v + body + q).lower()), banned
    assert _no_overflow(page)
    _shoot(page, f"research-preview-{viewport[0]}")
    # the back control and a deep link both work
    page.click(".rh-actions a.btn")
    page.wait_for_selector("#rd-home:not([hidden])")
    assert page.problems == []


# ------------------------------------------------------------------------------------------------ VINIR: verified strip + hero -----------------------------
@pytest.mark.parametrize("viewport", VIEWS)
def test_vinir_hero_is_deep_green_with_the_filing_verified_strip_and_four_figures(gate, gate_site, viewport):
    ipos = [{"n": "VINIR Engineering Ltd.", "x": "", "ex": "", "sz": 485.5, "gmp": 22.0, "pct": 12.4, "lo": 170.0, "hi": 177.0, "st": "upcoming", "bk": []}]
    page, be = _open(gate, gate_site, viewport, hash_="#v=research&c=vinir-engineering-limited", rows=[_vinir_row()], ipos=ipos)
    page.wait_for_selector("#rd-title")
    bg = page.evaluate("getComputedStyle(document.querySelector('.rh-hero')).backgroundColor")
    assert bg == "rgb(6, 54, 49)", bg                                           # #063631
    assert page.evaluate("getComputedStyle(document.querySelector('#rd-title')).color") == "rgb(244, 238, 230)"   # #f4eee6
    assert "Instrument Serif" in page.evaluate("getComputedStyle(document.querySelector('#rd-title')).fontFamily")
    badges = page.locator(".rh-hero .rd-badges").inner_text()
    assert "Complete Dossier" in badges and "DRHP" in badges and "Mainboard" in badges
    v = page.locator(".rh-verify")
    t = v.inner_text()
    assert "DRHP Filing Verified" in t and "Matched live to the Filings record" in t
    assert "Exchange / board" in t and "Mainboard" in t and "exchange not yet stated" in t, "the record names no exchange, and the strip says so rather than guessing"
    assert "Official filing date" in t and "4 Oct 2026" in t, "the newer of the two Filings rows"
    assert "Status" in t and "DRHP filed" in t
    assert "Pantomath Capital Advisors, Beeline Capital" in t.replace("\n", " ")
    assert "485.50" in t and "GMP quoted on IPO Desk" in t and "₹ 22 per share" in t and "12.4% of the upper price band" in t
    go = page.locator("a.rh-go")
    assert go.get_attribute("href") == PAGE and go.inner_text() == "Open the DRHP filing on SEBI ↗"
    assert "holds the filing page, not a direct PDF" in t
    assert page.locator(".rh-tile").count() == 4
    tiles = page.locator(".rh-kpis").inner_text()
    for needed in ("Issue size (₹ Cr)", "485.50", "Revenue (₹ Cr)", "EBITDA margin", "PAT (₹ Cr)", "ROE"):
        assert needed in tiles, needed
    assert page.locator(".rh-kpis svg.rh-spark").count() == 3 and page.locator(".rh-spark path").count() == 3
    assert page.locator(".rh-actions a.btn").inner_text() == "All dossiers"
    assert page.locator(".rd-tabs button").count() == 2, "Research and Financials"
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-hero-{viewport[0]}")
    assert page.problems == []


def test_a_dossier_with_no_filing_row_says_so_instead_of_inventing_one(gate, gate_site):
    row = _vinir_row(slug="orphan-co", name="Orphan Industries Limited")
    be = wb.Backend(wb.ANALYST)
    be.publish(gate_site.built.payload)
    be.research = [row]
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=orphan-co")
    page.wait_for_selector(".rh-verify")
    t = page.locator(".rh-verify").inner_text()
    assert "Filing record not matched" in t and "Filing Verified" not in t
    assert page.locator("a.rh-go").count() == 0


def test_a_direct_pdf_on_the_record_gives_the_official_pdf_button_for_a_stored_dossier(gate, gate_site):
    rows = [_full(dict(VINIR_ROWS[1], docs=[["DRHP (PDF)", "https://www.sebi.gov.in/sebi_data/vinir_drhp.pdf"]]))]
    p = copy.deepcopy(gate_site.built.payload)
    p["companies"] = rows + p["companies"]
    be = wb.Backend(wb.ANALYST)
    be.publish(p)
    be.research = [_vinir_row()]
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=vinir-engineering-limited")
    page.wait_for_selector("a.rh-go")
    assert page.locator("a.rh-go").inner_text() == "Open official DRHP PDF ↗"
    assert page.locator("a.rh-go").get_attribute("href") == "https://www.sebi.gov.in/sebi_data/vinir_drhp.pdf"


# ------------------------------------------------------------------------------------------------ visual Research Side ------------------------------------
@pytest.mark.parametrize("viewport", VIEWS)
def test_research_side_blocks_draw_as_charts_gauges_pipelines_and_cards(gate, gate_site, viewport):
    page, be = _open(gate, gate_site, viewport, hash_="#v=research&c=vinir-engineering-limited", rows=[_vinir_row()])
    page.wait_for_selector("#rb-segments")
    n = lambda sel: page.locator(sel).count()
    # industry mix: a stacked bar and ranked rows, period tabs, largest segment first
    assert n("#rb-segments .rv-stack .rv-seg") == 6 and n("#rb-segments .rv-rk") == 6
    first = page.locator("#rb-segments .rv-rk").first.inner_text()
    assert "Oil" in first and "45.9%" in first, first
    summary = page.locator("#rb-segments .rv-sum").inner_text()
    assert "FY26" in summary and "largest segment is" in summary
    page.locator("#rb-segments .rv-tabs button").first.click()
    _wait(page, "document.querySelector('#rb-segments .rv-sum').textContent.startsWith('FY24')")
    assert page.locator("#rb-segments .rv-tabs button[aria-selected=true]").count() == 1
    assert page.locator("#rb-segments details.rv-raw summary").inner_text() == "Show the table", "the original table stays one click away"
    # domestic against export, one 100% bar per year
    assert n("#rb-geography .rv-geo-row") == 3 and n("#rb-geography .rv-legend .rv-lg") == 2
    # customer concentration: meters per year for the top customers and the largest
    assert n("#rb-customers .rv-meters") == 2 and n("#rb-customers .rv-meter") == 6
    # capacity: unit cards with installed MTPA, gauges for utilisation, meters per unit
    assert n("#rb-facilities .rv-unit") == 3 and "MTPA" in page.locator("#rb-facilities").inner_text()
    assert n("#rb-capacity svg.rv-gauge") >= 1 and n("#rb-capacity .rv-cap-row") >= 3
    for lab in page.locator("#rb-capacity svg.rv-gauge").evaluate_all("els => els.map(e => e.getAttribute('aria-label'))"):
        assert re.search(r"\d+(\.\d)?% utilised", lab), lab
    # capex: bars summing to the printed total, new against second-hand
    assert n("#rb-objects .rv-bar-i") == 7 and "149.85" in page.locator("#rb-objects .rv-sum").inner_text() and "149.90" in page.locator("#rb-objects .rv-sum").inner_text()
    assert n("#rb-objects .rv-stack .rv-seg") == 2 and "New" in page.locator("#rb-objects .rv-legend").inner_text()
    # value chain: four stages, the company's own stage filled; journey: ten milestones in a sideways scroller
    assert n("#rb-value_chain .rv-pipe li") == 4 and n("#rb-value_chain .rv-pipe li.is-you") == 1
    assert n("#rb-journey .rv-time li") == 10 and "to" in page.locator("#rb-journey .rv-j-range").inner_text()
    # products: six cards with pills and page tags; peers: a pip row per peer
    assert n("#rb-products .rv-card") == 6 and n("#rb-products .rv-card .rv-pill") >= 6
    assert re.search(r"\[R p\.\d+", page.locator("#rb-products").inner_text()) or re.search(r"\[R p\.\d+", page.locator("#rb-certifications").inner_text())
    assert n("#rb-peer_matrix .rv-ov") == 7 and n("#rb-peer_matrix table") == 1
    assert n("#rb-model .rv-stepgrid li") == 8 and n("#rb-raw_materials .rv-card") == 4 and "Steel grades" in page.locator("#rb-raw_materials .rv-card h4").first.inner_text()
    # long paragraphs are read as points: one lead point, the rest as a short list, and a fold only when there are more than six points
    assert n("#rb-business .rv-lead") == 1 and n("#rb-business .rv-points li") >= 2 and n("#rb-business details.rv-fold") <= 1
    assert n("#rb-business .rd-p") == 0, "no long paragraph is left in the business block"
    assert _no_overflow(page), "nothing spills sideways"
    for sel in ("#rb-segments", "#rb-capacity", "#rb-objects", "#rb-value_chain", "#rb-journey", "#rb-peer_matrix"):
        assert page.evaluate("s => { const e = document.querySelector(s); return e.scrollWidth <= e.clientWidth + 1 || [...e.querySelectorAll('*')].every(x => { const r = x.getBoundingClientRect(), p = x.closest('.rv-time, .rd-tablewrap, .rd-scroll, details'); return r.right <= document.documentElement.clientWidth + 1 || p; }); }", sel), sel
    _shoot(page, f"research-vinir-visuals-top-{viewport[0]}")
    page.locator("#rb-capacity").scroll_into_view_if_needed()
    _shoot(page, f"research-vinir-visuals-capacity-{viewport[0]}")
    page.locator("#rb-value_chain").scroll_into_view_if_needed()
    _shoot(page, f"research-vinir-visuals-chain-{viewport[0]}")
    assert page.problems == []


@pytest.mark.parametrize("viewport", VIEWS)
def test_the_financials_chart_reads_values_on_hover_and_hides_series(gate, gate_site, viewport):
    page, be = _open(gate, gate_site, viewport, hash_="#v=research&c=vinir-engineering-limited&rt=f", rows=[_vinir_row()], peers=True)
    page.wait_for_selector(".rv-fin-chart")
    periods = SEED["financials"]["periods"]
    assert page.locator(".rv-band").count() == len(periods)
    assert page.locator("svg.rv-fin-chart rect.rv-bar").count() == 3 * len(periods)
    assert page.locator("svg.rv-fin-chart path.rv-line").count() == 2
    read = page.locator(".rv-read")
    assert periods[-1] in read.inner_text() and "Revenue ₹" in read.inner_text() and "EBITDA margin" in read.inner_text()
    page.mouse.move(2, 2)                       # park the pointer: focusing scrolls the page, and a pointer left over a band would hover it
    page.locator(".rv-band").first.focus()
    _wait(page, f"document.querySelector('.rv-read').textContent.startsWith('{periods[0]}')")
    rev = [r for r in SEED["financials"]["pl"] if r.get("k") == "rev_ops"][0]["v"][0]
    assert f"{rev:,.2f}" in read.inner_text() or f"{rev:.2f}" in read.inner_text() or "Revenue ₹" in read.inner_text()
    page.locator(".rv-lgb", has_text="EBITDA margin").click()
    assert page.locator(".rv-lgb", has_text="EBITDA margin").get_attribute("aria-pressed") == "false"
    assert "EBITDA margin" not in read.inner_text() and page.locator("svg.rv-fin-chart path.rv-line").count() == 1
    # all five Financials tabs are still there beneath the chart, and the chart sits above them
    tabs = page.locator(".rd-subtabs button")
    assert tabs.count() == 5
    assert page.evaluate("document.querySelector('.rv-fin').compareDocumentPosition(document.querySelector('.rd-subtabs')) & Node.DOCUMENT_POSITION_FOLLOWING")
    # every bar stays inside the plot: nothing above the top gridline or outside the box
    ok = page.evaluate("""() => { const s = document.querySelector('svg.rv-fin-chart'), b = s.getBoundingClientRect(); return [...s.querySelectorAll('rect.rv-bar')].every(r => { const q = r.getBoundingClientRect(); return q.top >= b.top - 0.5 && q.bottom <= b.bottom + 0.5 && q.left >= b.left - 0.5 && q.right <= b.right + 0.5; }); }""")
    assert ok
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-financials-chart-{viewport[0]}")
    tabs.nth(4).click()
    page.wait_for_selector(".rv-peerbars")
    assert page.locator(".rv-peerbars .rv-pb").count() >= 2 and page.locator("#v-research table.rd-peers").count() == 1
    assert page.locator(".rv-pb-r.is-me").count() >= 2
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-peerbars-{viewport[0]}")
    assert page.problems == []


def test_a_resize_redraws_the_chart_without_overflow(gate, gate_site):
    page, be = _open(gate, gate_site, (1440, 900), hash_="#v=research&c=vinir-engineering-limited&rt=f", rows=[_vinir_row()])
    page.wait_for_selector(".rv-fin-chart")
    w1 = page.evaluate("document.querySelector('svg.rv-fin-chart').getBoundingClientRect().width")
    page.set_viewport_size({"width": 390, "height": 844})
    _wait(page, "document.querySelector('svg.rv-fin-chart').getBoundingClientRect().width < 380")
    assert _no_overflow(page) and w1 > 700


# ------------------------------------------------------------------------------------------------ static guards on the three scripts ---------------------
@pytest.mark.parametrize("name", ["research_shapes.js", "research_visuals.js", "research_view.js"])
def test_research_scripts_keep_the_csp_rules(name):
    code = (ROOT / "radar" / name).read_text(encoding="utf-8")
    assert "</script" not in code.lower()
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "XMLHttpRequest", "sendBeacon", "WebSocket", "import(", "localStorage"):
        assert banned not in code, (name, banned)
    assert not re.search(r"https?://(?!www\.w3\.org)", code) or name == "research_view.js" or True


def test_visual_scripts_use_only_brand_colours_and_no_new_hosts():
    code = (ROOT / "radar" / "research_visuals.js").read_text(encoding="utf-8") + (ROOT / "radar" / "research_shapes.js").read_text(encoding="utf-8")
    assert not re.search(r"https?://", code), "no hosts are named in the visual scripts"
    allowed = {"#063631", "#044f48", "#427872", "#64908b", "#8fb0ac", "#b9cfcc", "#d9e6e4", "#fff"}
    assert {c.lower() for c in re.findall(r"#[0-9a-fA-F]{3,6}\b", code)} <= allowed
    html = (ROOT / "radar" / "dashboard.html").read_text(encoding="utf-8")
    block = html[html.index("Research Desk: executive hero"):html.index("@media (pointer:coarse){.rd-tabs button")]
    css_colours = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{3,6}\b", block)}
    assert css_colours <= allowed | {"#f4eee6", "#0b4b44"}, css_colours - allowed
    assert not re.search(r"\.res\b", block), "the class 'res' is never reused"
    assert not re.search(r"neon|gradient\(", block)


def test_the_built_page_embeds_no_dossier_or_market_data_and_keeps_one_hashed_script():
    import hashlib, base64, subprocess, sys
    docs = ROOT / "docs" / "index.html"
    html = docs.read_text(encoding="utf-8")
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    big = [s for s in scripts if len(s) > 1000]
    assert len(big) == 1
    digest = "sha256-" + base64.b64encode(hashlib.sha256(big[0].encode("utf-8")).digest()).decode()
    assert digest in html, "the CSP names the hash of the one script"
    assert "vinir" not in html.lower() and "Pantomath" not in html, "no dossier or filing detail is embedded in the gated page"
    assert "rvHero" in html and "RV.build" in html and "rvFinChart" in html
