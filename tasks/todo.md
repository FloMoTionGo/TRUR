# TRUR – Task list

Overview and risks are in [plan.md](plan.md). "TS" refers to [docs/test-strategy.md](../docs/test-strategy.md), "Arch" to [docs/architecture.md](../docs/architecture.md).

**Default verification for every task:**
- `pytest -q -m "not e2e and not smoke"` passes, with coverage at or above the TS §1 gates
- `uvicorn trur.app:create_app --factory` starts (from T10 on)
- the CI run on the push is green

---

## Phase 1: Foundation and feasibility spike (doc step 1)

### T1: Project skeleton and CI
**Description:** Set up the Arch §1 layout: `pyproject.toml` (pytest config, markers `e2e`/`realdata`/`smoke`), `requirements*.in` with hashed locks, `.gitignore` entries (`var/`, `*.db*`, `.venv/`, `build/`, caches), `trur/__init__.py`, `clock.py` (Clock, SystemClock), `config.py` (Settings + `load_settings`, all Arch §5 fields), `errors.py` (ApiError), `tests/conftest.py` with FakeClock, the AST guards (time only in `clock.py`, no module-level `random.*`), and `.github/workflows/tests.yml` (SHA-pinned, `contents: read`, `TZ=Pacific/Kiritimati`, pip-audit, the `git ls-files '*.db' 'var/'` check).
**Acceptance criteria:**
- [x] `pip install --require-hashes -r requirements-dev.txt` works in a fresh venv
- [x] The AST guard fails on a planted `datetime.now()` outside `clock.py`
- [x] `load_settings({})` gives the "local" column of Arch §5
**Dependencies:** none · **Files:** pyproject.toml, requirements*.in/.txt, .gitignore, trur/{__init__,clock,config,errors}.py, tests/conftest.py, tests/test_static.py, .github/workflows/tests.yml · **Scope:** M

### T2: Word lists
**Description:** Check the SCOWL `en_CA` licence and size first. Then write `scripts/build_wordlists.py`: SCOWL in `build/` + `wordfreq` → `data/words.txt` (UPPERCASE A–Z, no proper nouns or abbreviations, blocklist filtered, inflections kept) and `data/source_words.txt` (the top 500 of 5–10 letters, in frequency order). Hand-curate `data/blocklist.txt`. Record provenance and licence in `data/README.md`.
**Acceptance criteria:**
- [x] `realdata` tests: exactly 500 source words, 5–10 letters, A–Z, all in the dictionary, no duplicates
- [x] A rerun of the script produces byte-identical output
- [x] The licence notice is in `data/README.md`
**Dependencies:** T1 · **Files:** scripts/{__init__,build_wordlists}.py, data/{words.txt,source_words.txt,blocklist.txt,README.md}, tests/test_wordlists.py · **Scope:** M

