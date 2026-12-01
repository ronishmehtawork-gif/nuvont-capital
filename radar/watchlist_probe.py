"""Stage-1 probe for the Team Watchlist: which data sources answer a GitHub-hosted runner, and in what shape?

Run by hand from .github/workflows/watchlist-probe.yml. It prints status, size, timing and FIELD NAMES only, never
page or filing content, and it never retries a 403/429 or tries to get around a block: a refusal is the answer.
Nothing here writes to the repository, and the only secret it can read (an optional Gemini key) is never printed.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from radar.http import USER_AGENT

IST = timezone(timedelta(hours=5, minutes=30))
TIMEOUT = int(os.getenv("PROBE_TIMEOUT", "25"))

OK, BLOCKED, NOANSWER, EMPTY, ERROR, SKIPPED = "ok", "blocked", "no-answer", "empty", "error", "skipped"

BSE_API = "https://api.bseindia.com/BseIndiaAPI/api"
# The two paths BSE's own site has used for the corporate-announcements feed; the probe takes the first that answers.
BSE_FEED_PATHS = ("AnnSubCategoryGetData/w", "AnnGetData/w")
# Headers its own front end sends with these calls. Naming the page the request came from is part of the API contract.
BSE_HEADERS = {"Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com",
               "Accept": "application/json, text/plain, */*"}
BSE_EXPECTED = ("NEWSID", "SCRIP_CD", "NEWSSUB", "HEADLINE", "DT_TM", "NEWS_DT", "CATEGORYNAME", "ATTACHMENTNAME", "NSURL")
BSE_ATTACH = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
_SAFE_ATTACH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,150}\.(?:pdf|xml|zip|htm|html)$", re.I)

NSE_HOME = "https://www.nseindia.com/"
NSE_RANGE = "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}"
NSE_REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"

SCREENER = "https://www.screener.in/company/{sym}/{suffix}"
SCREENER_WANT = ("Market Cap", "Stock P/E", "ROCE", "ROE")
SCREENER_SECTIONS = ("quarters", "profit-loss", "balance-sheet", "cash-flow", "ratios", "shareholding", "documents")

# Candidate feeds. Which of these survive on a runner is exactly what the probe is for.
RSS_FEEDS = (
    ("Google News (per company)", "https://news.google.com/rss/search?q=Reliance+Industries+stock+when:2d&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Mint markets", "https://www.livemint.com/rss/markets"),
    ("Economic Times stocks", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"),
    ("Business Standard markets", "https://www.business-standard.com/rss/markets-106.rss"),
    ("Moneycontrol latest", "https://www.moneycontrol.com/rss/latestnews.xml"),
    ("Moneycontrol market reports", "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("BusinessLine markets", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
    ("Financial Express markets", "https://www.financialexpress.com/market/feed/"),
)

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={iv}"
YAHOO_META = ("regularMarketPrice", "chartPreviousClose", "previousClose", "regularMarketDayHigh",
              "regularMarketDayLow", "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "exchangeName")
BHAV_URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}"


@dataclass
class Row:
    group: str
    target: str
    status: str
    detail: str = ""
    key: str = ""


@dataclass
class Resp:
    http: int | None
    secs: float
    size: int = 0
    ctype: str = ""
    err: str = ""
    raw: bytes = b""

    @property
    def text(self) -> str:
        return self.raw.decode("utf-8", "replace")

    @property
    def obj(self):
        try:
            return json.loads(self.raw)
        except ValueError:
            return None

    def line(self) -> str:
        if self.http is None:
            return f"no answer ({self.err}), {self.secs:.1f}s"
        return f"HTTP {self.http}, {self.size:,} B, {self.secs:.1f}s"


def classify(http: int | None, good: bool) -> str:
    """One word for a request: a refusal (403/429/451) and silence are different findings from an empty answer."""
    if http is None:
        return NOANSWER
    if http in (403, 429, 451):
        return BLOCKED
    if http == 200:
        return OK if good else EMPTY
    return ERROR


# ---- pure helpers (offline-testable) -------------------------------------------------------------------------------

def shape_of_json(obj, max_fields: int = 40) -> dict:
    """Structure only: top-level keys, list lengths and the field NAMES of each list's first row. Never values."""
    def names(rows):
        first = rows[0] if rows else None
        return sorted(first)[:max_fields] if isinstance(first, dict) else []

    out: dict = {"type": type(obj).__name__, "keys": [], "lists": {}}
    if isinstance(obj, dict):
        out["keys"] = sorted(obj)[:max_fields]
        for k, v in obj.items():
            if isinstance(v, list):
                out["lists"][k] = {"len": len(v), "fields": names(v)}
    elif isinstance(obj, list):
        out["lists"]["(root)"] = {"len": len(obj), "fields": names(obj)}
    return out


