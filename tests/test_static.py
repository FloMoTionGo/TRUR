"""AST guards over trur/ and scripts/ (docs/test-strategy.md §1–§2), and the workflow checks (S10)."""

import ast
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCES = sorted(p for d in ("trur", "scripts") for p in (ROOT / d).rglob("*.py"))

CLOCK_FILE = Path("trur/clock.py")
TIME_READS = {("datetime", "now"), ("datetime", "utcnow"), ("date", "today"), ("time", "time"), ("time", "time_ns")}
# Only these modules may import web-framework packages (docs/architecture.md §2).
FRAMEWORK_MODULES = {"fastapi", "starlette", "pydantic"}
FRAMEWORK_FILES = {Path("trur/api.py"), Path("trur/app.py"), Path("trur/security.py")}


def _rel(path: Path) -> Path:
    return path.relative_to(ROOT)


def time_reads(source: str) -> list[str]:
    """Calls that read the system time: datetime.now(), date.today(), time.time(), …"""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            value = node.func.value
            owner = value.attr if isinstance(value, ast.Attribute) else getattr(value, "id", None)
            if (owner, node.func.attr) in TIME_READS:
                found.append(f"line {node.lineno}: {owner}.{node.func.attr}()")
        elif isinstance(node, ast.ImportFrom) and node.module == "time":
            found += [f"line {node.lineno}: from time import {a.name}" for a in node.names if a.name in ("time", "time_ns")]
    return found


def global_random(source: str) -> list[str]:
    """Uses of the shared module-level RNG. Only random.Random(...) instances are allowed."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "random"
            and node.attr != "Random"
        ):
            found.append(f"line {node.lineno}: random.{node.attr}")
        elif isinstance(node, ast.ImportFrom) and node.module == "random":
            found += [f"line {node.lineno}: from random import {a.name}" for a in node.names if a.name != "Random"]
    return found


def framework_imports(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        found += [f"line {node.lineno}: {n}" for n in names if n.split(".")[0] in FRAMEWORK_MODULES]
    return found


@pytest.mark.parametrize("path", [p for p in SOURCES if _rel(p) != CLOCK_FILE], ids=lambda p: str(_rel(p)))
def test_time_is_read_only_in_clock(path: Path) -> None:
    assert time_reads(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: str(_rel(p)))
def test_no_global_random(path: Path) -> None:
    assert global_random(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", [p for p in SOURCES if _rel(p) not in FRAMEWORK_FILES], ids=lambda p: str(_rel(p)))
def test_framework_only_in_web_layer(path: Path) -> None:
    assert framework_imports(path.read_text(encoding="utf-8")) == []


EXECUTE = {"execute", "executemany", "executescript"}


def built_sql(source: str) -> list[str]:
    """execute*() calls whose SQL is built with an f-string, %, + or .format() (S1).

    db.migrate is the one exception: it runs constant migration SQL with executescript.
    """
    found = []
    tree = ast.parse(source)
    allowed = {
        id(node)
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef) and fn.name == "migrate"
        for node in ast.walk(fn)
    }
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in EXECUTE):
            continue
        if node.func.attr == "executescript" and id(node) not in allowed:
            found.append(f"line {node.lineno}: executescript outside db.migrate")
        if not node.args or id(node) in allowed:
            continue
        sql = node.args[0]
        formatted = isinstance(sql, ast.Call) and isinstance(sql.func, ast.Attribute) and sql.func.attr == "format"
        if isinstance(sql, (ast.JoinedStr, ast.BinOp)) or formatted:
            found.append(f"line {node.lineno}: SQL built from strings")
    return found


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: str(_rel(p)))
def test_sql_is_never_built_from_strings(path: Path) -> None:
    assert built_sql(path.read_text(encoding="utf-8")) == []


# The multiplayer modules are stdlib-only, plus these trur modules (docs/architecture.md §2).
STDLIB_SIDE = {
    Path("trur/match.py"): {"trur.solver"},
    Path("trur/lobby.py"): {"trur.match", "trur.solver", "trur.errors", "trur.config", "trur.clock", "trur.hints"},
}


def outside_imports(source: str, allowed: set[str]) -> list[str]:
    """Imports that are neither stdlib nor one of the `allowed` trur modules."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [f"trur.{a.name}" for a in node.names] if node.module == "trur" else [node.module]
        else:
            continue
        found += [
            f"line {node.lineno}: {n}" for n in names
            if n.split(".")[0] not in sys.stdlib_module_names and n not in allowed
        ]
    return found


