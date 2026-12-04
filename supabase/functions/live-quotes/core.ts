// Nuvont Capital · Team Watchlist · live-quotes (Supabase Edge Function core)
//
// Runtime-agnostic: no Deno globals here, so the same file runs under Deno (index.ts) and under Node in the tests. Everything outside the
// request (fetch, the clock, the environment) is passed in.
//
// What it does
//   * Only a signed-in member may call it: the caller's Supabase access token is checked with Supabase Auth itself (GET /auth/v1/user). A missing,
//     malformed, expired or anonymous token is answered 401. UPSTOX_ANALYTICS_TOKEN is read from the function's secrets and never leaves it.
//   * Batch mode (no tickers): every watched equity that has an Upstox key, the 19 indices and the MCX commodity contracts, in one batched call to
//     Upstox's V3 full market quotes (falling back to the V3 OHLC endpoint). A 10-second in-memory cache is shared by every member, and the quotes are
//     written back to public.stocks at most once every 2 minutes. A member is answered only for the tickers on the desk list and on their OWN list (the
//     database is asked with the member's own token, so row-level security decides), plus the indices and commodities: never another member's list.
//   * On-demand mode ({ tickers: [...] } or ?tickers=A,B; at most 20): the quote of exactly those stocks, indices or commodities, watched or not,
//     from Upstox (works after hours and at weekends: the latest session) and straight from Yahoo Finance when Upstox has no key or no answer. A
//     10-second cache per ticker; the fresh quote is written to public.stocks at once and returned.
//   * Never logs a ticker, a company name or a secret; errors are answered with a short reason code and nothing else.
//
// Prices and circuit limits are rupees per share; index values are points; an MCX commodity is rupees per its contract's unit, a Yahoo commodity
// is in its own US-dollar unit.

export interface Env {
  SUPABASE_URL: string;
  UPSTOX_ANALYTICS_TOKEN?: string;
  PUBLISHABLE_KEY?: string;
  SECRET_KEY?: string;
}
export interface Deps {
  fetch: (input: string, init?: RequestInit) => Promise<Response>;
  now: () => number;
  env: () => Env;
}

export const MAX_TICKERS = 20;
export const CACHE_MS = 10_000;
export const WRITE_EVERY_MS = 120_000;
export const KEYS_PER_CALL = 150;
const AUTH_CACHE_MS = 60_000;
const IST = 19_800;                                   // seconds
const UPSTOX = "https://api.upstox.com";
const V3_QUOTES = `${UPSTOX}/v3/market-quote/quotes`;
const V3_OHLC = `${UPSTOX}/v3/market-quote/ohlc`;
const YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/";
const KEY_RE = /^[A-Z_]{5,12}\|[A-Za-z0-9 &._-]{1,48}$/;
const TICKER_RE = /^[A-Z0-9][A-Z0-9&._-]{0,39}$/;
const TOKEN_RE = /^[A-Za-z0-9._~+/=-]{20,4000}$/;
const JWT_RE = /^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$/;

