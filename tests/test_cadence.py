"""How often the radar runs and when the stock prices are fetched again."""
import json
from datetime import datetime, timedelta

from radar import cadence as c
from radar import run as radar_run

IST = c.IST


def at(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=IST)  # 26 Nov 2026 is a Thursday, 28 Nov a Saturday


def test_the_radar_runs_day_and_night_and_slows_down_after_hours():
    assert c.next_delay_minutes(at(26, 11)) == 8  # Indian market open
    assert c.next_delay_minutes(at(26, 8)) == 30 and c.next_delay_minutes(at(26, 18)) == 30
    assert c.next_delay_minutes(at(26, 23)) == 30 and c.next_delay_minutes(at(26, 3)) == 30
    assert c.next_delay_minutes(at(28, 2)) == 60 and c.next_delay_minutes(at(28, 11)) == 60  # Saturday
    assert c.next_delay_minutes(at(29, 20)) == 60     # Sunday
    assert c.next_delay_minutes(at(30, 3)) == 30      # Monday before the market opens


def test_stock_prices_are_refetched_often_while_the_market_is_open():
    fresh = {"asof": "2026-11-26", "live": True, "updated": at(26, 11, 0).isoformat()}
    assert c.market_due(at(26, 11, 5), fresh) is False
    assert c.market_due(at(26, 11, 13), fresh) is True
    assert c.market_due(at(26, 11), None) is True
    assert c.market_due(at(26, 11), {"asof": "2026-11-25"}) is True  # no timestamp: fetch


def test_the_day_is_settled_once_after_the_close_then_left_alone():
    live = {"asof": "2026-11-26", "live": True, "updated": at(26, 15, 40).isoformat()}
    assert c.market_due(at(26, 16, 0), live) is True  # saved mid-session: fetch the finished day
    final = {"asof": "2026-11-26", "live": False, "updated": at(26, 16, 0).isoformat()}
    assert c.market_due(at(26, 17, 0), final) is False
    assert c.market_due(at(26, 17, 0), {"asof": "2026-11-25", "live": False, "updated": at(26, 9, 0).isoformat()}) is True
    assert c.market_due(at(27, 3, 0), final) is False
    assert c.market_due(at(27, 6, 0), final) is True  # more than 12 hours old


def test_a_weekend_does_not_refetch_a_finished_friday_every_hour():
    friday = {"asof": "2026-11-27", "live": False, "updated": at(27, 16, 0).isoformat()}
    assert c.market_due(at(28, 11), friday) is False


