"""The multi-asset universe (sql/watchlist_multi_asset.sql), tried on a real throwaway PostgreSQL.

The static tests read the SQL text and run everywhere. The live tests (skipped, not failed, on a machine without PostgreSQL) apply the
schema, the other watchlist files and then this one, and try to break it as each kind of user: a member, another member, anon and the
workers. Every person, company and note is invented."""
from __future__ import annotations

import re

import pytest

from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401  (fixtures: db, world)

MA_PATH = SQL_PATH.with_name("watchlist_multi_asset.sql")
MA = MA_PATH.read_text(encoding="utf-8")
MCODE = _code(MA)
CAL = SQL_PATH.with_name("watchlist_callouts.sql").read_text(encoding="utf-8")


def seed_names() -> dict[str, tuple[str, str, str]]:
    """{ticker: (name, asset_class, unit)} for the benchmark rows the file inserts."""
    out = {}
    for m in re.finditer(r"\('((?:IDX|CMD)-[A-Z0-9]+)',\s*'BENCH',\s*'X',\s*'([^']+)',\s*'(INDEX|COMMODITY)',\s*'([^']+)'\)", MA):
        out[m.group(1)] = (m.group(2), m.group(3), m.group(4))
    return out


# ---------------------------------------------------------------------------------------------------- static ----

def test_the_file_is_idempotent_by_construction():
    for m in re.finditer(r"create (table|index|unique index)(?! if not exists)", MCODE):
        raise AssertionError("not idempotent: " + MCODE[m.start():m.start() + 60])
    for stmt in re.findall(r"add constraint (\w+)", MCODE):
        assert f"drop constraint if exists {stmt};" in MCODE, stmt
    for stmt in re.findall(r"alter table public\.stocks add column (?!if not exists)", MCODE):
        raise AssertionError("column added without if not exists")
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", MCODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in MCODE, pol
    assert "on conflict (ticker) do update set name = excluded.name, unit_label = excluded.unit_label" in MCODE


def test_exactly_one_security_definer_function_and_every_function_pins_its_search_path():
    bodies = re.findall(r"create or replace function public\.(\w+)\(.*?\$\$;", MCODE)
    assert sorted(bodies) == ["add_bse_stock", "add_equity_stock", "merge_duplicate_stock"]
    for body in re.findall(r"create or replace function .*?\$\$;", MCODE):
        assert "set search_path = ''" in body
    definers = [b for b in re.findall(r"create or replace function public\.(\w+)\(.*?\$\$;", MCODE) if "security definer" in MCODE.split(f"function public.{b}(")[1].split("$$")[0]]
    assert definers == ["add_bse_stock"], "the add function that already existed stays the only SECURITY DEFINER one"
    assert "security invoker" in MCODE.split("create or replace function public.add_equity_stock")[1].split("$$")[0]
    assert "security definer" not in MCODE.split("create or replace function public.merge_duplicate_stock")[1].split("$$")[0]


def test_nothing_is_granted_to_anon_and_the_worker_only_functions_are_closed_to_members():
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", MCODE.replace("revoke", "")), "nothing is granted to anon"
    assert "revoke all on function public.merge_duplicate_stock(text, text) from public, anon, authenticated" in MCODE
    assert "grant execute on function public.merge_duplicate_stock(text, text) to service_role" in MCODE
    assert "revoke all on public.stock_add_log from anon, authenticated" in MCODE
    assert "alter table public.stock_add_log enable row level security" in MCODE
    assert "revoke all on function public.add_bse_stock(text, text) from public, anon" in MCODE
    assert "revoke all on function public.add_equity_stock(text, text) from public, anon" in MCODE


def test_the_seed_is_nineteen_indices_and_nine_commodities_with_safe_tickers():
    rows = seed_names()
    assert len(rows) == 28
    assert sum(1 for v in rows.values() if v[1] == "INDEX") == 19 and sum(1 for v in rows.values() if v[1] == "COMMODITY") == 9
    for t in rows:
        assert re.fullmatch(r"[A-Z0-9&.-]{1,30}", t), t
        assert t.startswith("IDX-" if rows[t][1] == "INDEX" else "CMD-")
    assert all(u == "pts" for _n, k, u in rows.values() if k == "INDEX")


def test_no_secret_or_key_in_the_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", MA)


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def ma(db, world):  # noqa: F811
    """The call-out file and this one applied, plus a few real-looking rows to merge and to count."""
    db.ok(CAL)
    db.ok(MA)
    db.ok("""
      insert into public.stocks (ticker, exchange, segment, name, screener_company_id, bse_code) values
        ('DEMOA', 'NSE', 'M', 'Demo Alpha Limited', 9001, null),
        ('DEMOS', 'NSE', 'S', 'Demo Sme Limited', 9002, '543210');
    """)
    return world


