"""OpenClaw through its Gateway WebSocket, protocol 4, as an operator client (docs/design/agents.md).

    connect {role: operator, client.mode: backend, auth.token, device, caps: [exec-approvals]}   the handshake
    chat.send {sessionKey, message, idempotencyKey} -> {runId}                          a turn
    event chat {runId, sessionKey, state: final | error | aborted, message}             its reply
    chat.send {..., queueMode: steer}                                                   add words to the running turn
    event agent {runId, stream: assistant, data: {delta | text}}                       its reply as it is written
    event chat {runId, state: status, phase}                                            what it is doing
    chat.abort {sessionKey, runId}                                                      stop it
    event exec.approval.requested {id, request: {command, sessionKey, ...}}            an approval
    exec.approval.resolve {id, decision: allow-once | deny}                             its answer
    chat.history {sessionKey, limit}                                                    catch up after a reconnect

The gateway delivers an approval only to a client that declares the `exec-approvals` capability and holds
`operator.approvals`; `operator.admin` lets it see approvals the gateway's own tool runtime raised. With none connected
the gateway denies at once ("Headless runs cannot wait for interactive exec approval"). Checked against OpenClaw
2026.11.10, live in the agents lab. One socket per agent, kept open while the daemon runs, so a reply the agent posts
later on its own (a scheduled job announcing into the conversation) arrives too.

The connect carries the agent's device identity (openclaw_device.py), so a gateway reached over a tunnel or a network
keeps Pointe's scopes once its owner approved this machine (`openclaw devices approve <requestId>`). Until then the
gateway answers NOT_PAIRED with the request and device ids: the voice says one line, the screens and `pointe agents` the
command. A connect the gateway accepted with no `operator.write` is "blocked", never "online".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
import uuid
from urllib.parse import urlparse

import aiohttp
from loguru import logger

from . import agent as base
from .agent import AgentError, AgentHarness, Blocked, NotAllowed, Reply, dial_url
from .openclaw_device import Identity

PROTOCOL = 4
SCOPES = ["operator.admin", "operator.approvals", "operator.read", "operator.write"]  # sorted: the order signed
SEND_SCOPE = "operator.write"
CAPS = ["exec-approvals"]
CLIENT = {"id": "gateway-client", "version": "1", "platform": "pointe", "mode": "backend"}
CONNECT_SECS = 30.0  # the gateway's own connect deadline
MACHINE = "this Mac" if sys.platform == "darwin" else "this computer"


def ws_url(url: str) -> str:
    parsed = urlparse(url)
    scheme = {"http": "ws", "https": "wss"}.get(parsed.scheme, parsed.scheme)
    return parsed._replace(scheme=scheme).geturl().rstrip("/")


def _identity(agent) -> Identity | None:
    """The agent's device identity from the Keychain (made there on first use); None without one."""
    saved = base.DEVICE(agent)
    try:
        return Identity(saved) if saved else None
    except ValueError:
        logger.warning(f"agent {agent.name}: its saved device key is damaged; connecting without one")
        return None


def approve_words(name: str, request: str, device: str) -> str:
    """What `pointe agents` and the screens say while the gateway waits for its owner to approve this machine."""
    return (f"{name}'s gateway has not approved {MACHINE} yet. On the server {name} runs on, run: openclaw devices approve "
            f"{request or '<the request id openclaw devices list shows>'} ({MACHINE} is device {device}).")


def pairing_needed(name: str, request: str, device: str) -> NotAllowed:
    return NotAllowed(f"{name} needs {MACHINE} approved on its server.", approve_words(name, request, device))


class DeviceTokenRefused(AgentError):
    """The gateway refused the kept device token (rotated, revoked, the device removed): it is deleted, and the next
    connect sends the saved shared token."""


class TokenRefused(AgentError):
    """The gateway refused the shared token: it was changed. Tried again every Link.REFUSED_SECS, and at once when the
    person enters it again (OpenClaw.credential_changed)."""


class ScopesChanged(NotAllowed):
    """The device token is good but no longer covers the scopes Pointe asks for: the next connect sends the shared
    token, which gets a new device token, or a request its owner can approve."""


