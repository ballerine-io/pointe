"""`pointe when <session> --tell-me` and `pointe handoffs` (pointe/handoffs_cli.py). An agent's shell tool has no
terminal on its input: it is refused before anything reaches Pointe. From a terminal it is still only a proposal, which a
screen confirms (the route's rule, tests/test_handoffs_api.py)."""

import subprocess
import sys
from pathlib import Path

import pytest

import handoffs_cli

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def asked(monkeypatch):
    calls = []

    def ask(route, body=None):
        calls.append((route, body))
        if route == "/voice/handoffs/tell":
            return {"kind": "proposed", "say": 'A command line asked me to watch "billing". Confirm it on Pointe\'s page.',
                    "id": "p-1"}, ""
        if route == "/voice/handoffs/cancel":
            return {"kind": "canceled", "say": 'I stopped watching "billing".'}, ""
        return {"watching": [{"name": "billing", "said": '"billing"', "since": 1796900000.0, "how": "voice",
                              "expires_at": 1796943200.0},
                             {"name": "Pointe: approve the push", "said": '"shop" (started 14:02)', "since": 1796900000.0,
                              "how": "page", "expires_at": 1796943200.0}],
                "proposals": [{"name": "docs", "said": '"docs"', "at": 1796900100.0}],
                "outcomes": [{"title": '"shop" finished', "at": 1796900200.0}], "changed_outside": False}, ""

    monkeypatch.setattr(handoffs_cli, "_ask", ask)
    return calls


def test_an_agents_shell_is_refused_before_anything_is_asked(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    assert handoffs_cli.main(["when", "billing", "--tell-me"]) == 1
    assert asked == []
    assert "needs a terminal" in capsys.readouterr().err


def test_from_a_terminal_it_proposes_and_says_where_to_confirm(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["when", "billing", "codex", "--tell-me"]) == 0
    assert asked == [("/voice/handoffs/tell", {"session": "billing codex"})]
    out = capsys.readouterr().out
    assert "Confirm it on Pointe's page" in out


@pytest.mark.parametrize("argv", [["when"], ["when", "--tell-me"], ["when", "billing", "--send", "docs"], ["watch", "stop"],
                                  ["watch", "billing", "--send", "docs"]])
def test_usage(asked, monkeypatch, argv):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(argv) == 2 and asked == []


def test_the_list(asked, capsys):
    assert handoffs_cli.main(["handoffs"]) == 0
    out = capsys.readouterr().out
    assert "Watching" in out and '"billing": since' in out and '"docs"' in out and '"shop" finished' in out
    assert '"shop" (started 14:02): since' in out and "approve" not in out  # a terminal: Pointe's own names only


def test_cancel_is_refused_without_a_terminal_too(asked, monkeypatch, capsys):
    """An agent's shell could take your watch away unseen: the same speed bump as `pointe when`, and a cancel that is not
    from a screen leaves an inbox item besides (tests/test_handoffs_api.py)."""
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    assert handoffs_cli.main(["handoffs", "cancel", "billing"]) == 1
    assert asked == [] and "needs a terminal" in capsys.readouterr().err


def test_cancel_from_a_terminal(asked, monkeypatch):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["handoffs", "cancel", "billing"]) == 0
    assert asked == [("/voice/handoffs/cancel", {"session": "billing"})]


def test_a_name_with_an_escape_is_never_written_raw_to_the_terminal(monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_ask", lambda route, body=None: ({"watching": [{"said": "bill\x1b[2Jing", "since": 0,
                                                                                      "how": "page", "expires_at": 0}],
                                                                         "proposals": [], "outcomes": []}, ""))
    handoffs_cli.main(["handoffs"])
    assert "\x1b" not in capsys.readouterr().out


def test_it_runs_on_the_systems_python_with_the_standard_library_only():
    got = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "handoffs_cli.py"), "when"], capture_output=True,
                         text=True, timeout=30)
    assert got.returncode == 2 and "usage" in got.stderr and "pointe watch" in got.stderr