/** Yahoo's symbol and US-dollar unit for each benchmark (an index has no Yahoo unit: points), and the MCX commodities' rupee unit. */
export const BENCH: Record<string, { yahoo: string; unit: string; mcx?: string }> = {
  "IDX-NIFTY50": { yahoo: "^NSEI", unit: "pts" }, "IDX-SENSEX": { yahoo: "^BSESN", unit: "pts" }, "IDX-NIFTYNXT50": { yahoo: "^NSMIDCP", unit: "pts" },
  "IDX-NIFTY100": { yahoo: "^CNX100", unit: "pts" }, "IDX-NIFTYMID100": { yahoo: "^CRSMID", unit: "pts" }, "IDX-NIFTYSML100": { yahoo: "^CNXSC", unit: "pts" },
  "IDX-INDIAVIX": { yahoo: "^INDIAVIX", unit: "pts" }, "IDX-NIFTYBANK": { yahoo: "^NSEBANK", unit: "pts" }, "IDX-NIFTYIT": { yahoo: "^CNXIT", unit: "pts" },
  "IDX-NIFTYAUTO": { yahoo: "^CNXAUTO", unit: "pts" }, "IDX-NIFTYPHARMA": { yahoo: "^CNXPHARMA", unit: "pts" }, "IDX-NIFTYFMCG": { yahoo: "^CNXFMCG", unit: "pts" },
  "IDX-NIFTYMETAL": { yahoo: "^CNXMETAL", unit: "pts" }, "IDX-NIFTYENERGY": { yahoo: "^CNXENERGY", unit: "pts" }, "IDX-NIFTYREALTY": { yahoo: "^CNXREALTY", unit: "pts" },
  "IDX-NIFTYPSUBANK": { yahoo: "^CNXPSUBANK", unit: "pts" }, "IDX-NIFTYFINSERV": { yahoo: "^CNXFIN", unit: "pts" }, "IDX-NIFTYINFRA": { yahoo: "^CNXINFRA", unit: "pts" },
  "IDX-NIFTYMEDIA": { yahoo: "^CNXMEDIA", unit: "pts" },
  "CMD-GOLD": { yahoo: "GC=F", unit: "USD/oz", mcx: "₹/10 g" }, "CMD-SILVER": { yahoo: "SI=F", unit: "USD/oz", mcx: "₹/kg" },
  "CMD-CRUDEWTI": { yahoo: "CL=F", unit: "USD/bbl", mcx: "₹/bbl" }, "CMD-BRENT": { yahoo: "BZ=F", unit: "USD/bbl" },
  "CMD-NATGAS": { yahoo: "NG=F", unit: "USD/MMBtu", mcx: "₹/mmBtu" }, "CMD-COPPER": { yahoo: "HG=F", unit: "USD/lb", mcx: "₹/kg" },
  "CMD-ALUMINIUM": { yahoo: "ALI=F", unit: "USD/t", mcx: "₹/kg" }, "CMD-COTTON": { yahoo: "CT=F", unit: "USc/lb", mcx: "₹/bale" },
  "CMD-SOYBEAN": { yahoo: "ZS=F", unit: "USc/bu" },
};

// ------------------------------------------------------------------------------------------------ small helpers ----
type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : {});
const num = (v: unknown): number | null => {
  if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
  const f = Number(v);
  return Number.isFinite(f) ? f : null;
};
const price = (v: unknown): number | null => { const f = num(v); return f !== null && f > 0 && f < 1e7 ? Math.round(f * 100) / 100 : null; };
const first = <T>(...v: (T | null | undefined)[]): T | null => { for (const x of v) if (x !== null && x !== undefined) return x; return null; };
const json = (status: number, body: unknown, extra: Record<string, string> = {}): Response =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...extra } });
export const CORS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",           // access is by bearer token, never by cookie, so any page may ask; only a signed-in member is answered
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Max-Age": "600",
  "Vary": "Origin",
};
const istDay = (ms: number): number => Math.floor((ms / 1000 + IST) / 86400);
const dow = (day: number): number => (day + 4) % 7;      // 0 = Sunday (1 Jan 1970 was a Thursday)

export function marketOpen(ms: number, mcx: boolean): boolean {
  const day = istDay(ms), w = dow(day);
  if (w === 0 || w === 6) return false;
  const mins = Math.floor(((ms / 1000 + IST) % 86400) / 60);
  return mcx ? mins >= 540 && mins < 1410 : mins >= 555 && mins < 930;    // 09:00-23:30 for MCX, 09:15-15:30 otherwise
}
export function lastClose(ms: number, mcx: boolean): number {
  const closeMins = mcx ? 1410 : 930;
  let day = istDay(ms);
  const mins = Math.floor(((ms / 1000 + IST) % 86400) / 60);
  if (dow(day) === 0 || dow(day) === 6 || mins < closeMins) day -= 1;
  while (dow(day) === 0 || dow(day) === 6) day -= 1;
  return (day * 86400 - IST + closeMins * 60) * 1000;
}
/** When a price counts as being from: now while the market is open and the instrument traded today, else the close of the last session. */
export function stampAt(tradedMs: number | null, now: number, mcx: boolean): number {
  return marketOpen(now, mcx) && (tradedMs === null || istDay(tradedMs) === istDay(now)) ? now : lastClose(now, mcx);
}

