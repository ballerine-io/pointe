"""Memory by voice (pointe/memory.py, docs/features/memory.md): the two openers in English and Hebrew, the clean-signal
decision as one pure function, the spoken flow (kept, read back for a bound yes, a card, which one goes, undo, forget,
pause), the owner-turn list and the one-time announcement of a line confirmed on a screen (C3)."""

import pytest

from pointe import memory
from test_memory import TZ, WED, Prefs, texts


@pytest.fixture
def store(tmp_path):
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ)


def turn(text, **kw):
    return memory.Turn(text=text, **kw)


# ---------- the openers ----------

@pytest.mark.parametrize("said,section,words,scope", [
    ("remember that release notes go last", "standing", "release notes go last", None),
    ("Remember that I want failures first, then the rest.", "standing", "I want failures first, then the rest", None),
    ("Pointe, remember that release notes go last", "standing", "release notes go last", None),
    ("remember that my goal is to ship the v2 API by January", "goals", "to ship the v2 API by January", None),
    ("my focus today is the billing migration", "focus", "the billing migration", "today"),
    ("My focus this week is the v2 API", "focus", "the v2 API", "week"),
    ("תזכור שאני רוצה קודם את הכשלונות", "standing", "אני רוצה קודם את הכשלונות", None),
    ("תזכרי, שהדוחות באים בסוף", "standing", "הדוחות באים בסוף", None),
    ("תזכור שהמטרה שלי היא לשחרר את הגרסה בינואר", "goals", "לשחרר את הגרסה בינואר", None),
    ("הפוקוס שלי היום הוא המעבר של בילינג", "focus", "המעבר של בילינג", "today"),
    ("הפוקוס שלי השבוע זה ה-API החדש", "focus", "ה-API החדש", "week"),
])
def test_the_two_openers(said, section, words, scope):
    got = memory.parse_opener(said)
    assert got is not None, said
    assert (got.section, got.text, got.scope) == (section, words, scope)


@pytest.mark.parametrize("said", [
    "from now on give me failures first",
    "my goal is to ship the v2 API",
    "note about me: I work Sunday to Thursday",
    "I should remember that the build is slow",  # not at the start
    "my focus is drifting today",
    "remember that",
    "what do you remember?",
])
def test_other_words_keep_nothing(store, said):
    assert memory.parse_opener(said) is None
    assert store.on_turn(turn(said, voiceprint=True), now=WED) is None
    assert texts(store) == []


# ---------- the clean-signal decision ----------

@pytest.mark.parametrize("facts,decision", [
    (dict(voiceprint=True), "keep"),
    (dict(ptt="device"), "keep"),
    (dict(typed=True, screen=True), "keep"),
    (dict(ptt="shortcut"), "card"),  # C4: the shortcut route, a bearer token reaches it
    (dict(ptt="shortcut", echo_guard=True), "yes"),
    (dict(ptt="shortcut", voiceprint=True), "card"),  # a press from the shortcut is never proof
    (dict(ptt="device", over_mouth=True), "nothing"),  # C4: heard while the mouth spoke or in its tail: Pointe's own
    (dict(voiceprint=True, over_mouth=True, echo_guard=True), "nothing"),  # words, or an agent's: not even a card
    (dict(echo_guard=True, enrolled=True), "card"),  # the lock is enrolled and did not match: no read-back
    (dict(echo_guard=True), "yes"),  # no signal, an echo guard: a bound yes
    (dict(), "card"),  # no signal and no guard: a card
    (dict(typed=True), "card"),  # typed through the token (an agent's shell), not on a screen
    (dict(typed=True, echo_guard=True), "card"),  # a yes cannot follow typed words
    (dict(voiceprint=True, meeting=True), "nothing"),
    (dict(typed=True, screen=True, guest=True), "nothing"),
    (dict(source="session", voiceprint=True), "nothing"),  # a session's reply, read aloud while the owner spoke
    (dict(source="mcp", typed=True, screen=True), "nothing"),
])
def test_the_signal_function(facts, decision):
    assert memory.signal(turn("remember that release notes go last", **facts)) == decision


