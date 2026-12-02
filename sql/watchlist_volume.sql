-- Nuvont Team Watchlist, part 3: trading activity (volume, traded value, trades, average price, delivery).
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql (Dashboard > SQL Editor > New query >
-- paste > Run). It is safe to run again: every statement is idempotent. Nothing in the first two files is changed
-- or removed, and no existing row is touched.
--
-- What it adds
--   * stock_activity   one row per stock: the last 260 sessions (a little over a year) of NSE's official end-of-day
--                      figures, as parallel arrays, oldest first. Until a stock has a row the page simply shows no
--                      volume bars for it.
--
-- Who can do what: exactly as the history tables. Members can read it and nothing else; only the workers (the secret
-- key, which maps to service_role) write it. RLS is on, anon gets nothing.
--
-- Units: volume and delivered quantity are shares; traded value is rupees CRORE (NSE prints lakh and the worker
-- converts it); average price is rupees per share; delivery is per cent of the shares traded. A figure NSE leaves
-- blank is JSON null, never zero.
--
-- Size: measured on a real Postgres with realistic numbers for all 3,233 stocks (1,600 busy, 1,000 thin SME stocks
-- with many gaps, the rest recent listings): about 25 MB in total, table and index together. A stock with a full year
-- of sessions takes about 8 KB, a recent listing less; if every stock held a full year it would be about 28 MB. The
-- row is rewritten in place when a session is added, so it never grows past that. Compared with the 500 MB free limit
-- that is about 5 per cent.

-- ---------------------------------------------------------------------------------------------------------------
-- sessions is
--   {"d": [yyyymmdd, ...], "v": [shares, ...], "t": [crore, ...], "n": [trades, ...],
--    "w": [rupees, ...], "q": [delivered shares, ...], "p": [delivered %, ...]}
-- seven arrays of the same length, at most 260 long. through_on is the last session the files were read up to, whether
-- or not the stock traded that day (so a quiet SME stock is not asked about again and again); last_on is the last
-- session it did trade.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.stock_activity (
  ticker     text primary key references public.stocks (ticker) on delete cascade,
  sessions   jsonb not null check (coalesce(
               jsonb_typeof(sessions) = 'object'
               and jsonb_typeof(sessions -> 'd') = 'array'
               and jsonb_typeof(sessions -> 'v') = 'array'
               and jsonb_typeof(sessions -> 't') = 'array'
               and jsonb_typeof(sessions -> 'n') = 'array'
               and jsonb_typeof(sessions -> 'w') = 'array'
               and jsonb_typeof(sessions -> 'q') = 'array'
               and jsonb_typeof(sessions -> 'p') = 'array'
               and jsonb_array_length(sessions -> 'd') <= 260
               and jsonb_array_length(sessions -> 'v') = jsonb_array_length(sessions -> 'd')
               and jsonb_array_length(sessions -> 't') = jsonb_array_length(sessions -> 'd')
               and jsonb_array_length(sessions -> 'n') = jsonb_array_length(sessions -> 'd')
               and jsonb_array_length(sessions -> 'w') = jsonb_array_length(sessions -> 'd')
               and jsonb_array_length(sessions -> 'q') = jsonb_array_length(sessions -> 'd')
               and jsonb_array_length(sessions -> 'p') = jsonb_array_length(sessions -> 'd'), false)),
  points     integer not null default 0 check (points between 0 and 260),
  first_on   date,
  last_on    date,
  through_on date not null,
  checked_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security and privileges, as for the history tables.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.stock_activity enable row level security;

drop policy if exists act_read on public.stock_activity;
create policy act_read on public.stock_activity for select to authenticated using (true);

revoke all on public.stock_activity from anon, authenticated;
grant select on public.stock_activity to authenticated;
grant select, insert, update, delete on public.stock_activity to service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the statements above). Expect: table_exists true, rls_on true, rows 0 until
-- the first history run has loaded the stocks, members_can_write false.
-- ---------------------------------------------------------------------------------------------------------------
-- select to_regclass('public.stock_activity') is not null                                             as table_exists,
--        (select relrowsecurity from pg_class where oid = 'public.stock_activity'::regclass)          as rls_on,
--        (select count(*) from public.stock_activity)                                                 as rows,
--        has_table_privilege('authenticated', 'public.stock_activity', 'insert')                      as members_can_write,
--        has_table_privilege('anon', 'public.stock_activity', 'select')                               as anon_can_read;
