"""GET /voice/history: a session's history merged from three sources (the turns in memory, earlier calls' records, the
session's own record), oldest first, a page at a time; one entry whole with `entry`. Every text masked; a session's own
words leave the Mac only with Show on phone on; a meeting leaves nothing."""

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import add, client_for, d  # noqa: E402,F401

from pointe import history as hstore  # noqa: E402

T0 = 1_765_000_000.0


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def _record(path: Path, entries: list[tuple[str, float, str]]) -> None:
    """A Claude Code record: ("user", at, text) typed in its terminal, ("assistant", at, text) a finished reply."""
    lines = []
    for kind, at, text in entries:
        if kind == "user":
            lines.append({"type": "user", "timestamp": _iso(at), "message": {"role": "user", "content": text}})
        else:
            lines.append({"type": "assistant", "timestamp": _iso(at), "message": {
                "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


@pytest.fixture
def hist(d, tmp_path, monkeypatch):
    record = tmp_path / "billing.jsonl"
    _record(record, [("user", T0 + 5, "check the retry tests"), ("assistant", T0 + 20, "All 12 retry tests pass.")])
    billing = add(d, "b", "billing", transcript=str(record))
    add(d, "s", "shop")
    d.REGISTRY.set_active("b")
    calls = tmp_path / "calls"
    calls.mkdir()
    (calls / "2025-12-06T054000Z.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": T0 + 1, "kind": "user", "text": "tell billing to check the retry tests", "about": ["b"]},
        {"t": T0 + 2, "kind": "send", "text": "Check the retry tests.", "to": ["billing"], "to_ids": ["b"], "how": "named"},
        {"t": T0 + 3, "kind": "pointe", "text": "Sent to billing.", "about": ["b"]},
        {"t": T0 + 30, "kind": "user", "text": "what is shop doing", "about": ["s"]},
        {"t": T0 + 31, "kind": "pointe", "text": "Shop is idle.", "about": ["s"]},
        {"t": T0 + 40, "kind": "user", "meeting": True, "chars": 12},
    ]) + "\n")
    monkeypatch.setattr(d, "CALLS_DIR", calls, raising=False)
    d.HISTORY._turns.clear()
    d.state.conversation.clear()
    d.state.call_break = True
    yield d


