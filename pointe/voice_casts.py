"""The cast: about twelve voices a vendor, chosen to be far apart, offered before "All voices" (docs/features/voices.md).

Every id and name here is the vendor's own. ElevenLabs' and Soniox's were read from their voice lists with a key on
2026-11-29, Gemini's and OpenAI's and Deepgram's from their documentation the same day, Kokoro's from the model's own
voice files. The word for a voice's character is the vendor's word for it, never Pointe's opinion.

`hz` and `wps` are measured, not claimed: the median pitch and the words a second of one English preview line, made
with bench/voice_cast.py. They say how far apart two voices are (voices.alike) and give the words "lower", "mid" and
"higher". A voice with no measure is described by its character alone. Nothing here says how a voice sounds to a
person, and a voice is never described by gender.

Cartesia has no cast: its voices are read from its API with the person's key.

Standard library only.
"""

from dataclasses import dataclass

EN, HE = "en", "he"
LOWER_HZ, HIGHER_HZ = 135.0, 185.0  # the median pitch under which a voice is "lower" and over which it is "higher"
SLOWER_WPS, QUICK_WPS = 2.6, 3.5  # the pace under which a voice is "slower" and over which it is "quick"


@dataclass(frozen=True)
class Voice:
    id: str  # the vendor's id for it
    name: str
    vendor: str
    character: str = ""  # the vendor's own word
    hz: float | None = None  # median pitch of one preview line, measured
    wps: float | None = None  # words a second in that line, measured
    languages: tuple = ()  # the languages it speaks when the voice decides; () when the model does (any it speaks)
    own: bool = False  # one of the person's own voices at the vendor
    cast: bool = False
    about: str = ""  # the vendor's longer description, when it gives one

    @property
    def pitch(self) -> str:
        if self.hz is None:
            return ""
        return "lower pitch" if self.hz < LOWER_HZ else "higher pitch" if self.hz > HIGHER_HZ else "mid pitch"

    @property
    def pace(self) -> str:
        if self.wps is None:
            return ""
        return "slower" if self.wps < SLOWER_WPS else "quick" if self.wps > QUICK_WPS else ""

    def describe(self) -> str:
        """"Warm · higher pitch · quick": character, pitch, pace; whichever of them is known."""
        return " · ".join(w for w in (self.character, self.pitch, self.pace) if w)

    def speaks(self, language: str) -> bool:
        return not self.languages or language in self.languages

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "vendor": self.vendor, "describe": self.describe(), "pitch": self.pitch,
                "own": self.own, "cast": self.cast, "languages": list(self.languages), **({"about": self.about} if self.about else {})}


def _cast(vendor: str, rows: tuple, languages: tuple = ()) -> tuple:
    return tuple(Voice(id=r[0], name=r[1], vendor=vendor, character=r[2], hz=r[3] if len(r) > 3 else None,
                       wps=r[4] if len(r) > 4 else None, languages=languages, cast=True) for r in rows)


