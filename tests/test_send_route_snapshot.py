"""A send goes where the words that asked for it say, whatever is said while it is checked or delivered.

The send checks (the relevance reading, a second reading, the router's classifier) take seconds. The words they routed by
were read live from state.last_utterance, which the next thing the user says replaces, and which a meeting or a challenge
rewrites without counting it as speech. "Run the unit tests." for shop went to docs because "tell docs to update the
readme" was said while it was checked. A send now routes by the words that passed its gate (daemon.Asked); only
_abandoned still reads newer words, to drop a send the user took back, never to aim one.

uv run pytest -q tests/test_send_route_snapshot.py
"""

import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402
from test_held_send import FakeInbox  # noqa: E402
from test_orchestrator import Params, add, d, open_gates  # noqa: E402,F401  (d is the daemon fixture)
from test_relay_coding_sessions import BILLING_SAYS, _final, _relay, _user, coding  # noqa: E402,F401
from test_relay_coding_sessions import _record as _rec  # noqa: E402

MEETING_ON = "Not sent: a meeting is on. End the meeting first; nothing goes to a session during one."


@pytest.fixture
def sockdir():
    path = Path(tempfile.mkdtemp(prefix="cvs-", dir="/tmp"))  # a Unix socket path must stay short
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(autouse=True)
def quick(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessions, "RECEIPT_SECS", 0.4)
    monkeypatch.setattr(d, "DELEGATION_GRACE_SECS", 0.3)


def _session(d, sockdir: Path, name: str, mode: str = "default"):  # noqa: F811
    transcript = sockdir / f"{name}.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"},
                                      "permissionMode": mode}) + "\n")
    return add(d, f"{name}1", name, inbox_socket=str(sockdir / f"{name}.sock"), transcript=str(transcript),
               home=str(sockdir / "home"))


def _meanwhile(d, monkeypatch, *lines):  # noqa: F811
    """While the first send is checked, each of `lines` happens: words (said: fresh speech), or a callable."""
    pending = list(lines)

    async def check(*_a, **_k):
        while pending:
            line = pending.pop(0)
            if callable(line):
                line()
            else:
                d.state.last_utterance, d.state.last_user_speech_at = line, time.time()
                d._remember("user", line)
        return True

    monkeypatch.setattr(d, "_is_current_request", check)


async def _send(d, message: str, session: str | None) -> dict:  # noqa: F811
    p = Params(message=message, session=session)
    await d.send_to_claude_code(p)
    await asyncio.sleep(0.15)  # a send asking no receipt returns as it writes: the inbox reads the line just after
    return p.results[0]


def _got(inbox: FakeInbox) -> str:
    return json.dumps(inbox.lines)


