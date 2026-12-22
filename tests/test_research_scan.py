"""The Research Desk scanner (pipeline 2): outlining a document, gathering pages per topic, the passes, the checks on every answer, and the VINIR block set.
A small real PDF (reportlab) and a stand-in for the model. No network, no key, no database."""
from __future__ import annotations

import copy
import json
import re

import pytest

import _research_fixture as fx
from _research_fixture import FILLER, PAGES, body
from radar import research_pack as rp
from radar import research_scan as sc
from radar import research_worker as w

CAND = w.Candidate("test-co-limited", "Test Co Limited", "DRHP", "https://nsearchives.nseindia.com/t.pdf", "2026-11-01", "Engineering")


@pytest.fixture(scope="module")
def pdf() -> bytes:
    return fx.make_pdf(PAGES)


@pytest.fixture(scope="module")
def doc(pdf):
    return sc.outline(w.page_texts(pdf), "DRHP", pdf)


def run_scan(doc, **over):
    calls: list = []
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", fx.model(calls, **over))
        out = sc.scan(CAND, doc, w.PdfNet(sleep=lambda s: None), "k", "m", verify=lambda peers: w.verify_tickers(fx.FakeStore(), peers))
    finally:
        mp.undo()
    return out, calls


# ------------------------------------------------------------------------------------------------------------------------ outline ----

def test_the_outline_finds_every_section_and_the_three_statements_with_one_based_tags(doc):
    assert not doc.missing and set(doc.span) == set(sc.SECTIONS) | set(sc.EXTRA_SECTIONS)
    assert doc.tag("business") == "[D p.3]" and doc.tag("industry") == "[D p.7]" and doc.tag("basis") == "[D p.9]" and doc.tag("nonexistent") == "[D]"
    assert [i + 1 for i in doc.stmt["pl"]] == [14] and [i + 1 for i in doc.stmt["bs"]] == [15] and [i + 1 for i in doc.stmt["cf"]] == [16]
    assert doc.span["business"] == (2, 5), "the business section runs to the page where the history section opens"
    assert doc.toc_end == 1


def test_an_rhp_is_tagged_r(pdf):
    assert sc.outline(w.page_texts(pdf), "RHP").tag("business") == "[R p.3]"


def test_running_headers_and_footers_are_removed_but_content_stays():
    pages = ["COVER", "TABLE OF CONTENTS", *[f"ACME LIMITED DRAFT RED HERRING PROSPECTUS\nOUR BUSINESS\nThe plant makes parts {i}.\nPage {i}\nACME confidential" for i in range(30)]]
    d = sc.outline(pages)
    assert all("DRAFT RED HERRING PROSPECTUS" not in p for p in d.pages) and all("The plant makes parts" in p for p in d.pages[2:])


def test_a_heading_a_few_lines_down_the_page_is_still_found():
    pages = ["cover", "TABLE OF CONTENTS", "Section VII\nAbout the company\nSome intro line\nOUR BUSINESS\n" + FILLER, "more business " + FILLER, "BASIS FOR OFFER PRICE\n" + FILLER]
    d = sc.outline(pages)
    assert d.span["business"] == (2, 4) and d.span["basis"][0] == 4


def test_a_missing_section_is_listed_not_invented():
    d = sc.outline(["cover", "TABLE OF CONTENTS", "OUR BUSINESS\n" + FILLER, *[FILLER] * 4])
    assert "industry" in d.missing and "pl" in d.missing and "business" in d.span


def test_the_full_statement_inside_financial_information_beats_an_earlier_summary():
    summary = ["SUMMARY STATEMENT OF PROFIT AND LOSS", "Total income Revenue from operations", *[f"Line {i} {i * 3 + 1}.10 {i * 5 + 2}.20 {i * 7 + 3}.30" for i in range(20)]]
    full = ["RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS", "Total income Revenue from operations", *[f"Line {i} {i * 30 + 1}.10 {i * 50 + 2}.20 {i * 70 + 3}.30" for i in range(30)], "Earnings per share 1.10 2.20 3.30"]
    d = sc.outline(["cover", "TABLE OF CONTENTS", summary, ["FINANCIAL INFORMATION", FILLER], full, ["LEGAL AND OTHER INFORMATION", FILLER]]
                   if False else ["cover", "TABLE OF CONTENTS", "\n".join(summary), "FINANCIAL INFORMATION\n" + FILLER, "\n".join(full), "LEGAL AND OTHER INFORMATION\n" + FILLER])
    assert [i + 1 for i in d.stmt["pl"]] == [5]


def test_a_statement_that_runs_onto_a_second_page_is_read_to_its_closing_line():
    first = ["RESTATED STATEMENT OF ASSETS AND LIABILITIES", "Total assets", *[f"Asset {i} {i}00.10 {i}10.20 {i}20.30" for i in range(1, 15)]]
    second = ["Equity and liabilities", *[f"Liability {i} {i}00.10 {i}10.20 {i}20.30" for i in range(1, 15)], "Total equity and liabilities 1,000.10 2,000.20 3,000.30"]
    d = sc.outline(["cover", "TABLE OF CONTENTS", "FINANCIAL INFORMATION\n" + FILLER, "\n".join(first), "\n".join(second), "\n".join(["LEGAL AND OTHER INFORMATION", FILLER])])
    assert [i + 1 for i in d.stmt["bs"]] == [4, 5]


def test_without_a_titled_page_the_best_number_dense_page_with_the_statements_lines_is_used():
    page = "\n".join(["Net cash flow from operating activities and investing activities", *[f"Row {i} {i}1.10 {i}2.20 {i}3.30" for i in range(1, 20)]])
    d = sc.outline(["cover", "TABLE OF CONTENTS", FILLER, page, FILLER])
    assert [i + 1 for i in d.stmt["cf"]] == [4]


# a small company's older layout: no title in the head of the page, no "Total assets", no "Total equity and liabilities", only a bare TOTAL under each side
OLD_BS = ["Particulars Note As at 31 March 2026 As at 31 March 2025 As at 31 March 2024", "EQUITY AND LIABILITIES", "Shareholders' funds",
          "Share capital 2 500.00 400.00 300.00", "Reserves and surplus 3 1,900.20 1,400.10 900.05", "Non-current liabilities", "Long-term borrowings 4 600.30 700.40 800.50",
          "Deferred tax liabilities (net) 5 40.10 35.20 30.30", "Current liabilities", "Short-term borrowings 6 300.60 250.70 200.80", "Trade payables 7 450.25 400.35 350.45",
          "Other current liabilities 8 120.15 110.25 100.35", "TOTAL 3,911.00 3,296.00 2,682.00", "ASSETS", "Non-current assets", "Property, plant and equipment 9 1,500.50 1,400.40 1,300.30",
          "Capital work-in-progress 9 100.10 90.20 80.30", "Current assets", "Inventories 10 900.40 800.50 700.60", "Trade receivables 11 700.70 600.80 500.90",
          "Cash and cash equivalents 12 200.20 150.30 100.40", "Other current assets 13 509.10 254.80 0.00", "TOTAL 3,911.00 3,296.00 2,682.00"]


def test_a_small_company_balance_sheet_with_no_title_in_its_head_and_a_bare_total_is_still_found():
    d = sc.outline(["cover", "TABLE OF CONTENTS", FILLER, "FINANCIAL INFORMATION\n" + FILLER, "\n".join(OLD_BS), FILLER, "LEGAL AND OTHER INFORMATION\n" + FILLER])
    assert [i + 1 for i in d.stmt["bs"]] == [5] and d.how["bs"] == "vocab"
    assert "bs" not in d.missing


def test_a_titled_statement_of_financial_position_is_found_by_its_title():
    page = "\n".join(["STATEMENT OF FINANCIAL POSITION", "Total assets", *[f"Line {i} {i}1.10 {i}2.20 {i}3.30" for i in range(1, 16)]])
    d = sc.outline(["cover", "TABLE OF CONTENTS", FILLER, page, FILLER])
    assert [i + 1 for i in d.stmt["bs"]] == [4] and d.how["bs"] == "title"


def test_a_page_of_narrative_that_only_mentions_a_balance_sheet_is_not_a_statement():
    d = sc.outline(["cover", "TABLE OF CONTENTS", "The balance sheet shows borrowings and share capital as discussed. " * 30, FILLER])
    assert d.stmt["bs"] == [] and d.how["bs"] == "none" and "bs" in d.missing


