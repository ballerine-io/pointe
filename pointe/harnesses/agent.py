"""What every agent-framework harness shares (docs/design/agents.md): an agent is a session whose record is a mirror
Pointe writes, whose turns run in the background, and whose replies are heard when the user is free.

A kind (openclaw.py, hermes.py, a2a.py, openai_chat.py) provides three things: `submit` (hand the agent one message;
raises AgentError with words for the user when it cannot), `wait` (until the reply, raising AgentError for a failed
turn), and optionally `stop` and `health`. Everything else is here: the mirror, the unheard replies, approvals' shape,
the restart of a turn that was running when the daemon stopped.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from loguru import logger

from .base import HOST, Harness, finished_tag

if TYPE_CHECKING:
    from pointe.sessions import Feed, Session

# Set by the daemon (agents_host.install): session id -> its agents.Agent, or None when it is no longer configured.
CONFIG: Callable[[str], object] = lambda session_id: None  # noqa: E731
SECRET: Callable[[object], str | None] = lambda agent: None  # noqa: E731
# The agent's device key (agents.device_key: made and kept in the Keychain on first use), for a kind that signs its
# connect (OpenClaw); None, the default, connects without one.
DEVICE: Callable[[object], str | None] = lambda agent: None  # noqa: E731
# The device token the agent's gateway issued to that key (agents.device_token: kept in the Keychain), as a record
# {token, role, scopes, url, device}; None when there is none, and it raises when the Keychain did not say.
# KEEP_DEVICE_TOKEN(agent, record) saves one, or deletes it for None, and returns why it could not (words with no part
# of the token), or None.
DEVICE_TOKEN: Callable[[object], dict | None] = lambda agent: None  # noqa: E731
KEEP_DEVICE_TOKEN: Callable[[object, dict | None], str | None] = lambda agent, record: None  # noqa: E731
# Set by the daemon. STREAM(session, turn, event): a turn's reply as it is written ({"text": all of it so far}) and what
# the agent is doing ({"activity": a few fixed words}); a kind that cannot stream never calls it, and the finished
# reply is then all there is. OWNER(): the name the owner gave, "" for none.
STREAM: Callable[[object, str, dict], None] = lambda session, turn, event: None  # noqa: E731
OWNER: Callable[[], str] = lambda: ""  # noqa: E731
REPLY_CAP = 200_000  # characters of one reply kept in the record; the reader digests it for the voice
HEALTH_EVERY_SECS = 30.0
UNHEARD = "a reply you have not heard yet"


def _state_dir() -> Path:
    return Path(HOST.state_dir or os.environ.get("CLAUDE_VOICE_STATE", Path.home() / ".claude-voice"))


def dial_url(url: str) -> str:
    """Where to dial an agent's address now. fleet://<fleet>/<target> is that target's loopback port on this hub, and only
    while this process serves it (agent_fleet.SERVING): with no listener of ours there, another program could hold the
    port, so the dial is refused as offline and the agent's credential goes nowhere."""
    if not url.startswith("fleet://"):
        return url
    from pointe import agent_fleet

    fleet, _, more = url[len("fleet://"):].partition("/")
    target, _, path = more.partition("/")
    port = agent_fleet.SERVING.get(f"{fleet}/{target}")
    if port is None:
        raise ConnectionRefusedError(f"{fleet}/{target} has no connector port up on this hub")
    return f"http://127.0.0.1:{port}" + (f"/{path}" if path else "")


class AgentError(Exception):
    """A turn that could not be handed over or did not finish. Its text is fixed words for the user."""


class Redirected(AgentError):
    """The agent's address answered with a redirect (`client`)."""


def client(refused: type[Exception] = Redirected, **options):
    """The HTTP session of every agent connection, sockets too: a redirect ends the request before anything goes to the
    address it names. The person gave a credential and their words to one address, not to whatever it points at."""
    import aiohttp

    async def stop(_session, _context, params) -> None:
        params.response.close()
        raise refused("that address redirects to another one, and Pointe does not follow it: use the agent's own address")

    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(stop)
    return aiohttp.ClientSession(trace_configs=[trace], **options)


