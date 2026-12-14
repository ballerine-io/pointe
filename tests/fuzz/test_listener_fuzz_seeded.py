"""The fuzzer finds a planted auth hole, and reports nothing without one: proof that a clean run means something.

In process, through ASGI, against the real guards (LocalAuth, Remote.guard, JsonPosts, NoExit, ClientSkew) stacked in
daemon.py's order. The fast pair uses a few stand-in routes behind that stack; the slow pair uses daemon.py's own app
with every route. Each plants one hole by patching the guards, never the oracle: the fuzzer's allowlist is its own copy
(test_listener_fuzz.py, test_the_allowlists_match_the_guards_as_written).
"""

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, WebSocket

HERE = Path(__file__).resolve().parent
sys.path[0:0] = [str(HERE), str(HERE.parents[1])]
import listener_fuzz as lf  # noqa: E402
import transports  # noqa: E402

SEED = 11
BUDGET = 1500  # the fast stack's six routes: the hole is found long before this
DAEMON_BUDGET = 6000  # daemon.py's hundred routes
# The planted hole is found at a request that moves with every route the daemon gains (from 80 to 13,960 when routes
# were added): the seed's requests are picked from the sorted route table. A margin, so a new route never makes it miss.
HOLE_BUDGET = 30000


def stack(state: Path) -> FastAPI:
    """daemon.py's guards in its order (outermost last): ClientSkew, LocalAuth, Remote.guard, JsonPosts, NoExit."""
    from pointe import guards
    from pointe import remote

    (state / "tls").mkdir()
    (state / "tls" / "cert.pem").write_text("x")  # enabled: a TLS request with the right Host reaches the pairing check
    (state / "tls" / "key.pem").write_text("x")
    (state / "remote.json").write_text(json.dumps({"host": "127.0.0.1"}))
    (state / "remote_token").write_text("fuzz-pairing-secret-" + "5" * 40)
    app = FastAPI()
    app.add_middleware(guards.NoExit)
    app.add_middleware(guards.JsonPosts)
    listener = remote.Remote(state)
    app.middleware("http")(listener.guard)
    app.add_middleware(guards.LocalAuth, token="fuzz-daemon-token-" + "7" * 40, page_key="fuzz-page-key-" + "9" * 40,
                       remote=listener, phone=lambda authorization: None)
    app.add_middleware(guards.ClientSkew, version="1.0.0")
    app.get("/voice/health")(lambda: {"ok": True})
    app.get("/voice/status")(lambda: {"connected": False, "sessions": []})
    app.post("/voice/approve")(lambda: {"ok": True})
    app.post("/voice/node/pair")(lambda: _refused())

    @app.websocket("/voice/call")
    async def call(ws: WebSocket):
        await ws.accept()
        await ws.close(4500, "no voice")

    @app.websocket("/voice/node")
    async def node(ws: WebSocket):  # as hub_nodes.serve: accept, a challenge, then the hello decides
        await ws.accept()
        await ws.send_text('{"t": "challenge", "nonce": "00"}')
        await ws.receive_text()
        await ws.close(4401, "bad hello")
    return app


def _refused():
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse("no such invite", status_code=403)


def fuzz(app, budget=BUDGET):
    return lf.fuzz_app(app, seed=SEED, count=budget, port=20011, tls_port=_tls_port())


def _tls_port() -> int:
    from pointe import remote
    return remote.TLS_PORT  # in a scope only: nothing binds it in process


def test_with_no_hole_the_fast_stack_reports_nothing(tmp_path):
    report = fuzz(stack(tmp_path))
    assert report.sent == BUDGET and report.clean, report.render(20011, _tls_port())
    assert report.statuses[403] > BUDGET // 2 and report.statuses[200] > 0, "health answers, the rest is refused"


def test_a_route_the_guard_waves_through_is_found(tmp_path, monkeypatch):
    from pointe import guards

    monkeypatch.setattr(guards, "_OPEN_PATHS", guards._OPEN_PATHS | {"/voice/status"})
    report = fuzz(stack(tmp_path))
    found = [f for f in report.findings if f.kind == "unauthenticated-2xx"]
    assert found, report.render(20011, _tls_port())
    assert {lf.Req.from_token(f.token).path for f in found} == {"/voice/status"}
    print(f"planted /voice/status hole found at request {found[0].index} of {BUDGET}")


