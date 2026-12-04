// Runs the live-quotes Edge Function's own code (supabase/functions/live-quotes/core.ts) against a made-up Supabase, Upstox and Yahoo.
// Every ticker, name and price below is invented. Prints {scenario: observations} as JSON for tests/test_live_quotes.py.
import * as core from "../supabase/functions/live-quotes/core.ts";

const SUPA = "https://example-project.supabase.co";
const TOKEN = "UPSTOX-TOKEN-" + "x".repeat(40);
const SECRET = "sb_secret_" + "s".repeat(24);
const PUB = "sb_publishable_" + "p".repeat(24);
const MEMBER = "aaaaaaaa.bbbbbbbb.cccccccc";
const OTHER = "jjjjjjjj.kkkkkkkk.llllllll";
const ANON = "dddddddd.eeeeeeee.ffffffff";
const FRI_1030 = Date.UTC(2026, 11, 4, 5, 0, 0);          // Friday 4 Dec 2026, 10:30 IST
const SAT_NOON = Date.UTC(2026, 11, 5, 6, 30, 0);         // Saturday 5 Dec 2026, 12:00 IST
const FRI_1600 = Date.UTC(2026, 11, 4, 10, 30, 0);        // Friday 16:00 IST (equities shut, MCX open)

const STOCKS = {
  ACME:   { ticker: "ACME", name: "Acme Test Ltd", exchange: "NSE", segment: "M", series: "EQ", upstox_key: "NSE_EQ|INE000A01011", asset_class: "EQUITY" },
  BETA:   { ticker: "BETA", name: "Beta Test Ltd", exchange: "NSE", segment: "M", series: "EQ", upstox_key: "NSE_EQ|INE000B01012", asset_class: "EQUITY" },
  NOKEY:  { ticker: "NOKEY", name: "Nokey Test Ltd", exchange: "NSE", segment: "M", series: "EQ", asset_class: "EQUITY" },
  SMEX:   { ticker: "SMEX", name: "Smex Test Ltd", exchange: "NSE", segment: "S", series: "SM", asset_class: "EQUITY" },
  "500999": { ticker: "500999", name: "Bse Test Ltd", exchange: "BSE", segment: "B", bse_symbol: "BSETEST", bse_code: "500999", asset_class: "EQUITY" },
  "IDX-NIFTY50": { ticker: "IDX-NIFTY50", name: "Nifty 50", exchange: "BENCH", segment: "X", asset_class: "INDEX", unit_label: "pts", upstox_key: "NSE_INDEX|Nifty 50" },
  "IDX-NIFTYIT": { ticker: "IDX-NIFTYIT", name: "Nifty IT", exchange: "BENCH", segment: "X", asset_class: "INDEX", unit_label: "pts" },
  "CMD-GOLD": { ticker: "CMD-GOLD", name: "Gold", exchange: "BENCH", segment: "X", asset_class: "COMMODITY", unit_label: "USD/oz", upstox_key: "MCX_FO|477904" },
  "CMD-BRENT": { ticker: "CMD-BRENT", name: "Brent crude", exchange: "BENCH", segment: "X", asset_class: "COMMODITY", unit_label: "USD/bbl" },
};
const UPSTOX = {
  "NSE_EQ|INE000A01011": { name: "NSE_EQ:ACME", ltp: 379.95, open: 370.0, high: 381.5, low: 368.2, prev: 364.0, volume: 125000, avg: 374.1, ucl: 400.0, lcl: 328.0, yh: 410, yl: 250 },
  "NSE_EQ|INE000B01012": { name: "NSE_EQ:BETA", ltp: 1500.5, open: 1490, high: 1510, low: 1488, prev: 1480, volume: 5000, avg: 1500, ucl: 1628, lcl: 1332 },
  "NSE_INDEX|Nifty 50": { name: "NSE_INDEX:Nifty 50", ltp: 26050.4, open: 26000.0, high: 26100, low: 25950, prev: 26000.0 },
  "MCX_FO|477904": { name: "MCX_FO:GOLD26DECFUT", ltp: 126500, open: 126000, high: 126800, low: 125900, prev: 125800 },
};
const entry = (key, u) => ({
  instrument_token: key, last_price: u.ltp, last_trade_time: "1796358000000",
  live_ohlc: { open: u.open, high: u.high, low: u.low, close: u.ltp, volume: u.volume ?? 0, ts: 1796358000000 }, prev_ohlc: { close: u.prev },
  volume: u.volume, average_price: u.avg, upper_circuit_limit: u.ucl, lower_circuit_limit: u.lcl, year_high: u.yh, year_low: u.yl, net_change: u.ltp - u.prev,
  prev_close_price: u.prev,
});

