"""Pointe's own spoken name for a session, pure: the rule in one place for every feature that puts a
session's name into Pointe's words (continuity's since.py; tell's handoffs.py switches here at integration).

A session's registered name can be anything: an agent's own title, or whatever a program with the daemon's token set.
So Pointe's words carry only a name Pointe can stand behind: one the owner gave it (on a screen, or by a voice the
voice lock was sure of), else its folder's name when that reads as a name, else "a session started 14:02". The name
is quoted, and two sessions that would sound the same are told apart by when they joined.

The rule and its words are tell's (handoffs.made_name, Handoffs.base and Handoffs.made), unchanged.
"""

import os
import re
import time
import unicodedata
from dataclasses import dataclass

NAME_CHARS = 40

# Never in a name. A control or line break becomes a space; a character that shows nothing or reorders what shows
# (zero-width, bidi, soft hyphen, combining grapheme joiner, Hangul fillers, the braille blank, Mongolian vowel
# separator, variation selectors, interlinear annotation marks, tag characters) is taken out, so a name can never read
# as one thing and be another.
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f  ]")
_HIDDEN = re.compile("[­͏؜ᅟᅠ᠎​-‏‪-‮⁠-⁯⠀ㅤ"
                     "︀-️﻿ﾠ￹-￻\U000e0000-\U000e007f\U000e0100-\U000e01ef]")
_QUOTES = re.compile(r"[\"“”„‟«»]")

# A folder's name is Pointe's own name for a session only when it reads as a name: anything can be a folder's name, and
# whatever set it (an agent, a program with the daemon's token) could make it read as Pointe's words or as a yes.
_SENTENCE = re.compile(r"[.!?:;؟。]")
_YES_NO = {"yes", "no", "yeah", "yep", "yup", "nope", "nah", "ok", "okay", "sure", "approve", "approved", "allow",
           "allowed", "deny", "denied", "confirm", "confirmed", "go", "כן", "לא", "בטח", "אשר", "מאשר"}
_CHARS = re.compile(r"[\w ./-]+")  # a registered name's characters (sessions.valid_name): a folder gets no more
# Cyrillic and Greek letters that look like Latin ones: "оk" must not pass as a name where "ok" does not.
_LOOKALIKES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "к": "k",
    "м": "m", "т": "t", "н": "h", "в": "b", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d",
    "һ": "h", "ґ": "r", "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
    "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X", "У": "Y", "І": "I", "Ј": "J",
    "Ѕ": "S", "α": "a", "ο": "o", "ε": "e", "ν": "v", "ρ": "p", "τ": "t", "υ": "u",
    "κ": "k", "ι": "i", "χ": "x", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H",
    "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y",
    "Χ": "X"})
_ORDER = ("first", "second", "third", "fourth", "fifth", "sixth")


def shown_name(name: str) -> str:
    """A name as Pointe's words carry it: no control, hidden, bidi or quote character; at most NAME_CHARS."""
    raw = _QUOTES.sub("'", _CONTROL.sub(" ", _HIDDEN.sub("", name or "")))
    return " ".join(raw.split())[:NAME_CHARS].strip()


def quote(shown: str) -> str:
    return f'"{shown}"' if shown else "a session"


def skeleton(text: str) -> str:
    """What a name reads as: NFKC, Cyrillic and Greek lookalikes as Latin, lower case."""
    return unicodedata.normalize("NFKC", text or "").translate(_LOOKALIKES).lower()


def looks_like_a_name(text: str) -> bool:
    """Only a registered name's characters (letters, digits, space, . / - _), at most 3 words split on anything that is
    not a letter or a digit, no sentence punctuation (. ! ? : ;), no yes or no word, all read as their skeleton."""
    if not text or not _CHARS.fullmatch(text):
        return False
    read = skeleton(text)
    words_ = [w for w in re.split(r"[\W_]+", read) if w]
    return 0 < len(words_) <= 3 and not _SENTENCE.search(read) and not any(w in _YES_NO for w in words_)


def started(at: float | None, now: float) -> str:
    """When a session joined, on the local clock: "14:02", with the day when it was not today ("Dec 5 14:02")."""
    if not isinstance(at, (int, float)) or at <= 0:
        return ""
    t = time.localtime(at)
    clock = time.strftime("%H:%M", t)
    return clock if t[:3] == time.localtime(now)[:3] else f"{time.strftime('%b', t)} {t.tm_mday} {clock}"


def made_name(base: str, joined_at: float | None, clash: bool, now: float) -> str:
    """Pointe's own name for a session from Pointe's own facts (`base`: a name the owner set or a folder that reads as
    one; "" for none), quoted: '"shop"'; with `clash` (another session goes by it too, or it left), '"shop" (started
    14:02)'; with no base, 'a session started 14:02'."""
    when = started(joined_at, now)
    if not base:
        return f"a session started {when}" if when else "a session"
    return f'"{base}" (started {when})' if clash and when else quote(base)


def base(name: str, folder: str, owner_named: bool) -> str:
    """What Pointe's own name for a session is made from: the name the owner gave it (`owner_named`: set on a screen or
    by a voice the voice lock was sure of, and still its name), else its folder's when that reads as a name, else ""."""
    if name and owner_named:
        return shown_name(name)
    folder_ = shown_name(os.path.basename((folder or "").rstrip("/")))
    return folder_ if looks_like_a_name(folder_) else ""


@dataclass(frozen=True)
class Who:
    """A session as its name is made: its id, its base (`base`) and when it joined."""
    id: str
    base: str
    joined_at: float | None


def made(me: Who, everyone: list[Who], now: float) -> str:
    """Pointe's own name for a session, quoted. When another session goes by the same base, it is told apart by when it
    joined, and two that joined in the same minute by their order: 'the earlier "shop" session'."""
    same = [o for o in everyone if o.id != me.id and o.base.lower() == me.base.lower()]
    if not same:
        return made_name(me.base, me.joined_at, False, now)
    when = started(me.joined_at, now)
    tied = [o for o in same if started(o.joined_at, now) == when]
    if not tied:
        return made_name(me.base, me.joined_at, True, now)
    group = sorted([me, *tied], key=lambda o: (o.joined_at or 0.0, o.id))
    rank = [o.id for o in group].index(me.id)
    order = ("earlier", "later")[rank] if len(group) == 2 else (_ORDER[rank] if rank < len(_ORDER) else f"no. {rank + 1}")
    return f'the {order} "{me.base}" session' if me.base else f"the {order} session started {when}"


def sentence(line: str) -> str:
    """A line that starts with a made name, as a sentence: 'a session started ...' gets its capital."""
    return line[:1].upper() + line[1:]
