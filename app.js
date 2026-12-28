/* =========================================================================
   StudyBuddy — front-end prototype
   -------------------------------------------------------------------------
   NOTE
   - User accounts, friends and chat messages are stored by the backend (see
     /backend); the chat screen refreshes by polling every few seconds.
   - Verification codes are emailed by the backend. Only when the backend runs
     locally without email settings does it fall back to a fixed demo code
     (it tells this page, which then shows a hint).
   - Passwords are hashed by the backend; this file never stores them.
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

  /* ------------------------------ App state ----------------------------- */

  const state = {
    users: {},          // id -> user object (includes seed + signed-up users)
    currentUserId: null,
    directory: new Set(), // ids the server currently lists in search (blocked people are left out)
    friends: [],        // friends from the backend (with lastMessage)
    friendIds: new Set(),
    requestsIn: [],     // students who asked to connect with me
    requestsOut: new Set(), // ids I have asked (pending, or quietly declined: looks the same)
    activeChatFriendId: null,
  };

  /* --------------------------------- Utils -------------------------------- */

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function showScreen(id) {
    $("#boot-splash").classList.add("hidden");
    const inChat = id === "screen-chat";
    if (!inChat && pollTimer) stopPolling();
    const inStudy = id === "screen-study";
    if (!inStudy) study.stop();
    $("#mobile-nav").hidden = !inChat && !inStudy && id !== "screen-main";
    $("#nav-study").setAttribute("aria-current", inStudy ? "page" : "false");
    $("#nav-find").setAttribute("aria-current", inChat || inStudy ? "false" : "page");
    $("#nav-chats").setAttribute("aria-current", inChat ? "page" : "false");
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

  function fmtMMSS(ms) {
    const total = Math.max(0, Math.ceil(ms / 1000));
    const m = String(Math.floor(total / 60)).padStart(2, "0");
    const s = String(total % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  /* Tell the user a code was emailed. `res` is the backend's reply; it only
     contains `devHint` when a local backend has no email service configured. */
  function notifyCodeSent(email, res) {
    if (res && res.devHint) {
      toast(`Local mode (no email service): use code ${res.devHint}`, "info", 8000);
    } else {
      toast(`We emailed a 6-digit code to ${email}. Check your inbox (and spam folder).`, "info", 7000);
    }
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
     API  (accounts are stored in the backend database)
     ========================================================================= */

  const API_BASE = window.STUDYBUDDY_API || "http://127.0.0.1:8000";
  let token = localStorage.getItem("sb_token") || null;

  async function api(path, { method = "GET", body } = {}) {
    const headers = { "Content-Type": "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    const session = token;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 120000);
    let res, data;
    try {
      res = await fetch(API_BASE + path, { method, headers, signal: controller.signal, body: body ? JSON.stringify(body) : undefined });
      data = await res.json();
    } catch {
      throw new Error("Can't reach the server. It may be starting up — please try again in a moment.");
    } finally {
      clearTimeout(timeout);
    }
    if (session !== token) throw new Error("Session changed.");
    if (!res.ok) {
      if (res.status === 401 && token && !path.startsWith("/auth/login") && !path.startsWith("/users/me/delete")) {
        endSession();
        // Shows e.g. "This account is suspended until …" when an admin acted.
        throw new Error(data.detail || "Your session expired. Please log in again.");
      }
      let msg = data.detail || "Something went wrong.";
      let extra = null;
      if (msg && typeof msg === "object" && !Array.isArray(msg)) { extra = msg; msg = msg.message || "Something went wrong."; }
      if (Array.isArray(msg)) msg = msg.map((e) => e.msg.replace(/^Value error, /, "")).join(" ");
      const err = new Error(msg);
      err.status = res.status;
      err.data = extra;
      throw err;
    }
    return data;
  }

  // Give users without a photo a generated initials avatar, and cache them.
  function remember(u) {
    if (u.hasPhoto === undefined) u.hasPhoto = !!u.avatar;   // real uploaded photo vs generated initials
    if (!u.avatar) {
      const initials = u.deleted ? "?" : u.name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
      u.avatar = seedAvatar({ initials, color: u.deleted ? "#A5A5BC" : SEED_COLORS[u.id.length % SEED_COLORS.length] });
    }
    u.extra = u.extra || "";
    state.users[u.id] = u;
    return u;
  }

  function setBusy(btn, busy) {
    if (btn) btn.disabled = busy;
  }

  function endSession() {
    device.signOut(token);
    study.badge(0);
    token = null;
    localStorage.removeItem("sb_token");
    state.currentUserId = null;
    state.activeChatFriendId = null;
    state.users = {};            // forget everyone seen by the previous login
    state.directory = new Set();
    $("#setup-subjects").value = "";
    $("#subject-suggestions").replaceChildren();
    $("#filter-subject").replaceChildren();
    $("#search-input").value = "";
    $("#filter-major").value = "";
    $("#filter-freetime").value = "";
    state.friends = [];
    state.friendIds = new Set();
    state.requestsIn = [];
    state.requestsOut = new Set();
    updateInboxBadge();
    stopPolling();
    stopRequestsWatch();
    // Clear the previous user's open conversation.
    $("#profile-modal").classList.add("hidden");
    $("#chat-layout").classList.remove("chat-open");
    $("#chat-messages").innerHTML = "";
    $("#chat-body").classList.add("hidden");
    $("#chat-empty").classList.remove("hidden");
    showScreen("screen-login");
  }

  /* =========================================================================
     LOGIN
     ========================================================================= */

  function saveSession(data) {
    token = data.access_token;
    localStorage.setItem("sb_token", token);
    remember(data.user);
    state.currentUserId = data.user.id;
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("#login-id").value.trim();
    const password = $("#login-password").value;
    const errEl = $("#login-error");
    const btn = e.submitter || $("#login-form button[type=submit]");
    errEl.textContent = "";
    setBusy(btn, true);
    const progress = $("#login-progress");
    progress.textContent = "Signing in…";
    progress.classList.remove("hidden");
    const slow = setTimeout(() => {
      progress.textContent = "The server may be waking up. This can take a minute or two.";
    }, 3500);
    try {
      const session = await api("/auth/login", { method: "POST", body: { id, password } });
      if (session.user.role === "admin") {
        throw new Error("Admin accounts sign in on the admin page (admin.html).");
      }
      saveSession(session);
      await logIn();
    } catch (err) {
      if (err.data && err.data.retryAfter) startLoginLock(err.data.retryAfter);
      else errEl.textContent = err.message;
    } finally {
      clearTimeout(slow);
      progress.classList.add("hidden");
      if (!loginLockTimer) setBusy(btn, false);   // stay disabled while the lock countdown runs
    }
  });

  // Too many wrong passwords: show a live countdown and keep the button off until it ends.
  let loginLockTimer = null;
  function startLoginLock(seconds) {
    clearInterval(loginLockTimer);
    const btn = $("#login-form button[type=submit]");
    const errEl = $("#login-error");
    const until = Date.now() + seconds * 1000;
    btn.disabled = true;
    const tick = () => {
      const left = until - Date.now();
      if (left <= 0) {
        clearInterval(loginLockTimer);
        loginLockTimer = null;
        errEl.textContent = "";
        btn.disabled = false;
        return;
      }
      errEl.textContent = `Too many attempts. Try again in ${fmtMMSS(left)}.`;
    };
    tick();
    loginLockTimer = setInterval(tick, 1000);
  }

  async function logIn() {
    const user = state.users[state.currentUserId];
    $("#topbar-avatar").src = user.avatar || AVATAR_FALLBACK;
    $("#topbar-name").textContent = user.name.split(" ")[0];
    populateFilterOptions();
    const results = await Promise.allSettled([refreshDirectory(), refreshInbox()]);
    if (!token) return;
    if (results.some((r) => r.status === "rejected")) {
      showRecovery("Couldn’t load your classmates or chats. Check your connection and try again.");
      return;
    }
    runSearch();
    showScreen("screen-main");
    startRequestsWatch();
    device.openPending();
  }

  $("#logout-btn").addEventListener("click", endSession);

  /* =========================================================================
     SIGN UP  →  VERIFY  →  PROFILE SETUP
     ========================================================================= */

  $("#go-signup").addEventListener("click", () => showScreen("screen-signup"));
  $("#go-contact").addEventListener("click", () => $("#contact-modal").classList.remove("hidden"));
  $("#close-contact-modal").addEventListener("click", () => $("#contact-modal").classList.add("hidden"));
  $$(".back-btn").forEach((b) =>
    b.addEventListener("click", () => showScreen(b.dataset.target))
  );
  $$("#screen-login .tab-btn").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (btn.dataset.tab === "login") $$("#screen-login .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      else showScreen("screen-signup");
    })
  );

  const CODE_TTL = 10 * 60 * 1000;     // matches the backend (codes last 10 minutes)
  const RESEND_WAIT = 30 * 1000;       // matches the backend's resend cooldown

  // Enable a "Resend code" button after the cooldown (and again if the code expires).
  function enableResendLater(btn) {
    btn.disabled = true;
    setTimeout(() => { btn.disabled = false; }, RESEND_WAIT);
  }
  let pendingSignup = null; // { id, email }
  let verifyCtl = null;

  $("#signup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("#signup-id").value.trim();
    const name = $("#signup-name").value.trim();
    const email = $("#signup-email").value.trim();
    const password = $("#signup-password").value;
    const errEl = $("#signup-error");
    const btn = e.submitter || $("#signup-form button[type=submit]");
    errEl.textContent = "";

    if (!id || !name || !email || password.length < 6) {
      errEl.textContent = "Please fill every field (password: 6+ characters).";
      return;
    }
    if (!$("#signup-privacy").checked) {
      errEl.textContent = "Please read and accept the privacy notice to create an account.";
      return;
    }
    setBusy(btn, true);
    try {
      const sent = await api("/auth/signup", { method: "POST", body: { id, name, email, password, acceptedPrivacy: true } });
      pendingSignup = { id, email };
      notifyCodeSent(email, sent);
      showScreen("screen-verify");
      openVerifyScreen(`We sent a 6-digit code to ${email}.`);
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  function openVerifyScreen(infoText) {
    $("#verify-info").textContent = infoText;
    $("#verify-error").textContent = "";
    const codeCtl = buildCodeInputs($("#code-inputs"));
    codeCtl.focusFirst();
    enableResendLater($("#resend-btn"));

    if (verifyCtl) verifyCtl.timer.cancel();
    const timer = startCountdown($("#verify-timer"), CODE_TTL, () => {
      codeCtl.disable(true);
      $("#verify-error").textContent = "Code expired. Tap “Resend code” to get a new one.";
      $("#resend-btn").disabled = false;
    });
    verifyCtl = { codeCtl, timer };
  }

  $("#verify-btn").addEventListener("click", async () => {
    if (!verifyCtl || !pendingSignup) return;
    const entered = verifyCtl.codeCtl.value();
    if (entered.length < 6) {
      $("#verify-error").textContent = "Enter all 6 digits.";
      return;
    }
    const btn = $("#verify-btn");
    setBusy(btn, true);
    try {
      saveSession(await api("/auth/verify", { method: "POST", body: { id: pendingSignup.id, code: entered } }));
      verifyCtl.timer.cancel();
      pendingSignup = null;
      toast("Email verified! Let's set up your profile.", "success");
      openProfileSetup();
    } catch (err) {
      $("#verify-error").textContent = err.message;
      verifyCtl.codeCtl.clear();
    } finally {
      setBusy(btn, false);
    }
  });

  $("#resend-btn").addEventListener("click", async () => {
    if (!pendingSignup) return;
    try {
      const sent = await api("/auth/resend", { method: "POST", body: { id: pendingSignup.id } });
      notifyCodeSent(pendingSignup.email, sent);
      openVerifyScreen($("#verify-info").textContent);
      toast("A new code has been sent.", "success");
    } catch (err) {
      $("#verify-error").textContent = err.message;
    }
  });

  /* --------------------------- Profile setup --------------------------- */

  const freeDaysCtl = buildDayPicker($("#free-days"));
  const classDaysCtl = buildDayPicker($("#class-days"));

  function buildDayPicker(container) {
    const selected = new Set();
    const chips = {};
    DAYS.forEach((day) => {
      const chip = document.createElement("button");
      chips[day] = chip;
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
      set: (days) => {
        selected.clear();
        DAYS.forEach((d) => chips[d].classList.remove("selected"));
        (days || []).forEach((d) => { if (chips[d]) { selected.add(d); chips[d].classList.add("selected"); } });
      },
    };
  }

  // One screen, two modes: "setup" right after sign-up, "edit" from the profile popup.
  let profileMode = "setup";
  let removePhoto = false;

  function setPhotoPreview(src) {
    if (src) {
      $("#avatar-preview").src = src;
      $("#avatar-preview").classList.remove("hidden");
      $("#avatar-placeholder").classList.add("hidden");
    } else {
      $("#avatar-preview").classList.add("hidden");
      $("#avatar-placeholder").classList.remove("hidden");
    }
  }

  const normalize = (text) => (text || "").trim().replace(/\s+/g, " ").toLowerCase();

  function parseSubjects(text) {
    const subjects = new Map();
    for (const item of text.split(",")) {
      const name = item.trim().replace(/\s+/g, " ");
      if (name && !subjects.has(normalize(name))) subjects.set(normalize(name), name);
    }
    return [...subjects.values()];
  }

  // Suggest subjects from the visible directory so classmates can use the same spelling.
  function suggestSubjects() {
    const box = $("#subject-suggestions");
    const field = $("#setup-subjects");
    const selected = parseSubjects(field.value).map(normalize);
    box.replaceChildren();
    for (const option of $("#filter-subject").options) {
      if (selected.length >= 8 || box.childElementCount >= 6) break;
      if (!option.value || selected.includes(option.value)) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "+ " + option.textContent;
      button.addEventListener("click", () => {
        field.value = [...parseSubjects(field.value), option.textContent].join(", ");
        suggestSubjects();
        field.focus();
      });
      box.appendChild(button);
    }
    box.classList.toggle("hidden", !box.childElementCount);
  }
  $("#setup-subjects").addEventListener("input", suggestSubjects);
  $("#add-subjects").addEventListener("click", () => {
    openProfileEdit();
    $("#setup-subjects").focus();
  });

  function openProfileSetup() {
    profileMode = "setup";
    removePhoto = false;
    uploadedAvatarDataUrl = "";
    $("#profile-setup-form").reset();
    suggestSubjects();
    freeDaysCtl.reset();
    classDaysCtl.reset();
    setPhotoPreview("");
    $("#profile-title").textContent = "Set up your profile";
    $("#profile-subtitle").textContent = "This helps other students find you as a study match.";
    $("#profile-save-btn").textContent = "Finish setup";
    $("#setup-name-field").classList.add("hidden");
    $("#profile-cancel-btn").classList.add("hidden");
    $("#remove-photo-btn").classList.add("hidden");
    showScreen("screen-profile-setup");
  }

  function openProfileEdit() {
    const me = state.users[state.currentUserId];
    profileMode = "edit";
    removePhoto = false;
    uploadedAvatarDataUrl = "";
    $("#avatar-input").value = "";
    $("#setup-name").value = me.name;
    $("#setup-gender").value = me.gender || "";
    $("#setup-major").value = me.major || "";
    $("#setup-subjects").value = (me.subjects || []).join(", ");
    suggestSubjects();
    freeDaysCtl.set(me.freeDays);
    classDaysCtl.set(me.classDays);
    setPhotoPreview(me.hasPhoto ? me.avatar : "");
    $("#profile-title").textContent = "Edit your profile";
    $("#profile-subtitle").textContent = "Changes show up for other students right after you save.";
    $("#profile-save-btn").textContent = "Save changes";
    $("#setup-name-field").classList.remove("hidden");
    $("#profile-cancel-btn").classList.remove("hidden");
    $("#remove-photo-btn").classList.toggle("hidden", !me.hasPhoto);
    showScreen("screen-profile-setup");
  }

  $("#edit-profile-btn").addEventListener("click", () => {
    $("#profile-modal").classList.add("hidden");
    openProfileEdit();
  });
  $("#profile-cancel-btn").addEventListener("click", () => showScreen("screen-main"));
  $("#remove-photo-btn").addEventListener("click", () => {
    removePhoto = true;
    uploadedAvatarDataUrl = "";
    $("#avatar-input").value = "";
    setPhotoPreview("");
    $("#remove-photo-btn").classList.add("hidden");
  });

  let uploadedAvatarDataUrl = "";
  $("#avatar-input").addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 400 * 1024) {
      toast("Please choose a photo under 400 KB.", "warn");
      e.target.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      uploadedAvatarDataUrl = reader.result;
      removePhoto = false;
      setPhotoPreview(uploadedAvatarDataUrl);        // live preview; nothing is saved until the button is pressed
      if (profileMode === "edit") $("#remove-photo-btn").classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  });

  $("#profile-setup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter || $("#profile-save-btn");
    const gender = $("#setup-gender").value;
    const major = $("#setup-major").value.trim();
    if (!gender || !major) {
      toast("Please choose a gender and enter your major.", "warn");
      return;
    }
    const subjects = parseSubjects($("#setup-subjects").value);
    if (subjects.length > 8 || subjects.some((subject) => [...subject].length > 60)) {
      toast("Enter up to 8 subjects, each at most 60 characters.", "warn");
      $("#setup-subjects").focus();
      return;
    }
    const editing = profileMode === "edit";
    const body = {
      gender, major, subjects,
      freeDays: freeDaysCtl.values(),
      classDays: classDaysCtl.values(),
      avatar: uploadedAvatarDataUrl,
      removeAvatar: removePhoto,
    };
    if (editing) {
      body.name = $("#setup-name").value;
      if (!body.name.trim()) { toast("Name can't be empty.", "warn"); return; }
    }
    setBusy(btn, true);
    try {
      const saved = await api("/users/me/profile", { method: "PUT", body });
      if (subjects.length && !saved.subjects) {
        toast("Your other details were saved. Subject matching is still updating. Please try again shortly.", "warn");
        return;
      }
      uploadedAvatarDataUrl = "";
      removePhoto = false;
      remember(saved);
      if (editing) {
        $("#topbar-avatar").src = saved.avatar || AVATAR_FALLBACK;
        $("#topbar-name").textContent = saved.name.split(" ")[0];
        runSearch();
        toast("Profile updated.", "success");
        showScreen("screen-main");
        return;
      }
      toast("Profile saved. Welcome to StudyBuddy!", "success");
      await logIn();
    } catch (err) {
      toast(err.message, "warn");
    } finally {
      setBusy(btn, false);
    }
  });

  /* =========================================================================
     FORGOT PASSWORD (logged out)
     ========================================================================= */

  let forgot = null; // { id, email, codeCtl, timer }

  function startForgotCode() {
    if (forgot.timer) forgot.timer.cancel();
    forgot.codeCtl = buildCodeInputs($("#forgot-code-inputs"));
    forgot.codeCtl.focusFirst();
    $("#forgot-reset-error").textContent = "";
    enableResendLater($("#forgot-resend-btn"));
    forgot.timer = startCountdown($("#forgot-timer"), CODE_TTL, () => {
      forgot.codeCtl.disable(true);
      $("#forgot-reset-error").textContent = "Code expired. Tap “Resend code”.";
      $("#forgot-resend-btn").disabled = false;
    });
  }

  $("#go-forgot").addEventListener("click", () => {
    $("#forgot-request-form").classList.remove("hidden");
    $("#forgot-reset-form").classList.add("hidden");
    $("#forgot-error").textContent = "";
    $("#forgot-id").value = "";
    $("#forgot-email").value = "";
    showScreen("screen-forgot");
  });

  $("#forgot-request-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = $("#forgot-id").value.trim();
    const email = $("#forgot-email").value.trim();
    const errEl = $("#forgot-error");
    const btn = e.submitter || $("#forgot-request-form button[type=submit]");
    setBusy(btn, true);
    try {
      const sent = await api("/auth/forgot/request", { method: "POST", body: { id, email } });
      errEl.textContent = "";
      forgot = { id, email, codeCtl: null, timer: null };
      notifyCodeSent(email, sent);
      $("#forgot-request-form").classList.add("hidden");
      $("#forgot-reset-form").classList.remove("hidden");
      startForgotCode();
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  $("#forgot-resend-btn").addEventListener("click", async () => {
    if (!forgot) return;
    try {
      const sent = await api("/auth/forgot/request", { method: "POST", body: { id: forgot.id, email: forgot.email } });
      notifyCodeSent(forgot.email, sent);
      startForgotCode();
      toast("A new code has been sent.", "success");
    } catch (err) {
      $("#forgot-reset-error").textContent = err.message;
    }
  });

  $("#forgot-reset-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!forgot) return;
    const errEl = $("#forgot-reset-error");
    const code = forgot.codeCtl.value();
    const newPassword = $("#forgot-new-password").value;
    if (code.length < 6) { errEl.textContent = "Enter all 6 digits."; return; }
    if (newPassword.length < 6) { errEl.textContent = "New password must be at least 6 characters."; return; }

    const btn = e.submitter || $("#forgot-verify-btn");
    setBusy(btn, true);
    try {
      await api("/auth/forgot/reset", { method: "POST", body: { id: forgot.id, code, new_password: newPassword } });
      forgot.timer.cancel();
      forgot = null;
      $("#forgot-new-password").value = "";
      toast("Password updated. Please log in.", "success");
      showScreen("screen-login");
    } catch (err) {
      errEl.textContent = err.message;
      forgot.codeCtl.clear();
    } finally {
      setBusy(btn, false);
    }
  });

  /* =========================================================================
     TOP-LEFT PROFILE STATUS MODAL + CHANGE PASSWORD (logged in)
     ========================================================================= */

  let profileTrigger;
  function showProfile(event) {
    profileTrigger = event.currentTarget;
    device.inspect();
    const user = state.users[state.currentUserId];
    $("#modal-avatar").src = user.avatar || AVATAR_FALLBACK;
    $("#modal-name").textContent = user.name;
    $("#modal-id").textContent = `Student ID: ${user.id}`;
    $("#modal-major").textContent = user.major || "—";
    $("#modal-subjects").textContent = (user.subjects || []).join(", ") || "None listed";
    $("#modal-gender").textContent = user.gender || "—";
    $("#modal-free").textContent = user.freeDays.length ? user.freeDays.join(", ") : "—";
    $("#modal-class").textContent = user.classDays.length ? user.classDays.join(", ") : "—";
    $("#profile-modal").classList.remove("hidden");
    $("#close-profile-modal").focus();
  }
  function closeProfile() {
    $("#profile-modal").classList.add("hidden");
    profileTrigger?.focus();
  }
  $("#profile-icon-btn").addEventListener("click", showProfile);
  $("#nav-profile").addEventListener("click", showProfile);
  $("#close-profile-modal").addEventListener("click", closeProfile);
  $("#profile-modal").addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeProfile();
    if (event.key !== "Tab") return;
    const controls = $$("#profile-modal button:not(:disabled), #profile-modal a[href]");
    const first = controls[0], last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  /* ----------------------------- Delete account ---------------------------- */

  $("#open-delete-account").addEventListener("click", () => {
    $("#profile-modal").classList.add("hidden");
    $("#delete-password").value = "";
    $("#delete-error").textContent = "";
    $("#delete-account-modal").classList.remove("hidden");
    $("#delete-password").focus();
  });
  const closeDeleteModal = () => $("#delete-account-modal").classList.add("hidden");
  $("#close-delete-account").addEventListener("click", closeDeleteModal);
  $("#cancel-delete-btn").addEventListener("click", closeDeleteModal);

  $("#delete-account-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const password = $("#delete-password").value;
    const errEl = $("#delete-error");
    const btn = $("#confirm-delete-btn");
    if (!password) { errEl.textContent = "Enter your password to confirm."; return; }
    errEl.textContent = "";
    setBusy(btn, true);
    try {
      await api("/users/me/delete", { method: "POST", body: { password } });
      closeDeleteModal();
      $("#delete-password").value = "";
      endSession();
      toast("Your account has been deleted.", "success", 7000);
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  let cp = null; // { codeCtl, timer }

  function startChangePwCode() {
    if (cp && cp.timer) cp.timer.cancel();
    const codeCtl = buildCodeInputs($("#cp-code-inputs"));
    codeCtl.focusFirst();
    $("#cp-verify-error").textContent = "";
    $("#cp-new-password").value = "";
    enableResendLater($("#cp-resend-btn"));
    const timer = startCountdown($("#cp-timer"), CODE_TTL, () => {
      codeCtl.disable(true);
      $("#cp-verify-error").textContent = "Code expired. Tap “Resend code”.";
      $("#cp-resend-btn").disabled = false;
    });
    cp = { codeCtl, timer };
  }

  $("#open-change-password").addEventListener("click", () => {
    $("#profile-modal").classList.add("hidden");
    $("#cp-request-form").classList.remove("hidden");
    $("#cp-verify-form").classList.add("hidden");
    $("#cp-request-error").textContent = "";
    $("#change-password-modal").classList.remove("hidden");
  });
  $("#close-change-password").addEventListener("click", () => $("#change-password-modal").classList.add("hidden"));

  $("#cp-request-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.submitter || $("#cp-request-form button[type=submit]");
    setBusy(btn, true);
    try {
      const sent = await api("/auth/change-password/request", { method: "POST" });
      notifyCodeSent(state.users[state.currentUserId].email, sent);
      $("#cp-request-form").classList.add("hidden");
      $("#cp-verify-form").classList.remove("hidden");
      startChangePwCode();
    } catch (err) {
      $("#cp-request-error").textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  $("#cp-resend-btn").addEventListener("click", async () => {
    try {
      const sent = await api("/auth/change-password/request", { method: "POST" });
      notifyCodeSent(state.users[state.currentUserId].email, sent);
      startChangePwCode();
      toast("A new code has been sent.", "success");
    } catch (err) {
      $("#cp-verify-error").textContent = err.message;
    }
  });

  $("#cp-verify-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!cp) return;
    const errEl = $("#cp-verify-error");
    const code = cp.codeCtl.value();
    const newPassword = $("#cp-new-password").value;
    if (code.length < 6) { errEl.textContent = "Enter all 6 digits."; return; }
    if (newPassword.length < 6) { errEl.textContent = "New password must be at least 6 characters."; return; }

    const btn = e.submitter || $("#cp-verify-form button[type=submit]");
    setBusy(btn, true);
    try {
      await api("/auth/change-password/confirm", { method: "POST", body: { code, new_password: newPassword } });
      cp.timer.cancel();
      cp = null;
      $("#change-password-modal").classList.add("hidden");
      toast("Password updated.", "success");
    } catch (err) {
      errEl.textContent = err.message;
      cp.codeCtl.clear();
    } finally {
      setBusy(btn, false);
    }
  });

  /* =========================================================================
     SEARCH / DISCOVER
     ========================================================================= */

  function getAllOtherUsers() {
    return Object.values(state.users).filter((u) => u.id !== state.currentUserId && u.verified && state.directory.has(u.id));
  }

  // Re-read who is visible (after blocking or unblocking, or coming back from chat).
  async function refreshDirectory() {
    const list = await api("/users");
    list.forEach(remember);
    state.directory = new Set(list.map((u) => u.id));
    populateFilterOptions();
  }

  function populateFilterOptions() {
    const subjectSel = $("#filter-subject");
    const selected = subjectSel.value;
    const subjects = new Map();
    for (const user of getAllOtherUsers()) {
      for (const subject of user.subjects || []) subjects.set(normalize(subject), subject);
    }
    subjectSel.replaceChildren(new Option("All subjects", ""));
    for (const [key, name] of [...subjects].sort(([a], [b]) => a.localeCompare(b))) {
      subjectSel.add(new Option(name, key));
    }
    subjectSel.value = subjects.has(selected) ? selected : "";
    const majorSel = $("#filter-major");
    const freeSel = $("#filter-freetime");
    const selectedMajor = majorSel.value;
    const selectedDay = freeSel.value;
    majorSel.innerHTML = '<option value="">All majors</option>';
    const majors = [...new Set(getAllOtherUsers().map((u) => u.major).filter(Boolean))];
    if (selectedMajor && !majors.includes(selectedMajor)) majors.push(selectedMajor);
    majors.sort((a, b) => a.localeCompare(b)).forEach((m) => {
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
    majorSel.value = selectedMajor;
    freeSel.value = selectedDay;
  }

  function runSearch() {
    const q = normalize($("#search-input").value);
    const subject = $("#filter-subject").value;
    const major = $("#filter-major").value;
    const freeDay = $("#filter-freetime").value;

    const results = getAllOtherUsers().filter((u) => {
      const subjects = (u.subjects || []).map(normalize);
      if (subject && !subjects.includes(subject)) return false;
      if (q && ![normalize(u.name), normalize(u.major), ...subjects].some((value) => value.includes(q))) return false;
      if (major && u.major !== major) return false;
      if (freeDay && !u.freeDays.includes(freeDay)) return false;
      return true;
    });
    renderResults(results);
  }

  $("#search-btn").addEventListener("click", runSearch);
  $("#search-input").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
  $("#filter-subject").addEventListener("change", runSearch);
  $("#filter-major").addEventListener("change", runSearch);
  $("#filter-freetime").addEventListener("change", runSearch);
  $("#search-input").addEventListener("input", runSearch);
  $("#reset-filters").addEventListener("click", () => {
    $("#filter-subject").value = "";
    $("#search-input").value = "";
    $("#filter-major").value = "";
    $("#filter-freetime").value = "";
    runSearch();
    $("#search-input").focus();
  });

  function rankStudyMatches(list) {
    const me = state.users[state.currentUserId] || {};
    const mySubjects = new Set((me.subjects || []).map(normalize));
    const myDays = DAYS.filter((day) => (me.freeDays || []).includes(day));
    const major = normalize(me.major);
    const possible = (mySubjects.size ? 45 : 0) + (myDays.length ? 40 : 0) + (major ? 15 : 0);

    return list.map((user) => {
      const sameMajor = !!major && major === normalize(user.major);
      const sharedDays = myDays.filter((day) => (user.freeDays || []).includes(day));
      const sharedSubjects = (user.subjects || []).filter((s) => mySubjects.has(normalize(s)));
      const points = 45 * sharedSubjects.length / (mySubjects.size || 1)
        + 40 * sharedDays.length / (myDays.length || 1) + (sameMajor ? 15 : 0);
      // A major alone is too little information for a meaningful percentage.
      const score = (mySubjects.size || myDays.length) ? Math.round(100 * points / possible) : null;
      return { user, sameMajor, sharedDays, sharedSubjects, score };
    }).sort((a, b) =>
      (b.score ?? 0) - (a.score ?? 0) ||
      b.sharedSubjects.length - a.sharedSubjects.length ||
      b.sharedDays.length - a.sharedDays.length ||
      Number(b.sameMajor) - Number(a.sameMajor) ||
      a.user.name.localeCompare(b.user.name) || String(a.user.id).localeCompare(String(b.user.id))
    );
  }

  function renderResults(list) {
    const grid = $("#results-grid");
    grid.innerHTML = "";
    const total = getAllOtherUsers().length;
    $("#results-count").textContent = `${list.length} of ${total} ${total === 1 ? "classmate" : "classmates"} shown`;
    $("#add-subjects").classList.toggle("hidden", !!state.users[state.currentUserId]?.subjects?.length);
    $("#reset-filters").disabled = !($("#search-input").value || $("#filter-subject").value || $("#filter-major").value || $("#filter-freetime").value);
    if (!list.length) {
      grid.innerHTML = `<div class="empty-state">No classmates found. Try another name, subject, major or day, or reset your filters.</div>`;
      return;
    }
    const myFriends = state.friendIds;
    rankStudyMatches(list).forEach(({ user: u, sameMajor, sharedDays, sharedSubjects, score }) => {
      const card = document.createElement("div");
      card.className = "result-card";
      const isFriend = myFriends.has(u.id);
      const asked = !isFriend && state.requestsOut.has(u.id);
      const askedMe = !isFriend && state.requestsIn.some((r) => r.id === u.id);
      const label = isFriend ? "Message" : askedMe ? "Accept request" : asked ? "Requested · cancel" : "Add friend";
      const cls = isFriend ? "btn-outline added" : asked ? "btn-outline requested" : "btn-primary";
      card.innerHTML = `
        <img src="${escapeHtml(u.avatar || AVATAR_FALLBACK)}" alt="">
        <h4>${escapeHtml(u.name)}</h4>
        <div class="rc-major">${escapeHtml(u.major || "Undeclared")}</div>
        ${score === null ? "" : `<div class="match-score">${score}% match
          <progress max="100" value="${score}" aria-label="Study match"></progress></div>`}
        <div class="match-reasons">
          ${sharedSubjects.length ? `<span class="match-badge">${sharedSubjects.length} shared subject${sharedSubjects.length === 1 ? "" : "s"}</span>` : ""}
          ${sameMajor ? '<span class="match-badge">Same major</span>' : ""}
          ${sharedDays.length ? `<span class="match-badge">${sharedDays.length} free ${sharedDays.length === 1 ? "day" : "days"} in common</span><span class="shared-days">${sharedDays.join(", ")}</span>` : '<span class="shared-days">No shared free days listed</span>'}
        </div>
        <div class="rc-tags">
          ${sharedSubjects.map((s) => `<span class="tag shared">✓ ${escapeHtml(s)}</span>`).join("")}
          ${(u.subjects || []).filter((s) => !sharedSubjects.includes(s)).map((s) => `<span class="tag">${escapeHtml(s)}</span>`).join("")}
          ${!u.subjects?.length ? '<span class="shared-days">No subjects listed</span>' : ""}
          ${u.freeDays.length > sharedDays.length ? `<span class="shared-days">${sharedDays.length ? "Also free" : "Free"} ${escapeHtml(u.freeDays.filter((d) => !sharedDays.includes(d)).join(", "))}</span>` : ""}
        </div>
        <button class="btn ${cls} btn-small add-friend-btn" data-id="${escapeHtml(u.id)}">${label}</button>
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

  // The button on a search card: message a friend, ask someone, accept their request, or cancel mine.
  async function addFriendAndChat(friendId) {
    const id = encodeURIComponent(friendId);
    try {
      if (state.friendIds.has(friendId)) { await openChatScreen(friendId); return; }
      if (state.requestsOut.has(friendId)) {
        await api(`/friends/requests/${id}`, { method: "DELETE" });
        await refreshRequests();
        runSearch();
        toast("Request cancelled.", "info");
        return;
      }
      const res = await api(`/friends/${id}`, { method: "POST" });
      await refreshInbox();
      if (res.status === "friends") { await openChatScreen(friendId); return; }
      runSearch();
      toast(res.message + " You can chat once they accept.", "success", 5000);
    } catch (err) {
      toast(err.message, "warn");
    }
  }

  /* =========================================================================
     FRIEND REQUESTS  (people must say yes before a chat opens)
     ========================================================================= */

  function applyRequests(r) {
    if (r.studyInvites != null) study.badge(r.studyInvites);
    state.requestsIn = (r.incoming || []).map(remember);
    state.requestsOut = new Set(r.outgoing || []);
    updateInboxBadge();
  }

  async function refreshRequests() {
    applyRequests(await api("/friends/requests"));
  }

  function updateInboxBadge() {
    const requests = state.requestsIn.length;
    const unread = state.friends.reduce((sum, f) => sum + (f.unreadCount || 0), 0);
    const n = requests + unread;
    for (const badge of [$("#chat-badge"), $("#nav-badge")]) {
      badge.textContent = n > 9 ? "9+" : String(n);
      badge.classList.toggle("hidden", n === 0);
    }
    const label = `Messages, ${unread} unread, ${requests} friend request${requests === 1 ? "" : "s"}`;
    $("#nav-chats").setAttribute("aria-label", label.replace("Messages", "Chats"));
    $("#open-chat-btn").title = label;
    $("#open-chat-btn").setAttribute("aria-label", label);
  }

  async function answerRequest(senderId, accept) {
    const id = encodeURIComponent(senderId);
    try {
      const res = await api(`/friends/requests/${id}/${accept ? "accept" : "decline"}`, { method: "POST" });
      await refreshInbox();
      renderFriendsList();
      toast(res.message, accept ? "success" : "info");
      if (accept) await selectChatFriend(senderId);
    } catch (err) {
      toast(err.message, "warn");
      try { await refreshRequests(); renderFriendsList(); } catch { /* ignore */ }
    }
  }

  // While on the search screen there is no chat polling, so check for requests now and then.
  let requestsTimer = null;
  function startRequestsWatch() {
    stopRequestsWatch();
    let checking = false;
    requestsTimer = setInterval(async () => {
      if (checking || !token || document.hidden || pollTimer || !$("#screen-main").classList.contains("active")) return;
      const before = JSON.stringify([state.requestsIn.map((r) => r.id), [...state.requestsOut], [...state.friendIds]]);
      checking = true;
      try { await refreshInbox(); } catch { return; } finally { checking = false; }
      const after = JSON.stringify([state.requestsIn.map((r) => r.id), [...state.requestsOut], [...state.friendIds]]);
      if (before !== after && $("#screen-main").classList.contains("active")) runSearch();
    }, 8000);
  }
  function stopRequestsWatch() {
    clearInterval(requestsTimer);
    requestsTimer = null;
  }

  /* =========================================================================
     CHAT  (messages and friends are stored by the backend; the screen
     refreshes by polling every few seconds)
     ========================================================================= */

  const POLL_MS = 3000;
  const MAX_VOICE_SECONDS = 30;
  const MAX_VOICE_CHARS = 450000;

  let pollTimer = null;
  let polling = false;
  let lastMsgId = 0;
  let shownIds = new Set();
  let chatSuspendedUntil = 0;

  $("#open-chat-btn").addEventListener("click", () => openChatScreen(state.activeChatFriendId));
  function returnToSearch() {
    if ($("#screen-main").classList.contains("active")) {
      window.scrollTo(0, 0);
      return;
    }
    showScreen("screen-main");
    Promise.all([refreshInbox(), refreshDirectory()]).then(() => runSearch()).catch(() => {});
  }
  $("#chat-back-btn").addEventListener("click", returnToSearch);
  $("#nav-find").addEventListener("click", returnToSearch);
  $("#nav-chats").addEventListener("click", () => {
    if (!$("#screen-chat").classList.contains("active")) openChatScreen(null);
  });

  // Phones show one pane at a time: this goes back from a conversation to the list.
  $("#chat-list-btn").addEventListener("click", leaveChat);

  function applyFriends(list) {
    state.friends = list.map(remember);
    state.friendIds = new Set(list.map((f) => f.id));
  }

  let inboxVersion = 0;
  async function refreshInbox() {
    const version = ++inboxVersion;
    const data = await api("/chat/poll");
    if (version !== inboxVersion) return;
    applyFriends(data.friends);
    applyRequests(data.requests);
  }

  async function openChatScreen(friendId) {
    try {
      await refreshInbox();
    } catch (err) {
      toast(err.message, "warn");
    }
    if (!token) return;
    if (!friendId || !state.friendIds.has(friendId)) leaveChat();
    else renderFriendsList();
    showScreen("screen-chat");
    if (friendId && state.friendIds.has(friendId)) await selectChatFriend(friendId);
    if (token && $("#screen-chat").classList.contains("active")) startPolling();
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(pollOnce, POLL_MS);
  }

  function stopPolling() {
    clearInterval(pollTimer);
    pollTimer = null;
  }

  async function pollOnce() {
    if (polling || document.hidden || !token) return;
    polling = true;
    const friendId = state.activeChatFriendId;
    try {
      const q = new URLSearchParams({ after: String(lastMsgId) });
      if (friendId) q.set("friend", friendId);
      const data = await api(`/chat/poll?${q}`);
      if (!pollTimer) return;                       // left the chat while waiting
      inboxVersion++;
      applyFriends(data.friends);
      if (data.requests) applyRequests(data.requests);
      if (state.activeChatFriendId && !state.friendIds.has(state.activeChatFriendId)) {
        toast("This chat is no longer available.", "info");   // e.g. the other student blocked you
        leaveChat();
        return;
      }
      renderFriendsList();
      applyChatAvailability();
      if (friendId && friendId === state.activeChatFriendId) displayBatch(friendId, data.messages);
      setChatSuspension(data.suspendedUntil);
    } catch {
      /* transient network error: try again on the next tick */
    } finally {
      polling = false;
    }
  }

  // A chat with a deleted student can be read but not replied to.
  function applyChatAvailability() {
    const friend = state.users[state.activeChatFriendId];
    const gone = !!(friend && friend.deleted);
    $("#chat-menu-wrap").classList.toggle("hidden", !friend || gone);   // Block / Report need a real person
    if (!friend || gone) $("#chat-menu").classList.add("hidden");
    $("#deleted-banner").classList.toggle("hidden", !gone);
    if (gone) {
      [$("#chat-input"), $("#send-btn"), $("#voice-btn"), $("#emoji-btn"), $("#gif-btn")].forEach((c) => (c.disabled = true));
      $("#picker-row").classList.add("hidden");
      $("#chat-input").placeholder = "You can't reply to a deleted student";
    } else {
      [$("#emoji-btn"), $("#gif-btn")].forEach((c) => (c.disabled = false));
      $("#chat-input").placeholder = "Type a message…";
    }
  }

  function summarizeLast(f) {
    const m = f.lastMessage;
    if (!m) return "Say hi 👋";
    const prefix = m.from === state.currentUserId ? "You: " : "";
    if (m.type === "text") return prefix + escapeHtml(m.text);
    return prefix + (m.type === "gif" ? "Sticker" : "Voice message");
  }

  function renderFriendsList() {
    const wrap = $("#friends-list");
    wrap.innerHTML = "";
    if (state.requestsIn.length) {
      const head = document.createElement("div");
      head.className = "requests-head";
      head.textContent = `Friend requests (${state.requestsIn.length})`;
      wrap.appendChild(head);
      state.requestsIn.forEach((r) => {
        const row = document.createElement("div");
        row.className = "request-item";
        row.innerHTML = `
          <img src="${escapeHtml(r.avatar || AVATAR_FALLBACK)}" alt="">
          <div class="ri-info">
            <div class="fi-name">${escapeHtml(r.name)}</div>
            <div class="fi-last">${escapeHtml(r.major || "Wants to connect")}</div>
            <div class="ri-actions">
              <button class="btn btn-primary btn-small" type="button" data-act="accept">Accept</button>
              <button class="btn btn-outline btn-small" type="button" data-act="decline">Decline</button>
            </div>
          </div>`;
        row.querySelector('[data-act="accept"]').addEventListener("click", (e) => { e.currentTarget.disabled = true; answerRequest(r.id, true); });
        row.querySelector('[data-act="decline"]').addEventListener("click", (e) => { e.currentTarget.disabled = true; answerRequest(r.id, false); });
        wrap.appendChild(row);
      });
    }
    if (!state.friends.length) {
      if (!state.requestsIn.length) wrap.innerHTML = `<div class="friends-empty">No chats yet. Send a friend request to a study partner from search; once they accept, you can chat.</div>`;
      return;
    }
    if (state.requestsIn.length) {
      const head = document.createElement("div");
      head.className = "requests-head";
      head.textContent = "Chats";
      wrap.appendChild(head);
    }
    state.friends.forEach((friend) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "friend-item" + (friend.id === state.activeChatFriendId ? " active" : "");
      item.innerHTML = `
        <img src="${escapeHtml(friend.avatar || AVATAR_FALLBACK)}" alt="">
        <div>
          <div class="fi-name">${escapeHtml(friend.name)}</div>
          <div class="fi-last">${summarizeLast(friend)}</div>
        </div>
      `;
      if (friend.unreadCount) {
        const count = document.createElement("span");
        count.className = "badge";
        count.textContent = friend.unreadCount > 99 ? "99+" : String(friend.unreadCount);
        count.setAttribute("aria-label", `${friend.unreadCount} unread messages`);
        item.appendChild(count);
      }
      item.addEventListener("click", () => selectChatFriend(friend.id));
      wrap.appendChild(item);
    });
  }

  // Close the open conversation and go back to "Select a chat".
  function leaveChat() {
    state.activeChatFriendId = null;
    lastMsgId = 0;
    shownIds = new Set();
    $("#chat-layout").classList.remove("chat-open");
    $("#chat-body").classList.add("hidden");
    $("#chat-empty").classList.remove("hidden");
    $("#chat-messages").innerHTML = "";
    $("#chat-partner-name").textContent = "Select a chat";
    $("#chat-partner-status").textContent = "";
    $("#chat-partner-avatar").src = AVATAR_FALLBACK;
    applyChatAvailability();
    renderFriendsList();
  }

  async function selectChatFriend(friendId) {
    const friend = state.users[friendId];
    if (!friend) return;
    state.activeChatFriendId = friendId;
    $("#chat-layout").classList.add("chat-open");
    lastMsgId = 0;
    shownIds = new Set();
    renderFriendsList();
    $("#chat-partner-avatar").src = friend.avatar || AVATAR_FALLBACK;
    $("#chat-partner-name").textContent = friend.name;
    $("#chat-partner-status").textContent = friend.major || "";
    $("#chat-empty").classList.add("hidden");
    $("#chat-body").classList.remove("hidden");
    $("#chat-messages").innerHTML = "";
    updateSuspensionUI();
    applyChatAvailability();

    try {
      const history = await api(`/chat/${encodeURIComponent(friendId)}/messages`);
      if (state.activeChatFriendId !== friendId) return;   // switched chats meanwhile
      displayBatch(friendId, history);
    } catch (err) {
      toast(err.message, "warn");
    }
  }

  // Advance the poll cursor only from ordered server batches. A send response
  // can arrive before an earlier incoming message has been fetched.
  function displayBatch(friendId, messages) {
    for (const m of messages) {
      appendMessage(m);
      lastMsgId = Math.max(lastMsgId, m.id);
    }
    const friend = state.friends.find((f) => f.id === friendId);
    if (!friend?.unreadCount || !lastMsgId || document.hidden ||
        !$("#screen-chat").classList.contains("active")) return;
    api(`/chat/${encodeURIComponent(friendId)}/read?through=${lastMsgId}`, { method: "POST" })
      .then(() => {
        if (!state.friends.includes(friend)) return;
        friend.unreadCount = 0;
        updateInboxBadge();
        renderFriendsList();
      }).catch(() => { /* retry on the next visible poll */ });
  }

  function appendMessage(m) {
    if (shownIds.has(m.id)) return;
    shownIds.add(m.id);

    const div = document.createElement("div");
    div.className = "msg " + (m.from === state.currentUserId ? "me" : "them");
    if (m.type === "text") {
      div.textContent = m.content;
    } else if (m.type === "gif") {
      const img = document.createElement("img");
      img.className = "gif";
      img.src = m.content;
      img.alt = "Sticker";
      div.appendChild(img);
    } else if (m.type === "voice") {
      const audio = document.createElement("audio");
      audio.controls = true;
      audio.src = m.content;
      div.appendChild(audio);
    }
    const box = $("#chat-messages");
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function appendSystemMessage(text) {
    const div = document.createElement("div");
    div.className = "msg system";
    div.textContent = text;
    const box = $("#chat-messages");
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  /* ------------------------ Sending and moderation ----------------------- */

  async function sendMessage(type, content) {
    const friendId = state.activeChatFriendId;
    if (!friendId || isSuspended() || (state.users[friendId] && state.users[friendId].deleted)) return false;
    try {
      const msg = await api(`/chat/${encodeURIComponent(friendId)}/messages`, { method: "POST", body: { type, content } });
      if (state.activeChatFriendId === friendId) appendMessage(msg);
      pollOnce();                                   // refresh the friends list preview
      return true;
    } catch (err) {
      const d = err.data;
      if (d && d.violation) {
        toast("Your message does not meet our system guidelines", "warn");
        appendSystemMessage("⚠️ A message was removed for violating community guidelines.");
        if (d.suspendedUntil) {
          setChatSuspension(d.suspendedUntil);
          toast("You've been temporarily suspended from chat for 30 minutes.", "warn", 6000);
        }
        return true;                                // the message is gone either way
      }
      if (d && d.suspendedUntil) setChatSuspension(d.suspendedUntil);
      else toast(err.message, "warn");
      return false;
    }
  }

  function isSuspended() {
    return chatSuspendedUntil > Date.now();
  }

  function setChatSuspension(iso) {
    const until = iso ? new Date(iso).getTime() : 0;
    if (until === chatSuspendedUntil) return;
    chatSuspendedUntil = until;
    updateSuspensionUI();
  }

  let suspensionTicker = null;
  function updateSuspensionUI() {
    const banner = $("#suspension-banner");
    const controls = [$("#chat-input"), $("#send-btn"), $("#voice-btn")];
    clearInterval(suspensionTicker);

    if (isSuspended()) {
      banner.classList.remove("hidden");
      controls.forEach((c) => (c.disabled = true));
      const tick = () => {
        const left = chatSuspendedUntil - Date.now();
        if (left <= 0) {
          clearInterval(suspensionTicker);
          chatSuspendedUntil = 0;
          banner.classList.add("hidden");
          controls.forEach((c) => (c.disabled = false));
          applyChatAvailability();
          toast("Your suspension has ended. Please follow the community guidelines.", "info");
        } else {
          banner.textContent = `You're temporarily suspended for repeated violations. Try again in ${fmtMMSS(left)}.`;
        }
      };
      tick();
      suspensionTicker = setInterval(tick, 1000);
    } else {
      banner.classList.add("hidden");
      controls.forEach((c) => (c.disabled = false));
      applyChatAvailability();
    }
  }

  async function sendCurrentText() {
    const input = $("#chat-input");
    const text = input.value.trim();
    if (!text || isSuspended()) return;
    input.value = "";
    if (!(await sendMessage("text", text))) input.value = text;   // keep the text if sending failed
  }
  $("#send-btn").addEventListener("click", sendCurrentText);
  $("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter") sendCurrentText(); });

  /* ---------------------------- Block, report, unblock --------------------------- */

  $("#chat-menu-btn").addEventListener("click", (e) => { e.stopPropagation(); $("#chat-menu").classList.toggle("hidden"); });
  document.addEventListener("click", () => $("#chat-menu").classList.add("hidden"));

  // Block
  $("#menu-block").addEventListener("click", () => {
    const f = state.users[state.activeChatFriendId];
    if (!f) return;
    $("#block-title").textContent = `Block ${f.name}?`;
    $("#block-error").textContent = "";
    $("#block-modal").classList.remove("hidden");
  });
  const closeBlock = () => $("#block-modal").classList.add("hidden");
  $("#close-block").addEventListener("click", closeBlock);
  $("#cancel-block-btn").addEventListener("click", closeBlock);
  $("#confirm-block-btn").addEventListener("click", async () => {
    const f = state.users[state.activeChatFriendId];
    if (!f) return;
    const btn = $("#confirm-block-btn");
    setBusy(btn, true);
    try {
      await api(`/blocks/${encodeURIComponent(f.id)}`, { method: "POST" });
      closeBlock();
      leaveChat();
      await Promise.all([refreshInbox(), refreshDirectory()]);
      renderFriendsList();
      toast(`${f.name} is blocked. You can unblock them from your profile.`, "success", 6000);
    } catch (err) {
      $("#block-error").textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  // Report
  $("#menu-report").addEventListener("click", () => {
    const f = state.users[state.activeChatFriendId];
    if (!f) return;
    $("#report-title").textContent = `Report ${f.name}`;
    $("#report-form").reset();
    $("#report-error").textContent = "";
    $("#report-modal").classList.remove("hidden");
  });
  const closeReport = () => $("#report-modal").classList.add("hidden");
  $("#close-report").addEventListener("click", closeReport);
  $("#cancel-report-btn").addEventListener("click", closeReport);
  $("#report-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = state.users[state.activeChatFriendId];
    const reason = (document.querySelector('input[name="report-reason"]:checked') || {}).value;
    if (!f) return;
    if (!reason) { $("#report-error").textContent = "Please choose a reason."; return; }
    const btn = $("#send-report-btn");
    setBusy(btn, true);
    try {
      await api("/reports", { method: "POST", body: { targetId: f.id, reason, note: $("#report-note").value } });
      closeReport();
      toast("Report sent. The administrator will look at it.", "success", 6000);
    } catch (err) {
      $("#report-error").textContent = err.message;
    } finally {
      setBusy(btn, false);
    }
  });

  // Blocked students (unblock)
  async function renderBlockedList() {
    const box = $("#blocked-list");
    let list = [];
    try { list = await api("/blocks"); } catch (err) { box.innerHTML = `<div class="blocked-empty">${escapeHtml(err.message)}</div>`; return; }
    if (!list.length) { box.innerHTML = `<div class="blocked-empty">You haven't blocked anyone.</div>`; return; }
    box.innerHTML = "";
    list.forEach((u) => {
      remember(u);
      const row = document.createElement("div");
      row.className = "blocked-row";
      row.innerHTML = `<img src="${escapeHtml(u.avatar || AVATAR_FALLBACK)}" alt=""><span class="b-name">${escapeHtml(u.name)}</span>
        <button class="btn btn-outline btn-small" type="button">Unblock</button>`;
      row.querySelector("button").addEventListener("click", async (ev) => {
        ev.currentTarget.disabled = true;
        try {
          await api(`/blocks/${encodeURIComponent(u.id)}`, { method: "DELETE" });
          toast(`${u.name} is unblocked.`, "success");
          await Promise.all([refreshInbox(), refreshDirectory()]);
          runSearch();
          renderBlockedList();
        } catch (err) { toast(err.message, "warn"); ev.currentTarget.disabled = false; }
      });
      box.appendChild(row);
    });
  }
  $("#open-blocked").addEventListener("click", () => {
    $("#profile-modal").classList.add("hidden");
    $("#blocked-list").innerHTML = "";
    $("#blocked-modal").classList.remove("hidden");
    renderBlockedList();
  });
  $("#close-blocked").addEventListener("click", () => $("#blocked-modal").classList.add("hidden"));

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

  /* -------------------------------- Stickers ------------------------------- */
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
  STICKER_SET.forEach((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.style.fontSize = "22px";
    b.title = s.label;
    b.textContent = s.emoji;
    b.addEventListener("click", async () => {
      if (isSuspended()) return;
      togglePicker("gif-picker");
      await sendMessage("gif", stickerDataUrl(s));
    });
    gifPicker.appendChild(b);
  });

  /* ----------------------------- Voice messages ---------------------------- */

  let mediaRecorder = null;
  let audioChunks = [];
  let recordTimeout = null;

  $("#voice-btn").addEventListener("click", async () => {
    if (isSuspended() || mediaRecorder) return;
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      toast("Voice recording isn't supported in this browser.", "warn");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunks = [];
      mediaRecorder = new MediaRecorder(stream, { audioBitsPerSecond: 24000 });
      mediaRecorder.ondataavailable = (e) => audioChunks.push(e.data);
      mediaRecorder.start();
      $("#recording-indicator").classList.remove("hidden");
      recordTimeout = setTimeout(() => $("#stop-recording-btn").click(), MAX_VOICE_SECONDS * 1000);
    } catch (err) {
      toast("Microphone permission was denied.", "warn");
    }
  });

  function toDataUrl(blob) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(r.result);
      r.onerror = reject;
      r.readAsDataURL(blob);
    });
  }

  $("#stop-recording-btn").addEventListener("click", () => {
    if (!mediaRecorder) return;
    clearTimeout(recordTimeout);
    const rec = mediaRecorder;
    mediaRecorder = null;
    rec.onstop = async () => {
      rec.stream.getTracks().forEach((t) => t.stop());
      const dataUrl = await toDataUrl(new Blob(audioChunks, { type: rec.mimeType || "audio/webm" }));
      if (dataUrl.length > MAX_VOICE_CHARS) {
        toast(`Voice message is too long (max about ${MAX_VOICE_SECONDS} seconds).`, "warn");
        return;
      }
      await sendMessage("voice", dataUrl);
    };
    rec.stop();
    $("#recording-indicator").classList.add("hidden");
  });

  $("#cancel-recording-btn").addEventListener("click", () => {
    if (!mediaRecorder) return;
    clearTimeout(recordTimeout);
    const rec = mediaRecorder;
    mediaRecorder = null;
    rec.onstop = () => rec.stream.getTracks().forEach((t) => t.stop());
    rec.stop();
    $("#recording-indicator").classList.add("hidden");
  });

  /* =========================================================================
     Init
     ========================================================================= */
  const study = window.setupStudy({ api, state, showScreen, returnToSearch, refreshInbox, toast, escapeHtml });
  const device = window.setupDevice({
    api,
    disconnect: (savedToken, endpoint) => fetch(API_BASE + "/push/subscription", {
      method: "DELETE", keepalive: true,
      headers: { Authorization: `Bearer ${savedToken}`, "Content-Type": "application/json" },
      body: JSON.stringify({ endpoint })
    }),
    navigate(section) {
      if (!state.currentUserId || !document.querySelector("#screen-main.active, #screen-chat.active, #screen-study.active")) return false;
      if (document.querySelector("dialog[open], .modal-overlay:not(.hidden)")) return false;
      if (section === "study") $("#nav-study").click();
      else if ($("#screen-chat").classList.contains("active")) leaveChat();
      else openChatScreen(null);
      return true;
    }
  });
  function showRecovery(message) {
    $("#boot-splash").classList.remove("hidden");
    $("#boot-text").textContent = message;
    $("#boot-actions").classList.remove("hidden");
  }

  async function restoreSession() {
    $("#boot-actions").classList.add("hidden");
    $("#boot-text").textContent = "Loading…";
    const slow = setTimeout(() => {
      $("#boot-text").textContent = "Waking up the server… this can take a minute or two.";
    }, 3500);
    try {
      const me = remember(await api("/users/me"));
      state.currentUserId = me.id;
      await logIn();
    } catch (err) {
      // api() clears invalid sessions on 401. Keep the saved login on network failures.
      if (token) showRecovery("Couldn’t reconnect. Your login is saved. Try again when you’re online.");
      else $("#login-error").textContent = err.message;
    } finally {
      clearTimeout(slow);
    }
  }

  $("#boot-retry").addEventListener("click", restoreSession);
  $("#boot-logout").addEventListener("click", endSession);
  if (token) restoreSession();
  else {
    showScreen("screen-login");
    // Start a sleeping service while the student fills out the form.
    fetch(API_BASE + "/health", { cache: "no-store" }).catch(() => {});
  }
})();