"""The modules bin/ runs as scripts with `python -I`, which leaves the script's own folder off sys.path: each puts it
back before its first import of another Pointe module, or the command fails before it starts.

`pointe notify test` failed that way from 2026-12-06 on: sinks.py imported readout at the top and put its folder on the
path only in its __main__ block, below. Nothing ran the command.

    uv run pytest -q tests/test_entry_points.py
"""

import ast
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))
from test_scripts_token import FakeDaemon  # noqa: E402

SCRIPT = re.compile(r'(?:python3?|"\$PY") -I "?(?:\$BIN/\.\./|\$ROOT/)?(pointe/[\w/]+\.py)"?((?: [^;|&#]*)?)')  # $PY: bin/pointe's own Python


def _entry_points() -> dict[str, str]:
    """Each script bin/ runs with python -I, and the arguments bin/pointe passes it (first seen)."""
    found: dict[str, str] = {}
    for f in sorted((ROOT / "bin").iterdir()):
        if f.is_file():
            for m in SCRIPT.finditer(f.read_text(errors="ignore")):
                found.setdefault(m.group(1), m.group(2).strip())
    return found


def _siblings() -> set[str]:
    pointe = ROOT / "pointe"
    return {p.stem for p in pointe.glob("*.py")} | {p.name for p in pointe.iterdir() if (p / "__init__.py").exists()}


def _imported_before_the_path_fix(path: Path) -> list[str]:
    """Pointe modules a script imports at its top level before a top-level statement puts a folder on sys.path, in
    file order: a __main__ block at the end comes after them all."""
    siblings, found = _siblings(), []
    for node in ast.parse(path.read_text()).body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)) and "sys.path" in ast.unparse(node):
            return found
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in siblings]
        elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] in siblings:
            found.append(node.module)
    return found


def test_the_scripts_are_found():
    assert {"pointe/sinks.py", "pointe/keys.py", "pointe/guests.py", "pointe/uninstall.py"} <= set(_entry_points())


@pytest.mark.parametrize("script", sorted(_entry_points()))
def test_a_script_run_with_python_I_finds_its_own_modules(script):
    assert not _imported_before_the_path_fix(ROOT / script), f"{script} imports these before its folder is on sys.path"


def test_pointe_notify_test_runs_and_says_what_each_sink_did(tmp_path):
    """The command as bin/pointe runs it (its python -I line, from the checkout), against a stand-in Pointe whose one
    sink sent the test message."""
    line = next(x for x in (ROOT / "bin" / "pointe").read_text().splitlines() if x.strip().startswith("notify)") and "python -I" in x)
    command = shlex.split(line.split("python -I", 1)[1].split(";;")[0].replace('"$@"', "test"))
    assert command == ["pointe/sinks.py", "test"], line
    pointe = FakeDaemon(tmp_path / "state", {"results": {"webhook": "sent"}})
    try:
        got = subprocess.run([sys.executable, "-I", *command], cwd=ROOT, env=pointe.env(), capture_output=True,
                             text=True, timeout=60)
    finally:
        pointe.close()
    assert got.returncode == 0, got.stderr[-2000:]
    assert got.stdout.splitlines() == ["With the saved settings:", "webhook: sent"]
    assert [r["path"] for r in pointe.requests] == ["/voice/sinks/test"]
    assert json.loads(pointe.requests[0]["body"]) == {}
