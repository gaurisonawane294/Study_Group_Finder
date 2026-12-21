// Study Group Finder frontend logic.
// Strictly uses plain fetch() and safe DOM APIs (createElement / textContent).
// Never uses innerHTML with user text.
//app.js is created
"use strict";

const state = {
  user: null,
  filter: "all",
  subject: "",
  sort: "newest",
  groups: [],
  subjects: [],
  stats: {
    total_groups: 0,
    total_open_seats: 0,
    joined_count: 0,
    leading_count: 0,
    open_groups_count: 0,
  },
  editingGroupId: null,
  pendingConfirmAction: null,
  searchTimer: null,
  refreshTimer: null,
};

// ── Short DOM helpers ───────────────────────────────────────────────────────

const $ = (id) => document.getElementById(id);

function makeEl(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined && text !== null) el.textContent = String(text);
  return el;
}

function showAlert(el, message) {
  if (!message) {
    el.hidden = true;
    el.textContent = "";
    return;
  }
  el.textContent = message;
  el.hidden = false;
}

function showToast(message, type = "info") {
  const container = $("toast-container");
  const toast = makeEl("div", `toast is-${type}`, message);
  container.appendChild(toast);
  window.setTimeout(() => toast.remove(), 3200);
}

function setSyncStatus(connected, label) {
  const pill = $("sync-status");
  const text = $("sync-label");
  pill.classList.toggle("is-error", !connected);
  text.textContent = label;
}

function formatTimeNow() {
  return new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}



// ── API helper (fetch wrapper) ──────────────────────────────────────────────

async function api(path, options = {}) {
  const fetchOptions = {
    method: options.method || "GET",
    credentials: "same-origin",
    headers: {},
  };
  if (options.body !== undefined) {
    fetchOptions.headers["Content-Type"] = "application/json";
    fetchOptions.body = JSON.stringify(options.body);
  }

  let response;
  try {
    response = await fetch(path, fetchOptions);
  } catch {
    setSyncStatus(false, "Offline");
    throw new Error("Cannot reach the server. Check that backend/server.py is running.");
  }

  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }

  if (response.status === 401 && !options.allowUnauthorized) {
    handleSignedOut();
    throw new Error(data.error || "Please log in again.");
  }

  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }

  return data;
}

// ── View switching ──────────────────────────────────────────────────────────

function handleSignedIn(user) {
  state.user = user;
  $("auth-view").hidden = true;
  $("app-view").hidden = false;
  $("user-name").textContent = user.name;
  $("user-email").textContent = user.email;
  showAlert($("auth-error"), "");

  startAutoRefresh();
  loadGroups();
}

function handleSignedOut() {
  state.user = null;
  stopAutoRefresh();
  $("app-view").hidden = true;
  $("auth-view").hidden = false;
  $("groups-grid").replaceChildren();
  closeAllDialogs();
}

function startAutoRefresh() {
  stopAutoRefresh();
  state.refreshTimer = window.setInterval(() => {
    if (state.user && !document.hidden) {
      loadGroups({ silent: true });
    }
  }, 15000);
}

function stopAutoRefresh() {
  if (state.refreshTimer !== null) {
    window.clearInterval(state.refreshTimer);
    state.refreshTimer = null;
  }
}

function closeAllDialogs() {
  for (const id of ["edit-dialog", "members-dialog", "confirm-dialog"]) {
    const dialog = $(id);
    if (dialog && dialog.open) dialog.close();
  }
}

function setAuthTab(mode) {
  const isLogin = mode === "login";
  $("tab-login").classList.toggle("is-active", isLogin);
  $("tab-login").setAttribute("aria-selected", String(isLogin));
  $("tab-register").classList.toggle("is-active", !isLogin);
  $("tab-register").setAttribute("aria-selected", String(!isLogin));
  $("login-form").hidden = !isLogin;
  $("register-form").hidden = isLogin;
  showAlert($("auth-error"), "");
}

function setCreateOpen(open) {
  const wrap = $("create-form-wrap");
  const toggle = $("toggle-create-btn");
  wrap.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
  toggle.textContent = open ? "Hide Form" : "+ New Group";
  if (open) {
    $("create-name").focus();
  } else {
    showAlert($("create-error"), "");
  }
}


function renderStats() {
  const s = state.stats;
  $("stat-total").textContent = String(s.total_groups);
  $("stat-seats").textContent = String(s.total_open_seats);
  $("stat-joined").textContent = String(s.joined_count);
  $("stat-leading").textContent = String(s.leading_count);

  $("count-all").textContent = String(s.total_groups);
  $("count-open").textContent = String(s.open_groups_count);
  $("count-joined").textContent = String(s.joined_count);
  $("count-leading").textContent = String(s.leading_count);
}

