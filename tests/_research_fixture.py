"""Shared test material for the Research Desk scanner and worker: a small real PDF built with reportlab, what a well-behaved model would answer for each pass, and fakes
for the store and the network. No network, no key, no database."""
from __future__ import annotations

import copy
import io
import json
import textwrap
from pathlib import Path

import pytest

from radar import research_scan as sc
from radar import research_worker as w

KEY = "AIzaSyFAKEFAKEFAKEFAKEFAKEFAKEFAKE12345"
ENV = {"GEMINI_API_KEY": KEY, "SUPABASE_URL": "https://abcdefghijkl.supabase.co", "SUPABASE_SECRET_KEY": "sb_secret_FAKEFAKEFAKEFAKEFAKE"}
FILLER = ("The company manufactures precision forged and machined components for defence, energy and industrial customers at its facilities. " * 3)


def make_pdf(pages: list[list[str]]) -> bytes:
    pytest.importorskip("reportlab")
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for lines in pages:
        y = 800
        for line in lines:
            for part in textwrap.wrap(line, 95) or [""]:
                c.setFont("Helvetica", 9)
                c.drawString(40, y, part)
                y -= 12
        c.showPage()
    c.save()
    return buf.getvalue()


def body(n: int = 6) -> list[str]:
    return [FILLER] * n


PL = ["RESTATED STATEMENT OF PROFIT AND LOSS", "(Rs. in lakhs)", "Particulars FY26 FY25 FY24",
      "Revenue from operations 22,952.70 18,996.10 20,482.40", "Other income 310.20 250.15 190.60", "Total income 23,262.90 19,246.25 20,673.00",
      "Cost of materials consumed 11,000.50 9,100.25 10,200.30", "Employee benefits expense 2,100.10 1,900.20 1,800.30", "Finance costs 450.40 520.60 610.70",
      "Depreciation and amortisation 700.80 650.90 600.15", "Other expenses 3,200.45 2,900.55 2,700.65", "Total expenses 17,452.25 15,072.50 15,912.10",
      "Profit before tax 5,810.65 4,173.75 4,760.90", "Total tax expense 1,500.10 1,100.20 1,250.30", "Profit after tax 4,310.55 3,073.55 3,510.60", "Earnings per share 12.10 9.50 8.10"]
BS = ["RESTATED STATEMENT OF ASSETS AND LIABILITIES", "(Rs. in lakhs)", "Particulars FY26 FY25 FY24",
      "Property, plant and equipment 8,000.50 7,000.40 6,500.30", "Inventories 5,100.35 4,300.45 3,900.55", "Trade receivables 6,200.65 5,100.75 4,800.85",
      "Total assets 25,000.75 21,000.60 19,000.45", "Equity share capital 500.00 400.00 300.00", "Total equity 14,000.20 10,500.15 8,000.10",
      "Total equity and liabilities 25,000.75 21,000.60 19,000.45"]
CF = ["RESTATED STATEMENT OF CASH FLOWS", "(Rs. in lakhs)", "Particulars FY26 FY25 FY24",
      "Net cash from operating activities 3,500.20 2,800.30 3,100.40", "Net cash used in investing activities (4,200.50) (3,000.60) (1,500.70)",
      "Net cash from financing activities 900.15 400.25 (1,200.35)", "Cash and cash equivalents at the end of the year 1,100.10 900.20 700.30"]
BUSINESS = [["OUR BUSINESS", "Overview of the company and its end-markets.", *body(2)],
            ["Our products: forged shafts and machined housings for defence, energy and railways. Raw materials: alloy steel billets and stainless steel bars from approved suppliers.",
             "Manufacturing process: heating, closed-die forging, heat treatment, machining and testing.", *body(2)],
            ["Our facilities and installed capacity", "Unit I Pune installed capacity 12,000 MT utilisation 62.5% area 10,000 sq. m", "Unit II Nashik installed capacity 9,000 MT utilisation 58.1% area 8,500 sq. m",
             "Customers: total customers 63 87 91. Top ten customers contributed 61.2% of revenue. Repeat customers 74.5%.",
             "Our people: 410 permanent employees and 120 contract workers; attrition 12.5%. Order book as on 31 March: 310.40 crore. Unexecuted orders 255.60 crore.", *body(2)]]
