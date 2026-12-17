// Hints (tasks/todo.md H1): what a player may switch on when starting a free game, a replayed day or a
// match, and how the grid shows them. The server sends a number per tile for the words still to find
// (trur/hints.py); this module draws them and never works anything out about the words itself.
//
//   shade   each tile's colour runs from pale (no word) to strong (most words)
//   grey    pairs no word still uses are grey
//   counts  the number in the tile's corner
//   starts  an orange border where a word still to find starts
//   words   the first tile picked shows the tiles of its longest word still to find, joined by a line
//
// The choice is made in a dialog before the game starts and remembered in this browser. During the game
// a "Legend" button opens what the marks mean; nothing of it is on screen otherwise.

export const HINT_NAMES = ["shade", "grey", "counts", "starts", "words"];
const LABELS = {
  shade: "colour gradient",
  grey: "unused pairs grey",
  counts: "numbers",
  starts: "start pairs marked",
  words: "word hints",
};
const STORE_KEY = "trur-hints";
const byTestId = (id) => document.querySelector(`[data-testid="${id}"]`);

// "numbers, start pairs marked", or "no hints"
export const hintsText = (names) => (names.length ? names.map((n) => LABELS[n]).join(", ") : "no hints");

// --- the shade: one ramp per theme, and the letter colour that reads best on each step ---

