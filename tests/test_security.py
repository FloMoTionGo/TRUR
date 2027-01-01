"""Security tests: S2 acting as another player, S4 submit gap, S7 body size and rate limits, S9 database file,
S12 headers and errors (TS §4)."""

import base64
import json
import logging
import random
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx import Response

from tests.conftest import ORIGIN, FakeClock, db_snapshot, make_client, make_settings
from trur import app as app_module
from trur.api import router as api_router
from trur.app import create_app
from trur.auth import COOKIE
from trur.config import Settings
from trur.errors import ApiError
from trur.security import CSP, HSTS, RateLimiter

MAX = 16_384


def add_test_routes(app: FastAPI) -> None:
    """Test-only routes, put ahead of any static mount at "/"."""

    def boom() -> None:
        raise RuntimeError("secret detail: sqlite syntax error near users")

    def needs_int(x: int) -> dict:
        return {"x": x}

    def echo(body: dict) -> dict:
        return {"keys": len(body)}

    before = len(app.router.routes)
    app.add_api_route("/api/test/boom", boom, methods=["GET"])
    app.add_api_route("/api/test/int", needs_int, methods=["GET"])
    app.add_api_route("/api/test/echo", echo, methods=["POST"])
    new = app.router.routes[before:]
    del app.router.routes[before:]
    app.router.routes[0:0] = new


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>TRUR</title>", encoding="utf-8")
    (web / "app.js").write_text("export {};", encoding="utf-8")
    return web


@pytest.fixture
def web_client(db_path: Path, web_dir: Path, clock: FakeClock) -> Iterator[TestClient]:
    """The database sits next to web/ in tmp_path, the way a misconfigured root would expose it."""
    app = create_app(make_settings(db_path.parent, web_dir=web_dir), clock)
    add_test_routes(app)
    with make_client(app) as c:
        yield c


@pytest.fixture
def test_client(app: FastAPI) -> Iterator[TestClient]:
    add_test_routes(app)
    with make_client(app) as c:
        yield c


def assert_envelope(response, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    assert set(response.json()) == {"error"}
    assert response.json()["error"]["code"] == code
    assert isinstance(response.json()["error"]["message"], str)


# --- startup, health, docs ---

def test_healthz_is_ok_sets_no_cookie_and_writes_nothing(client: TestClient, db_path: Path) -> None:
    before = db_snapshot(db_path)
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert "set-cookie" not in r.headers
    assert db_snapshot(db_path) == before


def test_startup_creates_the_data_dir_and_database(tmp_path: Path, clock: FakeClock) -> None:
    data_dir = tmp_path / "new" / "data"
    with make_client(create_app(make_settings(data_dir), clock)) as c:
        assert c.get("/healthz").status_code == 200
    conn = sqlite3.connect(data_dir / "trur.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM words WHERE is_source = 1").fetchone()[0] == 6
    finally:
        conn.close()


def test_startup_purges_old_events(db_path: Path, app: FastAPI) -> None:
    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT INTO events (type, created_at) VALUES ('tile_clicked', ?)",
        [("2026-07-13T12:00:00.000000Z",), ("2026-07-13T12:00:01.000000Z",)],  # T − 90 d and T − 90 d + 1 s
    )
    conn.commit()
    conn.close()
    with make_client(app):
        pass
    conn = sqlite3.connect(db_path)
    try:
        assert [r[0] for r in conn.execute("SELECT created_at FROM events")] == ["2026-07-13T12:00:01.000000Z"]
    finally:
        conn.close()


def test_startup_refuses_an_old_sqlite(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module.sqlite3, "sqlite_version_info", (3, 36, 0))
    with pytest.raises(RuntimeError, match="STRICT"):
        with make_client(app):
            pass


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_are_off_unless_debug(client: TestClient, settings: Settings, clock: FakeClock, path: str) -> None:
    assert_envelope(client.get(path), 404, "not_found")
    debug_app = create_app(make_settings(settings.data_dir, debug=True), clock)
    with make_client(debug_app) as c:
        assert c.get(path).status_code == 200


# --- S9: the database file ---

