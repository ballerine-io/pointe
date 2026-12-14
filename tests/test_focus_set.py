"""Several sessions in focus ("Some sessions"): the daemon speaks and routes over the set only. Out of the set, news is
held as in One session; in it, the orchestrator's rules hold. The set changes only on the user's words or taps.

Offline: the brain, the mouth and the reading model are faked at their seams; the injector is the real FeedInjector."""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import Params, add, client_for, d, fake_conn, open_gates, record_dispatch  # noqa: E402,F401
from test_session_scope import Voice  # noqa: E402


@pytest.fixture
def some(d, monkeypatch):
    """A call on the brain front, alpha and beta in focus; gamma and delta out of it. Alpha is active."""
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_refresh_brief_soon", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_night_report", lambda s, r: asyncio.sleep(0))
    alpha, beta, gamma, delta = (add(d, i, n) for i, n in (("a", "alpha"), ("b", "beta"), ("c", "gamma"), ("x", "delta")))
    d.REGISTRY.set_active("a")
    d.REGISTRY.set_focus(["a", "b"])
    conn = fake_conn()
    voice = Voice(d)
    conn.injector = voice.injector
    d.state.conn, d.state.front, d.state.meeting = conn, None, None
    chimes: list[bool] = []

    async def tone(up):
        chimes.append(up)
    monkeypatch.setattr(d, "_tone", tone)
    d.HELD.take()
    d.LINES.lines.clear() if hasattr(d.LINES, "lines") else None
    yield SimpleNamespace(d=d, alpha=alpha, beta=beta, gamma=gamma, delta=delta, conn=conn, voice=voice, chimes=chimes)
    d.HELD.take()
    d.state.conn = None


def _reports(d, monkeypatch):
    async def digest(session, text):
        return {"line": f"{session.name}: all 12 tests pass.", "say": f"{session.name} finished: all 12 tests pass.",
                "final": "All 12 tests pass.", "urgency": "normal", "excerpt": "All 12 tests pass.", "speak": True}
    monkeypatch.setattr(d, "_digest_turn", digest)


def finished(d, name: str) -> str:
    return f"[{name} {d.FINISHED_MARK} {d.FINAL_MARK}All 12 tests pass."


async def settle():
    await asyncio.sleep(0.05)


def status(c) -> dict:
    return client_for(c.d).get("/voice/status").json()


# ---------- what is held ----------

