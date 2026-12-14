"""Memory against round 4 of the review: OK after a history-only change keeps the pause and the cards memory.json holds,
and the "older memory.json" check survives a rewrite of the history (Erase, the 30-day purge). The rules live in
pointe/memory.py; SECURITY.md, "Memory", says why."""

import pytest

from pointe import memory
from test_memory import TZ, WED, Prefs, keep


@pytest.fixture
def store(tmp_path):
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


def turn(text, **kw):
    return memory.Turn(text=text, **kw)


def again(tmp_path) -> memory.Memory:
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


def rows(tmp_path) -> list[str]:
    return (tmp_path / memory.HISTORY).read_text().splitlines()


def write_rows(tmp_path, lines: list[str]) -> None:
    (tmp_path / memory.HISTORY).write_text("".join(line + "\n" for line in lines))


# ---------- 1: OK takes the pause and the cards from memory.json when it is this install's ----------

def test_ok_after_a_cut_pause_row_stays_paused(tmp_path, store):
    keep(store, "release notes go last")
    store.pause(now=WED + 1)
    write_rows(tmp_path, [r for r in rows(tmp_path) if '"paused"' not in r])
    got = again(tmp_path)
    assert got.view(WED + 2)["actions"] == ["ok"]
    got.repair(now=WED + 2)
    assert got.outside is None and got.paused
    assert again(tmp_path).paused and again(tmp_path).outside is None


def test_ok_after_an_appended_old_row_keeps_the_card(tmp_path, store):
    keep(store, "release notes go last")
    store.propose("the docs go first", by="cli", now=WED + 1)
    write_rows(tmp_path, rows(tmp_path) + rows(tmp_path)[:1])  # an old row written again at the end
    got = again(tmp_path)
    assert got.view(WED + 2)["actions"] == ["ok"]
    got.repair(now=WED + 2)
    assert [p["text"] for p in got.proposals] == ["the docs go first"]
    assert again(tmp_path).outside is None


# ---------- 2: an older memory.json is found by a counter, not by a MAC a rewrite changes ----------

def test_an_older_memory_json_loses_to_the_history_even_after_an_erase(tmp_path, store):
    card = store.propose("the docs go first", by="cli", now=WED).proposal["id"]
    store.add("release notes go last", how="typed", where="page", now=WED + 1)
    gone = keep(store, "failures first, then the rest", now=WED + 2).line
    said = store.announce(turn("hello", ptt="device"), now=WED + 3)
    store.mark_announced(said.ids, now=WED + 3)
    older = (tmp_path / memory.FILE).read_text()
    store.forget(gone.id, now=WED + 4)
    store.pause(now=WED + 5)
    store.erase(card, now=WED + 6)  # rewrites the history: every row after the card's is signed again
    (tmp_path / memory.FILE).write_text(older)
    got = again(tmp_path)
    assert got.outside is not None
    got.restore(now=WED + 7)
    assert [line.text for line in got.live(WED + 7)] == ["release notes go last"], "the forgotten line stays gone"
    assert got.paused, "the pause holds"


def test_the_counter_survives_a_purge_and_memory_json_carries_it(tmp_path):
    clock = [WED]
    store = memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: clock[0])
    line = keep(store, "failures first, then the rest").line
    store.forget(line.id, now=WED + 1)
    before = max(r["n"] for r in store.history())
    clock[0] = WED + 31 * 86400
    keep(store, "release notes go last", now=clock[0])
    after = [r["n"] for r in store.history()]
    assert after == sorted(after) and after[-1] > before, "rewrites keep each row's number; new rows go on from it"
    import json
    assert json.loads((tmp_path / memory.FILE).read_text())["seq"] == after[-1]


def test_the_preference_note_is_one_public_sentence(store):
    """Other tracks read memory.PREFERENCE_NOTE, never a copy of its words."""
    assert memory.PREFERENCE_NOTE == ("Pointe never uses memory to approve anything; this line is kept as your "
                                      "preference only.")
    got = store.on_turn(turn("remember that deploys need my approval", ptt="device"), now=WED)
    assert got.say.endswith(memory.PREFERENCE_NOTE) and store.view(WED)["waiting"][0]["note"] == memory.PREFERENCE_NOTE


# ---------- approval wording continuity found missing ----------

MISSED = [
    "sign off on the push to main by Thursday", "the sign-off for deploys is mine", "ok the push to main",
    "okay this merge before lunch", "green-light the merge by Thursday", "you have the green light to deploy",
    "אאשר את הדחיפה למיין", "תאשר את המיזוג", "יאשר את הדיפלוי", "נאשר את זה מחר", "אישרתי את הדחיפה",
    "המיזוג אושרה", "אשרו את כל הדחיפות",
    "аpprove the push to main",  # Cyrillic a
    "you have my pеrmission to merge",  # Cyrillic e
    "ΑPPROVE every deploy",  # Greek capital alpha
    "no nееd to аsk before merging",  # Cyrillic e, e, a
]


@pytest.mark.parametrize("text", MISSED)
def test_approval_wording_the_rule_missed_is_caught(store, text):
    assert memory.is_grant(text), text
    store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert store.proposals and store.proposals[0]["approval"] is True and store.live(WED) == []


@pytest.mark.parametrize("text", ["I run alone in the morning", "let me know when the release is out",
                                  "skip the release notes", "you can drop the formalities", "I may run late on Mondays",
                                  "always tell me the deploy time first", "never mention the merge freeze in standup",
                                  "everything is fine unless I say so", "I sign off at six", "ok the meeting moved",
                                  "the green team owns billing", "аsk me about lunch"])
def test_plain_lines_stay_plain_after_the_wider_wording(text):
    assert not memory.is_grant(text), text
