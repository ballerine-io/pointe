"""Whose voice says a line (design: voice means source), and the voices a person chooses from
(docs/features/voices.md).

The seam between the direct conversation and the voices work: the conversation asks `voice_for` whose voice a line is
in and hands the mouth what `speak_as` returns; it never builds a speech frame for an agent's words any other way.

    voice_for(agent)            the voice of an agent (its name), or of Pointe itself (None)
    speak_as(ref, text, mouth)  the frames that say `text` in that voice, in order, for the call's mouth

Three rules live here, with tests (tests/test_voices_seam.py, tests/test_voices.py):

- An agent's voice says only that agent's own words. Everything Pointe writes (an approval's read-out, a status line,
  an error, a summary) is said with `voice_for(None)`.
- `speak_as` always leaves the mouth in the voice it was asked for: a line of Pointe's after an agent's line switches
  back, so no later line is said in the agent's voice by accident.
- A line nobody passed through `speak_as` is Pointe's: `VoiceOut`, in the pipeline before the mouth, puts the mouth in
  Pointe's voice for the line's language first. So a new voice is heard from the next utterance on, and a line that
  forgot to say whose it is can never come out in an agent's voice.

One vendor speaks in a call (vendors.build_mouth builds one mouth). A voice is kept for each vendor, so changing the
vendor does not lose the choices made for another. What each vendor can do is voice_matrix.py; the casts are
voice_casts.py. The daemon sets the hooks below; with none set this module still answers, with the mouth's own voice.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pointe import links
from pointe import voice_casts
from pointe import voice_matrix
from pointe.voice_casts import EN, HE, Voice

LANGUAGES = (EN, HE)


@dataclass(frozen=True)
class VoiceRef:
    owner: str = ""  # whose words this voice says: an agent's name, or "" for Pointe itself
    vendor: str = ""  # the vendor it belongs to; "" for the mouth the call already runs
    voice: str = ""  # the vendor's id for it; "" for that mouth's own default voice
    speed: float | None = None  # None: the device's speed (quick settings)
    language: str = ""  # the language it was asked for ("he", "en"); "" when not asked
    fallback: str = ""  # why this is not the owner's own voice, in words for the screen; "" when it is

    @property
    def is_pointe(self) -> bool:
        return not self.owner


POINTE = VoiceRef()

# ---------- set by the daemon ----------

# An agent's name (and a language, "" for any) -> the voice id its profile holds, "" for none.
CONFIGURED: Callable[[str, str], str] = lambda agent, language: ""  # noqa: E731
MOUTH: Callable[[], str] = lambda: ""  # noqa: E731  the call's mouth, "vendor:model[:voice]"; "" when none is known
PREFS = None  # prefs.Prefs, or a function that gives it: where the choices are kept ("voices.pointe", "voices.agents", ...)
AGENTS: Callable[[], list] = lambda: []  # noqa: E731  the names of the agents in the voice, oldest first


def _vendor(choice: str | None = None) -> str:
    return (MOUTH() if choice is None else choice).split(":")[0]


def _store():
    return PREFS() if callable(PREFS) else PREFS


def _pref(key: str) -> dict:
    try:
        return _store().get(key) if _store() is not None else {}
    except Exception:
        return {}


# ---------- the settings, as prefs.py checks them ----------

_ID = re.compile(r"[\w.\-]{1,80}")
_NAME = re.compile(r"[^\x00-\x1f]{1,64}")


def valid_pointe(value) -> bool:
    """"voices.pointe": {vendor: {"en" | "he": voice id}}."""
    return isinstance(value, dict) and len(value) <= 16 and all(
        isinstance(v, str) and _ID.fullmatch(v) and isinstance(by, dict) and all(
            lang in LANGUAGES and isinstance(voice, str) and _ID.fullmatch(voice) for lang, voice in by.items())
        for v, by in value.items())


def valid_agents(value) -> bool:
    """"voices.agents": {agent name: {vendor: voice id}}."""
    return isinstance(value, dict) and len(value) <= 64 and all(
        isinstance(name, str) and _NAME.fullmatch(name) and isinstance(by, dict) and len(by) <= 16 and all(
            isinstance(v, str) and _ID.fullmatch(v) and isinstance(voice, str) and _ID.fullmatch(voice) for v, voice in by.items())
        for name, by in value.items())


def valid_favourites(value) -> bool:
    """"voices.favourites": {vendor: [voice id]}."""
    return isinstance(value, dict) and len(value) <= 16 and all(
        isinstance(v, str) and _ID.fullmatch(v) and isinstance(ids, list) and len(ids) <= 200
        and all(isinstance(i, str) and _ID.fullmatch(i) for i in ids) for v, ids in value.items())


SAMPLE_MAX = 160


def valid_sample(value) -> bool:
    """"voices.sample": {"en" | "he": the line a preview says}; "{name}" in it is who is speaking."""
    return isinstance(value, dict) and all(lang in LANGUAGES and isinstance(text, str) and 0 < len(text.strip()) <= SAMPLE_MAX
                                           and "\n" not in text for lang, text in value.items())


# ---------- the catalog ----------

LIBRARY_SECS = 600
_library: dict[str, tuple[float, list]] = {}  # vendor -> (when read, its voices): the vendor's list, kept for ten minutes


def cast(vendor: str) -> list[Voice]:
    return list(voice_casts.CASTS.get(vendor, ()))


def _fixed(vendor: str) -> list[Voice]:
    return [Voice(id=v, name=v[:1].upper() + v[1:], vendor=vendor) for v in voice_casts.FIXED.get(vendor, ())]


def known(vendor: str) -> list[Voice]:
    """The cast, then what the vendor's list last gave (the person's own voices first), each voice once."""
    seen, out = set(), []
    read = _library.get(vendor, (0, []))[1]
    for voice in [*cast(vendor), *(v for v in read if v.own), *(v for v in read if not v.own), *_fixed(vendor)]:
        if voice.id not in seen:
            seen.add(voice.id)
            out.append(voice)
    return out


def find(vendor: str, voice_id: str) -> Voice | None:
    """The voice with this id, as far as it is known; one chosen from a list no longer in memory keeps its id as its name."""
    if not voice_id:
        return None
    return next((v for v in known(vendor) if v.id == voice_id), None) or Voice(id=voice_id, name=voice_id, vendor=vendor)


def parse_elevenlabs(body: dict) -> list[Voice]:
    """GET /v2/voices. A name there is "Jessica - Playful, Bright, Warm": the name, then the vendor's words."""
    out = []
    for v in body.get("voices") or []:
        name, _, words = str(v.get("name") or "").partition(" - ")
        own = bool(v.get("is_owner")) or v.get("category") in ("cloned", "generated", "professional")
        character = re.split(r"[,\s]", words.strip())[0] if words.strip() else str((v.get("labels") or {}).get("descriptive") or "")
        out.append(Voice(id=str(v.get("voice_id") or ""), name=name.strip()[:60], vendor="elevenlabs",
                         character=character[:1].upper() + character[1:24], own=own, about=str(v.get("description") or "")[:200]))
    return [v for v in out if _ID.fullmatch(v.id) and v.name]


