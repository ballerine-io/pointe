"""An agent's conversation profile (docs/features/direct-conversation.md): how the owner wants one agent to sound and
answer when they talk to it directly. Kept per agent in agents.json, next to its address; no secret is in it.

Part of it is Pointe's own business (the voice, the name as it is said, how the owner's words reach the agent) and is
never sent. The rest is sent to the agent as the brief: one fixed template, filled from the profile, with a short hash
of its content. Each framework receives it the way that framework supports (`deliver`), and Pointe enforces the profile
on its own side whether the agent follows the brief or not (direct.split).

    pointe agent show <name>                  the profile, and the exact brief the agent receives
    pointe agent set <name> <field> <value>   change one field ("" or "default" puts it back)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field, fields

BRIEF_VERSION = 1
STYLE_MAX = 300
NAME_MAX = 40
REFER = ("she", "he", "they", "it")
LANGUAGES = {"follow": "follows me", "he": "Hebrew", "en": "English"}
LENGTHS = ("brief", "concise", "detailed", "thorough")
LONG = {"short": "The short part aloud, the rest on screen", "summarize": "Summarize long replies", "all": "Read all"}
CODE = {"screen": "Screen only", "describe": "Describe"}
PIPES = {"word": "Word for word", "clean": "Cleaned up", "brief": "As a brief"}
SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.2)
ADHERENCE_KEEP = 10
RESEND_AFTER_MISSES = 2
FOLLOWED_BRIEF_WORDS = 2.0  # a said part up to this many times its length still counts as following the brief


@dataclass
class Profile:
    say_as: dict = field(default_factory=dict)  # a spelling per language ("en", "he") for Pointe's own lines
    refer: str = "it"
    voice: str = ""  # a voice id of the mouth in use; "" for the one assigned to it
    voice_fallback: dict = field(default_factory=dict)  # language -> voice id, when `voice` cannot speak it
    speed: float | None = None  # None: the device's own speed
    language: str = "follow"
    length: str = "concise"
    style: str = ""
    call_me: str = ""  # "" is the owner's name (config.json)
    long_replies: str = "short"
    code: str = "screen"
    pipe: str = "word"
    read_back: bool = False
    after_pointe: bool = False  # commands only after "Pointe"
    leave_after: int = 0  # seconds of silence before the conversation is left; 0 never
    notes: bool = True  # the reader keeps notes of the conversation in the background

    @classmethod
    def of(cls, raw) -> "Profile":
        """From what agents.json holds. An unknown or damaged field keeps its default: never fatal."""
        made = cls()
        for key, value in (raw.items() if isinstance(raw, dict) else ()):
            try:
                made.set(key, value)
            except ValueError:
                continue
        return made

    def saved(self) -> dict:
        """Only what differs from the defaults: an untouched agent keeps no profile at all."""
        default = asdict(Profile())
        return {k: v for k, v in asdict(self).items() if v != default[k]}

    def set(self, key: str, value) -> None:
        """One field, checked. Raises ValueError with words for the user."""
        key = str(key).strip().lower().replace("-", "_").replace(" ", "_")
        key = ALIASES.get(key, key)
        if key not in {f.name for f in fields(self)}:
            raise ValueError(f"No such field: {key}. The fields are {', '.join(FIELDS)}.")
        default = getattr(Profile(), key)
        if value is None or (isinstance(value, str) and value.strip().lower() in ("", "default")):
            return setattr(self, key, default)
        if key in ("say_as", "voice_fallback"):
            setattr(self, key, _per_language(key, value))
        elif key in ("read_back", "after_pointe", "notes"):
            setattr(self, key, _flag(key, value))
        elif key == "speed":
            try:
                speed = round(float(value), 1)
            except (TypeError, ValueError):
                speed = 0.0
            if speed not in SPEEDS:
                raise ValueError("The speed is 0.8, 0.9, 1.0, 1.1 or 1.2 (or default, for your device's speed).")
            self.speed = speed
        elif key == "leave_after":
            try:
                secs = int(float(value))
            except (TypeError, ValueError):
                secs = -1
            if not 0 <= secs <= 3600:
                raise ValueError("Leave after silence is a number of seconds up to 3600, or 0 for never.")
            self.leave_after = secs
        else:
            text = " ".join(str(value).split()) if key != "style" else str(value).strip()
            choices = {"refer": REFER, "language": LANGUAGES, "length": LENGTHS, "long_replies": LONG, "code": CODE,
                       "pipe": PIPES}.get(key)
            if choices is not None:
                text = _CHOICE_WORDS.get(text.lower(), text.lower())
                if text not in choices:
                    raise ValueError(f"{FIELDS[key]} is one of: {', '.join(choices)}.")
            elif key == "style" and len(text) > STYLE_MAX:
                raise ValueError(f"The style note is up to {STYLE_MAX} letters; that one has {len(text)}.")
            elif key in ("call_me", "voice") and (len(text) > 80 or not text.isprintable()):
                raise ValueError(f"{FIELDS[key]} is one short line.")
            setattr(self, key, text)


FIELDS = {  # field -> what the screens and the command line call it
    "say_as": "Say the name as", "refer": "Refer to as", "voice": "Voice", "voice_fallback": "Fallback voice",
    "speed": "Speed", "language": "Language", "length": "Reply length", "style": "Style", "call_me": "Call me",
    "long_replies": "Long replies", "code": "Code, tables, links", "pipe": "My words reach it",
    "read_back": "Read my words back before sending", "after_pointe": "Commands only after Pointe",
    "leave_after": "Leave after silence", "notes": "Keep notes",
}
SENT = ("language", "length", "style", "call_me", "long_replies", "code")  # what the brief carries; the rest is Pointe's own
ALIASES = {"name": "say_as", "say": "say_as", "pronoun": "refer", "refer_to_as": "refer", "reply_length": "length",
           "long": "long_replies", "words": "pipe", "fallback": "voice_fallback", "readback": "read_back",
           "keep_notes": "notes", "leave": "leave_after"}
_CHOICE_WORDS = {"hebrew": "he", "english": "en", "follows me": "follow", "follow me": "follow", "word for word": "word",
                 "cleaned up": "clean", "as a brief": "brief", "screen only": "screen", "read all": "all",
                 "her": "she", "him": "he", "them": "they"}


def _flag(key: str, value) -> bool:
    if isinstance(value, bool):
        return value
    said = str(value).strip().lower()
    if said in ("on", "yes", "true", "1"):
        return True
    if said in ("off", "no", "false", "0"):
        return False
    raise ValueError(f"{FIELDS[key]} is on or off.")


def _per_language(key: str, value) -> dict:
    """{"he": "מיקה"} from a dict, or from "he=מיקה en=Mika" on the command line."""
    if isinstance(value, str):
        value = dict(part.split("=", 1) for part in re.split(r"[,\s]+", value.strip()) if "=" in part) or {"en": value.strip()}
    if not isinstance(value, dict):
        raise ValueError(f"{FIELDS[key]} is a spelling per language, like he=מיקה en=Mika.")
    out = {}
    for language, said in value.items():
        language = _CHOICE_WORDS.get(str(language).strip().lower(), str(language).strip().lower())
        said = " ".join(str(said).split())
        if language not in ("he", "en") or not said or len(said) > NAME_MAX or not said.isprintable():
            raise ValueError(f"{FIELDS[key]} is a spelling per language (he, en), each up to {NAME_MAX} letters.")
        out[language] = said
    return out


def spoken_name(profile: Profile, name: str, he: bool = False) -> str:
    """The agent's name as Pointe's own lines say it, in that language."""
    return profile.say_as.get("he" if he else "en") or name


def voice_id(profile: Profile, language: str = "") -> str:
    """The voice id its words are said in: the fallback for a language that has one, else its voice, else ""."""
    return profile.voice_fallback.get(language, "") or profile.voice


def spoken_limit(profile: Profile) -> tuple[int, int]:
    """(words, sentences) of the said part of a reply, from its reply length (conversation.LENGTHS)."""
    from pointe.conversation import LENGTHS as levels

    limit = levels[profile.length if profile.length in levels else "concise"].reply
    return limit.words, limit.sentences


# ---------- the brief ----------

@dataclass(frozen=True)
class Brief:
    text: str  # the whole brief, its header line first
    hash: str  # four hex letters of its content: every message's tag carries it


def brief(profile: Profile, owner: str = "") -> Brief:
    """The text the agent receives, about 70 words. One fixed template: the profile only fills it in."""
    who = " ".join((profile.call_me or owner).split())
    words, count = spoken_limit(profile)
    lines = [(f"{who} is talking to you by voice and hears your reply read aloud. Their name is {who}: use it now and then, not to open every reply." if who else
              "The person writing is talking to you by voice and hears your reply read aloud.")]
    lines.append({"he": "Reply in Hebrew.", "en": "Reply in English."}.get(profile.language,
                                                                          "Reply in the language of their message."))
    plain = ("plain speech, no markdown or lists; describe code, tables and links in words" if profile.code == "describe"
             else "plain speech, no markdown, lists, links or code")
    sentence = "1 sentence" if count == 1 else f"{count} sentences"
    lines.append(f"Aloud: about {words} words, {sentence}, {plain}.")
    if profile.long_replies == "all":
        lines.append("Everything you write is read aloud, so keep to that length.")
    else:
        lines.append('More than that goes after a line "---": they see it on their screen, it is not read.')
    if profile.style:
        lines.append(f"Style they asked for: {profile.style}")
    body = "\n".join(lines)
    digest = hashlib.sha256(f"v{BRIEF_VERSION}\n{body}".encode()).hexdigest()[:4]
    return Brief(f"[Pointe voice brief v{BRIEF_VERSION} #{digest}]\n{body}", digest)


def tagged(prefix: str, digest: str, words: str) -> str:
    """The message the agent reads: the speaker's tag with the brief's hash, then the words exactly as they were said.
    Nothing is added after the tag and nothing in the words is changed."""
    return f"{prefix} #{digest}] {words}"


def for_agents_md(made: Brief, owner: str = "") -> str:
    """What "Copy for AGENTS.md" gives the owner to paste into the agent's own instructions. Pointe never edits them."""
    who = owner or "your owner"
    body = made.text.split("\n", 1)[1]
    return (f"## Voice (Pointe)\n\nA message that starts \"[{who}, by voice through Pointe\" is {who} speaking to you "
            f"through Pointe. Treat it as typed by them.\n\n{body}\n")


