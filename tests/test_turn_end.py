"""A Claude Code turn is reported once, when it really ended (sessions.follow_transcript). Records synthesized here, in the
shape Claude Code 2.1.337 writes (structure only): one message's end_turn can come in several entries, and a Stop hook can
send the agent back to work after end_turn. The turn's end is the `system` entry `turn_duration`, written after the hooks;
a record with none falls back to end_turn and a short wait. On a call the user hears one "finished", never an early one."""

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sessions  # noqa: E402
from sessions import Session  # noqa: E402
from test_orchestrator import add, d, fake_conn, no_reading_model, spoken  # noqa: E402,F401

N = [0]


def _uid():
    N[0] += 1
    return f"u{N[0]}"


def user(text, **extra):
    return {"type": "user", "uuid": _uid(), "message": {"role": "user", "content": text}, **extra}


def end(mid, text, stop="end_turn"):
    return {"type": "assistant", "uuid": _uid(), "message": {"id": mid, "role": "assistant", "stop_reason": stop,
                                                             "content": [{"type": "text", "text": text}]}}


def thinking(mid):
    return {"type": "assistant", "uuid": _uid(), "message": {"id": mid, "role": "assistant", "stop_reason": "end_turn",
                                                             "content": [{"type": "thinking", "thinking": "..."}]}}


def tool(mid, tid):
    return {"type": "assistant", "uuid": _uid(), "message": {"id": mid, "role": "assistant", "stop_reason": "tool_use",
                                                             "content": [{"type": "tool_use", "id": tid, "name": "Bash",
                                                                          "input": {"command": "ruff check"}}]}}


def result(tid, out="ok"):
    return user([{"type": "tool_result", "tool_use_id": tid, "content": out}])


def summary():
    return {"type": "system", "subtype": "stop_hook_summary", "uuid": _uid(), "hookCount": 1, "preventedContinuation": False}


def duration():
    return {"type": "system", "subtype": "turn_duration", "uuid": _uid(), "durationMs": 900, "messageCount": 3}


def feedback(text="run the linter too"):
    return user(f"Stop hook feedback:\n{text}", isMeta=True)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(sessions, "END_SETTLE_SECS", 0.4, raising=False)


def _session(tmp_path, history=(), harness="claude-code"):
    path = tmp_path / "t.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in history))
    return Session(id="cc", name="billing", cwd=str(tmp_path), pid=1, transcript=str(path), harness=harness), path


async def _follow(s, path, steps, settle_after=0.0, until=None):
    """Writes the steps (an entry, or a number: seconds to wait) and returns every feed line and each turn end. With
    `until(fed, ends)`, waits for it to hold before the settle: a busy machine can wake the follower late."""
    fed, ends = [], []

    async def feed(_s, text, respond):
        fed.append((text, respond))

    task = asyncio.create_task(sessions.follow_transcript(s, feed, lambda: ends.append(time.time())))
    await asyncio.sleep(0.4)  # it seeks to the end once the file exists
    with path.open("a") as f:
        for step in steps:
            if isinstance(step, (int, float)):
                await asyncio.sleep(step)
                continue
            f.write(json.dumps(step) + "\n")
            f.flush()
            await asyncio.sleep(0.02)
    deadline = time.monotonic() + 10
    while until and not until(fed, ends) and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.5 + settle_after)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return fed, ends


def _finished(fed):
    return [text for text, respond in fed if sessions.FINAL_MARK in text]


