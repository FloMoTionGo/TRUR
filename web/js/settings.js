// The settings: light or dark, and the player's recovery code. The dialog opens from the welcome screen; the
// header's sun/moon button flips the same light/dark choice from anywhere.

import { forgetCode } from "./recovery.js";

const THEME_KEY = "trur-theme";
const root = document.documentElement;
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const dialog = document.getElementById("settings");
const options = [...dialog.querySelectorAll('input[name="theme"]')];

// --- light/dark: follows the system until the player picks one; the pick is a per-browser convenience ---

function storedTheme() {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

let pageTheme = null; // the pick for this page view, used when storage is blocked

function applyTheme() {
  const chosen = storedTheme() || pageTheme;
  if (chosen) root.dataset.theme = chosen;
  else delete root.dataset.theme;
  const dark = chosen ? chosen === "dark" : darkQuery.matches;
  root.classList.toggle("is-dark", dark);
  byTestId("theme-toggle").setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
  // the browser bar on phones follows the in-app pick, not just the system setting
  document.querySelector('meta[name="theme-color"]')
    .setAttribute("content", getComputedStyle(root).getPropertyValue("--ground").trim());
}

// "light", "dark", or null to follow the system again
function pickTheme(theme) {
  pageTheme = theme;
  try {
    if (theme) localStorage.setItem(THEME_KEY, theme);
    else localStorage.removeItem(THEME_KEY);
  } catch {
    // storage blocked (private window, previews): the pick still holds for this page view
  }
  applyTheme();
}

export function setupTheme() {
  applyTheme();
  darkQuery.addEventListener("change", applyTheme);
  byTestId("theme-toggle").addEventListener("click", () => pickTheme(root.classList.contains("is-dark") ? "light" : "dark"));
}

// --- the dialog ---

// "Save my player" lives on the leaderboards' "You" tab. It is on loan here while the dialog is open, so there
// is one of it and test ids stay unique (as js/sheet.js does with the found list).
const save = byTestId("save");
const saveHome = save.parentElement;
let opener = null;

export function openSettings(from, nickname) {
  if (dialog.open) return;
  opener = from;
  byTestId("settings-nick").textContent = nickname;
  const theme = storedTheme() || pageTheme || "system";
  for (const option of options) option.checked = option.value === theme;
  document.getElementById("settings-player").append(save);
  dialog.showModal();
}

for (const option of options) {
  option.addEventListener("change", () => pickTheme(option.value === "system" ? null : option.value));
}
dialog.addEventListener("close", () => {
  forgetCode(); // a recovery code is shown once
  saveHome.append(save);
  if (opener) opener.focus(); // iOS doesn't focus a tapped button, so the native return would go to <body>
  opener = null;
});
dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); }); // the backdrop
byTestId("settings-close").addEventListener("click", () => dialog.close());
