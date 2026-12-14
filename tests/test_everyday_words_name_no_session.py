"""An everyday word that only looks like a session's name never names that session, and only words that say whom a
request is for take it away from the session the voice chose.

Name matching heard a session's name inside or near ordinary words: "invoice" as Voice, "latest" as test, "building" as
billing, "remove" as remote. Those matches then replaced the session the voice had chosen, and in session mode moved the
pin. A session's name is now heard only as the whole word ("billing", "billing's"). A whole-word mention that does not
say whom the request is for ("check the remote branch") leaves the voice's choice in place or asks; "tell remote ...",
"send it to remote", "remote, ..." still send it there.

uv run pytest -q tests/test_everyday_words_name_no_session.py
"""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, no_classifier, open_gates, record_dispatch  # noqa: E402,F401

from pointe.sessions import Session, name_groups  # noqa: E402

NAMES = ("Voice", "test", "billing", "remote", "review", "deploy", "docs")


def _named(said: str) -> list[list[str]]:
    sessions = [Session(id=n, name=n, cwd="/x", named_by="user") for n in NAMES]
    return [[s.name for s in g] for g in name_groups(said, sessions)]


@pytest.mark.parametrize("said", [
    "The rounding is wrong on the invoice, fix it.",
    "Is it still failing on the latest build?",
    "Add a section on building from source.",
    "Please remove the old flag.",
    "Show me a preview of the page.",
    "Should we employ a cache here?",
    "Run the tests again.",
    "Tell the invoice team the totals are off.",
])
def test_a_word_that_only_looks_like_a_name_names_no_session(said):
    assert _named(said) == [], said


@pytest.mark.parametrize("said,name", [
    ("Tell billing to fix the totals.", "billing"),
    ("What did the billing session say?", "billing"),
    ("Billing's export is broken.", "billing"),
    ("Ask the voice session to rerun it.", "Voice"),
    ("Send it to remote.", "remote"),
])
def test_a_name_said_as_the_whole_word_still_names_its_session(said, name):
    assert _named(said) == [[name]], said


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _sessions(d, monkeypatch):  # noqa: F811
    add(d, "lantern", "lantern", named_by="user")  # in focus on the screen, named by nothing said here
    for n in NAMES:
        add(d, n.lower(), n, named_by="user")
    d.REGISTRY.mode = "orchestrator"
    d.REGISTRY.active_id = "lantern"
    no_classifier(d, monkeypatch)
    return record_dispatch(d, monkeypatch)


