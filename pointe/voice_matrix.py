"""What each voice vendor can do, in one place (docs/features/voices.md).

The daemon, the page, both apps and `pointe doctor` ask this module which voice features work with the keys a person
has. A feature the voice in use does badly, or not at all, is shown greyed with one line of reason, the vendor that
does it best, and how to add that vendor's key. Nothing is hidden and nothing is blocked.

Each row is one mouth: a vendor and a model. A fact is one of two kinds, and the row says which:

- measured by Pointe: first audio and Hebrew word error, from bench/results/tts.md (docs/benchmarks.md, "Mouth");
- stated by the vendor: read in its own documentation on CHECKED, at the addresses in `sources`.

How a voice sounds to a person is not measured for any vendor.

    python3 -I pointe/voice_matrix.py     the table, as docs/features/voices.md carries it

Standard library only: the doctor and tools/build_docs.py import it without the project's packages.
"""

from dataclasses import dataclass

CHECKED = "2026-11-29"  # the day every vendor page below was read
MEASURED = "docs/benchmarks.md, \"Mouth (text to speech), 2026-11-05/06\""
LOCAL = "local"
# Why the vendors' own speed settings are not used. Measured 2026-11-30 on one line asked for at 0.8x, 1x and 1.2x:
# ElevenLabs v4 Turbo 4.07, 4.15, 4.00 s (ignored); v3 Conversational 4.61, 4.31, 3.90; Flash v2.5 3.69, 3.00, 2.32;
# Soniox 4.18, 4.05, 3.50; OpenAI 6.28, 5.67, 4.08. Gemini has none.
SPEED_NOTE = "Pointe sets the speed itself, 0.8× to 1.5× with the pitch kept, so it is the same on every voice."
STREAM_BAR_MS = 500  # read-as-written needs the first audio at the median inside this (the plan's p95 bar for speech)


@dataclass(frozen=True)
class Mouth:
    id: str  # "vendor:model", as CLAUDE_VOICE_MOUTH names it
    name: str  # as a screen says it
    hebrew: bool  # speaks Hebrew: measured where hebrew_wer is given, else the vendor's own language list
    languages: str  # the vendor's own count
    speed: tuple | None  # the vendor's own speed range, as it documents it; None: no number. Not used: see SPEED_NOTE
    streaming: str  # how audio arrives as it is made; "" when it does not
    voices: str  # "api": a list endpoint; "fixed": a documented list; "file": the voices in the local model
    own_voices: bool  # the list endpoint returns the person's own voices
    style: str  # SSML, tags or a style prompt, in the vendor's words
    usd_per_1k: float | None  # dollars per 1,000 letters; None when free
    cost_note: str
    sources: tuple
    built: bool = True  # Pointe can speak with it today
    not_built: str = ""  # why not, when it cannot
    first_audio_ms: tuple | None = None  # (p50, p95), measured by Pointe
    hebrew_wer: float | None = None  # measured by Pointe
    vendor_latency: str = ""  # the vendor's own claim, quoted
    live: bool = True  # run against the vendor by Pointe; False: built on Pipecat's service and never run with a key
    note: str = ""

    @property
    def vendor(self) -> str:
        return self.id.split(":")[0]

    @property
    def local(self) -> bool:
        return self.vendor == LOCAL


_EL = ("https://elevenlabs.io/docs/overview/models", "https://elevenlabs.io/docs/api-reference/voices/search",
       "https://elevenlabs.io/pricing/api")
_EL_STYLE = "audio tags in square brackets on v3 and v4; no SSML breaks there"

