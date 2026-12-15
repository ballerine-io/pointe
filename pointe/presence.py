"""Hold without a call (launch item L2, narrow form): which of the user's screens can answer a permission request now,
and whether a request is held for them when no call is up (docs/features/inbox.md, docs/design/attention-items.md).

A screen reports itself with `POST /voice/presence {surface, foreground, id}` about every PING_SECS: the page while it
is open, the Mac app while it runs, the iPhone app only while it is in the foreground. A screen is live for LIVE_SECS
after its last report; `foreground: false` ends it at once (the phone going to the background, a page closing).
Nothing is written to disk: after a restart no screen is live until it reports again.

The rule (`holds`): with no call, a request is held when its agent can be held so (`held_without_call` of its harness
adapter: its own prompt stays drawn and answerable while Pointe holds the request, and an answer there ends the hold),
the setting `approvals.hold` is "present" (the default) and a screen is live, or the user turned on "hold for my phone"
(`approvals.hold_for_phone`). Otherwise it goes to its own prompt at once, as before. "call" is the behaviour of 0.12:
held only on a call. Which agents and why: docs/features/inbox.md, "Which agents, and why"."""

import asyncio
import contextlib
import json
import re
import time
from pathlib import Path

LIVE_SECS = 30.0  # a screen that reported within this is live
PING_SECS = 10.0  # how often a live screen reports: three chances inside LIVE_SECS
SURFACES = ("page", "mac", "phone")
SETTINGS = ("present", "call")  # approvals.hold
NAMES_SUBAGENTS = (2, 1, 69)  # Claude Code's hooks carry agent_id for a subagent's request from this version (changelog)
MAX_CLIENTS = 64  # reporting screens kept at once; the oldest goes first
MAX_ID = 64


class Presence:
    """The screens that reported, in memory: (surface, client id) -> when."""

    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._seen: dict[tuple[str, str], float] = {}

    def report(self, surface: str, foreground: bool, client: str = "") -> None:
        if surface not in SURFACES:
            raise ValueError(f"surface must be one of {', '.join(SURFACES)}")
        key = (surface, str(client or "")[:MAX_ID])
        self._seen.pop(key, None)
        if not foreground:
            return
        now = self.clock()
        self._seen = {k: at for k, at in self._seen.items() if now - at <= LIVE_SECS}
        while len(self._seen) >= MAX_CLIENTS:
            del self._seen[min(self._seen, key=self._seen.get)]
        self._seen[key] = now

    def live(self) -> list[str]:
        """The surfaces with a screen that reported within LIVE_SECS, in SURFACES order."""
        now = self.clock()
        on = {surface for (surface, _), at in self._seen.items() if 0 <= now - at <= LIVE_SECS}
        return [s for s in SURFACES if s in on]


def holds(agent_can: bool, setting: str, live: list[str], for_phone: bool) -> bool:
    """With no call, no night shift and nobody else who could answer: whether a request waits for the user's screens
    instead of going to its own prompt. `agent_can`: its agent's own prompt stays answerable while Pointe holds it
    (the harness adapter's `held_without_call`)."""
    return agent_can and setting == "present" and (bool(live) or for_phone)


TOOL_SCAN_BYTES = 512_000  # the transcript's tail read for the request's own tool_use when its hold begins


def _own_tool(transcript: str, tool_name: str | None, tool_input) -> tuple[str | None, int]:
    """The id of the newest `tool_use` in the transcript with this name and input, and the file's size then. Claude
    Code writes a tool call before it asks permission for it; two asked at once are two blocks of one message."""
    try:
        with open(transcript, "rb") as f:
            end = f.seek(0, 2)
            f.seek(max(0, end - TOOL_SCAN_BYTES))
            tail = f.read()
    except (OSError, TypeError, ValueError):
        return None, 0
    found = None
    for raw in tail.splitlines():
        if b'"tool_use"' not in raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        content = ((entry.get("message") or {}).get("content") if isinstance(entry, dict) else None) or []
        for block in content if isinstance(content, list) else []:
            if (isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == tool_name
                    and block.get("input") == tool_input and block.get("id")):
                found = str(block["id"])
    return found, end


