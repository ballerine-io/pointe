"""Three sessions finish within two seconds while a permission waits: Pointe says one thing at a time, and the
permission first.

NEXT.md L10 (Track E): "three things at once" is the moment a voice over many agents gets loud. A session that waits on
a yes is blocked until it gets one; reports of finished work are not. Offline: the real feed, the real FeedInjector and
the real read-out scheduler (_read_out_when_quiet) on small clocks. The reader model (_digest_turn) and the mouth are
faked at their seams; every line the mouth plays is kept with its start and its end. Names are invented.

uv run pytest -q tests/test_three_finish_at_once.py
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

import conversation as cv  # noqa: E402
from test_orchestrator import CC_FINISHED, add, d  # noqa: E402,F401  (d is the daemon fixture)

LINE_SECS = 0.3  # how long each line plays
THINK_SECS = 0.15  # the brain's step between being asked to speak and the first sound
FINISHED = {"docs": "The changelog is written.", "search": "The index rebuild failed on shard two.",
            "atlas": "The map tiles are regenerated."}


class Mouth:
    """Pointe's one voice. Every line is kept as (start, end, kind, text); `most` is the most lines ever playing at once."""

    def __init__(self, d, injector):
        self.d, self.injector, self.lines, self.playing, self.most = d, injector, [], 0, 0

    async def say(self, kind: str, text: str, secs: float = LINE_SECS) -> None:
        from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame
        from pipecat.processors.frame_processor import FrameDirection

        start = time.time()
        self.playing += 1
        self.most = max(self.most, self.playing)
        self.d.state.floor.said(text, start)
        await self.injector.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(secs)
        await self.injector.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        self.playing -= 1
        self.lines.append((start, time.time(), kind, text))


def _setup(d, monkeypatch):
    from pipecat.frames.frames import InputTextRawFrame

    monkeypatch.setattr(cv, "USER_GAP_SECS", 0.05)
    monkeypatch.setattr(cv, "AWAITED_BREATH_SECS", 0.05)
    monkeypatch.setattr(cv, "QUIET_GAP_SECS", 0.4)
    monkeypatch.setattr(cv, "QUESTION_FLOOR_SECS", 0.6)
    monkeypatch.setattr(d, "UPDATE_POLL_SECS", 0.02)
    monkeypatch.setattr(d, "REPLY_WAIT_SECS", 0.1)
    monkeypatch.setattr(d.FrameProcessor, "process_frame", lambda self, f, dirn: asyncio.sleep(0))
    monkeypatch.setattr(d, "online", lambda s: True)

    injector = d.FeedInjector()
    mouth = Mouth(d, injector)
    brain = SimpleNamespace(busy=False, messages=[], add_news=lambda text: None, _spoke=lambda said: None)
    d.state.conn = SimpleNamespace(injector=injector, ptt=None)
    d.state.floor = cv.Floor()

    async def speak(text: str, request_id=None) -> None:  # a line the daemon says as it is (_say_verbatim)
        await mouth.say("update", text)

    d.state.front = SimpleNamespace(brain=brain, _speak=speak)

    async def think_then_say(text: str) -> None:
        brain.busy = True  # asked to speak: the brain's step runs, then the sound starts
        await asyncio.sleep(THINK_SECS)
        brain.busy = False
        await mouth.say("update", text)

    async def push(frame, direction=None):
        if isinstance(frame, InputTextRawFrame):
            asyncio.create_task(think_then_say(frame.text))

    monkeypatch.setattr(injector, "push_frame", push)

    async def read_out(session, unsure=False, early=False, urgent=False):
        session.permission_read_at = time.time()
        await mouth.say("permission", f"{session.name} wants to run the migration. Should it?")

    monkeypatch.setattr(d, "_read_out", read_out)

    async def digest(session, text):
        await asyncio.sleep(0.2)  # the reader's model step
        line = FINISHED[session.name]
        return {"say": line, "line": line, "speak": True, "urgency": "normal", "final": line, "excerpt": line}

    monkeypatch.setattr(d, "_digest_turn", digest)
    return mouth


