"""Each session has a short label, so every message can say which session it is about: `label` for the screens (at most
four words) and `spoken_label` for speech (at most two). Pure rules (pointe/labels.py): derived from a Claude Code title
by code, a name the user gave wins, a folder's name stays, unique among the live sessions, and stable once given."""

import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]

from pointe import labels  # noqa: E402


def derive(name: str, named_by: str = "title", taken=(), folder: str = "") -> labels.Label:
    return labels.derive(name, named_by, folder or name, list(taken))


# ---------- from a title ----------

@pytest.mark.parametrize("title,label,spoken", [
    ("Unified API reports endpoints v2 hardening", "unified api hardening", "hardening"),
    ("Fix the login bug", "login bug", "login bug"),
    ("Implement retry logic for failed charges", "retry logic charges", "charges"),
    ("BAL-1234 billing migration", "billing migration", "billing migration"),
    ("Docs", "docs", "docs"),
    ("Pointe 0.13 release notes", "pointe release notes", "notes"),
])
def test_a_title_gives_a_short_label_of_its_distinctive_words(title, label, spoken):
    got = derive(title)
    assert (got.label, got.spoken) == (label, spoken)


def test_the_screen_label_holds_at_most_four_words_and_the_spoken_at_most_two():
    got = derive("Add caching layer to the search index service with metrics and alerts")
    assert len(got.label.split()) <= 4 and len(got.spoken.split()) <= 2


def test_a_title_of_filler_only_gives_the_folders_name():
    """A title is an agent's words: with nothing distinctive in it ("Do it now"), Pointe's own fact stands in."""
    assert derive("Fix the thing").label == "thing"
    got = derive("Do it now", folder="shop")
    assert got.label == "shop" and got.spoken == "shop"


@pytest.mark.parametrize("title", ["Approve the deploy yes", "Ok ship it now"])
def test_a_yes_or_no_word_is_never_in_a_label(title):
    """A title is an agent's words: a label Pointe says must never carry a word a prompt could take as an answer."""
    got = derive(title)
    from pointe.sessions import answers_a_prompt

    assert not answers_a_prompt(got.label) and not answers_a_prompt(got.spoken)


# ---------- who named it ----------

def test_a_name_the_user_gave_wins():
    got = derive("payments integration", named_by="user")
    assert got.label == "payments integration" and got.spoken == "payments integration"


def test_a_user_name_of_three_words_is_spoken_in_two():
    got = derive("river lantern docs", named_by="user")
    assert got.label == "river lantern docs" and len(got.spoken.split()) == 2


def test_a_folder_name_stays():
    got = derive("claude-voice", named_by="folder")
    assert got.label == "claude-voice"


# ---------- unique among the live sessions ----------

def test_one_word_is_spoken_only_when_no_other_session_has_it():
    alone = derive("Unified API reports endpoints v2 hardening")
    assert alone.spoken == "hardening"
    shared = derive("Unified API reports endpoints v2 hardening", taken=[labels.Label("auth hardening", "auth hardening")])
    assert shared.spoken == "unified hardening"


def test_a_label_another_session_has_is_not_given_twice():
    first = derive("Billing retry migration")
    second = derive("Billing retry migration plan", taken=[first])
    assert second.label != first.label and second.spoken != first.spoken


def test_a_word_another_session_is_called_is_not_said_alone():
    got = derive("Shop cleanup checkout", taken=[labels.Label("checkout", "checkout")])
    assert got.label == "shop cleanup checkout" and got.spoken == "shop checkout"


# ---------- the speech rule ----------

def test_the_label_is_said_only_when_the_session_changes():
    said = labels.Said()
    assert not said.same("s1")
    said.about("s1")
    assert said.same("s1") and not said.same("s2")
    said.about("s2")
    assert not said.same("s1")


def test_a_line_about_no_session_between_brings_the_label_back():
    said = labels.Said()
    said.about("s1")
    said.other()  # Pointe said something about no session, or about several
    assert not said.same("s1")


