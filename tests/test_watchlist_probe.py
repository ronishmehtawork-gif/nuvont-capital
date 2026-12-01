"""The Team Watchlist probe: its pure helpers, and that a whole run survives every kind of answer without network."""
import json
import socket
from datetime import datetime, timezone

import pytest
import requests

from radar import watchlist_probe as wp

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the probe tests must not touch the network")
    monkeypatch.setattr(socket.socket, "connect", refuse)


def test_shape_of_json_keeps_names_and_never_values():
    obj = {"Table": [{"HEADLINE": "SECRET HEADLINE", "SCRIP_CD": 500325}], "Table1": [{"ROWCNT": 9}], "note": "SECRET NOTE"}
    shape = wp.shape_of_json(obj)
    assert shape["lists"]["Table"] == {"len": 1, "fields": ["HEADLINE", "SCRIP_CD"]}
    assert "SECRET" not in json.dumps(shape)
    assert wp.shape_of_json([{"a": 1}])["lists"]["(root)"]["fields"] == ["a"]
    assert wp.shape_of_json("text")["lists"] == {}


def test_bse_pdf_url_only_for_plain_file_names():
    assert wp.bse_pdf_url("0b1c2d-3e4f.pdf") == "https://www.bseindia.com/xml-data/corpfiling/AttachLive/0b1c2d-3e4f.pdf"
    for bad in ("../etc/passwd", "a b.pdf", "javascript:alert(1)", "x.exe", "", None, 5, "a/b.pdf", "https://evil/x.pdf"):
        assert wp.bse_pdf_url(bad) is None


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>A</title><link>https://x/a</link><pubDate>Tue, 01 Dec 2026 06:00:00 GMT</pubDate><source url="u">Mint</source></item>
<item><title>B</title><link>https://x/b</link><pubDate>Mon, 30 Nov 2026 06:00:00 GMT</pubDate></item></channel></rss>"""


def test_summarize_rss_counts_items_fields_and_age():
    s = wp.summarize_rss(RSS, NOW)
    assert s["items"] == 2 and s["newest_age_h"] == 2.0
    assert {"title", "link", "pubDate", "source"} <= set(s["fields"])


def test_summarize_rss_reads_atom_and_refuses_dtds_html_and_junk():
    atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>x</title><updated>2026-12-01T07:00:00Z</updated></entry></feed>'
    assert wp.summarize_rss(atom, NOW)["items"] == 1
    bomb = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title></item></channel></rss>'
    assert "error" in wp.summarize_rss(bomb, NOW)
    assert "error" in wp.summarize_rss(b"<!DOCTYPE html><html></html>", NOW)
    assert "error" in wp.summarize_rss(b"not xml at all", NOW)
    assert "error" in wp.summarize_rss(b"<rss>" + b"x" * 2_100_000, NOW)


SCREENER_HTML = """<html><body><ul id="top-ratios">
<li class="flex"><span class="name">Market Cap</span><span class="nowrap value">₹ <span class="number">17,52,000</span> Cr.</span></li>
<li class="flex"><span class="name">Stock P/E</span><span class="nowrap value"><span class="number">24.1</span></span></li>
<li class="flex"><span class="name">ROCE</span><span class="nowrap value"><span class="number">9.5</span> %</span></li></ul>
<section id="quarters"></section><section id="documents"><a href="https://www.bseindia.com/a.pdf">x</a>
<a href="https://www.bseindia.com/b.pdf">y</a><a href="/c">z</a>
<div><h3>Announcements</h3><ul class="list-links"><li><a href="https://www.bseindia.com/xml-data/n1.pdf">Regulation 30 newspaper advertisement
<div>1 Dec - Unusual Phrase Here</div></a></li><li><a href="https://archives.nseindia.com/n2.pdf">Board meeting outcome</a></li></ul></div>
<div><h3>Concalls</h3><ul><li><a href="https://youtu.be/x">Q2</a></li></ul></div></section></body></html>"""


