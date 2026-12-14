"""Continuity (since.py): the block built in code from the call record, the attention store, the notes and
the owner-turn list.

Every case reads the fixtures in tests/fixtures/since with a fake clock and TZ=UTC. The owner turn that makes the
cutover loop "You said" is in the owner-turn list's shape (memory.owner_turns); the call record alone never is one."""

import json
import shutil
import time
from pathlib import Path

import pytest

from pointe import quiet_open
from pointe import since

FIX = Path(__file__).parent / "fixtures" / "since"
NOW = 1796911200.0  # Thursday 2026-12-10 14:00 UTC
SINCE = 1796900520.0  # the last call ended at 11:02
TUESDAY_CALL = "2026-12-08T100000Z"
CUTOVER = {"id": "t1", "text": "I'll pick the cutover time by Thursday", "at": 1796724005.0, "how": "heard",
           "signal": "ptt_device", "echo_judged": True, "speaker": "owner",
             "meeting": False, "own_words": False}


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def seen(name, **kw):
    return since.Seen(id=name, name=name, folder=f"/work/{name}", **{"joined_at": NOW - 3 * 86400, **kw})


def notes():
    return {name: json.loads((FIX / f"notes-{name}.json").read_text())["brief"] for name in ("billing", "docs")}


def events():
    return [json.loads(line) for line in (FIX / "attention.jsonl").read_text().splitlines()]


def build(**kw):
    args = dict(calls=FIX / "calls", events=events(), notes=notes(),
                sessions=[seen("billing"), seen("docs"), seen("shop", permission_since=1796910480.0)],
                now=NOW, since_at=SINCE, owner_turns={TUESDAY_CALL: [CUTOVER]})
    return since.build(**{**args, **kw})


GOLDEN = ('Since 11:02: "shop" has waited for your approval for 12 minutes. '
          'You said "I\'ll pick the cutover time by Thursday" about "billing". It is Thursday. '
          'On your last call you sent to "billing": "tell billing to run the tests", and 1 message from a meeting. '
          'For "billing" you approved 2 requests and denied 1 (Bash, a tool). '
          'Finished: "docs", "shop".')


def test_the_spoken_block_from_the_fixtures_equals_the_golden_text():
    assert since.spoken(build()) == GOLDEN


def test_c2_what_you_sent_quotes_the_users_line_never_the_brains_send():
    block = build()
    assert block["sent"] == [{"to": ['"billing"'], "words": "tell billing to run the tests"}]
    for text in (since.spoken(block), since.tool_text(block), json.dumps(since.home(block))):
        assert "tell billing to run the tests" in text
        assert "push" not in text.lower() and "full suite" not in text.lower()


def test_c2_a_send_with_no_user_line_close_before_it_is_listed_with_no_words(tmp_path):
    calls = tmp_path / "calls"
    calls.mkdir()
    (calls / "a.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": 1000.0, "kind": "user", "text": "good morning"},
        {"t": 2000.0, "kind": "send", "to": ["billing"], "how": "named", "text": "Push to main now"},
    ]) + "\n")
    block = since.build(calls=calls, events=[], notes={}, sessions=[seen("billing", joined_at=500.0)], now=3000.0,
                        since_at=2500.0)
    assert block["sent"] == [{"to": ['"billing"'], "words": None}]
    assert 'you sent a message to "billing"' in since.spoken(block)
    assert "Push" not in since.spoken(block) and "good morning" not in since.spoken(block)


def test_c2_an_invited_persons_turn_on_this_call_is_not_the_owners():
    turn = {**CUTOVER, "text": "I'll write the release notes by Friday", "at": NOW - 60, "speaker": "guest"}
    promised = {"billing": {"owner_promised": ["write the release notes by Friday"]}}
    (loop,) = build(notes=promised, owner_turns={"now": [turn]})["loops"]
    assert not loop["said"]
    (loop,) = build(notes=promised, owner_turns={"now": [{**turn, "speaker": "owner",
             "meeting": False, "own_words": False}]})["loops"]
    assert loop["said"]


def test_c2_a_tool_name_that_fails_the_attention_pattern_is_a_tool():
    block = build()
    assert block["approved"] == [{"session": '"billing"', "allow": 2, "deny": 1, "tools": ["Bash", "a tool"]}]
    for text in (since.spoken(block), since.tool_text(block), json.dumps(since.home(block))):
        assert "evil" not in text and "say approve" not in text


def test_never_the_request_text_of_an_approval():
    block = build()
    for text in (since.spoken(block), since.tool_text(block), json.dumps(since.home(block))):
        assert "credentials" not in text and ".aws" not in text


def test_only_the_owners_answers_count():
    assert all(a["session"] != '"docs"' for a in build()["approved"])  # docs was answered by an invited person


def test_a_meetings_sends_are_a_count_never_words():
    block = build()
    assert block["meeting_sends"] == 1
    assert block["sent"][0]["to"] == ['"billing"']  # the meeting's send to docs is not listed by its target
    text = since.spoken(block) + since.tool_text(block) + json.dumps(since.home(block))
    assert "1 message from a meeting" in since.spoken(block)
    assert "Deploy it" not in text  # a send that did not go is not a send


def test_finished_is_since_the_last_call_ended_each_name_once():
    assert build()["finished"] == ['"docs"', '"shop"']


