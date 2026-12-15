"""The rules of a direct conversation exist twice: pointe/direct.py, and Swift (apps/PointeKit, AgentVoiceRules.swift and
AgentVoiceLedger.swift) for an iPhone that talks to an agent with no computer between them. tests/fixtures/direct_contract.json
holds the cases both run: this file runs them in Python, AgentVoiceContractTests.swift in Swift."""

import json
import re
from pathlib import Path

import pytest

from pointe import direct

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "tests" / "fixtures" / "direct_contract.json").read_text())
SWIFT = (ROOT / "apps/PointeKit/Sources/PointeUI/AgentVoiceRules.swift").read_text()

# What `clean` may be in a case; AgentVoiceContractTests.swift has the same three.
CLEAN = {"as_written": None, "no_links": lambda s: None if "http" in s or "```" in s else s, "nothing": lambda s: None}


def kinds() -> set[str]:
    """Every kind `command` can give, from direct.py itself: the table's, and those the function names."""
    return set(direct._COMMANDS) | set(re.findall(r'\bCommand\("(\w+)"', Path(direct.__file__).read_text()))


def uncovered(cases: list[dict], wanted: set[str]) -> set[tuple[str, str]]:
    """(kind, language) with no case."""
    have = {(c["kind"], "he" if direct.hebrew(c["said"]) else "en") for c in cases}
    return {(kind, language) for kind in wanted for language in ("en", "he")} - have


def test_every_command_kind_has_a_case_in_both_languages():
    assert {"back", "stop", "again", "go_on", "pointe", "relay"} <= kinds()  # the scan still finds what it is for
    assert not uncovered(CONTRACT["command"], kinds()), "add a case to tests/fixtures/direct_contract.json, and the rule to Swift"
    assert uncovered(CONTRACT["command"], kinds() | {"louder"}) == {("louder", "en"), ("louder", "he")}


def test_the_swift_phrases_are_these_phrases():
    """A phrase added to one side only passes every case that does not say it: the patterns themselves are compared."""
    for pattern in (*direct._COMMANDS.values(), direct._LEAD, direct._TAIL):
        assert f'#"{pattern}"#' in SWIFT, f"AgentVoiceRules.swift does not hold direct.py's pattern: {pattern}"


@pytest.mark.parametrize("case", CONTRACT["command"], ids=lambda c: c["said"][:40] or "empty")
def test_command(case):
    got = direct.command(case["said"])
    assert (got.kind if got else None, got.rest if got else "") == (case["kind"], case.get("rest", ""))


@pytest.mark.parametrize("case", CONTRACT["split"], ids=lambda c: c["name"])
def test_split(case):
    parts = direct.split(case["text"], *case["limit"], CLEAN[case["clean"]], final=case["final"])
    assert {"spoken": parts.spoken, "screen": parts.screen, "how": parts.how, "closed": parts.closed} == case["gives"]


def run(ledger: direct.Ledger, step: dict):
    """One step of a ledger case, and what it gives: the sentences handed over, or a reply's id."""
    do, rid = step["do"], step.get("id", "")
    if do == "sync":
        parts = direct.split(step["text"], *step.get("limit", [60, 8]), final=step["final"])
        ledger.sync(rid, step.get("session", "mika"), step["text"], parts, final=step["final"], error=step.get("error", False))
    elif do in ("take", "go_on", "again"):
        return getattr(ledger, do)(rid)
    elif do in ("cut", "silence"):
        getattr(ledger, do)(rid)
    elif do == "said":
        ledger.mouth_said(step["text"])
    elif do == "stopped":
        ledger.mouth_stopped(step.get("interrupted", False), step.get("heard_chars"))
    elif do in ("last", "unheard"):
        record = getattr(ledger, do)(step.get("session", "mika"))
        return record.id if record else None
    else:
        raise AssertionError(f"no such step: {do}")
    return None


def after(ledger: direct.Ledger) -> dict:
    """What a step leaves: what plays, and each reply's state with its sentences'."""
    return {"playing": ledger.playing,
            "replies": {r.id: [r.state(), *(s.state for s in r.sentences)] for r in ledger.records.values()}}


@pytest.mark.parametrize("case", CONTRACT["ledger"], ids=lambda c: c["name"])
def test_ledger(case):
    ledger = direct.Ledger()
    for n, step in enumerate(case["steps"]):
        assert run(ledger, step) == step.get("gives"), (n, step)
        assert after(ledger) == step.get("after", after(ledger)), (n, step)
    assert ledger.said_twice() == []


def test_the_ledger_cases_use_every_step_there_is():
    used = {step["do"] for case in CONTRACT["ledger"] for step in case["steps"]}
    public = {n for n, f in vars(direct.Ledger).items() if callable(f) and not n.startswith("_")}
    names = {"mouth_said": "said", "mouth_stopped": "stopped"}
    not_steps = {"get", "of", "said_twice"}  # looks, with no rule in them; said_twice is checked after every case
    assert {names.get(n, n) for n in public - not_steps} == used
