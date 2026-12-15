"""Codex CLI: its shared app-server daemon, which a TUI started with `codex --remote unix:// -C "$PWD"` also uses, so the
voice drives the thread the user is typing in. A plain `codex` runs its app-server inside its own process and holds the
thread's writer lock: it cannot be joined, and joining says how to start it instead.

Protocol (Codex 0.160+, JSON-RPC 2 over a WebSocket on the Unix socket ~/.codex/app-server-control/
app-server-control.sock): initialize + initialized; thread/loaded/list and thread/list {cwd} to find the thread;
thread/resume {threadId, excludeTurns} to subscribe to its events. Watch: turn/started, item/completed, turn/completed
filtered by threadId; history and final answers from thread/turns/list (full items), mirrored into a transcript in
Claude Code's JSONL shape so reports, notes and the record work unchanged. Send: turn/start when idle, turn/steer
{expectedTurnId} during a turn. Approvals: the server's item/commandExecution/requestApproval and
item/fileChange/requestApproval go through the daemon's permission flow, answered with a decision Codex offered;
serverRequest/resolved means the TUI answered first. Side questions: an ephemeral, read-only fork answers.
The daemon updates itself and restarts when idle: the connection comes back and the thread is resumed again.

With no call up, `watch_approvals` subscribes to the thread for its approval requests only, so they can wait for the
user's screens (docs/features/inbox.md, hold without a call). Checked against Codex 0.160.0's source (openai/codex at
rust-v0.160.0): an approval request goes to every subscribed client with one id, so the TUI draws its own prompt while Pointe has it; the first answer wins and every subscriber gets
serverRequest/resolved (an interrupt resolves it too); a pending request has no timeout; thread/resume sends the
requests still pending to the client that resumes.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import NamedTuple

from loguru import logger

from .base import HOST, Harness, StartError, refuse_bypass

CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
GONE_AFTER_SECS = 60.0  # the daemon unreachable this long, or the thread closed: it is off the voice
START_HINT = 'start Codex with `codex --remote unix:// -C "$PWD"` (alias codex to it), then join again'
# Held with no call from this version: the control socket and `codex --remote unix://` (0.131.0) on top of approvals
# sent to every subscriber and serverRequest/resolved (0.107.0).
HOLDS_FROM = (0, 131, 0)
LOCAL_ENVIRONMENT = "local"  # Codex's id for the environment of the machine its daemon runs on
LOCKED_RETRY_SECS = 60.0  # a thread inside a plain `codex` is tried again this often (it may be restarted with --remote)
_SHELL = re.compile(r"^/bin/(?:z|ba)?sh -l?c '(.*)'$", re.S)
# What an approval request may carry and still be what its card says: ids, times, the command and its folder, the
# reason, Codex's own display hints, and offers Pointe never takes (an amendment, a session-wide yes). Anything else a
# yes might grant is shown on the card, and the request then takes a tap (guards.readable_request).
_COMMAND_FIELDS = {"threadId", "turnId", "itemId", "approvalId", "startedAtMs", "command", "commandActions", "cwd",
                   "reason", "availableDecisions", "proposedExecpolicyAmendment", "proposedNetworkPolicyAmendments"}
_FILE_FIELDS = {"threadId", "turnId", "itemId", "startedAtMs", "grantRoot", "reason"}


class Ask(NamedTuple):
    """A request from the daemon, named by the connection it came on: Codex numbers its requests from 0 in each
    process, so after the daemon restarts the same number is another request."""

    epoch: int
    id: object


def control_socket() -> Path:
    return Path(os.environ.get("CODEX_CONTROL_SOCKET", CODEX_HOME / "app-server-control" / "app-server-control.sock"))


class RpcError(Exception):
    pass


class Connection:
    """One JSON-RPC link to the Codex daemon, shared by every Codex session on the voice. Reconnects when the daemon
    restarts, and tells its listeners so they resume their threads."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self._socket = None
        self._ids = itertools.count(1000)
        self._waiting: dict[int, asyncio.Future] = {}
        self._reader: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.listeners: list = []  # async callables (method, params, request_id | None)
        self.reconnected: list = []  # async callables run after each new connection
        self.down_since: float | None = None
        self.version: tuple[int, ...] | None = None  # the daemon's, from `initialize`: None until connected once
        self.epoch = 0  # one more for each new connection: an Ask from an older one is gone
        self._closing = False

    @property
    def up(self) -> bool:
        return self._socket is not None

    async def ensure(self) -> None:
        async with self._lock:
            if self._socket is not None:
                return
            from websockets.asyncio.client import unix_connect

            path = str(self.path or control_socket())
            self._socket = await unix_connect(path, uri="ws://localhost/", max_size=None, open_timeout=5)
            self.epoch += 1
            self._reader = asyncio.create_task(self._read(self._socket, self.epoch))
            hello = await self.request("initialize", {"clientInfo": {"name": "pointe", "version": "1.0.0"},
                                                      "capabilities": {"experimentalApi": True}})
            self.version = version_of(hello.get("userAgent"))
            await self._send({"jsonrpc": "2.0", "method": "initialized"})
            self.down_since = None
        for again in list(self.reconnected):
            asyncio.create_task(again())

    async def _send(self, message: dict) -> None:
        if self._socket is None:
            raise ConnectionError("the Codex daemon is not connected")
        await self._socket.send(json.dumps(message))

    async def request(self, method: str, params: dict, timeout: float = 30) -> dict:
        request_id = next(self._ids)
        answer = asyncio.get_running_loop().create_future()
        self._waiting[request_id] = answer
        try:
            await self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
            return await asyncio.wait_for(answer, timeout)
        finally:
            self._waiting.pop(request_id, None)

    async def reply(self, asked: Ask, result: dict) -> None:
        """The answer to a request, on the connection it came on only: on a newer one its number is another request."""
        if not isinstance(asked, Ask) or asked.epoch != self.epoch:
            raise ConnectionError("that request is gone: the Codex daemon it came from is not this one")
        await self._send({"jsonrpc": "2.0", "id": asked.id, "result": result})

    async def _read(self, socket, epoch: int) -> None:
        try:
            async for raw in socket:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if "method" in message:  # a notification, or a request from the server (it has an id)
                    params = message.get("params") or {}
                    asked = Ask(epoch, message["id"]) if message.get("id") is not None else None
                    if message["method"] == "serverRequest/resolved" and isinstance(params, dict):
                        params = {**params, "requestId": Ask(epoch, params.get("requestId"))}
                    for listener in list(self.listeners):
                        asyncio.create_task(listener(message["method"], params, asked))
                elif message.get("id") in self._waiting:
                    future = self._waiting[message["id"]]
                    if not future.done():
                        if "error" in message:
                            future.set_exception(RpcError(str((message["error"] or {}).get("message") or message["error"])))
                        else:
                            future.set_result(message.get("result") or {})
        except Exception as e:
            if not self._closing:
                logger.info(f"Codex daemon link dropped ({type(e).__name__})")
        finally:
            if self._socket is socket:
                self._socket = None
                self.down_since = time.time()
                for future in self._waiting.values():
                    if not future.done():
                        future.set_exception(ConnectionError("the Codex daemon went away"))

    async def close(self) -> None:
        self._closing = True
        if self._socket is not None:
            await self._socket.close()


