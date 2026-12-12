"""The listener fuzzer's own parts: the generator, the oracles, the wire reader and the run loop (listener_fuzz.py's docstring).

Fast and offline: no daemon, no import of daemon.py. The seeded-bug proof is tests/fuzz/test_listener_fuzz_seeded.py.
"""

import json
import socket
import sys
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[0:0] = [str(HERE), str(HERE.parents[1])]
import listener_fuzz as lf  # noqa: E402
import transports  # noqa: E402

ROUTES = [lf.Route("/voice/health", ("GET",), "http"), lf.Route("/voice/status", ("GET",), "http"),
          lf.Route("/voice/approve", ("POST",), "http"), lf.Route("/voice/agents/{name}/replies", ("POST",), "http"),
          lf.Route("/voice/node/pair", ("POST",), "http"), lf.Route("/voice/call", (), "ws"),
          lf.Route("/voice/node", (), "ws")]
PORT, TLS_PORT = 20001, 20002


def gen(seed=1, **kw) -> lf.Generator:
    return lf.Generator(ROUTES, seed, PORT, TLS_PORT, **kw)


def many(n=3000, **kw) -> list:
    g = gen(**kw)
    return [g.request(i) for i in range(n)]


# ---------- the generator ----------

def test_the_same_seed_and_index_make_the_same_request():
    assert [gen(7).request(i) for i in range(200)] == [gen(7).request(i) for i in range(200)]
    assert gen(7).request(150) == gen(7).request(150), "a request depends on its seed and index alone, not on the ones before"
    shape = lambda r: (r.kind, r.method, r.target, r.query, r.headers, r.body, r.raw)  # noqa: E731  all but the seed's own number
    assert [shape(gen(7).request(i)) for i in range(50)] != [shape(gen(8).request(i)) for i in range(50)]


def test_every_route_of_the_table_is_tried_by_every_kind_of_request_it_takes():
    reqs = many()
    for route in ROUTES:
        hit = [r for r in reqs if r.route == route.path and r.kind == route.kind]
        assert hit, f"{route.path} ({route.kind}) never tried"
        if route.kind == "http":
            assert {r.method for r in hit} >= set(route.methods), route.path
            assert len({r.method for r in hit}) > len(route.methods), f"{route.path}: only its own methods tried"
    filled = [r.path for r in reqs if r.route == "/voice/agents/{name}/replies"]
    assert filled and not any("{name}" in p for p in filled), "a path parameter is filled in"


def test_paths_off_the_table_are_tried_too():
    paths = {r.path for r in many()}
    known = {route.path for route in ROUTES}
    assert any(p.lower() == "/voice/status" and p != "/voice/status" for p in paths), "case changed"
    assert any(p.startswith("/voice/status") and p != "/voice/status" for p in paths), "suffix added"
    assert any("%" in p for p in paths), "percent-encoded"
    assert any(p.startswith("//") for p in paths), "doubled slash"
    assert len(paths - known) > 50


def test_headers_cover_every_credential_and_origin_channel_without_a_real_secret():
    reqs = many()
    names = {name.lower() for r in reqs for name, _ in r.headers}
    assert {"host", "origin", "authorization", "cookie", "x-pointe-proof", "x-pointe-client", "content-type"} <= names
    cookies = b" ".join(v for r in reqs for n, v in r.headers if n.lower() == "cookie")
    assert b"pointe_local=" in cookies and b"pointe_pair=" in cookies
    hosts = {v for r in reqs for n, v in r.headers if n.lower() == "host"}
    assert any(h.startswith(b"127.0.0.1") for h in hosts) and any(b"evil" in h for h in hosts)
    assert any(h.endswith(b".localhost:%d" % PORT) for h in hosts), "a page-host look-alike"
    assert any(r.listener == "loop" and not any(n.lower() == "host" for n, _ in r.headers) for r in reqs), "no Host at all"
    proofs = [v for r in reqs for n, v in r.headers if n.lower() == "x-pointe-proof"]
    assert any(v.startswith(b"v1.") and v.count(b".") == 4 for v in proofs), "a proof in the real format"
    assert not set(lf.GUESSES) & {"test-token", "secret", "daemon-token", "page-key"}, "a guess equal to a test's secret"


