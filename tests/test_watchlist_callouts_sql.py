"""Team call-outs (sql/watchlist_callouts.sql), tried on a real throwaway PostgreSQL.

The static tests read the SQL text and run everywhere. The live tests (skipped, not failed, on a machine without PostgreSQL) apply the
schema, the block-deal table and then this file, and try to break it as each kind of user: a member, another member, an admin, anon and
the workers. Every person, company and note is invented."""
from __future__ import annotations

import re
import uuid

import pytest

from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401  (fixtures: db, world)

CAL_PATH = SQL_PATH.with_name("watchlist_callouts.sql")
CAL = CAL_PATH.read_text(encoding="utf-8")
CCODE = _code(CAL)


def q(text: str) -> str:
    """A text as a PostgreSQL dollar-quoted literal, so no character in a note needs escaping."""
    return f"$q${text}$q$"


# ---------------------------------------------------------------------------------------------------- static ----

def test_the_table_is_locked_first_and_only_the_agreed_doors_are_opened():
    assert "alter table public.team_callouts enable row level security" in CCODE
    assert "revoke all on public.team_callouts from anon, authenticated" in CCODE
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", CCODE), "nothing is granted to anon"
    assert "grant insert (ticker, topic, note, ref_kind, ref_id) on public.team_callouts to authenticated" in CCODE, "user_id, link and archive columns are not insertable"
    assert "grant update (topic, note, archived_at) on public.team_callouts to authenticated" in CCODE
    assert "grant update (callouts_seen_at) on public.profiles to authenticated" in CCODE
    assert "is_admin" not in re.sub(r"public\.is_admin\(\)", "", CCODE.split("grant update (callouts_seen_at)")[1].split("-- check it worked")[0]), "no grant on is_admin"
    for name in ["callouts_read", "callouts_add", "callouts_edit", "callouts_del"]:
        assert f"drop policy if exists {name} on public.team_callouts; create policy {name} on public.team_callouts" in CCODE, name


def test_the_functions_pin_their_search_path_and_the_trigger_functions_are_not_callable():
    for fn in ["callout_has_advice(t text)", "team_callouts_rules()", "profiles_guard()"]:
        body = CCODE.split(f"create or replace function public.{fn}")[1].split("$$;")[0]
        assert "set search_path = ''" in body, fn
    assert "revoke all on function public.team_callouts_rules() from public, anon, authenticated" in CCODE
    assert "revoke all on function public.profiles_guard() from public, anon, authenticated" in CCODE
    assert "revoke all on function public.callout_has_advice(text) from public, anon" in CCODE
    assert "security definer" in CCODE.split("create or replace function public.team_callouts_rules()")[1].split("$$")[0]


def test_every_statement_can_be_run_again():
    for m in re.finditer(r"create (table|index|unique index)(?! if not exists)", CCODE):
        raise AssertionError("not idempotent: " + CCODE[m.start():m.start() + 60])
    assert "add column if not exists callouts_seen_at" in CCODE
    assert CCODE.count("drop trigger if exists") == CCODE.count("create trigger")


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def cal(db, world):  # noqa: F811
    """The call-out file applied, three people with lists, and one real row of each kind to link to."""
    db.ok(CAL)
    a, b, r = world["amy"], world["ben"], world["root"]
    db.ok(f"""
      insert into public.watchlist_items (user_id, ticker, list_scope) values ('{a}','S01','personal'), ('{b}','S02','personal'), ('{r}','S03','desk');
      insert into public.announcements (ticker, source, source_hash, title, pdf_url, published_at) values
        ('S01','nse', repeat('a',64), 'Board meeting outcome', 'https://nsearchives.nseindia.com/x/outcome.pdf', now()),
        ('S01','bse', repeat('b',64), 'Announcement without a file', null, now()),
        ('S02','nse', repeat('c',64), 'Announcement for the other stock', null, now()),
        ('S03','nse', repeat('9',64), 'Desk stock announcement', 'https://www.bseindia.com/y.pdf', now());
      insert into public.news_items (ticker, source_hash, outlet, title, url, published_at) values
        ('S01', repeat('d',64), 'Demo Wire', 'Capacity added at the second plant', 'https://news.example/a', now()),
        ('S01', repeat('e',64), 'Demo Wire', 'Plain web address only', 'http://news.example/b', now());
      insert into public.block_deals (ticker, deal_on, client, side, quantity, price, value_cr, source_hash)
        values ('S01', '2026-11-30', 'Demo Fund', 'BUY', 1250000, 1265.50, round(1250000 * 1265.50 / 10000000, 4), repeat('f',64));
    """)
    return {"ann": int(db.ok("select id from public.announcements where source_hash = repeat('a',64);")),
            "ann_nofile": int(db.ok("select id from public.announcements where source_hash = repeat('b',64);")),
            "ann_other": int(db.ok("select id from public.announcements where source_hash = repeat('c',64);")),
            "ann_desk": int(db.ok("select id from public.announcements where source_hash = repeat('9',64);")),
            "news": int(db.ok("select id from public.news_items where source_hash = repeat('d',64);")),
            "news_http": int(db.ok("select id from public.news_items where source_hash = repeat('e',64);")),
            "blk": int(db.ok("select id from public.block_deals where source_hash = repeat('f',64);"))}