def scopes_changed(name: str, identity: Identity | None) -> ScopesChanged:
    device = f" (device {identity.device_id})" if identity is not None else ""
    return ScopesChanged(f"{name}'s permissions for {MACHINE} changed: ask for approval again.",
                         f"{name}'s gateway no longer gives {MACHINE} the permissions Pointe asks for. On the server "
                         f"{name} runs on, run openclaw devices list and approve {MACHINE}'s request{device}.")


_refused: set[str] = set()  # digests of the device tokens a gateway refused: never sent again while this process runs


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _drop(agent, token: str) -> None:
    """A refused device token: remembered first, so a Keychain that does not delete it cannot bring it back."""
    _refused.add(_digest(token))
    try:
        why = base.KEEP_DEVICE_TOKEN(agent, None)
    except Exception as e:
        why = type(e).__name__
    if why:
        logger.warning(f"agent {agent.name}: its refused device token is still in the Keychain ({why}); it is not sent")


def _held(agent, identity: Identity | None) -> dict | None:
    """The kept device token when it was issued to this device at this address for the operator role and no gateway
    refused it, else None. Raises AgentError when the Keychain did not give it, or not the device key it goes with: the
    link asks again, and the shared token is not sent in its place."""
    unread = AgentError(f"Pointe could not read {agent.name}'s device token from the Keychain")
    try:
        record = base.DEVICE_TOKEN(agent)
    except Exception:
        raise unread from None
    if not isinstance(record, dict) or not isinstance(record.get("token"), str) or not record["token"]:
        return None
    if _digest(record["token"]) in _refused:
        return None
    if (record.get("url"), record.get("role")) != (agent.url, "operator"):
        return None
    if identity is None:
        raise unread
    return record if record.get("device") == identity.device_id else None


def _keep(agent, identity: Identity, payload: dict, held: dict | None) -> None:
    """hello-ok.auth.deviceToken, kept with its role, scopes, address and device id when it is new or different. The
    same token again keeps the record it has (protocol.md: its scopes are the approved grant)."""
    auth = payload.get("auth") if isinstance(payload.get("auth"), dict) else {}
    token = auth.get("deviceToken")
    if not isinstance(token, str) or not token or (held is not None and held["token"] == token):
        return
    if _digest(token) in _refused:
        return
    scopes = [s for s in auth.get("scopes") or [] if isinstance(s, str)] if isinstance(auth.get("scopes"), list) else []
    why = base.KEEP_DEVICE_TOKEN(agent, {"token": token, "role": str(auth.get("role") or "operator"), "scopes": scopes,
                                         "url": agent.url, "device": identity.device_id})
    if why:
        logger.warning(f"agent {agent.name}: its device token was not kept ({why}); the shared token is sent again")


def no_send_scope(name: str, identity: Identity | None) -> NotAllowed:
    if identity is None:
        fix = (f"{name}'s gateway gives a connection without a device key no permissions unless it comes from its own "
               f"machine, and Pointe could not keep a device key for {name} in the Keychain. Check the Keychain, then "
               f"restart Pointe.")
    else:
        fix = (f"{name}'s gateway approved {MACHINE} without permission to send ({SEND_SCOPE}). On its server, run "
               f"openclaw devices list and approve {MACHINE}'s request (device {identity.device_id}).")
    return NotAllowed(f"{name}'s gateway gives Pointe no permission to send.", fix)


