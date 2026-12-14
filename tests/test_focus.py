"""Which sessions are in focus, as one rule on a set (pointe/focus.py): the words that change it, the arithmetic of the
change with its cap, and the fixed line said after it. A focus of none is All sessions, of one is One session (the pin),
of two to six is Some sessions. Pure: no daemon."""

import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]

from pointe import focus  # noqa: E402
from pointe.guards import mode_intent  # noqa: E402
from pointe.sessions import Session  # noqa: E402

BILLING, SHOP, DOCS = Session("b", "billing", "/w/billing"), Session("s", "shop", "/w/shop"), Session("d", "docs", "/w/docs")
HARBOR = Session("q", "harbor", "/w/harbor")
SESSIONS = [BILLING, SHOP, DOCS, HARBOR]
NAMES = {s.id: s.name for s in SESSIONS}


def ask(said: str, sessions=SESSIONS) -> focus.Ask | None:
    return focus.intent(said, sessions)


# ---------- the words ----------

@pytest.mark.parametrize("said,words", [
    ("focus on billing and shop", "billing and shop"), ("Focus on billing, shop and docs.", "billing, shop and docs"),
    ("only billing and shop", "billing and shop"), ("pin billing and shop", "billing and shop"),
    ("focus on billing", "billing"), ("only billing", "billing"), ("ok pointe, only billing and shop please", "billing and shop"),
    ("תתמקד ב-billing וב-shop", "billing וב-shop"), ("רק billing ו-shop", "billing ו-shop"),
])
def test_set_words_name_the_sessions(said, words):
    got = ask(said)
    assert got is not None and got.action == "set", got
    assert got.words.strip(" .,") == words


@pytest.mark.parametrize("said,words", [
    ("add docs to the focus", "docs"), ("also focus on docs", "docs"), ("focus on docs too", "docs"),
    ("add docs to the focus as well", "docs"), ("focus also on docs", "docs"), ("add docs to focus", "docs"),
    ("okay so add docs to the focus", "docs"), ("let's also focus on docs", "docs"), ("add the docs session to the focus", "the docs session"),
    ("focus on docs as well", "docs"), ("add docs and harbor to my focus", "docs and harbor"),
    ("תוסיף את docs לפוקוס", "docs"), ("תתמקד גם ב-docs", "docs"),
])
def test_add_words_keep_the_others(said, words):
    got = ask(said)
    assert got is not None and got.action == "add", got
    assert got.words.strip(" .,-") == words


@pytest.mark.parametrize("said,words", [
    ("drop shop from the focus", "shop"), ("stop focusing on shop", "shop"), ("take shop out of the focus", "shop"),
    ("take shop off the focus", "shop"), ("then drop shop from my focus", "shop"),
    ("remove shop and docs from my focus", "shop and docs"),
    ("תוריד את shop מהפוקוס", "shop"), ("תפסיק להתמקד ב-shop", "shop"),
])
def test_remove_words(said, words):
    got = ask(said)
    assert got is not None and got.action == "remove", got
    assert got.words.strip(" .,-") == words


@pytest.mark.parametrize("said", ["all sessions", "All sessions.", "back to all sessions", "orchestrator mode", "all the sessions",
                                  "go back to the orchestrator", "כל הסשנים", "מצב מתזמר", "ok, all sessions"])
def test_clear_words(said):
    assert ask(said) == focus.Ask("clear")


@pytest.mark.parametrize("said", ["what am I focused on?", "What sessions are in focus?", "which sessions are in focus",
                                  "what's in focus?",
                                  "על מה אני בפוקוס?", "מה בפוקוס?"])
def test_ask_words(said):
    assert ask(said) == focus.Ask("ask")


@pytest.mark.parametrize("said", ["session mode", "one session mode", "focus mode please", "מצב סשן"])
def test_session_mode_words_pin_the_active_session(said):
    assert ask(said) == focus.Ask("set")  # no names: the active session


@pytest.mark.parametrize("said", [
    "only billing failed", "only run the unit tests", "tell billing to focus on the failing test",
    "focus on the failing test first", "add a test to the focus group", "drop the table from the focus list",
    "stop focusing on the tests", "tell all sessions to pull main", "תגיד לכל הסשנים למשוך dev", "תריץ את זה רק עם pytest",
    "pin the version", "all sessions should pull main", "only billing and shop failed", "what is billing focused on?",
    "tell billing to add docs to the focus", "ask shop to drop docs from the focus", "just billing",
    "have billing add docs to the focus", "I want billing to drop shop from the focus", "תגיד ל-billing תוסיף את docs לפוקוס",
    "I think we should stop focusing on docs and ship", "stop focusing on the billing bug",
    "add a test for billing and then go back to the focus", "על מה אני", "what am I focused on today in billing",
    "tell billing to use session mode", "tell billing to go back to all sessions",
])
def test_words_that_are_not_a_focus_change(said):
    assert ask(said) is None


