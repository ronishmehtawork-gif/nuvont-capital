from datetime import datetime

from radar import run as radar_run
from radar import state as st
from radar.documents import find_pdf_links
from radar.http import FetchResult
from radar.models import Record, SourceResult

BASE = "https://www.sebi.gov.in/filings/public-issues/nov-2026/il-jin-electronics-india-limited-drhp_105795.html"
# Same shape as the real SEBI page: the abridged prospectus link sits in the heading, the main attachment
# is wrapped in SEBI's viewer, and that link's text has raw HTML (escaped) from the page title inside it.
PAGE = """
<html><body><h1><a href="https://www.sebi.gov.in/sebi_data/commondocs/nov-2026/IL%20JIN%20ELECTRONICS%20(INDIA)%20LIMITED_p.pdf">IL JIN ELECTRONICS (INDIA) LIMITED - Draft Abridged Prospectus</a></h1>
<div class="cover"><a href="../../../web/?file=https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1794907751564.pdf">IL JIN ELECTRONICS (INDIA) LIMITED - DRHP &lt;br&gt;&lt;a href='https://www.sebi.gov.in/sebi_data/commondocs/nov-2026/IL%20JIN_p.pdf' style=color:#000000&gt;IL JIN ELECTRO</a></div>
<a href="/about-sebi.html">About SEBI</a>
<a href="https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1794907751564.pdf">same file again</a>
</body></html>
"""


def test_finds_direct_pdfs_and_unwraps_the_viewer_link():
    docs = find_pdf_links(PAGE, BASE)
    assert [d["url"] for d in docs] == [
        "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1794907751564.pdf",
        "https://www.sebi.gov.in/sebi_data/commondocs/nov-2026/IL%20JIN%20ELECTRONICS%20(INDIA)%20LIMITED_p.pdf",
    ]
    # each file is named by its own link text, so the two never share a label
    assert [d["label"] for d in docs] == ["DRHP (PDF)", "Draft Abridged Prospectus (PDF)"]


def test_page_without_pdfs_gives_nothing():
    assert find_pdf_links("<a href='/x.html'>x</a>", BASE) == []


class FakeFetcher:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def get(self, name, url):
        self.calls.append(url)
        return FetchResult(self.ok, 200 if self.ok else None, PAGE if self.ok else "", "" if self.ok else "boom")


def _run(fetcher):
    state = st.empty_state()
    state["started"] = True
    state["health"]["sebi"] = {"failures": 0, "down_alerted": False, "empty_streak": 0,
                               "ever_parsed": True, "last_ok": "", "last_note": ""}
    rec = Record("sebi", "GAMP Services Limited", "drhp_filed", "mainboard", "SEBI", BASE, filed_on="2026-10-21")
    now = datetime(2026, 11, 23, 12, 0, tzinfo=radar_run.IST)
    radar_run.run_once([("sebi", lambda f: SourceResult("sebi", True, [rec], ""))], fetcher, state, now,
                       {"sme", "unknown", "mainboard"})
    return state


def test_run_fetches_the_filing_page_once_and_adds_links():
    f = FakeFetcher()
    state = _run(f)
    assert f.calls == [BASE]
    entry = state["seen"]["gamp services|drhp_filed"]
    assert entry["alerted"] and entry["sebi_checked"]
    assert [d["label"] for d in entry["documents"]] == ["DRHP (PDF)", "Draft Abridged Prospectus (PDF)"]


def test_run_still_flags_the_filing_when_its_page_cannot_be_read():
    state = _run(FakeFetcher(ok=False))
    entry = state["seen"]["gamp services|drhp_filed"]
    assert entry["alerted"] and not entry.get("documents") and not entry.get("sebi_checked")  # tried again next run


def test_label_copes_with_odd_spacing_in_sebi_titles():
    from radar.documents import _doc_label

    u = "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1.pdf"
    assert _doc_label(u, "Sagar Defence Engineering Limited -UDRHP- I") == "UDRHP-I (PDF)"
    assert _doc_label(u, "Alpha - Beta Limited - Addendum to DRHP") == "Addendum to DRHP (PDF)"
    assert _doc_label(u, "") == "Draft offer document (PDF)"
    assert _doc_label("https://www.sebi.gov.in/sebi_data/commondocs/x.pdf", "") == "Document (PDF)"