// -------------------------------------------------------------------------------------------------- Upstox ----
export interface Quote {
  ltp: number; prev_close: number | null; day_open: number | null; day_high: number | null; day_low: number | null;
  volume: number | null; vwap: number | null; upper: number | null; lower: number | null; w52_high: number | null; w52_low: number | null;
  traded_ms: number | null; token: string | null;
}
function tradedAt(v: unknown): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = num(v);
  if (n !== null) return n > 0 ? (n > 1e11 ? n : n * 1000) : null;
  const t = Date.parse(String(v));
  return Number.isFinite(t) ? t : null;
}
/** One instrument's Upstox entry as plain figures, or null when it has no usable last price. Read under every name Upstox is known to use. */
export function normalize(v: unknown): Quote | null {
  const e = obj(v);
  const ltp = price(first(e.last_price, e.ltp));
  if (ltp === null) return null;
  const live = Object.keys(obj(e.live_ohlc)).length ? obj(e.live_ohlc) : obj(e.ohlc), prev = obj(e.prev_ohlc), change = num(e.net_change);
  const prev_close = first(price(e.prev_close_price), price(e.prev_close), price(prev.close), change !== null ? price(ltp - change) : null);
  const volume = num(first(num(e.volume), num(live.volume)));
  let upper = price(e.upper_circuit_limit), lower = price(e.lower_circuit_limit);
  if (upper === null || lower === null || upper < lower) { upper = null; lower = null; }
  return {
    ltp, prev_close, day_open: price(live.open), day_high: price(live.high), day_low: price(live.low),
    volume: volume !== null && volume >= 0 ? Math.trunc(volume) : null, vwap: price(e.average_price), upper, lower,
    w52_high: price(first(e.year_high, e.yearHigh, e.week_52_high, e["52_week_high"])), w52_low: price(first(e.year_low, e.yearLow, e.week_52_low, e["52_week_low"])),
    traded_ms: tradedAt(first(e.last_trade_time, e.timestamp, live.ts)), token: typeof e.instrument_token === "string" ? e.instrument_token : null,
  };
}
/** {instrument key: quote} from an answer body (each quote under its own key and under its instrument_token), or null when it is not a success answer. */
export function parseUpstox(text: string): Record<string, Quote> | null {
  let body: unknown;
  try { body = JSON.parse(text); } catch { return null; }
  const b = obj(body);
  if (b.status !== undefined && b.status !== "success") return null;
  const data = obj(b.data);
  if (!Object.keys(data).length && b.data === undefined) return null;
  const out: Record<string, Quote> = {};
  for (const [k, entry] of Object.entries(data)) {
    const q = normalize(entry);
    if (!q) continue;
    out[k] = q;
    if (q.token && KEY_RE.test(q.token)) out[q.token] = q;
  }
  return out;
}
export type UpstoxResult = { quotes: Record<string, Quote>; state: "ok" | "denied" | "limited" | "failed" | "off" };
/** The quotes for a list of instrument keys: V3 full quotes, else the V3 OHLC endpoint; KEYS_PER_CALL keys to a request. */
export async function fetchUpstox(keys: string[], token: string | undefined, deps: Deps): Promise<UpstoxResult> {
  if (!token || !TOKEN_RE.test(token)) return { quotes: {}, state: "off" };
  const list = [...new Set(keys.filter((k) => KEY_RE.test(k)))].sort();
  const quotes: Record<string, Quote> = {};
  let state: UpstoxResult["state"] = "ok";
  for (let i = 0; i < list.length; i += KEYS_PER_CALL) {
    const part = list.slice(i, i + KEYS_PER_CALL).map((k) => encodeURIComponent(k)).join(",");
    let got: Record<string, Quote> | null = null;
    for (const [url, extra] of [[V3_QUOTES, ""], [V3_OHLC, "&interval=1d"]] as const) {
      let r: Response;
      try { r = await deps.fetch(`${url}?instrument_key=${part}${extra}`, { headers: { Accept: "application/json", Authorization: `Bearer ${token}` } }); } catch { state = "failed"; break; }
      if (r.status === 401 || r.status === 403) return { quotes, state: "denied" };
      if (r.status === 429) return { quotes, state: "limited" };
      if (r.status === 404 || r.status === 405 || r.status === 410) continue;      // no such endpoint: try the next
      if (!r.ok) { state = "failed"; break; }
      got = parseUpstox(await r.text());
      if (got) break;
    }
    if (got) Object.assign(quotes, got); else if (state === "ok") state = "failed";
  }
  return { quotes, state: Object.keys(quotes).length ? "ok" : state };
}

