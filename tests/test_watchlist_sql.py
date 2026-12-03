"""The Team Watchlist schema (sql/watchlist_schema.sql).

Two layers. The static tests read the SQL text and run everywhere. The live tests start a throwaway Postgres (if the
machine has one installed: GitHub's Ubuntu runners do), mimic the few Supabase pieces the schema leans on (the roles,
auth.users, auth.uid() and Supabase's default table privileges), apply the schema, and then try to break it as each
kind of user. They are skipped, not failed, on a machine without Postgres."""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import pytest

SQL_PATH = Path(__file__).resolve().parent.parent / "sql" / "watchlist_schema.sql"
SQL = SQL_PATH.read_text(encoding="utf-8")
HIST_PATH = SQL_PATH.with_name("watchlist_history.sql")
HIST = HIST_PATH.read_text(encoding="utf-8")
VOL_PATH = SQL_PATH.with_name("watchlist_volume.sql")
VOL = VOL_PATH.read_text(encoding="utf-8")
BLK_PATH = SQL_PATH.with_name("watchlist_blocks.sql")
BLK = BLK_PATH.read_text(encoding="utf-8")
SIG_PATH = SQL_PATH.with_name("watchlist_signals.sql")
SIG = SIG_PATH.read_text(encoding="utf-8")
TABLES = ["profiles", "stocks", "watchlist_items", "announcements", "news_items", "stock_briefs"]


def _code(text: str) -> str:
    """The SQL with comments removed, lower-cased and whitespace collapsed, so patterns stay simple."""
    text = re.sub(r"--[^\n]*", "", text)
    return re.sub(r"\s+", " ", text).lower()


CODE = _code(SQL)
HCODE = _code(HIST)
VCODE = _code(VOL)
BCODE = _code(BLK)
GCODE = _code(SIG)
HIST_TABLES = ["stock_history", "stock_financials"]


# ---------------------------------------------------------------------------------------------------- static ----

def test_every_table_has_row_level_security():
    for t in TABLES:
        assert f"alter table public.{t} enable row level security" in CODE, t
        assert f"create table if not exists public.{t} " in CODE, t


def test_browser_roles_start_from_nothing_and_get_back_only_what_the_page_needs():
    assert "revoke all on public.profiles, public.stocks, public.watchlist_items, public.announcements, public.news_items, public.stock_briefs from anon, authenticated" in CODE
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", CODE.replace("revoke", "")), "nothing is granted to anon"
    # the personal-list columns, exactly as approved: group_name is writable, user_id and list_scope-after-insert are not
    assert "grant insert (ticker, list_scope, group_name, notes) on public.watchlist_items to authenticated" in CODE
    assert "grant update (group_name, notes) on public.watchlist_items to authenticated" in CODE
    assert "grant update (display_name) on public.profiles to authenticated" in CODE
    assert "is_admin) on" not in CODE and "update on public.profiles to authenticated" not in CODE


def test_shared_tables_are_never_writable_by_a_member():
    for t in ("stocks", "announcements", "news_items", "stock_briefs"):
        assert not re.search(rf"grant [^;]*(insert|update|delete)[^;]* on [^;]*public\.{t}\b[^;]* to authenticated", CODE), t
        assert not re.search(rf"create policy \w+ on public\.{t} for (insert|update|delete|all)", CODE), t


def test_group_name_and_the_explicit_with_check():
    assert "group_name text not null default 'core' check (char_length(group_name) between 1 and 40)" in CODE
    wl_edit = re.search(r"create policy wl_edit on public\.watchlist_items for update to authenticated using \((.*?)\) with check \((.*?)\); drop policy", CODE)
    assert wl_edit, "wl_edit needs both USING and an explicit WITH CHECK"
    assert wl_edit.group(1) == wl_edit.group(2), "the check matches the using clause"


def test_security_definer_functions_pin_their_search_path():
    funcs = re.findall(r"create or replace function public\.(\w+)\(.*?\$\$;", CODE)
    assert set(funcs) == {"handle_new_user", "is_admin", "watchlist_cap", "add_bse_stock"}
    for body in re.findall(r"create or replace function .*?\$\$;", CODE):
        assert "security definer" in body and "set search_path = ''" in body
    assert "revoke all on function public.add_bse_stock(text, text) from public, anon" in CODE
    assert "revoke all on function public.is_admin() from public, anon" in CODE


def test_pdf_links_are_https_and_exchange_hosts_only():
    assert "pdf_url ~ '^https://" in CODE and "bseindia\\.com|nseindia\\.com" in CODE
    assert "http://" not in CODE.split("pdf_url")[1].split("published_at")[0]


def test_idempotent_by_construction():
    for stmt in re.findall(r"create table (?:if not exists )?public\.\w+", CODE):
        assert "if not exists" in stmt, stmt
    for stmt in re.findall(r"create (?:unique )?index (?:if not exists )?\w+", CODE):
        assert "if not exists" in stmt, stmt
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", CODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in CODE, pol
    for trg in re.findall(r"create trigger (\w+)", CODE):
        assert f"drop trigger if exists {trg} on" in CODE, trg


def test_no_secret_or_key_in_the_schema():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", SQL), "a real-looking key is in the schema"


# ------------------------------------------------------------------------- static: the history file ----

def test_history_tables_have_row_level_security_and_are_read_only_for_members():
    for t in HIST_TABLES:
        assert f"create table if not exists public.{t} " in HCODE, t
        assert f"alter table public.{t} enable row level security" in HCODE, t
        assert not re.search(rf"create policy \w+ on public\.{t} for (insert|update|delete|all)", HCODE), t
    assert "revoke all on public.stock_history, public.stock_financials from anon, authenticated" in HCODE
    assert "grant select on public.stock_history, public.stock_financials to authenticated" in HCODE
    assert not re.search(r"grant [^;]*(insert|update|delete)[^;]* to authenticated", HCODE)
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", HCODE.replace("revoke", ""))
    assert "grant select, insert, update, delete on public.stock_history, public.stock_financials to service_role" in HCODE


def test_history_file_is_idempotent_and_changes_nothing_that_exists():
    for stmt in re.findall(r"create table (?:if not exists )?public\.\w+", HCODE):
        assert "if not exists" in stmt, stmt
    for stmt in re.findall(r"create (?:unique )?index (?:if not exists )?\w+", HCODE):
        assert "if not exists" in stmt, stmt
    for stmt in re.findall(r"add column (?:if not exists )?\w+", HCODE):
        assert "if not exists" in stmt, stmt
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", HCODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in HCODE, pol
    assert not re.search(r"\b(drop table|drop column|truncate|delete from|update public\.)", HCODE), "no destructive statement"


def test_no_secret_or_key_in_the_history_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", HIST)



# --------------------------------------------------------------------------- static: the trading activity file ----

