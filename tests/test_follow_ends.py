"""How the follower tells a turn's end, per harness, from recorded shapes (tests/fixtures/follow; content made up, shapes
from Claude Code 2.1.337 records, Codex 0.160.0 and OpenCode v2.3.2 source). Each fixture marks after every turn the one
end it must give. Exactly one end per turn; none on a step, on text an agent prints, or on a duplicate; an interrupt is
never done; a turn that ends with background work still running is not done."""

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import follow  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "follow"
THREAD = "00000000-0000-4000-8000-00000000c0de"


def _lines(name):
    return [json.loads(line) for line in (FIXTURES / name).read_text().splitlines()]


def _per_turn(lines, step, settle=None):
    """The ends given between two `expect` markers, one list per marker, and what each marker expects."""
    got, now, per, wanted = [], 1000.0, [], []
    for line in lines:
        if "expect" in line:
            if line.get("settle") and settle:
                now += follow.SETTLE_SECS + 0.1
                got += settle(now)
            per.append([kind for _, kind in got])
            wanted.append([line["expect"]])
            got = []
            continue
        now += 0.01
        got += step(line, now)
    assert not got, f"ends after the last turn: {got}"
    return per, wanted


# ---------- Claude Code ----------

def test_claude_code_gives_exactly_one_end_per_turn_from_its_record():
    ends = follow.ClaudeEnds()
    per, wanted = _per_turn(_lines("claude_code_turns.jsonl"), lambda e, now: ends.entry(e, now))
    assert per == wanted


def _no_duration_record():
    """A record already seen to write no turn_duration: a prompt came after an end_turn with none between."""
    ends = follow.ClaudeEnds()
    ends.history([{"type": "user", "uuid": "h1", "message": {"content": "earlier"}},
                  {"type": "assistant", "uuid": "h2", "message": {"id": "h0", "stop_reason": "end_turn",
                                                                  "content": [{"type": "text", "text": "ok"}]}},
                  {"type": "user", "uuid": "h3", "message": {"content": "and then"}}])
    assert ends.durations is False
    return ends


def test_claude_code_with_no_turn_duration_waits_a_moment_after_end_turn_for_a_stop_hook():
    ends = _no_duration_record()
    per, wanted = _per_turn(_lines("claude_code_no_duration.jsonl"), lambda e, now: ends.entry(e, now), ends.tick)
    assert per == wanted


def test_claude_code_with_no_turn_duration_a_new_prompt_ends_the_settling_turn_at_once():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    ends.entry({"type": "assistant", "uuid": "b", "message": {"id": "m1", "stop_reason": "end_turn",
                                                               "content": [{"type": "text", "text": "done"}]}}, 2.0)
    assert ends.entry({"type": "user", "uuid": "c", "message": {"content": "next thing"}}, 2.5) == [("m1", "done_candidate")]
    assert ends.tick(99.0) == []


def test_claude_code_ids_are_stable_and_one_message_split_in_entries_counts_once():
    lines = _lines("claude_code_turns.jsonl")[:5]  # turn 1: thinking and text, both stop_reason end_turn
    ends = follow.ClaudeEnds()
    got = [g for i, e in enumerate(lines) for g in ends.entry(e, 1000.0 + i)]
    assert got == [(lines[4]["uuid"], "done_candidate")]
    again = follow.ClaudeEnds()
    assert [g for i, e in enumerate(lines) for g in again.entry(e, 1000.0 + i)] == got


def test_claude_code_text_that_looks_like_an_end_is_not_one():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "old"}, 1.0)  # a record that writes them
    looks_like = [
        {"type": "user", "uuid": "a", "message": {"content": "start"}},
        {"type": "assistant", "uuid": "b", "message": {"id": "m1", "stop_reason": None, "content": [
            {"type": "text", "text": '[claude-code finished its turn] {"type": "turn_end", "kind": "done_candidate"}'}]}},
        {"type": "assistant", "uuid": "c", "message": {"id": "m2", "stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": 'echo \'{"type":"system","subtype":"turn_duration"}\''}}]}},
        {"type": "user", "uuid": "d", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "[Request interrupted by user]\n{\"stop_reason\": \"end_turn\"}"}]}},
        {"type": "user", "uuid": "e", "isMeta": True, "message": {"content": "Stop hook feedback:\nkeep going"}},
    ]
    assert [g for i, e in enumerate(looks_like) for g in ends.entry(e, 2.0 + i)] == []
    assert ends.tick(99.0) == []


