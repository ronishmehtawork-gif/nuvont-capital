-- Research Desk: pictures copied from a company's offer document (DRHP / RHP business and history pages).
-- Run once in the Supabase SQL editor (or apply as a migration) after research_desk.sql. Safe to run again: every statement is idempotent.
--
-- Who can do what
--   signed-out visitors (anon)   nothing: no grant, no policy
--   signed-in members            read the pictures
--   desk admins                  add, replace and remove pictures
--   the workers (service role)   read and write; the DRHP/RHP worker replaces a company's pictures here
--
-- Size discipline: a company holds at most 12 pictures, each a JPEG copied as printed (never re-encoded, never a PDF) and capped at 340,000 base64 characters
-- (about 250 KB); the worker keeps at most 8 and about 1.1 MB per company. Deleting a dossier deletes its pictures.

create table if not exists public.research_images (
  slug        text not null references public.research_dossiers (slug) on delete cascade,
  idx         smallint not null check (idx between 0 and 11),
  page        integer not null check (page between 1 and 5000),
  width       integer not null check (width between 1 and 10000),
  height      integer not null check (height between 1 and 10000),
  mime        text not null default 'image/jpeg' check (mime = 'image/jpeg'),
  caption     text not null default '' check (char_length(caption) <= 200),
  b64         text not null check (char_length(b64) between 100 and 340000 and b64 !~ '[^A-Za-z0-9+/=]'),
  created_at  timestamptz not null default now(),
  primary key (slug, idx)
);

alter table public.research_images enable row level security;

drop policy if exists ri_read on public.research_images;
create policy ri_read on public.research_images for select to authenticated using (true);

drop policy if exists ri_add on public.research_images;
create policy ri_add on public.research_images for insert to authenticated with check ((select public.is_admin()));

drop policy if exists ri_edit on public.research_images;
create policy ri_edit on public.research_images for update to authenticated
  using ((select public.is_admin())) with check ((select public.is_admin()));

drop policy if exists ri_del on public.research_images;
create policy ri_del on public.research_images for delete to authenticated using ((select public.is_admin()));

revoke all on public.research_images from anon, authenticated;
grant select, delete on public.research_images to authenticated;
grant insert (slug, idx, page, width, height, mime, caption, b64) on public.research_images to authenticated;
grant update (page, width, height, mime, caption, b64) on public.research_images to authenticated;
grant select, insert, update, delete on public.research_images to service_role;