def test_without_a_session_list_the_named_phrases_still_count():
    """The product's help phrases are checked with no sessions at hand (tests/test_product_help.py)."""
    assert focus.intent("focus on billing and shop").action == "set"
    assert focus.intent("add docs to the focus").action == "add"
    assert focus.intent("drop shop from the focus").action == "remove"
    assert focus.intent("only billing and shop") is None  # "only" is everyday speech: it counts only over known names
    assert focus.intent("add a test to the focus group") is None  # "the focus" ends the words, or it is a task
    assert focus.intent("drop the old copy from the focus list") is None


# ---------- mode_intent delegates ----------

@pytest.mark.parametrize("said,mode", [("focus on billing and shop", "session"), ("all sessions", "orchestrator"),
                                       ("only billing", "session"), ("add docs to the focus", None),
                                       ("drop shop from the focus", None), ("what am I focused on?", None)])
def test_mode_intent_reads_the_focus_words(said, mode):
    """A mode is All sessions or One session: adding to or dropping from a focus never pins the session it names."""
    assert mode_intent(said, SESSIONS) == mode


# ---------- picking the sessions ----------

def test_pick_keeps_the_spoken_order():
    picked, ties = focus.pick("shop and billing", SESSIONS)
    assert [s.name for s in picked] == ["shop", "billing"] and ties == []
    picked, _ = focus.pick("docs, billing and shop", SESSIONS)
    assert [s.name for s in picked] == ["docs", "billing", "shop"]


def test_focus_on_reads_names_up_to_the_next_request():
    """"Focus on billing and tell shop to pull main": shop is told something; billing is the focus."""
    asked = focus.intent("focus on billing and tell shop to pull main", SESSIONS)
    assert asked == focus.Ask("set", "billing") and focus.pick(asked.words, SESSIONS) == ([BILLING], [])


def test_a_session_named_with_a_request_word_is_still_focused():
    go = Session("g", "go-service", "/w/g")
    assert focus.intent("focus on go service", SESSIONS + [go]) == focus.Ask("set", "go service")
    assert focus.intent("focus on billing and have shop pull main", SESSIONS) == focus.Ask("set", "billing")


@pytest.mark.parametrize("said", ["also focus on docs for now", "focus on docs too for now", "i also want to focus on docs"])
def test_also_with_focus_on_adds_whatever_follows(said):
    asked = focus.intent(said, SESSIONS)
    assert asked.action == "add" and focus.pick(asked.words, SESSIONS) == ([DOCS], [])


def test_a_hebrew_named_session_after_a_joined_and():
    hebrew = [Session("h1", "בילינג", "/w/h1"), Session("h2", "חנות", "/w/h2")]
    assert [s.name for s in focus.pick("בילינג וחנות", hebrew)[0]] == ["בילינג", "חנות"]


@pytest.mark.parametrize("said", ["all sessions?", "so all sessions?"])
def test_all_sessions_as_a_question_is_not_a_clear(said):
    assert focus.intent(said, SESSIONS) is None


def test_only_counts_a_session_by_its_whole_name():
    """A word of a session's name is everyday speech: "only billing failed" beside a failed-jobs session is news."""
    failed = Session("f", "failed-jobs", "/w/f")
    assert focus.intent("only billing failed", SESSIONS + [failed]) is None
    assert focus.intent("only failed jobs", SESSIONS + [failed]) == focus.Ask("set", "failed jobs")


def test_a_name_inside_another_is_its_own_session():
    nested = Session("bd", "billing docs", "/w/bd")
    shop2 = Session("s2", "shop-2", "/w/s2")
    assert [s.name for s in focus.pick("docs and billing docs", SESSIONS + [nested])[0]] == ["docs", "billing docs"]
    assert [s.name for s in focus.pick("shop and shop 2", SESSIONS + [shop2])[0]] == ["shop", "shop-2"]


def test_names_said_with_no_and_keep_their_order_and_a_repeat_counts_once():
    assert [s.name for s in focus.pick("docs billing", SESSIONS)[0]] == ["docs", "billing"]
    assert [s.name for s in focus.pick("billing and billing", SESSIONS)[0]] == ["billing"]


def test_a_hebrew_and_joined_to_a_name_is_read_off():
    assert [s.name for s in focus.pick("docs ובילינג", SESSIONS)[0]] == ["docs", "billing"]


def test_pick_asks_on_a_name_two_sessions_share():
    api, web = Session("a", "billing-api", "/w/a"), Session("w", "billing-web", "/w/w")
    picked, ties = focus.pick("billing and shop", [api, web, SHOP])
    assert picked == [] and [s.name for s in ties] == ["billing-api", "billing-web"]


# ---------- the change and its cap ----------

