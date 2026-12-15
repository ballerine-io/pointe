"""`pointe inbox`, `pointe approve <n>`, `pointe deny <n>` (pointe/inbox_cli.py; docs/features/inbox.md): the words, the
list kept for approve, and that an answer names the request and the digest the list showed, and never approves
something an agent only reported."""

import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import inbox, inbox_cli  # noqa: E402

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
    monkeypatch.setattr(inbox_cli, "_typed", lambda: True)  # typed in a terminal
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


def test_approve_needs_a_terminal_and_deny_does_not(state, daemon, monkeypatch, capsys):
    """An agent's shell tool has no terminal on its input: `pointe approve` refuses it, so an agent cannot approve its own
    request with one easy command. A deny takes nothing away."""
    inbox_cli.main(["inbox"])
    monkeypatch.setattr(inbox_cli, "_typed", lambda: False)
    assert inbox_cli.main(["approve", "1"]) == 1
    assert not any(route == "/voice/approve" for route, _ in daemon[0])
    assert "pointe approve needs a terminal" in capsys.readouterr().err
    assert inbox_cli.main(["deny", "1"]) == 0 and daemon[0][-1][1]["decision"] == "deny"
    assert inbox_cli.main(["inbox"]) == 0


def test_approve_from_a_pipe_is_refused_through_the_real_command(state, tmp_path):
    """The real stdin check, not the test's stand-in: stdin from a pipe."""
    (state / inbox_cli.SHOWN).write_text(json.dumps({"items": [{k: HELD.get(k) for k in (
        "n", "kind", "trust", "session", "request_id", "action_digest", "can_approve", "can_deny", "why")}]}))
    got = subprocess.run([sys.executable, "-I", str(Path(inbox_cli.__file__)), "approve", "1"], input="", text=True,
                         capture_output=True, env={**os.environ, "CLAUDE_VOICE_STATE": str(state)})
    assert got.returncode == 1 and "needs a terminal" in got.stderr


def test_a_held_row_with_no_request_text_leaves_no_blank_line(state, daemon, capsys):
    daemon[1]["/voice/inbox"] = ({**INBOX, "needs_you": [{**HELD, "request": ""}]}, "")
    inbox_cli.main(["inbox"])
    out = capsys.readouterr().out
    assert "asks to run this:\n     Its note:" in out and "\n     \n" not in out


CLI_MODULES = ["inbox_cli.py", "inbox.py", "childenv.py"]  # what `pointe inbox` imports, with python3 -I


def test_what_the_command_imports_parses_as_python_3_9():
    """bin/pointe runs it with the Mac's own python3, 3.9: no newer syntax, and no `X | None` evaluated at run time."""
    root = Path(inbox_cli.__file__).parent
    for name in CLI_MODULES:
        text = (root / name).read_text()
        tree = ast.parse(text, feature_version=(3, 9))
        future = any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
                     for n in tree.body)
        unions = [n for n in ast.walk(tree) if isinstance(n, (ast.arg, ast.FunctionDef, ast.AnnAssign))
                  and any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr)
                          for a in (getattr(n, "annotation", None), getattr(n, "returns", None)) if a is not None
                          for x in ast.walk(a))]
        assert future or not unions, f"{name}: `X | Y` in an annotation needs `from __future__ import annotations`"


@pytest.mark.skipif(not shutil.which("python3.9") and not (Path("/usr/bin/python3").exists() and subprocess.run(
    ["/usr/bin/python3", "-c", "import sys; assert sys.version_info[:2] == (3, 9)"], capture_output=True).returncode == 0),
    reason="no python 3.9 here")
def test_the_command_runs_on_python_3_9(state):
    py = shutil.which("python3.9") or "/usr/bin/python3"
    got = subprocess.run([py, "-I", str(Path(inbox_cli.__file__)), "approve", "x"], capture_output=True, text=True,
                         env={**os.environ, "CLAUDE_VOICE_STATE": str(state)})
    assert got.returncode == 2 and "usage: pointe approve" in got.stderr, got.stderr
    got = subprocess.run([py, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pointe import inbox_cli, inbox, childenv; "
                          "print(inbox_cli.render({'needs_you': [], 'working': [], 'since': 0, 'done': []}))",
                          str(Path(inbox_cli.__file__).parent.parent)], capture_output=True, text=True)
    assert got.returncode == 0 and "Nothing needs you." in got.stdout, got.stderr


