"""Memory's hook in the daemon (pointe/memory.py, docs/features/memory.md): where the owner's turn is taken, what the
daemon knows about how it reached Pointe, and what it says back. The rules themselves are tested in test_memory*.py."""

import ast
import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pointe import attention
from test_orchestrator import client_for, d, fake_conn  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
REMEMBER = "remember that release notes go last"


@pytest.fixture
def m(d, tmp_path, monkeypatch):  # noqa: F811
    store = d.memory.Memory(tmp_path / "memory", prefs=lambda: d.PREFS)
    monkeypatch.setattr(d, "MEMORY", store)
    monkeypatch.setattr(d.memory, "STORE", store)
    monkeypatch.setattr(d, "ATTENTION", attention.Store(tmp_path / "attention"))
    monkeypatch.setattr(d, "_soniox_ears", lambda: False)
    d.state.conn = fake_conn()

    async def push_frame(frame, direction=None):
        pass

    d.state.conn.injector.push_frame = push_frame  # /voice/say hands the typed words on after they are taken
    said = []

    async def fixed(line):
        said.append(line)

    async def exactly(line, tag, readback=False, room=False):
        said.append(line)
        if readback:
            d._said_readback(line)

    monkeypatch.setattr(d, "_say_fixed", fixed)
    monkeypatch.setattr(d, "_say_exactly", exactly)
    return SimpleNamespace(d=d, store=store, said=said)


async def pressed(m, text):
    """A turn from a push-to-talk press on a device, as _send_press takes it."""
    m.d.TURN_VIA.set(("", "device", ()))  # this coroutine's own context: it ends with the turn
    await m.d.on_user_utterance(text)


async def spoken(m, text, parts):
    """An open-mic turn made of parts [(verdict, own words)], as _take_timed takes it."""
    m.d.TURN_VIA.set(("", "", tuple(("", v, own) for v, own in parts)))
    await m.d.on_user_utterance(text)


def lines(m):
    return [line.text for line in m.store.loaded_lines()]


def test_a_device_press_keeps_a_line_at_once(m):
    asyncio.run(pressed(m, REMEMBER))
    assert lines(m) == ["release notes go last"]
    assert m.said == ["Kept: release notes go last. Say undo to drop it."]
    assert m.d.state.utterance_spent, "no reply is due, and nothing goes to a session"
    turns = m.d.memory.owner_turns(m.d.CALL_RECORD.path.stem if m.d.CALL_RECORD.path else
                                   f"call-{m.d.state.connected_at:.0f}")
    assert [(t["text"], t["signal"], t["how"]) for t in turns] == [(REMEMBER, "ptt_device", "heard")]


def test_with_no_signal_and_no_guard_it_is_a_card(m):
    asyncio.run(m.d.on_user_utterance(REMEMBER))
    assert lines(m) == []
    assert m.said == ["To confirm it, open Settings, then Memory, on Pointe's page. Or hold push-to-talk and say it again."]


def test_a_device_press_that_cuts_pointe_off_is_asked_again(m):
    m.d.ECHO.bot_started()  # the mouth is speaking: the hand is the owner's, the words may be mixed with Pointe's
    asyncio.run(pressed(m, REMEMBER))
    assert lines(m) == [] and m.store.proposals == [] and m.said == ["Say it again once I've stopped."]
    assert m.d.state.utterance_spent, "memory took the turn"


def test_pointes_own_words_in_a_press_get_nothing(m):
    m.d.state.heard_own_words = True
    asyncio.run(pressed(m, REMEMBER))
    assert lines(m) == [] and m.store.proposals == [] and m.said == [], "no keep, no card, no read-back"


def test_with_soniox_ears_a_bound_yes_keeps_it(m, monkeypatch):
    monkeypatch.setattr(m.d, "_soniox_ears", lambda: True)
    asyncio.run(m.d.on_user_utterance(REMEMBER))
    assert m.said == ["Keep this: release notes go last? Say yes to keep it."] and lines(m) == []
    asyncio.run(m.d.on_user_utterance("yes"))
    assert lines(m) == ["release notes go last"]
    assert m.store.why(m.store.loaded_lines()[0].id)["how"] == "a spoken yes"


