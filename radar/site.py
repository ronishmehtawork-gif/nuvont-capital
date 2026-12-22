"""Build the Nuvont Capital dashboard (Filings, IPO Desk, Sector Outlook) into docs/index.html.

The page is one static file and a small script draws the filters, charts and tables in the browser. Where the data lives depends on
the mode (gate_mode):

  gated   Supabase is configured (SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY). The page carries NO market, IPO or filings data: only the
          project address and the publishable key. The data is published by the workers to public.dashboard_snapshots (radar/snapshots.py)
          and the page reads it after a team member signs in, so a visitor who is not signed in gets the opening screen and nothing else.
  locked  The gate is required (RADAR_REQUIRE_GATE=1, which the workflows set) but Supabase is not configured or the settings are wrong.
          The page is built with no data and no way in, rather than falling back to an open page.
  open    Nothing is configured and the gate is not required (a developer's machine, the tests): the data travels inside the page as
          JSON, as before, and docs/bankers_history.json is published for the tear-sheet.

In the two protected modes the public history file is removed and nothing about a company is written into docs/."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import bankers as bk
from . import bankers_history
from . import watchlist_site
from .models import label, normalize_company

TEMPLATE = Path(__file__).with_name("dashboard.html")
STATUS_ORDER = ["filed", "refiled", "approved", "addendum", "rhp", "issue"]
STATUS_OF = {
    "drhp_filed": "filed", "drhp_refiled": "refiled", "approval": "approved", "addendum": "addendum", "issue": "issue",
    "rhp_filed": "rhp", "rhp_addendum": "rhp",
}


# IPO Platform names a company's sector in its own words ("Engineering - EPC"). The Sector Outlook tiles use NSE's industry
# names, so a DRHP is counted on a tile only when its sector maps to one of them here. The match is by the full sector text
# first, then by the part before " - ". It is an approximate, hand-kept table: a sector with no clear NSE industry is left out
# (the page says how many DRHPs went unmatched) rather than forced into the nearest tile.
INDUSTRY_OF = {
    "engineering": "Capital Goods", "engineering - epc": "Construction", "electric equipments": "Capital Goods",
    "cables and wires": "Capital Goods", "defence": "Capital Goods", "aerospace": "Capital Goods", "drone": "Capital Goods",
    "infrastructure": "Construction",
    "steel": "Metals & Mining", "metal": "Metals & Mining", "aluminium": "Metals & Mining", "minerals": "Metals & Mining",
    "pharmaceutical": "Healthcare", "healthcare": "Healthcare",
    "solar": "Power", "power and energy": "Power",
    "textiles": "Textiles", "clothing and apparels": "Textiles",
    "logistics": "Services", "human resources and manpower": "Services", "outsourcing": "Services", "consultancy": "Services",
    "banking and finance": "Financial Services", "financial services": "Financial Services",
    "jewellery": "Consumer Durables", "home appliances": "Consumer Durables", "furniture": "Consumer Durables",
    "home decor": "Consumer Durables",
    "chemical": "Chemicals",
    "advertising and media": "Media & Entertainment", "film and animation": "Media & Entertainment",
    "real estate": "Realty",
    "retail": "Consumer Services", "e-commerce": "Consumer Services", "quick commerce": "Consumer Services",
    "hotels and resorts": "Consumer Services", "hospitality": "Consumer Services", "horeca": "Consumer Services",
    "travel and tourism": "Consumer Services", "education": "Consumer Services", "sports and gaming": "Consumer Services",
    "information technology": "Information Technology",
    "oil and gas": "Oil, Gas & Fuels",
    "fmcg": "FMCG", "consumer goods": "FMCG", "liquor and distilleries": "FMCG", "agro - food products": "FMCG",
    "automobile": "Automobiles & Components",
    "cement": "Construction Materials", "ceramic and stone": "Construction Materials", "glass": "Construction Materials",
    # added from the DRHPs that were left off the tiles: the nearest NSE industry where one is clear, nothing where it is not
    "agro": "FMCG", "packaging & disposables": "Capital Goods", "plastic and polymer": "Capital Goods", "rubber": "Automobiles & Components",
    "corporate solutions": "Services", "data centre": "Information Technology", "aviation": "Services",
    "recycling - metal": "Metals & Mining", "recycling": "Services", "esg": "Services",
}


def industry_of(sector: str) -> str:
    """The NSE industry a DRHP's sector text maps to, or "" when there is no clear match."""
    text = re.sub(r"\s+", " ", (sector or "").strip().lower())
    if text in INDUSTRY_OF:
        return INDUSTRY_OF[text]
    return INDUSTRY_OF.get(re.split(r"\s+-\s+", text)[0], "")


