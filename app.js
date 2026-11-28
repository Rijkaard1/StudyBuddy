/* =========================================================================
   StudyBuddy — front-end prototype
   -------------------------------------------------------------------------
   IMPORTANT — this is a static, front-end-only demo:
   - There is no real server, database, or email service. Everything below
     (accounts, verification codes, messages) lives in memory and resets on
     page reload.
   - "Sending" a verification code is simulated: instead of emailing it, the
     code is shown on-screen in an info banner/toast so you can test the
     flow. Swap `sendVerificationEmail()` for a real API call when you have
     a backend (e.g. Node/Express + SendGrid or AWS SES).
   - Image/nudity moderation cannot run in the browser. `moderateImage()`
     is a placeholder — wire it up to a real service (e.g. Google Vision
     SafeSearch, AWS Rekognition) on your server before allowing uploads
     in production.
   - Passwords are only kept in memory for this demo. In production, never
     store or compare plaintext passwords — hash them (e.g. bcrypt) on a
     real backend. Nothing here is a substitute for that.
   ========================================================================= */

(() => {
  "use strict";

  /* ----------------------------- Seed data ----------------------------- */

  const MAJORS = [
    "Business Administration", "Computer Science", "Nursing",
    "Communication Arts", "Engineering", "Tourism & Hospitality",
    "Accounting", "Law",
  ];
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

  const AVATAR_FALLBACK =
    "data:image/svg+xml;utf8," +
    encodeURIComponent(
      `<svg xmlns='http://www.w3.org/2000/svg' width='96' height='96'>
         <rect width='96' height='96' fill='#E9E7FF'/>
         <text x='48' y='58' font-size='40' text-anchor='middle' fill='#5B4BFF' font-family='sans-serif'>?</text>
       </svg>`
    );

  function seedAvatar(seed) {
    return (
      "data:image/svg+xml;utf8," +
      encodeURIComponent(
        `<svg xmlns='http://www.w3.org/2000/svg' width='96' height='96'>
           <rect width='96' height='96' fill='${seed.color}'/>
           <text x='48' y='60' font-size='38' text-anchor='middle' fill='#ffffff' font-family="Plus Jakarta Sans, sans-serif" font-weight='700'>${seed.initials}</text>
         </svg>`
      )
    );
  }

  const SEED_COLORS = ["#5B4BFF", "#7A5CF6", "#9B5CF6", "#FF6B81", "#3B82F6"];

  function makeSeedUser(id, name, major, gender, free, cls) {
    const initials = name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
    const color = SEED_COLORS[id.length % SEED_COLORS.length];
    return {
      id, name, major, gender, freeDays: free, classDays: cls,
      email: `${id}@kbu.ac.th`, password: "demo123",
      avatar: seedAvatar({ initials, color }),
      verified: true, extra: "",
    };
  }

  const seedUsers = [
    makeSeedUser("6511000001", "Ploy Sirisak", "Computer Science", "Female", ["Mon", "Wed", "Fri"], ["Tue", "Thu"]),
    makeSeedUser("6511000002", "Nat Anuwat", "Business Administration", "Male", ["Tue", "Thu", "Sat"], ["Mon", "Wed"]),
    makeSeedUser("6511000003", "Mint Chayapa", "Nursing", "Female", ["Sat", "Sun"], ["Mon", "Tue", "Wed"]),
    makeSeedUser("6511000004", "Book Teerapat", "Engineering", "Male", ["Mon", "Tue", "Wed", "Thu"], ["Fri"]),
    makeSeedUser("6511000005", "Fah Warisara", "Communication Arts", "Female", ["Wed", "Fri", "Sun"], ["Mon", "Tue"]),
    makeSeedUser("6511000006", "Kong Pasin", "Accounting", "Male", ["Thu", "Fri", "Sat"], ["Mon", "Wed"]),
  ];

  /* ------------------------------ App state ----------------------------- */

  const state = {
    users: {},          // id -> user object (includes seed + signed-up users)
    currentUserId: null,
    pendingSignup: null, // { id, name, email, password, code, expiresAt, mode:'signup' }
    pendingReset: null,  // for forgot-password: { id, email, code, expiresAt }
    pendingChangePw: null, // for logged-in change password: { code, expiresAt }
    friendships: {},    // userId -> Set of friend ids
    messages: {},       // "idA|idB" (sorted) -> [ {from, type, content, ts} ]
    violations: {},     // userId -> count
    suspendedUntil: {}, // userId -> timestamp
    activeChatFriendId: null,
  };

  seedUsers.forEach((u) => (state.users[u.id] = u));

  /* --------------------------------- Utils -------------------------------- */

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function showScreen(id) {
    $$(".screen").forEach((s) => s.classList.remove("active"));
    const target = document.getElementById(id);
    if (target) target.classList.add("active");
    window.scrollTo(0, 0);
  }

  function toast(message, kind = "info", duration = 4200) {
    const container = $("#toast-container");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), duration);
  }

  function genCode() {
    // TEMP (frontend-only testing, no backend yet): always return a fixed
    // code so you don't have to read it out of the toast/console each time.
    // Revert to the random version below once the real backend is wired up.
    return "555555";
    // return String(Math.floor(100000 + Math.random() * 900000));
  }

  function pairKey(a, b) {
    return [a, b].sort().join("|");
  }

  function fmtMMSS(ms) {
    const total = Math.max(0, Math.ceil(ms / 1000));
    const m = String(Math.floor(total / 60)).padStart(2, "0");
    const s = String(total % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  /* Simulated email send — shows the code in a toast/banner instead of a
     real inbox, since this is a static front-end demo with no mail server. */
  function sendVerificationEmail(email, code) {
    console.log(`[demo] Verification code for ${email}: ${code}`);
    toast(`Demo mode: code sent to ${email} → ${code}`, "info", 8000);
  }

  /* ------------------------------------------------------------------------
     Generic "code entry" widget: renders 6 boxes, wires auto-advance/backspace,
     and returns helpers to read/clear/focus it.
     ---------------------------------------------------------------------- */
  function buildCodeInputs(container) {
    container.innerHTML = "";
    const inputs = [];
    for (let i = 0; i < 6; i++) {
      const inp = document.createElement("input");
      inp.type = "text";
      inp.inputMode = "numeric";
      inp.maxLength = 1;
      inp.autocomplete = "one-time-code";
      inp.addEventListener("input", () => {
        inp.value = inp.value.replace(/[^0-9]/g, "");
        if (inp.value && i < 5) inputs[i + 1].focus();
      });
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !inp.value && i > 0) inputs[i - 1].focus();
      });
      container.appendChild(inp);
      inputs.push(inp);
    }
    return {
      value: () => inputs.map((i) => i.value).join(""),
      clear: () => { inputs.forEach((i) => (i.value = "")); inputs[0].focus(); },
      disable: (v) => inputs.forEach((i) => (i.disabled = v)),
      focusFirst: () => inputs[0].focus(),
    };
  }

  /* A small reusable countdown timer bound to a <span>. Calls onExpire once. */
  function startCountdown(spanEl, durationMs, onExpire) {
    const expiresAt = Date.now() + durationMs;
    spanEl.textContent = fmtMMSS(durationMs);
    const id = setInterval(() => {
      const left = expiresAt - Date.now();
      if (left <= 0) {
        spanEl.textContent = "00:00";
        clearInterval(id);
        onExpire && onExpire();
      } else {
        spanEl.textContent = fmtMMSS(left);
      }
    }, 250);
    return { cancel: () => clearInterval(id), expiresAt };
  }

  /* =========================================================================
     LOGIN
     ========================================================================= */

  $("#login-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const id = $("#login-id").value.trim();
    const password = $("#login-password").value;
    const errEl = $("#login-error");
    errEl.textContent = "";

    const user = state.users[id];
    if (!user || user.password !== password) {
      errEl.textContent = "Incorrect Student ID or password.";
      return;
    }
    if (!user.verified) {
      errEl.textContent = "This account hasn't been verified yet. Please sign up again.";
      return;
    }
    logIn(user.id);
  });

  function logIn(userId) {
    state.currentUserId = userId;
    const user = state.users[userId];
    $("#topbar-avatar").src = user.avatar || AVATAR_FALLBACK;
    $("#topbar-name").textContent = user.name.split(" ")[0];
    populateFilterOptions();
    renderResults(getAllOtherUsers());
    showScreen("screen-main");
  }

  $("#logout-btn").addEventListener("click", () => {
    state.currentUserId = null;
    state.activeChatFriendId = null;
    showScreen("screen-login");
  });

  /* =========================================================================
     SIGN UP  →  VERIFY  →  PROFILE SETUP
     ========================================================================= */

  $("#go-signup").addEventListener("click", () => showScreen("screen-signup"));
  $("#go-contact").addEventListener("click", () => $("#contact-modal").classList.remove("hidden"));
  $("#close-contact-modal").addEventListener("click", () => $("#contact-modal").classList.add("hidden"));
  $$(".back-btn").forEach((b) =>
    b.addEventListener("click", () => showScreen(b.dataset.target))
  );
  $$(".tab-btn").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (btn.dataset.tab === "login") $$(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      else showScreen("screen-signup");
    })
  );

  $("#signup-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const id = $("#signup-id").value.trim();
    const name = $("#signup-name").value.trim();
    const email = $("#signup-email").value.trim();
    const password = $("#signup-password").value;
    const errEl = $("#signup-error");
    errEl.textContent = "";

    if (!id || !name || !email || password.length < 6) {
      errEl.textContent = "Please fill every field (password: 6+ characters).";
      return;
    }
    if (state.users[id]) {
      errEl.textContent = "An account with this Student ID already exists.";
      return;
    }

    const code = genCode();
    state.pendingSignup = {
      id, name, email, password,
      code, attempts: 0,
      expiresAt: Date.now() + 2 * 60 * 1000,
    };
    sendVerificationEmail(email, code);
    showScreen("screen-verify");
    openVerifyScreen({
      infoText: `We sent a 6-digit code to ${email}.`,
      onSuccess: completeSignup,
      getPending: () => state.pendingSignup,
      onResend: () => {
        const p = state.pendingSignup;
        p.code = genCode();
        p.expiresAt = Date.now() + 2 * 60 * 1000;
        p.attempts = 0;
        sendVerificationEmail(p.email, p.code);
      },
    });
  });

  function completeSignup() {
    const p = state.pendingSignup;
    const user = {
      id: p.id, name: p.name, email: p.email, password: p.password,
      major: "", gender: "", freeDays: [], classDays: [],
      avatar: "", verified: true, extra: "",
    };
    state.users[p.id] = user;
    state.currentUserId = p.id;
    state.pendingSignup = null;
    toast("Email verified! Let's set up your profile.", "success");
    openProfileSetup();
  }

  /* --------- shared verify screen wiring (used by signup + forgot pw + change pw kept separate for clarity) --------- */
  let verifyCtl = null;
  function openVerifyScreen({ infoText, onSuccess, getPending, onResend }) {
    $("#verify-info").textContent = infoText;
    $("#verify-error").textContent = "";
    const codeCtl = buildCodeInputs($("#code-inputs"));
    codeCtl.disable(false);
    codeCtl.focusFirst();
    $("#resend-btn").disabled = true;

    if (verifyCtl) verifyCtl.timer.cancel();
    const timer = startCountdown($("#verify-timer"), getPending().expiresAt - Date.now(), () => {
      codeCtl.disable(true);
      $("#verify-error").textContent = "Code expired. Tap “Resend code” to get a new one.";
      $("#resend-btn").disabled = false;
    });
    verifyCtl = { codeCtl, timer, onSuccess, getPending, onResend };
  }

  $("#verify-btn").addEventListener("click", () => {
    if (!verifyCtl) return;
    const pending = verifyCtl.getPending();
    if (!pending) return;
    const entered = verifyCtl.codeCtl.value();
    if (entered.length < 6) {
      $("#verify-error").textContent = "Enter all 6 digits.";
      return;
    }
    if (Date.now() > pending.expiresAt) {
      $("#verify-error").textContent = "Code expired. Tap “Resend code” to get a new one.";
      return;
    }
    if (entered !== pending.code) {
      pending.attempts = (pending.attempts || 0) + 1;
      $("#verify-error").textContent = `Incorrect code. Please try again (attempt ${pending.attempts}).`;
      verifyCtl.codeCtl.clear();
      return;
    }
    verifyCtl.timer.cancel();
    verifyCtl.onSuccess();
  });

  $("#resend-btn").addEventListener("click", () => {
    if (!verifyCtl) return;
    verifyCtl.onResend();
    const pending = verifyCtl.getPending();
    openVerifyScreen({
      infoText: $("#verify-info").textContent,
      onSuccess: verifyCtl.onSuccess,
      getPending: verifyCtl.getPending,
      onResend: verifyCtl.onResend,
    });
    toast("A new code has been sent.", "success");
  });

  /* --------------------------- Profile setup --------------------------- */

  const freeDaysCtl = buildDayPicker($("#free-days"));
  const classDaysCtl = buildDayPicker($("#class-days"));

  function buildDayPicker(container) {
    const selected = new Set();
    DAYS.forEach((day) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "day-chip";
      chip.textContent = day;
      chip.addEventListener("click", () => {
        if (selected.has(day)) { selected.delete(day); chip.classList.remove("selected"); }
        else { selected.add(day); chip.classList.add("selected"); }
      });
      container.appendChild(chip);
    });
    return {
      values: () => Array.from(selected),
      reset: () => { selected.clear(); $$(".day-chip", container).forEach((c) => c.classList.remove("selected")); },
    };
  }

  function openProfileSetup() {
    $("#profile-setup-form").reset();
    freeDaysCtl.reset();
    classDaysCtl.reset();
    $("#avatar-preview").classList.add("hidden");
    $("#avatar-placeholder").classList.remove("hidden");
    showScreen("screen-profile-setup");
  }

  let uploadedAvatarDataUrl = "";
  $("#avatar-input").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      uploadedAvatarDataUrl = reader.result;
      $("#avatar-preview").src = uploadedAvatarDataUrl;
      $("#avatar-preview").classList.remove("hidden");
      $("#avatar-placeholder").classList.add("hidden");
    };
    reader.readAsDataURL(file);
  });

  $("#profile-setup-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const user = state.users[state.currentUserId];
    user.gender = $("#setup-gender").value;
    user.major = $("#setup-major").value.trim();
    user.freeDays = freeDaysCtl.values();
    user.classDays = classDaysCtl.values();
    user.avatar = uploadedAvatarDataUrl || seedAvatar({
      initials: user.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase(),
      color: SEED_COLORS[user.id.length % SEED_COLORS.length],
    });
    uploadedAvatarDataUrl = "";
    toast("Profile saved. Welcome to StudyBuddy!", "success");
    logIn(user.id);
  });

  /* =========================================================================
     FORGOT PASSWORD (logged out)
     ========================================================================= */

  $("#go-forgot").addEventListener("click", () => {
    $("#forgot-request-form").classList.remove("hidden");
    $("#forgot-reset-form").classList.add("hidden");
    $("#forgot-error").textContent = "";
    $("#forgot-id").value = "";
    $("#forgot-email").value = "";
    showScreen("screen-forgot");
  });

  $("#forgot-request-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const id = $("#forgot-id").value.trim();
    const email = $("#forgot-email").value.trim();
    const errEl = $("#forgot-error");
    const user = state.users[id];
    if (!user || user.email.toLowerCase() !== email.toLowerCase()) {
      errEl.textContent = "We couldn't match that Student ID with that email.";
      return;
    }
    errEl.textContent = "";
    const code = genCode();
    state.pendingReset = { id, email, code, attempts: 0, expiresAt: Date.now() + 2 * 60 * 1000 };
    sendVerificationEmail(email, code);

    $("#forgot-request-form").classList.add("hidden");
    $("#forgot-reset-form").classList.remove("hidden");
    const codeCtl = buildCodeInputs($("#forgot-code-inputs"));
    codeCtl.focusFirst();
    $("#forgot-resend-btn").disabled = true;
    const timer = startCountdown($("#forgot-timer"), state.pendingReset.expiresAt - Date.now(), () => {
      codeCtl.disable(true);
      $("#forgot-reset-error").textContent = "Code expired. Tap “Resend code”.";
      $("#forgot-resend-btn").disabled = false;
    });
    state.pendingReset._codeCtl = codeCtl;
    state.pendingReset._timer = timer;
  });

  $("#forgot-resend-btn").addEventListener("click", () => {
    const p = state.pendingReset;
    if (!p) return;
    p.code = genCode();
    p.attempts = 0;
    p.expiresAt = Date.now() + 2 * 60 * 1000;
    sendVerificationEmail(p.email, p.code);
    p._timer.cancel();
    p._codeCtl.disable(false);
    p._codeCtl.clear();
    $("#forgot-reset-error").textContent = "";
    $("#forgot-resend-btn").disabled = true;
    p._timer = startCountdown($("#forgot-timer"), p.expiresAt - Date.now(), () => {
      p._codeCtl.disable(true);
      $("#forgot-reset-error").textContent = "Code expired. Tap “Resend code”.";
      $("#forgot-resend-btn").disabled = false;
    });
    toast("A new code has been sent.", "success");
  });

  $("#forgot-reset-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = state.pendingReset;
    const errEl = $("#forgot-reset-error");
    if (!p) return;
    const entered = p._codeCtl.value();
    const newPassword = $("#forgot-new-password").value;

    if (Date.now() > p.expiresAt) { errEl.textContent = "Code expired. Tap “Resend code”."; return; }
    if (entered.length < 6) { errEl.textContent = "Enter all 6 digits."; return; }
    if (entered !== p.code) {
      p.attempts++;
      errEl.textContent = `Incorrect code. Please try again (attempt ${p.attempts}).`;
      p._codeCtl.clear();
      return;
    }
    if (newPassword.length < 6) { errEl.textContent = "New password must be at least 6 characters."; return; }

    state.users[p.id].password = newPassword;
    p._timer.cancel();
    state.pendingReset = null;
    toast("Password updated. Please log in.", "success");
    showScreen("screen-login");
  });

  /* =========================================================================
     TOP-LEFT PROFILE STATUS MODAL + CHANGE PASSWORD (logged in)
     ========================================================================= */

  $("#profile-icon-btn").addEventListener("click", () => {
    const user = state.users[state.currentUserId];
    $("#modal-avatar").src = user.avatar || AVATAR_FALLBACK;
    $("#modal-name").textContent = user.name;
    $("#modal-id").textContent = `Student ID: ${user.id}`;
    $("#modal-major").textContent = user.major || "—";
    $("#modal-gender").textContent = user.gender || "—";
    $("#modal-free").textContent = user.freeDays.length ? user.freeDays.join(", ") : "—";
    $("#modal-class").textContent = user.classDays.length ? user.classDays.join(", ") : "—";
    $("#profile-modal").classList.remove("hidden");
  });
  $("#close-profile-modal").addEventListener("click", () => $("#profile-modal").classList.add("hidden"));

  $("#open-change-password").addEventListener("click", () => {
    $("#profile-modal").classList.add("hidden");
    $("#cp-request-form").classList.remove("hidden");
    $("#cp-verify-form").classList.add("hidden");
    $("#cp-request-error").textContent = "";
    $("#change-password-modal").classList.remove("hidden");
  });
  $("#close-change-password").addEventListener("click", () => $("#change-password-modal").classList.add("hidden"));

  $("#cp-request-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const user = state.users[state.currentUserId];
    const code = genCode();
    state.pendingChangePw = { code, attempts: 0, expiresAt: Date.now() + 2 * 60 * 1000 };
    sendVerificationEmail(user.email, code);

    $("#cp-request-form").classList.add("hidden");
    $("#cp-verify-form").classList.remove("hidden");
    $("#cp-verify-error").textContent = "";
    $("#cp-new-password").value = "";
    const codeCtl = buildCodeInputs($("#cp-code-inputs"));
    codeCtl.focusFirst();
    $("#cp-resend-btn").disabled = true;
    const timer = startCountdown($("#cp-timer"), state.pendingChangePw.expiresAt - Date.now(), () => {
      codeCtl.disable(true);
      $("#cp-verify-error").textContent = "Code expired. Tap “Resend code”.";
      $("#cp-resend-btn").disabled = false;
    });
    state.pendingChangePw._codeCtl = codeCtl;
    state.pendingChangePw._timer = timer;
  });

  $("#cp-resend-btn").addEventListener("click", () => {
    const p = state.pendingChangePw;
    if (!p) return;
    const user = state.users[state.currentUserId];
    p.code = genCode();
    p.attempts = 0;
    p.expiresAt = Date.now() + 2 * 60 * 1000;
    sendVerificationEmail(user.email, p.code);
    p._timer.cancel();
    p._codeCtl.disable(false);
    p._codeCtl.clear();
    $("#cp-verify-error").textContent = "";
    $("#cp-resend-btn").disabled = true;
    p._timer = startCountdown($("#cp-timer"), p.expiresAt - Date.now(), () => {
      p._codeCtl.disable(true);
      $("#cp-verify-error").textContent = "Code expired. Tap “Resend code”.";
      $("#cp-resend-btn").disabled = false;
    });
    toast("A new code has been sent.", "success");
  });

  $("#cp-verify-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const p = state.pendingChangePw;
    const errEl = $("#cp-verify-error");
    if (!p) return;
    const entered = p._codeCtl.value();
    const newPassword = $("#cp-new-password").value;

    if (Date.now() > p.expiresAt) { errEl.textContent = "Code expired. Tap “Resend code”."; return; }
    if (entered.length < 6) { errEl.textContent = "Enter all 6 digits."; return; }
    if (entered !== p.code) {
      p.attempts++;
      errEl.textContent = `Incorrect code. Please try again (attempt ${p.attempts}).`;
      p._codeCtl.clear();
      return;
    }
    if (newPassword.length < 6) { errEl.textContent = "New password must be at least 6 characters."; return; }

    state.users[state.currentUserId].password = newPassword;
    p._timer.cancel();
    state.pendingChangePw = null;
    $("#change-password-modal").classList.add("hidden");
    toast("Password updated.", "success");
  });

  /* =========================================================================
     SEARCH / DISCOVER
     ========================================================================= */

  function getAllOtherUsers() {
    return Object.values(state.users).filter((u) => u.id !== state.currentUserId && u.verified);
  }

  function populateFilterOptions() {
    const majorSel = $("#filter-major");
    const freeSel = $("#filter-freetime");
    majorSel.innerHTML = '<option value="">All majors</option>';
    MAJORS.forEach((m) => {
      const o = document.createElement("option");
      o.value = m; o.textContent = m;
      majorSel.appendChild(o);
    });
    freeSel.innerHTML = '<option value="">Any free day</option>';
    DAYS.forEach((d) => {
      const o = document.createElement("option");
      o.value = d; o.textContent = `Free on ${d}`;
      freeSel.appendChild(o);
    });
  }

  function runSearch() {
    const q = $("#search-input").value.trim().toLowerCase();
    const major = $("#filter-major").value;
    const freeDay = $("#filter-freetime").value;
    const extra = $("#filter-extra").value.trim().toLowerCase();

    const results = getAllOtherUsers().filter((u) => {
      if (q && !(u.name.toLowerCase().includes(q) || u.major.toLowerCase().includes(q))) return false;
      if (major && u.major !== major) return false;
      if (freeDay && !u.freeDays.includes(freeDay)) return false;
      if (extra && !(u.extra || "").toLowerCase().includes(extra)) return false;
      return true;
    });
    renderResults(results);
  }

  $("#search-btn").addEventListener("click", runSearch);
  $("#search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
  $("#filter-major").addEventListener("change", runSearch);
  $("#filter-freetime").addEventListener("change", runSearch);
  $("#filter-extra").addEventListener("input", runSearch);

  function renderResults(list) {
    const grid = $("#results-grid");
    grid.innerHTML = "";
    if (!list.length) {
      grid.innerHTML = `<div class="empty-state">No matches yet — try a different major or free day.</div>`;
      return;
    }
    const myFriends = state.friendships[state.currentUserId] || new Set();
    list.forEach((u) => {
      const card = document.createElement("div");
      card.className = "result-card";
      const isFriend = myFriends.has(u.id);
      card.innerHTML = `
        <img src="${u.avatar || AVATAR_FALLBACK}" alt="">
        <h4>${escapeHtml(u.name)}</h4>
        <div class="rc-major">${escapeHtml(u.major || "Undeclared")}</div>
        <div class="rc-tags">
          ${u.freeDays.slice(0, 3).map((d) => `<span class="tag">Free ${d}</span>`).join("")}
        </div>
        <button class="btn ${isFriend ? "btn-outline added" : "btn-primary"} btn-small add-friend-btn" data-id="${u.id}">
          ${isFriend ? "Message" : "Add friend & chat"}
        </button>
      `;
      grid.appendChild(card);
    });
    $$(".add-friend-btn", grid).forEach((btn) =>
      btn.addEventListener("click", () => addFriendAndChat(btn.dataset.id))
    );
  }

  function escapeHtml(str) {
    return (str || "").replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function addFriendAndChat(friendId) {
    const me = state.currentUserId;
    if (!state.friendships[me]) state.friendships[me] = new Set();
    if (!state.friendships[friendId]) state.friendships[friendId] = new Set();
    state.friendships[me].add(friendId);
    state.friendships[friendId].add(me);
    openChatScreen(friendId);
  }

  /* =========================================================================
     CHAT
     ========================================================================= */

  $("#open-chat-btn").addEventListener("click", () => openChatScreen(state.activeChatFriendId));
  $("#chat-back-btn").addEventListener("click", () => {
    showScreen("screen-main");
    renderResults(getAllOtherUsers());
  });

  function openChatScreen(friendId) {
    renderFriendsList();
    showScreen("screen-chat");
    if (friendId) selectChatFriend(friendId);
  }

  function renderFriendsList() {
    const wrap = $("#friends-list");
    wrap.innerHTML = "";
    const friendIds = Array.from(state.friendships[state.currentUserId] || []);
    if (!friendIds.length) {
      wrap.innerHTML = `<div class="friends-empty">No chats yet. Add a study partner from search to start one.</div>`;
      return;
    }
    friendIds.forEach((fid) => {
      const friend = state.users[fid];
      const key = pairKey(state.currentUserId, fid);
      const msgs = state.messages[key] || [];
      const last = msgs[msgs.length - 1];
      const item = document.createElement("div");
      item.className = "friend-item" + (fid === state.activeChatFriendId ? " active" : "");
      item.innerHTML = `
        <img src="${friend.avatar || AVATAR_FALLBACK}" alt="">
        <div>
          <div class="fi-name">${escapeHtml(friend.name)}</div>
          <div class="fi-last">${last ? summarizeMsg(last) : "Say hi 👋"}</div>
        </div>
      `;
      item.addEventListener("click", () => selectChatFriend(fid));
      wrap.appendChild(item);
    });
  }

  function summarizeMsg(m) {
    if (m.type === "text") return escapeHtml(m.content);
    if (m.type === "gif") return "GIF";
    if (m.type === "voice") return "Voice message";
    if (m.type === "system") return m.content;
    return "";
  }

  function selectChatFriend(friendId) {
    state.activeChatFriendId = friendId;
    renderFriendsList();
    const friend = state.users[friendId];
    $("#chat-partner-avatar").src = friend.avatar || AVATAR_FALLBACK;
    $("#chat-partner-name").textContent = friend.name;
    $("#chat-partner-status").textContent = friend.major || "";
    $("#chat-empty").classList.add("hidden");
    $("#chat-body").classList.remove("hidden");
    renderMessages();
    updateSuspensionUI();
  }

  function renderMessages() {
    const box = $("#chat-messages");
    box.innerHTML = "";
    const key = pairKey(state.currentUserId, state.activeChatFriendId);
    const msgs = state.messages[key] || [];
    msgs.forEach((m) => box.appendChild(renderMessageEl(m)));
    box.scrollTop = box.scrollHeight;
  }

  function renderMessageEl(m) {
    const div = document.createElement("div");
    if (m.type === "system") {
      div.className = "msg system";
      div.textContent = m.content;
      return div;
    }
    div.className = "msg " + (m.from === state.currentUserId ? "me" : "them");
    if (m.type === "text") {
      div.textContent = m.content;
    } else if (m.type === "gif") {
      const img = document.createElement("img");
      img.className = "gif";
      img.src = m.content;
      img.alt = "GIF";
      div.appendChild(img);
    } else if (m.type === "voice") {
      const audio = document.createElement("audio");
      audio.controls = true;
      audio.src = m.content;
      div.appendChild(audio);
    }
    return div;
  }

  function pushMessage(type, content) {
    const key = pairKey(state.currentUserId, state.activeChatFriendId);
    if (!state.messages[key]) state.messages[key] = [];
    state.messages[key].push({ from: state.currentUserId, type, content, ts: Date.now() });
    renderMessages();
    renderFriendsList();
  }

  function pushSystemMessage(text) {
    const key = pairKey(state.currentUserId, state.activeChatFriendId);
    if (!state.messages[key]) state.messages[key] = [];
    state.messages[key].push({ from: "system", type: "system", content: text, ts: Date.now() });
    renderMessages();
  }

  /* ------------------------------ Moderation ----------------------------- */
  // Demo-only keyword filter. In production, pair this with a real moderation
  // API (e.g. Perspective API / OpenAI moderation) for text, and a server-side
  // image-safety API for photos — client-side filtering can always be bypassed.
  const BANNED_WORDS = [
    "fuck", "shit", "bitch", "asshole", "bastard", "slut", "whore",
    "nigger", "faggot", "retard", // flagged as hate-speech/slur placeholders to block
  ];

  function moderateText(text) {
    const lower = text.toLowerCase();
    const hit = BANNED_WORDS.find((w) => lower.includes(w));
    return { blocked: Boolean(hit) };
  }

  // Placeholder for image moderation — always "passes" in this demo because
  // nudity detection needs a real ML service running server-side.
  function moderateImage(_file) {
    return { blocked: false };
  }

  function registerViolation() {
    const uid = state.currentUserId;
    state.violations[uid] = (state.violations[uid] || 0) + 1;
    toast("Your message does not meet our system guidelines", "warn");
    pushSystemMessage("⚠️ A message was removed for violating community guidelines.");
    if (state.violations[uid] >= 3) {
      state.suspendedUntil[uid] = Date.now() + 30 * 60 * 1000;
      state.violations[uid] = 0;
      toast("You've been temporarily suspended from chat for 30 minutes.", "warn", 6000);
      updateSuspensionUI();
    }
  }

  function isSuspended() {
    const until = state.suspendedUntil[state.currentUserId];
    return until && until > Date.now();
  }

  let suspensionTicker = null;
  function updateSuspensionUI() {
    const banner = $("#suspension-banner");
    const input = $("#chat-input");
    const sendBtn = $("#send-btn");
    const voiceBtn = $("#voice-btn");
    clearInterval(suspensionTicker);

    if (isSuspended()) {
      banner.classList.remove("hidden");
      input.disabled = true; sendBtn.disabled = true; voiceBtn.disabled = true;
      const tick = () => {
        const left = state.suspendedUntil[state.currentUserId] - Date.now();
        if (left <= 0) {
          banner.classList.add("hidden");
          input.disabled = false; sendBtn.disabled = false; voiceBtn.disabled = false;
          clearInterval(suspensionTicker);
          toast("Your suspension has ended. Please follow the community guidelines.", "info");
        } else {
          banner.textContent = `You're temporarily suspended for repeated violations. Try again in ${fmtMMSS(left)}.`;
        }
      };
      tick();
      suspensionTicker = setInterval(tick, 1000);
    } else {
      banner.classList.add("hidden");
      input.disabled = false; sendBtn.disabled = false; voiceBtn.disabled = false;
    }
  }

  /* ------------------------------ Sending text ---------------------------- */

  function sendCurrentText() {
    if (isSuspended()) return;
    const input = $("#chat-input");
    const text = input.value.trim();
    if (!text) return;
    const mod = moderateText(text);
    if (mod.blocked) {
      registerViolation();
      input.value = "";
      return;
    }
    pushMessage("text", text);
    input.value = "";
  }
  $("#send-btn").addEventListener("click", sendCurrentText);
  $("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter") sendCurrentText(); });

  /* ------------------------------- Emoji picker --------------------------- */

  const EMOJIS = ["😀","😂","😍","😊","😢","😮","😎","🥳","👍","🙏","🔥","🎉","📚","✏️","☕","💡","❤️","😴"];
  const emojiPicker = $("#emoji-picker");
  EMOJIS.forEach((e) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = e;
    b.addEventListener("click", () => { $("#chat-input").value += e; $("#chat-input").focus(); });
    emojiPicker.appendChild(b);
  });

  $("#emoji-btn").addEventListener("click", () => togglePicker("emoji-picker"));
  $("#gif-btn").addEventListener("click", () => togglePicker("gif-picker"));

  function togglePicker(id) {
    const row = $("#picker-row");
    const isHidden = $("#" + id).classList.contains("hidden");
    $("#emoji-picker").classList.add("hidden");
    $("#gif-picker").classList.add("hidden");
    if (isHidden) {
      $("#" + id).classList.remove("hidden");
      row.classList.remove("hidden");
    } else {
      row.classList.add("hidden");
    }
  }

  /* --------------------------------- GIFs ---------------------------------
     No Giphy API key is configured in this demo, so a small built-in sticker
     set is used instead. To go live with real GIF search, get a free key at
     https://developers.giphy.com and fetch from their API inside loadGifs(). */
  const GIPHY_API_KEY = ""; // <- add your key here to enable real GIF search
  const STICKER_SET = [
    { label: "Nice!", emoji: "👏" }, { label: "Let's go", emoji: "🚀" },
    { label: "Studying", emoji: "📖" }, { label: "Coffee time", emoji: "☕" },
    { label: "So tired", emoji: "😩" }, { label: "Celebrate", emoji: "🎉" },
  ];
  function stickerDataUrl(s) {
    return "data:image/svg+xml;utf8," + encodeURIComponent(
      `<svg xmlns='http://www.w3.org/2000/svg' width='140' height='100'>
         <rect width='140' height='100' rx='14' fill='#E9E7FF'/>
         <text x='70' y='50' font-size='34' text-anchor='middle'>${s.emoji}</text>
         <text x='70' y='82' font-size='11' text-anchor='middle' fill='#5B4BFF' font-family='sans-serif'>${s.label}</text>
       </svg>`
    );
  }
  const gifPicker = $("#gif-picker");
  if (!GIPHY_API_KEY) {
    const note = document.createElement("div");
    note.className = "gif-note";
    note.textContent = "Demo stickers shown below — add a Giphy API key in app.js for real GIF search.";
    gifPicker.appendChild(note);
  }
  STICKER_SET.forEach((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.style.fontSize = "22px";
    b.title = s.label;
    b.textContent = s.emoji;
    b.addEventListener("click", () => {
      if (isSuspended()) return;
      pushMessage("gif", stickerDataUrl(s));
      togglePicker("gif-picker");
    });
    gifPicker.appendChild(b);
  });

  /* ----------------------------- Voice messages ---------------------------- */

  let mediaRecorder = null;
  let audioChunks = [];

  $("#voice-btn").addEventListener("click", async () => {
    if (isSuspended()) return;
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      toast("Voice recording isn't supported in this browser.", "warn");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunks = [];
      mediaRecorder = new MediaRecorder(stream);
      mediaRecorder.ondataavailable = (e) => audioChunks.push(e.data);
      mediaRecorder.start();
      $("#recording-indicator").classList.remove("hidden");
    } catch (err) {
      toast("Microphone permission was denied.", "warn");
    }
  });

  $("#stop-recording-btn").addEventListener("click", () => {
    if (!mediaRecorder) return;
    mediaRecorder.onstop = () => {
      const blob = new Blob(audioChunks, { type: "audio/webm" });
      const url = URL.createObjectURL(blob);
      pushMessage("voice", url);
      mediaRecorder.stream.getTracks().forEach((t) => t.stop());
      mediaRecorder = null;
    };
    mediaRecorder.stop();
    $("#recording-indicator").classList.add("hidden");
  });

  $("#cancel-recording-btn").addEventListener("click", () => {
    if (!mediaRecorder) return;
    mediaRecorder.onstop = () => mediaRecorder.stream.getTracks().forEach((t) => t.stop());
    mediaRecorder.stop();
    mediaRecorder = null;
    $("#recording-indicator").classList.add("hidden");
  });

  /* =========================================================================
     Init
     ========================================================================= */
  showScreen("screen-login");
})();