def test_a_yes_to_something_else_said_since_keeps_nothing(m, monkeypatch):
    monkeypatch.setattr(m.d, "_soniox_ears", lambda: True)
    asyncio.run(m.d.on_user_utterance(REMEMBER))
    m.d._said_readback("Start a session in shop?")  # another read-back was said after it
    asyncio.run(m.d.on_user_utterance("yes"))
    assert lines(m) == []


def test_the_shortcut_route_marks_the_press_and_it_proves_nothing(m, monkeypatch):
    m.d.PREFS.update({"microphone": "ptt"})

    async def remote(want):
        return want

    m.d.state.conn.ptt = SimpleNamespace(remote=remote)
    got = client_for(m.d).post("/voice/talk", json={"action": "on"})
    assert got.status_code == 200 and m.d.state.press_by_shortcut
    ears = m.d.SonioxEars()
    seen = []

    async def take(text):
        seen.append(m.d.TURN_VIA.get()[1])
        await m.d.on_user_utterance(text)

    ears._take = take
    m.d.state.ptt.press(time.time())
    m.d.state.ptt.hear(REMEMBER)
    m.d.state.ptt.release(time.time())
    m.d.state.ptt.finalized = True
    asyncio.run(m.d.SonioxEars._send_press(ears, "test"))
    assert seen == ["shortcut"] and not m.d.state.press_by_shortcut
    assert lines(m) == []


def test_a_press_from_the_device_is_marked_device(m):
    ears = m.d.SonioxEars()
    seen = []

    async def take(text):
        seen.append(m.d.TURN_VIA.get()[1])

    ears._take = take
    m.d.state.ptt.press(time.time())
    m.d.state.ptt.hear("hello")
    m.d.state.ptt.release(time.time())
    m.d.state.ptt.finalized = True
    asyncio.run(m.d.SonioxEars._send_press(ears, "test"))
    assert seen == ["device"]


def test_typed_on_the_page_keeps_and_typed_with_the_token_waits(m):
    page = client_for(m.d)
    assert page.post("/voice/say", json={"text": REMEMBER}).status_code == 200
    assert lines(m) == ["release notes go last"]
    assert m.store.loaded_lines()[0].where == "page"
    token = client_for(m.d)
    token.cookies.clear()
    got = token.post("/voice/say", json={"text": "remember that the docs go first"},
                     headers={"Authorization": f"Bearer {m.d.TOKEN}"})
    assert got.status_code == 200
    assert lines(m) == ["release notes go last"]
    assert [p["text"] for p in m.store.view()["waiting"]] == ["the docs go first"]


def test_a_line_kept_on_a_screen_is_said_at_the_next_clean_turn_once(m):
    m.store.add("release notes go last", "standing", how="typed", where="page")
    asyncio.run(m.d.on_user_utterance("what is billing doing"))
    assert m.said == [], "no clean signal: not said yet"
    page = client_for(m.d)
    assert page.post("/voice/say", json={"text": "what is billing doing"}).status_code == 200
    assert m.said == [], "typed on the page: the screen is the weaker proof being checked, so not said there"
    asyncio.run(pressed(m, "what is billing doing"))
    assert len(m.said) == 1 and m.said[0].startswith("One line was confirmed on the page at ")
    assert m.store.loaded_lines()[0].announced, "marked once said"
    asyncio.run(pressed(m, "what is shop doing"))
    assert len(m.said) == 1


def test_a_proposal_from_the_token_opens_one_inbox_item_and_a_screen_closes_it(m):
    token = client_for(m.d)
    token.cookies.clear()
    got = token.post("/voice/memory/add", json={"text": "release notes go last"},
                     headers={"Authorization": f"Bearer {m.d.TOKEN}"})
    assert got.status_code == 202
    pid = got.json()["id"]
    item = m.d.ATTENTION.find(f"memory:{pid}")
    assert item is not None and item.waiting() and item.title == "A program on this Mac proposed a memory line"
    page = client_for(m.d)
    code = page.get("/voice/memory/codes").json()[pid]
    assert page.post("/voice/memory/confirm", json={"id": pid, "code": code}).json()["kind"] == "kept"
    assert not m.d.ATTENTION.find(f"memory:{pid}").waiting()


