"""How the radar watches its own feeds (radar/run.py _update_health, radar/sources/rss.py): a feed with no items is a failure at once, a feed
that answers but matches nothing says how many items it held, a switched-off source is not left behind as broken, and a per-source line
is written to the diagnostics file. Every title and link is invented."""
from __future__ import annotations

import json

from radar import run
from radar.http import FetchResult
from radar.models import SourceResult
from radar.sources import rss

QUIET = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Market wrap for the week</title><link>https://example.com/a</link></item>
<item><title>Upcoming IPO calendar</title><link>https://example.com/b</link></item></channel></rss>"""
EMPTY = '<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'
LIVE = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Srit India files DRHP for an IPO</title><link>https://example.com/a</link></item>
<item><title>Weekly column</title><link>https://example.com/b</link></item></channel></rss>"""


class F:
    def __init__(self, text, ok=True):
        self.text, self.ok = text, ok

    def get(self, name, url):
        return FetchResult(self.ok, 200 if self.ok else 0, self.text if self.ok else "", "" if self.ok else "timeout")


def test_a_feed_with_no_items_at_all_fails_at_once_and_says_so():
    got = rss.make_fetch("rss_x", "https://example.com/feed")(F(EMPTY))
    assert got.ok is False and got.note == "the feed held no items"


def test_a_feed_that_answers_but_matches_nothing_says_how_many_items_it_held():
    got = rss.make_fetch("rss_x", "https://example.com/feed")(F(QUIET))
    assert got.ok is True and got.records == []
    assert got.note.startswith("0 of 2 feed items")
    live = rss.make_fetch("rss_x", "https://example.com/feed")(F(LIVE))
    assert [r.company for r in live.records] == ["Srit India"] and live.note.startswith("1 of 2 feed items")


def test_a_source_that_is_switched_off_is_dropped_from_health_and_the_rest_are_kept():
    state = {"health": {"bse_sme": {"failures": 2, "down_alerted": False, "empty_streak": 0, "ever_parsed": False, "last_ok": "", "last_note": "ConnectTimeout"},
                        "sebi": {"failures": 0, "down_alerted": False, "empty_streak": 0, "ever_parsed": True, "last_ok": "2026-12-08", "last_note": ""}}}
    run._update_health([SourceResult("sebi", True, [object()], "3 items")], state, "2026-12-09T10:00:00+05:30")
    assert list(state["health"]) == ["sebi"] and state["health"]["sebi"]["last_ok"] == "2026-12-09"


def test_each_source_gets_a_line_in_the_diagnostics_file(tmp_path, monkeypatch):
    diag = tmp_path / "diag.json"
    monkeypatch.setenv("RADAR_DIAG", str(diag))
    state = {"health": {}}
    results = [SourceResult("sebi", True, [object()], "3 items"), SourceResult("rss_ipocentral", False, [], "the feed held no items")]
    run._update_health(results, state, "2026-12-09T10:00:00+05:30")
    got = json.loads(diag.read_text())["sources"]
    assert got["sebi"] == {"ok": True, "note": "3 items", "failures": 0, "last_ok": "2026-12-09"}
    assert got["rss_ipocentral"]["ok"] is False and got["rss_ipocentral"]["note"] == "the feed held no items" and got["rss_ipocentral"]["failures"] == 1
