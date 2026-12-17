(() => {
"use strict";
/* Watchlist Desk. The page asks one place for data: the team's Supabase project (see the Content-Security-Policy).
   Every request carries the publishable key in `apikey` and, once signed in, the member's own token in `Authorization`.
   Everything that comes back is drawn with textContent and DOM nodes: nothing is ever parsed as markup. */
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const SVGNS = "http://www.w3.org/2000/svg";
const sv = (tag, attrs) => { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
const clear = n => { while (n.firstChild) n.removeChild(n.firstChild); return n; };
const CFG = JSON.parse($("#cfg").textContent);
const SESSION_KEY = "nuvont.wl.session", PREFS_KEY = "nuvont.wl.prefs";
const DAY = 864e5;

/* ---------- what matters: the shared relevance rules ---------- */
/* The rules are written once, in radar/watchlist_topics.py, and the builder copies them into this page's configuration, so the
   Python tests and this page read the very same patterns. A topic only names what a notice is about; it never judges it.
   Important = results, orders and capex, concall and presentation, governance and legal, corporate action, credit rating,
   exchange clarification, and a block deal in the last 7 days. Everything else is Routine, and stays one click away under All. */
const RULES = CFG.rules || { topics: [], ann: [], news: [], max: 700, blockDays: 7 };
const TOPIC_NAME = new Map(RULES.topics.map(t => [String(t[0]), String(t[1])]));
const TOPIC_IMPORTANT = new Set(RULES.topics.filter(t => t[2] === true).map(t => String(t[0])));
const compile = p => { if (!p) return null; try { return new RegExp(p, "i"); } catch (e) { return false; } };   // a pattern that will not compile drops its rule, never the page
const ANN_RULES = RULES.ann.map(r => [r[0], compile(r[1]), compile(r[2])]).filter(r => r[1] !== false && r[2] !== false);
const NEWS_RULES = RULES.news.map(r => [r[0], compile(r[1])]).filter(r => r[1]);
const normText = v => String(v === null || v === undefined ? "" : v).toLowerCase().replace(/\s+/g, " ").trim();
const clipText = (a, b) => (String(a || "") + " " + String(b || "")).slice(0, RULES.max);
function topicOfAnn(a) {
  const c = normText(a.category), x = normText(clipText(a.title, a.detail));
  for (const [t, cr, xr] of ANN_RULES) { if (cr && !cr.test(c)) continue; if (xr && !xr.test(x)) continue; return t; }
  return "routine";
}
function topicOfNews(n) {
  const x = normText(clipText(n.title, n.snippet));
  for (const [t, r] of NEWS_RULES) if (r.test(x)) return t;
  return "news";
}
const TOPIC_MEMO = new WeakMap();   // a row is read once, however many times the page is drawn
const memoTopic = (o, f) => { if (!o || typeof o !== "object") return "routine"; let t = TOPIC_MEMO.get(o); if (!t) { t = f(o); TOPIC_MEMO.set(o, t); } return t; };
const annTopic = a => memoTopic(a, topicOfAnn), newsTopic = n => memoTopic(n, topicOfNews);
const isImp = t => TOPIC_IMPORTANT.has(t);
const topicName = t => TOPIC_NAME.get(t) || "Routine";
const tms = iso => { const n = new Date(iso).getTime(); return isFinite(n) ? n : 0; };
const hostOf = u => { try { return new URL(u).hostname; } catch (e) { return ""; } };
const annIsNse = a => a.pdf_url ? /(^|\.)nseindia\.(com|in)$/.test(hostOf(a.pdf_url)) : a.source === "nse";

/* ---------- formatting ---------- */
const nf = d => new Intl.NumberFormat("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const nf0 = nf(0), nf1 = nf(1), nf2 = nf(2);
const num = v => (v === null || v === undefined || v === "" || !isFinite(Number(v))) ? null : Number(v);
const price = v => num(v) === null ? "—" : nf2.format(num(v));
const signed = v => v === null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + nf2.format(Math.abs(v)) + "%";
const crore = v => num(v) === null ? "—" : "₹ " + (num(v) < 100 ? nf1 : nf0).format(num(v)) + " Cr";
const plain = (v, d = 1) => num(v) === null ? "—" : nf(d).format(num(v));
const pctOf = (v, d = 1) => num(v) === null ? "—" : nf(d).format(num(v)) + "%";
const tone = v => v === null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "";
/* ---------- what kind of instrument a row is ----------
   Equities (NSE and BSE, main board and SME), indices and commodities share the stocks table. An index or commodity is told apart by its stored asset class, or,
   on a database that does not have that column yet, by its ticker prefix (IDX- or CMD-). Prices stay in rupees for an equity, are index points for an index,
   and carry their own unit (USD/oz, USD/bbl ...) for a commodity: the page never converts one into another. */
const assetOf = s => !s ? "EQUITY" : s.asset_class === "INDEX" || s.asset_class === "COMMODITY" ? s.asset_class : /^IDX-/.test(s.ticker || "") ? "INDEX" : /^CMD-/.test(s.ticker || "") ? "COMMODITY" : "EQUITY";
const isBench = s => assetOf(s) !== "EQUITY";
const unitOf = s => { const a = assetOf(s); return a === "INDEX" ? "pts" : a === "COMMODITY" ? String(s.unit_label || "").slice(0, 12) : "₹"; };
const pxText = (s, v) => { const x = v === undefined ? (s ? s.ltp : null) : v; return num(x) === null ? "—" : assetOf(s) === "EQUITY" ? "₹ " + price(x) : price(x); };
const isSmall = s => !!s && ((s.exchange === "NSE" && s.segment === "S") || (s.exchange === "BSE" && s.board === "SME"));
/* the five asset filters of the rail: equities on a main board (NSE, and BSE including a BSE row whose board is not known yet), NSE SME, BSE SME, indices, commodities */
const ASSETS = [["all", "All"], ["eq", "Equities"], ["nsesme", "NSE SME"], ["bsesme", "BSE SME"], ["idx", "Indices"], ["cmd", "Commodities"]];
const assetKey = (s, t) => { const a = s ? assetOf(s) : /^IDX-/.test(t || "") ? "INDEX" : /^CMD-/.test(t || "") ? "COMMODITY" : "EQUITY";
  return a === "INDEX" ? "idx" : a === "COMMODITY" ? "cmd" : s && s.exchange === "NSE" && s.segment === "S" ? "nsesme" : s && s.exchange === "BSE" && s.board === "SME" ? "bsesme" : "eq"; };
const passAsset = (s, t) => S.asset === "all" || assetKey(s, t) === S.asset;
/* the move of the day is ONE figure everywhere: the last price against the PREVIOUS CLOSE (the figure NSE, BSE and every broker show), in rupees (points for an index, the unit's own figure for a commodity) and in percent together,
   "+₹12.20 (+3.30%)" for a stock, "+50.40 (+0.20%)" for an index. A row with no previous close shows a dash. Today's open is shown as a price in the snapshot, but it is never the base of a change. */
const moveOf = s => FX.dayChange(s);
const signedPx = (s, v) => (v > 0 ? "+" : v < 0 ? "−" : "") + (assetOf(s) === "EQUITY" ? "₹" : "") + nf2.format(Math.abs(v));
const moveText = (s, o) => { const m = o === undefined ? moveOf(s) : o; return m ? signedPx(s, m.abs) + " (" + signed(m.pct) + ")" : "—"; };
const toneFor = (s, v) => s && s.ticker === "IDX-INDIAVIX" ? "" : tone(v);   // a volatility index going up is not good or bad news: it is never coloured
const BENCH_NAME = { "IDX-NIFTY50": "NIFTY 50", "IDX-SENSEX": "SENSEX", "IDX-NIFTYBANK": "NIFTY BANK", "IDX-INDIAVIX": "INDIA VIX" };
const STRIP = ["IDX-NIFTY50", "IDX-SENSEX", "IDX-NIFTYBANK", "IDX-INDIAVIX"];
const BROAD = new Set(["IDX-NIFTY50", "IDX-SENSEX", "IDX-NIFTYNXT50", "IDX-NIFTY100", "IDX-NIFTYMID100", "IDX-NIFTYSML100", "IDX-INDIAVIX"]);
const benchGroup = t => /^CMD-/.test(t) ? (/CRUDE|BRENT|NATGAS/.test(t) ? "Energy" : /COTTON|SOYBEAN/.test(t) ? "Agri" : "Metals") : BROAD.has(t) ? "Broad market" : "Sectors";
const dispName = (t, s) => s && s.name ? s.name : BENCH_NAME[t] || t;
const showName = (t, s) => isBench(s) || /^(IDX|CMD)-/.test(t || "") ? dispName(t, s) : s && s.exchange === "BSE" && /^[A-Z0-9&-]{1,20}$/.test(s.bse_symbol || "") ? s.bse_symbol : t;   // an index or commodity is shown by its name (its ticker is only an internal key); a company by its symbol, a BSE-only one by its BSE symbol when that is known
const unitNote = s => assetOf(s) === "INDEX" ? "Index points" : "Price in " + unitOf(s);
const benchLabel = s => assetOf(s) === "INDEX" ? "Index" : "Commodity";
/* an MCX commodity is quoted live in rupees (₹/10 g, ₹/kg ...), but its stored chart, 52-week range, averages and pivot levels are Yahoo's US-dollar futures series. They are two different units,
   so the live price is never compared with them (no "Now" marker, no gap to an average, no distance to a pivot) and every figure from the dollar series says which unit it is in. */
const HIST_UNIT = { "CMD-GOLD": "USD/oz", "CMD-SILVER": "USD/oz", "CMD-CRUDEWTI": "USD/bbl", "CMD-NATGAS": "USD/MMBtu", "CMD-COPPER": "USD/lb", "CMD-ALUMINIUM": "USD/t", "CMD-COTTON": "USc/lb" };
const mcxQuoted = s => assetOf(s) === "COMMODITY" && /^₹/.test(String(s.unit_label || ""));
const histUnit = s => mcxQuoted(s) ? HIST_UNIT[s.ticker] || "US dollars" : "";
const hpx = (s, v) => pxText(s, v) + (mcxQuoted(s) && num(v) !== null ? " " + histUnit(s) : "");
const mixedNote = s => "The live price is MCX's rupee quote (" + unitOf(s) + "). The chart, 52-week range, averages and pivot levels are the US-dollar futures series (" + histUnit(s) + "), a different unit, so they are not compared with the live price.";
const IST = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true });
const ISTDAY = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" });
const when = iso => { const d = new Date(iso); return isNaN(d) ? "" : IST.format(d).replace(/\bam\b/, "AM").replace(/\bpm\b/, "PM"); };
const dayOf = iso => { const d = new Date(iso); return isNaN(d) ? "" : ISTDAY.format(d); };
const ago = iso => {
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 6e4);
  if (!isFinite(m)) return "";
  return m < 1 ? "just now" : m < 60 ? m + " min ago" : m < 1440 ? Math.round(m / 60) + " h ago" : m < 2880 ? "yesterday" : Math.round(m / 1440) + " days ago";
};
const safeHttp = u => { try { const x = new URL(u); return x.protocol === "https:" || x.protocol === "http:" ? x.href : ""; } catch (e) { return ""; } };
const PDF_HOST = /(^|\.)(bseindia\.com|nseindia\.com|nseindia\.in)$/;
const safePdf = u => { try { const x = new URL(u); return x.protocol === "https:" && PDF_HOST.test(x.hostname) ? x.href : ""; } catch (e) { return ""; } };
const safeHttps = u => { try { const x = new URL(u); return x.protocol === "https:" ? x.href : ""; } catch (e) { return ""; } };
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const briefDay = s => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(typeof s === "string" ? s : ""); return m && +m[2] >= 1 && +m[2] <= 12 && +m[3] >= 1 && +m[3] <= 31 ? (+m[3]) + " " + MON[+m[2] - 1] + " " + m[1] : ""; };
const KIND = { ann: "Exchange filing", news: "News", px: "Price history" };
/* The date, source and link of what a bullet cites: written by the worker from its own rows (b.g); briefs from before that
   change get the same from the sources they list. Only https links are kept. */
function tagsOf(b, srcs) {
  const out = [];
  if (Array.isArray(b.g)) for (const x of b.g.slice(0, 3)) {
    if (!x || typeof x !== "object") continue;
    const day = briefDay(x.d), who = typeof x.w === "string" ? x.w.slice(0, 60) : "";
    if (day || who) out.push({ day, who, url: typeof x.u === "string" && x.u ? safeHttps(x.u) : "" });
  }
  if (out.length || !Array.isArray(b.c)) return out;
  for (const i of b.c.slice(0, 3)) {
    const x = Number.isInteger(i) ? srcs[i] : null;
    if (!x || typeof x !== "object" || x.k === "win") continue;
    out.push({ day: briefDay(x.d), who: typeof x.w === "string" && x.w ? x.w.slice(0, 60) : KIND[x.k] || "Source", url: typeof x.u === "string" && x.u ? safeHttps(x.u) : "" });
  }
  return out;
}
const tagText = t => [t.day, t.who].filter(Boolean).join(" · ");
const winOf = srcs => srcs.find(x => x && typeof x === "object" && x.k === "win") || null;
const link = (text, href, cls) => { const a = el("a", cls, text); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; return a; };
const sayLive = t => { $("#live").textContent = t; };

const ICON = {
  chev: "M4 6l4 4 4-4", plus: "M8 3v10M3 8h10", pencil: "M3 13l1-3 7-7 2 2-7 7zM10 4l2 2", dots: "M3 8h.01M8 8h.01M13 8h.01",
  search: "M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM11 11l3 3", down: "M8 2v8M4 7l4 4 4-4M3 14h10", back: "M10 3L5 8l5 5", ext: "M6 3H3v10h10v-3M9 3h4v4M13 3L7 9", star: "M8 2l1.8 3.7 4 .6-2.9 2.8.7 4L8 11.2 4.4 13l.7-4L2.2 6.3l4-.6z"
};
const icon = n => { const s = sv("svg", { viewBox: "0 0 16 16", class: "ic", "aria-hidden": "true" }); s.appendChild(sv("path", { d: ICON[n] })); return s; };

/* ---------- state ---------- */
const S = {
  token: "", refresh: "", exp: 0, uid: "", keep: true, name: "", admin: false,
  items: [], stocks: new Map(), bench: new Map(), noAsset: false, asset: "all", anns: [], news: [], briefs: new Map(), blocks: new Map(), blocksOk: false, blocksAt: 0, blkAll: false, sig: new Map(), sigAt: 0,
  scope: "personal", sort: "chg", collapsed: new Set(), view: "overview", sub: "digest", sel: "", digest: "all", detail: null,
  gl: { key: "", state: "idle", busy: false, at: 0, fin: new Map(), anns: [], capped: false, sort: "new", dir: "desc" },
  bk: { state: "idle", busy: false, at: 0, rows: [], capped: false, win: 7, view: "stock", side: "all", mine: false, q: "", sort: "latest", dir: "desc", open: new Set(), shown: 24, info: new Map() },
  imp: true, cap: { anns: false, news: false }, briefMax: "", ownView: "",
  addGroup: "Core", busy: 0, dirty: false, lastPoll: 0, offline: false, openMove: 0, armed: 0, pulse: new Set()
};
try {
  const p = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
  if (["chg", "ltp", "az", "upd"].includes(p.sort)) S.sort = p.sort;
  if (Array.isArray(p.collapsed)) S.collapsed = new Set(p.collapsed.filter(x => typeof x === "string").slice(0, 60));
  if (typeof p.imp === "boolean") S.imp = p.imp;   // Important or All: remembered on this device
} catch (e) { /* no saved preferences */ }
const savePrefs = () => { try { localStorage.setItem(PREFS_KEY, JSON.stringify({ sort: S.sort, collapsed: [...S.collapsed], imp: S.imp })); } catch (e) { /* storage unavailable */ } };

/* ---------- talking to Supabase ---------- */
class ApiError extends Error { constructor(status, code, msg) { super("request failed"); this.status = status; this.code = code || ""; this.msg = msg || ""; } }
async function call(method, path, o = {}) {
  const headers = { apikey: CFG.key, Accept: "application/json" };
  if (S.token && !o.anon) headers.Authorization = "Bearer " + S.token;
  if (o.body !== undefined) headers["Content-Type"] = "application/json";
  if (o.prefer) headers.Prefer = o.prefer;
  let r;
  try {
    r = await fetch(CFG.url + path, { method, headers, body: o.body === undefined ? undefined : JSON.stringify(o.body), cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" });
  } catch (e) { if (!o.quiet) S.offline = true; throw new ApiError(0, "network"); }
  if (!o.quiet) S.offline = false;   // a quiet call (the live quotes) never says the database is unreachable: the stored quotes simply stay
  if (r.status === 401 && !o.anon && !o.retried && S.refresh && await refreshSession()) return call(method, path, Object.assign({}, o, { retried: true }));
  if (!r.ok) {
    let code = "", msg = "";
    try { const j = await r.json(); const c = j.code || j.error_code; code = typeof c === "string" ? c.slice(0, 40) : ""; msg = typeof j.message === "string" ? j.message.slice(0, 200) : ""; } catch (e) { /* no body */ }
    throw new ApiError(r.status, code, msg);   // the message is only matched against, to tell one refusal from another; it is never shown
  }
  const t = r.status === 204 ? "" : await r.text();
  return t ? JSON.parse(t) : null;
}
const qs = o => "?" + Object.keys(o).map(k => k + "=" + encodeURIComponent(o[k])).join("&");
const inList = a => "in.(" + a.join(",") + ")";
const friendly = e => {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  if (e.status === 0) return "Can't reach the database. Check your connection and try again.";
  if (e.status === 401 || e.status === 403) return "You don't have permission to do that.";
  if (e.status === 409 || e.code === "23505") return "That stock is already on this list.";
  if (e.status === 429) return "Too many requests. Wait a moment and try again.";
  if (e.status === 400 && e.code === "23514") {
    if (/20 companies in 24 hours/.test(e.msg)) return "You can add 20 companies in 24 hours. Try again later.";
    if (/starts with 5|six digits/.test(e.msg)) return "A BSE scrip code is six digits and starts with 5.";
    if (/NSE symbol/.test(e.msg)) return "An NSE symbol is up to 20 capital letters, digits, & or -.";
    if (/company name/.test(e.msg)) return "A company name is 2 to 120 characters.";
  }
  if (e.status === 400 && (e.code === "23514" || e.code === "23502")) return "That didn't go through. The list may be full (60 stocks on My Watchlist, 100 on Desk Core).";
  return "Something went wrong (" + (e.code || e.status) + "). Try again.";
};

/* The sign-in is shared with the main page (docs/index.html), which writes and reads the same key the same way: the refresh token sits in this device's
   storage when "keep me signed in" is ticked and in this tab's storage when it is not. Whichever page last refreshed holds the newest token, so it is read
   again just before every refresh; signing out on one page empties the key, and the other page notices through the storage event. */
const store = {
  get() { try { return localStorage.getItem(SESSION_KEY) || sessionStorage.getItem(SESSION_KEY) || ""; } catch (e) { return ""; } },
  kept() { try { return Boolean(localStorage.getItem(SESSION_KEY)); } catch (e) { return false; } },
  set(v, keep) {
    try { if (keep) { localStorage.setItem(SESSION_KEY, v); sessionStorage.removeItem(SESSION_KEY); } else { sessionStorage.setItem(SESSION_KEY, v); localStorage.removeItem(SESSION_KEY); } }
    catch (e) { /* storage unavailable: the sign-in lasts until the page closes */ }
  },
  clear() { try { localStorage.removeItem(SESSION_KEY); sessionStorage.removeItem(SESSION_KEY); } catch (e) { /* storage unavailable */ } }
};
let refreshTimer = 0, refreshing = null;
function setSession(j) {
  S.token = j.access_token; S.refresh = j.refresh_token || S.refresh;
  S.exp = j.expires_at ? j.expires_at * 1000 : Date.now() + (j.expires_in || 3600) * 1000;
  if (j.user && j.user.id) { S.uid = j.user.id; S.email = j.user.email || S.email || ""; }
  if (S.refresh) store.set(S.refresh, S.keep); else store.clear();
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshSession, Math.max(15e3, S.exp - Date.now() - 9e4));
}
function dropSession() {
  clearTimeout(refreshTimer); clearInterval(pollTimer); stopLive();
  S.token = S.refresh = ""; S.uid = ""; S.items = []; S.stocks = new Map(); S.bench = new Map(); S.anns = []; S.news = []; S.briefs = new Map(); S.briefMax = ""; S.cap = { anns: false, news: false }; S.blocks = new Map(); S.blocksOk = false; S.bk.state = "idle"; S.bk.rows = []; S.bk.at = 0; S.bk.open = new Set(); S.bk.info = new Map(); S.detail = null; S.sel = ""; S.view = "overview";
  store.clear();
}
function endSession(msg) { dropSession(); showLogin(msg || ""); }
function refreshSession() {
  if (!refreshing) refreshing = (async () => {
    const latest = store.get(); if (latest) { S.refresh = latest; S.keep = store.kept(); }   // the main page or another tab may have rotated it
    try {
      const j = await call("POST", "/auth/v1/token?grant_type=refresh_token", { body: { refresh_token: S.refresh }, anon: true });
      setSession(j); return true;
    } catch (e) {
      if (e.status === 0) return false;           // offline: keep the session and try again later
      endSession("Your session ended. Sign in again."); return false;
    }
  })().finally(() => { refreshing = null; });
  return refreshing;
}

/* ---------- loading ---------- */
const STOCK_COLS = "ticker,exchange,name,segment,sector,industry,bse_code,screener_url,ltp,prev_close,day_open,day_high,day_low,w52_high,w52_low,volume,quote_source,quote_asof,sparkline_json,market_cap_cr,pe,roe_pct,roce_pct,fundamentals_asof";
const ASSET_COLS = ",asset_class,board,unit_label";
/* the broker columns (sql/watchlist_broker_and_gate.sql): the ISIN and BSE symbol, and the live quote's VWAP and circuit band */
const BROKER_COLS = ",isin,bse_symbol,vwap,upper_circuit,lower_circuit";
/* every question about the stocks table asks for the asset columns and the broker columns too; a database that does not have them yet answers 400, and then the same question is asked
   without the newer set first (the broker columns), then without the asset columns. `filter` may be a function, so a question that names a newer column can leave it out on the retry. */
async function askStocks(cols, filter) {
  const f = typeof filter === "function" ? filter() : filter;
  try { return await call("GET", "/rest/v1/stocks" + qs(Object.assign({ select: cols + (S.noAsset ? "" : ASSET_COLS) + (S.noBroker ? "" : BROKER_COLS) }, f))); }
  catch (e) {
    if (e instanceof ApiError && e.status === 400 && !S.noBroker) { S.noBroker = true; return askStocks(cols, filter); }
    if (e instanceof ApiError && e.status === 400 && !S.noAsset) { S.noAsset = true; return askStocks(cols, filter); }
    throw e;
  }
}
/* the 28 benchmark rows (indices and commodities) are priced by the worker whether or not anyone watches them, so they are read for everyone: the pinned strip, the Benchmark Indices
   and Key Commodities lists and the Instrument View all read them. A database without them simply gives none, and the page carries on without the strip. */
function takeBench(rows) {
  let changed = false;
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || typeof r.ticker !== "string" || !isBench(r)) continue;
    const cur = S.bench.get(r.ticker);
    if (cur && tms(cur.quote_asof) > tms(r.quote_asof)) continue;
    S.bench.set(r.ticker, r); S.stocks.set(r.ticker, r); changed = true;
  }
  return changed;
}
async function loadBench() {
  try { takeBench(await askStocks(STOCK_COLS, { exchange: "eq.BENCH", order: "ticker.asc", limit: 60 })); } catch (e) { /* the strip is optional: never let it cost the rest of the page */ }
}
const benchNewest = () => [...S.bench.values()].reduce((m, s) => s.quote_asof && s.quote_asof > m ? s.quote_asof : m, "1970-01-01T00:00:00Z");
const keepBench = () => { for (const [k, v] of S.bench) { const cur = S.stocks.get(k); if (!cur || tms(v.quote_asof) >= tms(cur.quote_asof)) S.stocks.set(k, v); } };
const listedNewest = () => [...S.stocks.values()].reduce((m, s) => !isBench(s) && s.quote_asof && s.quote_asof > m ? s.quote_asof : m, "1970-01-01T00:00:00Z");
/* Benchmark Indices and Key Commodities are ready-made lists of the benchmark rows: nobody edits them, they are made from what is stored, and a row on them can be starred onto My Watchlist */
const VSCOPE = { idx: { name: "Benchmark Indices", kind: "INDEX", noun: "indices" }, cmd: { name: "Key Commodities", kind: "COMMODITY", noun: "commodities" } };
const isVirtual = sc => sc === "idx" || sc === "cmd";
const virtItems = sc => [...S.bench.values()].filter(s => assetOf(s) === VSCOPE[sc].kind).sort((a, b) => a.ticker < b.ticker ? -1 : 1)
  .map(s => ({ id: "v:" + s.ticker, ticker: s.ticker, list_scope: sc, group_name: benchGroup(s.ticker), notes: "", user_id: S.uid, virtual: true }));
const myItems = scope => isVirtual(scope) ? virtItems(scope) : S.items.filter(i => i.list_scope === scope && (scope === "desk" || i.user_id === S.uid));
const listName = sc => isVirtual(sc) ? VSCOPE[sc].name : sc === "desk" ? "Desk Core" : "My Watchlist";
const addScope = () => isVirtual(S.scope) ? "personal" : S.scope;   // a company found by search goes to My Watchlist when a ready-made list is open
const tickersOf = () => [...new Set(S.items.map(i => i.ticker))];
async function loadAll() {
  const [prof, items] = await Promise.all([
    call("GET", "/rest/v1/profiles" + qs({ select: "id,display_name,is_admin", id: "eq." + S.uid })),
    call("GET", "/rest/v1/watchlist_items" + qs({ select: "id,ticker,list_scope,group_name,notes,user_id", order: "id.asc" }))
  ]);
  const p = (prof && prof[0]) || {};
  S.name = p.display_name || S.email || ""; S.admin = p.is_admin === true;
  S.items = items || [];
  await Promise.all([loadMarket(), loadBench()]);
}
/* Overview reads up to 1,000 filings (the most the database sends in one request) and 500 headlines from the last 3 days, and says so when
   either limit is reached. Briefs for the cards are fetched WITHOUT their long source list: the overview never draws it, and it is the
   heaviest column. The company view fetches the one brief it shows in full. */
const ANN_OVERVIEW = 1000, NEWS_OVERVIEW = 500, ANN_LIST_COLS = "id,ticker,source,title,category,detail,pdf_url,published_at", NEWS_LIST_COLS = "id,ticker,outlet,title,snippet,url,published_at";
const BRIEF_LIST = "ticker,brief_date,catalyst_tag,bullets,updated_at", BRIEF_FULL = BRIEF_LIST + ",sources_json";
const briefSince = () => new Date(Date.now() - 10 * DAY).toISOString().slice(0, 10);
/* keep the newest brief of each stock, and remember the newest change seen so the next poll can ask only for what changed after it */
function mergeBriefs(rows) {
  let changed = false;
  for (const b of Array.isArray(rows) ? rows : []) {
    if (!b || typeof b.ticker !== "string") continue;
    if (typeof b.updated_at === "string" && tms(b.updated_at) > tms(S.briefMax)) S.briefMax = b.updated_at;
    const cur = S.briefs.get(b.ticker);
    if (!cur || String(b.brief_date) >= String(cur.brief_date)) { S.briefs.set(b.ticker, b); changed = true; }
  }
  return changed;
}
async function loadMarket() {
  const t = tickersOf();
  if (!t.length) { S.stocks = new Map(); keepBench(); S.anns = []; S.news = []; S.briefs = new Map(); S.briefMax = ""; S.cap = { anns: false, news: false }; S.blocks = new Map(); S.blocksOk = false; S.sig = new Map(); return; }
  const f = inList(t), since = new Date(Date.now() - 3 * DAY).toISOString();
  const blocksP = fetchBlockCue(f);   // optional: the table may not exist yet
  const sigP = fetchSignals(f);       // optional: the read-only view behind the volume and delivery facts may not exist yet
  const [st, an, nw, br] = await Promise.all([
    askStocks(STOCK_COLS, { ticker: f }),
    call("GET", "/rest/v1/announcements" + qs({ select: ANN_LIST_COLS, ticker: f, published_at: "gte." + since, order: "published_at.desc", limit: ANN_OVERVIEW })),
    call("GET", "/rest/v1/news_items" + qs({ select: NEWS_LIST_COLS, ticker: f, published_at: "gte." + since, order: "published_at.desc", limit: NEWS_OVERVIEW })),
    call("GET", "/rest/v1/stock_briefs" + qs({ select: BRIEF_LIST, ticker: f, brief_date: "gte." + briefSince(), order: "brief_date.desc", limit: 600 }))
  ]);
  S.stocks = new Map((st || []).map(s => [s.ticker, s])); keepBench();
  setBlockCue(await blocksP);
  setSignals(await sigP);
  S.anns = an || []; S.news = nw || [];
  S.cap = { anns: S.anns.length >= ANN_OVERVIEW, news: S.news.length >= NEWS_OVERVIEW };
  S.briefs = new Map(); S.briefMax = "";
  mergeBriefs(br);
}
const ANN_COLS = "id,source,title,category,detail,pdf_url,published_at", ANN_PAGE = 40, NEWS_PAGE = 25, CAT_SHOW = 30;
const annPath = (f, offset) => "/rest/v1/announcements" + qs({ select: ANN_COLS, ticker: f, order: "published_at.desc,id.desc", limit: ANN_PAGE, offset });
const newsPath = (f, offset) => "/rest/v1/news_items" + qs({ select: "id,outlet,title,snippet,url,published_at", ticker: f, order: "published_at.desc,id.desc", limit: NEWS_PAGE, offset });
async function loadDetail(ticker) {
  S.detail = { ticker, loading: true };
  const f = "eq." + ticker;
  const optional = path => call("GET", path).catch(() => null);   // price and results history may not be set up yet: never let that cost the rest of the page
  const bench = isBench(S.stocks.get(ticker)) || /^(IDX|CMD)-/.test(ticker);
  try {
    const [an, nw, br, st, hi, fi, ac, bd] = await Promise.all([
      call("GET", annPath(f, 0)),
      call("GET", newsPath(f, 0)),
      call("GET", "/rest/v1/stock_briefs" + qs({ select: BRIEF_FULL, ticker: f, order: "brief_date.desc", limit: 1 })),
      S.stocks.has(ticker) ? Promise.resolve(null) : askStocks(STOCK_COLS, { ticker: f }),
      optional("/rest/v1/stock_history" + qs({ select: "closes,points,first_on,last_on,ath,ath_on,atl,atl_on,checked_at", ticker: f })),
      /* the results together with the profile figures; a database that does not have those columns yet answers with an error, and then the results alone are asked for. A benchmark has none of these. */
      bench ? Promise.resolve(null) : call("GET", "/rest/v1/stock_financials" + qs({ select: FIN_COLS, ticker: f })).catch(() => optional("/rest/v1/stock_financials" + qs({ select: "quarterly,annual,fetched_at", ticker: f }))),
      bench ? Promise.resolve(null) : optional("/rest/v1/stock_activity" + qs({ select: "sessions,points,first_on,last_on,through_on,checked_at", ticker: f })),
      bench ? Promise.resolve(null) : optional("/rest/v1/block_deals" + qs({ select: BLK_COLS, ticker: f, order: "deal_on.desc,id.desc", limit: BLK_FETCH }))
    ]);
    if (st && st[0]) { S.stocks.set(ticker, st[0]); liveParked(ticker); }
    if (S.sel === ticker) S.detail = { ticker, anns: an || [], annMore: (an || []).length >= ANN_PAGE, news: nw || [], newsMore: (nw || []).length >= NEWS_PAGE, src: "all", catShow: CAT_SHOW,
      brief: (br && br[0]) || S.briefs.get(ticker) || null, hist: (hi && hi[0]) || null, fin: (fi && fi[0]) || null, act: (ac && ac[0]) || null, blocks: Array.isArray(bd) ? blockRows(bd) : null, blocksCapped: Array.isArray(bd) && bd.length >= BLK_FETCH, bench };
  } catch (e) {
    if (S.sel === ticker) S.detail = { ticker, anns: annsOf(ticker), news: newsOf(ticker), annMore: false, newsMore: false, src: "all", catShow: CAT_SHOW, brief: S.briefs.get(ticker) || null, failed: true };
  }
  if (S.sel === ticker) renderWork();
}
/* older filings and headlines come in together, a page of each, so the feed stays in order with no gaps */
const addRows = (old, rows) => { const have = new Set(old.map(x => x.id)); return old.concat((rows || []).filter(x => !have.has(x.id))); };
async function moreCat() {
  const d = S.detail;
  if (!d || d.loading || d.catBusy || !(d.annMore || d.newsMore)) return;
  d.catBusy = true; d.catErr = false; renderWork();
  const t = d.ticker, f = "eq." + t;
  try {
    const [an, nw] = await Promise.all([d.annMore ? call("GET", annPath(f, d.anns.length)) : null, d.newsMore ? call("GET", newsPath(f, d.news.length)) : null]);
    if (S.detail === d) {
      if (an) { d.anns = addRows(d.anns, an); d.annMore = an.length >= ANN_PAGE; }
      if (nw) { d.news = addRows(d.news, nw); d.newsMore = nw.length >= NEWS_PAGE; }
      d.catShow = (d.catShow || CAT_SHOW) + CAT_SHOW;
    }
  } catch (e) { d.catErr = true; }
  d.catBusy = false;
  if (S.detail === d && S.sel === t) renderWork();
}
const annsOf = t => S.anns.filter(a => a.ticker === t);
const newsOf = t => S.news.filter(n => n.ticker === t);
/* what is new in the last 24 hours: all of it under All, only the Important items under Important. imp and all are always counted, for the switch. */
const freshOf = t => {
  const cut = Date.now() - DAY;
  const ra = annsOf(t).filter(x => tms(x.published_at) >= cut), rn = newsOf(t).filter(x => tms(x.published_at) >= cut);
  const ia = ra.filter(x => isImp(annTopic(x))).length, inn = rn.filter(x => isImp(newsTopic(x))).length;
  const a = S.imp ? ia : ra.length, n = S.imp ? inn : rn.length;
  return { a, n, total: a + n, imp: ia + inn, all: ra.length + rn.length };
};
/* the newest Important filing or headline held for a stock: the line on its card under Important */
function newestImportant(t) {
  let best = null;
  const take = (at, text, iso, topic, src) => { if (!best || at > best.at) best = { at, text, iso, topic, src }; };
  for (const a of annsOf(t)) if (isImp(annTopic(a))) take(tms(a.published_at), a.title, a.published_at, annTopic(a), annIsNse(a) ? "NSE filing" : "BSE filing");
  for (const n of newsOf(t)) if (isImp(newsTopic(n))) take(tms(n.published_at), n.title, n.published_at, newsTopic(n), "News" + (n.outlet ? " · " + String(n.outlet).slice(0, 40) : ""));
  return best ? { text: String(best.text || "Announcement"), topic: best.topic, tag: [dayOf(best.iso), topicName(best.topic), best.src].filter(Boolean).join(" · ") } : null;
}