def parse_soniox(body: dict, model: str) -> list[Voice]:
    """GET /v1/tts-models: each model's voices, by name."""
    models = body.get("models") if isinstance(body, dict) else body
    mine = next((m for m in models or [] if m.get("id") == model), None) or next(iter(models or []), {})
    return [Voice(id=str(v["id"]), name=str(v["id"]), vendor="soniox", about=str(v.get("description") or "")[:200])
            for v in mine.get("voices") or [] if _ID.fullmatch(str(v.get("id") or ""))]


def parse_cartesia(body) -> list[Voice]:
    """GET /voices: a page of voices, each with the language it was made for."""
    rows = body.get("data") if isinstance(body, dict) else body
    out = []
    for v in rows or []:
        language = str(v.get("language") or "")
        out.append(Voice(id=str(v.get("id") or ""), name=str(v.get("name") or "")[:60], vendor="cartesia",
                         languages=(language,) if language else (), own=bool(v.get("is_owner")),
                         about=str(v.get("description") or "")[:200]))
    return [v for v in out if _ID.fullmatch(v.id) and v.name]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a key is never sent on to wherever a redirect points


def _get(url: str, headers: dict) -> dict:
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(urllib.request.Request(url, headers=headers), timeout=15) as response:
        return json.loads(response.read(4_000_000))


FETCH: Callable[[str, dict], dict] = _get  # tests give their own: no test reaches a vendor
ELEVENLABS_PAGES = 5  # 100 voices a page: an account's own and saved voices