BASIS = ["BASIS FOR OFFER PRICE", "Comparison with listed industry peers", "Return on net worth 17.9% 14.1% 11.2%. EBITDA margin 26.4%.", "Name of the company Revenue from operations (Rs. crore) EPS P/E RoNW",
         "Bharat Forge Limited 15,678.20 18.4 62.5 14.1", "RK Forge Limited 2,345.60 21.2 28.4 17.9", "Azad Engineering Limited 482.30 12.9 71.8 11.2", *body(4)]
PAGES = [["VINIRTEST ENGINEERING LIMITED", "DRAFT RED HERRING PROSPECTUS", *body(6)],
         ["TABLE OF CONTENTS", "OUR BUSINESS ........ 3", "INDUSTRY OVERVIEW ........ 8", "BASIS FOR OFFER PRICE ........ 10"],
         *BUSINESS,
         ["OUR HISTORY AND CERTAIN CORPORATE MATTERS", "Key events: 1983 incorporation of the company; 2005 Unit I commissioned; 2019 Unit II commissioned.", *body(3)],
         ["INDUSTRY OVERVIEW", "The Indian forgings market was USD 12 billion in 2025 and is forecast at USD 18 billion by 2031, a CAGR of 6.5%, according to the cited report.",
         "Growth drivers: defence indigenisation and railway capacity addition. Restraints: volatile steel prices and power cost.", *body(4)],
         ["OBJECTS OF THE OFFER", "Capital expenditure Rs. 95.00 crore of which Rs. 10.00 crore was already deployed. Working capital Rs. 50.00 crore. General corporate purposes Rs. 39.00 crore. Fresh issue Rs. 184.00 crore. Offer for sale Rs. 60.00 crore. Total offer Rs. 244.00 crore. FY27 Rs. 70.00 crore FY28 Rs. 25.00 crore. General corporate purposes shall not exceed 25% of the gross proceeds. Qualified institutional buyers 50% Retail 35%. Lot size 100 shares.", *body(3)],
         BASIS,
         ["GOVERNMENT AND OTHER APPROVALS", "The company holds ISO 9001 and AS9100 certificates and a factory licence.", *body(3)],
         ["THE OFFER", "Equity shares outstanding prior to the offer 21,36,00,000. Equity shares outstanding after the offer 28,36,30,000. Fresh issue Rs. 184.00 crore.", *body(2)],
         ["MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS", "Revenue by geography (Rs. crore) India sales 185.44 173.88 198.27 Export sales 40.08 16.08 6.55",
          "Revenue by industry Oil and gas 94.01 104.00 114.40 share 45.9% Defence 60.50 40.20 30.10 share 29.5%",
          "Cost of materials consumed 120.40 105.20 98.60 (58.8% of income). Revenue rose on higher defence volumes and fell back on lower export sales of 6.55 crore.", *body(2)],
         ["FINANCIAL INFORMATION", "Related party transactions: purchases from Founder Steels Private Limited Rs. 4.10 crore in FY26.", *body(3)], PL, BS, CF, ["LEGAL AND OTHER INFORMATION", *body(3)],
         ["OUR MANAGEMENT", "The chairman founded the company and has thirty years of experience in forging operations.", *body(2)],
         ["OUR PROMOTERS AND PROMOTER GROUP", "Mr A Founder, aged 58, is the promoter and chairman. He is also a director of Founder Steels Private Limited, a group company.", *body(1)],
         ["CAPITAL STRUCTURE", "Pre-offer shareholding: Promoters 15,00,00,000 shares 70.2%. Public 6,36,00,000 shares 29.8%. Post-offer promoters 52.9%.",
          "On 12 March 2025 the company allotted 1,20,000 equity shares to an investor at Rs. 125.00 per share.", *body(1)],
         ["RISK FACTORS", "The top ten customers account for 61.2% of revenue. Steel prices move with the market and the company has no long-term supply contract.", *body(2)],
         ["OUTSTANDING LITIGATION AND MATERIAL DEVELOPMENTS", "The statutory auditor is a peer-reviewed firm. Related-party purchases from a group company are disclosed.",
          "Outstanding tax proceedings against the company: 4 cases involving Rs. 2.40 crore.", *body(2)]]