def test_activity_table_has_row_level_security_and_is_read_only_for_members():
    assert "create table if not exists public.stock_activity " in VCODE
    assert "alter table public.stock_activity enable row level security" in VCODE
    assert not re.search(r"create policy \w+ on public\.stock_activity for (insert|update|delete|all)", VCODE)
    assert "revoke all on public.stock_activity from anon, authenticated" in VCODE
    assert "grant select on public.stock_activity to authenticated" in VCODE
    assert not re.search(r"grant [^;]*(insert|update|delete)[^;]* to authenticated", VCODE)
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", VCODE.replace("revoke", ""))
    assert "grant select, insert, update, delete on public.stock_activity to service_role" in VCODE


def test_activity_file_is_idempotent_and_changes_nothing_that_exists():
    for stmt in re.findall(r"create table (?:if not exists )?public\.\w+", VCODE):
        assert "if not exists" in stmt, stmt
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", VCODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in VCODE, pol
    assert not re.search(r"\b(drop table|drop column|truncate|delete from|update public\.|alter table public\.stocks)", VCODE), "no destructive statement, no change to stocks"


def test_no_secret_or_key_in_the_activity_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", VOL)


# ------------------------------------------------------------------------------ static: the block-deals file ----

def test_block_deals_table_has_row_level_security_and_is_read_only_for_members():
    assert "create table if not exists public.block_deals " in BCODE
    assert "alter table public.block_deals enable row level security" in BCODE
    assert not re.search(r"create policy \w+ on public\.block_deals for (insert|update|delete|all)", BCODE)
    assert "revoke all on public.block_deals from anon, authenticated" in BCODE
    assert "grant select on public.block_deals to authenticated" in BCODE
    assert not re.search(r"grant [^;]*(insert|update|delete)[^;]* to authenticated", BCODE)
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", BCODE.replace("revoke", ""))
    assert "grant select, insert, update, delete on public.block_deals to service_role" in BCODE


def test_block_deals_file_is_idempotent_and_changes_nothing_that_exists():
    for stmt in re.findall(r"create (?:table|index) (?:if not exists )?[\w.]+", BCODE):
        assert "if not exists" in stmt, stmt
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", BCODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in BCODE, pol
    assert not re.search(r"\b(drop table|drop column|truncate|delete from|update public\.|alter table public\.stocks)", BCODE), "no destructive statement, no change to stocks"


def test_block_deals_rules_are_in_the_table_itself():
    assert "side text not null check (side in ('buy', 'sell'))" in BCODE
    assert "value_cr is not distinct from round(quantity * price / 10000000, 4)" in BCODE, "the value is exactly quantity x price in crore"
    assert "source_hash text not null unique check (source_hash ~ '^[0-9a-f]{64}$')" in BCODE
    assert "references public.stocks (ticker) on delete cascade" in BCODE


def test_no_secret_or_key_in_the_block_deals_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", BLK)


# ------------------------------------------------------------------------------ static: the signals view ----

def test_signals_view_runs_as_the_asker_and_is_read_only_for_members():
    assert re.search(r"create or replace view public\.watchlist_signals with \(security_invoker = true\) as", GCODE)
    assert "revoke all on public.watchlist_signals from public, anon, authenticated" in GCODE
    assert "grant select on public.watchlist_signals to authenticated" in GCODE
    assert not re.search(r"grant [^;]*(insert|update|delete|all)[^;]* on public\.watchlist_signals", GCODE.replace("revoke all", ""))
    assert not re.search(r"grant [^;]* to [^;]*\b(anon|public)\b", GCODE)
    assert "security definer" not in GCODE


def test_signals_file_stores_nothing_and_is_idempotent():
    assert not re.search(r"\b(create table|alter table|insert into|update public\.|delete from|drop |truncate|create function|create materialized)", GCODE)
    assert GCODE.count("create or replace view") == 1, "one view, re-runnable"
    assert "from public.stock_activity" in GCODE, "reads the stored sessions only"


def test_signals_file_asks_for_the_previous_twenty_sessions_and_leaves_odd_data_as_null():
    assert "between k.n - 20 and k.n - 1" in GCODE.replace("  ", " ")
    assert "= 20" in GCODE, "an average needs all 20 figures"
    assert "k.n >= 21" in GCODE.replace("  ", " ")


def test_no_secret_or_key_in_the_signals_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", SIG)


# ------------------------------------------------------------------------------------------------------ live ----

def _pg_bin() -> str | None:
    found = sorted(glob.glob("/usr/lib/postgresql/*/bin/initdb"), reverse=True)
    if found:
        return os.path.dirname(found[0])
    which = shutil.which("initdb")
    return os.path.dirname(which) if which else None


PG_BIN = _pg_bin()
PSQL = shutil.which("psql")
ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
live = pytest.mark.skipif(not (PG_BIN and PSQL), reason="no local PostgreSQL to test against")

SHIM = """
create role anon nologin; create role authenticated nologin; create role service_role nologin bypassrls;
create schema auth;
create table auth.users (id uuid primary key default gen_random_uuid(), email text, raw_user_meta_data jsonb default '{}'::jsonb);
create function auth.uid() returns uuid language sql stable as $$
  select coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''),
                  (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'))::uuid $$;
grant usage on schema auth to anon, authenticated, service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;
grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
"""


class Db:
    def __init__(self, sock: str):
        self.sock = sock

    def run(self, script: str, role: str | None = None, uid: str | None = None) -> subprocess.CompletedProcess:
        pre = ""
        if role:
            pre += f"set role {role};\n"
        if uid:
            pre += f"set request.jwt.claim.sub = '{uid}';\n"
        cmd = [PSQL, "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-h", self.sock, "-U", "postgres", "-d", "postgres"]
        if len(script) > 50_000:  # too long for a command line: send it on standard input
            return subprocess.run(cmd + ["-f", "-"], input=pre + script, capture_output=True, text=True, timeout=120)
        return subprocess.run(cmd + ["-c", pre + script], capture_output=True, text=True, timeout=60)

    def ok(self, script: str, role=None, uid=None) -> str:
        r = self.run(script, role, uid)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def fails(self, script: str, role=None, uid=None, why: str = "") -> str:
        r = self.run(script, role, uid)
        assert r.returncode != 0, f"expected a failure, got: {r.stdout!r}"
        if why:
            assert why in r.stderr.lower(), r.stderr
        return r.stderr

    def count(self, table_where: str, role=None, uid=None) -> int:
        return int(self.ok(f"select count(*) from {table_where};", role, uid).splitlines()[-1])