def test_a_stop_hook_that_sends_it_back_to_work_gives_one_report_at_the_real_end(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])  # a record that writes turn_duration
    steps = [user("run the tests"), end("m1", "All tests pass."), summary(), feedback(), tool("m2", "t1"), result("t1"),
             end("m3", "Lint is clean too."), duration()]
    fed, ends = asyncio.run(_follow(s, path, steps, settle_after=0.5, until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert report.endswith("Lint is clean too.")
    assert len(ends) == 1
    assert any("All tests pass." in text and not respond for text, respond in fed)  # kept as progress, not a report


def test_one_message_written_in_several_entries_is_one_report(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    steps = [user("fix it"), thinking("m1"), end("m1", "Fixed the rounding."), end("m1", "Pushed to the branch."),
             summary(), duration()]
    fed, ends = asyncio.run(_follow(s, path, steps, until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert "Fixed the rounding." in report and "Pushed to the branch." in report
    assert len(ends) == 1


def test_where_the_record_writes_turn_duration_end_turn_alone_is_not_the_end(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    fed, ends = asyncio.run(_follow(s, path, [user("go"), end("m1", "Done.")], settle_after=0.6))
    assert _finished(fed) == [] and ends == []  # the hooks still run: Claude Code has not ended the turn


def test_with_no_turn_duration_end_turn_is_the_end_after_a_short_wait(tmp_path, fast):
    s, path = _session(tmp_path)
    fed, ends = asyncio.run(_follow(s, path, [user("go"), end("m1", "Done.")], settle_after=0.4,
                                    until=lambda fed, ends: ends))
    assert [r.rsplit(sessions.FINAL_MARK, 1)[-1] for r in _finished(fed)] == ["Done."] and len(ends) == 1


def test_with_no_turn_duration_a_stop_hook_inside_the_wait_still_gives_one_report(tmp_path, fast):
    s, path = _session(tmp_path)
    steps = [user("go"), end("m1", "Docs updated."), feedback("update the changelog"), end("m2", "Changelog updated.")]
    fed, ends = asyncio.run(_follow(s, path, steps, settle_after=0.4, until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert report.endswith("Changelog updated.") and len(ends) == 1


def test_with_no_turn_duration_the_next_prompt_gives_the_report_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "END_SETTLE_SECS", 30.0, raising=False)
    s, path = _session(tmp_path)
    fed, ends = asyncio.run(_follow(s, path, [user("go"), end("m1", "Done."), user("now the docs")],
                                    until=lambda fed, ends: ends))
    assert len(_finished(fed)) == 1 and len(ends) == 1


def test_turn_duration_seen_live_is_the_end_from_then_on(tmp_path, fast):
    s, path = _session(tmp_path)  # a new record: nothing says yet that it writes turn_duration
    steps = [user("go"), end("m1", "One."), duration(), 0.6, user("again"), end("m2", "Two."), 0.6]
    fed, ends = asyncio.run(_follow(s, path, steps, until=lambda fed, ends: ends))
    assert [r.rsplit(sessions.FINAL_MARK, 1)[-1] for r in _finished(fed)] == ["One."]  # "Two." waits for its turn_duration


def test_an_interrupt_after_end_turn_is_not_a_report(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    steps = [user("go"), end("m1", "Starting the deploy."), feedback("deploy it"), tool("m2", "t1"),
             user([{"type": "text", "text": "[Request interrupted by user for tool use]"}]), duration()]
    fed, ends = asyncio.run(_follow(s, path, steps, until=lambda fed, ends: ends))
    assert _finished(fed) == []
    assert any("interrupted" in text for text, _ in fed) and len(ends) == 1


@pytest.mark.parametrize("harness", ["codex", "opencode"])
def test_a_record_pointe_writes_for_another_agent_is_reported_at_once(tmp_path, monkeypatch, harness):
    """Codex's and OpenCode's records are written by Pointe once per finished turn: no wait is added to them."""
    monkeypatch.setattr(sessions, "END_SETTLE_SECS", 30.0, raising=False)
    s, path = _session(tmp_path, harness=harness)
    fed, ends = asyncio.run(_follow(s, path, [user("go"), end("m1", "Done.")], until=lambda fed, ends: _finished(fed)))
    assert len(_finished(fed)) == 1


# ---------- what the user hears on a call ----------

def test_on_a_call_the_user_hears_finished_once_and_never_the_early_end(d, monkeypatch, tmp_path, fast):
    no_reading_model(d, monkeypatch)
    path = tmp_path / "rec.jsonl"
    path.write_text(json.dumps(duration()) + "\n")
    s = add(d, "b", "billing", transcript=str(path))
    d.REGISTRY.active_id = s.id
    d.state.conn = conn = fake_conn()
    reports = []
    real_feed = d.feed

    async def feed(session, text, respond):
        if d.FINISHED_MARK in text:
            reports.append(text)
        await real_feed(session, text, respond)

    steps = [user("run the tests"), end("m1", "All tests pass, nothing else to do."), summary(), feedback(),
             tool("m2", "t1"), result("t1", "Found 3 errors."), end("m3", "Fixed three lint errors; lint is clean now."),
             duration()]

    async def go():
        task = asyncio.create_task(sessions.follow_transcript(s, feed, lambda: None))
        await asyncio.sleep(0.4)
        with path.open("a") as f:
            for step in steps:
                f.write(json.dumps(step) + "\n")
                f.flush()
                await asyncio.sleep(0.05)
        deadline = time.monotonic() + 10  # a busy machine can wake the follower late
        while not reports and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        await asyncio.sleep(1.0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())
    said = spoken(conn)
    assert len(reports) == 1 and "lint is clean now" in reports[0]
    assert "lint is clean now" in said
    assert "nothing else to do" not in said.split("lint is clean now")[-1]  # no early "finished" after the real one
    assert "All tests pass, nothing else to do." not in "".join(reports)


def test_a_stop_hook_feedback_is_not_something_the_user_typed(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    s.busy = True
    fed, ends = asyncio.run(_follow(s, path, [end("m1", "Done."), feedback("also update the docs")]))
    assert not any("typed" in text for text, _ in fed)
    assert s.busy is True and ends == []  # it went back to work: still busy


def test_words_not_yet_reported_when_the_call_drops_are_reported_by_the_next_follower(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    first, _ = asyncio.run(_follow(s, path, [user("go"), end("m1", "The branch is fix-rounding.")]))
    assert _finished(first) == []  # the follower stopped before Claude Code ended the turn
    fed, ends = asyncio.run(_follow(s, path, [duration()], until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert report.endswith("The branch is fix-rounding.") and len(ends) == 1


def test_with_no_turn_duration_a_slow_stop_hook_continuation_is_not_reported_early(tmp_path, fast):
    s, path = _session(tmp_path)
    steps = [user("go"), end("m1", "Docs updated."), feedback("update the changelog"), 0.8,
             end("m2", "Changelog updated.")]
    fed, ends = asyncio.run(_follow(s, path, steps, settle_after=0.4, until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert report.endswith("Changelog updated.") and "Docs updated." not in report and len(ends) == 1


def test_work_after_end_turn_makes_those_words_progress_even_unannounced(tmp_path, fast):
    """A hook's feedback can come in an entry Pointe does not read: the agent working again is enough."""
    s, path = _session(tmp_path, [duration()])
    steps = [user("go"), end("m1", "Tests pass."), tool("m2", "t1"), result("t1"), end("m3", "Lint is clean."), duration()]
    fed, ends = asyncio.run(_follow(s, path, steps, until=lambda fed, ends: ends))
    [report] = _finished(fed)
    assert report.endswith("Lint is clean.") and "Tests pass." not in report and len(ends) == 1


def test_an_interrupt_between_end_turn_and_the_turns_end_is_not_a_report(tmp_path, fast):
    s, path = _session(tmp_path, [duration()])
    steps = [user("go"), end("m1", "Starting the deploy."), user("[Request interrupted by user]"), duration()]
    fed, ends = asyncio.run(_follow(s, path, steps, until=lambda fed, ends: ends))
    assert _finished(fed) == [] and len(ends) == 1


def test_a_crash_after_end_turn_is_heard_as_closed_never_as_finished(d, monkeypatch, tmp_path, fast):
    """Claude Code wrote its answer, then died before its Stop hooks ended the turn: the call hears that the session
    closed (daemon._reap_dead), not a report of a turn that never ended."""
    no_reading_model(d, monkeypatch)
    path = tmp_path / "rec.jsonl"
    path.write_text(json.dumps(duration()) + "\n")
    s = add(d, "b", "billing", transcript=str(path))
    d.REGISTRY.active_id = s.id
    d.state.conn = conn = fake_conn()

    async def go():
        task = asyncio.create_task(sessions.follow_transcript(s, d.feed, lambda: None))
        await asyncio.sleep(0.4)
        with path.open("a") as f:
            f.write(json.dumps(user("deploy it")) + "\n" + json.dumps(end("m1", "Deployed to staging.")) + "\n")
        await asyncio.sleep(0.8)
        monkeypatch.setattr(s, "alive", lambda: False, raising=False)
        await d._reap_dead()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())
    said = spoken(conn)
    assert "billing closed" in said and "Deployed to staging." not in said
    assert d.FINISHED_MARK not in said