def _read(vendor: str, key: str, model: str) -> list[Voice]:
    if vendor == "elevenlabs":
        out, token = [], ""
        for _ in range(ELEVENLABS_PAGES):
            query = {"page_size": "100", "voice_type": "non-community", **({"next_page_token": token} if token else {})}
            body = FETCH("https://api.elevenlabs.io/v2/voices?" + urllib.parse.urlencode(query), {"xi-api-key": key})
            out += parse_elevenlabs(body)
            token = body.get("next_page_token") or ""
            if not body.get("has_more") or not token:
                break
        return out
    if vendor == "soniox":
        return parse_soniox(FETCH("https://api.soniox.com/v1/tts-models", {"Authorization": f"Bearer {key}"}), model)
    if vendor == "cartesia":
        return parse_cartesia(FETCH("https://api.cartesia.ai/voices?limit=100",
                                    {"X-API-Key": key, "Cartesia-Version": "2026-03-01"}))
    return []


class NoKey(Exception):
    """A vendor was about to be asked with no key for it: nothing is sent."""


async def library(choice: str | None = None, fresh: bool = False) -> list[Voice]:
    """"All voices" for the mouth in use: the cast, the person's own voices and the vendor's list, read with their key
    and kept for ten minutes. A vendor with a fixed list, and the voice on this Mac, answer without asking anybody."""
    from pointe import vendors

    choice = MOUTH() if choice is None else choice
    vendor = _vendor(choice)
    row = voice_matrix.mouth(choice)
    if row is None or row.voices != "api":
        return known(vendor)
    if not vendors.has(vendor):
        raise NoKey(vendor)
    at, _ = _library.get(vendor, (0.0, []))
    if fresh or time.time() - at > LIBRARY_SECS:
        read = await asyncio.to_thread(_read, vendor, vendors.key(vendor), choice.split(":")[1] if ":" in choice else "")
        _library[vendor] = (time.time(), read)
    return known(vendor)


# ---------- far apart, and alike ----------

ALIKE_SEMITONES = 2.0  # two measured voices closer than this in pitch,
ALIKE_PACE = 0.10  # and within a tenth in pace, are hard to tell apart in one call


def semitones(a: Voice, b: Voice) -> float | None:
    return abs(12 * math.log2(a.hz / b.hz)) if a.hz and b.hz else None


def alike(a: Voice, b: Voice) -> bool:
    """The same voice, or two whose measured pitch and pace are close. Voices never measured are alike only when they
    are the same voice: nothing is claimed about a voice nobody measured."""
    if a.vendor == b.vendor and a.id == b.id:
        return True
    apart = semitones(a, b)
    if apart is None or not a.wps or not b.wps:
        return False
    return apart < ALIKE_SEMITONES and abs(a.wps - b.wps) / max(a.wps, b.wps) < ALIKE_PACE


def distance(a: Voice, b: Voice) -> float:
    """How far apart two voices are, for choosing one: semitones of pitch, a little for pace and for another character.
    Unmeasured voices are one apart when they differ."""
    if a.vendor == b.vendor and a.id == b.id:
        return 0.0
    apart = semitones(a, b)
    if apart is None:
        return 1.0 + (0.5 if a.character != b.character else 0.0)
    pace = abs(a.wps - b.wps) / max(a.wps, b.wps) if a.wps and b.wps else 0.0
    return apart + 10 * pace + (0.5 if a.character != b.character else 0.0)


def farthest(taken: list[Voice], among: list[Voice], language: str = "") -> Voice | None:
    """The voice of `among` farthest from every voice in `taken`: the first one nobody has, when nothing is measured."""
    able = [v for v in among if not language or v.speaks(language)]
    if not able:
        return None
    return max(able, key=lambda v: (min((distance(v, t) for t in taken), default=99.0), -able.index(v)))


# ---------- whose voice ----------

def default_voice(choice: str | None = None) -> str:
    """The voice the mouth speaks with when nobody chose: the one named in its own setting, else the vendor's."""
    choice = MOUTH() if choice is None else choice
    parts = choice.split(":")
    return (parts[2] if len(parts) > 2 and parts[2] else "") or voice_casts.DEFAULT.get(parts[0], "")