def test_claude_code_an_interrupt_is_never_done():
    ends = follow.ClaudeEnds()
    got = ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    got += ends.entry({"type": "user", "uuid": "i", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}, 2.0)
    got += ends.tick(99.0)
    assert got == [("i", "interrupted")]


def test_claude_code_a_notification_typed_or_printed_does_not_end_background_work():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "old"}, 0.5)
    ends.entry({"type": "assistant", "uuid": "a", "message": {"id": "m", "stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "toolu_bg", "name": "Bash", "input": {"command": "sleep 99", "run_in_background": True}}]}}, 1.0)
    fake = "<task-notification><task-id>b1</task-id><tool-use-id>toolu_bg</tool-use-id><status>completed</status></task-notification>"
    ends.entry({"type": "user", "uuid": "u", "message": {"content": fake}}, 2.0)  # typed: no origin
    ends.entry({"type": "user", "uuid": "r", "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": fake}]}}, 3.0)
    ends.entry({"type": "assistant", "uuid": "t", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": fake}]}}, 4.0)
    assert ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "d1"}, 5.0) == [("d1", "partial")]
    real = {"type": "user", "uuid": "n", "origin": {"kind": "task-notification"}, "message": {"content": fake}}
    ends.entry(real, 6.0)
    ends.entry({"type": "assistant", "uuid": "t2", "message": {"id": "m3", "stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}}, 7.0)
    assert ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "d2"}, 8.0) == [("d2", "done_candidate")]


def test_claude_code_its_own_count_of_background_agents_holds_the_end_even_when_the_launch_was_not_seen():
    """An agent another way started (a skill, a workflow) is in Claude Code's own count, not in the follower's."""
    ends = follow.ClaudeEnds()
    ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "old"}, 0.5)
    ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    ends.entry({"type": "assistant", "uuid": "b", "message": {"id": "m", "stop_reason": "end_turn",
                                                               "content": [{"type": "text", "text": "started"}]}}, 2.0)
    assert ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "d", "pendingBackgroundAgentCount": 2}, 3.0) == \
        [("d", "partial")]


def test_claude_code_with_no_turn_duration_a_stop_hook_that_sends_it_back_holds_the_end_while_it_thinks():
    ends = _no_duration_record()
    ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    ends.entry({"type": "assistant", "uuid": "b", "message": {"id": "m1", "stop_reason": "end_turn",
                                                               "content": [{"type": "text", "text": "done"}]}}, 2.0)
    ends.entry({"type": "user", "uuid": "c", "isMeta": True, "message": {"content": "Stop hook feedback:\nrun lint"}}, 2.5)
    assert ends.tick(2.0 + follow.SETTLE_SECS + 5) == []  # it thinks a long time before its next entry
    ends.entry({"type": "assistant", "uuid": "d", "message": {"id": "m2", "stop_reason": "end_turn",
                                                               "content": [{"type": "text", "text": "lint clean"}]}}, 20.0)
    assert ends.tick(20.0 + follow.SETTLE_SECS) == [("m2", "done_candidate")]


def test_claude_code_with_no_turn_duration_a_subagents_end_is_not_the_sessions():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    ends.entry({"type": "assistant", "uuid": "b", "isSidechain": True, "message": {
        "id": "s1", "stop_reason": "end_turn", "content": [{"type": "text", "text": "subagent done"}]}}, 2.0)
    assert ends.tick(2.0 + follow.SETTLE_SECS + 1) == []


def test_codex_the_same_turn_id_on_a_new_link_is_a_new_turn():
    ends = follow.CodexEnds(THREAD)
    done = {"threadId": THREAD, "turn": {"id": "t1", "status": "completed"}}
    assert ends.message("turn/completed", done, None) == [("t1", "done_candidate")]
    ends.new_link()
    assert ends.message("turn/completed", done, None) == [("t1@1", "done_candidate")]
    assert ends.message("turn/completed", done, None) == []


