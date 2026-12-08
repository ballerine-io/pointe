"""The time to the first word under fakes: the daemon's own path from a final transcript to the mouth runs for real,
and every vendor is a fake that replays latencies recorded on real calls.

Recorded: bench/results/2026-11-25-v0.8.5, the release suite (real Soniox, Sonnet and ElevenLabs; synthetic speakers;
every sentence made up). Each one-step model answer there gives the ears' delay (last word to final transcript), the
model's first token, how long it wrote, the words it said and the mouth's first byte.

Real here: SonioxEars (the settle and the step started ahead, Brain.foresee), the turn's handling (on_user_utterance),
BrainFront, Brain and the Anthropic adapter (vendors._anthropic_step and its stream reader). Faked: the Anthropic client,
the mouth, and the pipeline after the front (handed to the mouth, and first byte to first sound: 2 ms each at the median
on real calls). The code's own time is the gap between a fake's event and the stamp the code makes on it.

No vendor is reached: the Anthropic client and the mouth are fakes, and the warm-ups go to a fake transport."""

import asyncio
import glob
import json
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import anthropic  # noqa: F401  (the daemon loads it at start, off the loop: vendors.warm. Here a first use would stall it)
import turns

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "bench/results/2026-11-25-v0.8.5/dialogues"
NORMAL = turns.LEVELS["normal"]  # before a fixture shortens it: the settle a call really waits
PLAYBACK_MS = 2  # first byte to first sound on real calls, median (bench/results rows)
SPEECH_SECS = 1.0  # the user's words before their last one: VAD start to last word
MEMORY_TTFB_SECS = 0.005  # a line the mouth keeps as audio plays from memory (phrases.py)
ACK_AUDIO_SECS = 0.6  # how long "One sec." plays: the reply's first sound waits for it to end
# What a closed connection added to a request on real calls: the median with one opened anew less the median with one
# still open. Mouth: the 84 answers below, idle over 15 s 267 ms (n 71) against 2 to 15 s 190 ms (n 12). Brain: every
# recorded turn timing line (demo rehearsals, setup runs, the release suite), first token after more than 5 s idle
# 1013 ms (n 1218) against 883 ms (n 85). Replayed times keep them unless the code opened the connection in time.
MOUTH_COLD_MS, MOUTH_KEEPALIVE_SECS = 77, 15.0
BRAIN_COLD_MS, BRAIN_KEEPALIVE_SECS = 130, 5.0
# The same questions tests/e2e/latency.py asks: plain answers, no session named.
QUESTIONS = ["What's the difference between a mutex and a semaphore?", "What's a good name for a pricing microservice?",
             "Should we use feature flags for a small change like this?", "How does TCP slow start work?",
             "What does idempotent mean?", "Why do people use a message queue?", "Is it better to rebase or to merge?",
             "What's a good way to name a boolean variable?"]


@dataclass
class Recorded:
    """One model answer from a real call: milliseconds, and the words said."""
    stt: int  # last word to final transcript
    ttft: int  # request to first token
    writing: int  # first token to the whole reply
    ttfb: int  # the mouth's request to its first audio
    idle: float  # seconds since the turn before it played: over 15 the mouth's connection was closed (aiohttp)
    brain_idle: float  # seconds since the model's last reply: over 5 its connection was closed (httpx)
    text: str
    first_sound: int  # last word to first sound on that call


def recorded_turns(folder: Path = RECORDED) -> list[Recorded]:
    """The one-step answers of the Pointe arm whose reply was a speak call, in the order they were said."""
    out = []
    for path in sorted(glob.glob(str(folder / "*/rows.jsonl"))):
        for line in open(path):
            row = json.loads(line)
            if row.get("arm") != "pointe":
                continue
            said, last_sound, last_reply = "", None, None
            for entry in row.get("log") or []:
                if m := re.search(r" - speak: '(.*)'$", entry):
                    said = m.group(1)
                if not (m := re.search(r"turn timing: (\{.*\})", entry)):
                    continue
                t = json.loads(m.group(1))
                start = t["t0"] + t.get("tts_request", 0) / 1000
                idle, last_sound = (start - last_sound if last_sound else 60.0), t["t0"] + t.get("first_sound", 0) / 1000
                sent = t["t0"] + t.get("brain_sent", 0) / 1000
                brain_idle = sent - last_reply if last_reply else 60.0
                if "reply" in t:
                    last_reply = t["t0"] + t["reply"] / 1000
                # A send's reply waits for the checker model (_hedged_check) before its line: not an answer, left out.
                if (t.get("from") != "last_word" or t.get("steps") != 1 or not {"brain_sent", "first_token", "reply",
                                                                                 "checked", "tts_first_byte", "first_sound"} <= set(t)
                        or t["checked"] - t["reply"] > 300 or not said or len(said.split()) < 3):
                    continue
                out.append(Recorded(stt=t["stt_final"], ttft=t["first_token"] - t["brain_sent"],
                                    writing=t["reply"] - t["first_token"], ttfb=t["tts_first_byte"] - t["tts_request"],
                                    idle=idle, brain_idle=brain_idle, text=said, first_sound=t["first_sound"]))
                said = ""
    return out


