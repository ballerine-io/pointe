"""The attention store (pointe/attention.py, docs/design/attention-items.md): one item per thing that waits for the user,
every change an event in attention.jsonl with a sequence number, rebuilt at start. Offline: no model, no network.

The daemon's own store (daemon.ATTENTION) sits in the state folder conftest.py gives the whole process, so it is shared
by every test in a worker: a test here that looks at it points it at a store of its own first (`two`).

uv run pytest -q tests/test_attention.py
"""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import approvals  # noqa: E402
from pointe import attention  # noqa: E402
from test_orchestrator import add, client_for, d, fake_conn, record_channel, verdicts  # noqa: E402,F401  (d: the daemon)

AUTH = {"authorization": "Bearer secret"}
BASE = {"cwd": "/tmp/acme-shop", "pid": os.getpid(), "transcript": "/tmp/none.jsonl"}


def opened(store, kind="question", trust="reported", key="k1", **fields):
    return store.open(kind=kind, trust=trust, source="session", action_digest=fields.pop("digest", store.digest(key=key)),
                      key=key, session="billing", session_id="s-billing", title=fields.pop("title", "billing needs you"),
                      **fields)


def answer(store, item, **fields):
    args = {"digest": item.action_digest, "decision": "allow" if item.trust == "held" else "reply",
            "principal": "owner", "via": "page", "text": "" if item.trust == "held" else "the second one"}
    return store.answer(item.id, **(args | fields))


def lines(path):
    return [json.loads(line) for line in path.read_bytes().split(b"\n") if line]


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
    last, epoch = store.seq, store.epoch
    store.close()

    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [waiting.id]
    kept = again.get(held.id)
    assert isinstance(kept, attention.Held) and kept.state == "answered" and kept.session_id == "s-billing"
    assert (kept.answer.decision, kept.answer.via, kept.answer.principal) == ("deny", "voice", "owner")
    assert opened(again, key="c") and again.seq == last + 1
    assert [e["seq"] for e in again.events_since(0)] == list(range(1, last + 2))
    assert again.epoch != epoch and again.events_since(last)[0]["epoch"] == again.epoch


def test_a_line_cut_short_by_a_crash_is_dropped_and_the_next_event_stands_on_its_own_line(tmp_path):
    store = attention.Store(tmp_path)
    first = opened(store, key="a")
    store.close()
    with open(tmp_path / attention.FILE, "a") as f:
        f.write('{"seq": 2, "type": "opened", "item": {"id": "x')  # the write the crash cut
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [first.id] and again.seq == 1
    opened(again, key="b")
    assert [e["seq"] for e in lines(tmp_path / attention.FILE)] == [1, 2]


@pytest.mark.parametrize("separator", [" ", " ", "\u0085", "\x1c", "\r"])
def test_a_line_separator_inside_an_event_keeps_it_whole(d, two, tmp_path, separator):
    """json.dumps leaves these unescaped, and str.splitlines() splits on them: the answer was dropped at the next start,
    its item reopened and closed as handed back, and the approvals record lost it."""
    client, _ = two
    ask(client, "a1b2c3d4", command=f"echo one{separator}two")
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow",
                                            "action_digest": card_digest(client, "a1b2c3d4")})
    assert r.status_code == 200, r.text
    folder = d.ATTENTION.path.parent
    d.ATTENTION.close()
    again = attention.Store(folder)
    (item,) = again.items.values()
    assert item.state == "answered" and item.answer.record["request_id"] == "a1b2c3d4"
    assert [e["type"] for e in attention.read(folder)] == ["opened", "answered"]
    assert [a["request_id"] for a in client.get("/voice/approvals", headers=AUTH).json()["approvals"]] == ["a1b2c3d4"]


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\u0085", "\x1c", "\x1d", "\x1e", "\r", "\x0b", "\x0c"])
def test_a_line_separator_in_any_text_keeps_the_event_whole_on_disk(tmp_path, separator):
    """json.dumps(ensure_ascii=False) writes these as they are, and str.splitlines() splits on every one of them."""
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held", title=f"one{separator}two")
    record = {"session": "billing", "request_id": "r1", "decision": "allow", "by": "tap", "machine": None,
              "request": f"Bash\necho one{separator}two", "cut": False, "lock": "off", "score": None}
    answer(store, item, record=record)
    store.close()
    again = attention.Store(tmp_path)
    assert again.get(item.id).state == "answered" and again.get(item.id).answer.record["request"] == record["request"]
    assert [e["type"] for e in attention.read(tmp_path)] == ["opened", "answered"]
    assert [r["request_id"] for r in approvals.read([], state=tmp_path)] == ["r1"]


