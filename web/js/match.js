// Multiplayer (docs/multiplayer.md): the queue, the 3-2-1, the match, the creativity vote and the results.
// Live updates come from js/stream.js. All text goes in with textContent (S8, M6).

import { api, ApiError } from "./api.js";
import { startGame } from "./game.js";
import { buildGrid, fitGrid, observeGrid } from "./grid.js";
import { agreeToHints, chooseHints, hintsText, markWord, paintHints, setLegend, toldHints } from "./hints.js";
import { showScreen } from "./screens.js";
import { openStream } from "./stream.js";
import { createTray } from "./tray.js";

const $ = (id) => document.getElementById(id);
const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);

const grid = $("m-grid");
const POPUP_MS = 3500;     // popups stay at least 3 s (TS §6, step M6)
const MAX_POPUPS = 4;
const REJECT_MS = 420;
const WARNING_MS = 10000;  // the 10-s warning (§3.1)
const MIN_TILES = 2;
const RANK_POINTS = [5, 3, 1];
const RANK_NAMES = ["1st", "2nd", "3rd"];
const rankLabel = (i) => `${RANK_NAMES[i]} · ${RANK_POINTS[i]} ${RANK_POINTS[i] === 1 ? "point" : "points"}`;
const RESULTS_LINK = /^#match\/([0-9a-f-]{36})$/;
// The phases a stream belongs to; "message" and "results" have none.
const ACTIVE = new Set(["queued", "forming", "countdown", "running", "voting"]);

let phase = "idle";   // idle | queued | forming | countdown | running | voting | results | message
let stream = null;
let match = null;     // { id, players, word1, word2, pct: [row][col], locked: Set("r,c"), found: [], showcase }
let queue = null;     // { waiting, players: [{ nickname, ready, you }], open, hints }: the lobby as the server sends it
let startsAt = null;
let endsAt = null;
let selection = [];   // [[row, col], …] in click order
let busy = false;
let builtFor = null;  // the match whose grid is on screen: a reconnect repaints instead of rebuilding
let warned = false;
let vote = null;      // { matchId, candidates, ranking: [id], sent, endsAt, progress }
let cancelTo = null;  // where Cancel in the queue leads: the welcome screen, or null for a solo game (Multi pressed in the header)

observeGrid(grid);