def test_words_said_while_a_send_is_checked_do_not_reroute_it(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")
    _meanwhile(d, monkeypatch, "tell docs to update the readme")

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs:
            first = await _send(d, "Run the unit tests.", "shop")
            second = await _send(d, "Update the readme.", "docs")
            return first, second, _got(shop), _got(docs)

    first, second, at_shop, at_docs = asyncio.run(go())
    assert first.get("sent_to") == ["shop"], first  # the voice says it asked shop
    assert second.get("sent_to") == ["docs"], second  # and then docs
    assert "Run the unit tests" in at_shop and "Run the unit tests" not in at_docs
    assert "Update the readme" in at_docs
    assert [r["said"] for r in d.state.dispatches[-2:]] == ["tell shop to run the unit tests",
                                                            "tell docs to update the readme"]


def test_with_no_session_named_by_the_brain_the_send_still_follows_its_own_words(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")
    _meanwhile(d, monkeypatch, "tell docs to update the readme")

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs:
            first = await _send(d, "Run the unit tests.", None)
            return first, _got(shop), _got(docs)

    first, at_shop, at_docs = asyncio.run(go())
    assert first.get("sent_to") == ["shop"], first
    assert "Run the unit tests" in at_shop and at_docs == "[]"


def test_a_third_utterance_during_the_check_reroutes_nothing_and_is_sent_itself(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs"), _session(d, sockdir, "billing")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")
    _meanwhile(d, monkeypatch, "tell docs to update the readme", "tell billing to bump the version")

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs, \
                FakeInbox(sockdir / "billing.sock") as billing:
            first = await _send(d, "Run the unit tests.", "shop")
            latest = await _send(d, "Bump the version.", "billing")
            return first, latest, _got(shop), _got(docs), _got(billing)

    first, latest, at_shop, at_docs, at_billing = asyncio.run(go())
    assert first.get("sent_to") == ["shop"], first
    assert latest.get("sent_to") == ["billing"], latest
    assert "Run the unit tests" in at_shop and at_docs == "[]" and "Bump the version" in at_billing


def test_a_held_send_is_held_at_its_own_session_and_said_so(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop", mode="bypassPermissions"), _session(d, sockdir, "docs", mode="bypassPermissions")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")
    _meanwhile(d, monkeypatch, "tell docs to update the readme")

    async def go():
        async with FakeInbox(sockdir / "shop.sock", answers=["held"]) as shop, FakeInbox(sockdir / "docs.sock") as docs:
            first = await _send(d, "Run the unit tests.", "shop")
            second = await _send(d, "Update the readme.", "docs")
            return first, second, _got(shop), _got(docs)

    first, second, at_shop, at_docs = asyncio.run(go())
    assert "shop's Claude Code held the message for approval in its terminal" in first["error"], first
    assert "Run the unit tests" in at_shop and "Run the unit tests" not in at_docs
    assert second.get("sent_to") == ["docs"], second


def test_room_words_of_a_meeting_begun_during_the_check_neither_aim_the_send_nor_let_it_go(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    def meeting_begins():  # _meeting_command and meeting_hand set the meeting's words as the latest, not as speech
        d.state.meeting = SimpleNamespace(mode="listening")
        d.state.last_utterance = "tell docs to update the readme"

    _meanwhile(d, monkeypatch, meeting_begins)

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs:
            try:
                return await _send(d, "Run the unit tests.", "shop"), _got(shop), _got(docs)
            finally:
                d.state.meeting = None

    first, at_shop, at_docs = asyncio.run(go())
    assert first == {"error": MEETING_ON}  # the voice says nothing went: a meeting is on
    assert at_shop == at_docs == "[]"


def test_words_a_challenge_puts_in_during_the_check_do_not_aim_the_send(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    def rewritten():  # start_challenge, _skip_by_voice, _asked_for_held: "its language; not fresh speech for a send"
        d.state.last_utterance = "tell docs to update the readme"

    _meanwhile(d, monkeypatch, rewritten)

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs:
            return await _send(d, "Run the unit tests.", "shop"), _got(shop), _got(docs)

    first, at_shop, at_docs = asyncio.run(go())
    assert first.get("sent_to") == ["shop"], first
    assert "Run the unit tests" in at_shop and at_docs == "[]"


def test_a_second_call_made_while_the_first_is_checked_does_not_take_its_target(d, monkeypatch, sockdir):  # noqa: F811
    _session(d, sockdir, "shop"), _session(d, sockdir, "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")
    later = []

    def brain_calls_again():  # Gemini issues tool calls in parallel: the second waits for the send lock
        d.state.last_utterance, d.state.last_user_speech_at = "tell docs to update the readme", time.time()
        later.append(asyncio.get_running_loop().create_task(_send(d, "Update the readme.", "docs")))

    _meanwhile(d, monkeypatch, brain_calls_again)

    async def go():
        async with FakeInbox(sockdir / "shop.sock") as shop, FakeInbox(sockdir / "docs.sock") as docs:
            first = await _send(d, "Run the unit tests.", "shop")
            second = await later[0]
            return first, second, _got(shop), _got(docs)

    first, second, at_shop, at_docs = asyncio.run(go())
    assert first.get("sent_to") == ["shop"], first
    assert second.get("sent_to") == ["docs"], second
    assert "Run the unit tests" in at_shop and "Run the unit tests" not in at_docs


def test_a_request_said_while_a_relay_is_delivered_is_sent(d, coding, monkeypatch, tmp_path):  # noqa: F811
    add(d, "b1", "billing", transcript=_rec(tmp_path / "b1.jsonl", _user("fix the export"), _final(BILLING_SAYS)))
    add(d, "s1", "shop", transcript=_rec(tmp_path / "s1.jsonl"))
    add(d, "k1", "docs", transcript=_rec(tmp_path / "k1.jsonl"))
    d._agent_tools()

    async def deliver(session, text, anyway=False):
        coding.append((session.name, text))
        if session.name == "shop":  # the user speaks while the relay waits on its receipt
            await d.on_user_utterance("tell docs to update the readme")
            await asyncio.sleep(0.05)
        return True

    monkeypatch.setattr(d, "deliver", deliver)

    async def scenario():
        assert "confirm_first" in await _relay(d, "send billing's reply to shop")
        relayed = await _relay(d, "yes")
        monkeypatch.setattr(d, "_is_current_request", _yes)
        return relayed, await _send(d, "Update the readme.", "docs")

    relayed, sent = asyncio.run(scenario())
    assert relayed["sent_to"] == ["shop"], relayed  # the voice says billing's reply went to shop
    assert sent.get("sent_to") == ["docs"], sent  # and then that it asked docs
    assert [name for name, _ in coding] == ["shop", "docs"]


async def _yes(*_a, **_k):
    return True
