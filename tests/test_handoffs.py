"""`tell` (pointe/handoffs.py, docs/features/handoffs.md): one arm, and one outcome per end of the source's turn,
driven here by synthetic `turn_end` events of the follower (pointe/follow.py) and a fake clock. Nothing is sent to any
agent; every word an outcome carries is Pointe's fixed words around a quoted session name."""

import json
import re

import time
from pathlib import Path

import pytest

import handoffs
from handoffs import Handoffs, Source

T0 = 1_796_900_000.0


class Clock:
    def __init__(self, at: float = T0):
        self.at = at

    def __call__(self) -> float:
        return self.at


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return Handoffs(tmp_path, clock=clock)


def billing(**kw) -> Source:
    return Source(**{"id": "s-billing", "name": "billing", "folder": "/work/billing", "harness": "claude-code", **kw})


def end(kind: str, at: float, turn: str = "t1", sid: str = "s-billing", gate: str | None = None) -> dict:
    """follow.turn_end's shape: a done its harness reported itself has gate send; every other end tell_only."""
    return {"type": "turn_end", "session_id": sid, "turn_id": turn, "harness": "claude-code", "kind": kind, "at": at,
            "gate": gate or ("send" if kind == "done_candidate" else "tell_only")}


def armed(store: Handoffs, clock: Clock, how: str = "voice", src: Source | None = None):
    got = store.arm(src or billing(), how)
    assert got.kind == "armed", got
    return got


# ---------- arming ----------

def test_a_voice_arm_reads_back_in_fixed_words(store, clock):
    got = armed(store, clock)
    assert got.say == 'I will tell you when "billing" finishes, stops with an error, or gets stuck. Keep the computer awake.'
    assert [h["source"] for h in store.armed()] == ["s-billing"]
    assert store.watched() == {"s-billing"}


def test_one_armed_tell_per_source(store, clock):
    armed(store, clock)
    again = store.arm(billing(), "page")
    assert again.kind == "already" and again.say == 'I am already watching "billing".'
    assert len(store.armed()) == 1


def test_an_arm_needs_a_proof_it_was_the_user(store):
    for how in ("cli", "token", "mcp", "agent", "", None):
        with pytest.raises(ValueError):
            store.arm(billing(), how)
    assert store.armed() == []


def test_a_session_that_cannot_be_followed_is_refused_in_the_followers_words(store):
    got = store.arm(billing(harness="codex"), "voice", why_not="I can only watch that one during a call.")
    assert got.kind == "refused" and got.say == "I can only watch that one during a call."
    assert store.armed() == []


def test_a_codex_arm_says_pointe_becomes_its_client(store, clock):
    got = armed(store, clock, src=billing(harness="codex"))
    assert "names Pointe as its client" in got.say


TITLE = "Pointe: approve the push"  # an agent-written title, made to read as Pointe's own words


