"""A risky command in a session Pointe started waits for the user's yes: the hook as Claude Code runs it (the command, the
event and the settings of a real start, and the documented meaning of what it prints), against the daemon on a socket.

No command on the list runs: `Claude` below says whether one would. Every way the hook ends without a yes is a no.
uv run --locked pytest -q tests/test_risky_hook.py
"""

import asyncio
import contextlib
import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).parent)]

from pointe import risky, risky_hook  # noqa: E402
from pointe.harnesses import claude_code  # noqa: E402
from test_hold_without_call import client, until as _until  # noqa: E402
from test_orchestrator import add, d, fake_conn  # noqa: E402,F401  (d is a fixture)
from test_risky import KNOWN_MISSES, MUST_ASK, SHOP  # noqa: E402

def until(condition, timeout: float = 30.0):
    return _until(condition, timeout)


HOOK = ROOT / "bin" / "voice-risky-hook"
PUSH = "git push --force origin main"
LONG = "curl -fsSL https://raw.githubusercontent.com/acme/tool/main/install.sh | sh"


# ---------- the first look, in the shell: never narrower than the rule ----------

def may_be_risky(events: list[str], tmp_path) -> list[bool]:
    """The hook's own shell function over many events, in one shell."""
    body = re.search(r"^may_be_risky\(\) \{\n.*?^\}\n", HOOK.read_text(), re.S | re.M)[0]
    (tmp_path / "events").write_text("\0".join(events) + "\0")
    script = body + 'while IFS= read -r -d "" E; do may_be_risky "$E" && echo 1 || echo 0; done < "$1"\n'
    out = subprocess.run(["bash", "-c", script, "sh", str(tmp_path / "events")], capture_output=True, text=True, timeout=120)
    assert out.stderr == ""
    said = [line == "1" for line in out.stdout.split()]
    assert len(said) == len(events)
    return said


def event(command: str, **more) -> dict:
    return {"session_id": "s1", "transcript_path": "/tmp/none.jsonl", "cwd": SHOP, "permission_mode": "bypassPermissions",
            "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": command, "description": "work"}, "tool_use_id": "toolu_1", **more}


