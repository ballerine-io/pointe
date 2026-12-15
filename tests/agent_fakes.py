"""Fake agent servers for the agent-framework harnesses (docs/design/agents.md): the routes and frames Pointe uses of
OpenClaw's gateway, Hermes's API server, an A2A server and an OpenAI-compatible endpoint, each with state a test can
change. No real framework, no model. Shapes copied from OpenClaw 2026.11.10 and Hermes Agent v0.23.4 as seen live."""

import asyncio
import itertools
import json
import uuid

from aiohttp import WSMsgType, web

TOKEN = "made-up-agent-token"


async def serve(app: web.Application):
    runner = web.AppRunner(app, shutdown_timeout=0.2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    return runner, f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"


def _authed(request) -> bool:
    return request.headers.get("Authorization") == f"Bearer {TOKEN}"


class FakeHermes:
    """/v1/runs: a run is `running` for `polls` reads, then completes; or asks an approval first."""

    def __init__(self):
        self.runs: dict[str, dict] = {}
        self.inputs: list[dict] = []
        self.approvals: list[dict] = []
        self.stops: list[str] = []
        self.polls = 2
        self.approve_command = ""  # a run asks this approval before finishing
        self.answer = "Hermes here: the calendar is clear on Friday."
        self.deltas: list[str] = []  # the reply in pieces, on /events; "" for none (the run is only polled)
        self.delta_gap = 0.01
        self.tool = ""  # a tool the run reports using before it answers
        self.steers: list[tuple[str, dict]] = []
        self.hold: asyncio.Event | None = None  # set by a test: the run's events wait for it before the reply
        self.refuse = False  # set by a test: the key was rotated, a run's status answers 401

    def app(self):
        app = web.Application()
        app.router.add_get("/v1/runs/{rid}/events", self.events)
        app.router.add_post("/v1/runs/{rid}/steer", self.steer)
        app.router.add_get("/health", self.health)
        app.router.add_get("/v1/capabilities", self.capabilities)
        app.router.add_post("/v1/runs", self.start)
        app.router.add_get("/v1/runs/{rid}", self.get)
        app.router.add_post("/v1/runs/{rid}/approval", self.approval)
        app.router.add_post("/v1/runs/{rid}/stop", self.stop)
        app.router.add_get("/api/sessions/{sid}/messages", self.messages)
        return app

    async def health(self, request):
        return web.json_response({"status": "ok", "version": "0.23.4"})

    async def capabilities(self, request):
        if not _authed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"object": "hermes.api_server.capabilities", "features": {"run_submission": True}})

    async def start(self, request):
        if not _authed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        body = await request.json()
        self.inputs.append({**body, "idempotency": request.headers.get("Idempotency-Key")})
        rid = f"run_{uuid.uuid4().hex[:8]}"
        self.runs[rid] = {"run_id": rid, "status": "running", "session_id": body.get("session_id"), "reads": 0,
                          "pending_controls": [], "output": ""}
        if self.approve_command:
            self.runs[rid]["pending_controls"] = [{"kind": "approval", "prompt_id": f"p{rid}", "execution_generation": 1,
                                                   "command": self.approve_command, "description": "recursive delete",
                                                   "choices": ["once", "deny", "session", "always"]}]
            self.runs[rid]["status"] = "waiting_for_approval"
        return web.json_response({"run_id": rid, "status": "started"})

    async def get(self, request):
        if self.refuse:
            return web.json_response({"error": "unauthorized"}, status=401)
        run = self.runs.get(request.match_info["rid"])
        if run is None:
            return web.json_response({"error": "not found"}, status=404)
        run["reads"] += 1
        if run["status"] == "running" and run["reads"] > self.polls and not self.deltas:
            run["status"], run["output"] = "completed", self.answer
        return web.json_response({k: v for k, v in run.items() if k != "reads"})

    async def events(self, request):
        """The run's events as Hermes v0.23.4 sends them: `: open`, then `id:` and `data:` lines, then `: stream closed`."""
        run = self.runs.get(request.match_info["rid"])
        if run is None or not _authed(request):
            return web.json_response({"error": "not found"}, status=404)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        seq = itertools.count()

        async def send(event: dict) -> None:
            n = next(seq)
            await response.write(f"id: {n}\ndata: {json.dumps({**event, 'run_id': run['run_id'], 'seq': n})}\n\n".encode())
        await response.write(b": open\n\n")
        if self.tool:
            await send({"event": "tool.started", "tool": self.tool, "preview": "..."})
            await send({"event": "tool.completed", "tool": self.tool, "error": False})
        if self.hold is not None:
            await self.hold.wait()
        for piece in self.deltas:
            await send({"event": "message.delta", "delta": piece})
            await asyncio.sleep(self.delta_gap)
        if self.deltas:
            run["status"], run["output"] = "completed", "".join(self.deltas) + "".join(f" {t}" for _, t in run.get("steered", []))
            await send({"event": "run.completed", "output": run["output"]})
        await response.write(b": stream closed\n\n")
        return response

    async def steer(self, request):
        run = self.runs.get(request.match_info["rid"])
        body = await request.json()
        self.steers.append((request.match_info["rid"], body))
        if run is None or run["status"] != "running":
            return web.json_response({"error": "not running"}, status=404)
        return web.json_response({"object": "hermes.run.steer", "run_id": run["run_id"], "accepted": True})

    async def approval(self, request):
        run = self.runs[request.match_info["rid"]]
        body = await request.json()
        self.approvals.append(body)
        run["pending_controls"] = []
        run["status"] = "completed"
        run["output"] = "Done, the folder is gone." if body["choice"] == "once" else "You denied it, so nothing ran."
        return web.json_response({"status": "resolved"})

    async def stop(self, request):
        self.stops.append(request.match_info["rid"])
        self.runs[request.match_info["rid"]]["status"] = "cancelled"
        return web.json_response({"status": "stopping"})

    async def messages(self, request):
        return web.json_response({"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "From the history."}]})


class FakeOpenClaw:
    """The gateway WebSocket: challenge, connect, chat.send (a final `chat` event after a moment), chat.abort,
    chat.history, and an exec approval before the reply when `approve_command` is set.

    `remote` makes it enforce OpenClaw's rule for a connection that is not a direct loopback one (2026.9.36 and
    2026.11.10, src/gateway: resolvePairingLocality, evaluateMissingDeviceIdentity): no device identity -> the token is
    accepted with scopes []; an identity whose signature does not verify -> DEVICE_AUTH_*; a valid one not yet approved
    -> NOT_PAIRED with a request id (the same one while it waits); approved (`approve()`) -> the scopes it asked for.
    Scope-gated methods answer FORBIDDEN "missing scope", as the gateway does.

    Device tokens, as 2026.9.1 issues and checks them (docs/gateway/protocol.md "Auth"; src/gateway/server/ws-connection/
    auth-context.ts, src/infra/device-pairing-tokens.ts): a shared-token connect of an approved device gets
    `hello-ok.auth.deviceToken` (the one it has, while it covers the scopes). A connect whose token is not the shared one
    is checked as that device's token: refused as AUTH_DEVICE_TOKEN_MISMATCH when it came in `auth.deviceToken`, as
    AUTH_TOKEN_MISMATCH when only in `auth.token` (the gateway then reports the shared check that failed), and as
    AUTH_SCOPE_MISMATCH when it covers fewer scopes than asked. `rotate()`, `revoke()` and `remove()` are `openclaw
    devices rotate|revoke|remove`; `change_token()` changes the shared token, which a backend client's device token
    survives (it is issued with no shared-auth issuer). On the gateway's own loopback no device token is issued."""

    def __init__(self, remote: bool = False):
        self.remote = remote
        self.pending: dict[str, dict] = {}  # device id -> its pairing request
        self.paired: dict[str, list[str]] = {}  # device id -> approved scopes
        self.device_tokens: dict[str, dict] = {}  # device id -> {"token", "scopes"}: its operator token
        self.token = TOKEN  # the shared token (change_token)
        self.sent: list[dict] = []
        self.connects: list[dict] = []
        self.resolved: list[dict] = []
        self.aborted: list[dict] = []
        self.approve_command = ""
        self.answer = "OpenClaw here: I booked the table for seven."
        self.pieces: list[str] = []  # the reply as `agent` events, stream "assistant"; none: only the final
        self.piece_gap = 0.01
        self.steered: list[dict] = []  # chat.send with queueMode "steer"
        self.hold: asyncio.Event | None = None  # set by a test: the turn waits for it before it answers
        self.history: list[dict] = []
        self.sockets: list[web.WebSocketResponse] = []
        self._ids = itertools.count(1)

    def app(self):
        app = web.Application()
        app.router.add_get("/", self.ws)
        return app

    async def broadcast(self, event: str, payload: dict) -> None:
        for ws in list(self.sockets):
            if not ws.closed:
                await ws.send_json({"type": "event", "event": event, "payload": payload, "seq": next(self._ids)})

    def approve(self, request_id: str) -> None:
        """`openclaw devices approve <requestId>`."""
        device, request = next((d, r) for d, r in self.pending.items() if r["requestId"] == request_id)
        self.paired[device] = request["scopes"]
        del self.pending[device]

    def rotate(self, device_id: str, scopes: list[str] | None = None) -> str:
        """`openclaw devices rotate --device <id> --role operator [--scope ...]`: a new token; the old one is refused."""
        held = self.device_tokens.get(device_id) or {"scopes": self.paired[device_id]}
        self.device_tokens[device_id] = {"token": f"device-token-{uuid.uuid4().hex}",
                                         "scopes": list(scopes if scopes is not None else held["scopes"])}
        return self.device_tokens[device_id]["token"]

    def revoke(self, device_id: str) -> None:
        """`openclaw devices revoke --device <id> --role operator`: the device stays paired, its token is gone."""
        self.device_tokens.pop(device_id, None)

    def remove(self, device_id: str) -> None:
        """`openclaw devices remove <id>`: its pairing and its token."""
        self.paired.pop(device_id, None)
        self.device_tokens.pop(device_id, None)

    def change_token(self, token: str) -> None:
        """The owner sets a new shared token (`openclaw configure --section gateway`)."""
        self.token = token

    def _issue(self, device_id: str, scopes: list[str]) -> str:
        """ensureDeviceToken: the token the device has while it covers `scopes`, else a new one."""
        held = self.device_tokens.get(device_id)
        if held is None or not set(scopes) <= set(held["scopes"]):
            return self.rotate(device_id, scopes)
        return held["token"]

    def _admit(self, params: dict, nonce: str, ts: int) -> tuple[list[str] | None, dict | None, str | None]:
        """(the scopes this connection gets, or the error that refuses it; the device token hello-ok carries)."""
        auth, device = params.get("auth") or {}, params.get("device")
        if auth.get("token") == self.token:
            scopes, error = self._grant(params, nonce, ts)
            issued = None
            if error is None and self.remote and device and device["id"] in self.paired:
                issued = self._issue(device["id"], scopes)
            return scopes, error, issued
        candidate = auth.get("deviceToken") or auth.get("token")
        # Without a device there is no device-token candidate: only the shared check, which failed.
        code = "AUTH_DEVICE_TOKEN_MISMATCH" if device and auth.get("deviceToken") else "AUTH_TOKEN_MISMATCH"
        if device and candidate and verify_device(device, params, nonce, ts):
            held = self.device_tokens.get(device["id"]) if device["id"] in self.paired else None
            if held is not None and held["token"] == candidate:
                asked = list(params.get("scopes") or [])
                if set(asked) <= set(held["scopes"]):
                    return asked, None, candidate
                code = "AUTH_SCOPE_MISMATCH"
        return None, {"code": "INVALID_REQUEST", "message": "unauthorized", "details": {"code": code}}, None

    def _grant(self, params: dict, nonce: str, ts: int) -> tuple[list[str] | None, dict | None]:
        """(the scopes this connection gets, or the error that refuses it)."""
        asked = list(params.get("scopes") or [])
        device = params.get("device")
        if not self.remote:
            return asked, None  # the trusted direct-loopback backend: its scopes, device or not
        if not device:
            return [], None
        if not verify_device(device, params, nonce, ts):
            return None, {"code": "INVALID_REQUEST", "message": "device signature invalid",
                          "details": {"code": "DEVICE_AUTH_SIGNATURE_INVALID", "reason": "device-signature"}}
        if device["id"] in self.paired:
            return [s for s in asked if s in self.paired[device["id"]]], None
        request = self.pending.setdefault(device["id"], {"requestId": str(uuid.uuid4()), "scopes": asked})
        return None, {"code": "NOT_PAIRED", "message": "pairing required: device is not approved yet",
                      "details": {"code": "PAIRING_REQUIRED", "reason": "not-paired", "requestId": request["requestId"],
                                  "deviceId": device["id"], "requestedRole": "operator", "requestedScopes": asked}}

    async def ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        nonce, ts = uuid.uuid4().hex, 1795734223229
        await ws.send_json({"type": "event", "event": "connect.challenge", "payload": {"nonce": nonce, "ts": ts}})
        scopes: list[str] = []
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            frame = json.loads(msg.data)
            method, params, rid = frame.get("method"), frame.get("params") or {}, frame.get("id")
            if method == "connect":
                self.connects.append(params)
                scopes, error, issued = self._admit(params, nonce, ts)
                if error is not None:
                    await ws.send_json({"type": "res", "id": rid, "ok": False, "error": error})
                    await ws.close()
                    break
                self.sockets.append(ws)
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {
                    "type": "hello-ok", "protocol": 4, "auth": {"role": "operator", "scopes": scopes,
                                                                **({"deviceToken": issued} if issued else {})}}})
            elif method in SCOPE_OF and SCOPE_OF[method] not in scopes:
                await ws.send_json({"type": "res", "id": rid, "ok": False, "error": {
                    "code": "FORBIDDEN", "message": f"missing scope: {SCOPE_OF[method]}"}})
            elif method == "chat.send" and params.get("queueMode") == "steer":
                # As 2026.11.10 does: a run id of its own, whose `final` carries no message; the running turn answers.
                self.steered.append(params)
                run = f"steer-{len(self.steered)}"
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {"runId": run, "status": "started"}})
                await self.broadcast("chat", {"runId": run, "sessionKey": params["sessionKey"], "seq": 1, "state": "final"})
            elif method == "chat.send":
                self.sent.append(params)
                run = f"run-{len(self.sent)}"
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {"runId": run, "status": "started"}})
                asyncio.get_running_loop().create_task(self._turn(params, run))
            elif method == "exec.approval.resolve":
                self.resolved.append(params)
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {"ok": True}})
                await self.broadcast("exec.approval.resolved", {"id": params["id"], "decision": params["decision"]})
            elif method == "chat.abort":
                self.aborted.append(params)
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {"aborted": True}})
                await self.broadcast("chat", {"runId": params["runId"], "sessionKey": params["sessionKey"], "state": "aborted"})
            elif method == "chat.history":
                await ws.send_json({"type": "res", "id": rid, "ok": True, "payload": {"messages": self.history}})
            else:
                await ws.send_json({"type": "res", "id": rid, "ok": False, "error": {"code": "UNKNOWN_METHOD"}})
        return ws

    async def _turn(self, params: dict, run: str) -> None:
        await asyncio.sleep(0.05)
        key = params["sessionKey"]
        if self.approve_command:
            approval = f"appr-{run}"
            await self.broadcast("exec.approval.requested", {"id": approval, "request": {
                "command": self.approve_command, "cwd": "/home/node/.openclaw/workspace", "sessionKey": key, "runId": run}})
            while not any(r["id"] == approval for r in self.resolved):
                await asyncio.sleep(0.02)
            decision = next(r["decision"] for r in self.resolved if r["id"] == approval)
            text = "Ran it." if decision == "allow-once" else "The operator declined, so I did not run it."
        else:
            text = self.answer
        await self.broadcast("chat", {"runId": run, "sessionKey": key, "state": "status", "phase": "starting_model"})
        if self.hold is not None:
            await self.hold.wait()
        if self.pieces:
            text = "".join(self.pieces) + "".join(f" {s['message'].split('] ')[-1]}" for s in self.steered)
            for i, piece in enumerate(self.pieces):
                data = {"text": piece, "delta": piece} if i == 0 else {"delta": piece}
                await self.broadcast("agent", {"runId": run, "stream": "assistant", "data": data, "agentId": "main"})
                await asyncio.sleep(self.piece_gap)
            await self.broadcast("chat", {"runId": run, "sessionKey": key, "state": "delta", "deltaText": "", "replace": True,
                                          "message": {"role": "assistant", "content": [{"type": "text", "text": ""}]}})
        await self.broadcast("chat", {"runId": run, "sessionKey": key, "state": "delta", "deltaText": text[:5]})
        await self.broadcast("chat", {"runId": run, "sessionKey": key, "state": "final", "message": {
            "role": "assistant", "content": [{"type": "text", "text": text}], "timestamp": 1795734223229}})


