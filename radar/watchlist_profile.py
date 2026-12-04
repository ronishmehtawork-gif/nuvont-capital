"""Company profile numbers for the Team Watchlist: what a Screener company page holds besides its results tables.

Read from the page the workers already download (no extra request per company):
  * three more of the top ratios: Book Value (rupees per share), Dividend Yield (per cent) and Face Value (rupees per share)
  * `section#shareholding`: Promoters, FIIs, DIIs, Government and Public in per cent, and the number of shareholders, quarterly and yearly
  * `section#balance-sheet`: the whole sheet, in rupees crore: Equity Capital, Reserves, Borrowings (a bank: Borrowing and Deposits), Other
    Liabilities and Total Liabilities, then Fixed Assets, CWIP, Investments, Other Assets and Total Assets. For a watched stock Screener's
    expandable breakdowns are read too (Cash & Equivalents, Trade Receivables, Inventories, Long- and Short-Term Borrowings, Trade Payables,
    Gross Block) and stored inside the same `balance` value under "s", period by period (no new column)
  * `section#cash-flow`: Operating, Investing and Financing cash flow and the net cash flow, in rupees crore

Named holders (who holds the shares, by name) come from Screener's expandable shareholding rows, which the page loads from a small JSON endpoint per
group; `radar/watchlist_history.py` fetches them and `build_named` below turns them into the compact `n` key stored inside the same `shareholding` column
(no new column): the latest period's holders, at most NAMED_MAX a group, the whole key under NAMED_BYTES.

Not read, not stored, not shown: the written "About" text a company page carries. Only numbers come through here.

Everything is stored as the compact {"p": [period...], "r": {line item: [figure or None...]}} shape the results tables use
(sql/watchlist_profile.sql). A figure that cannot be read, or is impossible (a share of more than 100 per cent), is left blank, never guessed.
Nothing here touches the network or the database: radar/watchlist_sync.py decides when to run it and writes the rows.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from bs4 import BeautifulSoup

from . import watchlist_filings as wf
from .watchlist_history import _cell_number, parse_page as _parse_page, parse_results_table

# lower-case label as Screener prints it (a trailing "+" is dropped before the match) -> label stored
TOP_FIGURES = {"book value": ("book_value", -1e7, 1e7), "dividend yield": ("dividend_yield_pct", 0.0, 100.0), "face value": ("face_value", 0.0001, 1e5)}
BALANCE_ROWS = {"equity capital": "Equity Capital", "reserves": "Reserves", "borrowings": "Borrowings", "borrowing": "Borrowing",
                "deposits": "Deposits", "other liabilities": "Other Liabilities", "total liabilities": "Total Liabilities",
                "fixed assets": "Fixed Assets", "cwip": "CWIP", "investments": "Investments", "other assets": "Other Assets", "total assets": "Total Assets"}
# a breakdown line as Screener prints it (letters only, lower case) -> the label stored
SCHEDULE_ROWS = {"cashequivalents": "Cash & Equivalents", "cashandcashequivalents": "Cash & Equivalents", "tradereceivables": "Trade Receivables",
                 "inventories": "Inventories", "longtermborrowings": "Long-Term Borrowings", "shorttermborrowings": "Short-Term Borrowings",
                 "tradepayables": "Trade Payables", "grossblock": "Gross Block"}
CASH_ROWS = {"cash from operating activity": "Operating", "cash from investing activity": "Investing",
             "cash from financing activity": "Financing", "net cash flow": "Net Cash Flow"}
SHARE_ROWS = {"promoters": "Promoters", "fiis": "FIIs", "diis": "DIIs", "government": "Government", "public": "Public",
              "no. of shareholders": "No. of Shareholders"}
HOLDERS = "No. of Shareholders"
QUARTERS, YEARS, FUNDING_PERIODS = 12, 8, 8
# Screener's investor group (the word in its URL) -> the group name the shareholding table uses; the "others" group is not kept
HOLDER_GROUPS = {"promoters": "Promoters", "foreign_institutions": "FIIs", "domestic_institutions": "DIIs", "government": "Government", "public": "Public"}
WHOLE_GROUPS = ("Promoters", "Government")   # every entity is kept; the other groups keep a holder only from MIN_NAMED_PCT upward
MIN_NAMED_PCT = 1.0
NAMED_MAX, NAME_MAX, NAMED_BYTES = 10, 80, 2500
SKIP_KEYS = ("setAttributes",)      # Screener's own bookkeeping inside an investor answer: not a holder
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LABEL = re.compile(r"^([A-Za-z]{3}) (\d{4})$")
_PCT = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*%?\s*$")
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


def balance_unit(html: str) -> str:
    """The unit line printed under the balance sheet heading ("Consolidated Figures in Rs. Crores"), '' when there is none."""
    sub = BeautifulSoup(html or "", "html.parser").select_one("section#balance-sheet p.sub")
    return sub.get_text(" ", strip=True) if sub is not None else ""


def is_consolidated(html: str) -> bool:
    """Does the page show the consolidated accounts? Screener says so on the company-info element; the breakdown questions must ask for the same ones."""
    el = BeautifulSoup(html or "", "html.parser").select_one("#company-info")
    return el is not None and str(el.get("data-consolidated", "")).strip().lower() in ("true", "1", "yes")


def parse_page(html: str) -> dict:
    """The ordinary page parse of radar/watchlist_history.py, plus the profile numbers and what a breakdown read needs (the unit and the basis)."""
    page = _parse_page(html)
    page["profile"] = parse_profile(html)
    page["balance_unit"], page["consolidated"] = balance_unit(html), is_consolidated(html)
    return page


# ---------------------------------------------------------------------------------- balance sheet breakdowns ----

def _sched_key(label: object) -> str:
    return re.sub(r"[^a-z]", "", label.lower()) if isinstance(label, str) else ""


def build_schedules(raw: dict | None, unit: str = "") -> dict | None:
    """{"p": [period...], "r": {line: [figure or None...]}} from the raw breakdown answers {parent row: {line: {period: figure}}}, keeping only the
    lines in SCHEDULE_ROWS and the newest FUNDING_PERIODS periods; None when nothing usable was in them. Figures are made rupees crore like the
    rest of the sheet; a figure that is not a number, or is impossible, is left blank. Read defensively: Screener's answer is not documented."""
    if not isinstance(raw, dict):
        return None
    found: dict[str, dict[str, float]] = {}
    for payload in raw.values():
        if not isinstance(payload, dict):
            continue
        for name, series in payload.items():
            label = SCHEDULE_ROWS.get(_sched_key(name))
            if not label or label in found or not isinstance(series, dict):
                continue
            by: dict[str, float] = {}
            for period, v in series.items():
                if not isinstance(period, str) or _label_key(period) is None or isinstance(v, bool):
                    continue
                x = v if isinstance(v, (int, float)) else _cell_number(str(v)) if isinstance(v, str) else None
                if isinstance(x, (int, float)) and abs(x) < MAX_CRORE:
                    by[period.strip()] = round(wf.to_crore(float(x), unit), 2)
            if by:
                found[label] = by
    if not found:
        return None
    periods = sorted({p for by in found.values() for p in by}, key=lambda p: _label_key(p) or 0)[-FUNDING_PERIODS:]
    return {"p": periods, "r": {k: [by.get(p) for p in periods] for k, by in found.items()}}


