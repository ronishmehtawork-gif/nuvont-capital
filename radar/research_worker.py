"""The Research Desk's automatic dissection of DRHP and RHP documents (Gemini, one company at a time).

What it does each run
  1. Reads the filings the radar already found (data/state.json), newest first, keeps the ones with an exchange or SEBI PDF.
  2. Skips what is already done: a dossier row scanned by the current pipeline whose source_hash equals the document's SHA-256 is left alone, and a row a
     person published or edited (not marked auto) is never overwritten. At most MAX_NEW documents are scanned per run (the manual and scheduled backfills
     raise it with RESEARCH_MAX_NEW, never above CEILING_NEW, and add a time budget).
  3. Downloads the PDF into memory only (never to disk, never to the database), reads it with pypdf and hands it to radar/research_scan.py, which outlines
     it, gathers the pages for each topic and asks Gemini one group of blocks at a time (see that module).
  4. Keeps the company the same across versions: the slug comes from the name, so a refiled DRHP, an addendum or the RHP updates the same row. The row carries
     source.versions (what was scanned, when) and source.changes (the key numbers that moved), and a new scan never replaces a richer dossier with a thinner one
     (an addendum is often only a few pages).
  5. Classifies the result with radar/research_pack.py and upserts one row.

Strictly information: nothing here writes a target price, a rating or a view. Not configured is not an error: without GEMINI_API_KEY and SUPABASE_SECRET_KEY the
worker does nothing. The log carries counts only, never a company name, a link or a key.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from . import research_pack as rp
from . import openai_reader
from . import research_scan as sc
from .watchlist_ai import MODEL, MODEL_RE
from .watchlist_net import Net
from .watchlist_store import Store, StoreConfigError, StoreError

ALT_CALLS = 150               # model calls the second reader (OpenAI) may make in one run when RESEARCH_OPENAI_MAX_CALLS says nothing: about 20 documents
MAX_NEW = 10                  # documents scanned per run when nothing else is asked (the daily pass)
CEILING_NEW = 60              # the most RESEARCH_MAX_NEW can raise it to (the backfill workflows)
MAX_DOWNLOADS = 30            # documents opened per run at the default cap (three per document scanned; unchanged ones are skipped without a download)
CEILING_MINUTES = 330         # the most RESEARCH_BUDGET_MINUTES can ask for; a GitHub job is cut off at 360
MAX_PDF_BYTES = 90_000_000
MAX_PAGES = sc.MAX_PAGES
HOSTS = ("nseindia.com", "nseindia.in", "sebi.gov.in", "bseindia.com", "bsesme.com")
EVENTS = {"drhp_filed": "DRHP", "drhp_refiled": "DRHP", "rhp_filed": "RHP", "rhp_addendum": "RHP"}
GAP = 2.0
DOWNLOAD_TRIES = 4
MAX_VERSIONS = 5
RECHECK_DAYS = 30             # a scanned document is re-measured at the exchange only this often; a refiling arrives as a new link and is seen at once
MAX_ZIP_RATIO = 200
MAX_ATTEMPTS = 3
MAX_PARTIAL = 3                 # a dossier with a pass the model could not answer is read again, up to this many times in all
CORE_PASSES = ("story", "story2", "core", "profile", "sites", "footprint", "market", "offer", "statements", "questions")               # a document that fails this many times is parked for PARK_DAYS so it cannot hold up the queue or spend the model's quota again and again
PARK_DAYS = 14
MAX_OBJECTS = 30                # dossiers stored before the objects reader existed that one run brings up to date (one download and one model call each)
OBJECTS_TRIES = 3
LATE_TRIES = 3                  # the deeper passes (glossary, ownership, compliance, business reads) a dossier is brought up to date with: tries before it is left as it is
PICS_TRIES = 2
STMTS_DIAG = ("statements", "statements_check", "statements_info", "statements_pdf", "statements_pdf_check", "statements_pdf_info", "found", "how")
STMTS_TRIES = 2                 # the statements catch-up: tries before a dossier whose statements still do not come out is left as it is
WATCH_LINES = (("rev_ops", "Revenue from operations", "pl"), ("pat", "Profit after tax", "pl"), ("total_assets", "Total assets", "bs"),
               ("total_equity", "Total equity", "bs"), ("cfo", "Cash from operations", "cf"))


@dataclass
class Candidate:
    slug: str
    name: str
    stage: str
    url: str
    filed_on: str = ""
    sector: str = ""


@dataclass
class Report:
    configured: bool = True
    candidates: int = 0
    unchanged: int = 0
    curated: int = 0
    downloaded: int = 0
    dissected: int = 0
    complete: int = 0
    dissection: int = 0
    unreadable: int = 0
    failed: int = 0
    kept: int = 0
    parked: int = 0
    calls: int = 0
    out_of_time: bool = False
    model_refused: bool = False
    quota_spent: bool = False
    objects_added: int = 0
    objects_none: int = 0
    objects_failed: int = 0
    late_added: int = 0           # earlier dossiers that gained deeper sections this run
    late_failed: int = 0
    pics_added: int = 0           # dossiers that gained pictures from their offer document this run
    stmts_better: int = 0         # earlier dossiers whose financial statements were read again and came out with more
    stmts_same: int = 0           # read again, nothing more to be had
    stmts_failed: int = 0         # could not be read this time

    def line(self) -> str:
        if not self.configured:
            return "research worker: not configured (needs GEMINI_API_KEY, SUPABASE_URL and SUPABASE_SECRET_KEY); nothing done"
        tail = "; stopped at its time budget, the next run carries on" if self.out_of_time else ""
        tail += "; the model refused further calls or stayed too busy (rate limit, key or overload), the next run carries on" if self.model_refused else ""
        tail += "; the free daily quota of every model was already spent before the first document was opened, so nothing was downloaded" if self.quota_spent else ""
        if self.objects_added or self.objects_none or self.objects_failed:
            tail += f"; objects of the offer brought up to date on {self.objects_added} earlier dossiers ({self.objects_none} have no such section, {self.objects_failed} could not be read this time)"
        if self.late_added or self.late_failed or self.pics_added:
            tail += f"; deeper sections added to {self.late_added} earlier dossiers ({self.late_failed} could not be read this time), pictures stored for {self.pics_added}"
        if self.stmts_better or self.stmts_same or self.stmts_failed:
            tail += f"; financial statements read again for {self.stmts_better + self.stmts_same + self.stmts_failed} earlier dossiers ({self.stmts_better} gained lines, {self.stmts_same} unchanged, {self.stmts_failed} could not be read this time)"
        if sc.ALT["used"]:
            tail += f"; the second reader ({sc.ALT['model']}) made {sc.ALT['used']} of the model calls after Gemini's daily quota was spent"
            if sc.ALT["why"]:
                tail += f"; the second reader then stopped: {sc.ALT['why']}"
        return (f"research worker: {self.candidates} filings with a document, {self.unchanged} unchanged, {self.curated} left to their editors, {self.downloaded} opened, "
                f"{self.dissected} scanned ({self.complete} complete, {self.dissection} dissection, {self.kept} kept the richer earlier scan), {self.unreadable} unreadable, "
                f"{self.failed} failed, {self.parked} parked after repeated failures, {self.calls} model calls{tail}")


# ------------------------------------------------------------------------------------------------------------ choosing documents ----

NOISE = re.compile(r"^\s*detailed\s+review\s+", re.I)   # same rule as the page's search index (research_shapes.js) and the Filings page build


def slugify(name: str) -> str:
    name = NOISE.sub("", name or "").strip() or (name or "")
    s = re.sub(r"[^a-z0-9]+", "-", re.sub(r"&", " and ", (name or "").lower())).strip("-")
    return s[:80].strip("-")


def _host_ok(p) -> bool:
    host = (p.hostname or "").lower()
    return p.scheme == "https" and bool(host) and any(host == h or host.endswith("." + h) for h in HOSTS)


def doc_kind(url: str) -> str | None:
    """pdf, zip (an exchange download holding the PDF) or page (a SEBI filing page that links the PDF); None for anything else."""
    p = urlparse(url or "")
    if not _host_ok(p):
        return None
    path = p.path.lower()
    host = (p.hostname or "").lower()
    if path.endswith(".pdf"):
        return "pdf"
    if path.endswith(".zip"):
        return "zip"
    if (host == "sebi.gov.in" or host.endswith(".sebi.gov.in")) and path.startswith("/filings/") and path.endswith((".html", ".htm")):
        return "page"
    return None


def allowed_url(url: str) -> bool:
    return doc_kind(url) is not None


def candidates(state: dict) -> list[Candidate]:
    """One document per company (an RHP beats a DRHP, then the newest), newest filings first."""
    best: dict[str, tuple[tuple, Candidate]] = {}
    for item in (state.get("seen") or {}).values():
        stage = EVENTS.get(item.get("event"))
        name = NOISE.sub("", (item.get("company") or "").strip()).strip()
        docs = sorted((d.get("url") for d in item.get("documents") or [] if isinstance(d, dict) and allowed_url(d.get("url") or "")), key=lambda u: ("pdf", "zip", "page").index(doc_kind(u)))
        slug = slugify(name)
        if not stage or not name or not docs or not slug or not rp.SLUG.match(slug):
            continue
        rank = (stage == "RHP", item.get("filed_on") or item.get("first_seen") or "")
        c = Candidate(slug, name[:160], stage, docs[0], item.get("filed_on") or "", ((item.get("info") or {}).get("sector") or "")[:160])
        if slug not in best or rank > best[slug][0]:
            best[slug] = (rank, c)
    return [c for _, c in sorted(best.values(), key=lambda t: t[0], reverse=True)]


# ------------------------------------------------------------------------------------------------------------------ downloading ----

def _total_length(r) -> int | None:
    """The whole file's size from a response: Content-Range on a partial answer, Content-Length on a full one."""
    h = getattr(r, "headers", None) or {}
    rng = str(h.get("Content-Range", ""))
    if "/" in rng:
        tail = rng.rsplit("/", 1)[1].strip()
        if tail.isdigit():
            return int(tail)
    try:
        n = int(h.get("Content-Length", ""))
    except (TypeError, ValueError):
        return None
    return n if n > 0 and r.status_code == 200 else None


