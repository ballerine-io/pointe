"""Pointe's code run outside pytest reads no keychain unless it is asked to: importing the daemon, importing each tool,
and running tools/voice_v0.py (which asks the daemon's /voice/status for its shape) start no `security`, `secret-tool`
or `osascript`. On 2026-12-06 two agents ran `tools/voice_v0.py --write` and each read the owner's Keychain 8 times:
/voice/status asks which keys are there. Each child here runs under tests/no_keychain, which refuses the start and
records it, so a regression fails this test without reaching a keychain."""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "tests" / "no_keychain"  # never imported here: its hook would refuse the keychain tests' fakes in CI

# What a child prints last: the Pointe modules it loaded, so a test cannot pass by importing nothing.
LOADED = """
import json, sys
from pathlib import Path
pointe = str(Path({root!r}) / "pointe")
print("LOADED " + json.dumps(sorted(m.removeprefix("pointe.") for m, mod in list(sys.modules.items())
                                    if str(getattr(mod, "__file__", "") or "").startswith(pointe + "/"))))
"""


def _child(tmp_path: Path, code: str, timeout: int = 240) -> tuple[subprocess.CompletedProcess, list[dict], list[str]]:
    """Runs `code` in a fresh Python under the guard, with a throwaway HOME and state folder: (the run, every start of
    a secret tool it tried, the Pointe modules it loaded)."""
    home, state, log = tmp_path / "home", tmp_path / "state", tmp_path / "tried.jsonl"
    home.mkdir(exist_ok=True)
    state.mkdir(exist_ok=True)
    (state / "token").write_text("no-keychain")
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(HOME=str(home), CLAUDE_VOICE_STATE=str(state), POINTE_NO_KEYCHAIN_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(GUARD), *filter(None, [os.environ.get("PYTHONPATH")])]))
    got = subprocess.run([sys.executable, "-c", code + LOADED.format(root=str(ROOT))], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=timeout)
    tried = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    loaded = next((json.loads(line[len("LOADED "):]) for line in got.stdout.splitlines() if line.startswith("LOADED ")), None)
    assert loaded is not None, got.stdout[-2000:] + got.stderr[-3000:]
    return got, tried, loaded


def _where(tried: list[dict]) -> str:
    return "\n".join(f"{t['argv']}\n" + "".join(s for s in t["stack"] if str(ROOT) in s)[-1500:] for t in tried)


def test_the_guard_refuses_each_way_of_starting_a_tool_and_records_it(tmp_path):
    """The guard itself, with programs that do not exist: had it let one through, nothing would have been reached."""
    nowhere = tmp_path / "nowhere"
    got, tried, _ = _child(tmp_path, f"""
import asyncio, os, subprocess
refused = 0
def start(run):
    global refused
    try:
        run()
    except PermissionError:
        refused += 1
start(lambda: subprocess.run([{str(nowhere / "security")!r}, "find-generic-password", "-s", "x", "-w"]))
start(lambda: subprocess.run([{str(nowhere / "secret-tool")!r}, "lookup", "service", "x"]))
start(lambda: subprocess.run([{str(nowhere / "osascript")!r}, "-e", "1"]))
start(lambda: subprocess.run({str(nowhere / "security") + " find-generic-password"!r}, shell=True))
start(lambda: os.system({str(nowhere / "security")!r}))
start(lambda: os.posix_spawn({str(nowhere / "security")!r}, ["security"], os.environ))
start(lambda: asyncio.run(asyncio.create_subprocess_exec({str(nowhere / "security")!r})))
start(lambda: subprocess.run([{str(nowhere / "security")!r}, "add-generic-password", "-s", "x", "-w", "made-up-secret"]))
print("refused", refused)
import sitecustomize as guard
assert guard.__file__.startswith({str(GUARD)!r}), guard.__file__
assert not guard.refused(["/usr/bin/git", "status"]) and guard.refused(["/bin/sh", "-c", "x; security find-generic-password"])
subprocess.run(["true"], check=True)  # any other program still starts
print("others start")
""")
    assert got.returncode == 0, got.stderr[-2000:]
    assert "refused 8" in got.stdout, got.stdout + got.stderr[-2000:]
    assert len(tried) == 8
    assert "made-up-secret" not in json.dumps(tried), "a value after -w is never written to the log"
    assert "others start" in got.stdout, got.stderr[-2000:]


def test_importing_the_daemon_reads_no_keychain(tmp_path):
    got, tried, loaded = _child(tmp_path, f"import sys; sys.path[0:0] = [{str(ROOT)!r}]; from pointe import daemon\n")
    assert got.returncode == 0, got.stderr[-3000:]
    assert {"daemon", "vendors"} <= set(loaded), loaded
    assert tried == [], _where(tried)


def _tools() -> list[str]:
    """Every program in tools/ written in Python, with a `__name__ == "__main__"` guard so importing it runs no work."""
    out = []
    for path in sorted((ROOT / "tools").iterdir()):
        if not path.is_file() or path.suffix not in (".py", ""):
            continue
        source = path.read_text(errors="replace")
        if path.suffix == "" and not (source.startswith("#!") and "python" in source.split("\n", 1)[0]):
            continue
        if any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test) for n in ast.parse(source).body):
            out.append(path.name)
    return out


def test_the_tools_are_found():
    assert {"voice_v0.py", "write_setups.py", "parity_shots.py", "hook_cost.py", "release", "test-changed"} <= set(_tools())


@pytest.mark.parametrize("name", _tools())
def test_importing_a_tool_reads_no_keychain(tmp_path, name):
    path = ROOT / "tools" / name
    got, tried, _ = _child(tmp_path, f"""
import runpy, sys
sys.argv = [{str(path)!r}]
sys.path.insert(0, {str(path.parent)!r})
runpy.run_path({str(path)!r}, run_name="imported")
""")
    assert got.returncode == 0, got.stderr[-3000:]
    assert tried == [], _where(tried)


def test_the_v0_contract_tool_reads_no_keychain(tmp_path):
    """The run that read the owner's Keychain: it imports the daemon and asks its /voice/status, which says which keys
    are there. Compare mode: it writes nothing."""
    got, tried, loaded = _child(tmp_path, f"""
import runpy, sys
sys.argv = [{str(ROOT / "tools" / "voice_v0.py")!r}]
sys.path.insert(0, {str(ROOT / "tools")!r})
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as e:
    print("exit", e.code)
""")
    assert got.returncode == 0 and "exit 0" in got.stdout, got.stdout[-2000:] + got.stderr[-3000:]
    assert "daemon" in loaded and "vendors" in loaded, loaded
    assert tried == [], f"{len(tried)} starts of a secret tool:\n" + _where(tried)