def test_an_event_that_does_not_parse_as_one_is_skipped_and_the_daemon_still_starts(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, key="a")
    store.close()
    with open(tmp_path / attention.FILE, "a") as f:
        f.write('{"seq": 2, "at": 1.0, "type": "answered", "item": "%s"}\n' % item.id)  # no answer in it
        f.write('{"seq": 3, "at": 1.0, "type": "opened", "item": {"id": "x"}}\n')
        f.write('{"seq": 4, "type": "opened", "item": null}\n')
        f.write('{"seq": 5, "type": "closed", "item": ["x"], "state": "expired"}\n')
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [item.id] and again.seq == 5


def test_a_field_from_a_newer_version_is_kept_out_and_its_event_still_counts(tmp_path):
    """A downgrade keeps what a newer version wrote: unknown fields of an item and of an answer are dropped."""
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held", key="a")
    store.close()
    newer = {"seq": 2, "at": 5.0, "type": "answered", "item": item.id, "epoch": "e2",
             "answer": {"decision": "allow", "principal": "owner", "via": "page", "at": 5.0, "digest": item.action_digest,
                        "text": "", "record": None, "device": "a signature"}}
    with open(tmp_path / attention.FILE, "a") as f:
        f.write(json.dumps(newer) + "\n")
    assert attention.Store(tmp_path).get(item.id).state == "answered"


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
        answer(store, item, digest=store.digest(key="something else"))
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


def test_only_a_permission_is_held(tmp_path):
    store = attention.Store(tmp_path)
    for kind in attention.KINDS:
        if kind != "permission":
            with pytest.raises(ValueError):
                opened(store, kind, "held", key=kind)
    assert store.events_since(0) == []


def test_held_and_reported_stay_apart_through_the_file(tmp_path):
    store = attention.Store(tmp_path)
    held, reported = opened(store, "permission", "held", key="a"), opened(store, key="b")
    store.close()
    again = attention.Store(tmp_path)
    assert type(again.get(held.id)) is attention.Held and type(again.get(reported.id)) is attention.Reported
    assert again.get(held.id).to_dict()["trust"] == "held" and again.get(reported.id).to_dict()["trust"] == "reported"


def test_a_key_never_changes_its_kind_or_trust(tmp_path):
    store = attention.Store(tmp_path)
    opened(store, "question", "reported", key="k")
    for kind, trust in (("permission", "held"), ("terminal", "reported")):
        with pytest.raises(ValueError):
            opened(store, kind, trust, key="k")
    assert len(store.items) == 1


@pytest.mark.parametrize("kind,trust,closed", [("permission", "held", "handed_back"), ("question", "reported", "expired")])
def test_another_action_under_a_waiting_key_closes_the_old_item_and_opens_a_new_one(tmp_path, kind, trust, closed):
    store = attention.Store(tmp_path)
    old = opened(store, kind, trust, key="k", digest=store.digest(command="ls"))
    new = opened(store, kind, trust, key="k", digest=store.digest(command="rm -rf build"))
    assert new.id != old.id and store.get(old.id).state == closed and store.find("k").id == new.id
    with pytest.raises(attention.Refused):
        answer(store, store.get(old.id))


def test_an_answered_key_is_never_opened_again(tmp_path):
    """A sink posts on `opened`: a key that comes back after its answer must not post twice. A new question takes a
    new key."""
    store = attention.Store(tmp_path)
    item = opened(store)
    answer(store, item)
    assert opened(store).id == item.id and store.get(item.id).state == "answered"
    with pytest.raises(ValueError):
        opened(store, digest=store.digest(key="another question"))
    assert [e["type"] for e in store.events_since(0)] == ["opened", "answered"]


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