@dataclass
class Script:
    """What the fake model does with the next request: its first token after `ttft`, then `text` written evenly over
    `writing`, as the speak call's input."""
    ttft: float
    writing: float
    text: str
    cold_ms: int = 0  # part of ttft that was a new connection on the real call


@dataclass
class Call:
    at: float
    script: Script
    first_event: float = 0.0
    deltas: list = field(default_factory=list)  # (when, the speak text written so far)
    done: float = 0.0
    cancelled: bool = False


class Pool:
    """A connection pool's HEADs (vendors.preconnect), as httpx (head is a coroutine) or aiohttp (a context manager)."""

    def __init__(self, aiohttp: bool = False) -> None:
        self.heads: list[float] = []
        self.aiohttp = aiohttp

    def head(self, url, **_kwargs):
        heads = self.heads

        class Response:
            async def __aenter__(self):
                heads.append(time.time())
                return SimpleNamespace(status=404)

            async def __aexit__(self, *exc):
                return False

        if self.aiohttp:
            return Response()

        async def head():
            heads.append(time.time())
            return SimpleNamespace(status_code=404)
        return head()

    def saved(self, at: float, cold_ms: int, keepalive: float) -> float:
        """Seconds of a new connection's cost a request at `at` is spared: a HEAD that opened it within the keep-alive
        spares all of it, one sent less than that long before the request the part already done."""
        opened = [h for h in self.heads if at - keepalive <= h <= at]
        return min(cold_ms / 1000, at - opened[-1]) if opened and cold_ms else 0.0


class FakeAnthropic:
    """The part of anthropic.AsyncAnthropic the adapter uses: messages.stream and messages.create. Each request takes the
    next script; with none left it answers "Okay." at once (a watch that asks again)."""

    CHUNK = 12  # characters of the speak call's JSON per streamed piece

    def __init__(self) -> None:
        self.scripts: list[Script] = []
        self.calls: list[Call] = []
        self.pool = Pool()
        self.messages = SimpleNamespace(stream=self._stream, create=self._create)

    def _ttft(self, call: Call) -> float:
        return call.script.ttft - self.pool.saved(call.at, call.script.cold_ms, BRAIN_KEEPALIVE_SECS)

    def _next(self) -> Call:
        script = self.scripts.pop(0) if self.scripts else Script(0.0, 0.0, "Okay.")
        call = Call(time.time(), script)
        self.calls.append(call)
        return call

    def _final(self, call: Call):
        block = SimpleNamespace(type="tool_use", id=f"toolu_{len(self.calls)}", name="speak", input={"text": call.script.text})
        usage = SimpleNamespace(input_tokens=600, cache_read_input_tokens=10_000, cache_creation_input_tokens=0, output_tokens=40)
        return SimpleNamespace(content=[block], usage=usage)

    def _stream(self, **_request):
        rig, call = self, self._next()

        class Stream:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def __aiter__(self):
                try:
                    await asyncio.sleep(rig._ttft(call))
                    call.first_event = time.time()
                    yield SimpleNamespace(type="content_block_start", index=0,
                                          content_block=SimpleNamespace(type="tool_use", name="speak", id="toolu"))
                    body = json.dumps({"text": call.script.text}, ensure_ascii=False)
                    pieces = [body[i:i + rig.CHUNK] for i in range(0, len(body), rig.CHUNK)]
                    gap = call.script.writing / max(len(pieces), 1)
                    written = ""
                    for piece in pieces:
                        await asyncio.sleep(gap)
                        written += piece
                        call.deltas.append((time.time(), written))
                        yield SimpleNamespace(type="content_block_delta", index=0,
                                              delta=SimpleNamespace(type="input_json_delta", partial_json=piece))
                except asyncio.CancelledError:  # a step dropped (Brain.forget): the one asked instead takes as long
                    call.cancelled = True
                    rig.scripts.insert(0, call.script)
                    raise

            async def get_final_message(self):
                call.done = time.time()
                return rig._final(call)

        return Stream()

    async def _create(self, **_request):
        call = self._next()
        try:
            await asyncio.sleep(self._ttft(call) + call.script.writing)
        except asyncio.CancelledError:
            call.cancelled = True
            self.scripts.insert(0, call.script)
            raise
        call.first_event = call.done = time.time()
        return self._final(call)


