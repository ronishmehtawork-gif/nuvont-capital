/* ---------- Research Desk ----------
   Reads company dossiers from the database through the signed-in session, draws them with DOM calls only (no markup is ever parsed from data),
   and builds a Listed Coverage view on demand for any listed company from tables that already exist. Nothing here is embedded in the page. */
const RS = { idx: null, fil: null, have: new Map(), admin: null, cur: null, tab: "r", sub: "s", q: "", c: "", t: "", live: {}, err: "", found: null, token: 0, shown: 12, stubs: [] };
const TIER = { COMPLETE_DOSSIER: ["Complete Dossier", "t-complete"], DRHP_DISSECTION: ["DRHP Dissection", "t-dissect"], LISTED_COVERAGE: ["Listed Coverage", "t-listed"] };
const RSUBS = [["s", "Summary & Ratios"], ["pl", "P&L Statement"], ["bs", "Balance Sheet"], ["cf", "Cash Flow"], ["pc", "Peer Comps & Valuation"]];
const rdOn = () => MODE !== "open" && Boolean(CFG.url);
const rdSlug = s => /^[a-z0-9]+(-[a-z0-9]+)*$/.test(s || "") && s.length <= 80;
const rdTick = s => /^[A-Z0-9&.-]{1,30}$/.test(s || "");
const rdKey = RV.key;   // one normalised company name for the Filings record, the IPO Desk and the dossiers (see research_shapes.js)
const rdLink = slug => "#v=research&c=" + encodeURIComponent(slug);
/* opening a company or going back to the list is a step in the browser history, so Back does what people expect */
function rdPush() { const p = new URLSearchParams(); p.set("v", "research"); rdHashParams(p); history.pushState(null, "", location.pathname + location.search + "#" + p); }

/* ---- number formats: every amount is Rs crore, per-share prices rupees, ratios per cent ---- */
const rdN = (x, d) => (RM.isN(x) ? minus(x.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })) : null);
const rdMoney = v => (RM.isN(v) ? (v !== 0 && Math.abs(v) < 1 ? "₹" + rdN(v * 100, 2) + " lakh" : "₹" + rdN(v, 2) + " Cr") : null);   // crore, or lakh for an amount too small to read in crore
const FMT = { cr: x => rdN(x, 2), pct: x => { const s = rdN(x, 1); return s == null ? null : s + "%"; }, x: x => { const s = rdN(x, 1); return s == null ? null : s + "x"; }, d: x => rdN(x, 0), r: x => rdN(x, 2) };
/* null prints "n.m." (the base was zero, negative or missing), na prints "n.a." (the line does not apply), none prints a dash (not disclosed) */
const rdCell = (kind, v, na, none) => { if (na) return "n.a."; const s = FMT[kind](v); return s == null ? (none ? "–" : "n.m.") : s; };
const rdTd = (text, cls) => { const td = el("td", "rd-n" + (cls ? " " + cls : ""), text); if (text === "n.m." || text === "n.a." || text === "–") td.classList.add("rd-nm"); return td; };
const rdTag = tag => { const s = el("span", "rd-tag", tag); s.title = "Source tag"; return s; };

function rdTable(head, rows, o = {}) {
  const wrap = el("div", "rd-scroll"), t = el("table", "rd-tbl" + (o.cls ? " " + o.cls : ""));
  if (o.cap) t.appendChild(el("caption", "sr", o.cap));
  const hr = el("tr");
  head.forEach((h, i) => { const th = el("th", (o.num || []).includes(i) ? "rd-n" : "", h); th.scope = "col"; hr.appendChild(th); });
  t.appendChild(el("thead")).appendChild(hr);
  const tb = el("tbody");
  for (const r of rows) {
    const tr = el("tr", r.cls || "");
    r.cells.forEach((c, i) => {
      if (c instanceof Node) { tr.appendChild(c); return; }
      const isNum = (o.num || []).includes(i), txt = c == null ? "" : String(c);
      if (i === 0 && !r.nohead) { const th = el("th", "rd-rh", txt); th.scope = "row"; tr.appendChild(th); }
      else tr.appendChild(isNum ? rdTd(txt) : el("td", null, txt));
    });
    tb.appendChild(tr);
  }
  t.appendChild(tb); wrap.appendChild(t);
  if (o.trend) { const n = rvTrends(tb, head, rows); if (n) wrap.dataset.arrows = String(n); }
  return wrap;
}

/* ---- Research Side: one renderer per block kind ---- */
function rdBlock(b, blocks) {
  const sec = el("section", "rd-block"); sec.id = "rb-" + b.id;
  const h = el("div", "rd-bh");
  if (b.no != null) h.appendChild(el("span", "rd-no", String(b.no)));
  h.appendChild(el("h3", null, b.title));
  if (b.tag) h.appendChild(rdTag(b.tag));
  sec.appendChild(h);
  if (b.question) sec.appendChild(el("p", "rd-q-line", "The question: " + b.question));
  if (b.intro) sec.appendChild(el("p", "rd-intro", b.intro));
  const K = {
    text: () => (b.paras || []).forEach(p => sec.appendChild(el("p", "rd-p", p))),
    list: () => { const ul = el("ul", "rd-ul"); (b.items || []).forEach(x => ul.appendChild(el("li", null, x))); sec.appendChild(ul); },
    table: (into) => {
      const t = rdTable(b.cols || [], (b.rows || []).map((r, i, a) => ({ cells: r, cls: /^total/i.test(String(r[0])) && i === a.length - 1 ? "rd-sumrow" : "" })), { num: b.num, cap: b.title, trend: true });
      (into || sec).appendChild(t);
      if (t.dataset.arrows) (into || sec).appendChild(el("p", "rd-foot rv-arrow-note", "▲ ▼ ▬ show the change from the previous period in the table, worked out from the figures printed in it. They show direction only; a fall in a cost line is not a warning by itself."));
    },
    steps: () => { const ol = el("ol", "rd-steps"); (b.steps || []).forEach(s => { const li = el("li"); li.appendChild(el("b", null, s.t)); li.appendChild(el("span", null, s.d)); ol.appendChild(li); }); sec.appendChild(ol); },
    milestones: () => { const ol = el("ol", "rd-mile"); (b.items || []).forEach(m => { const li = el("li"); li.appendChild(el("span", "rd-yr", m.y)); const d = el("div"); d.appendChild(el("b", null, m.t)); d.appendChild(el("span", null, m.d)); li.appendChild(d); ol.appendChild(li); }); sec.appendChild(ol); },
    chain: () => { const ol = el("ol", "rd-chain"); (b.stages || []).forEach(s => { const li = el("li", s.you ? "rd-you" : ""); li.appendChild(el("b", null, s.t)); li.appendChild(el("span", null, s.d)); ol.appendChild(li); }); sec.appendChild(ol); },
    offer: () => { sec.appendChild(rdTable(b.cols || [], (b.rows || []).map(r => ({ cells: r })), { num: b.num, cap: b.title })); if (Array.isArray(b.checks) && b.checks.length) { const ul = el("ul", "rd-ul"); b.checks.forEach(x => ul.appendChild(el("li", null, x))); sec.appendChild(ul); } },
    terms: () => { const dl = el("dl", "rd-kv"); (b.items || []).forEach(x => { if (x && x.t && x.d) { dl.appendChild(el("dt", null, x.t)); dl.appendChild(el("dd", null, x.d)); } }); sec.appendChild(dl); },
    kv: () => { const dl = el("dl", "rd-kv"); (b.pairs || []).forEach(([k, v]) => { dl.appendChild(el("dt", null, k)); dl.appendChild(el("dd", null, v == null ? "–" : String(v))); }); sec.appendChild(dl); },
    questions: () => (b.groups || []).forEach(g => {
      sec.appendChild(el("h4", "rd-theme", g.theme));
      const ol = el("ol", "rd-qs"); ol.start = (g.items[0] || {}).n || 1;
      g.items.forEach(q => ol.appendChild(el("li", null, q.q)));
      sec.appendChild(ol);
    }),
  };
  const vis = rvVisual(b, blocks || []);
  if (vis) {   // facilities and capacity always show every row and measure; other tables sit behind a toggle
    sec.appendChild(vis.node);
    if (b.kind === "table" && !vis.keepTable && b.id !== "facilities" && b.id !== "capacity") { const d = el("details", "rv-raw"); d.appendChild(el("summary", null, "Show the table")); K.table(d); sec.appendChild(d); }
    else if (b.kind === "table") K.table();
  } else (K[b.kind] || (() => {}))();
  if (b.foot) sec.appendChild(el("p", "rd-foot", b.foot));
  const rt = [["Why it is this way", b.why], ["What it means", b.sowhat], ["What would settle it", b.verify]].filter(x => x[1]);
  if (rt.length) {   // the analyst's read-through: cause, consequence, and the document or question that would confirm it
    const box = el("div", "rd-read"); box.setAttribute("role", "note");
    rt.forEach(([k, v]) => { const row = el("p", "rd-read-row"); row.appendChild(el("b", null, k)); row.appendChild(el("span", null, v)); box.appendChild(row); });
    sec.appendChild(box);
  }
  return sec;
}

