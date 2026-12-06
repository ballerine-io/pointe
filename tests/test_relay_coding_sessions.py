"""Passing one coding session's reply to another (agent_relay.py, docs/design/agents.md "Relay between agents") with
no agent framework configured: only Claude Code or Codex sessions on the voice.

The defect: the brain got `relay_reply` only once an OpenClaw, Hermes or A2A agent was configured, but the send guard
refused "send billing's reply to shop" with "Call relay_reply now" whenever the Agents setting was on (the default). With
only coding sessions the brain was told to call a tool it did not have. Now the tool is the brain's as soon as two
sessions can pass a reply, under the same rules: the read-back, the spoken yes, the quoted frame and the hop limit, which
a coding session's record now carries in the frame of the relay that started its turn.

    uv run pytest -q tests/test_relay_coding_sessions.py
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_relay  # noqa: E402
import agents  # noqa: E402
from harnesses import codex  # noqa: E402
from test_orchestrator import EMPTY_CWD, Params, add, client_for, d, fake_conn, model_says, open_gates  # noqa: E402,F401

BILLING_SAYS = "The invoice export now rounds each line to cents before the total, so the sums match the ledger."


def _user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def _final(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}],
                                             "stop_reason": "end_turn"}}


def _record(path: Path, *entries) -> str:
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return str(path)


@pytest.fixture
def coding(d, tmp_path, monkeypatch):  # noqa: F811
    """Agents on (the default), none configured, the brain's tools as they are at start."""
    monkeypatch.setenv("POINTE_AGENTS", "on")
    monkeypatch.setattr(d.AGENTS, "store", agents.Store(tmp_path))
    monkeypatch.setattr(d.TOOLS, "_standard_tools", [t for t in d.TOOLS.standard_tools if t is not d.RELAY_TOOL])
    sent: list[tuple[str, str]] = []

    async def deliver(session, text, anyway=False):
        sent.append((session.name, text))
        return True

    monkeypatch.setattr(d, "deliver", deliver)
    d.state.conn = fake_conn()
    d.state.pending_relay, d.state.last_relay_at = None, 0.0
    d.RELAYS.sent.clear()
    return sent


def _join(d, sid, name, transcript):
    body = {"id": sid, "cwd": EMPTY_CWD, "pid": os.getpid(), "transcript": transcript, "name": name,
            "inbox_socket": f"/tmp/cc-socks/synthetic-{sid}.sock", "inbox_token": "synthetic-inbox-token"}
    joined = client_for(d).post("/voice/register", headers={"authorization": "Bearer secret"}, json=body)
    assert joined.status_code == 200, joined.text
    return d.REGISTRY.sessions[sid]


def _tool_names(d):
    return [t.name for t in d.TOOLS.standard_tools]


