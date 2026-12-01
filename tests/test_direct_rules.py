"""The rules of a direct conversation (pointe/direct.py), with no daemon: what Pointe catches itself, which part of a
reply is said, and the reply ledger that makes "no sentence twice" a property of the data."""

import random
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import direct  # noqa: E402
from direct import CUT, HEARD, SHOWN, SPEAKING, WAITING, Ledger, split  # noqa: E402


# ---------- local commands ----------

@pytest.mark.parametrize("said,kind", [
    ("back", "back"), ("Go back.", "back"), ("okay, go back", "back"), ("orchestrator mode", "back"),
    ("חזור", "back"), ("תחזור לפוינט", "back"), ("תחזרי", "back"),
    ("stop", "stop"), ("Stop!", "stop"), ("quiet", "stop"), ("עצרי", "stop"), ("די", "stop"), ("stop it please", "stop"),
    ("again", "again"), ("Say that again.", "again"), ("שוב", "again"), ("one more time", "again"),
    ("go on", "go_on"), ("continue", "go_on"), ("תמשיכי", "go_on"), ("Keep going.", "go_on"),
])
def test_a_whole_short_utterance_is_caught(said, kind):
    assert direct.command(said) == direct.Command(kind)


@pytest.mark.parametrize("said", [
    "go back to the second option", "stop the deployment at five", "again, what about Friday?",
    "continue with the booking for two", "back in March we agreed on this", "is that enough for the whole team?",
    "quiet hours start at ten", "say that again but shorter and in Hebrew for my mother please",
    "תחזור אליי מחר עם תשובה", "די טוב, תמשיכי עם ההזמנה של יום שישי", "שוב אותו דבר כמו אתמול",
    "yes", "no", "okay", "what is on my calendar tomorrow?", "",
])
def test_the_same_words_inside_a_sentence_go_to_the_agent(said):
    assert direct.command(said) is None


def test_pointe_by_name_takes_one_turn_and_keeps_the_rest_of_the_words():
    assert direct.command("Pointe, what needs me?") == direct.Command("pointe", "what needs me?")
    assert direct.command("hey pointe what time is it") == direct.Command("pointe", "what time is it")
    assert direct.command("פוינט, מה מחכה לי?") == direct.Command("pointe", "מה מחכה לי?")
    assert direct.command("the pointe of this is unclear") is None
    assert direct.command("Pointe") is None, "the name alone is the microphone's business, not a command"


def test_passing_a_reply_on_is_pointes_job_with_its_read_back():
    assert direct.command("send that to luke").kind == "relay"
    assert direct.command("give her answer to luke please").kind == "relay"
    assert direct.command("תעביר את זה ללוק").kind == "relay"
    assert direct.command("send that to the printer queue yourself") is not None  # still Pointe's: it reads back first
    assert direct.command("send an email to luke about friday") is None


def test_every_fixed_line_exists_in_both_languages_and_names_only_the_agent():
    for key in ("entered", "entered_first", "back", "stopped", "not_stopped", "on_screen", "still_working",
                "nothing_again", "nothing_more", "more_on_screen"):
        for he in (False, True):
            said = direct.line(key, "Mika" if not he else "מיקה", "she", he)
            assert said and "—" not in said and direct.hebrew(said) == he, (key, he, said)
    assert direct.line("still_working", "מיקה", "she", True) == "מיקה עדיין עובדת."
    assert direct.line("still_working", "לוק", "he", True) == "לוק עדיין עובד."
    assert direct.line("not_stopped", "Mika", "she") == "I could not stop her. I will not read the answer."


# ---------- the said part and the shown part ----------

def test_a_short_reply_is_said_whole_and_nothing_is_left_for_the_screen():
    parts = split("Friday is clear. Saturday has one call.", 30, 2)
    assert parts.spoken == ["Friday is clear.", "Saturday has one call."] and parts.screen == "" and parts.how == "fit"


def test_her_own_spoken_block_wins_and_the_rest_is_shown():
    text = "Here is the table.\n[[tts:text]]Two flights fit. The early one is cheaper.[[/tts:text]]\n| a | b |\n|---|---|"
    parts = split(text, 30, 2)
    assert parts.how == "tts" and parts.spoken == ["Two flights fit.", "The early one is cheaper."]
    assert "| a | b |" in parts.screen and "[[tts" not in parts.screen and "Two flights" not in parts.screen


def test_what_stands_before_the_rule_line_is_said_and_what_follows_is_shown():
    parts = split("Two flights fit.\n\n---\n\n1. LY315 07:10\n2. BA164 16:40", 30, 2)
    assert parts.how == "rule" and parts.spoken == ["Two flights fit."] and parts.screen.startswith("1. LY315")


def test_a_long_reply_is_said_up_to_her_length_and_the_rest_is_shown_with_no_model():
    text = " ".join(f"Sentence number {i} has exactly seven words here." for i in range(1, 9))
    parts = split(text, 30, 2)
    assert parts.how == "fit" and len(parts.spoken) == 2 and parts.spoken[0].startswith("Sentence number 1")
    assert parts.screen.startswith("Sentence number 3") and "Sentence number 8" in parts.screen