def command_text(command: str) -> str:
    """What runs, without the shell wrapper Codex adds: `/bin/zsh -lc 'touch x'` is `touch x`."""
    found = _SHELL.match(command.strip())
    return found.group(1).replace("'\\''", "'") if found else command


def tool_request(method: str, params: dict) -> tuple[str, dict] | None:
    """A Codex approval request as the daemon's (tool name, tool input): the card and the action digest show it, and
    the read-out allowlist applies. Everything a yes grants beyond the command is in it (the network, input to a
    running command, a sandbox grant, another environment, and any field this adapter does not know, by its own name).
    None for kinds the voice does not answer (permission grants): the TUI asks for those."""
    if method == "item/commandExecution/requestApproval":
        asked = {"command": command_text(str(params.get("command") or "")), "description": str(params.get("reason") or "")}
        network = params.get("networkApprovalContext")
        if isinstance(network, dict) and network.get("host"):
            asked["network"] = f"{network.get('protocol') or 'network'}://{network['host']}"
        if params.get("kind") not in (None, "command"):
            asked["kind"] = str(params["kind"])  # "writeStdin": input typed into a command that already runs
        if params.get("additionalPermissions"):  # a sandbox grant for this command: folders it may write, the network
            asked["permissions"] = params["additionalPermissions"]
        # Codex names the environment on every command approval, "local" for this Mac's own (0.160.0:
        # core/src/tools/approvals.rs, exec-server/src/environment.rs): only another one is shown, and takes a tap.
        if params.get("environmentId") not in (None, "", LOCAL_ENVIRONMENT):
            asked["environment"] = str(params["environmentId"])
        known = _COMMAND_FIELDS | {"networkApprovalContext", "kind", "additionalPermissions", "environmentId"}
        return "Bash", {**asked, **_unknown(params, known)}
    if method == "item/fileChange/requestApproval":  # names no file: never read out as one, so a tap answers it
        return "Codex file change", {"grant_root": str(params.get("grantRoot") or ""),
                                     "description": str(params.get("reason") or "Change files"),
                                     **_unknown(params, _FILE_FIELDS)}
    return None


def _unknown(params: dict, known: set) -> dict:
    """Fields of a newer Codex this adapter does not know, by their own names, when they say anything: shown, never
    dropped, since a yes may grant what they say."""
    return {k: v for k, v in params.items() if k not in known and v not in (None, "", [], {}, False)}


