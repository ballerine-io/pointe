"""The page (ui.html) in a headless Chrome, against a stub Mac.

The stub plays the daemon over real HTTP: it serves ui.html as daemon.py does and answers /voice/status from a fixture
the test mutates. A POST changes the fixture the way the real route would (switch, mode, prefs.microphone, polish,
listen, dump), so the page sees its own request come back on the next poll. `delay` stalls every answer, as a Mac whose event
loop froze does. The browser is the one the e2e rig uses, driven over the DevTools protocol.

Used by tests/test_ui_perf.py (regressions) and tests/e2e/page_perf.py (the numbers).
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.append(str(Path(__file__).resolve().parent))
from pointe.guards import page_csp  # noqa: E402
from ports import free_port  # noqa: E402,F401  (the page tests take it from here)
# Where a Mac and GitHub's Ubuntu runner keep Chrome: the page's tests run in CI too (CONTRIBUTING.md, "How to test").
CHROME = next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome")
               if os.path.exists(c)), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def page_html() -> str:
    """ui.html with its includes, as daemon.py serves it."""
    return (
        (ROOT / "pointe" / "ui.html").read_text().replace("{{LOGO}}", (ROOT / "assets" / "logo.svg").read_text())
        .replace("{{DICTIONARY}}", (ROOT / "pointe" / "ui_dictionary.html").read_text())
        .replace("{{WHISPER}}", (ROOT / "pointe" / "ui_whisper.html").read_text())
        .replace("{{VOICE_INVITE}}", (ROOT / "pointe" / "ui_voice_invite.html").read_text())
        .replace("{{MUTE}}", (ROOT / "pointe" / "ui_mute.html").read_text())
        .replace("{{SKIP}}", (ROOT / "pointe" / "ui_skip.html").read_text())
        .replace("{{THINKING}}", (ROOT / "pointe" / "ui_thinking.html").read_text())
        .replace("{{APPROVALS}}", (ROOT / "pointe" / "ui_approvals.html").read_text())
        .replace("{{ADDRESSED}}", (ROOT / "pointe" / "ui_addressed.html").read_text())
        .replace("{{TONES}}", (ROOT / "pointe" / "ui_tones.html").read_text())
        .replace("{{VOICES}}", (ROOT / "pointe" / "ui_voices.html").read_text())
        .replace("{{PHONE_LINK}}", (ROOT / "pointe" / "ui_phone_link.html").read_text())
        .replace("{{QUICK}}", (ROOT / "pointe" / "ui_quick.html").read_text())
        .replace("{{DIRECT}}", (ROOT / "pointe" / "ui_direct.html").read_text())
        .replace("{{SINKS}}", (ROOT / "pointe" / "ui_sinks.html").read_text())
        .replace("{{INBOX}}", (ROOT / "pointe" / "ui_inbox.html").read_text())
        .replace("{{HANDOFFS}}", (ROOT / "pointe" / "ui_handoffs.html").read_text())
        .replace("{{SINCE}}", (ROOT / "pointe" / "ui_since.html").read_text())
        .replace("{{LABS}}", (ROOT / "pointe" / "ui_labs.html").read_text())
        .replace("{{ASKS}}", (ROOT / "pointe" / "ui_asks.html").read_text())
        .replace("{{SESSIONS}}", (ROOT / "pointe" / "ui_sessions.html").read_text())
        .replace("{{MEMORY}}", (ROOT / "pointe" / "ui_memory.html").read_text())
    )




# ---------- the fixture: what /voice/status says ----------

MACHINES = [("studio", "macos", True), ("devbox", "linux", False), ("laptop", "macos", False)]
LOREM = ("the tests pass on the branch now; the flaky one needed a longer timeout on the socket read, "
         "and I left a note in the docstring about why it waits for the second heartbeat before asserting")


def fixture(sessions: int = 1, machines: int = 1, talk: int = 0, approval: bool = False, connected: bool = False) -> dict:
    """A status like the daemon's. `sessions` spread over `machines` (the first is this Mac), one waiting on an approval
    when asked, the rest cycling through working, idle and a question for the user."""
    names = [f"s{i}-{['shop', 'api', 'mobile', 'infra', 'docs'][i % 5]}" for i in range(sessions)]
    rows = []
    for i, name in enumerate(names):
        machine = MACHINES[i % machines][0]  # always named, this Mac's own too, as the daemon's rows are
        waiting = approval and i == 1
        rows.append({"id": f"id-{name}", "name": name, "harness": "opencode" if i == 3 else "claude-code", "capabilities": {"approvals": True},
                     "working": not waiting and i % 3 != 2, "waiting": waiting, "machine": machine, "online": True,
                     "request": "Bash(rm -rf build && make test)" if waiting else None, "request_id": f"perm-{i}" if waiting else None,
                     "voice_can_approve": waiting, "needs": "which branch should it target?" if (not waiting and i % 5 == 4) else None,
                     "mode": "channel"})
    now = time.time()
    machine_rows = [{"id": name, "name": name, "here": here, "os": os_, "online": True, "since": now - 3600,
                     "sessions": sum(1 for r in rows if r["machine"] == name),
                     "need": 0, "rtt_ms": None if here else 23 + 10 * k, "key_fp": None if here else f"ab{k}1cd"}
                    for k, (name, os_, here) in enumerate(MACHINES[:machines])]
    turns = [{"id": i + 1, "who": "user" if i % 2 == 0 else "bot",
              "text": (f"Turn {i + 1}: what is the state of the build? " if i % 2 == 0 else f"Turn {i + 1}: {LOREM}"),
              "typed": False, "corrected": False} for i in range(talk)]
    attention = [{"id": "perm-1", "kind": "permission", "title": f"{names[1]} needs approval", "body": "Bash(rm -rf build && make test)",
                  "text": f"{names[1]} needs approval", "approvable": True}] if approval and sessions > 1 else []
    return {
        "active": names[0] if names else None, "connected": connected, "problem": None, "idle_hangup": False, "monologue": None,
        "brain_dump": None,
        "speaking": None, "phase": None, "mode": "orchestrator",
        "ptt": {"mode": "always", "open": False, "sent_bytes": 0, "room_heard": False},
        "whisper": {"on": False, "held": None, "suggest_ptt": False, "lock_note": None},
        "reading": {"on": False, "held": None, "read_through": -1, "writing": False},
        "held": {"count": 0, "line": "", "approvals": 0, "items": []},
        "mode_state": {"mode": "normal", "speech": "full", "approvals": "voice"},
        "drive": {"on": False, "pending": []}, "local": {"line": "Cloud voice: Soniox + ElevenLabs"},
        "meeting": None, "notes": {"version": 0, "last_id": 0}, "attention": attention, "conflicts": [],
        "briefing": {"playing": False, "paused": False, "building": False, "part": 0, "parts": 0, "latest_id": None},
        "challenge": None,
        "voice_lock": {"level": "off", "enrolled": False, "devices": [], "enrolling": None, "lines": [], "model": "ready", "problem": None,
                       "ignored": {"count": 0, "last_at": None, "recent": []}, "speaker": None, "unsure_streak": 0},
        "jobs": {}, "showing": None, "shown_earlier": [], "show_on_phone": False, "dictionary": {"learned_this_call": []},
        "tokens": {"context": 48210, "at": "15:04"}, "router": "orchestrator: named session → auto (gate) → active session",
        "recent": [{"said": f"what is {names[i % max(1, len(names))] if names else 'shop'} doing", "at": f"15:0{i}:12",
                    "to": [names[i % len(names)]] if names else [], "how": "named"} for i in range(min(8, max(1, sessions)))],
        "call": {}, "talk": turns, "polish": False,
        "quick": {"length": "concise", "speeds": {}, "speed_shown": True, "by_voice": None}, "hearing": "", "machines": machine_rows, "invite": None, "can_invite": True,
        "invite_ended": None, "phones": {"paired": []}, "sessions": rows,
    }


def focus_fixture(focus: tuple = (), machines: int = 1, talk: bool = True) -> dict:
    """A status from a Mac with focus sets, tagged turns and the manager's row keys: six made-up
    sessions, `focus` the names in focus, and a conversation whose turns each say which sessions they are about."""
    s = fixture(sessions=6, machines=machines, connected=True)
    now = time.time()
    names = ["billing", "shop", "docs", "harbor", "tide", "lantern"]
    for i, r in enumerate(s["sessions"]):
        r.update(name=names[i], id=f"id-{names[i]}", harness=["claude-code", "codex", "claude-code", "opencode", "claude-code", "claude-code"][i],
                 last_active_at=now - [5, 130, 41 * 60, 6 * 60, 26 * 3600, 3 * 60][i], quiet=i == 2, on_hold=False, watching=i == 0,
                 waiting=False, request=None, request_id=None, needs="Asked which branch to use." if i == 3 else None, working=i == 1)
    s["active"] = focus[0] if focus else "billing"
    s["focus"] = [{"id": f"id-{n}", "name": n} for n in focus]
    s["mode"] = "session" if len(focus) == 1 else "orchestrator"
    for r in s["sessions"]:
        r["in_focus"] = r["name"] in focus
    s["watching"] = 1
    turn = lambda i, who, text, about, ago: {"id": i, "who": who, "text": text, "about": [f"id-{a}" for a in about], "at": now - ago,
                                             "typed": False, "corrected": False}
    s["talk"] = [turn(11, "user", "billing, run the retry tests", ["billing"], 600), turn(12, "bot", "Sent to billing.", ["billing"], 598),
                 turn(13, "user", "what is docs doing?", ["docs"], 400), turn(14, "bot", "docs finished the README pass.", ["docs"], 398),
                 turn(15, "user", "shop, accept an idempotency key", ["shop"], 200), turn(16, "bot", "Sent to shop.", ["shop"], 199),
                 turn(17, "user", "how long until the deploy window?", [], 30), turn(18, "bot", "Forty minutes.", [], 28)] if talk else []
    return s


# ---------- the stub Mac ----------

class StubMac:
    """Serves the page and the fixture; `delay` seconds before every answer when set."""

    def __init__(self, port: int = 0):
        self.port = port  # 0: the system picks one at start, and it is read back (tests/ports.py)
        self.status = fixture()
        self.delay = 0.0
        self.first_status_delay = 0.0  # the Mac's first status only, this many seconds late (BLINK)
        self.font_delay = 0.0  # each font file this many seconds late (BLINK)
        self.posts: list[tuple[str, dict, float]] = []  # path, body, when it was answered
        self.status_hits = 0
        self.calls: list[str] = []  # the query string of each call the page dialled
        self.call_ws = None  # the page's call socket, to send it text as the daemon does
        # How the call socket answers the page's hello, as the daemon does (phone.py, protocol 5): "call" (the call
        # started), None (never: a Mac still building the call, or stalled), or a reason to close with 4500 (it cannot).
        self.call_answer: str | None = "call"
        self._runner = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/voice"

    async def start(self) -> "StubMac":
        app = web.Application()
        app.router.add_get("/voice", self._page)
        app.router.add_get("/voice/call", self._call)
        app.router.add_get("/voice/status", self._status)
        app.router.add_get("/voice/prefs", self._prefs)
        app.router.add_get("/voice/briefings", self._briefings)
        app.router.add_get("/voice/context", self._context)
        app.router.add_get("/voice/phone/invite", self._ok)
        app.router.add_get("/voice/artifact", self._gone)
        app.router.add_get("/voice/new-session", self._new_session)
        app.router.add_get("/voice/night-shift", self._night_shift)
        app.router.add_get("/voice/add-sessions", self._add_sessions)
        app.router.add_get("/voice/approvals", self._approvals)
        app.router.add_get("/voice/handoffs", self._handoffs)
        app.router.add_get("/voice/handoffs/codes", self._handoff_codes)
        app.router.add_get("/voice/relay/card", self._relay_card)
        app.router.add_get("/voice/font/{name}", self._font)
        app.router.add_get("/voice/sessions", self._sessions)
        app.router.add_get("/voice/history", self._history)
        app.router.add_get("/voice/side-chat", self._side_chat)
        self.routes(app)
        app.router.add_route("POST", "/{tail:.*}", self._post)
        app.router.add_route("DELETE", "/{tail:.*}", self._ok)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.port)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        return self

    def routes(self, app) -> None:
        """A stub with routes of its own (a GET the page polls) adds them here, before the catch-all POST."""

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()

    async def posted(self, path: str, n: int, timeout: float = 10.0) -> list[dict]:
        """The bodies of the first `n` POSTs to `path`, once they arrived: a page's click shows at once, its request
        lands when the runner gets to it."""
        deadline = time.monotonic() + timeout
        while sum(p == path for p, _, _ in self.posts) < n and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        return [b for p, b, _ in self.posts if p == path]

    async def polled(self, n: int = 2, timeout: float = 10.0) -> None:
        """Until the page has fetched the status `n` more times: whatever it drew from the status as it is now has
        been drawn, without guessing how long that takes."""
        deadline, want = time.monotonic() + timeout, self.status_hits + n
        while self.status_hits < want and time.monotonic() < deadline:
            await asyncio.sleep(0.02)

    async def _stall(self) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)

    async def _page(self, request):  # under the daemon's script policy, so every page test runs under it
        html = page_html()
        return web.Response(text=html, content_type="text/html", headers={"Content-Security-Policy": page_csp(html)})

    async def _call(self, request):  # the call's socket: the hello answered as `call_answer` says, no audio
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.calls.append(request.query_string)
        self.call_ws = ws
        async for message in ws:
            if message.type != web.WSMsgType.TEXT or (json.loads(message.data) or {}).get("type") != "hello":
                continue
            if self.call_answer == "call":
                await ws.send_str(json.dumps({"type": "call", "resume": f"call-{len(self.calls)}", "resumed": False,
                                              "codec": "pcm16", "grace": 30}))
            elif self.call_answer:
                await ws.close(code=4500, message=self.call_answer.encode())
        return ws

    async def _status(self, request):
        self.status_hits += 1
        if self.status_hits == 1 and self.first_status_delay:
            await asyncio.sleep(self.first_status_delay)
        await self._stall()
        return web.json_response(self.status)

    async def _prefs(self, request):
        await self._stall()
        prefs = {"microphone": self.status["ptt"]["mode"], "meeting.default_mode": "listening", "meeting.auto_lookups": False,
                 "meeting.notes_language": "auto", "meeting.consented": False, "conflicts.on": True, "conflicts.spoken": True,
                 "alerts.watch_approve": False, "show.on_phone": False, "whisper": False, "dictionary.learn": True}
        if not getattr(self, "old_prefs", False):  # a Mac from before the waiting sound and the progress updates has neither
            prefs.update({"thinking.cue": True, "progress.spoken": False})
        prefs["reports.tones"] = getattr(self, "tones", False)  # one sound per session: off unless a test turns it on
        return web.json_response(prefs)

    async def _briefings(self, request):
        await self._stall()
        return web.json_response({"schedule": {"time": "", "days": [0, 1, 2, 3, 4, 5, 6], "length": "normal", "speak_on_connect": True,
                                               "skip_empty": False}, "briefings": []})

    async def _approvals(self, request):  # the approvals record: `approvals` is what the Mac's journal holds; None: it fails
        await self._stall()
        rows = getattr(self, "approvals", [])
        return web.json_response({"approvals": rows}) if rows is not None else web.json_response({}, status=500)

    # Tell (pointe/api/handoffs.py): what is armed and proposed, each proposal's code, and the Send this to card; a test
    # may replace them. None for the card: no reply to pass on (404).
    handoffs = {"watching": [], "proposals": [], "outcomes": [], "changed_outside": False}
    handoff_codes: dict = {}
    relay_card: dict | None = None

    async def _handoffs(self, request):
        await self._stall()
        return web.json_response(self.handoffs)

    async def _handoff_codes(self, request):
        await self._stall()
        return web.json_response(self.handoff_codes)

    async def _relay_card(self, request):
        self.__dict__.setdefault("card_asks", []).append(request.query.get("source", ""))
        await self._stall()
        return web.json_response(self.relay_card) if self.relay_card else web.json_response({"detail": "none"}, status=404)

    # The Sessions manager's slow list and a session's history. None: a Mac before them (404).
    # `history` is every entry, oldest first; a page is the newest `limit` before the cursor, which is an index here.
    manager: dict | None = None
    history: list | None = None

    async def _sessions(self, request):
        await self._stall()
        if self.manager is None:
            return web.json_response({"detail": "Not Found"}, status=404)
        return web.json_response({"sessions": self.status["sessions"], **self.manager})

    async def _history(self, request):
        self.__dict__.setdefault("history_asks", []).append(dict(request.query))
        await self._stall()
        if self.history is None:
            return web.json_response({"detail": "Not Found"}, status=404)
        if "entry" in request.query:
            whole = next((e for e in self.history if e["key"] == request.query["entry"]), None)
            return web.json_response({"entry": {**whole, "text": whole.get("whole", whole["text"]), "cut": False}} if whole
                                     else {"detail": "no such entry"}, status=200 if whole else 404)
        want = set(request.query.get("sessions", "").split(","))
        rows = [e for e in self.history if e.get("session_id") in want]
        end = int(request.query["before"]) if request.query.get("before") else len(rows)
        start = max(0, end - int(request.query.get("limit", "30")))
        return web.json_response({"entries": rows[start:end], "before": str(start) if start else None})

    # A side chat's transcript (pointe/api/sidechat.py): {id: chat with its messages}. None: a Mac before side chats (404).
    side_chats: dict | None = None

    async def _side_chat(self, request):
        self.__dict__.setdefault("side_chat_asks", []).append(dict(request.query))
        await self._stall()
        if self.side_chats is None:
            return web.json_response({"detail": "Not Found"}, status=404)
        if getattr(self, "side_chat_fail", 0):  # a Mac that failed this many answers (a 500), then answers
            self.side_chat_fail -= 1
            return web.json_response({"detail": "Internal Server Error"}, status=500)
        if "id" not in request.query:
            return web.json_response({"current": self.status.get("side_chat"), "pending": self.status.get("side_chat_pending"), "history": []})
        chat = self.side_chats.get(request.query["id"])
        if chat is None:
            return web.json_response({"detail": "No such side chat."}, status=404)
        since = int(request.query.get("since") or 0)
        return web.json_response({"chat": {**chat, "messages": [m for m in chat["messages"] if m["n"] > since]}})

    async def _context(self, request):
        await self._stall()
        return web.json_response({"tokens": None, "connected": False, "breakdown": [], "messages": []})

    async def _ok(self, request):
        await self._stall()
        return web.json_response({"ok": True})

    # What the New session sheet is offered (daemon.new_session_options); a test may replace it.
    new_session = {"harnesses": [{"name": "claude-code", "title": "Claude Code", "available": True, "why": None},
                                 {"name": "opencode", "title": "OpenCode", "available": True, "why": None},
                                 {"name": "codex", "title": "Codex", "available": False, "why": "Codex is not installed on this Mac."}],
                   "machines": [{"name": "studio", "here": True, "available": True, "why": None}],
                   "folders": [{"path": "/Users/sam/work/shop", "name": "shop", "source": "session"},
                               {"path": "/Users/sam/work/billing", "name": "billing", "source": "recent"}],
                   "max_prompt": 4000}

    async def _new_session(self, request):
        await self._stall()
        return web.json_response(self.new_session)

    # The night shift sheet and ledger (daemon.night_shift_view); a test may replace `night`.
    night = {"shift": None, "history": [], "caps": {"hours": 8.0, "messages": 40, "notify": False},
             "limits": {"hours": 12.0, "messages": 200, "sessions": 8, "tasks": 5, "task_chars": 2000, "followups": 3},
             "rule": "I approve nothing: a session that needs approval waits for you.", "pending": None,
             "sessions": [{"name": "shop", "harness": "claude-code", "available": True, "why": None},
                          {"name": "billing", "harness": "opencode", "available": True, "why": None}]}

    # The Add sessions sheet (daemon.add_sessions_options); a test may replace `adding`. Every name is made up.
    adding = {"machines": [], "reopen_here": True,
              "open": [{"key": "-|claude-code|a1", "machine": "studio", "here": True, "harness": "claude-code",
                        "label": "Claude Code", "name": "pentest-recon", "folder": "pentest-notes", "path": "/Users/sam/work/pentest-notes",
                        "state": "open", "when": 2, "ago": "5 minutes ago", "branch": "recon", "title": "",
                        "first": "Plan the pentest of the login service", "last": "", "kind": "interactive", "status": "idle",
                        "approvals": True, "joinable": True, "why": None},
                       {"key": "-|codex|t1", "machine": "studio", "here": True, "harness": "codex", "label": "Codex",
                        "name": "invoices", "folder": "billing", "path": "/Users/sam/work/billing", "state": "open", "when": 1,
                        "ago": "just now", "branch": "", "title": "", "first": "Fix the invoice export", "last": "", "kind": "",
                        "status": "", "approvals": False, "joinable": True, "why": None}],
              "recent": [{"key": "-|claude-code|c3", "machine": "studio", "here": True, "harness": "claude-code",
                          "label": "Claude Code", "name": "billing-migration", "folder": "billing", "path": "/Users/sam/work/billing",
                          "state": "recent", "when": 0, "ago": "from yesterday", "branch": "main", "title": "billing-migration",
                          "first": "Write the invoices migration", "last": "", "kind": "", "status": "", "approvals": True,
                          "joinable": True, "why": None}]}

    async def _add_sessions(self, request):
        await self._stall()
        return web.json_response(self.adding)

    async def _night_shift(self, request):
        await self._stall()
        return web.json_response(self.night)

    async def _font(self, request):
        """The brand's fonts, as daemon.font serves them: without them the page drew in each OS's fallback, so a width
        measured on a Mac (SF) and on the Linux runner (DejaVu Sans) differed, and neither was the one people see."""
        await asyncio.sleep(self.font_delay)
        path = ROOT / "assets" / "fonts" / request.match_info["name"]
        if path.parent != ROOT / "assets" / "fonts" or not path.is_file():
            return web.json_response({"detail": "no such font"}, status=404)
        return web.Response(body=path.read_bytes(), content_type="font/ttf")

    async def _gone(self, request):
        return web.json_response({"detail": "gone"}, status=404)

    async def _post(self, request):
        if request.content_type != "application/json":  # as the daemon's guards.JsonPosts
            return web.Response(status=415, text="POST a JSON body")
        body = await request.json() if request.body_exists else {}
        await self._stall()
        path = request.path
        s = self.status
        if path == "/voice/switch":
            s["mode"], s["active"] = "session", body["name"]
            if "focus" in s:  # a set is replaced by the one session
                s["focus"] = [{"id": r["id"], "name": r["name"]} for r in s["sessions"] if r["name"] == body["name"]]
        elif path == "/voice/mode":
            s["mode"] = body["mode"]
            if "focus" in s:  # All sessions clears the set; One session is the active session alone
                s["focus"] = [{"id": r["id"], "name": r["name"]} for r in s["sessions"] if body["mode"] == "session" and r["name"] == s["active"]]
        elif path == "/voice/focus":  # as the daemon's: a set of up to 6 by id or name; One session for a set of one
            rows = {r["id"]: r for r in s["sessions"]} | {r["name"]: r for r in s["sessions"]}
            asked = [rows[k] for k in body.get("sessions", []) if k in rows]
            now = [rows[f["id"]] for f in s.get("focus", []) if f["id"] in rows]
            action = body.get("action")
            nxt = asked if action == "set" else now + [r for r in asked if r not in now] if action == "add" \
                else [r for r in now if r not in asked] if action == "remove" else []
            if len(nxt) > 6 or len(asked) != len(body.get("sessions", [])):
                self.posts.append((path, body, time.time()))
                return web.json_response({"detail": "A focus holds 6." if len(nxt) > 6 else "No such session."}, status=400)
            s["focus"] = [{"id": r["id"], "name": r["name"]} for r in nxt]
            s["mode"] = "session" if len(nxt) == 1 else "orchestrator"
            if len(nxt) == 1:
                s["active"] = nxt[0]["name"]
            for r in s["sessions"]:
                r["in_focus"] = r in nxt
        elif path == "/voice/quiet":
            for r in s["sessions"]:
                if body.get("session") in (r["id"], r["name"]):
                    r["quiet"] = bool(body.get("on"))
        elif path == "/voice/side-chat":  # as pointe/api/sidechat.py: start makes the read-back; only a confirm starts it
            action, c = body.get("action"), s.get("side_chat")
            if action == "start":
                s["side_chat_pending"] = {"id": "sc1", "line": f"Side chat. {' and '.join(body['sessions'])}, about: {body['topic']}. Up to 6 "
                                                              "messages and 10 minutes. Start?", "expires_in": 60}
            elif action in ("confirm", "cancel"):
                s["side_chat_pending"] = None
                if action == "confirm":
                    s["side_chat"] = {"id": "sc1", "state": "running", "sessions": ["id-billing", "id-shop"], "topic": "the retry contract",
                                      "n": 0, "of": 6, "secs_left": 600, "turn": "id-billing", "why": "", "last": []}
            elif c and action in ("stop", "pause", "continue"):
                c["state"] = {"stop": "ended", "pause": "paused", "continue": "running"}[action]
                if action == "stop":
                    c["why"] = "you said stop"
            elif action == "erase" and self.side_chats and body.get("id") in self.side_chats:
                self.side_chats[body["id"]]["messages"], self.side_chats[body["id"]]["bottom_line"] = [], ""
        elif path == "/voice/forget" and self.manager is not None:
            self.manager["departed"] = [d for d in self.manager.get("departed", []) if d["id"] != body.get("id")]
        elif path == "/voice/prefs" and "microphone" in body:
            s["ptt"]["mode"] = body["microphone"]
            s["addressed"] = {"on": True, "open": False, "dropped": 0} if body["microphone"] == "addressed" else None  # as addressed.status
        elif path == "/voice/polish":
            s["polish"] = bool(body.get("on"))
        elif path == "/voice/prefs" and {"replies.length", "voice.speed", "polish", "whisper"} & set(body):  # as daemon.prefs_set
            q = s.setdefault("quick", {"length": "concise", "speeds": {}, "speed_shown": True, "by_voice": None})
            q["length"] = body.get("replies.length", q["length"])
            q["speeds"] = {**q["speeds"], **body.get("voice.speed", {})}
            s["polish"] = body.get("polish", s["polish"])
            if "whisper" in body:
                s["whisper"]["on"] = body["whisper"]
        elif path == "/voice/new-session":  # as daemon.new_session: a start shows as a row; a tap answers the read-back
            pending = s.get("start_pending")
            if "confirm" in body or "cancel" in body:
                s["start_pending"] = None
            started = pending if "confirm" in body and pending else body if "harness" in body else None
            if started:
                name = started.get("name") or started["folder"].rsplit("/", 1)[-1]
                s.setdefault("starting", []).append({"id": f"st{len(self.posts)}", "name": name, "harness": started["harness"],
                                                     "label": started["harness"], "folder": started["folder"].rsplit("/", 1)[-1],
                                                     "state": "starting", "detail": "", "since": time.time()})
        elif path == "/voice/night-shift":  # as daemon.night_shift_action: a start runs, a stop ends, a tap answers the card
            action = body.get("action")
            if action in ("confirm", "cancel"):
                s["shift_pending"] = None
            if action in ("start", "confirm"):
                tasks = len(body.get("items") or [1, 1])
                summary = {"on": True, "id": "n1", "at": time.time(), "ends_at": time.time() + 8 * 3600, "ended": None, "why": "",
                           "sent": tasks, "budget": body.get("messages", 40), "hours": body.get("hours", 8), "notify": bool(body.get("notify")),
                           "tasks": tasks, "done": 0, "in_flight": tasks, "blocked": 0, "decided": 0, "asked": 0, "fronts": []}
                s["night_shift"] = summary
                ledger = {k: [] for k in ("done", "in_flight", "blocked", "decided", "asked", "not_started")}
                self.night = {**self.night, "history": [summary], "shift": {**summary, "how": "page", "ledger": ledger, "morning": [
                    {"kind": "headline", "title": "Night shift", "text": f"Night shift, 22:10 and still running: 0 of {tasks} tasks done."}]}}
            elif action == "stop" and s.get("night_shift"):
                s["night_shift"].update(on=False, why="stopped", ended=time.time())
        elif path == "/voice/reading":  # as daemon.reading_route: the call's choice, only while a call is up
            if s.get("connected"):
                s["reading"]["on"] = bool(body.get("on"))
        elif path == "/voice/skip":  # as daemon.skip_route: the line being said stops
            skipped, s["speaking"] = s.get("speaking") == "bot", None
            self.posts.append((path, body, time.time()))
            return web.json_response({"skipped": skipped, "waiting": 0})
        elif path == "/voice/held" and body.get("action") == "tell":  # as daemon.held_news: told, so no longer held
            s["held"] = {"count": 0, "line": "", "approvals": 0, "items": []}
        elif path == "/voice/listen":
            s["monologue"] = {"since": time.time(), "said": ""} if body.get("on") else None
        elif path == "/voice/dump":  # as daemon.py's route would, with the model's part stubbed
            d, action = s.get("brain_dump"), body.get("action")
            if action == "start":
                pinned = s["active"] if s.get("mode") == "session" else None  # the routing now, as braindump.capture keeps it
                s["brain_dump"] = {"id": f"d{int(time.time() * 1000)}", "state": "dumping", "since": time.time(), "thoughts": [], "dropped": 0,
                                   "prompt": None, "target": None, "problem": None, "resumed": False, "fallback": False,
                                   "send_to": {"orchestrator": not pinned, "session": pinned, "gone": None}}
            elif action == "done" and d:
                thoughts = [t["text"] for t in d["thoughts"]]
                d["state"], d["prompt"] = "review", {"goal": thoughts[0] if thoughts else "", "context": thoughts[1:], "constraints": [],
                                                      "open_questions": [],
                                                      "text": "\n\n".join(([f"Goal\n{thoughts[0]}"] if thoughts else [])
                                                                          + (["Context\n" + "\n".join(f"- {t}" for t in thoughts[1:])] if thoughts[1:] else []))}
            elif action == "more" and d:
                d["state"] = "dumping"
            elif action == "edit" and d and d.get("prompt"):
                d["prompt"]["text"] = body.get("text", "")
            elif action in ("send", "discard"):
                s["brain_dump"] = None
        self.posts.append((path, body, time.time()))
        return web.json_response({"ok": True})


# ---------- the browser ----------

CDP_WAIT_SECS = 60  # one DevTools command; the slowest, a screenshot on a busy runner, takes a few seconds
LISTEN_SECS = 30.0  # one Chrome launch, until it opens its debugging port; a launch that does not is tried once more


async def devtools_port(profile: Path, proc: subprocess.Popen, timeout: float = 30.0) -> int:
    """The port Chrome picked for --remote-debugging-port=0: it writes it to DevToolsActivePort in its profile once it
    listens. A port chosen by the test and passed in could be taken by another worker before Chrome bound it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return int((profile / "DevToolsActivePort").read_text().split()[0])
        except (OSError, ValueError, IndexError):
            if proc.poll() is not None:
                raise RuntimeError(f"Chrome exited ({proc.returncode}) before it listened") from None
            await asyncio.sleep(0.1)
    raise RuntimeError(f"Chrome did not listen within {timeout:.0f} s")