@pytest.fixture(scope="module")
def db():
    if not (PG_BIN and PSQL):
        pytest.skip("no local PostgreSQL")
    base = tempfile.mkdtemp(prefix="pgt.", dir="/tmp")
    prefix = ["runuser", "-u", "postgres", "--"] if ROOT else []
    if ROOT:
        shutil.chown(base, "postgres", "postgres")
    try:
        subprocess.run(prefix + [f"{PG_BIN}/initdb", "-D", f"{base}/data", "-A", "trust", "-U", "postgres", "--no-sync", "-E", "UTF8"],
                       check=True, capture_output=True, timeout=120)
        subprocess.run(prefix + [f"{PG_BIN}/pg_ctl", "-D", f"{base}/data", "-o",
                                 f"-k {base} -c listen_addresses='' -c fsync=off -c max_connections=20", "-w", "-l", f"{base}/log", "start"],
                       check=True, capture_output=True, timeout=120)
    except (subprocess.CalledProcessError, OSError) as e:  # pragma: no cover - environment dependent
        shutil.rmtree(base, ignore_errors=True)
        pytest.skip(f"could not start a local PostgreSQL: {type(e).__name__}")
    d = Db(base)
    try:
        d.ok(SHIM)
        d.ok(SQL)
        d.ok(HIST)
        d.ok(VOL)
        d.ok(BLK)
        d.ok(SIG)
        yield d
    finally:
        subprocess.run(prefix + [f"{PG_BIN}/pg_ctl", "-D", f"{base}/data", "-m", "immediate", "stop"], capture_output=True, timeout=60)
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(scope="module")
def world(db):
    """Three members (one an admin), a handful of stocks and one filing."""
    ids = {n: str(uuid.uuid4()) for n in ("amy", "ben", "root")}
    for n, i in ids.items():
        db.ok(f"insert into auth.users (id, email) values ('{i}', '{n}@desk.example');")
    db.ok(f"update public.profiles set is_admin = true where id = '{ids['root']}';")
    rows = ",".join(f"('S{k:02d}','NSE','Stock {k}')" for k in range(1, 64))
    db.ok(f"insert into public.stocks (ticker, exchange, name) values {rows}, ('RELIANCE','NSE','Reliance Industries Limited');")
    return ids


@live
def test_schema_applies_twice(db):
    db.ok(SQL)


@live
def test_a_profile_appears_for_each_new_user_and_only_an_admin_is_admin(db, world):
    assert db.ok("select display_name from public.profiles where id = '%s';" % world["amy"]) == "amy"
    assert db.ok("select public.is_admin();", "authenticated", world["root"]) == "t"
    assert db.ok("select public.is_admin();", "authenticated", world["amy"]) == "f"
    db.fails("select public.is_admin();", "anon", why="permission denied")


@live
def test_a_member_cannot_make_themselves_admin(db, world):
    db.fails(f"update public.profiles set is_admin = true where id = '{world['amy']}';", "authenticated", world["amy"], why="permission denied")
    db.ok(f"update public.profiles set display_name = 'Amy A' where id = '{world['amy']}';", "authenticated", world["amy"])
    db.ok(f"update public.profiles set display_name = 'Hacked' where id = '{world['ben']}';", "authenticated", world["amy"])
    assert db.ok(f"select display_name from public.profiles where id = '{world['ben']}';") == "ben", "another member's profile is untouched"


@live
def test_members_see_their_own_rows_and_the_desk_list_only(db, world):
    db.ok("insert into public.watchlist_items (ticker, group_name, notes) values ('S01', 'Banks', 'amy note');", "authenticated", world["amy"])
    db.ok("insert into public.watchlist_items (ticker) values ('S02');", "authenticated", world["ben"])
    db.ok("insert into public.watchlist_items (ticker, list_scope) values ('S03', 'desk');", "authenticated", world["root"])
    amy = db.ok("select ticker from public.watchlist_items order by ticker;", "authenticated", world["amy"]).split()
    ben = db.ok("select ticker from public.watchlist_items order by ticker;", "authenticated", world["ben"]).split()
    assert amy == ["S01", "S03"] and ben == ["S02", "S03"]
    db.fails("select count(*) from public.watchlist_items;", "anon", why="permission denied")


@live
def test_a_member_cannot_write_someone_elses_list_or_the_desk_list(db, world):
    db.fails(f"insert into public.watchlist_items (user_id, ticker) values ('{world['ben']}', 'S10');", "authenticated", world["amy"], why="permission denied")
    db.fails("insert into public.watchlist_items (ticker, list_scope) values ('S11', 'desk');", "authenticated", world["amy"], why="row-level security")
    # amy cannot touch ben's row or the desk row: the statements run, but match nothing
    assert db.ok("update public.watchlist_items set notes = 'x' where ticker = 'S02' returning 1;", "authenticated", world["amy"]) == ""
    assert db.ok("delete from public.watchlist_items where ticker = 'S02' returning 1;", "authenticated", world["amy"]) == ""
    assert db.ok("update public.watchlist_items set notes = 'x' where ticker = 'S03' returning 1;", "authenticated", world["amy"]) == ""
    assert db.ok("delete from public.watchlist_items where ticker = 'S03' returning 1;", "authenticated", world["amy"]) == ""
    assert db.count("public.watchlist_items where ticker in ('S02','S03')") == 2


@live
def test_only_group_name_and_notes_can_be_edited(db, world):
    db.ok("update public.watchlist_items set group_name = 'Banks & NBFC', notes = 'new' where ticker = 'S01';", "authenticated", world["amy"])
    for col, val in (("ticker", "'S09'"), ("list_scope", "'desk'"), ("added_at", "now()"), ("user_id", f"'{world['ben']}'")):
        db.fails(f"update public.watchlist_items set {col} = {val} where ticker = 'S01';", "authenticated", world["amy"], why="permission denied")


@live
def test_the_admin_manages_the_desk_list_and_members_cannot(db, world):
    db.ok("update public.watchlist_items set notes = 'desk view' where ticker = 'S03' and list_scope = 'desk';", "authenticated", world["root"])
    assert db.ok("select notes from public.watchlist_items where ticker = 'S03';", "authenticated", world["amy"]) == "desk view"
    db.fails("insert into public.watchlist_items (ticker, list_scope) values ('S03', 'desk');", "authenticated", world["root"], why="duplicate")
    db.ok("delete from public.watchlist_items where ticker = 'S03' and list_scope = 'desk';", "authenticated", world["root"])
    db.ok("insert into public.watchlist_items (ticker, list_scope) values ('S03', 'desk');", "authenticated", world["root"])


@live
def test_list_rules(db, world):
    db.fails("insert into public.watchlist_items (ticker) values ('S01');", "authenticated", world["amy"], why="duplicate")
    assert db.ok("select group_name from public.watchlist_items where ticker = 'S02';", "authenticated", world["ben"]) == "Core"
    db.fails("insert into public.watchlist_items (ticker, group_name) values ('S20', '');", "authenticated", world["amy"], why="check")
    db.fails(f"insert into public.watchlist_items (ticker, group_name) values ('S20', '{'x' * 41}');", "authenticated", world["amy"], why="check")
    db.fails(f"insert into public.watchlist_items (ticker, notes) values ('S20', '{'n' * 281}');", "authenticated", world["amy"], why="check")
    db.fails("insert into public.watchlist_items (ticker) values ('NOSUCH');", "authenticated", world["amy"], why="foreign key")


