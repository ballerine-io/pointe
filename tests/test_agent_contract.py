"""What the daemon and the iPhone app must do alike for an OpenClaw agent (tests/fixtures/agent_contract.json): the
address rule, the names, the conversation key, the device identity and its signature, and the words that ask for the
approval. This file runs each case on the daemon's code; AgentContractTests.swift runs the same file on the app's."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pointe import agents  # noqa: E402
from pointe.harnesses import openclaw  # noqa: E402
from pointe.harnesses.openclaw_device import Identity, payload  # noqa: E402

CONTRACT = json.loads((ROOT / "tests" / "fixtures" / "agent_contract.json").read_text())
SWIFT = (ROOT / "apps" / "PointeKit" / "Tests" / "PointeUIUnitTests" / "AgentContractTests.swift")


@pytest.mark.parametrize("case", CONTRACT["addresses"], ids=lambda c: c["typed"])
def test_an_address(case):
    url = agents.normalized(case["typed"])
    assert (url, agents.url_problem(url)) == (case["url"], case["problem"])
    if case["problem"] is None:
        assert openclaw.ws_url(url) == case["socket"]


@pytest.mark.parametrize("case", CONTRACT["names"], ids=lambda c: repr(c["name"]))
def test_a_name(case):
    assert agents.name_problem(case["name"]) == case["problem"]


@pytest.mark.parametrize("case", CONTRACT["conversations"], ids=lambda c: c["key"])
def test_a_conversation_is_named_after_the_person(case):
    class Session:
        id = "agent-mika"

    own = openclaw.OpenClaw.own_conversation(case["person"])
    agent = agents.Agent(name="mika", kind="openclaw", url="https://agent.example.com", agent=case["agent"], conversation=own)
    assert (own, openclaw.OpenClaw.key(Session, agent)) == (case["conversation"], case["key"])


def test_the_person_id_has_the_form_the_contract_uses(tmp_path):
    made = agents.person_id(tmp_path)
    assert all(re.fullmatch(r"[0-9a-f]{32}", p) for p in [made, *(c["person"] for c in CONTRACT["conversations"])])


@pytest.mark.parametrize("case", CONTRACT["signatures"], ids=lambda c: f"{c['client']['platform']}-{c['token']}")
def test_a_signature(case):
    me = Identity(CONTRACT["identity"]["seed"])
    assert (me.public_key, me.device_id) == (CONTRACT["identity"]["publicKey"], CONTRACT["identity"]["deviceId"])
    signed = payload(device_id=me.device_id, client=case["client"], role=case["role"], scopes=case["scopes"],
                     token=case["token"], nonce=case["nonce"], signed_at=case["signedAt"])
    assert (signed, me.sign(signed)) == (case["payload"], case["signature"])


def test_the_phone_is_one_of_openclaws_third_party_clients_and_asks_for_read_and_write_only():
    phones = [c for c in CONTRACT["signatures"] if c["client"]["platform"].lower() == "ios"]
    assert phones
    for case in phones:
        assert (case["client"]["id"], case["client"]["mode"]) == (openclaw.CLIENT["id"], openclaw.CLIENT["mode"])
        assert case["scopes"] == ["operator.read", "operator.write"]


def test_the_words_that_ask_for_the_approval_hold_no_secret_and_only_a_request_id_in_the_command():
    for case in CONTRACT["approvals"]:
        assert case["device"][:12] in case["text"] and case["device"] not in case["text"]
        command = re.search(r"^openclaw devices approve (\S+)$", case["text"], flags=re.M)  # a line to copy whole
        if re.fullmatch(r"[A-Za-z0-9-]{1,64}", case["request"]):
            assert command and command.group(1) == case["request"]
        else:
            assert command is None and case["request"] not in case["text"], "never a gateway's words in a command"


def test_the_lines_the_app_takes_hold_only_what_the_daemon_takes_and_no_refusal_says_a_secret():
    """Only the app reads `pointe://agent/openclaw?…` lines; what comes out of one must pass the daemon's own rules."""
    for case in CONTRACT["lines"]:
        for agent in case["agents"]:
            assert agents.name_problem(agent["name"]) is None and agents.url_problem(agent["url"]) is None, agent
        assert "made-up" not in json.dumps([case["agents"], case["refused"]]), case["text"]


def test_the_app_runs_every_part_of_the_contract():
    swift = SWIFT.read_text()
    missing = [part for part in CONTRACT if part != "about" and f"contract.{part}" not in swift]
    assert not missing, f"AgentContractTests.swift does not run {missing}"
