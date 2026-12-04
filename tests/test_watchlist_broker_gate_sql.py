"""The data gate and the broker-quote columns (sql/watchlist_broker_and_gate.sql), tried on a real throwaway PostgreSQL.

The static tests read the SQL text and run everywhere. The live tests (skipped, not failed, on a machine without PostgreSQL) apply the
schema, the other watchlist files and then this one, and try to break it as each kind of user: a member, anon and the workers.
Every person, company and number is invented."""
from __future__ import annotations

import json
import re
import uuid

import pytest

from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401  (fixtures: db, world)

GATE_PATH = SQL_PATH.with_name("watchlist_broker_and_gate.sql")
GATE = GATE_PATH.read_text(encoding="utf-8")
GCODE_ = _code(GATE)
CAL = SQL_PATH.with_name("watchlist_callouts.sql").read_text(encoding="utf-8")
MA = SQL_PATH.with_name("watchlist_multi_asset.sql").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------------- static ----

def test_the_file_is_idempotent_by_construction():
    for m in re.finditer(r"create (table|index|unique index)(?! if not exists)", GCODE_):
        raise AssertionError("not idempotent: " + GCODE_[m.start():m.start() + 60])
    for name in re.findall(r"add constraint (\w+)", GCODE_):
        assert f"drop constraint if exists {name};" in GCODE_, name
    for m in re.finditer(r"add column (?!if not exists)", GCODE_):
        raise AssertionError("column added without if not exists: " + GCODE_[m.start():m.start() + 50])
    for pol, table in re.findall(r"create policy (\w+) on (public\.\w+)", GCODE_):
        assert f"drop policy if exists {pol} on {table};" in GCODE_, pol
    for trg in re.findall(r"create trigger (\w+)", GCODE_):
        assert f"drop trigger if exists {trg} on" in GCODE_, trg
    assert not re.search(r"\b(drop table|drop column|truncate|delete from|update public\.)", GCODE_), "no destructive statement"


def test_the_snapshot_table_is_closed_to_anon_read_only_for_members_and_written_by_the_workers():
    assert "alter table public.dashboard_snapshots enable row level security" in GCODE_
    assert "create policy dashboard_snapshots_read on public.dashboard_snapshots for select to authenticated using (true)" in GCODE_
    assert not re.search(r"create policy \w+ on public\.dashboard_snapshots for (insert|update|delete|all)", GCODE_)
    assert "revoke all on public.dashboard_snapshots from public, anon, authenticated" in GCODE_
    assert "grant select on public.dashboard_snapshots to authenticated" in GCODE_
    assert "grant select, insert, update, delete on public.dashboard_snapshots to service_role" in GCODE_
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", GCODE_.replace("revoke", "")), "nothing is granted to anon"
    assert not re.search(r"grant [^;]*(insert|update|delete)[^;]* to authenticated", GCODE_)


def test_the_one_function_pins_its_search_path_and_nobody_can_call_it():
    bodies = re.findall(r"create or replace function public\.(\w+)\(.*?\$\$;", GCODE_)
    assert bodies == ["dashboard_snapshots_touch"]
    for body in re.findall(r"create or replace function .*?\$\$;", GCODE_):
        assert "set search_path = ''" in body
        assert "security definer" not in body
    assert "revoke all on function public.dashboard_snapshots_touch() from public, anon, authenticated" in GCODE_


def test_the_new_stock_columns_and_the_widened_quote_source():
    for col, typ in (("bse_symbol", "text"), ("upstox_key", "text"), ("upper_circuit", "numeric(14, 2)"),
                     ("lower_circuit", "numeric(14, 2)"), ("vwap", "numeric(14, 2)"), ("isin", "text")):
        assert f"alter table public.stocks add column if not exists {col} {typ}" in GCODE_, col
    assert "create index if not exists stocks_isin_idx on public.stocks (isin)" in GCODE_
    assert "create index if not exists stocks_upstox_key_idx on public.stocks (upstox_key)" in GCODE_
    assert "check (quote_source is null or quote_source in ('upstox', 'yahoo', 'bhavcopy', 'screener'))" in GCODE_


def test_no_secret_or_key_in_the_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", GATE)


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def gate(db, world):  # noqa: F811
    """The earlier files this one builds on, then this one."""
    db.ok(CAL)
    db.ok(MA)
    db.ok(GATE)
    return world


BUNDLE = {"companies": [{"n": "Demo Alpha Limited"}], "sectors": [], "market": {"asof": "2026-12-04"}, "ipos": [], "listings": [],
          "flows": {}, "bankers": [], "health": {}, "whatsapp": {}}