def with_schedules(prof: dict | None, block: dict | None, day: str | None) -> dict | None:
    """Put a breakdown block (fresh or the stored one) and the day it was read inside a profile's balance sheet. The balance is written whole by a
    profile refresh, so without this a refresh would drop the breakdowns. A profile with no balance sheet gets nothing."""
    if prof and isinstance(prof.get("balance"), dict) and isinstance(block, dict) and block.get("p") is not None:
        prof["balance"] = {**prof["balance"], "s": block, **({"sd": day} if day else {})}
    return prof


def schedules_due(stored: dict | None, read_on: str | None, balance: dict | None, today: str, stale_days: int) -> bool:
    """Should a stock's balance sheet breakdowns be read now? When none was ever read, when the sheet has a newer year than the breakdowns, or when
    they are `stale_days` old. A stock whose sheet has no balance rows has nothing to break down."""
    if not isinstance(balance, dict) or not balance.get("p"):
        return False
    if not read_on:
        return True
    try:
        age = (datetime.fromisoformat(today[:10]) - datetime.fromisoformat(str(read_on)[:10])).days
    except ValueError:
        return True
    sp = stored.get("p") if isinstance(stored, dict) else None
    newest = max((k for k in (_label_key(p) for p in balance["p"]) if k is not None), default=None)
    have = max((k for k in (_label_key(p) for p in (sp or [])) if k is not None), default=None)
    return age >= stale_days or (newest is not None and (have is None or newest > have) and age >= 7)