class PdfNet(Net):
    """Net plus an in-memory PDF download. Same rules: a gap between requests to one host, and a 403 or 429 means no for the rest of the run."""

    def _pace(self, host: str, gap: float) -> None:
        wait = gap - (self.clock() - self._last.get(host, float("-inf")))
        if wait > 0:
            self.sleep(wait)
        self._last[host] = self.clock()

    def head_length(self, url: str) -> int | None:
        host = (urlparse(url).hostname or "").lower()
        if host in self.refused:
            return None
        self._pace(host, GAP)
        try:
            r = self.s.head(url, timeout=30, allow_redirects=True)
        except Exception:
            return None
        if r.status_code in (403, 429):
            self.refused.add(host)
            return None
        try:
            n = int(r.headers.get("Content-Length", ""))
        except ValueError:
            return None
        return n if r.status_code < 300 and n > 0 else None

    def _download(self, url: str, limit: int) -> bytes | None:
        """The document in memory. A stream cut part-way (the SEBI and exchange servers drop long transfers) is asked for again from the byte it stopped at, up to
        DOWNLOAD_TRIES times with a growing pause; a refusal (403, 429), a missing file (4xx) or a file over the limit is final."""
        host = (urlparse(url).hostname or "").lower()
        if host in self.refused:
            self.last = {"status": None, "error": "host-refused-earlier"}
            return None
        buf = bytearray()
        expected: int | None = None
        for attempt in range(DOWNLOAD_TRIES):
            if attempt:
                self.sleep(min(30.0, 4.0 * attempt * attempt))
            self._pace(host, GAP)
            extra = {"headers": {"Range": f"bytes={len(buf)}-"}} if buf else {}
            try:
                r = self.s.get(url, timeout=90, stream=True, allow_redirects=True, **extra)
            except Exception as e:
                self.last = {"status": None, "error": type(e).__name__}
                continue
            try:
                self.last = {"status": r.status_code, "error": ""}
                if r.status_code in (403, 429):
                    self.refused.add(host)
                    return None
                if r.status_code == 416 and buf:   # asked for a range past the end: what is held is the whole file
                    expected = len(buf)
                elif r.status_code >= 300:
                    if r.status_code >= 500 or r.status_code == 408:
                        continue
                    return None
                else:
                    if buf and r.status_code != 206:   # the server ignored the range and sent the whole file again
                        buf = bytearray()
                    total = _total_length(r)
                    expected = total if total else expected
                    for chunk in r.iter_content(1 << 20):
                        buf.extend(chunk)
                        if len(buf) > limit:
                            self.last["error"] = "too-large"
                            return None
            except Exception as e:
                self.last = {"status": None, "error": type(e).__name__}
                continue
            finally:
                r.close()
            if expected is None or len(buf) >= expected:
                self.last = {"status": 200, "error": ""} if self.last.get("status") in (206, 416) else self.last
                return bytes(buf)
            self.last = {"status": self.last.get("status"), "error": "short-read"}
        return None

    def get_pdf(self, url: str, limit: int = MAX_PDF_BYTES) -> bytes | None:
        data = self._download(url, limit)
        if data is not None and data[:5] != b"%PDF-":
            self.last = {"status": self.last.get("status"), "error": "not-a-pdf"}
        return data if data is not None and data[:5] == b"%PDF-" else None

    def get_document(self, url: str) -> bytes | None:
        """The PDF behind a filing link, in memory: a direct PDF, the largest PDF inside an exchange ZIP, or the PDF a SEBI filing page links to."""
        url = reachable_url(url)
        kind = doc_kind(url)
        if kind == "pdf":
            return self.get_pdf(url)
        if kind == "zip":
            blob = self._download(url, MAX_PDF_BYTES)
            return pdf_from_zip(blob) if blob else None
        if kind == "page":
            r = self.get(url, gap=GAP)
            link = pdf_link(r.text, url) if r.ok else None
            return self.get_pdf(link) if link else None
        return None


