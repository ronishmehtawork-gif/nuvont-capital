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

/* ---------- formatting ---------- */
const nf = d => new Intl.NumberFormat("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const nf0 = nf(0), nf1 = nf(1), nf2 = nf(2);
const num = v => (v === null || v === undefined || v === "" || !isFinite(Number(v))) ? null : Number(v);
const price = v => num(v) === null ? "—" : nf2.format(num(v));
const signed = v => v === null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + nf2.format(Math.abs(v)) + "%";
const crore = v => num(v) === null ? "—" : "₹ " + (num(v) < 100 ? nf1 : nf0).format(num(v)) + " Cr";
const plain = (v, d = 1) => num(v) === null ? "—" : nf(d).format(num(v));
const pctOf = (v, d = 1) => num(v) === null ? "—" : nf(d).format(num(v)) + "%";
const chgOf = s => (s && num(s.ltp) !== null && num(s.prev_close)) ? (num(s.ltp) - num(s.prev_close)) / num(s.prev_close) * 100 : null;
const tone = v => v === null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "";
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
const link = (text, href, cls) => { const a = el("a", cls, text); a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer"; return a; };
const sayLive = t => { $("#live").textContent = t; };

const ICON = {
  chev: "M4 6l4 4 4-4", plus: "M8 3v10M3 8h10", pencil: "M3 13l1-3 7-7 2 2-7 7zM10 4l2 2", dots: "M3 8h.01M8 8h.01M13 8h.01",
  search: "M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM11 11l3 3", down: "M8 2v8M4 7l4 4 4-4M3 14h10", back: "M10 3L5 8l5 5", ext: "M6 3H3v10h10v-3M9 3h4v4M13 3L7 9"
};
const icon = n => { const s = sv("svg", { viewBox: "0 0 16 16", class: "ic", "aria-hidden": "true" }); s.appendChild(sv("path", { d: ICON[n] })); return s; };

/* ---------- state ---------- */
const S = {
  token: "", refresh: "", exp: 0, uid: "", keep: true, name: "", admin: false,
  items: [], stocks: new Map(), anns: [], news: [], briefs: new Map(),
  scope: "personal", sort: "chg", collapsed: new Set(), view: "overview", sel: "", digest: "all", detail: null,
  addGroup: "Core", busy: 0, dirty: false, lastPoll: 0, offline: false, openMove: 0, armed: 0
};
try {
  const p = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
  if (["chg", "ltp", "az", "upd"].includes(p.sort)) S.sort = p.sort;
  if (Array.isArray(p.collapsed)) S.collapsed = new Set(p.collapsed.filter(x => typeof x === "string").slice(0, 60));
} catch (e) { /* no saved preferences */ }
const savePrefs = () => { try { localStorage.setItem(PREFS_KEY, JSON.stringify({ sort: S.sort, collapsed: [...S.collapsed] })); } catch (e) { /* storage unavailable */ } };

/* ---------- talking to Supabase ---------- */
class ApiError extends Error { constructor(status, code) { super("request failed"); this.status = status; this.code = code || ""; } }
async function call(method, path, o = {}) {
  const headers = { apikey: CFG.key, Accept: "application/json" };
  if (S.token && !o.anon) headers.Authorization = "Bearer " + S.token;
  if (o.body !== undefined) headers["Content-Type"] = "application/json";
  if (o.prefer) headers.Prefer = o.prefer;
  let r;
  try {
    r = await fetch(CFG.url + path, { method, headers, body: o.body === undefined ? undefined : JSON.stringify(o.body), cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" });
  } catch (e) { S.offline = true; throw new ApiError(0, "network"); }
  S.offline = false;
  if (r.status === 401 && !o.anon && !o.retried && S.refresh && await refreshSession()) return call(method, path, Object.assign({}, o, { retried: true }));
  if (!r.ok) {
    let code = "";
    try { const j = await r.json(); const c = j.code || j.error_code; code = typeof c === "string" ? c.slice(0, 40) : ""; } catch (e) { /* no body */ }
    throw new ApiError(r.status, code);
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
  if (e.status === 400 && (e.code === "23514" || e.code === "23502")) return "That didn't go through. The list may be full (60 stocks on My Watchlist, 100 on Desk Core).";
  return "Something went wrong (" + (e.code || e.status) + "). Try again.";
};

let refreshTimer = 0, refreshing = null;
function setSession(j) {
  S.token = j.access_token; S.refresh = j.refresh_token || S.refresh;
  S.exp = j.expires_at ? j.expires_at * 1000 : Date.now() + (j.expires_in || 3600) * 1000;
  if (j.user && j.user.id) { S.uid = j.user.id; S.email = j.user.email || S.email || ""; }
  try { if (S.keep && S.refresh) localStorage.setItem(SESSION_KEY, S.refresh); else localStorage.removeItem(SESSION_KEY); } catch (e) { /* storage unavailable */ }
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshSession, Math.max(15e3, S.exp - Date.now() - 9e4));
}
function dropSession() {
  clearTimeout(refreshTimer); clearInterval(pollTimer);
  S.token = S.refresh = ""; S.uid = ""; S.items = []; S.stocks = new Map(); S.anns = []; S.news = []; S.briefs = new Map(); S.detail = null; S.sel = ""; S.view = "overview";
  try { localStorage.removeItem(SESSION_KEY); } catch (e) { /* storage unavailable */ }
}
function endSession(msg) { dropSession(); showLogin(msg || ""); }
function refreshSession() {
  if (!refreshing) refreshing = (async () => {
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
const myItems = scope => S.items.filter(i => i.list_scope === scope && (scope === "desk" || i.user_id === S.uid));
const tickersOf = () => [...new Set(S.items.map(i => i.ticker))];
async function loadAll() {
  const [prof, items] = await Promise.all([
    call("GET", "/rest/v1/profiles" + qs({ select: "id,display_name,is_admin", id: "eq." + S.uid })),
    call("GET", "/rest/v1/watchlist_items" + qs({ select: "id,ticker,list_scope,group_name,notes,user_id", order: "id.asc" }))
  ]);
  const p = (prof && prof[0]) || {};
  S.name = p.display_name || S.email || ""; S.admin = p.is_admin === true;
  S.items = items || [];
  await loadMarket();
}
async function loadMarket() {
  const t = tickersOf();
  if (!t.length) { S.stocks = new Map(); S.anns = []; S.news = []; S.briefs = new Map(); return; }
  const f = inList(t), since = new Date(Date.now() - 3 * DAY).toISOString();
  const [st, an, nw, br] = await Promise.all([
    call("GET", "/rest/v1/stocks" + qs({ select: STOCK_COLS, ticker: f })),
    call("GET", "/rest/v1/announcements" + qs({ select: "id,ticker,source,title,category,detail,pdf_url,published_at", ticker: f, published_at: "gte." + since, order: "published_at.desc", limit: 500 })),
    call("GET", "/rest/v1/news_items" + qs({ select: "id,ticker,outlet,title,snippet,url,published_at", ticker: f, published_at: "gte." + since, order: "published_at.desc", limit: 500 })),
    call("GET", "/rest/v1/stock_briefs" + qs({ select: "ticker,brief_date,catalyst_tag,bullets,sources_json,updated_at", ticker: f, brief_date: "gte." + new Date(Date.now() - 10 * DAY).toISOString().slice(0, 10), order: "brief_date.desc", limit: 600 }))
  ]);
  S.stocks = new Map((st || []).map(s => [s.ticker, s]));
  S.anns = an || []; S.news = nw || [];
  S.briefs = new Map();
  for (const b of br || []) if (!S.briefs.has(b.ticker)) S.briefs.set(b.ticker, b);
}
async function loadDetail(ticker) {
  S.detail = { ticker, loading: true };
  const f = "eq." + ticker;
  try {
    const [an, nw, br, st] = await Promise.all([
      call("GET", "/rest/v1/announcements" + qs({ select: "id,source,title,category,detail,pdf_url,published_at", ticker: f, order: "published_at.desc", limit: 40 })),
      call("GET", "/rest/v1/news_items" + qs({ select: "id,outlet,title,snippet,url,published_at", ticker: f, order: "published_at.desc", limit: 25 })),
      call("GET", "/rest/v1/stock_briefs" + qs({ select: "ticker,brief_date,catalyst_tag,bullets,sources_json,updated_at", ticker: f, order: "brief_date.desc", limit: 1 })),
      S.stocks.has(ticker) ? Promise.resolve(null) : call("GET", "/rest/v1/stocks" + qs({ select: STOCK_COLS, ticker: f }))
    ]);
    if (st && st[0]) S.stocks.set(ticker, st[0]);
    if (S.sel === ticker) S.detail = { ticker, anns: an || [], news: nw || [], brief: (br && br[0]) || S.briefs.get(ticker) || null };
  } catch (e) {
    if (S.sel === ticker) S.detail = { ticker, anns: annsOf(ticker), news: newsOf(ticker), brief: S.briefs.get(ticker) || null, failed: true };
  }
  if (S.sel === ticker) renderWork();
}
const annsOf = t => S.anns.filter(a => a.ticker === t);
const newsOf = t => S.news.filter(n => n.ticker === t);
const freshOf = t => {
  const cut = Date.now() - DAY;
  const a = annsOf(t).filter(x => new Date(x.published_at).getTime() >= cut).length, n = newsOf(t).filter(x => new Date(x.published_at).getTime() >= cut).length;
  return { a, n, total: a + n };
};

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
  if (!t.length) return;
  try {
    const f = inList(t);
    const newest = [...S.stocks.values()].reduce((m, s) => s.quote_asof && s.quote_asof > m ? s.quote_asof : m, "1970-01-01T00:00:00Z");
    const maxA = S.anns.reduce((m, a) => Math.max(m, a.id), 0), maxN = S.news.reduce((m, a) => Math.max(m, a.id), 0);
    const [st, an, nw] = await Promise.all([
      call("GET", "/rest/v1/stocks" + qs({ select: STOCK_COLS, ticker: f, quote_asof: "gt." + newest })),
      call("GET", "/rest/v1/announcements" + qs({ select: "id,ticker,source,title,category,detail,pdf_url,published_at", ticker: f, id: "gt." + maxA, order: "published_at.desc", limit: 200 })),
      call("GET", "/rest/v1/news_items" + qs({ select: "id,ticker,outlet,title,snippet,url,published_at", ticker: f, id: "gt." + maxN, order: "published_at.desc", limit: 200 }))
    ]);
    let changed = false;
    for (const s of st || []) { S.stocks.set(s.ticker, s); changed = true; }
    if (an && an.length) { S.anns = an.concat(S.anns); changed = true; }
    if (nw && nw.length) { S.news = nw.concat(S.news); changed = true; }
    if ((an && an.length) || (nw && nw.length)) {
      const br = await call("GET", "/rest/v1/stock_briefs" + qs({ select: "ticker,brief_date,catalyst_tag,bullets,sources_json,updated_at", ticker: f, brief_date: "gte." + new Date(Date.now() - 10 * DAY).toISOString().slice(0, 10), order: "brief_date.desc", limit: 600 }));
      S.briefs = new Map();
      for (const b of br || []) if (!S.briefs.has(b.ticker)) S.briefs.set(b.ticker, b);
    }
    hideBanner();
    if (changed) { render(); sayLive("Watchlist updated"); } else renderBar();
  } catch (e) { if (e.status === 0) showBanner("Can't reach the database. Showing the last data; retrying."); }
}
const startPolling = () => { clearInterval(pollTimer); pollTimer = setInterval(poll, 20e3); };
document.addEventListener("visibilitychange", () => { if (!document.hidden && S.token) { S.lastPoll = 0; poll(); } });

/* ---------- small UI helpers ---------- */
let toastTimer = 0;
function toast(text, bad) { const t = $("#toast"); t.textContent = text; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4200); }
function showBanner(t) { const b = $("#banner"); b.textContent = t; b.hidden = false; }
function hideBanner() { $("#banner").hidden = true; }
const busy = on => { S.busy = Math.max(0, S.busy + (on ? 1 : -1)); if (!S.busy && S.dirty) { S.dirty = false; render(); } };
const exch = s => s.exchange === "BSE" ? "BSE" : s.segment === "S" ? "SME" : "NSE";
const stamp = s => !s || num(s.ltp) === null ? "" : s.quote_source === "yahoo" ? "~15 min delayed" : s.quote_source === "bhavcopy" ? "End of day" : s.quote_source === "screener" ? "Screener price, may lag" : "";
function spark(vals, cls) {
  const v = (vals || []).map(num).filter(x => x !== null);
  const s = sv("svg", { viewBox: "0 0 120 34", class: "spark", preserveAspectRatio: "none", role: "img", "aria-label": v.length > 1 ? "Price over the last " + v.length + " sessions" : "No chart yet" });
  if (v.length < 2) return s;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((x, i) => (i / (v.length - 1) * 118 + 1).toFixed(1) + "," + (31 - (x - lo) / span * 28).toFixed(1)).join(" ");
  s.appendChild(sv("polyline", { points: pts, fill: "none", stroke: v[v.length - 1] >= v[0] ? "#044f48" : "#b3382c", "stroke-width": "1.6", "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round" }));
  return s;
}
const sectorLine = s => [s.sector, s.industry && s.industry !== s.sector ? s.industry : ""].filter(Boolean).join(" · ");
const hostOk = (u, re) => { try { const x = new URL(u); return x.protocol === "https:" && re.test(x.hostname) ? x.href : ""; } catch (e) { return ""; } };
const slug = v => String(v || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "stock";

/* ---------- list helpers ---------- */
const CORE = "Core", CAP = { personal: 60, desk: 100 };
const cleanGroup = v => String(v || "").replace(/\s+/g, " ").trim().slice(0, 40);
const groupOrder = (a, b) => a === CORE ? -1 : b === CORE ? 1 : a.localeCompare(b);
const groupsOf = scope => { const g = new Set([CORE]); for (const i of myItems(scope)) g.add(i.group_name || CORE); return [...g].sort(groupOrder); };
const canEdit = () => S.scope === "personal" || S.admin;
const personalItem = t => S.items.find(i => i.list_scope === "personal" && i.user_id === S.uid && i.ticker === t);
const desc = (x, y) => x === null && y === null ? 0 : x === null ? 1 : y === null ? -1 : y - x;
function sortRows(rows) {
  const by = {
    chg: (a, b) => desc(a.chg, b.chg),
    ltp: (a, b) => desc(a.stock ? num(a.stock.ltp) : null, b.stock ? num(b.stock.ltp) : null),
    az: (a, b) => a.item.ticker.localeCompare(b.item.ticker),
    upd: (a, b) => b.fresh.total - a.fresh.total
  }[S.sort] || (() => 0);
  return rows.sort((a, b) => by(a, b) || a.item.ticker.localeCompare(b.item.ticker));
}
const rowsOf = scope => myItems(scope).map(item => { const stock = S.stocks.get(item.ticker) || null; return { item, stock, chg: stock ? chgOf(stock) : null, fresh: freshOf(item.ticker) }; });
const briefLine = t => {
  const b = S.briefs.get(t);
  if (b && b.catalyst_tag !== "No Update" && Array.isArray(b.bullets) && b.bullets.length && typeof b.bullets[0].t === "string") return b.bullets[0].t;
  const a = annsOf(t)[0];
  return a ? a.title : "";
};

/* ---------- changes the member makes ---------- */
async function addStock(ticker, group, scope) {
  scope = scope || S.scope;
  if (scope === "desk" && !S.admin) { toast("Only desk admins can change Desk Core.", true); return false; }
  if (myItems(scope).some(i => i.ticker === ticker)) { toast(ticker + " is already on this list."); return false; }
  if (myItems(scope).length >= CAP[scope]) { toast("This list is full (" + CAP[scope] + " stocks). Remove one first.", true); return false; }
  busy(true);
  try {
    const rows = await call("POST", "/rest/v1/watchlist_items", { body: { user_id: S.uid, ticker, list_scope: scope, group_name: cleanGroup(group) || CORE }, prefer: "return=representation" });
    if (rows && rows[0]) S.items.push(rows[0]);
    await loadMarket();
    toast(ticker + " added.");
    sayLive(ticker + " added");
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
    if (!tickersOf().length) { S.stocks = new Map(); S.anns = []; S.news = []; S.briefs = new Map(); }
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
async function addBse(code, name, group) {
  busy(true);
  try {
    const t = await call("POST", "/rest/v1/rpc/add_bse_stock", { body: { p_code: code, p_name: name } });
    busy(false);
    const ok = await addStock(typeof t === "string" ? t : code, group, "personal");
    if (ok) toast("Added. Prices appear after the next sync, within about two hours.");
    return ok;
  } catch (e) { busy(false); toast(friendly(e), true); return false; }
}

/* ---------- CSV export (text cells are guarded so a spreadsheet never runs one as a formula) ---------- */
const csvQuote = s => /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
const csvText = v => { let s = v === null || v === undefined ? "" : String(v); if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; return csvQuote(s); };
const csvNum = v => num(v) === null ? "" : String(num(v));
function exportCsv() {
  const head = ["Ticker", "Company", "Exchange", "Group", "LTP (INR)", "Change %", "Market cap (INR Cr)", "P/E", "ROCE %", "Price as of", "Note"];
  const lines = [head.map(csvText).join(",")];
  for (const r of sortRows(rowsOf("personal").slice().sort((a, b) => a.item.ticker.localeCompare(b.item.ticker)))) {
    const s = r.stock || {};
    lines.push([csvText(r.item.ticker), csvText(s.name || ""), csvText(r.stock ? exch(s) : ""), csvText(r.item.group_name), csvNum(s.ltp), r.chg === null ? "" : csvNum(Math.round(r.chg * 100) / 100), csvNum(s.market_cap_cr), csvNum(s.pe), csvNum(s.roce_pct), csvText(s.quote_asof || ""), csvText(r.item.notes)].join(","));
  }
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const blob = new Blob(["﻿" + lines.join("\r\n") + "\r\n"], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob), a = el("a");
  a.href = url; a.download = "nuvont-watchlist-" + day + ".csv";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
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
  const bp = el("button", null, "My Watchlist"), bd = el("button", null, "Desk Core");
  for (const [b, v] of [[bp, "personal"], [bd, "desk"]]) { b.type = "button"; b.setAttribute("role", "tab"); b.addEventListener("click", () => { S.scope = v; S.openMove = 0; S.armed = 0; closeRes(); render(); }); sw.appendChild(b); }
  const tools = el("div", "tools");
  const sl = el("label", null, "Sort"); const sel = el("select", "in"); sel.setAttribute("aria-label", "Sort stocks by");
  for (const [v, t] of [["chg", "% Chg"], ["ltp", "LTP"], ["az", "A–Z"], ["upd", "Updates"]]) { const o = el("option", null, t); o.value = v; sel.appendChild(o); }
  sel.addEventListener("change", () => { S.sort = sel.value; savePrefs(); render(); });
  sl.appendChild(sel);
  const ex = el("button", "btn sm", "Export my list (CSV)"); ex.type = "button"; ex.addEventListener("click", exportCsv);
  tools.append(sl, ex);
  top.append(add, newg, sw, tools);
  const scroll = el("div", "rail-scroll"); const list = el("div"); list.id = "rail-list"; scroll.appendChild(list);
  const foot = el("div", "rail-foot");
  rail.append(top, scroll, foot);
  Object.assign(R, { inp, grp, res, newg, ngi, bp, bd, sel, list, foot });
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
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { if (!btns.length) return; e.preventDefault(); R.active = (R.active + (e.key === "ArrowDown" ? 1 : -1) + btns.length) % btns.length; btns.forEach((b, i) => b.setAttribute("aria-selected", String(i === R.active))); btns[R.active].scrollIntoView({ block: "nearest" }); }
    else if (e.key === "Enter") { e.preventDefault(); const b = btns[R.active >= 0 ? R.active : 0]; if (b) b.click(); }
    else if (e.key === "Escape") closeRes();
  });
  document.addEventListener("click", e => { if (!add.contains(e.target)) closeRes(); });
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
  const my = R.seq = (R.seq || 0) + 1, isCode = /^\d{6}$/.test(v);
  let rows;
  try {
    const filter = isCode ? "(bse_code.eq." + v + ",ticker.eq." + v + ")" : "(ticker.ilike." + v + "*,name.ilike.*" + v + "*)";
    rows = await call("GET", "/rest/v1/stocks" + qs({ select: "ticker,name,exchange,segment,bse_code", or: filter, order: "ticker.asc", limit: 14 }));
  } catch (e) { if (my === R.seq) showRes([], v, friendly(e)); return; }
  if (my !== R.seq) return;
  const up = v.toUpperCase();
  const rank = r => r.ticker === up ? 0 : r.ticker.startsWith(up) ? 1 : (r.name || "").toUpperCase().startsWith(up) ? 2 : 3;
  showRes((rows || []).sort((a, b) => rank(a) - rank(b) || a.ticker.localeCompare(b.ticker)).slice(0, 8), v, "");
}
function showRes(rows, v, err) {
  const res = clear(R.res); R.active = rows.length ? 0 : -1;
  rows.forEach((r, i) => {
    const mine = myItems(S.scope).some(x => x.ticker === r.ticker);
    const b = el("button"); b.type = "button"; b.dataset.t = r.ticker; b.setAttribute("role", "option"); b.setAttribute("aria-selected", String(i === 0));
    b.append(el("span", "t", r.ticker), el("span", "xt", mine ? "Added" : r.exchange === "BSE" ? "BSE" : r.segment === "S" ? "NSE SME" : "NSE"), el("span", "n", r.name || ""));
    b.addEventListener("click", async () => {
      if (mine) { toast(r.ticker + " is already on this list."); return; }
      const g = chosenGroup(); if (!g) return;
      if (await addStock(r.ticker, g)) { R.inp.value = ""; R.ngi.value = ""; closeRes(); }
    });
    res.appendChild(b);
  });
  if (!rows.length) {
    if (err) res.appendChild(el("div", "empty", err));
    else if (/^\d{6}$/.test(v)) {
      const f = el("div", "bse");
      f.appendChild(el("div", null, "BSE code " + v + " is not tracked yet. Add it with the company name; prices fill in after the next sync."));
      const nm = el("input", "in"); nm.placeholder = "Company name"; nm.maxLength = 120; nm.setAttribute("aria-label", "Company name");
      const go2 = el("button", "btn solid", "Add BSE company"); go2.type = "button";
      go2.addEventListener("click", async () => {
        const name = nm.value.replace(/\s+/g, " ").trim();
        if (name.length < 2) { toast("Give the company name (at least 2 characters).", true); nm.focus(); return; }
        const g = chosenGroup(); if (!g) return;
        go2.disabled = true;
        if (await addBse(v, name, g)) { R.inp.value = ""; closeRes(); } else go2.disabled = false;
      });
      f.append(nm, go2); res.appendChild(f);
    } else res.appendChild(el("div", "empty", "No match. For a company listed only on BSE, search its six-digit scrip code."));
  }
  res.hidden = false; R.inp.setAttribute("aria-expanded", "true");
}
function renderRail() {
  const edit = canEdit();
  R.bp.setAttribute("aria-selected", String(S.scope === "personal")); R.bd.setAttribute("aria-selected", String(S.scope === "desk"));
  R.sel.value = S.sort;
  R.inp.disabled = !edit; R.grp.disabled = !edit;
  R.inp.placeholder = edit ? "Search NSE or BSE" : "Desk Core is read-only";
  const keep = R.grp.value === "\u0000new" ? "\u0000new" : (groupsOf(S.scope).includes(S.addGroup) ? S.addGroup : CORE);
  const sig = groupsOf(S.scope).join("\u0001");
  if (R.sig !== sig) {
    R.sig = sig; clear(R.grp);
    for (const g of groupsOf(S.scope)) { const o = el("option", null, g); o.value = g; R.grp.appendChild(o); }
    const nw = el("option", null, "New group…"); nw.value = "\u0000new"; R.grp.appendChild(nw);
  }
  R.grp.value = keep; R.newg.classList.toggle("on", edit && keep === "\u0000new");
  const n = myItems(S.scope).length;
  R.foot.textContent = "";
  R.foot.append(el("span", null, n + " of " + CAP[S.scope] + " stocks"), el("span", null, S.scope === "desk" ? (S.admin ? "You can edit Desk Core" : "Desk Core is read-only for you") : "Only you can see this list"));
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
  const { item, stock } = r, t = item.ticker, edit = canEdit();
  const li = el("li", "row" + (S.sel === t ? " sel" : "") + (S.armed === item.id || S.openMove === item.id ? " open" : ""));
  const main = el("button", "row-main"); main.type = "button";
  main.title = stock && stock.name ? stock.name : t;
  main.setAttribute("aria-label", (stock && stock.name ? stock.name : t) + ", " + (stock ? "last price " + price(stock.ltp) + ", change " + signed(r.chg) : "no price yet") + (r.fresh.total ? ", new filings or news" : ""));
  const dot = el("span", "dot" + (r.fresh.total ? " on" : "")); if (r.fresh.total) dot.title = "Filings or news in the last 24 hours";
  const lab = el("span", "lab"); lab.append(el("b", null, t), el("span", null, stock ? exch(stock) : ""));
  main.append(dot, lab, el("span", "ltp", stock ? price(stock.ltp) : "—"), el("span", "chg " + tone(r.chg), signed(r.chg)));
  main.addEventListener("click", () => openStock(t));
  li.appendChild(main);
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
  const list = clear(R.list), rows = rowsOf(S.scope);
  if (!rows.length) {
    const e = el("div", "empty-rail");
    e.append(el("b", null, S.scope === "desk" ? "Desk Core is empty" : "Your watchlist is empty"), el("span", null, canEdit() ? "Search a company above to add it. NSE and BSE both work." : "A desk admin adds the team's core names here."));
    list.appendChild(e); return;
  }
  const groups = new Map();
  for (const r of rows) { const g = r.item.group_name || CORE; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(r); }
  for (const g of [...groups.keys()].sort(groupOrder)) {
    const key = S.scope + "|" + g, open = !S.collapsed.has(key);
    list.appendChild(groupHead(g, groups.get(g).length, key, open));
    if (open) { const ul = el("ul", "rows"); for (const r of sortRows(groups.get(g))) ul.appendChild(rowEl(r)); list.appendChild(ul); }
  }
}

/* ---------- top bar ---------- */
function renderBar() {
  $("#who").textContent = S.name || "";
  const pill = $("#fresh"), lab = $(".l", pill);
  const newest = [...S.stocks.values()].reduce((m, s) => s.quote_asof && s.quote_asof > m ? s.quote_asof : m, "");
  let cls = "", text;
  if (S.offline) { cls = "bad"; text = "Offline. Showing the last data"; }
  else if (!tickersOf().length) text = "Add stocks to see prices";
  else if (!newest) text = "Prices arrive after the next sync";
  else {
    const mins = (Date.now() - new Date(newest).getTime()) / 6e4;
    if (marketHours()) { cls = mins <= 45 ? "good" : "warn"; text = (mins <= 45 ? "Prices ~15 min delayed · " : "Prices are stale · ") + "updated " + ago(newest); }
    else text = "End of day prices · " + dayOf(newest);
  }
  pill.className = "pill " + cls; lab.textContent = text;
  const fm = $("#fresh-m"); fm.className = "fresh-m " + cls; $("span", fm).textContent = text;
}

/* ---------- the workspace ---------- */
function render() { renderBar(); if (R.list) renderRail(); renderWork(); }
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
  const rows = rowsOf(S.scope), groups = new Set(rows.map(r => r.item.group_name)).size;
  const hero = el("div", "hero");
  hero.append(el("h1", null, "Desk Overview"), el("p", null, S.scope === "desk" ? "Desk Core: " + rows.length + " stocks shared by the whole team" : "My Watchlist: " + rows.length + (rows.length === 1 ? " stock" : " stocks") + " in " + groups + (groups === 1 ? " group" : " groups")));
  w.appendChild(hero);
  if (!rows.length) {
    const e = el("div", "empty-work"); e.style.marginTop = "20px";
    e.append(el("b", null, S.scope === "desk" ? "Desk Core is empty" : "Nothing here yet"), el("span", null, canEdit() ? "Use the search box in the Watchlist panel to add your first company. Prices, filings and news appear here." : "A desk admin adds the team's core names here."));
    w.appendChild(e); return;
  }
  const counts = { all: rows.length, today: rows.filter(r => r.fresh.total).length, filings: rows.filter(r => r.fresh.a).length, news: rows.filter(r => r.fresh.n).length };
  const dg = el("div", "digest"), left = el("div");
  left.append(el("div", "d-t", "Marketplace Digest"), el("div", "d-s", counts.today ? counts.today + " of " + rows.length + " stocks have a filing or headline in the last 24 hours" : "No new filings or headlines in the last 24 hours"));
  const chips = el("div", "chips"); chips.setAttribute("role", "group"); chips.setAttribute("aria-label", "Filter the digest");
  for (const [k, t] of [["all", "All"], ["today", "With updates today"], ["filings", "Filings"], ["news", "News"]]) {
    const c = el("button", "chip", t); c.type = "button"; c.setAttribute("aria-pressed", String(S.digest === k)); c.appendChild(el("b", null, String(counts[k])));
    c.addEventListener("click", () => { S.digest = k; renderWork(); }); chips.appendChild(c);
  }
  dg.append(left, chips); w.appendChild(dg);
  const shown = rows.filter(r => S.digest === "all" || (S.digest === "today" && r.fresh.total) || (S.digest === "filings" && r.fresh.a) || (S.digest === "news" && r.fresh.n));
  if (!shown.length) { const e = el("div", "empty-work"); e.append(el("b", null, "Nothing in this view"), el("span", null, "Choose All to see every stock.")); w.appendChild(e); return; }
  const grid = el("div", "cards");
  for (const r of sortRows(shown.slice())) grid.appendChild(cardEl(r));
  w.appendChild(grid);
}
function cardEl(r) {
  const s = r.stock, t = r.item.ticker, b = el("button", "card"); b.type = "button";
  b.setAttribute("aria-label", "Open " + (s && s.name ? s.name : t));
  const h = el("div", "c-h"), l = el("div");
  l.append(el("div", "c-n", s && s.name ? s.name : t), el("div", "c-s", [t, s ? exch(s) : "", s ? s.sector : ""].filter(Boolean).join(" · ")));
  h.appendChild(l);
  const br = S.briefs.get(t);
  if (br && br.catalyst_tag && br.catalyst_tag !== "No Update") h.appendChild(el("span", "tag", br.catalyst_tag));
  const p = el("div", "c-p"), pl = el("div");
  if (s && num(s.ltp) !== null) pl.append(el("div", "px", "₹ " + price(s.ltp)), el("div", "mv2 " + tone(r.chg), signed(r.chg)));
  else pl.append(el("div", "px none", "No price yet"), el("div", "fx", "Prices arrive after the next sync"));
  p.append(pl, spark(s ? s.sparkline_json : []));
  const fx = el("div", "fx", s ? "M-Cap " + crore(s.market_cap_cr) + " · P/E " + plain(s.pe) + " · ROCE " + pctOf(s.roce_pct) : "");
  const line = briefLine(t);
  b.append(h, p, fx, el("div", "ai" + (line ? "" : " none"), line || "No new filings or headlines in the last 3 days."));
  b.addEventListener("click", () => openStock(t));
  return b;
}

/* ---------- selected stock ---------- */
function chartEl(vals) {
  const v = (vals || []).map(num).filter(x => x !== null), wrap = el("div", "chwrap");
  if (v.length < 2) { wrap.appendChild(el("p", "mut", "The chart fills in after a few sessions of prices.")); return wrap; }
  const small = window.innerWidth <= 900;
  const W = small ? Math.max(300, window.innerWidth - 70) : Math.max(420, Math.min(720, Math.round((window.innerWidth - 424) * .6 - 42))), H = small ? 190 : 230, L = 50, Rr = 10, T = 12, B = 26, n = v.length;
  const lo = Math.min(...v), hi = Math.max(...v), pad = ((hi - lo) || hi * .02 || 1) * .08, a = lo - pad, b = hi + pad;
  const X = i => L + i / (n - 1) * (W - L - Rr), Y = x => T + (1 - (x - a) / (b - a)) * (H - T - B);
  const svg = sv("svg", { viewBox: "0 0 " + W + " " + H, class: "chart", role: "img", tabindex: "0", "aria-label": "Price over the last " + n + " sessions, from " + price(v[0]) + " to " + price(v[n - 1]) + ". Use the arrow keys to move along the line." });
  for (let k = 0; k < 4; k++) {
    const val = a + (b - a) * k / 3, y = Y(val);
    svg.appendChild(sv("line", { x1: L, x2: W - Rr, y1: y.toFixed(1), y2: y.toFixed(1), class: "grid" }));
    const tx = sv("text", { x: L - 8, y: (y + 4).toFixed(1), "text-anchor": "end" }); tx.textContent = nf0.format(val); svg.appendChild(tx);
  }
  const pts = v.map((x, i) => X(i).toFixed(1) + "," + Y(x).toFixed(1));
  svg.appendChild(sv("polygon", { points: pts.join(" ") + " " + X(n - 1).toFixed(1) + "," + (H - B) + " " + X(0).toFixed(1) + "," + (H - B), class: "area" }));
  svg.appendChild(sv("polyline", { points: pts.join(" "), class: "line" }));
  const t0 = sv("text", { x: L, y: H - 6 }); t0.textContent = (n - 1) + " sessions ago"; svg.appendChild(t0);
  const t1 = sv("text", { x: W - Rr, y: H - 6, "text-anchor": "end" }); t1.textContent = "Latest"; svg.appendChild(t1);
  const cross = sv("line", { x1: 0, x2: 0, y1: T, y2: H - B, class: "cross", visibility: "hidden" }), dot = sv("circle", { r: 4, cx: 0, cy: 0, fill: "#044f48", stroke: "#fff", "stroke-width": 2, visibility: "hidden" });
  svg.append(cross, dot);
  const tip = el("div", "ctip"); tip.hidden = true; wrap.append(svg, tip);
  const at = i => {
    i = Math.max(0, Math.min(n - 1, i));
    cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", X(i)); dot.setAttribute("cy", Y(v[i])); dot.setAttribute("visibility", "visible");
    tip.textContent = "₹ " + price(v[i]) + " · " + (i === n - 1 ? "latest" : (n - 1 - i) + (n - 1 - i === 1 ? " session ago" : " sessions ago"));
    tip.style.left = (X(i) / W * 100) + "%"; tip.style.top = (Y(v[i]) / H * 100) + "%"; tip.hidden = false; svg.dataset.i = i;
  };
  const off = () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); tip.hidden = true; };
  svg.addEventListener("pointermove", e => { const r = svg.getBoundingClientRect(); at(Math.round(((e.clientX - r.left) / r.width * W - L) / (W - L - Rr) * (n - 1))); });
  svg.addEventListener("pointerleave", off); svg.addEventListener("blur", off);
  svg.addEventListener("keydown", e => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); at((svg.dataset.i === undefined ? n - 1 : +svg.dataset.i) + (e.key === "ArrowLeft" ? -1 : 1)); } else if (e.key === "Escape") off(); });
  return wrap;
}
function rangeEl(title, lo, hi, cur) {
  lo = num(lo); hi = num(hi); cur = num(cur);
  const box = el("div", "range"), ok = lo !== null && hi !== null && hi > lo;
  const rl = el("div", "rl"); rl.append(el("span", null, title), el("span", null, ok && cur !== null ? "Now ₹ " + price(cur) : ""));
  const tr = el("div", "track"); tr.setAttribute("role", "img"); tr.setAttribute("aria-label", ok ? title + ": low " + price(lo) + ", high " + price(hi) + (cur !== null ? ", price " + price(cur) : "") : title + " not available");
  if (ok && cur !== null) { const m = el("i"); m.style.left = "calc(" + Math.max(0, Math.min(100, (cur - lo) / (hi - lo) * 100)).toFixed(1) + "% - 1px)"; tr.appendChild(m); }
  const rv = el("div", "rv"); rv.append(el("span", null, lo === null ? "—" : "₹ " + price(lo)), el("span", null, hi === null ? "—" : "₹ " + price(hi)));
  box.append(rl, tr, rv); return box;
}
function panel(title, sub) {
  const p = el("section", "panel"), h = el("div", "ph"); h.appendChild(el("h2", null, title)); if (sub) h.appendChild(sub instanceof Node ? sub : el("span", "sub", sub));
  const b = el("div", "pb"); p.append(h, b); return [p, b];
}
function citeEl(src, i) {
  const u = src && src.u ? safeHttp(src.u) : "", c = u ? link(String(i + 1), u, "cite") : el("span", "cite", String(i + 1));
  c.title = src && src.l ? src.l : ""; c.setAttribute("aria-label", "Source " + (i + 1) + (src && src.l ? ": " + src.l : "")); return c;
}
function briefEl(brief) {
  const box = el("div", "brief");
  const srcs = brief && Array.isArray(brief.sources_json) ? brief.sources_json : [];
  const bullets = brief && Array.isArray(brief.bullets) ? brief.bullets.filter(b => b && typeof b.t === "string" && Array.isArray(b.c)) : [];
  if (!brief || brief.catalyst_tag === "No Update" || !bullets.length) { box.appendChild(el("p", "mut", "No new filings or headlines in the last 3 days, so there is nothing to summarise.")); return box; }
  const ul = el("ul"), used = new Set();
  for (const b of bullets) {
    const li = el("li"); li.appendChild(document.createTextNode(b.t));
    for (const i of b.c) if (Number.isInteger(i) && srcs[i]) { used.add(i); li.appendChild(citeEl(srcs[i], i)); }
    ul.appendChild(li);
  }
  box.appendChild(ul);
  if (used.size) {
    const sl = el("div", "src");
    for (const i of [...used].sort((x, y) => x - y)) {
      const row = el("div"), u = srcs[i].u ? safeHttp(srcs[i].u) : "";
      row.appendChild(document.createTextNode("[" + (i + 1) + "] "));
      row.appendChild(u ? link(String(srcs[i].l || "Source"), u) : document.createTextNode(String(srcs[i].l || "Source")));
      row.appendChild(document.createTextNode(srcs[i].d ? " · " + srcs[i].d : "")); sl.appendChild(row);
    }
    box.appendChild(sl);
  }
  box.appendChild(el("p", "ai-note", "A short summary of the cited filings and headlines only. Open the source before you rely on it."));
  return box;
}
function annList(items) {
  const ul = el("ul", "feed");
  for (const a of items) {
    const li = el("li"), meta = el("div", "meta"), pdf = a.pdf_url ? safePdf(a.pdf_url) : "";
    meta.append(el("span", null, when(a.published_at)));
    if (a.category) meta.appendChild(el("span", "tag none", String(a.category).slice(0, 40)));
    li.append(meta, el("span", "ttl", a.title || "Announcement"));
    if (a.detail) li.appendChild(el("div", "det", String(a.detail).slice(0, 220)));
    if (pdf) li.appendChild(link("Open PDF", pdf, "pdf"));
    ul.appendChild(li);
  }
  return ul;
}
function renderStock(w) {
  const t = S.sel, s = S.stocks.get(t) || { ticker: t, name: t }, d = S.detail && S.detail.ticker === t && !S.detail.loading ? S.detail : null;
  const bk = el("button", "back"); bk.type = "button"; bk.append(icon("back"), document.createTextNode("Watchlist")); bk.addEventListener("click", () => { S.view = "overview"; document.body.dataset.m = "rail"; render(); window.scrollTo(0, 0); });
  w.appendChild(bk);
  const ch = chgOf(s), absChg = num(s.ltp) !== null && num(s.prev_close) !== null ? num(s.ltp) - num(s.prev_close) : null;
  const hd = el("div", "co-h"), hl = el("div");
  hl.appendChild(el("h1", null, s.name || t));
  const sub = el("div", "co-sub"); sub.appendChild(el("span", null, [t, exch(s), sectorLine(s)].filter(Boolean).join(" · ")));
  const links = [];
  const sc = s.screener_url ? hostOk(s.screener_url, /(^|\.)screener\.in$/) : ""; if (sc) links.push(["Screener", sc]);
  if (/^\d{6}$/.test(s.bse_code || "")) links.push(["BSE", "https://www.bseindia.com/stock-share-price/" + slug(s.name) + "/" + slug(t) + "/" + s.bse_code + "/"]);
  if (s.exchange === "NSE") links.push(["NSE", "https://www.nseindia.com/get-quotes/equity?symbol=" + encodeURIComponent(t)]);
  for (const [n, u] of links) sub.appendChild(link(n, u));
  hl.appendChild(sub);
  const pr = el("div", "co-px");
  pr.append(el("div", "px", num(s.ltp) !== null ? "₹ " + price(s.ltp) : "No price yet"));
  if (ch !== null) pr.appendChild(el("div", "mv2 " + tone(ch), (absChg > 0 ? "+" : absChg < 0 ? "−" : "") + nf2.format(Math.abs(absChg)) + "  (" + signed(ch) + ")"));
  if (stamp(s)) pr.appendChild(el("div", "stamp", stamp(s) + (s.quote_asof ? " · " + when(s.quote_asof) : "")));
  hd.append(hl, pr); w.appendChild(hd);

  const grid = el("div", "grid2"), main = el("div", "stack"), side = el("div", "stack");
  let [p, b] = panel("Price, last 30 sessions", "Daily closes"); b.appendChild(chartEl(s.sparkline_json)); main.appendChild(p);

  const brief = d ? d.brief : S.briefs.get(t) || null;
  const tagNode = brief && brief.catalyst_tag ? el("span", "tag" + (brief.catalyst_tag === "No Update" ? " none" : ""), brief.catalyst_tag) : null;
  [p, b] = panel("AI Marketplace Brief", tagNode || ""); b.appendChild(briefEl(brief)); main.appendChild(p);

  const anns = d ? d.anns : annsOf(t), isNse = a => a.pdf_url ? /(^|\.)nseindia\.(com|in)$/.test((() => { try { return new URL(a.pdf_url).hostname; } catch (e) { return ""; } })()) : a.source === "nse";
  [p, b] = panel("Exchange announcements", d ? "" : "Loading");
  const bse = anns.filter(a => !isNse(a)), nse = anns.filter(isNse);
  if (d && d.failed) b.appendChild(el("p", "mut", "Could not load the full list. Showing the last 3 days."));
  b.appendChild(el("h3", "sub-h", "BSE")); b.appendChild(bse.length ? annList(bse) : el("p", "mut", d ? "No BSE announcements recorded." : "Loading…"));
  b.appendChild(el("h3", "sub-h", "NSE")); b.appendChild(nse.length ? annList(nse) : el("p", "mut", d ? "No NSE announcements recorded." : "Loading…"));
  main.appendChild(p);

  const news = d ? d.news : newsOf(t);
  [p, b] = panel("News", d ? "" : "Loading");
  if (!news.length) b.appendChild(el("p", "mut", d ? "No recent headlines from the tracked outlets." : "Loading…"));
  else {
    const ul = el("ul", "feed");
    for (const n of news) {
      const li = el("li"), u = n.url ? safeHttp(n.url) : "", meta = el("div", "meta");
      meta.append(el("span", null, n.outlet || "News"), el("span", null, when(n.published_at)));
      li.appendChild(meta); li.appendChild(u ? link(n.title || "Headline", u, "ttl") : el("span", "ttl", n.title || "Headline"));
      if (n.snippet) li.appendChild(el("div", "det", String(n.snippet).slice(0, 220)));
      ul.appendChild(li);
    }
    b.appendChild(ul);
  }
  main.appendChild(p);

  [p, b] = panel("Range"); b.append(rangeEl("Today", s.day_low, s.day_high, s.ltp), rangeEl("52 weeks", s.w52_low, s.w52_high, s.ltp)); side.appendChild(p);
  [p, b] = panel("Fundamentals", s.fundamentals_asof ? "As of " + dayOf(s.fundamentals_asof) : "Not fetched yet");
  const dl = el("dl", "fund");
  for (const [k, v, txt] of [["Market cap", crore(s.market_cap_cr)], ["P/E", plain(s.pe)], ["ROE", pctOf(s.roe_pct)], ["ROCE", pctOf(s.roce_pct)], ["Volume", num(s.volume) === null ? "—" : nf0.format(num(s.volume))], ["Sector", s.sector || "—", 1]]) {
    const div = el("div"); div.append(el("dt", null, k), el("dd", txt ? "t" : "", v)); dl.appendChild(div);
  }
  b.appendChild(dl); side.appendChild(p);

  [p, b] = panel("My note", "Only you can see it");
  const mine = personalItem(t);
  if (mine) {
    const ta = el("textarea", "note-ta"); ta.maxLength = 280; ta.value = mine.notes || ""; ta.setAttribute("aria-label", "Your note on " + (s.name || t)); ta.placeholder = "Why you follow it, what to watch next";
    const f = el("div", "note-f"), cnt = el("span", null, ta.value.length + " / 280"), st = el("span", "mut"), sv2 = el("button", "btn sm solid", "Save note"); sv2.type = "button";
    ta.addEventListener("input", () => { cnt.textContent = ta.value.length + " / 280"; st.textContent = ""; });
    sv2.addEventListener("click", () => saveNote(mine, ta.value, st, sv2));
    const r2 = el("span"); r2.append(st); f.append(cnt, r2, sv2); b.append(ta, f);
  } else {
    b.appendChild(el("p", "mut", "This stock is on Desk Core. Add it to My Watchlist to keep a personal note."));
    const ab = el("button", "btn solid", "Add to My Watchlist"); ab.type = "button"; ab.addEventListener("click", () => addStock(t, CORE, "personal")); b.appendChild(ab);
  }
  side.appendChild(p);
  grid.append(main, side); w.appendChild(grid);
}