def bse_pdf_url(name) -> str | None:
    """Official attachment link for a BSE announcement, or None unless the file name is a plain file name."""
    if not isinstance(name, str) or not _SAFE_ATTACH.match(name.strip()):
        return None
    return BSE_ATTACH + name.strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def summarize_rss(raw: bytes, now: datetime) -> dict:
    """Item count, field names and age of the newest item. Refuses DTDs and entities (nothing to expand, nothing to
    fetch) and oversized feeds, so the standard-library parser is safe to point at an outside site."""
    if len(raw) > 2_000_000:
        return {"error": "feed over 2 MB"}
    low = raw[:65536].lower()
    if b"<!doctype" in low or b"<!entity" in low:
        return {"error": "HTML page or DTD, not a feed"}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return {"error": "not XML"}
    items = root.findall(".//item") or [e for e in root.iter() if _local(e.tag) == "entry"]
    newest = None
    for it in items:
        for child in it:
            if _local(child.tag) in ("pubDate", "published", "updated", "date"):
                d = _when(child.text)
                if d and (newest is None or d > newest):
                    newest = d
    fields = sorted({_local(c.tag) for c in items[0]}) if items else []
    age = round((now - newest).total_seconds() / 3600, 1) if newest else None
    return {"items": len(items), "fields": fields, "newest_age_h": age}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def text_mask(text: str) -> str:
    """The SHAPE of a line (where the digits and words sit) without its words: '1 Dec - Newspaper ad' -> '9 a - a a'."""
    t = re.sub(r"\d+", "9", text or "")
    t = re.sub(r"[^\W\d_]+", "a", t)
    return _clean(re.sub(r"(?:a\s+){3,}", "a… ", t))[:70]


def parse_screener(html: str) -> dict:
    """The top-ratio names and values, which main sections exist, and where the Documents links point (hosts only)."""
    soup = BeautifulSoup(html, "html.parser")
    ratios: dict[str, str] = {}
    for li in soup.select("#top-ratios li"):
        name, val = li.select_one(".name"), li.select_one(".value")
        if name and val:
            ratios[_clean(name.get_text())] = _clean(val.get_text())
    hosts: dict[str, int] = {}
    docs = soup.select_one("#documents")
    ann: dict = {"headings": [], "count": 0, "shapes": [], "hosts": {}}
    if docs:
        for a in docs.select("a[href]"):
            host = urlparse(a["href"]).hostname or "relative"
            hosts[host] = hosts.get(host, 0) + 1
        for h in docs.select("h3"):
            label, ul = _clean(h.get_text()), h.find_next("ul")
            lis = ul.select("li") if ul else []
            ann["headings"].append(f"{label} ({len(lis)})")
            if "announcement" in label.lower() and lis:
                ann["count"] = len(lis)
                ann["shapes"] = [text_mask(li.get_text(" ")) for li in lis[:3]]
                for a in ul.select("a[href]"):
                    host = urlparse(a["href"]).hostname or "relative"
                    ann["hosts"][host] = ann["hosts"].get(host, 0) + 1
    return {"ratios": ratios, "document_hosts": hosts, "announcements": ann,
            "sections": [s for s in SCREENER_SECTIONS if soup.select_one("#" + s) is not None]}