def snap(sid="latest", payload=BUNDLE) -> str:
    return "'%s', '%s'::jsonb" % (sid, json.dumps(payload).replace("'", "''"))


@live
def test_the_file_applies_twice_and_changes_no_row(db, gate):
    before = db.ok("select count(*) from public.stocks;")
    db.ok(GATE)
    db.ok(GATE)
    assert db.ok("select count(*) from public.stocks;") == before


@live
def test_the_workers_write_the_bundle_and_replace_it_in_place(db, gate):
    db.ok(f"insert into public.dashboard_snapshots (id, payload) values ({snap()}) on conflict (id) do update set payload = excluded.payload;", "service_role")
    first = db.ok("select updated_at from public.dashboard_snapshots where id = 'latest';")
    db.ok("select pg_sleep(0.05);")
    db.ok(f"insert into public.dashboard_snapshots (id, payload) values ({snap(payload={**BUNDLE, 'market': {'asof': '2026-12-05'}})}) "
          "on conflict (id) do update set payload = excluded.payload;", "service_role")
    assert db.count("public.dashboard_snapshots where id = 'latest'") == 1, "one active row, replaced in place"
    assert db.ok("select payload -> 'market' ->> 'asof' from public.dashboard_snapshots where id = 'latest';") == "2026-12-05"
    assert db.ok("select updated_at from public.dashboard_snapshots where id = 'latest';") != first, "the database stamps the time"


@live
def test_the_database_stamps_the_time_even_when_a_worker_sends_its_own(db, gate):
    db.ok(f"update public.dashboard_snapshots set updated_at = '2001-01-01T00:00:00Z' where id = 'latest';", "service_role")
    assert db.ok("select updated_at > now() - interval '1 minute' from public.dashboard_snapshots where id = 'latest';") == "t"


@live
def test_a_signed_in_member_reads_the_bundle_and_cannot_change_it(db, gate):
    amy = gate["amy"]
    assert db.count("public.dashboard_snapshots", "authenticated", amy) >= 1
    assert db.ok("select payload -> 'companies' -> 0 ->> 'n' from public.dashboard_snapshots where id = 'latest';", "authenticated", amy) == "Demo Alpha Limited"
    db.fails(f"insert into public.dashboard_snapshots (id, payload) values ({snap('bankers_history')});", "authenticated", amy, why="permission denied")
    db.fails("update public.dashboard_snapshots set payload = '{}'::jsonb where id = 'latest';", "authenticated", amy, why="permission denied")
    db.fails("delete from public.dashboard_snapshots where id = 'latest';", "authenticated", amy, why="permission denied")


@live
def test_anon_gets_nothing_not_a_row_and_not_the_table(db, gate):
    db.fails("select count(*) from public.dashboard_snapshots;", "anon", why="permission denied")
    db.fails(f"insert into public.dashboard_snapshots (id, payload) values ({snap('bankers_history')});", "anon", why="permission denied")
    db.fails("update public.dashboard_snapshots set payload = '{}'::jsonb;", "anon", why="permission denied")
    db.fails("delete from public.dashboard_snapshots;", "anon", why="permission denied")


@live
def test_row_level_security_alone_also_shows_anon_zero_rows(db, gate):
    """Even if somebody granted SELECT to anon by mistake, RLS has no policy for anon, so it would still see no rows."""
    db.ok("grant select on public.dashboard_snapshots to anon;")
    try:
        assert db.count("public.dashboard_snapshots", "anon") == 0
    finally:
        db.ok("revoke all on public.dashboard_snapshots from anon;")
    db.fails("select count(*) from public.dashboard_snapshots;", "anon", why="permission denied")


@live
def test_only_the_two_known_rows_and_only_objects_and_not_huge_ones(db, gate):
    db.fails(f"insert into public.dashboard_snapshots (id, payload) values ({snap('other')});", "service_role", why="dashboard_snapshots_id_check")
    db.fails("insert into public.dashboard_snapshots (id, payload) values ('bankers_history', '[1,2]'::jsonb);", "service_role", why="dashboard_snapshots_payload_check")
    db.fails("insert into public.dashboard_snapshots (id, payload) values ('bankers_history', 'null'::jsonb);", "service_role")
    db.fails("insert into public.dashboard_snapshots (id, payload) values ('bankers_history', jsonb_build_object('x', repeat(md5(random()::text), 150000)));",
             "service_role", why="dashboard_snapshots_payload_check")
    db.ok(f"insert into public.dashboard_snapshots (id, payload) values ({snap('bankers_history', {'rows': []})}) on conflict (id) do update set payload = excluded.payload;", "service_role")
    assert db.count("public.dashboard_snapshots") == 2


