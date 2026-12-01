-- Nuvont Team Watchlist: database schema for Supabase (Postgres 15+).
--
-- Run this once in the Supabase SQL editor (Dashboard > SQL Editor > New query > paste > Run).
-- It is safe to run again: every statement is idempotent, so it doubles as the upgrade path.
--
-- Who can do what
--   * The 8 research-team members are ordinary Supabase Auth users, created by hand in the dashboard (sign-ups
--     are switched off). They sign in with the page's publishable key (sb_publishable_...) and their own session.
--   * The row-level-security rules below are the only thing standing between a member and another member's list,
--     so every table has RLS on, and the "anon" and "authenticated" roles start with nothing and are granted
--     back exactly what the page needs: reading the shared market tables, and editing their OWN list rows.
--   * The GitHub Actions workers write the shared market tables with the secret key (sb_secret_...), which maps
--     to the service_role and bypasses RLS. That key lives only in Actions secrets; it is never sent to a browser.
--
-- Money: market capitalisation is stored in rupees crore (market_cap_cr). Prices are rupees per share.

-- ---------------------------------------------------------------------------------------------------------------
-- Profiles: one row per team member, created automatically when the Auth user is created.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.profiles (
  id           uuid primary key references auth.users (id) on delete cascade,
  display_name text not null default '' check (char_length(display_name) <= 60),
  is_admin     boolean not null default false,
  created_at   timestamptz not null default now()
);