BSE_SME_FILES = re.compile(r"^https?://(?:www\.)?bsesme\.com/download/", re.I)


def reachable_url(url: str) -> str:
    """Where to read a file from. The BSE SME site (bsesme.com) never answers GitHub's servers, but BSE's main site serves the very same
    files under /corporates/download/ (same number, same folder, same file name; probed from a GitHub runner on 1 Jan 2027: PDF and ZIP
    both answered), so a BSE SME link is read from there. Any other address is returned as it is."""
    return BSE_SME_FILES.sub("https://www.bseindia.com/corporates/download/", url or "", count=1)


def pdf_from_zip(blob: bytes) -> bytes | None:
    """The largest PDF inside a ZIP, read in memory. Refuses a ZIP that expands suspiciously or holds no PDF."""
    if blob[:4] != b"PK\x03\x04":
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            members = [i for i in z.infolist() if i.filename.lower().endswith(".pdf") and not i.is_dir() and 0 < i.file_size <= MAX_PDF_BYTES
                       and i.file_size <= MAX_ZIP_RATIO * max(1, i.compress_size)]
            if not members:
                return None
            data = z.read(max(members, key=lambda i: i.file_size))
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError, NotImplementedError):
        return None
    return data if data[:5] == b"%PDF-" else None


def pdf_link(html: str, base: str) -> str | None:
    """The first PDF an exchange or SEBI filing page links to (an iframe, a viewer address with file=..., or a plain link), only on the allowed hosts."""
    try:
        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:
        return None
    for tag, attr in (("iframe", "src"), ("embed", "src"), ("object", "data"), ("a", "href")):
        for el in soup.find_all(tag):
            v = str(el.get(attr) or "")
            q = parse_qs(urlparse(v).query).get("file")
            full = urljoin(base, unquote(q[0]) if q else v)
            if doc_kind(full) == "pdf":
                return full
    return None


# ----------------------------------------------------------------------------------------------------------------------- reading ----

def page_texts(data: bytes) -> list[str]:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data), strict=False)
    if r.is_encrypted:
        try:
            if not r.decrypt(""):
                return []
        except Exception:
            return []
    out = []
    for i, page in enumerate(r.pages):
        if i >= MAX_PAGES:
            break
        try:
            out.append(page.extract_text() or "")
        except Exception:
            out.append("")
    return out


def verify_tickers(store: Store | None, peers: list[dict]) -> None:
    """A model-written ticker is kept only when the stocks table has that symbol under a name that shares a word with the peer's name."""
    want = sorted({p["ticker"] for p in peers if p.get("ticker")})
    known: dict[str, str] = {}
    if store and want:
        try:
            known = {r["ticker"]: r.get("name") or "" for r in store.select_in("stocks", "ticker", want, {"select": "ticker,name"})}
        except StoreError:
            known = {}
    def words(s: str) -> set[str]:
        return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in {"limited", "ltd", "private", "pvt", "the", "and", "india", "industries", "company", "corporation"} and len(w) > 2}
    for p in peers:
        if p.get("ticker") and not (p["ticker"] in known and words(p["name"]) & words(known[p["ticker"]])):
            p["ticker"] = None


def _line(fin: dict, stmt: str, key: str) -> list | None:
    for r in fin.get(stmt) or []:
        if isinstance(r, dict) and r.get("k") == key and isinstance(r.get("v"), list):
            return r["v"]
    return None