def retry_after(attempt: int) -> float:
    """How long to wait before trying again after `attempt` failures in a row: 3 s, doubling, at most a minute."""
    return min(3.0 * 2 ** attempt, 60.0)


def decision(verdict: str, offered: list) -> str | None:
    """A decision Codex offered: accept for a yes; decline (the turn goes on) or cancel for a no."""
    plain = [d for d in offered or ["accept", "decline", "cancel"] if isinstance(d, str)]
    wanted = ["accept"] if verdict == "allow" else ["decline", "cancel"]
    return next((d for d in wanted if d in plain), None)


def mirror_lines(turn: dict) -> list[dict]:
    """A finished Codex turn as Claude Code transcript entries, for the existing follower."""
    out, finals = [], []
    stamp = turn.get("completedAt") or turn.get("startedAt")
    for item in turn.get("items") or []:
        base = {"cxItemID": item.get("id"), "timestamp": stamp}
        kind = item.get("type")
        if kind == "userMessage":
            text = " ".join(str(c.get("text") or "") for c in item.get("content") or [] if c.get("type") == "text").strip()
            if text:
                out.append({**base, "type": "user", "message": {"role": "user", "content": text}})
        elif kind == "commandExecution":
            out.append({**base, "type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": str(item.get("id")), "name": "Bash",
                 "input": {"command": command_text(str(item.get("command") or ""))}}]}})
            if item.get("aggregatedOutput") is not None and item.get("status") != "declined":  # what it printed: tests show
                out.append({**base, "type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": str(item.get("id")), "content": str(item["aggregatedOutput"]),
                     "is_error": item.get("exitCode") not in (0, None)}]}})
        elif kind == "fileChange":
            changes = item.get("changes") or []
            applied = item.get("status") in (None, "completed")  # a declined change never reached the files
            files = [str(c.get("path")) for c in changes if isinstance(c, dict) and c.get("path")] if applied else []
            out.append({**base, "type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "name": "Edit", "input": {"changes": len(changes), **({"files": files} if files else {})}}]}})
        elif kind == "agentMessage" and str(item.get("text") or "").strip():
            finals.append((base, str(item["text"]).strip()))
    for i, (base, text) in enumerate(finals):
        last = i == len(finals) - 1 and turn.get("status") == "completed"
        out.append({**base, "type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}],
                                                             **({"stop_reason": "end_turn"} if last else {})}})
    return out


class Codex(Harness):
    name = "codex"
    label = "codex"
    agent = "Codex"
    approvals = True
    interrupts = "now"  # turn/interrupt
    side_questions = True
    attach = True
    starts = True
    permission_deadline = 600.0

    def __init__(self, connection: Connection | None = None):
        self.link = connection or Connection()
        self.link.listeners.append(self._on_message)
        self.link.reconnected.append(self._resume_all)
        self._sessions: dict[str, object] = {}  # thread id -> session, while watched
        self._seen: dict[str, set[str]] = {}
        self._active_turn: dict[str, str | None] = {}
        self._resolved: set = set()
        self._closed: set[str] = set()
        self._changed: dict[str, asyncio.Event] = {}
        self._approving: dict[str, object] = {}  # thread id -> session, followed for its approvals only (no call)
        self._asking: set = set()  # approval requests being put to the user now (a resume sends pending ones again)
        self._let_go: dict[str, set] = {}  # thread id -> requests the voice let go: left to the TUI
        self._epoch = 0  # the link's connection these sets are about

    @staticmethod
    def mirror_path(thread_id: str) -> Path:
        state = HOST.state_dir or Path(os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))
        return Path(state) / "harness" / "codex" / f"{thread_id}.jsonl"

    def alive(self, session) -> bool:
        if session.id in self._closed:
            return False
        down = self.link.down_since
        return down is None or time.time() - down < GONE_AFTER_SECS

    def title(self, session) -> str | None:
        return (session.harness_data or {}).get("title") or None

    def held_without_call(self, session) -> bool:
        """With no call its requests may wait for the user's screens: the TUI draws its own prompt all along and
        answers it, and its answer ends the hold (serverRequest/resolved). Only a daemon that sends both (0.131.0+)."""
        return self.link.version is not None and self.link.version >= HOLDS_FROM

    def shows_everything(self, tool_name: str, tool_input: dict) -> bool:
        """Only a plain command: a file change's request names its folder, not the change (the diff is only in the
        TUI), and a grant beyond the command (tool_request) means more than its `command` says."""
        return tool_name == "Bash" and set(tool_input) <= {"command", "description"}

    async def probe(self, session) -> None:
        try:
            await self.link.ensure()
            got = await self.link.request("thread/read", {"threadId": session.id}, timeout=5)
        except RpcError:
            self._closed.add(session.id)
            return
        except (ConnectionError, OSError, asyncio.TimeoutError):
            return
        thread = got.get("thread") or {}
        if (thread.get("status") or {}).get("type") == "notLoaded":
            self._closed.add(session.id)  # the TUI closed it
        if thread.get("name") and isinstance(session.harness_data, dict):
            session.harness_data["title"] = thread["name"]

    def join(self, argv: list[str]) -> dict:
        import argparse

        parser = argparse.ArgumentParser(prog="pointe join codex", description="Add a Codex thread to the voice: by "
                                         "default the newest one in this folder that Codex's shared daemon has loaded.")
        parser.add_argument("--thread", help="the thread's id, to join another one")
        parser.add_argument("--name", help="the name Pointe calls it by (default: the folder's name)")
        args = parser.parse_args(argv)
        if not shutil.which("codex"):
            raise SystemExit("Codex is not installed here (no codex command on the PATH). Install Codex, then join "
                             "again.")
        found = asyncio.run(pick_thread(os.getcwd(), args.thread, self.link.path))
        cwd = thread_cwd(found) or os.getcwd()
        return {"id": found["id"], "name": args.name or Path(cwd).name, "name_given": bool(args.name), "cwd": cwd,
                "transcript": str(self.mirror_path(found["id"])),
                "harness_data": {"title": found.get("name") or found.get("preview") or ""}}

    def can_start(self) -> str | None:
        return None if shutil.which("codex") else "Codex is not installed on this Mac."

    async def start(self, cwd: str, name: str, start_id: str, skip: bool = False) -> dict | None:
        """A new thread at `cwd` on the shared daemon. No approval policy or sandbox is sent: it starts as the user's
        Codex configuration says, and one that would run with no approvals and no sandbox is archived, never joined."""
        if skip:  # `skips` is False here: the daemon never asks, and a caller that does is refused
            raise StartError("Not started: Pointe never starts a session that skips its permission prompts.")
        params = {"cwd": cwd}
        refuse_bypass(json.dumps(params))
        try:
            await self.link.ensure()
            got = await self.link.request("thread/start", params)
        except RpcError as e:
            logger.info(f"Codex thread not started: {e}")
            raise StartError("Codex did not start the thread.")
        except (ConnectionError, OSError, asyncio.TimeoutError) as e:
            logger.info(f"Codex thread not started: {type(e).__name__}")
            raise StartError("Codex's shared daemon is not running. Run `codex app-server daemon start` and try again.")
        thread_id = (got.get("thread") or {}).get("id")
        if not thread_id:
            raise StartError("Codex did not start the thread.")
        if bypasses(got):
            try:
                await self.link.request("thread/archive", {"threadId": thread_id}, timeout=10)
            except Exception as e:
                logger.warning(f"Codex thread {thread_id[:12]} that bypasses was not archived: {type(e).__name__}")
            raise StartError("Not started: your Codex configuration runs threads with no approvals and no sandbox, and "
                             "Pointe never starts a session that skips its prompts.")
        try:
            await self.link.request("thread/name/set", {"threadId": thread_id, "name": name}, timeout=10)
        except Exception as e:  # the name is the voice's own anyway
            logger.info(f"Codex thread {thread_id[:12]} not named: {type(e).__name__}")
        return {"id": thread_id, "name": name, "name_given": True, "cwd": cwd,
                "transcript": str(self.mirror_path(thread_id)),
                "harness_data": {"title": name, "approval_policy": got.get("approvalPolicy"),
                                 "sandbox": sandbox_of(got.get("sandbox"))}}

    def open_hint(self, session) -> str:
        return f"codex resume {session.id} --remote unix://"

    def asks_before_acting(self, session) -> str | None:
        """From the approval policy and sandbox Codex's daemon reported when Pointe last started or resumed the thread
        (a change made in its TUI since is not seen); unknown before."""
        data = session.harness_data or {}
        return mode_of(data.get("approval_policy"), data.get("sandbox"))

    async def discover(self, since: float, cap: int) -> list:
        """The shared daemon's threads: open ones are those it has loaded (`thread/loaded/list`), recent ones the rest
        updated since `since` (`thread/list`, newest first). Sub-agent and ephemeral threads are left out. A thread
        inside a plain `codex` is not loaded here; joining it fails with Codex's own words."""
        from pointe.discovery import Found, keywords

        try:
            await self.link.ensure()
            loaded = set((await self.link.request("thread/loaded/list", {}, timeout=10)).get("data") or [])
            threads = (await self.link.request("thread/list", {"limit": max(cap, len(loaded) + cap), "sortKey": "updated_at"},
                                               timeout=10)).get("data") or []
        except (RpcError, ConnectionError, OSError, asyncio.TimeoutError) as e:
            logger.info(f"Codex threads not listed: {type(e).__name__}")
            return []
        out, recent = [], 0
        for t in threads:
            if not isinstance(t, dict) or not t.get("id") or t.get("parentThreadId") or t.get("ephemeral"):
                continue
            cwd = thread_cwd(t) or ""
            when = float(t.get("updatedAt") or t.get("recencyAt") or 0)
            state = "open" if t["id"] in loaded else "recent"
            if state == "recent" and (when < since or recent >= cap):
                continue
            recent += state == "recent"
            title = str(t.get("name") or "")
            first = " ".join(str(t.get("preview") or "").split())[:160]
            found = Found(harness=self.name, id=str(t["id"]), name=title or Path(cwd).name or "codex", cwd=cwd,
                          state=state, when=when, title=title, branch=str((t.get("gitInfo") or {}).get("branch") or ""),
                          first=first, keywords=keywords(title, first), transcript=str(self.mirror_path(str(t["id"]))),
                          name_given=bool(title), status=str((t.get("status") or {}).get("type") or ""))
            if cwd and not os.path.isdir(cwd):
                found.joinable, found.why = False, "Its folder is no longer there."
            out.append(found)
        return out

    def attach_body(self, found) -> dict:
        """What `pointe join codex --thread <id>` registers. The watch resumes the thread on the shared daemon."""
        cwd = found.cwd or os.getcwd()
        return {"id": found.id, "name": Path(cwd).name, "name_given": False, "cwd": cwd,
                "transcript": str(self.mirror_path(found.id)), "harness_data": {"title": found.title}}  # it joins by the name read back

    async def reopen(self, found, start_id: str) -> dict | None:
        """`thread/resume` on the shared daemon loads it again; then it joins as an attached thread does. A thread that
        comes back running with no approvals and no sandbox is refused, as at Start."""
        try:
            await self.link.ensure()
            got = await self.link.request("thread/resume", {"threadId": found.id, "excludeTurns": True})
        except RpcError as e:
            if "active writer" in str(e):
                raise StartError(f"That Codex thread runs inside a plain `codex`, which locks it: {START_HINT}.")
            raise StartError("Codex did not reopen the thread.")
        except (ConnectionError, OSError, asyncio.TimeoutError):
            raise StartError("Codex's shared daemon is not running. Run `codex app-server daemon start` and try again.")
        if bypasses(got):
            raise StartError("Not reopened: your Codex configuration runs that thread with no approvals and no sandbox, "
                             "and Pointe never joins a session it reopens that skips its prompts.")
        self._closed.discard(found.id)
        return self.attach_body(found)

    def watch(self, session, feed):
        from pointe.sessions import follow_transcript

        async def run():
            self._let_go.pop(session.id, None)  # a call (or a night shift) is asked again what waits in the TUI now
            self._sessions[session.id] = session
            self._changed.setdefault(session.id, asyncio.Event())
            follower = None
            try:
                failed = 0
                while session.id not in self._closed:
                    try:
                        await self.link.ensure()
                        await self._resume(session)
                        break
                    except RpcError as e:
                        if "active writer" in str(e):
                            await feed(session, f"[{self.label}: not reachable] This Codex thread runs inside a plain "
                                                f"`codex`, which locks it. Tell the user to {START_HINT}.", False)
                            self._closed.add(session.id)
                            return
                    except (ConnectionError, OSError, asyncio.TimeoutError):
                        pass
                    await asyncio.sleep(retry_after(failed))  # "no rollout found": nothing to resume before the first turn
                    failed += 1
                await self.sync(session, history=True)  # what came before goes into the record, not the feed
                follower = asyncio.create_task(follow_transcript(session, feed, lambda: None))
                while session.id not in self._closed:
                    try:
                        await asyncio.wait_for(self._changed[session.id].wait(), 10)
                    except asyncio.TimeoutError:
                        pass
                    self._changed[session.id].clear()
                    if not self.link.up:
                        try:
                            await self.link.ensure()  # the daemon restarted (it updates itself): come back
                        except (ConnectionError, OSError, asyncio.TimeoutError):
                            continue
                    await self.sync(session)
            finally:
                if follower:
                    follower.cancel()
                self._sessions.pop(session.id, None)

        return [run()]

    def watch_approvals(self, session):
        """With no call up: subscribe to the thread for its approval requests only. No mirror, no feed, nothing read
        by a model; the requests still pending come with the subscription."""

        async def run():
            self._approving[session.id] = session
            try:
                failed = 0
                while session.id not in self._closed:
                    try:
                        await self.link.ensure()
                        await self._resume(session)
                        break
                    except RpcError as e:
                        if "active writer" in str(e):  # a plain `codex` keeps its requests to itself: none reach Pointe
                            await asyncio.sleep(LOCKED_RETRY_SECS)  # until it is restarted with --remote
                            continue
                    except (ConnectionError, OSError, asyncio.TimeoutError):
                        pass
                    await asyncio.sleep(retry_after(failed))
                    failed += 1
                # Not unsubscribed when it stops: the connection is shared, and a call's watcher that takes the
                # thread over is subscribed on the same one.
                await asyncio.Event().wait()  # requests arrive through the link's listener; a reconnect resumes again
            finally:
                self._approving.pop(session.id, None)

        return [run()]

    async def _resume(self, session) -> None:
        from pointe import sessions

        got = await self.link.request("thread/resume", {"threadId": session.id, "excludeTurns": True})
        session.harness_data["approval_policy"] = got.get("approvalPolicy")  # how it asks, as its daemon runs it now
        session.harness_data["sandbox"] = sandbox_of(got.get("sandbox"))
        sessions.checked_there(session)  # what still waits in the TUI is sent again with the resume
        status = ((got.get("thread") or {}).get("status") or {}).get("type")
        if status != "active":
            self._active_turn[session.id] = None

    async def _resume_all(self) -> None:
        for session in [*self._sessions.values(), *(s for t, s in self._approving.items() if t not in self._sessions)]:
            try:
                await self._resume(session)
                if session.id in self._changed:
                    self._changed[session.id].set()  # read what happened while the link was down
            except Exception as e:
                logger.info(f"Codex thread {session.id[:12]} not resumed after a reconnect: {type(e).__name__}")

    async def sync(self, session, history: bool = False) -> None:
        """Write finished turns that are new to the mirror. With history, the first read only fills the record."""
        path = self.mirror_path(session.id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        seen = self._seen.get(session.id)
        if seen is None:
            seen = set()
            if path.exists():
                for line in path.read_text().splitlines():
                    try:
                        seen.add(json.loads(line).get("cxTurnID"))
                    except ValueError:
                        continue
            self._seen[session.id] = seen
        try:
            got = await self.link.request("thread/turns/list", {"threadId": session.id, "limit": 50, "itemsView": "full"})
        except RpcError as e:
            logger.info(f"Codex turns of {session.name} unreadable: {e}")
            return
        except (ConnectionError, OSError, asyncio.TimeoutError):
            return
        turns = sorted(got.get("data") or [], key=lambda t: (t.get("startedAt") or 0, t.get("id")))
        lines = []
        for turn in turns:
            if turn.get("id") in seen or turn.get("status") == "inProgress":
                continue  # a turn still running is read again when it completes
            seen.add(turn.get("id"))
            lines += [{**line, "cxTurnID": turn.get("id")} for line in mirror_lines(turn)]
        if lines:
            with path.open("a") as f:
                f.write("".join(json.dumps(line) + "\n" for line in lines))
            path.chmod(0o600)

    async def _on_message(self, method: str, params: dict, request_id) -> None:
        thread = params.get("threadId") or (params.get("thread") or {}).get("id")
        session = self._sessions.get(thread)
        self._new_connection()
        if method == "serverRequest/resolved":
            self._resolved.add(params.get("requestId"))
            self._answered_there(thread, params.get("requestId"))
            return
        if session is None:
            approving = self._approving.get(thread)  # followed for its approvals only: nothing else is read
            if approving is not None and request_id is not None and method.endswith("requestApproval"):
                await self._permission(approving, method, params, request_id)
            return
        if method == "turn/started":
            self._active_turn[thread] = (params.get("turn") or {}).get("id")
        elif method == "turn/completed":
            self._active_turn[thread] = None
            self._changed[thread].set()
        elif method == "thread/closed" or (method == "thread/status/changed" and
                                           (params.get("status") or {}).get("type") == "notLoaded"):
            self._closed.add(thread)
            self._changed[thread].set()
        elif method == "thread/name/updated" and isinstance(session.harness_data, dict):
            session.harness_data["title"] = params.get("threadName") or session.harness_data.get("title")
        elif request_id is not None and method.endswith("requestApproval"):
            await self._permission(session, method, params, request_id)

    def _new_connection(self) -> None:
        """On a new connection the requests of the old one are gone (or come again, numbered anew, with the resume):
        forget them, and what the screens said waits in the TUI is said again only for what comes."""
        if self.link.epoch == self._epoch:
            return
        self._epoch = self.link.epoch
        self._resolved = {a for a in self._resolved if a.epoch == self._epoch}
        self._let_go.clear()
        for session in [*self._sessions.values(), *self._approving.values()]:
            if session.blocked_on == "permission prompt":
                session.blocked_on, session.blocked_since = "", None

    def _answered_there(self, thread, request_id) -> None:
        """A request the voice let go was answered (or ended by an interrupt): it no longer waits in the TUI."""
        let_go = self._let_go.get(thread)
        if let_go and request_id in let_go:
            let_go.discard(request_id)
            session = self._sessions.get(thread) or self._approving.get(thread)
            if not let_go and session is not None and session.blocked_on == "permission prompt":
                session.blocked_on, session.blocked_since = "", None

    def _left_to_tui(self, session, request_id) -> None:
        """The voice let it go: it waits in the TUI, and the screens say so until it is answered there."""
        self._let_go.setdefault(session.id, set()).add(request_id)
        if not session.blocked_on:
            session.blocked_on, session.blocked_since = "permission prompt", time.time()

    async def _permission(self, session, method: str, params: dict, request_id) -> None:
        asked = tool_request(method, params)
        if asked is None or not HOST.hold_permission:
            return  # the TUI asks for it
        if request_id in self._asking or request_id in self._resolved or request_id in self._let_go.get(session.id, ()):
            return  # sent again by a resume: put to the user once, and one the voice let go stays with the TUI
        if decision("allow", params.get("availableDecisions") or []) is None:
            logger.info(f"Codex approval for {session.name}: no plain accept offered, so it is the TUI's")
            self._left_to_tui(session, request_id)  # Approve could send nothing Codex takes
            return
        tool_name, tool_input = asked
        self._asking.add(request_id)

        async def gone() -> bool | str:
            if request_id in self._resolved:
                return True
            if request_id.epoch != self.link.epoch:  # the daemon it came from is gone (it restarts to update itself)
                return "that request is gone: Codex restarted"
            return False

        try:
            run_in = params.get("cwd") if tool_name == "Bash" and isinstance(params.get("cwd"), str) else None
            verdict = await HOST.hold_permission(session, tool_name, tool_input, gone, run_in=run_in)  # its own folder
            if verdict is None:
                if request_id not in self._resolved and request_id.epoch == self.link.epoch:
                    self._left_to_tui(session, request_id)
                return
            if request_id in self._resolved:
                logger.info(f"Codex approval for {session.name}: answered in its TUI first; the tap was not sent")
                return
            chosen = decision(verdict, params.get("availableDecisions") or [])
            if chosen:
                await self.link.reply(request_id, {"decision": chosen})
        except Exception as e:
            logger.warning(f"Codex approval for {session.name}: {type(e).__name__}")
        finally:
            self._asking.discard(request_id)

    async def send(self, session, text: str) -> bool:
        from pointe.sessions import voice_message

        message = [{"type": "text", "text": voice_message(text)}]
        try:
            await self.link.ensure()
            turn = self._active_turn.get(session.id)
            if turn:
                try:
                    await self.link.request("turn/steer", {"threadId": session.id, "expectedTurnId": turn, "input": message})
                    return True
                except RpcError:
                    self._active_turn[session.id] = None  # it ended meanwhile: start a new turn instead
            await self.link.request("turn/start", {"threadId": session.id, "input": message})
            return True
        except Exception as e:
            logger.error(f"Codex message to {session.name} failed: {type(e).__name__}: {e}")
            return False

    async def interrupt(self, session) -> bool:
        """turn/interrupt on the running turn: Codex cuts it, a running command included."""
        turn = self._active_turn.get(session.id)
        if not turn:
            return False
        try:
            await self.link.ensure()
            await self.link.request("turn/interrupt", {"threadId": session.id, "turnId": turn})
            return True
        except Exception as e:
            logger.error(f"Codex interrupt of {session.name} failed: {type(e).__name__}: {e}")
            return False

    async def side_question(self, session, question: str) -> str | None:
        """An ephemeral, read-only fork answers: the user's thread is not touched, and nothing is kept on disk."""
        await self.link.ensure()
        fork = await self.link.request("thread/fork", {"threadId": session.id, "ephemeral": True, "excludeTurns": True,
                                                        "sandbox": "read-only", "approvalPolicy": "never"})
        fork_id = (fork.get("thread") or {}).get("id")
        if not fork_id:
            return None
        done = asyncio.get_running_loop().create_future()
        said: list[str] = []  # the fork's answers, as each item/completed brings one

        async def finished(method, params, _request_id):
            if params.get("threadId") != fork_id or done.done():
                return
            if method == "item/completed":
                item = params.get("item") or {}
                if item.get("type") == "agentMessage" and item.get("phase") != "commentary" and str(item.get("text") or "").strip():
                    said.append(str(item["text"]).strip())
            elif method == "turn/completed":
                done.set_result(params.get("turn") or {})

        self.link.listeners.append(finished)
        try:
            await self.link.request("turn/start", {"threadId": fork_id, "input": [{"type": "text", "text":
                                    f"{question}\n\n(Answer from what you already know in this thread. Do not run anything.)"}]})
            turn = await asyncio.wait_for(done, 110)
            # turn/completed carries the last answer as a summary from Codex 0.146.0, and an empty `items` before it.
            texts = [str(i.get("text") or "").strip() for i in turn.get("items") or [] if i.get("type") == "agentMessage"]
            texts = [t for t in texts if t] or said
            return texts[-1] if texts else None
        finally:
            self.link.listeners.remove(finished)


def version_of(user_agent) -> tuple[int, ...] | None:
    """The daemon's version from its `initialize` userAgent, "codex_cli_rs/0.160.0 (Mac OS 26.2.0; arm64) ...";
    None for anything else."""
    found = re.match(r"[^/\s]+/(\d+)\.(\d+)\.(\d+)", str(user_agent or ""))
    return tuple(int(x) for x in found.groups()) if found else None


def sandbox_of(sandbox) -> str | None:
    """A thread's sandbox as one word: read-only, workspace-write or full (danger-full-access); None when unknown."""
    kind = sandbox.get("type") if isinstance(sandbox, dict) else sandbox
    return {"readOnly": "read-only", "read-only": "read-only", "workspaceWrite": "workspace-write",
            "workspace-write": "workspace-write", "dangerFullAccess": "full", "danger-full-access": "full"}.get(kind) \
        if isinstance(kind, str) else None


def mode_of(policy, sandbox: str | None = None) -> str | None:
    """sidechat's words for a thread's approval policy and sandbox. `untrusted` asks for anything not known safe (ASKS).
    `on-request`, `on-failure` and `never` run commands without asking: inside a sandbox that is SANDBOX, with full
    access SKIPS; `never` with an unknown sandbox is SKIPS, the others then unknown. None for a policy this does not
    know (a granular policy object included)."""
    if not isinstance(policy, str):
        return None
    if policy == "untrusted":
        return "asks"
    if policy not in ("on-request", "on-failure", "never"):
        return None
    if sandbox == "full" or (sandbox is None and policy == "never"):
        return "skips"
    return "sandbox" if sandbox in ("read-only", "workspace-write") else None


def bypasses(started: dict) -> bool:
    """A `thread/start` answer for a thread that never asks and runs outside any sandbox: Codex's skip-everything."""
    sandbox = started.get("sandbox") or {}
    kind = sandbox.get("type") if isinstance(sandbox, dict) else sandbox
    return started.get("approvalPolicy") == "never" and kind in ("dangerFullAccess", "danger-full-access")


def thread_cwd(thread: dict) -> str | None:
    envs = thread.get("environments") or []
    return thread.get("cwd") or (envs[0].get("cwd") if envs else None)


def _same_folder(a: str | None, b: str | None) -> bool:
    return bool(a and b) and os.path.realpath(a) == os.path.realpath(b)


def _aliases_of(cwd: str) -> list[str]:
    """macOS spells /tmp and /var as /private/tmp and /private/var once resolved; Codex keeps what it was given."""
    real = os.path.realpath(cwd)
    return [real.removeprefix("/private")] if real.startswith(("/private/tmp", "/private/var")) else []


async def pick_thread(cwd: str, wanted: str | None, path: Path | None = None) -> dict:
    """The thread to join: the one named, else the newest one in this folder that the shared daemon has loaded."""
    link = Connection(path)
    try:
        await link.ensure()
    except (ConnectionError, OSError) as e:
        raise SystemExit(f"Codex's shared daemon is not running. {START_HINT[0].upper()}{START_HINT[1:]}.") from e
    try:
        if wanted:
            try:
                return (await link.request("thread/read", {"threadId": wanted})).get("thread") or {"id": wanted}
            except (RpcError, asyncio.TimeoutError, ConnectionError) as e:
                raise SystemExit(f"Codex has no thread {wanted} ({e or type(e).__name__}). In the thread's folder, "
                                 "pointe join codex finds it.")
        loaded = set((await link.request("thread/loaded/list", {})).get("data") or [])
        # The same folder can be spelled two ways (/tmp is /private/tmp on macOS, or any symlink): ask for each, and
        # compare real paths.
        spellings = sorted({cwd, os.path.realpath(cwd), *_aliases_of(cwd)})
        here = (await link.request("thread/list", {"cwd": spellings, "limit": 20})).get("data") or []
        here = [t for t in here if _same_folder(thread_cwd(t), cwd)]
        joinable = [t for t in here if t.get("id") in loaded]
        if not joinable:
            if here:
                raise SystemExit(f"The Codex thread in {cwd} runs inside a plain `codex`, which cannot be joined: {START_HINT}.")
            for thread_id in loaded:  # loaded but not listed yet: a new thread before its first message
                try:
                    thread = (await link.request("thread/read", {"threadId": thread_id})).get("thread") or {}
                except RpcError:
                    continue
                if _same_folder(thread_cwd(thread), cwd):
                    raise SystemExit("The Codex session here has no message yet: send it one, then join again.")
            raise SystemExit(f"No Codex thread in {cwd}. Start one there: {START_HINT}.")
        return max(joinable, key=lambda t: t.get("recencyAt") or t.get("updatedAt") or 0)
    finally:
        await link.close()