# What DevTools answers a probe sent while the page's document is replaced. /voice?key= loads twice: a 303 to the page's
# own host, then a page that moves itself to /voice to take the key out of the address (guards.LocalAuth). A probe sent
# as that second load replaces the document gets one of these; the page is still loading, not gone.
REPLACED = ("Inspected target navigated or closed", "Cannot find context with specified id", "Execution context was destroyed")


class Chrome:
    """Headless Chrome over the DevTools protocol: `cdp` for commands, `on` for events."""

    def __init__(self, ws):
        self.ws = ws
        self.n = 0
        self.waiting: dict[int, asyncio.Future] = {}
        self.listeners: list = []
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self.waiting.pop(msg["id"], None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                else:
                    for cb in list(self.listeners):
                        cb(msg)
        finally:  # Chrome went away: a command still waiting fails now instead of waiting forever
            for fut in self.waiting.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("Chrome closed the DevTools socket"))
            self.waiting.clear()

    async def cdp(self, method: str, params: dict | None = None) -> dict:
        self.n += 1
        fut = asyncio.get_running_loop().create_future()
        self.waiting[self.n] = fut
        if self.reader.done():
            raise ConnectionError(f"{method}: Chrome closed the DevTools socket")
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
        reply = await asyncio.wait_for(fut, CDP_WAIT_SECS)
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply.get("result", {})

    def on(self, cb) -> None:
        self.listeners.append(cb)

    async def eval(self, expression: str):
        r = await self.cdp("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True})
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:800])
        return r["result"].get("value")

    async def wait_for_page(self) -> None:
        # `status` is a `let` in the page: not window.status (the status-bar string). The list is drawn by the first poll.
        for _ in range(80):
            try:
                ready = await self.eval("typeof poll === 'function' && document.getElementById('list').children.length > 0")
            except RuntimeError as e:
                if not any(said in str(e) for said in REPLACED):
                    raise
                ready = False
            if ready:
                return
            await asyncio.sleep(0.25)
        raise RuntimeError("the page did not get its first status")


