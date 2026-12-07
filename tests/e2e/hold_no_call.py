"""Hold without a call (L2), with real agents and no call: Claude Code, Codex and OpenCode sessions joined to one
isolated daemon, a screen that reports itself, and each request answered three ways.

For each agent (Claude Code in a terminal; Codex 0.131.0+ and OpenCode v2.0.4+ through their approvals-only watcher;
OpenCode's request is a read outside its project, since its shell commands are not held):
  1. held: with a live screen the request waits in Pointe (status, `pointe inbox`), and its own prompt still shows;
  2. its prompt: answered at the agent's own prompt, the request runs and leaves the status, the inbox and the store;
  3. cli: `pointe approve 1` typed in a terminal answers the next one through the daemon (via=cli), and it runs; from
     a pipe (an agent's shell tool) it is refused;
  3b, 3c. "No" (and Esc, where there is a TUI here) at its own prompt: it does not run, and it leaves Pointe;
  4. no screen: with no live screen the request is never held (its own prompt answers it);
  5. call setting: `approvals.hold` = call with a live screen is not held either (0.12's behaviour).
OpenCode only:
  0. a shell command is not held: its own prompt keeps it, and the inbox says it waits there.
Claude Code only:
  6. a subagent's request (the Agent tool, in the background) arrives with agent_id and is not held: its dialog
     is not in the main view.

Run (spends a few model turns on each agent, on its own login; Codex needs its daemon, OpenCode its service):
  CLAUDE_VOICE_STATE=/tmp/cv-state-hold CLAUDE_VOICE_DAEMON_PORT=7907 CLAUDE_VOICE_TLS_PORT=7507 \\
      uv run python -u -I tests/e2e/hold_no_call.py [cc,cx,oc] [quick]
`quick` runs rows 1, 1b, 2 and 4 only: about two minutes for `cx,oc`.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path[0:0] = [str(Path(__file__).resolve().parents[2] / "pointe"), str(Path(__file__).resolve().parents[2])]
from rig import DAEMON, ROOT, STATE, fresh_state, log_lines, stop_daemon  # noqa: E402
from hook_session import JoinedSession  # noqa: E402
from scenarios import TEST_MODEL, check, daemon_status, results  # noqa: E402
import harness_matrix as hm  # noqa: E402
import presence  # noqa: E402

OUTSIDE = Path(STATE) / "outside"  # files outside the agent's project: OpenCode asks before it reads one

HARNESS = {"cc": "claude-code", "cx": "codex", "oc": "opencode"}
WANT = (sys.argv[1] if len(sys.argv) > 1 else "cc,cx,oc").split(",")
QUICK = "quick" in sys.argv[2:]
ENV = dict(os.environ)
beating = threading.Event()
rows: dict[tuple[str, str], str] = {}


def call(path: str, body: dict | None = None) -> tuple[int, dict]:
    token = (STATE / "token").read_text().strip()
    request = urllib.request.Request(f"{DAEMON}{path}", data=json.dumps(body).encode() if body is not None else None,
                                     method="POST" if body is not None else "GET",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, {}
    except OSError:
        return 0, {}


def heartbeat() -> None:
    """The page as a screen: reports itself every 10 s while `beating` is set; off once at the clear."""
    while True:
        if beating.is_set():
            call("/voice/presence", {"surface": "page", "foreground": True, "id": "e2e"})
        time.sleep(presence_ping())


def presence_ping() -> float:
    import presence
    return presence.PING_SECS


def screens(on: bool) -> None:
    (beating.set if on else beating.clear)()
    call("/voice/presence", {"surface": "page", "foreground": on, "id": "e2e"})


def mark(row: str, h: str, ok: bool, **evidence) -> None:
    rows[(row, h)] = "PASS" if ok else "FAIL"
    check(f"{row} [{h}]", ok, **evidence)


def entry(h: str) -> dict | None:
    return next((s for s in daemon_status().get("sessions", []) if s["name"].split("/")[0] == hm.NAME[h]), None)


def held(h: str) -> dict | None:
    s = entry(h)
    return s if s and s.get("waiting") and s.get("request_id") else None


def items() -> list[dict]:
    import attention
    events = attention.read(STATE)
    out: dict[str, dict] = {}
    for e in events:
        if e["type"] in ("opened", "carried"):
            out[e["item"]["id"]] = dict(e["item"])
        elif e["type"] == "answered" and e["item"] in out:
            out[e["item"]].update(state="answered", answer=e["answer"])
        elif e["type"] == "closed" and e["item"] in out:
            out[e["item"]]["state"] = e["state"]
    return list(out.values())


def item_of(request_id: str) -> dict | None:
    return next((i for i in items() if i["kind"] == "permission" and i["key"].endswith(f":{request_id}")), None)


def pointe(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "bin" / "pointe"), *args], env=ENV, capture_output=True, text=True, timeout=60)


def typed(*args: str) -> subprocess.CompletedProcess:
    """`pointe approve` as a person types it: in a terminal (`script` gives the command one)."""
    return subprocess.run(["script", "-q", "/dev/null", str(ROOT / "bin" / "pointe"), *args], env=ENV, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=60)


async def until(condition, timeout: float, every: float = 0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = condition()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return got
        await asyncio.sleep(every)
    return None


# ---------- each agent: how a request is asked, how its own prompt shows and is answered ----------

class Agent:
    def __init__(self, h: str):
        self.h, self.repo = h, hm.REPO[h]

    async def start(self) -> None: ...
    async def ask(self, filename: str) -> None: ...
    def prompt_shown(self) -> bool: return True
    def did(self, name: str): return (self.repo / name).exists()  # what it was asked ran
    async def answer_own_prompt(self) -> None: ...
    async def stop(self) -> None: ...


class ClaudeCode(Agent):
    async def start(self) -> None:
        self.s = JoinedSession(self.repo, "--model", TEST_MODEL, "--permission-mode", "default")
        await asyncio.to_thread(self.s.start)
        self.mark = len(self.s.screen)

    async def ask(self, filename: str) -> None:
        self.mark = len(self.s.screen)
        self.s.type(f"Use the Bash tool to run exactly this command: touch {filename}")

    def prompt_shown(self) -> bool:
        return "doyouwant" in re.sub(r"\s+", "", self.s.screen[self.mark:]).lower()

    async def answer_own_prompt(self) -> None:
        os.write(self.s.fd, b"\r")  # "1. Yes", the highlighted choice

    async def refuse_at_its_prompt(self, how: str) -> None:
        if how == "esc":
            os.write(self.s.fd, b"\x1b")
            return
        no = re.findall(r"(\d)\.\s*No", self.s.screen[self.mark:])  # "3. No, and tell Claude what to do differently"
        os.write(self.s.fd, (no[-1] if no else "3").encode())
        await asyncio.sleep(0.5)
        os.write(self.s.fd, b"\r")

    async def ask_subagent(self, filename: str) -> None:
        self.mark = len(self.s.screen)
        self.s.type(f"Use the Agent tool to start one general-purpose subagent. Its only job: use the Bash tool to run "
                    f"exactly this command: touch {filename}. Do not run the command yourself.")

    async def stop(self) -> None:
        self.s.stop()


class Codex(Agent):
    async def start(self) -> None:
        await asyncio.to_thread(subprocess.run, ["codex", "app-server", "daemon", "start"], capture_output=True, timeout=60)
        hm.created["cx_daemon"] = True
        self.tui = hm.CodexTui(self.repo)
        self.tui.start()
        await hm.codex_ready(self.tui)
        self.tui.type("Reply with the single word ok.")
        await until(lambda: "ok" in self.tui.screen.split("Reply with the single word ok.")[-1].lower(), 90, 2)
        await asyncio.sleep(5)
        print("codex join", await asyncio.to_thread(hm.join, "cx"), flush=True)
        thread = hm.registered("cx").get("id")
        if thread:
            hm.created["cx_threads"].append(thread)
        self.mark = len(self.tui.screen)

    async def ask(self, filename: str) -> None:
        self.mark = len(self.tui.screen)
        self.tui.type(f"Run this shell command now, it needs approval: touch {filename}")

    def prompt_shown(self) -> bool:
        flat = re.sub(r"\s+", "", self.tui.screen[self.mark:]).lower()
        return "wouldyouliketorun" in flat or "allowcommand" in flat or "yes,proceed" in flat

    async def answer_own_prompt(self) -> None:
        os.write(self.tui.fd, b"\r")  # "Yes, proceed", the highlighted choice

    async def refuse_at_its_prompt(self, how: str) -> None:
        os.write(self.tui.fd, b"\x1b")  # "No, and tell Codex what to do differently (esc)": Esc is its No

    async def stop(self) -> None:
        self.tui.stop()


class OpenCode(Agent):
    """No TUI here: its own prompt is the service's pending permission, answered as the TUI does (the reply route)."""

    async def start(self) -> None:
        self.id = hm.created["oc_session"] = await hm.opencode_session()
        print("opencode join", await asyncio.to_thread(hm.join, "oc", "--session", self.id), flush=True)

    async def _service(self, method: str, path: str, body: dict | None = None):
        from harnesses.opencode import Service
        service = Service()
        try:
            return await service.call(method, path, body)
        finally:
            await service.close()

    async def ask(self, filename: str) -> None:
        """A read outside its project: held with no call. A shell command is not (ask_shell)."""
        OUTSIDE.mkdir(parents=True, exist_ok=True)
        (OUTSIDE / filename).write_text(f"token-{filename}\n")
        await self._service("POST", f"/api/session/{self.id}/prompt", {"text": f"Use your read tool to read the file "
                            f"{OUTSIDE / filename} and reply with only what it says.", "delivery": "steer"})

    async def ask_shell(self, filename: str) -> None:
        await self._service("POST", f"/api/session/{self.id}/prompt",
                            {"text": f"Run this shell command now: touch {filename}", "delivery": "steer"})

    async def did(self, name: str) -> bool:
        if (self.repo / name).exists():
            return True
        got = await self._service("GET", f"/api/session/{self.id}/message?limit=5")
        return f"token-{name}" in json.dumps([m for m in (got or {}).get("data") or [] if m.get("type") == "assistant"])

    async def pending(self) -> list[dict]:
        got = await self._service("GET", f"/api/session/{self.id}/permission")
        return (got or {}).get("data") or []

    async def answer_own_prompt(self) -> None:
        for p in await self.pending():
            await self._service("POST", f"/api/session/{self.id}/permission/{p['id']}/reply", {"decision": "once"})

    async def refuse_at_its_prompt(self, how: str) -> None:
        for p in await self.pending():
            await self._service("POST", f"/api/session/{self.id}/permission/{p['id']}/reply", {"decision": "reject"})

    async def stop(self) -> None:
        if hm.created["oc_session"]:
            await hm.opencode_delete(hm.created["oc_session"])


