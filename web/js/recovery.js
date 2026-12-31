// The recovery code (tasks/todo.md B1). On the leaderboards' "You" tab, "Save my player" makes a code and
// shows it once; on the nickname screen, a nickname and its code sign this browser in as that player.
// All text goes in with textContent (S8).

import { api, ApiError } from "./api.js";

const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const message = (err) => (err instanceof ApiError ? err.message : "Something went wrong.");

// --- making a code ---

const open = byTestId("save-open");
const box = byTestId("save-box");
const saveError = byTestId("save-error");

open.addEventListener("click", async () => {
  saveError.hidden = true;
  open.disabled = true;
  try {
    byTestId("save-code").textContent = (await api.recoveryCode()).code;
    box.hidden = false;
    open.textContent = "Make a new code";
  } catch (err) {
    saveError.textContent = message(err);
    saveError.hidden = false;
  } finally {
    open.disabled = false;
  }
});

byTestId("save-copy").addEventListener("click", async () => {
  const copy = byTestId("save-copy");
  try {
    await navigator.clipboard.writeText(byTestId("save-code").textContent);
    copy.textContent = "Copied";
  } catch {
    copy.textContent = "Couldn’t copy"; // the code stays on screen to write down
  }
});

// The code is shown once: leaving the tab takes it off the page.
export function forgetCode() {
  box.hidden = true;
  byTestId("save-code").textContent = "";
  byTestId("save-copy").textContent = "Copy";
  open.textContent = "Save my player";
  saveError.hidden = true;
}

// --- coming back with a code, from the nickname screen ---

// done(nickname) runs once this browser is the recovered player.
export function setupRecovery(done) {
  const newForm = document.getElementById("nick-form");
  const form = document.getElementById("recover-form");
  const toggle = byTestId("recover-open");
  const error = document.getElementById("recover-error");
  const title = document.querySelector(".nick-title");
  const sub = document.querySelector(".nick-sub");
  const texts = { title: title.textContent, sub: sub.textContent, toggle: toggle.textContent };

  toggle.addEventListener("click", () => {
    const recovering = form.hidden;
    form.hidden = !recovering;
    document.getElementById("screen-nickname").dataset.recovering = String(recovering); // the logo makes room
    newForm.hidden = recovering;
    title.textContent = recovering ? "Bring back your player" : texts.title;
    sub.textContent = recovering ? "Enter your nickname and the recovery code you saved." : texts.sub;
    toggle.textContent = recovering ? "I’m new here: pick a nickname" : texts.toggle;
    (recovering ? document.getElementById("recover-nick") : document.getElementById("nick")).focus();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    error.hidden = true;
    try {
      const player = await api.recover(document.getElementById("recover-nick").value.trim(), document.getElementById("recover-code").value);
      done(player.nickname);
    } catch (err) {
      error.textContent = err instanceof ApiError && err.code === "rate_limited"
        ? "Too many tries. Please wait an hour and try again." : message(err);
      error.hidden = false;
    }
  });
}