def test_a_turn_with_no_signal_has_signal_none_in_the_owner_list():
    assert memory.turn_signal(turn("x", voiceprint=True)) == "voiceprint"
    assert memory.turn_signal(turn("x", ptt="device")) == "ptt_device"
    assert memory.turn_signal(turn("x", typed=True, screen=True)) == "screen"
    assert memory.turn_signal(turn("x", ptt="shortcut")) == "none"
    assert memory.turn_signal(turn("x", voiceprint=True, over_mouth=True)) == "none"


# ---------- the spoken flow ----------

def test_a_clean_signal_keeps_at_once_and_says_undo(store):
    reply = store.on_turn(turn("remember that release notes go last", ptt="device"), now=WED)
    assert reply.consumed and reply.say == "Kept: release notes go last. Say undo to drop it."
    assert texts(store) == ["release notes go last"]
    assert store.why(store.loaded_lines(WED)[0].id)["how"] == "push-to-talk"
    undo = store.on_turn(turn("undo", ptt="device"), now=WED + 10)
    assert undo.consumed and texts(store, WED + 10) == []


def test_hebrew_is_answered_in_hebrew(store):
    reply = store.on_turn(turn("תזכור שהדוחות באים בסוף", voiceprint=True), now=WED)
    assert reply.say.startswith("שמרתי: הדוחות באים בסוף")


def test_with_an_echo_guard_a_bound_yes_keeps_it(store):
    asked = store.on_turn(turn("remember that release notes go last", echo_guard=True), now=WED)
    assert asked.readback and asked.say == "Keep this: release notes go last? Say yes to keep it."
    assert texts(store) == []
    kept = store.on_turn(turn("yes", echo_guard=True, yes="allow"), now=WED + 20)
    assert kept.consumed and texts(store, WED + 20) == ["release notes go last"]
    assert store.why(store.loaded_lines(WED + 20)[0].id)["how"] == "a spoken yes"


def test_a_yes_that_does_not_answer_the_read_back_keeps_nothing(store):
    store.on_turn(turn("remember that release notes go last", echo_guard=True), now=WED)
    assert store.on_turn(turn("yes", echo_guard=True, yes=None), now=WED + 5) is None
    assert texts(store, WED + 5) == []
    assert store.on_turn(turn("yes", echo_guard=True, yes="allow"), now=WED + 6) is None, "the read-back is spent"


def test_a_bound_yes_waits_60_seconds(store):
    store.on_turn(turn("remember that release notes go last", echo_guard=True), now=WED)
    assert store.on_turn(turn("yes", echo_guard=True, yes="allow"), now=WED + 61) is None
    assert texts(store, WED + 61) == []


def test_a_no_drops_the_read_back(store):
    store.on_turn(turn("remember that release notes go last", echo_guard=True), now=WED)
    reply = store.on_turn(turn("no", echo_guard=True, yes="deny"), now=WED + 3)
    assert reply.consumed and reply.say == "Not kept."
    assert texts(store, WED + 3) == []


def test_without_a_signal_or_a_guard_it_becomes_a_card(store):
    reply = store.on_turn(turn("remember that release notes go last"), now=WED)
    assert reply.say == "To confirm it, open Settings, then Memory, on Pointe's page. Or hold push-to-talk and say it again."
    assert texts(store) == []
    assert [p["text"] for p in store.view(WED)["waiting"]] == ["release notes go last"]
    assert store.view(WED)["waiting"][0]["from"] == "voice"


def test_in_a_meeting_nothing_is_kept_or_proposed_and_the_words_go_on(store):
    assert store.on_turn(turn("remember that release notes go last", voiceprint=True, meeting=True), now=WED) is None
    assert texts(store) == [] and store.view(WED)["waiting"] == []


def test_with_a_guest_on_the_call_nothing_is_kept(store):
    reply = store.on_turn(turn("remember that release notes go last", voiceprint=True, guest=True), now=WED)
    assert reply.consumed and "just you" in reply.say
    assert texts(store) == [] and store.view(WED)["waiting"] == []


def test_a_refusal_is_said(store):
    reply = store.on_turn(turn("remember that the docs live at https://example.test/docs", voiceprint=True), now=WED)
    assert reply.say == "I can't keep that: memory keeps no links."


