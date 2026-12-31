// The game screen: grid, selection, submit and feedback, for free and daily games.
// All text goes in with textContent (S8).

import { api, ApiError } from "./api.js";
import { addDays, dayLabel, showAnswers, showBoards } from "./boards.js";
import { burst, buzz, popTiles, setCount } from "./effects.js";
import { logEvent } from "./events.js";
import { buildGrid, fitGrid, observeGrid, PHONE_QUERY } from "./grid.js";
import { chooseHints, markWord, paintHints, setLegend, toldHints } from "./hints.js";
import { isShowing, popScreen, showScreen } from "./screens.js";
import { share, shareText } from "./share.js";
import { openSheet } from "./sheet.js";
import { daysText, loadStats, renderStats, serverNow } from "./stats.js";
import { createTray } from "./tray.js";

const grid = document.getElementById("grid");
const foundList = document.getElementById("found-list");
const preview = document.getElementById("preview");
const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);
const submitButton = byTestId("submit");
const clearButton = byTestId("clear");
const removeButton = byTestId("remove-last");

const rankBox = byTestId("rank");
const rankBar = byTestId("rank-bar");

const REJECT_MS = 420;
const TOAST_MS = 3200;
const FLASH_MS = 1000;
const RANK_MS = 1600;

let game = null;       // GameState from the API
let selection = [];    // [[row, col], …] in click order
let busy = false;
let toastTimer = 0;
let flashTimer = 0;
let rankTimer = 0;
let landed = false;       // a word was just accepted: the score counts up to its new value
let typed = "";           // typing (U4): the first letter of a pair, waiting for the second
let wonDismissed = false; // phones can dismiss the won banner to get its room back for the grid
let streakFor = null;     // the game the header's streak badge was last loaded for
let nextTimer = 0;        // the countdown to the next daily on the game-over screen
let nextReady = false;    // it has run out: the button starts the new daily
let overStreak = 0;       // the daily streak the game-over screen loaded, for the share text (0 until it arrives)
const coarse = window.matchMedia("(hover: none) and (pointer: coarse)");

observeGrid(grid);

// Text that only changes now and then is written only when it changes, so live regions stay quiet.
function setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

// Announcements go through two persistent regions; clearing first lets the same message be read again.
const regions = { status: document.getElementById("sr-status"), alert: document.getElementById("sr-alert") };
function announce(kind, text) {
  regions[kind].textContent = "";
  requestAnimationFrame(() => { regions[kind].textContent = text; });
}

const pair = ([row, col]) => game.word1[col] + game.word2[row];
const isSelected = (row, col) => selection.findIndex(([r, c]) => r === row && c === col);

const renderTray = createTray(document.getElementById("chips"), (order) => {
  selection = order.map((id) => id.split(",").map(Number));
  typed = "";
  render();
});

const BOARD_NOTE = "A score played with hints is marked on the leaderboard.";

// Free resumes the open game or starts one. Daily always asks for today's game, which the
// server creates once and then returns, open or over. With `ask`, a new free game offers the hints
// first (H1); backing out of that dialog starts the game without any.
export async function startGame(mode, ask = false) {
  if (mode === "daily") return show(await api.newGame("daily"));
  const current = await api.currentGame("free");
  if (current.game) return show(current.game);
  const names = ask ? await chooseHints("free game", BOARD_NOTE, "No hints") : null;
  show(await api.newGame("free", names || []));
}

// The mode of the solo game this tab is in, so a reload comes back to it and not to the welcome screen. A
// replayed day isn't kept: Past answers leads back to it.
const PLAYING_KEY = "trur-playing";
function setPlaying(mode) {
  try {
    if (mode) sessionStorage.setItem(PLAYING_KEY, mode);
    else sessionStorage.removeItem(PLAYING_KEY);
  } catch {
    // storage blocked: a reload shows the welcome screen
  }
}
export const forgetPlaying = () => setPlaying(null);

// At boot: true once the game this tab was in is on screen again. It never starts a new one.
export async function resumeGame() {
  let mode = null;
  try {
    mode = sessionStorage.getItem(PLAYING_KEY);
  } catch {
    // storage blocked
  }
  if (mode !== "free" && mode !== "daily") return false;
  const { game: open } = await api.currentGame(mode);
  if (!open) return false; // it ended, or midnight UTC closed it
  show(open);
  return true;
}