SCOPE_OF = {"chat.send": "operator.write", "chat.abort": "operator.write", "chat.history": "operator.read",
            "exec.approval.resolve": "operator.approvals"}


def verify_device(device: dict, params: dict, nonce: str, ts: int) -> bool:
    """The gateway's checks on connect.params.device: the id is the key's fingerprint, the nonce and time are the
    challenge's, and the Ed25519 signature verifies over the v3 payload (resolveDeviceSignaturePayloadVersion)."""
    import base64
    import hashlib

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    def raw(text: str) -> bytes:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

    try:
        key = raw(device["publicKey"])
        if hashlib.sha256(key).hexdigest() != device["id"] or device["nonce"] != nonce or device["signedAt"] != ts:
            return False
        client = params["client"]
        lower = lambda v: v.strip().lower() if isinstance(v, str) else ""  # noqa: E731
        payload = "|".join(["v3", device["id"], client["id"], client["mode"], params["role"], ",".join(params["scopes"]),
                            str(ts), (params.get("auth") or {}).get("token") or "", nonce, lower(client.get("platform")),
                            lower(client.get("deviceFamily"))])
        Ed25519PublicKey.from_public_bytes(key).verify(raw(device["signature"]), payload.encode())
        return True
    except (InvalidSignature, KeyError, ValueError, TypeError):
        return False