/* polling: only what changed since the last look, so a quiet minute costs a few hundred bytes */
let pollTimer = 0;
function marketHours() {
  const p = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(new Date());
  const g = k => (p.find(x => x.type === k) || {}).value;
  const mins = (+g("hour")) * 60 + (+g("minute"));
  return !["Sat", "Sun"].includes(g("weekday")) && mins >= 9 * 60 && mins < 16 * 60;
}
async function poll() {
  if (!S.token || document.hidden || S.busy) return;
  const every = marketHours() ? 60e3 : 300e3;
  if (Date.now() - S.lastPoll < every - 2e3) return;
  S.lastPoll = Date.now();
  const t = tickersOf();
  if (!t.length) {
    try { const moved = takeBench(await askStocks(STOCK_COLS, { exchange: "eq.BENCH", quote_asof: "gt." + benchNewest(), limit: 60 })); hideBanner(); if (moved) { render(); sayLive("Market strip updated"); } else renderBar(); }
    catch (e) { if (e.status === 0) showBanner("Can't reach the database. Showing the last data; retrying."); }
    return;
  }
  try {
    const f = inList(t);
    const newest = listedNewest();   // listed companies only: a benchmark's newer quote must not hide an older one
    const benchP = askStocks(STOCK_COLS, { exchange: "eq.BENCH", quote_asof: "gt." + benchNewest(), limit: 60 }).catch(() => null);
    const maxA = S.anns.reduce((m, a) => Math.max(m, a.id), 0), maxN = S.news.reduce((m, a) => Math.max(m, a.id), 0);
    /* the fourth question asks only for briefs changed after the newest one already held (and never their source list), so a quiet minute is four small requests */
    const [st, an, nw, br] = await Promise.all([
      askStocks(STOCK_COLS, { ticker: f, quote_asof: "gt." + newest }),
      call("GET", "/rest/v1/announcements" + qs({ select: ANN_LIST_COLS, ticker: f, id: "gt." + maxA, order: "published_at.desc", limit: 200 })),
      call("GET", "/rest/v1/news_items" + qs({ select: NEWS_LIST_COLS, ticker: f, id: "gt." + maxN, order: "published_at.desc", limit: 200 })),
      call("GET", "/rest/v1/stock_briefs" + qs({ select: BRIEF_LIST, ticker: f, brief_date: "gte." + briefSince(), updated_at: "gt." + (S.briefMax || "1970-01-01T00:00:00Z"), order: "updated_at.asc", limit: 200 }))
    ]);
    let changed = false;
    for (const s of st || []) { S.stocks.set(s.ticker, s); if (S.bench.has(s.ticker)) S.bench.set(s.ticker, s); changed = true; }
    if (takeBench(await benchP)) changed = true;
    if (an && an.length) { S.anns = an.concat(S.anns); changed = true; }
    if (nw && nw.length) { S.news = nw.concat(S.news); changed = true; }
    if (mergeBriefs(br)) changed = true;
    if (Date.now() - S.blocksAt > BLK_REFRESH && setBlockCue(await fetchBlockCue(f))) changed = true;
    if (Date.now() - S.sigAt > SIG_REFRESH && setSignals(await fetchSignals(f))) changed = true;
    hideBanner();
    if (S.view === "overview" && S.sub === "glance") loadGlance();   // a no-op until the results are 15 minutes old
    if (S.view === "overview" && S.sub === "bulk") loadBulk();       // likewise: a no-op until the stored deals are 15 minutes old
    if (changed) { render(); sayLive("Watchlist updated"); } else renderBar();
  } catch (e) { if (e.status === 0) showBanner("Can't reach the database. Showing the last data; retrying."); }
}
const startPolling = () => { clearInterval(pollTimer); pollTimer = setInterval(poll, 20e3); };
document.addEventListener("visibilitychange", () => { if (!document.hidden && S.token) { S.lastPoll = 0; poll(); liveTick(); } });

/* ---------- live prices: the live-quotes function (supabase/functions/live-quotes) ----------
   While this tab is showing and a market is open (equities and indices 09:15-15:30 IST, Monday to Friday; MCX commodities 09:00-23:30 IST, only while a commodity is on the
   page's lists or on screen) the page asks the function for fresh quotes every 20 seconds. The function sits on the same project address as the database, so the page contacts no
   new host; it answers only a signed-in member and the Upstox token never reaches this page. If it is not deployed, is busy, says no or the market is shut, the page keeps showing
   the stored quotes and says nothing. The same function gives one company, index or commodity at once: a quote that is blank (or, in a session, old) is asked for the moment the
   company is opened or added, and the new ticker joins the next 20-second round on its own. */
const LQ = { timer: 0, tick: 0, busy: false, at: 0, ok: false, mcx: false, dead: 0, hold: 0, fails: 0, asked: new Map(), parked: new Map() };
const LIVE_EVERY = 20e3, LIVE_PATH = "/functions/v1/live-quotes", LQ_NUM = ["ltp", "day_open", "day_high", "day_low", "prev_close", "w52_high", "w52_low", "volume", "vwap", "upper_circuit", "lower_circuit"];
function istClock(now) {
  const p = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(now || new Date());
  const g = k => (p.find(x => x.type === k) || {}).value;
  return { wd: g("weekday"), mins: ((+g("hour")) % 24) * 60 + (+g("minute")) };
}
function sessionOpen(mcx, now) { const c = istClock(now); return c.wd !== "Sat" && c.wd !== "Sun" && (mcx ? c.mins >= 540 && c.mins < 1410 : c.mins >= 555 && c.mins < 930); }
const mcxWanted = () => S.asset === "cmd" || S.scope === "cmd" || (S.view === "stock" && /^CMD-/.test(S.sel || "")) || tickersOf().some(t => /^CMD-/.test(t));
const liveWanted = () => sessionOpen(false) || (mcxWanted() && sessionOpen(true));
/* the quote of a stock, index or commodity is worth asking for at once when it is blank, or has no opening price (the change is measured from it), or, in a session, is over 90 seconds old */
const needsLive = s => !s || num(s.ltp) === null || num(s.prev_close) === null || (sessionOpen(isBench(s) && assetOf(s) === "COMMODITY" && /^₹/.test(s.unit_label || ""), new Date()) && Date.now() - tms(s.quote_asof) > 90e3);
async function liveCall(body) {   // the same door as every other request, so it carries the same headers, the same one retry after a refreshed sign-in and no other way out
  try { return { status: 200, j: await call(body ? "POST" : "GET", LIVE_PATH, { body, quiet: true }) }; }
  catch (e) { return { status: e instanceof ApiError ? e.status : 0 }; }   // not reachable, not deployed or refused: the stored quotes stay
}
/* Merges the quotes the function sent into the rows the page holds, field by field and only figures of the right kind; a quote older than the one held is ignored. Returns the tickers that changed. */
function liveTake(quotes) {
  const moved = new Set();
  if (!quotes || typeof quotes !== "object") return moved;
  for (const t of Object.keys(quotes).slice(0, 400)) {
    const q = quotes[t], s = S.stocks.get(t);
    if (!q || typeof q !== "object" || typeof q.ltp !== "number" || !(q.ltp > 0)) continue;
    if (!s) { if (LQ.parked.size < 40) LQ.parked.set(t, q); continue; }   // a company opened from search: its row arrives with the page's own request, and the quote is applied then
    if (typeof q.quote_asof === "string" && s.quote_asof && tms(q.quote_asof) < tms(s.quote_asof)) continue;
    for (const k of LQ_NUM) if (k in q) s[k] = typeof q[k] === "number" && isFinite(q[k]) ? q[k] : null;
    if (q.quote_source === "upstox" || q.quote_source === "yahoo") s.quote_source = q.quote_source;
    if (typeof q.quote_asof === "string" && !isNaN(Date.parse(q.quote_asof))) s.quote_asof = q.quote_asof;
    if (isBench(s) && typeof q.unit_label === "string" && q.unit_label && q.unit_label.length <= 12) s.unit_label = q.unit_label;
    if (S.bench.has(t)) S.bench.set(t, s);
    moved.add(t);
  }
  return moved;
}
function liveParked(t) { const q = LQ.parked.get(t); if (!q) return false; LQ.parked.delete(t); return liveTake({ [t]: q }).size > 0; }
function liveRender(moved) {
  renderBar(); renderStrip(); if (R.list) renderRail();
  if (!moved || S.view !== "stock" || moved.has(S.sel)) renderWork();   // a company on screen is redrawn only when its own quote moved
}
async function liveTick() {
  if (!S.token || LQ.busy || S.busy || S.offline || document.visibilityState !== "visible" || LQ.dead > Date.now() || LQ.hold > Date.now()) return;
  if (!liveWanted()) { if (LQ.ok) { LQ.ok = false; renderBar(); } return; }
  LQ.busy = true;
  try {
    const r = await liveCall();
    if (!S.token) return;
    if (r.status === 404 || r.status === 405) { LQ.dead = Date.now() + 10 * 60e3; LQ.ok = false; renderBar(); return; }   // not deployed: look again in ten minutes
    if (r.status !== 200 || !r.j || r.j.ok !== true) { LQ.ok = false; LQ.fails = Math.min(LQ.fails + 1, 5); LQ.hold = Date.now() + Math.min(300e3, LIVE_EVERY * 2 ** LQ.fails); renderBar(); return; }
    LQ.ok = true; LQ.fails = 0; LQ.mcx = mcxWanted() && !sessionOpen(false);
    const at = Date.parse(r.j.at); LQ.at = isNaN(at) ? Date.now() : Math.min(at, Date.now());
    const moved = liveTake(r.j.quotes);
    if (moved.size) liveRender(moved); else renderBar();
  } finally { LQ.busy = false; }
}
/* One round for the tickers named: shows a soft pulse on their price while it is fetched, and resolves to how many quotes came back (never rejects). */
async function liveAsk(tickers) {
  const now = Date.now(), want = [...new Set(tickers)].filter(t => typeof t === "string" && /^[A-Z0-9&.-]{1,30}$/.test(t) && now - (LQ.asked.get(t) || 0) > 15e3).slice(0, 20);
  if (!S.token || !want.length || LQ.dead > now) return { got: 0 };
  if (LQ.asked.size > 400) LQ.asked.clear();
  for (const t of want) { LQ.asked.set(t, now); S.pulse.add(t); }
  let got = 0;
  try {
    const r = await liveCall({ tickers: want });
    if (!S.token) return { got: 0 };
    if (r.status === 404 || r.status === 405) LQ.dead = Date.now() + 10 * 60e3;
    else if (r.status === 200 && r.j && r.j.ok === true) {
      const moved = liveTake(r.j.quotes); got = moved.size;
      for (const t of want) if (!(r.j.quotes && r.j.quotes[t])) LQ.asked.set(t, Date.now() + 45e3);   // nothing for it: not asked again for a minute
    }
  } finally {
    for (const t of want) S.pulse.delete(t);
    if (S.token) { renderBar(); renderStrip(); if (R.list) renderRail(); renderWork(); }
  }
  return { got };
}
function startLive() {
  clearInterval(LQ.timer); clearInterval(LQ.tick);
  LQ.timer = setInterval(liveTick, LIVE_EVERY);
  LQ.tick = setInterval(() => { if (LQ.ok && document.visibilityState === "visible") renderBar(); }, 5e3);   // keeps "12s ago" honest between rounds
  liveTick();
}
function stopLive() { clearInterval(LQ.timer); clearInterval(LQ.tick); Object.assign(LQ, { timer: 0, tick: 0, busy: false, at: 0, ok: false, dead: 0, hold: 0, fails: 0 }); LQ.asked.clear(); LQ.parked.clear(); S.pulse.clear(); }

/* ---------- small UI helpers ---------- */
let toastTimer = 0;
function toast(text, bad) { const t = $("#toast"); t.textContent = text; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4200); }
function bannerH() { const b = $("#banner"); document.documentElement.style.setProperty("--banner-h", b.hidden ? "0px" : b.offsetHeight + "px"); }
function showBanner(t) { const b = $("#banner"); b.textContent = t; b.hidden = false; bannerH(); }
function hideBanner() { $("#banner").hidden = true; bannerH(); }
const busy = on => { S.busy = Math.max(0, S.busy + (on ? 1 : -1)); if (!S.busy && S.dirty) { S.dirty = false; render(); } };
const exch = s => isBench(s) ? benchLabel(s) : s.exchange === "BSE" ? (s.board === "SME" ? "BSE SME" : "BSE") : s.segment === "S" ? "NSE SME" : "NSE";
/* Yahoo's price is about 15 minutes behind only while the market is open and the price is from today. A price Yahoo last had a trade for
   long ago (a thinly traded SME stock) is labelled as the last trade, and after the close it is the last price of a session. */
