"""Research Desk filing linkage and chart shapes (radar/research_shapes.js), run in Node exactly as the browser runs them.
Checks: every DRHP/RHP company on the Filings record and the IPO Desk becomes one search entry, a stored dossier attaches by name or slug (including when the
Filings row carries the exchange's 'Detailed Review' title prefix), the official link is https only and prefers a direct PDF, and each visual shape (industry mix,
domestic/export, customer concentration, capacity gauges, capex bars, peer overlap) reads the real VINIR seed and returns None when a table does not parse."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHAPES = ROOT / "radar" / "research_shapes.js"
SEED = json.loads((ROOT / "data" / "research" / "vinir-engineering-limited.json").read_text(encoding="utf-8"))
NODE = shutil.which("node") or "/opt/node22/bin/node"

pytestmark = pytest.mark.skipif(not Path(NODE).exists() and not shutil.which("node"), reason="Node is not installed")

HARNESS = """
const fs = require('fs');
const RV = new Function(fs.readFileSync(process.argv[1], 'utf8') + '; return RV;')();
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const fn = new Function('RV', 'input', input.code);
process.stdout.write(JSON.stringify(fn(RV, input.data), (k, v) => (v instanceof Map ? '__map__' : v)));
"""


def js(code: str, data=None):
    r = subprocess.run([NODE, "-e", HARNESS, str(SHAPES)], input=json.dumps({"code": code, "data": data}), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def block(bid):
    return next(b for b in SEED["research"]["blocks"] if b["id"] == bid)


PDF = "https://nsearchives.nseindia.com/emerge/corporates/content/drhp/vinir.pdf"
PAGE = "https://www.sebi.gov.in/filings/draft-offer-documents/oct-2026/vinir-engineering-limited_1.html"
COMPANIES = [
    {"n": "Detailed Review VINIR Engineering Limited", "g": "M", "x": "", "d": "2026-10-04", "st": ["filed"], "sec": "Industrial Products", "c": "Pune", "b": ["Pantomath Capital"], "bm": 0, "docs": [], "p": ["SEBI filing", PAGE]},
    {"n": "VINIR ENGINEERING LIMITED", "g": "M", "x": "", "d": "2026-10-02", "st": ["filed"], "sec": "Industrial Products", "c": "Pune", "b": ["Pantomath Capital", "Beeline"], "bm": 0, "docs": [], "p": ["SEBI filing", PAGE]},
    {"n": "Social Worth Technologies Limited", "g": "S", "x": "NSE Emerge", "d": "2026-11-20", "st": ["filed", "approved"], "sec": "IT", "b": ["Arihant"], "bm": 2, "docs": [["DRHP (PDF)", PDF.replace("vinir", "social")]], "p": []},
    {"n": "Atomberg Technologies Limited", "g": "M", "x": "NSE", "d": "2026-11-25", "st": ["rhp"], "docs": [["RHP (PDF)", "http://www.sebi.gov.in/insecure.pdf"], ["DRHP (PDF)", "https://www.sebi.gov.in/ok.pdf"]], "p": []},
    {"n": "No Stage Limited", "g": "M", "st": [], "docs": []},
]
IPOS = [{"n": "Atomberg Technologies Ltd.", "x": "NSE", "sz": 1234.5, "gmp": 42, "pct": 8.4, "bk": ["Axis Capital"], "dl": []}, {"n": "Only On IPO Desk Limited", "x": "BSE SME", "sz": 20, "bk": [], "dl": ["RHP", "https://www.bsesme.com/x.pdf"]}]
DOSSIERS = [{"slug": "vinir-engineering-limited", "name": "VINIR Engineering Limited", "stage": "DRHP"}, {"slug": "stray-co", "name": "Stray Co Limited", "stage": "DRHP"}, {"slug": "tcs", "name": "Tata Consultancy", "stage": "LISTED"}]


def test_noise_prefix_and_slug_match_the_python_worker():
    r = js("return [RV.clean(input), RV.slugify(input), RV.key(input)]", "Detailed Review VINIR Engineering Limited")
    assert r == ["VINIR Engineering Limited", "vinir-engineering-limited", "vinir engineering"]
    from radar import research_worker as w
    for name in ("Detailed Review VINIR Engineering Limited", "Black & White Foods Pvt. Ltd.", "A" * 120):
        assert js("return RV.slugify(input)", name) == w.slugify(name)


def test_every_filing_is_one_entry_and_duplicates_merge():
    idx = js("const i = RV.build(input.c, input.i, input.d); return {names: i.list.map(e => e.name), orphans: i.orphans.map(o => o.slug)}", {"c": COMPANIES, "i": IPOS, "d": DOSSIERS})
    assert sorted(idx["names"]) == ["Atomberg Technologies Limited", "Only On IPO Desk Limited", "Social Worth Technologies Limited", "VINIR Engineering Limited"]
    assert idx["orphans"] == ["stray-co"], "a DRHP dossier with no filing row is reported, a listed one is not"


def test_vinir_dossier_attaches_to_its_live_filing_despite_the_noisy_row():
    e = js("const i = RV.build(input.c, input.i, input.d); return RV.find(i, {slug: 'vinir-engineering-limited', name: 'VINIR Engineering Limited'})", {"c": COMPANIES, "i": IPOS, "d": DOSSIERS})
    assert e["dossier"]["slug"] == "vinir-engineering-limited"
    assert e["name"] == "VINIR Engineering Limited" and e["noisy"] is False
    assert e["stage"] == "DRHP" and e["primary"] == "DRHP filed" and e["seg"] == "Mainboard"
    assert e["date"] == "2026-10-04" and e["lms"] == ["Pantomath Capital", "Beeline"]
    assert e["doc"]["url"] == PAGE and e["doc"]["pdf"] is False and e["queued"] is True, "a SEBI filing page is not a PDF, but the reader follows it to the PDF, so it is queued"


def test_status_primary_follows_the_latest_stage():
    i = js("const i = RV.build(input.c, input.i, []); return i.list.map(e => [e.name, e.stage, e.primary, e.flags])", {"c": COMPANIES, "i": IPOS})
    got = {n: [s, p] for n, s, p, _ in i}
    assert got["Social Worth Technologies Limited"] == ["DRHP", "SEBI approved"]
    assert got["Atomberg Technologies Limited"] == ["RHP", "RHP filed"]
    assert got["Only On IPO Desk Limited"] == ["RHP", "RHP filed"]


def test_ipo_desk_row_joins_the_filing_and_supplies_size_and_gmp():
    e = js("const i = RV.build(input.c, input.i, []); return i.byKey.get(RV.key('Atomberg Technologies Limited'))", {"c": COMPANIES, "i": IPOS})
    assert e["ipo"]["sz"] == 1234.5 and e["ipo"]["gmp"] == 42 and e["ipo"]["pct"] == 8.4
    assert e["lms"] == ["Axis Capital"], "the Filings row names no manager here, so the IPO Desk fills the blank"
    kept = js("const i = RV.build([Object.assign({}, input.c, {b: ['Own LM']})], input.i, []); return i.list[0].lms", {"c": COMPANIES[3], "i": IPOS})
    assert kept == ["Own LM"], "a manager the filing names is never replaced"


def test_official_link_is_https_only_and_prefers_a_direct_pdf():
    d = js("const i = RV.build(input.c, [], []); return i.byKey.get(RV.key('Atomberg Technologies Limited')).doc", {"c": COMPANIES})
    assert d["url"] == "https://www.sebi.gov.in/ok.pdf" and d["pdf"] is True and d["host"] == "www.sebi.gov.in"
    for bad in ("http://x.com/a.pdf", "javascript:alert(1)", "//evil.com/a.pdf", "", None, 5):
        assert js("return RV.httpsUrl(input)", bad) == ""
    assert js("return RV.docOf([['A', 'http://x.com/a.pdf']], [])") is None


def test_queue_flag_needs_a_document_the_worker_can_open_on_a_host_it_reads():
    q = js("const i = RV.build(input.c, input.i, []); return Object.fromEntries(i.list.map(e => [e.name, e.queued]))", {"c": COMPANIES, "i": IPOS})
    assert q["Social Worth Technologies Limited"] is True and q["Atomberg Technologies Limited"] is True
    assert q["VINIR Engineering Limited"] is True, "its SEBI filing page is followed by the reader to the PDF"
    from radar import research_worker as w
    urls = ["https://nsearchives.nseindia.com/a.pdf", "https://nsearchives.nseindia.com/a.ZIP", "https://www.bsesme.com/x/y.zip", "https://www.sebi.gov.in/filings/public-issues/feb-2025/a_1.html",
            "https://www.sebi.gov.in/enforcement/x.html", "https://www.chittorgarh.com/ipo/x/1/", "https://evil.example.com/a.pdf", "https://nseindia.com.evil.io/a.zip", "http://nsearchives.nseindia.com/a.pdf",
            "https://nsearchives.nseindia.com/a.exe", "https://nsearchives.nseindia.com/a.pdf?x=1", ""]
    assert js("return input.map(u => RV.readable(u))", urls) == [w.doc_kind(u) is not None for u in urls], "the page and the worker must agree on which links can be read"
    assert js("return [RV.workerHost('https://evil.com/nseindia.com/a.pdf'), RV.workerHost('https://www.bseindia.com/a.pdf')]") == [False, True]
    from radar import research_worker as w
    assert list(js("return RV.HOSTS")) == list(w.HOSTS), "the page and the worker must agree on which hosts count"


def test_search_haystack_finds_by_name_sector_manager_and_stage():
    hay = js("const i = RV.build(input.c, input.i, []); return Object.fromEntries(i.list.map(e => [e.name, e.hay]))", {"c": COMPANIES, "i": IPOS})
    v = hay["VINIR Engineering Limited"]
    assert all(t in v for t in ("vinir", "pantomath", "industrial products", "pune", "drhp filed", "mainboard"))


# ------------------------------------------------------------------------------------------ chart shapes on the real VINIR seed ---------------
def test_industry_mix_shares_are_recomputed_and_add_to_100():
    m = js("return RV.mix(input)", block("segments"))
    assert [p["label"] for p in m["periods"]] == ["FY24", "FY25", "FY26"]
    assert len(m["rows"]) == 6
    for j, t in enumerate(m["totals"]):
        assert t == pytest.approx(sum(r["v"][j] for r in m["rows"]), rel=1e-9)
    oil = next(r for r in m["rows"] if "oil" in r["name"].lower())
    assert oil["v"][2] / m["totals"][2] * 100 == pytest.approx(45.9, abs=0.2)


def test_domestic_export_split():
    g = js("return RV.geo(input)", block("geography"))
    assert g["periods"][-1]["label"] == "FY26" and len(g["domestic"]) == 3 and len(g["export"]) == 3
    assert all(isinstance(x, (int, float)) for x in g["domestic"] + g["export"])


def test_customer_concentration_shapes():
    k = js("return RV.concentration(input)", block("customers"))
    assert [p["label"] for p in k["periods"]] == ["FY24", "FY25", "FY26"]
    assert k["top"] and k["largest"] and k["topN"] in (5, 10)


def test_capacity_units_and_utilisation_for_each_unit():
    c = js("return RV.capacity(input)", SEED["research"]["blocks"])
    assert len(c["units"]) >= 3 and c["hasUtil"] is True
    for u in c["units"]:
        assert u["fInst"] is None or u["fInst"] > 0
        for k in ("fUtil", "mUtil"):
            assert u[k] is None or 0 <= u[k] <= 100.0001, u
    assert c["total"] is not None


def test_capex_bars_add_to_the_printed_total_and_flag_condition():
    k = js("return RV.capex(input)", block("objects"))
    assert len(k["items"]) == 7 and k["printed"] == pytest.approx(149.85, abs=0.001)
    assert k["sum"] == pytest.approx(149.90, abs=0.001), "the document's own rows add to 149.90, which the chart says in words"
    assert k["condGroups"] and set(k["condGroups"]) <= {"New", "Second-hand or refurbished"}


def test_peer_overlap_pips():
    rows = js("return RV.overlap(input)", block("peer_matrix"))
    assert len(rows) == 7 and all(r["of"] == 7 and 0 <= r["n"] <= 7 for r in rows)


def test_cards_and_phrases():
    cs = js("return RV.cards(input, 12)", block("products"))
    assert len(cs) == 6 and cs[0]["fields"][0]["label"] == "Components manufactured"
    p = js("return RV.phrases(input, 3)", "a; b; c; d; e")
    assert p == {"shown": ["a", "b", "c"], "more": 2}
    assert js("return RV.cards(input, 2)", block("products")) is None, "too many rows to be cards"


@pytest.mark.parametrize("fn", ["mix", "geo", "concentration", "capex", "overlap"])
def test_a_table_that_does_not_parse_falls_back(fn):
    junk = {"kind": "table", "cols": ["A", "B"], "rows": [["x", "not a number"], ["y", "also not"]]}
    assert js(f"return RV.{fn}(input)", junk) is None
    assert js(f"return RV.{fn}(input)", {"kind": "text", "paras": ["x"]}) is None
    assert js(f"return RV.{fn}(input)", None) is None


def test_numbers_parse_conservatively():
    got = js("return input.map(RV.num)", ["94.009", "45.90%", "1,23,456", "Rs 12.5", "−3.2", "n.a.", "", None, "12 MTPA", "1e3"])
    assert got == [94.009, 45.9, 123456, 12.5, -3.2, None, None, None, None, None]


def test_axis_ticks_include_zero_and_are_round():
    t = js("return RV.ticks(input[0], input[1], 4)", [3.2, 187.6])
    assert t["ticks"][0] == 0 and t["max"] >= 187.6 and 3 <= len(t["ticks"]) <= 7
    for hi in (0.4, 7, 94, 94.009, 187.6, 1234.5):   # no value may stand above the top tick
        r = js("return RV.ticks(0, input, 4)", hi)
        assert r["max"] >= hi and r["ticks"][0] == 0, (hi, r)
    t = js("return RV.ticks(input[0], input[1], 4)", [-4, 20])
    assert t["min"] <= -4 and 0 in t["ticks"]
    assert js("return RV.ticks(0, 0, 4)")["ticks"]
