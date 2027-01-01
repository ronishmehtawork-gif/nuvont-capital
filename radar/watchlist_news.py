"""Outlet news for the Team Watchlist: Google News per company, plus four market feeds matched to watched stocks.

What was tested from GitHub's servers: Google News search feeds and the Mint, Economic Times, Business Standard and
BusinessLine feeds are alive; Moneycontrol's feeds are years stale and Financial Express refuses us, so neither is used.

Feeds are outside text. The XML parser refuses DTDs and entities, answers are size-capped, and every field is reduced
to plain text before it is kept. Only http(s) links are stored, and the page shows them as links, never as markup.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

from . import watchlist_assets as assets
from .watchlist_filings import clean_text
from .watchlist_net import Net

GOOGLE = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
# Business Standard was taken out on 2 Jan 2027: its feed answered HTTP 403 to GitHub's servers on every run.
OUTLETS = (
    ("Mint", "https://www.livemint.com/rss/markets"),
    ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
    ("BusinessLine", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
)
GOOGLE_GAP = 1.5
OUTLET_GAP = 1.0
MAX_FEED_BYTES = 2_000_000
NEWS_DAYS = 7
GOOGLE_DAYS = 3                 # how far back a routine Google News search for one company reaches
URL_OK = re.compile(r"""^https?://[^\s<>"'\\]{4,990}$""")
SUFFIX = re.compile(r"\b(limited|ltd\.?|private|pvt\.?|corporation|corp\.?|company|co\.?|incorporated|inc\.?)\s*$", re.I)
GENERIC = {"india", "indian", "global", "industries", "enterprises", "infra", "power", "energy", "bank", "finance", "capital",
           "technologies", "services", "holdings", "investments", "international", "national", "general", "united", "new"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def is_feed(raw: str | bytes) -> bool:
    """True when the answer is an RSS or Atom document, even one that holds no items at all. A consent page, a block page or
    any other HTML sent back with HTTP 200 is not a feed: it says nothing about a company's headlines, so it must not be
    taken for "looked, found none"."""
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if not data or len(data) > MAX_FEED_BYTES:
        return False
    head = data[:65536].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        return False
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return False
    return _local(root.tag).lower() in ("rss", "feed", "rdf")


def parse_feed(raw: str | bytes, now: datetime, max_age_days: int = NEWS_DAYS) -> list[dict]:
    """Items from an RSS or Atom feed: {title, url, snippet, outlet, published}. Anything unusable is skipped."""
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    if not data or len(data) > MAX_FEED_BYTES:
        return []
    head = data[:65536].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    items = root.findall(".//item") or [e for e in root.iter() if _local(e.tag) == "entry"]
    oldest, newest_ok = now - timedelta(days=max_age_days), now + timedelta(days=1)
    out: list[dict] = []
    for it in items:
        f: dict[str, str] = {}
        for c in it:
            k = _local(c.tag)
            if k == "link" and c.get("href"):
                f.setdefault("link", c.get("href"))
            elif k not in f:
                text = "".join(c.itertext())  # a stray tag inside a field still yields its words
                if text.strip():
                    f[k] = text
        when = _when(f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date"))
        url = (f.get("link") or "").strip()
        title = clean_text(f.get("title"), 300)
        if not title or when is None or not (oldest <= when <= newest_ok) or not URL_OK.match(url):
            continue
        outlet = clean_text(f.get("source"), 80) or None
        out.append({"title": title, "url": url, "snippet": clean_text(f.get("description") or f.get("summary"), 300) or None,
                    "outlet": outlet, "published": when})
    return out


def short_name(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").replace("&amp;", "&")).strip(" .,-")
    prev = None
    while prev != n:
        prev, n = n, SUFFIX.sub("", n).strip(" .,-")
    return n


def matcher(ticker: str, name: str):
    """A function(text) -> bool: does this headline mention the company? Names, not guesses: a single generic word, or
    anything short, never matches by name alone."""
    sn = short_name(name)
    words = sn.split()
    by_name = None
    if sn and sn.lower() not in GENERIC and (len(words) >= 2 or len(sn) >= 5):
        by_name = re.compile(r"(?<![A-Za-z0-9])" + re.escape(sn).replace(r"\ ", r"\s+") + r"(?![A-Za-z0-9])", re.I)
    by_symbol = re.compile(r"(?<![A-Za-z0-9&])" + re.escape(ticker) + r"(?![A-Za-z0-9&])") if len(ticker) >= 4 and not ticker.isdigit() else None

    def hit(text: str) -> bool:
        return bool((by_name and by_name.search(text)) or (by_symbol and by_symbol.search(text)))
    return hit


def norm_title(title: str, outlet: str | None) -> str:
    t = title
    if outlet:
        t = re.sub(r"\s[-–|]\s*" + re.escape(outlet) + r"\s*$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t.lower())).strip()[:120]


def news_hash(ticker: str, title: str, outlet: str | None) -> str:
    return hashlib.sha256(f"news|{ticker}|{norm_title(title, outlet)}".encode("utf-8")).hexdigest()


def to_rows(ticker: str, items: list[dict], hit=None) -> list[dict]:
    rows = []
    for it in items:
        if hit is not None and not hit(f"{it['title']} {it.get('snippet') or ''}"):
            continue
        snip = it.get("snippet")
        if snip and norm_title(snip, None).startswith(norm_title(it["title"], it.get("outlet"))[:40]):
            snip = None  # Google repeats the headline in its description
        rows.append({"ticker": ticker, "source_hash": news_hash(ticker, it["title"], it.get("outlet")), "outlet": it.get("outlet"),
                     "title": it["title"], "snippet": snip, "url": it["url"],
                     "published_at": it["published"].astimezone(timezone.utc).isoformat(timespec="seconds")})
    return rows


def google_query(ticker: str, name: str, days: int = GOOGLE_DAYS) -> str:
    sn = short_name(name) or ticker
    return quote_plus(f'"{sn}" (shares OR stock OR results OR NSE) when:{int(days)}d')


@dataclass
class Search:
    """What one Google News search for one company brought back.

    state "ok": a readable feed answered (it may hold no headlines, or none that name the company), so the company was looked up.
    state "unreadable": Google answered with HTTP success but the body is not a feed (a consent or block page, say).
    state "failed": no usable HTTP answer (refused, timed out, empty).
    Only "ok" counts as a check. `seen` is how many headlines the feed held; `rows` are those that name the company."""
    state: str
    rows: list[dict]
    seen: int = 0


def search_google(net: Net, ticker: str, name: str, now: datetime, days: int = GOOGLE_DAYS) -> Search:
    """Headlines for one company from the last `days` days (the first search for a stock goes back over the whole review period).
    An index or a commodity is searched by its macro or commodity phrase and its headlines kept when they talk about it."""
    bench = ticker in assets.BY_TICKER
    query = assets.news_query(ticker, days) if bench else google_query(ticker, name, days)
    r = net.get(GOOGLE.format(q=query), gap=GOOGLE_GAP, headers={"Accept": "application/rss+xml, application/xml, text/xml"})
    if not r.ok:
        return Search("failed", [])
    if not is_feed(r.text):
        return Search("unreadable", [])
    items = parse_feed(r.text, now, max(NEWS_DAYS, int(days)))
    return Search("ok", to_rows(ticker, items, assets.headline_hit(ticker) if bench else matcher(ticker, name)), len(items))


def fetch_google(net: Net, ticker: str, name: str, now: datetime, days: int = GOOGLE_DAYS) -> tuple[list[dict], bool]:
    """(headlines that name the company, whether the company was really looked up). A reply that is not a readable feed is a
    failed look-up, never an empty result; a readable feed with no headlines is a real, empty result."""
    found = search_google(net, ticker, name, now, days)
    return found.rows, found.state == "ok"


def fetch_outlets(net: Net, now: datetime) -> tuple[list[tuple[str, list[dict]]], int]:
    """[(outlet name, items)] for each feed that answered, and how many answered."""
    got, answered = [], 0
    for outlet, url in OUTLETS:
        r = net.get(url, gap=OUTLET_GAP, headers={"Accept": "application/rss+xml, application/xml, text/xml"})
        if not r.ok:
            continue
        answered += 1
        items = parse_feed(r.text, now)
        for it in items:
            it["outlet"] = it.get("outlet") or outlet
        got.append((outlet, items))
    return got, answered


def match_outlets(feeds: list[tuple[str, list[dict]]], stocks: list[dict]) -> list[dict]:
    """News rows for every watched stock an outlet headline names (and every watched index or commodity it talks about)."""
    hits = [(s["ticker"], assets.headline_hit(s["ticker"]) if s["ticker"] in assets.BY_TICKER else matcher(s["ticker"], s.get("name") or ""))
            for s in stocks]
    rows: list[dict] = []
    for _outlet, items in feeds:
        for it in items:
            text = f"{it['title']} {it.get('snippet') or ''}"
            for ticker, hit in hits:
                if hit(text):
                    rows.extend(to_rows(ticker, [it]))
    return rows