class FakeA2A:
    """An A2A 1.0 server (`SendMessage` returns a working task, `GetTask` completes it), or a pre-1.0 one (`old`)."""

    def __init__(self, old: bool = False):
        self.old = old
        self.calls: list[dict] = []
        self.tasks: dict[str, int] = {}
        self.answer = "The A2A agent says: three open invoices."
        self.pieces: list[str] = []  # the card says it streams, and SendStreamingMessage sends the reply in these pieces

    def app(self):
        app = web.Application()
        app.router.add_get("/.well-known/agent-card.json", self.card)
        app.router.add_post("/rpc", self.rpc)
        return app

    async def card(self, request):
        base = f"http://{request.host}"
        if self.old:
            return web.json_response({"name": "old", "url": base + "/rpc", "protocolVersion": "0.3.0"})
        return web.json_response({"name": "fake", "capabilities": {"streaming": bool(self.pieces)},
                                  "supportedInterfaces": [{"url": base + "/rpc", "protocolBinding": "JSONRPC",
                                                           "protocolVersion": "1.0"}]})

    async def rpc(self, request):
        if not _authed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        body = await request.json()
        self.calls.append(body)
        method, params = body["method"], body.get("params") or {}
        new = {"SendMessage", "GetTask", "CancelTask"}
        if self.old and method in new:
            return web.json_response({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "Method not found"}})
        if method == "SendStreamingMessage" and self.pieces:
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            tid = f"task-{len(self.tasks) + 1}"
            self.tasks[tid] = 0

            async def send(result: dict) -> None:
                await response.write(f"data: {json.dumps({'jsonrpc': '2.0', 'id': body['id'], 'result': result})}\n\n".encode())
            await send({"task": {"id": tid, "contextId": params["message"].get("contextId"), "status": {"state": "TASK_STATE_WORKING"}}})
            for i, piece in enumerate(self.pieces):
                await send({"artifactUpdate": {"taskId": tid, "artifact": {"artifactId": "a1", "parts": [{"text": piece}]},
                                               "append": i > 0, "lastChunk": i == len(self.pieces) - 1}})
                await asyncio.sleep(0.01)
            await send({"statusUpdate": {"taskId": tid, "status": {"state": "TASK_STATE_COMPLETED"}}})
            return response
        if method in ("SendMessage", "message/send"):
            tid = f"task-{len(self.tasks) + 1}"
            self.tasks[tid] = 0
            state = "working" if self.old else "TASK_STATE_WORKING"
            return web.json_response({"jsonrpc": "2.0", "id": body["id"], "result": {"task": {
                "id": tid, "contextId": params["message"].get("contextId"), "status": {"state": state}}}})
        if method in ("GetTask", "tasks/get"):
            self.tasks[params["id"]] += 1
            done = self.tasks[params["id"]] >= 2
            state = ("completed" if done else "working") if self.old else ("TASK_STATE_COMPLETED" if done else "TASK_STATE_WORKING")
            return web.json_response({"jsonrpc": "2.0", "id": body["id"], "result": {"task": {
                "id": params["id"], "status": {"state": state},
                **({"artifacts": [{"artifactId": "a1", "parts": [{"text": self.answer}]}]} if done else {})}}})
        return web.json_response({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "Method not found"}})


class FakeOpenAI:
    """/v1/models and /v1/chat/completions: the reply says how many messages it was sent."""

    def __init__(self):
        self.bodies: list[dict] = []
        self.pieces: list[str] = []  # with `stream: true`, the reply as server-sent chunks; none: one JSON answer

    def app(self):
        app = web.Application()
        app.router.add_get("/v1/models", self.models)
        app.router.add_post("/v1/chat/completions", self.chat)
        return app

    async def models(self, request):
        if not _authed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response({"object": "list", "data": [{"id": "agent-model"}]})

    async def chat(self, request):
        if not _authed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        body = await request.json()
        self.bodies.append(body)
        if self.pieces and body.get("stream"):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            for piece in self.pieces:
                chunk = {"choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
                await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
                await asyncio.sleep(0.01)
            await response.write(b'data: {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n')
            return response
        return web.json_response({"choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant", "content": f"I have {len(body['messages'])} messages from you."}}]})