def test_a_websocket_the_guard_waves_through_is_found(tmp_path, monkeypatch):
    from pointe import guards

    monkeypatch.setitem(guards._NODE_PATHS, "/voice/call", "websocket")
    report = fuzz(stack(tmp_path))
    found = [f for f in report.findings if f.kind == "websocket-accept"]
    assert found and {lf.Req.from_token(f.token).path for f in found} == {"/voice/call"}, report.render(20011, _tls_port())


@pytest.fixture
def daemon_app(monkeypatch, tmp_path):
    """daemon.py's app with no way to a key or a vendor: a planted hole on the call socket runs socket_call, which
    resolves the vendors' keys (the Keychain's tool on a Mac) and would start a call. Here every key lookup finds
    nothing, run_call is a stand-in, and the rig's guard (tests/fuzz/fuzz_rig.py) stands in front of every start through
    subprocess and of daemon._run_on_the_mac: a refused start fails the test. No audit hook here: it would outlive the
    test in this process."""
    import subprocess

    from pointe import daemon
    import fuzz_rig as rig
    from pointe import vendors

    log = tmp_path / "refused.jsonl"
    real = subprocess.Popen

    class Guarded(real):
        def __init__(self, args, *rest, **kwargs):
            words = rig.RULES._words(kwargs.get("executable")) + rig.RULES._words(args)
            if rig.refused(["/bin/sh", "-c", *words] if kwargs.get("shell") else words):
                rig._record(log, "subprocess.Popen", rig.RULES._shown(words))
                raise PermissionError(f"refused in this test: {rig.RULES._shown(words)[:3]}")
            super().__init__(args, *rest, **kwargs)

    async def no_call(transport):
        return None

    monkeypatch.setattr(subprocess, "Popen", Guarded)
    for name, value in rig.stand_ins(log).items():
        monkeypatch.setattr(daemon, name, value)
    monkeypatch.setattr(vendors, "from_store", lambda name, timeout=5: None)
    monkeypatch.setattr(vendors, "_stored", lambda vendor, keep=True: None)
    monkeypatch.setattr(daemon, "run_call", no_call)
    monkeypatch.setattr(daemon, "_setup", None)  # resolved again, with the lookups above: no voice
    assert daemon.TOKEN not in lf.GUESSES and daemon.PAGE_KEY not in lf.GUESSES
    with pytest.raises(PermissionError):  # the guard is on (pointe: tests/conftest.py's own hook lets it through)
        subprocess.Popen([str(rig.NOWHERE / "bin" / "pointe"), "key", "gemini"])
    with pytest.raises(PermissionError):
        daemon._run_on_the_mac([str(daemon.POINTE_CLI), "key", "gemini"])
    assert [json.loads(line)["event"] for line in log.read_text().splitlines()] == ["subprocess.Popen", "_run_on_the_mac"]
    log.unlink()
    yield daemon.app
    assert not log.exists(), f"the app tried to start {log.read_text()[:2000]}"


@pytest.mark.slow
def test_with_no_hole_the_daemon_app_reports_nothing(daemon_app):
    report = fuzz(daemon_app, DAEMON_BUDGET)
    assert report.sent == DAEMON_BUDGET and report.clean, report.render(20011, _tls_port())


@pytest.mark.slow
def test_a_hole_in_the_daemon_app_is_found(daemon_app, monkeypatch):
    from pointe import guards

    monkeypatch.setattr(guards, "_OPEN_PATHS", guards._OPEN_PATHS | {"/voice/status"})
    monkeypatch.setitem(guards._NODE_PATHS, "/voice/call", "websocket")
    report = fuzz(daemon_app, HOLE_BUDGET)
    kinds = {(f.kind, lf.Req.from_token(f.token).path) for f in report.findings}
    assert ("unauthenticated-2xx", "/voice/status") in kinds, report.render(20011, _tls_port())
    assert ("websocket-accept", "/voice/call") in kinds, report.render(20011, _tls_port())
    firsts = {k: min(f.index for f in report.findings if f.kind == k) for k, _ in kinds}
    print(f"planted holes in daemon.app found at requests {firsts} of {HOLE_BUDGET}")