def test_reading_stops_at_a_sentence_that_cannot_be_read():
    clean = lambda s: None if "http" in s or "```" in s else s  # noqa: E731
    parts = split("The page is up. See https://example.com/x for it. And more.", 60, 4, clean)
    assert parts.spoken == ["The page is up."] and "example.com" in parts.screen and "And more." in parts.screen


def test_a_reply_with_nothing_to_read_is_only_shown():
    parts = split("```\nls -la\n```", 30, 2, lambda s: None)
    assert parts.how == "screen" and parts.spoken == [] and "ls -la" in parts.screen


def test_while_it_arrives_the_last_sentence_is_held_back():
    assert split("Friday is clear. Saturd", 30, 2, final=False).spoken == ["Friday is clear."]
    assert split("Friday is", 30, 2, final=False).spoken == []
    assert split("Friday is clear. Saturday has one call.", 30, 2, final=False).spoken == ["Friday is clear."]
    assert split("Friday is clear. Saturday has one call.", 30, 2, final=True).spoken == ["Friday is clear.",
                                                                                          "Saturday has one call."]


def test_a_longer_text_of_the_same_reply_only_adds_sentences():
    text = "One is here. Two is here. Three is here. Four is here.\n\n---\n\nscreen only"
    seen: list[str] = []
    for end in range(1, len(text) + 1):
        spoken = split(text[:end], 30, 4, final=end == len(text)).spoken
        assert spoken[:len(seen)] == seen, (end, seen, spoken)
        seen = spoken
    assert seen == ["One is here.", "Two is here.", "Three is here.", "Four is here."]


def test_hebrew_is_split_and_counted_like_any_other_text():
    parts = split("יום שישי פנוי. בשבת יש שיחה אחת. " + "ועוד משפט ארוך מאוד. " * 20, 30, 2)
    assert parts.spoken == ["יום שישי פנוי.", "בשבת יש שיחה אחת."] and "ועוד משפט" in parts.screen


# ---------- the ledger ----------

def _reply(ledger, text, rid="r1", final=True, limit=(30, 4)):
    return ledger.sync(rid, "mika", text, split(text, *limit, final=final), final=final)


def test_one_record_per_reply_however_many_times_it_is_seen():
    ledger = Ledger()
    first = _reply(ledger, "Friday is clear.")
    again = _reply(ledger, "Friday is clear.")
    assert first is again and len(ledger.records) == 1


def test_a_sentence_goes_to_the_mouth_once_whoever_asks():
    ledger = Ledger()
    _reply(ledger, "Friday is clear. Saturday has one call.")
    assert ledger.take("r1") == ["Friday is clear.", "Saturday has one call."]
    assert ledger.take("r1") == [], "a second speaker of the same reply gets nothing"
    _reply(ledger, "Friday is clear. Saturday has one call.")  # the final arrives again (the record's follower)
    assert ledger.take("r1") == [] and ledger.said_twice() == []


def test_only_the_mouth_marks_a_sentence_heard():
    ledger = Ledger()
    record = _reply(ledger, "Friday is clear. Saturday has one call.")
    ledger.take("r1")
    assert [s.state for s in record.sentences] == [SPEAKING, SPEAKING]
    ledger.mouth_said("Friday is")
    assert record.sentences[0].state == SPEAKING
    ledger.mouth_said("clear.")
    assert [s.state for s in record.sentences] == [HEARD, SPEAKING]
    ledger.mouth_said("It is on your screen.")  # a line of Pointe's own between her sentences: not hers
    assert record.sentences[1].state == SPEAKING
    ledger.mouth_stopped()  # the first sentence's utterance ended: the second still plays
    assert [s.state for s in record.sentences] == [HEARD, SPEAKING] and record.state() == "speaking"
    ledger.mouth_stopped()
    assert [s.state for s in record.sentences] == [HEARD, HEARD] and record.state() == "heard"


def test_each_sentence_ends_with_its_own_stop_so_a_cut_later_leaves_the_rest_to_go_on():
    """e2e-0120 live: each sentence is its own utterance, and the mouth goes quiet after each one. One stop marked every
    sentence it held heard, so after the first sentence of a reply the rest were "heard" while they still played: a
    cut found nothing unheard and "go on" said nothing. A mouth that reports no words (Hebrew had none) is the case."""
    ledger = Ledger()
    record = _reply(ledger, "One is here. Two is here. Three is here.")
    assert ledger.take("r1") == ["One is here.", "Two is here.", "Three is here."]
    ledger.mouth_stopped()
    assert [s.state for s in record.sentences] == [HEARD, SPEAKING, SPEAKING]
    ledger.mouth_stopped(interrupted=True)
    assert [s.state for s in record.sentences] == [HEARD, CUT, CUT]
    assert ledger.go_on("r1") == ["Two is here.", "Three is here."]
    ledger.mouth_stopped()
    ledger.mouth_stopped()
    assert record.state() == "heard" and ledger.playing is None and ledger.said_twice() == []


