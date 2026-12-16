"""An SME issue whose RHP sits on a host GitHub can read (bseindia.com) gets that link, found through Chittorgarh's IPO page for it, so the
research worker can start on it without the BSE SME site, which never answers GitHub's servers. Only exchange and SEBI hosts are kept."""
from datetime import datetime, timedelta

from radar import chittorgarh_rhp as ch
from radar import research_worker as rw
from radar.http import FetchResult
from radar.site import build_companies

IST = datetime.now().astimezone().tzinfo
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=IST)
PAP_ZIP = "https://www.bseindia.com/downloads/ipo/Paptech_RHP&GID_151220260939.zip"
HOME = """
<a href="/ipo/paptech-corp-ipo/3250/">Paptech Corp</a> <a href="https://www.chittorgarh.com/ipo/meta-tech-ventures-ipo/3209/">Meta Tech</a>
<a href="/ipo/apar-advertisers-ipo/3196/">Apar</a> <a href="/ipo/oyo-ipo/1/">Oyo</a> <a href="/report/ipo-prospectus/20/">a report</a>
<a href="https://example.com/ipo/paptech-corp-ipo/9/">elsewhere</a>"""
# the real shape: a sentence with the document named by one link
PAPTECH = f'<p>Refer to Paptech Corp IPO <a href="{PAP_ZIP.replace("&", "&amp;")}" target="_blank" title="Paptech Corp IPO RHP"> RHP <i class="fa"></i></a> for detailed Information.</p>'
META = '<p>Refer to Meta Tech IPO <a href="https://www.bsesme.com/download/367627/SME_IPO%20InPrinciple/IP_2_DP_MetaTech_BSE_30072026_20260731011811.pdf">DRHP</a>.</p>'
APAR = '<p>Refer to <a href="https://www.aparadvertisers.com/files/RHP-AAL-12122026.pdf">RHP</a> and <a href="https://www.bseindia.com/x/abridged.pdf">Abridged Prospectus</a>.</p>'


class Fake:
    def __init__(self, pages=None):
        self.pages, self.calls = pages or {}, []

    def get(self, name, url):
        self.calls.append(url)
        t = self.pages.get(url)
        return FetchResult(t is not None, 200 if t is not None else 404, t or "", "" if t is not None else "HTTP 404")


def _entry(name, event="drhp_filed", seg="sme", filed="2026-09-02", **kw):
    return {"company": name, "event": event, "segment": seg, "exchange": "BSE SME", "filed_on": filed, "first_seen": "2026-09-03T10:00:00+05:30", "sources": {"ipoplatform": "https://www.ipoplatform.com/x"},
            "official_url": "", "alerted": False, "baseline": True, "info": {"sector": "Paper"}, "documents": [{"label": "DRHP (ZIP)", "url": "https://www.bsesme.com/download/1/SME_IPO%20InPrinciple/a.zip"}], **kw}


def _state():
    return {"seen": {"detailed review paptech corp|drhp_filed": _entry("Detailed Review Paptech Corp Limited"), "meta tech ventures|drhp_filed": _entry("Meta Tech Ventures Limited"),
                     "apar advertisers|drhp_filed": _entry("Apar Advertisers Limited"), "some mainboard|drhp_filed": _entry("Some Mainboard Limited", seg="mainboard")}}


def _pages():
    return {ch.HOME: HOME, "https://www.chittorgarh.com/ipo/paptech-corp-ipo/3250/": PAPTECH, "https://www.chittorgarh.com/ipo/meta-tech-ventures-ipo/3209/": META,
            "https://www.chittorgarh.com/ipo/apar-advertisers-ipo/3196/": APAR}


def test_ipo_pages_are_read_from_chittorgarhs_own_links_only():
    pages = ch.ipo_pages(HOME)
    assert pages == {"paptech corp": "https://www.chittorgarh.com/ipo/paptech-corp-ipo/3250/", "meta tech ventures": "https://www.chittorgarh.com/ipo/meta-tech-ventures-ipo/3209/",
                     "apar advertisers": "https://www.chittorgarh.com/ipo/apar-advertisers-ipo/3196/", "oyo": "https://www.chittorgarh.com/ipo/oyo-ipo/1/"}
    assert ch.name_key("Detailed Review Paptech Corp Limited") == ch.name_key("PAPTECH CORP LTD.") == "paptech corp"