@pytest.mark.parametrize("path", sorted(STDLIB_SIDE), ids=str)
def test_multiplayer_modules_are_stdlib_only(path: Path) -> None:
    assert outside_imports((ROOT / path).read_text(encoding="utf-8"), STDLIB_SIDE[path]) == []


@pytest.mark.parametrize("name", ["test_match.py", "test_lobby.py"])
def test_match_tests_never_sleep(name: str) -> None:
    """Lobby and rules tests drive time with the FakeClock (docs/test-strategy.md §6)."""
    assert "sleep" not in (ROOT / "tests" / name).read_text(encoding="utf-8")


def test_guards_catch_planted_code() -> None:
    planted = (
        "import datetime, time, random\n"
        "from time import time as t\n"
        "from random import choice\n"
        "from fastapi import FastAPI\n"
        "a = datetime.datetime.now()\n"
        "b = datetime.date.today()\n"
        "c = time.time()\n"
        "d = random.choice([1, 2])\n"
        "e = random.Random(1).choice([1, 2])\n"
    )
    assert len(time_reads(planted)) == 4
    assert len(global_random(planted)) == 2  # random.choice and `from random import choice`; Random(1) is fine
    assert len(framework_imports(planted)) == 1
    assert outside_imports(planted, set()) == ["line 4: fastapi"]
    assert outside_imports("from trur import db, match\nfrom trur.solver import Tile\n", {"trur.match"}) == [
        "line 1: trur.db", "line 2: trur.solver",
    ]
    sql = (
        "conn.execute(f'SELECT * FROM users WHERE nickname = {nick}')\n"
        "conn.execute('SELECT * FROM games WHERE id = ' + game_id)\n"
        "conn.execute('SELECT %s' % x)\n"
        "conn.execute('SELECT {}'.format(x))\n"
        "conn.executescript(user_sql)\n"
        "conn.execute('SELECT * FROM games WHERE id = ?', (game_id,))\n"
        "def migrate(conn):\n    conn.executescript(f'BEGIN;{SQL}COMMIT;')\n"
    )
    assert len(built_sql(sql)) == 5  # the placeholder query and db.migrate's constant SQL are fine


# --- the frontend in web/ (CSP: default-src 'self'; S8: text only through textContent) ---

WEB = ROOT / "web"
HTML_FILES = sorted(WEB.rglob("*.html"))
JS_FILES = sorted(WEB.rglob("*.js"))


@pytest.mark.parametrize("path", HTML_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_html_has_no_inline_script_or_style(path: Path) -> None:
    html = path.read_text(encoding="utf-8")
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html) is None, "inline <script>"
    assert re.search(r"<style\b", html) is None, "<style> element"
    assert re.search(r"\sstyle=", html) is None, "style attribute"
    assert re.search(r"\son[a-z]+=", html) is None, "inline event handler"
    assert re.search(r"(src|href)=\"(https?:)?//", html) is None, "external resource"


