"""With no Focus, the arbiter says what Pointe says today, in the order it says it today.

The scenarios are those of tests/test_three_finish_at_once.py and tests/test_two_answers_queued.py, and the other
branches of `FeedInjector._deliver_if_free`: two answers waited for, progress replaced, a permission read-out first,
three finished turns as one line, a conflict said alone, daemon news as one batch. Each is run through the live
`_deliver_if_free` (until the switch-over in dev/patches/arbiter.patch, today's code) and through `arbiter.decide`, gap by gap
on a free floor, and both must equal tests/fixtures/arbiter_golden.json. Names are invented.

uv run pytest -q tests/test_arbiter_golden.py
"""

import asyncio
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

import arbiter  # noqa: E402
from test_orchestrator import add, d  # noqa: E402,F401  (d is the daemon fixture)

GOLDEN = Path(__file__).parent / "fixtures" / "arbiter_golden.json"
REPORT = "[{} finished its turn, not the active session] Say one short line, starting with its name:\n{}"
URGENT = "[{} finished its turn, not the active session, and this is urgent] Say this, starting with its name, keeping every number and caveat:\n{}"
ANSWER = "[granary: claude-code finished its turn] It answered the question you sent it. Tell the user: {}"
PROGRESS = "[granary: claude-code finished its turn] Tell the user this: {}"