def test_a_claim_holds_the_item_until_it_is_committed_or_released(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held")
    with pytest.raises(attention.Refused):
        store.claim(item.id, digest=store.digest(key="other"), decision="allow", principal="owner", via="page")
    store.claim(item.id, digest=item.action_digest, decision="allow", principal="owner", via="page")
    assert store.claimed(item.id) and store.events_since(1) == []  # nothing is written until it is delivered
    with pytest.raises(attention.Refused):  # a second screen cannot answer it meanwhile
        store.claim(item.id, digest=item.action_digest, decision="deny", principal="owner", via="phone")
    store.release(item.id)
    assert not store.claimed(item.id) and store.get(item.id).state == "open"
    store.claim(item.id, digest=item.action_digest, decision="deny", principal="owner", via="phone")
    assert store.commit(item.id, record={"request_id": "r", "decision": "deny"}).answer.decision == "deny"
    with pytest.raises(attention.Refused):
        store.commit(item.id)


def test_a_commit_for_another_decision_than_the_claim_is_refused(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store, "permission", "held")
    store.claim(item.id, digest=item.action_digest, decision="allow", principal="owner", via="voice")
    with pytest.raises(attention.Refused):
        store.commit(item.id, record={"decision": "deny"})
    assert store.get(item.id).state == "open"


def test_a_reply_has_words(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    with pytest.raises(attention.Refused):
        answer(store, item, text="  ")
    assert answer(store, item, decision="dismiss", text="").state == "answered"


def test_a_sink_reads_copies_and_has_no_way_to_answer(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    reader = store.reader()
    assert [i.id for i in reader.open_items()] == [item.id] and reader.get(item.id).id == item.id
    assert reader.events_since(0) and (reader.seq, reader.epoch) == (store.seq, store.epoch)
    for verb in ("answer", "claim", "commit", "release", "open", "close", "snooze", "done"):
        assert not hasattr(reader, verb), verb
    reader.get(item.id).state = "answered"
    reader.open_items()[0].body = "changed"
    reader.events_since(0)[0]["item"]["state"] = "answered"
    assert store.get(item.id).state == "open" and store.get(item.id).body == item.body
    assert store.events_since(0)[0]["item"]["state"] == "open"


def test_an_unknown_kind_source_or_trust_is_not_opened(tmp_path):
    store = attention.Store(tmp_path)
    for bad in ({"kind": "email"}, {"source": "cloud"}, {"trust": "trusted"}):
        with pytest.raises(ValueError):
            store.open(**({"kind": "question", "trust": "reported", "source": "session", "action_digest": "d", "key": "k"} | bad))
    assert store.events_since(0) == []


def test_title_and_body_are_capped(tmp_path):
    store = attention.Store(tmp_path)
    item = store.open(kind="permission", trust="held", source="session", action_digest=store.digest(q=1), key="k",
                      title="t" * 1000, body="b" * 1000)
    assert len(item.title) <= attention.MAX_TEXT and len(item.body) <= attention.MAX_TEXT


@pytest.mark.parametrize("kind", [k for k in attention.KINDS if k != "permission"])
def test_a_reported_item_keeps_fixed_words_whatever_ingest_gives_it(tmp_path, kind):
    """pointe mcp opens questions with an agent's words at hand: they never reach the file, whoever calls open."""
    store = attention.Store(tmp_path)
    item = store.open(kind=kind, trust="reported", source="agent", action_digest=store.digest(q=1), key="k",
                      title="research asks", body="Delete the staging-7 database? It holds the Q3 numbers.")
    assert item.body == attention.BODIES[kind] and "staging-7" not in (tmp_path / attention.FILE).read_text()


def test_a_snoozed_item_still_waits_and_comes_back_when_its_time_is_up(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    store.snooze(item.id, until=500.0, at=100.0)
    assert store.open_items(now=200.0) == [] and [i.id for i in store.open_items(now=600.0)] == [item.id]
    assert answer(store, item).state == "answered"


def test_an_expired_item_seen_again_reopens_without_a_second_opened_event(tmp_path):
    store = attention.Store(tmp_path)
    item = opened(store)
    store.close_item(item.id, "expired")
    assert opened(store).id == item.id and store.get(item.id).state == "open"
    assert [e["type"] for e in store.events_since(0)] == ["opened", "closed", "reopened"]


def test_past_its_size_the_file_moves_aside_and_what_waits_is_carried(tmp_path, monkeypatch):
    monkeypatch.setattr(attention, "MAX_BYTES", 600)
    store = attention.Store(tmp_path)
    waiting = opened(store, key="w")
    for n in range(6):
        answer(store, opened(store, key=f"x{n}"))
    assert (tmp_path / f"{attention.FILE}.1").exists()
    seq = store.seq
    store.close()
    again = attention.Store(tmp_path)
    assert [i.id for i in again.open_items()] == [waiting.id] and again.seq == seq
    again.close()
    os.remove(tmp_path / f"{attention.FILE}.1")
    assert [i.id for i in attention.Store(tmp_path).open_items()] == [waiting.id]


def test_a_reader_in_another_process_does_not_miss_events_when_the_file_moves_aside_between_its_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(attention, "MAX_BYTES", 600)
    store = attention.Store(tmp_path)
    for n in range(4):
        answer(store, opened(store, key=f"x{n}"))
    real, moved = attention._events, []

    def events(path, mend=False):  # the file moves aside right after the reader read the older one
        got = real(path, mend)
        if path.name.endswith(".1") and not moved:
            moved.append(True)
            for n in range(3):
                answer(store, opened(store, key=f"y{n}"))
        return got

    monkeypatch.setattr(attention, "_events", events)
    seqs = [e["seq"] for e in attention.read(tmp_path)]
    assert moved and seqs == list(range(seqs[0], store.seq + 1))


def test_a_write_that_fails_leaves_the_daemon_going(tmp_path):
    (tmp_path / "state").write_text("a file where the state folder should be")
    store = attention.Store(tmp_path / "state")
    item = opened(store)
    assert store.get(item.id).state == "open" and answer(store, item).state == "answered"


def test_a_short_write_is_finished_and_a_failed_one_leaves_only_whole_lines(tmp_path, monkeypatch):
    store = attention.Store(tmp_path)
    real = os.write
    monkeypatch.setattr(attention.os, "write", lambda fd, data: real(fd, bytes(data[:7])))  # the kernel took 7 bytes
    opened(store, key="a")
    monkeypatch.setattr(attention.os, "write", real)
    assert [e["seq"] for e in lines(tmp_path / attention.FILE)] == [1]

    calls = []

    def full_disk(fd, data):
        calls.append(1)
        if len(calls) > 1:
            raise OSError(28, "No space left on device")
        return real(fd, bytes(data[:10]))

    monkeypatch.setattr(attention.os, "write", full_disk)
    opened(store, key="b")
    monkeypatch.setattr(attention.os, "write", real)
    opened(store, key="c")
    assert [e["seq"] for e in lines(tmp_path / attention.FILE)] == [1, 3]


def test_one_writer_per_state_folder(tmp_path):
    store = attention.Store(tmp_path)
    opened(store, key="a")
    other = attention.Store(tmp_path)
    assert not other.writer
    opened(other, key="b")
    assert [e["seq"] for e in lines(tmp_path / attention.FILE)] == [1]
    other.close()
    store.close()
    third = attention.Store(tmp_path)
    assert third.writer and len(third.items) == 1


def test_a_lock_file_deleted_under_a_writer_never_makes_two_writers(tmp_path):
    first = attention.Store(tmp_path)
    opened(first, key="a")
    (tmp_path / attention.LOCK_FILE).unlink()
    second = attention.Store(tmp_path)
    assert second.writer
    opened(second, key="b")
    opened(first, key="c")  # it lost the lock with its file: it writes nothing more
    assert not first.writer
    assert [e["item"]["key"] for e in lines(tmp_path / attention.FILE)] == ["a", "b"]


def test_one_entry_that_cannot_open_does_not_stop_the_others(tmp_path):
    store = attention.Store(tmp_path)
    opened(store, "terminal", "reported", key="alert::question:x:1")  # the key a question entry will want, taken
    entries = [{"id": "question:x:1", "kind": "question", "session": "", "title": "x needs you", "at": 1.0},
               {"id": "conflict:c1", "kind": "conflict", "session": "", "title": "Two sessions disagree", "at": 2.0}]
    attention.sync(store, entries, [])
    assert "item" not in entries[0] and entries[1]["item"] == store.find("alert::conflict:c1").id


def test_a_daemon_started_while_the_old_one_exits_takes_the_file_over_when_it_is_free(tmp_path):
    old = attention.Store(tmp_path)
    opened(old, key="a")
    new = attention.Store(tmp_path)
    assert not new.writer
    opened(old, key="b")  # the old daemon's last event, after the new one had read the file
    old.close()
    opened(new, key="c")
    assert new.writer and sorted(i.key for i in new.items.values()) == ["a", "b", "c"]
    assert [e["seq"] for e in lines(tmp_path / attention.FILE)] == [1, 2, 3]


@pytest.mark.parametrize("kept", ["", "not hex at all", "ab" * 8, "zz" * 32])
def test_a_key_file_that_is_not_a_key_is_replaced_once_and_kept(tmp_path, kept):
    """An empty file was a 0-byte key (no key at all); a broken one was never repaired, so each start made a new key and
    every waiting item closed and opened again: a sink posted again at every restart."""
    (tmp_path / attention.KEY_FILE).write_text(kept)
    first = attention.Store(tmp_path)
    digest = first.digest(command="ls")
    first.close()
    assert len(bytes.fromhex((tmp_path / attention.KEY_FILE).read_text())) == 32
    assert attention.Store(tmp_path).digest(command="ls") == digest
    assert stat.S_IMODE((tmp_path / attention.KEY_FILE).stat().st_mode) == 0o600


def test_a_question_waiting_across_restarts_is_not_opened_again(tmp_path):
    store = attention.Store(tmp_path)
    entries = [{"id": "question:billing:1", "kind": "question", "session": "", "title": "billing needs you", "at": 1.0}]
    attention.sync(store, entries, [])
    store.close()
    again = attention.Store(tmp_path)
    attention.sync(again, [dict(e) for e in entries], [])
    assert [e["type"] for e in attention.read(tmp_path)] == ["opened"]


def test_the_digest_is_keyed_to_this_install_and_its_key_is_private(tmp_path):
    a, b = attention.Store(tmp_path / "a"), attention.Store(tmp_path / "b")
    assert a.digest(command="ls") == a.digest(command="ls") != b.digest(command="ls")
    key = tmp_path / "a" / attention.KEY_FILE
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    a.close()
    assert attention.Store(tmp_path / "a").digest(command="ls") == a.digest(command="ls")


def test_every_runs_its_work_on_a_timer_and_a_failure_does_not_stop_it():
    runs = []

    def work():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("the first pass fails")

    async def run():
        task = asyncio.create_task(attention.every(0.01, work))
        await asyncio.sleep(0.1)
        task.cancel()

    asyncio.run(run())
    assert len(runs) >= 3



def card_digest(client, request_id: str) -> str:
    """The digest a card shows for this request, from the status: what its Approve names."""
    return next(a for a in status(client) if a["kind"] == "permission" and a["request_id"] == request_id)["action_digest"]

# ---------- where a tap came from ----------

def test_a_tap_names_its_screen():
    def tap(state=None, headers=None):
        return attention.tap_via(SimpleNamespace(scope={"state": state or {}}, headers=headers or {}))

    assert tap({"pointe_phone": True}) == "phone"
    assert tap(headers={"x-pointe-proof": "v1.1.a.b.c"}) == "mac"
    assert tap() == "page"
    assert attention.tap_via(SimpleNamespace()) == "page"


# ---------- the daemon writes it ----------

@pytest.fixture
def two(d, monkeypatch, tmp_path):
    """Two sessions with channels, the store and the journal in a folder of this test's: not tmp_path itself, which
    the daemon's own store holds when this test is the first to import the daemon (conftest's `d`)."""
    store = attention.Store(tmp_path / "state")
    monkeypatch.setattr(d, "ATTENTION", store)
    monkeypatch.setattr(d, "JOURNAL", tmp_path / "state" / "journal.jsonl")
    client = client_for(d)
    client.post("/voice/register", headers=AUTH, json={"id": "e", "name": "bluebell/dev", "channel_url": "http://127.0.0.1:1/b", **BASE})
    client.post("/voice/register", headers=AUTH, json={"id": "f", "name": "river-lantern", "channel_url": "http://127.0.0.1:1/r", **BASE})
    d.state.conn = fake_conn()
    yield client, record_channel(d, monkeypatch)
    store.close()


def ask(client, request_id, command="git push origin dev", channel="http://127.0.0.1:1/r"):
    r = client.post("/voice/permission", headers=AUTH, json={"channel_url": channel, "request_id": request_id,
                                                             "tool_name": "Bash", "description": "Push",
                                                             "input_preview": json.dumps({"command": command})})
    assert r.status_code == 200, r.text


def status(client):
    r = client.get("/voice/status")
    assert r.status_code == 200, r.text
    return r.json()["attention"]


def lantern(d):
    return next(s for s in d.REGISTRY.sessions.values() if s.name == "river-lantern")


def test_a_permission_opens_one_held_item_that_the_status_names(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    for _ in range(3):
        entry = next(a for a in status(client) if a["kind"] == "permission")
    (item,) = d.ATTENTION.open_items()
    assert isinstance(item, attention.Held) and item.session == "river-lantern" and item.source == "session"
    assert item.session_id == "f"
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
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow",
                                            "action_digest": card_digest(client, "a1b2c3d4")})
    assert r.status_code == 200, r.text
    (item,) = [i for i in d.ATTENTION.items.values() if i.kind == "permission"]
    assert item.state == "answered"
    assert (item.answer.decision, item.answer.principal, item.answer.via) == ("allow", "owner", "page")
    assert item.answer.record["by"] == "tap" and item.answer.record["request"].startswith("Bash")

    d.JOURNAL.unlink(missing_ok=True)
    (record,) = client.get("/voice/approvals", headers=AUTH).json()["approvals"]
    assert (record["session"], record["request_id"], record["decision"], record["by"]) == ("river-lantern", "a1b2c3d4", "allow", "tap")
    assert set(record) == {"at", "session", "machine", "request_id", "decision", "by", "request", "cut", "lock", "score"}

    folder = d.ATTENTION.path.parent
    d.ATTENTION.close()
    again = attention.Store(folder)
    assert again.get(item.id).state == "answered" and again.open_items() == []


def test_a_tap_that_names_the_digest_it_showed_is_taken(d, two):
    client, posts = two
    ask(client, "a1b2c3d4")
    shown = next(a for a in status(client) if a["kind"] == "permission")["action_digest"]
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow",
                                            "action_digest": shown})
    assert r.status_code == 200 and verdicts(posts) == [{"request_id": "a1b2c3d4", "behavior": "allow"}]


def test_a_tap_for_another_action_is_refused_before_anything_is_delivered(d, two):
    client, posts = two
    ask(client, "a1b2c3d4")
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow",
                                            "action_digest": "0" * 64})
    assert r.status_code == 409 and verdicts(posts) == []
    (item,) = d.ATTENTION.items.values()
    assert item.state == "open" and not d.ATTENTION.claimed(item.id) and lantern(d).permission_id == "a1b2c3d4"


