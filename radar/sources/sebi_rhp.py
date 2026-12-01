"""SEBI 'Red Herring Documents filed with ROC' listing: the RHP filed just before an issue opens.

SEBI keeps this on its own list, apart from 'Draft Offer Documents filed with SEBI' (see sebi.py), so a company's
RHP never shows up in the draft-offer feed. Same two steps as there: open the Public Issues index, follow the link
by name, read the entries (each links to /filings/public-issues/<month-year>/<slug>_<id>.html)."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..classify import extract_company, parse_date
from ..models import Record, SourceResult

NAME = "sebi_rhp"
INDEX_URL = "https://www.sebi.gov.in/filings/public-issues.html"
_LINK_TEXT = "red herring documents filed with roc"
# "XYZ Limited - RHP", "XYZ Ltd. - Addendum to RHP and Price Band". A "DRHP" or a "Draft Red Herring Prospectus" is
# a draft, not an RHP, so neither counts here.
_RHP = re.compile(r"\brhp\b|(?<!draft )red herring prospectus", re.I)
_ADDENDUM = re.compile(r"(?<![A-Za-z])(?:addendum|corrigendum)(?![A-Za-z])", re.I)


def find_listing_url(index_html: str, base: str = INDEX_URL) -> str | None:
    soup = BeautifulSoup(index_html, "html.parser")
    for a in soup.find_all("a", href=True):
        if _LINK_TEXT in a.get_text(" ", strip=True).lower():
            return urljoin(base, a["href"])
    return None


def parse_listing(html: str, base: str = INDEX_URL) -> list:
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/filings/public-issues/" not in href or href.rstrip("/").endswith("public-issues.html"):
            continue
        title = a.get_text(" ", strip=True)
        if len(title) < 4 or not _RHP.search(title):
            continue  # menu entries, notices and anything that is not an RHP
        url = urljoin(base, href)
        if url in seen:
            continue
        seen.add(url)
        company = extract_company(title) or re.split(r"\s+[-–—]\s*", title)[0].strip()
        row = a.find_parent(["tr", "li"])
        out.append(
            Record(
                source=NAME,
                company=company,
                event="rhp_addendum" if _ADDENDUM.search(title) else "rhp_filed",
                segment="sme" if re.search(r"\bsme\b", title, re.I) else "mainboard",
                exchange="SEBI",
                url=url,
                title=title,
                filed_on=parse_date(row.get_text(" ", strip=True)) if row else "",
            )
        )
    return out


def fetch(f) -> SourceResult:
    idx = f.get(NAME + "_index", INDEX_URL)
    if not idx.ok:
        return SourceResult(NAME, False, [], idx.error or "no response")
    listing = find_listing_url(idx.text)
    if not listing:
        return SourceResult(NAME, False, [], "listing link not found on index page")
    r = f.get(NAME, listing)
    if not r.ok:
        return SourceResult(NAME, False, [], r.error or "no response")
    records = parse_listing(r.text, listing)
    return SourceResult(NAME, True, records, f"{len(records)} entries parsed")