# Each: the sessions (name, and whether it is active or waits on a yes), what waits in the queue with the kind the code
# that built it sets (arbiter.KINDS: the daemon marks it where the text is made, dev/patches/arbiter.patch), and per gap what holds
# the floor: a permission read-out waiting for the same gap, "hold the reports", a question just put to a session,
# Pointe speaking, speech held while it answers. Gaps go on until nothing waits.
SCENARIOS = {
    "three_finish_while_a_yes_waits": {
        "sessions": {"billing": "permission", "docs": "", "search": "", "atlas": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written.")),
                  ("report", REPORT.format("search", "The index rebuild failed on shard two.")),
                  ("report", REPORT.format("atlas", "The map tiles are regenerated."))],
        "gates": [{"read_out": True}],
    },
    "one_finishes_while_a_yes_waits": {
        "sessions": {"billing": "permission", "docs": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written."))],
        "gates": [{"read_out": True}],
    },
    "two_answers_waited_for": {
        "sessions": {"granary": ""}, "active": "granary",
        "queue": [("answer", ANSWER.format("the approver is Dana.")), ("answer", ANSWER.format("add an index."))],
    },
    "progress_replaced": {
        "sessions": {"granary": ""}, "active": "granary",
        "queue": [("result", PROGRESS.format("3 of 7 checks done.")), ("result", PROGRESS.format("all checks green."))],
    },
    "urgent_then_two_reports": {
        "sessions": {"billing": "", "docs": "", "search": "", "atlas": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written.")),
                  ("urgent", URGENT.format("search", "The index rebuild failed on shard two.")),
                  ("report", REPORT.format("atlas", "The map tiles are regenerated."))],
    },
    "a_conflict_is_said_alone": {
        "sessions": {"billing": "", "docs": ""}, "active": "docs",
        "queue": [("result", REPORT.format("docs", "The schema changes tomorrow.").replace(", not the active session", "")),
                  ("conflict", "[two sessions disagree] billing said: the schema is final. docs said: the schema changes "
                               "tomorrow. Say both claims, side by side.")],
    },
    "held_news_waits_and_an_answer_does_not": {
        "sessions": {"billing": "", "docs": "", "granary": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written.")), ("answer", ANSWER.format("the approver is Dana."))],
        "gates": [{"news_held": True}, {"news_held": True}],
    },
    "the_answer_to_a_question_just_asked_goes_first": {
        "sessions": {"billing": "", "docs": "", "granary": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written."))],
        "gates": [{"question_to": "granary"}],
    },
    "nothing_while_pointe_speaks_or_holds_speech": {
        "sessions": {"billing": "", "docs": ""}, "active": "billing",
        "queue": [("report", REPORT.format("docs", "The changelog is written."))],
        "gates": [{"bot_speaking": True}, {"holding": True}],
    },
    "daemon_news_as_one_batch": {
        "sessions": {"billing": "", "juniper": "", "tide": ""}, "active": "billing",
        "queue": [("news", "[session joined] juniper is now on the call, working on the export."),
                  ("reminder", "[idle session] tide has been idle for 20 minutes with its last answer unread.")],
    },
}

_REPORT_OF = re.compile(r"^\[([^\]:]+?)(?::)? ?(?:claude-code )?finished its turn")


def _item(kind: str, text: str, scenario: dict) -> arbiter.Item:
    """What the daemon's hook builds for a queued text (dev/patches/arbiter.patch, _arbiter_item), from the scenario's facts."""
    found = _REPORT_OF.match(text)
    name = found.group(1).strip() if found else None
    known = name in scenario["sessions"]
    return arbiter.Item(text, report=name, known=known, session_id=name or "", kind=kind,
                        needs_user=known and scenario["sessions"][name] == "permission",
                        thread=known and scenario["active"] == name)


def _through_the_arbiter(scenario: dict) -> list:
    queue = arbiter.Queue()
    for kind, text in scenario["queue"]:
        queue.add(_item(kind, text, scenario))
    out = []
    for gap in range(10):
        if not queue:
            break
        g = _gates(scenario, gap)
        decision = arbiter.decide(queue, arbiter.Moment(
            now=1_000_000.0 + gap, read_out_waiting=g.get("read_out", False), news_held=g.get("news_held", False),
            question_to=g.get("question_to"), bot_speaking=g.get("bot_speaking", False), holding=g.get("holding", False)))
        out.append(_outcome(decision))
    return out


def _gates(scenario: dict, gap: int) -> dict:
    gates = scenario.get("gates", [])
    return gates[gap] if gap < len(gates) else {}


def _outcome(decision: arbiter.Decision) -> dict:
    if decision.wait is not None:
        return {"wait": True}
    turn = decision.turn
    said = None if turn is None else ({"line": turn.line} if turn.line is not None else {"text": turn.text})
    return {"notes": list(decision.notes), "said": said}


def _through_the_daemon(d, monkeypatch, scenario: dict) -> list:
    from pipecat.frames.frames import LLMMessagesAppendFrame

    monkeypatch.setattr(d, "_floor_blocked", lambda **k: None)
    monkeypatch.setattr(d, "_question_out", lambda: None)
    monkeypatch.setattr(d, "REPLY_WAIT_SECS", 0.0)
    monkeypatch.setattr(d.FrameProcessor, "process_frame", lambda self, f, dirn: asyncio.sleep(0))
    monkeypatch.setattr(d, "_PLANNED", set())
    monkeypatch.setattr(d, "_VERBATIM", {})
    for i, (name, how) in enumerate(scenario["sessions"].items()):
        session = add(d, f"s{i}", name)
        if how == "permission":
            session.permission_id = "p1"
        if name == scenario["active"]:
            d.REGISTRY.active_id = session.id
    d.state.front = SimpleNamespace()
    gap_out: dict = {}

    async def respond(text):
        gap_out["said"] = {"text": text}

    async def say_verbatim(text, line):
        gap_out["said"] = {"line": line}

    async def push(frame, direction=None):
        if isinstance(frame, LLMMessagesAppendFrame):
            gap_out.setdefault("notes", []).append(frame.messages[0]["content"])

    async def run():
        injector = d.FeedInjector()
        injector._respond, injector._say_verbatim, injector.push_frame = respond, say_verbatim, push
        injector._deliverer = asyncio.get_running_loop().create_future()  # nobody polls but this test
        for kind, text in scenario["queue"]:
            injector._queue_update(arbiter.Speech(text, kind))  # as the code that builds it queues it; a str to today's
        out = []
        for gap in range(10):
            if not injector._updates:
                break
            g = _gates(scenario, gap)
            monkeypatch.setattr(d, "_READ_OUT_WAITING", {"p1"} if g.get("read_out") else set())
            monkeypatch.setattr(d.state, "news_held", g.get("news_held", False))
            asked = SimpleNamespace(name=g["question_to"]) if g.get("question_to") else None
            monkeypatch.setattr(d, "_question_out", lambda: asked)
            injector._bot_speaking, injector._held = g.get("bot_speaking", False), ["held"] if g.get("holding") else []
            gap_out.clear()
            if not await injector._deliver_if_free():
                out.append({"wait": True})
                continue
            out.append({"notes": gap_out.get("notes", []), "said": gap_out.get("said")})
        return out

    return asyncio.run(run())


def _golden() -> dict:
    return json.loads(GOLDEN.read_text())


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_arbiter_with_no_focus_says_what_pointe_says_today(name):
    assert _through_the_arbiter(SCENARIOS[name]) == _golden()[name]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_live_delivery_still_matches_the_golden(d, monkeypatch, name):  # noqa: F811
    """The golden is today's behaviour, not the arbiter's opinion of it: the live path must give it too. After the
    switch-over (dev/patches/arbiter.patch) this checks the patched daemon against the same file."""
    assert _through_the_daemon(d, monkeypatch, SCENARIOS[name]) == _golden()[name]


def test_the_golden_holds_the_guarantees_the_three_at_once_test_asserts():
    """The file is not taken on trust: the permission first, then one line naming the three (test_three_finish_at_once);
    both answers, each whole, in order (test_two_answers_queued); the last progress only."""
    golden = _golden()
    three = golden["three_finish_while_a_yes_waits"]
    assert three[0] == {"wait": True}
    assert [g["said"] for g in three[1:]] == [{"line": "Three finished: docs, search and atlas."}]
    answers = [g["said"]["text"] for g in golden["two_answers_waited_for"]]
    assert answers == [ANSWER.format("the approver is Dana."), ANSWER.format("add an index.")]
    assert [g["said"]["text"] for g in golden["progress_replaced"]] == [PROGRESS.format("all checks green.")]
    urgent = [g["said"] for g in golden["urgent_then_two_reports"]]
    assert "and this is urgent]" in urgent[0]["text"], urgent
