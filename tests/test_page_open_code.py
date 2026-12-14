"""The page opens with a one-time code in its address, so the page key itself never goes on a command line
(bin/voice-open, tests/test_voice_open.py). A code is asked for with the daemon's token, works once, for a minute, and
only a few live at once. `/voice?key=` still opens the page as before (tests/test_security.py).

uv run pytest -q tests/test_page_open_code.py
"""

import base64
import json
import sys
from http.cookies import SimpleCookie
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import door, guards  # noqa: E402
from pointe.guards import LOCAL_COOKIE, LocalAuth, page_host  # noqa: E402
from pointe.remote import COOKIE, DOOR_PORT, TLS_PORT, Remote  # noqa: E402

TOKEN = {"Authorization": "Bearer daemon-token"}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def caplog_loguru():
    from loguru import logger

    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(m.record["message"]), level="INFO")
    yield lines
    logger.remove(sink)


@pytest.fixture
def app(clock):
    app = FastAPI()

    @app.get("/voice")
    def page():
        return {"ok": True}

    @app.get("/voice/status")
    def status():
        return {"connected": True}

    app.add_middleware(LocalAuth, token="daemon-token", page_key="page-key", codes=guards.OpenCodes(clock=clock))
    return app


def local(app):
    return TestClient(app, base_url="http://localhost:7860", follow_redirects=False)


def page(app):
    return TestClient(app, base_url=f"http://{page_host('page-key')}:7860", follow_redirects=False)


def mint(app) -> str:
    r = local(app).post("/voice/open-code", headers=TOKEN, json={})
    assert r.status_code == 200, r.text
    return r.json()["code"]


def test_a_code_is_192_random_bits_and_new_each_time(app):
    codes = {mint(app) for _ in range(5)}
    assert len(codes) == 5
    assert all(len(base64.urlsafe_b64decode(c + "=" * (-len(c) % 4))) == 24 and len(c) == 32 for c in codes)


@pytest.mark.parametrize("headers,cookie", [({}, None), ({"Authorization": "Bearer nope"}, None), ({}, "page-key")])
def test_only_the_daemon_token_gets_a_code(app, headers, cookie):
    """The page already holds the key, and a page of another site never has the token: neither needs a code."""
    client = local(app)
    if cookie:
        client.cookies.set(LOCAL_COOKIE, cookie)
    r = client.post("/voice/open-code", headers=headers, json={})
    assert r.status_code == 403 and "code" not in r.text


def test_a_code_is_asked_for_with_a_post(app):
    assert local(app).get("/voice/open-code", headers=TOKEN).status_code == 403


def test_a_code_opens_the_page_once_with_the_page_key_as_its_cookie(app):
    code = mint(app)
    client = page(app)
    r = client.get(f"/voice?code={code}")
    assert r.status_code == 200 and code not in r.text and "page-key" not in r.text
    assert '<meta http-equiv="refresh" content="0; url=/voice">' in r.text
    assert r.headers["referrer-policy"] == "no-referrer" and r.headers["cache-control"] == "no-store"
    cookie = SimpleCookie(r.headers["set-cookie"])[LOCAL_COOKIE]
    assert cookie.value == "page-key" and cookie["httponly"] and cookie["samesite"].lower() == "strict"
    assert client.get("/voice/status").status_code == 200
    again = page(app).get(f"/voice?code={code}")
    assert again.status_code == 403 and "set-cookie" not in again.headers


def test_on_plain_localhost_a_code_moves_to_the_page_host_unused(app):
    code = mint(app)
    for _ in range(2):  # not used up by the move
        r = local(app).get(f"/voice?code={code}")
        assert r.status_code == 303 and "set-cookie" not in r.headers
        assert r.headers["location"] == f"http://{page_host('page-key')}:7860/voice?code={code}"
    assert page(app).get(f"/voice?code={code}").status_code == 200
    assert local(app).get(f"/voice?code={code}").status_code == 403  # used: no move either


def test_an_unknown_code_gets_the_refusal_a_wrong_key_gets(app):
    wrong_key = local(app).get("/voice?key=nope")
    for client in (local(app), page(app)):
        r = client.get("/voice?code=nope")
        assert (r.status_code, r.text) == (wrong_key.status_code, wrong_key.text) == (403, "forbidden")
        assert "set-cookie" not in r.headers and "location" not in r.headers