def test_only_an_rhp_on_a_trusted_exchange_host_is_kept():
    assert ch.rhp_documents(PAPTECH, "https://x/") == [{"label": "RHP (ZIP)", "url": PAP_ZIP}]
    assert ch.rhp_documents(META, "https://x/") == [], "a draft is not an RHP"
    assert ch.rhp_documents(APAR, "https://x/") == [], "a company's own site is never followed, and an abridged prospectus is not the RHP"
    assert ch.rhp_documents('<a href="http://www.bseindia.com/a.pdf">RHP</a><a href="https://www.bseindia.com/page.html">RHP</a>', "https://x/") == []


def test_an_rhp_entry_is_added_for_the_company_that_has_one_and_for_no_other():
    state, f = _state(), Fake(_pages())
    assert ch.attach_rhps(state, f, NOW) == 1
    e = state["seen"]["detailed review paptech corp|rhp_filed"]
    assert e["event"] == "rhp_filed" and e["segment"] == "sme" and e["exchange"] == "BSE SME" and e["alerted"] is False and e["baseline"] is True
    assert e["documents"] == [{"label": "RHP (ZIP)", "url": PAP_ZIP}] and e["sources"] == {"chittorgarh": "https://www.chittorgarh.com/ipo/paptech-corp-ipo/3250/"}
    assert e["filed_on"] == "2026-12-16" and e["info"] == {"sector": "Paper"} and e["official_url"] == ""
    assert [k for k in state["seen"] if k.endswith("|rhp_filed")] == ["detailed review paptech corp|rhp_filed"], "not Meta Tech (draft only), Apar (company site) or the mainboard company"
    assert [c for c in f.calls if "/ipo/" not in c] == [ch.HOME] and len([c for c in f.calls if "/ipo/" in c]) == 3, "the front page once, then only the pages of SME companies on it"


def test_the_worker_then_prefers_the_rhp_and_the_filings_page_shows_it():
    state = _state()
    ch.attach_rhps(state, Fake(_pages()), NOW)
    cand = {c.slug: c for c in rw.candidates(state)}
    assert cand["paptech-corp-limited"].stage == "RHP" and cand["paptech-corp-limited"].url == PAP_ZIP, "an RHP beats the blocked BSE SME draft"
    assert cand["meta-tech-ventures-limited"].stage == "DRHP"
    row = next(r for r in build_companies(state) if "Paptech" in r["n"])
    assert "rhp" in row["st"] and row["docs"][0][0].startswith("RHP"), row["docs"]
    assert any(d[1] == PAP_ZIP for d in row["docs"]) and sum("Paptech" in r["n"] for r in build_companies(state)) == 1, "one row for the company"


def test_pages_are_not_read_again_too_soon_and_are_retried_later():
    state, f = _state(), Fake(_pages())
    ch.attach_rhps(state, f, NOW)
    n = len(f.calls)
    assert ch.attach_rhps(state, f, NOW + timedelta(minutes=10)) == 0 and len(f.calls) == n, "the front page waits half an hour"
    assert ch.attach_rhps(state, f, NOW + timedelta(minutes=40)) == 0 and len(f.calls) == n, "Meta Tech and Apar were looked at less than 3 hours ago and Paptech has its RHP, so nothing is due and nothing is fetched"
    f.pages["https://www.chittorgarh.com/ipo/meta-tech-ventures-ipo/3209/"] = '<a href="https://www.bseindia.com/downloads/ipo/Meta_RHP.zip">RHP</a>'
    assert ch.attach_rhps(state, f, NOW + timedelta(hours=4)) == 1 and "meta tech ventures|rhp_filed" in state["seen"]


def test_a_run_is_capped_and_a_failure_changes_nothing():
    state, f = _state(), Fake(_pages())
    assert ch.attach_rhps(state, f, NOW, limit=1) == 1 and len([c for c in f.calls if "/ipo/" in c]) == 1
    down = _state()
    assert ch.attach_rhps(down, Fake({}), NOW) == 0 and not any(k.endswith("|rhp_filed") for k in down["seen"])
    assert ch.attach_rhps({"seen": {}}, Fake(_pages()), NOW) == 0, "nothing to look for, nothing fetched"