# `await __fresh()` in a test: a poll that fetched the status as it is now, drawn. The page's own refresh() returns at
# once while its 700 ms poll is in flight (that poll may have fetched the status before the test changed it), so a test
# that awaited refresh() read the page before the change at random.
FRESH = "window.__fresh = async () => { while (inflight) await new Promise(r => setTimeout(r, 10)); await refresh(); };"


async def until(page, expression: str, timeout: float = 10.0):
    """`expression`'s value as soon as it is truthy; a failure naming what it waited for when the time is up, so a page
    that never draws it fails the test whatever the test does with the value. A busy runner draws late, never wrong: the
    time is how long a test may wait, not how long the page should take."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = await page.eval(expression)
        if value:
            return value
        await asyncio.sleep(0.1)
    value = await page.eval(expression)
    if value:
        return value
    raise AssertionError(f"waited {timeout:g} s for {expression!r}; it is still {value!r}")


class Browser:
    """Launches Chrome on about:blank; `open(url)` navigates and hands back the page's Chrome."""

    MOUSE = "primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"
    HYBRID = "primaryHoverType=1,availableHoverTypes=3,primaryPointerType=2,availablePointerTypes=6"  # a touch screen with a trackpad

    def __init__(self, pointers: str = MOUSE):
        self.pointers = pointers  # blink's hover and pointer types: CDP's touch emulation offers touch alone, never both
        self.port = None  # Chrome's DevTools port, read from the profile once it listens (devtools_port)
        self.profile = None
        self.proc = None
        self.ws = None

    async def __aenter__(self) -> "Browser":
        self._launch()
        return self

    def _launch(self) -> None:
        """Chrome on a fresh profile folder; --remote-debugging-port=0 lets it pick a port of its own each time."""
        self.profile = Path(tempfile.mkdtemp(prefix="pointe-page-perf-"))
        self.proc = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.profile / 'profile'}",
             "--no-first-run", "--use-mock-keychain", "--password-store=basic", "--window-size=1440,900", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
             "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
             # A desk with a mouse, as on a Mac: headless Chrome on Linux sees no pointer and answers (hover: none), so
             # each session row grew a touch screen's 44 px ⋯ and its name lost the room. Touch emulation still overrides it.
             f"--blink-settings={self.pointers}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.profile:
            shutil.rmtree(self.profile, ignore_errors=True)

    async def listening(self) -> int:
        """The port Chrome listens on. A busy runner has seen a launch that never opened its port (three page tests
        failed before any step): that Chrome is stopped and launched once more, and the retry is said."""
        try:
            return await devtools_port(self.profile / "profile", self.proc, LISTEN_SECS)
        except RuntimeError as e:
            if "did not listen" not in str(e):
                raise
        print(f"page_rig: Chrome did not listen within {LISTEN_SECS:.0f} s; launching it once more with a fresh profile",
              file=sys.stderr)
        self._stop()
        self._launch()
        return await devtools_port(self.profile / "profile", self.proc, LISTEN_SECS)

    async def __aexit__(self, *exc):
        if self.ws:
            await self.ws.close()
        self._stop()

    async def open(self, url: str) -> Chrome:
        from websockets.asyncio.client import connect

        target = None
        self.port = self.port or await self.listening()
        for _ in range(80):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=1).read())
                target = next(t for t in tabs if t.get("type") == "page")
                break
            except Exception:
                await asyncio.sleep(0.25)
        assert target, "Chrome did not open a page"
        self.ws = await connect(target["webSocketDebuggerUrl"], max_size=None)
        chrome = Chrome(self.ws)
        await chrome.cdp("Page.enable")
        await chrome.cdp("Runtime.enable")
        await chrome.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": FRESH})
        await chrome.cdp("Page.navigate", {"url": url})
        await chrome.wait_for_page()
        return chrome


