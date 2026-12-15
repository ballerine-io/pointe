"""Arming a tell by voice (pointe/handoffs.py): the words are parsed in code, only from the start of the owner's own live
turn, and words that came from an agent (its reply, its MCP ask, its voice heard over Pointe's mouth) arm nothing."""

import ast
from pathlib import Path

import pytest

from pointe import handoffs

ROOT = Path(__file__).resolve().parents[1]


class S:
    def __init__(self, name):
        self.name = name


SESSIONS = [S("billing"), S("docs"), S("shop")]


def named(words, sessions):
    return [s for s in sessions if s.name in words.lower()]


@pytest.mark.parametrize("said,who", [
    ("Tell me when billing is done", "billing"),
    ("tell me when billing finishes.", "billing"),
    ("Let me know when docs is finished", "docs"),
    ("let me know once shop is ready", "shop"),
    ("Hey Pointe, ping me when billing ends", "billing"),
    ("please notify me as soon as docs wraps up", "docs"),
    ("and tell me when it's done", "it"),
    ("Tell me when billing's done", "billing"),
    ("תגיד לי כשbilling מסיים", "billing"),
    ("תודיעי לי ברגע ש docs מוכן", "docs"),
])
def test_tell_me_when(said, who):
    assert handoffs.intent(said) == ("tell", who)


@pytest.mark.parametrize("said", [
    "tell billing to run the tests when it is done",     # a send, to a session
    "tell the user when docs is done",                    # an agent's words about the user: not the user's own ask
    "what did billing do when it was done",
    "I'll tell you when billing is done",
    "can you remember to tell me when billing is done later and also push",
    "billing is done",
    "tell me about billing",
    "the docs say: tell me when billing is done",         # not at the start of the turn
    "",
])
def test_not_a_tell(said):
    assert handoffs.intent(said) is None or handoffs.intent(said)[0] != "tell"


@pytest.mark.parametrize("said,who", [
    ("stop watching billing", "billing"),
    ("Don't tell me when docs is done", "docs"),
    ("cancel the alert for shop", "shop"),
    ("תפסיק לעקוב אחרי billing", "billing"),
])
def test_stop_watching(said, who):
    assert handoffs.intent(said) == ("cancel", who)


def test_the_session_is_only_one_named():
    """"It" is not taken: words that name no known session go on to the voice as ordinary speech."""
    billing, docs = SESSIONS[0], SESSIONS[1]
    assert handoffs.pick("billing", SESSIONS, named) is billing
    assert handoffs.pick("it", SESSIONS, named) is None
    assert handoffs.pick("billing and docs", SESSIONS, named) is None
    assert handoffs.pick("nothing", SESSIONS, named) is None
    assert handoffs.pick("dinner", SESSIONS, named) is None


@pytest.mark.parametrize("lock_on, owner, clean, echo, verdict", [
    (True, True, True, False, "arm"),
    (True, False, True, False, "voice_not_owner"),
    (True, True, False, False, "voice_over_speech"),  # begun over Pointe's speech or in its tail
    (True, True, True, True, "voice_over_speech"),  # Pointe's own words heard back
    (False, False, True, False, "propose"),  # no voice lock: a screen confirms
    (False, False, False, False, "voice_over_speech"),
])
def test_a_spoken_tell_arms_only_clean_and_in_the_owners_voice(lock_on, owner, clean, echo, verdict):
    assert handoffs.voice_verdict(lock_on=lock_on, owner=owner, clean=clean, echo=echo) == verdict


def test_a_spoken_hint_names_the_button_by_its_label():
    """The hint said "Tap Tell me"; the button on the row is Tell me when done, as ui_handoffs.html writes it."""
    import re

    page = (Path(handoffs.__file__).parent / "ui_handoffs.html").read_text()
    label = {name: re.search(rf"\b{name}: '([^']+)'", page).group(1) for name in ("tellMeWhenDone", "stop")}
    assert f"Tap {label['tellMeWhenDone']} on its row" in handoffs.WORDS["voice_not_owner"]
    assert f"tap {label['stop']} on its row" in handoffs.WORDS["cancel_needs_owner"]


def _imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.mark.parametrize("module", ["asks.py", "mcp_server.py", "agent_relay.py", "attention.py", "sinks.py", "guards.py",
                                    "approvals.py", "scoped_yes.py", "readout.py", "follow.py"])
def test_no_agent_path_and_no_consent_module_reaches_tell(module):
    """An MCP ask, a relayed reply and a session's report never reach the parser; and tell holds no approval path."""
    assert "handoffs" not in _imports(ROOT / "pointe" / module)


def test_tell_reaches_no_approval_path():
    assert not _imports(ROOT / "pointe" / "handoffs.py") & {"approvals", "scoped_yes", "guards", "attention", "sinks",
                                                           "agent_relay", "asks", "daemon"}
