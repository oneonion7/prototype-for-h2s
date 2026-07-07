/* JanMat MP dashboard — map-first (datago-style) */

function esc(s) { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; }

const STATUS_LABEL = {
  received: "Received", in_progress: "In progress",
  resolved: "Awaiting citizen check", confirmed: "Confirmed solved ✓", reopened: "Reopened by citizen",
};

/* status pill + MP action buttons for one submission */
function statusControls(s) {
  const pill = `<span class="status-pill ${esc(s.status)}">${STATUS_LABEL[s.status] || s.status}</span>`;
  let actions = "";
  if (s.status === "received" || s.status === "reopened") {
    actions = `<button class="act-btn" data-setstatus="in_progress" data-sid="${esc(s.id)}">Accept — take it up</button>`;
  } else if (s.status === "in_progress") {
    actions = `<button class="act-btn solid" data-setstatus="resolved" data-sid="${esc(s.id)}">Mark solved</button>`;
  }
  return `<div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:6px">${pill}${actions}</div>`;
}

function wireStatusButtons(container, after) {
  container.querySelectorAll("[data-setstatus]").forEach(b =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        const res = await fetch(`/api/submissions/${b.dataset.sid}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...authHeaders() },
          body: JSON.stringify({ status: b.dataset.setstatus }),
        });
        if (!res.ok) { const d = await res.json(); throw new Error(d.detail || res.statusText); }
        await refreshSubs();
        if (after) after();
      } catch (e) {
        b.disabled = false;
        alert("Could not update: " + e.message);
      }
    }));
}

async function refreshSubs() {
  const res = await fetch("/api/submissions", { headers: authHeaders() });
  if (res.ok) { subs = await res.json(); renderFeed(); }
}

const CAT_ICON = {
  education: "🎓", health: "🏥", water: "💧", roads: "🛣️", electricity: "⚡",
  sanitation: "🧹", irrigation: "🌾", skills: "🛠️", livelihood: "🧵",
  flood_protection: "🌊", community: "🏛️", other: "📌",
};

let map, dash = null, subs = [], villagesById = {}, markers = {}, labelsOn = true;
let rankingCache = null;

/* ---------------- panels ---------------- */
const PANELS = ["villagePanel", "ranksPanel", "feedPanel"];
function openPanel(id) {
  PANELS.forEach(p => document.getElementById(p).classList.toggle("open", p === id));
  document.getElementById("tabRanks").classList.toggle("on", id === "ranksPanel");
  document.getElementById("tabVoices").classList.toggle("on", id === "feedPanel");
}
function closePanels() { openPanel(null); }
document.querySelectorAll("[data-close]").forEach(b =>
  b.addEventListener("click", () => closePanels()));
document.getElementById("tabRanks").onclick = () => openPanel("ranksPanel");
document.getElementById("tabVoices").onclick = () => openPanel("feedPanel");
document.getElementById("navRanks").onclick = (e) => { e.preventDefault(); openPanel("ranksPanel"); };
document.getElementById("navVoices").onclick = (e) => { e.preventDefault(); openPanel("feedPanel"); };

/* ---------------- map ---------------- */
function initMap(center) {
  map = L.map("map", { zoomControl: false }).setView([center.lat, center.lng], 12);
  L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
    attribution: "© OpenStreetMap © CARTO", maxZoom: 19,
  }).addTo(map);
  document.getElementById("zoomIn").onclick = () => map.zoomIn();
  document.getElementById("zoomOut").onclick = () => map.zoomOut();
}

function fitToVillages() {
  const pts = dash.hotspots.map(h => [h.lat, h.lng]);
  if (pts.length) map.fitBounds(pts, { padding: [90, 90], maxZoom: 13 });
}

function markerIcon(h) {
  const sev = h.avg_urgency >= 4 ? "sev" : (h.count === 0 ? "calm" : "");
  const ico = h.count ? (CAT_ICON[h.top_category] || "📌") : "·";
  const badge = h.count ? `<div class="badge">${h.count}</div>` : "";
  return L.divIcon({
    className: "jm-marker",
    html: `<div class="sq ${sev}">${ico}${badge}</div>`,
    iconSize: [36, 36], iconAnchor: [18, 18],
  });
}

function drawMarkers() {
  for (const h of dash.hotspots) {
    const m = L.marker([h.lat, h.lng], { icon: markerIcon(h) }).addTo(map);
    m.bindTooltip(h.name, {
      permanent: true, direction: "bottom", offset: [0, 16], className: "jm-label",
    });
    m.on("click", () => { flyToVillage(h.id, false); });
    markers[h.id] = m;
  }
  applyLabels();
}
function applyLabels() {
  Object.values(markers).forEach(m => {
    const el = m.getTooltip()?.getElement?.();
    if (el) el.style.display = labelsOn ? "" : "none";
  });
}
document.getElementById("labelToggle").addEventListener("change", (e) => {
  labelsOn = e.target.checked; applyLabels();
});

function flyToVillage(id, fly = true) {
  const h = dash.hotspots.find(x => x.id === id);
  if (!h) return;
  if (fly) map.flyTo([h.lat, h.lng], 13, { duration: .8 });
  renderVillagePanel(h);
  openPanel("villagePanel");
}

/* ---------------- global search (villages, complaints, projects, documents) ---------------- */
const searchEl = document.getElementById("search");
const resultsEl = document.getElementById("searchResults");
let _searchTimer = null;
searchEl.addEventListener("input", () => {
  clearTimeout(_searchTimer);
  const q = searchEl.value.trim();
  if (!q) { resultsEl.style.display = "none"; return; }
  _searchTimer = setTimeout(() => runSearch(q), 220);
});

async function runSearch(q) {
  let r = { submissions: [], projects: [], villages: [], documents: [] };
  try {
    const res = await fetch("/api/search?q=" + encodeURIComponent(q), { headers: authHeaders() });
    if (res.ok) r = await res.json();
  } catch {}
  const group = (label, rows) => rows.length
    ? `<div style="padding:6px 14px 2px;font-size:.65rem;font-weight:800;color:var(--muted);text-transform:uppercase;letter-spacing:.5px">${label}</div>` + rows.join("")
    : "";
  const html =
    group("Villages", r.villages.map(v =>
      `<button data-vid="${v.id}">📍 ${esc(v.name)} <span class="sub">· ${esc(v.mandal)}</span></button>`)) +
    group("Complaints", r.submissions.map(s =>
      `<button data-vid="${s.village_id || ""}">🗣 ${esc(s.summary.slice(0, 46))}… <span class="sub">· ${esc(s.status)}</span></button>`)) +
    group("Projects", r.projects.map(p =>
      `<button data-href="/projects">🏗️ ${esc(p.title.slice(0, 46))} <span class="sub">· ${esc(p.status)}</span></button>`)) +
    group("Documents", r.documents.map(d =>
      `<button data-href="/assistant">📚 ${esc(d.title.slice(0, 50))}</button>`));
  resultsEl.innerHTML = html || `<button disabled class="sub">No matches</button>`;
  resultsEl.style.display = "";
  resultsEl.querySelectorAll("button[data-vid]").forEach(b =>
    b.addEventListener("click", () => {
      resultsEl.style.display = "none"; searchEl.value = "";
      if (b.dataset.vid) flyToVillage(b.dataset.vid);
    }));
  resultsEl.querySelectorAll("button[data-href]").forEach(b =>
    b.addEventListener("click", () => { window.location.href = b.dataset.href; }));
}

/* ---------------- village panel ---------------- */
function renderVillagePanel(h) {
  const v = villagesById[h.id] || {};
  const vSubs = subs.filter(s => s.village_id === h.id)
    .sort((a, b) => (b.timestamp || "").localeCompare(a.timestamp || ""));
  const latest = vSubs[0];

  document.getElementById("vpIcon").textContent = h.count ? (CAT_ICON[h.top_category] || "📍") : "📍";
  document.getElementById("vpTitle").textContent = h.name;

  const gmaps = `https://www.google.com/maps/dir/?api=1&destination=${h.lat},${h.lng}`;
  const recs = (rankingCache?.recommendations || [])
    .filter(r => (r.location || "").toLowerCase().includes(h.name.toLowerCase()));

  document.getElementById("vpBody").innerHTML = `
    <div style="display:flex; justify-content:space-between; gap:10px; align-items:flex-start">
      <div class="kv">
        <div class="k">Location</div>
        <div class="v link">${esc(h.name)}, ${esc(v.mandal || "")} mandal · pop. ${(h.population || 0).toLocaleString("en-IN")}</div>
      </div>
      <a class="chipbtn" href="${gmaps}" target="_blank" rel="noopener">🧭 Open in Maps</a>
    </div>

    <div class="kv-row">
      <div class="kv"><div class="k">Citizen voices</div><div class="v"><strong>${h.count}</strong></div></div>
      <div class="kv"><div class="k">Avg urgency</div>
        <div class="v urgency u${Math.round(h.avg_urgency)}">${h.count ? h.avg_urgency + " / 5" : "—"}</div></div>
      <div class="kv"><div class="k">Top need</div>
        <div class="v">${h.top_category ? `<span class="pill ${esc(h.top_category)}">${esc(h.top_category)}</span>` : "—"}</div></div>
    </div>
    ${latest ? `<div class="kv"><div class="k">Latest report</div>
      <div class="v muted">${esc((latest.timestamp || "").replace("T", " · "))} via ${esc(latest.channel)}</div></div>` : ""}

    <div class="sect-label">Infrastructure profile</div>
    <div class="gap-grid">
      ${gap(v.nearest_high_school_km, "km to high school", v.nearest_high_school_km > 5)}
      ${gap(v.piped_water_coverage_pct != null ? v.piped_water_coverage_pct + "%" : "—", "piped water", v.piped_water_coverage_pct < 50)}
      ${gap(v.has_phc ? "Yes" : (v.nearest_phc_km ?? "—") + " km away", "PHC access", !v.has_phc)}
      ${gap(v.road_paved_pct != null ? v.road_paved_pct + "%" : "—", "roads paved", v.road_paved_pct < 50)}
      ${gap((v.power_outage_hrs_day ?? "—") + " h/day", "power outage", v.power_outage_hrs_day >= 4)}
      ${gap(v.literacy_pct != null ? v.literacy_pct + "%" : "—", "literacy", v.literacy_pct < 60)}
    </div>
    ${v.notes ? `<p class="muted" style="margin-top:8px">📋 ${esc(v.notes)}</p>` : ""}

    ${recs.length ? `
      <div class="sect-label">In priority ranking</div>
      ${recs.map(r => `
        <div class="gap-item" style="margin-bottom:8px">
          <div class="g-num" style="font-size:.85rem">#${r.rank} · ${esc(r.title)} <span style="color:var(--marigold)">${r.total_score}/100</span></div>
          <div class="g-lbl" style="text-transform:none; letter-spacing:0">₹${r.est_cost_lakh} lakh · ${esc(r.sector)}</div>
        </div>`).join("")}` : ""}

    <div class="sect-label">Citizen voices (${vSubs.length})</div>
    ${vSubs.length ? vSubs.map(s => `
      <div class="feed-item">
        <div style="font-weight:600; font-size:.9rem">${esc(s.summary)}</div>
        ${s.language !== "English" ? `<div class="orig">"${esc(s.raw_text)}"</div>` : ""}
        <div class="row">
          <span class="pill ${esc(s.category)}">${esc(s.category)}</span>
          <span class="urgency u${s.urgency}">urgency ${s.urgency}/5</span>
          <span>via ${esc(s.channel)}</span><span>${esc(s.language)}</span>
          ${s.had_photo ? "<span>📷</span>" : ""}
        </div>
        ${statusControls(s)}
      </div>`).join("") : `<p class="muted">No submissions from this village yet.</p>`}
  `;
  const body = document.getElementById("vpBody");
  wireStatusButtons(body, () => renderVillagePanel(dash.hotspots.find(x => x.id === h.id)));
}
function gap(num, lbl, warn) {
  return `<div class="gap-item ${warn ? "warn" : ""}"><div class="g-num">${esc(String(num ?? "—"))}</div><div class="g-lbl">${esc(lbl)}</div></div>`;
}

/* ---------------- feed panel ---------------- */
function renderFeed() {
  document.getElementById("feedCount").textContent = `(${subs.length})`;
  const counts = { in_progress: 0, resolved: 0, confirmed: 0, reopened: 0 };
  subs.forEach(s => { if (counts[s.status] != null) counts[s.status]++; });
  document.getElementById("feed").innerHTML = `
    <div class="row" style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:10px">
      <span class="status-pill in_progress">${counts.in_progress} in progress</span>
      <span class="status-pill resolved">${counts.resolved} awaiting check</span>
      <span class="status-pill confirmed">${counts.confirmed} confirmed</span>
      <span class="status-pill reopened">${counts.reopened} reopened</span>
    </div>` + subs.slice(0, 30).map(s => `
    <div class="feed-item">
      <div style="font-weight:600; font-size:.9rem">${esc(s.summary)}</div>
      ${s.language !== "English" ? `<div class="orig">"${esc(s.raw_text)}"</div>` : ""}
      <div class="row">
        <span class="pill ${esc(s.category)}">${esc(s.category)}</span>
        <span class="urgency u${s.urgency}">urgency ${s.urgency}/5</span>
        ${s.village ? `<span style="cursor:pointer; color:var(--marigold); font-weight:700" data-vid="${esc(s.village_id || "")}">📍 ${esc(s.village)}</span>` : ""}
        <span>via ${esc(s.channel)}</span><span>${esc(s.language)}</span>
        ${s.had_photo ? "<span>📷</span>" : ""}
      </div>
      ${statusControls(s)}
    </div>`).join("");
  const feedEl = document.getElementById("feed");
  feedEl.querySelectorAll("[data-vid]").forEach(el =>
    el.addEventListener("click", () => el.dataset.vid && flyToVillage(el.dataset.vid)));
  wireStatusButtons(feedEl);
}

/* ---------------- rankings panel ---------------- */
document.getElementById("rankBtn").addEventListener("click", () => loadRankings(true));

async function loadRankings(refresh) {
  const el = document.getElementById("rankings");
  const btn = document.getElementById("rankBtn");
  btn.disabled = true;
  el.innerHTML = `<div class="notice"><span class="spinner"></span>Claude is weighing citizen demand against constituency data… (20–60s)</div>`;
  try {
    const res = await fetch("/api/rankings" + (refresh ? "?refresh=true" : ""), { headers: authHeaders() });
    if (res.status === 401 || res.status === 403) { window.location.href = "/login"; return; }
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    rankingCache = data;
    renderRankings(data);
  } catch (err) {
    el.innerHTML = `<div class="notice err">⚠️ ${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

function renderRankings(d) {
  const el = document.getElementById("rankings");
  const srcLabel = { development_plan: "from dev plan", citizen_demand: "citizen-raised", plan_modified: "plan (modified)" };
  el.innerHTML = `
    <div class="notice" style="background:#e7f6ee;border-color:#bfe3c8">
      <strong>Key insight:</strong> ${esc(d.key_insight)}
    </div>
    <div class="legend">
      <span><i style="background:#f1750a"></i>Demand /30</span>
      <span><i style="background:#27a06a"></i>Need /30</span>
      <span><i style="background:#7a4fb0"></i>Equity /20</span>
      <span><i style="background:#3a7ca5"></i>Feasibility /20</span>
    </div>
    ${d.recommendations.map(r => `
      <div class="card rec" style="padding:14px 16px; box-shadow:none">
        <div class="head">
          <h3>#${r.rank} — ${esc(r.title)}</h3>
          <div class="score">${r.total_score}<span style="font-size:.6em;color:var(--muted)">/100</span></div>
        </div>
        <div class="meta">
          <span class="pill ${esc(r.sector)}">${esc(r.sector)}</span>
          · 📍 ${esc(r.location)} · ₹${r.est_cost_lakh} lakh · ${esc(srcLabel[r.source] || r.source)}
          · 👥 ${esc(r.beneficiaries_estimate)}
        </div>
        <div class="scorebar">
          <div class="sb-demand" style="width:${r.score_breakdown.citizen_demand}%"></div>
          <div class="sb-need" style="width:${r.score_breakdown.objective_need}%"></div>
          <div class="sb-equity" style="width:${r.score_breakdown.equity}%"></div>
          <div class="sb-feas" style="width:${r.score_breakdown.feasibility}%"></div>
        </div>
        <div class="rationale">${esc(r.rationale)}</div>
        <ul class="evidence">${r.supporting_evidence.map(e => `<li>${esc(e)}</li>`).join("")}</ul>
      </div>`).join("")}
    ${d.deprioritized?.length ? `
      <div class="card" style="border-left:5px solid var(--muted); padding:14px 16px; box-shadow:none">
        <h3 style="font-size:.95rem; margin-bottom:8px">Deprioritised for now</h3>
        <ul class="evidence">${d.deprioritized.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      </div>` : ""}
  `;
}

/* ---------------- boot ---------------- */
async function boot(user) {
  const [dres, sres] = await Promise.all([
    fetch("/api/dashboard", { headers: authHeaders() }),
    fetch("/api/submissions", { headers: authHeaders() }),
  ]);
  if (dres.status === 401 || dres.status === 403) { window.location.href = "/login"; return; }
  dash = await dres.json();
  subs = sres.ok ? await sres.json() : [];

  // full village records for the infrastructure profile
  try {
    const raw = await (await fetch("/api/village_details", { headers: authHeaders() })).json();
    raw.forEach(v => villagesById[v.id] = v);
  } catch { /* fall back to hotspot-only info */ }

  document.getElementById("subTitle").textContent =
    (user?.domain || dash.constituency.name) + " · MPLADS ₹" + dash.constituency.mplads_annual_lakh + " lakh/yr";

  const villagesCovered = dash.hotspots.filter(h => h.count > 0).length;
  document.getElementById("legendStats").innerHTML = `
    <div><b>${dash.total}</b><span>voices</span></div>
    <div><b>${villagesCovered}/${dash.hotspots.length}</b><span>villages</span></div>
    <div><b>${esc(Object.keys(dash.by_category)[0] || "—")}</b><span>top theme</span></div>
    <div><b>${Object.keys(dash.languages).length}</b><span>languages</span></div>`;

  initMap(dash.constituency.center);
  drawMarkers();
  fitToVillages();
  renderFeed();
}

requireRole(STAFF).then((u) => {
  if (!u) return;
  renderUserChip(document.querySelector("header.site nav"), u);
  boot(u);
});