-- Runs as the table owner when an Auth user is inserted (see the trigger below). search_path is emptied so a
-- member cannot shadow a function or table by creating an object of the same name in another schema.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (id, display_name)
  values (
    new.id,
    left(coalesce(nullif(btrim(new.raw_user_meta_data ->> 'display_name'), ''), split_part(coalesce(new.email, ''), '@', 1)), 60)
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Is the signed-in member a desk admin? Admins manage the shared "Desk Core" list. The flag can only be changed
-- by the secret key or in the dashboard: no member holds an UPDATE grant on that column (see the grants below).
create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select coalesce((select p.is_admin from public.profiles p where p.id = (select auth.uid())), false);
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Stocks: the searchable universe (seeded from NSE's list of every listed symbol) plus the latest figures for the
-- stocks somebody actually watches. One row per stock; quotes are OVERWRITTEN in place, never appended.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.stocks (
  ticker            text primary key check (ticker ~ '^[A-Z0-9&.-]{1,30}$'),
  exchange          text not null default 'NSE' check (exchange in ('NSE', 'BSE')),
  name              text not null check (char_length(name) between 1 and 160),
  segment           text not null default 'M' check (segment in ('M', 'S', 'B')),   -- main board, SME, BSE-only
  series            text check (series is null or char_length(series) <= 4),
  sector            text check (sector is null or char_length(sector) <= 80),
  industry          text check (industry is null or char_length(industry) <= 120),
  isin              text check (isin is null or isin ~ '^[A-Z0-9]{12}$'),
  bse_code          text check (bse_code is null or bse_code ~ '^[0-9]{6}$'),
  listed_on         date,
  screener_url      text check (screener_url is null or screener_url ~ '^https://www\.screener\.in/company/[A-Za-z0-9&.-]{1,30}/(consolidated/)?$'),
  -- latest quote (rupees per share)
  ltp               numeric(14, 2) check (ltp is null or ltp >= 0),
  prev_close        numeric(14, 2) check (prev_close is null or prev_close >= 0),
  day_open          numeric(14, 2),
  day_high          numeric(14, 2),
  day_low           numeric(14, 2),
  w52_high          numeric(14, 2),
  w52_low           numeric(14, 2),
  volume            bigint check (volume is null or volume >= 0),
  quote_source      text check (quote_source is null or quote_source in ('yahoo', 'bhavcopy', 'screener')),
  quote_asof        timestamptz,
  -- 30-day closes for the sparkline and chart: a JSON array of at most 40 numbers
  sparkline_json    jsonb check (sparkline_json is null or (jsonb_typeof(sparkline_json) = 'array' and jsonb_array_length(sparkline_json) <= 40)),
  -- fundamentals (market capitalisation in rupees crore)
  market_cap_cr     numeric(16, 2) check (market_cap_cr is null or market_cap_cr >= 0),
  pe                numeric(10, 2),
  roe_pct           numeric(8, 2),
  roce_pct          numeric(8, 2),
  fundamentals_asof date,
  -- when the workers last looked at this stock's Screener page and its news; they refresh the stalest first
  screener_checked_at timestamptz,
  news_checked_at     timestamptz,
  updated_at        timestamptz not null default now(),
  -- a six-digit code is the ticker of a BSE-only company and nothing else is, so the two columns always agree
  constraint stocks_bse_ticker check ((exchange = 'BSE') = (ticker ~ '^[0-9]{6}$')),
  constraint stocks_bse_segment check ((exchange = 'BSE') = (segment = 'B'))
);
create index if not exists stocks_name_idx on public.stocks (lower(name));

-- ---------------------------------------------------------------------------------------------------------------
-- Watchlist rows. list_scope 'personal' belongs to one member; 'desk' is the shared Desk Core list (admins only).
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.watchlist_items (
  id         bigint generated always as identity primary key,
  user_id    uuid not null default auth.uid() references auth.users (id) on delete cascade,
  ticker     text not null references public.stocks (ticker) on delete cascade,
  list_scope text not null default 'personal' check (list_scope in ('personal', 'desk')),
  group_name text not null default 'Core' check (char_length(group_name) between 1 and 40),
  notes      text not null default '' check (char_length(notes) <= 280),
  added_at   timestamptz not null default now()
);
create unique index if not exists watchlist_personal_uq on public.watchlist_items (user_id, ticker) where list_scope = 'personal';
create unique index if not exists watchlist_desk_uq on public.watchlist_items (ticker) where list_scope = 'desk';
create index if not exists watchlist_ticker_idx on public.watchlist_items (ticker);

-- Keeps a member's list (and the shared one) to a size the free tier and the page can carry comfortably.
create or replace function public.watchlist_cap()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  n integer;
begin
  if new.list_scope = 'personal' then
    select count(*) into n from public.watchlist_items where list_scope = 'personal' and user_id = new.user_id;
    if n >= 60 then
      raise exception 'A personal watchlist holds at most 60 stocks' using errcode = 'check_violation';
    end if;
  else
    select count(*) into n from public.watchlist_items where list_scope = 'desk';
    if n >= 100 then
      raise exception 'The Desk Core list holds at most 100 stocks' using errcode = 'check_violation';
    end if;
  end if;
  return new;
end;
$$;

drop trigger if exists watchlist_cap_trg on public.watchlist_items;
create trigger watchlist_cap_trg
  before insert on public.watchlist_items
  for each row execute function public.watchlist_cap();

-- ---------------------------------------------------------------------------------------------------------------
-- Exchange announcements, outlet news and the grounded AI brief. All three are written by the workers only.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.announcements (
  id           bigint generated always as identity primary key,
  ticker       text not null references public.stocks (ticker) on delete cascade,
  source       text not null check (source in ('bse', 'nse', 'screener')),
  source_hash  text not null unique check (source_hash ~ '^[0-9a-f]{64}$'),
  title        text not null check (char_length(title) between 1 and 300),
  category     text check (category is null or char_length(category) <= 80),
  detail       text check (detail is null or char_length(detail) <= 400),
  -- A direct link to the exchange's own PDF. Only https links on the exchanges' own domains are accepted, so a
  -- poisoned feed cannot plant a link to any other site. The PDF itself is never copied or stored here.
  pdf_url      text check (pdf_url is null or (
                 char_length(pdf_url) <= 500
                 and pdf_url ~ '^https://([a-z0-9-]+\.)*(bseindia\.com|nseindia\.com|nseindia\.in)(/[^[:space:]<>"'']*)?$'
               )),
  published_at timestamptz not null,
  fetched_at   timestamptz not null default now()
);
create index if not exists announcements_ticker_idx on public.announcements (ticker, published_at desc);
create index if not exists announcements_published_idx on public.announcements (published_at);

create table if not exists public.news_items (
  id           bigint generated always as identity primary key,
  ticker       text not null references public.stocks (ticker) on delete cascade,
  source_hash  text not null unique check (source_hash ~ '^[0-9a-f]{64}$'),
  outlet       text check (outlet is null or char_length(outlet) <= 80),
  title        text not null check (char_length(title) between 1 and 300),
  snippet      text check (snippet is null or char_length(snippet) <= 300),
  url          text not null check (char_length(url) <= 1000 and url ~ '^https?://[^[:space:]<>"'']+$'),
  published_at timestamptz not null,
  fetched_at   timestamptz not null default now()
);
create index if not exists news_ticker_idx on public.news_items (ticker, published_at desc);
create index if not exists news_published_idx on public.news_items (published_at);

-- One AI brief per stock per day. bullets is [{"t": "<sentence>", "c": [<source index>, ...]}, ...] and sources_json
-- is [{"k": "ann" | "news", "id": <row id>, "l": "<label>", "u": "<link>"}, ...]; every bullet must cite a source.
create table if not exists public.stock_briefs (
  ticker       text not null references public.stocks (ticker) on delete cascade,
  brief_date   date not null,
  catalyst_tag text not null check (catalyst_tag in ('Earnings', 'Order Win', 'Regulatory', 'Corporate Action', 'Sector News', 'No Update')),
  bullets      jsonb not null default '[]'::jsonb check (jsonb_typeof(bullets) = 'array' and jsonb_array_length(bullets) <= 6),
  sources_json jsonb not null default '[]'::jsonb check (jsonb_typeof(sources_json) = 'array' and jsonb_array_length(sources_json) <= 24),
  input_hash   text not null check (char_length(input_hash) between 16 and 64),
  model        text not null check (char_length(model) <= 80),
  updated_at   timestamptz not null default now(),
  primary key (ticker, brief_date)
);

-- A company listed only on BSE has no NSE symbol, so it cannot be found by search. Any member may add one by its
-- six-digit scrip code, and the workers then fill it in from Screener. Done in a function (not by letting members
-- insert into stocks) so the shared table stays writable by the workers alone, and so the count is capped.
create or replace function public.add_bse_stock(p_code text, p_name text)
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
  code text := btrim(coalesce(p_code, ''));
  nm   text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
begin
  if (select auth.uid()) is null then
    raise exception 'Sign in first' using errcode = 'insufficient_privilege';
  end if;
  if code !~ '^[0-9]{6}$' then
    raise exception 'A BSE scrip code is six digits' using errcode = 'check_violation';
  end if;
  if char_length(nm) not between 2 and 120 then
    raise exception 'Give the company name (2 to 120 characters)' using errcode = 'check_violation';
  end if;
  if (select count(*) from public.stocks where exchange = 'BSE') >= 500 then
    raise exception 'Too many BSE-only companies are already tracked' using errcode = 'check_violation';
  end if;
  insert into public.stocks (ticker, exchange, segment, name, bse_code, screener_url)
  values (code, 'BSE', 'B', nm, code, 'https://www.screener.in/company/' || code || '/')
  on conflict (ticker) do nothing;
  return code;
end;
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security. Everything is locked first; then each policy opens exactly one door.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.profiles        enable row level security;
alter table public.stocks          enable row level security;
alter table public.watchlist_items enable row level security;
alter table public.announcements   enable row level security;
alter table public.news_items      enable row level security;
alter table public.stock_briefs    enable row level security;

drop policy if exists profiles_read on public.profiles;
create policy profiles_read on public.profiles for select to authenticated using (true);

drop policy if exists profiles_own on public.profiles;
create policy profiles_own on public.profiles for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

drop policy if exists stocks_read on public.stocks;
create policy stocks_read on public.stocks for select to authenticated using (true);

drop policy if exists ann_read on public.announcements;
create policy ann_read on public.announcements for select to authenticated using (true);

drop policy if exists news_read on public.news_items;
create policy news_read on public.news_items for select to authenticated using (true);

drop policy if exists brief_read on public.stock_briefs;
create policy brief_read on public.stock_briefs for select to authenticated using (true);

-- A member sees the shared Desk Core list and their own rows, and nobody else's.
drop policy if exists wl_read on public.watchlist_items;
create policy wl_read on public.watchlist_items for select to authenticated
  using (list_scope = 'desk' or user_id = (select auth.uid()));

-- A member adds to their own list; only an admin adds to the Desk Core list. user_id cannot be chosen by the
-- member (it is not an insertable column) and must equal the caller either way.
drop policy if exists wl_add on public.watchlist_items;
create policy wl_add on public.watchlist_items for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and (list_scope = 'personal' or (list_scope = 'desk' and (select public.is_admin())))
  );

-- Edits and removals follow the same rule as adds. The WITH CHECK is explicit so a row can never be edited
-- into one the caller could not have inserted.
drop policy if exists wl_edit on public.watchlist_items;
create policy wl_edit on public.watchlist_items for update to authenticated
  using (
    (list_scope = 'personal' and user_id = (select auth.uid()))
    or (list_scope = 'desk' and (select public.is_admin()))
  )
  with check (
    (list_scope = 'personal' and user_id = (select auth.uid()))
    or (list_scope = 'desk' and (select public.is_admin()))
  );

drop policy if exists wl_del on public.watchlist_items;
create policy wl_del on public.watchlist_items for delete to authenticated
  using (
    (list_scope = 'personal' and user_id = (select auth.uid()))
    or (list_scope = 'desk' and (select public.is_admin()))
  );

-- ---------------------------------------------------------------------------------------------------------------
-- Privileges. Start from nothing for the two browser-facing roles, then grant back the minimum.
-- ---------------------------------------------------------------------------------------------------------------
revoke all on public.profiles, public.stocks, public.watchlist_items, public.announcements, public.news_items, public.stock_briefs
  from anon, authenticated;

grant select on public.profiles, public.stocks, public.announcements, public.news_items, public.stock_briefs to authenticated;
grant update (display_name) on public.profiles to authenticated;

grant select, delete on public.watchlist_items to authenticated;
grant insert (ticker, list_scope, group_name, notes) on public.watchlist_items to authenticated;
grant update (group_name, notes) on public.watchlist_items to authenticated;

-- The workers' role. (On Supabase these are already in place; repeating them is harmless.)
grant select, insert, update, delete on
  public.profiles, public.stocks, public.watchlist_items, public.announcements, public.news_items, public.stock_briefs
  to service_role;

-- Functions: nothing is callable by anon. Members may call is_admin and add_bse_stock; the trigger functions are
-- fired by the database and need no EXECUTE grant for anyone.
revoke all on function public.handle_new_user() from public, anon, authenticated;
revoke all on function public.watchlist_cap() from public, anon, authenticated;
revoke all on function public.is_admin() from public, anon;
revoke all on function public.add_bse_stock(text, text) from public, anon;
grant execute on function public.is_admin() to authenticated, service_role;
grant execute on function public.add_bse_stock(text, text) to authenticated;