@live
def test_the_file_applies_twice_and_seeds_the_benchmarks_once(db, ma):
    db.ok(MA)
    db.ok(MA)
    assert db.ok("select asset_class || ':' || count(*) from public.stocks group by asset_class order by 1;").split() == ["COMMODITY:9", "EQUITY:" + str(db.count("public.stocks where asset_class = 'EQUITY'")), "INDEX:19"]
    got = {r.split("|")[0]: tuple(r.split("|")[1:]) for r in db.ok("select ticker, name, asset_class, unit_label from public.stocks where asset_class <> 'EQUITY';").splitlines()}
    assert got == seed_names()


@live
def test_the_nse_rows_that_were_already_there_get_their_board_and_new_ones_stay_empty_until_the_worker_sets_it(db, ma):
    assert db.ok("select board from public.stocks where ticker = 'S01';") == "MAIN"
    db.ok("insert into public.stocks (ticker, exchange, segment, name) values ('LATE1', 'NSE', 'S', 'Late Demo');")
    assert db.ok("select coalesce(board, 'none') from public.stocks where ticker = 'LATE1';") == "none"
    db.ok(MA)  # applying again fills only what is empty
    assert db.ok("select board from public.stocks where ticker = 'LATE1';") == "SME"
    db.ok("update public.stocks set board = 'MAIN' where ticker = 'LATE1';")
    db.ok(MA)
    assert db.ok("select board from public.stocks where ticker = 'LATE1';") == "MAIN", "a value already there is never overwritten"


@live
def test_a_benchmark_can_never_look_like_an_equity_and_an_equity_never_like_a_benchmark(db, ma):
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('IDX-FAKE', 'NSE', 'M', 'Fake');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, asset_class) values ('NIFTYX', 'BENCH', 'X', 'No prefix', 'INDEX');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, asset_class, unit_label) values ('IDX-NOUNIT', 'BENCH', 'X', 'Wrong unit', 'INDEX', 'USD/oz');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, asset_class) values ('CMD-NOUNIT', 'BENCH', 'X', 'No unit', 'COMMODITY');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, asset_class, unit_label, board) values ('IDX-BOARD', 'BENCH', 'X', 'Board', 'INDEX', 'pts', 'MAIN');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, unit_label) values ('DEMOU', 'NSE', 'M', 'Unit on equity', 'pts');", why="stocks_asset_shape")
    db.fails("insert into public.stocks (ticker, exchange, segment, name, asset_class) values ('DEMOB', 'NSE', 'M', 'Wrong class', 'GOLD');", why="stocks_asset_class_check")
    db.fails("update public.stocks set board = 'BOTH' where ticker = 'S01';", why="stocks_board_check")
    db.ok("insert into public.stocks (ticker, exchange, segment, name, asset_class, unit_label) values ('CMD-DEMO', 'BENCH', 'X', 'Demo commodity', 'COMMODITY', 'USD/oz');")
    db.ok("delete from public.stocks where ticker = 'CMD-DEMO';")


@live
def test_the_earlier_rules_still_hold(db, ma):
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('540000', 'NSE', 'M', 'Six digits on NSE');", why="stocks_bse_ticker")
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('DEMOZ', 'BSE', 'B', 'Letters on BSE');", why="stocks_bse_ticker")
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('540001', 'BSE', 'M', 'BSE as main board');", why="stocks_bse_segment")
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('DEMOY', 'LSE', 'M', 'Other exchange');", why="violates check constraint")


@live
def test_a_company_id_belongs_to_one_row_only_and_unknown_ids_may_repeat(db, ma):
    db.fails("update public.stocks set screener_company_id = 9001 where ticker = 'DEMOS';", why="stocks_screener_company_uq")
    db.ok("update public.stocks set screener_company_id = null where ticker in ('S10', 'S11');")
    assert db.ok("select count(*) from pg_indexes where indexname = 'stocks_bse_code_idx' and indexdef ilike '%where%';") == "1"