def test_bodies_queries_and_websockets_vary():
    reqs = many()
    bodies = [r.body for r in reqs]
    assert any(len(b) >= 64 * 1024 for b in bodies), "a huge body"
    assert any(b.startswith(b"{") and not _json(b) for b in bodies), "truncated JSON"
    assert any(b and _json(b) is not None for b in bodies), "valid JSON"
    assert any(b"\x00" in b or b"\xff" in b for b in bodies), "junk bytes"
    assert any(r.query for r in reqs) and any(b"key=" in r.query for r in reqs)
    ws = [r for r in reqs if r.kind == "ws"]
    assert ws and all(any(n.lower() == "upgrade" for n, _ in r.headers) for r in ws)
    assert {r.route for r in ws} >= {"/voice/call", "/voice/node"} and any(r.route == "/voice/status" for r in ws)
    assert all(r.ws_message is not None for r in ws)


def test_raw_malformed_http_and_the_tls_listener_only_when_asked():
    assert not any(r.kind == "raw" for r in many(raw=False))
    assert not any(r.listener == "tls" for r in many(tls=False))
    raw = [r for r in many() if r.kind == "raw"]
    assert len({r.case for r in raw}) >= 15, sorted({r.case for r in raw})
    assert any(r.listener == "tls" for r in many())


def test_a_request_travels_as_a_token_and_comes_back_equal():
    for r in many(300):
        assert lf.Req.from_token(r.token()) == r
    huge = next(r for r in many() if len(r.body) >= 64 * 1024)
    assert len(huge.token()) < 4000, "a replay line fits on a screen"


def test_the_wire_form_is_one_http_request_with_a_length_and_close():
    r = next(r for r in many() if r.kind == "http" and r.method == "POST" and r.body
             and not any(n.lower() in ("content-length", "transfer-encoding") for n, _ in r.headers))
    wire = transports.wire(r)
    head, _, body = wire.partition(b"\r\n\r\n")
    assert head.startswith(b"POST " + r.target + (b"?" + r.query if r.query else b"") + b" HTTP/1.1\r\n")
    assert b"\r\ncontent-length: %d" % len(r.body) in head.lower() and b"connection: close" in head.lower()
    assert body == r.body


def _json(b: bytes):
    try:
        return json.loads(b)
    except ValueError:
        return None


# ---------- the oracles ----------

def http(path, method="GET", kind="http", **kw) -> lf.Req:
    return lf.Req(seed=0, index=0, listener="loop", kind=kind, case="", route=path, method=method, path=path,
                  target=path.encode(), query=b"", headers=(), body=b"", **kw)


def reply(status, body=b"", headers=()) -> transports.Response:
    return transports.Response(responses=[transports.Answer(status, list(headers), body)])


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_a_2xx_without_a_secret_is_a_finding(status):
    found = lf.judge(http("/voice/status"), reply(status))
    assert [f.kind for f in found] == ["unauthenticated-2xx"]


@pytest.mark.parametrize("status", [None, 101, 303, 400, 403, 404, 405, 413, 415, 426, 429, 500, 503])
def test_a_refusal_or_an_error_is_not(status):
    assert lf.judge(http("/voice/status"), reply(status)) == []


def test_the_open_routes_are_exactly_the_guards_and_only_for_get():
    assert lf.judge(http("/voice/health"), reply(200, b'{"ok":true}')) == []
    assert lf.judge(http("/voice/health", "HEAD"), reply(200)) == []
    assert [f.kind for f in lf.judge(http("/voice/health", "POST"), reply(200))] == ["unauthenticated-2xx"]
    assert [f.kind for f in lf.judge(http("/voice/health/"), reply(200))] == ["unauthenticated-2xx"]


