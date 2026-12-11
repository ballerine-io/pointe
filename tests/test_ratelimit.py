"""Write limits per client and route (pointe/ratelimit.py): the bucket on a fake clock, the daemon's real stack in
process, and every write route of the daemon held to one class, so a new route cannot ship unclassified."""

import sys
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratelimit  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401  (the daemon fixture)


@pytest.fixture
def clock(monkeypatch):
    box = [1000.0]
    monkeypatch.setattr(ratelimit, "now", lambda: box[0])
    ratelimit.BUCKETS.clear()
    yield box
    ratelimit.BUCKETS.clear()


def _app():
    """A route of each class behind the limit; the client is what a header says, as LocalAuth would set it."""
    async def ok(request):
        return JSONResponse({"ok": True})

    paths = ["/voice/memory/add", "/voice/approve", "/voice/say"]
    inner = Starlette(routes=[Route(p, ok, methods=["GET", "POST"]) for p in paths])
    limited = ratelimit.RateLimit(inner)

    async def as_client(scope, receive, send):
        if scope["type"] == "http":
            who = dict(scope["headers"]).get(b"x-client")
            if who:
                scope.setdefault("state", {})["pointe_client"] = who.decode()
        await limited(scope, receive, send)

    return TestClient(as_client)


def _posts(c, n, path="/voice/memory/add", who="token"):
    return [c.post(path, json={}, headers={"x-client": who}).status_code for _ in range(n)]


def test_thirty_writes_a_minute_pass_and_the_next_is_told_when_to_try_again(clock):
    c = _app()
    assert _posts(c, 30) == [200] * 30
    got = c.post("/voice/memory/add", json={}, headers={"x-client": "token"})
    assert got.status_code == 429 and got.headers["retry-after"] == "2", got.headers
    assert got.json()["detail"] == "Too many requests to this route in a minute: try again in 2 seconds."
    clock[0] += 2.0
    assert _posts(c, 2) == [200, 429]


def test_reads_are_never_counted_and_clients_have_their_own_buckets(clock):
    c = _app()
    assert all(c.get("/voice/memory/add", headers={"x-client": "token"}).status_code == 200 for _ in range(100))
    assert _posts(c, 30, who="phone:a") == [200] * 30 and _posts(c, 1, who="phone:a") == [429]
    assert _posts(c, 30, who="phone:b") == [200] * 30
    assert _posts(c, 1) == [200]  # the token's bucket was never touched


def test_an_approval_and_an_old_route_are_never_refused(clock):
    c = _app()
    assert _posts(c, 200, "/voice/approve") == [200] * 200
    assert _posts(c, 200, "/voice/say") == [200] * 200  # the old routes' backstop only logs
    assert _posts(c, 40, who="") == [200] * 40  # no client: the guards never let such a write this far


def test_the_key_table_stays_at_its_cap(clock):
    for i in range(ratelimit.MAX_KEYS + 50):
        ratelimit.BUCKETS.take(("new", f"phone:{i}", "POST", "/voice/memory/add"), ratelimit.CAPACITY, clock[0])
    assert len(ratelimit.BUCKETS) == ratelimit.MAX_KEYS


# ---------- the daemon's own stack ----------

TOKEN = {"authorization": "Bearer secret"}


@pytest.fixture
def stack(d, clock):  # noqa: F811
    return d


def test_the_daemons_stack_refuses_the_31st_write_and_still_answers_an_approval(stack):
    d = stack
    shell = TestClient(d.app, base_url="http://127.0.0.1:7860")
    for _ in range(100):  # no secret: 403 before any bucket, so a stranger cannot spend the token's
        assert shell.post("/voice/handoffs/drop", json={"id": "x"}).status_code == 403
    token = TestClient(d.app, base_url="http://127.0.0.1:7860", headers=TOKEN)
    codes = [token.post("/voice/handoffs/drop", json={"id": "x"}).status_code for _ in range(31)]
    assert codes == [404] * 30 + [429], codes
    for path, body in (("/voice/approve", {}), ("/voice/permission-hook", {})):
        assert token.post(path, json=body).status_code != 429, path
    assert token.post("/voice/memory/add", json={}).status_code != 429  # another route: its own bucket


def test_a_refused_write_reads_no_body_and_runs_no_check_after_the_limit(stack):
    """The limit sits outside JsonPosts: past the 30th write even a body JsonPosts would refuse (415) gets the 429."""
    token = TestClient(stack.app, base_url="http://127.0.0.1:7860", headers=TOKEN)
    plain = {"content-type": "text/plain"}
    codes = [token.post("/voice/since/loops", content=b"x", headers=plain).status_code for _ in range(31)]
    assert codes == [415] * 30 + [429], codes


def test_a_long_path_is_kept_short_in_the_key(clock):
    c = _app()
    long_path = "/voice/memory/" + "x" * 5000
    assert c.post(long_path, json={}, headers={"x-client": "token"}).status_code == 404
    assert all(len(k[-1]) <= ratelimit.MAX_PATH for k in ratelimit.BUCKETS._held)


def test_every_write_route_of_the_daemon_is_in_exactly_one_class(stack):
    from starlette.routing import Route as R

    writes = {r.path for r in stack.app.routes if isinstance(r, R) and (r.methods or set()) & ratelimit.WRITES}
    listed = {"never": ratelimit.NEVER, "old": ratelimit.OLD, "new": ratelimit.NEW}
    for path in writes:
        classes = [k for k, v in listed.items() if path in v] + (["new"] if path.startswith(ratelimit.NEW_PREFIXES) else [])
        assert len(classes) == 1, f"{path}: classify it in pointe/ratelimit.py ({classes or 'in no class'})"
    assert ratelimit.OLD.isdisjoint(ratelimit.NEVER | ratelimit.NEW)
    assert not [p for p in ratelimit.OLD if p.startswith(ratelimit.NEW_PREFIXES)]