@pytest.mark.parametrize("broken", ["open", "claim", "commit", "release", "close_item"])
def test_a_store_that_fails_never_breaks_status_a_request_or_an_answer(d, two, monkeypatch, broken):
    client, posts = two
    ask(client, "a1b2c3d4")

    def fail(*_a, **_k):
        raise RuntimeError("the store broke")

    monkeypatch.setattr(d.ATTENTION, broken, fail)
    bluebell = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    bluebell.idle_since, bluebell.needs = 1000.0, {"need": "Which branch?"}
    ask(client, "c0ffee01", channel="http://127.0.0.1:1/b")
    assert {a["request_id"] for a in status(client) if a["kind"] == "permission"} == {"a1b2c3d4", "c0ffee01"}

    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow",
                                            "action_digest": card_digest(client, "a1b2c3d4")})
    assert r.status_code == 200 and verdicts(posts) == [{"request_id": "a1b2c3d4", "behavior": "allow"}]
    assert lantern(d).permission_id is None

    async def lost(*_a, **_k):
        return False

    monkeypatch.setattr(d, "post_channel", lost)
    r = client.post("/voice/approve", json={"session": "bluebell/dev", "request_id": "c0ffee01", "decision": "deny"})
    assert r.status_code == 502 and bluebell.permission_id == "c0ffee01"
    bluebell.permission_id, bluebell.permission_since = None, None  # then its terminal answered it
    assert status(client) is not None