function renderSubjectChips() {
  const row = $("subject-chips");
  row.replaceChildren();
  if (state.subjects.length === 0) return;

  const activeLower = state.subject.trim().toLowerCase();
  for (const subject of state.subjects) {
    const isActive = activeLower !== "" && activeLower === subject.toLowerCase();
    const chip = makeEl("button", isActive ? "subject-chip is-active" : "subject-chip", subject);
    chip.type = "button";
    chip.addEventListener("click", () => {
      const next = isActive ? "" : subject;
      state.subject = next;
      $("search-input").value = next;
      $("search-clear").hidden = !next;
      loadGroups();
    });
    row.appendChild(chip);
  }
}

function buildGroupCard(group) {
  const card = makeEl("article", "group-card");

  // Top badges row
  const top = makeEl("div", "card-top");
  top.appendChild(makeEl("span", "subject-badge", group.subject));
  if (group.is_leader) {
    top.appendChild(makeEl("span", "role-badge is-leader", "You lead"));
  } else if (group.is_member) {
    top.appendChild(makeEl("span", "role-badge is-joined", "Joined"));
  }
  card.appendChild(top);

  // Title & metadata
  card.appendChild(makeEl("h3", "group-title", group.name));
  const meta = makeEl("div", "group-meta");
  meta.appendChild(makeEl("span", "", `Schedule: ${group.meeting_time}`));
  meta.appendChild(makeEl("span", "", `Leader: ${group.leader_name}`));
  card.appendChild(meta);

  // Seat capacity bar
  const capacity = makeEl("div", "capacity-wrap");
  const labelRow = makeEl("div", "capacity-label");
  labelRow.appendChild(
    makeEl("span", "", `${group.member_count} / ${group.seats} seats filled`)
  );
  const isFull = group.seats_left === 0;
  labelRow.appendChild(
    makeEl(
      "span",
      isFull ? "is-full" : "",
      isFull ? "Full" : `${group.seats_left} left`
    )
  );
  const track = makeEl("div", "capacity-track");
  const fillPercent = Math.min(100, Math.round((group.member_count / group.seats) * 100));
  const fillClass = isFull
    ? "capacity-fill is-full"
    : fillPercent >= 75
    ? "capacity-fill is-almost"
    : "capacity-fill";
  const fill = makeEl("div", fillClass);
  fill.style.width = `${fillPercent}%`;
  track.appendChild(fill);
  capacity.append(labelRow, track);
  card.appendChild(capacity);

  // Card action buttons
  const actions = makeEl("div", "card-actions");

  const membersBtn = makeEl("button", "btn btn-ghost btn-sm", "Members");
  membersBtn.type = "button";
  membersBtn.addEventListener("click", () => openMembersDialog(group));
  actions.appendChild(membersBtn);

  if (group.is_leader) {
    const editBtn = makeEl("button", "btn btn-outline btn-sm", "Edit");
    editBtn.type = "button";
    editBtn.addEventListener("click", () => openEditDialog(group));
    actions.appendChild(editBtn);

    const deleteBtn = makeEl("button", "btn btn-danger-outline btn-sm btn-main", "Delete");
    deleteBtn.type = "button";
    deleteBtn.addEventListener("click", () => confirmDeleteGroup(group));
    actions.appendChild(deleteBtn);
  } else if (group.is_member) {
    const leaveBtn = makeEl("button", "btn btn-outline btn-sm btn-main", "Leave");
    leaveBtn.type = "button";
    leaveBtn.addEventListener("click", () => confirmLeaveGroup(group));
    actions.appendChild(leaveBtn);
  } else if (isFull) {
    const fullBtn = makeEl("button", "btn btn-outline btn-sm btn-main", "Full");
    fullBtn.type = "button";
    fullBtn.disabled = true;
    actions.appendChild(fullBtn);
  } else {
    const joinBtn = makeEl("button", "btn btn-primary btn-sm btn-main", "Join");
    joinBtn.type = "button";
    joinBtn.addEventListener("click", () => joinGroup(group, joinBtn));
    actions.appendChild(joinBtn);
  }

  card.appendChild(actions);
  return card;
}

function renderGroups() {
  const grid = $("groups-grid");
  const empty = $("empty-state");
  grid.replaceChildren();

  if (state.groups.length === 0) {
    const hasFilters = state.subject.trim() !== "" || state.filter !== "all";
    $("empty-title").textContent = hasFilters
      ? "No matching study groups"
      : "No study groups yet";
    $("empty-text").textContent = hasFilters
      ? "Try clearing your subject search or switching to the All tab."
      : "Create the first study group so your classmates can join.";
    const actionBtn = $("empty-action-btn");
    actionBtn.textContent = hasFilters ? "Reset Filters" : "Create a Group";
    actionBtn.dataset.mode = hasFilters ? "reset" : "create";
    empty.hidden = false;
    return;
  }

  empty.hidden = true;
  for (const group of state.groups) {
    grid.appendChild(buildGroupCard(group));
  }
}

