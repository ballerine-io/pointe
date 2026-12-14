"""Only what was delivered is recorded and said as delivered.

A send that reaches some of its sessions changes only those sessions' state (what they were asked, their open
questions, the night's ledger, where the last request went), and the reply names the ones it did not reach. A
withdrawal that does not arrive is said as not arrived. An objection to where a request went that names no session
("why did you send it there?") asks before the request goes anywhere a second time.

uv run pytest -q tests/test_delivery_truth.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, open_gates, record_channel, verdicts, with_permission  # noqa: E402,F401

from pointe import nightshift  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_relay_tool(d, monkeypatch):  # noqa: F811
    """Without relay_reply among the brain's tools, as another test may leave it: with it, "send it to mirror" after
    another session's name reads as passing that session's reply on (_relay_refusal), which is not what these test."""
    monkeypatch.setattr(d.TOOLS, "_standard_tools", [t for t in d.TOOLS.standard_tools if t is not d.RELAY_TOOL])


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _dispatch(d, monkeypatch, failing: set[str]) -> list[tuple[str, str]]:  # noqa: F811
    """Every message offered, and False for the sessions in `failing` (which may change during a test)."""
    offered: list[tuple[str, str]] = []

    async def dispatch(target, message, **_):
        offered.append((target.name, message))
        return target.name not in failing

    monkeypatch.setattr(d, "_dispatch", dispatch)
    return offered


# ---------- a send that reaches some of its sessions ----------

def _two(d, monkeypatch, failing: str):  # noqa: F811
    alpha, beta = add(d, "a", "alpha/main"), add(d, "b", "beta/main")
    d.REGISTRY.mode = "orchestrator"
    offered = _dispatch(d, monkeypatch, {failing})
    settled: list[str] = []

    async def settle(target, *_a, **_k):
        settled.append(target.name)

    monkeypatch.setattr(d, "_settle_questions", settle)
    alpha.open_questions = beta.open_questions = ["Which date format?"]
    open_gates(d, monkeypatch, "Tell alpha and beta to use the new date format.")
    result = _send(d, "Use the new date format.")
    return alpha, beta, offered, settled, result


def test_a_session_a_send_did_not_reach_keeps_none_of_its_state(d, monkeypatch):  # noqa: F811
    for failing in ("alpha/main", "beta/main"):  # first in order, and second
        alpha, beta, offered, settled, result = _two(d, monkeypatch, failing)
        got, missed = (beta, alpha) if failing == "alpha/main" else (alpha, beta)
        assert sorted(name for name, _ in offered) == ["alpha/main", "beta/main"]
        assert result.get("sent_to") == [got.name] and result.get("failed") == [missed.name], result
        assert d.state.unconfirmed.get(missed.id) is None and d.state.unconfirmed[got.id] == ["Use the new date format."]
        assert missed.id not in d.state.owner_words and got.id in d.state.owner_words
        assert missed.last_delegation_at == 0.0 and got.last_delegation_at > 0
        assert settled == [got.name]
        assert d.state.last_sent[1] == got.name, failing  # a correction re-aims what went, from where it went
        assert missed.name.split("/")[0] in result.get("say", "") and "did not reach" in result["say"], result
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_held_session_has_its_own_line_and_a_lost_one_is_still_named(d, monkeypatch):  # noqa: F811
    alpha, beta, gamma = add(d, "a", "alpha/main"), add(d, "b", "beta/main"), add(d, "c", "gamma/main")
    d.REGISTRY.mode = "orchestrator"
    failing = {"beta/main", "gamma/main"}
    offered: list[str] = []

    async def dispatch(target, message, **_):
        offered.append(target.name)
        if target.name == "beta/main":
            target.held_at = time.time()  # its Claude Code held it for approval
        return target.name not in failing

    monkeypatch.setattr(d, "_dispatch", dispatch)
    open_gates(d, monkeypatch, "Tell alpha, beta and gamma to use the new date format.")
    result = _send(d, "Use the new date format.")
    assert result.get("sent_to") == ["alpha/main"] and sorted(result.get("failed", [])) == ["beta/main", "gamma/main"]
    assert "held the message" in result.get("say", "") and "did not reach gamma" in result["say"], result
    assert "did not reach beta" not in result["say"]


def test_an_open_question_of_a_session_the_send_did_not_reach_stays_open_on_the_night_ledger(d, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(d, "NIGHT", nightshift.Store(tmp_path / "night.json"))
    shift = nightshift.new_shift([nightshift.Front(session="alpha/main", session_id="a"),
                                  nightshift.Front(session="beta/main", session_id="b")], 8, 40, False, "page", time.time())
    for session in ("alpha/main", "beta/main"):
        shift.entries.append(nightshift.Entry(id=f"q-{session}", kind="asked", session=session, task="dates", at=time.time(),
                                              question="Which date format?"))
    d.NIGHT.add(shift)
    _two(d, monkeypatch, "alpha/main")
    open_by = {e.session: e.resolved for e in d.NIGHT.latest.entries}
    assert open_by["alpha/main"] == "" and open_by["beta/main"].startswith("answered by you")


def test_a_correction_after_a_send_whose_first_session_failed_starts_from_where_it_went(d, monkeypatch):  # noqa: F811
    alpha, beta, offered, _, _ = _two(d, monkeypatch, "alpha/main")
    mirror = add(d, "m", "mirror/main")
    time.sleep(0.02)
    open_gates(d, monkeypatch, "No, I meant mirror.", relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, "No, I meant mirror."))
    result = _send(d, "Use the new date format.", "mirror/main")
    assert result.get("sent_to") == ["mirror/main"], result
    assert "beta" in result.get("say", "") and "alpha" not in result.get("say", "").replace("mirror", ""), result
    assert mirror.id in d.state.unconfirmed


# ---------- a withdrawal ----------

def _offered_drop(d, monkeypatch, failing: set[str]):  # noqa: F811
    billing, lantern = add(d, "b", "billing/main"), add(d, "q", "lantern/main")
    d.REGISTRY.mode = "orchestrator"
    offered = _dispatch(d, monkeypatch, failing)
    posts = record_channel(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell billing to add a type hint to load batches.")
    assert _send(d, "Add a type hint to load batches.", "billing/main")["sent_to"] == ["billing/main"]
    with_permission(billing, "p1")
    billing.permission_since = time.time()
    open_gates(d, monkeypatch, "No, sorry, I meant lantern, not billing.")
    assert _send(d, "Add a type hint to load batches.", "lantern/main")["sent_to"] == ["lantern/main"]
    d._remember("assistant", "Sent to lantern. Should I tell billing to drop it?")
    time.sleep(0.02)
    return billing, offered, posts


def test_a_withdrawal_that_does_not_arrive_is_said_as_not_arrived(d, monkeypatch):  # noqa: F811
    failing: set[str] = set()
    billing, offered, posts = _offered_drop(d, monkeypatch, failing)
    failing.add("billing/main")  # its channel went away after the request and the correction
    open_gates(d, monkeypatch, "Yes, please.", relevant=False)
    result = _send(d, "Drop the type hint request; it was meant for lantern.", "billing/main")
    assert "sent_to" not in result, result
    assert result.get("error", "").startswith("Not delivered: billing/main was not told to ignore"), result
    assert "denied" in result["error"]  # its waiting request was answered no, which is a separate outcome
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "deny"}]
    assert d.state.dispatches[-1]["to"] == [], d.state.dispatches[-1]  # the record says it went nowhere


def test_a_withdrawal_that_does_not_arrive_with_nothing_waiting_says_nothing_was_denied(d, monkeypatch):  # noqa: F811
    failing: set[str] = set()
    billing, offered, posts = _offered_drop(d, monkeypatch, failing)
    billing.permission_id = None
    failing.add("billing/main")
    open_gates(d, monkeypatch, "Yes, please.", relevant=False)
    result = _send(d, "Drop the type hint request; it was meant for lantern.", "billing/main")
    assert result.get("error", "").startswith("Not delivered") and "denied" not in result["error"], result
    assert verdicts(posts) == []


def test_a_withdrawal_that_arrives_is_said_as_before(d, monkeypatch):  # noqa: F811
    billing, offered, posts = _offered_drop(d, monkeypatch, set())
    open_gates(d, monkeypatch, "Yes, please.", relevant=False)
    result = _send(d, "Drop the type hint request; it was meant for lantern.", "billing/main")
    assert result.get("sent_to") == ["billing/main"] and "told to ignore" in result["note"]
    assert d.state.dispatches[-1]["to"] == ["billing/main"]


# ---------- an objection that names no session ----------

def _misrouted(d, monkeypatch):  # noqa: F811
    """The voice aimed at mirror; the request went to security."""
    mirror, security = add(d, "m", "mirror", named_by="user"), add(d, "s", "security", named_by="user")
    d.REGISTRY.mode = "orchestrator"
    offered = _dispatch(d, monkeypatch, set())
    open_gates(d, monkeypatch, "Ask mirror to compare screen sharing apps for the phone.")
    assert _send(d, "Compare screen sharing apps for the phone.", "mirror")["sent_to"] == ["mirror"]
    time.sleep(0.02)
    open_gates(d, monkeypatch, "Tell security the saved passwords must not be touched.")
    d.state.brain_target = None
    assert _send(d, "The saved passwords must not be touched.", "mirror")["sent_to"] == ["security"]
    d.state.last_aimed = "mirror"
    time.sleep(0.02)
    return mirror, security, offered


def _say(d, monkeypatch, words: str, to: str = "mirror"):  # noqa: F811
    open_gates(d, monkeypatch, words, relevant=False)
    d.state.recent_said.append((d.state.last_user_speech_at, words))
    return _send(d, "The saved passwords must not be touched.", to)


OBJECTIONS = ("What? Why did you send it there?", "No no, not security.", "That wasn't meant for security.",
              "Why did you send it to security?", "Why security?", "That's the wrong session.",
              "That's not where I wanted it.")


def test_an_objection_naming_no_session_asks_before_a_second_send(d, monkeypatch):  # noqa: F811
    for words in OBJECTIONS:
        mirror, security, offered = _misrouted(d, monkeypatch)
        result = _say(d, monkeypatch, words)
        assert "sent_to" not in result, (words, result)
        assert [name for name, _ in offered].count("mirror") == 1, words  # only the first request
        assert result.get("ask") == "I sent it to security. Should it go to mirror?", (words, result)
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_yes_to_that_question_sends_it_and_offers_to_tell_the_wrong_session(d, monkeypatch):  # noqa: F811
    for yes in ("Yes.", "Yes please.", "Mirror."):
        mirror, security, offered = _misrouted(d, monkeypatch)
        _say(d, monkeypatch, "Why did you send it there?")
        d._remember("assistant", "I sent it to security. Should it go to mirror?")
        time.sleep(0.02)
        result = _say(d, monkeypatch, yes)
        assert result.get("sent_to") == ["mirror"], (yes, result)
        assert offered[-1] == ("mirror", "The saved passwords must not be touched.")
        assert "security" in result.get("say", "").lower() and "ignore" in result["say"].lower(), (yes, result)
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_no_to_that_question_sends_nothing(d, monkeypatch):  # noqa: F811
    for no in ("No.", "Don't send that anywhere.", "No, leave it."):
        mirror, security, offered = _misrouted(d, monkeypatch)
        _say(d, monkeypatch, "Why did you send it there?")
        d._remember("assistant", "I sent it to security. Should it go to mirror?")
        time.sleep(0.02)
        result = _say(d, monkeypatch, no)
        assert "sent_to" not in result, (no, result)
        assert [name for name, _ in offered].count("mirror") == 1, no
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_naming_where_it_should_go_still_re_aims_at_once(d, monkeypatch):  # noqa: F811
    for words in ("No, send that to mirror.", "I meant mirror."):
        mirror, security, offered = _misrouted(d, monkeypatch)
        result = _say(d, monkeypatch, words)
        assert result.get("sent_to") == ["mirror"], (words, result)
        assert "ignore" in result.get("say", "").lower()
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_no_to_that_question_sends_nothing_even_when_the_words_read_as_a_request(d, monkeypatch):  # noqa: F811
    for no in ("No.", "Don't send that anywhere.", "No, leave it.", "Don't send it to mirror.", "No, mirror is busy.",
               "No, security was right."):
        mirror, security, offered = _misrouted(d, monkeypatch)
        _say(d, monkeypatch, "Why did you send it there?")
        d._remember("assistant", "I sent it to security. Should it go to mirror?")
        time.sleep(0.02)
        open_gates(d, monkeypatch, no, relevant=True)
        d.state.recent_said.append((d.state.last_user_speech_at, no))
        result = _send(d, "The saved passwords must not be touched.", "mirror")
        assert "sent_to" not in result and "nothing was sent" in result.get("error", ""), (no, result)
        assert [name for name, _ in offered].count("mirror") == 1, no
        assert d.state.objected is None and d.state.pending_route is None
        d.REGISTRY.sessions.clear()
        d.state = d.State()


def test_a_later_unrelated_request_to_that_session_carries_no_offer_about_the_first(d, monkeypatch):  # noqa: F811
    mirror, security, offered = _misrouted(d, monkeypatch)
    _say(d, monkeypatch, "Why did you send it there?")
    d._remember("assistant", "I sent it to security. Should it go to mirror?")
    time.sleep(0.02)
    open_gates(d, monkeypatch, "Ask mirror to list the open ports.")
    result = _send(d, "List the open ports.", "mirror")
    assert result.get("sent_to") == ["mirror"], result
    assert "by mistake" not in result.get("say", "") and d.state.drop_offer is None, result


def test_a_no_that_goes_on_to_name_where_it_should_go_sends_it_there(d, monkeypatch):  # noqa: F811
    for words, to in (("No, send that to lantern.", "lantern"), ("No, I meant lantern.", "lantern"),
                      ("No, not mirror, lantern.", "lantern"), ("Don't send it to security, send it to mirror.", "mirror"),
                      ("No no, mirror.", "mirror")):
        mirror, security, offered = _misrouted(d, monkeypatch)
        add(d, "l", "lantern", named_by="user")
        _say(d, monkeypatch, "Why did you send it there?")
        d._remember("assistant", "I sent it to security. Should it go to mirror?")
        time.sleep(0.02)
        result = _say(d, monkeypatch, words, to)
        assert result.get("sent_to") == [to], (words, result)
        assert offered[-1] == (to, "The saved passwords must not be touched.")
        d.REGISTRY.sessions.clear()
        d.state = d.State()
