"""A spoken "stop" ends the running turn through the harness, never as a message read after it.

Claude Code has no supported way for another process to cut a running turn: the plugin's PreToolUse and PostToolUse
hook (bin/voice-stop-hook) returns "continue": false at the next tool step. Codex and OpenCode cut it at once
(tests/test_codex.py, tests/test_opencode.py). A stop is never a yes.

uv run pytest -q tests/test_voice_stop.py
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import guards  # noqa: E402
import harnesses  # noqa: E402
from harnesses.claude_code import ClaudeCode, stop_flag  # noqa: E402
from test_orchestrator import add, d, fake_conn, record_dispatch  # noqa: E402,F401  (d is a fixture)

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "bin" / "voice-stop-hook"


@pytest.mark.parametrize("said", ["Stop.", "stop it now, please", "Cancel that.", "Hold on.", "hold on, stop that",
                                  "Abort it.", "kill that job", "עצור"])
def test_a_stop_is_a_stop(said):
    assert guards.stop_intent(said) == "stop"


@pytest.mark.parametrize("said", ["Stop, and delete the files it made.", "No wait, write them to the archive folder.",
                                  "Cancel that and run the linter instead.", "Hang on, change of plan: use port 9000."])
def test_a_stop_with_more_ends_the_turn_and_leaves_a_request(said):
    assert guards.stop_intent(said) == "redirect"


@pytest.mark.parametrize("said", ["tell billing to stop retrying failed jobs", "Make the poller stop when it is empty",
                                  "wait", "wait, what is it?", "Wait, did it go live?", "hold on, let me think",
                                  "stop asking", "okay, cool", "yeah, go on", "keep going", "yes", "go ahead"])
def test_these_are_not_a_stop(said):
    assert guards.stop_intent(said) is None


@pytest.mark.parametrize("said", ["Stop.", "Cancel that.", "Hold on.", "hold on, stop that", "Abort it.", "Hang on.",
                                  "No wait, write them to the archive folder.", "Stop, stop, stop."])
def test_a_stop_never_approves(said):
    assert guards.permission_answer(said) != "allow"
    assert guards.consent(said) != "allow"


def _working(d, harness="claude-code", tmp=None):
    s = add(d, "a", "ledger", harness=harness, transcript=str(tmp / "c0ffee-1234.jsonl") if tmp else "/tmp/none.jsonl")
    d.REGISTRY.active_id = s.id
    s.busy = True
    d.state.conn = fake_conn()
    return s


class Speaker:
    def __init__(self):
        self.said: list[str] = []

    async def _speak(self, text, request_id=None):
        self.said.append(text)


def test_a_spoken_stop_leaves_a_next_step_stop_for_claude_code_and_sends_nothing(d, monkeypatch, tmp_path):
    monkeypatch.setattr(harnesses.HOST, "state_dir", tmp_path)
    s = _working(d, tmp=tmp_path)
    sent = record_dispatch(d, monkeypatch)
    d.state.front = Speaker()
    asyncio.run(d.on_user_utterance("Stop."))
    flag = tmp_path / "stop" / "c0ffee-1234"
    assert flag.exists() and s.stop_asked_at is not None
    assert d.state.utterance_spent and sent == []
    assert d.state.front.said == ["Stopping ledger after the step it's on."]


def test_a_stop_goes_through_the_harness_that_can_cut_the_turn(d, monkeypatch):
    s = _working(d, harness="codex")
    cut = []

    async def interrupt(session):
        cut.append(session.name)
        return True

    monkeypatch.setattr(harnesses.get("codex"), "interrupt", interrupt)
    d.state.front = Speaker()
    asyncio.run(d.on_user_utterance("cancel that"))
    assert cut == ["ledger"] and d.state.front.said == ["Stopped ledger."]
    assert s.stop_asked_at is None


def test_a_stop_with_nothing_running_is_left_to_the_conversation(d, monkeypatch):
    s = _working(d, harness="codex")
    s.busy = False
    cut = []

    async def interrupt(session):
        cut.append(session.name)
        return True

    monkeypatch.setattr(harnesses.get("codex"), "interrupt", interrupt)
    asyncio.run(d.on_user_utterance("Stop."))
    assert cut == [] and not d.state.utterance_spent


def test_a_redirect_waits_for_the_stop_to_land_before_its_request_goes(d, monkeypatch, tmp_path):
    monkeypatch.setattr(harnesses.HOST, "state_dir", tmp_path)
    s = _working(d, tmp=tmp_path)
    s.last_delegation_at = time.time() - 20  # the work being redirected is what the user sent it by voice
    d.state.front = Speaker()
    asyncio.run(d.on_user_utterance("No wait, write them to the archive folder."))
    assert not d.state.utterance_spent  # the brain sends the rest
    assert any("new request" in text for text, _ in d.state.conn.injector.fed)
    delivered = []

    async def deliver(target, message):
        delivered.append((time.time(), message))
        return True

    monkeypatch.setattr(d, "deliver", deliver)

    async def scenario():
        dispatch = asyncio.create_task(d._dispatch(s, "write the rest to archive"))
        await asyncio.sleep(0.5)
        assert delivered == []  # Claude Code would read it inside the turn being stopped
        flag = stop_flag(s, s.transcript)
        (tmp_path / "stop-taken").mkdir()
        flag.rename(tmp_path / "stop-taken" / flag.name)  # what the hook does
        await asyncio.wait_for(asyncio.create_task(d._watch_stop(s, s.stop_asked_at)), 2)
        await asyncio.wait_for(dispatch, 2)

    asyncio.run(scenario())
    assert [m for _, m in delivered] == ["write the rest to archive"] and s.stop_asked_at is None


def test_a_turn_that_ends_on_its_own_drops_its_stop(d, monkeypatch, tmp_path):
    monkeypatch.setattr(harnesses.HOST, "state_dir", tmp_path)
    s = _working(d, tmp=tmp_path)
    assert asyncio.run(ClaudeCode().interrupt(s))
    s.stop_asked_at = time.time()
    d._clear_stop(s)
    assert not (tmp_path / "stop" / "c0ffee-1234").exists() and s.stop_asked_at is None


def test_a_stop_appears_whole_or_not_at_all(d, monkeypatch, tmp_path):
    """The hook drops a stop it cannot read as "<time> <pid>": one caught half written would be dropped, and the user's
    stop lost. So it is written beside the folder the hook reads and moved in by a rename."""
    monkeypatch.setattr(harnesses.HOST, "state_dir", tmp_path)
    s = _working(d, tmp=tmp_path)
    moved, real = [], os.replace

    def replace(src, dst):
        moved.append((Path(src), Path(dst), Path(src).read_text()))
        if len(moved) == 1:
            raise OSError("a crash between the write and the rename")
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError):
        asyncio.run(ClaudeCode().interrupt(s))
    assert not list((tmp_path / "stop").glob("*")), "nothing half made where the hook looks"
    assert asyncio.run(ClaudeCode().interrupt(s))
    src, dst, text = moved[-1]
    assert dst == tmp_path / "stop" / "c0ffee-1234" and src.parent != dst.parent
    assert text == dst.read_text() and text.split()[1] == str(os.getpid())


def test_only_the_daemon_leaves_stops_so_the_hook_honours_only_its_pid():
    """bin/voice-stop-hook keeps a stop only while the process that left it is pointe/daemon.py. A node (pointe/node.py)
    leaves none: a session on another machine is driven through RemoteHarness, which takes no stop. Give it one, and the
    hook's rule must name the node too, or every stop on a node is dropped as stale."""
    from harnesses.base import Harness
    from harnesses.remote import RemoteHarness

    assert RemoteHarness.interrupts == "" and RemoteHarness.interrupt is Harness.interrupt
    assert "pointe/daemon\\.py" in HOOK.read_text()


