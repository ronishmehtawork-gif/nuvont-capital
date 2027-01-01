"""Each source is a (name, callable) pair. The callable takes a Fetcher and returns a SourceResult."""
from __future__ import annotations

import os

from . import bse_sme, chittorgarh, ipoplatform, nse_emerge, rss, sebi, sebi_rhp

# No news feed is read by default: IPOCentral, the only one, answered HTTP 403 to GitHub's servers on every run from 26 Nov 2026 to 2 Jan 2027, so it
# was taken out. Set RADAR_FEEDS (name=url, comma separated) to add one.
DEFAULT_FEEDS: dict = {}


def feeds_from_env() -> dict:
    raw = os.getenv("RADAR_FEEDS", "").strip()
    if not raw:
        return dict(DEFAULT_FEEDS)
    feeds = {}
    for part in raw.split(","):
        if "=" in part:
            name, url = part.split("=", 1)
            feeds[name.strip()] = url.strip()
    return feeds


def all_sources() -> list:
    sources = [
        (sebi.NAME, sebi.fetch),
        (sebi_rhp.NAME, sebi_rhp.fetch),
        (chittorgarh.NAME, chittorgarh.fetch),
        (ipoplatform.NAME, ipoplatform.fetch),
    ]
    if os.getenv("RADAR_ENABLE_BSE_SME") == "1":
        # BSE SME's own site never answers from GitHub's servers; this is for a machine with an Indian IP.
        sources.insert(0, (bse_sme.NAME, bse_sme.fetch))
    if os.getenv("RADAR_ENABLE_NSE") == "1":
        # Experimental: the NSE page is script-driven and blocks most cloud servers, so it is off by default.
        sources.append((nse_emerge.NAME, nse_emerge.fetch))
    for name, url in feeds_from_env().items():
        sources.append((name, rss.make_fetch(name, url)))
    return sources
