"""The Sessions manager's API: each status row carries what the manager shows (last activity, kept quiet, on hold, in
focus, and on the Mac whether it is watched); GET /voice/sessions adds the sessions that left the voice; POST
/voice/quiet keeps a session quiet as the spoken words do; POST /voice/forget forgets one that left, from a screen only."""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import add, client_for, d  # noqa: E402,F401


@pytest.fixture
def three(d, monkeypatch):
    async def none():
        return []
    monkeypatch.setattr(d, "_discover", none)
    d.REGISTRY.gone.clear()
    d.FOUND.update(at=0.0, items={})
    a = add(d, "a", "alpha")
    b = add(d, "b", "beta")
    c = add(d, "c", "gamma")
    d.REGISTRY.set_active("a")
    yield d, a, b, c


def rows(d, client=None) -> dict:
    return {r["id"]: r for r in (client or client_for(d)).get("/voice/status").json()["sessions"]}


def token_client(d):
    from fastapi.testclient import TestClient

    return TestClient(d.app, base_url="http://127.0.0.1:7860", headers={"authorization": f"Bearer {d.TOKEN}"})


# ---------- the row keys ----------

def test_a_row_says_when_it_last_moved_and_whether_it_is_quiet_or_on_hold(three):
    d, a, b, c = three
    a.active_at = 1_765_000_000.0
    b.active_at, b.idle_since = 0.0, 1_765_000_100.0
    c.quiet, c.on_hold = True, True
    r = rows(d)
    assert r["a"]["last_active_at"] == 1_765_000_000.0 and r["b"]["last_active_at"] == 1_765_000_100.0
    assert r["c"]["quiet"] is True and r["c"]["on_hold"] is True and r["a"]["quiet"] is False
    assert all("in_focus" in x for x in r.values())


def test_every_row_names_its_machine_this_macs_own_as_the_machines_list_names_it(three):
    """The page tells a session here from one elsewhere by this (ui_handoffs.html runsHere), never by a row with no machine."""
    d, a, b, c = three
    b.machine = "devbox"
    status = client_for(d).get("/voice/status").json()
    here = [m["name"] for m in status["machines"] if m["here"]]
    assert {r["id"]: r["machine"] for r in status["sessions"]} == {"a": here[0], "b": "devbox", "c": here[0]} and here[0]


def test_watching_is_on_the_macs_rows_and_never_on_the_phones(three, monkeypatch):
    d, a, b, c = three
    monkeypatch.setattr(d.HANDOFFS, "watched", lambda: {"b"})
    r = rows(d)
    assert r["b"]["watching"] is True and r["a"]["watching"] is False
    monkeypatch.setattr(d, "_off_the_mac", lambda request: True)
    assert all("watching" not in x for x in rows(d).values())


def test_the_old_row_keys_are_unchanged(three):
    d, *_ = three
    row = rows(d)["a"]
    for key, kind in {"id": str, "name": str, "harness": str, "working": bool, "waiting": bool, "machine": str,
                      "online": bool}.items():
        assert isinstance(row[key], kind), key


# ---------- GET /voice/sessions ----------

def test_the_list_has_the_rows_with_when_each_joined_and_the_ones_that_left(three, monkeypatch):
    d, a, b, c = three
    asyncio.run(d._drop(c))
    out = client_for(d).get("/voice/sessions").json()
    assert sorted(s["id"] for s in out["sessions"]) == ["a", "b"]
    assert all("joined_at" in s and "label" in s for s in out["sessions"])
    gone = out["departed"]
    assert [g["id"] for g in gone] == ["c"] and gone[0]["name"] == "gamma" and gone[0]["left_at"] > 0
    assert gone[0]["can_reopen"] is False and "reopen" not in gone[0]


def test_a_session_that_left_and_can_be_reopened_carries_its_reopen_key(three, monkeypatch):
    d, a, b, c = three
    asyncio.run(d._drop(c))
    found = d.discovery.Found("claude-code", "c", "gamma", "/w/gamma", "recent", time.time(), joinable=True)

    async def listing():
        d.FOUND.update(at=time.time(), items={found.key: found})
        return [found]
    monkeypatch.setattr(d, "_discover", listing)
    gone = client_for(d).get("/voice/sessions").json()["departed"][0]
    assert gone["can_reopen"] is True and gone["reopen"] == found.key


