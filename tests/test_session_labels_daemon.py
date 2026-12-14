"""Session labels on the wire and in speech: each status row has `label` and `spoken_label`; a voice line, a talk turn
and a history entry about one session carry `session_id` and `session_label`; the label is heard as the session's
name; Pointe says it only when the session changes from the previous spoken line."""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import add, client_for, d, fake_conn  # noqa: E402,F401
from test_session_scope import Voice  # noqa: E402

TITLE = "Unified API reports endpoints v2 hardening"


@pytest.fixture
def two(d, monkeypatch):
    monkeypatch.setattr(d, "_refresh_brief", lambda s: asyncio.sleep(0))
    monkeypatch.setattr(d, "_night_report", lambda s, r: asyncio.sleep(0))
    hard = add(d, "h", TITLE, named_by="title")
    shop = add(d, "s", "shop", named_by="user")
    d.REGISTRY.set_active("s")
    d.state.conversation.clear()
    d.HISTORY._turns.clear()
    d.SAID.other()
    yield d, hard, shop


def rows(d) -> dict:
    return {r["id"]: r for r in client_for(d).get("/voice/status").json()["sessions"]}


def test_each_row_has_its_label_and_spoken_label(two):
    d, hard, shop = two
    r = rows(d)
    assert (r["h"]["label"], r["h"]["spoken_label"]) == ("unified api hardening", "hardening")
    assert (r["s"]["label"], r["s"]["spoken_label"]) == ("shop", "shop")


def test_the_old_row_keys_are_unchanged(two):
    d, *_ = two
    row = rows(d)["h"]
    assert row["name"] == TITLE and isinstance(row["working"], bool) and isinstance(row["waiting"], bool)


def test_a_label_once_given_stays_when_the_title_changes(two):
    d, hard, _ = two
    rows(d)
    d.REGISTRY.rename("h", "Payments rollout checklist")
    assert rows(d)["h"]["label"] == "unified api hardening"


def test_a_name_the_user_gives_replaces_the_label(two):
    d, hard, _ = two
    rows(d)
    d.REGISTRY.rename("h", "api work")
    hard.named_by = "user"
    r = rows(d)["h"]
    assert (r["label"], r["spoken_label"]) == ("api work", "api work")


def test_the_label_is_heard_as_the_sessions_name(two):
    d, hard, _ = two
    rows(d)
    d.REGISTRY.rename("h", "Payments rollout checklist")  # the title moved on; the label it was given stays
    from pointe.sessions import name_groups

    sessions = list(d.REGISTRY.sessions.values())
    assert [[s.id for s in g] for g in name_groups("tell unified hardening to stop", sessions)] == [["h"]]
    assert name_groups("tell hardening to stop", sessions) == []  # one word of a title, or of its label, is no name


def test_a_voice_line_about_one_session_carries_its_label(two):
    d, hard, _ = two
    d.LINES.add(d.voice_lines.QUIET, d.voice_lines.quiet([hard.name], True), **d._about_one(hard))
    line = client_for(d).get("/voice/status").json()["voice_lines"][-1]
    assert line["session_id"] == "h" and line["session_label"] == "unified api hardening"


def test_a_turn_about_one_session_carries_its_label_and_one_about_none_does_not(two):
    d, *_ = two
    d._remember("user", "what is shop doing")
    d._remember("assistant", "Shop is idle.")
    d.state.call_break = True
    d._remember("user", "good morning")
    talk = client_for(d).get("/voice/status").json()["talk"]
    assert talk[0]["session_id"] == "s" and talk[0]["session_label"] == "shop"
    assert "session_label" not in talk[-1]


def test_a_history_entry_carries_its_label(two):
    d, *_ = two
    d._remember("user", "what is the unified api hardening session doing")
    out = client_for(d).get("/voice/history", params={"sessions": "h"}).json()["entries"]
    assert out and out[-1]["session_label"] == "unified api hardening" and out[-1]["session_id"] == "h"


# ---------- speech: the spoken label, only when the session changes ----------

def _call(d):
    conn = fake_conn()
    voice = Voice(d)
    conn.injector = voice.injector
    d.state.conn, d.state.front = conn, None
    return voice


def _update(d, name, text):
    return d.arbiter.Speech(d._about(f"[{name} finished its turn, not the active session] Say one short line:\n{text}",
                                     name, "report", text), "report")


