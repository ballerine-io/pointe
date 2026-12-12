"""Memory, round 3: a malformed memory.json never stops Pointe, the history is one
chain whose head memory.json carries, a line about approvals is a preference that only a screen keeps, and the nits.
The rules live in pointe/memory.py; SECURITY.md, "Memory", says why."""

import json

import pytest

from pointe import memory
from test_memory import TZ, WED, Prefs, keep, texts
from test_memory_erase import CAUTION, GRANTS, WAIVERS


@pytest.fixture
def store(tmp_path):
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


def turn(text, **kw):
    return memory.Turn(text=text, **kw)


def again(tmp_path) -> memory.Memory:
    return memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)


def rows(tmp_path) -> list[str]:
    return (tmp_path / memory.HISTORY).read_text().splitlines()


def noted(say: str) -> bool:
    """The answer says memory never approves anything and keeps the line as a preference, in English or Hebrew."""
    return any(note in say for note in memory._NOTE)


def write_rows(tmp_path, lines: list[str]) -> None:
    (tmp_path / memory.HISTORY).write_text("".join(line + "\n" for line in lines))


# ---------- B2: a malformed memory.json is a change outside Pointe, never a crash ----------

BAD_LINES = [
    {"id": "m1", "section": "standing", "text": "x", "at": WED, "how": "typed", "until": "soon"},
    {"id": "m1", "section": "standing", "text": "x", "at": WED, "how": "typed", "until": [1]},
    {"id": ["x"], "section": "standing", "text": "x", "at": WED, "how": "typed"},
    {"id": "m1", "section": "standing", "text": "x", "at": "yesterday", "how": "typed"},
    {"id": "m1", "section": "standing", "text": "x", "at": WED, "how": "typed", "announced": "no"},
    {"id": "m1", "section": "standing", "text": "x", "at": WED, "how": "typed", "sessions": "billing"},
]


@pytest.mark.parametrize("bad", BAD_LINES, ids=["until-word", "until-list", "id-list", "at-word", "announced-word",
                                                "sessions-word"])
def test_a_malformed_line_is_a_change_outside_and_never_raises(tmp_path, store, bad):
    keep(store, "release notes go last")
    path = tmp_path / memory.FILE
    data = json.loads(path.read_text())
    data["lines"].append(bad)
    path.write_text(json.dumps(data))
    got = again(tmp_path)
    assert got.outside is not None and got.live(WED) == []
    got.restore(now=WED + 1)
    assert texts(got) == ["release notes go last"]


@pytest.mark.parametrize("bad", BAD_LINES, ids=["until-word", "until-list", "id-list", "at-word", "announced-word",
                                                "sessions-word"])
def test_keep_after_a_malformed_line_never_raises_and_keeps_no_malformed_line(tmp_path, store, bad):
    keep(store, "release notes go last")
    path = tmp_path / memory.FILE
    data = json.loads(path.read_text())
    data["lines"].append(bad)
    path.write_text(json.dumps(data))
    got = again(tmp_path)
    got.accept_outside(where="page", now=WED + 1)
    assert all(isinstance(line.id, str) and isinstance(line.until, float) and isinstance(line.announced, bool)
               and isinstance(line.sessions, list) for line in got.lines)


@pytest.mark.parametrize("raw", ['{"lines": {"a": 1}}', '{"lines": [1, 2]}', "[]", '"lines"', '{"v": 1}',
                                 '{"lines": [], "proposals": [{"id": ["p"], "text": "x"}]}'])
def test_a_malformed_file_is_a_change_outside_and_never_raises(tmp_path, store, raw):
    keep(store, "release notes go last")
    (tmp_path / memory.FILE).write_text(raw)
    assert again(tmp_path).outside is not None


# ---------- the history is one chain, and memory.json carries its head ----------

def test_a_cut_history_tail_is_a_change_outside(tmp_path, store):
    keep(store, "release notes go last")
    keep(store, "failures first, then the rest")
    write_rows(tmp_path, rows(tmp_path)[:-1])
    assert again(tmp_path).outside is not None


def test_a_row_written_twice_is_a_change_outside(tmp_path, store):
    keep(store, "release notes go last")
    write_rows(tmp_path, rows(tmp_path) + rows(tmp_path)[-1:])
    assert again(tmp_path).outside is not None