@live
def test_a_member_adds_a_bse_code_or_a_new_nse_symbol_and_the_name_is_optional(db, ma):
    amy = ma["amy"]
    assert db.ok("select public.add_equity_stock('544877');", "authenticated", amy) == "544877"
    row = db.ok("select exchange, segment, name, bse_code, coalesce(board, 'none'), asset_class from public.stocks where ticker = '544877';")
    assert row == "BSE|B|544877|544877|none|EQUITY"
    assert db.ok("select public.add_bse_stock('544878', 'Demo Micro Limited');", "authenticated", amy) == "544878", "the earlier two-argument call still works"
    assert db.ok("select name from public.stocks where ticker = '544878';") == "Demo Micro Limited"
    assert db.ok("select public.add_equity_stock('newco');", "authenticated", amy) == "NEWCO", "a lower-case symbol is read as capitals"
    assert db.ok("select exchange || segment || name from public.stocks where ticker = 'NEWCO';") == "NSEMNEWCO"
    assert db.ok("select public.add_equity_stock('M&MFIN-X', 'Demo Finance');", "authenticated", amy) == "M&MFIN-X"


@live
def test_a_code_or_symbol_that_is_already_there_is_answered_not_added_and_not_counted(db, ma):
    ben = ma["ben"]
    before = db.count("public.stocks")
    logged = db.count("public.stock_add_log where user_id = '%s'" % ben)
    assert db.ok("select public.add_equity_stock('DEMOA');", "authenticated", ben) == "DEMOA"
    assert db.ok("select public.add_equity_stock('543210');", "authenticated", ben) == "DEMOS", "a BSE code an NSE row already carries answers with that NSE row"
    assert db.ok("select public.add_equity_stock('544877');", "authenticated", ben) == "544877"
    assert db.count("public.stocks") == before
    assert db.count("public.stock_add_log where user_id = '%s'" % ben) == logged


@live
def test_bad_codes_and_names_are_refused_with_a_plain_message(db, ma):
    amy = ma["amy"]
    for bad, why in [("12345", "six digits"), ("1234567", "six digits"), ("444877", "starts with 5"), ("", "nse symbol"), ("AB CD", "nse symbol"),
                     ("A" * 21, "nse symbol"), ("IDX-NIFTY50", "nse symbol"), ("CMD-GOLD", "nse symbol"), ("DE'MO", "nse symbol")]:
        db.fails(f"select public.add_equity_stock($q${bad}$q$);", "authenticated", amy, why=why)
    db.fails("select public.add_equity_stock('NAMEX', 'A');", "authenticated", amy, why="2 to 120")
    db.fails("select public.add_equity_stock('NAMEY', %s);" % ("'" + "N" * 121 + "'"), "authenticated", amy, why="2 to 120")
    assert db.count("public.stocks where ticker in ('NAMEX', 'NAMEY')") == 0


@live
def test_anon_cannot_add_and_a_member_cannot_write_the_table_or_the_log_directly(db, ma):
    amy = ma["amy"]
    db.fails("select public.add_equity_stock('544890');", "anon", why="permission denied")
    db.fails("select public.add_bse_stock('544890', 'Demo');", "anon", why="permission denied")
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('DIRECT', 'NSE', 'M', 'Direct');", "authenticated", amy, why="permission denied")
    db.fails("select count(*) from public.stock_add_log;", "authenticated", amy, why="permission denied")
    db.fails("insert into public.stock_add_log (user_id, ticker) values ('%s', 'X');" % amy, "authenticated", amy, why="permission denied")
    db.fails("select count(*) from public.stock_add_log;", "anon", why="permission denied")
    assert db.count("public.stocks where asset_class <> 'EQUITY'", "authenticated", amy) == 28, "members read every benchmark row"


@live
def test_twenty_additions_a_member_a_day_and_the_counter_is_per_member(db, ma):
    ben, root = ma["ben"], ma["root"]
    db.ok("delete from public.stock_add_log;")
    for k in range(20):
        db.ok(f"select public.add_equity_stock('{545000 + k}');", "authenticated", ben)
    db.fails("select public.add_equity_stock('545500');", "authenticated", ben, why="20 companies in 24 hours")
    assert db.count("public.stocks where ticker = '545500'") == 0
    assert db.ok("select public.add_equity_stock('545500');", "authenticated", root) == "545500", "another member has a count of their own"
    db.ok("update public.stock_add_log set added_at = now() - interval '25 hours' where user_id = '%s' and ticker = '545000';" % ben)
    assert db.ok("select public.add_equity_stock('545501');", "authenticated", ben) == "545501", "a day later the oldest addition has dropped out of the count"
    db.fails("select public.add_equity_stock('545502');", "authenticated", ben, why="20 companies in 24 hours")


