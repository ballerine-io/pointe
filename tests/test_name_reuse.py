"""A session that joins under the name of one that left inherits nothing of it: no held request, no card a tap could
answer, no alert a dismissal hid, no conflict a tap would ask it about, no finished turns on its row.

The registry keeps live names unique, but a name is free again once its session leaves: "shop" today is not "shop" an
hour ago. What waits is bound to the session's id; the name is only what the screens show.

uv run pytest -q tests/test_name_reuse.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import attention  # noqa: E402
from harnesses.agent import UNHEARD  # noqa: E402
from sessions import Session  # noqa: E402
from test_attention import AUTH, BASE  # noqa: E402
from test_orchestrator import client_for, d, fake_conn, record_channel, spoken, verdicts  # noqa: E402,F401

import pytest  # noqa: E402


@pytest.fixture
def shop(d, monkeypatch, tmp_path):
    """The store of this test's own, a call up, and a way to join and leave as "shop"."""
    store = attention.Store(tmp_path / "state")
    monkeypatch.setattr(d, "ATTENTION", store)
    monkeypatch.setattr(d, "JOURNAL", tmp_path / "state" / "journal.jsonl")
    client = client_for(d)
    d.state.conn = fake_conn()
    posts = record_channel(d, monkeypatch)
    yield client, posts
    store.close()


def join(client, sid: str, name: str = "shop"):
    r = client.post("/voice/register", headers=AUTH, json={"id": sid, "name": name, "channel_url": f"http://127.0.0.1:1/{sid}", **BASE})
    assert r.status_code == 200, r.text


def leave(client, sid: str):
    assert client.post("/voice/disconnect", json={"id": sid}).status_code == 200


def ask(client, sid: str, request_id: str, command: str):
    r = client.post("/voice/permission", headers=AUTH, json={"channel_url": f"http://127.0.0.1:1/{sid}", "request_id": request_id,
                                                             "tool_name": "Bash", "description": "Run",
                                                             "input_preview": json.dumps({"command": command})})
    assert r.status_code == 200, r.text


def attention_now(client) -> list[dict]:
    return client.get("/voice/status").json()["attention"]


def card(client, kind: str = "permission") -> dict:
    return next(a for a in attention_now(client) if a["kind"] == kind)


def test_a_held_request_of_the_session_that_left_is_not_on_the_new_ones_row(d, shop):
    client, _ = shop
    join(client, "a")
    ask(client, "a", "r1", "rm -rf build")
    held = card(client)
    leave(client, "a")
    join(client, "b")
    assert [a for a in attention_now(client) if a.get("session") == "shop"] == []
    inbox = client.get("/voice/inbox", params={"since": 0}, headers=AUTH).json()
    assert inbox["needs_you"] == []
    assert d.ATTENTION.get(held["item"]).state == "handed_back"


def test_a_tap_on_the_left_sessions_card_answers_nothing_of_the_new_one(d, shop):
    client, posts = shop
    join(client, "a")
    ask(client, "a", "r1", "rm -rf build")
    seen = card(client)  # the card the user saw: A's request, its digest
    leave(client, "a")
    join(client, "b")
    ask(client, "b", "r2", "git push --force")
    for tap in ({"request_id": "r1", "action_digest": seen["action_digest"]}, {"request_id": "r1"},
                {"request_id": "r2", "action_digest": seen["action_digest"]}):
        r = client.post("/voice/approve", json={"session": "shop", "decision": "allow", **tap})
        assert r.status_code == 409, (tap, r.text)
    assert verdicts(posts) == []
    assert d.REGISTRY.find("b").permission_id == "r2"  # still pending: B's own card answers it


def _agent(d, sid: str, name: str = "mika") -> Session:
    s = Session(id=sid, name=name, cwd="/tmp", pid=0, transcript="/tmp/none.jsonl", harness="openclaw",
                needs={"need": UNHEARD, "at": time.time()}, harness_data={"heard": 0})
    d.REGISTRY.add(s)
    return s


