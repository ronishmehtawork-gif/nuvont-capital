-- Nuvont Team Watchlist, part 7: one universe for equities (NSE and BSE, main board and SME), indices and commodities.
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql and the other watchlist files (Dashboard > SQL
-- Editor > New query > paste > Run). It is safe to run again: every statement is idempotent, and it is backward-compatible
-- with whatever the earlier files and the first BSE columns already put in place. No existing row is changed except the new
-- `board` column being filled in for the NSE rows that are already there.
--
-- What it adds
--   * stocks.asset_class   EQUITY (every row that exists today), INDEX or COMMODITY.
--   * stocks.board         MAIN or SME. Filled in for NSE rows from their segment; a BSE-only row stays empty until the worker
--                          reads Screener's header ("BSE" or "BSE - SME"); empty for indices and commodities.
--   * stocks.unit_label    the unit a price is quoted in: pts for an index, USD/oz, USD/bbl, ... for a commodity, empty for rupee
--                          equities.
--   * a unique index on stocks.screener_company_id (one company, one row) and a partial index on stocks.bse_code.
--   * 28 benchmark rows (19 indices, 9 commodities). They carry no Yahoo symbol: tickers there (^NSEI, GC=F) break the ticker
--     rule, so the rows are keyed IDX-... and CMD-... and radar/watchlist_assets.py maps them to the quote symbols. The workers
--     keep the names and units current; nothing here touches a member's list.
--   * add_bse_stock(code, name optional) and add_equity_stock(symbol, name optional): a member adds a BSE scrip code (six
--     digits, starting with 5) or a new NSE symbol that is not in the list yet. The company name is optional, Screener fills it
--     in on the next sync. 20 additions per member per rolling 24 hours (counted in stock_add_log, which no browser role can
--     touch). The old 500-row BSE cap is gone.
--   * merge_duplicate_stock(source, target): for the workers only. When Screener shows that a BSE-only row is the same company
--     as an NSE row, everything hanging off the BSE row moves to the NSE row and the BSE row is removed.
--
-- Widened rules (nothing is removed from what they allowed): stocks.exchange also accepts BENCH, stocks.segment also accepts X
-- (benchmark). A benchmark row can never look like an equity and an equity row can never look like a benchmark.
--
-- Who can do what: unchanged. Members read stocks and the other shared tables and write nothing there; the workers (secret
-- key, service_role) write. anon gets nothing. The one door a member has into `stocks` is still a single SECURITY DEFINER
-- function (add_bse_stock); add_equity_stock only calls it, as the caller, so the database gains no second such function.

-- ---------------------------------------------------------------------------------------------------------------
-- New columns on stocks.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.stocks add column if not exists asset_class text not null default 'EQUITY';
alter table public.stocks add column if not exists board       text;
alter table public.stocks add column if not exists unit_label  text;

-- Widened and new rules. Dropped by name first so running the file again is harmless.
alter table public.stocks drop constraint if exists stocks_exchange_check;
alter table public.stocks add  constraint stocks_exchange_check check (exchange in ('NSE', 'BSE', 'BENCH'));

alter table public.stocks drop constraint if exists stocks_segment_check;
alter table public.stocks add  constraint stocks_segment_check check (segment in ('M', 'S', 'B', 'X'));

alter table public.stocks drop constraint if exists stocks_asset_class_check;
alter table public.stocks add  constraint stocks_asset_class_check check (asset_class in ('EQUITY', 'INDEX', 'COMMODITY'));

alter table public.stocks drop constraint if exists stocks_board_check;
alter table public.stocks add  constraint stocks_board_check check (board is null or board in ('MAIN', 'SME'));

alter table public.stocks drop constraint if exists stocks_unit_label_check;
alter table public.stocks add  constraint stocks_unit_label_check check (unit_label is null or char_length(unit_label) between 1 and 12);

alter table public.stocks drop constraint if exists stocks_asset_shape;
alter table public.stocks add  constraint stocks_asset_shape check (
  (asset_class = 'EQUITY'    and exchange in ('NSE', 'BSE') and segment in ('M', 'S', 'B') and unit_label is null
                             and ticker !~ '^(IDX|CMD)-')
  or (asset_class = 'INDEX'     and exchange = 'BENCH' and segment = 'X' and board is null and unit_label = 'pts'
                             and ticker ~ '^IDX-')
  or (asset_class = 'COMMODITY' and exchange = 'BENCH' and segment = 'X' and board is null and unit_label is not null
                             and ticker ~ '^CMD-'));

