"""bin/voice-auto-join, the plugin's SessionStart hook: it asks the daemon to join the session on every source (startup,
resume, clear, compact), says nothing, and never holds Claude Code's start: it runs in the background (`async` in
hooks.json), with Pointe down it exits at once, and while Pointe does not answer it tries again for half a minute.

    uv run --locked pytest -q tests/test_auto_join_hook.py
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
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


def _run(env: dict, source: str = "startup", sid: str = "aaaa1111",
         timeout: float = 60) -> tuple[subprocess.CompletedProcess, float]:
    started = time.monotonic()
    got = subprocess.run([str(HOOK)], input=_event(source, sid), env=env, capture_output=True, text=True, timeout=timeout,
                         cwd="/tmp")
    return got, time.monotonic() - started


def _session_env(d: FakeDaemon, now: str | None = "aaaa1111", **extra) -> dict:
    """A session's environment. `now`: the id Claude Code's own record of the process holds (None: it wrote none)."""
    if now:
        record = d.state.parent / ".claude" / "sessions" / f"{extra.get('CLAUDE_PID') or os.getpid()}.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"pid": os.getpid(), "sessionId": now, "cwd": "/tmp"}))
    return d.env(**{"CLAUDE_CODE_MESSAGING_SOCKET": SOCKET, "CLAUDE_CODE_MESSAGING_TOKEN": "synthetic-inbox-token",
                    "CLAUDE_PID": str(os.getpid()), "CLAUDE_CODE_ENTRYPOINT": "cli", **extra})


def _shim(tmp_path: Path, **scripts: str) -> str:
    """A PATH whose first folder holds these commands. `$0.n` counts a command's calls; `real` runs the real one."""
    shim = tmp_path / "shim"
    shim.mkdir(exist_ok=True)
    for name, body in scripts.items():
        (shim / name).write_text(f'#!/bin/bash\necho "$@" >>"$0.calls"\nreal() {{ exec "{shutil.which(name)}" "$@"; }}\n{body}\n')
        (shim / name).chmod(0o755)
    return f"{shim}:{os.environ['PATH']}"


def _calls(tmp_path: Path, name: str) -> list[str]:
    log = tmp_path / "shim" / f"{name}.calls"
    return log.read_text().splitlines() if log.exists() else []


def _as_claude_code_runs_it(env: dict) -> None:
    """The entry in hooks.json, as Claude Code runs it: a hook it waits for is cancelled at its timeout, one with
    `async` is not waited for and runs to its end (code.claude.com/docs/en/hooks, "Run hooks in the background")."""
    entries = [h for g in json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"] for h in g["hooks"]]
    [entry] = [h for h in entries if "voice-auto-join" in h["command"]]
    hook = subprocess.Popen(["/bin/sh", "-c", entry["command"]], env={**env, "CLAUDE_PLUGIN_ROOT": str(ROOT)}, cwd="/tmp",
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)
    try:
        out, _ = hook.communicate(_event("startup"), timeout=60 if entry.get("async") else entry["timeout"])
        assert (hook.returncode, out) == (0, "")
    except subprocess.TimeoutExpired:
        os.killpg(hook.pid, signal.SIGKILL)
        hook.wait()


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "compact"])
def test_every_source_asks_the_daemon_to_join_and_prints_nothing(daemon, source):
    got, _ = _run(_session_env(daemon), source, sid=f"{source[:4]}1111")
    assert got.returncode == 0 and got.stdout == "" and got.stderr == ""
    [request] = daemon.requests
    body = json.loads(request["body"])
    assert request["path"] == "/voice/register"
    assert body["auto"] is True and body["id"] == f"{source[:4]}1111" and body["pid"] == os.getpid()
    assert body["inbox_socket"] == SOCKET and body["transcript"].endswith(f"{source[:4]}1111.jsonl")


def test_the_plugin_runs_it_on_every_session_start_and_claude_code_never_waits_for_it():
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
    [entry] = [h for h in hooks if any("voice-auto-join" in x["command"] for x in h["hooks"])]
    assert "matcher" not in entry  # startup, resume, clear and compact alike
    assert entry["hooks"][0]["async"] is True


