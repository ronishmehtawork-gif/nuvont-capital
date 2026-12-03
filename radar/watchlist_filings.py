"""Exchange announcements for the Team Watchlist, and the figures on a Screener company page.

Sources
  * NSE's own announcements API, one market-wide request for the last few days, filtered to the stocks being watched.
    (NSE's terms restrict automated collection; the desk has accepted that and can switch this off with the
    repository variable WATCHLIST_NSE_ANNOUNCEMENTS=off.)
  * Screener's company page: the latest five BSE filings, plus market cap, P/E, ROE, ROCE and the 52-week range.
    BSE's own feed refuses GitHub's servers, so Screener's list is how BSE filings arrive. It holds only five, so a
    burst can push older ones out before they are seen: the sync says so rather than pretending to be complete.

Links: only a direct https link on the exchanges' own domains is kept (an http link is upgraded first). The PDF itself
is never fetched or stored. Money on a Screener page is converted to rupees crore, once, here.
"""
from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse, urlunparse

from bs4 import BeautifulSoup

from .watchlist_net import Net

IST = timezone(timedelta(hours=5, minutes=30))
NSE_URL = ("https://www.nseindia.com/api/corporate-announcements?index=equities"
           "&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}")
NSE_REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
NSE_GAP = 2.0
SCREENER_GAP = 4.0
EXCHANGE_HOSTS = ("bseindia.com", "nseindia.com", "nseindia.in")
SCREENER_URL_RE = re.compile(r"^https://www\.screener\.in/company/[A-Za-z0-9&.-]{1,30}/(consolidated/)?$")
TICKER_RE = re.compile(r"^[A-Z0-9&.-]{1,30}$")

_CTRL = re.compile(r"[\x00-\x1f\x7f​-‏  ﻿]")


def clean_text(value, limit: int) -> str:
    """Plain one-line text: tags and entities removed, control and zero-width characters dropped, spaces collapsed."""
    t = htmllib.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))
    t = re.sub(r"\s+", " ", _CTRL.sub(" ", t)).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def normalize_pdf_url(url) -> str | None:
    """https link on an exchange domain, or None. http is upgraded to https; fragments, user-info and odd ports are refused."""
    u = str(url or "").strip()
    if u.startswith("//"):
        u = "https:" + u
    if not u or len(u) > 500 or not u.isascii() or re.search(r"""[\s<>"'\\]""", u):
        return None
    p = urlparse(u)
    if p.scheme not in ("http", "https") or p.username or p.password or (p.port not in (None, 80, 443)):
        return None
    host = (p.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in EXCHANGE_HOSTS):
        return None
    return urlunparse(("https", host, p.path or "/", p.params, p.query, ""))


def exchange_of(url: str) -> str | None:
    host = urlparse(url).hostname or ""
    if host == "bseindia.com" or host.endswith(".bseindia.com"):
        return "bse"
    if any(host == h or host.endswith("." + h) for h in ("nseindia.com", "nseindia.in")):
        return "nse"
    return None