def _results_since(transcript: str, offset: int) -> tuple[set[str] | None, int]:
    """The tool_use ids whose results were written after `offset`, and the end of the last whole line; None when the
    file shrank (replaced): that is an answer too, on the safe side."""
    try:
        with open(transcript, "rb") as f:
            if f.seek(0, 2) < offset:
                return None, offset
            f.seek(offset)
            data = f.read()
    except OSError:
        return set(), offset
    cut = data.rfind(b"\n") + 1
    ids = set()
    for raw in data[:cut].splitlines():
        if b"tool_result" not in raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        content = ((entry.get("message") or {}).get("content") if isinstance(entry, dict) else None) or []
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id"):
                ids.add(str(block["tool_use_id"]))
    return ids, offset + cut


@contextlib.asynccontextmanager
async def connection(request):
    """Whether a hook that waits on this request went away: an async function, for `gone()`. Not `request.is_disconnected()`:
    that one only looks whether the news is there already, and behind the daemon's middleware it never is."""
    async def closed() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    watch = asyncio.create_task(closed())

    async def gone() -> bool:
        return watch.done()

    try:
        yield gone
    finally:
        watch.cancel()


def answered_at_its_prompt(transcript: str | None, disconnected, screen_hold, tool_name: str | None = None,
                           tool_input=None):
    """`gone()` for a Claude Code hook. Claude Code keeps its PermissionRequest hook running, connected, when the user
    answers its own dialog (checked 2026-12-06 on 2.1.337): the hook's connection does not say it. The transcript does:
    nothing is written while the dialog waits, and the answer writes the tool's result at once. `transcript` is the
    file the hook names (Claude Code moves a session to a new file on /clear and /resume). A subagent's request is never
    held so (its dialog is not in the main view), so the main file is the one. Armed only while `screen_hold()` (the
    daemon's `_watches_its_dialog`: this machine's session, no night shift parking it, no person who can answer it), on
    a call too; elsewhere only a dropped hook ends it, as in 0.12. When the request's own `tool_use` is found in the
    transcript, only that tool's result ends the hold: the result of another tool asked at the same time (Claude Code
    runs tools in parallel, and the second request waits its turn) is not its answer. When it is not found, any change
    ends the hold: the request then leaves Pointe early and is still answered at its own prompt, the safe side."""
    def size() -> int | None:
        try:
            return Path(transcript).stat().st_size if transcript else None
        except OSError:
            return None

    start = size()
    own, offset = _own_tool(transcript, tool_name, tool_input) if transcript and tool_name else (None, 0)
    answered = [False]

    async def gone() -> bool:
        nonlocal offset
        if await disconnected():
            return True
        if start is None or not screen_hold():
            return False
        if own is None:
            return size() != start
        if not answered[0]:
            ids, offset = _results_since(transcript, offset)
            answered[0] = ids is None or own in ids
        return answered[0]

    return gone


def status(seen: Presence, prefs) -> dict:
    """The `presence` key of `/voice/status`: the screens live now, and the two settings of the hold."""
    return {"live": seen.live(), "hold": prefs.get("approvals.hold"), "hold_for_phone": prefs.get("approvals.hold_for_phone")}


def install(app, seen, prefs) -> None:
    """`POST /voice/presence`. `seen()` and `prefs()`: the daemon's, looked up at each call."""
    from fastapi import HTTPException, Request

    @app.post("/voice/presence")
    async def presence_route(request: Request):
        """A screen that can answer a held request reports itself: {surface: page|mac|phone, foreground, id}."""
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or body.get("surface") not in SURFACES \
                or not isinstance(body.get("foreground"), bool) or not isinstance(body.get("id", ""), str):
            raise HTTPException(status_code=400, detail=f"surface ({', '.join(SURFACES)}) and foreground "
                                                        f"(true or false) are required")
        seen().report(body["surface"], body["foreground"], body.get("id", ""))
        return status(seen(), prefs())


def version_of(transcript: str | None) -> tuple[int, ...] | None:
    """The Claude Code version that last wrote this transcript (each line names it), from the file's last 64 KB."""
    try:
        with open(transcript, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return None
    found = re.findall(r'"version"\s*:\s*"(\d+)\.(\d+)\.(\d+)', tail)
    return tuple(int(x) for x in found[-1]) if found else None
