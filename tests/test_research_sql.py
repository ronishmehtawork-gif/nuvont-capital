"""The Research Desk database file (sql/research_desk.sql), checked as text and then tried on a real throwaway PostgreSQL.

Static tests read the SQL and run everywhere. Live tests (skipped, not failed, with no local Postgres) apply the watchlist schema this file
leans on (is_admin), a stand-in for Supabase Storage, then the Research Desk file twice, and try to break it as each kind of user:
signed-out (anon), a member, a desk admin and the workers. Every person and number here is invented except the VINIR seed, which is the
flagship dossier the file ships."""
from __future__ import annotations

import json
import re
import uuid

import pytest

from radar import research_pack, research_seed
from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401  (fixtures: db, world)

RD_PATH = SQL_PATH.with_name("research_desk.sql")
RD = RD_PATH.read_text(encoding="utf-8")
RCODE = _code(RD.split("-- BEGIN SEED")[0])     # the schema, without the big seed literal
VINIR = json.loads((research_seed.ROOT / "data" / "research" / "vinir-engineering-limited.json").read_text(encoding="utf-8"))

STORAGE_SHIM = """
create schema if not exists storage;
create table if not exists storage.buckets (id text primary key, name text not null, public boolean default false,
  file_size_limit bigint, allowed_mime_types text[], created_at timestamptz default now());
create table if not exists storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text references storage.buckets(id),
  name text, owner uuid, metadata jsonb);
alter table storage.objects enable row level security;
grant usage on schema storage to anon, authenticated, service_role;
grant all on storage.buckets, storage.objects to anon, authenticated, service_role;
"""


# ---------------------------------------------------------------------------------------------------- static ----

def test_the_table_has_row_level_security_and_one_policy_per_action():
    assert "create table if not exists public.research_dossiers" in RCODE
    assert "alter table public.research_dossiers enable row level security" in RCODE
    pols = re.findall(r"create policy (\w+) on public\.research_dossiers for (\w+) to (\w+)", RCODE)
    assert sorted((a, b) for _, a, b in pols) == [("delete", "authenticated"), ("insert", "authenticated"), ("select", "authenticated"), ("update", "authenticated")]
    assert "create policy rd_read on public.research_dossiers for select to authenticated using (true)" in RCODE
    for name in ("rd_add", "rd_edit", "rd_del"):
        body = re.search(rf"create policy {name} on [^;]*;", RCODE).group(0)
        assert "(select public.is_admin())" in body, name


def test_nothing_is_granted_to_anon_and_members_cannot_write_bookkeeping_columns():
    assert "revoke all on public.research_dossiers from anon, authenticated" in RCODE
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", RCODE.replace("revoke", ""))
    ins = re.search(r"grant insert \(([^)]*)\) on public\.research_dossiers to authenticated", RCODE).group(1)
    upd = re.search(r"grant update \(([^)]*)\) on public\.research_dossiers to authenticated", RCODE).group(1)
    for col in ("published_by", "created_at", "updated_at", "seed_version"):
        assert col not in ins and col not in upd, col
    assert "slug" in ins and "slug" not in upd, "a slug is chosen once and never edited"


def test_every_json_column_is_size_capped_and_raw_pdfs_cannot_be_stored():
    for col in ("research", "financials", "peers", "valuation", "source"):
        assert re.search(rf"{col} jsonb not null default [^,]* check \(jsonb_typeof\({col}\) = '\w+' and pg_column_size\({col}\) <= \d+\)", RCODE), col
    assert "file_size_limit = 2097152" in RCODE and "public = false" in RCODE
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in RCODE and "pdf" not in RCODE.replace("raw pdfs", "")


def test_idempotent_by_construction():
    for m in re.finditer(r"create (table|index|unique index)(?! if not exists)", RCODE):
        raise AssertionError("not idempotent: " + RCODE[m.start():m.start() + 60])
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", RCODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in RCODE, pol
    for pol in re.findall(r"execute 'create policy (\w+) on storage\.objects", RCODE):
        assert f"execute 'drop policy if exists {pol} on storage.objects'" in RCODE, pol
    assert "drop trigger if exists research_dossiers_guard on public.research_dossiers" in RCODE
    assert not re.search(r"\b(drop table|drop column|truncate|delete from)", RCODE)


def test_the_trigger_function_pins_its_search_path_and_nobody_can_call_it():
    body = re.search(r"create or replace function public\.research_dossiers_guard\(\).*?\$\$;", RCODE).group(0)
    assert "set search_path = ''" in body and "security definer" not in body
    assert "revoke all on function public.research_dossiers_guard() from public, anon, authenticated" in RCODE


def test_the_seed_block_is_up_to_date_with_the_json_and_never_overwrites_an_admins_edit():
    assert research_seed.main(["--check"]) == 0, "run python -m radar.research_seed"
    seed = RD.split("-- BEGIN SEED vinir-engineering-limited")[1]
    assert "on conflict (slug) do update set" in seed
    assert "where public.research_dossiers.seed_version is distinct from excluded.seed_version" in seed
    assert research_seed.pack_hash(VINIR)[:12] in seed


