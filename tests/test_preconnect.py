"""The connections a reply rides on are opened while the user talks (vendors.preconnect): idle past its pool's keep-alive
(httpx 5 s, aiohttp 15 s) a connection is closed, and the next request opened a new one first, on the path to the first
word. No test reaches a vendor: the pools here are fakes, and tests/conftest.py turns preconnecting off for the rest."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from pointe import vendors
from pipecat.frames.frames import VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameDirection
from test_orchestrator import d, fake_conn  # noqa: F401  (d is the daemon fixture)
from test_turn_taking import _ears


class Httpx:
    """An httpx client: head() is a coroutine."""

    def __init__(self, fail: bool = False) -> None:
        self.heads: list[tuple[str, dict]] = []
        self.fail = fail

    async def head(self, url, **kwargs):
        self.heads.append((url, kwargs))
        if self.fail:
            raise OSError("no route")
        return SimpleNamespace(status_code=404)


class Aiohttp:
    """An aiohttp session: head() is an async context manager."""

    def __init__(self) -> None:
        self.heads: list[tuple[str, dict]] = []

    def head(self, url, **kwargs):
        heads = self.heads

        class Response:
            async def __aenter__(self):
                heads.append((url, kwargs))
                return SimpleNamespace(status=404)

            async def __aexit__(self, *exc):
                return False

        return Response()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(vendors, "PRECONNECT", True)
    monkeypatch.setattr(vendors, "_preconnected", {})
    pool = Httpx()
    monkeypatch.setattr(vendors, "_anthropic_http", lambda: pool)
    return pool


def test_tests_never_preconnect_unless_one_asks():
    assert vendors.PRECONNECT is False  # tests/conftest.py: a HEAD to a real host from a test is a vendor call


def test_the_brains_host_gets_one_head_without_a_key_then_none_while_it_is_fresh(on, monkeypatch):
    assert asyncio.run(vendors.preconnect("anthropic:claude-sonnet-5-5"))
    assert on.heads == [(vendors.ANTHROPIC_URL, {"timeout": vendors.PRECONNECT_TIMEOUT_SECS})]  # no headers: no key leaves
    assert not asyncio.run(vendors.preconnect("anthropic:claude-sonnet-5-5"))  # a second look this soon: nothing
    monkeypatch.setitem(vendors._preconnected, "anthropic", time.time() - vendors.PRECONNECT_EVERY_SECS - 0.1)
    assert asyncio.run(vendors.preconnect("anthropic:claude-sonnet-5-5")) and len(on.heads) == 2


def test_a_mouth_is_opened_on_the_calls_session_at_its_vendors_host(on):
    session = Aiohttp()
    assert asyncio.run(vendors.preconnect("elevenlabs:eleven_v4_turbo", session))
    assert [url for url, _ in session.heads] == ["https://api.elevenlabs.io"] and on.heads == []


def test_vendors_without_a_known_pool_are_left_alone(on):
    session = Aiohttp()
    for choice in ("gemini:gemini-3.8-flash", "openai:gpt-6-sol", "soniox:tts-rt-v2", ""):
        assert not asyncio.run(vendors.preconnect(choice, session))
    assert not asyncio.run(vendors.preconnect("elevenlabs:m"))  # a mouth with no session: nothing to open
    assert on.heads == [] and session.heads == []


def test_a_failed_head_is_quiet(on, monkeypatch):
    monkeypatch.setattr(vendors, "_anthropic_http", lambda: Httpx(fail=True))
    assert asyncio.run(vendors.preconnect("anthropic:m"))  # tried; the request that follows opens its own as before


def test_off_means_off(on, monkeypatch):
    monkeypatch.setattr(vendors, "PRECONNECT", False)
    assert not asyncio.run(vendors.preconnect("anthropic:m")) and on.heads == []


def test_the_anthropic_client_rides_on_the_pool_that_is_preconnected(monkeypatch):
    """The binding: a HEAD on another pool than the SDK's would warm a connection no request uses."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key")
    monkeypatch.setattr(vendors, "_clients", {})
    client = vendors._anthropic()
    assert client._client is vendors._anthropic_http()
    assert vendors._anthropic() is client and vendors._anthropic_http() is client._client  # one of each, kept


def test_the_voice_starting_and_stopping_opens_the_brains_and_the_mouths_connections(d, on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(d, "_setup", d.vendors.Setup(brain="anthropic:b", reader="anthropic:r", checker="anthropic:c",
                                                     ears="soniox", mouth="elevenlabs:m"))
    session = Aiohttp()
    d.state.conn, d.state.http = fake_conn(), session
    d.state.front = d.BrainFront(d._opening_context())
    d.state.mouth = SimpleNamespace(_pointe_vendor="elevenlabs")

    async def run():
        ears = _ears(d, monkeypatch)
        await d.SonioxEars.process_frame(ears, VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.01)
        assert len(on.heads) == 1 and len(session.heads) == 1
        await d.SonioxEars.process_frame(ears, VADUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.01)
        assert len(on.heads) == 1 and len(session.heads) == 1  # fresh from the start: not asked again
        monkeypatch.setattr(vendors, "_preconnected", {})  # a long sentence: by its end the throttle has passed
        await d.SonioxEars.process_frame(ears, VADUserStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.01)
        assert len(on.heads) == 2 and len(session.heads) == 2

    asyncio.run(run())


def test_no_call_no_connection(d, on, monkeypatch):  # noqa: F811
    d.state.conn = None

    async def run():
        ears = _ears(d, monkeypatch)
        await d.SonioxEars.process_frame(ears, VADUserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert on.heads == []
