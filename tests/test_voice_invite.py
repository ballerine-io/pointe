"""The invite to teach Pointe the owner's voice (docs/features/voice-lock.md, "The invite").

Offered at most twice, each on one call: after the first call's hello, and on the first call where a voice feature fell
back to a screen for want of a voiceprint. Skip ends it for good, as does Not now twice. Never with a voiceprint, never
without a call (enrolment listens on the call) or in a meeting.

uv run pytest -q tests/test_voice_invite.py
"""

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import client_for, d, fake_conn  # noqa: E402,F401
from test_speaker import FakeEmbedder, enrol  # noqa: E402

import speaker  # noqa: E402
import voice_invite  # noqa: E402

CALL1, CALL2, CALL3 = 1000.0, 2000.0, 3000.0


def fresh(tmp_path) -> voice_invite.Invite:
    return voice_invite.Invite(tmp_path / "voice-invite.json")


# ---------- the rules, alone ----------

def test_the_first_offer_waits_on_the_call_it_was_seen_on_and_not_after(tmp_path):
    inv = fresh(tmp_path)
    assert inv.offer(CALL1) == "first"
    inv.seen("first", CALL1)
    assert inv.offer(CALL1) == "first", "it stays up on that call until answered"
    assert inv.offer(CALL2) is None, "unanswered, its moment passed with that call"


def test_an_offer_never_seen_waits_for_a_call_where_it_is(tmp_path):
    inv = fresh(tmp_path)
    assert inv.offer(CALL1) == "first"
    assert inv.offer(CALL2) == "first", "no screen showed it on the first call (an app too old, no page open)"


def test_skip_ends_it_for_good(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "skip", CALL1)
    inv.fell_back(CALL2)
    assert inv.offer(CALL2) is None and inv.offer(CALL3) is None
    assert fresh(tmp_path).offer(CALL3) is None, "kept across a restart"


def test_not_now_leaves_the_one_more_offer_after_a_fallback(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "not_now", CALL1)
    assert inv.offer(CALL1) is None and inv.offer(CALL2) is None, "nothing until a voice feature falls back"
    inv.fell_back(CALL2)
    assert inv.offer(CALL2) == "fallback"
    assert inv.offer(CALL3) is None, "on that call only"


def test_not_now_twice_ends_it(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "not_now", CALL1)
    inv.fell_back(CALL2)
    inv.answer("fallback", "not_now", CALL2)
    inv.fell_back(CALL3)
    assert inv.offer(CALL3) is None and fresh(tmp_path).offer(CALL3) is None


def test_a_fallback_offer_unseen_on_its_call_comes_back_at_the_next_fallback(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "not_now", CALL1)
    inv.fell_back(CALL2)  # no screen open on that call
    assert inv.offer(CALL3) is None
    inv.fell_back(CALL3)
    assert inv.offer(CALL3) == "fallback"


def test_a_fallback_offer_seen_and_left_is_not_offered_again(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "not_now", CALL1)
    inv.fell_back(CALL2)
    inv.seen("fallback", CALL2)
    inv.fell_back(CALL3)
    assert inv.offer(CALL3) is None


def test_one_offer_per_call_never_a_second_card_after_an_answer(tmp_path):
    inv = fresh(tmp_path)
    inv.fell_back(CALL1)  # a fallback on the very call the first offer is answered on
    inv.answer("first", "not_now", CALL1)
    assert inv.offer(CALL1) is None
    inv.fell_back(CALL2)
    assert inv.offer(CALL2) == "fallback"


def test_teach_closes_the_offer(tmp_path):
    inv = fresh(tmp_path)
    inv.answer("first", "teach", CALL1)
    assert inv.offer(CALL1) is None
    inv.fell_back(CALL2)  # enrolment was cancelled: the one more offer still comes, once
    assert inv.offer(CALL2) == "fallback"


def test_a_damaged_file_offers_nothing(tmp_path):
    (tmp_path / "voice-invite.json").write_text("{not json")
    assert fresh(tmp_path).offer(CALL1) is None


def test_the_file_is_private(tmp_path):
    fresh(tmp_path).answer("first", "not_now", CALL1)
    assert stat.S_IMODE(os.stat(tmp_path / "voice-invite.json").st_mode) == 0o600
    assert json.loads((tmp_path / "voice-invite.json").read_text())["done"] == ["first"]


