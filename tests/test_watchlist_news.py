"""Outlet news for the Team Watchlist: feed parsing, matching headlines to companies, de-duplication."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from radar import watchlist_net as wn
from radar import watchlist_news as nw
from tests.watchlist_fakes import FakeResp, FakeWeb

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def rfc(dt: datetime) -> str:
    return dt.strftime("%a, %d %b %Y %H:%M:%S +0000")


def rss(*items: str) -> str:
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>{"".join(items)}</channel></rss>'


def item(title, link="https://example.com/a", when=None, desc="", source="") -> str:
    when = when or NOW - timedelta(hours=3)
    src = f'<source url="https://x.example">{source}</source>' if source else ""
    return f"<item><title>{title}</title><link>{link}</link><pubDate>{rfc(when)}</pubDate><description>{desc}</description>{src}</item>"


def test_parse_feed_reads_rss_and_cleans_every_field():
    feed = rss(item("<b>Reliance Industries</b> &amp; Jio  rise", desc="&lt;p&gt;Shares of RIL gained&lt;/p&gt;", source="Mint"))
    [it] = nw.parse_feed(feed, NOW)
    assert it["title"] == "Reliance Industries & Jio rise" and it["snippet"] == "Shares of RIL gained" and it["outlet"] == "Mint"
    assert it["published"] == NOW - timedelta(hours=3) and it["url"] == "https://example.com/a"


def test_parse_feed_reads_atom():
    atom = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom headline</title><link href="https://example.com/z"/>'
            f'<updated>{(NOW - timedelta(hours=1)).isoformat()}</updated><summary>Body</summary></entry></feed>')
    [it] = nw.parse_feed(atom, NOW)
    assert it["title"] == "Atom headline" and it["url"] == "https://example.com/z" and it["snippet"] == "Body"


def test_parse_feed_skips_old_future_undated_and_unsafe_items():
    feed = rss(item("old", when=NOW - timedelta(days=9)), item("future", when=NOW + timedelta(days=3)),
               item("js link", link="javascript:alert(1)"), item("spaces", link="https://x.example/a b"), item("ok"),
               "<item><title>no date</title><link>https://example.com/n</link></item>", item("", link="https://example.com/e"))
    assert [i["title"] for i in nw.parse_feed(feed, NOW)] == ["ok"]


def test_parse_feed_refuses_dtds_entities_html_and_oversize():
    bomb = '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>' + rss(item("&b;"))
    assert nw.parse_feed(bomb, NOW) == []
    assert nw.parse_feed("<!DOCTYPE html><html><body>Not a feed</body></html>", NOW) == []
    assert nw.parse_feed("", NOW) == [] and nw.parse_feed("not xml at all", NOW) == []
    assert nw.parse_feed(b"x" * (nw.MAX_FEED_BYTES + 1), NOW) == []


def test_short_name_drops_legal_suffixes_only():
    assert nw.short_name("Reliance Industries Limited") == "Reliance Industries"
    assert nw.short_name("Tata Consultancy Services Ltd.") == "Tata Consultancy Services"
    assert nw.short_name("Dr. Agarwal's Health Care Limited") == "Dr. Agarwal's Health Care"
    assert nw.short_name("ABC Pvt. Ltd") == "ABC"
    assert nw.short_name("Infosys Limited") == "Infosys"


def test_matcher_needs_a_real_name_and_whole_words():
    hit = nw.matcher("RELIANCE", "Reliance Industries Limited")
    assert hit("Reliance Industries shares jump 3% on Jio IPO") and hit("reliance   industries posts profit")
    assert not hit("Reliance Power slumps") and not hit("Mahindra Industries rallies")
    assert nw.matcher("INFY", "Infosys Limited")("Infosys wins mega deal") and not nw.matcher("INFY", "Infosys Limited")("Infosystems expands")
    assert nw.matcher("HDFCBANK", "HDFC Bank Limited")("Stock to watch: HDFCBANK")
    assert not nw.matcher("IFB", "India Limited")("India markets rally"), "a generic name never matches by itself"
    assert not nw.matcher("ACE", "Ace Limited")("Ace of spades"), "short single words and short tickers do not match"
    assert not nw.matcher("500325", "Some Co")("Sensex ends at 500325 points"), "a BSE code is not a name"


def test_rows_deduplicate_the_same_story_across_outlets_and_dates():
    a = nw.news_hash("RELIANCE", "Reliance Industries shares jump - Mint", "Mint")
    b = nw.news_hash("RELIANCE", "Reliance Industries shares jump", "Mint")
    c = nw.news_hash("RELIANCE", "RELIANCE INDUSTRIES shares jump!!", "Mint")
    assert a == b == c and len(a) == 64
    assert a != nw.news_hash("TCS", "Reliance Industries shares jump", "Mint"), "per company"
    assert a != nw.news_hash("RELIANCE", "Reliance Industries shares fall", "Mint")


def test_to_rows_filters_by_the_matcher_and_drops_a_snippet_that_repeats_the_headline():
    feed = rss(item("Reliance Industries shares jump - Mint", desc="Reliance Industries shares jump  Mint", source="Mint"),
               item("Unrelated company news", link="https://example.com/b", source="ET"))
    rows = nw.to_rows("RELIANCE", nw.parse_feed(feed, NOW), nw.matcher("RELIANCE", "Reliance Industries Limited"))
    assert len(rows) == 1 and rows[0]["snippet"] is None and rows[0]["outlet"] == "Mint"
    assert rows[0]["published_at"] == "2026-12-01T07:00:00+00:00" and rows[0]["url"] == "https://example.com/a"
    assert set(rows[0]) == {"ticker", "source_hash", "outlet", "title", "snippet", "url", "published_at"}


def test_fetch_google_asks_a_quoted_company_query_and_reports_failure():
    web = FakeWeb({"news.google.com/rss/search": FakeResp(200, rss(item("Smarten Power shares surge", source="ET")), "application/xml")})
    net = wn.Net(web, sleep=lambda _x: None)
    rows, answered = nw.fetch_google(net, "SMARTEN", "Smarten Power Systems Limited", NOW)
    assert answered and rows == [] , "the headline names 'Smarten Power', not 'Smarten Power Systems'"
    web2 = FakeWeb({"news.google.com/rss/search": FakeResp(200, rss(item("Smarten Power Systems shares surge", source="ET")), "application/xml")})
    rows, answered = nw.fetch_google(wn.Net(web2, sleep=lambda _x: None), "SMARTEN", "Smarten Power Systems Limited", NOW)
    assert answered and len(rows) == 1
    url = web2.calls[0][0]
    assert "%22Smarten+Power+Systems%22" in url and "when%3A3d" in url and "hl=en-IN" in url
    bad = FakeWeb({"news.google.com": FakeResp(429, "slow")})
    assert nw.fetch_google(wn.Net(bad, sleep=lambda _x: None), "X", "Name Here Ltd", NOW) == ([], False)


CONSENT_PAGE = "<html><head><title>Before you continue</title></head><body><form action='x'>Accept all</form></body></html>"


def test_is_feed_accepts_any_readable_feed_even_an_empty_one_and_nothing_else():
    assert nw.is_feed(rss(item("A headline"))) and nw.is_feed(rss()), "a feed with no items is still a feed"
    assert nw.is_feed(rss().encode("utf-8"))
    assert nw.is_feed('<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title></feed>')
    assert nw.is_feed('<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"></rdf:RDF>')
    for bad in ("", b"", "not xml at all", "<!DOCTYPE html><html><body>Not a feed</body></html>", CONSENT_PAGE,
                "<html><body>unusual traffic</body></html>", '{"error": "blocked"}', "<rss",
                '<!DOCTYPE rss [<!ENTITY x "y">]><rss version="2.0"><channel></channel></rss>', "<!ENTITY x 'y'><rss/>",
                "<rss version='2.0'>" + "x" * (nw.MAX_FEED_BYTES + 1) + "</rss>"):
        assert nw.is_feed(bad) is False, bad[:40]


def test_a_readable_feed_with_no_headlines_is_a_real_empty_result_and_counts_as_checked():
    empty = FakeWeb({"news.google.com/rss/search": FakeResp(200, rss(), "application/xml")})
    assert nw.fetch_google(wn.Net(empty, sleep=lambda _x: None), "SMARTEN", "Smarten Power Systems Limited", NOW) == ([], True)
    found = nw.search_google(wn.Net(FakeWeb({"news.google.com/rss/search": FakeResp(200, rss(), "application/xml")}), sleep=lambda _x: None),
                             "SMARTEN", "Smarten Power Systems Limited", NOW)
    assert (found.state, found.rows, found.seen) == ("ok", [], 0)
    # headlines that do not name the company are counted as seen but dropped
    other = FakeWeb({"news.google.com/rss/search": FakeResp(200, rss(item("Sensex ends higher"), item("Nifty slips")), "application/xml")})
    found = nw.search_google(wn.Net(other, sleep=lambda _x: None), "SMARTEN", "Smarten Power Systems Limited", NOW)
    assert (found.state, found.rows, found.seen) == ("ok", [], 2)


def test_a_reply_that_is_not_a_feed_is_a_failed_look_up_whatever_its_status_code_says():
    for body, ctype in ((CONSENT_PAGE, "text/html"), ("<!DOCTYPE html><html></html>", "text/html"), ("not a feed", "text/plain"),
                        ('{"error":"unusual traffic"}', "application/json"), ("<rss", "application/xml")):
        web = FakeWeb({"news.google.com": FakeResp(200, body, ctype)})
        net = wn.Net(web, sleep=lambda _x: None)
        assert nw.fetch_google(net, "SMARTEN", "Smarten Power Systems Limited", NOW) == ([], False), body[:30]
        found = nw.search_google(wn.Net(FakeWeb({"news.google.com": FakeResp(200, body, ctype)}), sleep=lambda _x: None),
                                 "SMARTEN", "Smarten Power Systems Limited", NOW)
        assert (found.state, found.rows) == ("unreadable", [])
    for status in (403, 429, 500, 503):
        found = nw.search_google(wn.Net(FakeWeb({"news.google.com": FakeResp(status, "slow down")}), sleep=lambda _x: None),
                                 "SMARTEN", "Smarten Power Systems Limited", NOW)
        assert (found.state, found.rows) == ("failed", [])
    blank = nw.search_google(wn.Net(FakeWeb({"news.google.com": FakeResp(200, "")}), sleep=lambda _x: None), "X", "Name Here Ltd", NOW)
    assert blank.state == "failed", "an empty body is no answer at all"


def test_a_wide_google_search_keeps_headlines_from_across_the_review_period():
    old, recent, ancient = NOW - timedelta(days=60), NOW - timedelta(days=2), NOW - timedelta(days=120)
    feed = rss(item("Smarten Power Systems wins an order", link="https://e.example/1", when=old, source="ET"),
               item("Smarten Power Systems shares rise", link="https://e.example/2", when=recent, source="Mint"),
               item("Smarten Power Systems ancient story", link="https://e.example/3", when=ancient, source="Mint"))
    web = FakeWeb({"news.google.com/rss/search": FakeResp(200, feed, "application/xml")})
    rows, answered = nw.fetch_google(wn.Net(web, sleep=lambda _x: None), "SMARTEN", "Smarten Power Systems Limited", NOW, days=90)
    assert answered and sorted(r["title"] for r in rows) == ["Smarten Power Systems shares rise", "Smarten Power Systems wins an order"]
    assert "when%3A90d" in web.calls[0][0]
    web2 = FakeWeb({"news.google.com/rss/search": FakeResp(200, feed, "application/xml")})
    rows, _ = nw.fetch_google(wn.Net(web2, sleep=lambda _x: None), "SMARTEN", "Smarten Power Systems Limited", NOW)
    assert [r["title"] for r in rows] == ["Smarten Power Systems shares rise"], "a routine search still keeps only the last week"
    assert "when%3A3d" in web2.calls[0][0] and nw.GOOGLE_DAYS == 3
    assert "when:7d" in __import__("urllib.parse", fromlist=["unquote_plus"]).unquote_plus(nw.google_query("X", "Name Here Ltd", 7))


def test_outlet_feeds_are_matched_to_watched_stocks_and_keep_the_feed_name():
    web = FakeWeb({"livemint.com": FakeResp(200, rss(item("Reliance Industries Q2 profit rises", link="https://livemint.com/1"), item("Sensex ends higher", link="https://livemint.com/2")), "application/xml"),
                   "economictimes": FakeResp(200, rss(item("Tata Consultancy Services bags deal", link="https://et.com/1")), "application/xml"),
                   "business-standard": FakeResp(404, "gone"),
                   "thehindubusinessline": FakeResp(200, "<!DOCTYPE html><html></html>", "text/html")})
    feeds, answered = nw.fetch_outlets(wn.Net(web, sleep=lambda _x: None), NOW)
    assert answered == 3, "the HTML page answered 200 but is counted as answering; parsing finds nothing in it"
    stocks = [{"ticker": "RELIANCE", "name": "Reliance Industries Limited"}, {"ticker": "TCS", "name": "Tata Consultancy Services Limited"},
              {"ticker": "WIPRO", "name": "Wipro Limited"}]
    rows = nw.match_outlets(feeds, stocks)
    assert sorted((r["ticker"], r["outlet"]) for r in rows) == [("RELIANCE", "Mint"), ("TCS", "Economic Times")]
