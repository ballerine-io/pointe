"""The routes of continuity (pointe/api/since.py) on a bare app: the daemon's LocalAuth guards them as every route."""

import json
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from pointe import since
from pointe.api import since as since_api

FIX = Path(__file__).parent / "fixtures" / "since"
NOW = 1796911200.0


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def client(tmp_path):
    closed = since.Closed(tmp_path / "loops-closed.json")

    async def block():
        notes = {n: json.loads((FIX / f"notes-{n}.json").read_text())["brief"] for n in ("billing", "docs")}
        return since.build(calls=FIX / "calls", events=[json.loads(x) for x in (FIX / "attention.jsonl").read_text().splitlines()],
                           notes=notes, sessions=[], now=NOW, since_at=1796900520.0, closed=closed.ids())

    app = FastAPI()
    since_api.install(app, since_api.Deps(block=block, closed=lambda: closed,
                                          memory=lambda at: {"focus": [], "ended": ["The billing migration"], "goals": []},
                                          clock=lambda: NOW))
    return TestClient(app)


def test_the_home_block(client):
    got = client.get("/voice/since").json()
    assert got["since_label"] == "11:02"
    assert got["sent"] == [{"to": ["a session"], "words": "tell billing to run the tests"}]  # no session behind the name
    assert [loop["said"] for loop in got["loops"]] == [False, False]  # the call record alone is never "You said"
    assert got["text"].startswith("Since 11:02:") and "[" not in got["text"][:1]


def test_a_loop_closes_on_a_screen_and_stays_closed(client):
    first = client.get("/voice/since").json()["loops"][0]["id"]
    assert client.post("/voice/since/loops", json={"id": first, "close": "done"}).status_code == 200
    assert first not in [loop["id"] for loop in client.get("/voice/since").json()["loops"]]


@pytest.mark.parametrize("body", [{"id": "x", "close": "approve"}, {"id": 3, "close": "done"}, {"close": "done"}, [],
                                  {"id": "x" * 200, "close": "done"}])
def test_a_bad_close_is_refused(client, body):
    assert client.post("/voice/since/loops", json=body).status_code == 400


def test_the_receipt_has_the_card_and_the_counts_only_share_form(client):
    got = client.get("/voice/receipt").json()
    assert got["card"]["focus"] == ["The billing migration"]
    assert "Yesterday's focus has ended: The billing migration" in got["card"]["nudges"]
    assert "billing" not in json.dumps(got["share"]) and "billing" not in got["sink"]
