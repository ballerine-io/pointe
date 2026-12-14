"""The time to the first word, stage by stage, under fakes (tests/first_word_rig.py): the code's own share of each stage
is pinned here, so a change that adds work on the path from the user's last word to the mouth fails a test, not a
release suite. Vendor time is replayed from real calls and is not what these tests judge.

The whole breakdown over recorded turns (every turn waits the real 1.3 s settle; 42 turns take about 2.5 minutes, so
the 84 run in two parts under the 300 s test limit, POINTE_FIRST_WORD_FROM=0 then 42, and tests/first_word_rig.py's
`python -m first_word_rig a.json b.json` prints the two as one):
  POINTE_FIRST_WORD_TURNS=42 POINTE_FIRST_WORD_FROM=0 POINTE_FIRST_WORD_OUT=a.json uv run pytest -q -s \
      tests/test_first_word_budget.py -k breakdown
No vendor is reached. Every sentence here is made up or comes from the release suite's synthetic dialogues."""

import asyncio
import json
import os
import random

import pytest

from first_word_rig import QUESTIONS, Recorded, Rig, breakdown, recorded_turns, table
from test_orchestrator import d  # noqa: F401  (d is the daemon fixture)

ANSWER = Recorded(stt=700, ttft=50, writing=60, ttfb=30, idle=5.0, brain_idle=3.0, first_sound=0,
                  text="A mutex has one owner who must release it. A semaphore counts, so up to N threads may hold it.")


def test_the_rig_runs_one_answer_through_the_real_path(d, monkeypatch):  # noqa: F811
    async def run():
        rig = Rig(d, monkeypatch)
        return await rig.turn("What's the difference between a mutex and a semaphore?", ANSWER)

    out = asyncio.run(run())
    rec = out["record"]
    assert rec["from"] == "last_word" and {"stt_final", "settled", "brain_sent", "first_token", "checked",
                                           "tts_request", "first_sound"} <= set(rec)
    print(json.dumps(out, indent=1))


@pytest.mark.skipif(not os.environ.get("POINTE_FIRST_WORD_TURNS"), reason="a few minutes: run on purpose")
def test_breakdown(d, monkeypatch):  # noqa: F811
    turns = recorded_turns()
    start, n = int(os.environ.get("POINTE_FIRST_WORD_FROM") or 0), int(os.environ["POINTE_FIRST_WORD_TURNS"])
    picked = random.Random(7).sample(turns, len(turns))[start:start + n]

    async def run():
        rig = Rig(d, monkeypatch)
        out = []
        for i, rec in enumerate(picked):
            out.append(await rig.turn(QUESTIONS[i % len(QUESTIONS)], rec))
            await asyncio.sleep(0.2)
        return out

    results = asyncio.run(run())
    print(f"\n{len(results)} recorded answers, load {os.getloadavg()[0]:.1f}\n" + table(breakdown(results)))
    if path := os.environ.get("POINTE_FIRST_WORD_OUT"):
        with open(path, "w") as f:
            json.dump(results, f)


def test_the_turn_is_taken_when_its_settle_time_ends_not_at_the_next_poll(d, monkeypatch):  # noqa: F811
    """The settle is counted from the last word; the loop that waits for it also watches for the user talking again.
    With a slow poll the turn must still come on time: the poll used to add up to its whole length to every turn."""
    monkeypatch.setattr(d, "SETTLE_POLL_SECS", 0.5)

    async def run():
        rig = Rig(d, monkeypatch)
        return await rig.turn("What does idempotent mean?", ANSWER)  # the final 0.7 s after the last word: 0.6 s left

    out = asyncio.run(run())
    assert out["settle_over_ms"] < 40, out["settle_over_ms"]


QUICK = Recorded(stt=700, ttft=150, writing=1500, ttfb=100, idle=5.0, brain_idle=3.0, first_sound=0,
                 text="Use a lock with one owner. A counting semaphore lets a fixed number of threads in at once.")
# The code's own share of each stage, in ms: the median over a few turns, loose enough for a busy CI runner and an order
# of magnitude under any vendor's share. Measured here with load 15 to 35: 1, 1, 1, 0, under 10 and about 2.
BUDGET_MS = {"final_to_request_ms": 30, "settle_over_ms": 30, "reply_to_checked_ms": 30, "checked_to_mouth_ms": 20,
             "loop_lag_ms": 50, "sentence_to_stamp_ms": 30}


REPLIES = ["Use a lock with one owner, and a semaphore to let N threads in.",
           "Call it pricing-engine. It says what it does and leaves room for discounts later.",
           "Yes, a flag costs one line and lets you turn the change off without a deploy.",
           "TCP starts with a small window and doubles it each round trip until a packet is lost. Then it backs off.",
           "Idempotent means doing it twice leaves the same state as doing it once.",
           "A queue lets the sender move on while the slow part runs later. It also absorbs bursts."]


def test_each_stage_of_the_codes_own_time_stays_inside_its_budget(d, monkeypatch):  # noqa: F811
    async def run():
        rig = Rig(d, monkeypatch)
        out = []
        for i, text in enumerate(REPLIES):  # one sentence written at once, or two written slowly and said from the first
            two = len(text.split(". ")) > 1
            rec = Recorded(**{**QUICK.__dict__, "text": text, "writing": QUICK.writing if two else 150})
            out.append(await rig.turn(QUESTIONS[i], rec))
        return out

    results = asyncio.run(run())
    assert all(r["foreseen"] for r in results)  # the step started ahead of the turn was the one used
    for key, budget in BUDGET_MS.items():
        values = sorted(r[key] for r in results if r.get(key) is not None)
        assert values, key
        median = values[len(values) // 2]
        assert median <= budget, (key, values)
    # Turn taken to first sound: what is left of the replayed vendor time after the settle, plus the code's share.
    for r in results:
        rec = r["record"]
        ready = rec["first_sentence"] if r["early"] else rec["reply"]
        vendor = max(0, min(ready, rec["checked"]) - rec["settled"]) + QUICK.ttfb + 2
        assert rec["first_sound"] - rec["settled"] <= vendor + 100, rec
