"""Following a session, for five reasons: a night shift front ("night"), a side chat's participant ("chat"), an armed
handoff ("handoff"), a request that may wait for the user's screens ("hold") and the inbox ("inbox": every joined
session). With no call up a night shift and a side chat run the harness's full watcher (the record and the feed, as
before) and a hold runs the adapter's approvals-only watcher. A handoff and the inbox share one light watcher here that
only tells when a turn ends. A call's own workers are never touched.

The inbox's watcher runs all the time, on a call too: it is the one place that says a turn finished or failed
(`turn_over`), so a call, a night shift or a side chat that starts or stops in the middle of a turn neither loses it nor
counts it twice. The daemon's feed says it only for a session this cannot follow (`hears`). For the inbox only a
background agent holds a turn back (`held`), never a command: a dev server runs until it is stopped.

The light watcher reads harness events and nothing else: no record is written for a model, no model reads anything,
no paid call is made, and it sends nothing to any agent. Each turn of a followed session gives exactly one event:

    {"type": "turn_end", "session_id", "turn_id", "harness", "kind", "at", "gate"}

`kind` is done_candidate (the agent finished its turn: a candidate, a reader still judges it), interrupted (the user
stopped it), failed (an error ended it, or the session exited before its turn ended) or partial (it ended, but work it
started still runs in the background, or it ended with no final answer). The event carries no text. `gate` is send
only on a done_candidate whose end is certain (Claude Code's turn_duration, Codex's turn/completed, OpenCode's
execution.succeeded); tell_only otherwise, including Claude Code's end_turn-and-wait in a record with no turn_duration.
A `send` may fire only on gate send; `gate(session)` says before arming whether it ever can.

Where each harness says a turn ended (read in source and in records, 2026-12-06; live runs not checked):
- Claude Code: its record. A `system` entry `turn_duration` closes a turn after its Stop hooks ran; where a record
  writes them that is the end, with `pendingBackgroundAgentCount`. `stop_reason: end_turn` is not: one message is
  split into several entries that each carry it, and a Stop hook can send the agent back to work after it. A record
  with no `turn_duration` falls back to end_turn, settled for SETTLE_SECS (a new record, not known yet, for
  FIRST_SETTLE_SECS or until the next prompt). "[Request interrupted by user" is an interrupt; an API error message is
  a failure. A slash command Claude Code runs itself is not a turn. A background task's end is a user entry with
  origin task-notification, or (2.1.28 and later) an `attachment` entry of type `queued_command`.
- Codex (0.131.0 and later): `turn/completed`, whose turn status is completed, interrupted or failed.
- OpenCode (v2.0.4 and later): `session.execution.succeeded`, `failed` or `interrupted`, one per run. A step end, a
  tool call and the deprecated `session.idle` are not ends. From v2.3.0, background jobs still running hold the end.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import struct
import sys
import time
import urllib.parse
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Callable

from loguru import logger

KINDS = ("done_candidate", "interrupted", "failed", "partial")
GATES = ("send", "tell_only")
REASONS = ("night", "handoff", "hold", "inbox")
CANNOT_FOLLOW = "I can only watch that one during a call."
CODEX_LOCKED = ("That Codex runs in a plain `codex`, which keeps its thread to itself. Start it with "
                "`codex --remote unix://` and I can watch it.")
STOP_SECS = 5.0  # a watcher whose last reason was dropped is gone within this
SETTLE_SECS = 5.0  # Claude Code with no turn_duration: an end_turn nothing continues for this long is the end
# A record not yet seen to write turn_duration or not (a new one): its end_turn is the end only at the next prompt or
# after this long, so a Stop hook that sends the agent back after SETTLE_SECS still gives one end.
FIRST_SETTLE_SECS = 60.0
POLL_SECS = 0.3  # how often a Claude Code record is read for new lines
INBOX_POLL_SECS = 1.5  # the same, and the check for an exit, for a session followed for the inbox only
TAIL_BYTES = 2_000_000  # how much of a record's end is read when following begins: a record can be hundreds of MB
# A turn that ended while a background agent of its own ran is told to the inbox once the agent's report ended the next
# one. An agent that died reports nothing: after this long with no new turn the held one is told.
HELD_SECS = 3600.0
LOCKED_RETRY_SECS = 300.0  # a Codex thread a plain `codex` holds is asked for again after this, for the inbox
REPOINT_SECS = 5.0  # how often Claude Code is asked where its record is now (/clear and /resume move it)
ALIVE_EVERY_SECS = 1.0  # how often a followed session is checked for an exit
RETRY_SECS = 3.0
OPENCODE_JOBS_FROM = (2, 3, 0)  # OpenCode's background jobs, and the route that lists them, came in v2.3.0


def turn_end(session_id: str, turn_id: str, harness: str, kind: str, at: float, gate: str) -> dict:
    """The one event a turn's end gives. Fixed keys and no text: a forged end can move a time, never carry words."""
    if kind not in KINDS or gate not in GATES or (gate == "send" and kind != "done_candidate"):
        raise ValueError(f"{kind} {gate}")
    return {"type": "turn_end", "session_id": str(session_id), "turn_id": str(turn_id), "harness": str(harness),
            "kind": kind, "at": float(at), "gate": gate}


def followable(session) -> str | None:
    """None when this session's turn ends can be followed with no call; else the words that say why not. An agent
    framework, or a Codex or OpenCode whose version is old or unknown, is not followed. On another machine only Claude
    Code is: its node ships the record to this hub's mirror whenever the link is up, and the ends are read there;
    Codex and OpenCode give theirs on a local link to the agent, which a node does not carry."""
    from pointe import harnesses
    from pointe.harnesses.remote import RemoteHarness

    adapter = harnesses.of(session)
    if getattr(session, "machine", None):
        return None if isinstance(adapter, RemoteHarness) and adapter.name == "claude-code" else CANNOT_FOLLOW
    if adapter.name == "claude-code":
        return None
    if adapter.name == "codex":
        from pointe.harnesses.codex import HOLDS_FROM

        version = adapter.link.version
    elif adapter.name == "opencode":
        from pointe.harnesses.opencode import HOLDS_FROM

        version = adapter.version
    else:
        return CANNOT_FOLLOW
    return None if version is not None and version >= HOLDS_FROM else CANNOT_FOLLOW