async def hello(ws, agent, secret: str | None, caps: list[str], not_a_gateway: str, keep: bool = False,
                use_kept: bool = True) -> tuple[dict, Identity | None]:
    """The handshake on an open socket: (hello-ok's payload, the identity it was signed with). Raises AgentError with
    fixed words, NotAllowed when the credential was accepted but this machine is not approved yet.

    `keep`: the agent's own link. The device token its gateway issued is kept (KEEP_DEVICE_TOKEN), and while one is
    kept for this device and address (and `use_kept`) it is sent alone, in auth.token and auth.deviceToken as
    OpenClaw's reference client sends a stored one: no shared token, no password. A refused one is deleted
    (DeviceTokenRefused); one that no longer covers the scopes is kept (ScopesChanged)."""
    challenge = await asyncio.wait_for(ws.receive_json(), CONNECT_SECS)
    if challenge.get("event") != "connect.challenge":
        raise AgentError(not_a_gateway)
    nonce, ts = (challenge.get("payload") or {}).get("nonce"), (challenge.get("payload") or {}).get("ts")
    # Nothing to sign without both: a gateway from before the challenge carried them.
    signable = isinstance(nonce, str) and nonce and isinstance(ts, int) and not isinstance(ts, bool) and ts >= 0
    identity = await asyncio.to_thread(_identity, agent) if signable else None
    held = await asyncio.to_thread(_held, agent, identity) if keep and signable else None
    sent = held if use_kept else None
    token = sent["token"] if sent is not None else secret
    if not token:
        raise AgentError(f"Pointe could not read {agent.name}'s credential from the Keychain")
    params = {"minProtocol": PROTOCOL, "maxProtocol": PROTOCOL, "client": dict(CLIENT), "role": "operator",
              "scopes": SCOPES, "caps": caps, "commands": [], "permissions": {},
              "auth": {"token": token, "deviceToken": token} if sent is not None else {"token": token, "password": token},
              "locale": "en-US", "userAgent": "pointe"}
    if identity is not None:
        params["device"] = identity.block(client=CLIENT, role="operator", scopes=SCOPES, token=token, nonce=nonce,
                                          signed_at=ts)
    hello_id = uuid.uuid4().hex
    await ws.send_json({"type": "req", "id": hello_id, "method": "connect", "params": params})
    params = secret = token = None
    deadline = time.time() + CONNECT_SECS
    while True:
        frame = await asyncio.wait_for(ws.receive_json(), max(0.1, deadline - time.time()))
        if frame.get("id") == hello_id:
            break
    if frame.get("ok"):
        payload = frame.get("payload") or {}
        if keep and identity is not None:
            await asyncio.to_thread(_keep, agent, identity, payload, held)
        return payload, identity
    error = frame.get("error") or {}
    details = error.get("details") if isinstance(error.get("details"), dict) else {}
    code = str(details.get("code") or error.get("code") or "")
    if code == "AUTH_SCOPE_MISMATCH":
        raise scopes_changed(agent.name, identity)
    if sent is not None and code in ("AUTH_DEVICE_TOKEN_MISMATCH", "AUTH_TOKEN_MISMATCH", "PAIRING_REQUIRED", "NOT_PAIRED"):
        # Rotated, revoked, or the device removed. The shared token gets a new one, or a new request.
        await asyncio.to_thread(_drop, agent, sent["token"])
        raise DeviceTokenRefused(f"{agent.name}'s gateway no longer takes {MACHINE}'s device token ({code})")
    if code in ("AUTH_TOKEN_MISMATCH", "AUTH_PASSWORD_MISMATCH"):
        raise TokenRefused(f"{agent.name} refused Pointe's credential: connect it again with a current one")
    if code == "PAIRING_REQUIRED" or (error.get("code") == "NOT_PAIRED" and identity is not None):
        raise pairing_needed(agent.name, str(details.get("requestId") or ""),
                             str(details.get("deviceId") or (identity.device_id if identity else "")))
    if error.get("code") == "NOT_PAIRED":  # it wants a device identity, and Pointe has none to give
        raise no_send_scope(agent.name, None)
    if code.startswith("DEVICE_AUTH"):
        raise AgentError(f"{agent.name} refused Pointe's device signature ({code}): update Pointe")
    if "AUTH" in code or "TOKEN" in code or "UNAUTHORIZED" in code:
        raise AgentError(f"{agent.name} refused Pointe's credential: connect it again with a current one")
    if "PROTOCOL" in code:
        raise AgentError(f"{agent.name} speaks another protocol version: update Pointe or OpenClaw")
    raise AgentError(f"{agent.name} refused the connection ({code or 'no reason given'})")


def may_send(payload: dict) -> bool:
    """hello-ok.auth.scopes holds operator.write. A gateway that does not report its grant is taken at its word."""
    scopes = (payload.get("auth") or {}).get("scopes") if isinstance(payload.get("auth"), dict) else None
    return not isinstance(scopes, list) or SEND_SCOPE in scopes