@live
def test_a_personal_list_is_capped_at_sixty(db, world):
    for k in range(4, 64):  # amy already holds S01; adding S04..S63 makes 61 attempts in total
        r = db.run(f"insert into public.watchlist_items (ticker) values ('S{k:02d}');", "authenticated", world["amy"])
        if r.returncode != 0:
            assert "at most 60" in r.stderr and k == 63, (k, r.stderr)
            break
    assert db.count("public.watchlist_items where user_id = '%s'" % world["amy"]) == 60


@live
def test_shared_tables_are_read_only_for_members_and_invisible_to_anon(db, world):
    for t in ("stocks", "announcements", "news_items", "stock_briefs"):
        db.fails(f"select count(*) from public.{t};", "anon", why="permission denied")
        db.ok(f"select count(*) from public.{t};", "authenticated", world["amy"])
    db.fails("insert into public.stocks (ticker, name) values ('EVIL', 'Evil');", "authenticated", world["amy"], why="permission denied")
    db.fails("update public.stocks set ltp = 1 where ticker = 'S01';", "authenticated", world["amy"], why="permission denied")
    db.fails("delete from public.stocks where ticker = 'S01';", "authenticated", world["amy"], why="permission denied")
    db.fails("insert into public.announcements (ticker, source, source_hash, title, published_at) values ('S01','nse','%s','x',now());" % ("a" * 64),
             "authenticated", world["amy"], why="permission denied")


H = lambda c: c * 64  # noqa: E731


@live
@pytest.mark.parametrize("url,good", [
    ("https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=abc.pdf", True),
    ("https://nsearchives.nseindia.com/corporate/x.pdf", True),
    ("https://nsearchives.nseindia.in/corporate/x.pdf", True),
    ("https://bseindia.com", True),
    ("http://www.bseindia.com/x.pdf", False),
    ("https://evilbseindia.com/x.pdf", False),
    ("https://www.bseindia.com.evil.com/x.pdf", False),
    ("https://www.bseindia.com@evil.com/x.pdf", False),
    ("https://evil.com/www.bseindia.com/x.pdf", False),
    ("javascript:alert(1)", False),
    ("https://www.bseindia.com/x y.pdf", False),
    ("https://WWW.BSEINDIA.COM/x.pdf", False),
])
def test_pdf_url_check(db, world, url, good):
    stmt = f"insert into public.announcements (ticker, source, source_hash, title, pdf_url, published_at) values ('RELIANCE','nse','{uuid.uuid4().hex * 2}','t','{url}',now());"
    if good:
        db.ok(stmt, "service_role")
    else:
        db.fails(stmt, "service_role", why="check")


@live
def test_the_workers_write_dedupe_and_cascade(db, world):
    s = "insert into public.announcements (ticker, source, source_hash, title, published_at) values ('RELIANCE','bse','%s','Board meeting',now());" % H("c")
    db.ok(s, "service_role")
    db.fails(s, "service_role", why="duplicate")
    db.ok("insert into public.news_items (ticker, source_hash, title, url, published_at) values ('RELIANCE','%s','Headline','https://example.com/a',now());" % H("d"), "service_role")
    db.fails("insert into public.news_items (ticker, source_hash, title, url, published_at) values ('RELIANCE','%s','H','ftp://example.com/a',now());" % H("e"), "service_role", why="check")
    db.ok("insert into public.stock_briefs (ticker, brief_date, catalyst_tag, input_hash, model) values ('RELIANCE', current_date, 'Earnings', '%s', 'm');" % ("f" * 16), "service_role")
    db.fails("insert into public.stock_briefs (ticker, brief_date, catalyst_tag, input_hash, model) values ('RELIANCE', current_date + 1, 'Bullish', '%s', 'm');" % ("f" * 16), "service_role", why="check")
    assert db.count("public.announcements where source_hash = '%s'" % H("c"), "authenticated", world["amy"]) == 1
    db.ok("insert into public.stocks (ticker, name) values ('GONE','Gone Ltd'); insert into public.news_items (ticker, source_hash, title, url, published_at) values ('GONE','%s','h','https://x.example/',now()); delete from public.stocks where ticker = 'GONE';" % H("9"), "service_role")
    assert db.count("public.news_items where ticker = 'GONE'") == 0


@live
def test_add_bse_stock(db, world):
    assert db.ok("select public.add_bse_stock(' 500325 ', 'Reliance  Industries');", "authenticated", world["amy"]) == "500325"
    assert db.ok("select segment || exchange || screener_url from public.stocks where ticker = '500325';") == "BBSEhttps://www.screener.in/company/500325/"
    assert db.ok("select public.add_bse_stock('500325', 'Again');", "authenticated", world["ben"]) == "500325"
    assert db.ok("select name from public.stocks where ticker = '500325';") == "Reliance Industries", "a second add does not overwrite"
    for code in ("5003", "ABCDEF", "5003251", "50032 5", ""):
        db.fails(f"select public.add_bse_stock('{code}', 'Name Ltd');", "authenticated", world["amy"], why="six digits")
    db.fails("select public.add_bse_stock('500326', 'x');", "authenticated", world["amy"], why="company name")
    db.fails("select public.add_bse_stock('500326', 'Name Ltd');", "anon", why="permission denied")
    db.ok("insert into public.watchlist_items (ticker) values ('500325');", "authenticated", world["ben"])
    # the table's own rule: a six-digit ticker is BSE-only, and a BSE ticker is six digits
    db.fails("insert into public.stocks (ticker, name, exchange, segment) values ('ABC123', 'x', 'BSE', 'B');", "service_role", why="check")
    db.fails("insert into public.stocks (ticker, name) values ('123456', 'x');", "service_role", why="check")


@live
def test_deleting_a_user_removes_their_list(db):
    uid = str(uuid.uuid4())
    db.ok(f"insert into auth.users (id, email) values ('{uid}', 'tmp@desk.example'); insert into public.watchlist_items (user_id, ticker) values ('{uid}', 'S50');")
    db.ok(f"delete from auth.users where id = '{uid}';")
    assert db.count(f"public.watchlist_items where user_id = '{uid}'") == 0
    assert db.count(f"public.profiles where id = '{uid}'") == 0


# ---- what the sync worker actually sends: the same statements PostgREST builds from its upserts ---------------------

