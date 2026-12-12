"""`pointe mcp` (pointe/mcp_server.py), driven as an MCP client drives it: JSON-RPC lines on stdin, answers on stdout.
The protocol is checked against the specification's own rules (schema.ts 2026-07-28 and 2025-11-25): the legacy
`initialize` handshake, the modern per-request `_meta` with `server/discover`, `UnsupportedProtocolVersionError`,
cancellation, and nothing on stdout but MCP messages. Then the real daemon routes answer behind it (tests/test_asks.py
covers them alone). Offline: no model, no network.

uv run pytest -q tests/test_mcp_server.py
"""

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import mcp_server as m  # noqa: E402

MODERN_META = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                         "io.modelcontextprotocol/clientInfo": {"name": "codex-mcp-client", "version": "0.160.0"},
                         "io.modelcontextprotocol/clientCapabilities": {}}}


class FakeDaemon:
    """Answers the routes asks.py serves, from a script: `reads` are the successive answers to GET /voice/ask/<id>.
    With none left, a read waits as the real one does (up to its `wait`) and returns only when the question is
    withdrawn: so only a cancel POST ends a call that waits."""

    def __init__(self, running=True, opened=(200, {"id": "abc123def456", "state": "open"}), reads=()):
        self.running, self.opened, self.reads = running, opened, list(reads)
        self.calls: list[tuple[str, str, dict | None]] = []
        self.withdrawn = threading.Event()

    def ours(self):
        return self.running

    def call(self, method, path, body=None, timeout=15.0):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/voice/ask":
            return self.opened
        if method == "GET":
            if not self.reads:
                if self.withdrawn.wait(m.POLL_SECS):
                    return 200, {"state": "cancelled"}
                return 200, {"state": "open"}
            return self.reads.pop(0)
        self.withdrawn.set()
        return 200, {"state": "cancelled"}