const RAMP = {
  light: { lo: [221, 228, 190], hi: [50, 60, 22] },
  dark: { lo: [56, 65, 32], hi: [190, 210, 110] },
};
const INKS = [[255, 255, 255], [0, 0, 0]];
const lum = (rgb) => {
  const [r, g, b] = rgb.map((v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const css = (rgb) => `rgb(${rgb.map(Math.round).join(" ")})`;
const isDark = () => document.documentElement.classList.contains("is-dark");

export function shade(share) {
  const { lo, hi } = RAMP[isDark() ? "dark" : "light"];
  const bg = lo.map((v, i) => v + (hi[i] - v) * share);
  const ink = INKS.reduce((best, c) => (contrast(c, bg) > contrast(best, bg) ? c : best));
  return { bg: css(bg), ink: css(ink), edge: css(bg.map((v) => v * 0.72)) };
}

// --- the grid ---

const painted = new Map(); // grid element → { names, grids }, so a theme change can repaint

// Draw the hints on a grid built by js/grid.js. `grids` is the server's hint_grids, or null without hints.
export function paintHints(grid, names, grids) {
  const on = new Set(grids ? names : []);
  painted.set(grid, { names, grids });
  for (const name of HINT_NAMES) grid.dataset[`hint${name[0].toUpperCase()}${name.slice(1)}`] = String(on.has(name));
  for (const tile of grid.querySelectorAll(".tile")) {
    const row = Number(tile.dataset.row);
    const col = Number(tile.dataset.col);
    const count = grids && grids.counts ? grids.counts[row][col] : null;
    const first = grids && grids.starts ? grids.starts[row][col] : 0;
    if (count === null) delete tile.dataset.count;
    else tile.dataset.count = String(count);
    if (on.has("starts") && first > 0) tile.dataset.start = "true";
    else delete tile.dataset.start;

    let number = tile.querySelector(".hint-n");
    if (on.has("counts")) {
      if (!number) {
        number = document.createElement("span");
        number.className = "hint-n";
        number.setAttribute("aria-hidden", "true"); // told in the tile's description instead
        tile.append(number);
      }
      if (number.textContent !== String(count)) number.textContent = String(count);
    } else if (number) {
      number.remove();
    }

    if (on.has("shade")) {
      const s = shade(grids.max ? count / grids.max : 0);
      tile.style.setProperty("--hint-bg", s.bg);
      tile.style.setProperty("--hint-ink", s.ink);
      tile.style.setProperty("--hint-edge", s.edge);
    } else {
      for (const name of ["--hint-bg", "--hint-ink", "--hint-edge"]) tile.style.removeProperty(name);
    }

    const told = [];
    if (count !== null) told.push(count ? `in ${count} ${count === 1 ? "word" : "words"} still to find` : "in no word still to find");
    if (on.has("starts") && first > 0) told.push(`starts ${first}`);
    if (told.length) tile.dataset.hintText = told.join(", ");
    else delete tile.dataset.hintText;
  }
}

// --- word hints: the first tile picked stays the one hinted until nothing is picked ---

const anchors = new WeakMap(); // grid element → [row, col]
const drawn = new WeakMap();   // grid element → the hinted tiles, for a redraw when the grid is refitted
const observed = new WeakSet();
const SVG = "http://www.w3.org/2000/svg";

// Call with the picked tiles on every render, before the tiles are named.
export function markWord(grid, selection) {
  const words = painted.get(grid)?.grids?.words;
  if (!words || !selection.length) anchors.delete(grid);
  else if (!anchors.has(grid)) anchors.set(grid, selection[0]);
  const at = anchors.get(grid);
  const places = new Set(at ? words[at[0]][at[1]].map(([r, c]) => `${r},${c}`) : []);
  const tiles = [];
  for (const tile of grid.querySelectorAll(".tile")) {
    if (places.has(`${tile.dataset.row},${tile.dataset.col}`)) {
      tile.dataset.linked = "true";
      tiles.push(tile);
    } else {
      delete tile.dataset.linked;
    }
  }
  drawn.set(grid, tiles);
  drawLine(grid);
  if (!observed.has(grid)) {
    observed.add(grid);
    new ResizeObserver(() => drawLine(grid)).observe(grid);
  }
}

// Each tile joins the nearest one already joined (a shortest spanning tree), so the line shows which tiles
// belong together and nothing about their order. Its ends stop short of the letters.
function drawLine(grid) {
  grid.querySelector(".word-line")?.remove();
  const tiles = drawn.get(grid) || [];
  if (tiles.length < 2 || !tiles[0].offsetWidth) return;
  const centre = (t) => [t.offsetLeft + t.offsetWidth / 2, t.offsetTop + t.offsetHeight / 2];
  const [first, ...rest] = tiles.map(centre);
  const joined = [first];
  const clear = tiles[0].offsetWidth * 0.34;
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", "word-line");
  svg.setAttribute("aria-hidden", "true");
  while (rest.length) {
    let best = null;
    for (const [i, b] of rest.entries()) {
      for (const a of joined) {
        const length = Math.hypot(b[0] - a[0], b[1] - a[1]);
        if (!best || length < best.length) best = { i, a, b, length };
      }
    }
    const { i, a, b, length } = best;
    const x = ((b[0] - a[0]) / length) * clear;
    const y = ((b[1] - a[1]) / length) * clear;
    const line = document.createElementNS(SVG, "line");
    line.setAttribute("x1", a[0] + x);
    line.setAttribute("y1", a[1] + y);
    line.setAttribute("x2", b[0] - x);
    line.setAttribute("y2", b[1] - y);
    svg.append(line);
    joined.push(b);
    rest.splice(i, 1);
  }
  grid.append(svg);
}

// What a screen reader hears after a tile's letters.
export const toldHints = (tile) =>
  [tile.dataset.hintText, tile.dataset.linked && "in the hinted word"].filter(Boolean).join(", ");

// The shade's colours belong to the theme: repaint when it changes.
new MutationObserver(() => {
  for (const [grid, { names, grids }] of painted) if (grid.isConnected && grids) paintHints(grid, names, grids);
}).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });

// --- the choice, remembered in this browser ---

function stored() {
  try {
    const names = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    return Array.isArray(names) ? HINT_NAMES.filter((n) => names.includes(n)) : [];
  } catch {
    return []; // storage blocked or not JSON: start without hints
  }
}

function store(names) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(names));
  } catch {
    // not remembered, that's all
  }
}

const dialog = document.getElementById("hints");
const boxes = [...dialog.querySelectorAll("input[data-hint]")];
const go = byTestId("hints-go");
const cancel = byTestId("hints-cancel");
let settle = null; // resolves the open dialog's promise
let opener = null;

