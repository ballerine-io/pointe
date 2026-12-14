"""A word that only sounds like another session's name never takes a follow-up away from the session being talked with.

A follow-up about the session in the conversation went to another session because two ordinary words ("for some
reason ... when I tried it") were heard as two words of that session's title ("IT review notes for client"), and the
user's words outranked the brain's own choice. Another time "set up a podcast session for me" was heard as the session
called Podcast. Then the brain's correction ("why did you send it there?") was refused as a new request nobody made.

uv run pytest -q tests/test_topic_words_keep_the_thread.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, no_classifier, open_gates, record_channel, record_dispatch, verdicts, with_permission  # noqa: E402,F401,E501

from pointe.sessions import Session, name_groups  # noqa: E402

TITLE = "IT review notes for client"


def _named(said: str, *sessions: Session) -> list[list[str]]:
    return [[s.name for s in g] for g in name_groups(said, list(sessions))]


def test_function_words_of_a_title_scattered_in_a_sentence_name_nothing():
    title = Session(id="t", name=TITLE, cwd="/x", named_by="title")
    mirror = Session(id="m", name="mirror", cwd="/x", named_by="user")
    assert _named("Yes, the passwords got wiped for some reason when I tried it.", title, mirror) == []
    assert _named("I looked for it everywhere.", title, mirror) == []


def test_a_title_is_still_named_by_its_words_said_together():
    title = Session(id="t", name=TITLE, cwd="/x", named_by="title")
    mirror = Session(id="m", name="mirror", cwd="/x", named_by="user")
    assert _named("Ask the IT review one to add a summary.", title, mirror) == [[TITLE]]
    assert _named("Tell the review notes session to add a summary.", title, mirror) == [[TITLE]]
    assert _named("What did the notes for client say?", title, mirror) == [[TITLE]]


def test_a_name_made_of_small_words_is_still_named_by_them_together():
    dnt = Session(id="n", name="do-not-track", cwd="/x", named_by="user")
    mirror = Session(id="m", name="mirror", cwd="/x", named_by="user")
    assert _named("Tell do not track to build.", dnt, mirror) == [["do-not-track"]]


def test_a_kind_of_session_is_not_the_session_of_that_name():
    podcast = Session(id="p", name="Podcast", cwd="/x", named_by="title")
    growth = Session(id="g", name="growth plan", cwd="/x", named_by="user")
    assert _named("And also set up a podcast session for me so I can learn the new tools.", podcast, growth) == []
    assert _named("Make an extra podcast one later.", podcast, growth) == []
    assert _named("Tell the podcast session to add a summary.", podcast, growth) == [["Podcast"]]
    assert _named("Tell podcast to add a summary.", podcast, growth) == [["Podcast"]]


def test_a_one_word_name_of_a_small_word_is_still_named():
    it = Session(id="i", name="IT", cwd="/x", named_by="user")
    mirror = Session(id="m", name="mirror", cwd="/x", named_by="user")
    assert _named("Ask the IT session to build.", it, mirror) == [["IT"]]


def test_the_other_or_my_session_of_a_name_is_that_session():
    api = Session(id="a", name="api", cwd="/x", named_by="user")
    billing = Session(id="b", name="billing", cwd="/x", named_by="user")
    assert _named("Tell the other api session to run the tests.", api, billing) == [["api"]]
    assert _named("Ask the new billing session to add a type hint.", api, billing) == [["billing"]]
    assert _named("I have a billing session open, tell it to run the tests.", api, billing) == [["billing"]]
    assert _named("Is there a billing session? Ask it to run the tests.", api, billing) == [["billing"]]
    assert _named("There's a billing session, ask it to run the tests.", api, billing) == [["billing"]]


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _talking_with_mirror(d, monkeypatch, other: str = "security", named_by: str = "user"):  # noqa: F811
    mirror = add(d, "m", "mirror", named_by="user")
    stray = add(d, "s", other, named_by=named_by)
    d.REGISTRY.mode = "orchestrator"
    sent = record_dispatch(d, monkeypatch)
    open_gates(d, monkeypatch, "Ask mirror to compare screen sharing apps for the phone.")
    assert _send(d, "Compare screen sharing apps for the phone.", "mirror")["sent_to"] == ["mirror"]
    time.sleep(0.02)
    return mirror, stray, sent


def test_stray_title_words_leave_the_follow_up_with_the_session_talked_with(d, monkeypatch):  # noqa: F811
    mirror, title, sent = _talking_with_mirror(d, monkeypatch, TITLE, "title")
    no_classifier(d, monkeypatch, answer=mirror)
    open_gates(d, monkeypatch, "Yes, the passwords got wiped for some reason when I tried it. So I want to avoid that.")
    result = _send(d, "The old app wiped the saved passwords; avoid that.", "mirror")
    assert result.get("sent_to") == ["mirror"], result
    assert [name for name, _ in sent] == ["mirror", "mirror"]


def test_a_word_of_another_name_in_passing_keeps_the_follow_up_where_it_was(d, monkeypatch):  # noqa: F811
    """"security" is a word of what the user explains, with the brain aiming at the conversation's session."""
    for brain in ("mirror", None):
        for said in ("The old app was a security problem for my passwords, so I want to avoid that again.",
                     "I care about speed, privacy, and security.", "Our old app had no security at all."):
            mirror, security, sent = _talking_with_mirror(d, monkeypatch)
            open_gates(d, monkeypatch, said)
            if brain is None:
                d.state.brain_target = None
            result = _send(d, "Weigh this in the comparison.", brain)
            assert result.get("sent_to") == ["mirror"], (brain, said, result)
            d.REGISTRY.sessions.clear()
            d.state = d.State()


