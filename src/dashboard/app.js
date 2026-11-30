/* FIR Intelligence dashboard — vanilla JS, hash routing, no build step. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const app = $("#app");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = (n) => "Rs " + Number(n || 0).toLocaleString("en-IN");
const ct = (s) => String(s || "").replace(/_/g, " ");
const monthLabel = (m) => new Date(m + "-01T00:00").toLocaleString("en", { month: "short", year: "2-digit" });

// ---------------------------------------------------------------- prefs
function pref(k, v) {
  try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; }
}
const analystInput = $("#analyst");
analystInput.value = pref("fir.analyst") || "";
analystInput.addEventListener("change", () => pref("fir.analyst", analystInput.value.trim()));
const savedTheme = pref("fir.theme");
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
$("#theme").onclick = () => {
  const cur = document.documentElement.dataset.theme ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const next = cur === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  pref("fir.theme", next);
};

// ---------------------------------------------------------------- api
async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : r.statusText);
  return body;
}
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

function toast(msg, ms = 3200) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}

// ---------------------------------------------------------------- tooltip
const tip = $("#tip");
document.addEventListener("mousemove", (e) => {
  const el = e.target.closest("[data-tip]");
  if (!el) { tip.hidden = true; return; }
  tip.innerHTML = el.getAttribute("data-tip");
  tip.hidden = false;
  const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8);
  const y = e.clientY + 16 + tip.offsetHeight > innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 16;
  tip.style.left = x + "px"; tip.style.top = y + "px";
});

// ---------------------------------------------------------------- charts
function lineChart(labels, values, { h = 220, title = "FIRs" } = {}) {
  const W = 640, H = h, L = 36, R = 12, T = 12, B = 28;
  const max = Math.max(1, ...values);
  const nice = Math.ceil(max / 5) * 5 || 5;
  const x = (i) => L + (labels.length === 1 ? 0 : (i * (W - L - R)) / (labels.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / nice);
  const ticks = [0, nice / 2, nice];
  const pts = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const step = (W - L - R) / Math.max(1, labels.length - 1);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)} per month">
    ${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--grid)"/><text x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t}</text>`).join("")}
    ${labels.map((m, i) => (i % 2 === 0 || labels.length < 8) ? `<text x="${x(i)}" y="${H - 8}" text-anchor="middle">${esc(monthLabel(m))}</text>` : "").join("")}
    <polyline points="${pts}" fill="none" stroke="var(--series)" stroke-width="2" stroke-linejoin="round"/>
    ${values.map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="var(--series)" stroke="var(--surface)" stroke-width="2"/>`).join("")}
    ${values.map((v, i) => `<rect x="${x(i) - step / 2}" y="${T}" width="${step}" height="${H - T - B}" fill="transparent" data-tip="<b>${esc(monthLabel(labels[i]))}</b><br>${v} ${esc(title)}"/>`).join("")}
  </svg>`;
}

function hbars(entries, { fmt = (v) => v, label = (k) => k } = {}) {
  const max = Math.max(1, ...entries.map((e) => e[1]));
  const rowH = 26, W = 520, LW = 150, H = entries.length * rowH;
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Bar chart">
    ${entries.map(([k, v], i) => {
      const w = Math.max(2, ((W - LW - 60) * v) / max);
      return `<g data-tip="<b>${esc(label(k))}</b><br>${esc(fmt(v))}">
        <text x="${LW - 8}" y="${i * rowH + 17}" text-anchor="end">${esc(label(k))}</text>
        <rect x="${LW}" y="${i * rowH + 5}" width="${w}" height="16" rx="4" fill="var(--series)"/>
        <text x="${LW + w + 6}" y="${i * rowH + 17}">${esc(fmt(v))}</text>
        <rect x="0" y="${i * rowH}" width="${W}" height="${rowH}" fill="transparent"/></g>`;
    }).join("")}
  </svg>`;
}

function spark(values, months, spikes = []) {
  const W = 140, H = 32, max = Math.max(1, ...values);
  const x = (i) => 2 + (i * (W - 4)) / Math.max(1, values.length - 1);
  const y = (v) => H - 3 - ((H - 6) * v) / max;
  const sp = new Set(spikes.map((s) => s.month));
  return `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true">
    <polyline points="${values.map((v, i) => `${x(i)},${y(v)}`).join(" ")}" fill="none" stroke="var(--series)" stroke-width="1.5"/>
    ${values.map((v, i) => sp.has(months[i]) ? `<circle cx="${x(i)}" cy="${y(v)}" r="3.5" fill="var(--warn)" stroke="var(--surface)" stroke-width="1.5"/>` : "").join("")}
    ${values.map((v, i) => `<rect x="${x(i) - W / values.length / 2}" y="0" width="${W / values.length}" height="${H}" fill="transparent" data-tip="${esc(monthLabel(months[i]))}: ${v}${sp.has(months[i]) ? " (spike)" : ""}"/>`).join("")}
  </svg>`;
}

function network(c) {
  // Nodes on a circle, ordered by date; edges styled by tier (solid=strong, dashed=review).
  const n = c.nodes.length, W = 560, H = 380, cx = W / 2, cy = H / 2, r = Math.min(150, 40 + n * 14);
  const pos = {};
  c.nodes.forEach((d, i) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / n;
    pos[d.id] = [cx + r * Math.cos(a), cy + r * Math.sin(a), a];
  });
  const edges = c.edges.map((e) => {
    const [x1, y1] = pos[e.a], [x2, y2] = pos[e.b];
    const ev = e.evidence.map((v) => esc(v.detail)).join("<br>");
    const confirmed = e.evidence.some((v) => v.feature === "analyst_confirmed");
    return `<g data-tip="<b>${e.score.toFixed(2)} · ${e.tier}${confirmed ? " · analyst-confirmed" : ""}</b><br>${esc(e.a)} ↔ ${esc(e.b)}<br>${ev}">
      <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="transparent" stroke-width="12"/>
      <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="var(--text-2)" stroke-width="${1 + e.score * 1.5}" ${e.tier === "review" ? 'stroke-dasharray="5 4"' : ""} opacity=".75"/></g>`;
  }).join("");
  const nodes = c.nodes.map((d) => {
    const [x, y, a] = pos[d.id];
    const lx = x + 16 * Math.cos(a), ly = y + 16 * Math.sin(a) + 4;
    const anchor = Math.cos(a) > 0.3 ? "start" : Math.cos(a) < -0.3 ? "end" : "middle";
    return `<g class="node" data-id="${esc(d.id)}" style="cursor:pointer" data-tip="<b>${esc(d.id)}</b><br>${esc(d.station)}, ${esc(d.district)}<br>${esc(d.date)} · ${inr(d.loss)}${d.accused.length ? "<br>Accused: " + esc(d.accused.join(", ")) : ""}">
      <circle cx="${x}" cy="${y}" r="9" fill="var(--series)" stroke="var(--surface)" stroke-width="2"/>
      <text x="${lx}" y="${ly}" text-anchor="${anchor}">${esc(d.id.replace(/-20\d\d$/, ""))}</text></g>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Link network for ${esc(c.label)}">${edges}${nodes}</svg>
    <div class="legend"><span><i></i>strong link (≥ 0.80)</span><span><i class="dash"></i>review link (0.50–0.80)</span><span>line width = score · hover for evidence</span></div>`;
}

function highlight(text, spans) {
  const sorted = [...spans].filter((s) => s.start != null).sort((a, b) => a.start - b.start || b.end - a.end);
  let out = "", pos = 0;
  for (const s of sorted) {
    if (s.start < pos) continue;
    out += esc(text.slice(pos, s.start));
    const isQ = s.kind.startsWith("mo:") || s.kind.startsWith("person:");
    out += `<mark class="${isQ ? "q" : ""}" data-tip="${esc(s.kind.replace(":", ": "))}${isQ ? "" : " · " + esc(s.value)}">${esc(text.slice(s.start, s.end))}</mark>`;
    pos = s.end;
  }
  return out + esc(text.slice(pos));
}

const isLLM = (stage) => stage && stage !== "rule_baseline" && stage !== "unseeded_rules";
const tierTag = (t) => `<span class="tag ${t}">${t}</span>`;
const evList = (ev) => `<ul class="ev">${ev.map((v) => `<li>${esc(v.detail)} <span class="muted">(${v.weight})</span></li>`).join("")}</ul>`;
const firLink = (id) => `<a href="#/firs/${encodeURIComponent(id)}" class="mono">${esc(id)}</a>`;

function analyst() {
  const a = analystInput.value.trim();
  if (!a) { analystInput.focus(); toast("Enter your name in the Analyst box first — every decision is signed."); return null; }
  pref("fir.analyst", a);
  return a;
}

async function decide(payload, btn) {
  const a = analyst(); if (!a) return;
  btn && (btn.disabled = true);
  try {
    const r = await post("/api/decisions", { ...payload, analyst: a, rerun: true });
    toast(`${payload.decision === "confirmed" ? "Confirmed" : "Rejected"} — ${r.takes_effect}`);
    route();
  } catch (e) { toast("Error: " + e.message); btn && (btn.disabled = false); }
}

// A phone or UPI ID that is not the accused's (a shop, a helpline, a reused number) can be excluded from linking.
const excludable = { Phone: "phone", "UPI ID": "upi" };
const excludeBtn = (s) => excludable[s.kind]
  ? `<button class="ghost" data-excl="${excludable[s.kind]}" data-v="${esc(s.value)}" title="A shop, helpline or reused number: stop it linking FIRs">Not the accused's</button>` : "";

function bindIdentifierButtons() {
  app.querySelectorAll("[data-excl], [data-restore]").forEach((b) => b.addEventListener("click", async () => {
    const off = !!b.dataset.excl, kind = b.dataset.excl || b.dataset.restore;
    const reason = prompt(off ? `Why is ${b.dataset.v} not the accused's? (shop, helpline, reused number)` : `Why use ${b.dataset.v} for linking again?`);
    if (reason === null) return;
    const a = analyst(); if (!a) return;
    b.disabled = true;
    try {
      const r = await post("/api/decisions", { entity_type: "identifier", a: kind, b: b.dataset.v, decision: off ? "rejected" : "confirmed", reason, analyst: a, rerun: true });
      toast(`${off ? "Excluded" : "Restored"} — ${r.takes_effect}`);
      if (location.hash === "#/offenders") route(); else location.hash = "#/offenders";   // the gang may no longer exist
    } catch (e) { toast("Error: " + e.message); b.disabled = false; }
  }));
}

// ---------------------------------------------------------------- views
const views = {};

views.overview = async () => {
  const [o, st] = await Promise.all([api("/api/overview"), api("/api/stations")]);
  const monthly = o.months.map((_, i) => st.reduce((s, x) => s + x.series[i], 0));
  const ev = o.eval;
  app.innerHTML = `
    <h1>Overview</h1>
    <p class="sub">Engine run v${o.run_version} · ${esc(new Date(o.run_at).toLocaleString())} · ${o.n_firs} FIRs across ${o.districts.length} districts and ${o.stations.length} police stations</p>
    <div class="grid kpis">
      <div class="card kpi"><div class="l">Gang clusters</div><div class="v">${o.clusters}</div><div class="s">${o.clustered_firs} FIRs linked by hard evidence</div></div>
      <div class="card kpi"><div class="l">Repeat-offender signals</div><div class="v">${o.offenders}</div><div class="s">phones, UPI IDs, vehicles, persons</div></div>
      <div class="card kpi"><div class="l">Loss across gangs</div><div class="v">${inr(o.gang_loss_inr)}</div><div class="s">sum over clustered FIRs</div></div>
      <div class="card kpi"><div class="l">Links</div><div class="v">${o.link_counts.total}</div><div class="s">${o.link_counts.strong} strong · ${o.link_counts.review} review · ${o.link_counts.weak} weak</div></div>
      <div class="card kpi"><div class="l">Awaiting investigator</div><div class="v">${o.suggestions}</div><div class="s"><a href="#/review">open review queue →</a></div></div>
      <div class="card kpi"><div class="l">LLM extractions</div><div class="v">${o.status_counts.extracted || 0}<span class="muted" style="font-size:16px"> / ${o.n_firs}</span></div><div class="s">${o.status_counts.awaiting_extraction || 0} still on rule baseline</div></div>
    </div>
    ${o.top_review.length ? `<div class="card" style="margin-bottom:16px"><div class="rowflex"><h2>Top ${o.top_review.length} to review</h2><a href="#/review">full queue (${o.suggestions + o.link_counts.review}) →</a></div>
      <div class="scroll"><table><tr><th class="num">Priority</th><th>Item</th><th class="num">Model</th><th>Why it ranks high</th></tr>
      ${o.top_review.map((t) => `<tr class="click" data-href="#/review"><td class="num">${prioTag(t.priority)}</td>
        <td>${t.type === "suggestion" ? `Add ${firLink(t.fir)} to <b>${esc(t.cluster)}</b>` : `${firLink(t.a)} ↔ ${firLink(t.b)} <span class="muted">in ${esc(t.cluster || "—")}</span>`}</td>
        <td class="num">${pct(t.ml_prob)}</td><td>${t.priority_why.map((w) => `<span class="tag">${esc(w)}</span>`).join("")}</td></tr>`).join("")}
      </table></div></div>` : ""}
    <div class="grid two">
      <div class="card"><h2>FIRs registered per month</h2>${lineChart(o.months, monthly)}</div>
      <div class="card"><h2>Crime mix</h2>${hbars(Object.entries(o.crime_counts), { label: ct, fmt: (v) => v + " FIRs" })}</div>
    </div>
    <div class="grid two" style="margin-top:16px">
      <div class="card"><h2>Largest gangs</h2><div class="scroll"><table>
        <tr><th>Gang</th><th>Crime</th><th class="num">FIRs</th><th>Districts</th><th class="num">Loss</th></tr>
        ${o.top_clusters.map((c) => `<tr class="click" data-href="#/clusters/${encodeURIComponent(c.key)}"><td><b>${c.label}</b></td><td>${ct(c.crime_type)}</td><td class="num">${c.size}</td><td>${c.districts.map((d) => `<span class="tag">${esc(d)}</span>`).join("")}</td><td class="num">${inr(c.loss_inr)}</td></tr>`).join("")}
      </table></div></div>
      <div class="card"><h2>Station spikes <span class="muted" style="font-weight:400">(Poisson p &lt; 0.05)</span></h2>
        ${o.spikes.length ? `<table><tr><th>Station</th><th>Month</th><th class="num">FIRs</th><th class="num">Baseline</th></tr>
        ${o.spikes.map((s) => `<tr><td>${esc(s.station)}<div class="muted">${esc(s.district)}</div></td><td>${esc(monthLabel(s.month))}</td><td class="num">${s.count}</td><td class="num">${s.baseline}</td></tr>`).join("")}</table>` : `<p class="muted">No significant spikes.</p>`}
      </div>
    </div>
    ${evalCard(ev, o.eval_heldout)}`;
};

function evalCard(dev, held) {
  const cols = [["Development set", "200 FIRs the rules were written against", dev],
                ["Held-out set: rules", "124 new FIRs, rules only", held && held.rules],
                ["Held-out set: rules + LLM", held && held.llm ? `same FIRs, ${esc((held.llm.mode.match(/\((.*)\)/) || [])[1] || "LLM")} extraction` : "not scored yet", held && held.llm]]
    .filter(([, , e], i) => e || i < 2);
  if (!cols.some(([, , e]) => e)) return "";
  const pct = (x) => `${Math.round(x * 100)}%`;
  const rows = [
    ["Gangs recovered (no unrelated FIRs mixed in)", (e) => `${e.gangs_recovered}/${e.gangs_total}`],
    ["Unrelated FIRs wrongly put in a gang", (e) => e.none_in_clusters],
    ["Precision of automatic links", (e) => pct(e.auto.precision)],
    ["Gang FIRs linked automatically", (e) => `${e.gang_firs_linked}/${e.gang_firs_total}`],
    ["Review suggestions that were correct", (e) => `${e.suggestions_correct}/${e.suggestions_total}`],
    ["Crime type correct", (e) => `${e.crime_type_correct}/${e.n} (${pct(e.crime_type_accuracy)})`],
  ];
  return `<div class="card" style="margin-top:16px"><h2>Evaluation against sealed answer keys <span class="muted" style="font-weight:400">(synthetic data)</span></h2>
    <p class="muted" style="margin-top:0">The held-out set was generated separately with new names, numbers, wording and formats, so it shows how the tool does on FIRs it was not tuned on. Scores are written by <code>python -m src.eval.harness</code> and <code>python -m src.eval.heldout</code>; the dashboard never reads the answer keys.</p>
    <div class="scroll"><table><tr><th>Measure</th>${cols.map(([h, s]) => `<th class="num">${h}<div class="muted" style="font-weight:400;text-transform:none;letter-spacing:0">${s}</div></th>`).join("")}</tr>
    ${rows.map(([label, f]) => `<tr><td>${label}</td>${cols.map(([, , e]) => `<td class="num">${e ? f(e) : "—"}</td>`).join("")}</tr>`).join("")}
    </table></div></div>`;
}

views.clusters = async (key) => {
  if (key) return clusterDetail(key);
  const cs = await api("/api/clusters");
  const maxLoss = Math.max(1, ...cs.map((c) => c.loss_inr));
  app.innerHTML = `<h1>Gang clusters</h1>
    <p class="sub">FIRs joined by shared phones, UPI IDs, vehicles or named accused. MO wording alone never links two FIRs.</p>
    <div class="cards">${cs.map((c) => `
      <div class="card ccard" data-href="#/clusters/${encodeURIComponent(c.key)}">
        <div class="t"><span class="lab">${c.label}</span><span class="muted">${c.size} FIRs</span></div>
        <div>${ct(c.crime_type)}</div>
        <div class="muted" style="font-size:12.5px">${esc(c.first)} → ${esc(c.last)}</div>
        <div class="meter" data-tip="Loss ${inr(c.loss_inr)}"><i style="width:${(100 * c.loss_inr) / maxLoss}%"></i></div>
        <div class="rowflex" style="font-size:12.5px"><span>${inr(c.loss_inr)}</span><span class="muted">strength ${c.strength.toFixed(2)}</span></div>
        <div style="margin-top:6px">${c.districts.map((d) => `<span class="tag">${esc(d)}</span>`).join("")}</div>
        ${c.suggested.length || c.review_links ? `<div style="margin-top:6px">${c.review_links ? `<span class="tag review">${c.review_links} review links</span>` : ""}${c.suggested.length ? `<span class="tag">${c.suggested.length} suggested</span>` : ""}</div>` : ""}
      </div>`).join("")}</div>`;
};

async function clusterDetail(key) {
  const c = await api("/api/clusters/" + encodeURIComponent(key));
  app.innerHTML = `<p><a href="#/clusters">← all gangs</a></p>
    <div class="rowflex"><div><h1>${c.label} · ${ct(c.crime_type)}</h1>
      <p class="sub">${c.size} FIRs · ${esc(c.first)} → ${esc(c.last)} · ${c.districts.length} district(s) · ${inr(c.loss_inr)} lost · key <code>${esc(c.key)}</code></p></div></div>
    <div class="grid two">
      <div class="card"><h2>Link network</h2>${network(c)}</div>
      <div class="card"><h2>Offender signatures</h2>
        ${c.signatures.length ? `<table><tr><th>Kind</th><th>Value</th><th class="num">FIRs</th><th></th></tr>${c.signatures.map((s) => `<tr><td>${esc(s.kind)}</td><td class="mono">${esc(s.value)}</td><td class="num">${s.fir_count}</td><td>${excludeBtn(s)}</td></tr>`).join("")}</table>` : `<p class="muted">No identifier repeats inside this gang.</p>`}
        <h3>Suggested additions (review only)</h3>
        ${c.suggested.length ? c.suggested.map((s) => `<div class="firbox" style="margin-bottom:8px">${firLink(s.fir)} <span class="muted">MO similarity ${s.mo_sim} to ${esc(s.closest)}</span>${s.ml_prob != null ? ` <span class="tag">model: ${pct(s.ml_prob)} same gang</span>` : ""}
          <div class="muted" style="font-size:12.5px">${s.reasons.map(esc).join(" · ")}</div>
          <div class="actions"><button class="confirm" data-sugg="${esc(s.fir)}" data-d="confirmed">Confirm</button><button class="reject" data-sugg="${esc(s.fir)}" data-d="rejected">Reject</button></div></div>`).join("") : `<p class="muted">None.</p>`}
      </div>
    </div>
    <div class="card" style="margin-top:16px"><h2>Evidence for every link</h2><div class="scroll"><table>
      <tr><th>FIR A</th><th>FIR B</th><th class="num">Score</th><th>Tier</th><th class="num" title="Trained link model: probability the two FIRs are the same gang">Model</th><th>Evidence</th><th></th></tr>
      ${c.edges.sort((a, b) => b.score - a.score).map((e) => `<tr><td>${firLink(e.a)}</td><td>${firLink(e.b)}</td><td class="num">${e.score.toFixed(2)}</td><td>${tierTag(e.tier)}</td><td class="num" ${e.ml_why && e.ml_why.length ? `data-tip="${esc(e.ml_why.map((w) => esc(w.label)).join("<br>"))}"` : ""}>${pct(e.ml_prob)}</td><td>${evList(e.evidence)}</td>
        <td>${e.tier === "review" && !e.evidence.some((v) => v.feature === "analyst_confirmed") ? `<button class="ghost" data-link="${esc(e.a)}|${esc(e.b)}" data-d="confirmed">Confirm</button> <button class="reject" data-link="${esc(e.a)}|${esc(e.b)}" data-d="rejected">Reject</button>` : ""}</td></tr>`).join("")}
    </table></div></div>
    <div class="card" style="margin-top:16px"><h2>Victims</h2><div class="scroll"><table>
      <tr><th>FIR</th><th>Date</th><th>Victim</th><th>Station</th><th class="num">Loss</th></tr>
      ${c.victims.map((v) => `<tr><td>${firLink(v.fir)}</td><td>${esc(v.date)}</td><td>${esc(v.name)} <span class="muted">${esc(v.gender)} ${v.age ?? ""} · ${esc(v.occupation)}</span></td><td>${esc(v.station)}, ${esc(v.district)}</td><td class="num">${inr(v.loss)}</td></tr>`).join("")}
    </table></div></div>`;
  app.querySelectorAll(".node").forEach((n) => n.addEventListener("click", () => (location.hash = "#/firs/" + n.dataset.id)));
  bindIdentifierButtons();
  app.querySelectorAll("[data-sugg]").forEach((b) => b.addEventListener("click", () =>
    decide({ entity_type: "suggestion", a: c.key, b: b.dataset.sugg, decision: b.dataset.d, reason: "from gang view" }, b)));
  app.querySelectorAll("[data-link]").forEach((b) => b.addEventListener("click", () => {
    const [x, y] = b.dataset.link.split("|");
    decide({ entity_type: "link", a: x, b: y, decision: b.dataset.d, reason: "from gang view" }, b);
  }));
}

const pct = (p) => p == null ? "—" : p > 0.99 ? ">99%" : p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`;
const prioTag = (p) => `<span class="prio ${p >= 75 ? "hi" : p >= 55 ? "mid" : "lo"}" title="Priority score 0-100">${p}</span>`;
const mlLine = (it) => it.ml_prob == null ? "" :
  `<p class="ml-line"><b>Model: ${pct(it.ml_prob)} likely the same gang</b>${it.ml_why && it.ml_why.length ? ` <span class="muted">because ${it.ml_why.map((w) => esc(w.label) + (w.effect < 0 ? " (−)" : "")).join(", ")}</span>` : ""}</p>`;

views.review = async () => {
  const q = await api("/api/review");
  const show = pref("fir.reviewFilter") || "all";
  const items = q.items.filter((it) => show === "all" || it.type === show);
  const box = (f) => `<div class="firbox">${firLink(f.id)} <span class="muted">${esc(f.station)}, ${esc(f.district)} · ${esc(f.date)}</span><div style="margin-top:4px">${esc(f.snippet)}…</div></div>`;
  const body = (it) => it.type === "suggestion" ? `
      <div class="rowflex"><div>${prioTag(it.priority)} <b>Add ${esc(it.fir)} to <a href="#/clusters/${encodeURIComponent(it.cluster_key)}">${it.cluster}</a></b> <span class="muted">· suggested member · ${ct(it.crime_type)} gang of ${it.cluster_size}</span></div><span class="tag">MO similarity ${it.mo_sim}</span></div>
      <p class="why">${it.priority_why.map((w) => `<span class="tag">${esc(w)}</span>`).join("")}</p>
      ${mlLine(it)}
      <p class="muted" style="margin:6px 0">${it.reasons.map(esc).join(" · ")}. No shared phone, UPI, vehicle or accused, so this is not linked automatically.</p>
      <div class="qitem">${box(it.fir_brief)}${box(it.closest_brief)}</div>` : `
      <div class="rowflex"><div>${prioTag(it.priority)} <b>${esc(it.a)} ↔ ${esc(it.b)}</b> <span class="muted">· uncertain link in ${esc(it.cluster || "—")}</span></div><span>${tierTag(it.tier)} <b>${it.score.toFixed(2)}</b></span></div>
      <p class="why">${it.priority_why.map((w) => `<span class="tag">${esc(w)}</span>`).join("")}</p>
      ${mlLine(it)}
      ${evList(it.evidence)}<div class="qitem" style="margin-top:8px">${box(it.fir_a)}${box(it.fir_b)}</div>`;
  const count = (k) => q.items.filter((it) => k === "all" || it.type === k).length;
  const w = q.priority_weights;
  app.innerHTML = `<h1>Review queue</h1>
    <p class="sub">Uncertain links and wording-based suggestions, most important first. Decisions are signed, never overwrite earlier ones, and are applied by re-running the engine. ${q.decided} decision(s) recorded so far.</p>
    <details class="card" style="margin-bottom:16px"><summary><b>How items are ranked</b></summary>
      <p style="margin-bottom:0">Priority (0–100) = ${w.likelihood}% <b>model likelihood</b> that the pair is the same gang
      + ${w.money}% <b>money involved</b> + ${w.gang_size}% <b>gang size</b> + ${w.spread}% <b>districts spanned</b> + ${w.recency}% <b>recency</b>.
      ${q.model ? `The likelihood comes from a logistic-regression model trained on the development set (held-out AUC ${q.model.heldout.auc_model} vs ${q.model.heldout.auc_handset} for the hand-set scores).` : "No trained model found, so likelihood counts as 50%."}</p></details>
    <div class="filters" role="group" aria-label="Show">
      ${[["all", "All"], ["suggestion", "Suggested members"], ["link", "Uncertain links"]].map(([k, l]) =>
        `<button class="${show === k ? "" : "ghost"}" data-filter="${k}" aria-pressed="${show === k}">${l} (${count(k)})</button>`).join("")}
    </div>
    ${items.length ? items.map((it, i) => {
      const k = it.type === "suggestion" ? "s" : "l", a = it.type === "suggestion" ? it.cluster_key : it.a, b = it.type === "suggestion" ? it.fir : it.b;
      return `<div class="card" style="margin-bottom:12px">${body(it)}
        <div class="actions"><input placeholder="Reason (recorded with your decision)" id="r-${k}-${i}">
          <button class="confirm" data-k="${k}" data-i="${i}" data-a="${esc(a)}" data-b="${esc(b)}" data-d="confirmed">Confirm</button>
          <button class="reject" data-k="${k}" data-i="${i}" data-a="${esc(a)}" data-b="${esc(b)}" data-d="rejected">Reject</button></div></div>`;
    }).join("") : `<p class="muted">Nothing waiting.</p>`}`;
  app.querySelectorAll("button[data-filter]").forEach((b) => b.addEventListener("click", () => { pref("fir.reviewFilter", b.dataset.filter); views.review(); }));
  app.querySelectorAll("button[data-k]").forEach((b) => b.addEventListener("click", () => {
    const reason = $("#r-" + b.dataset.k + "-" + b.dataset.i).value.trim();
    decide({ entity_type: b.dataset.k === "s" ? "suggestion" : "link", a: b.dataset.a, b: b.dataset.b, decision: b.dataset.d, reason }, b);
  }));
};

views.offenders = async () => {
  const [rows, excluded] = await Promise.all([api("/api/offenders?limit=500"), api("/api/identifiers/excluded")]);
  const kinds = [...new Set(rows.map((r) => r.kind))];
  const render = (k, t) => {
    const f = rows.filter((r) => (!k || r.kind === k) && (!t || r.value.toLowerCase().includes(t)));
    $("#off-body").innerHTML = f.map((o) => `<tr><td>${esc(o.kind)}</td><td class="mono">${esc(o.value)}</td>
      <td><a href="#/clusters/${encodeURIComponent(o.cluster_key)}">${esc(o.cluster)}</a></td><td class="num">${o.fir_count}</td>
      <td>${o.districts.map((d) => `<span class="tag">${esc(d)}</span>`).join("")}</td><td>${esc(o.last_seen)}</td><td class="num">${inr(o.loss_inr)}</td>
      <td>${o.firs.map(firLink).join(" ")}</td><td>${excludeBtn(o)}</td></tr>`).join("") || `<tr><td colspan="9" class="muted">No matches.</td></tr>`;
    bindIdentifierButtons();
  };
  app.innerHTML = `<h1>Repeat-offender signals</h1>
    <p class="sub">Identifiers seen in two or more FIRs of the same gang, ranked by FIR count, districts spanned and recency.</p>
    <div class="filters"><select id="kind"><option value="">All kinds</option>${kinds.map((k) => `<option>${esc(k)}</option>`).join("")}</select>
      <input type="search" id="otext" placeholder="Filter by value"></div>
    <div class="card scroll"><table><thead><tr><th>Kind</th><th>Value</th><th>Gang</th><th class="num">FIRs</th><th>Districts</th><th>Last seen</th><th class="num">Loss</th><th>FIRs</th><th></th></tr></thead><tbody id="off-body"></tbody></table></div>
    ${excluded.length ? `<div class="card scroll" style="margin-top:16px"><h2>Excluded from linking</h2><table><tr><th>Kind</th><th>Value</th><th>FIRs</th><th>By</th><th>Reason</th><th></th></tr>
      ${excluded.map((x) => `<tr><td>${esc(x.kind)}</td><td class="mono">${esc(x.value)}</td><td>${x.firs.map(firLink).join(" ")}</td><td>${esc(x.analyst)}</td><td class="muted">${esc(x.reason)}</td><td><button class="ghost" data-restore="${esc(x.kind)}" data-v="${esc(x.value)}">Use again</button></td></tr>`).join("")}</table></div>` : ""}`;
  const go = () => render($("#kind").value, $("#otext").value.trim().toLowerCase());
  $("#kind").onchange = go; $("#otext").oninput = go; go();
};

views.stations = async () => {
  const st = await api("/api/stations");
  app.innerHTML = `<h1>Police stations</h1>
    <p class="sub">Monthly FIR counts with Poisson spike detection (marked points). Summaries use only figures the engine computed — LLM-written summaries are rejected if they contain any other number.</p>
    <div class="card scroll"><table><tr><th>Station</th><th class="num">FIRs</th><th>Trend</th><th>Top crime</th><th class="num">Loss</th><th class="num">In gangs</th><th>Summary</th></tr>
    ${st.map((s) => { const [top, n] = Object.entries(s.mix)[0];
      return `<tr><td><b>${esc(s.station)}</b><div class="muted">${esc(s.district)}</div></td><td class="num">${s.total}</td><td>${spark(s.series, s.months, s.spikes)}</td>
      <td>${ct(top)} <span class="muted">(${n})</span></td><td class="num">${inr(s.loss_inr)}</td><td class="num">${s.clustered_firs}</td>
      <td style="max-width:420px">${esc(s.summary)} <span class="tag ${s.summary_source === "template" ? "" : "llm"}">${s.summary_source === "template" ? "template" : esc(s.summary_source)}</span></td></tr>`; }).join("")}
    </table></div>`;
};

views.firs = async (id) => {
  if (id) return firDetail(id);
  const o = await api("/api/overview");
  const p = new URLSearchParams(pref("fir.search") || "");
  app.innerHTML = `<h1>FIRs</h1>
    <div class="filters">
      <input type="search" id="q" placeholder="Search narrative, FIR id, phone or UPI" value="${esc(p.get("q") || "")}">
      <select id="district"><option value="">All districts</option>${o.districts.map((d) => `<option ${p.get("district") === d ? "selected" : ""}>${esc(d)}</option>`).join("")}</select>
      <select id="crime"><option value="">All crime types</option>${o.crime_types.map((c) => `<option value="${esc(c)}" ${p.get("crime_type") === c ? "selected" : ""}>${ct(c)}</option>`).join("")}</select>
      <select id="cl"><option value="">Clustered or not</option><option value="any" ${p.get("cluster") === "any" ? "selected" : ""}>In a gang</option><option value="none" ${p.get("cluster") === "none" ? "selected" : ""}>Not in a gang</option></select>
      <input type="date" id="from" value="${esc(p.get("date_from") || "")}" title="From"><input type="date" id="to" value="${esc(p.get("date_to") || "")}" title="To">
    </div>
    <div id="res"></div>`;
  const run = async () => {
    const qs = new URLSearchParams();
    const set = (k, v) => v && qs.set(k, v);
    set("q", $("#q").value.trim()); set("district", $("#district").value); set("crime_type", $("#crime").value);
    set("cluster", $("#cl").value); set("date_from", $("#from").value); set("date_to", $("#to").value);
    pref("fir.search", qs.toString());
    qs.set("limit", "200");
    const r = await api("/api/firs?" + qs);
    $("#res").innerHTML = `<p class="muted">${r.total} FIR(s)${r.total > r.items.length ? `, showing ${r.items.length}` : ""}</p>
      <div class="card scroll"><table><tr><th>FIR</th><th>Date</th><th>Station</th><th>Crime</th><th>Gang</th><th class="num">Loss</th><th>Narrative</th></tr>
      ${r.items.map((f) => `<tr class="click" data-href="#/firs/${encodeURIComponent(f.id)}"><td class="mono">${esc(f.id)}</td><td>${esc(f.date)}</td><td>${esc(f.station)}<div class="muted">${esc(f.district)}</div></td>
        <td>${ct(f.crime_type)}${isLLM(f.extraction_stage) ? ' <span class="tag llm">LLM</span>' : ""}</td><td>${f.cluster ? `<b>${f.cluster}</b>` : '<span class="muted">—</span>'}</td><td class="num">${inr(f.loss)}</td>
        <td class="muted" style="max-width:420px">${esc(f.snippet)}…</td></tr>`).join("")}</table></div>`;
  };
  let t; app.querySelectorAll(".filters input, .filters select").forEach((el) => el.addEventListener("input", () => { clearTimeout(t); t = setTimeout(run, 200); }));
  run();
};

async function firDetail(id) {
  const f = await api("/api/firs/" + encodeURIComponent(id));
  const ids = f.identifiers;
  const accused = f.accused.filter((a) => a.name);
  app.innerHTML = `<p><a href="#/firs">← all FIRs</a></p>
    <div class="rowflex"><div><h1 class="mono" style="font-size:20px">${esc(f.id)}</h1>
      <p class="sub">${ct(f.crime_type)}${f.ct_conf != null ? ` (${{ml_classifier: "trained classifier", llm: "LLM", rules: "keyword rules"}[f.ct_source] || "confidence"} ${f.ct_conf})` : ""} · ${esc(f.station)}, ${esc(f.district)} · occurred ${esc(f.occurred.replace("T", " "))} · reported after ${f.delay_h} h</p></div>
      <div>${f.cluster ? `<a class="tag strong" href="#/clusters/${encodeURIComponent(f.cluster_key)}">Gang ${esc(f.cluster)}</a>` : '<span class="tag">Not in a gang</span>'}
        <span class="tag ${isLLM(f.extraction_stage) ? "llm" : ""}">${isLLM(f.extraction_stage) ? "Extracted by " + esc(f.extraction_stage) : "Rule baseline"}</span></div></div>
    <div class="grid two">
      <div class="card"><h2>Narrative</h2><div class="narr">${highlight(f.narrative, f.evidence)}</div>
        <div class="legend"><span><span class="sw" style="background:var(--hl-id)"></span>identifier found by rules</span><span><span class="sw" style="background:var(--hl-quote)"></span>quote cited by the LLM</span></div>
        ${Object.keys(f.mo_slots).length ? `<h3>MO slots (LLM)</h3><table>${Object.entries(f.mo_slots).map(([k, v]) => `<tr><td class="muted">${esc(k.replace(/_/g, " "))}</td><td>${esc(v.value)}</td></tr>`).join("")}</table>` : ""}
      </div>
      <div class="card"><h2>Facts</h2><dl class="kv">
        <dt>Sections</dt><dd>${f.sections.map((s) => `<span class="tag">${esc(s)}</span>`).join("")}</dd>
        <dt>Victim</dt><dd>${esc(f.victim.name)} · ${esc(f.victim.gender)} ${f.victim.age ?? ""} · ${esc(f.victim.occupation)}<div class="muted">${esc(f.victim.area)}</div></dd>
        <dt>Accused</dt><dd>${accused.length ? accused.map((a) => `${esc(a.name)}${a.alias ? ` urf ${esc(a.alias)}` : ""}${a.father ? `, s/o ${esc(a.father)}` : ""} <span class="muted">(${esc(a.status)})</span>`).join("<br>") : '<span class="muted">Unknown</span>'}</dd>
        <dt>Property</dt><dd>${esc(f.property.type)} · ${inr(f.property.value_inr)}</dd>
        <dt>Phones</dt><dd class="mono">${ids.phones.join(", ") || "—"}</dd>
        <dt>UPI IDs</dt><dd class="mono">${ids.upis.join(", ") || "—"}</dd>
        <dt>Vehicles</dt><dd class="mono">${[...ids.vehicle_regs, ...ids.vehicle_last4.map((v) => "…" + v)].join(", ") || "—"}${ids.vehicle_desc ? ` <span class="muted">${esc(ids.vehicle_desc)}</span>` : ""}</dd>
        <dt>Language</dt><dd>${esc(f.language)}</dd>
        <dt>Officer</dt><dd>${esc(f.investigating_officer || "—")}</dd>
        <dt>Status</dt><dd>${esc(f.status.replace(/_/g, " "))}</dd></dl>
      </div>
    </div>
    <div class="card" style="margin-top:16px"><h2>Linked FIRs (${f.links.length})</h2>
      ${f.links.length ? `<table><tr><th>FIR</th><th class="num">Score</th><th>Tier</th><th>Evidence</th></tr>${f.links.map((l) => { const o = l.a === f.id ? l.b : l.a;
        return `<tr><td>${firLink(o)}</td><td class="num">${l.score.toFixed(2)}</td><td>${tierTag(l.tier)}</td><td>${evList(l.evidence)}</td></tr>`; }).join("")}</table>` : `<p class="muted">No other FIR shares hard evidence with this one.</p>`}
      ${f.suggested_for.length ? `<p>Suggested for gang ${f.suggested_for.map((s) => `<a href="#/clusters/${encodeURIComponent(s.cluster_key)}">${esc(s.cluster)}</a> (MO ${s.mo_sim})`).join(", ")} — waiting in the <a href="#/review">review queue</a>.</p>` : ""}
    </div>
    <div class="card" style="margin-top:16px"><h2>Extraction history</h2><table><tr><th>#</th><th>Stage</th><th>By</th><th>Result</th><th>When</th></tr>
      ${f.extraction_history.map((e) => `<tr><td>${e.version}</td><td>${esc(e.stage)}</td><td>${esc(e.produced_by)}</td><td>${e.accepted ? '<span class="tag ok">accepted</span>' : `<span class="tag bad">rejected</span><div class="muted" style="font-size:12px">${e.reasons_json.map(esc).join("<br>")}</div>`}</td><td class="muted">${esc(new Date(e.created_at).toLocaleString())}</td></tr>`).join("")}
    </table></div>`;
}

views.activity = async () => {
  const a = await api("/api/activity");
  app.innerHTML = `<h1>Activity</h1><p class="sub">Every write is audit-logged. Results are versioned and never edited in place.</p>
    <div class="grid two">
      <div class="card"><h2>Engine runs</h2><div class="scroll"><table><tr><th>Run</th><th>When</th><th class="num">Gangs</th><th class="num">Links</th><th>Extractions</th><th class="num">Decisions</th></tr>
        ${a.runs.map((r) => `<tr><td>v${r.version}</td><td class="muted">${esc(new Date(r.created_at).toLocaleString())}</td><td class="num">${r.clusters}</td><td class="num">${r.links.total}</td><td>${Object.entries(r.extraction_stages).map(([k, v]) => `<span class="tag">${esc(k)} ${v}</span>`).join("")}</td><td class="num">${r.decisions_applied}</td></tr>`).join("")}</table></div></div>
      <div class="card"><h2>Investigator decisions</h2>${a.decisions.length ? `<table><tr><th>What</th><th>Decision</th><th>By</th><th>Reason</th></tr>
        ${a.decisions.map((d) => `<tr><td>${esc(d.entity_type)}<div class="mono" style="font-size:11.5px">${esc(d.entity_id)}</div></td><td><span class="tag ${d.decision === "confirmed" ? "ok" : "bad"}">${esc(d.decision)}</span></td><td>${esc(d.analyst)}</td><td class="muted">${esc(d.reason)}</td></tr>`).join("")}</table>` : '<p class="muted">No decisions yet.</p>'}</div>
    </div>
    <div class="card" style="margin-top:16px"><h2>Audit log (latest 50)</h2><div class="scroll"><table><tr><th>When</th><th>Action</th><th>Target</th><th>OK</th><th>Actor</th><th>Details</th></tr>
      ${a.audit.map((r) => `<tr><td class="muted">${esc(new Date(r.created_at).toLocaleString())}</td><td>${esc(r.action)}</td><td class="mono">${esc(r.target)}</td><td>${r.ok ? "✓" : '<span class="err">✗</span>'}</td><td>${esc(r.actor)}</td><td class="muted mono" style="font-size:11.5px;max-width:380px;word-break:break-word">${esc(r.details ? JSON.stringify(r.details).slice(0, 220) : "")}</td></tr>`).join("")}
    </table></div></div>`;
};

// ---------------------------------------------------------------- model page (status + jobs)
let pollTimer = null;
const stopPolling = () => { clearTimeout(pollTimer); pollTimer = null; };
const fmtSecs = (s) => s == null ? "—" : s < 90 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
const jobRunning = (j) => j && (j.status === "starting" || j.status === "running");

function jobPanel(j) {
  if (!j) return `<p class="muted">No model job has run since the server started.</p>`;
  const total = j.total ?? 0, done = j.processed;
  const pct = total ? Math.round((100 * done) / total) : 0;
  const times = j.log.map((l) => l.seconds).filter((x) => x != null);
  const avg = times.length ? times.reduce((a, b) => a + b, 0) / times.length : null;
  const eta = jobRunning(j) && avg && total ? avg * (total - done) : null;
  const title = j.kind === "extract" ? "Extraction" : "Station summaries";
  const statusTag = { running: "review", starting: "review", done: "ok", failed: "bad", cancelled: "" }[j.status] || "";
  return `
    <div class="rowflex"><div><b>${title}</b> <span class="muted">with ${esc(j.params.model)}</span></div>
      <span class="tag ${statusTag}">${esc(j.status)}${j.status_note && jobRunning(j) ? " · " + esc(j.status_note) : ""}</span></div>
    <div class="meter" style="height:10px;margin:12px 0 6px" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
    <div class="rowflex" style="font-size:13px"><span><b>${done}</b> of ${j.total ?? "…"} done · <span class="tag ok">${j.accepted} accepted</span> <span class="tag bad">${j.rejected} rejected</span></span>
      <span class="muted">${jobRunning(j) ? (eta != null ? "about " + fmtSecs(eta) + " left" : "estimating…") : "took " + fmtSecs(j.seconds)}</span></div>
    ${jobRunning(j) && j.current ? `<p class="muted" style="margin:8px 0 0">Working on <span class="mono">${esc(j.current)}</span></p>` : ""}
    ${j.error ? `<p class="err">${esc(j.error)}</p>` : ""}
    ${j.result && j.result.relinked ? `<p>Re-linked: run v${j.result.relinked.version}, ${j.result.relinked.clusters} gangs, ${j.result.relinked.links.total} links.</p>` : ""}
    ${j.result && j.result.skipped_after_failures ? `<p class="muted">${j.result.skipped_after_failures} FIR(s) skipped because the model already failed them; tick "retry failed FIRs" to try again.</p>` : ""}
    ${jobRunning(j) ? `<div class="actions"><button class="reject" id="cancel-job">Cancel after current item</button></div>` : ""}
    ${j.log.length ? `<h3>Recent items</h3><div class="scroll"><table><tr><th>Item</th><th>Result</th><th class="num">Time</th><th>Note</th></tr>
      ${[...j.log].reverse().map((l) => `<tr><td class="mono">${j.kind === "extract" ? firLink(l.item) : esc(l.item)}</td>
        <td>${l.ok ? '<span class="tag ok">accepted</span>' : '<span class="tag bad">rejected</span>'}</td>
        <td class="num">${l.seconds != null ? Math.round(l.seconds) + " s" : ""}</td><td class="muted" style="max-width:460px">${esc(l.note)}</td></tr>`).join("")}</table></div>` : ""}`;
}

views.model = async () => {
  const [s, hist, ref, mdl] = await Promise.all([api("/api/system"), api("/api/jobs"), api("/api/form-reference"), api("/api/models")]);
  const o = s.ollama, j = s.job, running = jobRunning(j);
  const models = o.models || [];
  const districts = Object.keys(ref.districts);
  const modelSelect = (id) => `<select id="${id}">${(models.length ? models : [o.model]).map((m) => `<option ${m === o.model ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>`;
  app.innerHTML = `
    <h1>Language model</h1>
    <p class="sub">The model reads FIR narratives and extracts the crime type and MO details. Every answer is checked by the validator; rejected answers go back to the model once with the reasons. FIRs it cannot do keep the rule-based extraction.</p>
    <div class="grid kpis">
      <div class="card kpi"><div class="l">Ollama</div><div class="v" style="font-size:20px">${o.reachable ? '<span class="tag ok">● running</span>' : '<span class="tag bad">● not running</span>'}</div>
        <div class="s">${o.reachable ? esc(o.host) : "Start the Ollama app or run <code>ollama serve</code>"}</div></div>
      <div class="card kpi"><div class="l">Model</div><div class="v" style="font-size:20px">${esc(o.model)}</div>
        <div class="s">${o.reachable ? (o.model_available ? "downloaded" : `not downloaded: <code>ollama pull ${esc(o.model)}</code>`) : "—"} · context ${s.num_ctx}</div></div>
      <div class="card kpi"><div class="l">Extracted by the model</div><div class="v">${s.firs.extracted}<span class="muted" style="font-size:16px"> / ${s.firs.total}</span></div></div>
      <div class="card kpi"><div class="l">Waiting for the model</div><div class="v">${s.firs.ready_for_llm}</div><div class="s">${s.firs.failed_llm} more failed twice (rule baseline kept)</div></div>
      <div class="card kpi"><div class="l">Last engine run</div><div class="v">${s.last_run ? "v" + s.last_run.version : "—"}</div>
        <div class="s">${s.last_run ? esc(new Date(s.last_run.created_at).toLocaleString()) : ""}${s.pending_rerun ? ` · ${s.pending_rerun} decision(s) not applied yet` : ""}</div></div>
    </div>
    <div class="grid two">
      <div class="card"><h2>Run extraction</h2>
        <div class="filters" style="margin-bottom:8px">
          <label>FIRs <input type="number" id="x-n" min="1" max="5000" value="${Math.max(1, Math.min(20, s.firs.ready_for_llm || 20))}" style="width:90px"></label>
          <label>Model ${modelSelect("x-model")}</label>
          <label>Tries <select id="x-att"><option>1</option><option selected>2</option><option>3</option></select></label>
          <label><input type="checkbox" id="x-retry"> retry failed FIRs</label>
        </div>
        <p class="muted" style="margin:0 0 10px">About 25–60 s per FIR on a laptop GPU. Linking re-runs automatically when the batch ends.</p>
        <div class="actions"><button id="x-go" ${running || !o.reachable ? "disabled" : ""}>Start extraction</button>
          <button class="ghost" id="relink" ${running ? "disabled" : ""}>Re-run linking only</button></div>
      </div>
      <div class="card"><h2>Write station summaries</h2>
        <div class="filters" style="margin-bottom:8px">
          <label>District <select id="s-d"><option value="">All districts</option>${districts.map((d) => `<option>${esc(d)}</option>`).join("")}</select></label>
          <label>Model ${modelSelect("s-model")}</label>
        </div>
        <p class="muted" style="margin:0 0 10px">A summary is rejected if it contains any number the engine did not compute.</p>
        <div class="actions"><button id="s-go" ${running || !o.reachable ? "disabled" : ""}>Write summaries</button></div>
      </div>
    </div>
    <div class="card" style="margin-top:16px"><h2>${running ? "Running job" : "Latest job"}</h2><div id="job-panel">${jobPanel(j)}</div></div>
    ${modelsCard(mdl)}
    ${hist.length > 1 ? `<div class="card" style="margin-top:16px"><h2>Jobs since the server started</h2><div class="scroll"><table>
      <tr><th>Started</th><th>Job</th><th>Model</th><th>Status</th><th class="num">Done</th><th class="num">Accepted</th><th class="num">Time</th></tr>
      ${hist.map((h) => `<tr><td class="muted">${esc(new Date(h.started_at).toLocaleTimeString())}</td><td>${h.kind}</td><td>${esc(h.params.model)}</td><td>${esc(h.status)}</td>
        <td class="num">${h.processed}/${h.total ?? "?"}</td><td class="num">${h.accepted}</td><td class="num">${fmtSecs(h.seconds)}</td></tr>`).join("")}</table></div></div>` : ""}`;

  const start = async (url, body, btn) => {
    btn.disabled = true;
    try { await post(url, body); toast("Job started"); refreshStatusDot(); views.model(); }
    catch (e) { toast("Could not start: " + e.message, 6000); btn.disabled = false; }
  };
  $("#x-go").onclick = (e) => start("/api/jobs/extract", { n: +$("#x-n").value || 1, model: $("#x-model").value,
    attempts: +$("#x-att").value, retry_failed: $("#x-retry").checked }, e.target);
  $("#s-go").onclick = (e) => start("/api/jobs/summarize", { district: $("#s-d").value || null, model: $("#s-model").value }, e.target);
  $("#relink").onclick = async (e) => {
    e.target.disabled = true;
    try { const r = await post("/api/run", {}); toast(`Re-linked: run v${r.version}, ${r.clusters.length} gangs`); views.model(); }
    catch (err) { toast("Error: " + err.message); e.target.disabled = false; }
  };
  const wireCancel = () => {
    const b = $("#cancel-job");
    if (b) b.onclick = async () => { b.disabled = true; try { await post(`/api/jobs/${j.id}/cancel`, {}); toast("Cancelling after the current item"); } catch (err) { toast(err.message); } };
  };
  wireCancel();

  if (running) {
    const tick = async () => {
      if (location.hash.split("/")[1] !== "model") return;
      try {
        const cur = await api(`/api/jobs/${j.id}`);
        if (jobRunning(cur)) { $("#job-panel").innerHTML = jobPanel(cur); wireCancel(); pollTimer = setTimeout(tick, 2000); }
        else { toast(`${cur.kind === "extract" ? "Extraction" : "Summaries"} ${cur.status}: ${cur.accepted} accepted, ${cur.rejected} rejected`, 5000); refreshStatusDot(); views.model(); }
      } catch { pollTimer = setTimeout(tick, 4000); }
    };
    pollTimer = setTimeout(tick, 1500);
  }
};

function weightsChart(weights) {
  const ws = weights.filter((w) => Math.abs(w.coef) >= 0.005);
  const max = Math.max(...ws.map((w) => Math.abs(w.coef)), 0.01);
  const rowH = 24, W = 560, LW = 230, mid = LW + (W - LW) / 2, half = (W - LW) / 2 - 44, H = ws.length * rowH + 8;
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Learned weights of the link model">
    <line x1="${mid}" x2="${mid}" y1="0" y2="${H}" stroke="var(--grid)"/>
    ${ws.map((w, i) => {
      const len = Math.max(2, (half * Math.abs(w.coef)) / max), y = i * rowH + 6, pos = w.coef > 0;
      const x = pos ? mid : mid - len;
      return `<g data-tip="<b>${esc(w.label)}</b><br>weight ${w.coef > 0 ? "+" : ""}${w.coef.toFixed(2)} (${pos ? "raises" : "lowers"} the probability)">
        <text x="${LW - 8}" y="${y + 12}" text-anchor="end">${esc(w.label)}</text>
        <rect x="${x}" y="${y}" width="${len}" height="14" rx="4" fill="${pos ? "var(--series)" : "var(--warn)"}"/>
        <text x="${pos ? mid + len + 6 : mid - len - 6}" y="${y + 12}" text-anchor="${pos ? "start" : "end"}">${w.coef > 0 ? "+" : "−"}${Math.abs(w.coef).toFixed(2)}</text>
        <rect x="0" y="${y - 4}" width="${W}" height="${rowH}" fill="transparent"/></g>`;
    }).join("")}
  </svg>`;
}

function modelsCard(m) {
  const lm = m.link_model, cc = m.crime_classifier;
  if (!lm.active && !cc.metrics) return `<div class="card" style="margin-top:16px"><h2>Trained models</h2><p class="muted">No trained models yet. Run <code>python -m src.eval.train_models</code>.</p></div>`;
  const a = lm.metrics && lm.metrics.heldout_all_pairs, nh = lm.metrics && lm.metrics.heldout_no_hard_evidence_pairs;
  const p10 = nh ? Object.keys(nh).find((k) => k.startsWith("precision_top") && k.endsWith("_model")) : null;
  const cm = cc.metrics;
  return `<div class="card" style="margin-top:16px"><h2>Trained models</h2>
    <p class="muted" style="margin-top:0">Both are trained on the development set only and tested once on the held-out set they never saw. Retrain with <code>python -m src.eval.train_models</code>.</p>
    <div class="grid two">
      <div><h3>Link model: logistic regression</h3>
        <p style="font-size:13px;margin-top:0">Estimates how likely two FIRs are the same gang, from ${lm.weights.length} pair features. It <b>ranks and explains</b> review items; it never creates a link on its own. Trained on ${lm.metrics.dev_pairs} pairs (${lm.metrics.dev_positive} same-gang).</p>
        <table><tr><th>Held-out test (${lm.metrics.heldout_pairs} pairs)</th><th class="num">Trained model</th><th class="num">Hand-set weights</th></tr>
          <tr><td>Ranking quality (AUC)</td><td class="num"><b>${a.auc_model}</b></td><td class="num">${a.auc_handset}</td></tr>
          <tr><td>Average precision</td><td class="num"><b>${a.ap_model}</b></td><td class="num">${a.ap_handset}</td></tr>
          ${nh ? `<tr><td>Pairs with no hard evidence: AUC</td><td class="num"><b>${nh.auc_model}</b></td><td class="num">${nh.auc_mo_similarity} <span class="muted">(MO only)</span></td></tr>
          <tr><td>…correct in the top ${p10.match(/\d+/)[0]}</td><td class="num"><b>${pct(nh[p10])}</b></td><td class="num">${pct(nh[p10.replace("_model", "_mo_similarity")])}</td></tr>` : ""}
        </table>
        <h3>What it learned</h3>${weightsChart(lm.weights)}
        <p class="legend" style="margin-top:4px"><span><span class="sw" style="background:var(--series)"></span>raises the probability</span><span><span class="sw" style="background:var(--warn)"></span>lowers it</span><span>features scaled; 0 = no examples in training data</span></p>
      </div>
      <div><h3>Crime classifier: TF-IDF + logistic regression</h3>
        <p style="font-size:13px;margin-top:0">Reads sections, property and narrative (character n-grams, so it copes with Hinglish and spelling). ${cc.active ? "In use for every FIR the LLM has not read." : "Not in use (keyword rules active)."}</p>
        ${cm ? `<table><tr><th>Held-out crime type (${cm.n} FIRs)</th><th class="num">Accuracy</th></tr>
          <tr><td><b>Trained classifier</b></td><td class="num"><b>${pct(cm.heldout_accuracy_classifier)}</b></td></tr>
          <tr><td>Same model, narrative only</td><td class="num">${pct(cm.heldout_accuracy_narrative_only)}</td></tr>
          <tr><td>Keyword rules</td><td class="num">${pct(cm.heldout_accuracy_rules)}</td></tr>
          ${Object.entries(cm.by_language).map(([k, v]) => `<tr><td class="muted">${esc(k)} (${v.n} FIRs): classifier vs rules</td><td class="num">${pct(v.classifier)} vs ${pct(v.rules)}</td></tr>`).join("")}
        </table>` : ""}
      </div>
    </div></div>`;
}

// ---------------------------------------------------------------- add FIRs page
views.add = async () => {
  const ref = await api("/api/form-reference");
  const dists = Object.keys(ref.districts);
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10); // local date
  const field =(label, html, hint = "") => `<label class="fld"><span>${label}</span>${html}${hint ? `<small class="muted">${hint}</small>` : ""}</label>`;
  app.innerHTML = `
    <h1>Add FIRs</h1>
    <p class="sub">New FIRs are validated, stored, rule-extracted and linked straight away. Run the language model on them from the <a href="#/model">Model</a> page. Use only fictional data.</p>
    <div class="grid two">
      <div class="card"><h2>Upload a file</h2>
        <p class="muted" style="margin-top:0">A JSON array of FIR records in the same format as <code>src/data/firs.json</code>. Existing FIR ids are never overwritten.</p>
        <input type="file" id="file" accept=".json,application/json">
        <p id="file-info" class="muted"></p>
        <div class="actions"><button id="upload" disabled>Validate and add</button></div>
      </div>
      <div class="card"><h2>What gets checked</h2><ul class="ev" style="font-size:13px">
        <li>Required fields, valid dates (not in the future, reported after occurred) and HH:MM times</li>
        <li>District and police station exist in the gazetteer</li>
        <li>Complainant name, sensible age, property type and value</li>
        <li>Narrative of at least 30 characters; FIR id not already used</li>
        <li>Accused names like "Unknown" are stored as unknown and never used for linking</li></ul></div>
    </div>
    <div id="import-result"></div>
    <div class="card" style="margin-top:16px"><h2>Enter one FIR</h2>
      <form id="fir-form" class="form-grid" autocomplete="off">
        ${field("District", `<select name="district" required>${dists.map((d) => `<option>${esc(d)}</option>`).join("")}</select>`)}
        ${field("Police station", `<select name="police_station" required></select>`)}
        ${field("Date occurred", `<input type="date" name="date_occurred" max="${today}" required>`)}
        ${field("Time occurred", `<input type="time" name="time_occurred">`)}
        ${field("Date reported", `<input type="date" name="date_reported" max="${today}" value="${today}" required>`)}
        ${field("Time reported", `<input type="time" name="time_reported">`)}
        ${field("FIR id", `<input name="fir_id" required maxlength="40" class="mono">`, "suggested automatically; you can change it")}
        ${field("Language", `<select name="language">${ref.languages.map((l) => `<option ${l === "en" ? "selected" : ""}>${l}</option>`).join("")}</select>`)}
        <fieldset class="span2"><legend>Sections</legend><div class="checks">${ref.sections.map((s) => `<label title="${esc(s.description)}"><input type="checkbox" name="sections" value="${esc(s.section)}"> ${esc(s.section)}</label>`).join("")}</div></fieldset>
        <fieldset class="span2"><legend>Complainant</legend><div class="form-grid">
          ${field("Name", `<input name="c_name" required>`)}
          ${field("Age", `<input type="number" name="c_age" min="1" max="119">`)}
          ${field("Gender", `<select name="c_gender"><option value="F">F</option><option value="M">M</option><option value="O">Other</option></select>`)}
          ${field("Occupation", `<input name="c_occupation">`)}
          ${field("Address", `<input name="c_address">`)}
          ${field("Phone", `<input name="c_phone" inputmode="tel">`)}</div></fieldset>
        <fieldset class="span2"><legend>Accused (leave the name empty if unknown)</legend><div class="form-grid">
          ${field("Name", `<input name="a_name">`)}
          ${field("Alias", `<input name="a_alias">`)}
          ${field("Father's name", `<input name="a_father">`)}
          ${field("Phone", `<input name="a_phone" inputmode="tel">`)}
          ${field("Status", `<select name="a_status">${ref.accused_status.map((s) => `<option ${s === "unknown" ? "selected" : ""}>${s}</option>`).join("")}</select>`)}</div></fieldset>
        ${field("Property", `<input name="p_type" required placeholder="e.g. cash (online transfer)">`)}
        ${field("Value (Rs)", `<input type="number" name="p_value" min="0" step="1">`)}
        <label class="fld span2"><span>Narrative</span><textarea name="narrative" rows="5" required minlength="30" placeholder="What happened, in English or Hinglish. Include any phone numbers, UPI IDs and vehicle numbers mentioned."></textarea><small class="muted" id="narr-count">0 characters</small></label>
        <div class="actions span2"><button type="submit" id="add-one">Add FIR</button><button type="reset" class="ghost">Clear</button></div>
      </form>
    </div>`;

  // ---- file upload
  let fileRecords = null;
  $("#file").onchange = async (e) => {
    const f = e.target.files[0]; fileRecords = null; $("#upload").disabled = true;
    if (!f) return;
    try {
      const data = JSON.parse(await f.text());
      fileRecords = Array.isArray(data) ? data : Array.isArray(data.firs) ? data.firs : null;
      if (!fileRecords) throw new Error("expected a JSON array of FIRs");
      $("#file-info").textContent = `${f.name}: ${fileRecords.length} record(s) ready to validate`;
      $("#upload").disabled = !fileRecords.length;
    } catch (err) { $("#file-info").innerHTML = `<span class="err">Could not read ${esc(f.name)}: ${esc(err.message)}</span>`; }
  };
  const showResult = (r) => {
    const bad = r.results.filter((x) => !x.ok), good = r.results.filter((x) => x.ok);
    $("#import-result").innerHTML = `<div class="card" style="margin-top:16px"><h2>Result</h2>
      <p><span class="tag ok">${r.accepted} added</span> <span class="tag bad">${r.rejected} rejected</span>
      ${r.run_version ? ` · linked in run v${r.run_version}` : ""}${r.accepted ? ` · <a href="#/model">run the model on them →</a>` : ""}</p>
      ${good.length ? `<p>${good.slice(0, 40).map((x) => firLink(x.fir_id)).join(" ")}${good.length > 40 ? " …" : ""}</p>` : ""}
      ${bad.length ? `<div class="scroll"><table><tr><th>FIR id</th><th>Problems</th></tr>${bad.map((x) => `<tr><td class="mono">${esc(x.fir_id ?? "(none)")}</td><td>${x.reasons.map(esc).join("<br>")}</td></tr>`).join("")}</table></div>` : ""}</div>`;
    $("#import-result").scrollIntoView({ behavior: "smooth" });
  };
  const send = async (records, btn) => {
    btn.disabled = true;
    try { const r = await post("/api/firs/import", { firs: records, relink: true, analyst: analystInput.value.trim() || "analyst" }); showResult(r); return r; }
    catch (err) { toast("Error: " + err.message, 6000); }
    finally { btn.disabled = false; }
  };
  $("#upload").onclick = (e) => fileRecords && send(fileRecords, e.target);

  // ---- single FIR form
  const form = $("#fir-form");
  const stationSel = form.elements.police_station;
  const fillStations = () => { stationSel.innerHTML = ref.districts[form.elements.district.value].map((s) => `<option>${esc(s)}</option>`).join(""); };
  let idTouched = false;
  form.elements.fir_id.addEventListener("input", () => (idTouched = true));
  const suggestId = async () => {
    if (idTouched) return;
    const q = new URLSearchParams({ district: form.elements.district.value, station: stationSel.value, date: form.elements.date_occurred.value || today });
    try { form.elements.fir_id.value = (await api("/api/firs-next-id?" + q)).fir_id; } catch { /* leave empty */ }
  };
  form.elements.district.onchange = () => { fillStations(); suggestId(); };
  stationSel.onchange = suggestId;
  form.elements.date_occurred.onchange = suggestId;
  form.elements.narrative.oninput = (e) => ($("#narr-count").textContent = `${e.target.value.trim().length} characters`);
  form.addEventListener("reset", () => setTimeout(() => { idTouched = false; fillStations(); suggestId(); }, 0));
  fillStations(); suggestId();

  form.onsubmit = async (e) => {
    e.preventDefault();
    const v = (n) => form.elements[n].value.trim();
    const num = (n) => (v(n) === "" ? null : Number(v(n)));
    const rec = {
      fir_id: v("fir_id"), district: v("district"), police_station: v("police_station"),
      date_occurred: v("date_occurred"), time_occurred: v("time_occurred") || null,
      date_reported: v("date_reported"), time_reported: v("time_reported") || null,
      sections: [...form.querySelectorAll('input[name="sections"]:checked')].map((x) => x.value),
      complainant: { name: v("c_name"), age: num("c_age"), gender: v("c_gender"), occupation: v("c_occupation") || null,
                     address: v("c_address") || null, phone: v("c_phone") || null },
      accused: [{ name: v("a_name") || "Unknown", alias: v("a_alias") || null, father_name: v("a_father") || null,
                  phone: v("a_phone") || null, status: v("a_name") ? v("a_status") : "unknown" }],
      property: { type: v("p_type"), value_inr: num("p_value") },
      language: v("language"), narrative: v("narrative"),
    };
    const r = await send([rec], $("#add-one"));
    if (r && r.accepted) { toast(`${rec.fir_id} added`); form.reset(); }
  };
};

