"""The dashboard's data is published behind the sign-in by the same runs that build the page. These check what is sent, what is never sent, and
that nothing here can stop a run."""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from radar import snapshots
from radar.run import IST
from radar.site import SiteBuild, build_site
from radar.watchlist_store import Store, StoreError
from watchlist_fakes import FakeResp, FakeSupabase

KEY = "sb_secret_" + "k" * 30
ENV = {"SUPABASE_URL": "https://abcdefghijkl.supabase.co", "SUPABASE_SECRET_KEY": KEY}


def build(payload=None, history=None):
    return SiteBuild("gated", payload if payload is not None else {"companies": [{"n": "Acme Ltd"}], "market": None, "watchlist": False}, history)


def test_one_row_is_published_and_the_page_is_told_the_watchlist_desk_exists():
    rows = snapshots.rows_for({"companies": [], "watchlist": False}, None)
    assert rows == [{"id": "latest", "payload": {"companies": [], "watchlist": True}}]


def test_the_banker_record_travels_as_its_own_row_so_the_main_bundle_stays_small():
    rows = snapshots.rows_for({"companies": []}, {"deals": [[1, 2]]})
    assert [r["id"] for r in rows] == ["latest", "bankers_history"] and rows[1]["payload"] == {"deals": [[1, 2]]}
    assert "deals" not in rows[0]["payload"]


def test_publishing_sends_one_upsert_with_the_secret_in_the_apikey_header_only(capsys):
    fake = FakeSupabase()
    out = snapshots.publish(build(history={"deals": []}), store=Store(ENV["SUPABASE_URL"], KEY, session=fake))
    assert out["ok"] is True and out["rows"] == 2 and out["bytes"] > 0
    (call,) = fake.calls
    assert call["method"] == "POST" and call["url"].endswith("/rest/v1/dashboard_snapshots")
    assert call["params"]["on_conflict"] == "id" and "merge-duplicates" in call["headers"]["Prefer"]
    assert call["headers"]["apikey"] == KEY and "Authorization" not in call["headers"], "the new secret key goes in apikey and nowhere else"
    assert [r["id"] for r in call["body"]] == ["latest", "bankers_history"]
    shown = capsys.readouterr()
    assert KEY not in shown.out + shown.err and "Acme" not in shown.out + shown.err, "the run log carries counts, never data or the key"
    assert "published 2 row(s)" in shown.out


def test_nothing_is_sent_without_both_settings_and_a_missing_setting_is_not_an_error():
    assert snapshots.publish(build(), env={}) == {"ok": False, "rows": 0, "bytes": 0, "note": "not configured"}
    assert snapshots.publish(build(), env={"SUPABASE_URL": ENV["SUPABASE_URL"]})["note"] == "not configured"


def test_a_publishable_key_in_the_secret_slot_is_refused_before_anything_is_sent(capsys):
    fake = FakeSupabase()
    out = snapshots.publish(build(), env={**ENV, "SUPABASE_SECRET_KEY": "sb_publishable_" + "a" * 30})
    assert out["ok"] is False and "publishable" in out["note"] and fake.calls == []
    assert "sb_publishable_" not in capsys.readouterr().out


@pytest.mark.parametrize("status", [401, 403, 404, 400])
def test_a_refusal_is_reported_as_a_status_code_and_never_raises(status, capsys):
    fake = FakeSupabase([FakeResp(status, json.dumps({"code": "42501", "message": "permission denied for table dashboard_snapshots"}))])
    out = snapshots.publish(build(), store=Store(ENV["SUPABASE_URL"], KEY, session=fake))
    assert out["ok"] is False and out["rows"] == 0
    text = capsys.readouterr().out
    assert "not published" in text and "Acme" not in text and KEY not in text


def test_a_network_error_is_reported_by_name_and_does_not_stop_the_run():
    class Boom:
        def request(self, *a, **k):
            raise RuntimeError("socket on fire")
    store = Store(ENV["SUPABASE_URL"], KEY, session=Boom())
    store._sleep = lambda s: None
    out = snapshots.publish(build(), store=store)
    assert out["ok"] is False and "socket" not in out["note"]


def test_a_row_over_the_limit_is_reported_here_not_refused_by_the_database(capsys):
    fake = FakeSupabase()
    big = {"companies": [{"n": "x" * 200}] * 20000}
    out = snapshots.publish(build(big), store=Store(ENV["SUPABASE_URL"], KEY, session=fake))
    assert out["ok"] is False and "limit" in out["note"] and fake.calls == [] and "Acme" not in capsys.readouterr().out


def test_a_real_page_build_publishes_the_same_data_the_page_would_have_carried(tmp_path):
    fake = FakeSupabase()
    state = {"seen": {"acme ltd|drhp_filed": {"company": "Acme Ltd", "event": "drhp_filed", "segment": "mainboard", "exchange": "NSE", "filed_on": "2026-11-20",
                                              "first_seen": "2026-11-20T10:00:00+05:30", "sources": {}, "official_url": "", "documents": [], "info": {},
                                              "alerted": False, "baseline": False}}}
    env = {"SUPABASE_URL": "https://abcdefghijkl.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_" + "A" * 24}
    built = build_site(state, str(tmp_path / "index.html"), datetime(2026, 11, 26, 12, 0, tzinfo=IST), env=env)
    out = snapshots.publish(built, store=Store(ENV["SUPABASE_URL"], KEY, session=fake))
    assert out["ok"] and "Acme Ltd" not in (tmp_path / "index.html").read_text(encoding="utf-8")
    (call,) = fake.calls
    latest = call["body"][0]["payload"]
    assert latest["companies"][0]["n"] == "Acme Ltd" and latest["watchlist"] is True
    assert set(latest) >= {"companies", "sectors", "market", "ipos", "listings", "flows", "bankers", "health", "whatsapp", "directories", "history"}
    assert 0 < out["bytes"] < snapshots.MAX_BYTES


def test_both_workers_publish_right_after_building_the_page():
    import inspect
    from radar import market_job, run
    for mod in (run, market_job):
        src = inspect.getsource(mod)
        assert "snapshots.publish(built)" in src and src.index("built = build_site(") < src.index("snapshots.publish(built)"), mod.__name__
