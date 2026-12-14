"""A typed line carries its own id (client_id) from the page and the apps, and is taken once however often it arrives.

A resend that arrives while the first copy is still being taken waits for that copy's answer: it is never told the line
was taken before it was, and it takes the line itself when the first copy failed. The answer names the line's own turn,
even when another line, typed or spoken, was taken meanwhile, and it names the id it acknowledges. A client that sends
no id (an older page or app) is answered as before.
"""

import asyncio
import sys
from pathlib import Path

import httpx
from fastapi import HTTPException

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import d, fake_conn  # noqa: E402,F401  (d is a fixture)


def _call_up(d):
    d.state.conn = fake_conn()

    async def push(frame, direction=None):
        pass
    d.state.conn.injector.push_frame = push


def _client(d) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=d.app), base_url="http://127.0.0.1:7860",
                             cookies={"pointe_local": d.PAGE_KEY})


class Taking:
    """_user_text with a gate per line: the words are remembered as a turn, then the line waits on its gate (a send, a
    memory line said) before it is done, as a real typed line does."""

    def __init__(self, d, fail_first: bool = False):
        self.d, self.fail_first = d, fail_first
        self.calls: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}

    def gate(self, text: str) -> asyncio.Event:
        return self.gates.setdefault(text, asyncio.Event())

    async def __call__(self, text: str) -> None:
        self.calls.append(text)
        if self.fail_first and len(self.calls) == 1:
            await self.gate(text).wait()
            raise HTTPException(status_code=409, detail="no call is up")
        self.d._remember("user", text)
        await self.gate(text).wait()


async def _until(condition, timeout: float = 5.0) -> None:
    for _ in range(int(timeout / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("never happened")


def test_a_resend_while_the_first_copy_is_taken_waits_for_its_answer(d, monkeypatch):
    _call_up(d)
    taking = Taking(d)
    monkeypatch.setattr(d, "_user_text", taking)

    async def go():
        async with _client(d) as c:
            first = asyncio.ensure_future(c.post("/voice/say", json={"text": "ship the hotfix", "client_id": "a1"}))
            await _until(lambda: taking.calls)
            resend = asyncio.ensure_future(c.post("/voice/say", json={"text": "ship the hotfix", "client_id": "a1"}))
            await asyncio.sleep(0.2)
            assert not resend.done(), "a resend is not told the line was taken before it was"
            taking.gate("ship the hotfix").set()
            return (await first).json(), (await resend).json()

    first, resend = asyncio.run(go())
    assert taking.calls == ["ship the hotfix"], "taken once"
    turn = d.state.conversation_base + d.state.conversation.index(("user", "ship the hotfix"))
    assert first == resend == {"ok": True, "id": turn, "client_id": "a1"}


def test_a_resend_of_a_copy_that_failed_takes_the_line_itself(d, monkeypatch):
    _call_up(d)
    taking = Taking(d, fail_first=True)
    monkeypatch.setattr(d, "_user_text", taking)

    async def go():
        async with _client(d) as c:
            first = asyncio.ensure_future(c.post("/voice/say", json={"text": "raise the timeout", "client_id": "b2"}))
            await _until(lambda: taking.calls)
            resend = asyncio.ensure_future(c.post("/voice/say", json={"text": "raise the timeout", "client_id": "b2"}))
            await asyncio.sleep(0.2)
            taking.gate("raise the timeout").set()
            return await first, await resend

    first, resend = asyncio.run(go())
    assert first.status_code == 409
    assert resend.status_code == 200 and resend.json()["client_id"] == "b2", "the resend was never told a failed copy was taken"
    assert taking.calls == ["raise the timeout", "raise the timeout"]
    assert resend.json()["id"] == d.state.conversation_base + d.state.conversation.index(("user", "raise the timeout"))


def test_each_line_is_answered_with_its_own_turn_when_others_are_taken_meanwhile(d, monkeypatch):
    _call_up(d)
    taking = Taking(d)
    monkeypatch.setattr(d, "_user_text", taking)

    async def go():
        async with _client(d) as c:
            first = asyncio.ensure_future(c.post("/voice/say", json={"text": "deploy docs", "client_id": "c1"}))
            await _until(lambda: ("user", "deploy docs") in d.state.conversation)
            second = asyncio.ensure_future(c.post("/voice/say", json={"text": "and billing", "client_id": "c2"}))
            await _until(lambda: ("user", "and billing") in d.state.conversation)
            d._remember("user", "what is the build doing")  # spoken meanwhile, on the call's own task
            taking.gate("and billing").set()
            got_second = (await second).json()
            taking.gate("deploy docs").set()
            return (await first).json(), got_second

    first, second = asyncio.run(go())
    turn_of = {text: d.state.conversation_base + i for i, (_, text) in enumerate(d.state.conversation)}
    assert first["id"] == turn_of["deploy docs"], "not the line typed or spoken after it"
    assert second["id"] == turn_of["and billing"]
    assert turn_of["deploy docs"] in d.state.typed and turn_of["and billing"] in d.state.typed
    assert turn_of["what is the build doing"] not in d.state.typed, "the spoken turn is not marked typed"


def test_a_line_with_no_id_is_answered_as_before(d, monkeypatch):
    _call_up(d)
    taking = Taking(d)
    monkeypatch.setattr(d, "_user_text", taking)

    async def go():
        async with _client(d) as c:
            taking.gate("status").set()
            return [(await c.post("/voice/say", json={"text": "status"})).json() for _ in range(2)]

    answers = asyncio.run(go())
    assert taking.calls == ["status", "status"], "no id: each arrival is a line of its own, as an older client expects"
    assert all(set(a) == {"ok", "id"} for a in answers), answers


def test_a_correction_too_long_for_one_message_is_refused_and_the_turn_kept(d):
    _call_up(d)
    d._remember("user", "deploy the docs")
    turn = d.state.conversation_base + len(d.state.conversation) - 1
    text = "deploy the docs " * 125 + "and change nothing else"
    assert len(text) > d.TYPED_MAX

    async def go():
        async with _client(d) as c:
            return await c.post("/voice/correct", json={"id": turn, "text": text})

    r = asyncio.run(go())
    assert r.status_code == 413 and str(d.TYPED_MAX) in r.json()["detail"], r.text
    assert d.state.conversation[-1] == ("user", "deploy the docs") and turn not in d.state.corrected


def test_a_line_still_being_taken_keeps_its_id_however_many_lines_follow(d, monkeypatch):
    _call_up(d)
    taking = Taking(d)
    monkeypatch.setattr(d, "_user_text", taking)
    monkeypatch.setattr(d, "TYPED_IDS_KEPT", 2)

    async def go():
        async with _client(d) as c:
            slow = asyncio.ensure_future(c.post("/voice/say", json={"text": "slow one", "client_id": "p"}))
            await _until(lambda: taking.calls)
            for n in range(3):
                taking.gate(f"quick {n}").set()
                await c.post("/voice/say", json={"text": f"quick {n}", "client_id": f"q{n}"})
            resend = asyncio.ensure_future(c.post("/voice/say", json={"text": "slow one", "client_id": "p"}))
            await asyncio.sleep(0.2)
            taking.gate("slow one").set()
            return (await slow).json(), (await resend).json()

    first, resend = asyncio.run(go())
    assert taking.calls.count("slow one") == 1 and first == resend
    assert len(d.state.typed_ids) <= 3
