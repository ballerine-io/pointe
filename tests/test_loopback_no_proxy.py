"""A call to the Pointe on this machine never goes through a proxy: with http_proxy set and no no_proxy, urllib hands a
loopback request, and the bearer token in it, to the proxy. Each Python caller of 127.0.0.1 that carries a token or
asks a running Pointe goes through skew.local_open (bin/ uses curl --noproxy '*')."""

import http.server
import json
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import hub_nodes  # noqa: E402
from pointe import local  # noqa: E402
from pointe import node  # noqa: E402
from pointe import node_cli  # noqa: E402


@pytest.fixture
def servers(monkeypatch):
    """A stand-in proxy and a stand-in Pointe, each recording the Authorization header of what reached it."""
    seen = {"proxy": [], "pointe": []}

    def server(name):
        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                seen[name].append(self.headers.get("authorization"))
                if self.command == "POST":
                    self.rfile.read(int(self.headers.get("content-length") or 0))
                body = json.dumps({"ok": True, "node": True}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _answer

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
    monkeypatch.setattr(urllib.request, "_opener", None)  # urlopen keeps the proxy of its first call in the process
    yield seen, pointe.server_port
    proxy.shutdown()
    pointe.shutdown()


def test_pointe_hub_reaches_this_machines_pointe_directly(servers, tmp_path, monkeypatch):
    seen, port = servers
    (tmp_path / "token").write_text("secret")
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", str(port))
    assert hub_nodes._daemon("GET", "/voice/hub/nodes")["ok"] is True
    assert seen == {"proxy": [], "pointe": ["Bearer secret"]}


def test_pointe_node_reaches_this_machines_node_directly(servers, tmp_path):
    seen, port = servers
    (tmp_path / "token").write_text("secret")
    assert node_cli._local("/voice/status", port, tmp_path)["ok"] is True
    assert seen == {"proxy": [], "pointe": ["Bearer secret"]}


def test_the_nodes_own_health_check_reaches_this_machine_directly(servers):
    seen, port = servers
    assert node._local_health(port)["node"] is True
    assert seen == {"proxy": [], "pointe": [None]}


def test_the_local_text_models_server_is_asked_and_warmed_directly(servers, monkeypatch):
    seen, port = servers
    monkeypatch.setattr(local, "url", lambda: f"http://127.0.0.1:{port}/v1")
    assert local.answering(f"http://127.0.0.1:{port}/v1") is True
    assert local._warm("a-model") is True
    assert seen == {"proxy": [], "pointe": [None, None]}


def test_a_text_model_server_on_another_machine_is_still_reached_through_the_proxy(servers):
    seen, _ = servers
    assert local.answering("http://models.example.com/v1") is True  # the stand-in proxy answers for it
    assert seen == {"proxy": [None], "pointe": []}