def test_a_reply_cut_by_the_owners_words_is_not_said_again_on_its_own():
    ledger = Ledger()
    record = _reply(ledger, "One is here. Two is here. Three is here.")
    ledger.take("r1")
    ledger.mouth_said("One is here.")
    ledger.mouth_stopped(interrupted=True)
    assert [s.state for s in record.sentences] == [HEARD, CUT, CUT] and record.state() == "cut"
    assert ledger.take("r1") == [], "what was cut stays on the screen until the owner says go on"
    assert ledger.go_on("r1") == ["Two is here.", "Three is here."], "from the first sentence not heard"
    ledger.mouth_stopped()
    ledger.mouth_stopped()  # one stop for each sentence's utterance
    assert record.state() == "heard" and ledger.go_on("r1") == [] and ledger.said_twice() == []


def test_again_is_the_one_way_a_heard_sentence_is_said_twice():
    ledger = Ledger()
    _reply(ledger, "Friday is clear. Saturday has one call.")
    ledger.take("r1")
    ledger.mouth_stopped()
    assert ledger.again("r1") == ["Friday is clear.", "Saturday has one call."]
    ledger.mouth_stopped()
    assert ledger.said_twice() == [] and ledger.get("r1").replays == 1


def test_a_mouth_that_reports_no_words_is_cut_by_how_far_it_got():
    ledger = Ledger()
    record = _reply(ledger, "One is here. Two is here. Three is here.")
    ledger.take("r1")
    ledger.mouth_stopped(interrupted=True, heard_chars=14)
    assert [s.state for s in record.sentences] == [HEARD, CUT, CUT]


def test_a_reply_that_arrives_in_pieces_says_each_sentence_once_and_a_correction_never_resays_one():
    ledger = Ledger()
    said = []
    for text, final in [("Friday is cl", False), ("Friday is clear. Satur", False),
                        ("Friday is clear. Saturday has one call. Sun", False),
                        ("", False),  # the framework clears its preview before the final text
                        ("Friday is open. Saturday has one call. Sunday is free.", True)]:
        if not text and not final:
            continue
        _reply(ledger, text, final=final)
        said += ledger.take("r1")
    assert said == ["Friday is clear.", "Saturday has one call.", "Sunday is free."]
    record = ledger.get("r1")
    assert record.text.startswith("Friday is open."), "the screen shows the final text"
    assert ledger.said_twice() == []


def test_a_late_piece_after_the_final_changes_nothing():
    ledger = Ledger()
    _reply(ledger, "Friday is clear.", final=True)
    ledger.take("r1")
    _reply(ledger, "Friday is clear. And more that never", final=False)
    assert [s.text for s in ledger.get("r1").sentences] == ["Friday is clear."]


def test_a_stop_that_was_not_confirmed_shows_the_answer_and_never_reads_it():
    ledger = Ledger()
    _reply(ledger, "Working on", final=False)
    ledger.silence("r1")
    record = _reply(ledger, "I deleted the folder. It is gone.", final=True)
    assert ledger.take("r1") == [] and ledger.go_on("r1") == [] and ledger.again("r1") == []
    assert {s.state for s in record.sentences} == {SHOWN} and record.view()["silenced"]


def test_the_newest_unheard_reply_is_the_one_a_return_plays():
    ledger = Ledger()
    _reply(ledger, "First reply.", "r1")
    ledger.take("r1")
    ledger.mouth_stopped()
    _reply(ledger, "Second reply.", "r2")
    assert ledger.unheard("mika").id == "r2" and ledger.last("mika").id == "r2"
    assert ledger.unheard("luke") is None


def test_no_order_of_events_says_a_sentence_more_often_than_the_rules_allow():
    """Deltas, finals seen twice, cuts, go-ons and replays in random order: the invariant holds, and without an "again"
    no sentence that was heard goes to the mouth a second time."""
    rng = random.Random(7)
    full = "One is here. Two is here. Three is here. Four is here. Five is here."
    for _ in range(300):
        ledger = Ledger()
        heard_then_said_again = 0
        end, final = 0, False
        for _ in range(40):
            op = rng.choice(["grow", "grow", "final", "take", "take", "said", "stop", "barge", "go_on", "again"])
            record = ledger.get("r1")
            before = {i: s.state for i, s in enumerate(record.sentences)} if record else {}
            if op == "grow" and not final:
                end = min(len(full), end + rng.randint(1, 25))
                _reply(ledger, full[:end], final=False, limit=(60, 8))
            elif op == "final":
                final = True
                _reply(ledger, full, final=True, limit=(60, 8))
            elif op == "take":
                ledger.take("r1")
            elif op == "said" and record:
                speaking = [s for s in record.sentences if s.state == SPEAKING]
                if speaking:
                    ledger.mouth_said(speaking[0].text)
            elif op == "stop":
                ledger.mouth_stopped()
            elif op == "barge":
                ledger.mouth_stopped(interrupted=True)
            elif op == "go_on":
                ledger.go_on("r1")
            elif op == "again":
                ledger.again("r1")
            record = ledger.get("r1")
            if record and op != "again":
                heard_then_said_again += sum(1 for i, s in enumerate(record.sentences)
                                             if before.get(i) == HEARD and s.state == SPEAKING)
        assert ledger.said_twice() == [] and heard_then_said_again == 0
