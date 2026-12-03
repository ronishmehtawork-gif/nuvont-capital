"""Company profile numbers (sql/watchlist_profile.sql), tried on a real throwaway PostgreSQL.

The static tests read the SQL text and run everywhere. The live tests (skipped, not failed, on a machine without PostgreSQL) apply the schema,
the history file and then this one, and check that nothing about who may read or write has changed: members read, anon is refused, only the
workers write. Every company and figure is invented."""
from __future__ import annotations

import json
import re

import pytest

from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401  (fixtures: db, world)

PROF_PATH = SQL_PATH.with_name("watchlist_profile.sql")
PROF = PROF_PATH.read_text(encoding="utf-8")
PCODE = _code(PROF)

SHARE = {"q": {"p": ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"],
               "r": {"Promoters": [72.4, 72.4, 72.4, 72.3], "FIIs": [12.5, 12.4, 12.4, 12.4], "DIIs": [10.0, 10.1, 10.1, 10.2],
                     "Government": [0.05, 0.05, 0.05, 0.05], "Public": [5.0, 5.0, 5.0, 5.0], "No. of Shareholders": [2336016, 2300000, 2250000, 2203209]}},
         "y": {"p": ["Mar 2025", "Mar 2026"], "r": {"Promoters": [72.4, 72.4], "No. of Shareholders": [2500000, 2300000]}}}
BALANCE = {"p": ["Mar 2025", "Mar 2026", "Sep 2026"], "r": {"Equity Capital": [196, 196, 196], "Reserves": [90000.5, 95000.25, 98000],
                                                         "Borrowings": [245, 358, 300], "Total Liabilities": [120000, 130000, 135000]}}
BANK = {"p": ["Mar 2026", "Sep 2026"], "r": {"Equity Capital": [923, 923], "Reserves": [595208, 670669], "Deposits": [6043097, 6347305],
                                              "Borrowing": [777302, 741291], "Total Liabilities": [8321176, 8658539]}}
CASH = {"p": ["Mar 2025", "Mar 2026"], "r": {"Operating": [45484, 38097], "Investing": [-3387, 9240], "Financing": [-10737, -3427], "Net Cash Flow": [31361, 43910]}}


def lit(v) -> str:
    return "$j$" + json.dumps(v) + "$j$::jsonb"


# ---------------------------------------------------------------------------------------------------- static ----

def test_it_only_adds_the_agreed_numeric_columns_and_nothing_about_what_a_company_does():
    added = re.findall(r"alter table public\.(\w+) add column if not exists (\w+)", PCODE)
    assert sorted(added) == sorted([("stock_financials", c) for c in ("book_value", "dividend_yield_pct", "face_value", "shareholding", "balance", "cashflow", "profile_fetched_at")]
                                   + [("stocks", "profile_checked_at")])
    assert not re.search(r"\babout\b|description|overview|prose", PCODE), "Screener's written About text has no column"


def test_nothing_about_who_may_read_or_write_is_changed_and_the_page_s_quote_row_gains_no_column_but_the_stamp():
    assert not re.search(r"\b(create|drop|alter) policy\b|\bgrant\b|\brevoke\b|enable row level security|disable row level security", PCODE)
    assert [c for t, c in re.findall(r"alter table public\.(\w+) add column if not exists (\w+)", PCODE) if t == "stocks"] == ["profile_checked_at"]


def test_every_statement_can_be_run_again():
    for m in re.finditer(r"create (table|index|unique index)(?! if not exists)", PCODE):
        raise AssertionError("not idempotent: " + PCODE[m.start():m.start() + 60])
    assert PCODE.count("add column") == PCODE.count("add column if not exists")
    for name in ("fin_dividend_yield_range", "fin_face_value_positive", "fin_balance_shape", "fin_cashflow_shape", "fin_shareholding_shape"):
        assert f"conname = '{name}'" in PCODE, name


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def prof(db, world):  # noqa: F811
    db.ok(PROF)
    return world


@live
def test_it_applies_twice_and_the_old_results_survive(db, world):
    db.ok("insert into public.stock_financials (ticker, quarterly) values ('S10', "
          + lit({"p": ["Sep 2026"], "r": {"Sales": [100.5]}}) + ");", "service_role")
    db.ok(PROF)
    db.ok(PROF)
    assert db.ok("select quarterly -> 'r' -> 'Sales' ->> 0 from public.stock_financials where ticker = 'S10';") == "100.5"
    assert db.ok("select count(*) from information_schema.columns where table_schema = 'public' and table_name = 'stock_financials' "
                 "and column_name in ('book_value','dividend_yield_pct','face_value','shareholding','balance','cashflow','profile_fetched_at');") == "7"
    assert db.ok("select count(*) from pg_indexes where schemaname = 'public' and indexname = 'stocks_profile_idx';") == "1"