def test_a_full_section_asks_which_one_goes_and_the_answer_decides(store):
    for n, what in enumerate(["billing", "docs", "shop"]):
        store.on_turn(turn(f"my focus today is the {what} work", voiceprint=True), now=WED + n)
    asked = store.on_turn(turn("my focus today is the search work", voiceprint=True), now=WED + 10)
    assert asked.say == "Focus is full. Which one goes? the billing work, or the docs work. Or say never mind."
    done = store.on_turn(turn("the docs work", voiceprint=True), now=WED + 15)
    assert done.consumed and "Kept: the search work" in done.say
    assert texts(store, WED + 15) == ["the billing work", "the shop work", "the search work"]


def test_never_mind_keeps_the_section_as_it_was(store):
    for n, what in enumerate(["billing", "docs", "shop"]):
        store.on_turn(turn(f"my focus today is the {what} work", voiceprint=True), now=WED + n)
    store.on_turn(turn("my focus today is the search work", voiceprint=True), now=WED + 10)
    assert store.on_turn(turn("never mind", voiceprint=True), now=WED + 12).say == "Nothing changed."
    assert len(texts(store, WED + 12)) == 3


def test_the_choice_needs_the_same_clean_signal(store):
    for n, what in enumerate(["billing", "docs", "shop"]):
        store.on_turn(turn(f"my focus today is the {what} work", voiceprint=True), now=WED + n)
    store.on_turn(turn("my focus today is the search work", voiceprint=True), now=WED + 10)
    assert store.on_turn(turn("the docs work", echo_guard=True), now=WED + 12) is None
    assert "the docs work" in texts(store, WED + 12)


def test_forget_by_voice_reads_back_the_line_it_removed(store):
    store.on_turn(turn("remember that I want failures first, then the rest", voiceprint=True), now=WED)
    reply = store.on_turn(turn("forget that I want failures first", echo_guard=True), now=WED + 60)
    assert reply.say == "Forgotten: I want failures first, then the rest."
    assert texts(store, WED + 60) == []


@pytest.mark.parametrize("said,named", [("forget that release notes go last", "release notes go last"),
                                         ("Pointe, forget that the docs go first.", "the docs go first"),
                                         ("תשכח שהדוחות באים בסוף", "הדוחות באים בסוף"),
                                         ("forget it", None), ("I forget that every time", None)])
def test_forget_words(said, named):
    assert memory.forget_words(said) == named


def test_forget_with_no_matching_line_is_left_to_the_rest_of_pointe(store):
    store.on_turn(turn("remember that release notes go last", voiceprint=True), now=WED)
    assert store.on_turn(turn("forget that session", voiceprint=True), now=WED + 60) is None
    assert texts(store, WED + 60) == ["release notes go last"]


def test_pause_by_voice_and_resume_needs_a_clean_signal(store):
    store.on_turn(turn("remember that release notes go last", voiceprint=True), now=WED)
    assert store.on_turn(turn("don't use my memory on this call"), now=WED + 1).say == "Memory paused."
    assert store.loaded_lines(WED + 1) == []
    assert store.on_turn(turn("use my memory again", echo_guard=True), now=WED + 2).say.startswith("Memory stays paused")
    assert store.loaded_lines(WED + 2) == []
    assert store.on_turn(turn("use my memory again", voiceprint=True), now=WED + 3).say == "Memory is on again."
    assert texts(store, WED + 3) == ["release notes go last"]
    assert store.on_turn(turn("remember that the docs go first", voiceprint=True), now=WED + 4).kept


def test_a_pause_by_voice_ends_with_the_call(store):
    store.on_turn(turn("remember that release notes go last", voiceprint=True), now=WED)
    store.on_turn(turn("don't use my memory on this call"), now=WED + 1)
    assert store.view(WED + 1)["paused"] == "call"
    store.call_started()
    assert texts(store, WED + 2) == ["release notes go last"]


def test_a_new_call_answers_nothing_said_on_the_last_one(store):
    store.on_turn(turn("remember that release notes go last", echo_guard=True), now=WED)
    store.call_started()
    assert store.on_turn(turn("yes", echo_guard=True, yes="allow"), now=WED + 5) is None
    assert texts(store, WED + 5) == []


