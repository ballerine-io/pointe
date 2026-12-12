#!/usr/bin/env python3
"""`pointe mcp`: an MCP server over stdio, so any agent that speaks MCP can ask the user something through Pointe
(docs/harnesses.md, "Any agent: pointe mcp").

Two tools:
- `ask_human(question, options?, timeout_seconds?)` opens a question in Pointe (a `reported` item: asks.py) and waits
  for the user's answer, given by voice or on a screen. The answer comes back framed as relayed by Pointe; nobody
  answering in time, or the user skipping it, comes back as "No answer".
- `notify_human(text)` tells the user something. Nothing waits.

The question is the agent's words: the daemon quotes them, caps them, and never puts them where the voice model takes
instructions. Pointe passes questions, never approvals: a question that says "approve" is refused (attention.py, rule 1).

The protocol, written from the specification (https://modelcontextprotocol.io/specification, schema.ts at
modelcontextprotocol/modelcontextprotocol 2bbace55): JSON-RPC 2.0, one message per line on stdin and stdout, logs on
stderr only. Dual-era: a request that carries `_meta["io.modelcontextprotocol/protocolVersion"]` is served statelessly
as revision 2026-07-28 (with `server/discover`); an `initialize` handshake selects a legacy revision (2025-11-25 and
earlier) for the life of the process.

Standard library only, and the machine's own python3 (3.9 on a Mac): `bin/pointe mcp` starts it without uv, so an
agent's MCP start-up is fast and cannot be broken by Pointe's environment.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # run with python -I: its own folder is not on the path
from pointe import childenv  # noqa: E402
from pointe import skew  # noqa: E402

MODERN = ("2026-07-28",)
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CLIENT_KEY = "io.modelcontextprotocol/clientInfo"
SERVER_KEY = "io.modelcontextprotocol/serverInfo"
UNSUPPORTED_VERSION = -32022  # schema.ts UNSUPPORTED_PROTOCOL_VERSION
METHOD_NOT_FOUND, INVALID_PARAMS, INVALID_REQUEST, PARSE_ERROR = -32601, -32602, -32600, -32700
POLL_SECS = 25  # one read of the answer waits this long at most (asks.POLL_SECS)
EXIT_SECS = 5.0  # at the end of stdin, how long a running call has to withdraw its question

# What the agent reads with an answer. A spoken answer keeps the voice's own tag (sessions.VOICE_PREFIX), so an agent
# that treats a relayed yes with care does so here too.
VOICE_PREFIX = "[Voice request from the user, relayed by their voice assistant"
FRAMES = {
    "voice": VOICE_PREFIX + ": the user's spoken answer to your question, as transcribed]",
    "typed": "[The user's answer to your question, typed or tapped in Pointe]",
}
NO_ANSWER = {
    "expired": "No answer: nobody answered in time. Go on without it, or ask again later.",
    "dismissed": "No answer: the user skipped the question.",
    "cancelled": "No answer: the question was withdrawn.",
}
NOT_RUNNING = ("Not delivered: Pointe is not running on this machine, so the user was neither asked nor told. They "
               "can start it with `pointe open`.")
# The names agents give themselves in clientInfo, as the user knows them.
KNOWN_CLIENTS = {"claude-code": "Claude Code", "codex-mcp-client": "Codex", "codex": "Codex", "opencode": "OpenCode"}

INSTRUCTIONS = ("Pointe reaches the user wherever they are: by voice when a call is up, else on their screens. Use "
                "ask_human only for a decision you cannot make yourself; it waits for the answer. Use notify_human "
                "for news that needs no answer. Pointe passes words, not approvals: your own permission prompts stay "
                "as they are.")

TOOLS = [
    {"name": "ask_human",
     "title": "Ask the user",
     "description": "Ask the user one short question through Pointe and wait for their answer, spoken or typed. "
                    "Returns their words, or \"No answer\" when nobody answers in time or they skip it. For a decision "
                    "you cannot make yourself; not for permission to run something (your own prompt does that). Do not "
                    "use the word \"approve\": Pointe passes questions, not approvals.",
     "inputSchema": {"type": "object", "properties": {
         "question": {"type": "string", "description": "One short question, read aloud as written (at most 500 "
                                                       "characters)."},
         "options": {"type": "array", "items": {"type": "string"}, "maxItems": 6,
                     "description": "Up to 6 short choices the user can pick from. They can still answer in words."},
         "timeout_seconds": {"type": "number", "minimum": 1, "maximum": 3600,
                             "description": "How long to wait for an answer. Default 600."}},
         "required": ["question"]},
     # It changes nothing the agent works on: it shows a question and waits. A client that asks before read-only
     # tools are used (Codex's "writes" mode) lets it run unasked.
     "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}},
    {"name": "notify_human",
     "title": "Tell the user",
     "description": "Tell the user something through Pointe: shown on their screens, and said aloud when a call is up. "
                    "Nothing waits for an answer; use ask_human for a question.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string", "description": "What to tell the user, short (at most 500 characters)."}},
         "required": ["text"]},
     "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}},
]


def log(text: str) -> None:
    print(f"pointe mcp: {text}", file=sys.stderr, flush=True)


class Daemon:
    """The Pointe on this machine, over HTTP with the CLI token, as bin/voice-ask calls it."""

    def __init__(self, state: Path | None = None, port: int | None = None, bin_dir: Path | None = None):
        self.state = state or Path(os.environ.get("CLAUDE_VOICE_STATE") or Path.home() / ".claude-voice")
        self.port = port or int(os.environ.get("CLAUDE_VOICE_DAEMON_PORT") or 7860)
        self.bin = bin_dir or HERE.parent / "bin"

    def ours(self) -> bool:
        """What listens on the port is Pointe (bin/voice-ours): never send the token to another program there."""
        try:
            return subprocess.run([str(self.bin / "voice-ours")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=10, env=childenv.child_env()).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 15.0) -> tuple[int, dict]:
        """(status, JSON body). Status 0: nothing answered."""
        try:
            token = (self.state / "token").read_text().strip()
        except OSError:
            return 0, {}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            skew.HEADER: skew.header("mcp", skew.version())})
        try:  # no proxy, whatever HTTP_PROXY says: the token goes to 127.0.0.1 and nowhere else
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as response:
                return response.status, _json(response.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, _json(raw) or {"error": skew.sentence(e.code, raw, self.port)}
        except (OSError, ValueError):
            return 0, {}


def _json(raw: bytes) -> dict:
    try:
        got = json.loads(raw)
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def asker(client_info, folder: Path | None = None) -> str:
    """Who asks, as the card and the voice name it: the agent and the folder it works in ("Codex in billing")."""
    name = client_info.get("name") if isinstance(client_info, dict) else None
    name = KNOWN_CLIENTS.get(str(name or "").lower(), str(name or "An agent"))
    folder = Path.cwd() if folder is None else folder
    return f"{name} in {folder.name}" if folder.name and folder != Path.home() and str(folder) != "/" else name


def text_result(text: str, error: bool = False, structured: dict | None = None) -> dict:
    out = {"content": [{"type": "text", "text": text}]}
    if structured is not None:
        out["structuredContent"] = structured
    if error:
        out["isError"] = True
    return out


class Server:
    def __init__(self, daemon: Daemon | None = None, out=None, folder: Path | None = None):
        self.daemon = daemon or Daemon()
        self.out = out or sys.stdout
        self.folder = folder
        self.legacy: str | None = None  # the revision `initialize` chose; None: modern, stateless
        self.client: dict = {}
        self._write = threading.Lock()
        self._cancelled: set = set()
        self._running: dict = {}  # request id -> the question it waits on ("" until opened)
        self._state = threading.Lock()
        self._threads: list = []

    # ---- the wire ----

    def send(self, message: dict) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"))  # json escapes every newline
        with self._write:
            self.out.write(line + "\n")
            self.out.flush()

    def serve(self, stream=None) -> None:
        """Until stdin closes. Each request is answered in order, except tools/call, which runs on its own thread."""
        for raw in stream or sys.stdin:
            raw = raw.strip()
            if raw:
                self.line(raw)
        self.close()
        log("stdin closed: exiting")

    def close(self) -> None:
        """The client is gone: nothing more is sent, and its questions stop waiting on the user's screens."""
        with self._state:
            self._cancelled.update(self._running)
            threads = list(self._threads)
        self._withdraw(list(self._running))
        for thread in threads:
            thread.join(EXIT_SECS)

    def line(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return self.send({"jsonrpc": "2.0", "id": None, "error": {"code": PARSE_ERROR, "message": "Parse error"}})
        if isinstance(message, list):  # a JSON-RPC batch, allowed by 2025-03-26 only: answered as one batch
            replies = [r for r in (self.handle(m, batch=True) for m in message) if r is not None]
            if replies:
                with self._write:
                    self.out.write(json.dumps(replies, ensure_ascii=False, separators=(",", ":")) + "\n")
                    self.out.flush()
            return
        reply = self.handle(message)
        if reply is not None:
            self.send(reply)

    # ---- dispatch ----

    def handle(self, message, batch: bool = False) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "Invalid Request")
        method, rid = message.get("method"), message.get("id")
        if not isinstance(method, str):
            return None  # a response from the client: this server sends no requests, so there is nothing to match
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if "id" not in message:
            self.notification(method, params)
            return None
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        modern = VERSION_KEY in meta
        if method == "initialize":
            return self.initialize(rid, params)
        if modern:
            version = meta.get(VERSION_KEY)
            if version not in MODERN:
                return _error(rid, UNSUPPORTED_VERSION, "Unsupported protocol version",
                              {"supported": [*MODERN, *LEGACY], "requested": version})
            if isinstance(meta.get(CLIENT_KEY), dict):
                if not self.client:
                    log(f"{method}: {version} asked by {meta[CLIENT_KEY].get('name')!r} {meta[CLIENT_KEY].get('version')!r}")
                self.client = meta[CLIENT_KEY]
        elif self.legacy is None and method != "ping":
            # Neither era: no initialize yet and no version on the request. A modern client always sends one.
            return _error(rid, INVALID_PARAMS, "Send initialize first, or name the protocol version in "
                                               f"_meta[\"{VERSION_KEY}\"]", {"supported": [*MODERN, *LEGACY]})
        if method == "ping" and not modern:
            return _result(rid, {})
        if method == "server/discover":
            return _result(rid, {"resultType": "complete", "supportedVersions": [*MODERN, *LEGACY],
                                 "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS,
                                 "ttlMs": 3_600_000, "cacheScope": "public", "_meta": {SERVER_KEY: self.info()}})
        if method == "tools/list":
            tools = TOOLS if modern else [_as_of(self.legacy, t) for t in TOOLS]
            out = {"tools": tools}
            if modern:
                out.update(resultType="complete", ttlMs=3_600_000, cacheScope="public", _meta={SERVER_KEY: self.info()})
            return _result(rid, out)
        if method == "tools/call":
            if batch:
                return _error(rid, INVALID_REQUEST, "tools/call is not taken in a batch")
            self.start_call(rid, params, modern)
            return None
        return _error(rid, METHOD_NOT_FOUND, f"Method not found: {method}")

    def info(self) -> dict:
        return {"name": "pointe", "title": "Pointe", "version": skew.version()}

    def initialize(self, rid, params: dict) -> dict:
        wanted = params.get("protocolVersion")
        self.legacy = wanted if wanted in LEGACY else LEGACY[0]
        self.client = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        log(f"initialize: {self.legacy} asked by {self.client.get('name')!r} {self.client.get('version')!r}")
        info = self.info() if self.legacy >= "2025-06-18" else {"name": "pointe", "version": skew.version()}
        return _result(rid, {"protocolVersion": self.legacy, "capabilities": {"tools": {}}, "serverInfo": info,
                             "instructions": INSTRUCTIONS})

    def notification(self, method: str, params: dict) -> None:
        if method == "notifications/cancelled":
            rid = params.get("requestId")
            with self._state:
                if rid not in self._running:
                    return
                self._cancelled.add(rid)
            self._withdraw([rid])

    def _withdraw(self, rids: list) -> None:
        """The questions these calls wait on stop waiting now: the call's own read then returns, and sends nothing."""
        with self._state:
            waiting = [self._running.get(rid) for rid in rids]
        for ask_id in waiting:
            if ask_id:
                self.daemon.call("POST", f"/voice/ask/{ask_id}/cancel", {})

    # ---- the tools ----

    def start_call(self, rid, params: dict, modern: bool) -> None:
        with self._state:
            self._running[rid] = ""

        def run():
            try:
                result = self.call(rid, params)
            except Exception as e:  # never a traceback on stdout: the agent gets one line
                log(f"tools/call failed: {type(e).__name__}: {e}")
                result = text_result(f"Pointe could not do that: {type(e).__name__}.", error=True)
            with self._state:
                self._running.pop(rid, None)
                cancelled = rid in self._cancelled
                self._cancelled.discard(rid)
            if cancelled:
                return  # the client said the result is unused: nothing more is sent for it
            if isinstance(result, dict) and "error" in result and "code" in result["error"]:
                return self.send({"jsonrpc": "2.0", "id": rid, "error": result["error"]})
            if modern:
                result = {"resultType": "complete", **result}
            self.send(_result(rid, result))

        thread = threading.Thread(target=run, name=f"tools/call {rid}", daemon=True)
        with self._state:
            self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        thread.start()

    def cancelled(self, rid) -> bool:
        with self._state:
            return rid in self._cancelled

    def call(self, rid, params: dict) -> dict:
        name, args = params.get("name"), params.get("arguments")
        args = args if isinstance(args, dict) else {}
        if name == "ask_human":
            if not isinstance(args.get("question"), str):
                return text_result("ask_human needs a question: a string.", error=True)
            secs = args.get("timeout_seconds")
            if secs is not None and (isinstance(secs, bool) or not isinstance(secs, (int, float)) or not math.isfinite(secs)):
                return text_result("timeout_seconds is a number of seconds, 1 to 3600.", error=True)
            return self.ask(rid, args)
        if name == "notify_human":
            if not isinstance(args.get("text"), str):
                return text_result("notify_human needs text: a string.", error=True)
            return self.notify(args["text"])
        return {"error": {"code": INVALID_PARAMS, "message": f"Unknown tool: {name}"}}

    def _open(self, body: dict) -> tuple[dict | None, dict | None]:
        """(the opened question, None) or (None, the tool result that says why not)."""
        if not self.daemon.ours():
            return None, text_result(NOT_RUNNING, error=True)
        status, got = self.daemon.call("POST", "/voice/ask", {**body, "asker": asker(self.client, self.folder)})
        if status == 200 and got.get("id"):
            return got, None
        if status == 0:
            return None, text_result(NOT_RUNNING, error=True)
        if status == 404:
            return None, text_result("This Pointe is too old for pointe mcp: update it (pointe update) and restart it.",
                                     error=True)
        return None, text_result(str(got.get("error") or f"Pointe refused the request ({status})."), error=True)

    def ask(self, rid, args: dict) -> dict:
        body = {"question": args["question"], "options": args.get("options") or []}
        if args.get("timeout_seconds") is not None:
            body["timeout_seconds"] = args["timeout_seconds"]
        opened, problem = self._open(body)
        if problem is not None:
            return problem
        ask_id, gone = opened["id"], 0
        with self._state:
            if rid in self._running:
                self._running[rid] = ask_id
        while True:
            if self.cancelled(rid):
                self.daemon.call("POST", f"/voice/ask/{ask_id}/cancel", {})
                return text_result(NO_ANSWER["cancelled"])
            status, got = self.daemon.call("GET", f"/voice/ask/{ask_id}?wait={POLL_SECS}", timeout=POLL_SECS + 15)
            if status == 200 and got.get("state") != "open":
                return answered(got)
            if status != 200:  # Pointe restarted or stopped: the question went with it
                gone += 1
                if gone >= 3 or status == 404:
                    return text_result("No answer: Pointe stopped while the question waited. Ask again once it runs.")
                time.sleep(1)

    def notify(self, text: str) -> dict:
        opened, problem = self._open({"question": text, "notice": True})
        if problem is not None:
            return problem
        return text_result("Told the user: it is on their screens, and said aloud if a call is up. Nothing waits for "
                           "an answer.", structured={"delivered": True})


