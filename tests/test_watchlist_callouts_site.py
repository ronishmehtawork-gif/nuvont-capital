"""Team call-outs, in a real browser against the stand-in database: the Desk Overview tab, the Company View panel, posting, the pre-save warning, what other
members see, the "New" marks, archive and delete, every refusal in words, a quiet poll, offline, and nothing leaving the page but its own requests.

Every company, person and note is invented ("Demo ..."). The clock is Tuesday 1 December 2026, 11:30 in India. Set WL_SHOTS to a folder to keep the screenshots
these tests take at 1440 and 390."""
from __future__ import annotations

import os
import re

import wl_backend as wb
from test_watchlist_site import (  # noqa: F401  (fixtures: chrome, origin, open_page)
    chrome, login, open_company, open_page, origin, toast, wait_until)

A, D = wb.ANALYST["id"], wb.ADMIN["id"]
TAB = '#work .subtabs button[data-sub="callouts"]'
PANEL = "#co-team"
REMINDER = ("Call-outs are short facts and questions for the team: what was filed, what changed, what needs clearing up. Say what a filing or figure shows. "
            "Do not write what anyone should do with a share.")


def seed(be, uid, ticker, note, minutes_ago=60, topic="results", archived=False, **kw):
    be.co_next += 1
    stamp = wb._iso(minutes_ago)
    r = {"id": 500 + be.co_next, "user_id": uid, "ticker": ticker, "topic": topic, "note": note, "ref_kind": None, "ref_id": None, "link_label": None,
         "link_url": None, "archived_at": wb._iso(max(minutes_ago - 1, 0)) if archived else None, "created_at": stamp, "updated_at": stamp}
    r.update(kw)
    be.callouts.append(r)
    return r


def team(*rows):
    def go(be):
        for r in rows:
            seed(be, *r[:4], **(r[4] if len(r) > 4 else {}))
    return go


def shot(page, name):
    folder = os.environ.get("WL_SHOTS")
    if folder:
        os.makedirs(folder, exist_ok=True)
        page.screenshot(path=os.path.join(folder, name + ".png"))


