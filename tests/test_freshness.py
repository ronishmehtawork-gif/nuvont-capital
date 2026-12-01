"""Old filings that an aggregator lists late are history: saved for the dashboard, never flagged as alerts."""
from radar import state as st
from radar.models import Record

from test_run import flagged, go, src


def r(company, event="drhp_filed", filed_on="", source="bse_sme"):
    return Record(source, company, event, "sme", "BSE SME", f"https://x/{source}/{company}-{event}", filed_on=filed_on)


def seeded():
    state = st.empty_state()
    go([src("bse_sme", [r("Seed Ltd")])], state)  # silent baseline
    return state


def test_recent_filing_is_flagged():
    state = seeded()
    go([src("bse_sme", [r("Seed Ltd"), r("Fresh Ltd", filed_on="2026-10-25")])], state, day=2)
    assert flagged(state) == ["Fresh Ltd"]


def test_old_filing_listed_late_is_saved_but_not_flagged():
    state = seeded()
    go([src("bse_sme", [r("Seed Ltd"), r("Old Ltd", filed_on="2026-09-01")])], state, day=2)
    assert flagged(state) == []
    entry = state["seen"]["old|drhp_filed"]
    assert entry["backfill"] and not entry["alerted"]
    go([src("bse_sme", [r("Seed Ltd"), r("Old Ltd", filed_on="2026-09-01")])], state, day=2, hour=12)
    assert flagged(state) == []  # and it never comes back


def test_filing_without_a_date_is_still_flagged():
    state = seeded()
    go([src("bse_sme", [r("Seed Ltd"), r("Undated Ltd")])], state, day=2)
    assert flagged(state) == ["Undated Ltd"]


def test_approval_of_a_known_company_is_flagged():
    state = seeded()
    go([src("bse_sme", [r("Seed Ltd"), r("Seed Ltd", "approval", "2025-01-01")])], state, day=2)
    assert flagged(state) == ["Seed Ltd"] and state["seen"]["seed|approval"]["alerted"]


def test_approval_that_arrives_already_attached_to_a_new_company_is_not_flagged():
    state = seeded()
    batch = [r("Seed Ltd"), r("Late Ltd", "drhp_filed", "2026-10-30"), r("Late Ltd", "approval", "2026-10-30")]
    go([src("bse_sme", batch)], state, day=2)
    assert flagged(state) == ["Late Ltd"]  # the new filing only, not a second one for its approval
    assert state["seen"]["late|approval"]["backfill"]
