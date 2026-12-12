"""A Linux hub, end to end, through its page in headless Chrome (docs/linux.md, "What is tested on Linux"). CI's
`linux-hub` job runs it on Ubuntu 24.04 against the release install.sh just installed; it also runs from a checkout.

The hub is daemon.py from the given tree with fake vendors (hub.py): words come in as the ears' transcript, a rule
brain, a mouth that is a tone. Everything else is real: the page, its call over the WebSocket with Chrome's fake
microphone, the TLS listener, `pointe node join` and the node, bin/register-session, bin/voice-permission-hook, and the
agent harness against a stand-in OpenAI-compatible agent (tests/agent_fakes.py). Spoken words enter at the ears' final
transcript (hub.py), so drive mode, "yes for this session" and "talk to wren" are caught as they are on a real call. Each step is checked three ways where
it can be: what the page shows, what /voice/status says, and what the hub's log says.

    uv run --locked --group test-tools python -I tests/e2e/linux_hub/driver.py [--tree DIR] [--python EXE] [--out DIR]

--tree: the Pointe to run (default: this checkout). --python: the Python with its dependencies (default: this one).
--out: where the logs and a screenshot of each step go (default: a temporary folder). Prints one PASS line per check;
exits 1 at the first FAIL, after writing the logs. Ports are chosen free (never 7860 or 7443); state is throwaway.
"""

import argparse
import asyncio
import base64
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path[0:0] = [str(CHECKOUT / "tests")]
from agent_fakes import TOKEN as AGENT_TOKEN, FakeOpenAI, serve  # noqa: E402
from fleet import StandIn, free_port  # noqa: E402
from page_rig import Browser  # noqa: E402

LIVE_PORTS = {7860, 7443}


class Failed(Exception):
    pass


