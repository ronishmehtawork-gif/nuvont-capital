/* ---------- Research Desk visuals ----------
   Everything here is drawn with DOM and SVG calls, never parsed from markup, in the Nuvont greens and cream. Every figure comes from the dossier, the Filings record or the
   IPO Desk; a block whose table does not parse falls back to the plain table. Colour is never the only cue: each segment, bar and meter carries its name and value. */
const rvSv = (tag, attrs, text) => { const e = svg(tag, attrs || {}); if (text != null) e.textContent = text; return e; };   // svg() is the page's own element maker
const RAMP = ["#063631", "#044f48", "#427872", "#64908b", "#8fb0ac", "#b9cfcc", "#d9e6e4"];   // dark to light; a segment keeps its colour when the period changes
const rvCr = x => (RM.isN(x) ? rdN(x, 2) : "n.m.");
const rvPc = (x, d) => (RM.isN(x) ? rdN(x, d == null ? 1 : d) + "%" : "n.m.");
const rvInt = x => (RM.isN(x) ? rdN(Math.round(x), 0) : "–");
const rvSet = (node, props) => { for (const k in props) node.style.setProperty(k, props[k]); return node; };
const rvKids = (parent, kids) => { for (const k of kids) if (k) parent.appendChild(k); return parent; };

/* ---- the filing: what the Filings record and the IPO Desk say about this company ---- */
function rvFiling(c) {
  if (!c) return null;
  if (!RS.fil) RS.fil = RV.build(typeof C !== "undefined" ? C : [], typeof IPOS !== "undefined" ? IPOS : [], RS.idx || []);
  return RV.find(RS.fil, c);
}
function rvIssue(c, fil) {
  if (fil && fil.ipo && RM.isN(fil.ipo.sz) && fil.ipo.sz > 0) return { cr: fil.ipo.sz, basis: "Issue size on the IPO Desk" };
  const v = (c && c.valuation) || {};
  if (RM.pos(v.fresh_issue_cr)) return { cr: v.fresh_issue_cr, basis: "Fresh issue, from the stored workbook inputs" };
  return null;
}
function rvGmp(fil) {
  if (!fil || !fil.ipo) return "Not on the IPO Desk";
  const g = fil.ipo.gmp;
  if (!RM.isN(g)) return "Not quoted";
  return "₹ " + rdN(g, 0) + " per share" + (RM.isN(fil.ipo.pct) ? " (" + rdN(fil.ipo.pct, 1) + "% of the upper price band)" : "");
}
function rvDocLabel(fil) {
  const d = fil && fil.doc; if (!d) return "";
  const at = /sebi\.gov\.in$/.test(d.host) ? " on SEBI" : /nseindia\.(com|in)$/.test(d.host) ? " on NSE" : /bse/.test(d.host) ? " on BSE" : "";
  return d.pdf ? "Open official " + fil.stage + " PDF ↗" : "Open the " + fil.stage + " filing" + at + " ↗";
}
const rvIcon = () => { const s = rvSv("svg", { viewBox: "0 0 20 20", width: "18", height: "18", "aria-hidden": "true", focusable: "false", class: "rh-ic" }); s.appendChild(rvSv("circle", { cx: "10", cy: "10", r: "8.5", fill: "none", stroke: "currentColor", "stroke-width": "1.4" })); s.appendChild(rvSv("path", { d: "M6 10.4 8.8 13 14 7.4", fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round", "stroke-linejoin": "round" })); return s; };

/* The strip at the top of every DRHP or RHP dossier. Verified means: matched, by name, to a live row on the Filings record. */
function rvVerify(fil, c) {
  const box = el("section", "rh-verify" + (fil ? "" : " is-none")); box.setAttribute("aria-label", "Filing verification");
  const head = el("div", "rh-v-head");
  if (!fil) {
    head.appendChild(el("b", null, "Filing record not matched"));
    box.appendChild(head);
    box.appendChild(el("p", "rh-v-note", "No DRHP or RHP under this name is on the Filings record, so no filing details are shown. This dossier was published from its own source" + ((c.source || {}).label ? ": " + c.source.label + "." : ".")));
    return box;
  }
  head.appendChild(rvIcon()); head.appendChild(el("b", null, fil.stage + " Filing Verified"));
  head.appendChild(el("span", "rh-v-sub", "Matched live to the Filings record" + (DATA.updated ? " · data updated " + DATA.updated : "")));
  box.appendChild(head);
  const grid = el("dl", "rh-v-grid");
  const item = (k, v, cls) => { const d = el("div", "rh-v-i" + (cls ? " " + cls : "")); d.appendChild(el("dt", null, k)); const dd = el("dd"); if (v instanceof Node) dd.appendChild(v); else dd.textContent = v; d.appendChild(dd); grid.appendChild(d); return d; };
  item("Exchange / board", [fil.seg, fil.exchange || "exchange not yet stated"].join(" · "));
  item("Official filing date", fil.date ? fmt(fil.date) + " (" + ago(fil.date) + ")" : "Not on the Filings record");
  const chips = el("span", "rh-chips");
  const order = ["filed", "refiled", "approved", "addendum", "rhp", "issue"];
  for (const f of order.filter(x => fil.flags.includes(x))) chips.appendChild(el("span", "rh-chip" + (RV.STAGE_WORDS[f] === fil.primary ? " is-main" : ""), RV.STAGE_WORDS[f]));
  item("Status", chips);
  item("Lead managers", fil.lms.length ? fil.lms.join(", ") + (fil.moreLms ? " +" + fil.moreLms + " more" : "") : "Not stated");
  const iss = rvIssue(c, fil);
  const issueCell = item("Issue size (₹ Cr)", iss ? rdN(iss.cr, 2) : "Not yet stated"); if (iss) issueCell.title = iss.basis;
  const g = item("GMP quoted on IPO Desk", rvGmp(fil)); g.title = "Grey-market premium as quoted on the IPO Desk. Unofficial, shown for information only.";
  box.appendChild(grid);
  const cta = el("div", "rh-v-cta");
  if (fil.doc) { const a = el("a", "rh-go", rvDocLabel(fil)); a.href = fil.doc.url; a.target = "_blank"; a.rel = "noopener noreferrer"; cta.appendChild(a); if (!fil.doc.pdf) cta.appendChild(el("span", "rh-v-note", "The Filings record holds the filing page, not a direct PDF.")); }
  else cta.appendChild(el("span", "rh-v-note", "No official link is stored on the Filings record yet."));
  box.appendChild(cta);
  return box;
}

/* ---- trend sparkline: one line, last point marked, nothing else ---- */
function rvSpark(vals, label) {
  const pts = vals.map((v, i) => [i, v]).filter(p => RM.isN(p[1]));
  if (pts.length < 2) return null;
  const W = 96, H = 30, lo = Math.min(...pts.map(p => p[1])), hi = Math.max(...pts.map(p => p[1])), n = Math.max(1, vals.length - 1);
  const X = i => 3 + (W - 6) * i / n, Y = v => (hi === lo ? H / 2 : H - 4 - (H - 8) * (v - lo) / (hi - lo));
  const s = rvSv("svg", { viewBox: "0 0 " + W + " " + H, width: String(W), height: String(H), class: "rh-spark", role: "img", "aria-label": label });
  s.appendChild(rvSv("path", { d: "M" + pts.map(p => X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join(" L"), class: "rh-sp-line", fill: "none" }));
  const last = pts[pts.length - 1]; s.appendChild(rvSv("circle", { cx: X(last[0]).toFixed(1), cy: Y(last[1]).toFixed(1), r: "3", class: "rh-sp-dot" }));
  return s;
}
function rvTile(label, big, sub, spark) {
  const t = el("div", "rh-tile"); t.appendChild(el("span", "rh-tl", label));
  t.appendChild(el("span", "rh-tv" + (big === "n.m." || big === "n.a." || big === "–" ? " rd-nm" : ""), big));
  t.appendChild(el("span", "rh-ts", sub || " ")); if (spark) t.appendChild(spark);
  return t;
}
function rvHeroTiles(c, fil, M) {
  const strip = el("div", "rh-kpis"); strip.setAttribute("role", "group"); strip.setAttribute("aria-label", "Key figures");
  const iss = rvIssue(c, fil);
  const mcap = c.stage === "LISTED" && c.listed && RM.pos(Number(c.listed.market_cap_cr)) ? Number(c.listed.market_cap_cr) : null;
  if (M && M.n) {
    const L = M.n - 1, p = M.periods[L] || "";
    strip.appendChild(mcap != null ? rvTile("Market cap (₹ Cr)", rdN(mcap, 2), c.listed.ltp ? "Last price ₹ " + FMT.r(Number(c.listed.ltp)) : "From the stored quote")
      : rvTile("Issue size (₹ Cr)", iss ? rdN(iss.cr, 2) : "–", iss ? iss.basis : "Not yet stated"));
    strip.appendChild(rvTile("Revenue (₹ Cr)", rdCell("cr", M.rev[L]), p + (RM.isN(M.revYoy[L]) ? " · " + (M.revYoy[L] > 0 ? "+" : "") + FMT.pct(M.revYoy[L]) + " y/y" : ""), rvSpark(M.rev, "Revenue, " + M.periods.join(" to "))));
    strip.appendChild(rvTile("EBITDA margin", M.na.ebitdaM ? "n.a." : rdCell("pct", M.ebitdaM[L]), M.na.ebitda ? "Not applicable" : "EBITDA ₹ " + rdCell("cr", M.ebitda[L]) + " Cr · " + p, M.na.ebitdaM ? null : rvSpark(M.ebitdaM, "EBITDA margin, " + M.periods.join(" to "))));
    strip.appendChild(rvTile("PAT (₹ Cr)", rdCell("cr", M.pat[L]), "ROE " + rdCell("pct", M.roe[L]) + " · margin " + rdCell("pct", M.patM[L]), rvSpark(M.pat, "Profit after tax, " + M.periods.join(" to "))));
  } else if (fil) {
    strip.appendChild(rvTile("Issue size (₹ Cr)", iss ? rdN(iss.cr, 2) : "–", iss ? iss.basis : "Not yet stated"));
    strip.appendChild(rvTile("Filed on", fil.date ? fmt(fil.date) : "–", fil.date ? ago(fil.date) : "Not on the Filings record"));
    strip.appendChild(rvTile("Status", fil.primary, fil.flags.length > 1 ? fil.flags.filter(f => RV.STAGE_WORDS[f] !== fil.primary).map(f => RV.STAGE_WORDS[f]).join(", ") : "Latest stage on the record"));
    strip.appendChild(rvTile("Lead managers", fil.lms.length ? String(fil.lms.length + (fil.moreLms || 0)) : "–", fil.lms.length ? fil.lms[0] + (fil.lms.length > 1 ? " and others" : "") : "Not stated"));
  } else return null;
  return strip;
}

/* ---- the Executive Hero: deep green, cream serif title, the filing strip, the actions and four figures ---- */
function rvHero(c, fil, M, actions) {
  const h = el("header", "rd-head rh-hero");
  const top = el("div", "rh-top"), [tl, tc] = c.preview ? ["Filing-linked preview", "t-preview"] : (TIER[c.dossier_tier] || TIER.DRHP_DISSECTION);
  const badges = el("div", "rd-badges");
  badges.appendChild(el("span", "rd-tier " + tc, tl)); badges.appendChild(el("span", "rd-chip", c.stage === "LISTED" ? "Listed" : c.stage));
  const board = fil ? [fil.seg, fil.exchange].filter(Boolean).join(" · ") : "";
  if (board) badges.appendChild(el("span", "rd-chip", board));
  if (c.ticker) badges.appendChild(el("span", "rd-chip", c.ticker + (c.listed && c.listed.exchange ? " · " + c.listed.exchange : "")));
  top.appendChild(badges); top.appendChild(actions); h.appendChild(top);
  const h2 = el("h2", null, c.name); h2.id = "rd-title"; h2.tabIndex = -1; h.appendChild(h2);
  const bits = [c.sector, c.industry].filter(Boolean); if (bits.length) h.appendChild(el("p", "rd-sec", bits.join(" · ")));
  const s = c.source || {};
  if (c.dossier_tier === "LISTED_COVERAGE") h.appendChild(el("p", "rd-srcline", "Built on demand from stored exchange, quarterly and annual data. Nothing about this company is stored in the Research Desk."));
  else if (c.preview) h.appendChild(el("p", "rd-srcline", "Filing-linked preview built from the live Filings record. The research dossier has not been written yet."));
  else if (s.label) h.appendChild(el("p", "rd-srcline", "Source: " + s.label + (c.updated_at ? " · updated " + fmt(String(c.updated_at).slice(0, 10)) : "")));
  if (c.stage !== "LISTED") h.appendChild(rvVerify(fil, c));
  const tiles = rvHeroTiles(c, fil, M); if (tiles) h.appendChild(tiles);
  return h;
}

/* ---- a company with a filing but no dossier yet: the live preview ---- */
function rvPreviewEntry(fil) {
  return { slug: fil.slug, name: fil.name, stage: fil.stage, dossier_tier: "DRHP_DISSECTION", sector: [fil.sector, fil.industry].filter((x, i, a) => x && a.indexOf(x) === i).join(" · ") || null, ticker: fil.ticker || null, preview: true, source: {}, financials: {}, research: { blocks: [] }, peers: [], valuation: {} };
}
function rvStepper(fil) {
  const f = fil.flags, steps = [["DRHP filed", f.includes("filed") || f.includes("refiled") || f.includes("approved") || f.includes("rhp")], ["SEBI approved", f.includes("approved")], ["RHP filed", f.includes("rhp") || f.includes("issue")]];
  const ol = el("ol", "rv-steps3"); ol.setAttribute("aria-label", "Stages reached on the Filings record");
  steps.forEach(([t, on], i) => { const li = el("li", on ? "is-on" : ""); li.appendChild(el("i", null, on ? "✓" : String(i + 1))); li.appendChild(el("span", null, t)); ol.appendChild(li); });
  return ol;
}
/* a filing the reader tried and could not finish: what happened, in plain words, and what happens next */
function rvAttemptNote(a) {
  if (!a || !(Number(a.n) >= 1)) return null;
  const n = Number(a.n), code = String(a.code || "").replace(/[^\w .:-]/g, "").slice(0, 30);
  const why = ({ download: "the stored link did not open" + (code ? " (" + code + ")" : ""), unreadable: "the PDF has no text layer the reader can use" })[a.why] || "the reader could not finish the sections";
  const q = el("section", "rv-queue is-wait");
  q.appendChild(el("b", null, "Could not be read yet"));
  q.appendChild(el("p", null, "The desk tried " + (n === 1 ? "once" : n + " times") + (a.last ? ", last on " + fmt(String(a.last).slice(0, 10)) : "") + ", and " + why + ". It tries again on its own when a new link is filed or after two weeks. Nothing is estimated in the meantime."));
  return q;
}
function rvPreview(fil, attempts) {
  const wrap = el("div", "rv-preview");
  const failed = rvAttemptNote(attempts);
  const q = failed || el("section", "rv-queue " + (fil.queued ? "is-queued" : "is-wait"));
  if (!failed) {
    q.appendChild(el("b", null, fil.queued ? "Queued for automated dissection" : "Awaiting a direct PDF"));
    q.appendChild(el("p", null, fil.queued
      ? "The desk reads the offer document PDF, drafts the business, industry, capacity, objects and financial sections, and publishes a dossier (a few filings per daily run, newest first). Until then this page shows what the Filings record already holds."
      : "The Filings record holds only a filing page for this company, so there is no PDF for the desk to read yet. It joins the queue once a direct SEBI, NSE or BSE PDF link is stored."));
  }
  wrap.appendChild(q);
  wrap.appendChild(el("h3", "rd-sh", "Where the filing stands")); wrap.appendChild(rvStepper(fil));
  wrap.appendChild(el("h3", "rd-sh", "Filing at a glance"));
  const g = el("div", "rv-glance");
  const card = (k, v) => { const d = el("div", "rv-g-card"); d.appendChild(el("span", "rv-g-k", k)); const x = el("div", "rv-g-v"); if (v instanceof Node) x.appendChild(v); else x.textContent = v; d.appendChild(x); g.appendChild(d); };
  card("Sector", [fil.sector, fil.industry].filter((x, i, a) => x && a.indexOf(x) === i).join(" · ") || "Not stated");
  card("City", fil.city || "Not stated");
  card("Segment", fil.seg);
  card("Exchange", fil.exchange || "Not yet stated");
  card("Lead managers", fil.lms.length ? fil.lms.join(", ") + (fil.moreLms ? " +" + fil.moreLms + " more" : "") : "Not stated");
  const docs = el("div", "rv-doclist"); const seen = new Set();
  for (const d of fil.docs.concat(fil.page.length ? [fil.page] : [])) { const u = RV.httpsUrl(d[1]); if (!u || seen.has(u)) continue; seen.add(u); const a = el("a", null, String(d[0] || "Document") + " ↗"); a.href = u; a.target = "_blank"; a.rel = "noopener noreferrer"; docs.appendChild(a); }
  card("Documents", docs.childNodes.length ? docs : "None stored yet");
  wrap.appendChild(g);
  if (fil.ipo) {
    const i = fil.ipo; wrap.appendChild(el("h3", "rd-sh", "On the IPO Desk"));
    const ig = el("div", "rv-glance");
    const ic = (k, v) => { const d = el("div", "rv-g-card"); d.appendChild(el("span", "rv-g-k", k)); d.appendChild(el("div", "rv-g-v", v)); ig.appendChild(d); };
    if (RM.isN(i.lo) && RM.isN(i.hi)) ic("Price band (₹)", rdN(i.lo, 0) + " to " + rdN(i.hi, 0));
    if (RM.isN(i.sz)) ic("Issue size (₹ Cr)", rdN(i.sz, 2));
    if (RM.isN(i.lot)) ic("Lot size (shares)", rdN(i.lot, 0));
    if (i.o && i.c) ic("Opens to closes", fmt(i.o) + " to " + fmt(i.c));
    if (i.ls) ic("Listing date", fmt(i.ls));
    if (i.sub && RM.isN(i.sub.t)) ic("Total subscription", rdN(i.sub.t, 2) + "x" + (i.sub.asof ? " (as of " + fmt(i.sub.asof) + ")" : ""));
    ic("GMP quoted", rvGmp(fil));
    wrap.appendChild(ig);
  }
  wrap.appendChild(el("p", "rd-foot", "Every line above is read from the radar's Filings record and the IPO Desk. Nothing is estimated, and no financial figures are shown until the offer document has been read."));
  return wrap;
}

/* ================================= Research Side blocks ================================= */
const rvTabs = (labels, onPick, aria) => {
  const bar = el("div", "rv-tabs"); bar.setAttribute("role", "tablist"); bar.setAttribute("aria-label", aria);
  labels.forEach((l, i) => {
    const b = el("button", null, l); b.type = "button"; b.setAttribute("role", "tab"); b.dataset.i = String(i);
    b.addEventListener("click", () => onPick(i));
    b.addEventListener("keydown", e => { if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return; const cur = [...bar.children].findIndex(x => x.getAttribute("aria-selected") === "true"), n = (cur + (e.key === "ArrowRight" ? 1 : -1) + labels.length) % labels.length; onPick(n); bar.children[n].focus(); });
    bar.appendChild(b);
  });
  bar.mark = i => [...bar.children].forEach((b, j) => { b.setAttribute("aria-selected", String(j === i)); b.tabIndex = j === i ? 0 : -1; });
  return bar;
};
const rvPill = (t, cls) => el("span", "rv-pill" + (cls ? " " + cls : ""), t);
const rvTrack = (pct, cls) => { const t = el("span", "rv-track"), f = el("i", cls || ""); f.style.width = Math.max(0, Math.min(100, pct)).toFixed(2) + "%"; t.appendChild(f); return t; };

/* industry mix: one stacked bar and ranked rows, for the period picked */
function rvMix(b) {
  const m = RV.mix(b); if (!m) return null;
  const root = el("div", "rv-mix"), unit = m.unit || "₹ Cr";
  const L = m.periods.length - 1; let cur = L;
  const stack = el("div", "rv-stack"), rows = el("ol", "rv-rank"), sum = el("p", "rv-sum");
  const tabs = m.periods.length > 1 ? rvTabs(m.periods.map(p => p.label), i => { cur = i; paint(); }, "Period") : null;
  const paint = () => {
    if (tabs) tabs.mark(cur);
    stack.textContent = ""; rows.textContent = "";
    const tot = m.totals[cur] || 0;
    const live = m.rows.map((r, i) => ({ r, i, v: r.v[cur] })).filter(x => RM.isN(x.v) && x.v > 0);
    live.forEach(x => { const share = tot ? x.v / tot * 100 : 0, seg = el("span", "rv-seg"); seg.style.width = share.toFixed(3) + "%"; seg.style.background = RAMP[x.i % RAMP.length]; seg.title = x.r.name + ": " + unit + " " + rvCr(x.v) + " (" + rvPc(share) + ")"; stack.appendChild(seg); });
    live.slice().sort((a, b2) => b2.v - a.v).forEach(x => {
      const share = tot ? x.v / tot * 100 : 0, li = el("li", "rv-rk");
      const sw = el("i", "rv-sw"); sw.style.background = RAMP[x.i % RAMP.length]; li.appendChild(sw);
      li.appendChild(el("span", "rv-rk-n", x.r.name));
      const tr = rvTrack(share, "rv-f"); tr.firstChild.style.background = RAMP[x.i % RAMP.length]; li.appendChild(tr);
      li.appendChild(el("span", "rv-rk-v", rvCr(x.v) + " · " + rvPc(share)));
      rows.appendChild(li);
    });
    const top = live.slice().sort((a, b2) => b2.v - a.v)[0];
    sum.textContent = m.periods[cur].label + ": " + unit + " " + rvCr(tot) + " in total" + (top && tot ? "; the largest segment is " + top.r.name + " at " + rvPc(top.v / tot * 100) + "." : ".");
    stack.setAttribute("role", "img"); stack.setAttribute("aria-label", sum.textContent);
  };
  rvKids(root, [tabs, sum, stack, rows]); paint(); return { node: root };
}
/* domestic against export: a 100% bar per period */
function rvGeo(b) {
  const g = RV.geo(b); if (!g) return null;
  const root = el("div", "rv-geo");
  const lg = el("div", "rv-legend"); [[g.domName, RAMP[0]], [g.expName, RAMP[3]]].forEach(([t, col]) => { const s = el("span", "rv-lg"); const i = el("i"); i.style.background = col; s.appendChild(i); s.appendChild(document.createTextNode(t)); lg.appendChild(s); });
  root.appendChild(lg);
  g.periods.forEach((p, k) => {
    const d = g.domestic[k], x = g.export[k], tot = d + x, row = el("div", "rv-geo-row");
    row.appendChild(el("span", "rv-geo-p", p.label));
    const bar = el("span", "rv-stack rv-stack-s"); bar.setAttribute("role", "img");
    const a = el("span", "rv-seg"), c2 = el("span", "rv-seg"); a.style.width = (tot ? d / tot * 100 : 0).toFixed(3) + "%"; a.style.background = RAMP[0]; c2.style.width = (tot ? x / tot * 100 : 0).toFixed(3) + "%"; c2.style.background = RAMP[3];
    bar.appendChild(a); bar.appendChild(c2);
    const lab = (g.domName + " ₹ " + rvCr(d) + " Cr (" + rvPc(tot ? d / tot * 100 : null) + "), " + g.expName + " ₹ " + rvCr(x) + " Cr (" + rvPc(tot ? x / tot * 100 : null) + ")");
    bar.setAttribute("aria-label", p.label + ": " + lab); a.title = c2.title = lab;
    row.appendChild(bar); row.appendChild(el("span", "rv-geo-v", rvPc(tot ? x / tot * 100 : null) + " export"));
    root.appendChild(row);
  });
  return { node: root };
}
/* customer concentration: count and two shares, per period */
function rvConc(b) {
  const k = RV.concentration(b); if (!k) return null;
  const root = el("div", "rv-conc");
  if (k.count && k.count.some(RM.isN)) {
    const t = el("div", "rv-count"); t.appendChild(el("span", "rv-count-k", "Customers"));
    k.periods.forEach((p, i) => { const c2 = el("span", "rv-count-i"); c2.appendChild(el("b", null, rvInt(k.count[i]))); c2.appendChild(el("small", null, p.label)); t.appendChild(c2); });
    root.appendChild(t);
  }
  const grp = (title, vals) => {
    if (!vals || !vals.some(RM.isN)) return null;
    const g = el("div", "rv-meters"); g.appendChild(el("h4", null, title));
    k.periods.forEach((p, i) => { const r = el("div", "rv-meter"); r.appendChild(el("span", "rv-m-l", p.label)); r.appendChild(rvTrack(RM.isN(vals[i]) ? vals[i] : 0, "rv-f")); r.appendChild(el("span", "rv-m-v", rvPc(vals[i]))); g.appendChild(r); });
    return g;
  };
  const grid = el("div", "rv-grid2");
  rvKids(grid, [grp(k.topN ? "Share of revenue from the top " + k.topN + " customers" : "Share of revenue from the top customers", k.top), grp("Share of revenue from the largest customer", k.largest)]);
  root.appendChild(grid);
  return { node: root };
}
/* capacity: installed tonnes per unit and how much of it is used */
function rvGauge(pct, label) {
  const s = rvSv("svg", { viewBox: "0 0 120 90", class: "rv-gauge", role: "img", "aria-label": label + ": " + rvPc(pct, 1) + " utilised" });
  s.appendChild(rvSv("path", { d: "M8 62 A52 52 0 0 1 112 62", class: "rv-g-bg", fill: "none" }));
  const t = Math.PI * (1 - Math.max(0, Math.min(100, pct)) / 100), x = 60 + 52 * Math.cos(t), y = 62 - 52 * Math.sin(t);
  if (pct > 0.2) s.appendChild(rvSv("path", { d: "M8 62 A52 52 0 0 1 " + x.toFixed(2) + " " + y.toFixed(2), class: "rv-g-fg", fill: "none" }));
  s.appendChild(rvSv("text", { x: "60", y: "58", "text-anchor": "middle", class: "rv-g-n" }, rdN(pct, 1) + "%"));
  s.appendChild(rvSv("text", { x: "60", y: "85", "text-anchor": "middle", class: "rv-g-l" }, label));
  return s;
}
function rvCapacity(b, blocks) {
  const cp = RV.capacity(blocks); if (!cp) return null;
  const root = el("div", "rv-cap");
  const maxF = Math.max(0, ...cp.units.map(u => u.fInst || 0)), maxM = Math.max(0, ...cp.units.map(u => u.mInst || 0));
  if (b.id === "facilities") {
    const grid = el("div", "rv-units");
    cp.units.forEach(u => {
      const card = el("div", "rv-unit"); card.appendChild(el("b", null, u.name)); if (u.location) card.appendChild(el("span", "rv-u-loc", u.location));
      const mini = (label, v, max) => { if (!RM.isN(v)) return; const r = el("div", "rv-meter"); r.appendChild(el("span", "rv-m-l", label)); r.appendChild(rvTrack(max ? v / max * 100 : 0, "rv-f")); r.appendChild(el("span", "rv-m-v", rvInt(v) + " MTPA")); card.appendChild(r); };
      mini("Forging", u.fInst, maxF); mini("Machining", u.mInst, maxM);
      if (u.processes) { const p = el("div", "rv-pills"); u.processes.split(/\s*,\s*/).filter(Boolean).forEach(x => p.appendChild(rvPill(x))); card.appendChild(p); }
      grid.appendChild(card);
    });
    root.appendChild(grid); return { node: root };
  }
  if (!cp.hasUtil) return null;
  const gs = el("div", "rv-gauges");
  if (cp.total && RM.isN(cp.total.fUtil)) gs.appendChild(rvGauge(cp.total.fUtil, cp.total.fUtil === cp.total.mUtil ? "Forging and machining, blended" : "Forging"));
  if (cp.total && RM.isN(cp.total.mUtil) && cp.total.mUtil !== cp.total.fUtil) gs.appendChild(rvGauge(cp.total.mUtil, "Machining"));
  if (gs.childNodes.length) root.appendChild(gs);
  const lg = el("p", "rv-hint", "Each bar is as long as the unit's installed capacity (tonnes per year, MTPA); the filled part is the share used. Installed capacity is potential, production is actual.");
  root.appendChild(lg);
  const meter = (u, label, inst, util, out, max, derived) => {
    if (!RM.isN(inst) || !RM.isN(util)) return null;
    const r = el("div", "rv-cap-row"); r.appendChild(el("span", "rv-m-l", u.name + " · " + label));
    const wrap = el("span", "rv-cap-w"), tr = el("span", "rv-track rv-wide"); tr.style.width = (max ? inst / max * 100 : 100).toFixed(2) + "%";
    const f = el("i", "rv-f"); f.style.width = Math.min(100, util).toFixed(2) + "%"; tr.appendChild(f); wrap.appendChild(tr); r.appendChild(wrap);
    r.appendChild(el("span", "rv-m-v", rvPc(util, 1) + " of " + rvInt(inst) + " MTPA" + (derived ? " (derived)" : "") + (RM.isN(out) ? " · about " + rvInt(out) + " t" : "")));
    return r;
  };
  const list = el("div", "rv-cap-list");
  cp.units.forEach(u => { rvKids(list, [meter(u, "Forging", u.fInst, u.fUtil, u.fOut, maxF, u.fDerived), meter(u, "Machining", u.mInst, u.mUtil, u.mOut, maxM, u.mDerived)]); });
  root.appendChild(list); return { node: root };
}
/* capex: one bar per item, longest first, with the condition and the vendor */
function rvCapex(b) {
  const k = RV.capex(b); if (!k) return null;
  const root = el("div", "rv-capex"), max = Math.max(...k.items.map(x => x.v));
  const head = el("p", "rv-sum", "₹ " + rvCr(k.printed != null ? k.printed : k.sum) + " Cr" + (k.printed != null ? " as printed" : "") + (k.printed != null && Math.abs(k.sum - k.printed) > 0.005 ? "; the rows add to ₹ " + rvCr(k.sum) + " Cr, a rounding difference in the document" : "") + ".");
  root.appendChild(head);
  if (k.condGroups) {
    const tot = {}; k.items.forEach((x, i) => { tot[k.condGroups[i]] = (tot[k.condGroups[i]] || 0) + x.v; });
    const names = Object.keys(tot), stack = el("div", "rv-stack rv-stack-s"); stack.setAttribute("role", "img");
    const lg = el("div", "rv-legend");
    names.forEach((n, i) => { const seg = el("span", "rv-seg"); seg.style.width = (tot[n] / k.sum * 100).toFixed(3) + "%"; seg.style.background = i ? RAMP[3] : RAMP[0]; seg.title = n + ": ₹ " + rvCr(tot[n]) + " Cr (" + rvPc(tot[n] / k.sum * 100) + ")"; stack.appendChild(seg);
      const s = el("span", "rv-lg"), sw = el("i"); sw.style.background = i ? RAMP[3] : RAMP[0]; s.appendChild(sw); s.appendChild(document.createTextNode(n + " · ₹ " + rvCr(tot[n]) + " Cr · " + rvPc(tot[n] / k.sum * 100))); lg.appendChild(s); });
    stack.setAttribute("aria-label", names.map(n => n + " " + rvPc(tot[n] / k.sum * 100)).join(", "));
    root.appendChild(lg); root.appendChild(stack);
  }
  const ol = el("ol", "rv-bars");
  k.items.map((x, i) => ({ x, i })).sort((a, b2) => b2.x.v - a.x.v || a.i - b2.i).forEach(({ x }) => {
    const li = el("li", "rv-bar-i"), nm = el("span", "rv-b-n"); nm.appendChild(el("b", null, x.name)); if (x.vendor) nm.appendChild(el("small", null, x.vendor)); if (x.cond) nm.appendChild(rvPill(x.cond, "is-soft")); li.appendChild(nm);
    li.appendChild(rvTrack(x.v / max * 100, "rv-f")); li.appendChild(el("span", "rv-b-v", rvCr(x.v) + " · " + rvPc(x.v / k.sum * 100)));
    ol.appendChild(li);
  });
  root.appendChild(ol); return { node: root };
}
/* peer end-market overlap: a pip per end-market, filled where the peer also serves it */
function rvOverlap(b) {
  const rows = RV.overlap(b); if (!rows) return null;
  const root = el("div", "rv-overlap"); root.appendChild(el("h4", null, "End-markets each peer shares with the company"));
  rows.forEach(r => { const li = el("div", "rv-ov"); li.appendChild(el("span", "rv-ov-n", r.name + (r.ticker ? " (" + r.ticker + ")" : "")));
    const pips = el("span", "rv-pips"); pips.setAttribute("role", "img"); pips.setAttribute("aria-label", r.n + " of " + r.of);
    for (let i = 0; i < r.of; i++) pips.appendChild(el("i", i < r.n ? "on" : "")); li.appendChild(pips); li.appendChild(el("span", "rv-ov-v", r.n + " of " + r.of)); root.appendChild(li); });
  return { node: root, keepTable: true };
}
/* cards for descriptive tables */
function rvCardsFrom(b, o) {
  const cs = RV.cards(b, 12); if (!cs) return null;
  const grid = el("div", "rv-cards" + (o && o.cls ? " " + o.cls : ""));
  cs.forEach(c => {
    const card = el("article", "rv-card"); const h = el("div", "rv-card-h"); h.appendChild(el("h4", null, c.title)); if (b.tag && o && o.tag) h.appendChild(rdTag(b.tag)); card.appendChild(h);
    c.fields.forEach((f, i) => {
      if (o && o.pills && i === 0) { const p = RV.phrases(f.text, 7), box = el("div", "rv-pills"); p.shown.forEach(t => box.appendChild(rvPill(t))); if (p.more) box.appendChild(rvPill("+" + p.more + " more", "is-soft")); card.appendChild(box); }
      else if (o && o.fold && i === o.fold) { const d = el("details", "rv-fold"); d.appendChild(el("summary", null, f.label === "What they do" ? "What these parts do" : f.label)); d.appendChild(el("p", null, f.text)); card.appendChild(d); }
      else { const r = el("div", "rv-field"); r.appendChild(el("span", "rv-f-k", f.label)); r.appendChild(el("span", "rv-f-v", f.text)); card.appendChild(r); }
    });
    grid.appendChild(card);
  });
  return { node: grid };
}
/* value chain: a pipeline, the company's stage filled */
function rvChain(b) {
  const st = (b.stages || []).filter(s => s && s.t); if (st.length < 2 || st.length > 6) return null;
  const ol = el("ol", "rv-pipe"); ol.style.setProperty("--n", String(st.length));
  st.forEach((s, i) => { const li = el("li", s.you ? "is-you" : ""); li.appendChild(el("span", "rv-pipe-i", String(i + 1))); li.appendChild(el("b", null, s.t)); li.appendChild(el("span", null, s.d)); ol.appendChild(li); });
  return { node: ol };
}
/* journey: a horizontal timeline that scrolls inside its own box */
function rvJourney(b) {
  const it = (b.items || []).filter(m => m && m.y && m.t); if (it.length < 2) return null;
  const root = el("div", "rv-journey");
  const head = el("div", "rv-j-head"); head.appendChild(el("span", "rv-j-range", it[0].y + " to " + it[it.length - 1].y));
  const nav = el("span", "rv-j-nav"); const mk = (t, d, lab) => { const x = el("button", null, t); x.type = "button"; x.setAttribute("aria-label", lab); x.addEventListener("click", () => track.scrollBy({ left: d * 260, behavior: REDUCED ? "auto" : "smooth" })); return x; };
  const track = el("ol", "rv-time"); track.tabIndex = 0; track.setAttribute("aria-label", "Company milestones, scrolls sideways");
  nav.appendChild(mk("‹", -1, "Earlier milestones")); nav.appendChild(mk("›", 1, "Later milestones")); head.appendChild(nav); root.appendChild(head);
  it.forEach(m => { const li = el("li"); li.appendChild(el("span", "rv-yr2", m.y)); li.appendChild(el("i", "rv-dot")); li.appendChild(el("b", null, m.t)); li.appendChild(el("span", "rv-t-d", m.d)); track.appendChild(li); });
  root.appendChild(track); return { node: root };
}
/* diligence questions: one tab per theme */
function rvQuestions(b) {
  const gs = (b.groups || []).filter(g => g && g.theme && Array.isArray(g.items) && g.items.length); if (gs.length < 2) return null;
  const root = el("div", "rv-qtabs"); let cur = 0;
  const panel = el("div", "rv-qpanel"); panel.setAttribute("role", "tabpanel");
  const tabs = rvTabs(gs.map(g => g.theme + " (" + g.items.length + ")"), i => { cur = i; paint(); }, "Question themes");
  const paint = () => { tabs.mark(cur); panel.textContent = ""; const ol = el("ol", "rd-qs"); ol.start = (gs[cur].items[0] || {}).n || 1; gs[cur].items.forEach(q => ol.appendChild(el("li", null, q.q))); panel.appendChild(ol); };
  root.appendChild(tabs); root.appendChild(panel); paint(); return { node: root };
}
function rvSteps(b) {
  const st = (b.steps || []).filter(s => s && s.t); if (st.length < 3 || st.length > 12) return null;
  const grid = el("ol", "rv-stepgrid");
  st.forEach(s => { const li = el("li"); li.appendChild(el("b", null, s.t)); li.appendChild(el("span", null, s.d)); grid.appendChild(li); });
  return { node: grid };
}
function rvList(b) {
  const it = (b.items || []).map(String).filter(Boolean); if (it.length < 2 || it.length > 16) return null;
  const lead = it.map(x => /^([^:]{2,42}):\s+(.+)$/.exec(x));
  if (lead.every(Boolean) && it.length <= 8) {   /* "Label: detail" lines become small cards, the label as the title */
    const grid = el("div", "rv-cards rv-cards-4");
    lead.forEach(m => { const card = el("article", "rv-card"); const h = el("div", "rv-card-h"); h.appendChild(el("h4", null, m[1])); card.appendChild(h); card.appendChild(el("p", "rv-f-v", m[2])); grid.appendChild(card); });
    return { node: grid };
  }
  if (it.some(x => x.length > 90)) return null;
  const box = el("div", "rv-pills rv-pills-l"); it.forEach(x => box.appendChild(rvPill(x))); return { node: box };
}
function rvText(b) {
  const ps = (b.paras || []).filter(Boolean); if (ps.length < 2) return null;
  const box = el("div", "rv-text"); box.appendChild(el("p", "rv-lead", ps[0]));
  if (b.id === "company") { ps.slice(1).forEach(p => box.appendChild(el("p", "rd-p", p))); return { node: box }; }   /* the plain-words block, with its "what it is not", is read in full */
  const d = el("details", "rv-fold"); d.appendChild(el("summary", null, "Read the rest (" + plural(ps.length - 1, "more paragraph") + ")")); ps.slice(1).forEach(p => d.appendChild(el("p", "rd-p", p))); box.appendChild(d);
  return { node: box };
}
function rvKv(b) {
  const pr = (b.pairs || []).filter(p => Array.isArray(p) && p[0] && p[1] != null && p[1] !== ""); if (pr.length < 3) return null;
  const grid = el("dl", "rv-kvgrid"); pr.forEach(([k, v]) => { const d = el("div"); d.appendChild(el("dt", null, k)); d.appendChild(el("dd", null, String(v))); grid.appendChild(d); }); return { node: grid };
}
/* which visual belongs to which block: by id and kind, and only when the block's data parses */
function rvVisual(b, blocks) {
  const t = b.kind === "table";
  const by = {
    segments: () => t && rvMix(b), geography: () => t && rvGeo(b), customers: () => t && rvConc(b), capacity: () => t && rvCapacity(b, blocks), facilities: () => t && rvCapacity(b, blocks),
    objects: () => t && rvCapex(b), peer_matrix: () => t && rvOverlap(b), products: () => t && rvCardsFrom(b, { pills: true, fold: 2, tag: true }), technologies: () => t && rvCardsFrom(b, { cls: "rv-cards-4" }),
    industry: () => t && rvCardsFrom(b, { cls: "rv-cards-stat" }), certifications: () => t && rvCardsFrom(b, { cls: "rv-cards-cert", tag: false }),
  };
  const byKind = { chain: () => rvChain(b), milestones: () => rvJourney(b), questions: () => rvQuestions(b), steps: () => rvSteps(b), list: () => rvList(b), text: () => rvText(b), kv: () => rvKv(b) };
  try { return (by[b.id] && by[b.id]()) || (byKind[b.kind] && byKind[b.kind]()) || null; } catch (e) { return null; }
}

/* ================================= Financials Side: revenue, EBITDA and PAT with margins ================================= */
function rvFinChart(M) {
  const root = el("section", "rv-fin"); root.setAttribute("aria-label", "Revenue, EBITDA and PAT by year, with margins");
  const P = M.periods, n = P.length;
  const series = [
    { id: "rev", label: "Revenue", v: M.rev, color: RAMP[0] },
    { id: "ebitda", label: "EBITDA", v: M.ebitda, color: RAMP[2], na: M.na.ebitda },
    { id: "pat", label: "PAT", v: M.pat, color: RAMP[4] },
  ].filter(s => !s.na && s.v.some(RM.isN));
  const lines = [
    { id: "em", label: "EBITDA margin", v: M.ebitdaM, color: RAMP[1], dash: "" , na: M.na.ebitdaM },
    { id: "pm", label: "PAT margin", v: M.patM, color: RAMP[3], dash: "5 4" },
  ].filter(s => !s.na && s.v.some(RM.isN));
  if (!series.length || n < 2) return null;
  const hidden = new Set(); let active = n - 1;
  const top = el("div", "rv-fin-top"); top.appendChild(el("h3", "rd-sh", "Revenue, EBITDA and PAT"));
  const lg = el("div", "rv-legend rv-legend-btn"); lg.setAttribute("role", "group"); lg.setAttribute("aria-label", "Show or hide a series");
  const read = el("p", "rv-read"); read.setAttribute("aria-live", "polite");
  const host = el("div", "rv-fin-svg");
  top.appendChild(lg); root.appendChild(top); root.appendChild(read); root.appendChild(host);
  root.appendChild(el("p", "rd-foot", "Bars are in ₹ Cr, lines are per cent of revenue from operations, on separate scales. Pick a year or tab to it to read its values; use the buttons above to hide a series."));
  const text = i => P[i] + ": " + series.filter(s => !hidden.has(s.id)).map(s => s.label + " ₹ " + rdCell("cr", s.v[i]) + " Cr").concat(lines.filter(s => !hidden.has(s.id)).map(s => s.label + " " + rdCell("pct", s.v[i]))).join(" · ");
  const setRead = () => { read.textContent = text(active); };
  [...series, ...lines].forEach(s => { const b = el("button", "rv-lgb"); b.type = "button"; b.setAttribute("aria-pressed", "true"); const sw = el("i"); sw.style.background = s.color; if (s.dash) sw.className = "is-dash"; b.appendChild(sw); b.appendChild(document.createTextNode(s.label));
    b.addEventListener("click", () => { if (hidden.has(s.id)) hidden.delete(s.id); else hidden.add(s.id); b.setAttribute("aria-pressed", String(!hidden.has(s.id))); draw(lastW); setRead(); }); lg.appendChild(b); });
  let lastW = 0;
  function draw(W) {
    lastW = W; host.textContent = "";
    const compact = W < 520, padL = compact ? 40 : 52, padR = 10, padT = 24, hA = compact ? 170 : 210, gap = 44, hB = lines.length ? (compact ? 96 : 120) : 0, padB = 26, H = padT + hA + (hB ? gap + hB : 0) + padB;
    const svg = rvSv("svg", { viewBox: "0 0 " + W + " " + H, width: String(W), height: String(H), class: "rv-fin-chart", role: "group", "aria-label": "Revenue, EBITDA and PAT, with EBITDA and PAT margins, " + P.join(", ") });
    const vis = series.filter(s => !hidden.has(s.id)), all = vis.flatMap(s => s.v).filter(RM.isN);
    const tk = RV.ticks(all.length ? Math.min(...all) : 0, all.length ? Math.max(...all) : 1, 4);
    const x0 = padL, x1 = W - padR, bw = (x1 - x0) / n;
    const yA = v => padT + hA * (1 - (v - tk.min) / (tk.max - tk.min));
    tk.ticks.forEach(t => { svg.appendChild(rvSv("line", { x1: x0, x2: x1, y1: yA(t).toFixed(1), y2: yA(t).toFixed(1), class: t === 0 ? "rv-axis" : "rv-grid" })); svg.appendChild(rvSv("text", { x: x0 - 6, y: (yA(t) + 3.5).toFixed(1), "text-anchor": "end", class: "rv-tick" }, rdN(t, t % 1 ? 1 : 0))); });
    const groupW = Math.min(bw * 0.72, 30 * vis.length + 6 * (vis.length - 1)), barW = vis.length ? Math.max(6, (groupW - 4 * (vis.length - 1)) / vis.length) : 0;
    const bands = [];
    P.forEach((p, i) => {
      const cx = x0 + bw * (i + 0.5), left = cx - (barW * vis.length + 4 * (vis.length - 1)) / 2;
      const band = rvSv("rect", { x: (x0 + bw * i).toFixed(1), y: padT - 4, width: bw.toFixed(1), height: H - padT - padB + 8, class: "rv-band" + (i === active ? " is-on" : ""), tabindex: "0", role: "img", "aria-label": text(i) });
      bands.push(band); svg.appendChild(band);
      vis.forEach((s, j) => { const v = s.v[i]; if (!RM.isN(v)) return; const y0 = yA(0), y = yA(v), r = rvSv("rect", { x: (left + j * (barW + 4)).toFixed(1), y: Math.min(y, y0).toFixed(1), width: barW.toFixed(1), height: Math.max(1, Math.abs(y0 - y)).toFixed(1), rx: "2", fill: s.color, class: "rv-bar" }); r.appendChild(rvSv("title", {}, P[i] + " " + s.label + ": ₹ " + rdCell("cr", v) + " Cr")); svg.appendChild(r); });
      svg.appendChild(rvSv("text", { x: cx.toFixed(1), y: H - 6, "text-anchor": "middle", class: "rv-tick rv-xt" }, p));
    });
    const lv = lines.filter(s => !hidden.has(s.id));
    if (lv.length) {
      const y0 = padT + hA + gap, mv = lv.flatMap(s => s.v).filter(RM.isN), tm = RV.ticks(mv.length ? Math.min(...mv) : 0, mv.length ? Math.max(...mv) : 1, 3);
      const yB = v => y0 + hB * (1 - (v - tm.min) / (tm.max - tm.min));
      tm.ticks.forEach(t => { svg.appendChild(rvSv("line", { x1: x0, x2: x1, y1: yB(t).toFixed(1), y2: yB(t).toFixed(1), class: t === 0 ? "rv-axis" : "rv-grid" })); svg.appendChild(rvSv("text", { x: x0 - 6, y: (yB(t) + 3.5).toFixed(1), "text-anchor": "end", class: "rv-tick" }, rdN(t, t % 1 ? 1 : 0) + "%")); });
      lv.forEach(s => { const pts = P.map((_, i) => [x0 + bw * (i + 0.5), s.v[i]]).filter(p => RM.isN(p[1]));
        if (pts.length > 1) svg.appendChild(rvSv("path", { d: "M" + pts.map(p => p[0].toFixed(1) + " " + yB(p[1]).toFixed(1)).join(" L"), fill: "none", stroke: s.color, "stroke-width": "2", "stroke-dasharray": s.dash || "none", "stroke-linejoin": "round", class: "rv-line" }));
        pts.forEach(p => { svg.appendChild(rvSv("circle", { cx: p[0].toFixed(1), cy: yB(p[1]).toFixed(1), r: "4", fill: s.color, stroke: "#fff", "stroke-width": "2" })); }); });
    }
    svg.appendChild(rvSv("text", { x: x0, y: padT - 10, class: "rv-axcap" }, "₹ Cr"));
    if (lv.length) svg.appendChild(rvSv("text", { x: x0, y: padT + hA + gap - 10, class: "rv-axcap" }, "% of revenue from operations"));
    const on = i => { active = i; bands.forEach((b2, j) => b2.classList.toggle("is-on", j === i)); setRead(); };
    bands.forEach((b2, i) => { b2.addEventListener("mouseenter", () => on(i)); b2.addEventListener("focus", () => on(i)); b2.addEventListener("click", () => on(i)); });
    host.appendChild(svg);
  }
  setRead();
  const ro = new ResizeObserver(es => { if (!root.isConnected) { ro.disconnect(); return; } const w = Math.round(es[0].contentRect.width); if (w > 120 && Math.abs(w - lastW) >= 6) draw(w); });
  ro.observe(host);
  return root;
}

/* peers drawn as bars: the company first, then the stored and live peers, for the figures that exist */
function rvPeerBars(c, subj, peers) {
  const metrics = [["ebitda_pct", "EBITDA margin", "pct"], ["roce_pct", "ROCE", "pct"], ["revenue", "Revenue (₹ Cr)", "cr"]];
  const root = el("div", "rv-peerbars"); let any = false;
  const wrap = el("div", "rv-grid3");
  for (const [k, title, kind] of metrics) {
    const rows = [{ name: c.name, v: subj.fig[k], me: true }].concat(peers.map(p => ({ name: p.name, v: p[k], me: false }))).filter(r => RM.isN(r.v));
    if (rows.length < 2) continue; any = true;
    const max = Math.max(1e-9, ...rows.map(r => Math.abs(r.v))), box = el("div", "rv-pb"); box.appendChild(el("h4", null, title));
    rows.sort((a, b2) => b2.v - a.v).forEach(r => { const row = el("div", "rv-pb-r" + (r.me ? " is-me" : "")); row.appendChild(el("span", "rv-pb-n", r.name)); const tr = rvTrack(Math.abs(r.v) / max * 100, r.v < 0 ? "rv-neg" : "rv-f"); row.appendChild(tr); row.appendChild(el("span", "rv-pb-v", kind === "pct" ? rvPc(r.v) : rvCr(r.v))); box.appendChild(row); });
    wrap.appendChild(box);
  }
  if (!any) return null;
  root.appendChild(el("h3", "rd-sh", "Peers at a glance")); root.appendChild(wrap);
  root.appendChild(el("p", "rd-foot", "Bars show the figures stored or live for the company and each listed peer; a peer without a figure is left out of that bar chart. The company is shaded."));
  return root;
}