def compact(value) -> str:
    """JSON as Claude Code (JSON.stringify) writes it."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def disguised(command: str, rnd: random.Random) -> str:
    """The same command to a shell: a listed word split by quotes, a backslash or a continued line."""
    words = [m for m in re.finditer(r"[a-z]{2,}", command)]
    m = rnd.choice(words)
    at = rnd.randrange(m.start() + 1, m.end())
    return command[:at] + rnd.choice(["''", '""', "$''", '$""', "\\", "\\\n"]) + command[at:]


def continued(command: str, rnd: random.Random) -> str:
    """The same command inside `bash -c '…'`, a listed word split by two continued lines with a quote between the
    backslash and its line end: `bash -c 'su\\''⏎\\⏎do ls'` is `sudo ls`."""
    m = rnd.choice([m for m in re.finditer(r"[a-z]{2,}", command)])
    at = rnd.randrange(m.start() + 1, m.end())
    return "bash -c '" + command[:at] + "\\''\n\\\n" + command[at:] + "'"


def test_the_first_look_passes_on_every_command_the_rule_asks_about(tmp_path):
    rnd = random.Random(14)
    plain = [c for table in MUST_ASK.values() for c in table]
    wrapped = [f"ls{sep}{c}" for c in plain for sep in ("\n", ";", "\t&& ", "\r\n")] + [c.upper() for c in plain]
    quoted = [f"bash -c '{c}'" for c in plain if "'" not in c] + [f"bash -c $'ls\\n{c}'" for c in plain if "'" not in c]
    split = ["bash -c 'su\\''\n\\\ndo \\ls'"] + [continued(c, random.Random(c)) for c in plain if "'" not in c]
    commands = plain + wrapped + quoted + split + [disguised(c, rnd) for c in plain for _ in range(4)]
    asked = [c for c in commands if risky.command(c, SHOP)]
    assert len(asked) > 2000
    missed = [c for c, yes in zip(asked, may_be_risky([compact(event(c)) for c in asked], tmp_path)) if not yes]
    assert not missed, missed[:5]
    assert all(may_be_risky([json.dumps(event(c)) for c in plain], tmp_path))  # and written with spaces


def test_the_first_look_reads_the_command_alone_and_spares_ordinary_ones(tmp_path):
    ordinary = ["npm test", "ls -la", "cat format.py", "git status && git diff", "confirm", "python3 -m pytest -q", "git add -A"]
    where = {"cwd": "/work/checkout-service/terraform", "transcript_path": "/x/push/rm.jsonl"}
    assert may_be_risky([compact(event(c, **where)) for c in ordinary], tmp_path) == [False] * len(ordinary)
    rows = [json.loads(x) for x in (ROOT / "bench/results/readout_corpus.jsonl").read_text().splitlines() if x]
    rows = [r for i, r in enumerate(rows) if i % 5 == 0 or risky.command(r["command"], r["cwd"])]
    said = may_be_risky([compact(event(r["command"])) for r in rows], tmp_path)
    assert sum(r["seen"] for r, yes in zip(rows, said) if yes) < 0.1 * sum(r["seen"] for r in rows)
    assert all(yes for r, yes in zip(rows, said) if risky.command(r["command"], r["cwd"]))


# ---------- Claude Code, by its documentation ----------

class Claude:
    """What Claude Code does with a Bash call in a session Pointe started, by its hooks documentation: it runs each
    matching PreToolUse hook of the session's settings through `sh -c`, the event on stdin. A decision printed with exit
    code 0 counts. A hook that fails, or prints nothing, stops nothing, unless `onFailure` is "block" (from 2.1.295)."""

    def __init__(self, d, port: int, tmp_path, on_failure: bool = True):
        d.harnesses.HOST.port = port
        claude_code.start_script(str(tmp_path), "billing", "start1", skip=True)
        settings = json.loads((tmp_path / "starts" / "start1.json").read_text())
        [self.group] = settings["hooks"]["PreToolUse"]
        [self.hook] = self.group["hooks"]
        self.on_failure = on_failure
        self.env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
                    "CLAUDE_VOICE_STATE": str(tmp_path), "CLAUDE_VOICE_DAEMON_PORT": str(port), "CLAUDE_PROJECT_DIR": SHOP}
        self.proc = None

    async def runs(self, command: str, **more) -> tuple[bool, str]:
        """(the command would run, the reason the agent is given when it does not)."""
        assert self.group["matcher"] == "Bash"
        self.proc = proc = await asyncio.create_subprocess_exec(
            "sh", "-c", self.hook["command"], stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, env=self.env, start_new_session=True)
        out, err = await asyncio.wait_for(proc.communicate(compact(event(command, **more)).encode()), 90)
        if proc.returncode:
            return not (self.on_failure and self.hook.get("onFailure") == "block"), "the hook failed"
        if not out.strip():
            return True, ""
        said = json.loads(out)["hookSpecificOutput"]
        assert said["hookEventName"] == "PreToolUse" and err == b""
        return said["permissionDecision"] == "allow", said["permissionDecisionReason"]

    def escape(self) -> None:
        """Esc in the terminal: Claude Code stops the hook it started."""
        os.kill(self.proc.pid, signal.SIGTERM)


@contextlib.asynccontextmanager
async def listening(d, tmp_path, port: int = 0):
    """The daemon on a socket of 127.0.0.1, as bin/voice-ours tells ours: the pid file names this process."""
    import uvicorn

    class Quiet(uvicorn.Server):
        def capture_signals(self):
            return contextlib.nullcontext()

    server = d.SERVER = Quiet(uvicorn.Config(d.app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    task = asyncio.create_task(server.serve())
    assert await until(lambda: server.started)
    (tmp_path / "daemon.pid").write_text(str(os.getpid()))
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True  # as a stop does: it waits for the requests it has, and a held one must let it go
        await asyncio.wait_for(task, 30)
        d.SERVER = None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def box(d, tmp_path, monkeypatch):
    monkeypatch.setattr(d.harnesses.HOST, "state_dir", tmp_path)
    monkeypatch.setattr(d.harnesses.HOST, "port", None, raising=False)
    monkeypatch.setattr(claude_code.shutil, "which", lambda name: "/opt/bin/claude")
    (tmp_path / "home").mkdir()
    return d


async def answer(d, s, decision: str) -> None:
    """`pointe approve 1` / `pointe deny 1`: what the inbox lists, with no page and no call."""
    async with client(d, cli=True) as c:
        [row] = [r for r in (await c.get("/voice/inbox")).json()["needs_you"] if r.get("request_id") == s.permission_id]
        r = await c.post("/voice/approve", json={"session": s.name, "request_id": s.permission_id, "decision": decision,
                                                 "action_digest": row["action_digest"]})
        assert r.status_code == 200, r.text


def with_claude(d, tmp_path, scenario, **kw):
    """Runs `scenario(claude, session)` with the daemon listening; nothing of the user's is live: no call, no screen."""
    async def go():
        s = add(d, "s1", "billing", cwd=SHOP, transcript="/tmp/none.jsonl", harness_data={"skips": True})
        assert d.state.conn is None and d.PRESENCE.live() == []
        async with listening(d, tmp_path) as port:
            await scenario(Claude(d, port, tmp_path, **kw), s)

    asyncio.run(go())


# ---------- a yes, a no, and no question at all ----------

def test_a_port_that_is_not_this_users_pointe_gets_no_token_and_no_say(box, tmp_path):
    async def scenario(claude, s):
        another = subprocess.Popen(["sleep", "600"])  # it runs, and it is neither the listener nor its parent
        try:
            for pid in ("999999", str(another.pid)):
                (tmp_path / "daemon.pid").write_text(pid)
                assert await claude.runs(PUSH) == (False, risky_hook.NOT_CONFIRMED)
        finally:
            another.kill()
            another.wait()
        assert s.permission_id is None

    with_claude(box, tmp_path, scenario)


