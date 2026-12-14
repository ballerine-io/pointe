"""A bare `import daemon` (a tool, an agent checking a route) leaves the owner's ~/.claude-voice alone: no token or
page_key read, nothing written. Only the daemon itself, run as a program, defaults to that folder; bin/voice-daemon
names it with CLAUDE_VOICE_STATE in any case. On 2026-12-06 an import with no CLAUDE_VOICE_STATE read the owner's
token and would have made a page_key there."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WATCH = """
import json, os, sys
watched, seen = {watched!r}, []
def hook(event, args):
    if event in ("open", "os.mkdir", "os.listdir", "os.scandir", "os.rename", "os.remove", "os.chmod", "os.symlink"):
        path = args[0]
        if isinstance(path, (str, bytes, os.PathLike)) and os.fsdecode(path).startswith(watched):
            seen.append([event, os.fsdecode(path)])
sys.addaudithook(hook)
sys.path[0:0] = [{pointe!r}]
error = None
try:
    from pointe import daemon
except BaseException as e:
    error = f"{{type(e).__name__}}: {{e}}"
print("RESULT " + json.dumps({{"seen": seen, "error": error, "state": str(getattr(sys.modules.get("pointe.daemon"), "STATE_DIR", ""))}}))
"""


def test_importing_the_daemon_with_no_state_folder_named_reads_and_writes_nothing_under_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    watched = str(home / ".claude-voice")
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_VOICE_STATE"}
    env["HOME"] = str(home)
    got = subprocess.run([sys.executable, "-c", WATCH.format(watched=watched, pointe=str(ROOT))], cwd=ROOT,
                         env=env, capture_output=True, text=True, timeout=240)
    line = next((x for x in got.stdout.splitlines() if x.startswith("RESULT ")), None)
    assert line, got.stdout[-2000:] + got.stderr[-3000:]
    result = json.loads(line[len("RESULT "):])
    assert result["error"] is None, result["error"]
    assert result["seen"] == [], result["seen"]
    assert not Path(watched).exists(), sorted(str(p) for p in Path(watched).rglob("*"))
    assert result["state"] and not result["state"].startswith(watched), result["state"]


def test_the_daemon_run_as_a_program_keeps_its_folder(tmp_path, monkeypatch):
    """Same behaviour when the daemon runs: CLAUDE_VOICE_STATE when set, else ~/.claude-voice."""
    from pointe import daemon

    monkeypatch.setenv("HOME", str(tmp_path))
    assert daemon._state_dir({"CLAUDE_VOICE_STATE": "/some/where"}, as_program=True) == Path("/some/where")
    assert daemon._state_dir({"CLAUDE_VOICE_STATE": "/some/where"}, as_program=False) == Path("/some/where")
    assert daemon._state_dir({}, as_program=True) == tmp_path / ".claude-voice"
    assert not (tmp_path / ".claude-voice").exists()
    env: dict = {}
    folder = daemon._state_dir(env, as_program=False)
    assert folder != tmp_path / ".claude-voice" and (folder / "token").read_text()
    assert env["CLAUDE_VOICE_STATE"] == str(folder), "every module the daemon imports reads the same folder"