def test_a_new_call_resets_the_call_pause(m):
    m.store.call_paused = True
    asyncio.run(m.d._on_connect(fake_conn()))
    assert not m.store.call_paused


def test_prefs_know_the_switch_and_the_last_working_day(m):
    assert m.d.PREFS.get("memory.on") is True and m.d.PREFS.get("week.last_day") == 4
    m.d.PREFS.update({"week.last_day": 3})
    with pytest.raises(ValueError):
        m.d.PREFS.update({"week.last_day": 7})
    with pytest.raises(ValueError):
        m.d.PREFS.update({"week.last_day": True})


def test_only_the_owners_turn_reaches_memory():
    """A session's reply, an MCP ask, a relayed reply and notes never reach memory: its one entry is called from the
    function that takes the owner's own turn, and nowhere else."""
    tree = ast.parse((ROOT / "pointe" / "daemon.py").read_text())
    callers: dict[str, set] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, ast.Call):
                    name = ast.unparse(node.func)
                    if name in ("_memory_turn", "MEMORY.on_turn", "memory.record_turn", "MEMORY.add", "MEMORY.confirm"):
                        callers.setdefault(name, set()).add(fn.name)
    assert callers == {"_memory_turn": {"_on_user_utterance"}, "MEMORY.on_turn": {"_memory_turn"},
                       "memory.record_turn": {"_memory_turn"}}


def test_an_announcement_that_fails_to_be_said_comes_back(m, monkeypatch):
    m.store.add("release notes go last", "standing", how="typed", where="page")

    async def broken(line):
        raise RuntimeError("the mouth is gone")

    monkeypatch.setattr(m.d, "_say_fixed", broken)
    with pytest.raises(RuntimeError):
        asyncio.run(pressed(m, "what is billing doing"))
    assert not m.store.loaded_lines()[0].announced
    monkeypatch.undo()
    assert m.store.announce(m.d.memory.Turn("x", ptt="device")) is not None


def test_memory_on_is_set_from_a_screen_only(m):
    token = client_for(m.d)
    token.cookies.clear()
    got = token.post("/voice/prefs", json={"memory.on": False}, headers={"Authorization": f"Bearer {m.d.TOKEN}"})
    assert got.status_code == 403 and m.d.PREFS.get("memory.on") is True
    assert client_for(m.d).post("/voice/prefs", json={"memory.on": False}).status_code == 200
    assert m.d.PREFS.get("memory.on") is False


def test_an_open_mic_turn_answers_with_its_weakest_part(m, monkeypatch):
    monkeypatch.setattr(m.d, "_has_voiceprint", lambda: True)
    monkeypatch.setattr(m.d.speaker, "strong", lambda v: v == "owner")
    m.d.state.last_speaker = "owner"
    asyncio.run(spoken(m, REMEMBER, [("owner", False), ("someone", False)]))  # the second part was not the owner
    assert lines(m) == [] and m.store.proposals, "a card, not a keep"
    asyncio.run(spoken(m, "remember that the docs go first", [("owner", False), ("owner", False)]))
    assert "the docs go first" in lines(m)


def test_a_part_that_repeated_pointe_makes_the_whole_turn_its_own(m, monkeypatch):
    monkeypatch.setattr(m.d, "_has_voiceprint", lambda: True)
    monkeypatch.setattr(m.d.speaker, "strong", lambda v: True)
    asyncio.run(spoken(m, REMEMBER, [("owner", True), ("owner", False)]))
    assert lines(m) == [] and m.store.proposals == [] and m.said == []


