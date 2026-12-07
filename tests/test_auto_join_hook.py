"""bin/voice-auto-join, the plugin's SessionStart hook: it asks the daemon to join the session on every source (startup,
resume, clear, compact), says nothing, and never holds Claude Code's start: with Pointe down it exits at once, and a
Pointe that does not answer is given up on after 1 s.

    uv run --locked pytest -q tests/test_auto_join_hook.py
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "bin" / "voice-auto-join"
sys.path.insert(0, str(Path(__file__).parent))
from test_scripts_token import FakeDaemon  # noqa: E402

SOCKET = "/tmp/cc-socks/synthetic-4242.sock"


@pytest.fixture
def daemon(tmp_path):
    d = FakeDaemon(tmp_path / "state", {"name": "shop", "active": True})
    yield d
    d.close()


def _event(source: str, sid: str = "aaaa1111") -> str:
    return json.dumps({"session_id": sid, "transcript_path": f"/tmp/projects/shop/{sid}.jsonl", "cwd": "/tmp",
                       "hook_event_name": "SessionStart", "source": source})


def _run(env: dict, source: str = "startup", sid: str = "aaaa1111") -> tuple[subprocess.CompletedProcess, float]:
    started = time.monotonic()
    got = subprocess.run([str(HOOK)], input=_event(source, sid), env=env, capture_output=True, text=True, timeout=10,
                         cwd="/tmp")
    return got, time.monotonic() - started


def _session_env(d: FakeDaemon, **extra) -> dict:
    return d.env(**{"CLAUDE_CODE_MESSAGING_SOCKET": SOCKET, "CLAUDE_CODE_MESSAGING_TOKEN": "synthetic-inbox-token",
                    "CLAUDE_PID": "4242", "CLAUDE_CODE_ENTRYPOINT": "cli", **extra})


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "compact"])
def test_every_source_asks_the_daemon_to_join_and_prints_nothing(daemon, source):
    got, _ = _run(_session_env(daemon), source, sid=f"{source[:4]}1111")
    assert got.returncode == 0 and got.stdout == "" and got.stderr == ""
    [request] = daemon.requests
    body = json.loads(request["body"])
    assert request["path"] == "/voice/register"
    assert body["auto"] is True and body["id"] == f"{source[:4]}1111" and body["pid"] == 4242
    assert body["inbox_socket"] == SOCKET and body["transcript"].endswith(f"{source[:4]}1111.jsonl")


def test_the_plugin_runs_it_on_every_session_start_with_a_short_timeout():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
    [entry] = [h for h in hooks if any("voice-auto-join" in x["command"] for x in h["hooks"])]
    assert "matcher" not in entry  # startup, resume, clear and compact alike
    assert entry["hooks"][0]["timeout"] <= 2


def test_pointe_not_running_exits_at_once_and_silently(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_CODE_MESSAGING_SOCKET": SOCKET, "CLAUDE_PID": "4242"}
    got, took = _run(env)  # never set up: no token
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "") and took < 1
    (state / "token").write_text("synthetic-daemon-token")
    got, took = _run(env)  # set up, not running: no pid file
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "") and took < 1
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    (state / "daemon.pid").write_text(str(proc.pid))  # left by a Pointe that stopped
    got, took = _run(env)
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "") and took < 1


def _after(args: list[str], flag: str) -> str | None:
    return args[args.index(flag) + 1] if flag in args and args.index(flag) + 1 < len(args) else None


def test_a_pointe_that_does_not_answer_is_given_up_on_after_a_second(tmp_path):
    """The give-up is curl's own limit, read from its arguments: a loaded runner starts the scripts late (3 to 4.4 s
    of wall time seen under -n auto) and that says nothing about the hook. Claude Code's own timeout for the hook
    (hooks.json, 2 s) bounds the start either way."""
    shim = tmp_path / "shim"
    shim.mkdir()
    asked = tmp_path / "curl-args"
    (shim / "curl").write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{asked}"\nexec "{shutil.which("curl")}" "$@"\n')
    (shim / "curl").chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    (state / "token").write_text("synthetic-daemon-token")
    (state / "daemon.pid").write_text(str(os.getpid()))  # ours, so the token may go to it
    hung = socket.socket()
    hung.bind(("127.0.0.1", 0))
    hung.listen(8)  # accepts the connection, never answers: a stopped (SIGSTOP) or stuck daemon
    try:
        env = {"PATH": f"{shim}:{os.environ['PATH']}", "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(state),
               "CLAUDE_VOICE_DAEMON_PORT": str(hung.getsockname()[1]), "CLAUDE_CODE_MESSAGING_SOCKET": SOCKET,
               "CLAUDE_PID": "4242", "CLAUDE_CODE_ENTRYPOINT": "cli"}
        got, _ = _run(env)  # the hung daemon: curl really waits, and _run's 10 s would catch a hook that never gives up
    finally:
        hung.close()
    args = asked.read_text().splitlines()
    assert (got.returncode, got.stdout) == (0, "")
    assert (_after(args, "--connect-timeout"), _after(args, "-m")) == ("1", "1"), args


@pytest.mark.parametrize("why", ["headless", "no inbox", "started by pointe"])
def test_what_is_not_an_interactive_session_of_its_own_is_left_alone(daemon, why):
    env = _session_env(daemon, **{"headless": {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"},
                                  "no inbox": {"CLAUDE_CODE_MESSAGING_SOCKET": ""},
                                  "started by pointe": {"POINTE_START": "start-synthetic-1"}}[why])
    got, _ = _run(env)
    assert (got.returncode, got.stdout) == (0, "") and daemon.requests == []


def _pointe(env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "bin" / "pointe"), "auto-join", *args], env=env, capture_output=True, text=True,
                          timeout=30)


def test_pointe_auto_join_with_pointe_stopped_changes_the_settings_file(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(state)}
    assert "Join every Claude Code session: on." in _pointe(env).stdout  # the default
    got = _pointe(env, "off")
    assert got.returncode == 0 and "no longer join by themselves" in got.stdout
    assert json.loads((state / "prefs.json").read_text())["sessions.auto_join"] is False
    assert "Join every Claude Code session: off." in _pointe(env, "status").stdout
    assert _pointe(env, "on").returncode == 0
    assert json.loads((state / "prefs.json").read_text())["sessions.auto_join"] is True
    assert _pointe(env, "maybe").returncode == 2


def test_pointe_auto_join_with_pointe_running_tells_it(daemon):
    daemon.answer = {"sessions.auto_join": False}
    got = _pointe(daemon.env(), "off")
    assert got.returncode == 0, got.stderr
    [request] = daemon.requests
    assert request["path"] == "/voice/prefs" and json.loads(request["body"]) == {"sessions.auto_join": False}
    assert not (daemon.state / "prefs.json").exists()  # the running Pointe owns its settings file