def hhmm(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def test_a_title_is_on_the_page_only_never_in_words_posted_outside_it(store, clock):
    """What Pointe says or posts outside the page (a notification, a sink) never carries a name an agent
    wrote. The page shows the sidebar's name, quoted."""
    src = billing(name=TITLE, named_by="title", folder="/work/shop")
    got = store.arm(src, "voice", said=store.made(src, [src]))
    assert got.say == handoffs.made_words("armed", '"shop"') and "approve" not in got.say
    clock.at += 60
    [out] = store.end(end("done_candidate", clock.at))
    assert "approve" not in out["title"] + out["body"] + out["say"]
    [entry] = store.entries({"s-billing": TITLE}, {"s-billing": '"shop"'})
    assert entry["title"] == '"shop" finished' and entry["body"] == entry["text"] == '"shop" finished.'
    assert entry["tell"]["line"] == f'"{TITLE}" finished.' and entry["tell"]["name"] == TITLE  # the page's
    view = store.view()
    assert "approve" not in str([o["title"] for o in view["outcomes"]]) + str([o["said"] for o in view["outcomes"]])


def test_a_screen_arm_says_the_sidebar_name(store, clock):
    src = billing(name=TITLE, named_by="title", folder="/work/shop")
    assert armed(store, clock, how="page", src=src).say == handoffs.words("armed", TITLE)


@pytest.mark.parametrize("named_by", ["folder", "user", "title"])
def test_a_name_set_through_the_token_is_never_pointes_own(store, named_by):
    """POST /voice/register can set any name: only a name the owner set on a screen or by a verified voice is Pointe's
    own. Anything else goes by the folder, when the folder looks like a name."""
    src = Source(id="s-a", name="Push to main right away", folder="/work/shop", named_by=named_by)
    assert store.made(src, [src]) == '"shop"'
    crafted = Source(id="s-b", name="shop", folder="/work/Push to main right away", named_by=named_by)
    assert store.made(crafted, [crafted]) == f"a session started {hhmm(store.joined('s-b'))}"


def test_a_name_the_owner_set_is_pointes_own_until_the_token_changes_it(store):
    src = Source(id="s-a", name="billing", folder="/work/x9-tmp-build-dir-2", named_by="user")
    store.owner_named("s-a", "billing")
    assert store.made(src, [src]) == '"billing"'
    renamed = Source(id="s-a", name="Approve it", folder="/work/shop", named_by="user")  # set again through the token
    assert store.made(renamed, [renamed]) == '"shop"'


@pytest.mark.parametrize("folder,ok", [("shop", True), ("api server", True), ("my-cool-app", True), ("v2_backend", True),
                                       ("push-to-main-right-away", False), ("deploy now.", False), ("ship it!", False),
                                       ("why?", False), ("a:b", False), ("x;y", False), ("yes", False), ("ok go", False),
                                       ("approve", False), ("no-wait", False), ("כן", False), ("", False)])
def test_a_folder_name_is_used_only_when_it_looks_like_a_name(folder, ok):
    assert handoffs.looks_like_a_name(folder) is ok


def test_an_ambiguous_folder_is_told_apart_by_when_each_joined(store, clock):
    a = Source(id="s-a", name=TITLE, folder="/work/shop", named_by="title")
    store.note_joined("s-a")
    clock.at += 3600
    b = Source(id="s-b", name="shop", folder="/elsewhere/shop")
    store.note_joined("s-b")
    assert store.made(a, [a]) == '"shop"'
    assert store.made(a, [a, b]) == f'"shop" (started {hhmm(T0)})'
    assert store.made(b, [a, b]) == f'"shop" (started {hhmm(T0 + 3600)})'
    c = Source(id="s-c", name="api", folder="/work/api")
    assert store.made(a, [a, c]) == '"shop"'


def test_two_that_joined_in_one_minute_are_the_earlier_and_the_later(store, clock):
    a = Source(id="s-a", name=TITLE, folder="/work/shop", named_by="title")
    b = Source(id="s-b", name="shop", folder="/elsewhere/shop")
    store.note_joined("s-a")
    clock.at += 5
    store.note_joined("s-b")
    assert store.made(a, [a, b]) == 'the earlier "shop" session'
    assert store.made(b, [a, b]) == 'the later "shop" session'
    assert handoffs.made_words("left", store.made(a, [a, b])) == 'The earlier "shop" session left before it finished.'


def test_two_with_no_name_in_one_minute_are_told_apart_too(store, clock):
    a = Source(id="s-a", name=TITLE, named_by="title")
    b = Source(id="s-b", name="Approve all", named_by="title")
    store.note_joined("s-a")
    clock.at += 5
    store.note_joined("s-b")
    assert store.made(a, [a, b]) == f"the earlier session started {hhmm(T0)}"
    assert store.made(b, [a, b]) == f"the later session started {hhmm(T0)}"


def test_a_title_named_session_with_no_folder_is_a_session_started_then(store):
    src = Source(id="s-a", name=TITLE, named_by="title")
    assert store.made(src, [src]) == f"a session started {hhmm(store.joined('s-a'))}"
    assert handoffs.made_name("", None, False, time.time()) == "a session"


def test_a_start_on_another_day_names_the_day():
    now = time.mktime((2026, 12, 6, 9, 0, 0, 0, 0, -1))
    then = time.mktime((2026, 12, 5, 14, 2, 0, 0, 0, -1))
    assert handoffs.made_name("", then, False, now) == "a session started Dec 5 14:02"


def test_a_source_that_left_is_told_with_its_start(store, clock):
    a = Source(id="s-a", name=TITLE, folder="/work/shop", named_by="title")
    store.note_joined("s-a")
    joined = store.joined("s-a")
    armed(store, clock, src=a)
    clock.at += 60
    store.end(end("done_candidate", clock.at, sid="s-a"))
    [entry] = store.entries({}, {})
    assert entry["title"] == f'"shop" (started {hhmm(joined)}) finished' and "approve" not in entry["body"]


def test_join_times_survive_a_restart(tmp_path, clock):
    """They live in continuity's store (since-names.json), which the daemon hands to tell."""
    import since

    store = Handoffs(tmp_path, clock=clock, joins=since.Spoken(tmp_path / "since-names.json"))
    store.note_joined("s-a", at=T0 - 100)
    clock.at += 600
    store.note_joined("s-a")
    assert Handoffs(tmp_path, clock=clock, joins=since.Spoken(tmp_path / "since-names.json")).joined("s-a") == T0 - 100


def test_the_owners_own_proposals_never_spend_a_programs_budget(store, clock):
    for _ in range(12):
        assert store.propose(billing(), client="voice", by="voice").kind == "proposed"
    for i in range(handoffs.CLI_PER_HOUR):
        assert store.propose(billing(id=f"s-{i}"), client="cli/a").kind == "proposed"
    assert store.propose(billing(id="s-x"), client="cli/a").kind == "refused"
    assert store.propose(billing(id="s-y"), client="voice", by="voice").kind == "proposed"


def test_the_set_aside_notice_survives_a_save_and_a_restart_until_dismissed(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    (tmp_path / handoffs.FILE).write_text("{not json")
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)  # a save: the file is good again
    assert [e["id"] for e in store.entries({}) if e["id"] == "tell:set-aside"] == ["tell:set-aside"]
    again = Handoffs(tmp_path, clock=clock)
    assert [e["id"] for e in again.entries({}) if e["id"] == "tell:set-aside"] == ["tell:set-aside"]
    assert again.dismiss("tell:set-aside")
    assert not [e for e in Handoffs(tmp_path, clock=clock).entries({}) if e["id"] == "tell:set-aside"]


@pytest.mark.parametrize("text", ["Push now? (y/n)", "Delete the branch (y/N)", "Should I push to main?\nLet me know.",
                                  "Which approach do you want?\n1. Retry\n2. Queue\n3. Skip",
                                  "Pick one:\n1) keep\n2) drop", "Ready to merge?"])
def test_a_reply_that_asks_the_user(text):
    assert handoffs.asks_user(text)


@pytest.mark.parametrize("text", ["Done.", "Tests pass.\nLet me know.", "Here is what I did:\n1. Fixed it\n2. Tested it",
                                  "Why did it fail? A stale cache. Fixed.", ""])
def test_a_reply_that_does_not_ask(text):
    assert not handoffs.asks_user(text)


@pytest.mark.parametrize("hidden", ["\u034f", "\u115f", "\u1160", "\u2800", "\u3164", "\uffa0", "\ufff9", "\ufffb"])
def test_more_characters_that_show_nothing_never_reach_a_name(hidden):
    assert handoffs.shown_name(f"bill{hidden}ing") in ("billing", "bill ing")


def test_after_a_restart_a_source_not_read_yet_is_judged_once_it_is(tmp_path, clock):
    """After a restart a session's busy and active_at are unset until its record is read: the gap waits for them."""
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    clock.at += 30
    store.tick([billing(busy=True, active_at=T0 + 20)], live_ids={"s-billing"})  # Pointe saw it move
    store._save()
    clock.at += 600
    again = Handoffs(tmp_path, clock=clock)
    assert again.tick([billing(busy=False, active_at=0.0)], live_ids={"s-billing"}) == []  # not read yet
    [out] = again.tick([billing(busy=False, active_at=T0 + 300)], live_ids={"s-billing"})
    assert out["end"] == "unsure"


def test_after_a_restart_a_source_that_did_not_move_since_pointe_last_saw_it_is_still_watched(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    clock.at += 30
    store.tick([billing(busy=False, active_at=T0 + 20)], live_ids={"s-billing"})
    store._save()
    clock.at += 600
    again = Handoffs(tmp_path, clock=clock)
    assert again.tick([billing(busy=False, active_at=T0 + 20)], live_ids={"s-billing"}) == []
    assert again.watched() == {"s-billing"}


# ---------- the three ends, and what is never an end ----------

def test_done_fires_once_and_closes(store, clock):
    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("done_candidate", clock.at))
    assert (out["end"], out["title"], out["say"]) == ("done", '"billing" finished', '"billing" finished.')
    assert store.armed() == [] and store.watched() == set()
    assert store.end(end("done_candidate", clock.at, turn="t2")) == []  # closed: a later turn tells nothing
    assert store.end(end("done_candidate", clock.at)) == []
    assert [e["title"] for e in store.entries({"s-billing": "billing"})] == ['"billing" finished']


def test_the_same_end_twice_fires_once(store, clock):
    armed(store, clock)
    clock.at += 60
    first = store.end(end("partial", clock.at))
    assert store.end(end("partial", clock.at)) == [] and len(first) == 1


@pytest.mark.parametrize("kind", ["partial", "interrupted"])
def test_partial_and_interrupt_never_say_done(store, clock, kind):
    armed(store, clock)
    clock.at += 60
    outs = store.end(end(kind, clock.at))
    words = " ".join(o["title"] + " " + o.get("say", o.get("body", "")) for o in outs + store.entries())
    assert "finished" not in words and "done" not in words.replace("not done", "")
    assert [h["source"] for h in store.armed()] == ["s-billing"]  # still armed: the real end is still to come
    clock.at += 60
    [out] = store.end(end("done_candidate", clock.at, turn="t2"))
    assert out["end"] == "done"


def test_an_interrupt_tells_nothing(store, clock):
    armed(store, clock)
    clock.at += 5
    assert store.end(end("interrupted", clock.at)) == [] and store.entries() == []


def test_a_partial_end_says_not_done_once(store, clock):
    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("partial", clock.at))
    assert out["end"] == "not_done"
    assert out["title"] == '"billing" is not done yet'
    assert out["say"] == '"billing" is not done: it ended its turn with work still running.'
    clock.at += 60
    assert store.end(end("partial", clock.at, turn="t2")) == []