@pytest.mark.parametrize(
    "path",
    [
        "/trur.db",
        "/var/trur.db",
        "/../var/trur.db",
        "/%2e%2e/var/trur.db",
        "/%2e%2e/trur.db",
        "/..%2ftrur.db",
        "/.git/config",
        "/fly.toml",
        "/trur/app.py",
        "/data/words.txt",
    ],
)
def test_database_and_repo_files_are_not_downloadable(web_client: TestClient, path: str) -> None:
    r = web_client.get(path)
    assert r.status_code == 404
    assert b"SQLite format" not in r.content


def test_web_dir_is_served(web_client: TestClient) -> None:
    assert web_client.get("/").text.startswith("<!doctype html>")
    assert web_client.get("/app.js").status_code == 200


def test_nothing_is_mounted_without_a_web_dir(settings: Settings, clock: FakeClock) -> None:
    app = create_app(make_settings(settings.data_dir, web_dir=settings.data_dir / "missing"), clock)
    with make_client(app) as c:
        assert_envelope(c.get("/"), 404, "not_found")
        assert c.get("/healthz").status_code == 200


def test_default_database_location_is_var() -> None:
    s = Settings()
    assert s.db_path == Path("var") / "trur.db"
    assert Path("web") not in s.db_path.parents and Path("data") not in s.db_path.parents


# --- S12: headers and errors ---

@pytest.mark.parametrize(
    "method, path, status",
    [
        ("GET", "/", 200),  # HTML
        ("GET", "/app.js", 200),  # JS
        ("GET", "/healthz", 200),  # JSON
        ("GET", "/no-such-file", 404),
        ("GET", "/api/no-such-route", 404),
        ("POST", "/healthz", 405),
        ("GET", "/api/test/int?x=abc", 422),
        ("GET", "/api/test/boom", 500),
    ],
)
def test_security_headers_on_every_response(web_client: TestClient, method: str, path: str, status: int) -> None:
    r = web_client.request(method, path)
    assert r.status_code == status
    assert r.headers["content-security-policy"] == CSP
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" not in r.headers  # off outside production
    assert (r.headers.get("cache-control") == "no-store") == path.startswith("/api/")


def test_hsts_when_enabled(settings: Settings, clock: FakeClock) -> None:
    with make_client(create_app(make_settings(settings.data_dir, hsts=True), clock)) as c:
        assert c.get("/healthz").headers["strict-transport-security"] == HSTS


def test_error_envelopes(test_client: TestClient) -> None:
    assert_envelope(test_client.get("/api/nope"), 404, "not_found")
    assert_envelope(test_client.post("/healthz"), 405, "method_not_allowed")
    r = test_client.get("/api/test/int?x=<script>")
    assert_envelope(r, 422, "invalid_request")
    assert r.json()["error"]["fields"] == ["x"]
    assert "<script>" not in r.text  # never echoes the input


def test_a_raising_route_returns_the_generic_envelope(test_client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="trur"):
        r = test_client.get("/api/test/boom")
    assert_envelope(r, 500, "internal_error")
    for leak in ("Traceback", "RuntimeError", "secret", "sqlite", "syntax"):
        assert leak not in r.text
    assert "secret detail" in caplog.text  # the details go to the log


# --- S7: body size ---

def test_body_at_the_cap_is_accepted(test_client: TestClient) -> None:
    body = b'{"a":"' + b"x" * (MAX - 8) + b'"}'
    assert len(body) == MAX
    assert test_client.post("/api/test/echo", content=body, headers={"Content-Type": "application/json"}).status_code == 200


def test_body_over_the_cap_is_413(test_client: TestClient, db_path: Path) -> None:
    before = db_snapshot(db_path)
    body = b'{"a":"' + b"x" * (MAX - 7) + b'"}'
    r = test_client.post("/api/test/echo", content=body, headers={"Content-Type": "application/json"})
    assert_envelope(r, 413, "payload_too_large")
    assert r.headers["content-security-policy"] == CSP
    assert db_snapshot(db_path) == before


