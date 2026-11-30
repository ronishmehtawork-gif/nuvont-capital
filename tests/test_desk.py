"""The radar run and the market job share one pipeline; the page's company rows keep the fullest manager list."""
import json
from datetime import datetime, timedelta, timezone

from radar import desk, listings
from radar.site import build_companies

IST = timezone(timedelta(hours=5, minutes=30))


def entry(company, bankers):
    return {"company": company, "event": "drhp_filed", "segment": "mainboard", "exchange": "NSE", "filed_on": "2026-01-01",
            "first_seen": "2026-01-02T10:00:00+05:30", "info": {"bankers": bankers}, "documents": [], "sources": {}}


def test_a_complete_manager_list_beats_a_cut_down_one_from_another_entry():
    state = {"seen": {
        "mahanadi coalfields|drhp_filed": entry("Mahanadi Coalfields Limited", "Idbi Capital Market Services Limited, Axis Capital Limited +3 more"),
        "mahanadi coalfields|approval": entry("Mahanadi Coalfields Limited",
                                              "SBI Capital Markets Limited, Axis Capital Limited, Bob Capital Markets Limited, Idbi Capital Market Services Limited, IIFL Securities Limited")}}
    row = build_companies(state)[0]
    assert len(row["b"]) == 5 and row["bm"] == 0


def test_a_cut_down_list_says_how_many_firms_are_hidden():
    state = {"seen": {"x|drhp_filed": entry("X Limited", "Axis Capital Limited, ICICI Securities Limited +3 more")}}
    row = build_companies(state)[0]
    assert len(row["b"]) == 2 and row["bm"] == 3


class Offline:
    def get(self, name, url):
        from radar.http import FetchResult
        return FetchResult(False, 404, "", "HTTP 404")


def test_both_jobs_feed_the_ledger_and_hand_the_tracker_the_company_list(tmp_path, monkeypatch):
    seen = {}

    def fake_refresh(fetcher, path, now, ledger_path, ipos, companies, **kw):
        seen["companies"] = companies
        return {"items": []}, {"ok": True, "awaiting_price": ["Zeta Ltd"]}

    monkeypatch.setattr(listings, "refresh", fake_refresh)
    state = {"seen": {"alpha industries|drhp_filed": entry("Alpha Industries Limited", "Axis Capital Limited")}}
    ipos = {"items": [{"n": "Alpha Industries", "sg": "M", "bk": ["Axis Capital"], "hi": 120.0, "sz": 460.0, "o": "2026-11-20", "ls": "2026-11-27"}]}
    ledger = tmp_path / "ledger.json"
    data, bankers_data, info = desk.refresh_desk(Offline(), datetime(2026, 11, 30, 11, 0, tzinfo=IST), state, ipos,
                                                 str(ledger), str(tmp_path / "seed.csv"), str(tmp_path / "l.json"))
    assert seen["companies"] and seen["companies"][0]["n"] == "Alpha Industries Limited"
    assert json.loads(ledger.read_text())["ipos"][0]["sz"] == 460.0           # the ledger was updated in the same call
    assert bankers_data["ipos"][0]["n"] == "Alpha Industries"


def test_the_admin_hears_once_a_day_about_a_debut_with_no_price_and_only_on_a_weekday_morning():
    info = {"awaiting_price": ["Zeta Ltd", "Eta Ltd"]}
    state = {}
    assert desk.price_alert(info, state, datetime(2026, 11, 30, 9, 45, tzinfo=IST)) == ""          # too early
    assert desk.price_alert(info, state, datetime(2026, 11, 28, 11, 0, tzinfo=IST)) == ""          # Saturday
    first = desk.price_alert(info, state, datetime(2026, 11, 30, 11, 0, tzinfo=IST))
    assert "Zeta Ltd" in first and "Eta Ltd" in first
    assert desk.price_alert(info, state, datetime(2026, 11, 30, 15, 0, tzinfo=IST)) == ""          # already said today
    assert desk.price_alert({"awaiting_price": []}, {}, datetime(2026, 11, 30, 11, 0, tzinfo=IST)) == ""


def test_listed_issues_get_a_dated_official_close_and_are_not_asked_again_that_day(tmp_path):
    from radar import bankers
    from tests.test_listings import BHAV_27, MAIN_CSV, SME_CSV, Net

    ledger = tmp_path / "ledger.json"
    bankers.update_ledger([
        {"n": "Mahanadi Coalfields", "sg": "M", "bk": ["SBI Capital Markets"], "ls": "2026-11-27", "o": "2026-11-19", "hi": 136.0},
        {"n": "Not Yet Listed Ltd", "sg": "M", "bk": ["Axis Capital"], "ls": "2026-12-10", "o": "2026-12-03", "hi": 90.0},
    ], str(ledger), "2026-11-30")
    net = Net(bhav_days={"27112026": BHAV_27}, main=MAIN_CSV, sme=SME_CSV)
    listings.MIN_MAIN_ROWS = listings.MIN_SME_ROWS = 1
    try:
        got = desk.refresh_prices(net, datetime(2026, 11, 30, 11, 0, tzinfo=IST), str(ledger), str(tmp_path / "syms.json"))
        rows = {r["n"]: r for r in json.loads(ledger.read_text())["ipos"]}
        assert got == 1 and rows["Mahanadi Coalfields"]["cp"] == 132.5 and rows["Mahanadi Coalfields"]["cpd"] == "2026-11-27"
        assert "cp" not in rows["Not Yet Listed Ltd"]
        calls = len(net.calls)
        assert desk.refresh_prices(net, datetime(2026, 11, 30, 11, 30, tzinfo=IST), str(ledger), str(tmp_path / "syms.json")) == 0
        assert len(net.calls) == calls                                           # nothing new to fetch, nothing fetched
    finally:
        listings.MIN_MAIN_ROWS, listings.MIN_SME_ROWS = 500, 50