MOUTHS = (
    Mouth("elevenlabs:eleven_v4_turbo", "ElevenLabs v4 Turbo", True, "90+", (0.7, 1.2), "HTTP stream", "api", True,
          _EL_STYLE, 0.04, "$0.04 per 1,000 characters", _EL, first_audio_ms=(213, 309), hebrew_wer=0.02,
          vendor_latency="median latency of ~100ms, excluding application and network latency"),
    Mouth("elevenlabs:eleven_v3_conversational", "ElevenLabs v3 Conversational", True, "70+", (0.7, 1.2), "HTTP stream",
          "api", True, _EL_STYLE, 0.04, "$0.04 per 1,000 characters", _EL, first_audio_ms=(181, 205), hebrew_wer=0.05,
          vendor_latency="~165ms"),
    Mouth("elevenlabs:eleven_flash_v2_5", "ElevenLabs Flash v2.5", False, "32", (0.7, 1.2), "HTTP stream", "api", True,
          "SSML break tags", 0.04, "$0.04 per 1,000 characters", _EL, first_audio_ms=(174, 182), hebrew_wer=1.11,
          vendor_latency="~100ms", note="Hebrew is not in its language list, and the measured run could not be understood."),
    Mouth("soniox:tts-rt-v2", "Soniox", True, "60+", (0.7, 1.3), "WebSocket", "api", False,
          "tags in square brackets, in English", 0.05, "by tokens: about $0.70 an hour of speech; about $0.05 per 1,000 "
          "letters in Pointe's benchmark",
          ("https://docs.soniox.com/tts/models", "https://docs.soniox.com/tts/concepts/supported-languages",
           "https://docs.soniox.com/tts/concepts/speech-speed", "https://soniox.com/pricing"),
          first_audio_ms=(301, 326), hebrew_wer=0.02),
    Mouth("gemini:gemini-3.8-flash-lite-tts", "Gemini Flash-Lite", True, "100+", None, "one stream per reply", "fixed",
          False, "a style prompt and tags in angle brackets", 0.012,
          "by tokens: about $0.012 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01",
          ("https://aistudio.google.com/docs/speech-generation", "https://aistudio.google.com/docs/pricing"),
          first_audio_ms=(441, 534), hebrew_wer=0.02),
    Mouth("gemini:gemini-3.8-flash-tts", "Gemini Flash", True, "130+", None, "one stream per reply", "fixed", False,
          "a style prompt and tags in angle brackets", 0.018,
          "by tokens: about $0.018 per 1,000 letters in Pointe's benchmark; Google doubles the price on 2027-01-01",
          ("https://aistudio.google.com/docs/speech-generation", "https://aistudio.google.com/docs/pricing"),
          first_audio_ms=(733, 961), hebrew_wer=0.02),
    Mouth("openai:gpt-4o-mini-tts", "OpenAI", True, "Whisper's list", (0.25, 4.0), "HTTP chunks", "fixed", False,
          "an instructions prompt", 0.035, "by tokens: about $0.035 per 1,000 letters in Pointe's benchmark",
          ("https://developers.openai.com/api/docs/guides/text-to-speech", "https://developers.openai.com/api/docs/deprecations",
           "https://developers.openai.com/api/docs/pricing"),
          first_audio_ms=(799, 1815), hebrew_wer=0.03,
          note="OpenAI shuts this model and its speech endpoint down on 2027-01-06. Its voices are tuned for English."),
    Mouth("cartesia:sonic-3.6", "Cartesia Sonic", True, "44", (0.6, 1.5), "HTTP stream", "api", True,
          "SSML tags for speed, volume, emotion and breaks", 0.05,
          "one credit a character: $0.05 per 1,000 on the Pro plan, $0.038 to $0.065 past a plan's credits",
          ("https://docs.cartesia.ai/build-with-cartesia/tts-models/latest", "https://docs.cartesia.ai/api-reference/voices/list",
           "https://docs.cartesia.ai/build-with-cartesia/capability-guides/volume-speed-emotion", "https://cartesia.ai/pricing"),
          vendor_latency="first audio in under 90ms", live=False),
    Mouth("deepgram:aura-2", "Deepgram Aura-2", False, "7", (0.7, 1.5), "HTTP chunks", "fixed", False,
          "no SSML and no emotion control", 0.03, "$0.030 per 1,000 characters",
          ("https://developers.deepgram.com/docs/tts-models-languages-overview", "https://developers.deepgram.com/docs/tts-voice-controls",
           "https://deepgram.com/pricing"), live=False,
          note="English, Spanish, German, French, Dutch, Italian and Japanese. No Hebrew."),
    Mouth("local:kokoro-mlx", "This Mac (Kokoro)", False, "9", (0.5, 2.0), "a sentence at a time", "file", False,
          "none", None, "free: it runs on this Mac", ("https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md",),
          first_audio_ms=(185, 185),
          note="Pointe runs its American and British English voices. Kokoro has no Hebrew: a measured run spoke Hebrew "
               "as letter names."),
    Mouth("azure:neural", "Azure AI Speech", True, "100+", (0.5, 2.0), "HTTP stream", "api", False,
          "SSML, with speaking styles on some voices", 0.015, "$15 per 1 million characters; 0.5 million free a month",
          ("https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support?tabs=tts",
           "https://learn.microsoft.com/en-us/azure/ai-services/speech-service/rest-text-to-speech",
           "https://prices.azure.com/api/retail/prices"),
          built=False, not_built="it needs a key and a region, and two Hebrew voices are all it has; Pipecat's service "
                                 "for it needs Microsoft's SDK, a new dependency"),
    Mouth("google-cloud:chirp3-hd", "Google Cloud Text-to-Speech", True, "he-IL: 38 voices", (0.25, 2.0), "gRPC only",
          "api", False, "SSML, not while streaming", 0.03, "$30 per 1 million characters; 1 million free a month",
          ("https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd", "https://cloud.google.com/text-to-speech/pricing",
           "https://docs.cloud.google.com/text-to-speech/docs/create-audio-text-command-line"),
          built=False, not_built="its documentation shows a service account and no plain API key, so one key is not "
                                 "enough; a Gemini key speaks with the same 30 voices"),
)
BY_ID = {m.id: m for m in MOUTHS}
VENDOR_NAMES = {"elevenlabs": "ElevenLabs", "soniox": "Soniox", "gemini": "Gemini", "openai": "OpenAI",
                "cartesia": "Cartesia", "deepgram": "Deepgram", LOCAL: "this Mac", "azure": "Azure",
                "google-cloud": "Google Cloud"}