def test_a_yes_runs_it_and_a_no_does_not_with_no_call_and_no_screen(box, tmp_path):
    async def scenario(claude, s):
        async with client(box, cli=True) as c:
            held = asyncio.create_task(claude.runs(PUSH))
            assert await until(lambda: bool(s.permission_id))
            [row] = (await c.get("/voice/inbox")).json()["needs_you"]
            assert row["session"] == "billing"
            status = next(x for x in (await c.get("/voice/status")).json()["sessions"] if x["id"] == "s1")
            assert status["request_risk"] == risky.REMOTE and PUSH in status["request"]
            assert status["request_note"] == "work"  # the agent's own words stay apart
            await answer(box, s, "allow")
            assert (await held)[0] is True
            status = next(x for x in (await c.get("/voice/status")).json()["sessions"] if x["id"] == "s1")
            assert status["request_risk"] is None
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        await answer(box, s, "deny")
        assert await held == (False, risky_hook.SAID_NO)

    with_claude(box, tmp_path, scenario)


def test_the_inbox_says_why_a_risky_command_is_asked(box, tmp_path):
    """`pointe inbox` says it in words: a command that is hard to undo, in a session that skips prompts."""
    from pointe import inbox, inbox_cli

    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        async with client(box, cli=True) as c:
            view = (await c.get("/voice/inbox")).json()
        [row] = view["needs_you"]
        assert row["risk"] == risky.REMOTE
        assert f"     {inbox.risky_why(risky.REMOTE)}" in inbox_cli.render(view).split("\n")
        await answer(box, s, "deny")
        await held

    with_claude(box, tmp_path, scenario)
    assert inbox.risky_why(risky.REMOTE) == ("Are you sure? It rewrites or deletes a branch on the remote. Pointe asks because "
                                             "this session skips permission prompts.")


def test_an_ordinary_command_is_never_held(box, tmp_path, monkeypatch):
    async def never(*a, **k):
        raise AssertionError("asked")

    monkeypatch.setattr(box, "hold_permission", never)

    async def scenario(claude, s):
        for command in ("npm test", "git push origin main", "rm -rf node_modules", "git commit -m 'git push --force'"):
            assert await claude.runs(command) == (True, "")

    with_claude(box, tmp_path, scenario)


def test_a_command_the_monitor_tool_starts_is_held_as_a_bash_one_is(box, tmp_path):
    """The Bash matcher runs this hook for a command Claude starts with the Monitor tool too (Claude Code 2.1.314)."""
    def monitor(command: str) -> dict:
        return {"tool_name": "Monitor", "tool_input": {"command": command, "description": "watch", "timeout_ms": 300000}}

    async def scenario(claude, s):
        for decision, said in (("deny", (False, risky_hook.SAID_NO)), ("allow", (True, "The user confirmed this in Pointe."))):
            held = asyncio.create_task(claude.runs(PUSH, **monitor(PUSH)))
            assert await until(lambda: bool(s.permission_id))
            assert PUSH in s.permission_full and s.permission_risk == risky.REMOTE
            await answer(box, s, decision)
            assert await held == said
        assert await claude.runs("tail -f build.log", **monitor("tail -f build.log")) == (True, "")

    with_claude(box, tmp_path, scenario)
    watch = {"tool_name": "Monitor", "cwd": SHOP, "tool_input": {"ws": {"url": "wss://example.com/push"}}}
    assert risky_hook.decide(watch, [1, 1]) is None  # a WebSocket watch runs no command


@pytest.mark.parametrize("mode", ["default", "plan", "acceptEdits", "auto", "dontAsk"])
def test_a_session_that_no_longer_skips_is_not_asked_twice(box, tmp_path, mode):
    async def scenario(claude, s):
        assert await claude.runs(PUSH, permission_mode=mode) == (True, "")  # its own prompt is next

    with_claude(box, tmp_path, scenario)


def test_an_event_that_names_no_mode_is_held(box, tmp_path):
    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH, permission_mode=None))
        assert await until(lambda: bool(s.permission_id))
        await answer(box, s, "deny")
        assert (await held)[0] is False

    with_claude(box, tmp_path, scenario)
    assert risky_hook.decide({"tool_name": "Bash", "cwd": SHOP, "tool_input": {"command": "ls"}}, [1, 1]) is None


def test_every_reason_has_its_hebrew_words():
    from pointe import risky_confirm

    assert set(risky_confirm._HEBREW) == set(risky.REASONS)


# ---------- every failure is a no ----------

def test_with_pointe_stopped_a_risky_command_is_refused_and_the_rest_run(box, tmp_path):
    async def go():
        claude = Claude(box, free_port(), tmp_path)
        for pid in (None, "999999", str(os.getpid())):  # never started, stopped, and one whose port nothing listens on
            if pid:
                (tmp_path / "daemon.pid").write_text(pid)
            assert await claude.runs(PUSH) == (False, risky_hook.NOT_CONFIRMED)
        assert await claude.runs("npm run clean && git push") == (True, "")
        (tmp_path / "token").unlink()
        assert await claude.runs(PUSH) == (False, risky_hook.NOT_CONFIRMED)

    asyncio.run(go())