def test_an_answer_in_the_journal_and_the_store_is_listed_once(d, two, tmp_path):
    client, _ = two
    sink = d.logger.add(d._journal, level="INFO", diagnose=False, backtrace=False)
    try:
        ask(client, "a1b2c3d4")
        client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "deny"})
    finally:
        d.logger.remove(sink)
    assert "approval " in d.JOURNAL.read_text()
    assert [a["request_id"] for a in client.get("/voice/approvals", headers=AUTH).json()["approvals"]] == ["a1b2c3d4"]


def test_a_spoken_yes_is_answered_by_voice(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    assert asyncio.run(d._apply_answer(lantern(d), "a1b2c3d4", "allow", "user said: 'yes'"))
    (item,) = d.ATTENTION.items.values()
    assert (item.answer.via, item.answer.principal, item.answer.record["by"]) == ("voice", "owner", "voice")


def test_a_scoped_yes_is_answered_by_pointe(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    assert asyncio.run(d._apply_answer(lantern(d), "a1b2c3d4", "allow", f"{approvals.SCOPED}p0", quiet=True))
    (item,) = d.ATTENTION.items.values()
    assert (item.answer.principal, item.answer.via, item.answer.record["by"]) == ("pointe", "voice", "scoped")


@pytest.mark.parametrize("failure", [AssertionError, RuntimeError, asyncio.CancelledError])
def test_a_delivery_that_raises_gives_the_claim_up(d, two, monkeypatch, failure):
    """post_channel asserts and catches only aiohttp's errors, and a task can be cancelled: a claim kept by such a
    failure held the item open for good, and the next answer from another screen committed the old claim."""
    client, posts = two
    ask(client, "a1b2c3d4")

    async def raises(*_a, **_k):
        raise failure("delivery failed")

    monkeypatch.setattr(d, "post_channel", raises)
    with pytest.raises(failure):
        asyncio.run(d._apply_answer(lantern(d), "a1b2c3d4", "allow", "user said: 'yes'"))
    (item,) = d.ATTENTION.items.values()
    assert item.state == "open" and not d.ATTENTION.claimed(item.id)

    monkeypatch.setattr(d, "post_channel", _ok(posts))
    lantern(d).permission_id = "a1b2c3d4"
    assert asyncio.run(d._apply_answer(lantern(d), "a1b2c3d4", "deny", "tapped", via="phone"))
    assert (item.state, item.answer.decision, item.answer.via) == ("answered", "deny", "phone")
    assert item.answer.record["decision"] == "deny" and item.answer.record["by"] == "tap"


def _ok(posts):
    async def post(session, path, body):
        posts.append((session.name, path, body))
        return True
    return post


def test_a_person_whose_delivery_raises_gives_the_claim_up(d, two, monkeypatch):
    client, _ = two
    ask(client, "a1b2c3d4")

    async def raises(*_a, **_k):
        raise RuntimeError("delivery failed")

    monkeypatch.setattr(d, "_deliver_verdict", raises)
    with pytest.raises(RuntimeError):
        asyncio.run(d._person_answered(lantern(d), "a1b2c3d4", "allow", "tap", {"name": "Dana", "id": "p1"}, ""))
    (item,) = d.ATTENTION.items.values()
    assert item.state == "open" and not d.ATTENTION.claimed(item.id)


def test_a_digest_sent_for_a_request_with_no_item_is_refused(d, two):
    client, posts = two
    session = lantern(d)
    session.permission_id = "f00dcafe"  # pending from before a restart: it never opened an item
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "f00dcafe", "decision": "allow",
                                            "action_digest": "0" * 64})
    assert r.status_code == 409 and verdicts(posts) == []
    assert not asyncio.run(d._apply_answer(session, "f00dcafe", "allow", "tapped", digest="0" * 64))
    assert verdicts(posts) == [] and session.permission_id == "f00dcafe"