// Times arrive relative (…_in_ms) and are pinned to this page's clock, so the device's clock setting
// doesn't matter (§6.4).
const at = (ms) => (ms === null || ms === undefined ? null : performance.now() + ms);
const msLeft = (t) => (t === null ? 0 : Math.max(0, t - performance.now()));
const secondsLeft = (t) => Math.ceil(msLeft(t) / 1000);
const clockText = (t) => {
  const s = secondsLeft(t);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

function setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

const regions = { status: $("sr-status"), alert: $("sr-alert") };
function announce(kind, text) {
  regions[kind].textContent = "";
  requestAnimationFrame(() => { regions[kind].textContent = text; });
}

function markMode() {
  for (const button of document.querySelectorAll(".modes button")) {
    if (button.dataset.mode === "match") button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function show(name) {
  if ($(`screen-${name}`).hidden) showScreen(name);
  markMode();
}

const errorText = (err) => (err instanceof ApiError ? err.message : "Something went wrong.");

// --- entry points (main.js) ---

// The Multi button: come back to the queue or match this player is already in, or join the queue. Whoever
// finds it empty opens the next match and chooses its hints; whoever finds a match forming is shown its
// hints first, and joining is agreeing to them (H1). Backing out leaves the player where they were.
export async function openMatch(back = cancelTo) {
  cancelTo = back;
  for (let tries = 0; tries < 3; tries += 1) {
    let view;
    try {
      view = await api.matchCurrent();
    } catch (err) {
      markMode();
      return showJoinError(err);
    }
    if (view.state !== "idle") {
      markMode();
      applyView(view);
      if (ACTIVE.has(phase)) connect();
      return;
    }
    const names = view.forming
      ? await agreeToHints(view.forming)
      : await chooseHints("match", "You open the next match: players who join see your choice first and agree by joining.");
    if (names === null) return;
    try {
      view = await api.matchQueue(names);
    } catch (err) {
      if (err instanceof ApiError && (err.code === "hints_differ" || err.code === "in_match")) continue; // it changed meanwhile: look again
      markMode();
      return showJoinError(err);
    }
    markMode();
    applyView(view);
    if (ACTIVE.has(phase)) connect();
    return;
  }
  markMode();
  showMessage("Couldn’t join", "The waiting match kept changing. Try again.");
}

function showJoinError(err) {
  if (err instanceof ApiError && err.code === "server_busy") return showMessage("Server busy", "Try again later.");
  if (err instanceof ApiError && err.code === "rate_limited") {
    return showMessage("Too many tries", "You joined the queue a lot this hour. Try again later.");
  }
  return showMessage("Couldn’t join", errorText(err));
}

// At boot: a results link (#match/<id>), or a match or queue this player is still in after a reload.
export async function resumeMatch(back) {
  cancelTo = back;
  const link = RESULTS_LINK.exec(location.hash);
  if (link) {
    await openResults(link[1]);
    return true;
  }
  let view;
  try {
    view = await api.matchCurrent();
  } catch {
    return false;
  }
  if (view.state === "idle") return false;
  applyView(view);
  connect();
  return true;
}

// Free or Daily pressed: leave the queue. Inside a match nothing changes on the server: the player can
// come back with Multi until it ends (§4).
export async function leaveMatch() {
  const queued = phase === "queued";
  closeStream();
  phase = "idle";
  forgetLink();
  if (queued) {
    try {
      await api.matchLeave();
    } catch {
      // the queue drops a player without a stream after 10 s anyway
    }
  }
}

async function openResults(id) {
  markMode();
  try {
    showResults(await api.matchResults(id));
  } catch {
    forgetLink();
    showMessage("Results not found", "Only the players of a match can open its results.");
  }
}

function forgetLink() {
  if (RESULTS_LINK.test(location.hash)) history.replaceState(null, "", location.pathname + location.search);
}

// --- the stream ---

function connect() {
  closeStream();
  stream = openStream({ onEvent, onLost: resync });
}

function closeStream() {
  if (stream) stream.close();
  stream = null;
}

// The stream ended without a terminal event: a restart, a deploy, or a phone that slept. Ask the server
// where this player stands (§6.5).
async function resync() {
  stream = null;
  if (!ACTIVE.has(phase)) return;
  let view;
  try {
    view = await api.matchCurrent();
  } catch {
    return showMessage("Connection lost", "Can’t reach the server. Press Multi to try again.");
  }
  if (view.state !== "idle") {
    applyView(view);
    return connect();
  }
  if (phase === "queued") return showMessage("Out of the queue", "You were taken out of the queue. Press Multi to join again.");
  if (match && (phase === "running" || phase === "voting")) {
    try {
      return showResults(await api.matchResults(match.id)); // it ended while the stream was away
    } catch {
      // not saved: the server restarted and the match is gone
    }
  }
  return showMessage("Match cancelled", "The server restarted, so this match was called off.");
}

// Phones stop the stream when the screen locks; rebuild from a fresh snapshot when the page is back.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && ACTIVE.has(phase) && !(stream && stream.isOpen())) resync();
});

function onEvent(name, data) {
  switch (name) {
    case "snapshot":
      return applyView(data);
    case "queue":
      queue = data;
      return renderLobby(true);
    case "queue_timeout":
      return queue && queue.open
        ? showMessage("Taken out of the lobby", "You didn’t press Ready for 2 minutes. Join again whenever you like.")
        : showMessage("No other players right now", "Nobody else joined within 2 minutes. Try again later, or play solo.");
    case "server_busy":
      return showMessage("Server busy", "Try again later.");
    case "match_found":
      match = matchFor(data.match_id, data.players, data.hints);
      phase = "countdown";
      startsAt = at(data.starts_in_ms);
      announce("status", `Match found: ${data.players.join(", ")}.`);
      return renderLobby();
    case "match_cancelled":
      return showMessage("Match cancelled", "No board could be picked for this match. Try again.");
    case "start":
      match.hintGrids = data.hint_grids || null;
      return startPlay(data.word1, data.word2, null, data.ends_in_ms);
    case "tiles":
      return applyChanges(data.changes);
    case "found":
      return popup("other", `${data.nickname} found a ${data.letters}-letter word`);
    case "showcase":
      return popup("other", `${data.nickname} set a showcase word`);
    case "warning":
      endsAt = at(data.ends_in_ms);
      return warn();
    case "voting":
      return showVote(data.candidates, data.ends_in_ms, false);
    case "voted":
      if (vote) vote.progress = data;
      return renderVote();
    case "end":
      return showResults(data);
    case "replaced":
      return showMessage("Multiplayer is open in another tab", "Play on there, or reload this page to play here.");
    default:
      return undefined;
  }
}

// A MatchView (§6.4), from POST /queue, GET /current or the stream's snapshot.
function applyView(view) {
  const m = view.match;
  switch (view.state) {
    case "queued":
      phase = "queued";
      queue = view.queue;
      return renderLobby();
    case "forming":
      phase = "forming";
      match = matchFor(m.match_id, m.players, m.hints);
      return renderLobby();
    case "countdown":
      phase = "countdown";
      match = matchFor(m.match_id, m.players, m.hints);
      startsAt = at(m.starts_in_ms);
      return renderLobby();
    case "running":
    case "voting":
      match = matchFor(m.match_id, m.players, m.hints);
      match.hintGrids = m.hint_grids || null;
      match.locked = new Set(m.locked.map(([row, col]) => `${row},${col}`));
      match.found = m.found;
      match.showcase = m.showcase;
      if (view.state === "running") return startPlay(m.word1, m.word2, m.pct, m.ends_in_ms);
      match.word1 = m.word1;
      match.word2 = m.word2;
      return showVote(m.vote.candidates, m.vote.ends_in_ms, m.vote.voted);
    default:
      return showMessage("Not in a match", "Press Multi to join the queue.");
  }
}

function matchFor(id, players, hints = []) {
  if (match && match.id === id) return { ...match, players, hints };
  return { id, players, hints, hintGrids: null, word1: null, word2: null, pct: null, locked: new Set(), found: [], showcase: null };
}

// "Hints: numbers, start pairs marked." under the queue and the 3-2-1, so everyone knows what they play with
const hintsLine = (names) => (names && names.length ? ` Hints: ${hintsText(names)}.` : "");

// --- queue, match found and 3-2-1 ---

// Who is in the lobby and what it waits for. Nothing counts down here: the match starts when everyone is ready.
function lobbyWords() {
  const me = queue.players.find((p) => p.you);
  const waitingFor = queue.players.filter((p) => !p.ready && !p.you).map((p) => p.nickname);
  if (!me) return ["This match is full", "You are next in line: when these players start, you can get ready for the match after."];
  if (!queue.open) return ["Looking for players…", "Waiting for a second player. You start together, once everyone is ready."];
  if (!me.ready) return ["Ready to start?", `The match starts when ${queue.players.length === 2 ? "both" : `all ${queue.players.length}`} players are ready.`];
  return ["You’re ready", waitingFor.length ? `Waiting for ${listText(waitingFor)}.` : "Everyone is ready."];
}

const listText = (names) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);

