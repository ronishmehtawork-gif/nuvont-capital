-- Database function privileges, tightened after the Supabase security advisor flagged three functions. Run once; safe to run again.
--
--   rls_auto_enable()   An event-trigger function: Postgres runs it by itself when a table is created, and nobody ever calls it. It had been
--                       left executable by everyone, including signed-out visitors. Now only its owner and the service role can call it.
--                       (Firing an event trigger does not need the caller to hold EXECUTE, so new tables still get row-level security.)
--   is_admin()          Deliberately left executable by signed-in members: the row-level-security policies call it as the member, so
--                       taking it away would lock admins out of their own writes. It returns only the caller's own flag. Signed-out
--                       visitors never could run it, and still cannot.
--   add_bse_stock()     Deliberately left executable by signed-in members: it is how a team member adds a stock. It refuses a signed-out
--                       caller, validates the code and name, and is rate-limited per member through public.stock_add_log.
-- The advisor will keep listing the last two as "executable by signed-in users"; that is the intended design, not a gap.

revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
revoke execute on function public.is_admin() from public, anon;
revoke execute on function public.add_bse_stock(text, text) from public, anon;
grant  execute on function public.is_admin() to authenticated, service_role;
grant  execute on function public.add_bse_stock(text, text) to authenticated, service_role;
