"""A call opens quietly unless something waits on the user (NEXT.md L10, pointe/quiet_open.py).

The first call ever keeps its hello check; a permission held opens the call with its read-out, not a greeting before it;
a session waiting on the user, or the user waiting on a session, is greeted as before. Anything else: no greeting, no
model step, and the model is told the call opened quietly so it does not greet on the user's first words. Synthetic
sessions throughout.

uv run pytest -q tests/test_quiet_open.py
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from pipecat.frames.frames import LLMRunFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

import quiet_open  # noqa: E402
from test_orchestrator import add, d  # noqa: E402,F401  (d is the daemon fixture)

NOTES = {"goal": "Ship the billing retry fix", "state": "Idle, the fix is merged", "open": []}


def _open(d, monkeypatch):  # noqa: F811
    """The call's first frame on a BrainFront: what was spoken, and how many model steps ran."""
    steps = []

    async def step(*_a, **_k):
        steps.append(True)
        return SimpleNamespace(calls=[{"id": "c1", "name": "speak", "args": {"text": "Billing waits on you."}}], said="",
                               raw=None, vendor="fake", usage={})

    monkeypatch.setattr(d.vendors, "step", step)
    monkeypatch.setattr(d, "online", lambda s: True)
    front = d.BrainFront(d._opening_context())
    spoken = []

    async def push(frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, TTSSpeakFrame):
            spoken.append(frame.text)

    front.push_frame = push
    tasks = []
    front.create_task = lambda coro, name=None: tasks.append(asyncio.ensure_future(coro))

    async def run():
        await front.process_frame(LLMRunFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.gather(*tasks)

    asyncio.run(run())
    return front, spoken, steps


def _billing(d, **fields):  # noqa: F811
    s = add(d, "s1", "billing", **fields)
    s.brief = dict(NOTES)
    d.REGISTRY.active_id = "s1"
    return s


def test_nothing_waits_the_call_opens_silent_with_no_model_step(d, monkeypatch):  # noqa: F811
    _billing(d)
    front, spoken, steps = _open(d, monkeypatch)
    assert spoken == [] and steps == []
    assert front.brain.messages[-1]["content"].endswith(quiet_open.QUIET)  # its first reply does not greet either


def test_no_session_at_all_also_opens_silent(d, monkeypatch):  # noqa: F811
    _, spoken, steps = _open(d, monkeypatch)
    assert spoken == [] and steps == []


def test_the_first_call_ever_keeps_the_hello_check(d, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(d, "FIRST_HELLO", tmp_path / "first-hello")
    _billing(d)
    _, spoken, _ = _open(d, monkeypatch)
    assert spoken == [d.FIRST_GREETING]


def test_a_held_permission_opens_on_its_read_out_with_no_greeting_before_it(d, monkeypatch):  # noqa: F811
    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    front, spoken, steps = _open(d, monkeypatch)
    assert spoken == [] and steps == []  # _on_connect's _ask_permission says the read-out: the first words of the call
    assert front.brain.messages[-1]["content"].endswith(quiet_open.READ_OUT)  # and the model knows nothing else waits


def test_a_held_permission_with_more_waiting_tells_the_model_to_say_the_rest_after_it(d, monkeypatch):  # noqa: F811
    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    other = add(d, "s2", "docs")
    other.open_questions = ["Publish the changelog now?"]
    front, spoken, steps = _open(d, monkeypatch)
    assert spoken == [] and steps == []
    assert front.brain.messages[-1]["content"].endswith(quiet_open.READ_OUT_THEN)


def test_a_held_permissions_own_store_item_is_not_something_else_that_waits(d, monkeypatch, tmp_path):  # noqa: F811
    store = _store(d, monkeypatch, tmp_path / "a")
    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    store.open(kind="permission", trust="held", source="session", action_digest=store.digest(key="k"),
               key=d.attention.permission_key("s1", "p1"), session="billing", session_id="s1", title="billing asks")
    assert d.opening_note() == quiet_open.READ_OUT
    store.close()


def test_a_permission_asked_of_somebody_else_first_is_not_read_out_so_the_greeting_says_it(d, monkeypatch):  # noqa: F811
    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    monkeypatch.setattr(d, "_asked_first", lambda session: {"name": "Dana", "until": time.time() + 60})
    assert d.opening_note() is None


def test_a_permission_read_out_in_the_last_call_is_read_out_first_again_in_the_next(d, monkeypatch):  # noqa: F811
    """Review blocker: read in call 1, the call dropped; call 2 opened silent and _read_out_when_quiet saw it read."""
    from test_orchestrator import fake_conn

    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    s.permission_text = "[permission request] Bash: run the migration\n{\"command\": \"npm run migrate\"}"
    s.permission_read_at = s.permission_delivered_at = time.time() - 30  # read out, and the call dropped
    d._call_ended()
    monkeypatch.setattr(d, "online", lambda s: True)
    monkeypatch.setattr(d, "_floor_blocked", lambda **k: None)
    read = []

    async def read_out(session, unsure=False, early=False, urgent=False):
        read.append(session.name)
        session.permission_read_at = time.time()

    monkeypatch.setattr(d, "_read_out", read_out)
    monkeypatch.setattr(d.state, "front", SimpleNamespace(brain=None))

    async def run():
        await d._on_connect(fake_conn())
        for _ in range(50):
            if read:
                break
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert read == ["billing"], "the request read in the last call was not read out in this one"


def test_a_new_call_shuts_the_yes_window_of_the_last_one(d, monkeypatch):  # noqa: F811
    from test_orchestrator import fake_conn

    s = _billing(d)
    s.permission_id, s.permission_since = "p1", time.time()
    s.permission_read_at = s.permission_delivered_at = time.time() - 30
    monkeypatch.setattr(d, "_ask_permission", lambda session: asyncio.sleep(0))
    asyncio.run(d._on_connect(fake_conn()))
    assert s.permission_read_at == 0.0 and s.permission_delivered_at == float("inf")
    assert d.opening_note() == quiet_open.READ_OUT  # the read-out opens this call too


def test_a_permission_whose_machine_is_offline_is_not_read_out_so_the_greeting_says_it(d, monkeypatch):  # noqa: F811
    s = _billing(d, machine="kite")
    s.permission_id, s.permission_since = "p1", time.time()
    monkeypatch.setattr(d, "online", lambda s: False)
    assert d.opening_note() is None


def test_a_session_waiting_on_the_users_answer_is_greeted(d, monkeypatch):  # noqa: F811
    s = _billing(d)
    s.open_questions = ["Which region should the retry fix ship to first?"]
    _, spoken, steps = _open(d, monkeypatch)
    assert steps and spoken == ["Billing waits on you."]


def test_a_question_the_user_still_waits_on_is_greeted(d, monkeypatch):  # noqa: F811
    s = _billing(d)
    d.state.asked_before_connect = [s.id]
    _, spoken, _ = _open(d, monkeypatch)
    assert spoken == ["Back. Still waiting on billing's answer."]


def test_session_mode_speaks_only_of_its_pinned_session(d, monkeypatch):  # noqa: F811
    _billing(d)
    other = add(d, "s2", "docs")
    other.open_questions = ["Publish the changelog now?"]
    d.REGISTRY.mode = "session"
    assert d.opening_note() == quiet_open.QUIET  # docs' question is held for the screens in session mode, as its news is
    d.REGISTRY.mode = "orchestrator"
    assert d.opening_note() is None


def _store(d, monkeypatch, tmp_path):  # noqa: F811
    """The attention store of this test alone (the daemon's is shared by every test in a process)."""
    store = d.attention.Store(tmp_path / "attention")
    monkeypatch.setattr(d, "ATTENTION", store)
    return store


def _waiting(store, key: str, session_id: str = "", session: str = ""):
    return store.open(kind="question", trust="reported", source="agent" if not session_id else "session",
                      action_digest=store.digest(key=key), key=key, session=session, session_id=session_id,
                      title="It asks which region")


def test_an_item_open_in_the_attention_store_is_greeted(d, monkeypatch, tmp_path):  # noqa: F811
    store = _store(d, monkeypatch, tmp_path / "a")
    _billing(d)
    assert d.opening_note() == quiet_open.QUIET
    _waiting(store, "agent:mika:q1")  # an agent's question: no session holds it
    _, spoken, steps = _open(d, monkeypatch)
    assert steps and spoken == ["Billing waits on you."]
    store.close()


def test_an_answered_item_no_longer_waits(d, monkeypatch, tmp_path):  # noqa: F811
    store = _store(d, monkeypatch, tmp_path / "a")
    _billing(d)
    item = _waiting(store, "agent:mika:q1")
    store.answer(item.id, digest=item.action_digest, decision="dismiss", principal="owner", via="page")
    assert d.opening_note() == quiet_open.QUIET
    store.close()


def test_session_mode_counts_the_pinned_sessions_items_and_those_of_no_session(d, monkeypatch, tmp_path):  # noqa: F811
    store = _store(d, monkeypatch, tmp_path / "a")
    _billing(d)
    add(d, "s2", "docs")
    d.REGISTRY.mode = "session"
    _waiting(store, "agent:docs:q1", session_id="s2", session="docs")
    assert d.opening_note() == quiet_open.QUIET  # docs is not the pinned session
    _waiting(store, "agent:billing:q1", session_id="s1", session="billing")
    assert d.opening_note() is None
    store.close()


def test_another_sessions_permission_is_not_read_out_at_the_open_so_the_greeting_says_it(d, monkeypatch):  # noqa: F811
    _billing(d)
    other = add(d, "s2", "docs")
    other.permission_id, other.permission_since = "p2", time.time()  # not the active session: _on_connect names it
    assert d.opening_note() is None
