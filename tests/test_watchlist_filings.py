"""Exchange announcements (NSE API, Screener list) and the Screener company page for the Team Watchlist."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from radar import watchlist_filings as wf
from radar import watchlist_net as wn
from tests.watchlist_fakes import FakeResp, FakeWeb

IST = wf.IST
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=IST)


# ---------------------------------------------------------------------------------------------------- links ----

@pytest.mark.parametrize("raw,want", [
    ("https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=abc.pdf", "https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=abc.pdf"),
    ("http://www.bseindia.com/xml-data/corpfiling/AttachLive/x.pdf", "https://www.bseindia.com/xml-data/corpfiling/AttachLive/x.pdf"),
    ("http://nsearchives.nseindia.com/corporate/x.pdf", "https://nsearchives.nseindia.com/corporate/x.pdf"),
    ("//nsearchives.nseindia.in/corporate/x.pdf", "https://nsearchives.nseindia.in/corporate/x.pdf"),
    ("https://NSEARCHIVES.NSEINDIA.COM/a.pdf#page=2", "https://nsearchives.nseindia.com/a.pdf"),
    ("https://nseindia.com:443/a.pdf", "https://nseindia.com/a.pdf"),
    ("https://bseindia.com?x=1", "https://bseindia.com/?x=1"),
    ("https://evilbseindia.com/a.pdf", None),
    ("https://www.bseindia.com.evil.com/a.pdf", None),
    ("https://www.bseindia.com@evil.com/a.pdf", None),
    ("https://user:pw@www.bseindia.com/a.pdf", None),
    ("https://www.bseindia.com:8443/a.pdf", None),
    ("https://example.com/www.bseindia.com/a.pdf", None),
    ("javascript:alert(1)", None), ("ftp://www.bseindia.com/a.pdf", None), ("data:text/html,x", None),
    ("https://www.bseindia.com/a b.pdf", None), ("https://www.bseindia.com/a\n.pdf", None), ("https://www.bseindia.com/é.pdf", None),
    ("https://www.bseindia.com/" + "a" * 500, None), ("", None), (None, None), ("relative/path.pdf", None),
])
def test_normalize_pdf_url(raw, want):
    assert wf.normalize_pdf_url(raw) == want


def test_every_accepted_link_passes_the_database_rule():
    import re
    sql_rule = re.compile(r"^https://([a-z0-9-]+\.)*(bseindia\.com|nseindia\.com|nseindia\.in)(/[^\s<>\"']*)?$")
    for raw in ("http://www.bseindia.com/x.pdf", "//nsearchives.nseindia.in/x.pdf", "https://NSEARCHIVES.NSEINDIA.COM/a.pdf#f", "https://bseindia.com?x=1"):
        u = wf.normalize_pdf_url(raw)
        assert u and sql_rule.match(u), (raw, u)


def test_clean_text_strips_markup_controls_and_length():
    assert wf.clean_text("<b>Board</b> meeting &amp; results​\x07  today ", 100) == "Board meeting & results today"
    assert wf.clean_text("x" * 50, 10) == "x" * 9 + "…"
    assert wf.clean_text(None, 10) == ""


def test_to_crore():
    assert wf.to_crore(1805000.0, "₹ 18,05,000 Cr.") == 1805000.0
    assert wf.to_crore(250.0, "₹ 250 lakh") == 2.5
    assert wf.to_crore(5000.0, "₹ 5,000 thousand") == 0.5
    assert wf.to_crore(12.0, "") == 12.0


# --------------------------------------------------------------------------------------------------------- NSE ----

def nse_row(sym="RELIANCE", seq="1", when="2026-12-01 13:45:12", text="Update on Institutional Investors Meet", file="https://nsearchives.nseindia.in/corporate/a.pdf", **kw):
    return {"symbol": sym, "seq_id": seq, "desc": "Updates", "attchmntText": text, "attchmntFile": file, "sort_date": when,
            "an_dt": "01-Dec-2026 13:45:12", "exchdisstime": "01-Dec-2026 13:45:12", "sm_name": "Reliance Industries Limited", **kw}


def test_parse_nse_keeps_watched_symbols_with_ist_times_and_valid_links():
    text = json.dumps([nse_row(), nse_row("OTHERCO", "2"), nse_row(seq="3", text="Outcome <b>of</b> Board Meeting", file="http://nsearchives.nseindia.com/b.pdf")])
    out = wf.parse_nse(text, {"RELIANCE"}, NOW)
    assert [r["title"] for r in out] == ["Update on Institutional Investors Meet", "Outcome of Board Meeting"]
    a = out[0]
    assert a["ticker"] == "RELIANCE" and a["source"] == "nse" and a["category"] == "Updates" and a["pdf_url"] == "https://nsearchives.nseindia.in/corporate/a.pdf"
    assert a["published_at"] == "2026-12-01T08:15:12+00:00", "13:45 IST is 08:15 UTC"
    assert out[1]["pdf_url"] == "https://nsearchives.nseindia.com/b.pdf"
    assert len({r["source_hash"] for r in out}) == 2 and all(len(r["source_hash"]) == 64 for r in out)


def test_parse_nse_hash_is_stable_and_keyed_on_the_filing():
    one = wf.parse_nse(json.dumps([nse_row()]), {"RELIANCE"}, NOW)[0]["source_hash"]
    again = wf.parse_nse(json.dumps([nse_row(text="Same filing, edited headline")]), {"RELIANCE"}, NOW + timedelta(hours=1))[0]["source_hash"]
    assert one == again


def test_parse_nse_drops_what_it_cannot_trust():
    rows = [nse_row(when="garbage", an_dt="garbage", exchdisstime="garbage"), nse_row(seq="2", when="2026-10-01 10:00:00"), nse_row(seq="3", when="2027-01-05 10:00:00"),
            nse_row(seq="4", text="", desc=""), "junk", None, nse_row(sym="reliance lower", seq="5")]
    rows[3]["desc"] = ""
    assert wf.parse_nse(json.dumps(rows), {"RELIANCE"}, NOW) == []
    for text in ("", "not json", "{}", json.dumps({"data": "no"}), json.dumps(None)):
        assert wf.parse_nse(text, {"RELIANCE"}, NOW) == []


def test_parse_nse_keeps_a_filing_with_a_bad_link_but_not_the_link():
    out = wf.parse_nse(json.dumps([nse_row(file="https://evil.example/a.pdf"), nse_row(seq="2", file="")]), {"RELIANCE"}, NOW)
    assert len(out) == 2 and all(r["pdf_url"] is None for r in out)


def test_parse_nse_reads_a_data_envelope_and_trims_long_headlines():
    long_text = "Reliance " * 100
    out = wf.parse_nse(json.dumps({"data": [nse_row(text=long_text)]}), {"RELIANCE"}, NOW)
    assert len(out[0]["title"]) <= 300 and len(out[0]["detail"]) <= 400


def test_fetch_nse_asks_one_dated_question_per_feed_main_board_and_sme_with_a_referer_and_reports_refusal():
    web = FakeWeb({"corporate-announcements": FakeResp(200, json.dumps([nse_row()]))})
    net = wn.Net(web, sleep=lambda _x: None)
    rows, answered = wf.fetch_nse(net, NOW, {"RELIANCE"})
    assert answered and len(rows) == 1, "the same filing seen in both feeds is one row"
    assert [("index=equities" in u, "index=sme" in u) for u, _h in web.calls] == [(True, False), (False, True)]
    for url, headers in web.calls:
        assert "from_date=29-11-2026" in url and "to_date=01-12-2026" in url and "symbol=" not in url
        assert headers["Referer"].startswith("https://www.nseindia.com/")
    refused = FakeWeb({"corporate-announcements": FakeResp(403, "denied")})
    assert wf.fetch_nse(wn.Net(refused, sleep=lambda _x: None), NOW, {"RELIANCE"}) == ([], False)


def test_fetch_nse_still_answers_when_only_the_sme_feed_does():
    web = FakeWeb({"index=sme": FakeResp(200, json.dumps([nse_row(sym="SMARTEN", text="Board meeting intimation")])), "index=equities": FakeResp(503, "busy")})
    rows, answered = wf.fetch_nse(wn.Net(web, sleep=lambda _x: None), NOW, {"SMARTEN", "RELIANCE"})
    assert answered and [r["ticker"] for r in rows] == ["SMARTEN"]


# ----------------------------------------------------------------------------------------------------- Screener ----

def ratio(name, value_html):
    return f'<li class="flex flex-space-between" data-source="default"> <span class="name"> {name} </span> <span class="nowrap value">{value_html}</span> </li>'


def num(x):
    return f'<span class="number">{x}</span>'


def screener_html(extra_docs="", ratios=None):
    ratios = ratios if ratios is not None else [
        ratio("Market Cap", f"₹ {num('18,57,425')} Cr."), ratio("Current Price", f" ₹ {num('1,372')} "),
        ratio("High / Low", f"₹ {num('1,612')} / {num('1,152')}"), ratio("Stock P/E", num("23.4")),
        ratio("Book Value", f"₹ {num('620')}"), ratio("Dividend Yield", f"{num('0.41')} %"),
        ratio("ROCE", f"{num('9.4')} %"), ratio("ROE", f"{num('8.1')} %"), ratio("Face Value", f"₹ {num('10.0')}")]
    return f"""<html><body>
