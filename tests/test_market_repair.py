"""A session the price feed half filled is repaired from NSE's official end-of-day file, and the market-wide breadth line survives loading."""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

from radar import market

HEAD = "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER"


def sessions(n, end):
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return sorted(days)


def bhav_csv(day, closes):
    rows = [HEAD]
    for sym, c in closes.items():
        rows.append(f"{sym}, EQ, {day:%d-%b-%Y}, {c}, {c}, {c}, {c}, {c}, {c}, {c}, 1000, 10, 5, 500, 50")
    return "\n".join(rows)


class FakeFetcher:
    def __init__(self, files):
        self.files, self.asked = files, []

    def get(self, name, url):
        self.asked.append(name)
        text = self.files.get(name)
        return SimpleNamespace(ok=text is not None, text=text or "", error="" if text else "HTTP 404")


def make_series(n_stocks=100, gap_day_missing=40):
    days = sessions(120, date(2026, 12, 7))
    gap = days[-1]
    series = {f"S{i}": {d: 100.0 + i for d in days} for i in range(n_stocks)}
    for i in range(gap_day_missing):
        del series[f"S{i}"][gap]
    return series, {s: {d: 5000.0 for d in c} for s, c in series.items()}, gap


def test_a_half_filled_session_is_filled_from_the_official_file():
    series, volumes, gap = make_series()
    assert gap in market.partial_sessions(series, date(2026, 12, 9))
    fetcher = FakeFetcher({f"nse_bhav_{gap:%Y%m%d}": bhav_csv(gap, {f"S{i}": 100.0 + i for i in range(100)})})
    report = market.repair_sessions(series, volumes, fetcher, date(2026, 12, 9))
    assert report["repaired"] == {gap.isoformat(): 40} and report["unfilled"] == []
    assert all(gap in c for c in series.values()) and volumes["S0"][gap] == 1000.0
    assert market.partial_sessions(series, date(2026, 12, 9)) == []


def test_today_is_never_repaired_and_a_missing_file_leaves_the_hole():
    series, volumes, gap = make_series()
    fetcher = FakeFetcher({})
    report = market.repair_sessions(series, volumes, fetcher, date(2026, 12, 9))
    assert report == {"repaired": {}, "unfilled": [gap.isoformat()]}
    assert not any(gap in series[f"S{i}"] for i in range(40))
    fetcher = FakeFetcher({f"nse_bhav_{gap:%Y%m%d}": bhav_csv(gap, {f"S{i}": 100.0 + i for i in range(100)})})
    assert market.repair_sessions(series, volumes, fetcher, gap)["repaired"] == {}  # the day itself: its file is not out yet
    assert fetcher.asked == []


def test_a_doubtful_price_is_not_patched_in():
    series, volumes, gap = make_series()
    closes = {f"S{i}": 100.0 + i for i in range(100)}
    closes["S0"] = 30.0  # a 70% drop against its neighbours: a split the feed adjusted, not a price
    fetcher = FakeFetcher({f"nse_bhav_{gap:%Y%m%d}": bhav_csv(gap, closes)})
    report = market.repair_sessions(series, volumes, fetcher, date(2026, 12, 9))
    assert report["repaired"] == {gap.isoformat(): 39} and gap not in series["S0"]


def test_market_load_keeps_the_current_breadth_line_and_drops_an_old_table(tmp_path):
    base = {"stocks": [["A"]], "clusters": [["x"]]}
    new = tmp_path / "new.json"
    new.write_text(json.dumps({**base, "breadth": {"b50": 61, "k50": 494, "ma": 50}}))
    assert market.load(str(new))["breadth"] == {"b50": 61, "k50": 494, "ma": 50}
    old = tmp_path / "old.json"
    old.write_text(json.dumps({**base, "breadth": [["Auto", 55, 12]]}))
    assert "breadth" not in market.load(str(old))