@live
def test_a_partial_stock_row_is_refused_before_the_update_but_the_syncs_rows_are_taken(db, world):
    """The database checks a row's NOT NULL and CHECK rules before it notices the row exists, so a price-only upsert is
    refused. The sync therefore sends name, exchange and segment with every stock row."""
    db.fails("insert into public.stocks (ticker, ltp) values ('RELIANCE', 1) on conflict (ticker) do update set ltp = excluded.ltp;",
             "service_role", why="not-null")
    db.fails("insert into public.stocks (ticker, name, ltp) values ('500325', 'Orient Fabrics Limited', 1) "
             "on conflict (ticker) do update set ltp = excluded.ltp;", "service_role", why="stocks_bse_ticker")
    price = ("insert into public.stocks (ticker, name, exchange, segment, ltp, prev_close, quote_source, quote_asof, sparkline_json) "
             "values ('{t}', '{n}', '{e}', '{s}', 88.5, 87, '{q}', now(), '[1, 2]') on conflict (ticker) do update set "
             "ltp = excluded.ltp, prev_close = excluded.prev_close, quote_source = excluded.quote_source, "
             "quote_asof = excluded.quote_asof, sparkline_json = excluded.sparkline_json;")
    db.ok(price.format(t="RELIANCE", n="Reliance Industries Limited", e="NSE", s="M", q="yahoo"), "service_role")
    db.ok(price.format(t="500325", n="Orient Fabrics Limited", e="BSE", s="B", q="screener"), "service_role")
    assert db.ok("select ltp from public.stocks where ticker = '500325';", "service_role") == "88.50"
    assert db.ok("select name from public.stocks where ticker = 'RELIANCE';", "service_role") == "Reliance Industries Limited"


@live
def test_filings_news_and_briefs_upserts_and_the_prune_work_as_the_service_role(db, world):
    h = "a" * 64
    ann = ("insert into public.announcements (ticker, source, source_hash, title, pdf_url, published_at) values "
           "('RELIANCE', 'nse', '{h}', 'Update', 'https://nsearchives.nseindia.in/corporate/a.pdf', '{when}') on conflict (source_hash) do nothing;")
    db.ok(ann.format(h=h, when="2026-12-01T08:15:12+00:00"), "service_role")
    db.ok(ann.format(h=h, when="2026-12-01T08:15:12+00:00"), "service_role")
    db.ok(ann.format(h="b" * 64, when="2026-01-01T08:15:12+00:00"), "service_role")
    assert db.count("public.announcements where source_hash in ('%s', '%s')" % (h, "b" * 64), "service_role") == 2, "a repeat is ignored"
    news = ("insert into public.news_items (ticker, source_hash, outlet, title, url, published_at) values "
            "('RELIANCE', '{h}', 'Mint', 'Profit rises', 'https://livemint.com/1', '2026-01-01T00:00:00+00:00') on conflict (source_hash) do nothing;")
    db.ok(news.format(h="c" * 64), "service_role")
    brief = ("insert into public.stock_briefs (ticker, brief_date, catalyst_tag, bullets, sources_json, input_hash, model) values "
             "('RELIANCE', '2026-01-01', '{tag}', '[{{\"t\": \"x\", \"c\": [0]}}]', '[]', '{h}', 'gemini-3.5-flash-lite') "
             "on conflict (ticker, brief_date) do update set catalyst_tag = excluded.catalyst_tag, bullets = excluded.bullets, input_hash = excluded.input_hash;")
    db.ok(brief.format(tag="Earnings", h="d" * 32), "service_role")
    db.ok(brief.format(tag="Order Win", h="e" * 32), "service_role")
    assert db.ok("select catalyst_tag from public.stock_briefs where ticker = 'RELIANCE' and brief_date = '2026-01-01';", "service_role") == "Order Win"
    # the daily prune, as the sync words it
    db.ok("delete from public.announcements where published_at < '2026-06-04T00:00:00+00:00';", "service_role")
    db.ok("delete from public.news_items where published_at < '2026-06-04T00:00:00+00:00';", "service_role")
    db.ok("delete from public.stock_briefs where brief_date < '2026-06-04';", "service_role")
    assert db.count("public.announcements where source_hash = '%s'" % ("b" * 64), "service_role") == 0
    assert db.count("public.announcements where source_hash = '%s'" % h, "service_role") == 1


@live
def test_every_row_the_sync_would_seed_from_the_real_symbol_file_is_accepted(db, world):
    import json
    from radar import watchlist_sync as sync

    rows = sync.seed_rows(json.loads(sync.SYMBOLS.read_text(encoding="utf-8")))

    def lit(v):
        return "null" if v is None else "'" + str(v).replace("'", "''") + "'"
    values = ",".join("(%s,%s,%s,%s,%s,%s)" % tuple(lit(r.get(k)) for k in ("ticker", "exchange", "name", "segment", "series", "listed_on")) for r in rows)
    db.ok("insert into public.stocks (ticker, exchange, name, segment, series, listed_on) values %s "
          "on conflict (ticker) do update set name = excluded.name, segment = excluded.segment, series = excluded.series, listed_on = excluded.listed_on;" % values,
          "service_role")
    assert db.count("public.stocks where ticker = 'M&M'", "service_role") in (0, 1)
    assert db.count("public.stocks", "service_role") >= len(rows)


HISTORY = '{"d": [20200102, 20200103, 20200106], "c": [10.5, 12, 11.25]}'


@live
def test_history_file_applies_twice_and_keeps_the_existing_rows(db, world):
    before = db.count("public.stocks")
    db.ok(HIST)
    db.ok(HIST)
    assert db.count("public.stocks") == before
    cols = db.ok("select string_agg(column_name, ',' order by column_name) from information_schema.columns "
                 "where table_schema = 'public' and table_name = 'stocks' and column_name in "
                 "('screener_company_id', 'history_checked_at', 'filings_history_at');")
    assert cols == "filings_history_at,history_checked_at,screener_company_id"


@live
def test_history_tables_are_read_only_for_members_and_invisible_to_anon(db, world):
    for t in HIST_TABLES:
        db.fails(f"select count(*) from public.{t};", "anon", why="permission denied")
        db.ok(f"select count(*) from public.{t};", "authenticated", world["amy"])
    db.fails(f"insert into public.stock_history (ticker, closes) values ('S01', '{HISTORY}');", "authenticated", world["amy"], why="permission denied")
    db.fails("insert into public.stock_financials (ticker) values ('S01');", "authenticated", world["amy"], why="permission denied")
    db.fails("update public.stock_history set ath = 1;", "authenticated", world["amy"], why="permission denied")
    db.fails("delete from public.stock_financials;", "authenticated", world["amy"], why="permission denied")
    db.fails("update public.stocks set screener_company_id = 5 where ticker = 'S01';", "authenticated", world["amy"], why="permission denied")