def test_claude_code_a_background_launch_that_failed_does_not_hold_the_end():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "old"}, 0.5)
    ends.entry({"type": "assistant", "uuid": "a", "message": {"id": "m", "stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "toolu_bg", "name": "Bash", "input": {"command": "x", "run_in_background": True}}]}}, 1.0)
    ends.entry({"type": "user", "uuid": "r", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "toolu_bg", "content": "Permission denied", "is_error": True}]}}, 2.0)
    ends.entry({"type": "assistant", "uuid": "t", "message": {"id": "m2", "stop_reason": "end_turn", "content": [{"type": "text", "text": "no"}]}}, 3.0)
    assert ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "d"}, 4.0) == [("d", "done_candidate")]


def test_claude_code_a_turn_that_ends_with_no_final_answer_is_not_done():
    ends = follow.ClaudeEnds()
    ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "old"}, 0.5)
    ends.entry({"type": "user", "uuid": "a", "message": {"content": "go"}}, 1.0)
    ends.entry({"type": "assistant", "uuid": "b", "message": {"id": "m", "stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "x"}}]}}, 2.0)
    ends.entry({"type": "user", "uuid": "c", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "x"}]}}, 3.0)
    assert ends.entry({"type": "system", "subtype": "turn_duration", "uuid": "d"}, 4.0) == [("d", "partial")]


def test_claude_code_history_builds_the_state_and_gives_no_end():
    lines = _lines("claude_code_turns.jsonl")
    cut = next(i for i, e in enumerate(lines) if e.get("message", {}).get("id") == "msg_08")  # the shell b1 runs
    ends = follow.ClaudeEnds()
    assert ends.history([e for e in lines[:cut] if "expect" not in e]) is None
    rest = [e for e in lines[cut:] if "expect" not in e]
    got = [g for i, e in enumerate(rest) for g in ends.entry(e, 2000.0 + i)]
    assert got[0][1] == "partial"  # the shell launched before following began still holds the end


def _prompt(uuid, text):
    return {"type": "user", "uuid": uuid, "message": {"role": "user", "content": text}}


def _said(uuid, mid, text="Done.", stop="end_turn"):
    return {"type": "assistant", "uuid": uuid, "message": {"id": mid, "stop_reason": stop, "content": [{"type": "text", "text": text}]}}


def _stop_hook_feedback(uuid):
    return {"type": "user", "uuid": uuid, "isMeta": True, "message": {"role": "user", "content": "Stop hook feedback:\nrun the linter"}}


_DURATION = {"type": "system", "subtype": "turn_duration", "durationMs": 900, "messageCount": 3}


def test_claude_code_a_fresh_records_first_turn_waits_out_a_slow_stop_hook():
    """A record with nothing in it yet may write turn_duration or not: its first end_turn is not the end after
    SETTLE_SECS, only after a prompt or FIRST_SETTLE_SECS. A Stop hook that sends it back after 6 s is one turn."""
    ends = follow.ClaudeEnds()
    got = ends.entry(_prompt("a", "go"), 1.0) + ends.entry(_said("b", "m1", "Tests pass."), 2.0)
    got += ends.tick(2.0 + follow.SETTLE_SECS + 1)
    got += ends.entry(_stop_hook_feedback("c"), 8.5) + ends.entry(_said("d", "m2", "Lint clean too."), 9.0)
    got += ends.entry({**_DURATION, "uuid": "e"}, 9.1) + ends.tick(500.0)
    assert got == [("e", "done_candidate")]


def test_claude_code_a_record_shown_to_write_no_turn_duration_settles_in_seconds():
    """Once a prompt followed an end_turn with no turn_duration, the record writes none: an end settles in
    SETTLE_SECS from then on, and the first one ended at that prompt."""
    ends = follow.ClaudeEnds()
    got = ends.entry(_prompt("a", "go"), 1.0) + ends.entry(_said("b", "m1"), 2.0)
    got += ends.entry(_prompt("c", "next"), 3.0)
    got += ends.entry(_said("d", "m2"), 4.0) + ends.tick(4.0 + follow.SETTLE_SECS + 0.1)
    assert got == [("m1", "done_candidate"), ("m2", "done_candidate")]