-- One company, one row: Screener's company id is unique where it is known. A BSE-only row that turns out to be an NSE company
-- is merged (merge_duplicate_stock) before its id is stored. bse_code is indexed, not unique: a dual-listed company's NSE row
-- carries the code its BSE listing has.
create unique index if not exists stocks_screener_company_uq on public.stocks (screener_company_id) where screener_company_id is not null;
create index        if not exists stocks_bse_code_idx        on public.stocks (bse_code)            where bse_code is not null;

-- The board of every NSE row that exists today. Only empty values are filled, so a later correction is never overwritten.
update public.stocks set board = case segment when 'S' then 'SME' else 'MAIN' end
 where exchange = 'NSE' and asset_class = 'EQUITY' and board is null and segment in ('M', 'S');

-- ---------------------------------------------------------------------------------------------------------------
-- The benchmark rows. Names and units here are the same list as radar/watchlist_assets.py (a test keeps them equal).
-- ---------------------------------------------------------------------------------------------------------------
insert into public.stocks (ticker, exchange, segment, name, asset_class, unit_label) values
  ('IDX-NIFTY50',      'BENCH', 'X', 'NIFTY 50',           'INDEX', 'pts'),
  ('IDX-SENSEX',       'BENCH', 'X', 'BSE SENSEX',         'INDEX', 'pts'),
  ('IDX-NIFTYNXT50',   'BENCH', 'X', 'NIFTY NEXT 50',      'INDEX', 'pts'),
  ('IDX-NIFTY100',     'BENCH', 'X', 'NIFTY 100',          'INDEX', 'pts'),
  ('IDX-NIFTYMID100',  'BENCH', 'X', 'NIFTY MIDCAP 100',   'INDEX', 'pts'),
  ('IDX-NIFTYSML100',  'BENCH', 'X', 'NIFTY SMALLCAP 100', 'INDEX', 'pts'),
  ('IDX-INDIAVIX',     'BENCH', 'X', 'INDIA VIX',          'INDEX', 'pts'),
  ('IDX-NIFTYBANK',    'BENCH', 'X', 'NIFTY BANK',         'INDEX', 'pts'),
  ('IDX-NIFTYIT',      'BENCH', 'X', 'NIFTY IT',           'INDEX', 'pts'),
  ('IDX-NIFTYAUTO',    'BENCH', 'X', 'NIFTY AUTO',         'INDEX', 'pts'),
  ('IDX-NIFTYPHARMA',  'BENCH', 'X', 'NIFTY PHARMA',       'INDEX', 'pts'),
  ('IDX-NIFTYFMCG',    'BENCH', 'X', 'NIFTY FMCG',         'INDEX', 'pts'),
  ('IDX-NIFTYMETAL',   'BENCH', 'X', 'NIFTY METAL',        'INDEX', 'pts'),
  ('IDX-NIFTYENERGY',  'BENCH', 'X', 'NIFTY ENERGY',       'INDEX', 'pts'),
  ('IDX-NIFTYREALTY',  'BENCH', 'X', 'NIFTY REALTY',       'INDEX', 'pts'),
  ('IDX-NIFTYPSUBANK', 'BENCH', 'X', 'NIFTY PSU BANK',     'INDEX', 'pts'),
  ('IDX-NIFTYFINSERV', 'BENCH', 'X', 'NIFTY FIN SERVICE',  'INDEX', 'pts'),
  ('IDX-NIFTYINFRA',   'BENCH', 'X', 'NIFTY INFRA',        'INDEX', 'pts'),
  ('IDX-NIFTYMEDIA',   'BENCH', 'X', 'NIFTY MEDIA',        'INDEX', 'pts'),
  ('CMD-GOLD',         'BENCH', 'X', 'GOLD',               'COMMODITY', 'USD/oz'),
  ('CMD-SILVER',       'BENCH', 'X', 'SILVER',             'COMMODITY', 'USD/oz'),
  ('CMD-CRUDEWTI',     'BENCH', 'X', 'CRUDE OIL WTI',      'COMMODITY', 'USD/bbl'),
  ('CMD-BRENT',        'BENCH', 'X', 'BRENT CRUDE',        'COMMODITY', 'USD/bbl'),
  ('CMD-NATGAS',       'BENCH', 'X', 'NATURAL GAS',        'COMMODITY', 'USD/MMBtu'),
  ('CMD-COPPER',       'BENCH', 'X', 'COPPER',             'COMMODITY', 'USD/lb'),
  ('CMD-ALUMINIUM',    'BENCH', 'X', 'ALUMINIUM',          'COMMODITY', 'USD/t'),
  ('CMD-COTTON',       'BENCH', 'X', 'COTTON',             'COMMODITY', 'USc/lb'),
  ('CMD-SOYBEAN',      'BENCH', 'X', 'SOYBEAN',            'COMMODITY', 'USc/bu')
