"""The Research Desk's maths (radar/research_math.js), run in Node exactly as the browser runs it and checked against independent Python arithmetic:
the VINIR ratios and DuPont identity, zero and negative bases printing n.m., the Bank/NBFC guard, peer median and mean, the valuation grid, and the pack
rules (validate and classify) agreeing with radar/research_pack.py on the same packs."""
from __future__ import annotations

import copy
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from radar import research_pack as rp

ROOT = Path(__file__).resolve().parent.parent
MATH = ROOT / "radar" / "research_math.js"
SEED = json.loads((ROOT / "data" / "research" / "vinir-engineering-limited.json").read_text(encoding="utf-8"))
NODE = shutil.which("node") or "/opt/node22/bin/node"

pytestmark = pytest.mark.skipif(not Path(NODE).exists() and not shutil.which("node"), reason="Node is not installed")

HARNESS = """
const fs = require('fs');
const RM = new Function(fs.readFileSync(process.argv[1], 'utf8') + '; return RM;')();
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const fn = new Function('RM', 'input', input.code);
process.stdout.write(JSON.stringify(fn(RM, input.data), (k, v) => (typeof v === 'number' && !Number.isFinite(v) ? '__nonfinite__' : v)));
"""


def js(code: str, data=None):
    r = subprocess.run([NODE, "-e", HARNESS, str(MATH)], input=json.dumps({"code": code, "data": data}), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def row(fin, stmt, k):
    return next(r["v"] for r in fin[stmt] if r.get("k") == k)


def close(a, b, tol=1e-9):
    assert len(a) == len(b), (a, b)
    for x, y in zip(a, b):
        assert (x is None and y is None) or (x is not None and y is not None and abs(x - y) <= tol), (a, b)


FIN = SEED["financials"]


# ---------------------------------------------------------------- VINIR: every ratio against independent arithmetic -------------------------------
def test_vinir_ratios_match_independent_arithmetic():
    M = js("return RM.metrics(input)", FIN)
    rev, pbt, pat = row(FIN, "pl", "rev_ops"), row(FIN, "pl", "pbt"), row(FIN, "pl", "pat")
    fin, dep = row(FIN, "pl", "fin"), row(FIN, "pl", "dep")
    ebitda = [a + b + c for a, b, c in zip(pbt, fin, dep)]
    close(M["ebitda"], ebitda)
    close(M["ebitdaM"], [e / r * 100 for e, r in zip(ebitda, rev)])
    close(M["patM"], [p / r * 100 for p, r in zip(pat, rev)])
    assert [round(x, 2) for x in M["ebitdaM"]] == [22.86, 20.97, 19.38]      # the figures quoted to the desk
    assert [round(x, 2) for x in M["patM"]] == [15.09, 13.07, 11.91]
    ta, cl, nw = row(FIN, "bs", "total_assets"), row(FIN, "bs", "total_cl"), row(FIN, "bs", "total_equity")
    cap = [a - c for a, c in zip(ta, cl)]
    avg = lambda a, i: (a[i] + a[i - 1]) / 2 if i else a[i]
    ebit = [a + b for a, b in zip(pbt, fin)]
    close(M["roce"], [ebit[i] / avg(cap, i) * 100 for i in range(3)])
    close(M["roe"], [pat[i] / avg(nw, i) * 100 for i in range(3)])
    assert [round(x, 2) for x in M["roce"]] == [41.34, 27.22, 22.79] and [round(x, 2) for x in M["roe"]] == [31.25, 20.18, 16.60]
    close(M["de"], [d / n for d, n in zip(row(FIN, "bs", "bor_c"), nw)])
    close(M["cfoPat"], [c / p * 100 for c, p in zip(row(FIN, "cf", "cfo"), pat)])
    rec, inv = row(FIN, "bs", "receivables"), row(FIN, "bs", "inventories")
    pay = [a + b for a, b in zip(row(FIN, "bs", "pay_msme"), row(FIN, "bs", "pay_other"))]
    cogs = [m + i for m, i in zip(row(FIN, "pl", "cogs_materials"), row(FIN, "pl", "inv_change"))]
    close(M["dso"], [avg(rec, i) / rev[i] * 365 for i in range(3)])
    close(M["dio"], [avg(inv, i) / cogs[i] * 365 for i in range(3)])
    close(M["dpo"], [avg(pay, i) / cogs[i] * 365 for i in range(3)])
    close(M["ccc"], [M["dso"][i] + M["dio"][i] - M["dpo"][i] for i in range(3)])
    close(M["revYoy"], [None, (rev[1] / rev[0] - 1) * 100, (rev[2] / rev[1] - 1) * 100])
    assert M["na"]["ccc"] is False and M["entity"] == "corporate"


def test_dupont_reconciles_to_roe_exactly_in_every_period():
    out = js("const M = RM.metrics(input); return {gap: RM.dupontGap(M), dupont: M.dupont, roe: M.roe}", FIN)
    assert out["gap"] < 1e-9
    close(out["dupont"], out["roe"], 1e-9)


def test_vinir_pat_cagr_is_negative_so_peg_is_not_meaningful():
    out = js("const M = RM.metrics(input); return {g: RM.patCagr(M), v: RM.valuationAt(M, {fresh_issue_cr: 184}, 900)}", FIN)
    pat = row(FIN, "pl", "pat")
    assert math.isclose(out["g"], ((pat[2] / pat[0]) ** 0.5 - 1) * 100, rel_tol=1e-12) and round(out["g"], 2) == -16.10
    assert out["v"]["peg"] is None


# ---------------------------------------------------------------- the valuation grid -------------------------------------------------------------
@pytest.mark.parametrize("band", SEED["valuation"]["bands_cr"])
def test_valuation_bands_are_plain_arithmetic_on_the_stated_inputs(band):
    v = SEED["valuation"]
    out = js("const M = RM.metrics(input.fin); return RM.valuationAt(M, input.v, input.b)", {"fin": FIN, "v": v, "b": band})
    pat, rev, nw = row(FIN, "pl", "pat")[-1], row(FIN, "pl", "rev_ops")[-1], row(FIN, "bs", "total_equity")[-1]
    ebitda = row(FIN, "pl", "pbt")[-1] + row(FIN, "pl", "fin")[-1] + row(FIN, "pl", "dep")[-1]
    debt, cash = row(FIN, "bs", "bor_c")[-1], row(FIN, "bs", "cash")[-1] + row(FIN, "bs", "bank_other")[-1]
    ev = band - v["fresh_issue_cr"] + debt - cash
    assert math.isclose(out["ev"], ev) and math.isclose(out["pe"], band / pat) and math.isclose(out["evEbitda"], ev / ebitda)
    assert math.isclose(out["pb"], band / (nw + v["fresh_issue_cr"])) and math.isclose(out["ps"], band / rev)
    assert out["evBasis"] == "net of cash"


def test_price_band_rows_use_floor_and_cap_times_post_issue_shares():
    v = {"fresh_issue_cr": 100, "shares_post_cr": 10, "price_band": {"floor": 90, "cap": 100}}
    rows = js("const M = RM.metrics(input.fin); return RM.priceRows(M, input.v)", {"fin": FIN, "v": v})
    assert [r["label"] for r in rows] == ["Floor price", "Cap price"] and [r["mcap"] for r in rows] == [900, 1000] and [r["price"] for r in rows] == [90, 100]
    assert js("const M = RM.metrics(input.fin); return RM.priceRows(M, {price_band: null, shares_post_cr: 10})", {"fin": FIN}) == []


# ---------------------------------------------------------------- zero, negative and missing bases print n.m. ------------------------------------
def _fin(rev, pat, nw, ta=None, **over):
    n = len(rev)
    ta = ta or [100.0] * n
    f = {"entity": "corporate", "periods": [f"FY{24 + i}" for i in range(n)],
         "pl": [{"k": "rev_ops", "label": "Revenue", "v": rev}, {"k": "pbt", "label": "PBT", "v": pat}, {"k": "fin", "label": "Fin", "v": [1.0] * n}, {"k": "dep", "label": "Dep", "v": [1.0] * n},
                {"k": "tax", "label": "Tax", "v": [0.0] * n}, {"k": "pat", "label": "PAT", "v": pat}],
         "bs": [{"k": "total_assets", "label": "TA", "v": ta}, {"k": "total_equity", "label": "TE", "v": nw}, {"k": "total_el", "label": "TEL", "v": ta}],
         "cf": [{"k": "cfo", "label": "CFO", "v": [5.0] * n}, {"k": "cfi", "label": "CFI", "v": [0.0] * n}, {"k": "cff", "label": "CFF", "v": [0.0] * n}]}
    f.update(over)
    return f


def test_a_zero_revenue_zero_equity_or_negative_profit_never_produces_a_number_or_an_error():
    M = js("return RM.metrics(input)", _fin([0.0, 50.0], [-5.0, 10.0], [0.0, 40.0]))
    assert M["ebitdaM"][0] is None and M["patM"][0] is None, "zero revenue"
    assert M["roe"][0] is None, "zero equity: nothing to divide by"
    assert M["de"][0] is None, "debt to equity on zero equity"
    assert M["dupont"][0] is None and M["lev"][0] is None
    M2 = js("return RM.metrics(input)", _fin([100.0, 120.0], [10.0, 12.0], [-30.0, -20.0]))
    assert M2["roe"] == [None, None] and M2["de"] == [None, None] and M2["lev"] == [None, None], "negative equity is not a base"
    assert math.isclose(M2["patM"][1], 10.0)
    M3 = js("return RM.metrics(input)", _fin([100.0, 120.0], [-10.0, 12.0], [50.0, 60.0]))
    assert js("const M = RM.metrics(input); return RM.patCagr(M)", _fin([100.0, 120.0], [-10.0, 12.0], [50.0, 60.0])) is None, "growth from a loss is not a rate"
    assert M3["patM"][0] == pytest.approx(-10.0)


def test_valuation_with_a_loss_or_no_ebitda_is_n_m_not_negative_or_infinite():
    fin = _fin([100.0, 120.0], [10.0, -12.0], [50.0, 40.0])
    out = js("const M = RM.metrics(input.fin); return RM.valuationAt(M, {}, input.m)", {"fin": fin, "m": 1000})
    assert out["pe"] is None and out["peg"] is None, "a loss has no P/E"
    out0 = js("const M = RM.metrics(input.fin); return RM.valuationAt(M, {}, input.m)", {"fin": _fin([100.0, 120.0], [10.0, 12.0], [50.0, 40.0]), "m": 0})
    assert out0["pe"] is None and out0["pb"] is None and out0["ps"] is None, "a zero market capitalisation is not a price"
    assert js("return [RM.div(5, 0), RM.div(5, -2), RM.div(null, 2), RM.pc(1, 0), RM.cagr(0, 5, 2), RM.cagr(5, -1, 2), RM.cagr(5, 6, 0)]") == [None] * 7


def test_empty_or_partial_statements_do_not_throw():
    for fin in ({}, {"periods": ["FY26"], "pl": [], "bs": [], "cf": []}, {"entity": "corporate", "periods": ["FY25", "FY26"], "pl": [{"k": "rev_ops", "label": "R", "v": [None, 10.0]}]}):
        M = js("return RM.metrics(input)", fin)
        assert "ebitdaM" in M and "dupont" in M
    assert js("const M = RM.metrics({}); return {n: M.n, g: RM.patCagr(M), gap: RM.dupontGap(M)}") == {"n": 0, "g": None, "gap": 0}


# ---------------------------------------------------------------- Bank and NBFC ------------------------------------------------------------------
@pytest.mark.parametrize("entity", ["bank", "nbfc"])
def test_banks_and_nbfcs_have_no_ebitda_roce_or_working_capital_days(entity):
    fin = _fin([900.0, 1000.0], [200.0, 250.0], [800.0, 900.0], entity=entity)
    fin["bs"].append({"k": "receivables", "label": "Receivables", "v": [10.0, 12.0]})
    fin["bs"].append({"k": "inventories", "label": "Inventories", "v": [1.0, 1.0]})
    M = js("return RM.metrics(input)", fin)
    for key in ("ebitdaM", "roce", "cfoEbitda", "dso", "dio", "dpo", "ccc"):
        assert M[key] == [None, None], key
    assert M["na"]["ebitda"] and M["na"]["roce"] and M["na"]["ccc"] and M["na"]["dso"] and M["na"]["cfoEbitda"]
    assert M["roe"][1] is not None and M["patM"][1] is not None, "PAT margin and ROE still apply"
    assert M["na"]["de"] is (entity == "bank"), "a bank's debt to equity is not shown; an NBFC's is"


@pytest.mark.parametrize("entity,defined", [("corporate", True), ("bank", False), ("nbfc", False)])
def test_enterprise_value_and_ev_to_ebitda_exist_only_for_a_corporate(entity, defined):
    """A bank's or NBFC's borrowings are its funding, not financing of operations, so market cap plus debt is not an enterprise value."""
    fin = _fin([900.0, 1000.0], [200.0, 250.0], [800.0, 900.0], entity=entity)
    fin["bs"].append({"k": "bor_c", "label": "Borrowings", "v": [10.0, 10.0]})
    out = js("const M = RM.metrics(input.fin); return RM.valuationAt(M, { fresh_issue_cr: 0 }, input.mcap)", {"fin": fin, "mcap": 5000})
    assert (out["ev"] is not None) is defined and (out["evEbitda"] is not None) is defined
    assert out["pe"] == pytest.approx(5000 / 250.0) and out["pb"] == pytest.approx(5000 / 900.0) and out["ps"] == pytest.approx(5.0), "P/E, P/B and P/S still apply"
    row = {"market_cap_cr": 5000, "pe": 20}
    live = js("const f = RM.metrics(input.fin); return RM.livePeer(input.stock, input.row)", {"fin": fin, "stock": row, "row": {"annual": {"p": ["Mar 2024", "Mar 2025"], "r": {"Sales": [900, 1000], "Net Profit": [200, 250], "Profit before tax": [200, 250]}}, "balance": {"p": ["Mar 2024", "Mar 2025"], "r": {"Equity Capital": [100, 100], "Reserves": [700, 800], "Borrowings": [10, 10], "Total Assets": [100, 100]}}}})
    assert live is not None and live["pe"] == 20


def test_screener_tables_map_to_the_statement_shape_and_detect_the_entity():
    yp = ["Mar 2024", "Mar 2025", "Mar 2026", "TTM"]
    corp = {"annual": {"p": yp, "r": {"Sales": [1, 2, 3, 4], "Operating Profit": [1, 1, 1, 1], "Net Profit": [1, 1, 2, 2]}}, "balance": {"p": yp[:3], "r": {"Equity Capital": [5, 5, 5], "Reserves": [10, 20, 30], "Borrowings": [3, 3, 3], "Total Assets": [30, 40, 50]}}, "cashflow": None}
    f = js("return RM.fromScreener(input)", corp)
    assert f["entity"] == "corporate" and f["periods"] == ["FY24", "FY25", "FY26"], "TTM is not a financial year"
    assert row(f, "bs", "total_equity") == [15, 25, 35]
    bank = {"annual": {"p": yp[:3], "r": {"Revenue": [9, 9, 9], "Financing Profit": [3, 3, 3], "Net Profit": [2, 2, 2]}}, "balance": {"p": yp[:3], "r": {"Deposits": [90, 90, 90], "Borrowing": [5, 5, 5], "Equity Capital": [1, 1, 1], "Reserves": [9, 9, 9], "Total Assets": [100, 100, 100]}}}
    assert js("return RM.fromScreener(input).entity", bank) == "bank"
    nbfc = copy.deepcopy(bank)
    del nbfc["balance"]["r"]["Deposits"]
    assert js("return RM.fromScreener(input).entity", nbfc) == "nbfc"
    assert not any(r["k"] == "ebitda" for r in js("return RM.fromScreener(input)", bank)["pl"]), "no EBITDA line is invented for a bank"
    assert js("return RM.fromScreener(null)", None)["periods"] == []


# ---------------------------------------------------------------- peers -----------------------------------------------------------------------------
def test_peer_median_and_mean_skip_blanks_and_count_what_they_used():
    peers = [{"pe": 10.0}, {"pe": 30.0}, {"pe": None}, {"pe": 20.0, "pb": 2.0}, {"pb": 4.0}]
    s = js("return RM.peerStats(input)", peers)
    assert s["pe"] == {"median": 20.0, "mean": 20.0, "n": 3} and s["pb"] == {"median": 3.0, "mean": 3.0, "n": 2}
    assert s["ev"] == {"median": None, "mean": None, "n": 0}
    assert js("return [RM.median([1, 2, 3, 4]), RM.median([5]), RM.median([]), RM.mean([1, null, 3]), RM.median([null, 'x'])]") == [2.5, 5, None, 2.0, None]


def test_a_live_peer_overrides_the_stored_figure_and_says_which_it_used():
    stored = {"name": "Peer", "ticker": "PEER", "products": "p", "end_markets": ["x"], "figures": {"pe": 11.0, "pb": 2.2, "asof": "FY25", "tag": "[DRHP]"}}
    live = {"pe": 15.0, "pb": None, "asof": "FY26"}
    m = js("return RM.mergePeer(input.s, input.l)", {"s": stored, "l": live})
    assert m["pe"] == 15.0 and m["src"]["pe"] == "live" and m["pb"] == 2.2 and m["src"]["pb"] == "stored" and m["src"]["ev"] is None and m["ev"] is None
    assert m["asof"] == "FY26" and m["tag"] == "[DRHP]"
    assert js("return RM.mergePeer(input, null).pe", {"name": "X"}) is None


def test_live_peer_multiples_come_from_the_stored_market_cap_and_tables():
    yp = ["Mar 2024", "Mar 2025", "Mar 2026"]
    row_ = {"annual": {"p": yp, "r": {"Sales": [100, 120, 150], "Operating Profit": [20, 25, 30], "Interest": [2, 2, 2], "Depreciation": [5, 5, 6], "Profit before tax": [13, 18, 22], "Net Profit": [10, 14, 18]}},
            "balance": {"p": yp, "r": {"Equity Capital": [10] * 3, "Reserves": [40, 55, 70], "Borrowings": [20, 20, 25], "Total Assets": [100, 120, 140]}}}
    stock = {"market_cap_cr": 900.0, "pe": 50.0}
    p = js("return RM.livePeer(input.s, input.r)", {"s": stock, "r": row_})
    assert p["mcap"] == 900.0 and p["pe"] == 50.0 and p["asof"] == "FY26"
    assert math.isclose(p["revenue"], 150) and math.isclose(p["pat_pct"], 12.0) and math.isclose(p["ebitda_pct"], 20.0)
    assert math.isclose(p["ev"], 925.0) and math.isclose(p["ev_ebitda"], 925.0 / 30) and math.isclose(p["pb"], 900 / 80) and math.isclose(p["ps"], 6.0)
    g = ((18 / 10) ** 0.5 - 1) * 100
    assert math.isclose(p["peg"], 50.0 / g)
    # a stored P/E that is zero or missing falls back to market cap over latest profit
    q = js("return RM.livePeer(input.s, input.r)", {"s": {"market_cap_cr": 900.0, "pe": None}, "r": row_})
    assert math.isclose(q["pe"], 900 / 18)
    assert js("return RM.livePeer(input.s, input.r)", {"s": stock, "r": {"annual": None}}) is None


# ---------------------------------------------------------------- the pack rules: the browser's validate and classify agree with Python ----------
def _variants():
    base = copy.deepcopy(SEED)
    yield "seed", base
    v = copy.deepcopy(base); v["slug"] = "Bad Slug"; yield "bad slug", v
    v = copy.deepcopy(base); v["stage"] = "IPO"; yield "bad stage", v
    v = copy.deepcopy(base); v["peers"] = v["peers"][:2]; yield "two peers", v
    v = copy.deepcopy(base); v["research"]["blocks"] = v["research"]["blocks"][:5]; yield "five blocks", v
    v = copy.deepcopy(base); v["research"]["blocks"] = [b for b in v["research"]["blocks"] if b["id"] != "industry"]; yield "no industry", v
    v = copy.deepcopy(base); v["financials"]["bs"] = [r for r in v["financials"]["bs"] if r.get("k") != "total_el"]; yield "no total_el", v
    v = copy.deepcopy(base)
    for r in v["financials"]["bs"]:
        if r.get("k") == "total_el":
            r["v"] = [x * 1.02 for x in r["v"]]
    yield "unbalanced", v
    v = copy.deepcopy(base); v["financials"]["periods"] = ["FY26"]
    for stmt in ("pl", "bs", "cf"):
        for r in v["financials"][stmt]:
            if r.get("v") is not None:
                r["v"] = r["v"][-1:]
    yield "one period", v
    v = copy.deepcopy(base); v["financials"]["pl"][0]["v"] = [1, 2]; yield "ragged row", v
    v = copy.deepcopy(base); v["stage"] = "LISTED"; yield "listed", v
    v = copy.deepcopy(base); v["ticker"] = "bad ticker!"; yield "bad ticker", v
    v = copy.deepcopy(base); v["research"]["blocks"].append(dict(v["research"]["blocks"][0])); yield "duplicate block id", v
    v = copy.deepcopy(base); v["financials"]["entity"] = "insurer"; yield "bad entity", v
    v = copy.deepcopy(base); v["financials"] = {}; yield "no financials", v


@pytest.mark.parametrize("name,pack", list(_variants()), ids=[n for n, _ in _variants()])
def test_the_browsers_pack_checks_agree_with_the_python_ones(name, pack):
    py_bad = rp.validate(pack)
    js_bad = js("return RM.validate(input)", pack)
    assert bool(py_bad) == bool(js_bad), (name, py_bad, js_bad)
    if not py_bad:
        py_tier, py_why = rp.classify(pack)
        js_tier, js_why = js("return RM.classify(input)", pack)
        assert py_tier == js_tier and bool(py_why) == bool(js_why), (name, py_why, js_why)
        assert len(py_why) == len(js_why), (name, py_why, js_why)


def test_the_seed_is_a_complete_dossier_and_each_missing_piece_lowers_it_to_a_dissection():
    assert rp.classify(SEED) == ("COMPLETE_DOSSIER", [])
    assert js("return RM.classify(input)", SEED) == ["COMPLETE_DOSSIER", []]
    for name, pack in _variants():
        if name in ("two peers", "five blocks", "no industry", "no total_el", "unbalanced", "one period", "ragged row"):
            if rp.validate(pack):
                continue
            assert rp.classify(pack)[0] == "DRHP_DISSECTION", name


# ------------------------------------------------------------------------------------------------------------- part-years and the offer's arithmetic ----
PART = {
    "entity": "corporate", "periods": ["FY24", "FY25", "FY26", "Q1 FY26", "Q1 FY27"],
    "pl": [{"k": "rev_ops", "label": "r", "v": [100, 120, 150, 30, 40]}, {"k": "pbt", "label": "p", "v": [10, 12, 15, 3, 5]}, {"k": "fin", "label": "f", "v": [1, 1, 1, 0.2, 0.2]},
           {"k": "dep", "label": "d", "v": [2, 2, 2, 0.5, 0.5]}, {"k": "tax", "label": "t", "v": [2, 3, 4, 1, 1]}, {"k": "pat", "label": "pat", "v": [8, 9, 11, 2, 4]}],
    "bs": [{"k": "total_equity", "label": "e", "v": [50, 59, 70, 72, 75]}, {"k": "total_assets", "label": "a", "v": [100, 120, 140, 141, 150]}, {"k": "total_el", "label": "a", "v": [100, 120, 140, 141, 150]}], "cf": [],
}


def test_a_part_year_is_set_against_the_same_part_of_the_year_before_never_against_a_full_year():
    out = js("const M = RM.metrics(input); return {prior: M.prior, part: M.part, last: M.last, yoy: M.revYoy, roe: M.roe};", PART)
    assert out["prior"] == [-1, 0, 1, -1, 3] and out["part"] == [False, False, False, True, True] and out["last"] == 2
    assert out["yoy"][4] == pytest.approx((40 / 30 - 1) * 100) and out["yoy"][3] is None, "Q1 FY27 against Q1 FY26 (+33.3%), not against FY26"
    assert out["yoy"][2] == pytest.approx((150 / 120 - 1) * 100)
    assert out["roe"][3] is None and out["roe"][4] is None, "a return ratio needs a whole year, so it is left blank for a part-year"


def test_a_column_called_a_full_year_whose_year_end_is_after_the_filing_date_is_a_part_year():
    fin = copy.deepcopy(PART)
    fin["periods"] = ["FY24", "FY25", "FY26", "FY27"]
    for sec in ("pl", "bs"):
        for r in fin[sec]:
            r["v"] = r["v"][:3] + [r["v"][3]]
    asof = "Date.UTC(2026, 11, 10)"
    out = js(f"const M = RM.metrics(input, {asof}); return {{part: M.part, last: M.last, prior: M.prior}};", fin)
    assert out["part"] == [False, False, False, True] and out["last"] == 2 and out["prior"][3] == -1, "FY27 ends on 31 March 2027, after the filing, so it covers part of a year"


def test_growth_and_the_cagr_use_full_years_only():
    out = js("const M = RM.metrics(input); return {cagr: RM.patCagr(M), span: RM.patSpan(M), keep: RM.fullYears(M).periods};", PART)
    assert out["span"]["years"] == 2 and out["cagr"] == pytest.approx(((11 / 8) ** 0.5 - 1) * 100, rel=1e-6)
    assert out["keep"] == ["FY24", "FY25", "FY26"]


OFFER_FULL = {
    "issue": {"fresh": 100, "ofs": 20, "total": 120},
    "uses": [{"item": "Capex", "cls": "capex", "cr": 60, "fy": [["FY27", 40], ["FY28", 20]]}, {"item": "General", "cls": "general", "cr": 15}, {"item": "Issue expenses", "cls": "expenses", "cr": 9}, {"item": "Working capital", "cls": "working_capital", "cr": 16}],
    "sellers": [{"name": "P", "kind": "Promoter", "cr": 20}], "reservation": [{"category": "QIB", "pct": 50}, {"category": "NII", "pct": 15}, {"category": "Retail", "pct": 35}],
    "gcp_limit": "General corporate purposes shall not exceed 25% of the gross proceeds of the issue",
}


def test_an_offer_whose_objects_add_to_the_fresh_issue_matches_on_every_check():
    out = js("const r = RM.offerRecon(input); return {gap: r.gap, ceiling: r.ceiling, checks: r.checks.map(c => [c.id, c.ok])};", OFFER_FULL)
    assert out["gap"] == 0 and out["ceiling"] == 25
    assert out["checks"] == [["split", True], ["objects", True], ["gcp", True], ["expenses", True], ["sellers", True], ["reservation", True], ["schedule", True]]


def test_an_offer_that_lists_only_part_of_the_fresh_issue_says_so_and_names_the_room_general_purposes_could_take():
    harit = {"issue": {"fresh": 70, "ofs": 0, "total": 70}, "uses": [{"item": "Repay loans", "cls": "debt", "cr": 48.78}], "reservation": [{"category": "Market Maker", "pct": 5.02}],
             "gcp_limit": "General Corporate Purposes shall not exceed 15% of the Gross Proceeds of the Issue or ₹10.00 crore, whichever is lesser"}
    out = js("const r = RM.offerRecon(input); const c = Object.fromEntries(r.checks.map(x => [x.id, x])); return {gap: r.gap, ceiling: r.ceiling, ok: Object.fromEntries(r.checks.map(x => [x.id, x.ok])), remain: c.remain && c.remain.data.remain};", harit)
    assert out["gap"] == pytest.approx(21.22) and out["ceiling"] == 10, "15% of 70 is 10.5, the amount is 10.00, and the document says whichever is lesser"
    assert out["ok"]["objects"] is False and out["ok"]["gcp"] is None and out["ok"]["expenses"] is None and out["ok"]["remain"] is False and out["ok"]["reservation"] is False and out["ok"]["split"] is True
    assert out["remain"] == pytest.approx(11.22), "even with general corporate purposes at their ceiling, this much is not matched to anything read"


@pytest.mark.parametrize("text,fresh,exp,want", [
    ("shall not exceed 15% of the gross proceeds or Rs. 10 crore, whichever is higher", 100, None, 15),
    ("shall not exceed 25% of the net proceeds", 100, 8, 23),
    ("shall not exceed 25% of the net proceeds", 100, None, None),
    ("up to ₹ 5.00 crore", 100, None, 5),
    ("", 100, None, None),
])
def test_the_general_purposes_ceiling_is_read_from_the_documents_own_words(text, fresh, exp, want):
    got = js("return RM.gcpCeiling(input.t, input.f, input.e);", {"t": text, "f": fresh, "e": exp})
    assert got == (pytest.approx(want) if want is not None else None)


@pytest.mark.parametrize("name,block,ref,why", [
    ("thousand read as crore", {"issue": {"fresh": 38576.0}, "uses": [{"item": "Working capital", "cls": "working_capital", "cr": 18.56}]}, None, "scale"),
    ("not a rupee amount", {"issue": {"fresh": 27000000.0}, "uses": [{"item": "Capital expenditure", "cls": "capex", "cr": 27500.0}]}, None, "size"),
    ("million read as crore, disagreeing with the filing summary", {"issue": {"fresh": 9250.0, "ofs": 1750.0, "total": 11000.0}, "uses": [{"item": "Capital expenditure", "cls": "capex", "cr": 6642.36}]}, 925.0, "conflict"),
    ("the object list reads as a hundredth of the issue", {"issue": {"fresh": 300.0}, "uses": [{"item": "Repay loans", "cls": "debt", "cr": 10.0}]}, None, "scale"),
])
def test_an_issue_size_in_the_wrong_unit_holds_the_checks_back_instead_of_reporting_a_huge_shortfall(name, block, ref, why):
    out = js("const r = RM.offerRecon(input.b, input.ref); return {doubt: r.doubt, checks: r.checks.length, gap: r.gap, target: r.target};", {"b": block, "ref": ref})
    assert out["doubt"] and out["doubt"]["why"] == why, name
    assert out["checks"] == 0 and out["gap"] is None and out["target"] is None, name


def test_an_issue_that_agrees_with_the_objects_and_the_filing_summary_is_checked_as_before():
    good = {"issue": {"fresh": 70.0, "total": 70.0}, "uses": [{"item": "Repay loans", "cls": "debt", "cr": 48.78}, {"item": "General corporate purposes", "cls": "general", "cr": 10.0}]}
    out = js("const r = RM.offerRecon(input.b, input.ref); return {doubt: r.doubt, gap: r.gap, n: r.checks.length};", {"b": good, "ref": 70.0})
    assert out.get("doubt") is None and out["gap"] == pytest.approx(11.22) and out["n"] >= 3, "a real shortfall is still reported as one"
    near = js("const r = RM.offerRecon(input.b, input.ref); return {doubt: r.doubt};", {"b": good, "ref": 72.0})
    assert near["doubt"] and near["doubt"]["why"] == "conflict", "a filing-summary figure more than 2% away is a disagreement"


_CAT_BLOCKS = [
    {"id": "objects", "kind": "offer", "issue": {"fresh": 100.0, "total": 100.0},
     "uses": [{"item": "Capital expenditure for a new line", "cls": "capex", "cr": 60.0, "fy": [["FY27", 60.0]]},
              {"item": "Repay loans", "cls": "debt", "cr": 25.0},
              {"item": "General corporate purposes", "cls": "general", "cr": 15.0}]},
    {"id": "strategy", "kind": "table", "cols": ["Plan", "What it says"], "rows": [["Add a second line", "Doubles the forging capacity"]]},
    {"id": "risks", "kind": "table", "cols": ["Risk", "Where", "What it means"], "rows": [["Customer dependence", "Business", "Two customers give most of the sales"]]},
    {"id": "litigation", "kind": "table", "cols": ["Party", "Cases", "Amount involved"], "rows": [["Company", 2, "1.5"], ["Promoters", 1, "0.9"]]},
]


def test_the_catalysts_drawn_from_stored_blocks_carry_amounts_dates_and_a_source():
    got = js("return RM.deriveCatalysts(input.b);", {"b": _CAT_BLOCKS})
    assert got["derived"] is True
    pos, neg = got["pos"], got["neg"]
    assert pos[0] == {"when": "From FY27", "event": "Capital expenditure for a new line", "cr": 60.0, "source": "Objects of the offer"}
    assert pos[1]["when"] == "After listing" and pos[1]["cr"] == 25.0, "a use with no year is placed after listing, larger amounts first"
    assert all(p["event"] != "General corporate purposes" for p in pos), "general purposes is not an event"
    assert pos[-1]["when"] == "Not dated" and pos[-1]["source"] == "Plans the document states"
    assert neg[0]["source"] == "Litigation" and neg[0]["cr"] == pytest.approx(2.4) and "3 cases" in neg[0]["event"], "the litigation total comes first"
    assert any(n["source"] == "Risk register" and n["when"] == "Open" for n in neg)
    assert len(pos) <= 5 and len(neg) <= 5


def test_the_catalysts_drawn_from_stored_blocks_skip_the_objects_when_the_issue_size_is_in_doubt():
    bad = [dict(_CAT_BLOCKS[0], issue={"fresh": 38576.0})] + _CAT_BLOCKS[1:]
    got = js("return RM.deriveCatalysts(input.b);", {"b": bad})
    assert all(p["source"] != "Objects of the offer" for p in got["pos"]), "a doubtful issue size never turns into events"


def test_the_catalysts_drawn_from_blocks_with_nothing_usable_are_empty_not_an_error():
    for blocks in ([], None, [{"id": "objects"}], [{"id": "risks", "kind": "table", "rows": "x"}]):
        got = js("return RM.deriveCatalysts(input.b);", {"b": blocks})
        assert got["pos"] == [] and got["neg"] == [] and got["derived"] is True
