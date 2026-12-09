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