@pytest.mark.parametrize("chunk", [1024, MAX + 1])
def test_chunked_body_over_the_cap_is_413(test_client: TestClient, chunk: int) -> None:
    total = MAX + 1

    def body() -> Iterator[bytes]:
        sent = 0
        while sent < total:
            part = min(chunk, total - sent)
            sent += part
            yield b"x" * part

    r = test_client.post("/api/test/echo", content=body(), headers={"Content-Type": "application/json"})
    assert "content-length" not in r.request.headers
    assert_envelope(r, 413, "payload_too_large")



# --- S7 and S4: rate limits (T17) ---

USERS = "/api/users"
IP_A, IP_B = "203.0.113.7", "198.51.100.9"
Limited = Callable[..., TestClient]


@pytest.fixture
def limited(db_path: Path, clock: FakeClock, garden_seed: int) -> Iterator[Limited]:
    """limited(rl_...=n) gives a client on an app with those limits switched on (conftest turns them all off)."""
    made: list[TestClient] = []

    def make(**overrides: object) -> TestClient:
        app = create_app(make_settings(db_path.parent, **overrides), clock, random.Random(garden_seed))
        c = make_client(app).__enter__()
        made.append(c)
        return c

    yield make
    for c in made:
        c.__exit__(None, None, None)


def register(c: TestClient, nickname: str, ip: str = IP_A) -> Response:
    c.cookies.clear()  # a new browser each time
    return c.post(USERS, json={"nickname": nickname}, headers={"Fly-Client-IP": ip})


def test_sixth_new_player_from_one_ip_is_429(limited: Limited, clock: FakeClock, db_path: Path) -> None:
    c = limited(trust_fly_client_ip=True, rl_new_players_per_ip_hour=5)
    for nick in ["Anna", "Bert", "Cleo", "Dora", "Emma"]:
        assert register(c, nick).status_code == 201
    before = db_snapshot(db_path)
    r = register(c, "Finn")
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "3600"
    assert db_snapshot(db_path) == before
    assert register(c, "Finn", IP_B).status_code == 201  # a different IP
    clock.advance(3600)
    assert register(c, "Gwen").status_code == 201  # the hour has passed


def test_fly_client_ip_is_ignored_unless_trusted(limited: Limited) -> None:
    c = limited(rl_new_players_per_ip_hour=2)
    assert register(c, "Anna", "10.0.0.1").status_code == 201
    assert register(c, "Bert", "10.0.0.2").status_code == 201
    assert register(c, "Cleo", "10.0.0.3").status_code == 429  # same socket peer, whatever the header says


def test_invalid_nicknames_dont_use_up_the_limit(limited: Limited) -> None:
    c = limited(trust_fly_client_ip=True, rl_new_players_per_ip_hour=1)
    assert register(c, "<script>").status_code == 422
    assert register(c, "ab").status_code == 422
    assert register(c, "Anna").status_code == 201
    assert register(c, "Bert").status_code == 429


def test_the_ip_is_never_stored(limited: Limited, db_path: Path) -> None:
    c = limited(trust_fly_client_ip=True, rl_new_players_per_ip_hour=5)
    assert register(c, "Anna").status_code == 201
    raw = b"".join(p.read_bytes() for p in db_path.parent.glob("trur.db*"))
    assert IP_A.encode() not in raw


def test_thirty_first_game_call_in_an_hour_is_429(limited: Limited, clock: FakeClock, db_path: Path) -> None:
    c = limited(rl_games_per_player_hour=30, free_games_per_day=100)  # the daily limit isn't under test
    assert register(c, "Anna").status_code == 201
    for _ in range(30):
        assert c.post("/api/games", json={"mode": "free"}).status_code == 201
    before = db_snapshot(db_path)
    r = c.post("/api/games", json={"mode": "free"})
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "3600"
    assert db_snapshot(db_path) == before
    clock.advance(3600)
    assert c.post("/api/games", json={"mode": "free"}).status_code == 201


GEAR, DEER = [[4, 0], [5, 1]], [[4, 3], [5, 4]]  # GARDEN × SUMMER