def get(d, **params) -> dict:
    r = client_for(d).get("/voice/history", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_merged_by_time_across_the_three_sources(hist):
    d = hist
    d._remember("user", "what did billing find")  # now: after the earlier call
    out = get(d, sessions="b")["entries"]
    assert [(e["who"], e["text"]) for e in out] == [
        ("you", "tell billing to check the retry tests"), ("pointe", "Sent to billing."),
        ("terminal", "check the retry tests"), ("agent", "All 12 retry tests pass."), ("you", "what did billing find")]
    assert out[3]["session"] == "billing" and out[3]["session_id"] == "b" and out[3]["via"] == "report"
    assert out[2]["via"] == "terminal"


def test_another_sessions_lines_are_not_in_it(hist):
    out = get(hist, sessions="s")["entries"]
    assert [e["text"] for e in out] == ["what is shop doing", "Shop is idle."]


def test_names_work_as_ids(hist):
    assert get(hist, sessions="shop")["entries"] == get(hist, sessions="s")["entries"]


def test_a_turn_kept_in_memory_is_not_listed_again_from_the_file(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(7, "user", "what is shop doing", T0 + 30, ["s"]))
    out = get(d, sessions="s")["entries"]
    assert [e["text"] for e in out].count("what is shop doing") == 1


def test_pages_go_back_with_the_cursor(hist):
    d = hist
    first = get(d, sessions="b", limit=2)
    assert [e["text"] for e in first["entries"]] == ["check the retry tests", "All 12 retry tests pass."]
    second = get(d, sessions="b", limit=2, before=first["before"])
    assert [e["text"] for e in second["entries"]] == ["tell billing to check the retry tests", "Sent to billing."]
    assert second["before"] is None


def test_a_cursor_this_route_did_not_give_is_refused_and_limits_are_capped(hist):
    assert client_for(hist).get("/voice/history", params={"before": "nonsense"}).status_code == 400
    assert len(get(hist, sessions="b", limit=1000)["entries"]) <= 100


def test_every_text_is_masked(hist):
    d = hist
    d._remember("user", "billing, the key is sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG")
    out = get(d, sessions="b")["entries"]
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in json.dumps(out)


def test_a_long_text_is_cut_and_entry_gives_it_whole(hist):
    d = hist
    long = "billing: " + "word " * 600
    d._remember("user", long)
    e = get(d, sessions="b")["entries"][-1]
    assert e["cut"] is True and len(e["text"]) <= 1501
    whole = get(d, entry=e["key"])["entry"]
    assert whole["cut"] is False and whole["text"] == long.strip()
    assert client_for(d).get("/voice/history", params={"entry": "c:999999:1"}).status_code == 404


def test_entry_reads_a_record_line_only_where_an_entry_starts(hist):
    d = hist
    agent = next(e for e in get(d, sessions="b")["entries"] if e["who"] == "agent")
    assert get(d, entry=agent["key"])["entry"]["text"] == "All 12 retry tests pass."
    sid, offset = agent["key"].split(":")[1:]
    assert client_for(d).get("/voice/history", params={"entry": f"r:{sid}:{int(offset) + 3}"}).status_code == 404
    assert client_for(d).get("/voice/history", params={"entry": "f:../../etc/passwd:1"}).status_code == 404


def test_the_phone_without_show_on_phone_gets_no_session_words(hist, monkeypatch):
    d = hist
    monkeypatch.setattr(d, "_may_show", lambda request: False)
    out = get(d, sessions="b")["entries"]
    assert out and all(e["who"] in ("you", "pointe") for e in out)
    agent_key = f"r:b:{0}"
    assert client_for(d).get("/voice/history", params={"entry": agent_key}).status_code == 404


def test_a_meeting_leaves_nothing(hist):
    d = hist
    d.state.meeting = object()
    try:
        d._remember("user", "billing should ship on friday, the room said")
    finally:
        d.state.meeting = None
    assert not any("friday" in e["text"] for e in get(d, sessions="b")["entries"])
    assert not any("friday" in e["text"] for e in get(d)["entries"])


def test_pointes_report_of_a_reply_is_folded_under_it(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(9, "assistant", "Billing says all 12 retry tests pass.", T0 + 25, ["b"], via="report"))
    out = get(d, sessions="b")["entries"]
    agent = next(e for e in out if e["who"] == "agent")
    assert agent["folded"] == [{"who": "pointe", "text": "Billing says all 12 retry tests pass.", "turn_id": 9}]
    assert not any(e.get("turn_id") == 9 for e in out)


def test_a_line_about_several_shows_only_when_all_are_asked(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(11, "assistant", "Two updates: billing and shop are done.", T0 + 50, ["b", "s"],
                                 via="report", several=True))
    assert not any(e.get("turn_id") == 11 for e in get(d, sessions="b")["entries"])
    assert any(e.get("turn_id") == 11 for e in get(d, sessions="b,s")["entries"])


def test_without_sessions_it_is_the_conversation_alone(hist):
    out = get(hist)["entries"]
    assert out and all(e["who"] in ("you", "pointe") for e in out)


def test_the_route_is_on_the_phones_list():
    from pointe.guards import phone_path

    assert phone_path("/voice/history")


# ---------- each rule, pinned ----------

def test_an_answer_takes_its_questions_sessions_even_when_the_send_comes_after(hist):
    t = hstore.Turns()
    t.add(hstore.Turn(1, "user", "run the tests", T0, []))
    t.add(hstore.Turn(2, "assistant", "Sent.", T0 + 1, [], answers=1))
    t.sent(1, ["b"])
    assert t.about(2) == ["b"]


def test_where_a_turn_went_replaces_what_its_words_named(hist):
    t = hstore.Turns()
    t.add(hstore.Turn(1, "user", "after docs, tell shop to run the tests", T0, ["k", "s"]))
    t.sent(1, ["s"])
    t.sent(1, ["b"])  # a second part, sent elsewhere: both
    assert t.about(1) == ["s", "b"]


def test_an_old_file_with_no_ids_is_matched_by_name(hist):
    d = hist
    (d.CALLS_DIR / "2025-12-05T054000Z.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": T0 - 10, "kind": "user", "text": "tell shop to deploy"},
        {"t": T0 - 9, "kind": "send", "text": "Deploy.", "to": ["shop"], "how": "named"}]) + "\n")
    assert "tell shop to deploy" in [e["text"] for e in get(d, sessions="s")["entries"]]


