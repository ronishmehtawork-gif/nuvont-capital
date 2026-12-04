-- Nuvont Team Watchlist, part 8: the data gate for the whole site, and the broker-quote columns.
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql and the other watchlist files (Dashboard > SQL
-- Editor > New query > paste > Run). It is safe to run again: every statement is idempotent. No existing row is changed.
--
-- What it adds
--   * public.dashboard_snapshots: the data the Nuvont dashboard shows (companies, sectors, market, IPOs, listings, flows, bankers,
--     health, WhatsApp). The public page no longer carries any of it. The page asks for it after a team member signs in, so it
--     is readable by `authenticated` and by nobody else. Two rows exist: 'latest' (the bundle, about half a megabyte) and
--     'bankers_history' (the long banker history, loaded only when a member opens that view). Each is replaced in place by the
--     workers (secret key, service_role): the table never grows.
--   * stocks.bse_symbol, stocks.upstox_key, stocks.upper_circuit, stocks.lower_circuit, stocks.vwap (stocks.isin already exists
--     from the first schema file; it is repeated here only so this file reads on its own). Indexes on isin and upstox_key.
--   * stocks.quote_source also accepts 'upstox' (a live quote from the broker's market-data API). 'yahoo', 'bhavcopy' and
--     'screener' are still accepted: nothing that was allowed is removed.
--
-- Who can do what
--   * dashboard_snapshots: members (authenticated) read; the workers write; anon gets nothing, not even the table's name in
--     the API (no grant at all, and RLS on with no policy for anon).
--   * stocks: unchanged. Members read, the workers write. The new columns are covered by the same policies and grants, because
--     members hold SELECT on the whole table and no column-level write.
--
-- Money: circuit limits, VWAP and every other price are rupees per share.

-- ---------------------------------------------------------------------------------------------------------------
-- dashboard_snapshots
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.dashboard_snapshots (
  id         text primary key,
  payload    jsonb not null,
  updated_at timestamptz not null default now()
);

alter table public.dashboard_snapshots drop constraint if exists dashboard_snapshots_id_check;
alter table public.dashboard_snapshots add  constraint dashboard_snapshots_id_check check (id in ('latest', 'bankers_history'));

alter table public.dashboard_snapshots drop constraint if exists dashboard_snapshots_payload_check;
alter table public.dashboard_snapshots add  constraint dashboard_snapshots_payload_check
  check (jsonb_typeof(payload) = 'object' and pg_column_size(payload) <= 4000000);

-- updated_at is set by the database on every change, so a worker cannot forget it and the page's "is there something newer?"
-- check can trust it. The function runs as the caller (it touches only the row being written), has an empty search_path, and
-- nobody holds EXECUTE on it: the trigger is the only thing that calls it.
create or replace function public.dashboard_snapshots_touch()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists dashboard_snapshots_touch on public.dashboard_snapshots;
create trigger dashboard_snapshots_touch
  before insert or update on public.dashboard_snapshots
  for each row execute function public.dashboard_snapshots_touch();

alter table public.dashboard_snapshots enable row level security;

drop policy if exists dashboard_snapshots_read on public.dashboard_snapshots;
create policy dashboard_snapshots_read on public.dashboard_snapshots for select to authenticated using (true);

revoke all on public.dashboard_snapshots from public, anon, authenticated;
grant select on public.dashboard_snapshots to authenticated;
grant select, insert, update, delete on public.dashboard_snapshots to service_role;
revoke all on function public.dashboard_snapshots_touch() from public, anon, authenticated;

-- ---------------------------------------------------------------------------------------------------------------
-- stocks: broker identifiers, the exchange's real price band, and the day's VWAP.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.stocks add column if not exists isin          text;
alter table public.stocks add column if not exists bse_symbol    text;
alter table public.stocks add column if not exists upstox_key    text;
alter table public.stocks add column if not exists upper_circuit numeric(14, 2);
alter table public.stocks add column if not exists lower_circuit numeric(14, 2);
alter table public.stocks add column if not exists vwap          numeric(14, 2);

alter table public.stocks drop constraint if exists stocks_bse_symbol_check;
alter table public.stocks add  constraint stocks_bse_symbol_check check (bse_symbol is null or char_length(bse_symbol) between 1 and 40);

alter table public.stocks drop constraint if exists stocks_upstox_key_check;
alter table public.stocks add  constraint stocks_upstox_key_check
  check (upstox_key is null or upstox_key ~ '^[A-Z_]{5,12}[|][A-Za-z0-9 &._-]{1,48}$');

alter table public.stocks drop constraint if exists stocks_circuit_check;
alter table public.stocks add  constraint stocks_circuit_check check (
  (upper_circuit is null or upper_circuit >= 0)
  and (lower_circuit is null or lower_circuit >= 0)
  and (upper_circuit is null or lower_circuit is null or upper_circuit >= lower_circuit));

alter table public.stocks drop constraint if exists stocks_vwap_check;
alter table public.stocks add  constraint stocks_vwap_check check (vwap is null or vwap >= 0);

-- The first schema file wrote this rule inline, so Postgres named it stocks_quote_source_check. Dropped by name, then added
-- again with 'upstox' allowed.
alter table public.stocks drop constraint if exists stocks_quote_source_check;
alter table public.stocks add  constraint stocks_quote_source_check
  check (quote_source is null or quote_source in ('upstox', 'yahoo', 'bhavcopy', 'screener'));

create index if not exists stocks_isin_idx       on public.stocks (isin)       where isin is not null;
create index if not exists stocks_upstox_key_idx on public.stocks (upstox_key) where upstox_key is not null;
