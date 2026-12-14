"""Every conversation turn carries `about`, the ids of the sessions it is about, set by code as it is recorded: a user
turn, where it was sent, else in One session the pinned session, else the sessions its words name; Pointe's update, the
sessions of what it reports; Pointe's answer, its question's. The status's live tail carries `about` and `at` on every
turn (an empty list when untagged), and the call record keeps `about` and a send's `to_ids`."""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import Params, add, client_for, d, fake_conn, open_gates, record_dispatch  # noqa: E402,F401


@pytest.fixture
def three(d, monkeypatch):
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_refresh_brief_soon", lambda s: asyncio.sleep(0))
    for sid, name in (("b", "billing"), ("s", "shop"), ("k", "docs")):
        add(d, sid, name)
    d.REGISTRY.set_active("b")
    d.state.conversation.clear()
    d.HISTORY._turns.clear()
    d.state.answering = None
    d.state.call_break = True
    yield d


def talk(d) -> list[dict]:
    return client_for(d).get("/voice/status").json()["talk"]


def last(d, who: str) -> dict:
    return next(t for t in reversed(talk(d)) if t["who"] == who)


def test_every_turn_carries_about_and_at(three):
    d = three
    d._remember("user", "good morning")
    d._remember("assistant", "Morning.")
    for t in talk(d):
        assert t["about"] == [] and isinstance(t["at"], float)


def test_a_user_turn_is_about_where_it_was_sent(three, monkeypatch):
    d = three
    record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "tell shop to run the tests")
    d._remember("user", "tell shop to run the tests")
    asyncio.run(d.send_to_claude_code(Params(message="Run the tests.")))
    assert last(d, "user")["about"] == ["s"]


def test_a_user_turn_in_one_session_is_about_the_pinned_session(three):
    d = three
    d.REGISTRY.mode = "session"
    d._remember("user", "how is it going")
    assert last(d, "user")["about"] == ["b"]


def test_a_user_turn_with_no_send_is_about_the_sessions_its_words_name(three):
    d = three
    d._remember("user", "what did docs and shop say")
    assert sorted(last(d, "user")["about"]) == ["k", "s"]


def test_an_answer_is_about_its_question(three):
    d = three
    d._remember("user", "what did docs say")
    d._remember("assistant", "It finished the changelog.")
    assert last(d, "assistant")["about"] == ["k"]


def test_pointes_update_is_about_the_session_it_reports(three):
    d = three
    text = d._about("[shop finished its turn, not the active session] Say one short line:\nAll green.", "shop", "report",
                    "All green.")
    d._speaking_about([text])
    d._remember("assistant", "Shop is all green.")
    turn = last(d, "assistant")
    assert turn["about"] == ["s"] and not turn.get("several")


def test_one_line_made_of_several_updates_is_marked_several(three):
    d = three
    a = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    b = d._about("[docs finished its turn] Say one line:\nDone.", "docs", "report", "Done.")
    d._speaking_about([a, b])
    d._remember("assistant", "Two updates: shop is green and docs is done.")
    turn = last(d, "assistant")
    assert sorted(turn["about"]) == ["k", "s"] and turn["several"] is True


def test_a_mode_line_is_about_nothing(three):
    d = three
    d._remember("user", "all sessions")
    d._remember("assistant", "Back to all sessions.")
    assert last(d, "assistant")["about"] == []


def test_ids_survive_a_rename(three):
    d = three
    d._remember("user", "what did shop say")
    d.REGISTRY.rename("s", "checkout")
    assert last(d, "user")["about"] == ["s"]


def test_a_meetings_words_leave_no_tag_for_history(three):
    d = three
    d.state.meeting = object()
    try:
        d._remember("user", "the room said something about shop")
    finally:
        d.state.meeting = None
    assert d.HISTORY.all()[-1].meeting is True


def test_typed_words_are_marked_typed(three):
    d = three
    token = d.TYPED_TURN.set([])
    try:
        d._remember("user", "run the docs build")
    finally:
        d.TYPED_TURN.reset(token)
    assert d.HISTORY.all()[-1].via == "typed"


def test_the_memory_keeps_two_hundred_tagged_turns(three):
    d = three
    for i in range(230):
        d.state.call_break = True
        d._remember("user" if i % 2 == 0 else "assistant", f"line {i}")
    assert len(d.HISTORY.all()) == 200 and len(talk(d)) <= 12


# ---------- the call record ----------

def test_the_call_record_keeps_about_and_the_ids_a_send_went_to(three, monkeypatch, tmp_path):
    d = three
    d.CALL_RECORD.folder = tmp_path / "calls"
    d.CALL_RECORD.start()
    record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "tell shop to run the tests")
    d._remember("user", "tell shop to run the tests")
    asyncio.run(d.send_to_claude_code(Params(message="Run the tests.")))
    lines = [json.loads(x) for x in d.CALL_RECORD.path.read_text().splitlines()]
    send = next(x for x in lines if x["kind"] == "send")
    assert send["to"] == ["shop"] and send["to_ids"] == ["s"]
    d._remember("assistant", "Sent to shop.")
    lines = [json.loads(x) for x in d.CALL_RECORD.path.read_text().splitlines()]
    said = [x for x in lines if x["kind"] == "pointe"][-1]
    assert said["about"] == ["s"]
    d.CALL_RECORD.end()


def test_a_status_from_an_old_daemon_shape_still_holds(three):
    """The keys a 0.12 or 0.13 app reads from a talk turn keep their names and types."""
    d = three
    d._remember("user", "hello")
    t = talk(d)[-1]
    assert isinstance(t["id"], int) and t["who"] == "user" and t["text"] == "hello" and isinstance(t["typed"], bool)