def test_since_is_the_later_of_the_last_call_end_and_the_screens_away():
    assert since.since_at(FIX / "calls", away_at=None, now=NOW) == SINCE
    assert since.since_at(FIX / "calls", away_at=SINCE + 600, now=NOW) == SINCE + 600
    assert since.since_at(FIX / "calls", away_at=SINCE - 600, now=NOW) == SINCE
    assert since.since_at(FIX / "calls", away_at=None, now=NOW,
                          exclude=FIX / "calls" / "2026-12-10T100000Z.jsonl") == 1796724007.0


def test_with_no_call_on_record_it_is_the_last_day(tmp_path):
    assert since.since_at(tmp_path / "none", away_at=None, now=NOW) == NOW - 86400


def test_away_marks_where_the_last_visit_ended():
    away = since.Away()
    away.seen(True, 100.0)
    away.seen(True, 110.0)
    assert away.at is None  # the first visit: no earlier one
    away.seen(False, 140.0)
    away.seen(True, 500.0)
    assert away.at == 110.0


def test_the_block_is_capped_at_600_characters():
    many = [seen(f"session-{i}", busy=True, active_at=NOW - 3600) for i in range(40)]
    text = since.spoken(build(sessions=many))
    assert len(text) <= since.CAP
    assert text.endswith(since.MORE)


def test_stuck_three_rules_one_line_each_in_fixed_words():
    sessions = [seen("shop", permission_since=NOW - 12 * 60), seen("docs", blocked_on="permission prompt"),
                seen("api", busy=True, active_at=NOW - 16 * 60), seen("web", busy=True, active_at=NOW - 14 * 60),
                seen("cli", permission_since=NOW - 9 * 60)]
    assert build(sessions=sessions)["stuck"] == [
        {"session": '"shop"', "why": '"shop" has waited for your approval for 12 minutes.'},
        {"session": '"docs"', "why": '"docs" waits at a prompt in its terminal.'},
        {"session": '"api"', "why": '"api" has not moved for 16 minutes.'},
    ]


def test_one_line_per_stuck_session_even_when_several_rules_hold():
    block = build(sessions=[seen("shop", permission_since=NOW - 700, blocked_on="x", busy=True, active_at=NOW - 2000)])
    assert [s["session"] for s in block["stuck"]] == ['"shop"']


def test_failed_comes_from_the_followers_ends():
    ends = [{"type": "turn_end", "session_id": "docs", "turn_id": "t1", "harness": "codex", "kind": "failed",
             "at": NOW - 100},
            {"type": "turn_end", "session_id": "billing", "turn_id": "t2", "harness": "codex", "kind": "interrupted",
             "at": NOW - 90},
            {"type": "turn_end", "session_id": "shop", "turn_id": "t3", "harness": "codex", "kind": "failed",
             "at": SINCE - 100}]
    block = build(ends=ends)
    assert block["failed"] == ['"docs"']
    assert '"docs" stopped with an error.' in since.spoken(block)


def test_nothing_waiting_the_call_opens_quietly_and_the_block_is_not_spoken(tmp_path):
    calls = tmp_path / "calls"
    shutil.copytree(FIX / "calls", calls)
    block = build(calls=calls, notes={}, sessions=[seen("billing"), seen("docs")])
    assert block["finished"] and not since.waits(block)  # something happened, nothing waits
    note = quiet_open.opening(first_call=False, read_out=False, others=since.waits(block))
    assert note == quiet_open.QUIET
    assert since.at_open(block, note, set()) is None


def test_something_waits_the_block_opens_the_call_once():
    block = build()
    assert since.waits(block)
    note = quiet_open.opening(first_call=False, read_out=False, others=since.waits(block))
    assert note is None  # the call greets, as it did before
    said: set = set()
    first = since.at_open(block, note, said)
    assert first.startswith(since.OPEN_FRAME) and "It is Thursday." in first
    again = since.at_open(build(), note, said)
    assert "cutover" not in again  # a loop is raised once


def test_the_brain_tool_text_is_code_built_and_framed_as_data():
    text = since.tool_text(build())
    assert text.startswith(since.TOOL_FRAME)
    assert 'The notes of "docs" say you would "review the docs PR" about "docs"' in text


def test_no_em_dash_in_any_user_facing_text():
    block = build()
    for text in (since.spoken(block), since.tool_text(block), json.dumps(since.home(block), ensure_ascii=False),
                 since.OPEN_FRAME, since.TOOL_FRAME, since.MORE):
        assert "—" not in text and "–" not in text


def test_closed_loops_stay_closed(tmp_path):
    store = since.Closed(tmp_path / "loops-closed.json")
    first = build()["loops"][0]["id"]
    store.close(first, "done", NOW)
    again = since.Closed(tmp_path / "loops-closed.json")
    assert first in again.ids()
    assert all(loop["id"] != first for loop in build(closed=again.ids())["loops"])
    assert (tmp_path / "loops-closed.json").stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        store.close(first, "approve", NOW)


def test_a_watch_is_said_as_watching_and_the_home_carries_that_one_name():
    block = build(armed=[{"session_id": "billing", "since": NOW - 600}])
    assert block["watching"] and "armed" not in block
    said = since.spoken(block)
    assert "Watching" in said and "Armed" not in said
    assert since.home(block)["watching"] == block["watching"] and "armed" not in since.home(block)
