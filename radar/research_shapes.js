/* Research Desk shapes. Pure functions, no page access: the browser runs them, and the tests run the same file in Node.
   Two jobs:
   1. Live filing linkage. Every DRHP or RHP company on the Filings record (and every IPO Desk issue) becomes one entry, matched to a stored dossier by
      normalised company name or by slug, so a search for any applicant finds it and a dossier can show the filing it was written from. Nothing here is stored:
      the link is worked out from the same snapshot the Filings page reads, so it is never out of date.
   2. Shapes for the visual blocks. A dossier block is a plain table, list or text; these functions read a block that has a known id and a table that parses
      (industry mix, domestic and export, customer concentration, capacity and utilisation, capex) and return numbers to draw. A block that does not parse
      returns null, and the page falls back to the plain table, so nothing is ever drawn from a guess.
   Amounts are Rs crore. Nothing here forecasts, rates or recommends. */
const RV = (() => {
  const isN = x => typeof x === "number" && Number.isFinite(x);
  const HOSTS = ["nseindia.com", "nseindia.in", "sebi.gov.in", "bseindia.com", "bsesme.com"];   // the hosts the DRHP/RHP worker will open (radar/research_worker.py HOSTS)
  const NOISE = /^\s*detailed\s+review\s+/i;                                                   // a scraped page title that the radar sometimes leaves in front of a name

  const clean = name => String(name || "").replace(NOISE, "").replace(/\s+/g, " ").trim();
  const slugify = name => clean(name).toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/g, "");
  const key = name => clean(name).toLowerCase().replace(/&/g, " and ").replace(/\b(limited|ltd|private|pvt|the)\b/g, " ").replace(/\bcompany\b/g, "co").replace(/[^a-z0-9]+/g, " ").trim();

  const httpsUrl = u => (typeof u === "string" && /^https:\/\/[^\s/]+/i.test(u) ? u : "");
  const hostOf = u => { const m = /^https:\/\/([^/:?#]+)/i.exec(u || ""); return m ? m[1].toLowerCase() : ""; };
  const isPdf = u => { const m = /^https:\/\/[^?#]*/i.exec(u || ""); return Boolean(m) && /\.pdf$/i.test(m[0]); };
  const workerHost = u => { const h = hostOf(u); return HOSTS.some(x => h === x || h.endsWith("." + x)); };
  /* what the automatic reader can open (radar/research_worker.py doc_kind): a PDF or a ZIP on an exchange or SEBI host, or a SEBI filing page that links to the PDF */
  const readable = u => { const m = /^https:\/\/([^/:?#]+)(\/[^?#]*)?/i.exec(u || ""); if (!m || !workerHost(u)) return false; const path = (m[2] || "").toLowerCase(), sebi = m[1].toLowerCase() === "sebi.gov.in" || m[1].toLowerCase().endsWith(".sebi.gov.in"); return /\.(pdf|zip)$/.test(path) || (sebi && /^\/filings\/.*\.html?$/.test(path)); };

  /* the first usable official link: documents in the order the radar lists them (RHP first), then its filing page; https only */
  function docOf(docs, page) {
    const all = [].concat(Array.isArray(docs) ? docs : [], Array.isArray(page) && page.length ? [page] : []);
    let first = null;
    for (const d of all) {
      const url = httpsUrl(d && d[1]); if (!url) continue;
      const hit = { label: String(d[0] || "Document"), url, pdf: isPdf(url), host: hostOf(url) };
      if (hit.pdf) return hit;
      if (!first) first = hit;
    }
    return first;
  }

  const STAGE_WORDS = { rhp: "RHP filed", issue: "Issue", approved: "SEBI approved", refiled: "DRHP refiled", addendum: "Addendum filed", filed: "DRHP filed" };
  const primaryOf = st => (st.includes("rhp") || st.includes("issue") ? "RHP filed" : st.includes("approved") ? "SEBI approved" : "DRHP filed");

  function fromCompany(c) {
    const st = Array.isArray(c.st) ? c.st.slice() : [];
    const nm = clean(c.n), segs = { M: "Mainboard", S: "SME" };
    return { key: key(nm), slug: slugify(nm), name: nm, noisy: NOISE.test(String(c.n || "")), stage: st.includes("rhp") || st.includes("issue") ? "RHP" : "DRHP", flags: st, primary: primaryOf(st),
      seg: segs[c.g] || "Unclassified", exchange: c.x || "", date: c.d || "", city: c.c || "", sector: c.sec || "", industry: c.ind || "", lms: Array.isArray(c.b) ? c.b.slice() : [], moreLms: Number(c.bm) || 0,
      docs: Array.isArray(c.docs) ? c.docs.map(d => d.slice()) : [], page: Array.isArray(c.p) ? c.p.slice() : [], ticker: c.t || "", fresh: c.new || "", ipo: null, dossier: null };
  }
  function absorb(a, b) {   /* two Filings rows for one company: the richer one leads, nothing is lost */
    const lead = a.noisy && !b.noisy ? b : a, other = lead === a ? b : a;
    const out = Object.assign({}, lead);
    out.noisy = a.noisy && b.noisy;
    const rank = n => [n === n.toUpperCase() ? 0 : 1, /limited$/i.test(n) ? 1 : 0, n.length];   // the better-cased spelling names the entry, as the Filings page does
    out.name = [a.name, b.name].sort((x, y) => { const r = rank(x), q = rank(y); return q[0] - r[0] || q[1] - r[1] || q[2] - r[2]; })[0];
    out.slug = slugify(out.name);
    out.flags = [...new Set([...a.flags, ...b.flags])];
    out.stage = out.flags.includes("rhp") || out.flags.includes("issue") ? "RHP" : "DRHP";
    out.primary = primaryOf(out.flags);
    for (const f of ["exchange", "city", "sector", "industry", "ticker", "fresh"]) if (!out[f]) out[f] = other[f];
    if (out.seg === "Unclassified") out.seg = other.seg;
    if (other.date && other.date > (out.date || "")) out.date = other.date;
    out.lms = [...new Set([...out.lms, ...other.lms])];
    const seen = new Set(out.docs.map(d => d[1]));
    for (const d of other.docs) if (!seen.has(d[1])) out.docs.push(d);
    if (!out.page.length) out.page = other.page;
    return out;
  }
  function fromIpo(i) {
    const nm = clean(i.n), sme = /sme|emerge/i.test(String(i.x || ""));
    return { key: key(nm), slug: slugify(nm), name: nm, noisy: false, stage: "RHP", flags: ["rhp"], primary: "RHP filed", seg: sme ? "SME" : "Mainboard", exchange: i.x || i.ex || "", date: "", city: "", sector: "", industry: "",
      lms: Array.isArray(i.bk) ? i.bk.slice() : [], moreLms: 0, docs: Array.isArray(i.dl) && i.dl.length ? [i.dl.slice(0, 2)] : [], page: [], ticker: "", fresh: "", ipo: null, dossier: null };
  }

  /* companies = the Filings rows, ipos = the IPO Desk rows, dossiers = the stored research rows (any may be empty). One entry per company. */
  function build(companies, ipos, dossiers) {
    const byKey = new Map();
    for (const c of companies || []) {
      if (!c || !c.n || !Array.isArray(c.st) || !c.st.length) continue;
      const e = fromCompany(c); if (!e.key) continue;
      byKey.set(e.key, byKey.has(e.key) ? absorb(byKey.get(e.key), e) : e);
    }
    for (const i of ipos || []) {
      if (!i || !i.n) continue;
      const k = key(i.n); if (!k) continue;
      let e = byKey.get(k);
      if (!e) { e = fromIpo(i); byKey.set(k, e); }
      e.ipo = i;
      if (!e.lms.length && Array.isArray(i.bk)) e.lms = i.bk.slice();
      if (!e.exchange && (i.x || i.ex)) e.exchange = i.x || i.ex;
    }
    const list = [...byKey.values()], bySlug = new Map(list.map(e => [e.slug, e]));
    const orphans = [];
    for (const d of dossiers || []) {
      if (!d) continue;
      const e = bySlug.get(d.slug) || byKey.get(key(d.name));
      if (e && !e.dossier) e.dossier = d; else if (!e && d.stage !== "LISTED") orphans.push(d);
    }
    for (const e of list) { const doc = docOf(e.docs, e.page); e.doc = doc; e.queued = (e.docs || []).concat(Array.isArray(e.page) && e.page.length ? [e.page] : []).some(d => readable(httpsUrl(d && d[1]))); e.hay = [e.name, e.sector, e.industry, e.city, e.ticker, e.exchange, e.seg, e.stage, e.primary, e.lms.join(" ")].join(" ").toLowerCase(); }
    list.sort((a, b) => (b.date || "").localeCompare(a.date || "") || a.name.localeCompare(b.name));
    return { list, byKey, bySlug, orphans };
  }
  function find(idx, c) { return !idx || !c ? null : idx.bySlug.get(c.slug) || idx.byKey.get(key(c.name)) || null; }

  /* ---- numbers in table cells: "94.009", "45.90%", "1,23,456"; anything else is not a number ---- */
  function num(s) {
    if (isN(s)) return s;
    const m = /^(?:rs\.?|inr|₹)?\s*(-?\d+(?:\.\d+)?)\s*%?$/i.exec(String(s == null ? "" : s).replace(/[,\s]/g, "").replace(/^[−–]/, "-"));
    return m ? Number(m[1]) : null;
  }
  const PER = /^(FY|H[12] FY|Q[1-4] FY)\d{2}$/;
  const tbl = b => (b && b.kind === "table" && Array.isArray(b.cols) && Array.isArray(b.rows) && b.rows.every(Array.isArray) ? b : null);
  const isTotal = r => /^total/i.test(String(r[0] || ""));
  const find1 = (cols, re) => cols.findIndex(c => re.test(String(c)));
  const unitOf = h => (/rs\.?\s*cr|crore|₹/i.test(String(h || "")) ? "₹ Cr" : "");

  /* industry mix: rows are segments, columns are periods; the share is recomputed from the amounts, so it always adds to 100 */
  function mix(b) {
    if (!tbl(b)) return null;
    const periods = b.cols.map((c, i) => [c, i]).filter(([c, i]) => i > 0 && PER.test(String(c).trim())).map(([label, i]) => ({ label: String(label).trim(), i }));
    if (!periods.length) return null;
    const rows = b.rows.filter(r => !isTotal(r)).map(r => ({ name: String(r[0]), v: periods.map(p => num(r[p.i])) }));
    if (rows.length < 2 || rows.some(r => r.v.every(x => x == null))) return null;
    const totals = periods.map((_, j) => rows.reduce((s, r) => s + (isN(r.v[j]) ? r.v[j] : 0), 0));
    const tr = b.rows.find(isTotal), printed = tr ? periods.map(p => num(tr[p.i])) : periods.map(() => null);
    return { unit: unitOf(b.cols[0]), periods, rows, totals, printed };
  }
  /* domestic and export: two amount rows and, optionally, a share row */
  function geo(b) {
    const m = mix(b && Object.assign({}, b, { rows: (b.rows || []).filter(r => !/contribution|share|%/i.test(String(r[0]))) }));
    if (!m) return null;
    const dom = m.rows.find(r => /india|domestic/i.test(r.name)), exp = m.rows.find(r => /export|overseas|international/i.test(r.name));
    if (!dom || !exp || dom.v.some(x => x == null) || exp.v.some(x => x == null)) return null;
    return { unit: m.unit, periods: m.periods, domestic: dom.v, export: exp.v, domName: dom.name, expName: exp.name };
  }
  /* customer concentration: count, top-N share, largest share, per period */
  function concentration(b) {
    if (!tbl(b)) return null;
    const periods = b.cols.map((c, i) => [c, i]).filter(([c, i]) => i > 0 && PER.test(String(c).trim())).map(([label, i]) => ({ label: String(label).trim(), i }));
    if (!periods.length) return null;
    const get = re => { const r = b.rows.find(x => re.test(String(x[0]))); return r ? periods.map(p => num(r[p.i])) : null; };
    const count = get(/total customers|number of customers|customers\b/i), top = get(/top\s*\d+|top ten/i), largest = get(/largest|single customer|biggest/i);
    const n = (b.rows.map(r => /top\s*(\d+)/i.exec(String(r[0]))).find(Boolean) || [])[1];
    if (!top && !largest) return null;
    return { periods, count, top, topN: n ? Number(n) : null, largest };
  }
  /* capacity: installed tonnes per unit from the facilities table, utilisation per unit from the capacity table */
  function capacity(blocks) {
    const by = id => (blocks || []).find(b => b && b.id === id), fac = tbl(by("facilities")), cap = tbl(by("capacity"));
    if (!fac && !cap) return null;
    const rowsOf = t => (t ? t.rows : []);
    const col = (t, re) => (t ? find1(t.cols, re) : -1);
    const fi = { loc: col(fac, /location/i), fc: col(fac, /forging.*capacity/i), mc: col(fac, /machining.*capacity/i), pr: col(fac, /process/i) };
    const ci = { fu: col(cap, /forging.*utili/i), mu: col(cap, /machining.*utili/i), fo: col(cap, /forging.*output/i), mo: col(cap, /machining.*output/i) };
    const units = [];
    const mk = name => { let u = units.find(x => x.name === name); if (!u) { u = { name, location: "", processes: "", fInst: null, mInst: null, fUtil: null, mUtil: null, fOut: null, mOut: null }; units.push(u); } return u; };
    for (const r of rowsOf(fac)) {
      if (isTotal(r)) continue;
      const u = mk(String(r[0]));
      if (fi.loc >= 0) u.location = String(r[fi.loc] || ""); if (fi.pr >= 0) u.processes = String(r[fi.pr] || "");
      if (fi.fc >= 0) u.fInst = num(r[fi.fc]); if (fi.mc >= 0) u.mInst = num(r[fi.mc]);
    }
    let total = null;
    for (const r of rowsOf(cap)) {
      const isT = isTotal(r), u = isT ? { name: "Total", fInst: null, mInst: null } : mk(String(r[0]));
      if (ci.fu >= 0) u.fUtil = num(r[ci.fu]); if (ci.mu >= 0) u.mUtil = num(r[ci.mu]);
      if (ci.fo >= 0) u.fOut = num(r[ci.fo]); if (ci.mo >= 0) u.mOut = num(r[ci.mo]);
      if (isT) total = u;
    }
    for (const u of units) {   // installed tonnes missing from the facilities table: implied output divided by utilisation, labelled as derived by the caller
      u.fDerived = u.fInst == null && isN(u.fOut) && isN(u.fUtil) && u.fUtil > 0; if (u.fDerived) u.fInst = Math.round(u.fOut / (u.fUtil / 100));
      u.mDerived = u.mInst == null && isN(u.mOut) && isN(u.mUtil) && u.mUtil > 0; if (u.mDerived) u.mInst = Math.round(u.mOut / (u.mUtil / 100));
    }
    const facTotal = rowsOf(fac).find(isTotal);
    if (total) { total.fInst = facTotal && fi.fc >= 0 ? num(facTotal[fi.fc]) : units.reduce((s, u) => s + (isN(u.fInst) ? u.fInst : 0), 0) || null; total.mInst = facTotal && fi.mc >= 0 ? num(facTotal[fi.mc]) : units.reduce((s, u) => s + (isN(u.mInst) ? u.mInst : 0), 0) || null; }
    const usable = units.filter(u => isN(u.fInst) || isN(u.mInst));
    if (usable.length < 1) return null;
    return { units: usable, total, hasUtil: usable.some(u => isN(u.fUtil) || isN(u.mUtil)), hasForging: usable.some(u => isN(u.fInst)), hasMachining: usable.some(u => isN(u.mInst)) };
  }
  /* capex / objects of the issue: item, vendor, amount, condition */
  function capex(b) {
    if (!tbl(b)) return null;
    const ai = b.cols.findIndex((c, i) => i > 0 && /rs\.?\s*cr|crore|amount|₹/i.test(String(c)));
    if (ai < 0) return null;
    const vi = find1(b.cols, /vendor|supplier/i), ci = find1(b.cols, /condition|status|type/i);
    const items = b.rows.filter(r => !isTotal(r)).map(r => ({ name: String(r[0]), vendor: vi >= 0 ? String(r[vi] || "") : "", v: num(r[ai]), cond: ci >= 0 ? String(r[ci] || "") : "" }));
    if (items.length < 2 || items.some(x => x.v == null || x.v < 0)) return null;
    const tr = b.rows.find(isTotal), printed = tr ? num(tr[ai]) : null, sum = items.reduce((s, x) => s + x.v, 0);
    const cond = ci >= 0 && items.every(x => x.cond) ? items.map(x => (/^\s*new\b/i.test(x.cond) ? "New" : "Second-hand or refurbished")) : null;
    return { items, sum, printed, condGroups: cond };
  }
  /* "6 of 7": how many of the company's end-markets a peer also serves */
  function overlap(b) {
    if (!tbl(b)) return null;
    const oi = find1(b.cols, /shared|overlap/i); if (oi < 0) return null;
    const ti = find1(b.cols, /ticker/i);
    const rows = b.rows.map(r => { const m = /(\d+)\s*(?:of|\/)\s*(\d+)/i.exec(String(r[oi] || "")); return m ? { name: String(r[0]), ticker: ti >= 0 ? String(r[ti] || "") : "", n: Number(m[1]), of: Number(m[2]) } : null; });
    return rows.every(Boolean) && rows.length >= 2 ? rows : null;
  }
  /* a descriptive table becomes cards: the first column is the title, the rest are labelled fields */
  function cards(b, max) {
    if (!tbl(b) || b.cols.length < 2 || !b.rows.length || b.rows.length > (max || 12)) return null;
    return b.rows.map(r => ({ title: String(r[0] || ""), fields: b.cols.slice(1).map((c, i) => ({ label: String(c), text: String(r[i + 1] == null ? "" : r[i + 1]) })).filter(f => f.text) }));
  }
  /* "Valve bodies and internals; gate, stem and seat-ring parts; …" -> short phrases for pills */
  function phrases(text, max) {
    const parts = String(text || "").split(/\s*;\s*/).map(s => s.trim()).filter(Boolean);
    return { shown: parts.slice(0, max || 8), more: Math.max(0, parts.length - (max || 8)) };
  }
  /* axis ticks: a round step that gives 3 to 5 lines and always includes zero when the data spans it */
  function ticks(lo, hi, want) {
    let a = Math.min(0, lo), b = Math.max(0, hi); if (a === b) b = a + 1;
    const raw = (b - a) / (want || 4), mag = Math.pow(10, Math.floor(Math.log10(raw))), step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) || raw;
    const out = []; for (let t = Math.floor(a / step) * step; ; t += step) { out.push(Math.round(t / step) * step); if (t >= b - step * 0.001) break; }   // the top tick is the first at or above the largest value, so no bar leaves the chart
    return { min: out[0], max: out[out.length - 1], step, ticks: out };
  }
  return { HOSTS, clean, slugify, key, httpsUrl, isPdf, workerHost, readable, docOf, primaryOf, STAGE_WORDS, build, find, num, mix, geo, concentration, capacity, capex, overlap, cards, phrases, ticks };
})();