@pytest.mark.parametrize("brain,said,alike", [
    ("billing", "The rounding is wrong on the invoice, fix it.", "Voice"),
    ("docs", "Add a section on building from source.", "billing"),
    ("remote", "Is it still failing on the latest build?", "test"),
    ("docs", "Please remove the old flag.", "remote"),
])
def test_a_word_that_only_looks_like_a_name_never_takes_the_voices_choice(d, monkeypatch, brain, said, alike):  # noqa: F811
    """No conversation (it lapsed, or none began): the sound-alike word took the request from the voice's choice.
    Nothing in the words picks a session now, so the voice's choice is sent or asked about, as with any other words."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Fix what the user described.", brain)
    assert alike not in [name for name, _ in sent], (said, result)
    assert result.get("sent_to") == [brain] or (brain in result["ask"] and alike not in result["ask"]), (said, result)


@pytest.mark.parametrize("said", [
    "Check the remote branch and push it.",
    "The remote is behind, push the branch.",
    "In remote, push the branch.",
    "Remote is where the fix should land.",
])
def test_a_mention_that_does_not_say_whom_it_is_for_never_overrides_the_voices_choice(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", "billing")
    assert "remote" not in [name for name, _ in sent], (said, result)
    assert result.get("sent_to") == ["billing"] or "billing" in result["ask"], (said, result)


@pytest.mark.parametrize("said", ["Tell remote to push the branch.", "Send it to remote.", "Remote, push the branch."])
def test_a_clear_address_still_overrides_the_voices_choice(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", "billing")
    assert result.get("sent_to") == ["remote"], (said, result)


def _pinned(d, monkeypatch):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    d.REGISTRY.mode = "session"
    d.REGISTRY.active_id = "billing"
    return sent


@pytest.mark.parametrize("brain,said", [
    ("billing", "Check the remote branch and push it."),
    ("billing", "In remote, push the branch."),
    ("billing", "The rounding is wrong on the invoice, fix it."),
    ("remote", "The remote is behind, push the branch."),
])
def test_in_session_mode_only_a_clear_address_moves_the_pin(d, monkeypatch, brain, said):  # noqa: F811
    sent = _pinned(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", brain)
    assert "pin_moved" not in result and d.REGISTRY.active.name == "billing", (said, result)
    assert [name for name, _ in sent] in ([], ["billing"]), (said, result)


@pytest.mark.parametrize("said", ["Tell remote to push the branch.", "Remote, push the branch."])
def test_in_session_mode_a_clear_address_sends_it_and_the_pin_follows(d, monkeypatch, said):  # noqa: F811
    sent = _pinned(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", "remote")
    assert result.get("sent_to") == ["remote"] and result.get("pin_moved") == {"from": "billing", "to": "remote"}
    assert d.REGISTRY.active.name == "remote"


def test_a_misheard_name_the_voice_recognised_still_reaches_it(d, monkeypatch):  # noqa: F811
    """The ears wrote "bluebel": code no longer reads it as bluebell, and the voice, which did, is followed."""
    for n in ("bluebell", "lantern"):
        add(d, n, n, named_by="user")
    d.REGISTRY.mode = "orchestrator"
    no_classifier(d, monkeypatch)
    sent = record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell lantern to pull dev.")
    assert _send(d, "Pull dev.", "lantern")["sent_to"] == ["lantern"]
    time.sleep(0.02)
    open_gates(d, monkeypatch, "Tell bluebel to run the linter.")
    assert _send(d, "Run the linter.", "bluebell").get("sent_to") == ["bluebell"]
    assert [name for name, _ in sent] == ["lantern", "bluebell"]


NOT_ADDRESSED = ["When it passes, deploy.", "Before you push, test.", "If it fails, review.", "Get the test passing.",
                 "Get remote access working.", "Focus on test coverage.", "Go back to the deploy step.",
                 "Switch to remote debugging.", "Docs, test and deploy are all stale, fix them.", "Okay, deploy.",
                 "Looks good, deploy.", "Fix the bug, test.", "Work on docs.", "Focus on test.", "Go back to review.",
                 "Deploy, then test.", "Review, please.", "Okay, deploy the branch.", "Fix the bug, test the repo.",
                 "Fix the bug, the test.", "Deploy, go ahead.", "Test, again.", "Review, first.",
                 "Deploy, run the smoke tests.", "Make sure the changes go to review.", "Move to review.",
                 "The summary should go to docs.", "Hand it over to review.", "Go to review now.",
                 "Move to deploy instead."]


@pytest.mark.parametrize("said", NOT_ADDRESSED)
def test_a_sentence_shaped_like_an_address_but_about_the_work_never_overrides_the_voices_choice(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "billing")
    assert [name for name, _ in sent] in ([], ["billing"]), (said, result)


@pytest.mark.parametrize("said", NOT_ADDRESSED)
def test_in_session_mode_a_sentence_about_the_work_never_moves_the_pin(d, monkeypatch, said):  # noqa: F811
    sent = _pinned(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "billing")
    assert "pin_moved" not in result and d.REGISTRY.active.name == "billing", (said, result)
    assert [name for name, _ in sent] in ([], ["billing"]), (said, result)


@pytest.mark.parametrize("said", ["Switch to remote.", "Get remote to push the branch.", "Push the branch, remote.",
                                  "Go to the remote session.", "Remote, test.", "Remote, test the export.",
                                  "Remote, branch off dev.", "Switch to remote please.",
                                  "Talk to remote about the export.", "Send this over to remote please."])
def test_these_still_say_whom_it_is_for(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    assert _send(d, "Push the branch.", "billing").get("sent_to") == ["remote"], said


@pytest.mark.parametrize("brain,said", [("Voice", "The rounding is wrong on the invoice, fix it."),
                                        ("test", "Is it still failing on the latest build?"),
                                        ("billing", "Add a section on building from source."),
                                        ("remote", "Please remove the old flag."),
                                        ("remote", "I want to remove the old flag."),
                                        ("Voice", "Add the tax line to the invoice."),
                                        ("Voice", "Tell the invoice team the totals are off."),
                                        ("test", "Compare it with the latest build."),
                                        ("review", "How to preview the page"),
                                        ("Voice", "Add it to the invoice."), ("Voice", "Attach this to the invoice."),
                                        ("test", "Go to the latest."), ("review", "Switch to preview."),
                                        ("remote", "Set it to remove."), ("billing", "Go to building.")])
def test_a_look_alike_word_does_not_confirm_the_voice_choosing_that_session(d, monkeypatch, brain, said):  # noqa: F811
    """In a conversation with docs, the voice aims at the session the everyday word looks like: that word is no reason
    to skip the question."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell docs to add a changelog entry.")
    assert _send(d, "Add a changelog entry.", "docs")["sent_to"] == ["docs"]
    time.sleep(0.02)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Fix what the user described.", brain)
    assert [name for name, _ in sent] in (["docs"], ["docs", "docs"]), (said, result)


def test_remote_deploy_the_branch_is_for_remote_alone_or_asked(d, monkeypatch):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    for said in ("Remote, deploy the branch.", "Remote, test the repo."):
        open_gates(d, monkeypatch, said)
        result = _send(d, "Deploy the branch.", "billing")
        assert [name for name, _ in sent] in ([], ["remote"], ["billing"]), (said, result)
        sent.clear()