function yahooStamp(s) {
  const day = dayOf(s.quote_asof);
  if (!marketHours() || !day || day !== dayOf(new Date().toISOString())) return "End of day";
  return (Date.now() - tms(s.quote_asof)) / 6e4 <= 45 ? "~15 min delayed" : "Last traded";
}
/* An Upstox quote is live while the market is open and the quote is from today and under 15 minutes old. One stamped at the close (15:30 IST or later) is that session's final price. */
const istMinutes = iso => { const d = new Date(iso); if (isNaN(d)) return -1; const p = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }).formatToParts(d); return (+p.find(x => x.type === "hour").value) * 60 + (+p.find(x => x.type === "minute").value); };
function upstoxStamp(s) {
  const day = dayOf(s.quote_asof);
  if (!marketHours() || !day || day !== dayOf(new Date().toISOString()) || istMinutes(s.quote_asof) >= 15 * 60 + 30) return "End of day";
  const mins = (Date.now() - tms(s.quote_asof)) / 6e4;
  return mins <= 15 ? "Live \u00b7 updated " + ago(s.quote_asof) : "Last traded \u00b7 updated " + ago(s.quote_asof);
}
const isLive = s => !!s && s.quote_source === "upstox" && upstoxStamp(s).startsWith("Live");
const stamp = s => !s || num(s.ltp) === null ? "" : s.quote_source === "upstox" ? upstoxStamp(s) : s.quote_source === "yahoo" ? yahooStamp(s) : s.quote_source === "bhavcopy" ? "End of day" : s.quote_source === "screener" ? "Screener price, may lag" : "";
function spark(vals, neutral) {
  const v = (vals || []).map(num).filter(x => x !== null);
  const s = sv("svg", { viewBox: "0 0 120 34", class: "spark", preserveAspectRatio: "none", role: "img", "aria-label": v.length > 1 ? "Price over the last " + v.length + " sessions" : "No chart yet" });
  if (v.length < 2) return s;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((x, i) => (i / (v.length - 1) * 118 + 1).toFixed(1) + "," + (31 - (x - lo) / span * 28).toFixed(1)).join(" ");
  s.appendChild(sv("polyline", { points: pts, fill: "none", stroke: neutral ? "#427872" : v[v.length - 1] >= v[0] ? "#044f48" : "#b3382c", "stroke-width": "1.6", "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round" }));
  return s;
}
const sectorLine = s => [s.sector, s.industry && s.industry !== s.sector ? s.industry : ""].filter(Boolean).join(" · ");
const hostOk = (u, re) => { try { const x = new URL(u); return x.protocol === "https:" && re.test(x.hostname) ? x.href : ""; } catch (e) { return ""; } };
const slug = v => String(v || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "stock";

/* ---------- list helpers ---------- */
const CORE = "Core", CAP = { personal: 60, desk: 100 };
const cleanGroup = v => String(v || "").replace(/\s+/g, " ").trim().slice(0, 40);
const groupOrder = (a, b) => a === CORE ? -1 : b === CORE ? 1 : a.localeCompare(b);
const groupsOf = scope => { const g = new Set(isVirtual(scope) ? [] : [CORE]); for (const i of myItems(scope)) g.add(i.group_name || CORE); return [...g].sort(groupOrder); };
const canEdit = () => !isVirtual(S.scope) && (S.scope === "personal" || S.admin);
const canAdd = () => addScope() === "personal" || S.admin;
const personalItem = t => S.items.find(i => i.list_scope === "personal" && i.user_id === S.uid && i.ticker === t);
const desc = (x, y) => x === null && y === null ? 0 : x === null ? 1 : y === null ? -1 : y - x;
function sortRows(rows) {
  const by = {
    chg: (a, b) => desc(a.chg, b.chg),   // percent from the previous close: points, rupees and dollars cannot be compared across instruments, percent can
    ltp: (a, b) => desc(a.stock ? num(a.stock.ltp) : null, b.stock ? num(b.stock.ltp) : null),
    az: (a, b) => a.item.ticker.localeCompare(b.item.ticker),
    upd: (a, b) => b.fresh.total - a.fresh.total
  }[S.sort] || (() => 0);
  return rows.sort((a, b) => by(a, b) || a.item.ticker.localeCompare(b.item.ticker));
}
/* one row per list entry: its stock, the move from the previous close (dc: { abs, pct } or null; chg and pct are its percent), and its fresh items.
   The asset filter of the rail applies here, so the rail, the overview and the movers always show the same stocks; `all` asks for the list as it is. */
const rowsOf = (scope, all) => myItems(scope).map(item => { const stock = S.stocks.get(item.ticker) || null; const dc = stock ? moveOf(stock) : null; return { item, stock, dc, chg: dc ? dc.pct : null, pct: dc ? dc.pct : null, fresh: freshOf(item.ticker) }; })
  .filter(r => all || passAsset(r.stock, r.item.ticker));
const briefHead = (t, filingFallback = true) => {
  const b = S.briefs.get(t), f = b && b.catalyst_tag !== "No Update" && Array.isArray(b.bullets) ? b.bullets[0] : null;
  if (f && typeof f.t === "string") {
    /* the card's briefs come without their source list: the bullet's own tag (written by the worker) when it has one, else the brief's date */
    const tag = tagsOf(f, Array.isArray(b.sources_json) ? b.sources_json : [])[0], day = briefDay(b.brief_date);
    return { text: f.t, tag: tag ? tagText(tag) : "AI summary" + (day ? " · " + day : "") };
  }
  const a = filingFallback ? annsOf(t)[0] : null;
  return a ? { text: a.title, topic: annTopic(a), tag: [dayOf(a.published_at), topicName(annTopic(a)), a.source === "nse" ? "NSE filing" : a.source === "bse" ? "BSE filing" : "Exchange filing"].filter(Boolean).join(" · ") } : null;
};

/* ---------- changes the member makes ---------- */
async function addStock(ticker, group, scope, created) {
  scope = scope || S.scope;
  if (scope === "desk" && !S.admin) { toast("Only desk admins can change Desk Core.", true); return false; }
  if (myItems(scope).some(i => i.ticker === ticker)) { toast(ticker + " is already on this list."); return false; }
  if (myItems(scope).length >= CAP[scope]) { toast("This list is full (" + CAP[scope] + " stocks). Remove one first.", true); return false; }
  busy(true);
  try {
    const rows = await call("POST", "/rest/v1/watchlist_items", { body: { ticker, list_scope: scope, group_name: cleanGroup(group) || CORE }, prefer: "return=representation" });
    if (rows && rows[0]) S.items.push(rows[0]);
    await loadMarket();
    toast(ticker + " added.");
    sayLive(ticker + " added");
    liveAsk([ticker]).catch(() => ({ got: 0 })).then(r => { if (created && !r.got) toast("Added. Prices appear after the next sync, within about two hours."); });   // its price loads in about half a second
    return true;
  } catch (e) { toast(friendly(e), true); return false; } finally { busy(false); render(); }
}
async function moveItem(item, group) {
  const g = cleanGroup(group);
  if (!g || g === item.group_name) { S.openMove = 0; renderList(true); return; }
  busy(true);
  try {
    await call("PATCH", "/rest/v1/watchlist_items" + qs({ id: "eq." + item.id }), { body: { group_name: g }, prefer: "return=minimal" });
    item.group_name = g; S.openMove = 0; toast(item.ticker + " moved to " + g + ".");
  } catch (e) { toast(friendly(e), true); } finally { busy(false); renderList(true); }
}
async function removeItem(item) {
  busy(true);
  try {
    await call("DELETE", "/rest/v1/watchlist_items" + qs({ id: "eq." + item.id }), { prefer: "return=minimal" });
    S.items = S.items.filter(i => i.id !== item.id); S.armed = 0;
    if (S.sel === item.ticker && !S.items.some(i => i.ticker === item.ticker)) { S.sel = ""; S.detail = null; go("overview", "rail"); }
    toast(item.ticker + " removed.");
    if (!tickersOf().length) { S.stocks = new Map(); S.anns = []; S.news = []; S.briefs = new Map(); S.briefMax = ""; S.cap = { anns: false, news: false }; S.blocks = new Map(); S.blocksOk = false; }
  } catch (e) { toast(friendly(e), true); } finally { busy(false); render(); }
}
async function renameGroup(scope, from, to) {
  const g = cleanGroup(to);
  if (!g || g === from) { S.renaming = ""; renderList(true); return; }
  busy(true);
  try {
    const f = { list_scope: "eq." + scope, group_name: "eq." + from };
    if (scope === "personal") f.user_id = "eq." + S.uid;
    await call("PATCH", "/rest/v1/watchlist_items" + qs(f), { body: { group_name: g }, prefer: "return=minimal" });
    for (const i of myItems(scope)) if (i.group_name === from) i.group_name = g;
    S.collapsed.delete(scope + "|" + from); savePrefs();
    toast("Group renamed to " + g + ".");
  } catch (e) { toast(friendly(e), true); } finally { busy(false); S.renaming = ""; renderList(true); render(); }
}
async function saveNote(item, text, status, btn) {
  busy(true); btn.disabled = true; status.textContent = "Saving";
  try {
    await call("PATCH", "/rest/v1/watchlist_items" + qs({ id: "eq." + item.id }), { body: { notes: text.slice(0, 280) }, prefer: "return=minimal" });
    item.notes = text.slice(0, 280); status.textContent = "Saved";
  } catch (e) { status.textContent = friendly(e); } finally { busy(false); btn.disabled = false; }
}
async function addOnDemand(code, name, group, isBse) {
  busy(true);
  try {
    const body = isBse ? { p_code: code } : { p_symbol: code };
    if (name) body.p_name = name;
    const t = await call("POST", "/rest/v1/rpc/" + (isBse ? "add_bse_stock" : "add_equity_stock"), { body });
    busy(false);
    return await addStock(typeof t === "string" ? t : code, group, addScope(), true);
  } catch (e) { busy(false); toast(friendly(e), true); return false; }
}

/* ---------- CSV export (text cells are guarded so a spreadsheet never runs one as a formula) ---------- */
const csvQuote = s => /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
const csvText = v => { let s = v === null || v === undefined ? "" : String(v); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return csvQuote(s); };
const csvNum = v => num(v) === null ? "" : String(num(v));
/* one download for every export: a byte-order mark so Excel reads the rupee text correctly, CRLF line ends, a dated file name */
function saveCsv(lines, prefix) {
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const blob = new Blob(["﻿" + lines.join("\r\n") + "\r\n"], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob), a = el("a");
  a.href = url; a.download = prefix + "-" + day + ".csv";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function exportCsv() {
  const head = ["Ticker", "Company", "Exchange", "Group", "LTP (INR)", "Change vs previous close %", "Market cap (INR Cr)", "P/E", "ROCE %", "Price as of", "Note"];
  const lines = [head.map(csvText).join(",")];
  for (const r of sortRows(rowsOf("personal", true).filter(x => !isBench(x.stock) && !/^(IDX|CMD)-/.test(x.item.ticker)).sort((a, b) => a.item.ticker.localeCompare(b.item.ticker)))) {
    const s = r.stock || {};
    lines.push([csvText(r.item.ticker), csvText(s.name || ""), csvText(r.stock ? exch(s) : ""), csvText(r.item.group_name), csvNum(s.ltp), r.pct === null ? "" : csvNum(Math.round(r.pct * 100) / 100), csvNum(s.market_cap_cr), csvNum(s.pe), csvNum(s.roce_pct), csvText(s.quote_asof || ""), csvText(r.item.notes)].join(","));
  }
  saveCsv(lines, "nuvont-watchlist");
  toast("Exported " + (lines.length - 1) + " stocks.");
}

/* ---------- navigation ---------- */
function go(view, mobile) {
  S.view = view;
  document.body.dataset.m = mobile || (view === "stock" ? "stock" : "digest");
  render();
}
function openStock(t) {
  S.sel = t; S.detail = null; S.view = "stock"; document.body.dataset.m = "stock";
  if (needsLive(S.stocks.get(t))) liveAsk([t]);   // what is stored is shown at once; a blank or old quote is refreshed in about half a second
  render(); loadDetail(t); window.scrollTo(0, 0);
}
function setMobile(m) {
  document.body.dataset.m = m;
  if (m === "digest") S.view = "overview";
  for (const b of document.querySelectorAll("#msw button")) b.setAttribute("aria-selected", String(b.dataset.m === m));
  renderWork(); window.scrollTo(0, 0);
}

/* ---------- the left rail ---------- */
const R = {};
function buildRail() {
  const rail = clear($("#rail"));
  const top = el("div", "rail-top");
  const add = el("div", "addrow");
  const sbox = el("div", "sbox"); sbox.appendChild(icon("search"));
  const inp = el("input", "in"); inp.type = "search"; inp.placeholder = "Search NSE or BSE"; inp.autocomplete = "off"; inp.maxLength = 30; inp.id = "find";
  inp.setAttribute("aria-label", "Search a company to add"); inp.setAttribute("role", "combobox"); inp.setAttribute("aria-expanded", "false"); inp.setAttribute("aria-controls", "find-res");
  sbox.appendChild(inp);
  const grp = el("select", "in"); grp.setAttribute("aria-label", "Add to group"); grp.id = "grp";
  const res = el("div", "res"); res.id = "find-res"; res.hidden = true; res.setAttribute("role", "listbox");
  add.append(sbox, grp, res);
  const newg = el("div", "newgrp"); const ngi = el("input", "in"); ngi.placeholder = "New group name (up to 40 characters)"; ngi.maxLength = 40; ngi.setAttribute("aria-label", "New group name"); newg.appendChild(ngi);
  const sw = el("div", "switch"); sw.setAttribute("role", "tablist"); sw.setAttribute("aria-label", "List");
  const sc = {};
  for (const [v, label] of [["personal", "My Watchlist"], ["desk", "Desk Core"], ["idx", "Benchmark Indices"], ["cmd", "Key Commodities"]]) {
    const b = el("button", null, label); b.type = "button"; b.setAttribute("role", "tab"); b.dataset.scope = v; sc[v] = b;
    b.addEventListener("click", () => { S.scope = v; S.openMove = 0; S.armed = 0; closeRes(); render(); });
    sw.appendChild(b);
  }
  /* the asset filter: one pill each for everything on the list, equities on a main board, NSE SME, BSE SME, indices and commodities, with how many each holds */
  const pills = el("div", "apills"); pills.setAttribute("role", "group"); pills.setAttribute("aria-label", "Show only");
  const pill = {};
  for (const [k, label] of ASSETS) {
    const b = el("button", "apill", label); b.type = "button"; b.dataset.a = k; const n = el("b", null, "0"); b.appendChild(n); pill[k] = { b, n };
    b.addEventListener("click", () => { S.asset = k; render(); const x = R.pill[k]; if (x) x.b.focus(); });
    pills.appendChild(b);
  }
  const tools = el("div", "tools");
  const sl = el("label", null, "Sort"); const sel = el("select", "in"); sel.setAttribute("aria-label", "Sort stocks by");
  for (const [v, t] of [["chg", "% Change"], ["ltp", "LTP"], ["az", "A–Z"], ["upd", "Updates"]]) { const o = el("option", null, t); o.value = v; sel.appendChild(o); }
  sel.addEventListener("change", () => { S.sort = sel.value; savePrefs(); render(); });
  sl.appendChild(sel);
  const ex = el("button", "btn sm", "Export my list (CSV)"); ex.type = "button"; ex.addEventListener("click", exportCsv);
  tools.append(sl, ex);
  top.append(add, newg, sw, pills, tools);
  const scroll = el("div", "rail-scroll"); const list = el("div"); list.id = "rail-list"; scroll.appendChild(list);
  const foot = el("div", "rail-foot");
  rail.append(top, scroll, foot);
  Object.assign(R, { inp, grp, res, newg, ngi, sc, pill, sel, list, foot });
  R.sig = ""; R.seq = 0; R.active = -1;

  grp.addEventListener("change", () => { const mk = grp.value === "\u0000new"; newg.classList.toggle("on", mk); if (mk) ngi.focus(); else S.addGroup = grp.value; });
  inp.addEventListener("input", () => {
    clearTimeout(R.timer);
    const v = cleanQuery(inp.value);
    if (!v) { closeRes(); return; }
    R.timer = setTimeout(() => runSearch(v), 220);
  });
  inp.addEventListener("keydown", e => {
    const btns = [...res.querySelectorAll("button[data-t]")];
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !btns.length) { const first = R.list.querySelector(".row-main"); if (e.key === "ArrowDown" && first) { e.preventDefault(); first.focus(); } return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { if (!btns.length) return; e.preventDefault(); R.active = (R.active + (e.key === "ArrowDown" ? 1 : -1) + btns.length) % btns.length; btns.forEach((b, i) => b.setAttribute("aria-selected", String(i === R.active))); btns[R.active].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "Enter") { e.preventDefault(); const b = btns[R.active >= 0 ? R.active : 0]; if (b) b.click(); }
    else if (e.key === "Escape") closeRes();
  });
  document.addEventListener("click", e => { if (!add.contains(e.target)) closeRes(); });
  /* Up and Down move through the rows of the list, Home and End jump to the first and last; Enter opens the focused row. Up from the first row goes back to the search box. */
  list.addEventListener("keydown", e => {
    const here = e.target && e.target.closest ? e.target.closest(".row-main") : null;
    if (!here || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key) || e.altKey || e.ctrlKey || e.metaKey) return;
    const all = [...list.querySelectorAll(".row-main")], i = all.indexOf(here);
    if (i < 0) return;
    e.preventDefault();
    if (e.key === "ArrowUp" && i === 0) { inp.focus(); return; }
    const to = e.key === "ArrowDown" ? all[i + 1] : e.key === "ArrowUp" ? all[i - 1] : e.key === "Home" ? all[0] : all[all.length - 1];
    if (to) { to.focus(); to.scrollIntoView({ block: "nearest" }); }
  });
}
const cleanQuery = v => String(v || "").replace(/[^A-Za-z0-9 &.\-]/g, "").replace(/\s+/g, " ").trim().slice(0, 30);
function closeRes() { clearTimeout(R.timer); R.seq = (R.seq || 0) + 1; R.res.hidden = true; clear(R.res); R.inp.setAttribute("aria-expanded", "false"); R.active = -1; }
function chosenGroup() {
  if (R.grp.value === "\u0000new") {
    const g = cleanGroup(R.ngi.value);
    if (!g) { toast("Name the new group first.", true); R.ngi.focus(); return ""; }
    return g;
  }
  return R.grp.value || CORE;
}
async function runSearch(v) {
  const my = R.seq = (R.seq || 0) + 1, isCode = /^\d{6}$/.test(v), isIsin = /^IN[E9][0-9A-Z]{9}$/i.test(v);
  let rows;
  try {
    /* a company is found by its NSE symbol, name, BSE scrip code, BSE symbol or ISIN (the last two only when the database has the broker columns) */
    const filter = () => isIsin && !S.noBroker ? "(isin.eq." + v.toUpperCase() + ")"
      : isCode ? "(bse_code.eq." + v + ",ticker.eq." + v + ")"
      : "(ticker.ilike." + v + "*,name.ilike.*" + v + "*" + (S.noBroker ? "" : ",bse_symbol.ilike." + v + "*") + ")";
    rows = await askStocks("ticker,name,exchange,segment,bse_code", () => ({ or: filter(), order: "ticker.asc", limit: 14 }));
  } catch (e) { if (my === R.seq) showRes([], v, friendly(e)); return; }
  if (my !== R.seq) return;
  const up = v.toUpperCase();
  const rank = r => r.ticker === up || r.bse_symbol === up || r.isin === up ? 0 : r.ticker.startsWith(up) || (r.bse_symbol || "").startsWith(up) ? 1 : (r.name || "").toUpperCase().startsWith(up) ? 2 : 3;
  showRes((rows || []).sort((a, b) => rank(a) - rank(b) || a.ticker.localeCompare(b.ticker)).slice(0, 8), v, "");
}
function showRes(rows, v, err) {
  const res = clear(R.res); R.active = rows.length ? 0 : -1;
  rows.forEach((r, i) => {
    const mine = myItems(addScope()).some(x => x.ticker === r.ticker);
    const b = el("button"); b.type = "button"; b.dataset.t = r.ticker; b.setAttribute("role", "option"); b.setAttribute("aria-selected", String(i === 0));
    b.append(el("span", "t", showName(r.ticker, r)), el("span", "xt", mine ? "Added" : exch(r)), el("span", "n", isBench(r) ? unitNote(r) : r.name || ""));
    b.addEventListener("click", async () => {
      if (mine) { toast(showName(r.ticker, r) + " is already on " + (isVirtual(S.scope) ? listName(addScope()) : "this list") + "."); return; }
      const g = chosenGroup(); if (!g) return;
      if (await addStock(r.ticker, g, addScope())) { R.inp.value = ""; R.ngi.value = ""; closeRes(); }
    });
    res.appendChild(b);
  });
  if (!rows.length) {
    if (err) res.appendChild(el("div", "empty", err));
    else if (/^\d{6}$/.test(v) && v[0] !== "5") res.appendChild(el("div", "empty", "No match. A BSE scrip code is six digits and starts with 5."));
    else if (/^\d{6}$/.test(v) || (/^[A-Za-z0-9&-]{2,20}$/.test(v) && !/^\d+$/.test(v) && !/^(IDX|CMD)-/i.test(v))) {
      /* nothing tracked matches: a valid BSE scrip code or a new NSE symbol can be added on the spot. The company name is optional; the workers fill in the rest at the next sync. */
      const code = /^\d{6}$/.test(v), sym = v.toUpperCase(), f = el("div", "bse");
      f.appendChild(el("div", null, (code ? "BSE code " + v : "NSE symbol " + sym) + " is not tracked yet. Add it now; the name, prices and filings fill in after the next sync, within about two hours."));
      const nm = el("input", "in"); nm.placeholder = "Company name (optional)"; nm.maxLength = 120; nm.setAttribute("aria-label", "Company name, optional");
      const go2 = el("button", "btn solid", code ? "Add BSE company" : "Add NSE company"); go2.type = "button";
      go2.addEventListener("click", async () => {
        const name = nm.value.replace(/\s+/g, " ").trim();
        if (name && name.length < 2) { toast("A company name is at least 2 characters.", true); nm.focus(); return; }
        const g = chosenGroup(); if (!g) return;
        go2.disabled = true;
        if (await addOnDemand(code ? v : sym, name, g, code)) { R.inp.value = ""; closeRes(); } else go2.disabled = false;
      });
      f.append(nm, go2); res.appendChild(f);
    } else res.appendChild(el("div", "empty", "No match. Search an NSE symbol, a company name, or a BSE scrip code (six digits starting with 5)."));
  }
  res.hidden = false; R.inp.setAttribute("aria-expanded", "true");
}
function renderRail() {
  const edit = canAdd(), as = addScope(), virt = isVirtual(S.scope);
  for (const k in R.sc) R.sc[k].setAttribute("aria-selected", String(S.scope === k));
  R.sel.value = S.sort;
  const all = rowsOf(S.scope, true), count = k => k === "all" ? all.length : all.filter(r => assetKey(r.stock, r.item.ticker) === k).length;
  if (S.asset !== "all" && !count(S.asset)) S.asset = "all";   // the filter that was on has nothing left on this list: show everything
  for (const [k] of ASSETS) { const x = R.pill[k], n = count(k); x.n.textContent = String(n); x.b.setAttribute("aria-pressed", String(S.asset === k)); x.b.disabled = k !== "all" && !n; }
  R.inp.disabled = !edit; R.grp.disabled = !edit;
  R.inp.placeholder = !edit ? "Desk Core is read-only" : virt ? "Search NSE or BSE, adds to My Watchlist" : "Search NSE or BSE";
  const groups = groupsOf(as);
  const keep = R.grp.value === "\u0000new" ? "\u0000new" : (groups.includes(S.addGroup) ? S.addGroup : CORE);
  const sig = as + "\u0002" + groups.join("\u0001");
  if (R.sig !== sig) {
    R.sig = sig; clear(R.grp);
    for (const g of groups) { const o = el("option", null, g); o.value = g; R.grp.appendChild(o); }
    const nw = el("option", null, "New group…"); nw.value = "\u0000new"; R.grp.appendChild(nw);
  }
  R.grp.value = keep; R.newg.classList.toggle("on", edit && keep === "\u0000new");
  const n = all.length;
  R.foot.textContent = "";
  if (virt) R.foot.append(el("span", null, n + " " + VSCOPE[S.scope].noun), el("span", null, "Read-only. Star one to add it to My Watchlist"));
  else R.foot.append(el("span", null, n + " of " + CAP[S.scope] + " stocks"), el("span", null, S.scope === "desk" ? (S.admin ? "You can edit Desk Core" : "Desk Core is read-only for you") : "Only you can see this list"));
  renderList(false);
}
function groupHead(name, count, key, open) {
  const h = el("div", "gh");
  if (S.renaming === key && canEdit()) {
    const inp = el("input", "in rn"); inp.value = name; inp.maxLength = 40; inp.setAttribute("aria-label", "Rename group " + name);
    inp.addEventListener("keydown", e => { if (e.key === "Enter") renameGroup(S.scope, name, inp.value); else if (e.key === "Escape") { S.renaming = ""; renderList(true); } });
    inp.addEventListener("blur", () => { if (S.renaming === key) { S.renaming = ""; renderList(true); } });
    h.appendChild(inp); setTimeout(() => { inp.focus(); inp.select(); }, 0);
    return h;
  }
  const tg = el("button", "tog"); tg.type = "button"; tg.setAttribute("aria-expanded", String(open));
  tg.append(icon("chev"), el("span", null, name), el("span", "cnt", String(count)));
  tg.addEventListener("click", () => { if (S.collapsed.has(key)) S.collapsed.delete(key); else S.collapsed.add(key); savePrefs(); renderList(true); });
  h.appendChild(tg);
  if (canEdit()) {
    const plus = el("button", "gi"); plus.type = "button"; plus.title = "Add a stock to " + name; plus.setAttribute("aria-label", "Add a stock to " + name); plus.appendChild(icon("plus"));
    plus.addEventListener("click", () => { S.addGroup = name; R.grp.value = name; R.newg.classList.remove("on"); R.inp.focus(); });
    const pen = el("button", "gi"); pen.type = "button"; pen.title = "Rename " + name; pen.setAttribute("aria-label", "Rename group " + name); pen.appendChild(icon("pencil"));
    pen.addEventListener("click", () => { S.renaming = key; renderList(true); });
    h.append(plus, pen);
  }
  return h;
}
function rowEl(r) {
  const { item, stock } = r, t = item.ticker, edit = canEdit(), virt = item.virtual === true;
  const li = el("li", "row" + (S.sel === t ? " sel" : "") + (S.armed === item.id || S.openMove === item.id ? " open" : "") + (virt ? " virt" : ""));
  const main = el("button", "row-main"); main.type = "button";
  main.title = stock && stock.name ? stock.name : t;
  main.setAttribute("aria-label", (stock && stock.name ? stock.name : t) + ", " + (stock ? "last price " + price(stock.ltp) + (isBench(stock) ? " " + unitOf(stock) : "") + ", change from previous close " + (r.dc ? moveText(stock, r.dc) : "not available") : "no price yet") + (r.fresh.total ? (S.imp ? ", important new filings or news" : ", new filings or news") : ""));
  const dot = el("span", "dot" + (r.fresh.total ? " on" : "")); if (r.fresh.total) dot.title = (S.imp ? "Important filings or news" : "Filings or news") + " in the last 24 hours";
  const lab = el("span", "lab"); lab.append(el("b", null, showName(t, stock)), el("span", null, stock ? exch(stock) : ""));
  main.append(dot, lab, el("span", "ltp" + (S.pulse.has(t) ? " pulse" : ""), stock ? price(stock.ltp) : "—"), el("span", "chg " + toneFor(stock, r.chg), moveText(stock, r.dc)));
  main.addEventListener("click", () => openStock(t));
  li.appendChild(main);
  if (virt) {
    /* a ready-made list is read-only: the star puts the row on My Watchlist, where its headlines and daily brief are gathered */
    const on = !!personalItem(t), nm = showName(t, stock), st = el("button", "star" + (on ? " on" : "")); st.type = "button"; st.setAttribute("aria-pressed", String(on));
    st.setAttribute("aria-label", on ? nm + " is on My Watchlist" : "Add " + nm + " to My Watchlist"); st.title = on ? "On My Watchlist" : "Add to My Watchlist for headlines and the daily brief"; st.appendChild(icon("star"));
    st.addEventListener("click", () => { if (on) toast(nm + " is already on My Watchlist."); else addStock(t, assetOf(stock) === "COMMODITY" ? "Commodities" : "Indices", "personal"); });
    li.appendChild(st);
  }
  if (edit) {
    const acts = el("span", "acts");
    const mv = el("button", "btn sm", "Move"); mv.type = "button"; mv.dataset.k = "mv-" + item.id;
    mv.addEventListener("click", () => { S.openMove = S.openMove === item.id ? 0 : item.id; S.armed = 0; renderList(true); refocus("mv-" + item.id); });
    const armed = S.armed === item.id;
    const rm = el("button", "btn sm" + (armed ? " danger" : ""), armed ? "Confirm remove" : "Remove"); rm.type = "button"; rm.dataset.k = "rm-" + item.id;
    rm.addEventListener("click", () => {
      if (S.armed === item.id) { clearTimeout(S.armTimer); removeItem(item); return; }
      S.armed = item.id; S.openMove = 0; clearTimeout(S.armTimer);
      S.armTimer = setTimeout(() => { S.armed = 0; renderList(true); }, 4000);
      renderList(true); refocus("rm-" + item.id);
    });
    acts.append(mv, rm); li.appendChild(acts);
    const dots = el("button", "dots"); dots.type = "button"; dots.setAttribute("aria-label", "Actions for " + t); dots.appendChild(icon("dots"));
    dots.addEventListener("click", () => li.classList.toggle("open"));
    li.appendChild(dots);
    if (S.openMove === item.id) {
      const box = el("div", "mv"); box.appendChild(el("span", "mut", "Move " + t + " to"));
      const opts = el("div", "opts");
      for (const g of groupsOf(S.scope)) { const b = el("button", null, g); b.type = "button"; b.setAttribute("aria-pressed", String(g === item.group_name)); b.addEventListener("click", () => moveItem(item, g)); opts.appendChild(b); }
      const ng = el("input", "in"); ng.placeholder = "Or a new group, then press Enter"; ng.maxLength = 40; ng.setAttribute("aria-label", "New group for " + t);
      ng.addEventListener("keydown", e => { if (e.key === "Enter") { const g = cleanGroup(ng.value); if (g) moveItem(item, g); } });
      box.append(opts, ng); li.appendChild(box);
    }
  }
  return li;
}
function refocus(k) { const b = R.list.querySelector('[data-k="' + k + '"]'); if (b) b.focus(); }
function renderList(force) {
  const ae = document.activeElement;
  if (!force && ae && ae.tagName === "INPUT" && R.list.contains(ae)) return;
  const keepFocus = ae && ae.classList && ae.classList.contains("row-main") && R.list.contains(ae) ? ae.title : null;
  const list = clear(R.list), rows = rowsOf(S.scope);
  if (!rows.length) {
    const e = el("div", "empty-rail"), have = myItems(S.scope).length;
    if (have) e.append(el("b", null, "Nothing in this filter"), el("span", null, "Choose All above to see every stock on this list."));
    else if (isVirtual(S.scope)) e.append(el("b", null, VSCOPE[S.scope].name + " is empty"), el("span", null, "The benchmark rows have not been stored yet. They appear after the next sync run."));
    else e.append(el("b", null, S.scope === "desk" ? "Desk Core is empty" : "Your watchlist is empty"), el("span", null, canEdit() ? "Search a company above to add it. NSE and BSE both work." : "A desk admin adds the team's core names here."));
    list.appendChild(e); return;
  }
  const groups = new Map();
  for (const r of rows) { const g = r.item.group_name || CORE; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(r); }
  for (const g of [...groups.keys()].sort(groupOrder)) {
    const key = S.scope + "|" + g, open = !S.collapsed.has(key);
    list.appendChild(groupHead(g, groups.get(g).length, key, open));
    if (open) { const ul = el("ul", "rows"); for (const r of sortRows(groups.get(g))) ul.appendChild(rowEl(r)); list.appendChild(ul); }
  }
  if (keepFocus) { const back = [...list.querySelectorAll(".row-main")].find(b => b.title === keepFocus); if (back && document.activeElement !== back) back.focus({ preventScroll: true }); }   // a redraw (a poll, a mode change) keeps the arrow keys where they were
}

/* ---------- top bar ---------- */
function renderBar() {
  $("#who").textContent = S.name || "";
  const pill = $("#fresh"), lab = $(".l", pill);
  const newest = [...S.stocks.values()].reduce((m, s) => !isBench(s) && s.quote_asof && s.quote_asof > m ? s.quote_asof : m, "");
  const liveNow = [...S.stocks.values()].some(s => !isBench(s) && isLive(s));
  let cls = "", text;
  if (S.offline) { cls = "bad"; text = "Offline. Showing the last data"; }
  else if (LQ.ok && Date.now() - LQ.at < 90e3) { const sec = Math.max(0, Math.floor((Date.now() - LQ.at) / 1e3)); cls = "good"; text = "Live" + (LQ.mcx ? " \u00b7 MCX" : "") + " \u00b7 " + (sec < 60 ? sec + "s ago" : Math.floor(sec / 60) + "m ago"); }
  else if (!tickersOf().length) text = "Add stocks to see prices";
  else if (!newest) text = "Prices arrive after the next sync";
  else {
    const mins = (Date.now() - new Date(newest).getTime()) / 6e4;
    if (marketHours()) { cls = mins <= 45 ? "good" : "warn"; text = (liveNow && mins <= 15 ? "Live prices \u00b7 " : mins <= 45 ? "Prices ~15 min delayed \u00b7 " : "Prices are stale \u00b7 ") + "updated " + ago(newest); }
    else text = "End of day prices · " + dayOf(newest);
  }
  pill.className = "pill " + cls; lab.textContent = text;
  const fm = $("#fresh-m"); fm.className = "fresh-m " + cls; $("span", fm).textContent = text;
}

/* ---------- Important | All, and the overview's size limit ---------- */
/* One switch for the whole page, remembered on this device. Both counts are always shown, so what the switch hides is never a surprise. */
function setImp(on) { if (S.imp === on) return; S.imp = on; savePrefs(); render(); }
function impSwitch(nImp, nAll, label) {
  const g = el("div", "imp-sw"); g.setAttribute("role", "group"); g.setAttribute("aria-label", label + ": show important items or all");
  for (const [on, t, n] of [[true, "Important", nImp], [false, "All", nAll]]) {
    const b = el("button", null, t); b.type = "button"; b.setAttribute("aria-pressed", String(S.imp === on)); b.title = label;
    b.appendChild(el("b", null, nf0.format(n))); b.addEventListener("click", () => setImp(on)); g.appendChild(b);
  }
  return g;
}
const capNote = () => {
  const parts = [];
  if (S.cap.anns) parts.push("the latest " + nf0.format(ANN_OVERVIEW) + " filings");
  if (S.cap.news) parts.push("the latest " + nf0.format(NEWS_OVERVIEW) + " headlines");
  return parts.length ? "Showing " + parts.join(" and ") + " from the last 3 days for these stocks, so some counts here may be lower than the full total. Open a company to see all of its filings and headlines." : "";
};

/* ---------- the workspace ---------- */
function render() { renderBar(); renderStrip(); if (R.list) renderRail(); renderWork(); }
/* ---------- the pinned market strip: NIFTY 50, SENSEX, NIFTY BANK and INDIA VIX, always under the top bar ---------- */
let stripSig = "";
function stripH() { const b = $("#strip"); document.documentElement.style.setProperty("--strip-h", !b || b.hidden ? "0px" : b.offsetHeight + "px"); }
function renderStrip() {
  const box = $("#strip"); if (!box) return;
  const items = STRIP.map(t => S.bench.get(t)).filter(Boolean);
  if (!items.length) { box.hidden = true; stripSig = ""; stripH(); return; }
  const sig = items.map(x => [x.ticker, x.ltp, x.prev_close, x.quote_asof].join(":")).join("|");
  if (sig === stripSig && !box.hidden) return;
  stripSig = sig; box.hidden = false; clear(box);
  for (const x of items) {
    const dc = moveOf(x), nm = BENCH_NAME[x.ticker] || x.name;
    const b = el("button", "ms"); b.type = "button";
    b.setAttribute("aria-label", "Open " + nm + ", " + (num(x.ltp) === null ? "no price yet" : price(x.ltp) + " points, change from previous close " + (dc ? signedPx(x, dc.abs) + " points, " + signed(dc.pct) : "not available")));
    b.append(el("span", "n", nm), el("span", "v", num(x.ltp) === null ? "—" : price(x.ltp)), el("span", "c " + toneFor(x, dc ? dc.pct : null), moveText(x, dc)));
    b.addEventListener("click", () => openStock(x.ticker));
    box.appendChild(b);
  }
  const st = stamp(items[0]); if (st) box.appendChild(el("span", "ms-note", "Index points · change from previous close · " + st));
  stripH();
}
function renderWork() {
  const ae = document.activeElement;
  if (ae && ae.closest && ae.closest("#work") && (ae.tagName === "TEXTAREA" || ae.tagName === "INPUT")) return;
  const w = clear($("#work"));
  const tabs = el("div", "wtabs"), nav = el("div", "seg-nav"); nav.setAttribute("role", "tablist"); nav.setAttribute("aria-label", "Workspace");
  const bo = el("button", null, "Desk Overview"), bs = el("button", null, "Selected Stock");
  for (const [b, v] of [[bo, "overview"], [bs, "stock"]]) { b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(S.view === v)); b.addEventListener("click", () => go(v)); nav.appendChild(b); }
  bs.disabled = !S.sel;
  tabs.appendChild(nav); w.appendChild(tabs);
  if (S.view === "stock" && S.sel && (S.stocks.has(S.sel) || S.detail)) renderStock(w); else renderOverview(w);
  for (const b of document.querySelectorAll("#msw button")) b.setAttribute("aria-selected", String(b.dataset.m === (document.body.dataset.m === "stock" ? "digest" : document.body.dataset.m)));
}
function renderOverview(w) {
  const rows = rowsOf(S.scope), total = myItems(S.scope).length, virt = isVirtual(S.scope), groups = new Set(rows.map(r => r.item.group_name)).size;
  const hero = el("div", "hero"), filterNote = S.asset !== "all" ? " · " + nf0.format(rows.length) + " of " + nf0.format(total) + " shown" : "";
  hero.append(el("h1", null, "Desk Overview"), el("p", null, (virt ? VSCOPE[S.scope].name + ": " + rows.length + " " + VSCOPE[S.scope].noun + (S.scope === "cmd" ? ", each priced in its own unit" : "")
    : S.scope === "desk" ? "Desk Core: " + rows.length + " stocks shared by the whole team" : "My Watchlist: " + rows.length + (rows.length === 1 ? " stock" : " stocks") + " in " + groups + (groups === 1 ? " group" : " groups")) + filterNote));
  w.appendChild(hero);
  if (!rows.length) {
    const e = el("div", "empty-work"); e.style.marginTop = "20px";
    if (total) e.append(el("b", null, "Nothing in this filter"), el("span", null, "Choose All in the Watchlist panel to see every stock on this list."));
    else if (virt) e.append(el("b", null, VSCOPE[S.scope].name + " is empty"), el("span", null, "The benchmark rows have not been stored yet. They appear after the next sync run."));
    else e.append(el("b", null, S.scope === "desk" ? "Desk Core is empty" : "Nothing here yet"), el("span", null, canEdit() ? "Use the search box in the Watchlist panel to add your first company. Prices, filings and news appear here." : "A desk admin adds the team's core names here."));
    w.appendChild(e); return;
  }
  { const mv = moversEl(rows); if (mv) w.appendChild(mv); }
  if (virt) { renderBenchGrid(w, rows); return; }
  w.appendChild(subNav());
  if (S.sub === "glance") { renderGlance(w, rows); return; }
  if (S.sub === "bulk") { renderBulk(w); return; }
  if (S.digest === "blocks" && !S.blocksOk) S.digest = "all";
  const counts = { all: rows.length, today: rows.filter(r => r.fresh.total).length, filings: rows.filter(r => r.fresh.a).length, news: rows.filter(r => r.fresh.n).length, blocks: rows.filter(r => blocksOf(r.item.ticker).length).length };
  const dg = el("div", "digest"), left = el("div", "d-l"), what = S.imp ? "an important filing or headline" : "a filing or headline";
  left.append(el("div", "d-t", "Market Digest"), el("div", "d-s", counts.today ? counts.today + " of " + rows.length + " stocks have " + what + " in the last 24 hours" : S.imp ? "No important filings or headlines in the last 24 hours" : "No new filings or headlines in the last 24 hours"),
    impSwitch(rows.reduce((m, r) => m + r.fresh.imp, 0), rows.reduce((m, r) => m + r.fresh.all, 0), "Filings and headlines in the last 24 hours"));
  const chips = el("div", "chips"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Filter the digest");
  for (const [k, t] of [["all", "All"], ["today", "With updates today"], ["filings", "Filings"], ["news", "News"], ...(S.blocksOk ? [["blocks", "Block deals"]] : [])]) {
    const c = el("button", "chip", t); c.type = "button"; c.setAttribute("aria-pressed", String(S.digest === k)); c.appendChild(el("b", null, String(counts[k])));
    c.addEventListener("click", () => { S.digest = k; renderWork(); }); chips.appendChild(c);
  }
  dg.append(left, chips); w.appendChild(dg);
  const capText = capNote();
  if (capText) { const cn = el("p", "cap-note", capText); cn.setAttribute("role", "note"); w.appendChild(cn); }
  const shown = rows.filter(r => S.digest === "all" || (S.digest === "today" && r.fresh.total) || (S.digest === "filings" && r.fresh.a) || (S.digest === "news" && r.fresh.n) || (S.digest === "blocks" && blocksOf(r.item.ticker).length));
  if (!shown.length) { const e = el("div", "empty-work"); e.append(el("b", null, "Nothing in this view"), el("span", null, S.digest === "blocks" ? "None of these stocks has a block deal in the last " + BLK_CUE_DAYS + " days. Choose All to see every stock." : "Choose All to see every stock.")); w.appendChild(e); return; }
  const grid = el("div", "cards"), wrap = el("div", "cards-wrap");
  for (const r of sortRows(shown.slice())) grid.appendChild(cardEl(r));
  wrap.appendChild(grid); w.appendChild(wrap);
}
/* ---------- Market Movers: four plain readings of the stocks on the list being shown ---------- */
/* Top Gainer and Top Loser by percent change from the previous close, Near 52W High within FX.K.NEAR_HIGH_PCT percent of the 52-week high,
   and Volume Spike: the biggest end-of-day volume against the 20-session average, at least FX.K.VOL_TIMES times. A tile with nothing to show says so; nothing is ever filled in. */
function moversEl(rows) {
  const fresh = x => x && Date.now() - dayInt(x.day).getTime() <= (FX.K.FRESH_DAYS + 1) * DAY;
  const list = rows.filter(r => r.stock && num(r.stock.ltp) !== null).map(r => {
    const t = r.item.ticker, x = S.sig.get(t), st = r.stock;
    return { t, chg: r.pct, dc: r.dc, ltp: num(st.ltp), hi: num(st.w52_high), lo: num(st.w52_low), vol: fresh(x) ? x.v : null, avg: fresh(x) ? x.avgV : null };
  });
  if (!list.length) return null;
  const m = FX.movers(list), box = el("section", "movers"); box.setAttribute("aria-label", "Market movers");
  const head = el("div", "mv-h"); head.append(el("h2", null, "Market Movers"), el("span", null, "From the " + nf0.format(list.length) + (list.length === 1 ? " instrument" : " instruments") + " shown · stored prices, information only"));
  const grid = el("div", "mv-grid");
  const nameOf = t => showName(t, S.stocks.get(t));
  const tile = (k, hit, value, cls, note) => {
    const b = el("button", "mvt" + (hit ? "" : " none")); b.type = "button";
    b.append(el("span", "k", k), el("b", null, hit ? nameOf(hit.t) : "None right now"), el("span", "v " + (hit ? cls : ""), hit ? value : "—"));
    if (hit && note) b.appendChild(el("span", "mut", note));
    if (hit) { b.addEventListener("click", () => openStock(hit.t)); b.setAttribute("aria-label", k + ": " + nameOf(hit.t) + ", " + value); } else b.disabled = true;
    return b;
  };
  grid.append(
    tile("Top Gainer", m.gainer, m.gainer ? moveText(S.stocks.get(m.gainer.t), m.gainer.dc) : "", "pos", "From previous close"),
    tile("Top Loser", m.loser, m.loser ? moveText(S.stocks.get(m.loser.t), m.loser.dc) : "", "neg", "From previous close"),
    tile("Near 52W High", m.near, m.near ? (m.near.pct === 0 ? "At the high" : pctOf(m.near.pct) + " below") : "", "", m.near ? "52-week high " + pxText(S.stocks.get(m.near.t), list.find(x => x.t === m.near.t).hi) : ""),
    tile("Volume Spike", m.spike, m.spike ? nf1.format(m.spike.times) + "× average" : "", "", m.spike ? shares(m.spike.vol) + " shares at the last close" : ""));
  box.append(head, grid);
  return box;
}
/* the two ready-made lists as cards, a group at a time: price and change, the 52-week range and the trend line. The row's headline and brief appear once it is on My Watchlist. */
function renderBenchGrid(w, rows) {
  const by = new Map();
  for (const r of rows) { const g = r.item.group_name; if (!by.has(g)) by.set(g, []); by.get(g).push(r); }
  const order = S.scope === "idx" ? ["Broad market", "Sectors"] : ["Energy", "Metals", "Agri"];
  for (const g of [...by.keys()].sort((a, b) => order.indexOf(a) - order.indexOf(b))) {
    const sec = el("section", "bg"); sec.appendChild(el("h2", "bg-h", g + " "));
    sec.lastChild.appendChild(el("span", "cnt", String(by.get(g).length)));
    const grid = el("div", "cards"), wrap = el("div", "cards-wrap");
    for (const r of sortRows(by.get(g).slice())) grid.appendChild(cardEl(r));
    wrap.appendChild(grid); sec.appendChild(wrap); w.appendChild(sec);
  }
  w.appendChild(el("p", "cap-note", "Index points are the exchange's own figures; commodity prices are in the unit shown on each card and are not converted to rupees. About 15 minutes delayed while markets are open. Stored data · information only."));
}
function cardEl(r) {
  const s = r.stock, t = r.item.ticker, b = el("button", "card"), bench = isBench(s) || /^(IDX|CMD)-/.test(t), nm = showName(t, s); b.type = "button";
  b.setAttribute("aria-label", "Open " + nm);
  const h = el("div", "c-h"), l = el("div");
  l.append(el("div", "c-n", s && s.name ? s.name : nm), el("div", "c-s", (bench ? [s ? exch(s) : "", s ? unitOf(s) : ""] : [t, s ? exch(s) : "", s ? s.sector : ""]).filter(Boolean).join(" · ")));
  h.appendChild(l);
  const br = S.briefs.get(t);
  /* under Important: the newest important item, else the brief's lead; a routine filing is never put on the card in its place */
  const line = S.imp ? newestImportant(t) || briefHead(t, false) : briefHead(t);
  /* the pill top right names the topic of the line at the bottom, so the two can never disagree; a brief's lead keeps the brief's own tag */
  const pill = !line ? "" : line.topic ? topicName(line.topic) : br && br.catalyst_tag && br.catalyst_tag !== "No Update" ? br.catalyst_tag : "";
  if (pill) h.appendChild(el("span", "tag", pill));
  const p = el("div", "c-p"), pl = el("div");
  if (s && num(s.ltp) !== null) {
    const px = el("div", "px", pxText(s)); if (bench) px.appendChild(el("span", "u", unitOf(s)));
    pl.append(px, el("div", "mv2 " + toneFor(s, r.chg), moveText(s, r.dc)));
  } else if (S.pulse.has(t)) pl.append(el("div", "px none pulse", "Loading price"), el("div", "fx", "Asking for the latest quote"));
  else pl.append(el("div", "px none", "No price yet"), el("div", "fx", "Prices arrive after the next sync"));
  p.append(pl, spark(s ? s.sparkline_json : [], s && s.ticker === "IDX-INDIAVIX"));
  const lo = s ? num(s.w52_low) : null, hi = s ? num(s.w52_high) : null;
  const fx = el("div", "fx", !s ? "" : bench ? (lo !== null && hi !== null ? "52 weeks" + (mcxQuoted(s) ? " (" + histUnit(s) + ")" : "") + " " + price(lo) + " – " + price(hi) : "52-week range not stored yet") : "M-Cap " + crore(s.market_cap_cr) + " · P/E " + plain(s.pe) + " · ROCE " + pctOf(s.roce_pct));
  const watched = S.items.some(i => i.ticker === t && (i.list_scope === "desk" || i.user_id === S.uid));
  b.append(h, p, fx, el("div", "ai" + (line ? "" : " none"), line ? line.text : bench && !watched ? "Headlines and the daily brief appear once it is on My Watchlist." : bench ? (newsOf(t).length ? (S.imp ? "Nothing important in the last 3 days." : "Headlines only in the last 3 days.") : "No headlines in the last 3 days.")
    : annsOf(t).length + newsOf(t).length ? (S.imp ? "Nothing important in the last 3 days." : "Headlines only, no filings in the last 3 days.") : "No filings or headlines in the last 3 days."));
  if (line && line.tag) b.appendChild(el("div", "ai-src", line.tag));
  const bl = bench ? [] : blocksOf(t), fx2 = bench ? [] : cardFacts(t, line);
  let said = "Open " + (s && s.name ? s.name : t);
  if (fx2.length) { const box = el("div", "c-facts"); for (const f of fx2) { box.appendChild(el("div", "c-fact", f.short)); said += ". " + f.short; } b.appendChild(box); }
  if (bl.length) { b.appendChild(el("div", "c-blk", cueText(bl))); said += ". " + cueText(bl); }
  if (said !== "Open " + (s && s.name ? s.name : t)) b.setAttribute("aria-label", said);
  b.addEventListener("click", () => openStock(t));
  return b;
}

/* ---------- Desk Overview sections ---------- */
const SUBS = [["digest", "Digest"], ["glance", "Results at a Glance"], ["bulk", "Bulk Deals"]];
function subNav() {
  const nav = el("div", "subtabs"); nav.setAttribute("role", "tablist"); nav.setAttribute("aria-label", "Desk Overview sections");
  for (const [k, t] of SUBS) {
    const b = el("button", null, t); b.type = "button"; b.dataset.sub = k; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(S.sub === k));
    b.addEventListener("click", () => { if (S.sub === k) return; S.sub = k; renderWork(); });
    nav.appendChild(b);
  }
  return nav;
}

