// Boot, the nickname prompt and the Free | Daily | Multi switch.

import { api, ApiError } from "./api.js";
import { notify, resumeGame, startGame } from "./game.js";
import { leaveMatch, openMatch, resumeMatch } from "./match.js";
import { setupRecovery } from "./recovery.js";
import { showScreen, showStatus } from "./screens.js";
import { setupTheme } from "./settings.js";
import { setPlayer, showWelcome } from "./welcome.js";

// --- nickname prompt: shown when /api/users/me says 401; the server checks the rules ---

function askNickname() {
  const form = document.getElementById("nick-form");
  const input = document.getElementById("nick");
  const error = document.getElementById("nick-error");
  showScreen("nickname");
  // not on touch devices: the keyboard would come up over the privacy text (mobile.md §6.6)
  if (!window.matchMedia("(hover: none) and (pointer: coarse)").matches) input.focus();
  setupRecovery((nickname) => { // a returning player with a recovery code: no rules
    setPlayer(nickname);
    showWelcome();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    try {
      const { nickname } = await api.register(input.value.trim());
      setPlayer(nickname, true); // a new player's first game starts with the rules
      showWelcome();
    } catch (err) {
      error.textContent = err instanceof ApiError ? err.message : "Something went wrong.";
      error.hidden = false;
    }
  });
}

// --- the Free | Daily | Multi switch ---

for (const button of document.querySelectorAll(".modes button")) {
  button.addEventListener("click", async () => {
    if (button.dataset.mode === "match") return openMatch(null);
    try {
      await leaveMatch(); // leaves the queue; a running match goes on and Multi returns to it
      await startGame(button.dataset.mode, true); // a new free game offers its hints first
    } catch (err) {
      notify(`Couldn’t open ${button.textContent}`, err instanceof ApiError ? err.message : "Something went wrong.");
    }
  });
}

// iOS applies :active (the press feedback on phones) only to pages with a touch listener.
document.addEventListener("touchstart", () => {}, { passive: true });

async function boot() {
  setupTheme();
  try {
    setPlayer((await api.me()).nickname);
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return askNickname();
    return showStatus(err.message);
  }
  try {
    if (await resumeMatch(showWelcome)) return; // a results link, or a queue or match still running after a reload
    if (await resumeGame()) return; // a reload in the middle of a solo game
    showWelcome();
  } catch (err) {
    showStatus(err instanceof ApiError ? err.message : "Something went wrong.");
  }
}

boot();