def test_submits_under_the_gap_are_429_and_cost_nothing(limited: Limited, clock: FakeClock, db_path: Path) -> None:
    c = limited(submit_min_gap_s=1.0)
    assert register(c, "Anna").status_code == 201
    game = c.post("/api/games", json={"mode": "free"}).json()
    path = f"/api/games/{game['game_id']}/submit"
    assert c.post(path, json={"tiles": GEAR}).status_code == 200
    clock.advance(0.5)
    before = db_snapshot(db_path)
    r = c.post(path, json={"tiles": DEER})
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "1"
    assert db_snapshot(db_path) == before
    clock.advance(0.5)  # 1.0 s after the first submit
    result = c.post(path, json={"tiles": DEER}).json()
    assert result["status"] == "accepted" and result["tries_left"] == 3 and result["found_count"] == 2


def test_the_gap_is_per_game(limited: Limited) -> None:
    c = limited(submit_min_gap_s=1.0)
    games = []
    for nick in ["Anna", "Bert"]:
        assert register(c, nick).status_code == 201
        games.append((dict(c.cookies), c.post("/api/games", json={"mode": "free"}).json()))
    for cookies, game in games:  # the same moment on the FakeClock
        c.cookies.clear()
        c.cookies.update(cookies)
        assert c.post(f"/api/games/{game['game_id']}/submit", json={"tiles": GEAR}).status_code == 200


def test_per_ip_backstop_covers_every_endpoint(limited: Limited) -> None:
    c = limited(trust_fly_client_ip=True, rl_requests_per_ip_min=3)
    for _ in range(3):
        assert c.get("/healthz", headers={"Fly-Client-IP": IP_A}).status_code == 200
    r = c.get("/api/users/me", headers={"Fly-Client-IP": IP_A})
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "60"
    assert c.get("/healthz", headers={"Fly-Client-IP": IP_B}).status_code == 200


def test_rate_limiter_sliding_window(clock: FakeClock) -> None:
    limiter = RateLimiter(clock)
    limiter.check("k", 2, 10)
    clock.advance(5)
    limiter.check("k", 2, 10)
    clock.advance(4)  # t = 9
    with pytest.raises(ApiError) as exc:
        limiter.check("k", 2, 10)
    assert exc.value.status == 429 and exc.value.extra["retry_after"] == 1
    clock.advance(1)  # t = 10: the first hit leaves the window
    limiter.check("k", 2, 10)
    limiter.check("other", 2, 10)  # keys are separate


def test_rate_limiter_zero_is_off(clock: FakeClock) -> None:
    limiter = RateLimiter(clock)
    for _ in range(100):
        limiter.check("k", 0, 60)
        limiter.check("k", 1, 0)


def test_rate_limiter_drops_idle_keys(clock: FakeClock) -> None:
    limiter = RateLimiter(clock)
    limiter.SWEEP_EVERY = 2
    limiter.check("old", 1, 60)
    clock.advance(60)
    limiter.check("new", 1, 60)
    assert list(limiter._hits) == ["new"]


def test_second_events_request_within_a_second_is_429(limited: Limited, clock: FakeClock, db_path: Path) -> None:
    c = limited(rl_events_per_player_s=1)
    assert register(c, "Anna").status_code == 201
    game_id = c.post("/api/games", json={"mode": "free"}).json()["game_id"]
    body = {"events": [{"type": "selection_cleared", "game_id": game_id, "client_ms": 0}]}
    assert c.post("/api/events", json=body).status_code == 204
    before = db_snapshot(db_path)
    r = c.post("/api/events", json=body)
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "1"
    assert db_snapshot(db_path) == before
    clock.advance(1)
    assert c.post("/api/events", json=body).status_code == 204


# --- S2: acting as another player (T19) ---

Player = Callable[[str], TestClient]


def status_and_body(response: Response) -> tuple[int, dict]:
    return response.status_code, response.json()


