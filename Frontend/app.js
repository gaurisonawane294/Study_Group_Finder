// Study Group Finder frontend logic.
// Strictly uses plain fetch() and safe DOM APIs (createElement / textContent).
// Never uses innerHTML with user text.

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
