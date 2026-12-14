"""A spoken request reaches one session unless the user's words clearly say more, and a session ruled out is left out.

When the words were unclear, requests reached sessions nobody asked for: "don't send it to remote" sent it to remote,
"okay, deploy remote" sent it to both deploy and remote, "the deploy, go ahead" took it from the session the voice
chose, and "everyone but remote" included remote. A correction re-sent the last request with no check even when the
voice's call did not name the session. Now Pointe asks when it is not clear.

uv run pytest -q tests/test_one_session_unless_the_user_says_more.py
"""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, no_classifier, open_gates, record_dispatch  # noqa: E402,F401

NAMES = ("test", "billing", "remote", "review", "deploy", "docs", "payroll archive", "worker 2")
REQUEST = "Delete the old migration files."


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _sessions(d, monkeypatch, mode="orchestrator"):  # noqa: F811
    add(d, "lantern", "lantern", named_by="user")
    for n in NAMES:
        add(d, n.replace(" ", "-"), n, named_by="user")
    d.REGISTRY.mode = mode
    d.REGISTRY.active_id = "billing" if mode == "session" else "lantern"
    no_classifier(d, monkeypatch)
    return record_dispatch(d, monkeypatch)


NEGATED = ["Don't send it to remote.", "Never send this to remote.", "Do not send that to remote.",
           "Don't forward it to remote.", "Don't switch to remote."]


@pytest.mark.parametrize("said", NEGATED)
@pytest.mark.parametrize("mode", ["orchestrator", "session"])
def test_a_send_said_not_to_happen_never_goes_there(d, monkeypatch, said, mode):  # noqa: F811
    sent = _sessions(d, monkeypatch, mode)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", "billing")
    assert "remote" not in [name for name, _ in sent], (said, result)
    assert d.REGISTRY.active.name == ("billing" if mode == "session" else "lantern"), (said, result)


JOINED = ["Okay, deploy remote.", "Send it to remote and docs.",
          "Review docs, go ahead.", "Remote, docs, pull main.", "Remote and billing, pull main."]