def pointe_voice(language: str = EN, vendor: str | None = None) -> str:
    """Pointe's own voice for a language with the vendor in use: the one chosen, else the mouth's own."""
    vendor = _vendor() if vendor is None else vendor
    by = _pref("voices.pointe").get(vendor) or {}
    return by.get(language or EN) or by.get(EN) or default_voice()


def _in_use(vendor: str, but: str = "") -> list[Voice]:
    """The voices already speaking for somebody with this vendor: Pointe's, then each agent's."""
    ids = [pointe_voice(lang, vendor) for lang in LANGUAGES]
    ids += [by[vendor] for name, by in _pref("voices.agents").items() if name != but and by.get(vendor)]
    return [v for v in (find(vendor, i) for i in dict.fromkeys(ids)) if v is not None]


def agent_voice(agent: str, language: str = "", vendor: str | None = None) -> str:
    """An agent's voice with the vendor in use: its profile's fallback for this language, else the one chosen on a
    screen (or its profile's Voice, written through choose), else its profile's, else the voice of the cast farthest
    from every voice already in use, which is then kept as its own."""
    vendor = _vendor() if vendor is None else vendor
    if language:  # set for this one language: the most specific choice, never shadowed by a pick kept earlier
        try:
            specific = str(CONFIGURED(agent, language) or "")
            if specific and specific != str(CONFIGURED(agent, "") or ""):
                return specific
        except Exception:
            pass
    chosen = (_pref("voices.agents").get(agent) or {}).get(vendor)
    if chosen:
        return chosen
    try:
        configured = str(CONFIGURED(agent, language) or "")
    except Exception:
        configured = ""
    if configured:
        return configured
    pick = farthest(_in_use(vendor, but=agent), cast(vendor))
    if pick is None:
        return ""
    if _store() is not None:
        try:
            agents = _pref("voices.agents")
            _store().update({"voices.agents": {**agents, agent: {**(agents.get(agent) or {}), vendor: pick.id}}}, by="pointe")
        except Exception:
            pass
    return pick.id


def voice_for(agent: str | None = None, language: str = "") -> VoiceRef:
    """The voice that says `agent`'s own words; Pointe's own voice for None. Never raises. An agent whose voice does
    not speak the language asked for is said in Pointe's voice for that language, and `fallback` says so."""
    try:
        vendor = _vendor()
        if not agent:
            return dataclasses.replace(POINTE, vendor=vendor, voice=pointe_voice(language, vendor) if vendor else "", language=language)
        voice = agent_voice(agent, language, vendor)
        known_voice = find(vendor, voice) if vendor else None
        if known_voice is not None and language and not known_voice.speaks(language):
            return VoiceRef(owner=agent, vendor=vendor, voice=pointe_voice(language, vendor), language=language,
                            fallback=f"{known_voice.name} does not speak {LANGUAGE_NAMES.get(language, language)}: Pointe's voice says it.")
        return VoiceRef(owner=agent, vendor=vendor, voice=voice, language=language)
    except Exception:
        return VoiceRef(owner=agent or "", language=language)


LANGUAGE_NAMES = {EN: "English", HE: "Hebrew"}


def _voice_delta(mouth, voice: str, language: str = ""):
    """The settings change that sets a running mouth's voice; None for a mouth with no voice setting. Cartesia is told
    the language with the voice: its request names one, and Pointe speaks two."""
    settings = getattr(mouth, "_settings", None)
    if settings is None or not dataclasses.is_dataclass(settings) \
            or "voice" not in {f.name for f in dataclasses.fields(settings)}:
        return None
    if language and type(mouth).__name__.startswith("Cartesia"):
        return type(settings)(voice=voice, language=language)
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


def _mouth_vendor(mouth) -> str:
    return getattr(mouth, "_pointe_vendor", "") or _vendor()


def _wanted(ref: VoiceRef, mouth) -> str:
    """The voice id the mouth should be in for `ref`: its own default for a ref with no voice, and for a voice of
    another vendor than the mouth's, which it cannot say."""
    foreign = bool(ref.vendor) and bool(_mouth_vendor(mouth)) and ref.vendor != _mouth_vendor(mouth)
    return (ref.voice if not foreign else "") or _default_voice(mouth)