def card_of(pack: dict) -> dict:
    """The few figures the Research Desk's list shows for each company (revenue, EBITDA, profit after tax, issue size, how complete the dossier is), so the list
    never has to load whole dossiers. Rupees crore, the same periods as the statements, at most the latest five."""
    fin = pack.get("financials") or {}
    periods = [p for p in fin.get("periods") or [] if isinstance(p, str)]
    card: dict = {"blocks": len((pack.get("research") or {}).get("blocks") or []), "peers": len(pack.get("peers") or []),
                  "stmts": sum(1 for k in ("pl", "bs", "cf") if fin.get(k))}
    n = len(periods)
    if n:
        rev, pat, pbt, fin_c, dep = (_line(fin, "pl", k) for k in ("rev_ops", "pat", "pbt", "fin", "dep"))
        keep = slice(max(0, n - 5), n)
        card["p"] = periods[keep]
        for name, v in (("rev", rev), ("pat", pat)):
            if v and len(v) == n:
                card[name] = [round(x, 2) if isinstance(x, (int, float)) else None for x in v[keep]]
        if pbt and dep and len(pbt) == len(dep) == n:
            fc = fin_c if fin_c and len(fin_c) == n else [0] * n
            card["ebitda"] = [round(a + b + c, 2) if all(isinstance(t, (int, float)) for t in (a, b, c)) else None for a, b, c in zip(pbt[keep], fc[keep], dep[keep])]
    issue = (pack.get("valuation") or {}).get("fresh_issue_cr")
    if isinstance(issue, (int, float)):
        card["issue"] = round(issue, 2)
    return card


def row_for(pack: dict, source_hash: str, size: int, pages: int, model: str, tier: str) -> dict:
    src = dict(pack["source"], bytes=size, pages=pages, model=model, card=card_of(pack))
    return {"slug": pack["slug"], "name": pack["name"], "stage": pack["stage"], "dossier_tier": tier, "sector": pack["sector"], "ticker": pack["ticker"],
            "research": pack["research"], "financials": pack["financials"], "peers": pack["peers"], "valuation": pack["valuation"], "source": src, "source_hash": source_hash}


LIMITS = {"research": 400_000, "financials": 300_000, "peers": 120_000, "valuation": 20_000, "source": 10_000}


def fits(row: dict) -> bool:
    return all(len(json.dumps(row[k], ensure_ascii=False).encode("utf-8")) <= cap * 0.9 for k, cap in LIMITS.items())


# ---------------------------------------------------------------------------------------------------------------- versions and changes ----

def richness(research: dict | None, financials: dict | None) -> tuple[int, int]:
    """(statements with rows, research blocks): what a scan is worth, so a thinner scan never replaces a richer one."""
    fin = financials or {}
    stmts = sum(1 for k in ("pl", "bs", "cf") if isinstance(fin.get(k), list) and fin.get(k))
    blocks = len(((research or {}).get("blocks")) or [])
    return stmts, blocks


def poorer(new: tuple[int, int], old: tuple[int, int]) -> bool:
    return new[0] < old[0] or (new[0] == old[0] and new[1] < 0.6 * old[1])


def changes_between(old_fin: dict | None, new_fin: dict | None) -> dict | None:
    """The key lines that moved between two scans of the same company, for the periods both carry, plus any new periods."""
    old_fin, new_fin = old_fin or {}, new_fin or {}
    op, np_ = old_fin.get("periods") or [], new_fin.get("periods") or []
    if not op or not np_:
        return None
    out = {"added_periods": [p for p in np_ if p not in op], "dropped_periods": [p for p in op if p not in np_], "items": []}
    for key, label, stmt in WATCH_LINES:
        o = next((r for r in old_fin.get(stmt, []) if r.get("k") == key), None)
        n = next((r for r in new_fin.get(stmt, []) if r.get("k") == key), None)
        if not o or not n:
            continue
        for p in np_:
            if p in op and len(out["items"]) < 10:
                a, b = o["v"][op.index(p)], n["v"][np_.index(p)]
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) > max(0.005 * abs(a), 0.05):
                    out["items"].append({"line": label, "period": p, "old": a, "new": b})
    return out if out["items"] or out["added_periods"] or out["dropped_periods"] else None


def with_history(row: dict, old: dict | None, digest: str, size: int, c: Candidate, today: str, old_fin: dict | None, old_research: dict | None) -> dict:
    """Add source.versions (what was scanned and when, newest last) and source.changes (what moved since the previous scan) to a row about to be stored."""
    src = dict(row["source"])
    prev = list(((old or {}).get("source") or {}).get("versions") or [])
    entry = {"stage": c.stage, "date": c.filed_on, "sha": digest[:12], "bytes": size, "scanned": today, "periods": (row["financials"] or {}).get("periods", []),
             "blocks": len(row["research"].get("blocks", []))}
    if prev and prev[-1].get("sha") == entry["sha"]:
        prev[-1] = entry                    # the same document scanned again by a newer pipeline
    else:
        prev.append(entry)
        ch = changes_between(old_fin, row["financials"])
        if ch:
            src["changes"] = dict(ch, since=(prev[-2].get("date") or prev[-2].get("scanned")) if len(prev) > 1 else None, stage=c.stage)
    src["versions"] = prev[-MAX_VERSIONS:]
    if "changes" not in src and ((old or {}).get("source") or {}).get("changes") and prev and prev[-1].get("sha") == entry["sha"] and len(prev) > 1:
        src["changes"] = old["source"]["changes"]
    return dict(row, source=src)


def recheck_due(src: dict, day: str) -> bool:
    """Is it time to measure the document at the exchange again? Only when the last scan is older than RECHECK_DAYS (or has no date)."""
    last = ((src.get("versions") or [{}])[-1] or {}).get("scanned")
    try:
        return (date.fromisoformat(day) - date.fromisoformat(str(last))).days >= RECHECK_DAYS
    except ValueError:
        return True


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def hosts(value: object) -> set[str]:
    """A comma-separated list of host names from a setting, e.g. "www.bsesme.com"."""
    return {h.strip().lower() for h in str(value or "").split(",") if h.strip()}


def parked(src: dict, c: Candidate, day: str) -> bool:
    """Has this very link already failed MAX_ATTEMPTS times in the last PARK_DAYS? (A new link, e.g. a refiled DRHP, is a fresh start.)"""
    a = src.get("attempts") or {}
    try:
        return a.get("url") == c.url and int(a.get("n") or 0) >= MAX_ATTEMPTS and (date.fromisoformat(day) - date.fromisoformat(str(a.get("last")))).days < PARK_DAYS
    except (ValueError, TypeError):
        return False