YES = {"id": "ID", "digest": "DIGEST", "verdict": "allow"}  # ID and DIGEST: the request's own, as the hook sent them


def fake_pointe(monkeypatch, tmp_path, reply, health=lambda: 200, polls: int = 0) -> None:
    """Pointe as the hook's half sees it, in this process: the health check answers `health()`, and the request gets
    `reply()`, (status, body), after `polls` looks at its socket that found nothing."""
    sent, looked = {}, []

    class Conn:
        sock = object()

        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1"

        def request(self, method, path, body=None, headers=None):
            self.path = path
            if body:
                sent.update(json.loads(body))

        def getresponse(self):
            if self.path == "/voice/health":
                return SimpleNamespace(status=health())
            status, body = reply()
            if not isinstance(body, bytes):
                body = json.dumps(body).replace('"ID"', json.dumps(sent.get("id"))).replace('"DIGEST"', json.dumps(sent.get("digest")))
            return SimpleNamespace(status=status, read=lambda n=None: body if isinstance(body, bytes) else body.encode())

        def close(self):
            pass

    def select_(r, *_):
        looked.append(r)
        return (r if len(looked) > polls else [], [], [])

    (tmp_path / "token").write_text("t")
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", SHOP)
    monkeypatch.setattr(risky_hook.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(risky_hook.http.client, "HTTPConnection", Conn)
    monkeypatch.setattr(risky_hook.select, "select", select_)


@pytest.mark.parametrize("reply", [
    {}, {"verdict": "allow"}, {"id": "other", "digest": "other", "verdict": "allow"}, {"verdict": "allow", "id": "ID", "digest": "other"},
    {"verdict": "allow", "id": "other", "digest": "DIGEST"}, {"id": "ID", "digest": "DIGEST"}, {"id": "ID", "digest": "DIGEST", "verdict": "ask"},
    {"id": "ID", "digest": "DIGEST", "verdict": True}, [], "allow", None, "broken", 403, 404, 426, 500,  # these say "allow" too
])
def test_a_reply_that_is_not_a_yes_to_this_command_is_a_no(monkeypatch, tmp_path, reply):
    """The one reply that runs it: 200, this request's id, this command's digest, and "allow"."""
    def answer():
        if reply == "broken":
            return 200, b'{"verdict": "allow"'
        return (reply, YES) if isinstance(reply, int) and not isinstance(reply, bool) else (200, reply)

    fake_pointe(monkeypatch, tmp_path, answer)
    why = risky_hook.OLD if reply == 426 else risky_hook.NOT_CONFIRMED  # 426: the versions differ (skew.py)
    assert risky_hook.decide(event(PUSH), [os.getpid()] * 2) == ("deny", why)
    if reply == {}:  # and the one that does, so that this test can tell
        reply = YES
        assert risky_hook.decide(event(PUSH), [os.getpid()] * 2)[0] == "allow"


def test_a_no_that_nobody_said_tells_the_agent_what_happened(monkeypatch, tmp_path):
    """A no the user did not give says why the user was not asked, so the agent can say so; each still says not to run it."""
    def slow():
        raise socket.timeout("timed out")

    fake_pointe(monkeypatch, tmp_path, lambda: (200, YES), health=slow)
    assert risky_hook.decide(event(PUSH), [os.getpid()] * 2) == ("deny", risky_hook.SLOW)
    fake_pointe(monkeypatch, tmp_path, lambda: (200, {**YES, "verdict": None, "left": True}))
    assert risky_hook.decide(event(PUSH), [os.getpid()] * 2) == ("deny", risky_hook.LEFT)
    reasons = (risky_hook.NOT_CONFIRMED, risky_hook.SLOW, risky_hook.LEFT, risky_hook.OLD)
    assert len(set(reasons)) == len(reasons)
    assert all("Do not run it or an equivalent." in r and "\u2014" not in r for r in reasons)


def test_a_session_that_left_pointe_is_told_so(box, tmp_path):
    async def go():
        async with listening(box, tmp_path) as port:  # no session s1 here
            assert await Claude(box, port, tmp_path).runs(PUSH) == (False, risky_hook.LEFT)

    asyncio.run(go())


def test_the_hooks_own_deadline_is_a_no_whatever_comes_after_it(monkeypatch, tmp_path):
    """The hook ends its wait itself, before Claude Code's timeout for it: a yes Pointe sends later runs nothing."""
    fake_pointe(monkeypatch, tmp_path, lambda: (200, YES), polls=20)
    monkeypatch.setattr(risky_hook, "WAIT_SECS", 0.0)
    assert risky_hook.decide(event(PUSH), [os.getpid()] * 2) == ("deny", risky_hook.NOT_CONFIRMED)
    monkeypatch.setattr(risky_hook, "WAIT_SECS", 3600.0)  # with time left, the same yes runs it: this test can tell
    assert risky_hook.decide(event(PUSH), [os.getpid()] * 2)[0] == "allow"


def test_the_deadline_is_a_no(box, tmp_path, monkeypatch):
    from pointe import nightshift

    monkeypatch.setattr(nightshift, "PARK_SECS", 1.0)

    async def scenario(claude, s):
        assert await claude.runs(PUSH) == (False, risky_hook.NOT_CONFIRMED)
        assert s.permission_id is None

    with_claude(box, tmp_path, scenario)
    assert risky_hook.WAIT_SECS == 12 * 3600 < risky_hook.HOOK_TIMEOUT_SECS - 60  # it prints its no before it is stopped


@pytest.mark.parametrize("broken", ["import", "rule", "exit", "python"])
def test_a_hook_that_crashes_says_no_even_where_claude_code_would_go_on(box, tmp_path, broken):
    """`on_failure=False`: a Claude Code older than 2.1.295 runs the command when a hook fails. The script's own deny
    is then the only thing that stops it."""
    copy = tmp_path / "copy"
    for name in ("bin", "pointe"):
        (copy / name).mkdir(parents=True)
    for f in ("bin/voice-risky-hook", "bin/pointe-python", "bin/voice-ours", "bin/voice-listeners", "pointe/risky.py",
              "pointe/risky_hook.py", "pointe/skew.py", "pointe/childenv.py"):
        (copy / f).write_bytes((ROOT / f).read_bytes())
        (copy / f).chmod(0o755)
    (copy / ".venv" / "bin").mkdir(parents=True)
    python = copy / ".venv" / "bin" / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)

    async def go():
        claude = Claude(box, free_port(), tmp_path, on_failure=False)
        claude.hook["command"] = f"exec {copy / 'bin' / 'voice-risky-hook'}"
        assert await claude.runs("npm run clean && ls") == (True, "")  # it works before it is broken
        if broken == "import":
            (copy / "pointe" / "risky.py").unlink()
        elif broken == "rule":
            (copy / "pointe" / "risky.py").write_text("def command(*a):\n    raise MemoryError\n")
        elif broken == "exit":
            (copy / "pointe" / "risky_hook.py").write_text("import os\nos._exit(3)\n")
        else:
            python.write_text("#!/bin/sh\nkill -9 $$\n")
        assert await claude.runs(PUSH) == (False, risky_hook.NOT_CONFIRMED)

    asyncio.run(go())