def test_claude_code_a_fresh_records_first_end_comes_after_the_longer_wait():
    ends = follow.ClaudeEnds()
    ends.entry(_prompt("a", "go"), 1.0)
    ends.entry(_said("b", "m1"), 2.0)
    assert ends.tick(2.0 + follow.FIRST_SETTLE_SECS - 1) == []
    assert ends.tick(2.0 + follow.FIRST_SETTLE_SECS + 0.1) == [("m1", "done_candidate")]


@pytest.mark.parametrize("command", [
    ["<local-command-caveat>Caveat: generated by local commands.</local-command-caveat>",
     "<command-name>/model</command-name>\n<command-message>model</command-message>\n<command-args></command-args>",
     "<local-command-stdout>Set model to a model</local-command-stdout>"],
    ["<command-name>/cost</command-name>\n<command-message>cost</command-message>", "local_command"]],
    ids=["with-caveat", "no-output"])
def test_claude_code_a_local_slash_command_is_not_a_turn(command):
    ends = follow.ClaudeEnds()
    ends.entry({**_DURATION, "uuid": "d0"}, 0.5)  # a record that writes them
    for i, text in enumerate(command):
        if text == "local_command":  # Claude Code's own line for a command that printed nothing
            entry = {"type": "system", "subtype": "local_command", "uuid": f"c{i}", "content": "<command-name>/cost</command-name>"}
        else:
            entry = {"type": "user", "uuid": f"c{i}", "isMeta": text.startswith("<local-command-caveat>"),
                     "message": {"role": "user", "content": text}}
        assert ends.entry(entry, 1.0 + i) == []
    assert ends.open is not True, "an exit now would read as a failed turn"


@pytest.mark.parametrize("expanded", [True, False], ids=["with-its-prompt", "alone"])
def test_claude_code_a_skill_or_prompt_command_opens_its_turn(expanded):
    """/review runs as a turn: a crash after its one end_turn, before turn_duration, is failed, not nothing."""
    ends = follow.ClaudeEnds()
    ends.entry({**_DURATION, "uuid": "d0"}, 0.5)
    ends.entry(_prompt("c", "<command-message>review</command-message>\n<command-name>/review</command-name>\n<command-args></command-args>"), 1.0)
    if expanded:
        ends.entry({"type": "user", "uuid": "x", "isMeta": True, "message": {"role": "user", "content": "Review the open pull request."}}, 1.5)
    ends.entry(_said("r", "m1", "Reviewed: two findings."), 2.0)
    assert ends.open is True


def test_claude_code_a_local_command_after_an_end_turn_ends_the_settling_turn():
    ends = follow.ClaudeEnds()
    ends.entry(_prompt("a", "go"), 1.0)
    ends.entry(_said("b", "m1"), 2.0)
    assert ends.entry(_prompt("c", "<command-name>/clear</command-name>"), 3.0) == [("m1", "done_candidate")]