@live
def test_a_half_megabyte_bundle_fits_and_stays_one_row(db, gate):
    big = {**BUNDLE, "companies": [{"n": f"Demo Company {i:04d} Limited", "t": "x" * 60, "v": i} for i in range(4500)]}
    size = len(json.dumps(big))
    assert 400_000 < size < 700_000, size
    db.ok(f"insert into public.dashboard_snapshots (id, payload) values ({snap(payload=big)}) on conflict (id) do update set payload = excluded.payload;", "service_role")
    assert db.count("public.dashboard_snapshots where id = 'latest'") == 1
    assert int(db.ok("select pg_column_size(payload) from public.dashboard_snapshots where id = 'latest';")) < 700_000


@live
def test_nobody_can_call_the_trigger_function(db, gate):
    for role in ("anon", "authenticated"):
        db.fails("select public.dashboard_snapshots_touch();", role, uid=gate["amy"] if role == "authenticated" else None, why="permission denied")


# ---------------------------------------------------------------------------------------------- the stocks columns ----

@live
def test_the_new_columns_exist_with_the_right_types(db, gate):
    got = dict(r.split("|") for r in db.ok(
        "select column_name, data_type || coalesce('(' || numeric_precision || ',' || numeric_scale || ')', '') "
        "from information_schema.columns where table_schema = 'public' and table_name = 'stocks' "
        "and column_name in ('isin','bse_symbol','upstox_key','upper_circuit','lower_circuit','vwap');").splitlines())
    assert got == {"isin": "text", "bse_symbol": "text", "upstox_key": "text",
                   "upper_circuit": "numeric(14,2)", "lower_circuit": "numeric(14,2)", "vwap": "numeric(14,2)"}


@live
def test_isin_and_upstox_key_are_indexed(db, gate):
    idx = db.ok("select indexname from pg_indexes where schemaname = 'public' and tablename = 'stocks' and indexname in ('stocks_isin_idx', 'stocks_upstox_key_idx') order by 1;")
    assert idx.split() == ["stocks_isin_idx", "stocks_upstox_key_idx"]


@live
def test_a_worker_stores_a_live_broker_quote_with_the_real_band(db, gate):
    db.ok("""
      update public.stocks set isin = 'INE000A01010', bse_symbol = 'DEMOA', upstox_key = 'NSE_EQ|INE000A01010',
             ltp = 76.59, prev_close = 75.80, day_open = 76.10, day_high = 77.25, day_low = 75.95, volume = 24123697,
             vwap = 76.42, upper_circuit = 90.96, lower_circuit = 60.64, quote_source = 'upstox', quote_asof = now()
       where ticker = 'S01';""", "service_role")
    assert db.ok("select quote_source || ':' || vwap || ':' || upper_circuit || ':' || lower_circuit from public.stocks where ticker = 'S01';") == "upstox:76.42:90.96:60.64"


@live
def test_the_four_quote_sources_are_accepted_and_nothing_else(db, gate):
    for src in ("upstox", "yahoo", "bhavcopy", "screener"):
        db.ok(f"update public.stocks set quote_source = '{src}' where ticker = 'S02';", "service_role")
    db.ok("update public.stocks set quote_source = null where ticker = 'S02';", "service_role")
    db.fails("update public.stocks set quote_source = 'nse' where ticker = 'S02';", "service_role", why="stocks_quote_source_check")
    db.fails("update public.stocks set quote_source = 'UPSTOX' where ticker = 'S02';", "service_role", why="stocks_quote_source_check")


@live
def test_the_band_must_be_sensible(db, gate):
    db.fails("update public.stocks set upper_circuit = 50, lower_circuit = 60 where ticker = 'S03';", "service_role", why="stocks_circuit_check")
    db.fails("update public.stocks set upper_circuit = -1 where ticker = 'S03';", "service_role", why="stocks_circuit_check")
    db.fails("update public.stocks set lower_circuit = -1 where ticker = 'S03';", "service_role", why="stocks_circuit_check")
    db.fails("update public.stocks set vwap = -0.01 where ticker = 'S03';", "service_role", why="stocks_vwap_check")
    db.ok("update public.stocks set upper_circuit = 60, lower_circuit = 60 where ticker = 'S03';", "service_role")
    db.ok("update public.stocks set upper_circuit = null, lower_circuit = null where ticker = 'S03';", "service_role")
    db.ok("update public.stocks set upper_circuit = 55.5 where ticker = 'S03';", "service_role")  # one side alone is fine
    db.ok("update public.stocks set upper_circuit = null where ticker = 'S03';", "service_role")