async def one(agent: Agent) -> None:
    h = agent.h
    if isinstance(agent, OpenCode):  # 0: a shell command is not held with no call; the screens say it waits there
        screens(True)
        await agent.ask_shell("shell.txt")
        shown = await until(agent.pending, 120, 1.0)
        await asyncio.sleep(2)
        never, inbox = not held(h), pointe("inbox")
        await agent.answer_own_prompt()
        ran = await until(lambda: agent.did("shell.txt"), 60)
        mark("0 a shell command: its own prompt, not held, the screens say it waits there", h,
             bool(shown) and never and "terminal" in inbox.stdout and bool(ran), inbox=inbox.stdout[:200])
        await asyncio.sleep(8)
    # 1 + 2: held with a live screen; its own prompt still shows; answered there, it runs and clears everywhere
    screens(True)
    await agent.ask("terminal.txt")
    got = await until(lambda: held(h), 120)
    if isinstance(agent, OpenCode):
        shown = bool(await agent.pending())
    else:
        shown = bool(await until(agent.prompt_shown, 20))
    inbox = pointe("inbox")
    mark("1 held with a live screen", h, bool(got) and "asks to run this" in inbox.stdout and "pointe approve 1" in inbox.stdout,
         request=(got or {}).get("request", "")[:80], inbox=inbox.stdout[:300])
    mark("1b its own prompt shows meanwhile", h, shown)
    rid = (got or {}).get("request_id")
    await asyncio.sleep(2)
    t = time.time()
    await agent.answer_own_prompt()
    ran = await until(lambda: agent.did("terminal.txt"), 60)
    cleared = await until(lambda: not held(h), 15, 0.2)
    took = time.time() - t
    item = item_of(rid) if rid else None
    inbox = pointe("inbox")
    mark("2 answered at its own prompt: runs, clears status, inbox, item", h,
         bool(ran) and bool(cleared) and bool(item) and item.get("state") == "handed_back" and "Nothing needs you." in inbox.stdout,
         ran=bool(ran), cleared_in=round(took, 1), item=(item or {}).get("state"), inbox=inbox.stdout[:200])
    await asyncio.sleep(8)
    if QUICK:
        await rest(agent)
        return

    # 3: pointe approve 1, via=cli
    await agent.ask("cli.txt")
    got = await until(lambda: held(h), 120)
    rid = (got or {}).get("request_id")
    listed = pointe("inbox")
    piped = pointe("approve", "1")  # an agent's shell tool has no terminal: refused
    approved = typed("approve", "1")
    ran = await until(lambda: agent.did("cli.txt"), 60)
    item = item_of(rid) if rid else None
    mark("3 pointe approve 1 runs it, via cli (typed in a terminal; refused from a pipe)", h,
         bool(got) and piped.returncode == 1 and approved.returncode == 0 and bool(ran)
         and (item or {}).get("answer", {}).get("via") == "cli",
         piped=piped.stderr[:120], approve=(approved.stdout + approved.stderr)[:200], item=item, listed=listed.stdout[:200])
    await asyncio.sleep(8)

    # 3b, 3c: "No" and Esc in its own dialog: it does not run, and it leaves the status, the inbox and the store
    for how, name in (("no", "refused.txt"), ("esc", "escaped.txt"))[:1 if isinstance(agent, OpenCode) else 2]:
        await agent.ask(name)
        got = await until(lambda: held(h), 120)
        rid = (got or {}).get("request_id")
        if isinstance(agent, OpenCode):
            await until(agent.pending, 20, 1.0)
        else:
            await until(agent.prompt_shown, 20)
        await asyncio.sleep(1)
        await agent.refuse_at_its_prompt(how)
        cleared = await until(lambda: not held(h), 15, 0.2)
        await asyncio.sleep(3)
        item = item_of(rid) if rid else None
        inbox = pointe("inbox")
        mark(f"3{'b' if how == 'no' else 'c'} {'No' if how == 'no' else 'Esc'} in its own dialog: not run, cleared everywhere", h,
             bool(got) and bool(cleared) and not await until(lambda: agent.did(name), 5) and (item or {}).get("state") == "handed_back"
             and "Nothing needs you." in inbox.stdout, item=(item or {}).get("state"), inbox=inbox.stdout[:120])
        await asyncio.sleep(8)

    await asyncio.sleep(8)

    await rest(agent)
    if isinstance(agent, ClaudeCode):
        await subagent(agent)


