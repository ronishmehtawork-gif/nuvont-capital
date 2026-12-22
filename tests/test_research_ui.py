"""The Research Desk in a real browser: the five-section navigation, a stored dossier (Research Side and all five Financials tabs), a Listed Coverage view built on demand,
the Bank/NBFC guard, the admin uploader, and the 'Research' links on Filings. Every company, price and figure here is invented or comes from the seed pack; the database is
the stand-in in tests/wl_backend.py."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

import pytest

import wl_backend as wb
from test_site import (VIEWPORTS, _no_overflow, _rest, _shoot, _sign_in, _wait, chrome, gate, gate_site)   # noqa: F401  (fixtures)

SEED = json.loads((Path(__file__).resolve().parent.parent / "data" / "research" / "vinir-engineering-limited.json").read_text(encoding="utf-8"))
NAV_LABELS_LONG = ["Filings", "IPO Desk", "Research Desk", "Sector Outlook", "Watchlist"]


def _vinir_row(**over) -> dict:
    row = {k: SEED[k] for k in ("slug", "name", "stage", "dossier_tier", "sector", "ticker", "source", "research", "financials", "peers", "valuation")}
    row.update(id=1, model_path=None, updated_at="2026-12-08T10:00:00+00:00", created_at="2026-12-08T10:00:00+00:00")
    row.update(over)
    return row


def _backend(gate_site, rows=(), user=wb.ANALYST):
    be = wb.Backend(user)
    be.publish(gate_site.built.payload)
    be.research = [dict(r) for r in rows]
    return be


def _open_research(page, hash_=""):
    """Sign in on the gate, then go to the Research Desk through its card (or straight to a deep link)."""
    _sign_in(page)
    if hash_:
        page.evaluate("h => { location.hash = h }", hash_)
        page.wait_for_selector("#v-research:not([hidden])")
    else:
        page.click('#portals a[data-v="research"]')
        page.wait_for_selector("#v-research:not([hidden])")


# ---------------------------------------------------------------- the five-section navigation, both pages ---------------------------------------
def _nav_report(page, selector):
    return page.evaluate("""sel => {
      const nav = document.querySelector(sel), r = nav.getBoundingClientRect(), vw = document.documentElement.clientWidth;
      const items = [...nav.querySelectorAll('button[role=tab], a')].filter(e => e.offsetParent !== null);
      const boxes = items.map(e => { const b = e.getBoundingClientRect(); return { l: b.left, r: b.right, t: b.top, b: b.bottom, text: e.innerText.trim(), clipped: e.scrollWidth > e.clientWidth + 1 }; });
      let overlap = false; for (let i = 1; i < boxes.length; i++) if (boxes[i].l < boxes[i - 1].r - 0.5 && Math.abs(boxes[i].t - boxes[i - 1].t) < 4) overlap = true;
      return { left: r.left, right: r.right, vw, n: items.length, texts: boxes.map(b => b.text), clipped: boxes.filter(b => b.clipped).length, overlap, lines: new Set(boxes.map(b => Math.round(b.t))).size,
               over: document.documentElement.scrollWidth - document.documentElement.clientWidth };
    }""", selector)


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_five_section_bar_fits_on_the_main_page_and_the_watchlist_page(gate, gate_site, viewport):
    ctx, be = gate.context(viewport)
    main = gate.page_in(ctx, be)
    _sign_in(main)
    main.click("#gate-skip")
    main.wait_for_selector("#v-filings:not([hidden])")
    main.wait_for_timeout(500)
    a = _nav_report(main, "nav.seg-nav")
    assert a["n"] == 5 and a["over"] <= 0 and a["left"] >= -0.5 and a["right"] <= a["vw"] + 0.5, a
    assert not a["overlap"] and a["clipped"] == 0 and a["lines"] == 1, a
    if viewport[0] >= 1181:
        assert a["texts"] == NAV_LABELS_LONG, a["texts"]
    _shoot(main, f"nav-main-{viewport[0]}")
    desk = gate.page_in(ctx, be, "watchlist.html")
    desk.wait_for_selector("#app:not([hidden])")
    desk.wait_for_timeout(500)
    b = _nav_report(desk, "nav.seg-nav")
    assert b["n"] == 5 and b["over"] <= 0 and b["left"] >= -0.5 and b["right"] <= b["vw"] + 0.5, b
    assert not b["overlap"] and b["clipped"] == 0 and b["lines"] == 1, b
    if viewport[0] >= 1181:
        assert b["texts"] == NAV_LABELS_LONG, b["texts"]
    _shoot(desk, f"nav-watchlist-{viewport[0]}")
    assert main.problems == [] and desk.problems == []


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_3d_gate_opens_to_five_cards_with_research_desk_third_and_nothing_spills_sideways(gate, gate_site, viewport):
    ctx, be = gate.context(viewport)
    page = gate.page_in(ctx, be)
    _sign_in(page)
    page.mouse.move(2, 2)                      # the pointer is still where the sign-in button was: a hovered card lifts 6px
    page.wait_for_timeout(400)
    cards = page.locator("#portals a.portal")
    assert cards.count() == 5 and "n5" in page.get_attribute("#portals", "class")
    names = page.evaluate("[...document.querySelectorAll('#portals a.portal .pn')].map(e => e.textContent.trim())")
    assert names == ["Filings", "IPO Desk", "Research Desk", "Sector Outlook", "Watchlist Desk"], names
    hrefs = page.evaluate("[...document.querySelectorAll('#portals a.portal')].map(a => a.getAttribute('data-v') || a.getAttribute('href'))")
    assert hrefs == ["filings", "desk", "research", "sectors", "watchlist.html"], hrefs
    boxes = [cards.nth(i).bounding_box() for i in range(5)]
    assert all(b and b["width"] > 100 and b["height"] > 60 and b["x"] >= -0.5 and b["x"] + b["width"] <= viewport[0] + 0.5 for b in boxes), boxes
    if viewport[0] > 1120:
        assert max(b["y"] for b in boxes) - min(b["y"] for b in boxes) < 2 and max(b["height"] for b in boxes) - min(b["height"] for b in boxes) < 2, "five across, one height"
    elif viewport[0] <= 820:
        assert len({round(b["x"]) for b in boxes}) == 1 and len({round(b["width"]) for b in boxes}) == 1, "one aligned column on a phone"
    assert _no_overflow(page) and page.evaluate("[...document.querySelectorAll('#portals .pn')].every(e => e.scrollWidth <= e.clientWidth + 1)"), "no heading is cut off"
    _shoot(page, f"gate-5-cards-{viewport[0]}")
    page.click('#portals a[data-v="research"]')
    page.wait_for_selector("#v-research:not([hidden])")
    assert page.evaluate("location.hash").endswith("v=research")
    assert page.problems == []


@pytest.mark.parametrize("width", [1280, 1180, 1100, 1024, 960, 900, 860, 820, 768, 720, 640, 560, 480, 360])
def test_the_five_section_bar_never_pushes_either_page_sideways_at_in_between_widths(gate, gate_site, width):
    """The laptop, tablet and split-screen widths between the three phone and desktop sizes: the header (brand, five tabs, status, sign-out) stays inside the page."""
    ctx, be = gate.context((width, 800))
    main = gate.page_in(ctx, be)
    _sign_in(main)
    main.click("#gate-skip")
    main.wait_for_selector("#v-filings:not([hidden])")
    main.wait_for_timeout(300)
    a = _nav_report(main, "nav.seg-nav")
    assert a["n"] == 5 and a["over"] <= 0 and a["right"] <= a["vw"] + 0.5 and not a["overlap"] and a["clipped"] == 0 and a["lines"] == 1, (width, a)
    assert main.evaluate("(() => { const b = document.querySelector('#signout, .bar button.btn'); return b ? b.getBoundingClientRect().right : 0 })()") <= width + 0.5
    desk = gate.page_in(ctx, be, "watchlist.html")
    desk.wait_for_selector("#app:not([hidden])")
    desk.wait_for_timeout(300)
    b = _nav_report(desk, "nav.seg-nav")
    assert b["n"] == 5 and b["over"] <= 0 and b["right"] <= b["vw"] + 0.5 and not b["overlap"] and b["clipped"] == 0 and b["lines"] == 1, (width, b)
    assert desk.evaluate("document.getElementById('signout').getBoundingClientRect().right") <= width + 0.5
    assert main.problems == [] and desk.problems == []


# ---------------------------------------------------------------- helpers to read what the page drew --------------------------------------------------
def _num(s):
    s = (s or "").strip().replace("−", "-").replace(",", "").replace("₹", "").replace("%", "").replace("x", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _table(page, caption):
    """The table whose (screen-reader) caption is `caption`: {'head': [...], 'rows': {first cell: [other cells]}, 'order': [first cells]}."""
    return page.evaluate("""cap => {
      const t = [...document.querySelectorAll('#rd-co table')].find(x => x.caption && x.caption.textContent.trim() === cap);
      if (!t) return null;
      const head = [...t.tHead.rows[0].cells].map(c => c.textContent.trim()), rows = {}, order = [];
      for (const tr of t.tBodies[0].rows) { const c = [...tr.cells].map(x => x.innerText.replace(/\\s+/g, ' ').trim()); rows[c[0]] = c.slice(1); order.push(c[0]); }
      return { head, rows, order };
    }""", caption)


def _first(rows, prefix):
    key = next((k for k in rows if k.startswith(prefix)), None)
    assert key is not None, (prefix, list(rows))
    return rows[key]


def _close(cells, expect, tol, what=""):
    got = [_num(c) for c in cells[:len(expect)]]
    assert len(got) == len(expect), (what, cells)
    for g, e in zip(got, expect):
        assert (g is None and e is None) or (g is not None and e is not None and abs(g - e) <= tol), (what, cells, expect)


class Vinir:
    """The seed company's statements, read independently of the page's own script: this is the arithmetic the page must reproduce."""
    F = SEED["financials"]

    @classmethod
    def row(cls, stmt, k):
        return next(r["v"] for r in cls.F[stmt] if r.get("k") == k)

    def __init__(self):
        g = self.row
        self.rev, self.pbt, self.pat = g("pl", "rev_ops"), g("pl", "pbt"), g("pl", "pat")
        self.fin, self.dep = g("pl", "fin"), g("pl", "dep")
        self.ebitda = [p + f + d for p, f, d in zip(self.pbt, self.fin, self.dep)]
        self.ebit = [p + f for p, f in zip(self.pbt, self.fin)]
        self.nw, self.ta, self.cl = g("bs", "total_equity"), g("bs", "total_assets"), g("bs", "total_cl")
        self.debt = g("bs", "bor_c")                  # the only borrowings line the pack carries
        self.cfo = g("cf", "cfo")
        self.recv, self.inv = g("bs", "receivables"), g("bs", "inventories")
        self.pay = [a + b for a, b in zip(g("bs", "pay_msme"), g("bs", "pay_other"))]
        self.cogs = [m + i for m, i in zip(g("pl", "cogs_materials"), g("pl", "inv_change"))]

    @staticmethod
    def avg(a, i):
        return (a[i] + a[i - 1]) / 2 if i > 0 else a[i]

    def per(self, f):
        return [f(i) for i in range(len(self.rev))]

    def metrics(self):
        capemp = [a - c for a, c in zip(self.ta, self.cl)]
        m = {}
        m["ebitda_m"] = self.per(lambda i: self.ebitda[i] / self.rev[i] * 100)
        m["pat_m"] = self.per(lambda i: self.pat[i] / self.rev[i] * 100)
        m["roce"] = self.per(lambda i: self.ebit[i] / self.avg(capemp, i) * 100)
        m["roe"] = self.per(lambda i: self.pat[i] / self.avg(self.nw, i) * 100)
        m["de"] = self.per(lambda i: self.debt[i] / self.nw[i])
        m["cfo_pat"] = self.per(lambda i: self.cfo[i] / self.pat[i] * 100)
        m["dso"] = self.per(lambda i: self.avg(self.recv, i) / self.rev[i] * 365)
        m["dio"] = self.per(lambda i: self.avg(self.inv, i) / self.cogs[i] * 365)
        m["dpo"] = self.per(lambda i: self.avg(self.pay, i) / self.cogs[i] * 365)
        m["ccc"] = [a + b - c for a, b, c in zip(m["dso"], m["dio"], m["dpo"])]
        m["turn"] = self.per(lambda i: self.rev[i] / self.avg(self.ta, i))
        m["lev"] = self.per(lambda i: self.avg(self.ta, i) / self.avg(self.nw, i))
        return m


V = Vinir()
VM = V.metrics()


def _open_vinir(page, extra_hash=""):
    _open_research(page, "#v=research&c=vinir-engineering-limited" + extra_hash)
    page.wait_for_selector("#rd-title")


# ---------------------------------------------------------------- the stored dossier: list, header, Research Side -------------------------------------
@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_research_desk_lists_a_stored_dossier_and_opens_its_research_side(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-feed .rd-fr")
    rows = page.locator("#rd-feed .rd-fr")
    assert rows.count() == 1
    assert SEED["name"] in rows.first.inner_text() and rows.first.locator("a.rd-go").inner_text().strip() == "Research ↗"
    assert page.locator("#rd-admin").is_hidden(), "a member is not offered the uploader"
    assert _no_overflow(page)
    _shoot(page, f"research-home-{viewport[0]}")
    # search narrows the list; a miss says so
    page.fill("#rd-q", "zzzz")
    _wait(page, "document.querySelector('#rd-count').textContent.includes('No prepared dossier matches')")
    page.fill("#rd-q", "vinir")
    _wait(page, "document.querySelectorAll('#rd-feed .rd-fr').length === 1")
    rows.first.locator("a.rd-go").click()
    page.wait_for_selector("#rd-title")
    assert page.locator("#rd-title").inner_text() == SEED["name"]
    head = page.locator(".rd-head").inner_text()
    assert "Complete Dossier" in head and "DRHP" in head
    body = page.locator("#v-research").inner_text()
    assert "Full Analyst Model" not in body
    # the 16-block DRHP template plus the questions and the peer matrix: every block drawn, each with an entry in the index
    ids = page.evaluate("[...document.querySelectorAll('.rd-block')].map(b => b.id)")
    expect = [f"rb-{b['id']}" for b in SEED["research"]["blocks"]]
    assert ids == expect and len(ids) == 18
    assert page.locator(".rd-index a").count() == 18
    for needed in ("rb-raw_materials", "rb-industry", "rb-certifications", "rb-peer_matrix", "rb-questions"):
        assert needed in ids, needed
    # licences and certifications carry page tags, the industry block labels its market estimates as cited ones
    cert = page.locator("#rb-certifications").inner_text()
    assert re.search(r"\[R p\.\d+", page.locator("#rb-certifications .rd-tag").all_inner_texts().__str__()) or re.search(r"\[R p\.\d+", cert)
    assert "cited" in page.locator("#rb-industry").inner_text().lower()
    # the peer product matrix lists every peer from the pack
    pm = page.locator("#rb-peer_matrix tbody tr")
    assert pm.count() == len(SEED["peers"]) and "Bharat Forge" in page.locator("#rb-peer_matrix").inner_text()
    # management diligence questions: numbered, analytical, no verdicts
    # the questions are grouped into one tab per theme: every question is reachable, in order, and the tab labels carry the counts
    seed_q = next(b for b in SEED["research"]["blocks"] if b["id"] == "questions")["groups"]
    tabs = page.locator("#rb-questions .rv-tabs button")
    assert tabs.count() == len(seed_q) and sum(len(g["items"]) for g in seed_q) == 17
    seen, qtext = [], ""
    for i, g in enumerate(seed_q):
        tabs.nth(i).click()
        assert tabs.nth(i).get_attribute("aria-selected") == "true" and f"({len(g['items'])})" in tabs.nth(i).inner_text()
        got = page.locator("#rb-questions ol.rd-qs li").all_inner_texts()
        assert got == [q["q"] for q in g["items"]], g["theme"]
        seen += got
        qtext += " ".join(got).lower()
    assert len(seen) == 17
    for banned in ("we recommend", "buy", "sell", "avoid", "subscribe", "target price", "undervalued", "overvalued"):
        assert not re.search(rf"\b{re.escape(banned)}\b", qtext), banned
    assert _no_overflow(page), "wide tables scroll inside their own box"
    _shoot(page, f"research-vinir-research-{viewport[0]}")
    # clicking an entry in the index scrolls to its block, and the browser's Back button returns to the list
    page.click('.rd-index a[href="#rb-capacity"]')
    _wait(page, "(() => { const t = document.querySelector('#rb-capacity').getBoundingClientRect().top; return t > 0 && t < window.innerHeight * 0.5; })()", 6000)
    page.go_back()
    page.wait_for_selector("#rd-feed .rd-fr")
    assert page.problems == [] and be.foreign == []


# ---------------------------------------------------------------- Financials Side: the KPI strip and all five tabs -----------------------------------
@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_financials_side_draws_the_kpi_strip_and_all_five_tabs_with_the_right_numbers(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    # three of the seven peers are listed in the stand-in database, with annual, balance and cash-flow tables as the workers store them
    _add_live_peers(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page, "&rt=f")
    page.wait_for_selector(".rd-kpis")
    tiles = page.locator(".rd-kpis .rd-tile")
    assert tiles.count() == 9
    kp = {t.locator(".rd-tl").inner_text(): t.locator(".rd-tv").inner_text() for t in tiles.all()}
    assert abs(_num(kp["Topline"]) - V.rev[-1]) < 0.006 and abs(_num(kp["EBITDA"]) - V.ebitda[-1]) < 0.006 and abs(_num(kp["PAT"]) - V.pat[-1]) < 0.006
    assert abs(_num(kp["Net worth"]) - V.nw[-1]) < 0.006 and abs(_num(kp["Total debt"]) - V.debt[-1]) < 0.006
    assert abs(_num(kp["ROCE"]) - VM["roce"][-1]) < 0.06 and abs(_num(kp["ROE"]) - VM["roe"][-1]) < 0.06 and abs(_num(kp["Cash conversion cycle"]) - VM["ccc"][-1]) < 0.6
    subtabs = page.locator(".rd-subtabs button")
    assert subtabs.all_inner_texts() == ["Summary & Ratios", "P&L Statement", "Balance Sheet", "Cash Flow", "Peer Comps & Valuation"]
    _shoot(page, f"research-vinir-kpis-{viewport[0]}")

    # --- Summary & Ratios
    s = _table(page, "Multi-year summary")
    assert s["head"][0].startswith("₹ Cr") and s["head"][1:4] == ["FY24", "FY25", "FY26"] and s["head"][4] == "Listed peer median, latest"
    _close(_first(s["rows"], "Revenue from operations"), V.rev, 0.006, "revenue")
    _close(_first(s["rows"], "EBITDA margin"), VM["ebitda_m"], 0.06, "EBITDA margin")
    _close(_first(s["rows"], "PAT margin"), VM["pat_m"], 0.06, "PAT margin")
    _close(_first(s["rows"], "ROCE"), VM["roce"], 0.06, "ROCE")
    _close(_first(s["rows"], "ROE"), VM["roe"], 0.06, "ROE")
    _close(_first(s["rows"], "Debt to equity"), VM["de"], 0.006, "D/E")
    _close(_first(s["rows"], "CFO / PAT"), VM["cfo_pat"], 0.06, "CFO/PAT")
    assert _first(s["rows"], "Revenue growth")[0] in ("–", "n.m.") and abs(_num(_first(s["rows"], "Revenue growth")[2]) - (V.rev[2] / V.rev[1] - 1) * 100) < 0.06
    # the peer-median column is filled from the three live peers (EBITDA %, PAT %, ROCE %, ROE %) and left as a dash where none is stored
    assert _num(_first(s["rows"], "PAT margin")[3]) is not None
    assert _first(s["rows"], "Net worth")[3] == "–"
    ws = _table(page, "Working capital cycle")
    _close(_first(ws["rows"], "Debtor days"), VM["dso"], 0.6, "debtor days")
    _close(_first(ws["rows"], "Inventory days"), VM["dio"], 0.6, "inventory days")
    _close(_first(ws["rows"], "Payable days"), VM["dpo"], 0.6, "payable days")
    _close(_first(ws["rows"], "Cash conversion cycle"), VM["ccc"], 0.6, "CCC")
    dp = _table(page, "DuPont analysis")
    pat_m = _first(dp["rows"], "PAT margin")
    _close(pat_m, VM["pat_m"], 0.06, "dupont margin")
    _close(_first(dp["rows"], "× Asset turnover"), VM["turn"], 0.006, "turnover")
    _close(_first(dp["rows"], "× Financial leverage"), VM["lev"], 0.006, "leverage")
    _close(_first(dp["rows"], "= Return on equity"), VM["roe"], 0.06, "DuPont ROE reconciles")
    assert "multiply to the ROE" in page.locator(".rd-panel").inner_text()
    assert page.locator(".rd-bars-grid .rd-bar").count() >= 12
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-summary-{viewport[0]}")

    # --- P&L, Balance Sheet, Cash Flow
    page.click('.rd-subtabs button[data-k="pl"]')
    pl = _table(page, "Profit and loss")
    assert pl["head"] == ["₹ Cr", "FY24", "FY25", "FY26", "Source"]
    _close(_first(pl["rows"], "Revenue from operations"), V.rev, 0.006, "P&L revenue")
    _close(_first(pl["rows"], "Profit after tax"), V.pat, 0.006, "P&L PAT")
    _close(_first(pl["rows"], "EBITDA (profit before tax + finance costs + depreciation)"), V.ebitda, 0.006, "P&L EBITDA")
    assert "[CALC]" in " ".join(_first(pl["rows"], "EBITDA margin"))
    _shoot(page, f"research-vinir-pl-{viewport[0]}")
    page.click('.rd-subtabs button[data-k="bs"]')
    bs = _table(page, "Balance sheet")
    _close(_first(bs["rows"], "Total assets"), V.ta, 0.006, "BS total assets")
    _close(_first(bs["rows"], "Total equity and liabilities"), V.ta, 0.006, "BS balances")
    assert "total assets equal total equity and liabilities in every period" in page.locator(".rd-panel").inner_text()
    assert [x for x in bs["order"] if x.startswith(("Part A", "Part B"))] != [] or len(bs["order"]) > 30
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-bs-{viewport[0]}")
    page.click('.rd-subtabs button[data-k="cf"]')
    cf = _table(page, "Cash flow")
    _close(_first(cf["rows"], "Net cash from operating activities"), V.cfo, 0.006, "CFO")
    _close(_first(cf["rows"], "CFO / PAT"), VM["cfo_pat"], 0.06, "CF CFO/PAT")
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-cf-{viewport[0]}")

    # --- Peer Comps & Valuation Matrix
    page.click('.rd-subtabs button[data-k="pc"]')
    page.wait_for_selector(".rd-peers")
    pc = _table(page, "Peer operating and valuation benchmarking")
    assert pc["head"][0] == "Company" and "Market cap (₹ Cr)" in pc["head"] and "EV/EBITDA (x)" in pc["head"] and "PEG (x)" in pc["head"] and len(pc["head"]) == 14
    assert pc["order"][0].startswith(SEED["name"]) and pc["order"][-2].startswith("Peer median") and pc["order"][-1].startswith("Peer mean")
    assert len(pc["order"]) == 1 + 7 + 2
    live = [r for r in pc["order"] if r.startswith(("Bharat Forge", "Ramkrishna Forgings", "Azad Engineering"))]
    assert len(live) == 3
    for name in live:
        cells = next(v for k, v in pc["rows"].items() if k.startswith(name))
        assert _num(cells[0]) is not None and _num(cells[8]) is not None, (name, cells)     # market cap and P/E come from the live tables
    for name in ("MTAR Technologies", "Happy Forgings", "MM Forgings", "Balu Forge"):
        cells = next(v for k, v in pc["rows"].items() if k.startswith(name))
        assert all(c in ("–", "") for c in cells), (name, cells)                              # no stored or live figures: dashes, never made-up numbers
    exp = _live_peer_expectations()
    med_pe = sorted(e["pe"] for e in exp.values())[1]                                         # the median of three values
    median_row = pc["rows"]["Peer median"] if "Peer median" in pc["rows"] else _first(pc["rows"], "Peer median")
    assert abs(_num(median_row[8]) - med_pe) < 0.06, (median_row, med_pe)
    mean_row = _first(pc["rows"], "Peer mean")
    assert abs(_num(mean_row[8]) - sum(e["pe"] for e in exp.values()) / 3) < 0.06
    for tkr, e in exp.items():
        cells = next(v for k, v in pc["rows"].items() if k.startswith(e["name"]))
        assert abs(_num(cells[0]) - e["mcap"]) < 0.06 and abs(_num(cells[8]) - e["pe"]) < 0.06, (tkr, cells)
        assert abs(_num(cells[4]) - e["pat_pct"]) < 0.06 and abs(_num(cells[3]) - e["ebitda_pct"]) < 0.06, (tkr, cells)
    assert page.locator(".rd-peers td.rd-live").count() > 0, "live peer cells are marked"
    # the Peer median and Peer mean rows are ordinary table rows: not the dark-green tiles of the home page, full width, same cell layout as every other row
    rows_box = page.evaluate("""() => [...document.querySelectorAll('.rd-peers tbody tr.rd-statrow')].map(tr => {
      const cs = getComputedStyle(tr), r = tr.getBoundingClientRect(), t = tr.closest('table').getBoundingClientRect(), td = tr.querySelector('td'), tc = getComputedStyle(td);
      return { display: cs.display, bg: tc.backgroundColor, fg: tc.color, w: Math.round(r.width), tw: Math.round(t.width), cells: tr.children.length };
    })""")
    assert len(rows_box) == 2, rows_box
    for r in rows_box:
        assert r["display"] == "table-row" and r["w"] >= r["tw"] - 2 and r["cells"] == 1 + 13, r
        assert r["bg"] != "rgb(6, 54, 49)" and r["fg"] != "rgb(244, 238, 230)", r            # not the green tile with cream text
    assert page.locator(".rd-peers .rd-stat, #v-research table .rd-stat").count() == 0
    # Part B: sensitivity at the DRHP's hypothetical bands (700 to 1,200 Cr), beside the peer median; arithmetic only
    vb = _table(page, "Multiples at hypothetical market capitalisations")
    assert len(vb["order"]) == 6 + 1 and vb["order"][-1] == "Peer median"
    for band in SEED["valuation"]["bands_cr"]:
        assert any(_num(k) == band for k in vb["order"]), band
    fresh, shares = SEED["valuation"]["fresh_issue_cr"], SEED["valuation"]["shares_post_cr"]
    cash = V.row("bs", "cash")[-1] + V.row("bs", "bank_other")[-1]
    for band in SEED["valuation"]["bands_cr"]:
        cells = next(v for k, v in vb["rows"].items() if _num(k) == band)
        ev = band - fresh + V.debt[-1] - cash
        assert abs(_num(cells[0]) - ev) < 0.06, (band, cells, ev)                             # EV deducts the fresh issue and cash, adds borrowings
        assert abs(_num(cells[1]) - band / V.pat[-1]) < 0.06, (band, cells)                   # P/E on the latest PAT
        assert abs(_num(cells[2]) - ev / V.ebitda[-1]) < 0.06, (band, cells)                  # EV / EBITDA
        assert abs(_num(cells[3]) - band / (V.nw[-1] + fresh)) < 0.06, (band, cells)          # P/B on net worth plus the fresh issue
        assert abs(_num(cells[4]) - band / V.rev[-1]) < 0.06, (band, cells)                   # P/S
        assert cells[5] == "n.m.", (band, cells)                                              # PAT fell over the period, so PEG is not meaningful
    text = page.locator(".rd-panel").inner_text()
    assert "not forecasts, price targets or views on value" in text
    for banned in ("target price of", "we recommend", "undervalued", "overvalued", "fair value of", "upside"):
        assert banned not in text.lower(), banned
    assert _no_overflow(page)
    _shoot(page, f"research-vinir-peers-{viewport[0]}")
    assert page.problems == [] and be.foreign == []


# ---------------------------------------------------------------- the stand-in database's listed peers -----------------------------------------------
def _screener_block(periods, rows):
    return {"p": periods, "r": rows}


LIVE_PEERS = {
    # ticker: (name, market cap Cr, P/E, then FY24..FY26 sales, operating profit, interest, depreciation, PBT, net profit, equity capital, reserves, borrowings, total assets)
    "BHARATFORG": ("Bharat Forge", 56000.0, 62.5, [14000, 15100, 16500], [2700, 2900, 3200], [300, 320, 310], [650, 700, 740], [1900, 2100, 2400], [1500, 1650, 1850], 93, [6000, 6600, 7400], [3300, 3100, 3000], [17000, 18000, 19500]),
    "RKFORGE": ("Ramkrishna Forgings", 12000.0, 38.0, [3000, 3400, 3900], [650, 720, 830], [120, 130, 125], [140, 150, 170], [400, 450, 540], [300, 340, 400], 36, [1700, 2000, 2400], [1200, 1300, 1400], [4500, 5000, 5600]),
    "AZAD": ("Azad Engineering", 9000.0, 72.0, [340, 420, 520], [105, 130, 165], [20, 25, 22], [18, 22, 30], [70, 90, 120], [55, 70, 95], 29, [450, 560, 700], [150, 200, 260], [800, 1000, 1250]),
}


def _add_live_peers(be):
    for tkr, (name, mcap, pe, sales, op, interest, dep, pbt, pat, eq, res, bor, ta) in LIVE_PEERS.items():
        be.stocks[tkr] = wb._stock(tkr, name + " Ltd", 100.0, 99.0, "Capital Goods", "Industrial Products", mcap, pe, 12.0, 15.0)
        yp = ["Mar 2024", "Mar 2025", "Mar 2026"]
        be.financials[tkr] = {"ticker": tkr, "fetched_at": wb._iso(60 * 20), "quarterly": None,
                              "annual": _screener_block(yp, {"Sales": sales, "Operating Profit": op, "Interest": interest, "Depreciation": dep, "Profit before tax": pbt, "Net Profit": pat}),
                              "balance": _screener_block(yp, {"Equity Capital": [eq] * 3, "Reserves": res, "Borrowings": bor, "Total Assets": ta}), "cashflow": _screener_block(yp, {"Operating": [1, 1, 1]})}


def _live_peer_expectations():
    """What the page must print for each live peer, from the same tables: market cap and P/E as stored, margins and returns from the latest year."""
    out = {}
    for tkr, (name, mcap, pe, sales, op, interest, dep, pbt, pat, eq, res, bor, ta) in LIVE_PEERS.items():
        nw = [eq + r for r in res]
        out[tkr] = {"name": name, "mcap": mcap, "pe": pe, "ebitda_pct": op[-1] / sales[-1] * 100, "pat_pct": pat[-1] / sales[-1] * 100}
    return out


# ---------------------------------------------------------------- Listed Coverage: built in the browser, stored nowhere ----------------------------
def _writes(be):
    return [r for r in be.log if r["path"].startswith(("/rest/v1/research_dossiers", "/storage/")) and r.get("method", "GET") != "GET"]


def test_a_dossier_whose_balance_sheet_was_not_read_says_so_instead_of_a_bare_n_m(gate, gate_site):
    fin = copy.deepcopy(SEED["financials"])
    fin["bs"] = []
    be = _backend(gate_site, [_vinir_row(financials=fin)])
    ctx, be = gate.context(VIEWPORTS[0], be)
    page = gate.page_in(ctx, be)
    _open_vinir(page, "&rt=f")
    page.wait_for_selector(".rd-kpis")
    note = page.locator(".rd-gap")
    assert note.count() == 1
    text = note.inner_text()
    assert "balance sheet" in text and "n.m." in text and "nothing here is estimated" in text and "cash flow statement" not in text
    ctx2, be2 = gate.context(VIEWPORTS[0], _backend(gate_site, [_vinir_row()]))
    page2 = gate.page_in(ctx2, be2)
    _open_vinir(page2, "&rt=f")
    page2.wait_for_selector(".rd-kpis")
    assert page2.locator(".rd-gap").count() == 0, "a dossier with all three statements shows no such note"


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_listed_company_gets_coverage_built_on_demand_and_nothing_is_stored(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    _add_live_peers(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    # search finds listed companies that have no stored dossier, and the stored VINIR dossier does not appear twice
    page.fill("#rd-q", "demo forge")
    hit = page.locator("#rd-listed .rd-row")
    for _ in range(60):                       # the search runs after a short pause; until then the watchlist list is still showing
        if hit.count() == 1:
            break
        page.wait_for_timeout(100)
    assert hit.count() == 1 and "Demo Forge Industries Ltd" in hit.first.inner_text() and "Listed Coverage" in hit.first.inner_text()
    _shoot(page, f"research-search-{viewport[0]}")
    hit.first.click()
    page.wait_for_selector("#rd-title")
    assert page.locator("#rd-title").inner_text() == "Demo Forge Industries Ltd"
    head = page.locator(".rd-head").inner_text()
    assert "Listed Coverage" in head and "DEMOFORGE" in head and "Built on demand" in head and "Nothing about this company is stored" in head
    assert page.locator(".rd-head button", has_text="Edit dossier").count() == 0 and page.locator(".rd-head button", has_text="Download model").count() == 0
    # Research side: the snapshot, the statements built from the stored tables, ownership, peers, deals, announcements and the risk checks
    ids = page.evaluate("[...document.querySelectorAll('.rd-block')].map(b => b.id)")
    assert ids[0] == "rb-glance" and ids.index("rb-income") < ids.index("rb-quarters") < ids.index("rb-balance") < ids.index("rb-cash") and "rb-peers" in ids and ids[-1] in ("rb-risks", "rb-brief"), ids
    nums = page.evaluate("[...document.querySelectorAll('.rd-block .rd-no')].map(e => Number(e.textContent))")
    assert nums == list(range(1, len(nums) + 1)), "numbered one to n"
    glance = page.locator("#rb-glance").inner_text()
    assert "NSE" in glance and "Capital Goods" in glance and "18,420.60" in glance
    q = _table(page, "Latest quarters")
    assert q is not None and q["head"][1:][-1] == "Sep 2026" and len(q["head"]) - 1 >= 6, "every stored quarter up to nine is shown"
    _close(_first(q["rows"], "Revenue from operations")[-6:], [340.5, 352, 366, 371.25, 389, 402], 0.006, "quarterly sales")
    inc = _table(page, "Income statement")
    assert inc is not None and all(y in inc["head"] for y in ("FY22", "FY23", "FY24", "FY25", "FY26")), inc["head"]
    cols = [inc["head"][1:].index(y) for y in ("FY22", "FY23", "FY24", "FY25", "FY26")]
    rev = _first(inc["rows"], "Revenue from operations")
    _close([rev[c].split(" ")[0] for c in cols], [1105, 1190, 1250, 1360, 1465], 0.006, "annual sales")
    assert page.locator("#rb-background").count() == 1 and "Demo Forge Industries Ltd is listed on NSE" in page.locator("#rb-background").inner_text()
    assert page.locator("#rb-catalysts").count() == 1, "the dated events from the announcements and deals stored for the company"
    peers_txt = page.locator("#rb-peers").inner_text()
    for n in ("Bharat Forge Ltd", "Ramkrishna Forgings Ltd", "Azad Engineering Ltd"):
        assert n in peers_txt, n
    # Financials side from the stored annual, balance and cash-flow tables
    page.click('.rd-tabs button[data-k="f"]')
    page.wait_for_selector(".rd-kpis")
    kp = {t.locator(".rd-tl").inner_text(): t.locator(".rd-tv").inner_text() for t in page.locator(".rd-kpis .rd-tile").all()}
    assert abs(_num(kp["Topline"]) - 1465) < 0.006 and abs(_num(kp["EBITDA"]) - 238) < 0.006 and abs(_num(kp["PAT"]) - 138) < 0.006
    assert abs(_num(kp["Net worth"]) - (48 + 780)) < 0.006 and abs(_num(kp["Total debt"]) - 52) < 0.006
    assert kp["ROCE"] == "n.m.", "no profit-before-tax and interest lines are stored for this company, so ROCE has no base"
    assert abs(_num(kp["ROE"]) - 138 / ((828 + (48 + 690.5)) / 2) * 100) < 0.06
    assert kp["Cash conversion cycle"] == "n.a."
    s = _table(page, "Multi-year summary")
    assert s["head"][1:6] == ["FY22", "FY23", "FY24", "FY25", "FY26"]
    _close(_first(s["rows"], "Revenue from operations"), [1105, 1190, 1250, 1360, 1465], 0.006, "annual sales")
    assert _first(s["rows"], "Revenue growth")[0] == "n.m."
    # the peer matrix: the subject at its market capitalisation beside the three same-sector listed peers
    page.click('.rd-subtabs button[data-k="pc"]')
    page.wait_for_selector(".rd-peers")
    pc = _table(page, "Peer operating and valuation benchmarking")
    assert len(pc["order"]) == 1 + 3 + 2 and pc["order"][0].startswith("Demo Forge Industries Ltd")
    subj = pc["rows"][pc["order"][0]]
    assert abs(_num(subj[0]) - 18420.6) < 0.06 and abs(_num(subj[8]) - 18420.6 / 138) < 0.06
    assert "At the current market price" in page.locator(".rd-panel").inner_text()
    assert _no_overflow(page)
    _shoot(page, f"research-listed-peers-{viewport[0]}")
    # nothing was written anywhere: no row, no file
    assert _writes(be) == [] and be.research and len(be.research) == 1 and be.model_files == {}
    assert page.problems == [] and be.foreign == []


def test_an_unknown_listed_ticker_and_an_unknown_slug_say_so_and_fall_back_to_the_list(gate, gate_site):
    be = _backend(gate_site, [_vinir_row()])
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=NOSUCHCO")
    page.wait_for_selector("#rd-msg:not([hidden])")
    assert "No listed company is stored under NOSUCHCO" in page.locator("#rd-msg").inner_text()
    assert page.locator("#rd-home").is_visible() and page.locator("#rd-feed .rd-fr").count() == 1
    page.evaluate("location.hash = '#v=research&c=no-such-company'")
    _wait(page, "document.querySelector('#rd-msg').textContent.includes('No dossier or filing is stored for')")
    assert page.problems == []


# ---------------------------------------------------------------- Bank and NBFC: no broken EBITDA, inventory or capital-employed ratios -------------
def _make_demobank_listed(be):
    yp = ["Mar 2024", "Mar 2025", "Mar 2026"]
    be.financials["DEMOBANK"]["annual"] = _screener_block(yp, {"Revenue": [8000, 8900, 9800], "Interest": [4600, 5100, 5600], "Financing Profit": [1900, 2200, 2500],
                                                                "Profit before tax": [1500, 1750, 2000], "Net Profit": [1120, 1310, 1500]})


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_bank_shows_n_a_where_ebitda_roce_debt_to_equity_and_working_capital_do_not_apply(gate, gate_site, viewport):
    be = _backend(gate_site)
    _make_demobank_listed(be)
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=DEMOBANK&rt=f")
    page.wait_for_selector(".rd-kpis")
    assert "Bank or NBFC: EBITDA, ROCE and working-capital days do not apply and show n.a." in page.locator(".rd-unit").inner_text()
    kp = {t.locator(".rd-tl").inner_text(): t.locator(".rd-tv").inner_text() for t in page.locator(".rd-kpis .rd-tile").all()}
    assert kp["EBITDA"] == "n.a." and kp["ROCE"] == "n.a." and kp["Cash conversion cycle"] == "n.a."
    assert abs(_num(kp["PAT"]) - 1500) < 0.006 and abs(_num(kp["Topline"]) - 9800) < 0.006
    assert abs(_num(kp["ROE"]) - 1500 / ((120 + 9700 + 120 + 8800) / 2) * 100) < 0.06
    s = _table(page, "Multi-year summary")
    _shoot(page, f"research-bank-summary-{viewport[0]}")
    assert all(c == "n.a." for c in _first(s["rows"], "EBITDA margin")[:3]) and all(c == "n.a." for c in _first(s["rows"], "ROCE")[:3])
    assert all(c == "n.a." for c in _first(s["rows"], "Debt to equity")[:3])
    assert "do not apply to a bank or NBFC" in page.locator(".rd-panel").inner_text()
    assert not any(k.startswith(("Debtor days", "Inventory days")) for k in (_table(page, "DuPont analysis") or {"rows": {}})["rows"])
    page.click('.rd-subtabs button[data-k="pl"]')
    pl = _table(page, "Profit and loss")
    assert not any(k.startswith("EBITDA") for k in pl["rows"]), "no EBITDA line is made up for a bank"
    page.click('.rd-subtabs button[data-k="pc"]')
    page.wait_for_selector(".rd-peers")
    pa = _table(page, "Peer operating and valuation benchmarking")
    subject = _first(pa["rows"], "Demo Small Finance Bank")
    head = pa["head"][1:]
    for col in ("Implied EV (₹ Cr)", "EBITDA %", "ROCE %", "Net D/E (x)", "EV/EBITDA (x)"):
        assert subject[head.index(col)] in ("–", "n.a.", "n.m."), (col, subject)       # none of these is defined for a bank, and none is faked
    for col in ("Market cap (₹ Cr)", "PAT %", "ROE %", "P/E (x)", "P/B (x)"):
        assert _num(subject[head.index(col)]) > 0, (col, subject)                      # what does apply is still drawn
    assert _no_overflow(page)
    _shoot(page, f"research-bank-peers-{viewport[0]}")
    assert page.problems == []


# ---------------------------------------------------------------- the admin uploader -------------------------------------------------------------
XLSX = b"PK\x03\x04" + b"invented workbook bytes " * 20


def _pack(**over) -> dict:
    p = {k: SEED[k] for k in ("slug", "name", "stage", "sector", "ticker", "source", "research", "financials", "peers", "valuation")}
    p.update(slug="demo-uploaded-co", name="Demo Uploaded Co Limited", ticker=None)
    p.update(over)
    return p


def _open_drawer(page):
    page.click("#rd-admin")
    page.wait_for_selector("#rd-drawer:not([hidden])")


def test_a_desk_admin_publishes_updates_and_downloads_a_dossier_with_its_model_and_a_member_cannot(gate, gate_site, tmp_path):
    be = _backend(gate_site, [], user=wb.ADMIN)
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _sign_in(page, user=wb.ADMIN)
    page.click('#portals a[data-v="research"]')
    page.wait_for_selector("#v-research:not([hidden])")
    page.wait_for_selector("#rd-admin:not([hidden])")
    assert "No dossier is prepared yet" in page.locator("#rd-count").inner_text()
    _open_drawer(page)
    # a broken pack is explained, not sent
    page.fill("#rd-ta", "{not json")
    page.click("#rd-check")
    assert "not valid JSON" in page.locator("#rd-dmsg").inner_text()
    page.fill("#rd-ta", json.dumps(_pack(slug="Bad Slug")))
    page.click("#rd-check")
    assert "Fix first" in page.locator("#rd-dmsg").inner_text() and "slug" in page.locator("#rd-dmsg").inner_text()
    page.click("#rd-go")
    assert _writes(be) == [], "nothing is sent while the pack is invalid"
    # a pack that holds everything earns a Complete Dossier; one that is short of it is told what is missing and the stored tier is lower
    short = _pack(slug="demo-short-co", peers=SEED["peers"][:1])
    page.fill("#rd-ta", json.dumps(short))
    page.click("#rd-check")
    ready = page.locator("#rd-dmsg").inner_text()
    assert "DRHP Dissection" in ready and "To reach a Complete Dossier" in ready and "peers" in ready
    page.fill("#rd-ta", json.dumps(_pack()))
    page.click("#rd-check")
    assert "Complete Dossier" in page.locator("#rd-dmsg").inner_text()
    # a file that is not a workbook is refused before anything is uploaded
    page.set_input_files("#rd-xl", files=[{"name": "model.xlsx", "mimeType": "application/octet-stream", "buffer": b"not a zip"}])
    page.click("#rd-go")
    _wait(page, "document.querySelector('#rd-dmsg').textContent.includes('not an Excel workbook')")
    assert _writes(be) == []
    page.set_input_files("#rd-xl", files=[{"name": "model.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "buffer": XLSX}])
    page.click("#rd-go")
    page.wait_for_selector("#rd-title")
    assert page.locator("#rd-title").inner_text() == "Demo Uploaded Co Limited" and "Complete Dossier" in page.locator(".rd-head").inner_text()
    assert len(be.research) == 1 and be.research[0]["slug"] == "demo-uploaded-co" and be.research[0]["dossier_tier"] == "COMPLETE_DOSSIER"
    assert be.research[0]["model_path"] == "demo-uploaded-co.xlsx" and be.model_files["demo-uploaded-co.xlsx"] == XLSX
    # the model file comes back through an authenticated download, byte for byte
    with page.expect_download() as dl:
        page.click("text=Download model (.xlsx)")
    path = tmp_path / "got.xlsx"
    dl.value.save_as(path)
    assert path.read_bytes() == XLSX and dl.value.suggested_filename == "demo-uploaded-co.xlsx"
    # editing and publishing again updates the same row (no second row, the slug is never rewritten)
    page.click("text=Edit dossier")
    page.wait_for_selector("#rd-drawer:not([hidden])")
    edited = json.loads(page.input_value("#rd-ta"))
    edited["name"] = "Demo Uploaded Co Renamed Limited"
    page.fill("#rd-ta", json.dumps(edited))
    page.click("#rd-go")
    _wait(page, "document.querySelector('#rd-title') && document.querySelector('#rd-title').textContent.includes('Renamed')")
    assert len(be.research) == 1 and be.research[0]["name"] == "Demo Uploaded Co Renamed Limited" and be.research[0]["model_path"] == "demo-uploaded-co.xlsx"
    patches = [r for r in be.log if r["path"].startswith("/rest/v1/research_dossiers") and r.get("method") == "PATCH"]
    assert patches and all("slug" not in (r.get("body") or {}) for r in patches)
    assert page.problems == [] and be.foreign == []


def test_a_member_is_never_offered_the_uploader_or_the_edit_button(gate, gate_site):
    be = _backend(gate_site, [_vinir_row()])
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=vinir-engineering-limited")
    page.wait_for_selector("#rd-title")
    assert page.locator("#rd-admin").is_hidden() and page.locator(".rd-head button", has_text="Edit dossier").count() == 0
    assert _writes(be) == []


# ---------------------------------------------------------------- when the table is missing or the database is unreachable -------------------------
def test_a_missing_dossier_table_is_explained_to_the_admin_and_the_rest_of_the_site_keeps_working(gate, gate_site):
    be = _backend(gate_site)
    be.fail["research_dossiers"] = 404
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-msg:not([hidden])")
    assert "sql/research_desk.sql" in page.locator("#rd-msg").inner_text()
    assert page.locator("#rd-find").is_visible(), "listed companies can still be searched"
    page.click('.seg-tabs [data-v="filings"]')
    page.wait_for_selector("#v-filings:not([hidden])")
    page.wait_for_selector("#tbl tbody tr")
    assert "Fresh Engineering Limited" in page.locator("#tbl").inner_text()


def test_a_failed_read_says_so_in_plain_words(gate, gate_site):
    be = _backend(gate_site)
    be.fail["research_dossiers"] = 500
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-msg:not([hidden])")
    assert "could not be read" in page.locator("#rd-msg").inner_text()


# ---------------------------------------------------------------- 'Research' links on Filings and the IPO Desk -----------------------------------------
def test_filings_and_ipo_desk_rows_link_to_a_dossier_only_for_a_company_that_has_one(gate, gate_site):
    be = _backend(gate_site, [_vinir_row(slug="fresh-engineering-limited", name="Fresh Engineering Limited", id=2, ticker=None), _vinir_row(slug="alpha-open-ltd", name="Alpha Open Ltd", id=3, ticker=None)])
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _sign_in(page)
    page.click('#portals a[data-v="filings"]')
    page.wait_for_selector("#tbl tbody tr")
    page.wait_for_selector("#tbl a.rd-go")
    links = page.locator("#tbl a.rd-go")
    assert links.count() == 1 and links.first.get_attribute("href") == "#v=research&c=fresh-engineering-limited" and "Research" in links.first.inner_text()
    row = page.locator("#tbl tbody tr", has=page.locator("a.rd-go"))
    assert "Fresh Engineering Limited" in row.inner_text()
    other = page.locator("#tbl tbody tr", has_text="Fresh Pharma SME Limited")
    assert other.locator("a.rd-go").count() == 0
    # the IPO Desk
    page.click('.seg-tabs [data-v="desk"]')
    page.wait_for_selector("#v-desk:not([hidden])")
    _wait(page, "document.querySelectorAll('#v-desk a.rd-go').length >= 1")
    assert page.locator("#v-desk a.rd-go").first.get_attribute("href") == "#v=research&c=alpha-open-ltd"
    # clicking opens that company's dossier in the Research Desk, and Back returns to the IPO Desk
    page.locator("#v-desk a.rd-go").first.click()
    page.wait_for_selector("#v-research:not([hidden]) #rd-title")
    assert page.locator("#rd-title").inner_text() == "Alpha Open Ltd"
    page.go_back()
    page.wait_for_selector("#v-desk:not([hidden])")
    assert page.problems == []


# ------------------------------------------------ a revised filing, and a filing the reader could not finish ---------------------------------------
def _revised_row():
    src = dict(SEED["source"], auto=True, pipeline=3, card={"blocks": 18, "peers": 3, "stmts": 3, "p": ["FY24", "FY25", "FY26"], "rev": [200.0, 240.0, 300.0], "pat": [10.0, 14.0, 20.0], "ebitda": [30.0, 40.0, 55.0], "issue": 184.0},
               versions=[{"stage": "DRHP", "date": "2026-10-02", "sha": "aaaaaaaaaaaa", "bytes": 1000, "scanned": "2026-10-05", "periods": ["FY24", "FY25"], "blocks": 14},
                         {"stage": "RHP", "date": "2026-12-01", "sha": "bbbbbbbbbbbb", "bytes": 1200, "scanned": "2026-12-03", "periods": ["FY24", "FY25", "FY26"], "blocks": 18}],
               changes={"added_periods": ["FY26"], "dropped_periods": [], "items": [{"line": "Revenue from operations", "period": "FY25", "old": 236.4, "new": 240.0}], "since": "2026-10-02", "stage": "RHP"})
    return _vinir_row(source=src)


def _stub_row():
    return {"id": 2, "slug": "stub-co-limited", "name": "Stub Co Limited", "stage": "DRHP", "dossier_tier": "DRHP_DISSECTION", "sector": None, "ticker": None, "model_path": None,
            "updated_at": "2026-12-09T10:00:00+00:00", "created_at": "2026-12-09T10:00:00+00:00", "research": {}, "financials": {}, "peers": [], "valuation": {},
            "source": {"auto": True, "doc": "https://www.sebi.gov.in/x.pdf", "label": "DRHP found, not yet scanned", "pipeline": 0, "attempts": {"n": 3, "last": "2026-12-09", "why": "download", "url": "https://www.sebi.gov.in/x.pdf", "code": "HTTP 404"}}}


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_revised_filing_shows_its_document_history_and_what_moved(gate, gate_site, viewport):
    be = _backend(gate_site, [_revised_row()])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    hist = page.locator(".rd-hist")
    assert hist.count() == 1
    text = hist.inner_text()
    assert "DRHP" in text and "RHP" in text and "Filed" in text and "read" in text
    assert "Revenue from operations FY25" in text and "236.40" in text and "240.00" in text and "Periods added: FY26" in text
    assert not re.search(r"\b(buy|sell|subscribe|avoid|target)\b", text, re.I)
    assert page.locator(".rd-hist-line li").count() == 2 and page.locator(".rd-hist-line li.is-now").count() == 1
    assert _no_overflow(page)
    _shoot(page, f"research-history-{viewport[0]}")


def test_a_filing_the_reader_could_not_finish_says_what_happened_and_never_claims_a_dossier(gate, gate_site):
    be = _backend(gate_site, [_vinir_row(), _stub_row()])
    ctx, be = gate.context(VIEWPORTS[0], be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=stub-co-limited")
    page.wait_for_selector("#rd-title")
    body = page.locator("#v-research").inner_text()
    assert "Stub Co Limited" in body and "Could not be read yet" in body and "3 times" in body and "404" in body
    assert "No research sections are stored" not in body and page.locator(".rd-tabs").count() == 0
    assert _no_overflow(page)
    # it is not counted among the dossiers on the home list
    page.evaluate("location.hash = '#v=research'")
    page.wait_for_selector("#rd-feed .rd-fr")
    assert page.locator("#rd-feed .rd-fr").count() == 1


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_long_facilities_table_with_many_measures_shows_every_row_and_never_overflows_the_page(gate, gate_site, viewport):
    row = copy.deepcopy(_vinir_row())
    cols = ["Facility", "Location and address", "Owned or leased", "Land or built-up area", "Dimensions or length", "Installed capacity", "Processes or use", "Utilisation", "Machines"]
    rows = [[f"Unit {i}", f"Plot {i}, MIDC, Pune, Maharashtra", "Owned", f"{9000 + i} sq. m", "120 metres", "12,000 MT per annum", "Forging, machining and heat treatment", "62.5%", "14"] for i in range(1, 25)]
    for b in row["research"]["blocks"]:
        if b["id"] == "facilities":
            b.update(cols=cols, rows=rows)
    be = _backend(gate_site, [row])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_vinir(page)
    block = page.locator("#rb-facilities")
    block.scroll_into_view_if_needed()
    assert block.locator("tbody tr").count() == 24 and block.locator("thead th").count() == 9
    assert "Plot 24" in block.inner_text() and "120 metres" in block.inner_text()
    assert _no_overflow(page)
    _shoot(page, f"research-facilities-{viewport[0]}")


def _scanned_row():
    """A dossier exactly as the automatic reader writes it: the scanner run over the fixture offer document with the stand-in model."""
    import _research_fixture as fx
    from radar import research_scan as sc, research_worker as w
    pdf = fx.make_pdf(fx.PAGES)
    doc = sc.outline(w.page_texts(pdf), "DRHP", pdf)
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", fx.model([]))
        cand = w.Candidate("test-co-limited", "Test Co Limited", "DRHP", "https://nsearchives.nseindia.com/t.pdf", "2026-11-01", "Engineering")
        out = sc.scan(cand, doc, w.PdfNet(sleep=lambda s: None), "k", "m", verify=lambda peers: w.verify_tickers(fx.FakeStore(), peers))
    finally:
        mp.undo()
    p = out.pack
    row = {k: p[k] for k in ("slug", "name", "stage", "sector", "ticker", "research", "financials", "peers", "valuation", "source")}
    row.update(dossier_tier="DRHP_DISSECTION", id=7, model_path=None, updated_at="2026-12-10T10:00:00+00:00", created_at="2026-12-10T10:00:00+00:00")
    return row


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_an_automatic_dossier_follows_the_analyst_skeleton_with_a_read_through_under_each_block(gate, gate_site, viewport):
    row = _scanned_row()
    assert len(row["research"]["blocks"]) == 40
    be = _backend(gate_site, [row])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=test-co-limited")
    page.wait_for_selector("#rd-title")
    ids = page.evaluate("[...document.querySelectorAll('.rd-block')].map(e => e.id.replace('rb-', ''))")
    assert ids[:4] == ["company", "business", "journey", "how_money"] and ids[-3:] == ["questions", "summary", "glossary"] and "risks" in ids and "governance" in ids and "management" in ids
    company = page.locator("#rb-company")
    said = company.inner_text()
    assert "The question: What is this company, in one breath" in said
    assert "does not sell finished vehicles" in said, said
    read = company.locator(".rd-read")
    assert read.count() == 1 and "Why it is this way" in read.inner_text() and "What would settle it" in read.inner_text()
    assert "buy" not in page.locator("#v-research").inner_text().lower().split() and _no_overflow(page)
    company.scroll_into_view_if_needed()
    _shoot(page, f"research-skeleton-company-{viewport[0]}")
    page.locator("#rb-risks").scroll_into_view_if_needed()
    _shoot(page, f"research-skeleton-risks-{viewport[0]}")
    page.locator("#rb-summary").scroll_into_view_if_needed()
    _shoot(page, f"research-skeleton-summary-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_company_background_and_the_catalysts_band_sit_above_the_numbered_sections(gate, gate_site, viewport):
    row = _scanned_row()
    cat = next(b for b in row["research"]["blocks"] if b["id"] == "catalysts")
    assert "no" not in cat and len(cat["pos"]) == 3 and len(cat["neg"]) == 3
    be = _backend(gate_site, [row])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=test-co-limited")
    page.wait_for_selector("#rb-catalysts")
    band = page.locator("#rb-catalysts")
    pos, neg = band.locator(".rv-cat-pos"), band.locator(".rv-cat-neg")
    assert "Positive catalysts" in pos.inner_text() and "Negative catalysts" in neg.inner_text()
    assert pos.locator(".rv-cat-item").count() == 3 and neg.locator(".rv-cat-item").count() == 3
    first = pos.locator(".rv-cat-item").first
    assert first.locator(".rv-cat-when").inner_text() == "Q2 FY27" and first.locator(".rv-cat-size").inner_text().strip() == "₹60.00 Cr"
    assert "Source: Objects of the offer" in first.inner_text()
    assert neg.locator(".rv-cat-item").nth(0).locator(".rv-cat-size").count() == 0, "an event with no amount in the document shows no size"
    assert band.locator(".rv-cat-head p").inner_text().startswith("Events the offer document states")
    # the band carries the brand colours: deep green with cream text on the left, cream with a green outline on the right; no red and no gradient
    css = page.evaluate("""() => { const g = s => getComputedStyle(document.querySelector(s)); const p = g('#rb-catalysts .rv-cat-pos'), n = g('#rb-catalysts .rv-cat-neg');
        return { pb: p.backgroundColor, pc: p.color, nb: n.backgroundColor, nc: n.color, nbc: n.borderTopColor, pi: p.backgroundImage, ni: n.backgroundImage }; }""")
    assert css["pb"] == "rgb(6, 54, 49)" and css["pc"] == "rgb(244, 238, 230)" and css["nb"] == "rgb(244, 238, 230)" and css["nc"] == "rgb(6, 54, 49)" and css["nbc"] == "rgb(6, 54, 49)"
    assert css["pi"] == "none" and css["ni"] == "none"
    # the card about the company and the band come before the first numbered section, and the band is not drawn a second time
    ys = page.evaluate("['rb-background', 'rb-catalysts', 'rb-company'].map(i => document.getElementById(i).getBoundingClientRect().top + scrollY)")
    assert ys[0] < ys[1] < ys[2] and page.locator("[id='rb-catalysts']").count() == 1
    bg = page.locator("#rb-background").inner_text()
    assert "Company background" in bg and "Began" in bg and "Promoters" in bg
    nums = page.evaluate("[...document.querySelectorAll('.rd-block .rd-no')].map(e => Number(e.textContent))")
    assert nums == list(range(1, len(nums) + 1)), "the numbered sections run one to n with no gap where the band was"
    assert page.locator(".rd-index a").first.inner_text() == "Company background" and page.locator(".rd-index a").nth(1).inner_text() == "Catalysts"
    # the page behind the cards is cream with the faint wordmark, printed from the page's own asset (no gradient)
    bgimg = page.evaluate("getComputedStyle(document.querySelector('#v-research')).backgroundImage")
    assert "nuvont-watermark.png" in bgimg and "gradient" not in bgimg
    assert page.evaluate("getComputedStyle(document.querySelector('#v-research')).backgroundColor") == "rgb(244, 238, 230)"
    assert _no_overflow(page)
    band.scroll_into_view_if_needed()
    _shoot(page, f"research-catalysts-{viewport[0]}")


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_dossier_without_the_catalysts_read_gets_the_band_from_what_is_already_stored(gate, gate_site, viewport):
    row = _scanned_row()
    row["research"]["blocks"] = [b for b in row["research"]["blocks"] if b["id"] != "catalysts"]
    row["source"]["late"] = ["glossary", "deep_a", "deep_b", "deep_c"]
    be = _backend(gate_site, [row])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&c=test-co-limited")
    page.wait_for_selector("#rb-catalysts")
    band = page.locator("#rb-catalysts")
    assert band.locator(".rv-cat-head p").inner_text().startswith("Drawn from the objects of the offer")
    assert band.locator(".rv-cat-pos .rv-cat-item").count() >= 1 and band.locator(".rv-cat-neg .rv-cat-item").count() >= 1
    assert "Source: Risk register" in band.locator(".rv-cat-neg").inner_text() and "Not dated" in band.inner_text() or "Open" in band.inner_text()
    assert "dated catalysts" in page.locator(".rd-deepnote").inner_text()
    assert _no_overflow(page)
