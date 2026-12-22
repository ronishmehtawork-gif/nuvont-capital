-- Research Desk: what the annual-report reader finds in a listed company's latest annual report (business, products, sites, people, industry, outlook,
-- working-capital days, auditor's report). One row per listed company, keyed by its exchange ticker. Run once in the Supabase SQL editor (or apply as a
-- migration). Safe to run again: every statement is idempotent. It needs nothing from research_desk.sql.
--
-- Who can do what
--   signed-out visitors (anon)   nothing: no grant, no policy
--   signed-in members            read every row (the report page merges it into the listed company's report)
--   desk admins                  delete a row so the reader looks at that company again
--   the workers (service role)   read and write; the annual-report reader is the only writer
--
-- Size discipline: one row per company, blocks capped at 120 KB, source at 4 KB. The annual report itself is never stored: it is read in memory by the worker and
-- dropped. A row also records the reader's own state ("READ", "NO_REPORT" when the exchange lists none, "FAILED" when it could not be read), so the queue
-- of companies still to read is simply the listed companies that have no row yet.

create table if not exists public.listed_annual (
  ticker      text primary key check (ticker ~ '^[A-Z0-9&.-]{1,30}$'),
  state       text not null check (state in ('READ', 'NO_REPORT', 'FAILED')),
  fy          text check (fy is null or fy ~ '^FY[0-9]{2}$'),
  blocks      jsonb not null default '[]'::jsonb check (jsonb_typeof(blocks) = 'array' and pg_column_size(blocks) <= 120000),
  source      jsonb not null default '{}'::jsonb check (jsonb_typeof(source) = 'object' and pg_column_size(source) <= 4000),
  attempts    smallint not null default 0 check (attempts between 0 and 50),
  read_on     date,
  tried_at    timestamptz not null default now(),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  check (state <> 'READ' or (fy is not null and jsonb_array_length(blocks) > 0 and read_on is not null))
);

create index if not exists listed_annual_state_idx on public.listed_annual (state, tried_at);

create or replace function public.listed_annual_touch()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  if tg_op = 'UPDATE' then new.created_at := old.created_at; end if;
  return new;
end;
$$;

drop trigger if exists listed_annual_touch on public.listed_annual;
create trigger listed_annual_touch
  before insert or update on public.listed_annual
  for each row execute function public.listed_annual_touch();

alter table public.listed_annual enable row level security;

drop policy if exists la_read on public.listed_annual;
create policy la_read on public.listed_annual for select to authenticated using (true);

drop policy if exists la_del on public.listed_annual;
create policy la_del on public.listed_annual for delete to authenticated using ((select public.is_admin()));

revoke all on public.listed_annual from anon, authenticated;
grant select, delete on public.listed_annual to authenticated;
grant select, insert, update, delete on public.listed_annual to service_role;
revoke all on function public.listed_annual_touch() from public, anon, authenticated;
