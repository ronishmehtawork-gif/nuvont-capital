-- Nuvont Team Watchlist, part 5: end-of-day volume and delivery against each stock's own 20-session average.
--
-- OPTIONAL. Run this once in the Supabase SQL editor AFTER sql/watchlist_volume.sql (Dashboard > SQL Editor > New
-- query > paste > Run). It is safe to run again: every statement is idempotent. It stores nothing, changes no table
-- and touches no row; it only adds one read-only VIEW.
--
-- Why: on the company view the page works out "End-of-day volume 2.4 times the average of the previous 20 sessions"
-- and "delivery 15 percentage points higher" from that stock's own stored sessions. The Desk Overview does not load
-- every stock's sessions (about 8 KB each), so without this view an overview card shows no such line. With it the
-- database does the sum and the page reads five small numbers per stock. Nothing else on the page needs it, and until
-- it exists the page simply leaves those lines out.
--
-- What it returns: one row per stock that has at least 21 stored sessions.
--   ticker            the stock
--   session_on        the latest stored session, as text yyyy-mm-dd
--   volume            shares traded in that session (NSE end-of-day file)
--   avg_volume_20     the average volume of the 20 sessions BEFORE it (the latest one is not in the average)
--   delivery_pct      delivered shares as per cent of shares traded in that session
--   avg_delivery_20   the average delivery % of the 20 sessions before it
-- A figure NSE left blank is JSON null in the stored row and stays NULL here: if any one of the 20 earlier sessions
-- has no figure, its average is NULL (never an average of fewer sessions, never a guess), and a latest figure that is
-- missing, not a number, below zero (or above 100 for delivery) is NULL, and so is an average that would take in
-- such a figure. Nothing here can raise an error on odd data.
--
-- Who can do what: security_invoker = true means the view runs with the rights of whoever asks, so it is exactly as
-- visible as stock_activity itself: a signed-in member can read it, anon gets nothing, nobody can write it.

create or replace view public.watchlist_signals with (security_invoker = true) as
select a.ticker,
       case when (k.d ->> (k.n - 1)) ~ '^20[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])$'
            then substr(k.d ->> (k.n - 1), 1, 4) || '-' || substr(k.d ->> (k.n - 1), 5, 2) || '-' || substr(k.d ->> (k.n - 1), 7, 2)
       end                                                                                   as session_on,
       case when jsonb_typeof(k.v -> (k.n - 1)) = 'number'
            then case when (k.v -> (k.n - 1) #>> '{}')::numeric >= 0 then (k.v -> (k.n - 1) #>> '{}')::numeric end
       end                                                                                   as volume,
       v.avg_v                                                                               as avg_volume_20,
       case when jsonb_typeof(k.p -> (k.n - 1)) = 'number'
            then case when (k.p -> (k.n - 1) #>> '{}')::numeric between 0 and 100 then (k.p -> (k.n - 1) #>> '{}')::numeric end
       end                                                                                   as delivery_pct,
       p.avg_p                                                                               as avg_delivery_20
from public.stock_activity a
-- "offset 0" keeps the planner from folding this step into the lines below: the three stored arrays are taken out of
-- the row once, not once per figure (that made the first version take about 17 ms a stock instead of a few).
cross join lateral (select a.sessions -> 'd' as d, a.sessions -> 'v' as v, a.sessions -> 'p' as p,
                           jsonb_array_length(a.sessions -> 'd') as n
                    offset 0) k
cross join lateral (
  select case when count(*) filter (where case when jsonb_typeof(t.e) = 'number' then (t.e #>> '{}')::numeric >= 0 else false end) = 20
              then avg((t.e #>> '{}')::numeric) filter (where jsonb_typeof(t.e) = 'number') end as avg_v
  from jsonb_array_elements(k.v) with ordinality as t(e, ord)
  where t.ord between k.n - 20 and k.n - 1
) v
cross join lateral (
  select case when count(*) filter (where case when jsonb_typeof(t.e) = 'number' then (t.e #>> '{}')::numeric between 0 and 100 else false end) = 20
              then avg((t.e #>> '{}')::numeric) filter (where jsonb_typeof(t.e) = 'number') end as avg_p
  from jsonb_array_elements(k.p) with ordinality as t(e, ord)
  where t.ord between k.n - 20 and k.n - 1
) p
where k.n >= 21;

comment on view public.watchlist_signals is
  'Latest stored end-of-day volume and delivery % of each stock beside the average of its previous 20 sessions. Read-only, stores nothing; NULL where any figure is missing.';

-- ---------------------------------------------------------------------------------------------------------------
-- Privileges. Supabase's default privileges hand every new view to anon and authenticated, so take them back first.
-- ---------------------------------------------------------------------------------------------------------------
revoke all on public.watchlist_signals from public, anon, authenticated;
grant select on public.watchlist_signals to authenticated;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the statements above). Expect: view_exists true, runs_as_the_asker true,
-- anon_can_read false, members_can_read true, members_can_write false, stocks_listed = the number of stocks that have
-- 21 or more stored sessions.
-- ---------------------------------------------------------------------------------------------------------------
-- select to_regclass('public.watchlist_signals') is not null                                                         as view_exists,
--        coalesce((select 'security_invoker=true' = any (reloptions) from pg_class where oid = 'public.watchlist_signals'::regclass), false)
--                                                                                                                    as runs_as_the_asker,
--        has_table_privilege('anon', 'public.watchlist_signals', 'select')                                          as anon_can_read,
--        has_table_privilege('authenticated', 'public.watchlist_signals', 'select')                                 as members_can_read,
--        has_table_privilege('authenticated', 'public.watchlist_signals', 'insert')                                 as members_can_write,
--        (select count(*) from public.watchlist_signals)                                                            as stocks_listed;