def test_another_players_game_looks_like_a_missing_one(player: Player, db_path: Path) -> None:
    alice, bob = player("Alice"), player("Bob")
    game_id = alice.post("/api/games", json={"mode": "free"}).json()["game_id"]
    before = db_snapshot(db_path)
    games_before = sqlite3.connect(db_path).execute("SELECT * FROM games").fetchall()
    random_id = "7b0c5a0e-3d2f-4c1e-9a77-1f6e2b9d8c40"
    for gid in (game_id, random_id):
        responses = [
            bob.post(f"/api/games/{gid}/submit", json={"tiles": GEAR}),
            bob.post(f"/api/games/{gid}/end", json={}),
            bob.post("/api/events", json={"events": [{"type": "selection_cleared", "game_id": gid, "client_ms": 0}]}),
        ]
        for r in responses:
            assert_envelope(r, 404, "not_found")
        if gid == game_id:
            mine = [status_and_body(r) for r in responses]
        else:
            assert [status_and_body(r) for r in responses] == mine  # the same answer either way
    assert db_snapshot(db_path) == before
    assert sqlite3.connect(db_path).execute("SELECT * FROM games").fetchall() == games_before
    assert bob.get("/api/games/current?mode=free").json() == {"game": None}


@pytest.mark.parametrize(
    "path, body",
    [
        (USERS, {"nickname": "Mallory"}),
        ("/api/games", {"mode": "free"}),
        ("/api/games/{gid}/submit", {"tiles": GEAR}),
        ("/api/games/{gid}/end", {}),
        ("/api/events", {"events": [{"type": "selection_cleared", "game_id": "{gid}", "client_ms": 0}]}),
        ("/api/match/queue", {}),
        ("/api/match/queue/leave", {}),
        ("/api/match/queue/ready", {"ready": True}),
        ("/api/match/{gid}/submit", {"tiles": GEAR}),  # any UUID: the body is checked first
        ("/api/match/{gid}/showcase", {"tiles": GEAR}),
        ("/api/match/{gid}/vote", {"ranking": ["c1"]}),
    ],
)
def test_user_id_in_any_body_is_422(app: FastAPI, player: Player, db_path: Path, path: str, body: dict) -> None:
    alice = player("Alice")
    gid = alice.post("/api/games", json={"mode": "free"}).json()["game_id"]
    body = json.loads(json.dumps(body).replace("{gid}", gid))
    with make_client(app) as stranger:
        c = stranger if path == USERS else alice
        before = db_snapshot(db_path)
        r = c.post(path.replace("{gid}", gid), json={**body, "user_id": str(uuid.uuid4())})
        assert_envelope(r, 422, "invalid_request")
        assert db_snapshot(db_path) == before


def request_params(dependant) -> list:
    """Every client-supplied parameter of a route, through all its dependencies."""
    own = dependant.path_params + dependant.query_params + dependant.header_params
    own += dependant.cookie_params + dependant.body_params
    return own + [p for dep in dependant.dependencies for p in request_params(dep)]


def test_no_route_takes_a_user_id() -> None:
    names = set()
    for route in api_router.routes:  # every API route; app.routes wraps included routers
        if isinstance(route, APIRoute):
            names |= {name.lower() for p in request_params(route.dependant) for name in (p.name, p.alias)}
    assert {"game_id", "mode", "body"} <= names
    assert not {n for n in names if "user" in n}


def test_game_ids_are_uuid4(player: Player, clock: FakeClock) -> None:
    alice = player("Alice")
    ids = []
    for i in range(100):
        if i and i % 20 == 0:
            clock.advance(86400)  # stay under the free-games-per-day limit
        ids.append(alice.post("/api/games", json={"mode": "free"}).json()["game_id"])
    assert len(set(ids)) == 100
    assert all(uuid.UUID(i).version == 4 and str(uuid.UUID(i)) == i for i in ids)