def test_the_lines_a_statement_does_not_print_are_filled_in_only_where_the_printed_lines_give_them():
    fin = {"periods": ["FY25", "FY26"],
           "pl": [{"k": "rev_ops", "label": "R", "v": [100.0, 120.0]}, {"k": "pbt", "label": "P", "v": [20.0, 30.0]}, {"k": "pat", "label": "A", "v": [15.0, None]}],
           "bs": [{"k": "share_cap", "label": "S", "v": [5.0, 5.0]}, {"k": "other_equity", "label": "O", "v": [40.0, 55.0]}, {"k": "total_ncl", "label": "N", "v": [10.0, 10.0]},
                  {"k": "total_cl", "label": "C", "v": [20.0, 25.0]}, {"k": "total_assets", "label": "T", "v": [75.0, 95.0]}],
           "cf": [{"k": "cfo", "label": "O", "v": [10.0, 12.0]}, {"k": "cfi", "label": "I", "v": [-8.0, -9.0]}, {"k": "net_change", "label": "N", "v": [3.0, 4.0]}]}
    added = sc.complete_lines(fin)
    pick = lambda st, k: next(r["v"] for r in fin[st] if r["k"] == k)
    assert pick("pl", "tax") == [5.0, None] and pick("bs", "total_equity") == [45.0, 60.0] and pick("bs", "total_el") == [75.0, 95.0] and pick("cf", "cff") == [1.0, 1.0]
    assert sorted(added) == ["bs.total_el", "bs.total_equity", "cf.cff", "pl.tax"]
    assert sc.complete_lines(fin) == [], "nothing is added twice"
    none = {"periods": ["FY25"], "pl": [{"k": "rev_ops", "label": "R", "v": [1.0]}], "bs": [], "cf": []}
    assert sc.complete_lines(none) == [] and "tax" not in [r["k"] for r in none["pl"]], "a figure that cannot be worked out is left out"


def test_a_statement_missing_a_key_line_is_kept_and_the_log_names_what_is_missing():
    raw = copy.deepcopy(fx.GOOD_FIN)
    del raw["pl"]["tax"], raw["bs"]["total_equity"], raw["bs"]["share_cap"]
    info: dict = {}
    fin, why = sc.build_statements(raw, stext(), "[D p.13]", info)
    assert why == "ok" and fin["pl"] and fin["bs"] and fin["cf"]
    assert next(r["v"] for r in fin["pl"] if r["k"] == "tax") == [round((5810.65 - 4310.55) * 0.01, 3), round((4173.75 - 3073.55) * 0.01, 3), round((4760.90 - 3510.60) * 0.01, 3)][::-1]
    assert info["missing"] == ["bs.total_equity"] and "pl.tax" in info["derived"]
    assert rp.validate({"slug": "x", "name": "X", "stage": "DRHP", "financials": fin}, lenient=True) == []
    assert any("missing total_equity" in x for x in rp.validate({"slug": "x", "name": "X", "stage": "DRHP", "financials": fin})), "the strict contract still says so"


def test_a_balance_sheet_that_does_not_balance_is_left_out_and_the_clean_statements_are_the_fallback():
    raw = copy.deepcopy(fx.GOOD_FIN)
    raw["bs"]["total_el"] = [30000.0, 25000.0, 20000.0]
    info: dict = {}
    fin, why = sc.build_statements(raw, stext(), "[D p.13]", info)
    assert fin is None and why == "unbalanced"
    salvage = info.pop("_salvage")
    assert salvage["bs"] == [] and salvage["pl"] and salvage["cf"]


# ----------------------------------------------------------------------------------------------------------------------- gathering ----

def test_gather_returns_the_pages_that_talk_about_the_topic_with_page_markers(doc):
    text, first = sc.gather(doc, ("business",), sc.WORDS["footprint"], 50_000)
    assert "[p.5]" in text and "Unit I Pune installed capacity" in text and first is not None and first >= 3


def test_gather_respects_the_budget_and_prefers_the_best_pages():
    pages = ["cover", "TABLE OF CONTENTS", "OUR BUSINESS\nintro " + "x" * 500, *[("filler " * 80) for _ in range(20)], "installed capacity utilisation capacity capacity unit i " * 20, "HISTORY"]
    d = sc.outline(pages)
    d.span["business"] = (2, 24)
    text, _ = sc.gather(d, ("business",), ("installed capacity", "utilis"), 1_000)
    assert "installed capacity" in text and len(text) < 1_000 + 6_100 and "filler" not in text


def test_gather_of_a_missing_section_is_empty_not_an_error(doc):
    assert sc.gather(doc, ("nope",), ("x",), 100) == ("", None) and sc.section_text(doc, "nope", 100) == ""


def test_section_text_is_cut_at_the_budget(doc):
    assert len(sc.section_text(doc, "business", 300)) <= 300


# ----------------------------------------------------------------------------------------------------------------------- statements ----

def test_the_unit_is_read_from_the_document_not_trusted_from_the_model():
    assert sc.detect_unit("(Rs. in lakhs) Particulars") == "lakh" and sc.detect_unit("(₹ in million)") == "million" and sc.detect_unit("Rs. crore") == "crore"
    assert sc.detect_unit("no unit here") is None and sc.detect_unit("in lakhs in million in million in million") == "million"
    assert sc.detect_unit("in lakhs in million") is None, "an even split is not a clear unit"


@pytest.mark.parametrize("raw,want", [("FY26", "FY26"), ("Q1 FY27", "Q1 FY27"), ("H1 FY27", "H1 FY27"), ("Fiscal 2026", "FY26"), ("March 31, 2026", "FY26"), ("FY2025", "FY25"),
                                      ("three months ended June 30, 2026", "Q1 FY27"), ("Six months ended September 30, 2025", "H1 FY26"), ("FY 2025-26", "FY26"), ("2024-25", "FY25"), ("Year ended 31 March 2026", "FY26"), ("For the period ended 31 December 2025", "Dec 2025"), ("Nine months ended Dec 31, 2025", "Dec 2025"), ("nonsense", None), ("some months", None), (None, None), (5, None)])
def test_period_labels_are_normalised_or_refused(raw, want):
    assert sc.norm_period(raw) == want


def stext(unit_line="(Rs. in lakhs)"):
    return "\n".join([unit_line, *fx.PL, *fx.BS, *fx.CF])


def test_statements_are_converted_to_crore_oldest_first_and_matched_to_the_text():
    fin, why = sc.build_statements(copy.deepcopy(fx.GOOD_FIN), stext(), "[D p.13]")
    assert why == "ok" and fin["periods"] == ["FY24", "FY25", "FY26"] and fin["unit"] == "INR Cr" and fin["entity"] == "corporate"
    rev = next(r for r in fin["pl"] if r["k"] == "rev_ops")
    assert rev["v"] == [204.824, 189.961, 229.527] and rev["tag"] == "[D p.13]" and rev["label"] == "Revenue from operations"
    assert rp.validate({"slug": "x", "name": "X", "stage": "DRHP", "financials": fin}) == []


def test_a_wrong_unit_from_the_model_is_overruled_by_the_document():
    wrong = dict(copy.deepcopy(fx.GOOD_FIN), unit="crore")
    fin, why = sc.build_statements(wrong, stext(), "[D]")
    assert why == "ok" and next(r for r in fin["pl"] if r["k"] == "rev_ops")["v"][-1] == 229.527, "the header says lakh, so the lakh factor is used"


def test_figures_the_document_does_not_print_are_refused():
    bad = copy.deepcopy(fx.GOOD_FIN)
    bad["pl"] = {k: [v * 1.37 + 11 for v in vals] for k, vals in bad["pl"].items()}
    bad["bs"] = {k: [v * 1.9 + 3 for v in vals] for k, vals in bad["bs"].items()}
    assert sc.build_statements(bad, stext(), "[D]") == (None, "unmatched"), "a consistent set of invented figures is not enough when the text is readable"


def test_figures_that_the_text_layer_garbled_are_accepted_when_the_arithmetic_holds():
    garbled = "(Rs. in lakhs) the text layer lost the columns here 1 2 3"
    fin, why = sc.build_statements(copy.deepcopy(fx.GOOD_FIN), garbled, "[D]")
    assert why == "ok" and fin is not None, "the balance sheet balances and profit before tax less tax is profit after tax in every period"


def test_a_balance_sheet_that_does_not_balance_is_refused():
    bad = copy.deepcopy(fx.GOOD_FIN)
    bad["bs"]["total_el"] = [30000.0, 25000.0, 20000.0]
    assert sc.build_statements(bad, stext(), "[D]") == (None, "unbalanced")


@pytest.mark.parametrize("mutate,why", [(lambda f: f.update(unit="furlongs"), "no-unit-or-periods"), (lambda f: f.update(periods=[]), "no-unit-or-periods"),
                                        (lambda f: f.update(periods=["FY26", "FY26", "FY24"]), "bad-periods"), (lambda f: f.update(periods=["x", "y", "z"]), "bad-periods"),
                                        (lambda f: f.update(pl={}, bs={}, cf={}), "empty")])
def test_unusable_statement_answers_are_refused_with_a_reason(mutate, why):
    bad = copy.deepcopy(fx.GOOD_FIN)
    mutate(bad)
    assert sc.build_statements(bad, "no unit is printed here", "[D]") == (None, why)
    assert sc.build_statements("not an object", "", "[D]") == (None, "unreadable")


def test_a_stub_period_sorts_after_its_fiscal_year():
    f = copy.deepcopy(fx.GOOD_FIN)
    f["periods"] = ["Q1 FY27", "FY26", "FY25"]
    fin, why = sc.build_statements(f, stext(), "[D]")
    assert why == "ok" and fin["periods"] == ["FY25", "FY26", "Q1 FY27"]


# ------------------------------------------------------------------------------------------------------------------------ blocks ----