def mouth(choice: str) -> Mouth | None:
    """The row for a mouth as the daemon names it ("vendor:model[:voice]"); a model not listed takes its vendor's first."""
    vendor, _, rest = (choice or "").partition(":")
    model = rest.split(":")[0]
    if vendor == "deepgram":
        model = "aura-2"  # its voice is its model's name
    if vendor == LOCAL:
        model = "kokoro-mlx"  # the ONNX Kokoro has the same voices and limits
    return BY_ID.get(f"{vendor}:{model}") or next((m for m in MOUTHS if m.vendor == vendor and m.built), None)


# ---------- the features, and what each needs of a mouth ----------

# The words, on the page (ui_voices.html) and in both apps (VoicesCopy), word for word (tests/test_voice_matrix.py).
COPY = {
    "title": "Voices",
    "lede": "Pointe's voice says approvals, status and summaries. An agent's voice says only that agent's own words, "
            "so you always know who is talking.",
    "features": "What this voice can do",
    "vendors": "Where voices come from",
    "vendorsHint": "Time to the first sound, and the price of 1,000 letters, as measured in Pointe's benchmarks. "
                   "A vendor Pointe has not run says so.",
    "hebrew": "Hebrew voices",
    "speed": "Speaking speed",
    "streaming": "Read as written",
    "agentVoices": "A voice for each agent",
    "previews": "Hear a voice before you choose",
    "ownVoices": "Your own voices",
    "localVoice": "A voice that stays on this Mac",
    "alike": "{a} and {b} sound alike. In one call you may not tell them apart.",
    "pickForMe": "Pick for me",
    "allVoices": "All voices",
    "favourites": "Favourites",
    "notMeasured": "not run by Pointe",
    "pointeEn": "Pointe, English",
    "pointeHe": "Pointe, Hebrew",
    "choosing": "Choosing the voice of",
    "speaksHebrew": "Speaks Hebrew",
    "notInUse": "Not in use",
    "search": "Search voices",
    "play": "Play sample",
    "use": "Use",
    "inUse": "In use",
    "yours": "Yours",
    "editLine": "Edit the line",
    "previewNote": "A preview is made with your own key and kept on this Mac, so hearing it again is free. One costs less "
                   "than a cent.",
    "nextCall": "The next call speaks with it.",
    "englishOnly": "English only",
    "hebrewToo": "Hebrew",
    "free": "free",
    "noAgents": "No agents yet. Each agent you connect gets a voice of its own here.",
    "failed": "The voices did not load from the Mac.",
    "pointesVoice": "Pointe's voice",
    "agents": "Agents",
    "english": "English",
    "hebrewLanguage": "Hebrew",
    "both": "Both",
    "higher": "Higher",
    "lower": "Lower",
    "voice": "Voice",
    "stop": "Stop the sample",
    "useFor": "Use {voice} for {who}",
    "voiceOf": "Voice of {who}",
    "previewFailed": "The sample could not be played.",
}
FEATURES = ("hebrew", "speed", "streaming", "agentVoices", "previews", "ownVoices", "localVoice")


