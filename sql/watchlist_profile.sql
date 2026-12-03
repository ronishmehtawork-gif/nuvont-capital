-- =================================================================================================================
-- Nuvont Capital · Team Watchlist · company profile numbers (book value, dividend yield, face value, shareholding,
-- balance sheet and cash flow). Run this in the Supabase SQL editor AFTER the earlier watchlist files. Safe to run again.
--
-- What it adds, and nothing else:
--   * public.stock_financials gets seven nullable columns (the figures are as Screener shows them; money in rupees
--     crore, per-share figures in rupees, shareholding in per cent, number of shareholders as a whole number):
--       book_value, dividend_yield_pct, face_value          one figure each
--       shareholding   {"q": {"p": [period...], "r": {"Promoters": [..], "FIIs": [..], "DIIs": [..], "Government": [..],
--                       "Public": [..], "No. of Shareholders": [..]}}, "y": {same, yearly}}
--       balance        {"p": [period...], "r": {"Equity Capital": [..], "Reserves": [..], "Borrowings" (a bank: "Borrowing"
--                       and "Deposits"): [..], "Total Liabilities": [..]}}, rupees crore
--       cashflow       {"p": [period...], "r": {"Operating": [..], "Investing": [..], "Financing": [..], "Net Cash Flow": [..]}}
--       profile_fetched_at   when the workers last stored these
--   * public.stocks gets one column, profile_checked_at, and an index, so the workers can fill the profile gradually,
--     stalest first. The quote the page polls (the stocks row) gains no payload: nothing the page reads from it changes.
--
-- Nothing is written about what a company does: Screener's "About" text is not read, stored or shown.
--
-- Who can do what is unchanged. stock_financials already lets signed-in members SELECT the whole table and lets only the
-- workers (the secret key, which maps to service_role) write it; a table-level SELECT covers a new column, so no new policy
-- or grant is needed. RLS stays on and anon still gets nothing.
-- =================================================================================================================

alter table public.stock_financials add column if not exists book_value numeric(14, 2);
alter table public.stock_financials add column if not exists dividend_yield_pct numeric(8, 2);
alter table public.stock_financials add column if not exists face_value numeric(10, 2);
alter table public.stock_financials add column if not exists shareholding jsonb;
alter table public.stock_financials add column if not exists balance jsonb;
alter table public.stock_financials add column if not exists cashflow jsonb;
alter table public.stock_financials add column if not exists profile_fetched_at timestamptz;

alter table public.stocks add column if not exists profile_checked_at timestamptz;

-- The profile loader walks the stocks that have none yet (then the stalest), in ticker order.
create index if not exists stocks_profile_idx on public.stocks (profile_checked_at nulls first, ticker);

-- Shape checks, in the style of the results columns: a wrong-shaped answer is refused, never stored.
do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'fin_dividend_yield_range' and conrelid = 'public.stock_financials'::regclass) then
    alter table public.stock_financials add constraint fin_dividend_yield_range
      check (dividend_yield_pct is null or (dividend_yield_pct >= 0 and dividend_yield_pct <= 100));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'fin_face_value_positive' and conrelid = 'public.stock_financials'::regclass) then
    alter table public.stock_financials add constraint fin_face_value_positive check (face_value is null or face_value > 0);
  end if;
  if not exists (select 1 from pg_constraint where conname = 'fin_balance_shape' and conrelid = 'public.stock_financials'::regclass) then
    alter table public.stock_financials add constraint fin_balance_shape check (balance is null or coalesce(
      jsonb_typeof(balance) = 'object' and jsonb_typeof(balance -> 'p') = 'array' and jsonb_typeof(balance -> 'r') = 'object'
      and jsonb_array_length(balance -> 'p') <= 16, false));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'fin_cashflow_shape' and conrelid = 'public.stock_financials'::regclass) then
    alter table public.stock_financials add constraint fin_cashflow_shape check (cashflow is null or coalesce(
      jsonb_typeof(cashflow) = 'object' and jsonb_typeof(cashflow -> 'p') = 'array' and jsonb_typeof(cashflow -> 'r') = 'object'
      and jsonb_array_length(cashflow -> 'p') <= 16, false));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'fin_shareholding_shape' and conrelid = 'public.stock_financials'::regclass) then
    alter table public.stock_financials add constraint fin_shareholding_shape check (shareholding is null or coalesce(
      jsonb_typeof(shareholding) = 'object'
      and (not jsonb_exists(shareholding, 'q') or (jsonb_typeof(shareholding -> 'q') = 'object' and jsonb_typeof(shareholding -> 'q' -> 'p') = 'array'
           and jsonb_typeof(shareholding -> 'q' -> 'r') = 'object' and jsonb_array_length(shareholding -> 'q' -> 'p') <= 16))
      and (not jsonb_exists(shareholding, 'y') or (jsonb_typeof(shareholding -> 'y') = 'object' and jsonb_typeof(shareholding -> 'y' -> 'p') = 'array'
           and jsonb_typeof(shareholding -> 'y' -> 'r') = 'object' and jsonb_array_length(shareholding -> 'y' -> 'p') <= 16)),
      false));
  end if;
end $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the file):
--   select column_name, data_type from information_schema.columns
--    where table_schema = 'public' and table_name = 'stock_financials'
--      and column_name in ('book_value','dividend_yield_pct','face_value','shareholding','balance','cashflow','profile_fetched_at');   -- 7 rows
--   select column_name from information_schema.columns where table_schema = 'public' and table_name = 'stocks' and column_name = 'profile_checked_at';   -- 1 row
--   select relrowsecurity from pg_class where oid = 'public.stock_financials'::regclass;                                                              -- true
--   select count(*) from public.stock_financials where book_value is not null;                                                                        -- 0 until the workers run
-- ---------------------------------------------------------------------------------------------------------------
