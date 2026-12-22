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
    const L = M.last, p = M.periods[L] || "", fyOf = a => a.filter((_, i) => !M.part[i]), fyP = M.periods.filter((_, i) => !M.part[i]);
    strip.appendChild(mcap != null ? rvTile("Market cap (₹ Cr)", rdN(mcap, 2), c.listed.ltp ? "Last price ₹ " + FMT.r(Number(c.listed.ltp)) : "From the stored quote")
      : rvTile("Issue size (₹ Cr)", iss ? rdN(iss.cr, 2) : "–", iss ? iss.basis : "Not yet stated"));
    strip.appendChild(rvTile("Revenue (₹ Cr)", rdCell("cr", M.rev[L]), p + (RM.isN(M.revYoy[L]) ? " · " + (M.revYoy[L] > 0 ? "+" : "") + FMT.pct(M.revYoy[L]) + " y/y" : ""), rvSpark(fyOf(M.rev), "Revenue, " + fyP.join(" to "))));
    strip.appendChild(rvTile("EBITDA margin", M.na.ebitdaM ? "n.a." : rdCell("pct", M.ebitdaM[L]), M.na.ebitda ? "Not applicable" : "EBITDA ₹ " + rdCell("cr", M.ebitda[L]) + " Cr · " + p, M.na.ebitdaM ? null : rvSpark(fyOf(M.ebitdaM), "EBITDA margin, " + fyP.join(" to "))));
    strip.appendChild(rvTile("PAT (₹ Cr)", rdCell("cr", M.pat[L]), "ROE " + rdCell("pct", M.roe[L]) + " · margin " + rdCell("pct", M.patM[L]), rvSpark(fyOf(M.pat), "Profit after tax, " + fyP.join(" to "))));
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
  if (c.dossier_tier === "LISTED_COVERAGE") h.appendChild(el("p", "rd-srcline", c.annual && c.annual.merged ? "Built on demand from stored exchange, quarterly and annual data, with the business sections read from the " + c.annual.merged.fy + " annual report. Nothing else about this company is stored in the Research Desk." : "Built on demand from stored exchange, quarterly and annual data. Nothing about this company is stored in the Research Desk."));
  else if (c.preview) h.appendChild(el("p", "rd-srcline", "Filing-linked preview built from the live Filings record. The research dossier has not been written yet."));
  else if (s.label) h.appendChild(el("p", "rd-srcline", "Source: " + s.label + (c.updated_at ? " · updated " + fmt(String(c.updated_at).slice(0, 10)) : "")));
  if (c.stage !== "LISTED") h.appendChild(rvVerify(fil, c));
  const tiles = rvHeroTiles(c, fil, M); if (tiles) h.appendChild(tiles);
  const pic = el("span", "rh-pic"); pic.appendChild(rvIc(rvSectorName([c.sector, c.industry, c.name].filter(Boolean).join(" ")))); h.appendChild(pic);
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
/* ---- point-wise text: a paragraph is read as points, one fact each; the lead point stands out and the rest sit in a short list ---- */
const RV_ABBR = /^(?:rs|no|nos|pvt|ltd|mr|mrs|ms|dr|co|inc|vs|approx|incl|etc|sr|jr|st|fy|ca|cs|m\/s|e\.g|i\.e|viz|ref|dt|est|govt|corp)\.$/i;
function rvSentences(text) {
  const words = String(text == null ? "" : text).replace(/\s+/g, " ").trim().split(" ").filter(Boolean), out = [];
  let cur = "";
  words.forEach((w, i) => {
    cur = cur ? cur + " " + w : w;
    const end = /[.!?]["')\]”’]*$/.test(w) && !RV_ABBR.test(w) && !/^\(?\d+\.$/.test(w) && !/^[A-Z]\.$/.test(w), next = words[i + 1];
    if (end && (next === undefined || /^["'“‘(\[]?[A-Z0-9₹]/.test(next))) { out.push(cur); cur = ""; }
  });
  if (cur) out.push(cur);
  const joined = [];
  for (const x of out) { if (joined.length && x.length < 24) joined[joined.length - 1] += " " + x; else joined.push(x); }   /* a stub such as "See page 4." stays with the point before it */
  return joined;
}
const rvBullets = pts => { const ul = el("ul", "rv-points"); pts.forEach(x => ul.appendChild(el("li", null, x))); return ul; };
function rvText(b) {
  const pts = (b.paras || []).filter(Boolean).flatMap(rvSentences); if (pts.length < 2) return null;
  const box = el("div", "rv-text"); box.appendChild(el("p", "rv-lead", pts[0]));
  const rest = pts.slice(1), show = b.id === "company" ? rest : rest.slice(0, 5), more = b.id === "company" ? [] : rest.slice(5);   /* the plain-words block, with its "what it is not", is read in full */
  box.appendChild(rvBullets(show));
  if (more.length) { const d = el("details", "rv-fold"); d.appendChild(el("summary", null, "Read the rest (" + plural(more.length, "more point") + ")")); d.appendChild(rvBullets(more)); box.appendChild(d); }
  return { node: box };
}
/* ---- the glossary: only terms this company's own document uses, as small white cards that can be filtered by what kind of term they are ---- */
function rvTerms(b) {
  const it = (b.items || []).filter(x => x && typeof x.t === "string" && typeof x.d === "string" && x.t && x.d); if (it.length < 3) return null;
  const sorted = it.slice().sort((a, c) => a.t.localeCompare(c.t, "en", { sensitivity: "base" })), kinds = [...new Set(sorted.map(x => x.k || "Other"))];
  const box = el("div", "rv-terms"), grid = el("div", "rv-termgrid"), cards = [];
  sorted.forEach(x => {
    const card = el("article", "rv-term"), h = el("div", "rv-term-h"); h.appendChild(el("h4", null, x.t)); h.appendChild(el("span", "rv-pill is-soft", x.k || "Other"));
    card.appendChild(h); card.appendChild(el("p", "rv-term-d", x.d)); card.dataset.k = x.k || "Other"; cards.push(card); grid.appendChild(card);
  });
  if (kinds.length > 1) {
    const bar = el("div", "rv-gl-bar"); bar.setAttribute("role", "group"); bar.setAttribute("aria-label", "Show terms of one kind");
    const set = k => { cards.forEach(c => { c.hidden = k !== "" && c.dataset.k !== k; }); for (const bt of bar.children) bt.setAttribute("aria-pressed", String(bt.dataset.k === k)); };
    [["", "All " + sorted.length], ...kinds.map(k => [k, k + " " + sorted.filter(x => (x.k || "Other") === k).length])].forEach(([k, label]) => {
      const bt = el("button", "rv-gl-f", label); bt.type = "button"; bt.dataset.k = k; bt.setAttribute("aria-pressed", String(k === "")); bt.addEventListener("click", () => set(k)); bar.appendChild(bt);
    });
    box.appendChild(bar);
  }
  box.appendChild(grid); return { node: box };
}
/* ---- arrows for the research tables: the change from the previous period, worked out here from the figures printed in the table ---- */
const rvYear = h => {
  const m = /^(?:(?:FY|F\.Y\.|Mar(?:ch)?)\s*['’]?\s*((?:20)?\d{2})(?:\s*[-–/]\s*((?:20)?\d{2}))?|((?:19|20)\d{2})(?:\s*[-–/]\s*(\d{2,4}))?)$/i.exec(String(h == null ? "" : h).trim());
  if (!m) return null;
  const y = m[2] || m[1] || m[4] || m[3], n = parseInt(y, 10); return y.length === 2 ? 2000 + n : n;
};
function rvNum(s) {
  const t = String(s == null ? "" : s).trim().replace(/[−–]/g, "-");
  const m = /^(\()?\s*(-)?\s*(?:₹|Rs\.?)?\s*(\d[\d,]*(?:\.\d+)?)\s*(%|x|[a-z]{1,8})?\s*(\))?$/i.exec(t); if (!m) return null;
  const v = parseFloat(m[3].replace(/,/g, "")); return isFinite(v) ? { v: m[1] || m[2] ? -v : v, u: (m[4] || "").toLowerCase().replace("crore", "cr") } : null;
}
function rvChip(v, unit, title) {
  const up = v > 0.05, down = v < -0.05, s = el("span", "rv-delta rv-chip-t " + (up ? "is-up" : down ? "is-down" : "is-flat"));
  s.appendChild(el("i", null, up ? "▲" : down ? "▼" : "▬")); s.appendChild(document.createTextNode(" " + (up ? "+" : "") + rdN(v, 1) + (unit === "pp" ? " pp" : "%"))); if (title) s.title = title; return s;
}
/* returns how many arrows were drawn: on the latest period of a row that has two periods side by side, and in every column headed growth, change or CAGR */
function rvTrends(tb, head, rows) {
  const per = head.map((h, i) => [i, rvYear(h)]).filter(x => x[1] != null && RM.periodInfo(String(head[x[0]]).trim(), RS.asOf).kind !== "part").sort((a, c) => a[1] - c[1]), chg = head.map((h, i) => (i > 0 && /growth|cagr|change|y-?o-?y|variation/i.test(String(h)) ? i : -1)).filter(i => i > 0);
  let n = 0; if (per.length < 2 && !chg.length) return 0;
  rows.forEach((r, ri) => {
    const tr = tb.children[ri]; if (!tr || !Array.isArray(r.cells) || r.cells.some(c => c instanceof Node)) return;
    if (per.length >= 2) {
      const pi = per[per.length - 2][0], li = per[per.length - 1][0], a = rvNum(r.cells[pi]), c = rvNum(r.cells[li]), td = tr.children[li];
      if (a && c && a.u === c.u && td && Math.abs(li - pi) === 1) {
        const chip = a.u === "%" ? rvChip(c.v - a.v, "pp", "Change from " + head[pi]) : a.v > 0 ? rvChip((c.v / a.v - 1) * 100, "%", "Change from " + head[pi]) : null;
        if (chip) { td.appendChild(document.createTextNode(" ")); td.appendChild(chip); n++; }
      }
    }
    chg.forEach(ci => { const x = rvNum(r.cells[ci]), td = tr.children[ci]; if (x && x.u === "%" && td) { td.textContent = ""; td.appendChild(rvChip(x.v, "%")); n++; } });
  });
  return n;
}
/* ---- pictures copied from the offer document: shown as printed, never described; a click opens one larger ---- */
function rvZoom(src, cap) {
  const back = el("div", "rv-zoom"); back.setAttribute("role", "dialog"); back.setAttribute("aria-modal", "true"); back.setAttribute("aria-label", cap || "Picture");
  const keep = document.activeElement, fig = el("figure", "rv-zoom-f"), img = el("img"); img.src = src; img.alt = cap || "";
  const x = el("button", "rv-zoom-x", "Close"); x.type = "button";
  const close = () => { document.removeEventListener("keydown", onKey, true); back.remove(); if (keep && keep.focus) keep.focus(); };
  const onKey = e => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  back.addEventListener("click", e => { if (e.target !== img) close(); }); x.addEventListener("click", close); document.addEventListener("keydown", onKey, true);
  fig.appendChild(img); if (cap) fig.appendChild(el("figcaption", null, cap)); fig.appendChild(x); back.appendChild(fig); document.body.appendChild(back); x.focus();
}
function rvPictures(pics) {
  const sec = el("section", "rd-block rv-gal"); sec.id = "rb-pictures";
  const h = el("div", "rd-bh"); h.appendChild(el("h3", null, "Pictures from the offer document")); sec.appendChild(h);
  sec.appendChild(el("p", "rd-intro", "Photographs printed in the business and history pages of the offer document, copied as printed. They are not described or checked here, and a picture may show names or marks of other companies."));
  const grid = el("div", "rv-gal-grid");
  pics.forEach(p => {
    const src = "data:image/jpeg;base64," + p.b64, cap = p.caption || "Offer document, page " + p.page, f = el("figure", "rv-gal-fig"), bt = el("button", "rv-gal-btn"); bt.type = "button"; bt.setAttribute("aria-label", "Enlarge: " + cap);
    const img = el("img"); img.src = src; img.alt = cap; img.width = p.width; img.height = p.height; img.loading = "lazy"; bt.appendChild(img); bt.addEventListener("click", () => rvZoom(src, cap));
    f.appendChild(bt); f.appendChild(el("figcaption", null, cap)); grid.appendChild(f);
  });
  sec.appendChild(grid); return sec;
}
function rvKv(b) {
  const pr = (b.pairs || []).filter(p => Array.isArray(p) && p[0] && p[1] != null && p[1] !== ""); if (pr.length < 3) return null;
  const grid = el("dl", "rv-kvgrid"); pr.forEach(([k, v]) => { const d = el("div"); d.appendChild(el("dt", null, k)); d.appendChild(el("dd", null, String(v))); grid.appendChild(d); }); return { node: grid };
}
/* ---- catalysts: two columns side by side. What could help sits on the left in deep green, what could hurt on the right in cream with a green outline; each entry carries its date, its size
   in crore when the document gives one, and where it comes from. The arrow and the heading say which side a column is, so colour is never the only cue. ---- */
function rvCatalysts(b, o) {
  o = o || {};
  const clean = rows => (Array.isArray(rows) ? rows : []).filter(r => r && typeof r.event === "string" && r.event.trim()).slice(0, 6);
  const pos = clean(b.pos), neg = clean(b.neg);
  if (pos.length + neg.length < 2) return null;
  const root = el("section", "rv-cat"); root.id = "rb-catalysts"; root.setAttribute("aria-label", "Catalysts");
  const head = el("div", "rv-cat-head"); head.appendChild(el("h3", null, "Catalysts"));
  head.appendChild(el("p", null, b.listed
    ? "Sorted by the type of event in the exchange announcements and deals stored for this company: orders, acquisitions and payouts on the left; resignations, regulatory orders, deviation statements and sales on the right. A listing here is not a view on the company."
    : b.derived
    ? "Drawn from the objects of the offer, the plans, the risk register and the litigation table already read for this company. The dated events are still being read from the offer document and will replace these."
    : "Events the offer document states, with the date and the amount it gives. An event the document does not date shows Not dated."));
  if (b.tag && !b.derived) head.appendChild(rdTag(b.tag));
  const none = b.listed ? "None in the stored announcements and deals." : "The document states none.";
  root.appendChild(head);
  const grid = el("div", "rv-cat-grid");
  const col = (rows, cls, title, glyph, none) => {
    const c = el("section", "rv-cat-col " + cls); c.setAttribute("aria-label", title);
    const h = el("h4"); h.appendChild(el("span", "rv-cat-glyph", glyph)); h.lastChild.setAttribute("aria-hidden", "true"); h.appendChild(document.createTextNode(title)); h.appendChild(el("span", "rv-cat-n", String(rows.length))); c.appendChild(h);
    if (!rows.length) { c.appendChild(el("p", "rv-cat-none", none)); return c; }
    const ol = el("ol", "rv-cat-list");
    for (const r of rows) {
      const li = el("li", "rv-cat-item"), top = el("div", "rv-cat-top");
      top.appendChild(el("span", "rv-cat-when", String(r.when || "Not dated").slice(0, 40)));
      const sz = RM.isN(r.cr) && r.cr > 0 ? rdMoney(r.cr) : null;
      if (sz) top.appendChild(el("span", "rv-cat-size", sz));
      li.appendChild(top); li.appendChild(el("p", "rv-cat-ev", r.event));
      if (r.source) li.appendChild(el("span", "rv-cat-src", "Source: " + r.source));
      ol.appendChild(li);
    }
    c.appendChild(ol); return c;
  };
  grid.appendChild(col(pos, "rv-cat-pos", "Positive catalysts", "▲", none));
  grid.appendChild(col(neg, "rv-cat-neg", "Negative catalysts", "▼", none));
  root.appendChild(grid);
  const rt = [["Why it is this way", b.why], ["What it means", b.sowhat], ["What would settle it", b.verify]].filter(x => x[1]);
  if (rt.length) { const box = el("div", "rd-read"); box.setAttribute("role", "note"); rt.forEach(([k, v]) => { const row = el("p", "rd-read-row"); row.appendChild(el("b", null, k)); row.appendChild(el("span", null, v)); box.appendChild(row); }); root.appendChild(box); }
  return { node: root, keepTable: true };
}
/* which visual belongs to which block: by id and kind, and only when the block's data parses */
function rvVisual(b, blocks) {
  const t = b.kind === "table";
  const by = {
    segments: () => t && rvMix(b), geography: () => t && rvGeo(b), customers: () => t && rvConc(b), capacity: () => t && rvCapacity(b, blocks), facilities: () => t && rvCapacity(b, blocks),
    objects: () => (b.kind === "offer" ? rvOffer(b) : t && rvCapex(b)), peer_matrix: () => t && rvOverlap(b), products: () => t && rvCardsFrom(b, { pills: true, fold: 2, tag: true }), technologies: () => t && rvCardsFrom(b, { cls: "rv-cards-4" }),
    industry: () => t && rvCardsFrom(b, { cls: "rv-cards-stat" }), certifications: () => t && rvCardsFrom(b, { cls: "rv-cards-cert", tag: false }),
  };
  const byKind = { catalysts: () => rvCatalysts(b), chain: () => rvChain(b), milestones: () => rvJourney(b), questions: () => rvQuestions(b), steps: () => rvSteps(b), list: () => rvList(b), text: () => rvText(b), kv: () => rvKv(b), offer: () => rvOffer(b), terms: () => rvTerms(b) };
  try { return (by[b.id] && by[b.id]()) || (byKind[b.kind] && byKind[b.kind]()) || null; } catch (e) { return null; }
}

/* ---- icons: one small outline set, drawn with SVG calls (never parsed from markup); aria-hidden because the words beside them carry the meaning ---- */
const RV_IC = {
  rupee: ["M5 4h10", "M5 8h10", "M8 4c4 0 5 2 5 3.5S12 11 8 11H5l7 6"],
  fresh: ["M10 17V8", "M10 8c0-3 2-5 6-5 0 4-2 6-6 5", "M10 11c0-2-1.5-3.5-5-3.5 0 3 1.5 4.5 5 3.5"],
  people: ["M7.5 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6", "M2.5 17c0-3 2.2-5 5-5s5 2 5 5", "M13.5 8.5a2.2 2.2 0 1 0 0-4.4", "M14.5 12.2c1.7.4 3 2 3 4.8"],
  capex: ["M3 17V8l5 3V8l5 3V4h4v13z", "M3 17h14"],
  working_capital: ["M4 5c0-1.1 2.7-2 6-2s6 .9 6 2-2.7 2-6 2-6-.9-6-2", "M4 5v4c0 1.1 2.7 2 6 2s6-.9 6-2V5", "M4 9v4c0 1.1 2.7 2 6 2s6-.9 6-2V9"],
  debt: ["M10 3v10", "M6 9l4 4 4-4", "M4 17h12"],
  acquisition: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 6.5v7", "M6.5 10h7"],
  marketing: ["M3 8v4l9 4V4z", "M12 7.2c2 0 3 1.4 3 2.8s-1 2.8-3 2.8", "M5 12l1 4"],
  general: ["M3 7h14v9H3z", "M7 7V5h6v2", "M3 11h14"],
  expenses: ["M5 3h10v14l-2-1.5-2 1.5-2-1.5L5 17z", "M8 7h4", "M8 10h4"],
  other: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 7v3.5", "M10 13v.01"],
  terms: ["M5 3h7l3 3v11H5z", "M12 3v3h3", "M8 10h4", "M8 13h4"],
  percent: ["M5 15L15 5", "M6.5 8a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3", "M13.5 15a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3"],
  info: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 9v4.5", "M10 6.6v.01"],
  chart: ["M3 17h14", "M5 17V11", "M9 17V6", "M13 17V9"],
  balance: ["M10 3v14", "M4 6h12", "M4 6l-2 5h4z", "M16 6l-2 5h4z", "M7 17h6"],
  cash: ["M2.5 6h15v8h-15z", "M10 12.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4", "M5 9v2", "M15 9v2"],
  target: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6", "M10 10v.01"],
  download: ["M10 3v9", "M6.5 8.5L10 12l3.5-3.5", "M4 16h12"],
  doc: ["M5 3h7l3 3v11H5z", "M12 3v3h3"],
  clock: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 6v4.2l2.8 1.8"],
  check: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M6.8 10.2l2.2 2.2 4.2-4.6"],
  dissect: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 3v14", "M10 10h7"],
  gear: ["M10 14.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9", "M10 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4", "M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M15.3 4.7l-1.4 1.4M6.1 13.9l-1.4 1.4"],
  flask: ["M8 3h4", "M9 3v5l-4.5 7.5A1 1 0 0 0 5.4 17h9.2a1 1 0 0 0 .9-1.5L11 8V3", "M6.5 13h7"],
  health: ["M10 17a7 7 0 1 0 0-14 7 7 0 0 0 0 14", "M10 6.5v7", "M6.5 10h7"],
  thread: ["M3 6c2-2 4-2 7 0s5 2 7 0", "M3 10c2-2 4-2 7 0s5 2 7 0", "M3 14c2-2 4-2 7 0s5 2 7 0"],
  car: ["M3 12l1.5-4.5h11L17 12", "M2.5 12h15v3h-15z", "M5.5 17v-2M14.5 17v-2"],
  bolt: ["M11 2.5L4.5 11H10l-1 6.5L15.5 9H10z"],
  chip: ["M6 6h8v8H6z", "M8 3v3M12 3v3M8 14v3M12 14v3M3 8h3M3 12h3M14 8h3M14 12h3"],
  bank: ["M3 8l7-4 7 4", "M4.5 8v6M8 8v6M12 8v6M15.5 8v6", "M3 16h14"],
  leaf: ["M4 16c0-7 4-11 12-12 0 8-4 12-11 12", "M4 16c2-4 5-7 8-8"],
  truck: ["M2.5 6h9v8h-9z", "M11.5 9h3.5l2 2.5V14h-5.5", "M6 16a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3", "M14 16a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3"],
  bag: ["M4 7h12l-1 10H5z", "M7.5 7V5.5a2.5 2.5 0 0 1 5 0V7"],
  build: ["M4 17V4h7v13", "M11 9h5v8", "M6.5 7h2M6.5 10h2M6.5 13h2M13 12h1.5", "M3 17h14"],
};
/* a sector picture, drawn from the sector's own words; no photo is fetched and nothing is guessed beyond the sector name */
const RV_SECTOR = [[/pharma|drug|health|medic|hospital|diagnos|biotech/i, "health"], [/chemical|agro|fertili|pesticide|dye|pigment|paint/i, "flask"], [/textile|apparel|garment|yarn|fabric|fibre|cotton/i, "thread"],
  [/automo|vehicle|tyre|two.?wheel|\bauto\b/i, "car"], [/power|energy|solar|renewable|electric|battery|cable|transformer/i, "bolt"], [/software|\bit\b|digital|technolog|data|semiconductor|electronic/i, "chip"],
  [/bank|nbfc|financ|insur|lending|broking|asset manage/i, "bank"], [/food|beverage|fmcg|agri|dairy|snack|rice|sugar|edible/i, "leaf"], [/logistic|transport|shipping|aviation|port\b|warehouse/i, "truck"],
  [/retail|consumer|commerce|jewel|fashion|brand/i, "bag"], [/real estate|construction|infrastructure|cement|housing|building|steel|metal|mining/i, "build"], [/engineer|machin|industrial|equipment|manufactur|forging|casting|defen|explosive|capital goods/i, "gear"]];
const rvSectorName = txt => { const t = String(txt || ""); for (const [re, n] of RV_SECTOR) if (re.test(t)) return n; return "capex"; };
function rvIc(name, cls) {
  const s = rvSv("svg", { viewBox: "0 0 20 20", width: "18", height: "18", "aria-hidden": "true", focusable: "false", class: "rv-ic" + (cls ? " " + cls : "") });
  for (const d of RV_IC[name] || RV_IC.other) s.appendChild(rvSv("path", { d, fill: "none", stroke: "currentColor", "stroke-width": "1.5", "stroke-linecap": "round", "stroke-linejoin": "round" }));
  return s;
}
/* a change arrow that never relies on colour alone: the triangle points the way and the figure is signed */
function rvDelta(pct, label) {
  if (!RM.isN(pct)) return null;
  const up = pct > 0.05, down = pct < -0.05, s = el("span", "rv-delta " + (up ? "is-up" : down ? "is-down" : "is-flat"));
  s.appendChild(el("i", null, up ? "▲" : down ? "▼" : "▬")); s.appendChild(document.createTextNode(" " + (up ? "+" : "") + rdN(pct, 1) + "%" + (label ? " " + label : "")));
  return s;
}

/* ---- Objects of the offer: what the money raised is for, who is selling and on what terms (block kind "offer") ---- */
const RV_USE_COL = { capex: 0, working_capital: 2, debt: 3, acquisition: 4, marketing: 5, general: 6, expenses: 1, other: 6 };
const RV_USE_NAME = { capex: "Capital expenditure", working_capital: "Working capital", debt: "Repayment of borrowings", acquisition: "Acquisition or investment", marketing: "Marketing and brand building", general: "General corporate purposes", expenses: "Offer expenses", other: "Other" };
/* the statements the checklist makes, in plain words; the figures come from RM.offerRecon, which only compares what the document printed */
function rvCheckText(c) {
  const cr = x => "₹ " + rvCr(x) + " Cr", d = c.data || {};
  if (c.id === "split") return c.ok ? "The fresh issue (" + cr(d.fresh) + ") and the offer for sale (" + cr(d.ofs) + ") add up to the total offer (" + cr(d.total) + ")." : d.implied != null ? "The total offer is " + cr(d.total) + " and the fresh issue " + cr(d.fresh) + "; the other " + cr(d.implied) + " is not itemised as an offer for sale." : "Only part of the split is stated, so the fresh issue and the offer for sale cannot be added to a total.";
  if (c.id === "objects") return d.target == null ? "The fresh issue is not stated, so the objects (" + cr(d.assigned) + " in all) cannot be compared with it." : c.ok ? "The objects listed add up to " + cr(d.assigned) + ", the whole fresh issue." : d.gap < 0 ? "The objects listed add up to " + cr(d.assigned) + ", more than the fresh issue of " + cr(d.target) + "." : cr(d.assigned) + " of the " + cr(d.target) + " fresh issue (" + rvPc(d.assigned / d.target * 100) + ") is matched to objects; " + cr(d.gap) + " (" + rvPc(d.gap / d.target * 100) + ") is not matched to any object read from the document.";
  if (c.id === "gcp") return d.amount != null ? "General corporate purposes are listed at " + cr(d.amount) + (d.ceiling != null ? (c.ok ? ", within the ceiling of " + cr(d.ceiling) + " the document states." : ", above the ceiling of " + cr(d.ceiling) + " the document states.") : ".") : "General corporate purposes are not listed among the objects" + (d.ceiling != null ? "; the limit the document states allows up to " + cr(d.ceiling) + "." : ".");
  if (c.id === "expenses") return d.amount != null ? "Offer expenses are listed at " + cr(d.amount) + "." : "Offer expenses are not listed among the objects.";
  if (c.id === "remain") return d.remain > 0.005 ? "Even if general corporate purposes took their full ceiling, " + cr(d.remain) + " would still be unmatched: it is offer expenses or an object that has not been read." : "The unmatched amount is no more than the ceiling the document states for general corporate purposes.";
  if (c.id === "sellers") return c.ok ? "The selling holders' amounts add up to the offer for sale (" + cr(d.ofs) + ")." : c.ok === false ? "The selling holders' amounts add up to " + cr(d.sum) + " against an offer for sale of " + cr(d.ofs) + "." : "The offer for sale is " + cr(d.ofs) + "; the selling holders' amounts are not itemised.";
  if (c.id === "reservation") return c.ok ? "The reserved portions add up to 100%." : "The reserved portions add up to " + rvPc(d.sum) + ".";
  if (c.id === "schedule") return c.ok ? "Each year-wise schedule adds up to its object's amount." : "The year-wise schedule differs from the amount for: " + (d.names || []).join("; ") + ".";
  return "";
}
function rvOffer(b) {
  const uses = (Array.isArray(b.uses) ? b.uses : []).filter(u => u && u.item && RM.isN(u.cr) && u.cr > 0);
  if (!uses.length) return null;
  const root = el("div", "rv-offer"), rec = RM.offerRecon(b), iss = rec.doubt ? {} : (b.issue || {}), fresh = RM.isN(iss.fresh) ? iss.fresh : null;
  const sum = rec.assigned, base = fresh || sum, head = fresh ? "% of the fresh issue" : "% of the objects listed", hole = rec.gap != null && rec.gap > rec.tol ? rec.gap : 0;
  const sec = (title, icon) => { const h = el("h4", "rv-oh"); h.appendChild(rvIc(icon)); h.appendChild(document.createTextNode(title)); return h; };
  const card = (title, icon, cls) => { const c = el("section", "rv-ocard" + (cls ? " " + cls : "")); c.appendChild(sec(title, icon)); return c; };

  /* 0. an issue size that does not agree with the rest of what was read is held back: the checks would only compare a wrong unit with the objects */
  if (rec.doubt) {
    const n = el("section", "rv-ocard rv-odoubt"); n.setAttribute("role", "status");
    n.appendChild(sec("The issue size is being read again", "info"));
    const why = rec.doubt.why;
    n.appendChild(el("p", null, why === "conflict" ? "The issue size read for this company differs from the one read from the same document elsewhere (₹ " + rvCr(rec.doubt.ref) + " Cr), so the two cannot both be right."
      : why === "size" ? "The issue size read for this company is larger than any offer can be, which points to a unit slip in the earlier read."
      : "The issue size and the objects read for this company differ by more than twenty-five times, which points to a unit slip in the earlier read."));
    n.appendChild(el("p", "rv-sum", "The issue figures and the checks are held back until the document is read again. The objects below are shown as first read: the amounts may carry the same unit slip."));
    root.appendChild(n);
  }

  /* 1. the issue at a glance */
  const tiles = [["Total offer", iss.total, "rupee"], ["Fresh issue", iss.fresh, "fresh"], ["Offer for sale", iss.ofs, "people"]].filter(t => RM.isN(t[1]));
  if (tiles.length) {
    const g = el("div", "rv-itiles");
    for (const [l, v, ic] of tiles) {
      const t = el("div", "rv-itile"), icb = el("span", "rv-itile-ic"); icb.appendChild(rvIc(ic)); t.appendChild(icb);
      t.appendChild(el("span", "rv-itile-l", l)); t.appendChild(el("b", "rv-itile-v", "₹ " + rvCr(v) + " Cr"));
      if (l === "Total offer") t.appendChild(el("small", null, "Fresh issue plus offer for sale"));
      else if (RM.isN(iss.total) && iss.total) t.appendChild(el("small", null, rvPc(v / iss.total * 100) + " of the offer"));
      g.appendChild(t);
    }
    root.appendChild(g);
    if (RM.isN(iss.fresh) && RM.isN(iss.ofs) && iss.fresh + iss.ofs > 0) {
      const tot = iss.fresh + iss.ofs, stack = el("div", "rv-stack rv-stack-s"); stack.setAttribute("role", "img");
      stack.setAttribute("aria-label", "Fresh issue " + rvPc(iss.fresh / tot * 100) + ", offer for sale " + rvPc(iss.ofs / tot * 100));
      [["Fresh issue", iss.fresh, RAMP[0]], ["Offer for sale", iss.ofs, RAMP[3]]].forEach(([n, v, c]) => { const seg = el("span", "rv-seg"); seg.style.width = (v / tot * 100).toFixed(3) + "%"; seg.style.background = c; seg.title = n + ": ₹ " + rvCr(v) + " Cr"; stack.appendChild(seg); });
      root.appendChild(stack);
      const lg = el("div", "rv-legend"); [["Fresh issue: money to the company", RAMP[0]], ["Offer for sale: money to the selling holders", RAMP[3]]].forEach(([n, c]) => { const l = el("span", "rv-lg"), sw = el("i"); sw.style.background = c; l.appendChild(sw); l.appendChild(document.createTextNode(n)); lg.appendChild(l); });
      root.appendChild(lg);
    }
  }

  /* 2. does everything the document says about the issue add up? Only figures the document printed are compared. */
  if (rec.checks.length) {
    const ck = card("Does the issue add up?", "check", "rv-ochk"), bad = rec.checks.filter(c => c.ok === false).length, run = rec.checks.filter(c => c.ok !== null).length;
    const verdict = el("p", "rv-ochk-v " + (bad ? "is-gap" : "is-ok"), bad ? (bad === 1 ? "1 of " + run + " checks does not match the document's figures." : bad + " of " + run + " checks do not match the document's figures.") : run ? "Every check that can be made on the figures read matches." : "Nothing here can be checked against a total.");
    verdict.setAttribute("role", "status"); ck.appendChild(verdict);
    const ul = el("ul", "rv-chk");
    for (const c of rec.checks) {
      const li = el("li", c.ok === true ? "is-ok" : c.ok === false ? "is-gap" : "is-na"), st = el("span", "rv-chk-s");
      const w = c.w || ["Matches", "Does not match", "Not stated"]; st.appendChild(el("i", null, c.ok === true ? "✓" : c.ok === false ? "!" : "–")); st.appendChild(document.createTextNode(c.ok === true ? w[0] : c.ok === false ? w[1] : w[2]));
      li.appendChild(st); const t = el("div", "rv-chk-t"); t.appendChild(el("b", null, c.label)); t.appendChild(el("span", null, rvCheckText(c))); li.appendChild(t); ul.appendChild(li);
    }
    ck.appendChild(ul);
    ck.appendChild(el("p", "rv-sum", "Each line compares figures printed in the offer document with one another. A line that does not match means a figure was not read or the document does not itemise it: check it against the objects section."));
    root.appendChild(ck);
  }

  /* 3. what the money is for: one bar by purpose (with the unmatched part left open), then one row per object */
  root.appendChild(sec(fresh ? "Where the fresh issue goes, ₹ crore" : "What the money is for, ₹ crore", "capex"));
  const byCls = {}; uses.forEach(u => { byCls[u.cls] = (byCls[u.cls] || 0) + u.cr; });
  const cls = Object.keys(byCls).sort((a, c) => byCls[c] - byCls[a]), denom = Math.max(base, sum);
  const stack = el("div", "rv-stack"); stack.setAttribute("role", "img");
  stack.setAttribute("aria-label", cls.map(k => (RV_USE_NAME[k] || k) + " " + rvPc(byCls[k] / denom * 100)).join(", ") + (hole ? ", not matched to an object " + rvPc(hole / denom * 100) : ""));
  cls.forEach(k => { const seg = el("span", "rv-seg"); seg.style.width = (byCls[k] / denom * 100).toFixed(3) + "%"; seg.style.background = RAMP[RV_USE_COL[k] != null ? RV_USE_COL[k] : 6]; seg.title = (RV_USE_NAME[k] || k) + ": ₹ " + rvCr(byCls[k]) + " Cr (" + rvPc(byCls[k] / denom * 100) + ")"; stack.appendChild(seg); });
  if (hole) { const seg = el("span", "rv-seg rv-seg-gap"); seg.style.width = (hole / denom * 100).toFixed(3) + "%"; seg.title = "Not matched to an object: ₹ " + rvCr(hole) + " Cr (" + rvPc(hole / denom * 100) + ")"; stack.appendChild(seg); }
  root.appendChild(stack);
  const lg = el("div", "rv-legend");
  cls.forEach(k => { const l = el("span", "rv-lg"), sw = el("i"); sw.style.background = RAMP[RV_USE_COL[k] != null ? RV_USE_COL[k] : 6]; l.appendChild(sw); l.appendChild(document.createTextNode((RV_USE_NAME[k] || k) + " · ₹ " + rvCr(byCls[k]) + " Cr · " + rvPc(byCls[k] / denom * 100))); lg.appendChild(l); });
  if (hole) { const l = el("span", "rv-lg"), sw = el("i", "rv-gap-sw"); l.appendChild(sw); l.appendChild(document.createTextNode("Not matched to an object · ₹ " + rvCr(hole) + " Cr · " + rvPc(hole / denom * 100))); lg.appendChild(l); }
  root.appendChild(lg);
  const ol = el("ol", "rv-bars rv-uses"), max = Math.max(...uses.map(u => u.cr), hole);
  uses.slice().sort((a, c) => c.cr - a.cr).forEach(u => {
    const li = el("li", "rv-bar-i rv-use"), nm = el("span", "rv-b-n"), top = el("span", "rv-use-top");
    const icb = el("span", "rv-use-ic"); icb.style.color = RAMP[Math.min(RV_USE_COL[u.cls] != null ? RV_USE_COL[u.cls] : 3, 3)]; icb.appendChild(rvIc(RV_IC[u.cls] ? u.cls : "other")); top.appendChild(icb); top.appendChild(el("b", null, u.item)); nm.appendChild(top);
    nm.appendChild(el("small", null, (RV_USE_NAME[u.cls] || "Other") + (u.ceiling ? " · up to this amount" : "")));
    if (RM.isN(u.spent)) nm.appendChild(rvPill("₹ " + rvCr(u.spent) + " Cr already deployed", "is-soft"));
    if (u.note) nm.appendChild(el("small", "rv-use-note", u.note));
    li.appendChild(nm); li.appendChild(rvTrack(u.cr / max * 100, "rv-f"));
    li.appendChild(el("span", "rv-b-v", "₹ " + rvCr(u.cr) + " Cr · " + rvPc(u.cr / denom * 100)));
    ol.appendChild(li);
  });
  if (hole) {
    const li = el("li", "rv-bar-i rv-use rv-use-gap"), nm = el("span", "rv-b-n"), top = el("span", "rv-use-top");
    const icb = el("span", "rv-use-ic"); icb.appendChild(rvIc("info")); top.appendChild(icb); top.appendChild(el("b", null, "Not matched to an object read from the document")); nm.appendChild(top);
    nm.appendChild(el("small", "rv-use-note", "Offer expenses, general corporate purposes or an object that was not read"));
    li.appendChild(nm); li.appendChild(rvTrack(hole / max * 100, "rv-f rv-f-gap")); li.appendChild(el("span", "rv-b-v", "₹ " + rvCr(hole) + " Cr · " + rvPc(hole / denom * 100))); ol.appendChild(li);
  }
  root.appendChild(ol);
  root.appendChild(el("p", "rv-sum", "Percentages are " + head + (fresh ? " (₹ " + rvCr(fresh) + " Cr)" : "") + ". The objects read add to ₹ " + rvCr(sum) + " Cr" + (hole ? "; the other ₹ " + rvCr(hole) + " Cr is shown open." : ".")));

  /* 4. year-wise deployment, only where the document gives a schedule */
  const sch = uses.filter(u => Array.isArray(u.fy) && u.fy.length), yrs = [...new Set(sch.flatMap(u => u.fy.map(x => x[0])))].sort();
  if (sch.length && yrs.length) {
    root.appendChild(sec("Year-wise deployment, ₹ crore", "clock"));
    const rows = sch.map(u => { const m = new Map(u.fy), tot = u.fy.reduce((a, x) => a + x[1], 0); return { cells: [u.item, ...yrs.map(y => (m.has(y) ? rvCr(m.get(y)) : "–")), rvCr(tot)] }; });
    if (sch.length > 1) rows.push({ cls: "rd-sumrow", cells: ["Total scheduled", ...yrs.map(y => rvCr(sch.reduce((a, u) => a + ((u.fy.find(x => x[0] === y) || [0, 0])[1]), 0))), rvCr(sch.reduce((a, u) => a + u.fy.reduce((q, x) => q + x[1], 0), 0))] });
    root.appendChild(rdTable(["Object", ...yrs, "Scheduled"], rows, { num: yrs.map((_, i) => i + 1).concat([yrs.length + 1]), cap: "Year-wise deployment of the offer proceeds in rupees crore" }));
  }

  /* 5. three small cards side by side: who is selling, how the offer is reserved, the issue terms */
  const side = el("div", "rv-oside");
  if (Array.isArray(b.sellers) && b.sellers.length) {
    const c = card("Who is selling", "people"), ul = el("ul", "rv-sellers");
    b.sellers.forEach(x => { const li = el("li"); li.appendChild(el("b", null, x.name)); li.appendChild(rvPill(x.kind || "Other", "is-soft")); li.appendChild(el("span", "rv-b-v", RM.isN(x.cr) ? "₹ " + rvCr(x.cr) + " Cr" : "amount not itemised")); ul.appendChild(li); });
    c.appendChild(ul); side.appendChild(c);
  }
  if (Array.isArray(b.reservation) && b.reservation.length) {
    const c = card("How the offer is reserved", "percent"), rs = el("ul", "rv-bars rv-resv");
    b.reservation.forEach(x => { const li = el("li", "rv-bar-i"); li.appendChild(el("span", "rv-b-n", x.category)); li.appendChild(rvTrack(x.pct, "rv-f")); li.appendChild(el("span", "rv-b-v", rvPc(x.pct))); rs.appendChild(li); });
    c.appendChild(rs); side.appendChild(c);
  }
  if (Array.isArray(b.terms) && b.terms.length) {
    const c = card("Issue terms", "terms", "rv-oterms"), dl = el("dl", "rv-kvgrid");
    b.terms.forEach(([k, v]) => { const d = el("div"); d.appendChild(el("dt", null, k)); d.appendChild(el("dd", null, String(v))); dl.appendChild(d); }); c.appendChild(dl); side.appendChild(c);
  }
  if (b.gcp_limit) { const c = card("Limit on general corporate purposes", "info", "rv-ogcp"); c.appendChild(el("p", "rv-ogcp-t", b.gcp_limit)); side.appendChild(c); }
  if (side.children.length) root.appendChild(side);

  /* 6. the table behind it */
  if (Array.isArray(b.cols) && Array.isArray(b.rows) && b.rows.length) {
    const d = el("details", "rv-raw"); d.appendChild(el("summary", null, "Show the table")); d.appendChild(rdTable(b.cols, b.rows.map(r => ({ cells: r })), { num: b.num, cap: b.title })); root.appendChild(d);
  }
  return { node: root, keepTable: true };
}

/* ================================= Financials Side: revenue, EBITDA and PAT with margins ================================= */
function rvFinChart(M0, c) {
  const M = RM.fullYears(M0), dropped = M0.periods.filter((_, i) => M0.part[i]);   // a part-year bar beside full years would read as a fall, so the chart keeps full years only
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
  root.appendChild(el("p", "rd-foot", "Bars are in ₹ Cr, lines are per cent of revenue from operations, on separate scales. Pick a year or tab to it to read its values; use the buttons above to hide a series." + (dropped.length ? " " + dropped.join(", ") + " covers part of a year and is shown in the tables below, not here." : "")));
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

/* a chart that redraws itself at the width it is given */
function rvPanel(title, icon, draw) {
  const root = el("div", "rv-panel"), top = el("div", "rv-panel-t"), host = el("div", "rv-panel-b");
  const h = el("h4", null); h.appendChild(rvIc(icon)); h.appendChild(document.createTextNode(title)); top.appendChild(h); root.appendChild(top); root.appendChild(host);
  let last = 0;
  const paint = W => { last = W; host.textContent = ""; const s = draw(W); if (s) host.appendChild(s); };
  const ro = new ResizeObserver(es => { if (!root.isConnected) { ro.disconnect(); return; } const w = Math.round(es[0].contentRect.width); if (w > 120 && Math.abs(w - last) >= 6) paint(w); });
  ro.observe(host);
  return root;
}
function rvAxes(svg, tk, y, x0, x1) {
  tk.ticks.forEach(t => { svg.appendChild(rvSv("line", { x1: x0, x2: x1, y1: y(t).toFixed(1), y2: y(t).toFixed(1), class: t === 0 ? "rv-axis" : "rv-grid" })); svg.appendChild(rvSv("text", { x: x0 - 6, y: (y(t) + 3.5).toFixed(1), "text-anchor": "end", class: "rv-tick" }, rdN(t, 0))); });
}
const rvStSvg = (W, H, label) => rvSv("svg", { viewBox: "0 0 " + W + " " + H, width: String(W), height: String(H), class: "rv-st-chart", role: "img", "aria-label": label });

/* ================================= Financials Side: balance sheet and cash flow ================================= */
function rvBalanceChart(M, c) {
  const P = M.periods, n = P.length;
  const seg = i => { const nw = M.nw[i], d = RM.isN(M.debt[i]) ? M.debt[i] : 0, ta = M.ta[i]; if (!RM.isN(nw) || !RM.isN(ta)) return null; const o = Math.max(0, ta - nw - d); return [["Net worth", nw, RAMP[0], "#fff"], ["Borrowings", d, RAMP[2], "#fff"], ["Other liabilities", o, RAMP[5], RAMP[0]]]; };
  const rows = P.map((_, i) => seg(i));
  if (n < 1 || !rows.some(Boolean)) return null;
  const draw = W => {
    const compact = W < 520, padL = compact ? 40 : 52, padR = 10, padT = 26, hA = compact ? 190 : 230, padB = 30, H = padT + hA + padB;
    const svg = rvStSvg(W, H, "Balance sheet funding by year in rupees crore: " + P.map((p, i) => rows[i] ? p + " net worth " + rdCell("cr", M.nw[i]) + ", borrowings " + rdCell("cr", rows[i][1][1]) + ", other liabilities " + rdCell("cr", rows[i][2][1]) : "").filter(Boolean).join("; "));
    const totals = rows.map(r => (r ? r[0][1] + r[1][1] + r[2][1] : 0)), tk = RV.ticks(0, Math.max(1, ...totals), 4), x0 = padL, x1 = W - padR, bw = (x1 - x0) / n, barW = Math.min(bw * 0.58, 64);
    const y = v => padT + hA * (1 - (v - tk.min) / (tk.max - tk.min));
    rvAxes(svg, tk, y, x0, x1); svg.appendChild(rvSv("text", { x: x0, y: padT - 12, class: "rv-axcap" }, "₹ Cr, total assets"));
    P.forEach((p, i) => {
      const cx = x0 + bw * (i + 0.5); svg.appendChild(rvSv("text", { x: cx.toFixed(1), y: H - 9, "text-anchor": "middle", class: "rv-tick rv-xt" }, p));
      if (!rows[i]) return; let acc = 0;
      rows[i].forEach(([name, v, fill, ink]) => {
        if (!(v > 0)) return; const yt = y(acc + v), yb = y(acc), r = rvSv("rect", { x: (cx - barW / 2).toFixed(1), y: yt.toFixed(1), width: barW.toFixed(1), height: Math.max(1, yb - yt - 1).toFixed(1), fill, class: "rv-stseg" });
        r.appendChild(rvSv("title", {}, p + " · " + name + ": ₹ " + rdCell("cr", v) + " Cr")); svg.appendChild(r);
        if (yb - yt >= 16 && barW >= 34) svg.appendChild(rvSv("text", { x: cx.toFixed(1), y: ((yt + yb) / 2 + 3.5).toFixed(1), "text-anchor": "middle", fill: ink, "font-size": "10.5", class: "rv-stlab" }, rdN(v, 0)));
        acc += v;
      });
      svg.appendChild(rvSv("text", { x: cx.toFixed(1), y: (y(acc) - 6).toFixed(1), "text-anchor": "middle", class: "rv-sttot" }, rdN(acc, 0)));
    });
    return svg;
  };
  const node = rvPanel("Who funds the balance sheet", "balance", draw);
  const lg = el("div", "rv-legend"); [["Net worth", RAMP[0]], ["Borrowings", RAMP[2]], ["Other liabilities", RAMP[5]]].forEach(([nm, col]) => { const l = el("span", "rv-lg"), sw = el("i"); sw.style.background = col; l.appendChild(sw); l.appendChild(document.createTextNode(nm)); lg.appendChild(l); });
  node.insertBefore(lg, node.querySelector(".rv-panel-b"));
  return node;
}
function rvCashChart(M, fin, c) {
  const keep = M.periods.map((_, i) => i).filter(i => !M.part[i]), P = keep.map(i => M.periods[i]), n = P.length;   // cash flows are for a period, so part-years are left out of the chart
  const get = k => { const r = (fin.cf || []).find(x => x.k === k); return r && Array.isArray(r.v) ? keep.map(i => r.v[i]) : null; };
  const defs = [["Operating", get("cfo"), RAMP[0]], ["Investing", get("cfi"), RAMP[2]], ["Financing", get("cff"), RAMP[5]]].filter(d => d[1] && d[1].some(RM.isN));
  if (!defs.length || n < 1) return null;
  const draw = W => {
    const compact = W < 520, padL = compact ? 40 : 52, padR = 10, padT = 26, hA = compact ? 190 : 230, padB = 30, H = padT + hA + padB;
    const svg = rvStSvg(W, H, "Cash flow by year in rupees crore: " + P.map((p, i) => p + " " + defs.map(d => d[0].toLowerCase() + " " + rdCell("cr", d[1][i])).join(", ")).join("; "));
    const all = defs.flatMap(d => d[1]).filter(RM.isN), tk = RV.ticks(Math.min(0, ...all), Math.max(0, ...all), 4), x0 = padL, x1 = W - padR, bw = (x1 - x0) / n;
    const y = v => padT + hA * (1 - (v - tk.min) / (tk.max - tk.min)), gw = Math.min(bw * 0.78, 30 * defs.length + 4 * (defs.length - 1)), barW = Math.max(6, (gw - 4 * (defs.length - 1)) / defs.length);
    rvAxes(svg, tk, y, x0, x1); svg.appendChild(rvSv("text", { x: x0, y: padT - 12, class: "rv-axcap" }, "₹ Cr, below the line is cash going out"));
    P.forEach((p, i) => {
      const cx = x0 + bw * (i + 0.5), left = cx - (barW * defs.length + 4 * (defs.length - 1)) / 2;
      svg.appendChild(rvSv("text", { x: cx.toFixed(1), y: H - 9, "text-anchor": "middle", class: "rv-tick rv-xt" }, p));
      defs.forEach(([nm, v, col], j) => {
        const val = v[i]; if (!RM.isN(val)) return; const y0 = y(0), yv = y(val), r = rvSv("rect", { x: (left + j * (barW + 4)).toFixed(1), y: Math.min(y0, yv).toFixed(1), width: barW.toFixed(1), height: Math.max(1, Math.abs(yv - y0)).toFixed(1), fill: col, class: "rv-stseg" });
        r.appendChild(rvSv("title", {}, p + " · " + nm + " cash flow: ₹ " + rdCell("cr", val) + " Cr")); svg.appendChild(r);
        if (!compact && barW >= 22) svg.appendChild(rvSv("text", { x: (left + j * (barW + 4) + barW / 2).toFixed(1), y: (val >= 0 ? yv - 4 : yv + 12).toFixed(1), "text-anchor": "middle", class: "rv-stlab rv-stlab-o" }, (val < 0 ? "▼ " : "▲ ") + rdN(Math.abs(val), 0)));
      });
    });
    return svg;
  };
  const node = rvPanel("Where the cash came from and went", "cash", draw);
  const lg = el("div", "rv-legend"); defs.forEach(([nm, , col]) => { const l = el("span", "rv-lg"), sw = el("i"); sw.style.background = col; l.appendChild(sw); l.appendChild(document.createTextNode(nm + " activities")); lg.appendChild(l); });
  node.insertBefore(lg, node.querySelector(".rv-panel-b"));
  return node;
}
function rvStatementCharts(M, fin, c) {
  const a = rvBalanceChart(M, c), b = rvCashChart(M, fin, c); if (!a && !b) return null;
  const root = el("section", "rv-fin rv-st"); root.setAttribute("aria-label", "Balance sheet and cash flow charts");
  const top = el("div", "rv-fin-top"); top.appendChild(el("h3", "rd-sh", "Balance sheet and cash flow")); root.appendChild(top);
  const g = el("div", "rv-st-grid"); if (a) g.appendChild(a); if (b) g.appendChild(b); root.appendChild(g);
  const P = M.periods, rows = [];
  if (a) { rows.push({ cells: ["Net worth"].concat(M.nw.map(v => rdTd(rdCell("cr", v)))) }); rows.push({ cells: ["Borrowings"].concat(M.debt.map(v => rdTd(rdCell("cr", v)))) }); rows.push({ cells: ["Total assets"].concat(M.ta.map(v => rdTd(rdCell("cr", v)))) }); }
  [["cfo", "Operating cash flow"], ["cfi", "Investing cash flow"], ["cff", "Financing cash flow"]].forEach(([k, l]) => { const r = (fin.cf || []).find(x => x.k === k); if (b && r && Array.isArray(r.v)) rows.push({ cells: [l].concat(r.v.map(v => rdTd(rdCell("cr", v)))) }); });
  const d = el("details", "rv-raw"); d.appendChild(el("summary", null, "Show the numbers behind both charts")); d.appendChild(rdTable(["₹ Cr"].concat(P), rows, { num: P.map((_, i) => i + 1), cap: "Balance sheet and cash flow figures" })); root.appendChild(d);
  root.appendChild(el("p", "rd-foot", "Net worth and borrowings are the stored balance-sheet lines; other liabilities are total assets less those two. Cash flows are as printed in the cash-flow statement. Nothing here is projected."));
  return root;
}

/* ================================= valuation range: the company's implied multiples against the peer range ================================= */
function rvValRange(c, subj, peers) {
  const defs = [["pe", "P/E"], ["ev_ebitda", "EV/EBITDA"], ["pb", "P/B"], ["ps", "P/S"]];
  const rows = defs.map(([k, label]) => { const vals = peers.map(p => p[k]).filter(v => RM.isN(v) && v > 0).sort((a, b) => a - b); if (vals.length < 2) return null; const med = vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2; const me = subj && subj.priced && RM.isN(subj.fig[k]) && subj.fig[k] > 0 ? subj.fig[k] : null; return { k, label, lo: vals[0], hi: vals[vals.length - 1], med, n: vals.length, me }; }).filter(Boolean);
  if (!rows.length) return null;
  const x = v => rdN(v, 1) + "x";
  const draw = W => {
    const compact = W < 520, LAB = compact ? 74 : 96, RT = 8, RH = 52, padT = 10, H = padT + rows.length * RH + 6, x0 = LAB, x1 = W - RT;
    const svg = rvStSvg(W, H, "Peer range and median for each multiple, with the company's implied multiple: " + rows.map(r => r.label + " peers " + x(r.lo) + " to " + x(r.hi) + ", median " + x(r.med) + (r.me != null ? ", company " + x(r.me) : "")).join("; "));
    rows.forEach((r, i) => {
      const top = padT + i * RH, cy = top + 28, max = Math.max(r.hi, r.me || 0) * 1.08, X = v => x0 + (x1 - x0) * (v / max);
      svg.appendChild(rvSv("text", { x: "0", y: (cy + 4).toFixed(1), class: "rv-vr-l" }, r.label));
      svg.appendChild(rvSv("rect", { x: x0, y: cy - 5, width: (x1 - x0).toFixed(1), height: "10", rx: "5", fill: RAMP[6] }));
      const rg = rvSv("rect", { x: X(r.lo).toFixed(1), y: cy - 5, width: Math.max(4, X(r.hi) - X(r.lo)).toFixed(1), height: "10", rx: "5", fill: RAMP[4] }); rg.appendChild(rvSv("title", {}, "Peers: " + x(r.lo) + " to " + x(r.hi) + " across " + r.n + " peers")); svg.appendChild(rg);
      svg.appendChild(rvSv("line", { x1: X(r.med).toFixed(1), x2: X(r.med).toFixed(1), y1: cy - 10, y2: cy + 10, stroke: RAMP[0], "stroke-width": "3", "stroke-linecap": "round" }));
      svg.appendChild(rvSv("text", { x: X(r.lo).toFixed(1), y: (cy + 24).toFixed(1), "text-anchor": "start", class: "rv-tick" }, x(r.lo)));
      svg.appendChild(rvSv("text", { x: X(r.hi).toFixed(1), y: (cy + 24).toFixed(1), "text-anchor": "end", class: "rv-tick" }, x(r.hi)));
      svg.appendChild(rvSv("text", { x: X(r.med).toFixed(1), y: (cy - 14).toFixed(1), "text-anchor": "middle", class: "rv-tick rv-tick-med" }, "median " + x(r.med)));
      if (r.me != null) {
        const mx = X(r.me), d = rvSv("path", { d: "M" + mx.toFixed(1) + " " + (cy - 10) + " l8 10 l-8 10 l-8 -10 z", fill: RAMP[2], stroke: "#fff", "stroke-width": "2" }); d.appendChild(rvSv("title", {}, "This company, implied: " + x(r.me))); svg.appendChild(d);
        svg.appendChild(rvSv("text", { x: Math.min(x1 - 2, Math.max(x0 + 2, mx)).toFixed(1), y: (cy + 24).toFixed(1), "text-anchor": mx > x1 - 60 ? "end" : "middle", class: "rv-tick rv-tick-me" }, x(r.me)));
      }
    });
    return svg;
  };
  const root = el("section", "rv-fin rv-vr"); root.setAttribute("aria-label", "Valuation range chart");
  const top = el("div", "rv-fin-top"); top.appendChild(el("h3", "rd-sh", "Valuation range against the peers"));
  root.appendChild(top);
  const node = rvPanel("Peer range, median and the company's implied multiple", "target", draw);
  const lg = el("div", "rv-legend"); [["Peer range, lowest to highest", RAMP[4]], ["Peer median", RAMP[0]], ["This company, implied" + (subj && subj.basis ? " (" + subj.basis.toLowerCase() + ")" : ""), RAMP[2]]].forEach(([nm, col]) => { const l = el("span", "rv-lg"), sw = el("i"); sw.style.background = col; l.appendChild(sw); l.appendChild(document.createTextNode(nm)); lg.appendChild(l); });
  node.insertBefore(lg, node.querySelector(".rv-panel-b")); root.appendChild(node);
  if (!(subj && subj.priced)) root.appendChild(el("p", "rd-foot", "No price band or market price is stored, so only the peer range and median are drawn."));
  else root.appendChild(el("p", "rd-foot", "The diamond is the multiple the stated market capitalisation implies on the latest financials. It sits against what the stored peers trade at; it is arithmetic, not a view on value."));
  return root;
}

/* peers drawn as bars: the company first, then the stored and live peers, for the figures that exist */
function rvPeerBars(c, subj, peers) {
  const metrics = [["ebitda_pct", "EBITDA margin", "pct"], ["roce_pct", "ROCE", "pct"], ["revenue", "Revenue (₹ Cr)", "cr"]];
  const root = el("div", "rv-peerbars"); let any = false; const groups = [];
  const wrap = el("div", "rv-grid3");
  for (const [k, title, kind] of metrics) {
    const rows = [{ name: c.name, v: subj.fig[k], me: true }].concat(peers.map(p => ({ name: p.name, v: p[k], me: false }))).filter(r => RM.isN(r.v));
    if (rows.length < 2) continue; any = true;
    const max = Math.max(1e-9, ...rows.map(r => Math.abs(r.v))), box = el("div", "rv-pb"); box.appendChild(el("h4", null, title));
    rows.sort((a, b2) => b2.v - a.v); groups.push({ title, rows: rows.map(r => ({ name: r.name, v: r.v, me: r.me, text: rdCell(kind, r.v) })) });
    rows.forEach(r => { const row = el("div", "rv-pb-r" + (r.me ? " is-me" : "")); row.appendChild(el("span", "rv-pb-n", r.name)); const tr = rvTrack(Math.abs(r.v) / max * 100, r.v < 0 ? "rv-neg" : "rv-f"); row.appendChild(tr); row.appendChild(el("span", "rv-pb-v", kind === "pct" ? rvPc(r.v) : rvCr(r.v))); box.appendChild(row); });
    wrap.appendChild(box);
  }
  if (!any) return null;
  root.appendChild(el("h3", "rd-sh", "Peers against the company")); root.appendChild(wrap);
  root.appendChild(el("p", "rd-foot", "Bars show the figures stored or live for the company and each listed peer; a peer without a figure is left out of that bar chart. The company is shaded."));
  return root;
}
