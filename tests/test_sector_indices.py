"""The sector index strip: every index asked for is accounted for, so a retired or wrong symbol shows up instead of leaving a quiet gap."""
import json
from datetime import datetime

from radar.http import FetchResult
from radar.sectors import SECTOR_TICKERS, fetch_sector_heatmap

NOW = datetime(2026, 12, 9, 13, 0)


class Fetcher:
    def __init__(self, dead=()):
        self.dead = set(dead)

    def get(self, name, url):
        if any(sym in url for sym in self.dead):
            return FetchResult(False, 404, "", "not found")
        closes = [100 + i * 0.1 for i in range(800)]
        return FetchResult(True, 200, json.dumps({"chart": {"result": [{"indicators": {"quote": [{"close": closes}]}}]}}), None)


def test_every_index_is_asked_for_and_the_report_counts_them():
    rep: dict = {}
    out = fetch_sector_heatmap(Fetcher(), NOW, rep)
    total = sum(len(v) for v in SECTOR_TICKERS.values())
    assert rep == {"asked": total, "answered": total, "missing": []}
    assert sum(len(v) for v in out["groups"].values()) == total
    assert total >= 20, "the strip should cover the NSE sector and thematic indices that matter, not a handful"


def test_an_index_that_does_not_answer_is_named_in_the_report_and_the_rest_still_draw():
    rep: dict = {}
    out = fetch_sector_heatmap(Fetcher(dead=["NIFTY_PVT_BANK.NS"]), NOW, rep)
    assert rep["missing"] == ["Private Banks"] and rep["answered"] == rep["asked"] - 1
    assert "Private Banks" not in [r["name"] for rows in out["groups"].values() for r in rows]
    assert out["groups"]["BANKING & FINANCE"], "the other banking indices still show"


def test_the_report_is_optional_so_older_callers_keep_working():
    assert fetch_sector_heatmap(Fetcher(), NOW)["groups"]
