"""Memory in the brain (standing.py, brain.py, vendors.py, daemon.py): block 2 on the request the vendor layer builds.
After each of forget, edit, pause, a guest, a meeting and a withdrawn vendor OK the next request's system text holds none
of the removed lines; an add changes neither block and is one appended note; the memory part stays in its budget; no
[right now] message holds a memory line or a dictionary term; a free-tier setup with no OK sends no line; the checker
and the session notes get nothing. Synthetic lines and names; no model is called."""

import ast
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from pointe import memory
from pointe import standing
from pointe import vendors
from pointe.brain import Brain
from test_orchestrator import d  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
GONE = "failures first, then the rest"
KEPT = "release notes go last"


class Prefs:
    def __init__(self):
        self.values = {"memory.on": True, "week.last_day": 4}

    def get(self, key):
        return self.values[key]


class Anthropic:
    """The Anthropic client as vendors._anthropic_step calls it: every request kept, one spoken reply each."""

    def __init__(self):
        self.sent = []

    async def create(self, **request):
        self.sent.append(json.loads(json.dumps(request, default=str)))
        block = SimpleNamespace(type="tool_use", id=f"c{len(self.sent)}", name="speak", input={"text": "Okay."})
        return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=10, cache_read_input_tokens=0,
                                                                      cache_creation_input_tokens=0, output_tokens=3))


class OpenAI:
    def __init__(self):
        self.sent = []

    async def create(self, **request):
        self.sent.append(request)
        out = SimpleNamespace(type="function_call", call_id=f"c{len(self.sent)}", name="speak", arguments='{"text": "Okay."}',
                              model_dump=lambda **_k: {"type": "function_call"})
        return SimpleNamespace(output=[out], output_text="", usage=SimpleNamespace(input_tokens=10, output_tokens=3))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    client = Anthropic()
    monkeypatch.setattr(vendors, "_anthropic", lambda: SimpleNamespace(messages=client))
    (tmp_path / "state").mkdir()
    store = memory.Memory(tmp_path / "state", prefs=Prefs)
    for text in (KEPT, GONE):
        assert store.add(text, how="voiceprint").kind == "kept"
    gate = {"meeting": False, "guest": False, "vendor_ok": True}
    rare = ["[names the user uses, spell them this way in anything you send] Quillfeather"]

    async def speak(_text):
        pass

    brain = Brain("anthropic:claude-sonnet-5-5", "block one: the instructions", [], lambda: "[right now] x", speak,
                  may_stay_silent=lambda: False)
    brain.standing = lambda: (standing.for_brain(store, **gate), tuple(rare))
    brain.may_send_memory = lambda choice: True  # as make_brain sets it for a vendor with no OK to give
    return SimpleNamespace(client=client, store=store, gate=gate, brain=brain, rare=rare)


def system_text(request: dict) -> str:
    return "\n".join(block["text"] for block in request["system"])


def turn(rig, words="what now"):
    asyncio.run(rig.brain.turn(words))
    return rig.client.sent[-1]


def line_id(store, text):
    return next(line.id for line in store.lines if line.text == text)


EVENTS = {
    "forget": lambda r: r.store.forget(line_id(r.store, GONE)),
    "edit": lambda r: r.store.edit(line_id(r.store, GONE), "failures last", where="page"),
    "pause": lambda r: r.store.pause(),
    "guest": lambda r: r.gate.update(guest=True),
    "meeting": lambda r: r.gate.update(meeting=True),
    "vendor OK withdrawn": lambda r: r.gate.update(vendor_ok=False),
}


@pytest.mark.parametrize("event", list(EVENTS))
def test_after_each_removal_the_next_request_holds_none_of_the_removed_lines(rig, event):
    first = turn(rig)
    assert GONE in system_text(first) and KEPT in system_text(first)
    EVENTS[event](rig)
    after = turn(rig)
    sent = json.dumps(after, ensure_ascii=False)
    assert GONE not in sent, "not in the system text, and not anywhere else in the request"
    assert after["system"][0]["text"] == "block one: the instructions", "block 1 stays as it was: its cache holds"
    assert rig.rare[0] in system_text(after)
    if event in ("forget", "edit"):
        assert KEPT in system_text(after)
    else:
        assert KEPT not in sent and standing.FRAME not in sent


def test_a_line_added_mid_call_is_one_note_and_leaves_the_blocks_alone_until_it_is_forgotten(rig):
    first = turn(rig)
    added = rig.store.add("short answers in the morning", how="ptt")
    second = turn(rig)
    assert second["system"] == first["system"], "an add changes neither system block"
    notes = [m["content"] for m in second["messages"] if m["role"] == "user" and "short answers" in str(m["content"])]
    assert notes == ['[memory: kept "short answers in the morning"]']
    third = turn(rig)
    assert sum("short answers" in str(m["content"]) for m in third["messages"]) == 1, "said once"
    rig.store.forget(added.line.id)
    fourth = turn(rig)
    assert "short answers" not in json.dumps(fourth, ensure_ascii=False), "the note is blanked in the history too"
    assert standing.CHANGED in [m["content"] for m in fourth["messages"] if m["role"] == "user"]


