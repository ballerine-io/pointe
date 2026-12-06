"""A direct conversation with an agent, in the daemon (docs/features/direct-conversation.md). Offline: a fake agent
whose turns the test scripts (deltas, corrections, late replies, failures), a mouth that records its frames, and model
vendors that fail the test if anything calls them. Every rule of the feature has a test here.

- Words reach the agent exactly as said; no model reads or rewrites them.
- The agent's reply is read as written, in the agent's voice; everything Pointe says is in Pointe's voice.
- The said part and the shown part; no sentence twice; stop, again, go on, back; approvals."""

import asyncio
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents  # noqa: E402
import direct  # noqa: E402
import harnesses  # noqa: E402
from harnesses import agent as base  # noqa: E402
from harnesses.base import HOST  # noqa: E402
from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame  # noqa: E402
from test_orchestrator import add, client_for, d, fake_conn  # noqa: E402,F401  (d is a fixture)

POINTE_VOICE, MIKA_VOICE = "eric", "jessica"


class FakeAgent(base.AgentHarness):
    """An agent kind the test drives: it records what it was handed, and answers when told to."""

    approvals = True
    interrupts = "now"
    streams = True

    def __init__(self, name):
        super().__init__()
        self.name = self.label = name
        self.agent = name.capitalize()
        self.got: list[dict] = []
        self.answers: dict[str, asyncio.Future] = {}
        self.stops: list[str] = []
        self.stop_works = True
        self.added: list[str] = []

    async def submit(self, session, agent, secret, message, turn):
        self.got.append({"message": message, "turn": turn, **self.carried(turn)})
        self.answers[turn] = asyncio.get_running_loop().create_future()
        return {"n": len(self.got)}

    async def wait(self, session, agent, secret, handle):
        return await self.answers[handle["turn"]]

    async def stop(self, session, agent, secret, handle):
        self.stops.append(handle["turn"])
        if self.stop_works:
            self.answers[handle["turn"]].set_exception(base.AgentError("the turn was stopped."))
        return self.stop_works

    async def add(self, session, agent, secret, carried, handle):
        self.added.append(carried["message"])
        return True


@dataclass
class Settings:
    voice: str | None = None
    speed: float | None = None


class Brain:
    def __init__(self):
        self.messages: list[str] = []
        self.busy, self._user_turns = False, 0
        self.turns = 0

    def append(self, text):
        self.messages.append(text)

    add_news = append

    def interrupt(self):
        pass

    def _spoke(self, said):
        pass


@pytest.fixture
def talk(d, tmp_path, monkeypatch):
    """A call on the brain front with two agents, mika (OpenClaw kind, her own voice) and luke (Hermes kind)."""
    monkeypatch.setenv("POINTE_AGENTS", "on")
    monkeypatch.setattr(d, "FRONT", "brain")
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)
    kinds = {"openclaw": FakeAgent("openclaw"), "hermes": FakeAgent("hermes")}
    for k, harness in kinds.items():
        monkeypatch.setitem(harnesses._HARNESSES, k, harness)
    store = agents.Store(tmp_path)
    monkeypatch.setattr(d.AGENTS, "store", store)
    monkeypatch.setattr(d.AGENTS, "disclose", set())
    monkeypatch.setattr(base, "CONFIG", store.by_session)
    monkeypatch.setattr(base, "SECRET", lambda agent: "made-up-token")
    monkeypatch.setattr(base, "STREAM", d._direct_stream)
    monkeypatch.setattr(agents, "owner", lambda state_dir: "Dana")
    # The voices seam alone: no catalog and no saved choices, so a voice is the id the profile holds (CONFIGURED) and
    # Pointe's own is the mouth's default. Which voice a vendor's catalog picks is tested with the catalog.
    monkeypatch.setattr(d.voices, "MOUTH", lambda: "")
    monkeypatch.setattr(d.voices, "PREFS", None)
    monkeypatch.setattr(d.voices, "AGENTS", lambda: [])
    monkeypatch.setattr(d.voices, "CONFIGURED", d._profile_voice)
    monkeypatch.setattr(d, "REPLIES", direct.Ledger())
    monkeypatch.setattr(d, "DIRECT", SimpleNamespace(caught=None, activity="", working_since=0.0, presence=None, said={},
                                                     stopped=set(), announced=set(), entered=set(), lock=None, cut_at=0.0,
                                                     cut_id=None, timings=[], open=None, waiting=None))
    monkeypatch.setattr(d, "DIRECT_ENTERED", tmp_path / "direct-entered")
    monkeypatch.setattr(d, "DIRECT_SOUND_SECS", 30.0)
    monkeypatch.setattr(d, "DIRECT_LINE_SECS", 60.0)
    monkeypatch.setattr(d, "REPLY_RESUME_SECS", 0.0)
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    digested: list[str] = []

    async def digest(session, text):
        digested.append(session.name)
    monkeypatch.setattr(d, "_digest_quietly", digest)

    def no_model(*a, **k):
        raise AssertionError("a model was called in a direct conversation")
    monkeypatch.setattr(d.vendors, "step", no_model)
    monkeypatch.setattr(d.vendors, "text", no_model)
    tones: list[bool] = []

    async def tone(up):
        tones.append(up)
    monkeypatch.setattr(d, "_tone", tone)

    store.put(agents.Agent(name="mika", kind="openclaw", url="http://127.0.0.1:1",
                           profile={"voice": MIKA_VOICE, "refer": "she", "say_as": {"he": "מיקה"}, "length": "detailed"}))
    store.put(agents.Agent(name="luke", kind="hermes", url="http://127.0.0.1:2"))

    frames: list = []
    brain = Brain()

    async def push(frame, direction=None):
        frames.append(frame)
    front = SimpleNamespace(push_frame=push, brain=brain, _speaking=False)
    front._speak = lambda text, rid=None: d.BrainFront._speak(front, text, rid)
    conn = fake_conn()
    c = SimpleNamespace(d=d, kinds=kinds, store=store, frames=frames, brain=brain, digested=digested, tones=tones,
                        conn=conn, mouth=SimpleNamespace(_settings=Settings(voice=POINTE_VOICE)), tmp=tmp_path)

    def setup():
        """Inside the test's loop: the sessions, the call, and mika in focus."""
        d.state.conn, d.state.front, d.state.mouth, d.state.meeting = conn, front, c.mouth, None
        d.state.user_started_at = d.state.user_stopped_at = d.state.user_heard_at = 0.0
    c.setup = setup
    yield c
    d.state.conn = d.state.front = d.state.mouth = None


