"""The speaking speed is made by Pointe after the voice (pointe/timestretch.py): the same on every voice, 0.8x to
1.5x, with the pitch kept, and it reaches the audio of whichever device holds the call. The owner's report
(2026-11-30): the iPhone's speed "doesn't seem to work". It was sent to the vendor, and the default voice ignores it.

uv run --locked pytest -q tests/test_timestretch.py
"""

import asyncio
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]

import quick  # noqa: E402
import timestretch  # noqa: E402
from test_orchestrator import client_for, d  # noqa: E402,F401  (d is a fixture)

RATE = 24000
_spec = importlib.util.spec_from_file_location("voice_cast", ROOT / "bench" / "voice_cast.py")
voice_cast = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(voice_cast)


def voiced(seconds: float = 2.0, hz: float = 150.0) -> bytes:
    """A made-up voice: a pitch with its harmonics, in syllables four to a second, as 16-bit mono audio."""
    t = np.arange(int(RATE * seconds)) / RATE
    tone = sum(a * np.sin(2 * np.pi * hz * (i + 1) * t) for i, a in enumerate((1.0, 0.6, 0.4, 0.2)))
    syllables = 0.55 + 0.45 * np.sin(2 * np.pi * 4 * t)
    return (tone / np.abs(tone).max() * syllables * 0.6 * 32767).astype(np.int16).tobytes()


def seconds(pcm: bytes) -> float:
    return len(pcm) / 2 / RATE


def pitch(pcm: bytes) -> float:
    return voice_cast.pitch(np.frombuffer(pcm, dtype=np.int16).astype(np.float64) / 32768.0, RATE)


@pytest.mark.parametrize("speed", [s for s in quick.SPEEDS if s != 1.0])
def test_a_clip_plays_at_the_speed_asked_for_with_its_pitch_kept(speed):
    clip = voiced()
    made = timestretch.stretch(clip, RATE, speed)
    assert seconds(made) == pytest.approx(seconds(clip) / speed, rel=0.02), "1.5x is two thirds as long"
    assert pitch(made) == pytest.approx(pitch(clip), rel=0.02), "faster, not higher"
    loud, was = np.abs(np.frombuffer(made, dtype=np.int16)).max(), np.abs(np.frombuffer(clip, dtype=np.int16)).max()
    assert 0.7 * was < loud < 1.3 * was


def test_normal_speed_leaves_the_audio_exactly_as_the_voice_made_it():
    clip = voiced(0.5)
    assert timestretch.stretch(clip, RATE, 1.0) is clip


def test_audio_arriving_in_pieces_comes_out_the_same_as_all_at_once():
    clip = voiced(1.0)
    whole = timestretch.stretch(clip, RATE, 1.5)
    s = timestretch.Stretch(RATE, 1.5)
    pieces = b"".join(s.feed(clip[i:i + 941]) for i in range(0, len(clip), 941)) + s.flush()  # odd-sized pieces, as a vendor sends
    assert pieces == whole


def test_the_first_sound_needs_thirty_milliseconds_of_audio_in_hand_and_no_more():
    clip = voiced(1.0)
    s = timestretch.Stretch(RATE, 1.5)
    assert s.feed(clip[:int(RATE * 0.029) * 2]) == b""
    first = s.feed(clip[int(RATE * 0.029) * 2:int(RATE * 0.031) * 2])
    assert first, "the first sound is out once 30 ms of the voice is in hand"
    assert timestretch.LOOKAHEAD_SECS == 0.030


# ---------- the binding: the call's own pipeline, a mouth that ignores any speed (as the default voice does) ----------

