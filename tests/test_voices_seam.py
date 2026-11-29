"""The seam between the direct conversation and the voices work (pointe/voices.py): whose voice a line is in, and
that the mouth is always left in the voice it was asked for. These hold whatever fills the seam in later."""

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
import pytest  # noqa: E402
import voices  # noqa: E402
from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame  # noqa: E402


@dataclass
class Settings:
    voice: str | None = None
    speed: float | None = None


class Mouth:
    def __init__(self, voice="eric"):
        self._settings = Settings(voice=voice)


@pytest.fixture(autouse=True)
def _no_daemon(monkeypatch):
    """The seam alone: no mouth, no settings and no agents from a daemon another test imported."""
    monkeypatch.setattr(voices, "MOUTH", lambda: "")
    monkeypatch.setattr(voices, "PREFS", None)
    monkeypatch.setattr(voices, "AGENTS", lambda: [])


def kinds(frames):
    return [type(f) for f in frames]


def test_pointes_own_voice_belongs_to_nobody_and_an_agents_voice_names_the_agent(monkeypatch):
    monkeypatch.setattr(voices, "CONFIGURED", lambda agent, language: {"mika": "jessica"}.get(agent, ""))
    assert voices.voice_for(None).is_pointe and voices.voice_for("").is_pointe
    mika = voices.voice_for("mika", "he")
    assert (mika.owner, mika.voice, mika.language, mika.is_pointe) == ("mika", "jessica", "he", False)
    assert voices.voice_for("luke").voice == "", "no voice of its own: the mouth's default says it"


def test_a_profile_that_cannot_be_read_never_stops_a_line_from_being_said(monkeypatch):
    def broken(agent, language):
        raise OSError("agents.json is unreadable")
    monkeypatch.setattr(voices, "CONFIGURED", broken)
    assert voices.voice_for("mika") == voices.VoiceRef(owner="mika")


def test_with_no_mouth_only_the_words_go_out():
    frames = voices.speak_as(voices.VoiceRef(owner="mika", voice="jessica"), "Friday is clear.")
    assert kinds(frames) == [TTSSpeakFrame] and frames[0].text == "Friday is clear."


def test_an_agents_line_switches_the_mouth_and_pointes_next_line_switches_it_back():
    mouth = Mouth("eric")
    mika = voices.VoiceRef(owner="mika", voice="jessica")
    first = voices.speak_as(mika, "Friday is clear.", mouth)
    assert kinds(first) == [TTSUpdateSettingsFrame, TTSSpeakFrame]
    assert first[0].delta.voice == "jessica" and first[0].service is mouth
    assert kinds(voices.speak_as(mika, "Saturday too.", mouth)) == [TTSSpeakFrame], "already in her voice"
    back = voices.speak_as(voices.voice_for(None), "Mika wants to run a command.", mouth)
    assert kinds(back) == [TTSUpdateSettingsFrame, TTSSpeakFrame] and back[0].delta.voice == "eric", \
        "an approval after her line is never said in her voice"


def test_an_agent_with_no_voice_of_its_own_is_said_in_the_default_voice():
    mouth = Mouth("eric")
    voices.speak_as(voices.VoiceRef(owner="mika", voice="jessica"), "One.", mouth)
    frames = voices.speak_as(voices.VoiceRef(owner="luke"), "Two.", mouth)
    assert frames[0].delta.voice == "eric"


def test_a_mouth_with_no_voice_setting_says_the_words_as_it_is():
    class Fixed:
        _settings = None
    assert kinds(voices.speak_as(voices.VoiceRef(owner="mika", voice="jessica"), "Hello.", Fixed())) == [TTSSpeakFrame]
