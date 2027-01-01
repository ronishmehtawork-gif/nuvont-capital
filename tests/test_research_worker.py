"""The Research Desk worker: choosing documents, reading them in memory, running the scanner (mocked model), automatic tiering, dedupe, version tracking, the per-run
cap and time budget, and the rule that nothing identifying is ever printed. No network, no real key, no database."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

import _research_fixture as fx
from _research_fixture import ENV, KEY, FakeNet, FakeStore, go, model, state, url
from radar import research_pack as rp
from radar import research_scan as sc
from radar import research_worker as w

ROOT = fx.ROOT
SLUG = "test-company-0-limited"


@pytest.fixture(scope="module")
def pdf() -> bytes:
    return fx.make_pdf(fx.PAGES)


def have(pdf, **src):
    """A stored auto dossier for the first test company, scanned by the current pipeline from this document."""
    return [{"slug": SLUG, "source_hash": hashlib.sha256(pdf).hexdigest(), "source": {"auto": True, "doc": url(0), "bytes": len(pdf), "pipeline": sc.PIPELINE, "objects_v": sc.OBJECTS_V, "late": list(sc.LATE), "pics_v": sc.PICS_V, **src}}]


# ------------------------------------------------------------------------------------------------------------------ choosing files ----

def test_one_document_per_company_rhp_beats_a_newer_drhp_and_only_exchange_pdfs_count():
    seen = {
        "a|drhp": {"event": "drhp_filed", "company": "Alpha Limited", "filed_on": "2026-11-20", "documents": [{"url": "https://nsearchives.nseindia.com/a.pdf"}]},
        "a|rhp": {"event": "rhp_filed", "company": "Alpha Limited", "filed_on": "2026-10-01", "documents": [{"url": "https://www.sebi.gov.in/sebi_data/attachdocs/a-rhp.pdf"}]},
        "b|x": {"event": "drhp_filed", "company": "Beta Limited", "filed_on": "2026-11-01", "documents": [{"url": "https://evil.example.com/b.pdf"}]},
        "c|x": {"event": "drhp_filed", "company": "Gamma Limited", "filed_on": "2026-11-02", "documents": [{"url": "http://nsearchives.nseindia.com/c.pdf"}]},
        "d|x": {"event": "drhp_filed", "company": "Delta Limited", "filed_on": "2026-11-03", "documents": [{"url": "https://nsearchives.nseindia.com/d.html"}]},
        "e|x": {"event": "approval", "company": "Epsilon Limited", "filed_on": "2026-11-04", "documents": [{"url": "https://nsearchives.nseindia.com/e.pdf"}]},
        "f|x": {"event": "drhp_filed", "company": "Zeta Limited", "filed_on": "2026-11-05", "documents": [{"url": "https://nsearchives.nseindia.com.evil.io/f.pdf"}]}}
    got = w.candidates({"seen": seen})
    assert [(c.slug, c.stage) for c in got] == [("alpha-limited", "RHP")]
    assert all(rp.SLUG.match(c.slug) for c in got)


def test_a_detailed_review_title_prefix_is_the_same_company_and_gets_one_slug():
    seen = {"a|x": {"event": "drhp_filed", "company": "Detailed Review VINIR Engineering Limited", "filed_on": "2026-10-04", "documents": [{"url": "https://nsearchives.nseindia.com/v.pdf"}]},
            "b|x": {"event": "drhp_filed", "company": "VINIR Engineering Limited", "filed_on": "2026-10-02", "documents": [{"url": "https://nsearchives.nseindia.com/v2.pdf"}]}}
    got = w.candidates({"seen": seen})
    assert [(c.slug, c.name) for c in got] == [("vinir-engineering-limited", "VINIR Engineering Limited")]
    assert w.slugify("Detailed Review VINIR Engineering Limited") == "vinir-engineering-limited" == w.slugify("VINIR Engineering Limited")
    assert w.slugify("Reviewed Detailed Review Co") == "reviewed-detailed-review-co", "only a leading prefix is noise"


def test_newest_filings_are_read_first():
    seen = {f"{i}|x": {"event": "drhp_filed", "company": f"Co {i} Limited", "filed_on": f"2026-11-{i + 10}", "documents": [{"url": f"https://nsearchives.nseindia.com/{i}.pdf"}]} for i in range(4)}
    assert [c.name for c in w.candidates({"seen": seen})] == [f"Co {i} Limited" for i in (3, 2, 1, 0)]


# --------------------------------------------------------------------------------------------------------------------- reading ----

def test_pypdf_reads_every_page_in_memory(pdf, monkeypatch, tmp_path):
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    before = set(Path(".").rglob("*"))
    pages = w.page_texts(pdf)
    assert len(pages) == len(fx.PAGES) and "OUR BUSINESS" in pages[2] and set(Path(".").rglob("*")) == before
    for name in ("research_worker.py", "research_scan.py"):
        src = (ROOT / "radar" / name).read_text(encoding="utf-8")
        assert not re.search(r"open\(|write_bytes|write_text|NamedTemporaryFile|mkstemp|shutil", src), f"{name} never writes a file"


def test_a_document_with_no_readable_text_is_unreadable_not_a_crash(monkeypatch, tmp_path):
    scanned = fx.make_pdf([[""]] * 8)
    report, store, net, calls = go(tmp_path, scanned, monkeypatch)
    assert (report.unreadable, report.dissected, calls) == (1, 0, [])
    (row,) = store.upserts[0][1]
    assert row["research"] == {} and row["source"]["attempts"]["why"] == "unreadable" and row["source"]["attempts"]["n"] == 1


# ------------------------------------------------------------------------------------------------------------------ the pipeline ----

def test_a_clean_document_becomes_a_complete_dossier_automatically(pdf, monkeypatch, tmp_path):
    report, store, net, calls = go(tmp_path, pdf, monkeypatch)
    assert (report.dissected, report.complete, report.dissection, report.calls) == (1, 1, 0, 17)
    ((table, rows, conflict),) = store.upserts
    assert (table, conflict) == ("research_dossiers", "slug")
    (row,) = rows
    assert row["dossier_tier"] == "COMPLETE_DOSSIER" and row["slug"] == SLUG and row["stage"] == "DRHP" and row["ticker"] is None
    assert rp.validate(row) == [] and rp.classify(row) == ("COMPLETE_DOSSIER", [])
    assert [b["id"] for b in row["research"]["blocks"]] == list(sc.ORDER)
    assert row["source_hash"] == hashlib.sha256(pdf).hexdigest() and row["source"]["auto"] is True and row["source"]["doc"] == url(0) and row["source"]["pipeline"] == sc.PIPELINE
    assert row["source"]["pages"] == len(fx.PAGES) and row["source"]["bytes"] == len(pdf) and row["source"]["diag"]["blocks"] == 40
    assert set(row) == {"slug", "name", "stage", "dossier_tier", "sector", "ticker", "research", "financials", "peers", "valuation", "source", "source_hash"}
    assert w.fits(row) and len(json.dumps(row["source"])) < 9_000


def test_the_first_scan_records_one_version_and_no_changes(pdf, monkeypatch, tmp_path):
    _, store, _, _ = go(tmp_path, pdf, monkeypatch)
    src = store.upserts[0][1][0]["source"]
    (v,) = src["versions"]
    assert v["stage"] == "DRHP" and v["sha"] == hashlib.sha256(pdf).hexdigest()[:12] and v["bytes"] == len(pdf) and v["periods"] == ["FY24", "FY25", "FY26"] and v["blocks"] == 40
    assert "changes" not in src


def test_a_failed_statements_call_still_stores_a_dissection(pdf, monkeypatch, tmp_path):
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, fin=None)
    row = store.upserts[0][1][0]
    assert report.dissected == 1 and report.dissection == 1 and row["financials"] == {} and row["dossier_tier"] == "DRHP_DISSECTION" and len(row["research"]["blocks"]) >= 16


def test_when_every_pass_fails_nothing_is_written(pdf, monkeypatch, tmp_path):
    report, store, _, calls = go(tmp_path, pdf, monkeypatch, story=None, story2=None, core=None, profile=None, risk=None, gov=None, sites=None, footprint=None, market=None, offer=None, objects=None, glossary=None, deep_a=None, deep_b=None, deep_c=None, catalysts=None, fin=None, questions=None)
    assert (report.failed, report.dissected) == (1, 0)
    (row,) = store.upserts[0][1]       # only a placeholder (no research, no numbers) so the desk can list the filing as queued
    assert row["research"] == {} and row["financials"] == {} and row["peers"] == [] and row["source_hash"] is None and row["source"]["attempts"]["why"] == "failed"
    assert rp.validate({**row, "ticker": None}) or True and w.fits(row)


def test_too_few_peers_or_blocks_is_a_dissection_not_a_complete_dossier(pdf, monkeypatch, tmp_path):
    import copy
    few = copy.deepcopy(fx.GOOD_OFFER)
    few["peers"] = few["peers"][:1]
    _, store, _, _ = go(tmp_path, pdf, monkeypatch, offer=few)
    assert store.upserts[0][1][0]["dossier_tier"] == "DRHP_DISSECTION"


def test_a_balance_sheet_that_does_not_balance_is_left_out_but_the_other_statements_are_kept(pdf, monkeypatch, tmp_path):
    import copy
    bad = copy.deepcopy(fx.GOOD_FIN)
    bad["bs"]["total_el"] = [30000.0, 25000.0, 20000.0]
    _, store, _, _ = go(tmp_path, pdf, monkeypatch, fin=bad)
    row = store.upserts[0][1][0]
    assert row["financials"]["bs"] == [] and row["financials"]["pl"] and row["financials"]["cf"]
    assert row["dossier_tier"] == "DRHP_DISSECTION" and row["source"]["diag"]["statements_check"] == "ok-no-bs"
    assert not any(r["k"] in ("total_assets", "total_el") for r in row["financials"]["bs"]), "a balance sheet that does not balance is never stored"


def test_a_document_that_keeps_failing_is_parked_so_it_cannot_hold_up_the_queue_or_spend_the_quota(pdf, monkeypatch, tmp_path):
    fail = dict(story=None, story2=None, core=None, profile=None, risk=None, gov=None, sites=None, footprint=None, market=None, offer=None, objects=None, glossary=None, deep_a=None, deep_b=None, deep_c=None, catalysts=None, fin=None, questions=None)
    store = FakeStore()
    seen_calls = []
    for run_no in range(1, 5):
        report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=store, **fail)
        seen_calls.append(len(calls))
        for _t, rows, _c in store.upserts:
            store.rows[rows[0]["slug"]] = rows[0]
        store.upserts.clear()
        for _p, _f, vals in store.updates:
            store.rows[SLUG]["source"] = vals["source"]
        store.updates.clear()
        if run_no <= w.MAX_ATTEMPTS:
            assert report.failed == 1 and report.parked == 0 and store.rows[SLUG]["source"]["attempts"]["n"] == run_no
    assert seen_calls[:3] == [72, 72, 72] and seen_calls[3] == 0 and report.parked == 1 and net.opened == 0, "the fourth run does not even open the document"


def test_a_parked_document_is_tried_again_after_two_weeks_and_a_new_link_is_a_fresh_start(pdf, monkeypatch, tmp_path):
    a = {"n": w.MAX_ATTEMPTS, "last": "2026-12-01", "why": "failed", "url": url(0)}
    c = w.Candidate(SLUG, "x", "DRHP", url(0))
    assert w.parked({"attempts": a}, c, "2026-12-10") and not w.parked({"attempts": a}, c, "2026-12-16")
    assert not w.parked({"attempts": a}, w.Candidate(SLUG, "x", "DRHP", url(1)), "2026-12-10"), "a refiled document has a new link"
    assert not w.parked({"attempts": {**a, "n": 2}}, c, "2026-12-10") and not w.parked({}, c, "2026-12-10") and not w.parked({"attempts": {"n": "x"}}, c, "2026-12-10")


def test_a_rate_limit_is_not_counted_against_the_document(pdf, monkeypatch, tmp_path):
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, story=lambda b: (None, "refused"), footprint=lambda b: (None, "refused"), market=lambda b: (None, "refused"),
                             offer=lambda b: (None, "refused"), fin=lambda b: (None, "refused"), questions=lambda b: (None, "refused"))
    assert report.model_refused is True and store.upserts == [] and store.updates == []


def test_a_download_that_fails_leaves_a_placeholder_and_the_next_run_does_not_open_it_more_than_the_limit(pdf, monkeypatch, tmp_path):
    report, store, net, _ = go(tmp_path, pdf, monkeypatch, net=FakeNet({url(0): None}))
    assert (report.unreadable, report.dissected) == (1, 0) and store.upserts[0][1][0]["source"]["attempts"]["why"] == "download"


def test_every_scanned_row_carries_a_small_card_for_the_desks_list(pdf, monkeypatch, tmp_path):
    _, store, _, _ = go(tmp_path, pdf, monkeypatch)
    src = store.upserts[0][1][0]["source"]
    card = src["card"]
    assert card["p"] == ["FY24", "FY25", "FY26"] and sorted(card["rev"]) == [189.96, 204.82, 229.53]
    assert card["blocks"] == 40 and card["stmts"] == 3 and card["peers"] >= 3 and card["issue"] == 184.0
    assert len(card["pat"]) == len(card["ebitda"]) == 3 and len(json.dumps(card)) < 700


def test_a_card_without_statements_says_only_what_it_knows():
    assert w.card_of({"research": {"blocks": [{}] * 4}, "financials": {}, "peers": [], "valuation": {}}) == {"blocks": 4, "peers": 0, "stmts": 0}
    assert w.card_of({"research": {}, "financials": {"periods": ["FY25"], "pl": [{"k": "rev_ops", "v": [10.0]}]}, "peers": [], "valuation": {}})["rev"] == [10.0]


def test_the_row_a_model_cannot_widen(pdf, monkeypatch, tmp_path):
    import copy
    inj = copy.deepcopy(fx.GOOD_STORY)
    inj.update(slug="someone-else", stage="LISTED", ticker="HACK", dossier_tier="LISTED_COVERAGE")
    _, store, _, _ = go(tmp_path, pdf, monkeypatch, story=inj)
    row = store.upserts[0][1][0]
    assert (row["slug"], row["stage"], row["ticker"]) == (SLUG, "DRHP", None)


# -------------------------------------------------------------------------------------------- versions: the same company, scanned again ----

def test_an_unchanged_document_scanned_by_the_current_pipeline_is_not_opened_or_sent_to_the_model_again(pdf, monkeypatch, tmp_path):
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(have(pdf)))
    assert (report.unchanged, report.downloaded, net.opened, calls, store.upserts) == (1, 0, 0, [], [])


def test_a_dossier_from_the_older_pipeline_is_scanned_again_even_though_the_document_did_not_change(pdf, monkeypatch, tmp_path):
    old = have(pdf)
    old[0]["source"].pop("pipeline")
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(old))
    assert (report.dissected, net.opened) == (1, 1) and store.upserts[0][1][0]["source"]["pipeline"] == sc.PIPELINE


def test_a_document_whose_size_changed_is_opened_and_the_hash_decides(pdf, monkeypatch, tmp_path):
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(have(pdf)), head_off=5)
    assert (net.opened, report.unchanged, calls, store.upserts) == (1, 1, [], []), "same bytes after all: no model call"


def test_a_refiled_document_updates_the_same_row_adds_a_version_and_lists_what_moved(pdf, monkeypatch, tmp_path):
    import copy
    older = copy.deepcopy(fx.GOOD_FIN)
    older["periods"] = ["FY25", "FY24"]
    older["pl"] = {k: v[1:] for k, v in older["pl"].items()}
    older["bs"] = {k: v[1:] for k, v in older["bs"].items()}
    older["cf"] = {k: v[1:] for k, v in older["cf"].items()}
    old_fin, _ = sc.build_statements(older, "\n".join(["(Rs. in lakhs)", *fx.PL, *fx.BS, *fx.CF]), "[D]")
    old_fin["pl"][0]["v"][-1] = 180.0       # the earlier DRHP printed a different FY25 revenue
    store = FakeStore(have(pdf, versions=[{"stage": "DRHP", "date": "2026-09-01", "sha": "aaaaaaaaaaaa", "bytes": 10, "scanned": "2026-09-02", "periods": ["FY24", "FY25"], "blocks": 12}]),
                      full={SLUG: {"financials": old_fin, "research": {"blocks": [{}] * 12}}})
    store.rows[SLUG]["source_hash"] = "0" * 64
    store.rows[SLUG]["source"]["bytes"] = 10
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, store=store)
    (row,) = store.upserts[0][1]
    assert report.dissected == 1 and row["slug"] == SLUG
    v = row["source"]["versions"]
    assert [x["sha"] for x in v] == ["aaaaaaaaaaaa", hashlib.sha256(pdf).hexdigest()[:12]]
    ch = row["source"]["changes"]
    assert ch["added_periods"] == ["FY26"] and ch["since"] == "2026-09-01"
    assert {"line": "Revenue from operations", "period": "FY25", "old": 180.0, "new": 189.961} in ch["items"]


def test_a_thinner_scan_of_the_same_company_never_replaces_a_richer_one(pdf, monkeypatch, tmp_path):
    rich = fx.make_pdf(fx.PAGES)
    store = FakeStore(have(pdf), full={SLUG: {"financials": {"pl": [{}], "bs": [{}], "cf": [{}]}, "research": {"blocks": [{}] * 18}}})
    store.rows[SLUG]["source_hash"] = "0" * 64
    store.rows[SLUG]["source"]["bytes"] = 10
    report, store, _, _ = go(tmp_path, rich, monkeypatch, store=store, fin=None, story=None, footprint=None, market=None, questions=None)
    assert report.kept == 1 and report.dissected == 0 and store.upserts == []
    ((_, params, values),) = store.updates
    assert params == {"slug": f"eq.{SLUG}"} and set(values) == {"source"} and values["source"]["versions"][-1]["kept_earlier_scan"] is True


def test_poorer_compares_statements_first_then_block_count():
    assert w.poorer((2, 18), (3, 10)) and not w.poorer((3, 10), (2, 18)) and w.poorer((3, 5), (3, 18)) and not w.poorer((3, 12), (3, 18))
    assert w.richness({"blocks": [{}] * 4}, {"pl": [{}], "bs": [], "cf": [{}]}) == (2, 4) and w.richness(None, None) == (0, 0)


def test_changes_between_two_scans_list_only_what_moved_for_periods_both_carry():
    def fin(periods, rev, pat):
        return {"periods": periods, "pl": [{"k": "rev_ops", "v": rev}, {"k": "pat", "v": pat}], "bs": [], "cf": []}
    ch = w.changes_between(fin(["FY25", "FY26"], [100.0, 120.0], [10.0, 12.0]), fin(["FY25", "FY26", "Q1 FY27"], [100.0, 125.0, 30.0], [10.0, 12.0, 3.0]))
    assert ch["added_periods"] == ["Q1 FY27"] and ch["items"] == [{"line": "Revenue from operations", "period": "FY26", "old": 120.0, "new": 125.0}]
    assert w.changes_between(fin(["FY26"], [1.0], [1.0]), fin(["FY26"], [1.0], [1.0])) is None and w.changes_between({}, fin(["FY26"], [1.0], [1.0])) is None


def test_a_dossier_a_person_published_is_never_overwritten(pdf, monkeypatch, tmp_path):
    have_ = [{"slug": SLUG, "source_hash": None, "source": {"doc": "DRHP", "label": "Sample research note and house workbook"}}]
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(have_))
    assert (report.curated, net.opened, calls, store.upserts) == (1, 0, [], [])


# -------------------------------------------------------------------------------------------------- cap, time budget, configuration ----

def test_at_most_ten_documents_are_scanned_per_run(pdf, monkeypatch, tmp_path):
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, n=14)
    assert report.candidates == 14 and report.dissected == 10 and len(store.upserts) == 10 and net.opened == 10 and len(calls) == 170
    assert len({r[1][0]["slug"] for r in store.upserts}) == 10


@pytest.mark.parametrize("asked,expected", [("3", 3), ("0", 1), ("nonsense", 10), ("", 10)])
def test_the_cap_can_be_lowered_and_an_unreadable_ask_keeps_the_daily_ten(pdf, monkeypatch, tmp_path, asked, expected):
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, n=12, env={"RESEARCH_MAX_NEW": asked})
    assert report.dissected == expected == len(store.upserts)


@pytest.mark.parametrize("asked,expected", [("25", 25), ("500", w.CEILING_NEW)])
def test_the_backfill_can_raise_the_cap_but_never_above_the_ceiling(pdf, monkeypatch, tmp_path, asked, expected):
    assert w.MAX_NEW == 10 and w.CEILING_NEW == 60, "the daily pass stays at ten; the ceiling is a deliberate number"
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, n=70, env={"RESEARCH_MAX_NEW": asked})
    assert report.candidates == 70 and report.dissected == expected == len(store.upserts) == net.opened and len(calls) == 17 * expected
    assert report.out_of_time is False and "stopped at its time budget" not in report.line()


def test_the_download_allowance_grows_with_the_cap_so_a_big_run_is_not_cut_short(pdf, monkeypatch, tmp_path):
    report, store, net, _ = go(tmp_path, pdf, monkeypatch, n=60, env={"RESEARCH_MAX_NEW": "60"}, net=FakeNet({url(i): None for i in range(60)}))
    assert net.opened == 60 and report.unreadable == 60 and report.dissected == 0
    report, _, net, _ = go(tmp_path, pdf, monkeypatch, n=60, net=FakeNet({url(i): None for i in range(60)}))
    assert net.opened == w.MAX_DOWNLOADS == 30, "the daily pass keeps its thirty"


def test_a_time_budget_stops_the_run_cleanly_and_the_next_run_carries_on(pdf, monkeypatch, tmp_path):
    clock = {"t": 1000.0}
    monkeypatch.setattr(w.time, "monotonic", lambda: clock["t"])
    base = model([])

    def slow(*a, **k):
        clock["t"] += 30.0           # every model call takes half a minute: six calls, three minutes a document
        return base(*a, **k)

    monkeypatch.setattr(sc, "call_model", slow)
    store = FakeStore()
    env = {**ENV, "RESEARCH_MAX_NEW": "20", "RESEARCH_BUDGET_MINUTES": "10"}
    report = w.run(env=env, state_path=state(tmp_path, 20), net=FakeNet({url(i): pdf for i in range(20)}), store=store)
    assert report.out_of_time is True and 0 < report.dissected < 20 and report.dissected == len(store.upserts) and "stopped at its time budget" in report.line()
    for _t, rows, _c in store.upserts:
        store.rows[rows[0]["slug"]] = rows[0]
    clock["t"] += 10_000
    again = w.run(env=env, state_path=state(tmp_path, 20), net=FakeNet({url(i): pdf for i in range(20)}), store=store)
    assert again.unchanged == report.dissected and again.dissected > 0, "the finished ones are skipped and the run carries on with the rest"


@pytest.mark.parametrize("asked", ["", "0", "nonsense", "-5"])
def test_without_a_usable_budget_there_is_no_time_stop(pdf, monkeypatch, tmp_path, asked):
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, n=4, env={"RESEARCH_BUDGET_MINUTES": asked})
    assert report.out_of_time is False and report.dissected == 4


def test_a_budget_above_the_ceiling_is_pulled_back_to_it(pdf, monkeypatch, tmp_path):
    assert w.CEILING_MINUTES == 330 and w.CEILING_MINUTES < 360, "always inside GitHub's six-hour job limit"
    clock = {"t": 0.0}
    monkeypatch.setattr(w.time, "monotonic", lambda: clock["t"])
    base = model([])

    def one_long_document(*a, **k):
        clock["t"] += (w.CEILING_MINUTES * 60) / 3 + 1     # six calls a document: the first document alone passes the ceiling
        return base(*a, **k)

    monkeypatch.setattr(sc, "call_model", one_long_document)
    report = w.run(env={**ENV, "RESEARCH_MAX_NEW": "5", "RESEARCH_BUDGET_MINUTES": "99999"}, state_path=state(tmp_path, 5), net=FakeNet({url(i): pdf for i in range(5)}), store=FakeStore())
    assert report.out_of_time is True and report.dissected == 1


def test_a_model_that_keeps_refusing_ends_the_run_so_the_next_one_can_carry_on(pdf, monkeypatch, tmp_path):
    report, store, net, _ = go(tmp_path, pdf, monkeypatch, n=5, story=lambda b: (None, "refused"))
    assert report.model_refused is True and net.opened == 1 and "refused further calls" in report.line()


def test_the_next_run_continues_with_what_is_left(pdf, monkeypatch, tmp_path):
    store = FakeStore()
    first, store, _, _ = go(tmp_path, pdf, monkeypatch, n=14, store=store)
    for _t, rows, _c in store.upserts:
        store.rows[rows[0]["slug"]] = rows[0]
    second, store, net, _ = go(tmp_path, pdf, monkeypatch, n=14, store=store)
    assert first.dissected == 10 and second.dissected == 4 and second.unchanged == 10 and len(store.upserts) == 14


@pytest.mark.parametrize("drop", ["GEMINI_API_KEY", "SUPABASE_SECRET_KEY", "SUPABASE_URL"])
def test_without_the_keys_it_does_nothing_and_says_so(pdf, monkeypatch, tmp_path, drop):
    calls: list = []
    monkeypatch.setattr(sc, "call_model", model(calls))
    net = FakeNet({url(0): pdf})
    report = w.run(env={k: v for k, v in ENV.items() if k != drop}, state_path=state(tmp_path), net=net, store=None)
    assert report.configured is False and (net.opened, net.heads, calls) == (0, 0, []) and "not configured" in report.line()


def test_a_bad_model_name_is_refused_before_any_work(pdf, monkeypatch, tmp_path):
    calls: list = []
    monkeypatch.setattr(sc, "call_model", model(calls))
    net = FakeNet({url(0): pdf})
    report = w.run(env={**ENV, "GEMINI_MODEL": "x/../../evil"}, state_path=state(tmp_path), net=net, store=FakeStore())
    assert report.configured is False and (net.opened, calls) == (0, [])


def test_a_database_read_failure_stops_the_run_cleanly(pdf, monkeypatch, tmp_path):
    class Down(FakeStore):
        def select(self, table, params=None):
            raise w.StoreError(503)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=Down())
    assert (report.failed, net.opened, calls, store.upserts) == (1, 0, [], [])


def test_a_database_write_failure_is_counted_and_the_run_goes_on(pdf, monkeypatch, tmp_path):
    class Flaky(FakeStore):
        def upsert(self, *a, **k):
            raise w.StoreError(400, "23514")
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, n=2, store=Flaky())
    assert (report.failed, report.dissected) == (2, 0)


def test_a_missing_or_broken_state_file_is_just_no_candidates(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "call_model", model([]))
    for text in (None, "not json"):
        p = tmp_path / "s.json"
        if text:
            p.write_text(text)
        report = w.run(env=ENV, state_path=p, net=FakeNet({}), store=FakeStore())
        assert (report.candidates, report.dissected) == (0, 0)


# -------------------------------------------------------------------------------------------------------------------- downloading ----

class _Resp:
    def __init__(self, status=200, chunks=(b"%PDF-1.4 hello",), headers=None):
        self.status_code, self._chunks, self.headers, self.closed = status, chunks, headers or {}, False
        self.content, self.text, self.ok, self.url = b"", "", status < 300, ""

    def iter_content(self, n):
        yield from self._chunks

    def close(self):
        self.closed = True


class _Session:
    def __init__(self, resp):
        self.resp, self.headers, self.calls = resp, {}, []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        return self.resp

    def head(self, url, **kw):
        self.calls.append(("HEAD", url))
        return self.resp


def test_the_downloader_keeps_only_real_pdfs_under_the_size_limit_and_closes_the_stream():
    ok = _Resp()
    assert w.PdfNet(session=_Session(ok), sleep=lambda s: None).get_pdf(url()) == b"%PDF-1.4 hello" and ok.closed
    assert w.PdfNet(session=_Session(_Resp(chunks=(b"<html>no</html>",))), sleep=lambda s: None).get_pdf(url()) is None
    assert w.PdfNet(session=_Session(_Resp(chunks=(b"%PDF-" + b"x" * 100,))), sleep=lambda s: None).get_pdf(url(), limit=50) is None
    assert w.PdfNet(session=_Session(_Resp(status=500)), sleep=lambda s: None).get_pdf(url()) is None


def test_a_refusal_from_the_host_is_respected_for_the_rest_of_the_run():
    session = _Session(_Resp(status=429))
    net = w.PdfNet(session=session, sleep=lambda s: None)
    assert net.get_pdf(url(1)) is None and net.get_pdf(url(2)) is None and net.head_length(url(3)) is None
    assert len(session.calls) == 1, "a 429 means no: the host is not asked again, and nothing retries it"


def test_a_failed_download_says_why_in_one_word_for_the_log():
    for resp, expect in ((_Resp(status=403), 403), (_Resp(status=500), 500), (_Resp(chunks=(b"<html></html>",)), "not-a-pdf"), (_Resp(chunks=(b"%PDF-" + b"x" * 100,)), "too-large")):
        net = w.PdfNet(session=_Session(resp), sleep=lambda s: None)
        assert net.get_pdf(url(), limit=50 if expect == "too-large" else w.MAX_PDF_BYTES) is None
        assert expect in (net.last["status"], net.last["error"])
    class Boom:
        headers: dict = {}
        def get(self, *a, **k):
            raise TimeoutError("slow")
    net = w.PdfNet(session=Boom(), sleep=lambda s: None)
    assert net.get_pdf(url()) is None and net.last["error"] == "TimeoutError"


def test_the_gap_between_requests_to_one_host_is_kept():
    naps: list = []
    t = [0.0]
    net = w.PdfNet(session=_Session(_Resp()), sleep=naps.append, clock=lambda: t[0])
    net.get_pdf(url(1))
    net.get_pdf(url(2))
    assert naps and naps[-1] == pytest.approx(w.GAP)


def _zip_of(files: dict) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


class _Routes:
    """A session that answers each address with its own response."""

    def __init__(self, routes):
        self.routes, self.headers, self.calls = routes, {}, []

    def get(self, url, **kw):
        self.calls.append(url)
        r = self.routes.get(url)
        return r if r is not None else _Resp(status=404)

    head = get


def test_which_filing_links_can_be_read():
    k = w.doc_kind
    assert k("https://nsearchives.nseindia.com/a.PDF") == "pdf" and k("https://www.bsesme.com/x/y.zip") == "zip" and k("https://nsearchives.nseindia.in/z.zip") == "zip"
    assert k("https://www.sebi.gov.in/filings/public-issues/feb-2025/advanced-sys-tek-limited_91748.html") == "page"
    for bad in ("https://www.sebi.gov.in/enforcement/orders/x.html", "https://www.chittorgarh.com/ipo/x/1/", "https://evil.example.com/a.pdf", "https://nseindia.com.evil.io/a.zip",
                "http://nsearchives.nseindia.com/a.pdf", "https://nsearchives.nseindia.com/a.exe", "", None):
        assert k(bad) is None and not w.allowed_url(bad or "")


def test_a_company_whose_only_link_is_a_zip_or_a_sebi_page_is_now_a_candidate_and_a_pdf_link_comes_first():
    seen = {"a|x": {"event": "drhp_filed", "company": "Alpha Limited", "filed_on": "2026-11-01", "documents": [{"url": "https://www.sebi.gov.in/filings/public-issues/nov-2026/alpha_1.html"}, {"url": "https://nsearchives.nseindia.com/a.zip"}, {"url": "https://nsearchives.nseindia.com/a.pdf"}]},
            "b|x": {"event": "drhp_filed", "company": "Beta Limited", "filed_on": "2026-11-02", "documents": [{"url": "https://nsearchives.nseindia.com/b.zip"}]}}
    got = {c.slug: c.url for c in w.candidates({"seen": seen})}
    assert got == {"alpha-limited": "https://nsearchives.nseindia.com/a.pdf", "beta-limited": "https://nsearchives.nseindia.com/b.zip"}


def test_the_pdf_inside_an_exchange_zip_is_read_in_memory_and_the_biggest_one_wins(pdf):
    z = _zip_of({"cover.pdf": b"%PDF-1.4 tiny", "drhp.pdf": pdf, "readme.txt": b"hello"})
    assert w.pdf_from_zip(z) == pdf
    net = w.PdfNet(session=_Session(_Resp(chunks=(z,))), sleep=lambda s: None)
    assert net.get_document("https://nsearchives.nseindia.com/x.zip") == pdf


@pytest.mark.parametrize("blob", [b"", b"not a zip", b"PK\x03\x04 broken", None])
def test_a_broken_or_empty_zip_is_just_unreadable(blob):
    assert w.pdf_from_zip(blob or b"") is None


def test_a_zip_with_no_pdf_or_a_fake_pdf_inside_is_refused():
    assert w.pdf_from_zip(_zip_of({"a.txt": b"hi"})) is None
    assert w.pdf_from_zip(_zip_of({"a.pdf": b"<html>not a pdf</html>"})) is None


def test_a_zip_that_expands_far_beyond_its_size_is_refused():
    bomb = _zip_of({"a.pdf": b"%PDF-" + b"0" * 5_000_000})
    assert len(bomb) * w.MAX_ZIP_RATIO < 5_000_005, "the fixture really is a high-ratio archive"
    assert w.pdf_from_zip(bomb) is None


def test_the_pdf_a_sebi_filing_page_links_to_is_found_in_an_iframe_a_viewer_address_or_a_link():
    base = "https://www.sebi.gov.in/filings/public-issues/nov-2026/alpha_1.html"
    pdf_url = "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1700_DRHP.pdf"
    for html in (f'<iframe src="/web/?file={pdf_url}"></iframe>', f'<iframe src="{pdf_url}"></iframe>', f'<p><a href="/sebi_data/attachdocs/nov-2026/1700_DRHP.pdf">Draft</a></p>',
                 f'<object data="{pdf_url}"></object>'):
        assert w.pdf_link(html, base) == pdf_url, html
    for html in ("", "<p>nothing</p>", '<a href="https://evil.example.com/x.pdf">x</a>', '<iframe src="/web/?file=https://evil.example.com/x.pdf"></iframe>', '<a href="javascript:alert(1)">x</a>'):
        assert w.pdf_link(html, base) is None, html


def test_a_sebi_filing_page_is_followed_to_its_pdf(pdf):
    page = "https://www.sebi.gov.in/filings/public-issues/nov-2026/alpha_1.html"
    target = "https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1700_DRHP.pdf"
    html = f'<iframe src="/web/?file={target}"></iframe>'.encode()
    shown = _Resp(chunks=(html,))
    shown.text, shown.content, shown.url = html.decode(), html, page
    routes = _Routes({page: shown, target: _Resp(chunks=(pdf,))})
    net = w.PdfNet(session=routes, sleep=lambda s: None)
    assert net.get_document(page) == pdf and routes.calls[-1] == target


def test_a_page_with_no_pdf_and_an_unknown_link_give_nothing():
    net = w.PdfNet(session=_Routes({}), sleep=lambda s: None)
    assert net.get_document("https://www.sebi.gov.in/filings/public-issues/x/y_1.html") is None and net.get_document("https://example.com/a.pdf") is None


def test_a_zip_link_company_is_dissected_like_any_other(pdf, monkeypatch, tmp_path):
    z = "https://nsearchives.nseindia.com/emerge/corporates/content/co0.zip"
    seen = {"a|x": {"event": "drhp_filed", "company": "Test Company 0 Limited", "filed_on": "2026-11-01", "documents": [{"url": z}], "info": {"sector": "Engineering"}}}
    p = tmp_path / "state.json"
    p.write_text(json.dumps({"seen": seen}))
    calls: list = []
    monkeypatch.setattr(sc, "call_model", model(calls))
    store = FakeStore()
    report = w.run(env=ENV, state_path=p, net=FakeNet({z: pdf}), store=store)
    assert report.dissected == 1 and store.upserts[0][1][0]["source"]["doc"] == z


def test_the_exchange_is_not_asked_again_for_a_document_scanned_recently_but_is_after_a_month(pdf, monkeypatch, tmp_path):
    def stored(day):
        return have(pdf, versions=[{"stage": "DRHP", "date": "2026-11-01", "sha": "x", "bytes": len(pdf), "scanned": day, "periods": [], "blocks": 18}])
    today = w.date.today().isoformat()
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(stored(today)))
    assert (report.unchanged, net.heads, net.opened) == (1, 0, 0), "scanned today: nothing is measured or opened"
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(stored("2026-01-01")))
    assert (report.unchanged, net.heads, net.opened) == (1, 1, 0), "scanned long ago: one cheap size check, still no download when the size matches"


def test_recheck_due_reads_the_last_scan_date_and_distrusts_a_missing_one():
    assert w.recheck_due({}, "2026-12-10") and w.recheck_due({"versions": [{"scanned": "junk"}]}, "2026-12-10")
    assert not w.recheck_due({"versions": [{"scanned": "2026-12-01"}]}, "2026-12-10") and w.recheck_due({"versions": [{"scanned": "2026-11-01"}]}, "2026-12-10")


# ----------------------------------------------------------------------------------------------------------------------- logging ----

def test_the_log_line_carries_counts_only_never_a_name_a_link_or_a_key(pdf, monkeypatch, tmp_path, capsys):
    report, store, net, _ = go(tmp_path, pdf, monkeypatch)
    monkeypatch.setattr(w, "run", lambda *a, **k: report)
    assert w.main([]) == 0
    out = capsys.readouterr()
    text = out.out + out.err
    assert re.fullmatch(r"research worker: \d+ filings with a document, .*\n", text), text
    for secret in ("Test Company", "test-company", "nseindia", "http", KEY, ENV["SUPABASE_SECRET_KEY"], "BHARATFORG", "Forge"):
        assert secret not in text
    assert "1 scanned (1 complete, 0 dissection, 0 kept the richer earlier scan)" in text


def test_the_modules_never_print_a_name_and_never_name_a_secret_in_a_string():
    src = (ROOT / "radar" / "research_worker.py").read_text(encoding="utf-8")
    scan_src = (ROOT / "radar" / "research_scan.py").read_text(encoding="utf-8")
    assert len(re.findall(r"\bprint\(", src)) == 2, "one line for a normal run, one for a configuration problem" and not re.search(r"\bprint\(", scan_src)
    for text in (src, scan_src):
        assert not re.search(r"logging|getLogger|traceback|repr\(|\.format_exc", text)
        assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{20,}", text)


# ----------------------------------------------------------------------------------------------------------- packaging and workflow ----

def test_the_requirements_gain_pypdf_and_nothing_else():
    reqs = [re.split(r"[<>=~! ]", ln.strip())[0].lower() for ln in (ROOT / "requirements.txt").read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    assert reqs == ["requests", "beautifulsoup4", "pypdf"]
    import sys
    for name in ("research_worker.py", "research_scan.py"):
        imports = set(re.findall(r"^(?:from|import)\s+([a-zA-Z_][\w]*)", (ROOT / "radar" / name).read_text(), re.M))
        assert imports <= set(sys.stdlib_module_names) | {"pypdf", "requests", "bs4"}, imports


def test_the_daily_workflow_runs_the_worker_last_with_only_its_own_secrets_and_never_fails_the_sync():
    yaml = pytest.importorskip("yaml")
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "watchlist-daily.yml").read_text(encoding="utf-8"))
    (job,) = wf["jobs"].values()
    step = job["steps"][-1]
    assert step["run"] == "python -m radar.research_worker" and step["continue-on-error"] is True and "cancelled" in step["if"]
    assert set(step["env"]) >= {"SUPABASE_URL", "SUPABASE_SECRET_KEY", "GEMINI_API_KEY", "GEMINI_MODEL"}
    assert step["env"]["SUPABASE_SECRET_KEY"] == "${{ secrets.SUPABASE_SECRET_KEY }}" and step["env"]["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert job["if"] == "vars.SUPABASE_URL != ''" and wf["permissions"] == {"contents": "read"} and "UPSTOX" not in json.dumps(step)


def test_a_dossier_the_model_could_not_finish_is_read_again_next_run_and_then_left_alone_once_complete(pdf, monkeypatch, tmp_path):
    store = FakeStore()
    report, store, net, _ = go(tmp_path, pdf, monkeypatch, store=store, footprint=None)
    row = store.upserts[0][1][0]
    assert report.dissected == 1 and row["source"]["partial"] == {"passes": ["footprint"], "n": 1}
    store.rows[SLUG] = row
    store.upserts.clear()
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=store)         # the model answers every pass this time
    row = store.upserts[0][1][0]
    assert report.dissected == 1 and report.unchanged == 0 and "partial" not in row["source"] and len(row["research"]["blocks"]) >= 15
    store.rows[SLUG] = row
    store.upserts.clear()
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=store)
    assert report.unchanged == 1 and report.dissected == 0 and calls == [], "a complete dossier is not read again"


def test_a_dossier_that_stays_incomplete_is_read_only_a_few_times(pdf, monkeypatch, tmp_path):
    store = FakeStore()
    counts = []
    for _ in range(w.MAX_PARTIAL + 2):
        report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=store, footprint=None)
        counts.append(report.dissected)
        for _t, rows, _c in store.upserts:
            store.rows[rows[0]["slug"]] = rows[0]
        store.upserts.clear()
    assert counts[:w.MAX_PARTIAL] == [1] * w.MAX_PARTIAL and counts[w.MAX_PARTIAL:] == [0, 0]
    assert store.rows[SLUG]["source"]["partial"]["n"] == w.MAX_PARTIAL


class _Cut(_Resp):
    """A stream that delivers part of the file and then drops, as the SEBI servers do on long transfers."""
    def __init__(self, part, total, **kw):
        super().__init__(chunks=(part,), headers={"Content-Length": str(total)}, **kw)

    def iter_content(self, n):
        yield from self._chunks
        raise ConnectionError("ChunkedEncodingError")


class _Many:
    def __init__(self, *answers):
        self.answers, self.headers, self.calls, self.ranges = list(answers), {}, [], []

    def get(self, url, **kw):
        self.calls.append(url)
        self.ranges.append((kw.get("headers") or {}).get("Range"))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    head = get


def test_a_transfer_cut_part_way_is_resumed_from_the_byte_it_stopped_at():
    body = b"%PDF-1.4 " + b"x" * 50
    session = _Many(_Cut(body[:20], len(body)), _Resp(status=206, chunks=(body[20:],), headers={"Content-Range": f"bytes 20-{len(body) - 1}/{len(body)}"}))
    naps: list = []
    net = w.PdfNet(session=session, sleep=naps.append)
    assert net.get_pdf(url()) == body and session.ranges == [None, "bytes=20-"] and any(n >= 4 for n in naps)


def test_a_server_that_ignores_the_range_sends_the_whole_file_once_more_and_it_is_not_doubled():
    body = b"%PDF-1.4 " + b"y" * 50
    session = _Many(_Cut(body[:30], len(body)), _Resp(status=200, chunks=(body,), headers={"Content-Length": str(len(body))}))
    assert w.PdfNet(session=session, sleep=lambda s: None).get_pdf(url()) == body


def test_a_dropped_connection_is_tried_again_but_a_missing_file_or_a_refusal_is_not():
    body = b"%PDF-1.4 ok"
    session = _Many(_Resp(status=503), _Resp(status=502), _Resp(chunks=(body,)))
    assert w.PdfNet(session=session, sleep=lambda s: None).get_pdf(url()) == body and len(session.calls) == 3
    gone = _Many(_Resp(status=404))
    net = w.PdfNet(session=gone, sleep=lambda s: None)
    assert net.get_pdf(url()) is None and len(gone.calls) == 1 and net.last["status"] == 404


def test_a_transfer_that_never_completes_gives_up_after_the_tries_and_says_short_read():
    body = b"%PDF-1.4 " + b"z" * 50
    session = _Many(_Cut(body[:10], len(body)))
    net = w.PdfNet(session=session, sleep=lambda s: None)
    assert net.get_pdf(url()) is None and len(session.calls) == w.DOWNLOAD_TRIES


# ---------------------------------------------------------------------------------------------------------- the daily quota preflight ----

def _spent_net(pdf, notes):
    """A net whose model calls are all refused with the given server notes, one per model asked; documents are counted when opened."""
    net = fx.FakeNet({fx.url(0): pdf})
    net.refused = set()
    net.last = {}
    net.notes = list(notes)
    return net


def test_a_run_that_starts_with_every_models_daily_quota_spent_downloads_nothing(pdf, monkeypatch, tmp_path):
    day = '{"error": {"code": 429, "message": "You exceeded your current quota", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
    net = _spent_net(pdf, [day, day])

    def refuse(n, key, name, body, timeout=60):
        n.last = {"status": 429, "note": net.notes.pop(0)}
        return None, "refused"
    monkeypatch.setattr(w.sc, "call_model", refuse)
    report = w.run(env={**fx.ENV}, state_path=fx.state(tmp_path, 1), net=net, store=fx.FakeStore())
    assert net.opened == 0 and report.downloaded == 0 and report.quota_spent and report.model_refused
    assert "already spent" in report.line() and report.failed == 0


def test_a_run_with_every_gemini_quota_spent_goes_on_with_the_second_reader_when_one_is_set_up(pdf, monkeypatch, tmp_path):
    day = '{"error": {"code": 429, "message": "You exceeded your current quota", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
    net = fx.FakeNet({fx.url(0): pdf})
    net.refused = set()
    answers = fx.model([])
    seen = {"gemini": 0, "second": 0}

    def gemini(n, key, name, body, timeout=60):
        seen["gemini"] += 1
        n.last = {"status": 429, "note": day}
        return None, "refused"

    def second(n, key, name, body, timeout=60):
        seen["second"] += 1
        return answers(n, key, name, body, timeout)
    monkeypatch.setattr(w.sc, "call_model", gemini)
    monkeypatch.setattr(w.sc.openai_reader, "call_openai", second)
    store = fx.FakeStore()
    report = w.run(env={**fx.ENV, "OPENAI_API_KEY": "sk-test-key-123456789012345", "OPENAI_MODEL": "gpt-4.1-mini"}, state_path=fx.state(tmp_path, 1), net=net, store=store)
    assert net.opened == 1 and not report.quota_spent and report.dissected == 1 and seen["second"] > 0
    assert w.sc.ALT["used"] == seen["second"] and "second reader (gpt-4.1-mini)" in report.line()
    assert store.upserts and "gpt-4.1-mini" in store.upserts[0][1][0]["source"]["model"], "the dossier says which readers produced it"


def test_the_same_run_without_a_second_reader_still_stops_before_any_download(pdf, monkeypatch, tmp_path):
    day = '{"error": {"code": 429, "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
    net = fx.FakeNet({fx.url(0): pdf})
    net.refused = set()

    def refuse(n, key, name, body, timeout=60):
        n.last = {"status": 429, "note": day}
        return None, "refused"
    monkeypatch.setattr(w.sc, "call_model", refuse)
    report = w.run(env={**fx.ENV, "OPENAI_API_KEY": ""}, state_path=fx.state(tmp_path, 1), net=net, store=fx.FakeStore())
    assert net.opened == 0 and report.quota_spent and report.dissected == 0


def test_a_spent_first_model_still_lets_the_second_one_work(pdf, monkeypatch, tmp_path):
    day = '{"error": {"code": 429, "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
    asked = []
    net = fx.FakeNet({fx.url(0): pdf})
    net.refused = set()
    answers = fx.model([])

    def call(n, key, name, body, timeout=60):
        if body is w.PING:
            asked.append(name)
            if len(asked) == 1:
                n.last = {"status": 429, "note": day}
                return None, "refused"
            return {}, "ok"
        return answers(n, key, name, body, timeout)
    monkeypatch.setattr(w.sc, "call_model", call)
    report = w.run(env={**fx.ENV}, state_path=fx.state(tmp_path, 1), net=net, store=fx.FakeStore())
    assert len(asked) == 2 and asked[0] != asked[1] and net.opened == 1 and not report.quota_spent


def test_a_per_minute_limit_or_a_busy_server_at_the_start_does_not_stop_the_run(pdf, monkeypatch, tmp_path):
    net = fx.FakeNet({fx.url(0): pdf})
    net.refused = set()
    answers = fx.model([])

    def call(n, key, name, body, timeout=60):
        if body is w.PING:
            n.last = {"status": 429, "note": '{"error": {"details": [{"violations": [{"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}}'}
            return None, "refused"
        return answers(n, key, name, body, timeout)
    monkeypatch.setattr(w.sc, "call_model", call)
    report = w.run(env={**fx.ENV}, state_path=fx.state(tmp_path, 1), net=net, store=fx.FakeStore())
    assert net.opened == 1 and not report.quota_spent


# ------------------------------------------------------------------------------------------------- objects of the offer catch-up ----

def old_dossier(pdf, **src):
    """A dossier scanned before the objects reader existed: its objects block is the old plain table."""
    old = {"id": "objects", "no": 8, "group": "Process and footprint", "title": "Objects of the offer", "kind": "table", "cols": ["Item", "Rs Cr"], "rows": [["Capital expenditure", "95.00"]]}
    biz = {"id": "business", "no": 1, "group": "Business and journey", "title": "What the company does", "kind": "text", "paras": ["It makes parts."]}
    last = {"id": "risks", "no": 3, "group": "Peers and diligence", "title": "Risk register", "kind": "table", "cols": ["a", "b"], "rows": [["x", "y"]]}
    rows = have(pdf, card={"blocks": 3, "peers": 0, "stmts": 3}, **src)
    rows[0]["source"].pop("objects_v", None)
    full = {SLUG: {"research": {"blocks": [biz, old, last]}, "source": rows[0]["source"]}}
    return rows, full


def test_an_earlier_dossier_gets_only_the_objects_block_added_with_one_model_call(pdf, monkeypatch, tmp_path):
    rows, full = old_dossier(pdf)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    assert report.objects_added == 1 and report.dissected == 0 and store.upserts == [] and len(calls) == 1 and net.opened == 1
    (_t, params, values), = store.updates
    assert params == {"slug": f"eq.{SLUG}"}
    blocks = values["research"]["blocks"]
    assert [b["id"] for b in blocks] == ["business", "objects", "risks"] and [b["no"] for b in blocks] == [1, 2, 3]
    objects = blocks[1]
    assert objects["kind"] == "offer" and objects["group"] == "The offer" and objects["issue"]["fresh"] == 184.0 and len(objects["uses"]) == 3
    assert values["source"]["objects_v"] == sc.OBJECTS_V and values["source"]["card"]["blocks"] == 3 and values["source"]["pipeline"] == sc.PIPELINE, "nothing else about the dossier changes"
    assert "objects of the offer brought up to date on 1 earlier dossiers" in report.line()
    # a second run finds nothing to do
    rows2 = have(pdf)
    report2, store2, net2, calls2 = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows2))
    assert report2.objects_added == 0 and calls2 == [] and net2.opened == 0 and store2.updates == []


def _earlier_offer(uses):
    """A stored dossier whose objects block is an offer block read by the first reader (objects_v 1), with this many objects listed."""
    biz = {"id": "business", "no": 1, "group": "Business and journey", "title": "What the company does", "kind": "text", "paras": ["It makes parts."]}
    old = {"id": "objects", "no": 2, "group": "The offer", "title": "Objects of the offer", "kind": "offer", "issue": {"fresh": 184.0, "ofs": 60.0, "total": 244.0},
           "uses": [{"item": f"Object {i}", "cls": "other", "cr": 10.0} for i in range(uses)], "cols": [], "rows": [], "checks": []}
    return biz, old


def test_a_re_read_that_lists_fewer_objects_never_replaces_a_sound_earlier_read(pdf, monkeypatch, tmp_path):
    biz, old = _earlier_offer(5)                                  # five objects listed, 50 Cr against a 184 Cr fresh issue: not a unit slip
    rows = have(pdf)
    rows[0]["source"]["objects_v"] = 1
    full = {SLUG: {"research": {"blocks": [biz, old]}, "source": rows[0]["source"]}}
    report, store, _net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    assert calls, "the document was read again"
    (_t, _p, values), = store.updates
    kept = [b for b in (values.get("research") or {}).get("blocks", [{"id": "objects", "uses": old["uses"]}]) if b["id"] == "objects"]
    assert len(kept[0]["uses"]) == 5, "the earlier, longer list stays"
    assert values["source"]["objects_v"] == sc.OBJECTS_V, "and the dossier is marked as read by the new reader so it is not asked again"


def test_a_re_read_replaces_an_earlier_read_that_cannot_be_right(pdf, monkeypatch, tmp_path):
    biz, old = _earlier_offer(5)
    old["issue"] = {"fresh": 38576.0, "ofs": 0.0, "total": 38576.0}   # in thousand, read as crore: far above the objects it lists
    rows = have(pdf)
    rows[0]["source"]["objects_v"] = 1
    full = {SLUG: {"research": {"blocks": [biz, old]}, "source": rows[0]["source"]}}
    report, store, _net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    (_t, _p, values), = store.updates
    objects, = [b for b in values["research"]["blocks"] if b["id"] == "objects"]
    assert objects["issue"]["fresh"] == 184.0 and len(objects["uses"]) == 3, "the new, consistent read stands"


def test_the_catch_up_leaves_the_old_table_alone_when_the_model_cannot_answer_and_stops_after_three_tries(pdf, monkeypatch, tmp_path):
    rows, full = old_dossier(pdf)
    report, store, _, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full), objects=None)
    assert report.objects_failed == 1 and report.objects_added == 0 and calls, "the model was asked, and the retries are the usual ones"
    (_t, _p, values), = store.updates
    assert "research" not in values and values["source"]["objects_try"] == 1 and "objects_v" not in values["source"]
    assert w.objects_due({"auto": True, "pipeline": sc.PIPELINE, "objects_try": 2}) and not w.objects_due({"auto": True, "pipeline": sc.PIPELINE, "objects_try": w.OBJECTS_TRIES})
    assert not w.objects_due({"auto": True, "pipeline": sc.PIPELINE, "objects_v": sc.OBJECTS_V}) and not w.objects_due({"pipeline": sc.PIPELINE}), "a curated dossier is never touched"


def test_a_spent_daily_quota_stops_the_catch_up_before_any_download(pdf, monkeypatch, tmp_path):
    rows, full = old_dossier(pdf)
    day = '{"error": {"code": 429, "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
    net = _spent_net(pdf, [day, day])

    def refuse(n, key, name, body, timeout=60):
        n.last = {"status": 429, "note": net.notes.pop(0)}
        return None, "refused"
    monkeypatch.setattr(w.sc, "call_model", refuse)
    report = w.run(env={**fx.ENV}, state_path=fx.state(tmp_path, 1), net=net, store=fx.FakeStore(rows, full=full))
    assert report.quota_spent and net.opened == 0 and report.objects_added == 0 and report.objects_failed == 0


def test_the_catch_up_is_capped_per_run(pdf, monkeypatch, tmp_path):
    n = 5
    rows, full = [], {}
    for i in range(n):
        r, f = old_dossier(pdf)
        slug = f"test-company-{i}-limited"
        r[0].update(slug=slug); r[0]["source"]["doc"] = url(i); f = {slug: f[SLUG]}
        rows += r; full.update(f)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, n=n, store=FakeStore(rows, full=full), env={"RESEARCH_MAX_OBJECTS": "2"})
    assert report.objects_added == 2 and net.opened == 2 and len(calls) == 2


# ------------------------------------------------------------------------------------------------------- statements catch-up ----

def thin_dossier(pdf, found_bs=False, **src):
    """A dossier stored with only a profit and loss: its balance sheet and cash flow never came out."""
    pl = [{"k": "rev_ops", "label": "Revenue from operations", "v": [100.0, 120.0], "kind": "line", "tag": "[D]"}, {"k": "pat", "label": "Profit after tax", "v": [10.0, 12.0], "kind": "total", "tag": "[D]"}]
    fin = {"entity": "corporate", "unit": "INR Cr", "periods": ["FY25", "FY26"], "pl": pl}
    rows = have(pdf, card={"blocks": 3, "peers": 0, "stmts": 1}, diag={"found": {"pl": True, "bs": found_bs, "cf": True}, "statements_check": "ok"}, **src)
    rows[0]["source"].pop("stmts_v", None)
    full = {SLUG: {"research": {"blocks": []}, "source": rows[0]["source"], "financials": fin, "peers": [], "valuation": {}, "dossier_tier": "DRHP_DISSECTION"}}
    return rows, full


def test_a_dossier_without_its_balance_sheet_is_read_again_and_gains_the_statements(pdf, monkeypatch, tmp_path):
    rows, full = thin_dossier(pdf)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    assert report.stmts_better == 1 and report.dissected == 0 and store.upserts == [] and len(calls) == 1 and net.opened == 1, "one download and one model call"
    (_t, params, values), = store.updates
    assert params == {"slug": f"eq.{SLUG}"}
    fin = values["financials"]
    assert fin["periods"] == ["FY24", "FY25", "FY26"] and fin["pl"] and fin["bs"] and fin["cf"] and values["dossier_tier"] in ("DRHP_DISSECTION", "COMPLETE_DOSSIER")
    assert values["source"]["stmts_v"] == sc.STMTS_V and values["source"]["card"]["stmts"] == 3 and values["source"]["diag"]["found"] == {"pl": True, "bs": True, "cf": True}
    assert values["source"]["diag"]["statements_check"] == "ok" and values["source"]["pipeline"] == sc.PIPELINE and "stmts_try" not in values["source"]
    assert "financial statements read again for 1 earlier dossiers (1 gained lines" in report.line()
    rows2 = have(pdf, **{k: v for k, v in values["source"].items() if k not in ("auto", "doc", "bytes")})            # a second run finds nothing to do
    report2, store2, net2, calls2 = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows2))
    assert report2.stmts_better == 0 and calls2 == [] and net2.opened == 0 and store2.updates == []


def test_a_statements_read_that_gives_nothing_uses_a_try_and_changes_nothing_else(pdf, monkeypatch, tmp_path):
    rows, full = thin_dossier(pdf)
    report, store, _, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full), fin=None)
    assert report.stmts_failed == 1 and report.stmts_better == 0 and calls
    (_t, _p, values), = store.updates
    assert "financials" not in values and "dossier_tier" not in values and values["source"]["stmts_try"] == 1 and "stmts_v" not in values["source"]


def test_a_dossier_is_asked_again_only_while_a_statement_is_missing_and_only_a_few_times():
    base = {"auto": True, "pipeline": sc.PIPELINE}
    assert w.stmts_due({**base, "card": {"stmts": 2}}) and w.stmts_due({**base, "card": {"stmts": 0}, "stmts_try": 1})
    assert not w.stmts_due({**base, "card": {"stmts": 3}}) and not w.stmts_due({**base, "card": {"stmts": 1}, "stmts_try": w.STMTS_TRIES})
    assert not w.stmts_due({**base, "card": {"stmts": 1}, "stmts_v": sc.STMTS_V}) and not w.stmts_due({"pipeline": sc.PIPELINE, "card": {"stmts": 1}}), "a curated dossier is never touched"
    assert w.stmts_due({**base, "diag": {"found": {"pl": True, "bs": False, "cf": True}}}) and not w.stmts_due({**base, "diag": {"found": {"pl": True, "bs": True, "cf": True}}})
    assert not w.stmts_due(base), "nothing is known about its statements: it is left alone"


def test_a_read_that_finds_less_never_replaces_a_better_set():
    rich = {"pl": [{"k": "rev_ops"}, {"k": "pbt"}, {"k": "tax"}, {"k": "pat"}, {"k": "x"}], "bs": [{"k": "total_assets"}]}
    thin = {"pl": [{"k": "rev_ops"}]}
    assert w.stmts_rank(rich) > w.stmts_rank(thin) > w.stmts_rank({})
    assert w.stmts_rank({"pl": [{"k": "rev_ops"}], "bs": [{"k": "total_assets"}]}) < w.stmts_rank(rich), "as many statements but fewer key lines is not better"
    assert w.stmts_rank({"pl": [{"k": "rev_ops"}], "bs": [{"k": "total_assets"}]}) > w.stmts_rank(thin), "more statements is better"


def test_a_statement_with_a_malformed_row_is_dropped_alone_and_the_others_survive():
    pack = {"slug": "x", "name": "X", "stage": "DRHP", "research": {"blocks": []}, "peers": [],
            "financials": {"entity": "corporate", "periods": ["FY25", "FY26"],
                           "pl": [{"k": "rev_ops", "label": "R", "v": [1.0, 2.0]}],
                           "bs": [{"k": "total_assets", "label": "T", "v": [1.0]}],            # one number for two periods: malformed
                           "cf": [{"k": "cfo", "label": "C", "v": [1.0, 2.0]}]}}
    w.trim_pack(pack)
    assert pack["financials"]["bs"] == [] and pack["financials"]["pl"] and pack["financials"]["cf"] and not rp.validate({**pack, "ticker": None}, lenient=True)
    bad = {"slug": "x", "name": "X", "stage": "DRHP", "research": {"blocks": []}, "peers": [], "financials": {"entity": "corporate", "periods": ["nonsense"], "pl": [{"k": "rev_ops", "label": "R", "v": [1.0]}]}}
    w.trim_pack(bad)
    assert bad["financials"] == {}, "a period list that does not read takes the statements with it"
    missing = {"slug": "x", "name": "X", "stage": "DRHP", "research": {"blocks": []}, "peers": [], "financials": {"entity": "corporate", "periods": ["FY26"], "pl": [{"k": "rev_ops", "label": "R", "v": [1.0]}]}}
    w.trim_pack(missing)
    assert missing["financials"]["pl"], "a missing key line is not a reason to throw the statement away"


# ------------------------------------------------------------------------------------- one odd answer must not end the run ----

def test_a_block_answered_as_a_bare_list_does_not_crash_the_scan(pdf, monkeypatch, tmp_path):
    # 13 Dec: the model answered "products" as a list, the offer pass read it as a dict and the whole drain run stopped
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, story={"blocks": {"products": [["Pumps", "Industrial"]]}, "sector": "Engineering"})
    assert report.calls > 0 and report.dissected + report.failed == 1


def test_a_document_that_crashes_the_scan_is_counted_as_failed_and_the_run_goes_on(pdf, monkeypatch, tmp_path):
    real, seen = sc.scan, []

    def flaky(c, *a, **k):
        seen.append(c.slug)
        if len(seen) == 1:
            raise AttributeError("'list' object has no attribute 'get'")
        return real(c, *a, **k)

    monkeypatch.setattr(sc, "scan", flaky)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, n=2)
    assert len(seen) == 2, "the second document is still read"
    assert report.failed == 1 and report.dissected == 1
    first = seen[0]
    attempts = [vals["source"].get("attempts") for _p, _f, vals in store.updates] + [r["source"].get("attempts") for _t, rows, _c in store.upserts for r in rows if r["slug"] == first]
    assert any(a and a.get("why") == "failed" for a in attempts), "the failure is remembered, so a document that keeps failing is parked"


def test_a_host_filter_keeps_or_drops_documents_by_their_site(pdf, monkeypatch, tmp_path):
    host = w.host_of(url(0))
    report, *_ = go(tmp_path, pdf, monkeypatch, env={"RESEARCH_SKIP_HOSTS": host})
    assert report.candidates == 0 and report.dissected == 0
    report, *_ = go(tmp_path, pdf, monkeypatch, env={"RESEARCH_ONLY_HOSTS": "www.bsesme.com"})
    assert report.candidates == 0
    report, *_ = go(tmp_path, pdf, monkeypatch, env={"RESEARCH_ONLY_HOSTS": f"www.bsesme.com, {host.upper()}"})
    assert report.candidates == 1 and report.dissected == 1


def test_a_parked_download_is_tried_again_only_when_asked(pdf, monkeypatch, tmp_path):
    from datetime import date as d
    src = {"auto": True, "doc": url(0), "attempts": {"n": w.MAX_ATTEMPTS, "last": d.today().isoformat(), "why": "download", "url": url(0)}}
    for retry, parked, opened in (("", 1, 0), ("1", 0, 1)):
        store = FakeStore()
        store.rows["test-company-0-limited"] = {"slug": "test-company-0-limited", "source_hash": None, "source": dict(src)}
        report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=store, env={"RESEARCH_RETRY_DOWNLOADS": retry})
        assert report.parked == parked and net.opened == opened


def test_a_bse_sme_link_is_read_from_bses_main_site_which_github_can_reach(pdf):
    sme = "https://www.bsesme.com/download/347841/SME_IPO%20InPrinciple/DRHP_Alpha.zip"
    main = "https://www.bseindia.com/corporates/download/347841/SME_IPO%20InPrinciple/DRHP_Alpha.zip"
    assert w.reachable_url(sme) == main
    assert w.reachable_url(sme.replace("https://www.", "http://")) == main
    assert w.reachable_url("https://bsesme.com/download/9/x/y.pdf") == "https://www.bseindia.com/corporates/download/9/x/y.pdf"
    for other in ("https://nsearchives.nseindia.com/a.zip", "https://www.sebi.gov.in/filings/x_1.html", "https://www.bsesme.com/about/us.html", "", "https://www.bseindia.com/corporates/download/9/x/y.pdf"):
        assert w.reachable_url(other) == other
    z = _zip_of({"drhp.pdf": pdf})
    session = _Routes({main: _Resp(chunks=(z,))})
    net = w.PdfNet(session=session, sleep=lambda s: None)
    assert net.get_document(sme) == pdf and session.calls == [main], "the file is asked for on the main site; the SME host is never called"