def test_a_busy_mac_still_joins_the_session(daemon, tmp_path):
    """Each look at who listens on the port (lsof, twice a join) takes 1.2 s here, as under load: the hook was cancelled
    at its 2 s limit, the session never joined, and nothing said so."""
    env = _session_env(daemon, PATH=_shim(tmp_path, lsof='sleep 1.2; real "$@"'))
    _as_claude_code_runs_it(env)
    assert [json.loads(r["body"])["id"] for r in daemon.requests] == ["aaaa1111"]


def test_a_join_pointe_did_not_answer_is_tried_again_until_it_does(daemon, tmp_path):
    env = _session_env(daemon, PATH=_shim(tmp_path, sleep="", curl='[ "$(wc -l <"$0.calls")" -gt 2 ] || exit 28; real "$@"'))
    got, _ = _run(env)
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "")
    assert len(_calls(tmp_path, "curl")) == 3 and len(daemon.requests) == 1, "once joined it stops"
    assert json.loads(daemon.requests[0]["body"])["id"] == "aaaa1111", "the event is kept for the next try"


def test_an_answer_that_joins_nothing_is_final(daemon, tmp_path):
    """The setting is off, or the user took the session off the voice: never asked a second time."""
    daemon.answer = {"name": None, "active": False, "joined": False}
    got, _ = _run(_session_env(daemon, PATH=_shim(tmp_path, sleep="")))
    assert got.returncode == 0 and len(daemon.requests) == 1


@pytest.mark.parametrize("now, joined", [("bbbb2222", 0), (None, 0), ("aaaa1111", 1)])
def test_only_the_session_its_process_still_is_is_tried_again(daemon, tmp_path, now, joined):
    """/clear gives the process a new id and runs the hook again: the older join, late, would put the old transcript
    back. A process with no record, or another session's, is not known to be this one: a pid is used again."""
    _run(_session_env(daemon, now, PATH=_shim(tmp_path, sleep="", curl='[ "$(wc -l <"$0.calls")" -gt 1 ] || exit 28; real "$@"')))
    assert len(daemon.requests) == joined


def test_the_first_try_needs_no_record_of_the_process(daemon):
    """Claude Code may not have written it yet as the hook starts."""
    _run(_session_env(daemon, None))
    assert len(daemon.requests) == 1


@pytest.mark.parametrize("status", [426, 403, 400, 500])
def test_a_refusal_is_final(daemon, tmp_path, status):
    """Another version of Pointe answers 426: asking again changes nothing. Only no answer is tried again."""
    daemon.status = status
    got, _ = _run(_session_env(daemon, PATH=_shim(tmp_path, sleep="")))
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "")
    assert len(daemon.requests) == 1 and _calls(tmp_path, "sleep") == []


def test_a_session_that_ended_is_not_joined_late(daemon, tmp_path):
    """It ends while the hook waits to try again: a join now would put a dead process in place of its resumed one."""
    claude = subprocess.Popen(["sleep", "60"])
    try:
        env = _session_env(daemon, CLAUDE_PID=str(claude.pid),
                           PATH=_shim(tmp_path, curl="exit 28", sleep=f"kill {claude.pid}; real 0.3"))
        reaper = threading.Thread(target=claude.wait)  # as a shell reaps the claude it started
        reaper.start()
        got, _ = _run(env)
        assert got.returncode == 0 and len(_calls(tmp_path, "curl")) == 1
    finally:
        claude.kill()
        reaper.join()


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


def test_a_pointe_that_never_answers_is_given_up_on(daemon, tmp_path):
    """A stopped (SIGSTOP) or stuck daemon: each try has curl's own limit, the waits between them add up to 30 s."""
    got, _ = _run(_session_env(daemon, PATH=_shim(tmp_path, curl="exit 28", sleep="")))
    tries, waits = [c.split() for c in _calls(tmp_path, "curl")], [float(w) for w in _calls(tmp_path, "sleep")]
    assert (got.returncode, got.stdout, got.stderr) == (0, "", "")
    assert len(tries) == 6 and {(_after(args, "--connect-timeout"), _after(args, "-m")) for args in tries} == {("1", "5")}
    assert sum(waits) == 30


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