function show(state) {
  clearTimeout(nextTimer);
  game = state;
  selection = [];
  typed = "";
  wonDismissed = false;
  for (const button of document.querySelectorAll(".modes button")) {
    if (button.dataset.mode === game.mode) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  if (game.game_over) return showGameOver();
  if (game.mode !== "archive") setPlaying(game.mode);
  if (streakFor !== game.game_id) loadStats(); // the header's streak badge, once per game
  streakFor = game.game_id;
  buildGrid(grid, game.word1, game.word2);
  paintHints(grid, game.hints || [], game.hint_grids || null);
  setLegend(byTestId("legend-open"), game.hint_grids ? game.hints : []);
  render();
  showScreen("game");
  fitGrid(grid); // the grid was built while hidden; on phones it can only be measured now
}

export function notify(title, body) {
  showToast("rejected", title, body);
}

const isWon = () => game.mode === "daily" && game.won;

// A past day replayed from Past answers (L6). The answers screen sits over the game screen: taking the new
// game and going back shows it.
async function startArchive(day, open = false) {
  // an open replay goes on with the hints it has; a new one offers them first
  const names = open ? [] : await chooseHints(`replay of ${dayLabel(day)}`, "A replayed day counts for no board.");
  if (names === null) return;
  try {
    game = await api.archiveGame(day, names);
    popScreen();
  } catch (err) {
    showToast("rejected", "Couldn’t start that day", err instanceof ApiError ? err.message : "Something went wrong.");
  }
}

// "after midnight UTC (8:00 PM your time)": the reader's own clock for the moment the day ends.
function answersNote() {
  const end = new Date(`${addDays(game.daily_date, 1)}T00:00:00Z`);
  const local = end.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `The full answer list appears after midnight UTC (${local} your time).`;
}

// --- ranks inside one grid (L3): the server sends each rank's score, never a word ---

const plural = (n, word) => `${n} ${n === 1 ? word : `${word}s`}`;

function rank() {
  const ranks = game.ranks || [];
  const at = ranks.filter((r) => game.score >= r.points).length; // how many are reached; 0 is none yet
  const next = ranks[at] || null;
  const from = at ? ranks[at - 1].points : 0;
  return {
    count: ranks.length, at, name: at ? ranks[at - 1].name : "", next,
    left: next ? next.points - game.score : 0,
    share: next ? (game.score - from) / (next.points - from) : 1,
  };
}

function renderRank() {
  const r = rank();
  rankBox.hidden = r.count === 0; // a game from before ranks existed
  if (r.count === 0) return;
  setText(byTestId("rank-name"), r.name || "No rank yet");
  setText(byTestId("rank-next"), r.next ? `${plural(r.left, "point")} to ${r.next.name}` : "The top rank");
  rankBar.style.setProperty("--share", String(r.share));
  rankBar.setAttribute("aria-label", r.next
    ? `Rank ${r.at} of ${r.count}, ${plural(r.left, "point")} to the next`
    : `Rank ${r.at} of ${r.count}, the top rank`);
}

// A rank is reached: the rank block lights up for a moment (on phones the Found button's flash names it).
function flashRank() {
  rankBox.dataset.up = rankBox.dataset.up === "a" ? "b" : "a";
  clearTimeout(rankTimer);
  rankTimer = setTimeout(() => { delete rankBox.dataset.up; }, RANK_MS);
}

// --- rendering ---

function render() {
  markWord(grid, game.game_over ? [] : selection); // before the tiles: their names tell it
  for (const tile of grid.querySelectorAll(".tile")) {
    // The pick order (U3): a small number in the tile's corner, drawn by CSS from data-order, so a picked
    // tile differs from a source letter by more than its shape. The tile's name stays its two letters;
    // screen readers get the order as a description of the pressed tile.
    const order = isSelected(Number(tile.dataset.row), Number(tile.dataset.col)) + 1;
    if (order) {
      tile.dataset.order = String(order);
      tile.setAttribute("aria-description", `pick ${order} of ${selection.length}`);
    } else {
      delete tile.dataset.order;
      tile.removeAttribute("aria-description");
    }
    if (tile.dataset.state === "rejected") continue;
    const on = order > 0;
    tile.dataset.state = on ? "selected" : "default";
    tile.setAttribute("aria-pressed", String(on));
    tile.disabled = game.game_over;
    // a hint's number, border and line are told with the tile's letters (js/hints.js)
    const told = toldHints(tile);
    if (told) tile.setAttribute("aria-label", `${tile.dataset.pair}, ${told}`);
    else tile.removeAttribute("aria-label");
  }
  renderTray(selection.map((t) => ({ id: t.join(), text: pair(t) })), busy || game.game_over);
  const word = selection.map(pair).join("") + (typed ? `${typed}…` : ""); // a typed first letter shows as "G…"
  preview.dataset.empty = String(!word);
  const hint = coarse.matches ? "Tap tiles to build a word" : "Click or type tiles to build a word";
  preview.textContent = game.game_over ? "Game over" : word ? `→ ${word}` : hint;

  foundList.replaceChildren(...game.found.map((f) => wordItem(f.word, f.points)));
  setText(byTestId("counter"), `Found ${game.found_count} of ${game.total_words}`);
  setText(byTestId("found-open").firstElementChild, `Found ${game.found_count} of ${game.total_words}`);
  setCount(byTestId("score"), game.score, landed);
  renderRank();
  const tries = byTestId("tries");
  tries.setAttribute("aria-label", `${game.tries_left} of 3 tries left`);
  [...tries.children].forEach((dot, i) => { dot.dataset.full = String(i < game.tries_left); });

  submitButton.disabled = busy || game.game_over || selection.length < 2;
  clearButton.disabled = busy || selection.length === 0;
  removeButton.disabled = busy || game.game_over || selection.length === 0;

  const won = byTestId("won");
  won.hidden = !isWon() || wonDismissed;
  fitGrid(grid); // the banner takes room from the grid
  if (isWon()) {
    const word = game.found.map((f) => f.word).find((w) => w.length >= 10);
    setText(document.getElementById("won-title"), `Daily challenge won · ${dayLabel(game.daily_date)}`);
    setText(document.getElementById("won-body"),
      word ? `You found ${word} (${word.length} letters). Keep going for points.` : "Keep going for points.");
  }
  document.getElementById("found-foot").hidden = game.mode === "free";
  if (game.mode === "daily") byTestId("answers-note").textContent = answersNote();
  if (game.mode === "archive") {
    byTestId("answers-note").textContent = `${dayLabel(game.daily_date)}, replayed. It counts for no board and no streak.`;
  }
}

// --- feedback popup ---

function showToast(kind, title, body, hint = "") {
  const toast = document.getElementById("toast");
  toast.dataset.kind = kind;
  document.getElementById("toast-title").textContent = title;
  document.getElementById("toast-body").textContent = body;
  const hintEl = document.getElementById("toast-hint");
  hintEl.textContent = hint;
  hintEl.hidden = !hint;
  toast.hidden = false;
  announce(kind === "rejected" ? "alert" : "status", `${title}. ${body}`); // the toast itself has no role
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, TOAST_MS);
}