def test_a_turn_about_nothing_is_in_no_sessions_history(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(21, "user", "good morning", T0 + 60, []))
    assert not any(e.get("turn_id") == 21 for e in get(d, sessions="b")["entries"])


def test_a_report_after_the_user_spoke_again_is_not_folded(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(31, "user", "and billing?", T0 + 21, ["b"]))
    d.HISTORY.add(hstore.Turn(32, "assistant", "Billing says the tests pass.", T0 + 22, ["b"], via="report"))
    out = get(d, sessions="b")["entries"]
    assert any(e.get("turn_id") == 32 for e in out)


def test_entries_at_the_same_moment_page_without_loss(hist):
    d = hist
    for i in range(4):
        d.HISTORY.add(hstore.Turn(40 + i, "user", f"billing step {i}", T0 + 100, ["b"]))
    seen, before = [], None
    while True:
        page = get(d, sessions="b", limit=1, **({"before": before} if before else {}))
        seen += [e["text"] for e in page["entries"]]
        before = page["before"]
        if before is None:
            break
    assert [t for t in seen if t.startswith("billing step")] == [f"billing step {i}" for i in (3, 2, 1, 0)]


def test_a_key_outside_the_call_records_reads_nothing(hist):
    d = hist
    (d.CALLS_DIR.parent / "other.jsonl").write_text(json.dumps({"t": T0, "kind": "user", "text": "secret plan"}) + "\n")
    assert client_for(d).get("/voice/history", params={"entry": "f:../other.jsonl:0"}).status_code == 404
    assert client_for(d).get("/voice/history", params={"entry": "r:b:abc"}).status_code == 404


def test_a_page_holds_at_most_a_hundred(hist):
    d = hist
    for i in range(130):
        d.HISTORY.add(hstore.Turn(100 + i, "user", f"billing {i}", T0 + 200 + i, ["b"]))
    assert len(get(d, sessions="b", limit=1000)["entries"]) == 100


def test_the_record_gives_only_finished_replies_and_words_typed_in_the_terminal(hist, tmp_path):
    from pointe import sessions as sessions_module
    from pointe.sessions import Session

    record = tmp_path / "r.jsonl"
    voice = sessions_module.VOICE_PREFIX + " run the tests"
    _record(record, [("user", T0, voice), ("user", T0 + 1, "typed here"), ("assistant", T0 + 2, "Done.")])
    lines = record.read_text().splitlines()
    mid = json.loads(lines[-1])
    mid["message"]["stop_reason"], mid["message"]["content"][0]["text"] = "tool_use", "Let me look."
    record.write_text("\n".join([*lines, json.dumps(mid)]) + "\n")
    s = Session("z", "zeta", "/w", transcript=str(record))
    got = sessions_module.history_entries(s, None, 10)
    assert [(e["who"], e["text"]) for e in got] == [("terminal", "typed here"), ("agent", "Done.")]
    assert [e["text"] for e in sessions_module.history_entries(s, T0 + 2, 10)] == ["typed here"]


# ---------- review round 1 ----------

def test_a_walk_back_at_fractional_times_ends_and_misses_nothing(hist):
    d = hist
    for i in range(6):
        d.HISTORY.add(hstore.Turn(300 + i, "user", f"billing frac {i}", T0 + 500 + i * 0.1234567, ["b"]))
    seen, before, steps = [], None, 0
    while steps < 20:
        steps += 1
        page = get(d, sessions="b", limit=1, **({"before": before} if before else {}))
        seen += [e["text"] for e in page["entries"]]
        before = page["before"]
        if before is None:
            break
    assert [t for t in seen if t.startswith("billing frac")] == [f"billing frac {i}" for i in range(5, -1, -1)]


def test_the_oldest_turn_in_memory_is_not_also_read_from_the_file(hist, tmp_path):
    d = hist
    d.CALL_RECORD.folder = d.CALLS_DIR
    d.CALL_RECORD.start()
    try:
        for i in range(5):
            d.state.call_break = True
            d._remember("user", f"billing check {i}")
    finally:
        d.CALL_RECORD.end()
    texts = [e["text"] for e in get(d, sessions="b")["entries"]]
    assert [t for t in texts if t.startswith("billing check")] == [f"billing check {i}" for i in range(5)]