// The players' names; in the lobby each with whether they are ready, in words as well as colour.
function renderPlayers(list) {
  const root = $("lobby-players");
  const key = JSON.stringify(list);
  root.hidden = list.length === 0;
  if (root.dataset.players === key) return;
  root.dataset.players = key;
  root.replaceChildren(...list.map((p) => {
    const li = document.createElement("li");
    li.textContent = p.you ? `${p.nickname} (you)` : p.nickname;
    if (p.ready !== undefined) {
      li.dataset.ready = String(p.ready);
      const state = document.createElement("span");
      state.textContent = p.ready ? "ready" : "not ready";
      li.append(" ", state);
    }
    return li;
  }));
}

function renderLobby(changed = false) {
  const title = $("lobby-title");
  const text = $("lobby-text");
  const count = $("lobby-count");
  const cancel = $("lobby-cancel");
  const ready = $("lobby-ready");
  $("lobby-again").hidden = true;
  if (phase === "queued") {
    const [head, line] = lobbyWords();
    if (changed && text.textContent !== line + hintsLine(queue.hints)) announce("status", `${head} ${line}`);
    setText(title, head);
    setText(text, line + hintsLine(queue.hints));
    count.hidden = true;
    renderPlayers(queue.players.length > 1 ? queue.players : []);
    cancel.hidden = false;
    setText(cancel, "Cancel");
    const me = queue.players.find((p) => p.you);
    ready.hidden = !queue.open;
    setText(ready, me && me.ready ? "I’m not ready" : "Ready");
    ready.classList.toggle("button-primary", !(me && me.ready));
  } else {
    setText(title, "Match found");
    renderPlayers(match.players.map((nickname) => ({ nickname })));
    cancel.hidden = true; // the players are fixed now (§4)
    ready.hidden = true;
    if (phase === "countdown") {
      const s = secondsLeft(startsAt);
      count.hidden = false;
      setText(count, s > 0 ? String(s) : "GO");
      setText(text, `The grid appears at GO. 3 minutes, then a vote on showcase words.${hintsLine(match.hints)}`);
    } else {
      count.hidden = true;
      setText(text, "Picking a board…");
    }
  }
  show("lobby");
}