def test_an_alert_dismissed_for_the_session_that_left_does_not_hide_the_new_ones(d, shop):
    client, _ = shop
    d.state.conn = None  # an agent's unheard reply is an alert only with no call up
    _agent(d, "a")
    first = card(client, "agent_reply")
    assert client.post("/voice/attention", json={"id": first["id"]}).status_code == 200  # seen on the phone
    asyncio.run(d._drop(d.REGISTRY.find("a")))
    _agent(d, "b")  # a new mika, its first reply unheard
    assert [a["session"] for a in attention_now(client) if a["kind"] == "agent_reply"] == ["mika"]


def test_a_conflict_about_the_session_that_left_is_never_asked_of_the_new_one(d, shop, monkeypatch):
    client, posts = shop
    join(client, "a")
    join(client, "c", "billing")
    now = time.time()
    monkeypatch.setattr(d, "ALARM", d.conflicts.Alarm())  # this test's own: the module's outlives it
    d.ALARM.conflicts.append(d.conflicts.Conflict(
        id="k1", a="a", b="c", a_name="shop", b_name="billing", a_agent="Claude Code", b_agent="Claude Code",
        claim_a="the migration passed", claim_b="the migration failed", at_a=now - 30, at_b=now, at=now,
        why="opposite outcomes", severity="high", question_a="Did it pass?", question_b="Did it fail?"))
    leave(client, "a")
    join(client, "b")
    sent = []

    async def dispatch(target, text):
        sent.append(target.id)
        return True

    monkeypatch.setattr(d, "_dispatch", dispatch)
    r = client.post("/voice/conflicts", json={"id": "k1", "action": "ask", "side": "a"})
    assert r.status_code == 409 and sent == []


def test_on_a_call_the_new_session_is_not_announced_with_the_old_ones_request(d, shop):
    client, _ = shop
    join(client, "a")
    ask(client, "a", "r1", "rm -rf build")
    leave(client, "a")
    conn = d.state.conn = fake_conn()  # what is said from here on
    join(client, "b")
    attention_now(client)
    assert "rm -rf" not in spoken(conn) and "rm -rf" not in json.dumps(attention_now(client))


def test_the_new_sessions_row_under_done_since_counts_only_its_own_turns(d, shop):
    client, _ = shop
    join(client, "a")
    for _ in range(2):
        attention.finished(d.ATTENTION, d.REGISTRY.find("a"))
    leave(client, "a")
    join(client, "b")
    attention.finished(d.ATTENTION, d.REGISTRY.find("b"))
    done = client.get("/voice/inbox", params={"since": 0}, headers=AUTH).json()["done"]
    assert sorted(g["turns"] for g in done if g["session"] == "shop") == [1, 2]  # two sessions, two rows


@pytest.mark.parametrize("kind,tail", [("question", "1000"), ("terminal", "1000"), ("agent_reply", "0")])
def test_an_item_stored_under_the_old_name_key_is_the_same_item_after_the_update(tmp_path, kind, tail):
    """attention.jsonl from before alert ids named the session's id: what waits there is found again, not opened a
    second time (a sink would post it twice) and not expired."""
    from types import SimpleNamespace

    old = attention.Store(tmp_path)
    key = f"alert:s-shop:{kind}:shop:{tail}"
    before = old.open(kind=kind, trust="reported", source="session", action_digest=old.digest(key=key), key=key,
                      session="shop", session_id="s-shop", title="shop needs you", at=1000.0)
    old.close()
    store = attention.Store(tmp_path)
    opened = []
    store.listen(lambda e: opened.append(e) if e["type"] == "opened" else None)
    entry = {"id": f"{kind}:s-shop:{tail}", "kind": kind, "session": "shop", "session_id": "s-shop", "title": "shop needs you",
             "at": 1000.0}
    shop = SimpleNamespace(id="s-shop", name="shop", machine="", harness="claude-code")
    attention.sync(store, [entry], [shop])
    assert entry["item"] == before.id and opened == []
    assert store.get(before.id).waiting()
    store.close()
