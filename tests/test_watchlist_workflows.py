"""The Team Watchlist's GitHub Actions files: pinned, least-privilege, and quiet about secrets."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
RADAR = (WF / "radar.yml").read_text(encoding="utf-8")
yaml = pytest.importorskip("yaml")


def load(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["watchlist-sync.yml", "watchlist-daily.yml", "watchlist-history.yml"])
def test_the_watchlist_workflows_are_pinned_read_only_and_do_nothing_without_a_project(name):
    text = (WF / name).read_text(encoding="utf-8")
    wf = load(name)
    assert wf["permissions"] == {"contents": "read"}
    group = "watchlist-history" if name == "watchlist-history.yml" else "watchlist"
    assert wf["concurrency"] == {"group": group, "cancel-in-progress": False}
    (job,) = wf["jobs"].values()
    assert job["if"] == "vars.SUPABASE_URL != ''"
    for step in job["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", step["uses"]), "an action is pinned to a full commit"
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"schedule", "workflow_dispatch"}, "no pull_request or push trigger can run it with secrets"
    assert "git push" not in text and "git commit" not in text, "it only reads the repository"
    assert "echo ${{ secrets" not in text and "set -x" not in text


@pytest.mark.parametrize("name,command", [("watchlist-sync.yml", "python -m radar.watchlist_sync"), ("watchlist-daily.yml", "python -m radar.watchlist_sync --daily")])
def test_the_secret_is_given_to_one_step_and_only_by_name(name, command):
    wf = load(name)
    (job,) = wf["jobs"].values()
    holders = [s for s in job["steps"] if "env" in s]
    assert len(holders) == 1 and holders[0]["run"] == command
    env = holders[0]["env"]
    assert env["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["SUPABASE_URL"] == "${{ vars.SUPABASE_URL }}", "the address is not a secret, so it is a variable"
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", (WF / name).read_text(encoding="utf-8"))
    assert "pip install -r requirements.txt" in [s.get("run") for s in job["steps"]]


def test_the_daily_pass_runs_in_the_quiet_hours_after_the_exchanges_publish():
    on = load("watchlist-daily.yml").get(True) or load("watchlist-daily.yml").get("on")
    (cron,) = [c["cron"] for c in on["schedule"]]
    minute, hour, *rest = cron.split()
    assert rest == ["*", "*", "*"] and int(hour) == 20, "20:05 UTC is 01:35 IST"
    assert load("watchlist-daily.yml")["jobs"]["daily"]["timeout-minutes"] > load("watchlist-sync.yml")["jobs"]["sync"]["timeout-minutes"]


def test_the_radar_starts_the_watchlist_sync_last_without_ever_blocking_its_own_chain():
    steps = load("radar.yml")["jobs"]["run"]["steps"]
    names = [s.get("name") for s in steps]
    assert names.index("Start the watchlist sync when due") == len(steps) - 1 and names.index("Start the next run") < len(steps) - 1
    step = steps[-1]
    assert step["continue-on-error"] is True and "vars.SUPABASE_URL != ''" in step["if"] and "vars.WATCHLIST_SYNC != 'off'" in step["if"]
    assert "secrets." not in step["run"] and "secrets." not in str(step.get("env")), "the trigger reads no secrets"
    assert "radar.cadence watchlist" in step["run"] and "gh workflow run watchlist-sync.yml" in step["run"]
    assert load("radar.yml")["permissions"]["actions"] == "write", "needed to start the sync"


def test_the_radars_own_steps_and_schedule_are_untouched():
    steps = load("radar.yml")["jobs"]["run"]["steps"]
    assert [s.get("name") for s in steps][:5] == [None, None, None, "Check sources and rebuild the site", "Keep page snapshots for debugging"]
    assert "python -m radar.run" in steps[3]["run"] and 'cron: "33 * * * *"' in RADAR
    assert "SUPABASE" not in steps[3].get("run", "")
    env = steps[3]["env"]
    assert sorted(k for k in env if "SUPABASE" in k) == ["SUPABASE_PUBLISHABLE_KEY", "SUPABASE_URL"], "the page build gets the two public values only"
    assert all(str(env[k]).startswith("${{ vars.") for k in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY")), "both are variables, not secrets"
    assert "SUPABASE_SECRET_KEY" not in str(steps[3]) and "GEMINI" not in str(steps[3]), "the radar step never sees the secret key"


def test_the_history_load_has_its_own_queue_a_budget_that_fits_the_job_and_only_the_secrets_it_needs():
    from radar import watchlist_sync as sync
    wf = load("watchlist-history.yml")
    (job,) = wf["jobs"].values()
    assert wf["concurrency"]["group"] != load("watchlist-sync.yml")["concurrency"]["group"], "it must never hold up the five-minute sync"
    assert job["timeout-minutes"] * 60 > sync.HISTORY.history_s + 600, "the run stops itself before the job is cut off"
    assert job["timeout-minutes"] <= 360, "GitHub's own limit for one job"
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"] == "python -m radar.watchlist_sync --history"
    assert set(holder["env"]) == {"SUPABASE_URL", "SUPABASE_SECRET_KEY", "WATCHLIST_NSE_ANNOUNCEMENTS", "WATCHLIST_FILINGS_DAYS"}, "no AI key: it never calls the AI"
    assert holder["env"]["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}"
    on = wf.get(True) or wf.get("on")
    (cron,) = [c["cron"] for c in on["schedule"]]
    assert cron.split()[1] == "*/6", "every six hours: each run carries on where the last stopped"