def note_attempt(store: Store, c: Candidate, have: dict | None, src: dict, why: str, day: str, code: str = "") -> dict | None:
    """Remember a failed read of this filing. A company with no dossier yet gets a placeholder row (no blocks) so the Research Desk can list it as queued."""
    prior = src.get("attempts") or {}
    n = int(prior.get("n") or 0) + 1 if prior.get("url") == c.url else 1
    attempts = {"n": n, "last": day, "why": why, "url": c.url}
    if code:
        attempts["code"] = code[:40]
    try:
        if have:
            keep = dict(src, attempts=attempts)
            store.update("research_dossiers", {"slug": f"eq.{c.slug}"}, {"source": keep})
            return keep
        keep = {"auto": True, "doc": c.url, "label": f"{c.stage} found, not yet scanned", "date": c.filed_on, "pipeline": 0, "attempts": attempts}
        store.upsert("research_dossiers", [{"slug": c.slug, "name": c.name, "stage": c.stage, "dossier_tier": "DRHP_DISSECTION", "sector": c.sector or None, "ticker": None,
                                            "research": {}, "financials": {}, "peers": [], "valuation": {}, "source": keep, "source_hash": None}], on_conflict="slug")
        return keep
    except StoreError:
        return None


# ------------------------------------------------------------------------------------------------------------------------- the run ----

def trim_pack(pack: dict) -> None:
    """Bring a scanned pack inside the contract with the least loss. A key line the document did not print (a balance sheet with no 'total equity') is not a defect: the statement is kept,
    and the tier says the dossier is not complete. A statement that is malformed is dropped on its own, so the others survive; only a malformed period list takes the financials, then the peers."""
    def bad() -> list[str]:
        return rp.validate({**pack, "ticker": None}, lenient=True)
    if not bad():
        return
    fin = pack.get("financials") or {}
    for key in ("pl", "bs", "cf"):
        if fin.get(key) and any(x.startswith(f"{key}:") for x in bad()):
            fin[key] = []
    if fin and not any(fin.get(k) for k in ("pl", "bs", "cf")):
        pack["financials"] = fin = {}
    for part, empty in (("financials", {}), ("peers", [])):
        if not bad():
            return
        pack[part] = empty


def process(c: Candidate, data: bytes, net: Net, key: str, model: str, store: Store | None, report: Report, fallback: str = "") -> dict | None:
    pages = page_texts(data)
    if len(pages) < 5 or sum(len(p) for p in pages) < 5_000:
        report.unreadable += 1
        return None
    doc = sc.outline(pages, c.stage, data)
    del pages
    if not doc.span and not any(doc.stmt.values()):
        report.unreadable += 1
        return None
    result = sc.scan(c, doc, net, key, model, verify=lambda peers: verify_tickers(store, peers), fallback=fallback)
    report.calls += result.calls
    report.model_refused = report.model_refused or result.model_refused
    pack = result.pack
    if not pack["research"]["blocks"] and not pack["financials"]:
        report.failed += 1
        return None
    for p in pack["peers"]:
        p.setdefault("end_markets", [])
    trim_pack(pack)
    if rp.validate({**pack, "ticker": None}, lenient=True):
        report.failed += 1
        return None
    pack["source"]["diag"] = result.diag
    tier, _why = rp.classify(pack)
    return {"pack": pack, "tier": tier, "pages": len(doc.pages), "pics": result.pics}


def objects_due(src: dict) -> bool:
    """A scanned dossier stored before the objects reader existed (or whose one pass failed), still within its tries."""
    return src.get("auto") is True and src.get("pipeline") == sc.PIPELINE and src.get("objects_v") != sc.OBJECTS_V and int(src.get("objects_try") or 0) < OBJECTS_TRIES


def late_missing(src: dict) -> list[str]:
    """The deeper passes this scanned dossier has not had yet (all of them for one stored before they existed), while it is within its tries."""
    if src.get("auto") is not True or src.get("pipeline") != sc.PIPELINE or int(src.get("late_try") or 0) >= LATE_TRIES:
        return []
    done = set(src.get("late") or [])
    return [n for n in sc.LATE if n not in done]


def pics_due(src: dict) -> bool:
    return src.get("auto") is True and src.get("pipeline") == sc.PIPELINE and src.get("pics_v") != sc.PICS_V and int(src.get("pics_try") or 0) < PICS_TRIES


def stmts_due(src: dict) -> bool:
    """A scanned dossier whose three statements did not all come out (stored with fewer than three, or with a statement the locator never found), within its tries."""
    if src.get("auto") is not True or src.get("pipeline") != sc.PIPELINE or src.get("stmts_v") == sc.STMTS_V or int(src.get("stmts_try") or 0) >= STMTS_TRIES:
        return False
    card = src.get("card") if isinstance(src.get("card"), dict) else {}
    if isinstance(card.get("stmts"), int):
        return card["stmts"] < 3
    found = (src.get("diag") or {}).get("found") if isinstance(src.get("diag"), dict) else None
    return isinstance(found, dict) and not all(found.get(k) for k in ("pl", "bs", "cf"))


def extras_due(src: dict) -> bool:
    return objects_due(src) or bool(late_missing(src)) or pics_due(src) or stmts_due(src)


def stmts_rank(fin: dict | None) -> tuple[int, int, int]:
    """What a set of statements is worth: how many statements it has, how many of the key lines they carry, how many rows in all (so a re-read never replaces a better set)."""
    fin = fin or {}
    have = [k for k in ("pl", "bs", "cf") if isinstance(fin.get(k), list) and fin.get(k)]
    keys = sum(1 for k in have for need in rp.REQUIRED[k] if any(isinstance(r, dict) and r.get("k") == need for r in fin[k]))
    return len(have), keys, sum(len(fin[k]) for k in have)


def store_pictures(store: Store, slug: str, pics: list[dict], report: Report) -> bool:
    """Replace a company's pictures (the table holds only what the latest document printed)."""
    try:
        store.delete("research_images", {"slug": f"eq.{slug}"})
        if pics:
            store.upsert("research_images", [{"slug": slug, "idx": i, "page": p["page"], "width": p["w"], "height": p["h"], "mime": "image/jpeg",
                                              "caption": f"Offer document, page {p['page']}", "b64": p["b64"]} for i, p in enumerate(pics)], on_conflict="slug,idx")
    except StoreError:
        return False
    if pics:
        report.pics_added += 1
    return True


