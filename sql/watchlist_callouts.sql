-- Nuvont Team Watchlist, part 6: Team call-outs, short factual notes the eight members share about a stock or one of its items.
--
-- Run this once in the Supabase SQL editor AFTER sql/watchlist_schema.sql and sql/watchlist_blocks.sql (Dashboard > SQL
-- Editor > New query > paste > Run). It is safe to run again: every statement is idempotent. No existing row is touched.
--
-- What it adds
--   * team_callouts           one row per call-out: who wrote it, which stock, a topic, a note of 3 to 280 characters, and
--                             optionally ONE existing announcement, news item or block deal it is about. Members can read all of
--                             them; each member writes only their own; a desk admin can archive or delete anyone's.
--   * profiles.callouts_seen_at   when this member last opened the Team call-outs list, kept in the database so the "new since
--                             your last visit" badge is the same on every device. A member can move it forward on their own row
--                             and nothing else on the profile (is_admin stays out of reach, as before).
--   * callout_has_advice(text)    the guard used by the table: a note with an unmistakable investment-advice phrase is refused.
--
-- What a call-out can NOT hold: a web address or a file or an image that a member typed (the link under a call-out is copied by
-- the database from the real source row and nowhere else), a priority or urgency level (topic is a fixed neutral list), or a
-- phrase that tells somebody what to do with a share. "Buyback" and "BUY side" are facts and are allowed.
--
-- Limits (the page shows the same ones): at most 30 OPEN call-outs per member (archived ones do not count), one open call-out
-- per member, stock and linked item, and the same note cannot be posted twice for one stock while the first is open. The daily
-- worker deletes call-outs older than 180 days.
--
-- Who can do what: signed-in members read every row; they insert only as themselves and only on a stock that is on their own
-- list or on Desk Core; they edit the topic, the note and the archived state of their own rows and delete their own rows; admins
-- may archive or delete any row but cannot rewrite someone else's words. anon gets nothing. The workers (secret key, service_role)
-- bypass RLS.
--
-- Size: about half a kilobyte a row (measured in tests/test_watchlist_callouts_sql.py on a local PostgreSQL), so even 8 members
-- keeping the 30-row limit full for the whole 180 days is a few megabytes at most.

-- ---------------------------------------------------------------------------------------------------------------
-- The advice guard. Plain words are not enough to judge a note, so this looks only for phrases that are unmistakable:
-- "buy now", "sell on dips", "should sell", "strong buy", "buy rating", "I recommend", "target price", "TP 1500", "stop loss",
-- "book profits", "go long", "guaranteed returns", "multibagger". It leaves "buyback", "buy-back", "BUY side" and plain
-- facts alone ("Board approved a buyback of 250 crore", "block deal: BUY side 12,50,000 shares"). Unusual space characters (a
-- non-breaking space, for one) are read as ordinary spaces first, so they cannot be used to split a phrase.
-- ---------------------------------------------------------------------------------------------------------------
create or replace function public.callout_has_advice(t text)
returns boolean
language sql
immutable
parallel safe
set search_path = ''
as $$
  select coalesce(regexp_replace(t, '[\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]', ' ', 'g') ~* (
       '\y(buy|sell)(ing)?\s+(now|today|tomorrow|immediately|aggressively|this\s+(stock|dip)|the\s+dips?|on\s+(dips?|rise|rises|rally|rallies|decline|declines|weakness|strength))\y'
    || '|\y(buy|sell)(ing)?\s+(below|above|near|around)\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]'
    || '|\y(should|ought\s+to|time\s+to|better\s+to|worth|advise\s+to|advised\s+to|recommend(ed)?\s+to|suggest(ed)?\s+to)\s+(buy|buying|sell|selling|accumulate|accumulating|short|shorting)\y(?![\s-]*back)'
    || '|\y(strong|top|best|good|great|safe|sure|fresh)\s*(buy|sell|hold)\y(?!-?\s*off)'
    || '|\y(buy|sell|hold|accumulate)\s+(rating|call|recommendation)\y'
    || '|\y(i|we)\s+(recommend|advise|suggest)\y'
    || '|\yrecommend(ation|ations|ed)?\s*[:-]?\s*(to\s+)?(buy|sell|hold|accumulate)\y'
    || '|\y(target\s+price|price\s+target)\y'
    || '|\ytarget\s*(of|:|=|at)\s*(rs\.?\s*|₹\s*|inr\s*)[0-9]'
    || '|\ytp\s*(of|:|=)?\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]{2,}'
    || '|\y(stop[\s-]*loss|stoploss)\y'
    || '|\ysl\s*(:|=|at)\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]'
    || '|\y(accumulation\s+zone|book\s+profits?|exit\s+now|go\s+(long|short)|enter\s+(long|short)|add\s+on\s+(dips?|declines?))\y'
    || '|\y(guaranteed|assured|sure[\s-]*shot|risk[\s-]*free)\s+(returns?|profits?|gains?)\y'
    || '|\ymulti[\s-]*bagger\y'
  ), false);
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- The table.
-- ---------------------------------------------------------------------------------------------------------------
create table if not exists public.team_callouts (
  id          bigint generated always as identity primary key,
  -- The author. References profiles so one query can read a call-out together with the author's name.
  user_id     uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  ticker      text not null references public.stocks (ticker) on delete cascade,
  topic       text not null check (topic in ('results', 'orders', 'concall', 'governance', 'action', 'rating', 'clarify', 'block', 'news', 'other')),
  note        text not null check (char_length(btrim(note)) between 3 and 280 and char_length(note) <= 280 and not public.callout_has_advice(note)),
  -- The one real row this call-out is about, if any. A row is checked against the stock when the call-out is written; it may
  -- be deleted later (announcements are kept for a year), so there is no foreign key: the link below stays.
  ref_kind    text check (ref_kind in ('announcement', 'news', 'block_deal')),
  ref_id      bigint,
  -- Copied from the source row by the trigger below, never typed: its title or a plain description, and an https address.
  link_label  text check (link_label is null or char_length(link_label) <= 160),
  link_url    text check (link_url is null or (char_length(link_url) <= 1000 and link_url ~ '^https://[^[:space:]<>"'']+$')),
  archived_at timestamptz,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  check ((ref_kind is null) = (ref_id is null)),
  check (ref_kind is not null or (link_label is null and link_url is null))
);

