"""Whose voice says a line (design: voice means source). The one seam between the direct conversation and the voices
work: the conversation asks `voice_for` whose voice a line is in and hands the mouth what `speak_as` returns; it never
builds a speech frame for an agent's words any other way.

    voice_for(agent)            the voice of an agent (its name), or of Pointe itself (None)
    speak_as(ref, text, mouth)  the frames that say `text` in that voice, in order, for the call's mouth

Two rules live here, with tests (tests/test_voices_seam.py):

- An agent's voice says only that agent's own words. Everything Pointe writes (an approval's read-out, a status line,
  an error, a summary) is said with `voice_for(None)`.
- `speak_as` always leaves the mouth in the voice it was asked for: a line of Pointe's after an agent's line switches
  back, so no later line is said in the agent's voice by accident.

What is here now is the stub: one mouth, and a voice id read from the agent's profile (`CONFIGURED`, set by the
daemon). The catalog, the per-language voices, distinct assignment and voices from another vendor replace the bodies
of `voice_for` and `speak_as`; their signatures and the two rules stay.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class VoiceRef:
    owner: str = ""  # whose words this voice says: an agent's name, or "" for Pointe itself
    vendor: str = ""  # the vendor it belongs to; "" for the mouth the call already runs
    voice: str = ""  # the vendor's id for it; "" for that mouth's own default voice
    speed: float | None = None  # None: the device's speed (quick settings)
    language: str = ""  # the language it was asked for ("he", "en"); "" when not asked

    @property
    def is_pointe(self) -> bool:
        return not self.owner


POINTE = VoiceRef()

# Set by the daemon: an agent's name (and a language, "" for any) -> the voice id its profile holds, "" for none.
CONFIGURED: Callable[[str, str], str] = lambda agent, language: ""  # noqa: E731


def voice_for(agent: str | None = None, language: str = "") -> VoiceRef:
    """The voice that says `agent`'s own words; Pointe's own voice for None. Never raises: an agent with no voice of
    its own gets a ref with no voice id, which `speak_as` says in the mouth's default voice."""
    if not agent:
        return dataclasses.replace(POINTE, language=language)
    try:
        voice = str(CONFIGURED(agent, language) or "")
    except Exception:
        voice = ""
    return VoiceRef(owner=agent, voice=voice, language=language)


def _voice_delta(mouth, voice: str):
    """The settings change that sets a running mouth's voice; None for a mouth with no voice setting."""
    settings = getattr(mouth, "_settings", None)
    if settings is None or not dataclasses.is_dataclass(settings) \
            or "voice" not in {f.name for f in dataclasses.fields(settings)}:
        return None
    return type(settings)(voice=voice)


def _default_voice(mouth) -> str:
    """The voice the mouth was built with, kept the first time it is changed."""
    kept = getattr(mouth, "_pointe_default_voice", None)
    if kept is None:
        kept = str(getattr(getattr(mouth, "_settings", None), "voice", "") or "")
        try:
            mouth._pointe_default_voice = kept
        except AttributeError:
            pass
    return kept


def speak_as(ref: VoiceRef, text: str, mouth=None) -> list:
    """The frames that say `text` in `ref`'s voice, in the order they go to the mouth: a settings frame when the mouth
    is in another voice now, then the words. With no mouth to set (a test, a realtime front) only the words."""
    from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame

    frames: list = []
    if mouth is not None:
        default = _default_voice(mouth)
        wanted = ref.voice or default
        current = getattr(mouth, "_pointe_voice", default)
        if wanted and wanted != current:
            delta = _voice_delta(mouth, wanted)
            if delta is not None:
                mouth._pointe_voice = wanted
                frames.append(TTSUpdateSettingsFrame(delta=delta, service=mouth))
    frames.append(TTSSpeakFrame(text))
    return frames