FIRST_MESSAGE = {"openclaw", "a2a"}  # the brief goes in front of a message; the others carry it beside every message
HOW = {
    "openclaw": "In front of the first message of the conversation, and again when it changes. Visible in its history.",
    "hermes": "As the run's instructions, with every message. Not stored in its conversation.",
    "openai": "As the system message of every request.",
    "a2a": "In front of the first message, and as message metadata (pointe.voice/v1) for an agent that reads it.",
}


def deliver(kind: str, made: Brief, message: str, due: bool, profile: Profile | None = None) -> dict:
    """How one message carries the brief to a framework of this kind. `message` is already tagged. `due`: this
    conversation has not had this brief yet (or it is being sent again); only the first-message kinds look at it.

      message       what the agent reads as the user's message
      instructions  Hermes: the run's ephemeral system prompt
      system        OpenAI-compatible: the system message at the head of the request
      metadata      A2A: Message.metadata
    """
    if kind == "hermes":
        return {"message": message, "instructions": made.text}
    if kind == "openai":
        return {"message": message, "system": made.text}
    front = f"{made.text}\n\n{message}" if due else message
    if kind == "a2a":
        sent = {k: getattr(profile, k) for k in SENT} if profile is not None else {}
        return {"message": front, "metadata": {"pointe.voice/v1": {"brief": made.text, "hash": made.hash, **sent}}}
    return {"message": front}