async def agents_join(c):
    c.setup()
    for name in ("mika", "luke"):
        await c.d.AGENTS.register(c.store.get(name))
    c.mika, c.luke = c.d.REGISTRY.sessions["agent-mika"], c.d.REGISTRY.sessions["agent-luke"]


async def with_mika(c):
    await agents_join(c)
    c.d.REGISTRY.set_active(c.mika.id)
    c.d.REGISTRY.mode = "session"
    c.d.DIRECT_ENTERED.touch()
    assert c.d._direct_session() is c.mika


async def hear(c, words):
    """Words as the ears' final transcript hands them over (SonioxEars._take's last steps)."""
    if await c.d._direct_entry_words(words):
        return True
    took = await c.d._direct_take(words)
    if took is not True:
        await c.d.on_user_utterance(words)
    return took


async def answer(c, session, text, kind="openclaw", feed=True):
    """The agent finishes its turn: the record gets the reply, and the daemon's feed reports it."""
    harness = c.kinds[kind]
    turn = harness.got[-1]["turn"]
    harness.answers[turn].set_result(base.Reply(text))
    for _ in range(50):
        if not session.busy:
            break
        await asyncio.sleep(0.01)
    if feed:
        await c.d.feed(session, f"[{kind} {c.d.FINISHED_MARK} {c.d.FINAL_MARK}{text}", True)
    await asyncio.sleep(0.02)
    return turn


def said(c, since=0):
    """(voice, text) for each line that went to the mouth, in order: the voice is the one the mouth was in."""
    voice, out = POINTE_VOICE, []
    for frame in c.frames:
        if isinstance(frame, TTSUpdateSettingsFrame):
            voice = frame.delta.voice
        elif isinstance(frame, TTSSpeakFrame):
            out.append((voice, frame.text))
    return out[since:]


def texts(c, voice=None):
    return [t for v, t in said(c) if voice is None or v == voice]


def run(scenario):
    asyncio.run(scenario)


# ---------- entry and exit ----------

@pytest.mark.parametrize("words", ["talk to mika", "Talk to Mika.", "I want to talk with mika", "דבר עם mika"])
def test_entering_by_voice_needs_no_model_and_sends_the_agent_nothing(talk, words):
    c = talk

    async def scenario():
        await agents_join(c)
        assert await hear(c, words) is True
        assert c.d.REGISTRY.mode == "session" and c.d._direct_session() is c.mika
    run(scenario())
    assert c.kinds["openclaw"].got == [], "no automatic hello: a turn costs the agent real tokens"
    assert said(c)[0][0] == POINTE_VOICE, "her name once, in Pointe's voice"
    assert ("מיקה" if direct.hebrew(words) else "mika") in said(c)[0][1], "spelled for the language that was spoken"


def test_the_first_entry_says_how_to_leave_and_later_ones_only_the_name(talk):
    c = talk

    async def scenario():
        await agents_join(c)
        await hear(c, "talk to mika")
        await hear(c, "back")
        await hear(c, "talk to mika")
    run(scenario())
    assert texts(c) == ["mika. Say back to leave.", "Back.", "mika."]
    assert c.d.REGISTRY.mode == "session"