function hideToast() {
  clearTimeout(toastTimer);
  document.getElementById("toast").hidden = true;
}

function triesText(left) {
  if (left === 0) return "That was your last try.";
  return `You lose a try: ${left} ${left === 1 ? "try" : "tries"} left.`;
}

// --- actions ---

const phone = window.matchMedia(PHONE_QUERY);

// Pick a tile, or take it back if it is picked.
function toggle(row, col) {
  const i = isSelected(row, col);
  selection = i >= 0 ? selection.filter((_, j) => j !== i) : [...selection, [row, col]];
  typed = "";
  render();
  logEvent({ type: "tile_clicked", game_id: game.game_id, row, col, selected: i < 0 });
}

grid.addEventListener("click", (event) => {
  const tile = event.target.closest(".tile");
  if (!tile || !game || busy || game.game_over) return;
  if (phone.matches) hideToast(); // on phones the toast covers the action area, so the next tap clears it
  toggle(Number(tile.dataset.row), Number(tile.dataset.col));
});

// --- typing (U4): two letters pick a tile, Backspace takes the last one back, Enter submits, Escape clears ---

// Only on the game screen with nothing else asking for keys: no dialog open, no text field focused, no
// modifier held (Ctrl+R stays a reload).
function typingAllowed(event) {
  if (!game || busy || game.game_over || document.getElementById("screen-game").hidden) return false;
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return false;
  if (document.querySelector("dialog[open]")) return false;
  const target = event.target;
  return !(target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)));
}

// The first tile with these two letters that isn't picked yet: a pair can be on the grid twice.
function tileFor(letters) {
  return [...grid.querySelectorAll(".tile")].find((tile) =>
    tile.dataset.pair === letters && isSelected(Number(tile.dataset.row), Number(tile.dataset.col)) < 0);
}