def gate(session) -> str | None:
    """Before arming: send when this session's ends can let a `send` fire, tell_only when they can only tell, None
    when it cannot be followed at all (followable says why). Claude Code ends a turn for certain only where its record
    writes turn_duration; a new record has written nothing yet, so it is tell_only until it does."""
    if followable(session) is not None:
        return None
    from pointe import harnesses

    adapter = harnesses.of(session)
    if adapter.name != "claude-code":
        return "send"
    path = adapter.transcript_path(session)
    return "send" if _writes_durations(path) or _interactive(path) else "tell_only"


def _interactive(path) -> bool:
    """The record's first entry names interactive Claude Code (`entrypoint: cli`) from DURATIONS_FROM: it will write
    turn_duration. A record with nothing in it yet cannot say: tell only until its first turn ends."""
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
    except (OSError, TypeError, ValueError):
        return False
    for raw in head.splitlines():
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("version"):
            try:
                version = tuple(int(x) for x in str(e["version"]).split(".")[:3])
            except ValueError:
                return False
            return e.get("entrypoint") == "cli" and version >= DURATIONS_FROM
    return False


DURATION_SCAN_BYTES = 2_000_000


def _writes_durations(path) -> bool:
    """The record's recent past holds a turn_duration entry."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, os.SEEK_END) - DURATION_SCAN_BYTES))
            tail = f.read()
    except (OSError, TypeError, ValueError):
        return False
    for raw in tail.splitlines():
        if b"turn_duration" in raw:
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("type") == "system" and e.get("subtype") == "turn_duration":
                return True
    return False


class _Seen:
    """Turn ids already given, the newest few hundred: a replay or a duplicate gives nothing."""

    def __init__(self, cap: int = 500):
        self._ids: OrderedDict[str, None] = OrderedDict()
        self._cap = cap

    def __contains__(self, key: str) -> bool:
        return key in self._ids

    def add(self, key: str) -> bool:
        if key in self._ids:
            return False
        self._ids[key] = None
        if len(self._ids) > self._cap:
            self._ids.popitem(last=False)
        return True


# ---------- Claude Code ----------

INTERRUPTED = "[Request interrupted by user"
_NOTE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
_NOTE_STATUS = re.compile(r"<status>\s*([a-z_]+)\s*</status>")
_NOTE_IDS = re.compile(r"<(task-id|tool-use-id)>\s*([^<\s]+)\s*</\1>")
_OVER = {"completed", "failed", "killed", "stopped", "error", "cancelled", "canceled"}
_STOPS = {"TaskStop": "task_id", "KillShell": "shell_id", "KillBash": "shell_id"}  # tools that stop background work
# A slash command: a skill or prompt command runs as a turn; one Claude Code runs itself (/model, /cost) shows so by
# its output entry (or `system` local_command), and its caveat comes before it. Neither of those is a turn.
_AGENT_TOOLS = ("Agent", "Task")
_COMMAND = ("<command-name>", "<command-message>")
_COMMAND_DONE = ("<local-command-stdout>", "<local-command-stderr>")
_COMMAND_CAVEAT = "<local-command-caveat>"
# Interactive Claude Code from this version writes turn_duration: every such local record does.
DURATIONS_FROM = (2, 1, 205)


def _blocks(content) -> list[dict]:
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _plain(content) -> str:
    """What the entry says in plain text: a string, or its text blocks. Never a tool's output."""
    if isinstance(content, str):
        return content
    return " ".join(str(b.get("text") or "") for b in _blocks(content) if b.get("type") == "text")