def test_while_paused_nothing_is_kept(store):
    store.pause(now=WED)
    reply = store.on_turn(turn("remember that release notes go last", voiceprint=True), now=WED)
    assert reply.say == "Memory is paused, so I did not keep that."
    assert store.view(WED)["waiting"] == []


def test_with_memory_off_the_words_are_answered_and_nothing_is_kept(tmp_path):
    off = memory.Memory(tmp_path, prefs=lambda: Prefs(**{"memory.on": False}), tz=TZ)
    reply = off.on_turn(turn("remember that release notes go last", voiceprint=True), now=WED)
    assert reply.say == "Memory is off, so I did not keep that."
    assert off.view(WED)["lines"] == []


# ---------- C3: a line confirmed on a screen is said once by voice ----------

def test_a_line_confirmed_on_a_screen_is_returned_exactly_once(store):
    store.add("release notes go last", "standing", how="typed", where="page", now=WED)
    pid = store.propose("failures first, then the rest", "standing", by="cli", now=WED).proposal["id"]
    store.confirm(pid, store.codes()[pid], where="mac", now=WED + 5)
    store.add("the docs go first", "standing", how="voiceprint", now=WED)
    once = store.unannounced()
    assert [(line.text, line.where) for line in once] == [("release notes go last", "page"),
                                                          ("failures first, then the rest", "mac")]
    assert store.unannounced() == []
    store.mark_announced([line.id for line in once], now=WED + 6)
    assert memory.Memory(store.folder, prefs=lambda: Prefs(), tz=TZ).unannounced() == [], "once said, across a restart"


def test_the_announcement_words_and_a_bare_forget_after_them(store):
    store.add("release notes go last", "standing", how="typed", where="page", now=WED)
    assert memory.announcement(store.unannounced(), TZ) == (
        "One line was confirmed on the page at 10:00: release notes go last. Say forget to drop it.")
    store.add("the docs go first", "standing", how="typed", where="mac", now=WED)
    store.add("failures first, then the rest", "standing", how="typed", where="page", now=WED)
    said = store.announce(turn("hi", voiceprint=True), now=WED + 100).say
    assert said == ("2 lines were confirmed on a screen: the docs go first; failures first, then the rest. "
                    "Say forget to drop them.")
    assert store.announce(turn("hi", voiceprint=True), now=WED + 101) is None
    reply = store.on_turn(turn("forget", echo_guard=True), now=WED + 130)
    assert reply.say == "Forgotten: the docs go first; failures first, then the rest."
    assert texts(store, WED + 130) == ["release notes go last"]


def test_a_bare_forget_long_after_the_announcement_does_nothing(store):
    store.add("the docs go first", "standing", how="typed", where="mac", now=WED)
    store.announce(turn("hi", ptt="device"), now=WED)
    assert store.on_turn(turn("forget", echo_guard=True), now=WED + 61) is None
    assert texts(store, WED + 61) == ["the docs go first"]


def test_the_module_level_unannounced_reads_the_store(store):
    memory.STORE = store
    try:
        store.add("release notes go last", "standing", how="typed", where="page", now=WED)
        assert [line.text for line in memory.unannounced()] == ["release notes go last"]
        assert memory.unannounced() == []
    finally:
        memory.STORE = None


# ---------- the owner-turn list (frozen interface) ----------

def test_owner_turns_lists_each_turn_with_how_and_its_signal():
    memory.record_turn("call-1", turn("tell billing to run the tests", voiceprint=True, echo_guard=True), at=WED)
    memory.record_turn("call-1", turn("remember that release notes go last", typed=True, screen=True), at=WED + 5)
    memory.record_turn("call-1", turn("hello", ptt="shortcut"), at=WED + 9)
    memory.record_turn("call-2", turn("other call"), at=WED + 9)
    got = memory.owner_turns("call-1")
    assert [(t["text"], t["how"], t["signal"], t["echo_judged"], t["speaker"]) for t in got] == [
        ("tell billing to run the tests", "heard", "voiceprint", True, "owner"),
        ("remember that release notes go last", "typed", "screen", False, "owner"),
        ("hello", "heard", "none", False, "owner")]
    assert [t["at"] for t in got] == [WED, WED + 5, WED + 9]
    assert len({t["id"] for t in got}) == 3
    assert memory.owner_turns("no-such-call") == []
    got[0]["text"] = "changed"
    assert memory.owner_turns("call-1")[0]["text"] == "tell billing to run the tests", "a copy, never the list"


