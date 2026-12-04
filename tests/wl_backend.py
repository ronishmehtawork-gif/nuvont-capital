"""A stand-in for the team's Supabase project, for browser tests of the Watchlist Desk page. Nothing here is real.

Every company, price, filing and headline below is invented and says so ("Demo ..."). The fake answers the few
PostgREST and GoTrue calls the page makes, checks the headers a real project would (the publishable key in `apikey`, the
member's own token in `Authorization`), applies the row-level rules that matter to the page (own rows, admin-only Desk Core,
list sizes) and records every request so a test can look at what the page sent."""
from __future__ import annotations

import json
import random
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parent.parent
HOST = "abcdefghijkl.supabase.co"
URL = "https://" + HOST
PUBLISHABLE = "sb_publishable_TESTKEYTESTKEYTESTKEY"
# A Tuesday, 11:30 in Mumbai: the market is open, so the page shows its live-prices state.
NOW = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}

ANALYST = {"id": "11111111-1111-4111-8111-111111111111", "email": "analyst@nuvont.test", "password": "correct horse battery", "name": "Demo Analyst", "admin": False}
ADMIN = {"id": "22222222-2222-4222-8222-222222222222", "email": "admin@nuvont.test", "password": "staple battery horse", "name": "Demo Desk Admin", "admin": True}


def _iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def _spark(ticker: str, last: float, up: bool) -> list[float]:
    rng = random.Random(ticker)
    pts, v = [], last * (0.88 if up else 1.12)
    for _ in range(29):
        v *= 1 + rng.uniform(-0.018, 0.022 if up else 0.016)
        pts.append(round(v, 2))
    return pts + [last]


def _stock(t, name, ltp, prev, sector, industry, mcap, pe, roe, roce, exchange="NSE", segment="M", source="yahoo", code=None, up=True,
           board=None, isin=None, bse_symbol=None, vwap=None, upper=None, lower=None, asof_min=11):
    return {
        "ticker": t, "name": name, "exchange": exchange, "segment": segment, "sector": sector, "industry": industry, "bse_code": code,
        "screener_url": f"https://www.screener.in/company/{t}/consolidated/" if exchange == "NSE" else None,
        "ltp": ltp, "prev_close": prev, "day_open": prev, "day_high": round(max(ltp, prev) * 1.012, 2) if ltp else None,
        "day_low": round(min(ltp, prev) * 0.988, 2) if ltp else None, "w52_high": round(ltp * 1.27, 2) if ltp else None,
        "w52_low": round(ltp * 0.62, 2) if ltp else None, "volume": 1834220 if ltp else None, "quote_source": source if ltp else None,
        "quote_asof": _iso(asof_min) if ltp else None, "sparkline_json": _spark(t, ltp, up) if ltp else [], "market_cap_cr": mcap, "pe": pe,
        "roe_pct": roe, "roce_pct": roce, "fundamentals_asof": _iso(60 * 20) if mcap else None,
        "asset_class": "EQUITY", "board": board or ("SME" if segment == "S" else "MAIN" if exchange == "NSE" else None), "unit_label": "INR",
        # the broker columns (sql/watchlist_broker_and_gate.sql): the ISIN and BSE symbol, and a live quote's VWAP and circuit band
        "isin": isin, "bse_symbol": bse_symbol, "vwap": vwap, "upper_circuit": upper, "lower_circuit": lower,
    }


def _bench(t, name, ltp, prev, unit, kind, up=True):
    """An index or a commodity as the database holds it: exchange BENCH, segment X, no company figures, a unit instead of rupees."""
    return {
        "ticker": t, "name": name, "exchange": "BENCH", "segment": "X", "sector": None, "industry": None, "bse_code": None, "screener_url": None,
        "asset_class": kind, "board": None, "unit_label": unit,
        "ltp": ltp, "prev_close": prev, "day_open": round(prev * 1.002, 2), "day_high": round(max(ltp, prev) * 1.006, 2), "day_low": round(min(ltp, prev) * 0.994, 2),
        "w52_high": round(ltp * 1.18, 2), "w52_low": round(ltp * 0.81, 2), "volume": None, "quote_source": "yahoo", "quote_asof": _iso(11),
        "sparkline_json": _spark(t, ltp, up), "market_cap_cr": None, "pe": None, "roe_pct": None, "roce_pct": None, "fundamentals_asof": None,
    }


def demo_benchmarks() -> list[dict]:
    return [
        _bench("IDX-NIFTY50", "NIFTY 50", 25184.60, 25061.20, "pts", "INDEX"),
        _bench("IDX-SENSEX", "SENSEX", 82210.35, 81902.80, "pts", "INDEX"),
        _bench("IDX-NIFTYBANK", "NIFTY BANK", 55120.90, 55340.15, "pts", "INDEX", up=False),
        _bench("IDX-INDIAVIX", "INDIA VIX", 13.84, 14.21, "pts", "INDEX", up=False),
        _bench("IDX-NIFTYIT", "NIFTY IT", 39870.45, 39512.30, "pts", "INDEX"),
        _bench("CMD-GOLD", "Gold", 2648.30, 2631.90, "USD/oz", "COMMODITY"),
        _bench("CMD-CRUDEWTI", "Crude Oil WTI", 71.42, 72.18, "USD/bbl", "COMMODITY", up=False),
        _bench("CMD-COTTON", "Cotton", 68.45, 68.10, "USc/lb", "COMMODITY"),
    ]


def demo_stocks() -> list[dict]:
    return [
        _stock("DEMOFORGE", "Demo Forge Industries Ltd", 1284.55, 1262.10, "Capital Goods", "Industrial Machinery", 18420.6, 31.4, 17.2, 22.8),
        _stock("DEMOPHARMA", "Demo Pharma Labs Ltd", 842.30, 851.95, "Healthcare", "Pharmaceuticals", 9210.4, 24.9, 14.1, 18.6, up=False),
        _stock("DEMOTEXT", "Demo Textiles Ltd", 318.75, 309.40, "Textiles", "Apparel", 2144.9, 14.2, 11.8, 15.3),
        _stock("DEMOBANK", "Demo Small Finance Bank Ltd", 612.00, 618.25, "Financials", "Small Finance Banks", 14390.2, 12.6, 13.4, 9.1, up=False),
        _stock("DEMOAUTO", "Demo Auto Components Ltd", 2410.80, 2386.00, "Automobile", "Auto Components", 11877.3, 38.0, 19.5, 25.2),
        _stock("DEMOGREEN", "Demo Green Energy Ltd", 96.40, 93.10, "Power", "Renewable Energy", 5320.0, 45.3, 8.2, 9.9),
        _stock("DEMOPACK", "Demo Packaging SME Ltd", 142.00, 139.00, "Packaging", "Paper and Packaging", 186.4, 17.5, 16.0, 20.4, segment="S", source="bhavcopy"),
        _stock("DEMOFAB", "Demo Orient Fabrics Ltd", None, None, None, None, None, None, None, None, exchange="BSE", segment="B", code="543210"),
        _stock("DEMOCHEM", "Demo Specialty Chemicals Ltd", 1710.20, 1688.50, "Chemicals", "Specialty Chemicals", 8840.7, 33.8, 18.3, 23.4),
        _stock("DEMOLOGI", "Demo Logistics Ltd", 455.60, 462.90, "Services", "Logistics", 6120.5, 27.1, 15.6, 19.9, up=False),
        # in the shared list only, or only found by search
        _stock("DEMOMETAL", "Demo Metals and Alloys Ltd", 228.40, 225.10, "Metals", "Steel", 7350.0, 9.8, 12.9, 14.7),
        _stock("DEMORETAIL", "Demo Retail Ventures Ltd", 1066.00, 1051.75, "Consumer", "Retail", 10110.3, 52.2, 10.4, 13.8),
        _stock("DEMOTECH", "Demo Tech Services Ltd", 3120.45, 3098.00, "IT", "IT Services", 25410.9, 28.7, 24.1, 31.2),
        _stock("XSSTEST", '<img src=x onerror="window.__pwned=1"> Ltd', 10.0, 10.0, '<b onmouseover="window.__pwned=1">Sector</b>', "x", 12.3, 1.0, 1.0, 1.0),
    ]


