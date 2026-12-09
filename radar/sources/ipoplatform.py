"""IPO Platform (Chittorgarh's IPO site) 'DRHP filed' lists for SME and mainboard.

Each row names the company, the exchange (BSE SME / NSE Emerge), the filing date, the status and a
link to the draft document hosted by the exchange itself. We read only those facts and build our own
alert text. Revenue and profit figures shown on the page are not copied."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..models import Record, SourceResult

NAME = "ipoplatform"
PAGES = [
    ("sme", "https://www.ipoplatform.com/ipo/drhp-filed-sme-ipos"),
    ("mainboard", "https://www.ipoplatform.com/ipo/drhp-filed-mainboard-ipos"),
]


def _field(item, name: str) -> str:
    for box in item.select("div.company-info"):
        span = box.find("span")
        if span and span.get_text(strip=True).rstrip(":").lower() == name.lower():
            b = box.find("b")
            return b.get_text(" ", strip=True) if b else ""
    return ""


def _clean(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def _details(item) -> dict:
    info = {}
    for p in item.select(".company-name p"):
        icon = p.find("i")
        classes = " ".join(icon.get("class", [])) if icon else ""
        text = _clean(p.get_text(" ", strip=True))
        if "fa-map-marker" in classes and text:
            info["city"] = text
        elif "fa-industry" in classes and text:
            info["sector"] = text
    for box in item.select("div.company-info"):
        if "merchant bankers" in box.get_text(" ", strip=True).lower():
            names = list(dict.fromkeys(_clean(x.get_text(" ", strip=True)) for x in box.find_all("strong")))
            names = [n for n in names if n]
            if names:
                info["bankers"] = ", ".join(names)
    return info


def _iso(text: str) -> str:
    try:
        return datetime.strptime(text.strip(), "%d %b %Y").date().isoformat()
    except ValueError:
        return ""


def _exchange(raw: str, doc_url: str) -> tuple:
    """(exchange label, is_sme). The mainboard page names no exchange, so the file's host tells us."""
    up = raw.strip().upper()
    if up == "BSE SME":
        return "BSE SME", True
    if up in ("NSE EMERGE", "NSE SME"):
        return "NSE Emerge", True
    parts = urlparse(doc_url)
    host, path = parts.netloc.lower(), parts.path.lower()
    if "bsesme" in host:
        return "BSE SME", True        # BSE's SME platform hosts its own draft files
    if "nse" in host and "/emerge/" in path:
        return "NSE Emerge", True
    if "nse" in host:
        return "NSE", False
    if "bse" in host:
        return "BSE", False
    return "", False


_APPOINTED = re.compile(r"appointed as the lead managers?", re.I)
_DETAIL_URL = re.compile(r"^https://www\.ipoplatform\.com/ipo/[a-z0-9\-]+/\d+/?$")


def parse_managers(html: str) -> list:
    """Every lead manager a company page names, in the page's order. The list cards cut long lists to 'A, B +3 more';
    the company page gives each manager as a link inside the sentence 'X, Y and Z were appointed as the lead managers'.
    Only links inside that sentence count, so related-IPO blocks elsewhere on the page are never picked up."""
    soup = BeautifulSoup(html or "", "html.parser")
    marker = soup.find(string=_APPOINTED)
    if marker is None or marker.parent is None:
        return []
    names = []
    for a in marker.parent.find_all("a", href=True):
        if "/merchant-banker/" not in a["href"]:
            continue
        name = _clean(a.get_text(" ", strip=True))
        if name and name not in names:
            names.append(name)
    return names


def fetch_managers(f, url: str) -> list:
    """Full manager list from one company page; empty when the page cannot be read or no longer says it that way."""
    if not _DETAIL_URL.match(url or ""):
        return []
    r = f.get(f"{NAME}_company", url)
    return parse_managers(r.text) if r.ok else []