def test_a_report_starts_with_the_spoken_label_and_the_next_about_it_does_not(two):
    d, hard, shop = two
    voice = _call(d)
    try:
        async def deliver(name, text, reply):
            voice.injector._asked_at = voice.injector._offered_at = 0.0  # the reply before was said: the floor is free
            await voice.injector.inject(_update(d, name, text), True)
            await voice.injector._deliver_if_free()
            if reply:
                d.state.call_break = True
                d._remember("assistant", reply)

        async def run():
            await deliver(TITLE, "All endpoints pass.", "Hardening: all endpoints pass.")
            await deliver(TITLE, "The load test passed too.", "The load test passed too.")
            await deliver("shop", "Checkout is green.", "")
        asyncio.run(run())
    finally:
        d.state.conn = None
    told = [f.text for f in voice.frames if isinstance(f, d.InputTextRawFrame) and "finished its turn" in f.text]
    first, second, third = told
    assert 'Start with "hardening"' in first
    assert "without its name" in second and "Start with" not in second
    assert 'Start with "shop"' in third


def test_one_session_on_the_call_has_no_label_rule(d, monkeypatch):
    s = add(d, "h", TITLE, named_by="title")
    d.REGISTRY.set_active("h")
    voice = _call(d)
    try:
        asyncio.run(voice.injector.inject(_update(d, TITLE, "All endpoints pass."), True))
    finally:
        d.state.conn = None
    assert "Start with" not in voice.spoken() and "without its name" not in voice.spoken()


def test_a_short_report_said_as_it_came_names_the_session_only_when_it_changed(two):
    """The line is queued with the name; when it is said, Pointe drops the name if its last line was about that session."""
    from types import SimpleNamespace

    d, hard, shop = two
    spoken = []

    async def speak(line):
        spoken.append(line)
    front = SimpleNamespace(brain=SimpleNamespace(add_news=lambda t: None, messages=[], _spoke=lambda t: None), _speak=speak)
    d.state.conn, d.state.front = fake_conn(), front
    try:
        d.state.unconfirmed["h"] = ["run the endpoint tests"]
        d.state.last_utterance = "run the endpoint tests"
        text = d._about(f"[x {d.FINISHED_MARK} Say this as it is:\nAll 12 endpoint tests pass.", hard.name, "report", "x")
        line = d._quick_report(hard, f"[x {d.FINISHED_MARK} {d.FINAL_MARK}All 12 endpoint tests pass.")
        injector = d.FeedInjector()
        d.SAID.about("s")
        asyncio.run(injector._say_verbatim(text, line))
        d.SAID.about("h")
        asyncio.run(injector._say_verbatim(text, line))
    finally:
        d.state.conn = d.state.front = None
    assert spoken[0].startswith("hardening") and not spoken[1].lower().startswith("hardening"), spoken


def test_one_session_says_no_name(d):
    s = add(d, "h", TITLE, named_by="title")
    d.REGISTRY.set_active("h")
    d.state.conn = fake_conn()
    try:
        d.state.unconfirmed["h"] = ["run the endpoint tests"]
        d.state.last_utterance = "run the endpoint tests"
        line = d._quick_report(s, f"[x {d.FINISHED_MARK} {d.FINAL_MARK}All 12 endpoint tests pass.")
    finally:
        d.state.conn = None
    assert line == "All 12 endpoint tests pass."


# ---------- review round 1 ----------

def test_a_one_word_label_is_never_a_name_on_its_own(two):
    """The rule of a title (2026-12-01): one of its words said as an ordinary noun names nothing."""
    d, hard, shop = two
    rows(d)
    d.REGISTRY.rename("h", "Payments rollout checklist")
    from pointe.sessions import name_groups

    sessions = list(d.REGISTRY.sessions.values())
    for said in ("is the hardening done on the login page", "hardening, run the tests", "tell shop the hardening is late"):
        assert all("h" not in [s.id for s in g] for g in name_groups(said, sessions)), said


def test_a_label_never_outranks_another_sessions_own_name(d):
    from pointe.sessions import name_groups

    lantern = add(d, "u", "lantern", named_by="user")
    titled = add(d, "t", "Do it", cwd="/w/lantern", named_by="title")
    d.REGISTRY.relabel()
    sessions = list(d.REGISTRY.sessions.values())
    assert [[s.id for s in g] for g in name_groups("tell lantern to stop", sessions)] == [["u"]]
    assert titled.spoken_label != "lantern"


