"""The annual-report lane: finding the newest report in NSE's list, locating the sections of an annual report, the working-capital days worked out from printed figures,
the auditor's block, the queue and its retry rules, and a whole run with the model, the exchange and the database faked. No network, no key, no database."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from radar import research_annual as ra
from radar import research_scan as sc
from radar import research_worker as w

KEY = "AIza" + "x" * 35
TODAY = date(2026, 12, 22)
NOTE = " ".join(["The company makes industrial pumps and valves for water, power and process customers and sells through dealers and direct orders."] * 8)


def report_pages(consolidated: bool = False, unit: str = "crore") -> list[str]:
    bs = ("{c}Balance Sheet as at 31 March 2026\n(₹ in {u})\nParticulars Note 31.03.2026 31.03.2025\nProperty, plant and equipment 300.00 280.00\nInventories 150.00 120.00\nTrade receivables 200.00 180.00\n"
          "Cash and cash equivalents 40.00 35.00\nOther current assets 20.00 18.00\nTotal assets 900.00 800.00\nTotal equity 500.00 450.00\nBorrowings 120.00 130.00\nTrade payables 90.00 80.00\n"
          "Other current liabilities 70.00 60.00\nTotal equity and liabilities 900.00 800.00\n" + "Notes form part of the financial statements 1 2 3 4 5 6 7 8\n")
    pl = ("{c}Statement of Profit and Loss for the year ended 31 March 2026\n(₹ in {u})\nParticulars 2025-26 2024-25\nRevenue from operations 1,200.00 1,000.00\nTotal income 1,210.00 1,008.00\n"
          "Cost of materials consumed 600.00 520.00\nPurchases of stock-in-trade 100.00 50.00\nChanges in inventories of finished goods (30.00) (20.00)\nEmployee benefit expense 150.00 130.00\n"
          "Finance costs 20.00 22.00\nOther expenses 180.00 160.00\nTotal expenses 1,020.00 862.00\nProfit before tax 190.00 146.00\n")
    s = lambda c, u: (bs.format(c=c, u=u), pl.format(c=c, u=u))
    pages = ["Annual Report 2025-26\nAlpha Pumps Limited\nAt a glance: 4 plants, 3,100 employees, products: pumps, valves.\n" + NOTE,
             "TABLE OF CONTENTS\nManagement Discussion and Analysis ..... 12\nBoard's Report ..... 20\nReport on Corporate Governance ..... 40\nIndependent Auditor's Report ..... 60\n",
             "MANAGEMENT DISCUSSION AND ANALYSIS\nIndustry structure and developments. The pump market is expected to grow 8% a year to Rs 15,000 crore by FY30. " + NOTE,
             "BOARD'S REPORT\nState of the company's affairs. Revenue was 1,200.00 crore. Dividend of 2.50 per share. Expansion of the Pune plant by Q3 FY27. " + NOTE,
             "REPORT ON CORPORATE GOVERNANCE\nComposition of the board: Mr A Rao, chairman; Ms B Shah, managing director; independent directors. " + NOTE,
             "INDEPENDENT AUDITOR'S REPORT\nOpinion. In our opinion the financial statements give a true and fair view. Key audit matters: revenue recognition; inventory valuation. " + NOTE]
    if consolidated:
        pages += list(s("", unit)) + ["INDEPENDENT AUDITOR'S REPORT ON CONSOLIDATED FINANCIAL STATEMENTS\nOpinion. " + NOTE] + list(s("Consolidated ", unit))
    else:
        pages += list(s("Standalone ", unit))
    pages.append("Notes. Contingent liabilities not provided for: claims against the company not acknowledged as debt 40.00 36.00. " + NOTE)
    return pages


NARRATIVE = {"blocks": {
    "business": {"paras": ["Alpha Pumps makes industrial pumps and valves for water, power and process customers.", "It sells through dealers and by direct order across India.", "It runs 4 plants and employs 3,100 people."]},
    "products": {"cols": ["Product, service or segment", "What it is", "Scale or share of revenue as printed"], "rows": [["Pumps", "Machines that move liquids", "3,100 employees"], ["Valves", "Parts that control flow", "ninety percent"]]},
    "industry": {"cols": ["Point about the industry", "What the report says", "Figure given"], "rows": [["Market size", "The pump market grows to ₹15,000 crore by FY30", "8% a year"], ["Bogus", "A made-up share", "73.4"]]},
    "outlook": {"cols": ["Plan, outlook or risk the report states", "What it says", "Timing or amount as printed"], "rows": [["Pune plant expansion", "The plant is to be expanded", "Q3 FY27"]]}}}
NUMBERS = {"basis": "standalone", "unit": "crore", "entity": "corporate", "lines": {
    "revenue": [1000.00, 1200.00], "cost_materials": [520.00, 600.00], "purchases": [50.00, 100.00], "inv_change": ["(20.00)", "(30.00)"], "receivables": [180.00, 200.00], "inventories": [120.00, 150.00],
    "payables": [80.00, 90.00], "contingent": [36.00, 40.00]},
    "audit": {"firm": "Mehta & Co, Chartered Accountants", "opinion": "unmodified", "emphasis": [], "kam": ["Revenue recognition", "Inventory valuation"], "going_concern": False}}


def fake_model(calls, narrative=NARRATIVE, numbers=NUMBERS):
    def call(net, key, name, body, timeout=60):
        if body is w.PING or "Reply with the JSON object" in json.dumps(body)[:400]:
            return {}, "ok"
        system = body["systemInstruction"]["parts"][0]["text"]
        calls.append(system[:30])
        obj = numbers if "PREVIOUS year" in system else narrative
        return (json.loads(json.dumps(obj)), "ok") if obj is not None else (None, "failed")
    return call


# ------------------------------------------------------------------------------------------------------------- the exchange's list ----

def test_the_newest_report_is_chosen_whatever_shape_the_list_has():
    a = {"data": [{"symbol": "ALPHA", "fromYr": "2023", "toYr": "2024", "fileName": "https://nsearchives.nseindia.com/annual_reports/AR_2024.pdf"},
                  {"symbol": "ALPHA", "fromYr": "2024", "toYr": "2025", "attachmentFile": "https://nsearchives.nseindia.com/annual_reports/AR_2025.zip"},
                  {"symbol": "ALPHA", "fromYr": "2024", "toYr": "2025", "fileName": "https://nsearchives.nseindia.com/annual_reports/AR_2025.pdf"},
                  {"symbol": "ALPHA", "toYr": "2026", "fileName": "https://evil.example.com/annual_reports/AR_2026.pdf"}]}
    got = ra.parse_reports(json.dumps(a))
    assert [(g["to_year"], g["url"].rsplit(".", 1)[1]) for g in got] == [(2025, "pdf"), (2025, "zip"), (2024, "pdf")], "an off-exchange link is never taken, and a PDF beats a ZIP for the same year"
    assert [g["to_year"] for g in ra.parse_reports(json.dumps([{"file": "https://www.nseindia.com/x/annual_report_2023_24.pdf"}, {"file": "https://www.nseindia.com/x/AR-2022.pdf"}]))] == [2024, 2022]
    assert ra.parse_reports("not json") == [] and ra.parse_reports(json.dumps({"data": []})) == [] and ra.parse_reports(json.dumps({"data": [{"toYr": "2025"}]})) == []


class Net(w.PdfNet):
    def __init__(self, lists=None, docs=None):
        super().__init__(sleep=lambda s: None)
        self.lists, self.docs, self.asked, self.opened = lists or {}, docs or {}, [], []

    def get(self, url, gap=1.0, headers=None, timeout=20):
        from radar.watchlist_net import Resp
        self.asked.append(url)
        if "api/annual-reports" in url:
            sym = url.split("symbol=")[1]
            if sym in self.lists:
                return Resp(200, json.dumps(self.lists[sym]), "", url)
            return Resp(200, json.dumps({"data": []}), "", url)
        return Resp(200, "<html>ok</html>", "", url)

    def get_document(self, url):
        self.opened.append(url)
        return self.docs.get(url)


def test_the_sme_feed_is_asked_first_for_an_sme_company_and_an_unanswered_list_is_not_a_missing_report():
    net = Net({"ZZ": {"data": [{"toYr": "2026", "fileName": "https://nsearchives.nseindia.com/annual_reports/z.pdf"}]}})
    rows, ok = ra.find_reports(net, "ZZ", "SME")
    assert ok and rows and "index=sme" in net.asked[0]
    rows, ok = ra.find_reports(Net(), "NONE", None)
    assert ok and rows == [], "an answer with no rows is a company with no report listed"

    class Down(Net):
        def get(self, url, gap=1.0, headers=None, timeout=20):
            from radar.watchlist_net import Resp
            return Resp(500, "", "HTTP 500", url)
    assert ra.find_reports(Down(), "ZZ", None) == ([], False), "a server error says nothing about the company"


# ---------------------------------------------------------------------------------------------------------------------- sections ----

def test_the_sections_are_found_past_the_contents_page_and_the_basis_is_standalone():
    pages = report_pages()
    doc = ra.outline(pages)
    assert doc.span["mdna"][0] == 2 and doc.span["board"][0] == 3 and doc.span["gov"][0] == 4 and doc.span["audit"][0] == 5, "the contents page (page 2) names every section and is skipped"
    assert doc.how["basis"] == "standalone" and doc.span["bs"][0] == 6 and doc.span["pl"][0] == 7 and doc.missing == []
    assert ra.tag_of(doc, "mdna") == "[AR p.3]" and ra.tag_of(doc, "nope") == "[AR]"


def test_consolidated_statements_are_taken_when_both_the_balance_sheet_and_the_profit_and_loss_have_them():
    doc = ra.outline(report_pages(consolidated=True))
    assert doc.how["basis"] == "consolidated" and "consolidated" in doc.pages[doc.span["bs"][0]].lower()[:200]


def test_a_report_with_no_headings_still_finds_the_statements_by_their_own_lines():
    pages = [p.replace("Balance Sheet as at", "As at").replace("Statement of Profit and Loss for the year ended", "For the year ended") for p in report_pages()]
    doc = ra.outline(pages)
    assert "bs" in doc.span and "pl" in doc.span


# ----------------------------------------------------------------------------------------------------------------- the working capital ----

def wc(numbers=None, unit_text="(₹ in crore)", pages_nums=None):
    numbers = numbers or json.loads(json.dumps(NUMBERS))
    text = " ".join(report_pages()[6:8])
    return ra.working_capital(numbers, sc.printed_numbers(pages_nums or text), unit_text + " " + text, "FY26", "[AR p.7]", "standalone")


def test_the_days_and_the_cash_conversion_cycle_are_worked_out_from_printed_figures():
    b = wc()
    rows = {r[0].split(" (")[0]: r[1:] for r in b["rows"]}
    assert b["cols"] == ["₹ Cr unless stated", "FY25", "FY26"] and b["id"] == "ar_wc" and b["group"] == "Financials" and "[CALC]" in b["tag"]
    assert rows["Cost of materials, purchases and change in inventories"] == ["550.00", "670.00"], "600 + 100 − 30 and 520 + 50 − 20, the bracket read as negative"
    assert rows["Receivable days"] == ["66", "61"] and rows["Inventory days"] == ["80", "82"] and rows["Payable days"] == ["53", "49"]
    assert rows["Cash conversion cycle, days"] == ["92", "94"]


def test_a_figure_that_is_not_printed_in_the_statements_is_dropped_and_the_days_that_need_it_go_with_it():
    n = json.loads(json.dumps(NUMBERS))
    n["lines"]["inventories"] = [999.99, 888.88]
    rows = {r[0].split(" (")[0]: r[1:] for r in wc(n)["rows"]}
    assert "Inventories" not in rows and "Inventory days" not in rows and "Cash conversion cycle, days" not in rows and rows["Receivable days"] == ["66", "61"]


def test_the_unit_comes_from_the_statement_heading_and_amounts_reach_the_desk_in_crore():
    lakh = " ".join(report_pages(unit="lakh")[6:8])
    n = json.loads(json.dumps(NUMBERS))
    n["unit"] = "crore"                                              # the model says crore, the heading says lakh: the heading wins
    b = ra.working_capital(n, sc.printed_numbers(lakh), lakh, "FY26", "[AR p.7]", "standalone")
    rows = {r[0].split(" (")[0]: r[1:] for r in b["rows"]}
    assert rows["Revenue from operations"] == ["10.00", "12.00"] and rows["Receivable days"] == ["66", "61"]
    nothing = " ".join(report_pages()[6:8]).replace("(₹ in crore)", "")
    assert ra.working_capital(NUMBERS, sc.printed_numbers(nothing), nothing, "FY26", "[AR]", "standalone") is None, "no unit on the pages: no working-capital block"
    assert ra.unit_factor("Particulars Note 2026 2025", "crore") == (None, None), "no unit printed on the pages: nothing is guessed"


def test_a_bank_or_lender_has_no_inventory_days():
    n = json.loads(json.dumps(NUMBERS))
    n["entity"] = "financial"
    assert wc(n) is None


# -------------------------------------------------------------------------------------------------------------------------- audit ----

def test_the_auditor_block_keeps_what_is_stated_and_converts_the_contingent_liabilities():
    text = " ".join(report_pages())
    b = ra.audit_block(json.loads(json.dumps(NUMBERS)), sc.printed_numbers(text), "(₹ in crore)", "FY26", "[AR p.6]")
    rows = dict((r[0], r[1]) for r in b["rows"])
    assert rows["Statutory auditor"].startswith("Mehta") and rows["Opinion on the financial statements"] == "Unmodified" and rows["Key audit matters"] == "Revenue recognition; Inventory valuation"
    assert rows["Contingent liabilities not provided for (₹ Cr)"] == "40.00 at FY26; 36.00 a year earlier"
    bad = json.loads(json.dumps(NUMBERS))
    bad["audit"] = {"firm": None, "opinion": "Great", "kam": [], "emphasis": []}
    bad["lines"]["contingent"] = [None, None]
    assert ra.audit_block(bad, sc.printed_numbers(text), "(₹ in crore)", "FY26", "[AR]") is None


# --------------------------------------------------------------------------------------------------------------------------- blocks ----

def test_narrative_blocks_keep_printed_figures_drop_unprinted_ones_and_carry_page_tags():
    pages = report_pages()
    doc = ra.outline(pages)
    extract = ra.narrative_extract(doc)
    blocks = ra.narrative_blocks(NARRATIVE, extract, doc, "FY26", "standalone")
    by = {b["id"]: b for b in blocks}
    assert set(by) == {"ar_business", "ar_products", "ar_industry", "ar_outlook"} and by["ar_business"]["kind"] == "text" and len(by["ar_business"]["paras"]) == 3
    assert all(b["tag"].startswith("[AR p.") and "FY26" in b["foot"] for b in blocks) and by["ar_business"]["group"] == "Business and strategy"
    prod = dict((r[0], r[2]) for r in by["ar_products"]["rows"])
    assert prod["Pumps"] == "3,100 employees" and prod["Valves"] == "ninety percent"
    ind = {r[0]: r[2] for r in by["ar_industry"]["rows"]}
    assert ind["Market size"] == "8% a year" and ind["Bogus"] == "–", "73.4 is printed nowhere in the extract"


def test_wording_that_gives_a_view_is_dropped_whole():
    n = json.loads(json.dumps(NARRATIVE))
    n["blocks"]["business"]["paras"] = ["Alpha Pumps is a strong buy for long term investors and we recommend it.", "It makes pumps.", "It makes valves.", "It sells through dealers."]
    doc = ra.outline(report_pages())
    b = ra.narrative_blocks(n, ra.narrative_extract(doc), doc, "FY26", "standalone")
    assert all("recommend" not in " ".join(x.get("paras", [])) for x in b)


# ----------------------------------------------------------------------------------------------------------------------- the queue ----

def test_when_a_company_is_looked_at_again():
    now = lambda d: {"tried_at": f"{d}T10:00:00+00:00"}
    assert ra.due(None, TODAY)
    assert not ra.due({"state": "READ", **now("2026-12-01")}, TODAY) and ra.due({"state": "READ", **now("2025-12-01")}, TODAY)
    assert not ra.due({"state": "NO_REPORT", **now("2026-12-10")}, TODAY) and ra.due({"state": "NO_REPORT", **now("2026-11-10")}, TODAY)
    assert not ra.due({"state": "FAILED", "attempts": 1, **now("2026-12-20")}, TODAY) and ra.due({"state": "FAILED", "attempts": 1, **now("2026-12-10")}, TODAY)
    assert not ra.due({"state": "FAILED", "attempts": 3, **now("2026-01-10")}, TODAY), "three failed tries and the company is left alone"
    part = {"state": "READ", "partial": "true"}
    assert ra.due({**part, "attempts": 1, **now("2026-12-20")}, TODAY) and not ra.due({**part, "attempts": 1, **now("2026-12-22")}, TODAY), "a report missing its business sections is tried again the next day"
    assert not ra.due({**part, "attempts": 3, **now("2026-12-01")}, TODAY), "after three tries a partial read is accepted as it is"
    assert ra.due({"state": "READ", "source": {"partial": True}, "attempts": 0, **now("2026-12-20")}, TODAY) and not ra.due({"state": "READ", "partial": None, "attempts": 0, **now("2026-12-20")}, TODAY)


class Store:
    def __init__(self, stocks, watch=(), have=()):
        self.tables = {"stocks": stocks, "watchlist_items": [{"ticker": t} for t in watch], ra.TABLE: list(have)}
        self.upserts = []

    def select(self, table, params=None):
        rows = self.tables.get(table, [])
        if table == "stocks" and (params or {}).get("exchange") == "eq.NSE":
            rows = [r for r in rows if r.get("exchange") == "NSE"]
        return list(rows)

    def upsert(self, table, rows, on_conflict, ignore_duplicates=False):
        self.upserts.append((table, rows, on_conflict))
        for r in rows:
            self.tables[table] = [x for x in self.tables[table] if x["ticker"] != r["ticker"]] + [r]
        return len(rows)


STOCKS = [{"ticker": "OLDMAIN", "name": "Old Main Limited", "exchange": "NSE", "board": "MAIN", "listed_on": "2001-01-01", "market_cap_cr": None},
          {"ticker": "NEWMAIN", "name": "New Main Limited", "exchange": "NSE", "board": "MAIN", "listed_on": "2026-06-01", "market_cap_cr": None},
          {"ticker": "BIGMAIN", "name": "Big Main Limited", "exchange": "NSE", "board": "MAIN", "listed_on": "1995-01-01", "market_cap_cr": 90000},
          {"ticker": "SMECO", "name": "Sme Co Limited", "exchange": "NSE", "board": "SME", "listed_on": "2026-09-01", "market_cap_cr": None},
          {"ticker": "WATCHED", "name": "Watched Limited", "exchange": "NSE", "board": "SME", "listed_on": "2020-01-01", "market_cap_cr": None},
          {"ticker": "BSEONLY", "name": "Bse Only", "exchange": "BSE", "board": "MAIN", "listed_on": "2020-01-01", "market_cap_cr": None},
          {"ticker": "bad ticker", "name": "Bad", "exchange": "NSE", "board": "MAIN", "listed_on": None, "market_cap_cr": None}]


def test_the_queue_is_watchlist_first_then_main_board_then_sme_and_leaves_out_what_is_read():
    have = [{"ticker": "NEWMAIN", "state": "READ", "attempts": 0, "tried_at": "2026-12-01T00:00:00+00:00"}]
    got = ra.queue(Store(STOCKS, watch=["WATCHED", "BSEONLY"], have=have), TODAY)
    assert [c.ticker for c in got] == ["WATCHED", "BIGMAIN", "OLDMAIN", "SMECO"], "BSE-only and badly named tickers are left out, and a read company is not queued again"
    assert got[0].watched and not got[1].watched


# --------------------------------------------------------------------------------------------------------------------------- a run ----

ENV = {"GEMINI_API_KEY": KEY, "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SECRET_KEY": "sb_secret_x", "ANNUAL_MAX_NEW": "5"}
LIST = {"data": [{"toYr": "2026", "fileName": "https://nsearchives.nseindia.com/annual_reports/AR_26.pdf"}]}
PDF = "https://nsearchives.nseindia.com/annual_reports/AR_26.pdf"


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(ra, "page_texts", lambda data: report_pages())
    monkeypatch.setattr(ra, "quota_available", lambda net, key, models: True)
    yield


def go(monkeypatch, store, net, narrative=NARRATIVE, numbers=NUMBERS, env=None):
    calls = []
    monkeypatch.setattr(sc, "call_model", fake_model(calls, narrative, numbers))
    r = ra.run(env={**ENV, **(env or {})}, net=net, store=store, today=TODAY)
    return r, calls


def test_a_whole_run_reads_the_newest_report_stores_one_row_and_logs_counts_only(monkeypatch, pages):
    store = Store(STOCKS[:1] + STOCKS[3:4], watch=["SMECO"])
    net = Net({"SMECO": LIST, "OLDMAIN": LIST}, {PDF: b"%PDF-fake"})
    r, calls = go(monkeypatch, store, net)
    assert (r.read, r.no_report, r.failed, r.calls) == (2, 0, 0, 4) and len(calls) == 4, "two reports, a narrative call and a numbers call each"
    rows = {x["ticker"]: x for _t, rs, _c in store.upserts for x in rs}
    row = rows["SMECO"]
    assert row["state"] == "READ" and row["fy"] == "FY26" and row["read_on"] == "2026-12-22" and row["attempts"] == 0
    assert [b["id"] for b in row["blocks"]] == ["ar_business", "ar_products", "ar_industry", "ar_outlook", "ar_wc", "ar_audit"]
    assert row["source"]["url"] == PDF and row["source"]["basis"] == "standalone" and len(json.dumps(row["blocks"]).encode()) < ra.MAX_BLOCK_BYTES
    line = r.line()
    assert "SMECO" not in line and "OLDMAIN" not in line and "Old Main" not in line and "Sme Co" not in line and KEY not in line and "read 2" in line
    assert net.asked[0] == ra.NSE_PRIME or "annual-reports" not in net.asked[0], "NSE's own page is visited first so its cookies are set"
    assert "index=sme" in next(u for u in net.asked if "SMECO" in u), "an SME company's feed is asked first"
    r2, calls2 = go(monkeypatch, store, Net({"SMECO": LIST, "OLDMAIN": LIST}, {PDF: b"%PDF-fake"}))
    assert r2.queued == 0 and calls2 == [], "a company already read is not queued"


def test_a_company_with_no_report_listed_is_remembered_for_a_month(monkeypatch, pages):
    store = Store(STOCKS[:1])
    r, calls = go(monkeypatch, store, Net({}, {}))
    assert (r.read, r.no_report, r.calls) == (0, 1, 0) and calls == []
    assert store.tables[ra.TABLE][0]["state"] == "NO_REPORT" and store.tables[ra.TABLE][0]["blocks"] == []
    assert go(monkeypatch, store, Net({}, {}))[0].queued == 0


def test_a_download_that_fails_is_a_failed_try_and_a_file_with_no_text_too(monkeypatch, pages):
    store = Store(STOCKS[:1])
    r, _ = go(monkeypatch, store, Net({"OLDMAIN": LIST}, {}))
    assert r.failed == 1 and store.tables[ra.TABLE][0]["state"] == "FAILED" and store.tables[ra.TABLE][0]["attempts"] == 1
    monkeypatch.setattr(ra, "page_texts", lambda data: ["", ""])
    store2 = Store(STOCKS[:1])
    r2, calls = go(monkeypatch, store2, Net({"OLDMAIN": LIST}, {PDF: b"%PDF-x"}))
    assert r2.failed == 1 and calls == [] and store2.tables[ra.TABLE][0]["source"]["why"] == "no-text"


def test_nothing_is_downloaded_when_the_daily_model_quota_is_spent(monkeypatch, pages):
    monkeypatch.setattr(ra, "quota_available", lambda net, key, models: False)
    net = Net({"OLDMAIN": LIST}, {PDF: b"%PDF-fake"})
    r, calls = go(monkeypatch, Store(STOCKS[:1]), net)
    assert r.quota_spent and r.stopped == "model quota" and net.opened == [] and net.asked == [] and calls == []


def test_the_run_stops_when_the_exchange_refuses_and_when_the_cap_is_reached(monkeypatch, pages):
    class Refusing(Net):
        def get(self, url, gap=1.0, headers=None, timeout=20):
            from radar.watchlist_net import Resp
            if "api/annual-reports" in url:
                self.refused.add("www.nseindia.com")
                return Resp(403, "", "HTTP 403", url)
            return super().get(url, gap, headers, timeout)
    r, _ = go(monkeypatch, Store(STOCKS[:3]), Refusing())
    assert r.stopped == "the exchange refused" and r.looked == 1 and r.read == 0
    many = [{"ticker": f"T{i}", "name": f"T{i}", "exchange": "NSE", "board": "MAIN", "listed_on": f"2020-01-{i + 1:02d}", "market_cap_cr": None} for i in range(9)]
    r2, _ = go(monkeypatch, Store(many), Net({f"T{i}": LIST for i in range(9)}, {PDF: b"%PDF-fake"}), env={"ANNUAL_MAX_NEW": "3"})
    assert r2.read == 3 and r2.looked == 3 and r2.queued == 9


def test_a_model_that_returns_nothing_leaves_a_failed_row_not_an_empty_read(monkeypatch, pages):
    store = Store(STOCKS[:1])
    r, _ = go(monkeypatch, store, Net({"OLDMAIN": LIST}, {PDF: b"%PDF-fake"}), narrative=None, numbers=None)
    row = store.tables[ra.TABLE][0]
    assert r.failed == 1 and row["state"] == "FAILED" and row["blocks"] == [] and row["source"]["why"] == "nothing-read"


def test_not_configured_does_nothing():
    assert ra.run(env={}, store=None).configured is False


def test_the_row_matches_the_tables_own_rules():
    sql = (ra.Path(__file__).resolve().parent.parent / "sql" / "research_annual.sql").read_text(encoding="utf-8")
    assert "state in ('READ', 'NO_REPORT', 'FAILED')" in sql and f"pg_column_size(blocks) <= 120000" in sql and ra.MAX_BLOCK_BYTES < 120000
    assert ra.TABLE == "listed_annual" and ra.TICKER_RE.match("M&M") and not ra.TICKER_RE.match("bad ticker")


def test_the_workflow_is_pinned_read_only_and_holds_the_secrets_in_one_step_by_name():
    import re
    yaml = pytest.importorskip("yaml")
    path = ra.Path(__file__).resolve().parent.parent / ".github" / "workflows" / "research-annual.yml"
    text = path.read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"schedule", "workflow_dispatch"} and wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"] == {"group": "research-annual", "cancel-in-progress": False}, "its own queue: the DRHP drain keeps its group"
    (job,) = wf["jobs"].values()
    assert job["if"] == "vars.SUPABASE_URL != ''" and job["timeout-minutes"] <= 340
    holders = [s for s in job["steps"] if "env" in s]
    assert [h["run"] for h in holders] == ["python -m radar.research_annual"]
    env = holders[0]["env"]
    assert env["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}" and env["SUPABASE_URL"] == "${{ vars.SUPABASE_URL }}"
    assert int(env["ANNUAL_BUDGET_MINUTES"]) < job["timeout-minutes"]
    for step in job["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", step["uses"])
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", text) and "git push" not in text and "set -x" not in text


def test_a_report_whose_business_sections_could_not_be_read_is_stored_but_retried_the_next_day(monkeypatch, pages):
    """The model was busy on the narrative call: the numbers sections are kept, the row says it is partial, the attempt is counted, and the company is due again after a day."""
    store = Store(STOCKS[:1])
    net = Net({"OLDMAIN": LIST}, {PDF: b"%PDF-fake"})
    r, calls = go(monkeypatch, store, net, narrative=None)
    row = store.tables[ra.TABLE][0]
    assert r.read == 1 and row["state"] == "READ" and [b["id"] for b in row["blocks"]] == ["ar_wc", "ar_audit"]
    assert row["source"]["partial"] is True and row["source"]["narrative"] == "failed" and row["attempts"] == 1
    assert not ra.due(row, TODAY)
    assert ra.due({**row, "tried_at": "2026-12-21T10:00:00+00:00"}, TODAY)
    r2, _ = go(monkeypatch, store, Net({"OLDMAIN": LIST}, {PDF: b"%PDF-fake"}))
    assert r2.queued == 0, "not again on the same day"
    store.tables[ra.TABLE][0]["tried_at"] = "2026-12-20T10:00:00+00:00"
    r3, _ = go(monkeypatch, store, Net({"OLDMAIN": LIST}, {PDF: b"%PDF-fake"}))
    row = store.tables[ra.TABLE][0]
    assert r3.queued == 1 and r3.read == 1 and "partial" not in row["source"] and row["attempts"] == 0 and "ar_business" in [b["id"] for b in row["blocks"]], "the second try read everything and the row is whole"


def test_number_style_lakh_crore_lakh_counts_and_indian_grouping():
    assert ra.tidy("Over ₹9.15 lakh crore of assets") == "Over ₹915,000 crore of assets"
    assert ra.tidy("installed capacity exceeding 6.8 Lakh machine hours annually") == "installed capacity exceeding 680,000 machine hours annually"
    assert ra.tidy("sites of 1,50,000 sq. ft. and 5,63,000 sq. ft.") == "sites of 150,000 sq. ft. and 563,000 sq. ft."
    assert ra.tidy("order book of over INR 200 Crores") == "order book of over ₹200 crore"
    assert ra.tidy("a payment of ₹45 lakh") == "a payment of ₹45 lakh", "a rupee amount under one crore stays in lakh, as everywhere on the desk"
    assert ra.tidy("a market of USD 136 Billion") == "a market of USD 136 Billion", "a foreign-currency amount is shown as printed: the report gives no rate"


def test_the_stored_words_follow_the_desks_number_style_and_the_foot_names_no_lakh(monkeypatch):
    n = json.loads(json.dumps(NARRATIVE))
    n["blocks"]["outlook"]["rows"] = [["Pune plant expansion", "The plant is to be expanded to 6.8 Lakh machine hours a year", "Q3 FY27"]]
    doc = ra.outline(report_pages())
    # 6.8 is printed in the extract, as the printed-figure check requires
    extract = ra.narrative_extract(doc) + " 6.8 Lakh machine hours"
    b = {x["id"]: x for x in ra.narrative_blocks(n, extract, doc, "FY26", "standalone")}
    assert b["ar_outlook"]["rows"][0][1].endswith("680,000 machine hours a year")
    lakh = " ".join(report_pages(unit="lakh")[6:8])
    wcb = ra.working_capital(json.loads(json.dumps(NUMBERS)), sc.printed_numbers(lakh), lakh, "FY26", "[AR p.7]", "standalone")
    assert "lakh" not in wcb["foot"].lower() and "converted to crore" in wcb["foot"]


def test_a_report_with_no_management_discussion_section_still_gets_its_other_sections():
    """The first 25-report live run died on a report with no MD&A heading (KeyError in the footnote): the section's page is simply left out of the footnote."""
    pages = [p.replace("MANAGEMENT DISCUSSION AND ANALYSIS", "OVERVIEW").replace("Management Discussion and Analysis", "Overview") for p in report_pages()]
    doc = ra.outline(pages)
    assert "mdna" not in doc.span
    b = {x["id"]: x for x in ra.narrative_blocks(NARRATIVE, ra.narrative_extract(doc), doc, "FY26", "standalone")}
    assert "ar_industry" in b and "onward" not in b["ar_industry"]["foot"] and b["ar_industry"]["tag"] == "[AR]" and "onward" in b["ar_business"]["foot"]