class LoopLag:
    """The longest the event loop was held by other work while it ran: a 1 ms sleep that woke late."""

    def __init__(self) -> None:
        self.worst = 0.0
        self._task: asyncio.Task | None = None

    async def _watch(self) -> None:
        while True:
            t = time.perf_counter()
            await asyncio.sleep(0.001)
            self.worst = max(self.worst, time.perf_counter() - t - 0.001)

    def start(self) -> None:
        self.worst, self._task = 0.0, asyncio.ensure_future(self._watch())

    def stop(self) -> float:
        if self._task:
            self._task.cancel()
        return self.worst


class Rig:
    """One call: a few sessions, a history of the usual size, the real ears and front. `turn` speaks one recorded answer."""

    EARCON = "<waiting sound>"  # what the rig records for an audio frame pushed by the daemon itself

    def __init__(self, d, monkeypatch, sessions: int = 3, history_pairs: int = 20) -> None:
        from pipecat.frames.frames import OutputAudioRawFrame, TTSSpeakFrame
        from pipecat.processors.frame_processor import FrameDirection
        from test_orchestrator import add, fake_conn
        from test_turn_taking import _ears

        self.d = d
        self.fake = FakeAnthropic()
        self.ttfb = 0.0  # the next line's first byte
        self.pushed: list[tuple[float, str]] = []
        self._direction = FrameDirection.DOWNSTREAM
        monkeypatch.setitem(d.turns.LEVELS, "normal", NORMAL)
        monkeypatch.setattr(d, "FIRST_HELLO", Path("/dev/null"))
        monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:claude-sonnet-5-5", reader="anthropic:r",
                                                         checker="anthropic:c", ears="soniox", mouth="elevenlabs:m"))
        monkeypatch.setattr(d.vendors, "_anthropic", lambda: self.fake)
        self.mouth_pool = Pool(aiohttp=True)
        self.mouth_cold_ms = 0
        monkeypatch.setattr(d.vendors, "PRECONNECT", True, raising=False)
        monkeypatch.setattr(d.vendors, "_preconnected", {}, raising=False)
        monkeypatch.setattr(d.vendors, "_anthropic_http", lambda: self.fake.pool, raising=False)
        for i, name in enumerate(["billing", "lantern", "harbor", "ledger", "mosaic"][:sessions]):
            add(d, f"s{i}", name)
        d.state.conn = fake_conn()
        d.state.conn.injector.queued_reports = lambda: {}
        d.state.http, d.state.mouth = self.mouth_pool, SimpleNamespace(_pointe_vendor="elevenlabs")
        self.front = d.BrainFront(d._opening_context())
        d.state.front = self.front
        self.front.create_task = lambda coro, name=None: asyncio.ensure_future(coro)
        for i in range(history_pairs):  # about 11k tokens with the prompt, the median of the release suite
            self.front.brain.append(f"How is part {i} of the rollout going? Tell me what changed and what is left " * 6)
            self.front.brain.messages.append({"role": "assistant", "calls": [], "said": (
                f"Part {i} is on track: the migration ran, two checks are left, and nothing waits on you. " * 6)})

        async def push(frame, direction=None):
            # The waiting sound is no line for the mouth: it counts here only as the early acknowledgement's earcon.
            if isinstance(frame, OutputAudioRawFrame) and getattr(d, "EARLY_ACK_KIND", "") == "earcon" and d.EARLY_ACK_SECS:
                self.pushed.append((time.time(), self.EARCON))
                if len(self.pushed) == 1:
                    asyncio.ensure_future(self._mouth(self.EARCON))
            if isinstance(frame, TTSSpeakFrame):
                self.pushed.append((time.time(), frame.text))
                if len(self.pushed) == 1:
                    asyncio.ensure_future(self._mouth(frame.text))

        self.front.push_frame = push
        self.ears = _ears(d, monkeypatch)

        async def to_front(frame, direction=None):
            await self.front.process_frame(frame, direction or self._direction)

        monkeypatch.setattr(self.ears, "push_frame", to_front)

    def _acked(self) -> bool:
        return bool(self.pushed) and self.pushed[0][1] in (getattr(self.d, "EARLY_ACK", None), getattr(self.d, "EARLY_ACK_HE", None),
                                                           getattr(self.d, "EARLY_MM", None), self.EARCON)

    def kept(self, text: str) -> bool:
        """A line the call warmed into the mouth's memory (daemon._ack_lines): it plays without a request."""
        return text == self.EARCON or text in self.d._ack_lines()

    async def _mouth(self, text: str) -> None:
        """The first line of the turn reaches the mouth: its request, its first byte after the recorded time (from memory
        for a kept line), its sound."""
        self.d._stage("tts_request")
        self.mouth_saved = self.mouth_pool.saved(time.time(), self.mouth_cold_ms, MOUTH_KEEPALIVE_SECS)
        await asyncio.sleep(MEMORY_TTFB_SECS if self.kept(text) else self.ttfb - self.mouth_saved)
        self.d._stage("tts_first_byte")
        await asyncio.sleep(PLAYBACK_MS / 1000)
        self.d._stage("first_sound")
        self.d.state.wait.sound(time.time())

    async def turn(self, words: str, rec: Recorded, timeout: float = 20.0) -> dict:
        """The user speaks for SPEECH_SECS, the voice detector stops VAD_STOP_SECS after their last word, and the final
        transcript comes the recorded time after it."""
        from pipecat.frames.frames import TranscriptionFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame

        d = self.d
        self.pushed, self.ttfb, self.mouth_saved = [], rec.ttfb / 1000, 0.0
        self.mouth_cold_ms = MOUTH_COLD_MS if rec.idle > MOUTH_KEEPALIVE_SECS else 0
        brain_cold = BRAIN_COLD_MS if rec.brain_idle > BRAIN_KEEPALIVE_SECS else 0
        self.fake.scripts = [Script(rec.ttft / 1000, rec.writing / 1000, rec.text, brain_cold)]
        first_call = len(self.fake.calls)
        lag = LoopLag()
        lag.start()
        before = d.state.timing
        await d.SonioxEars.process_frame(self.ears, VADUserStartedSpeakingFrame(), self._direction)
        await asyncio.sleep(SPEECH_SECS)
        last_word = time.time()
        stop = min(d.VAD_STOP_SECS, rec.stt / 1000)
        await asyncio.sleep(stop)
        await d.SonioxEars.process_frame(self.ears, VADUserStoppedSpeakingFrame(), self._direction)
        await asyncio.sleep(max(0.0, last_word + rec.stt / 1000 - time.time()))
        d.state.user_stopped_at = last_word  # the ears' word clock: the settle counts from the last word
        d.state.user_heard_at = 0.0
        final_at = time.time()
        await d.SonioxEars.process_frame(self.ears, TranscriptionFrame(text=words, user_id="u", timestamp="t"),
                                         self._direction)
        deadline = time.time() + timeout
        while time.time() < deadline:
            timing = d.state.timing
            if timing is not None and timing is not before and "first_sound" in timing.at and not self.front.brain.busy:
                break
            await asyncio.sleep(0.005)
        else:
            raise TimeoutError(f"no first sound for {words!r}")
        worst = lag.stop()
        await asyncio.sleep(0.05)  # the step's usage report, and anything it scheduled
        at = d.state.timing.at
        calls = self.fake.calls[first_call:]
        used = next((c for c in reversed(calls) if c.done), None)
        out = {"record": d.state.timing.record(), "early": bool(d.state.timing.info.get("early")), "recorded_ms": rec.first_sound,
               "brain_cold_ms": brain_cold, "mouth_cold_ms": self.mouth_cold_ms, "mouth_warmed_ms": 1000 * self.mouth_saved,
               "brain_warmed_ms": 1000 * self.fake.pool.saved(calls[-1].at, brain_cold, BRAIN_KEEPALIVE_SECS) if calls else 0,
               "requests": len(calls), "loop_lag_ms": worst * 1000}
        if used is not None:
            out["final_to_request_ms"] = (used.at - final_at) * 1000
            out["foreseen"] = used.at < at.get("settled", 0)
            if "checked" in at and not out["early"]:
                out["reply_to_checked_ms"] = (at["checked"] - max(used.done, at.get("settled", 0))) * 1000
            if "first_sentence" in at:
                # A sentence ready before the turn was taken waits for it: the code's share starts at the later of the two.
                before = [t for t, _ in used.deltas if t <= at["first_sentence"] + 1e-6]
                ready = max(before[-1] if before else used.first_event, at.get("settled", 0))
                out["sentence_to_stamp_ms"] = (at["first_sentence"] - ready) * 1000
        if "checked" in at and self.pushed:
            handed = next((t for t, _ in self.pushed if t >= at["checked"] - 1e-6), None)
            out["checked_to_mouth_ms"] = (handed - at["checked"]) * 1000 if handed is not None else None
        if self._acked() and "first_sound" in at:
            # The reply's own first sound: its first byte after its request, once the acknowledgement has played.
            out["ack_ms"] = (at["first_sound"] - at["settled"]) * 1000
            pushed = next((t for t, x in self.pushed[1:] if not self.kept(x)), None)
            if pushed is not None:
                heard = max(pushed + self.ttfb - self.mouth_saved, at["first_sound"] + ACK_AUDIO_SECS) + PLAYBACK_MS / 1000
                out["answer_ms"] = (heard - at["last_word"]) * 1000
        if "settled" in at:
            out["settle_over_ms"] = (at["settled"] - at["last_word"]) * 1000 - NORMAL.complete * 1000  # counted from the last word
        if "settled" in at and "brain_sent" in at and not out.get("foreseen"):
            out["taken_to_request_ms"] = (at["brain_sent"] - at["settled"]) * 1000
        return out