def test_a_call_file_tags_a_turn_as_memory_does(hist):
    d = hist
    (d.CALLS_DIR / "2025-12-04T054000Z.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": T0 - 30, "kind": "user", "text": "after docs, tell shop to run the tests", "about": ["k", "s"]},
        {"t": T0 - 29, "kind": "send", "text": "Run the tests.", "to": ["shop"], "to_ids": ["s"], "how": "named"},
        {"t": T0 - 20, "kind": "user", "text": "and the lint", "about": []},
        {"t": T0 - 19, "kind": "pointe", "text": "On it."},
        {"t": T0 - 18, "kind": "send", "text": "Run the lint.", "to": ["shop"], "to_ids": ["s"], "how": "thread"},
    ]) + "\n")
    shop = [e["text"] for e in get(d, sessions="s")["entries"]]
    assert {"after docs, tell shop to run the tests", "and the lint", "On it."} <= set(shop)
    assert "after docs, tell shop to run the tests" not in [e["text"] for e in get(d, sessions="k")["entries"]]


def test_a_second_call_in_the_same_second_is_the_newer_file(hist):
    from pointe.history import call_files

    d = hist
    for name in ("2026-01-01T000000Z.jsonl", "2026-01-01T000000Z-2.jsonl", "2025-12-31T235959Z.jsonl"):
        (d.CALLS_DIR / name).write_text("")
    names = [p.name for p in call_files(d.CALLS_DIR)][:3]
    assert names == ["2026-01-01T000000Z-2.jsonl", "2026-01-01T000000Z.jsonl", "2025-12-31T235959Z.jsonl"]