def symbol_index(symbols: dict | None) -> dict[str, tuple[str, str]]:
    """{normalised company name: (NSE symbol, listing date)} from the NSE symbol file. A name that two listed companies
    share is left out, so a ticker is only ever attached to a company when the match is unambiguous."""
    found: dict[str, tuple[str, str] | None] = {}
    for seg in ((symbols or {}).get("seg") or {}).values():
        for row in (seg or {}).get("rows") or []:
            if not isinstance(row, dict) or not row.get("s") or not row.get("n"):
                continue
            key = _norm(row["n"])
            if not key:
                continue
            found[key] = None if key in found else (str(row["s"]), str(row.get("ls") or ""))
    return {k: v for k, v in found.items() if v}


def load_symbols(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _safe_url(url: str) -> str:
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else ""


_SMALL_WORDS = {"and", "of", "the", "for", "in", "on", "to", "by", "at", "a", "an"}
_ABBREV = {"ltd": "Ltd", "pvt": "Pvt", "co": "Co", "inc": "Inc", "llp": "LLP", "limited": "Limited", "private": "Private", "public": "Public", "india": "India"}
_PLAIN_SHORT = {"new", "oil", "gas", "sun", "bay", "art", "eco", "pro", "one", "top", "big", "red", "sky", "sea", "star", "all", "own", "raj", "sri", "shri", "ram", "ace", "bio", "gem",
                "sai", "jai", "nav", "net", "tea", "pet", "fab", "tex", "gold", "jay", "ganesh"}


def tidy_name(name: str) -> str:
    """A company name that a source wrote in capitals becomes 'Commtel Networks Limited'. A name already in mixed case is never touched.
    Initialisms stay as they are ('S.R.G.'), and so do short unknown words ('TMC'), which are far more often initials than words."""
    if not isinstance(name, str) or not name.strip():
        return name
    letters = [ch for ch in name if ch.isalpha()]
    if not letters or any(ch.islower() for ch in letters):
        return name
    out = []
    for i, token in enumerate(name.split()):
        core = re.sub(r"[^A-Za-z]", "", token)
        low = core.lower()
        if "." in token.strip(".") and len(core) <= 6 or (re.fullmatch(r"(?:[A-Z]\.)+[A-Z]?\.?", token)):
            out.append(token)                                  # S.R.G., B.S.
        elif i and low in _SMALL_WORDS:
            out.append(token.lower())
        elif low in _ABBREV:
            out.append(re.sub(re.escape(core), _ABBREV[low], token, flags=re.I))
        elif len(core) <= 3 and low not in _PLAIN_SHORT:
            out.append(token)                                  # TMC, SJS, RAS stay as initials
        else:
            out.append(re.sub(r"[A-Za-z]+", lambda m: m.group(0).capitalize(), token))
    return " ".join(out)


_NOISE = re.compile(r"^\s*detailed\s+review\s+", re.I)   # the exchange's own page title sometimes leads a company name; it is not part of the name


def strip_noise(name: str) -> str:
    """'Detailed Review Vinir Engineering Limited' is the same company as 'Vinir Engineering Limited'. Page-build only: the saved
    filings keep the names they were stored under."""
    return _NOISE.sub("", name or "").strip()


def _best_name(names: list[str]) -> str:
    names = [strip_noise(n) or n for n in names]
    best = max(names, key=lambda n: (not n.isupper(), n.lower().endswith("limited"), len(n)))
    return tidy_name(best)


def group_key(name: str) -> str:
    """What makes two spellings one company on the page: the radar's own key, with 'Company' and 'Co.' counted as the same word, so
    'Alpha Power Distribution Co.Ltd.' and 'Alpha Power Distribution Company Limited' are one row, not two. Used only to build the
    page; the saved filings keep the keys they were stored under."""
    return re.sub(r"\bcompany\b", "co", normalize_company(strip_noise(name) or name)).strip()


_OFFICIAL_HOSTS = ("sebi.gov.in", "nseindia.com", "bseindia.com", "bsesme.com")


def _host(url: str) -> str:
    m = re.match(r"https?://([^/:?#]+)", url or "", re.I)
    return (m.group(1) if m else "").lower()


def _official(url: str) -> bool:
    h = _host(url)
    return any(h == o or h.endswith("." + o) for o in _OFFICIAL_HOSTS)


def _venue_from_links(urls: list[str]) -> str:
    """The exchange a filing sits on, read from where its own official document is kept, when no source named one. Empty when it
    cannot be told: a SEBI link says where it was filed, not where the shares will list."""
    for url in urls:
        h, low = _host(url), (url or "").lower()
        if h.endswith("bsesme.com"):
            return "BSE SME"
        if h.endswith("nseindia.com"):
            return "NSE Emerge" if "/emerge/" in low else "NSE"
        if h.endswith("bseindia.com"):
            return "BSE"
    return ""


def _doc_title(doc_label: str, url: str) -> str:
    low = f"{doc_label} {url}".lower()
    if re.search(r"\brhp\b", doc_label, re.I) and "abridged" not in low:  # "RHP (PDF)", not "DRHP"
        return "RHP addendum (PDF)" if "addend" in low else "RHP (PDF)"
    if "abridged" in low:
        return "Abridged prospectus (PDF)"
    if "addend" in low:
        return "Addendum (PDF)"
    if ".zip" in low or "zip" in low:
        return "DRHP (ZIP)"
    if ".pdf" in low or "pdf" in low:
        return "DRHP (PDF)"
    return "Document"


def _page_link(entries: list[dict], docs: list | None = None) -> tuple[str, str]:
    """The company's page, official first: the SEBI or exchange page a source found, then an official document the radar holds, and only
    then a news or aggregator page, which is named as unofficial so nobody takes it for the filing itself."""
    for e in entries:
        if _safe_url(e.get("official_url", "")):
            url = e["official_url"]
            return ("SEBI page" if "sebi.gov.in" in url else "Exchange page"), url
    for _, url in docs or []:
        if _official(url):
            return ("SEBI document" if "sebi.gov.in" in url else "Exchange document"), url
    for e in entries:
        for src, url in (e.get("sources") or {}).items():
            if _safe_url(url):
                return (label(src) + " (unofficial)" if not _official(url) else label(src)), url
    return "", ""


def _bankers(text: str) -> list[str]:
    """IPO Platform lists the first two managers and then '+N more'; keep the names, drop the tail."""
    text = re.sub(r"\s*\+\s*\d+\s*more\s*$", "", text or "").strip()
    return bk.canon_list(text.split(","))


def _managers(entries: list[dict]) -> tuple[list[str], int]:
    """The fullest lead-manager list any source gave for a company, and how many firms are still hidden behind '+N more'.
    A complete list beats a cut-down one; among equals, more names win. (Taking the first non-empty value let a cut-down
    list from one source hide the full list from another.)"""
    best, hidden, best_key = [], 0, (False, -1)
    for e in entries:
        text = (e.get("info") or {}).get("bankers") or ""
        names = _bankers(text)
        m = re.search(r"\+\s*(\d+)\s*more\s*$", text, re.I)
        extra = int(m.group(1)) if m else 0
        key = (extra == 0, len(names))
        if names and key > best_key:
            best, hidden, best_key = names, extra, key
    return best, hidden


def _segment(entries: list[dict]) -> str:
    segs = {e.get("segment") for e in entries}
    if "mainboard" in segs:
        return "M"
    if "sme" in segs:
        return "S"
    return "U"


def build_companies(state: dict, symbols: dict | None = None) -> list[dict]:
    """One row per company: its filings, approval status, documents and listing details, merged across sources.
    With the NSE symbol file, a company that has since listed carries its ticker (`t`)."""
    tickers = symbol_index(symbols)
    groups: dict[str, list[dict]] = {}
    for key, entry in state.get("seen", {}).items():
        groups.setdefault(group_key(entry.get("company") or key.split("|")[0]), []).append(entry)

    rows = []
    for entries in groups.values():
        statuses = {STATUS_OF[e["event"]] for e in entries if e.get("event") in STATUS_OF}
        info: dict = {}
        for e in entries:
            for k, v in (e.get("info") or {}).items():
                if v and not info.get(k):
                    info[k] = v
        exchanges = [e.get("exchange") for e in entries if e.get("exchange")]
        # "SEBI" is where a filing was found, not where the shares will list, so it never counts as an exchange.
        exchange = next((x for x in exchanges if x != "SEBI"), "")
        docs, seen_urls = [], set()
        for e in entries:
            for d in e.get("documents") or []:
                url = _safe_url(d.get("url", ""))
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    docs.append([_doc_title(d.get("label", ""), url), url])
        # the RHP and its addendum lead (a company at that stage is about to list), then the draft, its addendum, the abridged file
        docs.sort(key=lambda d: (("RHP (PDF)", "RHP addendum (PDF)").index(d[0]) if d[0] in ("RHP (PDF)", "RHP addendum (PDF)") else 2,
                                 d[0].startswith("Abridged"), d[0].startswith("Addendum")))
        if not exchange:
            exchange = _venue_from_links([d[1] for d in docs] + [u for e in entries for u in (e.get("sources") or {}).values()])
        page_label, page_url = _page_link(entries, docs)
        dates = [e["filed_on"] for e in entries if e.get("filed_on")]
        seen_on = [(e.get("first_seen") or "")[:10] for e in entries if e.get("first_seen")]
        fresh = [(e.get("first_seen") or "")[:10] for e in entries
                 if not e.get("backfill") and (not e.get("baseline") or e.get("alerted"))]
        seg = _segment(entries)
        managers, hidden = _managers(entries)
        name = _best_name([e.get("company", "") for e in entries if e.get("company")] or ["Unknown"])
        row = {
            "n": name,
            "g": seg,
            "x": exchange,
            "d": max(dates) if dates else (max(seen_on) if seen_on else ""),
            "st": [s for s in STATUS_ORDER if s in statuses],
            "sec": info.get("sector", ""),
            "c": info.get("city", ""),
            "b": managers,
            "bm": hidden,
            "docs": docs[:4],
            "p": [page_label, page_url] if page_url else [],
            "new": max(fresh) if fresh else "",
        }
        industry = industry_of(info.get("sector", ""))
        if industry:
            row["ind"] = industry
        # a ticker only when the exact company name is on the NSE list and it listed after its first filing; an older company
        # that merely shares a name with the filer is not it
        hit = tickers.get(_norm(name))
        earliest = min(dates + seen_on) if (dates or seen_on) else ""
        if hit and hit[1] and earliest and hit[1] >= earliest:
            row["t"] = hit[0]
        rows.append(row)
    rows.sort(key=lambda r: (r["d"], r["n"]), reverse=True)
    return rows


def quality_report(companies: list[dict]) -> dict:
    """Counts of what is still wrong on the Filings list, written to the public diagnostics file after every build so a slip is seen the
    day it appears: spellings of one company that did not merge, names left in capitals, rows with no exchange, rows with no official link."""
    seen: dict[str, int] = {}
    for c in companies:
        k = group_key(c.get("n", ""))
        seen[k] = seen.get(k, 0) + 1
    official = lambda c: any(_official(d[1]) for d in c.get("docs") or []) or bool(c.get("p") and _official(c["p"][1]))  # noqa: E731
    return {"companies": len(companies),
            "duplicate_names": sum(1 for n in seen.values() if n > 1),
            "all_caps_names": sum(1 for c in companies if c.get("n", "").isupper()),
            "no_venue": sum(1 for c in companies if not c.get("x")),
            "no_official_link": sum(1 for c in companies if not official(c))}


def sector_match_report(companies: list[dict], today: str) -> dict:
    """How many draft prospectuses still in play sit on an NSE industry tile, and which sector words keep some off, so a new sector name
    is seen in the diagnostics the day it first appears and can be added to INDUSTRY_OF. Same rule as the page's tiles."""
    stages = {"filed", "refiled", "approved", "addendum"}
    try:
        cutoff = (date.fromisoformat(today) - timedelta(days=365)).isoformat()
    except ValueError:
        cutoff = ""
    live = [c for c in companies if stages & set(c.get("st") or []) and not ({"rhp", "issue"} & set(c.get("st") or [])) and not c.get("t")
            and c.get("d") and c["d"] >= cutoff]
    left: dict[str, int] = {}
    for c in live:
        if not c.get("ind"):
            k = c.get("sec") or "no sector stated"
            left[k] = left.get(k, 0) + 1
    top = sorted(left.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    return {"active_drhps": len(live), "on_a_tile": len(live) - sum(left.values()), "unmatched": sum(left.values()), "top_unmatched": dict(top)}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"\b(limited|ltd|pvt|private)\b", "", (name or "").lower()))