GOOD_FIN = {"entity": "corporate", "unit": "lakh", "periods": ["FY26", "FY25", "FY24"],
            "pl": {"rev_ops": [22952.70, 18996.10, 20482.40], "other_income": [310.20, 250.15, 190.60], "total_income": [23262.90, 19246.25, 20673.00],
                   "employee": [2100.10, 1900.20, 1800.30], "fin": [450.40, 520.60, 610.70], "dep": [700.80, 650.90, 600.15], "total_exp": [17452.25, 15072.50, 15912.10],
                   "pbt": [5810.65, 4173.75, 4760.90], "tax": [1500.10, 1100.20, 1250.30], "pat": [4310.55, 3073.55, 3510.60]},
            "bs": {"ppe": [8000.50, 7000.40, 6500.30], "inventories": [5100.35, 4300.45, 3900.55], "receivables": [6200.65, 5100.75, 4800.85],
                   "total_assets": [25000.75, 21000.60, 19000.45], "share_cap": [500.00, 400.00, 300.00], "total_equity": [14000.20, 10500.15, 8000.10],
                   "total_el": [25000.75, 21000.60, 19000.45]},
            "cf": {"cfo": [3500.20, 2800.30, 3100.40], "cfi": [-4200.50, -3000.60, -1500.70], "cff": [900.15, 400.25, -1200.35]}}
GOOD_STORY = {"sector": "Forgings and precision engineering", "blocks": {
    "business": {"paras": ["The company makes forged and machined components for defence, energy and railway customers.", "It operates two manufacturing units."]},
    "journey": {"items": [{"y": "1983", "t": "Incorporation", "d": "The company was incorporated."}, {"y": "2005", "t": "Unit I", "d": "Unit I was commissioned."},
                          {"y": "2019", "t": "Unit II", "d": "Unit II was commissioned."}]},
    "products": {"cols": ["End-market", "Products or components", "What they do"], "rows": [["Defence", "Forged shafts", "Transmit torque"], ["Energy", "Machined housings", "Enclose rotating parts"],
                                                                                          ["Railways", "Forged shafts", "Transmit torque"]]},
    "raw_materials": {"items": ["Alloy steel billets from approved suppliers", "Stainless steel bars"]},
    "process": {"paras": ["Billets are heated and forged in closed dies, heat treated, machined and tested."]},
    "technologies": {"cols": ["Technology", "What it is", "Disclosed capability"], "rows": [["Closed-die forging", "Metal is pressed into a shaped die", "Up to 1,400 kg"]]},
    "model": {"steps": [{"t": "Customer requirement", "d": "A customer specifies the part."}, {"t": "Forging", "d": "The part is forged."}, {"t": "Machining and testing", "d": "The part is machined and tested."},
                        {"t": "Delivery", "d": "The part is shipped."}]}}}
GOOD_FOOTPRINT = {"blocks": {
    "facilities": {"cols": ["Unit", "Location", "Installed capacity (MT)", "Area (sq. m)", "Processes"],
                   "rows": [["Unit I", "Pune", "12,000", "10,000", "Forging and machining"], ["Unit II", "Nashik", "9,000", "8,500", "Forging"]]},
    "capacity": {"cols": ["Unit", "Utilisation"], "rows": [["Unit I", "62.5%"], ["Unit II", "58.1%"]]},
    "customers": {"cols": ["Particulars", "FY24", "FY25", "FY26"], "rows": [["Total customers", "63", "87", "91"], ["Top ten customers share of revenue", "–", "–", "61.2%"]]},
    "geography": {"cols": ["Particulars (Rs Cr)", "FY24", "FY25", "FY26"], "rows": [["India sales", "198.27", "173.88", "185.44"], ["Export sales", "6.55", "16.08", "40.08"]]},
    "segments": {"cols": ["Industry (Rs Cr)", "FY24", "FY25", "FY26", "Latest share"], "rows": [["Oil and gas", "114.40", "104.00", "94.01", "45.9%"], ["Defence", "30.10", "40.20", "60.50", "29.5%"]]}}}
