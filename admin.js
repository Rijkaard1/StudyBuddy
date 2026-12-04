/* StudyBuddy — admin dashboard
   Talks to the backend's /admin endpoints. Admin credentials are never stored
   here: the account is created on the server from environment variables. */
(() => {
  "use strict";

  const API_BASE = window.STUDYBUDDY_API || "http://127.0.0.1:8000";
  const TOKEN_KEY = "sb_admin_token";      // separate from the student session
  const REFRESH_MS = 30000;

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  let token = localStorage.getItem(TOKEN_KEY);
  let users = [];
  let serverOffset = 0;                    // serverTime - clientTime, to keep "x ago" accurate
  let refreshTimer = null;
  let pending = null;                      // user the open modal acts on

  /* ------------------------------ helpers ------------------------------ */

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function toast(msg, kind = "info") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function showScreen(id) {
    $("#boot-splash").classList.add("hidden");
    $$(".screen").forEach((s) => s.classList.toggle("active", s.id === id));
  }

  const now = () => Date.now() + serverOffset;

  function ago(iso) {
    if (!iso) return "Never";
    const s = Math.max(0, Math.round((now() - new Date(iso).getTime()) / 1000));
    if (s < 60) return "Just now";
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} hr ago`;
    const d = Math.round(h / 24);
    return `${d} day${d > 1 ? "s" : ""} ago`;
  }

  const fmtDate = (iso) => iso
    ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
    : "–";
  const fmtDay = (iso) => iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "–";

  function avatarFor(u) {
    if (u.avatar) return u.avatar;
    const initials = u.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
    return "data:image/svg+xml;utf8," + encodeURIComponent(
      `<svg xmlns='http://www.w3.org/2000/svg' width='80' height='80'><rect width='80' height='80' fill='#6F63FF'/>` +
      `<text x='40' y='51' font-size='30' text-anchor='middle' fill='#fff' font-family='sans-serif' font-weight='700'>${initials}</text></svg>`
    );
  }

  /* ------------------------------- API ------------------------------- */

  async function api(path, { method = "GET", body } = {}) {
    const headers = { "Content-Type": "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    let res;
    try {
      res = await fetch(API_BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    } catch {
      throw new Error("Can't reach the server. It may be starting up — try again in a moment.");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if ((res.status === 401 || res.status === 403) && token && !path.startsWith("/auth/login")) signOut();
      let msg = data.detail || "Something went wrong.";
      if (msg && typeof msg === "object" && !Array.isArray(msg)) msg = msg.message || "Something went wrong.";
      if (Array.isArray(msg)) msg = msg.map((e) => e.msg).join(" ");
      throw new Error(msg);
    }
    return data;
  }

  /* ------------------------------ session ------------------------------ */

  function signOut() {
    token = null;
    localStorage.removeItem(TOKEN_KEY);
    clearInterval(refreshTimer);
    showScreen("admin-login");
  }

  $("#admin-login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#admin-login-error");
    const btn = e.submitter || $("#admin-login-form button[type=submit]");
    errEl.textContent = "";
    btn.disabled = true;
    try {
      const data = await api("/auth/login", {
        method: "POST",
        body: { id: $("#admin-id").value.trim(), password: $("#admin-password").value },
      });
      if (data.user.role !== "admin") throw new Error("This account is not an administrator.");
      token = data.access_token;
      localStorage.setItem(TOKEN_KEY, token);
      $("#admin-password").value = "";
      await openDashboard();
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  $("#admin-logout").addEventListener("click", signOut);

  /* ----------------------------- dashboard ----------------------------- */

  async function openDashboard() {
    await load();
    showScreen("admin-dashboard");
    clearInterval(refreshTimer);
    refreshTimer = setInterval(() => load().catch(() => {}), REFRESH_MS);
  }

  async function load() {
    const data = await api("/admin/users");
    users = data.users;
    serverOffset = new Date(data.serverTime).getTime() - Date.now();
    $("#stat-total").textContent = data.summary.total;
    $("#stat-online").textContent = data.summary.online;
    $("#stat-suspended").textContent = data.summary.suspended;
    $("#stat-terminated").textContent = data.summary.terminated;
    $("#updated-at").textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    render();
  }

  function render() {
    const q = $("#user-search").value.trim().toLowerCase();
    const f = $("#status-filter").value;
    const rows = users.filter((u) => {
      if (q && !`${u.name} ${u.id} ${u.email} ${u.major}`.toLowerCase().includes(q)) return false;
      if (f === "online") return u.online;
      if (f === "locked") return u.loginLocked;
      if (f) return u.status === f;
      return true;
    });

    $("#empty-state").classList.toggle("hidden", rows.length > 0);
    $("#user-rows").innerHTML = rows.map(rowHtml).join("");
  }

  // Status column: the badges sit side by side (Active + Locked), details go underneath.
  function statusParts(u) {
    if (!u.verified) return { badge: `<span class="badge badge-pending">Unverified</span>`, sub: "" };
    if (u.status === "suspended") {
      const sub = u.suspendedUntil ? `Suspended until ${fmtDate(u.suspendedUntil)}` : "Suspended until lifted";
      return { badge: `<span class="badge badge-suspended">Suspended</span>`, sub };
    }
    if (u.status === "terminated") return { badge: `<span class="badge badge-terminated">Terminated</span>`, sub: "" };
    return { badge: `<span class="badge badge-active">Active</span>`, sub: "" };
  }

  function statusHtml(u) {
    const base = statusParts(u);
    const locked = u.loginLocked
      ? `<span class="badge badge-locked" title="Too many wrong passwords">Locked</span>` : "";
    const subs = [base.sub, u.loginLocked ? `Locked until ${fmtDate(u.lockedUntil)}` : ""]
      .filter(Boolean).map((t) => `<span class="status-sub">${esc(t)}</span>`).join("");
    return `<div class="status-row">${base.badge}${locked}</div>${subs}`;
  }

  function actionsHtml(u) {
    const id = esc(u.id);
    // Unlock is on every row so the buttons line up; it is faded and disabled unless the account is locked.
    const unlock = u.loginLocked
      ? `<button class="btn btn-outline btn-small btn-unlock" data-act="unlock" data-id="${id}">Unlock</button>`
      : `<button class="btn btn-outline btn-small btn-unlock" disabled title="This account isn't locked">Unlock</button>`;
    return `<span class="row-actions">${unlock}${actionsBase(u)}</span>`;
  }

  function actionsBase(u) {
    const id = esc(u.id);
    if (u.status === "terminated" || u.status === "suspended") {
      const terminate = u.status === "suspended"
        ? `<button class="btn btn-ghost-danger btn-small" data-act="terminate" data-id="${id}">Terminate</button>` : "";
      return `<button class="btn btn-outline btn-small" data-act="reactivate" data-id="${id}">Reactivate</button>${terminate}`;
    }
    return `<button class="btn btn-outline btn-small" data-act="suspend" data-id="${id}">Suspend</button>
      <button class="btn btn-ghost-danger btn-small" data-act="terminate" data-id="${id}">Terminate</button>`;
  }

  function rowHtml(u) {
    const lastActive = u.online
      ? `<span class="active-cell"><i class="dot dot-on"></i>Online now</span>`
      : `<span class="active-cell" title="${esc(fmtDate(u.lastActiveAt))}"><i class="dot"></i>${esc(ago(u.lastActiveAt))}</span>`;
    return `<tr>
      <td><div class="user-cell"><img src="${esc(avatarFor(u))}" alt="">
        <div><div class="u-name">${esc(u.name)}</div><div class="u-id">${esc(u.id)}${u.major ? " · " + esc(u.major) : ""}</div></div></div></td>
      <td class="cell-muted cell-email" title="${esc(u.email)}">${esc(u.email)}</td>
      <td>${statusHtml(u)}</td>
      <td>${lastActive}</td>
      <td class="cell-muted cell-joined">${esc(fmtDay(u.createdAt))}</td>
      <td class="col-actions">${actionsHtml(u)}</td>
    </tr>`;
  }

  $("#user-search").addEventListener("input", render);
  $("#status-filter").addEventListener("change", render);
  $("#refresh-btn").addEventListener("click", () => load().then(() => toast("Refreshed.", "success")).catch((e) => toast(e.message, "warn")));

  /* ------------------------------ actions ------------------------------ */

  $("#user-rows").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const u = users.find((x) => x.id === btn.dataset.id);
    if (!u) return;
    pending = u;
    if (btn.dataset.act === "suspend") {
      $("#suspend-target").textContent = `${u.name} (${u.id})`;
      $$("#duration-options .day-chip").forEach((c, i) => c.classList.toggle("selected", i === 0));
      $("#suspend-modal").classList.remove("hidden");
    } else if (btn.dataset.act === "terminate") {
      $("#terminate-target").textContent = `${u.name} (${u.id})`;
      $("#terminate-modal").classList.remove("hidden");
    } else if (btn.dataset.act === "unlock") {
      run(`/admin/users/${encodeURIComponent(u.id)}/unlock`, {}, `${u.name} unlocked.`);
    } else {
      run(`/admin/users/${encodeURIComponent(u.id)}/reactivate`, {}, `${u.name} reactivated.`);
    }
  });

  $("#duration-options").addEventListener("click", (e) => {
    const chip = e.target.closest(".day-chip");
    if (!chip) return;
    $$("#duration-options .day-chip").forEach((c) => c.classList.toggle("selected", c === chip));
  });

  $$("[data-close]").forEach((b) => b.addEventListener("click", closeModals));
  $$(".modal-overlay").forEach((m) => m.addEventListener("click", (e) => { if (e.target === m) closeModals(); }));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModals(); });

  function closeModals() {
    $$(".modal-overlay").forEach((m) => m.classList.add("hidden"));
    pending = null;
  }

  $("#confirm-suspend").addEventListener("click", () => {
    if (!pending) return;
    const days = $("#duration-options .selected").dataset.days;
    const u = pending;
    run(`/admin/users/${encodeURIComponent(u.id)}/suspend`, { days: days ? Number(days) : null }, `${u.name} suspended.`);
  });

  $("#confirm-terminate").addEventListener("click", () => {
    if (!pending) return;
    const u = pending;
    run(`/admin/users/${encodeURIComponent(u.id)}/terminate`, {}, `${u.name} terminated.`);
  });

  async function run(path, body, okMsg) {
    closeModals();
    try {
      await api(path, { method: "POST", body });
      toast(okMsg, "success");
      await load();
    } catch (err) {
      toast(err.message, "warn");
    }
  }

  /* -------------------------------- init -------------------------------- */

  if (token) {
    // The free server sleeps when idle; tell the user why this may take a moment.
    const slow = setTimeout(() => {
      $("#boot-text").textContent = "Waking up the server… this can take up to a minute.";
    }, 3500);
    openDashboard().catch(() => signOut()).finally(() => clearTimeout(slow));
  } else {
    showScreen("admin-login");
  }
})();
