"""Price and results history for the Team Watchlist: what Screener's company page and its chart feed hold, turned into
the rows of `stock_history` and `stock_financials` (sql/watchlist_history.sql).

Nothing here talks to the database. These are the pure pieces (parsers, row builders) and the one polite request for
the chart; radar/watchlist_sync.py decides when to run them and writes the rows.

What Screener gives us
  * `#company-info[data-company-id]` is the number its chart feed is asked by.
  * `/api/company/<id>/chart/?q=Price&days=N` is the closing prices it holds as [["2005-04-01", "64.14"], ...]. For up
    to about 400 days it is one close per trading day; for longer it is one per week (all the way back to 2005 for an old
    company, about 30 KB). So each stock is asked twice, once for each, and the two are joined: weekly closes for the
    long past, daily closes for the last year and a bit.
  * `section#quarters` and `section#profit-loss` are the results tables: periods across, a row per line item, in rupees
    crore (EPS in rupees per share, margin and tax rows in per cent).

Money is stored in crore. Screener quotes crore already; to_crore() converts a table that says lakh or thousand.
The all-time high and low are worked out from these closing prices, so they are labelled as closing prices on the page.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from urllib.parse import quote

from bs4 import BeautifulSoup

from . import watchlist_filings as wf
from .watchlist_net import Net

CHART_URL = "https://www.screener.in/api/company/{cid}/chart/?q=Price&days={days}&consolidated=false"
LONG_DAYS, RECENT_DAYS = 10000, 400
# the small JSON answer behind each expandable shareholding row on a company page: {holder: {"Sep 2026": "3.12%", ...}}, one request per group
HOLDERS_URL = "https://www.screener.in/api/3/{cid}/investors/{group}/quarterly/"
SCHEDULES_URL = "https://www.screener.in/api/company/{cid}/schedules/?parent={parent}&section=balance-sheet&consolidated={cons}"
SCHEDULE_PARENTS = ("Borrowings", "Other Liabilities", "Fixed Assets", "Other Assets")   # the balance sheet rows that open into a breakdown
HOLDER_GROUP_WORDS = ("promoters", "foreign_institutions", "domestic_institutions", "government", "public")
MAX_POINTS = 4000      # the table's own limit
MAX_PERIODS = 40       # likewise, for each results table
MAX_ROWS = 16          # line items kept per table
MAX_LABEL = 40
# A column head: "Mar 2025", "TTM", or a month and year with one or two short notes after it. Screener adds a note to a year that
# was not twelve months long ("Mar 2016 15m") and a "(S)" to a year shown from the standalone accounts because consolidated ones
# are not available; a year can carry both ("Mar 2015 (S) 15m", "Mar 2015 (S) 6m"). One odd head must not cost the whole table.
PERIOD = re.compile(r"[A-Za-z]{3} \d{4}(?: ?\S{1,8})?(?: \S{1,8})?|TTM")
PRICE_LO, PRICE_HI = 0.01, 10_000_000
# Line items a table may carry that are not figures of the business: the growth toggle, the filing link, the payout.
SKIP_LABELS = ("raw pdf", "yoy sales growth", "sales growth", "yoy profit growth", "profit growth")


# ---------------------------------------------------------------------------------------------------- the page ----

def parse_company_id(html: str) -> int | None:
    """Screener's own id for the company (what its chart feed is asked by), or None."""
    soup = BeautifulSoup(html or "", "html.parser")
    el = soup.select_one("#company-info[data-company-id]")
    raw = el.get("data-company-id") if el is not None else None
    return int(raw) if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,9}", raw.strip()) and int(raw) > 0 else None


def _cell_number(text: str) -> float | None:
    """'231,886' -> 231886.0, '12%' -> 12.0, '-1,234.5' -> -1234.5, '' -> None."""
    t = re.sub(r"[\s ]", "", text or "").replace(",", "")
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)%?", t)
    if not m:
        return None
    v = float(m.group(1))
    return round(v, 2) if abs(v) < 1e12 else None


def _label(td) -> str:
    text = re.sub(r"[\s ]+", " ", td.get_text(" ", strip=True) if td is not None else "").strip()
    return re.sub(r"\s*\+$", "", text).strip()  # Screener marks the rows that open a breakdown with a trailing "+"