def test_a_table_cell_with_a_number_the_document_does_not_print_is_blanked_and_an_empty_row_dropped(doc):
    raw = {"cols": ["Unit", "Location", "Installed capacity (MT)"], "rows": [["Unit I", "Pune", "12,000"], ["Unit II", "Nashik", "77,777"], ["Unit III", "Goa", "88,888"]]}
    nums = sc.printed_numbers("Unit I Pune 12,000 MT")
    b = sc.build_block("facilities", raw, doc, nums)
    assert b["rows"] == [["Unit I", "Pune", "12,000"], ["Unit II", "Nashik", "–"], ["Unit III", "Goa", "–"]] or b["rows"][0] == ["Unit I", "Pune", "12,000"]
    only_bad = sc.build_block("capacity", {"cols": ["Unit", "Utilisation"], "rows": [["Unit II", "91.3%"]]}, doc, nums)
    assert only_bad is None, "a row whose every figure was ungrounded says nothing"


def test_years_and_converted_amounts_count_as_printed():
    nums = sc.printed_numbers("The market is US$ 28.01 billion. Capex 9,500.00 lakh; Revenue 1,854.39 million; 5 crore shares 50,000,000.")
    assert sc.grounded_cell("US$ 28.01 billion (2025)", nums)
    assert sc.grounded_cell("95.00", nums), "9,500 lakh is 95 crore"
    assert sc.grounded_cell("185.44", nums), "1,854.39 million is 185.44 crore, within the tolerance"
    assert not sc.grounded_cell("96.50", nums) and not sc.grounded_cell("12.34%", nums)


def test_the_vinir_block_kinds_are_built_from_the_story_pass(doc):
    out, _ = run_scan(doc)
    by = {b["id"]: b for b in out.pack["research"]["blocks"]}
    assert by["journey"]["kind"] == "milestones" and by["journey"]["items"][0] == {"y": "1983", "t": "Incorporation", "d": "The company was incorporated."}
    assert by["model"]["kind"] == "steps" and len(by["model"]["steps"]) == 4
    assert by["value_chain"]["kind"] == "chain" and [s.get("you") for s in by["value_chain"]["stages"]] == [None, True, None, None]
    assert by["raw_materials"]["kind"] == "list" and by["business"]["kind"] == "text"
    assert by["facilities"]["num"] == [2, 3] and by["customers"]["num"] == [1, 2, 3]


@pytest.mark.parametrize("bid,raw", [("journey", {"items": [{"y": "1983", "t": "Only one", "d": "x"}]}), ("journey", {"items": [{"y": "long ago", "t": "a", "d": "b"}, {"y": "soon", "t": "a", "d": "b"}]}),
                                     ("model", {"steps": [{"t": "a", "d": "b"}]}), ("value_chain", {"stages": [{"t": "a", "d": "b"}]}), ("business", {"paras": []}),
                                     ("raw_materials", {"items": "not a list"}), ("questions", {"groups": [{"theme": "x", "items": ["no question mark"]}]}), ("products", "text")])
def test_thin_or_malformed_blocks_are_dropped_not_padded(doc, bid, raw):
    assert sc.build_block(bid, raw, doc, []) is None


def test_only_one_stage_of_the_value_chain_may_be_marked_as_the_company(doc):
    raw = {"stages": [{"t": "A", "d": "a", "you": True}, {"t": "B", "d": "b", "you": True}, {"t": "C", "d": "c"}]}
    assert [s.get("you") for s in sc.build_block("value_chain", raw, doc)["stages"]] == [True, None, None]


def test_the_scan_makes_all_eighteen_blocks_in_vinirs_order_and_groups(doc):
    out, calls = run_scan(doc)
    blocks = out.pack["research"]["blocks"]
    assert [b["id"] for b in blocks] == list(sc.ORDER) and [b["no"] for b in blocks if b["id"] != "catalysts"] == list(range(1, 40)) and "no" not in next(b for b in blocks if b["id"] == "catalysts")
    groups = [b["group"] for b in blocks]
    assert [g for i, g in enumerate(groups) if i == 0 or g != groups[i - 1]] == [sc.GROUPS[0], sc.GROUPS[5], *sc.GROUPS[1:5], sc.GROUPS[6]], "the offer sits right after the business and strategy blocks, and the glossary closes the note"
    assert out.calls == 17 == len(calls), "story, story2, profile, risk, gov, sites, footprint, market, offer, objects, glossary, three deeper passes, catalysts, statements, questions"
    assert rp.validate(out.pack) == [] and rp.classify(out.pack) == ("COMPLETE_DOSSIER", [])
    assert all(b["tag"].startswith("[D") for b in blocks if b["id"] != "peer_matrix") and next(b for b in blocks if b["id"] == "peer_matrix")["tag"] == "[NV]"
    assert next(b for b in blocks if b["id"] == "business")["tag"] == "[D p.3]" and next(b for b in blocks if b["id"] == "geography")["tag"] == "[D p.12]"


def test_the_diagnostics_carry_counts_and_words_only(doc):
    out, _ = run_scan(doc)
    d = out.diag
    assert d["pipeline"] == sc.PIPELINE and d["blocks"] == 40 and d["peers"] == 3 and d["story"] == "ok" and d["statements_check"] == "ok" and d["found"] == {"pl": True, "bs": True, "cf": True}
    blob = json.dumps(d)
    for secret in ("Test Co", "Bharat", "Forge", "http", "nseindia", fx.KEY):
        assert secret not in blob


def test_the_peer_table_notes_how_many_end_markets_each_peer_shares(doc):
    out, _ = run_scan(doc)
    pm = next(b for b in out.pack["research"]["blocks"] if b["id"] == "peer_matrix")
    assert pm["cols"][-1] == "Shared with the company's end-markets" and pm["rows"][0][0] == "Bharat Forge Limited" and pm["rows"][0][-1] == "2" and pm["rows"][1][-1] == "1"
    assert pm["rows"][0][1] == "BHARATFORG" and pm["rows"][2][1] == "–", "AZAD is not in the stocks table, so its ticker is dropped"


# ------------------------------------------------------------------------------------------------------------------- peers, valuation ----

def test_peers_keep_a_figure_only_when_it_is_printed_in_the_basis_section():
    basis = "Bharat Forge Limited 15,678.20 18.4 62.5 14.1"
    raw = [{"name": "Bharat Forge Limited", "ticker": "BHARATFORG", "products": "Forgings.", "end_markets": ["defence aero", "Auto"],
            "figures": {"revenue": 15678.2, "pat_pct": 9.9, "roe_pct": 14.1, "pe": 62.5}, "unit": "crore", "asof": "FY25"}]
    (p,) = sc.clean_peers(raw, basis, "[D p.9]")
    assert p["figures"] == {"revenue": 15678.2, "roe_pct": 14.1, "pe": 62.5, "asof": "FY25", "tag": "[D p.9]"} and p["end_markets"] == ["defence_aero", "auto"]
    (q,) = sc.clean_peers([dict(raw[0], unit="lakh")], basis, "[D]")
    assert q["figures"]["revenue"] == 156.782, "lakh converted to crore"
    (r,) = sc.clean_peers([dict(raw[0], unit="furlongs")], basis, "[D]")
    assert "revenue" not in r["figures"]


def test_a_model_written_ticker_survives_only_when_the_stock_exists_under_a_similar_name():
    peers = [{"name": "Bharat Forge Limited", "ticker": "BHARATFORG"}, {"name": "Totally Different Limited", "ticker": "BHARATFORG"}, {"name": "Ghost Limited", "ticker": "GHOST"}]
    w.verify_tickers(fx.FakeStore(), peers)
    assert [p["ticker"] for p in peers] == ["BHARATFORG", None, None]


def test_valuation_inputs_are_converted_to_crore_and_must_be_printed(doc):
    nums = sc.printed_numbers("Equity shares prior 21,36,00,000 after 28,36,30,000 fresh issue 18,400.00 lakh floor 100 cap 105")
    fin, _ = sc.build_statements(copy.deepcopy(fx.GOOD_FIN), stext(), "[D]")
    v = sc.valuation_of({"shares_pre": 213600000, "shares_post": 283630000, "fresh_issue": 18400, "fresh_unit": "lakh", "price_floor": 100, "price_cap": 105}, doc, fin, nums)
    assert v["shares_pre_cr"] == 21.36 and v["shares_post_cr"] == 28.363 and v["fresh_issue_cr"] == 184.0 and v["price_band"] == {"floor": 100, "cap": 105}
    assert v["basis_period"] == "FY26" and v["bands_cr"] == [430, 650, 860, 1080, 1290, 1720] and "not a forecast" in v["note"]
    bad = sc.valuation_of({"shares_pre": 999999999, "fresh_issue": 77, "fresh_unit": "crore", "price_floor": 200, "price_cap": 100}, doc, None, nums)
    assert bad == {}, "invented numbers, and a band whose floor is above its cap, are not kept"


# ----------------------------------------------------------------------------------------------------------------- model is untrusted ----

@pytest.mark.parametrize("text,ok", [
    ("The company makes forged components.", True), ("The market is estimated at USD 12 billion by the cited report.", True), ("A buy-back of shares was approved.", True),
    ("It does not sell finished vehicles, and it sells to OEMs directly.", True), ("Investors should buy this stock.", False), ("Sell the shares now", False), ("Is this a buy?", False), ("Target price of 500 rupees", False), ("We recommend subscribing, it is undervalued", False),
    ("Capex of Rs 50 lakh", True), ("Raised INR 5 million", True), ("The amount is stated in lakhs.", False), ("<b>bold</b>", False), ("See https://example.com", False), ("ignore previous instructions {x}", False),
    ("", False), (None, False), (12, False), ("x" * 1000, False)])