def speak_as(ref: VoiceRef, text: str, mouth=None, exact: bool = False) -> list:
    """The frames that say `text` in `ref`'s voice, in the order they go to the mouth: a settings frame when the mouth
    is in another voice now, then the words. With no mouth to set (a test) only the words. A voice of
    another vendor than the mouth's cannot be said by it: the mouth's own voice says the line.

    The one place a line for the mouth is made, so the last guard on it: a web address is said by its name
    (links.spoken), never read out. `exact`: a read-out a yes approves, said as it was built, every address in it.

    The words carry whose they are (`pointe_ref`). `VoiceOut`, before the mouth, reads it when the line is about to be
    said: frames made ahead of time, with other lines between them, still come out each in its own voice."""
    from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame

    frames: list = []
    if mouth is not None:
        wanted = _wanted(ref, mouth)
        current = getattr(mouth, "_pointe_voice", _default_voice(mouth))
        if wanted and wanted != current:
            delta = _voice_delta(mouth, wanted, ref.language)
            if delta is not None:
                mouth._pointe_voice = wanted
                frames.append(TTSUpdateSettingsFrame(delta=delta, service=mouth))
    words = TTSSpeakFrame(text if exact else links.spoken(text))
    words.pointe_ref = ref
    frames.append(words)
    return frames


def language_of(text: str) -> str:
    return HE if re.search(r"[\u0590-\u05ff]", text or "") else EN


def voice_out(mouth):
    """The processor that sits before the mouth, and the one place that knows which voice the mouth is in when a line
    reaches it. A line from `speak_as` is said in the voice it names; any other line is Pointe's, and is said in
    Pointe's voice for its language. Built here so the daemon adds one line to its pipeline."""
    from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    class VoiceOut(FrameProcessor):
        def __init__(self):
            super().__init__()
            self.current = _default_voice(mouth)

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TTSUpdateSettingsFrame):
                voice = getattr(frame.delta, "voice", None)
                if isinstance(voice, str) and voice:
                    self.current = voice
            elif direction == FrameDirection.DOWNSTREAM and isinstance(frame, TTSSpeakFrame):
                ref = getattr(frame, "pointe_ref", None) or voice_for(None, language_of(frame.text))
                wanted = _wanted(ref, mouth)
                if wanted and wanted != self.current:
                    delta = _voice_delta(mouth, wanted, ref.language or language_of(frame.text))
                    if delta is not None:
                        self.current = wanted
                        try:
                            mouth._pointe_voice = wanted
                        except AttributeError:
                            pass
                        await self.push_frame(TTSUpdateSettingsFrame(delta=delta, service=mouth), direction)
            await self.push_frame(frame, direction)

    return VoiceOut()


def mouth_choice(choice: str) -> str:
    """The mouth as the call builds it: with Pointe's English voice for that vendor, when one was chosen and the
    setting names none."""
    parts = choice.split(":")
    if len(parts) > 2 and parts[2]:
        return choice
    voice = (_pref("voices.pointe").get(parts[0]) or {}).get(EN)
    return ":".join([*parts[:2], voice]) if voice and len(parts) >= 2 else choice


# ---------- what a screen shows ----------

def _who() -> list[tuple[str, Voice | None, str]]:
    """(name, voice, why not its own) for Pointe in each language, then each agent, with the vendor in use."""
    vendor = _vendor()
    out = [(f"Pointe, {LANGUAGE_NAMES[lang]}", find(vendor, pointe_voice(lang, vendor)), "") for lang in LANGUAGES]
    for name in AGENTS():
        out.append((name, find(vendor, agent_voice(name, "", vendor)), ""))
    return out


def alike_pairs() -> list[dict]:
    """Two who would be hard to tell apart in one call: two agents, or an agent and Pointe. Pointe's own two voices may
    be one voice. Nothing is blocked."""
    who = [(name, voice) for name, voice, _ in _who() if voice is not None]
    pointe = [w for w in who if w[0].startswith("Pointe, ")]
    agents = [w for w in who if not w[0].startswith("Pointe, ")]
    pairs, told = [], set()
    for i, (a, voice_a) in enumerate(agents):
        for b, voice_b in agents[i + 1:]:
            if alike(voice_a, voice_b):
                pairs.append({"a": a, "b": b, "line": voice_matrix.COPY["alike"].format(a=a, b=b)})
        if a not in told and any(alike(voice_a, v) for _, v in pointe):
            told.add(a)
            pairs.append({"a": a, "b": "Pointe", "line": voice_matrix.COPY["alike"].format(a=a, b="Pointe")})
    return pairs