def test_the_seed_dossier_earns_its_tier_and_is_neutral():
    assert research_pack.validate(VINIR) == []
    assert research_pack.classify(VINIR) == ("COMPLETE_DOSSIER", [])
    text = json.dumps(VINIR).lower()
    for word in ("subscribe", "avoid", "undervalued", "overvalued", "target price", "buy rating", "recommend"):
        assert word not in text, word


def test_no_secret_or_key_in_the_file():
    assert not re.search(r"sb_(secret|publishable)_[A-Za-z0-9_-]{16,}|eyJ[A-Za-z0-9_-]{10,}", RD)


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def rd(db, world):  # noqa: F811
    db.ok(STORAGE_SHIM)
    db.ok(RD)
    return world


def _dossier(slug="demo-co", tier="DRHP_DISSECTION", extra="") -> str:
    return (f"insert into public.research_dossiers (slug, name, stage, dossier_tier{extra}) "
            f"values ('{slug}', 'Demo Company Limited', 'DRHP', '{tier}'{'' if not extra else ''});")


@live
def test_the_file_applies_twice_and_seeds_vinir_once(db, rd):
    db.ok(RD)
    assert db.count("public.research_dossiers where slug = 'vinir-engineering-limited'") == 1
    row = db.ok("select dossier_tier, stage, jsonb_array_length(research->'blocks'), jsonb_array_length(peers), "
                "jsonb_array_length(financials->'pl') > 0 and jsonb_array_length(financials->'bs') > 0 and jsonb_array_length(financials->'cf') > 0 "
                "from public.research_dossiers where slug = 'vinir-engineering-limited';")
    assert row == "COMPLETE_DOSSIER|DRHP|18|7|t"
    names = db.ok("select string_agg(p->>'name', ',' order by p->>'name') from public.research_dossiers, jsonb_array_elements(peers) p "
                  "where slug = 'vinir-engineering-limited';")
    assert names == "Azad Engineering,Balu Forge,Bharat Forge,Happy Forgings,MM Forgings,MTAR Technologies,Ramkrishna Forgings"


@live
def test_a_rerun_keeps_an_admins_later_edit(db, rd):
    db.ok("update public.research_dossiers set sector = 'Edited by an admin' where slug = 'vinir-engineering-limited';", "authenticated", rd["root"])
    db.ok(RD)
    assert db.ok("select sector from public.research_dossiers where slug = 'vinir-engineering-limited';") == "Edited by an admin"
    db.ok("update public.research_dossiers set seed_version = 'older' where slug = 'vinir-engineering-limited';")
    db.ok(RD)
    assert db.ok("select sector from public.research_dossiers where slug = 'vinir-engineering-limited';").startswith("Industrial Products")


@live
def test_signed_out_visitors_can_do_nothing(db, rd):
    db.fails("select count(*) from public.research_dossiers;", "anon", why="permission denied")
    db.fails(_dossier("anon-co"), "anon", why="permission denied")
    db.fails("delete from public.research_dossiers;", "anon", why="permission denied")


@live
def test_a_member_reads_everything_and_writes_nothing(db, rd):
    amy = rd["amy"]
    assert db.count("public.research_dossiers", "authenticated", amy) >= 1
    db.fails(_dossier("amy-co"), "authenticated", amy, why="row-level security")
    assert db.ok("with u as (update public.research_dossiers set name = 'Hacked' returning 1) select count(*) from u;", "authenticated", amy) == "0"
    assert db.ok("with d as (delete from public.research_dossiers returning 1) select count(*) from d;", "authenticated", amy) == "0"
    assert db.ok("select name from public.research_dossiers where slug = 'vinir-engineering-limited';") == "VINIR Engineering Limited"
    assert db.ok("select public.is_admin();", "authenticated", amy) == "f"


@live
def test_an_admin_publishes_updates_and_removes_a_dossier(db, rd):
    root = rd["root"]
    db.ok(_dossier("admin-co"), "authenticated", root)
    assert db.ok("select published_by = '%s' from public.research_dossiers where slug = 'admin-co';" % root) == "t", "the trigger stamps the publisher"
    db.ok("update public.research_dossiers set name = 'Admin Co Limited', sector = 'Demo' where slug = 'admin-co';", "authenticated", root)
    assert db.ok("select name from public.research_dossiers where slug = 'admin-co';") == "Admin Co Limited"
    db.ok("insert into public.research_dossiers (slug, name, stage) values ('admin-co', 'Again', 'DRHP') "
          "on conflict (slug) do update set name = excluded.name;", "authenticated", root)
    assert db.ok("select name from public.research_dossiers where slug = 'admin-co';") == "Again", "the uploader's upsert works"
    db.ok("delete from public.research_dossiers where slug = 'admin-co';", "authenticated", root)
    assert db.count("public.research_dossiers where slug = 'admin-co'") == 0