GOOD_MARKET = {"blocks": {
    "industry": {"cols": ["Market", "Latest size", "Forecast size", "Forecast CAGR"], "rows": [["Indian forgings", "USD 12 billion (2025)", "USD 18 billion by 2031", "6.5%"]]},
    "value_chain": {"stages": [{"t": "Steel suppliers", "d": "Bars and billets."}, {"t": "Forgers and machinists", "d": "The company makes and finishes parts.", "you": True}, {"t": "Equipment makers", "d": "Assemble the parts."},
                               {"t": "End users", "d": "Defence, energy and rail operators."}]},
    "certifications": {"cols": ["Certification or licence", "Relevance"], "rows": [["ISO 9001", "Quality management"], ["AS9100", "Aerospace quality"]]}}}
GOOD_OFFER = {"blocks": {},
              "valuation": {"shares_pre": 213600000, "shares_post": 283630000, "fresh_issue": 184.0, "fresh_unit": "crore", "price_floor": None, "price_cap": None},
              "peers": [
                  {"name": "Bharat Forge Limited", "ticker": "BHARATFORG", "products": "Forged and machined components for vehicles and industry.", "end_markets": ["defence", "railways"],
                   "figures": {"revenue": 15678.2, "pat_pct": None, "roe_pct": 14.1, "pe": 62.5}, "unit": "crore", "asof": "FY25"},
                  {"name": "RK Forge Limited", "ticker": "RKFORGE", "products": "Forgings and rolled rings.", "end_markets": ["railways"], "figures": {"revenue": 2345.6, "pe": 28.4}, "unit": "crore", "asof": "FY25"},
                  {"name": "Azad Engineering Limited", "ticker": "AZAD", "products": "Turbine and aerospace components.", "end_markets": ["energy"], "figures": {"revenue": 999.9, "pe": 71.8}, "unit": "crore", "asof": "FY25"}]}
GOOD_OBJECTS = {"blocks": {"objects": {
    "issue": {"total": 244.0, "fresh": 184.0, "ofs": 60.0, "unit": "crore"},
    "uses": [{"item": "Capital expenditure for a new forging line", "class": "capex", "amount": 95.0, "unit": "crore", "by_year": {"FY27": 70.0, "FY28": 25.0}, "spent": 10.0, "note": "Plant and machinery as per quotations"},
             {"item": "Funding working capital requirements", "class": "working_capital", "amount": 50.0, "unit": "crore"},
             {"item": "General corporate purposes", "class": "general", "amount": 39.0, "unit": "crore"}],
    "sellers": [{"name": "A Promoter", "kind": "promoter", "amount": 60.0, "unit": "crore"}],
    "reservation": [{"category": "Qualified institutional buyers", "pct": 50}, {"category": "Retail", "pct": 35}],
    "gcp_limit": "General corporate purposes shall not exceed 25% of the gross proceeds.",
    "terms": [["Lot size", "100 shares"]],
    "why": "The document ties most of the fresh issue to one new line.", "verify": "Ask for the quotations behind the capital expenditure."}}}
GOOD_QUESTIONS = {"blocks": {"questions": {"groups": [{"theme": "Capacity", "items": ["When will Unit II reach full utilisation?", "What limits utilisation at Unit I today?"]},
                                                       {"theme": "Customers", "items": ["How is the top ten customer share expected to move?"]}]},
                                    "summary": {"intro": "The company forges and machines components for industrial customers and offers fresh shares.", "cols": ["Question", "Where it stands", "Block"],
                                                "rows": [["How concentrated is revenue?", "The top ten customers are 61.2% of revenue", "Where the business is concentrated"], ["What does the offer fund?", "Capital expenditure and working capital", "Objects of the offer"]]}}}