/* ---- the right-hand column: small cards that sit beside the sections, so the page has no empty side. Every figure is read from what the dossier already stores. ---- */
const rdJump = id => { const t = $("#rb-" + id); if (t) t.scrollIntoView({ block: "start", behavior: REDUCED ? "auto" : "smooth" }); };
function rdRailCard(title, icon) {
  const card = el("section", "rr-card"), h = el("h3", "rr-h"); h.appendChild(rvIc(icon)); h.appendChild(document.createTextNode(title)); card.appendChild(h); return card;
}
function rdRailRows(rows) {
  const dl = el("dl", "rr-rows");
  for (const [k, v, extra] of rows) { const r = el("div", "rr-row"); r.appendChild(el("dt", null, k)); const dd = el("dd"); dd.appendChild(document.createTextNode(v)); if (extra) dd.appendChild(extra); r.appendChild(dd); dl.appendChild(r); }
  return dl;
}
function rdRailLink(text, id) {
  const a = el("a", "rr-link", text); a.href = "#rb-" + id; a.addEventListener("click", e => { e.preventDefault(); rdJump(id); }); return a;
}
function rdRail(c, blocks) {
  const rail = el("aside", "rd-rail"); rail.setAttribute("aria-label", "At a glance");
  const cr = x => "₹ " + rdN(x, 2) + " Cr";
  // 1. the offer: how it splits, and how much of the fresh issue the objects account for
  const ob = blocks.find(b => b && b.id === "objects" && b.kind === "offer" && b.issue);
  if (ob) {
    const iss = ob.issue, rec = RM.offerRecon(ob), card = rdRailCard("The offer at a glance", "rupee"), rows = [];
    if (rec.doubt) {
      card.appendChild(el("p", "rr-note", "The issue size read for this company does not agree with the other figures read from the same document, so it is not shown here. It is queued to be read again."));
      card.appendChild(rdRailLink("See the objects as read", "objects")); rail.appendChild(card);
    } else {
    if (RM.isN(iss.total)) rows.push(["Total offer", cr(iss.total)]);
    if (RM.isN(iss.fresh)) rows.push(["Fresh issue", cr(iss.fresh), RM.isN(iss.total) && iss.total ? el("small", null, rdN(iss.fresh / iss.total * 100, 1) + "%") : null]);
    if (RM.isN(iss.ofs) && iss.ofs > 0) rows.push(["Offer for sale", cr(iss.ofs), RM.isN(iss.total) && iss.total ? el("small", null, rdN(iss.ofs / iss.total * 100, 1) + "%") : null]);
    if (rows.length) card.appendChild(rdRailRows(rows));
    if (rec.target) {
      const pct = Math.max(0, Math.min(100, rec.assigned / rec.target * 100)), done = Math.abs(rec.gap) <= rec.tol;
      const m = el("div", "rr-meter"), t = rvTrack(pct, "rv-f"); t.setAttribute("role", "img"); t.setAttribute("aria-label", "Fresh issue matched to objects: " + rdN(pct, 1) + "%"); m.appendChild(t);
      m.appendChild(el("p", null, done ? "The objects listed account for the whole fresh issue." : cr(rec.assigned) + " of " + cr(rec.target) + " (" + rdN(pct, 1) + "%) is matched to objects. " + cr(Math.abs(rec.gap)) + (rec.gap < 0 ? " over." : " is not matched.")));
      card.appendChild(m);
    }
    card.appendChild(rdRailLink("See every check on the offer", "objects")); rail.appendChild(card);
    }
  }
  // 2. the balance sheet and cash, for the latest full year (the top of the page already shows revenue, EBITDA and PAT)
  const fin = c.financials || {}, M = (fin.periods || []).length && (fin.pl || []).length ? RM.metrics(fin, rdAsOf(c)) : null;
  if (M && M.n) {
    const L = M.last, pv = M.prior[L], chg = arr => (pv >= 0 && RM.pos(arr[pv]) && RM.isN(arr[L]) ? (arr[L] / arr[pv] - 1) * 100 : null);
    const card = rdRailCard("Balance sheet and cash, " + (M.periods[L] || ""), "balance"), rows = [];
    const amt = v => (v !== 0 && Math.abs(v) < 1 ? "₹ " + rdN(v * 100, 2) + " lakh" : cr(v));   // an amount under one crore is shown in lakh
    const add = (k, arr, withDelta) => { if (!RM.isN(arr[L])) return; rows.push([k, amt(arr[L]), withDelta ? rvDelta(chg(arr)) : null]); };
    add("Net worth", M.nw, true); add("Total debt", M.debt, false);
    if (!M.na.de && RM.isN(M.de[L])) rows.push(["Debt to equity", rdN(M.de[L], 2) + "x"]);
    add("Operating cash flow", M.cfo, false);
    if (!M.na.cfoEbitda && RM.isN(M.cfoEbitda[L])) rows.push(["Cash flow / EBITDA", rdCell("pct", M.cfoEbitda[L])]);
    if (rows.length) {
      card.appendChild(rdRailRows(rows));
      const go = el("button", "rr-link", "Open all the financials"); go.type = "button"; go.addEventListener("click", () => { const b = document.querySelector('.rd-tabs button[data-k="f"]'); if (b) b.click(); window.scrollTo(0, 0); }); card.appendChild(go);
      rail.appendChild(card);
    }
  }
  // 3. how the dossier was read
  {
    const vs = rdVersOf(c), last = vs[vs.length - 1] || {}, tagged = blocks.filter(b => b && b.tag).length, card = rdRailCard("How this was read", "doc");
    const rows = [["Sections", String(blocks.length)], ["Carrying a page reference", tagged + " of " + blocks.length]];
    if (vs.length) rows.push(["Offer documents read", String(vs.length)]);
    if (last.scanned) rows.push(["Latest read", fmt(String(last.scanned).slice(0, 10))]);
    card.appendChild(rdRailRows(rows));
    card.appendChild(el("p", "rr-note", "A tag such as [D p.9] gives the page of the offer document a figure was taken from. Tags marked [CALC] are worked out here from those figures."));
    rail.appendChild(card);
  }
  // 4. terms this company's own document defines
  const gl = blocks.find(b => b && b.id === "glossary"), terms = gl && Array.isArray(gl.items) ? gl.items.filter(x => x && typeof x.t === "string" && x.t && typeof x.d === "string" && x.d) : [];
  if (terms.length >= 3) {
    const card = rdRailCard("Terms in this company's document", "terms"), ul = el("ul", "rr-terms");
    terms.slice(0, 6).forEach(x => { const li = el("li"); li.appendChild(el("b", null, x.t)); li.appendChild(el("span", null, x.d.length > 96 ? x.d.slice(0, 93).replace(/\s+\S*$/, "") + "…" : x.d)); ul.appendChild(li); });
    card.appendChild(ul); card.appendChild(rdRailLink(terms.length > 6 ? "All " + terms.length + " terms" : "The full glossary", "glossary")); rail.appendChild(card);
  }
  return rail.children.length ? rail : null;
}

/* the company background card: who the company is, when it began, who owns and runs it. Every line is taken from sections already stored for the company; a line with no source is left out. */
function rdBgCard(lead, facts, tag) {
  const box = el("section", "rd-bg"); box.id = "rb-background"; box.setAttribute("aria-label", "Company background");
  const h = el("div", "rd-bg-h"); h.appendChild(el("h3", null, "Company background")); if (tag) h.appendChild(rdTag(tag)); box.appendChild(h);
  const grid = el("div", "rd-bg-grid"), txt = el("div", "rd-bg-t"); lead.forEach((p, i) => txt.appendChild(el("p", i ? "rd-bg-p" : "rd-bg-lead", p)));
  const dl = el("dl", "rd-bg-f"); facts.forEach(([k, v]) => { const r = el("div"); r.appendChild(el("dt", null, k)); r.appendChild(el("dd", null, v)); dl.appendChild(r); });
  grid.appendChild(txt); grid.appendChild(dl); box.appendChild(grid);
  return box;
}
function rdBackground(blocks) {
  try {
    const by = id => blocks.find(b => b && b.id === id), cut = (t, n) => { const x = String(t == null ? "" : t).replace(/\s+/g, " ").trim(); return x.length > n ? x.slice(0, n - 1).replace(/\s+\S*$/, "") + "…" : x; };
    const cell = v => { const x = String(v == null ? "" : v).trim(); return x && x !== "–" && !/^not disclosed$/i.test(x) ? x : ""; };
    const facts = [], co = by("company"), jr = by("journey"), pr = by("promoters"), mg = by("management"), sh = by("shareholding");
    const lead = co && Array.isArray(co.paras) ? co.paras.filter(Boolean).slice(0, 2) : [];
    const it = jr && Array.isArray(jr.items) ? jr.items.filter(x => x && x.y && x.t) : [];
    if (it.length) { facts.push(["Began", it[0].y + ": " + cut(it[0].t, 90)]); if (it.length > 1) { const l = it[it.length - 1]; facts.push(["Latest milestone", l.y + ": " + cut(l.t, 90)]); } }
    const names = (t, n) => (t && t.kind === "table" && Array.isArray(t.rows) ? t.rows.map(r => cell(r[0])).filter(Boolean).slice(0, n) : []);
    const pn = names(pr, 4); if (pn.length) facts.push(["Promoters", pn.join(", ")]);
    if (sh && sh.kind === "table" && Array.isArray(sh.cols) && Array.isArray(sh.rows)) {
      const ci = sh.cols.findIndex(c => /%\s*before/i.test(c)), row = sh.rows.find(r => /^promoters?\b/i.test(String(r[0] || "")) && !/group/i.test(String(r[0] || "")));
      if (ci > 0 && row && cell(row[ci])) facts.push(["Promoter holding before the offer", cell(row[ci])]);
    }
    if (mg && mg.kind === "table" && Array.isArray(mg.rows)) {
      const lead3 = mg.rows.map(r => (cell(r[0]) ? cell(r[0]) + (cell(r[1]) ? ", " + cut(cell(r[1]), 40) : "") : "")).filter(Boolean).slice(0, 3);
      if (lead3.length) facts.push(["Leadership", lead3.join("; ")]);
    }
    if (!lead.length || facts.length < 2) return null;
    return rdBgCard(lead, facts, co && co.tag);
  } catch (e) { return null; }
}

/* the catalysts band: the block read from the document when there is one, otherwise the two lists drawn from blocks already stored */
function rdCatalysts(blocks, listed) {
  try {
    const stored = blocks.find(b => b && b.id === "catalysts" && b.kind === "catalysts"), ok = stored && ((stored.pos || []).length + (stored.neg || []).length) >= 2;
    if (listed && !ok) return null;                                  // a listed company has no offer document to draw a fallback from
    const vis = rvCatalysts(ok ? stored : RM.deriveCatalysts(blocks));
    return vis ? vis.node : null;
  } catch (e) { return null; }                                            // a band that cannot be drawn leaves the sections as they were
}

function rdResearch(c) {
  const wrap = el("div", "rd-res"), blocks = (c.research && c.research.blocks) || [];
  if (!blocks.length) { wrap.appendChild(el("p", "rd-empty", "No research sections are stored for this company yet.")); return wrap; }
  const nav = el("nav", "rd-index"); nav.setAttribute("aria-label", "Sections of this dossier");
  nav.appendChild(el("span", "rd-index-h", "In this dossier"));
  const body = el("div", "rd-blocks"); let grp = null;
  const ref = Number((c.valuation || {}).fresh_issue_cr);       // the issue size the filing summary read from the same document: the objects block is checked against it, never saved with it
  for (const b of blocks) if (b && b.id === "objects" && b.kind === "offer") Object.defineProperty(b, "_ref", { value: ref > 0 ? ref : null, enumerable: false, configurable: true, writable: true });
  const link = (id, label) => { const a = el("a", null, label); a.href = "#rb-" + id; a.addEventListener("click", e => { e.preventDefault(); rdJump(id); }); nav.appendChild(a); };
  const src = c.source || {}, late = Array.isArray(src.late) ? src.late : [];
  const listed = c.stage === "LISTED";
  if (listed && src.auto !== true) body.appendChild(rdListedNote(c));
  if (src.auto === true && !listed && RD_LATE.some(n => !late.includes(n))) body.appendChild(el("p", "rd-deepnote", "More sections for this company (a glossary of its own terms, people, order book, shareholding, litigation, related parties, dated catalysts and more) are still being read and will appear here when they are ready."));
  let bg = rdBackground(blocks);
  if (!bg && listed && c.bg) bg = rdBgCard(c.bg.lead || [], c.bg.facts || [], c.annual && c.annual.merged ? "[SECONDARY] [AR]" : "[SECONDARY]");
  if (bg) { link("background", "Company background"); body.appendChild(bg); }
  const cat = rdCatalysts(blocks, listed);
  if (cat) { link("catalysts", "Catalysts"); body.appendChild(cat); }
  for (const b of blocks) {
    if (b.id === "catalysts") continue;                                   // drawn once, as the band at the top
    if (b.group && b.group !== grp) { grp = b.group; body.appendChild(el("h2", "rd-group", grp)); }
    link(b.id, (b.no != null ? b.no + ". " : "") + b.title); body.appendChild(rdBlock(b, blocks));
    if (b.id === "business" && Array.isArray(c.pics) && c.pics.length) { link("pictures", "Pictures from the offer document"); body.appendChild(rvPictures(c.pics)); }
  }
  wrap.appendChild(nav); wrap.appendChild(body);
  let rail = null; try { rail = rdRail(c, blocks); } catch (e) { rail = null; }   // the side cards are a convenience: if one cannot be drawn the sections still show
  if (rail) { wrap.appendChild(rail); wrap.classList.add("has-rail"); }
  return wrap;
}

/* ---- Financials Side ---- */
/* the filing date of the newest offer document read for a company: a year that ends after it cannot be a whole year, so it is treated as a part-year column */
const rdAsOf = c => { const ds = rdVersOf(c).map(v => Date.parse(String(v && v.date || "").slice(0, 10))).filter(Number.isFinite); return ds.length ? Math.max(...ds) : Date.now(); };
/* a part-year cell is left blank for the ratios that need a whole year, never filled with a figure that would read as a fall */
const rdPcell = (M, i, kind, v, na) => (M.part[i] && !RM.isN(v) && !na ? "–" : rdCell(kind, v, na));
/* one short note under a statement or the key figures when a column covers only part of a year, saying what each such column is set against */
function rdPartNote(M) {
  const cols = M.periods.map((p, i) => i).filter(i => M.part[i]);
  if (!cols.length) return null;
  const bits = cols.map(i => {
    const p = M.periods[i], j = M.prior[i], y = M.revYoy[i];
    return j >= 0 && RM.isN(y) ? p + " revenue is " + (y >= 0 ? "up " : "down ") + rdN(Math.abs(y), 1) + "% against " + M.periods[j] : p + " has no matching earlier part-year column printed, so no growth is shown for it";
  });
  return el("p", "rd-foot rd-partnote", cols.map(i => M.periods[i]).join(", ") + (cols.length > 1 ? " cover" : " covers") + " part of a year. A part-year is set only against the same part of the year before (" + bits.join("; ") + "), never against a full year. Return, turnover and working-capital-day ratios need a whole year, so they are not worked out for it.");
}

