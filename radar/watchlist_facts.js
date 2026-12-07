/* Watchlist Desk: the "What changed" facts.
   Pure functions: checked figures in, plain facts out. No page, no network, no storage, nothing logged.
   A fact is produced only from figures that are present and sane. Nothing is estimated, filled in or carried over from another period.
   Every threshold is a named constant in K. Wording is information only: higher / lower / unchanged, never advice or a verdict.
   The builder puts this file ahead of the page script, so the page still carries one script; Node loads it for the unit tests. */
const WLFacts = (() => {
  "use strict";
  const K = {
    MOVE_PCT: 5,        // a day move of at least this many percent from the previous close
    NEAR_PCT: 1,        // within this many percent of the stock's own 52-week high or low
    VOL_TIMES: 2,       // end-of-day volume at least this many times the previous sessions' average
    DELIV_POINTS: 15,   // delivery % at least this many percentage points above its own average
    WINDOW: 20,         // sessions in those averages
    RESULT_DAYS: 7,     // a results filing this recent is "newly reported"
    BLOCK_DAYS: 7,      // block deals this recent are listed
    FRESH_DAYS: 7,      // a quote, close or session older than this is not "what changed"
    MIN_CLOSES: 120,    // stored closes needed before "highest or lowest close in the stored history" means anything
    COMPANY_MAX: 3,     // facts on the company view
    CARD_MAX: 2,        // facts on an overview card
    DMA: [20, 50, 200], // moving averages on the Executive Snapshot, in daily closes
    RSI: 14,            // days in the relative strength index
    NEAR_HIGH_PCT: 3,   // "Near 52W High" on the Desk Overview: within this many percent of the 52-week high
    BAND_MAIN: 20,      // indicative band, percent of the previous close: a main-board stock
    BAND_SME: 5,        // and an SME stock
    DMA_GAP: 5          // most calendar days between two closes that still count as daily
  };
  const EPS = 1e-9;       // a figure exactly on a threshold counts, whatever the last binary digit says
  const ORDER = ["resnew", "results", "move", "hist", "w52", "vol", "deliv", "blocks"];
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const DAY = 864e5, IST_MS = 19800000;

  const isNum = v => typeof v === "number" && isFinite(v) && Math.abs(v) < 1e15;   // a figure beyond any real company is a bad figure, not a fact
  const fmt = d => new Intl.NumberFormat("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  const N0 = fmt(0), N1 = fmt(1), N2 = fmt(2), N4 = fmt(4);
  /* a minus sign only when something non-zero is shown; the proper minus character, as the rest of the page uses */
  const sgn = (v, f) => { const s = f.format(Math.abs(v)); return (v < 0 && /[1-9]/.test(s) ? "−" : "") + s; };
  const cr = v => "₹ " + sgn(v, Math.abs(v) >= 100 ? N0 : N2) + " Cr";        // results amounts: whole crores from 100, else two decimals
  const worth = v => "₹ " + (v >= 1 ? N2 : N4).format(v) + " Cr";              // a deal's value: two decimals, four under one crore
  const rs = v => "₹ " + N2.format(v);                                         // a per-share price stays in rupees
  const pc = v => sgn(v, N1) + "%";
  /* the big figure on a What changed card: a signed percentage (0.0% when it rounds to nothing), and the direction it points */
  const heroPct = v => Math.abs(v) < 0.05 ? "0.0%" : (v > 0 ? "+" : "−") + N1.format(Math.abs(v)) + "%";
  const toneOf = v => v >= 0.05 ? "up" : v <= -0.05 ? "down" : "flat";
  const shares = v => N0.format(Math.round(v));                                     // whole numbers, Indian digit grouping
  const clean = (s, n) => typeof s === "string" ? s.replace(/\s+/g, " ").trim().slice(0, n) : "";

  /* ----- dates: yyyymmdd integers, and instants read in Indian time ----- */
  const validDay = n => { if (!Number.isInteger(n) || n < 19900101 || n > 21001231) return false; const m = Math.floor(n / 100) % 100, d = n % 100; return m >= 1 && m <= 12 && d >= 1 && d <= 31; };
  const dayText = n => (n % 100) + " " + MON[Math.floor(n / 100) % 100 - 1] + " " + Math.floor(n / 10000);
  const dayNo = n => Math.floor(Date.UTC(Math.floor(n / 10000), Math.floor(n / 100) % 100 - 1, n % 100) / DAY);
  const istInt = ms => { const d = new Date(ms + IST_MS); return d.getUTCFullYear() * 10000 + (d.getUTCMonth() + 1) * 100 + d.getUTCDate(); };
  const isoInt = s => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(typeof s === "string" ? s : ""); return m ? +m[1] * 10000 + +m[2] * 100 + +m[3] : 0; };
  const ageOf = (now, n) => dayNo(istInt(now)) - dayNo(n);
  const freshDay = (now, n) => validDay(n) && ageOf(now, n) <= K.FRESH_DAYS && ageOf(now, n) >= -1;
  const msOf = iso => typeof iso === "string" ? Date.parse(iso) : NaN;
  const freshAt = (now, iso) => { const t = msOf(iso); return isFinite(t) && now - t <= K.FRESH_DAYS * DAY && t - now <= DAY; };
  const instantDay = iso => { const t = msOf(iso); return isFinite(t) ? dayText(istInt(t)) : ""; };

  /* ----- results ----- */
  const parsePeriod = s => { const m = /^([A-Z][a-z]{2}) (\d{4})$/.exec(typeof s === "string" ? s : ""); const i = m ? MON.indexOf(m[1]) : -1; return i < 0 ? null : { m: i, y: +m[2] }; };
  const shiftPeriod = (pd, months) => { const t = pd.y * 12 + pd.m + months; return MON[t - Math.floor(t / 12) * 12] + " " + Math.floor(t / 12); };
  const column = (rows, key, n) => rows && Array.isArray(rows[key]) && rows[key].length === n ? rows[key] : null;
  /* the same figure in an earlier period, found by the period's own label: not there = no comparison; there but unusable = "n.m." */
  function against(cur, arr, p, label) {
    const i = p.indexOf(label);
    if (i < 0) return null;
    const base = arr[i];
    if (!isNum(base)) return { label, base: null, nm: true };
    const nm = base <= 0 || cur < 0;
    return { label, base, nm, pct: nm ? null : (cur - base) / base * 100 };
  }
  const tail = list => list.filter(Boolean).map(c => {
    const v = c.nm ? "n.m." : Math.abs(c.pct) < 0.05 ? "unchanged" : N1.format(Math.abs(c.pct)) + "% " + (c.pct > 0 ? "higher" : "lower");
    return " · " + c.tag + " " + v + " (" + (c.base === null ? "—" : cr(c.base)) + ", " + c.label + ")";
  }).join("");
  const marginTail = list => list.filter(c => c && isNum(c.base)).map(c => {
    const d = c.cur - c.base;
    return " · " + c.tag + " " + (Math.abs(d) < 0.05 ? "unchanged" : N1.format(Math.abs(d)) + " percentage points " + (d > 0 ? "higher" : "lower")) + " (" + pc(c.base) + ", " + c.label + ")";
  }).join("");
  function resultsFact(fin) {
    if (!fin || typeof fin !== "object" || (fin.state !== "ok" && fin.state !== "unsupported")) return null;
    const src = { text: "Screener quarterly results" + (fin.asof && instantDay(fin.asof) ? " · updated " + instantDay(fin.asof) : "") };
    const unsupported = { id: "results", head: "Results layout not supported yet", short: "Results layout not supported yet", lines: [], src, hero: { v: "—", k: "Results", tone: "flat" }, ctx: "Results layout not supported yet" };
    if (fin.state !== "ok" || !Array.isArray(fin.p) || !fin.p.length || !fin.rows || typeof fin.rows !== "object") return unsupported;
    const p = fin.p, n = p.length - 1;
    const topKey = column(fin.rows, "Sales", p.length) ? "Sales" : column(fin.rows, "Revenue", p.length) ? "Revenue" : "";
    const npCol = column(fin.rows, "Net Profit", p.length);
    if (!topKey || !npCol) return unsupported;
    const marginKey = column(fin.rows, "OPM %", p.length) ? "OPM %" : column(fin.rows, "Financing Margin %", p.length) ? "Financing Margin %" : "";
    const pd = parsePeriod(p[n]), ly = pd ? shiftPeriod(pd, -12) : "", pq = pd ? shiftPeriod(pd, -3) : "";
    const lines = [], parts = [], cands = {};
    for (const [name, arr] of [[topKey, fin.rows[topKey]], ["Net profit", npCol]]) {
      const cur = arr[n];
      if (!isNum(cur)) continue;
      const cmp = (label, tag) => { const c = against(cur, arr, p, label); return c && Object.assign(c, { tag }); };
      const y = pd ? cmp(ly, "YoY") : null, q = pd ? cmp(pq, "QoQ") : null;
      cands[name] = { cur, y, q };
      parts.push(name + " " + cr(cur));
      lines.push(name + " " + cr(cur) + (pd ? tail([y, q]) : ""));
    }
    if (marginKey) {
      const arr = fin.rows[marginKey], cur = arr[n];
      if (isNum(cur)) {
        const pick = (label, tag) => { const i = pd ? p.indexOf(label) : -1; return i < 0 ? null : { label, tag, cur, base: arr[i] }; };
        const mlabel = marginKey === "OPM %" ? "OPM" : "Financing margin";
        parts.push(mlabel + " " + pc(cur));
        lines.push(mlabel + " " + pc(cur) + (pd ? marginTail([pick(ly, "YoY"), pick(pq, "QoQ")]) : ""));
      }
    }
    if (!lines.length) return null;
    const label = clean(p[n], 24), head = label ? "Results for the quarter ended " + label : "Results for the latest quarter";
    /* the hero is the first comparison that means something: Sales (Revenue for a bank) year on year, then net profit year on year, then the same two quarter on quarter;
       with none, the latest Sales (or net profit) amount itself */
    let hero = null;
    for (const [name, tag] of [[topKey, "y"], ["Net profit", "y"], [topKey, "q"], ["Net profit", "q"]]) {
      const c = cands[name] && cands[name][tag];
      if (c && !c.nm && isNum(c.pct)) { hero = { v: heroPct(c.pct), k: c.tag + " " + name, tone: toneOf(c.pct) }; break; }
    }
    if (!hero) for (const name of [topKey, "Net profit"]) if (cands[name]) { hero = { v: cr(cands[name].cur), k: name + (label ? ", quarter ended " + label : ""), tone: "flat" }; break; }
    return { id: "results", head, short: head, lines, src, hero, ctx: (label ? "Quarter ended " + label + " · " : "") + parts.join(" · "),
      note: "YoY compares with the same quarter a year earlier, QoQ with the previous quarter. n.m. means the comparison is not meaningful: the earlier figure is zero, negative or missing, or the figure turned negative." };
  }
  function newlyReported(filings, now) {
    const w = newestResult(filings, now);
    if (!w) return null;
    const day = instantDay(w.iso), lines = [w.title || "Results filing"];
    if (w.count > 1) lines.push(w.count + " results filings in the last " + K.RESULT_DAYS + " days");
    return { id: "resnew", head: "Results filing dated " + day, short: "Newly reported: results filing dated " + day, badge: "Newly reported", lines,
      hero: { v: day, k: "Results filing", tone: "flat" }, ctx: lines.join(" · "),
      src: { text: (w.nse === true ? "NSE filing" : w.nse === false ? "BSE filing" : "Exchange filing") + " · " + day, href: w.href } };
  }

  /* ----- Results at a Glance: the latest quarter of each stock as figures, one reference quarter for the list, and the sort ----- */
  const rankOf = pd => pd.y * 12 + pd.m;
  const labelOf = rank => MON[rank % 12] + " " + Math.floor(rank / 12);
  /* one stock: figures and comparisons by period label, or why there are none. Nothing is estimated or carried over from another quarter. */
  function glance(fin) {
    if (!fin || typeof fin !== "object" || (fin.state !== "ok" && fin.state !== "unsupported")) return { state: "none" };
    if (fin.state !== "ok" || !Array.isArray(fin.p) || !fin.p.length || !fin.rows || typeof fin.rows !== "object") return { state: "unsupported" };
    const p = fin.p, n = p.length - 1, pd = parsePeriod(p[n]);
    const topKey = column(fin.rows, "Sales", p.length) ? "Sales" : column(fin.rows, "Revenue", p.length) ? "Revenue" : "";
    const npCol = column(fin.rows, "Net Profit", p.length);
    if (!pd || !topKey || !npCol) return { state: "unsupported" };
    const ly = shiftPeriod(pd, -12), pq = shiftPeriod(pd, -3);
    const money = arr => { const cur = arr[n]; return isNum(cur) ? { cur, yoy: against(cur, arr, p, ly), qoq: against(cur, arr, p, pq) } : { cur: null, yoy: null, qoq: null }; };
    const marginKey = column(fin.rows, "OPM %", p.length) ? "OPM %" : column(fin.rows, "Financing Margin %", p.length) ? "Financing Margin %" : "";
    let margin = null;
    if (marginKey) {
      const arr = fin.rows[marginKey], cur = arr[n];
      const pick = label => { const i = p.indexOf(label); return i < 0 || !isNum(arr[i]) ? null : { label, base: arr[i], d: cur - arr[i] }; };
      margin = isNum(cur) ? { cur, yoy: pick(ly), qoq: pick(pq) } : { cur: null, yoy: null, qoq: null };
    }
    return { state: "ok", period: pd ? p[n] : "", rank: rankOf(pd), label: labelOf(rankOf(pd)), topKey, top: money(fin.rows[topKey]), np: money(npCol), marginKey, margin };
  }
  /* the latest quarter that more than half of the stocks on the list have reported: the middle of their latest quarters, newest first */
  function reference(ranks) {
    const r = (Array.isArray(ranks) ? ranks : []).filter(Number.isInteger).sort((a, b) => b - a);
    return r.length ? r[Math.floor(r.length / 2)] : null;
  }
  /* the newest results filing inside the window, and how many there were */
  function newestResult(filings, now) {
    const hits = (Array.isArray(filings) ? filings : []).filter(f => f && typeof f === "object").map(f => ({ f, t: msOf(f.iso) }))
      .filter(x => isFinite(x.t) && now - x.t <= K.RESULT_DAYS * DAY && x.t - now <= DAY).sort((a, b) => b.t - a.t);
    return hits.length ? { t: hits[0].t, iso: hits[0].f.iso, title: clean(hits[0].f.title, 160), href: typeof hits[0].f.href === "string" ? hits[0].f.href : "", nse: hits[0].f.nse, count: hits.length } : null;
  }
  /* items: [{ ticker, name, fin: the stock's checked results input, filings: its results filings }] -> { ref, refLabel, reported, rows } */
  function glanceRows(items, now) {
    const rows = (Array.isArray(items) ? items : []).filter(x => x && typeof x === "object").map(x => {
      const g = glance(x.fin);
      return { ticker: String(x.ticker || ""), name: clean(x.name, 120) || String(x.ticker || ""), g, newly: newestResult(x.filings, now) };
    });
    const ref = reference(rows.filter(r => r.g.state === "ok").map(r => r.g.rank));
    for (const r of rows) {
      r.status = r.g.state === "ok" ? (r.g.rank >= ref ? "reported" : "awaiting") : r.g.state;
      r.latest = r.g.state === "ok" ? r.g.label : "";
      r.refLabel = ref === null ? "" : labelOf(ref);
    }
    return { ref, refLabel: ref === null ? "" : labelOf(ref), reported: rows.filter(r => r.status === "reported").length, rows };
  }
  const figure = (r, key) => {
    if (r.status !== "reported") return null;
    const g = r.g, c = x => x && !x.nm && isNum(x.pct) ? x.pct : null;
    switch (key) {
      case "sales": return isNum(g.top.cur) ? g.top.cur : null;
      case "np": return isNum(g.np.cur) ? g.np.cur : null;
      case "salesyoy": return c(g.top.yoy);
      case "salesqoq": return c(g.top.qoq);
      case "npyoy": return c(g.np.yoy);
      case "npqoq": return c(g.np.qoq);
      case "margin": return g.margin && isNum(g.margin.cur) ? g.margin.cur : null;
      case "marginyoy": return g.margin && g.margin.yoy ? g.margin.yoy.d : null;
      case "marginqoq": return g.margin && g.margin.qoq ? g.margin.qoq.d : null;
      default: return null;
    }
  };
  const STATUS_RANK = { reported: 0, awaiting: 1, unsupported: 2, none: 3 };
  const SORTS = ["new", "name", "sales", "np", "salesyoy", "salesqoq", "npyoy", "npqoq", "margin", "marginyoy", "marginqoq"];
  /* "new" (the default): reported before awaiting, the newest quarter first, a results filing in the last 7 days first, then net profit YoY.
     A figure that is missing is always last, whichever way the column is sorted. dir is "desc" or "asc". */
  function sortGlance(rows, key, dir) {
    const k = SORTS.includes(key) ? key : "new", sign = dir === "asc" ? 1 : -1, byName = (a, b) => a.name.localeCompare(b.name) || a.ticker.localeCompare(b.ticker);
    const nulls = (x, y) => x === null && y === null ? 0 : x === null ? 1 : y === null ? -1 : null;
    return rows.slice().sort((a, b) => {
      if (k === "name") return (dir === "desc" ? -1 : 1) * byName(a, b);
      if (k !== "new") { const n = nulls(figure(a, k), figure(b, k)); return n !== null ? n || byName(a, b) : sign * (figure(a, k) - figure(b, k)) || byName(a, b); }
      const sr = STATUS_RANK[a.status] - STATUS_RANK[b.status];
      if (sr) return sr;
      if (a.status === "reported" || a.status === "awaiting") {
        if (a.g.rank !== b.g.rank) return b.g.rank - a.g.rank;
        if (a.status === "reported") {
          const na = a.newly ? a.newly.t : null, nb = b.newly ? b.newly.t : null;
          if (na !== nb) { const n = nulls(na, nb); if (n !== null) return n; return nb - na; }
          const n = nulls(figure(a, "npyoy"), figure(b, "npyoy"));
          if (n !== null) { if (n) return n; } else if (figure(a, "npyoy") !== figure(b, "npyoy")) return figure(b, "npyoy") - figure(a, "npyoy");
        }
      }
      return byName(a, b);
    });
  }
  /* the words for one comparison; the page only places them. main is the headline of the cell, sub the earlier figure it was worked from. */
  const sp = v => Math.abs(v) < 0.05 ? "unchanged" : (v > 0 ? "+" : "−") + N1.format(Math.abs(v)) + "%";
  const spp = v => Math.abs(v) < 0.05 ? "unchanged" : (v > 0 ? "+" : "−") + N1.format(Math.abs(v)) + " pp";
  const NONE = { main: "—", sub: "", none: true, nm: false, tone: "" };
  function moneyCmp(c) {
    if (!c) return NONE;
    if (c.nm) return { main: "n.m.", sub: c.base === null ? "No figure for " + c.label : cr(c.base) + " · " + c.label, none: false, nm: true, tone: "" };
    return { main: sp(c.pct), sub: cr(c.base) + " · " + c.label, none: false, nm: false, tone: c.pct >= 0.05 ? "pos" : c.pct <= -0.05 ? "neg" : "" };
  }
  function marginCmp(c) {
    if (!c) return NONE;
    return { main: spp(c.d), sub: pc(c.base) + " · " + c.label, none: false, nm: false, tone: c.d >= 0.05 ? "pos" : c.d <= -0.05 ? "neg" : "" };
  }
  function glanceText(r) {
    const g = r.g;
    if (r.status === "none") return { status: "none", quarter: "No stored results", sub: "" };
    if (r.status === "unsupported") return { status: "unsupported", quarter: "Results layout not supported yet", sub: "" };
    if (r.status === "awaiting") return { status: "awaiting", quarter: "Awaiting " + r.refLabel, sub: "Latest stored quarter " + g.label };
    const m = (x, label) => ({ label, value: isNum(x.cur) ? cr(x.cur) : "—", neg: isNum(x.cur) && x.cur < 0, yoy: moneyCmp(x.yoy), qoq: moneyCmp(x.qoq) });
    const out = { status: "reported", quarter: g.label, sub: "", top: m(g.top, g.topKey), np: m(g.np, "Net profit") };
    if (g.margin) out.margin = { label: g.marginKey === "OPM %" ? "OPM" : "Financing margin", value: isNum(g.margin.cur) ? pc(g.margin.cur) : "—", yoy: marginCmp(g.margin.yoy), qoq: marginCmp(g.margin.qoq) };
    else out.margin = { label: "OPM", value: "—", yoy: NONE, qoq: NONE };
    return out;
  }
  /* plain numbers for the export: crores and percentages to two places, nothing else; a comparison that is not meaningful is blank, with the reason in notes */
  const r2 = v => isNum(v) ? Number(v.toFixed(2)) : null;
  function glanceNumbers(r) {
    const out = { status: r.status, quarter: r.status === "reported" ? r.g.label : "", latest: r.latest, notes: [] };
    if (r.status !== "reported") return out;
    const g = r.g, pct = (c, what) => { if (!c) return null; if (c.nm) { out.notes.push(what + " n.m."); return null; } return r2(c.pct); };
    out.sales = r2(g.top.cur); out.salesLabel = g.topKey;
    out.salesYoy = pct(g.top.yoy, g.topKey + " YoY"); out.salesQoq = pct(g.top.qoq, g.topKey + " QoQ");
    out.np = r2(g.np.cur);
    out.npYoy = pct(g.np.yoy, "Net profit YoY"); out.npQoq = pct(g.np.qoq, "Net profit QoQ");
    out.marginLabel = g.marginKey === "OPM %" ? "OPM %" : g.marginKey ? "Financing Margin %" : "";
    out.margin = g.margin ? r2(g.margin.cur) : null;
    out.marginYoy = g.margin && g.margin.yoy ? r2(g.margin.yoy.d) : null; out.marginQoq = g.margin && g.margin.qoq ? r2(g.margin.qoq.d) : null;
    return out;
  }

  /* ----- price ----- */
  function quoteOk(q, now) { return q && isNum(q.ltp) && q.ltp > 0 && freshAt(now, q.asof); }
  const quoteSrc = q => ({ text: "Quote · " + (clean(q.label, 30) || "Latest") + " · " + instantDay(q.asof) });
  /* the day's move is always the last price against the PREVIOUS CLOSE, the figure NSE, BSE and every broker show (never a multi-day figure): one rule for every card and cue */
  function moveFact(q, now) {
    if (!quoteOk(q, now) || !isNum(q.prev) || q.prev <= 0) return null;
    const chg = (q.ltp - q.prev) / q.prev * 100;
    if (Math.abs(chg) + EPS < K.MOVE_PCT) return null;
    const head = "Day move: " + N1.format(Math.abs(chg)) + "% " + (chg > 0 ? "higher" : "lower") + " than the previous close";
    const line = "Latest price " + rs(q.ltp) + " against a previous close of " + rs(q.prev) + ".";
    return { id: "move", head, short: head, lines: [line], src: quoteSrc(q), hero: { v: heroPct(chg), k: "Day move", tone: toneOf(chg) }, ctx: line };
  }
  function w52Fact(q, now) {
    if (!quoteOk(q, now) || !isNum(q.hi) || !isNum(q.lo) || q.lo <= 0 || q.hi <= q.lo || q.hi / q.lo - 1 < 2 * K.NEAR_PCT / 100) return null;
    const out = (side, hit, text, away, hv, hk) => { const line = "Latest price " + rs(q.ltp) + "; 52-week " + side + " " + rs(side === "high" ? q.hi : q.lo) + (away ? "; " + away : "") + ".";
      return { id: "w52", side, head: text, short: text, lines: [line], src: { text: "Quote and 52-week range · " + (clean(q.label, 30) || "Latest") + " · " + instantDay(q.asof) }, hit,
        hero: { v: hv, k: hk, tone: "flat" }, ctx: line }; };
    if (q.ltp >= q.hi) return out("high", true, "At or above its 52-week high of " + rs(q.hi), "", rs(q.ltp), "at or above its 52W high");
    const dh = (q.hi - q.ltp) / q.hi * 100;
    if (dh <= K.NEAR_PCT + EPS) return out("high", true, "Within " + K.NEAR_PCT + "% of its 52-week high of " + rs(q.hi), N1.format(dh) + "% below the high", N1.format(dh) + "%", "off its 52W high");
    if (q.ltp <= q.lo) return out("low", true, "At or below its 52-week low of " + rs(q.lo), "", rs(q.ltp), "at or below its 52W low");
    const dl = (q.ltp - q.lo) / q.lo * 100;
    if (dl <= K.NEAR_PCT + EPS) return out("low", true, "Within " + K.NEAR_PCT + "% of its 52-week low of " + rs(q.lo), N1.format(dl) + "% above the low", N1.format(dl) + "%", "above its 52W low");
    return null;
  }
  function histFact(s, now) {
    if (!s || !Array.isArray(s.d) || !Array.isArray(s.px) || s.d.length !== s.px.length || s.px.length < K.MIN_CLOSES) return null;
    const n = s.px.length - 1, last = s.px[n];
    if (!isNum(last) || last <= 0 || !freshDay(now, s.d[n]) || !validDay(s.d[0])) return null;
    let hi = -Infinity, lo = Infinity;
    for (let i = 0; i < n; i++) {
      const x = s.px[i];
      if (!isNum(x) || x <= 0 || !validDay(s.d[i]) || (i && s.d[i] <= s.d[i - 1])) return null;
      if (x > hi) hi = x;
      if (x < lo) lo = x;
    }
    if (s.d[n] <= s.d[n - 1]) return null;
    // the stored all-time figures are a second guard: a peak the series no longer holds (older closes are kept weekly) is never overtaken silently
    const athOk = !(isNum(s.ath) && s.ath > 0) || last >= s.ath - EPS, atlOk = !(isNum(s.atl) && s.atl > 0) || last <= s.atl + EPS;
    const side = last > hi && athOk ? "high" : last < lo && atlOk ? "low" : "";
    if (!side) return null;
    const head = "Latest close is the " + (side === "high" ? "highest" : "lowest") + " close in the stored price history";
    const line = "Latest close " + rs(last) + " on " + dayText(s.d[n]) + ", against every earlier stored close from " + dayText(s.d[0]) + ".";
    return { id: "hist", side, head, short: head, lines: [line], src: { text: "Stored price history · " + dayText(s.d[0]) + " to " + dayText(s.d[n]) },
      hero: { v: rs(last), k: side === "high" ? "highest stored close" : "lowest stored close", tone: "flat" }, ctx: line };
  }

  /* ----- volume and delivery: the end-of-day figures against the previous sessions' own average ----- */
  function summary(rows) {
    if (!Array.isArray(rows) || rows.length < K.WINDOW + 1) return null;
    const last = rows[rows.length - 1], prev = rows.slice(-(K.WINDOW + 1), -1);
    if (!last || !validDay(last.day)) return null;
    const mean = f => prev.every(r => r && isNum(r[f])) ? prev.reduce((a, r) => a + r[f], 0) / prev.length : null;
    return { day: last.day, v: isNum(last.v) ? last.v : null, avgV: mean("v"), p: isNum(last.p) ? last.p : null, avgP: mean("p") };
  }
  /* the optional read-only database view carries the same five figures, worked out in the database */
  function summaryFromView(r) {
    if (!r || typeof r !== "object") return null;
    const x = k => { const v = typeof r[k] === "number" ? r[k] : typeof r[k] === "string" && r[k].trim() !== "" ? Number(r[k]) : NaN; return isFinite(v) && v >= 0 ? v : null; };
    const day = isoInt(r.session_on), p = x("delivery_pct"), ap = x("avg_delivery_20");
    return validDay(day) ? { day, v: x("volume"), avgV: x("avg_volume_20"), p: p !== null && p <= 100 ? p : null, avgP: ap !== null && ap <= 100 ? ap : null } : null;
  }
  const eodSrc = s => ({ text: "NSE end-of-day file · End of day · " + dayText(s.day) });
  function volFact(s, now) {
    if (!s || !freshDay(now, s.day) || !isNum(s.v) || !isNum(s.avgV) || s.avgV <= 0 || s.v + EPS < K.VOL_TIMES * s.avgV) return null;
    const head = "End-of-day volume " + N1.format(s.v / s.avgV) + " times the average of the previous " + K.WINDOW + " sessions";
    const line = "Volume on " + dayText(s.day) + " was " + shares(s.v) + " shares against an average of " + shares(s.avgV) + " shares over the previous " + K.WINDOW + " sessions.";
    return { id: "vol", head, short: head + " (" + dayText(s.day) + ")", lines: [line], src: eodSrc(s), hero: { v: N1.format(s.v / s.avgV) + "x", k: K.WINDOW + "D volume", tone: "up" }, ctx: line };
  }
  function delivFact(s, now) {
    if (!s || !freshDay(now, s.day) || !isNum(s.p) || !isNum(s.avgP) || s.p - s.avgP + EPS < K.DELIV_POINTS) return null;
    const head = "End-of-day delivery " + N1.format(s.p - s.avgP) + " percentage points higher than its average of the previous " + K.WINDOW + " sessions";
    const line = "Delivery on " + dayText(s.day) + " was " + pc(s.p) + " of traded shares against an average of " + pc(s.avgP) + " over the previous " + K.WINDOW + " sessions.";
    return { id: "deliv", head, short: head + " (" + dayText(s.day) + ")", lines: [line], src: eodSrc(s), hero: { v: "+" + N1.format(s.p - s.avgP) + " pp", k: "delivery vs " + K.WINDOW + "D avg", tone: "up" }, ctx: line };
  }

  /* ----- block deals: buy side and sell side are totalled apart, because one trade can be listed for both its buyer and its seller ----- */
  function blocksFact(rows, now, days) {
    if (!Array.isArray(rows)) return null;
    const span = Number.isInteger(days) && days >= 1 && days <= 60 ? days : K.BLOCK_DAYS;
    const since = istInt(now - span * DAY), sums = { BUY: { n: 0, q: 0, v: 0, blank: 0 }, SELL: { n: 0, q: 0, v: 0, blank: 0 } };
    let latest = 0;
    for (const r of rows) {
      if (!r || typeof r !== "object" || (r.side !== "BUY" && r.side !== "SELL") || !isNum(r.qty) || r.qty <= 0) continue;
      const d = isoInt(r.day);
      if (!validDay(d) || d < since) continue;
      const o = sums[r.side]; o.n++; o.q += r.qty; if (isNum(r.val) && r.val >= 0) o.v += r.val; else o.blank++;
      if (d > latest) latest = d;
    }
    if (!sums.BUY.n && !sums.SELL.n) return null;
    const lines = [];
    for (const [k, t] of [["BUY", "Buy side"], ["SELL", "Sell side"]]) {
      const o = sums[k];
      if (!o.n) continue;
      lines.push(t + ": " + o.n + (o.n === 1 ? " deal" : " deals") + " · " + shares(o.q) + " shares · " + (o.blank < o.n ? worth(Math.round(o.v * 1e4) / 1e4) : "value not given") + (o.blank && o.blank < o.n ? " · " + o.blank + " without a price" : ""));
    }
    const head = "Block deals in the last " + span + " days · latest " + dayText(latest);
    /* the hero is one side's own total (never the two added): the side with the larger value; when no value is given, the number of deals */
    const side = [["BUY", "Buy side"], ["SELL", "Sell side"]].map(([k, t]) => ({ t, o: sums[k] })).filter(x => x.o.n && x.o.blank < x.o.n).sort((a, b) => b.o.v - a.o.v)[0];
    const total = sums.BUY.n + sums.SELL.n;
    const hero = side ? { v: worth(Math.round(side.o.v * 1e4) / 1e4), k: side.t + " block deals", tone: "flat" } : { v: String(total), k: (total === 1 ? "block deal" : "block deals") + ", value not given", tone: "flat" };
    return { id: "blocks", head, short: head, lines, note: "Buy and sell sides are totalled separately because one trade can be listed for both its buyer and its seller.", src: { text: "NSE block deals file" },
      hero, ctx: "Last " + span + " days, latest " + dayText(latest) + " · " + [["BUY", "Buy side"], ["SELL", "Sell side"]].filter(([k]) => sums[k].n).map(([k, t]) => t + " " + sums[k].n + (sums[k].n === 1 ? " deal" : " deals")).join(", ") };
  }

  /* ----- Executive Snapshot: figures worked out from the stored data, never estimated ----- */
  /* A moving average is the plain mean of the last n daily closes. The stored price history is daily for roughly the last year and weekly before that,
     so only the unbroken run of daily closes at the end counts: a window that would reach into the weekly part, or that holds fewer than n closes (a
     recent listing), has no average ("—"), never a mean of mixed spacing. Daily means no gap of more than DMA_GAP calendar days between closes
     (a long weekend with a market holiday is four or five) and a calendar span in proportion to n. */
  const dmaDays = (n) => Math.ceil(n * 1.6) + 10;
  function dma(s) {
    const items = K.DMA.map(n => ({ n, value: null, closes: 0 }));
    const out = { asof: 0, run: 0, items };
    if (!s || !Array.isArray(s.d) || !Array.isArray(s.px) || s.d.length !== s.px.length || !s.d.length) return out;
    let run = 0, later = 0;
    for (let i = s.d.length - 1; i >= 0; i--) {
      const x = s.px[i], d = s.d[i];
      if (!isNum(x) || x <= 0 || !validDay(d)) break;
      if (run) { const gap = dayNo(later) - dayNo(d); if (gap < 1 || gap > K.DMA_GAP) break; }
      run++; later = d;
    }
    const last = s.d.length - 1;
    out.run = run; out.asof = run ? s.d[last] : 0;
    for (const it of items) {
      it.closes = Math.min(run, it.n);
      if (run < it.n) continue;
      if (dayNo(s.d[last]) - dayNo(s.d[last - it.n + 1]) > dmaDays(it.n)) continue;
      let sum = 0;
      for (let i = last - it.n + 1; i <= last; i++) sum += s.px[i];
      it.value = sum / it.n;
    }
    return out;
  }
  /* ----- Technicals and pivot levels: plain arithmetic on stored figures, never estimated, never a signal. A dash means the stored data is not enough. ----- */
  /* the index of the first close of the unbroken run of daily closes that ends the series (the same rule as the moving averages), -1 when there is none */
  function dailyStart(s) {
    if (!s || !Array.isArray(s.d) || !Array.isArray(s.px) || s.d.length !== s.px.length || !s.d.length) return -1;
    let run = 0, later = 0, i = s.d.length - 1;
    for (; i >= 0; i--) {
      const x = s.px[i], d = s.d[i];
      if (!isNum(x) || x <= 0 || !validDay(d)) break;
      if (run) { const gap = dayNo(later) - dayNo(d); if (gap < 1 || gap > K.DMA_GAP) break; }
      run++; later = d;
    }
    return i + 1;
  }
  /* Wilder's relative strength index over n daily closes (14 unless asked): the first average is the plain mean of the first n changes, then each is smoothed
     with the next change. Needs n + 1 unbroken daily closes; fewer give no value. Returns { value, closes, asof }. */
  function rsi(s, n) {
    n = n || K.RSI;
    const from = dailyStart(s);
    if (from < 0) return { value: null, closes: 0, asof: 0 };
    const px = s.px.slice(from), run = px.length;
    if (run < n + 1) return { value: null, closes: run, asof: run ? s.d[s.d.length - 1] : 0 };
    let g = 0, l = 0;
    for (let i = 1; i <= n; i++) { const c = px[i] - px[i - 1]; if (c > 0) g += c; else l -= c; }
    g /= n; l /= n;
    for (let i = n + 1; i < run; i++) { const c = px[i] - px[i - 1]; g = (g * (n - 1) + (c > 0 ? c : 0)) / n; l = (l * (n - 1) + (c < 0 ? -c : 0)) / n; }
    const value = l === 0 ? (g === 0 ? 50 : 100) : 100 - 100 / (1 + g / l);
    return { value, closes: run, asof: s.d[s.d.length - 1] };
  }
  /* classic pivot levels from one session's high, low and close; null unless the three are sane (low above zero, close between low and high).
     A level at or below zero is not a price and comes back null. */
  function pivots(h, l, c) {
    if (![h, l, c].every(isNum) || l <= 0 || h < l || c < l || c > h) return null;
    const p = (h + l + c) / 3, pos = v => v > 0 ? v : null;
    return { p, r1: pos(2 * p - l), s1: pos(2 * p - h), r2: pos(p + (h - l)), s2: pos(p - (h - l)), r3: pos(h + 2 * (p - l)), s3: pos(l - 2 * (h - p)) };
  }
  /* the latest COMPLETED session's high, low and close, for the pivot levels. From the stored daily bars when they carry highs and lows (an index or a commodity): the
     newest bar that is not today's session while the market is open. Otherwise from the quote itself once its session is over (the market is shut, or the quote is
     from an earlier day). Returns { h, l, c, day, src } or null: an older session is never substituted when the newest one has no high or low. */
  function lastSession(stock, ser, now, open, forming) {
    const today = istInt(now);
    if (ser && Array.isArray(ser.h) && Array.isArray(ser.l) && ser.h.length === ser.d.length && ser.l.length === ser.d.length) {
      for (let i = ser.d.length - 1; i >= 0; i--) {
        const d = ser.d[i];
        if ((d === today && open) || (forming && i === ser.d.length - 1)) continue;   // `forming`: a market that trades most of the day, whose newest bar is rarely a finished session
        const h = ser.h[i], l = ser.l[i], c = ser.px[i];
        return validDay(d) && isNum(h) && isNum(l) && isNum(c) ? { h, l, c, day: d, src: "bars" } : null;
      }
      return null;
    }
    if (stock && isNum(stock.day_high) && isNum(stock.day_low) && isNum(stock.ltp)) {
      const t = msOf(stock.quote_asof), qd = isFinite(t) ? istInt(t) : 0;
      if (qd && (qd < today || !open)) return { h: stock.day_high, l: stock.day_low, c: stock.ltp, day: qd, src: "quote" };
    }
    return null;
  }
  /* the indicative band around the previous close: 5 percent for an SME stock, 20 for a main-board one. The exchange sets each stock's actual limit (2, 5, 10 or 20),
     so this is only the widest band, said as such on the page. */
  function band(prev, small) {
    if (!isNum(prev) || prev <= 0) return null;
    const pct = small ? K.BAND_SME : K.BAND_MAIN;
    return { pct, lo: prev * (1 - pct / 100), hi: prev * (1 + pct / 100) };
  }
  /* a day's move from the PREVIOUS CLOSE, the way NSE, BSE and every broker show it: { abs, pct } where abs is rupees for a stock, points for an index and the unit's own figure for a commodity,
     and pct is percent of the previous close. Null (shown as a dash) when the last price or the previous close is missing or not above zero. Today's open is never put in its place,
     and the workers clear a previous close that is not from the last session, so a stale figure cannot reach this sum. */
  function dayChange(s) {
    const f = v => v === null || v === undefined || v === "" ? NaN : Number(v);
    const l = s ? f(s.ltp) : NaN, p = s ? f(s.prev_close) : NaN;
    if (!isNum(l) || l <= 0 || !isNum(p) || p <= 0) return null;
    return { abs: l - p, pct: (l - p) / p * 100 };
  }
  /* the four Market Movers from a list of { t, chg, ltp, hi, lo, vol, avg }: the top gainer and top loser (only a stock that actually rose, or fell), the one nearest
     its 52-week high (within NEAR_HIGH_PCT), and the biggest volume against its 20-session average (at least VOL_TIMES). Ties go to the smaller symbol. */
  function movers(list) {
    const rows = (Array.isArray(list) ? list : []).filter(r => r && typeof r.t === "string");
    const best = (items, key, dir) => items.reduce((m, r) => !m || dir * (key(r) - key(m)) > 0 || (key(r) === key(m) && r.t < m.t) ? r : m, null);
    const up = rows.filter(r => isNum(r.chg) && r.chg > 0), down = rows.filter(r => isNum(r.chg) && r.chg < 0);
    const near = rows.map(r => ({ r, f: fromHigh(r.hi, r.lo, r.ltp) })).filter(x => x.f && x.f.pct <= K.NEAR_HIGH_PCT);
    const spike = rows.filter(r => isNum(r.vol) && isNum(r.avg) && r.avg > 0 && r.vol / r.avg >= K.VOL_TIMES);
    const n = best(near.map(x => ({ t: x.r.t, pct: x.f.pct, r: x.r })), x => -x.pct, 1);
    return {
      gainer: best(up, r => r.chg, 1), loser: best(down, r => r.chg, -1),
      near: n ? { t: n.t, pct: n.pct, ltp: n.r.ltp } : null,
      spike: (m => m ? { t: m.t, times: m.vol / m.avg, vol: m.vol } : null)(best(spike, r => r.vol / r.avg, 1))
    };
  }
  /* Sales (or Revenue for a bank) and Net Profit over the latest four quarters when four consecutive quarters are stored, else the latest quarter alone; EPS the same way.
     Every figure carries its own basis and period label, so the page can say exactly what it is showing. */
  function latestResults(fin) {
    const none = { state: "none" };
    if (!fin || typeof fin !== "object" || fin.state !== "ok" || !Array.isArray(fin.p) || !fin.p.length || !fin.rows || typeof fin.rows !== "object") return none;
    const p = fin.p, n = p.length - 1, pd = parsePeriod(p[n]);
    const four = !!pd && n >= 3 && [1, 2, 3].every(k => p[n - k] === shiftPeriod(pd, -3 * k));
    const one = (arr) => {
      if (!Array.isArray(arr) || arr.length !== p.length) return null;
      if (four && [0, 1, 2, 3].every(k => isNum(arr[n - k]))) return { value: arr[n] + arr[n - 1] + arr[n - 2] + arr[n - 3], basis: "ttm", period: p[n] };
      return isNum(arr[n]) ? { value: arr[n], basis: "quarter", period: p[n] } : null;
    };
    const topKey = column(fin.rows, "Sales", p.length) ? "Sales" : column(fin.rows, "Revenue", p.length) ? "Revenue" : "";
    const mKey = column(fin.rows, "OPM %", p.length) ? "OPM %" : column(fin.rows, "Financing Margin %", p.length) ? "Financing Margin %" : "";
    const m = mKey ? fin.rows[mKey][n] : null;
    return { state: "ok", period: clean(p[n], 24), topKey, top: topKey ? one(fin.rows[topKey]) : null, np: one(fin.rows["Net Profit"]), eps: one(fin.rows["EPS in Rs"]),
      marginKey: mKey, margin: isNum(m) ? { value: m, basis: "quarter", period: p[n] } : null };
  }
  /* how far the latest price is below the stock's own 52-week high; at is true when the price is at or above the stored high */
  function fromHigh(hi, lo, ltp) {
    if (!isNum(hi) || !isNum(lo) || !isNum(ltp) || hi <= 0 || lo <= 0 || ltp <= 0 || hi < lo) return null;
    return ltp >= hi ? { pct: 0, at: true } : { pct: (hi - ltp) / hi * 100, at: false };
  }
  /* the plain mean volume of the latest WINDOW sessions; fewer than that, or a missing volume among them, means no average */
  function avgVolume(rows) {
    if (!Array.isArray(rows) || rows.length < K.WINDOW) return null;
    const w = rows.slice(-K.WINDOW);
    return w.every(r => r && isNum(r.v) && r.v >= 0) ? { value: w.reduce((a, r) => a + r.v, 0) / K.WINDOW, sessions: K.WINDOW, through: w[w.length - 1].day } : null;
  }
  /* the latest delivery % against the mean of the WINDOW sessions before it (the same comparison the "What changed" rule uses) */
  function delivery(rows) {
    if (!Array.isArray(rows) || !rows.length) return null;
    const last = rows[rows.length - 1];
    if (!last || !validDay(last.day)) return null;
    const prev = rows.length > K.WINDOW ? rows.slice(-(K.WINDOW + 1), -1) : [];
    const avg = prev.length === K.WINDOW && prev.every(r => r && isNum(r.p)) ? prev.reduce((a, r) => a + r.p, 0) / K.WINDOW : null;
    return { day: last.day, p: isNum(last.p) && last.p >= 0 && last.p <= 100 ? last.p : null, avgP: avg, sessions: K.WINDOW };
  }

  /* ----- everything one stock has, in the order the panel lists it ----- */
  function build(ctx, opts) {
    const c = ctx && typeof ctx === "object" ? ctx : {}, now = c.now;
    if (!isNum(now)) return [];
    const skip = new Set(opts && Array.isArray(opts.skip) ? opts.skip : []);
    const f = {
      resnew: newlyReported(c.filings, now), results: resultsFact(c.fin), move: moveFact(c.quote, now), hist: histFact(c.series, now), w52: w52Fact(c.quote, now),
      vol: volFact(c.activity, now), deliv: delivFact(c.activity, now), blocks: blocksFact(c.blocks, now, c.blockDays)
    };
    if (f.hist && f.w52 && f.hist.side === f.w52.side) f.w52 = null;   // the longer-lived extreme says it better
    return ORDER.filter(id => f[id] && !skip.has(id)).map(id => f[id]);
  }
  const pick = (list, n) => list.slice(0, n);

  /* ----- Team call-outs: the wording rules, written once here and once in sql/watchlist_callouts.sql (a test keeps the two identical) -----
     The database is the judge. This copy only lets the page warn a member before they save, so a refused note never costs a round trip. */
  const CO = (() => {
    const TOPICS = [["results", "Results"], ["orders", "Orders"], ["concall", "Concall"], ["governance", "Governance"], ["action", "Corporate action"],
      ["rating", "Rating"], ["clarify", "To clarify"], ["block", "Block deal"], ["news", "News"], ["other", "Other"]];
    const NOTE_MIN = 3, NOTE_MAX = 280, OPEN_MAX = 30, VISIBLE_DAYS = 30, KEEP_DAYS = 180;
    const R = String.raw;
    // one pattern per line, in the same order as callout_has_advice in the SQL file; \b here is \y there
    const ADVICE_PARTS = [
      R`\b(buy|sell)(ing)?\s+(now|today|tomorrow|immediately|aggressively|this\s+(stock|dip)|the\s+dips?|on\s+(dips?|rise|rises|rally|rallies|decline|declines|weakness|strength))\b`,
      R`\b(buy|sell)(ing)?\s+(below|above|near|around)\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]`,
      R`\b(should|ought\s+to|time\s+to|better\s+to|worth|advise\s+to|advised\s+to|recommend(ed)?\s+to|suggest(ed)?\s+to)\s+(buy|buying|sell|selling|accumulate|accumulating|short|shorting)\b(?![\s-]*back)`,
      R`\b(strong|top|best|good|great|safe|sure|fresh)\s*(buy|sell|hold)\b(?!-?\s*off)`,
      R`\b(buy|sell|hold|accumulate)\s+(rating|call|recommendation)\b`,
      R`\b(i|we)\s+(recommend|advise|suggest)\b`,
      R`\brecommend(ation|ations|ed)?\s*[:-]?\s*(to\s+)?(buy|sell|hold|accumulate)\b`,
      R`\b(target\s+price|price\s+target)\b`,
      R`\btarget\s*(of|:|=|at)\s*(rs\.?\s*|₹\s*|inr\s*)[0-9]`,
      R`\btp\s*(of|:|=)?\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]{2,}`,
      R`\b(stop[\s-]*loss|stoploss)\b`,
      R`\bsl\s*(:|=|at)\s*(rs\.?\s*|₹\s*|inr\s*)?[0-9]`,
      R`\b(accumulation\s+zone|book\s+profits?|exit\s+now|go\s+(long|short)|enter\s+(long|short)|add\s+on\s+(dips?|declines?))\b`,
      R`\b(guaranteed|assured|sure[\s-]*shot|risk[\s-]*free)\s+(returns?|profits?|gains?)\b`,
      R`\bmulti[\s-]*bagger\b`
    ];
    const ADVICE_SRC = ADVICE_PARTS.join("|");
    const ADVICE_RE = new RegExp(ADVICE_SRC, "i");
    const tidy = v => String(v == null ? "" : v).replace(/\s+/g, " ").trim();
    const adviceFound = v => ADVICE_RE.test(String(v == null ? "" : v));
    // "" when the note can be posted, else the first reason it cannot: short, long, advice (length is counted in characters, as the database does)
    const noteIssue = v => { const t = tidy(v), n = Array.from(t).length; return n < NOTE_MIN ? "short" : n > NOTE_MAX ? "long" : adviceFound(t) ? "advice" : ""; };
    const topicLabel = k => { const t = TOPICS.find(x => x[0] === k); return t ? t[1] : "Other"; };
    const isTopic = k => TOPICS.some(x => x[0] === k);
    const ms = iso => { const n = new Date(iso).getTime(); return isFinite(n) ? n : 0; };
    /* the list members see by default: open, written in the last 30 days, newest first */
    const visible = (rows, now) => rows.filter(r => r && !r.archived_at && now - ms(r.created_at) <= VISIBLE_DAYS * DAY).sort((a, b) => ms(b.created_at) - ms(a.created_at) || b.id - a.id);
    /* call-outs by other members, still open, newer than the member's last visit (null: never visited, so every one counts) */
    const fresh = (rows, uid, seen, now) => visible(rows, now).filter(r => r.user_id !== uid && ms(r.created_at) > (seen || 0));
    return { TOPICS, NOTE_MIN, NOTE_MAX, OPEN_MAX, VISIBLE_DAYS, KEEP_DAYS, ADVICE_SRC, adviceFound, tidy, noteIssue, topicLabel, isTopic, visible, fresh };
  })();

  /* ----- the profile figures: funding, cash flow and ownership, from the compact blocks the workers store (sql/watchlist_profile.sql) -----
     A block is {"p": [period, ...], "r": {line: [figure or null, ...]}}. Only the named lines are read, only lists of the right length, only finite figures:
     anything else is left out, never repaired. Nothing here is a verdict: amounts, sums, ratios and shares, each with the period it belongs to. */
  const PROF_PERIODS = 16;
  const own = (o, k) => !!o && typeof o === "object" && Object.prototype.hasOwnProperty.call(o, k);
  function block(b, labels) {
    if (!b || typeof b !== "object" || !Array.isArray(b.p) || b.p.length < 1 || b.p.length > PROF_PERIODS || !b.r || typeof b.r !== "object") return null;
    const p = b.p.map(x => clean(x, 12));
    if (p.some(x => !x)) return null;
    const r = {};
    for (const k of labels) if (own(b.r, k) && Array.isArray(b.r[k]) && b.r[k].length === p.length) r[k] = b.r[k].map(v => isNum(v) ? v : null);
    return Object.keys(r).length ? { p, r } : null;
  }
  const cellAt = (a, i) => a && isNum(a[i]) ? a[i] : null;
  const round2 = v => Math.round(v * 100) / 100;
  /* how the company is funded: a company's borrowings against its equity capital plus reserves; a bank's deposits and borrowing */
  function funding(balance) {
    const b = block(balance, ["Equity Capital", "Reserves", "Borrowings", "Borrowing", "Deposits", "Total Liabilities"]);
    if (!b) return { state: "none" };
    const bank = !!b.r.Deposits, debt = b.r.Borrowings || b.r.Borrowing || null;
    const rows = b.p.map((period, i) => {
      const ec = cellAt(b.r["Equity Capital"], i), rs = cellAt(b.r.Reserves, i), bor = cellAt(debt, i), worth = ec !== null && rs !== null ? ec + rs : null;
      return { period, worth, borrowings: bor, deposits: cellAt(b.r.Deposits, i), liabilities: cellAt(b.r["Total Liabilities"], i),
               de: !bank && bor !== null && worth !== null && worth > 0 ? bor / worth : null };
    });
    let k = rows.length - 1;
    while (k >= 0 && rows[k].worth === null && rows[k].borrowings === null && rows[k].deposits === null) k--;
    if (k < 0) return { state: "none" };
    const latest = rows[k];
    return { state: "ok", bank, period: latest.period, latest, rows: rows.slice(Math.max(0, k - 5), k + 1),
             deState: bank ? "bank" : latest.borrowings === null || latest.worth === null ? "na" : latest.worth > 0 ? "ok" : "nm" };
  }
  /* ----- the balance sheet: both halves, the six snapshot tiles and the working-capital reading. Everything comes from the stored sheet (rupees crore) and the stock's own
     quote; nothing is fetched here and nothing is stored. A figure whose inputs are missing is null, never estimated. ----- */
  const BAL_LIAB = ["Equity Capital", "Reserves", "Deposits", "Borrowings", "Borrowing", "Other Liabilities", "Total Liabilities"];
  const BAL_ASSET = ["Fixed Assets", "CWIP", "Investments", "Other Assets", "Total Assets"];
  const BAL_SUB = { Borrowings: ["Long-Term Borrowings", "Short-Term Borrowings"], Borrowing: ["Long-Term Borrowings", "Short-Term Borrowings"], "Other Liabilities": ["Trade Payables"],
    "Fixed Assets": ["Gross Block"], "Other Assets": ["Cash & Equivalents", "Trade Receivables", "Inventories"] };
  const SCHED_LINES = ["Long-Term Borrowings", "Short-Term Borrowings", "Trade Payables", "Gross Block", "Cash & Equivalents", "Trade Receivables", "Inventories"];
  const yearOf = p => { const m = /^([A-Za-z]{3}) (\d{4})/.exec(typeof p === "string" ? p : ""); return m ? { m: m[1], y: Number(m[2]) } : null; };
  const nextYear = (a, b) => { const x = yearOf(a), y = yearOf(b); return !!x && !!y && x.m === y.m && y.y - x.y === 1; };
  const pctChg = (cur, prev) => isNum(cur) && isNum(prev) && prev > 0 ? (cur - prev) / prev * 100 : null;
  function balanceSheet(fin, q) {
    const bal = fin && typeof fin === "object" ? fin.balance : null, b = block(bal, BAL_LIAB.concat(BAL_ASSET));
    if (!b) return { state: "none" };
    const sb = bal && bal.s && typeof bal.s === "object" ? block(bal.s, SCHED_LINES) : null, sched = {};
    if (sb) for (const k of Object.keys(sb.r)) sched[k] = b.p.map(per => { const j = sb.p.indexOf(per); return j >= 0 ? cellAt(sb.r[k], j) : null; });
    const debtKey = b.r.Borrowings ? "Borrowings" : b.r.Borrowing ? "Borrowing" : null, bank = !!b.r.Deposits;
    const at = (k, i) => (b.r[k] ? cellAt(b.r[k], i) : null), sc = (k, i) => (sched[k] ? cellAt(sched[k], i) : null);
    const worthAt = i => { const e = at("Equity Capital", i), r = at("Reserves", i); return isNum(e) && isNum(r) ? e + r : null; };
    let i = b.p.length - 1;
    while (i >= 0 && worthAt(i) === null && at("Total Assets", i) === null && at("Total Liabilities", i) === null) i--;
    if (i < 0) return { state: "none" };
    const j = i > 0 && nextYear(b.p[i - 1], b.p[i]) ? i - 1 : -1, period = b.p[i];
    const price = q && isNum(q.ltp) && q.ltp > 0 ? q.ltp : null, cap = q && isNum(q.cap) && q.cap > 0 ? q.cap : null;
    const ann = fin && fin.annual ? block(fin.annual, ["Sales", "Revenue", "Expenses"]) : null;
    const annAt = (k, per) => { const x = ann && ann.r[k] ? ann.p.indexOf(per) : -1; return x >= 0 ? cellAt(ann.r[k], x) : null; };
    const sales = annAt("Sales", period) !== null ? annAt("Sales", period) : annAt("Revenue", period), expenses = annAt("Expenses", period);
    const worth = worthAt(i), prevWorth = j >= 0 ? worthAt(j) : null, debt = debtKey ? at(debtKey, i) : null;
    const fa = at("Fixed Assets", i), cw = at("CWIP", i), fa0 = j >= 0 ? at("Fixed Assets", j) : null, cw0 = j >= 0 ? at("CWIP", j) : null;
    const inv = at("Investments", i), assets = at("Total Assets", i);
    /* the house formulas use the AVERAGE of the opening and closing balance (asset turnover, receivable, inventory and payable days): used when the column before is exactly a year earlier, else the closing balance, and the page says which */
    const mean = (cur, prev) => j >= 0 && isNum(cur) && isNum(prev) ? { v: (cur + prev) / 2, avg: true } : { v: cur, avg: false };
    const aT = mean(assets, j >= 0 ? at("Total Assets", j) : null);
    const bv = fin && isNum(fin.book_value) && fin.book_value > 0 ? fin.book_value : null;
    const tiles = {
      worth: { value: worth, prev: prevWorth, yoy: pctChg(worth, prevWorth), period },
      de: { state: bank ? "bank" : debt === null || worth === null ? "na" : worth > 0 ? "ok" : "nm", value: debt !== null && worth !== null && worth > 0 ? debt / worth : null, debt, bank },
      capex: { cwip: cw, fixed: isNum(fa) && isNum(cw) ? fa + cw : null, yoy: isNum(fa) && isNum(cw) && isNum(fa0) && isNum(cw0) ? pctChg(fa + cw, fa0 + cw0) : null },
      invest: { value: inv, pctAssets: isNum(inv) && isNum(assets) && assets > 0 ? inv / assets * 100 : null },
      turnover: { value: isNum(sales) && sales > 0 && isNum(aT.v) && aT.v > 0 ? sales / aT.v : null, sales, assets: aT.v, avg: aT.avg, basis: annAt("Sales", period) !== null ? "Sales" : "Revenue" },
      pb: bv !== null && price !== null ? { value: price / bv, basis: "price" } : cap !== null && worth !== null && worth > 0 ? { value: cap / worth, basis: "cap" } : { value: null, basis: "none" }
    };
    /* the working-capital reading needs the breakdowns Screener's expandable rows give (read for watched stocks); without them it says so and shows nothing */
    const cash = sc("Cash & Equivalents", i), recv = sc("Trade Receivables", i), stock = sc("Inventories", i), pay = sc("Trade Payables", i);
    const ls = sc("Long-Term Borrowings", i), ss = sc("Short-Term Borrowings", i);
    const borrow = isNum(ls) && isNum(ss) ? ls + ss : debt, cost = isNum(expenses) && expenses > 0 ? expenses : null, costBasis = cost !== null ? "operating expenses" : "sales";
    const base = cost !== null ? cost : isNum(sales) && sales > 0 ? sales : null, days = m => isNum(m.v) && m.v >= 0 && base !== null ? m.v / base * 365 : null;
    const rcv = mean(recv, j >= 0 ? sc("Trade Receivables", j) : null), stk = mean(stock, j >= 0 ? sc("Inventories", j) : null), pyb = mean(pay, j >= 0 ? sc("Trade Payables", j) : null);
    const wc = { state: sb ? "ok" : "none", period, cash, borrowings: borrow, netDebt: isNum(borrow) && isNum(cash) ? borrow - cash : null,
      cashInvPct: isNum(cash) && isNum(inv) && cap !== null ? (cash + inv) / cap * 100 : null,
      recDays: isNum(rcv.v) && isNum(sales) && sales > 0 && rcv.v >= 0 ? rcv.v / sales * 365 : null, invDays: days(stk), payDays: days(pyb), recAvg: rcv.avg, invAvg: stk.avg, payAvg: pyb.avg, costBasis };
    const rowsOf = keys => keys.filter(k => b.r[k]).map(k => ({ k, v: b.r[k], sub: (BAL_SUB[k] || []).filter(x => sched[x] && sched[x].some(isNum)).map(x => ({ k: x, v: sched[x] })) }));
    return { state: "ok", p: b.p, period, bank, liab: rowsOf(BAL_LIAB), asset: rowsOf(BAL_ASSET), hasAssets: BAL_ASSET.some(k => b.r[k]), hasSched: !!sb && Object.keys(sched).length > 0, tiles, wc };
  }
  /* cash flow of the latest stored year, and operating cash flow against the net profit of the same year when both are positive ("n.m." when not, blank when the year's profit is not stored) */
  function cashTrail(cash, annual) {
    const c = block(cash, ["Operating", "Investing", "Financing", "Net Cash Flow"]);
    if (!c) return { state: "none" };
    const ap = annual && Array.isArray(annual.p) ? annual.p : null, anp = annual && annual.r && own(annual.r, "Net Profit") && Array.isArray(annual.r["Net Profit"]) ? annual.r["Net Profit"] : null;
    const profit = period => { const j = ap && anp && anp.length === ap.length ? ap.indexOf(period) : -1; return j >= 0 && isNum(anp[j]) ? anp[j] : null; };
    const rows = c.p.map((period, i) => {
      const op = cellAt(c.r.Operating, i), pat = profit(period);
      return { period, operating: op, investing: cellAt(c.r.Investing, i), financing: cellAt(c.r.Financing, i), net: cellAt(c.r["Net Cash Flow"], i), pat,
               ratio: op !== null && pat !== null && op > 0 && pat > 0 ? op / pat : null };
    });
    let k = rows.length - 1;
    while (k >= 0 && rows[k].operating === null && rows[k].investing === null && rows[k].financing === null && rows[k].net === null) k--;
    if (k < 0) return { state: "none" };
    const latest = rows[k];
    return { state: "ok", period: latest.period, latest, rows: rows.slice(Math.max(0, k - 5), k + 1),
             ratioState: latest.pat === null || latest.operating === null ? "na" : latest.ratio !== null ? "ok" : "nm" };
  }
  /* who holds the shares: the latest period's split (the quarterly table, else the yearly one) and both tables for the panel */
  const HOLD_PARTS = ["Promoters", "FIIs", "DIIs", "Government", "Public"], HOLDERS = "No. of Shareholders";
  const shiftLabel = (label, months) => { const pd = parsePeriod(label); return pd ? shiftPeriod(pd, months) : ""; };
  /* a share's change in percentage points against the same table's column for the period `months` earlier, found by its label ("Sep 2026" and "Jun 2026" for a quarter back);
     no column with that label, or a blank in it, means no change is claimed */
  function shareDelta(blk, i, k, months) {
    const j = blk.p.indexOf(shiftLabel(blk.p[i], months)), cur = cellAt(blk.r[k], i), base = j >= 0 ? cellAt(blk.r[k], j) : null;
    return cur !== null && base !== null && base >= 0 && base <= 100.5 ? { d: round2(cur - base), base, label: blk.p[j] } : null;
  }
  function ownership(sh) {
    if (!sh || typeof sh !== "object") return { state: "none" };
    const q = block(sh.q, HOLD_PARTS.concat(HOLDERS)), y = block(sh.y, HOLD_PARTS.concat(HOLDERS)), main = q || y;
    if (!main) return { state: "none" };
    let i = main.p.length - 1;
    while (i >= 0 && !HOLD_PARTS.some(k => main.r[k] && main.r[k][i] !== null && main.r[k][i] >= 0 && main.r[k][i] <= 100.5)) i--;
    if (i < 0) return { state: "none" };
    const parts = HOLD_PARTS.map(k => ({ k, pct: cellAt(main.r[k], i) })).filter(x => x.pct !== null && x.pct >= 0 && x.pct <= 100.5);
    for (const x of parts) { x.qoq = q ? shareDelta(main, i, x.k, -3) : null; x.yoy = shareDelta(main, i, x.k, -12); }
    const h = cellAt(main.r[HOLDERS], i);
    return { state: "ok", q, y, period: main.p[i], view: q ? "q" : "y", parts, total: round2(parts.reduce((m, x) => m + x.pct, 0)), holders: h !== null && h >= 0 ? Math.round(h) : null, named: namedHolders(sh.n) };
  }
  /* the named holders the workers store beside the shareholding pattern: {"p": the period they are as at, "q": the quarter before it, "at": when read,
     "g": {"Promoters": [[name, percent, percent a quarter earlier or null], ...], "FIIs": [...], ...}}. Up to NAMED_MAX a group, names cut to NAME_MAX characters;
     a row that does not fit is left out, never repaired. null when the stock has none stored; total 0 when it was read and Screener named nobody ("m": 1 when
     Screener had no investor answer for it at all). */
  const NAMED_MAX = 10, NAME_MAX = 80;
  function namedHolders(n) {
    if (!n || typeof n !== "object" || Array.isArray(n)) return null;
    const p = clean(n.p, 12);
    if (!p || !n.g || typeof n.g !== "object" || Array.isArray(n.g)) return null;
    const groups = [];
    for (const k of HOLD_PARTS) {
      const arr = own(n.g, k) && Array.isArray(n.g[k]) ? n.g[k] : [], rows = [];
      for (const r of arr) {
        if (!Array.isArray(r) || r.length < 2) continue;
        const name = clean(r[0], NAME_MAX), pct = r[1], base = r.length > 2 ? r[2] : null;
        if (!name || !isNum(pct) || pct < 0 || pct > 100.5) continue;
        const ok = isNum(base) && base >= 0 && base <= 100.5;
        rows.push({ name, pct, base: ok ? base : null, d: ok ? round2(pct - base) : null });
        if (rows.length >= NAMED_MAX) break;
      }
      if (rows.length) groups.push({ k, rows });
    }
    return { p, q: clean(n.q, 12), at: typeof n.at === "string" && isFinite(Date.parse(n.at)) ? n.at : "", groups, total: groups.reduce((a, g) => a + g.rows.length, 0), missing: n.m === 1 };
  }
  /* two names are the same holder only when they match letter for letter once case, punctuation, "&" and a leading "the" are set aside: no guessing between similar fund names */
  const nameKey = v => clean(v, 160).toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim().replace(/^the /, "");
  /* block deals in the last `days` days for the Ownership panel: each side totalled apart, the deals newest first, and each deal's client matched to a named holder when the names are identical */
  function blockWindow(rows, now, days, named) {
    if (!Array.isArray(rows)) return null;
    const span = Number.isInteger(days) && days >= 1 && days <= 180 ? days : 90, since = istInt(now - span * DAY);
    const holders = new Map();
    if (named && Array.isArray(named.groups)) for (const g of named.groups) for (const r of g.rows) { const key = nameKey(r.name); if (key && !holders.has(key)) holders.set(key, { group: g.k, pct: r.pct }); }
    const sums = { BUY: { n: 0, q: 0, v: 0, blank: 0 }, SELL: { n: 0, q: 0, v: 0, blank: 0 } }, deals = [];
    for (const r of rows) {
      if (!r || typeof r !== "object" || (r.side !== "BUY" && r.side !== "SELL") || !isNum(r.qty) || r.qty <= 0) continue;
      const d = isoInt(r.day);
      if (!validDay(d) || d < since) continue;
      const o = sums[r.side]; o.n++; o.q += r.qty; if (isNum(r.val) && r.val >= 0) o.v += r.val; else o.blank++;
      const client = clean(r.client, 160), m = client ? holders.get(nameKey(client)) : null;
      deals.push({ day: d, side: r.side, client, qty: r.qty, px: isNum(r.px) && r.px > 0 ? r.px : null, val: isNum(r.val) && r.val >= 0 ? r.val : null, match: m || null });
    }
    for (const k of ["BUY", "SELL"]) sums[k].v = Math.round(sums[k].v * 1e4) / 1e4;
    deals.sort((a, b) => b.day - a.day);
    return { days: span, sums, deals, total: deals.length };
  }

  return { K, ORDER, CO, build, pick, summary, summaryFromView, parsePeriod, shiftPeriod, dayText, glance, reference, newestResult, glanceRows, sortGlance, glanceText, glanceNumbers, SORTS, labelOf,
    dma, dailyStart, rsi, pivots, lastSession, band, dayChange, balanceSheet, movers, latestResults, fromHigh, avgVolume, delivery, funding, cashTrail, ownership, namedHolders, nameKey, blockWindow, shareDelta, HOLD_PARTS, HOLDERS, NAMED_MAX };
})();
if (typeof module !== "undefined" && module.exports) module.exports = WLFacts;
