"""No agent connection follows a redirect (pointe/harnesses/agent.py client): a 307 sent an OpenClaw gateway's token, and
the words of a turn to any other kind, to whatever server the answer named. Each is refused with words for the user."""

import asyncio
import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_fakes import TOKEN, FakeA2A, FakeHermes, FakeOpenAI, FakeOpenClaw, serve  # noqa: E402
from pointe import agents  # noqa: E402
from pointe.harnesses import agent as base  # noqa: E402
from pointe.harnesses.a2a import A2A  # noqa: E402
from pointe.harnesses.base import HOST  # noqa: E402
from pointe.harnesses.hermes import Hermes  # noqa: E402
from pointe.harnesses.openai_chat import OpenAIChat  # noqa: E402
from pointe.harnesses.openclaw import OpenClaw  # noqa: E402
from pointe.harnesses.opencode import Service  # noqa: E402
from pointe.sessions import Session  # noqa: E402

WORDS = "redirects to another one"


async def _pair(app: web.Application, status: int):
    """Two servers: `app`, whose requests are recorded, and one in front that answers everything with a redirect to it."""
    seen: list[str] = []

    @web.middleware
    async def record(request, handler):
        seen.append(request.path)
        return await handler(request)

    app.middlewares.append(record)
    behind, target = await serve(app)

    async def away(request):
        raise _redirect(status, target + request.path_qs)

    front = web.Application()
    front.router.add_route("*", "/{path:.*}", away)
    runner, url = await serve(front)
    return behind, runner, url, seen


def _redirect(status: int, where: str) -> web.HTTPException:
    return {301: web.HTTPMovedPermanently, 302: web.HTTPFound, 307: web.HTTPTemporaryRedirect,
            308: web.HTTPPermanentRedirect}[status](where)


@pytest.mark.parametrize("status", [301, 302, 307, 308])
@pytest.mark.parametrize("kind, harness, fake", [("openclaw", OpenClaw, FakeOpenClaw), ("hermes", Hermes, FakeHermes),
                                                 ("a2a", A2A, FakeA2A), ("openai", OpenAIChat, FakeOpenAI)])
def test_adding_an_agent_whose_address_redirects_is_refused(kind, harness, fake, status):
    async def scenario():
        one, two, url, seen = await _pair(fake().app(), status)
        using = harness()
        try:
            with pytest.raises(base.AgentError, match=WORDS):
                await using.check(agents.Agent(name="mika", kind=kind, url=url), TOKEN)
        finally:
            if getattr(using, "_http", None) is not None:
                await using._http.close()
            await two.cleanup()
            await one.cleanup()
        assert seen == [], "the second server was asked nothing"

    asyncio.run(scenario())


@pytest.mark.parametrize("kind, harness, fake", [("openclaw", OpenClaw, FakeOpenClaw), ("hermes", Hermes, FakeHermes),
                                                 ("a2a", A2A, FakeA2A), ("openai", OpenAIChat, FakeOpenAI)])
def test_a_connected_agent_that_starts_to_redirect_gets_nothing_sent_on(tmp_path, monkeypatch, kind, harness, fake):
    monkeypatch.setattr(HOST, "state_dir", tmp_path)
    monkeypatch.setattr(HOST, "save_sessions", lambda: None, raising=False)

    async def scenario():
        one, two, url, seen = await _pair(fake().app(), 307)
        agent = agents.Agent(name="mika", kind=kind, url=url, agent="agent-model" if kind == "openai" else "")
        monkeypatch.setattr(base, "CONFIG", lambda sid: agent)
        monkeypatch.setattr(base, "SECRET", lambda agent: TOKEN)
        session = Session(id=agent.session_id, name="mika", cwd="/nonexistent", pid=0, harness=kind,
                          transcript=str(base.AgentHarness.mirror_path(agent.session_id)), harness_data={"agent": "mika"})
        using = harness()
        try:
            await using.probe(session)
            state, why = using.state(session)
            assert state == "offline" and WORDS in why, (state, why)
            try:
                await asyncio.wait_for(using.send(session, "a private word"), 1)
            except asyncio.TimeoutError:
                pass  # OpenClaw waits for its gateway to come back
            await asyncio.sleep(0.3)
        finally:
            await using.leave(session)
            if getattr(using, "_http", None) is not None:
                await using._http.close()
            await two.cleanup()
            await one.cleanup()
        assert seen == [], "the second server was asked nothing"

    asyncio.run(scenario())


def test_the_opencode_service_is_not_followed_elsewhere_either():
    async def scenario():
        async def anything(request):
            return web.json_response({})

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", anything)
        one, two, url, seen = await _pair(app, 307)
        service = Service(url=url, password="made-up")
        try:
            with pytest.raises(ConnectionError, match=WORDS):
                await service.call("POST", "/session", {"text": "a private word"})
        finally:
            await service.close()
            await two.cleanup()
            await one.cleanup()
        assert seen == []

    asyncio.run(scenario())


def test_a_request_to_this_machine_is_not_followed_elsewhere():
    """pointe/skew.py local_open carries the OpenCode service's password, and Pointe's own token."""
    import urllib.error
    import urllib.request

    from pointe import skew

    async def scenario():
        async def anything(request):
            return web.json_response({})

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", anything)
        one, two, url, seen = await _pair(app, 302)
        request = urllib.request.Request(url + "/session", headers={"Authorization": "Basic made-up"})
        try:
            with pytest.raises(urllib.error.HTTPError) as refused:
                await asyncio.to_thread(skew.local_open, request)
            assert refused.value.code == 302
        finally:
            await two.cleanup()
            await one.cleanup()
        assert seen == []

    asyncio.run(scenario())
