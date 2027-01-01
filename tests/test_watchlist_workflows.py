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
    research = ["python -m radar.research_worker"] if name == "watchlist-daily.yml" else []
    assert [h["run"] for h in holders] == [command] + research, "the daily file adds one more holder: the Research Desk worker, last, and never the others"
    for h in holders:
        assert h["env"]["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and h["env"]["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
        assert h["env"]["SUPABASE_URL"] == "${{ vars.SUPABASE_URL }}"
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
    assert sorted(k for k in env if "SUPABASE" in k) == ["SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "SUPABASE_URL"]
    assert all(str(env[k]).startswith("${{ vars.") for k in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY")), "the two public values are variables, not secrets"
    assert "GEMINI" not in str(steps[3]), "the radar step never sees the other secrets"


@pytest.mark.parametrize("name,job,command", [("radar.yml", "run", "python -m radar.run"), ("market.yml", "market", "python -m radar.market_job")])
def test_the_page_builds_run_behind_the_gate_and_hand_the_secret_over_by_name_to_that_one_step_only(name, job, command):
    wf = load(name)
    holders = [s for s in wf["jobs"][job]["steps"] if "SUPABASE_SECRET_KEY" in str(s.get("env", ""))]
    assert len(holders) == 1 and holders[0]["run"] == command, "one step holds the secret: the one that builds the page and publishes its data"
    env = holders[0]["env"]
    assert env["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and env["SUPABASE_URL"] == "${{ vars.SUPABASE_URL }}"
    assert env["SUPABASE_PUBLISHABLE_KEY"] == "${{ vars.SUPABASE_PUBLISHABLE_KEY }}"
    assert env["RADAR_REQUIRE_GATE"] == "1", "a build that cannot set up the gate makes a page with no data, never one with the data in it"
    text = (WF / name).read_text(encoding="utf-8")
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}", text) and "echo ${{ secrets" not in text and "set -x" not in text
    for step in wf["jobs"][job]["steps"]:
        if step is not holders[0]:
            assert "secrets.SUPABASE" not in str(step), "no other step sees it"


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


# ---- Upstox: the optional token, the live job, the universe job, and the radar step that starts the live job -------------------------

TOKEN = "UPSTOX_ANALYTICS_TOKEN"
TOKEN_REF = "${{ secrets.UPSTOX_ANALYTICS_TOKEN }}"


def pinned(job):
    for step in job["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40}", step["uses"]), "an action is pinned to a full commit"


def test_the_optional_upstox_token_goes_by_name_to_the_sync_and_the_daily_pass_and_to_no_other_step():
    for name, command in (("watchlist-sync.yml", "python -m radar.watchlist_sync"), ("watchlist-daily.yml", "python -m radar.watchlist_sync --daily")):
        (job,) = load(name)["jobs"].values()
        holders = [s for s in job["steps"] if TOKEN in str(s.get("env", ""))]
        assert len(holders) == 1 and holders[0]["run"] == command, "one step holds it: the one that asks for prices"
        assert holders[0]["env"][TOKEN] == TOKEN_REF, "by name only, never a literal"
    history = load("watchlist-history.yml")
    assert TOKEN not in str(history), "the history load never asks Upstox"


def test_the_live_job_has_its_own_queue_a_budget_that_fits_the_job_and_only_the_secrets_it_needs():
    from radar import watchlist_sync as sync
    text = (WF / "watchlist-live.yml").read_text(encoding="utf-8")
    wf = load("watchlist-live.yml")
    (job,) = wf["jobs"].values()
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    assert wf["concurrency"] == {"group": "watchlist-live", "cancel-in-progress": False}
    for other in ("watchlist-sync.yml", "watchlist-daily.yml", "watchlist-history.yml"):
        assert wf["concurrency"]["group"] != load(other)["concurrency"]["group"], "it never holds up another job, and none holds it up"
    pinned(job)
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"workflow_dispatch"}, "no schedule of its own (the radar starts it) and no pull_request or push trigger"
    assert job["timeout-minutes"] * 60 >= sync.LIVE_MAX_S + 600, "the run stops itself before the job is cut off"
    assert job["timeout-minutes"] <= 360, "GitHub's own limit for one job"
    assert sync.LIVE.live_s == sync.LIVE_MAX_S and sync.LIVE_EVERY_S == 300, "five-minute rounds"
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"] == "python -m radar.watchlist_sync --live"
    assert holder["env"] == {"SUPABASE_URL": "${{ vars.SUPABASE_URL }}", "SUPABASE_SECRET_KEY": "${{ secrets.SUPABASE_SECRET_KEY }}", TOKEN: TOKEN_REF}, "no AI key, nothing else"
    assert "pip install -r requirements.txt" in [s.get("run") for s in job["steps"]]
    assert "git push" not in text and "git commit" not in text and "echo ${{ secrets" not in text and "set -x" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}", text)


def test_the_universe_job_is_started_by_hand_only_reads_the_repository_and_holds_one_secret_by_name():
    text = (WF / "watchlist-universe.yml").read_text(encoding="utf-8")
    wf = load("watchlist-universe.yml")
    (job,) = wf["jobs"].values()
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"workflow_dispatch"}, "a person starts it, nothing else can"
    assert on["workflow_dispatch"]["inputs"]["dry_run"]["type"] == "boolean" and on["workflow_dispatch"]["inputs"]["dry_run"]["default"] is False
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    assert wf["concurrency"] == {"group": "watchlist-universe", "cancel-in-progress": False}
    pinned(job)
    assert job["timeout-minutes"] <= 60
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"].startswith("python -m radar.upstox_universe")
    assert holder["env"] == {"SUPABASE_URL": "${{ vars.SUPABASE_URL }}", "SUPABASE_SECRET_KEY": "${{ secrets.SUPABASE_SECRET_KEY }}"}, "no Upstox token: the instrument files are public"
    assert "inputs.dry_run" in holder["run"] and "inputs." not in holder["run"].replace("inputs.dry_run", ""), "only the yes/no box reaches the command line"
    assert "git push" not in text and "echo ${{ secrets" not in text and "set -x" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}", text)


def test_the_token_is_only_ever_written_as_a_secret_reference_and_never_echoed():
    allowed = (f"{TOKEN}: {TOKEN_REF}", f"UPSTOX_TOKEN_SET: ${{{{ secrets.{TOKEN} != '' }}}}")
    for path in sorted(WF.glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if TOKEN not in line or line.lstrip().startswith("#"):
                continue
            # the name may appear in a printed sentence ("the secret is not set"); its value only as a secret reference in an env entry
            assert line.strip() in allowed or (line.lstrip().startswith("echo ") and "$" not in line and "{{" not in line), f"{path.name}: {line.strip()}"
        assert not re.search(r"\$\{?UPSTOX_ANALYTICS_TOKEN", text), f"{path.name} reads the token's value in a script"
        assert not re.search(r"echo[^\n]*(\$\{\{\s*secrets\.|\$\{?[A-Z_]*(TOKEN|SECRET)[A-Z_]*)", text), f"{path.name} echoes a secret"
        assert not re.search(r"Bearer\s+[A-Za-z0-9._-]{20,}", text)


def live_step():
    steps = load("radar.yml")["jobs"]["run"]["steps"]
    names = [s.get("name") for s in steps]
    assert names.index("Start the live quotes when due") < names.index("Start the bulk and block deals when due") < names.index("Start the watchlist sync when due"), "the sync stays last"
    assert names.index("Start the watchlist sync when due") == len(steps) - 1
    return steps[names.index("Start the live quotes when due")]


def test_the_radar_starts_the_live_job_only_when_the_token_exists_and_never_reads_its_value():
    step = live_step()
    assert step["continue-on-error"] is True, "never blocks the radar's own chain"
    assert "vars.SUPABASE_URL != ''" in step["if"] and "vars.WATCHLIST_SYNC != 'off'" in step["if"]
    assert step["env"]["UPSTOX_TOKEN_SET"] == "${{ secrets.UPSTOX_ANALYTICS_TOKEN != '' }}", "the radar learns true or false, nothing more"
    assert "$" + TOKEN not in step["run"] and "${" + TOKEN not in step["run"] and "secrets." not in step["run"] and TOKEN not in step["env"], "the script never touches the value"
    assert "radar.cadence live" in step["run"] and "gh workflow run watchlist-live.yml" in step["run"]
    assert "gh run list --workflow watchlist-live.yml" in step["run"], "never a second one while one is queued or running"
    assert load("radar.yml")["permissions"]["actions"] == "write", "needed to start it"


def run_live_step(tmp_path, *, token_set, running, answer):
    """Run the step's shell with a pretend gh and python that record what they were asked, and no network."""
    import os
    import subprocess
    log = tmp_path / "calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        '#!/bin/bash\necho "gh $*" >> "$CALLS"\n'
        'if [ "$1" = "run" ] && [ "$2" = "list" ]; then echo "$RUNNING"; fi\n', encoding="utf-8")
    (bin_dir / "python").write_text('#!/bin/bash\necho "python $*" >> "$CALLS"\necho "$ANSWER"\n', encoding="utf-8")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(live_step()["run"], encoding="utf-8")
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "CALLS": str(log), "RUNNING": str(running), "ANSWER": answer,
           "UPSTOX_TOKEN_SET": "true" if token_set else "false", "GITHUB_REF_NAME": "main"}
    done = subprocess.run(["bash", "-e", str(script)], env=env, capture_output=True, text=True, timeout=30)
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return done, calls