<h1 class="h2 flex"><span class="square"><img alt="" src="/x.png"></span> Reliance Industries Ltd </h1>
<a href="/market/IN03/IN0301/IN030103/" target="_blank" title="Broad Industry">Petroleum Products</a>
<a href="/market/IN03/IN0301/IN030103/IN030103001/" target="_blank" title="Industry">Refineries &amp; Marketing</a>
<a href="https://www.bseindia.com/stock-share-price/reliance-industries-ltd/reliance/500325/" title="BSE">BSE: 500325</a>
<ul id="top-ratios">{''.join(ratios)}</ul>
<section id="documents">
 <div class="documents"><h3>Announcements</h3>
  <ul class="list-links">
   <li class="overflow-wrap-anywhere"><a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=51a3be29.pdf" rel="noopener noreferrer" target="_blank"> Change In The Corporate Office Address Of RTA. <span class="ink-600 smaller"><time data-time-since="" datetime="2026-11-30T22:51:56+05:30">30 Nov</time></span> </a></li>
   <li class="overflow-wrap-anywhere"><a href="http://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=3c911ae3.pdf" target="_blank"> Update On Institutional Investors'' Meeting <div class="ink-600 smaller"><time datetime="2026-11-19T18:37:38+05:30">19 Nov</time> - Reliance participated in the Morgan Stanley summit; no UPSI shared.</div> </a></li>
   <li><a href="https://nsearchives.nseindia.com/corporate/n.pdf"> An NSE-hosted one <span class="ink-600 smaller"><time datetime="2026-11-18T10:00:00+05:30">18 Nov</time></span></a></li>
   <li><a href="https://evil.example/x.pdf"> Off-site link <span class="ink-600 smaller"><time datetime="2026-11-17T10:00:00+05:30">17 Nov</time></span></a></li>
   <li><a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=nodate.pdf"> No date here </a></li>
  </ul></div>
 <div class="documents"><h3>Annual reports</h3><ul><li><a href="https://www.bseindia.com/a.pdf">AR 2026 <time datetime="2026-07-01T00:00:00+05:30"></time></a></li></ul></div>
 {extra_docs}
