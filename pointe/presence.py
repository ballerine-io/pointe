"""Hold without a call (launch item L2, narrow form): which of the user's screens can answer a permission request now,
and whether a request is held for them when no call is up (docs/features/inbox.md, docs/design/attention-items.md).

A screen reports itself with `POST /voice/presence {surface, foreground, id}` about every PING_SECS: the page while it
is open, the Mac app while it runs, the iPhone app only while it is in the foreground. A screen is live for LIVE_SECS
after its last report; `foreground: false` ends it at once (the phone going to the background, a page closing).
Nothing is written to disk: after a restart no screen is live until it reports again.

The rule (`holds`): with no call, a request is held when the setting `approvals.hold` is "present" (the default) and
a screen is live, or the user turned on "hold for my phone" (`approvals.hold_for_phone`). Otherwise it goes to its
terminal at once, as before. "call" is the behaviour of 0.12: held only on a call. Only for the agents whose own
prompt stays answerable while Pointe holds the request (AGENTS, from the day-1 check): an answer at that prompt
ends the hold and clears the item."""

import re
import time
from pathlib import Path

LIVE_SECS = 30.0  # a screen that reported within this is live
PING_SECS = 10.0  # how often a live screen reports: three chances inside LIVE_SECS
SURFACES = ("page", "mac", "phone")
SETTINGS = ("present", "call")  # approvals.hold
# The agents whose own terminal prompt stays answerable while Pointe holds the request, and whose answer there ends the
# hold (checked 2026-12-06 with each agent; tests/e2e/hold_no_call.py). Claude Code: its dialog is drawn while the
# PermissionRequest hook waits; an answer there does not end the hook, so `answered_at_its_prompt` watches its
# transcript. Only Claude Code in a terminal (CLAUDE_CODE_ENTRYPOINT "cli", recorded at join): an IDE (VS Code,
# JetBrains), the desktop app or an unknown kind was not checked, and keeps 0.12. Not Codex or OpenCode: their requests
# reach Pointe only through a follower of the session, and with no call nothing follows one (a follower would digest
# every turn through the reader, and parts of it need a call). Their requests stay in their own prompt with no call.
AGENTS = {"claude-code": frozenset({"cli"})}  # harness: the entrypoints held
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


def holds(harness: str, setting: str, live: list[str], for_phone: bool, entrypoint: str | None = None) -> bool:
    """With no call, no night shift and nobody else who could answer: whether a request of this agent, of this kind
    (`entrypoint`), waits for the user's screens instead of going to its terminal."""
    return entrypoint in AGENTS.get(harness, ()) and setting == "present" and (bool(live) or for_phone)


def answered_at_its_prompt(transcript: str | None, disconnected, screen_hold):
    """`gone()` for a Claude Code hook. Claude Code keeps its PermissionRequest hook running, connected, when the user
    answers its own dialog (checked 2026-12-06 on 2.1.337): the hook's connection does not say it. The transcript does:
    nothing is written while the dialog waits, and the answer writes the tool's result at once. `transcript` is the
    file the hook names (Claude Code moves a session to a new file on /clear and /resume). A subagent's request is never
    held so (its dialog is not in the main view), so the main file is the one. Armed only while `screen_hold()`: a
    request held because the user's screens are live, with no call, no night shift and no person who can answer it;
    everywhere else only a dropped hook ends it, as in 0.12. Any change, including a step of the same turn writing
    meanwhile, ends the hold: the request then leaves Pointe early and is still answered at its own prompt, which is
    the safe side."""
    def size() -> int | None:
        try:
            return Path(transcript).stat().st_size if transcript else None
        except OSError:
            return None

    start = size()

    async def gone() -> bool:
        if await disconnected():
            return True
        return start is not None and screen_hold() and size() != start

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
