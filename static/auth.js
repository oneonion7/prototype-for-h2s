/* JanVoice AI — shared auth, theme, and notification helpers */

/* ---------- theme (dark / light) ---------- */
(function initTheme() {
  const t = localStorage.getItem("janvoice_theme") || "light";
  document.documentElement.dataset.theme = t;
})();
function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("janvoice_theme", next);
  const b = document.getElementById("themeBtn");
  if (b) b.textContent = next === "dark" ? "☀️" : "🌙";
}

/* ---------- auth ---------- */
function authToken() { return localStorage.getItem("janmat_token"); }
function authUser() {
  try { return JSON.parse(localStorage.getItem("janmat_user") || "null"); }
  catch { return null; }
}
function authHeaders() {
  const t = authToken();
  return t ? { Authorization: "Bearer " + t } : {};
}
function logout() {
  localStorage.removeItem("janmat_token");
  localStorage.removeItem("janmat_user");
  window.location.href = "/login";
}
function homeFor(role) {
  return { mp: "/dashboard", officer: "/dashboard", admin: "/admin" }[role] || "/portal";
}

/* Redirect to /login unless a user with an allowed role is logged in.
   `roles` may be null (any logged-in user), a string, or an array. */
async function requireRole(roles) {
  const allowed = roles == null ? null : (Array.isArray(roles) ? roles : [roles]);
  const u = authUser();
  if (!authToken() || !u || (allowed && !allowed.includes(u.role))) {
    window.location.href = "/login";
    return null;
  }
  try {
    const res = await fetch("/api/me", { headers: authHeaders() });
    if (!res.ok) { logout(); return null; }
    return await res.json();
  } catch {
    return u; // offline fallback: trust local copy
  }
}
const STAFF = ["mp", "officer", "admin"];

/* ---------- header chrome: theme btn + bell + user chip ---------- */
function renderUserChip(navEl, user) {
  const wrap = document.createElement("span");
  wrap.style.cssText = "display:inline-flex;align-items:center;gap:12px;margin-left:16px";
  wrap.innerHTML = `
    <button id="themeBtn" title="Toggle dark mode" style="border:none;background:none;cursor:pointer;font-size:1rem">${document.documentElement.dataset.theme === "dark" ? "☀️" : "🌙"}</button>
    <span id="bellWrap" style="position:relative">
      <button id="bellBtn" title="Notifications" style="border:none;background:none;cursor:pointer;font-size:1rem">🔔</button>
      <span id="bellCount" style="display:none;position:absolute;top:-6px;right:-8px;background:var(--rust);color:#fff;border-radius:99px;font-size:.6rem;font-weight:800;min-width:15px;height:15px;line-height:15px;text-align:center;padding:0 3px">0</span>
      <div id="bellPanel" style="display:none;position:absolute;right:0;top:30px;width:320px;max-height:380px;overflow-y:auto;background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow-lg);z-index:2000;text-align:left"></div>
    </span>
    <span style="font-size:.85rem;color:var(--muted);font-weight:600">👤 ${user.name || user.user_id}
      · <a href="#" id="logoutLink" style="color:var(--marigold)">logout</a></span>`;
  navEl.appendChild(wrap);
  document.getElementById("logoutLink").addEventListener("click", (e) => { e.preventDefault(); logout(); });
  document.getElementById("themeBtn").addEventListener("click", toggleTheme);
  document.getElementById("bellBtn").addEventListener("click", toggleBell);
  refreshBell();
  setInterval(refreshBell, 30000);
}

let _notifs = [];
async function refreshBell() {
  try {
    const res = await fetch("/api/notifications", { headers: authHeaders() });
    if (!res.ok) return;
    _notifs = await res.json();
    const unread = _notifs.filter(n => !n.read).length;
    const c = document.getElementById("bellCount");
    if (c) { c.style.display = unread ? "" : "none"; c.textContent = unread; }
  } catch { /* endpoint unavailable */ }
}
function toggleBell() {
  const p = document.getElementById("bellPanel");
  if (!p) return;
  if (p.style.display !== "none") { p.style.display = "none"; return; }
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };
  p.innerHTML = (_notifs.length ? _notifs.slice(0, 12).map(n => `
    <div style="padding:10px 14px;border-bottom:1px solid var(--line);${n.read ? "opacity:.6" : ""}">
      <div style="font-size:.82rem;font-weight:${n.read ? 500 : 700}">${esc(n.text)}</div>
      <div style="font-size:.68rem;color:var(--muted)">${esc((n.at || "").replace("T", " "))}</div>
    </div>`).join("") : `<div style="padding:14px;font-size:.82rem;color:var(--muted)">No notifications yet.</div>`)
    + `<div style="padding:8px 14px;text-align:center"><a href="#" id="markRead" style="font-size:.75rem;color:var(--marigold);font-weight:700">Mark all read</a></div>`;
  p.style.display = "";
  document.getElementById("markRead").addEventListener("click", async (e) => {
    e.preventDefault();
    await fetch("/api/notifications/read_all", { method: "POST", headers: authHeaders() });
    p.style.display = "none";
    refreshBell();
  });
}