def add(db, uid, ticker, note, topic="results", ref=None, why=None):
    cols, vals = "ticker, topic, note", f"'{ticker}', '{topic}', {q(note)}"
    if ref:
        cols += ", ref_kind, ref_id"
        vals += f", '{ref[0]}', {ref[1]}"
    script = f"insert into public.team_callouts ({cols}) values ({vals}) returning id;"
    if why is None:
        return int(db.ok(script, "authenticated", uid).splitlines()[0])
    return db.fails(script, "authenticated", uid, why=why)


def clear(db):
    db.ok("delete from public.team_callouts;")


@live
def test_the_file_applies_twice(db, world, cal):
    db.ok(CAL)


@live
def test_members_read_every_call_out_and_anon_reads_and_writes_nothing(db, world, cal):
    clear(db)
    add(db, world["amy"], "S01", "Order inflow noted in the board outcome")
    assert db.count("public.team_callouts", "authenticated", world["ben"]) == 1, "another member sees it"
    assert db.ok("select p.display_name from public.team_callouts c join public.profiles p on p.id = c.user_id;", "authenticated", world["ben"]) == "amy", "author names join in one query"
    db.fails("select 1 from public.team_callouts;", "anon", why="permission denied")
    db.fails(f"insert into public.team_callouts (ticker, topic, note) values ('S01', 'results', 'Anon note');", "anon", why="permission denied")
    db.fails("select public.callout_has_advice('x');", "anon", why="permission denied")
    assert db.ok("select public.callout_has_advice('Strong buy now');", "authenticated", world["amy"]) == "t"


@live
def test_a_member_writes_only_as_themselves_and_only_on_a_stock_on_their_list_or_desk_core(db, world, cal):
    clear(db)
    add(db, world["amy"], "S01", "On her own list")
    add(db, world["amy"], "S03", "On the shared Desk Core list")
    add(db, world["amy"], "S02", "On ben's list only", why="row-level security")
    add(db, world["amy"], "S04", "On nobody's list", why="row-level security")
    add(db, world["ben"], "S01", "On amy's list only", why="row-level security")
    add(db, world["ben"], "S03", "Desk Core is for everyone")
    assert db.ok("select string_agg(p.display_name || ':' || c.ticker, ',' order by c.id) from public.team_callouts c join public.profiles p on p.id = c.user_id;") == "amy:S01,amy:S03,ben:S03"
    db.fails(f"insert into public.team_callouts (user_id, ticker, topic, note) values ('{world['ben']}', 'S01', 'results', 'Written in ben''s name');", "authenticated", world["amy"], why="permission denied")
    # nothing else can be supplied: not the link, not the archive time, not the times
    for col, val in [("link_url", "'https://evil.example/x'"), ("link_label", "'Look here'"), ("archived_at", "now()"), ("created_at", "'2020-01-01'"), ("id", "5")]:
        err = db.fails(f"insert into public.team_callouts (ticker, topic, note, {col}) values ('S01', 'results', 'Extra column {col}', {val});", "authenticated", world["amy"]).lower()
        assert "permission denied" in err or "identity column" in err, (col, err)


@live
def test_the_topic_is_one_of_a_fixed_neutral_list(db, world, cal):
    clear(db)
    for t in ["results", "orders", "concall", "governance", "action", "rating", "clarify", "block", "news", "other"]:
        add(db, world["amy"], "S01", "Topic " + t, topic=t)
    for t in ["urgent", "buy", "high", "Results", "", "routine"]:
        add(db, world["amy"], "S01", "Topic " + t, topic=t, why="check")
    assert db.count("public.team_callouts") == 10


