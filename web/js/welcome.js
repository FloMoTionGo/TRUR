// The welcome screen: where a visit starts, and where the logo in the header leads back to. Seven ways on: the
// daily, the friends board, a free game, multiplayer, past answers, the settings and the help. The daily's block
// shows the player's last weeks, the friends' block today's scores. All text goes in with textContent (S8).

import { api, ApiError } from "./api.js";
import { addDays, showBoards } from "./boards.js";
import { codeText, focusCode } from "./friends.js";
import { countdownText, forgetPlaying, notify, openPastAnswers, startGame } from "./game.js";
import { openHelp, showHelpOnce } from "./help.js";
import { leaveMatch, openMatch } from "./match.js";
import { isShowing, leaveTo, popScreen, pushScreen, showScreen } from "./screens.js";
import { openSettings } from "./settings.js";
import { daysText, loadStats, serverNow } from "./stats.js";

const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const dailyNote = byTestId("welcome-daily-note");
const freeNote = byTestId("welcome-free-note");
const friendsNote = byTestId("welcome-friends-note");
const streak = byTestId("welcome-streak");
const days = byTestId("welcome-days");
const group = byTestId("welcome-group");
const DAILY_TEXT = dailyNote.textContent; // what the page says until the server has answered
const FREE_TEXT = freeNote.textContent;
const FRIENDS_TEXT = friendsNote.textContent;
const DAYS_SHOWN = 28;  // four weeks; css/app.css leaves the first one out where there is no room
const GROUP_ROWS = 4;   // rows in the friends' block: players, then the group's code

let nickname = "";
let isNew = false;  // registered on this page view: the first game opens with the rules
let busy = false;   // a game or a match is being opened
let refreshes = 0;

const today = () => new Date(serverNow()).toISOString().slice(0, 10); // the daily's day is the UTC date

export function setPlayer(name, justRegistered = false) {
  nickname = name;
  isNew = justRegistered;
  byTestId("welcome-title").textContent = `Hello, ${name}`;
}

export function showWelcome() {
  forgetPlaying(); // a reload stays here
  showScreen("welcome");
  refresh();
}

// The blocks say what is waiting behind them: a game to go on with, a daily already played, the friends' scores.
async function refresh() {
  const run = ++refreshes;
  const [stats, daily, free, friends] = await Promise.all([loadStats(), openGame("daily"), openGame("free"), loadFriends()]);
  if (run !== refreshes) return; // a later visit to this screen wins
  freeNote.textContent = free ? goOn(free) : FREE_TEXT;
  const day = stats && stats.days.at(-1);
  const done = !daily && Boolean(day && day.played);
  if (daily) dailyNote.textContent = goOn(daily);
  else if (done) dailyNote.textContent = `${day.won ? "Won" : "Played"} today. Next in ${untilTomorrow()}`;
  else dailyNote.textContent = DAILY_TEXT;
  byTestId("welcome-daily").dataset.done = String(done);
  if (stats) {
    streak.textContent = stats.current_streak ? daysText(stats.current_streak) : "Start a streak";
    renderDays(stats.days.slice(-DAYS_SHOWN));
  }
  renderGroup(friends);
}

function make(className, text, data = {}) {
  const el = document.createElement("span");
  el.className = className;
  el.textContent = text;
  Object.assign(el.dataset, data);
  return el;
}

// One block per day with its day of the month, today last. The leaderboards' "You" tab has it in words.
function renderDays(list) {
  days.replaceChildren(...list.map((d, i) => make("", String(Number(d.date.slice(8))), {
    day: d.won ? "won" : d.played ? "played" : "none",
    today: String(i === list.length - 1),
  })));
}