def test_a_name_that_may_be_whom_it_is_for_is_asked_never_guessed(d, monkeypatch):  # noqa: F811
    """A preposition, a sentence that starts with the name, or work handed to it ("have security check"): perhaps an
    address, perhaps not. Mirror or security is asked."""
    for said in ("There was a hole in security last time.", "Security was the issue last time.",
                 "Have security check the firewall rules.", "I want security to look at it.",
                 "Give the firewall task to security.", "Forward the summary to security.",
                 "Give more weight to security.",
                 "תשלח את התוצאות ל-security", "That one is security's job, check the firewall rules.",
                 "And what about security, is it done yet?", "Security has been a problem with the old app.",
                 "Security should be the top criterion.", "Send a notification to the security team when done.",
                 "Security needs to be the top criterion.", "Security should really be the first criterion.",
                 "Security to me is the main thing.", "security לדעתי הכי חשוב",
                 "Tell it to add battery life, and security should really count too.",
                 "Tell Claude to add battery life, and security should count too.",
                 "Security is one thing I care about.", "The old app had one security session bug.",
                 "security לא היה טוב באפליקציה הישנה"):
        mirror, security, sent = _talking_with_mirror(d, monkeypatch)
        open_gates(d, monkeypatch, said)
        result = _send(d, "Avoid anything that damaged the saved passwords last time.", "mirror")
        assert "sent_to" not in result and result.get("ask"), (said, result)
        assert "mirror" in result["ask"].lower() and "security" in result["ask"].lower()
        assert [name for name, _ in sent] == ["mirror"]
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_with_no_session_from_the_brain_a_possible_address_is_asked_too(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    open_gates(d, monkeypatch, "There was a hole in security last time, avoid that.")
    d.state.brain_target = None
    result = _send(d, "Avoid what went wrong last time.")
    assert "sent_to" not in result and "security" in result.get("ask", "").lower()


def test_a_held_session_talked_with_is_asked_about_not_passed_over(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    mirror.on_hold = True
    open_gates(d, monkeypatch, "The old app was a security problem for my passwords, so I want to avoid that again.")
    result = _send(d, "Avoid anything that damaged the saved passwords last time.", "mirror")
    assert "sent_to" not in result and [name for name, _ in sent] == ["mirror"]


def test_saying_the_sentence_again_after_which_one_still_asks(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    message = "Make security the top criterion."
    open_gates(d, monkeypatch, "I want security to be the top criterion.")
    d._remember("assistant", _send(d, message, "mirror")["ask"])
    time.sleep(0.02)
    open_gates(d, monkeypatch, "I said I want security to be the top criterion.")
    assert "sent_to" not in _send(d, message, "mirror") and [name for name, _ in sent] == ["mirror"]


def test_naming_one_in_answer_to_which_one_sends_it_there(d, monkeypatch):  # noqa: F811
    for answer, brain in (("Security.", "mirror"), ("I meant it for security, obviously.", "mirror"),
                          ("That goes to security, mirror is the topic.", None)):
        mirror, security, sent = _talking_with_mirror(d, monkeypatch)
        open_gates(d, monkeypatch, "There was a hole in security last time.")
        message = "Check what went wrong last time."
        d._remember("assistant", _send(d, message, "mirror")["ask"])
        time.sleep(0.02)
        open_gates(d, monkeypatch, answer)
        assert _send(d, message, brain).get("sent_to") == ["security"], answer
        assert [name for name, _ in sent] == ["mirror", "security"]
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_explaining_the_topic_after_which_one_is_no_answer(d, monkeypatch):  # noqa: F811
    for reply in ("No, I mean security is just the topic.", "I mean the security of the app, keep going.",
                  "No, it's for the comparison, security is just a criterion.",
                  "It's for security reasons that I'm asking, keep going."):
        mirror, security, sent = _talking_with_mirror(d, monkeypatch)
        open_gates(d, monkeypatch, "There was a hole in security last time.")
        message = "Check what went wrong last time."
        d._remember("assistant", _send(d, message, "mirror")["ask"])
        time.sleep(0.02)
        open_gates(d, monkeypatch, reply)
        assert _send(d, message, "mirror").get("sent_to") != ["security"], reply
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_asking_for_the_same_request_again_where_it_went_sends_it(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell security the saved passwords must not be touched.")
    assert _send(d, "The saved passwords must not be touched.", "security")["sent_to"] == ["security"]
    time.sleep(0.1)
    for words in ("Tell security again, it missed it.", "Tell security again, it didn't get it.",
                  "No, send it to security again."):
        time.sleep(0.1)
        open_gates(d, monkeypatch, words)
        d.state.recent_said.clear()
        d.state.recent_said.append((d.state.last_user_speech_at, words))
        assert _send(d, "The saved passwords must not be touched.", "security").get("sent_to") == ["security"], words


def test_saying_whom_it_is_for_still_moves_it(d, monkeypatch):  # noqa: F811
    """An address is the user naming a session: it goes there, whatever the brain picked."""
    for said in ("Tell security to check the firewall rules.", "Send this to security: check the firewall rules.",
                 "Check the firewall rules, security.", "Forward that to security.",
                 "The security session should check the firewall rules."):
        mirror, security, sent = _talking_with_mirror(d, monkeypatch)
        open_gates(d, monkeypatch, said)
        assert _send(d, "Check the firewall rules.", "mirror").get("sent_to") == ["security"], said
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_the_classifier_does_not_move_a_follow_up_the_brain_keeps_in_the_conversation(d, monkeypatch):  # noqa: F811
    """A session waiting on an answer takes one; but when the brain aims the words at the conversation's session, the
    classifier finding them closer to the waiting session's topic is asked, not sent there."""
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    security.open_questions = ["Should the audit cover the saved passwords?"]
    no_classifier(d, monkeypatch, answer=security)
    open_gates(d, monkeypatch, "The passwords got wiped last time, so avoid that.")
    result = _send(d, "The saved passwords got wiped last time; avoid that.", "mirror")
    assert "sent_to" not in result and [name for name, _ in sent] == ["mirror"]


def test_a_topic_word_against_a_pick_off_the_conversation_is_asked_not_guessed(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    add(d, "l", "ledger", named_by="user")
    open_gates(d, monkeypatch, "The old app was a security problem for my passwords, so I want to avoid that again.")
    result = _send(d, "The old app damaged the saved passwords; avoid that again.", "ledger")
    assert "sent_to" not in result and result.get("ask") and [name for name, _ in sent] == ["mirror"]
    assert "ledger" in result["ask"].lower() and "security" in result["ask"].lower()


def _misrouted(d, monkeypatch):  # noqa: F811
    """The brain aimed at mirror; the request went to security (a misheard name does it)."""
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell security the saved passwords must not be touched.")
    d.state.brain_target = None
    assert _send(d, "The saved passwords must not be touched.", "mirror")["sent_to"] == ["security"]
    d.state.last_aimed = "mirror"  # what the brain had aimed this send at
    time.sleep(0.02)
    return mirror, security, sent


def _correct(d, monkeypatch, words: str):  # noqa: F811
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    return _send(d, "The saved passwords must not be touched.", "mirror")


def test_an_objection_to_where_it_went_asks_and_naming_the_session_sends_it_where_the_brain_meant(d, monkeypatch):  # noqa: F811
    """The relevance check reads "why did you send it there?" as no request at all: a correction is not checked by it.
    An objection alone asks before a second copy goes anywhere (tests/test_delivery_truth.py); a name re-aims it."""
    for words in ("What? Why did you send it there?", "No no, not security.", "That wasn't meant for security.",
                  "Why did you send it to security?", "Why security?", "That's the wrong session.",
                  "That's not where I wanted it.", "No, send that to mirror.", "I meant mirror."):
        mirror, security, sent = _misrouted(d, monkeypatch)
        result = _correct(d, monkeypatch, words)
        if "mirror" in words:
            assert result.get("sent_to") == ["mirror"], (words, result)
            assert sent[-1] == ("mirror", "The saved passwords must not be touched.")
        else:
            assert "sent_to" not in result and result.get("ask") == "I sent it to security. Should it go to mirror?", (words, result)
            assert [name for name, _ in sent].count("mirror") == 1
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_an_objection_naming_where_it_went_never_sends_it_there_again(d, monkeypatch):  # noqa: F811
    for words in ("Don't send it to security!", "That wasn't meant to go to security.", "Security? No.",
                  "Why is security getting this again?", "Ugh, security again.",
                  "No, security is the wrong one.", "Why is security getting this?"):
        mirror, security, sent = _misrouted(d, monkeypatch)
        open_gates(d, monkeypatch, words, relevant=False)
        d.state.recent_said.append((d.state.last_user_speech_at, words))
        result = _send(d, "The saved passwords must not be touched.", "security")
        assert [name for name, _ in sent].count("security") == 1, (words, result)
        assert result.get("sent_to") in (None, ["mirror"]), (words, result)
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_an_objection_with_no_misroute_is_no_correction(d, monkeypatch):  # noqa: F811
    """The brain aimed it at security and it went there: "why did you send it there?" re-aims nothing on its own."""
    mirror, security, sent = _talking_with_mirror(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell security the saved passwords must not be touched.")
    assert _send(d, "The saved passwords must not be touched.", "security")["sent_to"] == ["security"]
    time.sleep(0.02)
    assert "sent_to" not in _correct(d, monkeypatch, "Why did you send it there?")


def test_an_objection_that_adds_a_task_is_no_correction(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _misrouted(d, monkeypatch)
    open_gates(d, monkeypatch, "Why did you send it there? Also delete the cache folder.", relevant=False)
    assert "sent_to" not in _send(d, "The saved passwords must not be touched. Also delete the cache folder.", "mirror")
    for words in ("The config file is not there, create it.", "I didn't mean to be rude, sorry."):
        open_gates(d, monkeypatch, words, relevant=False)
        assert "sent_to" not in _send(d, "The saved passwords must not be touched.", "mirror"), words


def test_a_late_objection_or_one_to_a_held_session_is_no_correction(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _misrouted(d, monkeypatch)
    for between in ("What is blocked on me?", "How are the tests?"):
        time.sleep(0.1)
        d.state.recent_said.append((time.time(), between))
    time.sleep(0.1)
    assert "sent_to" not in _correct(d, monkeypatch, "No, wrong one.")
    d.REGISTRY.sessions.clear()
    d.state = d.State()
    mirror, security, sent = _misrouted(d, monkeypatch)
    mirror.on_hold = True
    assert "sent_to" not in _correct(d, monkeypatch, "Why did you send it there?")
    assert [name for name, _ in sent].count("mirror") == 1


def _offered(d, monkeypatch):  # noqa: F811
    mirror, security, sent = _misrouted(d, monkeypatch)
    posts = record_channel(d, monkeypatch)
    with_permission(security, "p1")
    security.permission_since = time.time()
    result = _correct(d, monkeypatch, "No, I meant mirror.")
    assert result["sent_to"] == ["mirror"]
    assert "security" in result["say"].lower() and "ignore" in result["say"].lower()
    time.sleep(0.02)
    return security, sent, posts


def test_the_wrong_session_is_offered_a_note_not_sent_one(d, monkeypatch):  # noqa: F811
    security, sent, posts = _offered(d, monkeypatch)
    assert [name for name, _ in sent].count("security") == 1  # only the misrouted request itself
    assert verdicts(posts) == [] and security.permission_id == "p1"


def test_a_yes_to_the_offer_tells_the_wrong_session_to_ignore_it(d, monkeypatch):  # noqa: F811
    for offer, yes in (("Sent to mirror. Should I tell security to ignore it?", "Yes."),
                       ("Do you want me to tell security that it wasn't for it?", "Yes."),
                       ("Sent to mirror. Should I let security know that one wasn't for it?", "Yeah, do that."),
                       ("נשלח ל-mirror. להגיד ל-security להתעלם מזה?", "כן")):
        security, sent, posts = _offered(d, monkeypatch)
        d._remember("assistant", offer)
        open_gates(d, monkeypatch, yes, relevant=False)
        result = _send(d, "That last request was not for you; ignore it.", "security")
        assert result.get("sent_to") == ["security"], (offer, result)
        to_security = [m for name, m in sent if name == "security"]
        assert len(to_security) == 2 and "another session" in to_security[1] and "no changes" in to_security[1]
        assert verdicts(posts) == [{"request_id": "p1", "behavior": "deny"}]
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_yes_to_the_offer_reaches_a_session_named_by_its_title_or_pointed_at(d, monkeypatch):  # noqa: F811
    for offer in ("Sent to mirror. Should I tell the IT review notes session to ignore it?",
                  "Sent to mirror. IT review notes for client got it by mistake. Should I tell it to ignore that?"):
        mirror, title, sent = _talking_with_mirror(d, monkeypatch, TITLE, "title")
        open_gates(d, monkeypatch, "Tell the IT review notes session the saved passwords must not be touched.")
        d.state.brain_target = None
        assert _send(d, "The saved passwords must not be touched.", "mirror")["sent_to"] == [TITLE]
        d.state.last_aimed = "mirror"
        time.sleep(0.02)
        assert _correct(d, monkeypatch, "No, I meant mirror.")["sent_to"] == ["mirror"]
        time.sleep(0.02)
        d._remember("assistant", offer)
        open_gates(d, monkeypatch, "Yes.", relevant=False)
        assert _send(d, "That last request was not for you; ignore it.", TITLE).get("sent_to") == [TITLE], offer
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_no_yes_to_the_offer_itself_sends_the_wrong_session_nothing(d, monkeypatch):  # noqa: F811
    for last_bot, words in (("Sent to mirror. Should I tell security to ignore it?", "No, leave it."),
                            ("Sent to mirror. Should I tell security to ignore it?", "No, ignore that."),
                            ("Sent to mirror. Should I tell security to ignore it?", "Yes, and ask security to run it."),
                            ("Security asks: should it go ahead with the plan?", "Yes, go ahead."),
                            ("Security asks: should it ignore the failing test?", "Yes."),
                            ("Security wants to know: let it drop the old table?", "Yes."),
                            ("Sent to mirror. Should I tell security to ignore it?", "Yes, run the audit."),
                            ("Sent to mirror.", "Okay, thanks.")):
        security, sent, posts = _offered(d, monkeypatch)
        d._remember("assistant", last_bot)
        open_gates(d, monkeypatch, words, relevant=False)
        _send(d, "That last request was not for you; ignore it.", "security")
        assert not any("Drop my last request" in m for _, m in sent), (last_bot, words)
        assert verdicts(posts) == []
        d.REGISTRY.sessions.clear()
        d.state = d.State()