@live
def test_an_admin_cannot_spoof_the_bookkeeping_columns_or_rename_a_slug(db, rd):
    root = rd["root"]
    db.fails("insert into public.research_dossiers (slug, name, stage, published_by) values ('spoof', 'S', 'DRHP', gen_random_uuid());",
             "authenticated", root, why="permission denied")
    db.fails("update public.research_dossiers set slug = 'renamed' where slug = 'vinir-engineering-limited';", "authenticated", root, why="permission denied")
    db.fails("update public.research_dossiers set updated_at = '2000-01-01' where slug = 'vinir-engineering-limited';", "authenticated", root, why="permission denied")


@live
def test_a_thin_pack_cannot_be_labelled_a_complete_dossier(db, rd):
    err = db.fails(_dossier("thin-co", "COMPLETE_DOSSIER"), "authenticated", rd["root"], why="complete dossier needs")
    assert "profit and loss" in err
    db.ok(_dossier("thin-co", "DRHP_DISSECTION"), "authenticated", rd["root"])
    db.fails("update public.research_dossiers set dossier_tier = 'COMPLETE_DOSSIER' where slug = 'thin-co';", "authenticated", rd["root"], why="complete dossier needs")
    db.ok("delete from public.research_dossiers where slug = 'thin-co';", "authenticated", rd["root"])


@live
def test_bad_slugs_tiers_tickers_and_oversized_json_are_refused(db, rd):
    root = rd["root"]
    for slug in ("Bad Slug", "UPPER", "-lead", "trail-", "a--b", "x" * 81):
        db.fails(f"insert into public.research_dossiers (slug, name, stage) values ('{slug}', 'N', 'DRHP');", "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage, dossier_tier) values ('t1', 'N', 'DRHP', 'FULL_ANALYST_MODEL');", "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage, ticker) values ('t2', 'N', 'LISTED', 'bad ticker!');", "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage) values ('t3', 'N', 'LATER');", "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage, research) values ('t4', 'N', 'DRHP', jsonb_build_object('x', repeat(md5(random()::text), 20000)));",
             "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage, peers) values ('t5', 'N', 'DRHP', '{}'::jsonb);", "authenticated", root, why="check constraint")
    db.fails("insert into public.research_dossiers (slug, name, stage, model_path) values ('t6', 'N', 'DRHP', 'a.pdf');", "authenticated", root, why="check constraint")


@live
def test_the_workers_role_can_upsert_past_row_level_security(db, rd):
    db.ok("insert into public.research_dossiers (slug, name, stage, dossier_tier, source_hash) values ('worker-co', 'Worker Co', 'RHP', 'DRHP_DISSECTION', repeat('a', 64)) "
          "on conflict (slug) do update set name = excluded.name;", "service_role")
    assert db.ok("select published_by is null from public.research_dossiers where slug = 'worker-co';") == "t"
    db.ok("delete from public.research_dossiers where slug = 'worker-co';", "service_role")


@live
def test_the_model_bucket_is_private_small_and_xlsx_only(db, rd):
    row = db.ok("select public, file_size_limit, allowed_mime_types from storage.buckets where id = 'research-models';")
    assert row.startswith("f|2097152|{application/vnd.openxmlformats-officedocument.spreadsheetml.sheet}"), row


@live
def test_who_can_touch_a_model_file(db, rd):
    root, amy = rd["root"], rd["amy"]
    ins = "insert into storage.objects (bucket_id, name) values ('research-models', '%s');"
    db.fails(ins % "demo.xlsx", "anon", why="row-level security")      # Supabase grants anon on storage.objects; the policies are what stop it
    assert db.count("storage.objects where bucket_id = 'research-models'", "anon") == 0, "signed-out visitors see no model"
    db.fails(ins % "demo.xlsx", "authenticated", amy, why="row-level security")
    db.ok(ins % "demo.xlsx", "authenticated", root)
    db.fails(ins % "demo.pdf", "authenticated", root, why="row-level security")
    db.fails(ins % "Demo File.xlsx", "authenticated", root, why="row-level security")
    db.fails("insert into storage.objects (bucket_id, name) values ('other-bucket', 'x.xlsx');", "authenticated", root, why="")
    assert db.count("storage.objects where bucket_id = 'research-models'", "authenticated", amy) == 1, "a member can see the model"
    assert db.count("storage.objects where bucket_id = 'research-models'", "authenticated", amy) >= 1
    assert db.ok("with d as (delete from storage.objects where name = 'demo.xlsx' returning 1) select count(*) from d;", "authenticated", amy) == "0"
    assert db.ok("with d as (delete from storage.objects where name = 'demo.xlsx' returning 1) select count(*) from d;", "authenticated", root) == "1"


@live
def test_the_whole_research_row_is_small(db, rd):
    size = int(db.ok("select pg_column_size(r.*) from public.research_dossiers r where slug = 'vinir-engineering-limited';"))
    assert size < 120_000, f"one complete dossier should stay well under 120 KB, got {size}"