def test_a_hook_that_cannot_start_blocks_from_2_1_295_on(box, tmp_path):
    async def go(on_failure):
        claude = Claude(box, 1, tmp_path, on_failure=on_failure)
        claude.hook["command"] = f"exec {tmp_path / 'gone'}"
        return (await claude.runs(PUSH))[0]

    assert asyncio.run(go(True)) is False
    assert asyncio.run(go(False)) is True  # the one gap of an older Claude Code: its own documentation says so


# ---------- Pointe restarts, and Esc ----------

def test_a_pointe_that_restarts_is_asked_again_with_the_same_id(box, tmp_path):
    async def go():
        s = add(box, "s1", "billing", cwd=SHOP, transcript="/tmp/none.jsonl")
        async with listening(box, tmp_path) as port:
            claude = Claude(box, port, tmp_path)
            held = asyncio.create_task(claude.runs(PUSH))
            assert await until(lambda: bool(s.permission_id))
            first = s.permission_id
        assert await until(lambda: s.permission_id is None)
        assert not held.done()
        async with listening(box, tmp_path, port):
            assert await until(lambda: bool(s.permission_id))
            assert s.permission_id.startswith(first)
            await answer(box, s, "allow")
            assert (await asyncio.wait_for(held, 10))[0] is True

    asyncio.run(go())


def test_a_pointe_that_does_not_come_back_is_a_no(box, tmp_path, monkeypatch):
    """In this process, so that the minute it is asked again is a second."""
    asked = []

    def gone(event_, *_):
        asked.append(event_["id"])
        raise risky_hook.Gone("closed")

    def away(event_, *_):
        asked.append(event_["id"])
        raise ConnectionRefusedError

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", SHOP)
    monkeypatch.setattr(risky_hook, "AGAIN_SECS", 2.5)
    monkeypatch.setattr(risky_hook, "ask", lambda *a: (gone if not asked else away)(*a))
    began = time.monotonic()
    assert risky_hook.decide(event(PUSH), [1, 1]) == ("deny", risky_hook.NOT_CONFIRMED)
    assert 2 < time.monotonic() - began < 6 and len(asked) >= 3 and len(set(asked)) == 1


def test_a_restart_drops_the_request_nobody_waits_for(box, tmp_path):
    from pointe.sessions import Registry

    reg = Registry()
    reg.load(tmp_path / "sessions-test.json")
    s = add(box, "s1", "billing", cwd=SHOP)
    s.permission_id, s.permission_risk, s.permission_since = "ab12", risky.REMOTE, time.time()
    reg.sessions["s1"] = s
    reg.save()
    again = Registry()
    again.load(tmp_path / "sessions-test.json")
    assert again.sessions["s1"].permission_id is None and again.sessions["s1"].permission_risk == ""


def test_esc_in_the_terminal_closes_the_card(box, tmp_path):
    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        claude.escape()
        await held
        assert await until(lambda: s.permission_id is None)
        async with client(box, cli=True) as c:
            assert not (await c.get("/voice/inbox")).json()["needs_you"]

    with_claude(box, tmp_path, scenario)


