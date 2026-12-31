// The welcome screen: where a visit starts, and where the logo in the header leads back to. Six ways on: the
// daily, a free game, multiplayer, past answers, the settings and the help. All text goes in with textContent (S8).

import { api, ApiError } from "./api.js";
import { addDays, showBoards } from "./boards.js";
import { countdownText, forgetPlaying, notify, openPastAnswers, startGame } from "./game.js";
import { openHelp, showHelpOnce } from "./help.js";
import { leaveMatch, openMatch } from "./match.js";
import { isShowing, leaveTo, popScreen, pushScreen, showScreen } from "./screens.js";
import { openSettings } from "./settings.js";
import { loadStats, serverNow } from "./stats.js";

const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const dailyNote = byTestId("welcome-daily-note");
const freeNote = byTestId("welcome-free-note");
const DAILY_TEXT = dailyNote.textContent; // what the page says until the server has answered
const FREE_TEXT = freeNote.textContent;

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

// The two solo buttons say what is waiting behind them: a game to go on with, or a daily already played.
async function refresh() {
  const run = ++refreshes;
  const [stats, daily, free] = await Promise.all([loadStats(), openGame("daily"), openGame("free")]);
  if (run !== refreshes) return; // a later visit to this screen wins
  freeNote.textContent = free ? goOn(free) : FREE_TEXT;
  const day = stats && stats.days.at(-1);
  if (daily) dailyNote.textContent = goOn(daily);
  else if (day && day.played) dailyNote.textContent = `${day.won ? "Won" : "Played"} today. Next in ${untilTomorrow()}`;
  else dailyNote.textContent = DAILY_TEXT;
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