def parse(html: str, page_segment: str, base: str) -> list:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for item in soup.select("div.item"):
        name_tag = item.select_one(".company-name a[title]")
        filed = _iso(_field(item, "Date of DRHP"))
        if not name_tag or not filed:
            continue  # advert cards and layout pieces have no company or date
        company = name_tag["title"].strip()
        detail = name_tag.get("href", "") or base
        doc_url = ""
        for a in item.find_all("a", href=True):
            if "read drhp" in a.get_text(" ", strip=True).lower() and a["href"].startswith("http"):
                doc_url = a["href"].strip()
                break
        exchange, is_sme = _exchange(_field(item, "Exchange"), doc_url)
        segment = "sme" if is_sme else page_segment
        status_btn = item.select_one("a.btn")
        status = status_btn.get_text(" ", strip=True).lower() if status_btn else ""
        common = dict(
            source=NAME, company=company, segment=segment, exchange=exchange,
            url=detail, filed_on=filed, doc_url=doc_url, info=_details(item),
        )
        out.append(Record(event="drhp_filed", title=f"{company} DRHP", **common))
        if "approved" in status:
            out.append(Record(event="approval", title=f"{company} DRHP approved", **common))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# A second way of reading the same page, for the day the site restyles its cards. It does not rely on any class name: it finds each
# "Read DRHP" link, climbs to the smallest block around it that also holds a "Date of DRHP" and a link to the company's own page, and reads
# the facts from that block's text. The first reader gives richer detail (city, sector) when the markup is as it was; this one keeps the
# feed alive when it is not.
# ---------------------------------------------------------------------------------------------------------------------
_DATE_LABEL = re.compile(r"Date of DRHP\s*:?\s*(\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4})", re.I)
_COMPANY_HREF = re.compile(r"/ipo/[a-z0-9\-]+/\d+/?$", re.I)
_STATUS = re.compile(r"\b(approved|under process|withdrawn|returned)\b", re.I)
_TOTAL = re.compile(r"\bTotal\s*:?\s*(\d{1,5})\b", re.I)
_BANKERS = re.compile(r"Merchant Bankers?\s*(?:\(s\))?\s*:?\s*(.+?)\s*(?:Read DRHP|DRHP\s+(?:Under|Approved|Withdrawn|Returned)|$)", re.I)


def _date(text: str) -> str:
    text = text.replace(".", "").strip()
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def declared_total(html: str) -> int:
    """The number of companies the page says it lists ("Total : 297"), or 0 when it says nothing."""
    m = _TOTAL.search(BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True))
    return int(m.group(1)) if m else 0


def _read_links(node) -> list:
    return [a for a in node.find_all("a", href=True) if "read drhp" in a.get_text(" ", strip=True).lower() and a["href"].startswith("http")]


def _card_around(link):
    node = link
    while node.parent is not None and node.name != "body":
        node = node.parent
        if len(_read_links(node)) != 1:
            return None                       # grew past one company: no block of its own
        text = node.get_text(" ", strip=True)
        if _DATE_LABEL.search(text) and node.find("a", href=_COMPANY_HREF):
            return node
    return None


def _company_name(link) -> str:
    name = _clean(link.get("title") or "")
    if not name:
        for tag in link.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "b"]):
            name = _clean(tag.get_text(" ", strip=True))
            if name:
                break
    if not name:
        name = next((_clean(s) for s in link.stripped_strings), "")
    if not name:
        slug = link["href"].rstrip("/").rsplit("/", 2)[-2]
        name = " ".join(w.capitalize() for w in slug.split("-"))
    return name