def test_responses_never_carry_ids_hashes_or_the_token(client: TestClient, db_path: Path) -> None:
    seen: list[str] = []

    def record(r: Response) -> Response:
        headers = {k: v for k, v in r.headers.items() if k.lower() != "set-cookie"}
        seen.append(r.text + json.dumps(headers))
        return r

    c = client
    record(c.post(USERS, json={"nickname": "Alice"}))
    token = c.cookies[COOKIE]
    assert len(base64.urlsafe_b64decode(token + "=")) == 32  # 256 random bits
    game = record(c.post("/api/games", json={"mode": "free"})).json()
    gid = game["game_id"]
    record(c.get("/api/users/me"))
    record(c.get("/api/games/current?mode=free"))
    record(c.post(f"/api/games/{gid}/submit", json={"tiles": GEAR}))
    record(c.post("/api/events", json={"events": [{"type": "selection_cleared", "game_id": gid, "client_ms": 0}]}))
    record(c.post(f"/api/games/{gid}/end", json={}))
    record(c.post(f"/api/games/{gid}/end", json={}))  # 409 game_over
    record(c.post(USERS, json={"nickname": "Bob"}))  # 409 already_registered
    record(c.post("/api/games/nope/submit", json={"tiles": GEAR}))  # 404

    conn = sqlite3.connect(db_path)
    user_id, token_hash = conn.execute("SELECT id, token_hash FROM users").fetchone()
    conn.close()
    for text in seen:
        assert user_id not in text and token_hash not in text and token not in text
    raw = b"".join(p.read_bytes() for p in db_path.parent.glob("trur.db*"))
    assert token.encode() not in raw


@pytest.mark.parametrize("origin", ["https://evil.example", ORIGIN])
def test_no_cors_headers(client: TestClient, origin: str) -> None:
    preflight = client.options(
        "/api/games", headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                               "Access-Control-Request-Headers": "content-type"},
    )
    plain = client.get("/api/users/me", headers={"Origin": origin})
    for r in (preflight, plain):
        assert not [h for h in r.headers if h.lower().startswith("access-control-")]


# --- the recovery code (todo B1): guessing, reuse after replacement, a code entered while signed in ---

RECOVERY = "/api/users/me/recovery"
RECOVER = "/api/users/recover"


def recover(c: TestClient, nickname: str, code: str, ip: str = IP_A) -> Response:
    return c.post(RECOVER, json={"nickname": nickname, "code": code}, headers={"Fly-Client-IP": ip})


def player_with_code(c: TestClient, nickname: str, ip: str = IP_A) -> tuple[str, str]:
    """Register, make a code, and leave the client without a cookie. Returns (code, the player's token)."""
    assert register(c, nickname, ip).status_code == 201
    code = c.post(RECOVERY, json={}).json()["code"]
    token = c.cookies[COOKIE]
    c.cookies.clear()
    return code, token


def test_guessing_a_code_is_stopped_per_ip_whether_right_or_wrong(limited: Limited, clock: FakeClock, db_path: Path) -> None:
    c = limited(trust_fly_client_ip=True, rl_recoveries_per_ip_hour=5)
    code, _ = player_with_code(c, "Alice")
    for i in range(5):
        assert_envelope(recover(c, "Alice", f"bada-bada-bada-bad{'aeiou'[i]}"), 403, "recovery_failed")
    before = db_snapshot(db_path)
    r = recover(c, "Alice", code)  # the sixth try is refused even with the right code
    assert_envelope(r, 429, "rate_limited")
    assert r.headers["retry-after"] == "3600" and "set-cookie" not in r.headers
    assert db_snapshot(db_path) == before
    assert recover(c, "Alice", code, IP_B).status_code == 200  # the player on another network isn't locked out
    c.cookies.clear()
    clock.advance(3600)
    assert recover(c, "Alice", code).status_code == 200


def test_guessing_one_nickname_from_many_ips_is_stopped_too(limited: Limited, clock: FakeClock) -> None:
    c = limited(trust_fly_client_ip=True, rl_recoveries_per_nickname_hour=3)
    code, _ = player_with_code(c, "Alice")
    player_with_code(c, "Bob")
    for i in range(3):
        assert_envelope(recover(c, "A1ICE", "bada-bada-bada-bada", f"198.51.100.{i}"), 403, "recovery_failed")  # look-alikes count as one
    assert_envelope(recover(c, "Alice", code, "198.51.100.77"), 429, "rate_limited")
    assert_envelope(recover(c, "Bob", "bada-bada-bada-bada", "198.51.100.78"), 403, "recovery_failed")  # another nickname has its own count
    clock.advance(3600)
    assert recover(c, "Alice", code, "198.51.100.79").status_code == 200