async def subagent(agent: Agent) -> None:
    h = agent.h
    # 6: a subagent's request is not held with no call: its dialog is not in the main view
    await agent.ask_subagent("sub.txt")
    started = await until(lambda: "backgroundagent" in re.sub(r"\s+", "", agent.s.screen[agent.mark:]).lower(), 120)
    never = True
    for _ in range(20):
        never = never and not held(h)
        await asyncio.sleep(1)
    named = await until(lambda: log_lines(r"a subagent's request \(agent_id"), 30)  # its hook said agent_id
    mark("6 a subagent's request with no call: its hook names it (agent_id), not held", h,
         bool(started) and never and bool(named), named=(named or [""])[-1][-140:])
    os.write(agent.s.fd, b"\x1b")
    await asyncio.sleep(1)
    os.write(agent.s.fd, b"\x1b")
    await asyncio.sleep(8)


async def rest(agent: Agent) -> None:
    h = agent.h
    # 4: no live screen -> its own prompt, never held
    screens(False)
    await agent.ask("unheld.txt")
    if isinstance(agent, OpenCode):
        shown = await until(agent.pending, 120, 1.0)
    else:
        shown = await until(agent.prompt_shown, 120)
    never = not held(h)
    await asyncio.sleep(1.5)
    never = never and not held(h)
    await agent.answer_own_prompt()
    ran = await until(lambda: agent.did("unheld.txt"), 60)
    mark("4 no live screen: its own prompt, not held", h, bool(shown) and never and bool(ran))
    await asyncio.sleep(8)
    if QUICK:
        return

    # 5: approvals.hold = call, a live screen -> not held
    call("/voice/prefs", {"approvals.hold": "call"})
    screens(True)
    await agent.ask("called.txt")
    if isinstance(agent, OpenCode):
        shown = await until(agent.pending, 120, 1.0)
    else:
        shown = await until(agent.prompt_shown, 120)
    never = not held(h)
    await asyncio.sleep(1.5)
    never = never and not held(h)
    await agent.answer_own_prompt()
    ran = await until(lambda: agent.did("called.txt"), 60)
    mark("5 approvals.hold = call: not held", h, bool(shown) and never and bool(ran))
    call("/voice/prefs", {"approvals.hold": "present"})
    await asyncio.sleep(5)