# (id, name, the vendor's word[, hz, wps])
CASTS = {
    "elevenlabs": _cast("elevenlabs", (
        ("cjVigY5qzO86Huf0OWal", "Eric", "Smooth", 180, 3.3),
        ("cgSgspJ2msm6clMCkdW9", "Jessica", "Playful", 214, 3.0),
        ("EXAVITQu4vr4xnSDxMaL", "Sarah", "Reassuring", 227, 3.0),
        ("Xb7hH8MSUJpSbSDYk0k2", "Alice", "Clear", 247, 3.0),
        ("nPczCjzI2devNBz1zQrb", "Brian", "Deep", 132, 3.3),
        ("JBFqnCBsd6RMkjVDRZzb", "George", "Warm", 144, 3.1),
        ("IKne3meq5aSn9XLyUdCD", "Charlie", "Energetic", 154, 3.3),
        ("pFZP5JQG7iQjIQuC4Bku", "Lily", "Velvety", 233, 3.0),
        ("SAz9YHcvj6GT2YYXdXww", "River", "Relaxed", 238, 3.2),
        ("pqHfZKP75CvOlQylNhV4", "Bill", "Wise", 151, 2.9),
        ("XrExE9yKIg1WjnnlVkGX", "Matilda", "Professional", 234, 2.9),
        ("bIHbv24MWmeRgasZH58o", "Will", "Optimist", 128, 3.2),
    )),
    "gemini": _cast("gemini", (
        ("Charon", "Charon", "Informative", 157, 3.8),
        ("Kore", "Kore", "Firm", 186, 3.4),
        ("Puck", "Puck", "Upbeat", 129, 3.7),
        ("Zephyr", "Zephyr", "Bright", 183, 3.1),
        ("Fenrir", "Fenrir", "Excitable", 187, 3.3),
        ("Aoede", "Aoede", "Breezy", 180, 3.4),
        ("Enceladus", "Enceladus", "Breathy", 143, 3.1),
        ("Algenib", "Algenib", "Gravelly", 115, 3.4),
        ("Achernar", "Achernar", "Soft", 250, 3.0),
        ("Gacrux", "Gacrux", "Mature", 148, 3.0),
        ("Sulafat", "Sulafat", "Warm", 191, 3.4),
        ("Vindemiatrix", "Vindemiatrix", "Gentle", 198, 2.8),
    )),
    "openai": _cast("openai", (
        ("ash", "Ash", "", 106, 2.1), ("alloy", "Alloy", "", 136, 3.1), ("ballad", "Ballad", "", 185, 2.7), ("coral", "Coral", "", 229, 3.0),
        ("echo", "Echo", "", 111, 3.1), ("fable", "Fable", "", 115, 3.1), ("onyx", "Onyx", "", 88, 3.1), ("nova", "Nova", "", 163, 3.4),
        ("sage", "Sage", "", 162, 2.4), ("shimmer", "Shimmer", "", 155, 3.2), ("verse", "Verse", "", 135, 2.8), ("marin", "Marin", "", 222, 3.5),
    )),
    "soniox": _cast("soniox", (
        ("Bryce", "Bryce", "Forward", 113, 3.7),
        ("Adrian", "Adrian", "Focused", 115, 3.4),
        ("Grace", "Grace", "Unhurried", 143, 3.3),
        ("Daniel", "Daniel", "Low", 98, 2.7),
        ("Nina", "Nina", "Matey", 174, 3.0),
        ("Emma", "Emma", "Offhand", 235, 3.6),
        ("Owen", "Owen", "Dry", 106, 3.9),
        ("Lucia", "Lucia", "Mature", 174, 3.0),
        ("Isla", "Isla", "Lively", 204, 3.2),
        ("Victoria", "Victoria", "Poised", 170, 3.2),
        ("Cooper", "Cooper", "Bold", 188, 3.7),
        ("Priya", "Priya", "Clear", 245, 3.4),
    )),
    "deepgram": _cast("deepgram", (
        ("aura-2-thalia-en", "Thalia", "Clear"),
        ("aura-2-andromeda-en", "Andromeda", "Casual"),
        ("aura-2-helena-en", "Helena", "Caring"),
        ("aura-2-apollo-en", "Apollo", "Confident"),
        ("aura-2-arcas-en", "Arcas", "Natural"),
        ("aura-2-aries-en", "Aries", "Warm"),
    ), languages=(EN,)),
    "local": _cast("local", (
        ("af_heart", "Heart", "American"), ("af_bella", "Bella", "American"), ("af_nicole", "Nicole", "American"),
        ("am_michael", "Michael", "American"), ("am_fenrir", "Fenrir", "American"), ("bf_emma", "Emma", "British"),
        ("bm_george", "George", "British"),
    ), languages=(EN,)),
    "cartesia": (),
}
# Every voice of a vendor whose list is fixed, beyond its cast: what "All voices" adds without asking anybody.
FIXED = {
    "openai": ("cedar",),
    "gemini": ("Leda", "Orus", "Callirrhoe", "Autonoe", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Rasalgethi",
               "Laomedeia", "Alnilam", "Schedar", "Pulcherrima", "Achird", "Zubenelgenubi", "Sadachbia", "Sadaltager"),
}
# The voice a mouth speaks with when none is named (vendors.build_mouth); Cartesia has none.
DEFAULT = {"elevenlabs": "cjVigY5qzO86Huf0OWal", "gemini": "Charon", "openai": "ash", "soniox": "Bryce",
           "deepgram": "aura-2-thalia-en", "local": "af_heart"}