function rdStatement(fin, key, M) {
  const P = fin.periods || [], rows = fin[key] || [], out = el("div");
  if (!rows.length) { out.appendChild(el("p", "rd-empty", "This statement is not stored for this company.")); return out; }
  const trs = rows.map(r => {
    if (r.kind === "head" || !Array.isArray(r.v)) { const td = el("td", "rd-headrow", r.label); td.colSpan = P.length + 2; return { cells: [td], cls: "rd-head", nohead: true }; }
    const cells = [r.label].concat(r.v.map(v => rdTd(FMT.cr(v) == null ? "–" : FMT.cr(v))));
    const tg = el("td", "rd-src"); if (r.tag) tg.appendChild(rdTag(r.tag)); cells.push(tg);
    return { cells, cls: r.kind === "total" ? "rd-sumrow" : r.kind === "sub" ? "rd-subrow" : "" };
  });
  const calc = [];
  const add = (label, arr, kind, na) => { if (!na && arr.some(RM.isN)) calc.push({ cells: [label].concat(arr.map((v, i) => rdTd(rdPcell(M, i, kind, v)))).concat([(() => { const t = el("td", "rd-src"); t.appendChild(rdTag("[CALC]")); return t; })()]), cls: "rd-calc" }); };
  if (key === "cf") { add("CFO / EBITDA", M.cfoEbitda, "pct", M.na.cfoEbitda); add("CFO / PAT", M.cfoPat, "pct"); }
  if (key === "pl") { add("Revenue growth, year on year (a part-year against the same part of the year before)", M.revYoy, "pct"); add("EBITDA (profit before tax + finance costs + depreciation)", M.ebitda, "cr", M.na.ebitda); add("EBITDA margin", M.ebitdaM, "pct", M.na.ebitdaM); add("PAT margin", M.patM, "pct"); }
  out.appendChild(rdTable(["₹ Cr"].concat(P, ["Source"]), trs.concat(calc), { num: P.map((_, i) => i + 1), cap: key === "pl" ? "Profit and loss" : key === "bs" ? "Balance sheet" : "Cash flow" }));
  if (key === "bs") {
    const a = RM.idx(rows).total_assets, b = RM.idx(rows).total_el;
    if (a && b) { const gap = Math.max(0, ...a.map((x, i) => (RM.isN(x) && RM.isN(b[i]) ? Math.abs(x - b[i]) : 0))); out.appendChild(el("p", "rd-foot", gap < 0.0015 ? "Check: total assets equal total equity and liabilities in every period." : "Check: total assets and total equity and liabilities differ by up to ₹ " + FMT.cr(gap) + " Cr.")); }
  }
  const pn = rdPartNote(M); if (pn) out.appendChild(pn);
  for (const n of fin.notes || []) out.appendChild(el("p", "rd-foot", n));
  return out;
}

const rdTile = (label, big, sub, na, icon, delta) => {
  const t = el("div", "rd-tile"), l = el("span", "rd-tl"); if (icon) { l.appendChild(rvIc(icon)); l.appendChild(el("span", null, label)); } else l.textContent = label; t.appendChild(l);
  const v = el("span", "rd-tv" + (big === "n.m." || big === "n.a." ? " rd-nm" : ""), big); t.appendChild(v);
  const s2 = el("span", "rd-ts", sub || " "); if (delta) { s2.appendChild(document.createTextNode(" ")); s2.appendChild(delta); } t.appendChild(s2); return t;
};
function rdKpis(M) {
  const L = M.last, p = M.periods[L] || "", g = (a, k, na) => rdCell(k, a[L], na);
  const strip = el("div", "rd-kpis"); strip.setAttribute("role", "group"); strip.setAttribute("aria-label", "Key figures, " + p + (M.part.some(Boolean) ? ", latest full year" : ""));
  const small = (a, na) => !na && RM.isN(a[L]) && a[L] !== 0 && Math.abs(a[L]) < 1;     // an amount under one crore is shown in lakh
  const cr = (a, na) => (small(a, na) ? rdN(a[L] * 100, 2) : na ? "n.a." : rdCell("cr", a[L])), u = (a, na) => (small(a, na) ? "₹ lakh" : "₹ Cr");
  const pv = M.prior[L], chg = arr => (pv >= 0 && RM.pos(arr[pv]) && RM.isN(arr[L]) ? (arr[L] / arr[pv] - 1) * 100 : null);
  strip.appendChild(rdTile("Topline", cr(M.rev), u(M.rev) + " · " + p, false, "rupee", rvDelta(M.revYoy[L], "y/y")));
  strip.appendChild(rdTile("EBITDA", cr(M.ebitda, M.na.ebitda), M.na.ebitda ? "Not applicable" : u(M.ebitda, M.na.ebitda) + " · margin " + g(M.ebitdaM, "pct", M.na.ebitdaM), false, "chart", M.na.ebitda ? null : rvDelta(chg(M.ebitda), "y/y")));
  strip.appendChild(rdTile("PAT", cr(M.pat), u(M.pat) + " · margin " + g(M.patM, "pct"), false, "percent", rvDelta(M.patYoy[L], "y/y")));
  strip.appendChild(rdTile("Net worth", cr(M.nw), u(M.nw) + " · total equity", false, "balance", rvDelta(chg(M.nw), "y/y")));
  strip.appendChild(rdTile("Total debt", cr(M.debt), u(M.debt) + " · D/E " + (M.na.de ? "n.a." : RM.isN(M.de[L]) ? rdN(M.de[L], 2) + "x" : "n.m."), false, "debt", null));
  strip.appendChild(rdTile("ROCE", g(M.roce, "pct", M.na.roce), M.na.roce ? "Not applicable" : "on average capital employed", false, "target"));
  strip.appendChild(rdTile("ROE", g(M.roe, "pct"), "on average equity", false, "target"));
  strip.appendChild(rdTile("Operating cash flow", cr(M.cfo), u(M.cfo) + " · CFO/PAT " + g(M.cfoPat, "pct"), false, "cash", null));
  strip.appendChild(rdTile("Cash conversion cycle", M.na.ccc ? "n.a." : rdCell("d", M.ccc[L]), M.na.ccc ? "Needs receivables, inventory, payables" : "days", false, "clock"));
  return strip;
}

/* simple horizontal bars: one group per period, labelled directly, no axis to decode */
function rdBars(title, M, series) {
  const box = el("div", "rd-bars"); box.appendChild(el("h4", null, title));
  const all = series.flatMap(s => s.v).filter(RM.isN), max = Math.max(1e-9, ...all.map(Math.abs));
  for (const s of series) {
    const row = el("div", "rd-bar-row"); row.appendChild(el("span", "rd-bar-l", s.label));
    const set = el("div", "rd-bar-set");
    M.periods.forEach((p, i) => {
      const v = s.v[i], line = el("div", "rd-bar"); line.appendChild(el("span", "rd-bar-p", p));
      const tr = el("span", "rd-bar-t"), fill = el("i"); fill.style.width = RM.isN(v) ? Math.max(1.5, Math.abs(v) / max * 100).toFixed(1) + "%" : "0"; fill.className = "c" + (i % 4) + (RM.isN(v) && v < 0 ? " neg" : "");
      tr.appendChild(fill); line.appendChild(tr); line.appendChild(el("span", "rd-bar-v", s.na ? "n.a." : rdPcell(M, i, s.kind, v))); set.appendChild(line);
    });
    row.appendChild(set); box.appendChild(row);
  }
  return box;
}

function rdSummary(c, M, stats) {
  const out = el("div", "rd-sum"), P = M.periods;
  const med = (k) => (stats && stats[k] && stats[k].n ? stats[k].median : null);
  const lines = [
    ["Revenue from operations (₹ Cr)", M.rev, "cr", false, null], ["Revenue growth, year on year (a part-year against the same part of the year before)", M.revYoy, "pct", false, null],
    ["EBITDA (₹ Cr)", M.ebitda, "cr", M.na.ebitda, null], ["EBITDA margin", M.ebitdaM, "pct", M.na.ebitdaM, "ebitda_pct"],
    ["PAT (₹ Cr)", M.pat, "cr", false, null], ["PAT margin", M.patM, "pct", false, "pat_pct"],
    ["ROCE", M.roce, "pct", M.na.roce, "roce_pct"], ["ROE", M.roe, "pct", false, "roe_pct"],
    ["Net worth (₹ Cr)", M.nw, "cr", false, null], ["Total debt (₹ Cr)", M.debt, "cr", false, null],
    ["Debt to equity (x)", M.de, "r", M.na.de, "net_de"], ["Operating cash flow (₹ Cr)", M.cfo, "cr", false, null],
    ["CFO / PAT", M.cfoPat, "pct", false, null], ["CFO / EBITDA", M.cfoEbitda, "pct", M.na.cfoEbitda, null],
  ].filter(l => l[1].some(RM.isN) || l[3]);
  const rows = lines.map(([label, arr, kind, na, pk]) => {
    const m = pk ? med(pk) : null, pm = pk ? (m == null ? "–" : FMT[kind === "r" ? "r" : "pct"](m)) : "–";
    return { cells: [label].concat(arr.map((v, i) => rdTd(rdPcell(M, i, kind, v, na)))).concat([rdTd(pm, "rd-peer")]) };
  });
  out.appendChild(el("h3", "rd-sh", "Multi-year summary"));
  out.appendChild(rdTable(["₹ Cr unless stated"].concat(P, ["Listed peer median, latest"]), rows, { num: P.map((_, i) => i + 1).concat([P.length + 1]), cap: "Multi-year summary" }));
  { const pn = rdPartNote(M); if (pn) out.appendChild(pn); }
  out.appendChild(el("p", "rd-foot", "The peer median column is the median of the latest figure for each listed peer that has one" + (stats && stats.pat_pct && stats.pat_pct.n ? " (" + stats.pat_pct.n + " peers with PAT margin)" : "") + "; a dash means no peer figure is stored. The debt-to-equity peer median is gross borrowings to net worth for live peers."));
  const bars = el("div", "rd-bars-grid");
  bars.appendChild(rdBars("Margins", M, [{ label: "EBITDA margin", v: M.ebitdaM, kind: "pct", na: M.na.ebitdaM }, { label: "PAT margin", v: M.patM, kind: "pct" }]));
  bars.appendChild(rdBars("Returns", M, [{ label: "ROCE", v: M.roce, kind: "pct", na: M.na.roce }, { label: "ROE", v: M.roe, kind: "pct" }]));
  out.appendChild(bars);
  out.appendChild(el("h3", "rd-sh", "Working capital cycle"));
  if (M.na.ccc) out.appendChild(el("p", "rd-empty", "Working-capital days are not shown: " + (M.entity !== "corporate" ? "they do not apply to a bank or NBFC." : "this company's stored statements lack receivables, inventory or payables lines.")));
  else {
    out.appendChild(rdTable(["Days"].concat(P), [
      { cells: ["Debtor days (receivables / revenue × 365)"].concat(M.dso.map((v, i) => rdTd(rdPcell(M, i, "d", v)))) },
      { cells: ["Inventory days (inventory / cost of goods × 365)"].concat(M.dio.map((v, i) => rdTd(rdPcell(M, i, "d", v)))) },
      { cells: ["Payable days (trade payables / cost of goods × 365)"].concat(M.dpo.map((v, i) => rdTd(rdPcell(M, i, "d", v)))) },
      { cells: ["Cash conversion cycle (debtor + inventory − payable)"].concat(M.ccc.map((v, i) => rdTd(rdPcell(M, i, "d", v)))), cls: "rd-sumrow" },
    ], { num: P.map((_, i) => i + 1), cap: "Working capital cycle" }));
    out.appendChild(rdBars("Days outstanding", M, [{ label: "Debtor days", v: M.dso, kind: "d" }, { label: "Inventory days", v: M.dio, kind: "d" }, { label: "Payable days", v: M.dpo, kind: "d" }, { label: "Cash conversion cycle", v: M.ccc, kind: "d" }]));
  }
  out.appendChild(el("h3", "rd-sh", "DuPont analysis, three factors"));
  const gap = RM.dupontGap(M);
  out.appendChild(rdTable(["Component"].concat(P), [
    { cells: ["PAT margin (PAT / revenue)"].concat(M.patM.map((v, i) => rdTd(rdPcell(M, i, "pct", v)))) },
    { cells: ["× Asset turnover (revenue / average assets)"].concat(M.turn.map((v, i) => rdTd(v == null ? (M.part[i] ? "–" : "n.m.") : rdN(v, 2) + "x"))) },
    { cells: ["× Financial leverage (average assets / average equity)"].concat(M.lev.map((v, i) => rdTd(v == null ? (M.part[i] ? "–" : "n.m.") : rdN(v, 2) + "x"))) },
    { cells: ["= Return on equity"].concat(M.dupont.map((v, i) => rdTd(rdPcell(M, i, "pct", v)))), cls: "rd-sumrow" },
    { cells: ["ROE from the summary (check)"].concat(M.roe.map((v, i) => rdTd(rdPcell(M, i, "pct", v)))), cls: "rd-calc" },
  ], { num: P.map((_, i) => i + 1), cap: "DuPont analysis" }));
  out.appendChild(el("p", "rd-foot", gap < 1e-6 ? "The three factors multiply to the ROE shown in the summary in every period." : "The three factors differ from the summary ROE by up to " + rdN(gap, 3) + " points."));
  out.appendChild(fine("How these are calculated", "EBITDA is profit before tax plus finance costs plus depreciation (it includes other income), the house workbook's convention; where a statement carries its own EBITDA line, that line is used. Margins are on revenue from operations. Averages use the opening and closing balance where a prior period exists, otherwise the closing balance. ROCE is EBIT over capital employed (total assets less current liabilities, or equity plus borrowings where current liabilities are not stored). A ratio with a zero, negative or missing base shows n.m.; a line that does not apply to the company type shows n.a."));
  return out;
}