@live
def test_a_note_is_three_to_280_characters_and_is_tidied(db, world, cal):
    clear(db)
    add(db, world["amy"], "S01", "ab", why="check")
    add(db, world["amy"], "S01", "  a   ", why="check")
    add(db, world["amy"], "S01", "   \n\t  ", why="check")
    add(db, world["amy"], "S01", "abc")
    add(db, world["amy"], "S01", "x" * 280)
    add(db, world["amy"], "S01", "y" * 281, why="check")
    add(db, world["amy"], "S01", "Spaced   out\n\nnote\twith  gaps  ")
    assert db.ok("select note from public.team_callouts where note like 'Spaced%';") == "Spaced out note with gaps"
    assert db.ok("select min(char_length(note)) || '-' || max(char_length(note)) from public.team_callouts;") == "3-280"


@live
def test_a_member_edits_and_deletes_only_their_own_rows(db, world, cal):
    clear(db)
    mine = add(db, world["amy"], "S03", "Amy's first words")
    add(db, world["ben"], "S03", "Ben's words")
    db.ok(f"update public.team_callouts set note = 'Amy''s changed words', topic = 'orders' where id = {mine};", "authenticated", world["amy"])
    assert db.ok(f"select topic || '|' || note from public.team_callouts where id = {mine};") == "orders|Amy's changed words"
    # another member's update and delete reach no row at all
    assert db.ok(f"update public.team_callouts set note = 'Rewritten by ben' where id = {mine} returning id;", "authenticated", world["ben"]) == ""
    assert db.ok(f"delete from public.team_callouts where id = {mine} returning id;", "authenticated", world["ben"]) == ""
    assert db.ok(f"select note from public.team_callouts where id = {mine};") == "Amy's changed words"
    # nothing but topic, note and the archived state can be named in an update
    for col, val in [("ticker", "'S04'"), ("user_id", f"'{world['ben']}'"), ("ref_kind", "'news'"), ("link_url", "'https://evil.example'"), ("created_at", "now()")]:
        db.fails(f"update public.team_callouts set {col} = {val} where id = {mine};", "authenticated", world["amy"], why="permission denied")
    assert db.ok(f"delete from public.team_callouts where id = {mine} returning id;", "authenticated", world["amy"]) == str(mine)


@live
def test_an_admin_can_archive_or_delete_anyones_call_out_but_not_reword_it(db, world, cal):
    clear(db)
    a = add(db, world["amy"], "S01", "Words the admin must leave alone")
    root = world["root"]
    db.fails(f"update public.team_callouts set note = 'Changed by the admin' where id = {a};", "authenticated", root, why="reword")
    db.fails(f"update public.team_callouts set topic = 'other' where id = {a};", "authenticated", root, why="reword")
    # the archive time is the server's, whatever the caller writes
    db.ok(f"update public.team_callouts set archived_at = '2001-02-03' where id = {a};", "authenticated", root)
    assert db.ok(f"select archived_at > now() - interval '1 minute' from public.team_callouts where id = {a};") == "t"
    assert db.ok(f"select note from public.team_callouts where id = {a};") == "Words the admin must leave alone"
    db.ok(f"update public.team_callouts set archived_at = null where id = {a};", "authenticated", root)
    assert db.ok(f"delete from public.team_callouts where id = {a} returning id;", "authenticated", root) == str(a)
    assert db.ok("select public.is_admin();", "authenticated", world["amy"]) == "f"


@live
def test_the_link_is_copied_from_the_real_row_and_nowhere_else(db, world, cal):
    clear(db)
    n1 = add(db, world["amy"], "S01", "About the outcome", topic="results", ref=("announcement", cal["ann"]))
    n2 = add(db, world["amy"], "S01", "About a notice with no file", ref=("announcement", cal["ann_nofile"]))
    n3 = add(db, world["amy"], "S01", "About a news item", topic="news", ref=("news", cal["news"]))
    n4 = add(db, world["amy"], "S01", "About a news item on a plain address", topic="news", ref=("news", cal["news_http"]))
    n5 = add(db, world["amy"], "S01", "About a block deal", topic="block", ref=("block_deal", cal["blk"]))
    n6 = add(db, world["amy"], "S01", "No item at all")
    row = lambda i: db.ok(f"select coalesce(link_label, '-') || '|' || coalesce(link_url, '-') from public.team_callouts where id = {i};")  # noqa: E731
    assert row(n1) == "Board meeting outcome|https://nsearchives.nseindia.com/x/outcome.pdf"
    assert row(n2) == "Announcement without a file|-"
    assert row(n3) == "Demo Wire · Capacity added at the second plant|https://news.example/a"
    assert row(n4) == "Demo Wire · Plain web address only|-", "only an https address is ever kept"
    assert row(n5) == "Block deal 30 Nov 2026 · BUY side|-"
    assert row(n6) == "-|-"
    assert db.ok(f"select ref_kind || ':' || ref_id from public.team_callouts where id = {n5};") == f"block_deal:{cal['blk']}"


