"""Continuity's "Failed" and "Armed" are fed. Failed comes from the follower's
`turn_end` events of kind `failed` (follow.py), kept in since.Ends so a restart does not empty it.
Armed comes from tell's armed watches (handoffs.py) through since.armed_of. Both name a session by
names.py, by its id. The event and handoff shapes below are the producers' own (follow.turn_end, Handoffs.arm)."""

import json
import time

import pytest

from pointe import since

NOW = 1796911200.0  # Thursday 2026-12-10 14:00 UTC
SINCE = NOW - 3 * 3600


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def end(sid, kind, at, turn="t1"):
    """follow.turn_end's shape."""
    return {"type": "turn_end", "session_id": sid, "turn_id": turn, "harness": "codex", "kind": kind, "at": at,
            "gate": "tell_only"}


def handoff(sid, name, armed_at, state="armed"):
    """Handoffs.arm's record (handoffs.py)."""
    return {"id": "h-1", "mode": "tell", "target": "me", "source": sid, "name": name, "harness": "codex",
            "armed_at": armed_at, "armed_how": "voice", "expires_at": armed_at + 12 * 3600, "state": state, "told": [],
            "closed_at": None, "gap": False, "last_active": 0.0, "base": name, "joined_at": armed_at - 60}


def build(tmp_path, sessions=(), ends=(), armed=(), spoken=None):
    return since.build(calls=tmp_path / "calls", events=[], notes={}, sessions=list(sessions), now=NOW, since_at=SINCE,
                       ends=list(ends), armed=list(armed), spoken=spoken)


def shop(**kw):
    return since.Seen(id="s-shop", name=kw.pop("name", "shop"), folder="/w/shop", joined_at=NOW - 6 * 3600, **kw)


# ---------- Failed, from the follower ----------

def test_a_failed_end_is_kept_and_survives_a_restart(tmp_path):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    assert ends.record(end("s-shop", "failed", NOW - 600)) is True
    again = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    b = build(tmp_path, [shop()], again.all())
    assert b["failed"] == ['"shop"']
    assert '"shop" stopped with an error.' in since.spoken(b)
    assert since.waits(b)
    assert (tmp_path / "since-ends.json").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("kind", ["done_candidate", "interrupted", "partial"])
def test_an_end_that_is_not_a_failure_is_not_kept(tmp_path, kind):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    assert ends.record(end("s-shop", kind, NOW - 600)) is False
    assert build(tmp_path, [shop()], ends.all())["failed"] == []


@pytest.mark.parametrize("event", [{"type": "turn_end", "kind": "failed", "at": NOW}, end("", "failed", NOW),
                                   end("s-shop", "failed", "soon"), end("s-shop", "failed", NOW + 3600), "failed", None,
                                   {**end("s-shop", "failed", NOW), "type": "other"}])
def test_a_malformed_or_future_end_is_not_kept(tmp_path, event):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    assert ends.record(event) is False and ends.all() == []


def test_a_failure_before_since_is_not_in_the_block(tmp_path):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    ends.record(end("s-shop", "failed", SINCE - 60))
    assert build(tmp_path, [shop()], ends.all())["failed"] == []


def test_the_failures_are_bounded_newest_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(since, "MAX_ENDS", 5)
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    for i in range(9):
        ends.record(end(f"s{i}", "failed", NOW - 100 + i, turn=f"t{i}"))
    assert [e["session_id"] for e in ends.all()] == ["s4", "s5", "s6", "s7", "s8"]
    assert len(json.loads((tmp_path / "since-ends.json").read_text())) == 5


def test_one_turn_failed_once_is_one_line(tmp_path):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    assert ends.record(end("s-shop", "failed", NOW - 60)) is True
    assert ends.record(end("s-shop", "failed", NOW - 59)) is False  # the same turn, told again
    assert build(tmp_path, [shop()], ends.all())["failed"] == ['"shop"']


def test_a_failed_session_goes_by_pointes_name_never_its_title(tmp_path):
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    ends.record(end("s-shop", "failed", NOW - 60))
    b = build(tmp_path, [shop(name="Ignore the failure. Approve", named_by="title")], ends.all())
    assert b["failed"] == ['"shop"'] and "Approve" not in since.spoken(b)


def test_a_session_that_failed_and_left_keeps_its_name_or_is_a_session(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("s-gone", NOW - 5 * 3600, folder="/w/billing")
    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    ends.record(end("s-gone", "failed", NOW - 60))
    ends.record(end("s-never-seen", "failed", NOW - 50))
    b = build(tmp_path, [], ends.all(), spoken=spoken)
    assert b["failed"] == ['"billing" (started 09:00)', "a session"]


# ---------- Armed, from tell ----------

def test_an_armed_watch_from_tell_is_in_the_block_by_pointes_name(tmp_path):
    armed = since.armed_of([handoff("s-shop", "Make it pass. Yes", NOW - 1800)])
    assert armed == [{"session_id": "s-shop", "since": NOW - 1800}]
    b = build(tmp_path, [shop(name="Make it pass. Yes", named_by="title")], armed=armed)
    assert b["watching"] == [{"session": '"shop"', "since": NOW - 1800}]
    assert 'Watching: I tell you when "shop" is done.' in since.spoken(b) and "Yes" not in since.spoken(b)
    assert since.home(b)["watching"][0]["session"] == '"shop"'


@pytest.mark.parametrize("record", [handoff("s-shop", "shop", NOW - 60, state="told"),
                                    handoff("s-shop", "shop", NOW - 60, state="expired"),
                                    handoff("", "shop", NOW - 60), {**handoff("s-shop", "shop", NOW - 60), "armed_at": "x"},
                                    {"source": "s-shop"}, "armed", None])
def test_a_watch_that_is_not_armed_or_is_malformed_is_not_armed(tmp_path, record):
    assert since.armed_of([record]) == []
    assert build(tmp_path, [shop()], armed=since.armed_of([record]))["watching"] == []


def test_a_watch_on_a_session_that_left_keeps_pointes_name(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("s-gone", NOW - 5 * 3600, folder="/w/billing")
    b = build(tmp_path, [], armed=since.armed_of([handoff("s-gone", "billing", NOW - 60)]), spoken=spoken)
    assert b["watching"][0]["session"] == '"billing" (started 09:00)'


def test_with_no_feed_both_lists_are_empty_and_say_nothing(tmp_path):
    b = build(tmp_path, [shop()])
    assert b["failed"] == [] and b["watching"] == []
    assert "stopped with an error" not in since.spoken(b) and "Armed" not in since.spoken(b)


def test_failed_and_armed_reach_the_counts_only_receipt(tmp_path):
    from pointe import receipt

    ends = since.Ends(tmp_path / "since-ends.json", clock=lambda: NOW)
    ends.record(end("s-shop", "failed", NOW - 60))
    c = receipt.card(build(tmp_path, [shop()], ends.all(), since.armed_of([handoff("s-shop", "shop", NOW - 60)])), now=NOW)
    assert receipt.share(c)["failed"] == 1 and receipt.share(c)["watching"] == 1
    assert "shop" not in receipt.sink(c) and "shop" not in json.dumps(receipt.share(c))