/* ---- Peer Comps & Valuation Matrix ---- */
const PC_COLS = [["mcap", "Market cap (₹ Cr)", "cr"], ["ev", "Implied EV (₹ Cr)", "cr"], ["revenue", "Revenue (₹ Cr)", "cr"], ["ebitda_pct", "EBITDA %", "pct"], ["pat_pct", "PAT %", "pct"], ["roce_pct", "ROCE %", "pct"],
  ["roe_pct", "ROE %", "pct"], ["net_de", "Net D/E (x)", "r"], ["pe", "P/E (x)", "x"], ["ev_ebitda", "EV/EBITDA (x)", "x"], ["pb", "P/B (x)", "x"], ["ps", "P/S (x)", "x"], ["peg", "PEG (x)", "x"]];

function rdSubjectFigures(c, M) {
  const L = M.last, v = c.valuation || {}, base = { revenue: M.rev[L], ebitda_pct: M.ebitdaM[L], pat_pct: M.patM[L], roce_pct: M.roce[L], roe_pct: M.roe[L], net_de: M.de[L] };
  let basis = "No price yet: see Part B";
  let mcap = null;
  if (c.stage === "LISTED" && c.listed) { mcap = RM.isN(Number(c.listed.market_cap_cr)) && Number(c.listed.market_cap_cr) > 0 ? Number(c.listed.market_cap_cr) : null; basis = "At market capitalisation" + (c.listed.ltp ? " (price ₹ " + FMT.r(Number(c.listed.ltp)) + ")" : ""); }
  else if (v.price_band && RM.pos(v.shares_post_cr) && RM.pos(v.price_band.cap)) { mcap = v.price_band.cap * v.shares_post_cr; basis = "At the cap price of the band"; }
  const val = mcap == null ? null : RM.valuationAt(M, c.stage === "LISTED" ? { fresh_issue_cr: 0 } : v, mcap);
  return { fig: Object.assign(base, val ? { mcap: val.mcap, ev: val.ev, pe: val.pe, ev_ebitda: val.evEbitda, pb: val.pb, ps: val.ps, peg: val.peg } : {}), basis, priced: val != null, evBasis: val ? val.evBasis : "" };
}

function rdPeerTable(c, M, peers) {
  const out = el("div"), subj = rdSubjectFigures(c, M), stats = RM.peerStats(peers);
  out.appendChild(el("h3", "rd-sh", "Part A. Peer operating and valuation benchmarking"));
  const head = ["Company"].concat(PC_COLS.map(x => x[1]));
  const row = (name, sub, f, cls, src) => ({ cls, cells: [(() => { const th = el("th", "rd-rh"); th.scope = "row"; th.appendChild(el("span", "rd-pn", name)); if (sub) th.appendChild(el("span", "rd-ps", sub)); return th; })()].concat(PC_COLS.map(([k, , kind]) => {
    const live = src && src[k] === "live", td = rdTd(f[k] == null ? (cls === "rd-subject" && !subj.priced && ["mcap", "ev", "pe", "ev_ebitda", "pb", "ps", "peg"].includes(k) ? "see B" : "–") : (kind === "x" ? FMT.x(f[k]) : kind === "r" ? (rdN(f[k], 2) ?? "n.m.") : FMT[kind](f[k])), live ? "rd-live" : "");
    if (live) td.title = "Live listed data"; return td;
  })) });
  const rows = [row(c.name, subj.basis, subj.fig, "rd-subject")];
  for (const p of peers) rows.push(row(p.name, [p.ticker, p.asof ? "FY " + p.asof.replace("FY", "") : ""].filter(Boolean).join(" · "), p, "", p.src));
  const mm = (label, key) => ({ cls: "rd-statrow", cells: [(() => { const th = el("th", "rd-rh"); th.scope = "row"; th.appendChild(el("span", "rd-pn", label)); return th; })()].concat(PC_COLS.map(([k, , kind]) => {
    const s = stats[k], v = s[key]; const txt = v == null ? "–" : (kind === "x" ? FMT.x(v) : kind === "r" ? rdN(v, 2) : FMT[kind](v));
    const td = rdTd(txt); if (s.n) td.title = s.n + " of " + peers.length + " peers"; return td;
  })) });
  rows.push(mm("Peer median", "median"), mm("Peer mean", "mean"));
  out.appendChild(rdTable(head, rows, { num: PC_COLS.map((_, i) => i + 1), cap: "Peer operating and valuation benchmarking", cls: "rd-peers" }));
  const have = peers.filter(p => PEER_HAS(p)).length;
  out.appendChild(el("p", "rd-foot", peers.length ? have + " of " + peers.length + " peers have figures stored or live; a dash means none is available (figures from an offer document appear once stored; listed peers fill from the live tables, shaded). Implied EV is market capitalisation plus borrowings" + (subj.evBasis ? "; the subject's EV is " + subj.evBasis : "") + " and, for peers, does not deduct cash because cash is not stored. The median and mean skip blanks." : "No peers are stored for this company."));
  return { node: out, stats };
}
const PEER_HAS = p => RM.PEER_KEYS.some(k => RM.isN(p[k]));

function rdValRows(titleText, rows, med, withPrice) {
  const head = [withPrice ? "Price (₹)" : "Hypothetical market cap (₹ Cr)"].concat(withPrice ? ["Market cap (₹ Cr)"] : [], ["Implied EV (₹ Cr)", "P/E (x)", "EV/EBITDA (x)", "P/B (x)", "P/S (x)", "PEG (x)"]);
  const mk = r => [withPrice ? rdN(r.price, 2) : rdN(r.label, 0)].concat(withPrice ? [rdN(r.mcap, 1) ?? "n.m."] : [], [rdN(r.ev, 1) ?? "n.m.", rdCell("x", r.pe), rdCell("x", r.evEbitda), rdCell("x", r.pb), rdCell("x", r.ps), rdCell("x", r.peg)]).map(x => x == null ? "n.m." : x);
  const body = rows.map(r => { const cs = mk(r); cs[0] = (withPrice ? r.label + " · " : "") + cs[0]; return { cells: cs.map((t, i) => (i === 0 ? t : rdTd(String(t)))) }; });
  const m = { cls: "rd-statrow", cells: ["Peer median"].concat(withPrice ? ["–"] : [], [med.ev.median, med.pe.median, med.ev_ebitda.median, med.pb.median, med.ps.median, med.peg.median].map((v, i) => rdTd(v == null ? "–" : i === 0 ? rdN(v, 1) : FMT.x(v)))) };
  const t = rdTable(head, body.concat([m]), { num: head.map((_, i) => i).slice(1), cap: titleText });
  return t;
}

function rdValuation(c, M, stats, peers) {
  const out = el("div"), v = c.valuation || {}, L = M.last;
  out.appendChild(el("h3", "rd-sh", "Part B. Subject valuation sensitivity"));
  out.appendChild(el("p", "rd-intro", "Arithmetic on stated inputs only. These grids show what multiples a given market capitalisation implies on the latest financials, next to the peer median. They are not forecasts, price targets or views on value."));
  const med = { ev: stats.ev, pe: stats.pe, ev_ebitda: stats.ev_ebitda, pb: stats.pb, ps: stats.ps, peg: stats.peg };
  const vr = rvValRange(c, rdSubjectFigures(c, M), peers || []); if (vr) out.appendChild(vr);
  const priceRows = c.stage === "LISTED" ? [] : RM.priceRows(M, v);
  if (c.stage === "LISTED" && c.listed && RM.pos(Number(c.listed.market_cap_cr))) {
    const r = Object.assign({ label: "Current price", price: Number(c.listed.ltp) || null }, RM.valuationAt(M, { fresh_issue_cr: 0 }, Number(c.listed.market_cap_cr)));
    out.appendChild(el("h4", "rd-sh2", "At the current market price"));
    out.appendChild(rdValRows("Multiples at the current market price", [r], med, true));
  }
  if (priceRows.length) { out.appendChild(el("h4", "rd-sh2", "At the price band")); out.appendChild(rdValRows("Multiples at the price band", priceRows, med, true)); }
  let bands = c.stage === "LISTED" ? [] : RM.bandRows(M, v);
  if (c.stage === "LISTED" && c.listed && RM.pos(Number(c.listed.market_cap_cr))) { const mc = Number(c.listed.market_cap_cr); bands = [0.8, 0.9, 1, 1.1, 1.2].map(f => Object.assign({ label: Math.round(mc * f) }, RM.valuationAt(M, { fresh_issue_cr: 0 }, mc * f))); }
  if (bands.length) {
    out.appendChild(el("h4", "rd-sh2", c.stage === "DRHP" ? "Before a price band: hypothetical valuation bands" : "Hypothetical valuation bands"));
    out.appendChild(rdValRows("Multiples at hypothetical market capitalisations", bands, med, false));
  }
  if (!priceRows.length && !bands.length && !(c.stage === "LISTED" && c.listed)) out.appendChild(el("p", "rd-empty", "No price band, market price or valuation bands are stored for this company, so there is nothing to compute here."));
  const g = RM.patCagr(M), basis = M.periods[L];
  out.appendChild(el("p", "rd-foot", "Basis: " + basis + " PAT, EBITDA, revenue and net worth; P/B uses net worth" + (RM.isN(v.fresh_issue_cr) && v.fresh_issue_cr ? " plus the ₹ " + FMT.cr(v.fresh_issue_cr) + " Cr fresh issue" : "") + ". EV deducts the fresh-issue proceeds so the cash they bring is not counted twice, adds borrowings and subtracts cash and bank balances where stored. PEG divides P/E by the " + (RM.patSpan(M) ? RM.patSpan(M).years : 0) + "-year PAT CAGR (" + (g == null ? "n.m., so PEG is n.m." : rdN(g, 1) + "%") + "). " + (v.note || "")));
  return out;
}

async function rdPeers(c) {
  const key = c.slug || ("t-" + c.ticker); if (RS.live[key]) return RS.live[key];
  const stored = Array.isArray(c.peers) ? c.peers : [];
  let peers = [];
  const tickers = stored.map(p => p.ticker).filter(rdTick);
  let stocks = [], fins = [];
  if (tickers.length) {
    const list = "(" + tickers.map(encodeURIComponent).join(",") + ")";
    try { [stocks, fins] = await Promise.all([api("GET", "/rest/v1/stocks?select=ticker,name,market_cap_cr,pe,ltp&ticker=in." + list), api("GET", "/rest/v1/stock_financials?select=ticker,annual,balance,cashflow&ticker=in." + list)]); } catch (e) { stocks = []; fins = []; }
  }
  const sm = new Map((stocks || []).map(s => [s.ticker, s])), fm = new Map((fins || []).map(f => [f.ticker, f]));
  peers = stored.map(p => RM.mergePeer(p, p.ticker && fm.has(p.ticker) ? RM.livePeer(sm.get(p.ticker), fm.get(p.ticker)) : null));
  if (c.same_sector) peers = c.same_sector;
  return (RS.live[key] = peers);
}