# ---------- probes the page is given ----------

# Counts what the page does on its own: long tasks, DOM mutations in the three lists, and the render time of each poll
# (from the status JSON being parsed to the end of poll()).
PROBES = """
(() => {
  window.__probe = {longtasks: [], muts: {list: 0, recent: 0, talk: 0}, ticks: [], jsonAt: null};
  const ob = new PerformanceObserver(l => { for (const e of l.getEntries()) __probe.longtasks.push({start: e.startTime, dur: e.duration}); });
  ob.observe({type: 'longtask'});
  for (const id of ['list', 'recent', 'talk'])
    new MutationObserver(ms => { __probe.muts[id] += ms.length; }).observe(document.getElementById(id),
      {childList: true, subtree: true, attributes: true, characterData: true});
  const realFetch = window.fetch;
  window.fetch = async (u, o) => {
    const r = await realFetch(u, o);
    if (String(u).startsWith('/voice/status') && !(o && o.method)) {
      const j = r.json.bind(r);
      r.json = async () => { const v = await j(); __probe.jsonAt = performance.now(); return v; };
    }
    return r;
  };
  const realPoll = window.poll;
  window.poll = async () => { __probe.jsonAt = null; await realPoll(); if (__probe.jsonAt != null) __probe.ticks.push(performance.now() - __probe.jsonAt); };
  window.__reset = () => { __probe.longtasks = []; __probe.muts = {list: 0, recent: 0, talk: 0}; __probe.ticks = []; };
  // Resolves when `cond` holds, with the time and the animation frames it took; null time when it never did.
  window.__until = (cond, timeout = 6000) => new Promise(res => {
    const t0 = performance.now(); let frames = 0;
    if (cond()) return res({ms: 0, frames: 0});
    const tick = () => { frames++; if (cond()) return res({ms: performance.now() - t0, frames});
                         if (performance.now() - t0 > timeout) return res({ms: null, frames}); requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  return true;
})()
"""