def test_back_leaves_and_is_not_sent(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        assert await hear(c, "go back") is True
    run(scenario())
    assert c.d.REGISTRY.mode == "orchestrator" and c.kinds["openclaw"].got == []
    assert said(c) == [(POINTE_VOICE, "Back.")]
    assert c.d.DIRECT.caught["kind"] == "back", "shown on the screen, with Send to mika instead"


def test_after_leaving_her_a_request_that_names_no_session_is_asked_about_not_sent_to_her(talk, monkeypatch):
    """e2e-0120 (live, 2 of 2): "talk to hermes", a turn, "back", then "Tell it to stop." went to hermes, idle, while
    billing was the one working; 0.11.x asked "Stop which session?". Leaving her ends the conversation with her: she is
    neither the session talked with nor the fallback for words that name nobody."""
    c = talk
    billing = add(c.d, "b1", "billing")

    async def classify(message, sessions, tie=False, **_):
        return None  # "Stop." alone fits any session
    monkeypatch.setattr(c.d, "_classify_target", classify)

    async def scenario():
        await with_mika(c)
        await hear(c, "how is the weather today")
        await answer(c, c.mika, "Sunny and mild.")
        assert await hear(c, "back") is True
        assert c.d.REGISTRY.mode == "orchestrator"
        left = await c.d._route("Stop.", "Tell it to stop.")
        named = await c.d._route("Stop.", "Tell billing to stop.")
        her = await c.d._route("Book it.", "Tell mika to book it.")
        return left, named, her
    left, named, her = asyncio.run(scenario())
    assert left == ([], "unmatched"), "asked which session, never sent to the agent just left"
    assert named == ([billing], "named") and her == ([c.mika], "named"), "a name still goes where it says"


def test_a_request_that_only_mentions_an_agent_is_not_an_entry(talk):
    c = talk

    async def scenario():
        await agents_join(c)
        assert not await c.d._direct_entry_words("ask mika to go to the store and then talk to luke about the invoice")
        assert not await c.d._direct_entry_words("tell mika hello")
    run(scenario())
    assert c.d.REGISTRY.mode == "orchestrator"


def test_an_agent_set_to_as_a_brief_keeps_todays_path(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        c.d.AGENTS.set_profile(c.store.get("mika"), {"pipe": "brief"})
        assert c.d._direct_session() is None and await c.d._direct_take("book a table") is None
    run(scenario())


def test_a_person_the_agent_is_shared_with_does_not_get_the_direct_pipe(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        token = c.d.sessions_module.SENDER.set("Erin")
        try:
            assert c.d._direct_session() is None, "their words keep the checks of the path that has them"
        finally:
            c.d.sessions_module.SENDER.reset(token)
    run(scenario())


# ---------- the words, as said ----------

@pytest.mark.parametrize("words", ["book a table for seven", "תזמיני שולחן ל-7,  בבקשה…  and CC   luke",
                                   "um so like what's uh on my calendar", "yes"])
def test_the_words_reach_the_agent_byte_for_byte_and_no_model_sees_them(talk, words):
    c = talk

    async def scenario():
        await with_mika(c)
        assert await hear(c, words) is True
    run(scenario())
    message = c.kinds["openclaw"].got[0]["message"]
    tag, after = message.split("] ", 2)[-2:] if message.startswith("[Pointe voice brief") else message.split("] ", 1)
    assert message.endswith("] " + words) and after.encode() == words.encode()
    assert "[Dana, by voice through Pointe #" in message
    assert c.brain.messages == [] and c.brain.turns == 0, "the orchestrator's model is told nothing during the turn"
    mine = c.d._direct_status()["mine"]  # the screens show the words as said, above the reply they get
    assert mine["text"].encode() == words.encode() and mine["at"] > 0


def test_the_brief_goes_in_front_of_the_first_message_and_then_only_the_tag(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "book a table for seven")
        await answer(c, c.mika, "Done.")
        await hear(c, "and a taxi")
        await answer(c, c.mika, "Done.")
        c.d.AGENTS.set_profile(c.store.get("mika"), {"length": "brief"})
        await hear(c, "thanks, that is all")
    run(scenario())
    first, second, third = [g["message"] for g in c.kinds["openclaw"].got]
    assert first.startswith("[Pointe voice brief v1 #") and first.count("[Dana, by voice through Pointe #") == 1
    digest = first.split("#", 1)[1][:4]
    assert second == f"[Dana, by voice through Pointe #{digest}] and a taxi"
    assert third.startswith("[Pointe voice brief v1 #") and digest not in third, "the profile changed: the new brief goes"


def test_a_hermes_agent_gets_the_brief_as_instructions_with_every_message(talk):
    c = talk

    async def scenario():
        await agents_join(c)
        await hear(c, "talk to luke")
        await hear(c, "is friday free")
        await answer(c, c.luke, "Yes.", "hermes")
        await hear(c, "and saturday")
    run(scenario())
    got = c.kinds["hermes"].got
    assert all(g["instructions"].startswith("[Pointe voice brief v1 #") for g in got)
    assert all(g["message"].startswith("[Dana, by voice through Pointe #") for g in got)


def test_the_turn_timing_gets_the_moment_the_agent_took_the_words(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "book a table for seven")
    run(scenario())
    assert "agent_submit" in c.d.state.timing.at and c.d.DIRECT.timings[0]["submit_ms"] < 300


def test_a_message_the_agent_cannot_take_is_said_in_pointes_voice(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(base, "SECRET", lambda agent: None)

    async def scenario():
        await with_mika(c)
        await hear(c, "book a table")
    run(scenario())
    assert said(c)[0][0] == POINTE_VOICE and said(c)[0][1].startswith("Not sent.")


# ---------- her reply, as written, in her voice ----------

def test_her_reply_is_read_as_written_in_her_voice_and_pointe_gets_its_own_voice_back(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        await answer(c, c.mika, "Friday is clear. Saturday has one call.")
        await c.d._say_fixed("Stopped.")
    run(scenario())
    assert said(c) == [(MIKA_VOICE, "Friday is clear."), (MIKA_VOICE, "Saturday has one call."), (POINTE_VOICE, "Stopped.")]
    assert c.brain.turns == 0 and c.digested == ["mika"], "the reader keeps notes in the background, and says nothing"


def test_with_keep_notes_off_no_model_sees_the_conversation_at_all(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        c.d.AGENTS.set_profile(c.store.get("mika"), {"notes": "off"})
        await hear(c, "is friday free")
        await answer(c, c.mika, "Friday is clear.")
        await hear(c, "is saturday free")
        await hear(c, "back")
        await answer(c, c.mika, "Saturday is booked.")  # after leaving: one line of Pointe's
        await hear(c, "talk to mika")
    run(scenario())
    assert c.digested == [] and texts(c, MIKA_VOICE) == ["Friday is clear.", "Saturday is booked."]
    told = " ".join(text for text, _ in c.conn.injector.fed)
    assert "Friday" not in told and "Saturday" not in told, "neither a late reply nor her history reaches the model"


def test_markdown_is_dropped_and_code_names_are_said_as_words(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "what changed")
        await answer(c, c.mika, "I **fixed** `load_rows` in src/app/load.py.")
    run(scenario())
    spoken = texts(c, MIKA_VOICE)
    assert len(spoken) == 1 and "*" not in spoken[0] and "`" not in spoken[0] and "/" not in spoken[0]
    assert "load rows" in spoken[0]


def test_what_follows_her_rule_line_is_shown_and_not_read(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "which flights fit")
        await answer(c, c.mika, "Two flights fit.\n\n---\n\n1. LY315 07:10\n2. BA164 16:40")
        return client_for(c.d).get("/voice/status").json()["direct"]
    view = asyncio.run(scenario())
    assert texts(c, MIKA_VOICE) == ["Two flights fit."]
    reply = view["replies"][-1]
    assert reply["screen"].startswith("1. LY315") and reply["how"] == "rule" and reply["state"] in ("speaking", "heard")
    assert c.tones[-1] is True, "one soft sound: there is more on the screen"


def test_a_long_reply_is_read_up_to_her_length_with_no_model_and_the_rest_is_shown(talk):
    c = talk
    long = " ".join(f"Point number {i} takes seven words here." for i in range(1, 10))

    async def scenario():
        await with_mika(c)
        c.d.AGENTS.set_profile(c.store.get("mika"), {"length": "concise"})
        await hear(c, "tell me everything")
        await answer(c, c.mika, long)
    run(scenario())
    spoken = texts(c, MIKA_VOICE)
    assert spoken == ["Point number 1 takes seven words here.", "Point number 2 takes seven words here."], \
        "Concise: two sentences"
    assert "Point number 3" in c.d.REPLIES.last("mika").screen and "Point number 9" in c.d.REPLIES.last("mika").screen


def test_a_reply_that_cannot_be_read_gets_one_fixed_line_in_pointes_voice(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "show me the command")
        await answer(c, c.mika, "```\nrm -rf build\n```")
    run(scenario())
    assert said(c) == [(POINTE_VOICE, "It is on your screen.")], "her voice never says what she did not write"


def test_hebrew_in_hebrew_out_and_pointes_own_lines_are_hebrew_too(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "מה יש לי ביום שישי?")
        await answer(c, c.mika, "יום שישי פנוי. בשבת יש שיחה אחת.")
        await hear(c, "תראי לי את הפקודה")
        await answer(c, c.mika, "```\nls\n```")
    run(scenario())
    assert said(c) == [(MIKA_VOICE, "יום שישי פנוי."), (MIKA_VOICE, "בשבת יש שיחה אחת."), (POINTE_VOICE, "זה על המסך שלך.")]
    assert c.kinds["openclaw"].got[0]["message"].endswith("] מה יש לי ביום שישי?")
    assert c.mika.harness_data["adherence"] == [True, True]


def test_a_failed_turn_is_said_by_pointe_never_by_her(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        harness = c.kinds["openclaw"]
        harness.answers[harness.got[-1]["turn"]].set_exception(base.AgentError("the turn failed."))
        await asyncio.sleep(0.05)
        await c.d.feed(c.mika, f"[openclaw {c.d.FINISHED_MARK} {c.d.FINAL_MARK}No answer from mika: the turn failed.", True)
    run(scenario())
    assert said(c) == [(POINTE_VOICE, "No answer from mika: the turn failed.")]


# ---------- no repeats ----------

def test_a_reply_that_streams_then_finishes_then_is_reported_twice_says_each_sentence_once(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        harness = c.kinds["openclaw"]
        turn = harness.got[-1]["turn"]
        for text in ("Friday is cl", "Friday is clear. Satur", "Friday is clear. Saturday has one call. Sun"):
            harness.streamed(c.mika, turn, text=text)
            await asyncio.sleep(0.02)
        assert texts(c, MIKA_VOICE) == ["Friday is clear.", "Saturday has one call."], "one sentence is held back"
        final = "Friday is clear. Saturday has one call. Sunday is free."
        await answer(c, c.mika, final)
        await c.d.feed(c.mika, f"[openclaw {c.d.FINISHED_MARK} {c.d.FINAL_MARK}{final}", True)  # its record, seen again
        await asyncio.sleep(0.02)
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["Friday is clear.", "Saturday has one call.", "Sunday is free."]
    assert len(c.d.REPLIES.records) == 1 and c.d.REPLIES.said_twice() == []


def test_a_correction_after_a_sentence_was_said_does_not_say_it_again(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        harness = c.kinds["openclaw"]
        harness.streamed(c.mika, harness.got[-1]["turn"], text="Friday is clear. Saturday")
        await asyncio.sleep(0.02)
        await answer(c, c.mika, "Friday is open. Saturday has one call.")
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["Friday is clear.", "Saturday has one call."]
    assert c.d.REPLIES.last("mika").text.startswith("Friday is open."), "the screen shows the final text"


def test_again_replays_the_last_reply_without_a_new_turn(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        await answer(c, c.mika, "Friday is clear.")
        c.d._direct_mouth_stopped()
        assert await hear(c, "say that again") is True
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["Friday is clear.", "Friday is clear."]
    assert len(c.kinds["openclaw"].got) == 1, "the agent is not asked again"


def test_again_with_nothing_to_repeat_is_a_line_of_pointes(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "again")
    run(scenario())
    assert said(c) == [(POINTE_VOICE, "There is no reply to say again yet.")] and c.kinds["openclaw"].got == []


# ---------- barge-in, go on, backchannels ----------

async def cut_while_speaking(c, heard_text):
    """Her reply is playing; the mouth reports `heard_text`, then the owner's voice cuts it."""
    c.d.REPLIES.mouth_said(heard_text)
    c.d._direct_cut(time.time() - 1.0)


def test_a_sentence_is_heard_when_the_call_plays_its_words_not_when_the_mouth_makes_them(talk):
    """e2e-0120 live, both lab agents: every sentence of a reply was marked heard within about a second of her first
    word, while the call's client went on receiving her voice for 18 to 24 seconds. The word frames were read before
    the output transport, which holds each one until its time, so "heard" ran ahead of the voice: a cut found nothing
    unheard, "go on" had nothing to say, and the screen marked every sentence said at once. The heard writer is after
    the transport now, in both pipelines."""
    from pipecat.frames.frames import TTSTextFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.tests.utils import run_test

    c = talk
    heard: list[str] = []
    c.d.REPLIES.mouth_said = heard.append

    async def tap(processor):
        await run_test(Pipeline([processor]), frames_to_send=[TTSTextFrame("Friday", aggregated_by="word")])
    asyncio.run(tap(c.d.BotSpeechTap()))
    assert heard == [], "before the transport the words are only made, not played"
    asyncio.run(tap(c.d.PlayedTap()))
    assert heard == ["Friday"]
    source = Path(c.d.__file__).read_text()
    outputs = [m.start() for m in re.finditer(r"WhisperOut\(\), transport\.output\(\)", source)]
    assert len(outputs) == 2 and all(source[at:at + 80].count("PlayedTap()") == 1 for at in outputs), \
        "every call pipeline has the heard writer right after its output transport"


@pytest.mark.parametrize("speed", [0.8, 1.5])
def test_how_far_a_cut_reply_got_follows_the_calls_speed(talk, monkeypatch, speed):
    """At "speak faster" the voice plays 1.5 times as many letters a second: a fixed 14 marked heard sentences cut, and
    "go on" said them twice (at 0.8, one never heard was marked heard)."""
    c = talk
    got = []
    c.d.REPLIES.playing = "r1"
    monkeypatch.setattr(c.d.REPLIES, "mouth_stopped", lambda interrupted, heard_chars: got.append(heard_chars))
    monkeypatch.setattr(c.d, "_call_speed", lambda: speed)
    c.d._direct_cut(time.time() - 2.0)
    assert abs(got[0] - 2.0 * c.d.SPOKEN_CHARS_PER_SEC * speed) <= 1


def test_words_over_her_reply_are_sent_and_the_unheard_rest_is_never_read_on_its_own(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "walk me through friday")
        await answer(c, c.mika, "One is here. Two is here. Three is here.")
        await cut_while_speaking(c, "One is here.")
        await hear(c, "actually what about saturday")
        view = c.d._direct_status()
        await answer(c, c.mika, "Saturday is free.")
        return view
    view = asyncio.run(scenario())
    assert [g["message"].split("] ")[-1] for g in c.kinds["openclaw"].got] == ["walk me through friday",
                                                                              "actually what about saturday"]
    assert texts(c, MIKA_VOICE) == ["One is here.", "Two is here.", "Three is here.", "Saturday is free."], \
        "each handed to the mouth once: the two that were cut are not said again"
    assert view["can_continue"] and [s["state"] for s in view["replies"][0]["sentences"]] == ["heard", "cut", "cut"]


def test_go_on_continues_from_the_first_sentence_not_heard(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "walk me through friday")
        await answer(c, c.mika, "One is here. Two is here. Three is here.")
        await cut_while_speaking(c, "One is here.")
        assert await hear(c, "go on") is True
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["One is here.", "Two is here.", "Three is here.", "Two is here.", "Three is here."]
    assert len(c.kinds["openclaw"].got) == 1 and c.d.REPLIES.said_twice() == []


@pytest.mark.parametrize("sound", ["mm-hm", "okay", "כן"])
def test_a_backchannel_over_her_voice_is_not_sent_and_she_goes_on(talk, sound):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "walk me through friday")
        await answer(c, c.mika, "One is here. Two is here.")
        await cut_while_speaking(c, "One is here.")
        assert await hear(c, sound) is True
    run(scenario())
    assert len(c.kinds["openclaw"].got) == 1, "a listener's sound is not a message"
    assert texts(c, MIKA_VOICE) == ["One is here.", "Two is here.", "Two is here."]
    assert c.d.DIRECT.caught["kind"] == "listening"


def test_a_noise_that_cut_her_with_no_words_lets_her_go_on(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(c.d, "REPLY_RESUME_SECS", 0.15)

    async def scenario():
        await with_mika(c)
        await hear(c, "walk me through friday")
        await answer(c, c.mika, "One is here. Two is here.")
        c.d.state.last_user_speech_at = time.time() - 5
        await cut_while_speaking(c, "One is here.")
        await asyncio.sleep(0.4)
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["One is here.", "Two is here.", "Two is here."]


def test_a_reply_that_arrives_while_the_owner_speaks_is_not_said_over_them(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(c.d, "USER_GAP_SECS", 0.05)

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        c.d.state.user_started_at, c.d.state.user_stopped_at = time.time(), 0.0  # mid-sentence
        await answer(c, c.mika, "Friday is clear.")
        assert texts(c, MIKA_VOICE) == [], "never over the owner's voice"
        c.d.state.user_stopped_at = time.time()  # a noise, no words: once it is quiet, it is played
        await asyncio.sleep(0.5)
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["Friday is clear."]


def test_after_more_than_a_few_words_the_reply_that_waited_stays_on_the_screen(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(c.d, "USER_GAP_SECS", 0.05)

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        c.d.state.user_started_at, c.d.state.user_stopped_at = time.time(), 0.0
        await answer(c, c.mika, "Friday is clear.")
        c.d.state.user_stopped_at = time.time()
        await hear(c, "never mind that, I need you to move the dentist to next week")
    run(scenario())
    assert texts(c, MIKA_VOICE) == [] and len(c.kinds["openclaw"].got) == 2
    assert c.d.REPLIES.get(c.kinds["openclaw"].got[0]["turn"]).state() == "cut", "on the screen, with Continue"


# ---------- stop and cancel ----------

def test_stop_while_she_works_stops_her_work_and_is_not_sent(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "clean up the downloads folder")
        assert await hear(c, "stop") is True
        await asyncio.sleep(0.05)
        await c.d.feed(c.mika, f"[openclaw {c.d.FINISHED_MARK} {c.d.FINAL_MARK}No answer from mika: the turn was stopped.", True)
    run(scenario())
    harness = c.kinds["openclaw"]
    assert len(harness.got) == 1 and harness.stops == [harness.got[0]["turn"]]
    assert said(c) == [(POINTE_VOICE, "Stopped.")], "once: the stopped turn's own failure line is not said after it"


def test_a_stop_that_is_not_confirmed_is_said_and_her_answer_is_never_read(talk):
    c = talk
    c.kinds["openclaw"].stop_works = False

    async def scenario():
        await with_mika(c)
        await hear(c, "clean up the downloads folder")
        await hear(c, "stop")
        await answer(c, c.mika, "I deleted forty files.")
        return c.d._direct_status()
    view = asyncio.run(scenario())
    assert said(c) == [(POINTE_VOICE, "I could not stop her. I will not read the answer.")]
    assert view["replies"][-1]["silenced"] and view["replies"][-1]["text"] == "I deleted forty files."


def test_stop_while_she_only_speaks_cuts_her_voice_and_calls_no_one(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "walk me through friday")
        await answer(c, c.mika, "One is here. Two is here.")
        await cut_while_speaking(c, "One is here.")
        await hear(c, "עצרי")
    run(scenario())
    assert c.kinds["openclaw"].stops == [] and len(c.kinds["openclaw"].got) == 1
    assert texts(c, POINTE_VOICE) == [], "silence is the answer"


def test_words_said_while_she_works_are_added_to_the_turn_where_the_framework_can(talk):
    c = talk
    c.kinds["openclaw"].steers = True

    async def scenario():
        await with_mika(c)
        await hear(c, "book a table for seven")
        await hear(c, "make it eight, and outside")
        await answer(c, c.mika, "Booked for eight, outside.")
    run(scenario())
    harness = c.kinds["openclaw"]
    assert len(harness.got) == 1 and harness.stops == [], "it never cancels"
    assert harness.added[0].endswith("] make it eight, and outside")
    assert texts(c, MIKA_VOICE) == ["Booked for eight, outside."]


def test_where_it_cannot_steer_the_words_wait_behind_the_running_turn(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "book a table for seven")
        await hear(c, "make it eight")
    run(scenario())
    assert len(c.kinds["openclaw"].got) == 2 and c.kinds["openclaw"].stops == []


# ---------- approvals ----------

def test_a_yes_to_a_read_out_is_the_approvals_and_any_other_yes_is_words_for_her(talk, monkeypatch):
    c = talk
    pending = {"on": True}

    async def answer_permission(text, deny_only=False):
        if pending["on"] and text in ("yes", "no"):
            c.d.state.utterance_spent = True
    monkeypatch.setattr(c.d, "_answer_permission", answer_permission)

    async def scenario():
        await with_mika(c)
        assert await hear(c, "yes") is True
        assert c.kinds["openclaw"].got == [], "the approval's yes is not sent into the conversation"
        assert c.d.DIRECT.caught["kind"] == "approval"
        pending["on"] = False
        await hear(c, "yes")
    run(scenario())
    assert [g["message"].split("] ")[-1] for g in c.kinds["openclaw"].got] == ["yes"]


def test_typed_words_go_to_her_word_for_word_and_a_typed_yes_approves_nothing(talk, monkeypatch):
    """The Type button in a conversation went to Pointe's model: reworded, sent without the brief's tag, and a typed
    "back" or "stop" was read by the model, not caught."""
    c = talk
    to_brain: list = []

    async def answer_permission(text, deny_only=False):
        if text == "yes" and not c.d.state.heard.typed and not c.d.state.heard_own_words:
            c.d.state.utterance_spent = True
    monkeypatch.setattr(c.d, "_answer_permission", answer_permission)

    async def push(frame, direction=None):
        to_brain.append(frame)
    c.conn.injector.push_frame = push

    async def scenario():
        await with_mika(c)
        await c.d._user_text("yes")
        await c.d._user_text("book a table for seven")
        await c.d._user_text("back")
    run(scenario())
    assert [g["message"].split("] ")[-1] for g in c.kinds["openclaw"].got] == ["yes", "book a table for seven"]
    assert "[Dana, by voice through Pointe #" in c.kinds["openclaw"].got[0]["message"]
    assert to_brain == [] and c.brain.messages == []
    assert c.d.REGISTRY.mode == "orchestrator" and texts(c)[-1] == "Back."


def test_an_approval_is_read_out_in_pointes_voice_right_after_her_words(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "delete the build folder")
        harness = c.kinds["openclaw"]
        harness.streamed(c.mika, harness.got[-1]["turn"], text="I need to run one command. Shall")
        await asyncio.sleep(0.02)
        await c.d.BrainFront._speak(c.d.state.front, "mika wants to run: rm -rf build. Say yes or no.", "p1")
    run(scenario())
    assert said(c) == [(MIKA_VOICE, "I need to run one command."),
                       (POINTE_VOICE, "mika wants to run: rm -rf build. Say yes or no.")]


# ---------- Pointe by name, other agents ----------

def test_pointe_by_name_gets_one_turn_and_the_words_do_not_reach_her(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        return await c.d._direct_take("Pointe, what needs me?")
    took = asyncio.run(scenario())
    assert isinstance(took, str) and took.startswith("what needs me?") and "Do not send it to mika" in took
    assert c.kinds["openclaw"].got == [] and c.d.REGISTRY.mode == "session", "the conversation stays with her"


def test_pointe_stop_is_the_stop_command(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "clean up the downloads folder")
        assert await hear(c, "Pointe, stop") is True
    run(scenario())
    assert len(c.kinds["openclaw"].stops) == 1


def test_with_commands_only_after_pointe_a_bare_back_is_words_for_her(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        c.d.AGENTS.set_profile(c.store.get("mika"), {"after_pointe": "on"})
        await hear(c, "back")
        assert c.d.REGISTRY.mode == "session"
        await hear(c, "Pointe, back")
    run(scenario())
    assert [g["message"].split("] ")[-1] for g in c.kinds["openclaw"].got] == ["back"]
    assert c.d.REGISTRY.mode == "orchestrator"


def test_be_more_concise_in_a_conversation_sets_her_length_and_shows_the_catch(talk):
    """It changed Pointe's own reply length and said "Concise from now on.", while her replies, cut at her own profile
    length, stayed as long; the screen offered no "Send to mika instead"."""
    c = talk

    async def scenario():
        await with_mika(c)
        assert await c.d._setting_words("be more concise") is True
    before = c.d.PREFS.get("replies.length")
    run(scenario())
    assert c.d._agent_profile(c.mika).length == "concise" and c.d.PREFS.get("replies.length") == before
    assert texts(c)[-1] == "mika: Concise from now on." and c.d.DIRECT.caught["kind"] == "quick"
    assert c.kinds["openclaw"].got == []


def test_talk_to_luke_inside_a_conversation_moves_there_directly(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        assert await hear(c, "talk to luke") is True
        assert c.d._direct_session() is c.luke
        await hear(c, "is the invoice out")
    run(scenario())
    assert c.kinds["openclaw"].got == [] and len(c.kinds["hermes"].got) == 1


def test_passing_her_answer_on_is_left_to_pointes_read_back(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        return await c.d._direct_take("send that to luke")
    assert asyncio.run(scenario()) == "send that to luke" and c.kinds["hermes"].got == [], "only on a spoken yes"


# ---------- a reply after leaving ----------

def test_a_reply_that_comes_after_leaving_is_one_line_of_pointes_and_is_played_in_her_voice_on_return(talk):
    c = talk
    fed: list = []

    async def scenario():
        await with_mika(c)

        async def inject(text, respond):
            fed.append((text, respond))
        c.conn.injector.inject = inject
        await hear(c, "find me a dentist")
        await hear(c, "back")
        await answer(c, c.mika, "Doctor Levi has a slot on Monday.")
        assert texts(c, MIKA_VOICE) == [], "her voice is not used outside her conversation"
        line = c.d._VERBATIM[fed[-1][0]]
        await hear(c, "talk to mika")
        return line
    line = asyncio.run(scenario())
    assert line == "mika replied."
    assert not any("Levi" in text for text, _ in fed if "finished its turn" in text), "the fixed line, never her words"
    assert texts(c, MIKA_VOICE) == ["Doctor Levi has a slot on Monday."], "kept verbatim, played once she is opened"


def test_read_all_holds_for_a_reply_that_comes_after_leaving(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        c.d.AGENTS.set_profile(c.store.get("mika"), {"length": "brief", "long_replies": "all"})
        await hear(c, "walk me through friday")
        await hear(c, "back")
        await answer(c, c.mika, "One is here. Two is here. Three is here.")
        await hear(c, "talk to mika")
    run(scenario())
    assert texts(c, MIKA_VOICE) == ["One is here.", "Two is here.", "Three is here."]


# ---------- presence ----------

def test_while_she_works_there_is_one_sound_and_then_one_line_of_pointes_never_hers(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(c.d, "DIRECT_SOUND_SECS", 0.05)
    monkeypatch.setattr(c.d, "DIRECT_LINE_SECS", 0.15)

    async def scenario():
        await with_mika(c)
        await hear(c, "find me a dentist")
        assert c.tones == [True], "a short sound: she has the words"
        await asyncio.sleep(0.4)
    run(scenario())
    assert c.tones == [True, False] and said(c) == [(POINTE_VOICE, "mika is still working.")]


def test_her_first_words_end_the_wait_before_any_line_about_it(talk, monkeypatch):
    c = talk
    monkeypatch.setattr(c.d, "DIRECT_SOUND_SECS", 0.1)
    monkeypatch.setattr(c.d, "DIRECT_LINE_SECS", 0.2)

    async def scenario():
        await with_mika(c)
        await hear(c, "is friday free")
        await answer(c, c.mika, "Friday is clear.")
        await asyncio.sleep(0.35)
    run(scenario())
    assert said(c) == [(MIKA_VOICE, "Friday is clear.")] and c.tones == [True]


# ---------- the screens ----------

def test_the_status_carries_the_conversation_for_every_screen(talk):
    c = talk

    async def scenario():
        await agents_join(c)
        client = client_for(c.d)
        assert client.get("/voice/status").json()["direct"] is None
        await hear(c, "talk to mika")
        await hear(c, "is friday free")
        working = client.get("/voice/status").json()["direct"]
        await answer(c, c.mika, "Friday is clear.")
        await hear(c, "back")
        await hear(c, "talk to mika")
        await hear(c, "back")
        return working, client.get("/voice/status").json()["direct"]
    working, left = asyncio.run(scenario())
    assert working["agent"] == "mika" and working["state"] == "working" and working["pipe_label"] == "Word for word"
    assert working["send_instead"] == "Send to mika instead" and working["replies"] == []
    assert left is None


def test_send_instead_sends_the_caught_words_as_they_were_said(talk):
    c = talk

    async def scenario():
        await with_mika(c)
        await hear(c, "stop")
        caught = c.d._direct_status()["caught"]
        assert caught["said"] == "stop" and caught["did"] == "Stopped"
        await c.d._direct_send(c.mika, caught["said"])
    run(scenario())
    assert c.kinds["openclaw"].got[0]["message"].endswith("] stop")


def test_the_send_button_sends_only_the_words_that_were_caught_never_a_screens_own(talk):
    """Any screen may press Send to mika instead, the owner's phone too: it cannot be used to put other words in front
    of the agent."""
    c = talk

    async def scenario():
        await with_mika(c)
        client = client_for(c.d)
        nothing = client.post("/voice/direct", json={"do": "send", "text": "delete the calendar"})
        assert nothing.status_code == 409 and nothing.json()["detail"] == "nothing was caught to send"
        await hear(c, "stop")
        other = client.post("/voice/direct", json={"do": "send", "text": "delete the calendar"})
        assert other.status_code == 409 and other.json()["detail"] == "those are not the words that were caught"
        assert c.kinds["openclaw"].got == [], "nothing reached her"
        assert client.post("/voice/direct", json={"do": "send", "text": "stop"}).status_code == 200
    run(scenario())
    (sent,) = c.kinds["openclaw"].got
    assert sent["message"].endswith("] stop")


# ---------- the profile: the routes and the command line ----------

def test_the_profile_routes_show_the_exact_brief_and_refuse_a_wrong_value_whole(talk):
    c = talk

    async def scenario():
        await agents_join(c)
    run(scenario())
    client = client_for(c.d)
    seen = client.get("/voice/agents/mika/profile").json()
    assert seen["profile"]["refer"] == "she" and seen["brief"].startswith("[Pointe voice brief v1 #")
    assert "In front of the first message" in seen["how"] and "Dana" in seen["agents_md"]
    refused = client.post("/voice/agents/mika/profile", json={"length": "brief", "refer": "queen"})
    assert refused.status_code == 409 and refused.text == "Refer to as is one of: she, he, they, it."
    assert client.get("/voice/agents/mika/profile").json()["profile"]["length"] == "detailed", "all of them or none"
    changed = client.post("/voice/agents/mika/profile", json={"length": "brief", "style": "Dry."}).json()
    assert changed["changed"] == ["length", "style"] and changed["hash"] != seen["hash"]
    assert agents.Store(c.tmp).get("mika").profile["length"] == "brief", "kept in agents.json, next to the address"
    assert client.get("/voice/agents/nobody/profile").status_code == 404


def test_pointe_agent_set_and_show_change_and_print_the_profile(talk, monkeypatch, capsys):
    c = talk

    async def scenario():
        await agents_join(c)
    run(scenario())
    client = client_for(c.d)
    import hub_nodes

    def daemon(method, path, body=None, timeout=10):
        got = client.request(method, path, json=body)
        if got.status_code != 200:
            raise SystemExit(got.text)
        return got.json()
    monkeypatch.setattr(hub_nodes, "_daemon", daemon)
    agents.main(["set", "mika", "style", "Dry", "humour,", "no", "pleasantries."])
    assert "Style is now Dry humour, no pleasantries." in capsys.readouterr().out
    agents.main(["show", "mika"])
    out = capsys.readouterr().out
    assert "refer           she" in out and "Style they asked for: Dry humour, no pleasantries." in out
    agents.main(["show", "mika", "--agents-md"])
    assert capsys.readouterr().out.startswith("## Voice (Pointe)")
    with pytest.raises(SystemExit) as refused:
        agents.main(["set", "mika", "speed", "3"])
    assert "0.8" in str(refused.value)


def test_a_voice_set_on_her_profile_is_the_one_the_voices_screen_keeps(talk, tmp_path, monkeypatch):
    """The profile's Voice was shadowed by the voice Pointe had picked and kept for her: one source of truth now."""
    from prefs import Prefs
    c = talk
    monkeypatch.setattr(c.d.voices, "PREFS", Prefs(tmp_path / "prefs.json"))
    monkeypatch.setattr(c.d.voices, "MOUTH", lambda: "elevenlabs:eleven_v4_turbo")
    c.d.voices.choose("mika", MIKA_VOICE)  # as kept by an earlier pick
    c.d.AGENTS.set_profile(c.store.get("mika"), {"voice": "nPczCjzI2devNBz1zQrb"})
    assert c.d.voices.agent_voice("mika") == "nPczCjzI2devNBz1zQrb"
    c.d.AGENTS.set_profile(c.store.get("mika"), {"voice": "default"})
    assert "elevenlabs" not in c.d.voices.PREFS.get("voices.agents").get("mika", {})


def test_the_voice_seam_reads_the_agents_voice_from_its_profile(talk):
    c = talk

    async def scenario():
        await agents_join(c)
    run(scenario())
    assert c.d._profile_voice("mika", "he") == MIKA_VOICE and c.d._profile_voice("luke", "") == ""
    c.d.AGENTS.set_profile(c.store.get("mika"), {"voice_fallback": {"he": "sarah"}})
    assert c.d._profile_voice("mika", "he") == "sarah" and c.d._profile_voice("mika", "en") == MIKA_VOICE