class Wire:
    """A client on the server's stdin and stdout."""

    def __init__(self, daemon=None, folder=Path("/work/billing")):
        self.out = io.StringIO()
        self.server = m.Server(daemon or FakeDaemon(), out=self.out, folder=folder)

    def send(self, message):
        self.server.line(json.dumps(message))

    def messages(self):
        return [json.loads(line) for line in self.out.getvalue().splitlines()]

    def reply(self, rid, wait=3.0):
        deadline = time.time() + wait
        while time.time() < deadline:
            found = [x for x in self.messages() if x.get("id") == rid]
            if found:
                return found[-1]
            time.sleep(0.01)
        return None

    def legacy(self, version="2025-06-18", client="claude-code"):
        self.send({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                   "params": {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": client, "version": "1"}}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self.reply(0)

    def call(self, rid, name, arguments, meta=None):
        self.send({"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                   "params": {"name": name, "arguments": arguments, **(meta or {})}})


# ---------- the two eras ----------

@pytest.mark.parametrize("asked,got", [("2025-11-25", "2025-11-25"), ("2025-06-18", "2025-06-18"),
                                       ("2025-03-26", "2025-03-26"), ("2024-11-05", "2024-11-05"),
                                       ("2099-01-01", "2025-11-25")])
def test_initialize_answers_with_the_version_asked_or_its_latest_legacy_one(asked, got):
    reply = Wire().legacy(asked)
    assert reply["result"]["protocolVersion"] == got
    assert reply["result"]["capabilities"] == {"tools": {}}
    assert reply["result"]["serverInfo"]["name"] == "pointe"


def test_legacy_tools_list_and_ping():
    wire = Wire()
    wire.legacy("2025-03-26")
    wire.send({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    wire.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    tools = wire.reply(1)["result"]["tools"]
    assert [t["name"] for t in tools] == ["ask_human", "notify_human"]
    assert all("title" not in t and t["annotations"]["readOnlyHint"] for t in tools)  # title came with 2025-06-18
    wire.legacy("2024-11-05")
    wire.send({"jsonrpc": "2.0", "id": 8, "method": "tools/list"})
    assert all("annotations" not in t for t in wire.reply(8)["result"]["tools"])  # annotations with 2025-03-26
    assert all(t["inputSchema"]["type"] == "object" for t in tools)
    assert "resultType" not in wire.reply(1)["result"]
    assert wire.reply(2) == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_modern_discover_names_every_version_and_the_tools_capability():
    wire = Wire()
    wire.send({"jsonrpc": "2.0", "id": "discover-1", "method": "server/discover", "params": MODERN_META})
    result = wire.reply("discover-1")["result"]
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
    assert result["capabilities"] == {"tools": {}}
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "pointe"
    assert result["ttlMs"] >= 0 and result["cacheScope"] in ("public", "private")


def test_modern_tools_list_is_a_complete_cacheable_result():
    wire = Wire()
    wire.send({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": MODERN_META})
    result = wire.reply(7)["result"]
    assert result["resultType"] == "complete" and "ttlMs" in result and "cacheScope" in result
    assert [t["title"] for t in result["tools"]] == ["Ask the user", "Tell the user"]


def test_an_unsupported_version_gets_the_specs_error_with_the_list():
    wire = Wire()
    wire.send({"jsonrpc": "2.0", "id": 1, "method": "tools/list",
               "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01",
                                    "io.modelcontextprotocol/clientCapabilities": {}}}})
    error = wire.reply(1)["error"]
    assert error["code"] == -32022 and error["message"] == "Unsupported protocol version"
    assert error["data"]["requested"] == "1900-01-01" and "2026-07-28" in error["data"]["supported"]


def test_a_request_of_neither_era_is_refused_not_guessed():
    wire = Wire()
    wire.send({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert wire.reply(1)["error"]["code"] == -32602


def test_unknown_method_parse_error_and_a_batch():
    wire = Wire()
    wire.legacy("2025-03-26")
    wire.send({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
    assert wire.reply(3)["error"]["code"] == -32601
    wire.server.line("{not json")
    assert wire.messages()[-1]["error"]["code"] == -32700
    wire.server.line(json.dumps([{"jsonrpc": "2.0", "id": 4, "method": "ping"},
                                 {"jsonrpc": "2.0", "method": "notifications/initialized"}]))
    assert json.loads(wire.out.getvalue().splitlines()[-1]) == [{"jsonrpc": "2.0", "id": 4, "result": {}}]


# ---------- ask_human ----------

def test_a_spoken_answer_comes_back_with_the_voices_own_tag():
    from pointe import sessions

    daemon = FakeDaemon(reads=[(200, {"state": "open"}),
                               (200, {"state": "answered", "text": "postgres", "via": "voice", "option": "postgres"})])
    wire = Wire(daemon)
    wire.legacy(client="codex-mcp-client")
    wire.call(5, "ask_human", {"question": "Which database?", "options": ["postgres", "sqlite"], "timeout_seconds": 90})
    result = wire.reply(5)["result"]
    text = result["content"][0]["text"]
    assert text.startswith(sessions.VOICE_PREFIX) and text.endswith("] postgres")  # the existing relayed-by-voice tag
    assert result["structuredContent"] == {"answered": True, "answer": "postgres", "via": "voice", "option": "postgres"}
    assert "isError" not in result
    assert daemon.calls[0] == ("POST", "/voice/ask", {"question": "Which database?", "options": ["postgres", "sqlite"],
                                                      "timeout_seconds": 90, "asker": "Codex in billing"})


def test_a_typed_answer_says_it_was_typed_and_modern_results_are_complete():
    daemon = FakeDaemon(reads=[(200, {"state": "answered", "text": "sqlite", "via": "page"})])
    wire = Wire(daemon)
    wire.call(5, "ask_human", {"question": "Which?"}, MODERN_META)
    result = wire.reply(5)["result"]
    assert result["resultType"] == "complete"
    assert result["content"][0]["text"] == f"{m.FRAMES['typed']} sqlite"


@pytest.mark.parametrize("state,words", [("expired", "nobody answered in time"), ("dismissed", "skipped")])
def test_no_answer_is_said_plainly_and_is_not_an_error(state, words):
    wire = Wire(FakeDaemon(reads=[(200, {"state": state})]))
    wire.legacy()
    wire.call(5, "ask_human", {"question": "Which?"})
    result = wire.reply(5)["result"]
    assert result["content"][0]["text"].startswith("No answer:") and words in result["content"][0]["text"]
    assert "isError" not in result and result["structuredContent"]["answered"] is False


def test_with_pointe_stopped_nobody_is_asked_and_it_says_so():
    daemon = FakeDaemon(running=False)
    wire = Wire(daemon)
    wire.legacy()
    wire.call(5, "ask_human", {"question": "Which?"})
    result = wire.reply(5)["result"]
    assert result["isError"] is True and result["content"][0]["text"] == m.NOT_RUNNING
    assert daemon.calls == []  # the token never went to a port Pointe does not hold


def test_a_refusal_reaches_the_agent_in_words():
    wire = Wire(FakeDaemon(opened=(400, {"error": "Pointe passes questions, not approvals: ..."})))
    wire.legacy()
    wire.call(5, "ask_human", {"question": "Approve it?"})
    result = wire.reply(5)["result"]
    assert result["isError"] is True and "not approvals" in result["content"][0]["text"]


def test_pointe_stopping_mid_wait_ends_the_call():
    wire = Wire(FakeDaemon(reads=[(0, {}), (0, {}), (0, {})]))
    wire.legacy()
    wire.call(5, "ask_human", {"question": "Which?"})
    assert wire.reply(5, wait=6)["result"]["content"][0]["text"].startswith("No answer: Pointe stopped")


def test_a_cancelled_call_withdraws_the_question_and_sends_nothing_more():
    daemon = FakeDaemon()
    wire = Wire(daemon)
    wire.legacy()
    wire.call(9, "ask_human", {"question": "Which?"})
    deadline = time.time() + 2
    while not any(c[0] == "GET" for c in daemon.calls) and time.time() < deadline:
        time.sleep(0.01)
    wire.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 9, "reason": "user"}})
    deadline = time.time() + 2
    while ("POST", "/voice/ask/abc123def456/cancel", {}) not in daemon.calls and time.time() < deadline:
        time.sleep(0.01)
    assert ("POST", "/voice/ask/abc123def456/cancel", {}) in daemon.calls
    time.sleep(0.1)
    assert wire.reply(9, wait=0.1) is None  # the spec: no further message for a cancelled request


def test_stdin_closing_withdraws_what_still_waits():
    daemon = FakeDaemon()
    wire = Wire(daemon)
    wire.legacy()
    wire.call(9, "ask_human", {"question": "Which?"})
    deadline = time.time() + 2
    while not any(c[0] == "GET" for c in daemon.calls) and time.time() < deadline:
        time.sleep(0.01)
    wire.server.serve(io.StringIO(""))
    assert ("POST", "/voice/ask/abc123def456/cancel", {}) in daemon.calls


def test_notify_human_returns_at_once():
    daemon = FakeDaemon()
    wire = Wire(daemon)
    wire.legacy()
    wire.call(6, "notify_human", {"text": "The deploy finished."})
    assert wire.reply(6)["result"]["structuredContent"] == {"delivered": True}
    assert daemon.calls == [("POST", "/voice/ask", {"question": "The deploy finished.", "notice": True,
                                                   "asker": "Claude Code in billing"})]


def test_bad_arguments_and_an_unknown_tool():
    daemon = FakeDaemon()
    wire = Wire(daemon)
    wire.legacy()
    wire.call(1, "ask_human", {"question": 3})
    wire.call(2, "nope", {})
    assert wire.reply(1)["result"]["isError"] is True
    assert wire.reply(2)["error"]["code"] == -32602
    for rid, secs in enumerate(("600", True, None), start=3):
        wire.call(rid, "ask_human", {"question": "Which?", "timeout_seconds": secs})
    wire.server.line('{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"ask_human",'
                     '"arguments":{"question":"Which?","timeout_seconds":NaN}}}')  # Python's JSON reads NaN
    for rid in (3, 4, 7):
        assert "timeout_seconds is a number" in wire.reply(rid)["result"]["content"][0]["text"]
    assert [c for c in daemon.calls if c[0] == "POST"] == [("POST", "/voice/ask", {"question": "Which?", "options": [],
                                                           "asker": "Claude Code in billing"})]  # only the None one
    wire.server.close()


def test_the_token_never_goes_through_a_proxy(tmp_path, monkeypatch):
    """HTTP_PROXY set in the agent's environment must not receive the CLI token meant for 127.0.0.1."""
    import http.server

    seen = {"proxy": [], "pointe": []}

    def server(name):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen[name].append(self.headers.get("authorization"))
                body = b'{"state": "open"}'
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd

    proxy, pointe = server("proxy"), server("pointe")
    for name in ("http_proxy", "HTTP_PROXY"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_port}")
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "token").write_text("secret")
    status, _ = m.Daemon(tmp_path, pointe.server_port).call("GET", "/voice/ask/x")
    proxy.shutdown(), pointe.shutdown()
    assert status == 200 and seen == {"proxy": [], "pointe": ["Bearer secret"]}


def test_python3_as_apples_placeholder_is_named_not_run(tmp_path):
    """Without the Command Line Tools, /usr/bin/python3 opens an install dialog: `pointe mcp` says so instead."""
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, body in (("uname", "echo Darwin"), ("xcode-select", "exit 2")):
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    if not Path("/usr/bin/python3").exists():
        pytest.skip("no /usr/bin/python3 here")
    copy = tmp_path / "copy" / "bin"  # a copy with no Python of its own yet: with one, the placeholder is never run
    copy.mkdir(parents=True)
    shutil.copy(ROOT / "bin" / "pointe", copy / "pointe")
    got = subprocess.run([str(copy / "pointe"), "mcp"], capture_output=True, text=True, timeout=30,
                         env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path)}, stdin=subprocess.DEVNULL)
    assert got.returncode == 1 and got.stdout == "" and "xcode-select --install" in got.stderr


def test_the_asker_is_the_agent_and_its_folder():
    assert m.asker({"name": "opencode"}, Path("/w/shop")) == "OpenCode in shop"
    assert m.asker({"name": "my-agent"}, Path.home()) == "my-agent"
    assert m.asker({}, Path("/")) == "An agent"


# ---------- the process itself ----------

def test_the_process_writes_only_mcp_lines_on_stdout(tmp_path):
    """bin/pointe mcp with the machine's own python3, as an agent starts it; no Pointe on its state folder."""
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "CLAUDE_VOICE_DAEMON_PORT": "1"}
    process = subprocess.Popen([str(ROOT / "bin" / "pointe"), "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, env=env)
    for message in [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                     "params": {"name": "ask_human", "arguments": {"question": "Which?\nline two"}}}]:
        process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()
    replies = [json.loads(process.stdout.readline()) for _ in range(3)]  # every line is one JSON-RPC message
    process.stdin.close()
    assert process.wait(timeout=30) == 0
    assert process.stdout.read() == ""
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert replies[2]["result"]["content"][0]["text"] == m.NOT_RUNNING
    assert "stdin closed" in process.stderr.read()


# ---------- behind it, the real daemon ----------

def test_end_to_end_a_tap_answers_the_agent(d, tmp_path, monkeypatch):
    """The MCP server's HTTP calls go to the daemon's real routes (in process); the page's tap answers."""
    from pointe import attention

    store = attention.Store(tmp_path / "state")
    monkeypatch.setattr(d, "ATTENTION", store)
    d.ASKS.asks.clear()
    from test_orchestrator import client_for

    agent_side, page = client_for(d), client_for(d)

    class InProcess(m.Daemon):
        def ours(self):
            return True

        def call(self, method, path, body=None, timeout=15.0):
            path = path.replace("wait=25", "wait=0.2")
            r = agent_side.request(method, path, json=body, headers={"authorization": "Bearer secret"})
            return r.status_code, r.json()

    wire = Wire(InProcess())
    wire.legacy(client="claude-code")
    wire.call(11, "ask_human", {"question": "Ship it today or tomorrow?", "options": ["today", "tomorrow"]})
    deadline = time.time() + 5
    while not d.ASKS.asks and time.time() < deadline:
        time.sleep(0.02)
    (shown,) = [a for a in page.get("/voice/status").json()["attention"] if a.get("ask")]
    words = [shown["title"], shown["body"], shown["text"], shown["ask"]["question"], *shown["ask"]["options"]]
    assert shown["title"] == "Claude Code in billing asks you" and not any("approv" in w.lower() for w in words)
    assert store.get(shown["item"]).trust == "reported"
    page.post("/voice/ask/answer", json={"id": shown["ask"]["id"], "action_digest": shown["action_digest"],
                                         "option": "tomorrow"})
    result = wire.reply(11, wait=5)["result"]
    assert result["content"][0]["text"] == f"{m.FRAMES['typed']} tomorrow"
    assert result["structuredContent"]["option"] == "tomorrow"
    d.ASKS.asks.clear()
    store.close()


from test_orchestrator import d  # noqa: E402,F401  (the daemon fixture)