@live
def test_the_log_forgets_old_rows_and_there_is_no_five_hundred_row_cap(db, ma):
    amy = ma["amy"]
    db.ok("insert into public.stock_add_log (user_id, ticker, added_at) values ('%s', 'OLD', now() - interval '3 days');" % amy)
    db.ok("insert into public.stocks (ticker, exchange, segment, name, bse_code) select g::text, 'BSE', 'B', 'Filler ' || g, g::text from generate_series(560000, 560599) g;")
    assert db.count("public.stocks where exchange = 'BSE'") > 500
    db.ok("delete from public.stock_add_log where user_id = '%s';" % amy)
    db.ok("insert into public.stock_add_log (user_id, ticker, added_at) values ('%s', 'OLD', now() - interval '3 days');" % amy)
    assert db.ok("select public.add_equity_stock('546000');", "authenticated", amy) == "546000", "past 500 BSE rows a member can still add"
    assert db.count("public.stock_add_log where ticker = 'OLD'") == 0, "rows older than two days are removed by the function"


@live
def test_only_the_add_function_is_security_definer_and_nobody_but_the_workers_can_merge(db, ma):
    rows = db.ok("select proname || ':' || prosecdef::text from pg_proc where pronamespace = 'public'::regnamespace "
                 "and proname in ('add_bse_stock', 'add_equity_stock', 'merge_duplicate_stock') order by 1;").split()
    assert rows == ["add_bse_stock:true", "add_equity_stock:false", "merge_duplicate_stock:false"]
    amy = ma["amy"]
    db.fails("select public.merge_duplicate_stock('544877', 'DEMOA');", "authenticated", amy, why="permission denied")
    db.fails("select public.merge_duplicate_stock('544877', 'DEMOA');", "anon", why="permission denied")
    for who in ("anon", "authenticated"):
        assert db.ok(f"select has_function_privilege('{who}', 'public.merge_duplicate_stock(text,text)', 'execute');") == "f"
    assert db.ok("select has_function_privilege('anon', 'public.add_equity_stock(text,text)', 'execute');") == "f"
    assert db.ok("select has_function_privilege('authenticated', 'public.add_equity_stock(text,text)', 'execute');") == "t"


def _bse_pair(db, bse: str, nse: str, cid: int):
    db.ok(f"""
      insert into public.stocks (ticker, exchange, segment, name, bse_code, screener_company_id) values ('{bse}', 'BSE', 'B', 'Demo Dual {bse}', '{bse}', null);
      insert into public.stocks (ticker, exchange, segment, name, screener_company_id) values ('{nse}', 'NSE', 'M', 'Demo Dual {nse}', null);
    """)