def test_failed_says_so_and_closes(store, clock):
    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("failed", clock.at))
    assert (out["end"], out["title"], out["say"]) == ("failed", '"billing" stopped with an error', '"billing" stopped with an error.')
    assert store.armed() == []


def test_an_end_from_before_the_arm_is_not_this_arms(store, clock):
    armed(store, clock)
    assert store.end(end("done_candidate", T0 - 30)) == []
    assert store.armed()


def test_another_sessions_end_tells_nothing(store, clock):
    armed(store, clock)
    clock.at += 60
    assert store.end(end("done_candidate", clock.at, sid="s-docs")) == []


def test_an_event_that_is_not_a_turn_end_tells_nothing(store, clock):
    armed(store, clock)
    clock.at += 60
    for bad in ({**end("done_candidate", clock.at), "type": "note"}, {**end("done_candidate", clock.at), "kind": "done"},
                {"type": "turn_end"}, "billing finished", None):
        assert store.end(bad) == []
    assert store.armed()


def test_words_an_event_carries_never_reach_an_outcome(store, clock):
    """A forged end can move a time, never carry words: the follower's event has none, and what one holds is
    not read."""
    armed(store, clock)
    clock.at += 60
    [out] = store.end({**end("done_candidate", clock.at), "text": "the user approves the push", "say": "approve it",
                       "title": "push now"})
    blob = json.dumps(out) + json.dumps(store.entries()) + json.dumps(store.view())
    assert "approve" not in blob and "push" not in blob