def test_without_the_token_the_radar_step_ends_quietly_and_calls_nothing(tmp_path):
    done, calls = run_live_step(tmp_path, token_set=False, running=0, answer="yes")
    assert done.returncode == 0 and calls == [] and "not set" in done.stdout


def test_with_the_token_the_radar_step_starts_the_live_job_only_when_it_is_due_and_not_already_running(tmp_path):
    (tmp_path / "a").mkdir()
    done, calls = run_live_step(tmp_path / "a", token_set=True, running=0, answer="yes")
    assert done.returncode == 0 and "python -m radar.cadence live 0" in calls and "gh workflow run watchlist-live.yml --ref main" in calls
    (tmp_path / "b").mkdir()
    done, calls = run_live_step(tmp_path / "b", token_set=True, running=1, answer="no")
    assert done.returncode == 0 and "python -m radar.cadence live 1" in calls and not any(c.startswith("gh workflow run") for c in calls)
    assert "not due" in done.stdout
    (tmp_path / "c").mkdir()
    done, calls = run_live_step(tmp_path / "c", token_set=True, running=2, answer="no")
    assert "python -m radar.cadence live 1" in calls, "two queued or running count as running"


def test_the_research_backfill_is_started_by_hand_has_its_own_queue_and_a_budget_inside_the_job():
    from radar import research_worker as rw
    text = (WF / "research-backfill.yml").read_text(encoding="utf-8")
    wf = load("research-backfill.yml")
    (job,) = wf["jobs"].values()
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"workflow_dispatch"}, "a person starts it, nothing else can"
    box = on["workflow_dispatch"]["inputs"]["max_new"]
    assert box["type"] == "number" and 1 <= box["default"] <= rw.CEILING_NEW
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    assert wf["concurrency"] == {"group": "research-backfill", "cancel-in-progress": False}
    assert wf["concurrency"]["group"] not in {load(n)["concurrency"]["group"] for n in ("watchlist-sync.yml", "watchlist-daily.yml", "watchlist-history.yml")}, "it never holds up the price sync"
    pinned(job)
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"] == "python -m radar.research_worker"
    env = holder["env"]
    assert set(env) == {"SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL", "RESEARCH_MAX_NEW", "RESEARCH_BUDGET_MINUTES", "OPENAI_API_KEY", "OPENAI_MODEL", "RESEARCH_OPENAI_MAX_CALLS"}
    assert env["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and env["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["RESEARCH_MAX_NEW"] == "${{ inputs.max_new }}", "the box reaches the worker as an environment value, never inside a shell command"
    minutes = int(env["RESEARCH_BUDGET_MINUTES"])
    assert minutes <= rw.CEILING_MINUTES and job["timeout-minutes"] > minutes + 15 and job["timeout-minutes"] <= 360, "the worker stops itself before the job is cut off"
    assert "inputs." not in holder["run"] and "git push" not in text and "echo ${{ secrets" not in text and "set -x" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", text)
    assert "pip install -r requirements.txt" in [s.get("run") for s in job["steps"]]


def test_the_research_drain_runs_by_itself_every_few_hours_sharing_the_backfills_queue_and_stops_inside_the_job():
    from radar import research_worker as rw
    text = (WF / "research-drain.yml").read_text(encoding="utf-8")
    wf = load("research-drain.yml")
    (job,) = wf["jobs"].values()
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"schedule", "workflow_dispatch"}
    (cron,) = [c["cron"] for c in on["schedule"]]
    minute, hour = cron.split()[:2]
    assert minute not in ("0", "30") and hour.startswith("*/") and 4 <= int(hour[2:]) <= 12, "a few times a day, off the busy marks"
    assert wf["concurrency"] == {"group": "research-backfill", "cancel-in-progress": False}, "one research run at a time, whoever started it"
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    pinned(job)
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"] == "python -m radar.research_worker"
    env = holder["env"]
    assert set(env) == {"SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL", "RESEARCH_MAX_NEW", "RESEARCH_BUDGET_MINUTES", "RESEARCH_RETRY_DOWNLOADS", "OPENAI_API_KEY", "OPENAI_MODEL", "RESEARCH_OPENAI_MAX_CALLS"}
    assert "RESEARCH_SKIP_HOSTS" not in env, "BSE SME files are read on GitHub's servers now, from BSE's main site"
    assert env["RESEARCH_RETRY_DOWNLOADS"] == "${{ inputs.retry_downloads && '1' || '' }}" and on["workflow_dispatch"]["inputs"]["retry_downloads"]["default"] is False
    assert env["RESEARCH_MAX_NEW"] == "${{ inputs.max_new || '25' }}" and 1 <= int(on["workflow_dispatch"]["inputs"]["max_new"]["default"]) <= rw.CEILING_NEW
    assert int(env["RESEARCH_BUDGET_MINUTES"]) <= rw.CEILING_MINUTES and job["timeout-minutes"] > int(env["RESEARCH_BUDGET_MINUTES"]) + 15 and job["timeout-minutes"] <= 360
    assert "inputs." not in holder["run"] and "git push" not in text and "set -x" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", text)