class ClaudeEnds:
    """Turn ends from Claude Code's record, one entry at a time. A pure state machine: `entry` and `tick` return the
    ends they give as (turn id, kind)."""

    def __init__(self):
        self.durations: bool | None = None  # this record writes turn_duration (True), does not (False), not known yet
        self.running: dict[str, set[str]] = {}  # launching tool_use id -> its task ids: background work not over
        self._agents: set[str] = set()  # the launches of those that are agents, not commands
        self.partial: dict[str, bool] = {}  # an answered `partial` end's id -> an agent still runs (`held` takes it)
        self.at: dict[str, float] = {}  # an end's id -> when its own entry says it was, until it is told (`when`)
        self._launched: dict[str, float] = {}  # launching tool_use id -> when, from its entry's timestamp
        self._stopping: dict[str, str] = {}  # a stop tool's tool_use id -> the task it stops
        self._unconfirmed = False  # an end was given with no turn_duration after it, in a record not known yet
        self._command = False  # a slash command opened a turn that its output may show was Claude Code's own
        self.open: bool | None = None  # a turn runs (None: not known)
        self.closed = False  # Claude Code's exit is its process: the adapter's alive()
        self.seen = _Seen()
        self._ended = False  # the turn's end was given and nothing came since
        self._final = False  # the turn has the agent's final answer (an end_turn)
        self._news = False  # that answer came since following began
        self._pending: tuple[str, float, str, float] | None = None  # (end id, when read, kind, when written): settling

    def history(self, entries, alive_since: float | None = None) -> None:
        """What the record held before following began: it builds the state (background work, the record's kind) and
        gives no end. `alive_since`: when the Claude Code process running now began. Background work dies with the
        process that ran it, so a launch from before then is over even with no end in the record."""
        for e in entries:
            self.entry(e, 0.0)
        if self._pending:  # a settled end_turn of the past: that turn is over
            self._pending, self.open = None, False
        self._news = False
        self.partial.clear()
        self.at.clear()
        if alive_since is not None:
            for use in [u for u, at in self._launched.items() if at < alive_since]:
                self.running.pop(use, None)

    @property
    def answered(self) -> bool:
        """The open turn has its final answer, written since following began."""
        return self._final and self._news

    def held(self, turn_id: str) -> bool | None:
        """Of a `partial` end: whether a background agent still runs, else only commands do. None: it had no answer."""
        return self.partial.pop(turn_id, None)

    def when(self, turn_id: str) -> float:
        """When a turn ended, which may be long before its end was read or settled; infinitely late when not known."""
        return self.at.pop(turn_id, float("inf"))

    def moved(self) -> list[tuple[str, str]]:
        """The session writes another record from now on: a settling end_turn is the end."""
        return self._flush()

    def tick(self, now: float) -> list[tuple[str, str]]:
        settle = SETTLE_SECS if self.durations is False else FIRST_SETTLE_SECS
        if self._pending and now - self._pending[1] >= settle:
            return self._flush()
        return []

    def entry(self, e, now: float, key: str = "") -> list[tuple[str, str]]:
        out = self.tick(now)
        if not isinstance(e, dict) or e.get("isSidechain"):
            return out
        kind = e.get("type")
        if kind == "system":
            if e.get("subtype") == "turn_duration":
                out += self._duration(e, key)
            elif e.get("subtype") == "local_command":
                self._own_command()
            return out
        if kind == "attachment":
            self._attachment(e)
            return out
        if kind not in ("user", "assistant"):
            return out
        message = e.get("message") if isinstance(e.get("message"), dict) else {}
        content = message.get("content")
        if kind == "user":
            return out + self._user(e, content, key)
        return out + self._assistant(e, message, content, now, key)

    def _end(self, turn_id: str, kind: str, at: float) -> tuple[str, str]:
        self.at[turn_id] = at
        self._ended, self._final, self._pending, self.open = True, False, None, False
        return turn_id, kind

    def _at_prompt(self) -> list[tuple[str, str]]:
        """The user is at Claude Code's prompt: a settling end_turn is the end, and with no turn_duration after the
        last end (settling now, or given by the long wait) the record writes none."""
        if (self._pending or self._unconfirmed) and self.durations is None:
            self.durations = False
        return self._flush()

    def _flush(self) -> list[tuple[str, str]]:
        """A settling end_turn is the end now: its time came, or the user began a new turn."""
        pending, self._pending = self._pending, None
        if pending and self.seen.add(pending[0]):
            if pending[2] == "partial":
                self.partial[pending[0]] = bool(self._agents & set(self.running))
            self._unconfirmed = self.durations is None
            return [self._end(pending[0], pending[2], min(pending[1], pending[3]))]
        return []

    def _own_command(self) -> None:
        """The slash command was one Claude Code runs itself: the turn it opened was none."""
        if self._command:
            self._command, self.open = False, False

    def _activity(self) -> list[tuple[str, str]]:
        self._ended, self._final, self.open, self._command = False, False, True, False
        return []

    def _duration(self, e: dict, key: str) -> list[tuple[str, str]]:
        self.durations, self._pending = True, None
        turn_id = str(e.get("uuid") or key)
        if self._ended or not self.seen.add(turn_id):
            return []  # the interrupt or the error already gave this turn's end
        # Claude Code's own count: it also knows an agent a skill started, and one that died
        agents = bool(e.get("pendingBackgroundAgentCount"))
        busy = agents or bool(self.running)
        if busy and self._final:
            self.partial[turn_id] = agents
        return [self._end(turn_id, "partial" if busy or not self._final else "done_candidate", _when(e))]

    def _user(self, e: dict, content, key: str) -> list[tuple[str, str]]:
        result = e.get("toolUseResult") if isinstance(e.get("toolUseResult"), dict) else {}
        tool_results = [b for b in _blocks(content) if b.get("type") == "tool_result"]
        for block in tool_results:
            use = str(block.get("tool_use_id") or "")
            task = self._stopping.pop(use, None)
            if task and not block.get("is_error"):  # stopped: Claude Code often writes no task-notification for it
                self._end_tasks({task})
            if use in self.running and block.get("is_error"):
                self.running.pop(use)  # the launch failed: nothing runs
            elif result.get("backgroundTaskId") or result.get("isAsync"):  # also a command the user sent to the background
                ids = {str(result[k]) for k in ("backgroundTaskId", "agentId", "taskId") if result.get(k)}
                self.running.setdefault(use, set()).update(ids)
                if result.get("isAsync"):
                    self._agents.add(use)
                self._launched.setdefault(use, _when(e))
        text = _plain(content)
        origin = e.get("origin") if isinstance(e.get("origin"), dict) else {}
        if origin.get("kind") == "task-notification":  # written by Claude Code itself; text alone never counts
            out = self._at_prompt()
            self._over(text)
            return out + self._activity()
        head = text.lstrip()
        if head.startswith(_COMMAND_CAVEAT):
            return self._at_prompt()
        if head.startswith(_COMMAND_DONE):
            self._own_command()
            return []
        if head.startswith(_COMMAND):  # it may be a skill's turn: open until its output shows it was not one
            out = self._at_prompt() + self._activity()
            self._command = True
            return out
        if text.lstrip().startswith(INTERRUPTED):
            self._pending = None
            turn_id = str(e.get("uuid") or key)
            if self._ended or not self.seen.add(turn_id):
                return []
            return [self._end(turn_id, "interrupted", _when(e))]
        if e.get("isMeta") or tool_results:  # a Stop hook's feedback, a tool's output: the same turn goes on
            self._pending = None
            return self._activity()
        if not text.strip():
            return []
        return self._at_prompt() + self._activity()  # the user's next prompt: a settling end is the end

    def _attachment(self, e: dict) -> None:
        """Claude Code 2.1.28 and later deliver a background task's end into the turn that runs as an attachment
        (`queued_command`), not as a user entry: the launch is over, and the turn goes on."""
        a = e.get("attachment") if isinstance(e.get("attachment"), dict) else {}
        origin = a.get("origin") if isinstance(a.get("origin"), dict) else {}
        if a.get("type") == "queued_command" and "task-notification" in (a.get("commandMode"), origin.get("kind")):
            self._over(str(a.get("prompt") or ""))

    def _over(self, text: str) -> None:
        for note in _NOTE.findall(text):
            status = _NOTE_STATUS.search(note)
            if not status or status.group(1) not in _OVER:
                continue  # progress, not the end of the work
            self._end_tasks({value for _, value in _NOTE_IDS.findall(note)})

    def _end_tasks(self, ids: set[str]) -> None:
        for use in [u for u, tasks in self.running.items() if u in ids or tasks & ids]:
            self.running.pop(use)
            self._launched.pop(use, None)

    def _assistant(self, e: dict, message: dict, content, now: float, key: str) -> list[tuple[str, str]]:
        if e.get("isApiErrorMessage"):
            self._pending = None
            turn_id = str(e.get("uuid") or message.get("id") or key)
            if self._ended or not self.seen.add(turn_id):
                return []
            return [self._end(turn_id, "failed", _when(e))]
        for block in _blocks(content):
            stops = _STOPS.get(block.get("name")) if block.get("type") == "tool_use" else None
            if stops and isinstance(block.get("input"), dict) and block["input"].get(stops):
                self._stopping[str(block.get("id"))] = str(block["input"][stops])
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict) and \
                    block["input"].get("run_in_background") is True:
                self.running.setdefault(str(block.get("id")), set())
                if block.get("name") in _AGENT_TOOLS:
                    self._agents.add(str(block.get("id")))
                self._launched.setdefault(str(block.get("id")), _when(e))
        if message.get("stop_reason") != "end_turn":
            self._pending = None  # it went on working
            return self._activity()
        message_id = str(message.get("id") or e.get("uuid") or key)  # one message, several entries: _flush gives it once
        self._ended, self._final, self._news = False, True, True  # still open: an exit before its end is given is `failed`
        if not self.durations:
            self._pending = (message_id, now, "partial" if self.running else "done_candidate", _when(e))
        return []