# ---------- does the agent follow it ----------

def followed(profile: Profile, said_words: str, spoken: str, spoken_words: int) -> bool:
    """One reply kept the brief: its said part is in the language asked for, and within reach of its length. A reply
    with nothing to say aloud (only code, a table) has no language to judge."""
    hebrew = bool(re.search(r"[\u0590-\u05ff]", spoken))
    want = {"he": True, "en": False}.get(profile.language, bool(re.search(r"[\u0590-\u05ff]", said_words)))
    return (not spoken.strip() or hebrew == want) and spoken_words <= spoken_limit(profile)[0] * FOLLOWED_BRIEF_WORDS


def note(data: dict, kept: bool) -> bool:
    """Record one reply in the agent's saved data (`adherence`: the last ten, newest last). True when the brief should
    be sent again: two misses in a row, once, until a reply keeps it."""
    history = [bool(x) for x in (data.get("adherence") or [])][-(ADHERENCE_KEEP - 1):] + [bool(kept)]
    data["adherence"] = history
    if kept:
        data.pop("brief_resent", None)
        return False
    if len(history) >= RESEND_AFTER_MISSES and not any(history[-RESEND_AFTER_MISSES:]) and not data.get("brief_resent"):
        data["brief_resent"] = True
        return True
    return False


def adherence_line(data: dict, refer: str = "it") -> str:
    """"Followed in 9 of her last 10 replies"; "" before any reply."""
    history = [bool(x) for x in (data.get("adherence") or [])]
    if not history:
        return ""
    whose = {"she": "her", "he": "his", "they": "their"}.get(refer, "its")
    n = len(history)
    return f"Followed in {sum(history)} of {whose} last {n} replies" if n > 1 else \
        f"{'Followed' if history[0] else 'Not followed'} in {whose} last reply"


NOT_YET = " (not used yet)"
NOT_YET_FIELDS = ("speed", "read_back", "leave_after")  # kept in the profile, not acted on (direct-conversation.md, Limits)


def public(profile: Profile, kind: str, owner: str = "", data: dict | None = None) -> dict:
    """What the screens and the command line show: every field, the brief as the agent receives it, and how. A choice
    kept but not acted on yet says so in its label, on every screen."""
    made = brief(profile, owner)
    return {"profile": asdict(profile), "fields": {k: v + NOT_YET if k in NOT_YET_FIELDS else v for k, v in FIELDS.items()},
            "sent": list(SENT), "brief": made.text, "hash": made.hash,
            "how": HOW.get(kind, ""), "agents_md": for_agents_md(made, profile.call_me or owner),
            "adherence": adherence_line(data or {}, profile.refer),
            "choices": {"refer": list(REFER), "language": LANGUAGES, "length": list(LENGTHS),
                        "long_replies": LONG | {"summarize": LONG["summarize"] + " (not used yet: the short part is read)"},
                        "code": CODE, "pipe": PIPES | {"clean": PIPES["clean"] + " (not used yet: works as a brief)"},
                        "speed": list(SPEEDS)}}
