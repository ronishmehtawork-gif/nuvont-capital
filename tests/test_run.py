from datetime import datetime

from radar import run as radar_run
from radar import state as st
from radar.models import Record, SourceResult
from radar.site import build_site

IST = radar_run.IST
SEGS = {"sme", "unknown"}


def rec(source, company, segment="sme", exchange="BSE SME", event="drhp_filed", url=None):
    return Record(source, company, event, segment, exchange, url or f"https://x/{source}/{company}")


def src(name, records, ok=True, note=""):
    return (name, lambda f: SourceResult(name, ok, list(records), note))


def go(sources, state, hour=11, day=1):
    now = datetime(2026, 11, day, hour, 0, tzinfo=IST)
    return radar_run.run_once(sources, None, state, now, SEGS)


def flagged(state):
    """Companies the radar has flagged as alerts, which is what the site counts and WhatsApp sends."""
    return sorted(e["company"] for e in state["seen"].values() if e.get("alerted"))


def test_first_run_is_a_silent_baseline_with_source_report(capsys):
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Old One Ltd"), rec("bse_sme", "Old Two Ltd")])], state)
    assert flagged(state) == [] and state["started"]
    assert len(state["seen"]) == 2 and all(e["baseline"] for e in state["seen"].values())
    assert "2 items" in capsys.readouterr().out


def test_all_sources_failing_reports_once_not_every_run(capsys):
    state = st.empty_state()
    bad = src("bse_sme", [], ok=False, note="ProxyError")
    go([bad], state, day=1)
    go([bad], state, day=1, hour=12)
    assert capsys.readouterr().out.count("FAILED (ProxyError)") == 1


def test_source_that_comes_online_later_is_baselined_silently(capsys):
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")]), src("sebi", [], ok=False, note="HTTP 403")], state, day=1)
    sebi_items = [rec("sebi", "Old Sebi A Ltd", "sme", "SEBI"), rec("sebi", "Old Sebi B Ltd", "sme", "SEBI")]
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")]), src("sebi", sebi_items)], state, day=2)
    assert flagged(state) == []
    assert any("Baseline saved" in line and "SEBI" in line for line in capsys.readouterr().out.splitlines())
    go([src("sebi", sebi_items + [rec("sebi", "Truly New Ltd", "sme", "SEBI")])], state, day=3)
    assert flagged(state) == ["Truly New Ltd"]


def test_new_filing_is_flagged_once_and_not_again():
    state = st.empty_state()
    base = [rec("bse_sme", "Old One Ltd")]
    go([src("bse_sme", base)], state)
    more = base + [rec("bse_sme", "Fresh Co Limited")]
    go([src("bse_sme", more)], state, day=2)
    first = dict(next(e for e in state["seen"].values() if e["company"] == "Fresh Co Limited"))
    go([src("bse_sme", more)], state, day=3)
    assert flagged(state) == ["Fresh Co Limited"]
    assert next(e for e in state["seen"].values() if e["company"] == "Fresh Co Limited")["first_seen"] == first["first_seen"]
    assert "message_id" not in first  # nothing is sent anywhere, so there is no message to remember


def test_cross_source_merges_and_official_link_joins_the_same_entry():
    state = st.empty_state()
    old_bse = rec("bse_sme", "Old One Ltd")
    old_chit = rec("chittorgarh", "Old Chit Ltd", url="https://chit/old")
    go([src("bse_sme", [old_bse]), src("chittorgarh", [old_chit])], state)
    news = rec("chittorgarh", "Example Industries Ltd.", url="https://chit/example")
    go([src("bse_sme", [old_bse]), src("chittorgarh", [old_chit, news])], state, day=2)
    assert flagged(state) == ["Example Industries Ltd."]
    entry = next(e for e in state["seen"].values() if "example" in e["company"].lower())
    assert entry["official_url"] == ""  # only an aggregator has it so far
    official = rec("bse_sme", "EXAMPLE INDUSTRIES LIMITED", url="https://bse/example.pdf")
    go([src("chittorgarh", [old_chit, news]), src("bse_sme", [old_bse, official])], state, day=3)
    matches = [e for e in state["seen"].values() if "example" in e["company"].lower()]
    assert len(matches) == 1 and set(matches[0]["sources"]) == {"chittorgarh", "bse_sme"}
    assert matches[0]["official_url"] == "https://bse/example.pdf"
    assert flagged(state) == [matches[0]["company"]]  # still one alert, not two