function ask({ title, text, goText, cancelText, names, fixed }) {
  if (dialog.open) return Promise.resolve(null);
  byTestId("hints-title").textContent = title;
  byTestId("hints-text").textContent = text;
  go.textContent = goText;
  cancel.textContent = cancelText;
  for (const box of boxes) {
    box.checked = names.includes(box.dataset.hint);
    box.disabled = fixed;
  }
  dialog.dataset.fixed = String(fixed);
  opener = document.activeElement;
  dialog.returnValue = "";
  dialog.showModal();
  go.focus();
  return new Promise((resolve) => { settle = resolve; });
}

dialog.addEventListener("close", () => {
  const chosen = dialog.returnValue === "go" ? boxes.filter((b) => b.checked).map((b) => b.dataset.hint) : null;
  if (chosen && dialog.dataset.fixed !== "true") store(chosen);
  if (opener instanceof HTMLElement && opener.isConnected) opener.focus(); // iOS doesn't return it by itself
  const done = settle;
  settle = null;
  if (done) done(chosen);
});
dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(""); }); // the backdrop
go.addEventListener("click", () => dialog.close("go"));
cancel.addEventListener("click", () => dialog.close(""));
byTestId("hints-close").addEventListener("click", () => dialog.close(""));

// Before a game starts: the four switches. Resolves to the chosen names, or null if the player backed out.
// `what` names the game: "free game", "replay of Sat 10 Oct", "match".
export function chooseHints(what, note, cancelText = "Cancel") {
  return ask({
    title: "Hints",
    text: `Switch on any help you want for this ${what}. Each one counts the words you have still to find. ${note}`,
    goText: "Start", cancelText, names: stored(), fixed: false,
  });
}

// A match is already forming: its hints were chosen by whoever opened it. Entering is agreeing to them.
// Resolves to those names, or null for "not now".
export function agreeToHints(forming) {
  const others = forming.waiting === 1 ? "1 player is" : `${forming.waiting} players are`;
  return ask({
    title: "Join this match?",
    text: `${others} waiting for a match with ${hintsText(forming.hints)}. Joining means playing with that.`,
    goText: "Join", cancelText: "Not now", names: forming.hints, fixed: true,
  });
}

// --- the legend: behind a button, and only when a hint is on ---

const legend = document.getElementById("legend");
const legendList = byTestId("legend-list");
let legendFrom = null;

function swatch(className, text = "") {
  const el = document.createElement("span");
  el.className = `legend-swatch ${className}`;
  el.textContent = text;
  return el;
}

const LEGEND = {
  shade: () => {
    const ramp = document.createElement("span");
    ramp.className = "legend-ramp";
    for (const share of [0, 0.25, 0.5, 0.75, 1]) {
      const step = swatch("legend-step");
      step.style.background = shade(share).bg;
      ramp.append(step);
    }
    return [ramp, "Colour: pale for a pair no word uses, stronger the more words still to find use it."];
  },
  grey: () => [swatch("legend-grey"), "Grey: no word still to find uses this pair."],
  counts: () => [swatch("legend-num", "3"), "Number: how many words still to find use this pair. It drops as you find them."],
  starts: () => [swatch("legend-start"), "Orange border: a word still to find starts with this pair."],
  words: () => [swatch("legend-line"), "Orange line: joins the tiles of the longest word (6+ letters) still to find "
    + "that uses your first pick. Not in word order."],
};

// Show `button` only for a game with hints; it opens the legend for exactly those.
export function setLegend(button, names) {
  button.hidden = names.length === 0;
  button.dataset.hints = names.join(" ");
}

function openLegend(button) {
  if (legend.open) return;
  legendList.replaceChildren(...button.dataset.hints.split(" ").filter(Boolean).map((name) => {
    const li = document.createElement("li");
    const [mark, text] = LEGEND[name]();
    const p = document.createElement("p");
    p.textContent = text;
    li.append(mark, p);
    return li;
  }));
  legendFrom = button;
  legend.showModal();
}

for (const button of document.querySelectorAll("[data-legend-open]")) button.addEventListener("click", () => openLegend(button));
legend.addEventListener("close", () => { if (legendFrom) legendFrom.focus(); legendFrom = null; });
legend.addEventListener("click", (event) => { if (event.target === legend) legend.close(); });
for (const button of legend.querySelectorAll("[data-legend-close]")) button.addEventListener("click", () => legend.close());
