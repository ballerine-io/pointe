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


@pytest.mark.parametrize("venv", [True, False], ids=["a hub's Python too", "a node's alone"])
def test_a_node_runs_its_sessions_on_its_own_python(tmp_path, venv):
    """A node has no .venv: its Python is the state folder's node-env (bin/voice-node). A bare Linux machine has no
    python3, and there every session failed to join: "pointe-python: exec: python3: not found"."""
    root, env, ran = _copy(tmp_path, venv)
    own = Path(env["CLAUDE_VOICE_STATE"]) / "node-env" / "bin" / "python"
    own.parent.mkdir(parents=True)
    own.write_text(f'#!/bin/sh\necho node >> "{ran}"\nexec "{sys.executable}" "$@"\n')
    own.chmod(0o755)
    event = json.dumps({"session_id": "sess-1", "transcript_path": "/tmp/none.jsonl"})
    subprocess.run([str(root / "bin" / "register-session"), "--quiet"], env=env, input=event, capture_output=True,
                   text=True, timeout=60)
    assert set(ran.read_text().split()) == ({"venv"} if venv else {"node"})


def _stub(root: Path, *names: str, body: str = "exit 0") -> None:
    for name in names:
        (root / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (root / "bin" / name).chmod(0o755)


def _voice_ask(root, env):  # nothing answers: its one sentence comes from skew.py
    return [str(root / "bin" / "voice-ask"), "cli", "/voice/status"]


def _log(root, env):
    state = Path(env["CLAUDE_VOICE_STATE"])
    state.mkdir(parents=True, exist_ok=True)
    (state / "journal.jsonl").write_text('{"at": "2026-01-01T10:00:00.000", "level": "INFO", "event": "hello"}\n')
    return [str(root / "bin" / "pointe"), "log"]


def _context(root, env):
    _stub(root, "voice-ours")
    _stub(root, "voice-ask", body="echo '{}'")
    return [str(root / "bin" / "pointe"), "context"]


def _attach(root, env):
    _stub(root, "voice-daemon", "register-session", "voice-ours", "voice-open")
    _stub(root, "voice-ask", body="echo '{\"connected\": true}'")
    env.update(CLAUDE_CODE_SESSION_ID="sess-1", CLAUDE_CODE_MESSAGING_SOCKET="/tmp/none")
    return [str(root / "bin" / "claude-voice-attach")]


def _start(root, env):
    _stub(root, "voice-daemon", "register-session", "voice-ours", "voice-open")
    _stub(root, "voice-ask", body="echo '{\"connected\": true}'")
    (root / "channel" / "node_modules" / "@modelcontextprotocol").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text('{"version": "9.9.9"}')
    fake = Path(env["PATH"].split(":")[0])
    for tool in ("node", "claude"):
        (fake / tool).write_text("#!/bin/sh\nexit 0\n")
        (fake / tool).chmod(0o755)
    Path(env["CLAUDE_VOICE_STATE"]).mkdir(parents=True, exist_ok=True)
    (Path(env["CLAUDE_VOICE_STATE"]) / "token").write_text("synthetic-token")
    return [str(root / "bin" / "claude-voice")]


def _browser(root, env):
    return [str(root / "bin" / "voice-open"), "--browser"]


SCRIPTS = {"voice-ask": _voice_ask, "pointe log": _log, "pointe context": _context, "pointe attach": _attach,
           "pointe start": _start}
if sys.platform == "darwin":  # the default browser is read with Python on a Mac only
    SCRIPTS["voice-open --browser"] = _browser


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize("venv", [True, False], ids=["with its Python", "before the first sync"])
def test_every_script_runs_its_own_python_when_it_has_one(tmp_path, script, venv):
    """/pointe:voice (claude-voice-attach), any refusal sentence (voice-ask), pointe log, pointe context, pointe start and
    the setup's browser check ran /usr/bin/python3 even beside Pointe's own: Apple's install dialog on a clean Mac."""
    root, env, ran = _copy(tmp_path, venv)
    shutil.copytree(ROOT / "channel", root / "channel", ignore=shutil.ignore_patterns("node_modules"))
    argv = SCRIPTS[script](root, env)
    subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    used = set(ran.read_text().split()) if ran.exists() else set()
    assert used == ({"venv"} if venv else {"system"}), used


def test_no_script_names_the_systems_python_but_the_one_pick():
    """One place picks the Python (bin/pointe-python): a new script that types python3 itself fails here."""
    import re

    found = [f"{p.name}:{n}" for p in sorted((ROOT / "bin").iterdir()) if p.name not in ("pointe-python", "pointe-apps")
             for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1)
             if re.search(r"\bpython3\s+-", line.split("#", 1)[0])]
    assert not found, found


def test_no_script_writes_a_shell_value_into_python_code():
    """A value (an install path among them) goes to `python -c` as an argument, never inside the code: a folder name
    with a quote in it would end the string there and run the rest as Python."""
    import re

    python_c = re.compile(r'(?:python\S*|\$\{?\w*[Pp][Yy]\w*\}?)"?\s+(?:-\w+(?:\s+[^-\s"]\S*)?\s+)*-c\s+"((?:[^"\\]|\\.)*)"')
    found = [f"{p.name}:{text[:m.start()].count(chr(10)) + 1}" for p in sorted((ROOT / "bin").iterdir())
             for text in [p.read_text(errors="replace")] for m in python_c.finditer(text)
             if "$" in m.group(1) and not re.fullmatch(r"\$\{?\w+\}?", m.group(1))]  # -c "$CODE": the code is the value
    assert not found, found