def ids(*names: str) -> list[str]:
    by_name = {v: k for k, v in NAMES.items()}
    return [by_name[n] for n in names]


def test_set_replaces_and_one_name_is_one_session():
    c = focus.change(ids("billing", "shop"), "set", ids("docs"))
    assert c.focus == ids("docs") and c.refused == ""
    assert c.line(NAMES) == "In focus: docs only."


def test_set_of_several():
    c = focus.change([], "set", ids("billing", "shop"))
    assert c.focus == ids("billing", "shop")
    assert c.line(NAMES) == "In focus: billing and shop."


def test_add_keeps_order_and_skips_a_member():
    c = focus.change(ids("billing", "shop"), "add", ids("shop", "docs"))
    assert c.focus == ids("billing", "shop", "docs") and c.added == ids("docs")
    assert c.line(NAMES) == "Added docs. In focus: billing, shop and docs."


def test_remove_down_to_one_and_to_none():
    c = focus.change(ids("billing", "shop"), "remove", ids("shop"))
    assert c.focus == ids("billing") and c.line(NAMES) == "Dropped shop. In focus: billing only."
    c = focus.change(ids("billing"), "remove", ids("billing"))
    assert c.focus == [] and c.line(NAMES) == "Dropped billing. Back to all sessions."


def test_remove_one_not_in_focus_changes_nothing():
    c = focus.change(ids("billing", "shop"), "remove", ids("docs"))
    assert c.focus == ids("billing", "shop") and c.line(NAMES) == "docs is not in focus. In focus: billing and shop."


def test_a_partly_missing_remove_says_what_was_not_in_focus():
    c = focus.change(ids("billing", "shop"), "remove", ids("shop", "docs", "harbor"))
    assert c.line(NAMES) == "Dropped shop. docs and harbor are not in focus. In focus: billing only."


def test_add_of_a_member_says_the_focus_only():
    c = focus.change(ids("billing", "shop"), "add", ids("shop"))
    assert c.focus == ids("billing", "shop") and c.line(NAMES) == "In focus: billing and shop."


def test_duplicates_count_once_and_an_unknown_change_is_refused():
    assert focus.change([], "set", ids("billing", "billing", "shop")).focus == ids("billing", "shop")
    assert focus.change(ids("billing", "shop"), "clear", []).dropped == ids("billing", "shop")
    with pytest.raises(ValueError):
        focus.change([], "explode", ids("billing"))


def test_clear():
    c = focus.change(ids("billing", "shop"), "clear", [])
    assert c.focus == [] and c.line(NAMES) == "Back to all sessions."


@pytest.mark.parametrize("action", ["set", "add"])
def test_the_cap_refuses_and_keeps_the_set(action):
    names = {f"x{i}": f"s{i}" for i in range(8)}
    current = [f"x{i}" for i in range(6)] if action == "add" else []
    asked = ["x6"] if action == "add" else [f"x{i}" for i in range(7)]
    c = focus.change(current, action, asked)
    assert c.focus == current and c.refused
    assert c.line(names) == "That would be 7. A focus holds 6: drop one first."
    assert focus.MAX == 6


def test_the_cap_is_exactly_six():
    c = focus.change([], "set", [f"x{i}" for i in range(6)])
    assert len(c.focus) == 6 and not c.refused


def test_a_name_that_is_gone_leaves_no_gap_in_the_line():
    c = focus.change(ids("billing", "shop"), "remove", ids("shop") + ["gone"])
    assert c.line({"b": "billing", "s": "shop"}) == "Dropped shop. In focus: billing only."


def test_names_in_a_line_are_cleaned():
    """A name is the only thing put into the fixed words: a control or bidi character in it is not said."""
    c = focus.change([], "set", ["x"])
    assert c.line({"x": "bil‮ling\n"}) == "In focus: billing only."


# ---------- the lines for the other changes ----------

def test_lines_for_a_session_that_left_or_joined():
    assert focus.left_line("shop", ["billing"]) == "shop left. In focus: billing only."
    assert focus.left_line("shop", []) == "Session mode ended: back to all sessions."
    assert focus.joined_line("docs", ["billing", "shop", "docs"]) == "docs joined the focus. In focus: billing, shop and docs."
    assert focus.full_line("docs") == "docs is not in focus: a focus holds 6."


def test_the_ask_line():
    assert focus.ask_line(["billing", "shop"]) == "In focus: billing and shop."
    assert focus.ask_line(["billing"]) == "In focus: billing only."
    assert focus.ask_line([]) == "All sessions: no session is in focus."


def test_shown_as():
    assert [focus.shown_as(n) for n in (0, 1, 2, 6)] == ["All sessions", "One session", "Some sessions", "Some sessions"]
    assert [focus.wire_mode(n) for n in (0, 1, 2)] == ["orchestrator", "session", "orchestrator"]