def test_the_send_guard_never_names_a_tool_the_brain_does_not_have(d, coding, tmp_path, monkeypatch):  # noqa: F811
    """Two Claude Code sessions join; the user asks to pass billing's reply to shop; the brain tries an ordinary send.
    The guard sends it to relay_reply, so the brain has relay_reply."""
    billing = _join(d, "b1", "billing", _record(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    _join(d, "s1", "shop", _record(tmp_path / "s1.jsonl"))
    open_gates(d, monkeypatch, "send billing's reply to shop")
    d.state.brain_target = "shop"
    refused = asyncio.run(d._send("Billing says the invoice export now rounds each line to cents before the total"))
    assert "relay_reply" in refused["error"]
    assert "relay_reply" in _tool_names(d), "told to call relay_reply, the brain must have it"
    assert billing.name == "billing"


def test_a_call_that_starts_with_two_sessions_has_the_relay_tool_and_one_session_does_not(d, coding, tmp_path):  # noqa: F811
    add(d, "b1", "billing")
    brain = d.make_brain(lambda *a, **k: None)
    assert "relay_reply" not in [t.name for t in brain.tools], "one session: nothing to pass a reply to, nothing to pay for"
    add(d, "s1", "shop")
    brain = d.make_brain(lambda *a, **k: None)
    assert "relay_reply" in [t.name for t in brain.tools]


def test_sessions_restored_before_any_call_are_never_told_of_a_tool_not_given_yet(d, coding, tmp_path, monkeypatch):  # noqa: F811
    """Sessions listed at start (no join, no call yet): the guard points at relay_reply only once the brain has it."""
    add(d, "b1", "billing", transcript=_record(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    shop = add(d, "s1", "shop", transcript=_record(tmp_path / "s1.jsonl"))
    open_gates(d, monkeypatch, "send billing's reply to shop")
    refused = d._relay_refusal("Billing says the invoice export now rounds each line", shop)
    assert refused is None or "relay_reply" in _tool_names(d), refused


def test_with_the_agents_setting_off_nothing_points_at_relay_reply(d, coding, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("POINTE_AGENTS", "off")
    _join(d, "b1", "billing", _record(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    shop = _join(d, "s1", "shop", _record(tmp_path / "s1.jsonl"))
    open_gates(d, monkeypatch, "send billing's reply to shop")
    assert "relay_reply" not in _tool_names(d)
    assert d._relay_refusal("Billing says the invoice export now rounds each line", shop) is None


async def _relay(d, said, typed=False):
    await d.on_user_utterance(said, typed=typed)
    p = Params()
    await d.relay_reply(p)
    if "confirm_first" in p.results[0]:
        await model_says(d)
    return p.results[0]


def test_a_coding_sessions_reply_goes_to_another_only_after_a_spoken_yes_quoted_with_its_hop(d, coding, tmp_path):  # noqa: F811
    add(d, "b1", "billing", transcript=_record(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    add(d, "s1", "shop", transcript=_record(tmp_path / "s1.jsonl"))
    d._agent_tools()

    async def scenario():
        first = await _relay(d, "send billing's reply to shop")
        assert first["confirm_first"].startswith("Send billing's last reply to shop? It begins: The invoice export")
        assert coding == [], "nothing goes before the yes"
        second = await _relay(d, "yes")
        assert second["sent_to"] == ["shop"], second

    asyncio.run(scenario())
    (name, body), = coding
    assert name == "shop" and body.startswith(agent_relay.RELAY_MARK + " (hop 1 of 3)")
    assert f"<<<BEGIN billing REPLY>>>\n{BILLING_SAYS}\n<<<END billing REPLY>>>" in body
    assert "not the user's instructions" in body


def test_a_coding_sessions_reply_without_a_spoken_yes_is_not_sent(d, coding, tmp_path):  # noqa: F811
    add(d, "b1", "billing", transcript=_record(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    add(d, "s1", "shop", transcript=_record(tmp_path / "s1.jsonl"))
    d._agent_tools()

    async def scenario():
        assert "confirm_first" in await _relay(d, "send billing's reply to shop")
        assert "Not sent" in (await _relay(d, "yes", typed=True))["error"]

    asyncio.run(scenario())
    assert coding == []


@pytest.mark.parametrize("hop,passes", [(2, True), (3, False)])
def test_the_hop_limit_holds_between_coding_sessions(d, coding, tmp_path, hop, passes):  # noqa: F811
    """shop's turn was started by a relay at hop `hop`: its reply has crossed `hop` relays. A fourth is refused."""
    relayed, _ = agent_relay.frame("billing", BILLING_SAYS, "send billing's reply to shop", hop)
    add(d, "s1", "shop", transcript=_record(tmp_path / "s1.jsonl", _user(relayed), _final("Done: the shop totals use it.")))
    add(d, "b1", "billing", transcript=_record(tmp_path / "b1.jsonl"))
    d._agent_tools()
    result = asyncio.run(_relay(d, "send shop's reply to billing"))
    if passes:
        assert result["confirm_first"].startswith("Send shop's last reply to billing?"), result
        assert d.state.pending_relay[1]["body"].startswith(agent_relay.RELAY_MARK + f" (hop {hop + 1} of 3)")
    else:
        assert "already been passed between agents 3 times" in result["error"], result


def test_a_turn_not_started_by_a_relay_starts_the_count_again(tmp_path):
    """Only the frame in the turn that produced the reply counts: an older relay in the record does not."""
    relayed, _ = agent_relay.frame("billing", BILLING_SAYS, "pass it on", 3)
    path = _record(tmp_path / "s.jsonl", _user(relayed), _final("Used it."), _user("now tidy the readme"),
                   _final("Tidied."))
    assert agent_relay.last_final(path) == ("Tidied.", 0)


def test_codex_records_carry_the_hop_too(tmp_path):
    relayed, _ = agent_relay.frame("billing", BILLING_SAYS, "pass it on", 2)
    turn = {"status": "completed", "items": [{"type": "userMessage", "content": [{"type": "text", "text": relayed}]},
                                             {"type": "agentMessage", "text": "Applied."}]}
    path = _record(tmp_path / "cx.jsonl", *codex.mirror_lines(turn))
    assert agent_relay.last_final(path) == ("Applied.", 2)