def test_a_replaced_code_is_dead(limited: Limited, db_path: Path) -> None:
    c = limited(trust_fly_client_ip=True)
    assert register(c, "Alice").status_code == 201
    old = c.post(RECOVERY, json={}).json()["code"]
    new = c.post(RECOVERY, json={}).json()["code"]
    c.cookies.clear()
    before = db_snapshot(db_path)
    assert_envelope(recover(c, "Alice", old), 403, "recovery_failed")
    assert db_snapshot(db_path) == before and COOKIE not in c.cookies
    assert recover(c, "Alice", new).status_code == 200


def test_a_code_entered_while_signed_in_as_someone_else_is_refused_unread(limited: Limited, db_path: Path) -> None:
    """Bob's browser can't become Alice, right code or not, and the try tells nothing about the code."""
    c = limited(trust_fly_client_ip=True, rl_recoveries_per_ip_hour=1)
    code, _ = player_with_code(c, "Alice")
    assert register(c, "Bob").status_code == 201
    bob = c.cookies[COOKIE]
    before = db_snapshot(db_path)
    for attempt in (code, "bada-bada-bada-bada", code):
        r = recover(c, "Alice", attempt)
        assert_envelope(r, 409, "already_registered")
        assert "set-cookie" not in r.headers
    assert c.cookies[COOKIE] == bob and c.get("/api/users/me").json() == {"nickname": "Bob"}
    assert db_snapshot(db_path) == before
    c.cookies.clear()
    assert recover(c, "Alice", code).status_code == 200  # and none of those tries used up the one allowed per hour


def test_making_codes_is_limited_per_player(limited: Limited, clock: FakeClock) -> None:
    c = limited(trust_fly_client_ip=True, rl_recovery_codes_per_player_hour=2)
    assert register(c, "Alice").status_code == 201
    assert [c.post(RECOVERY, json={}).status_code for _ in range(3)] == [200, 200, 429]
    clock.advance(3600)
    assert c.post(RECOVERY, json={}).status_code == 200


def test_recovery_routes_take_only_json_from_our_origin(player: Player) -> None:
    alice = player("Alice")
    for path, body in ((RECOVERY, {}), (RECOVER, {"nickname": "Alice", "code": "x"})):
        assert alice.post(path, json=body, headers={"Origin": "https://evil.example"}).status_code == 403, path
        assert alice.post(path, content="nickname=Alice", headers={"Content-Type": "text/plain"}).status_code == 415, path


# --- caching for the static files (todo B5) ---

@pytest.fixture
def real_web(db_path: Path, clock: FakeClock) -> Iterator[TestClient]:
    """The app serving the real web/ folder."""
    app = create_app(make_settings(db_path.parent, web_dir=Path(__file__).resolve().parent.parent / "web"), clock)
    with make_client(app) as c:
        yield c


@pytest.mark.parametrize("path", ["/", "/index.html", "/js/main.js", "/js/game.js", "/css/app.css", "/img/favicon.svg"])
def test_the_page_and_its_scripts_are_revalidated_on_every_load(real_web: TestClient, path: str) -> None:
    r = real_web.get(path)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    again = real_web.get(path, headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.content == b""  # unchanged: no body is sent again
    assert again.headers["cache-control"] == "no-cache"
    assert again.headers["content-security-policy"] == CSP


def test_the_font_is_kept_for_a_year(real_web: TestClient) -> None:
    fonts = sorted((Path(__file__).resolve().parent.parent / "web" / "fonts").glob("*.woff2"))
    assert fonts
    for font in fonts:
        r = real_web.get(f"/fonts/{font.name}")
        assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_errors_and_the_api_get_no_static_caching(real_web: TestClient) -> None:
    assert "cache-control" not in real_web.get("/no-such-file.js").headers
    assert "cache-control" not in real_web.get("/fonts/no-such-font.woff2").headers
    assert real_web.get("/api/users/me").headers["cache-control"] == "no-store"
    assert real_web.get("/api/rankings?mode=free").headers["cache-control"] == "no-store"


def test_every_script_and_stylesheet_is_loaded_by_a_plain_url(real_web: TestClient) -> None:
    """Revalidation is what keeps a deploy consistent, so no file may be pinned by a version in its URL."""
    page = real_web.get("/").text
    assert not re.search(r'(src|href)="[^"]+\?[^"]*"', page)
