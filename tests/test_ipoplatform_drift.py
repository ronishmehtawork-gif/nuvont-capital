"""The IPO Platform feed when the site restyles its cards (radar/sources/ipoplatform.py): the layout-free reader, the page's own total as a
check, and a loud failure instead of a silent empty list. Every company, link and date is invented."""
from __future__ import annotations

from radar.sources import ipoplatform as ip

BSE = "https://www.bsesme.com/download/323118/SME_IPO%20InPrinciple/DRHP_Demo_16112026.zip"
EMERGE = "https://nsearchives.nseindia.com/emerge/corporates/content/Final_DRHP_Demo.zip"
MAIN = "https://nsearchives.nseindia.com/corporate/AD_IPO_7991.zip"
BASE = "https://www.ipoplatform.com/ipo/drhp-filed-sme-ipos"


def new_card(name, date, doc, status, n=1, title=False):
    link = f'<a href="/ipo/{name.lower().replace(" ", "-")}/{n}" ' + (f'title="{name}"' if title else "") + f"><span>{name}</span><small>Noida</small></a>"
    return f"""<article class="x9"><header>{link}</header><dl><dt>Date of DRHP</dt><dd>{date}</dd><dt>Revenue*</dt><dd>12.5</dd></dl>
      <p>Merchant Bankers: Alpha Capital Private Limited, Beta Advisors Private Limited</p>
      <a class="go" href="{doc}">Read DRHP</a><a class="st" href="/ipo/{n}">DRHP {status}</a></article>"""


def page(*cards, total=None):
    head = f"<h1>DRHP filed SME IPOs</h1><p>Total : {total}</p>" if total else ""
    return "<html><body>" + head + "".join(cards) + "</body></html>"


class Fetch:
    def __init__(self, html):
        self.html = html

    def get(self, name, url):
        from radar.http import FetchResult
        return FetchResult(True, 200, self.html)


def test_a_restyled_page_with_no_known_class_names_is_still_read():
    html = page(new_card("Demo One Limited", "16 Nov 2026", BSE, "Under Process", 1), new_card("Demo Two Limited", "06 Nov 2026", EMERGE, "Approved", 2), total=2)
    recs = ip.parse_loose(html, "sme", BASE)
    assert {(r.company, r.event) for r in recs} == {("Demo One Limited", "drhp_filed"), ("Demo Two Limited", "drhp_filed"), ("Demo Two Limited", "approval")}
    one = next(r for r in recs if r.company == "Demo One Limited")
    assert (one.filed_on, one.exchange, one.segment, one.doc_url) == ("2026-11-16", "BSE SME", "sme", BSE)
    assert one.url == "https://www.ipoplatform.com/ipo/demo-one-limited/1" and one.info["bankers"] == "Alpha Capital Private Limited, Beta Advisors Private Limited"
    two = next(r for r in recs if r.company == "Demo Two Limited")
    assert two.exchange == "NSE Emerge" and two.segment == "sme"


def test_the_company_name_comes_from_the_title_when_there_is_one_and_the_link_otherwise():
    for title in (True, False):
        recs = ip.parse_loose(page(new_card("Demo Three Limited", "01 Dec 2026", BSE, "Under Process", 3, title=title)), "sme", BASE)
        assert [r.company for r in recs] == ["Demo Three Limited"]


def test_the_page_total_decides_when_the_first_reader_finds_too_little():
    old = '<div class="item"><div class="company-name"><a href="/ipo/old-co/9" title="Old Co Limited"><h4>Old Co Limited</h4></a></div><div class="company-info"><span>Date of DRHP:</span><b>01 Nov 2026</b></div><a href="' + BSE + '">Read DRHP</a></div>'
    html = page(old, *[new_card(f"Demo {i} Limited", "16 Nov 2026", BSE, "Under Process", 10 + i) for i in range(4)], total=5)
    recs, declared, how = ip.parse_page(html, "sme", BASE)
    assert declared == 5 and how == "text" and len({r.company for r in recs if r.event == "drhp_filed"}) == 5


def test_the_first_reader_is_kept_when_it_reads_the_page_in_full():
    recs, declared, how = ip.parse_page(page(new_card("Demo A Limited", "16 Nov 2026", BSE, "Under Process", 1), total=1), "sme", BASE)
    assert how == "text" or how == "cards"
    assert {r.company for r in recs} == {"Demo A Limited"}


def test_a_bse_sme_file_host_gives_the_exchange_even_when_the_card_does_not_say():
    assert ip._exchange("", BSE) == ("BSE SME", True)
    assert ip._exchange("", EMERGE) == ("NSE Emerge", True)
    assert ip._exchange("", MAIN) == ("NSE", False)
    assert ip._exchange("BSE SME", "") == ("BSE SME", True)


def test_a_page_that_answers_but_cannot_be_read_is_a_failure_that_names_the_layout_not_the_content():
    html = '<html><body><div class="wrap"><section class="zz"><a class="btn go" href="' + BSE + '">Read DRHP</a><p>Secret Company Limited</p></section></div></body></html>'
    res = ip.fetch(Fetch(html))
    assert res.ok is False and not res.records
    assert "nothing parsed" in res.note and "a.btn.go" in res.note and "section.zz" in res.note
    assert "Secret" not in res.note and "bsesme" not in res.note


def test_a_page_with_no_link_at_all_says_so():
    res = ip.fetch(Fetch("<html><body><p>Maintenance</p></body></html>"))
    assert res.ok is False and "no Read DRHP link" in res.note


def test_a_partly_read_page_is_reported_so_the_shortfall_is_visible():
    cards = [new_card("Demo Only Limited", "16 Nov 2026", BSE, "Under Process", 1)]
    res = ip.fetch(Fetch(page(*cards, total=40)))
    assert res.ok and "only 1 of the 40" in res.note