@live
def test_the_linked_row_must_exist_and_belong_to_the_same_stock(db, world, cal):
    clear(db)
    add(db, world["amy"], "S01", "A row of another stock", ref=("announcement", cal["ann_other"]), why="not found for this stock")
    add(db, world["amy"], "S01", "A row that does not exist", ref=("news", 999999), why="not found for this stock")
    add(db, world["amy"], "S01", "Right id, wrong kind", ref=("block_deal", cal["ann_nofile"]), why="not found for this stock")
    for cols, vals in [("ref_kind", "'announcement'"), ("ref_id", "1"), ("ref_kind, ref_id", f"'pdf', {cal['ann']}")]:
        err = db.fails(f"insert into public.team_callouts (ticker, topic, note, {cols}) values ('S01', 'results', 'Half a reference {cols}', {vals});", "authenticated", world["amy"]).lower()
        assert "check" in err or "not found for this stock" in err, err
    assert db.count("public.team_callouts") == 0
    # a stored row keeps its link after the source row is gone (announcements are pruned after a year)
    n = add(db, world["amy"], "S01", "Source will be pruned", ref=("announcement", cal["ann_nofile"]))
    db.ok(f"delete from public.announcements where id = {cal['ann_nofile']};")
    assert db.ok(f"select link_label from public.team_callouts where id = {n};") == "Announcement without a file"


ADVICE = [
    "Strong buy at these levels", "Should buy on dips", "Buy now before results", "Sell now", "Time to sell", "Time to buy this one", "I recommend adding more",
    "We advise investors to wait", "Target price 1,500", "Price target of Rs 1,800", "Target of ₹1,500", "TP 1500", "TP: Rs. 1650", "Stop loss 1,150", "stop-loss at 1100",
    "SL: 1,180", "Book profits here", "Exit now", "Go long", "Go short on this", "Guaranteed returns of 40%", "A multibagger in the making", "Buy rating from a broker",
    "Buy on dips", "Sell on rise", "Buying now looks right", "Worth buying", "Advised to sell", "Accumulation zone is 1,100", "Best buy of the year", "Good buy here",
    "Recommended to buy", "Recommendation: sell", "Buy below 1,200", "Sell around Rs 1,500", "Risk-free profits", "Sure shot gains", "Add on dips", "Top buy today",
]
FACTS = [
    "Board approved a buyback of ₹250 crore", "Buyback opens on 5 Dec", "Buy-back record date is 3 Dec", "Block deal: BUY side 12,50,000 shares", "BUY side and SELL side are totalled separately",
    "Time to buy back shares is 15 days", "Management target of 20% margin next year", "Order book of ₹1,200 crore as of Sep 2026", "Sales 14.2% higher year on year in the quarter",
    "Promoter sold 2% through a block deal", "Promoters will sell up to 5% in the offer for sale", "Acquirer to buy 26% at ₹1,200 a share in the open offer", "Strong sell-off on results day",
    "Strong holding by mutual funds", "Credit rating reaffirmed by the agency", "Results filing dated 1 Dec 2026", "Capacity expansion of 20% by next year", "The stop in production lasted 3 days",
    "Hold the AGM on 20 Dec", "Target date for commissioning is Q4", "The loss narrowed to ₹4 crore", "TP Ancillary announced a new plant", "Promoter must sell shares to meet the 25% public holding rule",
]


