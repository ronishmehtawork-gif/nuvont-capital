-- Nuvont Team Watchlist, part 2: price history, results history, and what the workers need to keep them current.
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql (Dashboard > SQL Editor > New query >
-- paste > Run). It is safe to run again: every statement is idempotent. Nothing in the first file is changed or
-- removed, and no existing row is touched.
--
-- What it adds
--   * stocks.screener_company_id   Screener's own id for the company, which its chart feed is asked by.
--   * stocks.history_checked_at    when the full price and results history was last loaded (null = not yet).
--   * stocks.filings_history_at    when a year of exchange announcements was last loaded (null = not yet).
--   * stock_history                every closing price Screener holds (up to 20 years; older prices are weekly), in
--                                  one compact row per stock, with the all-time high and low worked out.
--   * stock_financials             quarterly and annual results (sales, profit, margins, EPS), as Screener shows them.
--
-- Who can do what: exactly as the first file. Members can read the two new tables and nothing else; only the
-- workers (the secret key, which maps to service_role) write them. RLS is on, anon gets nothing.
--
-- Money: results are stored in rupees crore as Screener prints them ("Rs. Crores"). EPS is rupees per share, and the
-- margin and tax rows are percentages. Prices are rupees per share.

-- ---------------------------------------------------------------------------------------------------------------
-- New columns on stocks.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.stocks add column if not exists screener_company_id bigint
  check (screener_company_id is null or screener_company_id > 0);
alter table public.stocks add column if not exists history_checked_at timestamptz;
alter table public.stocks add column if not exists filings_history_at timestamptz;

-- The loader walks the stocks that have no history yet, in ticker order.
create index if not exists stocks_history_idx on public.stocks (history_checked_at nulls first, ticker);

-- ---------------------------------------------------------------------------------------------------------------
-- Price history: one row per stock. closes is {"d": [yyyymmdd, ...], "c": [close, ...]}, oldest first, the two
-- arrays the same length. Screener thins old prices to weekly points, so a 20-year history is about 1,100 points.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.stock_history (
  ticker     text primary key references public.stocks (ticker) on delete cascade,
  closes     jsonb not null check (coalesce(
               jsonb_typeof(closes) = 'object'
               and jsonb_typeof(closes -> 'd') = 'array'
               and jsonb_typeof(closes -> 'c') = 'array'
               and jsonb_array_length(closes -> 'd') = jsonb_array_length(closes -> 'c')
               and jsonb_array_length(closes -> 'd') <= 4000, false)),
  points     integer not null default 0 check (points between 0 and 4000),
  first_on   date,
  last_on    date,
  ath        numeric(14, 2) check (ath is null or ath >= 0),
  ath_on     date,
  atl        numeric(14, 2) check (atl is null or atl >= 0),
  atl_on     date,
  checked_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------------------------
-- Results history: one row per stock. Each of quarterly and annual is
--   {"p": ["Mar 2025", ...], "r": {"Sales": [9.52, ...], "OPM %": [47.06, ...], ...}}
-- with every row the same length as p, and null where Screener shows a blank.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.stock_financials (
  ticker     text primary key references public.stocks (ticker) on delete cascade,
  quarterly  jsonb check (quarterly is null or coalesce(
               jsonb_typeof(quarterly) = 'object' and jsonb_typeof(quarterly -> 'p') = 'array'
               and jsonb_typeof(quarterly -> 'r') = 'object' and jsonb_array_length(quarterly -> 'p') <= 40, false)),
  annual     jsonb check (annual is null or coalesce(
               jsonb_typeof(annual) = 'object' and jsonb_typeof(annual -> 'p') = 'array'
               and jsonb_typeof(annual -> 'r') = 'object' and jsonb_array_length(annual -> 'p') <= 40, false)),
  fetched_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security and privileges, as for every other shared table.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.stock_history   enable row level security;
alter table public.stock_financials enable row level security;

drop policy if exists hist_read on public.stock_history;
create policy hist_read on public.stock_history for select to authenticated using (true);

drop policy if exists fin_read on public.stock_financials;
create policy fin_read on public.stock_financials for select to authenticated using (true);

revoke all on public.stock_history, public.stock_financials from anon, authenticated;
grant select on public.stock_history, public.stock_financials to authenticated;
grant select, insert, update, delete on public.stock_history, public.stock_financials to service_role;