document.addEventListener("keydown", (event) => {
  if (!typingAllowed(event)) return;
  const onControl = event.target instanceof HTMLElement && event.target.closest("button, a");
  if (/^[a-z]$/i.test(event.key)) {
    const letters = typed + event.key.toUpperCase();
    if (letters.length < 2) {
      typed = letters;
      return render();
    }
    const tile = tileFor(letters);
    typed = "";
    if (!tile) return render(); // no such tile left: the two letters are dropped
    // A tile clicked earlier keeps the focus, and Enter on it would pick it again: typing takes the focus
    // off the grid, so Enter submits the word.
    if (grid.contains(document.activeElement)) document.activeElement.blur();
    toggle(Number(tile.dataset.row), Number(tile.dataset.col));
  } else if (event.key === "Backspace") {
    event.preventDefault(); // some browsers go back a page
    if (typed) typed = "";
    else if (selection.length) return toggle(...selection[selection.length - 1]);
    render();
  } else if (event.key === "Enter" && !onControl) { // on a focused button or tile, Enter presses it, as ever
    typed = "";
    submitButton.click();
  } else if (event.key === "Escape" && (typed || selection.length)) {
    clearButton.click();
  }
});

byTestId("won-close").addEventListener("click", () => {
  wonDismissed = true;
  render();
});

clearButton.addEventListener("click", () => {
  selection = [];
  typed = "";
  render();
  if (game) logEvent({ type: "selection_cleared", game_id: game.game_id });
});

submitButton.addEventListener("click", async () => {
  if (busy || !game || selection.length < 2) return;
  const tiles = selection;
  let cheer = null; // what a burst of blocks comes from, once the screen is drawn again
  busy = true;
  render();
  try {
    const result = await api.submit(game.game_id, tiles);
    const rankBefore = rank().at;
    const wonBefore = isWon();
    Object.assign(game, {
      score: result.score, tries_left: result.tries_left, found_count: result.found_count,
      total_words: result.total_words, won: result.won, game_over: result.game_over,
      missed_words: result.missed_words, length_totals: result.length_totals,
    });
    if (result.status === "accepted") {
      game.found = [...game.found, { word: result.word, points: result.points }];
      if (result.hint_grids) { // one word fewer to find: the hints' numbers drop
        game.hint_grids = result.hint_grids;
        paintHints(grid, game.hints, game.hint_grids);
      }
      const reached = rank();
      const up = reached.at > rankBefore;
      flashFound(result.points, up ? reached.name : "");
      if (up) flashRank();
      landed = true;
      popTiles(tiles.map(([row, col]) => grid.querySelector(`.tile[data-row="${row}"][data-col="${col}"]`)));
      buzz("accepted");
      if (isWon() && !wonBefore) cheer = () => byTestId("won");
      else if (up) cheer = () => (rankBox.checkVisibility() ? rankBox : foundOpen); // phones keep the rank in the sheet
      if (game.mode === "daily" && result.found_count === 1) loadStats(); // the day's first word counts for the streak
      // one announcement for the word and the rank: a second one would cut the first short
      announce("status", `${result.word}, ${result.points} points. ${result.found_count} of ${result.total_words} found.`
        + (up ? ` Rank reached: ${reached.name}.` : ""));
    } else if (result.status === "duplicate") {
      showToast("duplicate", `${result.word} is already in your list`, "You found it earlier. No points, and no try used.");
    } else {
      showToast("rejected", `${result.word} isn’t in the dictionary`,
        `Words are checked against the Canadian English dictionary. ${triesText(result.tries_left)}`,
        "Every word alternates a column letter and a row letter, so it always has an even number of letters.");
      buzz("rejected");
      await flashRejected(tiles);
    }
  } catch (err) {
    if (err instanceof ApiError && err.code === "rate_limited") {
      showToast("duplicate", "Not so fast", "Wait a second between words. No try used.");
    } else if (err instanceof ApiError && (err.code === "game_over" || err.code === "day_closed")) {
      game.game_over = true;
      showToast("duplicate", "This game is over", err.message);
    } else {
      showToast("rejected", "Couldn’t submit", err instanceof ApiError ? err.message : "Something went wrong.");
    }
  } finally {
    selection = [];
    typed = "";
    busy = false;
    render();
    landed = false;
  }
  if (game.game_over) showGameOver();
  else if (cheer) burst(cheer());
});