on conflict (ticker) do update set name = excluded.name, unit_label = excluded.unit_label;

-- ---------------------------------------------------------------------------------------------------------------
-- The add log. One row per company a member adds; it exists only to count the 20-a-day limit, so rows older than two days are
-- deleted by the function itself. No browser role can read or write it: all privileges are revoked and the one policy says no.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.stock_add_log (
  id       uuid primary key default gen_random_uuid(),
  user_id  uuid not null references auth.users (id) on delete cascade,
  ticker   text not null check (char_length(ticker) between 1 and 30),
  added_at timestamptz not null default now()
);
create index if not exists stock_add_log_user_idx on public.stock_add_log (user_id, added_at desc);

alter table public.stock_add_log enable row level security;
drop policy if exists stock_add_log_closed on public.stock_add_log;
create policy stock_add_log_closed on public.stock_add_log for all to authenticated using (false) with check (false);
revoke all on public.stock_add_log from anon, authenticated;
grant select, insert, update, delete on public.stock_add_log to service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- add_bse_stock: the only door a member has into stocks. Signed-in members only. It accepts
--   * a BSE scrip code: six digits starting with 5 (for example 544877), stored as a BSE-only row, or
--   * an NSE symbol that is not in the list yet: up to 20 capitals, digits, & or -, stored as an NSE row.
-- The company name is optional. A code or symbol that is already there (including a BSE code an NSE row already carries) is
-- not added twice: the function answers with the ticker that exists and does not count against the daily limit.
-- The signature of the earlier version (text, text) is kept, so a page that still calls it with a name keeps working.
-- ---------------------------------------------------------------------------------------------------------------
create or replace function public.add_bse_stock(p_code text, p_name text default null)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
  uid   uuid := (select auth.uid());
  code  text := upper(btrim(coalesce(p_code, '')));
  nm    text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
  have  text;
  used  integer;
  made  integer;
begin
  if uid is null then
    raise exception 'Sign in first' using errcode = 'insufficient_privilege';
  end if;
  if nm <> '' and char_length(nm) not between 2 and 120 then
    raise exception 'A company name is 2 to 120 characters' using errcode = 'check_violation';
  end if;
  if code ~ '^[0-9]{6}$' then
    if code !~ '^5' then
      raise exception 'A BSE scrip code starts with 5' using errcode = 'check_violation';
    end if;
  elsif code ~ '^[0-9]+$' then
    raise exception 'A BSE scrip code is six digits' using errcode = 'check_violation';
  elsif code !~ '^[A-Z0-9&-]{1,20}$' or code ~ '^(IDX|CMD)-' then
    raise exception 'An NSE symbol is up to 20 capital letters, digits, & or -' using errcode = 'check_violation';
  end if;

  select s.ticker into have from public.stocks s
   where s.ticker = code or (code ~ '^[0-9]{6}$' and s.bse_code = code)
   order by (s.exchange = 'NSE') desc, s.ticker limit 1;
  if have is not null then
    return have;
  end if;

  perform pg_advisory_xact_lock(hashtextextended('stock_add_log:' || uid::text, 0));
  delete from public.stock_add_log where added_at < now() - interval '2 days';
  select count(*) into used from public.stock_add_log where user_id = uid and added_at > now() - interval '24 hours';
  if used >= 20 then
    raise exception 'You can add 20 companies in 24 hours. Try again later' using errcode = 'check_violation';
  end if;

  if code ~ '^[0-9]{6}$' then
    insert into public.stocks (ticker, exchange, segment, name, bse_code, screener_url)
    values (code, 'BSE', 'B', coalesce(nullif(nm, ''), code), code, 'https://www.screener.in/company/' || code || '/')
    on conflict (ticker) do nothing;
  else
    insert into public.stocks (ticker, exchange, segment, name)
    values (code, 'NSE', 'M', coalesce(nullif(nm, ''), code))
    on conflict (ticker) do nothing;
  end if;
  get diagnostics made = row_count;
  if made > 0 then
    insert into public.stock_add_log (user_id, ticker) values (uid, code);
  end if;
  return code;
end;
$$;

-- The same door under a clearer name. It runs as the caller (no SECURITY DEFINER of its own) and hands over to add_bse_stock.
create or replace function public.add_equity_stock(p_symbol text, p_name text default null)
returns text
language sql
security invoker
set search_path = ''
as $$ select public.add_bse_stock(p_symbol, p_name) $$;

