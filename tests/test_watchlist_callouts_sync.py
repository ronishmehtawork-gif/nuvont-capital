"""The daily run deletes team call-outs written more than 180 days ago, and only that. The database is a stand-in; nothing is fetched."""
from __future__ import annotations

from datetime import timedelta

import radar.watchlist_store as ws
from tests.test_watchlist_sync import MemStore, NOW, run, world


class CalloutStore(MemStore):
    """MemStore that really deletes call-outs, as the table would."""

    def delete(self, table, params):
        super().delete(table, params)
        if table == "team_callouts":
            cut = params["created_at"].removeprefix("lt.")
            self.t[table] = [r for r in self.t[table] if str(r["created_at"]) >= cut]


def iso(days_ago: float) -> str:
    from datetime import timezone
    return (NOW - timedelta(days=days_ago)).astimezone(timezone.utc).isoformat(timespec="seconds")


def with_callouts(*ages: float) -> CalloutStore:
    db = CalloutStore()
    db.t.update(world().t)
    db.t["team_callouts"] = [{"id": i + 1, "created_at": iso(a), "note": f"Invented note {i}", "ticker": "RELIANCE"} for i, a in enumerate(ages)]
    return db


def test_the_daily_run_deletes_only_call_outs_older_than_180_days_and_logs_counts(capsys):
    db = with_callouts(1, 179, 181, 400)
    code, _ = run(db, argv=["--daily"])
    assert code == 0
    assert [r["id"] for r in db.t["team_callouts"]] == [1, 2], "the two newer ones stay"
    cut = iso(180)
    assert ("team_callouts", {"created_at": f"lt.{cut}"}) in db.deleted
    out = capsys.readouterr().out
    assert "callouts_pruned=2" in out and "callouts_pruned_before_days=180" in out
    assert "Invented note" not in out and "RELIANCE" not in out.split("watchlist sync")[-1], "counts only: no note and no ticker in the log"


def test_nothing_is_deleted_when_nothing_is_old(capsys):
    db = with_callouts(1, 90)
    run(db, argv=["--daily"])
    assert len(db.t["team_callouts"]) == 2 and not [1 for t, _ in db.deleted if t == "team_callouts"]
    assert "callouts_pruned=0" in capsys.readouterr().out


def test_a_regular_run_never_touches_call_outs():
    db = with_callouts(400)
    run(db)
    assert len(db.t["team_callouts"]) == 1 and not db.deleted


def test_before_the_sql_is_applied_the_daily_run_carries_on_and_says_so_in_counts(capsys):
    db = world()   # no team_callouts table: the store answers 404 as PostgREST does
    code, _ = run(db, argv=["--daily"])
    assert code == 0
    out = capsys.readouterr().out
    assert "callouts_off=1" in out and "steps_failed" not in out
    assert any(t == "announcements" for t, _ in db.deleted), "the other prunes still ran"


def test_an_outage_is_passed_up_like_the_other_prunes(capsys):
    class Down(CalloutStore):
        def rows(self, table):
            if table == "team_callouts":
                raise ws.StoreError(503, "")
            return super().rows(table)
    db = Down()
    db.t.update(world().t)
    db.t["team_callouts"] = []
    run(db, argv=["--daily"])
    assert "steps_failed=1" in capsys.readouterr().out