// ⌫ on phones (P10, mobile.md §6.3): takes the last tile off, as tapping it again would, and as Backspace does.
removeButton.addEventListener("click", () => {
  if (busy || !game || game.game_over || selection.length === 0) return;
  toggle(...selection[selection.length - 1]);
});

// On phones End sits a thumb's width from Clear, so it asks first: Keep playing has the focus, and Escape,
// the back gesture or a tap beside the dialog keep the game. On desktop End ends at once, as it always did.
const endConfirm = document.getElementById("end-confirm");
const endButton = byTestId("end");
endButton.addEventListener("click", () => {
  if (busy || !game || game.game_over) return;
  if (!phone.matches) return endGame();
  byTestId("end-confirm-text").textContent = game.mode === "daily"
    ? "You can’t play today’s challenge again."
    : "Your score so far counts.";
  endConfirm.returnValue = "";
  endConfirm.showModal();
});
endConfirm.addEventListener("click", (event) => { if (event.target === endConfirm) endConfirm.close(""); });
byTestId("end-keep").addEventListener("click", () => endConfirm.close(""));
byTestId("end-go").addEventListener("click", () => endConfirm.close("end"));
endConfirm.addEventListener("close", () => {
  if (endConfirm.returnValue === "end") return endGame();
  endButton.focus(); // iOS doesn't return the focus to a tapped button by itself
});

async function endGame() {
  if (busy || !game || game.game_over) return;
  busy = true;
  render();
  try {
    game = await api.end(game.game_id);
  } catch (err) {
    if (!(err instanceof ApiError && (err.code === "game_over" || err.code === "day_closed"))) {
      showToast("rejected", "Couldn’t end the game", err instanceof ApiError ? err.message : "Something went wrong.");
      return;
    }
    game.game_over = true;
  } finally {
    busy = false;
    render();
  }
  showGameOver();
}

byTestId("new-game").addEventListener("click", async () => {
  try {
    if (game && game.mode === "daily" && nextReady) await startGame("daily"); // midnight UTC has passed
    else if (game && game.mode === "daily") await startGame("free", true); // one daily game a day: offer free play
    else {
      const names = await chooseHints("free game", BOARD_NOTE);
      if (names === null) return; // backed out: the finished game stays on screen
      show(await api.newGame("free", names));
    }
  } catch (err) {
    showToast("rejected", "Couldn’t start a game", err instanceof ApiError ? err.message : "Something went wrong.");
  }
});

// The daily result as text, with no word in it (js/share.js). The text is made before the first await, so the
// click still counts as the player's gesture when the share sheet or the clipboard is asked.
byTestId("share").addEventListener("click", async () => {
  if (!game || game.mode !== "daily") return;
  const outcome = await share(shareText(game, window.location.host, overStreak));
  if (outcome === "copied") showToast("duplicate", "Copied", "Your result is on the clipboard, without the words.");
  else if (outcome === "failed") showToast("rejected", "Couldn’t share", "This browser didn’t allow copying.");
});

// Seeing a day's answers ends an archive game on it; the server has done so already. Going back then
// shows the game over, with what was missed taken from the answers just shown.
function answersShown(day, answers) {
  if (!game || game.mode !== "archive" || game.daily_date !== day || game.game_over) return;
  const mine = new Set(game.found.map((f) => f.word));
  game.game_over = true;
  game.missed_words = answers.words.map((w) => w.word).filter((word) => !mine.has(word));
}

const openAnswers = () => showAnswers(game.daily_date, () => show(game), startArchive, answersShown); // back to the screen it came from
byTestId("past-answers").addEventListener("click", openAnswers);
byTestId("past-answers-over").addEventListener("click", openAnswers);
byTestId("boards-open").addEventListener("click", () => {
  if (!isShowing("welcome")) showBoards(() => show(game)); // js/welcome.js opens them from there
});

// Past answers from the welcome screen: Back returns there, unless a day was started, which goes to its game.
export function openPastAnswers(day, back) {
  const before = game;
  return showAnswers(day, () => (game === before ? back() : show(game)), startArchive, answersShown, "Back");
}

// --- the found list: a side panel on desktop, a sheet on phones (docs/mobile.md §6.4) ---

const foundOpen = byTestId("found-open");
foundOpen.addEventListener("click", () => openSheet(document.querySelector(".found"), foundOpen));