def test_at_most_twenty_that_left(three):
    d, *_ = three
    for i in range(25):
        s = add(d, f"x{i}", f"extra{i}")
        asyncio.run(d._drop(s))
    assert len(client_for(d).get("/voice/sessions").json()["departed"]) == 20


# ---------- POST /voice/quiet ----------

def test_quiet_by_route_is_quiet_by_voice_and_writes_its_line(three):
    d, a, b, c = three
    r = client_for(d).post("/voice/quiet", json={"session": "beta", "on": True})
    assert r.status_code == 200 and r.json() == {"quiet": True} and b.quiet
    line = client_for(d).get("/voice/status").json()["voice_lines"][-1]
    assert line["line"] == d.voice_lines.quiet(["beta"], True) and line["session_id"] == "b"
    assert client_for(d).post("/voice/quiet", json={"session": "b", "on": False}).json() == {"quiet": False}
    assert not b.quiet


def test_quiet_refuses_an_unknown_session_and_a_bad_body(three):
    d, *_ = three
    assert client_for(d).post("/voice/quiet", json={"session": "nobody", "on": True}).status_code == 404
    assert client_for(d).post("/voice/quiet", json={"session": "beta", "on": "yes"}).status_code == 400


def test_quiet_is_saved(three):
    d, a, b, c = three
    client_for(d).post("/voice/quiet", json={"session": "beta", "on": True})
    saved = json.loads(d.REGISTRY.path.read_text()) if d.REGISTRY.path else None
    if saved is not None:
        assert next(s for s in saved["sessions"] if s["id"] == "b")["quiet"] is True


# ---------- POST /voice/forget ----------

def _left(d, s):
    s.named_by = "user"
    d.REGISTRY.took_off(s)
    asyncio.run(d._drop(s))


def test_forget_removes_each_listed_thing_and_nothing_else(three, monkeypatch):
    d, a, b, c = three
    brief = d.STATE_DIR / "briefs" / "c.json"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("{}")
    other = d.STATE_DIR / "briefs" / "a.json"
    other.write_text("{}")
    d.SINCE_NAMES.joined_now("c", time.time(), "/w/gamma")
    d.HANDOFFS.outcomes.append({"id": "o1", "handoff": "h1", "source": "c", "name": "gamma", "end": "done", "at": time.time(),
                                "dismissed": False, "gate": "send", "say": "done", "minutes": 0, "sink": True})
    _left(d, c)
    assert "c" in d.REGISTRY.departed and d.REGISTRY.kept_names and "c" in d.REGISTRY.left
    r = client_for(d).post("/voice/forget", json={"id": "c"})
    assert r.status_code == 200 and r.json() == {}
    assert "c" not in d.REGISTRY.departed and "c" not in d.REGISTRY.left and "c" not in d.REGISTRY.kept_names
    assert not brief.exists() and other.exists()
    assert "c" not in d.SINCE_NAMES.ids and not any(o["source"] == "c" for o in d.HANDOFFS.outcomes)
    assert "a" in d.REGISTRY.sessions and "b" in d.REGISTRY.sessions


def test_forget_refuses_a_session_on_the_voice(three):
    d, *_ = three
    assert client_for(d).post("/voice/forget", json={"id": "a"}).status_code == 409


def test_forget_refuses_an_agent_framework_session(three, monkeypatch):
    d, a, b, c = three
    monkeypatch.setattr(d, "_is_agent", lambda s: s.id == "c")
    _left(d, c)
    r = client_for(d).post("/voice/forget", json={"id": "c"})
    assert r.status_code == 409 and "Agents" in r.json()["detail"]


def test_forget_needs_a_screen_never_the_token_alone(three):
    d, a, b, c = three
    _left(d, c)
    assert token_client(d).post("/voice/forget", json={"id": "c"}).status_code == 403
    assert "c" in d.REGISTRY.departed


def test_forget_of_an_unknown_id(three):
    d, *_ = three
    assert client_for(d).post("/voice/forget", json={"id": "nope"}).status_code == 404


# ---------- the phone's paths ----------