def _subscription(value: object) -> dict | None:
    """QIB, NII, Retail and the overall total subscription in times (`q`, `n`, `r`, `t`), exactly as a source gave them, with the day
    the reading is from (`asof`). Anything that is not a plain finite number between 0 and 100,000 is dropped; if no figure is left
    there is no reading at all (never an estimate, never a zero standing in for a missing number)."""
    if not isinstance(value, dict):
        return None
    out = {}
    for key in ("q", "n", "r", "t"):
        v = value.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v <= 100000:
            out[key] = round(float(v), 2)
    if out and _real_date(value.get("asof")):
        out["asof"] = value["asof"]
    return out or None


IPO_DATE_KEYS = ("o", "c", "al", "rf", "dc", "ls", "up", "dchecked")


def _real_date(value: object) -> bool:
    """A calendar date written YYYY-MM-DD that exists. Anything else is left off the page rather than crash a card."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def enrich_ipos(items: list[dict], companies: list[dict]) -> list[dict]:
    """Fill a missing sector or lead manager from the same company's filings, and link its draft or final prospectus."""
    by_name = {_norm(c["n"]): c for c in companies if c.get("n")}
    out = []
    for item in items:
        item = dict(item)
        company = by_name.get(_norm(item.get("n", "")))
        if company:
            if not item.get("sc") and company.get("sec"):
                item["sc"] = company["sec"]
            if not item.get("bk") and company.get("b"):
                item["bk"] = list(company["b"])
                if company.get("bm"):
                    item["bkm"] = company["bm"]   # the filing source named more firms than it spells out: the page says "+N more"
            if company.get("docs"):
                item["dl"] = company["docs"][0]
        item["bk"] = bk.canon_list(item.get("bk"))
        for key in IPO_DATE_KEYS:
            if key in item and not _real_date(item[key]):
                del item[key]
        sub = _subscription(item.pop("sub", None))
        if sub:
            item["sub"] = sub
        out.append(item)
    return out