### T3: Solver core
**Description:** `trur/solver.py`: `Lexicon`, `load_lexicon`, `word_from_tiles`, `points`, `is_win_word`, and `solve` with the mask prefilter and pair counts (LRU cache). Add the TS §2 word fixture (GARDEN × SUMMER = 9 words worth 56 points, MEDICAL × CORRECT, STRONG × MEANING, synthetic words marked).
**Acceptance criteria:**
- [x] All TS step-1 tile-mapping, solver and scoring cases pass, including the backtracking oracle over 200 seeded pairs
- [x] 100 % branch coverage on `solver.py`
- [x] `realdata`: the largest 10×10 pair solves in under 100 ms
**Dependencies:** T1 (T2 for the realdata timing) · **Files:** trur/solver.py, tests/fixtures/*, tests/test_solver.py · **Scope:** M

### T4: Pair picking and daily-JSON validation
**Description:** Add `pair_key`, `pick_pair` (orientation drawn before `accept`, `max_attempts` → LookupError), `DailyEntry`, `parse_daily_json` and `validate_daily_entry` to the solver. The daily-JSON fixtures are `valid`, `mixed` and `broken`.
**Acceptance criteria:**
- [x] CORRECT × MEDICAL is rejected by the daily `accept`; MEDICAL × CORRECT is accepted
- [x] Each `mixed.json` rejection reason returns `None`
- [x] The same seed always gives the same pick
**Dependencies:** T3 · **Files:** trur/solver.py, tests/test_solver.py, tests/fixtures/daily/* · **Scope:** S

### T5: Feasibility spike
**Description:** `scripts/spike_stats.py`: words per ordered source pair (distribution), the share of pairs with a 10+-letter word, solve time, and the lexicon's RAM use. Write a short report (e.g. `docs/spike-report.md`) and set `MIN_FREE_WORDS` and the `PLAUS_*` defaults from it.
**Acceptance criteria:**
- [x] On the fixture data, the script reports 2 qualifying ordered pairs out of 30
- [x] The report is committed, and the thresholds are written into `config.py` defaults and Arch §5
**Dependencies:** T2, T4 · **Files:** scripts/spike_stats.py, docs/spike-report.md, trur/config.py, docs/architecture.md, tests/test_spike.py · **Scope:** S

### ✅ Checkpoint A: go/no-go
- [x] Review the spike report with the owner. If most pairs give only 0–3 words, **stop** and adjust the rules in docs/plan.md before any UI or backend work.

---

## Phase 2: Design and static frontend (doc step 2; T6 can start alongside phase 1)

### T6: Accessible palette, then the Claude Design pass
**Description:** The palette keeps its colours and pairs each one with a text colour that passes WCAG AA (decided: near-black on white and orange, white on olive and red; see docs/plan.md, Layout & style). Don't encode tile state by colour alone (colour-blind players). Then design screens 1–6, grid sizes 5×5 and 10×10, the tile states, and the full and compact logo in Claude Design. Put the link in the README.
**Acceptance criteria:**
- [x] Every text/background pair is at least 4.5:1 (large text at least 3:1)
- [x] The design is approved by the owner, and the link is in the README
**Dependencies:** none · **Files:** docs/plan.md (palette), README.md · **Scope:** S (mostly design work, not code)

### T7: Static shell
**Description:** `web/index.html` (no inline script or style), `css/app.css` with the design tokens, self-hosted fonts, `img/logo.svg`, `logo-compact.svg`, `favicon.svg`, `js/main.js` (screen switching), and `js/api.js` (fetch wrapper that parses the error envelope).
**Acceptance criteria:**
- [x] The page renders at 640×640 and matches the design by eye
- [x] There are no inline scripts or styles (checked by a static test)
**Dependencies:** T6 · **Files:** web/index.html, web/css/app.css, web/js/{main,api}.js, web/img/*, web/fonts/* · **Scope:** M

### T8: Game screen against a mocked API
**Description:** `web/js/game.js`: grid render (`data-row`, `data-col`, `data-state`), click to select, click again to undo, Clear, solution area, Submit against `page.route` mocks, the reject animation, the found list and the counter, all with `textContent` only. Add the feedback popup from the mocks (owner request): a rejected word shows a red popup naming the word, "not in the dictionary", the tries left, and the even-length rule; a duplicate shows an olive popup (no points, no try used). It fades after about 3 s and needs no API change. Set up the Playwright harness.
**Acceptance criteria:**
- [x] E2E flows 2, 3, 4 and 9 (TS §5) pass against the mocks
- [x] No console errors and no CSP violations
**Dependencies:** T7 · **Files:** web/js/game.js, web/css/app.css, tests/e2e/{conftest,test_flows}.py · **Scope:** M

### ✅ Checkpoint B
- [x] The browser version matches the approved design at 640×640 and plays with mocks

---

## Phase 3: Free play end to end (doc step 3)

### T9: Database layer
**Description:** `trur/db.py`: `MIGRATIONS[0]` (the Arch §4 schema), `migrate`, `connect` / `connect_ro` (`check_same_thread=False`, `busy_timeout`, `foreign_keys`, then the authorizer), `tx()`, `iso()`, `sync_words`, `purge_events`. Add the template-DB fixture and `db_snapshot()`.
**Acceptance criteria:**
- [x] The authorizer refuses DROP, ALTER, CREATE, ATTACH and PRAGMA writes, while a game's statements still work (TS S1)
- [x] The read-only connection refuses INSERT
- [x] `sync_words` is a no-op when the hash is unchanged
**Dependencies:** T3 · **Files:** trur/db.py, tests/conftest.py, tests/test_db.py · **Scope:** M

### T10: App factory and security middleware
**Description:** `trur/app.py` `create_app(settings, clock, rng)` with the lifespan (Arch §2 steps 1–5 and 7; the daily import comes in T20), `trur/security.py` (pure-ASGI `BodySizeLimit` and `SecurityHeaders`), exception handlers that return the error envelope (generic 500), `/healthz`, the static mount of `web/` only, and docs routes off unless `DEBUG`.
**Acceptance criteria:**
- [x] S9: the DB and repo files are not downloadable (TS §4 paths → 404)
- [x] S12: headers on HTML, JSON, 404, 422 and 500 responses; a raising route returns the generic envelope with no traceback
- [x] S7: 16 KB + 1 → 413, also when the body is chunked
**Dependencies:** T9 · **Files:** trur/app.py, trur/security.py, trur/api.py, tests/test_security.py · **Scope:** M

### T11: Minimal player cookie (pulled forward from step 4; see plan.md)
**Description:** `trur/auth.py` token and hash, `create_user`, `user_for_token`. In `api.py`: `POST /api/users` (regex only for now), `GET /api/users/me`, the `get_player` dependency (→ 401), and `check_post` (JSON → 415, Origin → 403).
**Acceptance criteria:**
- [x] The cookie is HttpOnly, Secure and SameSite=Lax; the DB stores only the SHA-256
- [x] `/me` without a cookie → 401; a second registration → 409 `already_registered`
- [x] A POST with a foreign or missing Origin → 403; `text/plain` → 415
**Dependencies:** T10 · **Files:** trur/auth.py, trur/api.py, tests/test_auth.py · **Scope:** S

### T12: Create and resume a free game
**Description:** `games.py` `create_game` (free: `pick_pair` with `MIN_FREE_WORDS`; the open game is ended as `replaced`), `current_game`, `GameState`, plus `POST /api/games` and `GET /api/games/current`. Today's daily words are excluded later, in T21.
**Acceptance criteria:**
- [x] TS step 3 "Creating a game": UUID4 id, 3 tries, `total_words` 9, no answers in the body
- [x] A reload resumes the game; with none open → `{"game": null}`
- [x] Starting B ends A as `replaced`
**Dependencies:** T11 · **Files:** trur/games.py, trur/api.py, tests/test_games.py · **Scope:** M

### T13: Submit transaction
**Description:** `submit()` as in Arch §2 "Submit transaction": `BEGIN IMMEDIATE`, ownership check (→ 404), day-closed check, `word_from_tiles`, accepted / duplicate / rejected, 3 tries, `all_found`. Pydantic tile model, and the `live_server` fixture.
**Acceptance criteria:**
- [x] All TS step 3 "Submitting", "Ending" and "Invalid tiles" cases pass (the two `POST /end` cases were added with T14)
- [x] S5: 20 parallel identical submits → 1 accepted and 19 duplicate; 10 parallel wrong submits → `wrong_count` 3; no 5xx
- [x] A body with `score`, `points`, `won` or `date` → 422
**Dependencies:** T12 · **Files:** trur/games.py, trur/api.py, tests/test_games.py, tests/conftest.py (live_server) · **Scope:** M

### T14: End game, sweep, frontend wired to the real API
**Description:** `end_by_player`, `_end` (missed words for free play, sorted by points then A–Z), `sweep_abandoned` (at startup and on any touch). Replace the step-2 mocks in `api.js` and `game.js` with real calls, and add the game-over screen.
**Acceptance criteria:**
- [x] E2E flows 2–6 pass on `live_server`; flow 9 keeps its mock
- [x] A free game open at 23:59:59 → a submit at 00:00 returns 409 `day_closed` and closes the game with its score
**Dependencies:** T13, T8 · **Files:** trur/games.py, trur/api.py, web/js/{api,game,main}.js · **Scope:** M

### T15: S1 injection suite
**Description:** The payload × input matrix from TS §4 S1, `PRAGMA integrity_check`, and an AST guard against SQL built by string formatting (`executescript` only in `db.migrate`).
**Acceptance criteria:**
- [x] Every payload → no 500, `db_snapshot()` unchanged
- [x] The nickname `a-- DROP users` is stored verbatim
**Dependencies:** T14 · **Files:** tests/test_security.py, tests/test_static.py · **Scope:** S

### ✅ Checkpoint C
- [x] A full free game runs in the browser against the real backend; the S1 and S5 tests are green; review with the owner

---

## Phase 4: Players and logging (doc step 4)

### T16: Nickname rules and prompt
**Description:** `fold_nickname`, `check_nickname` (regex, blocklist substring on the folded form), `nickname_key` uniqueness → 409, and the nickname-prompt screen driven by `/api/users/me`.
**Watch out:** substring matching with short blocklist words (`ass`, `tit`, `cum`) would also reject Cassandra, Titus and Cucumber. Decide on a minimum length for substring matches, with exact matching for shorter words, and agree it with the owner. **Decided (owner, 2026-10-11):** 5+ letters by substring, 4 or fewer only as a whole part; see architecture.md §8 item 11.
**Acceptance criteria:**
- [x] All TS S8 cases pass (length, characters, lookalikes, blocklist)
- [x] E2E flow 1 passes
**Dependencies:** T14 · **Files:** trur/auth.py, data/blocklist.txt, web/js/main.js, tests/test_auth.py · **Scope:** M

### T17: Rate limits
**Description:** `RateLimiter` (sliding window, Clock-driven, limit 0 = off), `client_ip` (trusts `Fly-Client-IP` only when configured, never stores it), wired for new players per IP, games per hour, the submit gap (S4), events per second, and the per-IP backstop.
**Acceptance criteria:**
- [x] TS S7 "New players" and "Other limits", and the S4 gap cases (the events-per-second limit is wired with its endpoint in T18)
- [x] A 429 never changes the DB, and the response has `Retry-After`
**Dependencies:** T16 · **Files:** trur/security.py, trur/api.py, trur/games.py, tests/test_security.py · **Scope:** M

### T18: Gameplay event log
**Description:** Server-side events (`game_started`, `word_*`, `game_ended`), `POST /api/events` with a discriminated Pydantic union (at most 50, client types only), `web/js/events.js` batching, and the 90-day purge at startup.
**Acceptance criteria:**
- [x] TS step 4 "Logging" cases pass; a server-only type from the client → 422
- [x] Retention boundary: T − 90 d deleted, T − 90 d + 1 s kept
**Dependencies:** T17 · **Files:** trur/games.py, trur/api.py, web/js/events.js, tests/test_games.py · **Scope:** M

### T19: S2 test suite
**Description:** Ownership 404s, no `user_id` input, 100 UUID4 ids, the raw token absent from the DB file, no ID or hash in any response, and no CORS headers.
**Acceptance criteria:**
- [x] All TS S2 cases pass
**Dependencies:** T18 · **Files:** tests/test_security.py · **Scope:** S

### ✅ Checkpoint D
- [x] Another player's game ID → 404; `<script>` as a nickname → 422; all tests green

---

## Phase 5: Daily challenge (doc step 5)

### T20: Daily import and fallback
**Description:** `daily.py` `import_daily` (path or https via urllib, timeout, size cap, validation, never raises, logs skips), `ensure_daily_pair` (process lock, SELECT → import → fallback avoiding pairs in the DB and the JSON → `INSERT OR IGNORE` → re-SELECT, 503 when no pair can be picked), and the lifespan import when today or tomorrow is missing.
**Acceptance criteria:**
- [x] TS step 5 "Import and fallback" cases, including the two-thread fallback race (the HTTP repeat needs daily mode: T21)
- [x] An `http://` source makes startup fail (S10)
**Dependencies:** T19 · **Files:** trur/daily.py, trur/app.py, tests/test_daily.py · **Scope:** M

### T21: Daily game mode
**Description:** `create_game` daily (one per player per day, 200 or 201), the `won` flag, the midnight close, no `missed_words` in daily, and free play excluding today's daily words (`ensure_daily_pair` before every free pick).
**Acceptance criteria:**
- [x] TS step 5 "Starting", "Winning" and "Midnight" cases, including the parallel daily start
- [x] Seeds 0–49: no free game uses today's words, even when only the JSON has today's pair
**Dependencies:** T20 · **Files:** trur/games.py, trur/api.py, tests/test_daily.py · **Scope:** M

### T22: Past answers endpoint and leak sweep
**Description:** `daily_answers` and `GET /api/daily/{date}/answers` (403 `day_not_over`, 404, 422, the caller's own `found`).
**Acceptance criteria:**
- [x] The TS answers-endpoint table passes
- [x] Leak sweep: no route's response contains an unfound word from today
**Dependencies:** T21 · **Files:** trur/daily.py, trur/api.py, tests/test_daily.py · **Scope:** S

### T23: `pick_daily` and the workflow (can start after T4)
**Description:** `scripts/pick_daily.py` (fills today and tomorrow, `--today`, `--seed`, `--data`, `--dry-run`, no repeats in either order, non-zero exit when nothing qualifies), and `.github/workflows/daily-challenge.yml` (cron `17 21 * * *`, dispatch input `dry_run`, job-level `contents: write`, SHA-pinned, concurrency group, `pull --rebase` before push). Set the repo's default workflow permissions to read-only.
**Acceptance criteria:**
- [x] TS step 5 `pick_daily` cases pass; the S10 static workflow checks pass
- [x] CI dry-runs it on the real data, and the realdata check of `daily_challenges.json` passes
- [x] Owner: set the repo's default workflow permissions to read-only (Settings → Actions → General); the CLI token can't
**Dependencies:** T4 · **Files:** scripts/pick_daily.py, .github/workflows/{daily-challenge,tests}.yml, data/daily_challenges.json, tests/test_pick_daily.py · **Scope:** M

### T24: Daily UI and past answers screen
**Description:** The Free | Daily mode switch, the won state, the "answers after midnight UTC" note, no missed words on game over, and the past-answers screen with the player's own finds marked.
**Acceptance criteria:**
- [x] E2E flow 7 passes
**Dependencies:** T22 · **Files:** web/js/{main,game,boards}.js, web/css/app.css · **Scope:** M

### ✅ Checkpoint E
- [x] A manual `workflow_dispatch` commits tomorrow's pair; a second run commits nothing
- [x] After midnight UTC the backend serves that pair; today's answers can't be fetched by any route (checked on production 2026-11-29: `GET /api/daily/2026-11-29/answers` is 403 and yesterday's is 200; the sweep test `test_no_route_leaks_todays_unfound_words` covers every route)

---

## Phase 6: Rankings (doc step 6)

### T25: Free-play daily limit
**Description:** The 20-per-UTC-day limit inside the create transaction (429 `limit_reached`, open game untouched; abandoned and flagged games count; daily games don't).
**Acceptance criteria:**
- [x] TS step 6 "Free-play limits" cases pass
**Dependencies:** T21 · **Files:** trur/games.py, tests/test_rankings.py · **Scope:** S

### T25a: Cap on words per free grid
**Description:** Owner decision on spike finding 1 (2026-10-12): add `MAX_FREE_WORDS` (default 74, the spike's p90; 0 = off, the test default) so free play redraws the richest grids and a lucky draw can't dominate the monthly boards. The free-play `accept` rule becomes `MIN_FREE_WORDS ≤ len(answers) ≤ MAX_FREE_WORDS`; daily picks are unaffected. Update Arch §5 (picker rules and the settings table).
**Acceptance criteria:**
- [x] With a cap set, no free game has more answers than the cap; with 0, behaviour is unchanged
- [x] `MAX_FREE_WORDS` below `MIN_FREE_WORDS` (other than 0) is rejected at startup
**Dependencies:** T25 · **Files:** trur/config.py, trur/games.py, docs/architecture.md, tests/test_games.py, tests/test_config.py · **Scope:** S

### T26: Rankings, boards and the plausibility flag
**Description:** `rankings.py` (`periods`, `recompute_ranking` called from `_end`, `monthly_board`, `daily_board` on `connect_ro` after a sweep on the read-write connection), `is_implausible` setting `flagged` in `_end`, and both board endpoints.
**Acceptance criteria:**
- [x] TS step 6 "Boards", "Sweep" and "Plausibility check" cases pass, plus the month-boundary case
- [x] Rows contain exactly `rank`, `nickname` and `score`
**Dependencies:** T25a · **Files:** trur/rankings.py, trur/games.py, trur/api.py, tests/test_rankings.py · **Scope:** M

### T27: Admin script
**Description:** `scripts/admin.py`: `hide`, `unhide`, `flag`, `unflag` (with ranking recompute) and `delete-player` (cascade).
**Acceptance criteria:**
- [x] After unflag, the next board request shows the score; after unhide, the player is back
- [x] `delete-player` removes only that player's rows (S13)
**Dependencies:** T26 · **Files:** scripts/admin.py, tests/test_admin.py · **Scope:** S

### T28: Boards UI
**Description:** `web/js/boards.js`: monthly boards per mode and the daily board, rendered with `textContent`.
**Acceptance criteria:**
- [x] E2E flow 8 passes (the XSS nickname shows as literal text)
**Dependencies:** T26 · **Files:** web/js/{boards,main}.js, web/css/app.css · **Scope:** S

### ✅ Checkpoint F
- [x] Flagged games and hidden players are missing from every board; the full suite and E2E are green

---

## Phase 7: Go live (doc step 7)

### T29: Deploy artifacts and production tests
**Description:** `Dockerfile`, `.dockerignore`, `fly.toml` (Arch §5), production-settings tests (docs routes off, HSTS on), the route-inventory test (S11), `fly.toml` static checks, the `tests/smoke/` suite, and a short privacy note on the page (S13).
**Acceptance criteria:**
- [x] TS step 7 and S11, S12 and S13 automated cases pass
- [x] `docker build` succeeds and the container serves `/healthz`
**Dependencies:** T28 · **Files:** Dockerfile, .dockerignore, fly.toml, tests/test_prod.py, tests/smoke/*, web/index.html · **Scope:** M

### T30: Go-live (manual, with the owner)
**Description:** Install `flyctl`, turn on 2FA for GitHub and Fly, `fly apps create trur`, create the volume, set snapshot retention to 14 days, `pip-audit`, `fly deploy`, run the smoke tests and go-live flows 1, 2 and 7, delete the throwaway player, check `fly machine restart` persistence, do one snapshot restore drill, and update the README status.
**Acceptance criteria:**
- [ ] A free game and a daily game work at `https://trur.fly.dev`
- [ ] Scores survive a restart, and one snapshot has been restored
**Dependencies:** T29 · **Files:** README.md · **Scope:** S (mostly ops)

### ✅ Checkpoint G: live

---

## Phase 8: Multiplayer (M1–M6 before go-live, owner 2026-10-12)

### M1: Rules engine
**Description:** `trur/match.py` (multiplayer.md §6.3): `pct`, `word_points`, `submit`, `showcase`, `close_play`, `ballot_for`, `vote`, `bonus`, `finish`, `results`. Plus a dev sandbox, `python -m scripts.match_sandbox` (owner request): one shared board on localhost, hot-seat players, no clock, with the vote and the results.
**Acceptance criteria:**
- [x] TS §6 step M1 cases pass, including the worked example, the 1-point case and the worked results example
- [x] 100 % branch coverage on `match.py`
- [ ] The owner has played a 4-player game in the sandbox
**Dependencies:** T3 · **Files:** trur/match.py, scripts/match_sandbox.{py,html}, tests/test_match.py, tests/test_match_sandbox.py · **Scope:** M

### M2: Spike for matches
**Description:** `python -m scripts.spike_stats --match` (multiplayer.md §10, TS §6 step M2): pair supply for a `MIN_MATCH_WORDS` rule, pick time, and 1,000 seeded matches of greedy players with showcase words and random ballots.
**Acceptance criteria:**
- [x] TS §6 step M2 cases pass: the report repeats with the same seed, and simulated players obey the match rules
- [x] `MIN_MATCH_WORDS` is set, and the §10 targets hold: a word every 12 s, `MIN_MATCH_WORDS` 60, `BONUS_SCALE` 1 (owner, 2026-10-13; [spike-report.md](../docs/spike-report.md#decisions-owner-2026-10-13))
**Dependencies:** M1 · **Files:** scripts/spike_stats.py, trur/match.py, tests/test_spike.py, docs/spike-report.md · **Scope:** S

### M3: Schema and saving
**Description:** migration 2, `db.save_match` and `db.match_results` (multiplayer.md §6.6, TS §6 step M3). Independent of the M2 decisions: `MIN_MATCH_WORDS` and `BONUS_SCALE` change no column.
**Acceptance criteria:**
- [x] Migration 2 applies on a fixture DB built at `user_version` 1
- [x] TS §6 step M3 cases pass: snapshot, rows, showcase words, votes, events, a player deleted during the match, `delete-player`, injection strings on `match_results`
- [x] A failed save is logged and its results stay in memory for 10 min: done in **M4**, where `run()` and `Lobby.saved()` exist
- [x] S1 injection on the new routes: done in **M5** (`test_injection.py`)
**Dependencies:** M1 · **Files:** trur/db.py, tests/test_match_db.py, tests/test_db.py · **Scope:** S

### M4: Lobby
**Description:** `trur/lobby.py` (multiplayer.md §4, §6.3): `Hub` (one queue per open stream), `Lobby` (queue, fill window, timeouts, match states, submit, showcase word, vote, results in memory until saved) and `run()` (the ticker, picks and saves in threads). The lobby's settings join `config.py`, and `games.pick_match_pair` picks a board that keeps today's and tomorrow's daily words out (§3.5). Routes, SSE and the lifespan wiring are **M5**.
**Acceptance criteria:**
- [x] TS §6 step M4 cases pass: queue, states, vote, grace window, Hub, board picking, and `run()` with the real ticker
- [x] From M3: a failed save is logged and its results stay in memory for 10 min, while the lobby keeps forming matches
- [x] No `sleep` in `test_match.py` or `test_lobby.py`, and `match.py`/`lobby.py` import only the stdlib and their allowed trur modules (static checks)
- [x] 100 % branch coverage on `match.py` and `lobby.py`, `run()` included, as a CI step
**Dependencies:** M1, M3 · **Files:** trur/lobby.py, trur/config.py, trur/games.py, tests/test_lobby.py, tests/test_config.py, tests/test_static.py, tests/conftest.py, .github/workflows/tests.yml · **Scope:** M

### M5: API and live stream
**Description:** The eight match routes and `GET /api/match/stream` in `api.py` (multiplayer.md §6.4–§6.5), `async def` with the player read from a short-lived connection. The lifespan creates the `Hub` and `Lobby` and runs `run()` unless `MATCH_TICK_MS` is 0. M5's settings join `config.py`: `MATCH_SUBMIT_MIN_GAP_S`, `RL_QUEUE_JOINS_PER_PLAYER_HOUR`, `MATCH_TICK_MS` and `SSE_KEEPALIVE_S`. Plus the `live_match_server` fixture. The Dockerfile already had `--timeout-graceful-shutdown 2`; a static test now keeps it there.
**Acceptance criteria:**
- [x] TS §6 step M5 cases pass (`test_match_api.py`):
  - in process: auth and 404s, the contract, the shared submit gap, the queue-join limit, the vote errors, and the payload allow-lists in every state
  - live: a full match between two `httpx` clients, the three races, the stream (snapshot, `replaced`, keepalive, closing after `end`, a closed stream counting as gone), and a shutdown within 4 s that finishes a pending save
- [x] The S11 route inventory, the S2 user-id check and the S1 injection suite cover the new routes, and the daily leak sweep calls them
- [x] `match.py` and `lobby.py` stay at 100 % branch coverage (CI gate); `api.py` and `app.py` are at 100 % too
- [x] Restart detection ("Match cancelled" after a restart): done in **M6** with `stream.js` (`test_restart_mid_match_shows_match_cancelled`)
**Dependencies:** M4 · **Files:** trur/{api,app,auth,config,lobby}.py, tests/{conftest,test_match_api,test_config,test_prod,test_security,test_injection,test_daily}.py, docs/{multiplayer,test-strategy,architecture}.md · **Scope:** M

### M6: Frontend (built 2026-10-15, before the design pass)
**Description:** The owner asked for multiplayer now (2026-10-15), ahead of checkpoint I and the Claude Design pass, with "make assumptions for all outstanding decisions". `web/js/match.js` (queue, match found + 3-2-1, the match with the Showcase word button, the vote, results and the `#match/<id>` link) and `web/js/stream.js` (EventSource wrapper, terminal events, restart detection), a third mode button **Multi**, and the four screens in index.html. The grid comes from `grid.js`, so the source-word tiles and phone sizing apply. The assumptions are listed in [multiplayer.md §10](../docs/multiplayer.md#10-implementation-plan), step 6.
**Acceptance criteria:**
- [x] E2E flow 10 passes, with player 2 on a desktop and on a phone (`se-bars`) (`tests/e2e/test_match_flow.py`)
- [x] A server restart mid-match shows "Match cancelled", and the page stops asking for the stream
- [x] Every solo test, D1, D3 and the full phone matrix pass; the header keeps one 48-px row with three mode buttons from 320 px up
- [x] The Claude Design pass for screens 7–11 (multiplayer.md §8), then apply it (replaced 2026-11-29: the owner chose to have the five findings of U5 fixed in place instead of a canvas round)
**Dependencies:** M5 · **Files:** web/index.html, web/css/app.css, web/js/{api,main,match,screens,stream}.js, tests/e2e/{conftest,test_match_flow}.py, tests/conftest.py · **Scope:** M

### M7: Release
**Acceptance criteria:**
- [x] Static: the stream budget fits `fly.toml`'s `hard_limit`, and the Dockerfile keeps `--timeout-graceful-shutdown` (`test_prod.py`)
- [x] Smoke: `/api/match/current` and `/api/match/stream` without a cookie → 401
- [ ] By hand: one match between two devices on production
- [ ] By hand: a redeploy during a test match finishes within seconds and both browsers show "Match cancelled"; the machine auto-stops afterwards

The remaining step is M8 power-ups ([multiplayer.md §10](../docs/multiplayer.md#10-implementation-plan)), after the open questions in §13.

---

## Phase 9: Phones

Spec: [docs/mobile.md](../docs/mobile.md). Tests: [TS §7](../docs/test-strategy.md#7-phones). P1–P13 come before multiplayer M6 (owner, 2026-10-13).

**Extra verification for every P task:**
- `pytest -m e2e` passes, including flow 9 unchanged and the desktop baseline D1 and D3 from P1
- the task adds its own phone cases (TS §7), and they pass on the `core` devices (portrait only until P14)

### P1: Desktop baseline (tests only)
**Description:** Before any CSS change, record what "desktop unchanged" means (TS §7, step P1).
- **D1, geometry:** for each element under `#app`, its rect and key computed styles, in 12 states, light and dark, at 1000×800 and 640×640.
- **D3, tile sizes:** the tile-size oracle over all 72 grid shapes (5–10 × 5–10, won or not), in `tests/e2e/baselines/desktop/`.
- **FakeApi:** add `mode`, `daily_date`, `won` and `win_on_accept`, a prefilled `found` list, and long mocked answer and ranking lists, all defaulted.
- Pin `timezone_id="UTC"` and `locale="en-US"` for the baseline contexts.

**Acceptance criteria:**
- [x] TS P1.1–P1.3 pass: D1 and D3 pass on `main` as it is, and a planted change (`--tile-size: 47px` on the grid) makes both fail and names the `.tile` rects
- [x] Flows 1–9 are unchanged, and the extra e2e time per push is under 1 minute in CI
**Done 2026-10-13:** CI e2e 24 s → 46 s. D1 is kept per platform (`geometry.linux.json` from CI, `geometry.win32.json` for local runs): Linux Chromium rounds text widths, so boxes differ by up to 8 px between them.
**Dependencies:** none · **Files:** tests/e2e/{conftest,test_layout}.py, tests/e2e/baselines/desktop/*, .gitattributes · **Scope:** M

### P2: Shared grid module and phone sizing
**Description:** `web/js/grid.js` holds `buildGrid`, `fitGrid`, `observeGrid` and `PHONE_QUERY`, as in mobile.md §5.2.
- **CSS custom properties:** `--head`, `--max-tile`, `--gap-dense`, `--gap-loose`, `--fit-w`, `--fit-h` and `--won-h` on `.grid`, with today's desktop values.
- **game.js:**
  - delete the constants at lines 17–21
  - call `fitGrid` synchronously after `showScreen("game")`, and after the won banner toggles
  - delete the rebuild at game.js:202
- A resize only sets custom properties; it never rebuilds tiles.

**Acceptance criteria:**
- [x] D1 and D3 pass with zero differences, and flow 9 passes
- [x] TS P2.1–P2.3 pass: the won banner refits without rebuilding the tiles, and there's no ResizeObserver loop error
**Dependencies:** P1 · **Files:** web/js/{grid,game}.js, web/css/app.css, docs/architecture.md §1 · **Scope:** M

### P3: Phone test harness, page shell and phone block
**Description:** First the harness (TS §7, step P3):
- `tests/e2e/devices.py`: the device table, with `core` and `full` tiers and `--devices`
- `tests/e2e/layout.py`: checks L1–L8
- `press()`: taps when the context has touch, clicks otherwise
- a phone error collector that also catches "ResizeObserver loop"
- the `mobile` marker, registered in `pyproject.toml`

Run the layout checks once against today's page at 360×780: L2, L3 and L4 must fail. Then the shell (mobile.md §6.1):
- The viewport meta gets `viewport-fit=cover`.
- One `theme-color` meta, set from `--ground` in `applyTheme()`.
- The `html` rules from mobile.md §4 item 2.
- Phone-only:
  - `body` and `.app` full bleed with `100vh`/`100dvh`
  - safe-area padding with `max()`
  - non-game screens scroll; `min-height` instead of `height`; `safe center`
  - `overscroll-behavior: contain` on the inner lists
  - `:active` press styles, plus the passive `touchstart` listener
  - `user-select: none` and `-webkit-touch-callout: none` on the grid

**Acceptance criteria:**
- [x] The layout checks failed on today's page at 360×780 (recorded in the commit message)
- [x] TS P3.1–P3.5 pass. `#app` fills the viewport on every portrait device, and there is no sideways scroll
- [x] D1 and D3 pass, and the phone `core` run adds under 1 minute per push in CI
**Dependencies:** P2 · **Files:** tests/e2e/{conftest,devices,layout,test_mobile}.py, pyproject.toml, web/index.html, web/js/main.js, web/css/app.css, tests/test_static.py · **Scope:** M

### P4: Header and status strip
**Description:** mobile.md §6.2.
- Row 1 is 48 px. Row 2 is 32 px: the status strip on the game screen, the title on the answers and boards screens.
- The `found-open` button reads "Found 4 of 23". Its text is set in `render()` with `textContent`, and its hit area is extended to 44 px. P4 adds it as the counter; P5 makes it open the sheet.
- All header controls are at least 44 × 44, and the wordmark is hidden below 400 px.
- On the answers and boards screens, the title moves to row 2.

**Acceptance criteria:**
- [x] TS P4.1–P4.5 pass
- [x] Each `data-testid` matches exactly one visible element at every viewport
- [x] D1 and D3 pass
**Dependencies:** P3 · **Files:** web/index.html, web/css/app.css, web/js/game.js · **Scope:** S

### P5: Found sheet
**Description:** mobile.md §6.4.
- `web/js/sheet.js` and a `<dialog class="sheet">`. The existing aside moves in on open and back on close.
- The sheet closes:
  - from its close button, Esc and a backdrop tap
  - when `PHONE_QUERY` stops matching
  - in `showScreen()`
- On close, focus returns to the Found button.
- `html:has(dialog[open])` locks scrolling.
- The `+points` flash on the Found button, with a reduced-motion variant.

**Acceptance criteria:**
- [x] TS P5.1–P5.8 pass, including focus return, no click-through, and the Tab key staying inside the sheet
- [x] D1 and D3 pass, and the found list on desktop is unchanged
**Dependencies:** P4 · **Files:** web/js/{sheet,game,screens}.js, web/index.html, web/css/app.css · **Scope:** M

### P6: Game screen phone layout
**Description:** mobile.md §5.1, §5.3 and §6.3.
- The game screen becomes a column: the compact won banner, the grid (`flex: 1`), then the action area.
- Row A is the wrapping preview, with the chips hidden. Row B is Clear and Submit (wide), both at least 48 px, with End small at the far left.
- Full-pitch tile buttons, with the tile drawn on `::before`.
- The phone-only tile font and letter-spacing rules.
- The "Tap tiles…" hint, picked in `render()` with `matchMedia("(hover: none) and (pointer: coarse)")`.

**Acceptance criteria:**
- [x] TS P6.1–P6.15 pass, including a gap click selecting the nearer tile, a head click selecting nothing, and Enter on a focused tile toggling that tile
- [x] At 10×10 in portrait without the banner, the pitch is at least 32 at widths of 360 and up (31 since the source-word tiles, 2026-10-15; see TS P6.2)
- [x] D1 and D3 pass, and flow 3 still reads "Click tiles…" at 1000×800
**Dependencies:** P5 · **Files:** web/index.html, web/css/app.css, web/js/game.js · **Scope:** M

### P7: Screen-reader announcements (all viewports)
**Description:** mobile.md §7.
- Add persistent, visually hidden `role="status"` and `role="alert"` regions. An accepted word is announced: "GEAR, 4 points. 5 of 23 found." Toasts are announced through the regions.
- Remove `aria-live` from `.solution-word`.
- Set the won banner and counter text only when it changes.
- Add `role="group"` and a name to the grid.
- The toast stops switching its own `role`, so it isn't announced twice.
- The focus ring becomes `outline: 3px solid var(--frame)` on every viewport (owner, 2026-10-13).

**Acceptance criteria:**
- [x] TS P7.1–P7.4 pass
- [x] D1 and D3 pass. The regions are visually hidden, and D1 doesn't record focus outlines, so no recorded value changes
**Dependencies:** P6 · **Files:** web/index.html, web/css/app.css, web/js/game.js · **Scope:** S

### P8: Toast on phones
**Description:** mobile.md §6.5. The toast is `min(380px, 100% − 24px)` wide, docked over the action area above the safe-area inset, and dismissed by the next tile tap. On desktop its position and timing are unchanged.
**Acceptance criteria:**
- [x] TS P8.1–P8.4 pass. The tallest toast stays inside the viewport and never overlaps the grid
- [x] Phase-1 gate: flows 2 and 4, replayed with `press()` at `env-corner` and `se-bars`, pass. D1 and D3 pass
**Dependencies:** P7 · **Files:** web/css/app.css, web/js/game.js · **Scope:** S

### ✅ Checkpoint H: phones playable
- [x] A free game and a daily game can be played at every `core` and `full` portrait device (`test_checkpoint_h_free_and_daily_by_touch`, real backend, by touch)
- [ ] Real-device test: 10×10 at 360 px wide (Galaxy S25 or another 360-wide Android). 30 deliberate taps, with misses counted and recorded in mobile.md §11 question 2
- [ ] The owner has looked at phase 1 on a phone. Before T30 ships, either this checkpoint is reached or the owner accepts R8

### P9: Claude Design: phone screens (manual, with the owner)
**Description:** Design screens 1–6 (docs/plan.md, *Designed in Claude Design*), the found sheet, the compact won banner and the header below 400 px, starting from the working phase-1 layout. Sizes: 360×780, 375×553, 440×956 and 874×402, light and dark. Settle these:
- whether "won" moves into the status strip (R5)
- the look of the ⌫ remove-last button and the End confirm dialog (both decided, owner 2026-10-13)
- a 2-px tile shadow below 36 px
- a selected-tile cue that doesn't rely on colour alone

It can start any time after checkpoint H.

**Acceptance criteria:**
- [x] The owner approves the design, and the link is in the README (no separate phone design round took place: the owner chose the Toy Blocks look for the whole game, and P10–P12 were built on it, 2026-11-29)
- [x] The decisions are recorded in docs/mobile.md (its status line lists what differs from the plan)
**Dependencies:** checkpoint H · **Files:** README.md, docs/mobile.md, docs/plan.md · **Scope:** S (mostly design work, not code)

### P10: Apply the design to the game screen
**Description:** Apply the approved game-screen design, including the End confirm dialog on phones and the ⌫ remove-last button with the Backspace key (mobile.md §6.3), the won banner, and how long rejected toasts stay up on phones (mobile.md §6.5). The confirm reuses the dialog code from P5.
**Acceptance criteria:**
- [ ] The game screen matches the design by eye at the P9 sizes (the owner's look; screenshots: `python -m scripts.mobile_shots`)
- [x] TS P10.1–P10.2 pass, and the P1–P8 phone cases still pass (2026-11-29, built on the Toy Blocks look without a separate P9 design: ⌫ at the right end of the preview row, the End confirm with Keep playing focused; rejected toasts keep their 3.2 s, since the next tap dismisses them and the alert region repeats the text. The `tile_clicked` event of ⌫ is the tile toggle's own and has no case of its own)
- [x] D1 and D3 pass (the ⌫ button is hidden on desktop, and End is unchanged there)
**Dependencies:** P9 · **Files:** web/index.html, web/css/app.css, web/js/{game,sheet}.js · **Scope:** M

### P11: Game over and past answers on phones
**Description:** mobile.md §6.6.
- **Game over:** one scrolling column; "Your words" at full width; missed words in 2 columns.
- **Past answers:** 2 columns; no `min-width` on the day; the "you" badge on its own line; the legend wraps.

**Acceptance criteria:**
- [x] TS P11.1–P11.2 pass, with 80 missed words and 120 answers (2026-11-29)
- [x] D1 and D3 pass
**Dependencies:** P9 · **Files:** web/css/app.css · **Scope:** S

### P12: Leaderboards and nickname on phones
**Description:** mobile.md §6.6.
- **Leaderboards:** equal tabs; below 400 px short labels set by `boards.js`, with the full name kept as `aria-label`; the hint wraps.
- **Nickname:**
  - form and privacy widths; the button stacks below 400 px; 48 px logo tiles
  - input attributes `enterkeyhint="go"`, `autocapitalize="off"`, `autocorrect="off"` and `spellcheck="false"`
  - no autofocus on touch devices

**Acceptance criteria:**
- [x] TS P12.1–P12.2 pass (2026-11-29; with five tabs since the friends board, and the board's hint on a line of its own)
- [x] The desktop board tests (test_flows.py:262–277) pass unchanged. D1 and D3 pass
**Dependencies:** P9 · **Files:** web/index.html, web/css/app.css, web/js/{main,boards}.js · **Scope:** S

### P13: Back gesture
**Description:** mobile.md §6.7. The answers and boards screens push a history entry, and `popstate` calls `onBack()`. Reloading on such an entry shows the game. Multiplayer's `#match/<id>` builds on this.
**Acceptance criteria:**
- [x] TS P13.1 passes: `page.go_back()` from answers and from boards returns to the game, and doesn't leave the site
- [x] Flows 1–9 pass
**Dependencies:** P5 · **Files:** web/js/{main,screens,boards}.js · **Scope:** S

### ✅ Checkpoint I: all screens on phones
- [x] Every screen passes the `full` portrait matrix (the `e2e-phones` jobs in CI)
- [x] Checkpoint I gate (TS §7): flows 1, 2 and 5–8 replayed with taps at `se-bars` and `s360` (`test_checkpoint_i_flows_1_2_and_5_to_8_by_touch`, real backend, 2026-11-29)
- [x] **Multiplayer M6 may start** (it was built ahead of this, at the owner's request, 2026-10-15)

### P14: Landscape phones
**Description:** mobile.md §6.8. Side by side, under `(min-width: 640px) and (max-height: 639px)`, which covers landscape phones and short desktop windows (owner, 2026-10-13): the grid takes the full height on the left; header, found list and actions go on the right. The landscape block repeats the phone grid rules (mobile.md §6.8). Safe-area insets apply on both sides, and an open sheet closes when the layout flips.
**Acceptance criteria:**
- [x] TS P14.1–P14.3 pass at `land` and `land-short`, with a pitch of at least 24 at 10×10 (2026-11-29)
- [x] `desk-short` (1280×600, mouse) gets the landscape layout and still reads "Click tiles…" (TS P14.3). D1 and D3 pass
**Dependencies:** checkpoint I · **Files:** web/css/app.css, web/js/sheet.js · **Scope:** M

### P15: Full matrix in CI and the shots helper
**Description:** TS §7 and §8.
- A parallel `e2e-phones` job runs `pytest -m mobile --devices=full`.
- A weekly job (`schedule:` cron plus `workflow_dispatch`) runs WebKit for `se-bars` and `promax`, layout cases only. Both are SHA-pinned with `contents: read`.
- `python -m scripts.mobile_shots` (`--device`, `--screen`, `--theme`, `--out`, `--list`, `--help`) saves screenshots to `var/shots/<sha>/<device>/<screen>-<theme>.png`. It reuses `devices.py` and the screen recipes.

**Acceptance criteria:**
- [x] Both jobs are green, and `test_static.py`'s workflow checks cover the new jobs
- [x] `python -m scripts.mobile_shots --list` prints the device ids, and `--help` documents every option
- [x] The push wall time stays under 5 minutes (1 min 46 s on 2026-10-13, phones in 8 parallel jobs; WebKit run green)
**Dependencies:** P1 (the full value comes after checkpoint I) · **Files:** .github/workflows/tests.yml, scripts/mobile_shots.py, tests/e2e/test_shots.py, tests/test_mobile_shots.py · **Scope:** M

### P16: Real-device check and docs close-out
**Description:** Run the TS §7 real-device checklist:
- iOS Safari at SE size and on a Pro Max, and Chrome on a 360-wide Android
- light and dark, with the browser bars expanded and collapsed

Then update the docs:
- docs/plan.md: *Devices* and *Layout & style*
- test-strategy.md flow 11
- the status line of mobile.md

**Acceptance criteria:**
- [ ] Every checklist item is ticked here, or opened as a follow-up task
- [x] No doc still says "desktop only" (2026-11-29: README, plan.md *Devices*, the status line of mobile.md, test-strategy.md's device note)
**Dependencies:** P14 · **Files:** docs/{plan,mobile,test-strategy}.md, README.md (line 60 says "desktop only") · **Scope:** S

### ✅ Checkpoint J: phones done
- [ ] P14–P16 are done, and the `full` matrix and the weekly WebKit job are green
- [ ] No open real-device item blocks play

### P17: Home-screen install (optional)
**Description:** mobile.md §6.9.
- `web/manifest.webmanifest`
- PNG icons: 180 (`apple-touch-icon`), 192, 512 and maskable, made once from logo.svg
- the `<link>`s in index.html

**The owner decides on R6 first** (iOS home-screen apps have their own cookie jar). Decided 2026-11-29: `display: browser`, the icon opens the browser and the cookie is shared.
**Acceptance criteria:**
- [x] TS P17.1–P17.4 pass: the manifest is served as `application/manifest+json` with the S12 headers, the icon sizes are read from the PNG headers, and the S11 route inventory is unchanged (2026-11-29: `test_p17_the_manifest_and_its_icons_are_served`)
- [x] The static test for no inline script or style passes
**Dependencies:** checkpoint J, and the R6 decision · **Files:** web/manifest.webmanifest, web/img/*.png, web/index.html, tests/test_static.py · **Scope:** S

---

## Phase 10: Coming back tomorrow (proposal, 2026-11-28; nothing here is decided)

What keeps players in other daily word games (Wordle, Spelling Bee, Connections), matched to what TRUR already has: a daily challenge, monthly boards, past answers and a nickname cookie. The tasks are in priority order. Ids say the area (L long-term motivation, U frontend, B backend) and stay fixed if the order changes.

**Facts this plan rests on (checked in the code, 2026-11-28):**
- `games` keeps `daily_date`, `score`, `won` and `ended_at` for every game, and `submissions` keeps every word. Only `events` is purged after 90 days (`db.purge_events`). So streaks, statistics and word rarity need **no new table**.
- Every game payload already carries `total_words`, so progress inside a grid can be shown without revealing answers.
- Static files come from a plain `StaticFiles` mount with no `Cache-Control` header.
- A new route has to be added to the S11 route inventory test.

| Priority | Tasks | Why this order |
| --- | --- | --- |
| **1 Unblock** | B3, T31 | CI is red on every push; two decisions shape everything after |
| **2 The return loop** | B2, L1, L4, L2, U1 | a reason to come back tomorrow, a way to tell others, and a first game that makes sense |
| **3 Depth in one session** | L3, U3, U2 | goals and feedback between the first word and the last |
| **4 Protect and compare** | B1, L5 | worth building once streaks exist and players have data to lose |
| **5 Later** | U5, L6, U4, B4, B5, L7 | useful, but none of them changes whether a player returns |

### Priority 1: Unblock

### B3: Dependency audit is red
**Description:** The CI audit step (`pip-audit -r requirements.txt`) fails on `opentelemetry-api` 1.45.1 (CVE-2026-126360, fixed in 1.45.2), so every push shows a failed `test` job although all 826 tests pass. The package is a transitive pin in both lock files. Recompile the hashed locks from `requirements.in` and `requirements-dev.in` with only that package raised, then check the diff touches nothing else.
**Acceptance criteria:**
- [x] `pip-audit -r requirements.txt` is clean, locally and in CI
- [x] `pip install --require-hashes -r requirements-dev.txt` works in a fresh venv
- [x] The lock diff changes only `opentelemetry-api` and what it forces

**Dependencies:** none · **Files:** requirements.txt, requirements-dev.txt · **Scope:** S

### T31: Decide the phase 10 scope (manual, with the owner)
**Description:** Mark every task below build, later or drop. Two decisions come first, because L1, L4, L2 and B1 depend on them:
- **What keeps a streak alive.** Options: (a) a daily game started, (b) at least one word found, (c) a win, meaning a word of 10 or more letters. Recommendation: (b) for the streak, with wins counted separately. A win-only streak would break on hard pairs through no fault of the player; (a) rewards opening the page.
- **Whether a streak must survive a lost cookie.** Options: a recovery code (B1), or accept the loss and say so in the privacy text. Recommendation: ship L1 first and add B1 in priority 4.

**Acceptance criteria:**
- [x] Both decisions are made as recommended and written into docs/plan.md (2026-11-28)
- [x] Every task below is marked build, later or drop (all of them were built by 2026-11-29: B2–B5, L1–L7, U1–U5, and H1 on top)

**Dependencies:** none · **Files:** tasks/todo.md, docs/plan.md · **Scope:** S

### Priority 2: The return loop

### B2: Statistics queries (no new table)
**Description:** A `trur/stats.py` module with one function that reads a player's daily history from `games` and `submissions`: dailies played, dailies won, current streak, best streak, best daily score, longest word, and the last 30 days as a played/won list. The streak walks `daily_date` backwards from today; a day still in play today doesn't break it. No index was needed: the query plan uses the existing UNIQUE (user_id, daily_date) index, and a test pins that.
**Acceptance criteria:**
- [x] Unit tests on the FakeClock: games at 23:59 and 00:01 UTC are two days; a skipped day resets the current streak and keeps the best; today not yet played leaves yesterday's streak standing
- [x] The streak rule is T31's, in one named function
- [x] Rows older than the 90-day event purge still count (test with a purge in between)
- [x] Hidden and flagged are handled on purpose: a flagged game still counts as played, won and for the streak (it is the player's own record), but its score and words stay out of the best score and the longest word, as on the boards; a hidden player sees their own numbers

**Dependencies:** T31 · **Files:** trur/stats.py, tests/test_stats.py, docs/architecture.md · **Scope:** M

### L1: Daily streak and personal statistics
**Why it works elsewhere:** the streak is Wordle's main reason to open the game on a dull day; its statistics screen turns single games into a record worth protecting.
**Description:** `GET /api/users/me/stats` returns B2's numbers for the cookie's player. A statistics panel shows them: four numbers in a row (played, win rate, current streak, best streak), then the last 30 days as a strip of blocks. It appears on the daily game-over screen and as a "You" tab in the leaderboards. The leaderboards button in the header shows the current streak as a small badge once it is 2 or more.

Built differently from the first draft, which asked for a header button of its own: the phone header has no room for one without losing the wordmark below 440 px (see "Where the statistics open" in docs/plan.md). The owner hasn't confirmed this yet. Also changed on the way: the game-over lists stack on phones, because the record block didn't fit beside "Your words".
**Acceptance criteria:**
- [x] The route is in the S11 inventory and returns only the caller's own data; without a cookie it answers as `/api/users/me` does
- [x] An E2E flow: finish a daily, see the streak go from 0 to 1
- [x] The panel fits a 320 px phone without sideways scrolling, and the desktop baseline is updated in the same commit (Windows here; the Linux one comes from CI in the next commit)
- [x] The streak number has a text label for screen readers: the badge is hidden from them and the button's label says "…, 4 days in a row"

**Dependencies:** B2 · **Files:** trur/api.py, web/index.html, web/js/{stats,boards,game,api}.js, web/css/app.css, tests/test_stats.py, tests/e2e/{conftest,screens,test_flows,test_mobile}.py, baselines · **Scope:** M

### L4: Next daily countdown and "see you tomorrow"
**Description:** The daily game-over screen ends in a dead end today. Add the time until the next daily ("New daily in 5 h 12 min"), counted to midnight UTC and corrected by the server's time, so a wrong device clock doesn't mislead. Under it, the streak from L1 ("3 days in a row"). When the countdown reaches zero the button becomes "Play today's daily".

The server's time comes as `server_time` in the statistics response, which this screen loads anyway, not from the `Date` response header as first planned: that header is written by uvicorn from the system clock, so the tests' FakeClock couldn't reach it, and the app's own clock is the one that decides which day it is. On phones the countdown has a row of its own above the two buttons.
**Acceptance criteria:**
- [x] With the device clock two hours off, the countdown is still right (E2E with a shifted page clock, two hours fast and two hours slow)
- [x] The text updates once a minute, not every second, and isn't announced to screen readers on each update (it sits in no live region; a test counts the writes)

**Dependencies:** L1 for the streak line · **Files:** web/js/game.js, web/index.html, web/css/app.css, tests/e2e/test_flows.py · **Scope:** S

### L2: Share a result without spoilers
**Why it works elsewhere:** Wordle spread through its shareable grid, which shows how the game went and gives nothing away.
**Description:** A Share button on the daily game-over screen. The text is built in the browser from data the page already has. Example:

    TRUR daily · 28 Nov
    42 points · 7 of 23 words · longest 10 letters
    ▮▮ ▮▮ ▮▮▮ ▮▮▮ ▮▮▮ ▮▮▮▮ ▮▮▮▮▮
    trur.fly.dev

One block per tile, one group per found word, shortest first. `navigator.share` on touch devices that have it, the clipboard otherwise, with a toast saying "Copied". No word, no letter and no source word appears in the text.

Built with two small changes: the date line carries the weekday ("Sun 11 Oct", as everywhere else in the app), and desktop browsers always copy, even where they have a share dialog, because a paste is what a desktop player wants.

**Changed 2026-12-17: the Ladder** (owner's pick of three formats in the mock, artifact LLHJZd7Z2koHypuKZLUtZa). The block line is replaced by one row per answer length, so a busy day no longer makes a long line and friends can compare how far they got on each row:

    TRUR daily · Wed 16 Dec 🏆
    477 points · 64 of 104 words
    🔥 5 days in a row

    4️⃣ 🟩🟩🟩🟩🟩⬜⬜⬜
    6️⃣ 🟨🟨🟨🟨🟨⬜⬜⬜
    8️⃣ 🟧🟧🟧🟧🟧🟧⬜⬜
    🔟 🟪
    trur.fly.dev

The trophy is for a won day, the flame line for a streak of two days or more (the header badge's rule). The rows of 4, 6 and 8 letters are bars of 8 squares that fill in proportion to the answers of that length found: one found word always shows, and all but one never reads as all (`filled` in share.js). The row of 10 or more letters is one square, purple when found. A length with no answer has no row, and a word of 12 letters counts in the 10 row. The server sends the answers per length as `length_totals`, only with a finished daily game; a game closed by the page itself comes without it and shares its first lines and the link. "Longest N letters" is gone from the text, as the ladder shows it. The link stays the bare host, as before. Emoji look different on each device; the key is colour = length.

**Acceptance criteria:**
- [x] A test builds the text for the fixture daily and checks no answer word and no source word is in it
- [x] Works under the current CSP with no new dependency (the browser flows fail on any console error, CSP reports included)
- [x] The button has a 44 px target on phones (checked down to 320 px)
- [x] `length_totals` is null while a daily game runs, on free and archive games, and filled for a finished daily game, also in the submit that ends it (tests/test_daily.py)
- [x] The bars: tests pin the rounding at the edges (none, one of many, all but one, all, a stale total)

**Dependencies:** T31 · **Files:** web/js/share.js, web/js/game.js, web/index.html, web/css/app.css, tests/e2e/test_flows.py · **Scope:** S (the Ladder: trur/games.py, tests/test_daily.py, tests/e2e/conftest.py as well)

### U1: First-visit "How to play"
**Description:** The rule a newcomer has to get is that a tile is its column letter plus its row letter, and a word is a chain of tiles. Three steps, each one picture and one sentence, using the logo's own example (T U across, R R down, tiles TR and UR): (1) how a tile gets its two letters, (2) pick tiles in order to spell a word, (3) longer words score more: tiles squared, and three wrong tries end the game. Shown once after the nickname screen, remembered in `localStorage`, and reachable from a "?" button in the game's action area, left of End.

The "?" is not in the header as first planned: the phone header has no room for another button (see "Where 'How to play' opens" in docs/plan.md; the owner hasn't confirmed this yet). A last line under the three steps says how the daily is won.
**Acceptance criteria:**
- [x] It is a `<dialog>` like the found sheet: focus is trapped, Escape closes it, focus returns to the button
- [x] The pictures are the real tile styles, not images, so both themes work (the nickname screen's logo grid at a smaller size)
- [x] A returning player never sees it unasked: only the nickname flow opens it, so clearing `localStorage` doesn't bring it back

**Dependencies:** none · **Files:** web/index.html, web/js/help.js, web/js/main.js, web/css/app.css, tests/e2e/test_flows.py, baselines · **Scope:** M

### Priority 3: Depth in one session

### L3: Ranks inside one grid
**Why it works elsewhere:** Spelling Bee's ladder (Beginner … Genius) gives every session a next goal long before the player has found everything.
**Description:** Five named ranks at fixed shares of the grid's total points (for example 5, 15, 30, 50 and 70 %; the names and shares are for the owner). The server sends the rank thresholds in points with the game, so the answers stay hidden. The found panel shows the current rank and a bar to the next one; reaching a rank lights up the rank block for a moment, and on phones the Found button's flash names it ("+9 · Builder"). The game-over line names the rank reached. Free play and daily; not multiplayer.

Built with a first proposal for the names and shares: Apprentice, Builder, Crafter, Architect, Master at 5, 15, 30, 50 and 70 % (`games.RANKS`; see "Ranks inside one grid" in docs/plan.md). The owner hasn't confirmed them. The banner became a highlight, not a popup: with the first rank at 5 % almost every first word reaches it, and a popup would cover the action area on phones each time.
**Acceptance criteria:**
- [x] The thresholds are computed once at game creation and stored or derived from stored values, so a dictionary change can't shift them mid-game (as `total_words` is handled): `games.total_points`, migration 3; older games have none and show no ranks
- [x] A rank change is announced once in `#sr-status`, in the same sentence as the word that reached it
- [x] The bar has a text equivalent ("Rank 2 of 5, 6 points to the next")

**Dependencies:** T31 · **Files:** trur/games.py, trur/api.py, trur/db.py (if stored), web/js/game.js, web/index.html, web/css/app.css, tests/test_games.py, baselines · **Scope:** M

### U3: Selected tiles readable without colour
**Description:** Since the Toy Blocks restyle a selected tile and the source letters share one orange and differ only in shape. Show the pick order as a small number in the corner of each selected tile (the Newsprint mock had this). It also helps to follow long words. On tiles under 36 px the number is left out, as the multiplayer value labels are.

Built for the solo game's grid; the multiplayer grid keeps its corner for the value labels. The number is drawn by CSS from `data-order`, with empty alt text.
**Acceptance criteria:**
- [x] The number is decoration: the tile's accessible name stays its two letters, with the order in the pressed tile's description ("pick 2 of 3", `aria-description`)
- [x] The desktop baseline needed no update: it measures elements, and the number is a pseudo-element. Two browser tests check the drawn number in its place (shown, renumbered when a tile is taken back, left out on small tiles)

**Dependencies:** none · **Files:** web/js/game.js, web/js/grid.js, web/css/app.css, baselines · **Scope:** S

### U2: Feedback when a word lands
**Description:** An accepted word's tiles pop once in pick order (about 300 ms in all), and the score counts up to its new value. A rank (L3) or a daily win gets one short burst of small blocks from the banner. On phones a 10 ms vibration on accept and a longer one on reject, where `navigator.vibrate` exists. All motion is off under reduced motion. No sound.

Built in `web/js/effects.js`. A daily win throws its blocks from the won banner; a rank from the rank block, or from the Found button on phones, where the rank lives in the sheet. A word that brings both gets one burst, the win's. Under reduced motion the vibration is off too. On phones only the drawn tile pops, never the button, so its hit area stays put.
**Acceptance criteria:**
- [x] Under `prefers-reduced-motion` nothing moves, checked as the rejected shake is today (no pop, no blocks, the score is set once, no vibration)
- [x] The animation never delays the next tap: tiles are selectable while it runs (a test picks a popping tile, with mouse and by touch)

**Dependencies:** none (the rank burst needs L3) · **Files:** web/js/game.js, web/css/app.css, tests/e2e/test_mobile.py · **Scope:** S

### Priority 4: Protect and compare

### B1: Keep a player across devices and lost cookies
**Description:** Per T31. The smallest version is a recovery code: the statistics panel offers "Save my player", which shows a code of four short words once. Entering it on the nickname screen of another browser sets that browser's cookie to the same player. Stored hashed, like the token. A new code replaces the old one.

Built with these choices, none confirmed by the owner yet (see "Recovery code" in docs/plan.md):
- The four words are made up ("lodi-banu-kefa-tumo"), so no word list is needed.
- Recovering takes the nickname and the code. That lets the code be stored salted and slow-hashed (scrypt); a plain SHA-256 of a code this short could be searched in a leaked database.
- "Save my player" is on the leaderboards' "You" tab, where the statistics are.
- Recovering gives the browser a token of its own (table `user_tokens`, migration 4), so other devices stay signed in. A code keeps working until a new one replaces it.
- A browser that already has a player is refused before the code is read.
**Acceptance criteria:**
- [x] `POST /api/users/recover` is rate-limited per IP (5 tries an hour, and 10 an hour per nickname across IPs), answers the same for a wrong and an unknown code, and is in the S11 inventory
- [x] The security tests cover guessing, reuse after replacement, and a code entered while already signed in as another player
- [x] The privacy text on the nickname screen says what the code does

**Dependencies:** T31, L1 · **Files:** trur/auth.py, trur/api.py, trur/db.py (migration), web/index.html, web/js/main.js, web/js/stats.js, tests/test_auth.py, tests/test_security.py · **Scope:** M

### L5: How rare was each word
**Why it works elsewhere:** post-game comparison ("only 4 % found this") gives a reason to look at yesterday's answers and to hunt odd words today.
**Description:** `GET /api/daily/{day}/answers` gains a share per word: the part of that day's players who found it, from `submissions`. Past answers shows it as a small bar per word, and the statistics panel gains "rarest word you found". Only for closed days, and only when the day had at least a set number of players (in config), so a share never points at one person.

Built with a threshold of 5 players (`RARITY_MIN_PLAYERS`), a first value for the owner to set. "Rarest word you found" looks at the 30 days the statistics panel shows. The cache lives in memory, so a game flagged or a player hidden after the first read shows after the next restart. On the way, past answers got two columns on phones: four didn't leave room for a word, let alone its bar.
**Acceptance criteria:**
- [x] Below the player threshold no share is sent at all (neither `players` nor any `share`)
- [x] Hidden and flagged players are left out, as on the boards; so are players who found no word
- [x] The query runs once per day and is cached, checked by a test that counts queries

**Dependencies:** L1 · **Files:** trur/daily.py, trur/api.py, trur/config.py, web/js/game.js, web/css/app.css, tests/test_daily.py · **Scope:** M

### Priority 5: Later

### U5: Design pass for the multiplayer screens
**Description:** Lobby, match, vote and results took the Toy Blocks look by rule and have had no design pass of their own (open since M6). First add them to the shots helper and to the desktop baseline states, then review them on the Claude Design canvas with the owner and apply the result.

Step one is done (2026-11-29): the test fake answers the match routes from a MatchView, so `lobby-queue`, `lobby-found`, `match`, `vote` and `results` are states like the solo screens, in the shots helper and in both desktop baselines. The review with the owner is open. What the first look showed, to bring to it:
- Match, desktop: the hint in the word well is cut to "Click tiles"; the Showcase word button takes its room.
- Match: the value labels ("75%") sit on the tile's lower edge and stick out of it on phones.
- Match, phones: Submit drops to a row of its own under Showcase word and Clear.
- Vote: three word buttons and three slots at the top, then an empty screen.
- Results: the fourth player is cut at the fold with nothing to say the list scrolls.
**Acceptance criteria:**
- [x] `scripts.mobile_shots --list` shows the five multiplayer screens
- [x] The five findings are fixed, each with a test in tests/e2e/test_match_design.py (2026-11-29; the owner chose "just fix the five" over a canvas review, so there are no artboards to link): the whole hint on desktop, value labels on the drawn tile, the three match buttons on one row from 320 px, the vote centred on desktop and one wide button per word on phones (the button carries "1st · 5 points"; phones show no slots), a "More below" cue on the results while the list runs on under the fold

**Dependencies:** none · **Files:** tests/e2e/screens.py, scripts/mobile_shots.py, web/css/app.css, docs/multiplayer.md, baselines · **Scope:** M

### L6: Daily archive
**Description:** Past answers gets a "Play this day" button, shown before the answers are. An archive game is a new mode that never reaches a board, a streak or the rarity shares.

Built as mode `archive` in the API and as a daily game with `archive = 1` in the database (migration 5): a new value in the `mode` checks would have meant rebuilding `games` and `submissions`. Rules chosen on the way, for the owner to confirm (docs/plan.md, "Daily archive"): a day played live can't be replayed; a replayed day can't be replayed again; one archive game at a time; it closes at midnight UTC of the day it was started. A reload opens the free game, and Past answers leads back to the open archive game.
**Acceptance criteria:**
- [x] The API tests show an archive game can't change `rankings` or B2's numbers (nor a board, nor the day's rarity shares)
- [x] Opening the answers for a day ends any archive game on it (the reader's own; the page then shows the game over)

**Dependencies:** T31 · **Files:** trur/games.py, trur/api.py, trur/db.py (migration for the mode check), web/js/game.js, tests/test_games.py · **Scope:** M

### U4: Typing on desktop
**Description:** Typing two letters selects the matching tile (the first unused one when a pair exists twice), Backspace removes the last tile, Enter submits, Escape clears. Off while a text field has focus.

Built for the solo game. A typed first letter shows in the word well as "G…" until the second comes. Two letters that match no free tile are dropped. Keys with Ctrl, Alt or the Windows/Command key are left to the browser, and Enter on a focused button or tile presses it, as before; typing a tile takes the focus off a tile clicked earlier, so Enter then submits.
**Acceptance criteria:**
- [x] No global shortcut fires while the nickname field or a dialog has focus (nor on another screen)
- [x] An E2E flow spells GEAR by typing

**Dependencies:** none · **Files:** web/js/game.js, tests/e2e/test_flows.py · **Scope:** S

### B4: The whole suite in one process
**Description:** `pytest -m "not smoke"` in one process fails eight tests in test_daily, test_games and test_lobby with "asyncio.run() cannot be called from a running event loop" once the browser tests have run first. Each file passes alone, and CI runs the groups in separate jobs, so only local full runs are hit. First check whether `main` before the restyle shows it too.

Cause: Playwright's sync API keeps an event loop running in the main thread for as long as its session-wide browser fixtures live, and `asyncio.run()` refuses to start under a running loop. The restyle had nothing to do with it; one browser test followed by tests/test_games.py is enough to show it (15 failures). Fixed in the tests: `tests.conftest.run_async` runs `asyncio.run()` in a thread of its own, and the nine calls use it.
**Acceptance criteria:**
- [x] One local `pytest -m "not smoke"` run is green, or the README says to run the two groups separately and why

**Dependencies:** none · **Files:** tests/conftest.py or README.md · **Scope:** S

### B5: Caching for the static files
**Description:** The static mount sends no `Cache-Control`, so browsers decide for themselves how long to keep the stylesheet and scripts. Measure a repeat visit first. If files are refetched or served stale after a deploy, add a version to the asset URLs in index.html and a long lifetime for versioned files and the font.

Measured: no `Cache-Control`, an `ETag` on every file, a 304 on revalidation. So a browser guessed the lifetime, and a stale script against a new page was possible after a deploy. Decided against versioned URLs, which would need a build step for the scripts' imports of each other: the page, scripts, stylesheet and images now say `no-cache` (revalidated on every load, a 304 while unchanged), and the font is kept for a year.
**Acceptance criteria:**
- [x] A note in docs/architecture.md says what was measured and what was decided

**Dependencies:** none · **Files:** trur/app.py, web/index.html, docs/architecture.md, tests/test_static.py · **Scope:** S

### H1: Hints chosen when a game starts
**Description:** From the Beginner Mode mock (2026-11-29): four hints, freely mixed and fixed for the game. Colour gradient, grey unused pairs, numbers, start pairs with an orange border. For free play, a replayed day and multiplayer; the daily challenge takes none. Rules and the owner's decisions: docs/plan.md, "Hints". Server: `trur/hints.py`, migration 7 (`games.hints`, `rankings.hints`, `matches.hints`). Page: `web/js/hints.js`.
**Acceptance criteria:**
- [x] `POST /api/games` takes `hints` for free and archive games and refuses them for the daily (422); the state and every submit answer carry the numbers for the words still to find, and nothing else
- [x] The numbers drop when a word is found, stay on a duplicate or a wrong word, and come back after a reload
- [x] Multiplayer: the first player in the queue sets the hints; the idle view shows a forming match's hints; joining with other hints is a 409; each player gets their own numbers
- [x] The board marks a best score played with hints; an equal score without hints takes the mark off
- [x] The dialog offers the four switches before a new free game, a new replay and a new match, remembers the choice, and shows a forming match's hints read-only with Join / Not now
- [x] The legend is a popup behind a "Legend" button that exists only in a game with hints; without hints the game screen is as before
- [x] Works from 320 px in both themes; a picked tile is orange whatever its hint (tests/test_hints.py, tests/e2e/test_hints_ui.py)

- [x] Added 2026-12-17: a fifth switch, word hints (rules in docs/plan.md, "Hints"); the dialog fits a 320 × 568 phone without scrolling

**Dependencies:** none · **Files:** trur/hints.py, trur/games.py, trur/lobby.py, trur/rankings.py, trur/api.py, trur/db.py, web/js/hints.js, web/js/game.js, web/js/match.js, web/js/boards.js, web/index.html, web/css/app.css · **Scope:** L

### L7: Friends board
**Why it works elsewhere:** small private groups compare results far longer than strangers on a global board.
**Description:** A board for a group joined by a short code, showing today's daily and the month. No accounts: the code is the membership, and a player can leave. The largest item here, and the only one that adds a new kind of data.
**Acceptance criteria:**
Marked build by the owner on 2026-11-29, with: one group per player, the month ranked by days won, scores only. Built the same day; my own choices are in docs/plan.md, "Friends board".
- [x] A player starts a group and gets a 6-character code without look-alike characters; a second player joins with it, typed in any case, with or without the hyphen
- [x] A player is in one group at most: starting or joining a second is a 409, and leaving frees them
- [x] The board lists the caller's group only: rank, nickname, today's daily score (– before they finish) and days won this month, the caller's row marked
- [x] A day is won by the group's top daily score, shared on a tie, never with 0, and today only once it is over; flagged and archive games and hidden players are left out as on the public boards
- [x] A wrong and a malformed code get the same 404; tries are rate-limited per player and per IP; a full group (20) takes nobody
- [x] The last member to leave deletes the group; deleting a player removes their membership (migration 6, ON DELETE CASCADE)
- [x] The four routes are in the S11 inventory and in the sweep for leaked words; bodies are strict
- [x] The "Friends" tab works from 320 px: start, join, the code with Copy, the table, Leave with a second step (tests/e2e/test_friends_board.py); all five tabs fit the row

**Dependencies:** T31, B1 · **Files:** to be planned · **Scope:** L

### W1: Welcome screen
**Description:** Asked for by the owner on 2026-12-31: a first screen that leads to the daily, a free game, multiplayer, the settings, yesterday's and earlier daily words, and the documentation and help. Decisions: docs/plan.md, "Welcome screen".
**Acceptance criteria:**
- [x] A visit and a new nickname lead to it, and no game is started before a button is pressed
- [x] Each of the six buttons leads on, and Back, the browser's Back and the logo lead back; the logo is off during a match and its vote
- [x] A reload in the middle of a free or daily game returns to that game and never starts a new one
- [x] Fits every test device from 320 px, portrait and landscape, without scrolling (tests/e2e/test_welcome.py)
- [x] The Linux layout baseline has the three new states (welcome, guide, settings): from the first CI run's trace artifact

**Dependencies:** none · **Files:** web/js/welcome.js, web/js/settings.js, web/js/{main,screens,game,match,boards,help,recovery}.js, web/index.html, web/css/app.css, tests/e2e/* · **Scope:** M

### W2: Picked tiles in a tray, drag to reorder
**Description:** The picked tiles sit in a row under the grid, in word order, and can be moved. Built on 2026-12-25, merged on 2026-12-31 (owner). On desktop the solo game's tray takes the full-width row and the word stands beside the buttons; on phones, and in Multi on every screen, the tray takes the word's place while tiles are picked.
**Acceptance criteria:**
- [x] A chip moves by mouse, finger, or the left and right arrow keys; the finger drag is tested in the solo game and in Multi on every phone size (tests/e2e/test_tray.py)
- [x] Up to 10 chips fit the row from 320 px
- [x] No word is cut off beside the buttons: checked with every solution of 12 and 14 letters in the committed daily pairs, with and without hints
- [x] Both layout baselines measured on their own system

**Dependencies:** none · **Files:** web/js/tray.js, web/js/{game,match}.js, web/index.html, web/css/app.css, docs/mobile.md, tests/e2e/* · **Scope:** S
