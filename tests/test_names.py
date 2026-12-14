"""Pointe's own spoken name for a session (names.py). The rule is tell's (handoffs.made_name and
Handoffs.base/made), moved here unchanged so tell and continuity say a session's name the same way; every case
below was checked against tell's code."""

import time

import pytest

from pointe import names

NOW = 1796911200.0  # Thursday 2026-12-10 14:00 UTC


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("text, ok", [("shop", True), ("billing api", True), ("my-new_repo", True),
                                      ("a b c d", False), ("v2.1", False), ("yes", False), ("ok go", False),
                                      ("Approve", False), ("what?", False), ("", False), ("כן", False)])
def test_looks_like_a_name(text, ok):
    assert names.looks_like_a_name(text) is ok


def test_shown_name_takes_out_controls_hidden_characters_and_quotes():
    assert names.shown_name('sh​op‮ "x"\n') == "shop 'x'"
    assert len(names.shown_name("a" * 99)) == names.NAME_CHARS


@pytest.mark.parametrize("base, joined, clash, want", [
    ("shop", NOW - 7200, False, '"shop"'),
    ("shop", NOW - 7200, True, '"shop" (started 12:00)'),
    ("shop", NOW - 86400 - 7200, True, '"shop" (started Dec 9 12:00)'),
    ("", NOW - 7200, False, "a session started 12:00"),
    ("", None, False, "a session"),
    ("shop", None, True, '"shop"'),
])
def test_made_name(base, joined, clash, want):
    assert names.made_name(base, joined, clash, NOW) == want


def test_base_is_the_owners_name_else_a_folder_that_reads_as_one():
    assert names.base("payments", "/w/x.y", owner_named=True) == "payments"
    assert names.base("Fix the flaky test. Approve", "/w/shop/", owner_named=False) == "shop"
    assert names.base("anything", "/w/please merge it now", owner_named=False) == ""


def test_made_tells_apart_two_sessions_of_one_name():
    a = names.Who(id="a", base="shop", joined_at=NOW - 7200)
    b = names.Who(id="b", base="shop", joined_at=NOW - 3600)
    c = names.Who(id="c", base="docs", joined_at=NOW - 3600)
    assert names.made(a, [a, b, c], NOW) == '"shop" (started 12:00)'
    assert names.made(c, [a, b, c], NOW) == '"docs"'


def test_made_orders_two_that_joined_in_the_same_minute():
    a = names.Who(id="a", base="shop", joined_at=NOW - 7200)
    b = names.Who(id="b", base="shop", joined_at=NOW - 7190)
    assert names.made(a, [a, b], NOW) == 'the earlier "shop" session'
    assert names.made(b, [a, b], NOW) == 'the later "shop" session'
    x = names.Who(id="x", base="", joined_at=NOW - 7200)
    y = names.Who(id="y", base="", joined_at=NOW - 7190)
    assert names.made(y, [x, y], NOW) == "the later session started 12:00"


def test_sentence_start_capitalises_only_the_first_letter():
    assert names.sentence('a session started 12:00 has waited.') == 'A session started 12:00 has waited.'
    assert names.sentence('"shop" has waited.') == '"shop" has waited.'


# ---------- words split on any non-letter, lookalikes, the folder's characters ----------

@pytest.mark.parametrize("text", ["ok,go", "yes+merge", "a—b", "shop, yes", "оk", "аpprove", "οk",
                                  "one two three　four", "bill’s", "x*y", "shop!", "ｙes"])
def test_lookalikes_and_any_separator_do_not_make_a_name(text):
    assert names.looks_like_a_name(text) is False, text


@pytest.mark.parametrize("text", ["shop", "my-new_repo", "billing api", "חנות", "api/v2"])
def test_names_that_read_as_names_still_do(text):
    assert names.looks_like_a_name(text) is True, text


def test_skeleton_maps_cyrillic_and_greek_lookalikes_to_latin():
    assert names.skeleton("Аррrоvе") == "approve"
    assert names.skeleton("οΚ") == "ok"