def _health(state: dict, today: str | None = None) -> list[dict]:
    """One entry per source that has ever answered: its name, whether it is answering now, the last day it did, and how many days it has been
    silent. The page puts a banner on Filings when a source has been silent for two days or more."""
    out = []
    for name, h in sorted((state.get("health") or {}).items()):
        if h.get("last_ok"):  # a source that has never answered is switched off, not broken
            ok = not h.get("failures")
            item = {"name": label(name), "ok": ok, "last_ok": h["last_ok"], "days": 0}
            if not ok and today:
                try:
                    item["days"] = max(0, (date.fromisoformat(today) - date.fromisoformat(h["last_ok"])).days)
                except ValueError:
                    pass
            out.append(item)
    return out


def _safe_json(obj: object) -> str:
    # '</' and the two JS line separators can end a <script> block early; escape them so a company name
    # like 'Evil </script> Ltd' stays plain text.
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


RESEARCH_MATH = Path(__file__).with_name("research_math.js")   # the Research Desk's ratio and valuation maths (pure functions)
RESEARCH_LISTED = Path(__file__).with_name("research_listed.js")   # the report for a listed company, built from the Watchlist Desk's stored tables (pure functions)
RESEARCH_SHAPES = Path(__file__).with_name("research_shapes.js")   # filing linkage and the shapes the visual blocks draw (pure functions)
RESEARCH_VISUALS = Path(__file__).with_name("research_visuals.js")   # the hero, the filing strip and the charts, drawn with DOM and SVG calls
RESEARCH_VIEW = Path(__file__).with_name("research_view.js")   # the Research Desk screens; all four are placed inside the one hashed <script>