def parse_results_table(section, *, money: bool = True, keep: dict[str, str] | None = None, max_periods: int = MAX_PERIODS) -> dict | None:
    """One results section (or one table) as {"p": [period, ...], "r": {line item: [figure or None, ...]}}, or None when it holds none.
    `keep` (lower-case label as printed -> label to store) limits the table to those rows, in the order printed; `money=False` leaves
    every figure as printed (a shareholding table is per cent and a count of holders, not rupees)."""
    if section is None:
        return None
    table = section if getattr(section, "name", "") == "table" else section.select_one("table")
    if table is None:
        return None
    heads = [re.sub(r"\s+", " ", th.get_text(" ", strip=True)) for th in table.select("thead th")][1:]
    if not heads or not all(PERIOD.fullmatch(h) for h in heads):
        return None
    holder = (section.find_parent("section") or section) if section is table else section
    sub = holder.select_one("p.sub")
    unit = sub.get_text(" ", strip=True) if sub is not None else ""
    rows: dict[str, list[float | None]] = {}
    for tr in table.select("tbody tr"):
        if tr.has_attr("data-sales-growth"):
            continue
        cells = tr.find_all("td")
        if len(cells) != len(heads) + 1:
            continue
        label = _label(cells[0])
        if keep is not None:
            label = keep.get(re.split(r"[:(]", label, maxsplit=1)[0].strip().lower(), "")
            if not label or label in rows:
                continue
        elif not label or len(label) > MAX_LABEL or label.lower() in SKIP_LABELS or label.lower().endswith("growth") or label in rows:
            continue
        figures = [_cell_number(c.get_text(" ", strip=True)) for c in cells[1:]]
        if all(v is None for v in figures):
            continue
        if money and "%" not in label and not label.lower().startswith("eps"):  # per cent and per-share rows are not money totals
            figures = [None if v is None else round(wf.to_crore(v, unit), 2) for v in figures]
        rows[label] = figures
        if len(rows) >= MAX_ROWS:
            break
    if not rows:
        return None
    cut = slice(max(0, len(heads) - max_periods), None)
    return {"p": heads[cut], "r": {k: v[cut] for k, v in rows.items()}}