@live
def test_the_advice_guard_refuses_unmistakable_phrases_and_allows_facts(db, world, cal):
    rows = ",".join(f"({q(t)})" for t in ADVICE + FACTS)
    got = db.ok(f"select t, public.callout_has_advice(t) from (values {rows}) v(t);").splitlines()
    verdict = dict(l.rsplit("|", 1) for l in got)
    missed = [t for t in ADVICE if verdict[t] != "t"]
    wrong = [t for t in FACTS if verdict[t] != "f"]
    assert not missed, f"advice that got through: {missed}"
    assert not wrong, f"facts that were refused: {wrong}"


@live
def test_the_guard_is_a_check_on_the_table_not_only_a_function(db, world, cal):
    clear(db)
    for t in ["Strong buy at these levels", "Target price 1,500", "Sell now"]:
        err = add(db, world["amy"], "S01", t, why="check")
        assert "team_callouts_note_check" in err
    add(db, world["amy"], "S01", "Board approved a buyback of ₹250 crore")
    add(db, world["amy"], "S01", "Block deal: BUY side 12,50,000 shares", topic="block")
    mine = int(db.ok("select id from public.team_callouts limit 1;"))
    db.fails(f"update public.team_callouts set note = 'Strong buy now' where id = {mine};", "authenticated", world["amy"], why="team_callouts_note_check")


@live
def test_a_member_holds_at_most_30_open_call_outs(db, world, cal):
    clear(db)
    ids = [add(db, world["amy"], "S01", f"Open call-out number {k}") for k in range(30)]
    add(db, world["amy"], "S01", "The 31st", why="at most 30 open")
    add(db, world["ben"], "S02", "Ben has his own allowance")
    db.ok(f"update public.team_callouts set archived_at = now() where id = {ids[0]};", "authenticated", world["amy"])
    assert db.ok(f"select count(*) from public.team_callouts where user_id = '{world['amy']}' and archived_at is null;") == "29"
    again = add(db, world["amy"], "S01", "The 31st, now there is room")
    db.fails(f"update public.team_callouts set archived_at = null where id = {ids[0]};", "authenticated", world["amy"], why="at most 30 open")
    # an admin archiving someone else's call-out makes room for them too
    db.ok(f"update public.team_callouts set archived_at = now() where id = {again};", "authenticated", world["root"])
    db.ok(f"update public.team_callouts set archived_at = null where id = {ids[0]};", "authenticated", world["amy"])
    # editing an open one never counts against the limit
    db.ok(f"update public.team_callouts set note = 'Reworded while at the limit' where id = {ids[1]};", "authenticated", world["amy"])
    assert db.count("public.team_callouts where archived_at is not null") == 1


@live
def test_there_is_no_open_duplicate_per_member_stock_and_item_or_per_note(db, world, cal):
    clear(db)
    a1 = add(db, world["amy"], "S03", "First note on the item", ref=("announcement", cal["ann_desk"]))
    err = add(db, world["amy"], "S03", "Another note on the same item", ref=("announcement", cal["ann_desk"]), why="duplicate key")
    assert "team_callouts_dup_ref_uq" in err
    add(db, world["ben"], "S03", "Ben on the same item", ref=("announcement", cal["ann_desk"]))
    add(db, world["amy"], "S03", "A plain note")
    err = add(db, world["amy"], "S03", "  a PLAIN   note ", why="duplicate key")
    assert "team_callouts_dup_note_uq" in err
    add(db, world["ben"], "S03", "A plain note")
    add(db, world["amy"], "S01", "A plain note")
    # once the first one is archived the same item or note can be called out again
    db.ok(f"update public.team_callouts set archived_at = now() where id = {a1};", "authenticated", world["amy"])
    add(db, world["amy"], "S03", "Second go at the item", ref=("announcement", cal["ann_desk"]))
    assert db.count("public.team_callouts") == 6