@live
def test_key_and_symbol_shapes(db, gate):
    for key in ("NSE_EQ|INE848E01016", "BSE_EQ|INE002A01018", "NSE_INDEX|Nifty 50", "NSE_INDEX|India VIX", "BSE_INDEX|SENSEX", "MCX_FO|472789"):
        db.ok(f"update public.stocks set upstox_key = '{key}' where ticker = 'S04';", "service_role")
    for key in ("nse_eq|INE848E01016", "NSE_EQ|", "INE848E01016", "NSE_EQ|a;drop table x", "NSE_EQ|" + "A" * 60):
        db.fails(f"update public.stocks set upstox_key = '{key}' where ticker = 'S04';", "service_role", why="stocks_upstox_key_check")
    db.ok("update public.stocks set bse_symbol = 'M&M' where ticker = 'S04';", "service_role")
    db.fails("update public.stocks set bse_symbol = '' where ticker = 'S04';", "service_role", why="stocks_bse_symbol_check")
    db.fails("update public.stocks set bse_symbol = repeat('A', 41) where ticker = 'S04';", "service_role", why="stocks_bse_symbol_check")
    db.ok("update public.stocks set upstox_key = null, bse_symbol = null where ticker = 'S04';", "service_role")


@live
def test_the_isin_rule_that_was_already_there_still_holds(db, gate):
    db.fails("update public.stocks set isin = 'abc' where ticker = 'S05';", "service_role", why="stocks_isin_check")
    db.ok("update public.stocks set isin = 'INE999Z01019' where ticker = 'S05';", "service_role")
    db.ok("update public.stocks set isin = null where ticker = 'S05';", "service_role")


@live
def test_a_bse_only_sme_row_can_be_seeded_with_its_identifiers(db, gate):
    db.ok("""
      insert into public.stocks (ticker, exchange, segment, name, board, isin, bse_code, bse_symbol, upstox_key)
      values ('544877', 'BSE', 'B', 'Demo Sme Only Limited', 'SME', 'INE0DEM01015', '544877', 'DEMOSME', 'BSE_EQ|INE0DEM01015')
      on conflict (ticker) do nothing;""", "service_role")
    assert db.ok("select board || ':' || exchange || ':' || upstox_key from public.stocks where ticker = '544877';") == "SME:BSE:BSE_EQ|INE0DEM01015"


@live
def test_members_still_read_every_stock_column_and_write_none(db, gate):
    amy = gate["amy"]
    assert db.ok("select quote_source from public.stocks where ticker = 'S01';", "authenticated", amy) == "upstox"
    assert db.ok("select upper_circuit from public.stocks where ticker = 'S01';", "authenticated", amy) == "90.96"
    db.fails("update public.stocks set upper_circuit = 1 where ticker = 'S01';", "authenticated", amy, why="permission denied")
    db.fails("update public.stocks set upstox_key = 'NSE_EQ|X' where ticker = 'S01';", "authenticated", amy, why="permission denied")
    db.fails("select count(*) from public.stocks;", "anon", why="permission denied")


@live
def test_the_earlier_stock_rules_still_hold_after_this_file(db, gate):
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('540000', 'NSE', 'M', 'Six digits on NSE');", why="stocks_bse_ticker")
    db.fails("insert into public.stocks (ticker, exchange, segment, name) values ('IDX-FAKE', 'NSE', 'M', 'Fake');", why="stocks_asset_shape")
    assert db.count("public.stocks where asset_class <> 'EQUITY'") == 28


@live
def test_a_member_adding_a_company_the_universe_already_seeded_gets_that_row_back(db, gate):
    """The universe sync seeds every BSE company, so a member who types a scrip code (or a dual-listed company's BSE code) is handed the
    row that exists: nothing is added, and the 20-a-day allowance is not touched."""
    amy = gate["amy"]
    db.ok("""
      insert into public.stocks (ticker, exchange, segment, name, bse_code, isin, upstox_key, bse_symbol)
      values ('544877', 'BSE', 'B', 'Demo Sme Only Limited', '544877', 'INE0DEM01015', 'BSE_EQ|INE0DEM01015', 'DEMOSME')
      on conflict (ticker) do nothing;
      update public.stocks set bse_code = '540001', bse_symbol = 'DEMODUAL', isin = 'INE0DUA01019', upstox_key = 'NSE_EQ|INE0DUA01019'
       where ticker = 'S02';""", "service_role")
    used = db.ok("select count(*) from public.stock_add_log;")
    assert db.ok("select public.add_bse_stock('544877');", "authenticated", amy) == "544877"
    assert db.ok("select public.add_bse_stock('540001', 'Whatever');", "authenticated", amy) == "S02", "a BSE code an NSE row carries gives the NSE row"
    assert db.ok("select count(*) from public.stock_add_log;") == used
    assert db.count("public.stocks where bse_code = '540001'") == 1