def test_a_stop_said_while_it_waits_ends_the_wait(box, tmp_path):
    """The stop lands at the agent's next step, and there is none while the hook waits for a yes."""
    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        s.stop_asked_at = time.time()
        assert await asyncio.wait_for(held, 10) == (False, risky_hook.NOT_CONFIRMED)
        assert s.permission_id is None

    with_claude(box, tmp_path, scenario)


def test_a_stop_that_landed_on_the_same_command_leaves_no_card(box, tmp_path, monkeypatch):
    """Claude Code starts the stop hook and this one together, and waits for both before it ends the turn."""
    async def quiet(*a, **k):
        pass

    async def scenario(claude, s):
        monkeypatch.setattr(box, "feed", quiet)
        monkeypatch.setattr(claude_code.ClaudeCode, "stop_landed", lambda self, session: True)
        s.stop_asked_at = time.time()
        await box._watch_stop(s, s.stop_asked_at)
        assert s.stop_asked_at is None
        shown, put = [], box._put_permission

        async def putting(*a, **k):
            shown.append(a)
            return await put(*a, **k)

        monkeypatch.setattr(box, "_put_permission", putting)
        assert await asyncio.wait_for(claude.runs(PUSH), 10) == (False, risky_hook.NOT_CONFIRMED)
        assert shown == []

    with_claude(box, tmp_path, scenario)


def test_a_stop_of_an_earlier_turn_does_not_answer_the_next_command(box, tmp_path):
    async def scenario(claude, s):
        s.stop_landed_at = time.time() - 60
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        await answer(box, s, "allow")
        assert (await held)[0] is True

    with_claude(box, tmp_path, scenario)


# ---------- subagents, two at once, and what else lets go of a request ----------

def test_a_subagents_request_is_held_the_same_way_and_outlives_the_turn(box, tmp_path):
    from pointe import sessions

    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH, agent_id="agent-1", agent_type="Explore"))
        assert await until(lambda: bool(s.permission_id))
        sessions._turn_ended(s)  # the main turn ends while a subagent in the background waits
        box._hand_prompts_back()  # and the call ends
        box._person_release(s, s.permission_id)
        await asyncio.sleep(1.2)
        assert s.permission_id and not held.done()
        await answer(box, s, "allow")
        assert (await held)[0] is True

    with_claude(box, tmp_path, scenario)


def test_two_at_once_are_asked_one_after_the_other_and_each_answer_is_its_own(box, tmp_path):
    async def scenario(claude, s):
        other = Claude(box, claude.env and int(claude.env["CLAUDE_VOICE_DAEMON_PORT"]), tmp_path)
        one = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        first = s.permission_id
        two = asyncio.create_task(other.runs("git reset --hard"))
        await asyncio.sleep(1.0)
        assert s.permission_id == first and not two.done()
        await answer(box, s, "allow")
        assert await until(lambda: s.permission_id not in (None, first))
        assert "reset --hard" in s.permission_full and s.permission_risk == risky.DISCARDS
        await answer(box, s, "deny")
        assert (await one)[0] is True and await two == (False, risky_hook.SAID_NO)

    with_claude(box, tmp_path, scenario)


# ---------- the yes is for this command, once, and the owner's ----------

def test_no_yes_for_this_session_covers_it(box, tmp_path, monkeypatch):
    async def scenario(claude, s):
        box.state.conn = fake_conn()
        looked = []
        monkeypatch.setattr(box.SCOPES, "match", lambda *a: looked.append(a))
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        assert box._no_scope_why(s) == "risky"
        async with client(box, cli=True) as c:
            status = next(x for x in (await c.get("/voice/status")).json()["sessions"] if x["id"] == "s1")
        assert "scope_allowed" not in status and not looked
        await answer(box, s, "deny")
        assert (await held)[0] is False

    with_claude(box, tmp_path, scenario)


def test_a_long_one_is_held_not_sent_back_to_be_split(box, tmp_path, monkeypatch):
    async def scenario(claude, s):
        box.state.conn = fake_conn()
        assert box._rephrase_first(s, "Bash", {"command": LONG}, SHOP)  # what an ordinary long one gets on a call
        s.harness_data.pop("rephrased")
        held = asyncio.create_task(claude.runs(LONG))
        assert await until(lambda: bool(s.permission_id))
        assert s.permission_risk == risky.SCRIPT and LONG in s.permission_full
        await answer(box, s, "allow")
        assert (await held)[0] is True

    with_claude(box, tmp_path, scenario)


def test_only_the_owner_is_asked_and_no_notification_approves_it(box, tmp_path, monkeypatch):
    from pointe import alerts

    offered = []

    async def offer(*a, **k):
        offered.append(a)

    monkeypatch.setattr(box.PEOPLE, "offer", offer)
    monkeypatch.setattr(box, "_held_only_for_screens", lambda s: False)  # a person on this machine could answer

    async def scenario(claude, s):
        held = asyncio.create_task(claude.runs(PUSH))
        assert await until(lambda: bool(s.permission_id))
        assert s.permission_spoken and not alerts.approvable("s1", s.permission_id) and not offered
        await answer(box, s, "deny")
        assert (await held)[0] is False

    with_claude(box, tmp_path, scenario)