// The answer isn't drawn: the stream brings every change in order, this one included, and an answer that
// arrives after a later change would put the lobby back.
let sendingReady = false;
$("lobby-ready").addEventListener("click", async () => {
  const me = queue.players.find((p) => p.you);
  if (!me || sendingReady) return;
  sendingReady = true;
  try {
    await api.matchReady(!me.ready);
  } catch (err) {
    setText($("lobby-text"), errorText(err));
    announce("alert", errorText(err));
  } finally {
    sendingReady = false;
  }
});

function showMessage(title, text) {
  closeStream();
  phase = "message";
  setText($("lobby-title"), title);
  setText($("lobby-text"), text);
  $("lobby-count").hidden = true;
  $("lobby-players").hidden = true;
  $("lobby-ready").hidden = true;
  $("lobby-cancel").hidden = false;
  setText($("lobby-cancel"), "Play solo");
  $("lobby-again").hidden = false;
  show("lobby");
  announce("status", `${title}. ${text}`);
}

$("lobby-cancel").addEventListener("click", async () => {
  const back = phase === "queued" ? cancelTo : null; // on the notes the same button says "Play solo"
  await leaveMatch();
  if (back) return back();
  try {
    await startGame("free");
  } catch (err) {
    showMessage("Couldn’t start a game", errorText(err));
  }
});
$("lobby-again").addEventListener("click", () => openMatch());

// --- the match ---

const renderTray = createTray(document.getElementById("m-chips"), (order) => {
  selection = order.map((id) => id.split(",").map(Number));
  render();
});

const pairOf = ([row, col]) => match.word1[col] + match.word2[row];
const key = (row, col) => `${row},${col}`;
const selectedIndex = (row, col) => selection.findIndex(([r, c]) => r === row && c === col);

function startPlay(word1, word2, pct, endsInMs) {
  phase = "running";
  match.word1 = word1;
  match.word2 = word2;
  match.pct = pct || [...word2].map(() => [...word1].map(() => 100));
  endsAt = at(endsInMs);
  warned = false;
  selection = [];
  busy = false;
  if (builtFor !== match.id) {
    buildGrid(grid, word1, word2);
    builtFor = match.id;
    $("m-popups").replaceChildren();
    delete $("m-timer").dataset.warning;
  }
  render();
  show("match");
  fitGrid(grid); // built while hidden; on phones it can only be measured now
  renderTimer();
  if (!pct) announce("status", `Go! ${word1} across, ${word2} down. 3 minutes.`);
}

function paintTile(tile) {
  const row = Number(tile.dataset.row);
  const col = Number(tile.dataset.col);
  const pct = match.pct[row][col];
  const locked = match.locked.has(key(row, col));
  const on = selectedIndex(row, col) >= 0;
  tile.dataset.pct = String(pct);
  tile.style.setProperty("--pct", String(pct));
  tile.dataset.faded = String(pct <= 50);
  if (pct < 100) tile.dataset.label = `${pct}%`;
  else delete tile.dataset.label;
  tile.dataset.locked = String(locked);
  if (locked) tile.setAttribute("aria-disabled", "true");
  else tile.removeAttribute("aria-disabled");
  if (tile.dataset.state !== "rejected") tile.dataset.state = on ? "selected" : "default";
  tile.setAttribute("aria-pressed", String(on));
  const told = toldHints(tile);
  const hint = told ? `, ${told}` : "";
  tile.setAttribute("aria-label", `${tile.dataset.pair}, ${pct} percent${locked ? ", used by you" : ""}${hint}`);
}