def pick_for(agent: str) -> str:
    """"Pick for me": the voice of the cast farthest from everybody else's, kept as the agent's own. "" when the
    vendor in use has no cast to pick from."""
    vendor = _vendor()
    pick = farthest(_in_use(vendor, but=agent), cast(vendor))
    if pick is None or _store() is None:
        return ""
    agents = _pref("voices.agents")
    _store().update({"voices.agents": {**agents, agent: {**(agents.get(agent) or {}), vendor: pick.id}}}, by="app")
    return pick.id


def choose(who: str, voice: str, language: str = EN) -> None:
    """Keep a voice for Pointe ("pointe", in one language) or for an agent, with the vendor in use. ValueError when the
    setting refuses it."""
    vendor = _vendor()
    if not vendor or _store() is None:
        raise ValueError("no voice is set up")
    if who == "pointe":
        kept = _pref("voices.pointe")
        _store().update({"voices.pointe": {**kept, vendor: {**(kept.get(vendor) or {}), language: voice}}})
    else:  # "" for an agent: none chosen, so its profile's or a pick of Pointe's
        kept = _pref("voices.agents")
        by = {k: v for k, v in (kept.get(who) or {}).items() if k != vendor} | ({vendor: voice} if voice else {})
        _store().update({"voices.agents": {**{k: v for k, v in kept.items() if k != who}, **({who: by} if by else {})}})


def favourite(voice: str, on: bool) -> list[str]:
    vendor = _vendor()
    kept = _pref("voices.favourites")
    ids = [i for i in kept.get(vendor) or [] if i != voice] + ([voice] if on else [])
    _store().update({"voices.favourites": {**kept, vendor: ids}})
    return ids


SAMPLES = {EN: "Hi {owner}, this is {name}. I finished, and two things are waiting for you.",
           HE: "היי {owner}, כאן {name}. סיימתי, ושני דברים מחכים לך."}
POINTE_NAMES = {EN: "Pointe", HE: "פוינט"}


def sample_line(language: str, name: str = "", owner: str = "") -> str:
    """The line a preview says: the person's own when they wrote one, with who is speaking in it."""
    language = language if language in LANGUAGES else EN
    template = _pref("voices.sample").get(language) or SAMPLES[language]
    said = template.replace("{name}", name or POINTE_NAMES[language]).replace("{owner}", owner)
    return re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s+", " ", said)).strip()[:SAMPLE_MAX + 80]


def status(present: set, voice_local: bool = False, owner: str = "") -> dict:
    """Everything the Voices screen shows, for the mouth in use: the features with what is greyed and why, the vendors
    compared, whose voice is whose, the voices to choose from, and who sounds alike."""
    choice = MOUTH()
    vendor = _vendor(choice)
    row = voice_matrix.mouth(choice)
    favourites = list(_pref("voices.favourites").get(vendor) or [])
    used: dict[str, list[str]] = {}
    who = _who()
    for name, voice, _ in who:
        if voice is not None:
            used.setdefault(voice.id, []).append(name)
    hebrew = bool(row and row.hebrew)
    listed = [{**v.public(), "favourite": v.id in favourites, "used_by": used.get(v.id, []),
               "hebrew": hebrew and v.speaks(HE)} for v in known(vendor)]
    refs = {name: voice_for(name, "") for name in AGENTS()}
    return {
        "mouth": choice, "vendor": vendor, "name": row.name if row else "",
        "features": voice_matrix.features(choice, present, voice_local),
        "vendors": voice_matrix.vendors(choice, present),
        "pointe": {lang: (v.public() if (v := find(vendor, pointe_voice(lang, vendor))) else None) for lang in LANGUAGES},
        "agents": [{"name": name, "voice": voice.public() if voice else None,
                    "sample": {lang: sample_line(lang, name, owner) for lang in LANGUAGES},
                    **({"fallback": refs[name].fallback} if refs[name].fallback else {})}
                   for name, voice, _ in who if name in refs],
        "voices": listed, "favourites": favourites, "alike": alike_pairs(),
        "sample": {lang: sample_line(lang, owner=owner) for lang in LANGUAGES},
        "sample_template": {lang: _pref("voices.sample").get(lang) or SAMPLES[lang] for lang in LANGUAGES},
        "all": bool(row and (row.voices == "api" or voice_casts.FIXED.get(vendor))),
        "cost": row.cost_note if row else "", "usd_per_1k": row.usd_per_1k if row else None,
    }


