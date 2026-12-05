"""The attention store (pointe/attention.py, docs/design/attention-items.md): one item per thing that waits for the user,
every change an event in attention.jsonl with a sequence number, rebuilt at start. Offline: no model, no network.

uv run pytest -q tests/test_attention.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import attention  # noqa: E402
from test_orchestrator import add, client_for, d, fake_conn, record_channel  # noqa: E402,F401  (d is the daemon fixture)

AUTH = {"authorization": "Bearer secret"}
BASE = {"cwd": "/tmp/acme-shop", "pid": os.getpid(), "transcript": "/tmp/none.jsonl"}


def opened(store, kind="question", trust="reported", key="k1", **fields):
    return store.open(kind=kind, trust=trust, source="session", action_digest=attention.digest(key=key), key=key,
                      session="billing", title="billing needs you", **fields)


def answer(store, item, **fields):
    args = {"digest": item.action_digest, "decision": "allow" if item.trust == "held" else "reply",
            "principal": "owner", "via": "page", "text": "" if item.trust == "held" else "the second one"}
    return store.answer(item.id, **(args | fields))


# ---------- one item per thing that waits ----------

@pytest.mark.parametrize("kind", attention.KINDS)
def test_each_kind_opens_once_and_closes_when_answered(tmp_path, kind):
    store = attention.Store(tmp_path)
    trust = "held" if kind == "permission" else "reported"
    first = opened(store, kind, trust)
    again = opened(store, kind, trust)
    assert again.id == first.id and [e["type"] for e in store.events_since(0)] == ["opened"]
    assert [i.id for i in store.open_items()] == [first.id]
    done = answer(store, first)
    assert done.state == "answered" and done.closed_at is not None and store.open_items() == []
    assert [e["type"] for e in store.events_since(0)] == ["opened", "answered"]


def test_items_and_answers_survive_a_restart_and_the_sequence_goes_on(tmp_path):
    store = attention.Store(tmp_path)
    waiting = opened(store, key="a")
    held = opened(store, "permission", "held", key="b")
    answer(store, held, decision="deny", via="voice")
    last = store.seq

    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [waiting.id]
    kept = again.get(held.id)
    assert isinstance(kept, attention.Held) and kept.state == "answered"
    assert (kept.answer.decision, kept.answer.via, kept.answer.principal) == ("deny", "voice", "owner")
    assert opened(again, key="c") and again.seq == last + 1
    assert [e["seq"] for e in again.events_since(0)] == list(range(1, last + 2))


def test_a_line_cut_short_by_a_crash_is_dropped_and_the_next_event_stands_on_its_own_line(tmp_path):
    store = attention.Store(tmp_path)
    first = opened(store, key="a")
    with open(tmp_path / attention.FILE, "a") as f:
        f.write('{"seq": 2, "type": "opened", "item": {"id": "x')  # the write the crash cut
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [first.id] and again.seq == 1
    opened(again, key="b")
    lines = (tmp_path / attention.FILE).read_text().splitlines()
    assert [json.loads(line)["seq"] for line in lines] == [1, 2]


def test_an_event_that_does_not_parse_as_one_is_skipped_and_the_daemon_still_starts(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, key="a")
    with open(tmp_path / attention.FILE, "a") as f:
        f.write('{"seq": 2, "at": 1.0, "type": "answered", "item": "%s"}\n' % item.id)  # no answer in it
        f.write('{"seq": 3, "at": 1.0, "type": "opened", "item": {"id": "x"}}\n')
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [item.id] and again.seq == 3


def test_events_since_a_sequence_number_and_done_since_a_time(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, at=100.0)
    store.done("billing", "session", at=200.0)
    store.done("docs", "machine", machine="devbox", at=300.0)
    answer(store, item, at=310.0)
    assert [e["type"] for e in store.events_since(1)] == ["done", "done", "answered"]
    assert store.events_since(store.seq) == []
    assert [(e["session"], e["source"], e["machine"]) for e in store.done_since(250.0)] == [("docs", "machine", "devbox")]


def test_a_listener_hears_each_event_and_a_failing_one_breaks_nothing(tmp_path):
    store = attention.Store(tmp_path)
    heard = []
    store.listen(lambda e: 1 / 0)
    stop = store.listen(heard.append)
    item = opened(store)
    stop()
    answer(store, item)
    assert [e["type"] for e in heard] == ["opened"] and store.get(item.id).state == "answered"


# ---------- the three rules ----------

def test_an_answer_for_another_action_is_refused(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held")
    with pytest.raises(attention.Refused):
        answer(store, item, digest=attention.digest(key="something else"))
    assert store.get(item.id).state == "open" and [e["type"] for e in store.events_since(0)] == ["opened"]


@pytest.mark.parametrize("decision", ["allow", "deny"])
def test_a_reported_item_can_never_be_answered_as_an_approval(tmp_path, decision):
    store = attention.Store(tmp_path)
    item = opened(store, "question", "reported")
    assert isinstance(item, attention.Reported) and not isinstance(item, attention.Held)
    with pytest.raises(attention.Refused):
        answer(store, item, decision=decision)
    assert store.get(item.id).state == "open"


def test_a_held_item_takes_only_allow_or_deny(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held")
    for decision in ("reply", "dismiss", "yes", ""):
        with pytest.raises(attention.Refused):
            answer(store, item, decision=decision)
    assert store.get(item.id).state == "open"


def test_held_and_reported_stay_apart_through_the_file(tmp_path):
    store = attention.Store(tmp_path)
    held, reported = opened(store, "permission", "held", key="a"), opened(store, key="b")
    again = attention.Store(tmp_path)
    assert type(again.get(held.id)) is attention.Held and type(again.get(reported.id)) is attention.Reported
    assert again.get(held.id).to_dict()["trust"] == "held" and again.get(reported.id).to_dict()["trust"] == "reported"


def test_an_answer_names_who_and_from_where_and_is_taken_once(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held")
    for bad in ({"via": "fax"}, {"principal": ""}):
        with pytest.raises(attention.Refused):
            answer(store, item, **bad)
    answer(store, item)
    with pytest.raises(attention.Refused):
        answer(store, item, decision="deny")
    assert store.get(item.id).answer.decision == "allow"


def test_a_reply_has_words(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    with pytest.raises(attention.Refused):
        answer(store, item, text="  ")
    assert answer(store, item, decision="dismiss", text="").state == "answered"


def test_a_sink_reads_and_has_no_way_to_answer(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    reader = store.reader()
    assert [i.id for i in reader.open_items()] == [item.id] and reader.get(item.id).id == item.id
    assert reader.events_since(0) and reader.seq == store.seq
    for verb in ("answer", "open", "close", "snooze", "done"):
        assert not hasattr(reader, verb), verb


def test_an_unknown_kind_source_or_trust_is_not_opened(tmp_path):
    store = attention.Store(tmp_path)
    for bad in ({"kind": "email"}, {"source": "cloud"}, {"trust": "trusted"}):
        with pytest.raises(ValueError):
            store.open(**({"kind": "question", "trust": "reported", "source": "session", "action_digest": "d", "key": "k"} | bad))
    assert store.events_since(0) == []


def test_a_snoozed_item_still_waits_and_comes_back_when_its_time_is_up(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    store.snooze(item.id, until=500.0, at=100.0)
    assert store.open_items(now=200.0) == [] and [i.id for i in store.open_items(now=600.0)] == [item.id]
    assert answer(store, item).state == "answered"


def test_an_expired_item_seen_again_reopens_without_a_second_opened_event(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    store.close(item.id, "expired")
    assert opened(store).id == item.id and store.get(item.id).state == "open"
    assert [e["type"] for e in store.events_since(0)] == ["opened", "closed", "reopened"]


def test_past_its_size_the_file_moves_aside_and_what_waits_is_carried(tmp_path, monkeypatch):
    monkeypatch.setattr(attention, "MAX_BYTES", 600)
    store = attention.Store(tmp_path)
    waiting = opened(store, key="w")
    for n in range(6):
        answer(store, opened(store, key=f"x{n}"))
    assert (tmp_path / f"{attention.FILE}.1").exists()
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [waiting.id] and again.seq == store.seq
    os.remove(tmp_path / f"{attention.FILE}.1")
    assert [i.id for i in attention.Store(tmp_path).open_items()] == [waiting.id]


def test_a_write_that_fails_leaves_the_daemon_going(tmp_path):
    (tmp_path / "state").write_text("a file where the state folder should be")
    store = attention.Store(tmp_path / "state")
    item = opened(store)
    assert store.get(item.id).state == "open" and answer(store, item).state == "answered"


# ---------- where a tap came from ----------

def test_a_tap_names_its_screen():
    def tap(state=None, headers=None):
        return attention.tap_via(SimpleNamespace(scope={"state": state or {}}, headers=headers or {}))

    assert tap({"pointe_phone": True}) == "phone"
    assert tap(headers={"x-pointe-proof": "v1.1.a.b.c"}) == "mac"
    assert tap() == "page"


# ---------- the daemon writes it ----------

@pytest.fixture
def two(d, monkeypatch, tmp_path):
    """Two sessions with channels, the store and the journal in this test's folder."""
    monkeypatch.setattr(d, "ATTENTION", attention.Store(tmp_path))
    monkeypatch.setattr(d, "JOURNAL", tmp_path / "journal.jsonl")
    client = client_for(d)
    client.post("/voice/register", headers=AUTH, json={"id": "e", "name": "bluebell/dev", "channel_url": "http://127.0.0.1:1/b", **BASE})
    client.post("/voice/register", headers=AUTH, json={"id": "f", "name": "river-lantern", "channel_url": "http://127.0.0.1:1/r", **BASE})
    d.state.conn = fake_conn()
    return client, record_channel(d, monkeypatch)


