"""Company profile numbers for the Team Watchlist: what a Screener company page holds besides its results tables.

Read from the page the workers already download (no extra request per company):
  * three more of the top ratios: Book Value (rupees per share), Dividend Yield (per cent) and Face Value (rupees per share)
  * `section#shareholding`: Promoters, FIIs, DIIs, Government and Public in per cent, and the number of shareholders, quarterly and yearly
  * `section#balance-sheet`: the few lines that show how a company is funded: Equity Capital, Reserves, Borrowings (a bank: Borrowing and
    Deposits) and Total Liabilities, in rupees crore
  * `section#cash-flow`: Operating, Investing and Financing cash flow and the net cash flow, in rupees crore

Not read, not stored, not shown: the written "About" text a company page carries. Only numbers come through here.

Everything is stored as the compact {"p": [period...], "r": {line item: [figure or None...]}} shape the results tables use
(sql/watchlist_profile.sql). A figure that cannot be read, or is impossible (a share of more than 100 per cent), is left blank, never guessed.
Nothing here touches the network or the database: radar/watchlist_sync.py decides when to run it and writes the rows.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from . import watchlist_filings as wf
from .watchlist_history import parse_page as _parse_page, parse_results_table

# lower-case label as Screener prints it (a trailing "+" is dropped before the match) -> label stored
TOP_FIGURES = {"book value": ("book_value", -1e7, 1e7), "dividend yield": ("dividend_yield_pct", 0.0, 100.0), "face value": ("face_value", 0.0001, 1e5)}
BALANCE_ROWS = {"equity capital": "Equity Capital", "reserves": "Reserves", "borrowings": "Borrowings", "borrowing": "Borrowing",
                "deposits": "Deposits", "total liabilities": "Total Liabilities"}
CASH_ROWS = {"cash from operating activity": "Operating", "cash from investing activity": "Investing",
             "cash from financing activity": "Financing", "net cash flow": "Net Cash Flow"}
SHARE_ROWS = {"promoters": "Promoters", "fiis": "FIIs", "diis": "DIIs", "government": "Government", "public": "Public",
              "no. of shareholders": "No. of Shareholders"}
HOLDERS = "No. of Shareholders"
QUARTERS, YEARS, FUNDING_PERIODS = 12, 8, 8
MAX_CRORE = 1e9          # no balance-sheet or cash-flow line is this large in rupees crore: more means a misread


def _top_figures(soup: BeautifulSoup) -> dict:
    out: dict = {}
    for li in soup.select("#top-ratios li"):
        name_el, val_el = li.select_one(".name"), li.select_one(".value")
        if name_el is None or val_el is None:
            continue
        spec = TOP_FIGURES.get(re.sub(r"\s+", " ", name_el.get_text(" ", strip=True)).lower())
        nums = wf._numbers(val_el)
        if spec and nums:
            v = wf._in_range(nums[0], spec[1], spec[2])
            if v is not None:
                out[spec[0]] = v
    return out


def _clean(block: dict | None, lo: float, hi: float, count_label: str | None = None) -> dict | None:
    """Blank every figure outside [lo, hi] (the count of holders is held to whole numbers from 0 instead); None when nothing is left."""
    if not block:
        return None
    rows = {}
    for label, figures in block["r"].items():
        if label == count_label:
            fixed = [int(v) if v is not None and 0 <= v < 1e10 else None for v in figures]
        else:
            fixed = [v if v is not None and lo <= v <= hi else None for v in figures]
        if any(v is not None for v in fixed):
            rows[label] = fixed
    return {"p": block["p"], "r": rows} if rows else None


def _shareholding(section) -> dict | None:
    """{"q": quarterly, "y": yearly} from the shareholding section's tables. A table says which it is by the id of what holds it
    (quarterly-shp, yearly-shp); failing that, the first is the quarterly one and the second the yearly one."""
    if section is None:
        return None
    found: dict[str, dict] = {}
    for i, table in enumerate(section.select("table")):
        holder = table.find_parent(id=re.compile(r"quarterly|yearly", re.I))
        key = "y" if (holder is not None and "yearly" in str(holder.get("id", "")).lower()) else "q" if holder is not None else ("q" if i == 0 else "y")
        if key in found:
            continue
        block = parse_results_table(table, money=False, keep=SHARE_ROWS, max_periods=QUARTERS if key == "q" else YEARS)
        block = _clean(block, -0.5, 100.5, HOLDERS)
        if block:
            found[key] = block
    return found or None


def parse_profile(html: str) -> dict:
    """The profile numbers on one Screener page, as {column: value}; only what was found, so a missing section never blanks a stored one."""
    soup = BeautifulSoup(html or "", "html.parser")
    out = _top_figures(soup)
    holding = _shareholding(soup.select_one("section#shareholding"))
    if holding:
        out["shareholding"] = holding
    balance = _clean(parse_results_table(soup.select_one("section#balance-sheet"), keep=BALANCE_ROWS, max_periods=FUNDING_PERIODS), -MAX_CRORE, MAX_CRORE)
    if balance:
        out["balance"] = balance
    cash = _clean(parse_results_table(soup.select_one("section#cash-flow"), keep=CASH_ROWS, max_periods=FUNDING_PERIODS), -MAX_CRORE, MAX_CRORE)
    if cash:
        out["cashflow"] = cash
    return out


def parse_page(html: str) -> dict:
    """The ordinary page parse of radar/watchlist_history.py, plus the profile numbers."""
    page = _parse_page(html)
    page["profile"] = parse_profile(html)
    return page


def profile_row(ticker: str, profile: dict | None, now_iso: str) -> dict | None:
    """The `stock_financials` columns to merge for this profile, or None when the page held none. Only the columns that were found
    are sent, so a merge never blanks a stored figure and never touches the results columns."""
    if not profile:
        return None
    row = {k: v for k, v in profile.items() if v is not None and k in ("book_value", "dividend_yield_pct", "face_value", "shareholding", "balance", "cashflow")}
    return {"ticker": ticker, **row, "profile_fetched_at": now_iso} if row else None