def test_an_update_the_user_spoke_over_does_not_tag_the_answer(three):
    d = three
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    d._remember("user", "what did docs say")
    d._remember("assistant", "Docs finished the changelog.")
    assert last(d, "assistant")["about"] == ["k"]


def test_an_update_handed_over_long_ago_tags_nothing(three, monkeypatch):
    d = three
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    d.state.answering = (d.state.answering[0], time.time() - d.ANSWERING_SECS - 1, False)
    d._remember("assistant", "Anything else?")
    assert last(d, "assistant")["about"] == []


def test_a_turn_sent_where_its_words_did_not_say_is_about_where_it_went(three, monkeypatch):
    d = three
    record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "run the tests")
    d.state.thread = ("s", time.time())

    async def nobody(*_a, **_k):
        return None
    monkeypatch.setattr(d, "_classify_target", nobody)
    d._remember("user", "run the tests")
    asyncio.run(d.send_to_claude_code(Params(message="Run the tests.")))
    assert last(d, "user")["about"] == ["s"]


def test_two_updates_said_as_one_line_are_tagged_from_the_queue(three, monkeypatch):
    from test_session_scope import Voice

    d = three
    monkeypatch.setenv("POINTE_FLEET", "off")  # the fleet rules say one update at a time; off, two go as one line
    conn = fake_conn()
    voice = Voice(d)
    conn.injector = voice.injector
    d.state.conn, d.state.front = conn, None
    try:
        async def run():
            voice.injector._bot_speaking = True
            for name, sid in (("shop", "s"), ("docs", "k")):
                item = d.arbiter.Speech(d._about(f"[{name} finished its turn, not the active session] Say one short "
                                                 f"line, starting with its name:\nDone.", name, "report", "Done."), "report")
                await voice.injector.inject(item, True)
            voice.injector._bot_speaking = False
            await voice.injector._deliver_if_free()
        asyncio.run(run())
        d._remember("assistant", "Two updates: shop and docs are done.")
        turn = last(d, "assistant")
        assert sorted(turn["about"]) == ["k", "s"] and turn["several"] is True
    finally:
        d.state.conn = None


# ---------- review round 1 ----------

def test_an_update_said_right_after_an_answer_is_a_turn_of_its_own(three):
    d = three
    d._remember("user", "what did docs say")
    d._remember("assistant", "It finished the changelog. ")
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    d._remember("assistant", "Shop is all green.")  # within the 4 s that would join it to the answer
    turns = talk(d)
    assert turns[-2]["about"] == ["k"] and turns[-1]["about"] == ["s"]
    d._remember("assistant", " Back to all sessions.")
    assert talk(d)[-1]["about"] == ["s"]  # the same reply's next words join it


def test_a_fixed_line_after_an_update_handed_over_is_not_its_reply(three, monkeypatch):
    d = three
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    d.state.conn = fake_conn()
    try:
        asyncio.run(d._say_exactly("Back to all sessions.", "test"))
    finally:
        d.state.conn = None
    d.state.call_break = True
    d._remember("assistant", "Back to all sessions.")
    assert last(d, "assistant")["about"] == []


def test_a_send_that_answers_no_words_of_the_user_tags_no_turn(three):
    d = three
    d._remember("user", "what did docs say")
    d._record("Set up the repo.", ["shop"], "the first prompt of a session started here")
    assert last(d, "user")["about"] == ["k"]


def test_a_meetings_action_items_read_back_leave_no_history(three):
    d = three
    d.CALL_RECORD.room("Action items: shop ships the fix.")
    d.state.call_break = True
    d._remember("assistant", "Action items: shop ships the fix.")
    assert d.HISTORY.all()[-1].meeting is True


def test_pointes_answer_in_one_session_is_about_the_pinned_session(three):
    d = three
    d.REGISTRY.mode = "session"
    d._remember("user", "anything new")
    d._remember("assistant", "Nothing new.")
    assert last(d, "assistant")["about"] == ["b"]


# ---------- review round 2 ----------

def test_a_side_chats_bottom_line_is_about_its_two_sessions_and_kept_out_of_history(three, monkeypatch):
    d = three
    ended = d.sidechat_api.sidechat.Chat("c1", "s", "k", {"s": "shop", "k": "docs"}, {"s": "shop", "k": "docs"}, "the header",
                                         state="ended", why="done")
    monkeypatch.setattr(d.SIDE.store, "items", [ended])
    d.state.conn = fake_conn()
    try:
        asyncio.run(d._side_update("They agreed on the header.", "[side chat ended] ..."))
    finally:
        d.state.conn = None
    d.state.call_break = True
    d._remember("assistant", "They agreed on the header.")
    turn = last(d, "assistant")
    assert sorted(turn["about"]) == ["k", "s"]
    assert d.HISTORY.all()[-1].via == "side_chat"
    assert not d.history_rules.from_turns(d.HISTORY.all(), d.HISTORY.about)


def test_fixed_words_said_after_an_update_handed_over_are_not_its_reply(three):
    d = three
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    token = d.SAID_EXACT.set(True)  # a line the daemon says word for word (_speak_exact)
    try:
        d.state.call_break = True
        d._remember("assistant", "Approved.")
    finally:
        d.SAID_EXACT.reset(token)
    assert last(d, "assistant")["about"] == []
    d._remember("assistant", " Shop is all green.")  # the update's reply comes after it
    d.state.call_break = True
    assert d.state.answering is not None or last(d, "assistant")["about"] in ([], ["s"])


def test_say_fixed_drops_the_update_handed_over(three):
    d = three
    text = d._about("[shop finished its turn] Say one line:\nAll green.", "shop", "report", "All green.")
    d._speaking_about([text])
    d.state.conn = fake_conn()
    try:
        asyncio.run(d._say_fixed("Denied."))
    finally:
        d.state.conn = None
    assert d.state.answering is None