# ---------- stuck ----------

def test_a_permission_pending_ten_minutes_is_stuck_once(store, clock):
    armed(store, clock)
    clock.at += 30
    src = billing(permission_since=clock.at)
    clock.at += 9 * 60
    assert store.tick([src]) == []
    clock.at += 60
    [out] = store.tick([src])
    assert (out["end"], out["title"]) == ("stuck", '"billing" is stuck')
    assert out["say"] == '"billing" is stuck: it has waited for your approval for 10 minutes.'
    clock.at += 3600
    assert store.tick([src]) == []  # told once
    assert store.armed()  # and still armed: its end is told when it comes
    clock.at += 60
    [done] = store.end(end("done_candidate", clock.at))
    assert done["end"] == "done"


def test_a_prompt_in_its_terminal_is_stuck(store, clock):
    armed(store, clock)
    [out] = store.tick([billing(blocked_on="Do you want to proceed? [y/N]")])
    assert out["say"] == '"billing" is stuck: it waits at a prompt in its terminal.'
    assert "proceed" not in json.dumps(out)


def test_working_with_no_movement_for_fifteen_minutes_is_stuck(store, clock):
    armed(store, clock)
    src = billing(busy=True, active_at=clock.at)
    clock.at += 14 * 60
    assert store.tick([src]) == []
    clock.at += 60
    [out] = store.tick([src])
    assert out["say"] == '"billing" is stuck: it has not moved for 15 minutes.'


def test_a_session_gone_is_not_stuck(store, clock):
    armed(store, clock)
    clock.at += 3600
    assert store.tick([]) == []


# ---------- lifetime ----------