@pytest.mark.parametrize("said", JOINED)
def test_two_names_said_together_are_asked_about_never_both_sent(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Pull main.", "billing")
    assert len({name for name, _ in sent}) <= 1, (said, result)
    assert not sent or "ask" not in result, (said, result)


@pytest.mark.parametrize("said", ["Tell remote and review both to pull main.", "Remote and review, both pull main.",
                                  "Tell remote and billing to pull main."])
def test_both_or_tell_x_and_y_still_reaches_each(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Pull main.")
    want = {"remote", "billing"} if "billing" in said else {"remote", "review"}
    assert {name for name, _ in sent} == want, (said, result)


def test_one_request_each_in_its_own_clause_is_not_asked_about(d, monkeypatch):  # noqa: F811
    """"Tell remote to A and review to B": the voice sends each its own request; neither is a name said together."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell remote to pull main and review to run the tests.")
    result = _send(d, "Pull main.", "remote")
    assert result.get("sent_to") == ["remote"] and [name for name, _ in sent] == ["remote"], result


@pytest.mark.parametrize("said", ["The deploy, go ahead.", "The test, again.", "The docs, update them.",
                                  "Payroll, check the export.", "Remote, the branch is behind.",
                                  "The remote, it is behind."])
@pytest.mark.parametrize("mode", ["orchestrator", "session"])
def test_a_name_first_says_whom_only_as_a_whole_name_before_a_request(d, monkeypatch, said, mode):  # noqa: F811
    sent = _sessions(d, monkeypatch, mode)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "billing")
    assert [name for name, _ in sent] in ([], ["billing"]), (said, result)
    assert d.REGISTRY.active.name == ("billing" if mode == "session" else "lantern"), (said, result)


@pytest.mark.parametrize("said", ["The remote, push the branch.", "Payroll archive, check the export."])
def test_a_whole_name_first_then_a_request_still_says_whom(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "billing")
    assert [name for name, _ in sent] == [said.split(",")[0].lower().removeprefix("the ")], (said, result)


@pytest.mark.parametrize("said", ["Everyone but remote, pull main.", "Tell everyone but remote to pull main.",
                                  "Everyone except remote, pull main.", "All of you but remote, pull main."])
def test_everyone_but_a_session_leaves_it_out(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    _send(d, "Pull main.")
    got = {name for name, _ in sent}
    assert "remote" not in got and len(got) == len(NAMES), (said, got)


@pytest.mark.parametrize("said, out", [
    ("Everyone but remote and billing, pull main.", {"remote", "billing"}),
    ("Tell everyone but remote and billing to pull main.", {"remote", "billing"}),
    ("Everyone except remote, billing, pull main.", {"remote", "billing"}),
    ("Everyone except remote, billing and docs, pull main.", {"remote", "billing", "docs"}),
    ("All of you but remote and the billing session, pull main.", {"remote", "billing"}),
    ("Everyone except remote and payroll archive should pull main.", {"remote", "payroll archive"}),
    ("Everyone but remote, test the build.", {"remote"})])
def test_everyone_but_several_sessions_leaves_each_one_out(d, monkeypatch, said, out):  # noqa: F811
    """Every session named in the exclusion is left out, not only the first; a session whose name is the next task's
    verb ("test the build") is the work, not one more left out."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    _send(d, "Pull main.")
    got = {name for name, _ in sent}
    assert got == {"lantern", *NAMES} - out, (said, got)


def _sent_to_remote(d, monkeypatch):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell remote to delete the old migration files.")
    assert _send(d, REQUEST, "remote")["sent_to"] == ["remote"]
    time.sleep(0.02)
    sent.clear()
    return sent


@pytest.mark.parametrize("words", ["No, billing.", "Billing.", "Review.", "I meant billing.", "Test."])
def test_a_correction_the_voice_does_not_aim_is_checked(d, monkeypatch, words):  # noqa: F811
    """The voice's call names no session: the words alone never re-send a request unchecked."""
    sent = _sent_to_remote(d, monkeypatch)
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    result = _send(d, REQUEST)
    assert "sent_to" not in result and sent == [], (words, result)


@pytest.mark.parametrize("words,name", [("No, billing.", "billing"), ("Review.", "review")])
def test_a_correction_the_voice_aims_there_too_is_re_sent(d, monkeypatch, words, name):  # noqa: F811
    sent = _sent_to_remote(d, monkeypatch)
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    assert _send(d, REQUEST, name).get("sent_to") == [name], words
    assert sent == [(name, REQUEST)], words



@pytest.mark.parametrize("said,name", [("But tell remote to pull main.", "remote"),
                                       ("Yes, but send it to remote.", "remote"),
                                       ("Not now, but tell billing to run it.", "billing"),
                                       ("But billing, check the export.", "billing"),
                                       ("Leave it to remote.", "remote"),
                                       ("No not that send it to remote.", "remote"),
                                       ("Remote, I need you to pull main.", "remote"),
                                       ("Remote, is the branch pushed?", "remote"),
                                       ("Billing, we need to fix the export.", "billing"),
                                       ("Worker two, check the export.", "worker 2")])
def test_an_address_after_but_or_a_remark_still_says_whom(d, monkeypatch, said, name):  # noqa: F811
    """A "but" is no negation outside "everyone but X", and "I", "we" or a question after "X," still speak to X."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.")
    assert [n for n, _ in sent] == [name], (said, result)


@pytest.mark.parametrize("said", ["Tell remote, billing and payroll archive to pull main.",
                                  "Tell the remote and the billing session to pull main.",
                                  "Tell remote and billing sessions to pull main."])
def test_tell_and_a_list_of_names_reaches_each(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Pull main.")
    want = {"remote", "billing", "payroll archive"} if "payroll" in said else {"remote", "billing"}
    assert {n for n, _ in sent} == want, (said, result)


@pytest.mark.parametrize("said", ["Tell remote, test and deploy to staging.", "Tell remote, deploy to staging.",
                                  "Tell remote, review docs and test to be safe.", "Get remote, test and deploy to staging."])
def test_a_tell_list_with_a_name_that_is_also_the_work_is_asked(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Deploy to staging.")
    assert len({n for n, _ in sent}) <= 1, (said, result)


@pytest.mark.parametrize("said", ["Let's not send it to remote, send it to billing.",
                                  "You should not send that to remote, send it to billing.",
                                  "No need to send it to remote, billing can do it.",
                                  "We don't need to switch to remote, stay on billing.",
                                  "Don't have to send it to remote, ask billing."])
def test_a_send_ruled_out_in_other_words_never_goes_there(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.")
    assert "remote" not in [n for n, _ in sent], (said, result)


@pytest.mark.parametrize("said", ["Billing, that was the wrong one, sorry.", "Remote, he broke main. Add a changelog entry.",
                                  "Remote, that is done. Now add a changelog entry.", "Remote, they said it's fine."])
def test_a_remark_after_a_name_does_not_take_it_from_the_voices_choice(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Add a changelog entry.", "lantern")
    assert [n for n, _ in sent] in ([], ["lantern"]), (said, result)


@pytest.mark.parametrize("said", ["Everyone, review this but test it first.", "Everyone, don't test yet."])
def test_a_broadcast_that_mentions_a_session_as_work_is_sent_to_all_or_asked(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    _send(d, "Review this.")
    assert len({n for n, _ in sent}) in (0, len(NAMES) + 1), (said, sent)


@pytest.mark.parametrize("said", ["Everyone, pull main, but remote should wait.",
                                  "Tell everyone to pull main, but remote should wait.",
                                  "Everyone, pull main, but payroll archive should wait.",
                                  "Everyone, pull main, but the remote session should wait.",
                                  "Everyone, pull main, but remote and billing should wait."])
def test_a_broadcast_with_a_but_about_a_session_is_asked(d, monkeypatch, said):  # noqa: F811
    """Whether "but X ..." leaves X out or asks X for more is not clear from the words: asked, never sent to all."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Pull main.")
    assert sent == [], (said, result)


@pytest.mark.parametrize("said", ["Why not send it to remote?", "Why not go to remote?", "If not send it to remote.",
                                  "Never mind, send it to remote.", "Not now, send it to remote."])
def test_a_send_suggested_after_a_not_still_goes_there(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.")
    assert [n for n, _ in sent] in ([], ["remote"]), (said, result)
    assert "lantern" not in [n for n, _ in sent], (said, result)


@pytest.mark.parametrize("said", ["Tell them all but remote to pull main.", "Ask them all but remote to pull main.",
                                  "Shouldn't send it to remote, send it to billing.",
                                  "Ask remote, review the docs to be sure.", "Don't send it to remote."])
def test_a_session_ruled_out_or_a_second_name_is_asked_never_sent_elsewhere(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Pull main.")
    got = {n for n, _ in sent}
    everyone_else = {"lantern", *NAMES} - {"remote"}
    allowed = [set(), {"remote"}] if said.startswith("Ask remote,") else [set(), everyone_else] if " all but " in said \
        else [set(), {"billing"}] if "billing" in said else [set()]
    assert got in allowed, (said, result)


@pytest.mark.parametrize("words", ["Why not send it to remote?", "Why not go to remote?"])
def test_a_why_not_about_where_it_went_is_no_objection_to_it(d, monkeypatch, words):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell remote to delete the old migration files.")
    assert _send(d, REQUEST, "billing").get("sent_to") == ["remote"]
    time.sleep(0.02)
    sent.clear()
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    result = _send(d, REQUEST, "billing")
    assert "billing" not in [n for n, _ in sent], (words, result)


def test_the_question_for_two_names_said_together_names_them(d, monkeypatch):  # noqa: F811
    _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Okay, deploy remote.")
    result = _send(d, "Deploy.")
    assert "deploy" in result["error"] and "remote" in result["error"], result


@pytest.mark.parametrize("words", ["But remote is the right one.", "Okay but remote first.", "Yes but remote too."])
def test_a_but_about_where_it_went_is_no_objection_to_it(d, monkeypatch, words):  # noqa: F811
    """The voice aimed it at billing, it went to remote, and the user says remote was right: nothing is re-sent."""
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell remote to delete the old migration files.")
    assert _send(d, REQUEST, "billing").get("sent_to") == ["remote"]
    time.sleep(0.02)
    sent.clear()
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    result = _send(d, REQUEST, "billing")
    assert "sent_to" not in result and sent == [], (words, result)



@pytest.mark.parametrize("said,name", [("Remote, I need you to pull main.", "remote"),
                                       ("Billing, we need to fix the export.", "billing"),
                                       ("Remote, is the branch pushed?", "remote"),
                                       ("Remote, this needs a rebase.", "remote")])
def test_a_whole_name_first_says_whom_against_the_voices_choice(d, monkeypatch, said, name):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "lantern")
    assert [n for n, _ in sent] == [name], (said, result)



def test_thats_all_is_no_exclusion(d, monkeypatch):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, "That's all but tell remote to pull main.")
    result = _send(d, "Pull main.")
    assert [n for n, _ in sent] == ["remote"], result



@pytest.mark.parametrize("said", ["I would not send it to remote, send it to billing.",
                                  "Better not send it to remote, send it to billing.",
                                  "I'd rather not send it to remote, send it to billing.",
                                  "Not send it to remote, send it to billing."])
@pytest.mark.parametrize("brain", [None, "lantern", "remote"])
@pytest.mark.parametrize("mode", ["orchestrator", "session"])
def test_two_sessions_each_told_in_one_breath_are_asked_whatever_the_voice_picks(d, monkeypatch, said, brain, mode):  # noqa: F811
    """Whether "would not ... remote, ... billing" rules remote out is not clear from the words: never sent to remote."""
    sent = _sessions(d, monkeypatch, mode)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Push the branch.", brain)
    assert "remote" not in [n for n, _ in sent], (said, brain, result)
    assert d.REGISTRY.active.name != "remote", (said, brain, result)


@pytest.mark.parametrize("said", ["Skip the docs for now.", "Do not deploy yet.", "Never test in production.",
                                  "Leave the docs alone."])
def test_an_everyday_negation_of_the_work_stays_with_the_voices_choice(d, monkeypatch, said):  # noqa: F811
    sent = _sessions(d, monkeypatch)
    open_gates(d, monkeypatch, said)
    result = _send(d, "Do what the user described.", "lantern")
    assert [n for n, _ in sent] == ["lantern"], (said, result)