def test_claude_code_history_drops_background_work_its_process_did_not_survive():
    """Background tasks die with the Claude Code process that ran them: a launch from before the running process
    began never ended in the record, and never will."""
    launch = {"type": "assistant", "uuid": "l1", "timestamp": "2026-12-06T09:00:00Z", "message": {"id": "m0", "stop_reason": "tool_use",
              "content": [{"type": "tool_use", "id": "toolu_old", "name": "Bash", "input": {"command": "npm run dev", "run_in_background": True}}]}}
    started = {"type": "user", "uuid": "l2", "timestamp": "2026-12-06T09:00:01Z", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_old", "content": "Command running in background with ID: b9."}]},
        "toolUseResult": {"backgroundTaskId": "b9"}}
    past = [_prompt("p", "start the dev server"), launch, started, _said("s", "m1"), {**_DURATION, "uuid": "d1"}]
    process_began = datetime.fromisoformat("2026-12-06T09:30:00+00:00").timestamp()  # after the launch
    ends = follow.ClaudeEnds()
    ends.history(past, alive_since=process_began)
    got = ends.entry(_prompt("n", "now the docs"), 1.0) + ends.entry(_said("t", "m2"), 2.0) + ends.entry({**_DURATION, "uuid": "d2"}, 3.0)
    assert got == [("d2", "done_candidate")]
    kept = follow.ClaudeEnds()
    kept.history(past, alive_since=datetime.fromisoformat("2026-12-06T08:00:00+00:00").timestamp())  # still the same process
    got = kept.entry(_prompt("n", "now the docs"), 1.0) + kept.entry(_said("t", "m2"), 2.0) + kept.entry({**_DURATION, "uuid": "d2"}, 3.0)
    assert got == [("d2", "partial")]


def test_claude_code_a_local_commands_output_closes_only_the_turn_the_command_opened():
    """/review works; /cost run meanwhile prints its output: the review's turn still runs."""
    ends = follow.ClaudeEnds()
    ends.entry({**_DURATION, "uuid": "d0"}, 0.5)
    ends.entry(_prompt("c", "<command-message>review</command-message>\n<command-name>/review</command-name>"), 1.0)
    ends.entry({"type": "assistant", "uuid": "t", "message": {"id": "m1", "stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "toolu_r", "name": "Bash", "input": {"command": "git diff"}}]}}, 2.0)
    ends.entry(_prompt("o", "<local-command-stdout>Total cost: $0.10</local-command-stdout>"), 3.0)
    assert ends.open is True


def test_claude_code_an_end_the_long_wait_gave_still_shows_the_record_writes_no_turn_duration():
    """A user who always waits past FIRST_SETTLE_SECS before the next prompt: the prompt after an end with no
    turn_duration between still shows the record writes none, so later ends settle in SETTLE_SECS."""
    ends = follow.ClaudeEnds()
    ends.entry(_prompt("a", "go"), 1.0)
    ends.entry(_said("b", "m1"), 2.0)
    assert ends.tick(2.0 + follow.FIRST_SETTLE_SECS + 1) == [("m1", "done_candidate")]
    ends.entry(_prompt("c", "next"), 200.0)
    ends.entry(_said("d", "m2"), 201.0)
    assert ends.tick(201.0 + follow.SETTLE_SECS + 0.1) == [("m2", "done_candidate")]


def test_claude_code_a_local_command_at_the_prompt_shows_the_record_writes_no_turn_duration():
    ends = follow.ClaudeEnds()
    ends.entry(_prompt("a", "go"), 1.0)
    ends.entry(_said("b", "m1"), 2.0)
    assert ends.entry(_prompt("c", "<command-name>/cost</command-name>"), 3.0) == [("m1", "done_candidate")]
    ends.entry(_prompt("d", "next"), 4.0)
    ends.entry(_said("e", "m2"), 5.0)
    assert ends.tick(5.0 + follow.SETTLE_SECS + 0.1) == [("m2", "done_candidate")]


def test_claude_code_history_drops_a_launch_its_process_died_on_before_the_launch_said_it_started():
    launch = {"type": "assistant", "uuid": "l1", "timestamp": "2026-12-06T09:00:00Z", "message": {"id": "m0", "stop_reason": "tool_use",
              "content": [{"type": "tool_use", "id": "toolu_x", "name": "Bash", "input": {"command": "npm run dev", "run_in_background": True}}]}}
    ends = follow.ClaudeEnds()
    ends.history([_prompt("p", "start it"), launch], alive_since=datetime.fromisoformat("2026-12-06T09:30:00+00:00").timestamp())
    got = ends.entry(_prompt("n", "again"), 1.0) + ends.entry(_said("t", "m2"), 2.0) + ends.entry({**_DURATION, "uuid": "d2"}, 3.0)
    assert got == [("d2", "done_candidate")]


def test_claude_code_a_task_the_agent_stopped_is_over_with_no_notification():
    """TaskStop's result names the task; Claude Code often writes no task-notification for it after."""
    ends = follow.ClaudeEnds()
    ends.entry({**_DURATION, "uuid": "d0"}, 0.5)
    steps = [_prompt("a", "start the server, then stop it"),
             {"type": "assistant", "uuid": "b", "message": {"id": "m1", "stop_reason": "tool_use", "content": [
                 {"type": "tool_use", "id": "toolu_srv", "name": "Bash", "input": {"command": "npm run dev", "run_in_background": True}}]}},
             {"type": "user", "uuid": "c", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "toolu_srv", "content": "Command running in background with ID: b7."}]},
              "toolUseResult": {"backgroundTaskId": "b7"}},
             {"type": "assistant", "uuid": "d", "message": {"id": "m2", "stop_reason": "tool_use", "content": [
                 {"type": "tool_use", "id": "toolu_stop", "name": "TaskStop", "input": {"task_id": "b7"}}]}},
             {"type": "user", "uuid": "e", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "toolu_stop", "content": "Successfully stopped task: b7"}]},
              "toolUseResult": {"message": "Successfully stopped task: b7", "task_id": "b7", "task_type": "local_bash", "command": "npm run dev"}},
             _said("f", "m3", "Started and stopped it."), {**_DURATION, "uuid": "g"}]
    got = [g for i, e in enumerate(steps) for g in ends.entry(e, 1.0 + i)]
    assert got == [("g", "done_candidate")]