def test_watch_proposes_and_says_where_to_confirm(asked, monkeypatch, capsys):
    """One name for the feature: `pointe watch <session>` (the flag `pointe when` needed is gone)."""
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["watch", "billing", "codex"]) == 0
    assert asked == [("/voice/handoffs/tell", {"session": "billing codex"})]
    said = capsys.readouterr()
    assert "Confirm it on Pointe's page" in said.out and said.err == ""


def test_watch_list_says_what_each_part_is_and_never_armed(asked, capsys):
    for argv in (["watch", "list"], ["watch"]):
        assert handoffs_cli.main(argv) == 0
        out = capsys.readouterr().out
        assert "Armed" not in out and "armed" not in out, out
        lines = out.splitlines()
        assert lines[0].startswith("Watching: Pointe tells you when"), out
        assert '  "billing": since ' in out and '"shop" (started 14:02): since ' in out, out
        assert any(line.startswith("Waiting for you to confirm on Pointe's page") for line in lines), out
        assert any(line.startswith("Told you") for line in lines) and '"shop" finished' in out, out


def test_watch_stop_stops_from_a_terminal_only(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    assert handoffs_cli.main(["watch", "stop", "billing"]) == 1 and asked == []
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["watch", "stop", "billing"]) == 0
    assert asked == [("/voice/handoffs/cancel", {"session": "billing"})]


@pytest.mark.parametrize("argv, new", [(["when", "billing", "--tell-me"], "pointe watch billing"),
                                       (["when", "billing"], "pointe watch billing"),
                                       (["handoffs"], "pointe watch list"),
                                       (["handoffs", "cancel", "billing"], "pointe watch stop billing")])
def test_the_old_names_still_work_and_say_the_new_one_once(asked, monkeypatch, capsys, argv, new):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(argv) == 0
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and f"is now {new}" in err, err


def test_a_refusal_without_a_terminal_says_what_to_do_in_plain_words(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    handoffs_cli.main(["watch", "billing"])
    err = capsys.readouterr().err
    assert "speed bump" not in err and "proof" not in err, err
    assert "Type it in a terminal yourself, or use the page, the Mac app or your voice." in err, err


def test_one_spelling_of_stopped(monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    monkeypatch.setattr(handoffs_cli, "_ask", lambda route, body=None: (None, "Pointe did not answer."))
    assert handoffs_cli.main(["watch", "stop", "billing"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Not stopped.") and "cancel" not in err.lower(), err


def test_the_list_reads_the_daemons_one_name_watching_only(monkeypatch, capsys):
    """The daemon's one name is `watching` (since, how): an `armed` list is not read as watches."""
    new = {"watching": [{"said": '"billing"', "since": 1796900000.0, "how": "voice", "expires_at": 1796943200.0}],
           "proposals": [], "outcomes": []}
    old = {"armed": [{"said": '"billing"', "armed_at": 1796900000.0, "armed_how": "voice", "expires_at": 1796943200.0}],
           "proposals": [], "outcomes": []}
    said = []
    for view in (new, old):
        monkeypatch.setattr(handoffs_cli, "_ask", lambda route, body=None, view=view: (view, ""))
        assert handoffs_cli.main(["watch", "list"]) == 0
        said.append(capsys.readouterr().out)
    assert '"billing": since ' in said[0] and "(asked by voice)" in said[0], said
    assert '"billing"' not in said[1] and "  No session." in said[1], said


def test_the_list_says_where_a_proposal_is_confirmed_and_who_asked(monkeypatch, capsys):
    view = {"watching": [], "outcomes": [], "proposals": [{"said": '"docs"', "at": 1796900100.0, "by": "voice"},
                                                          {"said": '"api"', "at": 1796900100.0, "by": "cli"}]}
    monkeypatch.setattr(handoffs_cli, "_ask", lambda route, body=None: (view, ""))
    assert handoffs_cli.main(["watch", "list"]) == 0
    out = capsys.readouterr().out
    assert "confirm on Pointe's page" in out and "Mac app" not in out
    assert '"docs": asked by voice' in out and '"api": asked from a command line' in out