def ask(client, request_id, command="git push origin dev", channel="http://127.0.0.1:1/r"):
    r = client.post("/voice/permission", headers=AUTH, json={"channel_url": channel, "request_id": request_id,
                                                             "tool_name": "Bash", "description": "Push",
                                                             "input_preview": json.dumps({"command": command})})
    assert r.status_code == 200, r.text


def status(client):
    return client.get("/voice/status").json()["attention"]


def test_a_permission_opens_one_held_item_that_the_status_names(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    for _ in range(3):
        entry = next(a for a in status(client) if a["kind"] == "permission")
    (item,) = d.ATTENTION.open_items()
    assert isinstance(item, attention.Held) and item.session == "river-lantern" and item.source == "session"
    assert (entry["item"], entry["trust"], entry["action_digest"]) == (item.id, "held", item.action_digest)
    assert [e["type"] for e in d.ATTENTION.events_since(0)] == ["opened"]
    assert "git push" not in json.dumps(item.to_dict())  # the request's text waits for the answer's record


def test_the_same_request_in_another_session_is_another_action(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    ask(client, "a1b2c3d4", channel="http://127.0.0.1:1/b")
    digests = {i.session: i.action_digest for i in d.ATTENTION.open_items()}
    assert set(digests) == {"river-lantern", "bluebell/dev"} and len(set(digests.values())) == 2


def test_a_tap_answers_the_item_with_who_and_from_where_and_the_record_outlives_the_journal(d, two, tmp_path):
    client, _ = two
    ask(client, "a1b2c3d4")
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow"})
    assert r.status_code == 200, r.text
    (item,) = [i for i in d.ATTENTION.items.values() if i.kind == "permission"]
    assert item.state == "answered"
    assert (item.answer.decision, item.answer.principal, item.answer.via) == ("allow", "owner", "page")
    assert item.answer.record["by"] == "tap" and item.answer.record["request"].startswith("Bash")

    (tmp_path / "journal.jsonl").unlink(missing_ok=True)
    (record,) = client.get("/voice/approvals", headers=AUTH).json()["approvals"]
    assert (record["session"], record["request_id"], record["decision"], record["by"]) == ("river-lantern", "a1b2c3d4", "allow", "tap")
    assert set(record) == {"at", "session", "machine", "request_id", "decision", "by", "request", "cut", "lock", "score"}

    again = attention.Store(tmp_path)
    assert again.get(item.id).state == "answered" and again.open_items() == []


def test_an_answer_in_the_journal_and_the_store_is_listed_once(d, two, tmp_path):
    client, _ = two
    sink = d.logger.add(d._journal, level="INFO", diagnose=False, backtrace=False)
    try:
        ask(client, "a1b2c3d4")
        client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "deny"})
    finally:
        d.logger.remove(sink)
    assert "approval " in (tmp_path / "journal.jsonl").read_text()
    assert [a["request_id"] for a in client.get("/voice/approvals", headers=AUTH).json()["approvals"]] == ["a1b2c3d4"]


