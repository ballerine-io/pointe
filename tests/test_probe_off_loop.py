"""A probe never holds the event loop on a scan of Claude Code's projects folder. A session whose transcript moved
(/clear, /resume) was looked up with a glob over every project, on the loop, every 5 s: on a Mac with many projects each
probe froze audio, the push-to-talk gate and approvals for half a second."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import harnesses.claude_code as cc  # noqa: E402

SCAN_SECS = 0.3


def _moved_session(tmp_path: Path) -> SimpleNamespace:
    home = tmp_path / "claude"
    (home / "sessions").mkdir(parents=True)
    (home / "projects" / "-tmp-lantern").mkdir(parents=True)
    (home / "projects" / "-tmp-lantern" / "new-id.jsonl").write_text("")
    (home / "sessions" / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": "new-id"}))
    return SimpleNamespace(id="old-id", pid=os.getpid(), transcript=str(home / "projects" / "-tmp-lantern" / "old-id.jsonl"),
                           home=str(home), followed=False, active_at=0.0, busy=False, blocked_on="", blocked_since=None,
                           permission_id="")


def _slow_glob(monkeypatch) -> list[str]:
    scans = []
    glob = Path.glob

    def slow(self, pattern, *a, **k):
        if str(pattern).endswith(".jsonl"):
            scans.append(pattern)
            time.sleep(SCAN_SECS)  # many projects on a busy disk
        return glob(self, pattern, *a, **k)

    monkeypatch.setattr(Path, "glob", slow)
    return scans


def _quiet(monkeypatch) -> None:
    async def roster(_home):
        return {}

    monkeypatch.setattr(cc, "ROSTER", True)
    monkeypatch.setattr(cc, "_roster", roster)
    monkeypatch.setattr(cc, "_stat_of", lambda _pid: "S")


def test_a_probe_scans_off_the_loop_and_once_per_session(tmp_path, monkeypatch):
    _quiet(monkeypatch)
    scans = _slow_glob(monkeypatch)
    session = _moved_session(tmp_path)
    harness = cc.ClaudeCode()
    gaps = []

    async def go():
        done = asyncio.Event()

        async def heartbeat():
            last = time.monotonic()
            while not done.is_set():
                await asyncio.sleep(0.01)
                now = time.monotonic()
                gaps.append(now - last)
                last = now

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.02)
        await harness.probe(session)
        await harness.probe(session)
        done.set()
        await beat

    asyncio.run(go())
    assert max(gaps) < 0.1, f"the loop stood still for {max(gaps):.2f} s"
    assert len(scans) == 1
    assert harness.transcript_path(session).endswith("new-id.jsonl")
    assert len(scans) == 1  # the answer is kept: no later caller scans again


def test_a_miss_is_scanned_again_at_most_once_a_minute(tmp_path, monkeypatch):
    scans = _slow_glob(monkeypatch)
    session = _moved_session(tmp_path)
    (Path(session.home) / "projects" / "-tmp-lantern" / "new-id.jsonl").unlink()
    harness = cc.ClaudeCode()
    clock = [1000.0]
    monkeypatch.setattr(cc.time, "time", lambda: clock[0])
    assert harness.transcript_path(session) == session.transcript
    assert harness.transcript_path(session) == session.transcript
    assert len(scans) == 1
    (Path(session.home) / "projects" / "-tmp-lantern" / "new-id.jsonl").write_text("")
    clock[0] += cc.MISS_RETRY_SECS + 1
    assert harness.transcript_path(session).endswith("new-id.jsonl")
    assert len(scans) == 2


def test_with_a_call_up_the_follower_never_scans_on_the_loop(tmp_path, monkeypatch):
    """With a call up the session is followed, so probe() skipped its threaded scan, and follow_transcript asked
    transcript_path on the loop itself: once per /clear or /resume, and once a minute for a miss, exactly when a stall
    clips the call's audio. On the loop it answers at once from what it knows, and the scan runs in a thread."""
    scans = _slow_glob(monkeypatch)
    session = _moved_session(tmp_path)
    session.followed = True
    harness = cc.ClaudeCode()
    gaps, answers = [], []

    async def go():
        done = asyncio.Event()

        async def heartbeat():
            last = time.monotonic()
            while not done.is_set():
                await asyncio.sleep(0.01)
                now = time.monotonic()
                gaps.append(now - last)
                last = now

        beat = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.02)
        answers.append(harness.transcript_path(session))  # as sessions.current_transcript does, from _follow_one
        answers.append(harness.transcript_path(session))
        for _ in range(100):
            await asyncio.sleep(0.02)
            if harness.transcript_path(session).endswith("new-id.jsonl"):
                break
        answers.append(harness.transcript_path(session))
        done.set()
        await beat

    asyncio.run(go())
    assert max(gaps) < 0.1, f"the loop stood still for {max(gaps):.2f} s"
    assert answers[0] == session.transcript  # the last answer, until the thread's scan is in
    assert answers[-1].endswith("new-id.jsonl") and len(scans) == 1


def test_a_lookup_while_the_loop_shuts_down_never_scans_on_it(tmp_path, monkeypatch):
    """With the thread pool already shut down, the lookup fell back to scanning on the loop itself."""
    scans = _slow_glob(monkeypatch)
    session = _moved_session(tmp_path)
    harness = cc.ClaudeCode()

    async def go():
        await asyncio.get_running_loop().shutdown_default_executor()
        started = time.monotonic()
        got = harness.transcript_path(session)
        return got, time.monotonic() - started

    got, took = asyncio.run(go())
    assert got == session.transcript and took < 0.1 and scans == []

# ---------- a call's start: what since.py reads is gathered off the loop, while the rest of the call is built ----------

def _beating(gaps, done):
    async def heartbeat():
        last = time.monotonic()
        while not done.is_set():
            await asyncio.sleep(0.01)
            now = time.monotonic()
            gaps.append(now - last)
            last = now
    return asyncio.create_task(heartbeat())


def test_the_since_block_lists_the_call_records_off_the_loop(tmp_path, monkeypatch):
    import daemon  # its state folder is the test run's (tests/conftest.py)

    monkeypatch.setattr(daemon, "STATE_DIR", tmp_path)
    (tmp_path / "calls").mkdir()
    (tmp_path / "calls" / "call-1.jsonl").write_text("")
    scans = _slow_glob(monkeypatch)
    gaps = []

    async def go():
        done = asyncio.Event()
        beat = _beating(gaps, done)
        await asyncio.sleep(0.02)
        await daemon._since_block()
        done.set()
        await beat

    asyncio.run(go())
    assert scans, "the call records were listed"
    assert max(gaps) < 0.1, f"the loop stood still for {max(gaps):.2f} s"


def test_a_call_start_reads_since_and_the_folders_at_the_same_time(monkeypatch):
    """The call waited for since.py's block, then for every session's file list, one after the other, before its
    pipeline existed."""
    import daemon

    async def slow_since(at=None):
        await asyncio.sleep(0.3)
        return {"since": True}

    async def slow_repos():
        await asyncio.sleep(0.3)
        return {"/tmp/lantern": ["a.py"]}

    monkeypatch.setattr(daemon, "_since_block", slow_since)
    monkeypatch.setattr(daemon, "_listed_repos", slow_repos)
    started = time.monotonic()
    block, repos = asyncio.run(daemon._call_inputs())
    assert block == {"since": True} and repos == {"/tmp/lantern": ["a.py"]}
    assert time.monotonic() - started < 0.5