def test_parse_screener_ratios_sections_and_document_hosts():
    info = wp.parse_screener(SCREENER_HTML)
    assert info["ratios"]["Market Cap"] == "₹ 17,52,000 Cr."
    assert info["ratios"]["ROCE"] == "9.5 %"
    assert info["sections"] == ["quarters", "documents"]
    assert info["document_hosts"] == {"www.bseindia.com": 3, "relative": 1, "archives.nseindia.com": 1, "youtu.be": 1}
    assert info["announcements"]["headings"] == ["Announcements (2)", "Concalls (1)"]
    assert info["announcements"]["count"] == 2
    assert info["announcements"]["hosts"] == {"www.bseindia.com": 1, "archives.nseindia.com": 1}
    shapes = " ".join(info["announcements"]["shapes"])
    assert "Regulation" not in shapes and "Unusual" not in shapes and "9" in shapes     # shape only, never the words
    assert wp.parse_screener("<html></html>")["ratios"] == {}


def test_text_mask_keeps_the_shape_and_drops_the_words():
    assert wp.text_mask("1 Dec - Newspaper ad") == "9 a - a a"
    assert wp.text_mask("Announcement under Regulation 30 (LODR)-Newspaper Publication").startswith("a…")
    assert wp.text_mask(None) == ""


def test_classify_separates_a_refusal_from_silence_and_from_an_empty_answer():
    assert wp.classify(None, True) == wp.NOANSWER
    for code in (403, 429, 451):
        assert wp.classify(code, True) == wp.BLOCKED
    assert wp.classify(200, True) == wp.OK
    assert wp.classify(200, False) == wp.EMPTY
    assert wp.classify(500, True) == wp.ERROR


def test_notice_escapes_workflow_command_characters():
    n = wp.notice("t", ["a%b", "c\nd"])
    assert n == "::notice title=t::a%25b%0Ac%0Ad"


class FakeResp:
    def __init__(self, status=200, content=b"", ctype="application/json"):
        self.status_code, self.content, self.headers = status, content, {"content-type": ctype}


class FakeSession:
    """Answers by URL fragment; anything unmatched gets a 403, like a site that refuses a runner."""
    def __init__(self, routes, boom=()):
        self.routes, self.boom, self.headers, self.cookies, self.calls = routes, boom, {}, {}, []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, dict(headers or {})))
        if any(b in url for b in self.boom):
            raise requests.ConnectionError("https://secret-looking-url.example/with?token=abc")
        for frag, resp in self.routes.items():
            if frag in url:
                return resp
        return FakeResp(403, b"denied", "text/html")

    def post(self, url, headers=None, data=None, timeout=None):
        return self.get(url, headers=headers, timeout=timeout)


def _probe(session, env=None):
    return wp.Probe(session=session, env=env or {}, now=NOW, sleep=lambda s: None)


def test_a_run_against_a_refusing_world_reports_blocked_and_does_not_crash():
    rows = _probe(FakeSession({})).run()
    v = wp.verdicts(rows)
    assert v["bse_feed"] == wp.BLOCKED and v["screener"] == wp.BLOCKED and v["yahoo"] == wp.BLOCKED
    assert v["rss_ok"] == "0/8" and v["nse"] == wp.SKIPPED and v["gemini"] == wp.SKIPPED
    assert wp.render_markdown(rows).count("\n") >= 10


def test_silence_stops_bse_and_screener_early_and_never_leaks_the_error_text():
    s = FakeSession({}, boom=("bseindia", "screener.in"))
    rows = _probe(s).run()
    v = wp.verdicts(rows)
    assert v["bse_feed"] == wp.NOANSWER and v["screener"] == wp.NOANSWER
    assert sum("api.bseindia.com" in u for u, _ in s.calls) == 1          # no second BSE call after silence
    assert sum("screener.in" in u for u, _ in s.calls) == 1                # and Screener stops at the first one
    assert "secret-looking-url" not in wp.render_markdown(rows)


