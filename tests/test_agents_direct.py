"""What a direct conversation needs of each agent framework, against the fake servers (tests/agent_fakes.py, shapes as
seen live in OpenClaw 2026.11.10 and Hermes Agent v0.23.4): the words as said, the brief the way that framework takes
it, the reply as it is written, and words added to a turn that runs."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pointe import agent_profile  # noqa: E402
from pointe import agents  # noqa: E402
from agent_fakes import FakeA2A, FakeHermes, FakeOpenAI, FakeOpenClaw, serve  # noqa: E402
from pointe.harnesses.a2a import A2A  # noqa: E402
from pointe.harnesses import agent as base  # noqa: E402
from pointe.harnesses.hermes import Hermes  # noqa: E402
from pointe.harnesses.openai_chat import OpenAIChat  # noqa: E402
from pointe.harnesses.openclaw import OpenClaw  # noqa: E402
from test_agents import _entries, _replies, _session, _until, world  # noqa: E402,F401  (world is a fixture)

WORDS = "תזמיני שולחן ל-7,  בבקשה… and CC   luke"
BRIEF = agent_profile.brief(agent_profile.Profile(), "")
TAG = f"[the owner, by voice through Pointe #{BRIEF.hash}] "


@pytest.fixture
def streamed(monkeypatch):
    """What the harness hands the daemon while a turn runs."""
    seen: list[tuple[str, dict]] = []
    monkeypatch.setattr(base, "STREAM", lambda session, turn, event: seen.append((turn, event)))
    return seen


def texts(seen):
    return [e["text"] for _, e in seen if "text" in e]


# ---------- OpenClaw ----------

def test_openclaw_gets_the_words_as_said_behind_the_brief_once_and_streams_its_reply(world, streamed):
    fake = FakeOpenClaw()
    fake.pieces = ["Friday is", " clear. Saturday", " has one call."]

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
        session, harness = _session(agent, "openclaw"), OpenClaw()
        try:
            assert await harness.send(session, WORDS, direct=True)
            await _until(lambda: _replies(session))
            assert await harness.send(session, "and a taxi", direct=True)
            await _until(lambda: len(_replies(session)) == 2)
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    session = asyncio.run(scenario())
    first, second = fake.sent
    assert first["message"] == f"{BRIEF.text}\n\n{TAG}{WORDS}", "the brief in front of the first message, the words untouched"
    assert second["message"] == f"{TAG}and a taxi", "after it, only the tag"
    assert set(first) == {"sessionKey", "message", "idempotencyKey"}, "chat.send's schema is closed: no other field"
    assert texts(streamed)[:3] == ["Friday is", "Friday is clear. Saturday", "Friday is clear. Saturday has one call."]
    assert {e["activity"] for _, e in streamed if "activity" in e} == {"thinking"}
    assert _replies(session)[0] == "Friday is clear. Saturday has one call."
    assert session.harness_data["brief"] == BRIEF.hash
    users = [e["message"]["content"] for e in _entries(session) if e["type"] == "user"]
    assert users[0] == f"{TAG}{WORDS}", "the record keeps the words, not the brief"


def test_openclaw_words_said_while_it_works_are_steered_into_the_running_turn(world, streamed):
    fake = FakeOpenClaw()
    fake.pieces = ["Booked."]
    fake.hold = None

    async def scenario():
        fake.hold = asyncio.Event()
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
        session, harness = _session(agent, "openclaw"), OpenClaw()
        try:
            assert await harness.send(session, "book a table for seven", direct=True)
            await _until(lambda: any("activity" in e for _, e in streamed))
            assert await harness.send(session, "make it eight", direct=True)
            assert len(session.harness_data["pending"]) == 1, "no turn of its own: the running one carries the answer"
            fake.hold.set()
            await _until(lambda: _replies(session))
            await asyncio.sleep(0.1)
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    session = asyncio.run(scenario())
    assert len(fake.sent) == 1 and fake.steered[0]["queueMode"] == "steer"
    assert fake.steered[0]["message"] == f"{TAG}make it eight"
    assert _replies(session) == ["Booked. make it eight"], "one reply; the steer's empty final is not one"
    assert fake.aborted == [], "adding words never cancels"


def test_openclaw_a_final_with_no_message_falls_back_to_what_was_streamed(world, streamed):
    fake = FakeOpenClaw()

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="mika", kind="openclaw", url=url)
        session, harness = _session(agent, "openclaw"), OpenClaw()
        try:
            fake.hold = asyncio.Event()
            assert await harness.send(session, "hello", direct=True)
            await _until(lambda: fake.sent)
            run, key = "run-1", fake.sent[0]["sessionKey"]
            await fake.broadcast("agent", {"runId": run, "stream": "assistant", "data": {"text": "Hi", "delta": "Hi"}})
            await fake.broadcast("agent", {"runId": run, "stream": "assistant", "data": {"delta": " there."}})
            await fake.broadcast("chat", {"runId": run, "sessionKey": key, "state": "final", "stopReason": "stop"})
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    assert _replies(asyncio.run(scenario())) == ["Hi there."]


# ---------- Hermes ----------

def test_hermes_gets_the_brief_as_instructions_and_streams_the_reply_from_its_events(world, streamed, monkeypatch):
    monkeypatch.setattr("pointe.harnesses.hermes.POLL_SECS", (5.0, 5.0, 5.0))  # the events end the wait, not the next poll
    fake = FakeHermes()
    fake.deltas, fake.tool = ["יום שישי", " פנוי. בשבת", " יש שיחה."], "calendar"

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="luke", kind="hermes", url=url, profile={"language": "he"})
        session, harness = _session(agent, "hermes"), Hermes()
        began = asyncio.get_running_loop().time()
        try:
            assert await harness.send(session, WORDS, direct=True)
            await _until(lambda: _replies(session), secs=3)
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session, asyncio.get_running_loop().time() - began
    session, took = asyncio.run(scenario())
    made = agent_profile.brief(agent_profile.Profile.of({"language": "he"}), "")
    sent = fake.inputs[0]
    assert sent["instructions"] == made.text and "Reply in Hebrew." in made.text
    assert sent["input"] == f"[the owner, by voice through Pointe #{made.hash}] {WORDS}", "the brief is not in the message"
    assert texts(streamed) == ["יום שישי", "יום שישי פנוי. בשבת", "יום שישי פנוי. בשבת יש שיחה."]
    assert ("using calendar" in [e.get("activity") for _, e in streamed])
    assert _replies(session) == ["יום שישי פנוי. בשבת יש שיחה."] and took < 2.0, "not a poll late"


def test_hermes_words_said_while_it_works_go_to_the_runs_steer_route(world, streamed, monkeypatch):
    monkeypatch.setattr("pointe.harnesses.hermes.POLL_SECS", (0.05, 0.05, 0.05))
    fake = FakeHermes()
    fake.deltas = ["Booked."]

    async def scenario():
        fake.hold = asyncio.Event()
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="luke", kind="hermes", url=url)
        session, harness = _session(agent, "hermes"), Hermes()
        try:
            assert await harness.send(session, "book a table", direct=True)
            assert await harness.send(session, "for eight", direct=True)
            assert len(session.harness_data["pending"]) == 1
            fake.hold.set()
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
    asyncio.run(scenario())
    assert len(fake.inputs) == 1 and fake.steers[0][1] == {"input": f"{TAG}for eight"} and fake.stops == []


def test_a_message_outside_a_direct_conversation_is_sent_as_before(world, streamed):
    fake = FakeHermes()

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="luke", kind="hermes", url=url)
        session, harness = _session(agent, "hermes"), Hermes()
        try:
            assert await harness.send(session, "is Friday free?")
        finally:
            await harness.leave(session)
            await runner.cleanup()
    asyncio.run(scenario())
    assert "instructions" not in fake.inputs[0] and "answer is read aloud" in fake.inputs[0]["input"]


# ---------- OpenAI-compatible ----------

def test_an_openai_compatible_agent_gets_the_brief_as_the_system_message_and_streams(world, streamed):
    fake = FakeOpenAI()
    fake.pieces = ["Friday", " is clear."]

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="gpt", kind="openai", url=url)
        session, harness = _session(agent, "openai"), OpenAIChat()
        try:
            assert await harness.send(session, WORDS, direct=True)
            await _until(lambda: _replies(session))
            assert await harness.send(session, "and saturday", direct=True)
            await _until(lambda: len(_replies(session)) == 2)
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    session = asyncio.run(scenario())
    first, second = fake.bodies
    assert first["stream"] is True and first["messages"][0] == {"role": "system", "content": BRIEF.text}
    assert first["messages"][-1] == {"role": "user", "content": f"{TAG}{WORDS}"}
    assert [m["role"] for m in second["messages"]] == ["system", "user", "assistant", "user"], "the brief with every request"
    assert texts(streamed)[:2] == ["Friday", "Friday is clear."] and _replies(session)[0] == "Friday is clear."


def test_an_openai_compatible_server_that_does_not_stream_is_read_whole(world, streamed):
    fake = FakeOpenAI()

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="gpt", kind="openai", url=url)
        session, harness = _session(agent, "openai"), OpenAIChat()
        try:
            assert await harness.send(session, "hello", direct=True)
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    assert _replies(asyncio.run(scenario())) == ["I have 2 messages from you."] and texts(streamed) == []


# ---------- A2A ----------

def test_an_a2a_agent_gets_the_brief_in_front_and_as_metadata_and_streams_when_its_card_says_so(world, streamed):
    fake = FakeA2A()
    fake.pieces = ["Three open", " invoices."]

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="books", kind="a2a", url=url)
        session, harness = _session(agent, "a2a"), A2A()
        try:
            assert await harness.send(session, WORDS, direct=True)
            await _until(lambda: _replies(session))
            assert await harness.send(session, "and the total", direct=True)
            await _until(lambda: len(_replies(session)) == 2)
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    session = asyncio.run(scenario())
    first, second = [c["params"]["message"] for c in fake.calls if c["method"] == "SendStreamingMessage"]
    assert first["parts"] == [{"text": f"{BRIEF.text}\n\n{TAG}{WORDS}"}] and second["parts"] == [{"text": f"{TAG}and the total"}]
    assert first["metadata"]["pointe.voice/v1"]["hash"] == BRIEF.hash and first["metadata"]["pointe.voice/v1"]["brief"] == BRIEF.text
    assert texts(streamed)[:2] == ["Three open", "Three open invoices."] and _replies(session)[0] == "Three open invoices."


def test_an_a2a_agent_whose_card_does_not_stream_is_asked_the_plain_way(world, streamed):
    fake = FakeA2A()

    async def scenario():
        runner, url = await serve(fake.app())
        world["agent"] = agent = agents.Agent(name="books", kind="a2a", url=url)
        session, harness = _session(agent, "a2a"), A2A()
        try:
            assert await harness.send(session, "hello", direct=True)
            await _until(lambda: _replies(session))
        finally:
            await harness.leave(session)
            await runner.cleanup()
        return session
    session = asyncio.run(scenario())
    assert [c["method"] for c in fake.calls][0] == "SendMessage" and _replies(session) == [fake.answer]
    assert texts(streamed) == []