def _when(e: dict) -> float:
    """An entry's time, from its ISO timestamp; infinitely late when it has none (so it is never taken for old)."""
    try:
        return datetime.fromisoformat(str(e.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return float("inf")


# ---------- Codex ----------

_CODEX = {"completed": "done_candidate", "interrupted": "interrupted", "failed": "failed"}


class CodexEnds:
    """Turn ends from the Codex app-server's notifications on one thread. A server request (it has an id) is never one.
    A turn id is unique only within one app-server process: after a restart (it updates itself) an id may come again,
    so ids are kept per connection (`new_link`), and an event's turn id names the connection after the first."""

    def __init__(self, thread_id: str):
        self.thread = thread_id
        self.link = 0  # how many times the link to the app server was made again
        self.seen = _Seen()
        self.open: bool | None = None
        self.closed = False
        self.turn: str | None = None

    def message(self, method: str, params, request_id) -> list[tuple[str, str]]:
        if request_id is not None or not isinstance(params, dict):
            return []
        thread = params.get("threadId") or (params.get("thread") or {}).get("id")
        if thread != self.thread:
            return []
        if method == "turn/started":
            self.open, self.turn = True, str((params.get("turn") or {}).get("id") or "") or None
        elif method == "turn/completed":
            return self.turn_over(params.get("turn") or {})
        elif method == "thread/closed":
            self.closed = True
        elif method == "thread/status/changed":
            status = (params.get("status") or {}).get("type")
            if status == "notLoaded":
                self.closed = True
            elif status == "active":
                self.open = True
        return []

    def new_link(self) -> None:
        self.link += 1

    def turn_over(self, turn: dict) -> list[tuple[str, str]]:
        kind, turn_id = _CODEX.get(turn.get("status")), str(turn.get("id") or "")
        if self.link and turn_id:
            turn_id = f"{turn_id}@{self.link}"
        if not kind or not turn_id or not self.seen.add(turn_id):
            return []
        self.open, self.turn = False, None
        return [(turn_id, kind)]


# ---------- OpenCode ----------

_OPENCODE = {"session.execution.succeeded": "done_candidate", "session.execution.failed": "failed",
             "session.execution.interrupted": "interrupted"}
_OUTCOME = {"succeeded": "done_candidate", "failed": "failed", "interrupted": "interrupted"}


class OpenCodeEnds:
    """Turn ends from OpenCode's event stream for one session: the end of each execution (one per busy period)."""

    def __init__(self, session_id: str):
        self.session = session_id
        self.partial: dict[str, bool] = {}  # a `partial` end's id -> a subagent still runs, or it cannot be told
        self.seen = _Seen()
        self.open: bool | None = None
        self.closed = False

    def held(self, turn_id: str) -> bool | None:
        return self.partial.pop(turn_id, None)

    def event(self, event) -> list[tuple[str, str]]:
        data = event.get("data") if isinstance(event, dict) and isinstance(event.get("data"), dict) else {}
        if data.get("sessionID") != self.session:
            return []
        kind = event.get("type")
        if kind == "session.execution.started":
            self.open = True
            return []
        if kind not in _OPENCODE:
            return []
        if kind == "session.execution.interrupted" and data.get("reason") == "shutdown":
            return []  # the service stopped; the run resumes when it is back
        durable = event.get("durable") if isinstance(event.get("durable"), dict) else {}
        turn_id = str(event.get("id") or f"seq-{durable.get('seq')}")
        if not self.seen.add(turn_id):
            return []
        self.open = False
        return [(turn_id, _OPENCODE[kind])]

    def idle(self, at_ms: float, outcome: str) -> list[tuple[str, str]]:
        """An end the stream missed (it does not replay), read from the session: its last idle time and outcome."""
        kind, turn_id = _OUTCOME.get(outcome), f"idle-{int(at_ms)}"
        if not kind or not self.seen.add(turn_id):
            return []
        self.open = False
        return [(turn_id, kind)]


# ---------- the follower ----------

class _Track:
    ends = None  # ClaudeEnds | CodexEnds | OpenCodeEnds, once its watcher runs


class _Hold:
    """Background agents run in a session, and hold its finished turns back until `until`: an hour from the first of
    them, whichever agents run. From then on each is told as it ends, until one ends with no agent running."""

    def __init__(self, until: float):
        self.until = until
        self.event: dict | None = None  # the last turn held, not told yet


class Follower:
    """Owns following when no call is up. The daemon calls `update` each round with the reasons it computes (night,
    hold); a handoff is armed and dropped with `want` and `drop`. Listeners get each turn_end event."""

    def __init__(self, clock: Callable[[], float] = time.time, feed=None):
        self.clock = clock
        self.feed = feed
        self._listeners: list[Callable[[dict], None]] = []
        self._armed: dict[str, set[str]] = {}  # session id -> its handoff reasons
        self._ends: dict[str, list[asyncio.Task]] = {}  # session id -> its light watcher
        self._stores: dict[str, dict] = {"full": {}, "approvals": {}}
        self._refused: dict[str, str] = {}  # session id -> why its watcher stopped by itself, in words to say
        # The inbox's: `(session, outcome, turn_end event)` for each turn's end, outcome "finished", "failed" or None.
        self.turn_over: Callable[[object, str | None, dict], None] = lambda session, outcome, event: None
        self._heard: dict[str, float] = {}  # session id -> up to when its turn ends were heard; a key: the inbox's
        self._last: dict[str, str] = {}  # session id -> the last turn end told, for a watcher that begins again
        self._tracks: dict[str, _Track] = {}  # session id -> what its watcher knows
        self._held: dict[str, _Hold] = {}  # session id -> its turns that background agents hold back
        self._locked: dict[str, float] = {}  # Codex thread a plain `codex` holds -> when to ask for it again
        self._streams: dict[int, _Stream] = {}  # an OpenCode service (its id()) -> its one event stream here

    def listen(self, callback: Callable[[dict], None]) -> None:
        self._listeners.append(callback)

    def following(self, session_id: str) -> bool:
        """Its turn ends are followed now."""
        return any(not t.done() for t in self._ends.get(session_id, ()))

    def refused(self, session_id: str) -> str | None:
        """Why a handoff on this session is not followed although it was asked for, in words to say; else None."""
        return self._refused.get(session_id)

    def turn_runs(self, session_id: str) -> bool:
        """A turn is known to run in it now."""
        track = self._tracks.get(session_id)
        return bool(track and track.ends and track.ends.open)

    def hears(self, session_id: str) -> bool:
        """`turn_over` is told each turn of this session that ends from now on: nobody else may count them."""
        return session_id in self._heard

    def follow(self, session) -> None:
        """Follow a session for the inbox from now on: the daemon's when one registers, and each round (`update`)."""
        sid = session.id
        if self.following(sid) and sid in self._heard or followable(session) is not None \
                or self.clock() < self._locked.get(sid, 0.0) or not session.alive():
            return  # one that went was told of as it went
        self._heard.setdefault(sid, self.clock())
        if not self.following(sid):
            self._ends[sid] = [asyncio.create_task(self._follow_ends(session))]

    def _poll(self, session_id: str) -> float:
        return POLL_SECS if session_id in self._armed else INBOX_POLL_SECS

    async def want(self, session, reason: str = "handoff") -> str | None:
        """Follow this session's turn ends. Returns None, or the words that say why it cannot be followed."""
        if reason != "handoff":
            raise ValueError(f"{reason}: the daemon's own reasons come through update()")
        why = followable(session) or await _locked(session)
        if why:
            self._refused[session.id] = why
            return why
        self._refused.pop(session.id, None)
        self._armed.setdefault(session.id, set()).add(reason)
        if not self.following(session.id):
            self._ends[session.id] = [asyncio.create_task(self._follow_ends(session))]
        return None

    async def drop(self, session_id: str, reason: str = "handoff") -> None:
        reasons = self._armed.get(session_id)
        if reasons is not None:
            reasons.discard(reason)
            if not reasons:
                self._armed.pop(session_id)
        if session_id not in self._armed and session_id not in self._heard:
            await _stop(self._ends, session_id)

    async def update(self, sessions: dict, reasons: dict, call_up: bool = False, stores: dict | None = None,
                     feed=None) -> None:
        """Start and stop what each session's reasons need. `stores` are the daemon's own task maps (its night and
        approvals watchers), so what it reads of them stays true. A night shift beats a hold (its watcher brings the
        requests too); a call stops both, its workers follow from there. The inbox's watcher runs on through a call."""
        from pointe import harnesses

        stores = self._stores if stores is None else stores
        full, approvals = stores.setdefault("full", {}), stores.setdefault("approvals", {})
        want_full, want_approvals = set(), set()
        for sid, why in ({} if call_up else reasons).items():
            if sid in sessions and ("night" in why or "chat" in why):
                want_full.add(sid)
            elif sid in sessions and "hold" in why:
                want_approvals.add(sid)
        for store, wanted in ((full, want_full), (approvals, want_approvals)):
            for sid in [s for s in store if s not in wanted]:
                await _stop(store, sid)
        for sid in want_full - set(full):
            session = sessions[sid]
            if not session.followed:  # not beside a call's worker or a follower still stopping
                full[sid] = [asyncio.create_task(c) for c in harnesses.of(session).watch(session, feed or self.feed)]
        for sid in want_approvals - set(approvals):
            session = sessions[sid]
            coroutines = harnesses.of(session).watch_approvals(session)
            if coroutines:
                approvals[sid] = [asyncio.create_task(c) for c in coroutines]
                logger.info(f"{session.name}: its permission requests are followed with no call (approvals only)")
        inbox = {sid for sid, why in reasons.items() if sid in sessions and "inbox" in why}
        for sid in [s for s in self._ends if s not in sessions or s not in self._armed and s not in inbox]:
            await _stop(self._ends, sid)  # before it is no longer heard: the stop reads what its record still holds
        for sid in [s for s in self._heard if s not in inbox]:
            del self._heard[sid]
            self._held.pop(sid, None)
            self._last.pop(sid, None)
        for sid, hold in self._held.items():
            if hold.event and self.clock() >= hold.until and not self.turn_runs(sid):  # else that turn's end is told
                event, hold.event = hold.event, None
                self._tell(sessions[sid], "finished", event)
        for sid in inbox & set(sessions):  # one may have left meanwhile
            self.follow(sessions[sid])
        for sid in [s for s in self._armed if s in sessions and not self.following(s)]:
            if followable(sessions[sid]) is None:
                self._ends[sid] = [asyncio.create_task(self._follow_ends(sessions[sid]))]

    def _emit(self, session, harness: str, turn_id: str, kind: str, certain: bool = False,
              exited: bool | None = None, ends=None, at: float = float("inf")) -> None:
        """`certain`: the harness itself said the turn ended (not an end_turn and a wait). `exited`: the session went
        with the turn open, and whether its final answer was there. A handoff is told `failed`; for the inbox a closed
        terminal is no failure, and an answered turn is a finished one. `at`: when it ended, if known."""
        event = turn_end(session.id, turn_id, harness, kind, min(self.clock(), at),
                         "send" if certain and kind == "done_candidate" else "tell_only")
        logger.info(f"{session.name}: turn {kind}")
        for listener in list(self._listeners):
            try:
                listener(event)
            except Exception:
                logger.exception("a turn_end listener failed")
        if session.id in self._heard:
            outcome, hold = {"done_candidate": "finished", "failed": "failed"}.get(kind), None
            self._heard[session.id], self._last[session.id] = self.clock(), turn_id
            if exited is not None:
                outcome = "finished" if exited else None
            elif kind == "partial" and ends is not None and (held := ends.held(turn_id)) is not None:
                hold = self._held.setdefault(session.id, _Hold(self.clock() + HELD_SECS)) if held else None
                if hold and self.clock() < hold.until:
                    hold.event = event
                else:
                    outcome = "finished"
                    if hold:
                        hold.event = None  # this one stands for it
            if outcome == "finished" and not hold:  # a turn that failed or was stopped leaves the one before it held
                self._held.pop(session.id, None)
            self._tell(session, outcome, event)

    def _tell_held(self, session) -> None:
        """The session's process went, and its agents with it: the turn they held back is over."""
        hold = self._held.pop(session.id, None)
        if hold and hold.event:
            self._tell(session, "finished", hold.event)

    def _tell(self, session, outcome: str | None, event: dict) -> None:
        try:
            self.turn_over(session, outcome, event)
        except Exception:
            logger.exception("the inbox was not told of a turn's end")

    async def _follow_ends(self, session) -> None:
        """The light watcher of one session, and its exit: an exit before its turn ended is `failed`."""
        from pointe import harnesses

        adapter = harnesses.of(session)
        watch = {"claude-code": self._claude, "codex": self._codex, "opencode": self._opencode}.get(adapter.name)
        if watch is None:
            return
        track, told = _Track(), False
        self._tracks[session.id] = track
        body = asyncio.create_task(watch(session, adapter, track))
        try:
            while not body.done():
                await asyncio.wait({body}, timeout=max(ALIVE_EVERY_SECS, self._poll(session.id)))
                ends = track.ends
                if body.done() or ends is None:
                    continue
                if not adapter.alive(session) or ends.closed:
                    if _link_down(session):
                        continue  # a node offline: nothing is known of its turn until the link is back
                    body.cancel()  # it reads what the record still holds
                    await asyncio.gather(body, return_exceptions=True)
                    told = True
                    if ends.open is not False:
                        turn = getattr(ends, "turn", None) or f"exit-{int(self.clock() * 1000)}"
                        self._emit(session, adapter.name, turn, "failed", exited=getattr(ends, "answered", False))
                    self._tell_held(session)
                    return
            if body.exception():
                logger.warning(f"{session.name}: following its turn ends stopped: {type(body.exception()).__name__}")
        finally:
            body.cancel()
            await asyncio.gather(body, return_exceptions=True)
            if self._tracks.get(session.id) is track:
                del self._tracks[session.id]
            # Taken off as it exited, before the check above saw it: an answered turn is a finished one. The watch on
            # it was already told that the session left.
            if not told and session.id in self._heard and not adapter.alive(session) and not _link_down(session):
                if getattr(track.ends, "answered", False):
                    self._held.pop(session.id, None)
                    self._tell(session, "finished", turn_end(session.id, f"exit-{int(self.clock() * 1000)}", adapter.name,
                                                             "done_candidate", self.clock(), "tell_only"))
                self._tell_held(session)

    async def _claude(self, session, adapter, track: _Track) -> None:
        ends = track.ends = ClaudeEnds()
        path, f, asked = None, None, 0.0
        heard = self._heard.get(session.id)  # up to when the record it writes now was known to be read
        # A node's clock is not this one, and its pid is a process there: neither says anything of an entry's time here
        local = not getattr(session, "machine", None)

        def given(some: list[tuple[str, str]]) -> None:
            for turn_id, kind in some:
                at = ends.when(turn_id)
                self._emit(session, adapter.name, turn_id, kind, ends.durations is True, ends=ends,
                           at=at if local else float("inf"))

        def read() -> bool:
            """Takes the record's next line. False: nothing new, or a line still being written."""
            start = f.tell()
            raw = f.readline()
            if not raw.endswith(b"\n"):
                f.seek(start)
                return False
            try:
                entry = json.loads(raw)
            except ValueError:
                return True
            given(ends.entry(entry, self.clock(), key=f"{path}:{start}"))
            return True

        try:
            while True:
                if time.monotonic() - asked > REPOINT_SECS or f is None:
                    asked = time.monotonic()
                    now = adapter.transcript_path(session)
                    if now != path and f is not None:
                        while read():
                            pass
                        given(ends.moved())
                        f.close()
                        f = None
                    elif f is not None:
                        heard = self.clock()
                    path = now
                if f is None:
                    if not path or not Path(path).exists():
                        await asyncio.sleep(self._poll(session.id))
                        continue
                    opened = open(path, "rb")
                    try:
                        past = await asyncio.to_thread(_tail_entries, opened)
                    except BaseException:
                        opened.close()
                        raise
                    # What came since its ends were last heard is news: a turn can be over before its record is found
                    new = next((i for i, (_, e) in enumerate(past)
                                if local and heard is not None and heard < _when(e) < float("inf")), len(past))
                    ends.history([e for _, e in past[:new]], alive_since=_began(session.pid) if local else None)
                    f = opened
                    for at, e in past[new:]:
                        given(ends.entry(e, self.clock(), key=f"{path}:{at}"))
                    past = None  # megabytes, and this runs for as long as the session
                if session.id in self._heard:
                    self._heard[session.id] = self.clock()
                if not read():
                    given(ends.tick(self.clock()))
                    await asyncio.sleep(self._poll(session.id))
        finally:
            if f is not None:
                while read():  # stopped, or its session went: what it wrote last is still told
                    pass
                f.close()

    async def _codex(self, session, adapter, track: _Track) -> None:
        from pointe.harnesses.codex import RpcError

        link = adapter.link
        ends = track.ends = CodexEnds(session.id)
        got: asyncio.Queue = asyncio.Queue()
        heard = self._heard.get(session.id)

        async def listener(method, params, request_id):
            for end in ends.message(method, params, request_id):
                got.put_nowait(end)

        async def resumed():
            ends.new_link()  # a new app-server connection, maybe a new process: its turn ids start afresh
            try:
                await self._codex_resume(session, link, ends, got)
            except RpcError as e:
                if "active writer" in str(e):
                    self._lock_out(session)
                    got.put_nowait(None)
                else:
                    logger.info(f"{session.name}: not resumed for its turn ends after a reconnect (RpcError)")
            except Exception as e:
                logger.info(f"{session.name}: not resumed for its turn ends after a reconnect ({type(e).__name__})")

        link.listeners.append(listener)
        link.reconnected.append(resumed)
        try:
            while True:
                try:
                    await link.ensure()
                    await self._codex_resume(session, link, ends, got)
                    if heard is not None:  # a turn can be over before the thread was subscribed to
                        listed = await link.request("thread/turns/list", {"threadId": session.id, "limit": 5})
                        last = self._last.get(session.id, "").split("@")[0]  # `heard` is cut to Codex's whole seconds
                        for turn in reversed([t for t in listed.get("data") or [] if isinstance(t, dict)
                                              and (t.get("completedAt") or 0) >= int(heard) and t.get("id") != last]):
                            for end in ends.turn_over(turn):
                                got.put_nowait(end)
                    break
                except RpcError as e:
                    if "active writer" in str(e):
                        self._lock_out(session)
                        return
                    await asyncio.sleep(RETRY_SECS)
                except (ConnectionError, OSError, asyncio.TimeoutError):
                    await asyncio.sleep(RETRY_SECS)
            while (end := await got.get()) is not None:
                self._emit(session, adapter.name, *end, certain=True)
        finally:
            link.listeners.remove(listener)
            link.reconnected.remove(resumed)

    def _lock_out(self, session) -> None:
        """A plain `codex` holds the thread: no end can be read. The handoff is dropped and says why, rather than
        looking armed while nothing is followed, or asking again each round."""
        self._refused[session.id] = CODEX_LOCKED
        self._armed.pop(session.id, None)
        self._heard.pop(session.id, None)
        self._locked[session.id] = self.clock() + LOCKED_RETRY_SECS
        logger.info(f"{session.name}: a plain codex holds its thread; its turn ends are not followed")

    @staticmethod
    async def _codex_resume(session, link, ends: CodexEnds, got: asyncio.Queue) -> None:
        """Subscribe to the thread (`thread/resume`, which names Pointe as the thread's client). A
        turn that was running when the link went down and runs no more is read once from its turns, also when the
        thread runs another turn now."""
        answer = await link.request("thread/resume", {"threadId": session.id, "excludeTurns": True})
        active = ((answer.get("thread") or {}).get("status") or {}).get("type") == "active"
        if ends.open:
            listed = await link.request("thread/turns/list", {"threadId": session.id, "limit": 5})
            turns = [t for t in listed.get("data") or [] if isinstance(t, dict) and t.get("status") != "inProgress"]
            turns.sort(key=lambda t: (t.get("startedAt") or 0, str(t.get("id"))))
            mine = [t for t in turns if ends.turn and t.get("id") == ends.turn]
            if not mine and not active and not ends.turn:  # which turn it was is not known: the last one that ended
                mine = turns[-1:]
            for turn in mine:
                for end in ends.turn_over(turn):
                    got.put_nowait(end)
        if active:
            ends.open = True

    async def _opencode(self, session, adapter, track: _Track) -> None:
        import aiohttp

        ends = track.ends = OpenCodeEnds(session.id)
        service = adapter.service
        jobs = adapter.version is not None and adapter.version >= OPENCODE_JOBS_FROM
        heard = self._heard.get(session.id)
        idle = await _opencode_idle(service, session.id)
        last = idle[0] if idle else None  # when the last end known here was, in OpenCode's own ms
        if heard is not None and idle and idle[0] / 1000 > heard:  # over before the stream was read
            for turn_id, kind in ends.idle(idle[0], idle[1]):
                await self._opencode_end(session, adapter, ends, jobs, turn_id, kind)
        stream = self._streams.setdefault(id(service), _Stream(service))
        backoff, first = 1.0, True
        while True:
            if not first:
                idle = await _opencode_idle(service, session.id)
                if idle and _missed(idle, last, ends.open):
                    for turn_id, kind in ends.idle(idle[0], idle[1]):
                        await self._opencode_end(session, adapter, ends, jobs, turn_id, kind)
                if idle:
                    last = max(idle[0], last or 0.0)
            first = False
            try:
                async for event in stream.events():
                    backoff = 1.0
                    given = ends.event(event)
                    for turn_id, kind in given:
                        await self._opencode_end(session, adapter, ends, jobs, turn_id, kind)
                    if given:  # after a drop, the session's idle time is this end's: not a missed one
                        at = event.get("created")
                        last = float(at) if isinstance(at, (int, float)) else self.clock() * 1000
            except (aiohttp.ClientError, ConnectionError, OSError, asyncio.TimeoutError) as e:
                logger.info(f"{session.name}: OpenCode's event stream dropped ({type(e).__name__}); reconnecting")
                service.forget_url()
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)

    async def _opencode_end(self, session, adapter, ends: OpenCodeEnds, jobs: bool, turn_id: str, kind: str) -> None:
        if kind == "done_candidate" and jobs and (running := await _opencode_jobs(adapter.service, session.id)) != []:
            kind = "partial"
            ends.partial[turn_id] = running is None or any(job.get("kind") == "subagent" for job in running)
        self._emit(session, adapter.name, turn_id, kind, certain=True, ends=ends)


async def _locked(session) -> str | None:
    """A Codex thread a plain `codex` holds cannot be followed: asked once when a handoff is armed, in words."""
    from pointe import harnesses

    adapter = harnesses.of(session)
    if adapter.name != "codex":
        return None
    from pointe.harnesses.codex import RpcError

    try:
        await adapter.link.ensure()
        await adapter.link.request("thread/resume", {"threadId": session.id, "excludeTurns": True})
    except RpcError as e:
        return CODEX_LOCKED if "active writer" in str(e) else None
    except (ConnectionError, OSError, asyncio.TimeoutError):
        return None  # not reachable now: the watcher keeps trying
    return None


def _link_down(session) -> bool:
    """A session on another machine whose node's link is down: its record stops moving, and its end is not known."""
    if not getattr(session, "machine", None):
        return False
    from pointe import sessions

    return not sessions.online(session)


async def _stop(store: dict, session_id: str) -> None:
    tasks = store.pop(session_id, [])
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=STOP_SECS)