def test_an_answer_that_did_not_arrive_leaves_the_item_open_and_unclaimed(d, two, monkeypatch):
    client, _ = two
    ask(client, "a1b2c3d4")

    async def lost(*_a, **_k):
        return False

    monkeypatch.setattr(d, "post_channel", lost)
    assert not asyncio.run(d._apply_answer(lantern(d), "a1b2c3d4", "allow", "tapped"))
    (item,) = d.ATTENTION.items.values()
    assert item.state == "open" and not d.ATTENTION.claimed(item.id)


def test_a_request_handed_back_to_its_terminal_closes_as_handed_back(d, two):
    client, _ = two
    ask(client, "a1b2c3d4")
    session = lantern(d)
    session.permission_id, session.permission_since = None, None  # its terminal answered it
    assert not [a for a in status(client) if a["kind"] == "permission"]
    (item,) = d.ATTENTION.items.values()
    assert item.state == "handed_back" and item.answer is None


def test_an_answer_on_its_way_is_never_taken_for_a_hand_back_even_if_the_session_is_renamed(d, two, monkeypatch):
    client, posts = two
    ask(client, "a1b2c3d4")
    session = lantern(d)

    async def slow(s, path, body):  # while the verdict travels: the session is renamed and a client reads the status
        s.name, s.permission_since = "river-lantern-2", None
        status(client)
        (item,) = d.ATTENTION.items.values()
        assert item.state == "open"
        posts.append((s.name, path, body))
        return True

    monkeypatch.setattr(d, "post_channel", slow)
    assert asyncio.run(d._apply_answer(session, "a1b2c3d4", "allow", "tapped"))
    (item,) = d.ATTENTION.items.values()
    assert item.state == "answered" and item.answer.decision == "allow"


