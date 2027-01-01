// Same-origin JSON fetch wrapper. Errors come back as {"error": {"code", "message"}} (docs/architecture.md §3).

export class ApiError extends Error {
  constructor(status, code, message, retryAfter) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

async function request(method, path, body) {
  const init = { method, credentials: "same-origin", headers: { Accept: "application/json" } };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, "network", "Can't reach the server. Check your connection and try again.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (data && data.error) || {};
    const retry = Number(response.headers.get("Retry-After")) || undefined;
    throw new ApiError(response.status, error.code || "http_error", error.message || "Something went wrong.", retry);
  }
  return data;
}

export const api = {
  me: () => request("GET", "/api/users/me"),
  stats: () => request("GET", "/api/users/me/stats"),
  recoveryCode: () => request("POST", "/api/users/me/recovery", {}),
  recover: (nickname, code) => request("POST", "/api/users/recover", { nickname, code }),
  register: (nickname) => request("POST", "/api/users", { nickname }),
  currentGame: (mode) => request("GET", `/api/games/current?mode=${encodeURIComponent(mode)}`),
  newGame: (mode, hints = []) => request("POST", "/api/games", { mode, hints }), // hints: js/hints.js, never with "daily"
  submit: (gameId, tiles) => request("POST", `/api/games/${encodeURIComponent(gameId)}/submit`, { tiles }),
  end: (gameId) => request("POST", `/api/games/${encodeURIComponent(gameId)}/end`, {}),
  events: (events) => request("POST", "/api/events", { events }),
  // multiplayer (docs/multiplayer.md §6.4); the live updates come over js/stream.js
  matchQueue: (hints = []) => request("POST", "/api/match/queue", { hints }), // the opener's choice, or the forming match's
  matchReady: (ready) => request("POST", "/api/match/queue/ready", { ready }), // agree to start, or take it back
  matchLeave: () => request("POST", "/api/match/queue/leave", {}),
  matchCurrent: () => request("GET", "/api/match/current"),
  matchSubmit: (id, tiles) => request("POST", `/api/match/${encodeURIComponent(id)}/submit`, { tiles }),
  matchShowcase: (id, tiles) => request("POST", `/api/match/${encodeURIComponent(id)}/showcase`, { tiles }),
  matchVote: (id, ranking) => request("POST", `/api/match/${encodeURIComponent(id)}/vote`, { ranking }),
  matchResults: (id) => request("GET", `/api/match/${encodeURIComponent(id)}/results`),
  answers: (day) => request("GET", `/api/daily/${encodeURIComponent(day)}/answers`),
  // a past day without its answers, and whether the player has a game on it; then that day replayed (L6)
  daySummary: (day) => request("GET", `/api/daily/${encodeURIComponent(day)}`),
  archiveGame: (day, hints = []) => request("POST", "/api/games", { mode: "archive", date: day, hints }),
  // the friends board (L7): the caller's group or {group: null}
  friends: () => request("GET", "/api/friends"),
  newGroup: () => request("POST", "/api/friends", {}),
  joinGroup: (code) => request("POST", "/api/friends/join", { code }),
  leaveGroup: () => request("POST", "/api/friends/leave", {}),
  // month / day null → the server's current month / today (UTC)
  monthlyBoard: (mode, month) =>
    request("GET", `/api/rankings?mode=${encodeURIComponent(mode)}${month ? `&month=${encodeURIComponent(month)}` : ""}`),
  dailyBoard: (day) => request("GET", `/api/rankings/daily${day ? `?date=${encodeURIComponent(day)}` : ""}`),
};