create index if not exists team_callouts_ticker_idx  on public.team_callouts (ticker, created_at desc);
create index if not exists team_callouts_user_idx    on public.team_callouts (user_id, created_at desc);
create index if not exists team_callouts_created_idx on public.team_callouts (created_at desc);
create index if not exists team_callouts_updated_idx on public.team_callouts (updated_at);
-- One open call-out per member, stock and linked item; and no open duplicate of the same plain note on one stock.
create unique index if not exists team_callouts_dup_ref_uq  on public.team_callouts (user_id, ticker, ref_kind, ref_id) where ref_kind is not null and archived_at is null;
create unique index if not exists team_callouts_dup_note_uq on public.team_callouts (user_id, ticker, md5(lower(note))) where ref_kind is null and archived_at is null;

-- ---------------------------------------------------------------------------------------------------------------
-- The rules that need a lookup: the linked row must exist and belong to the same stock, its link is copied from it, a member
-- holds at most 30 open call-outs, and an admin can archive but not reword. Runs as the table owner with an empty search_path.
-- ---------------------------------------------------------------------------------------------------------------
create or replace function public.team_callouts_rules()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  actor uuid := auth.uid();
  found_ticker text;
  n integer;
begin
  new.note := btrim(regexp_replace(new.note, '[\s\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+', ' ', 'g'));

  if tg_op = 'INSERT' then
    new.created_at := now();
    new.updated_at := now();
    new.archived_at := null;
  else
    -- Signed-in callers (a null actor is the workers or the dashboard) may change only topic, note and the archived state, and an
    -- admin who is not the author may change only the archived state.
    if actor is not null then
      if new.user_id is distinct from old.user_id or new.ticker is distinct from old.ticker or new.ref_kind is distinct from old.ref_kind
         or new.ref_id is distinct from old.ref_id or new.link_label is distinct from old.link_label or new.link_url is distinct from old.link_url
         or new.created_at is distinct from old.created_at or new.id is distinct from old.id then
        raise exception 'Only the topic, the note and the archived state of a call-out can change' using errcode = 'insufficient_privilege';
      end if;
      if actor <> old.user_id and (new.note is distinct from old.note or new.topic is distinct from old.topic) then
        raise exception 'An admin can archive or delete a call-out but not reword it' using errcode = 'insufficient_privilege';
      end if;
    end if;
    -- The archive time is the server's, never the caller's.
    if new.archived_at is not null then
      new.archived_at := coalesce(old.archived_at, now());
    end if;
    new.updated_at := now();
  end if;

  if tg_op = 'INSERT' then
    -- The link: the row must exist for this very stock; its label and https address are copied, nothing else is accepted.
    if new.ref_kind is null then
      new.link_label := null;
      new.link_url := null;
    elsif new.ref_kind = 'announcement' then
      select a.ticker, left(a.title, 160), a.pdf_url into found_ticker, new.link_label, new.link_url from public.announcements a where a.id = new.ref_id;
    elsif new.ref_kind = 'news' then
      select x.ticker, left(coalesce(nullif(x.outlet, '') || ' · ', '') || x.title, 160), case when x.url like 'https://%' then x.url end
        into found_ticker, new.link_label, new.link_url from public.news_items x where x.id = new.ref_id;
    else
      select b.ticker, 'Block deal ' || to_char(b.deal_on, 'DD Mon YYYY') || ' · ' || b.side || ' side', null
        into found_ticker, new.link_label, new.link_url from public.block_deals b where b.id = new.ref_id;
    end if;
    if new.ref_kind is not null and found_ticker is distinct from new.ticker then
      raise exception 'That item was not found for this stock' using errcode = 'foreign_key_violation';
    end if;
  end if;

  -- At most 30 open call-outs per member. The lock keeps two quick posts from both slipping under the limit.
  if new.archived_at is null and (tg_op = 'INSERT' or old.archived_at is not null) then
    perform pg_advisory_xact_lock(hashtextextended('team_callouts:' || new.user_id::text, 0));
    select count(*) into n from public.team_callouts c where c.user_id = new.user_id and c.archived_at is null and c.id is distinct from new.id;
    if n >= 30 then
      raise exception 'A member can have at most 30 open call-outs. Archive one first' using errcode = 'check_violation';
    end if;
  end if;
  return new;