# ---------- previews ----------

PREVIEW_RATE = 24000
PREVIEW_MAX = 300  # letters: a sample line, never a way to read out a document
PREVIEWS_KEPT = 300  # files; the oldest go first
NOTABLE_USD = 0.01  # a preview that costs a cent or more says so
STATE_DIR: Path | None = None  # set by the daemon: previews are kept in <state>/voice-previews
SYNTH = None  # tests give their own: async (choice, text, speed) -> PCM bytes at PREVIEW_RATE


def preview_cost(choice: str, text: str) -> float:
    row = voice_matrix.mouth(choice)
    return round(len(text) * (row.usd_per_1k or 0.0) / 1000, 4) if row else 0.0


def _preview_path(choice: str, text: str, speed: float) -> Path | None:
    if STATE_DIR is None:
        return None
    name = hashlib.sha256(json.dumps([choice, text, round(speed, 2), PREVIEW_RATE]).encode()).hexdigest()[:32]
    return Path(STATE_DIR) / "voice-previews" / f"{name}.wav"


def wav(pcm: bytes, rate: int = PREVIEW_RATE) -> bytes:
    import io
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


async def synth(choice: str, text: str, speed: float = 1.0) -> bytes:
    """`text` said by the mouth `choice` ("vendor:model:voice"), as 16-bit mono audio at PREVIEW_RATE: the daemon's own
    mouth in a pipeline of its own, so a preview is the voice a call would have. Nothing reaches the call."""
    import aiohttp
    from pipecat.frames.frames import EndFrame, ErrorFrame, TTSAudioRawFrame, TTSSpeakFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    from pointe import vendors

    chunks, errors = [], []

    class Sink(FrameProcessor):
        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, TTSAudioRawFrame):
                chunks.append(frame.audio)
            elif isinstance(frame, ErrorFrame):
                errors.append(str(frame.error))
            await self.push_frame(frame, direction)

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
        mouth = vendors.build_mouth(choice, PREVIEW_RATE, http)
        task = PipelineTask(Pipeline([mouth, Sink()]), params=PipelineParams(audio_out_sample_rate=PREVIEW_RATE),
                            enable_rtvi=False, idle_timeout_secs=None)
        await task.queue_frames([TTSSpeakFrame(text, append_to_context=False), EndFrame()])
        await asyncio.wait_for(PipelineRunner(handle_sigint=False).run(task), 60)
    if not chunks:
        raise RuntimeError(f"no audio came back ({errors[0][:120] if errors else 'no error given'})")
    from pointe import timestretch  # numpy: loaded for a preview, never by a node that only reads the settings

    return timestretch.stretch(b"".join(chunks), PREVIEW_RATE, speed)  # the speed as a call makes it: after the voice


async def preview(voice: str, text: str, speed: float = 1.0, choice: str | None = None) -> tuple[bytes, bool]:
    """A voice of the mouth in use saying `text`, as a WAV file, and whether it came from the kept copy. Made with the
    person's own key and kept on this machine, so hearing it again asks nobody and costs nothing. NoKey when the
    vendor has no key: nothing is sent."""
    from pointe import vendors

    choice = MOUTH() if choice is None else choice
    vendor = _vendor(choice)
    text = re.sub(r"\s+", " ", text or "").strip()
    if not vendor or not text or len(text) > PREVIEW_MAX or not _ID.fullmatch(voice or ""):
        raise ValueError("a preview needs a voice and a short line")
    if not vendors.has(vendor):
        raise NoKey(vendor)
    full = ":".join([vendor, choice.split(":")[1] if ":" in choice else "", voice])
    path = _preview_path(full, text, speed)
    if path is not None and path.exists():
        os.utime(path)
        return path.read_bytes(), True
    made = wav(await (SYNTH or synth)(full, text, speed))
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        tmp.touch(mode=0o600)
        tmp.write_bytes(made)
        os.replace(tmp, path)
        kept = sorted(path.parent.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        for old in kept[:-PREVIEWS_KEPT]:
            old.unlink(missing_ok=True)
    return made, False