/* ---------- sign in, sign out, start ---------- */
function showLogin(msg) {
  $("#app").hidden = true; $("#login").hidden = false; document.body.dataset.m = "rail";
  const m = $("#login-msg"); m.textContent = msg || ""; m.className = "msg"; $("#pw").value = "";
  setTimeout(() => $("#em").focus(), 0);
}
async function start() {
  await loadAll();
  $("#login").hidden = true; $("#app").hidden = false;
  buildRail(); S.view = "overview"; S.sel = ""; document.body.dataset.m = "rail";
  S.lastPoll = Date.now(); render(); startPolling();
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
for (const b of document.querySelectorAll("#msw button")) b.addEventListener("click", () => setMobile(b.dataset.m));
let resizeTimer = 0, lastW = window.innerWidth;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { if (window.innerWidth !== lastW && !$("#app").hidden) { lastW = window.innerWidth; renderWork(); } }, 150); });
(async () => {
  let saved = "";
  try { saved = localStorage.getItem(SESSION_KEY) || ""; } catch (e) { /* storage unavailable */ }
  if (!saved) { showLogin(); return; }
  S.refresh = saved; S.keep = true;
  const ok = await refreshSession();
  if (!ok) { if ($("#login").hidden) showLogin("Can't reach the database. Try again."); return; }
  try { await start(); } catch (e) { showLogin(friendly(e)); }
})();
})();