def test_both_blocks_carry_a_cache_point_and_turn_two_sends_them_byte_for_byte(rig):
    first, second = turn(rig), turn(rig, "and the next")
    assert [b.get("cache_control") for b in first["system"]] == [{"type": "ephemeral"}] * 2
    assert first["system"] == second["system"], "nothing changed: the cached prefix is the same bytes"
    assert first["cache_control"] == {"type": "ephemeral"}
    # Whether Anthropic reports both blocks as read from cache on turn two needs a live request: not run here.


def test_other_vendors_get_one_system_text_and_the_same_rebuild(rig, monkeypatch):
    client = OpenAI()
    monkeypatch.setattr(vendors, "_openai", lambda: SimpleNamespace(responses=client))
    rig.brain.choice = "openai:gpt-6-sol"
    asyncio.run(rig.brain.turn("what now"))
    assert GONE in client.sent[-1]["instructions"] and client.sent[-1]["instructions"].startswith("block one")
    rig.store.forget(line_id(rig.store, GONE))
    asyncio.run(rig.brain.turn("and now"))
    assert GONE not in json.dumps(client.sent[-1], default=str)


def test_a_step_started_ahead_is_not_started_across_a_memory_change(rig):
    turn(rig)
    rig.store.forget(line_id(rig.store, GONE))

    async def ahead():
        rig.brain.foresee("what is next")
        return rig.brain._foreseen

    assert asyncio.run(ahead()) is None, "the turn's own step carries the rebuild"


# ---------- the daemon's side ----------

def test_the_daemons_block_2_holds_memory_and_the_rare_lines_and_right_now_holds_neither(d, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "mem").mkdir()
    store = memory.Memory(tmp_path / "mem", prefs=Prefs)
    monkeypatch.setattr(d, "MEMORY", store)
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:claude-sonnet-5-5", reader="anthropic:claude-sonnet-5-5",
                                                     checker="gemini:c", ears="soniox", mouth="elevenlabs:m"))
    store.add(GONE, how="voiceprint")
    d.DICTIONARY.add("Quillfeather")
    d.PREFS.update({"replies.length": "thorough"})
    lines, rare = d._standing_now()
    block = standing.build(lines, rare).text
    assert GONE in block and "Quillfeather" in block and "[reply length: thorough]" in block
    context = d._brain_context()
    assert GONE not in context and "Quillfeather" not in context and "[reply length" not in context
    d.state.meeting = object()
    try:
        assert d._standing_now()[0] == [], "a meeting: no line"
    finally:
        d.state.meeting = None


def test_a_free_tier_setup_with_no_ok_sends_no_line(d, tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "mem").mkdir()
    store = memory.Memory(tmp_path / "mem", prefs=Prefs)
    monkeypatch.setattr(d, "MEMORY", store)
    store.add(GONE, how="voiceprint")  # the fixture's setup is all Gemini
    assert d._standing_now()[0] == []
    store.allow_vendor("gemini", where="page")
    assert [line.text for line in d._standing_now()[0]] == [GONE]


def test_a_report_that_says_a_focus_line_falls_back_to_the_excerpt(d, tmp_path, monkeypatch):  # noqa: F811
    from test_orchestrator import add

    (tmp_path / "mem").mkdir()
    store = memory.Memory(tmp_path / "mem", prefs=Prefs)
    monkeypatch.setattr(d, "MEMORY", store)
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:a", reader="anthropic:r", checker="gemini:c",
                                                     ears="soniox", mouth="elevenlabs:m"))
    store.add("the billing migration", "focus", how="voiceprint", scope="today")
    session = add(d, "s1", "docs")
    prompts = []

    async def reader(system, prompt, thinking=None):
        prompts.append(prompt)
        return {"say": "Docs finished, which matters for the billing migration.", "line": "Docs finished.", "status": "done"}

    monkeypatch.setattr(d, "_read_model", reader)
    report = asyncio.run(d._digest_turn(session, "Its final message:\nDocs are rebuilt and the link check passes."))
    assert "say" not in report and "line" not in report
    assert standing.READER_FRAME in prompts[0] and "the billing migration" in prompts[0]


CHECKERS = ("_hedged_check", "_classify_target", "_settle_questions", "_rank", "_infer_name", "_translate",
            "_polish_later", "_is_current_request")


def test_the_checker_and_the_notes_reader_are_given_nothing_from_memory():
    tree = ast.parse((ROOT / "pointe" / "daemon.py").read_text())
    found = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in CHECKERS}
    assert set(found) == set(CHECKERS)
    for name, fn in found.items():
        used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
        assert not used & {"standing", "MEMORY", "memory", "_standing_now", "reader_block"}, name
    brief = ast.parse((ROOT / "pointe" / "brief.py").read_text())
    assert not [n for n in ast.walk(brief) if isinstance(n, (ast.Import, ast.ImportFrom))
                and {a.name for a in n.names} & {"standing", "memory"}], "the notes are written with no memory"
