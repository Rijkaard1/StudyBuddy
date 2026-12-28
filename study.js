// Private sessions and ongoing rooms share invitation and conversation controls.
window.setupStudy = function ({ api, state, showScreen, returnToSearch, refreshInbox, toast, escapeHtml }) {
  const $ = (id) => document.getElementById(id);
  const create = $("study-create"), chat = $("study-chat");
  const date = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
  const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let rooms = [], timer, selected, generation = 0, listVersion = 0, postVersion = 0;
  let previousList = "", previousPosts = "";

  function badge(count) {
    for (const el of document.querySelectorAll(".study-badge")) {
      el.textContent = count > 9 ? "9+" : count;
      el.classList.toggle("hidden", !count);
      el.parentElement.setAttribute("aria-label", count ? `Study, ${count} invitations` : "Study");
    }
  }

  const end = (r) => Date.parse(r.starts) + r.minutes * 60000;
  const expired = (r) => r.starts && end(r) <= Date.now();
  function schedule(r) {
    if (!r.starts) return "Ongoing room";
    const start = new Date(r.starts);
    return `${date.format(start)} · ${time.format(start)} – ${time.format(end(r))} (${r.minutes} min)`;
  }

  function conflicts(r) {
    return r.starts && rooms.some((other) => other.joined && other.id !== r.id && other.starts &&
      Date.parse(other.starts) < end(r) && Date.parse(r.starts) < end(other));
  }

  function card(r) {
    const past = expired(r);
    const label = r.hosting ? (r.starts && !past ? "Cancel session" : "Close room") : r.joined ? "Leave" : "Decline";
    const action = r.joined ? "Open room" : "Accept";
    return `<article class="study-card" data-room="${r.id}">
      <p class="study-date">${escapeHtml(schedule(r))}</p>
      <h3>${escapeHtml(r.title)}</h3>
      <p>${r.hosting ? "Hosted by you" : "Hosted by " + escapeHtml(r.host)}</p>
      ${r.place ? `<p>${escapeHtml(r.place)}</p>` : ""}
      ${!past && conflicts(r) ? '<p class="study-conflict">Overlaps another session on your schedule</p>' : ""}
      <div class="study-actions">
        ${!r.joined && past ? "" : `<button class="btn btn-primary btn-small" data-action="${r.joined ? "open" : "join"}">${action}</button>`}
        <button class="link-btn" data-action="leave">${label}</button>
      </div></article>`;
  }

  function render() {
    const invites = rooms.filter(r => !r.joined && !expired(r));
    badge(invites.length);
    const groups = [
      ["Invitations", invites],
      ["Your schedule", rooms.filter(r => r.joined && r.starts && !expired(r))],
      ["Ongoing rooms", rooms.filter(r => r.joined && !r.starts)],
      ["Past sessions", rooms.filter(expired)]
    ];
    const html = groups.filter(([, rows]) => rows.length).map(([heading, rows]) => {
      rows.sort((a, b) => (Date.parse(a.starts) || Infinity) - (Date.parse(b.starts) || Infinity));
      return `<h2>${heading} <span>${rows.length}</span></h2><div class="study-grid">${rows.map(card).join("")}</div>`;
    }).join("") || '<div class="study-empty"><h2>No sessions or rooms yet</h2><p>Choose Create to invite friends. You can also accept invitations here.</p></div>';
    if (html !== previousList) $("study-list").innerHTML = html;
    previousList = html;
  }

  async function refresh() {
    const request = ++listVersion;
    try {
      const result = await api("/rooms");
      if (request !== listVersion) return;
      rooms = result;
      $("study-status").textContent = "Times shown in " + zone;
      render();
    } catch (e) {
      if (request === listVersion) $("study-status").textContent = e.message + " Retrying…";
    }
  }

  function stop() {
    clearInterval(timer);
    generation++;
    listVersion++;
    postVersion++;
    selected = null;
    rooms = [];
    previousList = previousPosts = "";
    if (create.open) create.close();
    if (chat.open) chat.close();
    $("study-form").reset();
    $("room-form").reset();
    $("room-error").textContent = "";
    $("study-error").textContent = "";
    for (const id of ["study-list", "study-friends", "study-topics", "room-posts", "room-members", "room-title", "room-info"]) {
      $(id).replaceChildren();
    }
  }

  function openStudy() {
    if ($("screen-study").classList.contains("active")) return;
    showScreen("screen-study");
    $("study-status").textContent = "Loading your study plans…";
    refresh();
    refreshInbox().catch(() => {});
    let checking = false;
    timer = setInterval(async () => {
      if (document.hidden || checking || create.open) return;
      checking = true;
      try { await (chat.open ? readPosts() : refresh()); }
      finally { checking = false; }
    }, 4000);
  }
  $("nav-study").onclick = $("open-study").onclick = openStudy;
  $("study-back").onclick = returnToSearch;
  for (const dialog of [create, chat]) {
    dialog.querySelector(".modal-close").onclick = () => dialog.close();
  }

  function setMode(scheduled) {
    $("study-when").disabled = !scheduled;
    $("study-when").classList.toggle("hidden", !scheduled);
    for (const id of ["mode-session", "mode-room"]) {
      const active = (id === "mode-session") === scheduled;
      $(id).classList.toggle("active", active);
      $(id).setAttribute("aria-pressed", String(active));
    }
  }
  $("mode-session").onclick = () => setMode(true);
  $("mode-room").onclick = () => setMode(false);
  $("study-new").onclick = () => {
    $("study-form").reset();
    setMode(true);
    $("study-error").textContent = "";
    $("study-zone").textContent = "Your local time · " + zone;
    const topics = state.users[state.currentUserId]?.subjects || [];
    $("study-topics").replaceChildren(...topics.map(s => new Option(s, s)));
    const friends = state.friends.filter(f => !f.deleted);
    $("study-friends").innerHTML = friends.map(f => `<label class="check">
      <input type="checkbox" value="${escapeHtml(f.id)}">${escapeHtml(f.name)}</label>`).join("") ||
      "<p>Add a friend from Find first. Once they accept, you can invite them here.</p>";
    $("study-send").disabled = !friends.length;
    create.showModal();
  };

  $("study-form").onsubmit = async (event) => {
    event.preventDefault();
    const run = generation;
    const friends = Array.from(create.querySelectorAll("input:checked"), el => el.value);
    const data = { title: $("study-title").value.trim(), friends };
    const error = $("study-error");
    if (!friends.length || friends.length > 11) {
      error.textContent = "Select 1 to 11 friends.";
      return;
    }
    if (!$("study-when").disabled) {
      const start = new Date($("study-start").value);
      if (!(start > new Date())) {
        error.textContent = "Choose a future start time.";
        return;
      }
      data.starts = start.toISOString();
      data.minutes = Number($("study-duration").value);
      data.place = $("study-place").value.trim();
      if (conflicts(data) && !confirm("This overlaps another session. Schedule it anyway?")) return;
    }
    $("study-send").disabled = true;
    error.textContent = "";
    try {
      await api("/rooms", { method: "POST", body: data });
      if (run !== generation) return;
      create.close();
      toast("Invitations sent.", "success");
      await refresh();
    } catch (e) {
      if (run === generation) error.textContent = e.message;
    } finally {
      $("study-send").disabled = false;
    }
  };

  $("study-list").onclick = async (event) => {
    const button = event.target.closest("[data-action]");
    if (!button || button.disabled) return;
    const room = rooms.find(r => r.id === Number(button.closest("article").dataset.room));
    if (!room) return;
    const action = button.dataset.action;
    if (action === "open") return openRoom(room);
    if (action === "leave" && !confirm(room.hosting
      ? "Close this room for everyone? The plan, invitations and all group messages will be deleted."
      : "You will lose access to this room. Continue?")) return;
    if (action === "join" && conflicts(room) && !confirm("This overlaps another session. Join anyway?")) return;
    const run = generation;
    button.disabled = true;
    try {
      const join = action === "join";
      await api(`/rooms/${room.id}${join ? "/join" : ""}`, { method: join ? "POST" : "DELETE" });
      if (run === generation) toast(join ? "You joined the room." : "Study plans updated.", "success");
    } catch (e) {
      if (run === generation) toast(e.message, "warn");
    } finally {
      button.disabled = false;
      if (run === generation) await refresh();
    }
  };

  function openRoom(room) {
    selected = room;
    previousPosts = "";
    $("room-title").textContent = room.title;
    $("room-info").textContent = [schedule(room), room.place].filter(Boolean).join(" · ");
    $("room-input").value = "";
    $("room-error").textContent = "";
    $("room-count").textContent = "Members";
    $("room-members").textContent = "";
    chat.querySelector("details").open = false;
    $("room-posts").textContent = "Loading messages…";
    chat.showModal();
    readPosts();
  }
  chat.onclose = () => {
    if (chat.open) return;
    selected = null;
    postVersion++;
    if ($("screen-study").classList.contains("active")) refresh();
  };

  async function readPosts() {
    const version = ++postVersion;
    try {
      const data = await api(`/rooms/${selected.id}`);
      if (!chat.open || postVersion !== version) return;
      if ($("room-error").dataset.retry) {
        $("room-error").textContent = "";
        delete $("room-error").dataset.retry;
      }
      $("room-count").textContent = `${data.members.filter(m => m.joined).length} joined · View members`;
      $("room-members").textContent = data.members.map(m => m.name + (m.host ? " (host)" : !m.joined ? " (invited)" : "")).join(", ");
      const box = $("room-posts");
      const html = data.posts.map(p => `<div class="room-post${p.mine ? " mine" : ""}">
        <small>${escapeHtml(p.name)} · ${escapeHtml(new Date(p.ts).toLocaleString())}</small>
        <p>${escapeHtml(p.text)}</p></div>`).join("") || "<p>Start the conversation with a study question.</p>";
      if (html !== previousPosts) {
        const nearEnd = !previousPosts || box.scrollHeight - box.scrollTop - box.clientHeight < 60;
        box.innerHTML = html;
        if (nearEnd) box.scrollTop = box.scrollHeight;
        previousPosts = html;
      }
    } catch (e) {
      if (postVersion !== version) return;
      if (e.status === 404 || e.status === 403) {
        chat.close();
        toast(e.message, "warn");
      } else {
        $("room-error").dataset.retry = "true";
        $("room-error").textContent = e.message;
      }
    }
  }

  $("room-form").onsubmit = async (event) => {
    event.preventDefault();
    delete $("room-error").dataset.retry;
    const input = $("room-input"), button = event.target.querySelector("button");
    const room = selected, content = input.value.trim();
    if (!room || !content || button.disabled) return;
    button.disabled = true;
    $("room-error").textContent = "";
    try {
      await api(`/rooms/${room.id}/messages`, { method: "POST", body: { content } });
      if (selected !== room) return;
      if (input.value.trim() === content) input.value = "";
      await readPosts();
      if (selected === room) $("room-posts").scrollTop = $("room-posts").scrollHeight;
    } catch (e) {
      if (selected === room) $("room-error").textContent = e.message;
    } finally {
      button.disabled = false;
    }
  };
  return { stop, badge };
};