def test_one_document_that_raises_is_a_failed_try_and_the_run_carries_on(monkeypatch, pages):
    boom = {"n": 0}
    real = ra.read_pages

    def read(pages_, name, *a, **k):
        boom["n"] += 1
        if boom["n"] == 1:
            raise KeyError("mdna")
        return real(pages_, name, *a, **k)
    monkeypatch.setattr(ra, "read_pages", read)
    many = [{"ticker": f"T{i}", "name": f"T{i}", "exchange": "NSE", "board": "MAIN", "listed_on": f"2020-01-{i + 1:02d}", "market_cap_cr": None} for i in range(3)]
    store = Store(many)
    r, _ = go(monkeypatch, store, Net({f"T{i}": LIST for i in range(3)}, {PDF: b"%PDF-fake"}))
    states = sorted(x["state"] for x in store.tables[ra.TABLE])
    assert r.read == 2 and r.failed == 1 and states == ["FAILED", "READ", "READ"] and r.notes == {"read error KeyError": 1}
    failed = next(x for x in store.tables[ra.TABLE] if x["state"] == "FAILED")
    assert failed["source"]["why"] == "error" and failed["source"]["error"] == "KeyError" and "mdna" not in json.dumps(failed)


def test_an_unexpected_error_for_one_company_never_ends_the_run(monkeypatch, pages):
    real = ra.find_reports
    seen = {"n": 0}

    def find(net, sym, board):
        seen["n"] += 1
        if seen["n"] == 1:
            raise ValueError("secret company text")
        return real(net, sym, board)
    monkeypatch.setattr(ra, "find_reports", find)
    many = [{"ticker": f"T{i}", "name": f"T{i}", "exchange": "NSE", "board": "MAIN", "listed_on": f"2020-01-{i + 1:02d}", "market_cap_cr": None} for i in range(3)]
    r, _ = go(monkeypatch, Store(many), Net({f"T{i}": LIST for i in range(3)}, {PDF: b"%PDF-fake"}))
    assert r.read == 2 and r.failed == 1 and r.notes == {"company error ValueError": 1} and "secret" not in r.line()


