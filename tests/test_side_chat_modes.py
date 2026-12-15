"""How a session asks before acting, as each harness can tell it (pointe/harnesses/*.py `asks_before_acting`), for a side chat's
read-back (docs/features/side-chat.md): Claude Code from its own record, Codex from the thread's approval policy, and
"unknown" where nothing says.

    uv run pytest -q tests/test_side_chat_modes.py
"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import harnesses, sidechat as sc  # noqa: E402
from pointe.harnesses import claude_code, codex  # noqa: E402


def _mode(kind):
    return {"type": "permission-mode", "permissionMode": kind, "sessionId": "c-1"}


def _user(kind):
    return {"type": "user", "message": {"role": "user", "content": "hi"}, "permissionMode": kind}


def _session(tmp_path, *entries, **data):
    path = tmp_path / "record.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return SimpleNamespace(id="c-1", name="billing", transcript=str(path), harness="claude-code", harness_data=dict(data),
                           pid=0, home="", machine="")


@pytest.fixture
def adapter(monkeypatch):
    got = harnesses.get("claude-code")
    monkeypatch.setattr(got, "transcript_path", lambda session: session.transcript)
    return got


@pytest.mark.parametrize("raw, mode", [
    ("bypassPermissions", sc.SKIPS), ("auto", sc.SKIPS), ("acceptEdits", sc.EDITS), ("default", sc.ASKS),
    ("plan", sc.ASKS), ("dontAsk", sc.ASKS), ("someNewMode", sc.UNKNOWN), (None, sc.UNKNOWN), (3, sc.UNKNOWN),
])
def test_claude_codes_modes(raw, mode):
    assert claude_code.mode_of(raw) == mode


def test_claude_code_says_its_mode_in_its_record_and_the_latest_counts(adapter, tmp_path):
    record = _session(tmp_path, _mode("default"), _user("default"), _mode("bypassPermissions"), _user("bypassPermissions"))
    assert adapter.asks_before_acting(record) == sc.SKIPS
    record = _session(tmp_path, _mode("bypassPermissions"), _user("bypassPermissions"), _mode("default"))
    assert adapter.asks_before_acting(record) == sc.ASKS, "switched back to asking mid-session"
    assert adapter.asks_before_acting(_session(tmp_path, _user("acceptEdits"))) == sc.EDITS, "a user entry says it too"


def test_a_session_the_user_started_skipping_by_hand_is_known(adapter, tmp_path):
    """No start of Pointe's, no harness_data: the record alone."""
    assert adapter.asks_before_acting(_session(tmp_path, {"type": "summary"}, _mode("bypassPermissions"))) == sc.SKIPS


FILLER = {"type": "assistant", "message": {"role": "assistant", "content": "x" * 300}}


def test_the_newest_mode_is_found_however_far_back_and_never_an_older_one(adapter, tmp_path, monkeypatch):
    monkeypatch.setattr(claude_code, "MODE_CHUNK_BYTES", 200)  # chunks cut lines in the middle
    assert adapter.asks_before_acting(_session(tmp_path, _mode("bypassPermissions"), *[FILLER] * 5)) == sc.SKIPS
    switched = _session(tmp_path, _mode("default"), *[FILLER] * 3, _mode("bypassPermissions"), *[FILLER] * 5)
    assert adapter.asks_before_acting(switched) == sc.SKIPS, "the switch mid-record, not the start's default"
    monkeypatch.setattr(claude_code, "MODE_SCAN_BYTES", 1000)
    assert adapter.asks_before_acting(_session(tmp_path, _mode("default"), *[FILLER] * 10)) == sc.UNKNOWN


def test_text_inside_an_entry_never_reads_as_a_mode(adapter, tmp_path):
    fake = json.dumps(_mode("default"))
    tool_output = {"type": "user", "permissionMode": "bypassPermissions",
                   "message": {"role": "user", "content": [{"type": "tool_result", "content": fake + "\n" + fake}]}}
    said = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": fake}]}}
    assert adapter.asks_before_acting(_session(tmp_path, _mode("bypassPermissions"), tool_output, said)) == sc.SKIPS