def test_an_old_reply_deep_in_a_long_record_is_reached(hist, tmp_path):
    from pointe import sessions as sessions_module
    from pointe.sessions import Session

    record = tmp_path / "long.jsonl"
    filler = json.dumps({"type": "user", "timestamp": _iso(T0 + 1000), "message": {"role": "user", "content": [
        {"type": "tool_result", "content": "x" * 900}]}})
    with record.open("w") as f:
        f.write(json.dumps({"type": "assistant", "timestamp": _iso(T0), "message": {
            "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "The oldest reply."}]}}) + "\n")
        for _ in range(10_000):  # about 9 MB of tool output after it
            f.write(filler + "\n")
        f.write(json.dumps({"type": "assistant", "timestamp": _iso(T0 + 2000), "message": {
            "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "The newest."}]}}) + "\n")
    s = Session("z", "zeta", "/w", transcript=str(record))
    assert [e["text"] for e in sessions_module.history_entries(s, None, 5)] == ["The newest."]
    assert [e["text"] for e in sessions_module.history_entries(s, T0 + 1500, 5)] == ["The oldest reply."]


def test_the_daemons_own_keys_are_written_as_key(hist):
    d = hist
    d._remember("user", f"billing, the page key is {d.PAGE_KEY}")
    assert d.PAGE_KEY not in json.dumps(get(d, sessions="b"))


def test_a_folded_report_and_an_agents_words_are_masked(hist, tmp_path):
    d = hist
    secret = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"
    d.HISTORY.add(hstore.Turn(61, "assistant", f"Billing says the key {secret} works.", T0 + 25, ["b"], via="report"))
    out = json.dumps(get(d, sessions="b"))
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in out and "folded" in out


def test_a_report_long_after_the_reply_is_not_folded(hist):
    d = hist
    d.HISTORY.add(hstore.Turn(71, "assistant", "Billing passed earlier.", T0 + 20 + hstore.FOLD_SECS + 1, ["b"], via="report"))
    assert any(e.get("turn_id") == 71 for e in get(d, sessions="b")["entries"])


def test_a_turn_and_its_call_record_line_share_one_time(hist, monkeypatch):
    """Two clocks read apart would let the file's copy of the oldest turn in memory look older, and list it twice."""
    d = hist
    d.CALL_RECORD.folder = d.CALLS_DIR
    d.CALL_RECORD.start()
    from types import SimpleNamespace

    real = time.time
    monkeypatch.setattr(d.callrecord, "time", SimpleNamespace(time=lambda: real() - 5, strftime=time.strftime,
                                                              gmtime=time.gmtime))  # the record's own clock reads earlier
    try:
        d.state.call_break = True
        d._remember("user", "billing clock check")
    finally:
        d.CALL_RECORD.end()
    assert [e["text"] for e in get(d, sessions="b")["entries"]].count("billing clock check") == 1


def test_an_older_page_seeks_to_its_time_instead_of_reading_from_the_end(hist, tmp_path):
    from pointe import sessions as sessions_module
    from pointe.sessions import Session

    record = tmp_path / "seek.jsonl"
    filler = json.dumps({"type": "user", "timestamp": _iso(T0 + 1000), "message": {"role": "user", "content": [
        {"type": "tool_result", "content": "x" * 900}]}})
    with record.open("w") as f:
        f.write(json.dumps({"type": "assistant", "timestamp": _iso(T0), "message": {
            "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "Early."}]}}) + "\n")
        for _ in range(3000):
            f.write(filler + "\n")
    s = Session("z", "zeta", "/w", transcript=str(record))
    assert [e["text"] for e in sessions_module.history_entries(s, T0 + 500, 5, max_bytes=500_000)] == ["Early."]


# ---------- review round 2 ----------

def test_a_walk_back_past_a_long_stretch_of_tool_output_misses_no_reply(hist, tmp_path, monkeypatch):
    from pointe import sessions as sessions_module

    d = hist
    monkeypatch.setattr(sessions_module, "TAIL_MAX_BYTES", 200_000)
    monkeypatch.setattr(sessions_module, "PAGE_MAX_BYTES", 400_000)
    record = tmp_path / "gap.jsonl"
    reply = lambda at, text: json.dumps({"type": "assistant", "timestamp": _iso(at), "message": {  # noqa: E731
        "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}})
    filler = json.dumps({"type": "user", "timestamp": _iso(T0 + 3000), "message": {"role": "user", "content": [
        {"type": "tool_result", "content": "x" * 900}]}})
    with record.open("w") as f:
        for i in range(40):
            f.write(reply(T0 + 2000 + i, f"old reply {i}") + "\n")
        for _ in range(1200):  # about 1 MB of tool output
            f.write(filler + "\n")
        f.write(reply(T0 + 4000, "new reply 0") + "\n" + reply(T0 + 4001, "new reply 1") + "\n")
    d.REGISTRY.sessions["b"].transcript = str(record)
    for i in range(40):
        d.HISTORY.add(hstore.Turn(900 + i, "user", f"billing older turn {i}", T0 + 1000 + i, ["b"]))
    seen, before, steps = [], None, 0
    while steps < 60:
        steps += 1
        page = get(d, sessions="b", limit=10, **({"before": before} if before else {}))
        seen += [e["text"] for e in page["entries"]]
        before = page["before"]
        if before is None:
            break
    assert all(f"old reply {i}" in seen for i in range(40)) and all(f"billing older turn {i}" in seen for i in range(40))
    assert len(seen) == len(set(seen))


def test_a_send_that_answered_no_words_leaves_a_file_turn_as_it_was(hist):
    d = hist
    (d.CALLS_DIR / "2025-12-03T054000Z.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": T0 - 50, "kind": "user", "text": "what did billing say", "about": ["b"]},
        {"t": T0 - 49, "kind": "send", "text": "Set up.", "to": ["shop"], "to_ids": ["s"], "how": "first prompt", "words": False},
    ]) + "\n")
    assert "what did billing say" in [e["text"] for e in get(d, sessions="b")["entries"]]


def test_a_side_chats_words_in_a_call_file_are_not_history(hist):
    d = hist
    (d.CALLS_DIR / "2025-12-02T054000Z.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"t": T0 - 60, "kind": "pointe", "text": "They agreed on the header.", "about": ["b", "s"], "via": "side_chat"},
    ]) + "\n")
    assert "They agreed on the header." not in json.dumps(get(d, sessions="b,s"))


def test_a_report_read_from_a_call_file_folds_under_its_reply(hist):
    d = hist
    (d.CALLS_DIR / "2025-12-06T054000Z.jsonl").write_text(json.dumps(
        {"t": T0 + 25, "kind": "pointe", "text": "Billing says all 12 pass.", "about": ["b"], "via": "report"}) + "\n")
    agent = next(e for e in get(d, sessions="b")["entries"] if e["who"] == "agent")
    assert agent["folded"] and agent["folded"][0]["text"] == "Billing says all 12 pass."