GOOD_PROFILE = {"blocks": {
    "company": {"paras": ["The company is a forgings and precision machining business serving defence, energy and rail customers.", "It does not sell finished vehicles or complete valves.",
                          "It was founded by two promoters and has one subsidiary.", "No restructuring changes the perimeter of the offer."], "why": "The document describes it as a build-to-print supplier.", "verify": "Ask for the list of group companies."},
    "how_money": {"steps": [{"t": "Customer drawing", "d": "A customer sends a drawing and a purchase order."}, {"t": "Make", "d": "The company forges and machines the part."},
                            {"t": "Deliver", "d": "The part is shipped against the order."}, {"t": "Payment", "d": "The customer pays on credit terms."}], "foot": "Does most revenue come from repeat orders or one-time supply?"},
    "management": {"cols": ["Person", "Role", "Experience", "Relevant expertise", "Gap or open point"], "rows": [["A Promoter", "Chairman", "Founded the company", "Forging operations", "Succession is not described"]]},
    "strategy": {"cols": ["Strategy the document states", "What it says", "The question it raises", "Funded by the offer?"], "rows": [["Add forging capacity", "A new unit is planned", "When will it reach full utilisation?", "Yes, in part"]]},
    "concentration": {"cols": ["Dependence", "Latest", "Earlier", "What one event could stop"], "rows": [["Top ten customers share of revenue", "61.2%", "–", "A loss of orders would cut revenue"]]}}}
GOOD_RISK = {"blocks": {"risks": {"cols": ["Risk", "Category", "What the document says", "Early-warning signal"],
                                  "rows": [["Dependence on few customers", "Customer", "The top ten customers account for most revenue", "Order book from the top customers"], ["Raw material prices", "Supplier", "Steel prices move with the market", "Steel price index"]],
                                  "why": "The company sells to a small set of industrial buyers."}}}
GOOD_GOV = {"blocks": {"governance": {"cols": ["Item", "What the document discloses", "Amount (Rs Cr)", "Why it matters"], "rows": [["Statutory auditor", "A peer-reviewed firm", "–", "Opinion and tenure"], ["Related-party transactions", "Purchases from a group company", "–", "Pricing between related parties"]]}}}
STOCKS = [{"ticker": "BHARATFORG", "name": "Bharat Forge Limited"}, {"ticker": "RKFORGE", "name": "RK Forge Limited"}]
GOOD_GLOSSARY = {"blocks": {"glossary": {"items": [
    {"t": "Closed-die forging", "k": "Process", "d": "Shaping heated steel inside a shaped die so the part comes out close to its final form."},
    {"t": "Unit I", "k": "Facility", "d": "The company's plant at Pune."}, {"t": "Unit II", "k": "Facility", "d": "The company's plant at Nashik."},
    {"t": "Made-up Brand", "k": "Brand", "d": "A term the document never uses."}, {"t": "IPO", "k": "Other", "d": "Generic."}]}}}
GOOD_DEEP_A = {"blocks": {"claims": {"cols": ["Strength claimed", "Evidence the document gives", "Open point"], "rows": [["Long operating experience", "The chairman has thirty years in forging", "How much of it is in defence?"]]},
                          "people": {"cols": ["Function or category", "Headcount", "Note"], "rows": [["Permanent employees", "410", "–"], ["Contract workers", "120", "Attrition 12.5%"]]},
                          "order_book": {"cols": ["Particulars", "FY24", "FY25", "FY26"], "rows": [["Order book as on 31 March (Rs Cr)", "–", "–", "310.40"], ["Unexecuted orders (Rs Cr)", "–", "–", "255.60"]]},
                          "cost_structure": {"cols": ["Cost line", "FY24", "FY25", "FY26"], "rows": [["Materials consumed (Rs Cr)", "98.60", "105.20", "120.40"]]},
                          "results_drivers": {"items": ["Revenue rose on higher defence volumes", "Export sales fell to Rs 6.55 crore"]}}}