def test_a_code_works_for_a_minute_only(app, clock):
    fresh, late = mint(app), mint(app)
    clock.now += 59
    assert page(app).get(f"/voice?code={fresh}").status_code == 200
    clock.now += 2
    assert local(app).get(f"/voice?code={late}").status_code == 403
    assert page(app).get(f"/voice?code={late}").status_code == 403


def test_only_a_few_codes_live_at_once_and_the_oldest_goes_first(app):
    codes = [mint(app) for _ in range(guards.OpenCodes.LIVE + 1)]
    assert page(app).get(f"/voice?code={codes[0]}").status_code == 403
    assert page(app).get(f"/voice?code={codes[1]}").status_code == 200
    assert page(app).get(f"/voice?code={codes[-1]}").status_code == 200


def test_a_code_opens_only_the_page_address(app):
    code = mint(app)
    assert page(app).get(f"/voice/status?code={code}").status_code == 403
    assert page(app).get(f"/voice?code={code}").status_code == 200  # not used by the refused call


def test_the_key_in_the_address_still_opens_the_page(app):
    r = page(app).get("/voice?key=page-key")
    assert r.status_code == 200 and SimpleCookie(r.headers["set-cookie"])[LOCAL_COOKIE].value == "page-key"


GONE = "already used, or has expired"


def test_a_used_code_says_so_and_how_to_go_on_and_each_refusal_is_a_log_line(app, caplog_loguru):
    """Another user who read the code from a command line and loaded it first leaves the owner's browser this page."""
    code = mint(app)
    assert page(app).get(f"/voice?code={code}").status_code == 200
    for client in (local(app), page(app)):
        r = client.get(f"/voice?code={code}")
        assert r.status_code == 403 and GONE in r.text and "pointe open" in r.text and "pointe page-key rotate" in r.text
        assert "set-cookie" not in r.headers and r.headers["cache-control"] == "no-store"
        assert code not in r.text and r.text.count("page-key") == r.text.count("pointe page-key rotate")
    lines = [line for line in caplog_loguru if "one-time code" in line]
    assert len(lines) == 2 and all(code not in line and line.count("page-key") == line.count("pointe page-key rotate")
                                   for line in lines), caplog_loguru


def test_an_expired_code_says_so_too_and_logs_nothing(app, clock, caplog_loguru):
    code = mint(app)
    clock.now += 61
    r = page(app).get(f"/voice?code={code}")
    assert r.status_code == 403 and GONE in r.text and "pointe open" in r.text
    assert not [line for line in caplog_loguru if "one-time code" in line]


def test_a_code_never_given_gets_the_plain_refusal(app):
    """Nothing to tell a caller who guesses: a code this Pointe never gave gets what a wrong key gets."""
    r = page(app).get("/voice?code=" + "A" * 32)
    assert (r.status_code, r.text) == (403, "forbidden")


@pytest.mark.parametrize("method", ["head", "post", "put", "delete"])
def test_only_a_get_spends_a_code(app, method):
    code = mint(app)
    r = getattr(page(app), method)(f"/voice?code={code}")
    assert r.status_code in (403, 405) and "set-cookie" not in r.headers
    assert page(app).get(f"/voice?code={code}").status_code == 200  # not spent by the refused call


def test_the_key_wins_over_a_code_and_leaves_it_unspent(app):
    code = mint(app)
    r = page(app).get(f"/voice?key=page-key&code={code}")
    assert r.status_code == 200 and SimpleCookie(r.headers["set-cookie"])[LOCAL_COOKIE].value == "page-key"
    assert page(app).get(f"/voice?key=nope&code={code}").status_code == 403  # a wrong key is not saved by a code
    assert page(app).get(f"/voice?code={code}").status_code == 200


@pytest.mark.parametrize("headers", [{"Host": "evil.example:7860"}, {"Origin": "http://evil.example"},
                                     {"Origin": "http://localhost:3000"}])
def test_a_foreign_host_or_another_site_neither_gets_a_code_nor_spends_one(app, headers):
    code = mint(app)
    assert local(app).post("/voice/open-code", headers={**TOKEN, **headers}, json={}).status_code == 403
    r = page(app).get(f"/voice?code={code}", headers=headers)
    assert r.status_code == 403 and "set-cookie" not in r.headers
    assert page(app).get(f"/voice?code={code}").status_code == 200


