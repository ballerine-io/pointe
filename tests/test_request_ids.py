"""An id a client sends back (a request's, a read-back card's) is compared in constant time. One with a letter outside
ASCII is simply not the id waiting: the answer is 409, as for any other wrong id, never a 500."""

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(ROOT / "tests")]
from test_orchestrator import add, client_for, d  # noqa: E402,F401  (d is the daemon fixture)

AUTH = {"authorization": "Bearer secret"}
WRONG = ["é1", "é", "p1 ", "\U0001f600"]


@pytest.mark.parametrize("wrong", WRONG)
def test_a_tap_with_a_non_ascii_request_id_is_not_pending(d, wrong):
    s = add(d, "s1", "bluebell", permission_id="p1", permission_text="Bash: ls")
    r = client_for(d).post("/voice/approve", headers=AUTH, json={"session": s.name, "request_id": wrong, "decision": "deny"})
    assert r.status_code == 409 and s.permission_id == "p1"


@pytest.mark.parametrize("wrong", WRONG)
@pytest.mark.parametrize("key", ["confirm", "cancel"])
def test_a_start_card_answered_with_a_non_ascii_id_is_not_waiting(d, wrong, key):
    d.state.pending_start = (time.time(), {"id": "a1b2"})
    r = client_for(d).post("/voice/new-session", json={key: wrong})
    assert r.status_code == 409 and d.state.pending_start is not None


@pytest.mark.parametrize("wrong", WRONG)
@pytest.mark.parametrize("key", ["confirm", "cancel"])
def test_a_join_card_answered_with_a_non_ascii_id_is_not_waiting(d, wrong, key):
    d.state.pending_attach = (time.time(), {"id": "a1b2", "choose": False, "items": []})
    r = client_for(d).post("/voice/add-sessions", json={key: wrong})
    assert r.status_code == 409 and d.state.pending_attach is not None


@pytest.mark.parametrize("wrong", WRONG)
def test_a_join_card_choice_with_a_non_ascii_key_is_not_one_of_them(d, wrong):
    item = type("Found", (), {"key": "k1"})()
    d.state.pending_attach = (time.time(), {"id": "a1b2", "choose": True, "items": [item]})
    r = client_for(d).post("/voice/add-sessions", json={"confirm": "a1b2", "pick": wrong})
    assert r.status_code == 409 and d.state.pending_attach is not None


@pytest.mark.parametrize("wrong", WRONG)
@pytest.mark.parametrize("action", ["confirm", "cancel"])
def test_a_night_shift_card_answered_with_a_non_ascii_id_is_not_waiting(d, wrong, action):
    d.state.pending_shift = (time.time(), {"id": "a1b2"})
    r = client_for(d).post("/voice/night-shift", json={"action": action, "id": wrong})
    assert r.status_code == 409 and d.state.pending_shift is not None