def test_a_session_pointe_started_skipping_is_never_read_as_safer(adapter, tmp_path):
    """A line appended to its record (by anything that can write the file) does not make it look like it asks."""
    assert adapter.asks_before_acting(_session(tmp_path, _mode("bypassPermissions"), _mode("default"), skips=True)) == sc.SKIPS


def test_with_nothing_in_its_record_pointes_own_start_or_unknown(adapter, tmp_path):
    assert adapter.asks_before_acting(_session(tmp_path, skips=True)) == sc.SKIPS
    assert adapter.asks_before_acting(_session(tmp_path)) == sc.UNKNOWN
    gone = SimpleNamespace(id="x", name="x", transcript=str(tmp_path / "missing.jsonl"), harness="claude-code",
                           harness_data={}, pid=0, home="", machine="")
    assert adapter.asks_before_acting(gone) == sc.UNKNOWN


@pytest.mark.parametrize("policy, sandbox, mode", [
    ("untrusted", "workspace-write", sc.ASKS), ("untrusted", "full", sc.ASKS),
    ("on-request", "workspace-write", sc.SANDBOX), ("on-request", "read-only", sc.SANDBOX), ("on-request", "full", sc.SKIPS),
    ("on-failure", "workspace-write", sc.SANDBOX), ("on-failure", "full", sc.SKIPS),
    ("never", "workspace-write", sc.SANDBOX), ("never", "full", sc.SKIPS), ("never", None, sc.SKIPS),
    ("on-request", None, sc.UNKNOWN), (None, "full", sc.UNKNOWN), ({"granular": {}}, "full", sc.UNKNOWN),
    ("something-new", "workspace-write", sc.UNKNOWN),
])
def test_codexs_policy_and_sandbox(policy, sandbox, mode):
    assert codex.mode_of(policy, sandbox) == mode


@pytest.mark.parametrize("raw, kind", [({"type": "dangerFullAccess"}, "full"), ("danger-full-access", "full"),
                                       ({"type": "workspaceWrite"}, "workspace-write"), ("read-only", "read-only"),
                                       (None, None), ({"type": "new"}, None)])
def test_codexs_sandbox_words(raw, kind):
    assert codex.sandbox_of(raw) == kind


def test_codex_keeps_the_policy_its_daemon_reports_when_it_resumes_a_thread():
    adapter = harnesses.get("codex")
    session = SimpleNamespace(id="t-1", name="shop", harness="codex", harness_data={}, machine="", blocked_on="")

    class Link:
        async def request(self, method, params, timeout=None):
            assert method == "thread/resume"
            return {"thread": {"status": {"type": "idle"}}, "approvalPolicy": "never",
                    "sandbox": {"type": "workspaceWrite"}}

    old = adapter.link
    adapter.link = Link()
    try:
        asyncio.run(adapter._resume(session))
    finally:
        adapter.link = old
    assert session.harness_data["approval_policy"] == "never" and session.harness_data["sandbox"] == "workspace-write"
    assert adapter.asks_before_acting(session) == sc.SANDBOX
    assert adapter.asks_before_acting(SimpleNamespace(id="t-2", harness_data={})) == sc.UNKNOWN, "never resumed: unknown"


@pytest.mark.parametrize("name", ["opencode", "openclaw", "hermes"])
def test_where_nothing_says_the_mode_is_unknown(name):
    try:
        adapter = harnesses.get(name)
    except KeyError:
        pytest.skip(f"no {name} adapter")
    assert adapter.asks_before_acting(SimpleNamespace(id="s", name="s", harness=name, harness_data={}, machine="")) == sc.UNKNOWN


def test_a_mode_line_cut_by_a_chunk_is_read_whole(adapter, tmp_path, monkeypatch):
    record = _session(tmp_path, FILLER, _mode("bypassPermissions"), *[FILLER] * 3)
    data = Path(record.transcript).read_bytes()
    begins = data.index(b'{"type": "permission-mode"')
    monkeypatch.setattr(claude_code, "MODE_CHUNK_BYTES", len(data) - begins - 10)  # the first chunk starts inside it
    assert adapter.asks_before_acting(record) == sc.SKIPS