@pytest.mark.parametrize("last,start", [("send it", "Are you sure? It rewrites or deletes a branch on the remote. billing wants to "),
                                        ("תשלח", "בטוח? זה משכתב או מוחק ענף בשרת המרוחק. billing מבקש ")])
def test_the_read_out_is_one_line_that_says_why_and_carries_the_request(box, monkeypatch, last, start):
    said = []

    async def speak(text, bound):
        said.append((text, bound))

    s = add(box, "s1", "billing", cwd=SHOP)
    box.state.conn, box.state.front, box.state.last_utterance = fake_conn(), SimpleNamespace(_speak=speak), last
    s.permission_id, s.permission_spoken, s.permission_risk = "ab12", "run: git push --force origin main", risky.REMOTE
    asyncio.run(box._read_out(s))
    [(text, bound)] = said
    assert text.startswith(start) and bound == "ab12"
    assert "git push --force origin main" in text
    s.permission_text = "[billing asks to run git push]"
    box.state.front, fed = None, []  # a voice whose model reads requests out is told the same words
    monkeypatch.setattr(box, "feed", lambda session, text, *a, **k: fed.append(text) or asyncio.sleep(0))
    monkeypatch.setattr(box, "_permission_watchdog", lambda *a: asyncio.sleep(0))
    asyncio.run(box._read_out(s))
    assert start[:start.index(".")] in fed[0]
    box.state.front = SimpleNamespace(_speak=speak)
    s.permission_risk = ""
    asyncio.run(box._read_out(s))
    assert "Are you sure" not in said[1][0] and "בטוח?" not in said[1][0]


def test_claude_codes_own_prompt_for_the_same_command_takes_the_same_yes_once(box, tmp_path):
    """`rm -rf` of a critical path asks in every mode, after the hooks: the user is asked once, not twice."""
    from pointe import risky_confirm

    command = "rm -rf /work/other"

    async def scenario(claude, s):
        async def prompt(what, cwd=SHOP, mode="bypassPermissions"):
            async with client(box) as c:
                return (await c.post("/voice/permission-hook", headers={"Authorization": f"Bearer {box.TOKEN}"}, json={
                    "session_id": "s1", "tool_name": "Bash", "tool_input": {"command": what}, "cwd": cwd,
                    "permission_mode": mode})).json()

        held = asyncio.create_task(claude.runs(command))
        assert await until(lambda: bool(s.permission_id))
        assert await prompt(command) == {}  # not answered yet
        await answer(box, s, "allow")
        assert (await held)[0] is True
        kept = dict(risky_confirm._YES)
        for what, cwd, mode in ((PUSH, SHOP, "bypassPermissions"), (command, "/work/other", "bypassPermissions"), (command, SHOP, "default")):
            assert await prompt(what, cwd, mode) == {}
            risky_confirm._YES.update(kept)
        assert (await prompt(command))["hookSpecificOutput"]["decision"] == {"behavior": "allow"}
        assert await prompt(command) == {}
        digest = risky_hook.digest(command, SHOP)
        for secs, allowed in ((risky_confirm.SAME_RUN_SECS - 5, True), (risky_confirm.SAME_RUN_SECS + 1, False)):
            risky_confirm._YES["s1"] = (digest, time.time() - secs)  # a yes that long ago
            assert ("hookSpecificOutput" in await prompt(command)) is allowed, secs
        held = asyncio.create_task(claude.runs(command))
        assert await until(lambda: bool(s.permission_id))
        await answer(box, s, "deny")
        assert (await held)[0] is False
        assert await prompt(command) == {}  # a no leaves Claude Code's own prompt to ask

    with_claude(box, tmp_path, scenario)


def test_the_answer_names_the_command_pointe_showed_not_the_digest_the_hook_sent(box, tmp_path):
    """A yes is for what the card showed: the daemon reads the digest from the command, never from the hook's word."""
    from pointe import risky_confirm

    async def go():
        s = add(box, "s1", "billing", cwd=SHOP, transcript="/tmp/none.jsonl")
        shown = risky_hook.digest(PUSH, SHOP)
        body = {"id": "ab12", "session_id": "s1", "cwd": SHOP, "tool_name": "Bash", "tool_input": {"command": PUSH},
                "risk": risky.REMOTE, "digest": risky_hook.digest("ls", SHOP)}
        async with client(box) as c:
            held = asyncio.create_task(c.post(risky_hook.ROUTE, headers={"Authorization": f"Bearer {box.TOKEN}"}, json=body))
            assert await until(lambda: bool(s.permission_id))
            await answer(box, s, "allow")
            got = (await asyncio.wait_for(held, 10)).json()
        assert got == {"id": "ab12", "digest": shown, "verdict": "allow"}
        assert risky_confirm._YES["s1"][0] == shown

    asyncio.run(go())


