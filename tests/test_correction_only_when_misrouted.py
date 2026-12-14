"""A short follow-up that names a session re-sends the last request there, unchecked, only when it corrects where that
request just went: "no, billing", "I meant billing", "billing." Anything else is a request of its own and passes the
check that it is what the user asked.

Any follow-up of ten words or fewer that named a session counted as a correction. The voice re-issues earlier calls,
so after "tell remote to delete the old migration files", "what did billing say?" could send that request to billing
with no check at all.

uv run pytest -q tests/test_correction_only_when_misrouted.py
"""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, no_classifier, open_gates, record_dispatch  # noqa: E402,F401

REQUEST = "Delete the old migration files."


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _sent_to_remote(d, monkeypatch):  # noqa: F811
    for sid, name in (("r", "remote"), ("b", "billing"), ("k", "docs")):
        add(d, sid, name, named_by="user")
    d.REGISTRY.mode = "orchestrator"
    no_classifier(d, monkeypatch)
    sent = record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell remote to delete the old migration files.")
    assert _send(d, REQUEST, "remote")["sent_to"] == ["remote"]
    time.sleep(0.02)
    return sent


def _then(d, monkeypatch, words: str, session: str = "billing", message: str = REQUEST) -> dict:  # noqa: F811
    """The user's next words; the relevance check says they ask for nothing to be sent."""
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    return _send(d, message, session)


@pytest.mark.parametrize("words", ["What did billing say?", "Is billing done yet?", "How is billing getting on?",
                                   "Did billing finish the export?", "Billing should take a look later.",
                                   "No, billing is fine.", "what did billing say", "Billing?",
                                   "It should not go to billing.", "Not for billing.", "No, billing is not it.",
                                   "Billing is not the one.", "Billing is wrong.", "Billing is the wrong one.",
                                   "Go to billing.", "Should it go to billing", "Is it for billing", "is it billing",
                                   "Billing sent that.", "It was billing that sent it.", "No, I have billing",
                                   "That one is billing's.", "Billing, not.", "I meant billing, not.",
                                   "Wait for billing.", "No, wait for billing.", "Actually wait for billing.",
                                   "Sorry for billing.", "Oh, it's billing."])
def test_a_follow_up_that_names_a_session_without_correcting_is_checked(d, monkeypatch, words):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    result = _then(d, monkeypatch, words)
    assert "sent_to" not in result, (words, result)
    assert [name for name, _ in sent] == ["remote"], (words, sent)


def test_an_old_request_re_issued_after_other_talk_is_checked(d, monkeypatch):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    for between in ("How are the tests?", "What is blocked on me?"):
        time.sleep(0.05)
        d.state.recent_said.append((time.time(), between))
    time.sleep(0.05)
    assert "sent_to" not in _then(d, monkeypatch, "No, billing.")
    assert [name for name, _ in sent] == ["remote"]


def test_a_late_correction_is_checked(d, monkeypatch):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    d.state.last_sent = (d.state.last_sent[0] - 600, d.state.last_sent[1])  # it went there ten minutes ago
    assert "sent_to" not in _then(d, monkeypatch, "No, billing.")
    assert [name for name, _ in sent] == ["remote"]


@pytest.mark.parametrize("words", ["No, billing.", "No, I meant billing.", "Billing.", "Not remote, billing.",
                                   "Wrong one, billing.", "Send it to billing instead.", "It should be billing.",
                                   "No, ask billing to delete the old migration files.", "Oh no, billing.",
                                   "Wait, billing.", "No wait, billing.", "I said billing.", "Uh, billing.",
                                   "I meant billing, not remote.", "That was for billing.", "To billing.",
                                   "No, to billing.", "For billing.", "No, for billing.", "It's billing.",
                                   "That should go to billing.", "This is for billing.", "It was meant for billing.",
                                   "That's the wrong session, billing.",
                                   "Give it to billing.", "Its for billing.", "לא remote, billing"])
def test_a_correction_right_after_re_sends_the_same_request_to_the_session_named(d, monkeypatch, words):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    result = _then(d, monkeypatch, words, message="Delete the old migration files, please.")
    assert result.get("sent_to") == ["billing"], (words, result)
    assert sent == [("remote", REQUEST), ("billing", REQUEST)], words


@pytest.mark.parametrize("words", ["Send it to billing instead, please.", "Billing, please."])
def test_a_correction_said_with_please_re_sends_the_same_request(d, monkeypatch, words):  # noqa: F811
    """The voice re-sends the request as it was; its own "please" in a reworded call would be a word the user added."""
    sent = _sent_to_remote(d, monkeypatch)
    assert _then(d, monkeypatch, words).get("sent_to") == ["billing"], words
    assert sent == [("remote", REQUEST), ("billing", REQUEST)], words


@pytest.mark.parametrize("brain", ["docs", "remote"])
def test_a_correction_goes_only_to_the_session_the_user_named(d, monkeypatch, brain):  # noqa: F811
    """The voice's call names another session than the user's words: the request goes where the words say, or
    nowhere."""
    sent = _sent_to_remote(d, monkeypatch)
    result = _then(d, monkeypatch, "No, I meant billing.", session=brain)
    assert [name for name, _ in sent][1:] in ([], ["billing"]), (brain, result)


def test_a_correction_carries_only_the_request_that_was_just_sent(d, monkeypatch):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    result = _then(d, monkeypatch, "No, billing.", message="Drop the users table.")
    assert "sent_to" not in result and [name for name, _ in sent] == ["remote"], result


def test_words_of_the_request_said_as_a_remark_are_no_correction(d, monkeypatch):  # noqa: F811
    """"No, billing is done." shares "done" with the request, but says something about billing, not where it goes."""
    for sid, name in (("r", "remote"), ("b", "billing")):
        add(d, sid, name, named_by="user")
    d.REGISTRY.mode = "orchestrator"
    no_classifier(d, monkeypatch)
    sent = record_dispatch(d, monkeypatch)
    request = "Check whether the export is done and say what failed."
    open_gates(d, monkeypatch, "Tell remote to check whether the export is done and say what failed.")
    assert _send(d, request, "remote")["sent_to"] == ["remote"]
    time.sleep(0.02)
    for words in ("No, billing is done.", "No, billing failed."):
        assert "sent_to" not in _then(d, monkeypatch, words, message=request), words
    assert [name for name, _ in sent] == ["remote"]



@pytest.mark.parametrize("words", ["No, billing.", "I meant billing."])
def test_a_correction_the_voice_aims_elsewhere_is_checked(d, monkeypatch, words):  # noqa: F811
    """The user names billing, the voice's call still names remote: the two disagree, so nothing is re-sent unchecked."""
    sent = _sent_to_remote(d, monkeypatch)
    _then(d, monkeypatch, words, session="remote")
    assert [name for name, _ in sent] == ["remote"], words


@pytest.mark.parametrize("words", ["For docs.", "To docs.", "It's docs.", "Wait for docs."])
def test_a_session_named_like_the_work_after_a_bare_preposition_is_no_correction(d, monkeypatch, words):  # noqa: F811
    """"For docs." may be what the request is for, not where it goes."""
    sent = _sent_to_remote(d, monkeypatch)
    assert "sent_to" not in _then(d, monkeypatch, words, session="docs"), words
    assert [name for name, _ in sent] == ["remote"], words
