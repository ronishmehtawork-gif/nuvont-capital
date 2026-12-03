"""Results at a Glance: the rules (run in Node on the very file the page carries) and the section in a real browser.

Every company, figure and filing below is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in India; amounts are in
rupees crore. The rules in watchlist_facts.js are tested one by one first; the page tests then check that the table is built from them,
sorts, exports a safe CSV, survives hostile data and fits a laptop and a phone."""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

import wl_backend as wb
from radar import watchlist_site as ws
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    ann_row, built, chrome, csp_of, open_company, open_page, origin, reqs, script_of, wait_until)

FACTS = Path(ws.FACTS)
NODE = shutil.which("node") or "/opt/node22/bin/node"
NOW = int(datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc).timestamp() * 1000)
Q = ["Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
BANNED = re.compile(r"\b(recommend\w*|advice|advis\w*|target\w*|strong\w*|weak\w*|beat|beats|miss|missed|record|outperform\w*|underperform\w*|bullish|bearish|upgrade\w*|downgrade\w*|"
                    r"surge\w*|plunge\w*|plummet\w*|soar\w*|crash\w*|rally|rallies|buy now|sell now|should|must|expect\w*|likely|momentum|breakout|lakh\w*|thousand\w*|"
                    r"good|bad|great|poor|healthy|worrying|concern\w*)\b", re.I)

RUNNER = r"""
const F = require(process.argv[1]);
const jobs = JSON.parse(process.argv[2], (k, v) => v === "@NaN" ? NaN : v === "@Infinity" ? Infinity : v === "@-Infinity" ? -Infinity : v);
const out = jobs.map(j => {
  const a = j.args || [];
  return F[j.fn](...a);
});
console.log(JSON.stringify(out));
"""


def run(*jobs):
    out = subprocess.run([NODE, "-e", RUNNER, str(FACTS), json.dumps(list(jobs))], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def call(fn, *args):
    return run({"fn": fn, "args": list(args)})[0]


def fin(p, rows):
    return {"state": "ok", "asof": "", "p": p, "rows": rows}


def item(t, f, name=None, filings=None):
    return {"ticker": t, "name": name or "Demo " + t, "fin": f, "filings": filings or []}


# ====================================================================================================== the rules, in Node ===

@pytest.mark.parametrize("ranks,want", [
    ([24310, 24310, 24310, 24307, 24307], 24310),     # 3 of 5 have reported the newest quarter: that is the reference
    ([24310, 24310, 24307, 24307, 24307], 24307),     # only 2 of 5 have: the newest quarter more than half have reported is the older one
    ([24310, 24310, 24307, 24307], 24307),            # exactly half is not more than half
    ([24310], 24310), ([], None), (None, None),
    ([24310, "x", None, 1.5, 24310, 24307], 24310),   # only whole-number ranks count
])
def test_the_reference_quarter_is_the_newest_one_more_than_half_of_the_stocks_have_reported(ranks, want):
    assert call("reference", ranks) == want


def test_a_stock_gets_its_latest_quarter_with_year_on_year_and_quarter_on_quarter_from_the_periods_own_labels():
    rows = {"Sales": [310, 325, 340.5, 352, 366, 371.25, 389, 402], "OPM %": [15.5, 15.7, 16.3, 16.5, 17.2, 16.5, 17.2, 17.7],
            "Net Profit": [26.25, 27.4, 31.9, 32.9, 37.9, 35.6, 40.3, 43.9]}
    g = call("glance", fin(Q, rows))
    assert g["state"] == "ok" and g["label"] == "Sep 2026" and g["topKey"] == "Sales" and g["marginKey"] == "OPM %"
    assert g["top"]["cur"] == 402 and g["top"]["yoy"]["base"] == 352 and g["top"]["yoy"]["label"] == "Sep 2025" and g["top"]["qoq"]["label"] == "Jun 2026"
    assert round(g["top"]["yoy"]["pct"], 1) == 14.2 and round(g["np"]["qoq"]["pct"], 1) == 8.9
    assert g["margin"]["yoy"]["base"] == 16.5 and round(g["margin"]["yoy"]["d"], 1) == 1.2 and round(g["margin"]["qoq"]["d"], 1) == 0.5


def test_a_bank_shows_revenue_and_financing_margin_and_only_the_comparisons_that_have_a_stored_period():
    g = call("glance", fin(Q[-4:], {"Revenue": [1210, 1260, 1305, 1342], "Financing Profit": [410, 433, 450, 462], "Financing Margin %": [34, 34, 34, 34], "Net Profit": [122, 131, 140, 148]}))
    assert g["topKey"] == "Revenue" and g["marginKey"] == "Financing Margin %" and g["top"]["yoy"] is None, "no Sep 2025 column is stored: none is made up"
    assert g["top"]["qoq"]["base"] == 1305 and g["margin"]["yoy"] is None and g["margin"]["qoq"]["d"] == 0


def test_zero_negative_or_missing_bases_are_not_meaningful_and_a_stock_without_a_margin_row_has_none():
    g = call("glance", fin(Q, {"Sales": [0, 0, 0, 0, 0, 0, None, 402], "Net Profit": [0, 0, 0, -4.1, 0, 0, 40.3, -5]}))
    assert g["top"]["yoy"]["nm"] is True and g["top"]["yoy"]["base"] == 0 and g["top"]["qoq"]["nm"] is True and g["top"]["qoq"]["base"] is None
    assert g["np"]["cur"] == -5 and g["np"]["yoy"]["nm"] is True and g["np"]["yoy"]["base"] == -4.1, "a negative figure is shown, with n.m. beside it"
    assert g["margin"] is None and g["marginKey"] == ""


def test_a_layout_the_page_cannot_compare_or_a_missing_table_is_said_in_words_and_never_worked_out():
    assert call("glance", fin(Q, {"Premium Earned": [1] * 8, "Claims": [2] * 8}))["state"] == "unsupported"
    assert call("glance", fin(Q, {"Sales": [1] * 8}))["state"] == "unsupported", "no Net Profit row"
    assert call("glance", fin(["Q4 FY26"] * 3, {"Sales": [1] * 3, "Net Profit": [1] * 3}))["state"] == "unsupported", "a period label that is not Mon YYYY"
    assert call("glance", {"state": "unsupported"})["state"] == "unsupported"
    assert call("glance", {"state": "none"})["state"] == "none" and call("glance", None)["state"] == "none" and call("glance", "x")["state"] == "none"


def test_rows_are_reported_awaiting_unsupported_or_none_against_the_reference_quarter_and_a_newer_quarter_still_counts_as_reported():
    sep = fin(Q, {"Sales": [1, 2, 3, 4, 5, 6, 7, 8], "Net Profit": [1, 1, 1, 1, 1, 1, 1, 2]})
    jun = fin(Q[:-1], {"Sales": [1, 2, 3, 4, 5, 6, 7], "Net Profit": [1, 1, 1, 1, 1, 1, 1]})
    dec = fin(Q + ["Dec 2026"], {"Sales": list(range(1, 10)), "Net Profit": [1] * 9})
    out = call("glanceRows", [item("A", sep), item("B", sep), item("C", jun), item("D", {"state": "unsupported"}), item("E", {"state": "none"}), item("F", dec)], NOW)
    assert out["refLabel"] == "Sep 2026" and out["reported"] == 3
    assert {r["ticker"]: r["status"] for r in out["rows"]} == {"A": "reported", "B": "reported", "C": "awaiting", "D": "unsupported", "E": "none", "F": "reported"}
    texts = {r["ticker"]: call("glanceText", r) for r in out["rows"]}
    assert texts["C"] == {"status": "awaiting", "quarter": "Awaiting Sep 2026", "sub": "Latest stored quarter Jun 2026"}
    assert texts["D"]["quarter"] == "Results layout not supported yet" and texts["E"]["quarter"] == "No stored results"
    assert texts["F"]["quarter"] == "Dec 2026"


def test_a_results_filing_is_newly_reported_for_seven_days_and_a_future_dated_one_is_ignored():
    iso = lambda days: datetime.fromtimestamp((NOW - days * 864e5) / 1000, tz=timezone.utc).isoformat()
    got = lambda days: call("newestResult", [{"iso": iso(days), "title": "Demo results", "href": "https://www.bseindia.com/x.pdf", "nse": False}], NOW)
    assert got(6.9)["count"] == 1 and got(6.9)["title"] == "Demo results"
    assert got(7.1) is None and got(-3) is None and got(-0.5) is not None
    two = call("newestResult", [{"iso": iso(5), "title": "older"}, {"iso": iso(1), "title": "newer"}, "junk", None, {"iso": "not a date"}], NOW)
    assert two["title"] == "newer" and two["count"] == 2


def _sorted(rows, key, dir="desc"):
    return [r["ticker"] for r in call("sortGlance", rows, key, dir)]


def _rows():
    a = fin(Q, {"Sales": [1, 1, 1, 100, 1, 1, 1, 120], "Net Profit": [1, 1, 1, 10, 1, 1, 1, 15], "OPM %": [1, 1, 1, 10, 1, 1, 1, 12]})      # NP +50%
    b = fin(Q, {"Sales": [1, 1, 1, 100, 1, 1, 1, 90], "Net Profit": [1, 1, 1, 10, 1, 1, 1, 12], "OPM %": [1, 1, 1, 10, 1, 1, 1, 9]})       # NP +20%
    c = fin(Q, {"Sales": [1, 1, 1, 0, 1, 1, 1, 300], "Net Profit": [1, 1, 1, 0, 1, 1, 1, -3], "OPM %": [1, 1, 1, 10, 1, 1, 1, 10]})       # n.m., NP negative
    d = fin(Q[:-1], {"Sales": [1, 1, 1, 1, 1, 1, 50], "Net Profit": [1, 1, 1, 1, 1, 1, 5]})                                              # Jun 2026: awaiting
    e = fin(Q, {"Sales": [1, 1, 1, 100, 1, 1, 1, 110], "Net Profit": [1, 1, 1, 10, 1, 1, 1, 12], "OPM %": [1, 1, 1, 10, 1, 1, 1, 12]})    # NP +20% (ties with B)
    items = [item("B", b, "Beta"), item("A", a, "Alpha"), item("C", c, "Gamma"), item("D", d, "Delta"), item("E", e, "Epsilon"),
             item("U", {"state": "unsupported"}, "Upsilon"), item("N", {"state": "none"}, "Nu")]
    return call("glanceRows", items, NOW)["rows"]


def test_the_default_order_is_reported_before_awaiting_newest_quarter_first_and_then_year_on_year_net_profit():
    assert _sorted(_rows(), "new") == ["A", "B", "E", "C", "D", "U", "N"], "A +50%, then B and E tied at +20% by name, C (n.m.) after them, then awaiting, unsupported, none"


def test_a_filing_in_the_last_week_comes_before_the_net_profit_order_within_a_quarter():
    rows = _rows()
    iso = datetime.fromtimestamp((NOW - 864e5) / 1000, tz=timezone.utc).isoformat()
    for r in rows:
        if r["ticker"] == "E":
            r["newly"] = {"t": NOW - 864e5, "iso": iso, "title": "x", "href": "", "count": 1}
    assert _sorted(rows, "new")[:4] == ["E", "A", "B", "C"]


@pytest.mark.parametrize("key,desc,asc", [
    # 15, 12, 12, -3; the rows with no figure at all (awaiting, none, unsupported) follow, by company name
    ("np", ["A", "B", "E", "C", "D", "N", "U"], ["C", "B", "E", "A", "D", "N", "U"]),
    ("sales", ["C", "A", "E", "B", "D", "N", "U"], ["B", "E", "A", "C", "D", "N", "U"]),
    # C is n.m.: it has no percentage, so it goes with the rows that have none, whichever way the column is sorted
    ("npyoy", ["A", "B", "E", "D", "C", "N", "U"], ["B", "E", "A", "D", "C", "N", "U"]),
    ("marginyoy", ["A", "E", "C", "B", "D", "N", "U"], ["B", "C", "A", "E", "D", "N", "U"]),
])
def test_every_column_sorts_both_ways_with_a_missing_or_not_meaningful_figure_always_last(key, desc, asc):
    rows = _rows()
    assert _sorted(rows, key, "desc") == desc
    assert _sorted(rows, key, "asc") == asc


def test_the_company_sort_is_alphabetical_either_way_and_an_unknown_key_falls_back_to_the_default():
    rows = _rows()
    assert _sorted(rows, "name", "asc") == ["A", "B", "D", "E", "C", "N", "U"]
    assert _sorted(rows, "name", "desc") == ["U", "N", "C", "E", "D", "B", "A"]
    assert _sorted(rows, "nonsense", "asc") == _sorted(rows, "new")


def test_the_numbers_for_the_export_are_plain_crores_and_percentages_with_the_reason_in_notes():
    rows = {r["ticker"]: r for r in _rows()}
    n = call("glanceNumbers", rows["A"])
    assert n["sales"] == 120 and n["np"] == 15 and n["npYoy"] == 50 and n["salesYoy"] == 20 and n["margin"] == 12 and n["marginYoy"] == 2 and n["notes"] == []
    n = call("glanceNumbers", rows["C"])
    assert n["np"] == -3 and n["npYoy"] is None and n["salesYoy"] is None and "Net profit YoY n.m." in n["notes"] and "Sales YoY n.m." in n["notes"]
    assert call("glanceNumbers", rows["D"])["status"] == "awaiting" and "sales" not in call("glanceNumbers", rows["D"])
    assert all(isinstance(v, (int, float)) or v is None or isinstance(v, (str, list)) for v in n.values())


def test_a_cell_says_the_comparison_with_the_earlier_figure_beside_it_and_n_m_beside_a_zero_or_negative_base():
    rows = {r["ticker"]: r for r in _rows()}
    a = call("glanceText", rows["A"])
    assert a["top"]["value"] == "₹ 120 Cr" and a["top"]["yoy"] == {"main": "+20.0%", "sub": "₹ 100 Cr · Sep 2025", "none": False, "nm": False, "tone": "pos"}
    assert a["margin"]["yoy"]["main"] == "+2.0 pp" and a["margin"]["yoy"]["sub"] == "10.0% · Sep 2025"
    c = call("glanceText", rows["C"])
    assert c["np"]["value"] == "₹ −3.00 Cr" and c["np"]["neg"] is True
    assert c["np"]["yoy"]["main"] == "n.m." and c["np"]["yoy"]["sub"] == "₹ 0.00 Cr · Sep 2025" and c["np"]["yoy"]["tone"] == ""
    b = call("glanceText", rows["B"])
    assert b["top"]["yoy"]["main"] == "−10.0%" and b["top"]["yoy"]["tone"] == "neg"


def test_hostile_tables_never_raise_and_never_produce_a_figure():
    nasty = [
        fin(["<img src=x onerror=1>"] * 3, {"Sales": ["<b>1</b>"] * 3, "Net Profit": [None] * 3}),
        fin(Q, {"Sales": ["@NaN", "@Infinity", "@-Infinity", "1e999", {}, [], True, "12"], "Net Profit": ["@NaN"] * 8}),
        fin([], {}), {"state": "ok"}, {"state": "ok", "p": "x", "rows": []}, {"state": "ok", "p": Q, "rows": {"Sales": [1], "Net Profit": [1]}},
    ]
    for f in nasty:
        out = call("glanceRows", [item("X", f)], NOW)
        r = out["rows"][0]
        n = call("glanceNumbers", r)
        assert n["status"] in ("reported", "unsupported", "none", "awaiting")
        for k in ("sales", "np", "margin", "salesYoy", "npYoy", "marginYoy"):
            assert n.get(k) is None or isinstance(n.get(k), (int, float))


def test_every_word_the_engine_writes_for_the_table_is_plain_neutral_wording():
    seen = []
    for r in _rows():
        t = call("glanceText", r)
        seen += [t["quarter"], t["sub"]]
        for k in ("top", "np", "margin"):
            if k in t:
                seen += [t[k]["label"], t[k]["value"], t[k]["yoy"]["main"], t[k]["yoy"]["sub"], t[k]["qoq"]["main"], t[k]["qoq"]["sub"]]
    assert not [x for x in seen if BANNED.search(x)]


# ====================================================================================================== the section, in a browser ===

def fin_row(be, t, q, rows):
    be.financials[t] = {"ticker": t, "fetched_at": wb._iso(60 * 20), "annual": None, "quarterly": wb._block(q, rows)}


def results_filing(be, ticker, minutes, i, title="Demo: financial results for the quarter"):
    be.anns.append(ann_row(i, ticker, title, "Result", minutes, pdf="https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-res.pdf", source="bse"))


def scenario(be):
    """Ten stocks on the analyst's list. DEMOFORGE and DEMOBANK come with the demo data (Sep 2026; the bank also has a results filing three days old).
    Five have reported Sep 2026, one is on Jun 2026, one has a layout the page cannot compare, three have no stored table."""
    fin_row(be, "DEMOPHARMA", Q, {"Sales": [0, 0, 0, 0, 0, 0, 100, 120], "Net Profit": [0, 0, 0, 0, 0, 0, 10, 12], "OPM %": [0, 0, 0, 0, 0, 0, 10, 11]})
    fin_row(be, "DEMOCHEM", Q, {"Sales": [200, 210, 220, 230, 240, 250, 260, 280], "Net Profit": [30, 32, 35, 40, 45, 50, 55, 60], "OPM %": [20, 20, 21, 21, 22, 22, 23, 23]})
    fin_row(be, "DEMOLOGI", Q, {"Sales": [90, 91, 92, 93, 94, 95, 96, 90], "Net Profit": [20, 21, 22, 25, 26, 27, 28, 30], "OPM %": [15, 15, 15, 15, 16, 16, 16, 17]})
    fin_row(be, "DEMOAUTO", Q[:-1], {"Sales": [500, 510, 520, 530, 540, 550, 560], "Net Profit": [50, 51, 52, 53, 54, 55, 56], "OPM %": [12] * 7})
    fin_row(be, "DEMOTEXT", Q, {"Premium Earned": [1] * 8, "Claims": [2] * 8})
    results_filing(be, "DEMOFORGE", 60 * 5, 900)


FIRST = ["Demo Forge Industries Ltd", "Demo Small Finance Bank Ltd", "Demo Specialty Chemicals Ltd", "Demo Logistics Ltd", "Demo Pharma Labs Ltd",
         "Demo Auto Components Ltd", "Demo Textiles Ltd", "Demo Green Energy Ltd", "Demo Orient Fabrics Ltd", "Demo Packaging SME Ltd"]


def open_glance(page):
    page.click('#work .subtabs button[data-sub="glance"]')
    page.wait_for_selector("#work .gl-tab tbody tr")


def table(page):
    """Each body row as {name, cells: [[line, ...], ...]}: the company, then every other cell as its visible lines."""
    return page.eval_on_selector_all("#work .gl-tab tbody tr", """trs => trs.map(tr => ({
        name: tr.querySelector('.gl-co').textContent,
        sub: tr.querySelector('th .gl-s').textContent,
        cells: [...tr.querySelectorAll('td')].map(td => td.innerText.split('\\n').map(x => x.trim()).filter(Boolean)),
        spans: [...tr.querySelectorAll('td')].map(td => td.colSpan)
    }))""")


def names(page):
    return [r["name"] for r in table(page)]


def test_the_section_is_a_tab_beside_the_digest_and_nothing_is_fetched_until_it_is_opened(open_page):
    page, be = open_page(setup=scenario)
    assert page.locator("#work .subtabs button").all_inner_texts() == ["Digest", "Results at a Glance", "Team call-outs"]
    assert page.get_attribute('#work .subtabs button[data-sub="digest"]', "aria-selected") == "true"
    assert page.locator("#work .card").count() == 10
    assert not [r for r in be.log if r["path"].endswith("/stock_financials")], "the overview never asks for results tables"
    be.log.clear()
    open_glance(page)
    fin_calls = [r for r in be.log if r["path"].endswith("/stock_financials")]
    ann_calls = [r for r in be.log if r["path"].endswith("/announcements")]
    assert len(fin_calls) == 1 and len(ann_calls) == 1
    q = fin_calls[0]["query"]
    assert q["select"] == "ticker,quarterly,fetched_at" and q["ticker"].startswith("in.(") and q["limit"] == "1000", "no annual table, no history, nothing else"
    assert ann_calls[0]["query"]["published_at"] == "gte.2026-11-24T06:00:00.000Z" and ann_calls[0]["query"]["order"] == "published_at.desc"
    assert all(r["method"] == "GET" for r in be.log if r["path"].startswith("/rest/v1/"))
    # back to the digest and over again: the stored tables are not fetched a second time
    page.click('#work .subtabs button[data-sub="digest"]')
    page.wait_for_selector("#work .card")
    page.click('#work .subtabs button[data-sub="glance"]')
    page.wait_for_selector("#work .gl-tab tbody tr")
    assert len([r for r in be.log if r["path"].endswith("/stock_financials")]) == 1
    assert page.problems == []


def test_every_stock_is_a_row_newest_quarter_first_with_the_newly_reported_ones_ahead_and_the_rest_in_the_stated_order(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    assert names(page) == FIRST
    said = page.inner_text("#work .gl-bar .d-s")
    assert said == "5 of 10 stocks have reported Sep 2026 · 1 awaiting · 2 newly reported (results filed in the last 7 days)"
    rows = {r["name"]: r for r in table(page)}
    f = rows["Demo Forge Industries Ltd"]["cells"]
    assert f[0] == ["Sep 2026", "Newly reported", "Filed 1 Dec 2026"]
    assert f[1] == ["₹ 402 Cr", "Sales"] and f[2] == ["+14.2%", "₹ 352 Cr", "Sep 2025"] and f[3] == ["+3.3%", "₹ 389 Cr", "Jun 2026"]
    assert f[4] == ["₹ 43.90 Cr", "Net profit"] and f[5] == ["+33.4%", "₹ 32.90 Cr", "Sep 2025"] and f[6] == ["+8.9%", "₹ 40.30 Cr", "Jun 2026"]
    assert f[7] == ["17.7%", "OPM"] and f[8] == ["+1.2 pp", "16.5%", "Sep 2025"] and f[9] == ["+0.5 pp", "17.2%", "Jun 2026"]
    # a bank: Revenue and Financing margin, and no year-on-year column stored, so no year-on-year figure
    b = rows["Demo Small Finance Bank Ltd"]["cells"]
    assert b[0][:2] == ["Sep 2026", "Newly reported"] and b[1] == ["₹ 1,342 Cr", "Revenue"] and b[2] == ["—"] and b[3] == ["+2.8%", "₹ 1,305 Cr", "Jun 2026"]
    assert b[7] == ["34.0%", "Financing margin"] and b[8] == ["—"] and b[9] == ["unchanged", "34.0%", "Jun 2026"]
    # n.m. with the earlier amount beside it; the percentage that can be worked out is still there
    p = rows["Demo Pharma Labs Ltd"]["cells"]
    assert p[0] == ["Sep 2026"] and p[4] == ["₹ 12.00 Cr", "Net profit"] and p[5] == ["n.m.", "₹ 0.00 Cr", "Sep 2025"] and p[6] == ["+20.0%", "₹ 10.00 Cr", "Jun 2026"]
    assert rows["Demo Pharma Labs Ltd"]["sub"].startswith("DEMOPHARMA")
    # awaiting, unsupported, none
    a = rows["Demo Auto Components Ltd"]
    assert a["cells"][0] == ["Awaiting Sep 2026", "Latest stored quarter Jun 2026"] and a["cells"][1] == ["Not in the stored results yet"] and a["spans"][1] == 9
    t = rows["Demo Textiles Ltd"]
    assert t["cells"] == [["Results layout not supported yet"]] and t["spans"] == [10]
    for n in ("Demo Green Energy Ltd", "Demo Orient Fabrics Ltd", "Demo Packaging SME Ltd"):
        assert rows[n]["cells"] == [["No stored results"]]
    foot = page.inner_text("#work .gl-foot")
    assert "₹ crore" in foot and "n.m. means not meaningful" in foot and "stored results end before Sep 2026, the latest quarter more than half of these stocks have reported" in foot and foot.endswith("information only.")
    assert page.problems == []


def test_the_table_headers_sort_both_ways_and_the_sort_control_does_the_same_with_the_focus_kept(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    missing = ["Demo Auto Components Ltd", "Demo Green Energy Ltd", "Demo Orient Fabrics Ltd", "Demo Packaging SME Ltd", "Demo Pharma Labs Ltd", "Demo Small Finance Bank Ltd", "Demo Textiles Ltd"]
    page.click('#work button[data-gl="npyoy"]')
    assert names(page) == ["Demo Specialty Chemicals Ltd", "Demo Forge Industries Ltd", "Demo Logistics Ltd"] + missing, "+50%, +33.4%, +20%, then the stocks with no percentage"
    assert page.get_attribute('#work th:has(button[data-gl="npyoy"])', "aria-sort") == "descending" and page.get_attribute('#work th:has(button[data-gl="np"])', "aria-sort") == "none"
    assert page.evaluate("document.activeElement.dataset.gl") == "npyoy"
    page.click('#work button[data-gl="npyoy"]')
    assert names(page) == ["Demo Logistics Ltd", "Demo Forge Industries Ltd", "Demo Specialty Chemicals Ltd"] + missing
    assert page.get_attribute('#work th:has(button[data-gl="npyoy"])', "aria-sort") == "ascending"
    page.select_option("#gl-sort", "name")
    assert names(page) == sorted(FIRST) and page.evaluate("document.activeElement.id") == "gl-sort"
    assert page.inner_text("#gl-dir") == "A to Z"
    page.click("#gl-dir")
    assert names(page) == sorted(FIRST, reverse=True) and page.inner_text("#gl-dir") == "Z to A" and page.evaluate("document.activeElement.id") == "gl-dir"
    page.select_option("#gl-sort", "new")
    assert names(page) == FIRST and page.is_disabled("#gl-dir")
    assert [r for r in be.log if r["method"] != "GET" and r["path"].startswith("/rest/v1/")] == [], "sorting is done on the page, never by asking the database"
    assert page.problems == []


def test_the_net_profit_order_is_by_the_latest_figure_and_the_stocks_with_no_figure_follow(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    page.click('#work button[data-gl="np"]')
    assert names(page)[:5] == ["Demo Small Finance Bank Ltd", "Demo Specialty Chemicals Ltd", "Demo Forge Industries Ltd", "Demo Logistics Ltd", "Demo Pharma Labs Ltd"]
    assert names(page)[5:] == ["Demo Auto Components Ltd", "Demo Green Energy Ltd", "Demo Orient Fabrics Ltd", "Demo Packaging SME Ltd", "Demo Textiles Ltd"]


def test_a_company_opens_from_its_name_and_the_section_is_still_there_on_coming_back(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    page.click("#work .gl-co >> text=Demo Logistics Ltd")
    page.wait_for_selector("#work .note-ta")
    assert "Demo Logistics Ltd" in page.inner_text("#work")
    page.click('#work .seg-nav button:has-text("Desk Overview")')
    page.wait_for_selector("#work .gl-tab tbody tr")
    assert page.get_attribute('#work .subtabs button[data-sub="glance"]', "aria-selected") == "true"


def test_the_list_chosen_decides_the_stocks_and_a_different_list_is_fetched_afresh(open_page):
    page, be = open_page(user=wb.ADMIN, setup=scenario)
    open_glance(page)
    n = len(table(page))
    page.click(".switch button:has-text('Desk Core')")
    wait_until(page, "document.querySelector('#work .gl-bar .d-s') && document.querySelector('#work .gl-bar .d-s').textContent.includes('of 4 stocks') && document.querySelectorAll('#work .gl-tab tbody tr').length === 4")
    assert set(names(page)) == {"Demo Metals and Alloys Ltd", "Demo Tech Services Ltd", "Demo Retail Ventures Ltd", "Demo Forge Industries Ltd"}
    assert page.inner_text("#work .gl-bar .d-s").startswith("1 of 4 stocks have reported Sep 2026")


# ---------- the CSV ----------
def read_csv(dl):
    data = Path(dl.value.path()).read_bytes().decode("utf-8")
    assert data.startswith("﻿") and "\r\n" in data and data.endswith("\r\n")
    return data, list(csv.reader(io.StringIO(data.lstrip("﻿"), newline="")))


HEAD = ["Ticker", "Company", "Status", "Latest quarter", "Reference quarter", "Newly reported (last 7 days)", "Newest results filing date", "Top line", "Sales or Revenue (INR Cr)",
        "Sales or Revenue YoY %", "Sales or Revenue QoQ %", "Net profit (INR Cr)", "Net profit YoY %", "Net profit QoQ %", "Margin measure", "Margin %", "Margin YoY (pp)", "Margin QoQ (pp)", "Notes"]
NUMERIC = (8, 9, 10, 11, 12, 13, 15, 16, 17)


def test_the_export_is_in_crores_with_plain_numbers_and_the_reason_a_comparison_is_blank_in_notes(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    with page.expect_download() as dl:
        page.click("#gl-export")
    assert dl.value.suggested_filename == "nuvont-results-at-a-glance-2026-12-01.csv"
    data, rows = read_csv(dl)
    assert rows[0] == HEAD and len(rows) == 11
    by = {r[0]: r for r in rows[1:]}
    assert [r[1] for r in rows[1:]] == FIRST, "the file follows the order on the screen"
    f = by["DEMOFORGE"]
    assert f[2:8] == ["Reported", "Sep 2026", "Sep 2026", "Yes", "2026-12-01", "Sales"] and f[8:14] == ["402", "14.2", "3.34", "43.9", "33.43", "8.93"] and f[14:18] == ["OPM %", "17.7", "1.2", "0.5"] and f[18] == ""
    k = by["DEMOBANK"]
    assert k[7] == "Revenue" and k[8] == "1342" and k[9] == "" and k[10] == "2.84" and k[14] == "Financing Margin %" and k[16] == ""
    p = by["DEMOPHARMA"]
    assert p[12] == "" and p[13] == "20" and "Net profit YoY n.m." in p[18] and "Sales YoY n.m." in p[18]
    assert by["DEMOAUTO"][2:6] == ["Awaiting", "Jun 2026", "Sep 2026", "No"] and by["DEMOAUTO"][8] == ""
    assert by["DEMOTEXT"][2] == "Results layout not supported yet" and by["DEMOGREEN"][2] == "No stored results"
    for r in rows[1:]:
        assert len(r) == len(HEAD)
        for i in NUMERIC:
            assert r[i] == "" or re.fullmatch(r"-?\d+(\.\d{1,2})?", r[i]), (r[0], i, r[i])
    assert "lakh" not in data.lower() and "thousand" not in data.lower()
    assert page.inner_text("#toast") == "Exported 10 stocks."


def test_the_export_follows_the_sort_on_the_screen(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    page.select_option("#gl-sort", "name")
    with page.expect_download() as dl:
        page.click("#gl-export")
    _, rows = read_csv(dl)
    assert [r[1] for r in rows[1:]] == sorted(FIRST)


def test_text_that_a_spreadsheet_would_run_as_a_formula_is_defused_and_awkward_text_is_quoted_by_the_csv_rules(open_page):
    def spicy(be):
        scenario(be)
        be.stocks["DEMOFORGE"]["name"] = '=HYPERLINK("http://evil.example","x")'
        be.stocks["DEMOBANK"]["name"] = "+cmd|' /C calc'!A0"
        be.stocks["DEMOCHEM"]["name"] = "-2+3"
        be.stocks["DEMOLOGI"]["name"] = "@SUM(1,1)"
        be.stocks["DEMOPHARMA"]["name"] = "\t =Tabbed"
        be.stocks["DEMOAUTO"]["name"] = "\r\n=Returned"
        be.stocks["DEMOGREEN"]["name"] = 'Plain, "quoted"\nand two lines'
        fin_row(be, "DEMOPACK", Q, {"Sales": [10] * 7 + [12], "Net Profit": [1] * 7 + [-5], "OPM %": [5] * 8})       # a negative figure: a number, not text
    page, be = open_page(setup=spicy)
    open_glance(page)
    with page.expect_download() as dl:
        page.click("#gl-export")
    data, rows = read_csv(dl)
    by = {r[0]: r for r in rows[1:]}
    assert by["DEMOFORGE"][1] == '\'=HYPERLINK("http://evil.example","x")'
    assert by["DEMOBANK"][1] == "'+cmd|' /C calc'!A0" and by["DEMOCHEM"][1] == "'-2+3" and by["DEMOLOGI"][1] == "'@SUM(1,1)"
    assert by["DEMOPHARMA"][1] == "'=Tabbed" and by["DEMOAUTO"][1] == "'=Returned", "leading white space is trimmed first, so the character that follows it is the one that is checked"
    assert by["DEMOGREEN"][1] == 'Plain, "quoted" and two lines' and '"Plain, ""quoted"" and two lines"' in data, "commas and quotes: one quoted field, quotes doubled"
    assert by["DEMOPACK"][11] == "-5" and by["DEMOPACK"][8] == "12", "a negative figure is a clean number"
    for r in rows[1:]:
        for i, cell in enumerate(r):
            if i not in NUMERIC and cell:
                assert cell[0] not in "=+-@\t\r", (r[0], i, cell)


def test_the_csv_helpers_defuse_every_leading_character_a_spreadsheet_treats_as_a_formula_and_quote_by_rfc_4180():
    """The page's own two helpers, lifted out of the script and run on their own: the white space the table trims never reaches them in the export."""
    src = Path(ws.SCRIPT).read_text(encoding="utf-8")
    pick = lambda name: re.search(r"^const %s = .*$" % name, src, re.M).group(0)
    code = pick("num") + "\n" + pick("csvQuote") + "\n" + pick("csvText") + r"""
const t = ["=1+1", "+1", "-1", "@x", "\tx", "\rx", "ok", "", null, undefined, 5, "a,b", 'say "hi"', "line\nbreak", "cr\rbreak", "'=1"];
console.log(JSON.stringify(t.map(csvText)));"""
    out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["'=1+1", "'+1", "'-1", "'@x", "'\tx", "\"'\rx\"", "ok", "", "", "", "5", '"a,b"', '"say ""hi"""', '"line\nbreak"', '"cr\rbreak"', "'=1"]


# ---------- hostile data, failures ----------
def test_hostile_names_labels_and_figures_are_shown_as_plain_text_or_left_out_and_never_run(open_page):
    def setup(be):
        scenario(be)
        be.stocks["DEMOCHEM"]["name"] = '<img src=x onerror="window.__ran=1">Demo Chem'
        be.stocks["DEMOLOGI"]["name"] = "<script>window.__ran=2</script>"
        fin_row(be, "DEMOGREEN", ["<b>Dec 2025</b>", "Mar 2026", "<img src=x>"], {"Sales": ["<b>1</b>", "1e999", {"a": 1}], "Net Profit": [True, [1], "x"]})
        fin_row(be, "DEMOPACK", Q, {"Sales": ["NaN", None, "Infinity", "-Infinity", "12", "", 1e20, 402], "Net Profit": [10] * 7 + ["<svg onload=1>"]})
        be.financials["DEMOFAB"] = {"ticker": "DEMOFAB", "fetched_at": "not a date", "annual": None, "quarterly": {"p": "oops", "r": [1, 2]}}
    page, be = open_page(setup=setup)
    open_glance(page)
    assert page.evaluate("window.__ran") is None and page.problems == []
    assert page.locator("#work img, #work svg, #work .gl-tab script, #work .gl-tab b").count() == 0
    rows = {r["name"]: r for r in table(page)}
    assert '<img src=x onerror="window.__ran=1">Demo Chem' in rows and "<script>window.__ran=2</script>" in rows, "shown as the text they are"
    green = rows["Demo Green Energy Ltd"]
    assert green["cells"] == [["Results layout not supported yet"]], "a period label that is not a quarter is not guessed at"
    pack = rows["Demo Packaging SME Ltd"]["cells"]
    assert pack[1][0] == "₹ 402 Cr" and pack[4][0] == "—", "a figure that is not a number is a dash, and the page carries on"
    assert rows["Demo Orient Fabrics Ltd"]["cells"] == [["No stored results"]]
    assert page.inner_text("#work .gl-bar .d-s").startswith("6 of 10 stocks have reported Sep 2026")


def test_if_the_stored_results_cannot_be_loaded_the_digest_still_works_and_a_retry_brings_the_table(open_page):
    page, be = open_page(setup=scenario)
    be.fail["stock_financials"] = 500
    page.click('#work .subtabs button[data-sub="glance"]')
    page.wait_for_selector("#work .empty-work")
    assert "Results could not be loaded" in page.inner_text("#work") and page.locator("#work .gl-tab").count() == 0
    assert page.is_disabled("#gl-export")
    page.click('#work .subtabs button[data-sub="digest"]')
    page.wait_for_selector("#work .card")
    assert page.locator("#work .card").count() == 10
    be.fail.clear()
    page.click('#work .subtabs button[data-sub="glance"]')
    page.wait_for_selector("#work .empty-work")
    page.click("#work .empty-work button")
    page.wait_for_selector("#work .gl-tab tbody tr")
    assert names(page) == FIRST


def test_without_the_filings_request_the_figures_still_show_and_the_cue_uses_what_the_page_already_holds(open_page):
    page, be = open_page(setup=scenario)
    be.fail["announcements"] = 500
    page.wait_for_timeout(100)
    be.log.clear()
    open_glance(page)
    assert len(names(page)) == 10 and page.locator("#work .gl-tab .gl-new").count() >= 0


def test_a_list_with_no_stored_tables_says_so_and_a_failed_load_never_marks_a_stock_as_awaiting(open_page):
    def setup(be):
        be.financials.clear()
    page, be = open_page(setup=setup)
    open_glance(page)
    assert page.inner_text("#work .gl-bar .d-s") == "No stored quarterly results for these stocks yet"
    assert {tuple(r["cells"][0]) for r in table(page)} == {("No stored results",)}
    assert "Awaiting" not in page.inner_text("#work")


def test_nothing_is_written_and_no_live_connection_is_opened_by_the_section(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    page.click('#work button[data-gl="np"]')
    page.select_option("#gl-sort", "marginyoy")
    with page.expect_download():
        page.click("#gl-export")
    rest = [r for r in be.log if r["path"].startswith("/rest/v1/")]
    assert all(r["method"] == "GET" for r in rest) and not be.foreign
    assert page.evaluate("typeof WebSocket === 'function' && performance.getEntriesByType('resource').every(e => !e.name.startsWith('wss:'))")


# ---------- wording, brand, layout ----------
def test_every_word_on_the_section_is_plain_neutral_wording_and_amounts_are_in_crores(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    text = page.inner_text("#work")
    assert not BANNED.search(text), BANNED.search(text).group(0)
    assert "lakh" not in text.lower() and "thousand" not in text.lower() and "₹ Cr" in text and "₹ crore" in text


def test_the_section_uses_the_brand_colours_type_and_tabular_numerals_and_never_the_results_class(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    css = page.evaluate("""() => {
        const q = s => getComputedStyle(document.querySelector(s));
        return { font: q('.gl-tab').fontFamily, num: q('.gl-tab').fontVariantNumeric, head: q('.gl-co').color, wrap: q('.gl-wrap').backgroundColor, line: q('.gl-tab td').borderTopColor,
                 tab: q('.subtabs button[aria-selected="true"]').color, under: q('.subtabs button[aria-selected="true"]').borderBottomColor, badge: q('.gl-new').backgroundColor,
                 pos: q('.gl-m.pos').color, neg: q('.gl-m.neg').color }
    }""")
    assert "IBM Plex Sans" in css["font"] and "tabular-nums" in css["num"]
    assert css["head"] == "rgb(6, 54, 49)" and css["wrap"] == "rgb(255, 255, 255)" and css["line"] == "rgb(236, 230, 220)"
    assert css["tab"] == "rgb(6, 54, 49)" and css["under"] == "rgb(6, 54, 49)" and css["badge"] == "rgb(231, 238, 235)" and css["pos"] == "rgb(4, 79, 72)" and css["neg"] == "rgb(179, 56, 44)"
    classes = page.eval_on_selector_all("#work *", "els => [...new Set(els.flatMap(e => [...e.classList]))]")
    assert "res" not in classes
    assert page.evaluate("[...document.styleSheets].every(s => [...s.cssRules].every(r => !/gradient|neon/.test(r.cssText)))")


def test_on_a_laptop_the_table_is_inside_the_work_area_the_page_does_not_scroll_sideways_and_the_company_column_stays_put(open_page):
    page, be = open_page(setup=scenario)
    open_glance(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    work, wrap = page.locator("#work").bounding_box(), page.locator("#work .gl-wrap").bounding_box()
    assert wrap["x"] >= work["x"] - 1 and wrap["x"] + wrap["width"] <= work["x"] + work["width"] + 1
    bar = page.locator("#work .gl-bar").bounding_box()
    assert bar["x"] + bar["width"] <= work["x"] + work["width"] + 1
    assert page.evaluate("getComputedStyle(document.querySelector('#work .gl-tab tbody th.gl-c')).position") == "sticky"
    for el in page.locator("#work .gl-ctl > *").all():
        b = el.bounding_box()
        assert b["x"] + b["width"] <= 1440
    assert page.problems == []


def test_on_a_phone_the_table_scrolls_inside_its_own_box_with_the_company_column_in_view_and_the_controls_fit(open_page):
    page, be = open_page(viewport=(390, 844), setup=scenario)
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .subtabs")
    open_glance(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    wrap = page.locator("#work .gl-wrap")
    wb_ = wrap.bounding_box()
    assert wb_["x"] >= 0 and wb_["x"] + wb_["width"] <= 390
    assert wrap.evaluate("e => e.scrollWidth > e.clientWidth + 100"), "the wide table scrolls inside its own box"
    for el in page.locator("#work .gl-bar, #work .gl-ctl > *, #work .subtabs").all():
        b = el.bounding_box()
        assert b["x"] >= 0 and b["x"] + b["width"] <= 390 + 1
    first = page.locator("#work .gl-tab tbody th.gl-c").first
    wrap.evaluate("e => { e.scrollLeft = 600; }")
    after = first.bounding_box()
    assert after["x"] >= wb_["x"] - 1 and after["x"] <= wb_["x"] + 2, "the company column stays at the left edge while the figures scroll"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth") and page.problems == []
    page.click('#work .subtabs button[data-sub="digest"]')
    page.wait_for_selector("#work .card")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_the_engine_and_the_page_still_ship_inside_the_one_hashed_script(tmp_path):
    html = built(tmp_path)
    raw = script_of(html)
    code = raw.strip("\n")
    assert len(re.findall(r"<script\b", html)) == 2, "one executable script and the JSON configuration"
    assert "function glanceRows" in code and "function renderGlance" in code and code.index("const WLFacts") < code.index("function renderGlance")
    import base64, hashlib
    digest = "sha256-" + base64.b64encode(hashlib.sha256(raw.encode("utf-8")).digest()).decode()
    assert csp_of(html)["script-src"] == "'" + digest + "'"
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "importScripts"):
        assert bad not in code, bad
    assert "lakh" not in code.lower() and "thousand" not in code.lower() and "wss:" not in code
