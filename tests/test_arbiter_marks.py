"""After the switch-over the arbiter orders speech by its kind, set by the code that builds the text (arbiter.Speech,
dev/patches/arbiter.patch), never by the words. A producer that forgets its mark is plain news: a permission would wait
behind reports. Each test runs one real producer and checks the kind the arbiter is handed. Skipped before the
switch-over. Names are invented.

uv run pytest -q tests/test_arbiter_marks.py
"""

import ast
import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

import conflicts  # noqa: E402
from test_orchestrator import add, d, fake_conn  # noqa: E402,F401  (d is the daemon fixture)


@pytest.fixture
def switched(d):  # noqa: F811
    if not hasattr(d, "_arbiter_item"):
        pytest.skip("the switch-over patch is not applied to this tree (dev/patches/arbiter.patch)")
    d.state.conn = fake_conn()
    return d


def _kinds(d, plain=None):  # noqa: F811
    """The kinds the arbiter is handed. The same words with no kind (a test's, another module's) are classed by their
    header as their producer marks them, or as `plain` says where the header alone cannot tell."""
    fed = [text for text, respond in d.state.conn.injector.fed if respond]
    assert [d._arbiter_item(str(text)).kind for text in fed] == (plain or [text.kind for text in fed])
    return [d._arbiter_item(text).kind for text in fed]


def _finished(d, text):  # noqa: F811
    return f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}{text}"


def _no_reader(d, monkeypatch):  # noqa: F811
    async def digest(session, text):
        return {}
    monkeypatch.setattr(d, "_digest_turn", digest)


def test_a_short_report_of_work_the_user_sent_is_a_result(switched, monkeypatch):
    s = add(switched, "g", "granary")
    switched.state.unconfirmed["g"] = ["Add a docstring to load_batches."]
    _no_reader(switched, monkeypatch)
    asyncio.run(switched.feed(s, _finished(switched, "Docstring added to `load_batches`."), True))
    assert _kinds(switched) == ["result"]


def test_the_short_answer_to_the_users_question_is_an_answer(switched, monkeypatch):
    s = add(switched, "g", "granary")
    switched.state.unconfirmed["g"] = ["Which branch is it on?"]
    _no_reader(switched, monkeypatch)
    asyncio.run(switched.feed(s, _finished(switched, "It is on fix-refund-rounding."), True))
    # Its header is a finished turn's; "It answered the question you sent it" comes after it, so plain words are a result.
    assert _kinds(switched, plain=["result"]) == ["answer"]


def test_a_report_the_user_talked_over_comes_back_as_a_result(switched):
    injector = switched.FeedInjector()
    injector._cut, injector._cut_heard = "The export is fixed and all checks pass.", "The export"
    assert switched._arbiter_item(injector._resume_text()).kind == "resume"


def test_another_sessions_permission_is_a_permission(switched):
    add(switched, "l", "ledgerline")
    switched.REGISTRY.active_id = "l"
    asker = add(switched, "g", "granary")
    other = add(switched, "t", "tidepool")
    asker.permission_id, other.permission_id = "p1", "p2"  # two wait: neither takes the focus, it is announced
    switched.REGISTRY.mode = "orchestrator"
    asyncio.run(switched._announce_permission(asker))
    assert _kinds(switched) == ["permission"]


def test_the_read_out_of_the_active_sessions_request_is_a_request(switched):
    s = add(switched, "g", "granary")
    switched.REGISTRY.active_id = "g"
    s.permission_id, s.permission_text = "p1", "[permission request] Bash: rm -rf build"
    switched.state.front = None

    async def run():
        await switched._read_out(s)
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
    asyncio.run(run())
    assert _kinds(switched) == ["request"]


def test_the_sessions_waiting_on_a_permission_when_a_call_starts_are_a_permission(switched, monkeypatch):
    async def no_worker(_session):
        pass
    monkeypatch.setattr(switched, "_add_worker", no_worker)
    add(switched, "l", "ledgerline")
    switched.REGISTRY.active_id = "l"
    add(switched, "g", "granary").permission_id = "p1"
    asyncio.run(switched._on_connect(switched.state.conn))
    fed = [t for t, respond in switched.state.conn.injector.fed if respond and "waiting for a permission" in t]
    assert fed and [switched._arbiter_item(t).kind for t in fed] == ["permission"], switched.state.conn.injector.fed


def test_an_idle_reminder_is_a_reminder(switched, monkeypatch):
    from test_orchestrator import _run_nudger
    add(switched, "e", "bluebell")
    s = add(switched, "f", "lantern")
    s.permission_id, s.permission_delivered_at, s.permission_since = "x", float("inf"), time.time() - 180
    asyncio.run(_run_nudger(switched, monkeypatch, 0.5))
    kinds = {switched._arbiter_item(t).kind for t, respond in switched.state.conn.injector.fed if "[idle session]" in t}
    assert kinds == {"reminder"}