def _with_research(html: str) -> str:
    """Puts the Research Desk script files into the page's single script, ahead of hashing. None may close the script block."""
    for marker, path in (("/*__RESEARCH_MATH__*/", RESEARCH_MATH), ("/*__RESEARCH_LISTED__*/", RESEARCH_LISTED), ("/*__RESEARCH_SHAPES__*/", RESEARCH_SHAPES), ("/*__RESEARCH_VISUALS__*/", RESEARCH_VISUALS), ("/*__RESEARCH_VIEW__*/", RESEARCH_VIEW)):
        code = path.read_text(encoding="utf-8")
        if "</script" in code.lower() or marker not in html:
            raise ValueError(f"{path.name} cannot be placed in the page")
        html = html.replace(marker, code)
    return html


def _script_hash(html: str) -> str:
    """CSP hash of the one executable script, so the page can forbid every other script."""
    m = re.search(r"<script>(.*?)</script>", html, re.S)
    digest = hashlib.sha256(m.group(1).encode("utf-8")).digest()
    return "sha256-" + base64.b64encode(digest).decode()


@dataclass
class SiteBuild:
    """What one page build produced: the mode, the data the page shows (also what the workers publish to Supabase) and the banker
    history as an object (None when there is none)."""
    mode: str
    payload: dict
    history: dict | None = None


