"""An acknowledgement while the model works, opt-in (POINTE_EARLY_ACK_SECS): when nothing of the reply has reached the
mouth that long after the turn was taken, the voice says "One sec." from the mouth's memory, so the owner hears that
they were heard. Off by default: thinking.py records why a spoken word in the first second was left out, and whether
people hear it as natural is not measured yet (bench/results/first-word.md, "Under fakes"). Run through the real path
with fake vendors (tests/first_word_rig.py). Every sentence here is made up."""

import asyncio

import pytest

import brain as brain_module
from first_word_rig import Recorded, Rig
from test_orchestrator import d  # noqa: F401  (d is the daemon fixture)

SLOW = Recorded(stt=700, ttft=2000, writing=100, ttfb=250, idle=5.0, brain_idle=3.0, first_sound=0,
                text="Billing passed every check. The deploy waits on staging.")
FAST = Recorded(stt=700, ttft=50, writing=50, ttfb=250, idle=5.0, brain_idle=3.0, first_sound=0,
                text="Billing passed every check. The deploy waits on staging.")


def _turn(d, monkeypatch, rec, words="How did billing do?", ack=0.4):  # noqa: F811
    monkeypatch.setattr(d, "EARLY_ACK_SECS", ack)

    async def run():
        rig = Rig(d, monkeypatch)
        out = await rig.turn(words, rec)
        return rig, out

    return asyncio.run(run())


def test_off_unless_set():
    import daemon

    assert daemon._early_ack_secs({}) is None
    assert daemon._early_ack_secs({"POINTE_EARLY_ACK_SECS": "0.4"}) == 0.4
    for value in ("0", "", "-1", "soon"):
        assert daemon._early_ack_secs({"POINTE_EARLY_ACK_SECS": value}) is None


def test_off_by_default_a_slow_model_is_waited_for_in_silence(d, monkeypatch):  # noqa: F811
    rig, out = _turn(d, monkeypatch, SLOW, ack=None)
    assert rig.pushed[0][1] == "Billing passed every check."


def test_on_a_slow_model_gets_one_sec_at_its_time_then_the_answer(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(brain_module, "FILLER_AFTER_SECS", 1.0)  # the brain's own "one sec" would come at 1 s here
    monkeypatch.setattr(d.thinking, "CUE_POLL_SECS", 0.3)  # the watch sleeps to the acknowledgement's time, not a poll
    rig, out = _turn(d, monkeypatch, SLOW)
    texts = [text for _, text in rig.pushed]
    assert texts[0] == d.EARLY_ACK and texts.count(d.EARLY_ACK) == 1, texts  # said once: the brain's filler stays quiet
    assert texts[1] == "Billing passed every check."
    taken = d.state.timing.at["settled"]
    assert 0.4 <= rig.pushed[0][0] - taken < 0.45, rig.pushed[0][0] - taken
    assert out["ack_ms"] < 450 and out["record"]["ack"] >= out["record"]["settled"]  # the timing line says which it was



def test_on_a_reply_already_on_its_way_needs_none(d, monkeypatch):  # noqa: F811
    rig, out = _turn(d, monkeypatch, FAST)
    assert d.EARLY_ACK not in [text for _, text in rig.pushed] and "ack" not in out["record"]


def test_on_muted_nothing_is_said(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "_muted", lambda: True)
    rig, out = _turn(d, monkeypatch, SLOW)
    assert d.EARLY_ACK not in [text for _, text in rig.pushed]


def test_on_hebrew_words_get_the_hebrew_line(d, monkeypatch):  # noqa: F811
    hebrew = Recorded(**{**SLOW.__dict__, "text": "בילינג עבר את כל הבדיקות. הפריסה מחכה ל-staging."})
    rig, out = _turn(d, monkeypatch, hebrew, words="מה המצב של billing?")
    assert rig.pushed[0][1] == d.EARLY_ACK_HE


@pytest.mark.parametrize("ack", [None, 0.4])
def test_its_lines_are_kept_as_audio_only_when_it_is_on(d, monkeypatch, ack):  # noqa: F811
    monkeypatch.setattr(d, "EARLY_ACK_SECS", ack)
    kept = d._ack_lines()
    assert (d.EARLY_ACK in kept and d.EARLY_ACK_HE in kept) == bool(ack)


@pytest.mark.parametrize("kind", ["mm", "earcon"])
def test_the_short_kinds_say_mm_or_play_the_waiting_sound_early_and_the_sound_does_not_come_again(d, monkeypatch, kind):  # noqa: F811
    monkeypatch.setattr(d, "EARLY_ACK_KIND", kind)
    monkeypatch.setattr(d.thinking, "CUE_AFTER_LAST_WORD_SECS", 0.9)  # the waiting sound would follow inside this turn
    get = d.PREFS.get
    monkeypatch.setattr(d.PREFS, "get", lambda k, *a, **kw: True if k == "thinking.cue" else get(k, *a, **kw))
    rig, out = _turn(d, monkeypatch, SLOW)
    texts = [text for _, text in rig.pushed]
    if kind == "mm":
        assert texts[0] == d.EARLY_MM and d.EARLY_ACK not in texts
    else:
        assert texts[0] == rig.EARCON and texts.count(rig.EARCON) == 1 and d.EARLY_ACK not in texts, texts
    assert 0.4 <= rig.pushed[0][0] - d.state.timing.at["settled"] < 0.45


def test_an_unknown_kind_is_the_words():
    import daemon

    assert daemon._early_ack_kind({"POINTE_EARLY_ACK_KIND": "earcon"}) == "earcon"
    assert daemon._early_ack_kind({"POINTE_EARLY_ACK_KIND": "loud"}) == daemon._early_ack_kind({}) == "words"


@pytest.mark.parametrize("kind", ["words", "mm"])
def test_a_spoken_acknowledgement_is_the_waiting_sound_of_its_turn(d, monkeypatch, kind):  # noqa: F811
    """On a real call the waiting sound's own time (1.8 s from the last word) fell in the same instant as the
    acknowledgement (0.4 s after a 1.4 s settle), and both played, the tone over the words, on 18 of 18 turns."""
    monkeypatch.setattr(d, "EARLY_ACK_KIND", kind)
    monkeypatch.setattr(d.thinking, "CUE_AFTER_LAST_WORD_SECS", 1.7)  # the turn is taken 1.3 s after it: due at 0.4 s
    get = d.PREFS.get
    monkeypatch.setattr(d.PREFS, "get", lambda k, *a, **kw: True if k == "thinking.cue" else get(k, *a, **kw))
    tones = []
    cue = d.thinking.cue_pcm
    monkeypatch.setattr(d.thinking, "cue_pcm", lambda rate: tones.append(rate) or cue(rate))
    rig, out = _turn(d, monkeypatch, SLOW)
    assert rig.pushed[0][1] in (d.EARLY_ACK, d.EARLY_MM) and tones == []


def test_the_timing_line_keeps_the_replys_own_hand_off_after_an_acknowledgement(d, monkeypatch):  # noqa: F811
    """The acknowledgement's sound came first, so the line waits for the reply's hand-off to the mouth: before, a whole
    reply's "checked" came after the line was written, and the reply's time was lost on every such turn of a real call."""
    one = Recorded(**{**SLOW.__dict__, "text": "Billing passed every check and the deploy now waits on staging."})
    rig, out = _turn(d, monkeypatch, one)
    assert out["record"]["checked"] > out["record"]["ack"]