def parse_results(html: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    return {"quarterly": parse_results_table(soup.select_one("section#quarters")),
            "annual": parse_results_table(soup.select_one("section#profit-loss"))}


def parse_page(html: str) -> dict:
    """The ordinary Screener page parse, plus the company id and the results tables."""
    page = wf.parse_screener(html)
    page["company_id"] = parse_company_id(html)
    page["results"] = parse_results(html)
    return page


def financials_row(ticker: str, results: dict, now_iso: str) -> dict | None:
    """The `stock_financials` row, or None when the page held no results at all."""
    if not results or not (results.get("quarterly") or results.get("annual")):
        return None
    return {"ticker": ticker, "quarterly": results.get("quarterly"), "annual": results.get("annual"), "fetched_at": now_iso}


# --------------------------------------------------------------------------------------------------- the chart ----

def chart_closes(text: str) -> dict[date, float] | None:
    """{day: closing price} from one answer of the chart feed, or None when it holds no usable prices."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    sets = data.get("datasets") if isinstance(data, dict) else None
    if not isinstance(sets, list):
        return None
    values = None
    for d in sets:
        if isinstance(d, dict) and d.get("metric") == "Price" and isinstance(d.get("values"), list):
            values = d["values"]
            break
    if values is None:
        return None
    by_day: dict[date, float] = {}
    for pair in values:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        try:
            day = date.fromisoformat(str(pair[0])[:10])
            px = round(float(pair[1]), 2)
        except (ValueError, TypeError):
            continue
        if PRICE_LO <= px <= PRICE_HI:
            by_day[day] = px
    return by_day or None


def parse_chart(text: str, recent_text: str | None = None) -> dict | None:
    """The columns of a `stock_history` row (everything except the ticker), or None when the answer holds no prices.
    `text` is the long (weekly) history; `recent_text`, when given, is the daily history of the last year and a bit, which
    replaces the weekly points from its first day on."""
    by_day = chart_closes(text)
    if by_day is None:
        return None
    recent = chart_closes(recent_text) if recent_text else None
    if recent:
        cut = min(recent)
        by_day = {**{d: p for d, p in by_day.items() if d < cut}, **recent}
    days = sorted(by_day)[-MAX_POINTS:]
    closes = [by_day[d] for d in days]
    hi, lo = max(range(len(closes)), key=lambda i: (closes[i], i)), min(range(len(closes)), key=lambda i: (closes[i], -i))
    return {
        "closes": {"d": [int(d.strftime("%Y%m%d")) for d in days], "c": closes},
        "points": len(days), "first_on": days[0].isoformat(), "last_on": days[-1].isoformat(),
        "ath": closes[hi], "ath_on": days[hi].isoformat(), "atl": closes[lo], "atl_on": days[lo].isoformat(),
    }


def fetch_chart(net: Net, company_id: int) -> tuple[dict | None, str]:
    """(columns of a stock_history row or None, outcome). Outcome is 'ok', 'empty' (Screener holds no prices) or
    'failed' (refused or unreachable: try again later). Two requests: the long weekly history and the recent daily one."""
    headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest", "Referer": "https://www.screener.in/"}
    texts = []
    for days in (LONG_DAYS, RECENT_DAYS):
        r = net.get(CHART_URL.format(cid=int(company_id), days=days), gap=wf.SCREENER_GAP, headers=headers)
        if r.status == 404 and days == LONG_DAYS:
            return None, "empty"
        if r.status == 404:
            texts.append("")   # no daily history: the weekly one stands alone
            continue
        if not r.ok:
            return None, "failed"
        texts.append(r.text)
        if days == LONG_DAYS and chart_closes(r.text) is None:
            return None, "empty"
    row = parse_chart(texts[0], texts[1])
    return (row, "ok") if row else (None, "empty")


def fetch_holders(net: Net, company_id: int) -> tuple[dict | None, str]:
    """(raw payloads {group word: {holder: {period label: share text}}} or None, outcome). One request per group, so up to five. Outcome is 'ok'
    (at least one group answered with JSON; a group Screener has none for, a 404 or an empty answer, is simply empty), 'missing' (every group was a
    404: Screener has no such endpoint for this company) or 'failed' (refused, unreachable or not JSON: try again later, store nothing)."""
    headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest", "Referer": "https://www.screener.in/"}
    out: dict = {}
    answered = 0
    for word in HOLDER_GROUP_WORDS:
        r = net.get(HOLDERS_URL.format(cid=int(company_id), group=word), gap=wf.SCREENER_GAP, headers=headers)
        if r.status == 404:
            out[word] = {}
            continue
        if not r.ok:
            return None, "failed"
        try:
            data = json.loads(r.text)
        except ValueError:
            return None, "failed"
        if not isinstance(data, dict):
            return None, "failed"
        out[word] = data
        answered += 1
    return (out, "ok") if answered else (None, "missing")


def fetch_schedules(net: Net, company_id: int, consolidated: bool) -> tuple[dict | None, str]:
    """(raw payloads {parent row: {line item: {period label: figure}}} or None, outcome): Screener's expandable balance-sheet breakdowns, one
    request per parent row (up to four). Outcome is 'ok' (at least one answered with JSON; a 404 or an empty answer is simply empty), 'missing'
    (every one was a 404: no such endpoint for this company) or 'failed' (refused, unreachable or not JSON: try again later, store nothing)."""
    headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest", "Referer": "https://www.screener.in/"}
    out: dict = {}
    answered = 0
    for parent in SCHEDULE_PARENTS:
        r = net.get(SCHEDULES_URL.format(cid=int(company_id), parent=quote(parent, safe=""), cons="true" if consolidated else ""), gap=wf.SCREENER_GAP, headers=headers)
        if r.status == 404:
            out[parent] = {}
            continue
        if not r.ok:
            return None, "failed"
        try:
            data = json.loads(r.text)
        except ValueError:
            return None, "failed"
        if not isinstance(data, dict):
            return None, "failed"
        out[parent] = data
        answered += 1
    return (out, "ok") if answered else (None, "missing")


def history_row(ticker: str, chart: dict, now_iso: str) -> dict:
    return {"ticker": ticker, **chart, "checked_at": now_iso}


# ------------------------------------------------------------------------------------------------ NSE, by day ----

def fetch_nse_day(net: Net, now: datetime, day: date, tickers: set[str], index: str) -> tuple[list[dict], bool]:
    """(announcement rows for the known tickers on one day, whether NSE answered). `index` is 'equities' or 'sme'."""
    if index not in ("equities", "sme"):
        raise ValueError("index must be equities or sme")
    url = wf.NSE_URL.format(a=day, b=day).replace("index=equities", f"index={index}")
    r = net.get(url, gap=wf.NSE_GAP, headers={"Referer": wf.NSE_REFERER, "Accept": "application/json"}, timeout=60)
    if not r.ok:
        return [], False
    return wf.parse_nse(r.text, tickers, now, max_age_days=800), True


def utc_iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")