def test_a_healthy_world_is_recognised_end_to_end():
    bse = json.dumps({"Table": [{"NEWSID": "1", "SCRIP_CD": 500325, "NEWSSUB": "s", "HEADLINE": "h", "DT_TM": "d", "NEWS_DT": "d",
                                 "CATEGORYNAME": "c", "ATTACHMENTNAME": "abc-123.pdf", "NSURL": "u"}], "Table1": [{"ROWCNT": 1}]}).encode()
    scrips = json.dumps([{"SCRIP_CD": i, "ISIN_NUMBER": "INE"} for i in range(1500)]).encode()
    yahoo = json.dumps({"chart": {"result": [{"meta": {k: 1 for k in wp.YAHOO_META}, "timestamp": [1, 2, 3]}]}}).encode()
    s = FakeSession({"AnnSubCategoryGetData": FakeResp(200, bse), "ListofScripData": FakeResp(200, scrips),
                     "AttachLive": FakeResp(200, b"%PDF", "application/pdf"),
                     "screener.in": FakeResp(200, SCREENER_HTML.encode(), "text/html"),
                     "news.google": FakeResp(200, RSS, "application/rss+xml"), "livemint": FakeResp(200, RSS, "text/xml"),
                     "finance/chart": FakeResp(200, yahoo)})
    v = wp.verdicts(_probe(s).run())
    assert v["bse_feed"] == wp.OK and v["bse_scrip"] == wp.OK and v["bse_pdf"] == wp.OK and v["bse_master"] == wp.OK
    assert v["screener"] == wp.OK and v["yahoo"] == wp.OK and v["rss_ok"] == "2/8"
    assert any(h.get("Referer") == "https://www.bseindia.com/" for u, h in s.calls if "api.bseindia.com" in u)


def test_nse_is_only_asked_when_requested():
    s = FakeSession({})
    _probe(s, {}).nse()
    assert not any("nseindia.com" in u for u, _ in s.calls)


def test_gemini_key_is_sent_as_a_header_and_never_printed(monkeypatch):
    s = FakeSession({"generativelanguage": FakeResp(200, json.dumps({"supportedGenerationMethods": ["generateContent"]}).encode())})
    p = _probe(s, {"GEMINI_API_KEY": "AIza-SENTINEL-KEY"})
    p.gemini()
    assert all("AIza-SENTINEL-KEY" not in u for u, _ in s.calls)
    assert all(h.get("x-goog-api-key") == "AIza-SENTINEL-KEY" for _, h in s.calls)
    assert "AIza-SENTINEL-KEY" not in wp.render_markdown(p.rows)


def test_nse_shape_describes_the_layout_without_headlines():
    rows = [{"symbol": "AAA", "an_dt": "01-Dec-2026 13:45:12", "sort_date": "2026-12-01 13:45:12", "desc": "Outcome of Board Meeting",
             "attchmntText": "SECRET HEADLINE", "attchmntFile": "https://nsearchives.nseindia.com/corporate/x.pdf"},
            {"symbol": "BBB", "an_dt": "01-Dec-2026 09:00:00", "desc": "Outcome of Board Meeting", "attchmntFile": "http://nsearchives.nseindia.com/y.pdf"},
            {"symbol": "AAA", "desc": "Analysts/Institutional Investor Meet/Con. Call Updates", "attchmntFile": ""}]
    out = wp.nse_shape(rows)
    assert "rows 3" in out and "symbols 2" in out and "no-attachment 1" in out
    assert "'nsearchives.nseindia.com': 2" in out and "'https': 1" in out and "'http': 1" in out
    assert "SECRET" not in out and "9-a-9 9:9:9" in out
    assert ("Outcome of Board Meeting", 2) in __import__("ast").literal_eval(out.split("top categories ")[1])


def test_nse_probe_asks_dated_queries_only_when_requested():
    body = json.dumps([{"symbol": "RELIANCE", "desc": "x", "attchmntFile": "https://nsearchives.nseindia.com/a.pdf"}]).encode()
    s = FakeSession({"nseindia.com/api/corporate-announcements": FakeResp(200, body), "nseindia.com": FakeResp(403, b"no", "text/html")})
    p = wp.Probe(session=s, env={"PROBE_NSE": "1"}, now=NOW, sleep=lambda _s: None, session_factory=lambda: s)
    p.nse()
    urls = [u for u, _ in s.calls if "corporate-announcements" in u]
    assert len(urls) == 2 and all("from_date=" in u and "to_date=" in u for u in urls)
    assert "symbol=RELIANCE" in urls[1] and "symbol=" not in urls[0]
    assert [r.status for r in p.rows if r.key in ("nse", "nse_symbol")] == [wp.OK, wp.OK]


def test_screener_dom_step_dumps_snippets_and_survives_a_missing_page():
    p = _probe(FakeSession({}))
    p.screener_dom()
    assert p.rows[0].status == wp.SKIPPED
    p2 = _probe(FakeSession({}))
    p2._reliance_html = SCREENER_HTML
    p2.screener_dom()
    labels = {r.target: r for r in p2.rows}
    assert labels["announcement item 1"].status == wp.OK and "Regulation 30" in labels["announcement item 1"].detail
    assert labels["company links"].status == wp.EMPTY