async function loadGroups({ silent = false } = {}) {
  if (!state.user) return;
  const params = new URLSearchParams();
  if (state.subject.trim()) params.set("subject", state.subject.trim());
  params.set("filter", state.filter);
  params.set("sort", state.sort);

  try {
    const data = await api(`/api/groups?${params.toString()}`);
    state.groups = data.groups || [];
    state.subjects = data.subjects || [];
    state.stats = data.stats || state.stats;

    showAlert($("list-error"), "");
    setSyncStatus(true, `Synced ${formatTimeNow()}`);
    renderStats();
    renderSubjectChips();
    renderGroups();
  } catch (err) {
    if (!silent) showAlert($("list-error"), err.message);
  }
}

async function joinGroup(group, button) {
  button.disabled = true;
  try {
    await api(`/api/groups/${group.id}/join`, { method: "POST" });
    showToast(`Joined "${group.name}".`, "success");
    await loadGroups();
  } catch (err) {
    showToast(err.message, "error");
    await loadGroups({ silent: true });
  }
}

function openConfirmDialog({ title, message, confirmLabel, onConfirm }) {
  $("confirm-title").textContent = title;
  $("confirm-message").textContent = message;
  $("confirm-ok").textContent = confirmLabel;
  state.pendingConfirmAction = onConfirm;
  $("confirm-dialog").showModal();
}

function confirmLeaveGroup(group) {
  openConfirmDialog({
    title: "Leave study group?",
    message: `Your seat in "${group.name}" will open up for another classmate.`,
    confirmLabel: "Leave Group",
    onConfirm: async () => {
      await api(`/api/groups/${group.id}/leave`, { method: "POST" });
      showToast(`Left "${group.name}".`, "success");
      await loadGroups();
    },
  });
}

function confirmDeleteGroup(group) {
  openConfirmDialog({
    title: "Delete study group?",
    message: `This permanently deletes "${group.name}" and removes all members from it.`,
    confirmLabel: "Delete Group",
    onConfirm: async () => {
      await api(`/api/groups/${group.id}`, { method: "DELETE" });
      showToast(`Deleted "${group.name}".`, "success");
      await loadGroups();
    },
  });
}

function openEditDialog(group) {
  state.editingGroupId = group.id;
  $("edit-name").value = group.name;
  $("edit-subject").value = group.subject;
  $("edit-time").value = group.meeting_time;
  $("edit-seats").value = String(group.seats);
  $("edit-seats").min = String(Math.max(1, group.member_count));
  showAlert($("edit-error"), "");
  $("edit-dialog").showModal();
}

async function openMembersDialog(group) {
  $("members-title").textContent = group.name;
  $("members-subtitle").textContent = `${group.subject} · ${group.member_count} / ${group.seats} seats filled`;
  $("members-list").replaceChildren(makeEl("li", "member-item", "Loading members..."));
  showAlert($("members-error"), "");
  $("members-dialog").showModal();

  try {
    const data = await api(`/api/groups/${group.id}/members`);
    const list = $("members-list");
    list.replaceChildren();
    for (const member of data.members || []) {
      const item = makeEl("li", "member-item");
      item.appendChild(makeEl("span", "", member.name));
      const tags = makeEl("div", "member-tags");
      if (member.is_leader) {
        tags.appendChild(makeEl("span", "role-badge is-leader", "Leader"));
      }
      if (member.is_you) {
        tags.appendChild(makeEl("span", "role-badge is-joined", "You"));
      }
      item.appendChild(tags);
      list.appendChild(item);
    }
  } catch (err) {
    $("members-list").replaceChildren();
    showAlert($("members-error"), err.message);
  }
}

// ── Event listeners ─────────────────────────────────────────────────────────