// -------------------------------------------------------------------------------------------------- Yahoo ----
export interface YQuote {
  ltp: number; prev_close: number | null; day_open: number | null; day_high: number | null; day_low: number | null;
  w52_high: number | null; w52_low: number | null; volume: number | null; asof_ms: number;
}
/** A quote from Yahoo's 1-month daily chart. The previous close is the close of the newest day BEFORE the session's day (never Yahoo's multi-day
 *  chartPreviousClose); the day's open is the first open Yahoo gives for that day. `inr`: an equity must be quoted in rupees. */
export function parseYahoo(text: string, inr: boolean): YQuote | null {
  let root: Obj;
  try { root = obj(JSON.parse(text)); } catch { return null; }
  const results = obj(root.chart).result;
  const res = obj(Array.isArray(results) ? results[0] : null);
  const meta = obj(res.meta), stamps = res.timestamp as unknown[] | undefined;
  const quoteList = obj(res.indicators).quote;
  const q = obj(Array.isArray(quoteList) ? quoteList[0] : null);
  if (!Array.isArray(stamps)) return null;
  if (inr && meta.currency !== undefined && meta.currency !== null && meta.currency !== "INR") return null;
  const off = num(meta.gmtoffset) ?? IST, dayOf = (t: number) => Math.floor((t + off) / 86400);
  const col = (k: string): unknown[] => (Array.isArray(q[k]) ? (q[k] as unknown[]) : []);
  const close = col("close"), open = col("open"), high = col("high"), low = col("low");
  const raw: { t: number; c: number; o: number | null; h: number | null; l: number | null }[] = [];
  stamps.forEach((t, i) => { const tt = num(t), c = price(close[i]); if (tt !== null && c !== null) raw.push({ t: tt, c, o: price(open[i]), h: price(high[i]), l: price(low[i]) }); });
  raw.sort((a, b) => a.t - b.t);
  const byDay = new Map<number, { t: number; c: number; o: number | null; h: number | null; l: number | null }>();
  const firstOpen = new Map<number, number | null>();
  for (const b of raw) { const d = dayOf(b.t); if (!firstOpen.has(d)) firstOpen.set(d, b.o); byDay.set(d, b); }
  const days = [...byDay.keys()].sort((a, b) => a - b);
  if (!days.length) return null;
  const live = price(meta.regularMarketPrice), lastBar = byDay.get(days[days.length - 1])!;
  const ltp = live ?? lastBar.c;
  const sessionT = (live !== null ? num(meta.regularMarketTime) : null) ?? lastBar.t, sessionDay = dayOf(sessionT);
  const todayBar = days[days.length - 1] === sessionDay;
  const earlier = days.filter((d) => d < sessionDay);
  const prev_close = earlier.length ? byDay.get(earlier[earlier.length - 1])!.c : null;
  const vol = num(meta.regularMarketVolume);
  return {
    ltp, prev_close, day_open: todayBar ? firstOpen.get(sessionDay) ?? null : null,
    day_high: price(meta.regularMarketDayHigh) ?? (todayBar ? lastBar.h : null), day_low: price(meta.regularMarketDayLow) ?? (todayBar ? lastBar.l : null),
    w52_high: price(meta.fiftyTwoWeekHigh), w52_low: price(meta.fiftyTwoWeekLow), volume: vol !== null && vol >= 0 ? Math.trunc(vol) : null, asof_ms: sessionT * 1000,
  };
}

// ---------------------------------------------------------------------------------------------------- stocks ----
export interface Stock {
  ticker: string; name: string; exchange: string; segment: string; series?: string | null; asset_class?: string | null; unit_label?: string | null;
  upstox_key?: string | null; bse_symbol?: string | null; bse_code?: string | null; quote_asof?: string | null; quote_source?: string | null;
}
const STOCK_COLS = "ticker,name,exchange,segment,series,asset_class,unit_label,upstox_key,bse_symbol,bse_code,quote_asof,quote_source";
const isBench = (s: Stock) => s.asset_class === "INDEX" || s.asset_class === "COMMODITY" || /^(IDX|CMD)-/.test(s.ticker);

