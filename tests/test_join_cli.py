"""`pointe join` and `pointe leave` from a terminal: each way they can fail ends in one sentence, never a Python
traceback, and the call to the Pointe on this machine says which part made it and never goes through a proxy."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import harnesses  # noqa: E402
from pointe import skew  # noqa: E402
from pointe.harnesses import join, opencode  # noqa: E402

BODY = {"id": "ses_abc", "name": "shop", "cwd": "/repos/shop", "harness_data": {"title": "Shop checkout"}}


class Pointe:
    """A stand-in for the Pointe on this machine: one answer for every request, and what each request carried."""

    def __init__(self, status: int = 200, body: dict | None = None):
        self.status, self.body, self.seen = status, body if body is not None else {"name": "shop"}, []
        pointe = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                pointe.seen.append((self.path, dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                raw = json.dumps(pointe.body).encode()
                self.send_response(pointe.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """join.main with an OpenCode session found, a token, and a start that works unless a test says otherwise."""
    (tmp_path / "token").write_text("synthetic-token\n")
    monkeypatch.setattr(join, "STATE", tmp_path)
    monkeypatch.setattr(type(harnesses.get("opencode")), "join", lambda self, argv: dict(BODY))
    started = {"code": 0, "stderr": ""}
    monkeypatch.setattr(join.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
        argv, started["code"], "", started["stderr"]))
    servers = []

    def serve(status=200, body=None):
        pointe = Pointe(status, body)
        servers.append(pointe)
        monkeypatch.setattr(join, "PORT", str(pointe.port))
        return pointe

    yield serve, started
    for pointe in servers:
        pointe.close()


def test_a_join_says_who_calls_and_never_goes_through_a_proxy(cli, monkeypatch, capsys):
    serve, _ = cli
    pointe = serve()
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{_free_port()}")  # a proxy that is not there: any use of it fails
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    join.main(["opencode"])
    path, headers, _ = pointe.seen[0]
    assert path == "/voice/register" and headers["Authorization"] == "Bearer synthetic-token"
    assert skew.parse(headers[skew.HEADER])[0] == "cli"
    assert 'is on the voice as shop' in capsys.readouterr().out


def test_a_pointe_that_cannot_start_is_said_in_its_own_words(cli):
    serve, started = cli
    serve()
    started.update(code=1, stderr="voice-daemon: port 7860 is taken by another process (python3.12). Use another: "
                                  "CLAUDE_VOICE_DAEMON_PORT=7870\n")
    with pytest.raises(SystemExit) as said:
        join.main(["opencode"])
    assert str(said.value) == ("Pointe did not start: port 7860 is taken by another process (python3.12). Use another: "
                               "CLAUDE_VOICE_DAEMON_PORT=7870")


@pytest.mark.parametrize("status,body", [
    (426, skew.refusal("cli/0.1.0 api=9", "0.12.6")),
    (401, {"detail": "Not authenticated"}),
    (500, {"detail": "Internal Server Error"}),
])
def test_a_refused_join_is_one_sentence(cli, status, body):
    serve, _ = cli
    pointe = serve(status, body)
    with pytest.raises(SystemExit) as said:
        join.main(["opencode"])
    assert str(said.value) == skew.sentence(status, json.dumps(body), pointe.port)


def test_a_join_with_nothing_listening_says_how_to_start_it(cli, monkeypatch):
    port = str(_free_port())
    monkeypatch.setattr(join, "PORT", port)
    with pytest.raises(SystemExit) as said:
        join.main(["opencode"])
    assert str(said.value) == skew.sentence(0, b"", port)


def test_leave_tells_a_session_not_on_the_voice_from_a_refusal(cli, capsys):
    serve, _ = cli
    serve(404, {"detail": "no such session"})
    join.main(["opencode"], leave=True)
    assert capsys.readouterr().out.strip() == "That session was not on the voice."
    pointe = serve(401, {"detail": "Not authenticated"})
    with pytest.raises(SystemExit) as said:
        join.main(["opencode"], leave=True)
    assert str(said.value) == skew.sentence(401, json.dumps({"detail": "Not authenticated"}), pointe.port)


def test_leave_with_no_pointe_ever_started_says_so(cli, monkeypatch):
    (join.STATE / "token").unlink()
    port = str(_free_port())
    monkeypatch.setattr(join, "PORT", port)
    with pytest.raises(SystemExit) as said:
        join.main(["opencode"], leave=True)
    assert str(said.value) == skew.sentence(0, b"", port)


class OpenCodeService:
    """OpenCode's local service as `pointe join opencode` finds it: `opencode service status` prints its address."""

    def __init__(self, monkeypatch, tmp_path, status=200, body=None, password=True):
        self.pointe = Pointe(status, body if body is not None else {"data": []})
        handler = self.pointe.server.RequestHandlerClass
        handler.do_GET = handler.do_POST
        handler.do_POST = None
        self.pointe.seen = []
        original = handler.do_GET

        def get(handler_self):
            handler_self.headers["Content-Length"] = "0"
            return original(handler_self)

        handler.do_GET = get
        service_file = tmp_path / "service.json"
        if password:
            service_file.write_text(json.dumps({"password": "test-only"}))
        monkeypatch.setattr(opencode, "SERVICE_FILE", service_file)
        url = f"http://127.0.0.1:{self.pointe.port}"
        monkeypatch.setattr(opencode.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
            argv, 0, f"{url} (pid 4242)\n" if argv[1:] == ["service", "status"] else "2.3.2\n", ""))


