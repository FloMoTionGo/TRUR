// Feedback when a word lands (tasks/todo.md U2): the word's tiles pop in pick order, the score counts up,
// a rank or a daily win throws a few small blocks, and phones give a short buzz. None of it blocks input,
// and under prefers-reduced-motion none of it happens: values are simply set.

const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
const coarse = window.matchMedia("(hover: none) and (pointer: coarse)");

const POP_MS = 180;     // one tile's pop (app.css: tile-pop)
const POP_SPREAD = 120; // from the first tile's start to the last one's: about 300 ms in all
const COUNT_MS = 350;
const BURST_MS = 700;   // app.css: burst-fly
const PIECES = 12;

// tiles: the word's tile elements in pick order. They stay ordinary buttons while they pop.
export function popTiles(tiles) {
  if (reduced.matches) return;
  const step = tiles.length > 1 ? Math.min(40, POP_SPREAD / (tiles.length - 1)) : 0;
  tiles.forEach((tile, i) => {
    tile.style.setProperty("--pop-delay", `${Math.round(i * step)}ms`);
    tile.dataset.pop = tile.dataset.pop === "a" ? "b" : "a"; // a/b restarts it on a tile that is still popping
  });
  setTimeout(() => {
    for (const tile of tiles) {
      delete tile.dataset.pop;
      tile.style.removeProperty("--pop-delay");
    }
  }, POP_MS + POP_SPREAD + 50);
}

// Shows `to` in el. With animate it counts up from the number shown; otherwise, and whenever the
// number would go down, it is set at once.
const counts = new WeakMap(); // el → { shown, target, frame }
export function setCount(el, to, animate) {
  let c = counts.get(el);
  if (!c) counts.set(el, c = { shown: Number(el.textContent) || 0, target: null, frame: 0 });
  if (c.target === to) return; // already there, or on its way
  cancelAnimationFrame(c.frame);
  c.target = to;
  const from = c.shown;
  if (!animate || reduced.matches || to <= from) {
    c.shown = to;
    el.textContent = String(to);
    return;
  }
  const start = performance.now();
  const tick = (now) => {
    const t = Math.min(1, (now - start) / COUNT_MS);
    c.shown = Math.round(from + (to - from) * (1 - (1 - t) ** 2)); // ease-out
    el.textContent = String(c.shown);
    if (t < 1) c.frame = requestAnimationFrame(tick);
  };
  c.frame = requestAnimationFrame(tick);
}

// A few small blocks fly out of `from` (the rank block, the Found button, the won banner). They live in
// a layer over the app that takes no clicks, and are gone after BURST_MS.
export function burst(from) {
  if (reduced.matches || !from || !from.checkVisibility()) return;
  const app = document.getElementById("app");
  const box = app.getBoundingClientRect();
  const origin = from.getBoundingClientRect();
  const layer = document.createElement("div");
  layer.className = "burst";
  layer.setAttribute("aria-hidden", "true");
  for (let i = 0; i < PIECES; i += 1) {
    const piece = document.createElement("span");
    const angle = (i / PIECES) * 2 * Math.PI + Math.random() * 0.5;
    const reach = 40 + Math.random() * 50;
    piece.style.setProperty("--x", `${origin.left - box.left + origin.width * Math.random()}px`);
    piece.style.setProperty("--y", `${origin.top - box.top + origin.height / 2}px`);
    piece.style.setProperty("--dx", `${Math.round(Math.cos(angle) * reach)}px`);
    piece.style.setProperty("--dy", `${Math.round(Math.sin(angle) * reach - 20)}px`);
    piece.style.setProperty("--turn", `${Math.round(Math.random() * 360 - 180)}deg`);
    layer.append(piece);
  }
  app.append(layer);
  setTimeout(() => layer.remove(), BURST_MS + 50);
}

// Phones: a 10 ms tick for an accepted word, a longer double buzz for a rejected one.
export function buzz(kind) {
  if (reduced.matches || !coarse.matches || !navigator.vibrate) return;
  navigator.vibrate(kind === "accepted" ? 10 : [30, 40, 30]);
}
