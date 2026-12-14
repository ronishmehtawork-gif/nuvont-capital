"""The Research Desk pictures table (sql/research_images.sql), checked as text and then tried on a real throwaway PostgreSQL.
Static tests run everywhere; live tests (skipped, not failed, with no local Postgres) try to break it as a signed-out visitor, a member, a desk admin and the workers."""
from __future__ import annotations

import re

import pytest

from test_research_sql import RD, STORAGE_SHIM  # noqa: F401
from test_watchlist_sql import SQL_PATH, _code, db, live, world  # noqa: F401

RI_PATH = SQL_PATH.with_name("research_images.sql")
RI = RI_PATH.read_text(encoding="utf-8")
CODE = _code(RI)
GOOD = "A" * 400


# ---------------------------------------------------------------------------------------------------- static ----

def test_row_level_security_is_on_and_each_action_has_one_policy():
    assert "alter table public.research_images enable row level security" in CODE
    pols = re.findall(r"create policy (\w+) on public\.research_images for (\w+) to (\w+)", CODE)
    assert sorted(a for _, a, _b in pols) == ["delete", "insert", "select", "update"] and all(b == "authenticated" for _, _a, b in pols)
    assert "create policy ri_read on public.research_images for select to authenticated using (true)" in CODE
    for name in ("ri_add", "ri_edit", "ri_del"):
        assert "(select public.is_admin())" in re.search(rf"create policy {name} on [^;]*;", CODE).group(0), name


def test_nothing_is_granted_to_anon_and_the_slug_is_chosen_once():
    assert "revoke all on public.research_images from anon, authenticated" in CODE
    assert not re.search(r"grant [^;]* to [^;]*\banon\b", CODE.replace("revoke", ""))
    ins = re.search(r"grant insert \(([^)]*)\) on public\.research_images to authenticated", CODE).group(1)
    upd = re.search(r"grant update \(([^)]*)\) on public\.research_images to authenticated", CODE).group(1)
    assert "slug" in ins and "idx" in ins and "slug" not in upd and "idx" not in upd and "created_at" not in ins + upd


def test_a_picture_is_a_small_jpeg_in_base64_and_nothing_else():
    assert "mime = 'image/jpeg'" in CODE and "between 100 and 340000" in CODE and "b64 !~ '[^A-Za-z0-9+/=]'" in RI and "idx between 0 and 11" in CODE
    assert "on delete cascade" in CODE and "references public.research_dossiers (slug)" in CODE


def test_idempotent_by_construction():
    assert not re.search(r"create (table|index|unique index)(?! if not exists)", CODE)
    for pol in re.findall(r"create policy (\w+) on (public\.\w+)", CODE):
        assert f"drop policy if exists {pol[0]} on {pol[1]};" in CODE, pol


# ------------------------------------------------------------------------------------------------------ live ----

@pytest.fixture(scope="module")
def ri(db, world):  # noqa: F811
    db.ok(STORAGE_SHIM)
    db.ok(RD)
    db.ok(RI)
    db.ok("insert into public.research_dossiers (slug, name, stage, dossier_tier) values ('pic-co', 'Pic Co', 'DRHP', 'DRHP_DISSECTION') on conflict do nothing;", "service_role")
    return world


def _row(idx=0, b64=GOOD, mime="image/jpeg", slug="pic-co"):
    return (f"insert into public.research_images (slug, idx, page, width, height, mime, caption, b64) "
            f"values ('{slug}', {idx}, 4, 420, 280, '{mime}', 'Offer document, page 4', '{b64}')")


@live
def test_the_file_applies_twice(db, ri):
    db.ok(RI)
    assert db.ok("select count(*) from pg_policies where tablename = 'research_images';") == "4"


@live
def test_signed_out_visitors_can_do_nothing(db, ri):
    db.fails("select count(*) from public.research_images;", "anon", why="permission denied")
    db.fails(_row(1) + ";", "anon", why="permission denied")


@live
def test_the_workers_replace_a_companys_pictures_and_a_member_reads_but_never_writes(db, ri):
    db.ok("delete from public.research_images where slug = 'pic-co';", "service_role")
    db.ok(_row(0) + " on conflict (slug, idx) do update set b64 = excluded.b64;", "service_role")
    db.ok(_row(0, "B" * 400) + " on conflict (slug, idx) do update set b64 = excluded.b64;", "service_role")
    assert db.ok("select count(*) from public.research_images where slug = 'pic-co';") == "1"
    assert db.ok("select left(b64, 1) from public.research_images where slug = 'pic-co';") == "B"
    amy = ri["amy"]
    assert db.count("public.research_images", "authenticated", amy) == 1
    db.fails(_row(5) + ";", "authenticated", amy, why="row-level security")
    assert db.ok("with d as (delete from public.research_images returning 1) select count(*) from d;", "authenticated", amy) == "0"
    assert db.ok("with u as (update public.research_images set caption = 'x' returning 1) select count(*) from u;", "authenticated", amy) == "0"


@live
def test_an_admin_can_add_and_remove_and_cannot_move_a_picture_to_another_company(db, ri):
    root = ri["root"]
    db.ok(_row(2) + ";", "authenticated", root)
    db.fails("update public.research_images set slug = 'other-co' where idx = 2;", "authenticated", root, why="permission denied")
    db.fails("update public.research_images set created_at = now() where idx = 2;", "authenticated", root, why="permission denied")
    db.ok("delete from public.research_images where idx = 2;", "authenticated", root)


@live
def test_only_small_jpeg_pictures_with_a_known_company_are_accepted(db, ri):
    db.fails(_row(3, mime="image/png") + ";", "service_role", why="research_images_mime_check")
    db.fails(_row(3, b64="<script>" + "A" * 400) + ";", "service_role", why="research_images_b64_check")
    db.fails(_row(3, b64="A" * 340001) + ";", "service_role", why="research_images_b64_check")
    db.fails(_row(3, b64="A" * 10) + ";", "service_role", why="research_images_b64_check")
    db.fails(_row(12) + ";", "service_role", why="research_images_idx_check")
    db.fails(_row(3, slug="no-such-co") + ";", "service_role", why="foreign key")


@live
def test_deleting_a_dossier_deletes_its_pictures(db, ri):
    db.ok("insert into public.research_dossiers (slug, name, stage, dossier_tier) values ('gone-co', 'Gone Co', 'DRHP', 'DRHP_DISSECTION') on conflict do nothing;", "service_role")
    db.ok(_row(0, slug="gone-co") + " on conflict do nothing;", "service_role")
    db.ok("delete from public.research_dossiers where slug = 'gone-co';", "service_role")
    assert db.ok("select count(*) from public.research_images where slug = 'gone-co';") == "0"