@live
def test_members_read_the_new_columns_anon_is_refused_and_only_the_workers_write(db, prof):
    db.ok("insert into public.stock_financials (ticker, book_value, dividend_yield_pct, face_value, shareholding, balance, cashflow, profile_fetched_at) values "
          f"('S11', 329, 2.53, 1.00, {lit(SHARE)}, {lit(BALANCE)}, {lit(CASH)}, now());", "service_role")
    assert db.ok("select book_value || '/' || dividend_yield_pct || '/' || face_value from public.stock_financials where ticker = 'S11';", "authenticated", prof["amy"]) == "329.00/2.53/1.00"
    assert db.ok("select shareholding -> 'q' -> 'r' -> 'Promoters' ->> 3 from public.stock_financials where ticker = 'S11';", "authenticated", prof["ben"]) == "72.3"
    assert db.ok("select balance -> 'r' -> 'Borrowings' ->> 2 from public.stock_financials where ticker = 'S11';", "authenticated", prof["amy"]) == "300"
    assert db.ok("select cashflow -> 'r' -> 'Operating' ->> 1 from public.stock_financials where ticker = 'S11';", "authenticated", prof["amy"]) == "38097"
    db.fails("select book_value from public.stock_financials;", "anon", why="permission denied")
    for stmt in ("update public.stock_financials set book_value = 1 where ticker = 'S11';",
                 "insert into public.stock_financials (ticker, book_value) values ('S12', 1);",
                 "delete from public.stock_financials where ticker = 'S11';",
                 "update public.stock_financials set shareholding = null where ticker = 'S11';"):
        db.fails(stmt, "authenticated", prof["amy"], why="permission denied")
        db.fails(stmt, "authenticated", prof["root"], why="permission denied")        # not even an admin
    assert db.ok("select book_value from public.stock_financials where ticker = 'S11';") == "329.00", "nothing changed"
    assert db.ok("select relrowsecurity from pg_class where oid = 'public.stock_financials'::regclass;") == "t"
    assert db.ok("select count(*) from pg_policies where tablename = 'stock_financials';") == "1", "the one read policy, as before"


@live
def test_the_stamp_on_stocks_is_the_workers_to_write(db, prof):
    db.ok("update public.stocks set profile_checked_at = now() where ticker = 'S11';", "service_role")
    assert db.ok("select profile_checked_at is not null from public.stocks where ticker = 'S11';", "authenticated", prof["amy"]) == "t"
    db.fails("update public.stocks set profile_checked_at = now() where ticker = 'S11';", "authenticated", prof["amy"], why="permission denied")
    db.fails("select profile_checked_at from public.stocks;", "anon", why="permission denied")


@live
def test_a_wrong_shape_or_an_impossible_figure_is_refused(db, prof):
    bad = [
        "dividend_yield_pct = 100.5", "dividend_yield_pct = -1", "face_value = 0", "face_value = -5",
        f"balance = {lit([1, 2])}", f"balance = {lit({'p': 'x', 'r': {}})}", f"balance = {lit({'p': list(range(17)), 'r': {}})}",
        f"cashflow = {lit({'p': [], 'r': []})}", f"shareholding = {lit([1])}", f"shareholding = {lit({'q': {'p': [1], 'r': []}})}",
        f"shareholding = {lit({'y': {'p': list(range(17)), 'r': {}}})}", f"shareholding = {lit({'q': 5})}",
    ]
    for set_clause in bad:
        db.fails(f"update public.stock_financials set {set_clause} where ticker = 'S11';", "service_role", why="check constraint")
    for ok in (f"shareholding = {lit({'q': SHARE['q']})}", f"shareholding = {lit({'y': SHARE['y']})}", f"shareholding = {lit({})}", "dividend_yield_pct = 0",
               "dividend_yield_pct = 100", "face_value = 10", f"balance = {lit(BANK)}", "shareholding = null", f"cashflow = {lit(CASH)}"):
        db.ok(f"update public.stock_financials set {ok} where ticker = 'S11';", "service_role")


@live
def test_a_profile_only_upsert_leaves_the_results_alone(db, prof):
    """The worker writes the profile columns without `quarterly` or `annual`: a merge, so the stored results are not wiped."""
    db.ok("insert into public.stock_financials (ticker, quarterly, annual) values ('S13', " + lit({"p": ["Sep 2026"], "r": {"Net Profit": [26000]}}) + ", "
          + lit({"p": ["Mar 2026"], "r": {"Net Profit": [80000]}}) + ");", "service_role")
    db.ok(f"insert into public.stock_financials (ticker, book_value, balance, profile_fetched_at) values ('S13', 12.5, {lit(BANK)}, now()) "
          "on conflict (ticker) do update set book_value = excluded.book_value, balance = excluded.balance, profile_fetched_at = excluded.profile_fetched_at;", "service_role")
    assert db.ok("select (quarterly -> 'r' -> 'Net Profit' ->> 0) || '/' || (annual -> 'r' -> 'Net Profit' ->> 0) from public.stock_financials where ticker = 'S13';") == "26000/80000"
    assert db.ok("select balance -> 'r' -> 'Deposits' ->> 1 from public.stock_financials where ticker = 'S13';") == "6347305"


@live
def test_a_row_is_small(db, prof):
    db.ok(f"insert into public.stock_financials (ticker, shareholding, balance, cashflow) values ('S14', {lit(SHARE)}, {lit(BALANCE)}, {lit(CASH)});", "service_role")
    n = int(db.ok("select pg_column_size(shareholding) + pg_column_size(balance) + pg_column_size(cashflow) from public.stock_financials where ticker = 'S14';"))
    assert n < 3_000, f"{n} bytes of profile figures in one row"