// The group's best scores today and always the player's own. Rows still free show the code to pass on.
// answer: what /api/friends sent, or null when it couldn't be loaded.
function renderGroup(answer) {
  group.dataset.kind = !answer ? "unknown" : answer.group ? "group" : "none";
  if (!answer) {
    friendsNote.textContent = FRIENDS_TEXT;
    return group.replaceChildren(make("welcome-strip", "See your friends’ scores"));
  }
  if (!answer.group) {
    friendsNote.textContent = FRIENDS_TEXT;
    return group.replaceChildren(make("welcome-strip", "Start a group"), make("welcome-strip", "Join with a code", { join: "true" }));
  }
  const members = [...answer.group.members].sort((a, b) => (b.today ?? -1) - (a.today ?? -1));
  const shown = members.slice(0, GROUP_ROWS);
  if (!shown.some((m) => m.you)) shown.splice(-1, 1, ...members.filter((m) => m.you));
  friendsNote.textContent = members.length > 1 ? "Today’s scores in your group" : "Only you so far: pass the code on";
  const rows = shown.map((m) => {
    const row = make("welcome-friend", "", { you: String(m.you) });
    row.append(make("", m.you ? "You" : m.nickname));
    const score = make("", m.today === null ? "–" : String(m.today));
    if (m.today === null) {
      score.setAttribute("aria-hidden", "true");
      row.append(score, make("sr-only", "not played yet"));
    } else {
      row.append(score);
    }
    return row;
  });
  if (rows.length < GROUP_ROWS) {
    const free = GROUP_ROWS - rows.length;
    const code = make("welcome-code", "", { rows: String(free) });
    code.style.setProperty("--from", String(rows.length + 1));
    code.append(make("", free > 1 ? "Group code" : "Code"), make("", codeText(answer.group.code)));
    rows.push(code);
  }
  // where only three rows fit, this one makes room: the lowest friend's, or a code that is one row high
  if (rows.length === GROUP_ROWS) rows.findLast((row) => row.dataset.you !== "true").dataset.spare = "true";
  group.replaceChildren(...rows);
}

async function loadFriends() {
  try {
    return await api.friends();
  } catch {
    return null; // the board behind the block says what is wrong
  }
}

const goOn = (game) => `Go on: ${game.found_count} of ${game.total_words} words found`;
const untilTomorrow = () => countdownText(Date.parse(`${addDays(today(), 1)}T00:00:00Z`) - serverNow());

async function openGame(mode) {
  try {
    return (await api.currentGame(mode)).game;
  } catch {
    return null; // the button works without its note
  }
}

// A tab left open over midnight says the right thing when the player is back.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && isShowing("welcome")) refresh();
});

// --- the buttons ---

// One at a time: a second press while the server answers would start a second game.
async function open(name, start) {
  if (busy) return;
  busy = true;
  try {
    await start();
  } catch (err) {
    notify(`Couldn’t open ${name}`, err instanceof ApiError ? err.message : "Something went wrong.");
  } finally {
    busy = false;
  }
}

async function play(mode) {
  await startGame(mode, !isNew); // a new free game offers its hints first, but not before a player's first game
  if (isNew) showHelpOnce();
  isNew = false;
}

byTestId("welcome-daily").addEventListener("click", () => open("the daily", () => play("daily")));
byTestId("welcome-friends").addEventListener("click", (event) => {
  const joining = event.target.closest("[data-join]") !== null;
  open("the friends board", async () => {
    await showBoards(showWelcome, "Back", "friends");
    if (joining) focusCode();
  });
});
byTestId("welcome-free").addEventListener("click", () => open("a free game", () => play("free")));
byTestId("welcome-match").addEventListener("click", () => open("multiplayer", () => openMatch(showWelcome)));
byTestId("welcome-past").addEventListener("click", () => open("past answers", () => openPastAnswers(addDays(today(), -1), showWelcome)));
byTestId("welcome-settings").addEventListener("click", () => openSettings(byTestId("welcome-settings"), nickname));
byTestId("boards-open").addEventListener("click", () => { if (isShowing("welcome")) showBoards(showWelcome, "Back"); });

byTestId("welcome-guide").addEventListener("click", () => {
  showScreen("guide");
  document.getElementById("screen-guide").scrollTop = 0;
  byTestId("guide").scrollTop = 0;
  pushScreen(showWelcome, "Back");
});
byTestId("guide-back").addEventListener("click", popScreen);
byTestId("guide-pictures").addEventListener("click", () => openHelp(byTestId("guide-pictures")));

// The logo: an open solo game stays open on the server, a queue is left (js/match.js).
byTestId("home").addEventListener("click", () => leaveTo(async () => {
  await leaveMatch();
  showWelcome();
}));

// Until the server has answered: the last weeks by this device's clock, without a record.
renderDays(Array.from({ length: DAYS_SHOWN }, (_, i) => ({ date: addDays(today(), i + 1 - DAYS_SHOWN), played: false, won: false })));