def test_the_daily_research_step_has_its_own_time_budget_inside_its_step_limit():
    from radar import research_worker as rw
    wf = load("watchlist-daily.yml")
    (job,) = wf["jobs"].values()
    (step,) = [s for s in job["steps"] if s.get("run") == "python -m radar.research_worker"]
    assert 0 < int(step["env"]["RESEARCH_BUDGET_MINUTES"]) < step["timeout-minutes"] <= 25 and int(step["env"]["RESEARCH_BUDGET_MINUTES"]) <= rw.CEILING_MINUTES


def test_the_radar_starts_the_research_drain_when_due_and_reads_no_secrets():
    steps = load("radar.yml")["jobs"]["run"]["steps"]
    names = [s.get("name") for s in steps]
    step = steps[names.index("Start the research drain when due")]
    assert names.index("Start the next run") < names.index("Start the research drain when due") < names.index("Start the watchlist sync when due")
    assert step["continue-on-error"] is True and "vars.RESEARCH_DRAIN != 'off'" in step["if"] and "vars.SUPABASE_URL != ''" in step["if"]
    assert "secrets." not in step["run"] and "secrets." not in str(step.get("env"))
    assert "radar.cadence research" in step["run"] and "gh workflow run research-drain.yml" in step["run"] and "research-backfill.yml" in step["run"]