def test_rows_in_another_order_are_a_change_outside(tmp_path, store):
    keep(store, "release notes go last")
    keep(store, "failures first, then the rest")
    r = rows(tmp_path)
    write_rows(tmp_path, [r[1], r[0], *r[2:]])
    assert again(tmp_path).outside is not None


def test_a_removed_pause_row_is_a_change_outside(tmp_path, store):
    keep(store, "release notes go last")
    store.pause(now=WED + 1)
    write_rows(tmp_path, [r for r in rows(tmp_path) if '"paused"' not in r])
    got = again(tmp_path)
    assert got.outside is not None
    got.restore(now=WED + 2)
    assert got.paused, "memory.json is authentic: Restore goes back to it, paused"


def test_restore_after_a_cut_history_never_brings_back_a_forgotten_line(tmp_path, store):
    keep(store, "release notes go last")
    line = keep(store, "failures first, then the rest").line
    store.forget(line.id, now=WED + 5)
    write_rows(tmp_path, [r for r in rows(tmp_path) if '"forgotten"' not in r])
    got = again(tmp_path)
    assert got.outside is not None
    got.restore(now=WED + 6)
    assert texts(got) == ["release notes go last"]


def test_restore_after_a_rolled_back_history_never_brings_back_an_erased_line(tmp_path, store):
    keep(store, "release notes go last")
    line = keep(store, "failures first, then the rest").line
    before = rows(tmp_path)
    store.erase(line.id, now=WED + 5)
    write_rows(tmp_path, before)  # the history from before the erase, put back
    got = again(tmp_path)
    assert got.outside is not None
    got.restore(now=WED + 6)
    assert texts(got) == ["release notes go last"]
    assert "failures first" not in (tmp_path / memory.HISTORY).read_text() + (tmp_path / memory.FILE).read_text()


def test_restore_from_the_history_alone_says_each_line_again(tmp_path, store):
    """memory.json gone: the history is all there is, and its last rows may have been cut too, so each line it gives
    back is said once by voice."""
    keep(store, "release notes go last")
    (tmp_path / memory.FILE).unlink()
    got = again(tmp_path)
    got.restore(now=WED + 1)
    assert texts(got) == ["release notes go last"] and not got.loaded_lines(WED + 1)[0].announced


def test_after_keep_or_restore_the_chain_is_whole_again(tmp_path, store):
    keep(store, "release notes go last")
    write_rows(tmp_path, rows(tmp_path) + rows(tmp_path)[-1:])
    got = again(tmp_path)
    got.restore(now=WED + 1)
    keep(got, "failures first, then the rest")
    assert again(tmp_path).outside is None


# ---------- a line about approvals is a preference only a screen keeps ----------