/* ---------- Results at a Glance ----------
   The latest quarter of every stock in the list, worked out from the stored Screener tables (rules in watchlist_facts.js). The tables and the
   last 7 days of filings are fetched once, when this section is first opened, and again at most every 15 minutes while it stays open. */
const GL_REFRESH = 15 * 60e3, GL_COLS = "ticker,quarterly,fetched_at";
const glTickers = () => [...new Set(rowsOf(S.scope).filter(r => !isBench(r.stock) && !/^(IDX|CMD)-/.test(r.item.ticker)).map(r => r.item.ticker))].sort();
async function loadGlance(force) {
  const g = S.gl, t = glTickers();
  if (!t.length) return;
  const key = S.scope + ":" + t.join(",");
  if (g.busy && g.key === key) return;
  if (!force && g.key === key && g.state === "ok" && Date.now() - g.at < GL_REFRESH) return;
  if (g.key !== key || g.state !== "ok") { g.state = "loading"; g.fin = new Map(); g.anns = []; g.capped = false; }
  g.key = key; g.busy = true;
  const f = inList(t), since = new Date(Date.now() - FX.K.RESULT_DAYS * DAY).toISOString();
  try {
    const [fi, an] = await Promise.all([
      call("GET", "/rest/v1/stock_financials" + qs({ select: GL_COLS, ticker: f, limit: 1000 })),
      call("GET", "/rest/v1/announcements" + qs({ select: ANN_LIST_COLS, ticker: f, published_at: "gte." + since, order: "published_at.desc", limit: ANN_OVERVIEW })).catch(() => null)   // only for the cue: the figures do not wait on it
    ]);
    if (g.key !== key) return;   // another list was chosen while this one was loading: its own load decides what is shown
    g.fin = new Map((Array.isArray(fi) ? fi : []).filter(x => x && typeof x.ticker === "string").map(x => [x.ticker, x]));
    g.anns = Array.isArray(an) ? an : []; g.capped = g.anns.length >= ANN_OVERVIEW; g.at = Date.now(); g.state = "ok";
  } catch (e) { if (g.key === key && g.state !== "ok") g.state = "fail"; }
  finally { if (g.key === key) g.busy = false; }
  if (g.key === key && S.view === "overview" && S.sub === "glance") renderWork();
}
function glanceData() {
  const have = new Set(), byT = new Map();
  for (const a of S.gl.anns.concat(S.anns)) {   // the 7-day list, and anything newer the polling has brought in since
    if (!a || typeof a.ticker !== "string" || (a.id !== undefined && have.has(a.id))) continue;
    have.add(a.id); if (!byT.has(a.ticker)) byT.set(a.ticker, []); byT.get(a.ticker).push(a);
  }
  const items = [], seen = new Set();
  for (const r of rowsOf(S.scope)) {
    const t = r.item.ticker;
    if (seen.has(t)) continue;
    seen.add(t);
    items.push({ ticker: t, name: r.stock && r.stock.name ? r.stock.name : t, fin: finInput(S.gl.fin.get(t)), filings: filingsOf(byT.get(t)) });
  }
  return FX.glanceRows(items, Date.now());
}
const GL_SORTS = [["new", "Newest quarter, then net profit YoY"], ["name", "Company"], ["sales", "Sales / Revenue"], ["salesyoy", "Sales / Revenue YoY"], ["salesqoq", "Sales / Revenue QoQ"],
  ["np", "Net profit"], ["npyoy", "Net profit YoY"], ["npqoq", "Net profit QoQ"], ["margin", "OPM / Financing margin"], ["marginyoy", "Margin change YoY"], ["marginqoq", "Margin change QoQ"]];
function glSort(key, dir, focus) {
  const g = S.gl;
  if (dir) { g.sort = key; g.dir = dir; }
  else if (g.sort === key && key !== "new") g.dir = g.dir === "desc" ? "asc" : "desc";
  else { g.sort = key; g.dir = key === "name" ? "asc" : "desc"; }
  renderWork();
  const back = document.querySelector(focus || '#work [data-gl="' + key + '"]') || $("#gl-sort");
  if (back) back.focus();
}
function glCell(c) {
  const td = el("td", "gl-n"), m = el("span", "gl-m" + (c.nm ? " mut" : c.tone ? " " + c.tone : ""), c.main);
  if (c.nm) m.title = "Not meaningful: the earlier figure is zero, negative or missing, or the figure turned negative";
  td.appendChild(m);
  if (c.sub) for (const part of c.sub.split(" · ")) td.appendChild(el("span", "gl-s", part));   // the earlier figure on one line, its quarter on the next
  return td;
}
function glRow(r) {
  const tr = el("tr", "gl-row"), x = FX.glanceText(r), s = S.stocks.get(r.ticker);
  const co = el("th", "gl-c"); co.scope = "row";
  const b = el("button", "gl-co", r.name); b.type = "button"; b.setAttribute("aria-label", "Open " + r.name); b.addEventListener("click", () => openStock(r.ticker));
  co.append(b, el("span", "gl-s", [r.ticker, s ? exch(s) : ""].filter(Boolean).join(" · ")));
  tr.appendChild(co);
  if (x.status === "unsupported" || x.status === "none") {
    const td = el("td", "gl-note", x.quarter); td.colSpan = 10; tr.appendChild(td); return tr;
  }
  const q = el("td", "gl-q"); q.appendChild(el("span", x.status === "awaiting" ? "gl-m mut" : "gl-m", x.quarter));
  if (r.newly) {
    const badge = el("span", "fact-new gl-new", "Newly reported"); badge.title = "Results filing dated " + dayOf(r.newly.iso);
    q.appendChild(badge); q.appendChild(el("span", "gl-s", "Filed " + dayOf(r.newly.iso)));
  } else if (x.sub) q.appendChild(el("span", "gl-s", x.sub));
  tr.appendChild(q);
  if (x.status === "awaiting") { const td = el("td", "gl-note", "Not in the stored results yet"); td.colSpan = 9; tr.appendChild(td); return tr; }
  for (const [blk, key] of [[x.top, "sales"], [x.np, "np"], [x.margin, "margin"]]) {
    const v = el("td", "gl-n"); v.appendChild(el("span", "gl-m" + (blk.neg ? " neg" : ""), blk.value)); v.appendChild(el("span", "gl-s", blk.label));
    tr.append(v, glCell(blk.yoy), glCell(blk.qoq));
  }
  return tr;
}
function glTable(d) {
  const g = S.gl, wrap = el("div", "gl-wrap"); wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", "Results at a Glance, scroll sideways for every column");
  const t = el("table", "gl-tab"), head = el("thead"), top = el("tr"), cols = el("tr");
  const gh = (text, span) => { const th = el("th", "gl-g", text); th.colSpan = span; th.scope = "colgroup"; return th; };
  const first = el("th", "gl-c"); first.rowSpan = 2; first.scope = "col";
  const sortBtn = (key, label) => {
    const b = el("button", "gl-h", label); b.type = "button"; b.dataset.gl = key;
    const on = g.sort === key; b.addEventListener("click", () => glSort(key));
    return [b, on];
  };
  { const [b, on] = sortBtn("name", "Company"); first.appendChild(b); first.setAttribute("aria-sort", on ? (g.dir === "asc" ? "ascending" : "descending") : "none"); }
  const q = el("th", "gl-q"); q.rowSpan = 2; q.scope = "col";
  { const [b, on] = sortBtn("new", "Latest quarter"); q.appendChild(b); q.setAttribute("aria-sort", on ? "descending" : "none"); }
  top.append(first, q, gh("Sales or Revenue, ₹ Cr", 3), gh("Net profit, ₹ Cr", 3), gh("OPM % or Financing Margin %", 3));
  for (const [key, label] of [["sales", "Latest"], ["salesyoy", "YoY"], ["salesqoq", "QoQ"], ["np", "Latest"], ["npyoy", "YoY"], ["npqoq", "QoQ"], ["margin", "Latest"], ["marginyoy", "YoY, pp"], ["marginqoq", "QoQ, pp"]]) {
    const th = el("th", "gl-n"); th.scope = "col"; const [b, on] = sortBtn(key, label); th.appendChild(b);
    th.setAttribute("aria-sort", on ? (g.dir === "asc" ? "ascending" : "descending") : "none"); cols.appendChild(th);
  }
  head.append(top, cols); t.appendChild(head);
  const tb = el("tbody");
  for (const r of FX.sortGlance(d.rows, g.sort, g.dir)) tb.appendChild(glRow(r));
  t.appendChild(tb); wrap.appendChild(t);
  return wrap;
}
function renderGlance(w, rows) {
  if (!glTickers().length) { const e = el("div", "empty-work"); e.append(el("b", null, "No listed companies in this view"), el("span", null, "Results at a Glance covers companies. Choose All or Equities in the Watchlist panel.")); w.appendChild(e); return; }
  const g = S.gl, key = S.scope + ":" + glTickers().join(",");
  if (g.key !== key || g.state === "idle") loadGlance();
  const d = g.key === key && g.state === "ok" ? glanceData() : null;
  const bar = el("div", "gl-bar"), left = el("div", "gl-l");
  left.appendChild(el("div", "d-t", "Results at a Glance"));
  let said = g.key === key && g.state === "fail" ? "Results could not be loaded" : "Loading stored results…";
  if (d) {
    const newly = d.rows.filter(r => r.newly).length, awaiting = d.rows.filter(r => r.status === "awaiting").length;
    said = d.ref === null ? "No stored quarterly results for these stocks yet"
      : d.reported + " of " + d.rows.length + (d.rows.length === 1 ? " stock has" : " stocks have") + " reported " + d.refLabel
        + (awaiting ? " · " + awaiting + " awaiting" : "") + (newly ? " · " + newly + " newly reported (results filed in the last " + FX.K.RESULT_DAYS + " days)" : "");
  }
  left.appendChild(el("div", "d-s", said));
  const ctl = el("div", "gl-ctl"), lab = el("label", null, "Sort by"); lab.htmlFor = "gl-sort";
  const sel = el("select"); sel.id = "gl-sort";
  for (const [k, t] of GL_SORTS) { const o = el("option", null, t); o.value = k; o.selected = g.sort === k; sel.appendChild(o); }
  sel.addEventListener("change", () => glSort(sel.value, sel.value === "name" ? "asc" : "desc", "#gl-sort"));
  const dir = el("button", "btn sm", g.sort === "new" ? "Default order" : g.sort === "name" ? (g.dir === "asc" ? "A to Z" : "Z to A") : g.dir === "desc" ? "High to low" : "Low to high");
  dir.type = "button"; dir.id = "gl-dir"; dir.disabled = g.sort === "new"; dir.title = g.sort === "new" ? "The default order has no direction" : "Reverse the order";
  dir.addEventListener("click", () => { g.dir = g.dir === "desc" ? "asc" : "desc"; renderWork(); const x = $("#gl-dir"); if (x) x.focus(); });
  const ex = el("button", "btn sm", "Export CSV"); ex.type = "button"; ex.id = "gl-export"; ex.disabled = !d || !d.rows.length; ex.addEventListener("click", exportGlanceCsv);
  ctl.append(lab, sel, dir, ex);
  bar.append(left, ctl); w.appendChild(bar);
  if (!d) {
    if (g.key === key && g.state === "fail") {
      const e = el("div", "empty-work"); e.append(el("b", null, "Results could not be loaded"), el("span", null, "The stored results did not arrive. Nothing was changed."));
      const rt = el("button", "btn sm", "Try again"); rt.type = "button"; rt.addEventListener("click", () => { g.state = "idle"; g.key = ""; renderWork(); }); e.appendChild(rt); w.appendChild(e);
    }
    return;
  }
  if (g.capped) { const cn = el("p", "cap-note", "The Newly reported cue uses the latest " + nf0.format(ANN_OVERVIEW) + " filings of the last " + FX.K.RESULT_DAYS + " days, so a few results filings may not be marked."); cn.setAttribute("role", "note"); w.appendChild(cn); }
  w.appendChild(glTable(d));
  const note = el("p", "gl-foot", "Figures are ₹ crore, as Screener shows them" + (d.refLabel ? ", compared with the same quarter a year earlier (YoY) and the previous quarter (QoQ). pp is percentage points. n.m. means not meaningful: the earlier figure is zero, negative or missing, or the figure turned negative. “Awaiting” marks a stock whose stored results end before " + d.refLabel + ", the latest quarter more than half of these stocks have reported. Stored data · information only." : ". Stored data · information only."));
  w.appendChild(note);
}
function exportGlanceCsv() {
  if (S.gl.state !== "ok") return;
  const d = glanceData();
  if (!d.rows.length) return;
  const head = ["Ticker", "Company", "Status", "Latest quarter", "Reference quarter", "Newly reported (last " + FX.K.RESULT_DAYS + " days)", "Newest results filing date", "Top line", "Sales or Revenue (INR Cr)", "Sales or Revenue YoY %", "Sales or Revenue QoQ %",
    "Net profit (INR Cr)", "Net profit YoY %", "Net profit QoQ %", "Margin measure", "Margin %", "Margin YoY (pp)", "Margin QoQ (pp)", "Notes"];
  const lines = [head.map(csvText).join(",")];
  const word = { reported: "Reported", awaiting: "Awaiting", unsupported: "Results layout not supported yet", none: "No stored results" };
  const ist = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });
  for (const r of FX.sortGlance(d.rows, S.gl.sort, S.gl.dir)) {
    const n = FX.glanceNumbers(r), filed = r.newly && isFinite(Date.parse(r.newly.iso)) ? ist.format(new Date(r.newly.iso)) : "";
    lines.push([csvText(r.ticker), csvText(r.name), csvText(word[r.status] || ""), csvText(r.latest), csvText(d.refLabel), csvText(r.newly ? "Yes" : "No"), csvText(filed), csvText(n.salesLabel || ""),
      csvNum(n.sales), csvNum(n.salesYoy), csvNum(n.salesQoq), csvNum(n.np), csvNum(n.npYoy), csvNum(n.npQoq), csvText(n.marginLabel || ""), csvNum(n.margin), csvNum(n.marginYoy), csvNum(n.marginQoq), csvText(n.notes.join("; "))].join(","));
  }
  saveCsv(lines, "nuvont-results-at-a-glance");
  toast("Exported " + d.rows.length + " stocks.");
}

/* ---------- selected stock ---------- */
/* one width and one pair of side margins for the price line and the volume bars under it, so a bar sits under its own day */
function plotBox() {
  const small = window.innerWidth <= 900;
  /* the chart panel is the full width of the work area: the window minus the watchlist rail (352), the page margins (56) and the panel's padding and border (42) */
  return { small, W: small ? Math.max(300, window.innerWidth - 70) : Math.max(420, Math.min(1500, window.innerWidth - 450)), L: 50, Rr: 10 };
}
function chartEl(vals, o) {
  o = o || {};
  const v = (vals || []).map(num).filter(x => x !== null), wrap = el("div", "chwrap");
  if (v.length < 2) { wrap.appendChild(el("p", "mut", "The chart fills in after a few sessions of prices.")); return wrap; }
  const { small, W, L, Rr } = plotBox(), H = small ? 190 : 270, T = 12, B = 26, n = v.length;
  const lo = Math.min(...v), hi = Math.max(...v), pad = ((hi - lo) || hi * .02 || 1) * .08, a = lo - pad, b = hi + pad;
  const X = i => L + i / (n - 1) * (W - L - Rr), Y = x => T + (1 - (x - a) / (b - a)) * (H - T - B);
  const ago = i => i === n - 1 ? "latest" : (n - 1 - i) + (n - 1 - i === 1 ? " session ago" : " sessions ago");
  const stamp = o.label || ago;
  const svg = sv("svg", { viewBox: "0 0 " + W + " " + H, class: "chart", role: "img", tabindex: "0", "aria-label": (o.aria || "Price over the last " + n + " sessions") + ", from " + price(v[0]) + " to " + price(v[n - 1]) + ". Use the arrow keys to move along the line." });
  for (let k = 0; k < 4; k++) {
    const val = a + (b - a) * k / 3, y = Y(val);
    svg.appendChild(sv("line", { x1: L, x2: W - Rr, y1: y.toFixed(1), y2: y.toFixed(1), class: "grid" }));
    const tx = sv("text", { x: L - 8, y: (y + 4).toFixed(1), "text-anchor": "end" }); tx.textContent = nf0.format(val); svg.appendChild(tx);
  }
  const pts = v.map((x, i) => X(i).toFixed(1) + "," + Y(x).toFixed(1));
  svg.appendChild(sv("polygon", { points: pts.join(" ") + " " + X(n - 1).toFixed(1) + "," + (H - B) + " " + X(0).toFixed(1) + "," + (H - B), class: "area" }));
  svg.appendChild(sv("polyline", { points: pts.join(" "), class: "line" }));
  const ticks = o.ticks ? o.ticks(n) : [[0, (n - 1) + " sessions ago", "start"], [n - 1, "Latest", "end"]];
  for (const [i, text, anchor] of ticks) {
    const t = sv("text", { x: i === 0 ? L : i === n - 1 ? W - Rr : X(i).toFixed(1), y: H - 6, "text-anchor": anchor || "middle" }); t.textContent = text; svg.appendChild(t);
  }
  const cross = sv("line", { x1: 0, x2: 0, y1: T, y2: H - B, class: "cross", visibility: "hidden" }), dot = sv("circle", { r: 4, cx: 0, cy: 0, fill: "#044f48", stroke: "#fff", "stroke-width": 2, visibility: "hidden" });
  svg.append(cross, dot);
  const tip = el("div", "ctip"); tip.hidden = true; wrap.append(svg, tip);
  const at = i => {
    i = Math.max(0, Math.min(n - 1, i));
    cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", X(i)); dot.setAttribute("cy", Y(v[i])); dot.setAttribute("visibility", "visible");
    tip.textContent = (o.fmt ? o.fmt(v[i]) : "₹ " + price(v[i])) + " · " + stamp(i);
    tip.style.left = (X(i) / W * 100) + "%"; tip.style.top = (Y(v[i]) / H * 100) + "%"; tip.hidden = false; svg.dataset.i = i;
  };
  const off = () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; };
  svg.addEventListener("pointermove", e => { const r = svg.getBoundingClientRect(); at(Math.round(((e.clientX - r.left) / r.width * W - L) / (W - L - Rr) * (n - 1))); });
  svg.addEventListener("pointerleave", off); svg.addEventListener("blur", off);
  svg.addEventListener("keydown", e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); at((svg.dataset.i === undefined ? n - 1 : +svg.dataset.i) + (e.key === "ArrowLeft" ? -1 : 1)); } else if (e.key === "Escape") off(); });
  return wrap;
}

/* ---------- all-time data: price history, all-time high and low, results ---------- */
const UTCDAY = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
const dayInt = n => new Date(Date.UTC(Math.floor(n / 10000), Math.floor(n / 100) % 100 - 1, n % 100));
const isoDay = iso => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || "")); return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])) : null; };
const dayText = d => d ? UTCDAY.format(d) : "—";
const RANGES = [["1M", 1], ["6M", 6], ["1Y", 12], ["5Y", 60], ["All", 0]];
function histSeries(h) {
  const c = h && h.closes, d = c && c.d, p = c && c.c;
  if (!Array.isArray(d) || !Array.isArray(p) || d.length !== p.length || d.length < 2) return null;
  const days = [], px = [];
  for (let i = 0; i < d.length; i++) { const x = num(p[i]); if (x !== null && Number.isInteger(d[i])) { days.push(dayInt(d[i])); px.push(x); } }
  return px.length >= 2 ? { days, px } : null;
}
/* the slice of the series for one range: from `months` before the last day, or all of it */
function histSlice(ser, months) {
  const n = ser.px.length;
  if (!months) return { from: 0, ok: true };
  const cut = new Date(ser.days[n - 1]); cut.setUTCMonth(cut.getUTCMonth() - months);
  let from = 0; while (from < n - 1 && ser.days[from] < cut) from++;
  return { from, ok: ser.days[0] <= new Date(cut.getTime() + 10 * DAY) && n - from >= 2 };
}
function histPanel(s, d) {
  const ser = d ? histSeries(d.hist) : null;
  if (!ser) {
    const [p, b] = panel("Price, last 30 sessions", "Daily closes"); b.appendChild(chartEl(s.sparkline_json, { fmt: v => hpx(s, v) })); p.id = "co-chart";
    if (mcxQuoted(s)) b.appendChild(el("p", "mut hist-note", mixedNote(s)));
    const vb = d ? volumeEl(actRows(d.act), { last: 30 }) : null; if (vb) b.appendChild(vb);
    if (d) b.appendChild(el("p", "mut hist-note", "The full price history, with the all-time high and low, appears here once it has been loaded for this stock."));
    return p;
  }
  const h = d.hist, acts = actRows(d.act), [p, b] = panel("Price history", "Closing prices");
  const chips = el("div", "chips rngs"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Chart range");
  const body = el("div");
  const ok = {}; for (const [k, m] of RANGES) ok[k] = k === "All" || histSlice(ser, m).ok;
  let cur = ok[S.range] ? S.range : ok["1Y"] ? "1Y" : "All";
  const draw = () => {
    for (const c of chips.children) c.setAttribute("aria-pressed", String(c.dataset.r === cur));
    clear(body);
    const m = RANGES.find(r => r[0] === cur)[1], { from } = histSlice(ser, m), px = ser.px.slice(from), days = ser.days.slice(from), n = px.length;
    body.appendChild(chartEl(px, {
      fmt: v => hpx(s, v),
      aria: "Closing price, " + dayText(days[0]) + " to " + dayText(days[n - 1]),
      label: i => dayText(days[i]),
      ticks: k => [[0, dayText(days[0]), "start"], [Math.round((k - 1) / 2), dayText(days[Math.round((k - 1) / 2)]), "middle"], [k - 1, dayText(days[k - 1]), "end"]]
    }));
    const vb = volumeEl(acts, { days }); if (vb) body.appendChild(vb);
    const chg = px[0] ? (px[n - 1] / px[0] - 1) * 100 : null, st = el("dl", "stats");
    const cell = (k, v, sub, cls) => { const x = el("div"); x.append(el("dt", null, k), el("dd", cls || "", v)); if (sub) x.appendChild(el("span", "mut", sub)); st.appendChild(x); };
    cell(cur === "All" ? "Since " + dayText(days[0]) : "Over " + cur, chg === null ? "—" : signed(chg), "", tone(chg));
    const bm = isBench(s);   // a benchmark's stored history is about a year, so these are its highest and lowest stored closes, not all-time figures
    cell(bm ? "Highest stored close" : "All-time high", hpx(s, h.ath), dayText(isoDay(h.ath_on)));
    cell(bm ? "Lowest stored close" : "All-time low", hpx(s, h.atl), dayText(isoDay(h.atl_on)));
    body.appendChild(st);
  };
  for (const [k] of RANGES) {
    const c = el("button", "chip", k); c.type = "button"; c.dataset.r = k; c.disabled = !ok[k];
    if (!ok[k]) c.title = "This stock has not traded for that long";
    c.addEventListener("click", () => { cur = S.range = k; draw(); }); chips.appendChild(c);
  }
  b.append(chips, body); draw(); p.id = "co-chart";
  if (mcxQuoted(s)) b.appendChild(el("p", "mut hist-note", mixedNote(s)));
  const first = isoDay(h.first_on);
  if (first && Date.UTC(first.getUTCFullYear() + 1, first.getUTCMonth() + 1, 1) < ser.days[ser.px.length - 1].getTime())
    b.appendChild(el("p", "mut hist-note", "Closing prices from " + dayText(first) + ": daily for the last year or so, weekly before that. The all-time high and low are on closing prices."));
  return p;
}

/* ---------- block deals: NSE's daily file of large negotiated trades ---------- */
/* One row per client line as NSE reports it: date, client, BUY or SELL, shares, the trade price in rupees and the value in ₹ crore
   (the worker works that out as shares x price; a price NSE leaves blank leaves the value blank too, never zero). A trade can be
   listed once for its buyer and once for its seller, so the two sides are totalled separately and never added together.
   The table may not exist yet, or may be empty: both are shown in words, and nothing else on the page depends on it. */
const BLK_COLS = "id,deal_on,client,side,quantity,price,value_cr", BLK_FETCH = 300, BLK_WINDOW = 30, BLK_CUE_DAYS = RULES.blockDays || 7, BLK_REFRESH = 15 * 60e3;
const istDay = back => new Date(Date.now() + 19800000 - back * DAY).toISOString().slice(0, 10);
function blockRows(rows) {
  const out = [];
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || typeof r !== "object") continue;
    const side = r.side === "BUY" || r.side === "SELL" ? r.side : "", qty = wholeNum(r.quantity), day = typeof r.deal_on === "string" ? isoDay(r.deal_on) : null;
    if (!side || !qty || !day || dayKey(day) < 19900101) continue;
    const px = nn(r.price), val = nn(r.value_cr);
    out.push({ id: Number.isInteger(r.id) ? r.id : 0, ticker: typeof r.ticker === "string" ? r.ticker : "", day: r.deal_on.slice(0, 10), date: day, side, qty,
      client: typeof r.client === "string" ? r.client.replace(/\s+/g, " ").trim().slice(0, 160) : "", name: typeof r.name === "string" ? r.name.replace(/\s+/g, " ").trim().slice(0, 160) : "", px: px !== null && px > 0 ? px : null, val: val !== null && val >= 0 ? val : null });
  }
  return out;
}
const fetchBlockCue = f => call("GET", "/rest/v1/block_deals" + qs({ select: "ticker,deal_on,side,quantity,value_cr", ticker: f, deal_on: "gte." + istDay(BLK_CUE_DAYS), order: "deal_on.desc", limit: 500 })).catch(() => null);
const blockSig = () => S.blocksOk + "|" + [...S.blocks].map(([t, a]) => t + ":" + a.length + ":" + (a[0] ? a[0].day : "")).join(",");
/* the recent-deals cue for the overview; returns whether anything the page shows has changed */
function setBlockCue(rows) {
  const before = blockSig();
  S.blocksAt = Date.now(); S.blocksOk = Array.isArray(rows); S.blocks = new Map();
  if (S.blocksOk) for (const r of blockRows(rows)) { if (!r.ticker) continue; if (!S.blocks.has(r.ticker)) S.blocks.set(r.ticker, []); S.blocks.get(r.ticker).push(r); }
  return blockSig() !== before;
}
const blocksOf = t => S.blocks.get(t) || [];
const shortDay = d => d.getUTCDate() + " " + MON[d.getUTCMonth()];
const cueText = a => "Block deals in the last " + BLK_CUE_DAYS + " days · latest " + shortDay(a[0].date);
function blockSums(rows) {
  const out = { BUY: { n: 0, q: 0, v: 0, blank: 0 }, SELL: { n: 0, q: 0, v: 0, blank: 0 } };
  for (const r of rows) { const o = out[r.side]; o.n++; o.q += r.qty; if (r.val === null) o.blank++; else o.v += r.val; }
  for (const k of ["BUY", "SELL"]) out[k].v = Math.round(out[k].v * 1e4) / 1e4;
  return out;
}
function blocksPanel(d) {
  const [p, b] = panel("Block deals", "NSE · information only");
  if (!d) { b.appendChild(el("p", "mut", "Loading…")); return p; }
  if (!Array.isArray(d.blocks)) { b.appendChild(el("p", "mut", "Block deals are not available right now. They appear once the database has been set up for them.")); return p; }
  if (!d.blocks.length) { b.appendChild(el("p", "mut", "No block deals stored for this stock yet. NSE reports them after the close, and the last 180 days are kept.")); return p; }
  const cut = istDay(BLK_WINDOW), rows = S.blkAll ? d.blocks : d.blocks.filter(r => r.day >= cut);
  const chips = el("div", "chips rngs"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Block deals period");
  for (const [all, t] of [[false, "Last " + BLK_WINDOW + " days"], [true, "All stored"]]) {
    const c = el("button", "chip", t); c.type = "button"; c.setAttribute("aria-pressed", String(S.blkAll === all));
    c.addEventListener("click", () => { S.blkAll = all; renderWork(); }); chips.appendChild(c);
  }
  b.appendChild(chips);
  if (!rows.length) { b.appendChild(el("p", "mut", "No block deals in the last " + BLK_WINDOW + " days. Choose All stored to see older ones.")); return p; }
  const sums = blockSums(rows), sum = el("div", "blk-sum");
  for (const [k, t] of [["BUY", "Buy side"], ["SELL", "Sell side"]]) {
    const o = sums[k], box = el("div"), line = o.n ? o.n + (o.n === 1 ? " deal" : " deals") + " · " + shares(o.q) + " shares" : "No deals";
    box.append(el("div", "k", t), el("div", "v", o.n && o.blank < o.n ? worth(o.v) : "—"), el("div", "mut", line + (o.blank && o.n ? " · " + o.blank + " without a price" : "")));
    sum.appendChild(box);
  }
  b.appendChild(sum);
  b.appendChild(el("p", "mut hist-note", "Each deal is listed in the Catalysts feed at the bottom of this page. Buy and sell are totalled separately because a trade may be listed for both its buyer and its seller. Value is shares × price in ₹ crore. NSE can revise a day's deals after publishing them." +
    (d.blocksCapped ? " Showing the latest " + BLK_FETCH + " entries for this stock." : "")));
  return p;
}

/* ---------- Bulk Deals: NSE's daily file of one client's trades in one stock above half of one per cent of its shares ---------- */
/* A market-wide view on the Desk Overview: every stock with a bulk deal in the last 7 or 30 days, not only the stocks on a list. NSE's daily file holds the newest
   session only, so the database keeps what each evening's file listed (180 days) and the morning sync adds the earlier sessions from NSE's dated report (35 days back); a week or a month is therefore whatever has been stored so far, and the page
   says how many sessions that is. Buy and sell are totalled separately and never netted or added, a price NSE leaves blank leaves the value blank (never zero),
   and the value is shares x the weighted average price in ₹ crore. The table may not exist yet, or may be empty: both are said in words, and nothing else depends on it.
   The deals are shown as cards, not a table: one card per stock (each side's value, deals, shares, average price and range, the clients, a small chart by session, and the
   deals themselves when opened), one per client, or one per deal. Four plain facts sit above them. A second small read adds board, series and listing date from the stocks table;
   if it fails the cards show less and nothing else changes. */
const BK_COLS = "id,ticker,name,deal_on,client,side,quantity,price,value_cr", BK_PAGE = 1000, BK_PAGES = 5, BK_DAYS = 30, BK_REFRESH = 15 * 60e3, BK_SHOW = 24, BK_LINES = 40;
/* what the stocks table says about each stock that appears (board, series and listing date for every NSE stock; sector, industry and market cap only where stored) */
const BK_INFO = "ticker,exchange,segment,board,series,listed_on,sector,industry,market_cap_cr", BK_INFO_CHUNK = 100;
const BK_WINDOWS = [[7, "Week", "last 7 days"], [30, "Month", "last 30 days"]];
const BK_VIEWS = [["stock", "By stock"], ["client", "By client"], ["deals", "All deals"]];
const BK_SORTS = {
  grouped: [["latest", "Latest session"], ["deals", "Number of deals"], ["buy", "Buy side value"], ["sell", "Sell side value"], ["name", "Name"]],
  deals: [["latest", "Date"], ["value", "Value"], ["qty", "Shares"]]
};
const bkAmt = v => (v > 0 ? worth(v) : "no value");
const bkText = v => typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, 80) : "";
const bkKey = c => (c || "").toUpperCase();
const bkInfo = s => ({ label: exch({ ticker: s.ticker, exchange: s.exchange, segment: s.segment, board: s.board }), series: bkText(s.series).slice(0, 6), listed: typeof s.listed_on === "string" ? isoDay(s.listed_on) : null,
  sector: bkText(s.sector), industry: bkText(s.industry), mcap: nn(s.market_cap_cr) });