def test_a_failed_refresh_is_written_to_the_log_and_a_crash_is_contained(monkeypatch, tmp_path, capsys):
    calls = []
    monkeypatch.setattr(radar_run.market_data, "refresh",
                        lambda make, mp, up, now: (calls.append(1), (None, {"ok": False, "note": "kept previous data: x"}))[1])
    monkeypatch.setattr(radar_run.diag, "record", lambda *a, **k: None)
    market = str(tmp_path / "market.json")
    radar_run.refresh_market(market, at(26, 11))
    radar_run.refresh_market(market, at(26, 12))
    out = capsys.readouterr().out
    assert len(calls) == 2 and out.count("Market data problem") == 2 and "kept previous data" in out
    monkeypatch.setattr(radar_run.market_data, "refresh", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    radar_run.refresh_market(market, at(27, 13))  # must not raise


def test_nothing_is_fetched_when_the_data_is_fresh(monkeypatch, tmp_path):
    market = tmp_path / "market.json"
    now = at(26, 11, 5)
    market.write_text(json.dumps({"stocks": [1], "clusters": [1], "asof": "2026-11-26", "live": True,
                                  "updated": at(26, 11, 0).isoformat()}))
    monkeypatch.setattr(radar_run.market_data, "refresh", lambda *a: (_ for _ in ()).throw(AssertionError("fetched")))
    radar_run.refresh_market(str(market), now)
    assert now - at(26, 11, 0) < timedelta(minutes=12)


def test_every_run_in_market_hours_refreshes_the_prices():
    # A run starts BUSY_EVERY minutes plus its own run time after the last one; the price refresh must be due by then.
    assert c.LIVE_EVERY < c.BUSY_EVERY + 1


# ---- the Team Watchlist sync is started from the radar's run ------------------------------------------------------

def test_the_watchlist_sync_runs_often_in_the_session_and_rarely_at_night():
    def due(now, minutes_since, running=False):
        return c.watchlist_due(now, (now - timedelta(minutes=minutes_since)).isoformat(), running)
    assert due(at(26, 11), 16) and not due(at(26, 11), 14)                        # market open: every 15 minutes
    assert due(at(26, 18), 31) and not due(at(26, 18), 29)                        # weekday evening: every 30
    assert due(at(26, 8), 31) and not due(at(26, 8), 20)
    assert due(at(26, 3), 121) and not due(at(26, 3), 100)                        # night: every 2 hours
    assert due(at(28, 11), 121) and not due(at(28, 11), 60)                       # Saturday: every 2 hours
    assert not due(at(26, 11), 500, running=True), "never a second sync while one is queued or running"


def test_the_watchlist_sync_starts_when_there_is_no_record_of_a_last_one():
    for last in ("", None, "not a date"):
        assert c.watchlist_due(at(26, 11), last, False) is True
    assert c.watchlist_due(at(26, 11), "2026-11-26T05:00:00Z", False) is True       # GitHub's own timestamp style


def test_the_cadence_command_answers_yes_or_no_and_still_prints_the_radar_delay(capsys):
    assert c.main(["watchlist", "", "0"]) == 0 and capsys.readouterr().out.strip() == "yes"
    assert c.main(["watchlist", "", "1"]) == 0 and capsys.readouterr().out.strip() == "no"
    assert c.main([]) == 0 and capsys.readouterr().out.strip().isdigit()


def test_the_research_drain_runs_every_four_hours_and_once_after_the_quota_reset():
    def due(now, minutes_since, running=False):
        return c.research_due(now, (now - timedelta(minutes=minutes_since)).isoformat(), running)
    assert due(at(26, 11), 241) and not due(at(26, 11), 200)                   # every four hours
    assert due(at(26, 13, 45), 60), "last run started 12:45, before the 13:30 reset: start one now"
    assert not due(at(26, 13, 35), 60), "ten minutes' grace after the reset"
    assert not due(at(26, 15), 60), "the run after the reset has already started (14:00)"
    assert not due(at(26, 11), 999, running=True), "never while a drain or a backfill is queued or running"
    for last in ("", None, "not a date"):
        assert c.research_due(at(26, 11), last, False) is True
    assert c.main(["research", "", "1"]) == 0


def test_the_research_command_answers_yes_or_no(capsys):
    assert c.main(["research", "", "0"]) == 0 and capsys.readouterr().out.strip() == "yes"
    assert c.main(["research", "", "1"]) == 0 and capsys.readouterr().out.strip() == "no"


def test_the_deals_job_is_started_once_for_each_evening_slot_on_weekdays_only():
    def due(now, last=None, running=False):
        return c.deals_due(now, None if last is None else last.isoformat(), running)
    assert not due(at(26, 11)) and not due(at(26, 18, 49)), "nothing before the first slot (18:50), even with no earlier run"
    assert due(at(26, 18, 50)) and due(at(26, 19, 5), at(26, 17, 0)), "the first slot passed and the last run started before it"
    assert not due(at(26, 19, 5), at(26, 18, 51)), "a run that started after the slot has taken it"
    assert due(at(26, 19, 25), at(26, 18, 51)) and not due(at(26, 19, 40), at(26, 19, 26)), "then the next slot"
    assert due(at(26, 20, 15), at(26, 19, 26)) and due(at(26, 21, 30), at(26, 20, 16))
    assert not due(at(26, 21, 31), at(26, 21, 30)) and not due(at(26, 23, 59), at(26, 21, 31)), "nothing after the last slot"
    assert due(at(26, 23, 59), at(26, 20, 16)), "a late radar run still starts the last slot, once"
    assert not due(at(27, 0, 30), at(26, 21, 31)), "after midnight it is a new day with no slot passed"
    assert not due(at(26, 19, 0), None, running=True), "never while one is queued or running"
    for last in ("", None, "not a date"):
        assert c.deals_due(at(26, 19), last, False) is True
    assert not due(at(28, 19)) and not due(at(29, 19)), "no weekend runs (28 and 29 Nov 2026 are Saturday and Sunday)"
    assert due(at(30, 19), at(26, 21, 31)), "Monday evening, the first slot of a new day"


def test_the_deals_command_answers_yes_or_no(capsys, monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return at(26, 19, 30).astimezone(tz)
    monkeypatch.setattr(c, "datetime", Frozen)
    assert c.main(["deals", "", "0"]) == 0 and capsys.readouterr().out.strip() == "yes"
    assert c.main(["deals", "", "1"]) == 0 and capsys.readouterr().out.strip() == "no"
    assert c.main(["deals", at(26, 19, 26).isoformat(), "0"]) == 0 and capsys.readouterr().out.strip() == "no"
