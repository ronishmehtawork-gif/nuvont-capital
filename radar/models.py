from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

OFFICIAL_SOURCES = {"bse_sme", "sebi", "nse_emerge"}

SOURCE_LABELS = {
    "bse_sme": "BSE SME",
    "sebi": "SEBI",
    "nse_emerge": "NSE",
    "chittorgarh": "Chittorgarh",
    "rss_ipocentral": "IPOCentral",
    "ipoplatform": "IPO Platform",
}

EVENT_LABELS = {
    "drhp_filed": "New DRHP detected",
    "drhp_refiled": "DRHP refiled",
    "approval": "Approval update",
    "issue": "Issue update",
    "addendum": "DRHP addendum",
}

# Events pushed to the channel. Anything else is only recorded and shown on the site.
ALERT_EVENTS = {"drhp_filed", "drhp_refiled", "approval", "issue", "addendum"}

SEGMENT_RANK = {"unknown": 0, "mainboard": 1, "sme": 2}


def label(source: str) -> str:
    return SOURCE_LABELS.get(source, source)


def normalize_company(name: str) -> str:
    """Make 'Example Industries Ltd.' and 'EXAMPLE INDUSTRIES LIMITED' compare equal."""
    n = name.lower().replace("&", " and ")
    n = re.sub(r"[^\w\s]", " ", n)
    n = re.sub(r"\b(private|pvt|limited|ltd)\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def company_ids(group_keys) -> dict[str, str]:
    """A stable, URL-safe id for each company, for the JSON feeds and the push alerts (so the app can open the same company
    either way). The company group key is what state.json is keyed by ('example industries'); its id is that text with
    every run of other characters turned into a hyphen. If two different keys would give the same id, every one of them
    gets a short hash of its own key added, so an id never points at two companies. A key with no usable characters is
    named by its hash."""
    keys = sorted({k for k in group_keys if isinstance(k, str)})
    base = {k: re.sub(r"[^a-z0-9]+", "-", k.lower()).strip("-") for k in keys}
    tag = {k: hashlib.sha1(k.encode("utf-8")).hexdigest()[:8] for k in keys}
    count: dict[str, int] = {}
    for slug in base.values():
        count[slug] = count.get(slug, 0) + 1
    return {k: (f"{base[k]}-{tag[k][:6]}" if base[k] and count[base[k]] > 1 else base[k] or f"c-{tag[k]}") for k in keys}


@dataclass
class Record:
    source: str
    company: str
    event: str  # drhp_filed | drhp_refiled | approval | issue
    segment: str  # sme | mainboard | unknown
    exchange: str  # "BSE SME" | "NSE Emerge" | "SEBI" | ""
    url: str
    title: str = ""
    filed_on: str = ""  # ISO date when the source shows one
    doc_url: str = ""  # direct link to the draft document file, when the source gives one
    info: dict = field(default_factory=dict)  # optional: city, sector, bankers (display only)

    @property
    def official(self) -> bool:
        return self.source in OFFICIAL_SOURCES

    @property
    def key(self) -> str:
        return f"{normalize_company(self.company)}|{self.event}"


@dataclass
class SourceResult:
    name: str
    ok: bool
    records: list
    note: str = ""
