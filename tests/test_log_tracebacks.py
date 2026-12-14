"""loguru's default sink prints every frame's local variables under a traceback (`diagnose`): an `api_key`, a WebSocket
URL with `?key=`. daemon.log and node.log hold what that sink writes, and /pointe:voice shows their last lines in a
transcript on a failure. The daemon and the node replace it, and every sink Pointe adds has diagnose off."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SECRET = "synthetic-local-variable-secret-0123"

PROBE = """
import sys
sys.path.insert(0, sys.argv[1])
import {module}
from loguru import logger

def call_vendor():
    api_key = "{secret}"
    raise ValueError("refused" + api_key[:0])  # the line names the variable, as a real call would

try:
    call_vendor()
except ValueError:
    logger.exception("the vendor refused")
"""


@pytest.mark.parametrize("module", ["daemon", "node"])
def test_a_logged_exception_shows_no_local_variable(module, tmp_path):
    (tmp_path / "token").write_text("synthetic-token")
    probe = tmp_path / "probe.py"  # a file: diagnose annotates only source it can read
    probe.write_text(PROBE.format(module=module, secret=SECRET))
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(tmp_path),
           "ORT_DISABLE_TELEMETRY": "1"}
    got = subprocess.run([sys.executable, "-I", str(probe), str(ROOT / "pointe")], env=env,
                         capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert "the vendor refused" in got.stderr and "ValueError: refused" in got.stderr, got.stderr[-2000:]
    assert SECRET not in got.stderr, "a local variable's value reached the log"


def test_every_sink_pointe_adds_has_diagnose_off():
    bad = []
    paths = sorted([*ROOT.glob("pointe/*.py"), *ROOT.glob("pointe/harnesses/*.py"), *ROOT.glob("pointe/api/*.py")])
    assert len(paths) > 50, "the daemon's modules"
    for path in paths:
        for call in ast.walk(ast.parse(path.read_text())):
            if isinstance(call, ast.Call) and ast.unparse(call.func) == "logger.add":
                kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
                if kw.get("diagnose") != "False":
                    bad.append(f"{path.name}:{call.lineno}")
    assert not bad, "logger.add(..., diagnose=False):\n" + "\n".join(bad)


def test_a_key_the_daemon_holds_is_masked_in_every_log_line(tmp_path, monkeypatch):
    """A vendor's error or a library's debug line that carries a key (or the page key in an address) must not reach
    daemon.log or the journal: /pointe:voice shows daemon.log's last lines in a transcript on a failure."""
    from loguru import logger

    from pointe import daemon
    from pointe import vendors

    key = "synthetic-vendor-key-9f8e7d6c5b4a3210"
    monkeypatch.setitem(vendors._found, "gemini", ("pointe.gemini-api-key", key))
    monkeypatch.setattr(daemon, "JOURNAL", tmp_path / "journal.jsonl")
    monkeypatch.setattr(daemon, "_journal_sink", None)
    daemon._start_journal()
    lines = []
    sink = logger.add(lambda m: lines.append(m.record["message"]), level="DEBUG", diagnose=False)
    try:
        as_daemon = logger.patch(lambda r: r.update(name="pointe.daemon"))  # the journal keeps the daemon's own lines
        as_daemon.info(f"gemini refused wss://example.invalid/ws?key={key}")
        logger.debug(f"a library's request: key={key} page={daemon.PAGE_KEY}")
    finally:
        logger.remove(sink)
    journal = (tmp_path / "journal.jsonl").read_text()
    assert "gemini refused" in journal and len(lines) == 2
    for text in [journal, *lines]:
        assert key not in text and daemon.PAGE_KEY not in text, text
    assert "?key=[key]" in lines[0]



