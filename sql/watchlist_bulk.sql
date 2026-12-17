-- Nuvont Team Watchlist: NSE bulk deals (date, stock, client, buy or sell, quantity, price, deal value in crore).
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql (Dashboard > SQL Editor > New query >
-- paste > Run). It is safe to run again: every statement is idempotent. Nothing in the earlier files is changed or
-- removed, and no existing row is touched.
--
-- What it adds
--   * bulk_deals   one row per line of NSE's daily bulk-deal file, kept for 180 days (the daily worker deletes older rows). A bulk
--                  deal is a single client's trades in one stock that together pass half of one per cent of the company's shares in
--                  a session. NSE's file holds only the newest session, so the history is built one session a day: the Bulk Deals
--                  dashboard on the Desk Overview shows what is stored and says how many sessions that is. Until the first row exists
--                  the page says no bulk deals are stored yet.
--
-- Who can do what: exactly as block_deals. Members can read it and nothing else; only the workers (the secret key, which maps to
-- service_role) write it. RLS is on, anon gets nothing.
--
-- Units: quantity is shares; price is rupees per share (the file's weighted average price); value_cr is rupees CRORE, always
-- quantity x price / 1,00,00,000 (the worker computes it, and this table re-checks the sum: a row whose value does not match its quantity
-- and price is refused). A price NSE leaves blank or prints as "-" is NULL, and then so is the value: never zero. side is what the exchange
-- reports for that line, "BUY" or "SELL". One deal can be listed once for its buyer and once for its seller, so the two sides are totalled
-- separately and never added. name is the security name the file prints, kept so the market-wide page can name a stock it does not hold a
-- row for.
--
-- Size (an estimate from one live file, 178 lines on one session, and 180 days kept): about 30,000 rows of roughly 400 bytes with
-- their indexes, a few per cent of the 500 MB free limit. The daily worker deletes rows older than 180 days, so it never grows past that.

create table if not exists public.bulk_deals (
  id          bigint generated always as identity primary key,
  ticker      text not null references public.stocks (ticker) on delete cascade,
  name        text check (name is null or char_length(name) between 1 and 160),
  deal_on     date not null,
  client      text check (client is null or char_length(client) between 1 and 160),
  side        text not null check (side in ('BUY', 'SELL')),
  quantity    bigint not null check (quantity > 0 and quantity <= 100000000000),
  price       numeric(14, 2) check (price is null or (price > 0 and price <= 10000000)),
  value_cr    numeric(18, 4) check (value_cr is null or (value_cr >= 0 and value_cr <= 100000)),
  -- The value is exactly quantity x price in crore, to four places, or NULL when there is no price.
  check (value_cr is not distinct from round(quantity * price / 10000000, 4)),
  -- A hash of the line (date, symbol, client, side, quantity, price and its position among identical lines), so a file read
  -- twice, or an overlapping file, adds nothing.
  source_hash text not null unique check (source_hash ~ '^[0-9a-f]{64}$'),
  fetched_at  timestamptz not null default now()
);

create index if not exists bulk_deals_ticker_idx on public.bulk_deals (ticker, deal_on desc);
create index if not exists bulk_deals_day_idx    on public.bulk_deals (deal_on desc);

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security and privileges, as for every other shared table.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.bulk_deals enable row level security;

drop policy if exists bulk_read on public.bulk_deals;
create policy bulk_read on public.bulk_deals for select to authenticated using (true);

revoke all on public.bulk_deals from anon, authenticated;
grant select on public.bulk_deals to authenticated;
grant select, insert, update, delete on public.bulk_deals to service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the statements above). Expect: table_exists true, rls_on true, rows 0 until
-- the first sync after the evening publish has read NSE's file, members_can_write false, anon_can_read false.
-- ---------------------------------------------------------------------------------------------------------------
-- select to_regclass('public.bulk_deals') is not null                                               as table_exists,
--        (select relrowsecurity from pg_class where oid = 'public.bulk_deals'::regclass)            as rls_on,
--        (select count(*) from public.bulk_deals)                                                   as rows,
--        has_table_privilege('authenticated', 'public.bulk_deals', 'insert')                        as members_can_write,
--        has_table_privilege('anon', 'public.bulk_deals', 'select')                                 as anon_can_read;