function wordList(words) {
  return words.map((word) => {
    const li = document.createElement("li");
    li.textContent = word;
    return li;
  });
}

function render() {
  if (!match || !match.word1) return;
  paintHints(grid, match.hints || [], match.hintGrids || null); // before the tiles: their names tell the hints
  setLegend(byTestId("m-legend-open"), match.hintGrids ? match.hints : []);
  markWord(grid, phase === "running" ? selection : []);
  for (const tile of grid.querySelectorAll(".tile")) paintTile(tile);
  renderTray(selection.map((t) => ({ id: t.join(), text: pairOf(t) })), busy || phase !== "running");
  const word = selection.map(pairOf).join("");
  const preview = $("m-preview");
  preview.dataset.empty = String(!word);
  const touch = window.matchMedia("(hover: none) and (pointer: coarse)").matches;
  setText(preview, word ? `→ ${word}` : touch ? "Tap tiles to build a word" : "Click tiles to build a word");

  const open = phase === "running";
  byTestId("m-submit").disabled = busy || !open || selection.length < MIN_TILES;
  byTestId("m-showcase-button").disabled = busy || !open || selection.length < MIN_TILES;
  byTestId("m-clear").disabled = busy || selection.length === 0;

  $("m-found-list").replaceChildren(...wordList(match.found));
  byTestId("m-showcase-box").hidden = !match.showcase;
  setText($("m-showcase"), match.showcase || "");
  const strip = match.found.length ? `Your words: ${match.found.join(" · ")}` : "Your words appear here";
  setText($("m-words"), match.showcase ? `${strip} · Showcase: ${match.showcase}` : strip);
}

function renderTimer() {
  const left = msLeft(endsAt);
  setText($("m-timer"), clockText(endsAt));
  if (left <= WARNING_MS && !warned) warn();
  if (left === 0 && phase === "running") setText($("m-preview"), "Time’s up. Counting the words…");
}

function warn() {
  if (warned || phase !== "running") return;
  warned = true;
  $("m-timer").dataset.warning = "true";
  popup("warning", "10 seconds left");
}

function applyChanges(changes) {
  if (!match || !match.pct) return;
  for (const { row, col, pct } of changes) {
    match.pct[row][col] = pct;
    const tile = grid.querySelector(`.tile[data-row="${row}"][data-col="${col}"]`);
    if (tile) paintTile(tile);
  }
}

function lock(tiles) {
  for (const [row, col] of tiles) match.locked.add(key(row, col));
}

grid.addEventListener("click", (event) => {
  const tile = event.target.closest(".tile");
  if (!tile || phase !== "running" || busy) return;
  const row = Number(tile.dataset.row);
  const col = Number(tile.dataset.col);
  if (match.locked.has(key(row, col))) return popup("note", `You already used ${tile.dataset.pair}`, "Each tile once per player; the others still can.");
  const i = selectedIndex(row, col);
  selection = i >= 0 ? selection.filter((_, j) => j !== i) : [...selection, [row, col]];
  return render();
});

byTestId("m-clear").addEventListener("click", () => {
  selection = [];
  render();
});
byTestId("m-submit").addEventListener("click", () => send("word"));
byTestId("m-showcase-button").addEventListener("click", () => send("showcase"));

async function send(kind) {
  if (busy || phase !== "running" || selection.length < MIN_TILES) return;
  const tiles = selection;
  busy = true;
  render();
  try {
    if (kind === "showcase") {
      const result = await api.matchShowcase(match.id, tiles);
      lock(tiles);
      match.showcase = result.word;
      popup("note", `Showcase word: ${result.word}`, "No points now. After play the others vote on it.");
    } else {
      const result = await api.matchSubmit(match.id, tiles);
      if (result.status === "accepted") {
        lock(tiles);
        match.found = [...match.found, result.word];
        if (result.hint_grids) match.hintGrids = result.hint_grids; // one word fewer for this player to find
        applyChanges(result.changes);
        announce("status", `${result.word} accepted.`);
      } else if (result.status === "duplicate") {
        popup("note", `${result.word} is already in your list`, "No points this time.");
      } else {
        popup("rejected", `${result.word} isn’t in the dictionary`, "No penalty. Try another word.");
        await shake(tiles);
      }
    }
  } catch (err) {
    const code = err instanceof ApiError ? err.code : "";
    if (code === "rate_limited") popup("note", "Not so fast", "Wait half a second between words.");
    else if (code === "tile_locked") popup("note", "You already used one of these tiles");
    else if (code === "match_not_running") popup("note", "Play is over", "That word came too late.");
    else popup("rejected", "Couldn’t send", errorText(err));
  } finally {
    selection = [];
    busy = false;
    render();
  }
}