@live
def test_the_last_seen_time_moves_forward_on_your_own_row_only(db, world, cal):
    amy, ben = world["amy"], world["ben"]
    db.ok(f"update public.profiles set callouts_seen_at = null where id in ('{amy}', '{ben}');")
    db.ok(f"update public.profiles set callouts_seen_at = '2026-12-01 10:00+00' where id = '{amy}';", "authenticated", amy)
    assert db.ok(f"select callouts_seen_at from public.profiles where id = '{amy}';") == "2026-12-01 10:00:00+00"
    db.ok(f"update public.profiles set callouts_seen_at = '2026-11-01 10:00+00' where id = '{amy}';", "authenticated", amy)
    assert db.ok(f"select callouts_seen_at from public.profiles where id = '{amy}';") == "2026-12-01 10:00:00+00", "never backwards, so a slower device cannot undo a newer visit"
    db.ok(f"update public.profiles set callouts_seen_at = null where id = '{amy}';", "authenticated", amy)
    assert db.ok(f"select callouts_seen_at from public.profiles where id = '{amy}';") == "2026-12-01 10:00:00+00"
    db.ok(f"update public.profiles set callouts_seen_at = '2999-01-01' where id = '{amy}';", "authenticated", amy)
    assert db.ok(f"select callouts_seen_at <= now() and callouts_seen_at > now() - interval '1 minute' from public.profiles where id = '{amy}';") == "t", "never in the future"
    assert db.ok(f"update public.profiles set callouts_seen_at = now() where id = '{ben}' returning id;", "authenticated", amy) == "", "another member's row is out of reach"
    assert db.ok(f"select callouts_seen_at is null from public.profiles where id = '{ben}';") == "t"


@live
def test_a_member_still_cannot_touch_anything_else_on_a_profile(db, world, cal):
    amy = world["amy"]
    for col, val in [("is_admin", "true"), ("id", f"'{uuid.uuid4()}'"), ("created_at", "now()")]:
        db.fails(f"update public.profiles set {col} = {val} where id = '{amy}';", "authenticated", amy, why="permission denied")
    db.ok(f"update public.profiles set display_name = 'Amy A', callouts_seen_at = now() where id = '{amy}';", "authenticated", amy)
    assert db.ok(f"select display_name || '|' || is_admin from public.profiles where id = '{amy}';") == "Amy A|false"
    assert db.ok(f"update public.profiles set callouts_seen_at = now() where id = '{amy}' returning id;", "anon" if False else "authenticated", amy) == str(amy)
    db.fails(f"update public.profiles set callouts_seen_at = now() where id = '{amy}';", "anon", why="permission denied")
    # the dashboard (not a member) can still make an admin
    db.ok(f"update public.profiles set is_admin = true where id = '{amy}';")
    db.ok(f"update public.profiles set is_admin = false where id = '{amy}';")
    # and the guard refuses it a second time if a grant were ever widened by mistake
    db.ok("grant update (is_admin) on public.profiles to authenticated;")
    try:
        db.fails(f"update public.profiles set is_admin = true where id = '{amy}';", "authenticated", amy, why="can change only their own name")
    finally:
        db.ok("revoke update (is_admin) on public.profiles from authenticated;")


@live
def test_removing_a_stock_or_a_member_removes_their_call_outs_and_the_workers_can_prune(db, world, cal):
    clear(db)
    add(db, world["amy"], "S01", "Will go with the stock")
    add(db, world["amy"], "S03", "Old one for pruning")
    add(db, world["ben"], "S03", "Recent one for keeping")
    db.ok("update public.team_callouts set created_at = now() - interval '200 days' where note = 'Old one for pruning';")
    assert db.ok("delete from public.team_callouts where created_at < now() - interval '180 days' returning note;", "service_role") == "Old one for pruning"
    db.ok("insert into public.stocks (ticker, exchange, name) values ('GONE1','NSE','Gone Ltd'); insert into public.watchlist_items (user_id, ticker) values (" + f"'{world['amy']}', 'GONE1');")
    add(db, world["amy"], "GONE1", "Stock will be removed")
    db.ok("delete from public.stocks where ticker = 'GONE1';")
    assert db.count("public.team_callouts where note = 'Stock will be removed'") == 0
    other = str(uuid.uuid4())
    db.ok(f"insert into auth.users (id, email) values ('{other}', 'leaver@desk.example');")
    db.ok(f"insert into public.watchlist_items (user_id, ticker) values ('{other}', 'S10');")
    add(db, other, "S10", "Leaver's call-out")
    db.ok(f"delete from auth.users where id = '{other}';")
    assert db.count("public.team_callouts where note = 'Leaver''s call-out'") == 0, "a profile that goes takes its call-outs with it"
    assert db.count("public.team_callouts") == 2


