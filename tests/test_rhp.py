"""RHPs sit on their own SEBI list ('Red Herring Documents filed with ROC'). They reach the site, with their PDF, and
never go to the Telegram channel."""
from datetime import datetime

from radar import run as radar_run
from radar import state as st
from radar.http import FetchResult
from radar.models import ALERT_EVENTS, RHP_EVENTS, Record, SourceResult
from radar.site import build_companies
from radar.sources import all_sources, sebi_rhp

SEBI_INDEX = (
    '<a href="/sebiweb/x?smid=10">Draft Offer Documents filed with SEBI</a>'
    '<a href="/sebiweb/x?smid=11">Red Herring Documents filed with ROC</a>'
)
# Titles copied from the live list, plus a notice, a draft and a repeat that must not become RHP rows.
SEBI_LIST = """
<table>
 <tr><td>Nov 30, 2026</td><td><a href="/filings/public-issues/nov-2026/tmc-transformers-india-limited-rhp_103902.html">TMC TRANSFORMERS (INDIA) LIMITED - RHP</a></td></tr>
 <tr><td>Nov 28, 2026</td><td><a href="/filings/public-issues/nov-2026/integris-medtech-limited-rhp_98912.html">Integris Medtech Limited - RHP</a></td></tr>
 <tr><td>Nov 12, 2026</td><td><a href="/filings/public-issues/nov-2026/crystal-crop-protection-limited-rhp_105734.html">Crystal Crop Protection Limited– RHP</a></td></tr>
 <tr><td>Oct 26, 2026</td><td><a href="/filings/public-issues/oct-2026/sfc-environmental-technologies-ltd-addendum-to-rhp_105430.html">SFC Environmental Technologies Ltd. - Addendum to RHP</a></td></tr>
 <tr><td>Oct 26, 2026</td><td><a href="/filings/public-issues/oct-2026/bls-polymers-limited-addendum-to-rhp-and-price-band_105419.html">BLS Polymers Limited - Addendum to RHP and Price Band</a></td></tr>
 <tr><td>Oct 20, 2026</td><td><a href="/filings/public-issues/oct-2026/hunger-pangs-limited-drhp_100.html">Hunger Pangs Limited - DRHP</a></td></tr>
 <tr><td>Oct 20, 2026</td><td><a href="/filings/public-issues/oct-2026/draft-rhp_101.html">Draft Co Limited - Draft Red Herring Prospectus</a></td></tr>
 <tr><td>Oct 19, 2026</td><td><a href="/filings/public-issues/oct-2026/notice_102.html">INTELLIUS RECODE LIMITED - Notice to Investors</a></td></tr>
 <tr><td>Nov 30, 2026</td><td><a href="/filings/public-issues/nov-2026/tmc-transformers-india-limited-rhp_103902.html">TMC TRANSFORMERS (INDIA) LIMITED - RHP</a></td></tr>
 <tr><td><a href="/filings/public-issues.html">Public Issues</a></td></tr>
</table>"""
RHP_URL = "https://www.sebi.gov.in/filings/public-issues/nov-2026/tmc-transformers-india-limited-rhp_103902.html"
# Same shape as the real SEBI page: an abridged prospectus in the heading and the main file in SEBI's viewer.
PAGE = """
<h1><a href="https://www.sebi.gov.in/sebi_data/commondocs/nov-2026/TMC_p.pdf">TMC TRANSFORMERS (INDIA) LIMITED - Abridged Prospectus</a></h1>
<div><a href="../../../web/?file=https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1795000000001.pdf">TMC TRANSFORMERS (INDIA) LIMITED - RHP</a></div>"""
IST = radar_run.IST
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=IST)
SEGS = {"sme", "unknown", "mainboard"}


def test_finds_the_rhp_list_not_the_draft_list():
    assert sebi_rhp.find_listing_url(SEBI_INDEX) == "https://www.sebi.gov.in/sebiweb/x?smid=11"