def test_a_meeting_turn_never_comes_back_with_its_words():
    memory.record_turn("call-m", turn("the budget for Dana's team is 40k", meeting=True), at=WED)
    memory.record_turn("call-m", turn("back to billing", ptt="device"), at=WED + 5)
    got = memory.owner_turns("call-m")
    assert got[0]["meeting"] is True and got[0]["text"] == "" and got[0]["signal"] == "none"
    assert "40k" not in str(got), "no word of a meeting turn is kept"
    assert got[1]["meeting"] is False and got[1]["text"] == "back to billing"


def test_pointes_own_words_are_marked_in_the_owner_turns():
    memory.record_turn("call-o", turn("remember that release notes go last", ptt="device", over_mouth=True,
                                      own_words=True), at=WED)
    memory.record_turn("call-o", turn("hello", ptt="device"), at=WED + 5)
    assert [t["own_words"] for t in memory.owner_turns("call-o")] == [True, False]


def test_a_reader_may_name_the_call_by_its_record_path(tmp_path):
    """Continuity reads owner_turns(call=<the call record's path>); the daemon records by the record's name."""
    memory.record_turn("2026-12-09-1000", turn("billing goes first", ptt="device"), at=WED)
    assert [t["text"] for t in memory.owner_turns(tmp_path / "calls" / "2026-12-09-1000.jsonl")] == ["billing goes first"]
    assert [t["text"] for t in memory.owner_turns(str(tmp_path / "2026-12-09-1000.jsonl"))] == ["billing goes first"]


def test_a_guest_turn_is_marked_and_the_list_keeps_recent_calls_only():
    memory.record_turn("call-g", turn("hi there", guest=True), at=WED)
    assert memory.owner_turns("call-g")[0]["speaker"] == "guest"
    for n in range(memory.CALLS_KEPT + 1):
        memory.record_turn(f"old-{n}", turn("x"), at=WED)
    assert memory.owner_turns("old-0") == []


@pytest.mark.parametrize("ears", [{}, {"echo_guard": True}])
def test_a_kept_line_said_again_proposes_no_duplicate(store, ears):
    """On open mic it asked to be confirmed, and a second copy waited on the screen."""
    store.on_turn(turn("remember that I prefer short answers", voiceprint=True), now=WED)
    reply = store.on_turn(turn("Remember that I prefer short answers.", **ears), now=WED + 60)
    assert reply.consumed and reply.say == "That is already there: I prefer short answers."
    assert store.view(WED + 60)["waiting"] == [] and texts(store, WED + 60) == ["I prefer short answers"]


def test_a_line_that_waits_said_again_waits_once(store):
    for n in range(3):
        assert "Settings, then Memory" in store.on_turn(turn("remember that release notes go last"), now=WED + n).say
    assert [p["text"] for p in store.view(WED + 3)["waiting"]] == ["release notes go last"]


def test_a_line_like_a_kept_one_still_waits_for_the_screen(store):
    """A change to a kept line is not a copy of it: without proof of who spoke, it waits."""
    store.on_turn(turn("remember that I prefer short answers in the morning", voiceprint=True), now=WED)
    store.on_turn(turn("remember that I prefer short answers in the evening", echo_guard=True), now=WED + 60)
    assert [p["text"] for p in store.view(WED + 60)["waiting"]] == ["I prefer short answers in the evening"]


def test_a_focus_kept_for_today_can_still_be_asked_for_the_week(store):
    store.on_turn(turn("my focus today is the billing work", voiceprint=True), now=WED)
    store.on_turn(turn("my focus this week is the billing work"), now=WED + 60)
    assert [p["scope"] for p in store.view(WED + 60)["waiting"]] == ["week"]


def test_a_programs_copy_never_takes_the_place_of_the_voices(store):
    store.propose("release notes go last", by="cli", now=WED)
    store.on_turn(turn("remember that release notes go last"), now=WED + 1)
    assert [p["from"] for p in store.view(WED + 1)["waiting"]] == ["cli", "voice"]