@live
def test_a_duplicate_listing_is_merged_into_the_nse_row_with_nothing_lost(db, ma):
    amy, ben, root = ma["amy"], ma["ben"], ma["root"]
    _bse_pair(db, "570001", "DUALA", 0)
    db.ok(f"""
      insert into public.watchlist_items (user_id, ticker, group_name, notes) values
        ('{amy}', '570001', 'Banks', 'amy on the bse row'), ('{amy}', 'DUALA', 'Core', 'amy on the nse row'), ('{ben}', '570001', 'Core', 'ben only on bse'),
        ('{root}', '570001', 'core', '');
      insert into public.watchlist_items (user_id, ticker, list_scope) values ('{root}', 'DUALA', 'desk');
      insert into public.announcements (ticker, source, source_hash, title, published_at) values
        ('570001', 'screener', repeat('a', 64), 'Demo filing one', now()), ('570001', 'screener', repeat('b', 64), 'Demo filing two', now()),
        ('DUALA', 'nse', repeat('c', 64), 'Demo filing on nse', now());
      insert into public.news_items (ticker, source_hash, title, url, published_at) values ('570001', repeat('d', 64), 'Demo headline', 'https://news.example/x', now());
      insert into public.stock_history (ticker, closes, points) values ('570001', '{{"d":[20261201],"c":[101.5]}}', 1), ('DUALA', '{{"d":[20261201],"c":[101.5]}}', 1);
      insert into public.stock_briefs (ticker, brief_date, catalyst_tag, input_hash, model) values
        ('570001', '2026-12-01', 'No Update', repeat('1', 20), 'demo'), ('570001', '2026-12-02', 'No Update', repeat('2', 20), 'demo'),
        ('DUALA', '2026-12-02', 'No Update', repeat('3', 20), 'demo');
      insert into public.team_callouts (user_id, ticker, topic, note) values
        ('{amy}', '570001', 'results', 'Same note on both rows'), ('{amy}', 'DUALA', 'results', 'Same note on both rows'), ('{amy}', '570001', 'results', 'A note only on the bse row');
      update public.stocks set screener_company_id = 88001 where ticker = '570001';
    """)
    # The same company id on both rows is exactly the clash the unique index is there to refuse.
    db.fails("update public.stocks set screener_company_id = 88001 where ticker = 'DUALA';", why="stocks_screener_company_uq")

    assert db.ok("select public.merge_duplicate_stock('570001', 'DUALA');", "service_role") == "DUALA"

    assert db.count("public.stocks where ticker = '570001'") == 0, "the BSE-only row is gone"
    assert db.ok("select bse_code || ':' || screener_company_id from public.stocks where ticker = 'DUALA';") == "570001:88001", "the NSE row takes the code and the id"
    assert db.ok("select string_agg(title, ',' order by title) from public.announcements where ticker = 'DUALA';") == "Demo filing on nse,Demo filing one,Demo filing two"
    assert db.count("public.news_items where ticker = 'DUALA'") == 1
    assert db.count("public.stock_history where ticker = 'DUALA'") == 1
    assert db.ok("select string_agg(brief_date::text, ',' order by brief_date) from public.stock_briefs where ticker = 'DUALA';") == "2026-12-01,2026-12-02"
    assert db.ok("select string_agg(notes, ',' order by notes) from public.watchlist_items where user_id = '%s' and ticker = 'DUALA';" % amy) == "amy on the nse row", "a member who had both keeps the NSE entry"
    assert db.count(f"public.watchlist_items where user_id = '{ben}' and ticker = 'DUALA'") == 1, "a member who had only the BSE entry gets it on the NSE row"
    assert db.count(f"public.watchlist_items where user_id = '{root}' and list_scope = 'desk' and ticker = 'DUALA'") == 1
    assert db.count("public.watchlist_items where ticker = '570001'") == 0
    assert db.ok("select string_agg(note, ',' order by note) from public.team_callouts where ticker = 'DUALA';") == "A note only on the bse row,Same note on both rows"
    assert db.count("public.team_callouts where ticker = '570001'") == 0


@live
def test_the_merge_runs_again_without_harm_and_refuses_what_is_not_a_bse_into_nse_pair(db, ma):
    db.fails("select public.merge_duplicate_stock('570001', 'DUALA');", "service_role", why="no such stock")
    db.fails("select public.merge_duplicate_stock('DEMOA', 'DEMOS');", "service_role", why="only a bse-only listing")
    db.fails("select public.merge_duplicate_stock('IDX-NIFTY50', 'DEMOA');", "service_role", why="only a bse-only listing")
    _bse_pair(db, "570002", "DUALB", 0)
    db.fails("select public.merge_duplicate_stock('DUALB', '570002');", "service_role", why="only a bse-only listing")
    db.fails("select public.merge_duplicate_stock('570002', 'MISSING');", "service_role", why="no such stock to merge into")
    assert db.count("public.stocks where ticker in ('570002', 'DUALB')") == 2, "a refused merge changes nothing"


@live
def test_the_target_keeps_the_board_it_has_and_takes_the_sources_only_when_empty(db, ma):
    _bse_pair(db, "570003", "DUALC", 0)
    db.ok("update public.stocks set board = 'SME' where ticker = '570003';")
    db.ok("select public.merge_duplicate_stock('570003', 'DUALC');", "service_role")
    assert db.ok("select coalesce(board, 'none') from public.stocks where ticker = 'DUALC';") == "SME"
    _bse_pair(db, "570004", "DUALD", 0)
    db.ok("update public.stocks set board = 'MAIN' where ticker = 'DUALD'; update public.stocks set board = 'SME' where ticker = '570004';")
    db.ok("select public.merge_duplicate_stock('570004', 'DUALD');", "service_role")
    assert db.ok("select board from public.stocks where ticker = 'DUALD';") == "MAIN"


@live
def test_members_still_cannot_change_a_benchmark_or_the_stock_list(db, ma):
    amy = ma["amy"]
    db.fails("update public.stocks set name = 'Hacked' where ticker = 'IDX-NIFTY50';", "authenticated", amy, why="permission denied")
    db.fails("delete from public.stocks where ticker = 'IDX-NIFTY50';", "authenticated", amy, why="permission denied")
    db.ok("insert into public.watchlist_items (ticker, group_name) values ('IDX-NIFTY50', 'Markets');", "authenticated", amy)
    assert db.count("public.watchlist_items where ticker = 'IDX-NIFTY50'", "authenticated", amy) == 1, "a member can put a benchmark on their own list"
