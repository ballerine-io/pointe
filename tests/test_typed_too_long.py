"""A typed line longer than one message holds is refused whole, never cut: the end of a pasted task
("only investigate, change nothing") is often what decides it, and a cut line was still shown as Sent."""

import sys
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import client_for, d, fake_conn  # noqa: E402,F401

LIMIT = 2000
ENDING = " Only investigate; do not change anything."


def _long(n: int) -> str:
    body = ("The build fails on the second step of the pipeline. " * 60)[: n - len(ENDING)]
    return body + ENDING


def _call_up(d):
    d.state.conn = fake_conn()

    async def push(frame, direction=None):
        pass
    d.state.conn.injector.push_frame = push


def test_a_typed_line_over_the_limit_is_refused_and_nothing_is_taken(d):
    _call_up(d)
    before = list(d.state.conversation)
    r = client_for(d).post("/voice/say", json={"text": _long(LIMIT + 1), "client_id": "x1"})
    assert r.status_code == 413
    assert str(LIMIT) in r.json()["detail"] and str(LIMIT + 1) in r.json()["detail"]
    assert d.state.conversation == before and "x1" not in d.state.typed_ids


def test_a_typed_line_at_the_limit_arrives_whole(d):
    _call_up(d)
    text = _long(LIMIT)
    assert client_for(d).post("/voice/say", json={"text": text}).status_code == 200
    assert d.state.conversation[-1] == ("user", text)

