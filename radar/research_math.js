/* Research Desk maths. Pure functions, no page access: the browser runs them, and the tests run the same file in Node.
   Conventions (all amounts in Rs crore):
   - A ratio whose base is zero, negative or missing is null; the page prints null as "n.m." (not meaningful).
   - A line that does not apply (EBITDA or working-capital days for a bank, say) is flagged in M.na and printed "n.a.".
   - EBITDA = profit before tax + finance costs + depreciation, the house workbook's convention (so it includes other income); a statement
     may carry its own "ebitda" line, which wins. Margins are on revenue from operations.
   - Averages: opening and closing balance where the previous full year exists, else the closing balance.
   - ROCE = (PBT + finance costs) / capital employed, capital employed = total assets - current liabilities, or equity + borrowings when the
     statement has no current-liabilities line. ROE = PAT / equity.
   - DuPont (3-factor) = PAT margin x asset turnover x financial leverage, all on the same averages, so it equals ROE exactly.
   - Periods: a full fiscal year (FY26) is compared only with the full year before it. A part-year column (Q1 FY27, H1 FY27, a month-end such as Dec 2025,
     or a year that ends after the filing date) is compared only with the same part of the year before, when the document prints it; it is never set against a full year,
     and return, turnover and working-capital-day ratios, which need a whole year of flow, are not worked out for it.
   - Valuation is arithmetic on stated inputs: no forecast, no target price, no verdict. */