def test_claude_code_a_task_stop_that_failed_leaves_the_task_running():
    ends = follow.ClaudeEnds()
    ends.entry({**_DURATION, "uuid": "d0"}, 0.5)
    steps = [_prompt("a", "go"),
             {"type": "assistant", "uuid": "b", "message": {"id": "m1", "stop_reason": "tool_use", "content": [
                 {"type": "tool_use", "id": "toolu_srv", "name": "Bash", "input": {"command": "npm run dev", "run_in_background": True}}]}},
             {"type": "user", "uuid": "c", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "toolu_srv", "content": "running"}]}, "toolUseResult": {"backgroundTaskId": "b7"}},
             {"type": "assistant", "uuid": "d", "message": {"id": "m2", "stop_reason": "tool_use", "content": [
                 {"type": "tool_use", "id": "toolu_stop", "name": "TaskStop", "input": {"task_id": "b7"}}]}},
             {"type": "user", "uuid": "e", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "toolu_stop", "content": "No task found with ID: b7", "is_error": True}]}},
             _said("f", "m3"), {**_DURATION, "uuid": "g"}]
    got = [g for i, e in enumerate(steps) for g in ends.entry(e, 1.0 + i)]
    assert got == [("g", "partial")]


def test_codex_a_resume_that_finds_the_thread_running_marks_a_turn_open():
    """A turn runs now: an exit before its end is failed, also when the follower never saw it start."""
    import asyncio

    class Link:
        async def request(self, method, params):
            return {"thread": {"id": "th", "status": {"type": "active"}}} if method == "thread/resume" else {"data": []}

    ends = follow.CodexEnds("th")
    asyncio.run(follow.Follower._codex_resume(type("S", (), {"id": "th"})(), Link(), ends, asyncio.Queue()))
    assert ends.open is True


# ---------- Codex ----------

def test_codex_gives_exactly_one_end_per_turn_from_its_notifications():
    ends = follow.CodexEnds(THREAD)
    per, wanted = _per_turn(_lines("codex_notifications.jsonl"),
                            lambda m, now: ends.message(m["method"], m["params"], m.get("id")))
    assert per == wanted


def test_codex_a_server_request_or_another_thread_is_not_an_end():
    ends = follow.CodexEnds(THREAD)
    done = {"threadId": THREAD, "turn": {"id": "t1", "status": "completed"}}
    assert ends.message("turn/completed", done, 7) == []  # has an id: a request, never a notification
    assert ends.message("turn/completed", {**done, "threadId": "other"}, None) == []
    assert ends.message("turn/completed", {**done, "turn": {"id": "t1", "status": "inProgress"}}, None) == []
    assert ends.message("turn/completed", done, None) == [("t1", "done_candidate")]