const day = 86400, istDayStart = (ms) => Math.floor((ms / 1000 + 19800) / 86400) * 86400 - 19800;
/** A one-month daily Yahoo chart whose session day is `nowMs`'s day: three earlier days, then a (duplicated) bar for the session day, a stale chartPreviousClose. */
function yahooChart(nowMs, o) {
  const t0 = istDayStart(nowMs), ts = [], op = [], cl = [], hi = [], lo = [];
  const add = (t, a, c, h, l) => { ts.push(t); op.push(a); cl.push(c); hi.push(h); lo.push(l); };
  add(t0 - 3 * day + 34200, 340, 344, 346, 338);
  add(t0 - 2 * day + 34200, 344, 346.75, 347, 343);
  add(t0 - 1 * day + 34200, 350, o.prev, o.prev + 3, o.prev - 4);
  add(t0 + 34200, o.open, o.ltp - 1, o.ltp + 2, o.open - 3);        // the session day's bar...
  add(t0 + 34200, o.open, o.ltp, o.ltp + 2, o.open - 3);            // ...and its duplicate, later in the day
  return JSON.stringify({ chart: { result: [{ meta: { currency: o.currency ?? "INR", gmtoffset: 19800, regularMarketPrice: o.ltp, regularMarketTime: Math.floor(nowMs / 1000) - 60, chartPreviousClose: 346.75,
    regularMarketDayHigh: o.ltp + 2, regularMarketDayLow: o.open - 3, fiftyTwoWeekHigh: 410, fiftyTwoWeekLow: 250, regularMarketVolume: 98765 }, timestamp: ts, indicators: { quote: [{ open: op, close: cl, high: hi, low: lo }] } }] } });
}

