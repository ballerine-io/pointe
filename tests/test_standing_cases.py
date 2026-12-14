"""Memory in the brain: each case is one scenario, and each was red before its fix.
B1 a step started ahead of its turn after a note-only line left; B2 the brain's stand-in vendor without the OK; B3 the
reader's stand-in without the OK; S1 lines that come back arrive framed; S2 a trimmed note; S3 every reader field that
flows on; S6 a send that repeats a memory line; and pause/resume blanking nothing that did not change. Synthetic lines,
no model is called."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from pointe import memory
from pointe import standing
from pointe import vendors
from test_orchestrator import add, d  # noqa: F401
from test_standing_brain import GONE, KEPT, Anthropic, Prefs, line_id, rig, system_text, turn  # noqa: F401

LATER = "short answers in the morning"


def note_only(rig, empty: bool = False):
    """A first turn builds the block; a line kept after it is in the history as one note only. `empty`: the call began
    with no line, so the block had no memory part either."""
    if empty:
        rig.store.forget(line_id(rig.store, GONE))
        rig.store.forget(line_id(rig.store, KEPT))
    turn(rig)
    added = rig.store.add(LATER, how="ptt")
    turn(rig)
    # With lines in the block it is a note only; a call that began empty frames it in the block (S1)
    assert (LATER in system_text(rig.client.sent[-1])) is empty
    return added.line.id


REMOVALS = {
    "forget": lambda r, lid: r.store.forget(lid),
    "pause": lambda r, lid: r.store.pause(),
    "meeting": lambda r, lid: r.gate.update(meeting=True),
    "vendor OK withdrawn": lambda r, lid: r.gate.update(vendor_ok=False),
}


@pytest.mark.parametrize("empty", [False, True], ids=["block had lines", "call began empty"])
@pytest.mark.parametrize("event", list(REMOVALS))
def test_b1_no_step_starts_ahead_of_a_turn_after_a_note_only_line_left(rig, event, empty):
    lid = note_only(rig, empty)
    REMOVALS[event](rig, lid)
    asked = len(rig.client.sent)

    async def ahead():
        rig.brain.foresee("what is next")
        await asyncio.sleep(0)
        return rig.brain._foreseen

    assert asyncio.run(ahead()) is None
    assert len(rig.client.sent) == asked, "no request left ahead of the turn"
    after = turn(rig)
    assert LATER not in json.dumps(after, ensure_ascii=False)


class Quota(Exception):
    pass


def stand_in_rig(rig, monkeypatch, ok: bool):
    """Anthropic answers 429; Gemini stands in. Every request is kept with the vendor that got it."""
    got = []

    async def step(choice, system, messages, tools, heard=None):
        got.append((choice, system if isinstance(system, str) else "\n".join(system), messages))
        if choice.startswith("anthropic"):
            raise Quota("429 rate_limit_error")
        return vendors.Step(calls=[{"id": f"c{len(got)}", "name": "speak", "args": {"text": "Okay."}}], vendor="gemini")

    monkeypatch.setattr(vendors, "step", step)
    monkeypatch.setattr(vendors, "_out_of_quota", lambda e: isinstance(e, Quota))
    monkeypatch.setattr(vendors, "_stand_in", lambda choice: "gemini:gemini-3.8-flash")
    monkeypatch.setattr(vendors, "_EXHAUSTED", {})
    rig.brain.fallback = None
    rig.gate["vendor_ok"] = True  # the brain's own vendor (Anthropic) needs no OK
    rig.brain.may_send_memory = lambda choice: standing.allowed(choice, rig.store)
    if ok:
        rig.store.allow_vendor("gemini", where="page")
    return got


@pytest.mark.parametrize("ok", [False, True])
def test_b2_the_brains_stand_in_gets_block_2_and_notes_only_with_its_vendors_ok(rig, monkeypatch, ok):
    got = stand_in_rig(rig, monkeypatch, ok)
    asyncio.run(rig.brain.turn("what now"))
    rig.store.add(LATER, how="ptt")
    asyncio.run(rig.brain.turn("and now"))
    gemini = [(system, messages) for choice, system, messages in got if choice.startswith("gemini")]
    assert gemini and any(c.startswith("anthropic") for c, _s, _m in got)
    for i, (system, messages) in enumerate(gemini):
        sent = system + json.dumps(messages, ensure_ascii=False, default=str)
        for words in (GONE, KEPT) + ((LATER,) if i == len(gemini) - 1 else ()):  # LATER: kept before the last turn
            assert (words in sent) is ok, (words, ok)
        assert "Quillfeather" in system, "the rare lines are not memory: they go either way"


def test_b3_the_readers_stand_in_judges_without_focus_unless_its_vendor_has_the_ok(d, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "mem").mkdir()
    store = memory.Memory(tmp_path / "mem", prefs=Prefs)
    monkeypatch.setattr(d, "MEMORY", store)
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:a", reader="anthropic:r", checker="anthropic:c",
                                                     ears="soniox", mouth="elevenlabs:m"))
    store.add("the billing migration", "focus", how="voiceprint", scope="today")
    session = add(d, "s1", "docs")
    prompts = {}

    async def answer(vendor, model, prompt, system, *rest):
        if vendor == "anthropic":
            raise Quota("429 rate_limit_error")
        prompts[vendor] = prompt
        return json.dumps({"say": "Docs finished.", "line": "Docs finished.", "status": "done"})

    monkeypatch.setattr(vendors, "_TEXT", {v: (lambda m, *a, v=v: answer(v, m, *a)) for v in ("anthropic", "gemini")})
    monkeypatch.setattr(vendors, "_out_of_quota", lambda e: isinstance(e, Quota))
    monkeypatch.setattr(vendors, "_stand_in", lambda choice: "gemini:g")
    monkeypatch.setattr(vendors, "_EXHAUSTED", {})
    asyncio.run(d._digest_turn(session, "Its final message:\nDocs are rebuilt and the link check passes."))
    assert standing.READER_FRAME not in prompts["gemini"] and "billing migration" not in prompts["gemini"]
    store.allow_vendor("gemini", where="page")
    vendors._EXHAUSTED.clear()
    asyncio.run(d._digest_turn(session, "Its final message:\nDocs are rebuilt and the link check passes."))
    assert standing.READER_FRAME in prompts["gemini"]


RETURNS = {
    "resume": (lambda r: r.store.pause(), lambda r: r.store.resume()),
    "meeting end": (lambda r: r.gate.update(meeting=True), lambda r: r.gate.update(meeting=False)),
    "OK given mid-call": (lambda r: r.gate.update(vendor_ok=False), lambda r: r.gate.update(vendor_ok=True)),
}


@pytest.mark.parametrize("event", list(RETURNS))
def test_s1_lines_that_come_back_are_framed_in_the_block_not_notes(rig, event):
    away, back = RETURNS[event]
    away(rig)
    first = turn(rig)
    assert GONE not in json.dumps(first, ensure_ascii=False)
    back(rig)
    after = turn(rig)
    assert standing.FRAME in system_text(after) and GONE in system_text(after) and KEPT in system_text(after)
    assert not [m for m in after["messages"] if standing.is_note(str(m["content"]))], "no unframed note"


def test_s1_a_call_that_began_empty_frames_its_first_line(rig):
    rig.store.forget(line_id(rig.store, GONE))
    rig.store.forget(line_id(rig.store, KEPT))
    turn(rig)
    rig.store.add(LATER, how="ptt")
    after = turn(rig)
    assert standing.FRAME in system_text(after) and LATER in system_text(after)


def test_s2_a_note_the_trim_dropped_is_sent_again_in_the_block(rig):
    note_only(rig)
    rig.brain.messages = [m for m in rig.brain.messages if not standing.is_note(str(m.get("content", "")))]  # as _trim does
    after = turn(rig)
    assert LATER in system_text(after), "the line is in the request again"


def test_a_rebuild_blanks_only_the_notes_of_lines_that_left(rig):
    note_only(rig)
    rig.store.forget(line_id(rig.store, GONE))  # a line of the block leaves; the noted line stays as it was
    after = turn(rig)
    users = [m["content"] for m in after["messages"] if m["role"] == "user"]
    assert standing.CHANGED not in users, "no CHANGED row for a line that did not change"
    assert LATER in system_text(after) and GONE not in json.dumps(after, ensure_ascii=False)


FIELDS = {"typed_approval_needed": "merge the billing migration branch", "need": "the billing migration first", "unblock": "say go to finish the billing migration",
          "questions": ["Should the billing migration go first?"], "deadlines": ["before the billing migration ends"],
          "verdict": "fine for the billing migration", "limits": ["not tested against the billing migration"]}


def test_s3_no_reader_field_that_flows_on_carries_a_focus_line(d, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "mem").mkdir()
    store = memory.Memory(tmp_path / "mem", prefs=Prefs)
    monkeypatch.setattr(d, "MEMORY", store)
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:a", reader="anthropic:r", checker="anthropic:c",
                                                     ears="soniox", mouth="elevenlabs:m"))
    store.add("the billing migration", "focus", how="voiceprint", scope="today")
    session = add(d, "s1", "docs")

    async def reader(system, prompt, thinking=None):
        return {"say": "Docs finished.", "line": "Docs finished.", "status": "done", **FIELDS}

    monkeypatch.setattr(d, "_read_model", reader)
    report = asyncio.run(d._digest_turn(session, "Its final message:\nDocs are rebuilt and the link check passes."))
    flowed = json.dumps({k: report.get(k) for k in FIELDS}, ensure_ascii=False)
    assert "billing" not in flowed, flowed
    assert report.get("say") == "Docs finished.", "a clean field stays"


def test_no_code_checks_a_sends_text_for_memory_lines(d):  # noqa: F811
    """By design, a word check on a send refused ordinary sends ("Continue with
    billing." under a billing focus) and let paraphrase, inflection and Hebrew through. The frame alone carries the
    rule (memory is never a reason to send a session anything); SECURITY.md says no code checks it."""
    import inspect

    assert not hasattr(d, "_memory_send_refusal")
    for fn in (d._send_now, d._send, d.send_to_claude_code, d.ask_about_session):
        assert "standing" not in inspect.getsource(fn) and "MEMORY" not in inspect.getsource(fn), fn.__name__
    assert "brain.may_send_memory = " in inspect.getsource(d.make_brain), "the brain's per-request gate is wired"


def test_the_brain_sends_no_line_until_its_maker_says_which_vendors_may_have_them():
    """Review nit: Brain.may_send_memory denies by default; only make_brain wires standing.allowed."""
    from pointe.brain import Brain

    async def speak(_text):
        pass

    assert Brain("anthropic:a", "i", [], lambda: "", speak).may_send_memory("anthropic:a") is False


def test_the_reader_prompt_reaches_vendors_text_as_a_prompt_for_any_model(d, tmp_path, monkeypatch):  # noqa: F811
    """Review nit: a plain str would go to a stand-in unchanged; every report prompt is a vendors.Prompt, the retry too."""
    (tmp_path / "mem").mkdir()
    monkeypatch.setattr(d, "MEMORY", memory.Memory(tmp_path / "mem", prefs=Prefs))
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:a", reader="anthropic:r", checker="anthropic:c",
                                                     ears="soniox", mouth="elevenlabs:m"))
    session = add(d, "s1", "docs")
    seen = []

    async def text(choice, prompt, system=None, **kw):
        seen.append(type(prompt))
        # the first answer claims what the message does not say, so the report is asked again
        return json.dumps({"say": "Docs are live on production." if len(seen) == 1 else "Docs finished.", "status": "done"})

    monkeypatch.setattr(vendors, "text", text)
    asyncio.run(d._digest_turn(session, "Its final message:\nDocs are rebuilt and the link check passes."))
    assert len(seen) == 2 and seen == [vendors.Prompt, vendors.Prompt]