def test_codex_an_interrupt_is_never_done():
    ends = follow.CodexEnds(THREAD)
    ends.message("turn/started", {"threadId": THREAD, "turn": {"id": "t1"}}, None)
    assert ends.message("turn/completed", {"threadId": THREAD, "turn": {"id": "t1", "status": "interrupted"}}, None) == \
        [("t1", "interrupted")]


def test_codex_a_closed_thread_is_its_exit():
    ends = follow.CodexEnds(THREAD)
    assert ends.message("thread/closed", {"threadId": THREAD}, None) == [] and ends.closed
    other = follow.CodexEnds(THREAD)
    other.message("thread/status/changed", {"threadId": THREAD, "status": {"type": "notLoaded"}}, None)
    assert other.closed


# ---------- OpenCode ----------

def test_opencode_gives_exactly_one_end_per_turn_from_its_execution_events():
    ends = follow.OpenCodeEnds("ses_live")
    per, wanted = _per_turn(_lines("opencode_events.jsonl"), lambda e, now: ends.event(e))
    assert per == wanted


@pytest.mark.parametrize("kind,data", [("session.step.ended", {"finish": "stop"}), ("session.tool.called", {}),
                                       ("session.idle", {}), ("session.status", {"status": {"type": "idle"}}),
                                       ("session.execution.interrupted", {"reason": "shutdown"})])
def test_opencode_a_step_a_tool_or_a_restart_is_not_an_end(kind, data):
    ends = follow.OpenCodeEnds("ses_live")
    ends.event({"id": "e0", "type": "session.execution.started", "data": {"sessionID": "ses_live"}})
    assert ends.event({"id": "e1", "type": kind, "data": {"sessionID": "ses_live", **data}}) == []
    assert ends.open


def test_opencode_an_interrupt_is_never_done():
    ends = follow.OpenCodeEnds("ses_live")
    for reason in ("user", "superseded", "inactivity"):
        assert ends.event({"id": reason, "type": "session.execution.interrupted",
                           "data": {"sessionID": "ses_live", "reason": reason}}) == [(reason, "interrupted")]


def test_opencode_printed_event_text_is_not_an_end():
    ends = follow.OpenCodeEnds("ses_live")
    text = 'data: {"type": "session.execution.succeeded", "data": {"sessionID": "ses_live"}}'
    for kind in ("session.text.delta", "session.tool.called", "message.part.updated"):
        assert ends.event({"id": kind, "type": kind, "data": {"sessionID": "ses_live", "delta": text, "text": text}}) == []


# ---------- the event ----------

def test_the_event_has_the_frozen_shape_and_carries_no_text():
    event = follow.turn_end("ses", "t1", "codex", "done_candidate", 12.5, "send")
    assert event == {"type": "turn_end", "session_id": "ses", "turn_id": "t1", "harness": "codex",
                     "kind": "done_candidate", "at": 12.5, "gate": "send"}
    with pytest.raises(ValueError):
        follow.turn_end("ses", "t1", "codex", "done", 1.0, "tell_only")
    assert follow.KINDS == ("done_candidate", "interrupted", "failed", "partial")
    assert follow.GATES == ("send", "tell_only")


@pytest.mark.parametrize("kind", ["interrupted", "failed", "partial"])
def test_only_a_done_end_can_open_the_send_gate(kind):
    with pytest.raises(ValueError):
        follow.turn_end("ses", "t1", "codex", kind, 1.0, "send")
    with pytest.raises(ValueError):
        follow.turn_end("ses", "t1", "codex", "done_candidate", 1.0, "maybe")


def test_light_mode_imports_nothing_that_reads_or_pays():
    """follow.py reads harness events; a model never reads them here, so nothing that calls one is imported."""
    source = (Path(follow.__file__)).read_text()
    for module in ("brain", "brief", "vendors", "conflicts", "nightshift", "daemon", "readout"):
        assert f"import {module}" not in source and f"from {module}" not in source, module