def does(m: Mouth, feature: str) -> bool:
    """Whether a mouth does a feature well enough to offer it."""
    if feature == "hebrew":
        return m.hebrew
    if feature == "speed":
        return True  # made by Pointe after the voice (timestretch.py), whatever the vendor's own setting does
    if feature == "streaming":
        return bool(m.streaming) and (m.first_audio_ms is None or m.first_audio_ms[0] <= STREAM_BAR_MS)
    if feature == "ownVoices":
        return m.own_voices
    if feature == "localVoice":
        return m.local
    return True  # a voice for each agent, and previews: every mouth takes a voice per request


def _why_not(m: Mouth, feature: str) -> str:
    if feature == "hebrew":
        if m.local:
            return "The voice on this Mac speaks English only."
        return f"{m.name} does not speak Hebrew" + (f": its Hebrew could not be understood in Pointe's benchmark."
                                                    if m.hebrew_wer and m.hebrew_wer > 0.5 else ".")
    if feature == "streaming":
        return (f"{m.name} takes {m.first_audio_ms[0] / 1000:.1f} s to start speaking, so a reply read as it is written "
                "would lag.") if m.streaming else f"{m.name} sends its audio only when all of it is made."
    if feature == "ownVoices":
        return f"{m.name} has no voices of your own to list."
    if feature == "localVoice":
        return f"{m.name} is a cloud voice: your words go to it to be spoken."
    return ""


def best(feature: str) -> Mouth:
    """The mouth that does a feature best: the ones Pointe has run before the ones it has not, then the first audio."""
    able = {}  # one row a vendor: its first model that does it, which is the one Pointe picks by default
    for m in MOUTHS:
        if m.built and does(m, feature) and (feature == "localVoice" or not m.local):
            able.setdefault(m.vendor, m)
    able = list(able.values())
    return min(able, key=lambda m: (not m.live, m.first_audio_ms[0] if m.first_audio_ms else 10_000, MOUTHS.index(m)))


def key_command(vendor: str) -> str:
    return f"pointe key {vendor}"


def suggestion(feature: str, present: set, voice_local: bool = False) -> dict:
    """How to get a feature the mouth in use lacks: the best vendor for it, and the one step that is missing."""
    to = best(feature)
    name = VENDOR_NAMES[to.vendor]
    title = COPY[feature]
    if to.local:
        return {"vendor": LOCAL, "mouth": to.id, "command": "pointe local voice",
                "line": f"{title}: switch to the setup Voice stays on your Mac, pointe local voice"}
    if voice_local:
        return {"vendor": to.vendor, "mouth": to.id, "command": "pointe local off",
                "line": f"{title}: needs a cloud voice. Turn Voice stays on your Mac off, pointe local off"
                        + ("" if to.vendor in present else f", then add {_a(name)} key, {key_command(to.vendor)}")}
    if to.vendor not in present:
        return {"vendor": to.vendor, "mouth": to.id, "command": key_command(to.vendor),
                "line": f"{title}: add {_a(name)} key, {key_command(to.vendor)}"}
    return {"vendor": to.vendor, "mouth": to.id, "command": "",
            "line": f"{title}: choose {to.name} in Settings, Voices. Its key is already saved"}


def _a(name: str) -> str:
    return f"{'an' if name[0] in 'AEIOU' else 'a'} {name}"