def test_a_spoken_yes_is_answered_by_voice(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "river-lantern")
    assert asyncio.run(d._apply_answer(session, "a1b2c3d4", "allow", "user said: 'yes'"))
    (item,) = d.ATTENTION.items.values()
    assert (item.answer.via, item.answer.principal, item.answer.record["by"]) == ("voice", "owner", "voice")


def test_a_request_handed_back_to_its_terminal_closes_as_handed_back(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "river-lantern")
    session.permission_id, session.permission_since = None, None  # its terminal answered it
    assert not [a for a in status(client) if a["kind"] == "permission"]
    (item,) = d.ATTENTION.items.values()
    assert item.state == "handed_back" and item.answer is None


def test_an_answer_on_its_way_is_not_taken_for_a_hand_back(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "river-lantern")
    session.permission_id = None  # _apply_answer, while the verdict travels to the session
    status(client)
    assert next(iter(d.ATTENTION.items.values())).state == "open"


def test_a_question_opens_once_and_expires_when_it_no_longer_waits(d, two):
    client, _ = two
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    session.idle_since, session.needs = 1000.0, {"need": "Which branch should I push?"}
    for _ in range(3):
        entry = next(a for a in status(client) if a["kind"] == "question")
    (item,) = d.ATTENTION.open_items()
    assert isinstance(item, attention.Reported) and entry["item"] == item.id and entry["trust"] == "reported"
    assert (item.kind, item.opened_at, item.body) == ("question", 1000.0, entry["body"])
    session.needs = None
    status(client)
    assert d.ATTENTION.get(item.id).state == "expired"
    assert [e["type"] for e in d.ATTENTION.events_since(0)] == ["opened", "closed"]


def test_a_finished_turn_is_done_since(d, two, monkeypatch):
    async def digest(session, text):
        return {}

    monkeypatch.setattr(d, "_digest_turn", digest)
    d.state.conn = None
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    asyncio.run(d.feed(session, f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}Pushed.", True))
    (done,) = d.ATTENTION.done_since(0)
    assert (done["session"], done["source"], done["machine"]) == ("bluebell/dev", "session", "")
    assert "Pushed" not in json.dumps(done)