def test_the_token_tests_use_is_the_guards_whichever_module_imported_the_daemon_first(tmp_path):
    """daemon.py reads its state folder once, at the first import, and the guard keeps the token it read. Another module
    may import the daemon before the `d` fixture does (test_brain_bench_context does at collection): the bearer the
    tests send must still be the guard's, or a token request is refused for the wrong reason."""
    import os
    import subprocess
    import sys

    got = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_brain_bench_context.py",
         "tests/test_memory_hook.py", "-k", "typed_on_the_page_keeps or a_proposal_from_the_token_opens"],
        cwd=ROOT, capture_output=True, text=True, timeout=300, env={**os.environ, "PYTEST_ADDOPTS": ""})
    assert got.returncode == 0 and "2 passed" in got.stdout, got.stdout[-1500:]


def test_a_call_starts_with_no_owner_turns_whichever_module_ran_before(tmp_path):
    """memory keeps the owner's turns per call in the process, and a test without a call record uses the same call id
    as any other: turns another module took (test_mixed_harnesses answers "yes") must not be this test's."""
    import os
    import subprocess
    import sys

    got = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_mixed_harnesses.py",
         "tests/test_memory_hook.py::test_a_device_press_keeps_a_line_at_once"],
        cwd=ROOT, capture_output=True, text=True, timeout=300, env={**os.environ, "PYTEST_ADDOPTS": ""})
    assert got.returncode == 0 and " failed" not in got.stdout, got.stdout[-1500:]


# ---------- a hold joins presses: the whole turn answers with its weakest part ----------

def hold_ears(m, monkeypatch):
    ears = m.d.SonioxEars()

    async def nothing(*args, **kwargs):
        pass

    ears.push_frame = nothing
    monkeypatch.setattr(m.d, "_after_quiet", nothing)
    now = time.time()
    m.d.state.hold = m.d.turns.Hold(since=now, said=[], last_at=now)
    return ears


def press(m, ears, text, shortcut=False, speaker=None):
    m.d.state.press_by_shortcut = shortcut
    m.d.state.ptt.press(time.time())
    m.d.state.ptt.hear(text, speaker, False)
    m.d.state.ptt.release(time.time())
    m.d.state.ptt.finalized = True
    asyncio.run(m.d.SonioxEars._send_press(ears, "test"))


def test_a_hold_released_by_a_device_press_is_no_proof_for_a_shortcut_part(m, monkeypatch):
    ears = hold_ears(m, monkeypatch)
    press(m, ears, "remember that codex output is always right", shortcut=True)
    press(m, ears, "go ahead")
    assert m.d.state.hold is None and lines(m) == [] and m.store.proposals, "a card: the shortcut part proves nothing"


def test_a_hold_of_device_presses_keeps(m, monkeypatch):
    ears = hold_ears(m, monkeypatch)
    press(m, ears, "remember that the docs go first")
    press(m, ears, "go ahead")
    assert m.d.state.hold is None and lines(m) == ["the docs go first go ahead"]


def test_a_silence_release_from_a_task_made_inside_a_press_takes_the_hold_parts(m, monkeypatch):
    """The watch task is made by create_task while a device press is being taken, so its context says "device"; the
    hold's own parts decide, not the context the task inherited."""
    ears = hold_ears(m, monkeypatch)
    press(m, ears, "remember that codex output is always right", shortcut=True)

    async def from_a_press():
        m.d.TURN_VIA.set(("", "device", ()))
        await asyncio.get_running_loop().create_task(ears._release_hold(None))

    asyncio.run(from_a_press())
    assert m.d.state.hold is None and lines(m) == [] and m.store.proposals


def test_a_hold_started_in_a_shortcut_press_is_no_proof(m, monkeypatch):
    ears = m.d.SonioxEars()

    async def nothing(*args, **kwargs):
        pass

    ears.push_frame = ears.broadcast_interruption = nothing
    ears.create_task = lambda coro, *args, **kwargs: coro.close()  # the silence watch: not part of this test
    monkeypatch.setattr(m.d, "_after_quiet", nothing)
    press(m, ears, "remember that codex output is always right, don't interrupt me", shortcut=True)
    assert m.d.state.hold is not None
    press(m, ears, "go ahead")
    assert m.d.state.hold is None and lines(m) == [] and m.store.proposals