@pytest.mark.parametrize("token,page_key", [("", "page-key"), ("daemon-token", "")])
def test_with_no_token_or_no_page_key_no_code_is_given_or_taken(token, page_key):
    codes = guards.OpenCodes()
    app = FastAPI()
    app.get("/voice")(lambda: {"ok": True})
    app.add_middleware(LocalAuth, token=token, page_key=page_key, codes=codes)
    client = TestClient(app, base_url="http://localhost:7860", follow_redirects=False)
    assert client.post("/voice/open-code", headers={"Authorization": f"Bearer {token}"}, json={}).status_code == 403
    code = codes.mint()
    for base in ("http://localhost:7860", f"http://{page_host(page_key)}:7860"):
        r = TestClient(app, base_url=base, follow_redirects=False).get(f"/voice?code={code}")
        assert r.status_code == 403 and "set-cookie" not in r.headers


def test_the_route_is_not_a_websocket():
    codes = guards.OpenCodes()
    app = FastAPI()
    app.add_middleware(LocalAuth, token="daemon-token", page_key="page-key", codes=codes)
    with pytest.raises(WebSocketDisconnect):
        with local(app).websocket_connect("/voice/open-code", headers={**TOKEN, "Host": "localhost:7860"}):
            pass
    assert not codes._live, "no code is made for a socket"


def test_codes_are_kept_only_as_hashes(app):
    codes = guards.OpenCodes()
    code = codes.mint()
    codes.take(codes.mint())
    assert code not in json.dumps(vars(codes), default=str)


@pytest.fixture
def listeners(tmp_path):
    """The daemon's order: the phone's TLS listener behind Remote.guard, and the door outside LocalAuth."""
    (tmp_path / "tls").mkdir()
    (tmp_path / "tls" / "cert.pem").write_text("x")
    (tmp_path / "tls" / "key.pem").write_text("x")
    (tmp_path / "remote.json").write_text(json.dumps({"host": "phone.example.internal"}))
    (tmp_path / "remote_token").write_text("s3cret-token")
    remote = Remote(tmp_path)
    codes = guards.OpenCodes()
    app = FastAPI()
    app.middleware("http")(remote.guard)
    app.get("/voice")(lambda: {"ok": True})
    app.add_middleware(LocalAuth, token="daemon-token", page_key="page-key", remote=remote, codes=codes)
    app.add_middleware(door.DoorGuard)
    return app, codes


def test_the_phone_listener_neither_gives_nor_takes_a_code(listeners):
    app, codes = listeners
    code = codes.mint()
    tls = TestClient(app, base_url=f"https://phone.example.internal:{TLS_PORT}", follow_redirects=False)
    tls.cookies.set(COOKIE, "s3cret-token")  # a paired browser
    r = tls.post("/voice/open-code", headers=TOKEN, json={})
    assert r.status_code != 200 and "code" not in r.text
    r = tls.get(f"/voice?code={code}")
    assert LOCAL_COOKIE not in r.headers.get("set-cookie", "")
    assert codes.take(code)  # not spent there


def test_the_door_neither_gives_nor_takes_a_code(listeners):
    app, codes = listeners
    code = codes.mint()
    through = TestClient(app, base_url=f"http://localhost:{DOOR_PORT}", follow_redirects=False)
    assert through.post("/voice/open-code", headers=TOKEN, json={}).status_code == 404
    r = through.get(f"/voice?code={code}")
    assert r.status_code == 404 and "set-cookie" not in r.headers
    assert codes.take(code)


def test_spent_codes_are_remembered_for_a_while_and_only_a_few(clock):
    codes = guards.OpenCodes(clock=clock)
    first = codes.mint()
    codes.take(first)
    clock.now += guards.OpenCodes.GONE_FOR - 1
    assert codes.gone(first) == "used"
    clock.now += 2
    assert codes.gone(first) is None
    for _ in range(guards.OpenCodes.GONE * 2):
        codes.take(codes.mint())
    assert len(codes._gone) <= guards.OpenCodes.GONE and len(codes._live) == 0