def test_reads_rhps_and_their_addenda_but_nothing_else():
    recs = sebi_rhp.parse_listing(SEBI_LIST)
    assert [(r.company, r.event, r.filed_on) for r in recs] == [
        ("TMC TRANSFORMERS (INDIA) LIMITED", "rhp_filed", "2026-11-30"),
        ("Integris Medtech Limited", "rhp_filed", "2026-11-28"),
        ("Crystal Crop Protection Limited", "rhp_filed", "2026-11-12"),
        ("SFC Environmental Technologies Ltd.", "rhp_addendum", "2026-10-26"),
        ("BLS Polymers Limited", "rhp_addendum", "2026-10-26"),
    ]  # the DRHP, the draft prospectus, the notice and the repeated link are all left out
    assert all(r.official and r.segment == "mainboard" and r.exchange == "SEBI" for r in recs)


def test_rhp_events_are_site_only():
    assert not (RHP_EVENTS & ALERT_EVENTS)
    assert any(n == "sebi_rhp" for n, _ in all_sources())


def test_a_failing_list_is_reported_not_raised():
    class Down:
        def get(self, name, url):
            return FetchResult(False, 503, "", "HTTP 503")

    res = sebi_rhp.fetch(Down())
    assert not res.ok and res.records == [] and "503" in res.note


class Pages:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def get(self, name, url):
        self.calls.append(url)
        return FetchResult(self.ok, 200 if self.ok else None, PAGE if self.ok else "", "" if self.ok else "boom")


class Quiet:
    enabled = True

    def __init__(self):
        self.channel, self.admin = [], []

    def send_channel(self, text, reply_to=None):
        self.channel.append(text)
        return len(self.channel)

    def send_admin(self, text):
        self.admin.append(text)


def rhp_rec(company="TMC Transformers (India) Limited", event="rhp_filed", url=RHP_URL, filed_on="2026-11-30"):
    return Record("sebi_rhp", company, event, "mainboard", "SEBI", url, filed_on=filed_on)


def run(records, fetcher, state=None, tg=None, known=True):
    state = state or st.empty_state()
    state["started"] = True
    if known:  # the source has been seen working before, so this is not its silent first batch
        state["health"]["sebi_rhp"] = {"failures": 0, "down_alerted": False, "empty_streak": 0,
                                       "ever_parsed": True, "last_ok": "", "last_note": ""}
    tg = tg or Quiet()
    radar_run.run_once([("sebi_rhp", lambda f: SourceResult("sebi_rhp", True, list(records), ""))], fetcher, tg, state, NOW, SEGS)
    return state, tg


def test_new_rhp_is_recorded_with_its_pdf_and_never_alerted():
    f = Pages()
    state, tg = run([rhp_rec()], f)
    entry = state["seen"]["tmc transformers india|rhp_filed"]
    assert tg.channel == [] and not entry["alerted"]
    assert f.calls == [RHP_URL]
    assert [(d["label"], d["url"].rsplit("/", 1)[-1]) for d in entry["documents"]] == [
        ("RHP (PDF)", "1795000000001.pdf"), ("Abridged Prospectus (PDF)", "TMC_p.pdf")]  # the abridged file keeps its own name
    assert entry["official_url"] == RHP_URL and entry["sebi_checked"]


def test_filing_page_is_read_once_and_retried_only_when_it_failed():
    state, _ = run([rhp_rec()], Pages(ok=False))
    assert not state["seen"]["tmc transformers india|rhp_filed"].get("sebi_checked")
    again = Pages()
    run([rhp_rec()], again, state)
    assert again.calls == [RHP_URL]
    later = Pages()
    run([rhp_rec()], later, state)
    assert later.calls == []


def test_only_a_few_filing_pages_are_read_per_run_newest_first():
    recs = [rhp_rec(f"Firm {i} Limited", url=f"https://www.sebi.gov.in/filings/public-issues/nov-2026/firm-{i}-rhp_{i}.html",
                    filed_on=f"2026-11-{i:02d}") for i in range(1, 16)]
    f = Pages()
    state, _ = run(recs, f)
    assert len(f.calls) == radar_run.RHP_DOC_FETCHES == 12
    assert f.calls[0].endswith("firm-15-rhp_15.html") and not any("firm-1-rhp_1.html" in c for c in f.calls)
    rest = Pages()
    run(recs, rest, state)
    assert len(rest.calls) == 3  # the three oldest wait for the next run