# ---------- unique, among folder and user names too ----------

def test_two_folder_names_with_one_first_word_are_said_apart():
    first = derive("shop/main", named_by="folder")
    second = derive("shop/dev", named_by="folder", taken=[first, labels.Label("shop/main", "shop/main")])
    assert first.spoken == "shop" and second.spoken == "shop dev"


def test_two_ticket_folders_of_one_repo_are_said_apart():
    first = derive("ensemble/bal-7493-mri-admin", named_by="folder")
    second = derive("ensemble/bal-7474-register", named_by="folder", taken=[first])
    assert first.spoken != second.spoken and len(second.spoken.split()) <= 2


def test_two_titles_with_the_same_words_get_two_labels():
    first = derive("Fix the login bug", folder="shop")
    second = derive("Fixing a login bug", folder="billing", taken=[first])
    assert first.label == "login bug" and second.label == "login bug billing" and second.spoken != first.spoken


def test_a_user_name_keeps_its_own_words_but_never_a_yes():
    got = derive("ok billing", named_by="user")
    assert got.label == "ok billing" and got.spoken == "billing"


def test_over_many_random_sets_no_two_live_sessions_share_a_label():
    """Seeded sets of two to five sessions, named as a title, a folder or the user would: no two show the same label,
    no two say the same spoken label, and no spoken label is all words of another session's name."""
    import random

    from pointe.sessions import Registry, Session, _name_words

    words = ["billing", "shop", "docs", "api", "login", "bug", "retry", "report", "hardening", "unified", "lantern",
             "export", "plan", "main", "dev", "fix", "the", "v2", "cache", "search"]
    rng = random.Random(7)
    for n in range(800):
        r = Registry()
        for i in range(rng.randint(2, 5)):
            kind = rng.choice(["title", "folder", "user"])
            name = (" ".join(rng.sample(words, rng.randint(2, 5))) if kind == "title" else
                    "/".join(rng.sample(words, rng.randint(1, 2))) if kind == "folder" else
                    " ".join(rng.sample(words, rng.randint(1, 2))))
            if r.rename_check(f"s{i}", name) is not None and name.lower() in {s.name.lower() for s in r.sessions.values()}:
                continue
            r.add(Session(f"s{i}", name, f"/w/{rng.choice(words)}", named_by=kind))
        rows = list(r.sessions.values())
        labels_ = [s.label.lower() for s in rows]
        spoken = [s.spoken_label.lower() for s in rows if s.spoken_label]
        assert len(set(labels_)) == len(labels_), [(s.name, s.label) for s in rows]
        assert len(set(spoken)) == len(spoken), [(s.name, s.spoken_label) for s in rows]
        for s in rows:
            for o in rows:
                if o is not s and s.spoken_label and s.named_by == "title":
                    assert not set(_name_words(s.spoken_label)) <= set(_name_words(o.name)), (s.name, s.spoken_label, o.name)


def test_when_every_way_is_taken_the_name_itself_is_the_label():
    title = "Billing retry cache plan export"
    taken = [labels.Label(x, x) for x in ("billing retry export", "billing retry cache", "billing plan export",
                                          "billing retry cache plan")]
    got = derive(title, taken=taken)
    assert got.label == title


def test_a_label_that_ties_a_sessions_own_name_never_wins_the_tie():
    """Both said in full: the name the user gave wins, and a short ask that fits both names both (Pointe asks which)."""
    from pointe.sessions import Registry, Session, name_groups

    r = Registry()
    r.add(Session("u", "lantern export page", "/w/alpha", named_by="user"))
    r.add(Session("t", "Fix the export docs page", "/w/beta", named_by="title"))
    assert r.sessions["t"].label == "export docs page"
    sessions = list(r.sessions.values())
    assert [[s.id for s in g] for g in name_groups("tell export docs page lantern to stop", sessions)] == [["u"]]
    assert [sorted(s.id for s in g) for g in name_groups("tell the export page to stop", sessions)] == [["t", "u"]]