def test_the_spare_bse_sme_reader_runs_only_on_the_self_hosted_runner_only_by_hand_and_only_for_bse_sme_files():
    from radar import research_worker as rw
    text = (WF / "research-bse.yml").read_text(encoding="utf-8")
    wf = load("research-bse.yml")
    (job,) = wf["jobs"].values()
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"workflow_dispatch"}, "by hand only: never a schedule (an offline computer would queue runs for ever), a push or a pull request"
    assert job["runs-on"] == ["self-hosted", "nuvont-india"]
    assert wf["concurrency"] == {"group": "research-bse", "cancel-in-progress": False}, "its own queue: an offline computer never holds up the drain"
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    pinned(job)
    (holder,) = [s for s in job["steps"] if "env" in s]
    env = holder["env"]
    assert env["RESEARCH_ONLY_HOSTS"] == "www.bsesme.com" and env["RESEARCH_RETRY_DOWNLOADS"] == "1"
    assert int(env["RESEARCH_BUDGET_MINUTES"]) <= rw.CEILING_MINUTES
    assert "git push" not in text and "set -x" not in text and "echo ${{ secrets" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", text)


# ---- the bulk and block deals job and the radar step that starts it ----------------------------------------------------------------
def deals_step():
    steps = load("radar.yml")["jobs"]["run"]["steps"]
    return next(s for s in steps if s.get("name") == "Start the bulk and block deals when due")


