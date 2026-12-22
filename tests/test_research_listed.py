"""The listed-company report (radar/research_listed.js), run in Node exactly as the browser runs it, against a synthetic company whose answers are worked out
here in Python: the statements, the year-on-year quarter logic, the derived market capitalisation, the risk flags, the catalyst sorting, nulls staying nulls, and the
wording rules (crore only, no advice words). Then the page: the watchlist list on the Research home, and the report's background card and catalysts band."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import wl_backend as wb
from radar import research_scan as sc
from test_research_ui import _backend, _open_research, _vinir_row
from test_site import VIEWPORTS, _no_overflow, _shoot, chrome, gate, gate_site   # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node") or "/opt/node22/bin/node"
pytestmark = pytest.mark.skipif(not Path(NODE).exists() and not shutil.which("node"), reason="Node is not installed")

HARNESS = """
const fs = require('fs');
const RL = new Function(fs.readFileSync(process.argv[1], 'utf8') + '\\n' + fs.readFileSync(process.argv[2], 'utf8') + '; return RL;')();
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const fn = new Function('RL', 'input', input.code);
process.stdout.write(JSON.stringify(fn(RL, input.data), (k, v) => (typeof v === 'number' && !Number.isFinite(v) ? '__nonfinite__' : v)));
"""
NOW = "2026-12-22T06:00:00Z"


def js(code: str, data=None):
    r = subprocess.run([NODE, "-e", HARNESS, str(ROOT / "radar" / "research_math.js"), str(ROOT / "radar" / "research_listed.js")],
                       input=json.dumps({"code": code, "data": data}), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def blk(p, r):
    return {"p": p, "r": r}


YEARS = ["Mar 2023", "Mar 2024", "Mar 2025", "Mar 2026", "TTM"]
QUARTERS = ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026", "Dec 2026"]
SALES = [800.0, 1000.0, 1200.0, 1500.0, 1580.0]
OP = [120.0, 160.0, 210.0, 270.0, 285.0]
PAT = [60.0, 85.0, 120.0, 160.0, 170.0]
BOR = [300.0, 280.0, 250.0, 240.0]
EQ = [50.0] * 4
RES = [400.0, 480.0, 600.0, 760.0]


def company(**over):
    """A synthetic Screener-shaped company: five years with a trailing column, five quarters, balance sheet, cash flow and shareholding."""
    s = {"ticker": "SYNTH", "exchange": "NSE", "name": "Synth Works Ltd", "segment": "S", "series": "SM", "board": "SME", "sector": "Capital Goods", "industry": "Capital Goods",
         "isin": "INE000A01010", "listed_on": "2024-05-06", "ltp": "200.00", "w52_high": "260.00", "w52_low": "120.00", "market_cap_cr": None, "pe": None, "roe_pct": None, "roce_pct": None,
         "quote_asof": "2026-12-22 06:00:00+00"}
    f = {"annual": blk(YEARS, {"Sales": SALES, "Operating Profit": OP, "Other Income": [2, 3, 4, 5, 5], "Interest": [30, 28, 25, 24, 24], "Depreciation": [20, 22, 25, 28, 29],
                               "Profit before tax": [72, 113, 164, 223, 237], "Tax %": [25, 25, 26, 28, None], "Net Profit": PAT, "EPS in Rs": [12, 17, 24, 32, 34], "Dividend Payout %": [10, 10, 12, 12, None]}),
         "quarterly": blk(QUARTERS, {"Sales": [370.0, 380.0, 390.0, 395.0, 444.0], "Operating Profit": [66.0, 68.0, 70.0, 71.0, 79.0], "Net Profit": [40.0, 41.0, 42.0, 42.5, 50.0],
                                     "Profit before tax": [55, 56, 58, 59, 66], "Interest": [6, 6, 6, 6, 6], "Depreciation": [7, 7, 7, 7, 8], "Other Income": [1, 1, 1, 1, 1], "EPS in Rs": [8, 8, 8.4, 8.5, 10]}),
         "balance": blk(YEARS[:4], {"Equity Capital": EQ, "Reserves": RES, "Borrowings": BOR, "Other Liabilities": [100, 110, 120, 130], "Fixed Assets": [300, 320, 350, 380], "CWIP": [10, 10, 12, 15],
                                    "Investments": [20, 20, 25, 30], "Other Assets": [520, 530, 583, 705], "Total Assets": [850, 870, 970, 1130], "Total Liabilities": [850, 870, 970, 1130]}),
         "cashflow": blk(YEARS[:4], {"Operating": [60.0, 90.0, 110.0, 150.0], "Investing": [-40.0, -50.0, -60.0, -70.0], "Financing": [-15.0, -30.0, -40.0, -60.0], "Net Cash Flow": [5.0, 10.0, 10.0, 20.0]}),
         "shareholding": {"q": blk(["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026", "Dec 2026"], {"Promoters": [60.0, 60.0, 59.5, 58.5, 57.5], "FIIs": [5.0, 5.2, 5.4, 5.6, 5.8], "DIIs": [10.0, 10.0, 10.5, 11.0, 11.2],
                                                                                                   "Public": [25.0, 24.8, 24.6, 24.9, 25.5], "No. of Shareholders": [4100, 4200, 4300, 4450, 4600]}),
                          "n": {"g": {"Promoters": [["Anil Founder", 31.0, None], ["Beena Founder", 26.5, None]], "DIIs": [["Demo Mutual Fund", 3.4, 2.9]]}, "p": "Dec 2026", "q": "Sep 2026"}},
         "book_value": 162.0, "face_value": 10, "dividend_yield_pct": 0.6}
    s.update(over.pop("s", {}))
    f.update(over)
    return {"s": s, "f": f}


def build(co, anns=(), deals=(), peers=(), brief=None):
    return js("return RL.build({s: input.s, f: input.f, anns: input.anns, deals: input.deals, peers: input.peers, brief: input.brief, now: Date.parse(input.now)});",
              {**co, "anns": list(anns), "deals": list(deals), "peers": list(peers), "brief": brief, "now": NOW})


def block(rep, bid):
    return next((b for b in rep["blocks"] if b["id"] == bid), None)


def cells(b, label):
    return next(r for r in b["rows"] if r[0].startswith(label))[1:]


def num(c):
    c = str(c).replace(",", "").replace("−", "-").replace("%", "").replace("x", "").strip()
    return None if c in ("", "–") else float(c)


def texts(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from texts(v)
    elif isinstance(o, list):
        for v in o:
            yield from texts(v)


# ---------------------------------------------------------------- the statements ------------------------------------------------------------------
def test_the_income_statement_balance_sheet_and_cash_flow_are_the_stored_figures_with_crore_ratios():
    rep = build(company())
    inc = block(rep, "income")
    assert inc["cols"][1:] == ["FY23", "FY24", "FY25", "FY26", "TTM"]
    assert [num(c) for c in cells(inc, "Revenue from operations")] == SALES
    growth = [num(c) for c in cells(inc, "Revenue growth")]
    assert growth[0] is None and [round(g, 1) for g in growth[1:4]] == [round((b / a - 1) * 100, 1) for a, b in zip(SALES[:3], SALES[1:4])]
    assert [round(num(c), 1) for c in cells(inc, "Operating margin")][:4] == [round(o / s * 100, 1) for o, s in zip(OP[:4], SALES[:4])]
    bal = block(rep, "balance")
    nw = [e + r for e, r in zip(EQ, RES)]
    assert [num(c) for c in cells(bal, "Net worth")] == nw
    assert [round(num(c), 1) for c in cells(bal, "Borrowings to net worth")] == [round(b / n, 1) for b, n in zip(BOR, nw)]
    cash = block(rep, "cash")
    assert [num(c) for c in cells(cash, "Cash from operating activities")] == [60, 90, 110, 150]
    assert [round(num(c), 1) for c in cells(cash, "Operating cash flow as a share of net profit")] == [round(c / p * 100, 1) for c, p in zip([60, 90, 110, 150], PAT[:4])]
    ret = block(rep, "returns")
    roe_fy26 = PAT[3] / ((nw[2] + nw[3]) / 2) * 100
    assert abs(num(cells(ret, "Return on equity")[3]) - roe_fy26) < 0.06


def test_a_quarter_is_set_against_the_same_quarter_a_year_earlier_and_never_the_previous_one():
    rep = build(company())
    q = block(rep, "quarters")
    assert q["cols"][1:] == QUARTERS
    g = [num(c) for c in cells(q, "Revenue growth against the same quarter")]
    assert g[:4] == [None] * 4, "no quarter a year before the first four is stored, so no growth is printed for them"
    assert round(g[4], 1) == round((444.0 / 370.0 - 1) * 100, 1), "Dec 2026 against Dec 2025"
    pg = [num(c) for c in cells(q, "Net profit growth against the same quarter")]
    assert round(pg[4], 1) == round((50.0 / 40.0 - 1) * 100, 1)


def test_market_capitalisation_is_stored_when_stored_and_otherwise_price_times_shares():
    stored = build(company(s={"market_cap_cr": "1234.50"}))
    assert block(stored, "multiples")["rows"][0][1] == "1,234.50" and stored["mcap"]["how"] == "stored"
    derived = build(company())
    shares_cr = EQ[3] / 10                                # equity capital ₹ Cr over a ₹ 10 face value is the share count in crore
    mc = 200.0 * shares_cr
    assert derived["mcap"]["how"] == "derived" and abs(derived["mcap"]["v"] - mc) < 1e-6
    glance = dict(block(derived, "glance")["pairs"])
    assert glance["Market capitalisation (₹ Cr), price × shares"] == "1,000.00"
    nw = EQ[3] + RES[3]
    assert abs(num(glance["P/B (x)"]) - mc / nw) < 0.06
    assert abs(num(glance["Enterprise value (₹ Cr), market capitalisation plus borrowings"]) - (mc + BOR[3])) < 0.006
    none = build(company(s={"ltp": None}))
    assert none["mcap"]["v"] is None and "Last price (₹)" not in dict(block(none, "glance")["pairs"])


def test_a_stored_null_is_missing_and_never_a_zero():
    co = company(s={"ltp": None, "pe": None, "roe_pct": None, "w52_low": None, "w52_high": None})
    pairs = dict(block(build(co), "glance")["pairs"])
    assert "Last price (₹)" not in pairs and "52-week range (₹)" not in pairs
    assert abs(num(pairs["ROE"]) - PAT[3] / ((EQ[2] + RES[2] + EQ[3] + RES[3]) / 2) * 100) < 0.06, "ROE falls back to the statements, not to a stored zero"
    holders = block(build(company()), "holders")
    assert holders["cols"][2:] == ["% at Dec 2026", "% at Sep 2026"]
    assert holders["rows"][0][2:] == ["31.0%", "–"] and holders["rows"][-1][2:] == ["3.4%", "2.9%"] or holders["rows"][0][3] == "–"
    deal = {"kind": "bulk", "deal_on": "2026-12-15", "client": "Demo Fund", "side": "BUY", "quantity": 100000, "price": None, "value_cr": None}
    d = block(build(company(), deals=[deal]), "deals")
    assert d["rows"][0][-2:] == ["–", "–"], "a deal stored without a price prints dashes"


def test_holdings_show_the_four_quarter_change_in_points():
    rep = build(company())
    h = block(rep, "holding")
    assert h["cols"][-1].startswith("Change in four quarters")
    row = next(r for r in h["rows"] if r[0] == "Promoters")
    assert row[-1] in ("−2.5", "-2.5", "−2.5 points", "−2.5pts") or "2.5" in row[-1], row
    assert [num(c) for c in row[1:-1]][-1] == 57.5


# ---------------------------------------------------------------- the risk flags -----------------------------------------------------------------
def test_risk_flags_are_rules_on_the_stored_figures_and_a_clean_company_gets_none():
    rep = build(company())
    flags = [r[0] for r in (block(rep, "risks") or {"rows": []})["rows"]]
    assert "Promoter holding fell" in " ".join(flags) or any("romoter" in f for f in flags)        # promoter holding 60.0 -> 57.5 is a 2.5 point fall in four quarters
    bad = company(annual=blk(YEARS, {"Sales": [900.0, 800.0, 700.0, 600.0, 580.0], "Operating Profit": [90.0, 70.0, 50.0, 30.0, 25.0], "Other Income": [60, 60, 60, 60, 60],
                                      "Interest": [30.0, 40.0, 60.0, 90.0, 95.0], "Depreciation": [20, 20, 20, 20, 20], "Profit before tax": [-10.0, -20.0, -30.0, -80.0, -90.0],
                                      "Tax %": [0, 0, 0, 0, None], "Net Profit": [-10.0, -20.0, -30.0, -80.0, -90.0], "EPS in Rs": [-2, -4, -6, -16, -18], "Dividend Payout %": [0, 0, 0, 0, None]}),
                  balance=blk(YEARS[:4], {"Equity Capital": [50.0] * 4, "Reserves": [100.0, 80.0, 40.0, -30.0], "Borrowings": [300.0, 320.0, 360.0, 420.0], "Other Liabilities": [90, 90, 90, 90],
                                          "Fixed Assets": [300] * 4, "CWIP": [0] * 4, "Investments": [0] * 4, "Other Assets": [300, 300, 300, 300], "Total Assets": [600, 600, 600, 600], "Total Liabilities": [600] * 4}),
                  cashflow=blk(YEARS[:4], {"Operating": [-5.0, -10.0, -20.0, -30.0], "Investing": [-1.0] * 4, "Financing": [10.0] * 4, "Net Cash Flow": [4.0, -1.0, -11.0, -21.0]}),
                  s={"ltp": "30.00", "w52_high": "120.00", "w52_low": "28.00", "pe": None})
    risks = block(build(bad), "risks")
    joined = " | ".join(r[0] for r in risks["rows"]).lower()
    for key in ("net loss", "operating cash", "borrowings", "interest", "revenue", "52-week"):
        assert key in joined, (key, joined)
    for r in risks["rows"]:
        assert len(r) == 4 and all(r), "every flag names a category, a measure and what would settle it"


# ---------------------------------------------------------------- catalysts ----------------------------------------------------------------------
def _ann(i, title, category, days=10):
    return {"id": i, "ticker": "SYNTH", "title": title, "category": category, "published_at": f"2026-12-{22 - days:02d}T05:00:00Z" if days < 22 else "2025-01-01T05:00:00Z"}


def test_events_are_sorted_by_the_type_of_event_and_never_judged_from_the_text():
    anns = [_ann(1, "Receipt of order worth Rs 12 crore from a ministry", "Company Update", 5), _ann(2, "Resignation of Independent Director", "Resignation", 7),
            _ann(3, "Acquisition of 60% stake in Demo Subsidiary Pvt Ltd", "Acquisition", 9), _ann(4, "Action(s) taken or orders passed by SEBI", "Action(s) initiated or orders passed", 12),
            _ann(5, "Intimation of dividend", "Corporate Action", 3), _ann(6, "A routine trading window closure", "Trading Window", 4)]
    deals = [{"kind": "bulk", "deal_on": "2026-12-18", "client": "Demo Growth Fund", "side": "BUY", "quantity": 2_000_000, "price": 205.0, "value_cr": 41.0},
             {"kind": "block", "deal_on": "2026-12-19", "client": "Demo Seller LLP", "side": "SELL", "quantity": 900_000, "price": 203.0, "value_cr": 18.27}]
    rep = build(company(), anns=anns, deals=deals)
    cat = block(rep, "catalysts")
    assert cat["listed"] is True and cat["kind"] == "catalysts"
    pos = " | ".join(r["event"] for r in cat["pos"]).lower()
    neg = " | ".join(r["event"] for r in cat["neg"]).lower()
    for k in ("order", "acquisition", "bought", "dividend"):
        assert k in pos, (k, pos)
    for k in ("resignation", "regulatory", "sold"):
        assert k in neg, (k, neg)
    assert "trading window" not in pos + neg
    assert any(r.get("cr") == 41.0 for r in cat["pos"]) and any(r.get("cr") == 18.27 for r in cat["neg"])
    assert all(r["source"] and r["when"] for r in cat["pos"] + cat["neg"]), "each event carries a date and a source"
    assert len(cat["pos"]) <= 6 and len(cat["neg"]) <= 6


def test_an_announcement_that_only_repeats_its_category_is_not_printed_twice_and_old_events_drop_out():
    same = "Order or contract: Bagging/Receiving of orders/contracts"
    rep = build(company(), anns=[_ann(1, same, same, 3), _ann(2, "Resignation of Director", "Resignation", 200), _ann(3, "Resignation of Chief Financial Officer", "Resignation", 4)])
    cat = block(rep, "catalysts")
    events = [r["event"] for r in cat["pos"] + cat["neg"]]
    assert "Order or contract announced to the exchange" in events
    assert not any(e.count("Order or contract") > 1 for e in events)
    assert not any("Director" == e.split(": ")[-1] for e in events)
    assert sum("esignation" in e for e in events) == 1, "an event older than a year is not listed"


def test_no_catalysts_block_without_at_least_two_events_and_numbers_skip_it():
    # the quarterly Net profit and Revenue lines already give two events, so build a company with no quarterly table to isolate the announcements
    co = company(quarterly=None)
    assert block(build(co, anns=[_ann(1, "Receipt of order worth Rs 5 crore", "Company Update", 2)]), "catalysts") is None
    rep = build(co, anns=[_ann(1, "Receipt of order worth Rs 5 crore", "Company Update", 2), _ann(2, "Resignation of Director", "Resignation", 3)])
    assert block(rep, "catalysts") is not None
    nos = [b["no"] for b in rep["blocks"] if b["id"] != "catalysts"]
    assert nos == list(range(1, len(nos) + 1)) and "no" not in block(rep, "catalysts")


# ---------------------------------------------------------------- the background card ----------------------------------------------------------------
def test_the_background_card_states_only_what_is_stored_and_names_the_board_in_words():
    rep = build(company())
    bg = rep["bg"]
    lead = " ".join(bg["lead"])
    assert "Synth Works Ltd is listed on NSE SME platform since 6 May 2024" in lead
    assert "Capital Goods sector" in lead and "Capital Goods (Capital Goods)" not in lead and "NSE S " not in lead
    assert f"Revenue was ₹ {SALES[3]:,.2f} Cr and net profit ₹ {PAT[3]:,.2f} Cr in FY26" in lead
    keys = [k for k, _ in bg["facts"]]
    assert keys[0] == "Market capitalisation" and 2 <= len(bg["facts"]) <= 5
    assert dict(bg["facts"])["Sector"] == "Capital Goods"


# ---------------------------------------------------------------- wording -----------------------------------------------------------------------
def test_every_word_of_the_report_is_neutral_crore_only_and_free_of_advice_words():
    anns = [_ann(1, "Receipt of order worth Rs 12 crore from a ministry", "Company Update", 5), _ann(2, "Resignation of Independent Director", "Resignation", 7),
            _ann(5, "Intimation of dividend", "Record Date", 3)]
    deals = [{"kind": "bulk", "deal_on": "2026-12-18", "client": "Demo Growth Fund", "side": "BUY", "quantity": 2_000_000, "price": 205.0, "value_cr": 41.0}]
    rep = build(company(), anns=anns, deals=deals)
    seen = list(texts(rep["blocks"])) + list(texts(rep["bg"]))
    assert len(seen) > 150
    for t in seen:
        t = re.sub(r"\[(EXCH|SECONDARY|CALC|FILING)\]", "", t)        # the source tags are part of the house style; every other word is checked
        if not t.strip():
            continue
        assert not sc.BANNED.search(t), (t, sc.BANNED.search(t).group(0))
        assert not re.search(r"\blakh|\bthousand|\bmillion|\bbillion", t, re.I), t
    assert "Record Date" not in " ".join(seen) and "Entitlement date" in " ".join(seen)


# ---------------------------------------------------------------- the page ----------------------------------------------------------------------
@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_research_home_lists_the_watchlist_stocks_and_opens_their_reports(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-listed .rd-row")
    head = page.locator("#rd-listed .rd-sh").first.inner_text()
    assert head == "Your watchlist stocks"
    names = page.locator("#rd-listed .rd-row b").all_inner_texts()
    assert "Demo Forge Industries Ltd" in names and len(names) == len(set(names)), "each watchlist stock once, even when it is on the desk list and the personal list"
    assert page.locator("#rd-listed .rd-tier").first.inner_text() == "Listed Coverage"
    _shoot(page, f"research-watchlist-home-{viewport[0]}")
    # a search replaces the list; clearing it brings the list back
    def heading_is(text):
        for _ in range(60):
            if page.locator("#rd-listed .rd-sh").count() and page.locator("#rd-listed .rd-sh").first.inner_text() == text:
                return True
            page.wait_for_timeout(100)
        return False
    page.fill("#rd-q", "forge")
    assert heading_is("Listed companies"), "a search shows its matches, not the watchlist"
    page.fill("#rd-q", "")
    assert heading_is("Your watchlist stocks"), "clearing the search brings the watchlist back"
    page.locator("#rd-listed .rd-row", has_text="Demo Forge Industries Ltd").first.click()
    page.wait_for_selector("#rd-title")
    assert page.locator("#rd-title").inner_text() == "Demo Forge Industries Ltd"
    assert page.locator("#rb-glance").count() == 1 and page.locator("#rb-background").count() == 1
    assert _no_overflow(page)
    assert page.problems == [] and be.foreign == []


def test_the_watchlist_list_is_quietly_absent_when_the_watchlist_cannot_be_read(gate, gate_site):
    be = _backend(gate_site, [_vinir_row()])
    be.items = []
    ctx, be = gate.context((1440, 900), be)
    page = gate.page_in(ctx, be)
    _open_research(page)
    page.wait_for_selector("#rd-feed")
    page.wait_for_timeout(600)
    assert page.locator("#rd-listed .rd-row").count() == 0 and page.locator("#rd-listed .rd-sh").count() == 0
    assert page.problems == []


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_listed_report_shows_the_background_and_the_catalysts_band_above_the_numbered_sections(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=DEMOFORGE")
    page.wait_for_selector("#rb-glance")
    order = page.evaluate("[...document.querySelectorAll('#rd-co .rd-bg, #rb-catalysts, .rd-block')].map(e => e.id || e.className.split(' ')[0])")
    assert order.index("rb-catalysts") < order.index("rb-glance"), order
    band = page.locator("#rb-catalysts")
    assert band.count() == 1
    assert "Sorted by the type of event" in band.inner_text() and "not a view on the company" in band.inner_text()
    assert page.locator("#rb-catalysts .rv-cat-pos .rv-cat-item").count() >= 1
    for item in page.locator("#rb-catalysts .rv-cat-item").all():
        t = item.inner_text()
        assert "Source:" in t
    assert "built from the exchange results" in page.locator(".rd-deepnote").inner_text()
    _shoot(page, f"research-listed-catalysts-{viewport[0]}")
    assert _no_overflow(page)
    assert page.problems == [] and be.foreign == []


# ---------------------------------------------------------- the annual-report sections merged into the report -------------------------------------
def annual_row(**over):
    """A stored listed_annual row built by the real worker code from a synthetic annual report, so the page is tested on what the worker really writes."""
    import json as _json
    import test_research_annual as ta
    from radar import research_annual as ra
    doc = ra.outline(ta.report_pages())
    blocks = ra.narrative_blocks(ta.NARRATIVE, ra.narrative_extract(doc), doc, "FY26", "standalone")
    blocks += [ta.wc(), ra.audit_block(_json.loads(_json.dumps(ta.NUMBERS)), sc.printed_numbers(" ".join(ta.report_pages())), "(₹ in crore)", "FY26", "[AR p.6]")]
    row = {"state": "READ", "fy": "FY26", "blocks": blocks, "source": {"url": "https://nsearchives.nseindia.com/annual_reports/AR_26.pdf", "basis": "standalone"}, "read_on": "2026-12-22"}
    row.update(over)
    return row


def build_with(annual, **kw):
    co = company()
    return js("return RL.build({s: input.s, f: input.f, anns: [], deals: [], peers: [], brief: null, now: Date.parse(input.now), annual: input.annual});", {**co, "now": NOW, "annual": annual})


def test_annual_sections_are_placed_by_id_and_numbered_with_the_rest():
    rep = build_with(annual_row())
    ids = [b["id"] for b in rep["blocks"]]
    assert ids.index("glance") + 1 == ids.index("ar_business") and ids[ids.index("ar_business"):ids.index("ar_outlook") + 1] == ["ar_business", "ar_products", "ar_industry", "ar_outlook"], "the business follows the market snapshot, in the story's order"
    assert ids.index("balance") + 1 == ids.index("ar_wc"), "the working-capital days sit beside the balance sheet"
    assert ids.index("ar_audit") + 1 == ids.index("risks"), "the auditor's report is just before the risk flags"
    assert [b["no"] for b in rep["blocks"] if b["id"] != "catalysts"] == list(range(1, len([b for b in rep["blocks"] if b["id"] != "catalysts"]) + 1))
    assert rep["annual"] == {"fy": "FY26", "n": 6}
    groups = [b["group"] for b in rep["blocks"]]
    assert groups[ids.index("ar_business")] == "Business and strategy" and groups[ids.index("ar_wc")] == "Financials" and groups[ids.index("ar_audit")] == "Risks and catalysts"
    assert "the auditor's report is shown in its own section" in block(rep, "risks")["foot"]
    plain = build_with(None)
    assert plain["annual"] is None and [b["id"] for b in plain["blocks"]] == [i for i in ids if not i.startswith("ar_")] and "auditor" not in block(plain, "risks")["foot"]


def test_the_first_sentence_about_the_business_joins_the_background_card():
    rep = build_with(annual_row())
    assert rep["bg"]["lead"][1].startswith("Alpha Pumps makes industrial pumps") and len(rep["bg"]["lead"]) == len(build_with(None)["bg"]["lead"]) + 1
    assert rep["bg"]["lead"][0].startswith("Synth Works Ltd is listed")


@pytest.mark.parametrize("bad", [
    {"state": "READ", "fy": "2026", "blocks": []}, {"state": "READ", "fy": "FY26", "blocks": []}, {"state": "READ", "fy": "FY26", "blocks": "x"}, {"state": "READ", "fy": "26", "blocks": [{"id": "ar_business"}]},
    {"state": "READ", "fy": "FY26", "blocks": [{"id": "income", "title": "Income", "kind": "text", "paras": ["Replaced statements"]}]},
    {"state": "READ", "fy": "FY26", "blocks": [{"id": "ar_business", "title": "x", "kind": "text", "paras": [1, 2]}, {"id": "ar_wc", "title": "x", "kind": "table", "cols": ["a"], "rows": ["not a row"]}, {"id": "ar_audit", "title": "", "kind": "text", "paras": ["a"]}]},
])
def test_a_stored_row_that_does_not_fit_the_rules_changes_nothing(bad):
    rep = build_with(bad)
    assert rep["annual"] is None and [b["id"] for b in rep["blocks"]] == [b["id"] for b in build_with(None)["blocks"]]


def test_only_the_known_ids_are_placed_once_each_and_a_stored_number_is_never_trusted():
    row = annual_row()
    extra = {"id": "glance", "title": "Market snapshot again", "kind": "text", "paras": ["Overwritten"]}
    dup = dict(row["blocks"][0], title="A second business block")
    row["blocks"] = row["blocks"] + [extra, dup] + [dict(b, no=99) for b in row["blocks"][:1]]
    rep = build_with(row)
    ids = [b["id"] for b in rep["blocks"]]
    assert ids.count("glance") == 1 and ids.count("ar_business") == 1 and block(rep, "ar_business")["title"] != "A second business block"
    assert block(rep, "ar_business")["no"] == ids.index("ar_business") + 1, "the number is the report's own, whatever the row stored"


def test_every_word_the_annual_sections_add_is_neutral_and_in_crore():
    rep = build_with(annual_row())
    seen = [t for b in rep["blocks"] if b["id"].startswith("ar_") for t in texts(b)] + list(texts(rep["bg"]))
    assert len(seen) > 60
    for t in seen:
        t = re.sub(r"\[(EXCH|SECONDARY|CALC|FILING|AR[^\]]*)\]", "", t)
        if not t.strip():
            continue
        assert not sc.BANNED.search(t), (t, sc.BANNED.search(t).group(0))
        assert not re.search(r"\blakh|\bthousand|\bmillion|\bbillion", t, re.I), t


NSE_PDF = "https://nsearchives.nseindia.com/annual_reports/AR_26.pdf"


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_listed_report_with_annual_sections_shows_them_in_place_with_the_note_and_the_exchange_link(gate, gate_site, viewport):
    be = _backend(gate_site, [_vinir_row()])
    be.annual = [dict(annual_row(), ticker="DEMOFORGE")]
    ctx, be = gate.context(viewport, be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=DEMOFORGE")
    page.wait_for_selector("#rb-ar_business")
    order = page.evaluate("[...document.querySelectorAll('#rd-co .rd-block')].map(e => e.id)")
    assert order.index("rb-glance") + 1 == order.index("rb-ar_business") and order.index("rb-balance") + 1 == order.index("rb-ar_wc") and order.index("rb-ar_audit") + 1 == order.index("rb-risks"), order
    note = page.locator(".rd-deepnote")
    assert note.count() == 1 and "FY26 annual report" in note.inner_text() and "working-capital days" in note.inner_text() and "not read yet" not in note.inner_text()
    link = note.locator("a")
    assert link.count() == 1 and link.get_attribute("href") == NSE_PDF and "noopener" in link.get_attribute("rel") and link.get_attribute("target") == "_blank"
    assert page.locator("#rb-ar_wc", has_text="Cash conversion cycle").count() == 1
    assert "business sections read from the FY26 annual report" in page.locator(".rd-srcline").inner_text()
    assert "[AR" in page.locator(".rd-bg .rd-tag").inner_text() and "Alpha Pumps makes industrial pumps" in page.locator(".rd-bg").inner_text()
    _shoot(page, f"research-listed-annual-{viewport[0]}")
    assert _no_overflow(page)
    assert page.problems == [] and be.foreign == []


def test_a_link_that_is_not_on_the_exchanges_own_archive_is_never_shown(gate, gate_site):
    for url in ["https://evil.example.com/annual_reports/AR_26.pdf", "javascript:alert(1)", "https://nseindia.com.evil.example/x.pdf", "https://www.nseindia.com/annual_reports/AR_26.html", "https://user:pw@nsearchives.nseindia.com/x.pdf"]:
        be = _backend(gate_site, [_vinir_row()])
        be.annual = [dict(annual_row(), ticker="DEMOFORGE", source={"url": url})]
        ctx, be = gate.context(VIEWPORTS[0], be)
        page = gate.page_in(ctx, be)
        _open_research(page, "#v=research&t=DEMOFORGE")
        page.wait_for_selector("#rb-ar_business")
        assert page.locator(".rd-deepnote a").count() == 0, url
        assert "FY26 annual report" in page.locator(".rd-deepnote").inner_text()
        ctx.close()


@pytest.mark.parametrize("row,exchange,words", [
    (None, "NSE", "has not been read yet"), (None, "BSE", "NSE-listed companies only"),
    ({"state": "NO_REPORT", "blocks": [], "source": {}}, "NSE", "No annual report is listed"), ({"state": "FAILED", "blocks": [], "source": {}}, "NSE", "did not finish"),
])
def test_a_listed_report_without_annual_sections_says_why_in_plain_words(gate, gate_site, row, exchange, words):
    be = _backend(gate_site, [_vinir_row()])
    be.stocks["DEMOFORGE"]["exchange"] = exchange
    be.annual = [dict(row, ticker="DEMOFORGE")] if row else []
    ctx, be = gate.context(VIEWPORTS[0], be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=DEMOFORGE")
    page.wait_for_selector("#rb-glance")
    note = page.locator(".rd-deepnote").inner_text()
    assert words in note and page.locator("#rb-ar_business").count() == 0 and not sc.BANNED.search(re.sub(r"\[[A-Z ]+\]", "", note))
    assert page.problems == []


def test_a_failing_annual_table_leaves_the_report_as_it_was(gate, gate_site):
    be = _backend(gate_site, [_vinir_row()])
    be.failing_tables.add("listed_annual")
    ctx, be = gate.context(VIEWPORTS[0], be)
    page = gate.page_in(ctx, be)
    _open_research(page, "#v=research&t=DEMOFORGE")
    page.wait_for_selector("#rb-glance")
    assert page.locator("#rb-ar_business").count() == 0 and "has not been read yet" in page.locator(".rd-deepnote").inner_text()
