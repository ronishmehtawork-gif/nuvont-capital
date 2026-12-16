"""RHP links for live SME issues, found on Chittorgarh's own IPO pages.

Why this exists. The BSE SME site (bsesme.com) never answers GitHub's servers, so a BSE SME issue that is already open for bidding
keeps only the draft link we first saw there, and its research cannot start. Once the RHP is out, BSE also keeps it on its main site
(bseindia.com), which GitHub's servers can read, and Chittorgarh's IPO page for the issue links to it. This step reads Chittorgarh's
front page (one request) for the IPO pages it lists, opens only the pages of SME companies already on the radar that have no RHP yet,
and keeps a link to an RHP file only when it sits on an exchange or SEBI host the research worker already trusts. Nothing is copied
from Chittorgarh: only the link to the official file is kept, and the entry points back to the page it was found on. A company's own
website is never followed, however it is linked."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .models import normalize_company

HOME = "https://www.chittorgarh.com/"
OFFICIAL_HOSTS = ("bseindia.com", "bsesme.com", "nseindia.com", "nseindia.in", "sebi.gov.in")   # the hosts radar/research_worker.py reads
IPO_PAGE = re.compile(r"^/ipo/([a-z0-9-]+)-ipo/(\d+)/?$")
# the whole link text, not a part of it: "RHP", "Red Herring Prospectus", "Final Prospectus", "Prospectus". A DRHP, an abridged prospectus and an addendum are not it.
RHP_TEXT = re.compile(r"^\W*(?:rhp|red\s+herring\s+prospectus|(?:final\s+)?prospectus)\W*$", re.I)


def name_key(name: str) -> str:
    """'Paptech Corp Limited' and Chittorgarh's 'paptech-corp' meet at 'paptech corp'."""
    return re.sub(r"\s+", " ", re.sub(r"\bcompany\b", "co", normalize_company(re.sub(r"^\s*detailed\s+review\s+", "", name or "", flags=re.I)))).strip()


def ipo_pages(html: str, base: str = HOME) -> dict[str, str]:
    """{name key: IPO page address} for every issue Chittorgarh lists on the page. The key comes from the address, which is plain and stable."""
    out: dict[str, str] = {}
    for a in BeautifulSoup(html or "", "html.parser").find_all("a", href=True):
        p = urlparse(urljoin(base, a["href"].strip()))
        m = IPO_PAGE.match(p.path) if p.scheme == "https" and (p.hostname or "").lower() == "www.chittorgarh.com" else None
        if m:
            out.setdefault(name_key(m.group(1).replace("-", " ")), f"https://www.chittorgarh.com/ipo/{m.group(1)}-ipo/{m.group(2)}/")
    return out


def _official_file(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS) and p.path.lower().endswith((".pdf", ".zip"))


def rhp_documents(html: str, base: str) -> list[dict]:
    """The RHP files an IPO page links to, on a trusted host only, as {"label", "url"} (label "RHP (ZIP)" or "RHP (PDF)")."""
    found, seen = [], set()
    for a in BeautifulSoup(html or "", "html.parser").find_all("a", href=True):
        url = urljoin(base, a["href"].strip())
        if url in seen or not _official_file(url) or not RHP_TEXT.match(a.get_text(" ", strip=True)):
            continue
        seen.add(url)
        found.append({"label": "RHP (ZIP)" if urlparse(url).path.lower().endswith(".zip") else "RHP (PDF)", "url": url})
    return found[:2]


# ------------------------------------------------------------------------------------------------------------- the step in a run ----
DRAFT_EVENTS = {"drhp_filed", "drhp_refiled", "approval", "issue", "addendum"}
RHP_EVENTS = {"rhp_filed"}
FETCHES = 6          # IPO pages opened in one run; the rest wait for the next
RECHECK_HOURS = 3    # a company whose page had no RHP yet is looked at again after this long
HOME_MINUTES = 30    # Chittorgarh's front page is read at most this often


def _age_hours(iso: str, now) -> float:
    from datetime import datetime
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds() / 3600
    except (TypeError, ValueError):
        return 1e9


def attach_rhps(state: dict, fetcher, now, limit: int = FETCHES) -> int:
    """Give every SME company that has an RHP on a trusted host, but none on the radar yet, an RHP entry carrying that link.
    Returns how many were added. Never raises: the radar's main work must not depend on it."""
    seen = state.get("seen") or {}
    stamp = now.isoformat(timespec="seconds")
    has_rhp = {name_key(e.get("company", "")) for e in seen.values() if e.get("event") in RHP_EVENTS and e.get("documents")}
    todo: dict[str, list[tuple[str, dict]]] = {}
    for key, e in seen.items():
        k = name_key(e.get("company", ""))
        if e.get("segment") == "sme" and e.get("event") in DRAFT_EVENTS and k and k not in has_rhp and _age_hours(e.get("ch_checked", ""), now) >= RECHECK_HOURS:
            todo.setdefault(k, []).append((key, e))
    meta = state.setdefault("ch_rhp", {})
    if not todo or _age_hours(meta.get("home_at", ""), now) * 60 < HOME_MINUTES:
        return 0
    meta["home_at"] = stamp
    home = fetcher.get("chittorgarh_home", HOME)
    if not home.ok:
        return 0
    pages, added, opened = ipo_pages(home.text), 0, 0
    for k in sorted((k for k in todo if k in pages), key=lambda k: max(e.get("filed_on") or "" for _, e in todo[k]), reverse=True):
        if opened >= limit:
            break
        opened += 1
        for _, e in todo[k]:
            e["ch_checked"] = stamp
        res = fetcher.get("chittorgarh_ipo", pages[k])
        docs = rhp_documents(res.text, pages[k]) if res.ok else []
        if not docs:
            continue
        base_key, base = max(todo[k], key=lambda t: t[1].get("filed_on") or "")
        rkey = base_key.split("|")[0] + "|rhp_filed"
        entry = seen.get(rkey) or {
            "company": base.get("company", ""), "event": "rhp_filed", "segment": "sme", "exchange": base.get("exchange", ""),
            "filed_on": now.date().isoformat(), "first_seen": stamp, "sources": {}, "official_url": "", "alerted": False, "baseline": True,
            "info": dict(base.get("info") or {}),
        }
        entry.setdefault("sources", {}).setdefault("chittorgarh", pages[k])
        have = {d.get("url") for d in entry.get("documents") or []}
        entry["documents"] = list(entry.get("documents") or []) + [d for d in docs if d["url"] not in have]
        seen[rkey] = entry
        added += 1
    return added
