"""Generic RSS/Atom adapter. Keeps only items whose headline is about a DRHP or an approval."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from ..classify import classify_event, classify_segment, extract_company
from ..models import Record, SourceResult

ATOM = "{http://www.w3.org/2005/Atom}"
KEEP = {"drhp_filed", "drhp_refiled", "approval"}


def _items(root) -> list:
    items = []
    for item in root.iter("item"):
        items.append((item.findtext("title") or "", (item.findtext("link") or "").strip()))
    for entry in root.iter(ATOM + "entry"):
        link = entry.find(ATOM + "link")
        items.append(
            (entry.findtext(ATOM + "title") or "", link.get("href", "") if link is not None else "")
        )
    return items


def parse_feed(xml_text: str, source: str) -> list:
    return parse_feed_counted(xml_text, source)[0]


def parse_feed_counted(xml_text: str, source: str) -> tuple:
    """(records, how many items the feed held). The count tells a feed that went quiet from a feed that no longer matches."""
    root = ET.fromstring(xml_text.strip())
    items = _items(root)
    out = []
    for title, link in items:
        title = title.strip()
        event = classify_event(title)
        company = extract_company(title)
        if event not in KEEP or not company or not link:
            continue
        segment, exchange = classify_segment(title)
        out.append(
            Record(
                source=source,
                company=company,
                event=event,
                segment=segment,
                exchange=exchange,
                url=link,
                title=title,
            )
        )
    return out, len(items)


def make_fetch(name: str, url: str):
    def fetch(f) -> SourceResult:
        r = f.get(name, url)
        if not r.ok:
            return SourceResult(name, False, [], r.error or "no response")
        try:
            records, total = parse_feed_counted(r.text, name)
        except ET.ParseError:
            return SourceResult(name, False, [], "response was not a valid feed")
        if total == 0:  # a feed with no items at all is a broken or blocked feed, not a quiet week
            return SourceResult(name, False, [], "the feed held no items")
        return SourceResult(name, True, records, f"{len(records)} of {total} feed items are about a DRHP or an approval")

    return fetch