def test_a_key_in_an_exceptions_text_is_masked_in_its_traceback_too(monkeypatch):
    """A logged exception's text is written under its line (an aiohttp error names the URL it asked, with `?key=`), and
    so is each exception before it in the chain: masked there as in the line, the exception types still shown, and the
    caller's own exception left as it was."""
    from loguru import logger

    from pointe import daemon
    from pointe import vendors

    key = "synthetic-vendor-key-0a1b2c3d4e5f6789"
    monkeypatch.setitem(vendors._found, "gemini", ("pointe.gemini-api-key", key))
    lines, daemon_logger = [], logger.patch(daemon._patch_record)  # as logger.configure(patcher=) does in the daemon
    sink = logger.add(lambda m: lines.append(str(m)), format="{message}", level="DEBUG", diagnose=False, backtrace=False)
    try:
        try:
            try:
                raise ConnectionError(f"GET https://example.invalid/upload?key={key}")
            except ConnectionError as first:
                raise RuntimeError(f"the upload failed ({key[:12]}... is {key})") from first
        except RuntimeError as e:
            caught = e
            daemon_logger.exception("upload failed")
    finally:
        logger.remove(sink)
    assert len(lines) == 1 and "upload failed" in lines[0]
    assert key not in lines[0] and "?key=[key]" in lines[0], lines[0]
    assert "RuntimeError: the upload failed" in lines[0] and "ConnectionError: GET" in lines[0], lines[0]
    assert key in str(caught) and key in str(caught.__cause__), "the exception the code holds is not changed"


def test_an_exception_with_no_key_reaches_the_log_as_it_was():
    from loguru import logger

    from pointe import daemon

    seen, daemon_logger = [], logger.patch(daemon._patch_record)
    sink = logger.add(lambda m: seen.append(m.record["exception"].value), level="DEBUG", diagnose=False, backtrace=False)
    try:
        try:
            raise ValueError("nothing to hide here")
        except ValueError as e:
            raised = e
            daemon_logger.exception("plain")
    finally:
        logger.remove(sink)
    assert seen == [raised]


def _logged(make):
    from loguru import logger

    from pointe import daemon

    lines, daemon_logger = [], logger.patch(daemon._patch_record)
    sink = logger.add(lambda m: lines.append(str(m)), format="{message}", level="DEBUG", diagnose=False, backtrace=False)
    try:
        try:
            make()
        except BaseException:  # noqa: BLE001
            daemon_logger.exception("it failed")
    finally:
        logger.remove(sink)
    return lines[0]


KEY = "synthetic-vendor-key-7766554433221100"


def _group():
    raise ExceptionGroup("tasks failed", [ConnectionError(f"GET /x?key={KEY}"), ValueError("plain")])


def _deep():
    def down(n):
        if n == 0:
            raise ConnectionError(f"GET /x?key={KEY}")
        try:
            down(n - 1)
        except Exception as e:
            raise RuntimeError(f"level {n}") from e
    down(12)


def _noted():
    e = ValueError("plain")
    e.add_note(f"asked /x?key={KEY}")
    raise e


class _Unreadable(Exception):
    def __str__(self):
        raise RuntimeError("no text")


def _unreadable():
    try:
        raise ConnectionError(f"GET /x?key={KEY}")
    except ConnectionError as e:
        raise _Unreadable() from e


def _looped():
    a, b = RuntimeError(f"a {KEY}"), RuntimeError("b")
    a.__cause__, b.__cause__ = b, a
    raise a


@pytest.mark.parametrize("make", [_group, _deep, _noted, _unreadable, _looped], ids=lambda f: f.__name__.strip("_"))
def test_a_key_is_masked_in_a_groups_members_a_long_chain_notes_and_around_a_broken_text(make, monkeypatch):
    from pointe import vendors

    monkeypatch.setitem(vendors._found, "gemini", ("pointe.gemini-api-key", KEY))
    line = _logged(make)
    assert KEY not in line and "[key]" in line, line
    if make is _group:
        assert "ConnectionError: GET /x?key=[key]" in line and "ValueError: plain" in line, line


def _very_long():
    error = None
    for n in range(3000):
        nxt = RuntimeError(f"link {n}")
        nxt.__cause__ = error
        error = nxt
    raise error


def test_a_chain_too_long_to_walk_is_logged_without_it_and_never_fails_the_log_call():
    line = _logged(_very_long)
    assert line.startswith("it failed") and "too long to show" in line, line[:300]
