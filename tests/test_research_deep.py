"""The deeper Research Desk reads: the glossary of terms unique to a company, the deeper passes that arrive for earlier dossiers, and the photographs copied from the offer document.
A small real PDF (reportlab, Pillow for the pictures) and a stand-in for the model. No network, no key, no database."""
from __future__ import annotations

import base64
import io
import random

import pytest

import _research_fixture as fx
from _research_fixture import FakeStore, go, url
from radar import research_pack as rp
from radar import research_scan as sc
from radar import research_worker as w
from test_research_scan import CAND, run_scan
from test_research_worker import SLUG, have

reportlab = pytest.importorskip("reportlab")
Image = pytest.importorskip("PIL.Image")


def jpeg(seed: int, size=(420, 280), quality=40) -> bytes:
    """A noisy but smooth-enough picture: a real JPEG that is big enough to count as a photograph and small enough to be kept."""
    rnd = random.Random(seed)
    img = Image.new("RGB", (size[0] // 8, size[1] // 8))
    img.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(img.width * img.height)])
    img = img.resize(size, Image.BICUBIC)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality)
    return out.getvalue()


def pdf_with_pictures(on_pages: dict[int, list[bytes]]) -> bytes:
    """The standard test document with JPEG pictures drawn on the given (zero-based) pages."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    import textwrap
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for i, lines in enumerate(fx.PAGES):
        y = 800
        for line in lines:
            for part in textwrap.wrap(line, 95) or [""]:
                c.setFont("Helvetica", 9)
                c.drawString(40, y, part)
                y -= 12
        for k, raw in enumerate(on_pages.get(i, [])):
            c.drawImage(ImageReader(io.BytesIO(raw)), 40 + 150 * k, 300, width=140, height=95)
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="module")
def doc():
    pdf = fx.make_pdf(fx.PAGES)
    return sc.outline(w.page_texts(pdf), "DRHP", pdf)


# ------------------------------------------------------------------------------------------------------------------------ glossary ----

def test_the_glossary_keeps_only_terms_the_document_itself_uses_and_leaves_out_everyday_words(doc):
    out, _ = run_scan(doc)
    g = next(b for b in out.pack["research"]["blocks"] if b["id"] == "glossary")
    assert g["kind"] == "terms" and g["group"] == sc.GROUPS[6] and g["no"] == len([b for b in out.pack["research"]["blocks"] if b["id"] != "catalysts"])
    names = [t["t"] for t in g["items"]]
    assert "Closed-die forging" in names and "Unit I" in names and "Unit II" in names
    assert "Made-up Brand" not in names, "a term the document never prints is dropped"
    assert "IPO" not in names, "an everyday market term is not unique to the company"
    assert all(t["k"] in sc.TERM_KINDS and t["d"] for t in g["items"])


def test_a_glossary_of_fewer_than_three_grounded_terms_is_not_made(doc):
    thin = {"blocks": {"glossary": {"items": [{"t": "Closed-die forging", "k": "Process", "d": "Shaping heated steel inside a die."}, {"t": "Made-up Brand", "k": "Brand", "d": "Not in the document."}]}}}
    out, _ = run_scan(doc, glossary=thin)
    assert "glossary" not in [b["id"] for b in out.pack["research"]["blocks"]]


def test_the_glossary_is_part_of_the_pack_and_the_pack_still_validates(doc):
    out, _ = run_scan(doc)
    assert rp.validate({**out.pack, "ticker": None}) == [] and "terms" in rp.BLOCK_KINDS and rp.LIMITS["blocks"] >= len(sc.ORDER) + 1


# ------------------------------------------------------------------------------------------------------------------ deeper blocks ----

def test_the_deeper_passes_add_thirteen_blocks_each_grounded_in_the_document(doc):
    out, calls = run_scan(doc)
    blocks = {b["id"]: b for b in out.pack["research"]["blocks"]}
    new = ["claims", "people", "order_book", "cost_structure", "results_drivers", "shareholding", "capital_history", "kpis", "promoters", "litigation", "related_party", "industry_drivers", "glossary"]
    assert all(n in blocks for n in new) and out.calls == len(calls) == 17
    assert blocks["people"]["rows"][0][1] == "410" and blocks["litigation"]["rows"][0][3] == "2.40"
    assert out.diag["glossary"] == out.diag["deep_a"] == out.diag["deep_b"] == out.diag["deep_c"] == "ok"
    assert out.pack["research"]["blocks"][-1]["id"] == "glossary"


def test_a_number_the_document_never_printed_is_blanked_in_a_deeper_block(doc):
    wrong = {"blocks": {"people": {"cols": ["Function or category", "Headcount", "Note"], "rows": [["Permanent employees", "733", "–"], ["Contract workers", "120", "–"]]}}}
    out, _ = run_scan(doc, deep_a=wrong)
    people = next(b for b in out.pack["research"]["blocks"] if b["id"] == "people")
    assert people["rows"] == [["Contract workers", "120", "–"]], "the row whose only figure was invented does not survive"


def test_a_failed_deeper_pass_loses_only_its_own_blocks(doc):
    out, _ = run_scan(doc, deep_b=None)
    ids = [b["id"] for b in out.pack["research"]["blocks"]]
    assert out.diag["deep_b"] == "failed" and not {"shareholding", "capital_history", "kpis", "promoters"} & set(ids) and {"claims", "litigation", "glossary", "business"} <= set(ids)


# -------------------------------------------------------------------------------------------------------------- earlier dossiers ----

def early(pdf, **src):
    """A dossier stored before the deeper passes and pictures existed: it has the older blocks only."""
    biz = {"id": "business", "no": 1, "group": "Business and journey", "title": "What the company does", "kind": "text", "paras": ["It makes parts."]}
    risks = {"id": "risks", "no": 2, "group": "Peers and diligence", "title": "Risk register", "kind": "table", "cols": ["a", "b"], "rows": [["x", "y"]]}
    rows = have(pdf, card={"blocks": 2, "peers": 0, "stmts": 3}, **src)
    rows[0]["source"].pop("late", None)
    rows[0]["source"].pop("pics_v", None)
    return rows, {SLUG: {"research": {"blocks": [biz, risks]}, "source": rows[0]["source"]}}


def test_the_due_checks_name_exactly_what_an_earlier_dossier_lacks():
    base = {"auto": True, "pipeline": sc.PIPELINE, "objects_v": sc.OBJECTS_V}
    assert w.late_missing(base) == list(sc.LATE) and w.pics_due(base) and w.extras_due(base)
    done = {**base, "late": list(sc.LATE), "pics_v": sc.PICS_V}
    assert w.late_missing(done) == [] and not w.pics_due(done) and not w.extras_due(done)
    assert w.late_missing({**base, "late": ["glossary", "deep_a"]}) == ["deep_b", "deep_c", "catalysts"]
    assert w.late_missing({**base, "late_try": w.LATE_TRIES}) == [] and not w.pics_due({**base, "pics_try": w.PICS_TRIES})
    assert not w.extras_due({"pipeline": sc.PIPELINE}), "a curated dossier is never touched"


def test_an_earlier_dossier_gets_the_four_deeper_passes_and_its_pictures_with_one_download(monkeypatch, tmp_path):
    pdf = pdf_with_pictures({3: [jpeg(1)], 4: [jpeg(2)]})
    rows, full = early(pdf)
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    assert report.dissected == 0 and store.upserts[0][0] == "research_images" and net.opened == 1 and len(calls) == 5, "one model call for each deeper pass, none for the pictures"
    imgs = store.upserts[0][1]
    assert [r["idx"] for r in imgs] == [0, 1] and all(r["mime"] == "image/jpeg" and r["caption"].startswith("Offer document, page ") for r in imgs)
    assert base64.b64decode(imgs[0]["b64"]).startswith(b"\xff\xd8") and store.deletes == [("research_images", {"slug": f"eq.{SLUG}"})]
    (_t, params, values), = store.updates
    ids = [b["id"] for b in values["research"]["blocks"]]
    assert ids[0] == "business" and ids[-1] == "glossary" and "risks" in ids and "claims" in ids and [b["no"] for b in values["research"]["blocks"] if b["id"] != "catalysts"] == list(range(1, len(ids)))
    assert set(values["source"]["late"]) == set(sc.LATE) and values["source"]["pics_v"] == sc.PICS_V and values["source"]["card"]["blocks"] == len(ids)
    assert report.late_added == 1 and report.pics_added == 1 and "pictures" in report.line()
    again = go(tmp_path, pdf, monkeypatch, store=FakeStore(have(pdf)))
    assert again[0].late_added == 0 and again[3] == [] and again[2].opened == 0, "a second run has nothing to do"


def test_a_deeper_pass_that_fails_is_tried_again_up_to_three_times_and_keeps_what_worked(monkeypatch, tmp_path):
    pdf = fx.make_pdf(fx.PAGES)
    rows, full = early(pdf)
    report, store, _, _ = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full), deep_c=None)
    (_t, _p, values), = store.updates
    assert set(values["source"]["late"]) == {"glossary", "deep_a", "deep_b", "catalysts"} and values["source"]["late_try"] == 1 and report.late_failed == 1
    ids = [b["id"] for b in values["research"]["blocks"]]
    assert "claims" in ids and "litigation" not in ids


def test_a_document_without_pictures_is_finished_for_pictures_and_never_downloaded_again(monkeypatch, tmp_path):
    pdf = fx.make_pdf(fx.PAGES)
    rows, full = early(pdf)
    rows[0]["source"]["late"] = list(sc.LATE)                     # the deeper passes are done; only the pictures are still to be looked at
    report, store, net, calls = go(tmp_path, pdf, monkeypatch, store=FakeStore(rows, full=full))
    assert calls == [] and store.upserts == [] and net.opened == 1
    (_t, _p, values), = store.updates
    assert values["source"]["pics_v"] == sc.PICS_V and "research" not in values and report.pics_added == 0


def test_a_rate_limited_catch_up_uses_no_try_and_keeps_every_pass_for_later(monkeypatch, tmp_path):
    pdf = fx.make_pdf(fx.PAGES)
    rows, full = early(pdf, pics_v=sc.PICS_V)
    monkeypatch.setattr(sc, "call_model", lambda n, key, name, body, timeout=60: ({}, "ok") if body is w.PING else (None, "refused"))
    net = fx.FakeNet({url(0): pdf})
    report = w.run(env={**fx.ENV}, state_path=fx.state(tmp_path, 1), net=net, store=FakeStore(rows, full=full))
    assert report.model_refused or report.quota_spent


# ------------------------------------------------------------------------------------------------------------------------ pictures ----

def test_photographs_from_the_business_pages_are_kept_and_a_repeated_letterhead_is_not():
    head = jpeg(9)
    pdf = pdf_with_pictures({2: [jpeg(1), head], 3: [jpeg(2), head], 4: [jpeg(3), head], 8: [jpeg(4)]})
    d = sc.outline(w.page_texts(pdf), "DRHP", pdf)
    pics = sc.pictures(d)
    assert len(pics) == 3 and [p["page"] for p in pics] == sorted(p["page"] for p in pics), "three photographs, the letterhead on three pages is dropped, the page outside business and history is ignored"
    assert all(base64.b64decode(p["b64"]).startswith(b"\xff\xd8") and p["w"] >= sc.PIC_MIN_W and p["h"] >= sc.PIC_MIN_H for p in pics)


def test_small_images_and_a_document_with_no_pictures_give_nothing(doc):
    tiny = pdf_with_pictures({2: [jpeg(5, size=(200, 120))]})
    assert sc.pictures(sc.outline(w.page_texts(tiny), "DRHP", tiny)) == []
    assert sc.pictures(doc) == [], "a document with no picture raises nothing"
    assert sc.pictures(sc.outline(["a"] * 6, "DRHP")) == [], "a document read without its bytes has no pictures"


def test_no_more_than_eight_pictures_and_each_under_the_size_cap():
    pdf = pdf_with_pictures({2: [jpeg(i) for i in range(20, 24)], 3: [jpeg(i) for i in range(30, 34)], 4: [jpeg(i) for i in range(40, 44)]})
    pics = sc.pictures(sc.outline(w.page_texts(pdf), "DRHP", pdf))
    assert len(pics) == sc.PIC_MAX and all(len(base64.b64decode(p["b64"])) <= sc.PIC_BYTES for p in pics)


def test_a_full_scan_stores_its_pictures_beside_the_dossier(monkeypatch, tmp_path):
    pdf = pdf_with_pictures({3: [jpeg(1)]})
    report, store, _, _ = go(tmp_path, pdf, monkeypatch)
    tables = [t for t, _r, _c in store.upserts]
    assert tables == ["research_dossiers", "research_images"] and report.pics_added == 1
    assert store.upserts[0][1][0]["source"]["pics_v"] == sc.PICS_V and set(store.upserts[0][1][0]["source"]["late"]) == set(sc.LATE)


# ------------------------------------------------------------------------------------------------------------------------ catalysts ----

def test_the_catalysts_pass_keeps_dated_events_with_sizes_the_document_prints_and_drops_the_rest(doc):
    out, calls = run_scan(doc)
    b = next(x for x in out.pack["research"]["blocks"] if x["id"] == "catalysts")
    assert b["kind"] == "catalysts" and out.diag["catalysts"] == "ok" and "no" not in b
    assert [r["when"] for r in b["pos"]] == ["Q2 FY27", "On listing", "Not dated"] and b["pos"][0]["cr"] == 60.0 and b["pos"][1]["cr"] == 25.0 and "cr" not in b["pos"][2]
    assert [r["when"] for r in b["neg"]] == ["FY28", "Open", "Open"] and "cr" not in b["neg"][0] and b["neg"][1]["cr"] == 2.4
    assert "cr" not in b["neg"][2], "a size the document does not print is the model's own and is left off the event, which stays"
    assert all(r["source"] for r in b["pos"][:2] + b["neg"]) and not [t for r in b["pos"] + b["neg"] for t in (r["event"],) if sc.BANNED.search(t)]


def test_the_catalysts_block_is_left_out_when_the_model_names_fewer_than_two_events(doc):
    one = {"blocks": {"catalysts": {"pos": [{"when": "FY27", "event": "A second forging line is due to be commissioned."}], "neg": []}}}
    out, _ = run_scan(doc, catalysts=one)
    assert "catalysts" not in {b["id"] for b in out.pack["research"]["blocks"]}


def test_an_earlier_dossier_with_every_other_pass_done_is_asked_only_for_the_catalysts():
    base = {"auto": True, "pipeline": sc.PIPELINE, "objects_v": sc.OBJECTS_V, "late": ["glossary", "deep_a", "deep_b", "deep_c"], "pics_v": sc.PICS_V}
    assert w.late_missing(base) == ["catalysts"] and w.extras_due(base)
