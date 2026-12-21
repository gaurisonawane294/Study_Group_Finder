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