// "+4" on the Found button, with the rank when one is reached; data-flash alternates a/b so a second
// word restarts the animation.
function flashFound(points, rankName) {
  foundOpen.lastElementChild.textContent = rankName ? `+${points} · ${rankName}` : `+${points}`;
  foundOpen.dataset.flash = foundOpen.dataset.flash === "a" ? "b" : "a";
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => { delete foundOpen.dataset.flash; }, FLASH_MS);
}

// --- game over ---

const wordPoints = (word) => (word.length / 2) ** 2;

function wordItem(word, points) {
  const li = document.createElement("li");
  const name = document.createElement("span");
  const pts = document.createElement("span");
  name.textContent = word;
  pts.className = "pts";
  pts.textContent = String(points);
  li.append(name, pts);
  return li;
}

// "5 h 12 min", rounded up to the minute so it never reads 0 min while time is left.
export function countdownText(ms) {
  const minutes = Math.ceil(ms / 60_000);
  const h = Math.floor(minutes / 60);
  const min = minutes % 60;
  return [h ? `${h} h` : "", min ? `${min} min` : ""].filter(Boolean).join(" ");
}

// The daily game-over screen says when the next daily comes, on the server's clock. It changes once a
// minute and sits in no live region, so screen readers aren't told each time.
function showNextDaily() {
  clearTimeout(nextTimer);
  const left = Date.parse(`${addDays(game.daily_date, 1)}T00:00:00Z`) - serverNow();
  nextReady = left <= 0;
  setText(byTestId("over-next"), nextReady ? "Today’s daily is ready." : `New daily in ${countdownText(left)}`);
  setText(byTestId("new-game"), nextReady ? "Play today’s daily" : "Play free");
  if (!nextReady) nextTimer = setTimeout(showNextDaily, left % 60_000 || 60_000); // on the minute
}

function showGameOver() {
  clearTimeout(nextTimer);
  document.getElementById("toast").hidden = true;
  const reason = game.tries_left === 0 ? "Three wrong words"
    : game.found_count === game.total_words ? "Every word found" : "You ended the game";
  const prefix = isWon() ? "Daily challenge won · " : game.mode === "archive" ? `${dayLabel(game.daily_date)}, replayed · ` : "";
  byTestId("over-reason").textContent = `${prefix}${reason} · ${game.word1} × ${game.word2}`;
  byTestId("over-score").textContent = String(game.score);
  const reached = rank().name;
  byTestId("over-meta").textContent = `points · ${game.found_count} of ${game.total_words} words${reached ? ` · ${reached}` : ""}`;
  byTestId("over-found").replaceChildren(...game.found.map((f) => wordItem(f.word, f.points)));
  const daily = game.mode === "daily";
  const missed = game.missed_words || [];
  document.getElementById("over-missed-head").textContent = `Missed words · ${missed.length}`;
  byTestId("missed").replaceChildren(...missed.map((w) => wordItem(w, wordPoints(w))));
  document.getElementById("over-missed-section").hidden = daily; // daily answers stay hidden until midnight UTC
  document.getElementById("over-hidden").hidden = !daily;
  if (daily) byTestId("over-answers-note").textContent = answersNote();
  const loaded = daily || streakFor !== game.game_id ? loadStats() : null;
  streakFor = game.game_id;
  overStreak = 0;
  const over = game;
  if (daily) {
    loaded.then((data) => {
      renderStats(byTestId("stats-over"), data);
      if (game !== over || document.getElementById("screen-over").hidden) return; // the player has moved on
      const streak = data ? data.current_streak : 0;
      overStreak = streak;
      setText(byTestId("over-streak"), streak ? daysText(streak) : "");
      showNextDaily(); // again, now on the server's clock
    });
  }
  byTestId("over-note").hidden = !daily;
  byTestId("past-answers-over").hidden = game.mode === "free"; // a replayed day leads back to the archive
  byTestId("share").hidden = !daily;
  byTestId("over-streak").textContent = "";
  nextReady = false;
  byTestId("new-game").textContent = "New game";
  showScreen("over");
  if (daily) showNextDaily();
}

function flashRejected(tiles) {
  for (const [row, col] of tiles) {
    const tile = grid.querySelector(`.tile[data-row="${row}"][data-col="${col}"]`);
    tile.dataset.state = "rejected";
  }
  return new Promise((resolve) => setTimeout(() => {
    for (const tile of grid.querySelectorAll('.tile[data-state="rejected"]')) tile.dataset.state = "default";
    resolve();
  }, REJECT_MS));
}