def demo_content() -> tuple[list[dict], list[dict], list[dict]]:
    anns = [
        {"id": 1, "ticker": "DEMOFORGE", "source": "bse", "title": "Demo: Outcome of board meeting, order inflow update", "category": "Board Meeting",
         "detail": "Demo text: the board noted fresh orders of Rs 120 Cr in the quarter.", "pdf_url": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf", "published_at": _iso(95)},
        {"id": 2, "ticker": "DEMOFORGE", "source": "nse", "title": "Demo: Disclosure of order received", "category": "Company Update", "detail": "",
         "pdf_url": "https://nsearchives.nseindia.in/corporate/demo-0002.pdf", "published_at": _iso(240)},
        {"id": 3, "ticker": "DEMOPHARMA", "source": "bse", "title": "Demo: Regulatory approval for a new formulation", "category": "Company Update", "detail": "",
         "pdf_url": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0003.pdf", "published_at": _iso(60 * 30)},
        {"id": 4, "ticker": "DEMOBANK", "source": "bse", "title": "Demo: Financial results for the quarter", "category": "Result", "detail": "",
         "pdf_url": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0004.pdf", "published_at": _iso(60 * 60)},
        {"id": 5, "ticker": "DEMOAUTO", "source": "bse", "title": "Demo: Intimation of dividend record date", "category": "Corporate Action", "detail": "", "pdf_url": None,
         "published_at": _iso(180)},
    ]
    news = [
        {"id": 1, "ticker": "DEMOFORGE", "outlet": "Demo Business Wire", "title": "Demo Forge adds capacity at its second plant", "snippet": "Demo text: capacity rises by a fifth by next year.",
         "url": "https://example.com/demo-forge-capacity", "published_at": _iso(130)},
        {"id": 2, "ticker": "DEMOAUTO", "outlet": "Demo Markets Daily", "title": "Demo Auto Components wins a supply contract", "snippet": "", "url": "https://example.com/demo-auto-contract", "published_at": _iso(420)},
        {"id": 3, "ticker": "DEMOGREEN", "outlet": "Demo Markets Daily", "title": "Demo Green Energy commissions a solar block", "snippet": "", "url": "https://example.com/demo-green-solar", "published_at": _iso(60 * 52)},
    ]
    briefs = [
        {"ticker": "DEMOFORGE", "brief_date": "2026-12-01", "catalyst_tag": "Order Win",
         "bullets": [{"t": "The board noted new orders of Rs 120 Cr in the quarter.", "c": [0],
                      "g": [{"d": "2026-12-01", "w": "BSE filing", "u": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf"}]},
                     {"t": "Capacity at the second plant is set to rise by a fifth.", "c": [1, 2],
                      "g": [{"d": "2026-12-01", "w": "Demo Business Wire", "u": "https://example.com/demo-forge-capacity"},
                            {"d": "2026-12-01", "w": "NSE filing", "u": "https://nsearchives.nseindia.in/corporate/demo-0002.pdf"}]},
                     {"t": "The closing price rose 12.0% over the period.", "c": [3],
                      "g": [{"d": "2026-11-30", "w": "Price history", "u": "https://www.screener.in/company/DEMOFORGE/consolidated/"}]}],
         "sources_json": [{"k": "ann", "id": 1, "l": "Demo: Outcome of board meeting, order inflow update", "u": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-0001.pdf", "d": "2026-12-01", "w": "BSE filing"},
                          {"k": "news", "id": 1, "l": "Demo Forge adds capacity at its second plant", "u": "https://example.com/demo-forge-capacity", "d": "2026-12-01", "w": "Demo Business Wire"},
                          {"k": "ann", "id": 2, "l": "Demo: Disclosure of order received", "u": "https://nsearchives.nseindia.in/corporate/demo-0002.pdf", "d": "2026-12-01", "w": "NSE filing"},
                          {"k": "px", "id": 0, "l": "Closing price rose 12.0% from Rs 1,150.00 on 3 Sep 2026 to Rs 1,288.00 on 30 Nov 2026", "u": "https://www.screener.in/company/DEMOFORGE/consolidated/", "d": "2026-11-30", "w": "Price history"},
                          {"k": "win", "d": "2026-09-02", "e": "2026-12-01", "ipo": False}],
         "updated_at": _iso(40)},
        # a brief written before dates and sources were attached to each bullet: the page works them out from its sources
        {"ticker": "DEMOAUTO", "brief_date": "2026-12-01", "catalyst_tag": "Corporate Action",
         "bullets": [{"t": "A dividend record date has been announced.", "c": [0]}],
         "sources_json": [{"k": "ann", "id": 5, "l": "Demo: Intimation of dividend record date", "u": "", "d": "2026-12-01"}], "updated_at": _iso(50)},
        {"ticker": "DEMOGREEN", "brief_date": "2026-12-01", "catalyst_tag": "No Update", "bullets": [],
         "sources_json": [{"k": "win", "d": "2026-09-02", "e": "2026-12-01", "ipo": False}], "updated_at": _iso(50)},
    ]
    return anns, news, briefs


def _weekdays(start, end):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def _closes(ticker: str, last: float, years: float, daily_days: int, weekly: bool = True) -> dict:
    """An invented price history: weekly closes for the long past, daily closes for the last `daily_days` days, ending at `last`."""
    rng = random.Random("history-" + ticker)
    end = NOW.date()
    first = end - timedelta(days=int(365 * years))
    cut = end - timedelta(days=daily_days)
    days = [d for d in _weekdays(first, cut - timedelta(days=1)) if d.weekday() == 4] if weekly else []
    days += list(_weekdays(max(first, cut), end))
    v, raw = 100.0, []
    for _ in days:
        v *= 1 + rng.uniform(-0.03, 0.034)
        raw.append(v)
    scale = last / raw[-1]
    px = [round(x * scale, 2) for x in raw]
    return {"d": [int(d.strftime("%Y%m%d")) for d in days], "c": px}


def _bars(ticker: str, last: float, days: int = 260) -> dict:
    """Daily closes with each day's high and low beside them (what the workers store for an index or a commodity), the last bar being today's."""
    rng = random.Random("bars-" + ticker)
    end = NOW.date()
    dates = list(_weekdays(end - timedelta(days=int(days * 7 / 5) + 2), end))[-days:]
    v, raw = 100.0, []
    for _ in dates:
        v *= 1 + rng.uniform(-0.01, 0.011)
        raw.append(v)
    scale = last / raw[-1]
    px = [round(x * scale, 2) for x in raw]
    hi = [round(x * (1 + rng.uniform(0.002, 0.009)), 2) for x in px]
    lo = [round(x * (1 - rng.uniform(0.002, 0.009)), 2) for x in px]
    return {"d": [int(d.strftime("%Y%m%d")) for d in dates], "c": px, "h": hi, "l": lo}


def _history_row(ticker: str, closes: dict) -> dict:
    px, d = closes["c"], closes["d"]
    hi, lo = max(range(len(px)), key=lambda i: px[i]), min(range(len(px)), key=lambda i: px[i])
    iso = lambda n: f"{n // 10000:04d}-{n // 100 % 100:02d}-{n % 100:02d}"  # noqa: E731
    return {"ticker": ticker, "closes": closes, "points": len(px), "first_on": iso(d[0]), "last_on": iso(d[-1]),
            "ath": px[hi], "ath_on": iso(d[hi]), "atl": px[lo], "atl_on": iso(d[lo]), "checked_at": _iso(60 * 3)}


def _block(periods: list[str], rows: dict) -> dict:
    # jsonb keeps object keys in length-then-alphabetical order, not the order they were written: do the same
    return {"p": periods, "r": dict(sorted(rows.items(), key=lambda kv: (len(kv[0]), kv[0])))}


def demo_profile(bank: bool) -> dict:
    """Invented profile figures as the workers store them (sql/watchlist_profile.sql): book value, dividend yield, face value, shareholding,
    a compact balance sheet and cash flow, in rupees crore."""
    sq = ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
    sy = ["Mar 2024", "Mar 2025", "Mar 2026"]
    own = {"q": {"p": sq, "r": {"Promoters": [61.2, 61.2, 61.1, 61.0], "FIIs": [14.5, 14.7, 14.9, 15.1], "DIIs": [12.1, 12.0, 12.0, 11.9],
                                "Government": [0.05, 0.05, 0.05, 0.05], "Public": [12.15, 12.05, 11.95, 11.95],
                                "No. of Shareholders": [2336016, 2300000, 2250000, 2203209]}},
           "y": {"p": sy, "r": {"Promoters": [62.0, 61.5, 61.2], "FIIs": [13.0, 14.0, 14.7], "DIIs": [11.5, 11.8, 12.0], "Government": [0.05, 0.05, 0.05],
                                "Public": [13.45, 12.65, 12.05], "No. of Shareholders": [1900000, 2100000, 2300000]}}}
    if bank:
        return {"book_value": 612.5, "dividend_yield_pct": 1.2, "face_value": 2.0, "profile_fetched_at": _iso(60 * 5), "shareholding": own,
                "balance": {"p": ["Mar 2025", "Mar 2026", "Sep 2026"], "r": {"Borrowing": [9000.5, 9500, 9800], "Deposits": [62000, 66000.25, 69000], "Equity Capital": [120, 120, 120],
                                                                                 "Reserves": [8800, 9700, 10400], "Total Liabilities": [90000, 95500, 99000],
                                                                                 "Other Liabilities": [10079.5, 10179.75, 9680], "Fixed Assets": [1100, 1200, 1250],
                                                                                 "Investments": [25000, 27000, 28500], "Other Assets": [63900, 67300, 69250],
                                                                                 "Total Assets": [90000, 95500, 99000]}},
                "cashflow": {"p": ["Mar 2025", "Mar 2026"], "r": {"Financing": [-300, -250], "Investing": [-1500, -1700], "Net Cash Flow": [200, 350], "Operating": [2000, 2300]}}}
    # the named holders the workers store beside the pattern (invented names): [name, per cent, per cent a quarter earlier or None]
    own = {**own, "n": {"p": "Sep 2026", "q": "Jun 2026", "at": _iso(60 * 5), "g": {
        "Promoters": [["Demo Promoter Family Trust", 38.4, 38.4], ["Demo Founder Holdings Pvt Ltd", 22.6, 22.7]],
        "FIIs": [["Demo Growth Fund A", 4.2, 3.9], ["Demo Sovereign Fund", 2.75, 2.75], ["Demo Overseas Fund", 1.1, None]],
        "DIIs": [["Demo Insurance Co Ltd", 5.3, 5.0], ["Demo Mutual Fund B", 2.1, 2.4]],
        "Public": [["Demo Marquee Investor", 1.8, 1.5]]}}}
    return {"book_value": 412.35, "dividend_yield_pct": 0.85, "face_value": 10.0, "profile_fetched_at": _iso(60 * 5), "shareholding": own,
            "balance": {"p": ["Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"], "r": {"Borrowings": [45, 60.5, 52, 48], "Equity Capital": [48, 48, 48, 48],
                                                                                    "Reserves": [610, 690.5, 780, 830], "Total Liabilities": [1100, 1250, 1390, 1450],
                                                                                    "Other Liabilities": [397, 451, 510, 524], "Fixed Assets": [520, 560, 610, 640], "CWIP": [30, 45, 70, 90],
                                                                                    "Investments": [110, 130, 150, 175], "Other Assets": [440, 515, 560, 545], "Total Assets": [1100, 1250, 1390, 1450]},
                        # Screener's expandable rows, read for a watched stock: the day they were read, and the lines under each parent row
                        "s": {"p": ["Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"], "r": {
                            "Cash & Equivalents": [55, 60, 70, 85], "Trade Receivables": [140, 150, 160, 170], "Inventories": [115, 120, 130, 140],
                            "Long-Term Borrowings": [25, 30, 25, 22], "Short-Term Borrowings": [20, 30.5, 27, 26], "Trade Payables": [85, 90, 95, 100],
                            "Gross Block": [760, 800, 860, 900]}}, "sd": _iso(60 * 24 * 3)[:10]},
            "cashflow": {"p": ["Mar 2024", "Mar 2025", "Mar 2026"], "r": {"Financing": [-30, -40, -45], "Investing": [-60, -70, -85], "Net Cash Flow": [4, 6, 8],
                                                                         "Operating": [94, 116, 138]}}}


def demo_history() -> tuple[dict, dict]:
    hist = {"DEMOFORGE": _history_row("DEMOFORGE", _closes("DEMOFORGE", 1296.5, 11, 400)),
            "DEMOPHARMA": _history_row("DEMOPHARMA", _closes("DEMOPHARMA", 842.3, 0.2, 400, weekly=False)),
            "IDX-NIFTY50": _history_row("IDX-NIFTY50", _bars("IDX-NIFTY50", 25184.60)),
            "CMD-GOLD": _history_row("CMD-GOLD", _bars("CMD-GOLD", 2648.30))}
    q = ["Dec 2024", "Mar 2025", "Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
    y = ["Mar 2021", "Mar 2022", "Mar 2023", "Mar 2024", "Mar 2025", "Mar 2026", "TTM"]
    fin = {
        "DEMOFORGE": {"ticker": "DEMOFORGE", "fetched_at": _iso(60 * 20),
                      "quarterly": _block(q, {"Sales": [310, 325, 340.5, 352, 366, 371.25, 389, 402], "Expenses": [262, 274, 285, 294, 303, 310, 322, 331],
                                              "Operating Profit": [48, 51, 55.5, 58, 63, 61.25, 67, 71], "OPM %": [15.5, 15.7, 16.3, 16.5, 17.2, 16.5, 17.2, 17.7],
                                              "Other Income": [2.1, None, 2.4, 2.2, 2.8, 3, 2.9, 3.1], "Interest": [6, 6, 5.5, 5.5, 5, 5, 4.5, 4.5],
                                              "Depreciation": [9, 9.5, 9.5, 10, 10, 10.5, 11, 11], "Profit before tax": [35, 36.5, 42, 44.5, 50.5, 47.5, 54.5, 58.5],
                                              "Tax %": [25, 25, 24, 26, 25, 25, 26, 25], "Net Profit": [26.25, 27.4, 31.9, 32.9, 37.9, 35.6, 40.3, 43.9],
                                              "EPS in Rs": [5.1, 5.3, 6.2, 6.4, 7.4, 6.9, 7.8, -0.5]}),
                      "annual": _block(y, {"Sales": [980, 1105, 1190, 1250, 1360, 1465, 1520], "Operating Profit": [140, 160, 178, 190, 215, 238, 250],
                                           "OPM %": [14.3, 14.5, 15, 15.2, 15.8, 16.2, 16.4], "Net Profit": [70, 82, 95, 104, 121, 138, 148], "EPS in Rs": [13.6, 15.9, 18.4, 20.2, 23.5, 26.8, 28.7],
                                           "Dividend Payout %": [10, 12, 12, 14, 15, 15, None]}),
                      **demo_profile(False)},
        # a bank reports under other headings; the page must show whatever the table holds
        "DEMOBANK": {"ticker": "DEMOBANK", "fetched_at": _iso(60 * 20), "annual": None, **demo_profile(True),
                     "quarterly": _block(q[-4:], {"Revenue": [1210, 1260, 1305, 1342], "Financing Profit": [410, 433, 450, 462], "Financing Margin %": [34, 34, 34, 34],
                                                   "Net Profit": [122, 131, 140, 148]})},
    }
    return hist, fin


# the newest session whose exchange file is out when the clock reads Tuesday 11:30: Monday
EOD = (NOW - timedelta(days=1)).date()
# one fully known end-of-day session, the figures the readout and the panel must show
LAST_EOD = {"v": 2_468_135, "t": 312.4567, "n": 41_287, "w": 1265.89, "q": 1_049_237, "p": 42.51}


def _activity(ticker: str, sessions: int) -> dict:
    """Invented end-of-day trading activity, one row per weekday up to the last published file, newest last. Two older sessions carry the gaps
    the real file has: a missing trade count, price, delivered quantity and delivery % ("-" in the file) and a missing turnover."""
    rng = random.Random("activity-" + ticker)
    days = list(_weekdays(EOD - timedelta(days=int(sessions * 1.6) + 10), EOD))[-sessions:]
    cols = {k: [] for k in "dvtnwqp"}
    for i, d in enumerate(days):
        cols["d"].append(int(d.strftime("%Y%m%d")))
        if i == len(days) - 1:
            for k, x in LAST_EOD.items():
                cols[k].append(x)
            continue
        v = int(1_800_000 * rng.uniform(0.35, 1.9)); w = round(1200 * rng.uniform(0.97, 1.03), 2); pc = round(rng.uniform(25, 70), 2)
        cols["v"].append(v); cols["t"].append(round(v * w / 1e7, 4)); cols["n"].append(max(1, int(v / rng.uniform(40, 70))))
        cols["w"].append(w); cols["q"].append(int(v * pc / 100)); cols["p"].append(pc)
        if i == len(days) - 6:
            for k in "nwqp":
                cols[k][-1] = None
        if i == len(days) - 9:
            cols["t"][-1] = None
    iso = lambda n: f"{n // 10000:04d}-{n // 100 % 100:02d}-{n % 100:02d}"  # noqa: E731
    return {"ticker": ticker, "sessions": dict(sorted(cols.items())), "points": len(days), "first_on": iso(cols["d"][0]), "last_on": iso(cols["d"][-1]),
            "through_on": iso(cols["d"][-1]), "checked_at": _iso(60 * 3)}


def demo_activity() -> dict:
    return {"DEMOFORGE": _activity("DEMOFORGE", 260), "DEMOPHARMA": _activity("DEMOPHARMA", 52), "DEMOCHEM": _activity("DEMOCHEM", 45)}


def _deal(i: int, ticker: str, day: str, side: str, qty: int, price: float | None, client: str) -> dict:
    """One invented line of NSE's block-deal file as the database holds it: value in rupees crore, NULL when there is no price."""
    return {"id": i, "ticker": ticker, "deal_on": day, "client": client, "side": side, "quantity": qty, "price": price,
            "value_cr": None if price is None else round(qty * price / 1e7, 4)}


def demo_blocks() -> list[dict]:
    """DEMOFORGE: a big pair on the last session (one buyer line, one seller line), more earlier, a deal with no price, a dozen in all, and one
    far older than the 30-day window. DEMOPHARMA: one in the last week and one old. DEMOCHEM and the rest: none."""
    rows = [
        _deal(1, "DEMOFORGE", "2026-11-30", "BUY", 1_250_000, 1265.5, "Demo Growth Fund A"),
        _deal(2, "DEMOFORGE", "2026-11-30", "SELL", 1_250_000, 1265.5, "Demo Capital Partners LLP"),
        _deal(3, "DEMOFORGE", "2026-11-27", "BUY", 400_000, 1240.0, "Demo Insurance Co Ltd"),
        _deal(4, "DEMOFORGE", "2026-11-20", "SELL", 75_000, 1210.25, "Demo Promoter Family Trust"),
        _deal(5, "DEMOFORGE", "2026-11-12", "BUY", 20_000, None, "Demo Overseas Fund (price not given)"),
        _deal(6, "DEMOFORGE", "2026-08-15", "BUY", 500_000, 1100.0, "Demo Old Fund"),
        _deal(20, "DEMOPHARMA", "2026-11-26", "SELL", 300_000, 880.0, "Demo Mutual Fund B"),
        _deal(21, "DEMOPHARMA", "2026-10-05", "BUY", 150_000, 860.0, "Demo Mutual Fund C"),
    ]
    for i in range(1, 7):                       # six small ones early in November, alternating sides, 10,000 x i shares at Rs 1,200
        rows.append(_deal(10 + i, "DEMOFORGE", f"2026-11-{2 + i:02d}", "BUY" if i % 2 else "SELL", 10_000 * i, 1200.0, f"Demo Small Fund {i}"))
    return rows


def demo_older_filings() -> list[dict]:
    out = []
    for i in range(55):
        nse = i % 2 == 0
        out.append({"id": 1000 + i, "ticker": "DEMOLOGI", "source": "nse" if nse else "bse", "title": f"Demo: older filing number {i + 1}", "category": "Company Update", "detail": "",
                    "pdf_url": (f"https://nsearchives.nseindia.in/corporate/demo-old-{i}.pdf" if nse else f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/demo-old-{i}.pdf"),
                    "published_at": _iso(60 * 24 * (6 + 6 * i))})
    return out


def broker_stocks() -> list[dict]:
    """Three companies the full-universe sync and the live quotes bring in, invented: an NSE stock quoted live, a BSE-only SME stock quoted live (the sort
    the BSE SME scrip 544877 is), and a BSE-only main-board stock whose price is Yahoo's, so it has no real circuit band."""
    return [
        _stock("DEMOLIVE", "Demo Live Quote Ltd", 250.00, 244.00, "Services", "Software", 1800.0, 21.0, 15.0, 19.0, source="upstox", asof_min=2,
               isin="INE0LIV01010", vwap=248.35, upper=292.80, lower=195.20),
        _stock("544877", "Demo Sme Only Ltd", 142.10, 140.60, "Packaging", "Paper and Packaging", 96.2, 15.1, 14.0, 17.2, exchange="BSE", segment="B", source="upstox",
               code="544877", board="SME", isin="INE0SME01017", bse_symbol="DEMOSME", asof_min=3, vwap=141.55, upper=147.63, lower=133.57),
        _stock("500325", "Demo Main Only Ltd", 2950.00, 2921.40, "Capital Goods", "Industrial Machinery", 21400.0, 26.0, 16.0, 20.0, exchange="BSE", segment="B",
               source="yahoo", code="500325", board="MAIN", isin="INE0BSE01013", bse_symbol="DEMOMAIN", asof_min=11),
    ]


def add_broker_stocks(be: "Backend", personal: bool = True) -> None:
    """Puts those three in the database, and on the analyst's list when `personal`."""
    for s in broker_stocks():
        be.stocks[s["ticker"]] = s
        if personal:
            be.items.append({"id": 200 + len(be.items), "user_id": ANALYST["id"], "ticker": s["ticker"], "list_scope": "personal", "group_name": "Core", "notes": "",
                             "added_at": _iso(60 * 24)})


def demo_items() -> list[dict]:
    mk = lambda i, uid, t, scope, grp, note="": {"id": i, "user_id": uid, "ticker": t, "list_scope": scope, "group_name": grp, "notes": note, "added_at": _iso(60 * 24)}
    a, d = ANALYST["id"], ADMIN["id"]
    return [
        mk(1, a, "DEMOFORGE", "personal", "Core", "Watching order book and capacity."), mk(2, a, "DEMOPHARMA", "personal", "Core"), mk(3, a, "DEMOBANK", "personal", "Core"),
        mk(4, a, "DEMOAUTO", "personal", "Order books"), mk(5, a, "DEMOTEXT", "personal", "Order books"), mk(6, a, "DEMOGREEN", "personal", "Turnarounds"),
        mk(7, a, "DEMOPACK", "personal", "Turnarounds"), mk(8, a, "DEMOFAB", "personal", "Turnarounds"), mk(9, a, "DEMOCHEM", "personal", "Core"), mk(10, a, "DEMOLOGI", "personal", "Order books"),
        mk(11, d, "DEMOFORGE", "desk", "Core"), mk(12, d, "DEMOMETAL", "desk", "Core"), mk(13, d, "DEMOTECH", "desk", "Core"), mk(14, d, "DEMORETAIL", "desk", "Core"),
        mk(15, d, "DEMOPHARMA", "personal", "Core"),
    ]


def _cmp(value, op: str, arg: str) -> bool:
    if op == "eq":
        return str(value) == arg
    if value is None:
        return False
    if op == "in":
        return str(value) in [x.strip('"') for x in arg.strip("()").split(",")]
    try:
        a, b = (float(value), float(arg)) if re.fullmatch(r"-?\d+(\.\d+)?", arg) else (str(value), arg)
    except ValueError:
        a, b = str(value), arg
    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}.get(op, False)


class Backend:
    def __init__(self, user: dict = ANALYST):
        self.stocks = {s["ticker"]: s for s in demo_stocks() + demo_benchmarks()}
        self.anns, self.news, self.briefs = demo_content()
        self.anns += demo_older_filings()
        self.history, self.financials = demo_history()
        self.activity = demo_activity()
        self.blocks = demo_blocks()
        self.signals: list[dict] = []   # the optional read-only view (public.watchlist_signals); empty until a test fills it
        self.items = demo_items()
        self.callouts: list[dict] = []      # public.team_callouts, in the database's own shape (the page asks for the author's name by embedding profiles)
        self.seen: dict[str, str | None] = {}   # profiles.callouts_seen_at by member
        self.co_next = 0
        self.users = {u["email"]: u for u in (ANALYST, ADMIN)}
        self.log: list[dict] = []
        self.foreign: list[str] = []
        self.tokens: dict[str, dict] = {}
        self.refresh: dict[str, dict] = {}
        self.next_id = 100
        self.offline = False
        self.fail: dict[str, int] = {}
        self.missing_columns: dict[str, set] = {}      # table -> columns the database does not have (a select naming one is refused, as PostgREST does)
        self.signups = 0
        # public.dashboard_snapshots as a signed-in member sees it: id -> payload. Empty until a test publishes one (the workers do that in production).
        self.snapshots: dict[str, dict] = {}
        self.snapshot_at = "2026-12-01T05:50:00+00:00"
        # the live-quotes Edge Function as a signed-in member's browser meets it. Not deployed until a test says so (then it answers 404, as the platform does).
        # `prices` is what Upstox would say for a ticker: a dict of stocks columns. Every call is recorded; an answered quote is also written to the stock's row,
        # as the real function's upsert does.
        self.live: dict = {"deployed": False, "prices": {}, "calls": [], "reason": None, "force": []}   # force: statuses to answer with, one per call, before answering normally

    def publish(self, payload: dict, history: dict | None = None, at: str | None = None) -> None:
        """What radar/snapshots.py does with the service role: the 'latest' row, and the banker record beside it."""
        self.snapshots = {"latest": payload}
        if history is not None:
            self.snapshots["bankers_history"] = history
        if at:
            self.snapshot_at = at

    # ----- auth -------------------------------------------------------------------------------------------------
    def _session(self, user: dict) -> dict:
        access, refresh = "eyJfake." + uuid.uuid4().hex, "rt_" + uuid.uuid4().hex
        self.tokens[access] = user
        self.refresh[refresh] = user
        return {"access_token": access, "refresh_token": refresh, "token_type": "bearer", "expires_in": 3600,
                "expires_at": int((NOW + timedelta(hours=1)).timestamp()), "user": {"id": user["id"], "email": user["email"]}}

    def _user(self, headers: dict) -> dict | None:
        auth = headers.get("authorization", "")
        return self.tokens.get(auth[7:]) if auth.startswith("Bearer ") else None

    # ----- the one entry point ----------------------------------------------------------------------------------
    def handle(self, method: str, url: str, headers: dict, body) -> tuple[int, object]:
        u = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        self.log.append({"method": method, "path": u.path, "query": q, "apikey": headers.get("apikey"), "auth": headers.get("authorization"), "body": body})
        if headers.get("apikey") != PUBLISHABLE:
            return 401, {"message": "No API key found in request"}
        if u.path == "/auth/v1/token":
            if q.get("grant_type") == "password":
                user = self.users.get((body or {}).get("email"))
                if not user or user["password"] != (body or {}).get("password"):
                    return 400, {"code": 400, "error_code": "invalid_credentials", "msg": "Invalid login credentials"}
                return 200, self._session(user)
            if q.get("grant_type") == "refresh_token":
                user = self.refresh.pop((body or {}).get("refresh_token"), None)
                return (200, self._session(user)) if user else (400, {"code": 400, "error_code": "refresh_token_not_found"})
            return 400, {"error_code": "unsupported_grant_type"}
        if u.path == "/auth/v1/logout":
            return 204, None
        if u.path == "/auth/v1/signup":
            self.signups += 1
            return 422, {"error_code": "signup_disabled"}
        user = self._user(headers)
        if u.path == "/functions/v1/live-quotes":
            self.live["calls"].append({"method": method, "tickers": None})
            if not user:     # a missing, anonymous or unknown token is refused before anything else, as the function does
                return 401, {"error": "sign_in_required"}
            return self._live(method, q, body, user)
        if not user:
            return 401, {"code": "PGRST301", "message": "JWT expired or invalid"}
        table = u.path.rsplit("/", 1)[-1]
        if u.path.startswith("/rest/v1/rpc/"):
            return self._rpc(table, body)
        if self.fail.get(table):
            return self.fail[table], {"code": "XX000", "message": "forced failure"}
        return getattr(self, "_" + method.lower())(table, q, body, user)

    # ----- the live-quotes function --------------------------------------------------------------------------------
    _LIVE_COLS = ("ltp", "day_open", "day_high", "day_low", "prev_close", "w52_high", "w52_low", "volume", "vwap", "upper_circuit", "lower_circuit")

    def _live_quote(self, t: str, now: str) -> dict | None:
        row, over = self.stocks.get(t), self.live["prices"].get(t)
        if row is None or over is None:
            return None
        row.update(over, quote_source="upstox", quote_asof=now)     # the function's upsert
        q = {k: row.get(k) for k in self._LIVE_COLS}
        q.update(quote_source="upstox", quote_asof=now, quote_updated_at=now)
        if row.get("asset_class") == "COMMODITY":
            q["unit_label"] = row.get("unit_label")
        return q

    def _live(self, method: str, q: dict, body, user: dict) -> tuple[int, object]:
        call = self.live["calls"][-1]
        # the moment the function answers at: a test that starts the browser clock somewhere else says so in live["now"]
        now = (self.live.get("now") or NOW).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        asked = [t.strip().upper() for t in (q.get("tickers") or "").split(",") if t.strip()]
        if isinstance(body, dict) and isinstance(body.get("tickers"), list):
            asked += [str(t).upper() for t in body["tickers"]]
        named = "tickers" in q or (isinstance(body, dict) and "tickers" in body)
        asked = list(dict.fromkeys(asked))[:20]
        if named:
            call["tickers"] = asked          # recorded whatever the answer, so a test sees what the page asked about
        if self.live["force"]:
            return self.live["force"].pop(0), {"error": "forced"}
        if not self.live["deployed"]:
            return 404, {"code": "NOT_FOUND", "message": "Requested function was not found"}
        if self.live["reason"]:
            return 200, {"ok": False, "reason": self.live["reason"], "quotes": {}}
        if named:
            if not asked:
                return 400, {"error": "no_valid_tickers"}
            quotes = {t: x for t in asked if (x := self._live_quote(t, now))}
            return 200, {"ok": True, "mode": "ondemand", "at": now, "cached": False, "quotes": quotes, "missing": [t for t in asked if t not in quotes]}
        watched = {i["ticker"] for i in self.items if i["list_scope"] == "desk" or i["user_id"] == user["id"]}
        every = watched | {t for t, s in self.stocks.items() if s.get("exchange") == "BENCH"}
        call["tickers"] = sorted(every)
        quotes = {t: x for t in sorted(every) if (x := self._live_quote(t, now))}
        return 200, {"ok": True, "mode": "batch", "at": now, "count": len(quotes), "quotes": quotes}

    # ----- reading ----------------------------------------------------------------------------------------------
    def _rows(self, table: str, user: dict) -> list[dict]:
        if table == "profiles":
            return [{"id": u["id"], "display_name": u["name"], "is_admin": u["admin"], "callouts_seen_at": self.seen.get(u["id"])} for u in self.users.values()]
        if table == "team_callouts":
            return self.callouts
        if table == "watchlist_items":
            return [i for i in self.items if i["list_scope"] == "desk" or i["user_id"] == user["id"]]
        if table == "dashboard_snapshots":    # any signed-in member reads it; nobody here writes it (the database refuses a member's insert or update)
            return [{"id": k, "payload": v, "updated_at": self.snapshot_at} for k, v in self.snapshots.items()]
        return {"stocks": list(self.stocks.values()), "announcements": self.anns, "news_items": self.news, "stock_briefs": self.briefs,
                "stock_history": list(self.history.values()), "stock_financials": list(self.financials.values()),
                "stock_activity": list(self.activity.values()), "block_deals": self.blocks, "watchlist_signals": self.signals}.get(table, [])

    def _filter(self, rows: list[dict], q: dict) -> list[dict]:
        out = list(rows)
        for col, spec in q.items():
            if col in ("select", "order", "limit", "offset"):
                continue
            if col == "or":
                inner = spec.strip("()")
                conds = [c.split(".", 2) for c in inner.split(",")]
                def hit(r):
                    for c, op, val in conds:
                        v = str(r.get(c) or "")
                        if op == "eq" and v == val:
                            return True
                        if op == "ilike":
                            pat = re.escape(val).replace("\\*", ".*")
                            if re.fullmatch(pat, v, re.I):
                                return True
                    return False
                out = [r for r in out if hit(r)]
                continue
            op, _, arg = spec.partition(".")
            out = [r for r in out if _cmp(r.get(col), op, arg)]
        return out

    def _get(self, table, q, body, user):
        if table == "team_callouts":
            return self._get_callouts(q)
        if self.missing_columns.get(table) and set((q.get("select") or "").split(",")) & self.missing_columns[table]:
            return 400, {"code": "42703", "message": "column does not exist"}
        rows = self._filter(self._rows(table, user), q)
        if q.get("order"):
            for spec in reversed(q["order"].split(",")):   # a stable sort per column, last column first
                col, _, direction = spec.partition(".")
                rows.sort(key=lambda r: (r.get(col) is None, str(r.get(col)) if not isinstance(r.get(col), (int, float)) else r.get(col)), reverse=direction == "desc")
        if q.get("offset"):
            rows = rows[int(q["offset"]):]
        if q.get("limit"):
            rows = rows[: int(q["limit"])]
        if q.get("select") and q["select"] != "*":
            cols = q["select"].split(",")
            rows = [{c: r.get(c) for c in cols} for r in rows]
        return 200, rows

    # ----- writing (with the row-level rules the page relies on) --------------------------------------------------
    def _post(self, table, q, body, user):
        if table == "team_callouts":
            return self._post_callout(body, user)
        if table != "watchlist_items":
            return 403, {"code": "42501", "message": "permission denied for table " + table}
        scope = body.get("list_scope", "personal")
        # column-level grant: a member may set only these four columns; user_id is filled in by the database
        if set(body) - {"ticker", "list_scope", "group_name", "notes"}:
            return 403, {"code": "42501", "message": "permission denied for table watchlist_items"}
        if scope == "desk" and not user["admin"]:
            return 403, {"code": "42501", "message": "new row violates row-level security policy"}
        mine = [i for i in self.items if i["list_scope"] == scope and (scope == "desk" or i["user_id"] == user["id"])]
        if any(i["ticker"] == body["ticker"] for i in mine):
            return 409, {"code": "23505", "message": "duplicate key value"}
        if len(mine) >= (100 if scope == "desk" else 60):
            return 400, {"code": "23514", "message": "list is full"}
        if body["ticker"] not in self.stocks:
            return 409, {"code": "23503", "message": "unknown ticker"}
        group = body.get("group_name", "Core")
        if not 1 <= len(group) <= 40:
            return 400, {"code": "23514"}
        self.next_id += 1
        row = {"id": self.next_id, "user_id": user["id"], "ticker": body["ticker"], "list_scope": scope, "group_name": group, "notes": "", "added_at": _iso(0)}
        self.items.append(row)
        return 201, [row]

    def _may(self, row, user) -> bool:
        return (row["list_scope"] == "personal" and row["user_id"] == user["id"]) or (row["list_scope"] == "desk" and user["admin"])

    def _patch(self, table, q, body, user):
        if table == "team_callouts":
            return self._patch_callout(q, body, user)
        if table == "profiles":
            return self._patch_profile(q, body, user)
        if table == "dashboard_snapshots":
            return 403, {"code": "42501", "message": "permission denied for table dashboard_snapshots"}
        if set(body) - {"group_name", "notes"}:
            return 403, {"code": "42501", "message": "permission denied for table watchlist_items"}
        hit = [r for r in self._filter(self._rows(table, user), q) if self._may(r, user)]
        for r in hit:
            for k in ("group_name", "notes"):
                if k in body:
                    if (k == "group_name" and not 1 <= len(body[k]) <= 40) or (k == "notes" and len(body[k]) > 280):
                        return 400, {"code": "23514"}
                    r[k] = body[k]
        return 204, None

    def _delete(self, table, q, body, user):
        if table == "dashboard_snapshots":
            return 403, {"code": "42501", "message": "permission denied for table dashboard_snapshots"}
        if table == "team_callouts":
            gone = [r for r in self._filter(self.callouts, q) if r["user_id"] == user["id"] or user["admin"]]
            self.callouts = [r for r in self.callouts if r not in gone]
            return 204, None
        gone = [r for r in self._filter(self._rows(table, user), q) if self._may(r, user)]
        self.items = [i for i in self.items if i not in gone]
        return 204, None

    # ----- team call-outs: the table's rules, as the database applies them ----------------------------------------------------------
    ADVICE = ("buy now", "sell now", "strong buy", "target price", "stop loss", "stop-loss", "book profit", "sell on dips", "i recommend", "guaranteed returns")
    TOPICS = ("results", "orders", "concall", "governance", "action", "rating", "clarify", "block", "news", "other")

    def _co_view(self, r: dict, cols: list[str]) -> dict:
        names = {u["id"]: u["name"] for u in self.users.values()}
        out = {c: r.get(c) for c in cols if not c.startswith("profiles")}
        if any(c.startswith("profiles") for c in cols):
            out["profiles"] = {"display_name": names.get(r["user_id"])}
        return out

    def _co_cols(self, q) -> list[str]:
        return re.findall(r"profiles\([^)]*\)|[a-z_]+", q.get("select", "")) or ["id"]

    def _get_callouts(self, q):
        rows = list(self.callouts)
        plain = {k: v for k, v in q.items() if k != "or"}
        rows = self._filter(rows, plain)
        if q.get("or"):
            keep = []
            for r in rows:
                for cond in q["or"].strip("()").split(","):
                    if cond == "archived_at.not.is.null" and r.get("archived_at") is not None:
                        keep.append(r); break
                    if cond.startswith("created_at.lt.") and str(r["created_at"]) < cond.removeprefix("created_at.lt."):
                        keep.append(r); break
            rows = keep
        if q.get("order"):
            for spec in reversed(q["order"].split(",")):
                col, _, direction = spec.partition(".")
                rows.sort(key=lambda r: (r.get(col) is None, str(r.get(col)) if not isinstance(r.get(col), (int, float)) else r.get(col)), reverse=direction == "desc")
        if q.get("limit"):
            rows = rows[: int(q["limit"])]
        cols = self._co_cols(q)
        return 200, [self._co_view(r, cols) for r in rows]

    @staticmethod
    def _co_fail(status, code, message):
        return status, {"code": code, "message": message, "details": None, "hint": None}

    def _co_open(self, uid) -> int:
        return sum(1 for r in self.callouts if r["user_id"] == uid and r["archived_at"] is None)

    def _post_callout(self, body, user):
        if set(body) - {"ticker", "topic", "note", "ref_kind", "ref_id"}:
            return self._co_fail(403, "42501", 'permission denied for table team_callouts')
        t = body.get("ticker")
        mine = [i for i in self.items if i["ticker"] == t and (i["list_scope"] == "desk" or i["user_id"] == user["id"])]
        if not mine:
            return self._co_fail(403, "42501", 'new row violates row-level security policy for table "team_callouts"')
        note = " ".join(str(body.get("note", "")).split())
        if body.get("topic") not in self.TOPICS or not 3 <= len(note) <= 280 or any(a in note.lower() for a in self.ADVICE):
            return self._co_fail(400, "23514", 'new row for relation "team_callouts" violates check constraint "team_callouts_note_check"')
        kind, rid, label, url = body.get("ref_kind"), body.get("ref_id"), None, None
        if (kind is None) != (rid is None):
            return self._co_fail(400, "23514", 'new row for relation "team_callouts" violates check constraint "team_callouts_check"')
        if kind:
            src = {"announcement": self.anns, "news": self.news, "block_deal": self.blocks}.get(kind, [])
            hit = next((r for r in src if r.get("id") == rid and r.get("ticker") == t), None)
            if not hit:
                return self._co_fail(409, "23503", "That item was not found for this stock")
            if kind == "announcement":
                label, url = hit["title"][:160], hit.get("pdf_url")
            elif kind == "news":
                label, url = ((hit.get("outlet") or "") + " · " + hit["title"])[:160], hit["url"] if str(hit.get("url", "")).startswith("https://") else None
            else:
                label = f"Block deal {datetime.fromisoformat(hit['deal_on']).strftime('%d %b %Y')} · {hit['side']} side"
        open_ = [r for r in self.callouts if r["user_id"] == user["id"] and r["archived_at"] is None]
        if kind and any(r["ticker"] == t and r["ref_kind"] == kind and r["ref_id"] == rid for r in open_):
            return self._co_fail(409, "23505", 'duplicate key value violates unique constraint "team_callouts_dup_ref_uq"')
        if not kind and any(r["ticker"] == t and r["ref_kind"] is None and r["note"].lower() == note.lower() for r in open_):
            return self._co_fail(409, "23505", 'duplicate key value violates unique constraint "team_callouts_dup_note_uq"')
        if len(open_) >= 30:
            return self._co_fail(400, "23514", "A member can have at most 30 open call-outs. Archive one first")
        self.co_next += 1
        stamp = (NOW + timedelta(seconds=self.co_next)).isoformat().replace("+00:00", "Z")
        row = {"id": 1000 + self.co_next, "user_id": user["id"], "ticker": t, "topic": body["topic"], "note": note, "ref_kind": kind, "ref_id": rid,
               "link_label": label, "link_url": url, "archived_at": None, "created_at": stamp, "updated_at": stamp}
        self.callouts.append(row)
        return 201, [self._co_view(row, self._co_cols({"select": "id,user_id,ticker,topic,note,ref_kind,ref_id,link_label,link_url,archived_at,created_at,updated_at,profiles(display_name)"}))]

    def _patch_callout(self, q, body, user):
        if set(body) - {"topic", "note", "archived_at"}:
            return self._co_fail(403, "42501", "permission denied for table team_callouts")
        hit = [r for r in self._filter(self.callouts, q) if r["user_id"] == user["id"] or user["admin"]]
        done = []
        for r in hit:
            if r["user_id"] != user["id"] and (set(body) - {"archived_at"}):
                return self._co_fail(403, "42501", "An admin can archive or delete a call-out but not reword it")
            if "archived_at" in body:
                if body["archived_at"] is None:
                    if r["archived_at"] is not None and self._co_open(r["user_id"]) >= 30:
                        return self._co_fail(400, "23514", "A member can have at most 30 open call-outs. Archive one first")
                    r["archived_at"] = None
                elif r["archived_at"] is None:
                    r["archived_at"] = (NOW + timedelta(seconds=600)).isoformat().replace("+00:00", "Z")
            for k in ("topic", "note"):
                if k in body:
                    r[k] = " ".join(str(body[k]).split()) if k == "note" else body[k]
            self.co_next += 1
            r["updated_at"] = (NOW + timedelta(seconds=600 + self.co_next)).isoformat().replace("+00:00", "Z")
            done.append(r)
        cols = self._co_cols(q)
        return 200, [self._co_view(r, cols) for r in done]

    def _patch_profile(self, q, body, user):
        if set(body) - {"callouts_seen_at"}:
            return self._co_fail(403, "42501", "permission denied for table profiles")
        if q.get("id") != "eq." + user["id"]:
            return 200, []
        old, new = self.seen.get(user["id"]), body.get("callouts_seen_at")
        if new is not None:
            now = NOW.isoformat().replace("+00:00", "Z")
            self.seen[user["id"]] = min(now, max(old or "", new))
        return 200, [{"callouts_seen_at": self.seen.get(user["id"])}]

    def _rpc(self, name, body):
        body = body or {}
        nm = body.get("p_name")
        nm = None if nm is None else str(nm).strip()
        bad = lambda m: (400, {"code": "23514", "message": m})  # noqa: E731
        if nm is not None and not 2 <= len(nm) <= 120:
            return bad("A company name is 2 to 120 characters")
        if name == "add_bse_stock":
            code = str(body.get("p_code", ""))
            if re.fullmatch(r"\d{6}", code):
                if code[0] != "5":
                    return bad("A BSE scrip code starts with 5")
                self.stocks.setdefault(code, _stock(code, nm or "BSE " + code, None, None, None, None, None, None, None, None, exchange="BSE", segment="B", code=code))
                self.stocks[code].update(asset_class="EQUITY", board=None, unit_label="INR")
                return 200, code
            if re.fullmatch(r"[A-Z0-9&-]{1,20}", code) and not code.startswith(("IDX-", "CMD-")):
                return self._add_nse(code, nm)
            return bad("A BSE scrip code is six digits")
        if name == "add_equity_stock":
            sym = str(body.get("p_symbol", ""))
            if not re.fullmatch(r"[A-Z0-9&-]{1,20}", sym) or sym.startswith(("IDX-", "CMD-")):
                return bad("An NSE symbol is up to 20 letters, digits, & or -")
            return self._add_nse(sym, nm)
        return 404, {"message": "no such function"}

    def _add_nse(self, sym, nm):
        self.stocks.setdefault(sym, _stock(sym, nm or sym, None, None, None, None, None, None, None, None, exchange="NSE", segment="M"))
        self.stocks[sym].update(asset_class="EQUITY", board="MAIN", unit_label="INR", screener_url=None)
        return 200, sym


# ----- plumbing for Playwright -----------------------------------------------------------------------------------
def serve(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):  # keep test output clean
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(directory)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def stage(tmp: Path, env: dict | None = None) -> Path:
    """Builds the page into tmp and links the real fonts and logo beside it, the way docs/ is laid out."""
    from radar.watchlist_site import build_watchlist_site
    env = env or {"SUPABASE_URL": URL, "SUPABASE_PUBLISHABLE_KEY": PUBLISHABLE}
    tmp.mkdir(parents=True, exist_ok=True)
    assert build_watchlist_site(env, str(tmp / "watchlist.html"))
    link = tmp / "assets"
    if not link.exists():
        link.symlink_to(REPO / "docs" / "assets")
    return tmp


def attach(page, backend: Backend, origin: str) -> None:
    """Routes every request the page makes: its own site goes through, the Supabase project goes to the fake, anything else is
    recorded as foreign and refused."""
    def route(r):
        req = r.request
        if req.url.startswith(origin):
            return r.continue_()
        host = urlparse(req.url).netloc
        if host != HOST:
            backend.foreign.append(req.url)
            return r.abort()
        if backend.offline:
            return r.abort()
        if req.method == "OPTIONS":
            return r.fulfill(status=204, headers=CORS)
        try:
            body = req.post_data_json if req.post_data else None
        except Exception:
            body = None
        status, payload = backend.handle(req.method, req.url, {k.lower(): v for k, v in req.headers.items()}, body)
        r.fulfill(status=status, headers={**CORS, "content-type": "application/json"}, body="" if payload is None else json.dumps(payload))
    page.route("**/*", route)