function shake(tiles) {
  for (const [row, col] of tiles) {
    grid.querySelector(`.tile[data-row="${row}"][data-col="${col}"]`).dataset.state = "rejected";
  }
  return new Promise((resolve) => setTimeout(() => {
    for (const tile of grid.querySelectorAll('.tile[data-state="rejected"]')) tile.dataset.state = "default";
    resolve();
  }, REJECT_MS));
}

// The popup stack: others' finds, notes and rejects. Docked beside the grid on desktop and over the
// action area on phones, never over the grid (§8).
function popup(kind, title, body = "") {
  const list = $("m-popups");
  const item = document.createElement("li");
  item.className = "popup";
  item.dataset.kind = kind;
  const head = document.createElement("strong");
  head.textContent = title;
  item.append(head);
  if (body) {
    const text = document.createElement("span");
    text.textContent = body;
    item.append(text);
  }
  list.append(item);
  while (list.childElementCount > MAX_POPUPS) list.firstElementChild.remove();
  announce(kind === "rejected" ? "alert" : "status", body ? `${title}. ${body}` : title);
  setTimeout(() => item.remove(), POPUP_MS);
}

// --- the creativity vote (§3.7) ---

function showVote(candidates, endsInMs, voted) {
  phase = "voting";
  if (!vote || vote.matchId !== match.id) {
    vote = { matchId: match.id, candidates, ranking: [], sent: voted, endsAt: null, progress: null };
  } else {
    vote.candidates = candidates;
    vote.sent = vote.sent || voted;
  }
  vote.endsAt = at(endsInMs);
  delete $("m-timer").dataset.warning; // the timer now counts the vote
  renderVote();
  show("vote");
  renderVoteTimer();
}

const slotsFor = () => Math.min(3, vote.candidates.length);

function renderVote() {
  if (!vote || phase !== "voting") return;
  const slots = slotsFor();
  setText($("vote-sub"), vote.sent
    ? "Your vote is in."
    : `Rank up to ${slots} of the others’ showcase words. Tap them in order: 1st gets 5 points, 2nd 3, 3rd 1. Names stay hidden until the results.`);
  $("vote-cands").replaceChildren(...vote.candidates.map((c) => {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "cand";
    button.dataset.candidate = c.id;
    const rank = vote.ranking.indexOf(c.id);
    button.setAttribute("aria-pressed", String(rank >= 0));
    button.disabled = vote.sent;
    const word = document.createElement("span");
    word.textContent = c.word;
    button.append(word);
    if (rank >= 0) {
      const badge = document.createElement("span");
      badge.className = "cand-rank";
      badge.textContent = rankLabel(rank); // phones show no slots: the button carries its rank
      button.append(badge);
    }
    li.append(button);
    return li;
  }));
  $("vote-slots").replaceChildren(...RANK_POINTS.slice(0, slots).map((_, i) => {
    const li = document.createElement("li");
    li.className = "slot";
    const id = vote.ranking[i];
    li.dataset.filled = String(Boolean(id));
    const label = document.createElement("span");
    label.className = "slot-label";
    label.textContent = rankLabel(i);
    const word = document.createElement("strong");
    word.textContent = id ? vote.candidates.find((c) => c.id === id).word : "–";
    li.append(label, word);
    return li;
  }));
  byTestId("vote-send").disabled = busy || vote.sent || vote.ranking.length === 0;
  byTestId("vote-reset").disabled = busy || vote.sent || vote.ranking.length === 0;
  const progress = vote.progress ? ` (${vote.progress.voted} of ${vote.progress.of} voted)` : "";
  setText($("vote-status"), vote.error
    || (vote.sent ? `Waiting for the others${progress}…` : progress ? `Voted so far${progress}` : ""));
}

function renderVoteTimer() {
  if (vote && phase === "voting") setText($("m-timer"), clockText(vote.endsAt));
}