def gate_mode(env=None) -> str:
    """"gated" when Supabase is configured, "locked" when the gate is required but cannot be configured, otherwise "open"."""
    env = os.environ if env is None else env
    if watchlist_site.configured(env):
        return "gated"
    return "locked" if (env.get("RADAR_REQUIRE_GATE") or "").strip() == "1" else "open"


def build_payload(state: dict, now: datetime, market: dict | None = None, ipos: dict | None = None,
                  flows: dict | None = None, bankers: dict | None = None,
                  listings: dict | None = None, directories: dict | None = None, history: dict | None = None,
                  symbols: dict | None = None, watchlist: bool = False) -> tuple[dict, list[dict]]:
    """The data the dashboard shows, as one JSON-ready object, and the banker deals behind its history summary."""
    updated = now.strftime("%d %b %Y, %I:%M %p IST").lstrip("0")
    companies = build_companies(state, symbols)
    today = now.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() if now.tzinfo else now.date().isoformat()
    deals = bankers_history.merge(history, bankers) if history and history.get("deals") else []
    payload = {
        "generated": now.isoformat(timespec="seconds"),
        "updated": updated,
        "companies": companies,
        "sectors": state.get("sectors") or {"updated": updated, "groups": {}},
        "health": _health(state, today),
        "market": market,
        "ipos": enrich_ipos(ipos["items"], companies) if ipos and ipos.get("items") is not None else None,
        "listings": listings,
        "flows": flows,
        "bankers": bankers,
        "directories": bankers_history.apply(directories, history, deals, today),
        "history": bankers_history.summary(history, today),
        # True only when the private Team Watchlist page is being built too (SUPABASE_URL set and valid); it only shows a link.
        "watchlist": watchlist,
    }
    return payload, deals


def build_site(state: dict, out_path: str, now: datetime, market: dict | None = None, ipos: dict | None = None,
               flows: dict | None = None, bankers: dict | None = None,
               listings: dict | None = None, directories: dict | None = None, history: dict | None = None,
               history_out: str | None = None, symbols: dict | None = None, env=None, force_open: bool = False) -> SiteBuild:
    """Writes the page and returns what it was built from. `history` is the saved banker track record
    (radar/bankers_history.py): it is merged with the IPO Desk record and laid over the league table rows as worked-out figures.
    In "open" mode, with history_out, it is also written as the file the tear-sheet fetches; in the two protected modes that file is
    removed and the same content is returned as `SiteBuild.history` for the workers to publish behind the sign-in. The page builds
    the same without any of it. `force_open` builds the open page whatever the environment says; it exists for the tests and for a
    developer's local preview, and nothing that reads the environment (the workers, the workflows) ever sets it."""
    env = os.environ if env is None else env
    mode = "open" if force_open else gate_mode(env)
    payload, deals = build_payload(state, now, market, ipos, flows, bankers, listings, directories, history, symbols,
                                   watchlist=watchlist_site.configured(env))
    history_obj = None
    if history and deals:
        try:
            history_obj = json.loads(bankers_history.public(history, bankers, deals))
        except Exception as e:  # noqa: BLE001 - the track record must never stop the page from building
            print(f"banker history failed: {type(e).__name__}", file=sys.stderr)
    if history_out:
        if mode == "open":
            if history_obj is not None:
                try:
                    bankers_history.write_public(history_out, history, bankers, deals)
                except Exception as e:  # noqa: BLE001 - the track record file must never stop the page from building
                    print(f"banker history file failed: {type(e).__name__}", file=sys.stderr)
        else:
            try:  # an earlier open build may have left the public file behind: it must not outlive the gate
                Path(history_out).unlink(missing_ok=True)
            except OSError as e:
                print(f"banker history file could not be removed: {type(e).__name__}", file=sys.stderr)
    html = _with_research(TEMPLATE.read_text(encoding="utf-8"))
    html = html.replace("__SCRIPT_HASH__", _script_hash(html))
    if mode == "gated":
        url, key = watchlist_site.settings(env)
        cfg, connect, block = {"mode": "gated", "url": url, "key": key}, " " + url, ""
    elif mode == "locked":
        cfg, connect, block = {"mode": "locked"}, "", ""
    else:
        cfg, connect = {"mode": "open"}, ""
        block = '<script type="application/json" id="data">' + _safe_json(payload) + "</script>\n"
    html = html.replace("__CONNECT__", connect).replace("__CONFIG__", _safe_json(cfg)).replace("__DATA_BLOCK__", block)
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return SiteBuild(mode, payload, history_obj)
