"""The modes have plain names, "All sessions" and "One session", on every screen and in what the voice says. The words
people learnt before ("orchestrator mode", "send it to the orchestrator") still work: only what Pointe shows and says
changed. "Tell all sessions to ..." stays a request for every session, not a change of mode."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).parent)]

from pointe import braindump  # noqa: E402
from pointe import direct  # noqa: E402
from pointe.guards import broadcast_intent, mode_intent  # noqa: E402
from test_orchestrator import add, d  # noqa: E402,F401


@pytest.mark.parametrize("said", ["all sessions mode", "switch to all sessions", "go back to all sessions",
                                  "All-sessions mode please", "orchestrator mode", "go back to the orchestrator"])
def test_all_sessions_by_name_or_by_the_old_word_asks_for_the_mode(said):
    assert mode_intent(said) == "orchestrator"


@pytest.mark.parametrize("said", ["one session mode", "one-session mode", "session mode"])
def test_one_session_by_name_or_by_the_old_word_asks_for_the_mode(said):
    assert mode_intent(said) == "session"


@pytest.mark.parametrize("said", ["tell all sessions to pull main", "send this to all sessions: rebase on main"])
def test_a_request_for_all_sessions_is_a_broadcast_not_a_mode(said):
    assert broadcast_intent(said) and mode_intent(said) is None


@pytest.mark.parametrize("said", ["all sessions", "back to all sessions", "orchestrator mode"])
def test_a_direct_conversation_is_left_by_the_new_name_too(said):
    assert direct.command(said) == direct.Command("back")


@pytest.mark.parametrize("said,named", [("send it to all sessions", "all sessions"), ("Send that to all the sessions.", "all the sessions"),
                                        ("send it to the orchestrator", "the orchestrator")])
def test_a_brain_dump_goes_to_all_sessions_by_its_shown_name(said, named):
    assert braindump.send_target(said) == named and braindump.orchestrator_named(named)


def test_what_the_voice_says_and_reads_names_the_modes_as_the_screens_do(d):
    """The pinned refusal is said word for word; the status the voice reads names the mode it then says aloud."""
    add(d, "s1", "billing")
    add(d, "s2", "docs")
    d._apply_mode("session")
    said = d._pinned_ask("tell everyone to pull main")
    assert "all sessions" in said.lower() and "orchestrat" not in said.lower(), said
    d._apply_mode("orchestrator")
    assert "all-sessions mode" in d._needs_now() and "orchestrat" not in d._needs_now().lower()
    assert "orchestrat" not in d.INSTRUCTIONS.lower().replace('"orchestrator mode"', "")


def test_a_mode_change_by_voice_hands_the_voice_the_name_the_screens_show(d):
    """The voice reads back what set_mode returns; the wire value stays "orchestrator" for the apps and the API."""
    import asyncio

    from test_orchestrator import _set_mode
    add(d, "s1", "billing")
    d.REGISTRY.set_active("s1")
    pinned = asyncio.run(_set_mode(d, "one session mode"))
    assert pinned["mode"] == "session" and pinned["shown_as"] == "One session", pinned
    back = asyncio.run(_set_mode(d, "go back to all sessions", mode="orchestrator"))
    assert back == {"mode": "orchestrator", "shown_as": "All sessions"}, back
    assert d._apply_mode("orchestrator") == {"mode": "orchestrator"}


def test_the_context_the_voice_reads_names_all_sessions_never_the_old_word(d):
    """The opening and the [right now] block are read by the model, which says what it reads."""
    add(d, "s1", "billing")
    d.REGISTRY.set_active("s1")
    d._apply_mode("orchestrator")
    opening = " ".join(str(m.get("content", "")) for m in d._opening_context())
    assert "Routing mode: all sessions." in opening and "orchestrat" not in opening.lower(), opening
    assert "Routing mode: all sessions." in d._brain_context() and "orchestrat" not in d._brain_context().lower()