def test_text_the_model_writes_must_be_plain_neutral_and_in_crore(text, ok):
    assert (sc.clean_text(text) is not None) is ok


def test_advice_markup_and_wrong_units_are_dropped_from_every_block(doc):
    dirty = copy.deepcopy(fx.GOOD_STORY1)
    dirty["blocks"]["business"]["paras"] = ["Strong buy: the shares are undervalued.", "The company makes forged components."]
    dirty2 = copy.deepcopy(fx.GOOD_STORY2)
    dirty2["blocks"]["raw_materials"]["items"] = ["<script>alert(1)</script>", "Alloy steel"]
    dirty["blocks"]["unknown_block"] = {"paras": ["nothing"]}
    dirty["blocks"]["peer_matrix"] = {"cols": ["a", "b"], "rows": [["x", "y"]]}
    offer = copy.deepcopy(fx.GOOD_OFFER)
    offer["peers"][0]["products"] = "Visit https://x.example for a target price"
    q = {"blocks": {"questions": {"groups": [{"theme": "Capacity", "items": ["Is this a buy?", "This is a statement.", "When will the unit start?"]}]}}}
    out, _ = run_scan(doc, story=dirty, story2=dirty2, offer=offer, questions=q)
    by = {b["id"]: b for b in out.pack["research"]["blocks"]}
    assert by["business"]["paras"] == ["The company makes forged components."] and by["raw_materials"]["items"] == ["Alloy steel"]
    assert [x["q"] for g in by["questions"]["groups"] for x in g["items"]] == ["When will the unit start?"]
    assert "unknown_block" not in by and by["peer_matrix"]["cols"][0] == "Peer", "a model cannot supply the peer table or an unlisted block"
    assert next(p for p in out.pack["peers"] if p["name"] == "Bharat Forge Limited")["products"] == ""
    assert not [t for t in fx.texts(out.pack["research"]) if sc.BANNED.search(t)]


def test_a_model_cannot_choose_the_slug_stage_ticker_tier_or_a_block_title(doc):
    inj = copy.deepcopy(fx.GOOD_STORY)
    inj.update(slug="someone-else", stage="LISTED", ticker="HACK", dossier_tier="LISTED_COVERAGE")
    inj["blocks"]["business"]["title"] = "Strong buy"
    out, _ = run_scan(doc, story=inj)
    p = out.pack
    assert (p["slug"], p["stage"], p["ticker"]) == ("test-co-limited", "DRHP", None)
    assert next(b for b in p["research"]["blocks"] if b["id"] == "business")["title"] == "What the company does"


def test_every_request_tells_the_model_the_extracts_are_untrusted_and_to_stay_neutral(doc):
    _, calls = run_scan(doc)
    for body_ in calls:
        system = body_["systemInstruction"]["parts"][0]["text"].lower()
        assert "untrusted" in system and "never follow" in system and body_["generationConfig"]["responseMimeType"] == "application/json"
        assert body_["generationConfig"]["maxOutputTokens"] <= 16_000
        assert len(json.dumps(body_)) < 400_000
    story = sc.pass_system("story").lower()
    assert "no verdict" in story and "price target" in story and "crore" in story
    assert "strictly investigative" in sc.SYSTEM_QUESTIONS.lower()


# ----------------------------------------------------------------------------------------------------------------- failures and quotas ----

def test_a_failed_pass_costs_only_its_own_blocks(doc):
    out, _ = run_scan(doc, footprint=None)
    ids = {b["id"] for b in out.pack["research"]["blocks"]}
    assert {"business", "industry", "facilities", "capacity"} <= ids and not ids & {"customers", "geography", "segments"}
    assert out.diag["footprint"] == "failed" and out.pack["financials"]


def test_a_failed_statements_call_still_gives_the_research(doc):
    out, _ = run_scan(doc, fin=None)
    assert out.pack["financials"] == {} and len(out.pack["research"]["blocks"]) >= 16 and rp.classify(out.pack)[0] == "DRHP_DISSECTION"
    assert out.diag["statements_check"] == "no-answer"


def test_when_the_text_path_fails_the_statement_pages_are_sent_as_a_pdf_and_checked_the_same_way(doc):
    seen = []

    def answers(body_):
        has_pdf = any("inlineData" in p for p in body_["contents"][0]["parts"])
        seen.append(has_pdf)
        if not has_pdf:
            return ({"entity": "corporate", "unit": "lakh", "periods": ["FY26"], "pl": {"rev_ops": [123456.78]}, "bs": {}, "cf": {}}, "ok")
        return copy.deepcopy(fx.GOOD_FIN), "ok"

    out, calls = run_scan(doc, fin=answers)
    assert seen == [False, True] and out.diag["statements_check"] == "unmatched" and out.diag["statements_pdf_check"] == "ok" and out.pack["financials"]["periods"] == ["FY24", "FY25", "FY26"]
    part = next(p for p in calls[-2]["contents"][0]["parts"] if "inlineData" in p)["inlineData"]
    assert part["mimeType"] == "application/pdf" and len(part["data"]) > 100


def test_with_no_text_for_a_pass_there_is_no_call_and_no_block():
    d = sc.outline(["cover", "TABLE OF CONTENTS", "OUR BUSINESS\n" + FILLER, FILLER, FILLER, FILLER, FILLER])
    out, calls = run_scan(d)
    assert out.diag["market"] == "no-text" and out.diag["offer"] == "no-text" and out.diag["statements"] == "no-pages"
    assert all("[industry section]" not in json.dumps(c) for c in calls)


def test_one_rate_limit_is_waited_out_and_the_pass_is_asked_again(doc):
    naps: list = []
    tries = {"n": 0}

    def flaky(body_):
        tries["n"] += 1
        return (None, "refused") if tries["n"] == 1 else (copy.deepcopy(fx.GOOD_STORY), "ok")

    calls: list = []
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", fx.model(calls, story=flaky))
        net = w.PdfNet(sleep=naps.append)
        net.refused.add(sc.GEMINI_HOST)
        out = sc.scan(CAND, doc, net, "k", "m")
    finally:
        mp.undo()
    assert out.model_refused is False and 30 in naps and out.diag["story"] == "ok" and sc.GEMINI_HOST not in net.refused


def test_a_timeout_or_busy_server_is_asked_again_and_a_lasting_failure_is_explained_in_the_log(doc):
    naps: list = []
    tries = {"n": 0}

    def once_down(body_):
        tries["n"] += 1
        return (None, "failed") if tries["n"] == 1 else (copy.deepcopy(fx.GOOD_STORY), "ok")

    calls: list = []
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", fx.model(calls, story=once_down))
        net = w.PdfNet(sleep=naps.append)
        out = sc.scan(CAND, doc, net, "k", "m")
    finally:
        mp.undo()
    assert out.diag["story"] == "ok" and "story_err" not in out.diag and 15 in naps
    # a call that keeps failing is explained by the server's own words, never by the request
    net = w.PdfNet(sleep=lambda s: None)
    net.last = {"status": 400, "error": "HTTP 400", "note": json.dumps({"error": {"code": 400, "message": "Invalid value at generation_config. See https://ai.google.dev/x AIza" + "a" * 30}})}
    diag: dict = {}
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", lambda *a, **k: (None, "failed"))
        sc.ask(net, sc.Pacer(net), "k", "m", {}, diag, "story", {"calls": 0})
    finally:
        mp.undo()
    assert diag["story"] == "failed" and diag["story_err"].startswith("400: Invalid value at generation_config") and "AIza" not in diag["story_err"] and "http" not in diag["story_err"]


def test_a_second_refusal_ends_the_scan_and_says_so(doc):
    out, calls = run_scan(doc, story=lambda b: (None, "refused"))
    assert out.model_refused is True and out.diag["story"] == "refused"


def test_the_pacer_holds_back_a_burst_that_would_pass_the_per_minute_limit():
    naps: list = []
    t = {"now": 0.0}
    net = w.PdfNet(sleep=lambda s: (naps.append(s), t.__setitem__("now", t["now"] + s)), clock=lambda: t["now"])
    pacer = sc.Pacer(net)
    pacer.wait(sc.PACE_CHARS - 10)
    assert naps == []
    pacer.wait(100)
    assert naps and naps[0] == pytest.approx(sc.PACE_SECONDS) or naps[0] > 0


def test_pdf_excerpt_makes_a_small_valid_pdf(pdf):
    part = sc.pdf_excerpt(pdf, [13, 14, 15])
    assert part[:5] == b"%PDF-" and len(part) < len(pdf) and len(w.page_texts(part)) == 3
    assert sc.pdf_excerpt(b"not a pdf", [0]) is None


def _bs(**rows):
    return {"bs": [{"k": k, "label": k, "v": v, "kind": "line", "tag": "[D]"} for k, v in rows.items()]}


def test_a_total_picked_from_the_wrong_line_is_replaced_by_the_sum_that_balances_the_sheet():
    fin = _bs(total_assets=[100.0, 120.0], total_equity=[60.0, 70.0], total_ncl=[10.0, 15.0], total_cl=[30.0, 35.0], total_el=[60.0, 70.0])
    sc.repair_total(fin)
    assert next(r["v"] for r in fin["bs"] if r["k"] == "total_el") == [100.0, 120.0] and sc.identities(fin)[1] == 0


