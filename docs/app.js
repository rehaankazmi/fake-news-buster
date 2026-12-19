/* Fake News Buster front end: plain JS, no build step. Reads data/claims.json. */
const V = {
  false:        {label: "False",        icon: "✕", desc: "Contradicted by reliable evidence."},
  misleading:   {label: "Misleading",   icon: "!", desc: "Some truth, but missing context, cherry-picked, or implies something false."},
  mostly_true:  {label: "Mostly true",  icon: "≈", desc: "Accurate, but needs a small clarification."},
  true:         {label: "True",         icon: "✓", desc: "Accurate, nothing important missing."},
  unverifiable: {label: "Unverifiable", icon: "?", desc: "No reliable public evidence either way."},
};
const ORDER = ["false", "misleading", "mostly_true", "true", "unverifiable"];
const COLOR = {true: "var(--v-true)", mostly_true: "var(--v-mostly)", misleading: "var(--v-mis)", false: "var(--v-false)", unverifiable: "var(--v-unv)"};
const KIND = {politician: "Politician / party", tv: "TV channel", submitted: "Submitted"};
const state = {claims: [], meta: null, sample: false, verdict: "", q: "", kind: "", range: 7};
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const safeUrl = (u) => /^https?:\/\//i.test(u || "") ? u : "";

async function getJSON(path) {
  try { const r = await fetch(path, {cache: "no-store"}); return r.ok ? await r.json() : null; } catch { return null; }
}

async function load() {
  let claims = window.BUSTER_DATA || await getJSON("data/claims.json") || [];
  state.meta = await getJSON("data/meta.json");
  if (!claims.length) {
    claims = window.BUSTER_SAMPLE || await getJSON("data/sample.json") || [];
    state.sample = claims.length > 0;
    state.range = 0; $("#f-range").value = "0";
  }
  state.claims = claims;
  if (state.sample) {
    const b = $("#banner");
    b.hidden = false;
    b.textContent = "No real fact-checks yet. The cards below are made-up samples that show the layout. Real checks appear after the first daily scan.";
  }
  renderChips(); renderFeed(); renderBoard(); renderAbout(); renderFoot();
  if (location.hash.length > 1) focusCard(location.hash.slice(1));
}

function inRange(c, days) {
  if (!days) return true;
  const t = Date.parse(c.checked_at || c.published);
  return !isNaN(t) && Date.now() - t <= days * 864e5;
}

function filtered() {
  const q = state.q.toLowerCase();
  return state.claims.filter((c) =>
    inRange(c, state.range) &&
    (!state.verdict || c.verdict === state.verdict) &&
    (!state.kind || c.source_kind === state.kind) &&
    (!q || [c.claim_en, c.quote_original, c.speaker, c.source_name, c.speaker_party, c.topic, c.headline]
      .join(" ").toLowerCase().includes(q)));
}

function renderStats(list) {
  const n = list.length, bad = list.filter((c) => c.verdict === "false" || c.verdict === "misleading").length;
  const rep = list.reduce((a, c) => a + (c.mentions?.length || 0), 0);
  const srcs = new Set(list.map((c) => c.source_name)).size;
  $("#stats").innerHTML = [
    [n, "claims checked"],
    [n ? Math.round((bad / n) * 100) + "%" : "–", "false or misleading"],
    [rep, "repeats spotted elsewhere"],
    [srcs, "channels and speakers"],
  ].map(([b, s]) => `<div class="stat"><b>${b}</b><span>${s}</span></div>`).join("");
}

function renderChips() {
  const all = [["", "All ratings"], ...ORDER.map((k) => [k, V[k].label])];
  $("#chips").innerHTML = all.map(([k, l]) =>
    `<button class="chip ${state.verdict === k ? "on" : ""}" data-v="${k}">${k ? `<span class="dot" style="background:${COLOR[k]}"></span>` : ""}${l}</button>`).join("");
}

function when(iso) {
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleDateString("en-IN", {day: "numeric", month: "short", year: "numeric"});
}

