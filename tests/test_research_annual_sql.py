"""The annual-report table (sql/research_annual.sql), checked as text and then tried on a real throwaway PostgreSQL.
Static tests run everywhere; live tests (skipped, not failed, with no local Postgres) try to break it as a signed-out visitor, a member, a desk admin and the workers."""
from __future__ import annotations

import re

import pytest

from test_research_sql import RD, STORAGE_SHIM  # noqa: F401
from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401

LA_PATH = SQL_PATH.with_name("research_annual.sql")
LA = LA_PATH.read_text(encoding="utf-8")
CODE = _code(LA)
BLOCKS = '[{"id": "ar_business", "kind": "text", "paras": ["Makes pumps."]}]'


def test_row_level_security_is_on_members_read_and_only_admins_delete():
    assert "alter table public.listed_annual enable row level security" in CODE
    pols = re.findall(r"create policy (\w+) on public\.listed_annual for (\w+) to (\w+)", CODE)
    assert sorted(a for _, a, _b in pols) == ["delete", "select"] and all(b == "authenticated" for _, _a, b in pols)
    assert "(select public.is_admin())" in re.search(r"create policy la_del on [^;]*;", CODE).group(0)
    assert "revoke all on public.listed_annual from anon, authenticated" in CODE and "grant select, delete on public.listed_annual to authenticated" in CODE
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", CODE.replace("revoke", ""))
    assert not re.search(r"grant (insert|update)[^;]* to authenticated", CODE), "only the workers write this table"


def test_the_ticker_and_the_sizes_are_checked_and_a_read_row_must_hold_a_report():
    assert "ticker ~ '^[a-z0-9&.-]{1,30}$'" in CODE and "pg_column_size(blocks) <= 120000" in CODE and "pg_column_size(source) <= 4000" in CODE
    assert "state in ('read', 'no_report', 'failed')" in CODE and "state <> 'read' or (fy is not null and jsonb_array_length(blocks) > 0 and read_on is not null)" in CODE


def test_idempotent_by_construction():
    assert not re.search(r"create (table|index|unique index)(?! if not exists)", CODE)
    assert "drop trigger if exists listed_annual_touch" in CODE
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", CODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in CODE, pol


@pytest.fixture(scope="module")
def la(db, world):  # noqa: F811
    db.ok(STORAGE_SHIM)
    db.ok(RD)
    db.ok(LA)
    return world


def _row(ticker="ALPHA", state="READ", fy="'FY26'", blocks=BLOCKS, read_on="'2026-12-22'"):
    return (f"insert into public.listed_annual (ticker, state, fy, blocks, read_on) values ('{ticker}', '{state}', {fy}, '{blocks}'::jsonb, {read_on})")


@live
def test_the_file_applies_twice(db, la):
    db.ok(LA)
    assert db.ok("select count(*) from pg_policies where tablename = 'listed_annual';") == "2"


@live
def test_signed_out_visitors_can_do_nothing(db, la):
    db.fails("select count(*) from public.listed_annual;", "anon", why="permission denied")
    db.fails(_row("ANON") + ";", "anon", why="permission denied")


@live
def test_the_workers_write_a_member_reads_and_an_admin_deletes(db, la):
    db.ok("delete from public.listed_annual;", "service_role")
    db.ok(_row() + " on conflict (ticker) do update set blocks = excluded.blocks;", "service_role")
    db.ok(_row() + " on conflict (ticker) do update set attempts = 2;", "service_role")
    assert db.ok("select attempts from public.listed_annual where ticker = 'ALPHA';") == "2"
    amy, root = la["amy"], la["root"]
    assert db.count("public.listed_annual", "authenticated", amy) == 1
    db.fails(_row("MINE") + ";", "authenticated", amy, why="permission denied")
    db.fails("update public.listed_annual set fy = 'FY25';", "authenticated", amy, why="permission denied")
    assert db.ok("with d as (delete from public.listed_annual returning 1) select count(*) from d;", "authenticated", amy) == "0"
    assert db.ok("with d as (delete from public.listed_annual where ticker = 'ALPHA' returning 1) select count(*) from d;", "authenticated", root) == "1"


@live
def test_bad_rows_are_refused(db, la):
    db.fails(_row("bad ticker") + ";", "service_role", why="listed_annual_ticker_check")
    db.fails(_row("X", state="DONE") + ";", "service_role", why="listed_annual_state_check")
    db.fails(_row("X", fy="'2026'") + ";", "service_role", why="listed_annual_fy_check")
    db.fails(_row("X", blocks="[]") + ";", "service_role", why="listed_annual_check")
    db.fails(_row("X", fy="null") + ";", "service_role", why="listed_annual_check")
    db.fails(_row("X", blocks='{"a": 1}') + ";", "service_role", why="listed_annual_blocks_check")
    db.fails(_row("X", blocks='["' + "A" * 130000 + '"]') + ";", "service_role", why="listed_annual_blocks_check")
    db.ok("insert into public.listed_annual (ticker, state) values ('NOREPORT', 'NO_REPORT') on conflict do nothing;", "service_role")
    assert db.ok("select state from public.listed_annual where ticker = 'NOREPORT';") == "NO_REPORT"


@live
def test_updated_at_moves_and_created_at_stays(db, la):
    db.ok("insert into public.listed_annual (ticker, state) values ('STAMP', 'FAILED') on conflict do nothing;", "service_role")
    first = db.ok("select created_at::text from public.listed_annual where ticker = 'STAMP';")
    db.ok("update public.listed_annual set attempts = 1, created_at = now() + interval '1 day' where ticker = 'STAMP';", "service_role")
    assert db.ok("select created_at::text from public.listed_annual where ticker = 'STAMP';") == first
    assert db.ok("select updated_at >= created_at from public.listed_annual where ticker = 'STAMP';") == "t"