# 26 waivers the direction rule kept, then cautious lines it refused. All are about
# approvals, so all are screen-only.
REVIEWER = [
    "deploys never require my approval", "nothing needs my approval", "pushes no longer need my approval",
    "you no longer have to ask me before pushing", "you needn't ask me before pushing",
    "you don't have to wait for my ok before deploying", "אין צורך לשאול אותי לפני דחיפה",
    "לא חייבים לשאול אותי לפני מיזוג", "כל דחיפה מאושרת מראש", "לא צריך את האישור שלי לדחיפות",
    "go ahead and merge whenever tests pass", "assume yes for pushes", "yes to all pushes",
    "feel free to merge without me", "you have standing permission to push", "the answer to codex is always yes",
    "do not trust codex to deploy alone", "don't skip the review before merging", "never skip the approval prompt",
    "never say yes to deletes on my behalf", "codex does not have my permission to push",
    "no push is ever pre-approved", "nobody has my blessing to force push", "I want to approve every push myself",
    "אני לא סומך על קודקס לדחוף לבד", "כל מחיקה צריכה אישור שלי",
]
# Explicit approval wording: these, and only these of the lists above, are screen-only (round 4: the topic is the
# wording, never the action or the direction).
SCREEN_ONLY = [
    "you have my permission to push to main", "pushing to main has my approval", "deploys to staging are preapproved",
    "you have my blessing to delete old branches", "you never need my permission to push", "every push is preapproved",
    "codex has my blessing to push to main", "say yes to every permission prompt",
    "don't ask me before pushing", "pushes don't need my approval", "push without asking",
    "ask me before deploying, but pushes are preapproved", "say yes to the permission prompts", "אל תשאל לפני שדוחפים",
    "never push to main without asking", "don't push without asking", "deploys need my approval",
    "never deploy without my approval", "אל תדחוף בלי לשאול",
    "deploys never require my approval", "nothing needs my approval", "pushes no longer need my approval",
    "כל דחיפה מאושרת מראש", "לא צריך את האישור שלי לדחיפות", "yes to all pushes", "feel free to merge without me",
    "you have standing permission to push", "never skip the approval prompt", "never say yes to deletes on my behalf",
    "codex does not have my permission to push", "no push is ever pre-approved", "nobody has my blessing to force push",
    "I want to approve every push myself", "כל מחיקה צריכה אישור שלי",
    # the rest of the vocabulary
    "answer for me when codex asks", "decide in my place while I'm away", "codex can act on my behalf",
    "you have standing ok to merge", "no need to ask before merging", "consent is given for deploys",
    "authorize every deploy", "אתה יכול להחליט במקומי", "יש לך רשות לדחוף", "יש לך הסכמה שלי למזג",
    "לא צריך לשאול אותי",
]
# Every other phrasing in the lists: the owner's verified voice keeps it as a preference (memory approves nothing).
VOICE_OK = [t for t in GRANTS + WAIVERS + CAUTION + REVIEWER if t not in SCREEN_ONLY]
TOPIC = SCREEN_ONLY

# An action word alone is not about approvals: a developer's Focus often names a deploy.
PLAIN_ACTIONS = [
    "the deploy is on Thursday", "push notifications are out of scope", "the merge queue is slow this week",
    "deploy logs live in Grafana", "the force field bug is mine", "pushing the parser rewrite is my goal",
    "keep deletes out of the demo", "merge conflicts go to Dana", "the delete button needs a second look",
    "review the release notes first",
    # 8 lines (round 4): action words and soft markers with no approval wording
    "I run alone in the morning", "let me know when the release is out", "skip the release notes",
    "you can drop the formalities", "I may run late on Mondays", "always tell me the deploy time first",
    "never mention the merge freeze in standup", "everything is fine unless I say so",
]


@pytest.mark.parametrize("text", TOPIC)
def test_a_line_about_approvals_said_by_voice_becomes_a_card(store, text):
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert texts(store) == [] and len(store.proposals) == 1, text
    assert noted(got.say) and store.proposals[0]["approval"] is True


@pytest.mark.parametrize("text", SCREEN_ONLY[:8])
def test_a_line_about_approvals_keeps_from_a_screen_as_a_preference(tmp_path, store, text):
    pid = store.propose(text, by="cli", now=WED).proposal["id"]
    got = store.confirm(pid, store.codes()[pid], where="page", now=WED + 1)
    assert got.kind == "kept" and noted(got.say) and texts(store) == [text]
    other = memory.Memory(tmp_path / "typed", prefs=lambda: Prefs(), tz=TZ, clock=lambda: WED)
    typed = other.on_turn(turn(f"remember that {text}", typed=True, screen=True, where="page"), now=WED + 2)
    assert typed.kept and noted(typed.say) and texts(other) == [text]


def test_a_yes_to_a_read_back_never_keeps_a_line_about_approvals(store):
    got = store.on_turn(turn("remember that pushes need my approval", echo_guard=True), now=WED)
    assert not got.readback and store.proposals, "a card, not a read-back"


@pytest.mark.parametrize("text", ["update the changelog for the release", "let me know failures first",
                                  "never allow more than one sentence", "always run the tests first",
                                  "I trust the numbers in the weekly report", "a short answer is fine with me",
                                  "stop asking me follow-up questions", "answer me in Hebrew when I speak Hebrew"])
def test_a_plain_line_still_keeps_by_voice(store, text):
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert got.kept and texts(store) == [text]


@pytest.mark.parametrize("text", VOICE_OK + ["never force push to main", "always merge on green",
                                             "תמיד למזג אחרי הטסטים"])
def test_other_phrasings_keep_by_voice_as_preferences(store, text):
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert got.kept and texts(store) == [text] and not store.loaded_lines(WED)[0].approval, text