@live
def test_the_service_role_writes_history_and_a_member_can_read_it(db, world):
    db.ok(f"insert into public.stock_history (ticker, closes, points, first_on, last_on, ath, ath_on, atl, atl_on) "
          f"values ('S02', '{HISTORY}', 3, '2020-01-02', '2020-01-06', 12, '2020-01-03', 10.5, '2020-01-02') "
          f"on conflict (ticker) do update set closes = excluded.closes;", "service_role")
    db.ok("insert into public.stock_financials (ticker, quarterly, annual) values ('S02', "
          "'{\"p\": [\"Mar 2025\"], \"r\": {\"Sales\": [9.52]}}', '{\"p\": [], \"r\": {}}') "
          "on conflict (ticker) do update set quarterly = excluded.quarterly;", "service_role")
    assert db.ok("select ath from public.stock_history where ticker = 'S02';", "authenticated", world["amy"]) == "12.00"
    assert db.ok("select quarterly -> 'r' -> 'Sales' ->> 0 from public.stock_financials where ticker = 'S02';",
                 "authenticated", world["ben"]) == "9.52"


@live
def test_history_rows_must_be_well_formed(db, world):
    bad = [
        '{"d": [1, 2], "c": [1]}',            # arrays of different lengths
        '{"d": [1]}',                          # no closes
        '[1, 2, 3]',                           # not an object
        '{"d": "x", "c": "y"}',                # not arrays
    ]
    for payload in bad:
        db.fails(f"insert into public.stock_history (ticker, closes) values ('S03', '{payload}');", "service_role", why="check constraint")
    db.fails("insert into public.stock_history (ticker, closes) values ('NOPE', '%s');" % HISTORY, "service_role", why="foreign key")
    db.fails("insert into public.stock_financials (ticker, quarterly) values ('S03', '{\"p\": 1, \"r\": {}}');", "service_role", why="check constraint")
    db.fails("update public.stocks set screener_company_id = 0 where ticker = 'S03';", "service_role", why="check constraint")


@live
def test_deleting_a_stock_removes_its_history(db, world):
    db.ok("insert into public.stocks (ticker, exchange, name) values ('GONE', 'NSE', 'Gone Ltd');", "service_role")
    db.ok(f"insert into public.stock_history (ticker, closes) values ('GONE', '{HISTORY}');", "service_role")
    db.ok("insert into public.stock_financials (ticker) values ('GONE');", "service_role")
    db.ok("delete from public.stocks where ticker = 'GONE';", "service_role")
    assert db.count("public.stock_history where ticker = 'GONE'", "service_role") == 0
    assert db.count("public.stock_financials where ticker = 'GONE'", "service_role") == 0


ACT = {"d": [20261127, 20261130], "v": [50000, 61000], "t": [0.51, 0.0042], "n": [300, None], "w": [102.25, None], "q": [20000, None], "p": [40.0, None]}


def _act(sessions: dict, ticker="S01", through="2026-11-30") -> str:
    import json as _j
    return (f"insert into public.stock_activity (ticker, sessions, points, through_on) values ('{ticker}', '{_j.dumps(sessions)}'::jsonb, "
            f"{len(sessions['d'])}, '{through}') on conflict (ticker) do update set sessions = excluded.sessions, points = excluded.points, through_on = excluded.through_on;")


@live
def test_activity_file_applies_twice_and_keeps_the_existing_rows(db, world):
    before = db.count("public.stocks")
    db.ok(VOL)
    db.ok(VOL)
    assert db.count("public.stocks") == before


@live
def test_activity_is_read_only_for_members_and_invisible_to_anon(db, world):
    db.ok(_act(ACT))
    db.fails("select count(*) from public.stock_activity;", "anon", why="permission denied")
    assert db.count("public.stock_activity", "authenticated", world["amy"]) >= 1
    for stmt in (_act(ACT, "S02"), "update public.stock_activity set points = 1 where ticker = 'S01';", "delete from public.stock_activity where ticker = 'S01';"):
        db.fails(stmt, "authenticated", world["amy"], why="permission denied")


@live
def test_the_service_role_writes_activity_and_null_stays_null(db, world):
    db.ok(_act(ACT, "S03"), "service_role")
    assert db.ok("select sessions -> 'n' ->> 1 is null, (sessions -> 't' ->> 1)::numeric from public.stock_activity where ticker = 'S03';", "authenticated", world["amy"]) == "t|0.0042"
    db.ok("update public.stock_activity set through_on = '2026-12-01' where ticker = 'S03';", "service_role")
    assert db.ok("select through_on from public.stock_activity where ticker = 'S03';") == "2026-12-01"


@live
def test_activity_rows_must_be_well_formed(db, world):
    bad = [
        {**ACT, "v": [1]},                                           # an array of another length
        {k: v for k, v in ACT.items() if k != "p"},                  # a missing array
        {**ACT, "d": list(range(261)), "v": list(range(261)), "t": list(range(261)), "n": list(range(261)), "w": list(range(261)), "q": list(range(261)), "p": list(range(261))},  # too many sessions
    ]
    for b in bad:
        db.fails(_act(b, "S04"), "service_role", why="check")
    db.fails("insert into public.stock_activity (ticker, sessions, through_on) values ('S04', '[]'::jsonb, '2026-12-01');", "service_role", why="check")
    db.fails("insert into public.stock_activity (ticker, sessions) values ('S04', '{}'::jsonb);", "service_role")
    db.fails(_act(ACT, "NOSUCH"), "service_role", why="foreign key")


@live
def test_an_empty_row_is_fine_and_deleting_a_stock_removes_its_activity(db, world):
    empty = {"d": [], "v": [], "t": [], "n": [], "w": [], "q": [], "p": []}
    db.ok(_act(empty, "S05"), "service_role")
    db.ok("insert into public.stocks (ticker, exchange, name) values ('GONEACT', 'NSE', 'Gone Activity');")
    db.ok(_act(ACT, "GONEACT"), "service_role")
    db.ok("delete from public.stocks where ticker = 'GONEACT';")
    assert db.count("public.stock_activity where ticker = 'GONEACT'") == 0


# ------------------------------------------------------------------------------------------- live: block deals ----

def _blk(ticker="S01", day="2026-11-30", client="Demo Fund A", side="BUY", qty=1_250_000, price="612.35", value="auto", digest=None) -> str:
    """An insert of one block-deal line. `value` 'auto' is worked out exactly as the worker does (crore, four places, half-up)."""
    import hashlib
    from decimal import Decimal
    from radar import watchlist_blocks as wb
    if value == "auto":
        value = None if price is None else str(wb.value_cr(qty, Decimal(price)))
    h = digest or hashlib.sha256(f"{ticker}|{day}|{client}|{side}|{qty}|{price}".encode()).hexdigest()
    q = lambda v: "null" if v is None else f"'{v}'"  # noqa: E731
    return (f"insert into public.block_deals (ticker, deal_on, client, side, quantity, price, value_cr, source_hash) "
            f"values ('{ticker}', '{day}', {q(client)}, '{side}', {qty}, {q(price)}, {q(value)}, '{h}');")