GOOD_DEEP_B = {"blocks": {"shareholding": {"cols": ["Holder", "Shares before the offer", "% before", "% after"], "rows": [["Promoters", "15,00,00,000", "70.2%", "52.9%"], ["Public", "6,36,00,000", "29.8%", "–"]]},
                          "capital_history": {"cols": ["Date", "Event", "Shares", "Price per share (Rs)", "Allottee or transferor"], "rows": [["12 March 2025", "Allotment", "1,20,000", "125.00", "An investor"]]},
                          "kpis": {"cols": ["Indicator", "FY24", "FY25", "FY26"], "rows": [["Return on net worth (%)", "11.2", "14.1", "17.9"], ["EBITDA margin (%)", "–", "–", "26.4"]]},
                          "promoters": {"cols": ["Promoter", "Background", "Other ventures or interests", "Open point"], "rows": [["Mr A Founder", "Chairman, aged 58", "Director of Founder Steels Private Limited", "Related business dealings"]]}}}
GOOD_DEEP_C = {"blocks": {"litigation": {"cols": ["Type", "Against", "Cases", "Amount involved (Rs Cr)", "Note"], "rows": [["Tax", "Company", "4", "2.40", "–"]]},
                          "related_party": {"cols": ["Party and relationship", "Nature of transaction", "FY24", "FY25", "FY26"], "rows": [["Founder Steels Private Limited, group company", "Purchases", "–", "–", "4.10"]]},
                          "industry_drivers": {"cols": ["Driver or constraint", "What the industry section says", "Figure given"], "rows": [["Defence indigenisation", "Demand driver named in the industry section", "–"], ["Steel prices", "Restraint named in the industry section", "–"]]}}}
GOOD_CATALYSTS = {"blocks": {"catalysts": {"pos": [{"when": "Q2 FY27", "event": "A second forging line at Unit II is due to be commissioned.", "cr": 60.0, "source": "Objects of the offer"},
                                                    {"when": "On listing", "event": "Rs 25.00 crore of borrowings are to be repaid from the fresh issue.", "cr": 25.0, "source": "Objects of the offer"},
                                                    {"when": "Not dated", "event": "An approval for a defence supply contract is held by the company.", "source": "Business"}],
                                          "neg": [{"when": "FY28", "event": "The licence for the Unit I site comes up for renewal.", "source": "Risk factors"},
                                                  {"when": "Open", "event": "Tax proceedings with an amount involved of Rs 2.40 crore are pending.", "cr": 2.4, "source": "Litigation"},
                                                  {"when": "Open", "event": "The made-up supplier demand of Rs 31337.31 crore is outstanding.", "cr": 31337.31, "source": "Litigation"}]}}}
GOOD_STORY2 = {"blocks": {k: v for k, v in GOOD_STORY["blocks"].items() if k in ("raw_materials", "process", "technologies", "model")}}
GOOD_CORE = {"sector": GOOD_STORY["sector"], "blocks": {k: v for k, v in GOOD_STORY["blocks"].items() if k in ("business", "products")}}
GOOD_STORY1 = {"sector": GOOD_STORY["sector"], "blocks": {k: v for k, v in GOOD_STORY["blocks"].items() if k in ("business", "journey", "products")}}
GOOD_SITES = {"blocks": {k: v for k, v in GOOD_FOOTPRINT["blocks"].items() if k in ("facilities", "capacity")}}
GOOD_FOOTPRINT = {"blocks": {k: v for k, v in GOOD_FOOTPRINT["blocks"].items() if k in ("customers", "geography", "segments")}}
ANSWERS = {"profile": GOOD_PROFILE, "risk": GOOD_RISK, "gov": GOOD_GOV, "sites": GOOD_SITES, "story": GOOD_STORY1, "story2": GOOD_STORY2, "core": GOOD_CORE, "footprint": GOOD_FOOTPRINT, "market": GOOD_MARKET, "offer": GOOD_OFFER, "objects": GOOD_OBJECTS, "glossary": GOOD_GLOSSARY, "deep_a": GOOD_DEEP_A, "deep_b": GOOD_DEEP_B, "deep_c": GOOD_DEEP_C, "catalysts": GOOD_CATALYSTS, "fin": GOOD_FIN, "questions": GOOD_QUESTIONS}


