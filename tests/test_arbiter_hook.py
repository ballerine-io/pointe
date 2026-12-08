"""The switch-over, applied: `FeedInjector._deliver_if_free` hands its decision to arbiter.decide, and through the real
daemon the Focus orders three ends. (The tests that kept dev/patches/arbiter.patch and fleet-foreground.patch applying
went with the patches.) Names are invented.
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import add, d  # noqa: E402,F401  (d is the daemon fixture)

REPORT = "[{} finished its turn, not the active session] Say one short line, starting with its name:\n{}"
URGENT = "[{} finished its turn, not the active session, and this is urgent] Say this, starting with its name, keeping every number and caveat:\n{}"


def test_through_the_real_daemon_the_focus_orders_the_three_ends(d, monkeypatch):  # noqa: F811
    if not hasattr(d, "_arbiter_item"):
        pytest.skip("the switch-over patch is not applied to this tree (dev/patches/arbiter.patch)")
    monkeypatch.setattr(d, "_floor_blocked", lambda **k: None)
    monkeypatch.setattr(d, "_question_out", lambda: None)
    monkeypatch.setattr(d, "REPLY_WAIT_SECS", 0.0)
    monkeypatch.setattr(d.FrameProcessor, "process_frame", lambda self, f, dirn: asyncio.sleep(0))
    monkeypatch.setattr(d, "_PLANNED", set())
    monkeypatch.setattr(d, "_VERBATIM", {})
    monkeypatch.setattr(d, "WHY", d.arbiter.WhyLog())
    add(d, "s1", "lead")
    d.REGISTRY.active_id = "s1"
    billing = add(d, "s2", "billing")
    add(d, "s3", "docs")
    add(d, "s4", "search")
    import memory  # the real module: its other state (the owner's turns the teardown clears) stays as it is

    monkeypatch.setattr(memory, "focus_links", lambda now: [{"line_id": "f1", "sessions": [billing.id], "folder": ""}])
    d.state.front = SimpleNamespace()
    d.state.connected_at = time.time() - 60
    said = []

    async def respond(text):
        said.append(text)

    async def say_verbatim(text, line):
        said.append(line)

    async def run():
        injector = d.FeedInjector()
        injector._respond, injector._say_verbatim = respond, say_verbatim
        injector._deliverer = asyncio.get_running_loop().create_future()  # nobody polls but this test
        for kind, text in (("report", REPORT.format("docs", "The changelog is written.")),
                           ("urgent", URGENT.format("search", "The index rebuild failed on shard two.")),
                           ("report", REPORT.format("billing", "The invoice export is fixed."))):
            injector._queue_update(d.arbiter.Speech(text, kind))  # as feed() marks a reader's report
        while injector._updates:
            assert await injector._deliver_if_free()

    asyncio.run(run())
    assert said[0].startswith("[search") and said[1].startswith("[billing") and said[2] == "Outside your focus, docs finished."
    assert [w.line().split(",")[0] for w in d.WHY.since(0)] == ["docs"]
    assert d.WHY.chip(d.state.connected_at)["line"] == "Held for focus: 1"