@live
def test_block_deals_file_applies_twice_and_keeps_the_existing_rows(db, world):
    before = (db.count("public.stocks"), db.count("public.stock_activity"))
    db.ok(BLK)
    db.ok(BLK)
    assert (db.count("public.stocks"), db.count("public.stock_activity")) == before


@live
def test_block_deals_are_read_only_for_members_and_invisible_to_anon(db, world):
    db.ok(_blk("S10"), "service_role")
    db.fails("select count(*) from public.block_deals;", "anon", why="permission denied")
    assert db.count("public.block_deals where ticker = 'S10'", "authenticated", world["amy"]) == 1
    for stmt in (_blk("S11"), "update public.block_deals set quantity = 1 where ticker = 'S10';", "delete from public.block_deals where ticker = 'S10';"):
        db.fails(stmt, "authenticated", world["amy"], why="permission denied")


@live
def test_the_service_role_writes_a_deal_and_the_value_is_in_crore(db, world):
    db.ok(_blk("S12", qty=1_250_000, price="612.35"), "service_role")
    # 12,50,000 shares x Rs 612.35 = Rs 76,54,37,500 = Rs 76.54375 crore, which rounds half-up to 76.5438
    assert db.ok("select quantity, price, value_cr, side from public.block_deals where ticker = 'S12';", "authenticated", world["amy"]) == "1250000|612.35|76.5438|BUY"


@live
def test_a_missing_price_is_null_and_so_is_the_value_never_zero(db, world):
    db.ok(_blk("S13", price=None), "service_role")
    assert db.ok("select price is null, value_cr is null from public.block_deals where ticker = 'S13';") == "t|t"
    db.fails(_blk("S13", client="Demo Fund B", price=None, value="5.0000"), "service_role", why="check")   # a value with no price is refused
    db.fails(_blk("S13", client="Demo Fund C", price="100.00", value=None), "service_role", why="check")   # and a price with no value


@live
def test_a_value_that_does_not_match_quantity_times_price_is_refused(db, world):
    for bad in ("76.5437", "76.54", "7654.3750", "0.0000"):
        db.fails(_blk("S14", value=bad, client="Demo " + bad), "service_role", why="check")


@live
def test_the_database_and_the_worker_round_every_value_the_same_way(db, world):
    """A few hundred quantities and prices, ties included, must all be accepted: the worker's exact decimals agree with Postgres's round()."""
    import random
    rng = random.Random(7)
    cases = [(500, "1.00"), (1, "0.01"), (99_999_999_999, "9999999.99"), (12_345, "0.05"), (250, "2.00"), (3_333_333, "299.99")]
    cases += [(rng.randint(1, 50_000_000), f"{rng.uniform(0.05, 9_000):.2f}") for _ in range(300)]
    script = "".join(_blk("S15", day="2026-11-2" + str(i % 10), client=f"Demo {i}", qty=q, price=p) for i, (q, p) in enumerate(cases) if q * float(p) / 1e7 <= 100_000)
    db.ok(script, "service_role")
    assert db.count("public.block_deals where ticker = 'S15'") >= 300


@live
def test_block_deal_rows_must_be_well_formed(db, world):
    db.fails(_blk("S16", side="HOLD"), "service_role", why="check")
    db.fails(_blk("S16", side="buy"), "service_role", why="check")
    db.fails(_blk("S16", qty=0, price=None), "service_role", why="check")
    db.fails(_blk("S16", qty=100_000_000_001, price=None), "service_role", why="check")
    db.fails(_blk("S16", price="0.00", value="0.0000"), "service_role", why="check")
    db.fails(_blk("S16", client="x" * 161), "service_role", why="check")
    db.fails(_blk("S16", client=""), "service_role", why="check")
    db.fails(_blk("S16", digest="not-a-hash"), "service_role", why="check")
    db.fails(_blk("S16", digest="A" * 64), "service_role", why="check")
    db.fails(_blk("NOSUCH"), "service_role", why="foreign key")
    db.ok(_blk("S16", client=None), "service_role")          # a line with no client name is allowed


@live
def test_the_same_line_twice_is_one_row(db, world):
    db.ok(_blk("S17"), "service_role")
    db.fails(_blk("S17"), "service_role", why="unique")
    db.ok(_blk("S17").replace(";", " ").replace("values", "values") .rstrip() + " on conflict (source_hash) do nothing;", "service_role")
    assert db.count("public.block_deals where ticker = 'S17'") == 1


@live
def test_pruning_by_date_and_cascade_on_stock_delete(db, world):
    db.ok(_blk("S18", day="2026-01-05", client="Old A") + _blk("S18", day="2026-11-30", client="New A"), "service_role")
    db.fails("delete from public.block_deals where deal_on < '2026-06-01';", "authenticated", world["amy"], why="permission denied")
    db.ok("delete from public.block_deals where deal_on < '2026-06-01';", "service_role")
    assert db.count("public.block_deals where ticker = 'S18'") == 1
    db.ok("insert into public.stocks (ticker, exchange, name) values ('GONEBLK', 'NSE', 'Gone Block');")
    db.ok(_blk("GONEBLK"), "service_role")
    db.ok("delete from public.stocks where ticker = 'GONEBLK';")
    assert db.count("public.block_deals where ticker = 'GONEBLK'") == 0


@live
def test_a_full_retention_window_stays_inside_the_stated_size(db, world):
    """18,000 rows (100 lines a day for 180 days, several times what block windows usually give) with 40-character client names."""
    db.ok("""
      insert into public.block_deals (ticker, deal_on, client, side, quantity, price, value_cr, source_hash)
      select 'S' || lpad((1 + g % 60)::text, 2, '0'), date '2026-06-01' + (g / 100), 'Demo Investment Fund Number ' || lpad(g::text, 8, '0'),
             case when g % 2 = 0 then 'BUY' else 'SELL' end, 100000 + g, 250.55,
             round((100000 + g) * 250.55 / 10000000, 4), encode(sha256(('size' || g)::text::bytea), 'hex')
      from generate_series(1, 18000) g;""", "service_role")
    size = int(db.ok("select pg_total_relation_size('public.block_deals');").splitlines()[-1])
    db.ok("delete from public.block_deals where client like 'Demo Investment Fund Number %';", "service_role")
    assert size < 12 * 1024 * 1024, f"{size / 1048576:.1f} MB"
    assert size > 2 * 1024 * 1024, "the estimate is not wildly pessimistic either"


# ------------------------------------------------------------------------------------------ live: signals view ----