/** The Yahoo names a stock may be known by: an SME stock as SYMBOL-SM (or -ST), then plain; a BSE stock by its BSE symbol, then its scrip code. */
export function yahooNames(s: Stock): { names: string[]; suffix: string } {
  if (isBench(s)) return { names: BENCH[s.ticker] ? [BENCH[s.ticker].yahoo] : [], suffix: "" };
  if (s.exchange === "BSE") {
    const out: string[] = [];
    for (const n of [s.bse_symbol, s.bse_code, s.ticker]) if (typeof n === "string" && /^[A-Za-z0-9&.-]{1,40}$/.test(n.trim()) && !out.includes(n.trim().toUpperCase())) out.push(n.trim().toUpperCase());
    return { names: out, suffix: ".BO" };
  }
  if (s.segment !== "S") return { names: [s.ticker], suffix: ".NS" };
  const tail = typeof s.series === "string" && ["SM", "ST"].includes(s.series.toUpperCase()) ? s.series.toUpperCase() : "SM";
  return { names: [`${s.ticker}-${tail}`, s.ticker], suffix: ".NS" };
}

const q = (v: string) => `"${v.replace(/["\\]/g, "")}"`;
async function rest(deps: Deps, env: Env, path: string, init: RequestInit = {}): Promise<Response> {
  // The secret key travels on the apikey header only: a secret key is not a JWT, and the platform rejects it as a bearer token.
  return deps.fetch(`${env.SUPABASE_URL}/rest/v1/${path}`, { ...init, headers: { apikey: env.SECRET_KEY ?? "", Accept: "application/json", ...(init.headers as Record<string, string> | undefined) } });
}
async function stocksIn(deps: Deps, env: Env, tickers: string[]): Promise<Stock[]> {
  const out: Stock[] = [];
  for (let i = 0; i < tickers.length; i += 100) {
    const part = tickers.slice(i, i + 100).map(q).join(",");
    const r = await rest(deps, env, `stocks?select=${STOCK_COLS}&ticker=in.(${encodeURIComponent(part)})`);
    if (r.ok) { const rows = await r.json(); if (Array.isArray(rows)) out.push(...(rows as Stock[])); }
  }
  return out;
}

// ----------------------------------------------------------------------------------------------- the write ----
export interface Written { ticker: string; row: Record<string, unknown> }
/** The `stocks` columns for a quote: what the workers write for the same source, so a row never depends on who saved it last. */
export function rowFor(s: Stock, quote: { source: "upstox"; u: Quote } | { source: "yahoo"; y: YQuote }, now: number): Record<string, unknown> {
  const bench = isBench(s), mcx = !!(BENCH[s.ticker]?.mcx) && quote.source === "upstox";
  const identity: Record<string, unknown> = { ticker: s.ticker, name: s.name, exchange: s.exchange, segment: s.segment };
  if (bench) { identity.asset_class = s.asset_class ?? (s.ticker.startsWith("IDX-") ? "INDEX" : "COMMODITY"); identity.unit_label = mcx ? BENCH[s.ticker].mcx : (BENCH[s.ticker]?.unit ?? s.unit_label ?? null); }
  const storedDay = s.quote_asof ? istDay(Date.parse(s.quote_asof)) : null;
  let row: Record<string, unknown>, asof: number;
  if (quote.source === "upstox") {
    const u = quote.u;
    asof = stampAt(u.traded_ms, now, mcx);
    row = { ltp: u.ltp, day_open: u.day_open, day_high: u.day_high, day_low: u.day_low, volume: bench ? null : u.volume, vwap: bench ? null : u.vwap,
            upper_circuit: bench ? null : u.upper, lower_circuit: bench ? null : u.lower, quote_source: "upstox" };
    if (u.w52_high !== null && !mcx) row.w52_high = u.w52_high;
    if (u.w52_low !== null && !mcx) row.w52_low = u.w52_low;
    if (u.prev_close !== null) row.prev_close = u.prev_close; else if (storedDay !== istDay(asof)) row.prev_close = null;
  } else {
    const y = quote.y;
    asof = y.asof_ms;
    row = { ltp: y.ltp, prev_close: y.prev_close, day_open: y.day_open, day_high: y.day_high, day_low: y.day_low, volume: bench ? null : y.volume,
            vwap: null, upper_circuit: null, lower_circuit: null, quote_source: "yahoo" };
    if (y.w52_high !== null) row.w52_high = y.w52_high;
    if (y.w52_low !== null) row.w52_low = y.w52_low;
  }
  row.quote_asof = new Date(asof).toISOString();
  return { ...identity, ...row };
}
/** Write rows to public.stocks. Rows are grouped by their set of columns (an upsert fills a column a row lacks with null, which would blank a stored
 *  figure), and a Yahoo row older than the stored quote is skipped. Returns how many rows the database took. */