function card(c) {
  const v = V[c.verdict] || V.unverifiable;
  const watch = safeUrl(c.watch_url);
  const srcs = (c.sources || []).filter((s) => safeUrl(s.url)).map((s) =>
    `<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title || s.url)}</a>${s.publisher ? ` · ${esc(s.publisher)}` : ""}</li>`).join("");
  const pfc = (c.prior_fact_checks || []).filter((p) => safeUrl(p.url)).map((p) =>
    `<li><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.publisher)}</a>: ${esc(p.verdict)}</li>`).join("");
  const reps = (c.mentions || []);
  const who = [c.speaker, c.speaker_role, c.speaker_party && c.speaker_party !== "Unknown" ? c.speaker_party : ""].filter(Boolean).map(esc).join(", ");
  return `<article class="card${state.sample ? " is-sample" : ""}" id="${esc(c.id)}">
    ${state.sample ? '<span class="sample">SAMPLE</span>' : ""}
    <div class="meta"><span class="badge ${esc(c.verdict)}">${v.icon} ${v.label}</span>
      <span class="kind">${esc(KIND[c.source_kind] || "")}</span>·<span>${esc(c.source_name)}</span>·<span>${when(c.published)}</span>
      ${c.topic ? `·<span>${esc(c.topic)}</span>` : ""}</div>
    <p class="claim">“${esc(c.claim_en)}”</p>
    ${c.quote_original && c.quote_original !== c.claim_en ? `<p class="quote" lang="hi">${esc(c.quote_original)}</p>` : ""}
    <div class="who">${who}${c.timestamp ? ` · at ${esc(c.timestamp)}` : ""}</div>
    <p class="headline"><b>${esc(c.headline)}</b></p>
    ${c.what_is_true ? `<div class="truth"><b>What's accurate:</b> ${esc(c.what_is_true)}</div>` : ""}
    <details><summary>Why, and sources</summary>
      <p class="expl">${esc(c.explanation)}</p>
      ${srcs ? `<b>Sources</b><ul class="srcs">${srcs}</ul>` : ""}
      ${pfc ? `<b>Other fact-checkers</b><ul class="srcs">${pfc}</ul>` : ""}
      <p class="rep">Confidence: ${esc(c.confidence || "–")} · Checked ${when(c.checked_at)} by AI; read the sources before relying on it.</p>
    </details>
    ${reps.length ? `<div class="rep">Also said ${reps.length}× elsewhere: ${reps.slice(0, 4).map((m) => safeUrl(m.watch_url || m.url) ? `<a href="${esc(m.watch_url || m.url)}" target="_blank" rel="noopener">${esc(m.source_name)}</a>` : esc(m.source_name)).join(", ")}</div>` : ""}
    <div class="actions">
      ${watch ? `<a class="btn" href="${esc(watch)}" target="_blank" rel="noopener">▶ ${c.video_id ? "Watch the moment" : "Open source"}</a>` : ""}
      <a class="btn wa" href="https://wa.me/?text=${encodeURIComponent(shareText(c))}" target="_blank" rel="noopener">Share on WhatsApp</a>
      <button class="btn" data-copy="${esc(c.id)}">Copy link</button>
    </div>
  </article>`;
}

function renderFeed() {
  const list = filtered();
  renderStats(list);
  $("#feed").innerHTML = list.length ? list.map(card).join("") :
    `<div class="empty">No fact-checks match. Try a wider date range or clear the filters.</div>`;
}

function shareText(c) {
  const v = V[c.verdict] || V.unverifiable;
  const url = location.href.split("#")[0] + "#" + c.id;
  return `${v.icon} ${v.label.toUpperCase()}: "${c.claim_en}"\n— ${c.speaker || ""}, ${c.source_name}\n\n${c.headline}\n\nSources and details: ${url}`;
}

function focusCard(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({behavior: "smooth", block: "center"});
  el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 2500);
}

/* Scorecard: one stacked bar per speaker/channel/party, verdict segments in fixed order. */
function renderBoard() {
  const g = $("#b-group").value, days = +$("#b-range").value;
  const groups = {};
  for (const c of state.claims) {
    if (!inRange(c, days)) continue;
    const k = (c[g] || "Unknown").trim() || "Unknown";
    const row = groups[k] ||= {total: 0};
    row[c.verdict] = (row[c.verdict] || 0) + 1; row.total++;
  }
  const rows = Object.entries(groups).sort((a, b) =>
    ((b[1].false || 0) + (b[1].misleading || 0)) - ((a[1].false || 0) + (a[1].misleading || 0)) || b[1].total - a[1].total).slice(0, 30);
  $("#legend").innerHTML = ORDER.map((k) => `<span><span class="dot" style="background:${COLOR[k]}"></span>${V[k].label}</span>`).join("");
  $("#board").innerHTML = rows.length ? rows.map(([name, r]) => `<div class="row">
      <div class="name" title="${esc(name)}">${esc(name)}</div>
      <div class="bar">${ORDER.filter((k) => r[k]).map((k) =>
        `<i style="flex:${r[k]};background:${COLOR[k]}" data-tip="${esc(name)}: ${r[k]} ${V[k].label.toLowerCase()} of ${r.total}"></i>`).join("")}</div>
      <div class="n">${r.total}</div></div>`).join("") : `<div class="empty">Nothing in this range yet.</div>`;
}

function renderAbout() {
  $("#about-ratings").innerHTML = ORDER.map((k) =>
    `<div class="rating"><span class="badge ${k}">${V[k].icon} ${V[k].label}</span><span>${V[k].desc}</span></div>`).join("");
}

function renderFoot() {
  const m = state.meta;
  $("#foot").textContent = m?.updated ? `Last updated ${new Date(m.updated).toLocaleString("en-IN")}.` : "";
}

/* events */
document.addEventListener("click", async (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.classList.contains("tab")) {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("on", b === t));
    for (const v of ["feed", "board", "about"]) $("#view-" + v).hidden = v !== t.dataset.view;
  } else if ("v" in t.dataset) {
    state.verdict = t.dataset.v; renderChips(); renderFeed();
  } else if (t.dataset.copy) {
    const url = location.href.split("#")[0] + "#" + t.dataset.copy;
    try { await navigator.clipboard.writeText(url); t.textContent = "Copied"; } catch { t.textContent = url; }
    setTimeout(() => (t.textContent = "Copy link"), 1800);
  }
});
$("#q").addEventListener("input", (e) => { state.q = e.target.value; renderFeed(); });
$("#f-kind").addEventListener("change", (e) => { state.kind = e.target.value; renderFeed(); });
$("#f-range").addEventListener("change", (e) => { state.range = +e.target.value; renderFeed(); });
$("#b-group").addEventListener("change", renderBoard);
$("#b-range").addEventListener("change", renderBoard);

const tip = Object.assign(document.createElement("div"), {id: "tip"});
document.body.appendChild(tip);
document.addEventListener("mousemove", (e) => {
  const el = e.target.closest("[data-tip]");
  if (!el) { tip.style.display = "none"; return; }
  tip.textContent = el.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px";
});

load();