end;
$$;

drop trigger if exists team_callouts_rules_trg on public.team_callouts;
create trigger team_callouts_rules_trg
  before insert or update on public.team_callouts
  for each row execute function public.team_callouts_rules();

-- ---------------------------------------------------------------------------------------------------------------
-- "Last seen" on the profile: only forward, never in the future, and nothing else on the row moves for a member.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.profiles add column if not exists callouts_seen_at timestamptz;

create or replace function public.profiles_guard()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  -- The column grants already stop a member writing anything but display_name and callouts_seen_at; this refuses it again, in
  -- case a grant is ever widened by mistake. The dashboard and the workers are not members and are not affected.
  if current_user in ('authenticated', 'anon') and (new.id is distinct from old.id or new.is_admin is distinct from old.is_admin or new.created_at is distinct from old.created_at) then
    raise exception 'A member can change only their own name and last-seen time' using errcode = 'insufficient_privilege';
  end if;
  if new.callouts_seen_at is null then
    new.callouts_seen_at := old.callouts_seen_at;
  elsif new.callouts_seen_at is distinct from old.callouts_seen_at then
    new.callouts_seen_at := least(now(), greatest(coalesce(old.callouts_seen_at, '-infinity'::timestamptz), new.callouts_seen_at));
  end if;
  return new;
end;
$$;

drop trigger if exists profiles_guard_trg on public.profiles;
create trigger profiles_guard_trg
  before update on public.profiles
  for each row execute function public.profiles_guard();

-- ---------------------------------------------------------------------------------------------------------------
-- Row-level security and privileges. Locked first, then each door opened once.
-- ---------------------------------------------------------------------------------------------------------------
alter table public.team_callouts enable row level security;

drop policy if exists callouts_read on public.team_callouts;
create policy callouts_read on public.team_callouts for select to authenticated using (true);

-- Insert as yourself, on a stock that is on your own list or on Desk Core.
drop policy if exists callouts_add on public.team_callouts;
create policy callouts_add on public.team_callouts for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and exists (
      select 1 from public.watchlist_items w
      where w.ticker = team_callouts.ticker
        and (w.list_scope = 'desk' or (w.list_scope = 'personal' and w.user_id = (select auth.uid())))
    )
  );

-- Your own rows, or any row for an admin (the trigger above limits an admin to archiving).
drop policy if exists callouts_edit on public.team_callouts;
create policy callouts_edit on public.team_callouts for update to authenticated
  using (user_id = (select auth.uid()) or (select public.is_admin()))
  with check (user_id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists callouts_del on public.team_callouts;
create policy callouts_del on public.team_callouts for delete to authenticated
  using (user_id = (select auth.uid()) or (select public.is_admin()));

revoke all on public.team_callouts from anon, authenticated;
grant select, delete on public.team_callouts to authenticated;
grant insert (ticker, topic, note, ref_kind, ref_id) on public.team_callouts to authenticated;
grant update (topic, note, archived_at) on public.team_callouts to authenticated;
grant select, insert, update, delete on public.team_callouts to service_role;

grant update (callouts_seen_at) on public.profiles to authenticated;

-- Functions: nothing is callable by anon. The advice guard runs inside the table's check for whoever writes; the two
-- trigger functions are fired by the database and need no EXECUTE grant for anyone.
revoke all on function public.callout_has_advice(text) from public, anon;
grant execute on function public.callout_has_advice(text) to authenticated, service_role;
revoke all on function public.team_callouts_rules() from public, anon, authenticated;
revoke all on function public.profiles_guard() from public, anon, authenticated;

-- ---------------------------------------------------------------------------------------------------------------
-- Check it worked (read-only; run it after the statements above). Expect: table_exists true, rls_on true, rows 0 until the
-- first call-out, members_can_insert_user_id false, members_can_update_is_admin false, anon_can_read false, advice_guard_ok true.
-- ---------------------------------------------------------------------------------------------------------------
-- select to_regclass('public.team_callouts') is not null                                                           as table_exists,
--        (select relrowsecurity from pg_class where oid = 'public.team_callouts'::regclass)                        as rls_on,
--        (select count(*) from public.team_callouts)                                                                as rows,
--        has_column_privilege('authenticated', 'public.team_callouts', 'user_id', 'insert')                         as members_can_insert_user_id,
--        has_column_privilege('authenticated', 'public.profiles', 'is_admin', 'update')                            as members_can_update_is_admin,
--        has_table_privilege('anon', 'public.team_callouts', 'select')                                              as anon_can_read,
--        public.callout_has_advice('Strong buy now') and not public.callout_has_advice('Board approved a buyback')  as advice_guard_ok;
