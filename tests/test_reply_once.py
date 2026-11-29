"""The two faults of the owner's call with an agent, in today's path (the brain speaks):

- A reply that arrived while he was speaking waited in the update queue, where the model could not see it, and his next
  question was answered "no answer yet".
- One answer was said three times: the report he cut, the model's answer to his follow-up, and the report "resumed".

Offline: the real FeedInjector and the real utterance handler; the brain is a list."""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import add, d, fake_conn  # noqa: E402,F401  (d is a fixture)


class Brain:
    def __init__(self):
        self.messages: list[str] = []
        self.busy = False
        self._user_turns = 0

    def append(self, text):
        self.messages.append(text)

    add_news = append


@pytest.fixture
def call(d, monkeypatch):
    monkeypatch.setattr(d, "FRONT", "brain")
    mika = add(d, "m", "mika")
    luke = add(d, "l", "luke")
    d.REGISTRY.set_active("m")
    d.REGISTRY.mode = "session"
    conn = fake_conn()
    conn.injector = d.FeedInjector()
    pushed: list = []

    async def push(frame, direction=None):
        pushed.append(frame)
    conn.injector.push_frame = push
    brain = Brain()
    d.state.conn, d.state.front, d.state.meeting = conn, SimpleNamespace(brain=brain), None
    yield SimpleNamespace(d=d, mika=mika, luke=luke, inj=conn.injector, brain=brain, pushed=pushed)
    d.state.conn = d.state.front = None


def report(d, name="mika", text="The table is booked for seven."):
    return f"[{name} {d.FINISHED_MARK} Tell the user this:\n{text}"


def queue_while_talking(c, text):
    """The reply lands while the user is mid-sentence: it waits, unsaid."""
    c.d.state.user_started_at, c.d.state.user_stopped_at = time.time(), 0.0
    c.inj._queue_update(text)
    assert c.inj.queued == 1 and not c.pushed


def test_a_reply_that_waited_while_the_user_spoke_is_seen_by_the_turn_that_follows(call):
    c = call

    async def run():
        queue_while_talking(c, report(c.d))
        await c.d.on_user_utterance("what did mika say?")
        c.inj._deliverer.cancel()
    asyncio.run(run())
    assert len(c.brain.messages) == 1 and "booked for seven" in c.brain.messages[0]
    assert "NOT heard" in c.brain.messages[0], "the model is told the user has not heard it"
    assert c.inj.queued == 0, "one record: it is not said again from the queue after the answer"


def test_in_orchestrator_mode_the_reply_of_the_session_the_words_name_goes_first(call):
    c = call
    c.d.REGISTRY.mode = "orchestrator"

    async def run():
        queue_while_talking(c, report(c.d, "luke", "The invoice went out."))
        c.inj._queue_update(report(c.d, "mika"))
        await c.d.on_user_utterance("did luke answer yet?")
        c.inj._deliverer.cancel()
    asyncio.run(run())
    assert len(c.brain.messages) == 1 and "invoice went out" in c.brain.messages[0]
    assert c.inj.queued == 1, "mika's report was not asked about: it still waits for its gap"


@pytest.mark.parametrize("said", ["okay", "mm-hm", "yes", "no", "stop", "later", "כן"])
def test_words_that_take_no_turn_leave_the_waiting_reply_where_it_is(call, said):
    c = call

    async def run():
        queue_while_talking(c, report(c.d))
        await c.d.on_user_utterance(said)
        c.inj._deliverer.cancel()
    asyncio.run(run())
    assert c.brain.messages == [] and c.inj.queued == 1, "it is still said at the next gap"


def test_an_answer_cut_by_a_follow_up_is_told_at_most_once_more(call):
    """The call: mika's answer is being reported, the owner cuts in with "what did she say?", the model answers from
    what it holds, and then the cut report came back a third time."""
    from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InterruptionFrame
    from pipecat.processors.frame_processor import FrameDirection

    c = call
    asked: list[str] = []

    async def frame(kind):
        await c.inj.process_frame(kind(), FrameDirection.DOWNSTREAM)

    async def run():
        c.d.state.user_started_at = c.d.state.user_stopped_at = 0.0
        await c.inj.inject(report(c.d), True)
        await frame(BotStartedSpeakingFrame)
        await frame(InterruptionFrame)  # he talks over it
        c.d.state.last_utterance, c.d.state.last_user_speech_at = "what did she say?", time.time()
        await frame(BotStoppedSpeakingFrame)
        await frame(BotStartedSpeakingFrame)  # the model answers the follow-up from the report it holds
        await frame(BotStoppedSpeakingFrame)
        await asyncio.sleep(0.5)
        asked.extend(f.text for f in c.pushed if isinstance(f, c.d.InputTextRawFrame))
    asyncio.run(run())
    assert len(asked) == 1, f"the report was offered again after the answer to the follow-up: {asked}"
    assert not c.inj.queued and c.inj._cut is None