def features(choice: str, present: set, voice_local: bool = False) -> list[dict]:
    """Every voice feature for the mouth in use (`choice`) and the vendors whose key is saved (`present`): "ok", or
    "greyed" with one line of reason and a suggestion. `voice_local`: the setup keeps audio on this Mac."""
    m = mouth(choice)
    out = []
    for feature in FEATURES:
        row = {"id": feature, "title": COPY[feature]}
        if m is None:
            row |= {"state": "greyed", "reason": "No voice is set up yet.", "suggest": suggestion(feature, present)}
        elif feature == "previews" and not m.local and m.vendor not in present:
            row |= {"state": "greyed", "reason": f"A preview is made with your own {VENDOR_NAMES[m.vendor]} key, and none is saved.",
                    "suggest": {"vendor": m.vendor, "mouth": m.id, "command": key_command(m.vendor),
                                "line": f"{COPY[feature]}: add {_a(VENDOR_NAMES[m.vendor])} key, {key_command(m.vendor)}"}}
        elif does(m, feature):
            row |= {"state": "ok"}
            if feature == "speed":
                row["note"] = SPEED_NOTE
            if not m.live and feature in ("hebrew", "streaming"):
                row["note"] = f"{m.name} says so; Pointe has not run it."
        else:
            row |= {"state": "greyed", "reason": _why_not(m, feature), "suggest": suggestion(feature, present, voice_local)}
        out.append(row)
    return out


def vendors(choice: str, present: set) -> list[dict]:
    """The comparison a screen shows under "Where voices come from": one row per mouth Pointe can speak with."""
    mine = mouth(choice)
    rows = []
    for m in MOUTHS:
        if not m.built:
            continue
        rows.append({"id": m.id, "vendor": m.vendor, "name": m.name, "in_use": mine is not None and m.id == mine.id,
                     "key": m.local or m.vendor in present, "hebrew": m.hebrew,
                     "first_audio_ms": m.first_audio_ms[0] if m.first_audio_ms else None,
                     "usd_per_1k": m.usd_per_1k, "local": m.local, "live": m.live, "speed": m.speed is not None,
                     "command": "" if m.local or m.vendor in present else key_command(m.vendor), "note": m.note})
    return rows


def doctor_lines(choice: str, present: set, voice_local: bool = False) -> list[str]:
    """`pointe doctor`'s "Voice" block: each feature, and for a greyed one why and what to do."""
    m = mouth(choice)
    lines = [f"Voice ({m.name if m else 'none'}):"]
    for row in features(choice, present, voice_local):
        if row["state"] == "ok":
            lines.append(f"  ok       {row['title']}" + (f" ({row['note']})" if row.get("note") else ""))
        else:
            lines.append(f"  greyed   {row['title']}: {row['reason']}")
            lines.append(f"           {row['suggest']['line']}")
    return lines


# ---------- the table, for the docs ----------

def _speed(m: Mouth) -> str:
    return (f"0.8 to 1.5, by Pointe (its own: {m.speed[0]:g} to {m.speed[1]:g})" if m.speed
            else "0.8 to 1.5, by Pointe (its own: none)")


def _first(m: Mouth) -> str:
    if m.first_audio_ms:
        return f"{m.first_audio_ms[0]} / {m.first_audio_ms[1]} ms" if m.first_audio_ms[0] != m.first_audio_ms[1] else f"{m.first_audio_ms[0]} ms"
    return f"not measured ({m.vendor_latency})" if m.vendor_latency else "not measured"


def _hebrew(m: Mouth) -> str:
    if m.hebrew_wer is not None:
        return f"{'yes' if m.hebrew else '**no**'}, word error {m.hebrew_wer:.2f}"
    return ("yes" if m.hebrew else "**no**") + ", by its language list"


def table() -> str:
    head = ("| Mouth | Hebrew | Languages | Speed | Streaming | First audio p50 / p95 | Voice list | Style | Cost | Runs | In Pointe |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|")
    rows = []
    for m in MOUTHS:
        voices = {"api": "an API" + (", with your own voices" if m.own_voices else ""), "fixed": "a fixed list",
                  "file": "the model's own file"}[m.voices]
        state = ("yes" if m.live else "yes, never run with a key") if m.built else f"no: {m.not_built}"
        rows.append(f"| {m.name} `{m.id}` | {_hebrew(m)} | {m.languages} | {_speed(m)} | {m.streaming} | {_first(m)} | "
                    f"{voices} | {m.style} | {m.cost_note} | {'this Mac' if m.local else 'cloud'} | {state} |")
    sources = "\n".join(f"- {m.name}: " + ", ".join(m.sources) for m in MOUTHS)
    return (f"{head}\n" + "\n".join(rows) + f"\n\nFirst audio and word error are Pointe's own measurements ({MEASURED}). "
            f"Everything else is from each vendor's documentation, read on {CHECKED}:\n\n{sources}")


if __name__ == "__main__":
    print(table())
