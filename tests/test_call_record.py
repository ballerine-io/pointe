"""The call's text record on disk, and the send's target on the conversation (NEXT.md L10, pointe/callrecord.py).

A call writes one file in the state folder: each utterance (the user's and Pointe's), each send with where it went or
why it did not, and each answer to a permission. A turn whose words were sent shows its target on the page. Synthetic
sessions and words; the record lives in the test's own folder.

uv run --locked pytest -q tests/test_call_record.py --runslow   # --runslow: the page test in headless Chrome
"""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

import callrecord  # noqa: E402
from page_rig import CHROME  # noqa: E402
from test_orchestrator import add, d, fake_conn, no_classifier, open_gates, record_dispatch, send  # noqa: E402,F401


def lines(record: callrecord.CallRecord) -> list[dict]:
    return [json.loads(line) for line in record.path.read_text().splitlines()]


def _recorded(d, monkeypatch, tmp_path):  # noqa: F811
    record = callrecord.CallRecord(tmp_path / "calls")
    monkeypatch.setattr(d, "CALL_RECORD", record)
    return record


def test_a_send_shows_its_target_on_the_users_turn_and_in_the_record(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    add(d, "s1", "billing")
    add(d, "s2", "docs")
    d.REGISTRY.active_id = "s2"
    sent = record_dispatch(d, monkeypatch)
    no_classifier(d, monkeypatch)
    asyncio.run(d._on_connect(fake_conn()))  # the call starts its file
    d._remember("user", "tell billing to run the tests")
    open_gates(d, monkeypatch, "tell billing to run the tests")
    asyncio.run(send(d, "Run the tests"))
    assert sent == [("billing", "Run the tests")]
    turn = next(t for t in d._talk() if t["who"] == "user")
    assert turn["sent_to"] == ["billing (Claude Code)"]
    said = lines(record)
    assert {"kind": "user", "text": "tell billing to run the tests"}.items() <= said[0].items()
    send_line = next(x for x in said if x["kind"] == "send")
    assert send_line["text"] == "Run the tests" and send_line["to"] == ["billing"] and send_line["how"]


def test_the_target_names_the_agent_that_runs_the_session(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    add(d, "s3", "shop", harness="codex")
    d._remember("user", "tell codex in shop to skip the flaky test")
    d._record("Skip the flaky test", ["shop"], "named")
    turn = next(t for t in d._talk() if t["who"] == "user")
    assert turn["sent_to"] == ["shop (Codex)"]
    assert lines(record)[-1]["to"] == ["shop"]  # the record keeps the session's name


def test_a_send_that_did_not_go_is_recorded_with_why_and_marks_no_turn(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    d._remember("user", "and the docs too")
    d._record("Update the docs", [], "blocked: the user said to hold")
    assert lines(record)[-1] == {**lines(record)[-1], "kind": "send", "to": [], "how": "blocked: the user said to hold"}
    assert all("sent_to" not in t for t in d._talk())


def test_an_answer_to_a_permission_is_recorded(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    s = add(d, "s1", "billing")
    d.REGISTRY.active_id = "s1"
    d.state.conn = fake_conn()
    record.start()

    async def run():
        s.permission_id, s.permission_full = "p1", 'Bash\n{"command": "rm -rf build"}'
        s.permission_answer = asyncio.get_running_loop().create_future()
        assert await d._apply_answer(s, "p1", "allow", "user said: 'yes'")

    asyncio.run(run())
    answer = next(x for x in lines(record) if x["kind"] == "approval")
    assert answer["session"] == "billing" and answer["decision"] == "allow" and answer["by"] == "voice"
    assert "rm -rf build" in answer["request"]


def test_pointes_own_words_are_recorded_and_nothing_after_the_call_ends(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    d._bot_says("Sent to billing.")
    path = record.path
    d._call_ended()
    d._remember("user", "typed after the call")
    assert [(x["kind"], x["text"]) for x in (json.loads(x) for x in path.read_text().splitlines())] == \
        [("pointe", "Sent to billing.")]


def test_a_meetings_words_never_reach_the_file(tmp_path):
    record = callrecord.CallRecord(tmp_path / "calls")
    record.start()
    record.said("user", "Dana thinks the launch slips to March", meeting=True)
    assert lines(record) == [{**lines(record)[0], "kind": "user", "meeting": True}]
    assert "Dana" not in record.path.read_text()


def test_secrets_are_masked_and_the_file_is_the_owners_alone(tmp_path):
    record = callrecord.CallRecord(tmp_path / "calls")
    record.start()
    record.said("user", "the key is sk-proj-abcdefghijklmnopqrstuvwx and it goes in the env")
    text = record.path.read_text()
    assert "abcdefghijklmnopqrstuvwx" not in text and "the key is" in text
    assert stat.S_IMODE(record.path.stat().st_mode) == 0o600


def test_only_the_newest_calls_are_kept_by_when_they_were_written(tmp_path, monkeypatch):
    monkeypatch.setattr(callrecord, "KEEP", 3)
    folder = tmp_path / "calls"
    folder.mkdir()
    for i, name in enumerate(["z-oldest", "y", "x", "b", "a-newest"]):  # names sort against their age: age decides
        path = folder / f"{name}.jsonl"
        path.write_text("{}\n")
        os.utime(path, (1_700_000_000 + i * 60,) * 2)
    record = callrecord.CallRecord(folder)
    record.start()
    record.said("pointe", "Sent to billing.")
    assert sorted(p.name for p in folder.glob("*.jsonl")) == sorted(["b.jsonl", "a-newest.jsonl", record.path.name])


def test_a_calls_file_is_named_by_its_start_in_utc(tmp_path):
    import re
    import time as clock

    record = callrecord.CallRecord(tmp_path / "calls")
    record.start(1_765_000_000.0)
    assert record.path.name == clock.strftime("%Y-%m-%dT%H%M%SZ.jsonl", clock.gmtime(1_765_000_000.0))
    record.said("user", "hello")
    record.start(1_765_000_000.0)  # a second call in the same second
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d{6}Z-2\.jsonl", record.path.name)


def test_a_calls_folder_made_looser_is_tightened_to_the_owners_alone(tmp_path):
    folder = tmp_path / "calls"
    folder.mkdir(mode=0o755)
    os.chmod(folder, 0o755)
    callrecord.CallRecord(folder).start()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_the_keys_pointe_holds_never_reach_the_file(tmp_path):
    record = callrecord.CallRecord(tmp_path / "calls", secrets=lambda: ["pagekey-0123456789abcdef", "", "tok-9f8e7d6c"])
    record.start()
    record.said("user", "the page key is pagekey-0123456789abcdef and the token tok-9f8e7d6c")
    record.sent("use tok-9f8e7d6c", ["billing"], "named")
    text = record.path.read_text()
    assert "pagekey-0123456789abcdef" not in text and "tok-9f8e7d6c" not in text and "[key]" in text


def test_the_daemon_masks_its_own_page_key_and_token(d, monkeypatch, tmp_path):  # noqa: F811
    record = d.CALL_RECORD
    record.start()
    d._remember("user", f"my token is {d.TOKEN} and my page key {d.PAGE_KEY}")
    text = record.path.read_text()
    assert d.TOKEN not in text and d.PAGE_KEY not in text


def test_a_persons_answer_is_recorded_with_their_name(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    s = add(d, "s1", "billing")

    async def deliver(session, request_id, verdict):
        return True

    monkeypatch.setattr(d, "_deliver_verdict", deliver)
    s.permission_id, s.permission_full = "p1", 'Bash\n{"command": "make deploy"}'
    assert asyncio.run(d._person_claimed(s, "p1", "allow", "tap", {"name": "Dana"}, ""))
    answer = next(x for x in lines(record) if x["kind"] == "approval")
    assert answer["person"] == "Dana" and answer["decision"] == "allow" and answer["by"] == "tap"


def test_an_answer_that_did_not_reach_its_session_is_recorded_as_not_delivered(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    s = add(d, "s1", "billing")
    d.state.conn = fake_conn()

    async def deliver(session, request_id, verdict):
        return False

    async def say(text):
        pass

    monkeypatch.setattr(d, "_deliver_verdict", deliver)
    monkeypatch.setattr(d, "say", say)
    s.permission_id, s.permission_full = "p1", 'Bash\n{"command": "make deploy"}'
    assert not asyncio.run(d._answer_claimed(s, "p1", "allow", "user said: 'yes'", False))
    answer = next(x for x in lines(record) if x["kind"] == "approval")
    assert answer["delivered"] is False and answer["decision"] == "allow"


@pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
def test_the_page_shows_where_a_turn_was_sent():
    from test_mute_page import _close, _page, _talk_status, _until

    status = _talk_status()
    status["talk"][0]["sent_to"] = ["shop (Codex)"]

    async def run():
        stub, browser, page = await _page(status)
        try:
            await _until(page, "document.querySelectorAll('#talk li.you').length === 2")
            return await page.eval("[...document.querySelectorAll('#talk li.you')].map(li => "
                                   "(li.querySelector('.badge.sent') || {}).textContent || '')")
        finally:
            await _close(stub, browser)

    assert asyncio.run(run()) == ["\u279c shop (Codex)", ""]


def test_a_brain_dump_the_user_sent_is_in_the_record(d, monkeypatch, tmp_path):  # noqa: F811
    from test_brain_dump import THOUGHTS, call, take

    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    call(d, monkeypatch)

    async def deliver(session, text):
        return True

    monkeypatch.setattr(d, "deliver", deliver)
    add(d, "b", "billing", "/w/billing")
    take(d, "brain dump", *THOUGHTS, "done")
    take(d, "Send it to billing.")
    sent = [x for x in lines(record) if x["kind"] == "send"]
    assert sent and sent[-1]["to"] == ["billing"] and sent[-1]["how"] == "brain dump: sent by the user"


def test_a_call_past_its_size_cap_is_cut_once_and_the_call_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr(callrecord, "MAX_BYTES", 400)
    record = callrecord.CallRecord(tmp_path / "calls")
    record.start()
    for i in range(20):
        record.said("user", f"line {i} of a long call about the billing retry fix")
    said = lines(record)
    assert said[-1]["kind"] == "cut" and [x["kind"] for x in said].count("cut") == 1
    assert record.path.stat().st_size <= 400


def test_a_line_separator_in_the_words_stays_inside_its_line(tmp_path):
    record = callrecord.CallRecord(tmp_path / "calls")
    record.start()
    record.said("user", "first second third\u0085fourth")
    record.said("pointe", "Sent to billing.")
    assert [x["kind"] for x in lines(record)] == ["user", "pointe"]  # splitlines() splits on all three
    assert lines(record)[0]["text"] == "first second third\u0085fourth"


def test_a_send_in_a_meeting_keeps_where_it_went_and_not_its_words(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    d.state.meeting = object()
    d._record("Dana wants the launch moved to March", ["billing"], "named")
    send_line = lines(record)[-1]
    assert send_line["to"] == ["billing"] and send_line["meeting"] is True and "text" not in send_line
    assert "Dana" not in record.path.read_text()


def test_a_meetings_action_items_sent_after_it_ended_keep_their_target_and_length_not_their_words(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    target = add(d, "s1", "billing")

    async def dispatch(session, text):
        return True

    monkeypatch.setattr(d, "_dispatch", dispatch)
    assert d.state.meeting is None  # the end sheet sends them once the meeting is over
    assert asyncio.run(d._send_meeting_actions(target, "Dana moves the launch to March, due Friday"))
    send_line = lines(record)[-1]
    assert send_line["to"] == ["billing"] and send_line["meeting"] is True and send_line["chars"] > 0
    assert "Dana" not in record.path.read_text()



def test_the_action_items_read_back_after_a_meeting_keep_only_their_length(d, monkeypatch, tmp_path):  # noqa: F811
    record = _recorded(d, monkeypatch, tmp_path)
    record.start()
    target = add(d, "s1", "billing")
    d.state.conn = fake_conn()
    spoken = []

    async def speak(text, request_id=None):  # BrainFront._speak's bookkeeping, without the audio
        spoken.append(text)
        d._bot_says(text, request_id)

    monkeypatch.setattr(d.state, "front", type("Front", (), {"_speak": staticmethod(speak)})())
    monkeypatch.setattr(d, "FRONT", "brain")
    line = d._actions_line(target, [{"what": "Dana moves the launch to March", "due": "Friday"}])
    asyncio.run(d._say_exactly(line, "action items read back", readback=True, room=True))
    assert spoken == [line]
    said = [x for x in lines(record) if x["kind"] == "pointe"]
    assert said and said[-1]["meeting"] is True and said[-1]["chars"] == len(line) and "text" not in said[-1]
    assert "Dana" not in record.path.read_text()


def test_the_send_the_action_items_command_reads_them_back_as_a_room_line(d, monkeypatch):  # noqa: F811
    add(d, "s1", "billing")
    d.state.last_meeting = object()
    monkeypatch.setattr(d.meetings, "action_items", lambda done, notes: [{"what": "Dana moves the launch to March"}])
    monkeypatch.setattr(d.meetings, "action_items_text", lambda done, notes: "Dana moves the launch to March")
    said = []

    async def say_exactly(line, tag, readback=False, room=False):
        said.append((tag, room))

    monkeypatch.setattr(d, "_say_exactly", say_exactly)
    assert asyncio.run(d._meeting_actions_words("send the action items to billing"))
    assert said == [("action items read back", True)]


def test_a_call_that_said_nothing_leaves_no_file(tmp_path):
    record = callrecord.CallRecord(tmp_path / "calls")
    record.start()
    path = record.path
    record.end()
    assert not path.exists()
    record.start(1_765_000_000.0)
    path = record.path
    record.start(1_765_000_060.0)  # it came back without an end
    assert not path.exists() and record.path != path
    record.said("user", "hello")
    kept = record.path
    record.end()
    assert kept.exists()
