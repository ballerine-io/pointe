"""bin/register-session runs under set -euo pipefail. With no projects folder in the Claude config (a new account, or
CLAUDE_CONFIG_DIR naming one not made yet) the transcript lookup fails: it falls back to the expected path and goes
on to ask the daemon, never ending there with find's error and nothing said about the session."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_a_missing_projects_folder_does_not_end_the_script(tmp_path):
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(tmp_path / "state"),
           "CLAUDE_VOICE_DAEMON_PORT": "1", "CLAUDE_CONFIG_DIR": str(tmp_path / "not-made-yet")}
    got = subprocess.run([str(ROOT / "bin" / "register-session")], input=json.dumps({"session_id": "sess-1"}),
                         env=env, capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert got.returncode == 1 and "daemon not reachable on port 1" in got.stderr, got.stderr
    assert "No such file" not in got.stderr