def test_mainboard_is_recorded_but_not_flagged_by_default():
    state = st.empty_state()
    go([src("sebi", [rec("sebi", "Seed Ltd", "sme", "SEBI")])], state)
    go([src("sebi", [rec("sebi", "Big Main Ltd", "mainboard", "SEBI")])], state, day=2)
    assert flagged(state) == []
    assert any(e["company"] == "Big Main Ltd" for e in state["seen"].values())


def test_a_flood_of_new_filings_is_all_flagged():
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")])], state)
    many = [rec("bse_sme", f"Company {c} Ltd") for c in "ABCDEFGHIJKLMNO"]
    go([src("bse_sme", many)], state, day=2)
    assert len(flagged(state)) == 15


def test_source_problem_is_reported_once_then_recovery(capsys):
    state = st.empty_state()
    ok = src("bse_sme", [rec("bse_sme", "Seed Ltd")])
    go([ok], state)
    bad = src("nse_emerge", [], ok=False, note="HTTP 403")
    for d in range(2, 7):
        go([ok, bad], state, day=d)
    out = capsys.readouterr().out
    assert out.count("Source problem") == 1 and "HTTP 403" in out
    good = src("nse_emerge", [rec("nse_emerge", "Nse Co Ltd", exchange="NSE Emerge")])
    go([ok, good], state, day=8)
    assert "Source recovered" in capsys.readouterr().out


def test_a_crashing_source_does_not_stop_the_others(capsys):
    def boom(f):
        raise RuntimeError("layout changed")

    state = st.empty_state()
    go([("bse_sme", boom), src("sebi", [rec("sebi", "Seed Ltd", "sme", "SEBI")])], state)
    assert len(state["seen"]) == 1 and "FAILED" in capsys.readouterr().out


def test_state_roundtrip_and_site_escaping(tmp_path):
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")])], state)
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd"), rec("bse_sme", "Evil </script> Ltd")])],
       state, day=2)
    path = tmp_path / "state.json"
    st.save(path, state)
    assert st.load(path)["seen"].keys() == state["seen"].keys()
    out = tmp_path / "index.html"
    build_site(state, str(out), datetime(2026, 11, 2, 12, 0, tzinfo=IST))
    html = out.read_text()
    # one config block, one data block and one code block; the hostile name must not be able to close any early
    assert "Seed Ltd" in html and html.count("</script>") == 3 and "Evil <\\/script> Ltd" in html


def test_addendum_is_flagged_once():
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")])], state)
    batch = [rec("bse_sme", "Seed Ltd"), rec("bse_sme", "Amended Co Ltd", event="addendum")]
    go([src("bse_sme", batch)], state, day=2)
    assert flagged(state) == ["Amended Co Ltd"]
    assert next(e for e in state["seen"].values() if e["company"] == "Amended Co Ltd")["event"] == "addendum"
    go([src("bse_sme", batch)], state, day=2, hour=12)
    assert flagged(state) == ["Amended Co Ltd"]  # not repeated


def test_second_addendum_from_same_company_is_a_new_alert():
    state = st.empty_state()
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd")])], state)
    first = rec("bse_sme", "Amended Co Ltd", event="addendum", url="https://x/filings/amended-addendum_100.html")
    go([src("bse_sme", [rec("bse_sme", "Seed Ltd"), first])], state, day=2)
    second = rec("bse_sme", "Amended Co Ltd", event="addendum", url="https://x/filings/amended-addendum-2_200.html")
    both = [rec("bse_sme", "Seed Ltd"), first, second]
    go([src("bse_sme", both)], state, day=3)
    go([src("bse_sme", both)], state, day=3, hour=12)
    assert flagged(state) == ["Amended Co Ltd", "Amended Co Ltd"]  # first once, second once, no repeats


def test_legacy_mobile_push_marks_are_harmless(tmp_path):
    """The mobile push and Telegram channels were removed. A state file that still carries their old marks must load and save without
    touching anything else (WhatsApp, filings), and the diagnostics writer must not bring the section back."""
    from radar import diag

    state = st.empty_state()
    state["push"] = {"since": "2026-11-27T13:30:00+05:30", "flows": "2026-11-27"}
    state["seen"]["acme|drhp_filed"] = {"company": "Acme", "event": "drhp_filed", "tg": 7, "wa": "sent", "push": "sent"}
    path = tmp_path / "state.json"
    st.save(path, state)
    again = st.load(path)
    assert again == state  # nothing lost, nothing rewritten
    assert again["seen"]["acme|drhp_filed"]["tg"] == 7 and again["seen"]["acme|drhp_filed"]["wa"] == "sent"
    target = tmp_path / "diagnostics.json"
    diag.record("market", {"ok": True}, file=str(target))
    diag.record("whatsapp", {"configured": False}, file=str(target))
    assert "push" not in target.read_text(encoding="utf-8")