def test_first_ever_batch_is_a_silent_baseline_with_no_new_tag():
    state, tg = run([rhp_rec()], Pages(), known=False)
    assert tg.channel == [] and state["seen"]["tmc transformers india|rhp_filed"]["baseline"]
    note = next(m for m in tg.admin if "Baseline saved" in m)
    assert "SEBI (RHP)" in note


def test_every_addendum_to_the_rhp_keeps_its_own_page_and_pdf():
    base = "https://www.sebi.gov.in/filings/public-issues/"
    first = rhp_rec(event="rhp_addendum", url=base + "nov-2026/tmc-addendum-to-rhp_103950.html", filed_on="2026-11-30")
    second = rhp_rec(event="rhp_addendum", url=base + "dec-2026/tmc-addendum-2-to-rhp_103999.html", filed_on="2026-12-01")
    state, _ = run([rhp_rec(), first], Pages())
    f = Pages()
    run([rhp_rec(), first, second], f, state)
    assert set(state["seen"]) == {"tmc transformers india|rhp_filed", "tmc transformers india|rhp_addendum",
                                  "tmc transformers india|rhp_addendum|103999"}
    assert f.calls == [second.url]  # only the new page is read; the others were already read


def test_site_row_gets_rhp_status_its_pdf_first_and_the_new_date():
    state = {"seen": {
        "tmc transformers india|drhp_filed": {
            "company": "Tmc Transformers India Limited", "event": "drhp_filed", "segment": "mainboard", "exchange": "SEBI",
            "filed_on": "2026-06-29", "first_seen": "2026-06-29T10:00:00+05:30", "sources": {}, "official_url": "",
            "documents": [{"label": "DRHP (PDF)", "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2026/1.pdf"}],
            "info": {}, "alerted": True, "baseline": False},
        "tmc transformers india|approval": {
            "company": "Tmc Transformers India Limited", "event": "approval", "segment": "mainboard", "exchange": "NSE",
            "filed_on": "", "first_seen": "2026-09-01T10:00:00+05:30", "sources": {}, "official_url": "", "documents": [],
            "info": {}, "alerted": False, "baseline": False},
        "tmc transformers india|rhp_filed": {
            "company": "TMC TRANSFORMERS (INDIA) LIMITED", "event": "rhp_filed", "segment": "mainboard", "exchange": "SEBI",
            "filed_on": "2026-11-30", "first_seen": "2026-12-01T10:00:00+05:30", "sources": {"sebi_rhp": RHP_URL},
            "official_url": RHP_URL, "alerted": False, "baseline": False, "info": {},
            "documents": [{"label": "Abridged Prospectus (PDF)", "url": "https://www.sebi.gov.in/sebi_data/commondocs/nov-2026/TMC_p.pdf"},
                          {"label": "RHP (PDF)", "url": "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1795000000001.pdf"}]},
        "tmc transformers india|rhp_addendum|103999": {
            "company": "TMC TRANSFORMERS (INDIA) LIMITED", "event": "rhp_addendum", "segment": "mainboard", "exchange": "SEBI",
            "filed_on": "2026-12-01", "first_seen": "2026-12-01T11:00:00+05:30", "sources": {}, "official_url": "", "info": {},
            "alerted": False, "baseline": False,
            "documents": [{"label": "RHP addendum (PDF)", "url": "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/2.pdf"}]},
    }}
    rows = build_companies(state)
    assert len(rows) == 1
    row = rows[0]
    assert row["st"] == ["filed", "approved", "rhp"] and row["d"] == "2026-12-01" and row["x"] == "NSE"  # SEBI is where an RHP was found, never the exchange
    assert [d[0] for d in row["docs"]] == ["RHP (PDF)", "RHP addendum (PDF)", "DRHP (PDF)", "Abridged prospectus (PDF)"]
