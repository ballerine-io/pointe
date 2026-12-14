"""Measure the cast: the median pitch and the pace of each voice in pointe/voice_casts.py, from one preview line.

    uv run --locked python -I bench/voice_cast.py [vendor ...]     a paid run: one short line a voice, with your keys

Each voice says the same English line through the daemon's own mouth (voices.synth), at normal speed. Pitch is the
median over voiced 40 ms frames of the autocorrelation peak between 60 and 400 Hz; pace is the line's words over the
seconds between its first and last sound. The numbers go into voice_casts.py by hand (`hz`, `wps`): they say which
voices are "lower" or "higher" and which two sound alike (voices.alike). One line a voice is a rough measure, good
for telling voices apart and nothing more; it says nothing of how a voice sounds to a person.

Take qa's BENCH.lock first and log the cost: about 70 letters a voice.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

os.environ.setdefault("CLAUDE_VOICE_STATE", tempfile.mkdtemp(prefix="voice-cast-"))  # never the live Pointe's settings
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

LINE = "Hi Dana, this is Robin. I finished, and two things are waiting for you."
MODELS = {"elevenlabs": "eleven_v4_turbo", "gemini": "gemini-3.8-flash-lite-tts", "openai": "gpt-4o-mini-tts",
          "soniox": "tts-rt-v2", "deepgram": "aura-2", "local": "kokoro-mlx"}
FRAME_SECS, LOW_HZ, HIGH_HZ = 0.04, 60, 400


def pitch(samples: np.ndarray, rate: int) -> float | None:
    """The median pitch of the voiced frames, in hertz; None when too little of it is voiced."""
    size = int(rate * FRAME_SECS)
    loud = np.sqrt(np.mean(samples ** 2)) * 0.5
    found = []
    for start in range(0, len(samples) - size, size // 2):
        frame = samples[start:start + size] - np.mean(samples[start:start + size])
        if np.sqrt(np.mean(frame ** 2)) < loud:
            continue
        corr = np.correlate(frame, frame, "full")[size - 1:]
        low, high = rate // HIGH_HZ, rate // LOW_HZ
        lag = low + int(np.argmax(corr[low:high]))
        if corr[lag] > 0.5 * corr[0]:
            found.append(rate / lag)
    return float(np.median(found)) if len(found) >= 10 else None


def pace(samples: np.ndarray, rate: int, words: int) -> float:
    """Words a second, between the first and the last sound."""
    level = np.abs(samples)
    loud = np.nonzero(level > 0.05 * level.max())[0]
    return words / max(0.1, (loud[-1] - loud[0]) / rate)


def measure(pcm: bytes, rate: int, line: str = LINE) -> tuple[float | None, float]:
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float64) / 32768.0
    return pitch(samples, rate), pace(samples, rate, len(line.split()))


async def run(wanted: list[str]) -> None:
    from loguru import logger

    logger.remove()
    from pointe import vendors
    from pointe import voice_casts
    from pointe import voices

    letters = 0
    for vendor, cast in voice_casts.CASTS.items():
        if (wanted and vendor not in wanted) or not cast or not vendors.has(vendor):
            continue
        print(f"# {vendor}")
        for voice in cast:
            try:
                pcm = await voices.synth(f"{vendor}:{MODELS[vendor]}:{voice.id}", LINE)
            except Exception as e:
                print(f"#   {voice.name}: failed ({type(e).__name__})")
                continue
            letters += len(LINE)
            hz, wps = measure(pcm, voices.PREVIEW_RATE)
            print(f'        ("{voice.id}", "{voice.name}", "{voice.character}", {round(hz) if hz else None}, {wps:.1f}),')
    print(f"# {letters} letters sent")


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1:]))
