"""FII/FPI and DII daily activity: reading the report, keeping a history, never replacing good data with bad."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from radar import flows
from radar.http import FetchResult

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 26, 20, 0, tzinfo=IST)

REPORT = """<html><body><script>var x = "FII/FPI 01-Jan-2020 1 2 3";</script>
<h3>FII trading activity on MSE, NSE and BSE in Capital Market Segment (In Crores)</h3>
<table><tr><th>Category</th><th>Date</th><th>Buy&nbsp;Value</th><th>Sell Value</th><th>Net Value</th></tr>
<tr><td>FII/FPI</td><td>25-Nov-2026</td><td>24,309.87</td><td>19,830.79</td><td>4,479.08</td></tr>
<tr><td>As on 25 Nov, 2026</td><td></td></tr></table>
<h3>DII trading activity on MSE, NSE and BSE in Capital Market Segment (In Crores)</h3>
<table><tr><th>Category</th><th>Date</th><th>Buy Value</th><th>Sell Value</th><th>Net Value</th></tr>
<tr><td>DII</td><td>25-Nov-2026</td><td>22,379.82</td><td>18,361.10</td><td>4,018.72</td></tr></table>
</body></html>"""


class Fake:
    def __init__(self, text="", ok=True, error=""):
        self.result = FetchResult(ok, 200 if ok else 500, text, error)
        self.calls = 0

    def get(self, name, url):
        self.calls += 1
        return self.result


def test_the_report_is_read_into_one_row():
    row = flows.parse(REPORT)
    assert row == {"d": "2026-11-25", "fb": 24309.87, "fs": 19830.79, "fn": 4479.08,
                   "db": 22379.82, "ds": 18361.10, "dn": 4018.72}


def test_a_net_selling_day_keeps_its_sign():
    page = REPORT.replace("4,479.08", "-6,030.38").replace("24,309.87", "14,434.69").replace("19,830.79", "20,465.07")
    assert flows.parse(page)["fn"] == -6030.38


@pytest.mark.parametrize("page,why", [
    ("<html>nothing here</html>", "not found"),
    (REPORT.replace("4,479.08", "9,999.00"), "buy minus sell"),
    (REPORT.replace("DII</td><td>25-Nov-2026", "DII</td><td>24-Nov-2026"), "DII row"),
    (REPORT.replace("24,309.87", "-5.00"), "sensible"),
])
def test_a_report_that_does_not_add_up_is_refused(page, why):
    with pytest.raises(flows.FlowsError, match=why):
        flows.parse(page)


def row(day, fn=1.0, dn=2.0):
    return {"d": day, "fb": 10.0, "fs": 9.0, "fn": fn, "db": 12.0, "ds": 10.0, "dn": dn}


def test_a_day_is_replaced_not_duplicated_and_history_is_kept_in_order():
    days = flows.merge([row("2026-11-24"), row("2026-11-25", fn=1.0)], row("2026-11-25", fn=7.0))
    assert [d["d"] for d in days] == ["2026-11-24", "2026-11-25"] and days[1]["fn"] == 7.0
    days = flows.merge(days, row("2026-11-23"))
    assert [d["d"] for d in days][0] == "2026-11-23"
    many = [row("2025-%02d-%02d" % (1 + i // 28, 1 + i % 28)) for i in range(450)]
    assert len(flows.merge(many[:-1], many[-1])) == 450   # history is kept for good: "all time" never loses a day
    assert flows.KEEP_DAYS >= 10000


def test_first_fetch_saves_a_history_file_and_the_page_gets_it(tmp_path):
    path = str(tmp_path / "flows.json")
    data, info = flows.refresh(Fake(REPORT), path, NOW)
    assert info == {"ok": True, "days": 1, "asof": "2026-11-25"}
    saved = json.loads((tmp_path / "flows.json").read_text())
    assert saved["days"][0]["fn"] == 4479.08 and saved["unit"] == "Rs crore" and saved["updated"].startswith("2026-11-26")
    page = flows.load(path)
    assert page["asof"] == "2026-11-25" and len(page["days"]) == 1


def test_a_bad_answer_keeps_the_saved_history(tmp_path):
    path = str(tmp_path / "flows.json")
    flows.refresh(Fake(REPORT), path, NOW)
    later = NOW + timedelta(hours=2)
    data, info = flows.refresh(Fake("<html>maintenance</html>"), path, later)
    assert info["ok"] is False and "kept previous data" in info["note"] and info["days"] == 1
    assert flows.load(path)["days"][0]["d"] == "2026-11-25"
    data, info = flows.refresh(Fake(ok=False, error="HTTP 403"), path, later)
    assert info["ok"] is False and "HTTP 403" in info["note"]


def test_nothing_is_saved_when_the_very_first_fetch_fails(tmp_path):
    path = tmp_path / "flows.json"
    data, info = flows.refresh(Fake(ok=False, error="HTTP 500"), str(path), NOW)
    assert data is None and info["ok"] is False and not path.exists() and flows.load(str(path)) is None


def test_the_report_is_asked_for_at_most_once_an_hour_by_day(tmp_path):
    midday = datetime(2026, 11, 26, 12, 0, tzinfo=IST)  # today's report cannot exist yet, so no need to hurry
    path = str(tmp_path / "flows.json")
    flows.refresh(Fake(REPORT), path, midday)
    quiet = Fake(REPORT)
    _, info = flows.refresh(quiet, path, midday + timedelta(minutes=30))
    assert quiet.calls == 0 and info["skipped"] is True
    again = Fake(REPORT)
    flows.refresh(again, path, midday + timedelta(minutes=61))
    assert again.calls == 1


def test_on_a_weekday_evening_it_looks_every_15_minutes_until_todays_report_is_saved(tmp_path):
    path = str(tmp_path / "flows.json")
    flows.refresh(Fake(REPORT), path, NOW)  # 20:00; the saved report is 25 Nov, today is 26 Nov
    early = Fake(REPORT)
    flows.refresh(early, path, NOW + timedelta(minutes=10))
    assert early.calls == 0
    soon = Fake(REPORT)
    flows.refresh(soon, path, NOW + timedelta(minutes=16))
    assert soon.calls == 1
    # Once a row for today is saved the hourly pace returns.
    today = REPORT.replace("25-Nov-2026", "26-Nov-2026")
    later = NOW + timedelta(minutes=40)
    flows.refresh(Fake(today), path, later)
    calm = Fake(today)
    flows.refresh(calm, path, later + timedelta(minutes=20))
    assert calm.calls == 0


def test_the_evening_pace_stays_off_at_weekends_and_overnight(tmp_path):
    path = str(tmp_path / "flows.json")
    flows.refresh(Fake(REPORT), path, NOW)
    saved = flows._read(path)
    saturday = datetime(2026, 11, 28, 20, 0, tzinfo=IST)
    assert flows._waiting_for_today(saturday, saved) is False
    assert flows._waiting_for_today(datetime(2026, 11, 26, 23, 30, tzinfo=IST), saved) is False
    assert flows._waiting_for_today(datetime(2026, 11, 26, 17, 0, tzinfo=IST), saved) is True


def test_the_page_gets_only_the_newest_rows(tmp_path):
    path = tmp_path / "flows.json"
    days = [row("2026-%02d-%02d" % (1 + i // 28, 1 + i % 28)) for i in range(120)]
    path.write_text(json.dumps({"updated": NOW.isoformat(), "days": days}))
    page = flows.load(str(path))
    assert len(page["days"]) == flows.SHOW_DAYS and page["days"][-1] == days[-1]


def test_the_page_gets_a_month_by_month_roll_up_of_every_saved_session(tmp_path):
    path = tmp_path / "flows.json"
    days = [row("2026-10-30", fn=100.0, dn=-40.0), row("2026-10-31", fn=-30.0, dn=10.5), row("2026-11-02", fn=5.0, dn=5.0)]
    path.write_text(json.dumps({"updated": NOW.isoformat(), "days": days}))
    page = flows.load(str(path))
    allt = page["all"]
    assert allt["since"] == "2026-10-30" and allt["sessions"] == 3
    assert allt["months"] == [
        {"m": "2026-10", "n": 2, "fb": 20.0, "fs": 18.0, "fn": 70.0, "db": 24.0, "ds": 20.0, "dn": -29.5},
        {"m": "2026-11", "n": 1, "fb": 10.0, "fs": 9.0, "fn": 5.0, "db": 12.0, "ds": 10.0, "dn": 5.0}]


def test_the_roll_up_covers_more_than_the_ninety_days_the_page_draws_daily(tmp_path):
    path = tmp_path / "flows.json"
    days = [row("2025-%02d-%02d" % (1 + i // 25, 1 + i % 25)) for i in range(250)]   # ten 25-session "months"
    path.write_text(json.dumps({"updated": NOW.isoformat(), "days": days}))
    page = flows.load(str(path))
    assert len(page["days"]) == flows.SHOW_DAYS and page["all"]["sessions"] == 250
    assert sum(m["n"] for m in page["all"]["months"]) == 250


SEED = ("date,fii_buy_cr,fii_sell_cr,fii_net_cr,dii_buy_cr,dii_sell_cr,dii_net_cr\n"
        "2026-11-20,100.00,60.00,40.00,80.00,90.50,-10.50\n"
        "21-Nov-2026,\"1,000.50\",900.50,100.00,50.00,20.00,30.00\n"
        "2026-11-24,10,5,99,1,1,0\n"        # net is not buy minus sell: skipped, never guessed
        "2099-01-01,10,5,5,1,1,0\n"          # a date in the future: skipped
        "not a date,10,5,5,1,1,0\n")


def test_a_seed_file_in_crore_brings_older_days_and_skips_lines_it_cannot_trust(tmp_path):
    seed = tmp_path / "seed.csv"
    seed.write_text(SEED)
    rows, skipped = flows.read_seed(str(seed), today=date(2026, 11, 30))
    assert [r["d"] for r in rows] == ["2026-11-20", "2026-11-21"] and skipped == 3
    assert rows[1]["fb"] == 1000.5 and rows[0]["dn"] == -10.5
    assert flows.read_seed(str(tmp_path / "missing.csv")) == ([], 0)
    (tmp_path / "wrong.csv").write_text("date,fii_buy,fii_sell\n2026-11-20,1,2\n")
    assert flows.read_seed(str(tmp_path / "wrong.csv"))[0] == []   # columns must say they are crore


def test_the_seed_fills_dates_the_radar_lacks_and_never_replaces_a_row_the_radar_saved(tmp_path):
    mine = row("2026-11-21", fn=7.0)
    days, added = flows.add_missing([mine, row("2026-11-25")], [row("2026-11-21", fn=999.0), row("2026-11-20")])
    assert added == 1 and [d["d"] for d in days] == ["2026-11-20", "2026-11-21", "2026-11-25"]
    assert [d for d in days if d["d"] == "2026-11-21"][0]["fn"] == 7.0


def test_refresh_folds_the_seed_in_without_a_fetch_and_does_it_only_once(tmp_path):
    path, seed = tmp_path / "flows.json", tmp_path / "seed.csv"
    seed.write_text(SEED)
    first = Fake(REPORT)
    data, info = flows.refresh(first, str(path), NOW, str(seed))
    assert info["ok"] and info["seeded"] == 2 and [d["d"] for d in data["days"]] == ["2026-11-20", "2026-11-21", "2026-11-25"]
    again = Fake(REPORT)
    _, info2 = flows.refresh(again, str(path), NOW, str(seed))
    assert "seeded" not in info2 and again.calls == 0            # nothing new, and the hour has not passed


def test_a_broken_seed_file_never_stops_the_report_being_saved(tmp_path):
    seed = tmp_path / "seed.csv"
    seed.write_bytes(b"\xff\xfe not even text \x00")
    data, info = flows.refresh(Fake(REPORT), str(tmp_path / "flows.json"), NOW, str(seed))
    assert info["ok"] and [d["d"] for d in data["days"]] == ["2026-11-25"]


def test_a_seed_kept_in_lakh_is_brought_to_crore(tmp_path):
    seed = tmp_path / "lakh.csv"
    seed.write_text("Date,FII Buy (Lakh),FII Sell (Lakh),FII Net (Lakh),DII Buy (Lakh),DII Sell (Lakh),DII Net (Lakh)\n"
                    "2026-11-20,\"1,00,000.00\",60000,40000,80000,90000,-10000\n")
    spaced, _ = flows.read_seed(str(seed))         # spaced headings with the unit in brackets read the same, and so do Indian-grouped numbers
    assert spaced[0]["fb"] == 1000.0 and spaced[0]["dn"] == -100.0
    seed.write_text("date,fii_buy_lakh,fii_sell_lakh,fii_net_lakh,dii_buy_lakh,dii_sell_lakh,dii_net_lakh\n"
                    "2026-11-20,100000,60000,40000,80000,90000,-10000\n")
    rows, skipped = flows.read_seed(str(seed))
    assert skipped == 0 and rows == [{"d": "2026-11-20", "fb": 1000.0, "fs": 600.0, "fn": 400.0, "db": 800.0, "ds": 900.0, "dn": -100.0}]


def test_an_exchange_style_file_with_one_line_per_day_and_category_is_read_and_a_day_missing_a_side_is_skipped(tmp_path):
    seed = tmp_path / "long.csv"
    seed.write_text("Date,Category,Buy Value (Crores),Sell Value (Crores),Net Value (Crores)\n"
                    "20-Nov-2026,FII/FPI,\"12,000.50\",11000.25,1000.25\n"
                    "20-Nov-2026,DII,9000,8500,500\n"
                    "21-Nov-2026,DII,100,90,10\n"                 # no FII line for the day: skipped
                    "22-Nov-2026,Prop,100,90,10\n")               # neither FII nor DII: skipped
    rows, skipped = flows.read_seed(str(seed))
    assert rows == [{"d": "2026-11-20", "fb": 12000.5, "fs": 11000.25, "fn": 1000.25, "db": 9000.0, "ds": 8500.0, "dn": 500.0}]
    assert skipped == 2


def test_lines_the_seed_could_not_use_are_counted_in_the_diagnostics(tmp_path):
    path, seed = tmp_path / "flows.json", tmp_path / "seed.csv"
    seed.write_text(SEED)
    _, info = flows.refresh(Fake(REPORT), str(path), NOW, str(seed))
    assert info["seeded"] == 2 and info["seed_lines_skipped"] == 3