function rdFinancials(c, host) {
  const fin = c.financials || {}, M = RM.metrics(fin, rdAsOf(c));
  if (!M.n || !(fin.pl || []).length) { host.appendChild(el("p", "rd-empty", "No financial statements are stored for this company yet.")); return; }
  host.appendChild(el("p", "rd-unit", "Amounts in ₹ Cr unless stated. " + (fin.entity && fin.entity !== "corporate" ? "Bank or NBFC: EBITDA, ROCE and working-capital days do not apply and show n.a." : "")));
  const gone = [["bs", "balance sheet", "net worth, debt, ROE, ROCE and working-capital days"], ["cf", "cash flow statement", "operating cash flow and cash conversion"]].filter(x => !(fin[x[0]] || []).length);
  if (gone.length) host.appendChild(el("p", "rd-gap", "Not read from the offer document: " + gone.map(x => "the " + x[1] + " (so " + x[2] + " show n.m.)").join("; ") + ". The scanner tries the document again; nothing here is estimated."));
  host.appendChild(rdKpis(M));
  { const pn = rdPartNote(M); if (pn) host.appendChild(pn); }
  const chart = rvFinChart(M, c); if (chart) host.appendChild(chart);
  const st = rvStatementCharts(M, fin, c); if (st) host.appendChild(st);
  const tabs = el("div", "rd-subtabs"); tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", "Financial statements");
  const panel = el("div", "rd-panel"); panel.setAttribute("role", "tabpanel");
  let seq = 0;
  const draw = async () => {
    const my = ++seq; panel.textContent = "";
    for (const b of tabs.children) { const on = b.dataset.k === RS.sub; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; }
    const stmt = { pl: "pl", bs: "bs", cf: "cf" };
    if (stmt[RS.sub]) { panel.appendChild(rdStatement(fin, stmt[RS.sub], M)); return; }
    panel.appendChild(el("p", "rd-wait", "Loading listed peers…"));
    const peers = await rdPeers(c); if (my !== seq) return;
    panel.textContent = "";
    const stats = RM.peerStats(peers);
    if (RS.sub === "s") panel.appendChild(rdSummary(c, M, stats));
    else { const pt = rdPeerTable(c, M, peers), bars = rvPeerBars(c, rdSubjectFigures(c, M), peers); if (bars) panel.appendChild(bars); panel.appendChild(pt.node); panel.appendChild(rdValuation(c, M, pt.stats, peers)); }
  };
  for (const [k, label] of RSUBS) {
    const b = el("button", null, label); b.type = "button"; b.setAttribute("role", "tab"); b.dataset.k = k;
    b.addEventListener("click", () => { RS.sub = k; writeHash(); draw(); });
    b.addEventListener("keydown", e => { if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return; const ks = RSUBS.map(s => s[0]), n = ks.indexOf(RS.sub) + (e.key === "ArrowRight" ? 1 : -1); RS.sub = ks[(n + ks.length) % ks.length]; writeHash(); draw(); const nb = tabs.querySelector('[data-k="' + RS.sub + '"]'); if (nb) nb.focus(); });
    tabs.appendChild(b);
  }
  host.appendChild(tabs); host.appendChild(panel); draw();
}

/* ---- the company page ---- */
function rdActions(c) {
  const r = el("div", "rh-actions");
  const back = el("a", "btn", "All dossiers"); back.href = "#v=research"; back.addEventListener("click", e => { e.preventDefault(); RS.c = RS.t = ""; RS.cur = null; rdPush(); renderResearch(); }); r.appendChild(back);
  if (c.model_path) { const d = el("button", "btn", "Download model (.xlsx)"); d.type = "button"; d.addEventListener("click", () => rdDownload(c)); r.appendChild(d); }
  if (RS.admin && c.dossier_tier !== "LISTED_COVERAGE" && !c.preview) { const e2 = el("button", "btn", "Edit dossier"); e2.type = "button"; e2.addEventListener("click", () => rdOpenDrawer(c)); r.appendChild(e2); }
  return r;
}
function rdHeader(c, fil) {
  const fin = c.financials || {}, M = (fin.periods || []).length && (fin.pl || []).length ? RM.metrics(fin, rdAsOf(c)) : null;
  return rvHero(c, fil, M && M.n ? M : null, rdActions(c));
}

/* the offer documents the desk has read for this company, newest last, and what moved between the last two reads */
function rdHistory(c) {
  const s = c.source || {}, vs = rdVersOf(c), ch = s.changes && typeof s.changes === "object" ? s.changes : null;
  const items = ch && Array.isArray(ch.items) ? ch.items.slice(0, 10) : [], added = ch && Array.isArray(ch.added_periods) ? ch.added_periods : [], dropped = ch && Array.isArray(ch.dropped_periods) ? ch.dropped_periods : [];
  if (vs.length < 2 && !items.length && !added.length && !dropped.length) return null;
  const box = el("section", "rd-hist"); box.setAttribute("aria-label", "Offer document history");
  box.appendChild(el("h3", "rd-sh", "Offer document history"));
  const ol = el("ol", "rd-hist-line");
  vs.forEach((v, i) => {
    const li = el("li", i === vs.length - 1 ? "is-now" : "");
    li.appendChild(el("b", null, String(v.stage || "Offer document")));
    li.appendChild(el("span", null, (v.date ? "Filed " + fmt(String(v.date).slice(0, 10)) : "Filing date not stated") + (v.scanned ? " · read " + fmt(String(v.scanned).slice(0, 10)) : "")));
    const ps = Array.isArray(v.periods) ? v.periods.slice(-3).join(", ") : "";
    if (ps) li.appendChild(el("span", "rd-hist-p", "Figures to " + ps.split(", ").pop()));
    ol.appendChild(li);
  });
  if (vs.length) box.appendChild(ol);
  if (items.length || added.length || dropped.length) {
    box.appendChild(el("h4", "rd-theme", "What moved since the earlier version" + (ch.since ? " (" + fmt(String(ch.since).slice(0, 10)) + ")" : "")));
    const ul = el("ul", "rd-hist-moves");
    items.forEach(x => { if (!RM.isN(x.old) || !RM.isN(x.new)) return; ul.appendChild(el("li", null, String(x.line) + " " + String(x.period) + ": " + rdMoney(x.old) + " earlier, " + rdMoney(x.new) + " now")); });
    if (added.length) ul.appendChild(el("li", null, "Periods added: " + added.join(", ")));
    if (dropped.length) ul.appendChild(el("li", null, "Periods no longer shown: " + dropped.join(", ")));
    box.appendChild(ul);
  }
  return box;
}

function rdCompany(c) {
  RS.asOf = rdAsOf(c);
  const host = $("#rd-co"); host.textContent = ""; host.hidden = false; $("#rd-home").hidden = true;
  $("#v-research").classList.add("is-co");
  const fil = c.stage === "LISTED" ? null : rvFiling(c);
  host.appendChild(rdHeader(c, fil));
  const body = el("div", "rd-body");
  if (c.preview) {
    if (fil) body.appendChild(rvPreview(fil, c.attempts));
    else body.appendChild(rvAttemptNote(c.attempts) || el("p", "rd-empty", "This filing is waiting to be read."));
    host.appendChild(body);
  }
  else {
    const tabs = el("div", "rd-tabs"); tabs.setAttribute("role", "tablist"); tabs.setAttribute("aria-label", "Dossier sections");
    body.setAttribute("role", "tabpanel");
    const paint = () => {
      for (const b of tabs.children) { const on = b.dataset.k === RS.tab; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; }
      body.textContent = "";
      if (RS.tab === "r") body.appendChild(rdResearch(c)); else rdFinancials(c, body);
    };
    for (const [k, label] of [["r", "Research"], ["f", "Financials"]]) {
      const b = el("button", null, label); b.type = "button"; b.setAttribute("role", "tab"); b.dataset.k = k;
      b.addEventListener("click", () => { RS.tab = k; writeHash(); paint(); });
      tabs.appendChild(b);
    }
    const hist = rdHistory(c); if (hist) host.appendChild(hist);
    host.appendChild(tabs); host.appendChild(body); paint();
    rdPics(c, () => { if (RS.cur === c && RS.tab === "r") paint(); });
  }
  document.title = c.name + " | Research Desk | Nuvont Capital";
  const t = $("#rd-title"); if (t) t.focus({ preventScroll: true });
}

/* the pictures copied from the offer document are read once per company, after the dossier is on screen; a failed read simply leaves them out */
const rdPicOk = p => p && Number.isInteger(p.page) && Number.isInteger(p.width) && Number.isInteger(p.height) && p.width > 0 && p.height > 0 && typeof p.b64 === "string" && p.b64.length >= 100 && p.b64.length <= 340000 && /^[A-Za-z0-9+/]+={0,2}$/.test(p.b64);
async function rdPics(c, again) {
  if (c.pics !== undefined || c.stage === "LISTED" || !rdSlug(c.slug) || (c.source || {}).auto !== true) return;
  c.pics = [];
  try {
    const rows = await api("GET", "/rest/v1/research_images?select=idx,page,width,height,caption,b64&slug=eq." + encodeURIComponent(c.slug) + "&order=idx.asc&limit=12");
    c.pics = (Array.isArray(rows) ? rows : []).filter(rdPicOk).map(p => ({ page: p.page, width: Math.min(p.width, 4000), height: Math.min(p.height, 4000), b64: p.b64, caption: typeof p.caption === "string" ? p.caption.slice(0, 200) : "" }));
  } catch (e) { c.pics = []; }
  if (c.pics.length) again();
}

/* ---- Listed Coverage: synthesised in the browser, stored nowhere ---- */
async function rdListed(ticker, token) {
  const q = "/rest/v1/", T = encodeURIComponent(ticker);
  const [srows, frows, brows, arows, dbulk, dblock, anrows] = await Promise.all([api("GET", q + "stocks?select=*&ticker=eq." + T + "&limit=1"), api("GET", q + "stock_financials?select=*&ticker=eq." + T + "&limit=1"), api("GET", q + "stock_briefs?select=*&ticker=eq." + T + "&limit=1").catch(() => []),
    api("GET", q + "announcements?select=title,category,published_at&ticker=eq." + T + "&order=published_at.desc&limit=120").catch(() => []),
    api("GET", q + "bulk_deals?select=deal_on,client,side,quantity,price,value_cr&ticker=eq." + T + "&order=deal_on.desc&limit=15").catch(() => []),
    api("GET", q + "block_deals?select=deal_on,client,side,quantity,price,value_cr&ticker=eq." + T + "&order=deal_on.desc&limit=15").catch(() => []),
    api("GET", q + "listed_annual?select=state,fy,blocks,source,read_on&ticker=eq." + T + "&limit=1").catch(() => [])]);              // the annual-report row: a read report, or why there is none yet
  if (token !== RS.token) return null;
  const s = (srows || [])[0]; if (!s) return undefined;
  const f = (frows || [])[0] || null, brief = (brows || [])[0] || null, fin = f ? RM.fromScreener(f) : { entity: "corporate", periods: [], pl: [], bs: [], cf: [] };
  let same = [];
  const col = s.industry ? "industry" : s.sector ? "sector" : null;
  if (col) {
    try {
      let cands = await api("GET", q + "stocks?select=ticker,name,market_cap_cr,pe,ltp,sector,industry&" + col + "=eq." + encodeURIComponent(s[col]) + "&ticker=neq." + T + "&market_cap_cr=not.is.null&order=market_cap_cr.desc&limit=8");
      if (col === "industry" && (cands || []).length < 3 && s.sector) cands = await api("GET", q + "stocks?select=ticker,name,market_cap_cr,pe,ltp,sector,industry&sector=eq." + encodeURIComponent(s.sector) + "&ticker=neq." + T + "&market_cap_cr=not.is.null&order=market_cap_cr.desc&limit=8");
      const list = "(" + (cands || []).map(x => encodeURIComponent(x.ticker)).join(",") + ")";
      const pf = (cands || []).length ? await api("GET", q + "stock_financials?select=ticker,annual,balance,cashflow&ticker=in." + list) : [];
      const fm = new Map((pf || []).map(x => [x.ticker, x]));
      same = (cands || []).map(x => { const lp = fm.has(x.ticker) ? RM.livePeer(x, fm.get(x.ticker)) : null; return RM.mergePeer({ name: x.name, ticker: x.ticker }, lp); });
    } catch (e) { same = []; }
  }
  if (token !== RS.token) return null;
  const deals = (dbulk || []).map(d => Object.assign({ kind: "bulk" }, d)).concat((dblock || []).map(d => Object.assign({ kind: "block" }, d)));
  const an = (anrows || [])[0] || null, got = an && an.state === "READ" ? an : null;
  const rep = RL.build({ s, f, brief, peers: same, anns: arows || [], deals, now: Date.now(), annual: got });
  if (RM.isN(rep.mcap.v) && !(Number(s.market_cap_cr) > 0)) s.market_cap_cr = rep.mcap.v;     // a market capitalisation worked out from price and shares feeds the Financials tab as well
  return { slug: null, name: s.name, stage: "LISTED", dossier_tier: "LISTED_COVERAGE", sector: s.sector, industry: s.industry, ticker: s.ticker, listed: s, financials: fin, peers: same, same_sector: same, valuation: {}, research: { blocks: rep.blocks }, bg: rep.bg, source: {},
    annual: { state: an && ["READ", "NO_REPORT", "FAILED"].includes(an.state) ? an.state : null, merged: rep.annual, read_on: an && an.read_on || null, url: got && got.source ? rdNseLink(got.source.url) : null } };
}