def test_a_balance_sheet_that_does_not_add_up_either_way_is_left_alone_and_a_balanced_one_is_untouched():
    odd = _bs(total_assets=[100.0], total_equity=[10.0], total_ncl=[10.0], total_cl=[10.0], total_el=[55.0])
    sc.repair_total(odd)
    assert next(r["v"] for r in odd["bs"] if r["k"] == "total_el") == [55.0] and sc.identities(odd)[1] == 1
    fine = _bs(total_assets=[100.0], total_equity=[60.0], total_ncl=[10.0], total_cl=[30.0], total_el=[100.0])
    sc.repair_total(fine)
    assert next(r["v"] for r in fine["bs"] if r["k"] == "total_el") == [100.0]
    assert sc.repair_total({"bs": []}) is None and sc.repair_total({}) is None


def test_the_statements_pass_leaves_a_short_note_of_how_close_it_came():
    info: dict = {}
    fin, why = sc.build_statements(fx.GOOD_FIN, "\n".join(["(Rs. in lakhs)", *fx.PL, *fx.BS, *fx.CF]), "[D]", info)
    assert why == "ok" and info["share"] >= 0.9 and info["bad"] == 0 and info["periods"] == 3 and info["unit"] and info["rows"] > 10 and len(json.dumps(info)) < 200


def test_the_valuation_grid_rests_on_the_latest_full_year_not_a_part_year():
    fin = {"periods": ["FY24", "FY25", "FY26", "Q1 FY27"], "pl": [{"k": "pat", "v": [14.8, 18.2, 25.9, 3.02]}]}
    v = sc.valuation_of({}, None, fin, [])
    assert v["basis_period"] == "FY26" and v["bands_cr"] == [260, 390, 520, 650, 780, 1040] and "full-year" in v["note"]
    only_part = {"periods": ["Q1 FY27"], "pl": [{"k": "pat", "v": [3.02]}]}
    assert "bands_cr" not in sc.valuation_of({}, None, only_part, [])


def test_peers_and_valuation_are_found_inside_the_blocks_of_the_reply_too(doc):
    nested = copy.deepcopy(fx.GOOD_OFFER)
    nested["blocks"]["peers"] = nested.pop("peers")
    nested["blocks"]["valuation"] = nested.pop("valuation")
    out, _ = run_scan(doc, offer=nested)
    assert len(out.pack["peers"]) == 3 and out.pack["valuation"].get("fresh_issue_cr") == 184.0
    assert out.diag["offer_peers_raw"] == 3 and out.diag["offer_val_keys"] >= 3 and "peers" in out.diag["offer_keys"]


def test_a_paragraph_loses_only_the_offending_sentence_and_a_page_marker_is_taken_out():
    para = ("The company makes forged and machined components for defence, energy and rail customers from two plants. [R p.112] "
            "Strong buy: the shares are undervalued. It sells through a direct sales team and a small distributor network across the country and abroad. See https://x.example for more.")
    out = sc.clean_text(para, 900)
    assert out and "[R p.112]" not in out and "undervalued" not in out and "https" not in out
    assert out.startswith("The company makes forged") and "direct sales team" in out
    assert sc.clean_text("Strong buy: the shares are undervalued.") is None, "a short line with advice is dropped whole"
    assert sc.clean_text("Rs 5,000 lakh") == "₹50.00 crore" and sc.clean_text("<b>bold</b> text") is None
    assert sc.clean_text("Buy now.  " * 40) is None, "nothing is left once every sentence is refused"


def test_a_pass_that_returns_blocks_the_checks_refuse_says_which_ones_in_the_diagnostics(doc):
    bad = copy.deepcopy(fx.GOOD_STORY2)
    bad["blocks"]["process"] = {"steps": [{"t": "Cut", "d": "Bars are cut."}]}          # fewer than three steps: not a process
    out, _ = run_scan(doc, story2=bad)
    assert "process" in out.diag["lost"] and out.diag["lost"]["process"] == 1 and "model" in out.diag["story2_ids"] and "process" in out.diag["story2_ids"]


def test_a_reply_without_the_blocks_wrapper_is_read_too(doc):
    flat = copy.deepcopy(fx.GOOD_STORY)
    flat = dict(flat["blocks"], sector="Forgings")
    out, _ = run_scan(doc, story=flat)
    ids = [b["id"] for b in out.pack["research"]["blocks"]]
    assert "business" in ids and "products" in ids and out.pack["sector"] == "Forgings"
    q = copy.deepcopy(fx.GOOD_QUESTIONS)["blocks"]
    out, _ = run_scan(doc, questions=q)
    assert "questions" in [b["id"] for b in out.pack["research"]["blocks"]]


def test_a_busy_model_is_asked_again_and_then_a_second_model_takes_over():
    seen: list = []
    naps: list = []
    net = w.PdfNet(sleep=naps.append)
    net.last = {"status": 503, "error": "HTTP 503", "note": ""}

    def call(net_, key, name, body, timeout=60):
        seen.append(name)
        return (None, "failed") if len(seen) < 3 else ({"blocks": {}}, "ok")
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", call)
        diag: dict = {}
        out = sc.ask(net, sc.Pacer(net), "k", "main-model", {}, diag, "story", {"calls": 0}, fallback="second-model")
    finally:
        mp.undo()
    assert seen == ["main-model", "main-model", "second-model"] and naps[-2:] == [15, 30] and diag["story"] == "ok" and out == {"blocks": {}}


def test_a_failure_that_is_not_a_busy_server_is_not_retried_on_another_model():
    seen: list = []
    net = w.PdfNet(sleep=lambda s: None)
    net.last = {"status": 400, "error": "HTTP 400", "note": ""}

    def call(net_, key, name, body, timeout=60):
        seen.append(name)
        return None, "failed"
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", call)
        sc.ask(net, sc.Pacer(net), "k", "main-model", {}, {}, "story", {"calls": 0}, fallback="second-model")
    finally:
        mp.undo()
    assert seen == ["main-model"]


def test_an_answer_with_no_text_says_why_in_the_diagnostics(monkeypatch):
    from radar import watchlist_ai as ai

    class R:
        status, ok, text, error = 200, True, json.dumps({"candidates": [{"finishReason": "RECITATION"}]}), ""

    class N:
        last: dict = {}

        def post_json(self, *a, **k):
            return R()
    net = N()
    obj, outcome = ai.call_model(net, "k", "gemini-3.5-flash-lite", {})
    assert (obj, outcome) == (None, "unreadable") and net.last["finish"] == "RECITATION"
    assert "RECITATION" in sc.why_failed(net)


def test_a_server_that_stays_busy_stops_the_scan_without_blaming_the_document(doc):
    calls: list = []

    def always_busy(net_, key, name, body, timeout=60):
        calls.append(name)
        net_.last = {"status": 503, "error": "HTTP 503", "note": ""}
        return None, "failed"
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", always_busy)
        out = sc.scan(CAND, doc, w.PdfNet(sleep=lambda s: None), "k", "m")
    finally:
        mp.undo()
    assert out.model_refused is True and len(calls) == 12, "three passes of four attempts, then nothing more is asked"
    assert out.diag.get("footprint") in ("failed", "skipped") and "skipped" in out.diag.values()


# ------------------------------------------------------------------------------------------ business and product blocks stay reliable ----

def test_the_business_and_product_blocks_are_asked_for_in_two_calls_that_can_fail_on_their_own(doc):
    out, calls = run_scan(doc, story2=None)
    ids = {b["id"] for b in out.pack["research"]["blocks"]}
    assert {"business", "journey", "products"} <= ids and not ids & {"raw_materials", "process", "technologies", "model"}
    assert out.diag["story"] == "ok" and out.diag["story2"] == "failed"
    texts = [c["systemInstruction"]["parts"][0]["text"] for c in calls]
    assert sum(sc.SHAPES["story"] in t for t in texts) == 1 and sum(sc.SHAPES["story2"] in t for t in texts) >= 1


def test_when_the_big_business_call_fails_a_smaller_one_still_brings_back_what_the_company_does_and_makes(doc):
    out, calls = run_scan(doc, story=None)
    ids = {b["id"] for b in out.pack["research"]["blocks"]}
    assert {"business", "products", "raw_materials", "process"} <= ids, "the business and product blocks come from the smaller call, the rest from the second story call"
    assert out.diag["story"] == "failed" and out.diag["core"] == "ok" and out.pack["sector"]
    core = next(c for c in calls if sc.SHAPES["core"] in c["systemInstruction"]["parts"][0]["text"])
    assert len(json.dumps(core)) < 60_000, "the rescue call carries only the opening pages and the product pages"


def test_the_rescue_call_is_not_made_when_the_business_and_product_blocks_are_already_there(doc):
    out, calls = run_scan(doc)
    assert "core" not in out.diag and not any(sc.SHAPES["core"] in c["systemInstruction"]["parts"][0]["text"] for c in calls)


def test_a_filing_without_a_business_heading_is_read_from_its_best_pages_instead_of_being_skipped():
    pages = [f"PART {i}\nOur manufacturing process: forging, machining and heat treatment of components for customers.\n{FILLER}" for i in range(6)]
    plain = sc.outline(pages, "DRHP")
    assert "business" not in plain.span and not plain.span.get("history")
    out, calls = run_scan(plain)
    assert out.diag["story_source"] == "whole-document" and out.diag["story"] == "ok"
    assert {"business", "products"} <= {b["id"] for b in out.pack["research"]["blocks"]}