def _began(pid) -> float | None:
    """When a process started (epoch seconds), read from the kernel with no child process; None when it cannot be
    told, and then nothing is taken for over."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        if sys.platform == "darwin":
            import ctypes

            info = ctypes.create_string_buffer(136)  # struct proc_bsdinfo
            got = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(pid, 3, ctypes.c_uint64(0), info, 136)  # PROC_PIDTBSDINFO
            if got != 136:
                return None
            sec, usec = struct.unpack_from("<QQ", info.raw, 120)  # pbi_start_tvsec, pbi_start_tvusec
            return sec + usec / 1e6
        ticks = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])  # field 22, starttime
        boot = next(float(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime "))
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration, AttributeError):
        return None


def _tail_entries(f) -> list[tuple[int, dict]]:
    """The last TAIL_BYTES of the record up to its last whole line, decoded, each entry with its place in the file; the
    file is left after them. What lies before is not read: work started in the background there is not known."""
    start = max(0, f.seek(0, os.SEEK_END) - TAIL_BYTES)
    f.seek(start)
    data = f.read()
    cut = data.rfind(b"\n") + 1
    f.seek(start + cut)
    at, out = 0, []
    if start:  # the first line is cut, or whole only by chance
        at = data.find(b"\n") + 1
    for raw in data[at:cut].splitlines(keepends=True):
        try:
            entry = json.loads(raw)
        except ValueError:
            entry = None
        if isinstance(entry, dict):
            out.append((start + at, entry))
        at += len(raw)
    return out


class _Stream:
    """One connection to an OpenCode service's event stream for all its sessions followed here: the client has 100, and
    the approvals watcher takes one for each session."""

    def __init__(self, service) -> None:
        self.service = service
        self._readers: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None

    async def events(self):
        """The service's events from now on; ends, or raises, as the connection does."""
        mine: asyncio.Queue = asyncio.Queue()
        self._readers.add(mine)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._read())
        try:
            while not isinstance(got := await mine.get(), _Dropped):
                yield got
            if got.why is not None:
                raise got.why
        finally:
            self._readers.discard(mine)
            if not self._readers:
                self._task.cancel()

    async def _read(self) -> None:
        why = None
        try:
            async for event in self.service.events():
                for reader in self._readers:
                    reader.put_nowait(event)
        except Exception as e:
            why = e
        finally:
            for reader in self._readers:
                reader.put_nowait(_Dropped(why))