export async function writeRows(deps: Deps, env: Env, rows: Record<string, unknown>[]): Promise<number> {
  if (!rows.length || !env.SECRET_KEY) return 0;
  const groups = new Map<string, Record<string, unknown>[]>();
  for (const r of rows) { const k = Object.keys(r).sort().join(","); (groups.get(k) ?? groups.set(k, []).get(k)!).push(r); }
  let done = 0;
  for (const g of groups.values()) {
    for (let i = 0; i < g.length; i += 200) {
      const part = g.slice(i, i + 200);
      try {
        const r = await rest(deps, env, "stocks?on_conflict=ticker", { method: "POST", headers: { "Content-Type": "application/json", Prefer: "resolution=merge-duplicates,return=minimal" }, body: JSON.stringify(part) });
        if (r.ok) done += part.length;
      } catch { /* a failed write costs nothing but this refresh: the response still carries the quotes */ }
    }
  }
  return done;
}

/** What the page gets back for one ticker (its columns' names). */
export function publicQuote(row: Record<string, unknown>): Record<string, unknown> {
  const keep = ["ltp", "day_open", "day_high", "day_low", "prev_close", "w52_high", "w52_low", "volume", "vwap", "upper_circuit", "lower_circuit", "quote_source", "quote_asof", "unit_label"];
  const o: Record<string, unknown> = {};
  for (const k of keep) if (k in row) o[k] = row[k];
  o.quote_updated_at = row.quote_asof;
  return o;
}

// ------------------------------------------------------------------------------------------------- the caches ----
const authOk = new Map<string, number>();                                 // token digest -> expiry
let batchCache: { at: number; at_iso: string; wrote: number; all: Record<string, Record<string, unknown>>; bench: Set<string> } | null = null;   // every quote worked out, for every member
let lastBatchWrite = 0;
const tickCache = new Map<string, { at: number; quote: Record<string, unknown> | null }>();
export function resetCaches(): void { authOk.clear(); batchCache = null; lastBatchWrite = 0; tickCache.clear(); }

async function digest(s: string): Promise<string> {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
}

/** True only for a signed-in member: Supabase Auth itself says whose token this is. An anonymous token, the publishable key and a forged or expired
 *  token are all refused. A verified token is remembered for a minute so a member's polling costs one Auth call a minute, not one a poll. */
export async function verifyMember(req: Request, deps: Deps): Promise<boolean> {
  const env = deps.env();
  const m = /^Bearer\s+(\S+)$/i.exec(req.headers.get("authorization") ?? "");
  if (!m || !JWT_RE.test(m[1]) || !env.SUPABASE_URL) return false;
  const id = await digest(m[1]), now = deps.now(), until = authOk.get(id);
  if (until !== undefined && until > now) return true;
  try {
    const r = await deps.fetch(`${env.SUPABASE_URL}/auth/v1/user`, { headers: { apikey: env.PUBLISHABLE_KEY ?? "", Authorization: `Bearer ${m[1]}` } });
    if (!r.ok) return false;
    const u = obj(await r.json());
    if (typeof u.id !== "string" || !u.id || u.is_anonymous === true || (u.role !== undefined && u.role !== "authenticated")) return false;
  } catch { return false; }
  if (authOk.size > 500) authOk.clear();
  authOk.set(id, now + AUTH_CACHE_MS);
  return true;
}

// -------------------------------------------------------------------------------------------------- batch mode ----
/** The tickers the CALLER may see on a watchlist: the desk list and their own, as the database itself answers when asked with the member's own token
 *  (row-level security). Another member's personal list is never part of an answer. Null when that cannot be read, which answers with the indices and
 *  commodities only. */