def refresh_extras(c: Candidate, data: bytes, net: Net, key: str, model: str, store: Store, report: Report, src: dict, fallback: str = "") -> None:
    """Bring one earlier dossier up to date: the objects-of-the-offer block, the deeper sections and the pictures, whichever it lacks. One download, one pass over the document for each missing
    reader, the new blocks merged into the stored ones and nothing else touched."""
    want_obj, want_late, want_pics, want_stmts = objects_due(src), late_missing(src), pics_due(src), stmts_due(src)

    def bump(patch: dict) -> None:
        try:
            store.update("research_dossiers", {"slug": f"eq.{c.slug}"}, {"source": dict(src, **patch)})
        except StoreError:
            pass
    pages = page_texts(data)
    if len(pages) < 5 or sum(len(p) for p in pages) < 5_000:
        report.objects_failed += int(want_obj)
        report.late_failed += int(bool(want_late))
        bump({k: int(src.get(k) or 0) + 1 for k, w in (("objects_try", want_obj), ("late_try", bool(want_late)), ("pics_try", want_pics), ("stmts_try", want_stmts)) if w})
        return
    doc = sc.outline(pages, c.stage, data)
    del pages
    new_blocks: list[dict] = []
    patch: dict = {}
    refused = False
    if want_obj:
        res = sc.scan_objects(c, doc, net, key, model, fallback)
        report.calls += res.calls
        if res.model_refused:
            refused = report.model_refused = True            # a rate limit is not the document's fault: no try is used up
        elif res.block:
            new_blocks.append(res.block)
            patch["objects_v"] = sc.OBJECTS_V
            report.objects_added += 1
        elif res.diag.get("objects") == "no-text":
            patch["objects_v"] = sc.OBJECTS_V                 # the document has no such section: nothing more to ask of it
            report.objects_none += 1
        else:
            patch["objects_try"] = int(src.get("objects_try") or 0) + 1
            patch["objects_why"] = str(res.diag.get("objects_why") or "unknown")[:40]
            report.objects_failed += 1
    stmts_fin: dict | None = None
    stmts_diag: dict = {}
    stmts_read = False
    if want_stmts and not refused:                               # first: a dossier without its balance sheet is worth more than any deeper section
        st = sc.scan_statements(c, doc, net, key, model, fallback)
        report.calls += st.calls
        if st.model_refused:
            refused = report.model_refused = True
        else:
            stmts_fin, stmts_diag = st.fin, st.diag
            stmts_read = bool(st.fin) or stmts_diag.get("statements") == "no-pages" or stmts_diag.get("statements_check") not in (None, "no-answer", "unreadable")
            if stmts_read:
                patch["stmts_v"] = sc.STMTS_V                      # one read per version of the reader: what it could not find, the document does not print
            else:                                                  # the model gave nothing usable: a try is used up, and the dossier is parked after STMTS_TRIES
                patch["stmts_try"] = int(src.get("stmts_try") or 0) + 1
                report.stmts_failed += 1
    if want_late and not refused:
        late = sc.scan_late(c, doc, net, key, model, want_late, fallback)
        report.calls += late.calls
        if late.model_refused:
            refused = report.model_refused = True
        new_blocks += late.blocks
        patch["late"] = sorted(set(src.get("late") or []) | set(late.done))
        if len(late.done) < len(want_late) and not late.model_refused:
            patch["late_try"] = int(src.get("late_try") or 0) + 1
            report.late_failed += 1
        elif late.blocks:
            report.late_added += 1
        if late.model_refused and not late.done:
            patch.pop("late", None)
    if want_pics:
        try:
            pics = sc.pictures(doc)
        except Exception:
            pics = None
        if pics is not None and store_pictures(store, c.slug, pics, report):
            patch["pics_v"] = sc.PICS_V                       # a document with no picture to keep is also finished: it is not read again for pictures
        else:
            patch["pics_try"] = int(src.get("pics_try") or 0) + 1
    if not patch:
        return
    try:
        prior = store.select("research_dossiers", {"select": "research,source,financials,peers,valuation,dossier_tier", "slug": f"eq.{c.slug}"})
    except StoreError:
        report.failed += 1
        return
    if not prior:
        return
    research, old_src = dict(prior[0].get("research") or {}), dict(prior[0].get("source") or src)
    new_src = dict(old_src, **patch)
    if patch.get("objects_v") == sc.OBJECTS_V:
        new_src.pop("objects_try", None)
        new_src.pop("objects_why", None)
    if "late" in patch and len(patch["late"]) == len(sc.LATE):
        new_src.pop("late_try", None)
    if "pics_v" in patch:
        new_src.pop("pics_try", None)
    if "stmts_v" in patch:
        new_src.pop("stmts_try", None)
    values: dict = {"source": new_src}
    if want_stmts and stmts_read:
        fin_old = prior[0].get("financials") or {}
        peers = prior[0].get("peers") or []
        pack = {"slug": c.slug, "name": c.name, "stage": c.stage, "research": research, "peers": peers, "valuation": prior[0].get("valuation") or {}, "financials": stmts_fin or {}}
        trim_pack(pack)
        fin_new = pack["financials"]
        if fin_new and stmts_rank(fin_new) > stmts_rank(fin_old):
            tier, _why = rp.classify({"slug": c.slug, "stage": c.stage, "research": research, "peers": peers, "financials": fin_new})
            values.update(financials=fin_new, dossier_tier=tier)
            kept = {k: v for k, v in (new_src.get("diag") or {}).items() if k not in STMTS_DIAG}
            new_src["diag"] = dict(kept, **{k: v for k, v in stmts_diag.items() if k in STMTS_DIAG})
            new_src["card"] = card_of({"financials": fin_new, "research": research, "peers": peers, "valuation": pack["valuation"]})
            report.stmts_better += 1
        else:
            report.stmts_same += 1
    old_obj = next((b for b in research.get("blocks") or [] if isinstance(b, dict) and b.get("id") == "objects"), None)
    fresh_obj = next((b for b in new_blocks if b.get("id") == "objects"), None)
    if old_obj and fresh_obj and len(old_obj.get("uses") or []) > len(fresh_obj.get("uses") or []) and not sc.offer_doubt(old_obj):
        new_blocks = [b for b in new_blocks if b is not fresh_obj]       # a re-read that lists fewer objects than a sound earlier read never replaces it
    if new_blocks:
        have_ids = {b["id"] for b in new_blocks}
        blocks = [b for b in research.get("blocks") or [] if isinstance(b, dict) and b.get("id") not in have_ids] + new_blocks
        blocks.sort(key=lambda b: sc.ORDER.index(b["id"]) if b.get("id") in sc.ORDER else 99)
        sc.number_blocks(blocks)
        research["blocks"] = blocks
        new_src["card"] = dict(new_src.get("card") or {}, blocks=len(blocks))
        if len(json.dumps(research, ensure_ascii=False).encode("utf-8")) > LIMITS["research"] * 0.9:
            for k in ("objects_try", "late_try"):                 # too large to hold: the dossier keeps what it has, and is not asked again
                new_src[k] = LATE_TRIES
            values = {"source": new_src}
            report.failed += 1
        else:
            values["research"] = research
    try:
        store.update("research_dossiers", {"slug": f"eq.{c.slug}"}, values)
    except StoreError:
        report.failed += 1


