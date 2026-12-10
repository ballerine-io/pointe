"""Every ears vendor gets only messages of its own protocol from Pointe, whatever a press, a release, a change of the
microphone setting or the start of a meeting does. Pointe reaches into each pipecat service (its socket, its session)
to ask for the last words of a press; a fake that took any message let Soniox's finalize go to OpenAI's ears, whose API
answers an event it does not take with an error, and pipecat's reconnect lost the press's words.

Each fake here answers a message outside its vendor's protocol the way the real API does: an error, then the link
closes. The same script runs against all five ears. Local Whisper has no socket: its end sign is the transcription
returning, and a press waits for it rather than for a fixed time."""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone  # noqa: E402
import ptt  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401  (d is a fixture)


class Strict:
    """A vendor link that takes only its own messages: anything else is an error, and the link is closed."""

    def __init__(self):
        self.taken, self.errors, self.closed = [], [], False

    def allowed(self, message) -> bool:
        raise NotImplementedError

    def take(self, message):
        if self.closed:
            raise ConnectionError("the vendor closed the link")
        if self.allowed(message):
            self.taken.append(message)
        else:
            self.errors.append(message)
            self.closed = True

    async def send(self, message):
        self.take(message)


def _typed(message, field: str, kinds: set) -> bool:
    try:
        return json.loads(message).get(field) in kinds
    except (TypeError, ValueError, AttributeError):
        return False


class SonioxSocket(Strict):
    # Soniox real-time: binary audio, and the control messages {"type": "finalize"} and {"type": "keepalive"}.
    def allowed(self, message):
        return isinstance(message, bytes) or _typed(message, "type", {"finalize", "keepalive"})


class OpenAISocket(Strict):
    # OpenAI realtime transcription: client events; a commit of an empty buffer is an error too.
    KINDS = {"input_audio_buffer.append", "input_audio_buffer.commit", "input_audio_buffer.clear", "session.update",
             "transcription_session.update"}

    def __init__(self):
        super().__init__()
        self.buffered = False

    def allowed(self, message):
        if not _typed(message, "type", self.KINDS):
            return False
        kind = json.loads(message)["type"]
        if kind == "input_audio_buffer.commit" and not self.buffered:
            return False  # input_audio_buffer_commit_empty
        self.buffered = kind == "input_audio_buffer.append" or (self.buffered and kind != "input_audio_buffer.commit")
        return True


class ElevenLabsSocket(Strict):
    # ElevenLabs realtime speech to text: audio chunks, each optionally committing.
    def allowed(self, message):
        return _typed(message, "message_type", {"input_audio_chunk"})


class GeminiSession(Strict):
    # Gemini Live through google-genai: realtime input is audio, or the end of the audio stream.
    def allowed(self, message):
        return set(message) <= {"audio", "audio_stream_end"} and bool(message)

    async def send_realtime_input(self, **kwargs):
        self.take(kwargs)


def _local(d):
    """Local Whisper as Pointe runs it: a segmented service, transcribing each segment after the voice stops."""
    from pipecat.frames.frames import TranscriptionFrame
    from pipecat.services.settings import STTSettings
    from pipecat.services.stt_service import SegmentedSTTService

    class LocalEars(SegmentedSTTService):
        took = 0.0  # how long a transcription takes: a long press on an older Mac takes seconds

        async def run_stt(self, audio: bytes):
            await asyncio.sleep(self.took)
            yield TranscriptionFrame("check the parser", "u", "t", None)

    return LocalEars(settings=STTSettings(model="whisper", language=None))


def _ears(d, monkeypatch, vendor):
    """The vendor's real pipecat service, as vendors.build_ears makes it, on a strict fake link (no key, no network)."""
    if vendor == "local":
        return _local(d), None
    monkeypatch.setenv(d.vendors.KEYS[vendor][0], "made-up")
    stt = d.vendors.build_ears(vendor, [])
    if vendor == "gemini":
        stt._session = link = GeminiSession()
    else:
        stt._websocket = link = {"soniox": SonioxSocket, "openai": OpenAISocket, "elevenlabs": ElevenLabsSocket}[vendor]()
    return stt, link


def _gate(d, monkeypatch, stt):
    d.PREFS.update({"microphone": "ptt"})
    gate = d.PttGate(stt)
    pushed = []

    async def push(frame, *a):
        pushed.append(frame)

    async def nothing():
        pass
    gate.push_frame = push
    gate.broadcast_interruption = nothing
    monkeypatch.setattr(d.FrameProcessor, "process_frame", lambda self, f, dirn: asyncio.sleep(0))
    return gate, pushed


def _audio(d):
    return d.InputAudioRawFrame(audio=b"\1\0" * 320, sample_rate=16000, num_channels=1)


async def _feed(d, gate, frame):
    await d.PttGate.process_frame(gate, frame, d.FrameDirection.DOWNSTREAM)