@pytest.mark.parametrize("path", ["/voice/sessions", "/voice/quiet", "/voice/forget"])
def test_the_routes_are_on_the_phones_list(path):
    from pointe.guards import phone_path

    assert phone_path(path)


def test_the_registry_never_forgets_a_session_on_the_voice(three, monkeypatch):
    d, a, *_ = three
    a.named_by = "user"
    monkeypatch.setitem(d.REGISTRY.kept_names, "a", "alpha")  # restored after: a kept name outlived the test and renamed later ones
    assert d.REGISTRY.forget("a") is False and d.REGISTRY.kept_names["a"] == "alpha"


# ---------- review round 1 ----------

def test_forget_takes_every_watch_on_it_and_a_just_left_watch_never_tells_again(three):
    d, a, b, c = three
    d.HANDOFFS.handoffs.append({"id": "h1", "mode": "tell", "target": "me", "source": "c", "name": "gamma", "state": "armed"})
    d.HANDOFFS.proposals.append({"id": "p1", "source": "c", "name": "gamma", "by": "cli"})
    _left(d, c)
    assert client_for(d).post("/voice/forget", json={"id": "c"}).status_code == 200
    assert not any(h.get("source") == "c" for h in d.HANDOFFS.handoffs + d.HANDOFFS.proposals)
    assert "c" not in d.HANDOFFS.watched()


def test_the_ones_that_left_survive_a_restart(three, tmp_path):
    from pointe.sessions import Registry

    d, a, b, c = three
    _left(d, c)
    if d.REGISTRY.path is None:
        d.REGISTRY.path = tmp_path / "sessions.json"
    d.REGISTRY.save()
    again = Registry()
    again.load(d.REGISTRY.path)
    assert "c" in again.gone and again.gone["c"].name == "gamma" and again.gone["c"].left_at > 0
    assert "inbox_token" not in json.loads(d.REGISTRY.path.read_text())["gone"][0]
    assert again.departed == {}  # routing never answers "closed" for a name that left before a restart


def test_reopen_is_the_one_on_its_own_machine(three, monkeypatch):
    d, a, b, c = three
    asyncio.run(d._drop(c))
    elsewhere = d.discovery.Found("claude-code", "c", "gamma", "/w/gamma", "recent", time.time(), machine="other-mac")

    async def listing():
        d.FOUND.update(at=time.time(), items={elsewhere.key: elsewhere})
        return [elsewhere]
    monkeypatch.setattr(d, "_discover", listing)
    d.FOUND.update(at=0.0, items={})
    gone = client_for(d).get("/voice/sessions").json()["departed"][0]
    assert gone["can_reopen"] is False and "reopen" not in gone


def test_a_fresh_listing_is_reused(three, monkeypatch):
    d, *_ = three
    calls = []

    async def listing():
        calls.append(1)
        d.FOUND.update(at=time.time(), items={})
        return []
    monkeypatch.setattr(d, "_discover", listing)
    d.FOUND.update(at=0.0, items={})
    for _ in range(3):
        client_for(d).get("/voice/sessions")
    assert calls == [1]


def test_an_open_session_and_an_agent_are_never_reopened_from_here(three, monkeypatch):
    d, a, b, c = three
    asyncio.run(d._drop(c))
    open_one = d.discovery.Found("claude-code", "c", "gamma", "/w/gamma", "open", time.time())
    d.FOUND.update(at=time.time(), items={open_one.key: open_one})
    assert client_for(d).get("/voice/sessions").json()["departed"][0]["can_reopen"] is False
    recent = d.discovery.Found("claude-code", "c", "gamma", "/w/gamma", "recent", time.time())
    d.FOUND.update(at=time.time(), items={recent.key: recent})
    monkeypatch.setattr(d, "_is_agent", lambda s: s.id == "c")
    assert client_for(d).get("/voice/sessions").json()["departed"][0]["can_reopen"] is False


def test_the_newest_that_left_comes_first(three):
    d, a, b, c = three
    asyncio.run(d._drop(b))
    asyncio.run(d._drop(c))
    assert [g["id"] for g in client_for(d).get("/voice/sessions").json()["departed"]] == ["c", "b"]