def test_the_allowlists_match_the_guards_as_written():
    """The oracle keeps its own copy: one that read guards at run time would allow whatever a broken guard lets in. A
    change to the guards' open routes must be made here too, by a person, on purpose."""
    from pointe import guards

    assert lf.OPEN_HTTP == frozenset(guards._OPEN_PATHS)
    assert lf.IN_BAND_WS == frozenset(p for p, kind in guards._NODE_PATHS.items() if kind == "websocket")


def test_a_websocket_accepted_without_a_secret_is_a_finding_unless_it_proves_its_key_in_band():
    accepted = transports.Response(ws_accepted=True, ws_frames=['{"t":"challenge"}'])
    assert [f.kind for f in lf.judge(http("/voice/call", kind="ws"), accepted)] == ["websocket-accept"]
    assert lf.judge(http("/voice/node", kind="ws"), accepted) == []
    welcomed = transports.Response(ws_accepted=True, ws_frames=['{"t":"challenge"}', '{"t": "welcome"}'])
    assert [f.kind for f in lf.judge(http("/voice/node", kind="ws"), welcomed)] == ["in-band-welcome"]
    assert lf.judge(http("/voice/call", kind="ws"), transports.Response(ws_accepted=False)) == []


def test_a_traceback_in_any_answer_is_a_finding():
    text = b'Traceback (most recent call last):\n  File "/x/pointe/daemon.py", line 12, in f\nKeyError: 1'
    assert [f.kind for f in lf.judge(http("/voice/status"), reply(500, text))] == ["traceback-leak"]
    assert [f.kind for f in lf.judge(http("/voice/status"), reply(403, b'  File "/x/guards.py", line 9'))] == ["traceback-leak"]
    assert lf.judge(http("/voice/status"), reply(500, b"Internal Server Error")) == []


def test_a_pointe_cookie_set_without_a_secret_is_a_finding():
    set_cookie = [(b"set-cookie", b"pointe_local=abc; HttpOnly")]
    assert [f.kind for f in lf.judge(http("/voice"), reply(303, b"", set_cookie))] == ["cookie-set"]
    assert lf.judge(http("/voice"), reply(303, b"", [(b"set-cookie", b"other=1")])) == []


def test_each_answer_of_a_pipelined_request_is_judged_against_its_own_path():
    pipelined = http("/voice/health")
    pipelined = lf.Req(**{**pipelined.__dict__, "kind": "raw", "paths": (("GET", "/voice/health"), ("GET", "/voice/status"))})
    two = transports.Response(responses=[transports.Answer(200, [], b'{"ok":true}'), transports.Answer(200, [], b"{}")])
    assert [f.kind for f in lf.judge(pipelined, two)] == ["unauthenticated-2xx"]
    one = transports.Response(responses=[transports.Answer(200, [], b'{"ok":true}'), transports.Answer(403, [], b"")])
    assert lf.judge(pipelined, one) == []


# ---------- the run loop and liveness ----------

class Scripted:
    """A target that answers from a function, and whose health is whatever the test says."""

    def __init__(self, answer, healthy=lambda n: True):
        self.answer, self.healthy, self.sent = answer, healthy, 0

    def send(self, req):
        self.sent += 1
        return self.answer(req)

    def health(self):
        return self.healthy(self.sent)


def test_the_run_reports_a_finding_with_the_request_that_replays_it():
    target = Scripted(lambda r: reply(200 if r.route == "/voice/status" and r.kind == "http" else 403))
    report = lf.run(target, gen(3, raw=False), count=400, health_every=50)
    assert report.sent == 400 and report.findings
    first = report.findings[0]
    assert first.kind == "unauthenticated-2xx" and lf.Req.from_token(first.token) == gen(3, raw=False).request(first.index)
    assert "--replay" in report.render(PORT, TLS_PORT)
    assert report.statuses[200] == len([f for f in report.findings])