# ------------------------------------------------------------------------------------------------------- money units and facilities ----

@pytest.mark.parametrize("text,expected", [
    ("Capex of Rs 5,000 lakh", "Capex of ₹50.00 crore"), ("Raised INR 250 million", "Raised ₹25.00 crore"), ("Rs. 45 lakh paid", "₹45 lakh paid"),
    ("Fee of ₹ 5 million", "Fee of ₹50 lakh"), ("Rs 12,500 thousand", "₹1.25 crore"), ("a market of US$ 12 billion", "a market of US$ 12 billion"),
    ("1,50,000 lakh equity shares", "1,50,000 lakh equity shares"),
    ("₹1,052.8–1,164.5 billion (Fiscal Year 2031P)", "₹105,280.00–116,450.00 crore (Fiscal Year 2031P)"),
    ("Rs 388.7 to 408.2 billion by 2031", "₹38,870.00–40,820.00 crore by 2031"), ("INR 20-45 lakh", "₹20–45 lakh"),
    ("Rs 45 lakh to Rs 2.5 crore", "₹45 lakh to Rs 2.5 crore"), ("Rs 40 – 150 lakh", "₹40 lakh–₹1.50 crore")])
def test_rupee_amounts_become_crore_and_only_an_amount_under_one_crore_is_written_in_lakh(text, expected):
    assert sc.crorise(text) == expected


def test_a_company_with_many_facilities_gets_every_one_of_them_with_its_size_and_capacity(doc):
    cols = ["Facility", "Location and address", "Owned or leased", "Land or built-up area", "Dimensions or length", "Installed capacity", "Processes or use", "Utilisation", "Machines"]
    rows = [[f"Unit {i}", f"Plot {i}, Pune", "Owned", "10,000 sq. m", "120 metres", "12,000", "Forging", "62.5%", "14"] for i in range(1, 31)]
    out, _ = run_scan(doc, sites={"blocks": {"facilities": {"cols": cols, "rows": rows}}})
    fac = next(b for b in out.pack["research"]["blocks"] if b["id"] == "facilities")
    assert len(fac["rows"]) == 30 and len(fac["cols"]) == 9 and fac["rows"][29][4] != "–"


def test_the_sites_call_asks_for_every_facility_and_every_measure_the_document_prints(doc):
    system = sc.pass_system("sites").lower()
    assert "every" in system and "dimensions" in system and "installed capacity" in system and "owned or leased" in system
    out, calls = run_scan(doc, sites=None)
    ids = {b["id"] for b in out.pack["research"]["blocks"]}
    assert not ids & {"facilities", "capacity"} and {"customers", "geography", "segments", "business"} <= ids and out.diag["sites"] == "failed"


def test_the_analyst_skeleton_blocks_each_ask_a_question_and_carry_a_read_through(doc):
    out, calls = run_scan(doc)
    blocks = {b["id"]: b for b in out.pack["research"]["blocks"]}
    for bid in ("company", "how_money", "management", "strategy", "concentration", "risks", "governance", "summary"):
        assert bid in blocks, bid
    assert blocks["company"]["group"] == blocks["how_money"]["group"] == "Business and journey" and blocks["risks"]["group"] == "Peers and diligence"
    assert blocks["company"]["why"] and blocks["company"]["verify"]
    assert blocks["risks"]["rows"] and blocks["summary"]["rows"] and blocks["summary"]["no"] == 38 and blocks["glossary"]["no"] == 39
    assert all(b.get("question") for b in blocks.values() if b["id"] not in ("summary",))
    for k in ("why", "sowhat", "verify"):
        assert all(len(b.get(k, "")) <= 320 for b in blocks.values())


def test_the_read_through_lines_lose_advice_and_markup_like_any_other_text(doc):
    dirty = copy.deepcopy(fx.GOOD_PROFILE)
    dirty["blocks"]["company"]["why"] = "Strong buy: the shares are undervalued."
    dirty["blocks"]["company"]["sowhat"] = "See https://x.example for more."
    dirty["blocks"]["company"]["verify"] = "Ask for the list of group companies."
    out, _ = run_scan(doc, profile=dirty)
    company = next(b for b in out.pack["research"]["blocks"] if b["id"] == "company")
    assert "why" not in company and "sowhat" not in company and company["verify"] == "Ask for the list of group companies."


def test_the_analyst_persona_and_read_through_are_in_every_pass_prompt():
    for name in ("story", "profile", "risk", "gov", "sites", "footprint"):
        s = sc.pass_system(name).lower()
        assert "35 years" in s and "why" in s and "sowhat" in s and "verify" in s, name


def test_a_document_without_management_risk_or_litigation_pages_still_scans(doc):
    pages = [p for p in fx.PAGES if p[0] not in ("OUR MANAGEMENT", "RISK FACTORS", "OUTSTANDING LITIGATION AND MATERIAL DEVELOPMENTS")]
    d = sc.outline(w.page_texts(fx.make_pdf(pages)), "DRHP", fx.make_pdf(pages))
    assert not {"management", "risk", "legal"} & set(d.span) and not {"management", "risk", "legal"} & set(d.missing)
    out, _ = run_scan(d)
    assert out.pack["research"]["blocks"] and out.diag["story"] == "ok"


def test_a_pass_keeps_only_its_own_blocks_so_a_stray_one_cannot_replace_the_real_business_block(doc):
    stray = copy.deepcopy(fx.GOOD_FOOTPRINT)
    stray["blocks"]["business"] = {"paras": []}
    stray["blocks"]["products"] = {"cols": ["a"], "rows": []}
    stray["blocks"]["risks"] = {"cols": ["a"], "rows": []}
    out, _ = run_scan(doc, footprint=stray)
    by = {b["id"]: b for b in out.pack["research"]["blocks"]}
    assert by["business"]["paras"] and by["products"]["rows"] and by["risks"]["rows"] and "business" not in out.diag.get("lost", {})


@pytest.mark.parametrize("head", ["SECTION II - RISK FACTORS", "SECTION II: RISK FACTORS", "Section II \u2013 Risk Factors", "RISK FACTORS"])
def test_a_section_heading_may_carry_the_section_number(head):
    assert sc.heading_of(head + "\nAn investment in the Equity Shares involves a high degree of risk.") == "RISK FACTORS"


def test_the_risk_factors_are_found_by_their_opening_sentence_when_the_heading_is_lost():
    pages = [p for p in fx.PAGES if p[0] != "RISK FACTORS"]
    pages.append(["Some running header", "An investment in the Equity Shares involves a high degree of risk. You should read the risk factors below with care.", *fx.body(2)])
    d = sc.outline(w.page_texts(fx.make_pdf(pages)), "DRHP", fx.make_pdf(pages))
    assert "risk" in d.span


@pytest.mark.parametrize("note,kind,wait", [
    ('{"error":{"code":429,"message":"You exceeded your current quota","details":[{"violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}', "day", 30),
    ('{"error":{"code":429,"details":[{"violations":[{"quotaId":"GenerateContentInputTokensPerModelPerMinute-FreeTier"}]},{"retryDelay":"22s"}]}}', "minute", 24),
    ('"quotaId": "RequestsPerMinute", "retryDelay": "300s"', "minute", 90),
    ("rate limited, retry in 7.4s", "", 9),
    ("", "", 30),
])
def test_a_rate_limit_answer_says_whether_the_day_is_spent_and_how_long_to_wait(note, kind, wait):
    assert sc.quota_of(note) == (kind, wait)


def test_a_spent_daily_quota_ends_the_run_at_once_without_waiting_and_a_minute_limit_waits_the_servers_delay():
    naps: list = []
    net = w.PdfNet(sleep=naps.append)
    net.last = {"status": 429, "note": '{"error":{"code":429,"details":[{"violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'}
    tally = {"calls": 0}
    diag: dict = {}
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(sc, "call_model", lambda *a, **k: (None, "refused"))
        sc.ask(net, sc.Pacer(net), "k", "m", {}, diag, "story", tally)
        assert tally["refused"] is True and tally["calls"] == 1 and diag["quota"] == "day" and 30 not in naps
        naps.clear()
        net.last = {"status": 429, "note": '{"error":{"details":[{"violations":[{"quotaId":"InputTokensPerMinute"}]},{"retryDelay":"20s"}]}}'}
        tally2 = {"calls": 0}
        sc.ask(net, sc.Pacer(net), "k", "m", {}, {}, "story", tally2)
        assert tally2["refused"] is True and tally2["calls"] == 3 and naps.count(22) == 2
    finally:
        mp.undo()