def answered(got: dict) -> dict:
    """The tool result for a question that stopped waiting."""
    state = got.get("state")
    if state != "answered":
        return text_result(NO_ANSWER.get(state, NO_ANSWER["expired"]), structured={"answered": False, "reason": state})
    words = str(got.get("text") or "")
    via = got.get("via") or ""
    frame = FRAMES["voice"] if via == "voice" else FRAMES["typed"]
    structured = {"answered": True, "answer": words, "via": via}
    if got.get("option"):
        structured["option"] = got["option"]
    return text_result(f"{frame} {words}", structured=structured)


def _result(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _error(rid, code: int, message: str, data=None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": error}


def _as_of(version: str, tool: dict) -> dict:
    """The tool as a legacy revision knows it: `annotations` came with 2025-03-26, `title` with 2025-06-18."""
    dropped = set() if version >= "2025-06-18" else {"title"} if version >= "2025-03-26" else {"title", "annotations"}
    return {k: v for k, v in tool.items() if k not in dropped}


def main(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print("pointe mcp: an MCP server on stdin and stdout, for an agent's MCP config. Its tools: ask_human (asks you "
              "a question through Pointe and waits for your answer) and notify_human (tells you something). "
              "Claude Code: claude mcp add pointe -- pointe mcp")
        return 0
    if sys.stdin.isatty():
        log("this is an MCP server: an agent starts it (claude mcp add pointe -- pointe mcp). pointe mcp --help says more.")
    # stdout carries MCP messages only: anything printed by mistake goes to stderr instead.
    out, sys.stdout = sys.stdout, sys.stderr
    server = Server(out=out)
    try:
        server.serve()
    except KeyboardInterrupt:  # the client stops its servers with a signal too: end quietly, withdrawing what waits
        server.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
