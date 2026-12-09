-- Remove Team call-outs, and keep what the profile guard protects. Run once in the Supabase SQL editor; safe to run again, and safe on a
-- project that never had call-outs.
--
-- The Team call-outs feature (short shared notes on a stock) is gone from the Watchlist Desk. This file:
--   * rewrites merge_duplicate_stock so it no longer touches the call-outs table;
--   * rewrites profiles_guard so a member still cannot change their id, admin flag or created time, with nothing left about a last-seen time;
--   * drops the call-outs table, its rule trigger and its wording-guard function, and the profiles.callouts_seen_at column.
-- Nothing else is touched. The table held no rows when this was written (checked 9 Dec 2026).

-- 1. The merge no longer moves call-outs.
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

  -- Whatever could not move is a copy of something the target already has; it goes with the source row.
  delete from public.stocks where ticker = src.ticker;
  return tgt.ticker;
end;
$$;

-- 2. The profile guard: a member can change only their own display name.
create or replace function public.profiles_guard()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  -- The column grants already stop a member writing anything but display_name; this refuses it again, in case a grant is ever widened by
  -- mistake. The dashboard and the workers are not members and are not affected.
  if current_user in ('authenticated', 'anon') and (new.id is distinct from old.id or new.is_admin is distinct from old.is_admin or new.created_at is distinct from old.created_at) then
    raise exception 'A member can change only their own name' using errcode = 'insufficient_privilege';
  end if;
  return new;
end;
$$;

drop trigger if exists profiles_guard_trg on public.profiles;
create trigger profiles_guard_trg
  before update on public.profiles
  for each row execute function public.profiles_guard();

revoke all on function public.profiles_guard() from public, anon, authenticated;

-- 3. The call-outs themselves.
drop table if exists public.team_callouts cascade;
drop function if exists public.team_callouts_rules();
drop function if exists public.callout_has_advice(text);
alter table public.profiles drop column if exists callouts_seen_at;
