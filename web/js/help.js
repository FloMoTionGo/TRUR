// "How to play" (tasks/todo.md U1): a modal <dialog> with three steps. It opens once after a new player
// has picked a nickname, over their first game, and from the "?" button in the game's action area or the help
// screen. A returning player never sees it unasked: only a new player's first game calls showHelpOnce.

const help = document.getElementById("help");
const opener = document.querySelector('[data-testid="help-open"]');
const SEEN_KEY = "trur-help-seen";
let from = null; // the button that opened it, if one did

export function openHelp(button) {
  if (help.open) return;
  from = button;
  help.showModal(); // modal: focus stays inside, and Escape closes it
}

// Over a new player's first game. The mark in localStorage keeps it to one showing, should the nickname
// flow ever run twice in a browser; without storage it still shows only here.
export function showHelpOnce() {
  try {
    if (localStorage.getItem(SEEN_KEY)) return;
    localStorage.setItem(SEEN_KEY, "1");
  } catch {
    // storage blocked: show it
  }
  openHelp(null);
}

help.addEventListener("close", () => {
  if (from) from.focus(); // iOS doesn't focus a tapped button, so the native return would go to <body>
  from = null;
});
help.addEventListener("click", (event) => { if (event.target === help) help.close(); }); // the backdrop
for (const button of help.querySelectorAll("[data-help-close]")) button.addEventListener("click", () => help.close());
opener.addEventListener("click", () => openHelp(opener));