def profile_row(ticker: str, profile: dict | None, now_iso: str) -> dict | None:
    """The `stock_financials` columns to merge for this profile, or None when the page held none. Only the columns that were found
    are sent, so a merge never blanks a stored figure and never touches the results columns."""
    if not profile:
        return None
    row = {k: v for k, v in profile.items() if v is not None and k in ("book_value", "dividend_yield_pct", "face_value", "shareholding", "balance", "cashflow")}
    return {"ticker": ticker, **row, "profile_fetched_at": now_iso} if row else None


# ------------------------------------------------------------------------------------------ named holders ----

def _label_key(label: object) -> int | None:
    """"Sep 2026" -> months since year 0 (a sortable number), None for anything that is not a month and year."""
    m = _LABEL.match(label.strip()) if isinstance(label, str) else None
    if not m or m.group(1).title() not in MONTHS:
        return None
    return int(m.group(2)) * 12 + MONTHS.index(m.group(1).title())


def shift_label(label: str, months: int) -> str | None:
    """The label `months` earlier or later ("Sep 2026", -3 -> "Jun 2026"); None when the label is not a month and year."""
    k = _label_key(label)
    if k is None:
        return None
    k += months
    return f"{MONTHS[k % 12]} {k // 12}" if k >= 12 else None


def _pct(v: object) -> float | None:
    """A share as Screener prints it ("3.12%", "3.12") in [0, 100.5], else None; never guessed."""
    m = _PCT.match(v) if isinstance(v, str) else None
    if m is None and isinstance(v, (int, float)) and not isinstance(v, bool):
        x = float(v)
    elif m is not None:
        x = float(m.group(1))
    else:
        return None
    return round(x, 2) if 0 <= x <= 100.5 else None


def _name(v: object) -> str:
    """A holder name as plain text: control characters and runs of spaces collapse, cut at NAME_MAX. Markup is left as the characters it is."""
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", v)).strip()[:NAME_MAX].strip() if isinstance(v, str) else ""


def latest_label(payloads: dict) -> str | None:
    """The newest month-and-year label across the holder payloads (promoters first: every company has them), None when there is none."""
    for group in ["promoters"] + [g for g in payloads if g != "promoters"]:
        best = None
        holders = {k: v for k, v in payloads[group].items() if k not in SKIP_KEYS} if isinstance(payloads.get(group), dict) else {}
        for series in holders.values():
            for label in series if isinstance(series, dict) else ():
                k = _label_key(label)
                if k is not None and (best is None or k > best[0]):
                    best = (k, label.strip())
        if best:
            return best[1]
    return None


def _rows(payload: object, group: str, period: str, before: str | None) -> list[list]:
    """[[name, share, share a quarter earlier or None], ...] for one group at `period`, largest first, capped at NAMED_MAX."""
    rows: list[list] = []
    if not isinstance(payload, dict):
        return rows
    for raw_name, series in payload.items():
        if raw_name in SKIP_KEYS:
            continue
        name = _name(raw_name)
        if not name or not isinstance(series, dict):
            continue
        now = _pct(series.get(period))
        if now is None or (group not in WHOLE_GROUPS and now < MIN_NAMED_PCT) or (group in WHOLE_GROUPS and now <= 0):
            continue
        rows.append([name, now, _pct(series.get(before)) if before else None])
    rows.sort(key=lambda r: (-r[1], r[0].lower()))
    return rows[:NAMED_MAX]