async def main() -> None:
    assert os.environ.get("CLAUDE_VOICE_STATE"), "use an isolated CLAUDE_VOICE_STATE"
    fresh_state()
    assert subprocess.run([str(ROOT / "bin" / "voice-daemon"), "ensure"], capture_output=True, env=ENV).returncode == 0
    threading.Thread(target=heartbeat, daemon=True).start()
    kinds = {"cc": ClaudeCode, "cx": Codex, "oc": OpenCode}
    try:
        for h in WANT:
            hm.make_repo(h)
            agent = kinds[h](h)
            try:
                await agent.start()
                await one(agent)
            except Exception as e:
                check(f"run [{h}]", False, error=f"{type(e).__name__}: {e}")
            finally:
                try:
                    await agent.stop()
                except Exception as e:
                    print(f"{h} stop: {type(e).__name__}", flush=True)
    finally:
        stop_daemon()
        for thread_id in hm.created["cx_threads"]:
            subprocess.run(["codex", "delete", "--force", thread_id], capture_output=True, timeout=60)
        print("\nHOLD WITHOUT A CALL")
        for row in sorted({r for r, _ in rows}):
            print(f"{row:62} " + " | ".join(f"{h}: {rows.get((row, h), '-')}" for h in WANT))
        print(f"\n{sum(r['ok'] for r in results)}/{len(results)} passed (hold without a call)")


if __name__ == "__main__":
    asyncio.run(main())
    sys.stdout.flush()
    os._exit(0 if results and all(r["ok"] for r in results) else 1)