</section></body></html>"""


def test_screener_page_figures_are_read_in_crore_and_units():
    p = wf.parse_screener(screener_html())
    assert p["recognised"]
    assert p["ratios"] == {"market_cap_cr": 1857425.0, "ltp": 1372.0, "w52_high": 1612.0, "w52_low": 1152.0, "pe": 23.4, "roce_pct": 9.4, "roe_pct": 8.1}
    assert p["name"] == "Reliance Industries Ltd" and p["sector"] == "Petroleum Products" and p["industry"] == "Refineries & Marketing"
    assert p["bse_code"] == "500325"


def test_screener_lakh_market_cap_is_converted_to_crore():
    html = screener_html(ratios=[ratio("Market Cap", f"₹ {num('250')} Lakh"), ratio("Current Price", num("10")), ratio("Stock P/E", num("5"))])
    assert wf.parse_screener(html)["ratios"]["market_cap_cr"] == 2.5


def test_screener_announcements_keep_bse_links_dates_and_details():
    ann = wf.parse_screener(screener_html())["announcements"]
    assert [a["title"] for a in ann] == ["Change In The Corporate Office Address Of RTA.", "Update On Institutional Investors'' Meeting", "An NSE-hosted one"]
    assert ann[0]["pdf_url"].startswith("https://www.bseindia.com/stockinfo/") and ann[0]["detail"] is None
    assert ann[0]["published_at"] == "2026-11-30T17:21:56+00:00"
    assert ann[1]["pdf_url"].startswith("https://"), "an http link is upgraded"
    assert ann[1]["detail"] == "Reliance participated in the Morgan Stanley summit; no UPSI shared."
    assert [a["source"] for a in ann] == ["bse", "bse", "nse"]


def test_a_page_that_is_not_a_company_page_writes_nothing():
    for html in ("", "<html><body>Please log in</body></html>", "<h1>Page not found</h1>", screener_html(ratios=[ratio("Market Cap", num("1"))])):
        assert not wf.parse_screener(html)["recognised"], html[:40]


def test_implausible_figures_are_dropped_not_stored():
    html = screener_html(ratios=[ratio("Market Cap", num("999999999999")), ratio("Current Price", num("5")), ratio("Stock P/E", num("9999999")),
                                 ratio("ROCE", f"{num('5000')} %"), ratio("ROE", f"{num('12')} %")])
    r = wf.parse_screener(html)["ratios"]
    assert r == {"ltp": 5.0, "roe_pct": 12.0}


def test_fetch_screener_tries_consolidated_then_standalone_and_canonicalises():
    web = FakeWeb({"/company/SMARTEN/consolidated/": FakeResp(404, "nf", "text/html"),
                   "/company/SMARTEN/": FakeResp(200, screener_html(), "text/html", url="https://www.screener.in/company/SMARTEN/?src=x")})
    page, url, outcome = wf.fetch_screener(wn.Net(web, sleep=lambda _x: None), "SMARTEN")
    assert outcome == "ok" and url == "https://www.screener.in/company/SMARTEN/" and page["recognised"]
    assert [u for u, _ in web.calls] == ["https://www.screener.in/company/SMARTEN/consolidated/", "https://www.screener.in/company/SMARTEN/"]


def test_a_blank_consolidated_page_falls_through_to_the_standalone_page():
    """Screener answers /consolidated/ with HTTP 200 and empty ratio boxes for a company with standalone accounts only
    (an SME, say). That is not a usable page: the standalone address must be tried."""
    blank = screener_html(ratios=[ratio("Market Cap", f"₹ {num('')} Cr."), ratio("Current Price", f"₹ {num('')}"),
                                  ratio("High / Low", f"₹ {num('')} / {num('')}"), ratio("Stock P/E", num("")),
                                  ratio("ROCE", f"{num('')} %"), ratio("ROE", f"{num('')} %")])
    assert wf.parse_screener(blank)["blank"] and not wf.parse_screener(blank)["recognised"]
    web = FakeWeb({"/company/APSISAERO/consolidated/": FakeResp(200, blank, "text/html"),
                   "/company/APSISAERO/": FakeResp(200, screener_html(), "text/html")})
    page, url, outcome = wf.fetch_screener(wn.Net(web, sleep=lambda _x: None), "APSISAERO")
    assert outcome == "ok" and url == "https://www.screener.in/company/APSISAERO/" and page["ratios"]["market_cap_cr"] > 0
    both_blank = FakeWeb({"screener.in": FakeResp(200, blank, "text/html")})
    assert wf.fetch_screener(wn.Net(both_blank, sleep=lambda _x: None), "ZZZ") == (None, None, "missing")


def test_fetch_screener_outcomes():
    sleepless = dict(sleep=lambda _x: None)
    gone = FakeWeb({"screener.in": FakeResp(404, "nf", "text/html")})
    assert wf.fetch_screener(wn.Net(gone, **sleepless), "NOPE") == (None, None, "missing")
    wall = FakeWeb({"screener.in": FakeResp(200, "<html>log in</html>", "text/html")})
    assert wf.fetch_screener(wn.Net(wall, **sleepless), "X")[2] == "missing"
    refused = FakeWeb({"screener.in": FakeResp(429, "slow", "text/html")})
    net = wn.Net(refused, **sleepless)
    assert wf.fetch_screener(net, "X")[2] == "failed" and wf.fetch_screener(net, "Y")[2] == "failed" and len(refused.calls) == 1
    offsite = FakeWeb({"screener.in": FakeResp(200, screener_html(), "text/html", url="https://evil.example/x")})
    assert wf.fetch_screener(wn.Net(offsite, **sleepless), "ABC")[1] == "https://www.screener.in/company/ABC/consolidated/"


def test_screener_slug_keeps_exchange_symbols_whole():
    assert wf.screener_slug("M&M") == "M&M" and wf.screener_slug("BAJAJ-AUTO") == "BAJAJ-AUTO" and wf.screener_slug("A B") == "A%20B"
    assert wf.SCREENER_URL_RE.match("https://www.screener.in/company/M&M/consolidated/")