def no_overflow(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def open_tab(page):
    page.click(TAB)
    page.wait_for_selector("#work .tc-list, #work .empty-work")


def write(page, note, topic=None, ref=None):
    if topic:
        page.select_option(f"{PANEL} #tc-topic", topic)
    if ref is not None:
        page.select_option(f"{PANEL} #tc-ref", ref)
    page.fill(f"{PANEL} #tc-note", note)


def posts(be):
    return [r for r in be.log if r["method"] == "POST" and r["path"].endswith("/team_callouts")]


def text(page, sel=PANEL):
    return " ".join(page.inner_text(sel).split())


# ----- Desk Overview ----------------------------------------------------------------------------------------------------------------

def test_the_overview_has_a_third_tab_and_says_plainly_when_nobody_has_posted(open_page):
    page, be = open_page()
    assert page.locator("#work .subtabs button").all_inner_texts() == ["Digest", "Results at a Glance", "Team call-outs"]
    open_tab(page)
    assert page.get_attribute(TAB, "aria-selected") == "true"
    t = text(page, "#work")
    assert "No call-outs yet" in t and "Open a company and add a short factual note in its Team call-outs panel." in t
    assert "0 open call-outs from the last 30 days" in t
    assert REMINDER in t
    assert page.problems == []


def test_the_list_shows_who_wrote_what_about_which_stock_newest_first_and_the_link_to_the_real_item(open_page):
    def setup(be):
        seed(be, D, "DEMOFORGE", "Demo: order inflow figure needs a second look in the filing.", 30, topic="orders")
        seed(be, A, "DEMOPHARMA", "Demo: my own note on the board outcome.", 90, topic="governance")
        ann = next(a for a in be.anns if a["ticker"] == "DEMOFORGE")
        seed(be, D, "DEMOFORGE", "Demo: what does this filing change for capacity?", 10, topic="clarify", ref_kind="announcement", ref_id=ann["id"],
             link_label=ann["title"][:160], link_url=ann["pdf_url"])
    page, be = open_page(setup=setup)
    ann = next(a for a in be.anns if a["ticker"] == "DEMOFORGE")
    open_tab(page)
    items = page.locator("#work .tc-item")
    assert items.count() == 3
    first = " ".join(items.nth(0).inner_text().split())
    assert first.startswith("Demo Forge") or "DEMOFORGE" in first
    assert "To clarify" in first and "what does this filing change for capacity?" in first and "Demo Desk Admin" in first and "About:" in first
    a = items.nth(0).locator(".tc-ref a")
    assert a.get_attribute("href") == ann["pdf_url"] and a.get_attribute("rel") == "noopener noreferrer" and a.get_attribute("target") == "_blank"
    order = [" ".join(items.nth(i).inner_text().split()) for i in range(3)]
    assert "what does this filing change" in order[0] and "order inflow" in order[1] and "my own note" in order[2], "newest first"
    assert "You ·" in order[2] and "Demo Desk Admin ·" in order[0]
    assert page.problems == []


def test_new_since_the_last_visit_is_marked_counted_on_the_tab_and_cleared_in_the_database_once_the_list_is_open(open_page):
    fill = team((D, "DEMOFORGE", "Demo: first note by the admin.", 120), (D, "DEMOPHARMA", "Demo: second note by the admin.", 50),
                (A, "DEMOBANK", "Demo: the analyst's own note is never new to the analyst.", 40))

    def setup(be):
        fill(be)
        be.seen[A] = wb._iso(90)    # last opened 90 minutes ago: only the 50-minute-old note by the admin is new
    page, be = open_page(setup=setup)
    wait_until(page, "document.querySelector('.subtabs button[data-sub=\"callouts\"] .sub-n') !== null")
    badge = page.locator(f"{TAB} .sub-n")
    assert badge.inner_text() == "1" and page.get_attribute(TAB, "aria-label") == "Team call-outs, 1 new since your last visit"
    open_tab(page)
    assert "1 new since your last visit" in text(page, "#work .gl-l, #work .gl-bar")
    news = page.locator("#work .tc-new")
    assert news.count() == 1 and "second note by the admin" in page.locator("#work .tc-item", has=page.locator(".tc-new")).inner_text()
    page.wait_for_timeout(300)
    marks = [r for r in be.log if r["method"] == "PATCH" and r["path"].endswith("/profiles")]
    assert len(marks) == 1 and set(marks[0]["body"]) == {"callouts_seen_at"} and marks[0]["query"]["id"] == "eq." + A
    assert be.seen[A] is not None and be.seen[A] > wb._iso(90)
    assert page.locator("#work .tc-new").count() == 1, "the marks stay while the list is open"
    page.click('#work .subtabs button[data-sub="digest"]')
    assert page.locator(f"{TAB} .sub-n").count() == 0, "the database now knows the member has seen them"
    open_tab(page)
    assert page.locator("#work .tc-new").count() == 0
    n = len([r for r in be.log if r["method"] == "PATCH" and r["path"].endswith("/profiles")])
    page.click('#work .subtabs button[data-sub="digest"]'); open_tab(page); page.wait_for_timeout(300)
    assert len([r for r in be.log if r["method"] == "PATCH" and r["path"].endswith("/profiles")]) == n, "nothing newer, so nothing is written"
    assert page.problems == []


def test_the_filters_narrow_by_list_author_and_topic_and_the_archive_view_is_loaded_only_when_asked(open_page):
    page, be = open_page(setup=team(
        (D, "DEMOMETAL", "Demo: on Desk Core only.", 20, {"topic": "rating"}), (D, "DEMOFORGE", "Demo: on both lists.", 30, {"topic": "orders"}),
        (A, "DEMOBANK", "Demo: mine.", 40, {"topic": "results"}),
        (D, "DEMOFORGE", "Demo: an old open one.", 60 * 24 * 45, {"topic": "news"}),
        (A, "DEMOAUTO", "Demo: archived by me.", 120, {"topic": "other", "archived": True})))
    n = len([r for r in be.log if r["path"].endswith("/team_callouts")])
    open_tab(page)
    chips = [c.replace("\n", "") for c in page.locator('#work [aria-label="Filter call-outs"] .chip').all_inner_texts()]
    assert chips == ["All3", "On my watchlist2", "Written by me1", "Archived and older"]
    assert page.locator("#work .tc-item").count() == 3
    page.click('#work [aria-label="Filter call-outs"] .chip:has-text("Written by me")')
    assert page.locator("#work .tc-item").count() == 1 and "Demo: mine." in page.inner_text("#work .tc-list")
    page.click('#work [aria-label="Filter call-outs"] .chip:has-text("All")')
    page.select_option("#tc-topic-f", "orders")
    assert page.locator("#work .tc-item").count() == 1 and "Demo: on both lists." in page.inner_text("#work .tc-list")
    page.select_option("#tc-topic-f", "")
    assert not [r for r in be.log[n:] if r["query"].get("or")], "the archive is not asked for until it is opened"
    page.click('#work [aria-label="Filter call-outs"] .chip:has-text("Archived and older")')
    page.wait_for_selector("#work .tc-item.arch")
    got = [r for r in be.log if r["query"].get("or")]
    assert len(got) == 1 and got[0]["query"]["limit"] == "200" and got[0]["query"]["or"].startswith("(archived_at.not.is.null,created_at.lt.")
    arch = [" ".join(i.split()) for i in page.locator("#work .tc-item").all_inner_texts()]
    assert len(arch) == 2 and any("archived by me" in a and "archived" in a.split("·")[-1] for a in arch) and any("an old open one" in a for a in arch)
    assert "removed each day" in text(page, "#work .gl-bar")
    assert page.problems == []


# ----- Company View -----------------------------------------------------------------------------------------------------------------

def test_the_company_panel_has_the_form_the_reminder_and_no_free_text_links_files_images_or_priorities(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    t = text(page)
    assert t.startswith("Team call-outs") and REMINDER in t
    assert page.locator(f"{PANEL} textarea").count() == 1 and page.get_attribute(f"{PANEL} textarea", "maxlength") == "280"
    assert page.locator(f"{PANEL} input").count() == 0, "no address, file, image or priority can be typed or attached"
    assert page.locator(f"{PANEL} select").count() == 2
    topics = page.locator(f"{PANEL} #tc-topic option").all_inner_texts()
    assert topics == ["Results", "Orders", "Concall", "Governance", "Corporate action", "Rating", "To clarify", "Block deal", "News", "Other"]
    groups = page.eval_on_selector_all(f"{PANEL} #tc-ref optgroup", "els => els.map(e => e.label)")
    assert groups == ["Filings", "Headlines", "Block deals"]
    assert page.locator(f"{PANEL} #tc-ref optgroup[label='Block deals'] option").first.inner_text().startswith("30 Nov 2026 · Block deal, ")
    assert page.is_disabled(f"{PANEL} button:has-text('Post call-out')"), "an empty note cannot be posted"
    assert "0 / 280" in t and "No call-outs on this stock in the last 30 days." in t
    box = page.locator(f"{PANEL} .tc-rem").bounding_box(), page.locator(f"{PANEL} #tc-note").bounding_box()
    assert box[0]["y"] >= box[1]["y"] + box[1]["height"], "the reminder sits under the box"
    assert page.problems == []


def test_posting_a_call_out_sends_only_the_four_allowed_fields_clears_the_form_and_shows_it_here_and_on_the_overview(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    ann = page.locator(f"{PANEL} #tc-ref optgroup[label='Filings'] option").first
    value = ann.get_attribute("value")
    tidy = "Demo: order inflow in the filing is higher than the last quarter."
    write(page, "  Demo:   order inflow in the filing   is higher than the last quarter.  ", topic="orders", ref=value)
    assert page.locator(f"{PANEL} .tc-f span").first.inner_text() == f"{len('  Demo:   order inflow in the filing   is higher than the last quarter.  ')} / 280"
    page.click(f"{PANEL} button:has-text('Post call-out')")
    page.wait_for_selector(f"{PANEL} .tc-item")
    sent = posts(be)
    assert len(sent) == 1
    b = sent[0]["body"]
    kind, ident = value.split(":")
    assert b == {"ticker": "DEMOFORGE", "topic": "orders", "note": tidy, "ref_kind": kind, "ref_id": int(ident)}
    item = text(page, f"{PANEL} .tc-item")
    assert "Orders" in item and tidy in item and "You ·" in item and "About:" in item
    assert page.input_value(f"{PANEL} #tc-note") == "" and page.input_value(f"{PANEL} #tc-topic") == "other" and page.input_value(f"{PANEL} #tc-ref") == ""
    assert toast(page) == "Call-out posted." and "1 open · last 30 days" in text(page)
    page.click('#work .wtabs button:has-text("Desk Overview")')
    page.click('#work .subtabs button[data-sub="callouts"]')
    page.wait_for_selector("#work .tc-item")
    assert tidy in text(page, "#work .tc-list") and "You ·" in text(page, "#work .tc-list")
    assert page.problems == []


def test_a_note_that_reads_like_advice_is_warned_about_before_saving_and_nothing_is_sent(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    for bad in ["Strong buy on this, target price 900.", "Time to accumulate before the results.", "Keep a stop-loss at 410."]:
        write(page, bad)
        assert page.is_visible(f"{PANEL} .tc-warn") and "reads like a call on what to do with a share" in page.inner_text(f"{PANEL} .tc-warn")
        assert page.is_disabled(f"{PANEL} button:has-text('Post call-out')")
    write(page, "Demo: the company bought back shares, as the filing says.")
    assert page.is_hidden(f"{PANEL} .tc-warn") and page.is_enabled(f"{PANEL} button:has-text('Post call-out')"), "a share buyback is a fact, not advice"
    write(page, "ab")
    assert page.is_disabled(f"{PANEL} button:has-text('Post call-out')")
    assert posts(be) == []
    page.fill(f"{PANEL} #tc-note", "x" * 400)
    assert page.input_value(f"{PANEL} #tc-note") == "x" * 280
    assert page.problems == []


def test_a_draft_is_kept_while_the_member_reads_a_poll_refresh_and_is_never_replaced_under_their_cursor(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    write(page, "Demo: half a thought about the order book", topic="concall")
    page.focus(f"{PANEL} #tc-note")
    seed(be, D, "DEMOFORGE", "Demo: a note that arrives meanwhile.", 1)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(500)
    assert page.input_value(f"{PANEL} #tc-note") == "Demo: half a thought about the order book" and page.input_value(f"{PANEL} #tc-topic") == "concall"
    page.locator("#rail-list li.row", has_text="DEMOPHARMA").locator(".row-main").click()
    page.wait_for_selector(f"{PANEL} .tc-form")
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(f"{PANEL} .tc-form")
    wait_until(page, "document.querySelector('#co-team #tc-note') && document.querySelector('#co-team #tc-note').value.length > 0")
    assert page.input_value(f"{PANEL} #tc-note") == "Demo: half a thought about the order book", "the draft comes back with the stock"
    assert page.problems == []


def test_another_members_call_out_shows_with_their_name_and_only_the_author_or_an_admin_can_change_it(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: the admin's note.", 30), (A, "DEMOFORGE", "Demo: the analyst's own note.", 20)))
    open_company(page, "DEMOFORGE")
    items = page.locator(f"{PANEL} .tc-item")
    assert items.count() == 2
    theirs, mine = items.nth(1), items.nth(0)
    assert "Demo Desk Admin" in theirs.inner_text() and theirs.locator("button").count() == 0, "no buttons on someone else's call-out"
    assert [b.inner_text() for b in mine.locator("button").all()] == ["Archive", "Delete"]
    page2, be2 = open_page(user=wb.ADMIN, setup=team((A, "DEMOFORGE", "Demo: the analyst's note, seen by an admin.", 20)))
    page2.click(".switch button:has-text('Desk Core')")
    page2.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page2.wait_for_selector("#co-team .tc-item")
    assert [b.inner_text() for b in page2.locator("#co-team .tc-item button").all()] == ["Archive", "Delete"], "an admin can archive or delete any call-out, not reword it"
    assert page2.locator("#co-team .tc-item textarea, #co-team .tc-item input").count() == 0
    assert page.problems == [] and page2.problems == []


def test_archive_then_restore_and_a_two_step_delete(open_page):
    page, be = open_page(setup=team((A, "DEMOFORGE", "Demo: to archive.", 30), (A, "DEMOFORGE", "Demo: to delete.", 20)))
    open_company(page, "DEMOFORGE")
    page.locator(f"{PANEL} .tc-item", has_text="to archive").locator("button:has-text('Archive')").click()
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 1")
    assert toast(page) == "Call-out archived." and [r["note"] for r in be.callouts if r["archived_at"]] == ["Demo: to archive."]
    patch = [r for r in be.log if r["method"] == "PATCH" and r["path"].endswith("/team_callouts")]
    assert len(patch) == 1 and list(patch[0]["body"]) == ["archived_at"] and patch[0]["body"]["archived_at"]
    page.click(f"{PANEL} button:has-text('Archived and older')")
    page.wait_for_selector(f"{PANEL} .tc-item.arch")
    assert "to archive" in page.inner_text(f"{PANEL} .tc-list") and page.locator(f"{PANEL} .tc-item").count() == 1
    page.locator(f"{PANEL} .tc-item", has_text="to archive").locator("button:has-text('Restore')").click()
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 0 || !document.querySelector('#co-team .tc-item.arch')")
    assert toast(page) == "Call-out restored." and all(r["archived_at"] is None for r in be.callouts)
    page.click(f"{PANEL} button:has-text('Back to recent call-outs')")
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 2")
    target = next(r["id"] for r in be.callouts if "to delete" in r["note"])
    page.locator(f"{PANEL} .tc-item", has_text="to delete").locator("button:has-text('Delete')").click()
    assert page.locator(f"{PANEL} .tc-item", has_text="to delete").locator("button.danger").inner_text() == "Confirm delete"
    assert not [r for r in be.log if r["method"] == "DELETE"], "the first click only asks"
    page.locator(f"{PANEL} .tc-item", has_text="to delete").locator("button:has-text('Confirm delete')").click()
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 1")
    assert toast(page) == "Call-out deleted." and [r["note"] for r in be.callouts] == ["Demo: to archive."]
    gone = [r for r in be.log if r["method"] == "DELETE"]
    assert len(gone) == 1 and gone[0]["query"] == {"id": f"eq.{target}"}
    assert page.problems == []


def test_an_admin_can_archive_a_call_out_that_is_not_theirs(open_page):
    page, be = open_page(user=wb.ADMIN, setup=team((A, "DEMOFORGE", "Demo: the analyst's note.", 20)))
    page.click(".switch button:has-text('Desk Core')")
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector("#co-team .tc-item")
    page.click("#co-team .tc-item button:has-text('Archive')")
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 0")
    assert be.callouts[0]["archived_at"] is not None and be.callouts[0]["user_id"] == A
    assert page.problems == []


# ----- refusals, in words -----------------------------------------------------------------------------------------------------------

def test_every_refusal_is_explained_in_plain_words_and_the_database_message_is_never_shown(open_page):
    page, be = open_page()
    open_company(page, "DEMOFORGE")
    post = lambda: page.click(f"{PANEL} button:has-text('Post call-out')")
    say = lambda: page.inner_text(f"{PANEL} .tc-say")
    # a note the page lets through but the database refuses: advice in a form the page does not know (the database is the judge)
    be.ADVICE = be.ADVICE + ("zorbit",)
    write(page, "Demo: zorbit is mentioned in the filing.")
    post()
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert "The note was refused. A call-out is a short fact or question of 3 to 280 characters, without a call on what to do with a share." == say()
    assert "constraint" not in page.inner_text(PANEL) and "violates" not in page.inner_text(PANEL)
    # a duplicate
    write(page, "Demo: the same note twice.")
    post()
    page.wait_for_selector(f"{PANEL} .tc-item")
    write(page, "Demo: the same note twice.")
    post()
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert say() == "You already have an open call-out with this note on this stock."
    # the same item twice
    value = page.locator(f"{PANEL} #tc-ref optgroup[label='Filings'] option").first.get_attribute("value")
    write(page, "Demo: about this filing.", ref=value)
    post()
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 2")
    write(page, "Demo: about this filing, again.", ref=value)
    post()
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert say() == "You already have an open call-out on this item. Archive it first, or leave the item out."
    # thirty open
    for i in range(28):
        seed(be, A, "DEMOFORGE", f"Demo: filler number {i}.", 5)
    write(page, "Demo: one too many.", ref="")
    post()
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert say() == "You have 30 open call-outs, the most allowed. Archive one first."
    assert page.input_value(f"{PANEL} #tc-note") == "Demo: one too many.", "a refused note is kept, not lost"
    assert page.is_enabled(f"{PANEL} button:has-text('Post call-out')")
    # a fault on the server's side
    be.fail["team_callouts"] = 500
    page.fill(f"{PANEL} #tc-note", "Demo: server trouble.")
    post()
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert say() == "Something went wrong (XX000). Try again."
    assert page.problems == []


def test_a_project_without_the_call_outs_table_says_so_and_nothing_else_is_affected(open_page):
    page, be = open_page(setup=lambda be: be.fail.__setitem__("team_callouts", 404))
    open_company(page, "DEMOFORGE")
    t = text(page)
    assert "Team call-outs could not be loaded. The rest of this page is not affected." in t and page.locator(f"{PANEL} .tc-form").count() == 0
    assert page.locator(f"{PANEL} button:has-text('Try again')").count() == 1
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector("#co-results")       # the company is read again on the click: wait for it instead of racing it
    assert page.locator("#co-overview").count() == 1 and page.locator("#co-results").count() == 1
    be.fail.clear()
    page.click(f"{PANEL} button:has-text('Try again')")
    page.wait_for_selector(f"{PANEL} .tc-form")
    assert page.problems == []


# ----- polling, offline, privacy ----------------------------------------------------------------------------------------------------

def test_a_quiet_poll_asks_one_small_question_and_a_late_call_out_shows_up_without_a_reload(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: already here.", 300)))
    open_company(page, "DEMOFORGE")
    n = len(be.log)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(500)
    asked = [r for r in be.log[n:] if r["method"] == "GET" and r["path"].endswith("/team_callouts")]
    assert len(asked) == 1, "one small question a poll"
    q = asked[0]["query"]
    assert q["updated_at"].startswith("gt.") and q["order"] == "updated_at.asc" and q["limit"] == "200"
    assert "created_at" not in q and "ticker" not in q
    seed(be, D, "DEMOFORGE", "Demo: a late arrival.", 1)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "document.querySelector('#co-team').innerText.includes('Demo: a late arrival.')")
    assert page.locator(f"{PANEL} .tc-item").count() == 2
    assert page.problems == []


def test_a_deleted_call_out_leaves_every_screen_after_the_next_full_reload_of_the_list(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: soon deleted by its author.", 30)))
    open_company(page, "DEMOFORGE")
    assert page.locator(f"{PANEL} .tc-item").count() == 1
    be.callouts.clear()
    page.clock.set_fixed_time(wb.NOW + __import__("datetime").timedelta(minutes=11))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 0")
    assert "No call-outs on this stock in the last 30 days." in text(page)
    assert page.problems == []


def test_offline_keeps_what_is_shown_and_a_post_that_cannot_be_sent_keeps_the_note(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: still here when offline.", 30)))
    open_company(page, "DEMOFORGE")
    write(page, "Demo: written while the line is down.")
    be.offline = True
    page.click(f"{PANEL} button:has-text('Post call-out')")
    wait_until(page, "document.querySelector('#co-team .tc-say.bad') !== null")
    assert page.inner_text(f"{PANEL} .tc-say") == "Can't reach the database. Check your connection and try again."
    assert page.input_value(f"{PANEL} #tc-note") == "Demo: written while the line is down."
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner:not([hidden])")
    assert "still here when offline" in page.inner_text(PANEL)
    be.offline = False
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_selector("#banner", state="hidden")
    page.click(f"{PANEL} button:has-text('Post call-out')")
    wait_until(page, "document.querySelectorAll('#co-team .tc-item').length === 2")
    assert page.problems == []


def test_call_outs_use_only_plain_requests_to_the_project_never_a_socket_or_another_host(open_page):
    sockets = []
    page, be = open_page(sign_in=False)
    page.on("websocket", lambda w: sockets.append(w.url))
    login(page)
    open_tab(page)
    page.locator("#rail-list li.row", has_text="DEMOFORGE").locator(".row-main").click()
    page.wait_for_selector(f"{PANEL} .tc-form")
    write(page, "Demo: a plain note.")
    page.click(f"{PANEL} button:has-text('Post call-out')")
    page.wait_for_selector(f"{PANEL} .tc-item")
    assert be.foreign == [] and sockets == []
    paths = {r["path"] for r in be.log if "callouts" in r["path"] or r["path"].endswith("/profiles")}
    assert paths <= {"/rest/v1/team_callouts", "/rest/v1/profiles"}
    assert not [r for r in be.log if "/realtime" in r["path"]]
    built = open(os.path.join(os.path.dirname(__file__), "..", "docs", "watchlist.html"), encoding="utf-8").read()
    connect = re.search(r"connect-src([^;\"]*)", built).group(1)
    assert "wss:" not in connect and "ws:" not in connect and "realtime" not in built.lower().split("<script")[-1], "no socket is allowed or opened"
    assert page.problems == []


def test_a_note_with_markup_in_it_is_shown_as_plain_text(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: <b>bold</b> <img src=x onerror=alert(1)> &amp; text.", 30)))
    open_company(page, "DEMOFORGE")
    assert page.locator(f"{PANEL} .tc-note b, {PANEL} .tc-note img").count() == 0
    assert page.inner_text(f"{PANEL} .tc-note") == "Demo: <b>bold</b> <img src=x onerror=alert(1)> &amp; text."
    assert page.problems == []


def test_a_link_that_is_not_https_is_shown_as_plain_text_not_a_link(open_page):
    page, be = open_page(setup=team((D, "DEMOFORGE", "Demo: about an item.", 30, {"ref_kind": "news", "ref_id": 1, "link_label": "Demo Wire · A headline", "link_url": "http://plain.example/x"})))
    open_company(page, "DEMOFORGE")
    assert page.locator(f"{PANEL} .tc-ref a").count() == 0 and "Demo Wire · A headline" in page.inner_text(f"{PANEL} .tc-ref")
    assert page.problems == []


# ----- layout, at 1440 and 390 ------------------------------------------------------------------------------------------------------

def busy_team():
    rows = []
    for i in range(7):
        rows.append((D if i % 2 else A, ["DEMOFORGE", "DEMOPHARMA", "DEMOBANK", "DEMOMETAL"][i % 4],
                     f"Demo: call-out number {i + 1}. " + "The filing mentions a figure that needs a second look against the last quarter. " * (1 + i % 3), 20 + i * 15,
                     {"topic": ["results", "orders", "concall", "governance", "clarify", "block", "news"][i]}))
    return team(*rows)


def test_laptop_layout_of_the_overview_tab_and_the_company_panel(open_page):
    def setup(be):
        busy_team()(be)
        be.seen[A] = wb._iso(100)
    page, be = open_page(viewport=(1440, 900), setup=setup)
    wait_until(page, "document.querySelector('.subtabs button[data-sub=\"callouts\"] .sub-n') !== null")
    shot(page, "callouts-overview-badge-1440")
    open_tab(page)
    page.wait_for_timeout(300)
    shot(page, "callouts-overview-1440")
    assert no_overflow(page)
    r = page.evaluate("""() => Array.from(document.querySelectorAll('#work .tc-item')).map(e => { const b = e.getBoundingClientRect(); return [b.left, b.right, e.scrollWidth - e.clientWidth]; })""")
    assert r and all(l >= 0 and rt <= 1440 and ov <= 0 for l, rt, ov in r)
    page.click("#work .subtabs button[data-sub=\"digest\"]")
    open_company(page, "DEMOFORGE")
    write(page, "Strong buy, target price 900.")
    page.locator(PANEL).scroll_into_view_if_needed()
    shot(page, "callouts-company-warning-1440")
    write(page, "Demo: a short factual note about the filing.", topic="clarify")
    shot(page, "callouts-company-1440")
    assert no_overflow(page)
    b = page.locator(PANEL).bounding_box()
    assert b["x"] >= 0 and b["x"] + b["width"] <= 1440
    assert page.problems == []


def test_phone_layout_of_the_overview_tab_and_the_company_panel(open_page):
    def setup(be):
        busy_team()(be)
        be.seen[A] = wb._iso(100)
    page, be = open_page(viewport=(390, 844), setup=setup)
    page.click('#msw button[data-m="digest"]')
    page.wait_for_selector("#work .subtabs")
    wait_until(page, "document.querySelector('.subtabs button[data-sub=\"callouts\"] .sub-n') !== null")
    shot(page, "callouts-overview-badge-390")
    open_tab(page)
    page.wait_for_timeout(300)
    shot(page, "callouts-overview-390")
    assert no_overflow(page)
    r = page.evaluate("""() => Array.from(document.querySelectorAll('#work .tc-item')).map(e => { const b = e.getBoundingClientRect(); return [b.left, b.right, e.scrollWidth - e.clientWidth]; })""")
    assert r and all(l >= 0 and rt <= 390 and ov <= 0 for l, rt, ov in r)
    tabs = page.evaluate("""() => { const n = document.querySelector('#work .subtabs'); return [n.scrollWidth, n.clientWidth]; }""")
    assert tabs[0] <= tabs[1] or page.evaluate("getComputedStyle(document.querySelector('#work .subtabs')).overflowX") in ("auto", "scroll")
    page.click('#msw button[data-m="rail"]')
    open_company(page, "DEMOFORGE")
    page.locator(PANEL).scroll_into_view_if_needed()
    write(page, "Strong buy, target price 900.")
    shot(page, "callouts-company-warning-390")
    write(page, "Demo: a short factual note about the filing.", topic="clarify")
    shot(page, "callouts-company-390")
    assert no_overflow(page)
    b = page.locator(PANEL).bounding_box()
    assert b["x"] >= 0 and b["x"] + b["width"] <= 390
    ctl = page.evaluate("""() => Array.from(document.querySelectorAll('#co-team select, #co-team textarea, #co-team button')).map(e => { const b = e.getBoundingClientRect(); return [b.left, b.right]; })""")
    assert all(l >= 0 and r <= 390 for l, r in ctl)
    page.locator(f"{PANEL} .tc-item").first.scroll_into_view_if_needed() if page.locator(f"{PANEL} .tc-item").count() else None
    assert page.problems == []