def pct(xs: list[float], q: float) -> float:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * q
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def breakdown(results: list[dict]) -> list[tuple[str, float, float, str]]:
    """Each stage of the path, median and p90 in milliseconds, and whether it is a vendor's (replayed) or the code's
    (measured)."""
    recs = [r["record"] for r in results]

    def gap(a, b):
        return [r[b] - r.get(a, 0) for r in recs if b in r and (a in r or a == "last_word")]

    rows = [("ears: last word to final transcript", gap("last_word", "stt_final"), "vendor, replayed"),
            ("settle: final to turn taken (Normal: 1.3 s from the last word)", gap("stt_final", "settled"), "policy"),
            ("model request left, from the final", [r.get("final_to_request_ms") for r in results], "code"),
            ("model request left before the turn was taken (share)", [100.0 * bool(r.get("foreseen")) for r in results], "%"),
            ("model: request to first token", gap("brain_sent", "first_token"), "vendor, replayed"),
            ("model: first token to whole reply", gap("first_token", "reply"), "vendor, replayed"),
            ("code: settle past its 1.3 s from the last word", [r.get("settle_over_ms") for r in results], "code"),
            ("code: first sentence ready (and turn taken) to stamped", [r.get("sentence_to_stamp_ms") for r in results], "code"),
            ("code: whole reply (and turn taken) to handed on (checks)", [r.get("reply_to_checked_ms") for r in results], "code"),
            ("code: handed on to the mouth's frame", [r.get("checked_to_mouth_ms") for r in results], "code"),
            ("mouth: request to first byte", gap("tts_request", "tts_first_byte"), "vendor, replayed"),
            ("playback: first byte to first sound", gap("tts_first_byte", "first_sound"), "recorded constant"),
            ("turn taken to first sound", gap("settled", "first_sound"), "total"),
            ("LAST WORD TO FIRST SOUND", gap("last_word", "first_sound"), "total"),
            ("with the acknowledgement: turn taken to it", [r.get("ack_ms") for r in results], "code"),
            ("with the acknowledgement: last word to the answer's first sound", [r.get("answer_ms") for r in results], "total"),
            ("the same turns on the real calls", [r.get("recorded_ms") for r in results], "recorded"),
            ("new connection spared, brain (of the recorded cold ones)", [r.get("brain_warmed_ms") for r in results
                                                                          if r.get("brain_cold_ms")], "modeled"),
            ("new connection spared, mouth (of the recorded cold ones)", [r.get("mouth_warmed_ms") for r in results
                                                                          if r.get("mouth_cold_ms")], "modeled"),
            ("event loop held, worst in the turn", [r.get("loop_lag_ms") for r in results], "code")]
    return [(name, pct(xs, 0.5), pct(xs, 0.9), kind) for name, xs, kind in rows if any(x is not None for x in xs)]


def table(rows) -> str:
    lines = [f"{'stage':58s} {'p50 ms':>8s} {'p90 ms':>8s}  kind"]
    lines += [f"{name:58s} {p50:8.0f} {p90:8.0f}  {kind}" for name, p50, p90, kind in rows]
    return "\n".join(lines)


def spread(xs: list[float]) -> str:
    return f"median {statistics.median(xs):.0f} ms, p90 {pct(xs, 0.9):.0f} ms, n {len(xs)}"


if __name__ == "__main__":  # the parts of one breakdown, as one table
    import sys

    print(table(breakdown([r for path in sys.argv[1:] for r in json.load(open(path))])))