def nse_shape(rows: list) -> str:
    """How an NSE announcements answer is laid out: size, distinct symbols, date formats (as masks), the attachment
    link hosts and schemes, and the most common category labels. No headlines or filing text."""
    from collections import Counter
    syms = {r.get("symbol") for r in rows if isinstance(r, dict)}
    hosts, schemes = Counter(), Counter()
    for r in rows:
        link = r.get("attchmntFile") if isinstance(r, dict) else None
        if isinstance(link, str) and link:
            u = urlparse(link)
            hosts[u.hostname or "relative"] += 1
            schemes[u.scheme or "none"] += 1
    first = rows[0] if rows and isinstance(rows[0], dict) else {}
    masks = {k: text_mask(str(first.get(k))) for k in ("an_dt", "sort_date", "exchdisstime", "dt") if first.get(k)}
    cats = Counter(str(r.get("desc")) for r in rows if isinstance(r, dict) and r.get("desc")).most_common(8)
    return (f"rows {len(rows)}; symbols {len(syms)}; date masks {masks}; attachment hosts {dict(hosts)}; schemes {dict(schemes)}; "
            f"no-attachment {len(rows) - sum(hosts.values())}; top categories {cats}")


def notice(title: str, lines: list[str]) -> str:
    """A GitHub Actions annotation (readable through the API without downloading the log)."""
    body = "\n".join(lines).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::notice title={title}::{body}"


# ---- the probe -----------------------------------------------------------------------------------------------------

