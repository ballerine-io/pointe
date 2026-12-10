"""The commands that need only the standard library run on Pointe's own Python when it has one, and on the system's
python3 only before the first sync (a plugin copy has none). On a Mac without the Command Line Tools,
/usr/bin/python3 is Apple's placeholder: it opens an install dialog instead of running."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = [["version"], ["footprint", "--bogus"], ["uninstall", "--bogus"], ["alias", "--bogus"],
            ["auto-join", "--bogus"], ["inbox", "--bogus"], ["mcp"]]


def _copy(tmp_path: Path, venv: bool) -> tuple[Path, dict, Path]:
    """A copy of this Pointe, a python3 first on the PATH and, with `venv`, a .venv/bin/python: each a wrapper that
    notes it ran and runs this interpreter (never a link to a real binary)."""
    root, fake, ran = tmp_path / "pointe-copy", tmp_path / "fake", tmp_path / "ran"
    for folder in ("bin", "pointe", ".claude-plugin"):
        shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__"))
    fake.mkdir()
    wrappers = [(fake / "python3", "system")] + ([(root / ".venv" / "bin" / "python", "venv")] if venv else [])
    for path, name in wrappers:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho {name} >> "{ran}"\nexec "{sys.executable}" "$@"\n')
        path.chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(tmp_path / "state"),
           "CLAUDE_VOICE_DAEMON_PORT": "7986"}
    return root, env, ran


@pytest.mark.parametrize("argv", COMMANDS, ids=" ".join)
@pytest.mark.parametrize("venv", [True, False], ids=["with its Python", "before the first sync"])
def test_pointe_runs_its_own_python_when_it_has_one(tmp_path, argv, venv):
    root, env, ran = _copy(tmp_path, venv)
    subprocess.run([str(root / "bin" / "pointe"), *argv], env=env, capture_output=True, text=True, timeout=60,
                   stdin=subprocess.DEVNULL)
    used = set(ran.read_text().split()) if ran.exists() else set()
    assert used == ({"venv"} if venv else {"system"}), used


def test_the_session_start_hook_runs_its_own_python_when_it_has_one(tmp_path):
    root, env, ran = _copy(tmp_path, venv=True)
    event = json.dumps({"session_id": "sess-1", "transcript_path": "/tmp/none.jsonl"})
    subprocess.run([str(root / "bin" / "register-session"), "--quiet"], env=env, input=event, capture_output=True,
                   text=True, timeout=60)
    assert set(ran.read_text().split()) == {"venv"}
