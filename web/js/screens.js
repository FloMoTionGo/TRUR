// Which screen is showing, and which header parts go with it.

import { closeSheet } from "./sheet.js";

const SCREENS = ["loading", "nickname", "welcome", "guide", "game", "over", "answers", "boards", "lobby", "match", "vote", "results"];
// The Free | Daily | Multi switch: not during a match or its vote, so a stray tap can't leave it.
const MODE_SCREENS = new Set(["game", "over", "lobby", "results"]);
// The logo leads to the welcome screen from these; for the same reason not from a match or its vote.
const HOME_SCREENS = new Set([...MODE_SCREENS, "answers", "boards", "guide"]);
const PLAY_SCREENS = new Set(["welcome", "game", "over"]); // the leaderboards button

export function showScreen(name) {
  closeSheet(); // a screen change never leaves the found sheet open over it
  const help = document.getElementById("help");
  if (help.open) help.close(); // nor the rules
  for (const screen of SCREENS) {
    document.getElementById(`screen-${screen}`).hidden = screen !== name;
  }
  for (const el of document.querySelectorAll("[data-game-only]")) el.hidden = name !== "game";
  for (const el of document.querySelectorAll("[data-match-only]")) el.hidden = name !== "match" && name !== "vote";
  for (const el of document.querySelectorAll("[data-modes-only]")) el.hidden = !MODE_SCREENS.has(name);
  for (const el of document.querySelectorAll("[data-play-only]")) el.hidden = !PLAY_SCREENS.has(name);
  for (const el of document.querySelectorAll("[data-welcome-only]")) el.hidden = name !== "welcome";
  for (const el of document.querySelectorAll("[data-answers-only]")) el.hidden = name !== "answers";
  for (const el of document.querySelectorAll("[data-boards-only]")) el.hidden = name !== "boards";
  for (const el of document.querySelectorAll("[data-guide-only]")) el.hidden = name !== "guide";
  document.querySelector('[data-testid="home"]').disabled = !HOME_SCREENS.has(name);
}

export const isShowing = (name) => !document.getElementById(`screen-${name}`).hidden;

// Answers, boards and the help open over the game or the welcome screen with a history entry of their own
// (docs/mobile.md §6.7), so the Back gesture returns to the screen they came from instead of leaving the
// site. The URL stays the same, so a reload shows that screen. `label` names where the Back button leads.
let goBack = null;

export function pushScreen(back, label = "Back to game") {
  if (goBack === null) history.pushState({ trur: "over-game" }, "");
  goBack = back;
  for (const button of document.querySelectorAll(".bar-back")) button.textContent = label;
}

// Go to a screen that isn't the one below: a pushed entry is undone first, so none is left behind.
export function leaveTo(show) {
  if (goBack === null) return show();
  goBack = show;
  history.back();
}

// The in-app Back button: undo the entry, and popstate does the rest.
export function popScreen() {
  if (goBack !== null) history.back();
}

window.addEventListener("popstate", () => {
  const back = goBack;
  goBack = null;
  if (back) back();
});

export function showStatus(text) {
  document.querySelector('[data-testid="status"]').textContent = text;
  showScreen("loading");
}