def test_a_name_the_user_gives_another_session_wins_over_a_kept_label(two):
    d, hard, shop = two
    rows(d)
    d.REGISTRY.rename("h", "Payments rollout checklist")  # the title moved on: "hardening" is kept
    assert rows(d)["h"]["spoken_label"] == "hardening"
    d.REGISTRY.rename("s", "hardening")
    shop.named_by = "user"
    r = rows(d)
    assert r["s"]["spoken_label"] == "hardening" and r["h"]["spoken_label"] != "hardening"
    from pointe.sessions import name_groups

    assert [[s.id for s in g] for g in name_groups("tell hardening to stop", list(d.REGISTRY.sessions.values()))] == [["s"]]


def test_a_line_that_names_another_session_too_counts_as_about_several(two):
    d, hard, shop = two
    text = d._about("[x finished its turn] Say one line:\nDone.", hard.name, "report", "Done.")
    d._speaking_about([text])
    d._remember("assistant", "Hardening is done. Shop still waits on you.")
    assert not d.SAID.same("h")
    d._speaking_about([text])
    d.state.call_break = True
    d._remember("assistant", "Hardening is done.")
    assert d.SAID.same("h")


def test_labels_survive_a_restart(two, tmp_path):
    d, hard, _ = two
    rows(d)
    saved = d.REGISTRY.path.read_text() if d.REGISTRY.path else ""
    if saved:
        import json

        entry = next(x for x in json.loads(saved)["sessions"] if x["id"] == "h")
        assert entry["label"] == "unified api hardening" and entry["spoken_label"] == "hardening" and entry["label_from"]
    from pointe.sessions import PERSISTED

    assert {"label", "spoken_label", "label_from"} <= set(PERSISTED)


def test_in_one_session_no_label_rule_is_added(two):
    d, hard, shop = two
    d.REGISTRY.mode = "session"
    text = d._about("[x finished its turn] Say one line:\nDone.", hard.name, "report", "Done.")
    assert d._name_rule(text) == ""
    d.REGISTRY.mode = "orchestrator"
    assert "hardening" in d._name_rule(text)


def test_a_voice_line_about_a_busy_or_anyway_target_carries_its_label(two):
    d, hard, shop = two
    for kind in (d.voice_lines.BUSY, d.voice_lines.ANYWAY):
        d.LINES.add(kind, "x", **d._about_one(hard))
    lines = [x for x in client_for(d).get("/voice/status").json()["voice_lines"] if x["kind"] in ("busy", "anyway")]
    assert lines and all(x["session_label"] == "unified api hardening" for x in lines)
    from pathlib import Path as P

    src = P(d.__file__).read_text()
    assert "LINES.add(voice_lines.BUSY, line, ANYWAY_SECS, **_about_one(target))" in src
    assert "LINES.add(voice_lines.ANYWAY, voice_lines.anyway(target.name), **_about_one(target))" in src


def test_a_turn_about_two_sessions_carries_no_single_label(two):
    d, *_ = two
    d._remember("user", "tell them both to pull main")
    d.HISTORY.sent(d.state.user_turn, ["h", "s"])  # sent to both
    turn = client_for(d).get("/voice/status").json()["talk"][-1]
    assert sorted(turn["about"]) == ["h", "s"] and "session_label" not in turn


def test_a_rename_takes_the_name_from_a_kept_label_at_once(two):
    d, hard, shop = two
    rows(d)
    d.REGISTRY.rename("h", "Payments rollout checklist")
    d.REGISTRY.rename("s", "hardening")  # no status asked in between: routing is right at once
    from pointe.sessions import name_groups

    assert [[s.id for s in g] for g in name_groups("tell hardening to stop", list(d.REGISTRY.sessions.values()))] == [["s"]]


def test_a_rename_on_the_page_is_the_users_name_at_once(two):
    d, hard, shop = two
    rows(d)
    r = client_for(d).post("/voice/rename", json={"name": TITLE, "new_name": "api work"})
    assert r.status_code == 200
    assert (hard.label, hard.spoken_label) == ("api work", "api work")  # before any status is asked for


def test_a_sessions_i_is_never_pointes_own_even_when_it_is_in_focus(two):
    d, hard, shop = two
    rows(d)
    d.REGISTRY.set_focus(["h"])
    line = d._said_as(hard, "I bumped the version.")
    assert line == f"{hard.spoken_label.capitalize()} bumped the version."