@pytest.mark.parametrize("severity, kind", [("normal", "conflict"), ("high", "urgent_conflict")])
def test_two_sessions_that_disagree_are_a_conflict_said_alone(switched, severity, kind):
    now = time.time()
    found = conflicts.Conflict(id="c1", a="a", b="b", a_name="granary", b_name="tidepool", a_agent="claude-code",
                               b_agent="claude-code", claim_a="the migration passed", claim_b="the test failed",
                               at_a=now - 30, at_b=now, at=now, why="", severity=severity, question_a="", question_b="")
    assert switched._arbiter_item(switched._conflict_speech(found)).kind == kind


def test_the_answer_a_copy_of_a_session_gave_is_an_answer(switched, monkeypatch):
    s = add(switched, "g", "granary")

    async def side_question(target, prompt):
        return "It is on fix-refund-rounding."
    monkeypatch.setattr(switched.harnesses, "of", lambda session: SimpleNamespace(side_question=side_question))
    asyncio.run(switched._ask_copy(s, "which branch?"))
    assert _kinds(switched) == ["answer"]


def test_a_request_the_user_approves_in_the_terminal_is_a_permission(switched, monkeypatch):
    local, remote = add(switched, "g", "granary"), add(switched, "t", "tidepool")  # two names: two texts, two marks
    monkeypatch.setattr(switched.vendors, "config", lambda: {"approvals": "terminal"})
    monkeypatch.setattr(switched, "_nobody_hears", lambda session: False)
    asyncio.run(switched._harness_permission(local, "Bash", {"command": "ls"}))
    asyncio.run(switched.remote_permission(remote, "p1", "Bash", "list files", "ls", "ls"))
    assert _kinds(switched) == ["permission", "permission"]


def test_the_lines_a_plan_puts_in_place_of_reports_keep_their_kind(switched):
    """The plan's own lines are queued as text; read back, the line outside the Focus must still be the outside line."""
    for sid, name in (("s1", "lead"), ("s2", "billing"), ("s3", "docs"), ("s4", "search"), ("s5", "atlas")):
        add(switched, sid, name)
    switched.REGISTRY.active_id = "s1"
    queue = switched.arbiter.Queue(item=switched._arbiter_item)
    for name in ("docs", "search", "atlas", "billing"):
        text = f"[{name} finished its turn, not the active session] Say one short line, starting with its name:\n{name} is done."
        queue.add(switched._arbiter_item(switched.arbiter.Speech(text, "report")))
    focus = [{"line_id": "f1", "sessions": ["s2"], "folder": ""}]
    decision = switched.arbiter.decide(queue, switched.arbiter.Moment(now=time.time(), focus=focus))
    switched._arbiter_mark(decision, time.time())
    assert decision.turn is not None and decision.turn.text.startswith("[billing")
    waiting = switched.arbiter.Queue(queue.updates, switched._arbiter_item).items  # the next gap, as the hook builds it
    assert [i.kind for i in waiting] == ["outside"] and waiting[0].line.startswith("Outside your focus")


def _built_text(node, constants):
    """A string the daemon builds, with each {name} it fills in: a known constant's value, else "x"."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else
                       constants.get(getattr(v.value, "id", ""), "x") for v in node.values)
    return None


# Functions that build an update's text into a variable or return it, and the function that makes it a Speech.
MARKED_LATER = {"feed": "feed", "_resume_text": "_resume_text", "_conflict_speech": "_conflict_speech",
                "_direct_left_reply": "_direct_left_reply", "_quick_answer": "feed", "_active_report": "feed"}


def test_every_update_the_daemon_builds_carries_its_kind(switched):
    """Every text in daemon.py with an update's header (conversation.is_update) is made an arbiter.Speech where it is
    built, or is one of MARKED_LATER, or only goes to the screens (_hold_news). A producer added without its kind would
    be plain news, and inject would decide by its words whether it is an update."""
    tree = ast.parse(Path(switched.__file__).read_text())
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    constants = {"FINISHED_MARK": switched.FINISHED_MARK}

    def where(node):
        func, verdict = None, None
        while node in parent:
            node = parent[node]
            if verdict is None and isinstance(node, ast.Call):
                f = node.func
                name, owner = getattr(f, "attr", getattr(f, "id", "")), getattr(getattr(f, "value", None), "id", "")
                if (owner, name) == ("arbiter", "Speech"):
                    verdict = "marked"
                elif name in ("_hold_news", "startswith") or owner == "logger":
                    verdict = "not speech"
            if verdict is None and isinstance(node, ast.Compare):
                verdict = "not speech"
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and func is None:
                func = node.name
        return func, verdict

    unmarked = []
    for node in ast.walk(tree):
        text = _built_text(node, constants)
        if text is None or isinstance(parent.get(node), ast.JoinedStr) or not switched.flow.is_update(text):
            continue
        func, verdict = where(node)
        if verdict is None and func not in MARKED_LATER:
            unmarked.append(f"{node.lineno} {func}: {text[:60]!r}")
    assert not unmarked, unmarked
    for func, marker in MARKED_LATER.items():  # each marker still makes the text a Speech
        body = next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == marker)
        assert any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "Speech" for n in ast.walk(body)), func
