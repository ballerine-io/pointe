"""The scoped yes: "yes for this session" approves the request read out and the exact same request again in that session
(pointe/scoped_yes.py, daemon._answer_permission and daemon._put_permission). The adversarial families are in
tests/test_approval_fuzz.py; these are the rules one by one, through the daemon's real approval path.

    uv run --locked --group test-tools pytest -q tests/test_scoped_yes.py
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT), str(Path(__file__).parent)]

import approvals  # noqa: E402
import guards  # noqa: E402
import scoped_yes  # noqa: E402
from test_approval_fuzz import Rig, heard_in_full  # noqa: E402
from test_orchestrator import add, d  # noqa: E402,F401  (d is the daemon fixture)


# ---------- the words ----------

@pytest.mark.parametrize("words", [
    "Yes for this session.", "yes for this session", "Yes, and the same for this session.", "Yes, same for this session.",
    "Yeah, for the rest of the session.", "Yes for the whole session!", "Okay, and the same for this session.",
    "Go ahead for this session.", "Approve, and the same for the rest of this session.", "Approved. Same again for this session.",
    "כן לכל הסשן", "כן, ואותו דבר לכל הסשן.", "כן לסשן הזה", "כן, לכל הסשן הזה.", "מאשר לכל הסשן", "יאללה, ואותו דבר לסשן הזה",
])
def test_a_scoped_yes(words):
    assert scoped_yes.scoped_answer(words)
    assert guards.permission_answer(words) != "allow"  # never a plain yes: the scope is decided only where it is read


@pytest.mark.parametrize("words", [
    "Yes for this session?", "for this session", "Yes for river lantern.", "Yes for this session, but not the logs.",
    "Yes, but don't do it for this session.", "No for this session.", "Mm-hm, for this session.", "Maybe for this session.",
    "Yes or no for this session?", "He said yes for this session.", "Tell it yes for this session.",
    "Yes for this session and run the linter.", "Yes, forget it, for this session.", "Okay, so for this session",
    "Is it yes for this session?", "Yes, wait, for this session.", "Approved. I'll approve the same again in this session.",
    "כן לכל הסשן?", "לא לכל הסשן", "הוא אמר כן לכל הסשן", "כן, בעצם לא, לכל הסשן", "אושר. ושוב לכל הסשן.",
    "Yes for this sessions", "yes for this session please run it",
])
def test_not_a_scoped_yes(words):
    assert not scoped_yes.scoped_answer(words)


def test_pointes_own_lines_are_never_a_yes_or_a_scoped_yes():
    lines = [scoped_yes.GRANTED, scoped_yes.GRANTED_HE, scoped_yes.AGAIN.format(name="shop", what="command"),
             scoped_yes.AGAIN_HE.format(name="shop"), scoped_yes.NEVER_ON, scoped_yes.NEVER_OFF, scoped_yes.NOTHING,
             scoped_yes.REVOKED.format(name="shop"), scoped_yes.ONCE.format(why=scoped_yes.WHY["setting"][0])]
    for line in lines:
        assert not scoped_yes.scoped_answer(line), line
        assert guards.permission_answer(line) != "allow", line


def test_each_line_pointe_says_ends_as_a_sentence():
    lines = [scoped_yes.GRANTED, scoped_yes.GRANTED_HE, scoped_yes.AGAIN.format(name="shop", what="command"),
             scoped_yes.AGAIN_HE.format(name="shop"), scoped_yes.NEVER_ON, scoped_yes.NEVER_OFF, scoped_yes.NOTHING,
             scoped_yes.NOTHING_HE, scoped_yes.REVOKED.format(name="shop"), scoped_yes.REVOKED_HE.format(name="shop"),
             *(scoped_yes.ONCE.format(why=en) for en, _ in scoped_yes.WHY.values()),
             *(scoped_yes.ONCE_HE.format(why=he) for _, he in scoped_yes.WHY.values())]
    for line in lines:
        assert line.endswith((".", "?", "!")), line


@pytest.mark.parametrize("words,want", [
    ("Stop approving that.", True), ("stop approving it", True), ("Okay, stop approving that one.", True),
    ("Stop approving that command please", True), ("תפסיק לאשר את זה", True), ("די לאשר את זה", True),
    ("stop approving the migrations", False), ("stop", False), ("Stop approving that and run the tests.", False),
])
def test_stop_approving_that(words, want):
    assert scoped_yes.revoke_intent(words) is want


@pytest.mark.parametrize("words,want", [
    ("Never approve for the whole session.", True), ("Turn off scoped yes", True), ("אף פעם לא לאשר לכל הסשן", True),
    ("Allow approving for the whole session.", False), ("Turn on the scoped yes, please.", False),
    ("מותר לאשר לכל הסשן", False), ("never approve the migrations", None), ("Yes for this session.", None),
])
def test_the_setting_by_voice(words, want):
    assert scoped_yes.setting_intent(words) is want


def test_the_setting_is_a_daemon_pref_and_off_by_default():
    import prefs

    assert prefs.SCHEMA[scoped_yes.PREF] == (False, bool)


# ---------- the daemon ----------

CMD = "rm -rf build"


@pytest.fixture
def r(d, monkeypatch):  # noqa: F811
    rig = Rig(d, monkeypatch)
    d.SCOPES.clear()
    monkeypatch.setattr(d.PREFS, "values", {})
    rig.fresh()
    return rig


def scoped(r, rid="r1", cmd=CMD, words="Yes for this session.") -> None:
    r.put(r.a, rid, cmd)
    heard_in_full(r, r.a)
    r.hear(words)
    r.play()


def test_a_scoped_yes_approves_the_request_and_the_exact_same_one_again(r):
    scoped(r)
    assert r.approved() == ["r1"]
    assert r.said[-1] == scoped_yes.GRANTED
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1", "r2"]
    assert r.a.permission_id is None
    assert r.said[-1] == "Approved again for bluebell: same command."
    r.put(r.a, "r3", CMD, description="Something else entirely")  # the agent's note is not what runs
    assert r.approved() == ["r1", "r2", "r3"]
    assert r.d.SCOPES.view(r.a)[0]["uses"] == 2


def test_the_approval_again_a_second_after_the_yes_is_a_turn_of_its_own(r, monkeypatch):
    """The 0.11.2 end-to-end run: the same request came about 1 s after "yes for this session", and the conversation
    showed one turn "Approved. I'll approve the same again in this session. Approved again for api: same command"."""
    from loguru import logger

    monkeypatch.setattr(r.d.time, "monotonic", r.clock, raising=False)  # the conversation's turn window, on the trial clock
    journal = []
    sink = logger.add(journal.append, format="{message}", filter=lambda m: m["message"].startswith("bot said"))
    try:
        r.put(r.a, "r1", CMD)
        heard_in_full(r, r.a)
        r.hear("Yes for this session.")
        r.wait(1.0)
        r.put(r.a, "r2", CMD)
        r.hear("Stop approving that.")
    finally:
        logger.remove(sink)
    again = "Approved again for bluebell: same command."
    assert r.approved() == ["r1", "r2"]
    said = [text.strip() for who, text in r.d.state.conversation if who == "assistant"]
    assert said[-3:-1] == [scoped_yes.GRANTED, again]
    assert r.said[-3:-1] == [scoped_yes.GRANTED, again]
    assert [line.strip() for line in journal[-2:]] == [f"bot said: {scoped_yes.GRANTED!r}", f"bot said: {again!r}"]


@pytest.mark.parametrize("second", ["rm -rf build ", "rm -rf build2", "rm -rf ./build", "rm -rf build && ls", "rm -r build",
                                    "rm -rf bui​ld", "RM -rf build"])
def test_anything_but_the_exact_request_is_asked(r, second):
    scoped(r)
    r.put(r.a, "r2", second)
    assert r.approved() == ["r1"]
    assert r.a.permission_id == "r2"


def test_another_tool_or_folder_with_the_same_input_is_asked(r):
    scoped(r)
    r.run(r.d._put_permission(r.a, "r2", "Bash", "x", json.dumps({"command": CMD}), run_in="/elsewhere"))
    assert r.approved() == ["r1"]
    r.put(r.a, "r3", CMD, tool="mcp__shell__run", tool_input={"command": CMD})
    assert r.approved() == ["r1"]


def test_another_session_is_asked(r):
    scoped(r)
    r.put(r.b, "r2", CMD)
    assert r.approved() == ["r1"]


def test_stop_approving_that_ends_it(r):
    scoped(r)
    r.hear("Stop approving that.")
    assert r.said[-1] == scoped_yes.REVOKED.format(name="bluebell")
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"] and r.a.permission_id == "r2"
    r.hear("Stop approving that.")
    assert r.said[-1] == scoped_yes.NOTHING


def test_stop_approving_that_never_answers_a_pending_request(r):
    scoped(r)
    r.put(r.a, "r2", "npm publish")
    heard_in_full(r, r.a)
    r.hear("Stop approving that.")
    assert r.a.permission_id == "r2" and [p for p in r.posts if p[2].get("request_id") == "r2"] == []


def test_stop_approving_that_never_stops_a_working_session_or_snoozes_anything(r, monkeypatch):
    scoped(r)
    stopped = []

    async def interrupt(session):
        stopped.append(session.name)
        return True

    harness = r.d.harnesses.of(r.a)
    monkeypatch.setattr(type(harness), "interrupts", "now")
    monkeypatch.setattr(type(harness), "interrupt", lambda self, s: interrupt(s))
    r.a.busy, r.a.last_delegation_at = True, r.clock.now
    r.d.state.blocked = ["something"]
    r.hear("Stop approving that.")
    assert stopped == [] and r.d.state.blocked == ["something"]
    assert r.said[-1] == scoped_yes.REVOKED.format(name="bluebell")


def test_a_tap_on_stop_ends_it(r):
    scoped(r)
    scope = r.d.SCOPES.view(r.a)[0]

    async def body():
        return {"session": r.a.name, "id": scope["id"]}

    from types import SimpleNamespace
    assert r.run(r.d.scoped_revoke(SimpleNamespace(json=body))) == {"ok": True}
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]


def test_it_ends_with_the_session(r):
    scoped(r)
    r.run(r.d._drop(r.a))
    again = add(r.d, "a", r.a.name, channel_url="http://127.0.0.1:1/a")  # the same id joins again
    r.put(again, "r2", CMD)
    assert r.approved() == ["r1"]


def test_it_ends_when_the_session_registers_again_without_leaving(r):
    scoped(r)
    again = add(r.d, "a", r.a.name, channel_url="http://127.0.0.1:1/a")  # a restart: the same id, a new session
    r.put(again, "r2", CMD)
    assert r.approved() == ["r1"]


def test_it_ends_with_the_call(r):
    scoped(r)
    r.d._call_ended()
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]


def test_it_ends_when_the_voice_lock_changes(r):
    scoped(r)
    r.lock = "approvals"
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]


def test_the_stricter_setting_approves_this_one_only(r):
    r.d.PREFS.values[scoped_yes.PREF] = True
    scoped(r)
    assert r.approved() == ["r1"]
    assert r.said[-1] == scoped_yes.ONCE.format(why=scoped_yes.WHY["setting"][0])
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]


def test_turning_the_setting_on_ends_every_scope(r):
    scoped(r)
    r.hear("Never approve for the whole session.")
    assert r.d.PREFS.get(scoped_yes.PREF) is True and r.said[-1] == scoped_yes.NEVER_ON
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]


def test_turning_it_back_on_by_voice_needs_the_owners_voice_with_the_lock_on(r):
    r.d.PREFS.values[scoped_yes.PREF] = True
    r.lock = "approvals"
    r.speaker = r.d.speaker.Verdict(0.3, 2.0, "mac", r.clock.now)
    r.hear("Allow approving for the whole session.")
    assert r.d.PREFS.get(scoped_yes.PREF) is True and r.said[-1] == scoped_yes.NOT_CHANGED
    r.speaker = r.d.speaker.Verdict(0.8, 2.0, "mac", r.clock.now)
    r.hear("Allow approving for the whole session.")
    assert r.d.PREFS.get(scoped_yes.PREF) is False and r.said[-1] == scoped_yes.NEVER_OFF


def test_a_yes_the_voice_lock_does_not_take_creates_no_scope(r):
    r.lock = "approvals"
    r.put(r.a, "r1", CMD)
    heard_in_full(r, r.a)
    r.speaker = r.d.speaker.Verdict(0.3, 2.0, "mac", r.clock.now)
    r.hear("Yes for this session.")
    assert r.approved() == [] and r.d.SCOPES.items == []


def test_a_yes_over_the_read_out_creates_no_scope(r):
    r.put(r.a, "r1", CMD)
    r.read(r.a)
    r.start_audio()
    r.wait(1.0)
    r.hear("Yes for this session.", began_ago=0.0, latency=0.3)
    assert r.approved() == [] and r.d.SCOPES.items == []


def test_a_typed_scoped_yes_does_nothing(r):
    r.put(r.a, "r1", CMD)
    heard_in_full(r, r.a)
    r.typed("Yes for this session.")
    assert r.approved() == [] and r.d.SCOPES.items == []


def test_a_request_with_no_read_out_takes_a_tap_and_no_scope(r):
    r.run(r.d._put_permission(r.a, "r1", "Bash", "x", '{"command": "rm -rf bu'))
    heard_in_full(r, r.a)
    r.hear("Yes for this session.")
    assert r.approved() == [] and r.d.SCOPES.items == []


def test_a_session_on_another_machine_is_approved_once(r, monkeypatch):
    answered = []

    async def deliver(session, request_id, verdict, how):
        answered.append((request_id, verdict))
        return True

    monkeypatch.setattr(r.d, "_deliver_remote", deliver)
    monkeypatch.setattr(r.d, "online", lambda s: True)
    r.a.machine = "kite"
    r.run(r.d._put_permission(r.a, "r1", "Bash", "x", json.dumps({"command": CMD}), node_readable="run: remove build"))
    heard_in_full(r, r.a)
    r.hear("Yes for this session.")
    r.play()
    assert answered == [("r1", "allow")]
    assert r.said[-1] == scoped_yes.ONCE.format(why=scoped_yes.WHY["machine"][0].format(machine="kite"))
    assert r.d.SCOPES.items == []


def test_the_status_says_when_a_scoped_yes_may_follow_the_request_that_waits(r, monkeypatch):
    """A screen says the words "yes for this session" on the card only where the Mac would take them: its own rule."""
    from test_orchestrator import client_for

    def flags() -> dict:
        (row,) = [x for x in client_for(r.d).get("/voice/status").json()["sessions"] if x["name"] == r.a.name]
        assert "working" in row and "waiting" in row  # the keys every screen reads are all still there
        return row
    assert "scope_allowed" not in flags(), "nothing waits: nothing to scope"
    r.put(r.a, "r1", CMD)
    assert flags()["scope_allowed"] is True and flags()["waiting"] is True
    monkeypatch.setattr(r.d.PREFS, "values", {scoped_yes.PREF: True})
    assert "scope_allowed" not in flags(), "Never approve for the whole session is on"
    monkeypatch.setattr(r.d.PREFS, "values", {})
    monkeypatch.setattr(r.d, "online", lambda s: True)
    r.a.machine = "kite"
    assert "scope_allowed" not in flags(), "another machine re-checks each answer"


def test_the_record_says_scoped_yes(r, monkeypatch):
    lines = []
    monkeypatch.setattr(r.d.logger, "info", lambda line, *a, **k: lines.append(line))
    scoped(r)
    r.put(r.a, "r2", CMD)
    records = [approvals.parse({"event": x, "at": "t"}) for x in lines if x.startswith(approvals.MARK)]
    assert [(x["request_id"], x["by"]) for x in records] == [("r1", "voice"), ("r2", "scoped")]
    assert records[1]["first"] == "r1"
    assert approvals.COPY["scoped"] == "by a scoped yes"


def test_the_card_shows_each_scope(r):
    scoped(r)
    r.put(r.a, "r2", CMD)
    view = r.d.SCOPES.view(r.a)
    assert [(v["request"], v["uses"]) for v in view] == [(r.a.permission_full, 1)]
    assert r.d.SCOPES.view(r.b) == []


def test_nothing_is_approved_again_with_approvals_in_the_terminal(r, monkeypatch):
    scoped(r)
    monkeypatch.setattr(r.d.vendors, "config", lambda: {"approvals": "terminal"})
    r.put(r.a, "r2", CMD)
    assert r.approved() == ["r1"]