class Link:
    """One gateway socket: requests by id, events to the harness. Reconnects with backoff while it is wanted (while a
    pairing waits too: each connect keeps the gateway's request alive, as OpenClaw's own nodes do). No retry goes
    without its wait, whatever ended the last connect."""

    BACKOFF = (1.0, 30.0)  # first wait, longest wait
    REFUSED_SECS = 300.0  # between tries of a refused shared token: ten refusals in a minute lock an address out

    def __init__(self, harness: "OpenClaw", agent, secret_fn):
        self.harness, self.agent, self.secret_fn = harness, agent, secret_fn
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self.http: aiohttp.ClientSession | None = None
        self.pending: dict[str, asyncio.Future] = {}
        self.ready = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.why = ""  # the last connect failure, fixed words
        self.refusal: NotAllowed | None = None  # the gateway answers but lets Pointe send nothing (no approval, no scope)
        self.connects = 0
        self.shared_next = False  # connects send the shared token, not the kept device token, until one is accepted (ScopesChanged)
        self.halted = False  # the shared token was refused: tried again only every REFUSED_SECS, or on `again`
        self.wake = asyncio.Event()

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._run())

    def again(self) -> None:
        """The person entered the token again: connect now, not after the wait."""
        self.halted = False
        self.wake.set()

    async def close(self) -> None:
        if self.task:
            self.task.cancel()
        if self.ws is not None:
            await self.ws.close()
        if self.http is not None:
            await self.http.close()

    async def _run(self) -> None:
        backoff = self.BACKOFF[0]
        while True:
            halted = False
            try:
                await self._connect_and_read()
                backoff = self.BACKOFF[0]
            except asyncio.CancelledError:
                raise
            except NotAllowed as e:
                self.why, self.refusal = e.fix, e
                self.shared_next = self.shared_next or isinstance(e, ScopesChanged)
            except TokenRefused as e:
                self.why, self.refusal, halted = str(e), None, True
            except AgentError as e:
                self.why, self.refusal = str(e), None
            except Exception as e:
                from .agent import _offline_words

                self.why, self.refusal = _offline_words(self.agent.name, e), None
            self.ready.clear()
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("the gateway connection dropped"))
            self.pending.clear()
            self.halted = halted and not self.wake.is_set()  # set: refused with the token from before it was entered
            try:
                await asyncio.wait_for(self.wake.wait(), self.REFUSED_SECS if self.halted else backoff)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            backoff = min(backoff * 2, self.BACKOFF[1])

    async def _connect_and_read(self) -> None:
        secret = await asyncio.to_thread(self.secret_fn, self.agent)
        if self.http is None or self.http.closed:
            self.http = aiohttp.ClientSession()
        async with self.http.ws_connect(ws_url(dial_url(self.agent.url)), max_msg_size=0, heartbeat=30,
                                        timeout=aiohttp.ClientWSTimeout(ws_close=5)) as ws:
            payload, identity = await hello(ws, self.agent, secret, CAPS, f"{self.agent.name} is not an OpenClaw gateway",
                                            keep=True, use_kept=not self.shared_next)
            secret = None
            self.ws, self.why, self.shared_next, self.halted = ws, "", False, False
            self.refusal = None if may_send(payload) else no_send_scope(self.agent.name, identity)
            self.connects += 1
            self.ready.set()
            if self.connects > 1:
                asyncio.get_running_loop().create_task(self.harness.catch_up(self))
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    frame = json.loads(msg.data)
                except ValueError:
                    continue
                if frame.get("type") == "res" and frame.get("id") in self.pending:
                    future = self.pending.pop(frame["id"])
                    if not future.done():
                        future.set_result(frame)
                elif frame.get("type") == "event":
                    try:
                        self.harness.event(self, str(frame.get("event") or ""), frame.get("payload") or {})
                    except Exception as e:  # one event Pointe could not read must not drop the gateway connection
                        logger.warning(f"agent {self.agent.name}: an event was not handled ({type(e).__name__})")
        self.ws = None

    async def settled(self, secs: float) -> bool:
        """Connected (True), or not within `secs`; no waiting while the gateway refuses Pointe (`refusal`)."""
        self.start()
        end = asyncio.get_running_loop().time() + secs
        while not self.ready.is_set():
            if self.refusal is not None or self.halted or asyncio.get_running_loop().time() >= end:
                return False
            await asyncio.sleep(0.05)
        return True

    async def request(self, method: str, params: dict, timeout: float = 20) -> dict:
        if not await self.settled(min(timeout, 15)):
            raise self.refusal or AgentError(self.why or f"{self.agent.name} is not reachable: is its gateway running?")
        if method == "chat.send" and self.refusal is not None:
            raise self.refusal  # connected without permission to send: say why rather than send into a FORBIDDEN
        rid = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = future
        await self.ws.send_json({"type": "req", "id": rid, "method": method, "params": params})
        frame = await asyncio.wait_for(future, timeout)
        if not frame.get("ok"):
            error = frame.get("error") or {}
            raise AgentError(f"{self.agent.name} refused it ({error.get('code') or 'no reason given'})")
        return frame.get("payload") or {}