def test_forget_writes_what_it_removed(three, tmp_path):
    from pointe import since
    from pointe.sessions import Registry

    d, a, b, c = three
    d.SINCE_NAMES.saw("gamma", "c", time.time(), "/w/gamma")
    _left(d, c)
    if d.REGISTRY.path is None:
        d.REGISTRY.path = tmp_path / "sessions.json"
    client_for(d).post("/voice/forget", json={"id": "c"})
    again = Registry()
    again.load(d.REGISTRY.path)
    assert "c" not in again.gone and "c" not in again.kept_names
    names = since.Spoken(d.SINCE_NAMES.path)
    assert "c" not in names.ids and not any(e[1] == "c" for e in names.seen)


def test_an_other_id_of_a_session_on_the_voice_is_never_forgotten(three):
    d, a, *_ = three
    a.transcript = "/w/records/older-id.jsonl"
    d.REGISTRY.kept_names["older-id"] = "alpha"
    assert client_for(d).post("/voice/forget", json={"id": "older-id"}).status_code in (404, 409)
    assert d.REGISTRY.kept_names["older-id"] == "alpha"


def test_joined_at_is_when_it_joined(three):
    d, a, *_ = three
    row = next(s for s in client_for(d).get("/voice/sessions").json()["sessions"] if s["id"] == "a")
    assert row["joined_at"] and row["joined_at"] == d.SINCE_NAMES.joined_at("a")


def test_the_routes_are_rate_limited_as_new_routes():
    from pointe import ratelimit

    assert {ratelimit.route_class(p) for p in ("/voice/focus", "/voice/quiet", "/voice/forget")} == {"new"}


def test_quiet_refuses_a_session_that_is_not_a_string(three):
    d, *_ = three
    assert client_for(d).post("/voice/quiet", json={"session": 7, "on": True}).status_code == 400


def test_the_old_row_keeps_its_mode_key(three):
    d, *_ = three
    assert rows(d)["a"]["mode"] in ("inbox", "channel")


def test_a_session_that_just_left_can_be_reopened_at_the_next_look(three, monkeypatch):
    d, a, b, c = three
    calls = []

    async def listing():
        calls.append(1)
        d.FOUND.update(at=time.time(), items={})
        return []
    monkeypatch.setattr(d, "_discover", listing)
    client_for(d).get("/voice/sessions")
    asyncio.run(d._drop(c))
    client_for(d).get("/voice/sessions")
    assert calls == [1, 1]


def test_forget_takes_the_name_the_owner_gave_it(three):
    d, a, b, c = three
    d.HANDOFFS.owner_names["c"] = "gamma"
    _left(d, c)
    client_for(d).post("/voice/forget", json={"id": "c"})
    assert "c" not in d.HANDOFFS.owner_names


def test_forget_refuses_an_id_that_is_no_session_id(three):
    d, *_ = three
    for bad in ("../victim", "a/b", "", "x" * 200):
        assert client_for(d).post("/voice/forget", json={"id": bad}).status_code == 400


def test_a_stale_row_never_clears_a_live_sessions_kept_name(three):
    from pointe.sessions import Session

    d, a, *_ = three
    a.transcript = "/w/records/a-now.jsonl"
    stale = Session("old", "old row", "/w", transcript="/w/records/a-now.jsonl")
    d.REGISTRY.gone["old"] = stale
    d.REGISTRY.kept_names["a-now"] = "alpha"
    client_for(d).post("/voice/forget", json={"id": "old"})
    assert d.REGISTRY.kept_names["a-now"] == "alpha"


def test_a_damaged_list_of_those_that_left_is_empty(tmp_path, monkeypatch):
    from pointe.sessions import Registry, Session

    monkeypatch.setattr(Session, "alive", lambda self: True)
    path = tmp_path / "sessions.json"
    path.write_text(json.dumps({"active": None, "mode": "orchestrator", "sessions": [], "gone": 5}))
    r = Registry()
    r.load(path)
    assert r.gone == {}


def test_after_a_restart_the_list_still_shows_who_left(three):
    d, a, b, c = three
    _left(d, c)
    d.REGISTRY.departed.clear()  # what a restart empties; the kept list stays
    assert [g["id"] for g in client_for(d).get("/voice/sessions").json()["departed"]] == ["c"]
