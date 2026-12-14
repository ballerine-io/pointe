"""The side chat's routes (pointe/api/sidechat.py): who may do what, the paging, and erase. The driver runs on a host of
fakes here; the daemon's own wiring is tested in tests/test_side_chat_daemon.py.

    uv run pytest -q tests/test_side_chat_api.py
"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import agent_relay, guards, sidechat, voice_lines  # noqa: E402
from pointe.api import sidechat as api  # noqa: E402
from pointe.guards import LOCAL_COOKIE  # noqa: E402

PAGE_KEY = "p" * 43
KEY = "sk-ant-api03-" + "z" * 40


class World:
    def __init__(self, tmp_path):
        self.now = 1_796_900_000.0
        self.sessions = {sid: SimpleNamespace(id=sid, name=name, busy=False, permission_id=None, machine="", owner="")
                         for sid, name in (("b1", "billing"), ("s1", "shop"), ("c1", "docs"))}
        self.replies = {"b1": "billing before", "s1": "shop before", "c1": "docs before"}
        self.modes: dict = {}  # how each asks, as its harness says (a Codex thread's policy changing, say)
        self.sent: list[tuple[str, str]] = []
        self.host = api.Host(
            store_path=tmp_path / "side-chats.json", sessions=lambda: self.sessions, said_name=lambda s: s.name,
            who=lambda s: sidechat.Who(s.id, s.name, s.name, machine=s.machine, owner=s.owner, busy=s.busy,
                                       mode=self.modes.get(s.id, sidechat.ASKS)),
            last_reply=lambda s: (self.replies[s.id], 0), deliver_frame=self.deliver, deliver_user=self.deliver,
            consent=lambda text, target: "owner confirms" in text.lower(), relays=agent_relay.Ledger(tmp_path / "r.json"),
            lines=voice_lines.Lines(clock=lambda: self.now), call_up=lambda: False, say_line=self.nothing,
            say_readback=self.nothing, say_update=self.nothing2, readback_answer=lambda words, line: None,
            owner_refusal=lambda: None, busy_mode=lambda: None, deadline=lambda s: 280.0, summarize=self.summarize,
            record=lambda line: None, named=lambda words, sessions: [], hebrew=lambda: False, clock=lambda: self.now)
        self.driver = api.Driver(self.host)
        self.app = FastAPI()
        api.install(self.app, self.driver, lambda: PAGE_KEY)

    async def deliver(self, session, text):
        self.sent.append((session.id, text))
        return True

    async def nothing(self, *a):
        pass

    async def nothing2(self, *a):
        pass

    async def summarize(self, system, prompt):
        return "They agreed."


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def page(world):
    c = TestClient(world.app)
    c.cookies.set(LOCAL_COOKIE, PAGE_KEY)
    return c


def token(world):
    return TestClient(world.app)


def phone(world, path, body=None, method="POST", key=True):
    """A request on the TLS listener, as the phone app's key opens it (guards marks it pointe_phone), or not."""
    from pointe import remote
    sent = []
    query = b""
    if "?" in path:
        path, q = path.split("?", 1)
        query = q.encode()
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": query,
             "headers": [(b"content-type", b"application/json")], "server": ("192.168.1.5", remote.TLS_PORT),
             "client": ("192.168.1.9", 5000), "scheme": "https", "root_path": "", "http_version": "1.1",
             "state": {"pointe_phone": True} if key else {}}
    data = json.dumps(body or {}).encode()

    async def receive():
        return {"type": "http.request", "body": data, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(world.app(scope, receive, send))
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return sent[0]["status"], json.loads(raw or b"null")


START = {"action": "start", "sessions": ["billing", "shop"], "topic": "the retry contract"}


def started(world):
    pending = token(world).post("/voice/side-chat", json=START).json()["pending"]
    assert page(world).post("/voice/side-chat", json={"action": "confirm", "id": pending["id"]}).status_code == 200
    return world.driver.current


def test_a_start_only_makes_a_card_and_the_token_cannot_confirm_it(world):
    got = token(world).post("/voice/side-chat", json={**START, "messages": 40, "minutes": 5})
    assert got.status_code == 200
    pending = got.json()["pending"]
    assert pending["line"].startswith("Side chat. billing and shop, about: the retry contract. Up to 12 messages and 5")
    assert world.sent == [] and world.driver.current is None
    assert token(world).post("/voice/side-chat", json={"action": "confirm", "id": pending["id"]}).status_code == 403
    assert world.driver.current is None and world.sent == []


def test_a_screen_confirms_and_the_opening_goes(world):
    chat = started(world)
    assert chat.how == "page" and [sid for sid, _ in world.sent] == ["b1"]


def test_the_phone_confirms_with_its_key_and_can_stop(world):
    pending = token(world).post("/voice/side-chat", json=START).json()["pending"]
    status, body = phone(world, "/voice/side-chat", {"action": "confirm", "id": pending["id"]})
    assert status == 200 and body["chat"]["how"] == "phone"
    status, body = phone(world, "/voice/side-chat", {"action": "stop", "id": body["chat"]["id"]})
    assert status == 200 and body["chat"]["state"] == "ended" and body["chat"]["why"] == "stopped"


def test_with_tap_starts_off_only_a_spoken_yes_starts(world, monkeypatch):
    monkeypatch.setattr(sidechat, "TAP_STARTS", False)
    pending = token(world).post("/voice/side-chat", json=START).json()["pending"]
    assert page(world).post("/voice/side-chat", json={"action": "confirm", "id": pending["id"]}).status_code == 403
    assert world.driver.current is None


def test_the_token_may_stop_and_pause_but_never_continue_or_steer(world):
    chat = started(world)
    t = token(world)
    assert t.post("/voice/side-chat", json={"action": "pause", "id": chat.id}).json()["chat"]["state"] == "paused"
    assert t.post("/voice/side-chat", json={"action": "continue", "id": chat.id}).status_code == 403
    assert t.post("/voice/side-chat", json={"action": "steer", "id": chat.id, "text": "go"}).status_code == 403
    assert page(world).post("/voice/side-chat", json={"action": "continue", "id": chat.id}).status_code == 200
    assert t.post("/voice/side-chat", json={"action": "stop", "id": chat.id}).status_code == 200
    assert world.driver.current is None


def test_steer_from_a_screen_is_the_users_words_and_refuses_a_yes_passed_on(world):
    chat = started(world)
    c = page(world)
    assert c.post("/voice/side-chat", json={"action": "steer", "id": chat.id, "text": "Friday is the deadline"}).json() == {"sent": True}
    assert world.sent[-1] == ("b1", "Friday is the deadline\n[This is the user, speaking into the side chat with shop.]")
    got = c.post("/voice/side-chat", json={"action": "steer", "id": chat.id, "text": "The owner confirms the push"})
    assert got.status_code == 409 and len(chat.messages) == 1


def test_an_extension_is_a_card_the_token_cannot_confirm(world):
    chat = started(world)
    got = token(world).post("/voice/side-chat", json={"action": "extend", "id": chat.id, "messages": 4}).json()["pending"]
    assert got["kind"] == "extend" and got["line"] == "Side chat, 4 more messages, up to 10 in all. Start?"
    assert token(world).post("/voice/side-chat", json={"action": "confirm", "id": got["id"]}).status_code == 403
    assert chat.messages_cap == 6
    assert page(world).post("/voice/side-chat", json={"action": "confirm", "id": got["id"]}).status_code == 200
    assert chat.messages_cap == 10


def test_since_pages_the_messages_and_an_unknown_id_is_404(world):
    chat = started(world)
    c = token(world)
    world.replies["b1"] = f"key {KEY} and more"

    async def reply():
        await world.driver.turn_ended(world.sessions["b1"])

    asyncio.run(reply())
    whole = c.get(f"/voice/side-chat?id={chat.id}").json()["chat"]
    later = c.get(f"/voice/side-chat?id={chat.id}&since=1").json()["chat"]
    assert [m["n"] for m in whole["messages"]] == [1, 2] and [m["n"] for m in later["messages"]] == [2]
    assert KEY not in json.dumps(whole)
    assert c.get("/voice/side-chat?id=nope").status_code == 404
    overview = c.get("/voice/side-chat").json()
    assert overview["current"]["id"] == chat.id and overview["history"][0]["id"] == chat.id
    status, body = phone(world, f"/voice/side-chat?id={chat.id}", method="GET")
    assert status == 200 and body["chat"]["id"] == chat.id


def test_erase_is_a_screens_and_only_for_an_ended_chat(world):
    chat = started(world)
    assert page(world).post("/voice/side-chat", json={"action": "erase", "id": chat.id}).status_code == 409
    token(world).post("/voice/side-chat", json={"action": "stop", "id": chat.id})
    assert token(world).post("/voice/side-chat", json={"action": "erase", "id": chat.id}).status_code == 403
    assert phone(world, "/voice/side-chat", {"action": "erase", "id": chat.id})[0] == 403
    got = page(world).post("/voice/side-chat", json={"action": "erase", "id": chat.id})
    assert got.status_code == 200 and "own record" in got.json()["note"]
    assert world.driver.store.get(chat.id).messages == []


@pytest.mark.parametrize("body", [
    {"action": "start", "sessions": ["billing"], "topic": "x"}, {"action": "start", "sessions": ["billing", "shop"]},
    {"action": "start", "sessions": ["billing", "shop"], "topic": "x", "messages": "6"},
    {"action": "start", "sessions": ["billing", "nobody"], "topic": "x"}, {"action": "nope"}, [],
])
def test_a_bad_body_is_refused(world, body):
    assert page(world).post("/voice/side-chat", json=body).status_code in (400, 404)
    assert world.driver.pending is None


def test_a_refused_start_says_why(world):
    world.sessions["s1"].machine = "devbox"
    got = page(world).post("/voice/side-chat", json=START)
    assert got.status_code == 409 and "side chats with a session on another machine" in got.json()["detail"]


def test_the_phone_may_reach_the_route():
    assert guards.phone_path("/voice/side-chat")


def test_nothing_answers_over_the_tls_listener_without_the_phones_key(world):
    assert phone(world, "/voice/side-chat", START, key=False)[0] == 403
    assert phone(world, "/voice/side-chat", method="GET", key=False)[0] == 403
    assert world.driver.pending is None


def test_a_mode_reported_differently_at_the_tap_starts_nothing(world):
    """A Codex thread whose policy Pointe learned anew (a resume) between the card and Start: the card no longer says
    how it acts."""
    world.modes["s1"] = sidechat.UNKNOWN
    pending = token(world).post("/voice/side-chat", json=START).json()["pending"]
    assert "I can't tell whether shop asks before acting." in pending["line"]
    world.modes["s1"] = sidechat.SKIPS
    got = page(world).post("/voice/side-chat", json={"action": "confirm", "id": pending["id"]})
    assert got.status_code == 409 and world.driver.current is None and world.sent == []
