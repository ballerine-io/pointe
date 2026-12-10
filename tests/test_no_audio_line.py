"""A call that hears nothing from its client says so, naming that client: the Mac app was told "I'm not getting any
audio from the page", and a person at the Mac app looked for a page they had not opened."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_orchestrator import d  # noqa: E402,F401  (d is a fixture)


class Deaf:
    heard_secs = 0.0

    def deaf_for(self):
        return 30.0


@pytest.mark.parametrize("who, hello, device", [
    ("page", {"device": "Mac", "app": "mac"}, "the Mac app"),
    ("page", {}, "the page"),
    ("phone", {"device": "iPhone"}, "your phone"),
], ids=["mac app", "page", "iphone"])
def test_the_no_audio_line_names_the_client_the_call_came_from(d, monkeypatch, who, hello, device):
    said = []

    async def say_exactly(line, tag):
        said.append(line)

    monkeypatch.setattr(d, "_say_exactly", say_exactly)
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d.PREFS.update({"microphone": "always"})
    d.state.conn = object()
    d.state.call_client = SimpleNamespace(client=hello)
    assert asyncio.run(d._check_audio(who, Deaf(), False)) is True
    assert said == [d.NO_AUDIO_LINE.format(device=device)] and d.current_problem() == said[0]


class Zeros:
    """The page's microphone sends audio, every sample of it zero: a wrong input, volume 0, a dead device."""
    heard_secs = 30.0

    def deaf_for(self):
        return 0.0


def _page_call(d, monkeypatch, mode="always"):
    said = []

    async def say_exactly(line, tag):
        said.append(line)

    monkeypatch.setattr(d, "_say_exactly", say_exactly)
    monkeypatch.setattr(d, "_problem", (0.0, ""))
    d.PREFS.update({"microphone": mode})
    d.state.conn = object()
    d.state.call_client = SimpleNamespace(client={})
    d.state.ptt.reset()
    return said


def _audio(d, mode, secs, loud):
    start = d.time.time() - secs
    for i in range(int(secs * 10) + 1):
        d.state.ptt.audio(4800, mode, start + i / 10, loud=loud)


def test_always_on_with_a_microphone_of_only_zeros_says_so(d, monkeypatch):
    """The apps notice a silent microphone; the page, where most people start, said Listening for ever."""
    said = _page_call(d, monkeypatch)
    _audio(d, "always", 6.0, loud=False)
    assert asyncio.run(d._check_audio("page", Zeros(), False)) is True
    assert said == [d.NO_AUDIO_LINE.format(device="the page")]
    _audio(d, "always", 0.2, loud=True)  # it hears now: the line goes
    asyncio.run(d._check_audio("page", Zeros(), True))
    assert d.current_problem() is None


@pytest.mark.parametrize("secs, loud", [(3.0, False), (6.0, True)], ids=["too soon", "it heard something"])
def test_a_quiet_start_or_a_microphone_that_heard_is_not_called_silent(d, monkeypatch, secs, loud):
    said = _page_call(d, monkeypatch)
    _audio(d, "always", secs, loud=loud)
    _audio(d, "always", 0.0, loud=False)  # the latest chunk is quiet either way (the mic turned off after speaking)
    assert asyncio.run(d._check_audio("page", Zeros(), False)) is False and said == []


@pytest.mark.parametrize("who, hello", [("page", {"device": "Mac"}), ("phone", {"device": "iPhone"})],
                         ids=["mac app", "iphone"])
def test_the_apps_check_their_own_microphone_level(d, monkeypatch, who, hello):
    """The apps say a silent microphone themselves, with a button to the sound settings: not twice."""
    said = _page_call(d, monkeypatch)
    d.state.call_client = SimpleNamespace(client=hello)
    _audio(d, "always", 6.0, loud=False)
    assert asyncio.run(d._check_audio(who, Zeros(), False)) is False and said == []


def test_the_silent_microphone_line_stays_while_the_microphone_stays_silent(d, monkeypatch):
    said = _page_call(d, monkeypatch)
    _audio(d, "always", 6.0, loud=False)
    asyncio.run(d._check_audio("page", Zeros(), False))
    _audio(d, "always", 1.0, loud=False)
    asyncio.run(d._check_audio("page", Zeros(), True))
    assert d.current_problem() == said[0]