/* a link to the annual report is shown only when it points at a PDF or ZIP held on the exchange's own archive */
function rdNseLink(u) {
  try {
    const x = new URL(String(u)), h = x.hostname.toLowerCase();
    if (x.protocol !== "https:" || x.username || x.password || x.port) return null;
    if (!/(^|\.)nseindia\.(com|in)$/.test(h) || !/\.(pdf|zip)$/i.test(x.pathname)) return null;
    return x.href;
  } catch (e) { return null; }
}

/* the note above a listed report: what came from the annual report, or why the business sections are not there yet */
function rdListedNote(c) {
  const a = c.annual || {}, ex = String((c.listed || {}).exchange || "").toUpperCase();
  const base = "This report is built from the exchange results, balance sheet, cash flow, shareholding, announcements and deals stored for the company, and refreshes as they do. ";
  const p = el("p", "rd-deepnote");
  if (a.merged) {
    p.appendChild(document.createTextNode(base + "The business, products, people, industry and outlook sections, the working-capital days and the auditor's report come from the " + a.merged.fy + " annual report" + (a.read_on ? ", read on " + RL.dmy(a.read_on) : "") + ". "));
    if (a.url) { const l = el("a", null, "Open the report on NSE"); l.href = a.url; l.target = "_blank"; l.rel = "noopener noreferrer"; p.appendChild(l); p.appendChild(document.createTextNode(".")); }
    return p;
  }
  let why;
  if (a.state === "NO_REPORT") why = "No annual report is listed for this company on the exchange's annual-report page, so those sections are not available. The page is checked again every month.";
  else if (a.state === "FAILED") why = "The latest attempt to read this company's annual report did not finish, so those sections are not available yet. It is tried again automatically.";
  else if (a.state === "READ") why = "The annual report was read, but none of its sections could be placed in this report.";
  else if (ex && ex !== "NSE") why = "Annual reports are read for NSE-listed companies only so far, so those sections are not available for this company.";
  else why = "Annual reports are read in a queue, watchlist companies first, so this company's has not been read yet.";
  p.appendChild(document.createTextNode(base + "The business, products, people, industry and outlook sections, the working-capital days and the auditor's report come from the latest annual report. " + why));
  return p;
}