def test_since_with_a_time_says_it_takes_none_and_where_a_time_goes(monkeypatch, capsys):
    """`pointe since 14:00` answered with the inbox's usage line."""
    monkeypatch.setattr(inbox_cli, "_ask", lambda route, body=None: pytest.fail("nothing is asked"))
    assert inbox_cli.main(["since", "14:00"]) == 2
    err = capsys.readouterr().err
    assert "takes no time" in err and "pointe inbox --since 14:00" in err and "usage" not in err, err


ROOT = Path(__file__).resolve().parents[1]


def _since_copy() -> tuple[str, str]:
    """The page's title and lede for Since (ui_since.html SINCE_COPY): the words every other surface uses."""
    import re

    page = (ROOT / "pointe" / "ui_since.html").read_text()
    return tuple(re.search(rf"{key}: '([^']+)'", page).group(1) for key in ("title", "lede"))


def test_since_reads_the_same_in_the_cli_and_the_docs_as_on_the_page():
    """One title and one lede: the CLI and the docs said "what happened since you were last here", the page "What you
    sent and approved, and what your sessions did."."""
    import subprocess

    title, lede = _since_copy()
    usage = subprocess.run([str(ROOT / "bin" / "pointe"), "since", "--help"], capture_output=True, text=True,
                           timeout=30).stdout
    help_ = subprocess.run([str(ROOT / "bin" / "pointe"), "help"], capture_output=True, text=True, timeout=30).stdout
    since_help = next(line for line in help_.splitlines() if "pointe since" in line)
    docs = ROOT / "docs" / "features"
    section = (docs / "inbox.md").read_text().split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]
    row = next(line for line in (docs / "README.md").read_text().splitlines() if line.startswith(f"| [{title}]("))
    for where, text in (("pointe since --help", usage), ("pointe help", since_help), ("inbox.md", section),
                        ("the features table", row), ("inbox_cli", inbox_cli.__doc__)):
        assert title.lower() in text.lower() and lede.rstrip(".").lower() in text.lower(), (where, text)


def test_approve_without_a_terminal_says_what_to_do_in_plain_words(monkeypatch, capsys):
    """It said "a speed bump against an agent's shell tool, not proof that you typed it": the reason, not what to do."""
    monkeypatch.setattr(inbox_cli, "_typed", lambda: False)
    assert inbox_cli.main(["approve", "1"]) == 1
    err = capsys.readouterr().err
    assert "speed bump" not in err and "proof" not in err, err
    assert err.startswith("pointe approve needs a terminal. Type it in a terminal yourself, or approve on the page, "
                          "in the app, or in the agent's own prompt."), err


def test_a_turn_that_stopped_on_an_error_is_printed_under_needs_you_and_takes_no_approve(monkeypatch, capsys, tmp_path):
    at = time.mktime((2026, 1, 5, 10, 42, 0, 0, 0, -1))
    row = {"n": 1, "kind": "failed", "trust": "reported", "item": "0a1b", "action_digest": "ab" * 32, "session": "billing",
           "title": "billing's last turn failed", "words": "Open Pointe to reply.", "at": at, "can_approve": False, "can_deny": False}
    view = {"needs_you": [row, {**row, "n": 2, "title": "a\x1b[2J's last turn failed"}], "working": [], "since": at - 60, "done": []}
    assert inbox_cli.render(view).split("\n")[:7] == [
        "Needs you", "  1. billing's last turn failed", "     Stopped on an error at 10:42",
        "     Answer it in its session, or on a call.", "  2. a\\x1b[2J's last turn failed",
        "     Stopped on an error at 10:42", "     Answer it in its session, or on a call."]
    assert inbox_cli.render(view).endswith(inbox.COPY["nothing_done"])
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path))
    monkeypatch.setattr(inbox_cli, "_typed", lambda: True)
    monkeypatch.setattr(inbox_cli, "_ask", lambda *a: pytest.fail("nothing is asked of Pointe"))
    inbox_cli._keep(view)
    for word in ("approve", "deny"):
        assert inbox_cli.main([word, "1"]) == 1
        assert "is not a request Pointe holds" in capsys.readouterr().err
