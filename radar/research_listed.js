/* The Research Desk's report for a company that is already listed, built from tables the Watchlist Desk workers keep up to date
   (Screener results, balance sheet, cash flow and shareholding; exchange announcements; bulk and block deals).
   Pure functions: no DOM, no network, nothing stored. Every rupee amount is in crore. Wording is information only, with no view on the company. */
const RL = (() => {
  "use strict";
  const isN = RM.isN, MIN = "\u2212";
  const nf = (v, d) => (isN(v) ? v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }).replace("-", MIN) : null);
  const cr = v => nf(v, 2), pc = v => (isN(v) ? nf(v, 1) + "%" : null), xx = v => (isN(v) ? nf(v, 1) + "x" : null), px = v => nf(v, 2), qty = v => nf(v, 0);
  const sn = v => (v == null || v === "" ? NaN : Number(v));      // a stored null is not a zero
  const dash = s => (s == null || s === "" ? "–" : s);
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const dmy = iso => { const d = new Date(String(iso || "").slice(0, 10) + "T00:00:00Z"); return Number.isNaN(d.getTime()) ? "" : d.getUTCDate() + " " + MON[d.getUTCMonth()] + " " + d.getUTCFullYear(); };
  const ms = iso => { const t = Date.parse(String(iso || "").slice(0, 10) + "T00:00:00Z"); return Number.isFinite(t) ? t : null; };
  const cut = (t, n) => { const x = String(t == null ? "" : t).replace(/\s+/g, " ").trim(); return x.length > n ? x.slice(0, n - 1).replace(/\s+\S*$/, "") + "…" : x; };
  const rowsOf = (blk, key) => (blk && blk.r && Array.isArray(blk.r[key]) ? blk.r[key] : null);
  const labs = blk => (blk && Array.isArray(blk.p) ? blk.p : []);
  const FYRE = /^Mar \d{4}$/;
  const at = (blk, key, lab) => { const r = rowsOf(blk, key), j = labs(blk).indexOf(lab); return r && j >= 0 && isN(r[j]) ? r[j] : null; };
  const sub = (a, b) => (isN(a) && isN(b) ? a - b : null), ratio = (a, b) => (isN(a) && isN(b) && b !== 0 ? a / b : null), pct = (a, b) => (isN(a) && isN(b) && b > 0 ? (100 * a) / b : null);
  const lastIdx = a => { for (let i = a.length - 1; i >= 0; i--) if (isN(a[i])) return i; return -1; };

  /* ---- the raw series, lined up on the year labels the results use ---- */
  function series(f) {
    const A = (f && f.annual) || {}, B = (f && f.balance) || {}, C = (f && f.cashflow) || {}, Q = (f && f.quarterly) || {};
    const fyLabs = labs(A).filter(x => FYRE.test(x)).slice(-6), ttm = labs(A).includes("TTM") ? ["TTM"] : [];
    const L = fyLabs.concat(ttm);
    const bank = Boolean(rowsOf(A, "Financing Profit")), sales = bank ? "Revenue" : "Sales";
    const g = (key, blk) => L.map(l => at(blk || A, key, l));
    const out = {
      labs: L, names: L.map(l => (l === "TTM" ? "TTM" : RM.fy(l))), n: fyLabs.length, bank,
      sales: g(sales), exp: g("Expenses"), op: g(bank ? "Financing Profit" : "Operating Profit"), opm: g(bank ? "Financing Margin %" : "OPM %"), oi: g("Other Income"), intr: g("Interest"), dep: g("Depreciation"),
      pbt: g("Profit before tax"), taxp: g("Tax %"), pat: g("Net Profit"), eps: g("EPS in Rs"), payout: g("Dividend Payout %"),
      eq: fyLabs.map(l => at(B, "Equity Capital", l)), res: fyLabs.map(l => at(B, "Reserves", l)), bor: fyLabs.map(l => (at(B, "Borrowings", l) ?? at(B, "Borrowing", l))), dep_: fyLabs.map(l => at(B, "Deposits", l)),
      fa: fyLabs.map(l => at(B, "Fixed Assets", l)), cw: fyLabs.map(l => at(B, "CWIP", l)), inv: fyLabs.map(l => at(B, "Investments", l)), oa: fyLabs.map(l => at(B, "Other Assets", l)), ol: fyLabs.map(l => at(B, "Other Liabilities", l)),
      ta: fyLabs.map(l => (at(B, "Total Assets", l) ?? at(B, "Total Liabilities", l))),
      cfo: fyLabs.map(l => at(C, "Operating", l)), cfi: fyLabs.map(l => at(C, "Investing", l)), cff: fyLabs.map(l => at(C, "Financing", l)), cfn: fyLabs.map(l => at(C, "Net Cash Flow", l)),
      fyNames: fyLabs.map(l => RM.fy(l)),
    };
    const margin = (m, o, v) => m.map((x, i) => (isN(x) ? x : isN(o[i]) && isN(v[i]) && v[i] > 0 ? (o[i] / v[i]) * 100 : null));          // the stored margin where there is one, else operating profit over revenue
    out.opm = margin(out.opm, out.op, out.sales);
    out.nw = out.eq.map((e, i) => (isN(e) && isN(out.res[i]) ? e + out.res[i] : null));
    const qp = labs(Q).slice(-9);
    out.q = { p: qp, sales: qp.map(l => at(Q, bank ? "Revenue" : "Sales", l)), op: qp.map(l => at(Q, bank ? "Financing Profit" : "Operating Profit", l)), opm: qp.map(l => at(Q, bank ? "Financing Margin %" : "OPM %", l)), pat: qp.map(l => at(Q, "Net Profit", l)), eps: qp.map(l => at(Q, "EPS in Rs", l)) };
    out.q.opm = margin(out.q.opm, out.q.op, out.q.sales);
    return out;
  }

  const stockMcap = (s, S, f) => {
    const m = Number(s && s.market_cap_cr);
    if (isN(m) && m > 0) return { v: m, how: "stored" };
    const px_ = Number(s && s.ltp), fv = Number(f && f.face_value), j = lastIdx(S.eq), eq = j >= 0 ? S.eq[j] : null;
    if (isN(px_) && px_ > 0 && isN(fv) && fv > 0 && isN(eq) && eq > 0) return { v: (px_ * eq) / fv, how: "derived" };   // price × shares, shares (crore) = equity capital (₹ Cr) ÷ face value (₹)
    return { v: null, how: null };
  };

  /* ---- the holding table, the named holders and the change over four quarters ---- */
  function holding(f) {
    const q = f && f.shareholding && f.shareholding.q, p = labs(q).slice(-9);
    if (p.length < 2) return null;
    const keys = [["Promoters", "Promoters"], ["FIIs", "Foreign institutions (FIIs)"], ["DIIs", "Domestic institutions (DIIs)"], ["Government", "Government"], ["Public", "Public"]].filter(k => rowsOf(q, k[0]));
    const idx = p.map(l => labs(q).indexOf(l));
    const rows = keys.map(([k, name]) => { const r = rowsOf(q, k), v = idx.map(j => (isN(r[j]) ? r[j] : null)), j = lastIdx(v), b = j >= 4 ? v[j - 4] : null; return { k, name, v, d4: isN(v[j]) && isN(b) ? v[j] - b : null }; });
    const sh = rowsOf(q, "No. of Shareholders");
    return { p, rows, holders: sh ? idx.map(j => (isN(sh[j]) ? sh[j] : null)) : null };
  }

  /* ---- the report ---- */
  function build(inp) {
    const s = inp.s || {}, f = inp.f || {}, brief = inp.brief || null, peers = inp.peers || [], anns = inp.anns || [], deals = inp.deals || [], now = isN(inp.now) ? inp.now : Date.now();
    const S = series(f), fin = RM.fromScreener(f), M = RM.metrics(fin), L = M.last, mc = stockMcap(s, S, f), H = holding(f);
    const blocks = [], hasPl = S.n > 0 && S.sales.some(isN);
    const add = b => { blocks.push(b); return b; };
    const fyJ = lastIdx(S.sales.slice(0, S.n)), cur = fyJ >= 0 ? fyJ : -1;                 // the latest full year column
    const debtNow = cur >= 0 ? S.bor[cur] : null, nwNow = cur >= 0 ? S.nw[cur] : null;
    const ttmJ = S.labs.indexOf("TTM");
    let fyN = [], icov = [], oiShare = [];                                              // set with the income statement, read again by the risk checks

    /* 1. the market strip */
    const j52 = isN(sn(s.ltp)) && isN(sn(s.w52_low)) && isN(sn(s.w52_high)) && sn(s.w52_high) > sn(s.w52_low) ? (100 * (sn(s.ltp) - sn(s.w52_low))) / (sn(s.w52_high) - sn(s.w52_low)) : null;
    const ev = !S.bank && isN(mc.v) && isN(debtNow) ? mc.v + debtNow : null;
    const patBase = ttmJ >= 0 && isN(S.pat[ttmJ]) ? S.pat[ttmJ] : cur >= 0 ? S.pat[cur] : null;
    const pe = isN(sn(s.pe)) && sn(s.pe) > 0 ? sn(s.pe) : isN(mc.v) && isN(patBase) && patBase > 0 ? mc.v / patBase : null;
    const promo = H && H.rows.find(r => r.k === "Promoters"), pj = promo ? lastIdx(promo.v) : -1;
    const kv = [["Exchange", s.exchange], ["Board", boardLabel(s) ? boardLabel(s)[0].toUpperCase() + boardLabel(s).slice(1) : null], ["Series", s.series], ["Sector", s.sector], ["Industry", s.industry && s.industry !== s.sector ? s.industry : null], ["ISIN", s.isin], ["Listed on", s.listed_on ? dmy(s.listed_on) : null],
      ["Last price (₹)", isN(sn(s.ltp)) ? px(sn(s.ltp)) : null], ["Market capitalisation (₹ Cr)" + (mc.how === "derived" ? ", price × shares" : ""), cr(mc.v)], ["Enterprise value (₹ Cr), market capitalisation plus borrowings", cr(ev)],
      ["P/E (x)", xx(pe)], ["P/B (x)", xx(ratio(mc.v, nwNow))], ["EV/EBITDA (x)", xx(ratio(ev, cur >= 0 ? S.op[cur] : null))],
      ["ROE", isN(sn(s.roe_pct)) ? pc(sn(s.roe_pct)) : pc(M.roe[L])], ["ROCE", isN(sn(s.roce_pct)) ? pc(sn(s.roce_pct)) : pc(M.roce[L])],
      ["52-week range (₹)", isN(sn(s.w52_low)) && isN(sn(s.w52_high)) ? px(sn(s.w52_low)) + " to " + px(sn(s.w52_high)) + (j52 != null ? ", price is " + nf(j52, 0) + "% of the way up the range" : "") : null],
      ["Book value per share (₹)", isN(sn(f.book_value)) ? px(sn(f.book_value)) : null], ["Dividend yield", isN(sn(f.dividend_yield_pct)) ? pc(sn(f.dividend_yield_pct)) : null],
      ["Promoter holding, " + (promo ? H.p[pj] : "latest"), promo && pj >= 0 ? pc(promo.v[pj]) + (isN(promo.d4) ? ", " + (promo.d4 >= 0 ? "up " : "down ") + nf(Math.abs(promo.d4), 1) + " points in four quarters" : "") : null],
      ["Shareholders on the register", H && H.holders && lastIdx(H.holders) >= 0 ? qty(H.holders[lastIdx(H.holders)]) : null],
    ].filter(x => x[1] != null && x[1] !== "");
    add({ id: "glance", group: "Snapshot", title: "Market snapshot", kind: "kv", tag: "[EXCH] [SECONDARY] [CALC]", pairs: kv,
      foot: "Price and market data are as stored by the Watchlist Desk workers" + (s.quote_asof ? " (last quote " + dmy(s.quote_asof) + ")" : "") + (mc.how === "derived" ? ". Market capitalisation is worked out as price times shares, where shares in crore are the equity capital in ₹ crore divided by the face value in ₹" : "") + ". Enterprise value adds borrowings and does not deduct cash, because cash is not stored." });

    if (hasPl) {
      /* 2. income statement */
      const gr = S.sales.map((v, i) => (i > 0 && i < S.n ? (isN(v) && isN(S.sales[i - 1]) && S.sales[i - 1] > 0 ? (v / S.sales[i - 1] - 1) * 100 : null) : null));
      const rows = [["Revenue from operations", S.sales, cr], ["Revenue growth, year on year", gr, pc], ["Operating profit", S.op, cr], ["Operating margin", S.opm, pc], ["Other income", S.oi, cr], ["Interest", S.intr, cr], ["Depreciation", S.dep, cr],
        ["Profit before tax", S.pbt, cr], ["Tax rate", S.taxp, pc], ["Net profit", S.pat, cr], ["Net margin", S.pat.map((v, i) => pct(v, S.sales[i])), pc], ["EPS (₹)", S.eps, px]];
      const tbl = rows.filter(r => r[1].some(isN)).map(r => [r[0]].concat(r[1].map(v => dash(r[2](v)))));
      const a = S.sales.findIndex(isN), b = cur, yrs = b - a, g = yrs > 0 ? RM.cagr(S.sales[a], S.sales[b], yrs) : null;
      add({ id: "income", group: "Financials", title: "Income statement", kind: "table", tag: "[SECONDARY]", cols: ["₹ Cr unless stated"].concat(S.names), rows: tbl, num: S.names.map((_, i) => i + 1),
        why: yrs > 0 && isN(S.sales[a]) && isN(S.sales[b]) ? "Revenue was ₹ " + cr(S.sales[a]) + " Cr in " + S.names[a] + " and ₹ " + cr(S.sales[b]) + " Cr in " + S.names[b] + (g != null ? ", a compound growth of " + pc(g) + " a year over " + yrs + " years." : ".") : undefined,
        sowhat: isN(S.opm[a]) && isN(S.opm[b]) ? "Operating margin was " + pc(S.opm[a]) + " in " + S.names[a] + " and " + pc(S.opm[b]) + " in " + S.names[b] + "; net profit moved from ₹ " + cr(S.pat[a]) + " Cr to ₹ " + cr(S.pat[b]) + " Cr." : undefined,
        verify: "The segment and cost notes in the latest annual report, and the results filed with the exchange.",
        foot: "Source unit ₹ crore, as printed by Screener from the company's results. The TTM column is the last four quarters added up and is a trailing period, not a financial year; growth is shown only between two consecutive financial years." + (S.bank ? " For a bank or finance company, revenue is total income and operating profit is financing profit." : "") });

      /* 3. the latest quarters */
      const Q = S.q, qn = Q.p.length;
      if (qn >= 2 && Q.sales.some(isN)) {
        const qi = Q.p.map((_, i) => i), yoy = (arr, i) => { const k = Q.p[i] ? Q.p.indexOf(Q.p[i].replace(/\d{4}$/, m => String(Number(m) - 1))) : -1; return k >= 0 && isN(arr[i]) && isN(arr[k]) && arr[k] > 0 ? (arr[i] / arr[k] - 1) * 100 : null; };
        const qrows = [["Revenue from operations", Q.sales, cr], ["Revenue growth against the same quarter a year earlier", qi.map(i => yoy(Q.sales, i)), pc], ["Operating profit", Q.op, cr], ["Operating margin", Q.opm, pc], ["Net profit", Q.pat, cr], ["Net profit growth against the same quarter a year earlier", qi.map(i => yoy(Q.pat, i)), pc], ["EPS (₹)", Q.eps, px]];
        add({ id: "quarters", group: "Financials", title: "Latest quarters", kind: "table", tag: "[SECONDARY]", cols: ["₹ Cr unless stated"].concat(Q.p), rows: qrows.filter(r => r[1].some(isN)).map(r => [r[0]].concat(r[1].map(v => dash(r[2](v))))), num: Q.p.map((_, i) => i + 1),
          foot: "Each quarter is set against the same quarter a year earlier, never against the quarter before it, so a seasonal business is not read as falling or rising." });
      }

      /* 4. quality of earnings */
      const qrow = (label, arr, f2) => [label].concat(arr.map(v => dash(f2(v))));
      fyN = S.names.slice(0, S.n); const cut_ = a => a.slice(0, S.n);
      oiShare = cut_(S.oi).map((v, i) => pct(v, S.pbt[i])); icov = cut_(S.op).map((v, i) => (isN(S.intr[i]) && S.intr[i] > 0 && isN(S.pbt[i]) ? (S.pbt[i] + S.intr[i]) / S.intr[i] : null));
      const depS = cut_(S.dep).map((v, i) => pct(v, S.sales[i]));
      add({ id: "quality", group: "Financials", title: "Quality of earnings", kind: "table", tag: "[CALC]", cols: ["Measure"].concat(fyN), num: fyN.map((_, i) => i + 1),
        rows: [qrow("Other income as a share of profit before tax", oiShare, pc), qrow("Tax rate", cut_(S.taxp), pc), qrow("Interest cover (profit before tax plus interest, over interest)", icov, xx), qrow("Depreciation as a share of revenue", depS, pc), qrow("Dividend payout", cut_(S.payout), pc)].filter(r => r.slice(1).some(x => x !== "–")),
        foot: "Worked out from the income statement above. Other income that is a large share of profit before tax means part of the profit does not come from the main business; a tax rate far from the statutory rate usually comes from losses carried forward, deferred tax or one-off items." });

      /* 5. balance sheet */
      const br = [["Equity capital", S.eq, cr], ["Reserves", S.res, cr], ["Net worth (equity capital plus reserves)", S.nw, cr], [S.bank ? "Borrowings" : "Borrowings", S.bor, cr], ["Deposits", S.dep_, cr], ["Fixed assets", S.fa, cr], ["Capital work in progress", S.cw, cr], ["Investments", S.inv, cr], ["Other assets", S.oa, cr], ["Other liabilities", S.ol, cr], ["Total assets", S.ta, cr],
        ["Borrowings to net worth", S.bor.map((v, i) => ratio(v, S.nw[i] > 0 ? S.nw[i] : null)), xx]];
      add({ id: "balance", group: "Financials", title: "Balance sheet and debt", kind: "table", tag: "[SECONDARY] [CALC]", cols: ["₹ Cr unless stated"].concat(fyN), num: fyN.map((_, i) => i + 1),
        rows: br.filter(r => r[1].some(isN)).map(r => [r[0]].concat(r[1].map(v => dash(r[2](v))))),
        why: isN(S.bor[cur]) && isN(S.nw[cur]) ? "Borrowings were ₹ " + cr(S.bor[cur]) + " Cr against a net worth of ₹ " + cr(S.nw[cur]) + " Cr at " + fyN[cur] + (isN(S.bor[cur - 1]) ? ", from ₹ " + cr(S.bor[cur - 1]) + " Cr a year earlier." : ".") : undefined,
        verify: "The debt schedule, maturity profile and interest rates in the notes to the latest annual report.",
        foot: "Screener groups receivables, inventories, cash and payables inside other assets and other liabilities, so the working-capital days and the cash conversion cycle cannot be worked out from this table; they come from the annual report." });

      /* 6. cash flow */
      const cashRows = [["Cash from operating activities", S.cfo, cr], ["Cash from investing activities", S.cfi, cr], ["Cash from financing activities", S.cff, cr], ["Net cash flow", S.cfn, cr],
        ["Operating cash flow as a share of operating profit", S.cfo.map((v, i) => pct(v, S.op[i])), pc], ["Operating cash flow as a share of net profit", S.cfo.map((v, i) => pct(v, S.pat[i])), pc]];
      const sumLast = (arr, k) => { const v = arr.slice(Math.max(0, S.n - k), S.n); return v.length === k && v.every(isN) ? v.reduce((x, y) => x + y, 0) : null; };
      const cfo5 = sumLast(S.cfo, Math.min(5, S.n)), pat5 = sumLast(S.pat, Math.min(5, S.n)), k5 = Math.min(5, S.n);
      add({ id: "cash", group: "Financials", title: "Cash flow", kind: "table", tag: "[SECONDARY] [CALC]", cols: ["₹ Cr unless stated"].concat(fyN), num: fyN.map((_, i) => i + 1),
        rows: cashRows.filter(r => r[1].some(isN)).map(r => [r[0]].concat(r[1].slice(0, S.n).map(v => dash(r[2](v))))),
        why: cfo5 != null && pat5 != null ? "Over the last " + k5 + " years operating cash flow added up to ₹ " + cr(cfo5) + " Cr and net profit to ₹ " + cr(pat5) + " Cr" + (pat5 > 0 ? ", so operating cash flow was " + pc((100 * cfo5) / pat5) + " of net profit." : ".") : undefined,
        verify: "The cash flow statement and the capital expenditure note in the latest annual report.",
        foot: "Investing cash flow includes the purchase and sale of investments as well as capital expenditure, so it is not a measure of capital expenditure alone, and free cash flow is not worked out here." });

      /* 7. returns */
      const rr = [["Return on equity", cut_(M.roe), pc], ["Return on capital employed", cut_(M.roce), pc], ["Net margin", cut_(M.patM), pc], ["Asset turnover (revenue over average total assets)", cut_(M.turn), xx], ["Equity multiplier (average total assets over average net worth)", cut_(M.lev), xx]];
      if (M.periods.length) add({ id: "returns", group: "Financials", title: "Returns on capital", kind: "table", tag: "[CALC]", cols: ["Measure"].concat(M.periods.slice(0, S.n)), num: M.periods.slice(0, S.n).map((_, i) => i + 1),
        rows: rr.filter(r => r[1].some(isN)).map(r => [r[0]].concat(r[1].map(v => dash(r[2](v))))), foot: "Worked out on the same formulas as the Financials tab: profit over the average of the opening and closing balance. Return on equity equals net margin times asset turnover times the equity multiplier." });
    }

    /* 8. who owns it */
    if (H) {
      const hr = H.rows.map(r => [r.name].concat(r.v.map(v => dash(pc(v)))).concat([isN(r.d4) ? (r.d4 >= 0 ? "+" : MIN) + nf(Math.abs(r.d4), 1) : "–"]));
      if (H.holders) hr.push(["Number of shareholders"].concat(H.holders.map(v => dash(qty(v)))).concat(["–"]));
      add({ id: "holding", group: "Ownership", title: "Shareholding pattern", kind: "table", tag: "[EXCH]", cols: ["% of shares"].concat(H.p, ["Change in four quarters, points"]), rows: hr, num: H.p.map((_, i) => i + 1).concat([H.p.length + 1]),
        why: promo && pj >= 0 && isN(promo.d4) ? "Promoters held " + pc(promo.v[pj]) + " at " + H.p[pj] + ", " + (promo.d4 >= 0 ? "up " : "down ") + nf(Math.abs(promo.d4), 1) + " points over four quarters." : undefined,
        verify: "The shareholding pattern filed with the exchange each quarter, including the pledge and encumbrance table.", foot: "Pledged shares are not stored, so the pledge level is read from the exchange filing." });
      const g = f.shareholding && f.shareholding.n && f.shareholding.n.g;
      if (g && typeof g === "object") {
        const num = v => (v == null || v === "" ? null : (isN(Number(v)) ? Number(v) : null));
        const hrows = []; for (const k of Object.keys(g)) for (const x of (Array.isArray(g[k]) ? g[k] : []).slice(0, 8)) if (Array.isArray(x) && x[0] && num(x[1]) != null) hrows.push([cut(x[0], 60), k, num(x[1]), num(x[2])]);
        hrows.sort((a, b) => b[2] - a[2]);
        const np = f.shareholding.n.p || "latest", nq = f.shareholding.n.q || "earlier";
        if (hrows.length) add({ id: "holders", group: "Ownership", title: "Largest named holders", kind: "table", tag: "[EXCH]", cols: ["Holder", "Group", "% at " + np, "% at " + nq], rows: hrows.slice(0, 10).map(r => [r[0], r[1], dash(pc(r[2])), dash(pc(r[3]))]), num: [2, 3],
          foot: "Holders the exchange filing names, largest first. A dash means the earlier quarter's figure is not stored." });
      }
    }

    /* 9. multiples at the price now */
    const vrows = [];
    if (isN(mc.v)) {
      vrows.push(["Market capitalisation", cr(mc.v), mc.how === "derived" ? "Price × shares" : "As stored"]);
      if (pe != null) vrows.push(["P/E", xx(pe), isN(sn(s.pe)) && sn(s.pe) > 0 ? "As stored" : "Market capitalisation over " + (ttmJ >= 0 && isN(S.pat[ttmJ]) ? "trailing twelve months" : S.names[cur]) + " net profit"]);
      if (isN(nwNow) && nwNow > 0) vrows.push(["P/B", xx(mc.v / nwNow), "Over net worth at " + S.names[cur]]);
      if (cur >= 0 && isN(S.sales[cur]) && S.sales[cur] > 0) vrows.push(["Market capitalisation to revenue", xx(mc.v / S.sales[cur]), S.names[cur] + " revenue"]);
      if (ev != null && cur >= 0 && isN(S.op[cur]) && S.op[cur] > 0) vrows.push(["EV/EBITDA", xx(ev / S.op[cur]), "Enterprise value over " + S.names[cur] + " operating profit"]);
      if (isN(sn(f.dividend_yield_pct))) vrows.push(["Dividend yield", pc(sn(f.dividend_yield_pct)), "As stored"]);
      if (pe != null && pe > 0) vrows.push(["Earnings yield", pc(100 / pe), "One over P/E"]);
    }
    if (vrows.length) add({ id: "multiples", group: "Valuation and peers", title: "Multiples at the current price", kind: "table", tag: "[CALC]", cols: ["Measure", "Value", "Basis"], rows: vrows, num: [1], foot: "Worked out on the stored price and the latest results; they change as the price changes. No view of fair value is given." });

    /* 10. peers on the same basis */
    const live = RM.livePeer(Object.assign({}, s, { market_cap_cr: mc.v }), f);
    if (peers.length) {
      const row = (name, p) => [name, dash(cr(p.mcap)), dash(cr(p.revenue)), dash(pc(p.ebitda_pct)), dash(pc(p.pat_pct)), dash(pc(p.roce_pct)), dash(xx(p.pe)), dash(xx(p.net_de))];
      const prow = peers.map(p => row(p.name + (p.ticker ? " (" + p.ticker + ")" : ""), p)), me = live ? [row((s.name || s.ticker) + " (this company)", live)] : [];
      const med = k => nf(RM.median(peers.map(p => p[k])), 1), medCr = k => cr(RM.median(peers.map(p => p[k])));
      const mrow = ["Median of the peers", dash(medCr("mcap")), dash(medCr("revenue")), dash(med("ebitda_pct") && med("ebitda_pct") + "%"), dash(med("pat_pct") && med("pat_pct") + "%"), dash(med("roce_pct") && med("roce_pct") + "%"), dash(med("pe") && med("pe") + "x"), dash(med("net_de") && med("net_de") + "x")];
      add({ id: "peers", group: "Valuation and peers", title: "Same-industry listed peers", kind: "table", tag: "[CALC]", cols: ["Company", "Market cap (₹ Cr)", "Revenue (₹ Cr)", "EBITDA margin", "Net margin", "ROCE", "P/E", "Net debt to equity"], rows: me.concat(prow, [mrow]), num: [1, 2, 3, 4, 5, 6, 7],
        foot: "Listed companies stored under the same " + (s.industry ? "industry" : "sector") + ", largest by market capitalisation, on the latest full year each has stored. A dash means the figure is not stored. Net debt to equity is borrowings to net worth because cash is not stored." });
    }

    /* 11. deals and 12. filings */
    const dl = deals.filter(d => d && d.deal_on).sort((a, b) => String(b.deal_on).localeCompare(String(a.deal_on))).slice(0, 15);
    if (dl.length) {
      const sideOf = d => (/^b/i.test(String(d.side || "")) ? "Bought" : /^s/i.test(String(d.side || "")) ? "Sold" : "–");
      const buy = dl.filter(d => sideOf(d) === "Bought").reduce((a, d) => a + (sn(d.value_cr) || 0), 0), sell = dl.filter(d => sideOf(d) === "Sold").reduce((a, d) => a + (sn(d.value_cr) || 0), 0);
      add({ id: "deals", group: "Market activity", title: "Bulk and block deals", kind: "table", tag: "[EXCH]", cols: ["Date", "Window", "Client", "Side", "Quantity", "Price (₹)", "Value (₹ Cr)"],
        rows: dl.map(d => [dmy(d.deal_on), d.kind === "block" ? "Block" : "Bulk", cut(d.client, 48), sideOf(d), dash(qty(sn(d.quantity))), dash(px(sn(d.price))), dash(cr(sn(d.value_cr)))]), num: [4, 5, 6],
        foot: "The " + dl.length + " most recent deals stored: clients bought shares worth ₹ " + cr(buy) + " Cr and sold shares worth ₹ " + cr(sell) + " Cr. A deal is one client's trade on one day; the exchange does not say why it was made." });
    }
    const routine = /trading window|certificate under sebi|newspaper publication|depositor/i;
    const fl = anns.filter(a => a && a.title && !routine.test(String(a.category || "") + " " + a.title)).sort((a, b) => String(b.published_at).localeCompare(String(a.published_at))).slice(0, 15);
    if (fl.length) add({ id: "filings", group: "Market activity", title: "Recent exchange announcements", kind: "table", tag: "[EXCH]", cols: ["Date", "Type", "Announcement"],
      rows: fl.map(a => [dmy(a.published_at), cut(typeLabel(a.category), 44), cut(String(a.title).replace(/^.*?(has informed the exchange (about|regarding)|has submitted to the exchange,?|has informed the exchange,?)\s*/i, ""), 120)]),
      foot: "Routine filings (trading window closures, depository certificates, newspaper copies) are left out. The full list is on the Filings record of the company on the exchange." });

    /* 13. risks, worked out from the figures above */
    const flags = [], F = (risk, cat, measure, settle) => flags.push([risk, cat, measure, settle]);
    if (cur >= 0) {
      if (isN(S.pat[cur]) && S.pat[cur] < 0) F("Net loss in the latest year", "Financial", "Net profit was ₹ " + cr(S.pat[cur]) + " Cr in " + fyN[cur] + " [CALC]", "The next two quarterly results and the management discussion in the annual report");
      if (isN(S.cfo[cur]) && S.cfo[cur] < 0) F("Negative operating cash flow", "Financial", "Operating cash flow was ₹ " + cr(S.cfo[cur]) + " Cr in " + fyN[cur] + " [CALC]", "Receivables and inventory notes in the annual report; the next half-year cash flow");
      if (isN(S.bor[cur]) && isN(S.nw[cur]) && S.nw[cur] > 0 && S.bor[cur] / S.nw[cur] > 1) F("Borrowings above net worth", "Financial", "Borrowings were " + xx(S.bor[cur] / S.nw[cur]) + " of net worth in " + fyN[cur] + " [CALC]", "The debt maturity and rate disclosure in the notes to the accounts");
      const ic = icov[cur]; if (isN(ic) && ic < 2) F("Thin interest cover", "Financial", "Interest cover was " + xx(ic) + " in " + fyN[cur] + " [CALC]", "Next year's repayment schedule and the operating margin trend");
      if (isN(oiShare[cur]) && oiShare[cur] > 30) F("Other income is a large part of profit", "Business", "Other income was " + pc(oiShare[cur]) + " of profit before tax in " + fyN[cur] + " [CALC]", "The note on other income in the annual report");
      if (cur >= 1 && isN(S.sales[cur]) && isN(S.sales[cur - 1]) && S.sales[cur - 1] > 0 && S.sales[cur] < S.sales[cur - 1]) F("Revenue fell in the latest year", "Business", "Revenue moved from ₹ " + cr(S.sales[cur - 1]) + " Cr to ₹ " + cr(S.sales[cur]) + " Cr [CALC]", "Order and segment disclosure in the quarterly results");
      if (cur >= 2 && isN(S.opm[cur]) && isN(S.opm[cur - 2]) && S.opm[cur - 2] - S.opm[cur] >= 3) F("Lower operating margin than two years earlier", "Business", "Operating margin was " + pc(S.opm[cur - 2]) + " in " + fyN[cur - 2] + " and " + pc(S.opm[cur]) + " in " + fyN[cur] + " [CALC]", "The cost breakdown in the annual report");
    }
    if (promo && pj >= 4 && isN(promo.d4) && promo.d4 <= -2) F("Falling promoter holding", "Structure", "Promoter holding moved " + nf(promo.d4, 1) + " points in four quarters, to " + pc(promo.v[pj]) + " [EXCH]", "The pledge and encumbrance table and the latest insider disclosures on the exchange");
    if (isN(mc.v) && mc.v < 500) F("Small market capitalisation", "Market-liquidity", "Market capitalisation is ₹ " + cr(mc.v) + " Cr, so trading can be thin [CALC]", "Average daily traded value on the exchange");
    if (j52 != null && j52 <= 10) F("Price near the 52-week low", "Market-liquidity", "The price is " + nf(j52, 0) + "% of the way up its 52-week range [EXCH]", "The reason given in the company's announcements for the move");
    if (isN(pe) && pe > 60) F("High P/E", "Valuation", "P/E is " + xx(pe) + " [CALC]", "Whether earnings growth in the next four quarters matches what the multiple assumes");
    add({ id: "risks", group: "Risks and catalysts", title: "Risk flags from the figures", kind: "table", tag: "[CALC]", cols: ["Flag", "Category", "Measure", "What would settle it"], rows: flags.length ? flags : [["None of the checks fired", "–", "No flag fired on the stored figures", "–"]],
      foot: "A flag marks a figure that is outside a fixed range, set out in the list of checks. It is not a finding about the company; the risk factors, litigation and related parties in the annual report are not read here." });

    if (brief && Array.isArray(brief.bullets)) {
      const bl = brief.bullets.map(x => (typeof x === "string" ? x : x && (x.text || x.t || x.b || ""))).filter(Boolean).slice(0, 6);
      if (bl.length) add({ id: "brief", group: "Risks and catalysts", title: "Desk brief", kind: "list", tag: "[SECONDARY]", intro: (brief.catalyst_tag ? brief.catalyst_tag + ". " : "") + (brief.brief_date ? "As of " + dmy(brief.brief_date) + "." : ""), items: bl });
    }

    const catalysts = findCatalysts({ s, S, anns, deals, now, mc });
    if (catalysts) add(Object.assign({ id: "catalysts", group: "Risks and catalysts", title: "Catalysts: dated events", kind: "catalysts", tag: "[EXCH] [CALC]" }, catalysts));
    const ar = annualParts(inp.annual);
    if (ar) mergeAnnual(blocks, ar);
    let no = 0; for (const b of blocks) if (b.id !== "catalysts") b.no = ++no;
    const bg = background({ s, S, H, mc, promo, pj });
    if (bg && ar && ar.lead) bg.lead.splice(1, 0, ar.lead);                     // the first sentence of the report's own description of the business, after the listing line
    return { blocks, bg, mcap: mc, annual: ar ? { fy: ar.fy, n: ar.blocks.length } : null };
  }

  /* ---- the sections read from the latest annual report: stored by the annual-report worker, placed here by id; anything else in the stored row is ignored ---- */
  const AR_STORY = ["ar_business", "ar_products", "ar_sites", "ar_people", "ar_industry", "ar_outlook"];
  const AR_IDS = AR_STORY.concat(["ar_wc", "ar_audit"]);
  function annualParts(a) {
    if (!a || !Array.isArray(a.blocks) || !/^FY[0-9]{2}$/.test(String(a.fy || ""))) return null;
    const ok = b => b && typeof b === "object" && AR_IDS.includes(b.id) && typeof b.title === "string" && b.title && ((b.kind === "text" && Array.isArray(b.paras) && b.paras.length && b.paras.every(x => typeof x === "string")) || (b.kind === "table" && Array.isArray(b.cols) && Array.isArray(b.rows) && b.rows.length && b.rows.every(r => Array.isArray(r))));
    const seen = new Set(), blocks = [];
    for (const b of a.blocks) {
      if (!ok(b) || seen.has(b.id)) continue;
      seen.add(b.id);
      const c = Object.assign({}, b); delete c.no;
      blocks.push(c);
    }
    if (!blocks.length) return null;
    const first = blocks.find(b => b.id === "ar_business"), lead = first && first.paras[0] ? cut(first.paras[0], 260) : null;
    return { fy: a.fy, blocks, lead };
  }
  function mergeAnnual(blocks, ar) {
    const at = id => blocks.findIndex(b => b.id === id);
    const story = AR_STORY.map(id => ar.blocks.find(b => b.id === id)).filter(Boolean);
    const put = (list, i) => { if (list.length) blocks.splice(i < 0 ? blocks.length : i, 0, ...list); };
    const wc = ar.blocks.filter(b => b.id === "ar_wc"), au = ar.blocks.filter(b => b.id === "ar_audit");
    put(au, at("risks") >= 0 ? at("risks") : at("brief") >= 0 ? at("brief") : at("catalysts"));            // the auditor's report sits before the risk flags
    const bal = at("balance"), lastFin = blocks.reduce((m, b, i) => (b.group === "Financials" ? i : m), -1);
    put(wc, bal >= 0 ? bal + 1 : lastFin >= 0 ? lastFin + 1 : at("glance") + 1);                           // the days sit beside the balance sheet
    put(story, at("glance") + 1);                                                                           // the business comes straight after the market snapshot
    const r = blocks.find(b => b.id === "risks");
    if (r && au.length) r.foot = String(r.foot || "").replace(/the risk factors, litigation and related parties in the annual report are not read here\./, "the auditor's report is shown in its own section; the risk factors, litigation and related parties in the annual report are not read here.");
  }

  /* ---- the company background card: only what the stored data states ---- */
  function background(o) {
    const s = o.s, S = o.S, bits = [];
    const where = [s.exchange, boardLabel(s)].filter(Boolean).join(" ");
    if (!s.name) return null;
    const lead = [s.name + " is listed" + (where ? " on " + where : "") + (s.listed_on ? " since " + dmy(s.listed_on) : "") + (s.sector ? ", in the " + s.sector + " sector" + (s.industry && s.industry !== s.sector ? " (" + s.industry + ")" : "") : "") + "."];
    const j = S.n ? lastIdx(S.sales.slice(0, S.n)) : -1;
    if (j >= 0 && isN(S.sales[j])) lead.push("Revenue was ₹ " + cr(S.sales[j]) + " Cr and net profit ₹ " + dash(cr(S.pat[j])) + " Cr in " + S.fyNames[j] + ".");
    if (isN(o.mc.v)) bits.push(["Market capitalisation", "₹ " + cr(o.mc.v) + " Cr" + (o.mc.how === "derived" ? " (price × shares)" : "")]);
    if (o.promo && o.pj >= 0) bits.push(["Promoter holding", pc(o.promo.v[o.pj]) + " at " + o.H.p[o.pj]]);
    if (s.listed_on) bits.push(["Listed on", dmy(s.listed_on)]);
    if (s.sector) bits.push(["Sector", sectorText(s)]);
    if (s.isin) bits.push(["ISIN", s.isin]);
    return bits.length >= 2 ? { lead, facts: bits.slice(0, 5) } : null;
  }

  const BOARDS = { MAIN: "main board", SME: "SME platform" };
  const boardLabel = s => BOARDS[String(s.board || "").toUpperCase()] || null;
  const sectorText = s => (s.sector && s.industry && String(s.sector).trim().toLowerCase() === String(s.industry).trim().toLowerCase()) ? s.sector : [s.sector, s.industry].filter(Boolean).join(", ");
  const TYPES = { "Record Date": "Entitlement date", "Outcome of Board Meeting": "Board meeting outcome" };
  const typeLabel = c => TYPES[c] || String(c || "Announcement");

  /* ---- dated events: sorted by the type of event, never judged from the text ---- */
  function findCatalysts(o) {
    const pos = [], neg = [], now = o.now, DAY = 864e5, per = new Map();
    const take = (list, key, row) => { const n = per.get(key) || 0; if (n >= 2 || list.length >= 6) return; per.set(key, n + 1); list.push(row); };
    const recent = [...o.anns].filter(a => a && a.title && ms(a.published_at) != null && now - ms(a.published_at) <= 365 * DAY).sort((a, b) => String(b.published_at).localeCompare(String(a.published_at)));
    const norm = v => String(v || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    const plain = (t, cat) => cut(String(t).replace(/^.*?(has informed the exchange (about|regarding)|has submitted to the exchange,?|has informed the exchange,?)\s*/i, ""), 170);
    /* "label: text", or the label alone when the text only repeats the exchange's own category or the label */
    const ev = (label, t, cat) => {
      const x = plain(t, cat), nx = norm(x), nc = norm(cat), nl = norm(label), same = nx.split(" ")[0] === nl.split(" ")[0];
      if (!nx || nx === nl || (nc.length > 8 && (nx === nc || nc.includes(nx)))) return label + " announced to the exchange";
      return same ? x : label + ": " + x;
    };
    for (const a of recent) {
      const t = (a.category || "") + " " + a.title, src = "Exchange announcement, " + dmy(a.published_at);
      if (/bagging|receiving of orders|receipt of (an? )?(new )?orders?|orders? (received|won|secured|inflow|worth)|order win|contract/i.test(t)) take(pos, "orders", { when: dmy(a.published_at), event: ev("Order or contract", a.title, a.category), source: src });
      else if (/\bacquisition\b/i.test(a.category || "") || /acquir|acquisition of/i.test(a.title)) take(pos, "acq", { when: dmy(a.published_at), event: ev("Acquisition", a.title, a.category), source: src });
      else if (/dividend|bonus issue|stock split|sub-?division|buy-?back|record date/i.test(t)) take(pos, "payout", { when: dmy(a.published_at), event: ev("Payout or share-structure event", a.title, a.category), source: src });
      else if (/resignation/i.test(t)) take(neg, "resign", { when: dmy(a.published_at), event: ev("Resignation", a.title, a.category), source: src });
      else if (/action\(s\) taken|orders passed|penalt|show cause|adjudicat/i.test(t)) take(neg, "action", { when: dmy(a.published_at), event: ev("Regulatory order or action", a.title, a.category), source: src });
      else if (/deviation|variation/i.test(t)) take(neg, "deviation", { when: dmy(a.published_at), event: ev("Statement of deviation in the use of issue proceeds", a.title, a.category), source: src });
      else if (/default|insolvency|nclt|cirp|forensic|fraud/i.test(a.title)) take(neg, "legal", { when: dmy(a.published_at), event: plain(a.title, a.category), source: src });
    }
    for (const d of (o.deals || []).filter(d => d && d.deal_on && now - (ms(d.deal_on) || 0) <= 180 * DAY && sn(d.value_cr) >= 1).sort((a, b) => Number(b.value_cr) - Number(a.value_cr))) {
      const buy = /^b/i.test(String(d.side || "")), v = sn(d.value_cr), row = { when: dmy(d.deal_on), event: cut(d.client, 50) + (buy ? " bought " : " sold ") + qty(sn(d.quantity)) + " shares at ₹ " + px(sn(d.price)) + " (" + (d.kind === "block" ? "block" : "bulk") + " deal)", cr: v, source: "Exchange deal data" };
      take(buy ? pos : neg, "deal" + (buy ? "b" : "s"), row);
    }
    const Q = o.S.q, k = Q.p.length - 1;
    if (k >= 0) {
      const prev = Q.p.indexOf(Q.p[k].replace(/\d{4}$/, m => String(Number(m) - 1)));
      for (const [lab, arr] of [["Net profit", Q.pat], ["Revenue", Q.sales]]) {
        if (prev < 0 || !isN(arr[k]) || !isN(arr[prev]) || arr[k] === arr[prev]) continue;
        const up = arr[k] > arr[prev], row = { when: Q.p[k] + " quarter", event: lab + " was ₹ " + cr(arr[k]) + " Cr against ₹ " + cr(arr[prev]) + " Cr in the same quarter a year earlier", cr: arr[k], source: "Quarterly results" };
        (up ? pos : neg).unshift(row);
      }
    }
    const P = pos.slice(0, 6), N = neg.slice(0, 6);
    return P.length + N.length >= 2 ? { pos: P, neg: N, listed: true } : null;
  }

  return { build, series, holding, findCatalysts, stockMcap, typeLabel, dmy, boardLabel };
})();