def parse_loose(html: str, page_segment: str, base: str) -> list:
    soup = BeautifulSoup(html or "", "html.parser")
    out, seen = [], set()
    for link in _read_links(soup):
        card = _card_around(link)
        if card is None:
            continue
        text = _clean(card.get_text(" ", strip=True))
        filed = _date(_DATE_LABEL.search(text).group(1))
        name_link = card.find("a", href=_COMPANY_HREF)
        company = _company_name(name_link)
        if not filed or not company or (company, filed) in seen:
            continue
        seen.add((company, filed))
        href = name_link["href"].strip()
        detail = href if href.startswith("http") else "https://www.ipoplatform.com" + href
        doc_url = link["href"].strip()
        exchange, is_sme = _exchange("", doc_url)
        info = _details(card)
        if "bankers" not in info:
            b = _BANKERS.search(text)
            names = list(dict.fromkeys(_clean(x) for x in re.split(r",|\s{2,}", b.group(1)))) if b else []
            if names and len(", ".join(names)) < 300:
                info["bankers"] = ", ".join(n for n in names if n)
        status = (_STATUS.search(text.split("Read DRHP", 1)[-1]) or _STATUS.search(text))
        common = dict(source=NAME, company=company, segment="sme" if is_sme else page_segment, exchange=exchange,
                      url=detail or base, filed_on=filed, doc_url=doc_url, info=info)
        out.append(Record(event="drhp_filed", title=f"{company} DRHP", **common))
        if status and status.group(1).lower() == "approved":
            out.append(Record(event="approval", title=f"{company} DRHP approved", **common))
    return out


def skeleton(html: str, limit: int = 240) -> str:
    """The tag and class names (never any text) around the first "Read DRHP" link, for the run log when a page answers and nothing can be
    read from it: what the next fix needs to see, without copying any of the page."""
    soup = BeautifulSoup(html or "", "html.parser")
    links = _read_links(soup)
    if not links:
        return "no Read DRHP link on the page"
    path, node = [], links[0]
    while node is not None and node.name not in (None, "[document]", "body") and len(path) < 6:
        classes = ".".join(c for c in (node.get("class") or [])[:3] if re.fullmatch(r"[A-Za-z0-9_-]{1,30}", c))
        path.append(node.name + ("." + classes if classes else ""))
        node = node.parent
    return (" < ".join(path))[:limit]


def parse_page(html: str, page_segment: str, base: str) -> tuple[list, int, str]:
    """(records, companies the page declares, which reader supplied them). Both readers run; the one that found more companies wins,
    so a restyled page cannot quietly turn a feed of hundreds into a handful."""
    first = parse(html, page_segment, base)
    declared = declared_total(html)
    found = {r.company for r in first if r.event == "drhp_filed"}
    if declared and len(found) >= 0.9 * declared:
        return first, declared, "cards"
    second = parse_loose(html, page_segment, base)
    if len({r.company for r in second if r.event == "drhp_filed"}) > len(found):
        return second, declared, "text"
    return first, declared, "cards"


def fetch(f) -> SourceResult:
    records, notes, answered, unreadable = [], [], 0, 0
    for segment, url in PAGES:
        r = f.get(f"{NAME}_{segment}", url)
        if not r.ok:
            notes.append(f"{segment}: {r.error or 'no response'}")
            continue
        answered += 1
        items, declared, how = parse_page(r.text, segment, url)
        got = len({x.company for x in items if x.event == "drhp_filed"})
        if not items:
            unreadable += 1
            notes.append(f"{segment}: answered, nothing parsed ({skeleton(r.text)})")
        elif declared and got < 0.5 * declared:
            notes.append(f"{segment}: only {got} of the {declared} companies the page lists could be read ({how})")
        elif how == "text":
            notes.append(f"{segment}: {got} read by the layout-free reader (the cards changed shape)")
        records.extend(items)
    if not answered:
        return SourceResult(NAME, False, [], "; ".join(notes))
    # A page that answers with a list we cannot read is a broken feed, not a quiet day: it is reported at once, not after a long empty streak.
    if unreadable == answered:
        return SourceResult(NAME, False, [], "; ".join(notes))
    return SourceResult(NAME, True, records, "; ".join(notes) or f"{len(records)} items")