function world(cfg = {}) {
  const w = { now: cfg.now ?? FRI_1030, calls: [], upserts: [], upstoxStatus: cfg.upstoxStatus ?? 200, quotes404: !!cfg.quotes404, users: { [MEMBER]: { id: "u-1", role: "authenticated" }, [OTHER]: { id: "u-3", role: "authenticated" }, [ANON]: { id: "u-2", role: "authenticated", is_anonymous: true } },
    watched: cfg.watched ?? ["ACME", "BETA", "NOKEY"], seen: cfg.seen ?? {}, seenStatus: cfg.seenStatus ?? 200, stored: { ...STOCKS }, yahoo: cfg.yahoo ?? {} };
  const env = () => ({ SUPABASE_URL: SUPA, UPSTOX_ANALYTICS_TOKEN: cfg.noToken ? undefined : TOKEN, PUBLISHABLE_KEY: PUB, SECRET_KEY: cfg.noSecret ? undefined : SECRET });
  const fetch = async (input, init = {}) => {
    const url = String(input), h = Object.fromEntries(Object.entries(init.headers ?? {}).map(([k, v]) => [k.toLowerCase(), v]));
    w.calls.push({ url, method: init.method ?? "GET", headers: h, body: init.body });
    const json = (status, b) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
    if (url.startsWith(`${SUPA}/auth/v1/user`)) {
      const t = /^Bearer (\S+)$/.exec(h.authorization ?? "")?.[1], u = w.users[t];
      return u && h.apikey === PUB ? json(200, u) : json(401, { msg: "invalid" });
    }
    if (url.startsWith(`${SUPA}/rest/v1/watchlist_items`)) {
      if (h.apikey === PUB) {                                  // asked with a member's own token: row-level security shows the desk list and that member's own list
        const t = /^Bearer (\S+)$/.exec(h.authorization ?? "")?.[1];
        if (!w.users[t]) return json(401, { message: "invalid" });
        if (w.seenStatus !== 200) return json(w.seenStatus, {});
        return json(200, (w.seen[t] ?? w.watched).map((ticker) => ({ ticker })));
      }
      return json(200, w.watched.map((ticker) => ({ ticker })));       // asked with the secret key: every member's list
    }
    if (url.startsWith(`${SUPA}/rest/v1/stocks?on_conflict=ticker`)) { w.upserts.push(JSON.parse(init.body)); return new Response(null, { status: 201 }); }
    if (url.startsWith(`${SUPA}/rest/v1/stocks`)) {
      const u = new URL(url), t = u.searchParams.get("ticker"), a = u.searchParams.get("asset_class");
      if (t) { const names = [...t.matchAll(/"([^"]+)"/g)].map((m) => m[1]); return json(200, names.map((n) => w.stored[n]).filter(Boolean)); }
      if (a) return json(200, Object.values(w.stored).filter((s) => s.asset_class !== "EQUITY"));
    }
    if (url.startsWith("https://api.upstox.com/v3/market-quote/")) {
      if (h.authorization !== `Bearer ${TOKEN}`) return json(401, { status: "error" });
      if (w.upstoxStatus !== 200) return json(w.upstoxStatus, { status: "error" });
      const isQuotes = url.includes("/quotes?");
      if (isQuotes && w.quotes404) return json(404, { status: "error" });
      const keys = decodeURIComponent(new URL(url).searchParams.get("instrument_key") ?? "").split(",");
      const data = {};
      for (const k of keys) if (UPSTOX[k]) data[UPSTOX[k].name] = entry(k, UPSTOX[k]);
      return json(200, { status: "success", data });
    }
    if (url.startsWith("https://query1.finance.yahoo.com/v8/finance/chart/")) {
      const sym = decodeURIComponent(url.split("/chart/")[1].split("?")[0]), o = w.yahoo[sym];
      return o ? new Response(yahooChart(w.now, o), { status: 200 }) : new Response("{}", { status: 404 });
    }
    return json(404, {});
  };
  const deps = { fetch, now: () => w.now, env };
  const call = async (method, path, { token = MEMBER, body } = {}) => {
    const headers = { "Content-Type": "application/json" };
    if (token) headers.authorization = `Bearer ${token}`;
    const r = await core.handle(new Request(`https://fn.example${path}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }), deps);
    const text = await r.text();
    let b = null; try { b = JSON.parse(text); } catch { /* none */ }
    return { status: r.status, body: b, text, headers: Object.fromEntries(r.headers) };
  };
  return { w, call, deps };
}
const hits = (w, part) => w.calls.filter((c) => c.url.includes(part)).length;
const rowsOf = (w) => w.upserts.flat();
const out = {};

// ------------------------------------------------------------------------------------------------- auth ----
{
  core.resetCaches(); const x = world();
  const none = await x.call("GET", "/", { token: null });
  const pub = await x.call("GET", "/", { token: PUB });
  const anon = await x.call("GET", "/", { token: ANON });
  const bad = await x.call("GET", "/", { token: "gggggggg.hhhhhhhh.iiiiiiii" });
  const opt = await core.handle(new Request("https://fn.example/", { method: "OPTIONS" }), x.deps);
  const put = await x.call("DELETE", "/");
  out.auth_refused = { none: none.status, none_body: none.body, pub: pub.status, anon: anon.status, bad: bad.status, put: put.status, opt: opt.status,
    opt_cors: opt.headers.get("access-control-allow-headers"), upstream_after_refusals: x.w.calls.filter((c) => !c.url.includes("/auth/v1/user")).length };
}
{
  core.resetCaches(); const x = world();
  const a = await x.call("GET", "/"); x.w.now += 20_000; const b = await x.call("GET", "/");
  out.auth_member = { first: a.status, second: b.status, auth_calls: hits(x.w, "/auth/v1/user") };
  x.w.now += 61_000; await x.call("GET", "/");
  out.auth_member.auth_calls_after_minute = hits(x.w, "/auth/v1/user");
}
// ------------------------------------------------------------------------------------------------ batch ----
{
  core.resetCaches(); const x = world();
  const r = await x.call("GET", "/");
  const up = x.w.calls.filter((c) => c.url.startsWith("https://api.upstox.com"));
  const keys = decodeURIComponent(new URL(up[0].url).searchParams.get("instrument_key")).split(",").sort();
  const rest = x.w.calls.filter((c) => c.url.startsWith(`${SUPA}/rest/v1/`) && c.headers.apikey !== PUB);
  const asMember = x.w.calls.filter((c) => c.url.startsWith(`${SUPA}/rest/v1/`) && c.headers.apikey === PUB);
  out.batch_member_reads = { n: asMember.length, only_lists: asMember.every((c) => c.url.includes("/rest/v1/watchlist_items?")), bearer_is_member: asMember.every((c) => c.headers.authorization === `Bearer ${MEMBER}`) };
  out.batch = { status: r.status, ok: r.body.ok, count: r.body.count, wrote: r.body.wrote, tickers: Object.keys(r.body.quotes).sort(), upstox_calls: up.length, upstox_url_path: new URL(up[0].url).pathname, keys,
    acme: r.body.quotes.ACME, gold: r.body.quotes["CMD-GOLD"], nifty: r.body.quotes["IDX-NIFTY50"], token_in_body: r.text.includes(TOKEN), secret_in_body: r.text.includes(SECRET),
    rest_apikey_secret: rest.every((c) => c.headers.apikey === SECRET), rest_has_bearer: rest.some((c) => "authorization" in c.headers), upsert_batches: x.w.upserts.length,
    upstox_bearer: up.every((c) => c.headers.authorization === `Bearer ${TOKEN}`), upstox_in_url: up.some((c) => c.url.includes(TOKEN)),
    cache_control: r.headers["cache-control"], rows: rowsOf(x.w).map((q) => ({ ticker: q.ticker, quote_source: q.quote_source, unit_label: q.unit_label, asset_class: q.asset_class, name: q.name, exchange: q.exchange, segment: q.segment })) };
  x.w.now += 5_000; const c = await x.call("GET", "/");
  const callsAfterCache = x.w.calls.filter((q) => q.url.startsWith("https://api.upstox.com")).length;
  x.w.now += 6_000; const d = await x.call("GET", "/");           // 11 s after the first: cache expired, but the 2-minute write throttle holds
  const upAfterExpiry = x.w.calls.filter((q) => q.url.startsWith("https://api.upstox.com")).length;
  const batchesAfterExpiry = x.w.upserts.length;
  x.w.now += 120_000; const e = await x.call("GET", "/");
  out.batch_cache = { cached_flag: c.body.cached === true, upstox_after_cache: callsAfterCache, upstox_after_expiry: upAfterExpiry, batches_after_expiry: batchesAfterExpiry, wrote_after_expiry: d.body.wrote,
    batches_after_two_minutes: x.w.upserts.length, wrote_after_two_minutes: e.body.wrote };
}
{
  // Two members share the 10-second cache; each is answered only for the desk list and their own list, plus the indices and commodities.
  core.resetCaches(); const x = world({ watched: ["ACME", "BETA", "NOKEY"], seen: { [MEMBER]: ["ACME"], [OTHER]: ["BETA"] } });
  const a = await x.call("GET", "/");
  const b = await x.call("GET", "/", { token: OTHER });                // within 10 s: served from the cache, filtered for this member
  const upstoxCalls = x.w.calls.filter((c) => c.url.startsWith("https://api.upstox.com")).length;
  const keys = (r) => Object.keys(r.body.quotes).sort();
  core.resetCaches(); const y = world({ watched: ["ACME", "BETA"], seen: { [MEMBER]: ["ACME"] }, seenStatus: 500 });
  const failed = await y.call("GET", "/");
  out.batch_privacy = { a: keys(a), a_count: a.body.count, b: keys(b), b_cached: b.body.cached === true, upstox_calls: upstoxCalls, wrote_all: a.body.wrote,
    upserted: rowsOf(x.w).map((r) => r.ticker).sort(), failed: keys(failed), failed_ok: failed.body.ok, other_in_body: a.text.includes("BETA") };
}
{
  core.resetCaches(); const x = world({ quotes404: true });
  const r = await x.call("GET", "/");
  out.batch_ohlc_fallback = { ok: r.body.ok, count: r.body.count, paths: x.w.calls.filter((c) => c.url.startsWith("https://api.upstox.com")).map((c) => new URL(c.url).pathname),
    interval: x.w.calls.filter((c) => c.url.includes("/ohlc?")).every((c) => new URL(c.url).searchParams.get("interval") === "1d") };
}
{
  core.resetCaches(); const x = world({ upstoxStatus: 401 });
  const r = await x.call("GET", "/");
  out.batch_denied = { status: r.status, ok: r.body.ok, reason: r.body.reason, writes: x.w.upserts.length, token_in_body: r.text.includes(TOKEN) };
  core.resetCaches(); const y = world({ noToken: true }); const q = await y.call("GET", "/");
  out.batch_unconfigured = { status: q.status, ok: q.body.ok, reason: q.body.reason, upstox_calls: y.w.calls.filter((c) => c.url.startsWith("https://api.upstox.com")).length };
}
// ----------------------------------------------------------------------------------------------- on demand ----
{
  core.resetCaches(); const x = world();
  const r = await x.call("POST", "/", { body: { tickers: ["acme", "IDX-NIFTY50", "CMD-GOLD"] } });
  const q = r.body.quotes, row = (t) => rowsOf(x.w).find((z) => z.ticker === t);
  out.ondemand_upstox = { status: r.status, ok: r.body.ok, mode: r.body.mode, tickers: Object.keys(q).sort(), acme: q.ACME, upserts: x.w.upserts.length, row_acme: row("ACME"), row_gold: row("CMD-GOLD"), row_nifty: row("IDX-NIFTY50"),
    yahoo_calls: hits(x.w, "yahoo"), upstox_calls: hits(x.w, "api.upstox.com"), token_in_body: r.text.includes(TOKEN) };
}
{
  core.resetCaches(); const x = world({ now: SAT_NOON });
  const r = await x.call("POST", "/", { body: { tickers: ["ACME"] } });
  out.ondemand_weekend = { ok: r.body.ok, ltp: r.body.quotes.ACME?.ltp, asof: r.body.quotes.ACME?.quote_asof };
  core.resetCaches(); const y = world({ now: FRI_1600 });
  const gold = await y.call("POST", "/", { body: { tickers: ["ACME", "CMD-GOLD"] } });
  out.ondemand_mcx_evening = { acme_asof: gold.body.quotes.ACME.quote_asof, gold_asof: gold.body.quotes["CMD-GOLD"].quote_asof };
}
{
  core.resetCaches();
  const y = { open: 370.0, ltp: 379.95, prev: 364.0 };
  const x = world({ yahoo: { "NOKEY.NS": y, "SMEX-SM.NS": { open: 100, ltp: 104.5, prev: 99 }, "BSETEST.BO": { open: 55, ltp: 56.1, prev: 54 }, "^CNXIT": { open: 38000, ltp: 38120.5, prev: 37900 }, "BZ=F": { open: 80, ltp: 81.2, prev: 79.5, currency: "USD" } } });
  const r = await x.call("GET", "/?tickers=NOKEY,SMEX,500999,IDX-NIFTYIT,CMD-BRENT,NOSUCH");
  const yurls = x.w.calls.filter((c) => c.url.includes("yahoo")).map((c) => decodeURIComponent(c.url.split("/chart/")[1].split("?")[0]));
  const row = (t) => rowsOf(x.w).find((z) => z.ticker === t);
  out.ondemand_yahoo = { status: r.status, got: Object.keys(r.body.quotes).sort(), missing: r.body.missing, yurls, nokey: r.body.quotes.NOKEY, row_nokey: row("NOKEY"), row_bse: row("500999"), row_brent: row("CMD-BRENT"), row_sme: row("SMEX"), row_idx: row("IDX-NIFTYIT"),
    upstox_calls: hits(x.w, "api.upstox.com") };
  out.ondemand_yahoo.stale_chart_previous_close_used = JSON.stringify(rowsOf(x.w)).includes("346.75");
}
{
  core.resetCaches(); const x = world({ upstoxStatus: 429, yahoo: { "ACME.NS": { open: 370, ltp: 379.95, prev: 364 } } });
  const r = await x.call("POST", "/", { body: { tickers: ["ACME"] } });
  out.ondemand_upstox_down = { ok: r.body.ok, source: r.body.quotes.ACME?.quote_source, ltp: r.body.quotes.ACME?.ltp, yahoo_calls: hits(x.w, "yahoo"), upstox_calls: hits(x.w, "api.upstox.com") };
}
{
  core.resetCaches(); const x = world();
  await x.call("POST", "/", { body: { tickers: ["ACME", "BETA"] } });
  const a = { up: hits(x.w, "api.upstox.com"), batches: x.w.upserts.length };
  x.w.now += 4_000; const r2 = await x.call("POST", "/", { body: { tickers: ["ACME"] } });
  const b = { up: hits(x.w, "api.upstox.com"), batches: x.w.upserts.length, cached: r2.body.cached, got: Object.keys(r2.body.quotes) };
  x.w.now += 7_000; const r3 = await x.call("POST", "/", { body: { tickers: ["ACME"] } });
  out.ondemand_cache = { a, b, c: { up: hits(x.w, "api.upstox.com"), batches: x.w.upserts.length, cached: r3.body.cached } };
}
{
  core.resetCaches(); const x = world();
  const many = Array.from({ length: 25 }, (_, i) => `T${i}`);
  const r = await x.call("POST", "/", { body: { tickers: many } });
  const bad = await x.call("POST", "/", { body: { tickers: ["", "bad ticker!", 7] } });
  const unk = await x.call("POST", "/", { body: { tickers: ["NOSUCH"] } });
  const none = await x.call("POST", "/", { body: { tickers: [] } });
  const rest = x.w.calls.find((c) => c.url.includes("/rest/v1/stocks?select") && decodeURIComponent(c.url).includes("T0"));
  out.ondemand_limits = { status: r.status, asked_in_query: (decodeURIComponent(rest.url).match(/"T\d+"/g) ?? []).length, missing_count: r.body.missing.length, bad_status: bad.status, unk_missing: unk.body.missing, unk_quotes: unk.body.quotes, empty_status: none.status,
    parse: core.parseTickers(new URL("https://x/?tickers=a,b,a,%20c"), { tickers: ["d", "a"] }) };
}
// -------------------------------------------------------------------------------------------- the pieces ----
{
  const text = JSON.stringify({ status: "success", data: { "NSE_EQ:ACME": { instrument_token: "NSE_EQ|INE000A01011", last_price: 100, ohlc: { open: 98, high: 101, low: 97, close: 100 }, net_change: 2, upper_circuit_limit: 90, lower_circuit_limit: 110 }, "NSE_EQ:ZERO": { last_price: 0 } } });
  const q = core.parseUpstox(text);
  out.normalize = { keys: Object.keys(q).sort(), acme: q["NSE_EQ|INE000A01011"], error_body: core.parseUpstox(JSON.stringify({ status: "error" })), not_json: core.parseUpstox("nope") };
  out.clock = { open_fri_1030: core.marketOpen(FRI_1030, false), open_sat: core.marketOpen(SAT_NOON, false), eq_fri_1600: core.marketOpen(FRI_1600, false), mcx_fri_1600: core.marketOpen(FRI_1600, true), mcx_sat: core.marketOpen(SAT_NOON, true),
    last_close_sat: new Date(core.lastClose(SAT_NOON, false)).toISOString(), last_close_mcx_sat: new Date(core.lastClose(SAT_NOON, true)).toISOString(), last_close_fri_1600: new Date(core.lastClose(FRI_1600, false)).toISOString() };
  out.yahoo_names = { sme: core.yahooNames(STOCKS.SMEX), main: core.yahooNames(STOCKS.NOKEY), bse: core.yahooNames(STOCKS["500999"]), idx: core.yahooNames(STOCKS["IDX-NIFTY50"]), cmd: core.yahooNames(STOCKS["CMD-BRENT"]) };
  const yq = core.parseYahoo(yahooChart(FRI_1030, { open: 370, ltp: 379.95, prev: 364 }), true);
  out.parse_yahoo = { yq, usd_refused_for_equity: core.parseYahoo(yahooChart(FRI_1030, { open: 1, ltp: 2, prev: 1, currency: "USD" }), true), usd_ok_for_bench: !!core.parseYahoo(yahooChart(FRI_1030, { open: 1, ltp: 2, prev: 1, currency: "USD" }), false), junk: core.parseYahoo("{}", true) };
}
console.log(JSON.stringify(out));