class _Dropped:
    def __init__(self, why: Exception | None) -> None:
        self.why = why


async def _opencode_idle(service, session_id: str) -> tuple[float, str, float | None] | None:
    """The session's last end, as OpenCode keeps it: (time.idle in ms, outcome, time.busy in ms or None), or None when
    it does not say. A busy time later than the idle one means a run is on now."""
    try:
        got = await service.call("GET", f"/api/session/{session_id}", timeout=5)
    except Exception:
        return None
    data = (got or {}).get("data") or {}
    times = data.get("time") or {}
    at, outcome, busy = times.get("idle"), data.get("outcome"), times.get("busy")
    if not isinstance(at, (int, float)) or not outcome:
        return None
    return float(at), str(outcome), float(busy) if isinstance(busy, (int, float)) else None


def _missed(idle: tuple[float, str, float | None], last: float | None, was_open: bool | None) -> bool:
    """The session's last end is one the stream did not give. `last`: when the last end known was. A later idle time
    counts only when a run also began since: the time of an end already given can be written a little later."""
    at, _, busy = idle
    if busy is not None and busy > at:
        return False  # a run is on: nothing ended
    if last is None:
        return bool(was_open)
    return at > last and (busy is None or busy >= last)


async def _opencode_jobs(service, session_id: str) -> list[dict] | None:
    """Background jobs of the session (and its subagents) still running, each with its `kind` (shell, subagent, image or
    codemode). None when it cannot be told: not done."""
    query = urllib.parse.urlencode({"sessionID": session_id, "status": "running", "descendants": "true"})
    try:
        got = await service.call("GET", f"/api/experimental/job?{query}", timeout=5)
    except Exception:
        return None
    return [job for job in (got or {}).get("data") or [] if isinstance(job, dict)]
