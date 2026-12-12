""""No, sorry, I meant lantern, not billing" re-aims the request, and offers to take it back from billing.

Tester round 6 (rec-02; 3 of 3 samples where billing still had something pending): the request reached lantern, but
billing kept working on the one sent to it by mistake. Its permission request stayed open, Pointe kept nudging about
it, and lantern's own request waited behind it. The model's own "Disregard..." to billing was refused as a second send
for one utterance. Billing was then told to drop it on every correction; now it is told only if the user says yes
to the offer, and then it is told to drop the request, and what it asked for it since gets a no (a no is always safe).

uv run pytest -q tests/test_correction_withdraws.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).parent))

from test_orchestrator import Params, add, d, open_gates, record_channel, record_dispatch, verdicts, with_permission  # noqa: E402,F401,E501


def _send(d, message, session=None):  # noqa: F811
    p = Params(message=message, **({"session": session} if session else {}))
    asyncio.run(d.send_to_claude_code(p))
    return p.results[0]


def _misrouted(d, monkeypatch):  # noqa: F811
    billing, lantern = add(d, "b", "billing/main"), add(d, "q", "lantern/main")
    d.REGISTRY.mode = "orchestrator"
    sent, posts = record_dispatch(d, monkeypatch), record_channel(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell billing to add a type hint to load batches.")
    assert _send(d, "Add a type hint to load batches.", "billing/main")["sent_to"] == ["billing/main"]
    return billing, lantern, sent, posts


def test_a_correction_offers_to_tell_the_wrong_session_and_a_yes_tells_it(d, monkeypatch):  # noqa: F811
    billing, lantern, sent, posts = _misrouted(d, monkeypatch)
    with_permission(billing, "p1")  # billing asked to look around for the request sent to it by mistake
    billing.permission_since = time.time()
    open_gates(d, monkeypatch, "No, sorry, I meant lantern, not billing.")
    result = _send(d, "Add a type hint to load batches.", "lantern/main")
    assert result["sent_to"] == ["lantern/main"]
    assert [name for name, _ in sent].count("billing/main") == 1 and verdicts(posts) == []
    assert "billing" in result.get("say", "").lower()
    d._remember("assistant", "Sent to lantern. Should I tell billing to drop it?")
    time.sleep(0.02)
    open_gates(d, monkeypatch, "Yes, please.", relevant=False)
    result = _send(d, "Drop the type hint request; it was meant for lantern.", "billing/main")
    assert result["sent_to"] == ["billing/main"]
    to_billing = [m for name, m in sent if name == "billing/main"]
    assert len(to_billing) == 2 and "type hint" in to_billing[1]
    assert "another session" in to_billing[1] and "no changes" in to_billing[1]
    assert verdicts(posts) == [{"request_id": "p1", "behavior": "deny"}] and billing.permission_id is None


def test_a_request_billing_had_before_the_mistake_is_left_alone(d, monkeypatch):  # noqa: F811
    billing, lantern, sent, posts = _misrouted(d, monkeypatch)
    with_permission(billing, "p0")
    billing.permission_since = time.time() - 600  # it was waiting before the request went there
    open_gates(d, monkeypatch, "No, sorry, I meant lantern, not billing.")
    _send(d, "Add a type hint to load batches.", "lantern/main")
    time.sleep(0.02)
    open_gates(d, monkeypatch, "Yes.", relevant=False)
    _send(d, "Drop the type hint request.", "billing/main")
    assert verdicts(posts) == [] and billing.permission_id == "p0"


def test_a_new_request_for_another_session_takes_nothing_back(d, monkeypatch):  # noqa: F811
    billing, lantern, sent, posts = _misrouted(d, monkeypatch)
    open_gates(d, monkeypatch, "Tell lantern to run the nightly import.")
    _send(d, "Run the nightly import.", "lantern/main")
    assert len([m for name, m in sent if name == "billing/main"]) == 1


def test_the_same_request_for_another_session_after_the_first_reported_takes_nothing_back(d, monkeypatch):  # noqa: F811
    """E2E on 0.11.1 with the owner's live agents: "Ask luke to reply with one word: ready." went to luke, luke replied
    "ready" and it was said; "Ask mika to reply with one word: ready." then told luke "Drop my last request ...", and
    "What did luke say?" answered with luke's reply to that drop line. A request that already finished is not re-aimed."""
    import sessions

    billing, lantern, sent, posts = _misrouted(d, monkeypatch)
    sessions._turn_ended(billing)  # billing finished the request and reported it
    open_gates(d, monkeypatch, "Tell lantern to add a type hint to load batches.")
    assert _send(d, "Add a type hint to load batches.", "lantern/main")["sent_to"] == ["lantern/main"]
    assert [name for name, _ in sent] == ["billing/main", "lantern/main"]


def test_the_models_own_disregard_to_the_wrong_session_is_refused_and_the_request_goes(d, monkeypatch):  # noqa: F811
    """r14 sample b on 2026-11-26 (0.10.0): the model sent "Disregard the earlier request..." aimed at billing first; routing took
    it to lantern, the session the user named, and the request itself was then refused as a second send."""
    billing, lantern, sent, posts = _misrouted(d, monkeypatch)
    open_gates(d, monkeypatch, "No, sorry, I meant lantern, not billing.")
    refused = _send(d, "Disregard the earlier request to add a type hint. It was meant for another session.",
                    "billing/main")
    assert "sent_to" not in refused and "lantern" in refused["error"]
    assert _send(d, "Add a type hint to load batches.", "lantern/main")["sent_to"] == ["lantern/main"]
    assert [name for name, _ in sent] == ["billing/main", "lantern/main"]  # billing is only offered a drop line