@live
def test_a_row_costs_about_half_a_kilobyte(db, world, cal):
    db.ok("""
      drop table if exists public.callout_size_probe;
      create table public.callout_size_probe (like public.team_callouts including defaults including indexes including constraints);
      insert into public.callout_size_probe (id, user_id, ticker, topic, note, ref_kind, ref_id, link_label, link_url)
        select g, (array['11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222','33333333-3333-4333-8333-333333333333'])[1 + g % 3]::uuid,
               'S' || lpad((1 + g % 60)::text, 2, '0'), 'results', 'Order inflow of ₹' || g || ' crore noted in the filing dated 1 Dec 2026, see the outcome note ' || g,
               'announcement', g, 'Outcome of board meeting held on 30 Nov 2026 for item ' || g, 'https://nsearchives.nseindia.com/corporate/ann_' || g || '.pdf'
        from generate_series(1, 5000) g;
    """)
    per_row = float(db.ok("select pg_total_relation_size('public.callout_size_probe')::numeric / count(*) from public.callout_size_probe;"))
    db.ok("drop table public.callout_size_probe;")
    print("CALLOUT_BYTES_PER_ROW", round(per_row))
    assert 300 < per_row < 1000, per_row


EXTRA = [
    "BUY NOW", "SELL   ON   DIPS", "buying today", "Buy below ₹1,250", "buy below rs.1250", "buy around INR 900", "sell near 1,500", "should   BUY", "ought to sell",
    "Time to short", "worth accumulating", "advised to buy", "recommended to sell", "suggest to buy", "STRONG BUY", "top sell", "good hold", "fresh buy", "Best-sell", "buy rating", "hold call",
    "accumulate recommendation", "I RECOMMEND", "we advise", "I suggest", "Recommendation: HOLD", "recommended buy", "Price Target", "TARGET PRICE", "target of ₹2,000", "target: rs 500", "tp 1,500",
    "TP=900", "TP of 1200", "stoploss", "Stop-Loss", "SL at 1100", "sl: 90", "SL = 45", "Accumulation Zone", "Book profit", "Exit Now", "go LONG", "enter short", "add on dips", "add on declines",
    "Guaranteed returns", "assured profits", "sure-shot gains", "risk free returns", "MultiBagger", "multi-bagger", "multi bagger",
    "buyback", "BUYBACK of 5%", "buy-back", "Buy back opens", "buy side", "BUY side 5 lakh shares", "sell side", "Time to buy back", "should buy back shares is not a question",
    "Strong sell-off in the sector", "Top-line grew 12%", "Best-in-class margins", "Good holding by FIIs", "Great buy-in from the promoter", "Safe harbour provisions", "Sure enough, filed on time",
    "Fresh capital raise", "The target date is Q4", "Targeted capacity of 20%", "TP Ancillary Ltd filed", "SL Industries order", "Stop in production", "go to the AGM", "Go Daddy",
    "Promoters to sell 3% via OFS", "Acquirer will buy 26% in open offer at ₹1,200", "Sold 12 lakh shares", "Bought through block deal", "Hold the AGM on 20 Dec", "recommend a dividend of ₹5",
    "Board recommended a final dividend", "recommendation of the audit committee", "Auditor's recommendation noted", "The company will sell its stake in a subsidiary", "Sell-down by promoter group",
    "buy ₹ 500", "buy 500", "BUYNOW", "nowbuy now", "résumé buy now", "buy now₹", "Buy now", "buy\tnow", "Buy\nnow",
]


@live
def test_the_page_copy_of_the_guard_agrees_with_the_database_on_every_phrase(db, world, cal):
    import json as _json
    import shutil
    import subprocess
    from pathlib import Path
    node_bin = shutil.which("node") or "/opt/node22/bin/node"
    if not Path(node_bin).exists():
        pytest.skip("node is not installed")
    corpus = ADVICE + FACTS + EXTRA
    arr = ",".join(q(t) for t in corpus)
    bits = db.ok(f"select string_agg(case when public.callout_has_advice(t) then '1' else '0' end, '' order by n) from unnest(array[{arr}]::text[]) with ordinality as u(t, n);")
    assert len(bits) == len(corpus)
    facts = Path(__file__).resolve().parent.parent / "radar" / "watchlist_facts.js"
    out = subprocess.run([node_bin, "-e", f"const W=require({_json.dumps(str(facts))}); process.stdout.write(JSON.stringify({_json.dumps(corpus)}.map(t=>W.CO.adviceFound(t))));"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    page = _json.loads(out.stdout)
    differ = [t for t, p, b in zip(corpus, page, bits) if (b == "1") != p]
    assert not differ, f"the page and the database disagree on: {differ}"
    assert sum(page) > 60, "the corpus does cover refusals"