function bindEvents() {
  // Auth tabs
  $("tab-login").addEventListener("click", () => setAuthTab("login"));
  $("tab-register").addEventListener("click", () => setAuthTab("register"));

  // Login submit
  $("login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const btn = $("login-submit");
    btn.disabled = true;
    showAlert($("auth-error"), "");
    try {
      const data = await api("/api/login", {
        method: "POST",
        allowUnauthorized: true,
        body: {
          email: $("login-email").value.trim(),
          password: $("login-password").value,
        },
      });
      $("login-form").reset();
      handleSignedIn(data.user);
      showToast(`Welcome back, ${data.user.name}!`, "success");
    } catch (err) {
      showAlert($("auth-error"), err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // Register submit
  $("register-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const btn = $("register-submit");
    btn.disabled = true;
    showAlert($("auth-error"), "");
    try {
      const data = await api("/api/register", {
        method: "POST",
        allowUnauthorized: true,
        body: {
          name: $("reg-name").value.trim(),
          email: $("reg-email").value.trim(),
          password: $("reg-password").value,
        },
      });
      $("register-form").reset();
      handleSignedIn(data.user);
      showToast(`Account created! Hi, ${data.user.name}.`, "success");
    } catch (err) {
      showAlert($("auth-error"), err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // Logout & manual refresh
  $("logout-btn").addEventListener("click", async () => {
    try {
      await api("/api/logout", { method: "POST", allowUnauthorized: true });
    } catch {
      // Clear client view even if server already dropped the session.
    }
    handleSignedOut();
    showToast("You have logged out.");
  });

  $("refresh-btn").addEventListener("click", () => loadGroups());

  // Create group panel toggle & form
  $("toggle-create-btn").addEventListener("click", () => {
    setCreateOpen($("create-form-wrap").hidden);
  });
  $("create-cancel").addEventListener("click", () => setCreateOpen(false));

  $("create-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const btn = $("create-submit");
    btn.disabled = true;
    showAlert($("create-error"), "");
    try {
      const data = await api("/api/groups", {
        method: "POST",
        body: {
          name: $("create-name").value.trim(),
          subject: $("create-subject").value.trim(),
          meeting_time: $("create-time").value.trim(),
          seats: Number($("create-seats").value),
        },
      });
      $("create-form").reset();
      $("create-seats").value = "5";
      setCreateOpen(false);
      showToast(`Created "${data.group.name}".`, "success");
      await loadGroups();
    } catch (err) {
      showAlert($("create-error"), err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // Filter tabs
  for (const tab of document.querySelectorAll(".filter-tab")) {
    tab.addEventListener("click", () => {
      state.filter = tab.dataset.filter;
      for (const other of document.querySelectorAll(".filter-tab")) {
        const active = other === tab;
        other.classList.toggle("is-active", active);
        other.setAttribute("aria-selected", String(active));
      }
      loadGroups();
    });
  }

  // Debounced subject search + clear button
  $("search-input").addEventListener("input", (event) => {
    const value = event.target.value;
    $("search-clear").hidden = !value;
    window.clearTimeout(state.searchTimer);
    state.searchTimer = window.setTimeout(() => {
      state.subject = value;
      loadGroups();
    }, 220);
  });

  $("search-clear").addEventListener("click", () => {
    state.subject = "";
    $("search-input").value = "";
    $("search-clear").hidden = true;
    loadGroups();
  });

  // Sort selector
  $("sort-select").addEventListener("change", (event) => {
    state.sort = event.target.value;
    loadGroups();
  });

  // Empty state CTA
  $("empty-action-btn").addEventListener("click", (event) => {
    if (event.currentTarget.dataset.mode === "reset") {
      state.filter = "all";
      state.subject = "";
      $("search-input").value = "";
      $("search-clear").hidden = true;
      for (const tab of document.querySelectorAll(".filter-tab")) {
        const active = tab.dataset.filter === "all";
        tab.classList.toggle("is-active", active);
        tab.setAttribute("aria-selected", String(active));
      }
      loadGroups();
    } else {
      setCreateOpen(true);
    }
  });

  // Edit dialog
  $("edit-close").addEventListener("click", () => $("edit-dialog").close());
  $("edit-cancel").addEventListener("click", () => $("edit-dialog").close());
  $("edit-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const btn = $("edit-submit");
    btn.disabled = true;
    showAlert($("edit-error"), "");
    try {
      await api(`/api/groups/${state.editingGroupId}`, {
        method: "PUT",
        body: {
          name: $("edit-name").value.trim(),
          subject: $("edit-subject").value.trim(),
          meeting_time: $("edit-time").value.trim(),
          seats: Number($("edit-seats").value),
        },
      });
      $("edit-dialog").close();
      showToast("Study group updated.", "success");
      await loadGroups();
    } catch (err) {
      showAlert($("edit-error"), err.message);
    } finally {
      btn.disabled = false;
    }
  });

  // Members dialog
  $("members-close").addEventListener("click", () => $("members-dialog").close());

  // Confirm dialog
  $("confirm-cancel").addEventListener("click", () => {
    state.pendingConfirmAction = null;
    $("confirm-dialog").close();
  });
  $("confirm-ok").addEventListener("click", async () => {
    const action = state.pendingConfirmAction;
    state.pendingConfirmAction = null;
    const btn = $("confirm-ok");
    btn.disabled = true;
    try {
      $("confirm-dialog").close();
      if (action) await action();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });
}
// ── Boot ────────────────────────────────────────────────────────────────────

async function init() {
  bindEvents();
  try {
    const data = await api("/api/me", { allowUnauthorized: true });
    handleSignedIn(data.user);
  } catch {
    handleSignedOut();
  }
}

init();
