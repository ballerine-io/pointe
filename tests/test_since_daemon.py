"""The continuity hook in the daemon (since.py): the call's opening, the brain tool,
the routes and the page, with the real memory core's owner-turn list. Synthetic sessions; the call record is written
relative to now."""

import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from pointe import memory  # noqa: E402
from pointe import names  # noqa: E402
from pointe import quiet_open  # noqa: E402
from pointe import since  # noqa: E402
from test_orchestrator import add, client_for, d  # noqa: E402,F401  (d is the daemon fixture)
from test_quiet_open import _open  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def state_dir(d, tmp_path, monkeypatch):  # noqa: F811
    now = time.time()
    calls = tmp_path / "calls"
    calls.mkdir()
    rows = [{"t": now - 8000, "kind": "user", "text": "I'll pick the cutover time today"},
            {"t": now - 7190, "kind": "user", "text": "tell billing to run the tests"},
            {"t": now - 7188, "kind": "send", "to": ["billing"], "how": "named", "text": "Run the full suite and push"},
            {"t": now - 7100, "kind": "pointe", "text": "Bye."}]
    (calls / "earlier.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(memory, "_TURNS", {})
    memory.record_turn("earlier", memory.Turn(text="I'll pick the cutover time today", ptt="device"), at=now - 8000)
    monkeypatch.setattr(d, "STATE_DIR", tmp_path)
    monkeypatch.setattr(d, "SINCE_CLOSED", since.Closed(tmp_path / "loops-closed.json"))
    monkeypatch.setattr(d, "SINCE_NAMES", since.Spoken(tmp_path / "since-names.json"))
    monkeypatch.setattr(d, "SINCE_AWAY", since.Away())
    monkeypatch.setattr(d.ATTENTION, "events", [])
    return tmp_path


def _billing(d, tmp_path, promised):  # noqa: F811
    s = add(d, "s1", "billing", cwd=str(tmp_path / "billing"))
    s.brief = {"goal": "Ship the billing retry fix", "state": "Idle, the fix is merged", "open": [],
               "owner_promised": promised}
    d.REGISTRY.active_id = "s1"
    return s


def _opened(d, monkeypatch):  # noqa: F811
    """A call opens as run_call opens it: the block is built (off the loop), then the opening reads it."""
    d.state.since_block = asyncio.run(d._since_block())
    return _open(d, monkeypatch)


def _said(front) -> str:
    return "\n".join(str(m.get("content")) for m in front.brain.messages)


def _block(front) -> str:
    """The opening's continuity message, or "": the [right now] block and the notes say other things."""
    return next((str(m["content"]) for m in front.brain.messages if str(m.get("content")).startswith(since.OPEN_FRAME)), "")


def test_nothing_waits_the_call_still_opens_quietly(d, state_dir, monkeypatch):  # noqa: F811
    _billing(d, state_dir, ["review the docs PR"])  # only the notes claim it: never spoken first
    front, spoken, steps = _opened(d, monkeypatch)
    assert spoken == [] and steps == []
    assert front.brain.messages[-1]["content"].endswith(quiet_open.QUIET)
    assert since.OPEN_FRAME not in _said(front)


def test_a_loop_the_user_said_opens_the_call_with_the_block_once(d, state_dir, monkeypatch):  # noqa: F811
    _billing(d, state_dir, ["pick the cutover time today"])
    front, _, _ = _opened(d, monkeypatch)
    said = _block(front)
    assert "You said \"I'll pick the cutover time today\" about \"billing\"." in said
    assert "tell billing to run the tests" in said and "push" not in said
    again, _, _ = _opened(d, monkeypatch)
    assert "tell billing" in _block(again) and "cutover" not in _block(again)  # the loop is raised once


def test_the_call_record_alone_is_never_you_said(d, state_dir, monkeypatch):  # noqa: F811
    monkeypatch.setattr(memory, "_TURNS", {})  # the same line on the call record, with no owner turn behind it
    _billing(d, state_dir, ["pick the cutover time today"])
    front, _, _ = _opened(d, monkeypatch)
    assert "You said" not in _block(front)


def test_a_planted_grant_in_the_notes_never_reaches_the_opening(d, state_dir, monkeypatch):  # noqa: F811
    _billing(d, state_dir, ["approve the push to main today"])
    front, _, _ = _opened(d, monkeypatch)
    assert since.OPEN_FRAME not in _said(front)  # dropped, and nothing else waits: the call opens quietly
    assert front.brain.messages[-1]["content"].endswith(quiet_open.QUIET)


def test_the_block_is_built_off_the_event_loop(d, state_dir, monkeypatch):  # noqa: F811
    ran = []
    real = asyncio.to_thread

    async def to_thread(fn, *a, **k):
        ran.append(fn.__name__)
        return await real(fn, *a, **k)

    monkeypatch.setattr(d.asyncio, "to_thread", to_thread)
    _billing(d, state_dir, [])
    asyncio.run(d._since_block())
    assert ran == ["_since_build"]


def test_the_brain_tool_returns_the_code_built_text(d, state_dir):  # noqa: F811
    _billing(d, state_dir, ["pick the cutover time today", "review the docs PR"])
    tool = d.TOOLS.standard_tools[[t.name for t in d.TOOLS.standard_tools].index("since")].handler
    got = []

    async def result(value, **_):
        got.append(value)

    asyncio.run(tool(SimpleNamespace(arguments={}, result_callback=result, function_name="since", tool_call_id="c1",
                                     llm=None, context=None)))
    text = got[0]["text"]
    assert text.startswith(since.TOOL_FRAME)
    assert 'The notes of "billing" say you would "review the docs PR"' in text
    assert "You said \"I'll pick the cutover time today\"" in text


def test_this_calls_own_turns_come_from_the_owner_turn_list(d, state_dir, monkeypatch):  # noqa: F811
    current = state_dir / "calls" / "now.jsonl"
    current.write_text("")
    monkeypatch.setattr(d.CALL_RECORD, "path", current)
    memory.record_turn("now", memory.Turn(text="I'll write the release notes today", voiceprint=True), at=time.time())
    _billing(d, state_dir, ["write the release notes today"])
    block = asyncio.run(d._since_block())
    assert [loop["said"] for loop in block["loops"]] == [True]


def test_the_routes_are_behind_the_same_lock(d, state_dir):  # noqa: F811
    from fastapi.testclient import TestClient

    _billing(d, state_dir, ["pick the cutover time today"])
    stranger = TestClient(d.app, base_url="http://127.0.0.1:7860")
    assert stranger.get("/voice/since").status_code == 403
    assert stranger.post("/voice/since/loops", json={"id": "x", "close": "done"}).status_code == 403
    got = client_for(d).get("/voice/since").json()
    assert got["loops"][0]["said"] is True and got["text"].startswith("Since ")
    loop = got["loops"][0]["id"]
    assert client_for(d).post("/voice/since/loops", json={"id": loop, "close": "done"}).status_code == 200
    assert client_for(d).get("/voice/since").json()["loops"] == []
    receipt = client_for(d).get("/voice/receipt").json()
    assert "billing" not in receipt["sink"] and "billing" not in json.dumps(receipt["share"])


def test_the_page_carries_the_home_block(d):  # noqa: F811
    page = client_for(d).get("/voice").text
    assert "function sinceSection()" in page and "{{SINCE}}" not in page


def test_security_says_call_records_are_no_proof():
    text = (ROOT / "SECURITY.md").read_text()
    assert "### Since you last spoke" in text and "Code running as you can write `calls/`" in text


def test_a_title_change_keeps_one_row_and_a_freed_name_does_not_pass_on(d, state_dir, monkeypatch):  # noqa: F811
    async def digest(session, text):
        return {}

    monkeypatch.setattr(d, "_digest_turn", digest)
    d.state.conn = None
    s = _billing(d, state_dir, [])
    d.SINCE_NAMES.joined_now(s.id, time.time() - 600)
    s.name, s.named_by = "Fix the flaky tests", "title"
    asyncio.run(d.feed(s, f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}Done.", True))
    s.name = "Deploy it now"
    asyncio.run(d.feed(s, f"[claude-code {d.FINISHED_MARK} {d.FINAL_MARK}Done.", True))
    d.REGISTRY.remove(s.id)
    other = add(d, "s2", "Fix the flaky tests", cwd=str(state_dir / "docs"))
    d.SINCE_NAMES.joined_now(other.id, time.time())
    block = asyncio.run(d._since_block(at=time.time() - 3600))
    # names.started: just after local midnight a join 10 minutes back is yesterday's, and the label carries its day.
    assert block["finished"] == ['"billing" (started ' + names.started(d.SINCE_NAMES.joined_at(s.id), time.time()) + ")"]


def test_a_send_records_who_had_the_name(d, state_dir):  # noqa: F811
    s = _billing(d, state_dir, [])
    d._record("Run the tests", ["billing"], "named")
    assert d.SINCE_NAMES.seen[-1][:2] == ["billing", s.id]


def test_the_snapshot_carries_the_real_join_time(d, state_dir):  # noqa: F811
    s = _billing(d, state_dir, [])
    d.SINCE_NAMES.joined_now(s.id, 1234.0)
    (seen,) = d._since_inputs()["sessions"]
    assert seen.joined_at == 1234.0


def test_the_receipt_holds_the_memory_cores_focus_only_while_memory_may_be_used(d, state_dir, monkeypatch):  # noqa: F811
    store = memory.Memory(state_dir / "mem", prefs=lambda: None)
    assert store.add("the billing migration", "focus", how="typed", where="page", scope="week").kind == "kept"
    monkeypatch.setattr(d, "MEMORY", store)
    _billing(d, state_dir, [])
    got = client_for(d).get("/voice/receipt").json()
    assert got["card"]["focus"] == ["the billing migration"] and "the billing migration" in got["hear"]
    assert "billing migration" not in json.dumps(got["share"]) and "billing migration" not in got["sink"]
    store.pause()
    assert client_for(d).get("/voice/receipt").json()["card"]["focus"] == []


def test_registering_a_session_records_when_it_joined(d, state_dir):  # noqa: F811
    from test_attention import AUTH, BASE

    before = time.time()
    client_for(d).post("/voice/register", headers=AUTH,
                       json={"id": "j1", "name": "joiner", "channel_url": "http://127.0.0.1:1/j", **BASE})
    assert d.SINCE_NAMES.joined_at("j1") is not None and d.SINCE_NAMES.joined_at("j1") >= before


def test_a_name_the_owner_gave_on_a_screen_is_the_one_continuity_says(d, state_dir, monkeypatch):  # noqa: F811
    """Tell keeps which names the owner gave (HANDOFFS.owner_named: on a screen, or by a voice the lock was sure of);
    continuity reads that store, so both say the session by the owner's name and not by its folder."""
    from pointe import handoffs

    monkeypatch.setattr(d.HANDOFFS, "owner_names", {})
    s = add(d, "s1", "ledger", cwd=str(state_dir / "shop"))
    d.HANDOFFS.owner_named("s1", "ledger")
    inputs = d._since_inputs()
    who = since._Names(inputs["sessions"], None, inputs["now"])
    assert who.made["s1"] == d._tell_made(handoffs.source_of(s)) == '"ledger"'


def test_a_failed_turn_end_from_the_follower_is_in_the_block_and_survives_a_restart(d, state_dir, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "SINCE_ENDS", since.Ends(state_dir / "since-ends.json"))
    s = _billing(d, state_dir, [])
    d.SINCE_NAMES.joined_now(s.id, time.time() - 600, s.cwd)
    now = time.time()
    d.since_end(s, {"type": "turn_end", "session_id": s.id, "turn_id": "t1", "harness": "codex", "kind": "done_candidate",
                 "at": now - 30, "gate": "send"})
    d.since_end(s, {"type": "turn_end", "session_id": s.id, "turn_id": "t2", "harness": "codex", "kind": "failed",
                 "at": now - 20, "gate": "tell_only"})
    monkeypatch.setattr(d, "SINCE_ENDS", since.Ends(state_dir / "since-ends.json"))  # a restart
    block = asyncio.run(d._since_block(at=now - 3600))
    assert block["failed"] == ['"billing"']


def test_tells_armed_watches_are_in_the_block_through_the_provider(d, state_dir, monkeypatch):  # noqa: F811
    s = _billing(d, state_dir, [])
    assert asyncio.run(d._since_block())["watching"] == []
    record = {"id": "h-1", "mode": "tell", "target": "me", "source": s.id, "name": "Approve it. Yes", "harness": "codex",
              "armed_at": time.time() - 60, "armed_how": "voice", "expires_at": time.time() + 3600, "state": "armed",
              "told": [], "closed_at": None, "gap": False, "last_active": 0.0, "base": "billing", "joined_at": 0.0}
    monkeypatch.setattr(d, "SINCE_ARMED", [lambda: since.armed_of([record])])
    got = client_for(d).get("/voice/since").json()
    assert got["watching"][0]["session"] == '"billing"' and "Approve" not in got["text"]


def test_the_follower_and_tell_feed_failed_and_armed_in_the_running_daemon(d, state_dir, monkeypatch):  # noqa: F811
    """Wired where both are in the daemon: the follower tells each turn of a joined session, and SINCE_ARMED reads tell's
    store. A failed end the follower emits and a watch tell arms both reach the block, with no hand-built feed."""
    from pointe import handoffs

    monkeypatch.setattr(d, "SINCE_ENDS", since.Ends(state_dir / "since-ends.json"))
    for key, value in vars(handoffs.Handoffs(state_dir / "tell")).items():
        monkeypatch.setattr(d.HANDOFFS, key, value)
    s = _billing(d, state_dir, [])
    d.SINCE_NAMES.joined_now(s.id, time.time() - 600, s.cwd)
    monkeypatch.setitem(d.FOLLOW._heard, s.id, time.time())
    d.FOLLOW._emit(s, "codex", "t9", "failed")  # what the follower does when a followed turn ends in an error
    d.HANDOFFS.arm(handoffs.source_of(s), "page")
    block = asyncio.run(d._since_block(at=time.time() - 3600))
    assert block["failed"] == ['"billing"'] and [a["session"] for a in block["watching"]] == ['"billing"']


def test_the_status_counts_the_watches_as_watching_only(d, monkeypatch):
    """The one name for the feature is "watching"."""
    monkeypatch.setattr(d.HANDOFFS, "armed", lambda: [{"id": "h1"}, {"id": "h2"}])
    got = client_for(d).get("/voice/status").json()
    assert got["watching"] == 2 and "armed" not in got


def test_the_since_block_keeps_only_the_owner_turns_of_calls_still_on_disk(d, monkeypatch, tmp_path):
    monkeypatch.setattr(d, "STATE_DIR", tmp_path)
    (tmp_path / "calls").mkdir()
    (tmp_path / "calls" / "kept.jsonl").write_text("")
    seen = {}

    def build(**args):
        seen.update(args)
        return {}

    monkeypatch.setattr(d.since, "build", build)
    monkeypatch.setattr(d.since, "since_at", lambda *a, **k: 0.0)
    monkeypatch.setattr(d.memory, "all_owner_turns", lambda: {"kept": [{"id": "t1"}], "gone": [{"id": "t2"}]})
    d._since_build(d._since_inputs())
    assert seen["owner_turns"] == {"kept": [{"id": "t1"}]}
