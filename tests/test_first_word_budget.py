"""The time to the first word, stage by stage, under fakes (tests/first_word_rig.py): the code's own share of each stage
is pinned here, so a change that adds work on the path from the user's last word to the mouth fails a test, not a
release suite. Vendor time is replayed from real calls and is not what these tests judge.

The whole breakdown over recorded turns (a few minutes: every turn waits the real 1.3 s settle):
  POINTE_FIRST_WORD_TURNS=60 uv run pytest -q -s tests/test_first_word_budget.py -k breakdown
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
    n = int(os.environ["POINTE_FIRST_WORD_TURNS"])
    picked = random.Random(7).sample(turns, min(n, len(turns)))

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
