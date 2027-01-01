// The friends board (tasks/todo.md L7), a tab of the leaderboards: a group joined by a short code, with
// each member's daily score today and the days they won this month. Without a group the tab offers to
// start one or to join with a code. All text goes in with textContent (S8).

import { api, ApiError } from "./api.js";

const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const none = byTestId("friends-none");
const some = byTestId("friends-group");
const rows = byTestId("friends-rows");
const error = byTestId("friends-error");
const codeInput = document.getElementById("friends-code");
const leave = byTestId("friends-leave");
const leaveSure = byTestId("friends-leave-sure");
const copy = byTestId("friends-copy");

let reload = () => {};

export const codeText = (code) => `${code.slice(0, 3)}-${code.slice(3)}`; // as it is read out
export const focusCode = () => codeInput.focus(); // for a player who came to join

function fail(err) {
  error.textContent = err instanceof ApiError && err.code === "rate_limited"
    ? "Too many tries. Please wait an hour and try again."
    : err instanceof ApiError ? err.message : "Something went wrong.";
  error.hidden = false;
}

// One request at a time; the board is loaded again after each change.
async function act(button, call) {
  error.hidden = true;
  button.disabled = true;
  try {
    await call();
    await reload();
  } catch (err) {
    fail(err);
  } finally {
    button.disabled = false;
  }
}

// data is /api/friends' answer, or null with a message when it couldn't be loaded.
export function renderFriends(data, message) {
  const group = data ? data.group : null;
  none.hidden = Boolean(group) || !data;
  some.hidden = !group;
  leaveSure.hidden = true;
  leave.hidden = false;
  copy.textContent = "Copy";
  if (message) {
    error.textContent = message;
    error.hidden = false;
  } else if (data) {
    error.hidden = true;
  }
  if (!group) return;
  byTestId("friends-code-shown").textContent = codeText(group.code);
  byTestId("friends-size").textContent = `${group.members.length} of ${group.max_members} players`;
  rows.replaceChildren(...group.members.map((m) => {
    const tr = document.createElement("tr");
    tr.dataset.me = String(m.you);
    const cells = [String(m.rank), m.you ? `${m.nickname} (you)` : m.nickname, m.today === null ? "–" : String(m.today), String(m.days_won)];
    for (const text of cells) {
      const td = document.createElement("td");
      td.textContent = text;
      tr.append(td);
    }
    return tr;
  }));
}

// reloadBoard loads the tab again (js/boards.js), so a change shows at once.
export function setupFriends(reloadBoard) {
  reload = reloadBoard;
  byTestId("friends-new").addEventListener("click", (event) => act(event.currentTarget, () => api.newGroup()));
  document.getElementById("friends-join").addEventListener("submit", (event) => {
    event.preventDefault();
    act(byTestId("friends-join-submit"), async () => {
      await api.joinGroup(codeInput.value);
      codeInput.value = "";
    });
  });
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(byTestId("friends-code-shown").textContent);
      copy.textContent = "Copied";
    } catch {
      copy.textContent = "Couldn’t copy"; // the code stays on screen to read out
    }
  });
  // Leaving asks once more, in the page: a group's last member takes the group and its code along.
  leave.addEventListener("click", () => {
    leave.hidden = true;
    leaveSure.hidden = false;
    byTestId("friends-leave-no").focus();
  });
  byTestId("friends-leave-no").addEventListener("click", () => {
    leaveSure.hidden = true;
    leave.hidden = false;
    leave.focus();
  });
  byTestId("friends-leave-yes").addEventListener("click", (event) => act(event.currentTarget, () => api.leaveGroup()));
}