/* the extra detail is a courtesy: if it cannot be read the cards simply show less, and the deals themselves are never held up by it */
async function loadBulkInfo(rows) {
  const b = S.bk, want = [...new Set(rows.map(r => r.ticker))].filter(t => !b.info.has(t));
  for (let i = 0; i < want.length; i += BK_INFO_CHUNK) {
    const chunk = want.slice(i, i + BK_INFO_CHUNK);
    try {
      const got = await call("GET", "/rest/v1/stocks" + qs({ select: BK_INFO, ticker: "in.(" + chunk.map(t => '"' + t.replace(/["\\]/g, "") + '"').join(",") + ")", limit: BK_INFO_CHUNK }));
      if (!Array.isArray(got)) return;
      const seen = new Set();
      for (const s of got) if (s && typeof s.ticker === "string") { b.info.set(s.ticker, bkInfo(s)); seen.add(s.ticker); }
      for (const t of chunk) if (!seen.has(t)) b.info.set(t, null);
    } catch (e) { return; }
  }
}
async function loadBulk(force) {
  const b = S.bk;
  if (b.busy || (!force && b.state === "ok" && Date.now() - b.at < BK_REFRESH)) return;
  if (b.state !== "ok") b.state = "loading";
  b.busy = true;
  try {
    let all = [], capped = false;
    for (let p = 0; p < BK_PAGES; p++) {
      const page = await call("GET", "/rest/v1/bulk_deals" + qs({ select: BK_COLS, deal_on: "gte." + istDay(BK_DAYS), order: "deal_on.desc,id.desc", limit: BK_PAGE, offset: p * BK_PAGE }));
      if (!Array.isArray(page)) throw new ApiError(500, "shape");
      all = all.concat(page);
      if (page.length < BK_PAGE) break;
      capped = p === BK_PAGES - 1;
    }
    const rows = blockRows(all).filter(r => r.ticker);
    await loadBulkInfo(rows);
    b.rows = rows; b.capped = capped; b.at = Date.now(); b.state = "ok";
  } catch (e) { if (b.state !== "ok") b.state = e && e.status === 404 ? "off" : "fail"; }
  finally { b.busy = false; }
  if (S.view === "overview" && S.sub === "bulk") renderWork();
}
const bkWatched = () => new Set(S.items.map(i => i.ticker));
/* the lines inside the chosen window, side, search and list filter, newest first */
function bkLines() {
  const b = S.bk, from = istDay(b.win), mine = b.mine ? bkWatched() : null, q = b.q.trim().toLowerCase();
  return b.rows.filter(r => r.day >= from && (b.side === "all" || r.side === b.side) && (!mine || mine.has(r.ticker))
    && (!q || (r.ticker + " " + r.name + " " + r.client).toLowerCase().includes(q)));
}
/* what one set of lines adds up to, the buy side and the sell side each on their own: deals, shares, value (a line with no price adds none),
   the weighted average and the range of the prices given, the distinct clients and stocks, and the client with the largest value */
function bkSums(lines) {
  const side = () => ({ n: 0, q: 0, v: 0, blank: 0, pq: 0, cost: 0, lo: Infinity, hi: 0, clients: new Map(), stocks: new Set() });
  const out = { BUY: side(), SELL: side() };
  for (const r of lines) {
    const o = out[r.side], k = bkKey(r.client);
    o.n++; o.q += r.qty; o.stocks.add(r.ticker);
    let c = o.clients.get(k); if (!c) { c = { name: r.client || "Client not named", v: 0, q: 0 }; o.clients.set(k, c); }
    c.q += r.qty;
    if (r.val === null) o.blank++; else { o.v += r.val; c.v += r.val; }
    if (r.px !== null) { o.pq += r.qty; o.cost += r.px * r.qty; o.lo = Math.min(o.lo, r.px); o.hi = Math.max(o.hi, r.px); }
  }
  for (const k of ["BUY", "SELL"]) {
    const o = out[k];
    o.v = Math.round(o.v * 1e4) / 1e4; o.avg = o.pq ? o.cost / o.pq : null;
    o.top = [...o.clients.values()].sort((a, c) => c.v - a.v || c.q - a.q || (a.name < c.name ? -1 : 1))[0] || null;
  }
  return out;
}
const bkHas = o => o.n > 0 && o.blank < o.n;
/* the groups the cards stand for: one per stock, or one per client, each with its newest day, its lines and its sums */
function bkGroup(lines, keyOf, nameOf) {
  const m = new Map();
  for (const r of lines) {
    const k = keyOf(r);
    let g = m.get(k);
    if (!g) { g = { key: k, ticker: r.ticker, name: nameOf(r), day: r.day, date: r.date, lines: [] }; m.set(k, g); }
    if (r.day > g.day) { g.day = r.day; g.date = r.date; }
    g.lines.push(r);
  }
  for (const g of m.values()) g.sums = bkSums(g.lines);
  return [...m.values()];
}
const bkByStock = lines => bkGroup(lines, r => r.ticker, r => r.name || r.ticker);
const bkByClient = lines => bkGroup(lines, r => bkKey(r.client), r => r.client || "Client not named");
const bkSortKey = {
  latest: s => s.day, name: s => s.name.toLowerCase(), deals: s => s.lines.length,
  buy: s => (bkHas(s.sums.BUY) ? s.sums.BUY.v : -1), sell: s => (bkHas(s.sums.SELL) ? s.sums.SELL.v : -1)
};
const bkDealKey = { latest: r => r.day, value: r => (r.val === null ? -1 : r.val), qty: r => r.qty };
const bkNewest = (x, y) => (x.day < y.day ? 1 : x.day > y.day ? -1 : y.id - x.id);
function bkSorted(list, keys) {
  const b = S.bk, key = keys[b.sort] || keys.latest, sign = b.dir === "asc" ? 1 : -1;
  return list.slice().sort((x, y) => { const p = key(x), q = key(y); return (p < q ? -1 : p > q ? 1 : 0) * sign || (x.lines ? (x.name < y.name ? -1 : 1) : bkNewest(x, y)); });
}
/* the sessions of the window, newest first, with each side's value (a line with no price adds nothing to a value) */
function bkSessions(lines) {
  const m = new Map();
  for (const r of lines) {
    let s = m.get(r.day); if (!s) { s = { day: r.day, date: r.date, BUY: 0, SELL: 0, n: 0 }; m.set(r.day, s); }
    s.n++; if (r.val !== null) s[r.side] += r.val;
  }
  return [...m.values()].sort((a, c) => (a.day < c.day ? 1 : -1));
}
const bkDirWords = (k, dir) => k === "latest" ? (dir === "desc" ? "newest first" : "oldest first") : k === "name" ? (dir === "asc" ? "A to Z" : "Z to A") : (dir === "desc" ? "highest first" : "lowest first");
function bkChips(label, opts, cur, pick) {
  const g = el("div", "chips"); g.setAttribute("role", "group"); g.setAttribute("aria-label", label);
  for (const [v, t] of opts) { const c = el("button", "chip", t); c.type = "button"; c.setAttribute("aria-pressed", String(cur === v)); c.addEventListener("click", () => pick(v)); g.appendChild(c); }
  return g;
}
function bkTile(label, big, sub) { const d = el("div", "bk-tile"); d.append(el("div", "k", label), el("div", "v", big), el("div", "mut", sub)); return d; }
const bkTag = s => el("span", "tag side" + (s === "SELL" ? " sell" : ""), s === "BUY" ? "Buy" : "Sell");
const bkDeals = n => n + (n === 1 ? " deal" : " deals");
const bkYear = d => shortDay(d) + " " + d.getUTCFullYear();
function bkSessionsChart(sessions) {
  const wrap = el("div", "bk-sess"), top = Math.max(0.0001, ...sessions.map(s => Math.max(s.BUY, s.SELL))), cols = sessions.slice().reverse();
  wrap.setAttribute("role", "img");
  wrap.setAttribute("aria-label", "Bulk deal value by session, buy and sell shown separately: " + cols.map(s => shortDay(s.date) + " buy " + bkAmt(s.BUY) + ", sell " + bkAmt(s.SELL)).join("; "));
  const plot = el("div", "bk-plot");
  for (const s of cols) {
    const col = el("div", "bk-col"), bars = el("div", "bk-bars");
    for (const k of ["BUY", "SELL"]) { const bar = el("i", "bk-bar " + k.toLowerCase()); bar.style.height = Math.max(s[k] > 0 ? 3 : 0, Math.round(s[k] / top * 100)) + "%"; bar.title = shortDay(s.date) + " · " + (k === "BUY" ? "Buy side " : "Sell side ") + bkAmt(s[k]); bars.appendChild(bar); }
    col.append(bars, el("span", "bk-d", shortDay(s.date))); plot.appendChild(col);
  }
  wrap.appendChild(plot);
  const key = el("div", "bk-key"); key.append(el("span", "bk-k buy", "Buy side"), el("span", "bk-k sell", "Sell side"), el("span", "mut", "Value per session, ₹ crore · bars start at zero"));
  wrap.appendChild(key);
  return wrap;
}
/* a small per-session chart inside a card, scaled to that card's own largest value, from zero, and said in words for anyone who cannot see it */
function bkMini(sessions, who) {
  const wrap = el("div", "bk-mini"), cols = sessions.slice().reverse(), top = Math.max(0, ...sessions.map(s => Math.max(s.BUY, s.SELL)));
  if (!(top > 0)) { wrap.appendChild(el("span", "mut", "No price was given, so there is no value to chart")); return wrap; }
  wrap.setAttribute("role", "img");
  wrap.setAttribute("aria-label", "Value by session for " + who + ", buy and sell shown separately: " + cols.map(s => shortDay(s.date) + " buy " + bkAmt(s.BUY) + ", sell " + bkAmt(s.SELL)).join("; "));
  const plot = el("div", "bk-mp");
  cols.forEach(s => {
    const one = el("div", "bk-pc"), pair = el("div", "bk-pair");
    for (const k of ["BUY", "SELL"]) { const bar = el("i", "bk-bar " + k.toLowerCase()); bar.style.height = Math.max(s[k] > 0 ? 3 : 0, Math.round(s[k] / top * 100)) + "%"; pair.appendChild(bar); }
    if (cols.length <= 6) one.append(pair, el("span", "bk-pd", shortDay(s.date))); else one.appendChild(pair);
    plot.appendChild(one);
  });
  wrap.appendChild(plot);
  if (cols.length > 6) { const ends = el("div", "bk-me"); ends.append(el("span", null, shortDay(cols[0].date)), el("span", null, shortDay(cols[cols.length - 1].date))); wrap.appendChild(ends); }
  return wrap;
}
/* the facts known about a stock: board, series and listing date for any, sector, industry, market cap and last price where they are stored (the last price only for a stock on a list) */
function bkFacts(t, watched) {
  const i = S.bk.info.get(t) || {}, mine = watched.has(t), s = mine ? S.stocks.get(t) : null;
  const mcap = s && num(s.market_cap_cr) !== null ? num(s.market_cap_cr) : (i.mcap === undefined ? null : i.mcap);
  return { label: i.label || (s ? exch(s) : ""), series: i.series || "", listed: i.listed || null, sector: (s && s.sector) || i.sector || "", industry: (s && s.industry) || i.industry || "", mcap, ltp: s ? num(s.ltp) : null, mine };
}
function bkAgainst(ltp, avg, word) {
  if (ltp === null || avg === null || !(avg > 0)) return "";
  const p = (ltp / avg - 1) * 100;
  return (Math.abs(p) < 0.05 ? "level with" : nf1.format(Math.abs(p)) + "% " + (p > 0 ? "above" : "below")) + " the " + word + " average";
}
/* one side of a card: its value, and its deals, shares, average price, price range, and either the clients or the stocks it spans */
function bkSideBox(k, o, by) {
  const box = el("div", "bk-side " + k.toLowerCase());
  box.append(el("div", "bk-sk", k === "BUY" ? "Buy side" : "Sell side"), el("div", "bk-sv" + (o.n ? "" : " mut"), bkHas(o) ? worth(o.v) : "—"));
  if (!o.n) { box.appendChild(el("div", "bk-sd mut", "No deals")); return box; }
  const dl = el("dl", "bk-facts"), row = (t, d) => dl.append(el("dt", null, t), el("dd", null, d));
  row("Deals", String(o.n)); row("Shares", shares(o.q));
  row("Average price", o.avg === null ? "—" : "₹ " + price(o.avg));
  if (o.lo !== Infinity && o.lo !== o.hi) row("Price range", price(o.lo) + " – " + price(o.hi));
  if (o.blank) row("Without a price", String(o.blank));
  if (by === "client") { row("Clients", String(o.clients.size)); if (o.top && o.clients.size > 1) row("Largest", o.top.name); else if (o.top) row("Client", o.top.name); }
  else row("Stocks", String(o.stocks.size));
  box.appendChild(dl);
  return box;
}
/* a client that is on both sides of the same stock in the window is only counted, never netted */
function bkBoth(sums) { let n = 0; for (const k of sums.BUY.clients.keys()) if (sums.SELL.clients.has(k)) n++; return n; }
function bkLineItem(r, withStock) {
  const li = el("li", "bk-ln"), head = el("div", "bk-lh"), foot = el("div", "bk-lf");
  head.append(el("span", "bk-ld", shortDay(r.date)), bkTag(r.side), el("span", "bk-lc", withStock ? (r.name || r.ticker) + " · " + (r.client || "Client not named") : (r.client || "Client not named")));
  foot.append(el("span", null, shares(r.qty) + " shares"), el("span", null, r.px === null ? "price not given" : "at ₹ " + nf2.format(r.px)), el("span", "bk-lv", r.val === null ? "—" : worth(r.val)));
  li.append(head, foot);
  return li;
}
function bkLinesList(lines, withStock, id) {
  const ul = el("ul", "bk-lines"), sorted = lines.slice().sort(bkNewest);
  ul.id = id;
  for (const r of sorted.slice(0, BK_LINES)) ul.appendChild(bkLineItem(r, withStock));
  if (sorted.length > BK_LINES) { const li = el("li", "bk-ln mut", "Showing the latest " + BK_LINES + " of " + nf0.format(sorted.length) + " deals."); ul.appendChild(li); }
  return ul;
}
/* the button that opens a card's own deals; the page is drawn again, so the keyboard is put back on it */
function bkToggle(g, openKey, id, n) {
  const b = S.bk, open = b.open.has(openKey), t = el("button", "bk-tg", open ? "Hide deals" : "Show " + bkDeals(n));
  t.type = "button"; t.dataset.k = openKey; t.setAttribute("aria-expanded", String(open)); if (open) t.setAttribute("aria-controls", id);
  t.addEventListener("click", () => {
    if (b.open.has(openKey)) b.open.delete(openKey); else b.open.add(openKey);
    renderWork(); const back = [...document.querySelectorAll("#work .bk-tg")].find(x => x.dataset.k === openKey); if (back) back.focus();
  });
  return t;
}
function bkStockCard(g, n, watched) {
  const f = bkFacts(g.ticker, watched), li = el("li", "bk-card bk-stock"), sums = g.sums, sessions = bkSessions(g.lines), id = "bk-l-" + n, open = S.bk.open.has(g.ticker);
  const head = el("div", "bk-ch"), who = el("div", "bk-who"), h = el("h3", "bk-n"), nm = el("span", "bk-co", g.name); nm.dataset.t = g.ticker; h.appendChild(nm);
  who.appendChild(h);
  const idl = [g.ticker]; if (f.series) idl.push("Series " + f.series); if (f.listed) idl.push("Listed " + bkYear(f.listed));
  who.appendChild(el("div", "bk-id", idl.join(" · ")));
  const biz = [f.sector, f.industry].filter(Boolean); if (f.mcap !== null) biz.push(worth(f.mcap) + " market cap");
  if (biz.length) who.appendChild(el("div", "bk-id", biz.join(" · ")));
  head.appendChild(who);
  if (/SME/.test(f.label)) head.appendChild(el("span", "tag", "SME"));
  li.appendChild(head);
  li.appendChild(el("div", "bk-meta", "Latest " + shortDay(g.date) + " · " + bkDeals(g.lines.length) + " in " + sessions.length + (sessions.length === 1 ? " session" : " sessions")));
  const sides = el("div", "bk-sides"); sides.append(bkSideBox("BUY", sums.BUY, "client"), bkSideBox("SELL", sums.SELL, "client")); li.appendChild(sides);
  const both = bkBoth(sums);
  if (both) li.appendChild(el("div", "bk-note", both + (both === 1 ? " client appears" : " clients appear") + " on both sides in this period. Each side is totalled on its own."));
  li.appendChild(bkMini(sessions, g.name));
  if (f.ltp !== null) {
    const cmp = [bkAgainst(f.ltp, sums.BUY.avg, "buy side"), bkAgainst(f.ltp, sums.SELL.avg, "sell side")].filter(Boolean);
    li.appendChild(el("div", "bk-px", "Last price " + pxText(S.stocks.get(g.ticker)) + (cmp.length ? " · " + cmp.join(" · ") : "")));
  }
  const foot = el("div", "bk-foot");
  if (f.mine) { const go = el("button", "bk-go", "On your list · open"); go.type = "button"; go.setAttribute("aria-label", "Open " + g.name + " on your list"); go.addEventListener("click", () => openStock(g.ticker)); foot.appendChild(go); }
  foot.appendChild(bkToggle(g, g.ticker, id, g.lines.length));
  li.appendChild(foot);
  if (open) li.appendChild(bkLinesList(g.lines, false, id));
  return li;
}
function bkClientCard(g, n) {
  const li = el("li", "bk-card bk-client"), sums = g.sums, sessions = bkSessions(g.lines), id = "bk-l-" + n, okey = "c:" + g.key, open = S.bk.open.has(okey);
  const stocks = new Map(); for (const r of g.lines) if (!stocks.has(r.ticker)) stocks.set(r.ticker, r.name || r.ticker);
  const h = el("h3", "bk-n"), nm = el("span", "bk-co", g.name); nm.dataset.c = g.key; h.appendChild(nm);
  li.appendChild(h);
  li.appendChild(el("div", "bk-meta", nf0.format(stocks.size) + (stocks.size === 1 ? " stock" : " stocks") + " · latest " + shortDay(g.date) + " · " + bkDeals(g.lines.length) + " in " + sessions.length + (sessions.length === 1 ? " session" : " sessions")));
  const sides = el("div", "bk-sides"); sides.append(bkSideBox("BUY", sums.BUY, "stock"), bkSideBox("SELL", sums.SELL, "stock")); li.appendChild(sides);
  const names = [...stocks.values()], shown = names.slice(0, 4), tr = el("div", "bk-id", "Stocks traded: " + shown.join(", ") + (names.length > shown.length ? " and " + (names.length - shown.length) + " more" : ""));
  li.appendChild(tr);
  li.appendChild(bkMini(sessions, g.name));
  const foot = el("div", "bk-foot"); foot.appendChild(bkToggle(g, okey, id, g.lines.length)); li.appendChild(foot);
  if (open) li.appendChild(bkLinesList(g.lines, true, id));
  return li;
}
function bkDealCard(r, watched) {
  const li = el("li", "bk-card bk-deal"), top = el("div", "bk-lh"), h = el("h3", "bk-n"), nm = el("span", "bk-co", r.name || r.ticker); nm.dataset.t = r.ticker; h.appendChild(nm);
  top.append(el("span", "bk-ld", shortDay(r.date)), bkTag(r.side));
  if (watched.has(r.ticker)) top.appendChild(el("span", "tag none", "On your list"));
  li.append(top, h, el("div", "bk-id", r.ticker), el("div", "bk-cl", r.client || "Client not named"));
  const dl = el("dl", "bk-facts bk-3"), row = (t, d) => { const c = el("div"); c.append(el("dt", null, t), el("dd", null, d)); dl.appendChild(c); };
  row("Shares", shares(r.qty)); row("Price", r.px === null ? "price not given" : "₹ " + nf2.format(r.px)); row("Value", r.val === null ? "—" : worth(r.val));
  li.appendChild(dl);
  return li;
}
/* four plain facts about the view: where each side is largest, the busiest client and the busiest session (each side on its own, nothing netted); a tie is said, never settled by name */
function bkHighlights(lines, stocks, clients) {
  const cell = (k, main, sub) => { const d = el("div", "bk-h"); d.append(el("div", "k", k), el("div", "n", main), el("div", "mut", sub)); return d; };
  const best = (list, side) => list.filter(g => bkHas(g.sums[side])).sort((a, c) => c.sums[side].v - a.sums[side].v || (a.name < c.name ? -1 : 1))[0] || null;
  const hi = el("div", "bk-hi"), buy = best(stocks, "BUY"), sell = best(stocks, "SELL");
  const stockWord = n => nf0.format(n) + (n === 1 ? " stock" : " stocks");
  const active = clients.map(c => ({ c, n: c.lines.length, t: new Set(c.lines.map(r => r.ticker)).size })).sort((a, d) => d.n - a.n || d.t - a.t || (a.c.name < d.c.name ? -1 : 1));
  const topC = active[0], tiedC = topC ? active.filter(x => x.n === topC.n && x.t === topC.t) : [];
  const sessions = bkSessions(lines).sort((a, c) => c.n - a.n || (a.day < c.day ? 1 : -1)), topS = sessions[0], tiedS = topS ? sessions.filter(x => x.n === topS.n).length : 0;
  hi.append(cell("Largest buy side", buy ? buy.name : "—", buy ? worth(buy.sums.BUY.v) + " · " + buy.ticker : "None in this view"),
    cell("Largest sell side", sell ? sell.name : "—", sell ? worth(sell.sums.SELL.v) + " · " + sell.ticker : "None in this view"),
    cell("Most active client", !topC ? "—" : tiedC.length > 1 ? nf0.format(tiedC.length) + " clients" : topC.c.name,
      !topC ? "None in this view" : tiedC.length > 1 ? "Level: " + bkDeals(topC.n) + " in " + stockWord(topC.t) + " each" : bkDeals(topC.n) + " in " + stockWord(topC.t)),
    cell("Busiest session", topS ? shortDay(topS.date) : "—", !topS ? "None in this view" : tiedS > 1 ? bkDeals(topS.n) + " · level with " + (tiedS - 1) + (tiedS === 2 ? " other session" : " other sessions") : bkDeals(topS.n) + " · buy " + bkAmt(topS.BUY) + " · sell " + bkAmt(topS.SELL)));
  return hi;
}
function paintBulk(host) {
  const b = S.bk, lines = bkLines(), win = BK_WINDOWS.find(x => x[0] === b.win), from = istDay(b.win), watched = bkWatched();
  clear(host);
  const inWin = b.rows.filter(r => r.day >= from), days = new Set(inWin.map(r => r.day)), first = b.rows.reduce((m, r) => (m && m < r.day ? m : r.day), "");
  const sums = blockSums(lines), stocks = bkByStock(lines);
  if (!lines.length) {
    const e = el("div", "empty-work"); e.append(el("b", null, "Nothing in this view"), el("span", null, inWin.length ? "No bulk deal matches these filters in the " + win[2] + ". Clear the search or choose All." : "No bulk deals are stored for the " + win[2] + " yet."));
    host.appendChild(e); return;
  }
  const clients = bkByClient(lines);
  const kp = el("div", "bk-kpis");
  kp.append(bkTile("Stocks", nf0.format(stocks.length), "with a bulk deal"), bkTile("Deals", nf0.format(lines.length), "client lines in " + days.size + (days.size === 1 ? " session" : " sessions") + " · " + nf0.format(clients.length) + (clients.length === 1 ? " client" : " clients")),
    bkTile("Buy side", sums.BUY.n && sums.BUY.blank < sums.BUY.n ? worth(sums.BUY.v) : "—", sums.BUY.n + (sums.BUY.n === 1 ? " deal" : " deals") + " · " + shares(sums.BUY.q) + " shares"),
    bkTile("Sell side", sums.SELL.n && sums.SELL.blank < sums.SELL.n ? worth(sums.SELL.v) : "—", sums.SELL.n + (sums.SELL.n === 1 ? " deal" : " deals") + " · " + shares(sums.SELL.q) + " shares"));
  host.appendChild(kp);
  host.appendChild(bkHighlights(lines, stocks, clients));
  const note = [];
  if (first && first > from) note.push("The database holds bulk deals from " + shortDay(isoDay(first)) + " (NSE's daily file carries the newest session only; the morning sync adds the earlier sessions from NSE's dated report). The " + win[1].toLowerCase() + " fills in as that catches up.");
  if (b.capped) note.push("Showing the latest " + nf0.format(BK_PAGE * BK_PAGES) + " lines of the last " + BK_DAYS + " days.");
  if (note.length) { const n = el("p", "cap-note", note.join(" ")); n.setAttribute("role", "note"); host.appendChild(n); }
  const [cp, cb] = panel("Value by session", win[1] + " · " + win[2]); cb.appendChild(bkSessionsChart(bkSessions(lines))); host.appendChild(cp);
  const list = b.view === "deals" ? bkSorted(lines, bkDealKey) : bkSorted(b.view === "client" ? clients : stocks, bkSortKey), total = list.length, noun = b.view === "deals" ? ["line", "lines"] : b.view === "client" ? ["client", "clients"] : ["stock", "stocks"];
  const [tp, tb] = panel(b.view === "deals" ? "All deals" : b.view === "client" ? "By client" : "By stock", nf0.format(total) + " " + noun[total === 1 ? 0 : 1] + " · " + win[2]);
  tb.classList.add("bk-tb");
  const ul = el("ul", "bk-cards" + (b.view === "deals" ? " bk-dealgrid" : ""));
  ul.setAttribute("aria-label", b.view === "deals" ? "Every bulk deal in the chosen period" : b.view === "client" ? "Bulk deals by client, buy side and sell side totalled separately" : "Bulk deals by stock, buy side and sell side totalled separately");
  list.slice(0, b.shown).forEach((g, i) => ul.appendChild(b.view === "deals" ? bkDealCard(g, watched) : b.view === "client" ? bkClientCard(g, i) : bkStockCard(g, i, watched)));
  tb.appendChild(ul);
  if (total > b.shown) { const m = el("button", "btn bk-more-btn", "Show " + Math.min(BK_SHOW, total - b.shown) + " more of " + nf0.format(total - b.shown) + " remaining"); m.type = "button"; m.addEventListener("click", () => { b.shown += BK_SHOW; renderWork(); }); tb.appendChild(m); }
  host.appendChild(tp);
  host.appendChild(el("p", "mut hist-note", "A bulk deal is one client's trades in one stock that together pass half of one per cent of the company's shares in a session, as NSE reports them after the close. "
    + "A trade can be listed for both its buyer and its seller, so the buy side and the sell side are totalled separately and never added or netted. Value is shares × the weighted average price in ₹ crore; "
    + "a deal with no price shows a dash. Board, series and listing date come from the exchange's symbol list; sector, industry, market cap and last price appear only where they are stored. NSE can revise a day's deals after publishing them. Information only."));
}
function renderBulk(w) {
  const b = S.bk;
  if (b.state === "idle") loadBulk();
  const bar = el("div", "gl-bar bk-top"), left = el("div", "gl-l");
  const win = BK_WINDOWS.find(x => x[0] === b.win);
  left.appendChild(el("div", "d-t", "Bulk Deals"));
  left.appendChild(el("div", "d-s", b.state === "ok" ? "NSE · every stock, not only your list · " + win[1] + ": the " + win[2] + " (since " + shortDay(isoDay(istDay(b.win))) + ")" : b.state === "fail" ? "Bulk deals could not be loaded" : b.state === "off" ? "Bulk deals are not set up yet" : "Loading stored bulk deals…"));
  bar.appendChild(left);
  w.appendChild(bar);
  if (b.state === "off") { const e = el("div", "empty-work"); e.append(el("b", null, "Bulk deals are not set up yet"), el("span", null, "A desk admin runs sql/watchlist_bulk.sql once in Supabase. Deals then appear after the next evening sync, one session at a time.")); w.appendChild(e); return; }
  if (b.state === "fail") {
    const e = el("div", "empty-work"); e.append(el("b", null, "Bulk deals could not be loaded"), el("span", null, "Check the connection and try again."));
    const r = el("button", "btn", "Try again"); r.type = "button"; r.style.marginTop = "12px"; r.addEventListener("click", () => { b.state = "idle"; renderWork(); }); e.appendChild(r); w.appendChild(e); return;
  }
  if (b.state !== "ok") { w.appendChild(el("div", "empty-work", "Loading…")); return; }
  if (!b.rows.length) { const e = el("div", "empty-work"); e.append(el("b", null, "No bulk deals stored yet"), el("span", null, "NSE reports them after the close, and the page keeps the last 180 days. The first ones appear after the next evening sync.")); w.appendChild(e); return; }
  const kind = b.view === "deals" ? "deals" : "grouped";
  if (!BK_SORTS[kind].some(x => x[0] === b.sort)) { b.sort = "latest"; b.dir = "desc"; }
  const ctl = el("div", "bk-ctl");
  const pick = k => v => { b[k] = v; b.shown = BK_SHOW; if (k === "view") { b.sort = "latest"; b.dir = "desc"; } renderWork(); };
  ctl.append(bkChips("Period", BK_WINDOWS.map(x => [x[0], x[1]]), b.win, pick("win")), bkChips("View", BK_VIEWS, b.view, pick("view")),
    bkChips("Side", [["all", "All"], ["BUY", "Buy side"], ["SELL", "Sell side"]], b.side, pick("side")),
    bkChips("List", [[false, "All stocks"], [true, "On my list"]], b.mine, pick("mine")));
  const sorter = el("div", "bk-sorter"), sl = el("label", null, "Sort by"), sel = el("select", "bk-sort"); sel.dataset.bk = "sort";
  for (const [v, t] of BK_SORTS[kind]) { const o = el("option", null, t); o.value = v; o.selected = v === b.sort; sel.appendChild(o); }
  sel.addEventListener("change", () => { b.sort = sel.value; b.dir = b.sort === "name" ? "asc" : "desc"; b.shown = BK_SHOW; renderWork(); const back = document.querySelector('#work [data-bk="sort"]'); if (back) back.focus(); });
  sl.appendChild(sel);
  const dir = el("button", "chip bk-dir", b.dir === "desc" ? "↓" : "↑"); dir.type = "button"; dir.dataset.bk = "dir";
  dir.setAttribute("aria-label", "Order: " + bkDirWords(b.sort, b.dir) + ". Activate to reverse"); dir.title = bkDirWords(b.sort, b.dir);
  dir.addEventListener("click", () => { b.dir = b.dir === "desc" ? "asc" : "desc"; renderWork(); const back = document.querySelector('#work [data-bk="dir"]'); if (back) back.focus(); });
  sorter.append(sl, dir); ctl.appendChild(sorter);
  const q = el("input", "bk-q"); q.type = "search"; q.value = b.q; q.placeholder = "Search a stock, symbol or client"; q.setAttribute("aria-label", "Search bulk deals by stock, symbol or client"); q.maxLength = 60; q.autocomplete = "off";
  const body = el("div", "bk-body");
  q.addEventListener("input", () => { b.q = q.value; b.shown = BK_SHOW; paintBulk(body); });
  ctl.appendChild(q);
  bar.appendChild(ctl);
  paintBulk(body); w.appendChild(body);
}

/* ---------- the catalysts feed: filings, headlines and block deals in one list, newest first ---------- */
/* Filings (NSE and BSE), headlines and block deals are merged by time. Filings and headlines come a page at a time, so the feed never shows
   a stretch that one source has loaded and another has not: it stops at the oldest item of any source that still has more, and "Show older"
   fetches the next page of both. A block deal is placed at the close of its trading day (15:30 IST). */
const CAT_SOURCES = [["nse", "NSE filings"], ["bse", "BSE filings"], ["news", "News"], ["blk", "Block deals"]];
function catItems(d) {
  const out = [], blkCut = istDay(RULES.blockDays);
  for (const a of d.anns) {
    if (!a || typeof a !== "object") continue;
    const topic = annTopic(a), nse = annIsNse(a);
    out.push({ kind: nse ? "nse" : "bse", at: tms(a.published_at), iso: a.published_at, id: a.id, topic, imp: isImp(topic), chip: nse ? "NSE filing" : "BSE filing", tag: topicName(topic),
      title: String(a.title || "Announcement"), detail: a.detail ? String(a.detail).slice(0, 220) : "", label: a.category ? String(a.category).slice(0, 40) : "", pdf: a.pdf_url ? safePdf(a.pdf_url) : "", url: "" });
  }
  for (const n of d.news) {
    if (!n || typeof n !== "object") continue;
    const topic = newsTopic(n);
    out.push({ kind: "news", at: tms(n.published_at), iso: n.published_at, id: n.id, topic, imp: isImp(topic), chip: "News" + (n.outlet ? " · " + String(n.outlet).slice(0, 40) : ""), tag: topicName(topic),
      title: String(n.title || "Headline"), detail: n.snippet ? String(n.snippet).slice(0, 220) : "", label: "", pdf: "", url: n.url ? safeHttp(n.url) : "" });
  }
  if (Array.isArray(d.blocks)) for (const r of d.blocks) {
    const imp = r.day >= blkCut;
    out.push({ kind: "blk", at: Date.parse(r.day + "T15:30:00+05:30") || 0, day: r.date, id: 0, topic: imp ? "block" : "routine", imp, chip: "Block deal", tag: imp ? "Last " + RULES.blockDays + " days" : topicName("routine"),
      title: (r.side === "BUY" ? "Buy" : "Sell") + " · " + (r.client || "Client not given"),
      detail: shares(r.qty) + " shares" + (r.px === null ? " · price not given" : " at ₹ " + price(r.px)) + " · " + worth(r.val), label: "", pdf: "", url: "" });
  }
  const rank = { nse: 0, bse: 1, news: 2, blk: 3 };
  return out.sort((x, y) => y.at - x.at || rank[x.kind] - rank[y.kind] || (Number(y.id) || 0) - (Number(x.id) || 0));
}
/* the time the feed can be trusted back to: the oldest item of a source that has more to load (a block deal source is complete, with its own cap note) */
function catHorizon(d) {
  let h = 0;
  const oldest = rows => rows.map(x => tms(x.published_at)).filter(Boolean).reduce((m, v) => Math.min(m, v), Infinity);
  if (d.annMore) { const o = oldest(d.anns); if (isFinite(o)) h = Math.max(h, o); }
  if (d.newsMore) { const o = oldest(d.news); if (isFinite(o)) h = Math.max(h, o); }
  return h;
}
function catalystsPanel(d) {
  const bm = d && isBench(S.stocks.get(d.ticker)), what = bm ? "News Feed" : "Catalysts";
  if (!d) { const [p0, b0] = panel("Catalysts", "Loading"); b0.appendChild(el("p", "mut", "Loading…")); return p0; }
  const horizon = catHorizon(d), all = catItems(d), seen = all.filter(x => x.kind === "blk" || x.at >= horizon);
  const nImp = seen.filter(x => x.imp).length, byMode = S.imp ? seen.filter(x => x.imp) : seen;
  const [p, b] = panel(what, impSwitch(nImp, seen.length, "Items for this " + (bm ? "instrument" : "stock")));
  if (d.failed) b.appendChild(el("p", "mut", "Could not load the full list. Showing the last 3 days."));
  const have = CAT_SOURCES.filter(([k]) => byMode.some(x => x.kind === k));
  if (d.src !== "all" && !have.some(([k]) => k === d.src)) d.src = "all";
  if (have.length > 1) {
    const chips = el("div", "chips rngs"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Catalysts source");
    for (const [k, t] of [["all", "All sources"], ...have]) {
      const c = el("button", "chip", t); c.type = "button"; c.setAttribute("aria-pressed", String(d.src === k));
      c.appendChild(el("b", null, String(k === "all" ? byMode.length : byMode.filter(x => x.kind === k).length)));
      c.addEventListener("click", () => { d.src = k; d.catShow = CAT_SHOW; renderWork(); }); chips.appendChild(c);
    }
    b.appendChild(chips);
  }
  const rows = d.src === "all" ? byMode : byMode.filter(x => x.kind === d.src), shown = rows.slice(0, d.catShow || CAT_SHOW);
  if (!rows.length) {
    const none = !seen.length;
    b.appendChild(el("p", "mut", none ? (bm ? "No headlines are stored for this instrument yet. They are gathered once it is on My Watchlist." : "No filings, headlines or block deals are stored for this stock yet.") : S.imp ? "Nothing important in what is loaded for this stock. " + (seen.length - nImp) + " routine " + ((seen.length - nImp) === 1 ? "item is" : "items are") + " under All." : "Nothing from this source in what is loaded."));
    if (!none && S.imp) { const bt = el("button", "btn sm", "Show all"); bt.type = "button"; bt.addEventListener("click", () => setImp(false)); b.appendChild(bt); }
  } else {
    const ul = el("ul", "feed cat-feed");
    for (const x of shown) {
      const li = el("li", "cat-i" + (x.imp ? " imp" : "")), meta = el("div", "meta");
      meta.append(el("span", "cat-src cat-" + x.kind, x.chip), el("span", "cat-tp" + (x.imp ? " imp" : ""), x.tag), el("span", null, x.kind === "blk" ? dayText(x.day) : x.at ? when(x.iso) : ""));
      if (x.label) meta.appendChild(el("span", "cat-cl", x.label));
      li.appendChild(meta);
      li.appendChild(x.url ? link(x.title, x.url, "ttl") : el("span", "ttl", x.title));
      if (x.detail) li.appendChild(el("div", "det", x.detail));
      if (x.pdf) li.appendChild(link("Open PDF", x.pdf, "pdf"));
      ul.appendChild(li);
    }
    b.appendChild(ul);
  }
  const more = rows.length > shown.length, fetchable = d.annMore || d.newsMore;
  if (more || fetchable) {
    const mb = el("button", "btn sm older", d.catBusy ? "Loading older items…" : more ? "Show more" : "Show older filings and headlines"); mb.type = "button"; mb.disabled = !!d.catBusy;
    mb.addEventListener("click", () => { if (more) { d.catShow = (d.catShow || CAT_SHOW) + CAT_SHOW; renderWork(); } else moreCat(); });
    b.appendChild(mb);
    if (d.catErr) b.appendChild(el("p", "mut", "Could not load older items. Try again."));
  }
  if (horizon && all.some(x => x.kind !== "blk" && x.at < horizon)) b.appendChild(el("p", "mut hist-note", "Showing filings and headlines back to " + dayOf(new Date(horizon).toISOString()) + ". Show older loads more."));
  b.appendChild(el("p", "mut hist-note", "Important means results, orders and capex, concall and presentation material, governance and legal items, corporate actions, credit ratings, exchange clarifications, and block deals in the last " + RULES.blockDays +
    " days. It is a reading aid, not a view on the company. Information only."));
  return p;
}

/* ---------- trading activity: volume, turnover and the exchange's end-of-day figures ---------- */
/* One row per session from the NSE daily file (volume in shares, turnover in crores, trades, VWAP in rupees, delivered shares, delivery %).
   Anything the exchange left out is null and is shown as a dash, never as zero. No live order book is held or shown: free feeds do not carry it. */
const ACT_MAX = 260, nf4 = nf(4);
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const nn = v => typeof v === "number" || typeof v === "string" ? num(v) : null;   // a figure is a number or its text: an array or true is not one
const wholeNum = v => { const x = nn(v); return x === null || x < 0 ? null : Math.round(x); };
const shares = v => wholeNum(v) === null ? "—" : nf0.format(wholeNum(v));
/* turnover is stored in crores: two decimals, four when it is under one crore */
const worth = v => { const x = nn(v); return x === null || x < 0 ? "—" : "₹ " + (x >= 1 ? nf2 : nf4).format(x) + " Cr"; };
const dayKey = d => d.getUTCFullYear() * 10000 + (d.getUTCMonth() + 1) * 100 + d.getUTCDate();
function actRows(a) {
  const c = a && a.sessions, d = c && typeof c === "object" ? c.d : null;
  if (!Array.isArray(d) || !d.length) return null;
  const col = k => Array.isArray(c[k]) && c[k].length === d.length ? c[k] : [];   // a column that is missing or the wrong length is simply unknown
  const v = col("v"), t = col("t"), n = col("n"), w = col("w"), q = col("q"), p = col("p"), out = [];
  for (let i = 0; i < d.length; i++) {
    const day = d[i], dt = Number.isInteger(day) && day >= 19900101 && day <= 21001231 ? dayInt(day) : null;
    if (!dt || dayKey(dt) !== day || (out.length && out[out.length - 1].day >= day)) continue;
    const tv = nn(t[i]), nt = nn(n[i]), wv = nn(w[i]), pv = nn(p[i]);
    out.push({ day, date: dt, v: wholeNum(v[i]), t: tv !== null && tv >= 0 ? tv : null, n: nt !== null && nt >= 1 ? Math.round(nt) : null,
      w: wv !== null && wv > 0 ? wv : null, q: wholeNum(q[i]), p: pv !== null && pv >= 0 && pv <= 100 ? pv : null });
  }
  return out.length ? out.slice(-ACT_MAX) : null;
}
/* the readout line under the bars: the date, then every figure the exchange gave for that session */
function actLine(r) {
  const box = el("span", "vr");
  box.appendChild(el("b", null, dayText(r.date)));
  for (const [k, v] of [["Volume", r.v === null ? "—" : shares(r.v) + " shares"], ["Turnover", worth(r.t)], ["Trades", r.n === null ? "—" : nf0.format(r.n)], ["Delivery", pctOf(r.p)]]) {
    const i = el("span"); i.append(el("em", null, k), document.createTextNode(" " + v)); box.appendChild(i);
  }
  return box;
}
/* Volume bars. With `o.days` (the dates of the price line above) a bar sits on the same column as its day's price point when the
   line is daily there; otherwise (weekly points, or no dates) the bars take the full width and carry their own dates. */
function volumeEl(rows, o) {
  o = o || {};
  const have = (rows || []).filter(r => r.v !== null);
  if (have.length < 2) return null;
  let bars, aligned = false, nDays = 0;
  if (o.days && o.days.length >= 2) {
    const by = new Map(rows.map(r => [r.day, r])), hit = [];
    o.days.forEach((d, i) => { const r = by.get(dayKey(d)); if (r && r.v !== null) hit.push([i, r]); });
    nDays = o.days.length;
    if (hit.length >= 2 && hit.length >= nDays * .6) { aligned = true; bars = hit; }
  }
  if (!bars) {
    let pool = rows;
    if (o.days && o.days.length >= 2) { const a = dayKey(o.days[0]), z = dayKey(o.days[o.days.length - 1]); pool = rows.filter(r => r.day >= a && r.day <= z); }
    if (o.last) pool = pool.slice(-o.last);
    if (pool.filter(r => r.v !== null).length < 2) return null;
    bars = pool.map((r, j) => [j, r]).filter(b => b[1].v !== null); nDays = pool.length;
  }
  const { small, W, L, Rr } = plotBox(), H = small ? 84 : 104, T = 8, B = aligned ? 4 : 20, span = W - L - Rr;
  const X = aligned ? i => L + i / (nDays - 1) * span : j => L + (j + .5) / nDays * span, slot = aligned ? span / (nDays - 1) : span / nDays;
  const bw = Math.max(1, Math.min(14, slot * .72)), max = Math.max(...bars.map(b => b[1].v)) || 1, Y = v => T + (1 - v / max) * (H - T - B);
  const first = bars[0][1], last = bars[bars.length - 1][1];
  const wrap = el("div", "chwrap vol"), cap = el("div", "vcap");
  cap.append(el("span", null, "Volume, shares traded each session"), el("span", null, "End of day · NSE daily file"));
  const svg = sv("svg", { viewBox: "0 0 " + W + " " + H, class: "volbars", role: "img", tabindex: "0",
    "aria-label": "Daily volume, " + dayText(first.date) + " to " + dayText(last.date) + ", up to " + shares(max) + " shares in a session. Use the arrow keys to move along the bars." });
  for (const [val, y] of [[max, Y(max)], [0, H - B]]) {
    svg.appendChild(sv("line", { x1: L, x2: W - Rr, y1: y.toFixed(1), y2: y.toFixed(1), class: val ? "grid" : "base" }));
    const tx = sv("text", { x: L - 8, y: (y + (val ? 8 : 4)).toFixed(1), "text-anchor": "end" }); tx.textContent = val ? compact.format(val) : "0"; svg.appendChild(tx);
  }
  const rects = bars.map(([i, r]) => {
    const y = Y(r.v), rc = sv("rect", { x: (X(i) - bw / 2).toFixed(1), width: bw.toFixed(1), y: y.toFixed(1), height: Math.max(r.v > 0 ? 1 : 0, H - B - y).toFixed(1), class: "bar" });
    svg.appendChild(rc); return rc;
  });
  if (!aligned) for (const [i, text, anchor] of [[0, dayText(first.date), "start"], [bars.length - 1, dayText(last.date), "end"]]) {
    const t = sv("text", { x: anchor === "start" ? L : W - Rr, y: H - 5, "text-anchor": anchor }); t.textContent = text; svg.appendChild(t);
  }
  const read = el("div", "vread"); wrap.append(cap, svg, read);
  let cur = -1;
  const at = k => {
    k = Math.max(0, Math.min(bars.length - 1, k));
    if (cur >= 0) rects[cur].classList.remove("on");
    cur = k; rects[k].classList.add("on"); clear(read); read.appendChild(actLine(bars[k][1])); svg.dataset.i = k;
  };
  const rest = () => { if (cur >= 0) rects[cur].classList.remove("on"); cur = -1; delete svg.dataset.i; clear(read); read.appendChild(actLine(last)); };
  rest();
  svg.addEventListener("pointermove", e => {
    const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * W;
    let best = 0, gap = Infinity;
    bars.forEach(([i], k) => { const d = Math.abs(X(i) - x); if (d < gap) { gap = d; best = k; } });
    at(best);
  });
  svg.addEventListener("pointerleave", rest);
  svg.addEventListener("blur", () => { read.setAttribute("aria-live", "off"); rest(); });
  svg.addEventListener("focus", () => read.setAttribute("aria-live", "polite"));
  svg.addEventListener("keydown", e => {
    const from = svg.dataset.i === undefined ? bars.length - 1 : +svg.dataset.i;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); at(from + (e.key === "ArrowLeft" ? -1 : 1)); }
    else if (e.key === "Home") { e.preventDefault(); at(0); } else if (e.key === "End") { e.preventDefault(); at(bars.length - 1); }
    else if (e.key === "Escape") rest();
  });
  return wrap;
}
/* the side panel: today's session as the quote reports it, then the last end-of-day figures, each labelled for what it is */
function activityPanel(s, d) {
  const rows = d ? actRows(d.act) : null, [p, b] = panel("Trading activity", "Information only");
  const sess = el("div", "act-s"), v = wholeNum(s.volume), tag = stamp(s) || (v === null ? "" : "Latest quote");
  sess.append(el("div", "k", "Session volume" + (tag ? " · " + tag : "")), el("div", "v", v === null ? "—" : shares(v) + " shares"));
  if (s.quote_asof && v !== null) sess.appendChild(el("div", "mut", "As of " + when(s.quote_asof)));
  b.appendChild(sess);
  const last = rows ? rows[rows.length - 1] : null;
  const eod = el("div", "act-e");
  if (last) {
    eod.appendChild(el("div", "k", "End of day · " + dayText(last.date) + " · NSE daily file"));
    const dl = el("dl", "fund");
    for (const [k, x] of [["Volume", last.v === null ? "—" : shares(last.v) + " shares"], ["Turnover", worth(last.t)], ["Trades", last.n === null ? "—" : nf0.format(last.n)], ["Average price (VWAP)", last.w === null ? "—" : "₹ " + price(last.w)],
      ["Delivered", last.q === null ? "—" : shares(last.q) + " shares"], ["Delivery", pctOf(last.p)]]) {
      const div = el("div"); div.append(el("dt", null, k), el("dd", "act-n", x)); dl.appendChild(div);
    }
    eod.appendChild(dl);
    const recent = rows.slice(-20).filter(r => r.v !== null);
    if (recent.length >= 5) eod.appendChild(el("p", "mut hist-note", "Average volume over the last " + recent.length + " sessions: " + shares(recent.reduce((a, r) => a + r.v, 0) / recent.length) + " shares."));
  } else {
    eod.appendChild(el("p", "mut", s.exchange === "BSE" ? "End-of-day turnover, trades and delivery come from the NSE daily file, so they are not shown for BSE-only listings."
      : "End-of-day turnover, trades and delivery appear here once the NSE daily file has been loaded for this stock."));
  }
  b.appendChild(eod);
  b.appendChild(el("p", "mut hist-note", "Session volume is labelled with how fresh its quote is. Bid and offer depth is not shown: free exchange data does not carry the order book."));
  return p;
}

const RES_ORDER = ["Sales", "Revenue", "Expenses", "Operating Profit", "Financing Profit", "OPM %", "Financing Margin %", "Other Income", "Interest", "Depreciation", "Profit before tax", "Tax %", "Net Profit", "Net margin %", "EPS in Rs", "Dividend Payout %"];
function resRows(block, order = RES_ORDER, only = null) {
  const r = block && block.r && typeof block.r === "object" ? block.r : null, p = block && Array.isArray(block.p) ? block.p : null;
  if (!r || !p || !p.length) return null;
  const rows = {};
  for (const k of Object.keys(r)) if ((!only || only.includes(k)) && Array.isArray(r[k]) && r[k].length === p.length) rows[k] = r[k].map(num);
  const top = rows.Sales || rows.Revenue, np = rows["Net Profit"];
  if (top && np) rows["Net margin %"] = top.map((x, i) => x && np[i] !== null && x > 0 ? np[i] / x * 100 : null);
  const rank = k => { const i = order.indexOf(k); return i < 0 ? order.length : i; };
  const keys = Object.keys(rows).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  return keys.length ? { p, keys, rows } : null;
}
/* one row, one precision: whole crores when the row reaches 100 anywhere, otherwise two decimals */
const resCell = (k, v, whole) => v === null ? "—" : (/%$/.test(k) ? plain(v, 1) + "%" : /^EPS/.test(k) ? nf2.format(v) : (whole ? nf0 : nf2).format(v)).replace("-", "−");
/* ---------- Balance Sheet: six snapshot tiles, both halves of the sheet (Equity & Liabilities, Assets) in rupees crore, and a working-capital reading. All of it is worked out here from the
   stored sheet (FX.balanceSheet): nothing is fetched and nothing extra is stored. A figure whose inputs are missing shows a dash and says what it needs. ---------- */
const xx = v => v === null || v === undefined ? "—" : nf2.format(v) + "×";
const crSigned = v => v === null || v === undefined ? "—" : (v < 0 ? "−" : "") + "₹ " + (Math.abs(v) < 100 ? nf1 : nf0).format(Math.abs(v)) + " Cr";
function snapGrid(label, cls) {
  const box = el("section", "snapq " + cls), dl = el("dl", "snapq-g"); box.setAttribute("aria-label", label); box.appendChild(dl);
  return { box, cell: (k, v, sub) => { const x = el("div"), dd = el("dd", "", v); if (sub) dd.appendChild(el("span", "sq-sub", sub)); x.append(el("dt", null, k), dd); dl.appendChild(x); } };
}
function balTiles(m) {
  const { box, cell } = snapGrid("Balance sheet snapshot", "bs-snap"), t = m.tiles, per = m.period;
  cell("Net worth", crSigned(t.worth.value), t.worth.yoy !== null ? "YoY " + signed(t.worth.yoy) + " · " + per : "Equity capital + reserves · " + per);
  cell("Debt-to-equity", t.de.state === "ok" ? xx(t.de.value) : t.de.state === "nm" ? "n.m." : "—",
    t.de.state === "ok" ? "Borrowings ÷ net worth" : t.de.state === "bank" ? "Not used for a bank or lender" : t.de.state === "nm" ? "Net worth is not positive" : "Needs borrowings and net worth");
  cell("Capex pipeline", crSigned(t.capex.cwip), t.capex.fixed !== null ? "CWIP · fixed assets + CWIP " + crSigned(t.capex.fixed) + (t.capex.yoy !== null ? " · YoY " + signed(t.capex.yoy) : "") : "Capital work in progress");
  cell("Investments cushion", crSigned(t.invest.value), t.invest.pctAssets !== null ? pctOf(t.invest.pctAssets, 1) + " of total assets" : "Needs total assets");
  cell("Asset turnover", xx(t.turnover.value), t.turnover.value !== null ? t.turnover.basis + " ÷ " + (t.turnover.avg ? "average total assets" : "total assets") + " · " + per : "Needs annual sales and total assets");
  cell("Price-to-book", xx(t.pb.value), t.pb.basis === "price" ? "Price ÷ book value per share" : t.pb.basis === "cap" ? "Market cap ÷ net worth" : "Needs a price and book value");
  return box;
}
function balTable(m) {
  const wrap = el("div", "res-wrap"); wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", "Balance Sheet, scroll sideways for earlier periods");
  const t = el("table", "fintab"), hr = el("tr"); hr.appendChild(el("th", null, ""));
  for (const x of m.p) { const th = el("th", null, x); th.scope = "col"; hr.appendChild(th); }
  const th0 = el("thead"); th0.appendChild(hr); t.appendChild(th0);
  const tb = el("tbody");
  const line = (k, v, cls) => {
    const tr = el("tr", cls || ""), lh = el("th", null, k); lh.scope = "row"; tr.appendChild(lh);
    const whole = v.some(x => x !== null && Math.abs(x) >= 100);
    for (const x of v) tr.appendChild(el("td", x !== null && x < 0 ? "neg" : "", resCell(k, x, whole)));
    tb.appendChild(tr);
  };
  const group = (title, rows, empty) => {
    const tr = el("tr", "grp"), th = el("th", null, title); th.scope = "row"; tr.appendChild(th);   /* only the first column wide, so it stays put when a narrow screen scrolls the sheet sideways */
    for (let i = 0; i < m.p.length; i++) tr.appendChild(el("td")); tb.appendChild(tr);
    if (!rows.length) { const e = el("tr", "sm"), eh = el("th", null, empty); eh.colSpan = m.p.length + 1; e.appendChild(eh); tb.appendChild(e); return; }
    for (const r of rows) { line(r.k, r.v, /^Total /.test(r.k) ? "tot" : ""); for (const x of r.sub) line(x.k, x.v, "sub"); }
  };
  group("Equity & Liabilities", m.liab, "Liabilities are not stored for this stock yet.");
  group("Assets", m.asset, "Assets are added when this stock's profile is next read from Screener.");
  t.appendChild(tb); wrap.appendChild(t);
  return wrap;
}
function balWc(m) {
  const w = m.wc;
  if (w.state !== "ok") return el("p", "mut hist-note", "Cash, receivables, inventories, payables and borrowing breakdowns are read from Screener for stocks on a watchlist; Net Debt, Cash + Investments and the days figures appear once they are stored.");
  const { box, cell } = snapGrid("Working capital and liquidity", "bs-wc"), days = v => v === null ? "—" : nf0.format(v) + " days";
  cell("Net debt", crSigned(w.netDebt), w.netDebt !== null ? "Borrowings − cash & equivalents · " + m.period : "Needs borrowings and cash");
  cell("Cash + investments", pctOf(w.cashInvPct, 1), w.cashInvPct !== null ? "of market cap · cash & equivalents + investments" : "Needs cash, investments and market cap");
  cell("Receivable days", days(w.recDays), (w.recAvg ? "Average trade receivables" : "Trade receivables") + " ÷ sales × 365");
  cell("Inventory days", days(w.invDays), (w.invAvg ? "Average inventories" : "Inventories") + " ÷ " + w.costBasis + " × 365");
  cell("Payable days", days(w.payDays), (w.payAvg ? "Average trade payables" : "Trade payables") + " ÷ " + w.costBasis + " × 365");
  return box;
}
function drawBalance(holder, m, fin) {
  if (!m) { holder.appendChild(el("p", "mut bal-empty", "The balance sheet for this stock has not been read from Screener yet. It is added on a schedule.")); return; }
  holder.appendChild(balTiles(m));
  const wrap = balTable(m); holder.appendChild(wrap);
  holder.appendChild(balWc(m));
  holder.appendChild(el("p", "mut hist-note", "Annual balance sheet, ₹ crore, as Screener shows it" + (fin.profile_fetched_at ? " · read " + dayOf(fin.profile_fetched_at) : "") + ". Banks and lenders show Deposits and Borrowing; other companies show Borrowings. The snapshot and the working-capital figures are worked out on this page from the stored sheet · information only."));
  requestAnimationFrame(() => { wrap.scrollLeft = wrap.scrollWidth; });
}
function resPanel(fin, st) {
  /* Quarterly and Annual appear when the stock has them; Balance Sheet is always offered beside them and says so plainly when the profile has not been read yet */
  const qa = [["Quarterly", resRows(fin && fin.quarterly)], ["Annual", resRows(fin && fin.annual)]].filter(x => x[1]);
  const bm = FX.balanceSheet(fin, { ltp: st ? num(st.ltp) : null, cap: st ? num(st.market_cap_cr) : null }), bal = bm.state === "ok" ? bm : null;
  if (!qa.length && !bal) return null;
  const blocks = [...qa, ["Balance Sheet", bal]];
  const [p, b] = panel("Results", "₹ crore, as Screener shows them" + (fin.fetched_at ? " · updated " + dayOf(fin.fetched_at) : ""));
  const holder = el("div"), chips = el("div", "chips rngs"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Results period");
  let cur = blocks.some(x => x[0] === S.period) ? S.period : blocks.find(x => x[1])[0];
  const draw = () => {
    for (const c of chips.children) c.setAttribute("aria-pressed", String(c.dataset.r === cur));
    clear(holder);
    const blk = blocks.find(x => x[0] === cur)[1];
    if (cur === "Balance Sheet") { drawBalance(holder, blk, fin); return; }
    const { p: periods, keys, rows } = blk;
    const wrap = el("div", "res-wrap"); wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", cur + " results, scroll sideways for earlier periods");
    const t = el("table", "fintab"), hr = el("tr"); hr.appendChild(el("th", null, ""));
    for (const x of periods) { const th = el("th", null, x); th.scope = "col"; hr.appendChild(th); }
    const th0 = el("thead"); th0.appendChild(hr); t.appendChild(th0);
    const tb = el("tbody");
    for (const k of keys) {
      const tr = el("tr", /%$/.test(k) || /^EPS/.test(k) ? "sm" : ""), lh = el("th", null, k); lh.scope = "row";
      if (k === "Net margin %") lh.title = "Net Profit divided by " + (rows.Sales ? "Sales" : "Revenue");
      tr.appendChild(lh);
      const whole = rows[k].some(v => v !== null && Math.abs(v) >= 100);
      for (const v of rows[k]) tr.appendChild(el("td", v !== null && v < 0 ? "neg" : "", resCell(k, v, whole)));
      tb.appendChild(tr);
    }
    t.appendChild(tb); wrap.appendChild(t); holder.appendChild(wrap);
    requestAnimationFrame(() => { wrap.scrollLeft = wrap.scrollWidth; });
  };
  if (blocks.length > 1) for (const [k] of blocks) {
    const c = el("button", "chip", k); c.type = "button"; c.dataset.r = k; c.addEventListener("click", () => { cur = S.period = k; draw(); }); chips.appendChild(c);
  }
  if (blocks.length > 1) b.appendChild(chips);
  b.appendChild(holder); draw(); return p;
}
/* ---------- Money Trail and Ownership: figures Screener shows besides the results, stored by the workers (sql/watchlist_profile.sql) ----------
   Amounts are rupees crore as Screener prints them; shareholding is per cent of shares; shareholders are a whole number. Until a stock's profile has
   been read each panel says so. Nothing here is scored or compared with anything: the figure, its period, and at most one plain ratio. */
const crCell = (v, whole) => v === null ? "—" : (v < 0 ? "−" : "") + (whole ? nf0 : nf2).format(Math.abs(v));
/* as in the Results table: a row shows whole crores once any of its figures reaches 100, otherwise two decimals */
const crRow = vals => { const whole = vals.some(v => v !== null && Math.abs(v) >= 100); return v => crCell(v, whole); };
const within = (v, lo, hi) => v !== null && v >= lo && v <= hi ? v : null;
const timesOf = v => v === null ? "—" : nf2.format(v) + "×";
function profNone(title, sub, text) { const [p, b] = panel(title, sub); b.appendChild(el("p", "mut", text)); return p; }
function profTable(label, periods, lines) {
  const wrap = el("div", "pt-wrap"); wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", label + ", scroll sideways for earlier periods");
  const t = el("table", "ptab"), hr = el("tr"); hr.appendChild(el("th", null, ""));
  for (const x of periods) { const th = el("th", null, x); th.scope = "col"; hr.appendChild(th); }
  const th0 = el("thead"); th0.appendChild(hr); t.appendChild(th0);
  const tb = el("tbody");
  for (const [k, vals, fmtCell, cls] of lines) {
    const tr = el("tr", cls || ""), lh = el("th", null, k); lh.scope = "row"; tr.appendChild(lh);
    for (const v of vals) tr.appendChild(el("td", v !== null && v < 0 ? "neg" : "", fmtCell(v)));
    tb.appendChild(tr);
  }
  t.appendChild(tb); wrap.appendChild(t);
  requestAnimationFrame(() => { wrap.scrollLeft = wrap.scrollWidth; });
  return wrap;
}
function moneyPanel(d) {
  const title = "Money Trail", pf = d && d.fin ? d.fin : null;
  const fu = pf ? FX.funding(pf.balance) : { state: "none" }, ca = pf ? FX.cashTrail(pf.cashflow, pf.annual) : { state: "none" };
  const sub = "₹ crore, as Screener shows them" + (pf && pf.profile_fetched_at ? " · updated " + dayOf(pf.profile_fetched_at) : "");
  if (!d) return profNone(title, "", "Loading…");
  if (fu.state !== "ok" && ca.state !== "ok") return profNone(title, "", "The balance sheet and cash flow for this stock have not been read from Screener yet. They are added on a schedule.");
  const [p, b] = panel(title, sub);
  const cells = (grid, list) => { for (const [k, v, subtext, cls] of list) { const x = el("div"), dd = el("dd", cls || "", v); if (subtext) dd.appendChild(el("span", "xs-sub", subtext)); x.append(el("dt", null, k), dd); grid.appendChild(x); } };
  const amt = v => v === null ? "—" : crAmt(v), tone2 = v => v !== null && v < 0 ? "neg" : "";
  if (fu.state === "ok") {
    const sec = el("div", "mt-sec"), l = fu.latest;
    sec.appendChild(el("h3", null, fu.bank ? "Deposits and borrowing · " + fu.period : "Debt and equity · " + fu.period));
    const g = el("dl", "mt-grid");
    cells(g, fu.bank
      ? [["Deposits", amt(l.deposits), ""], ["Borrowing", amt(l.borrowings), ""], ["Equity capital + reserves", amt(l.worth), ""]]
      : [["Borrowings", amt(l.borrowings), ""], ["Equity capital + reserves", amt(l.worth), ""],
         ["Debt to equity", fu.deState === "ok" ? timesOf(l.de) : fu.deState === "nm" ? "n.m." : "—", fu.deState === "nm" ? "Equity capital + reserves is not positive" : "Borrowings ÷ (equity capital + reserves)"]]);
    sec.appendChild(g);
    const col = f => { const vals = fu.rows.map(f); return [vals, crRow(vals)]; };
    sec.appendChild(profTable("Balance sheet lines", fu.rows.map(r => r.period), [
      ["Equity capital + reserves", ...col(r => r.worth)],
      ...(fu.bank ? [["Deposits", ...col(r => r.deposits)], ["Borrowing", ...col(r => r.borrowings)]]
                  : [["Borrowings", ...col(r => r.borrowings)], ["Debt to equity", fu.rows.map(r => r.de), timesOf, "sm"]]),
      ["Total liabilities", ...col(r => r.liabilities)]]));
    b.appendChild(sec);
  }
  if (ca.state === "ok") {
    const sec = el("div", "mt-sec"), l = ca.latest;
    sec.appendChild(el("h3", null, "Cash flow · year to " + ca.period));
    const g = el("dl", "mt-grid");
    cells(g, [["Operating", amt(l.operating), "", tone2(l.operating)], ["Investing", amt(l.investing), "", tone2(l.investing)], ["Financing", amt(l.financing), "", tone2(l.financing)],
      ["Net cash flow", amt(l.net), "", tone2(l.net)], ["Net profit, same year", l.pat === null ? "—" : amt(l.pat), l.pat === null ? "Not in the stored annual results" : "Annual results"],
      ["Operating cash flow ÷ net profit", ca.ratioState === "ok" ? timesOf(l.ratio) : ca.ratioState === "nm" ? "n.m." : "—",
       ca.ratioState === "nm" ? "Shown only when both are positive" : ca.ratioState === "na" ? "Needs the same year's net profit" : "Same year"]]);
    sec.appendChild(g);
    const col = f => { const vals = ca.rows.map(f); return [vals, crRow(vals)]; };
    sec.appendChild(profTable("Cash flow lines", ca.rows.map(r => r.period), [
      ["Operating", ...col(r => r.operating)], ["Investing", ...col(r => r.investing)], ["Financing", ...col(r => r.financing)],
      ["Net cash flow", ...col(r => r.net)], ["Operating ÷ net profit", ca.rows.map(r => r.ratio), timesOf, "sm"]]));
    b.appendChild(sec);
  }
  return p;
}
const OWN_TONES = { Promoters: "t1", FIIs: "t2", DIIs: "t3", Government: "t4", Public: "t5" };
function ownerPanel(d) {
  const title = "Ownership", pf = d && d.fin ? d.fin : null, ow = pf ? FX.ownership(pf.shareholding) : { state: "none" };
  if (!d) return profNone(title, "", "Loading…");
  if (ow.state !== "ok") return profNone(title, "", "The shareholding pattern for this stock has not been read from Screener yet. It is added on a schedule.");
  const [p, b] = panel(title, "Shareholding pattern · % of shares" + (pf.profile_fetched_at ? " · updated " + dayOf(pf.profile_fetched_at) : ""));
  const top = el("div", "ow-top");
  /* "As at": a shareholding column is dated as Screener prints it, which is not always a quarter end (an "Oct 2026" column) */
  top.appendChild(el("div", "ow-when", "As at " + ow.period));
  const bar = el("div", "ow-bar"); bar.setAttribute("role", "img");
  bar.setAttribute("aria-label", "Shareholding at " + ow.period + ": " + ow.parts.map(x => x.k + " " + nf2.format(x.pct) + "%").join(", "));
  const base = Math.max(100, ow.total);
  for (const x of ow.parts) { const seg = el("span", "ow-seg " + OWN_TONES[x.k]); seg.style.width = (x.pct / base * 100).toFixed(3) + "%"; bar.appendChild(seg); }
  top.appendChild(bar);
  const legend = el("ul", "ow-key");
  for (const x of ow.parts) {
    const li = el("li"); li.append(el("i", "ow-sw " + OWN_TONES[x.k]), el("span", null, x.k), el("b", null, nf2.format(x.pct) + "%"));
    const chg = el("span", "ow-chg"), qd = deltaBadge("QoQ", x.qoq), yd = deltaBadge("YoY", x.yoy);
    if (qd) chg.appendChild(qd);
    if (yd) chg.appendChild(yd);
    if (chg.childNodes.length) li.appendChild(chg);
    legend.appendChild(li);
  }
  top.appendChild(legend);
  if (ow.parts.some(x => x.qoq || x.yoy)) top.appendChild(el("p", "mut ow-sub", "QoQ and YoY are changes in percentage points against the previous quarter and the same quarter a year earlier, shown where the table below has that column. The dot shows direction only: green higher, terracotta lower."));
  if (ow.holders !== null) top.appendChild(el("div", "ow-holders", "No. of shareholders " + nf0.format(ow.holders)));
  if (Math.abs(ow.total - 100) > 1) top.appendChild(el("p", "mut", "The figures Screener prints add up to " + nf2.format(ow.total) + "%."));
  b.appendChild(top);
  const blocks = [["Quarterly", ow.q], ["Yearly", ow.y]].filter(x => x[1]);
  const holder = el("div"), chips = el("div", "chips rngs"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Shareholding period");
  let cur = blocks.some(x => x[0] === S.ownView) ? S.ownView : blocks[0][0];
  const draw = () => {
    for (const c of chips.children) c.setAttribute("aria-pressed", String(c.dataset.r === cur));
    clear(holder);
    const blk = blocks.find(x => x[0] === cur)[1], lines = [];
    for (const k of FX.HOLD_PARTS.concat(FX.HOLDERS)) if (blk.r[k]) lines.push([k, blk.r[k], k === FX.HOLDERS ? (v => v === null ? "—" : nf0.format(Math.round(v))) : (v => v === null ? "—" : nf2.format(v) + "%"), k === FX.HOLDERS ? "sm" : ""]);
    holder.appendChild(profTable(cur + " shareholding", blk.p, lines));
  };
  if (blocks.length > 1) for (const [k] of blocks) {
    const c = el("button", "chip", k); c.type = "button"; c.dataset.r = k; c.addEventListener("click", () => { cur = S.ownView = k; draw(); }); chips.appendChild(c);
  }
  if (blocks.length > 1) b.appendChild(chips);
  b.appendChild(holder); draw();
  b.appendChild(namedHoldersEl(ow.named, ow.period));
  b.appendChild(blockDealsEl(d, ow.named));
  return p;
}
/* a change in percentage points as a small badge: "QoQ +0.50 pp"; the thin edge shows the direction only. No badge when there is nothing to compare with. */
function deltaBadge(tag, c) {
  if (!c || typeof c.d !== "number" || !isFinite(c.d)) return null;
  const z = Math.abs(c.d) < 0.005, sgn = z ? "" : c.d > 0 ? "+" : "−";
  const e = el("span", z ? "ow-d" : c.d > 0 ? "ow-d up" : "ow-d down", tag + " " + sgn + nf2.format(Math.abs(c.d)) + " pp");
  e.title = "Against " + c.label + " (" + nf2.format(c.base) + "%)";
  return e;
}
/* the named holders the workers read from Screener's expandable rows, grouped as Screener groups them: a closed drawer so the panel stays short.
   Shares are as at the holders' own period, which can be older than the table's if the next read has not happened yet. */
function namedHoldersEl(nh, period) {
  const dr = el("details", "ow-sec"), sm = el("summary", null, "Named Holders (≥ 1%)");
  dr.appendChild(sm);
  if (!nh) { dr.appendChild(el("p", "mut ow-sub", "The named holders for this stock have not been read from Screener yet. They are added on a schedule.")); return dr; }
  dr.appendChild(el("p", "ow-sub", "As at " + nh.p + (nh.q ? " · change in percentage points against " + nh.q : "") + (nh.at ? " · read " + dayOf(nh.at) : "") +
    ". Foreign institutions, domestic institutions and the public are listed from 1% upward; promoters and government holders are listed whatever their share. Up to " + FX.NAMED_MAX + " are kept in each group."));
  if (nh.missing) { dr.appendChild(el("p", "mut", "Screener lists no named holders for this stock.")); return dr; }
  if (!nh.total) { dr.appendChild(el("p", "mut", "Screener names no holder at or above 1% for this period.")); return dr; }
  for (const g of nh.groups) {
    const box = el("div", "ow-grp"), ul = el("ul", "ow-rows");
    box.appendChild(el("h4", null, g.k));
    for (const r of g.rows) {
      const li = el("li"); li.append(el("span", "ow-nm", r.name), el("span", "ow-pc", nf2.format(r.pct) + "%"));
      const bd = r.d === null ? null : deltaBadge("QoQ", { d: r.d, base: r.base, label: nh.q || "the previous quarter" });
      if (bd) li.appendChild(bd);
      ul.appendChild(li);
    }
    box.appendChild(ul); dr.appendChild(box);
  }
  return dr;
}
/* Institutional Block Deals & Anchor Investors: the stock's own block deals in the last 90 days, each side totalled apart; a client whose name is identical to
   a named holder is marked with that holder's group and share. Anchor books are not stored per stock, so none are listed. */
const OWN_BLK_DAYS = 90;
function blockDealsEl(d, nh) {
  const sec = el("div", "ow-sec");
  sec.appendChild(el("h3", "ow-sech", "Institutional Block Deals & Anchor Investors"));
  const bw = Array.isArray(d.blocks) ? FX.blockWindow(d.blocks, Date.now(), OWN_BLK_DAYS, nh) : null;
  if (!bw) { sec.appendChild(el("p", "mut ow-sub", "Block deals are not available right now.")); }
  else if (!bw.total) { sec.appendChild(el("p", "mut", "No block deals stored for this stock in the last " + OWN_BLK_DAYS + " days. NSE reports them after the close.")); }
  else {
    const sum = el("div", "blk-sum");
    for (const [k, t] of [["BUY", "Buy side"], ["SELL", "Sell side"]]) {
      const o = bw.sums[k], box = el("div");
      box.append(el("div", "k", t), el("div", "v", o.n && o.blank < o.n ? worth(o.v) : "—"), el("div", "mut", (o.n ? o.n + (o.n === 1 ? " deal" : " deals") + " · " + shares(o.q) + " shares" : "No deals") + (o.blank && o.n ? " · " + o.blank + " without a price" : "")));
      sum.appendChild(box);
    }
    sec.appendChild(sum);
    const ul = el("ul", "ow-blk-list"), SHOW = 8;
    for (const x of bw.deals.slice(0, SHOW)) {
      const li = el("li"); li.append(el("span", "ow-dt", dayOf(x.day.toString().replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3"))), el("span", "ow-nm", x.client || "Client not named"),
        el("span", "ow-pc", (x.side === "BUY" ? "Buy " : "Sell ") + (x.val !== null ? worth(x.val) : shares(x.qty) + " shares")));
      const ms = [shares(x.qty) + " shares" + (x.px !== null ? " at ₹ " + nf2.format(x.px) : "")];
      if (x.match) ms.push("also a named " + x.match.group + " holder at " + nf2.format(x.match.pct) + "%");
      li.appendChild(el("span", "ow-ms", ms.join(" · ")));
      ul.appendChild(li);
    }
    sec.appendChild(ul);
    if (bw.total > SHOW) sec.appendChild(el("p", "mut ow-sub", "Showing the latest " + SHOW + " of " + bw.total + " deals. All of them are in the Catalysts feed at the bottom of this page."));
    if (d.blocksCapped) sec.appendChild(el("p", "mut ow-sub", "Only the latest " + BLK_FETCH + " entries for this stock are loaded, so the last " + OWN_BLK_DAYS + " days may be incomplete."));
  }
  sec.appendChild(el("p", "mut ow-sub", "Buy and sell are totalled separately because a trade may be listed for both its buyer and its seller. A client is matched to a named holder only when the two names are identical. Anchor investor books are not stored for individual stocks, so none are listed here."));
  return sec;
}
/* ---------- What changed: plain facts worked out from the stored data already on the page ---------- */
/* The rules live in watchlist_facts.js (the builder places that file ahead of this script). This part only hands it checked figures:
   a value that is not a number, a date that is not a date or a list that is the wrong length is left out, never repaired. */
const FX = WLFacts;
const SIG_COLS = "ticker,session_on,volume,avg_volume_20,delivery_pct,avg_delivery_20", SIG_REFRESH = 15 * 60e3;
/* optional read-only database view with the end-of-day volume and delivery of each stock against its own 20-session average; until it exists the overview simply shows no such fact */
const fetchSignals = f => call("GET", "/rest/v1/watchlist_signals" + qs({ select: SIG_COLS, ticker: f, limit: 1000 })).catch(() => null);
function setSignals(rows) {
  const sig = r => [...r].map(([t, x]) => [t, x.day, x.v, x.avgV, x.p, x.avgP].join(":")).join(",");
  const before = sig(S.sig);
  S.sigAt = Date.now(); S.sig = new Map();
  if (Array.isArray(rows)) for (const r of rows) { if (!r || typeof r.ticker !== "string") continue; const x = FX.summaryFromView(r); if (x) S.sig.set(r.ticker, x); }
  return sig(S.sig) !== before;
}
function quoteOf(s) {
  const ltp = s ? nn(s.ltp) : null;
  return ltp === null ? null : { ltp, open: nn(s.day_open), prev: nn(s.prev_close), hi: nn(s.w52_high), lo: nn(s.w52_low), asof: typeof s.quote_asof === "string" ? s.quote_asof : "", label: stamp(s) };
}
function finInput(fin) {
  const q = fin && typeof fin === "object" ? fin.quarterly : null;
  if (!q || typeof q !== "object") return { state: "none" };
  const asof = typeof fin.fetched_at === "string" ? fin.fetched_at : "", rr = resRows(q);
  if (rr) return { state: "ok", asof, p: rr.p.map(x => typeof x === "string" ? x : ""), rows: rr.rows };
  return Array.isArray(q.p) && q.p.length && q.r && typeof q.r === "object" && Object.keys(q.r).length ? { state: "unsupported", asof } : { state: "none" };
}
/* the stored closes in date order, with the stored all-time high and low beside them */
function seriesInput(h) {
  const c = h && h.closes, d = c && c.d, p = c && c.c;
  if (!Array.isArray(d) || !Array.isArray(p) || d.length !== p.length) return null;
  /* an index or commodity also stores each day's high and low beside its close ("h" and "l", level with "d" and "c"); they are kept only when both are there and the right length */
  const hi = Array.isArray(c.h) && c.h.length === d.length ? c.h : null, lo = Array.isArray(c.l) && c.l.length === d.length ? c.l : null;
  const days = [], px = [], hh = [], ll = [];
  for (let i = 0; i < d.length; i++) {
    const x = nn(p[i]);
    if (x !== null && x > 0 && Number.isInteger(d[i]) && (!days.length || d[i] > days[days.length - 1])) { days.push(d[i]); px.push(x); if (hi && lo) { hh.push(nn(hi[i])); ll.push(nn(lo[i])); } }
  }
  const out = { d: days, px, ath: nn(h.ath), atl: nn(h.atl) };
  if (hi && lo) { out.h = hh; out.l = ll; }
  return out;
}
const filingsOf = list => (Array.isArray(list) ? list : []).filter(a => a && typeof a === "object" && annTopic(a) === "results")
  .map(a => ({ iso: a.published_at, title: a.title, href: a.pdf_url ? safePdf(a.pdf_url) : "", nse: annIsNse(a) }));
function factCtx(t, d) {
  const rows = d ? actRows(d.act) : null;
  const ctx = { now: Date.now(), quote: quoteOf(S.stocks.get(t)), blockDays: BLK_CUE_DAYS, filings: filingsOf(d ? d.anns : annsOf(t)), activity: (rows && FX.summary(rows)) || S.sig.get(t) || null };
  if (d) { ctx.fin = finInput(d.fin); ctx.series = seriesInput(d.hist); ctx.blocks = d.blocks; }
  return ctx;
}
/* the overview card: at most two facts from what the overview already holds; the block-deal cue keeps its own line, and a results filing is not said twice when it is the card's own line */
function cardFacts(t, line) {
  const own = line ? String(line.text).replace(/\s+/g, " ").trim().slice(0, 160) : "";
  return FX.pick(FX.build(factCtx(t, null), { skip: ["blocks"] }).filter(f => !(f.id === "resnew" && f.lines[0] === own)), FX.K.CARD_MAX);
}
/* One What changed card: the figure that moved, large, with the direction it points as a thin left edge (deep green higher, terracotta lower, a hairline for a range
   or a deal); one plain context line; and the source and its date as a pill. The edge is direction only, never a verdict. Results and block deals keep their
   full figures in a closed "Figures and bases" drawer so the card itself stays short. */
function factCard(f) {
  const hero = f.hero && typeof f.hero === "object" ? f.hero : { v: "—", k: "", tone: "flat" };
  const li = el("li", "fc fc-" + (hero.tone === "up" || hero.tone === "down" ? hero.tone : "flat"));
  li.dataset.f = f.id; li.dataset.head = f.head;
  const top = el("div", "fc-hero");
  top.append(el("span", "fc-v", hero.v), el("span", "fc-k", hero.k));
  if (f.badge) top.appendChild(el("span", "fact-new", f.badge));
  li.appendChild(top);
  li.appendChild(el("p", "fc-ctx", f.ctx || f.head));
  if ((f.id === "results" || f.id === "blocks") && f.lines.length) {
    const dr = el("details", "fc-more"); dr.appendChild(el("summary", null, f.id === "blocks" ? "Both sides" : "Figures and bases"));
    for (const l of f.lines) dr.appendChild(el("div", "fact-l", l));
    if (f.note && (f.id === "blocks" || f.lines.some(l => l.includes("n.m.")))) dr.appendChild(el("div", "fact-note", f.note));
    li.appendChild(dr);
  }
  const src = el("div", "fc-src"), href = f.src && f.src.href ? safeHttps(f.src.href) : "";
  src.appendChild(el("span", "fc-pill", f.src ? f.src.text : ""));
  if (href) src.appendChild(link("Open filing", href));
  li.appendChild(src);
  return li;
}
function factsPanel(t, d) {
  const [p, b] = panel("What changed", "Stored data · information only");
  if (!d) { b.appendChild(el("p", "mut", "Loading…")); return p; }
  const list = FX.pick(FX.build(factCtx(t, d)), FX.K.COMPANY_MAX), K = FX.K;
  if (list.length) { const wrap = el("div", "fc-wrap"), ul = el("ul", "fc-grid"); for (const f of list) ul.appendChild(factCard(f)); wrap.appendChild(ul); b.appendChild(wrap); }
  else b.appendChild(el("p", "mut", "No fact met its rule on the data held for this stock."));
  b.appendChild(el("p", "mut hist-note", "A card appears for the latest quarter's results, a results filing in the last " + K.RESULT_DAYS + " days, a day move of " + K.MOVE_PCT + "% or more, a price within " + K.NEAR_PCT +
    "% of its 52-week high or low or at its highest or lowest stored close, end-of-day volume " + K.VOL_TIMES + " times or more or delivery " + K.DELIV_POINTS + " percentage points or more above the average of the previous " + K.WINDOW +
    " sessions, and block deals in the last " + BLK_CUE_DAYS + " days. Up to " + K.COMPANY_MAX + " are shown. The left edge shows direction only: deep green is higher, terracotta is lower, grey is a range or a deal. It is not a verdict." +
    (d.failed ? " Some stored data could not be loaded, so this list may be incomplete." : "")));
  return p;
}
function rangeEl(title, lo, hi, cur, quiet, stock) {
  lo = num(lo); hi = num(hi); cur = num(cur);
  const fmt = v => stock ? pxText(stock, v) : "₹ " + price(v);
  const box = el("div", "range"), ok = lo !== null && hi !== null && hi > lo;
  const rl = el("div", "rl"); rl.append(el("span", null, title), el("span", null, ok && cur !== null && !quiet ? "Now " + fmt(cur) : ""));
  const tr = el("div", "track"); tr.setAttribute("role", "img"); tr.setAttribute("aria-label", ok ? title + ": low " + price(lo) + ", high " + price(hi) + (cur !== null ? ", price " + price(cur) : "") : title + " not available");
  if (ok && cur !== null) { const m = el("i"); m.style.left = "calc(" + Math.max(0, Math.min(100, (cur - lo) / (hi - lo) * 100)).toFixed(1) + "% - 1px)"; tr.appendChild(m); }
  const rv = el("div", "rv"); rv.append(el("span", null, lo === null ? "—" : fmt(lo)), el("span", null, hi === null ? "—" : fmt(hi)));
  box.append(rl, tr, rv); return box;
}
function panel(title, sub) {
  const p = el("section", "panel"), h = el("div", "ph"); h.appendChild(el("h2", null, title)); if (sub) h.appendChild(sub instanceof Node ? sub : el("span", "sub", sub));
  const b = el("div", "pb"); p.append(h, b); return [p, b];
}
/* the short, factual topic a bullet is about: the page's own relevance rules read the headlines it cites, else the kind of source */
function briefTopic(b, srcs) {
  let kind = "";
  for (const i of b.c.slice(0, 4)) {
    const x = Number.isInteger(i) ? srcs[i] : null;
    if (!x || typeof x !== "object" || x.k === "win") continue;
    if (x.k === "px") { kind = kind || "Price history"; continue; }
    const title = typeof x.l === "string" ? x.l.slice(0, 300) : "";
    let t = x.k === "ann" ? topicOfAnn({ category: "", title, detail: "" }) : "routine";
    if (t === "routine" || t === "news") t = topicOfNews({ title, snippet: "" });
    if (t !== "routine" && t !== "news") return topicName(t);
    kind = kind || (x.k === "ann" ? "Exchange filing" : "News");
  }
  return kind || "Summary";
}
/* the newest date among what a bullet cites, from its own tags or the sources it lists */
function briefDate(b, srcs) {
  const c = [];
  if (Array.isArray(b.g)) for (const x of b.g.slice(0, 3)) if (x && typeof x === "object" && typeof x.d === "string") c.push(x.d);
  for (const i of b.c.slice(0, 4)) { const x = Number.isInteger(i) ? srcs[i] : null; if (x && typeof x === "object" && x.k !== "win" && typeof x.d === "string") c.push(x.d); }
  const ok = c.filter(v => briefDay(v)).sort();
  return ok.length ? briefDay(ok[ok.length - 1]) : "";
}
function briefCard(b, srcs) {
  const li = el("li", "bc-card"), top = el("div", "bc-top");
  top.appendChild(el("span", "bc-pill", briefTopic(b, srcs)));
  const day = briefDate(b, srcs); if (day) top.appendChild(el("span", "bc-date", day));
  li.append(top, el("p", "bc-body", b.t.slice(0, 700)));
  const tags = tagsOf(b, srcs);
  if (tags.length) {
    const foot = el("div", "bc-foot");
    for (const t of tags) {
      const text = tagText(t) || "Source";
      if (t.url) { const a = link(text, t.url, "bc-src"); a.setAttribute("aria-label", "Source: " + text + " (opens in a new tab)"); foot.appendChild(a); }
      else foot.appendChild(el("span", "bc-src", text));
    }
    li.appendChild(foot);
  }
  return li;
}
function briefEl(brief, bench) {
  const box = el("div", "brief");
  const srcs = brief && Array.isArray(brief.sources_json) ? brief.sources_json : [];
  const bullets = brief && Array.isArray(brief.bullets) ? brief.bullets.filter(b => b && typeof b.t === "string" && Array.isArray(b.c)) : [];
  const win = winOf(srcs), from = win ? briefDay(win.d) : "", to = win ? briefDay(win.e) : "";
  const period = !from ? "" : win.ipo === true
    ? "Reviewed from the listing day, " + from + (to ? " to " + to : "") + ", as it listed less than 90 days ago."
    : "Reviewed over the last 90 days, " + from + (to ? " to " + to : "") + ".";
  if (!brief || brief.catalyst_tag === "No Update" || !bullets.length) {
    box.appendChild(el("p", "mut", !brief && bench ? "No brief has been written for this instrument yet. Briefs are written for the instruments on a watchlist, by a later sync run."
      : !brief ? "No 90-day brief has been written for this stock yet. It is added by a later sync run."
      : !from ? "No filings or headlines in the last 3 months, so there is nothing to summarise."
      : win.ipo === true ? "No filings or headlines since the listing on " + from + ", so there is nothing to summarise."
      : "No filings or headlines in the last 3 months (since " + from + "), so there is nothing to summarise."));
    return box;
  }
  if (period) box.appendChild(el("p", "win", period));
  const ul = el("ul", "bc-grid"), used = new Set();
  for (const b of bullets) {
    for (const i of b.c) if (Number.isInteger(i) && srcs[i] && srcs[i].k !== "win") used.add(i);
    ul.appendChild(briefCard(b, srcs));
  }
  box.appendChild(ul);
  if (used.size) {
    const dr = el("details", "bc-drawer"), sl = el("div", "src");
    dr.appendChild(el("summary", null, "Sources (" + used.size + ")"));
    for (const i of [...used].sort((x, y) => x - y)) {
      const row = el("div"), u = srcs[i].u ? safeHttp(srcs[i].u) : "";
      row.appendChild(document.createTextNode("[" + (i + 1) + "] "));
      row.appendChild(u ? link(String(srcs[i].l || "Source"), u) : document.createTextNode(String(srcs[i].l || "Source")));
      row.appendChild(document.createTextNode(srcs[i].d ? " · " + srcs[i].d : "")); sl.appendChild(row);
    }
    dr.appendChild(sl); box.appendChild(dr);
  }
  box.appendChild(el("p", "ai-note", bench ? "A short summary of the cited headlines and price history only. Prices are in the unit shown on this page. Open the source before you rely on it."
    : "A short summary of the cited filings, headlines and price history only. Amounts are in rupees crore. Open the source before you rely on it."));
  return box;
}

/* ---------- Executive Snapshot: the figures grid and four factual cards at the top of the company view ---------- */
/* Everything here is a stored figure or a plain sum or mean of stored figures (see dma, latestResults, avgVolume and delivery in watchlist_facts.js).
   A figure that cannot be worked out from what is stored shows a dash and says why; nothing is estimated and nothing is graded. */
const rupee = v => (v < 0 ? "−" : "") + "₹ " + nf2.format(Math.abs(v));
const crAmt = v => (v < 0 ? "−" : "") + "₹ " + (Math.abs(v) >= 100 ? nf0 : nf2).format(Math.abs(v)) + " Cr";
const basisText = x => x ? (x.basis === "ttm" ? "TTM to " : "Quarter ended ") + x.period : "";
const BSE_ONLY_NOTE = "NSE daily file only, so not shown for BSE-only listings";
function xsCard(title, sub) {
  const c = el("section", "xs-card"); c.appendChild(el("h3", null, title)); if (sub) c.appendChild(el("p", "xs-q", sub));
  return c;
}
function xsRow(dl, k, ...nodes) {
  const x = el("div"), dd = el("dd"); x.appendChild(el("dt", null, k)); dd.append(...nodes); x.appendChild(dd); dl.appendChild(x);
}
const xsMut = text => el("div", "mut", text);
const xsGo = (label, key) => { const b = el("button", "xs-go", label); b.type = "button"; b.addEventListener("click", () => coJump(key)); return b; };
function cmpEl(tag, c) {
  const w = el("span"); w.append(document.createTextNode(tag + " "), el("span", c.tone || "", c.main)); return w;
}
/* the card of the newest quarter: sales and net profit with year-on-year and quarter-on-quarter changes, from the same stored quarters as the Results table */
function xsResults(d, hasResults) {
  const g = d ? FX.glance(finInput(d.fin)) : { state: "none" }, c = xsCard("Latest Results", g.state === "ok" ? "Quarter ended " + g.period : "");
  if (!d) { c.appendChild(xsMut("Loading…")); return c; }
  if (g.state !== "ok") { c.appendChild(xsMut(g.state === "unsupported" ? "The results layout is not supported yet." : "No quarterly results stored yet.")); return c; }
  const t = FX.glanceText({ status: "reported", g, refLabel: "" }), dl = el("dl");
  for (const m of [t.top, t.np]) {
    const cmp = el("div", "mut"); cmp.append(cmpEl("YoY", m.yoy), document.createTextNode(" · "), cmpEl("QoQ", m.qoq));
    xsRow(dl, m.label, el("b", m.neg ? "neg" : "", m.value), cmp);
  }
  c.appendChild(dl);
  if (hasResults) { const r = el("div", "xs-go-row"); r.appendChild(xsGo("Open Results", "results")); c.appendChild(r); }
  return c;
}
/* the last end-of-day session: volume, turnover in crores and delivery against the previous 20 sessions' average */
function xsTrading(s, d, rows) {
  const last = rows ? rows[rows.length - 1] : null, c = xsCard("Trading & Delivery", last ? "End of day · " + dayText(last.date) : "End of day");
  if (!d) { c.appendChild(xsMut("Loading…")); return c; }
  if (!last) {
    c.appendChild(xsMut(s.exchange === "BSE" ? BSE_ONLY_NOTE + "." : "Appears once the NSE daily file has been loaded for this stock."));
  } else {
    const dv = FX.delivery(rows), dl = el("dl");
    xsRow(dl, "Volume", el("b", null, last.v === null ? "—" : shares(last.v)), document.createTextNode(last.v === null ? "" : " shares"));
    xsRow(dl, "Turnover", el("b", null, worth(last.t)));
    xsRow(dl, "Delivery", el("b", null, pctOf(last.p)), xsMut(dv && dv.avgP !== null ? "Average of the previous " + dv.sessions + " sessions " + pctOf(dv.avgP) : "20-session average not available"));
    c.appendChild(dl);
  }
  const r = el("div", "xs-go-row"); r.appendChild(xsGo("Open Trading", "trading")); c.appendChild(r);
  return c;
}
/* important items in the last 90 days, from what the Catalysts feed holds, and the newest of them */
function xsCatalysts(d) {
  const c = xsCard("90-Day Catalysts", "Last 90 days");
  if (!d) { c.appendChild(xsMut("Loading…")); return c; }
  const now = Date.now(), cut = now - 90 * DAY, horizon = catHorizon(d), from = Math.max(cut, horizon);
  const items = catItems(d).filter(x => x.kind === "blk" ? x.at >= cut : x.at >= from), imp = items.filter(x => x.imp), newest = imp[0] || null, dl = el("dl");
  xsRow(dl, "Important", el("b", null, nf0.format(imp.length)), document.createTextNode(imp.length === 1 ? " item" : " items"), xsMut(nf0.format(items.length - imp.length) + " routine"));
  xsRow(dl, "Newest important", newest
    ? document.createTextNode((newest.kind === "blk" ? newest.chip : newest.tag + " · " + newest.chip) + " · " + (newest.kind === "blk" ? dayText(newest.day) : dayOf(newest.iso)))
    : document.createTextNode("None in this period"));
  c.appendChild(dl);
  if (horizon > cut) c.appendChild(xsMut("Filings and headlines are loaded back to " + dayOf(new Date(horizon).toISOString()) + ". Open Catalysts and choose Show older for more."));
  const r = el("div", "xs-go-row"); r.appendChild(xsGo("Open Catalysts", "catalysts")); c.appendChild(r);
  return c;
}
/* block deals as NSE lists them in the last 7 and 30 days, on this stock */
function xsBlocksTeam(t, d) {
  const c = xsCard("Block Deals"), dl = el("dl");
  if (!d) { c.appendChild(xsMut("Loading…")); return c; }
  if (Array.isArray(d.blocks)) {
    const n7 = d.blocks.filter(r => r.day >= istDay(7)).length, n30 = d.blocks.filter(r => r.day >= istDay(30)).length;
    xsRow(dl, "Block deals", el("b", null, nf0.format(n7)), document.createTextNode(" in 7 days · "), el("b", null, nf0.format(n30)), document.createTextNode(" in 30 days"), xsMut("NSE entries; buy and sell lines are counted separately"));
  } else xsRow(dl, "Block deals", document.createTextNode("Not available right now"));
  c.appendChild(dl);
  const r = el("div", "xs-go-row"); r.append(xsGo("Open Catalysts", "catalysts")); c.appendChild(r);
  return c;
}
/* ---------- Snapquote strip: the day's own figures, and for a stock the indicative price band ---------- */
function snapquoteEl(s, d) {
  const bench = isBench(s), box = el("section", "snapq"), dl = el("dl", "snapq-g");
  let real = false;
  box.setAttribute("aria-label", "Snapquote");
  const cell = (k, v, sub, wide) => { const x = el("div", wide ? "wide" : ""), dd = el("dd", "", v); if (sub) dd.appendChild(el("span", "sq-sub", sub)); x.append(el("dt", null, k), dd); dl.appendChild(x); };
  const nb = v => v.replace(/ /g, "\u00a0");   // a price never breaks between the rupee sign and its digits
  const day = s.quote_asof ? dayOf(s.quote_asof) : "";
  cell("Open", pxText(s, s.day_open), day);
  cell("High", pxText(s, s.day_high), day);
  cell("Low", pxText(s, s.day_low), day);
  cell("Prev Close", pxText(s, s.prev_close));
  if (!bench) {
    /* the volume-weighted average price of the latest end-of-day session, when the NSE daily file is stored for this stock */
    const rows = d ? actRows(d.act) : null, last = rows ? rows[rows.length - 1] : null;
    /* a live Upstox quote brings the session's own VWAP and the exchange's own circuit limits; without one, the end-of-day VWAP and the widest band for the board are shown */
    const up = s.quote_source === "upstox", vw = up ? num(s.vwap) : null, lo = up ? num(s.lower_circuit) : null, hi = up ? num(s.upper_circuit) : null;
    real = lo !== null && hi !== null && lo > 0 && hi > lo;
    if (vw !== null && vw > 0) cell("VWAP", pxText(s, vw), (isLive(s) ? "Live" : "End of day") + " \u00b7 " + day);
    else cell("VWAP", last && last.w !== null ? pxText(s, last.w) : "—", last && last.w !== null ? "End of day · " + dayText(last.date) : !d ? "Loading…" : s.exchange === "BSE" ? BSE_ONLY_NOTE : "Appears once the NSE daily file is stored");
    if (real) cell("Circuit band", nb(pxText(s, lo)) + " – " + nb(pxText(s, hi)), "Set by the exchange \u00b7 " + (isLive(s) ? "live" : day), true);
    else {
      const bd = FX.band(num(s.prev_close), isSmall(s));
      cell("Indicative band", bd ? nb(pxText(s, bd.lo)) + " – " + nb(pxText(s, bd.hi)) : "—", bd ? "±" + bd.pct + "% of the previous close · " + (isSmall(s) ? "SME" : "main board") : "Needs the previous close", true);
    }
  }
  box.appendChild(dl);
  if (!bench) box.appendChild(el("p", "sq-note", real
    ? "The circuit band is the price limit the exchange has set for this stock today, taken from the live quote."
    : "The indicative band is the widest daily band for the board: 5% for an SME stock, 20% for a main-board stock. The exchange sets each stock's actual limit (it can be lower), so this is a guide, not the circuit limit."));
  return box;
}
const MARK = "Price now";
function techPanel(s, d) {
  const bench = isBench(s), [p, b] = panel("Technicals & Pivot Levels", "Stored prices · information only");
  p.id = "co-technicals";
  if (!d) { b.appendChild(el("p", "mut", "Loading…")); return p; }
  const ser = seriesInput(d.hist), avg = FX.dma(ser), rs = FX.rsi(ser), mixed = mcxQuoted(s), ltp = mixed ? null : num(s.ltp);   // a rupee MCX quote is never set against the dollar series
  const body = el("div", "tk-body"), left = el("dl", "tk-g");
  const cell = (k, v, sub) => { const x = el("div"), dd = el("dd", "", v); if (sub) dd.appendChild(el("span", "sq-sub", sub)); x.append(el("dt", null, k), dd); left.appendChild(x); };
  for (const it of avg.items) {
    const gap = it.value !== null && ltp !== null ? (ltp - it.value) / it.value * 100 : null;
    cell(it.n + " DMA", it.value !== null ? hpx(s, it.value) : "—", it.value !== null ? (gap === null ? "" : "Price is " + pctOf(Math.abs(gap), 1) + (gap >= 0 ? " above" : " below") + " it · ") + "Mean of the last " + it.n + " daily closes"
      : !ser ? "Price history not stored yet" : avg.run < 2 ? "No daily closes stored" : "Needs " + it.n + " daily closes · " + nf0.format(avg.run) + " stored");
  }
  cell("RSI (14)", rs.value !== null ? plain(rs.value, 1) : "—", rs.value !== null ? "14 daily closes to " + dayText(dayInt(rs.asof)) + " · reads 0 to 100" : !ser ? "Price history not stored yet" : "Needs 15 daily closes · " + nf0.format(rs.closes) + " stored");
  body.appendChild(left);
  /* classic pivot levels from the last COMPLETED session's high, low and close; a market that trades most of the day (a commodity) never uses its newest bar */
  const sess = FX.lastSession(s, ser, Date.now(), marketHours(), assetOf(s) === "COMMODITY"), pv = sess ? FX.pivots(sess.h, sess.l, sess.c) : null;
  const pw = el("div", "tk-piv");
  if (!pv) {
    pw.appendChild(el("p", "mut", "Pivot levels need the previous session's high, low and close. " + (bench ? "They are not stored for this instrument yet." : "For a stock they are worked out from its own quote once that session is over.")));
  } else {
    const tb = el("table", "piv"), cap = el("caption", null, "Classic pivot levels from " + dayText(dayInt(sess.day)) + (sess.src === "quote" ? ", from the last quote of that session" : "") + (mixed ? " · " + histUnit(s) : ""));
    tb.appendChild(cap);
    const hd = el("tr"); for (const h of mixed ? ["Level", "Price"] : ["Level", "Price", "From price"]) { const th = el("th", null, h); th.scope = "col"; hd.appendChild(th); }
    const th0 = el("thead"); th0.appendChild(hd); tb.appendChild(th0);
    const tbody = el("tbody"), row = (k, v, cls) => {
      const tr = el("tr", cls || ""), th = el("th", null, k); th.scope = "row";
      tr.append(th, el("td", null, v === null ? "—" : pxText(s, v)));
      if (!mixed) tr.appendChild(el("td", "mut", v === null || ltp === null || !ltp ? "" : signed((v - ltp) / ltp * 100)));   // no distance column when the price is in another unit
      tbody.appendChild(tr);
    };
    let placed = false;
    for (const [k, v] of [["R3", pv.r3], ["R2", pv.r2], ["R1", pv.r1], ["Pivot", pv.p], ["S1", pv.s1], ["S2", pv.s2], ["S3", pv.s3]]) {
      if (!placed && ltp !== null && v !== null && ltp >= v) { const tr = el("tr", "now"), th = el("th", null, MARK); th.scope = "row"; tr.append(th, el("td", null, pxText(s, ltp)), el("td")); tbody.appendChild(tr); placed = true; }
      row(k, v);
    }
    if (!placed && ltp !== null) { const tr = el("tr", "now"), th = el("th", null, MARK); th.scope = "row"; tr.append(th, el("td", null, pxText(s, ltp)), el("td")); tbody.appendChild(tr); }
    tb.appendChild(tbody); pw.appendChild(tb);
    pw.appendChild(el("p", "sq-note", "High " + hpx(s, sess.h) + " · Low " + hpx(s, sess.l) + " · Close " + hpx(s, sess.c)));
  }
  body.appendChild(pw); b.appendChild(body);
  if (mixed) b.appendChild(el("p", "sq-note", mixedNote(s)));
  b.appendChild(el("p", "sq-note", "Averages and the RSI are plain arithmetic on stored daily closes (Wilder's smoothing over 14 days); a dash means the stored data is not enough. Pivot levels use P = (H + L + C) / 3, R1 = 2P − L, S1 = 2P − H, R2 = P + (H − L), S2 = P − (H − L), R3 = H + 2(P − L), S3 = L − 2(H − P). They are reference levels worked out from past prices and say nothing about where the price goes next."));
  return p;
}
function snapshotEl(t, s, d, hasResults) {
  const [p, b] = panel("Executive Snapshot", s.fundamentals_asof ? "Fundamentals as of " + dayOf(s.fundamentals_asof) : "Stored data · information only");
  p.id = "co-overview";
  const rows = d ? actRows(d.act) : null, lr = d ? FX.latestResults(finInput(d.fin)) : { state: "none" }, ser = d ? seriesInput(d.hist) : null, avg = FX.dma(ser);
  const body = el("div", "xs-body"), left = el("div", "xs-left"), grid = el("dl", "xs-grid");
  const why = !d ? "Loading…" : lr.state === "ok" ? "Not in the stored results" : "No stored results yet";
  const cell = (k, v, sub, cls) => { const x = el("div"), dd = el("dd", cls || "", v); if (sub) dd.appendChild(el("span", "xs-sub", sub)); x.append(el("dt", null, k), dd); grid.appendChild(x); };
  cell("Market cap", crore(s.market_cap_cr));
  cell("P/E", plain(s.pe));
  cell("ROE", pctOf(s.roe_pct));
  cell("ROCE", pctOf(s.roce_pct));
  cell(lr.topKey || "Sales", lr.top ? crAmt(lr.top.value) : "—", lr.top ? basisText(lr.top) : why, lr.top && lr.top.value < 0 ? "neg" : "");
  cell("Net profit", lr.np ? crAmt(lr.np.value) : "—", lr.np ? basisText(lr.np) : why, lr.np && lr.np.value < 0 ? "neg" : "");
  cell(lr.marginKey === "Financing Margin %" ? "Financing Margin %" : "OPM %", lr.margin ? pctOf(lr.margin.value) : "—", lr.margin ? basisText(lr.margin) : why);
  cell("EPS", lr.eps ? rupee(lr.eps.value) : "—", lr.eps ? basisText(lr.eps) : why, lr.eps && lr.eps.value < 0 ? "neg" : "");
  const av = FX.avgVolume(rows);
  cell("20-day avg volume", av ? shares(av.value) : "—", av ? "Shares · 20 sessions to " + dayText(dayInt(av.through))
    : !d ? "Loading…" : s.exchange === "BSE" ? BSE_ONLY_NOTE : rows ? "Fewer than 20 sessions stored" : "Not stored yet");
  const hi = num(s.w52_high), lo = num(s.w52_low), fh = FX.fromHigh(hi, lo, num(s.ltp));
  cell("52W low", lo === null ? "—" : "₹ " + price(lo));
  cell("52W high", hi === null ? "—" : "₹ " + price(hi));
  cell("From 52W high", fh ? (fh.at ? "At or above high" : pctOf(fh.pct) + " below high") : "—");
  for (const it of avg.items) {
    cell(it.n + " DMA", it.value !== null ? "₹ " + price(it.value) : "—", it.value !== null ? "Mean of the last " + it.n + " daily closes"
      : !d ? "Loading…" : !ser ? "Price history not stored yet" : avg.run < 2 ? "No daily closes stored" : "Needs " + it.n + " daily closes · " + nf0.format(avg.run) + " stored");
  }
  /* the three per-share and payout figures Screener shows beside the ratios: stored by the workers (sql/watchlist_profile.sql), a dash until the stock's profile has been read */
  const pf = d && d.fin ? d.fin : null, bv = pf ? within(num(pf.book_value), -1e7, 1e7) : null, dy = pf ? within(num(pf.dividend_yield_pct), 0, 100) : null, fv = pf ? within(num(pf.face_value), 0.0001, 1e5) : null;
  const pfSub = pf && pf.profile_fetched_at ? "Screener · " + dayOf(pf.profile_fetched_at) : "", pfWhy = !d ? "Loading…" : "Appears once the profile is read";
  cell("Book value", bv !== null ? rupee(bv) : "—", bv !== null ? pfSub : pfWhy, bv !== null && bv < 0 ? "neg" : "");
  cell("Dividend yield", dy !== null ? pctOf(dy, 2) : "—", dy !== null ? pfSub : pfWhy);
  cell("Face value", fv !== null ? rupee(fv) : "—", fv !== null ? pfSub : pfWhy);
  left.appendChild(grid);
  /* the delivery strip: the latest end-of-day delivery % against the previous 20 sessions */
  const strip = el("div", "xs-deliv"), dv = rows ? FX.delivery(rows) : null;
  if (dv) {
    strip.append(el("span", "k", "Delivery · End of day · " + dayText(dayInt(dv.day))), el("b", null, pctOf(dv.p)),
      el("span", "k", dv.avgP !== null ? "Average of the previous " + dv.sessions + " sessions " + pctOf(dv.avgP) : "20-session average not available"));
  } else strip.appendChild(el("span", "k", "Delivery · End of day · " + (!d ? "Loading…" : s.exchange === "BSE" ? BSE_ONLY_NOTE : "appears once the NSE daily file has been loaded for this stock")));
  left.appendChild(strip);
  left.appendChild(el("p", "xs-note", "Averages are means of daily closes" + (avg.asof ? " to " + dayText(dayInt(avg.asof)) : "") + "; TTM is the sum of the latest four quarters. A dash means the stored data is not enough."));
  const cards = el("div", "xs-cards");
  cards.append(xsResults(d, hasResults), xsTrading(s, d, rows), xsCatalysts(d), xsBlocksTeam(t, d));
  body.append(left, cards); b.appendChild(body);
  return p;
}
function renderStock(w) {
  const t = S.sel, s = S.stocks.get(t) || { ticker: t, name: t }, d = S.detail && S.detail.ticker === t && !S.detail.loading ? S.detail : null;
  const bk = el("button", "back"); bk.type = "button"; bk.append(icon("back"), document.createTextNode("Watchlist")); bk.addEventListener("click", () => { S.view = "overview"; document.body.dataset.m = "rail"; render(); window.scrollTo(0, 0); });
  w.appendChild(bk);
  const bench = isBench(s) || /^(IDX|CMD)-/.test(t);   // an index or a commodity: no results, ownership, money trail or NSE delivery, and prices in points or the commodity's own unit
  const dc = moveOf(s), nm = bench ? showName(t, s) : s.name || t;

  /* phone: a mini header (name, price, change) that stays under the app bar once the quote strip has scrolled away; it takes no room in the flow, so showing it never moves the page */
  const mini = el("div", "co-mini"); mini.id = "co-mini"; mini.setAttribute("aria-hidden", "true");
  mini.append(el("span", "n", nm), el("span", "p", num(s.ltp) !== null ? pxText(s) + (bench ? " " + unitOf(s) : "") : "No price"));
  if (dc) mini.appendChild(el("span", "c " + toneFor(s, dc.pct), moveText(s, dc)));
  w.appendChild(mini);

  /* quote strip: name and links, price and change with its freshness. Today's and the 52-week range sit in the Range panel and the snapshot. */
  const hd = el("div", "co-h"), hl = el("div", "co-id");
  hl.appendChild(el("h1", null, nm));
  const sub = el("div", "co-sub"); sub.appendChild(el("span", null, (bench ? [exch(s), assetOf(s) === "INDEX" ? "Quoted in index points" : unitNote(s)] : [t, exch(s), sectorLine(s)]).filter(Boolean).join(" · ")));
  const links = [];
  const sc = !bench && s.screener_url ? hostOk(s.screener_url, /(^|\.)screener\.in$/) : ""; if (sc) links.push(["Screener", sc]);
  if (!bench && /^\d{6}$/.test(s.bse_code || "")) links.push(["BSE", "https://www.bseindia.com/stock-share-price/" + slug(s.name) + "/" + slug(t) + "/" + s.bse_code + "/"]);
  if (!bench && s.exchange === "NSE") links.push(["NSE", "https://www.nseindia.com/get-quotes/equity?symbol=" + encodeURIComponent(t)]);
  for (const [n, u] of links) sub.appendChild(link(n, u));
  hl.appendChild(sub);
  const pr = el("div", "co-px");
  const pxe = el("div", "px" + (S.pulse.has(t) ? " pulse" : ""), num(s.ltp) !== null ? pxText(s) : S.pulse.has(t) ? "Loading price" : "No price yet"); if (bench && num(s.ltp) !== null) pxe.appendChild(el("span", "u", unitOf(s)));
  pr.append(pxe);
  pr.appendChild(el("div", "mv2 " + toneFor(s, dc ? dc.pct : null), dc ? moveText(s, dc) + " vs prev close" : "Change vs prev close —"));
  if (stamp(s)) pr.appendChild(el("div", "stamp", stamp(s) + (s.quote_asof && !isLive(s) ? " · " + when(s.quote_asof) : "")));
  hd.append(hl, pr); w.appendChild(hd);
  w.appendChild(snapquoteEl(s, d));

  /* under the section chips: the Executive Snapshot, then the price and volume chart and the technicals across the full width. Below them, left column:
     brief, Results (Quarterly | Annual | Balance Sheet), What changed as a grid of cards, Money Trail, Ownership; right column: ranges, trading, block deals, my note;
     and last, across both, Catalysts. On a phone everything stacks in that order. */
  const grid = el("div", "grid2"), main = el("div", "stack"), side = el("div", "stack");
  let p, b;
  const changed = bench ? null : factsPanel(t, d); if (changed) changed.id = "co-changed";

  const fin = d && !bench ? resPanel(d.fin, s) : null;
  /* the brief's source list is fetched with the company, not with the overview: until it arrives the panel says so rather than showing a summary without its sources */
  const brief = d ? d.brief : null;
  const tagNode = brief && brief.catalyst_tag ? el("span", "tag" + (brief.catalyst_tag === "No Update" ? " none" : ""), brief.catalyst_tag) : null;
  [p, b] = panel(bench ? (assetOf(s) === "COMMODITY" ? "Commodity Brief" : "Macro Brief") : "AI Market Brief", tagNode || (d ? "" : "Loading")); b.appendChild(d ? briefEl(brief, bench) : el("p", "mut", "Loading…")); p.id = "co-brief"; main.appendChild(p);

  if (fin) { fin.id = "co-results"; main.appendChild(fin); }
  if (changed) main.appendChild(changed);
  if (!bench) {
    p = moneyPanel(d); p.id = "co-money"; main.appendChild(p);
    p = ownerPanel(d); p.id = "co-ownership"; main.appendChild(p);
  }

  [p, b] = panel("Range"); b.append(rangeEl("Today", s.day_low, s.day_high, s.ltp, false, s), mcxQuoted(s) ? rangeEl("52 weeks (" + histUnit(s) + ")", s.w52_low, s.w52_high, null, true, s) : rangeEl("52 weeks", s.w52_low, s.w52_high, s.ltp, false, s)); side.appendChild(p);
  if (!bench) {
    p = activityPanel(s, d); p.id = "co-trading"; side.appendChild(p);
    side.appendChild(blocksPanel(d));
  }
  [p, b] = panel("My note", "Only you can see it");
  const mine = personalItem(t);
  if (mine) {
    const ta = el("textarea", "note-ta"); ta.maxLength = 280; ta.value = mine.notes || ""; ta.setAttribute("aria-label", "Your note on " + nm); ta.placeholder = "Why you follow it, what to watch next";
    const f = el("div", "note-f"), cnt = el("span", null, ta.value.length + " / 280"), st = el("span", "mut"), sv2 = el("button", "btn sm solid", "Save note"); sv2.type = "button";
    ta.addEventListener("input", () => { cnt.textContent = ta.value.length + " / 280"; st.textContent = ""; });
    sv2.addEventListener("click", () => saveNote(mine, ta.value, st, sv2));
    const r2 = el("span"); r2.append(st); f.append(cnt, r2, sv2); b.append(ta, f);
  } else {
    const onDesk = S.items.some(i => i.ticker === t && i.list_scope === "desk");
    b.appendChild(el("p", "mut", onDesk ? "This stock is on Desk Core. Add it to My Watchlist to keep a personal note." : "Add it to My Watchlist to keep a personal note" + (bench ? ", and to have its headlines and daily brief gathered." : ".")));
    const ab = el("button", "btn solid", "Add to My Watchlist"); ab.type = "button"; ab.addEventListener("click", () => addStock(t, bench ? (assetOf(s) === "COMMODITY" ? "Commodities" : "Indices") : CORE, "personal")); b.appendChild(ab);
  }
  side.appendChild(p);

  /* section chips stay under the app bar while the page scrolls; the sentinel marks where they sit when not stuck */
  const sent = el("div", "co-sent"); sent.setAttribute("aria-hidden", "true");
  const nav = el("nav", "co-nav"); nav.setAttribute("aria-label", "Sections on this page");
  for (const [k, label] of bench ? CO_BENCH_SECS : CO_SECS) {
    if (k === "results" && !fin) continue;
    const c = el("button", null, label); c.type = "button"; c.dataset.s = k; c.addEventListener("click", () => coJump(k)); nav.appendChild(c);
  }
  const top = el("div", "top-stack"); top.append(...(bench ? [techPanel(s, d), histPanel(s, d)] : [snapshotEl(t, s, d, !!fin), histPanel(s, d), techPanel(s, d)]));
  /* Catalysts is the last thing on the page, across both columns: filings, headlines and block deals are a reference list, read after the figures above them */
  const bottom = el("div", "co-bottom"); p = catalystsPanel(d); p.id = "co-catalysts"; bottom.appendChild(p);
  w.append(sent, nav, top);
  grid.append(main, side); w.append(grid, bottom);
  coScroll();
}

const FIN_COLS = "quarterly,annual,fetched_at,book_value,dividend_yield_pct,face_value,shareholding,balance,cashflow,profile_fetched_at";

/* ---------- company view: section chips and the phone mini header ---------- */
const CO_SECS = [["overview", "Overview"], ["brief", "Brief"], ["results", "Results"], ["changed", "What Changed"], ["money", "Money Trail"], ["ownership", "Ownership"], ["trading", "Trading"], ["catalysts", "Catalysts"]];
/* an index or a commodity has no results, money trail, ownership or NSE delivery: its page is the technicals and pivots, the chart, the macro or commodity brief and the news feed */
const CO_BENCH_SECS = [["technicals", "Technicals"], ["chart", "Chart"], ["brief", "Brief"], ["catalysts", "News"]];
let coLock = 0, coQueued = false;
function pxVar(name) { return parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name)) || 0; }
/* nine chips do not fit a phone, so the strip scrolls sideways on its own; keep the current chip inside it (the strip only, never the page) */
function navReveal(nav, b) {
  if (!nav || !b || nav.scrollWidth <= nav.clientWidth + 1) return;
  const want = b.offsetLeft - (nav.clientWidth - b.offsetWidth) / 2, left = Math.max(0, Math.min(want, nav.scrollWidth - nav.clientWidth));
  if (Math.abs(nav.scrollLeft - left) > 1) nav.scrollLeft = left;
}
function coJump(key) {
  const nav = $("#work .co-nav"), t = key === "overview" ? null : $("#co-" + key);
  coLock = Date.now() + 250;
  if (nav) for (const b of nav.querySelectorAll("button")) { if (b.dataset.s === key) { b.setAttribute("aria-current", "true"); navReveal(nav, b); } else b.removeAttribute("aria-current"); }
  if (t) t.scrollIntoView({ block: "start" }); else window.scrollTo(0, 0);
}
function coScroll() {
  coQueued = false;
  const nav = $("#work .co-nav"); if (!nav) return;
  const top = pxVar("--bar-h") + pxVar("--strip-h") + pxVar("--banner-h"), mh = pxVar("--mini-h"), mini = $("#co-mini"), sent = $("#work .co-sent");
  if (mini && sent) mini.classList.toggle("on", mh > 0 && sent.getBoundingClientRect().top <= top + mh);
  if (Date.now() < coLock) return;
  const line = top + mh + nav.offsetHeight + 24, btns = Array.from(nav.querySelectorAll("button"));
  /* the section nearest above the line; sections in the two columns can start a few pixels apart, so any section within 24px of the nearest counts as a tie and the first chip wins */
  let cur = btns.length ? btns[0].dataset.s : "", best = -Infinity;
  const above = [];
  for (const b of btns) { const t = $("#co-" + b.dataset.s); if (!t) continue; const y = t.getBoundingClientRect().top; if (y <= line) { above.push([b.dataset.s, y]); if (y > best) best = y; } }
  const tie = above.find(x => x[1] >= best - 24); if (tie) cur = tie[0];
  /* at the very end of the page the last sections cannot reach the top, so the last chip is the current one */
  if (btns.length && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) cur = btns[btns.length - 1].dataset.s;
  for (const b of btns) { if (b.dataset.s === cur) { if (b.getAttribute("aria-current") !== "true") navReveal(nav, b); b.setAttribute("aria-current", "true"); } else b.removeAttribute("aria-current"); }
}
window.addEventListener("scroll", () => { if (!coQueued) { coQueued = true; requestAnimationFrame(coScroll); } }, { passive: true });

/* ---------- sign in, sign out, start ---------- */
function showLogin(msg) {
  $("#app").hidden = true; $("#login").hidden = false; document.body.dataset.m = "rail";
  const m = $("#login-msg"); m.textContent = msg || ""; m.className = "msg"; $("#pw").value = "";
  setTimeout(() => $("#em").focus(), 0);
}
/* A link from the public page, watchlist.html#t=SYMBOL (an NSE symbol or a six-digit BSE code): open that company when it is on a list this member can see,
   otherwise put the symbol in the search box so it can be added. The link carries a symbol only, and only letters, digits, & and - are read from it. */
function deepTicker() { const m = /(?:^#|&)t=([A-Za-z0-9&-]{1,20})(?:&|$)/.exec(location.hash || ""); return m ? m[1].toUpperCase() : ""; }
function applyDeep() {
  const t = deepTicker(); if (!t || !S.token) return;
  const hit = S.stocks.has(t) ? t : S.bench.has(t) ? t : (Array.from(S.stocks.values()).find(x => x && x.bse_code === t) || {}).ticker;
  if (hit) { openStock(hit); return; }
  if (R.inp && !R.inp.disabled) { R.inp.value = t; runSearch(t); R.inp.focus(); }
}
window.addEventListener("hashchange", applyDeep);
async function start() {
  await loadAll();
  $("#login").hidden = true; $("#app").hidden = false;
  buildRail(); S.view = "overview"; S.sel = ""; document.body.dataset.m = "rail";
  S.lastPoll = Date.now(); render(); startPolling(); startLive();
  applyDeep();
}
$("#login-form").addEventListener("submit", async e => {
  e.preventDefault();
  const email = $("#em").value.trim(), password = $("#pw").value, m = $("#login-msg"), btn = $("#login-go");
  m.className = "msg";
  if (!email || !password) { m.textContent = "Enter your email and password."; return; }
  btn.disabled = true; btn.textContent = "Signing in";
  try {
    const j = await call("POST", "/auth/v1/token?grant_type=password", { body: { email, password }, anon: true });
    S.keep = $("#keep").checked; S.email = email; setSession(j); $("#pw").value = "";
    await start();
  } catch (err) {
    m.textContent = err.status === 0 ? "Can't reach the database. Check your connection and try again."
      : err.status === 400 || err.status === 401 || err.status === 422 ? "That email and password don't match an account."
      : err.status === 429 ? "Too many attempts. Wait a few minutes and try again." : "Sign-in failed. Try again.";
    dropSession();
  } finally { btn.disabled = false; btn.textContent = "Sign in"; }
});
$("#signout").addEventListener("click", async () => {
  try { await call("POST", "/auth/v1/logout?scope=local", { retried: true }); } catch (e) { /* signing out locally anyway */ }
  endSession("You are signed out.");
});
window.addEventListener("storage", e => {
  if (e.key !== SESSION_KEY || e.storageArea !== localStorage) return;
  if (!e.newValue) { if (S.token) endSession("You are signed out."); }   // signed out on the main page or in another tab
  else if (S.token) S.refresh = e.newValue;                                // another page rotated the token: use the newest
});
for (const b of document.querySelectorAll("#msw button")) b.addEventListener("click", () => setMobile(b.dataset.m));
let resizeTimer = 0, lastW = window.innerWidth;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (window.innerWidth !== lastW && !$("#app").hidden) { lastW = window.innerWidth; stripH(); bannerH(); renderWork(); } }, 150); });
(async () => {
  const saved = store.get();
  if (!saved) { showLogin(); return; }
  S.refresh = saved; S.keep = store.kept();
  const ok = await refreshSession();
  if (!ok) { if ($("#login").hidden) showLogin("Can't reach the database. Try again."); return; }
  try { await start(); } catch (e) { showLogin(friendly(e)); }
})();
})();