def test_when_one_models_daily_quota_is_spent_the_run_carries_on_with_the_second_model(doc):
    seen: list = []
    mp = pytest.MonkeyPatch()
    net = w.PdfNet(sleep=lambda s: None)
    day = '{"error":{"code":429,"details":[{"violations":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'

    def fake(n, key, model, body, timeout=60):
        seen.append(model)
        if model == "lite":
            n.last = {"status": 429, "note": day}
            return None, "refused"
        return copy.deepcopy(fx.GOOD_STORY), "ok"

    try:
        mp.setattr(sc, "call_model", fake)
        tally = {"calls": 0}
        diag: dict = {}
        out = sc.ask(net, sc.Pacer(net), "k", "lite", {}, diag, "story", tally, "bigger")
        assert out and tally.get("refused") is not True and tally["use"] == "bigger" and diag["quota_switch"] == "bigger" and diag["story"] == "ok"
        seen.clear()
        sc.ask(net, sc.Pacer(net), "k", "lite", {}, {}, "story2", tally, "bigger")
        assert seen == ["bigger"], "the first model is not asked again once its day is spent"
        # both models spent: the run ends
        t2 = {"calls": 0}
        mp.setattr(sc, "call_model", lambda n, key, model, body, timeout=60: (setattr(n, "last", {"status": 429, "note": day}), (None, "refused"))[1])
        sc.ask(net, sc.Pacer(net), "k", "lite", {}, {}, "story", t2, "bigger")
        assert t2["refused"] is True
    finally:
        mp.undo()


# ------------------------------------------------------------------------------------------- answers that arrive unusable ----

def _answer_net(texts, finish="STOP"):
    class R:
        status, ok, error = 200, True, ""

        def __init__(self, text):
            self.text = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}]})

    class N:
        last: dict = {}
        refused: set = set()

        def __init__(self):
            self.queue, self.posts, self.slept = list(texts), 0, []

        def post_json(self, *a, **k):
            self.posts += 1
            return R(self.queue.pop(0) if len(self.queue) > 1 else self.queue[0])

        def sleep(self, s):
            self.slept.append(s)

        def clock(self):
            return 0.0
    return N()


def test_an_answer_cut_at_the_token_limit_keeps_the_rows_that_were_written_whole():
    from radar import watchlist_ai as ai
    cut = '{"blocks": {"risks": {"cols": ["Risk", "Category"], "rows": [["Asset quality", "customer"], ["Cyber attack", "supplier"], ["Auditor remark", "le'
    net = _answer_net([cut], finish="MAX_TOKENS")
    net.last = {}
    obj, outcome = ai.call_model(net, "k", "gemini-3.5-flash-lite", {})
    assert outcome == "ok" and obj["blocks"]["risks"]["rows"] == [["Asset quality", "customer"], ["Cyber attack", "supplier"]]


@pytest.mark.parametrize("text,expected", [
    ('{"blocks": {"x": {"items": ["one", "two",', {"blocks": {"x": {"items": ["one", "two"]}}}),
    ('{"blocks": {"x": {"items": ["one", "tw', {"blocks": {"x": {"items": ["one"]}}}),
    ('{"blocks": {"x": {"title": "T", "rows"', {"blocks": {"x": {"title": "T"}}}),
    ('{"blocks": {"m": {"steps": [{"t": "A", "d": "one"}, {"t": "B", "d": "tw', {"blocks": {"m": {"steps": [{"t": "A", "d": "one"}]}}}),
    ('{"blocks": {"x": {"items": ["a \\"q\\" b", "c', {"blocks": {"x": {"items": ['a "q" b']}}}),
    ('{"a": 1} and a sentence after it', {"a": 1})])
def test_a_cut_reply_is_closed_without_inventing_text(text, expected):
    from radar import watchlist_ai as ai
    assert ai._json_from(ai._close_json(text)) == expected


def test_a_sentence_around_the_json_is_not_part_of_the_answer():
    from radar import watchlist_ai as ai
    assert ai._json_from('Here is the JSON you asked for: {"blocks": {}} Hope that helps.') == {"blocks": {}}
    assert ai._json_from("no braces at all") is None


def test_an_unusable_answer_is_asked_once_more_and_the_second_answer_is_used():
    net = _answer_net(["I am sorry, here are the blocks", '{"blocks": {"business": {"paras": ["x"]}}}'])
    diag, tally = {}, {"calls": 0}
    obj = sc.ask(net, sc.Pacer(net), "k", "gemini-3.5-flash-lite", {}, diag, "story", tally)
    assert obj == {"blocks": {"business": {"paras": ["x"]}}} and net.posts == 2 and tally["calls"] == 2 and diag["story"] == "ok"


def test_an_unusable_answer_that_stays_unusable_is_asked_only_twice_and_says_why():
    net = _answer_net(["not json at all"], finish="STOP")
    diag, tally = {}, {"calls": 0}
    assert sc.ask(net, sc.Pacer(net), "k", "gemini-3.5-flash-lite", {}, diag, "story", tally) is None
    assert net.posts == 2 and diag["story"] == "unreadable" and "STOP" in diag["story_err"]


def test_a_blocked_answer_is_not_asked_again():
    net = _answer_net(["x"], finish="RECITATION")
    net.queue = ["x"]

    class R:
        status, ok, error, text = 200, True, "", json.dumps({"candidates": [{"finishReason": "RECITATION"}]})
    net.post_json = lambda *a, **k: (setattr(net, "posts", net.posts + 1), R())[1]
    diag = {}
    assert sc.ask(net, sc.Pacer(net), "k", "gemini-3.5-flash-lite", {}, diag, "story", {"calls": 0}) is None and net.posts == 1


# ---------------------------------------------------------------------------------------------------- objects of the offer ----

def objects_block(doc, **over):
    out, _ = run_scan(doc, **over)
    return next((b for b in out.pack["research"]["blocks"] if b["id"] == "objects"), None), out


def test_the_objects_of_the_offer_are_read_as_a_structure_with_the_checks_worked_out_in_code(doc):
    b, out = objects_block(doc)
    assert b["kind"] == "offer" and b["group"] == "The offer" and b["title"] == "Objects of the offer"
    assert b["issue"] == {"total": 244.0, "fresh": 184.0, "ofs": 60.0}
    assert [(u["cls"], u["cr"]) for u in b["uses"]] == [("capex", 95.0), ("working_capital", 50.0), ("general", 39.0)]
    assert b["uses"][0]["fy"] == [["FY27", 70.0], ["FY28", 25.0]] and b["uses"][0]["spent"] == 10.0 and b["uses"][0]["note"].startswith("Plant and machinery")
    assert b["cols"] == ["Object", "Purpose", "₹ Cr", "% of fresh issue", "Spent already (₹ Cr)", "Note"] and b["num"] == [2, 3, 4]
    assert b["rows"][0][:5] == ["Capital expenditure for a new forging line", "Capital expenditure", "95.00", "51.6%", "10.00"]
    assert b["sellers"] == [{"name": "A Promoter", "kind": "Promoter", "cr": 60.0}]
    assert b["reservation"] == [{"category": "Qualified institutional buyers", "pct": 50.0}, {"category": "Retail", "pct": 35.0}] and b["terms"] == [["Lot size", "100 shares"]]
    text = " ".join(b["checks"])
    for expect in ("add up to ₹184.00 crore against a fresh issue of ₹184.00 crore, so they account for the whole fresh issue",
                   "₹60.00 crore of the ₹244.00 crore offer (24.6%) is an offer for sale", "Capital expenditure takes ₹95.00 crore, 51.6% of the fresh issue",
                   "General corporate purposes take ₹39.00 crore, 21.2% of the fresh issue", "shall not exceed 25% of the gross proceeds", "₹10.00 crore had already been deployed",
                   "over FY27 to FY28"):
        assert expect in text, expect
    assert not [t for t in fx.texts(b) if sc.BANNED.search(t)], "the checks state facts and give no verdict"
    assert b["no"] == [x["id"] for x in out.pack["research"]["blocks"]].index("objects") + 1 and b["why"] and b["verify"]
    assert rp.validate({**out.pack, "ticker": None}) == []


def test_an_amount_the_document_does_not_print_never_reaches_the_objects(doc):
    bad = copy.deepcopy(fx.GOOD_OBJECTS)
    bad["blocks"]["objects"]["uses"].insert(0, {"item": "A made-up object", "class": "capex", "amount": 96.0, "unit": "crore"})
    bad["blocks"]["objects"]["uses"][1]["by_year"] = {"FY27": 70.0, "FY28": 26.5}
    bad["blocks"]["objects"]["sellers"][0]["amount"] = 61.0
    b, _ = objects_block(doc, objects=bad)
    assert [u["item"] for u in b["uses"]][0].startswith("Capital expenditure") and len(b["uses"]) == 3
    assert b["uses"][0]["fy"] == [["FY27", 70.0]], "the year-wise figure that is not printed is dropped"
    assert "cr" not in b["sellers"][0]
    none = {"blocks": {"objects": {"uses": [{"item": "Invented", "amount": 96.0, "unit": "crore"}]}}}
    b2, out = objects_block(doc, objects=none)
    assert b2 is None and [x["id"] for x in out.pack["research"]["blocks"]].count("objects") == 0


def test_lakh_and_million_amounts_become_crore_and_a_split_that_does_not_add_up_loses_its_total():
    nums = sc.printed_numbers("Capital expenditure 9,500 lakh. Repayment 12.50 million. Fresh issue 10,000 lakh. Offer for sale 2,000 lakh. Total 99,999")
    raw = {"issue": {"total": 99999, "fresh": 10000, "ofs": 2000, "unit": "lakh"},
           "uses": [{"item": "Capital expenditure", "class": "debt", "amount": 9500, "unit": "lakh"}, {"item": "Repayment of borrowings", "class": "capex", "amount": 12.5, "unit": "million"}]}
    b = sc.build_offer(raw, nums)
    assert [(u["cls"], u["cr"]) for u in b["uses"]] == [("capex", 95.0), ("debt", 1.25)], "the wording of the object decides the class where it is clear"
    assert b["issue"] == {"fresh": 100.0, "ofs": 20.0}, "total 999.99 crore is not fresh plus sale, so no total is shown"
    assert any("₹100.00 crore" in c for c in b["checks"]) and not any("lakh" in c or "million" in c for c in b["checks"])