async function visibleTo(jwt: string, deps: Deps, env: Env): Promise<Set<string> | null> {
  try {
    const r = await deps.fetch(`${env.SUPABASE_URL}/rest/v1/watchlist_items?select=ticker&limit=5000`, { headers: { apikey: env.PUBLISHABLE_KEY ?? "", Authorization: `Bearer ${jwt}`, Accept: "application/json" } });
    if (!r.ok) return null;
    const rows = await r.json();
    return Array.isArray(rows) ? new Set(rows.map((x) => (obj(x).ticker as string)).filter((t) => typeof t === "string")) : null;
  } catch { return null; }
}
function batchReply(c: NonNullable<typeof batchCache>, mine: Set<string> | null, cached: boolean): Response {
  const quotes: Record<string, unknown> = {};
  for (const [t, q] of Object.entries(c.all)) if (c.bench.has(t) || (mine !== null && mine.has(t))) quotes[t] = q;
  return json(200, { ok: true, mode: "batch", at: c.at_iso, count: Object.keys(quotes).length, wrote: c.wrote, quotes, ...(cached ? { cached: true } : {}) });
}
async function batch(deps: Deps, jwt: string): Promise<Response> {
  const env = deps.env(), now = deps.now();
  if (batchCache && now - batchCache.at < CACHE_MS) return batchReply(batchCache, await visibleTo(jwt, deps, env), true);
  if (!env.SECRET_KEY || !env.UPSTOX_ANALYTICS_TOKEN) return json(200, { ok: false, reason: "not_configured", quotes: {} });
  // Every watched ticker, the indices, and the commodities that have an MCX key.
  const wr = await rest(deps, env, "watchlist_items?select=ticker&limit=5000");
  const watched = wr.ok ? [...new Set(((await wr.json()) as { ticker?: string }[]).map((x) => x.ticker).filter((t): t is string => typeof t === "string" && TICKER_RE.test(t)))] : [];
  const stocks: Stock[] = await stocksIn(deps, env, watched);
  const br = await rest(deps, env, `stocks?select=${STOCK_COLS}&asset_class=in.(INDEX,COMMODITY)&limit=200`);
  if (br.ok) { const rows = await br.json(); if (Array.isArray(rows)) for (const s of rows as Stock[]) if (!stocks.some((x) => x.ticker === s.ticker)) stocks.push(s); }
  const keyed = stocks.filter((s) => typeof s.upstox_key === "string" && KEY_RE.test(s.upstox_key));
  const got = await fetchUpstox(keyed.map((s) => s.upstox_key as string), env.UPSTOX_ANALYTICS_TOKEN, deps);
  if (got.state !== "ok") return json(200, { ok: false, reason: `upstox_${got.state}`, quotes: {} });
  const rows: Record<string, unknown>[] = [], all: Record<string, Record<string, unknown>> = {}, bench = new Set<string>();
  for (const s of keyed) {
    const u = got.quotes[s.upstox_key as string] ?? got.quotes[(s.upstox_key as string).replace("|", ":")];
    if (!u) continue;
    const row = rowFor(s, { source: "upstox", u }, now);
    rows.push(row); all[s.ticker] = publicQuote(row);
    if (isBench(s)) bench.add(s.ticker);
  }
  let wrote = 0;
  if (now - lastBatchWrite >= WRITE_EVERY_MS && rows.length) { lastBatchWrite = now; wrote = await writeRows(deps, env, rows); }
  batchCache = { at: now, at_iso: new Date(now).toISOString(), wrote, all, bench };
  return batchReply(batchCache, await visibleTo(jwt, deps, env), false);
}