$("vote-cands").addEventListener("click", (event) => {
  const button = event.target.closest(".cand");
  if (!button || !vote || vote.sent || busy) return;
  const id = button.dataset.candidate;
  if (vote.ranking.includes(id)) vote.ranking = vote.ranking.filter((r) => r !== id);
  else if (vote.ranking.length < slotsFor()) vote.ranking = [...vote.ranking, id];
  renderVote();
});

byTestId("vote-reset").addEventListener("click", () => {
  if (!vote || vote.sent) return;
  vote.ranking = [];
  renderVote();
});

byTestId("vote-send").addEventListener("click", async () => {
  if (!vote || vote.sent || busy || vote.ranking.length === 0) return;
  busy = true;
  vote.error = "";
  renderVote();
  try {
    await api.matchVote(match.id, vote.ranking);
    vote.sent = true;
    announce("status", "Vote sent.");
  } catch (err) {
    if (err instanceof ApiError && err.code === "already_voted") vote.sent = true;
    else {
      vote.error = errorText(err);
      announce("alert", vote.error);
    }
  } finally {
    busy = false;
    renderVote();
  }
});

// --- results (§3.1 step 8): also opened from the #match/<id> link ---

function showResults(res) {
  closeStream();
  phase = "results";
  history.replaceState(null, "", `#match/${res.match_id}`);
  const total = `${res.total_words} ${res.total_words === 1 ? "word" : "words"}`;
  setText($("res-sub"), `${res.word1} × ${res.word2} · ${total} on the board`);
  $("res-players").replaceChildren(...res.players.map(playerItem));
  const missed = res.missed_words || [];
  setText($("res-missed-head"), `Words nobody found · ${missed.length}`);
  $("res-missed").replaceChildren(...wordList(missed));
  $("res-missed").closest("section").hidden = missed.length === 0;
  show("results");
  markMore();
  const winner = res.players.find((p) => p.place === 1);
  if (winner) announce("status", `Results. ${winner.nickname} wins with ${winner.score} points.`);
}

// "More below" over the results' lower edge while the list runs on under the fold (U5).
const resMain = document.querySelector(".res-main");
function markMore() {
  resMain.dataset.more = String(resMain.scrollHeight - resMain.scrollTop - resMain.clientHeight > 4);
}
resMain.addEventListener("scroll", markMore, { passive: true });
new ResizeObserver(markMore).observe(resMain);

function playerItem(p) {
  const li = document.createElement("li");
  li.className = "res-player";
  li.dataset.place = String(p.place);
  const row = document.createElement("div");
  row.className = "res-row";
  for (const [cls, text] of [["res-place", String(p.place)], ["res-name", p.nickname], ["res-score", String(p.score)]]) {
    const span = document.createElement("span");
    span.className = cls;
    span.textContent = text;
    row.append(span);
  }
  const bonus = p.showcase ? p.showcase.bonus : 0;
  const detail = document.createElement("p");
  detail.className = "res-detail";
  detail.textContent = `${p.word_score} from words · +${bonus} vote bonus`;
  const showcase = document.createElement("p");
  showcase.className = "res-detail";
  showcase.dataset.testid = "res-showcase";
  showcase.textContent = p.showcase
    ? `Showcase ${p.showcase.word} · ${p.showcase.votes} vote points → +${p.showcase.bonus}`
    : "No showcase word";
  const words = document.createElement("ul");
  words.className = "res-words";
  words.append(...p.words.map((w) => {
    const item = document.createElement("li");
    const name = document.createElement("span");
    const pts = document.createElement("span");
    name.textContent = w.word;
    pts.className = "pts";
    pts.textContent = String(w.points);
    item.append(name, pts);
    return item;
  }));
  li.append(row, detail, showcase, words);
  return li;
}

byTestId("res-again").addEventListener("click", () => {
  forgetLink();
  openMatch();
});
byTestId("res-solo").addEventListener("click", async () => {
  await leaveMatch();
  try {
    await startGame("free");
  } catch (err) {
    showMessage("Couldn’t start a game", errorText(err));
  }
});

// --- one clock for the lobby, the match and the vote ---

setInterval(() => {
  if (phase === "countdown") renderLobby();
  else if (phase === "running") renderTimer();
  else if (phase === "voting") renderVoteTimer();
}, 250);