/* ---- search: every DRHP and RHP on the Filings record and the IPO Desk, matched to its stored dossier ---- */
const rdClean = s => String(s || "").replace(/[*,()%\\"]/g, " ").replace(/\s+/g, " ").trim().slice(0, 40);
let rdTimer = 0;
const rdIndex = () => (RS.fil || (RS.fil = RV.build(C, IPOS, RS.idx || [])));
/* ---- the list: one small card per company, built from what the scanner stored beside each dossier (source.card), so no whole dossier is loaded ---- */
const rdCardOf = d => d.card || (d.source && d.source.card) || null;
const rdVersOf = d => (Array.isArray(d.vers) ? d.vers : (d.source && Array.isArray(d.source.versions) ? d.source.versions : []));
const rdLastNum = (arr, upto) => { if (!Array.isArray(arr)) return null; for (let i = Math.min(arr.length, upto) - 1; i >= 0; i--) if (RM.isN(arr[i])) return [i, arr[i]]; return null; };
function rdFigures(d) {
  const k = rdCardOf(d); if (!k) return null;
  const n = Array.isArray(k.p) ? k.p.length : 0, at = rdAsOf(d);
  const full = (k.p || []).map((p, i) => (RM.periodInfo(p, at).kind === "fy" ? i : -1)).filter(i => i >= 0), upto = full.length ? full[full.length - 1] + 1 : n;   // the list shows the latest full year, never a part-year beside it
  const rev = rdLastNum(k.rev, upto), pat = rdLastNum(k.pat, upto), ebd = rdLastNum(k.ebitda, upto);
  const out = [];
  if (RM.isN(k.issue)) out.push(["Fresh issue", rdMoney(k.issue)]);
  if (rev) out.push(["Revenue " + k.p[rev[0]], rdMoney(rev[1])]);
  if (ebd && rev && RM.isN(rev[1]) && rev[1] > 0 && ebd[0] === rev[0]) out.push(["EBITDA margin", rdN(100 * ebd[1] / rev[1], 1) + "%"]);
  if (pat && rev && rev[1] > 0 && pat[0] === rev[0]) out.push(["PAT margin", rdN(100 * pat[1] / rev[1], 1) + "%"]);
  const trend = Array.isArray(k.rev) ? k.rev.filter((_, i) => i < upto && (full.length ? full.includes(i) : true)) : [];
  return { items: out.slice(0, 4), spark: trend.filter(RM.isN).length > 1 ? rvSpark(trend, "Revenue trend") : null, blocks: k.blocks || 0, stmts: k.stmts || 0, peers: k.peers || 0 };
}
const rdAgo = iso => { const t = Date.parse(iso || ""); if (!t) return ""; const d = Math.floor((Date.now() - t) / 864e5); return d < 1 ? "today" : d === 1 ? "yesterday" : d < 30 ? d + " days ago" : fmt(String(iso).slice(0, 10)); };
const rdIsStub = r => Boolean(r) && (r.pl === 0 || (r.source && r.source.pipeline === 0 && !(r.source.card && r.source.card.blocks)));
function rdResult(c, listed, fil) {
  const a = el("a", "rd-row"); a.href = listed ? "#v=research&t=" + encodeURIComponent(c.ticker) : rdLink(c.slug);
  a.addEventListener("click", e => { e.preventDefault(); if (listed) { RS.t = c.ticker; RS.c = ""; } else { RS.c = c.slug; RS.t = ""; } RS.tab = "r"; RS.sub = "s"; RS.q = ""; rdPush(); renderResearch(); window.scrollTo(0, 0); });
  const top = el("div", "rd-row-top"), nb = el("b"); if (!listed) { const ic = el("span", "rd-row-ic"); ic.appendChild(rvIc(rvSectorName([c.sector, c.industry, c.name].filter(Boolean).join(" ")))); nb.appendChild(ic); } nb.appendChild(document.createTextNode(c.name)); top.appendChild(nb);
  if (c.preview) top.appendChild(el("span", "rd-tier t-preview", "Filing-linked preview"));
  else { const [tl, tc] = listed ? TIER.LISTED_COVERAGE : (TIER[c.dossier_tier] || TIER.DRHP_DISSECTION); top.appendChild(el("span", "rd-tier " + tc, tl)); }
  a.appendChild(top);
  if (listed) a.appendChild(el("span", "rd-row-s", [c.ticker, c.sector || c.industry].filter(Boolean).join(" · ")));
  else if (fil) {
    a.appendChild(el("span", "rd-row-s", [fil.stage, [fil.seg, fil.exchange].filter(Boolean).join(" "), fil.primary, fil.date ? fmt(fil.date) : ""].filter(Boolean).join(" · ")));
    if (fil.dossier == null && c.preview) a.appendChild(el("span", "rd-row-q", fil.queued ? "Queued for automated dissection" : "Awaiting a direct PDF"));
    else a.appendChild(el("span", "rd-row-v", fil.stage + " filing verified"));
  } else a.appendChild(el("span", "rd-row-s", [c.stage, c.sector || c.industry].filter(Boolean).join(" · ") + " · filing record not matched"));
  if (!listed && !c.preview) {
    const f = rdFigures(c);
    if (f && f.items.length) {
      const row = el("div", "rd-figrow"), figs = el("div", "rd-figs");
      for (const [l, v] of f.items) { const x = el("div", "rd-fig"); x.appendChild(el("span", null, l)); x.appendChild(el("b", null, v)); figs.appendChild(x); }
      row.appendChild(figs); if (f.spark) row.appendChild(f.spark); a.appendChild(row);
    }
    const bits = [f && f.blocks ? f.blocks + " sections" : "", f && f.stmts ? f.stmts + " statements" : "", f && f.peers ? f.peers + " peers" : ""].filter(Boolean);
    const vs = rdVersOf(c), foot = el("div", "rd-foot-row");
    if (bits.length) foot.appendChild(el("span", null, bits.join(" · ")));
    if (vs.length > 1) { const chip = el("span", "rd-chip-rev", "Revised · " + vs.length + " versions"); chip.title = "This company's offer document was refiled or updated; the dossier was refreshed from the newest one."; foot.appendChild(chip); }
    if (c.updated_at) foot.appendChild(el("span", "rd-upd", "Updated " + rdAgo(c.updated_at)));
    if (foot.childNodes.length) a.appendChild(foot);
  }
  return a;
}
/* ---- the home: a search bar, the latest filings that have a prepared dossier, and one small desk panel (what is being read, what is in line) ----
   A dossier is prepared when every section is read. A half-read one stays out of the list and shows in the panel as being worked on.
   The reader takes the newest filings first, so the panel's queue and the list below both run newest first. */
const RD_SECTIONS = 39;   /* the full analyst skeleton: radar/research_scan.py BLOCKS */
const RD_LATE = ["glossary", "deep_a", "deep_b", "deep_c", "catalysts"];   /* the deeper passes the reader runs after the first scan: radar/research_scan.py LATE */
const RD_PAGE = 12, RD_QUEUE = 6, RD_LIVE = 6;
function rdLane(d) {
  const k = rdCardOf(d), n = k && k.blocks ? k.blocks : 0, part = d.part && typeof d.part === "object" ? d.part : null;
  if (!part && (d.dossier_tier === "COMPLETE_DOSSIER" || n >= 20)) return "done";
  return "reading";
}
const rdFiled = x => (x.f && x.f.date) || String(x.d.updated_at || "").slice(0, 10);
const rdNewest = (a, b) => { const x = rdFiled(a), y = rdFiled(b); return x < y ? 1 : x > y ? -1 : 0; };
const rdOpen = (a, slug) => a.addEventListener("click", e => { e.preventDefault(); RS.c = slug; RS.t = ""; RS.tab = "r"; RS.sub = "s"; RS.q = ""; rdPush(); renderResearch(); window.scrollTo(0, 0); });
/* one prepared dossier: name, what it is, when it was filed, and the Research link (the whole row opens it) */
function rdFeedRow(x) {
  const d = x.d, li = el("li", "rd-fr"), main = el("div", "rd-fr-main");
  main.appendChild(el("b", null, d.name));
  main.appendChild(el("span", null, [d.ticker, d.sector].filter(Boolean).join(" · ") || "Offer document dossier"));
  li.appendChild(main);
  li.appendChild(el("span", "rd-fr-st", d.stage || ""));
  li.appendChild(el("span", "rd-fr-d", rdFiled(x) ? fmt(rdFiled(x)) : ""));
  const a = el("a", "rd-go", "Research ↗"); a.href = rdLink(d.slug); a.setAttribute("aria-label", "Open the research on " + d.name); rdOpen(a, d.slug);
  li.appendChild(a); return li;
}
/* the small desk panel */
function rdDeskPanel(reading, line, pos, filtered) {
  const box = el("aside", "rd-desk"); box.setAttribute("aria-labelledby", "rd-desk-h");
  const h = el("h3", null, "Desk status"); h.id = "rd-desk-h"; box.appendChild(h);
  const sec = (title, icon) => { const s = el("section", "rd-ds"), t = el("h4"); t.appendChild(rvIc(icon)); t.appendChild(document.createTextNode(title)); s.appendChild(t); box.appendChild(s); return s; };
  const w = sec("Working on", "dissect");
  if (reading.length) {
    for (const x of reading.slice(0, 3)) {
      const k = rdCardOf(x.d), n = Math.min(RD_SECTIONS, k && k.blocks ? k.blocks : 0), r = el("div", "rd-w");
      const top = el("div", "rd-w-t"); top.appendChild(el("b", null, x.d.name)); top.appendChild(el("span", null, n + " of " + RD_SECTIONS)); r.appendChild(top);
      const tr = rvTrack(n / RD_SECTIONS * 100, "rv-f"); tr.setAttribute("role", "img"); tr.setAttribute("aria-label", x.d.name + ": " + n + " of " + RD_SECTIONS + " sections read"); r.appendChild(tr); w.appendChild(r);
    }
    if (reading.length > 3) w.appendChild(el("p", "rd-ds-n", "+ " + rdN(reading.length - 3, 0) + " more being read"));
  } else if (line.length) {
    const r = el("div", "rd-w"), top = el("div", "rd-w-t"); top.appendChild(el("b", null, line[0].name)); top.appendChild(el("span", null, "starts next")); r.appendChild(top); w.appendChild(r);
  } else w.appendChild(el("p", "rd-ds-n", filtered ? "Nothing matches the search." : "Nothing is being read right now."));
  const q = sec("In line", "clock");
  if (line.length) {
    const ol = el("ol", "rd-q");
    for (const e of line.slice(0, RD_QUEUE)) { const li = el("li"); li.appendChild(el("span", "rd-q-n", String(pos.get(e)))); const m = el("span", "rd-q-m"); m.appendChild(el("b", null, e.name)); m.appendChild(el("small", null, [e.stage, e.date ? fmt(e.date) : ""].filter(Boolean).join(" · "))); li.appendChild(m); ol.appendChild(li); }
    q.appendChild(ol);
    if (line.length > RD_QUEUE) q.appendChild(el("p", "rd-ds-n", "+ " + rdN(line.length - RD_QUEUE, 0) + " more in line"));
  } else q.appendChild(el("p", "rd-ds-n", filtered ? "Nothing in line matches." : "No filing is waiting."));
  box.appendChild(el("p", "rd-ds-f", "New filings are read first. The older queue carries on after them."));
  return box;
}
/* ---- live IPOs (open and upcoming, from the IPO Desk) with the state of their research: prepared (link), being read, in line, or none ---- */
function rdLiveCard(i, idx, pos) {
  const c = el("article", "rd-ip"), top = el("div", "rd-ip-top"), st = el("span", "stt " + i.st); st.appendChild(el("i"));
  st.appendChild(document.createTextNode(STATE_WORD[i.st] + (i.st === "open" && i.c ? ", closes " + shortDate(i.c) : i.st === "upcoming" && i.o ? ", opens " + shortDate(i.o) : "")));
  top.appendChild(st); top.appendChild(el("span", "tag", i.sg === "S" ? "SME" : "Mainboard")); c.appendChild(top);
  c.appendChild(el("h4", null, i.n));
  c.appendChild(el("p", "rd-ip-m", [sectorOf(i), venueOf(i)].join(" · ")));
  const f = [i.lo && i.hi ? "Band " + (i.lo === i.hi ? inr(i.hi) : inr(i.lo) + " to " + inr(i.hi)) : "", i.sz != null ? "Issue ₹" + rdN(i.sz, 0) + " Cr" : "", i.st === "open" && i.sub && RM.isN(i.sub.t) ? "Subscribed " + rdN(i.sub.t, 2) + "x" : ""].filter(Boolean);
  if (f.length) c.appendChild(el("p", "rd-ip-f", f.join(" · ")));
  const r = el("div", "rd-ip-r"), d = rdFor(i.n), k = rdKey(i.n);
  if (d && rdLane(d) === "done") { const a = rdRowLink(i.n); if (a) { a.classList.add("rd-ip-go"); a.setAttribute("aria-label", "Open the research on " + i.n); r.appendChild(a); c.classList.add("is-ready"); } }
  else if (d) { const kc = rdCardOf(d), n = Math.min(RD_SECTIONS, kc && kc.blocks ? kc.blocks : 0), t = el("div", "rd-w-t"); t.appendChild(el("span", null, "Research being read")); t.appendChild(el("span", null, n + " of " + RD_SECTIONS)); r.appendChild(t); const tr = rvTrack(n / RD_SECTIONS * 100, "rv-f"); tr.setAttribute("role", "img"); tr.setAttribute("aria-label", i.n + ": " + n + " of " + RD_SECTIONS + " sections read"); r.appendChild(tr); }
  else { const e = idx.list.find(x => !x.dossier && x.queued && rdKey(x.name) === k); r.appendChild(el("span", "rd-ip-none", e ? "Research in line, No. " + pos.get(e) : "No research yet")); }
  c.appendChild(r); return c;
}
function rdLiveIpos(toks, idx, pos) {
  const host = $("#rd-live"); host.textContent = "";
  const live = (IPOS || []).filter(i => (i.st === "open" || i.st === "upcoming") && i.n).filter(i => !toks.length || toks.every(t => (i.n + " " + sectorOf(i) + " " + (i.bk || []).join(" ")).toLowerCase().includes(t)));
  host.hidden = !live.length; if (!live.length) return;
  live.sort((a, b) => (a.st === b.st ? ((a.st === "open" ? a.c : a.o) || "9").localeCompare((b.st === "open" ? b.c : b.o) || "9") : a.st === "open" ? -1 : 1));
  const head = el("div", "rd-live-h"), h = el("h3", "rd-sh", "Live IPOs"); h.id = "rd-live-h"; head.appendChild(h);
  const no = live.filter(i => i.st === "open").length, nu = live.length - no;
  head.appendChild(el("span", "rd-live-n", [no ? no + " open" : "", nu ? nu + " upcoming" : ""].filter(Boolean).join(", ")));
  const go = el("a", "rd-live-all", "IPO Desk ↗"); go.href = "#v=desk"; go.addEventListener("click", e => { e.preventDefault(); setPage("desk"); window.scrollTo(0, 0); }); head.appendChild(go);
  host.appendChild(head);
  const grid = el("div", "rd-ips"), shown = RS.liveAll ? live.length : RD_LIVE; for (const i of live.slice(0, shown)) grid.appendChild(rdLiveCard(i, idx, pos)); host.appendChild(grid);
  if (live.length > RD_LIVE) { const m = el("button", "btn rd-more", RS.liveAll ? "Show fewer" : "Show all " + rdN(live.length, 0) + " live IPOs"); m.type = "button"; m.addEventListener("click", () => { RS.liveAll = !RS.liveAll; rdPaintHome(); }); host.appendChild(m); }
}
function rdPaintHome() {
  const toks = RS.q.trim().toLowerCase().split(/\s+/).filter(Boolean), feed = $("#rd-feed"), desk = $("#rd-deskhost");
  feed.textContent = ""; desk.textContent = "";
  const idx = rdIndex(), has = hay => toks.every(t => hay.includes(t));
  const all = (RS.idx || []).map(d => ({ d, f: RV.find(idx, d) }));
  const allLine = idx.list.filter(e => !e.dossier && e.queued).sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const pos = new Map(allLine.map((e, i) => [e, i + 1]));
  const hit = x => !toks.length || has((x.d.name + " " + (x.d.ticker || "") + " " + (x.d.sector || "") + " " + (x.f ? x.f.hay : "")).toLowerCase());
  const ready = all.filter(x => rdLane(x.d) === "done" && hit(x)).sort(rdNewest);
  const reading = all.filter(x => rdLane(x.d) === "reading" && hit(x)).sort(rdNewest);
  const line = allLine.filter(e => !toks.length || has(e.hay));
  const nReady = all.filter(x => rdLane(x.d) === "done").length;
  const c = $("#rd-count");
  c.textContent = RS.err === "setup" ? "" : toks.length ? (ready.length ? plural(ready.length, "prepared dossier") + " match" : "No prepared dossier matches" + (line.length || reading.length ? ". It may still be in the desk panel." : "")) : (nReady ? plural(nReady, "prepared dossier") + ", latest filings first" : "No dossier is prepared yet");
  const h = el("h3", "rd-sh", "Latest filings"); h.id = "rd-feed-h"; feed.appendChild(h);
  if (!ready.length) feed.appendChild(el("p", "rd-empty", toks.length ? "Nothing prepared matches the search." : "The first dossier appears here as soon as every section has been read."));
  else {
    const ul = el("ul", "rd-fl"); ul.setAttribute("aria-labelledby", "rd-feed-h");
    for (const x of ready.slice(0, RS.shown)) ul.appendChild(rdFeedRow(x));
    feed.appendChild(ul);
    if (ready.length > RS.shown) { const m = el("button", "btn rd-more", "Show " + Math.min(RD_PAGE, ready.length - RS.shown) + " more of " + rdN(ready.length - RS.shown, 0) + " remaining"); m.type = "button"; m.addEventListener("click", () => { RS.shown += RD_PAGE; rdPaintHome(); }); feed.appendChild(m); }
  }
  desk.appendChild(rdDeskPanel(reading, line, pos, toks.length > 0));
  rdLiveIpos(toks, idx, pos);
  const lw = $("#rd-listed"); lw.textContent = "";
  if (!toks.length && RS.wl && RS.wl.length) {
    lw.appendChild(el("h3", "rd-sh", "Your watchlist stocks"));
    lw.appendChild(el("p", "rd-intro", "Listed companies from your watchlist. Each report is built when it is opened, from the results, shareholding, announcements and deals stored for the company."));
    const g = el("div", "rd-list"); for (const s of RS.wl) g.appendChild(rdResult(s, true)); lw.appendChild(g);
  }
  if (RS.found && RS.found.length) {
    lw.appendChild(el("h3", "rd-sh", "Listed companies"));
    lw.appendChild(el("p", "rd-intro", "The report for a listed company is built each time it is opened from the results, shareholding, announcements and deals stored for it, so it is as current as they are."));
    const g = el("div", "rd-list"); for (const s of RS.found) g.appendChild(rdResult(s, true)); lw.appendChild(g);
  }
}
/* the signed-in user's own watchlist, as listed companies without a stored dossier; read once per visit, and silently empty when the table cannot be read */
async function rdLoadWatchlist() {
  if (RS.wlAt && Date.now() - RS.wlAt < 60000) return;
  RS.wlAt = Date.now(); RS.wl = RS.wl || [];
  try {
    const w = await api("GET", "/rest/v1/watchlist_items?select=ticker&order=added_at.desc&limit=60");
    const have = new Set((RS.idx || []).map(c => c.ticker).filter(Boolean));
    const ticks = [...new Set((w || []).map(r => r && r.ticker).filter(t => t && rdTick(t) && !have.has(t)))].slice(0, 40);
    if (!ticks.length) { RS.wl = []; return; }
    const rows = await api("GET", "/rest/v1/stocks?select=ticker,name,sector,industry,exchange&ticker=in.(" + ticks.map(encodeURIComponent).join(",") + ")&order=name.asc&limit=40");
    RS.wl = (rows || []).filter(r => r && r.ticker && r.name);
  } catch (e) { RS.wl = []; }
}
async function rdSearch() {
  const v = rdClean(RS.q); const my = ++RS.token;
  if (v.length < 2) { RS.found = null; rdPaintHome(); return; }
  try {
    const have = new Set((RS.idx || []).map(c => c.ticker).filter(Boolean));
    const rows = await api("GET", "/rest/v1/stocks?select=ticker,name,sector,industry,exchange&or=(ticker.ilike." + encodeURIComponent(v) + "*,name.ilike.*" + encodeURIComponent(v) + "*)&order=name.asc&limit=12");
    if (my !== RS.token) return; RS.found = (rows || []).filter(r => !have.has(r.ticker));
  } catch (e) { if (my !== RS.token) return; RS.found = null; }
  rdPaintHome();
}

/* ---- the page ---- */
function rdFromHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  RS.c = rdSlug(p.get("c")) ? p.get("c") : ""; RS.t = rdTick(p.get("t")) ? p.get("t") : "";
  RS.tab = p.get("rt") === "f" ? "f" : "r"; RS.sub = RSUBS.some(s => s[0] === p.get("rf")) ? p.get("rf") : "s"; RS.q = (p.get("rq") || "").slice(0, 40);
}
function rdHashParams(p) {
  if (RS.c) p.set("c", RS.c); else if (RS.t) p.set("t", RS.t);
  if ((RS.c || RS.t) && RS.tab !== "r") p.set("rt", RS.tab);
  if ((RS.c || RS.t) && RS.tab === "f" && RS.sub !== "s") p.set("rf", RS.sub);
  if (!RS.c && !RS.t && RS.q) p.set("rq", RS.q);
}
function rdMessage(text) { const m = $("#rd-msg"); m.textContent = text || ""; m.hidden = !text; }
async function renderResearch() {
  const my = ++RS.token; rdFromHash();
  $("#v-research").classList.remove("is-co");
  $("#rd-q").value = RS.q; $("#rd-co").hidden = true; $("#rd-home").hidden = false; rdMessage("");
  if (!rdOn()) { rdMessage("The Research Desk reads from the secured database. This copy of the page has no database connection, so there is nothing to show."); $("#rd-find").hidden = true; return; }
  $("#rd-find").hidden = false;
  if (!RS.idx) {
    try { await rdLoadIndex(); } catch (e) { RS.idx = []; RS.err = e && e.status === 404 ? "setup" : "access"; }
    if (my !== RS.token) return;
  }
  if (RS.err === "setup") rdMessage("The Research Desk table has not been set up in the database yet. An admin needs to run sql/research_desk.sql once.");
  else if (RS.err) rdMessage("The Research Desk could not be read. Sign in again, or check your connection.");
  await rdAdmin(); if (my !== RS.token) return;
  $("#rd-admin").hidden = !RS.admin;
  if (RS.c) {
    let row = (RS.cur && RS.cur.slug === RS.c) ? RS.cur : null;
    if (!row) { try { const r = await api("GET", "/rest/v1/research_dossiers?select=*&slug=eq." + encodeURIComponent(RS.c) + "&limit=1"); row = (r || [])[0] || null; } catch (e) { row = null; } if (my !== RS.token) return; }
    if (row && rdIsStub(row)) {                /* the reader tried and left only a placeholder: show the filing with a note on what happened */
      const f = rdIndex().bySlug.get(RS.c), at = (row.source || {}).attempts || null;
      row = f ? rvPreviewEntry(f) : Object.assign({}, row, { preview: true, research: { blocks: [] }, source: {} });
      row.attempts = at;
    }
    if (!row) { const f = rdIndex().bySlug.get(RS.c); if (f && !f.dossier) row = rvPreviewEntry(f); }
    if (row) { RS.cur = row; rdCompany(row); return; }
    rdMessage("No dossier or filing is stored for “" + RS.c.replace(/-/g, " ") + "” yet. Search below, or ask a desk admin to publish one.");
    RS.c = "";
  } else if (RS.t) {
    let c = null; try { c = await rdListed(RS.t, my); } catch (e) { c = null; }
    if (my !== RS.token) return;
    if (c) { RS.cur = c; rdCompany(c); return; }
    rdMessage("No listed company is stored under " + RS.t + ".");
    RS.t = "";
  }
  document.title = "Research Desk | Nuvont Capital";
  rdPaintHome(); if (RS.q) rdSearch();
  const before = (RS.wl || []).map(x => x.ticker).join(",");
  rdLoadWatchlist().then(() => { if (my === RS.token && !RS.c && !RS.t && (RS.wl || []).map(x => x.ticker).join(",") !== before) rdPaintHome(); });
}
async function rdLoadIndex() {
  const rows = await api("GET", "/rest/v1/research_dossiers?select=slug,name,stage,dossier_tier,sector,ticker,model_path,updated_at,card:source->card,vers:source->versions,pl:source->pipeline,part:source->partial,att:source->attempts&order=name.asc&limit=1000");
  const all = Array.isArray(rows) ? rows : [];
  RS.stubs = all.filter(rdIsStub);                       /* a filing the reader tried but could not finish: no dossier yet, so it stays in the "waiting" list */
  RS.idx = all.filter(r => !rdIsStub(r)); RS.fil = null; RS.have = new Map(RS.idx.map(r => [r.slug, r])); RS.err = "";
  return RS.idx;
}
async function rdAdmin() {
  if (RS.admin != null) return RS.admin;
  try { RS.admin = (await api("POST", "/rest/v1/rpc/is_admin", { body: {} })) === true; } catch (e) { RS.admin = false; }
  return RS.admin;
}
/* the first time Filings or the IPO Desk opens, the dossier list is read quietly so their rows can say which companies have one */
let rdWarming = false;
async function rdWarm() {
  if (!rdOn() || RS.idx || rdWarming) return;
  rdWarming = true;
  try { await rdLoadIndex(); } catch (e) { RS.idx = []; RS.err = e && e.status === 404 ? "setup" : "access"; } finally { rdWarming = false; }
  const ps = $("#ps-research"); if (ps) ps.textContent = RS.idx.length ? plural(RS.idx.length, "dossier") + " published" : "";
  if (RS.idx.length) { if (page === "filings") render(); else if (page === "desk") renderDesk(); }
}
/* the Filings and IPO Desk rows link to a dossier when one exists */
const rdFor = name => { if (!RS.idx || !name) return null; const k = rdKey(name); return RS.idx.find(r => rdKey(r.name) === k) || null; };
function rdRowLink(name) {
  const r = rdFor(name); if (!r) return null;
  const a = el("a", "rd-go", "Research ↗"); a.href = rdLink(r.slug); a.title = "Open the " + (TIER[r.dossier_tier] || TIER.DRHP_DISSECTION)[0] + " for " + r.name;
  a.addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); history.pushState(null, "", location.pathname + location.search + rdLink(r.slug)); RS.cur = null; setPage("research", false); window.scrollTo(0, 0); });
  return a;
}
async function rdDownload(c) {
  try {
    const blob = await api("GET", "/storage/v1/object/authenticated/research-models/" + encodeURIComponent(c.model_path), { blob: true });
    const url = URL.createObjectURL(blob), a = el("a"); a.href = url; a.download = c.model_path; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 4000);
  } catch (e) { rdMessage("The model file could not be downloaded. Try again, or ask a desk admin to publish it again."); }
}