def test_a_report_from_outside_the_set_is_held(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" not in c.voice.told()
    assert status(c)["held"]["count"] == 1


def test_a_report_from_a_member_that_is_not_active_is_said(some, monkeypatch):
    """In the set the orchestrator's rules hold: beta is not the active session, and its report is still said."""
    c = some
    _reports(c.d, monkeypatch)

    async def run():
        await c.d.feed(c.beta, finished(c.d, "beta"), True)
        await settle()
    asyncio.run(run())
    assert "12 tests" in c.voice.told() and status(c)["held"]["count"] == 0


def test_the_answer_to_a_request_this_voice_sent_outside_the_set_is_said(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)
    c.gamma.turn_mine = True

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" in c.voice.told() and status(c)["held"]["count"] == 0


def test_a_watched_sessions_report_is_said_whatever_the_focus(some, monkeypatch):
    """"Tell me when gamma is done": the user asked for that telling; focus does not hold it (rule 9)."""
    c = some
    _reports(c.d, monkeypatch)
    monkeypatch.setattr(c.d.HANDOFFS, "watched", lambda: {"c"})

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" in c.voice.told() and status(c)["held"]["count"] == 0


def test_a_watched_sessions_report_is_said_in_one_session_too(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)
    c.d.REGISTRY.mode = "session"  # pinned to alpha
    monkeypatch.setattr(c.d.HANDOFFS, "watched", lambda: {"c"})

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" in c.voice.told() and status(c)["held"]["count"] == 0


def _request(d, session, request_id="p9"):
    preview = json.dumps({"command": "pytest -q", "description": "Run the tests"})
    return d._put_permission(session, request_id, "Bash", "Run the tests", preview)


def test_an_approval_from_outside_the_set_is_held_with_one_chime(some):
    c = some

    async def run():
        await _request(c.d, c.gamma)
        await settle()
    asyncio.run(run())
    assert "gamma" not in c.voice.told() and c.chimes == [False]
    assert c.d.REGISTRY.active is c.alpha  # the request did not take the focus
    assert status(c)["held"]["approvals"] == 1


def test_an_approval_from_a_member_is_read_out(some):
    c = some

    async def run():
        await _request(c.d, c.beta)
        await settle()
    asyncio.run(run())
    assert c.d.REGISTRY.active is c.beta and c.chimes == []
    assert status(c)["held"]["approvals"] == 0


def _lines(c, monkeypatch) -> list[str]:
    said = []

    async def say_exactly(line, why=""):
        said.append(line)
    monkeypatch.setattr(c.d, "_say_exactly", say_exactly)
    return said


def test_a_held_approval_about_to_go_back_to_its_terminal_is_named_once(some, monkeypatch):
    """Q9: within URGENT_LEFT_SECS of its harness's deadline, a request held by focus is named, in fixed words: unseen, it
    would go back to its terminal. Nothing moves, so no yes answers it until it is read out."""
    c = some
    said = _lines(c, monkeypatch)

    async def run():
        await _request(c.d, c.gamma)
        await settle()
        await c.d._release_urgent_held()
        assert not said  # not urgent yet
        deadline = c.d.harnesses.of(c.gamma).permission_deadline
        c.gamma.permission_since = time.time() - deadline + 30  # 30 s left
        await c.d._release_urgent_held()
        await c.d._release_urgent_held()  # once
        await settle()
    asyncio.run(run())
    assert said == ["gamma's request goes back to its terminal in under a minute. Tap its card, or say switch to gamma "
                    "to hear it."]
    assert c.d.REGISTRY.active is c.alpha and c.d.REGISTRY.focus == ["a", "b"] and status(c)["held"]["approvals"] == 1
    assert c.gamma.permission_delivered_at == float("inf")  # no yes window opened


# ---------- routing ----------

def test_unaddressed_speech_with_nothing_to_go_on_asks_which_of_the_set(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "run the tests")

    async def nobody(*_a, **_k):
        return None
    monkeypatch.setattr(c.d, "_classify_target", nobody)
    c.d.REGISTRY.active_id = "c"  # the active session is out of the set: never the fallback
    p = Params(message="Run the tests.")
    asyncio.run(c.d.send_to_claude_code(p))
    assert sent == [] and p.results[0].get("ask") == "alpha or beta?", p.results


def test_the_classifier_picks_only_within_the_set(some, monkeypatch):
    c = some
    pools = []

    async def classify(message, pool, **_k):
        pools.append(sorted(s.name for s in pool))
        return pool[0]
    monkeypatch.setattr(c.d, "_classify_target", classify)
    c.d.state.last_utterance = "run the tests"
    targets, how = asyncio.run(c.d._route("Run the tests."))
    assert pools and all(p == ["alpha", "beta"] for p in pools) and targets[0].name in ("alpha", "beta")


def test_a_session_outside_the_set_named_as_the_addressee_takes_the_request_and_the_set_stays(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "tell gamma to run the tests")
    p = Params(message="Run the tests.")
    asyncio.run(c.d.send_to_claude_code(p))
    assert sent == [("gamma", "Run the tests.")], p.results
    assert c.d.REGISTRY.focus == ["a", "b"] and c.d.REGISTRY.mode == "orchestrator"
    assert "Sent to gamma, outside your focus." in p.results[0].get("say", ""), p.results


def test_a_name_only_mentioned_outside_the_set_is_asked_not_redirected(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "run the gamma tests")
    c.d.state.thread = ("a", time.time())
    p = Params(message="Run the gamma tests.")
    asyncio.run(c.d.send_to_claude_code(p))
    assert sent == [] and "gamma" in p.results[0].get("error", ""), p.results


def test_everyone_means_everyone_in_the_set(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "tell everyone to pull main")
    p = Params(message="Pull main.")
    asyncio.run(c.d.send_to_claude_code(p))
    assert sorted(n for n, _ in sent) == ["alpha", "beta"], sent
    assert "Sent to the 2 in focus." in p.results[0].get("say", ""), p.results


def test_everyone_skips_a_member_on_hold(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    c.beta.on_hold = True
    open_gates(c.d, monkeypatch, "tell everyone to pull main")
    asyncio.run(c.d.send_to_claude_code(Params(message="Pull main.")))
    assert [n for n, _ in sent] == ["alpha"]


def test_a_brain_dumps_one_turn_is_routed_over_every_session_and_the_set_stays(some, monkeypatch):
    c = some
    pools = []

    async def classify(message, pool, **_k):
        pools.append(sorted(s.name for s in pool))
        return pool[-1]
    monkeypatch.setattr(c.d, "_classify_target", classify)
    c.d.state.orchestrated_turn = c.d.state.last_utterance = "the whole dump, sent to all sessions"
    asyncio.run(c.d._route("Do the dump."))
    c.d.state.last_utterance = "run the tests"  # the next words: routed over the set again
    asyncio.run(c.d._route("Run the tests."))
    assert pools == [["alpha", "beta", "delta", "gamma"], ["alpha", "beta"]] and c.d.REGISTRY.focus == ["a", "b"]


# ---------- changing the set by voice ----------

async def _focus_words(d, said: str) -> dict:
    now = time.time()
    d.state.last_utterance, d.state.last_user_speech_at, d.state.last_switch_at = said, now, now - 5
    d.state.last_mode_at = now - 5
    p = Params(mode="session")
    await d.set_mode(p)
    return p.results[0]


@pytest.mark.parametrize("said,focus,line", [
    ("focus on alpha and gamma", ["a", "c"], "In focus: alpha and gamma."),
    ("add gamma to the focus", ["a", "b", "c"], "Added gamma. In focus: alpha, beta and gamma."),
    ("drop beta from the focus", ["a"], "Dropped beta. In focus: alpha only."),
])
def test_the_words_change_the_set_and_say_the_fixed_line(some, said, focus, line):
    c = some
    result = asyncio.run(_focus_words(c.d, said))
    assert c.d.REGISTRY.focus == focus, result
    assert result.get("say") == line, result


@pytest.mark.parametrize("said,focus,shown", [("all sessions", [], "All sessions"), ("focus on gamma", ["c"], "One session")])
def test_all_sessions_and_one_session_answer_as_they_did(some, said, focus, shown):
    """The voice says the mode as the screens name it (tests/test_mode_words.py): the same answer as before sets."""
    c = some
    result = asyncio.run(_focus_words(c.d, said))
    assert c.d.REGISTRY.focus == focus and result["shown_as"] == shown, result


def test_focus_on_one_makes_it_active(some):
    c = some
    asyncio.run(_focus_words(c.d, "focus on gamma"))
    assert c.d.REGISTRY.active is c.gamma and c.d.REGISTRY.mode == "session"


def test_what_am_i_focused_on(some):
    result = asyncio.run(_focus_words(some.d, "what am I focused on?"))
    assert result.get("say") == "In focus: alpha and beta." and some.d.REGISTRY.focus == ["a", "b"]


def test_over_the_cap_nothing_changes(some):
    c = some
    for i in range(3, 7):
        add(c.d, f"e{i}", f"echo{i}")
    c.d.REGISTRY.set_focus(["a", "b", "c", "x", "e3", "e4"])
    result = asyncio.run(_focus_words(c.d, "add echo5 to the focus"))
    assert result.get("say") == "That would be 7. A focus holds 6: drop one first."
    assert len(c.d.REGISTRY.focus) == 6


def test_a_name_two_sessions_share_is_asked(some):
    c = some
    add(c.d, "g2", "gamma-web")
    add(c.d, "g3", "gamma-api")
    result = asyncio.run(_focus_words(c.d, "add gamma-ish to the focus"))
    assert c.d.REGISTRY.focus == ["a", "b"]
    result = asyncio.run(_focus_words(c.d, "focus on alpha and gamma"))
    assert c.d.REGISTRY.focus in (["a", "c"], ["a", "b"])  # "gamma" is exactly one session's name


def test_the_words_must_be_fresh_speech(some):
    c = some
    c.d.state.last_utterance = "add gamma to the focus"
    c.d.state.last_user_speech_at = c.d.state.last_mode_at = time.time()  # no new words since the last change
    p = Params(mode="session")
    asyncio.run(c.d.set_mode(p))
    assert "error" in p.results[0] and c.d.REGISTRY.focus == ["a", "b"]


def test_leaving_a_set_tells_the_held_news(some, monkeypatch):
    c = some
    told = []

    async def tell(why):
        told.append(why)
    monkeypatch.setattr(c.d, "_tell_held", tell)
    c.d.HELD.add("gamma", "report", "gamma finished", "[gamma] done")

    async def run():
        await _focus_words(c.d, "all sessions")
        await settle()
    asyncio.run(run())
    assert told == ["back"]


def test_a_change_of_the_set_closes_every_open_yes_window(some):
    c = some
    c.beta.permission_id, c.beta.permission_delivered_at = "p1", time.time()
    asyncio.run(_focus_words(c.d, "add gamma to the focus"))
    assert c.beta.permission_delivered_at == float("inf")


# ---------- the route ----------

def _post(c, body):
    return client_for(c.d).post("/voice/focus", json=body)


def test_the_route_sets_adds_removes_and_clears(some):
    c = some
    r = _post(c, {"action": "set", "sessions": ["gamma", "x"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"focus": [{"id": "c", "name": "gamma"}, {"id": "x", "name": "delta"}], "mode": "orchestrator",
                        "shown_as": "Some sessions"}
    assert _post(c, {"action": "add", "sessions": ["alpha"]}).json()["focus"][-1] == {"id": "a", "name": "alpha"}
    r = _post(c, {"action": "remove", "sessions": ["gamma", "delta"]}).json()
    assert r == {"focus": [{"id": "a", "name": "alpha"}], "mode": "session", "shown_as": "One session"}
    assert c.d.REGISTRY.active is c.alpha
    assert _post(c, {"action": "clear", "sessions": []}).json() == {"focus": [], "mode": "orchestrator",
                                                                      "shown_as": "All sessions"}


def test_the_route_refuses_over_six_and_an_unknown_session(some):
    c = some
    for i in range(3, 6):
        add(c.d, f"e{i}", f"echo{i}")
    r = _post(c, {"action": "set", "sessions": ["a", "b", "c", "x", "e3", "e4", "e5"]})
    assert r.status_code == 400 and "6" in r.json()["detail"]
    r = _post(c, {"action": "add", "sessions": ["nobody"]})
    assert r.status_code == 400 and c.d.REGISTRY.focus == ["a", "b"]
    assert _post(c, {"action": "explode", "sessions": ["a"]}).status_code == 400


def test_the_route_is_on_the_phones_list():
    from pointe.guards import phone_path

    assert phone_path("/voice/focus")


# ---------- what the screens and the brain are told ----------

def test_the_status_carries_the_set(some):
    s = status(some)
    assert s["mode"] == "orchestrator" and s["mode_shown"] == "Some sessions"
    assert s["focus"] == [{"id": "a", "name": "alpha"}, {"id": "b", "name": "beta"}]
    assert {r["name"]: r["in_focus"] for r in s["sessions"]} == {"alpha": True, "beta": True, "gamma": False,
                                                                 "delta": False}


def test_the_brain_is_told_only_the_set(some):
    c = some
    c.gamma.needs = {"need": "a branch name", "unblock": "say main"}
    told = c.d._needs_now()
    assert "some sessions: alpha, beta. You speak only about these" in told
    assert "a branch name" not in told


def test_list_sessions_returns_the_set_and_counts_the_rest(some):
    p = Params()
    asyncio.run(some.d.list_sessions(p))
    assert sorted(s["name"] for s in p.results[0]["sessions"]) == ["alpha", "beta"]
    assert p.results[0]["out_of_focus"] == 2


# ---------- members leaving and joining ----------

def test_a_member_that_leaves_leaves_the_set(some):
    c = some
    c.d.REGISTRY.set_focus(["a", "b", "c"])
    asyncio.run(c.d._drop(c.gamma))
    assert c.d.REGISTRY.focus == ["a", "b"]


def test_from_two_to_one_is_one_session_and_said(some, monkeypatch):
    c = some
    said = []

    async def say_exactly(line, why=""):
        said.append(line)
    monkeypatch.setattr(c.d, "_say_exactly", say_exactly)

    async def run():
        await c.d._drop(c.beta)
        await settle()
    asyncio.run(run())
    assert c.d.REGISTRY.focus == ["a"] and c.d.REGISTRY.mode == "session"
    assert "beta left. In focus: alpha only." in said


def test_a_started_session_joins_the_set_when_there_is_room(some, monkeypatch):
    c = some
    said = []

    async def say_exactly(line, why=""):
        said.append(line)
    monkeypatch.setattr(c.d, "_say_exactly", say_exactly)
    new = add(c.d, "n", "november")
    asyncio.run(c.d._pin_to_joined(new))
    assert c.d.REGISTRY.focus == ["a", "b", "n"]
    assert "november joined the focus. In focus: alpha, beta and november." in said


def test_a_started_session_stays_out_of_a_full_set(some, monkeypatch):
    c = some
    said = []

    async def say_exactly(line, why=""):
        said.append(line)
    monkeypatch.setattr(c.d, "_say_exactly", say_exactly)
    for i in range(3, 7):
        add(c.d, f"e{i}", f"echo{i}")
    c.d.REGISTRY.set_focus(["a", "b", "e3", "e4", "e5", "e6"])
    new = add(c.d, "n", "november")
    asyncio.run(c.d._pin_to_joined(new))
    assert "n" not in c.d.REGISTRY.focus and "november is not in focus: a focus holds 6." in said


# ---------- fleet tiers ----------

def test_every_member_is_in_the_foreground(some):
    tiers = some.d._fleet_tiers()
    assert tiers["a"] == tiers["b"] == some.d.scale.FOCUS


def test_putting_a_quiet_session_in_focus_ends_its_quiet(some):
    c = some
    c.gamma.quiet = True
    r = _post(c, {"action": "add", "sessions": ["gamma"]})
    assert r.status_code == 200 and not c.gamma.quiet
    lines = [x["line"] for x in status(c)["voice_lines"]]
    assert "No longer keeping gamma quiet: you put it in focus." in lines, lines


# ---------- one session is a focus of one ----------

def test_a_tap_on_a_row_replaces_the_set(some):
    c = some
    c.d.state.conn = None  # no call: the click settles at once
    r = client_for(c.d).post("/voice/switch", json={"name": "gamma"})
    assert r.status_code == 200 and c.d.REGISTRY.focus == ["c"] and c.d.REGISTRY.mode == "session"


def test_the_old_mode_toggle_clears_the_set(some):
    c = some
    c.d.state.conn = None
    r = client_for(c.d).post("/voice/mode", json={"mode": "orchestrator"})
    assert r.status_code == 200 and c.d.REGISTRY.focus == []


# ---------- each rule, pinned (a test fails when the rule is taken out) ----------

def test_in_all_sessions_nothing_is_held(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)
    c.d.REGISTRY.mode = "orchestrator"

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" in c.voice.told() and status(c)["held"]["count"] == 0
    assert not c.d._out_of_focus(("gamma",))


def test_news_of_a_session_this_voice_asked_is_said_where_it_waits(some):
    """Not a finished turn (its turn_mine is not spent yet): held nowhere, the delivery's check included."""
    c = some
    text = c.d._about("[gamma is using Bash] pytest -q", "gamma", "news", "using Bash")
    assert c.d._held_out(text)  # nobody asked it: held
    c.gamma.turn_mine = True
    text = c.d._about("[gamma is using Bash] pytest -x", "gamma", "news", "using Bash")
    assert not c.d._held_out(text)


def test_a_watch_that_just_ended_still_tells_its_turn(some, monkeypatch):
    """The watch ends at the turn's end (its outcome is written), and the report of that turn comes a moment later."""
    c = some
    _reports(c.d, monkeypatch)
    monkeypatch.setattr(c.d.HANDOFFS, "outcomes", [{"source": "c", "at": time.time()}])

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    assert "gamma" in c.voice.told() and status(c)["held"]["count"] == 0
    monkeypatch.setattr(c.d.HANDOFFS, "outcomes", [{"source": "c", "at": time.time() - c.d.WATCH_TOLD_SECS - 1}])
    assert not c.d._never_held(c.gamma)


def test_in_one_session_the_urgent_line_moves_no_pin(some, monkeypatch):
    c = some
    c.d.REGISTRY.mode = "session"
    said = _lines(c, monkeypatch)

    async def run():
        await _request(c.d, c.gamma)
        await settle()
        c.gamma.permission_since = time.time() - c.d.harnesses.of(c.gamma).permission_deadline + 30
        await c.d._release_urgent_held()
    asyncio.run(run())
    assert said and c.d.REGISTRY.focus == ["a"] and c.d.REGISTRY.active is c.alpha


def test_a_conversation_with_a_session_out_of_the_set_is_not_where_unaddressed_words_go(some, monkeypatch):
    c = some

    async def nobody(*_a, **_k):
        return None
    monkeypatch.setattr(c.d, "_classify_target", nobody)
    c.d.state.thread = ("c", time.time())  # the last exchange was with gamma, out of the set
    c.d.REGISTRY.active_id = "x"
    c.d.state.last_utterance = "run the tests"
    targets, how = asyncio.run(c.d._route("Run the tests."))
    assert targets == [] and how == "focus"


def test_in_all_sessions_no_row_is_marked_in_focus(some):
    c = some
    c.d.REGISTRY.mode = "orchestrator"
    s = status(c)
    assert s["focus"] == [] and s["mode_shown"] == "All sessions"
    assert not any(r["in_focus"] for r in s["sessions"])


def test_on_connect_a_members_request_is_said_and_an_outsiders_held(some, monkeypatch):
    c = some
    monkeypatch.setattr(c.d, "_add_worker", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(c.d, "_night_watchers", lambda s: asyncio.sleep(0))
    c.beta.permission_id, c.beta.permission_text = "p7", "[permission request] Bash: run the tests\npytest -q"
    c.gamma.permission_id, c.gamma.permission_text = "p8", "[permission request] Bash: deploy\nmake deploy"
    conn = c.conn
    c.d.state.conn = None

    async def run():
        await c.d._on_connect(conn)
        await settle()
    asyncio.run(run())
    assert "beta" in c.voice.told() and "gamma" not in c.voice.told()
    assert status(c)["held"]["approvals"] == 1


def test_a_ready_briefing_is_held_in_some_sessions(some, monkeypatch):
    c = some
    c.d.PREFS.update({"briefings.speak_on_connect": True})
    alert = {"id": "briefing:y", "kind": "briefing", "text": "Your 08:00 briefing is ready.", "at": time.time()}
    monkeypatch.setattr(c.d, "_briefing_alert", lambda: alert)

    async def run():
        await c.d._offer_briefing(c.conn)
        await settle()
    asyncio.run(run())
    assert "briefing" not in c.voice.spoken().lower() and status(c)["held"]["items"][-1]["kind"] == "briefing"


def test_the_call_opens_on_the_sets_waits_only(some):
    from pointe import quiet_open

    c = some
    c.gamma.open_questions = ["Publish the changelog now?"]
    assert c.d.opening_note() == quiet_open.QUIET  # gamma's question is out of the set: held, as its news is
    c.beta.open_questions = ["Merge now?"]
    assert c.d.opening_note() != quiet_open.QUIET


def test_ending_a_set_by_the_old_toggle_closes_every_open_yes_window(some):
    c = some
    c.d.state.conn = None
    c.beta.permission_id, c.beta.permission_delivered_at = "p1", time.time()
    assert client_for(c.d).post("/voice/mode", json={"mode": "orchestrator"}).status_code == 200
    assert c.beta.permission_delivered_at == float("inf")


# ---------- review findings ----------

def test_putting_a_session_with_a_held_request_in_focus_puts_the_request_to_the_user(some):
    c = some

    async def run():
        await _request(c.d, c.gamma)
        await settle()
        assert status(c)["held"]["approvals"] == 1
        await c.d._apply_focus(["a", "b", "c"])
        await settle()
    asyncio.run(run())
    assert status(c)["held"]["approvals"] == 0 and c.d.REGISTRY.active is c.gamma  # nothing else waits: it is asked


def test_an_active_session_out_of_the_set_does_not_have_its_request_read(some):
    c = some
    c.d.REGISTRY.set_active("c")
    c.d.REGISTRY.set_focus(["a", "b"])

    async def run():
        await _request(c.d, c.gamma)
        await settle()
    asyncio.run(run())
    assert "pytest" not in c.voice.told() and c.chimes == [False] and status(c)["held"]["approvals"] == 1


def test_a_request_from_a_session_out_of_the_set_is_held_even_if_this_voice_sent_it_work(some):
    """As in One session: the request waits on its card with one chime; only its answer is said."""
    c = some
    c.gamma.turn_mine = True

    async def run():
        await _request(c.d, c.gamma)
        await settle()
    asyncio.run(run())
    assert c.d.REGISTRY.active is c.alpha and status(c)["held"]["approvals"] == 1 and c.chimes == [False]


def test_the_brains_pick_out_of_the_set_needs_the_users_words_for_it(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "run the gamma tests")
    c.d.state.brain_target = "gamma"
    p = Params(message="Run the gamma tests.", session="gamma")
    asyncio.run(c.d.send_to_claude_code(p))
    assert sent == [] and "gamma" in p.results[0].get("error", ""), p.results


def test_a_yes_to_is_that_for_the_session_outside_sends_it_there(some, monkeypatch):
    c = some
    sent = record_dispatch(c.d, monkeypatch)
    open_gates(c.d, monkeypatch, "run the gamma tests")
    first = Params(message="Run the gamma tests.")
    asyncio.run(c.d.send_to_claude_code(first))
    assert first.results[0].get("ask") == "Is that for gamma, outside your focus?" and sent == []
    open_gates(c.d, monkeypatch, "yes")
    asyncio.run(c.d.send_to_claude_code(Params(message="Run the gamma tests.")))
    assert sent == [("gamma", "Run the gamma tests.")]


def test_a_said_anyway_mark_does_not_carry_over_to_later_news(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)
    c.gamma.turn_mine = True

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
    asyncio.run(run())
    later = c.d._about("[gamma is using Bash] make deploy", "gamma", "news", "using Bash")
    assert c.d._held_out(later)


def test_speech_about_a_member_and_an_outsider_is_held_unless_the_outsider_is_never_held(some):
    c = some
    c.alpha.turn_mine = True
    text = c.d._about("[alpha and gamma disagree about the schema]", ("alpha", "gamma"), "conflict", "disagree")
    assert c.d._held_out(text)
    c.gamma.turn_mine = True
    text = c.d._about("[alpha and gamma disagree about the API]", ("alpha", "gamma"), "conflict", "disagree")
    assert not c.d._held_out(text)


# ---------- gaps a mutation found ----------

def test_two_becoming_one_closes_every_open_yes_window(some):
    c = some
    c.alpha.permission_id, c.alpha.permission_delivered_at = "p1", time.time()
    c.d.REGISTRY.remove("b")
    assert c.d.REGISTRY.focus == ["a"] and c.alpha.permission_delivered_at == float("inf")


def test_a_saved_set_larger_than_six_loads_as_six(tmp_path, monkeypatch):
    from pointe.sessions import Registry, Session

    monkeypatch.setattr(Session, "alive", lambda self: True)
    path = tmp_path / "sessions.json"
    ids = [f"s{i}" for i in range(8)]
    path.write_text(json.dumps({"active": "s0", "mode": "orchestrator", "focus": ids, "recent": [],
                                "sessions": [{"id": i, "name": f"n{i}", "cwd": "/w", "harness": "opencode"} for i in ids]}))
    r = Registry()
    r.load(path)
    assert r.focus == ids[:6]


def test_the_next_request_read_after_an_answer_is_one_of_the_set(some, monkeypatch):
    c = some
    asked = []

    async def ask(session):
        asked.append(session.name)
    monkeypatch.setattr(c.d, "_ask_permission", ask)
    monkeypatch.setattr(c.d, "NEXT_REQUEST_AFTER_SECS", 0.0)
    c.gamma.permission_id, c.gamma.permission_since = "pg", time.time() - 5
    c.beta.permission_id, c.beta.permission_since = "pb", time.time()

    async def run():
        c.d._read_next_waiting(c.alpha)
        await asyncio.sleep(0.05)
    asyncio.run(run())
    assert asked == ["beta"]


def test_a_session_put_in_focus_gets_its_held_news_back_and_a_briefing_stops(some, monkeypatch):
    c = some
    stopped = []
    monkeypatch.setattr(c.d, "_stop_briefing", lambda: stopped.append(True))
    c.d.HELD.add("gamma", "report", "gamma finished", "[gamma] done")
    asyncio.run(c.d._apply_focus(["a", "b", "c"]))
    assert status(c)["held"]["count"] == 0 and stopped


def test_a_short_answer_of_a_session_out_of_the_set_is_not_said_unless_this_voice_asked(some):
    c = some
    c.d.state.unconfirmed["c"] = ["How many tests are there?"]
    text = f"[gamma {c.d.FINISHED_MARK} {c.d.FINAL_MARK}There are 12."
    assert c.d._quick_answer(c.gamma, text) is None
    assert c.d._quick_answer(c.gamma, text, mine=True) is not None


def test_the_nudge_and_the_greeting_cover_the_set_only(some, monkeypatch):
    c = some
    c.gamma.needs = {"need": "a branch name", "unblock": "say main"}
    c.gamma.idle_since = time.time() - 600
    pools = []
    monkeypatch.setattr(c.d, "pick_nudge", lambda sessions, *a: pools.append(sorted(s.name for s in sessions)) or None)
    assert all(s.name in ("alpha", "beta") for s in c.d._in_view())
    monkeypatch.setattr(c.d, "_brief_of", lambda s: None)
    greeting = c.d.fixed_greeting() or ""
    assert "gamma" not in greeting and "delta" not in greeting
    opening = " ".join(str(m.get("content", "")) for m in c.d._sessions_opening())
    assert "gamma" not in opening and "some sessions: alpha, beta" in opening


def test_the_same_report_again_with_nobody_asking_is_held(some, monkeypatch):
    c = some
    _reports(c.d, monkeypatch)
    c.gamma.turn_mine = True

    async def run():
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)
        await settle()
        before = status(c)["held"]["count"]
        await c.d.feed(c.gamma, finished(c.d, "gamma"), True)  # word for word the same, and nobody asked this time
        await settle()
        return before
    before = asyncio.run(run())
    assert before == 0 and status(c)["held"]["count"] == 1


def test_on_connect_an_active_session_out_of_the_set_has_its_request_held(some, monkeypatch):
    c = some
    monkeypatch.setattr(c.d, "_add_worker", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(c.d, "_night_watchers", lambda s: asyncio.sleep(0))
    c.d.REGISTRY.active_id = "c"
    c.gamma.permission_id, c.gamma.permission_text = "p8", "[permission request] Bash: deploy\nmake deploy"
    conn = c.conn
    c.d.state.conn = None

    async def run():
        await c.d._on_connect(conn)
        await settle()
    asyncio.run(run())
    assert "make deploy" not in c.voice.told() and status(c)["held"]["approvals"] == 1


def test_a_mark_from_an_earlier_report_does_not_outlive_its_words_built_again(some):
    """The same words built again for a report nobody asked are held where they wait."""
    c = some
    text = c.d._told_anyway(c.d._about("[gamma finished its turn] All 12 tests pass.", "gamma", "report", "All pass."), True)
    assert not c.d._held_out(text)
    again = c.d._about("[gamma finished its turn] All 12 tests pass.", "gamma", "report", "All pass.")
    assert c.d._held_out(again)


# ---------- review round 2 ----------

def test_the_active_session_is_always_one_of_the_set(some):
    c = some
    c.d.REGISTRY.mode = "orchestrator"
    c.d.REGISTRY.set_active("c")
    c.d.REGISTRY.set_active("b")
    c.d.REGISTRY.set_active("x")  # delta active, then a set without it
    c.d.REGISTRY.set_focus(["a", "b"])
    assert c.d.REGISTRY.active is c.beta  # the one of the set used last
    c.d.REGISTRY.set_focus(["a", "b", "x"])
    c.d.REGISTRY.set_active("a")
    asyncio.run(c.d._drop(c.alpha))
    assert c.d.REGISTRY.active_id in ("b", "x")


def test_a_saved_set_loads_with_its_active_session_in_it(tmp_path, monkeypatch):
    from pointe.sessions import Registry, Session

    monkeypatch.setattr(Session, "alive", lambda self: True)
    path = tmp_path / "sessions.json"
    path.write_text(json.dumps({"active": "z", "mode": "orchestrator", "focus": ["a", "b"], "recent": [],
                                "sessions": [{"id": i, "name": f"n{i}", "cwd": "/w", "harness": "opencode"}
                                             for i in ("a", "b", "z")]}))
    r = Registry()
    r.load(path)
    assert r.active_id == "a"


def test_a_request_the_new_set_leaves_out_waits_held_without_a_chime(some):
    c = some
    c.d.REGISTRY.mode = "orchestrator"

    async def run():
        await _request(c.d, c.gamma)  # read out in all sessions
        await settle()
        await c.d._apply_focus(["a", "b"])
        await settle()
    asyncio.run(run())
    assert status(c)["held"]["approvals"] == 1 and c.chimes == []


def test_a_session_put_in_focus_has_its_held_news_told(some):
    c = some
    c.d.HELD.add("gamma", "report", "gamma: the migration ran", "[gamma] the migration ran")
    asyncio.run(c.d._apply_focus(["a", "b", "c"]))
    told = c.voice.told()
    assert "the migration ran" in told and "put these sessions in focus" in told


def test_in_one_session_a_request_of_another_session_this_voice_sent_work_to_is_held(some):
    c = some
    c.d.REGISTRY.mode = "session"
    c.gamma.turn_mine = True

    async def run():
        await _request(c.d, c.gamma)
        await settle()
    asyncio.run(run())
    assert status(c)["held"]["approvals"] == 1 and "gamma is waiting" not in c.voice.told()


def test_a_change_of_the_set_reads_the_active_sessions_request_again(some, monkeypatch):
    c = some
    asked = []

    async def ask(session):
        asked.append(session.name)
    monkeypatch.setattr(c.d, "_ask_permission", ask)
    c.alpha.permission_id, c.alpha.permission_delivered_at = "pa", time.time()
    asyncio.run(c.d._apply_focus(["a", "b", "c"]))
    assert c.alpha.permission_delivered_at == float("inf") and asked == ["alpha"]


def test_approve_a_shift_sessions_push_with_a_set_chosen_puts_it_in_the_set(some, monkeypatch):
    c = some
    monkeypatch.setattr(c.d, "_night_release", lambda heard: c.gamma)
    monkeypatch.setattr(c.d, "_night_words", lambda heard: asyncio.sleep(0, result=False))
    ears = c.d.SonioxEars()

    async def push(frame, *a):
        pass
    ears.push_frame = push
    asyncio.run(ears._take("approve gamma's push"))
    assert c.d.REGISTRY.focus == ["a", "b", "c"] and c.d.REGISTRY.active is c.gamma


def test_when_the_active_member_leaves_the_next_active_is_of_the_set(some):
    """A read-out makes a member active without touching the recent list (_announce_permission), so the last used
    can be a session out of the set: never the one that takes over."""
    c = some
    c.d.REGISTRY.mode = "orchestrator"
    c.d.REGISTRY.set_active("c")
    c.d.REGISTRY.set_focus(["a", "b", "x"])  # gamma active, out of it: the set's own takes over, gamma is the last used
    c.d.REGISTRY.active_id = "a"  # a request of alpha's was read out
    c.d.REGISTRY.remove("a")
    assert c.d.REGISTRY.active_id in ("b", "x")