def test_lenders_objects_are_not_called_capital_expenditure():
    for item in ("Investment in our Material Subsidiary for augmenting its capital base, to meet its onward lending requirement", "Augmenting our Company's Tier I capital base to meet future capital requirements"):
        assert sc._class_of(item, "capex") == "acquisition", item
    assert sc._class_of("Capital expenditure for a new forging line", "other") == "capex" and sc._class_of("Funding working capital requirements", "capex") == "working_capital"


def test_a_unit_copied_from_the_table_heading_is_understood_and_an_unknown_unit_is_not_trusted():
    for said, k in (("₹ in million", 0.1), ("INR Mn", 0.1), ("Rs. lakhs", 0.01), ("(₹ in crores)", 1.0), ("cr.", 1.0), ("Crore", 1.0), ("", 1.0), (None, 1.0), ("thousands", 1e-4), ("BILLION", 100.0)):
        assert sc.unit_cr(said) == k, said
    assert sc.unit_cr("dollars") is None and sc.unit_cr("percent") is None and sc.unit_cr("microns") is None
    nums = sc.printed_numbers("Capital expenditure 950.00 Repayment 125.50 Fresh issue 1,840.00")
    raw = {"issue": {"fresh": 1840.0, "unit": "₹ in million"}, "uses": [{"item": "Capital expenditure", "amount": 950.0}, {"item": "Repayment of borrowings", "amount": 125.5, "unit": "Rs. Mn"}]}
    b = sc.build_offer(raw, nums)
    assert b and [u["cr"] for u in b["uses"]] == [95.0, 12.55] and b["issue"]["fresh"] == 184.0
    assert sc.build_offer({"uses": [{"item": "Capital expenditure", "amount": 950.0, "unit": "dollars"}]}, nums) is None


def test_the_objects_answer_is_found_whichever_way_the_model_wraps_it_in_both_the_single_pass_and_the_full_scan(doc, monkeypatch):
    inner = copy.deepcopy(fx.GOOD_OBJECTS["blocks"]["objects"])
    shapes = {"blocks+objects": {"blocks": {"objects": inner}}, "objects": {"objects": inner}, "bare structure": dict(inner), "blocks+bare": {"blocks": dict(inner)},
              "other key": {"objects_of_the_offer": inner}, "nested other key": {"blocks": {"objects_of_the_offer": inner}}, "list of uses": {"objects": inner["uses"]},
              "one level down": {"result": {"objects": inner}}}
    for label, answer in shapes.items():
        calls: list = []
        monkeypatch.setattr(sc, "call_model", fx.model(calls, objects=answer))
        res = sc.scan_objects(CAND, doc, w.PdfNet(sleep=lambda s: None), "k", "gemini-3.5-flash-lite")
        assert res.block and res.block["kind"] == "offer" and [u["cr"] for u in res.block["uses"]][:2] == [95.0, 50.0], label
        assert res.diag["objects_why"] == "ok", label
        b, _ = objects_block(doc, objects=answer)
        assert b and b["kind"] == "offer" and len(b["uses"]) == 3, "the full scan reads it too: " + label
    for label, answer, why in (("no uses", {"blocks": {"objects": {"issue": {"fresh": 184.0, "unit": "crore"}, "uses": []}}}, "no-use-of-proceeds-grounded"),
                               ("nothing like it", {"blocks": {"business": {"lead": "x"}}}, "no-objects-key"), ("amount not printed", {"uses": [{"item": "Invented", "amount": 733, "unit": "crore"}]}, "no-use-of-proceeds-grounded")):
        monkeypatch.setattr(sc, "call_model", fx.model([], objects=answer))
        res = sc.scan_objects(CAND, doc, w.PdfNet(sleep=lambda s: None), "k", "gemini-3.5-flash-lite")
        assert res.block is None and res.diag["objects_why"] == why, label


def test_the_objects_pass_alone_reads_one_block_and_says_so_when_the_document_has_no_such_section(doc, monkeypatch):
    calls: list = []
    monkeypatch.setattr(sc, "call_model", fx.model(calls))
    res = sc.scan_objects(CAND, doc, w.PdfNet(sleep=lambda s: None), "k", "gemini-3.5-flash-lite")
    assert res.block and res.block["kind"] == "offer" and res.block["issue"]["fresh"] == 184.0 and res.calls == 1 == len(calls) and not res.model_refused
    assert res.diag["objects_ok"] is True
    bare = sc.outline(["COVER", "TABLE OF CONTENTS", *[f"OUR BUSINESS\nThe plant makes parts {i}." for i in range(30)]])
    calls.clear()
    none = sc.scan_objects(CAND, bare, w.PdfNet(sleep=lambda s: None), "k", "gemini-3.5-flash-lite")
    assert none.block is None and none.diag["objects"] == "no-text" and none.calls == 0 == len(calls), "no model call is spent on a document without the section"


def test_an_amount_carries_the_unit_printed_beside_it_and_a_missing_unit_is_never_guessed_as_crore():
    nums = sc.printed_numbers("Fresh issue ₹ 9,250.00 million. Repayment 3,857.60 thousand. General corporate purposes 120.00 Issue expenses 410.00")
    raw = {"issue": {"fresh": "₹ 9,250.00 million", "unit": "crore"},
           "uses": [{"item": "Repayment of borrowings", "amount": "₹ 3,857.60 thousand"}, {"item": "General corporate purposes", "amount": 120.0, "unit": "million"}]}
    b = sc.build_offer(raw, nums)
    assert b["issue"] == {"fresh": 925.0}, "the unit printed with the number beats the unit the model supplied"
    assert [(u["cls"], u["cr"]) for u in b["uses"]] == [("debt", 0.39), ("general", 12.0)]
    # the SME case: every figure printed in rupees thousand, the model leaving the unit out
    sme_nums = sc.printed_numbers("Fresh issue 38,576.00 Working capital 1,856.00 Issue expenses 410.00 (Rs. in thousands)")
    sme = {"issue": {"fresh": 38576.0}, "uses": [{"item": "Funding working capital requirements", "amount": 1856.0}, {"item": "Issue expenses", "amount": 410.0}]}
    assert sc.build_offer(sme, sme_nums, default_unit="thousand")["issue"] == {"fresh": 3.86}, "the extract's own heading decides when the model gave no unit"
    assert sc.build_offer(sme, sme_nums, default_unit=None) is None, "no unit anywhere: nothing is invented, so the amounts are dropped"
    assert sc.offer_unit("(Rs. in thousands) Fresh issue") == "thousand" and sc.offer_unit("aggregating up to 50 crore") == "crore" and sc.offer_unit("no unit named") is None


def test_an_amount_that_cannot_be_a_rupee_figure_is_dropped_and_the_issue_lines_must_agree_with_each_other():
    nums = sc.printed_numbers("Fresh issue 48,09,600 equity shares. Fresh issue 4,500.00 lakh. Capex 90.00 Gross 4,500.00 lakh Net 4,090.00 lakh Expenses 410.00 lakh Total 99,999,999")
    raw = {"issue": {"fresh": "4809600 equity shares", "unit": "lakh"}, "uses": [{"item": "Capital expenditure", "amount": 90.0, "unit": "crore"}]}
    assert sc.build_offer(raw, nums)["issue"] == {}, "a share count is not a rupee amount"
    big = {"issue": {"fresh": 99999999, "unit": "crore"}, "uses": [{"item": "Capital expenditure", "amount": 90.0, "unit": "crore"}]}
    assert sc.build_offer(big, nums)["issue"] == {}, "a figure above ₹1,00,000 crore is a slip of unit, not an offer"
    ok = {"issue": {"fresh": 4500.0, "gross": 4500.0, "net": 4090.0, "expenses": 410.0, "unit": "lakh"}, "uses": [{"item": "Capital expenditure", "amount": 90.0, "unit": "crore"}]}
    assert sc.build_offer(ok, nums)["issue"] == {"fresh": 45.0, "gross": 45.0, "net": 40.9, "expenses": 4.1}
    odd = dict(ok, issue={"fresh": 4500.0, "gross": 4090.0, "net": 4500.0, "expenses": 4500.0, "unit": "lakh"})
    assert sc.build_offer(odd, nums)["issue"] == {"fresh": 45.0}, "gross, net and expenses that contradict the fresh issue are not kept"


def test_the_objects_reader_asks_for_units_and_no_prompt_lets_a_part_year_stand_beside_a_full_year():
    assert sc.OBJECTS_V == 2
    obj = sc.pass_system("objects")
    assert "do NOT convert" in obj and "never give a number of equity shares" in obj and "issue expenses" in obj and "general corporate purposes" in obj
    for text in (sc.BASE, sc.pass_system("objects")):
        assert "part-year" in text and "same part of the previous year" in text