@pytest.mark.parametrize("status,said", [(401, "refused"), (404, "no OpenCode session ses_gone"), (503, "answered 503")])
def test_an_opencode_service_that_refuses_is_one_sentence(monkeypatch, tmp_path, status, said):
    service = OpenCodeService(monkeypatch, tmp_path, status, {"error": "synthetic"})
    try:
        with pytest.raises(SystemExit) as refused:
            opencode.pick_session("/repos/shop", "ses_gone")
    finally:
        service.pointe.close()
    assert said in str(refused.value)


def test_an_unreadable_opencode_password_is_one_sentence(monkeypatch, tmp_path):
    service = OpenCodeService(monkeypatch, tmp_path, password=False)
    try:
        with pytest.raises(SystemExit) as refused:
            opencode.pick_session("/repos/shop", None)
    finally:
        service.pointe.close()
    assert "service.json" in str(refused.value) and "opencode service restart" in str(refused.value)


def test_the_opencode_service_is_reached_without_a_proxy(monkeypatch, tmp_path):
    service = OpenCodeService(monkeypatch, tmp_path, body={"data": {"id": "ses_abc", "title": "Shop checkout"}})
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{_free_port()}")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    try:
        found = opencode.pick_session("/repos/shop", "ses_abc")
    finally:
        service.pointe.close()
    assert found["id"] == "ses_abc" and service.pointe.seen[0][1]["Authorization"].startswith("Basic ")


def test_joining_codex_where_it_is_not_installed_says_so(monkeypatch):
    """Not "Codex's shared daemon is not running (FileNotFoundError)": the daemon is not the problem."""
    from pointe.harnesses import codex

    monkeypatch.setattr(codex.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit) as said:
        codex.Codex().join([])
    assert "Codex is not installed" in str(said.value) and "Error" not in str(said.value), said.value


def test_joining_opencode_where_it_is_not_installed_says_so(monkeypatch):
    """Not "Open OpenCode": there is none to open."""
    def missing(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(opencode.subprocess, "run", missing)
    for argv in ([], ["--install-command"]):
        with pytest.raises(SystemExit) as said:
            opencode.OpenCode().join(argv)
        assert "OpenCode is not installed" in str(said.value) and "Open OpenCode" not in str(said.value), said.value


def test_the_usage_lists_only_what_pointe_join_can_join():
    """`pointe join hermes` said "join from inside the session instead": an agent is added, not joined."""
    harnesses.register_agents()
    with pytest.raises(SystemExit) as said:
        join.main(["hermes"])
    usage = str(said.value)
    assert "codex" in usage and "opencode" in usage, usage
    assert not any(agent in usage.split("(")[0] for agent in ("hermes", "openclaw", "a2a", "openai")), usage
    assert "pointe agent add" in usage, usage


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_join_help_is_the_usage_and_not_a_failure(capsys, flag):
    with pytest.raises(SystemExit) as said:
        join.main([flag])
    assert said.value.code in (0, None) and "pointe join codex" in capsys.readouterr().out


@pytest.mark.parametrize("name, options", [("codex", ["--thread", "--name"]),
                                           ("opencode", ["--session", "--name", "--install-command"])])
def test_each_harness_says_its_own_options(capsys, name, options):
    with pytest.raises(SystemExit) as said:
        harnesses.get(name).join(["--help"])
    out = capsys.readouterr().out
    assert said.value.code == 0 and f"pointe join {name}" in out, out
    for option in options:  # each with a few words on what it does, not only its name
        lines = [line for line in out.splitlines() if line.strip().startswith(option)]
        words = [w for w in " ".join(lines).split() if not w.startswith("-") and not w.isupper()]
        assert len(words) >= 2, (option, out)


def test_nothing_answering_names_the_command_that_starts_pointe():
    """`pointe start` opens a new Claude Code session; `pointe open` starts Pointe if it is not running."""
    said = skew.sentence(0, b"", 7860)
    assert said.endswith("Start it: pointe open") and "pointe start" not in said, said