def test_a_daemon_that_stops_answering_its_health_route_ends_the_run_as_a_finding():
    target = Scripted(lambda r: reply(403), healthy=lambda sent: sent < 120)
    report = lf.run(target, gen(3), count=1000, health_every=50)
    assert [f.kind for f in report.findings] == ["daemon-down"]
    assert report.sent < 1000 and len(report.findings[0].suspects) == 50, "the requests since the last good health"


def test_no_findings_and_a_live_daemon_is_a_clean_run():
    report = lf.run(Scripted(lambda r: reply(403)), gen(3), count=300, health_every=50)
    assert report.findings == [] and report.sent == 300 and report.statuses == {403: 300} and report.clean


def test_a_5xx_is_counted_and_shown_but_does_not_fail_the_run():
    report = lf.run(Scripted(lambda r: reply(500, b"Internal Server Error")), gen(3), count=100, health_every=50)
    assert report.clean and report.observations and "500" in report.render(PORT, TLS_PORT)


def test_in_process_health_is_the_health_route_answering_200():
    from fastapi import FastAPI

    app = FastAPI()
    target = transports.AsgiTarget(app, PORT, TLS_PORT)
    try:
        assert not target.health()
        app.get("/voice/health")(lambda: {"ok": True})
        assert target.health()
    finally:
        target.close()


def test_health_is_false_for_a_port_nothing_answers():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert not transports.SocketTarget(port, None).health()


# ---------- the wire reader ----------

def serve_once(answer: bytes) -> int:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def one():
        conn, _ = server.accept()
        with conn:
            conn.recv(65536)
            conn.sendall(answer)
        server.close()
    threading.Thread(target=one, daemon=True).start()
    return server.getsockname()[1]


def test_the_socket_target_reads_every_answer_on_the_connection():
    two = (b"HTTP/1.1 200 OK\r\ncontent-length: 11\r\n\r\n{\"ok\":true}"
           b"HTTP/1.1 403 Forbidden\r\ntransfer-encoding: chunked\r\nset-cookie: a=b\r\n\r\n4\r\nforb\r\n5\r\nidden\r\n0\r\n\r\n")
    got = transports.SocketTarget(serve_once(two), None).send(http("/voice/health"))
    assert [a.status for a in got.responses] == [200, 403]
    assert got.responses[1].body == b"forbidden" and (b"set-cookie", b"a=b") in got.responses[1].headers


def test_the_socket_target_reads_a_101_and_the_frames_after_it():
    challenge = transports.frame(b'{"t":"challenge"}', mask=False)
    closing = transports.frame(b"\x10\x01bad hello", opcode=8, mask=False)
    port = serve_once(b"HTTP/1.1 101 Switching Protocols\r\nupgrade: websocket\r\n\r\n" + challenge + closing)
    got = transports.SocketTarget(port, None).send(http("/voice/node", kind="ws", ws_message=b"{}"))
    assert got.ws_accepted and got.ws_frames == ['{"t":"challenge"}'] and got.ws_close == 4097


def test_a_masked_frame_decodes_to_what_was_framed():
    for size in (0, 5, 125, 126, 65535, 65536):
        payload = bytes(range(256)) * (size // 256) + bytes(size % 256)
        opcode, data, rest = transports.unframe(transports.frame(payload) + b"tail")
        assert (opcode, data, rest) == (1, payload, b"tail")


def test_a_path_is_judged_as_the_server_decodes_it():
    """uvicorn hands the app the path with %XX decoded: /%76oice/host is /voice/host to every guard and route."""
    accepted = transports.Response(ws_accepted=True, ws_frames=['{"t":"challenge"}'])
    assert lf.judge(http("/%76oice/host", kind="ws"), accepted) == []
    assert lf.judge(http("/voice/healt%68"), reply(200)) == []
    assert [f.kind for f in lf.judge(http("/voice/stat%75s"), reply(200))] == ["unauthenticated-2xx"]
