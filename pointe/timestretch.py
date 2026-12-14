"""The speaking speed, set by Pointe itself after the voice is made (docs/features/quick-settings.md).

A vendor's own speed setting is not one thing. Measured on one line, 2026-11-30, asked for 0.8x, 1x and 1.2x:
ElevenLabs v4 Turbo, the default voice, took 4.07, 4.15 and 4.00 seconds (it ignores the setting); Soniox 4.18, 4.05
and 3.50; ElevenLabs Flash 3.69, 3.00 and 2.32. Gemini has no setting at all, and none goes past 1.2x on ElevenLabs.
So the voice is always asked for at normal speed, and the speed is made here: the same steps on every voice, 0.8x to
1.5x, with the pitch kept.

How: WSOLA, the standard way to change the length of speech without changing its pitch. The audio is cut into 30 ms
frames half over each other; frames are taken from the input faster (or slower) than they are laid down, and each is
taken from the place near where it should be that best continues the one before, so a pitch period is never cut in
two. It runs on each piece of audio as it arrives. What it adds before the first sound: it needs 30 ms of the voice's
audio in hand before it gives the first 15 ms back, and audio arrives from a vendor faster than it is played.

At 1x nothing here touches the audio.

Standard library and numpy only.
"""

import numpy as np

FRAME_SECS = 0.030  # one frame: two to six pitch periods of a voice
SEARCH_SECS = 0.008  # how far from its place a frame may be taken: one period of the lowest voice, each way
LOOKAHEAD_SECS = FRAME_SECS  # audio needed in hand before the first sound comes out


class Stretch:
    """One utterance, made `speed` times as fast, pitch kept: 16-bit mono audio in (`feed`), the same out; `flush` at
    its end gives what is left."""

    def __init__(self, rate: int, speed: float) -> None:
        self.rate, self.speed = rate, float(speed)
        self.n = int(rate * FRAME_SECS) // 2 * 2
        self.hop = self.n // 2  # what each frame adds to the output
        self.step = self.hop * self.speed  # how far apart frames are taken from the input
        self.search = int(rate * SEARCH_SECS)
        self.window = np.hanning(self.n + 1)[:-1]  # periodic: two of them, half over each other, add up to one
        self.buf = np.zeros(0, dtype=np.float32)
        self.base = 0  # where buf[0] is in the whole input
        self.k = 0  # frames laid down
        self.last = 0  # where the last frame was taken from
        self.tail = np.zeros(self.hop, dtype=np.float32)
        self.odd = b""  # half a sample left over by a piece of odd length

    def _cut(self, start: int, length: int) -> np.ndarray:
        """`length` samples of the input from `start`, zeros past its end."""
        a = max(0, start - self.base)
        piece = self.buf[a:a + length]
        return piece if len(piece) == length else np.concatenate([piece, np.zeros(length - len(piece), dtype=np.float32)])

    def _run(self, final: bool) -> bytes:
        out = []
        while True:
            ideal = int(round(self.k * self.step))
            low, high = (max(0, ideal - self.search), ideal + self.search) if self.k else (0, 0)
            have = self.base + len(self.buf)
            if high + self.n > have and (not final or ideal >= have):
                break
            start = low
            if self.k:
                # the samples that came right after the last frame in the input: what this frame should sound like
                natural = self._cut(self.last + self.hop, self.n)
                region = self._cut(low, high - low + self.n)
                alike = np.correlate(region, natural, "valid")
                energy = np.convolve(region * region, np.ones(self.n, dtype=np.float32), "valid")
                start = low + int(np.argmax(alike / np.sqrt(energy + 1e-9)))
            frame = self._cut(start, self.n) * self.window
            out.append(self.tail + frame[:self.hop])
            self.tail = frame[self.hop:]
            self.last, self.k = start, self.k + 1
            keep = min(self.last + self.hop, max(0, int(round(self.k * self.step)) - self.search))
            if keep > self.base:
                self.buf, self.base = self.buf[keep - self.base:], keep
        if final:
            out.append(self.tail)
            self.tail = np.zeros(self.hop, dtype=np.float32)
        if not out:
            return b""
        return (np.clip(np.concatenate(out), -1.0, 1.0) * 32767).astype(np.int16).tobytes()

    def feed(self, pcm: bytes) -> bytes:
        pcm = self.odd + pcm
        self.odd = pcm[len(pcm) // 2 * 2:]
        samples = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
        self.buf = np.concatenate([self.buf, samples])
        return self._run(final=False)

    def flush(self) -> bytes:
        return self._run(final=True)


def stretch(pcm: bytes, rate: int, speed: float) -> bytes:
    """A whole clip at `speed`, pitch kept; the clip itself at 1x."""
    if abs(speed - 1.0) < 0.005:
        return pcm
    s = Stretch(rate, speed)
    return s.feed(pcm) + s.flush()


def processor(speed_now):
    """The step right after the mouth in the call: each utterance's audio at the speed `speed_now()` gives when the
    utterance starts, so a new speed is heard from the next sentence. Everything after it (the echo guard's mirror,
    the phone, the page) gets the audio as it will be heard, at its real length."""
    from pipecat.frames.frames import InterruptionFrame, TTSAudioRawFrame, TTSStartedFrame, TTSStoppedFrame
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    class Speed(FrameProcessor):
        def __init__(self):
            super().__init__()
            self.now: Stretch | None = None
            self.context = None  # the utterance being said; its speed was read once, when its first audio came
            self.open = False
            self.rate = 0

        async def _end(self, direction, drop: bool = False) -> None:
            if self.now is not None and not drop:
                left = self.now.flush()
                if left:
                    await self.push_frame(TTSAudioRawFrame(audio=left, sample_rate=self.rate, num_channels=1,
                                                           context_id=self.context), direction)
            self.now, self.context, self.open = None, None, False

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if direction != FrameDirection.DOWNSTREAM:
                return await self.push_frame(frame, direction)
            if isinstance(frame, InterruptionFrame):
                await self._end(direction, drop=True)  # cut off: what was left is not said
            elif isinstance(frame, (TTSStartedFrame, TTSStoppedFrame)):
                await self._end(direction)
            elif isinstance(frame, TTSAudioRawFrame):
                context = getattr(frame, "context_id", None)
                if self.open and context != self.context:
                    await self._end(direction)
                if not self.open:
                    speed = float(speed_now() or 1.0)
                    self.open, self.context, self.rate = True, context, frame.sample_rate
                    self.now = None if abs(speed - 1.0) < 0.005 else Stretch(frame.sample_rate, speed)
                if self.now is None:
                    return await self.push_frame(frame, direction)  # normal speed: the audio as the voice made it
                made = self.now.feed(frame.audio)
                if not made:
                    return  # not enough in hand yet: it comes out with the next piece
                frame.audio = made
                frame.num_frames = len(made) // 2
            await self.push_frame(frame, direction)

    return Speed()