class Run:
    def __init__(self, tree: Path, python: str, out: Path):
        self.tree, self.python, self.out = tree, python, out
        self.root = Path(tempfile.mkdtemp(prefix="pointe-hub-e2e-", dir="/tmp"))
        self.sockets = Path(tempfile.mkdtemp(prefix="phe-", dir="/tmp"))  # a unix socket's path fits about 100 bytes
        self.hub_state, self.node_state = self.root / "hub", self.root / "node"
        self.home, self.bin, self.work = self.root / "home", self.root / "bin", self.root / "work"
        for d in (self.hub_state, self.node_state, self.home, self.bin, self.work):
            d.mkdir(mode=0o700, parents=True)
        for tool in ("security", "secret-tool"):  # no Keychain and no keyring: both find nothing
            (self.bin / tool).write_text("#!/bin/sh\nexit 44\n")
            (self.bin / tool).chmod(0o755)
        self.port, self.tls_port, self.node_port = free_port(), free_port(), free_port()
        assert not {self.port, self.tls_port, self.node_port} & LIVE_PORTS
        self.token = secrets.token_hex(24)
        (self.hub_state / "token").write_text(self.token)
        (self.hub_state / "first-hello").write_text("")
        (self.hub_state / "config.json").write_text(json.dumps({"machine": "linuxhub", "owner": "Noa"}))
        self.hub: subprocess.Popen | None = None
        self.page = None
        self.sleepers: list[subprocess.Popen] = []
        self.sessions: list[StandIn] = []
        self.steps = 0

    # ---------- processes ----------

    def env(self, state: Path, port: int, **more) -> dict:
        uv_cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip()
        return {"HOME": str(self.home), "PATH": f"{self.bin}:{Path(self.python).parent}:{os.environ['PATH']}",
                "CLAUDE_VOICE_STATE": str(state), "CLAUDE_VOICE_DAEMON_PORT": str(port),
                "CLAUDE_VOICE_SKIP_KEY_CHECK": "1", "ORT_DISABLE_TELEMETRY": "1", "LANG": "C.UTF-8",
                "POINTE_LINK_DIR": str(state / "link"), "POINTE_SYSTEM_APPLICATIONS": str(state / "Applications"),
                **({"UV_CACHE_DIR": uv_cache} if uv_cache else {}),
                **({"TMPDIR": os.environ["TMPDIR"]} if "TMPDIR" in os.environ else {}), **more}

    def hub_env(self) -> dict:
        return self.env(self.hub_state, self.port, CLAUDE_VOICE_TLS_PORT=str(self.tls_port),
                        GOOGLE_API_KEY="synthetic-e2e-not-a-key", POINTE_E2E_AGENT_TOKEN=AGENT_TOKEN)

    def start_hub(self) -> None:
        listen = subprocess.run([self.python, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pointe import pair; "
                                 "pair.setup('127.0.0.1', '127.0.0.1')", str(self.tree)],
                                env=self.hub_env(), capture_output=True, text=True, timeout=120)
        self.check(listen.returncode == 0, "the hub's TLS listener is set up on 127.0.0.1", listen.stderr[-1500:])
        log = (self.root / "hub.log").open("a")
        self.hub = subprocess.Popen([self.python, "-I", str(Path(__file__).with_name("hub.py")), str(self.tree), str(self.port)],
                                    env=self.hub_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        (self.hub_state / "daemon.pid").write_text(str(self.hub.pid))  # what bin/voice-ours checks the port against

    def stop(self) -> None:
        if self.hub is not None and self.hub.poll() is None:
            self.hub.terminate()
            try:
                self.hub.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.hub.kill()
        subprocess.run([str(self.tree / "bin" / "voice-node"), "stop"], env=self.env(self.node_state, self.node_port),
                       capture_output=True, timeout=30)
        for p in self.sleepers:
            p.kill()
        for s in self.sessions:
            s.close()
        shutil.rmtree(self.sockets, ignore_errors=True)

    # ---------- the hub's API and log ----------

    def call(self, path: str, body: dict | None = None, port: int | None = None, token: str | None = None):
        request = urllib.request.Request(f"http://127.0.0.1:{port or self.port}{path}",
                                         method="POST" if body is not None else "GET",
                                         data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Authorization": f"Bearer {token or self.token}",
                                                  "content-type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                text = reply.read().decode()
                return reply.status, json.loads(text) if text.strip().startswith(("{", "[")) else text
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")

    def status(self) -> dict:
        code, body = self.call("/voice/status")
        if code != 200:
            raise Failed(f"/voice/status answered {code}: {str(body)[:300]}")
        return body

    def log(self) -> str:
        return (self.root / "hub.log").read_text(errors="replace")

    def said_rows(self) -> list[dict]:
        """The lines the voice was given to say, in order: not the warm-ups phrases.py makes ahead and never plays."""
        path = self.hub_state / "said.jsonl"
        return spoken([json.loads(line) for line in path.read_text().splitlines()] if path.exists() else [])

    def said(self) -> list[str]:
        return [row["text"] for row in self.said_rows()]

    async def heard(self, text: str) -> None:
        """Words as the ears hear them, once the voice has been quiet for a moment, as a person answers."""
        code, body = self.call("/e2e/heard", {"text": text})
        self.check(code == 200 and body.get("ok"), f"the hub hears {text!r}", str(body))

    # ---------- waiting and checking ----------

    async def until(self, what: str, probe, timeout: float = 30.0, every: float = 0.2):
        end, last = time.monotonic() + timeout, None
        while time.monotonic() < end:
            try:
                last = probe()
                if asyncio.iscoroutine(last):
                    last = await last
                if last:
                    return last
            except (OSError, ValueError, KeyError, StopIteration, Failed) as e:
                last = e
            if self.hub is not None and self.hub.poll() is not None:
                raise Failed(f"the hub exited ({self.hub.returncode}) while waiting for: {what}")
            await asyncio.sleep(every)
        raise Failed(f"timed out after {timeout:.0f} s: {what} (last: {str(last)[:400]})")

    def check(self, ok, what: str, detail: str = "") -> None:
        if not ok:
            raise Failed(f"{what}{': ' + detail if detail else ''}")
        print(f"PASS {what}", flush=True)

    async def shot(self, name: str) -> None:
        if self.page is None:
            return
        self.steps += 1
        try:
            png = (await self.page.cdp("Page.captureScreenshot", {"format": "png"}))["data"]
            (self.out / f"{self.steps:02d}-{name}.png").write_bytes(base64.b64decode(png))
        except Exception as e:  # a screenshot is evidence, never the check
            print(f"(no screenshot {name}: {e})")

    # ---------- the page ----------

    async def js(self, expression: str):
        return await self.page.eval(expression)

    async def page_has(self, what: str, expression: str, timeout: float = 20.0):
        return await self.until(f"the page: {what}", lambda: self.js(expression), timeout)

    async def click(self, selector: str) -> None:
        done = await self.js(f"(() => {{ const b = document.querySelector({json.dumps(selector)}); if (!b) return false; "
                             f"b.scrollIntoView({{block: 'center'}}); b.click(); return true; }})()")
        self.check(done, f"the page has {selector} to click")

    async def type_in(self, selector: str, text: str) -> None:
        await self.js(f"(() => {{ const t = document.querySelector({json.dumps(selector)}); t.focus(); "
                      f"t.value = {json.dumps(text)}; t.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")


# ---------- the flows ----------

async def hub_and_page(run: Run, browser: Browser) -> None:
    run.start_hub()
    await run.until("the hub answers /voice/health", lambda: run.call("/voice/health")[0] == 200, timeout=180)
    print("PASS the hub starts on Linux with fake vendors and answers /voice/health", flush=True)
    key = (run.hub_state / "page_key").read_text().strip()
    run.page = await browser.open(f"http://localhost:{run.port}/voice?key={key}")
    await run.shot("page")
    run.check(await run.js("document.getElementById('list') !== null"), "the hub's page opens in headless Chrome")


async def labs_from_the_terminal(run: Run) -> None:
    """Settings, Labs from a terminal (pointe/labs.py), for a hub with no screen of its own. This hub had a call before
    (first-hello), so all three start on; `pointe labs off` and `on` move one, and the page follows."""
    on = {"meeting": True, "people": True, "challenge": True}
    run.check(run.status().get("labs") == on, "a hub that had a call keeps meeting mode, people and challenge on",
              str(run.status().get("labs")))
    pointe = [str(run.tree / "bin" / "pointe"), "labs"]

    async def cli(*args):
        return await asyncio.to_thread(subprocess.run, [*pointe, *args], env=run.hub_env(), capture_output=True,
                                       text=True, timeout=300)
    listed = await cli()
    run.check(listed.returncode == 0 and "meeting    on   Meeting mode" in listed.stdout, "`pointe labs` lists them",
              (listed.stdout + listed.stderr)[-1500:])
    off = await cli("off", "meeting")
    run.check(off.returncode == 0 and "Meeting mode is off." in off.stdout, "`pointe labs off meeting` turns it off",
              (off.stdout + off.stderr)[-1500:])
    await run.until("the status has meeting mode off", lambda: (run.status().get("labs") or {}).get("meeting") is False)
    await run.page_has("the page hides meeting mode", "document.body.classList.contains('nolab-meeting')")
    back = await cli("on", "meeting")
    run.check(back.returncode == 0 and "Meeting mode is on." in back.stdout, "`pointe labs on meeting` turns it on",
              (back.stdout + back.stderr)[-1500:])
    await run.until("the status has meeting mode on", lambda: (run.status().get("labs") or {}).get("meeting") is True)
    await run.page_has("the page shows meeting mode again", "!document.body.classList.contains('nolab-meeting')")
    print("PASS Labs: `pointe labs off meeting` and `on meeting` move the setting, and the page follows", flush=True)


async def connect(run: Run) -> None:
    await run.click("#connectbtn")
    await run.until("/voice/status says a call is up", lambda: run.status().get("connected"))
    await run.page_has("the call is live", "call.state === 'live'")
    await run.until("the hub's log has the call", lambda: "client connected" in run.log())
    await run.shot("call")
    print("PASS a call from the page: live on the page, connected in the status, in the hub's log", flush=True)


async def pair_node(run: Run) -> None:
    await run.click("#mach-invitebtn")
    line = await run.page_has("an invite line for a machine", "(document.getElementById('mach-link').textContent || '')"
                              ".match(/pointe:\\/\\/hub\\?[\\w:\\/?=&.%+-]+/)?.[0] || ''")
    await run.shot("invite")
    node_env = run.env(run.node_state, run.node_port)
    joined = await asyncio.to_thread(subprocess.run, [str(run.tree / "bin" / "pointe"), "node", "join", line, "--name", "devbox"],
                                     env=node_env, capture_output=True, text=True, timeout=600)
    run.check(joined.returncode == 0 and "Paired with linuxhub as devbox" in joined.stdout,
              "`pointe node join` with the page's line pairs devbox with the hub", (joined.stdout + joined.stderr)[-1500:])
    devbox = lambda: next((m for m in run.status().get("machines", []) if m.get("name") == "devbox"), None)  # noqa: E731
    await run.until("the status has devbox online", lambda: (devbox() or {}).get("online"), timeout=60)
    await run.page_has("devbox in the machines list", "document.getElementById('mach-list').innerText.includes('devbox')")
    await run.until("the hub's log has the node", lambda: "devbox" in run.log())
    await run.shot("node")
    print("PASS devbox is online: in the page's machines, the status and the hub's log", flush=True)


def join_session(run: Run, name: str, state: Path, port: int) -> StandIn:
    """A stand-in Claude Code session (an inbox socket and a transcript) that joins with the real bin/register-session."""
    session = StandIn(run.work / name, run.sockets, f"{secrets.token_hex(4)}-0000-4000-8000-{secrets.token_hex(6)}", name)
    run.sessions.append(session)
    sleeper = subprocess.Popen(["sleep", "86400"])
    run.sleepers.append(sleeper)
    config = run.work / f"{name}-claude"
    (config / "projects" / "p").mkdir(parents=True)
    session.transcript = config / "projects" / "p" / f"{session.id}.jsonl"
    # A turn as Claude Code writes it, with its mode: with none, Pointe cannot tell the mode and asks for a receipt
    session.transcript.write_text(json.dumps({"type": "user", "message": {"content": "hi"}, "permissionMode": "default"}) + "\n")
    joined = subprocess.run([str(run.tree / "bin" / "register-session"), "--name", name], cwd=session.cwd, stdin=subprocess.DEVNULL,
                            env={**run.env(state, port), "CLAUDE_CODE_SESSION_ID": session.id, "CLAUDE_PID": str(sleeper.pid),
                                 "CLAUDE_CONFIG_DIR": str(config), "CLAUDE_CODE_MESSAGING_SOCKET": str(session.socket),
                                 "CLAUDE_CODE_MESSAGING_TOKEN": session.token},
                            capture_output=True, text=True, timeout=60)
    run.check(joined.returncode == 0, f"bin/register-session joins {name}", (joined.stdout + joined.stderr)[-800:])
    return session


async def sessions_join(run: Run) -> dict[str, StandIn]:
    shop = join_session(run, "shop", run.hub_state, run.port)
    docs = join_session(run, "docs", run.node_state, run.node_port)
    names = lambda: {s["name"]: s for s in run.status()["sessions"]}  # noqa: E731
    await run.until("the status has shop on the hub and docs on devbox",
                    lambda: {"shop", "docs"} <= set(names()) and names()["docs"].get("machine") == "devbox")
    await run.page_has("shop and docs in the sessions list", "['shop', 'docs'].every(n => document.getElementById('list').innerText.includes(n))")
    await run.until("the hub's log has both joining", lambda: "shop" in run.log() and "docs" in run.log())
    await run.shot("sessions")
    print("PASS a fake Claude Code session joins the hub, and one joins through devbox", flush=True)
    return {"shop": shop, "docs": docs}


async def send(run: Run, sessions: dict[str, StandIn]) -> None:
    for name, words in (("shop", "run the unit tests"), ("docs", "update the readme")):
        await run.type_in("#typed", f"tell {name} to {words}")
        await run.click("#typed-send")
        got = await run.until(f"{name}'s inbox gets the words",
                              lambda: next((r for r in sessions[name].requests() if words in r.lower()), None))
        run.check(words in got.lower(), f"a typed send reaches {name}{' through devbox' if name == 'docs' else ''}: {got[:120]!r}")
        await run.page_has(f"the typed line to {name} on the page",
                           f"document.getElementById('talk').innerText.includes('tell {name} to {words}')")
    await run.until("the hub's log has the sends", lambda: "-> shop: 'Run the unit tests.'" in run.log()
                    and "-> docs: 'Update the readme.'" in run.log())
    await run.shot("sent")
    print("PASS sends: in each session's inbox, on the page, in the hub's log", flush=True)

    done = "The unit tests pass: 42 passed in 3.1 seconds."
    finish_turn(sessions["shop"], done)
    await run.until("the hub's log has shop's report", lambda: "feed +respond" in run.log() and "42 passed" in run.log())
    await run.until("the voice says shop's report", lambda: any("42 passed" in s for s in run.said()))
    await run.page_has("shop's report on the page", "document.getElementById('talk').innerText.includes('42 passed')")
    await run.shot("report")
    print("PASS a finished turn comes back: in the hub's log, said by the voice, on the page", flush=True)


def finish_turn(session: StandIn, text: str) -> None:
    """The session ends its turn with this message, as Claude Code writes it to the transcript."""
    line = {"type": "assistant", "uuid": secrets.token_hex(8), "sessionId": session.id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
            "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}
    with session.transcript.open("a") as f:
        f.write(json.dumps(line) + "\n")


def hook(run: Run, session: StandIn, command: str):
    """The real bin/voice-permission-hook, as Claude Code runs it for a Bash request: it waits for the answer."""
    payload = json.dumps({"session_id": session.id, "hook_event_name": "PermissionRequest", "tool_name": "Bash",
                          "tool_input": {"command": command, "description": "Run the tests"}})
    return asyncio.create_task(asyncio.to_thread(
        subprocess.run, [str(run.tree / "bin" / "voice-permission-hook")], input=payload, capture_output=True, text=True,
        timeout=300, env=run.env(run.hub_state, run.port)))


def decision(done: subprocess.CompletedProcess) -> str:
    try:
        return json.loads(done.stdout)["hookSpecificOutput"]["decision"]["behavior"]
    except (ValueError, KeyError, TypeError):
        return f"(no decision: {done.stdout[-200:]!r} {done.stderr[-300:]!r})"


def exact(command: str) -> str:
    """A Bash request as the status sends it and a scope holds it: the tool, then its input (the description is not what
    runs, so it is not there). The card shows the tool on its own line and the command alone, as the inbox does."""
    return "Bash\n" + json.dumps({"command": command})


CARD = "document.querySelector('.ask:not(.done) .need.exact')"
CARD_TOOL = "document.querySelector('.ask:not(.done) .need.tool')"
APPROVE = "document.querySelector('.ask:not(.done) .answer button.allow')"
DENY = APPROVE.replace("allow", "deny")
SCOPED = "document.querySelector('.ask.scoped')"


STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(\.\d+)")


def spoken(rows: list[dict]) -> list[dict]:
    """A warm-up goes through the mouth with no sound after it: counted as speech, it kept the voice "about to speak"
    for ever, and the wait for quiet after "talk to wren" (which warms "Sent to wren.") timed out."""
    return [row for row in rows if not row.get("warm")]


def quiet_now(log: str, said_at: list[float]) -> bool:
    """The voice is quiet now: its last event in the hub's log is a stop, and that stop came after the mouth was last
    given a line. The log is behind the mouth: a line is handed to the mouth (said.jsonl) a few milliseconds before
    "Bot started speaking" is written, so "the last stop is after the last start" alone took a read-out that had just
    begun for silence, and the test's yes then landed over it (CI, d022011c)."""
    last = None
    for line in log.splitlines():
        if "Bot started speaking" in line or "Bot stopped speaking" in line:
            last = line
    if last is None:
        return not said_at
    if "Bot started speaking" in last or not (m := STAMP.match(last)):
        return False
    stopped = time.mktime(time.strptime(m[1], "%Y-%m-%d %H:%M:%S")) + float(m[2])
    return not said_at or stopped >= max(said_at)


async def voice_quiet(run: Run, what: str = "the voice is quiet", hold: float = 1.5) -> None:
    """Quiet, and still quiet `hold` seconds later with no new line for the mouth: when a person answers. A yes begun
    over the voice approves nothing (daemon.YES_AFTER_BOT_SECS)."""
    for _ in range(10):
        await run.until(what, lambda: quiet_now(run.log(), [r["at"] for r in run.said_rows()]))
        mark = (len(run.said_rows()), run.log().count("Bot started speaking"))
        await asyncio.sleep(hold)
        if quiet_now(run.log(), [r["at"] for r in run.said_rows()]) \
                and mark == (len(run.said_rows()), run.log().count("Bot started speaking")):
            return
    raise Failed(f"{what}: the voice kept starting again")


async def read_out_done(run: Run, command: str) -> None:
    """The mouth was given the request's read-out, and the voice has since gone quiet."""
    await run.until(f"the voice reads out {command!r}", lambda: any(command in s for s in run.said()))
    await voice_quiet(run, "the voice is quiet after the read-out")


async def answered(run: Run, task, since: int) -> subprocess.CompletedProcess:
    """The hook's answer after spoken words. If the daemon heard them over its own voice it asks again, rightly: that is
    the test speaking too early, said at once instead of a wait for the hold window to end."""
    end = time.monotonic() + 60
    while not task.done():
        if early := [s for s in run.said()[since:] if s.startswith("I need the yes after I finish")]:
            raise Failed(f"the test spoke over the voice, and the daemon asked again: {early[0]!r}")
        if time.monotonic() > end:
            raise Failed("no answer reached the hook 60 s after the spoken words")
        await asyncio.sleep(0.2)
    return task.result()


async def approvals(run: Run, shop: StandIn) -> None:
    command = "npm test -- --runInBand"
    task = hook(run, shop, command)
    card = await run.page_has("the request's card", f"{CARD}?.textContent || ''")
    tool = await run.page_has("the request's tool", f"{CARD_TOOL}?.textContent || ''")
    run.check(card == command and tool == "Tool: Bash", "the card shows the request word for word", repr((tool, card)))
    await run.until("the status has shop's request, word for word", lambda: any(
        s["name"] == "shop" and s.get("waiting") and s.get("request") == exact(command) for s in run.status()["sessions"]))
    await run.shot("card")
    await run.page_has("Approve is armed", f"{APPROVE} && !{APPROVE}.disabled")
    await run.click(".ask:not(.done) .answer button.allow")
    done = await task
    run.check(decision(done) == "allow", "Approve on the page answers the hook: allow", decision(done))
    await run.page_has("the card is gone", f"!{CARD}")
    await run.until("the hub's log has the tap", lambda: "approve" in run.log().lower() and "tap" in run.log().lower())
    print("PASS an approval by a tap: the hook allows, the card goes, the log has it", flush=True)

    command = "pytest -q tests/test_cart.py"
    task = hook(run, shop, command)
    await run.page_has("the second request's card", f"({CARD}?.textContent || '') === {json.dumps(command)}")
    await read_out_done(run, "pytest")
    since = len(run.said())
    await run.heard("yes for this session")
    done = await answered(run, task, since)
    run.check(decision(done) == "allow", "a spoken “yes for this session” allows the request", decision(done))
    await run.until("the voice says the scope", lambda: any("I'll approve the same again in this session" in s for s in run.said()))
    scoped = lambda: [v for s in run.status()["sessions"] if s["name"] == "shop" for v in s.get("approving_again") or []]  # noqa: E731
    first = await run.until("the status lists the scope", scoped)
    run.check(first[0]["request"] == exact(command) and first[0]["uses"] == 0, "the scope is the exact request, not used yet",
              json.dumps(first))
    await run.page_has("the scoped line, unused", f"{SCOPED} && {SCOPED}.innerText.includes('Approved again for this session · Not needed again yet') "
                       f"&& {SCOPED}.querySelector('.exact').textContent === {json.dumps(exact(command))}")
    await run.shot("scoped")
    print("PASS “yes for this session”: allowed, said, in the status and on the page", flush=True)

    done = await hook(run, shop, command)
    run.check(decision(done) == "allow", "the same request again is approved with no card", decision(done))
    await run.until("the voice says it approved it again", lambda: any(s.startswith("Approved again for shop: same command") for s in run.said()))
    await run.until("the status counts one use", lambda: scoped() and scoped()[0]["uses"] == 1)
    await run.page_has("the scoped line counts it", f"{SCOPED}?.innerText.includes('Approved again 1 times')")
    await run.until("the hub's log has the scoped yes", lambda: "scoped yes" in run.log())
    print("PASS the exact same request is approved again: said, counted in the status and on the page, logged", flush=True)

    await run.click(".ask.scoped .answer button.deny")
    await run.until("the status has no scope after Stop", lambda: not scoped())
    await run.page_has("the scoped line is gone", f"!{SCOPED}")
    task = hook(run, shop, command)
    await run.page_has("after Stop the same request is asked again", f"({CARD}?.textContent || '') === {json.dumps(command)}")
    await run.page_has("Deny takes a tap", f"{DENY} && !{DENY}.disabled")
    await run.click(".ask:not(.done) .answer button.deny")
    done = await task
    run.check(decision(done) == "deny", "Deny on the page answers the hook: deny", decision(done))
    await run.shot("stopped")
    print("PASS Stop on the page ends the scope: the same request is asked again, and Deny denies it", flush=True)


async def drive_mode(run: Run, shop: StandIn) -> None:
    """Drive mode by voice (docs/features/drive-mode.md): the card has no buttons, a yes approves only what is safe on
    the road, and "I've stopped" on the page ends it."""
    drive = lambda: run.status().get("drive") or {}  # noqa: E731
    await read_quiet(run)
    await run.heard("drive mode")
    await run.until("the status says drive mode is on", lambda: drive().get("on"))
    await run.page_has("the drive bar", "!document.getElementById('drivebar').hidden && document.body.classList.contains('driving')")

    task = hook(run, shop, "git status")
    await run.until("the status has the road-safe request", lambda: any(
        s["name"] == "shop" and s.get("request") == exact("git status") for s in run.status()["sessions"]))
    await run.js("__fresh()")
    hint = await run.page_has("a drive card", "document.querySelector('.ask.drive .need.big')?.textContent || ''")
    run.check(hint == "Say yes or no." and not await run.js("!!document.querySelector('.ask.drive button')"),
              "a road-safe request's drive card asks for a spoken answer and has no buttons", hint)
    await run.shot("drive-card")
    await read_out_done(run, "git status")
    since = len(run.said())
    await run.heard("yes")
    done = await answered(run, task, since)
    run.check(decision(done) == "allow", "in drive mode a spoken yes approves a road-safe request", decision(done))

    task = hook(run, shop, "rm -rf build")
    await run.until("the status has the risky request", lambda: any(
        s["name"] == "shop" and s.get("request") == exact("rm -rf build") for s in run.status()["sessions"]))
    await run.js("__fresh()")
    hint = await run.page_has("the drive card for a risky request", "document.querySelector('.ask.drive .need.big')?.textContent || ''")
    run.check(hint == "Not for the road: it waits until you stop. Say no to deny it.",
              "a request that is not road safe says it waits", hint)
    await read_out_done(run, "build")
    since = len(run.said())
    await run.heard("yes")
    await asyncio.sleep(3)
    early = [s for s in run.said()[since:] if s.startswith("I need the yes after I finish")]
    run.check(not task.done() and not early, "a spoken yes does not approve it on the road (and not for speaking early)",
              repr(early))
    await read_quiet(run)
    since = len(run.said())
    await run.heard("no")
    done = await answered(run, task, since)
    run.check(decision(done) == "deny", "a spoken no denies it", decision(done))

    await run.click("#drive-stop")
    await run.until("the status says drive mode is off", lambda: not drive().get("on"))
    await run.page_has("the drive bar is gone", "document.getElementById('drivebar').hidden")
    await run.until("the hub's log has drive mode", lambda: "drive" in run.log().lower())
    print("PASS drive mode: on by voice, cards without buttons, only a road-safe yes approves, off from the page", flush=True)


async def voice_only_lines(run: Run) -> None:
    """"Keep shop quiet" is a control that exists only by voice: the page and the status keep what it did."""
    lines = lambda: [line["line"] for line in run.status().get("voice_lines") or [] if line.get("kind") == "quiet"]  # noqa: E731
    await read_quiet(run)
    await run.heard("keep shop quiet")
    got = await run.until("the status has the quiet line", lines)
    run.check(got[-1].startswith("Keeping shop quiet: you asked."), "the status keeps what “keep shop quiet” did", got[-1])
    await run.page_has("the page shows it", "(document.getElementById('voiceline-quiet')?.textContent || '')"
                       ".startsWith('Keeping shop quiet: you asked.')")
    await read_quiet(run)
    await run.heard("stop keeping shop quiet")
    await run.page_has("the page shows the undo", "(document.getElementById('voiceline-quiet')?.textContent || '')"
                       ".startsWith('No longer keeping shop quiet')")
    await run.until("the hub's log has both", lambda: "fleet: shop kept quiet" in run.log()
                    and "fleet: shop no longer kept quiet" in run.log())
    await run.shot("voice-lines")
    print("PASS a voice-only control (keep shop quiet, and its undo) shows on the page and in the status", flush=True)


REPLY = ["Wren here. ", "Friday is clear after noon."]


async def agent_conversation(run: Run) -> None:
    """A stand-in agent behind an OpenAI-compatible endpoint, connected on the page, then a direct conversation by voice:
    the words reach her as said, and her words come back on the page and in the voice."""
    agent = FakeOpenAI()
    agent.pieces = list(REPLY)
    runner, url = await serve(agent.app())
    try:
        if not (run.status().get("agents_setting") or {}).get("on"):  # Settings, Agents: on by default since 0.11.2
            await run.click("#agents-on")
        await run.until("the status says agents are on (Settings, Agents)", lambda: (run.status().get("agents_setting") or {}).get("on"))
        await run.page_has("the agents section opens", "!document.getElementById('agents-body').hidden")
        await run.page_has("the Connect an agent form", "!!document.getElementById('agent-add') && "
                           "[...document.getElementById('agent-kind').options].some(o => o.value === 'openai')")
        await run.js("(() => { const k = document.getElementById('agent-kind'); k.value = 'openai'; "
                     "k.dispatchEvent(new Event('change', {bubbles: true})); })()")
        for field, value in (("#agent-name", "wren"), ("#agent-url", f"{url}/v1"), ("#agent-secret", AGENT_TOKEN),
                             ("#agent-id", "agent-model")):
            await run.type_in(field, value)
        await run.click("#agent-addbtn")
        done = await run.page_has("the agent is added", "document.getElementById('agents-done').textContent || "
                                  "document.getElementById('agents-err').textContent")
        run.check(done.startswith("wren is in your voice."), "Connect an agent on the page adds wren", done)
        await run.until("the status has wren", lambda: any(s["name"] == "wren" for s in run.status()["sessions"]))
        await run.page_has("wren in the sessions list", "document.getElementById('list').innerText.includes('wren')")
        await run.shot("agent")

        await read_quiet(run)
        await run.heard("talk to wren")
        direct = lambda: run.status().get("direct") or {}  # noqa: E731
        await run.until("the status has the conversation with wren", lambda: direct().get("name") == "wren")
        await run.page_has("the conversation panel for wren", "!document.getElementById('direct').hidden && "
                           "document.getElementById('direct-head').textContent.includes('wren')")
        await run.until("the hub's log has the entry", lambda: "direct: entering a conversation with wren" in run.log())
        await read_quiet(run)
        words = "is friday clear for the offsite"
        await run.heard(words)
        await run.until("wren gets the words", lambda: agent.bodies)
        sent = agent.bodies[-1]["messages"][-1]
        run.check(sent["role"] == "user" and sent["content"].strip().endswith(words),
                  "wren gets the words as they were said", json.dumps(sent)[:400])
        await run.page_has("her reply in the panel", "document.getElementById('direct-replies').innerText.includes("
                           "'Friday is clear after noon.')")
        await run.until("the voice says her words", lambda: any("Friday is clear after noon." in s for s in run.said()))
        await run.shot("direct")
        print("PASS a direct conversation with a stand-in agent: her words on the page and in the voice, the user's "
              "words to her as said", flush=True)

        await run.click("#direct-back")
        await run.until("the status has no conversation after Back", lambda: not run.status().get("direct"))
        await run.page_has("the panel is gone", "document.getElementById('direct').hidden")
        print("PASS Back on the page leaves the conversation", flush=True)
    finally:
        await runner.cleanup()


async def read_quiet(run: Run) -> None:
    await voice_quiet(run)


async def quick_settings(run: Run) -> None:
    quick = lambda: run.status()["quick"]  # noqa: E731
    before = quick()["length"]
    target = "brief" if before != "brief" else "detailed"
    await run.click("#qs-length")
    await run.click(f"#qs-opt-length-{target}")
    await run.until(f"the status says replies are {target}", lambda: quick()["length"] == target)
    await run.page_has(f"the length chip says {target}", f"document.querySelector('#qs-length .qv').textContent.toLowerCase() === '{target}'")
    if quick().get("speed_shown"):
        await run.click("#qs-speed")
        await run.click("#qs-opt-speed-1_1")
        await run.until("the status has this page's speed at 1.1", lambda: 1.1 in (quick().get("speeds") or {}).values())
        await run.page_has("the speed chip shows it", "document.querySelector('#qs-speed .qv').textContent.length > 0")
    changes = (run.hub_state / "settings-changes.log").read_text()
    run.check("replies.length app" in changes, "the settings change log names the change and where it came from", changes[-300:])
    await run.shot("quick")
    print(f"PASS quick settings from the page: replies {before} -> {target} in the status, the chip and the change log", flush=True)


async def hang_up(run: Run) -> None:
    await run.click("#connectbtn") if await run.js("!!document.getElementById('connectbtn') && "
                                                   "!document.getElementById('connectbtn').hidden") else await run.js("connectTap()")
    await run.until("the status says no call", lambda: not run.status().get("connected"))
    await run.page_has("the page is off the call", "call.state === 'off'")
    errors = [line for line in run.log().splitlines() if "Traceback" in line or "| ERROR " in line]
    run.check(not errors, "the hub's log has no error or traceback", "\n".join(errors[:5]))


async def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--tree", default=str(CHECKOUT))
    args.add_argument("--python", default=sys.executable)
    args.add_argument("--out", default="")
    a = args.parse_args()
    out = Path(a.out or tempfile.mkdtemp(prefix="pointe-hub-e2e-out-"))
    out.mkdir(parents=True, exist_ok=True)
    run = Run(Path(a.tree).resolve(), a.python, out)
    print(f"tree {run.tree}, state {run.root}, evidence {out}", flush=True)
    failed = None
    try:
        async with Browser() as browser:
            await hub_and_page(run, browser)
            await labs_from_the_terminal(run)
            await connect(run)
            await pair_node(run)
            sessions = await sessions_join(run)
            await send(run, sessions)
            await approvals(run, sessions["shop"])
            await drive_mode(run, sessions["shop"])
            await voice_only_lines(run)
            await agent_conversation(run)
            await quick_settings(run)
            await hang_up(run)
    except Failed as e:
        failed = str(e)
        print(f"FAIL {failed}", flush=True)
    finally:
        run.stop()
        shutil.copy(run.root / "hub.log", out / "hub.log") if (run.root / "hub.log").exists() else None
        for name in ("daemon.log", "node.log"):
            if (run.node_state / name).exists():
                shutil.copy(run.node_state / name, out / f"node-{name}")
        for name in ("said.jsonl", "brain.jsonl"):
            if (run.hub_state / name).exists():
                shutil.copy(run.hub_state / name, out / name)
    if failed:
        print(run.log()[-6000:] if (run.root / "hub.log").exists() else "(no hub log)")
        sys.exit(1)
    shutil.rmtree(run.root, ignore_errors=True)
    print("all checks passed", flush=True)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    asyncio.run(main())
