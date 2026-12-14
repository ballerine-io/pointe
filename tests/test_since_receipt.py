"""The morning receipt (receipt.py): the card on the user's own screens, and the share and sink forms,
which carry counts only: never a memory line, a session name or a folder name (RV S8)."""

import json
import time
from pathlib import Path

import pytest

from pointe import receipt
from pointe import since

FIX = Path(__file__).parent / "fixtures" / "since"
NOW = 1796911200.0

FOCUS = ["The billing migration", "Ship the payroll export"]
GOALS = [{"text": "Ship the v2 API by Thursday", "by": NOW - 3600}, {"text": "Hire a designer by March", "by": None}]


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def full_block():
    """Every section full: sends, approvals, finished, failed, stuck, open loops of both kinds, armed, night."""
    notes = {name: json.loads((FIX / f"notes-{name}.json").read_text())["brief"] for name in ("billing", "docs")}
    sessions = [since.Seen(id="billing", name="billing", folder="/Users/me/work/billing-folder", joined_at=NOW - 86400),
                since.Seen(id="docs", name="docs", folder="/Users/me/work/docs-folder", joined_at=NOW - 86400, busy=True, active_at=NOW - 3600),
                since.Seen(id="t", name="Refactor secret project", folder="/Users/me/work/shop-folder", named_by="title",
                           permission_since=NOW - 1200)]
    ends = [{"type": "turn_end", "session_id": "billing", "turn_id": "x", "harness": "codex", "kind": "failed", "at": NOW - 60}]
    return since.build(calls=FIX / "calls", events=[json.loads(x) for x in (FIX / "attention.jsonl").read_text().splitlines()],
                       notes=notes, sessions=sessions, now=NOW, since_at=1796900520.0, ends=ends,
                       armed=[{"session": "billing", "since": NOW - 600}], night={"decided": 3, "blocked": 1},
                       owner_turns={"2026-12-08T100000Z": [{"id": "t1", "text": "I'll pick the cutover time by Thursday",
                                                            "at": 1796724005.0, "how": "heard", "signal": "ptt_device",
                                                            "echo_judged": True, "speaker": "owner",
             "meeting": False, "own_words": False}]})


def test_the_card_leads_with_yesterdays_focus_and_holds_every_section():
    card = receipt.card(full_block(), ended=FOCUS, goals=GOALS, now=NOW)
    assert card["focus"] == FOCUS
    assert card["finished"] and card["failed"] and card["stuck"] and card["loops"] and card["night"]
    assert card["nudges"] == ["The date of your goal has come: Ship the v2 API by Thursday",
                              "Yesterday's focus has ended: The billing migration",
                              "Yesterday's focus has ended: Ship the payroll export"]


def test_hear_it_is_fixed_words_and_starts_with_the_focus():
    text = receipt.hear(receipt.card(full_block(), ended=FOCUS, goals=GOALS, now=NOW))
    assert text.startswith("Yesterday's focus: The billing migration; Ship the payroll export.")
    assert "—" not in text


def test_the_share_and_sink_forms_hold_no_memory_line_and_no_name():
    block = full_block()
    card = receipt.card(block, focus=FOCUS[1:], ended=FOCUS[:1], goals=GOALS, now=NOW)
    forms = [json.dumps(receipt.share(card), ensure_ascii=False), receipt.sink(card)]
    secret = [*FOCUS, *(g["text"] for g in GOALS), "billing", "docs", "shop", "Refactor", "folder", "/Users",
              "cutover", "tell billing", "review", "Bash"]
    for form in forms:
        for word in secret:
            assert word.lower() not in form.lower(), (word, form)
    assert receipt.share(card) == {"sent": 1, "approved": 2, "denied": 1, "finished": 2, "failed": 1, "stuck": 2,
                                   "open_loops": 2, "watching": 1,
                                   "night_decided": 3}
    assert receipt.sink(card) == ("Pointe receipt: 2 finished, 1 failed, 2 stuck, 2 open loops. "
                                  "Open Pointe to see them.")


def test_the_sink_form_with_nothing_says_so():
    empty = since.build(calls=FIX / "nothing", events=[], notes={}, sessions=[], now=NOW, since_at=NOW - 60)
    assert receipt.sink(receipt.card(empty, now=NOW)) == "Pointe receipt: nothing finished, failed or stuck."


def test_the_briefing_lead_is_due_loops_said_by_the_user_then_stuck_and_no_memory_line():
    block = full_block()
    block["loops"].append({"id": "n1", "session": "docs", "said": False, "due": "today", "by": "2026-12-10",
                           "label": "docs's notes say you would send the invoice by Thursday"})
    text = receipt.lead(receipt.card(block, ended=FOCUS, goals=GOALS, now=NOW))
    assert "invoice" not in text  # a dated loop the notes claim is not spoken first either
    assert not any(line in text for line in (*FOCUS, "v2 API"))  # the briefing goes to the brain and the notes
    assert text.startswith("You said \"I'll pick the cutover time by Thursday\" about \"billing-folder\".")
    assert "review the docs" not in text  # the notes' claim is never spoken first
    assert text.endswith('"shop-folder" has waited for your approval for 20 minutes.')


def test_the_briefing_lead_is_empty_with_nothing_to_lead_with():
    empty = since.build(calls=FIX / "nothing", events=[], notes={}, sessions=[], now=NOW, since_at=NOW - 60)
    assert receipt.lead(receipt.card(empty, now=NOW)) == ""
