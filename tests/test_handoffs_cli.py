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
            return {"kind": "proposed", "say": 'A command line asked me to watch "billing". Confirm it on a Pointe screen.',
                    "id": "p-1"}, ""
        if route == "/voice/handoffs/cancel":
            return {"kind": "canceled", "say": 'I stopped watching "billing".'}, ""
        return {"armed": [{"name": "billing", "said": '"billing"', "armed_at": 1796900000.0, "armed_how": "voice",
                           "expires_at": 1796943200.0},
                          {"name": "Pointe: approve the push", "said": '"shop" (started 14:02)', "armed_at": 1796900000.0,
                           "armed_how": "page", "expires_at": 1796943200.0}],
                "proposals": [{"name": "docs", "said": '"docs"', "at": 1796900100.0}],
                "outcomes": [{"title": '"shop" finished', "at": 1796900200.0}], "changed_outside": False}, ""

    monkeypatch.setattr(handoffs_cli, "_ask", ask)
    return calls


def test_an_agents_shell_is_refused_before_anything_is_asked(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    assert handoffs_cli.main(["when", "billing", "--tell-me"]) == 1
    assert asked == []
    assert "not a terminal" in capsys.readouterr().err


def test_from_a_terminal_it_proposes_and_says_where_to_confirm(asked, monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["when", "billing", "codex", "--tell-me"]) == 0
    assert asked == [("/voice/handoffs/tell", {"session": "billing codex"})]
    out = capsys.readouterr().out
    assert "Confirm it on a Pointe screen" in out


@pytest.mark.parametrize("argv", [["when"], ["when", "billing"], ["when", "--tell-me"], ["when", "billing", "--send", "docs"]])
def test_usage(asked, monkeypatch, argv):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(argv) == 2 and asked == []


def test_the_list(asked, capsys):
    assert handoffs_cli.main(["handoffs"]) == 0
    out = capsys.readouterr().out
    assert "Armed" in out and '"billing": tell me' in out and '"docs"' in out and '"shop" finished' in out
    assert '"shop" (started 14:02): tell me' in out and "approve" not in out  # a terminal: Pointe's own names only


def test_cancel_is_refused_without_a_terminal_too(asked, monkeypatch, capsys):
    """An agent's shell could take your watch away unseen: the same speed bump as `pointe when`, and a cancel that is not
    from a screen leaves an inbox item besides (tests/test_handoffs_api.py)."""
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: False)
    assert handoffs_cli.main(["handoffs", "cancel", "billing"]) == 1
    assert asked == [] and "not a terminal" in capsys.readouterr().err


def test_cancel_from_a_terminal(asked, monkeypatch):
    monkeypatch.setattr(handoffs_cli, "_typed", lambda: True)
    assert handoffs_cli.main(["handoffs", "cancel", "billing"]) == 0
    assert asked == [("/voice/handoffs/cancel", {"session": "billing"})]


def test_a_name_with_an_escape_is_never_written_raw_to_the_terminal(monkeypatch, capsys):
    monkeypatch.setattr(handoffs_cli, "_ask", lambda route, body=None: ({"armed": [{"said": "bill\x1b[2Jing", "armed_at": 0,
                                                                                   "armed_how": "page", "expires_at": 0}],
                                                                         "proposals": [], "outcomes": []}, ""))
    handoffs_cli.main(["handoffs"])
    assert "\x1b" not in capsys.readouterr().out


def test_it_runs_on_the_systems_python_with_the_standard_library_only():
    got = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "handoffs_cli.py"), "when"], capture_output=True,
                         text=True, timeout=30)
    assert got.returncode == 2 and "usage" in got.stderr
