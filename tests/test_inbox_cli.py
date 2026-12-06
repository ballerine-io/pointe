"""`pointe inbox`, `pointe approve <n>`, `pointe deny <n>` (pointe/inbox_cli.py; docs/features/inbox.md): the words, the
list kept for approve, and that an answer names the request and the digest the list showed, and never approves
something an agent only reported."""

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import inbox_cli  # noqa: E402

HELD = {"n": 1, "kind": "permission", "trust": "held", "item": "i1", "action_digest": "a" * 64, "session": "billing",
        "title": "billing needs approval", "at": 1.0, "request_id": "r1", "request": "Bash\n{\"command\": \"rm -rf build\"}",
        "note": "Remove the old build", "can_approve": True, "can_deny": True, "why": ""}
REPORTED = {"n": 2, "kind": "question", "trust": "reported", "item": "i2", "action_digest": "b" * 64, "session": "docs",
            "title": "docs needs you", "at": 2.0, "words": "Approve the branch name?", "can_approve": False, "can_deny": False}
INBOX = {"needs_you": [HELD, REPORTED], "working": [{"session": "shop"}],
         "since": 0.0, "done": [{"session": "ledger", "machine": "", "turns": 2, "first_at": 60.0, "last_at": 3600.0},
                                {"session": "atlas", "machine": "devbox", "turns": 1, "first_at": 90.0, "last_at": 90.0}]}


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    return tmp_path


@pytest.fixture
def daemon(monkeypatch):
    """The running Pointe, as voice-ask returns it: every call recorded, `replies` by route."""
    calls, replies = [], {"/voice/inbox": (INBOX, ""), "/voice/approve": ({"ok": True}, "")}

    def ask(route, body=None):
        calls.append((route, body))
        return replies[route.split("?")[0]]

    monkeypatch.setattr(inbox_cli, "_ask", ask)
    return calls, replies


def test_the_three_groups_in_words_and_only_a_held_request_says_approve(state, daemon, capsys):
    assert inbox_cli.main(["inbox"]) == 0
    out = capsys.readouterr().out
    assert "Needs you\n  1. billing asks to run this:\n     Bash\n     {\"command\": \"rm -rf build\"}" in out
    assert "Answer: pointe approve 1, or pointe deny 1" in out
    held, reported = out.split("  2. ")
    assert "approve" not in reported.split("Working")[0].replace("Approve the branch name?", "")
    assert "Answer it in its session, or on a call." in reported
    assert "Working\n  shop" in out and "ledger: 2 turns, last at" in out and "atlas on devbox: Finished at" in out


def test_empty_groups_say_so(state, daemon, capsys):
    daemon[1]["/voice/inbox"] = ({"needs_you": [], "working": [], "since": 0, "done": []}, "")
    inbox_cli.main(["inbox"])
    out = capsys.readouterr().out
    assert out.startswith("Needs you\n  Nothing needs you.") and "Working\n  No session is working." in out
    assert "Nothing has finished since then." in out.split("Done since")[1]


def test_the_list_is_kept_0600_with_ids_and_digests_and_no_request_text(state, daemon):
    inbox_cli.main(["inbox"])
    path = state / inbox_cli.SHOWN
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    kept = path.read_text()
    assert "rm -rf" not in kept and "branch" not in kept
    assert json.loads(kept)["items"][0]["action_digest"] == "a" * 64


def test_approve_names_the_request_and_the_digest_shown(state, daemon, capsys):
    inbox_cli.main(["inbox"])
    assert inbox_cli.main(["approve", "1"]) == 0
    assert daemon[0][-1] == ("/voice/approve", {"session": "billing", "request_id": "r1", "decision": "allow",
                                                "action_digest": "a" * 64})
    assert "Approved: billing's request." in capsys.readouterr().out
    assert inbox_cli.main(["deny", "1"]) == 0 and daemon[0][-1][1]["decision"] == "deny"


def test_a_reported_item_is_never_answered_from_here(state, daemon, capsys):
    inbox_cli.main(["inbox"])
    for word in ("approve", "deny"):
        assert inbox_cli.main([word, "2"]) == 1
    assert not any(route == "/voice/approve" for route, _ in daemon[0])
    assert "not a request Pointe holds" in capsys.readouterr().err


def test_a_cut_short_request_is_denied_not_approved(state, daemon, capsys):
    daemon[1]["/voice/inbox"] = ({**INBOX, "needs_you": [{**HELD, "can_approve": False,
                                                          "why": "Cut short: not all of what runs is here. Approve it in its terminal, or deny it here."}]}, "")
    inbox_cli.main(["inbox"])
    assert "Deny: pointe deny 1" in capsys.readouterr().out
    assert inbox_cli.main(["approve", "1"]) == 1
    assert inbox_cli.main(["deny", "1"]) == 0


def test_a_refusal_says_why_and_no_list_means_run_inbox_first(state, daemon, capsys):
    assert inbox_cli.main(["approve", "1"]) == 1
    assert "Run pointe inbox" in capsys.readouterr().err
    inbox_cli.main(["inbox"])
    daemon[1]["/voice/approve"] = (None, "Pointe: that request changed: look at it again before you answer")
    assert inbox_cli.main(["approve", "1"]) == 1
    assert "Not approved. Pointe: that request changed" in capsys.readouterr().err
    assert inbox_cli.main(["approve", "x"]) == 2 and inbox_cli.main(["inbox", "--since", "25:00"]) == 2


def test_control_characters_never_reach_the_terminal_raw(state, daemon, capsys):
    daemon[1]["/voice/inbox"] = ({**INBOX, "needs_you": [{**REPORTED, "n": 1, "words": "hi\x1b[2Jthere\x07"}]}, "")
    inbox_cli.main(["inbox"])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out and "hi\\x1b[2Jthere\\x07" in out


def test_since_is_today_at_that_time_or_yesterday(monkeypatch):
    import time
    now = time.mktime((2026, 12, 6, 10, 0, 0, 0, 0, -1))
    assert inbox_cli._since("09:40", now) == now - 20 * 60
    assert inbox_cli._since("11:00", now) == now + 3600 - 86400
    assert inbox_cli._since("9h", now) is None