def _session_rows(n: int, vol=None, dlv=None) -> dict:
    """n consecutive calendar days ending 2026-11-30; volume 1000+10*i and delivery 30+0.5*i unless given."""
    import datetime as _d
    end = _d.date(2026, 11, 30)
    days = [end - _d.timedelta(days=n - 1 - i) for i in range(n)]
    v = vol if vol is not None else [1000 + 10 * i for i in range(n)]
    p = dlv if dlv is not None else [30 + 0.5 * i for i in range(n)]
    return {"d": [int(x.strftime("%Y%m%d")) for x in days], "v": v, "t": [0.5] * n, "n": [10] * n, "w": [100.0] * n, "q": [50] * n, "p": p}


def _sig(db, ticker, role="authenticated", uid=None):
    out = db.ok(f"select session_on, volume, avg_volume_20, delivery_pct, avg_delivery_20 from public.watchlist_signals where ticker = '{ticker}';", role, uid)
    return out.split("|") if out else None


@live
def test_signals_file_applies_twice_and_changes_nothing_else(db, world):
    before = (db.count("public.stocks"), db.count("public.stock_activity"))
    db.ok(SIG)
    db.ok(SIG)
    assert (db.count("public.stocks"), db.count("public.stock_activity")) == before


@live
def test_signals_view_is_visible_to_a_member_and_never_to_anon_and_cannot_be_written(db, world):
    db.ok(_act(_session_rows(25), "S40"), "service_role")
    assert db.count("public.watchlist_signals where ticker = 'S40'", "authenticated", world["amy"]) == 1
    db.fails("select count(*) from public.watchlist_signals;", "anon", why="permission denied")
    for stmt in ("insert into public.watchlist_signals (ticker) values ('S40');", "update public.watchlist_signals set volume = 1;", "delete from public.watchlist_signals;"):
        db.fails(stmt, "authenticated", world["amy"])
    assert db.ok("select coalesce('security_invoker=true' = any (reloptions), false) from pg_class where oid = 'public.watchlist_signals'::regclass;") == "t"
    assert db.ok("select has_table_privilege('anon', 'public.watchlist_signals', 'select'), has_table_privilege('authenticated', 'public.watchlist_signals', 'insert');") == "f|f"


@live
def test_signals_use_the_twenty_sessions_before_the_latest_and_not_the_latest(db, world):
    from decimal import Decimal
    rows = _session_rows(30)  # volumes 1000..1290, delivery 30.0..44.5
    db.ok(_act(rows, "S41"), "service_role")
    session_on, vol, avg_v, dlv, avg_d = _sig(db, "S41")
    prev_v = rows["v"][-21:-1]
    prev_d = rows["p"][-21:-1]
    assert session_on == "2026-11-30"
    assert Decimal(vol) == 1290 and Decimal(dlv) == Decimal("44.5")
    assert Decimal(avg_v) == Decimal(sum(prev_v)) / 20 == Decimal("1185")
    assert Decimal(avg_d) == Decimal(str(sum(prev_d))) / 20


@live
def test_signals_need_twenty_one_stored_sessions(db, world):
    db.ok(_act(_session_rows(20), "S42"), "service_role")
    assert db.count("public.watchlist_signals where ticker = 'S42'") == 0
    db.ok(_act(_session_rows(21), "S43"), "service_role")
    assert _sig(db, "S43")[0] == "2026-11-30"
    db.ok(_act(_session_rows(0), "S44"), "service_role")
    assert db.count("public.watchlist_signals where ticker = 'S44'") == 0


@live
def test_a_blank_figure_among_the_previous_twenty_gives_no_average_and_a_blank_latest_gives_no_figure(db, world):
    v = [1000 + 10 * i for i in range(25)]
    p = [30 + 0.5 * i for i in range(25)]
    v[10] = None            # one blank in the window of volume
    p[-1] = None            # no latest delivery figure
    db.ok(_act(_session_rows(25, v, p), "S45"), "service_role")
    session_on, vol, avg_v, dlv, avg_d = _sig(db, "S45")
    assert (session_on, vol) == ("2026-11-30", "1240")
    assert avg_v == "", "never an average of 19 figures"
    assert dlv == ""
    assert avg_d != "", "the delivery window itself is complete"


@live
def test_odd_stored_values_become_null_and_never_raise_an_error(db, world):
    v = [1000 + 10 * i for i in range(25)]
    p = [30 + 0.5 * i for i in range(25)]
    v[-1] = "lots"          # not a number
    p[-1] = 140             # delivery above 100 per cent
    p[5] = -3               # impossible earlier delivery: the average is withheld
    v[10] = -50             # an impossible earlier volume: the volume average is withheld too
    db.ok(_act(_session_rows(25, v, p), "S46"), "service_role")
    session_on, vol, avg_v, dlv, avg_d = _sig(db, "S46")
    assert vol == "" and dlv == "" and avg_d == "" and avg_v == ""
    v2 = [1000 + 10 * i for i in range(25)]
    v2[-1] = -5
    db.ok(_act(_session_rows(25, v2), "S47"), "service_role")
    assert _sig(db, "S47")[1] == ""
    bad_date = _session_rows(25)
    bad_date["d"][-1] = "soon"
    db.ok(_act(bad_date, "S48"), "service_role")
    assert _sig(db, "S48")[0] == ""
    # nested or object-valued cells do not break the view either
    weird = _session_rows(25)
    weird["v"][-1] = {"a": 1}
    weird["p"][-2] = [1, 2]
    db.ok(_act(weird, "S49"), "service_role")
    assert _sig(db, "S49")[1] == ""
    assert db.count("public.watchlist_signals") >= 4


@live
def test_the_view_gives_the_same_numbers_as_the_page_engine(db, world):
    """The page's own end-of-day summary (radar/watchlist_facts.js) and this view must agree on the same stored sessions."""
    import json as _j
    import subprocess as sp
    rows = _session_rows(40, [1000 + (i * 37) % 400 for i in range(40)], [20 + (i * 7) % 30 + 0.25 for i in range(40)])
    db.ok(_act(rows, "S51"), "service_role")
    session_on, vol, avg_v, dlv, avg_d = _sig(db, "S51")
    node = shutil.which("node") or "/opt/node22/bin/node"
    if not os.path.exists(node):
        pytest.skip("no node to run the page engine")
    engine = Path(__file__).resolve().parent.parent / "radar" / "watchlist_facts.js"
    prog = ("const F = require(process.argv[1]); const rows = JSON.parse(process.argv[2]);"
            "console.log(JSON.stringify(F.summary(rows)));")
    page_rows = [{"day": d, "v": v, "p": p} for d, v, p in zip(rows["d"], rows["v"], rows["p"])]
    r = sp.run([node, "-e", prog, str(engine), _j.dumps(page_rows)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = _j.loads(r.stdout)
    from decimal import Decimal
    assert out["day"] == 20261130
    assert abs(out["v"] - float(vol)) < 1e-9
    assert abs(out["avgV"] - float(Decimal(avg_v))) < 1e-6
    assert abs(out["p"] - float(dlv)) < 1e-9
    assert abs(out["avgP"] - float(Decimal(avg_d))) < 1e-6