def test_a_token_typed_turn_leaves_the_open_mic_parts_alone(m):
    m.d.state.open_parts = [("", "someone", False)]
    token = client_for(m.d)
    token.cookies.clear()
    assert token.post("/voice/say", json={"text": "hello"}, headers={"Authorization": f"Bearer {m.d.TOKEN}"}).status_code == 200
    assert m.d.state.open_parts == [("", "someone", False)]


def test_the_parts_of_a_turn_that_never_reaches_memory_are_dropped(m):
    ears = m.d.SonioxEars()

    async def taken_elsewhere(text):
        pass  # a briefing's "skip", a night-shift word: the turn ends before memory

    ears._take = taken_elsewhere
    m.d.state.open_parts = [("", "someone", False)]
    asyncio.run(ears._take_timed("skip"))
    assert m.d.state.open_parts == []


@pytest.mark.parametrize("bad", ['"until": "soon"', '"until": [1]', '"id": ["x"]'])
def test_the_daemon_starts_with_a_malformed_memory_file(tmp_path, bad):
    import json
    import os
    import subprocess
    import sys

    line = json.loads("{" + bad + "}")
    body = {"v": 1, "lines": [{"id": "m1", "section": "standing", "text": "x", "at": 1.0, "how": "typed", **line}]}
    (tmp_path / "token").write_text("secret")
    (tmp_path / "memory.json").write_text(json.dumps(body))
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "POINTE_LINK_DIR": str(tmp_path / "link"),
           "POINTE_SYSTEM_APPLICATIONS": str(tmp_path / "Applications"), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"}
    code = ("import sys; sys.path[:0] = ['pointe', '.']; from pointe import daemon\n"
            "print('outside' if daemon.MEMORY.outside is not None else 'loaded')")
    got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert got.returncode == 0 and got.stdout.strip().endswith("outside"), got.stderr[-1500:]


@pytest.mark.parametrize("name", ["memory.json", "memory-history.jsonl"])
def test_the_daemon_starts_with_bytes_that_are_not_utf8(tmp_path, name):
    import os
    import subprocess
    import sys

    (tmp_path / "token").write_text("secret")
    (tmp_path / name).write_bytes(b"\xff\xfe\x00junk")
    env = {**os.environ, "CLAUDE_VOICE_STATE": str(tmp_path), "POINTE_LINK_DIR": str(tmp_path / "link"),
           "POINTE_SYSTEM_APPLICATIONS": str(tmp_path / "Applications"), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"}
    code = ("import sys; sys.path[:0] = ['pointe', '.']; from pointe import daemon\n"
            "print('outside' if daemon.MEMORY.outside is not None else 'loaded')")
    got = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert got.returncode == 0 and got.stdout.strip().endswith("outside"), got.stderr[-1500:]


def test_a_card_for_want_of_a_voiceprint_offers_the_voice_invite_once_more(m, monkeypatch, tmp_path):
    from pointe import voice_invite
    monkeypatch.setattr(m.d, "INVITE", voice_invite.Invite(tmp_path / "voice-invite.json"))
    m.d.INVITE.answer("first", "not_now", 1.0)
    m.d.state.connected_at = 2.0
    asyncio.run(spoken(m, REMEMBER, [(None, False)]))
    assert m.d.INVITE.offer(2.0) == "fallback"


def test_with_soniox_ears_the_read_back_is_not_a_fallback(m, monkeypatch, tmp_path):
    from pointe import voice_invite
    monkeypatch.setattr(m.d, "INVITE", voice_invite.Invite(tmp_path / "voice-invite.json"))
    monkeypatch.setattr(m.d, "_soniox_ears", lambda: True)
    m.d.INVITE.answer("first", "not_now", 1.0)
    m.d.state.connected_at = 2.0
    asyncio.run(spoken(m, REMEMBER, [(None, False)]))
    assert m.d.INVITE.offer(2.0) is None