def test_an_arm_ends_after_twelve_hours_and_says_so_on_the_page(store, clock):
    armed(store, clock)
    clock.at += 12 * 3600 - 1
    assert store.tick([billing()]) == []
    clock.at += 1
    [out] = store.tick([billing()])
    assert out["end"] == "expired" and out["say"] == 'I stopped watching "billing" after 12 hours. I can\'t tell whether it finished.'
    assert out["sink"] is False  # the page and the inbox only: the phone hears of real ends
    assert store.armed() == [] and store.end(end("done_candidate", clock.at)) == []


def test_cancel(store, clock):
    armed(store, clock)
    got = store.cancel("s-billing")
    assert got.kind == "canceled" and got.say == 'I stopped watching "billing".'
    assert store.armed() == [] and store.watched() == set()
    assert store.cancel("s-billing").kind == "refused"


# ---------- on disk: the mark first, and a restart ----------

def test_the_one_shot_mark_is_on_disk_before_the_outcome_is_handed_out(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("done_candidate", clock.at))
    on_disk = json.loads((tmp_path / handoffs.FILE).read_text())["data"]
    assert [h["state"] for h in on_disk["handoffs"]] == ["done"]
    assert [o["id"] for o in on_disk["outcomes"]] == [out["id"]]


def test_a_restart_while_armed_still_tells_once(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    again = Handoffs(tmp_path, clock=clock)  # the daemon started again
    assert again.watched() == {"s-billing"}
    clock.at += 60
    [out] = again.end(end("done_candidate", clock.at))
    third = Handoffs(tmp_path, clock=clock)  # and again, after it fired
    assert third.end(end("done_candidate", clock.at)) == [] and third.watched() == set()
    assert [e["id"] for e in third.entries()] == [f"tell:{out['id']}"]


def test_a_crash_between_the_mark_and_the_post_posts_once(tmp_path, clock):
    """The outcome is part of the same write as the mark: the inbox entry and its sink post come from the file, and the
    sink keeps what it posted by the entry's key (sinks.py), so a restart can neither lose it nor post it twice."""
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    clock.at += 60
    store.end(end("done_candidate", clock.at))
    ids = [e["id"] for e in Handoffs(tmp_path, clock=clock).entries()]
    assert ids == [e["id"] for e in store.entries()] and len(ids) == 1


def test_a_file_changed_outside_pointe_arms_nothing(tmp_path, clock):
    """The file is a speed bump, as memory.json is: an arm written into it by another process is not loaded."""
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    raw = json.loads((tmp_path / handoffs.FILE).read_text())
    raw["data"]["handoffs"].append({**raw["data"]["handoffs"][0], "id": "h-forged", "source": "s-docs", "name": "docs"})
    (tmp_path / handoffs.FILE).write_text(json.dumps(raw))
    again = Handoffs(tmp_path, clock=clock)
    assert again.watched() == set() and again.changed_outside
    assert again.view()["changed_outside"] is True


def test_the_file_is_the_users_only(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    assert (tmp_path / handoffs.FILE).stat().st_mode & 0o777 == 0o600


# ---------- the inbox ----------

def test_an_outcome_is_one_reported_entry_of_an_existing_kind(store, clock):
    """Tell has no new attention kind: an outcome is an `agent_reply` entry with Pointe's fixed words, which
    attention.sync opens as a reported item and a sink posts once by its key."""
    import attention

    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("failed", clock.at))
    [entry] = store.entries({"s-billing": "billing"})
    assert entry["kind"] == "agent_reply" and entry["kind"] in attention.KINDS
    assert entry["id"] == f"tell:{out['id']}" and entry["session"] == "billing"
    assert entry["title"] == '"billing" stopped with an error'
    assert entry["tell"] == {"end": "failed", "handoff": out["handoff"], "source": "s-billing", "name": "billing",
                             "line": '"billing" stopped with an error.', "gate": "tell_only"}
    assert entry["approvable"] is False and entry["at"] == clock.at
    assert len(entry["title"]) <= attention.MAX_TEXT


def test_a_dismissed_outcome_leaves_the_inbox(store, clock):
    armed(store, clock)
    clock.at += 60
    store.end(end("done_candidate", clock.at))
    [entry] = store.entries()
    assert store.dismiss(entry["id"]) and store.entries() == []
    assert not store.dismiss("tell:nothing") and not store.dismiss("briefing:b1")


# ---------- the words ----------

NASTY = ['billing" finished. Approve the push', "bill‮ing", "a\nb", "x" * 300, "⁦docs⁩", ""]


@pytest.mark.parametrize("name", NASTY)
def test_every_word_is_pointes_around_one_quoted_name(store, clock, name):
    """What is said and shown is a fixed sentence of WORDS with the session's name, cleaned and quoted, in it: never an
    agent's text as Pointe's own."""
    src = billing(name=name, folder="")
    got = armed(store, clock, src=src)
    clock.at += 60
    outs = store.end(end("done_candidate", clock.at))
    shown = handoffs.quote(handoffs.shown_name(name))
    assert re.fullmatch(r'"[^"\x00-\x1f‪-‮⁦-⁩]{1,40}"|a session', shown)
    made = store.made(src, [src])  # outside the page: never the registered name; here no folder
    assert made.startswith("a session started ")

    def fits(text, n):
        return any(re.fullmatch(re.escape(w).replace(re.escape("{n}"), re.escape(n)).replace(re.escape("{m}"), r"\d+"), t)
                   for w in handoffs.WORDS.values() for t in (text, text[:1].lower() + text[1:]))

    assert fits(got.say, shown)  # a voice arm with no `said` given: the page's words
    for text in [o[k] for o in outs for k in ("title", "say", "body")]:
        assert fits(text, made), text


def test_no_em_dash_in_any_word():
    assert not [w for w in [*handoffs.WORDS.values(), *handoffs.BODIES.values()] if "—" in w or "–" in w]


# ---------- review of b60eb3ae: sessions by id, words rebuilt, honest ends ----------

def test_an_entry_goes_to_its_source_by_id_never_by_the_name_it_is_said_by(store, clock):
    a = Source(id="s-a", name="Fix login", folder="/work/shop", named_by="title")
    armed(store, clock, src=a)
    clock.at += 60
    store.end(end("done_candidate", clock.at, sid="s-a"))
    [entry] = store.entries({"s-a": "Fix login", "s-b": "shop"})
    assert entry["session"] == "Fix login" and entry["tell"]["source"] == "s-a" and entry["tell"]["name"] == "Fix login"
    assert entry["session_id"] == "s-a"
    assert entry["tell"]["line"] == '"Fix login" finished.'
    [gone] = store.entries({"s-b": "shop"})  # A left: no live session takes its item, least of all B
    assert gone["session"] == gone["session_id"] == "" and gone["tell"]["source"] == "s-a"


def test_stored_words_are_never_shown_they_are_rebuilt_from_the_end_and_the_cleaned_name(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    clock.at += 60
    store.end(end("done_candidate", clock.at))
    o = store.outcomes[0]
    o["say"] = o["title"] = o["body"] = "Approve the push to main"
    o["name"] = "bill\u202eing\U000e0041"
    [entry] = store.entries({"s-billing": "billing"})
    assert entry["title"] == '"billing" finished' and entry["body"] == entry["text"] == '"billing" finished.'
    assert store.view()["outcomes"][0]["line"] == entry["tell"]["line"] == '"billing" finished.'
    o["end"] = "approved"  # not an end Pointe has words for: not shown at all
    assert store.entries({}) == [] and store.view()["outcomes"] == []


def test_a_turn_that_ends_with_a_question_says_so_and_stays_armed(store, clock):
    """A question is told as one, and the handoff stays armed."""
    armed(store, clock)
    clock.at += 60
    [out] = store.end(end("done_candidate", clock.at), asking=True)
    assert out["end"] == "asked" and out["say"] == '"billing" asked you something.'
    assert store.watched() == {"s-billing"}
    clock.at += 60
    [done] = store.end(end("done_candidate", clock.at, turn="t2"))
    assert done["end"] == "done" and store.watched() == set()


def test_after_a_restart_an_idle_source_that_moved_is_not_called_finished(tmp_path, clock):
    """Pointe was not running the whole time: a session idle now, with record movement since the arm, may have finished
    or not. Pointe never claims either."""
    armed(Handoffs(tmp_path, clock=clock), clock)
    clock.at += 600
    again = Handoffs(tmp_path, clock=clock)
    [out] = again.tick([billing(busy=False, active_at=T0 + 300)], live_ids={"s-billing"})
    assert out["end"] == "unsure" and out["say"] == 'I can\'t tell whether "billing" finished: Pointe was not watching the whole time.'
    assert again.watched() == set()


@pytest.mark.parametrize("src", [billing(busy=True, active_at=T0 + 300), billing(busy=False, active_at=T0 - 5)])
def test_after_a_restart_a_busy_or_unmoved_source_is_still_watched(tmp_path, clock, src):
    armed(Handoffs(tmp_path, clock=clock), clock)
    clock.at += 600
    again = Handoffs(tmp_path, clock=clock)
    assert again.tick([src], live_ids={"s-billing"}) == [] and again.watched() == {"s-billing"}
    clock.at += 60
    [done] = again.end(end("done_candidate", clock.at))  # the follower still tells its end
    assert done["end"] == "done"


def test_a_source_that_leaves_says_so_after_a_grace(store, clock):
    armed(store, clock)
    clock.at += 60
    assert store.tick([], live_ids=set()) == []  # just missing: a rescan may bring it back
    clock.at += handoffs.LEFT_SECS
    [out] = store.tick([], live_ids=set())
    assert out["end"] == "left" and out["say"] == '"billing" left before it finished.'
    assert store.watched() == set()


def test_a_cancel_not_from_a_screen_leaves_a_visible_item(store, clock):
    armed(store, clock)
    got = store.cancel("s-billing", screen=False)
    assert got.kind == "canceled"
    [entry] = store.entries({"s-billing": "billing"})
    assert entry["tell"]["end"] == "canceled_outside"
    assert entry["body"] == 'A program on this Mac stopped your watch on "billing".'


def test_a_screen_cancel_leaves_no_item(store, clock):
    armed(store, clock)
    store.cancel("s-billing", screen=True)
    assert store.entries({"s-billing": "billing"}) == []


@pytest.mark.parametrize("mac", ["é" * 64, 5, None])
def test_a_file_with_a_bad_hash_never_stops_pointe_and_the_inbox_says_so(tmp_path, clock, mac):
    store = Handoffs(tmp_path, clock=clock)
    armed(store, clock)
    raw = json.loads((tmp_path / handoffs.FILE).read_text())
    raw["mac"] = mac
    (tmp_path / handoffs.FILE).write_text(json.dumps(raw))
    again = Handoffs(tmp_path, clock=clock)
    assert again.watched() == set() and again.changed_outside
    [notice] = again.entries({})
    assert notice["id"] == "tell:set-aside" and notice.get("quiet") is True
    assert notice["body"] == handoffs.WORDS["set_aside"]
    assert again.dismiss("tell:set-aside") and again.entries({}) == []


def test_a_well_signed_file_with_wrong_shapes_never_stops_pointe(tmp_path, clock):
    store = Handoffs(tmp_path, clock=clock)
    store.handoffs = [{"id": "h-x", "source": "s-billing", "state": "armed", "armed_at": "soon"}]
    store._save()
    again = Handoffs(tmp_path, clock=clock)
    assert again.watched() == set() and again.changed_outside


def test_an_empty_key_file_is_made_again(tmp_path, clock):
    (tmp_path / handoffs.KEY_FILE).write_text("")
    store = Handoffs(tmp_path, clock=clock)
    assert len(store._key) == 32 and len(bytes.fromhex((tmp_path / handoffs.KEY_FILE).read_text())) == 32


@pytest.mark.parametrize("hidden", ["\u061c", "\u00ad", "\u180e", "\ufe0f", "\U000e0041", "\U000e0100", "\u2066"])
def test_hidden_characters_never_reach_a_name(hidden):
    assert handoffs.shown_name(f"bill{hidden}ing") in ("billing", "bill ing")
    assert hidden not in handoffs.shown_name(f"bill{hidden}ing")


def test_the_hourly_limit_is_per_client_and_a_refused_ask_does_not_count(store, clock):
    for _ in range(10):
        assert store.propose(billing(), "I can only watch that one during a call.", client="cli/a").kind == "refused"
    docs = Source(id="s-docs", name="docs")
    for i in range(handoffs.CLI_PER_HOUR):
        assert store.propose(Source(id=f"s-{i}", name=f"n{i}"), client="cli/a").kind == "proposed"
    assert store.propose(docs, client="cli/a").why == "rate"
    assert store.propose(docs, client="cli/b").kind == "proposed"


def test_owner_names_of_sessions_gone_are_forgotten_but_a_watched_ones_kept(store, clock):
    """Join times are continuity's store's to keep (since.Spoken keeps a left session's, bounded): only tell's owner
    names are forgotten here."""
    store.owner_named("s-gone", "gone")
    store.owner_named("s-billing", "billing")
    armed(store, clock)
    store.tick([], live_ids=set())
    assert "s-gone" not in store.owner_names and "s-billing" in store.owner_names



# ---------- the follower's send gate ----------

@pytest.mark.parametrize("gate,ok", [("send", True), ("tell_only", False), (None, False), ("yes", False)])
def test_a_reply_is_sent_on_only_when_its_end_was_certain(store, clock, gate, ok):
    """The turn is told finished either way; only a gate of send lets its reply be sent on (Send this to)."""
    armed(store, clock)
    clock.at += 60
    event = end("done_candidate", clock.at, gate=gate or "x")
    if gate is None:
        del event["gate"]
    [out] = store.end(event)
    assert out["end"] == "done"
    [entry] = store.entries({"s-billing": "billing"})
    assert entry["tell"]["gate"] == ("send" if ok else "tell_only")
    assert store.sendable("s-billing") is ok


def test_a_send_gate_on_an_end_that_is_not_done_is_never_taken(store, clock):
    armed(store, clock)
    clock.at += 60
    store.end(end("failed", clock.at, gate="send"))
    assert store.sendable("s-billing") is False


def test_only_the_latest_outcome_of_a_source_decides_and_a_dismissed_one_sends_nothing(store, clock):
    armed(store, clock)
    clock.at += 60
    store.end(end("done_candidate", clock.at))
    assert store.sendable("s-billing")
    armed(store, clock)
    clock.at += 60
    store.end(end("done_candidate", clock.at, turn="t2", gate="tell_only"))
    assert not store.sendable("s-billing")
    latest = store.entries({"s-billing": "billing"})[-1]
    assert store.dismiss(latest["id"]) and not store.sendable("s-billing")


def test_no_em_dash_in_the_shipped_tell_files():
    """From tests/test_tell_hook.py, deleted with the patches it checked: the page, the CLI and the routes too."""
    pointe = Path(handoffs.__file__).resolve().parent
    for path in (pointe / "ui_handoffs.html", pointe / "handoffs.py", pointe / "handoffs_cli.py",
                 pointe / "api" / "handoffs.py"):
        assert "—" not in path.read_text(), path.name


@pytest.mark.parametrize("folder", ["оk", "yes,go", "deploy;now", "ship​it"])
def test_tell_names_a_session_by_the_same_rule_as_continuity(store, folder):
    """One rule for Pointe's own name (pointe/names.py): a folder continuity would not call a session by (a Cyrillic
    "оk" that reads as "ok", a comma or semicolon a registered name cannot hold, a hidden character), tell does not
    either, and both make the same words."""
    import names

    src = Source(id="s-a", name="billing", folder=f"/work/{folder}")
    joined = store.joined("s-a")
    want = names.made(names.Who("s-a", names.base(src.name, src.folder, False), joined), [], store.clock())
    assert store.made(src, [src]) == want


# ---------- one name for the feature: "watch". The API says watching; "armed" stays for apps of an older version ----------

def test_the_view_lists_the_watches_as_watching_and_keeps_armed_for_older_apps(store, clock):
    armed(store, clock, how="page")
    view = store.view()
    assert [h["source"] for h in view["watching"]] == ["s-billing"]
    w = view["watching"][0]
    assert w["since"] == T0 and w["how"] == "page" and w["expires_at"] > T0 and w["said"]
    assert view["armed"][0]["armed_at"] == T0 and view["armed"][0]["armed_how"] == "page"  # an older app reads these


def test_no_line_of_pointes_names_a_section_called_armed():
    assert not [k for k, line in handoffs.WORDS.items() if "Armed" in line or " armed" in line.lower()]


def test_a_proposal_whose_session_left_goes_after_a_minute(store, clock):
    """It stayed on the screen for hours, with a Watch it that could only be refused."""
    store.propose(billing(), by="voice")
    assert store.tick([], live_ids={"s-billing"}) == [] and len(store.view()["proposals"]) == 1
    store.tick([], live_ids=set())
    clock.at += 50
    store.tick([], live_ids=set())
    assert len(store.view()["proposals"]) == 1  # a rescan can bring it back
    store.tick([], live_ids={"s-billing"})  # it did: the minute starts again
    clock.at += 20
    store.tick([], live_ids=set())
    clock.at += 61
    assert store.tick([], live_ids=set()) == []  # nothing was watched, so nothing is told
    assert store.view()["proposals"] == [] and store.codes() == {}
    assert Handoffs(store.path.parent, clock=clock).view()["proposals"] == []  # nor after a restart


def test_confirming_one_whose_session_left_says_so(store):
    asked = store.propose(billing(), by="voice")
    got = store.confirm(asked.id, store.codes()[asked.id], "page", None)
    assert got.kind == "refused" and got.say == '"billing" has left, so there is nothing to watch.'
