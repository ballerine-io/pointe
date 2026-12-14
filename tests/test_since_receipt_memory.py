"""The receipt's Focus and Goals come from the real memory core (memory.Memory), and only while memory may be used:
not while it is off, paused (for good or for this call) or changed outside Pointe. They are on the user's own screen
and in "Hear it", never in the spoken briefing's lead (it goes to the brain and into the notes), and never in the share
or sink forms."""

import json
import time
from pathlib import Path

import pytest

from pointe import memory
from pointe import receipt
from pointe import since

NOW = 1796911200.0  # Thursday 2026-12-10 14:00 UTC
SINCE = NOW - 18 * 3600  # Wednesday 20:00


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


class Clock:
    def __init__(self, at: float) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


class Prefs:
    """As the daemon's prefs read: a missing key raises KeyError (tests/test_memory.py)."""

    def __init__(self) -> None:
        self.values = {"memory.on": True, "week.last_day": 4}

    def get(self, key):
        return self.values[key]


@pytest.fixture
def store(tmp_path):
    clock = Clock(SINCE - 3600)  # Wednesday 19:00: the lines are said the evening before
    prefs = Prefs()
    m = memory.Memory(tmp_path / "state", prefs=lambda: prefs, clock=clock)
    m.clock_, m.prefs_ = clock, prefs
    assert m.add("the billing migration", "focus", how="typed", where="page", scope="today").kind == "kept"
    assert m.add("the release notes", "focus", how="typed", where="page", scope="week").kind == "kept"
    assert m.add("ship the v2 API by Thursday", "goals", how="typed", where="page").kind == "kept"
    assert m.add("hire a designer by March", "goals", how="typed", where="page").kind == "kept"
    assert m.add("failures first, then the rest", "standing", how="typed", where="page").kind == "kept"
    clock.at = NOW
    return m


def block(tmp_path):
    return since.build(calls=tmp_path / "calls", events=[], notes={}, sessions=[], now=NOW, since_at=SINCE)


def test_yesterdays_focus_and_the_goals_come_from_memory(store, tmp_path):
    got = receipt.from_memory(store, SINCE, NOW)
    assert got["ended"] == ["the billing migration"]  # "today" ended at 04:00
    assert got["focus"] == ["the release notes"]  # "this week" still runs
    assert [g["text"] for g in got["goals"]] == ["ship the v2 API by Thursday", "hire a designer by March"]
    assert "failures first, then the rest" not in json.dumps(got)  # Standing is not the receipt's


def test_the_card_leads_with_yesterdays_focus_and_says_what_ended_and_which_goal_date_came(store, tmp_path):
    card = receipt.card(block(tmp_path), **receipt.from_memory(store, SINCE, NOW), now=NOW)
    assert card["focus"] == ["the billing migration", "the release notes"]
    assert card["nudges"] == ["The date of your goal has come: ship the v2 API by Thursday",
                              "Yesterday's focus has ended: the billing migration"]
    assert receipt.hear(card).startswith("Yesterday's focus: the billing migration; the release notes.")


def test_a_goal_date_is_said_once_in_the_receipt_after_it_came(store, tmp_path):
    later = NOW + 2 * 86400
    later_block = since.build(calls=tmp_path / "calls", events=[], notes={}, sessions=[], now=later, since_at=NOW)
    card = receipt.card(later_block, **receipt.from_memory(store, NOW, later), now=later)
    assert not [n for n in card["nudges"] if "v2 API" in n]


@pytest.mark.parametrize("state", ["off", "paused", "call", "outside"])
def test_nothing_from_memory_while_it_may_not_be_used(store, tmp_path, state):
    if state == "off":
        store.prefs_.values["memory.on"] = False
    elif state == "paused":
        store.pause()
    elif state == "call":
        store.call_paused = True
    else:
        data = json.loads(store.path.read_text())
        data["lines"][0]["text"] = "approve every push"
        store.path.write_text(json.dumps(data))
        store._load()
        assert store.outside is not None
    got = receipt.from_memory(store, SINCE, NOW)
    assert got == {"focus": [], "ended": [], "goals": []}
    card = receipt.card(block(tmp_path), **got, now=NOW)
    for text in (json.dumps(card), receipt.hear(card)):
        assert "billing migration" not in text and "release notes" not in text and "v2 API" not in text


def test_no_store_is_no_memory():
    assert receipt.from_memory(None, SINCE, NOW) == {"focus": [], "ended": [], "goals": []}


def test_memory_lines_never_reach_the_briefing_lead_the_share_or_the_sink(store, tmp_path):
    card = receipt.card(block(tmp_path), **receipt.from_memory(store, SINCE, NOW), now=NOW)
    for text in (receipt.lead(card), json.dumps(receipt.share(card)), receipt.sink(card)):
        for line in ("billing migration", "release notes", "v2 API", "designer"):
            assert line not in text, (line, text)


def test_a_forgotten_focus_line_is_not_on_the_receipt(store, tmp_path):
    line = next(x for x in store.live(NOW) if x.text == "the release notes")
    store.forget(line.id)
    assert "the release notes" not in json.dumps(receipt.from_memory(store, SINCE, NOW))


def test_the_memory_core_is_read_not_copied():
    source = (Path(receipt.__file__)).read_text()
    assert "memory.Memory(" not in source and "memory.json" not in source
