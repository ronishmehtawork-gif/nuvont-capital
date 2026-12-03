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
    CARD_MAX: 2         // facts on an overview card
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
    const unsupported = { id: "results", head: "Results layout not supported yet", short: "Results layout not supported yet", lines: [], src };
    if (fin.state !== "ok" || !Array.isArray(fin.p) || !fin.p.length || !fin.rows || typeof fin.rows !== "object") return unsupported;
    const p = fin.p, n = p.length - 1;
    const topKey = column(fin.rows, "Sales", p.length) ? "Sales" : column(fin.rows, "Revenue", p.length) ? "Revenue" : "";
    const npCol = column(fin.rows, "Net Profit", p.length);
    if (!topKey || !npCol) return unsupported;
    const marginKey = column(fin.rows, "OPM %", p.length) ? "OPM %" : column(fin.rows, "Financing Margin %", p.length) ? "Financing Margin %" : "";
    const pd = parsePeriod(p[n]), ly = pd ? shiftPeriod(pd, -12) : "", pq = pd ? shiftPeriod(pd, -3) : "";
    const lines = [];
    for (const [name, arr] of [[topKey, fin.rows[topKey]], ["Net profit", npCol]]) {
      const cur = arr[n];
      if (!isNum(cur)) continue;
      const cmp = (label, tag) => { const c = against(cur, arr, p, label); return c && Object.assign(c, { tag }); };
      lines.push(name + " " + cr(cur) + (pd ? tail([cmp(ly, "YoY"), cmp(pq, "QoQ")]) : ""));
    }
    if (marginKey) {
      const arr = fin.rows[marginKey], cur = arr[n];
      if (isNum(cur)) {
        const pick = (label, tag) => { const i = pd ? p.indexOf(label) : -1; return i < 0 ? null : { label, tag, cur, base: arr[i] }; };
        lines.push((marginKey === "OPM %" ? "OPM" : "Financing margin") + " " + pc(cur) + (pd ? marginTail([pick(ly, "YoY"), pick(pq, "QoQ")]) : ""));
      }
    }
    if (!lines.length) return null;
    const label = clean(p[n], 24), head = label ? "Results for the quarter ended " + label : "Results for the latest quarter";
    return { id: "results", head, short: head, lines, src,
      note: "YoY compares with the same quarter a year earlier, QoQ with the previous quarter. n.m. means the comparison is not meaningful: the earlier figure is zero, negative or missing, or the figure turned negative." };
  }
  function newlyReported(filings, now) {
    const hits = (Array.isArray(filings) ? filings : []).filter(f => f && typeof f === "object").map(f => ({ f, t: msOf(f.iso) }))
      .filter(x => isFinite(x.t) && now - x.t <= K.RESULT_DAYS * DAY && x.t - now <= DAY).sort((a, b) => b.t - a.t);
    if (!hits.length) return null;
    const { f } = hits[0], day = instantDay(f.iso);
    const lines = [clean(f.title, 160) || "Results filing"];
    if (hits.length > 1) lines.push(hits.length + " results filings in the last " + K.RESULT_DAYS + " days");
    return { id: "resnew", head: "Results filing dated " + day, short: "Newly reported: results filing dated " + day, badge: "Newly reported", lines,
      src: { text: (f.nse === true ? "NSE filing" : f.nse === false ? "BSE filing" : "Exchange filing") + " · " + day, href: typeof f.href === "string" ? f.href : "" } };
  }

  /* ----- price ----- */
  function quoteOk(q, now) { return q && isNum(q.ltp) && q.ltp > 0 && freshAt(now, q.asof); }
  const quoteSrc = q => ({ text: "Quote · " + (clean(q.label, 30) || "Latest") + " · " + instantDay(q.asof) });
  function moveFact(q, now) {
    if (!quoteOk(q, now) || !isNum(q.prev) || q.prev <= 0) return null;
    const chg = (q.ltp - q.prev) / q.prev * 100;
    if (Math.abs(chg) + EPS < K.MOVE_PCT) return null;
    const head = "Day move: " + N1.format(Math.abs(chg)) + "% " + (chg > 0 ? "higher" : "lower") + " than the previous close";
    return { id: "move", head, short: head, lines: ["Latest price " + rs(q.ltp) + " against a previous close of " + rs(q.prev) + "."], src: quoteSrc(q) };
  }
  function w52Fact(q, now) {
    if (!quoteOk(q, now) || !isNum(q.hi) || !isNum(q.lo) || q.lo <= 0 || q.hi <= q.lo || q.hi / q.lo - 1 < 2 * K.NEAR_PCT / 100) return null;
    const out = (side, hit, text, away) => ({ id: "w52", side, head: text, short: text, lines: ["Latest price " + rs(q.ltp) + "; 52-week " + side + " " + rs(side === "high" ? q.hi : q.lo) + (away ? "; " + away : "") + "."],
      src: { text: "Quote and 52-week range · " + (clean(q.label, 30) || "Latest") + " · " + instantDay(q.asof) }, hit });
    if (q.ltp >= q.hi) return out("high", true, "At or above its 52-week high of " + rs(q.hi), "");
    const dh = (q.hi - q.ltp) / q.hi * 100;
    if (dh <= K.NEAR_PCT + EPS) return out("high", true, "Within " + K.NEAR_PCT + "% of its 52-week high of " + rs(q.hi), N1.format(dh) + "% below the high");
    if (q.ltp <= q.lo) return out("low", true, "At or below its 52-week low of " + rs(q.lo), "");
    const dl = (q.ltp - q.lo) / q.lo * 100;
    if (dl <= K.NEAR_PCT + EPS) return out("low", true, "Within " + K.NEAR_PCT + "% of its 52-week low of " + rs(q.lo), N1.format(dl) + "% above the low");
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
    return { id: "hist", side, head, short: head, lines: ["Latest close " + rs(last) + " on " + dayText(s.d[n]) + ", against every earlier stored close from " + dayText(s.d[0]) + "."],
      src: { text: "Stored price history · " + dayText(s.d[0]) + " to " + dayText(s.d[n]) } };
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
    return { id: "vol", head, short: head + " (" + dayText(s.day) + ")", lines: ["Volume on " + dayText(s.day) + " was " + shares(s.v) + " shares against an average of " + shares(s.avgV) + " shares over the previous " + K.WINDOW + " sessions."], src: eodSrc(s) };
  }
  function delivFact(s, now) {
    if (!s || !freshDay(now, s.day) || !isNum(s.p) || !isNum(s.avgP) || s.p - s.avgP + EPS < K.DELIV_POINTS) return null;
    const head = "End-of-day delivery " + N1.format(s.p - s.avgP) + " percentage points higher than its average of the previous " + K.WINDOW + " sessions";
    return { id: "deliv", head, short: head + " (" + dayText(s.day) + ")", lines: ["Delivery on " + dayText(s.day) + " was " + pc(s.p) + " of traded shares against an average of " + pc(s.avgP) + " over the previous " + K.WINDOW + " sessions."], src: eodSrc(s) };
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
    return { id: "blocks", head, short: head, lines, note: "Buy and sell sides are totalled separately because one trade can be listed for both its buyer and its seller.", src: { text: "NSE block deals file" } };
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

  return { K, ORDER, build, pick, summary, summaryFromView, parsePeriod, shiftPeriod, dayText };
})();
if (typeof module !== "undefined" && module.exports) module.exports = WLFacts;
