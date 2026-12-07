"""A request the user makes while an earlier send waits for its receipt is a new request, not a replay.

A send to a Claude Code session that could hold the voice's message waits up to sessions.RECEIPT_SECS for Claude Code to
say it held or refused it (tests/test_held_send.py). The one-request-per-utterance gate counted the utterance as spent at
the moment that wait ended, so words said during it were already "spent": "tell docs to update the readme", typed while
the send to shop waited, was refused as "the user has not asked for anything new", and the voice was told not to say so.
The gate now counts as spent the utterance that caused the send, and nothing said after it.

uv run pytest -q tests/test_send_during_receipt.py
"""

import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402
from test_held_send import FakeInbox  # noqa: E402
from test_orchestrator import Params, add, d, open_gates  # noqa: E402,F401  (d is the daemon fixture)

RECEIPT = 0.6
NOTHING_NEW = "Not sent, because the user has not asked for anything new. Do not mention this; answer what they said."


@pytest.fixture
def sockdir():
    path = Path(tempfile.mkdtemp(prefix="cvr-", dir="/tmp"))  # a Unix socket path must stay short
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(autouse=True)
def quick(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessions, "RECEIPT_SECS", RECEIPT)
    monkeypatch.setattr(d, "DELEGATION_GRACE_SECS", 0.3)


def _bypassing(d, sockdir: Path, sid: str, name: str):  # noqa: F811
    """A Claude Code session that bypasses permission prompts, so a send to it asks for a receipt."""
    transcript = sockdir / f"{sid}.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"},
                                      "permissionMode": "bypassPermissions"}) + "\n")
    return add(d, sid, name, inbox_socket=str(sockdir / f"{sid}.sock"), transcript=str(transcript),
               home=str(sockdir / "home"))


def _says(d, words: str) -> None:  # noqa: F811
    """The user's next words, as _on_user_utterance records them."""
    d.state.last_utterance, d.state.last_user_speech_at = words, time.time()


async def _send(d, message: str, session: str) -> dict:  # noqa: F811
    p = Params(message=message, session=session)
    await d.send_to_claude_code(p)
    return p.results[0]


async def _when_delivered(inbox: FakeInbox, words: str) -> None:
    while not any(words in json.dumps(line) for line in inbox.lines):
        await asyncio.sleep(0.02)


def test_a_request_made_while_the_receipt_times_out_is_sent(d, monkeypatch, sockdir):  # noqa: F811
    _bypassing(d, sockdir, "shop1", "shop"), _bypassing(d, sockdir, "docs1", "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    async def go():
        async with FakeInbox(sockdir / "shop1.sock") as shop, FakeInbox(sockdir / "docs1.sock") as docs:
            began = time.time()
            first = asyncio.create_task(_send(d, "Run the unit tests.", "shop"))
            await _when_delivered(shop, "Run the unit tests")
            _says(d, "tell docs to update the readme")  # while shop's receipt is awaited
            first = await first
            waited = time.time() - began
            second = await _send(d, "Update the readme.", "docs")
            return first, waited, second, docs.lines

    first, waited, second, at_docs = asyncio.run(go())
    assert waited >= RECEIPT  # no answer within the wait: Claude Code took it
    assert first["sent_to"] == ["shop"] and first["note"].startswith("Sent is not done")
    assert second.get("sent_to") == ["docs"], second  # the voice says it asked docs
    assert "Update the readme" in json.dumps(at_docs)


def test_a_request_made_while_a_message_is_held_is_sent_and_the_hold_is_said(d, monkeypatch, sockdir):  # noqa: F811
    _bypassing(d, sockdir, "shop1", "shop"), _bypassing(d, sockdir, "docs1", "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    async def go():
        async with FakeInbox(sockdir / "shop1.sock", answers=["held"]) as shop, FakeInbox(sockdir / "docs1.sock"):
            first = asyncio.create_task(_send(d, "Run the unit tests.", "shop"))
            await _when_delivered(shop, "Run the unit tests")
            _says(d, "tell docs to update the readme")
            first = await first
            return first, await _send(d, "Update the readme.", "docs")

    first, second = asyncio.run(go())
    assert "held the message for approval in its terminal" in first["error"]  # the voice says shop held it
    assert second.get("sent_to") == ["docs"], second


def test_with_nothing_new_said_a_second_send_is_still_refused_and_not_mentioned(d, monkeypatch, sockdir):  # noqa: F811
    _bypassing(d, sockdir, "shop1", "shop"), _bypassing(d, sockdir, "docs1", "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    async def go():
        async with FakeInbox(sockdir / "shop1.sock"), FakeInbox(sockdir / "docs1.sock") as docs:
            first = await _send(d, "Run the unit tests.", "shop")
            again = await _send(d, "Run the unit tests.", "shop")  # the brain replays the call
            other = await _send(d, "Update the readme.", "docs")  # or makes up a second task
            return first, again, other, docs.lines

    first, again, other, at_docs = asyncio.run(go())
    assert first["sent_to"] == ["shop"]
    assert again == {"error": NOTHING_NEW} and other == {"error": NOTHING_NEW}  # the voice says nothing of either
    assert at_docs == []


def test_two_quick_requests_both_go_and_a_replay_after_them_does_not(d, monkeypatch, sockdir):  # noqa: F811
    _bypassing(d, sockdir, "shop1", "shop"), _bypassing(d, sockdir, "docs1", "docs")
    open_gates(d, monkeypatch, "tell shop to run the unit tests")

    async def go():
        async with FakeInbox(sockdir / "shop1.sock") as shop, FakeInbox(sockdir / "docs1.sock") as docs:
            first = asyncio.create_task(_send(d, "Run the unit tests.", "shop"))
            await _when_delivered(shop, "Run the unit tests")
            _says(d, "tell docs to update the readme")  # right behind the first, while shop's receipt is awaited
            second = asyncio.create_task(_send(d, "Update the readme.", "docs"))
            first, second = await first, await second
            replays = [await _send(d, "Update the readme.", "docs"), await _send(d, "Run the unit tests.", "shop")]
            return first, second, replays, shop.lines, docs.lines

    first, second, replays, at_shop, at_docs = asyncio.run(go())
    assert first["sent_to"] == ["shop"] and second.get("sent_to") == ["docs"], second
    assert replays == [{"error": NOTHING_NEW}] * 2  # each request went once
    assert len(at_shop) == len(at_docs) == 1