class OpenClaw(AgentHarness):
    name = "openclaw"
    label = "openclaw"
    agent = "OpenClaw"
    approvals = True  # exec approvals, when the gateway's exec policy asks
    interrupts = "now"  # chat.abort
    streams = True  # `agent` events, stream "assistant" (the `chat` deltas are coalesced: one early, one empty)
    steers = True  # chat.send with queueMode "steer"
    PHASES = {"preparing_workspace": "getting ready", "preparing_context": "reading the conversation",
              "starting_model": "thinking"}

    def __init__(self) -> None:
        super().__init__()
        self.links: dict[str, Link] = {}  # session id -> its link
        self.sessions: dict[str, object] = {}  # session id -> Session, for events
        self.waiting: dict[str, asyncio.Future] = {}  # runId -> the reply
        self.answered: set[str] = set()  # approval ids answered (anywhere)
        self.asking: set[str] = set()
        self.turns: dict[str, str] = {}  # runId -> Pointe's turn, while it runs
        self.partial: dict[str, str] = {}  # runId -> the reply as far as it was streamed

    @staticmethod
    def key(session, agent) -> str:
        """The conversation on the gateway: the person's own, set when the agent was added (own_conversation), else,
        for an agent added before, the one named after it."""
        own = getattr(agent, "conversation", "") or f"pointe-{session.id.removeprefix('agent-')}"
        return f"agent:{agent.agent or 'main'}:{own}"

    @staticmethod
    def own_conversation(person: str) -> str:
        """A new agent's conversation, pointe-<first 12 hex of the person id> (agents.person_id): one per person, so two
        people who give an agent the same name do not share one, and one person's devices can."""
        return f"pointe-{person[:12]}"

    def link(self, session, agent) -> Link:
        from .agent import SECRET

        link = self.links.get(session.id)
        if link is None or link.agent.url != agent.url or link.agent.agent != agent.agent:
            if link is not None:
                asyncio.get_running_loop().create_task(link.close())
            link = self.links[session.id] = Link(self, agent, SECRET)
        self.sessions[session.id] = session
        link.start()
        return link

    def credential_changed(self, session) -> None:
        super().credential_changed(session)
        if (link := self.links.get(session.id)) is not None:
            link.again()

    async def health(self, session, agent) -> str:
        link = self.link(session, agent)
        if not await link.settled(3) and link.refusal is None:
            return link.why or f"{session.name} is not reachable: is its gateway running?"
        return Blocked(link.refusal.fix) if link.refusal is not None else ""

    async def check(self, agent, secret: str) -> str | None:
        """The credential works: a full handshake on a socket of its own, then closed. Returns what the agent's owner
        still has to do on its server before it takes a message (approve this machine), or None."""
        async with aiohttp.ClientSession() as http:
            async with http.ws_connect(ws_url(dial_url(agent.url)), max_msg_size=0) as ws:
                try:
                    payload, identity = await hello(ws, agent, secret, [], "That address is not an OpenClaw gateway.")
                except NotAllowed as e:
                    return e.fix  # the token was accepted (the gateway checks it before the device)
                except AgentError as e:
                    if "credential" in str(e):
                        raise AgentError("The gateway refused that token or password.")
                    raise
        return None if may_send(payload) else no_send_scope(agent.name, identity).fix

    async def submit(self, session, agent, secret: str, message: str, turn: str) -> dict:
        self.carried(turn)  # chat.send has a closed schema with no instruction field: the brief is in the message
        got = await self.link(session, agent).request("chat.send", {"sessionKey": self.key(session, agent), "message": message,
                                                                   "idempotencyKey": f"pointe-{turn}"})
        run = got.get("runId")
        if not run:
            raise AgentError(f"{session.name} did not start the turn.")
        self.waiting.setdefault(run, asyncio.get_running_loop().create_future())
        self.turns[run] = turn
        return {"run": run}

    async def add(self, session, agent, secret: str, carried: dict, handle: dict) -> bool:
        """queueMode "steer": the gateway folds the words into the running turn, which then answers with them applied.
        The run id it returns ends with an empty final and is not a turn of its own."""
        try:
            await self.link(session, agent).request("chat.send", {
                "sessionKey": self.key(session, agent), "message": carried["message"],
                "idempotencyKey": f"pointe-{uuid.uuid4().hex[:12]}", "queueMode": "steer"})
        except AgentError:
            return False  # an older gateway refuses the field: the words go as a turn of their own
        return True

    async def wait(self, session, agent, secret: str, handle: dict) -> Reply:
        future = self.waiting.setdefault(handle["run"], asyncio.get_running_loop().create_future())
        link = self.link(session, agent)
        while not future.done():
            if link.halted:  # no connection will bring the reply
                future.set_exception(AgentError(link.why))
                break
            try:
                await asyncio.wait_for(asyncio.shield(future), 60)
            except asyncio.TimeoutError:
                if link.connects and not link.ready.is_set():
                    continue  # reconnecting: catch_up resolves it from the history
                try:  # still running? a run that ended while this socket was away is in the history
                    await self._resolve_from_history(link, session, agent)
                except Exception:
                    pass
        self.waiting.pop(handle["run"], None)
        self.turns.pop(handle["run"], None)
        self.partial.pop(handle["run"], None)
        return future.result()

    async def stop(self, session, agent, secret: str, handle: dict) -> bool:
        got = await self.link(session, agent).request("chat.abort", {"sessionKey": self.key(session, agent), "runId": handle["run"]})
        return bool(got.get("aborted", True))

    # ---------- events ----------

    def _session_of(self, key: str):
        for sid, session in self.sessions.items():
            agent = self.config(session)
            if agent is not None and self.key(session, agent) == key:
                return session, agent
        return None, None

    def event(self, link: Link, name: str, payload: dict) -> None:
        if name == "chat":
            self._chat(payload)
        elif name == "agent":
            self._agent(payload)
        elif name == "exec.approval.requested":
            request = payload.get("request") or {}
            session, agent = self._session_of(str(request.get("sessionKey") or ""))
            if session is not None and str(payload.get("id")) not in self.asking:
                asyncio.get_running_loop().create_task(self._approve(link, session, payload))
        elif name == "exec.approval.resolved":
            self.answered.add(str(payload.get("id")))

    def _run_of(self, run: str):
        """(the session, Pointe's turn) a run of ours belongs to, or (None, "")."""
        turn = self.turns.get(run)
        if turn is None:
            return None, ""
        for session in self.sessions.values():
            if any(h.get("run") == run for h in (session.harness_data or {}).get("pending") or []):
                return session, turn
        return None, turn

    def _agent(self, payload: dict) -> None:
        """The reply as it is written: `data.delta` adds to it; `data.text` is the whole of a new piece (a turn that
        words were added to starts its answer again)."""
        run, data = str(payload.get("runId") or ""), payload.get("data")
        if payload.get("stream") != "assistant" or not isinstance(data, dict) or run not in self.turns:
            return
        if isinstance(data.get("text"), str) and data["text"]:
            self.partial[run] = data["text"]
        elif isinstance(data.get("delta"), str):
            self.partial[run] = self.partial.get(run, "") + data["delta"]
        else:
            return
        session, turn = self._run_of(run)
        if session is not None:
            self.streamed(session, turn, text=self.partial[run])

    def _chat(self, payload: dict) -> None:
        state = payload.get("state")
        run = str(payload.get("runId") or "")
        if state == "status" and run in self.turns:
            session, turn = self._run_of(run)
            if session is not None and self.PHASES.get(str(payload.get("phase"))):
                self.streamed(session, turn, activity=self.PHASES[str(payload.get("phase"))])
            return
        if state not in ("final", "error", "aborted"):
            return
        session, agent = self._session_of(str(payload.get("sessionKey") or ""))
        if session is None:
            return
        future = self.waiting.get(run)
        # A final with no message of its own: the text is what was streamed for that run (seen for a queued follow-up).
        text = _text(payload.get("message")) or (self.partial.get(run, "").strip() if state == "final" else "")
        if state == "final":
            reply = Reply(text)
        else:
            reply = AgentError("the turn was stopped." if state == "aborted" else
                               f"the turn failed. {str(payload.get('errorMessage') or '')[:300]}".strip())
        session.harness_data["seen"] = max(float(session.harness_data.get("seen") or 0), _stamp(payload.get("message")))
        if future is not None:
            if not future.done():
                (future.set_exception if isinstance(reply, Exception) else future.set_result)(reply)
        elif state == "final" and text:
            self.reply(session, text)  # a reply nobody here asked for: a scheduled job announcing into the conversation

    async def catch_up(self, link: Link) -> None:
        """After a reconnect: replies posted while the socket was away (`chat.history`, newer than the last seen)."""
        for sid in list(self.links):
            if self.links.get(sid) is not link or sid not in self.sessions:
                continue
            session = self.sessions[sid]
            agent = self.config(session)
            if agent is not None:
                try:
                    await self._resolve_from_history(link, session, agent)
                except Exception as e:
                    logger.info(f"agent {session.name}: history not read after a reconnect ({type(e).__name__})")

    async def _resolve_from_history(self, link: Link, session, agent) -> None:
        got = await link.request("chat.history", {"sessionKey": self.key(session, agent), "limit": 20})
        seen = float(session.harness_data.get("seen") or 0)
        ours = {h.get("run") for h in session.harness_data.get("pending") or []}  # one OpenClaw serves every agent
        mine = [run for run in self.waiting if run in ours and not self.waiting[run].done()]
        for message in got.get("messages") or []:
            if not isinstance(message, dict) or message.get("role") != "assistant" or _stamp(message) <= seen:
                continue
            text = _text(message)
            if not text:
                continue
            session.harness_data["seen"] = _stamp(message)
            run = str(message.get("runId") or message.get("openclawRunId") or "")
            target = run if run in mine else (mine[0] if not run and len(mine) == 1 else None)
            if target:
                self.waiting[target].set_result(Reply(text))
                mine.remove(target)
            else:
                self.reply(session, text)

    async def _approve(self, link: Link, session, payload: dict) -> None:
        approval = str(payload.get("id"))
        request = payload.get("request") or {}
        self.asking.add(approval)
        try:
            async def gone() -> bool:
                return approval in self.answered

            where = str(request.get("cwd") or "")
            verdict = await self.hold(session, str(request.get("command") or ""),
                                      f"{session.name} wants to run this" + (f" in {where}" if where else ""), gone)
            if verdict not in ("allow", "deny") or approval in self.answered:
                return  # nobody answered here: the gateway's own timeout and askFallback (deny) decide
            await link.request("exec.approval.resolve", {"id": approval, "decision": "allow-once" if verdict == "allow" else "deny"})
        except Exception as e:
            logger.warning(f"agent {session.name}: approval {approval[:8]} not answered ({type(e).__name__})")
        finally:
            self.asking.discard(approval)

    async def leave(self, session) -> None:
        await super().leave(session)
        link = self.links.pop(session.id, None)
        self.sessions.pop(session.id, None)
        if link is not None:
            await link.close()


def _text(message) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    return "\n\n".join(str(b.get("text") or "").strip() for b in content or []
                       if isinstance(b, dict) and b.get("type") == "text" and str(b.get("text") or "").strip())


def _stamp(message) -> float:
    try:
        return float((message or {}).get("timestamp") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0