PING = {"contents": [{"role": "user", "parts": [{"text": "Reply with the JSON object {}"}]}], "generationConfig": {"maxOutputTokens": 8, "responseMimeType": "application/json"}}


def quota_available(net, key: str, models: list[str]) -> bool:
    """One tiny call per model before the first download: False only when every model says its daily quota is spent. A busy server, a per-minute limit or any other answer
    counts as open, so a bad moment never keeps a good day from being used; the ping costs one request and saves downloading a large PDF for nothing."""
    for m in dict.fromkeys(models):
        try:
            _obj, outcome = sc.call_model(net, key, m, PING, timeout=30)
        except Exception:                                   # a network error here must not stop the run
            return True
        if outcome != "refused":
            return True
        net.refused.discard("generativelanguage.googleapis.com")
        kind, _wait = sc.quota_of((getattr(net, "last", None) or {}).get("note", ""))
        if kind != "day":
            return True
    return False


def reader_available(net, key: str, models: list[str]) -> bool:
    """True when Gemini has quota left, or when it has none today but the second reader (OpenAI) is set up and has calls left, in which case it takes over for the run."""
    if quota_available(net, key, models):
        return True
    if sc.alt_ready():
        sc.ALT["on"] = True
        return True
    return False


def configure_second_reader(env) -> None:
    """Sets up the second reader from the environment: OPENAI_API_KEY (off when empty), OPENAI_MODEL and RESEARCH_OPENAI_MAX_CALLS (the most calls it makes in one run)."""
    key = (env.get("OPENAI_API_KEY") or "").strip()
    model = (env.get("OPENAI_MODEL") or "").strip() or openai_reader.DEFAULT_MODEL
    try:
        cap = max(1, min(600, int(env.get("RESEARCH_OPENAI_MAX_CALLS") or ALT_CALLS)))
    except ValueError:
        cap = ALT_CALLS
    on = bool(key) and bool(openai_reader.MODEL_RE.match(model))
    sc.ALT.update(key=key if on else "", model=model if on else "", left=cap if on else 0, on=False, used=0, why="")