def _size(n: dict) -> int:
    return len(json.dumps(n, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def missing_named(period: str | None, now_iso: str) -> dict | None:
    """The `n` key for a company Screener has no investor answer for at all (every group a 404): no holders, marked "m" so the page says Screener lists
    none rather than that it names nobody under 1%. None without a period to date it by."""
    if not period:
        return None
    n: dict = {"p": period, "at": now_iso, "g": {}, "m": 1}
    before = shift_label(period, -3)
    if before:
        n["q"] = before
    return n


def build_named(payloads: dict, now_iso: str, fallback_period: str | None = None) -> dict | None:
    """The `n` key stored inside `shareholding`: {"p": period, "q": the quarter before it, "at": when read, "g": {group: [[name, share, earlier share|None]]}},
    from the raw payloads {screener group word: {holder: {period label: share text}}}. None when no period can be found at all (nothing to say; the
    shareholding table's own latest period may be given as the fallback). A company
    Screener names nobody for gets "g": {} so it is not asked again at once. Promoter and government entities are all kept, the other groups from
    MIN_NAMED_PCT upward; if the key is over NAMED_BYTES the smallest holders go first. Holders keep Screener's own names (the same person listed twice
    stays two rows, "Name" and "Name - 2": nothing is merged on a guess)."""
    if not isinstance(payloads, dict):
        return None
    period = latest_label(payloads) or fallback_period
    if period is None:
        return None
    before = shift_label(period, -3)
    groups: dict[str, list[list]] = {}
    for word, group in HOLDER_GROUPS.items():
        rows = _rows(payloads.get(word), group, period, before)
        if rows:
            groups[group] = rows
    n: dict = {"p": period, "at": now_iso, "g": groups}
    if before:
        n["q"] = before
    while _size(n) > NAMED_BYTES:
        smallest = min(((g, i) for g, rows in groups.items() for i in range(len(rows))), key=lambda gi: (groups[gi[0]][gi[1]][1], gi[0], -gi[1]), default=None)
        if smallest is None:
            break
        groups[smallest[0]].pop(smallest[1])
        if not groups[smallest[0]]:
            del groups[smallest[0]]
    return n


def latest_share_period(shareholding: dict | None) -> str | None:
    """The newest column of the quarterly shareholding table that holds a share, as the page will show it ("As at ..."); None without one."""
    q = shareholding.get("q") if isinstance(shareholding, dict) else None
    if not q:
        return None
    for i in range(len(q["p"]) - 1, -1, -1):
        if any(q["r"].get(k) and q["r"][k][i] is not None for k in HOLDER_GROUPS.values()):
            return q["p"][i]
    return None


def holders_due(stored: dict | None, table_period: str | None, now_iso: str, stale_days: int) -> bool:
    """Whether a stock's named holders should be read again: none stored, the table has moved on to a later period than the holders are as at, or the
    read is `stale_days` old."""
    if not isinstance(stored, dict) or not stored.get("p"):
        return True
    a, b = _label_key(stored.get("p")), _label_key(table_period) if table_period else None
    if a is not None and b is not None and b > a:
        return True
    try:
        age = datetime.fromisoformat(now_iso) - datetime.fromisoformat(str(stored.get("at")))
    except (ValueError, TypeError):
        return True
    return age.days >= stale_days


def with_holders(row: dict | None, holders: dict | None) -> dict | None:
    """`profile_row` output with the stored named holders put back into its shareholding (the column is written whole, so without this a
    profile refresh would drop them). Returns the row."""
    if row and holders and isinstance(row.get("shareholding"), dict):
        row["shareholding"] = {**row["shareholding"], "n": holders}
    return row