/* ---- the admin uploader: a desk admin publishes or updates a dossier pack and an optional model file ---- */
function rdOpenDrawer(c) {
  const d = $("#rd-drawer"); d.hidden = false; $("#rd-ta").value = c ? JSON.stringify({ slug: c.slug, name: c.name, stage: c.stage, sector: c.sector, ticker: c.ticker, source: c.source, research: c.research, financials: c.financials, peers: c.peers, valuation: c.valuation }, null, 1) : "";
  $("#rd-dmsg").textContent = ""; $("#rd-xl").value = ""; $("#rd-go").disabled = false; $("#rd-ta").focus();
}
function rdCheck() {
  const msg = $("#rd-dmsg"); msg.className = "rd-dmsg";
  let pack; try { pack = JSON.parse($("#rd-ta").value); } catch (e) { msg.textContent = "That is not valid JSON."; msg.classList.add("bad"); return null; }
  const bad = RM.validate(pack); if (bad.length) { msg.textContent = "Fix first: " + bad.slice(0, 4).join("; ") + (bad.length > 4 ? " (+" + (bad.length - 4) + " more)" : ""); msg.classList.add("bad"); return null; }
  const [tier, why] = RM.classify(pack);
  if (pack.dossier_tier === "COMPLETE_DOSSIER" && tier !== "COMPLETE_DOSSIER") { msg.textContent = "Cannot be a Complete Dossier: " + why.slice(0, 3).join("; "); msg.classList.add("bad"); return null; }
  msg.textContent = "Ready: this pack earns “" + TIER[tier][0] + "”" + (why.length ? ". To reach a Complete Dossier: " + why.slice(0, 3).join("; ") : ".");
  return { pack, tier };
}
async function rdPublish() {
  const ok = rdCheck(); if (!ok) return;
  const { pack, tier } = ok, msg = $("#rd-dmsg"), file = $("#rd-xl").files[0]; $("#rd-go").disabled = true;
  try {
    let model = null;
    if (file) {
      if (!/\.xlsx$/i.test(file.name) || file.size > 2097152) throw new Error("The model must be an .xlsx file of 2 MB or less.");
      const head = new Uint8Array(await file.slice(0, 2).arrayBuffer()); if (head[0] !== 0x50 || head[1] !== 0x4b) throw new Error("That file is not an Excel workbook.");
      model = pack.slug + ".xlsx";
      await api("POST", "/storage/v1/object/research-models/" + model, { body: file, raw: true, contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers: { "x-upsert": "true" } });
    }
    const row = { slug: pack.slug, name: pack.name, stage: pack.stage, dossier_tier: tier, sector: pack.sector || null, ticker: pack.ticker || null, research: pack.research || {}, financials: pack.financials || {}, peers: pack.peers || [], valuation: pack.valuation || {}, source: pack.source || {} };
    if (model) row.model_path = model;
    const there = await api("GET", "/rest/v1/research_dossiers?select=slug&slug=eq." + encodeURIComponent(pack.slug) + "&limit=1");
    if (Array.isArray(there) && there.length) { const { slug, ...rest } = row; await api("PATCH", "/rest/v1/research_dossiers?slug=eq." + encodeURIComponent(pack.slug), { body: rest, headers: { Prefer: "return=minimal" } }); }
    else await api("POST", "/rest/v1/research_dossiers", { body: row, headers: { Prefer: "return=minimal" } });
    RS.idx = null; RS.fil = null; RS.cur = null; RS.live = {}; RS.c = pack.slug; RS.t = ""; RS.tab = "r"; $("#rd-drawer").hidden = true; rdPush(); renderResearch();
  } catch (e) { msg.className = "rd-dmsg bad"; msg.textContent = e instanceof ApiError ? (e.status === 403 || e.status === 401 ? "Only a desk admin can publish." : e.status === 400 || e.status === 409 ? "The database refused this pack. Check the slug, tier and sizes." : "Could not reach the database.") : e.message; $("#rd-go").disabled = false; }
}
(function rdWire() {
  $("#rd-q").addEventListener("input", e => { RS.q = e.target.value; clearTimeout(rdTimer); rdTimer = setTimeout(() => { RS.shown = 12; writeHash(); rdPaintHome(); rdSearch(); }, 220); });
  $("#rd-admin").addEventListener("click", () => rdOpenDrawer(null));
  $("#rd-check").addEventListener("click", rdCheck);
  $("#rd-go").addEventListener("click", rdPublish);
  $("#rd-close").addEventListener("click", () => { $("#rd-drawer").hidden = true; });
  $("#rd-json").addEventListener("change", async e => { const f = e.target.files[0]; if (f && f.size <= 400000) { $("#rd-ta").value = await f.text(); rdCheck(); } else $("#rd-dmsg").textContent = "Pick a .json pack of 400 KB or less."; e.target.value = ""; });
  addEventListener("keydown", e => { if (e.key === "Escape" && !$("#rd-drawer").hidden) $("#rd-drawer").hidden = true; });
})();