def test_a_company_listed_in_the_last_nine_months_waits_behind_the_ones_that_have_a_report():
    """NSE lists no annual report until a company's first annual meeting, so the newest listings are looked at after the established ones."""
    stocks = [{"ticker": "FRESHA", "exchange": "NSE", "board": "MAIN", "listed_on": "2026-11-20", "market_cap_cr": None},
              {"ticker": "FRESHB", "exchange": "NSE", "board": "MAIN", "listed_on": "2026-05-10", "market_cap_cr": None},
              {"ticker": "OLDER", "exchange": "NSE", "board": "MAIN", "listed_on": "2012-03-01", "market_cap_cr": None},
              {"ticker": "MIDDLE", "exchange": "NSE", "board": "MAIN", "listed_on": "2025-08-01", "market_cap_cr": None},
              {"ticker": "FRESHSME", "exchange": "NSE", "board": "SME", "listed_on": "2026-12-01", "market_cap_cr": None},
              {"ticker": "OLDSME", "exchange": "NSE", "board": "SME", "listed_on": "2021-01-01", "market_cap_cr": None}]
    got = [c.ticker for c in ra.queue(Store(stocks), TODAY)]
    assert got == ["MIDDLE", "OLDER", "FRESHA", "FRESHB", "OLDSME", "FRESHSME"], "newest of the established first, then the fresh ones; the main board still comes before the SME platform"