class Probe:
    def __init__(self, session: requests.Session | None = None, env: dict | None = None,
                 now: datetime | None = None, sleep=time.sleep, session_factory=requests.Session):
        self.new_session = session_factory
        self.s = session or session_factory()
        self.s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"})
        self.env = os.environ if env is None else env
        self.now = now or datetime.now(timezone.utc)
        self.today: date = self.now.astimezone(IST).date()
        self.sleep = sleep
        self.rows: list[Row] = []

    def add(self, group, target, status, detail="", key=""):
        self.rows.append(Row(group, target, status, detail, key))

    def fetch(self, url: str, headers: dict | None = None, session: requests.Session | None = None) -> Resp:
        """One GET, no retry. Only the exception CLASS is kept: its text can carry a URL."""
        t0 = time.monotonic()
        try:
            r = (session or self.s).get(url, headers=headers, timeout=TIMEOUT)
            return Resp(r.status_code, time.monotonic() - t0, len(r.content), r.headers.get("content-type", ""), "", r.content)
        except requests.RequestException as e:
            return Resp(None, time.monotonic() - t0, err=type(e).__name__)

    # BSE ---------------------------------------------------------------------------------------------------------
    def bse(self):
        d_to, d_from = self.today, self.today - timedelta(days=2)
        feed_path = None
        for path in BSE_FEED_PATHS:
            url = f"{BSE_API}/{path}?pageno=1&strCat=-1&subcategory=-1&strPrevDate={d_from:%Y%m%d}&strScrip=&strSearch=P&strToDate={d_to:%Y%m%d}&strType=C"
            r = self.fetch(url, BSE_HEADERS)
            obj = r.obj if r.http == 200 else None
            shape = shape_of_json(obj) if obj is not None else None
            good = bool(shape and "Table" in shape["keys"])
            detail = r.line()
            first = None
            if shape:
                tbl = shape["lists"].get("Table", {"len": 0, "fields": []})
                missing = [f for f in BSE_EXPECTED if tbl["fields"] and f not in tbl["fields"]]
                detail += f"; rows {tbl['len']}; {len(tbl['fields'])} fields; expected-but-missing: {missing or 'none'}"
                first = obj["Table"][0] if good and obj["Table"] else None
            elif r.http == 200:
                detail += f"; not JSON ({r.ctype or 'no content-type'})"
            self.add("BSE", f"market-wide feed, last 3 days ({path})", classify(r.http, good), detail, "bse_feed")
            if r.http is None:
                self.add("BSE", "remaining BSE checks", SKIPPED, "no answer on the first call", "bse_scrip")
                return
            if good:
                feed_path = path
                break
        if feed_path:
            sc_from = self.today - timedelta(days=30)
            url = f"{BSE_API}/{feed_path}?pageno=1&strCat=-1&subcategory=-1&strPrevDate={sc_from:%Y%m%d}&strScrip=500325&strSearch=P&strToDate={d_to:%Y%m%d}&strType=C"
            r = self.fetch(url, BSE_HEADERS)
            obj = r.obj if r.http == 200 else None
            rows = len(obj.get("Table", [])) if isinstance(obj, dict) else 0
            self.add("BSE", "per-scrip feed, 500325, last 30 days", classify(r.http, rows > 0), f"{r.line()}; rows {rows}", "bse_scrip")
            if first and bse_pdf_url(first.get("ATTACHMENTNAME")):
                a = self.fetch(bse_pdf_url(first["ATTACHMENTNAME"]), {"Referer": "https://www.bseindia.com/"})
                self.add("BSE", "attachment link built from ATTACHMENTNAME", classify(a.http, a.http == 200 and "pdf" in a.ctype.lower()),
                         f"{a.line()}; content-type {a.ctype or '-'}", "bse_pdf")
            else:
                self.add("BSE", "attachment link built from ATTACHMENTNAME", SKIPPED, "no usable attachment name in the feed's first row", "bse_pdf")
        else:
            self.add("BSE", "per-scrip feed and attachment check", SKIPPED, "the market-wide feed did not answer in the expected shape", "bse_scrip")
        r = self.fetch(f"{BSE_API}/ListofScripData/w?Group=&Scripcode=&industry=&segment=Equity&status=Active", BSE_HEADERS)
        obj = r.obj if r.http == 200 else None
        shape = shape_of_json(obj) if obj is not None else None
        root = (shape["lists"].get("(root)") or next(iter(shape["lists"].values()), None)) if shape else None
        detail = r.line() + (f"; rows {root['len']}; fields {root['fields']}" if root else "")
        self.add("BSE", "scrip master (code/ISIN join)", classify(r.http, bool(root and root["len"] > 1000)), detail, "bse_master")

    # NSE (only when asked) ---------------------------------------------------------------------------------------
    def nse(self):
        if self.env.get("PROBE_NSE") != "1":
            self.add("NSE", "announcements API", SKIPPED, "not requested (include_nse is off)", "nse")
            return
        s = self.new_session()  # its own cookie jar, as a browser tab would have
        s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"})
        home = self.fetch(NSE_HOME, session=s)
        self.add("NSE", "homepage (session cookie)", classify(home.http, home.http == 200), f"{home.line()}; cookies set {len(s.cookies)}", "nse_home")
        if home.http is None:
            return
        a, b = self.today - timedelta(days=30), self.today
        for label, url, key in (
            ("market-wide, today", NSE_RANGE.format(a=self.today, b=self.today), "nse"),
            ("RELIANCE, last 30 days", NSE_RANGE.format(a=a, b=b) + "&symbol=RELIANCE", "nse_symbol"),
        ):
            r = self.fetch(url, {"Referer": NSE_REFERER, "Accept": "application/json"}, session=s)
            obj = r.obj if r.http == 200 else None
            rows = obj if isinstance(obj, list) else (obj.get("data") if isinstance(obj, dict) else None)
            detail = r.line()
            if isinstance(rows, list) and rows:
                detail += "; " + nse_shape(rows)
            self.add("NSE", f"announcements API, {label}", classify(r.http, bool(rows)), detail, key)
            self.sleep(2)

    # Screener ----------------------------------------------------------------------------------------------------
    def _sme(self) -> tuple[str, str]:
        """An SME symbol listed over a year ago, with its NSE series (SM or ST), from the repository's symbol master."""
        try:
            with open(os.path.join(os.path.dirname(__file__), "..", "data", "nse_symbols.json"), encoding="utf-8") as f:
                rows = json.load(f)["seg"]["S"]["rows"]
            cutoff = (self.today - timedelta(days=500)).isoformat()
            r = next(r for r in rows if r.get("ls") and r["ls"] < cutoff)
            return r["s"], r.get("se") or "SM"
        except (OSError, KeyError, ValueError, StopIteration):
            return "DCCL", "SM"

    def _sme_symbol(self) -> str:
        return self._sme()[0]

    def screener(self):
        pages = (("RELIANCE", "consolidated/"), ("TCS", ""), (self._sme_symbol(), ""))
        for i, (sym, suffix) in enumerate(pages):
            if i:
                self.sleep(4)  # the polite pace the daily job would keep
            r = self.fetch(SCREENER.format(sym=sym, suffix=suffix))
            if i == 0 and r.http == 200:
                self._reliance_html = r.text
            info = parse_screener(r.text if r.http == 200 else "")
            want = {k: info["ratios"].get(k, "-") for k in SCREENER_WANT}
            detail = (f"{r.line()}; {len(info['ratios'])} top ratios; {want}; sections {info['sections'] or '-'}; "
                      f"document links by host {info['document_hosts'] or '-'}; announcements {info['announcements']}")
            status = classify(r.http, len(info["ratios"]) >= 3)
            self.add("Screener", f"/company/{sym}/{suffix}", status, detail, "screener" if i == 0 else f"screener_{i}")
            if status == BLOCKED or r.http is None:
                self.add("Screener", "remaining pages", SKIPPED, "stopped at the first refusal or silence, as the daily job would", "screener_rest")
                return

    # RSS ---------------------------------------------------------------------------------------------------------
    def rss(self):
        for i, (name, url) in enumerate(RSS_FEEDS):
            if i:
                self.sleep(1)
            r = self.fetch(url, {"Accept": "application/rss+xml, application/xml, text/xml, */*"})
            info = summarize_rss(r.raw, self.now) if r.http == 200 else {}
            if info.get("error"):
                detail = f"{r.line()}; {info['error']}"
                good = False
            elif info:
                detail = f"{r.line()}; {info['items']} items; newest {info['newest_age_h']} h old; item fields {info['fields']}"
                good = info["items"] > 0
            else:
                detail, good = r.line(), False
            self.add("RSS", name, classify(r.http, good), detail, f"rss:{name}")

    # Prices ------------------------------------------------------------------------------------------------------
    def prices(self):
        sme, series = self._sme()
        for sym, rng, iv in (("RELIANCE.NS", "1d", "15m"), ("RELIANCE.NS", "1mo", "1d"), ("RELIANCE.BO", "1d", "15m"),
                             ("500325.BO", "1d", "15m"), (f"{sme}.NS", "1d", "15m"), (f"{sme}-{series}.NS", "1d", "15m"),
                             (f"{sme}.BO", "1d", "15m")):
            r = self.fetch(YAHOO.format(sym=sym, rng=rng, iv=iv))
            obj = r.obj if r.http == 200 else None
            try:
                res = obj["chart"]["result"][0]
                meta = [k for k in YAHOO_META if res["meta"].get(k) is not None]
                n = len(res.get("timestamp") or [])
                good = n > 0 and "regularMarketPrice" in meta
                detail = f"{r.line()}; {n} bars; meta present {meta}; missing {[k for k in YAHOO_META if k not in meta]}"
            except (TypeError, KeyError, IndexError):
                good, detail = False, r.line() + "; no chart result"
            self.add("Prices", f"Yahoo {sym} {rng}/{iv}", classify(r.http, good), detail, "yahoo" if (sym, rng) == ("RELIANCE.NS", "1d") else f"yahoo:{sym}:{rng}")
        from radar.bhav import parse_bhav
        for back in range(1, 6):
            day = self.today - timedelta(days=back)
            if day.weekday() >= 5:
                continue
            r = self.fetch(BHAV_URL.format(d=day))
            if r.http == 200:
                rows = parse_bhav(r.text, day)
                self.add("Prices", f"NSE bhavcopy {day.isoformat()}", classify(r.http, len(rows) > 500), f"{r.line()}; {len(rows)} symbols parsed", "bhav")
                return
            if r.http != 404:
                self.add("Prices", f"NSE bhavcopy {day.isoformat()}", classify(r.http, False), r.line(), "bhav")
                return
        self.add("Prices", "NSE bhavcopy", EMPTY, "no file found for the last 5 weekdays", "bhav")

    # Gemini (only if a key exists) -------------------------------------------------------------------------------
    def gemini(self):
        key, model = self.env.get("GEMINI_API_KEY", ""), self.env.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        if not key:
            self.add("Gemini", "model check", SKIPPED, "GEMINI_API_KEY is not set", "gemini")
            return
        head = {"x-goog-api-key": key, "Content-Type": "application/json"}
        r = self.fetch(GEMINI.format(model=model), {"x-goog-api-key": key})
        obj = r.obj if r.http == 200 else None
        methods = obj.get("supportedGenerationMethods") if isinstance(obj, dict) else None
        self.add("Gemini", f"model {model}", classify(r.http, bool(methods)), f"{r.line()}; methods {methods}", "gemini")
        for label, cfg in (("no thinkingConfig", {}), ("thinkingLevel 'minimal'", {"thinkingConfig": {"thinkingLevel": "minimal"}}),
                           ("thinkingLevel 'MINIMAL'", {"thinkingConfig": {"thinkingLevel": "MINIMAL"}})):
            body = {"contents": [{"parts": [{"text": "Reply with the single word OK."}]}],
                    "generationConfig": {"maxOutputTokens": 16, **cfg}}
            try:
                t0 = time.monotonic()
                resp = self.s.post(GEMINI.format(model=model) + ":generateContent", headers=head, data=json.dumps(body), timeout=TIMEOUT)
                secs, code, raw = time.monotonic() - t0, resp.status_code, resp.content
            except requests.RequestException as e:
                self.add("Gemini", f"generateContent, {label}", NOANSWER, type(e).__name__)
                continue
            err = ""
            if code != 200:
                try:
                    e = json.loads(raw).get("error", {})
                    err = f"; {e.get('status')}: {str(e.get('message'))[:110]}"
                except ValueError:
                    pass
            self.add("Gemini", f"generateContent, {label}", classify(code, True), f"HTTP {code}, {secs:.1f}s{err}", f"gemini:{label}")

    def screener_dom(self):
        """Raw markup of the few Screener elements the Stage 2 parser depends on (public page, truncated)."""
        html = getattr(self, "_reliance_html", "")
        if not html:
            self.add("ScreenerDOM", "RELIANCE markup", SKIPPED, "no Screener page was fetched", "screener_dom")
            return
        soup = BeautifulSoup(html, "html.parser")
        def snip(el, n):
            return _clean(str(el))[:n] if el is not None else "(missing)"
        ratios = soup.select("#top-ratios li")
        lis = []
        for h in soup.select("#documents h3"):
            if "announcement" in h.get_text().lower():
                ul = h.find_next("ul")
                lis = ul.select("li") if ul else []
        picks = (
            ("company links", snip(soup.select_one(".company-links"), 700)),
            ("header h1", snip(soup.select_one("h1"), 200)),
            ("title attributes", " || ".join(snip(e, 220) for e in soup.select("a[title]")[:6])),
            ("High / Low ratio", snip(next((li for li in ratios if "High" in li.get_text()), None), 320)),
            ("Current Price ratio", snip(next((li for li in ratios if "Current" in li.get_text()), None), 320)),
            ("announcement item 1", snip(lis[0] if lis else None, 800)),
            ("announcement item 2", snip(lis[1] if len(lis) > 1 else None, 800)),
        )
        for label, text in picks:
            self.add("ScreenerDOM", label, OK if text != "(missing)" else EMPTY, text.replace("|", "/"), "screener_dom")

    def run(self) -> list[Row]:
        for step in (self.bse, self.nse, self.screener, self.screener_dom, self.rss, self.prices, self.gemini):
            try:
                step()
            except Exception as e:  # a probe must report, not crash: the class name is enough to debug from
                self.add(step.__name__, "probe step", ERROR, type(e).__name__, f"{step.__name__}_crash")
        return self.rows