// ---------------------------------------------------------------- header status
async function refreshStatusDot() {
  try {
    const s = await api("/api/system");
    const el = $("#model-dot"), j = s.job;
    if (jobRunning(j)) { el.className = "dot busy"; el.title = `Model job running: ${j.processed}/${j.total ?? "?"}`; }
    else if (s.ollama.reachable) { el.className = "dot on"; el.title = `Ollama running (${s.ollama.model})`; }
    else { el.className = "dot off"; el.title = "Ollama is not running"; }
  } catch { /* ignore */ }
}
setInterval(refreshStatusDot, 15000);

// ---------------------------------------------------------------- router
document.addEventListener("click", (e) => {
  const row = e.target.closest("[data-href]");
  if (row && !e.target.closest("a, button, input")) location.hash = row.dataset.href;
});

async function refreshBadge() {
  try {
    const q = await api("/api/review");
    const n = q.links.length + q.suggestions.length, b = $("#review-count");
    b.textContent = n; b.hidden = n === 0;
  } catch { /* ignore */ }
}

let routeSeq = 0;
async function route() {
  stopPolling();
  const [, name = "overview", arg] = location.hash.split("/").map(decodeURIComponent);
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.r === name));
  const view = views[name] || views.overview;
  // Replace the previous page with a loading note if this one takes a moment,
  // so a slow page never looks like a click that did nothing.
  const seq = ++routeSeq;
  const pending = setTimeout(() => {
    if (seq === routeSeq) {
      app.setAttribute("aria-busy", "true");
      app.innerHTML = `<p class="muted loading">Loading…</p>`;
    }
  }, 200);
  try {
    await view(arg);
  } catch (e) {
    app.innerHTML = `<div class="card"><h2 class="err">Could not load this page</h2><p>${esc(e.message)}</p>
      <p class="muted">If the store is empty, run <code>python -m src.pipeline</code> first.</p></div>`;
  } finally {
    clearTimeout(pending);
    app.removeAttribute("aria-busy");
  }
  refreshBadge();
  refreshStatusDot();
  scrollTo(0, 0);
}
addEventListener("hashchange", route);
route();