def which(body: dict) -> str:
    system = body["systemInstruction"]["parts"][0]["text"]
    if system.startswith("You read the restated"):
        return "fin"
    if system.startswith("You write diligence"):
        return "questions"
    return next(n for n in ("story", "story2", "core", "profile", "risk", "gov", "sites", "footprint", "market", "offer", "objects", "glossary", "deep_a", "deep_b", "deep_c", "catalysts") if sc.SHAPES[n] in system)


def model(calls: list, **over):
    """A stand-in for call_model: answers each pass from ANSWERS (override any by name; None means the call fails; a callable decides per call)."""
    answers = {**ANSWERS, **over}
    if over.get("story") is not None and "story2" not in over:      # a test that sets the whole story answer controls the process-side blocks too
        answers["story2"] = {"blocks": {}}

    def call(net, key, name, body, timeout=60):
        if body is w.PING:                     # the worker's one-request check that the day's quota is not spent: not a pass, not counted
            return {}, "ok"
        calls.append(body)
        obj = answers[which(body)]
        if callable(obj):
            return obj(body)
        return (copy.deepcopy(obj), "ok") if obj is not None else (None, "failed")
    return call


class FakeStore:
    def __init__(self, existing=None, stocks=STOCKS, full=None):
        self.rows = {r["slug"]: r for r in existing or []}
        self.full = full or {}
        self.stocks, self.upserts, self.updates, self.selects, self.deletes = stocks, [], [], 0, []

    def select(self, table, params=None):
        self.selects += 1
        if table != "research_dossiers":
            return []
        slug = ((params or {}).get("slug") or "").removeprefix("eq.")
        if slug:
            return [self.full[slug]] if slug in self.full else []
        return list(self.rows.values())

    def select_in(self, table, column, values, params=None, size=100):
        return [r for r in self.stocks if r[column] in set(values)]

    def upsert(self, table, rows, on_conflict, ignore_duplicates=False):
        self.upserts.append((table, rows, on_conflict))
        return len(rows)

    def update(self, table, params, values):
        self.updates.append((table, params, values))

    def delete(self, table, params):
        self.deletes.append((table, params))


class FakeNet(w.PdfNet):
    def __init__(self, pdfs: dict, head_off: int = 0):
        super().__init__(sleep=lambda s: None)
        self.pdfs, self.head_off, self.opened, self.heads = pdfs, head_off, 0, 0

    def get_document(self, url):
        self.opened += 1
        return self.pdfs.get(url)

    def head_length(self, url):
        self.heads += 1
        return len(self.pdfs[url]) + self.head_off if url in self.pdfs and self.pdfs[url] else None


def url(i: int = 0) -> str:
    return f"https://nsearchives.nseindia.com/emerge/corporates/content/co{i}.pdf"


def state(tmp_path: Path, n: int = 1, **extra) -> Path:
    seen = {f"co{i}|drhp_filed": {"event": "drhp_filed", "company": f"Test Company {i} Limited", "filed_on": f"2026-11-{i + 1:02d}",
                                  "documents": [{"label": "DRHP file on NSE", "url": url(i)}], "info": {"sector": "Engineering"}, **extra} for i in range(n)}
    p = tmp_path / "state.json"
    p.write_text(json.dumps({"seen": seen}), encoding="utf-8")
    return p


def go(tmp_path, pdf, monkeypatch, n=1, store=None, env=None, net=None, head_off=0, **over):
    calls: list = []
    monkeypatch.setattr(sc, "call_model", model(calls, **over))
    store = store if store is not None else FakeStore()
    net = net or FakeNet({url(i): pdf for i in range(n)}, head_off)
    report = w.run(env={**ENV, **(env or {})}, state_path=state(tmp_path, n), net=net, store=store)
    return report, store, net, calls


def texts(node, key=""):
    """Every string a reader would see: values only, and not the page tags such as [D p.3], which are ours."""
    if isinstance(node, str):
        if key != "tag":
            yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from texts(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from texts(v, key)


ROOT = Path(__file__).resolve().parent.parent