def test_three_sessions_finish_within_two_seconds_one_line_at_a_time_and_the_permission_first(d, monkeypatch):  # noqa: F811
    mouth = _setup(d, monkeypatch)
    billing = add(d, "s1", "billing")
    d.REGISTRY.active_id = "s1"
    finishing = [add(d, f"s{i}", name) for i, name in enumerate(FINISHED, start=2)]

    async def run():
        # Pointe is mid-line when it all arrives: the permission and three finished turns wait for the same gap.
        talking = asyncio.create_task(mouth.say("answer", "The deploy went out at noon and the error rate is flat.", 2.2))
        await asyncio.sleep(0.05)
        billing.permission_id, billing.permission_since = "p1", time.time()
        reading = asyncio.create_task(d._read_out_when_quiet(billing, "p1"))
        finishes = []
        for session in finishing:  # three finishes, 0.7 s apart: all within two seconds, each on its own follower
            finishes.append(asyncio.create_task(
                d.feed(session, f"[{session.name}: {CC_FINISHED} Its final message:\n{FINISHED[session.name]}", True)))
            await asyncio.sleep(0.7)
        await asyncio.gather(*finishes, talking)
        await asyncio.wait_for(reading, 5.0)
        for _ in range(300):  # the reports follow at the next gaps
            said = " ".join(text for *_, kind, text in mouth.lines if kind == "update")
            if all(line in said or name in said for name, line in FINISHED.items()):
                break
            await asyncio.sleep(0.02)

    asyncio.run(run())
    lines = sorted(mouth.lines)
    kinds = [kind for _, _, kind, _ in lines]
    assert mouth.most == 1, f"two lines played at once: {lines}"
    assert all(a[1] <= b[0] for a, b in zip(lines, lines[1:])), f"a line started before the one before it ended: {lines}"
    assert kinds[0] == "answer" and kinds[1] == "permission", f"the permission was not said first: {kinds}"
    reported = " ".join(text for _, _, kind, text in lines if kind == "update")
    assert all(name in reported for name in FINISHED), f"a finished session was never said: {reported!r}"
    # Three or more at once are one line of names (scale.plan_speech), not a sentence of results each: the results wait
    # for "what did they say?". NEXT.md L10's "one sentence each" holds for one or two (the test below), not for three.
    assert [text for _, _, kind, text in lines if kind == "update"] == ["Three finished: docs, search and atlas."]


def test_two_finish_while_one_waits_on_a_yes_the_yes_first_then_the_result_asked_as_one_line(d, monkeypatch):  # noqa: F811
    """The launch film's shot (NEXT.md, 0:26): one session needs an answer and another finished."""
    mouth = _setup(d, monkeypatch)
    billing = add(d, "s1", "billing")
    d.REGISTRY.active_id = "s1"
    docs = add(d, "s2", "docs")

    async def run():
        talking = asyncio.create_task(mouth.say("answer", "The deploy went out at noon and the error rate is flat.", 1.2))
        await asyncio.sleep(0.05)
        billing.permission_id, billing.permission_since = "p1", time.time()
        reading = asyncio.create_task(d._read_out_when_quiet(billing, "p1"))
        await d.feed(docs, f"[docs: {CC_FINISHED} Its final message:\n{FINISHED['docs']}", True)
        await asyncio.gather(talking)
        await asyncio.wait_for(reading, 5.0)
        for _ in range(300):
            if any(kind == "update" for *_, kind, _ in mouth.lines):
                break
            await asyncio.sleep(0.02)

    asyncio.run(run())
    lines = sorted(mouth.lines)
    assert mouth.most == 1, f"two lines played at once: {lines}"
    assert [kind for _, _, kind, _ in lines] == ["answer", "permission", "update"], lines
    asked = lines[2][3]  # what the brain is asked to say: the reader's one line, under "one short line"
    assert asked.startswith("[docs finished") and "Say one short line" in asked and FINISHED["docs"] in asked, asked


def test_news_is_not_delivered_while_a_read_out_waits_for_the_same_gap_and_is_after_it(d, monkeypatch):  # noqa: F811
    """The rule the timed tests above race for, on no clock: a free floor, a report queued, a read-out waiting."""
    monkeypatch.setattr(d, "_floor_blocked", lambda **k: None)
    monkeypatch.setattr(d, "_question_out", lambda: None)
    monkeypatch.setattr(d, "REPLY_WAIT_SECS", 0.0)
    monkeypatch.setattr(d.FrameProcessor, "process_frame", lambda self, f, dirn: asyncio.sleep(0))
    add(d, "s2", "docs")
    said = []
    report = f"[docs finished its turn, not the active session] Say one short line, starting with its name:\n{FINISHED['docs']}"
    monkeypatch.setattr(d, "_READ_OUT_WAITING", {"p1"})

    async def respond(text):
        said.append(text)

    async def run():
        injector = d.FeedInjector()
        injector._respond = respond
        injector._queue_update(report)
        held = await injector._deliver_if_free()
        d._READ_OUT_WAITING.clear()
        return held, list(said), await injector._deliver_if_free()

    held, before, delivered = asyncio.run(run())
    assert held is False and before == [], "the news went while billing's read-out waited for the same gap"
    assert delivered is True and said == [report]