// ----------------------------------------------------------------------------------------------- on-demand ----
export function parseTickers(url: URL, body: unknown): string[] {
  const asked: unknown[] = [];
  const qs = url.searchParams.get("tickers");
  if (qs) asked.push(...qs.split(","));
  const bt = obj(body).tickers;
  if (Array.isArray(bt)) asked.push(...bt);
  const out: string[] = [];
  for (const t of asked) {
    if (typeof t !== "string") continue;
    const v = t.trim().toUpperCase();
    if (TICKER_RE.test(v) && !out.includes(v)) out.push(v);
  }
  return out.slice(0, MAX_TICKERS);
}
async function yahooFor(s: Stock, deps: Deps): Promise<YQuote | null> {
  const { names, suffix } = yahooNames(s);
  for (const n of names) {
    try {
      const r = await deps.fetch(`${YAHOO}${encodeURIComponent(n + suffix)}?range=1mo&interval=1d`, { headers: { Accept: "application/json", "User-Agent": "Mozilla/5.0 (compatible; NuvontWatchlist/1.0)" } });
      if (!r.ok) continue;
      const y = parseYahoo(await r.text(), !isBench(s));
      if (y) return y;
    } catch { /* try the next name */ }
  }
  return null;
}
async function onDemand(tickers: string[], deps: Deps): Promise<Response> {
  const env = deps.env(), now = deps.now();
  if (!env.SECRET_KEY) return json(200, { ok: false, reason: "not_configured", quotes: {} });
  const quotes: Record<string, unknown> = {}, missing: string[] = [], need: string[] = [];
  for (const t of tickers) {
    const c = tickCache.get(t);
    if (c && now - c.at < CACHE_MS) { if (c.quote) quotes[t] = c.quote; else missing.push(t); } else need.push(t);
  }
  let cached = need.length === 0;
  if (need.length) {
    const stocks = await stocksIn(deps, env, need);
    const by = new Map(stocks.map((s) => [s.ticker, s]));
    const keyed = stocks.filter((s) => typeof s.upstox_key === "string" && KEY_RE.test(s.upstox_key));
    const got = keyed.length ? await fetchUpstox(keyed.map((s) => s.upstox_key as string), env.UPSTOX_ANALYTICS_TOKEN, deps) : { quotes: {}, state: "off" as const };
    const rows: Record<string, unknown>[] = [];
    for (const t of need) {
      const s = by.get(t);
      if (!s) { missing.push(t); tickCache.set(t, { at: now, quote: null }); continue; }
      let row: Record<string, unknown> | null = null;
      const u = typeof s.upstox_key === "string" ? (got.quotes[s.upstox_key] ?? got.quotes[s.upstox_key.replace("|", ":")]) : undefined;
      if (u) row = rowFor(s, { source: "upstox", u }, now);
      else {
        const y = await yahooFor(s, deps);                                         // no Upstox key, or Upstox had nothing: Yahoo, at once
        const old = s.quote_asof ? Date.parse(s.quote_asof) : NaN;
        if (y && !(Number.isFinite(old) && y.asof_ms < old && s.quote_source === "upstox")) row = rowFor(s, { source: "yahoo", y }, now);
      }
      if (!row) { missing.push(t); tickCache.set(t, { at: now, quote: null }); continue; }
      rows.push(row);
      const pq = publicQuote(row);
      quotes[t] = pq; tickCache.set(t, { at: now, quote: pq });
    }
    await writeRows(deps, env, rows);
    cached = false;
  }
  if (tickCache.size > 2000) tickCache.clear();
  return json(200, { ok: true, mode: "ondemand", at: new Date(now).toISOString(), cached, quotes, missing, capped: false });
}

// ---------------------------------------------------------------------------------------------------- handler ----
export async function handle(req: Request, deps: Deps): Promise<Response> {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  if (req.method !== "GET" && req.method !== "POST") return json(405, { error: "method_not_allowed" });
  if (!(await verifyMember(req, deps))) return json(401, { error: "sign_in_required" });
  let body: unknown = null;
  if (req.method === "POST") { try { body = await req.json(); } catch { body = null; } }
  const url = new URL(req.url);
  const asked = url.searchParams.has("tickers") || (body !== null && typeof body === "object" && "tickers" in (body as Obj));
  try {
    if (!asked) return await batch(deps, /^Bearer\s+(\S+)$/i.exec(req.headers.get("authorization") ?? "")?.[1] ?? "");
    const tickers = parseTickers(url, body);
    if (!tickers.length) return json(400, { error: "no_valid_tickers" });
    const r = await onDemand(tickers, deps);
    return r;
  } catch {
    return json(200, { ok: false, reason: "failed", quotes: {} });   // the page falls back to the stored quotes; nothing about the request is logged
  }
}
