// A daily result to share, without spoilers (tasks/todo.md L2): how the game went, and no word, letter
// or source word. Built in the browser from the game state the page already has, plus the number of
// answers of each length that the server sends once a daily game is over (`length_totals`).

import { dayLabel } from "./boards.js";
import { daysText } from "./stats.js";

// The ladder: one row per word length, the rows of 4, 6 and 8 letters as a bar of BAR squares that fills in
// proportion to the answers of that length found, and the row of 10 or more letters (the one that wins the
// day) as a single square.
const BAR = 8;
const SQUARE = { 4: "\u{1F7E9}", 6: "\u{1F7E8}", 8: "\u{1F7E7}", 10: "\u{1F7EA}" }; // green, yellow, orange, purple
const NOT_FOUND = "\u{2B1C}"; // white
const LABEL = { 4: "4\uFE0F\u20E3", 6: "6\uFE0F\u20E3", 8: "8\uFE0F\u20E3", 10: "\u{1F51F}" }; // keycaps 4, 6, 8, 10
const WIN_LENGTH = 10;
const TROPHY = "\u{1F3C6}";
const FIRE = "\u{1F525}";

// Squares filled out of BAR: none only for none found, all only for all found, so one word and one word
// short of the lot both show.
export function filled(found, total) {
  if (found <= 0 || total <= 0) return 0;
  if (found >= total) return BAR;
  return Math.min(BAR - 1, Math.max(1, Math.round((found / total) * BAR)));
}

function ladder(found, totals) {
  const byLength = {};
  for (const f of found) {
    const key = Math.min(f.word.length, WIN_LENGTH);
    byLength[key] = (byLength[key] || 0) + 1;
  }
  return Object.keys(SQUARE).map(Number).filter((n) => totals[n] > 0).map((n) => {
    if (n === WIN_LENGTH) return `${LABEL[n]} ${byLength[n] ? SQUARE[n] : NOT_FOUND}`;
    const on = filled(byLength[n] || 0, totals[n]);
    return `${LABEL[n]} ${SQUARE[n].repeat(on)}${NOT_FOUND.repeat(BAR - on)}`;
  });
}

// TRUR daily · Wed 16 Dec 🏆
// 477 points · 64 of 104 words
// 🔥 5 days in a row
//
// 4️⃣ 🟩🟩🟩🟩🟩⬜⬜⬜
// 6️⃣ 🟨🟨🟨🟨🟨⬜⬜⬜
// 8️⃣ 🟧🟧🟧🟧🟧🟧⬜⬜
// 🔟 🟪
// trur.fly.dev
//
// The trophy is for a won day, the flame for a streak of two days or more (the header badge's rule). A game
// that came without `length_totals` shows no ladder: the text is then its first lines and the link.
export function shareText(game, host, streak = 0) {
  const lines = [
    `TRUR daily · ${dayLabel(game.daily_date)}${game.won ? ` ${TROPHY}` : ""}`,
    `${game.score} ${game.score === 1 ? "point" : "points"} · ${game.found_count} of ${game.total_words} words`,
  ];
  if (streak >= 2) lines.push(`${FIRE} ${daysText(streak)}`);
  const rows = game.length_totals ? ladder(game.found, game.length_totals) : [];
  if (rows.length) lines.push("", ...rows);
  lines.push(host);
  return lines.join("\n");
}

// The share sheet on touch devices that have one, the clipboard elsewhere (a desktop share dialog is more
// in the way than a paste). Resolves to "shared", "copied", "cancelled" or "failed".
export async function share(text) {
  const touch = window.matchMedia("(hover: none) and (pointer: coarse)").matches;
  if (touch && navigator.share) {
    try {
      await navigator.share({ text });
      return "shared";
    } catch (err) {
      if (err && err.name === "AbortError") return "cancelled"; // the player closed the sheet
    }
  }
  try {
    await navigator.clipboard.writeText(text);
    return "copied";
  } catch {
    return "failed";
  }
}