@pytest.mark.parametrize("kind, action", [("other", "skip"), ("first", "dance")])
def test_bad_words_are_refused(tmp_path, kind, action):
    with pytest.raises(ValueError):
        fresh(tmp_path).answer(kind, action, CALL1)


# ---------- in the daemon ----------

@pytest.fixture
def inv(d, monkeypatch, tmp_path):
    """No voiceprint, a live call past its hello."""
    monkeypatch.setattr(d, "VOICE", speaker.VoiceLock(tmp_path / "voiceprint", tmp_path / "models", FakeEmbedder()))
    monkeypatch.setattr(d, "INVITE", voice_invite.Invite(tmp_path / "voice-invite.json"))
    d.state.conn, d.state.connected_at = fake_conn(), CALL1
    return d.INVITE


def offered(d):
    return client_for(d).get("/voice/status").json()["voice_invite"]


def test_status_offers_it_after_the_hello(d, inv):
    assert offered(d) == {"kind": "first"}


def test_not_on_the_first_call_before_the_hello(d, inv, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "FIRST_HELLO", tmp_path / "first-hello")
    assert offered(d) is None, "the first call asks for a hello; one thing at a time"


def test_not_with_a_voiceprint(d, inv):
    enrol(d.VOICE)
    assert offered(d) is None


def test_not_with_a_damaged_voiceprint(d, inv, monkeypatch, tmp_path):
    enrol(d.VOICE)
    for f in (tmp_path / "voiceprint").glob("*.npz"):
        f.write_bytes(b"not a voiceprint")
    monkeypatch.setattr(d, "VOICE", speaker.VoiceLock(tmp_path / "voiceprint", tmp_path / "models", FakeEmbedder()))
    assert offered(d) is None, "Settings says what is wrong with it; the invite would only ask again"


def test_not_without_a_call_nor_in_a_meeting_nor_while_enrolling(d, inv):
    d.state.conn = None
    assert offered(d) is None
    d.state.conn, d.state.meeting = fake_conn(), object()  # the status of a meeting is not this test's: the rule alone
    assert d._voice_invite() is None
    d.state.meeting = None
    d.VOICE.start_enrolment("MacBook mic")
    assert offered(d) is None


def test_the_route_records_the_answers(d, inv):
    c = client_for(d)
    r = c.post("/voice/voice-invite", json={"action": "seen", "kind": "first"})
    assert r.status_code == 200 and r.json()["voice_invite"] == {"kind": "first"}
    r = c.post("/voice/voice-invite", json={"action": "skip", "kind": "first"})
    assert r.status_code == 200 and r.json()["voice_invite"] is None
    assert offered(d) is None and voice_invite.Invite(inv.path).state["skipped"]


def test_the_route_refuses_bad_words(d, inv):
    c = client_for(d)
    assert c.post("/voice/voice-invite", json={"action": "dance", "kind": "first"}).status_code == 400
    assert c.post("/voice/voice-invite", json={"action": "skip", "kind": "later"}).status_code == 400


def test_the_phone_key_reaches_the_route():
    import guards

    assert "/voice/voice-invite" in guards._PHONE_PATHS


def test_a_fallback_without_a_voiceprint_offers_it_once_more(d, inv):
    inv.answer("first", "not_now", CALL1)
    d.state.connected_at = CALL2
    assert offered(d) is None
    d.voice_fell_back("memory")
    assert offered(d) == {"kind": "fallback"}


def test_a_fallback_with_a_voiceprint_is_not_one(d, inv):
    inv.answer("first", "not_now", CALL1)
    enrol(d.VOICE)
    d.voice_fell_back("memory")
    assert inv.state["fell_back"] is None


def test_that_is_me_in_a_meeting_without_a_voiceprint_is_a_fallback(d, inv, monkeypatch):
    """The one voice feature on main that falls back for want of a voiceprint: "that's me" in a meeting (a tap binds
    the owner instead). The offer itself waits until the meeting ends."""
    from test_meeting_daemon import _meeting_ready, _say, _start

    inv.answer("first", "not_now", CALL1)
    _meeting_ready(d, monkeypatch)
    d.state.connected_at = CALL2
    _start(d, "participating")
    _say(d, "2", "Pointe, that's me.")
    assert any(n.text == d.OWNER_BY_TAP for n in d.NOTES.items)
    assert offered(d) is None, "not during the meeting: enrolment cannot listen there"
    d.state.meeting = None
    assert offered(d) == {"kind": "fallback"}