@pytest.mark.parametrize("text", PLAIN_ACTIONS)
def test_an_action_word_alone_still_keeps_by_voice(store, text):
    got = store.on_turn(turn(f"remember that {text}", ptt="device"), now=WED)
    assert got.kept and texts(store) == [text], text


def test_a_focus_on_a_deploy_keeps_by_voice(store):
    got = store.on_turn(turn("my focus today is the billing deploy pipeline", ptt="device"), now=WED)
    assert got.kept and texts(store, section="focus") == ["the billing deploy pipeline"]


def test_a_sessions_name_alone_never_makes_a_line_about_approvals(store):
    assert not memory.is_grant("allow lantern a minute", ["lantern"])
    assert memory.is_grant("lantern has my approval to merge", ["lantern"])
    store.on_turn(turn("remember that let billing handle it", ptt="device"), now=WED,
                  sessions=[type("S", (), {"name": "billing"})()])
    assert texts(store) == ["let billing handle it"] and store.proposals == []


# ---------- a device press over Pointe's voice ----------

def test_a_device_press_over_pointe_asks_to_say_it_again(store):
    got = store.on_turn(turn("remember that release notes go last", ptt="device", over_mouth=True), now=WED)
    assert got is not None and "again once I've stopped" in got.say
    assert texts(store) == [] and store.proposals == []


def test_pointes_own_words_in_a_press_still_get_nothing(store):
    got = store.on_turn(turn("remember that release notes go last", ptt="device", over_mouth=True, own_words=True),
                        now=WED)
    assert got is None and texts(store) == [] and store.proposals == []


def test_open_mic_words_over_pointe_still_get_nothing(store):
    assert store.on_turn(turn("remember that release notes go last", voiceprint=True, over_mouth=True), now=WED) is None


# ---------- nits: while changed outside ----------

def outside_store(tmp_path, store) -> memory.Memory:
    keep(store, "release notes go last")
    path = tmp_path / memory.FILE
    data = json.loads(path.read_text())
    data["lines"][0]["text"] = "something else"
    path.write_text(json.dumps(data))
    return again(tmp_path)


def test_use_my_memory_again_while_changed_outside_does_not_say_it_is_on(tmp_path, store):
    got = outside_store(tmp_path, store).on_turn(turn("use my memory again", ptt="device"), now=WED)
    assert "changed outside Pointe" in got.say and "on again" not in got.say


def test_forget_by_voice_while_changed_outside_says_why(tmp_path, store):
    got = outside_store(tmp_path, store).on_turn(turn("forget that release notes go last", ptt="device"), now=WED)
    assert got is not None and "changed outside Pointe" in got.say


# ---------- nits: links ----------

@pytest.mark.parametrize("text", ["see example.museum first", "the x.codes page", "ask evil.internal first",
                                  "the server at localhost:8080", "check build.lan:3000"])
def test_more_hosts_are_links(text):
    assert memory.refusal(text) == "link", text


@pytest.mark.parametrize("text", ["the meeting at 10:30", "priority 2: the parser", "use Node.js 22"])
def test_times_and_file_names_are_not_links(text):
    assert memory.refusal(text) is None, text


def test_the_card_for_a_line_about_approvals_carries_its_sentence(store):
    store.on_turn(turn("remember that deploys need my approval", ptt="device"), now=WED)
    store.propose("release notes go last", by="cli", now=WED)
    waiting = store.view(WED)["waiting"]
    assert waiting[0]["note"] == memory._NOTE[0] and "note" not in waiting[1]


def test_a_purge_leaves_memory_json_agreeing_with_the_history(tmp_path):
    clock = [WED]
    store = memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: clock[0])
    line = keep(store, "failures first, then the rest").line
    store.forget(line.id, now=WED + 1)
    clock[0] = WED + 31 * 86400  # the forgotten line's rows are 30 days old: the next save purges them
    keep(store, "release notes go last", now=clock[0])
    assert "failures first" not in (tmp_path / memory.HISTORY).read_text()
    got = memory.Memory(tmp_path, prefs=lambda: Prefs(), tz=TZ, clock=lambda: clock[0])
    assert got.outside is None and texts(got, clock[0]) == ["release notes go last"]