def source_hash(source: str, ticker: str, key: str) -> str:
    return hashlib.sha256(f"{source}|{ticker}|{key}".encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------- NSE announcements ----

def _nse_time(row: dict) -> datetime | None:
    for key, fmt in (("sort_date", "%Y-%m-%d %H:%M:%S"), ("an_dt", "%d-%b-%Y %H:%M:%S"), ("exchdisstime", "%d-%b-%Y %H:%M:%S")):
        try:
            return datetime.strptime(str(row.get(key) or "").strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def parse_nse(text: str, watched: set[str], now: datetime, max_age_days: int = 30) -> list[dict]:
    """Announcement rows for the watched symbols. A row with no usable time is dropped, since a filing's date matters
    (it decides what is 'new today'); a row with no valid link is kept, without the link."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    rows = data if isinstance(data, list) else (data.get("data") if isinstance(data, dict) else None)
    if not isinstance(rows, list):
        return []
    oldest = now - timedelta(days=max_age_days)
    out: list[dict] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").strip().upper()
        if sym not in watched or not TICKER_RE.match(sym):
            continue
        when = _nse_time(r)
        if when is None or when < oldest or when > now + timedelta(days=1):
            continue
        category = clean_text(r.get("desc"), 80) or None
        headline = clean_text(r.get("attchmntText"), 400)
        title = clean_text(headline or category, 300)
        if not title:
            continue
        link = normalize_pdf_url(r.get("attchmntFile"))
        key = str(r.get("seq_id") or link or f"{title}|{when.isoformat()}")
        out.append({
            "ticker": sym, "source": "nse", "source_hash": source_hash("nse", sym, key), "title": title, "category": category,
            "detail": headline if headline and headline != title else None, "pdf_url": link,
            "published_at": when.astimezone(timezone.utc).isoformat(timespec="seconds"),
        })
    return out


NSE_INDEXES = ("equities", "sme")      # NSE keeps the main board and the Emerge (SME) platform in two separate feeds


def fetch_nse_index(net: Net, now: datetime, watched: set[str], days: int, index: str) -> tuple[list[dict], bool]:
    """(announcements for the watched symbols in one NSE feed, whether it answered). One request covers every company in the feed."""
    if index not in NSE_INDEXES:
        raise ValueError("index must be equities or sme")
    t = now.astimezone(IST).date()
    url = NSE_URL.format(a=t - timedelta(days=days), b=t).replace("index=equities", f"index={index}")
    r = net.get(url, gap=NSE_GAP, headers={"Referer": NSE_REFERER, "Accept": "application/json"}, timeout=30)
    if not r.ok:
        return [], False
    return parse_nse(r.text, watched, now), True


def fetch_nse(net: Net, now: datetime, watched: set[str], days: int = 2) -> tuple[list[dict], bool]:
    """(announcements for the watched symbols from the main-board and the SME feeds, whether NSE answered at least one of them).
    Two requests, each for every company in its feed. A watched SME stock's filings come from the second."""
    rows: dict[str, dict] = {}
    answered = False
    for index in NSE_INDEXES:
        got, ok = fetch_nse_index(net, now, watched, days, index)
        rows.update({r["source_hash"]: r for r in got})
        answered = answered or ok
    return list(rows.values()), answered


# -------------------------------------------------------------------------------------------- Screener company page ----

def to_crore(number: float, unit_text: str) -> float:
    """A money figure in rupees crore. Screener quotes crore; lakh and thousand are converted if ever shown."""
    u = (unit_text or "").lower()
    if "lakh" in u or "lac" in u:
        return number / 100.0
    if "thousand" in u:
        return number / 10_000.0
    return number


def _numbers(el) -> list[float]:
    out = []
    for m in re.finditer(r"-?\d[\d,]*\.?\d*", el.get_text(" ", strip=True) if el is not None else ""):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def _in_range(v: float | None, lo: float, hi: float) -> float | None:
    return round(v, 2) if v is not None and lo <= v <= hi else None


def parse_screener(html: str) -> dict:
    """What a Screener company page tells us. `recognised` is False for anything that is not a company page (a login
    wall, a soft 404), and then nothing from it should be written."""
    soup = BeautifulSoup(html or "", "html.parser")
    ratios: dict[str, float | None] = {}
    seen = 0
    for li in soup.select("#top-ratios li"):
        name_el, val_el = li.select_one(".name"), li.select_one(".value")
        if name_el is None or val_el is None:
            continue
        name = re.sub(r"\s+", " ", name_el.get_text(" ", strip=True)).lower()
        nums = _numbers(val_el)
        unit = val_el.get_text(" ", strip=True)
        seen += 1
        if name == "market cap" and nums:
            ratios["market_cap_cr"] = _in_range(to_crore(nums[0], unit), 0, 1e8)
        elif name == "current price" and nums:
            ratios["ltp"] = _in_range(nums[0], 0.01, 1e6)
        elif name == "high / low" and len(nums) >= 2:
            ratios["w52_high"], ratios["w52_low"] = _in_range(nums[0], 0.01, 1e6), _in_range(nums[1], 0.01, 1e6)
        elif name == "stock p/e":
            ratios["pe"] = _in_range(nums[0] if nums else None, -10_000, 100_000)
        elif name == "roce":
            ratios["roce_pct"] = _in_range(nums[0] if nums else None, -1000, 1000)
        elif name == "roe":
            ratios["roe_pct"] = _in_range(nums[0] if nums else None, -1000, 1000)
    h1 = soup.select_one("h1")
    name = clean_text(h1.get_text(" ", strip=True), 160) if h1 is not None else ""

    def titled(*titles: str) -> str | None:
        for t in titles:
            a = soup.find("a", attrs={"title": t})
            if a is not None and clean_text(a.get_text(" ", strip=True), 120):
                return clean_text(a.get_text(" ", strip=True), 120)
        return None

    bse_code = None
    for a in soup.find_all("a", href=True):
        m = re.search(r"bseindia\.com/stock-share-price/[^/]+/[^/]+/(\d{6})(?:/|$)", a["href"])
        if m:
            bse_code = m.group(1)
            break
    figures = {k: v for k, v in ratios.items() if v is not None}
    return {
        "board": _bse_board(soup),
        "recognised": seen >= 3 and bool(figures),
        # a real company page whose ratio boxes are empty: what Screener serves at /consolidated/ for a company that
        # only reports standalone accounts
        "blank": seen >= 3 and not figures,
        "name": name or None,
        "sector": titled("Sector", "Broad Sector", "Broad Industry"),
        "industry": titled("Industry"),
        "bse_code": bse_code,
        "ratios": figures,
        "announcements": _screener_announcements(soup),
    }


def _bse_board(soup: BeautifulSoup) -> str | None:
    """MAIN or SME from the label of the BSE link in the page header ("BSE: 500325", "BSE - SME: 544877"), None when there is no BSE link
    or its label says neither. Only the short label of the link is read, never the company's own text."""
    for a in soup.find_all("a", href=True):
        if not re.search(r"bseindia\.com/stock-share-price/", a["href"]):
            continue
        label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        if re.match(r"^BSE\s*-\s*SME\b", label, re.I):
            return "SME"
        if re.match(r"^BSE\b", label, re.I):
            return "MAIN"
        return None
    return None


def _screener_announcements(soup: BeautifulSoup) -> list[dict]:
    items = []
    for h3 in soup.select("#documents h3"):
        if "announcement" not in h3.get_text(" ", strip=True).lower():
            continue
        ul = h3.find_next("ul")
        for li in (ul.find_all("li") if ul is not None else []):
            a = li.find("a", href=True)
            t = li.find("time", attrs={"datetime": True})
            if a is None or t is None:
                continue
            try:
                when = datetime.fromisoformat(t["datetime"].strip())
            except ValueError:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=IST)
            url = normalize_pdf_url(a["href"])
            if url is None:
                continue
            note = a.find(["div", "span"], class_=re.compile(r"ink-600"))
            detail = ""
            if note is not None:
                note_text = note.get_text(" ", strip=True)
                detail = note_text.split(" - ", 1)[1] if " - " in note_text else ""
                note.extract()  # what is left of the link is the headline
            title = clean_text(a.get_text(" ", strip=True), 300)
            if not title:
                continue
            items.append({"title": title, "detail": clean_text(detail, 400) or None, "pdf_url": url,
                          "published_at": when.astimezone(timezone.utc).isoformat(timespec="seconds"), "source": exchange_of(url)})
        break
    return items


def screener_slug(ticker: str) -> str:
    return quote(ticker, safe="&.-")


def fetch_screener(net: Net, ticker: str, parse=parse_screener) -> tuple[dict | None, str | None, str]:
    """(parsed page or None, canonical screener_url or None, outcome). Outcome is 'ok', 'missing' (404 or not a company
    page: remember we looked) or 'failed' (refused or unreachable: try again later). `parse` may be a richer parser that
    still returns the `recognised` and `blank` flags of parse_screener."""
    slug = screener_slug(ticker)
    for suffix in ("/consolidated/", "/"):
        url = f"https://www.screener.in/company/{slug}{suffix}"
        r = net.get(url, gap=SCREENER_GAP, headers={"Accept": "text/html"})
        if r.status == 404:
            continue
        if not r.ok:
            return None, None, "failed"
        page = parse(r.text)
        if page["blank"]:
            continue  # no consolidated accounts: Screener answers 200 with empty boxes, so look at the standalone page
        if not page["recognised"]:
            return None, None, "missing"
        final = (r.url or url).split("?")[0].split("#")[0]
        return page, final if SCREENER_URL_RE.match(final) else url, "ok"
    return None, None, "missing"
