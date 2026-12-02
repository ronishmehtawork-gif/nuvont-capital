"""Screener company-page markup, as observed on the live site (a results table's head carries data-date-key, a row that
opens a breakdown has a button with a trailing "+", the growth line is a hidden row, the last row links a filing)."""
from __future__ import annotations

PERIODS_Q = ["Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025"]
PERIODS_Y = ["Mar 2023", "Mar 2024", "Mar 2025", "TTM"]


def _label(text: str, expands: bool) -> str:
    if expands:
        return f'<td class="text"><button class="button-plain" onclick="Company.showSchedule(\'{text}\', \'quarters\', this)">{text}&nbsp;<span class="blue-icon">+</span></button></td>'
    return f'<td class="text">{text}</td>'


def table(section_id: str, sub: str, periods: list[str], rows: list[tuple[str, list[str], bool]], growth: str, tail: str) -> str:
    head = "".join(f'<th class="" data-date-key="2025-01-0{i + 1}">\n   {p}\n  </th>' for i, p in enumerate(periods))
    body = []
    for i, (label, cells, expands) in enumerate(rows):
        tds = "".join(f'<td class="">\n  {c}\n </td>' for c in cells)
        body.append(f'<tr class="{"stripe" if i % 2 == 0 else ""}">{_label(label, expands)}{tds}</tr>')
        if label == "Sales":
            body.append(f'<tr class="stripe compact font-size-13" data-sales-growth="" hidden=""><td class="text ink-600">{growth}</td>'
                        + "".join('<td class=" font-weight-500 up">\n +4%\n </td>' for _ in periods) + "</tr>")
    body.append('<tr class="font-size-14 ink-600"><td class="text ink-600">' + tail + "</td>"
                + "".join('<td class="hover-link"><a href="/company/source/quarter/1/9/2023/"><i class="icon-file-pdf"></i></a></td>' for _ in periods) + "</tr>")
    return (f'<section id="{section_id}" class="card card-large"><h2>Results</h2><p class="sub">{sub}</p>'
            f'<div class="responsive-holder"><table class="data-table"><thead><tr><th class="text"></th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div></section>')


QUARTERLY_ROWS = [
    ("Sales", ["231,886", "2,40,100", "251,000", "260,500.5"], True),
    ("Expenses", ["190,918", "199,000", "205,100", "212,000"], True),
    ("Operating Profit", ["40,968", "41,100", "45,900", "48,500.5"], False),
    ("OPM %", ["18%", "17%", "18%", "19%"], False),
    ("Other Income", ["3,000", "", "3,400", "2,900"], True),
    ("Interest", ["5,100", "5,200", "5,300", "5,400"], False),
    ("Depreciation", ["4,400", "4,500", "4,600", "4,700"], False),
    ("Profit before tax", ["34,468", "33,400", "39,400", "41,300.5"], False),
    ("Tax %", ["25%", "24%", "-3%", "26%"], False),
    ("Net Profit", ["26,000", "25,500", "30,100", "30,700"], True),
    ("EPS in Rs", ["19.2", "18.85", "22.3", "-0.5"], False),
]
ANNUAL_ROWS = [
    ("Sales", ["874,000", "900,000", "950,000", "1,000,000"], True),
    ("Operating Profit", ["120,000", "130,000", "140,000", "150,000"], False),
    ("OPM %", ["14%", "14%", "15%", "15%"], False),
    ("Net Profit", ["70,000", "75,000", "80,000", "85,000"], True),
    ("EPS in Rs", ["50.1", "55.2", "60", "63.5"], False),
    ("Dividend Payout %", ["10%", "10%", "11%", ""], False),
]


def results_html(sub: str = "Consolidated Figures in Rs. Crores / View Standalone", quarterly=None, annual=None) -> str:
    q = QUARTERLY_ROWS if quarterly is None else quarterly
    a = ANNUAL_ROWS if annual is None else annual
    return (table("quarters", sub, PERIODS_Q, q, "YoY Sales growth", "Raw PDF") if q else "") + \
           (table("profit-loss", sub, PERIODS_Y, a, "Sales growth", "Raw PDF") if a else "")


def company_info(cid: int | str = 2726) -> str:
    return f'<div data-company-id="{cid}" data-warehouse-id="6598251" data-consolidated="true" id="company-info"></div>'


def chart_json(pairs: list[tuple[str, str]]) -> str:
    import json
    return json.dumps({"datasets": [{"metric": "Price", "label": "Price", "values": [list(p) for p in pairs], "meta": {"is_weekly": True, "note": "Prices from NSE."}}]})
