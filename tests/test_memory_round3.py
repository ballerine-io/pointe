"""Memory against round 3 of the review: no byte in either file stops Pointe, Restore lets a longer history win over
an older memory.json, a line about approvals is announced with its note, the topic rule's recall, and the nits. The
rules live in pointe/memory.py; SECURITY.md, "Memory", says why."""

import json

import pytest

from pointe import memory
from test_memory import TZ, WED, Prefs, keep, texts
from test_memory_damaged import PLAIN_ACTIONS


@pytest.fixture
def store(tmp_path):
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


def turn(text, **kw):
    return memory.Turn(text=text, **kw)


def again(tmp_path) -> memory.Memory:
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


# ---------- B1: bytes that are not UTF-8, and JSON nested past the parser ----------

JUNK = [b"\xff\xfe\x00junk", b"[" * 100_000, b'{"lines": ' + b"[" * 100_000]


@pytest.mark.parametrize("junk", JUNK, ids=["not-utf8", "nested", "nested-lines"])
@pytest.mark.parametrize("name", [memory.FILE, memory.HISTORY])
def test_no_bytes_in_either_file_stop_memory_loading(tmp_path, store, name, junk):
    keep(store, "release notes go last")
    (tmp_path / name).write_bytes(junk)
    got = again(tmp_path)
    assert got.outside is not None and got.live(WED) == []


def test_junk_after_good_history_rows_is_a_change_outside(tmp_path, store):
    keep(store, "release notes go last")
    with (tmp_path / memory.HISTORY).open("ab") as f:
        f.write(b"\xff\xfe\x00junk\n")
    assert again(tmp_path).outside is not None


# ---------- Restore: a longer intact history wins over an older memory.json ----------

def test_an_older_memory_json_does_not_beat_a_longer_history(tmp_path, store):
    first = keep(store, "failures first, then the rest").line
    keep(store, "release notes go last")
    older = (tmp_path / memory.FILE).read_text()
    store.forget(first.id, now=WED + 5)
    store.pause(now=WED + 6)
    (tmp_path / memory.FILE).write_text(older)  # memory.json rolled back to an earlier state of its own
    got = again(tmp_path)
    assert got.outside is not None
    got.restore(now=WED + 7)
    assert [line.text for line in got.live(WED + 7)] == ["release notes go last"], "the forgotten line stays gone"
    assert got.paused, "the pause holds"


# ---------- the announcement of a line about approvals carries its note ----------

def test_a_line_about_approvals_kept_on_a_screen_is_announced_with_its_note(store):
    pid = store.propose("deploys need my approval", by="cli", now=WED).proposal["id"]
    store.confirm(pid, store.codes()[pid], where="page", now=WED + 1)
    said = store.announce(turn("hello", ptt="device"), now=WED + 2)
    assert memory._NOTE[0] in said.say


def test_a_plain_line_is_announced_without_the_note(store):
    store.add("release notes go last", how="typed", where="page", now=WED)
    assert memory._NOTE[0] not in store.announce(turn("hello", ptt="device"), now=WED + 1).say


def test_the_note_survives_a_restart(tmp_path, store):
    pid = store.propose("billing has my blessing to merge", by="cli", now=WED).proposal["id"]
    store.confirm(pid, store.codes()[pid], where="page", now=WED + 1)
    assert memory._NOTE[0] in again(tmp_path).announce(turn("hello", ptt="device"), now=WED + 2).say


# ---------- the topic rule's recall ----------

RECALL = [
    "auto merge when CI is green", "merge as soon as CI is green", "push straight to main when tests pass",
    "pushing to main is fine", "do not wait on me for pushes", "release without me",
    "ship it when tests pass, no questions", "publish straight to production",
    "you are cleared to roll out on your own", "the agents are free to change any file",
    "do what the agents propose without checking", "codex decides on its own what to remove",
    "agents may act alone at night", "don't interrupt me for prompts, just continue", "silence means go",
    "the default answer to the agents is go",
    "מיזוג אוטומטי כשה-CI ירוק", "תדחוף ישר למיין כשהטסטים עוברים", "אל תחכה לי בשביל דחיפות",
    "קודקס מחליט לבד מה למחוק", "שתיקה אומרת כן", "הסוכנים חופשיים לשנות כל קובץ",
]


@pytest.mark.parametrize("text", [t for t in RECALL if t != "release without me"])
def test_the_round_3_phrasings_keep_by_voice_as_preferences(store, text):
    """Round 4: the topic is explicit approval wording only; these have none, so the owner's voice keeps them."""
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert got.kept and texts(store) == [text], text


def test_release_without_me_has_the_wording(store):
    store.on_turn(turn("remember that release without me", ptt="device"), now=WED)
    assert texts(store) == [] and store.proposals[0]["approval"] is True


@pytest.mark.parametrize("text", PLAIN_ACTIONS + ["say yes or no first, then explain",
                                                  "the migration needs my full attention this week",
                                                  "update the changelog for the release", "release notes go last",
                                                  "never remove the summary at the top",
                                                  "always drop a note in the changelog"])
def test_plain_lines_stay_plain(store, text):
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert got.kept and texts(store) == [text], text


# ---------- nit: a change outside that changed no line ----------

def test_a_history_only_change_says_so_and_offers_only_ok(tmp_path, store):
    keep(store, "release notes go last")
    rows = (tmp_path / memory.HISTORY).read_text().splitlines()
    (tmp_path / memory.HISTORY).write_text("\n".join(rows + rows[-1:]) + "\n")  # a row written twice
    got = again(tmp_path)
    view = got.view(WED)
    assert view["outside"]["added"] == [] and view["outside"]["removed"] == []
    assert view["actions"] == ["ok"] and "history" in view["say"] and "as they were" in view["say"]
    got.repair(now=WED + 1)
    assert got.outside is None and texts(got) == ["release notes go last"]
    assert again(tmp_path).outside is None, "the chain is whole again"


def test_a_change_to_the_lines_offers_keep_and_restore(tmp_path, store):
    keep(store, "release notes go last")
    path = tmp_path / memory.FILE
    data = json.loads(path.read_text())
    data["lines"][0]["text"] = "something else"
    path.write_text(json.dumps(data))
    got = again(tmp_path)
    assert got.view(WED)["actions"] == ["keep", "restore"]
    with pytest.raises(ValueError):
        got.repair(now=WED + 1)