def _run(speeds, lines=("One.", "Two.")):
    """Each line said through a mouth that makes the same second of audio whatever it is asked, then the speed step.
    `speeds` gives the device's speed when each line starts. Returns the seconds of audio that came out for each."""
    from pipecat.frames.frames import EndFrame, TTSAudioRawFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.frame_processor import FrameProcessor
    from pipecat.services.settings import TTSSettings
    from pipecat.services.tts_service import TTSService

    clip = voiced(1.0)
    said, out, asked = [], {}, iter(speeds)  # the speed is read once an utterance, when its first audio comes

    class Mouth(TTSService):
        def __init__(self):
            super().__init__(sample_rate=RATE, push_start_frame=True, push_stop_frames=True,
                             settings=TTSSettings(model="fake", voice="v", language=None))

        async def run_tts(self, text, context_id):
            said.append(text)
            for i in range(0, len(clip), 4800):  # a tenth of a second a piece
                yield TTSAudioRawFrame(audio=clip[i:i + 4800], sample_rate=RATE, num_channels=1, context_id=context_id)

    class Sink(FrameProcessor):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSAudioRawFrame):
                out[frame.context_id] = out.get(frame.context_id, 0) + len(frame.audio)
            await self.push_frame(frame, direction)

    async def go():
        task = PipelineTask(Pipeline([Mouth(), timestretch.processor(lambda: next(asked)), Sink()]),
                            params=PipelineParams(audio_out_sample_rate=RATE), enable_rtvi=False, idle_timeout_secs=None)
        await task.queue_frames([*(TTSSpeakFrame(line, append_to_context=False) for line in lines), EndFrame()])
        await PipelineRunner(handle_sigint=False).run(task)
    asyncio.run(asyncio.wait_for(go(), 20))
    return [round(n / 2 / RATE, 2) for n in out.values()]


@pytest.mark.serial
def test_the_speed_reaches_the_audio_even_when_the_voice_ignores_it():
    assert _run([1.5, 1.5]) == [pytest.approx(1 / 1.5, abs=0.03)] * 2


@pytest.mark.serial
def test_a_new_speed_is_heard_from_the_next_sentence_and_normal_speed_touches_nothing():
    assert _run([1.0, 0.8]) == [1.0, pytest.approx(1.25, abs=0.03)]


# ---------- the daemon: the speed of the device that holds the call ----------

def test_the_iphones_own_speed_is_the_calls_speed_when_the_iphone_holds_the_call(d, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="gemini:b", reader="gemini:r", checker="gemini:c", ears="soniox",
                                                     mouth="elevenlabs:eleven_v4_turbo"))
    client = client_for(d)
    assert client.post("/voice/prefs", json={"voice.speed": {"iphone": 1.5}}).status_code == 200
    assert client.post("/voice/prefs", json={"voice.speed": {"mac": 0.9}}).status_code == 200
    assert d._call_speed() == 1.0, "the page holds the call: its own speed, not the iPhone's"
    d.state.phone_socket = object()  # the iPhone app holds the call
    try:
        assert d._call_speed() == 1.5
    finally:
        d.state.phone_socket = None
    assert client.post("/voice/prefs", json={"voice.speed": {"iphone": 1.6}}).status_code == 400


def test_the_call_makes_the_speed_right_after_the_mouth_and_asks_no_vendor_for_it():
    source = (ROOT / "pointe" / "daemon.py").read_text()
    assert "voices.voice_out(mouth), mouth,\n                             timestretch.processor(_call_speed)," in source
    vendors_source = (ROOT / "pointe" / "vendors.py").read_text()
    assert "speed" not in vendors_source[vendors_source.index("def build_mouth("):].replace("speaking speed", "").replace(
        "speed settings", "").replace("normal speed", ""), "no mouth is built with a speed: the vendors' settings differ or are ignored"


def test_every_voice_has_a_speed_and_only_a_realtime_front_has_none():
    import voice_matrix
    for m in voice_matrix.MOUTHS:
        assert quick.speed_shown("brain", m.id), m.id
        row = next(f for f in voice_matrix.features(m.id, {m.vendor}) if f["id"] == "speed")
        assert row["state"] == "ok" and row["note"] == voice_matrix.SPEED_NOTE, m.id
    assert not quick.speed_shown("gemini", "elevenlabs:eleven_v4_turbo")


def test_the_steps_go_to_one_and_a_half_and_fastest_means_that():
    assert quick.SPEEDS == (0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5)
    assert quick.intent("fastest") == ("voice.speed", 1.5) and quick.intent("הכי מהר") == ("voice.speed", 1.5)
    assert quick.step(quick.SPEEDS, 1.2, quick.UP) == 1.3 and quick.step(quick.SPEEDS, 1.5, quick.UP) == 1.5
    assert quick.speed_line(1.4, 1.5, quick.UP, False) == "Fastest now." and quick.speed_line(1.5, 1.5, quick.UP, False) == "Already at fastest."
    assert quick.speed_line(1.2, 1.3, quick.UP, False) == "Faster now."
    assert quick.valid_speeds({"iphone": 1.5}) and not quick.valid_speeds({"iphone": 1.6})
    assert all(quick.COPY[name] and quick.COPY[name + "Hint"] for name in quick.SPEED_NAMES.values())