@pytest.fixture
def daemon_pid():
    """A process that looks like a running daemon to the hook (its command names pointe/daemon.py)."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", "pointe/daemon.py"])
    yield proc.pid
    proc.kill()
    proc.wait()


def _gone_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _hook(state: Path, event: dict) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_VOICE")}
    env["CLAUDE_VOICE_STATE"] = str(state)
    return subprocess.run([str(HOOK)], input=json.dumps(event), capture_output=True, text=True, env=env,
                          timeout=10).stdout


def test_the_hook_ends_the_turn_once_for_its_own_session_only(tmp_path, daemon_pid):
    pre = {"hook_event_name": "PreToolUse", "session_id": "c0ffee-1234", "tool_name": "Bash"}
    stop = f"{time.time()} {daemon_pid}\n"
    assert _hook(tmp_path, pre) == ""  # nothing waiting: no decision, the normal flow
    (tmp_path / "stop").mkdir()
    (tmp_path / "stop" / "other-5678").write_text(stop)
    assert _hook(tmp_path, pre) == ""  # another session's stop
    (tmp_path / "stop" / "c0ffee-1234").write_text(stop)
    out = json.loads(_hook(tmp_path, pre))
    assert out["continue"] is False and out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (tmp_path / "stop-taken" / "c0ffee-1234").exists() and not (tmp_path / "stop" / "c0ffee-1234").exists()
    assert _hook(tmp_path, pre) == ""  # taken once
    (tmp_path / "stop" / "c0ffee-1234").write_text(stop)
    post = json.loads(_hook(tmp_path, {**pre, "hook_event_name": "PostToolUse"}))
    assert post == {"continue": False, "stopReason": "Stopped: the user said stop to the voice."}


def _as_claude_code_runs_it(state: Path, root: Path, event: dict) -> subprocess.CompletedProcess:
    """hooks/hooks.json's own command, the way Claude Code runs a command hook: `sh -c`, the plugin root in the string
    and in the environment, the event on stdin."""
    command = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"][event["hook_event_name"]][0]["hooks"][0]["command"]
    env = {"HOME": str(state.parent), "PATH": "/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(state), "CLAUDE_PLUGIN_ROOT": str(root)}
    return subprocess.run(["/bin/sh", "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", str(root))], input=json.dumps(event),
                          capture_output=True, text=True, env=env, timeout=10)


@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_with_no_stop_waiting_the_hook_ends_in_the_shell_claude_code_starts(tmp_path, event):
    """The stop hook runs on every tool call, twice: with no stop waiting, the command's own check exits before any
    script starts (docs/security/footprint.md measures the cost). A root whose script only records that it ran shows it."""
    root, ran = tmp_path / "root with a space", tmp_path / "ran"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "voice-stop-hook").write_text(f'#!/bin/sh\necho ran >> "{ran}"\n')
    (root / "bin" / "voice-stop-hook").chmod(0o755)
    state = tmp_path / "state"
    for stop in (None, "stop"):  # no stop folder at all, then an empty one
        if stop:
            (state / stop).mkdir(parents=True)
        got = _as_claude_code_runs_it(state, root, {"hook_event_name": event, "session_id": "c0ffee-1234"})
        assert (got.returncode, got.stdout, got.stderr) == (0, "", "") and not ran.exists()
    (state / "stop" / "other-5678").write_text("1")  # a stop waiting anywhere: the script decides whose it is
    _as_claude_code_runs_it(state, root, {"hook_event_name": event, "session_id": "c0ffee-1234"})
    assert ran.read_text() == "ran\n"


def test_through_its_command_the_hook_still_ends_its_own_sessions_turn_and_then_ends_in_the_shell_again(tmp_path, daemon_pid):
    """A taken stop goes to stop-taken, outside the folder the command checks: the next tool call starts no script."""
    state = tmp_path / "state"
    (state / "stop").mkdir(parents=True)
    (state / "stop" / "c0ffee-1234").write_text(f"{time.time()} {daemon_pid}\n")
    event = {"hook_event_name": "PreToolUse", "session_id": "c0ffee-1234", "tool_name": "Bash"}
    got = _as_claude_code_runs_it(state, ROOT, event)
    assert json.loads(got.stdout)["continue"] is False and (state / "stop-taken" / "c0ffee-1234").exists()
    assert list((state / "stop").iterdir()) == []


@pytest.mark.parametrize("left", ["gone", "not the daemon", "an older file"])
def test_a_stop_left_by_a_pointe_that_ended_never_ends_a_later_turn(tmp_path, left):
    """Pointe killed, or the Mac restarted, with a stop waiting: the session resumed later is not stopped, the file goes,
    and the hooks end in the shell again."""
    state = tmp_path / "state"
    (state / "stop").mkdir(parents=True)
    said = {"gone": f"{time.time()} {_gone_pid()}\n", "not the daemon": f"{time.time()} {os.getpid()}\n",
            "an older file": f"{time.time()}\n"}[left]
    (state / "stop" / "c0ffee-1234").write_text(said)
    (state / "stop" / "other-5678").write_text(said)
    got = _as_claude_code_runs_it(state, ROOT, {"hook_event_name": "PostToolUse", "session_id": "c0ffee-1234"})
    assert (got.returncode, got.stdout) == (0, "") and list((state / "stop").iterdir()) == []
    assert not (state / "stop-taken").exists()


def test_the_daemon_clears_stops_at_its_start_and_its_end(tmp_path):
    from harnesses.claude_code import clear_stops

    for folder in ("stop", "stop-taken", "stop-new"):  # stop-new: a write cut short
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "c0ffee-1234").write_text("1 2\n")
    clear_stops(tmp_path)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    text = (ROOT / "pointe" / "daemon.py").read_text()
    main = text[text.index("def main(record_hosts"):]
    main = main[:main.index("\n\n\n")]
    assert main.index("claude_code.clear_stops(STATE_DIR)") < main.index("SERVER.run(") < main.rindex("claude_code.clear_stops(STATE_DIR)")
    assert "finally:" in main


def test_pointe_stop_clears_them_too(tmp_path):
    for folder in ("stop", "stop-taken", "stop-new"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "c0ffee-1234").write_text("1 2\n")
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(tmp_path), "CLAUDE_VOICE_DAEMON_PORT": "7986"}
    got = subprocess.run([str(ROOT / "bin" / "voice-daemon"), "stop"], env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    assert not [p for f in ("stop", "stop-taken", "stop-new") for p in (tmp_path / f).iterdir()]


def test_every_harness_declares_how_it_stops():
    assert harnesses.get("claude-code").capabilities()["interrupt"] == "next_step"
    assert harnesses.get("opencode").capabilities()["interrupt"] == "now"
    assert harnesses.get("codex").capabilities()["interrupt"] == "now"


def test_wait_over_pointes_answer_does_not_stop_a_session_the_user_sent_nothing(d, monkeypatch, tmp_path):
    """Measured (bar-01): "Wait, wait. Just tell me about lantern." cut Pointe's rundown. lantern happened to be in a turn
    of its own, so the words were taken as a redirect of lantern's work: its turn was stopped, the question was held
    behind that stop, and the user heard "One second." and nothing more. A redirect ends only work the user handed over."""
    monkeypatch.setattr(harnesses.HOST, "state_dir", tmp_path)
    s = _working(d, tmp=tmp_path)
    s.last_delegation_at = 0.0  # in a turn of its own: nothing was sent to it by voice
    d.state.front = Speaker()
    asyncio.run(d.on_user_utterance(f"Wait, wait. Just tell me about {s.name}."))
    assert s.stop_asked_at is None and not d.state.utterance_spent
    assert not any("new request" in text for text, _ in d.state.conn.injector.fed)