const RM = (() => {
  const isN = x => typeof x === "number" && Number.isFinite(x);
  const pos = x => isN(x) && x > 0;
  const div = (a, b) => (isN(a) && pos(b) ? a / b : null);
  const pc = (a, b) => { const q = div(a, b); return q == null ? null : q * 100; };
  const days = (a, b) => { const q = div(a, b); return q == null ? null : q * 365; };
  const idx = rows => { const m = {}; for (const r of rows || []) if (r && r.k && Array.isArray(r.v)) m[r.k] = r.v; return m; };
  const at = (m, k, i) => { const a = m[k]; return a && isN(a[i]) ? a[i] : null; };
  const has = (m, k) => Array.isArray(m[k]);
  const sumOf = (m, keys, i) => { let t = 0, any = false; for (const k of keys) { const v = at(m, k, i); if (v != null) { t += v; any = true; } } return any ? t : null; };
  const DEBT = ["bor_nc", "bor_c", "borrowings"];
  const CASH = ["cash", "bank_other", "liquid_inv"];
  const PAY = ["pay_msme", "pay_other", "payables"];

  /* ---- periods: what each column covers, and which earlier column it can fairly be set against ---- */
  const MON_NO = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 };
  /* asOfMs is the filing date: a column labelled FY27 in a document filed in 2026 cannot be a whole year, because FY27 ends on 31 March 2027 */
  function periodInfo(label, asOfMs) {
    const s = String(label == null ? "" : label).trim();
    let m = /^FY(\d{2})$/.exec(s);
    if (m) {
      const fyN = Number(m[1]), open = isN(asOfMs) && Date.UTC(2000 + fyN, 2, 31) > asOfMs;
      return { label: s, kind: open ? "part" : "fy", fy: fyN, key: open ? "FY" : "" };
    }
    m = /^(Q[1-4]|H[12]) FY(\d{2})$/.exec(s);
    if (m) return { label: s, kind: "part", fy: Number(m[2]), key: m[1] };
    m = /^([A-Za-z]{3}) (\d{4})$/.exec(s);
    if (m && MON_NO[m[1].toLowerCase()]) {
      const mo = MON_NO[m[1].toLowerCase()], yr = Number(m[2]), fyN = (mo <= 3 ? yr : yr + 1) % 100;
      return mo === 3 ? { label: s, kind: "fy", fy: fyN, key: "" } : { label: s, kind: "part", fy: fyN, key: m[1].toLowerCase() };
    }
    return { label: s, kind: "fy", fy: null, key: "" };
  }
  /* the index of the column a column is fairly compared with, or -1: a full year with the full year before it, a part-year with the same part of the year before */
  function priorIndex(info, i) {
    const x = info[i];
    if (!x || x.fy == null || x.key === "FY") return -1;
    return info.findIndex(y => y.kind === x.kind && y.key === x.key && y.fy === x.fy - 1);
  }

  function metrics(fin, asOfMs) {
    const P = (fin && fin.periods) || [], n = P.length, ent = (fin && fin.entity) || "corporate", corp = ent === "corporate";
    const info = P.map(p => periodInfo(p, asOfMs)), prior = info.map((_, i) => priorIndex(info, i)), part = info.map(x => x.kind === "part");
    const fyIdx = info.map((x, i) => (x.kind === "fy" ? i : -1)).filter(i => i >= 0), last = fyIdx.length ? fyIdx[fyIdx.length - 1] : n - 1;
    const fyOnly = f => per(i => (part[i] ? null : f(i)));            // a ratio that needs a whole year of flow is left blank for a part-year column
    const avgP = (a, i) => (isN(a[i]) ? (prior[i] >= 0 && isN(a[prior[i]]) ? (a[i] + a[prior[i]]) / 2 : a[i]) : null);   // opening balance is the previous year's closing, never a part-year's
    const pl = idx(fin && fin.pl), bs = idx(fin && fin.bs), cf = idx(fin && fin.cf);
    const per = f => P.map((_, i) => f(i));
    const rev = per(i => at(pl, "rev_ops", i)), pbt = per(i => at(pl, "pbt", i)), pat = per(i => at(pl, "pat", i));
    const ebitda = per(i => {
      const d = at(pl, "ebitda", i); if (d != null) return d;
      const p = at(pl, "pbt", i), f = at(pl, "fin", i), dp = at(pl, "dep", i);
      return p == null || f == null || dp == null ? null : p + f + dp;
    });
    const ebit = per(i => { const p = at(pl, "pbt", i), f = at(pl, "fin", i); return p == null || f == null ? null : p + f; });
    const nw = per(i => { const t = at(bs, "total_equity", i); return t != null ? t : sumOf(bs, ["share_cap", "other_equity"], i); });
    const ta = per(i => at(bs, "total_assets", i));
    const haveDebt = DEBT.some(k => has(bs, k));
    const debt = per(i => (haveDebt ? (sumOf(bs, DEBT, i) ?? 0) : (isN(nw[i]) ? 0 : null)));
    const cash = per(i => sumOf(bs, CASH, i));
    const capEmp = per(i => {
      const a = at(bs, "total_assets", i), c = at(bs, "total_cl", i);
      if (a != null && c != null) return a - c;
      return isN(nw[i]) && isN(debt[i]) ? nw[i] + debt[i] : null;
    });
    const recv = per(i => at(bs, "receivables", i)), inv = per(i => at(bs, "inventories", i)), pay = per(i => sumOf(bs, PAY, i));
    const cogs = per(i => {
      const c = at(pl, "cogs", i); if (c != null) return c;
      const m = at(pl, "cogs_materials", i); if (m == null) return null;
      return m + (at(pl, "purchases", i) || 0) + (at(pl, "inv_change", i) || 0);
    });
    const cfo = per(i => at(cf, "cfo", i));
    const ebitdaM = per(i => (corp ? pc(ebitda[i], rev[i]) : null));
    const patM = per(i => pc(pat[i], rev[i]));
    const de = per(i => (ent === "bank" ? null : div(debt[i], nw[i])));
    const netDebt = per(i => (isN(debt[i]) && isN(cash[i]) ? debt[i] - cash[i] : null));
    const netDe = per(i => (ent === "bank" || netDebt[i] == null || !pos(nw[i]) ? null : netDebt[i] / nw[i]));
    const roce = fyOnly(i => (corp ? pc(ebit[i], avgP(capEmp, i)) : null));
    const roe = fyOnly(i => pc(pat[i], avgP(nw, i)));
    const cfoPat = per(i => pc(cfo[i], pat[i]));
    const cfoEbitda = per(i => (corp ? pc(cfo[i], ebitda[i]) : null));
    const dso = fyOnly(i => (corp && has(bs, "receivables") ? days(avgP(recv, i), rev[i]) : null));
    const dio = fyOnly(i => (corp && has(bs, "inventories") ? days(avgP(inv, i), cogs[i]) : null));
    const dpo = fyOnly(i => (corp && PAY.some(k => has(bs, k)) ? days(avgP(pay, i), cogs[i]) : null));
    const ccc = per(i => (isN(dso[i]) && isN(dio[i]) && isN(dpo[i]) ? dso[i] + dio[i] - dpo[i] : null));
    const turn = fyOnly(i => div(rev[i], avgP(ta, i)));
    const lev = fyOnly(i => div(avgP(ta, i), avgP(nw, i)));
    const dupont = per(i => (patM[i] == null || turn[i] == null || lev[i] == null ? null : patM[i] * turn[i] * lev[i]));
    const yoy = a => per(i => (prior[i] >= 0 && pos(a[prior[i]]) && isN(a[i]) ? (a[i] / a[prior[i]] - 1) * 100 : null));
    const wc = corp && has(bs, "receivables") && has(bs, "inventories") && PAY.some(k => has(bs, k)) && cogs.some(isN);
    const na = {
      ebitda: !corp || !ebitda.some(isN), ebitdaM: !corp || !ebitda.some(isN), roce: !corp || !capEmp.some(isN),
      de: ent === "bank", netDe: ent === "bank" || !cash.some(isN), cfoEbitda: !corp || !ebitda.some(isN),
      dso: !corp || !has(bs, "receivables"), dio: !wc, dpo: !wc, ccc: !wc,
    };
    return { periods: P, n, info, prior, part, last, entity: ent, rev, pbt, pat, ebitda, ebit, nw, ta, debt, cash, capEmp, cogs, recv, inv, pay, cfo, ebitdaM, patM, de, netDebt, netDe,
      roce, roe, cfoPat, cfoEbitda, dso, dio, dpo, ccc, turn, lev, dupont, revYoy: yoy(rev), patYoy: yoy(pat), na };
  }

  /* DuPont reconciles to ROE in every period where both exist (tolerance for floating point only). */
  const dupontGap = M => Math.max(0, ...M.periods.map((_, i) => (isN(M.roe[i]) && isN(M.dupont[i]) ? Math.abs(M.roe[i] - M.dupont[i]) : 0)));

  /* the same figures with the part-year columns left out, for the charts that set one period beside another */
  const fullYears = M => {
    const keep = M.periods.map((_, i) => i).filter(i => !M.part[i]);
    if (keep.length === M.n) return M;
    const o = Object.assign({}, M);
    for (const k of Object.keys(M)) if (Array.isArray(M[k]) && M[k].length === M.n) o[k] = keep.map(i => M[k][i]);
    o.n = keep.length; o.last = Math.max(0, keep.length - 1); o.keep = keep;
    return o;
  };
  const cagr = (first, last, years) => (pos(first) && pos(last) && years > 0 ? (Math.pow(last / first, 1 / years) - 1) * 100 : null);
  /* compound growth between the first and last full-year columns, over the years between them; part-year columns are not part of it */
  const patSpan = M => {
    const fy = M.info.map((x, i) => (x.kind === "fy" ? i : -1)).filter(i => i >= 0);
    if (fy.length < 2) return null;
    const a = fy[0], b = fy[fy.length - 1];
    return { a, b, years: M.info[a].fy != null && M.info[b].fy != null ? M.info[b].fy - M.info[a].fy : b - a };
  };
  const patCagr = M => { const s = patSpan(M); return s ? cagr(M.pat[s.a], M.pat[s.b], s.years) : null; };

  /* One row of valuation arithmetic at a given post-issue (or current) market capitalisation. fresh = fresh-issue proceeds, which are netted
     out of enterprise value so the cash they bring is not counted twice. */
  function valuationAt(M, v, mcap) {
    if (!pos(mcap)) mcap = null;   // a zero or negative market capitalisation is not a price: every multiple is n.m.
    const L = M.last, fresh = isN(v && v.fresh_issue_cr) ? v.fresh_issue_cr : 0;
    const cashL = M.cash[L], debtL = M.debt[L];
    const ev = M.entity === "corporate" && isN(mcap) && isN(debtL) ? mcap - fresh + debtL - (isN(cashL) ? cashL : 0) : null;   // a bank's borrowings are its funding, so EV is not defined
    const bv = isN(M.nw[L]) ? M.nw[L] + fresh : null;
    const g = patCagr(M), pe = div(mcap, M.pat[L]);
    return {
      mcap, ev, pe, evEbitda: pos(ev) ? div(ev, M.ebitda[L]) : null, pb: div(mcap, bv), ps: div(mcap, M.rev[L]),
      peg: pe != null && pos(g) ? pe / g : null, evBasis: isN(cashL) ? "net of cash" : "before cash (not stored)",
    };
  }

  /* Rows for the sensitivity tables. bands: hypothetical post-issue market capitalisations; price band: floor and cap rupee prices. */
  const bandRows = (M, v) => ((v && v.bands_cr) || []).map(b => Object.assign({ label: b }, valuationAt(M, v, b)));
  const priceRows = (M, v) => {
    const pb = v && v.price_band, sh = v && v.shares_post_cr;
    if (!pb || !pos(sh)) return [];
    return [["Floor price", pb.floor], ["Cap price", pb.cap]].filter(x => pos(x[1])).map(([l, p]) => Object.assign({ label: l, price: p }, valuationAt(M, v, p * sh)));
  };

  const num = a => a.filter(isN);
  const median = a => { const x = num(a).sort((p, q) => p - q), n = x.length; return n ? (n % 2 ? x[(n - 1) / 2] : (x[n / 2 - 1] + x[n / 2]) / 2) : null; };
  const mean = a => { const x = num(a); return x.length ? x.reduce((s, y) => s + y, 0) / x.length : null; };
  const PEER_KEYS = ["mcap", "ev", "revenue", "ebitda_pct", "pat_pct", "roce_pct", "roe_pct", "net_de", "pe", "ev_ebitda", "pb", "ps", "peg"];
  /* Median and mean per column across the peers that have a value; n says how many did. The subject is never part of its own peer set. */
  function peerStats(peers) {
    const out = {};
    for (const k of PEER_KEYS) { const vals = peers.map(p => p[k]); out[k] = { median: median(vals), mean: mean(vals), n: num(vals).length }; }
    return out;
  }

  /* ---- listed companies: the stored Screener-style tables (annual, balance, cashflow) mapped onto the statement shape ---- */
  const fy = p => { const m = /^Mar (\d{4})$/.exec(p); return m ? "FY" + m[1].slice(2) : null; };
  function fromScreener(row, maxPeriods) {
    const A = (row && row.annual) || {}, Bl = (row && row.balance) || {}, C = (row && row.cashflow) || {};
    const ap = (A.p || []).map(fy), want = ap.map((p, i) => [p, i]).filter(x => x[0]).slice(-(maxPeriods || 5));
    const periods = want.map(x => x[0]);
    const pick = (blk, ...names) => {
      const r = (blk && blk.r) || {}, key = names.find(k => Array.isArray(r[k]));
      if (!key) return null;
      const lab = (blk.p || []).map(fy);
      return periods.map(p => { const j = lab.indexOf(p); const v = j < 0 ? null : r[key][j]; return isN(v) ? v : null; });
    };
    const ent = A.r && Array.isArray(A.r["Financing Profit"]) ? (Bl.r && Array.isArray(Bl.r.Deposits) ? "bank" : "nbfc") : "corporate";
    const rows = (defs, blk) => defs.map(([k, label, names]) => { const v = pick(blk, ...names); return v ? { k, label, v } : null; }).filter(Boolean);
    const pl = rows([["rev_ops", "Revenue from operations", ["Sales", "Revenue"]], ["other_income", "Other income", ["Other Income"]],
      ["ebitda", "Operating profit (EBITDA)", ent === "corporate" ? ["Operating Profit"] : []], ["fin", "Interest", ["Interest"]], ["dep", "Depreciation", ["Depreciation"]],
      ["pbt", "Profit before tax", ["Profit before tax"]], ["pat", "Net profit", ["Net Profit"]], ["eps", "EPS (Rs)", ["EPS in Rs"]]], A);
    const g = k => (pl.find(r => r.k === k) || {}).v;
    if (g("pbt") && g("pat")) pl.splice(pl.findIndex(r => r.k === "pat"), 0, { k: "tax", label: "Tax and other items (derived: PBT less net profit)", v: g("pbt").map((x, i) => (isN(x) && isN(g("pat")[i]) ? x - g("pat")[i] : null)) });
    const bs = rows([["share_cap", "Equity capital", ["Equity Capital"]], ["other_equity", "Reserves", ["Reserves"]], ["borrowings", "Borrowings", ["Borrowings", "Borrowing"]],
      ["deposits", "Deposits", ["Deposits"]], ["ppe", "Fixed assets", ["Fixed Assets"]], ["cwip", "Capital work-in-progress", ["CWIP"]], ["inv_nc", "Investments", ["Investments"]],
      ["other_assets", "Other assets", ["Other Assets"]], ["other_liab", "Other liabilities", ["Other Liabilities"]], ["total_assets", "Total assets", ["Total Assets", "Total Liabilities"]]], Bl);
    const bsm = idx(bs);
    if (bsm.share_cap || bsm.other_equity) bs.splice(bs.findIndex(r => r.k === "borrowings" || r.k === "deposits") >= 0 ? bs.findIndex(r => r.k === "borrowings" || r.k === "deposits") : bs.length, 0,
      { k: "total_equity", label: "Total equity", v: periods.map((_, i) => sumOf(bsm, ["share_cap", "other_equity"], i)) });
    if (bsm.total_assets) bs.push({ k: "total_el", label: "Total equity and liabilities", v: bsm.total_assets.slice() });
    const cf = rows([["cfo", "Cash from operating activities", ["Operating"]], ["cfi", "Cash from investing activities", ["Investing"]], ["cff", "Cash from financing activities", ["Financing"]],
      ["net_change", "Net cash flow", ["Net Cash Flow"]]], C);
    return { entity: ent, unit: "INR Cr", periods, pl, bs, cf };
  }

  function livePeer(stock, row) {
    const f = fromScreener(row), M = metrics(f), L = M.last;
    if (L < 0) return null;
    const mcap = stock && isN(Number(stock.market_cap_cr)) && Number(stock.market_cap_cr) > 0 ? Number(stock.market_cap_cr) : null;
    const pe = stock && isN(Number(stock.pe)) && Number(stock.pe) > 0 ? Number(stock.pe) : div(mcap, M.pat[L]);
    const ev = M.entity === "corporate" && mcap != null && isN(M.debt[L]) ? mcap + M.debt[L] : null, g = patCagr(M);
    return { mcap, ev, revenue: M.rev[L], ebitda_pct: M.ebitdaM[L], pat_pct: M.patM[L], roce_pct: M.roce[L], roe_pct: M.roe[L], net_de: M.de[L],
      pe, ev_ebitda: pos(ev) ? div(ev, M.ebitda[L]) : null, pb: div(mcap, M.nw[L]), ps: div(mcap, M.rev[L]), peg: pe != null && pos(g) ? pe / g : null, asof: M.periods[L], M };
  }

  /* Stored figures from the offer document, overlaid by live figures where a listed ticker supplies them. src says where each value came from. */
  function mergePeer(stored, live) {
    const out = Object.assign({ name: stored.name, ticker: stored.ticker || null, products: stored.products || "", end_markets: stored.end_markets || [] }, { src: {} });
    const sf = stored.figures || {};
    for (const k of PEER_KEYS) {
      const lv = live ? live[k] : null;
      if (isN(lv)) { out[k] = lv; out.src[k] = "live"; } else if (isN(sf[k])) { out[k] = sf[k]; out.src[k] = "stored"; } else { out[k] = null; out.src[k] = null; }
    }
    out.asof = live && live.asof ? live.asof : sf.asof || null; out.tag = sf.tag || null;
    return out;
  }

  /* ---- the pack contract, mirrored from radar/research_pack.py (a test runs both on the same packs and compares) ---- */
  const SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/, TICKER = /^[A-Z0-9&.-]{1,30}$/, PERIOD = /^(FY|H1 FY|H2 FY|Q[1-4] FY)\d{2}$|^[A-Za-z]{3} \d{4}$/;
  const KINDS = ["text", "list", "table", "steps", "milestones", "chain", "questions", "kv", "offer", "terms", "catalysts"];
  const REQUIRED = { pl: ["rev_ops", "pbt", "tax", "pat"], bs: ["total_assets", "total_equity", "total_el"], cf: ["cfo", "cfi", "cff"] };
  const rowProblems = (fin, key, periods) => {
    const rows = fin[key], out = [];
    if (!Array.isArray(rows) || !rows.length) return [key + ": no rows"];
    const seen = new Set();
    for (const r of rows) {
      if (!r || typeof r !== "object" || typeof r.label !== "string") { out.push(key + ": a row has no label"); continue; }
      if (r.k != null) { if (typeof r.k !== "string" || !/^[a-z0-9_]{1,40}$/.test(r.k)) out.push(key + ": bad key"); else if (seen.has(r.k)) out.push(key + ": key " + r.k + " repeated"); seen.add(String(r.k)); }
      if (r.v == null && r.kind === "head") continue;
      if (!Array.isArray(r.v) || r.v.length !== periods.length || !r.v.every(x => x == null || isN(x))) out.push(key + ": row " + r.label + " does not have one number or null per period");
    }
    for (const need of REQUIRED[key]) if (!seen.has(need)) out.push(key + ": missing " + need);
    return out;
  };
  function validate(pack) {
    if (!pack || typeof pack !== "object" || Array.isArray(pack)) return ["pack is not an object"];
    const p = [];
    if (typeof pack.slug !== "string" || !SLUG.test(pack.slug) || pack.slug.length > 80) p.push("slug must be lower-case words joined by hyphens");
    if (typeof pack.name !== "string" || pack.name.length < 1 || pack.name.length > 160) p.push("name is required (1 to 160 characters)");
    if (!["DRHP", "RHP", "LISTED"].includes(pack.stage)) p.push("stage must be DRHP, RHP or LISTED");
    if (pack.ticker != null && !(typeof pack.ticker === "string" && TICKER.test(pack.ticker))) p.push("ticker is not a valid NSE/BSE symbol");
    let blocks = pack.research && pack.research.blocks !== undefined ? pack.research.blocks : [];
    if (!Array.isArray(blocks) || blocks.length > 56) { p.push("research.blocks must be a list of at most 56 blocks"); blocks = []; }
    const ids = new Set();
    for (const b of blocks) {
      if (!b || !KINDS.includes(b.kind) || typeof b.title !== "string" || typeof b.id !== "string") { p.push("a research block lacks id, title or a known kind"); continue; }
      if (ids.has(b.id)) p.push("block id " + b.id + " repeated"); ids.add(b.id);
    }
    const peers = pack.peers === undefined ? [] : pack.peers;
    if (!Array.isArray(peers) || peers.length > 16) p.push("peers must be a list of at most 16");
    else for (const q of peers) {
      if (!q || typeof q.name !== "string" || !q.name.trim()) p.push("a peer has no name");
      else if (q.ticker != null && !(typeof q.ticker === "string" && TICKER.test(q.ticker))) p.push("peer " + q.name + ": bad ticker");
    }
    const fin = pack.financials || {};
    if (Object.keys(fin).length) {
      if (!["corporate", "bank", "nbfc"].includes(fin.entity || "corporate")) p.push("financials.entity must be corporate, bank or nbfc");
      const per = fin.periods;
      if (!Array.isArray(per) || per.length < 1 || per.length > 8 || new Set(per).size !== per.length || !per.every(x => typeof x === "string" && PERIOD.test(x))) p.push("financials.periods must be 1 to 8 distinct labels like FY26");
      else for (const key of ["pl", "bs", "cf"]) if (key in fin && fin[key] && fin[key].length) for (const x of rowProblems(fin, key, per)) if (!x.endsWith("no rows")) p.push(x);
    }
    return p;
  }
  function classify(pack) {
    if (pack.stage === "LISTED") return ["LISTED_COVERAGE", []];
    const why = [], fin = pack.financials || {}, per = Array.isArray(fin.periods) ? fin.periods : [];
    if (per.length < 2) why.push("fewer than two financial periods");
    for (const [key, label] of [["pl", "profit and loss"], ["bs", "balance sheet"], ["cf", "cash flow"]]) {
      const bad = per.length ? rowProblems(fin, key, per) : [key + ": no periods"];
      if (bad.length) why.push(label + " did not parse cleanly (" + bad[0] + ")");
    }
    const bm = idx(fin.bs), a = bm.total_assets, b = bm.total_el;
    if (a && b) { let gap = 0; a.forEach((x, i) => { if (isN(x) && isN(b[i]) && x) gap = Math.max(gap, Math.abs(x - b[i]) / Math.abs(x)); }); if (gap > 0.005) why.push("balance sheet does not balance (gap " + (gap * 100).toFixed(2) + "%)"); }
    const blocks = (pack.research && pack.research.blocks) || [], ids = new Set(blocks.map(x => x && x.id));
    if (blocks.length < 8) why.push("only " + blocks.length + " research blocks (need 8)");
    for (const need of ["business", "industry"]) if (!ids.has(need)) why.push("research section " + need + " missing");
    for (const grp of [["capacity", "objects", "facilities"], ["certifications", "risks"]]) if (!grp.some(g => ids.has(g))) why.push("none of " + grp.join("/") + " present");
    const peers = (pack.peers || []).filter(q => q && q.name && (q.products || q.figures));
    if (peers.length < 3) why.push("only " + peers.length + " peers with product or figure comparisons (need 3)");
    return [why.length ? "DRHP_DISSECTION" : "COMPLETE_DOSSIER", why];
  }

  /* ---- the offer document's own figures set against each other: does the issue add up? Only figures the document printed are compared; nothing is estimated. ---- */
  const OFFER_TOL = 0.02;                                   // rupees crore: figures are printed to two places, so a few of them added can drift by a hundredth
  function gcpCeiling(text, fresh, expenses) {                // "shall not exceed 15% of the Gross Proceeds or Rs 10.00 crore, whichever is lesser"
    const t = String(text || ""); if (!t) return null;
    const pm = t.match(/(\d+(?:\.\d+)?)\s*(?:%|per\s?cent)/i), am = t.match(/(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(crore|cr\b|la[ck]h|la[ck]s?\b|million|mn\b)/i);
    let amt = null;
    if (am) { const v = parseFloat(am[1].replace(/,/g, "")), u = am[2].toLowerCase(); amt = /^cr/.test(u) ? v : /^la/.test(u) ? v / 100 : v / 10; }
    const net = /net\s+proceeds/i.test(t), base = net ? (isN(fresh) && isN(expenses) ? fresh - expenses : null) : (isN(fresh) ? fresh : null);
    const pctAmt = pm && base != null ? base * parseFloat(pm[1]) / 100 : null;
    const lower = /lesser|lower|less\s+of|whichever\s+is\s+less/i.test(t), higher = /greater|higher|more\s+of|whichever\s+is\s+more/i.test(t);
    if (pctAmt != null && amt != null) return higher ? Math.max(pctAmt, amt) : Math.min(pctAmt, amt);
    if (amt != null && lower) return amt;                      // the percentage could not be worked out, but the amount is still an upper bound
    if (pctAmt != null && amt == null) return pctAmt;
    if (amt != null && pctAmt == null && !pm) return amt;
    return null;
  }
  /* An issue size read in the wrong unit (₹ thousand read as crore) makes every check meaningless, so it is told apart from a real shortfall: no offer is above OFFER_CAP crore, the issue size and the
     objects do not differ by more than OFFER_SCALE times, and the issue size agrees with the one read from the same document by the filing summary (ref, crore). Any of the three failing holds the checks back. */
  const OFFER_CAP = 100000, OFFER_SCALE = 25, OFFER_REF_TOL = 0.02;
  function offerDoubt(b, assigned, ref) {
    const iss = (b && b.issue) || {}, fresh = isN(iss.fresh) && iss.fresh > 0 ? iss.fresh : null;
    if (["total", "fresh", "ofs"].some(k => isN(iss[k]) && iss[k] > OFFER_CAP)) return { why: "size" };
    if (fresh != null && assigned > 0 && (fresh / assigned > OFFER_SCALE || assigned / fresh > OFFER_SCALE)) return { why: "scale" };
    const r = isN(ref) ? ref : isN(b && b._ref) ? b._ref : null;
    if (fresh != null && r != null && r > 0 && Math.abs(fresh - r) > OFFER_REF_TOL * r) return { why: "conflict", ref: r };
    return null;
  }
  function offerRecon(b, ref) {
    const iss = (b && b.issue) || {}, uses = (b && Array.isArray(b.uses) ? b.uses : []).filter(u => u && isN(u.cr) && u.cr > 0), tol = OFFER_TOL;
    const assigned0 = uses.reduce((a, u) => a + u.cr, 0), doubt = offerDoubt(b, assigned0, ref);
    if (doubt) return { assigned: assigned0, target: null, gap: null, tol, gcp: null, exp: null, ceiling: null, checks: [], doubt };
    const fresh = isN(iss.fresh) ? iss.fresh : null, ofs = isN(iss.ofs) ? iss.ofs : null, total = isN(iss.total) ? iss.total : null;
    const assigned = assigned0, target = fresh, gap = target != null ? target - assigned : null;
    const sumOf = cls => { const m = uses.filter(u => u.cls === cls); return m.length ? m.reduce((a, u) => a + u.cr, 0) : null; };
    const gcp = sumOf("general"), exp = sumOf("expenses"), ceiling = gcpCeiling(b && b.gcp_limit, fresh, exp);
    const checks = [];
    // 1. fresh issue plus offer for sale against the total offer
    if (total != null && (fresh != null || ofs != null)) {
      const f = fresh != null ? fresh : total - ofs, o = ofs != null ? ofs : total - f;
      if (fresh != null && ofs != null) checks.push({ id: "split", label: "Fresh issue plus offer for sale", ok: Math.abs(fresh + ofs - total) <= tol, data: { fresh, ofs, total } });
      else if (fresh != null) checks.push({ id: "split", label: "Fresh issue plus offer for sale", ok: total - fresh <= tol, data: { fresh, ofs: total - fresh <= tol ? 0 : null, total, implied: total - fresh } });
      else checks.push({ id: "split", label: "Fresh issue plus offer for sale", ok: null, data: { fresh: f, ofs: o, total } });
    } else checks.push({ id: "split", label: "Fresh issue plus offer for sale", ok: null, data: {} });
    // 2. the objects against the fresh issue
    checks.push({ id: "objects", label: "Objects against the fresh issue", ok: gap == null ? null : Math.abs(gap) <= tol, data: { assigned, target, gap } });
    // 3. general corporate purposes and its stated limit
    if (gcp != null || ceiling != null || (b && b.gcp_limit)) checks.push({ id: "gcp", label: "General corporate purposes", ok: gcp != null && ceiling != null ? gcp <= ceiling + tol : null, data: { amount: gcp, ceiling } });
    // 4. issue expenses
    checks.push({ id: "expenses", label: "Offer expenses", ok: exp != null ? true : null, w: ["Listed", "Does not match", "Not listed"], data: { amount: exp } });
    // 5. what is left over once general corporate purposes take their ceiling
    if (gap != null && gap > tol) { const head = gcp == null && ceiling != null ? ceiling : 0, remain = Math.max(0, gap - head); checks.push({ id: "remain", label: "Amount still unmatched", ok: remain <= tol, w: ["Accounted for", "Not accounted for", "Not stated"], data: { remain, gap, head } }); }
    // 6. the selling holders against the offer for sale
    if (ofs != null && ofs > tol) {
      const sl = b && Array.isArray(b.sellers) ? b.sellers : [], all = sl.length && sl.every(x => x && isN(x.cr)), sum = sl.reduce((a, x) => a + (x && isN(x.cr) ? x.cr : 0), 0);
      checks.push({ id: "sellers", label: "Selling holders against the offer for sale", ok: all ? Math.abs(sum - ofs) <= tol : null, data: { ofs, sum } });
    }
    // 7. the reserved portions
    const rs = b && Array.isArray(b.reservation) ? b.reservation.filter(x => x && isN(x.pct)) : [];
    if (rs.length) { const sum = rs.reduce((a, x) => a + x.pct, 0); checks.push({ id: "reservation", label: "Reserved portions", ok: Math.abs(sum - 100) <= 0.5, data: { sum } }); }
    // 8. each object's year-wise schedule against its amount
    const sch = uses.filter(u => Array.isArray(u.fy) && u.fy.length);
    if (sch.length) { const bad = sch.filter(u => Math.abs(u.fy.reduce((a, x) => a + (isN(x[1]) ? x[1] : 0), 0) - u.cr) > tol).map(u => u.item); checks.push({ id: "schedule", label: "Year-wise schedules", ok: !bad.length, data: { names: bad } }); }
    return { assigned, target, gap, tol, gcp, exp, ceiling, checks };
  }


  /* ---- catalysts: what could help and what could hurt, in two lists ----
     A catalysts block read from the document (dated, with a size in crore and a source) is used as it is. For a dossier that has not had that read yet the two lists are drawn from blocks already stored: the objects of the offer and the
     company's stated plans on the positive side, the risk register, the dependence table and the litigation total on the other. Nothing is estimated and nothing is dated here: an event the document does not date shows "Not dated". */
  const CAT_MAX = 5;
  const catCut = (t, n) => { const x = String(t == null ? "" : t).replace(/\s+/g, " ").trim(); return x.length > n ? x.slice(0, n - 1).replace(/\s+\S*$/, "") + "…" : x; };
  const catCell = v => { const x = String(v == null ? "" : v).trim(); return x && x !== "–" && !/^not disclosed$/i.test(x) ? x : ""; };
  const catNum = v => { const m = String(v == null ? "" : v).replace(/,/g, "").match(/^\(?-?\d+(?:\.\d+)?\)?$/); return m ? Math.abs(Number(m[0].replace(/[()]/g, ""))) : null; };
  function deriveCatalysts(blocks) {
    const by = id => (Array.isArray(blocks) ? blocks.find(b => b && b.id === id) : null), pos = [], neg = [];
    const ob = by("objects");
    if (ob && ob.kind === "offer" && Array.isArray(ob.uses)) {
      const uses = ob.uses.filter(u => u && isN(u.cr) && u.cr > 0), sum = uses.reduce((a, u) => a + u.cr, 0);
      if (!offerDoubt(ob, sum, null)) {
        uses.filter(u => ["capex", "acquisition", "debt", "marketing", "working_capital"].includes(u.cls)).sort((a, b) => b.cr - a.cr).slice(0, 3).forEach(u => {
          const fy = Array.isArray(u.fy) && u.fy.length && typeof u.fy[0][0] === "string" ? u.fy[0][0] : "";
          pos.push({ when: fy ? "From " + fy : "After listing", event: catCut(u.item, 190), cr: u.cr, source: "Objects of the offer" });
        });
      }
    }
    const st = by("strategy");
    if (st && st.kind === "table" && Array.isArray(st.rows)) st.rows.slice(0, 4).forEach(r => {
      const a = catCell(r[0]), b = catCell(r[1]); if (!a || pos.length >= CAT_MAX) return;
      pos.push({ when: "Not dated", event: catCut(b ? a + ": " + b : a, 190), source: "Plans the document states" });
    });
    const rk = by("risks");
    if (rk && rk.kind === "table" && Array.isArray(rk.rows)) rk.rows.slice(0, 4).forEach(r => {
      const a = catCell(r[0]), b = catCell(r[2]); if (!a) return;
      neg.push({ when: "Open", event: catCut(b ? a + ": " + b : a, 190), source: "Risk register" });
    });
    const cn = by("concentration");
    if (cn && cn.kind === "table" && Array.isArray(cn.rows)) cn.rows.slice(0, 3).forEach(r => {
      const a = catCell(r[0]), b = catCell(r[1]); if (!a || !b || neg.length >= CAT_MAX) return;
      neg.push({ when: "Open", event: catCut(a + ": " + b + (catCell(r[3]) ? ". One event could stop: " + catCell(r[3]) : ""), 190), source: "Dependence table" });
    });
    const lg = by("litigation");
    if (lg && lg.kind === "table" && Array.isArray(lg.rows) && Array.isArray(lg.cols)) {
      const ai = lg.cols.findIndex(c => /amount/i.test(c)), ci = lg.cols.findIndex(c => /cases/i.test(c));
      if (ai > 0) {
        const sum = lg.rows.reduce((a, r) => a + (catNum(r[ai]) || 0), 0), cases = ci > 0 ? lg.rows.reduce((a, r) => a + (catNum(r[ci]) || 0), 0) : 0;
        if (sum > 0) neg.unshift({ when: "Open", event: "Proceedings against the company, promoters, directors and group companies" + (cases > 0 ? ", " + Math.round(cases) + " cases" : ""), cr: Math.round(sum * 100) / 100, source: "Litigation" });
      }
    }
    return { pos: pos.slice(0, CAT_MAX), neg: neg.slice(0, CAT_MAX), derived: true };
  }

  return { isN, pos, div, pc, days, idx, periodInfo, metrics, dupontGap, fullYears, cagr, patSpan, patCagr, valuationAt, bandRows, priceRows, median, mean, peerStats, offerRecon, offerDoubt, deriveCatalysts, gcpCeiling, PEER_KEYS, fromScreener, livePeer, mergePeer, fy, validate, classify };
})();
