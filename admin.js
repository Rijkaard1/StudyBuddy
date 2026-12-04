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
  let pending = null;
  let pendingReport = null;       // set when Suspend / Terminate was started from a report                      // user the open modal acts on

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
    refreshTimer = setInterval(() => refreshCurrent().catch(() => {}), REFRESH_MS);
  }

  async function load() {
    const data = await api("/admin/users");
    users = data.users;
    serverOffset = new Date(data.serverTime).getTime() - Date.now();
    $("#stat-total").textContent = data.summary.total;
    $("#stat-online").textContent = data.summary.online;
    $("#stat-suspended").textContent = data.summary.suspended;
    $("#stat-terminated").textContent = data.summary.terminated;
    setReportsBadge(data.summary.reportsOpen);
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
    const trash = `<button class="btn btn-ghost-danger btn-small btn-icon" data-act="delete" data-id="${id}" title="Delete this account" aria-label="Delete ${esc(u.name)}">` +
      `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6"/></svg></button>`;
    return `<span class="row-actions">${unlock}${actionsBase(u)}${trash}</span>`;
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
  $("#refresh-btn").addEventListener("click", () =>
    refreshCurrent()
      .then(() => toast("Refreshed.", "success")).catch((e) => toast(e.message, "warn")));

  /* -------------------------------- reports -------------------------------- */

  function setReportsBadge(n) {
    const b = $("#reports-badge");
    b.textContent = n;
    b.classList.toggle("hidden", !n);
  }

  function reportCard(r) {
    const open = r.status === "open";
    const evidence = r.evidence.length
      ? `<details class="report-evidence"><summary>View the last ${r.evidence.length} messages</summary><div class="evidence-list">` +
        r.evidence.map((m) => `<div class="ev ${m.fromReporter ? "rep" : ""}"><small>${esc(m.fromReporter ? r.reporterName : r.targetName)} &middot; ${esc(fmtDate(m.at))}</small>${esc(m.text)}</div>`).join("") +
        `</div></details>` : `<div class="muted-small" style="margin-top:8px">No messages were attached.</div>`;
    const flag = r.otherReporters ? `<span class="report-flag">${r.otherReporters} other student${r.otherReporters > 1 ? "s" : ""} also reported them</span>` : "";
    const status = open ? "" : `<span class="badge ${r.status === "dismissed" ? "badge-grey" : "badge-ok"}">${r.status === "dismissed" ? "Dismissed" : "Resolved"}</span>`;
    const targetState = r.targetStatus !== "active" ? ` <span class="badge badge-${r.targetStatus === "terminated" ? "terminated" : r.targetStatus === "suspended" ? "suspended" : "grey"}">${esc(r.targetStatus)}</span>` : "";
    const actions = open ? `<div class="report-actions">
        <button class="btn btn-outline btn-small" data-ract="dismiss" data-id="${r.id}">Dismiss</button>
        <button class="btn btn-outline btn-small" data-ract="resolve" data-id="${r.id}">Mark resolved</button>
        <button class="btn btn-outline btn-small" data-ract="suspend" data-id="${r.id}">Suspend&hellip;</button>
        <button class="btn btn-ghost-danger btn-small" data-ract="terminate" data-id="${r.id}">Terminate&hellip;</button></div>` : "";
    return `<div class="report-card ${open ? "" : "handled"}">
      <div class="report-head"><span class="badge badge-reason">${esc(r.reasonLabel)}</span>${status}
        <span class="report-meta">Report #${r.id} &middot; ${esc(fmtDate(r.at))} (${esc(ago(r.at))})</span></div>
      <div class="report-people"><b>${esc(r.reporterName)}</b> reported <b>${esc(r.targetName)}</b>${targetState}${flag}</div>
      ${r.note ? `<div class="report-note">${esc(r.note)}</div>` : ""}
      ${evidence}${actions}
    </div>`;
  }

  let reportsCache = [];
  async function loadReports() {
    const data = await api(`/admin/reports?status=${encodeURIComponent($("#reports-filter").value)}`);
    reportsCache = data.reports;
    $("#reports-list").innerHTML = data.reports.map(reportCard).join("");
    $("#reports-empty").classList.toggle("hidden", data.reports.length > 0);
    setReportsBadge(data.openCount);
    $("#updated-at").textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  $("#reports-filter").addEventListener("change", () => loadReports().catch((e) => toast(e.message, "warn")));

  async function handleReport(r, action, days) {
    try {
      await api(`/admin/reports/${r.id}/handle`, { method: "POST", body: { action, days: days ?? null } });
      toast({ dismiss: "Report dismissed.", resolve: "Report marked resolved.", suspend: `${r.targetName} suspended.`, terminate: `${r.targetName} terminated.` }[action], "success");
      await loadReports();
    } catch (err) {
      toast(err.message, "warn");
    }
  }

  $("#reports-list").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-ract]");
    if (!btn) return;
    const r = reportsCache.find((x) => String(x.id) === btn.dataset.id);
    if (!r) return;
    const act = btn.dataset.ract;
    if (act === "dismiss" || act === "resolve") return handleReport(r, act);
    pending = { id: r.targetId, name: r.targetName };      // reuse the Suspend / Terminate dialogs
    pendingReport = r;
    if (act === "suspend") {
      $("#suspend-target").textContent = `${r.targetName} (${r.targetId}) - report #${r.id}`;
      $$("#duration-options .day-chip").forEach((c, i) => c.classList.toggle("selected", i === 0));
      $("#suspend-modal").classList.remove("hidden");
    } else {
      $("#terminate-target").textContent = `${r.targetName} (${r.targetId}) - report #${r.id}`;
      $("#terminate-modal").classList.remove("hidden");
    }
  });

  /* ------------------------------ activity log ------------------------------ */

  let currentView = "users";
  const refreshCurrent = () =>
    currentView === "activity" ? loadActivity(true) : currentView === "reports" ? loadReports() : load();
  let activityOldest = 0;

  $$(".admin-tab").forEach((tab) => tab.addEventListener("click", () => {
    currentView = tab.dataset.view;
    $$(".admin-tab").forEach((t) => t.classList.toggle("active", t === tab));
    $("#view-users").classList.toggle("hidden", currentView !== "users");
    $("#view-reports").classList.toggle("hidden", currentView !== "reports");
    $("#view-activity").classList.toggle("hidden", currentView !== "activity");
    refreshCurrent().catch((e) => toast(e.message, "warn"));
  }));
  $("#activity-filter").addEventListener("change", () => loadActivity(true).catch((e) => toast(e.message, "warn")));
  $("#activity-more").addEventListener("click", () => loadActivity(false).catch((e) => toast(e.message, "warn")));

  const ACTIONS = {
    suspend:            ["Suspended",          "badge-suspended"],
    reactivate:         ["Reactivated",        "badge-ok"],
    terminate:          ["Terminated",         "badge-terminated"],
    unlock:             ["Unlocked",           "badge-info"],
    report_dismiss:     ["Report dismissed",   "badge-grey"],
    report_resolve:     ["Report resolved",    "badge-ok"],
    delete_user:        ["Account deleted",    "badge-terminated"],
    admin_login:        ["Admin sign-in",      "badge-grey"],
    admin_login_failed: ["Failed admin sign-in", "badge-locked"],
    locked_out:         ["Locked out",         "badge-locked"],
    self_delete:        ["Deleted own account", "badge-grey"],
  };

  function activityRow(e) {
    const [label, cls] = ACTIONS[e.action] || [e.action, "badge-grey"];
    const who = e.actorName ? `${esc(e.actorName)}` : `<span class="cell-muted">System</span>`;
    const deletedTarget = e.targetId && e.targetId.startsWith("deleted-");
    const target = e.targetId
      ? `${esc(e.targetName || "")}${deletedTarget ? "" : `<small>${esc(e.targetId)}</small>`}`
      : `<span class="cell-muted">–</span>`;
    return `<tr>
      <td class="act-when">${esc(fmtDate(e.at))}<small>${esc(ago(e.at))}</small></td>
      <td><span class="badge ${cls}">${esc(label)}</span></td>
      <td class="act-who">${who}</td>
      <td class="act-target">${target}</td>
      <td class="cell-muted">${esc(e.details || "")}</td>
    </tr>`;
  }

  async function loadActivity(reset) {
    if (reset) activityOldest = 0;
    const q = new URLSearchParams({ limit: "50" });
    const group = $("#activity-filter").value;
    if (group) q.set("group", group);
    if (!reset && activityOldest) q.set("before", String(activityOldest));
    const data = await api(`/admin/activity?${q}`);
    const html = data.entries.map(activityRow).join("");
    if (reset) $("#activity-rows").innerHTML = html; else $("#activity-rows").insertAdjacentHTML("beforeend", html);
    if (data.entries.length) activityOldest = data.entries[data.entries.length - 1].id;
    $("#activity-empty").classList.toggle("hidden", $("#activity-rows").children.length > 0);
    $("#activity-more").classList.toggle("hidden", !data.hasMore);
    $("#updated-at").textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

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
    } else if (btn.dataset.act === "delete") {
      $("#delete-target").textContent = `${u.name} (${u.email})`;
      $("#delete-id-hint").textContent = u.id;
      $("#delete-confirm").value = "";
      $("#confirm-delete").disabled = true;
      $("#delete-modal").classList.remove("hidden");
      $("#delete-confirm").focus();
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
    pendingReport = null;
  }

  $("#confirm-suspend").addEventListener("click", () => {
    if (!pending) return;
    const days = $("#duration-options .selected").dataset.days;
    const u = pending;
    if (pendingReport) { const r = pendingReport; closeModals(); return handleReport(r, "suspend", days ? Number(days) : null); }
    run(`/admin/users/${encodeURIComponent(u.id)}/suspend`, { days: days ? Number(days) : null }, `${u.name} suspended.`);
  });

  $("#confirm-terminate").addEventListener("click", () => {
    if (!pending) return;
    const u = pending;
    if (pendingReport) { const r = pendingReport; closeModals(); return handleReport(r, "terminate"); }
    run(`/admin/users/${encodeURIComponent(u.id)}/terminate`, {}, `${u.name} terminated.`);
  });

  // The Delete button only unlocks when the exact Student ID has been typed.
  $("#delete-confirm").addEventListener("input", () => {
    $("#confirm-delete").disabled = !pending || $("#delete-confirm").value.trim() !== pending.id;
  });
  $("#confirm-delete").addEventListener("click", () => {
    if (!pending || $("#delete-confirm").value.trim() !== pending.id) return;
    const u = pending;
    run(`/admin/users/${encodeURIComponent(u.id)}/delete`, { confirmId: u.id }, "Account deleted.");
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