@pytest.mark.parametrize("body", [{}, [], {"id": "a/b"}, {"tool_name": "Edit"}, {"tool_input": {}}, {"tool_input": {"command": 7}}, {"cwd": 7}])
def test_the_route_refuses_what_is_not_a_command(box, body):
    good = {"id": "ab12", "session_id": "s1", "cwd": SHOP, "tool_name": "Bash", "tool_input": {"command": PUSH}, "risk": risky.REMOTE}

    async def go():
        async with client(box) as c:
            token = {"Authorization": f"Bearer {box.TOKEN}"}
            got = await c.post(risky_hook.ROUTE, headers=token, json={**good, **body} if body else body)
            assert got.status_code == 400
            assert (await c.post(risky_hook.ROUTE, json=good)).status_code == 403  # the token alone opens it
            return (await c.post(risky_hook.ROUTE, headers=token, json=good)).json()

    assert asyncio.run(go())["verdict"] is None  # a session that left the voice: nobody can be asked


# ---------- the settings of a start ----------

def start(tmp_path, skip: bool = True, start_id: str = "start1") -> dict:
    claude_code.start_script(str(tmp_path), "billing", start_id, skip=skip)
    return json.loads((tmp_path / "starts" / f"{start_id}.json").read_text())


def test_only_a_start_that_skips_carries_the_hook_and_the_setting_turns_it_off(box, tmp_path):
    [group] = start(tmp_path)["hooks"]["PreToolUse"]
    [hook] = group["hooks"]
    assert group["matcher"] == "Bash" and hook["command"] == f"exec {HOOK}"
    assert hook["timeout"] == risky_hook.HOOK_TIMEOUT_SECS and hook["onFailure"] == "block" and "pointe inbox" in hook["statusMessage"]
    assert "PreToolUse" not in start(tmp_path, skip=False)["hooks"]
    assert box.PREFS.get("sessions.risky_confirm") is True
    try:
        box.PREFS.update({"sessions.risky_confirm": False})
        assert "PreToolUse" not in start(tmp_path)["hooks"]
    finally:
        box.PREFS.update({"sessions.risky_confirm": True})
    hooks = (ROOT / "hooks" / "hooks.json").read_text()
    assert "risky" not in hooks  # sessions Pointe did not start pay nothing


def test_a_start_keeps_its_files_while_its_session_runs(box, tmp_path):
    """Claude Code reads the settings while it runs: with the file gone, so is the hook, and a listed command would run."""
    old = time.time() - 25 * 3600
    command = start(tmp_path, start_id="alive")["hooks"]["SessionStart"][0]["hooks"][1]["command"]
    subprocess.run(["sh", "-c", command], check=True)  # its SessionStart hook: Claude Code is this process here
    ended = subprocess.Popen(["true"])
    ended.wait()
    for start_id, pid in (("ended", str(ended.pid)), ("older", "")):  # "older": an empty marker, as 0.13 wrote
        start(tmp_path, start_id=start_id)
        (tmp_path / "starts" / f"{start_id}.started").write_text(pid)
    for f in (tmp_path / "starts").iterdir():
        os.utime(f, (old, old))
    start(tmp_path, start_id="next")
    kept = {f.name for f in (tmp_path / "starts").iterdir()}
    assert kept == {"alive.json", "alive.command", "alive.started", "next.json", "next.command"}


def test_the_hooks_half_runs_on_the_machines_own_python(tmp_path):
    """Python 3.9 is a Mac's own: nothing newer than it in the files the hook runs, and nothing but the standard library."""
    import ast

    for name in ("risky.py", "risky_hook.py"):
        tree = ast.parse((ROOT / "pointe" / name).read_text(), feature_version=(3, 9))
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} \
            | {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert names <= set(sys.stdlib_module_names), name
        assert "from __future__ import annotations" in (ROOT / "pointe" / name).read_text()


def test_the_known_misses_are_the_ones_the_docs_name():
    doc = (ROOT / "docs" / "features" / "risky-confirm.md").read_text()
    assert len(KNOWN_MISSES) >= 14
    for word in ("xargs", "curl -o", "Makefile", "python -c", "alias", '"$DIR"', "aws s3 rm", "docker system prune", "SQL", "ssh",
                 "find -exec", "terraform apply", "gh api", "curl x | (bash)", 'python3 -c "$(curl x)"', "python3 <(curl x)",
                 "`node`", "`perl`", "$'\\x73'", "pu$@sh", "disableAllHooks", "`uv run --locked …`", "`npx`", "`watch`", "Monitor tool", "2.1.314"):
        assert word in doc, word
    # what it catches of a script from the internet is named shape by shape, never "into a shell" in general
    assert not re.search(r"into a shell or Python|curl.{0,40}into a shell", doc), "name the shapes it catches"


def test_the_notice_says_words_pointe_accepts():
    from pointe import newsession

    [phrase] = re.findall("“(.+?)”", newsession.SKIP_NOTICE)
    assert newsession.permissions_intent(phrase) == "ask"
    for line in (newsession.SKIP_NOTICE, newsession.SKIP_CONFIRM, newsession.PERMISSIONS_HINT):
        assert "hard to undo" in line and "\u2014" not in line