def render_markdown(rows: list[Row]) -> str:
    out = ["| Group | Target | Result | Detail |", "|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r.group} | {r.target} | **{r.status}** | {r.detail.replace('|', '/')} |")
    return "\n".join(out)


def verdicts(rows: list[Row]) -> dict[str, str]:
    by = {r.key: r.status for r in rows if r.key}
    rss = [r.status for r in rows if r.group == "RSS"]
    return {"bse_feed": by.get("bse_feed", "-"), "bse_scrip": by.get("bse_scrip", "-"), "bse_pdf": by.get("bse_pdf", "-"),
            "bse_master": by.get("bse_master", "-"), "nse": by.get("nse", "-"), "screener": by.get("screener", "-"),
            "rss_ok": f"{rss.count(OK)}/{len(rss)}", "yahoo": by.get("yahoo", "-"), "bhavcopy": by.get("bhav", "-"),
            "gemini": by.get("gemini", "-")}


def main() -> int:
    rows = Probe().run()
    table = render_markdown(rows)
    print(table)
    v = verdicts(rows)
    print("\nVERDICT " + " ".join(f"{k}={val}" for k, val in v.items()))
    groups: dict[str, list[str]] = {}
    for r in rows:
        groups.setdefault(r.group, []).append(f"{r.target}: {r.status} - {r.detail}")
    for g, lines in list(groups.items())[:10]:
        print(notice(f"watchlist probe: {g}", lines))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Team Watchlist probe\n\n" + table + "\n\n`VERDICT " + " ".join(f"{k}={val}" for k, val in v.items()) + "`\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