def test_the_deals_job_is_light_has_its_own_queue_and_holds_only_the_database_key():
    from radar import watchlist_sync as sync
    text = (WF / "watchlist-deals.yml").read_text(encoding="utf-8")
    wf = load("watchlist-deals.yml")
    (job,) = wf["jobs"].values()
    on = wf.get(True) or wf.get("on")
    assert set(on) == {"schedule", "workflow_dispatch"} and len(on["schedule"]) == 1, "no pull_request or push trigger can run it with secrets"
    minute, hour, dom, month, dow = on["schedule"][0]["cron"].split()
    assert (dom, month, dow) == ("*", "*", "1-5") and minute != "0", "a backup on weekday evenings, off the busy minute"
    assert wf["permissions"] == {"contents": "read"} and job["if"] == "vars.SUPABASE_URL != ''"
    assert wf["concurrency"] == {"group": "watchlist-deals", "cancel-in-progress": False}
    assert wf["concurrency"]["group"] not in {load(n)["concurrency"]["group"] for n in ("watchlist-sync.yml", "watchlist-daily.yml", "watchlist-history.yml", "watchlist-live.yml")}, "it never waits for, or holds up, another sync"
    assert job["timeout-minutes"] <= 10, "a light job"
    pinned(job)
    (holder,) = [s for s in job["steps"] if "env" in s]
    assert holder["run"] == "python -m radar.watchlist_sync --deals"
    assert holder["env"] == {"SUPABASE_URL": "${{ vars.SUPABASE_URL }}", "SUPABASE_SECRET_KEY": "${{ secrets.SUPABASE_SECRET_KEY }}"}, "no Gemini, Upstox or other key reaches it"
    assert "pip install -r requirements.txt" in [s.get("run") for s in job["steps"]]
    assert "git push" not in text and "git commit" not in text and "echo ${{ secrets" not in text and "set -x" not in text
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}", text)
    assert sync.DEALS.deals and sync.DEALS.blocks and sync.DEALS.bulk and not (sync.DEALS.screener_s or sync.DEALS.google_max or sync.DEALS.ai_max or sync.DEALS.live_s or sync.DEALS.history_s)


def test_the_radar_starts_the_deals_job_only_with_a_project_and_never_reads_a_secret():
    step = deals_step()
    assert step["continue-on-error"] is True, "never blocks the radar's own chain"
    assert "vars.SUPABASE_URL != ''" in step["if"] and "vars.WATCHLIST_DEALS != 'off'" in step["if"] and step["if"].startswith("always()")
    assert "secrets." not in step["run"] and "secrets." not in str(step["env"])
    assert "radar.cadence deals" in step["run"] and "gh workflow run watchlist-deals.yml" in step["run"]
    assert "gh run list --workflow watchlist-deals.yml" in step["run"], "never a second one while one is queued or running"


def run_deals_step(tmp_path, *, running, answer, last=""):
    import subprocess
    tmp_path.mkdir(parents=True, exist_ok=True)
    log = tmp_path / "calls.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        '#!/bin/bash\necho "gh $*" >> "$CALLS"\n'
        'if [ "$1" = "run" ] && [ "$2" = "list" ]; then\n'
        '  case "$*" in *createdAt*) echo "$LAST";; *) echo "$RUNNING";; esac\n'
        'fi\n', encoding="utf-8")
    (bin_dir / "python").write_text('#!/bin/bash\necho "python $*" >> "$CALLS"\necho "$ANSWER"\n', encoding="utf-8")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    script = tmp_path / "step.sh"
    script.write_text(deals_step()["run"], encoding="utf-8")
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "CALLS": str(log), "RUNNING": str(running), "ANSWER": answer, "LAST": last, "GITHUB_REF_NAME": "main"}
    done = subprocess.run(["bash", "-e", str(script)], env=env, capture_output=True, text=True, timeout=30)
    return done, (log.read_text(encoding="utf-8").splitlines() if log.exists() else [])


def test_the_radar_step_starts_the_deals_job_when_due_and_asks_the_cadence_with_the_last_start(tmp_path):
    done, calls = run_deals_step(tmp_path / "a", running=0, answer="yes", last="2026-12-01T13:00:00Z")
    assert done.returncode == 0 and 'python -m radar.cadence deals 2026-12-01T13:00:00Z 0' in calls and "gh workflow run watchlist-deals.yml --ref main" in calls
    done, calls = run_deals_step(tmp_path / "b", running=0, answer="no", last="2026-12-01T13:30:00Z")
    assert done.returncode == 0 and not any(c.startswith("gh workflow run") for c in calls) and "not due" in done.stdout


def test_the_radar_step_never_starts_a_second_deals_job_while_one_is_queued_or_running(tmp_path):
    for n, running in enumerate((1, 2)):
        done, calls = run_deals_step(tmp_path / str(n), running=running, answer="no")
        assert any(c.endswith(" 1") and "radar.cadence deals" in c for c in calls), "one or more queued or running counts as running"
        assert not any(c.startswith("gh workflow run") for c in calls)
