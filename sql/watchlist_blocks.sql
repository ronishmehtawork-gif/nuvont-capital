-- Nuvont Team Watchlist, part 4: NSE block deals (date, client, buy or sell, quantity, price, deal value in crore).
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql (Dashboard > SQL Editor > New query >
-- paste > Run). It is safe to run again: every statement is idempotent. Nothing in the earlier files is changed or
-- removed, and no existing row is touched.
--
-- What it adds
--   * block_deals   one row per line of NSE's daily block-deal file, kept for 180 days (the daily worker deletes older
--                   rows). Until a stock has a row the page simply shows "no block deals stored" for it.
--
-- Who can do what: exactly as the other shared tables. Members can read it and nothing else; only the workers (the secret
-- key, which maps to service_role) write it. RLS is on, anon gets nothing.
--
-- Units: quantity is shares; price is rupees per share; value_cr is rupees CRORE, always quantity x price / 1,00,00,000
-- (the worker computes it from the file's quantity and price, and this table re-checks the sum: a row whose value does not
-- match its quantity and price is refused). A price NSE leaves blank or prints as "-" is NULL, and then so is the value:
-- never zero. side is what the exchange reports for that line, "BUY" or "SELL". One deal can be listed once for its buyer
-- and once for its seller, so the two sides are totalled separately and never added.
--
-- Size: measured on a local PostgreSQL 16 with 18,000 rows (100 lines a day for the full 180 days, several times what block
-- windows usually give) and 40-character client names: 6.5 MB with its three indexes, about 380 bytes a row. At 20 lines a day
-- (3,600 rows) it is about 1.4 MB, so at most about 1.5 per cent of the 500 MB free limit. The daily worker deletes rows older than
-- 180 days, so it never grows past that.

create table if not exists public.block_deals (
  id          bigint generated always as identity primary key,
  ticker      text not null references public.stocks (ticker) on delete cascade,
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

create index if not exists block_deals_ticker_idx on public.block_deals (ticker, deal_on desc);
create index if not exists block_deals_day_idx    on public.block_deals (deal_on);

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security and privileges, as for every other shared table.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.block_deals enable row level security;

drop policy if exists blk_read on public.block_deals;
create policy blk_read on public.block_deals for select to authenticated using (true);

revoke all on public.block_deals from anon, authenticated;
grant select on public.block_deals to authenticated;
grant select, insert, update, delete on public.block_deals to service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the statements above). Expect: table_exists true, rls_on true, rows 0 until
-- the first sync after the evening publish has read NSE's file, members_can_write false, anon_can_read false.
-- ---------------------------------------------------------------------------------------------------------------
-- select to_regclass('public.block_deals') is not null                                              as table_exists,
--        (select relrowsecurity from pg_class where oid = 'public.block_deals'::regclass)           as rls_on,
--        (select count(*) from public.block_deals)                                                  as rows,
--        has_table_privilege('authenticated', 'public.block_deals', 'insert')                       as members_can_write,
--        has_table_privilege('anon', 'public.block_deals', 'select')                                as anon_can_read;
