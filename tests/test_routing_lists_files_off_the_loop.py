"""Routing reads each session's file names off the loop the call's audio runs on, all together, and keeps them two
minutes: git runs once per session in that time, never once per request with the loop held.

The classifier's prompt named a few files of each session, read with `git ls-files` on the loop for every request, one
session after another (up to a second each on a busy Mac), and the fleet's lexical match did the same whenever its copy
was older than two minutes. Audio, the screens and approvals waited meanwhile.

uv run pytest -q tests/test_routing_lists_files_off_the_loop.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import add, d, open_gates  # noqa: E402,F401

GIT_SECS = 0.2


def _slow_git(d, monkeypatch):  # noqa: F811
    asked: list[str] = []

    def slow_git(cwd, timeout):
        asked.append(cwd)
        time.sleep(GIT_SECS)
        return "pricing/rules.py\0docs/guide.md\0"

    monkeypatch.setattr(d, "_git_files", slow_git)
    return asked


def _four(d):  # noqa: F811
    return [add(d, f"s{i}", f"repo{i}", cwd=f"/tmp/repo{i}", named_by="user") for i in range(4)]


async def _ticking(work):
    """What `work` returned, how long it took, and the longest the loop went without turning meanwhile."""
    ticks: list[float] = []

    async def tick():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.01)

    ticker = asyncio.create_task(tick())
    await asyncio.sleep(0.02)
    began = time.monotonic()
    out = await work
    took = time.monotonic() - began
    await asyncio.sleep(0.03)  # a tick after it, so a stall at its end is measured too
    ticker.cancel()
    return out, took, max(b - a for a, b in zip(ticks, ticks[1:]))


def test_the_classifier_reads_file_names_off_the_loop_once_per_session(d, monkeypatch):  # noqa: F811
    sessions = _four(d)
    asked = _slow_git(d, monkeypatch)
    prompts: list[str] = []

    async def text(model, prompt, **_):
        prompts.append(prompt)
        return "unclear"

    monkeypatch.setattr(d.vendors, "text", text)

    async def twice():
        first = await _ticking(d._classify_target("Fix the pricing rules.", sessions))
        second = await _ticking(d._classify_target("Fix the pricing rules again.", sessions))
        return first, second

    (_, took, longest), (_, _, longest_again) = asyncio.run(twice())
    assert longest < 0.1 and longest_again < 0.1, "the loop kept turning while git ran"
    assert took < 2 * GIT_SECS + 0.3, "the sessions are listed together, not one after another"
    assert sorted(asked) == [f"/tmp/repo{i}" for i in range(4)], "once per session, kept for the next request"
    assert all("pricing/rules.py" in p for p in prompts) and len(prompts) == 2


def test_routing_a_request_lists_file_names_off_the_loop(d, monkeypatch):  # noqa: F811
    """The fleet's lexical match (stage one) reads the same names, on every request no word of which names a session."""
    _four(d)
    d.REGISTRY.mode = "orchestrator"
    asked = _slow_git(d, monkeypatch)

    async def classify(message, sessions, tie=False, **_):
        return None

    monkeypatch.setattr(d, "_classify_target", classify)
    open_gates(d, monkeypatch, "Fix the pricing rules.")
    (_, _), took, longest = asyncio.run(_ticking(d._route("Fix the pricing rules.")))
    assert longest < 0.1, "the loop kept turning while git ran"
    assert sorted(asked) == [f"/tmp/repo{i}" for i in range(4)]


def test_a_name_many_sessions_share_lists_file_names_off_the_loop(d, monkeypatch):  # noqa: F811
    """"Tell marmot to ..." with ten marmot sessions: the tie is broken by the lexical match, before the classifier."""
    for i in range(10):
        add(d, f"t{i}", f"marmot/w{i}x", cwd=f"/tmp/marmot{i}", named_by="user")
    d.REGISTRY.mode = "orchestrator"
    asked = _slow_git(d, monkeypatch)

    async def classify(message, sessions, tie=False, **_):
        return None

    monkeypatch.setattr(d, "_classify_target", classify)
    open_gates(d, monkeypatch, "Tell marmot to run the linter.")
    _, _, longest = asyncio.run(_ticking(d._route("Run the linter.")))
    assert longest < 0.1, "the loop kept turning while git ran"
    assert len(asked) == 10


def test_routing_never_runs_git_for_names_it_keeps(d, monkeypatch):  # noqa: F811
    """A copy that grows old while a request is routed (the classifier takes a second or two) is still read as it is:
    git runs only in _list_files, off the loop."""
    sessions = _four(d)
    asked = _slow_git(d, monkeypatch)
    asyncio.run(d._list_files(sessions))
    assert len(asked) == 4
    for s in sessions:
        d.state.fleet_files[s.id] = (0.0, d.state.fleet_files[s.id][1])
    assert all("pricing/rules.py" in d._fleet_files(s) for s in sessions) and len(asked) == 4


def test_a_send_to_a_session_named_once_runs_no_git(d, monkeypatch):  # noqa: F811
    """"Tell repo2 to ..." names one session: nothing reads file names, so nothing waits for git."""
    _four(d)
    asked = _slow_git(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell repo2 to run the linter.")
    targets, how = asyncio.run(d._route("Run the linter."))
    assert [s.name for s in targets] == ["repo2"] and asked == []