AFTER_TAIL = ptt.TAIL_SECS + ptt.LINK_SLACK_SECS + 0.05


@pytest.fixture(autouse=True)
def _always_on_after():
    yield
    if "daemon" in sys.modules:
        sys.modules["daemon"].PREFS.update({"microphone": "always"})


@pytest.mark.parametrize("vendor", ["soniox", "gemini", "openai", "elevenlabs", "local"])
def test_press_release_switch_and_meeting_send_each_ears_only_its_own_messages(d, monkeypatch, vendor):
    stt, link = _ears(d, monkeypatch, vendor)
    gate, _ = _gate(d, monkeypatch, stt)
    room = [False]
    monkeypatch.setattr(d, "_room_heard", lambda: room[0])

    async def script():
        now = time.time()
        await _feed(d, gate, phone.PttFrame(open=True))  # press
        for _ in range(3):
            await _feed(d, gate, _audio(d))
        await _feed(d, gate, phone.PttFrame(open=False))  # release
        await gate.tick(now + AFTER_TAIL)  # the tail ends: the last words are asked for
        d.PREFS.update({"microphone": "always"})  # switch: always on, mid-sentence...
        await gate.tick(now + 2)
        d.PREFS.update({"microphone": "ptt"})  # ...and back to push to talk, which finishes that sentence
        await gate.tick(now + 2.1)
        await gate.tick(now + 2 + AFTER_TAIL + 0.1)
        room[0] = True  # a meeting starts and takes the microphone
        await gate.tick(now + 4)
        await gate.tick(now + 4.1)

    asyncio.run(script())
    if link is None:
        return  # local Whisper: nothing is sent anywhere
    assert link.errors == [] and not link.closed, f"{vendor} was sent a message outside its protocol: {link.errors}"
    if vendor == "soniox":
        assert link.taken and all(json.loads(m)["type"] == "finalize" for m in link.taken)
    elif vendor == "gemini":
        assert link.taken and all(m == {"audio_stream_end": True} for m in link.taken)
    else:
        assert link.taken == []  # OpenAI and ElevenLabs end a segment on the voice detector's stop: nothing to ask


def test_the_strict_fakes_refuse_what_their_vendor_refuses():
    """The fakes are only worth their names if they fail: Soniox's finalize to OpenAI, an empty commit, a foreign
    message to ElevenLabs, a Gemini call with something else in it."""
    for link, wrong in ((OpenAISocket(), '{"type": "finalize"}'), (OpenAISocket(), '{"type": "input_audio_buffer.commit"}'),
                        (ElevenLabsSocket(), '{"type": "finalize"}'), (SonioxSocket(), '{"type": "commit"}')):
        asyncio.run(link.send(wrong))
        assert link.errors == [wrong] and link.closed
    gemini = GeminiSession()
    asyncio.run(gemini.send_realtime_input(text="hello"))
    assert gemini.closed


# ---------- local Whisper: the transcription returning is the press's end ----------

def _vad(d, stt, started: bool):
    from pipecat.frames.frames import VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame

    frame = VADUserStartedSpeakingFrame() if started else VADUserStoppedSpeakingFrame()
    return stt.process_frame(frame, d.FrameDirection.DOWNSTREAM)


def test_local_ears_end_a_press_when_their_transcription_returns_not_after_a_fixed_wait(d, monkeypatch):
    """A long press on local Whisper took longer to transcribe than the fixed 2 s wait: the press went empty, and its
    words arrived after it as a turn of their own."""
    stt = _local(d)
    stt.took = 0.3
    stt.process_frame = lambda frame, direction: asyncio.sleep(0)  # pipecat's own handling is not under test
    ends = []

    async def push(frame, *a):
        if isinstance(frame, d.PressEnd):
            ends.append(frame.why)
    stt.push_frame = push
    gate, _ = _gate(d, monkeypatch, stt)
    assert gate._commits is not None and d.state.ptt.final_wait == d.COMMIT_WAIT_SECS

    async def script():
        now = time.time()
        await _feed(d, gate, phone.PttFrame(open=True))
        await _vad(d, stt, True)
        await _feed(d, gate, phone.PttFrame(open=False))
        await _vad(d, stt, False)  # the segment goes to Whisper
        await gate.tick(now + AFTER_TAIL)
        assert ends == []  # Whisper is still transcribing
        await gate.tick(now + AFTER_TAIL + ptt.FINAL_WAIT_SECS + 0.1)  # past the old fixed wait: no empty send
        assert d.state.ptt.sendable() and d.state.ptt.final_due > now + AFTER_TAIL + ptt.FINAL_WAIT_SECS + 0.1
        async for _ in stt.run_stt(b"\0\0" * 1600):  # the segment's transcription returns, words first
            pass
        assert ends == ["transcribed"]

    asyncio.run(script())