# ---------- what a person sees while the page loads ----------

# Runs from the page's first moment (Page.addScriptToEvaluateOnNewDocument), on every frame it draws:
# - blank: an element on screen with no text that later shows text without being hidden in between (shown before its
#   data), or text that is a program's placeholder (undefined, null, NaN, [object Object]); a slot the page keeps for
#   its data (data-slot) may be empty or say "Connecting to Pointe…" meanwhile;
# - jump: the browser's own layout-shift record, an element moved more than 8 px after it was drawn;
# - early: a button on screen and enabled before the first status arrived that was disabled once it came, or whose
#   words changed to other words (not only gained a value).
# A test that acts calls __blink.acted() first: for 20 frames, a move inside what the action changes (data-responds)
# is a response, not a jump; everything else that moves is still a jump. A message appearing (data-announce: it slides
# in) makes its room: what moves in the 20 frames after it is announced, not a jump.
BLINK = r"""(() => {
  const B = window.__blink = {frames: 0, statusFrame: null, blanks: {}, junk: {}, jumps: {}, responses: {}, announced: {}, early: {},
                              empty: new Map(), before: new Map(), actFrame: null, newsFrame: null, news: new Set(), where: {}};
  B.acted = () => { B.actFrame = B.frames; return true; };  // a test's action now: what it changes (data-responds) may move
  const name = e => { const own = e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.classList.length ? '.' + [...e.classList].join('.') : '');
    const home = e.parentElement && e.parentElement.closest('[id]'); return home && !e.id ? `${own} in #${home.id}` : own; };
  const shown = e => { const r = e.getBoundingClientRect(); if (r.width < 1 || r.height < 1) return false;
    for (let x = e; x; x = x.parentElement) { if (x.hidden) return false; const cs = getComputedStyle(x);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false; } return true; };
  const realFetch = window.fetch;
  window.fetch = async (...a) => { const r = await realFetch(...a);
    if (B.statusFrame === null && String(a[0]).includes('/voice/status')) B.statusFrame = B.frames + 1; return r; };
  // The page is drawn from .ready on <html> (its last line), or 1.5 s in (its CSS fallback). A shift before then was not
  // seen, and Chrome can hand it to this observer frames later, after the page is shown.
  B.shownAt = null;
  new MutationObserver(() => { if (B.shownAt === null && document.documentElement.classList.contains('ready')) B.shownAt = performance.now(); })
    .observe(document, {attributes: true, attributeFilter: ['class'], subtree: true});
  new PerformanceObserver(list => { for (const entry of list.getEntries()) for (const s of entry.sources || []) {
      const shownAt = B.shownAt ?? 1500;
      if (!s.node || s.node.nodeType !== 1 || entry.startTime < shownAt) continue;
      const p = s.previousRect, c = s.currentRect, d = Math.max(Math.abs(c.x - p.x), Math.abs(c.y - p.y));
      if (!(p.width > 0 && p.height > 0 && d > 8)) continue;
      const k = name(s.node), answered = B.actFrame !== null && B.frames - B.actFrame <= 20 && s.node.closest('[data-responds]');
      const news = B.newsFrame !== null && B.frames - B.newsFrame <= 20;  // room made for a message as it slid in
      const into = answered ? B.responses : news ? B.announced : B.jumps; into[k] = Math.max(into[k] || 0, Math.round(d));
      if (into === B.jumps) B.where[k] = `${B.frames - (B.statusFrame || 0)} frames after the status: ${[p.x, p.y, p.width, p.height].map(Math.round)} -> ${[c.x, c.y, c.width, c.height].map(Math.round)}`; } })
    .observe({type: 'layout-shift', buffered: true});
  const LEAVES = 'button, [role=switch], [role=button], h1, h2, h3, h4, label, li, td, th, .chip, .pill, .sub, #state, #sub, b, strong, span, p, a';
  (function look() {
    B.frames++;
    if (B.fout === undefined && document.body && getComputedStyle(document.body).opacity === '1')  // its first frame shown
      B.fout = [...document.fonts].filter(f => f.status === 'loading').map(f => `${f.family} ${f.weight}`);  // drawn in a stand-in
    for (const a of document.querySelectorAll('[data-announce]')) {  // news appearing: what moves to make its room is announced
      const on = shown(a) && (a.innerText || '').trim() !== '';
      if (on && !B.news.has(a)) B.newsFrame = B.frames;
      on ? B.news.add(a) : B.news.delete(a);
    }
    const early = B.statusFrame === null;
    for (const e of document.querySelectorAll(LEAVES)) {
      if (e.closest('#__none') || !shown(e)) { B.empty.delete(e); continue; }
      const t = (e.innerText || '').trim();
      if (/\b(undefined|NaN)\b|\[object Object\]|^null$/.test(t)) B.junk[name(e)] = t.slice(0, 40);
      if (!t || (t === 'Connecting to Pointe…' && e.closest('[data-slot]'))) {
        if (e.closest('[data-slot]')) continue;  // a slot kept for what the status fills: empty, or the one waiting line
        if (!B.empty.has(e)) B.empty.set(e, B.frames);
      } else if (t && B.empty.has(e)) {
        const k = name(e); B.blanks[k] = (B.blanks[k] || 0) + (B.frames - B.empty.get(e)); B.empty.delete(e);
      }
      if (e.tagName === 'BUTTON') {
        const now = `${t}|${e.disabled}`;
        if (early && !e.disabled) B.before.set(e, now);
        else if (!early && B.before.has(e)) {  // a label that only gains a value ("Context" -> "Context 48k tokens") is the same button
          const was = B.before.get(e).split('|')[0];
          if (e.disabled || !t.startsWith(was)) B.early[name(e)] = `${was} -> ${e.disabled ? 'disabled' : t}`;
          B.before.delete(e); }
      }
    }
    requestAnimationFrame(look);
  })();
})();"""


async def blinks(page) -> dict:
    """What BLINK saw: {blanks: {element: frames shown empty}, junk, jumps: {element: px}, early: {button: 'before -> after'},
    fout: [font faces still loading when the page was first shown]}."""
    return await page.eval("(() => { const B = window.__blink; return B ? {frames: B.frames, status_frame: B.statusFrame, "
                           "blanks: B.blanks, junk: B.junk, jumps: B.jumps, where: B.where, responses: B.responses, announced: B.announced, early: B.early, "
                           "fout: B.fout || []} : null; })()")