def test_page_meta_for_phones() -> None:
    """TS P3.1: zoom stays possible, the page reaches under the notch, and one theme-color follows the toggle."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert re.findall(r'<meta name="viewport" content="([^"]*)">', html) == [
        "width=device-width, initial-scale=1, viewport-fit=cover"
    ]
    assert "user-scalable" not in html and "maximum-scale" not in html
    theme = re.findall(r'<meta name="theme-color"[^>]*>', html)
    assert len(theme) == 1 and "media=" not in theme[0]


@pytest.mark.parametrize("path", JS_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_js_never_parses_html(path: Path) -> None:
    js = path.read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in js, sink


def test_web_guards_catch_planted_code(tmp_path: Path) -> None:
    assert re.search(r"<script(?![^>]*\bsrc=)[^>]*>", "<script>alert(1)</script>")
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", '<script type="module" src="js/main.js"></script>')


# --- S10: workflow files ---

WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def _workflow(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["on"] = data.pop(True, data.get("on"))  # YAML 1.1 reads the key `on` as True
    return data


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_actions_are_pinned_to_a_sha(path: Path) -> None:
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", path.read_text(encoding="utf-8"), re.MULTILINE)
    assert uses and all(re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", u) for u in uses), uses


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_triggers_and_top_level_permissions(path: Path) -> None:
    wf = _workflow(path)
    assert "pull_request_target" not in wf["on"]
    assert wf["permissions"] == {"contents": "read"}


def test_only_the_pick_job_may_write() -> None:
    writers = {
        (path.name, name): job["permissions"]
        for path in WORKFLOWS
        for name, job in _workflow(path)["jobs"].items()
        if "write" in (job.get("permissions") or {}).values()
    }
    assert writers == {("daily-challenge.yml", "pick"): {"contents": "write"}}


def test_daily_challenge_workflow() -> None:
    wf = _workflow(ROOT / ".github" / "workflows" / "daily-challenge.yml")
    assert wf["on"]["schedule"] == [{"cron": "17 21 * * *"}]
    assert wf["on"]["workflow_dispatch"]["inputs"]["dry_run"] == {
        "description": "Only print the picks, commit nothing", "type": "boolean", "default": False,
    }
    assert wf["concurrency"]["group"] and wf["concurrency"]["cancel-in-progress"] is False
    steps = wf["jobs"]["pick"]["steps"]
    commit = next(s for s in steps if s.get("name") == "Commit")
    assert commit["if"] == "${{ !inputs.dry_run }}"  # scheduled runs have no inputs, so they still commit
    assert commit["run"].index("git pull --rebase") < commit["run"].index("git push")
    assert any("python -m scripts.pick_daily" in s.get("run", "") for s in steps)
    assert "${{" not in next(s for s in steps if s.get("name") == "Pick missing pairs")["run"]  # input via env only


def test_ci_dry_runs_pick_daily() -> None:
    steps = _workflow(ROOT / ".github" / "workflows" / "tests.yml")["jobs"]["test"]["steps"]
    assert any(s.get("run") == "python -m scripts.pick_daily --dry-run" for s in steps)


def test_ci_gates_match_and_lobby_at_full_coverage() -> None:
    """--cov-fail-under only sets the overall gate (docs/test-strategy.md §6 Coverage)."""
    steps = _workflow(ROOT / ".github" / "workflows" / "tests.yml")["jobs"]["test"]["steps"]
    runs = [s.get("run", "") for s in steps]
    gate = next(i for i, r in enumerate(runs) if "--include=trur/match.py,trur/lobby.py --fail-under=100" in r)
    assert runs[gate].startswith("coverage report") and gate > next(i for i, r in enumerate(runs) if "--cov " in r)


def test_ci_runs_every_phone_device() -> None:
    """P15: the phone cases run on every device they parametrize over, one job per device, beside desktop e2e."""
    from tests.e2e.devices import DEVICES

    jobs = _workflow(ROOT / ".github" / "workflows" / "tests.yml")["jobs"]
    assert any(s.get("run", "").startswith('pytest -q -m "e2e and not mobile"') for s in jobs["e2e"]["steps"])
    phones = jobs["e2e-phones"]
    assert phones["strategy"]["matrix"]["device"] == [d.id for d in DEVICES if d.portrait]
    assert phones["strategy"]["fail-fast"] is False
    run = next(s["run"] for s in phones["steps"] if s.get("name") == "Phone cases")
    assert run.startswith('pytest -q -m mobile --devices="$DEVICE"') and "${{" not in run


def test_weekly_webkit_workflow() -> None:
    wf = _workflow(ROOT / ".github" / "workflows" / "phones-webkit.yml")
    assert set(wf["on"]) == {"schedule", "workflow_dispatch"} and len(wf["on"]["schedule"]) == 1
    steps = wf["jobs"]["webkit"]["steps"]
    assert any("playwright install --with-deps webkit" in s.get("run", "") for s in steps)
    run = next(s["run"] for s in steps if s.get("name") == "Layout cases in WebKit")
    assert "-m mobile --browser webkit --devices=se-bars,promax" in run