def run(env=None, state_path: str | Path = "data/state.json", net: PdfNet | None = None, store: Store | None = None, today: date | None = None) -> Report:
    env = os.environ if env is None else env
    report = Report()
    key = (env.get("GEMINI_API_KEY") or "").strip()
    store = store or Store.from_env(env)
    model = (env.get("GEMINI_MODEL") or "").strip() or MODEL
    fallback = (env.get("GEMINI_FALLBACK_MODEL") or "").strip() or sc.FALLBACK_MODEL
    if not MODEL_RE.match(fallback):
        fallback = ""
    if not key or store is None or not MODEL_RE.match(model):
        report.configured = False
        return report
    configure_second_reader(env)
    try:
        max_new = max(1, min(CEILING_NEW, int(env.get("RESEARCH_MAX_NEW") or MAX_NEW)))
    except ValueError:
        max_new = MAX_NEW
    max_downloads = max(MAX_DOWNLOADS, 3 * max_new)
    try:
        minutes = max(0, min(CEILING_MINUTES, int(env.get("RESEARCH_BUDGET_MINUTES") or 0)))
    except ValueError:
        minutes = 0
    deadline = time.monotonic() + minutes * 60 if minutes else None   # none = the step's own time limit decides, as in the daily pass
    day = (today or date.today()).isoformat()
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    cands = candidates(state)
    only, skip = hosts(env.get("RESEARCH_ONLY_HOSTS")), hosts(env.get("RESEARCH_SKIP_HOSTS"))
    if only or skip:                 # e.g. the BSE SME site answers only machines in India: GitHub's drain skips it, the runner on a computer in India reads only it
        cands = [c for c in cands if (not only or host_of(c.url) in only) and host_of(c.url) not in skip]
    retry_downloads = str(env.get("RESEARCH_RETRY_DOWNLOADS") or "") == "1"
    report.candidates = len(cands)
    try:
        existing = {r["slug"]: r for r in store.select("research_dossiers", {"select": "slug,source_hash,source"})}
    except StoreError:
        report.failed += 1
        return report
    cands.sort(key=lambda c: 0 if stmts_due(((existing.get(c.slug) or {}).get("source")) or {}) else 1)       # a dossier missing a statement is brought up first (the sort keeps the rest in order)
    net = net or PdfNet()
    opened, pinged, refreshed = 0, False, 0
    try:
        max_objects = max(0, min(CEILING_NEW, int(env.get("RESEARCH_MAX_OBJECTS") or MAX_OBJECTS)))
    except ValueError:
        max_objects = MAX_OBJECTS
    for c in cands:
        if report.dissected >= max_new or opened >= max_downloads or report.model_refused:
            break
        if deadline is not None and time.monotonic() >= deadline:
            report.out_of_time = True
            break
        have = existing.get(c.slug)
        src = (have or {}).get("source") or {}
        if have and src.get("auto") is not True:
            report.curated += 1          # a person published or edited this one: the worker never overwrites it
            continue
        part = src.get("partial") if isinstance(src.get("partial"), dict) else None
        current = src.get("pipeline") == sc.PIPELINE and not (part and int(part.get("n") or 0) < MAX_PARTIAL)
        if have and current and src.get("doc") == c.url and extras_due(src) and refreshed < max_objects and not report.model_refused:
            if not pinged:
                pinged = True
                if not reader_available(net, key, [model, fallback] if fallback else [model]):
                    report.model_refused = report.quota_spent = True
                    break
            opened += 1
            refreshed += 1
            data = net.get_document(c.url)
            if data is None:
                report.objects_failed += int(objects_due(src))
                report.late_failed += int(bool(late_missing(src)))
                continue
            report.downloaded += 1
            try:
                refresh_extras(c, data, net, key, model, store, report, src, fallback)
            except Exception:                       # one odd answer must not end the whole run: count a try, so a document that keeps failing is parked
                report.late_failed += 1
                bumped = dict(src, late_try=int(src.get("late_try") or 0) + 1, objects_try=int(src.get("objects_try") or 0) + 1)
                try:
                    store.update("research_dossiers", {"slug": f"eq.{c.slug}"}, {"source": bumped})
                    existing[c.slug] = {**(have or {}), "source": bumped}
                except StoreError:
                    pass
            del data
            continue
        if have and current and src.get("doc") == c.url and not recheck_due(src, day):
            report.unchanged += 1        # same link, scanned by this pipeline recently: nothing to open (a refiling arrives as a new link)
            continue
        if have and current and src.get("doc") == c.url and isinstance(src.get("bytes"), int) and net.head_length(c.url) == src["bytes"]:
            report.unchanged += 1
            continue
        if parked(src, c, day) and not (retry_downloads and (src.get("attempts") or {}).get("why") == "download"):
            report.parked += 1
            continue
        if not opened and not pinged:
            pinged = True
            if not reader_available(net, key, [model, fallback] if fallback else [model]):
                report.model_refused = report.quota_spent = True
                break
        opened += 1
        data = net.get_document(c.url)
        if data is None:
            report.unreadable += 1
            last = getattr(net, "last", None) or {}
            keep = note_attempt(store, c, have, src, "download", day, str(last.get("error") or last.get("status") or ""))
            if keep is not None:
                existing[c.slug] = {"slug": c.slug, "source_hash": (have or {}).get("source_hash"), "source": keep}
            continue
        report.downloaded += 1
        digest = hashlib.sha256(data).hexdigest()
        if have and current and have.get("source_hash") == digest:
            report.unchanged += 1
            continue
        before = (report.unreadable, report.failed)
        try:
            alt_before = sc.ALT["used"]
            done = process(c, data, net, key, model, store, report, fallback)
        except Exception:                           # one odd model answer used to end the whole batch (13 Dec run); now it counts as a failed read and the run goes on
            report.failed += 1
            done = None
        size = len(data)
        del data
        if not done:
            if not report.model_refused:       # a rate limit is not the document's fault
                why = "unreadable" if report.unreadable > before[0] else "failed"
                keep = note_attempt(store, c, have, src, why, day)
                if keep is not None:
                    existing[c.slug] = {"slug": c.slug, "source_hash": (have or {}).get("source_hash"), "source": keep}
            continue
        row = row_for(done["pack"], digest, size, done["pages"], model if sc.ALT["used"] == alt_before else f"{model} + {sc.ALT['model']}", done["tier"])
        missed = [k for k in CORE_PASSES if (done["pack"]["source"].get("diag") or {}).get(k) in ("failed", "unreadable", "skipped", "refused")]
        if (done["pack"]["source"].get("diag") or {}).get("objects") in ("failed", "unreadable", "skipped", "refused"):
            row["source"].pop("objects_v", None)     # the pass did not answer: the cheap catch-up asks for just this block next run
        if missed:                                  # the model could not answer some passes: say so, and read this document again next run (a few times at most)
            row["source"]["partial"] = {"passes": missed, "n": (int(part.get("n") or 0) if part else 0) + 1}
        old_fin = old_research = None
        if have:
            try:
                prior = store.select("research_dossiers", {"select": "financials,research", "slug": f"eq.{c.slug}"})
            except StoreError:
                prior = []
            if prior:
                old_fin, old_research = prior[0].get("financials"), prior[0].get("research")
            if old_research is not None and src.get("pipeline") == sc.PIPELINE and poorer(richness(row["research"], row["financials"]), richness(old_research, old_fin)):
                # an addendum or a thin re-read: keep the richer scan, only record that this version was seen
                keep = dict(src)
                if part:
                    keep["partial"] = dict(part, n=int(part.get("n") or 0) + 1)
                vs = list(keep.get("versions") or [])
                vs.append({"stage": c.stage, "date": c.filed_on, "sha": digest[:12], "bytes": size, "scanned": day, "periods": [], "blocks": 0, "kept_earlier_scan": True})
                keep["versions"] = vs[-MAX_VERSIONS:]
                try:
                    store.update("research_dossiers", {"slug": f"eq.{c.slug}"}, {"source": keep})
                except StoreError:
                    report.failed += 1
                    continue
                report.kept += 1
                continue
        row = with_history(row, have, digest, size, c, day, old_fin, old_research)
        if not fits(row):
            report.failed += 1
            continue
        try:
            store.upsert("research_dossiers", [row], on_conflict="slug")
        except StoreError:
            report.failed += 1
            continue
        store_pictures(store, c.slug, done.get("pics") or [], report)
        report.dissected += 1
        if done["tier"] == "COMPLETE_DOSSIER":
            report.complete += 1
        else:
            report.dissection += 1
        existing[c.slug] = {"slug": c.slug, "source_hash": digest, "source": row["source"]}
    return report


def main(argv: list[str] | None = None) -> int:
    try:
        report = run()
    except StoreConfigError as e:
        print(f"research worker: {e}")
        return 0
    print(report.line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