class NotAllowed(AgentError):
    """The agent answers but will not take a message from Pointe. Its text is the one line the voice says; `fix` is what
    the screens and `pointe agents` show: the step on the agent's side, with what to type."""

    def __init__(self, line: str, fix: str):
        super().__init__(line)
        self.fix = fix


class Blocked(str):
    """A health answer for an agent that is reachable but not allowed to take a message: the state is "blocked"."""


def why_not(error: AgentError) -> str:
    """What the status keeps for a refused turn."""
    return Blocked(error.fix) if isinstance(error, NotAllowed) else str(error)


@dataclass
class Reply:
    text: str
    tools: list[dict] = field(default_factory=list)  # [{name, input}] the agent reported using, in order
    silent: bool = False  # nothing to record: its words were added to a turn already running, which carries the answer


class AgentHarness(Harness):
    """One kind of agent. Subclasses set name, label, agent, the capability flags, and implement submit and wait."""

    attach = False
    spawn = False
    starts = False
    side_questions = False  # "by the way" goes to the transcript reader over the mirror
    joins_mid_turn = False
    permission_deadline = 280.0
    framework = True  # an agent built on an agent framework: no folder, no terminal, reached over its own surface
    streams = False  # its reply can be read while it is written (STREAM)
    steers = False  # words can be added to a turn that is running (`add`)

    def __init__(self) -> None:
        self._extras: dict[str, dict] = {}  # turn -> what its message carries beside its text (agent_profile.deliver)
        self._running: dict[str, dict[str, asyncio.Task]] = {}  # session id -> turn id -> its task
        self._health: dict[str, tuple[float, str]] = {}  # session id -> (checked at, "" when it answers, else why not)
        self._resumed: set[str] = set()

    # ---------- what the daemon asks ----------

    def config(self, session: Session):
        return CONFIG(session.id)

    def alive(self, session: Session) -> bool:
        return self.config(session) is not None  # offline is a state, not a reason to drop it

    def title(self, session: Session) -> str | None:
        return None

    def capabilities(self) -> dict:
        return {**super().capabilities(), "agent_framework": True, "streams": self.streams, "steers": self.steers}

    def carried(self, turn: str) -> dict:
        """What this turn's message carries to the framework beside its text: `instructions`, `system` or `metadata`
        (agent_profile.deliver). Read once, by the kind's submit."""
        return self._extras.pop(turn, {})

    def streamed(self, session: Session, turn: str, **event) -> None:
        """From a kind, while a turn runs: `text` (the reply so far, whole) or `activity` (what the agent is doing)."""
        try:
            STREAM(session, turn, event)
        except Exception as e:  # a listener's fault never fails the turn
            logger.warning(f"agent {session.name}: a streamed piece was not taken ({type(e).__name__})")

    def state(self, session: Session) -> tuple[str, str]:
        """("online" | "blocked" | "offline" | "unknown", why not in fixed words). "blocked": it answers, but would
        refuse a message (its gateway granted Pointe no permission to send); `why` says what fixes it."""
        checked = self._health.get(session.id)
        if checked is None:
            return "unknown", ""
        if not checked[1]:
            return "online", ""
        return ("blocked" if isinstance(checked[1], Blocked) else "offline"), str(checked[1])

    @staticmethod
    def mirror_path(session_id: str) -> Path:
        return _state_dir() / "harness" / "agents" / f"{session_id}.jsonl"

    async def probe(self, session: Session) -> None:
        """From the daemon's liveness loop: a turn that ran when the daemon stopped is waited on again (once), the
        agent's health is checked every HEALTH_EVERY_SECS, and an unheard reply shows in "what needs me"."""
        if session.id not in self._resumed:
            self._resumed.add(session.id)
            for handle in list((session.harness_data or {}).get("pending") or []):
                self._spawn(session, handle)
        if session.followed and session.followed_to and session.followed_to[0] == str(self.mirror_path(session.id)):
            session.harness_data["heard"] = session.followed_to[1]
        elif self._unheard(session) and not session.needs:
            _wait_unheard(session)
        checked = self._health.get(session.id)
        if checked and time.time() - checked[0] < HEALTH_EVERY_SECS:
            return
        agent = self.config(session)
        if agent is None:
            return
        try:
            why = await asyncio.wait_for(self.health(session, agent), 3.5)
        except asyncio.TimeoutError:
            why = f"{session.name} did not answer in time"
        except Exception as e:
            why = _offline_words(session.name, e)
        self._health[session.id] = (time.time(), why or "")

    def watch(self, session: Session, feed: Feed):
        from pointe.brief import FINAL_MARK
        from pointe.sessions import follow_transcript

        async def run():
            path = self.mirror_path(session.id)
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.touch(mode=0o600, exist_ok=True)
            offset = min(int((session.harness_data or {}).get("heard") or 0), path.stat().st_size)
            with path.open() as f:
                f.seek(offset)
                for line in f.read().splitlines():
                    text = _final_text(line)
                    if text is not None:  # a reply that came while no call was up: the news of this call
                        await feed(session, f"{finished_tag(self.label)} {FINAL_MARK}{text}", True)
                offset = f.tell()
            session.harness_data["heard"] = offset
            if session.needs and session.needs.get("need") == UNHEARD:
                session.needs = None
            session.followed_to = (str(path), offset, time.time())  # the follower goes on from here, not from the end
            try:
                await follow_transcript(session, feed, lambda: None)
            finally:
                if session.followed_to and session.followed_to[0] == str(path):
                    session.harness_data["heard"] = session.followed_to[1]

        return [run()]

    async def send(self, session: Session, text: str, anyway: bool = False, relay_depth: int = 0,
                   direct: bool = False) -> bool:
        """Hand the agent the user's words and return: the reply comes later, written to the mirror. False, with
        `turned_down` saying why in fixed words, when the agent could not take it.

        `direct` (a direct conversation): the words go exactly as they were said, after the speaker's tag with the
        brief's hash; the brief travels the way this kind supports; and words said while a turn runs are added to that
        turn where the kind can (`steers`), else they wait behind it."""
        from pointe.agents import owner
        from pointe.sessions import speaker_prefix, voice_message

        agent = self.config(session)
        if agent is None:
            return False
        secret = await asyncio.to_thread(SECRET, agent)
        if not secret:
            return self._refused(session, f"Not sent. Pointe could not read {session.name}'s credential from the "
                                          f"Keychain: connect it again in Settings, Agents.")
        turn = uuid.uuid4().hex[:12]
        made = None
        if direct:
            from pointe import agent_profile

            profile = agent_profile.Profile.of(getattr(agent, "profile", None))
            made = agent_profile.brief(profile, owner(_state_dir()))
            message = agent_profile.tagged(speaker_prefix(owner(_state_dir())), made.hash, text)
            due = session.harness_data.get("brief") != made.hash or bool(session.harness_data.get("brief_again"))
            carried = agent_profile.deliver(agent.kind, made, message, due, profile)
        else:
            # A relay is framed as another agent's output (agent_relay.frame) and carries no speaker's name.
            message = text if relay_depth else voice_message(text, speaker_prefix(owner(_state_dir())))
            carried = {"message": message}
        running = list(session.harness_data.get("pending") or [])
        try:
            if direct and running and self.steers and await asyncio.wait_for(
                    self.add(session, agent, secret, carried, running[-1]), 30):
                self._health[session.id] = (time.time(), "")
                self._write(session, {"type": "user", "message": {"role": "user", "content": message},
                                      "pointeTurn": running[-1].get("turn", ""), "pointeAdded": True})
                self._sent_brief(session, made)
                logger.info(f"agent {session.name}: words added to the turn that is running")
                return True
            self._extras[turn] = {k: v for k, v in carried.items() if k != "message"}
            handle = await asyncio.wait_for(self.submit(session, agent, secret, carried["message"], turn), 30)
        except asyncio.TimeoutError:
            return self._refused(session, f"Not sent. {session.name} did not take the request in 30 seconds.")
        except AgentError as e:
            self._health[session.id] = (time.time(), why_not(e))
            return self._refused(session, f"Not sent. {e}")
        except Exception as e:
            words = _offline_words(session.name, e)
            self._health[session.id] = (time.time(), words)
            return self._refused(session, f"Not sent. {words}.")
        finally:
            self._extras.pop(turn, None)
        self._health[session.id] = (time.time(), "")
        self._sent_brief(session, made)
        handle = {**handle, "turn": turn, "relay": relay_depth, "at": time.time(), **({"direct": True} if direct else {})}
        self._write(session, {"type": "user", "message": {"role": "user", "content": message}, "pointeTurn": turn,
                              "pointeRelay": relay_depth})
        # `_` keys stay in memory: a reply already in hand is not written to sessions.json
        session.harness_data.setdefault("pending", []).append({k: v for k, v in handle.items() if not k.startswith("_")})
        _save()
        session.busy = True
        self._spawn(session, handle)
        return True

    @staticmethod
    def _sent_brief(session: Session, made) -> None:
        """The conversation has had this brief: a first-message kind sends it again only when it changes."""
        if made is not None:
            session.harness_data["brief"] = made.hash
            session.harness_data.pop("brief_again", None)

    async def interrupt(self, session: Session) -> bool:
        running = list((session.harness_data or {}).get("pending") or [])
        if not running:
            return False
        agent = self.config(session)
        if agent is None:
            return False
        secret = await asyncio.to_thread(SECRET, agent)
        stopped = False
        for handle in running:
            try:
                stopped |= bool(await self.stop(session, agent, secret or "", handle))
            except Exception as e:
                logger.info(f"agent {session.name}: stop failed ({type(e).__name__})")
        return stopped

    async def leave(self, session: Session) -> None:
        for task in (self._running.pop(session.id, {}) or {}).values():
            task.cancel()

    def last_turn(self, session: Session) -> dict | None:
        """The newest reply in the record: {turn, text, error, unasked}. What a direct conversation reads a finished
        reply's turn from, so the reply it already said while it was written is the same record."""
        try:
            lines = self.mirror_path(session.id).read_text().splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            entry = _entry(line)
            if entry and entry.get("pointeAgentReply"):
                return {"turn": str(entry.get("pointeTurn") or ""), "text": _final_text(line) or "",
                        "error": bool(entry.get("pointeError")), "unasked": bool(entry.get("pointeUnasked")),
                        "at": entry.get("timestamp") or ""}
        return None

    def last_reply(self, session: Session) -> tuple[str, int] | None:
        """The agent's last finished reply, verbatim, and its relay depth: what a relay passes on."""
        path = self.mirror_path(session.id)
        try:
            lines = path.read_text().splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            entry = _entry(line)
            if entry and entry.get("pointeAgentReply") and not entry.get("pointeError"):
                return _final_text(line) or "", int(entry.get("pointeRelay") or 0)
        return None

    # ---------- what a kind implements ----------

    async def submit(self, session: Session, agent, secret: str, message: str, turn: str) -> dict:
        """Hand over one message; return a JSON-able handle `wait` can pick up again after a restart."""
        raise NotImplementedError

    async def wait(self, session: Session, agent, secret: str, handle: dict) -> Reply:
        raise NotImplementedError

    async def stop(self, session: Session, agent, secret: str, handle: dict) -> bool:
        return False

    async def add(self, session: Session, agent, secret: str, carried: dict, handle: dict) -> bool:
        """Add words to the turn that is running (`handle`), where `steers`. True when the framework took them into
        that turn; False sends them as a turn of their own, behind it."""
        return False

    async def health(self, session: Session, agent) -> str:
        """"" when the agent answers (without spending a model turn), else why not in fixed words (a `Blocked` when it
        answers but would refuse a message)."""
        return ""

    # ---------- the record ----------

    def credential_changed(self, session: Session) -> None:
        """The person entered the agent's token again: the next probe asks the agent, not the answer from before."""
        self._health.pop(session.id, None)

    def _spawn(self, session: Session, handle: dict) -> None:
        running = self._running.setdefault(session.id, {})
        if handle["turn"] in running:
            return
        running[handle["turn"]] = asyncio.get_running_loop().create_task(self._finish(session, handle))

    async def _finish(self, session: Session, handle: dict) -> None:
        agent = self.config(session)
        try:
            if agent is None:
                return
            secret = await asyncio.to_thread(SECRET, agent) or ""
            reply = await self.wait(session, agent, secret, handle)
            if reply.silent:
                return
            for tool in reply.tools:
                self._write(session, {"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "id": uuid.uuid4().hex[:12], "name": str(tool.get("name") or "tool"),
                     "input": tool.get("input") if isinstance(tool.get("input"), dict) else {}}]}})
            self.reply(session, reply.text or f"{session.name} finished without a reply.", handle)
        except asyncio.CancelledError:
            raise
        except AgentError as e:
            self.reply(session, f"No answer from {session.name}: {e}", handle, error=True)
        except Exception as e:
            logger.warning(f"agent {session.name}: turn {handle.get('turn')} failed ({type(e).__name__})")
            self.reply(session, f"No answer from {session.name}: {_offline_words(session.name, e)}.", handle, error=True)
        finally:
            self._running.get(session.id, {}).pop(handle.get("turn"), None)
            pending = (session.harness_data or {}).get("pending") or []
            session.harness_data["pending"] = [h for h in pending if h.get("turn") != handle.get("turn")]
            session.busy = bool(session.harness_data["pending"])
            _save()

    def reply(self, session: Session, text: str, handle: dict | None = None, error: bool = False) -> None:
        """A finished reply into the record: the follower reports it during a call; with none up, it waits as unheard.
        Also for a reply the agent sent on its own (`handle` None: a scheduled job announcing into the conversation)."""
        text = str(text).strip()
        if len(text) > REPLY_CAP:
            text = text[:REPLY_CAP] + "\n\n[cut here: the reply was longer]"
        self._write(session, {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}],
                              "stop_reason": "end_turn"}, "pointeAgentReply": True,
                              "pointeTurn": (handle or {}).get("turn", ""), "pointeRelay": int((handle or {}).get("relay") or 0),
                              **({"pointeError": True} if error else {}), **({} if handle else {"pointeUnasked": True})})
        if not session.followed:
            _wait_unheard(session)
            notes = getattr(HOST, "refresh_notes", None)
            if notes:  # read now, so the next call's greeting knows the reply instead of the notes from before it
                notes(session)

    def _write(self, session: Session, entry: dict) -> None:
        path = self.mirror_path(session.id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        entry = {**entry, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z"}
        with path.open("a") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        path.chmod(0o600)

    def unheard_reply(self, session: Session) -> tuple[int, float] | None:
        """With no call up, a reply waits unheard: (how far the user heard its record, since when it waits), for the
        alert (alerts.agent_reply_alert). None during a call: its watcher says the reply there, and `reply` sets none."""
        if not session.needs or session.needs.get("need") != UNHEARD:
            return None
        return int((session.harness_data or {}).get("heard") or 0), float(session.needs.get("at") or time.time())

    def read_replies(self, session: Session, keep: int = 20) -> list[dict]:
        """The replies not heard yet, for the screen a notification opens; the last reply when none waits. Read on a
        screen counts as heard: the next call does not say them again, and the next reply notifies again. During a
        call its watcher owns how far the record was heard."""
        path = self.mirror_path(session.id)
        try:
            data = path.read_bytes()
        except OSError:
            return []
        heard = min(int((session.harness_data or {}).get("heard") or 0), len(data))
        unheard = _replies(data[heard:])
        if not session.followed:
            session.harness_data["heard"] = len(data)
            if session.needs and session.needs.get("need") == UNHEARD:
                session.needs = None
            _save()
        return (unheard or _replies(data)[-1:])[-keep:]

    def _unheard(self, session: Session) -> bool:
        path = self.mirror_path(session.id)
        try:
            size = path.stat().st_size
        except OSError:
            return False
        heard = int((session.harness_data or {}).get("heard") or 0)
        if size <= heard:
            return False
        with path.open() as f:
            f.seek(heard)
            return any(_final_text(line) is not None for line in f.read().splitlines())

    def _refused(self, session: Session, line: str) -> bool:
        session.turned_down = {"why": "agent", "line": line, "at": time.time()}
        logger.info(f"agent {session.name}: {line}")
        return False

    async def hold(self, session: Session, command: str, description: str, gone=None) -> str | None:
        """An approval the agent's framework asks a human for: put to the user like any session's prompt. "allow",
        "deny", or None when nobody answered (the framework's own timeout then decides: deny, for both)."""
        if HOST.hold_permission is None:
            return None
        tool_input = {"command": command, "description": description} if command else {"description": description}
        return await HOST.hold_permission(session, "Bash" if command else "Agent action", tool_input, gone)


def _wait_unheard(session: Session) -> None:
    """"What needs me" lists the agent; `at` stays the first unheard reply's while more arrive."""
    if not (session.needs and session.needs.get("need") == UNHEARD):
        session.needs = {"need": UNHEARD, "unblock": f"what did {session.name} say", "at": time.time()}


def _replies(data: bytes) -> list[dict]:
    """The finished replies in a stretch of the record, oldest first: {text, at} (`at` as the record wrote it)."""
    out = []
    for line in data.decode("utf-8", "replace").splitlines():
        text = _final_text(line)
        if text is not None:
            out.append({"text": text, "at": (_entry(line) or {}).get("timestamp") or ""})
    return out


def _entry(line: str) -> dict | None:
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def _final_text(line: str) -> str | None:
    entry = _entry(line)
    if not entry or entry.get("type") != "assistant":
        return None
    message = entry.get("message") or {}
    if message.get("stop_reason") != "end_turn":
        return None
    return " ".join(str(b.get("text") or "") for b in message.get("content") or [] if isinstance(b, dict)).strip()


POLL_FAILURES = 60  # a status poll failing this many times in a row (about ten minutes) ends the turn


def poll_again(error: Exception, failures: int) -> bool:
    """A turn's status poll failed: ask again (the agent restarting, a network blip), unless the agent refused the
    credential or the poll kept failing. False: the error ends the turn, in `_offline_words`."""
    import aiohttp

    if isinstance(error, aiohttp.ClientResponseError) and error.status in (401, 403):
        return False
    return failures < POLL_FAILURES


def _offline_words(name: str, error: Exception) -> str:
    """Fixed words for a failure: never the exception's own text, which may quote a URL with a credential or a reply."""
    import aiohttp

    if isinstance(error, Redirected):
        return f"{name}: {error}"  # its text is fixed words
    if isinstance(error, aiohttp.ClientResponseError):
        if error.status in (401, 403):
            return f"{name} refused Pointe's credential: connect it again with a current one"
        return f"{name} answered with an error ({error.status})"
    if isinstance(error, (asyncio.TimeoutError, aiohttp.ServerTimeoutError)):
        return f"{name} did not answer in time"
    # A connection that drops before the reply (ServerDisconnectedError: a fleet agent whose connector went) is one too
    if isinstance(error, (aiohttp.ClientConnectionError, ConnectionError, OSError)):
        return f"{name} is not reachable: is it running?"
    logger.warning(f"agent {name}: {type(error).__name__}")  # the class is for the log; the user hears fixed words
    return f"{name} stopped with an error"


def _save() -> None:
    save = getattr(HOST, "save_sessions", None)
    if save:
        save()
