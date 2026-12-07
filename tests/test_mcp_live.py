"""`pointe mcp` end to end: the real `bin/pointe mcp` process, as an agent starts it, against a real Pointe process on
its own state folder and ports (tests/fleet.py; no model, no vendor). A question opens in the attention store and on
the status, a screen's answer reaches the agent, a timeout comes back as "No answer", and a question that says
"approve" is refused. Slow: CI runs it with --runslow.

uv run pytest -q --runslow tests/test_mcp_live.py
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleet import Daemon, until  # noqa: E402

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def pointe(tmp_path_factory):
    daemon = Daemon(tmp_path_factory.mktemp("mcp-live"), "studio", "Avi")
    daemon.start()
    (daemon.state / "daemon.pid").write_text(str(daemon.proc.pid))  # bin/voice-daemon writes it; voice-ours reads it
    yield daemon
    daemon.stop()


class Agent:
    """An MCP client on `bin/pointe mcp`'s stdin and stdout."""

    def __init__(self, daemon, client="codex-mcp-client"):
        env = {**os.environ, "CLAUDE_VOICE_STATE": str(daemon.state), "CLAUDE_VOICE_DAEMON_PORT": str(daemon.port)}
        self.process = subprocess.Popen([str(ROOT / "bin" / "pointe"), "mcp"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                        cwd=daemon.state.parent)
        self.replies: dict = {}
        threading.Thread(target=self._read, daemon=True).start()
        self.send({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                   "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": client, "version": "1"}}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert self.reply(0)["result"]["protocolVersion"] == "2025-06-18"

    def _read(self):
        for line in self.process.stdout:
            message = json.loads(line)
            self.replies[message.get("id")] = message

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def call(self, rid, name, arguments):
        self.send({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": arguments}})

    def reply(self, rid, timeout=30.0):
        return until(f"the reply to {rid}", lambda: self.replies.get(rid), timeout)

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=30)


def waiting(daemon):
    return [a for a in daemon.status()["attention"] if a.get("ask")]


def test_a_question_waits_in_pointe_and_a_screens_answer_reaches_the_agent(pointe):
    agent = Agent(pointe)
    agent.call(1, "ask_human", {"question": "Run the migration on staging first?", "options": ["yes, staging", "no"]})
    (shown,) = until("the question on the status", lambda: waiting(pointe))
    events = [json.loads(line) for line in (pointe.state / "attention.jsonl").read_text().splitlines()]
    opened = next(e for e in events if e["type"] == "opened" and e["item"]["id"] == shown["item"])
    assert (opened["item"]["trust"], opened["item"]["kind"], opened["item"]["source"]) == ("reported", "question", "agent")
    assert "migration" not in (pointe.state / "attention.jsonl").read_text()  # the agent's words never on disk
    assert shown["title"].startswith("Codex in ") and not any(
        "approv" in str(v).lower() for v in (shown["title"], shown["body"], shown["text"]))
    pointe.post("/voice/ask/answer", {"id": shown["ask"]["id"], "action_digest": shown["action_digest"],
                                      "option": "yes, staging"})
    result = agent.reply(1)["result"]
    assert result["content"][0]["text"].endswith("] yes, staging")
    assert result["structuredContent"] == {"answered": True, "answer": "yes, staging", "via": "cli",
                                           "option": "yes, staging"}
    assert waiting(pointe) == []
    agent.close()


def test_a_timeout_is_no_answer_and_the_item_expires(pointe):
    agent = Agent(pointe, client="claude-code")
    started = time.time()
    agent.call(2, "ask_human", {"question": "Which region?", "timeout_seconds": 2})
    result = agent.reply(2, timeout=40)["result"]
    assert result["content"][0]["text"].startswith("No answer: nobody answered in time")
    assert time.time() - started < 30
    events = [json.loads(line) for line in (pointe.state / "attention.jsonl").read_text().splitlines()]
    assert any(e["type"] == "closed" and e["state"] == "expired" for e in events)
    agent.close()


def test_the_agent_leaving_withdraws_its_question(pointe):
    agent = Agent(pointe)
    agent.call(3, "ask_human", {"question": "Keep the old branch?"})
    until("the question on the status", lambda: waiting(pointe))
    agent.close()
    assert waiting(pointe) == []


def test_approve_is_refused_and_a_notice_returns_at_once(pointe):
    agent = Agent(pointe)
    agent.call(4, "ask_human", {"question": "Approve dropping the table?"})
    refused = agent.reply(4)["result"]
    assert refused["isError"] is True and "not approvals" in refused["content"][0]["text"]
    agent.call(5, "notify_human", {"text": "The nightly build is green."})
    assert agent.reply(5)["result"]["structuredContent"] == {"delivered": True}
    (notice,) = waiting(pointe)
    assert notice["title"].endswith("tells you") and notice["ask"]["notice"] is True
    agent.close()