revoke all on function public.add_bse_stock(text, text)    from public, anon;
revoke all on function public.add_equity_stock(text, text) from public, anon;
grant execute on function public.add_bse_stock(text, text)    to authenticated, service_role;
grant execute on function public.add_equity_stock(text, text) to authenticated, service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- merge_duplicate_stock: for the workers only (service_role). A BSE-only row (source) that Screener shows to be an NSE company
-- (target) is folded into the NSE row. Everything that hangs off the source moves to the target, except where the target already
-- has the same thing (the same list entry, the same call-out, the same day's brief, its own history), when the target's is kept
-- and the source's copy goes with the source row. The target gets the BSE code and Screener's company id if it lacks them. It
-- runs as the caller, which is why only service_role may call it: members cannot reach it at all.
-- ---------------------------------------------------------------------------------------------------------------
create or replace function public.merge_duplicate_stock(source_ticker text, target_ticker text)
returns text
language plpgsql
set search_path = ''
as $$
declare
  src public.stocks%rowtype;
  tgt public.stocks%rowtype;
  r   record;
begin
  select * into src from public.stocks where ticker = source_ticker for update;
  if not found then
    raise exception 'No such stock to merge' using errcode = 'no_data_found';
  end if;
  select * into tgt from public.stocks where ticker = target_ticker for update;
  if not found then
    raise exception 'No such stock to merge into' using errcode = 'no_data_found';
  end if;
  if src.asset_class <> 'EQUITY' or tgt.asset_class <> 'EQUITY' or src.exchange <> 'BSE' or tgt.exchange <> 'NSE' then
    raise exception 'Only a BSE-only listing can be merged into its NSE listing' using errcode = 'check_violation';
  end if;

  -- Screener's id lives on one row only: free it on the source, then the target may take it.
  update public.stocks set screener_company_id = null where ticker = src.ticker and screener_company_id is not null;
  update public.stocks set bse_code            = coalesce(bse_code, src.ticker),
                           board               = coalesce(board, src.board),
                           screener_company_id = coalesce(screener_company_id, src.screener_company_id)
   where ticker = tgt.ticker;

  -- Rows that are unique across all stocks by their own hash move without a clash.
  update public.announcements set ticker = tgt.ticker where ticker = src.ticker;
  update public.news_items    set ticker = tgt.ticker where ticker = src.ticker;
  update public.block_deals   set ticker = tgt.ticker where ticker = src.ticker;

  -- One row per stock: keep the target's own, move the source's only when the target has none.
  update public.stock_history   h set ticker = tgt.ticker where h.ticker = src.ticker and not exists (select 1 from public.stock_history   x where x.ticker = tgt.ticker);
  update public.stock_financials f set ticker = tgt.ticker where f.ticker = src.ticker and not exists (select 1 from public.stock_financials x where x.ticker = tgt.ticker);
  update public.stock_activity  a set ticker = tgt.ticker where a.ticker = src.ticker and not exists (select 1 from public.stock_activity  x where x.ticker = tgt.ticker);
  update public.stock_briefs    b set ticker = tgt.ticker where b.ticker = src.ticker and not exists (select 1 from public.stock_briefs    x where x.ticker = tgt.ticker and x.brief_date = b.brief_date);

  -- Lists: a member who already has the target keeps that entry; the desk list holds each stock once.
  update public.watchlist_items w set ticker = tgt.ticker
   where w.ticker = src.ticker
     and not exists (select 1 from public.watchlist_items x
                      where x.ticker = tgt.ticker and x.list_scope = w.list_scope and (w.list_scope = 'desk' or x.user_id = w.user_id));

  -- Call-outs have two uniqueness rules (one open call-out per item, no repeated note), so each is tried on its own.
  for r in select id from public.team_callouts where ticker = src.ticker loop
    begin
      update public.team_callouts set ticker = tgt.ticker where id = r.id;
    exception when unique_violation then
      null;
    end;
  end loop;

  -- Whatever could not move is a copy of something the target already has; it goes with the source row.
  delete from public.stocks where ticker = src.ticker;
  return tgt.ticker;
end;
$$;

revoke all on function public.merge_duplicate_stock(text, text) from public, anon, authenticated;
grant execute on function public.merge_duplicate_stock(text, text) to service_role;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (optional, run on its own):
--   select asset_class, count(*) from public.stocks group by 1;                        -- EQUITY plus 19 INDEX and 9 COMMODITY
--   select board, count(*) from public.stocks where exchange = 'NSE' group by 1;       -- MAIN and SME, none empty
--   select public.add_equity_stock('544877');   -- as a signed-in member: answers 544877 and adds a BSE-only row
-- ---------------------------------------------------------------------------------------------------------------