def test_a_question_opens_once_expires_when_it_no_longer_waits_and_its_words_stay_out_of_the_file(d, two, tmp_path):
    client, _ = two
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    session.idle_since, session.needs = 1000.0, {"need": "Which branch should I push, staging-7 or main?"}
    for _ in range(3):
        entry = next(a for a in status(client) if a["kind"] == "question")
    assert "staging-7" in entry["body"]  # the live entry keeps its words
    (item,) = d.ATTENTION.open_items()
    assert isinstance(item, attention.Reported) and entry["item"] == item.id and entry["trust"] == "reported"
    assert (item.kind, item.opened_at, item.session_id) == ("question", 1000.0, "e")
    assert "staging-7" not in d.ATTENTION.path.read_text()  # the file keeps fixed words
    session.needs = None
    status(client)
    assert d.ATTENTION.get(item.id).state == "expired"
    assert [e["type"] for e in d.ATTENTION.events_since(0)] == ["opened", "closed"]


def test_the_store_follows_the_sessions_with_no_client_open(d, two):
    """The timer the daemon starts (attention.every) runs the same pass as a status read: a hand-back is recorded with
    no page, app or phone polling."""
    client, _ = two
    ask(client, "a1b2c3d4")
    session = lantern(d)
    session.permission_id, session.permission_since = None, None
    d._attention()  # what the timer runs
    (item,) = d.ATTENTION.items.values()
    assert item.state == "handed_back"
    assert "attention.every(" in Path(d.__file__).read_text()


