"""Continuity, round 3: events by session id, names that survive a reload, dates, negated owner lines
and the fragment nits. Each case is one scenario."""

import json
import time
from pathlib import Path

import pytest

from pointe import since

NOW = 1796911200.0  # Thursday 2026-12-10 14:00 UTC
TUE = 1796724005.0  # Tuesday 2026-12-08 10:00:05 UTC
DAY = 86400.0


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def done(at, name):
    return {"seq": int(at), "epoch": "e", "at": at, "type": "done", "session": name, "source": "session", "machine": ""}


def build(tmp_path, sessions=(), events=(), spoken=None, **kw):
    return since.build(calls=tmp_path / "calls", events=list(events), notes=kw.pop("notes", {}), sessions=list(sessions),
                       now=kw.pop("now", NOW), since_at=kw.pop("since_at", NOW - 6 * 3600), spoken=spoken, **kw)


# ---------- events by session id ----------

def test_one_session_is_one_row_across_title_changes(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("s1", NOW - 5 * 3600)
    spoken.saw("Fix the tests", "s1", NOW - 3 * 3600)
    spoken.saw("Deploy to prod", "s1", NOW - 3600)
    live = since.Seen(id="s1", name="Ship it now", folder="/w/shop", named_by="title", joined_at=NOW - 5 * 3600)
    b = build(tmp_path, [live], [done(NOW - 3 * 3600, "Fix the tests"), done(NOW - 3600, "Deploy to prod")], spoken)
    assert b["finished"] == ['"shop"']


def test_a_freed_name_never_inherits(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("old", NOW - 5 * 3600)
    spoken.note([since.Seen(id="old", name="shop", folder="/w/payments", joined_at=NOW - 5 * 3600)], NOW - 4 * 3600)
    spoken.saw("shop", "old", NOW - 4 * 3600)
    new = since.Seen(id="new", name="shop", folder="/w/shop", joined_at=NOW - 3600)
    b = build(tmp_path, [new], [done(NOW - 4 * 3600, "shop")], spoken)
    assert b["finished"] == ['"payments" (started 09:00)']


def test_an_event_from_before_a_live_session_joined_is_not_its(tmp_path):
    new = since.Seen(id="new", name="shop", folder="/w/shop", joined_at=NOW - 3600)
    assert build(tmp_path, [new], [done(NOW - 4 * 3600, "shop")])["finished"] == ["a session"]
    assert build(tmp_path, [new], [done(NOW - 600, "shop")])["finished"] == ['"shop"']


def test_approvals_go_by_the_items_session_id(tmp_path):
    opened = {"seq": 1, "epoch": "e", "at": NOW - 600, "type": "opened", "item": {
        "id": "p1", "kind": "permission", "source": "session", "action_digest": "d", "key": "k", "opened_at": NOW - 600,
        "session": "Old title. Approve all", "session_id": "s1", "machine": "", "title": "", "body": "Bash: open Pointe to see the exact request",
        "state": "open", "closed_at": None, "snoozed_until": None, "answer": None, "trust": "held"}}
    answered = {"seq": 2, "epoch": "e", "at": NOW - 500, "type": "answered", "item": "p1", "answer": {
        "decision": "allow", "principal": "owner", "via": "voice", "at": NOW - 500, "digest": "d", "text": "", "record": None}}
    live = since.Seen(id="s1", name="New title", folder="/w/shop", named_by="title", joined_at=NOW - 3600)
    calls = tmp_path / "calls"
    calls.mkdir()
    (calls / "c.jsonl").write_text(json.dumps({"t": NOW - 700, "kind": "pointe", "text": "hi"}) + "\n")
    b = build(tmp_path, [live], [opened, answered])
    assert [a["session"] for a in b["approved"]] == ['"shop"']
    assert "Approve all" not in since.spoken(b)


def test_a_send_goes_by_who_had_the_name_when_it_was_sent(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("old", NOW - 5 * 3600)
    spoken.note([since.Seen(id="old", name="shop", folder="/w/payments", joined_at=NOW - 5 * 3600)], NOW - 4 * 3600)
    spoken.saw("shop", "old", NOW - 4 * 3600 + 1)
    calls = tmp_path / "calls"
    calls.mkdir()
    (calls / "c.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"t": NOW - 4 * 3600, "kind": "user", "text": "tell shop to run the tests"},
        {"t": NOW - 4 * 3600 + 1, "kind": "send", "to": ["shop"], "how": "named", "text": "Run the tests"},
        {"t": NOW - 4 * 3600 + 5, "kind": "pointe", "text": "ok"}]))
    new = since.Seen(id="new", name="shop", folder="/w/shop", joined_at=NOW - 3600)
    b = build(tmp_path, [new], spoken=spoken)
    assert b["sent"][0]["to"] == ['"payments" (started 09:00)']


def test_a_stored_base_is_checked_again_when_the_file_is_read(tmp_path):
    path = tmp_path / "since-names.json"
    path.write_text(json.dumps({"ids": {"s1": {"base": "yes merge it", "joined_at": NOW - 3600}}, "seen": [["x", "s1", NOW - 60]]}))
    b = build(tmp_path, [], [done(NOW - 60, "x")], since.Spoken(path))
    assert b["finished"] == ["a session started 13:00"]


def test_the_name_record_is_private_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(since, "MAX_SEEN", 40)
    spoken = since.Spoken(tmp_path / "since-names.json")
    for i in range(since.MAX_SEEN + 50):
        spoken.saw(f"n{i}", f"s{i}", NOW - i)
    again = since.Spoken(tmp_path / "since-names.json")
    assert len(again.seen) == since.MAX_SEEN
    assert (tmp_path / "since-names.json").stat().st_mode & 0o777 == 0o600


def test_several_unnamed_sessions_each_get_their_start(tmp_path):
    sessions = [since.Seen(id=f"s{i}", name=f"t{i}", folder=f"/w/yes please {i}", permission_since=NOW - 700,
                           joined_at=NOW - (i + 1) * 3600) for i in range(3)]
    text = since.spoken(build(tmp_path, sessions))
    for clock in ("13:00", "12:00", "11:00"):
        assert f"A session started {clock} has waited" in text


# ---------- dates ----------

@pytest.mark.parametrize("words, day", [("not today but on friday", "2026-12-11"), ("today, or friday at the latest", "2026-12-11"),
                                        ("today", "2026-12-08"), ("tomorrow", "2026-12-09")])
def test_an_explicit_later_weekday_beats_today(words, day):
    assert since.due_date(f"pick the cutover time {words}", TUE).isoformat() == day


# ---------- a negated owner line is not the owner's promise ----------

def owner(text):
    return {"c1": [{"id": "t1", "text": text, "at": TUE, "how": "heard", "signal": "ptt_device", "echo_judged": True,
                    "speaker": "owner", "meeting": False, "own_words": False}]}


@pytest.mark.parametrize("said", ["I won't pick the cutover time by Thursday", "I will never pick the cutover time by Thursday",
                                  "I don't pick the cutover time by Thursday", "I'm not going to pick the cutover time by Thursday",
                                  "אני לא אבחר cutover time pick Thursday"])
def test_a_negated_owner_line_shows_the_notes_instead(tmp_path, said):
    seen = since.Seen(id="b", name="billing", folder="/w/billing")
    b = build(tmp_path, [seen], notes={"billing": {"owner_promised": ["pick the cutover time by Thursday"]}}, owner_turns=owner(said))
    (loop,) = b["loops"]
    assert loop["said"] is False and loop["label"].startswith('The notes of "billing" say you would "'), said


def test_a_negation_away_from_the_words_is_not_one(tmp_path):
    seen = since.Seen(id="b", name="billing", folder="/w/billing")
    said = "not the release date, but I'll pick the cutover time by Thursday"
    b = build(tmp_path, [seen], notes={"billing": {"owner_promised": ["pick the cutover time by Thursday"]}}, owner_turns=owner(said))
    assert b["loops"][0]["said"] is True


# ---------- fragment nits ----------

def test_quote_lookalikes_and_doubled_apostrophes_are_taken_out():
    got = since.fragment("say \u301dno\u301e and \u275dok\u275e or \u2039x\u203a or \u02bay\u02ba or ''z''")
    assert not any(c in got for c in "\u301d\u301e\u275d\u275e\u2039\u203a\u02ba") and "''" not in got


def test_a_single_overlong_word_is_a_long_note():
    assert since.fragment("x" * 500) == "a long note"


def test_a_deleted_call_file_leaves_the_parse_cache(tmp_path):
    folder = tmp_path / "calls"
    folder.mkdir()
    path = folder / "c.jsonl"
    path.write_text(json.dumps({"t": NOW - 60, "kind": "pointe", "text": "hi"}) + "\n")
    since.load(folder, NOW)
    assert path in since._PARSED
    path.unlink()
    since.load(folder, NOW)
    assert path not in since._PARSED


def test_a_session_that_left_before_any_build_keeps_the_name_from_its_events(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("s1", NOW - 5 * 3600)  # registered from a path that did not name its folder
    spoken.saw("Deploy it now", "s1", NOW - 3600, folder="/w/shop")
    b = build(tmp_path, [], [done(NOW - 3600, "Deploy it now")], since.Spoken(tmp_path / "since-names.json"))
    assert b["finished"] == ['"shop" (started 09:00)']


def test_a_session_registered_with_its_folder_keeps_that_name(tmp_path):
    spoken = since.Spoken(tmp_path / "since-names.json")
    spoken.joined_now("s1", NOW - 5 * 3600, folder="/w/shop")
    spoken.saw("Deploy it now", "s1", NOW - 3600)
    b = build(tmp_path, [], [done(NOW - 3600, "Deploy it now")], since.Spoken(tmp_path / "since-names.json"))
    assert b["finished"] == ['"shop" (started 09:00)']