def test_a_store_that_fails_never_breaks_a_finished_turn(d, two, monkeypatch):
    async def digest(session, text):
        return {}

    def fail(*_a, **_k):
        raise RuntimeError("the store broke")

    monkeypatch.setattr(d, "_digest_turn", digest)
    monkeypatch.setattr(d.ATTENTION, "done", fail)
    d.state.conn = None
    d.state.unconfirmed["e"] = ["Which branch?"]
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    asyncio.run(d.feed(session, f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}Pushed.", True))
    assert d.state.carried and "Pushed." in d.state.carried[-1][1]


@pytest.mark.parametrize("hears", [False, True])
def test_a_finished_turn_the_feed_brings_is_listed_only_if_the_follower_does_not_hear_it(d, two, monkeypatch, hears):
    async def digest(session, text):
        return {}

    monkeypatch.setattr(d, "_digest_turn", digest)
    monkeypatch.setattr(d.FOLLOW, "hears", lambda sid: hears)
    d.state.conn = None
    session = next(s for s in d.REGISTRY.sessions.values() if s.name == "bluebell/dev")
    asyncio.run(d.feed(session, f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}Pushed.", True))
    if hears:  # it says so itself: here it would be twice
        assert d.ATTENTION.done_since(0) == []
        return
    (done,) = d.ATTENTION.done_since(0)
    assert (done["session"], done["source"], done["machine"]) == ("bluebell/dev", "session", "")
    assert "Pushed" not in json.dumps(done)


def test_a_tap_that_names_no_digest_may_deny_but_never_approve(d, two):
    """An Approve is bound to the action its card showed by that action's digest; one that names none (an app older
    than the digest, a script) could approve whatever the request id holds by then. It may still deny."""
    client, posts = two
    ask(client, "a1b2c3d4")
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "allow"})
    assert r.status_code == 409 and r.json()["detail"] == d.UNBOUND_APPROVE and verdicts(posts) == []
    (item,) = d.ATTENTION.items.values()
    assert item.state == "open" and not d.ATTENTION.claimed(item.id) and lantern(d).permission_id == "a1b2c3d4"
    r = client.post("/voice/approve", json={"session": "river-lantern", "request_id": "a1b2c3d4", "decision": "deny"})
    assert r.status_code == 200 and verdicts(posts) == [{"request_id": "a1b2c3d4", "behavior": "deny"}]
