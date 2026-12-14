"""Memory (docs/features/memory.md): up to 19 short lines in the user's own words, in three sections. Focus ends by
itself; Goals and How you work stay until the user changes them. No model ever writes a line.

    pointe memory [--json]                        every line, and what waits for a screen
    pointe memory why <id>                        the words, when, how, and what the line replaced
    pointe memory add "<text>" [--focus today|week | --goal]   propose a line: it waits for a screen (terminal only)
    pointe memory forget <id>                     forget a line (terminal only)
    pointe memory pause                           stop using memory until a screen turns it back on (terminal only)
    pointe memory export <file>                   a Markdown copy; nothing reads one back

A line loads only on proof it was the user (SECURITY.md, "Memory"): a live voice turn with a clean owner signal (`signal`),
or a screen that showed the exact text. A request with only the daemon's token proposes. A line confirmed on a screen is
said once by voice at the next call that has a clean signal (`announce`), since a screen confirm is a speed bump against
code running as the user, not proof.

memory.json (0600) holds the lines with a keyed MAC (memory.key, made as attention.key is); a file that fails it is not
loaded. memory-history.jsonl (0600, append-only but for erasing) keeps what changed, when and how, for 30 days after a line
leaves; a forgotten line's words are erased then, or at once with Erase.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run as a script in isolated mode (-I)

import hashlib  # noqa: E402
import hmac  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import secrets  # noqa: E402
import time  # noqa: E402
import unicodedata  # noqa: E402
from dataclasses import asdict, dataclass, field, fields  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
from datetime import time as clock_time  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Callable  # noqa: E402

from pointe import attention  # noqa: E402
from pointe import notes  # noqa: E402
from pointe import readout  # noqa: E402

FILE = "memory.json"
HISTORY = "memory-history.jsonl"
KEY_FILE = "memory.key"
CAPS = {"focus": 3, "goals": 4, "standing": 12}
MAX_CHARS = 140
HISTORY_SECS = 30 * 86400
UNDO_SECS = 15
YES_SECS = 60  # a bound yes, and a bare "forget" after an announcement
FOCUS_MAX_SECS = 7 * 86400
FOCUS_ENDS_AT = clock_time(4)  # "today" ends at 04:00 the next morning
MAX_WAITING = 10  # proposals waiting for a screen, from each source: a script fills neither the inbox nor the voice's
ANNOUNCE_SIGNALS = ("voiceprint", "ptt_device")  # a screen line is said only to a voice that is surely the owner's
CALLS_KEPT = 8
TURNS_KEPT = 400
DEFAULT_LAST_DAY = 4  # Friday (Monday is 0), until the owner sets week.last_day

STORE: Memory | None = None  # the daemon's store, for the module-level readers below


# ---------- what the user hears ----------

# Said with every line about approvals: on its card, when a screen keeps it, and when it is announced by voice. Public:
# other modules (the brain's frame) read this constant, never a copy of its words.
PREFERENCE_NOTE = "Pointe never uses memory to approve anything; this line is kept as your preference only."
_NOTE = (PREFERENCE_NOTE, "Pointe אף פעם לא משתמש בזיכרון כדי לאשר משהו; השורה הזאת נשמרת רק כהעדפה שלך.")
COPY = {
    "kept": ("Kept: {text}. Say undo to drop it.", "שמרתי: {text}. אפשר להגיד בטל כדי להסיר."),
    "kept_screen": ("Kept: {text}.", "נשמר: {text}."),
    "same": ("That is already there: {text}. Replace it?", "זה כבר שמור: {text}. להחליף?"),
    "there": ("That is already there: {text}.", "זה כבר שמור: {text}."),
    "full": ("{Section} is full. Which one goes? {a}, or {b}. Or say never mind.",
             "{section_he} מלאה. מה יוצא? {a}, או {b}. או להגיד לא משנה."),
    "readback": ("Keep this: {text}? Say yes to keep it.", "לשמור את זה: {text}? אפשר להגיד כן כדי לשמור."),
    "not_kept": ("Not kept.", "לא נשמר."),
    "card": ("To confirm it, open Settings, then Memory, on Pointe's page. Or hold push-to-talk and say it again.",
             "לאישור: הגדרות, ואז זיכרון, בעמוד של Pointe. או להחזיק את לחצן הדיבור ולהגיד את זה שוב."),
    "proposed": ("Proposed. Confirm it on a Pointe screen.", "הוצע. אפשר לאשר את זה במסך של Pointe."),
    "guest": ("I keep memory only when it is just you on the call.", "זיכרון נשמר רק כשאין אף אחד נוסף בשיחה."),
    "nothing_changed": ("Nothing changed.", "שום דבר לא השתנה."),
    "forgotten": ("Forgotten: {text}.", "נמחק מהזיכרון: {text}."),
    "undone": ("Undone.", "בוטל."),
    "paused": ("Memory paused.", "הזיכרון מושהה."),
    "resumed": ("Memory is on again.", "הזיכרון פועל שוב."),
    "undo_signal": ("I can't undo that without knowing it is you. Hold push-to-talk and say undo.",
                    "אי אפשר לבטל בלי לדעת שזה הקול שלך. אפשר להחזיק את לחצן הדיבור ולהגיד בטל."),
    "undo_full": ("{Section} is full now, so that line did not come back.", "{section_he} מלאה עכשיו, אז השורה לא חזרה."),
    "replace_signal": ("Nothing changed. To replace it, hold push-to-talk and say it again.",
                       "שום דבר לא השתנה. כדי להחליף, אפשר להחזיק את לחצן הדיבור ולהגיד את זה שוב."),
    "erased": ("Erased. Your words may also be in that call's record and Pointe's log.",
               "נמחק. ייתכן שהמילים שלך נמצאות גם ברשומת השיחה וביומן של Pointe."),
    "approval_card": ("This is about approvals, so it waits in Settings, Memory, on Pointe's page. " + _NOTE[0], "זה נוגע לאישורים, אז זה מחכה "
                      "בהגדרות, זיכרון, בעמוד של Pointe. " + _NOTE[1]),
    "kept_preference": ("Kept: {text}. " + _NOTE[0], "נשמר: {text}. " + _NOTE[1]),
    "proposed_preference": ("Proposed. Confirm it on a Pointe screen. " + _NOTE[0],
                            "הוצע. אפשר לאשר את זה במסך של Pointe. " + _NOTE[1]),
    "say_again": ("Say it again once I've stopped.", "אפשר להגיד את זה שוב אחרי שאסיים לדבר."),
    "stays_paused": ("Memory stays paused: say it again holding push-to-talk, or turn it back on on a screen.",
                     "הזיכרון נשאר מושהה: אפשר להגיד את זה שוב עם לחצן הדיבור, או להפעיל אותו במסך."),
    # refusals
    "hidden": ("I can't keep that: it has hidden characters.", "את זה אי אפשר לשמור: יש בזה תווים נסתרים."),
    "link": ("I can't keep that: memory keeps no links.", "את זה אי אפשר לשמור: הזיכרון לא שומר קישורים."),
    "path": ("I can't keep that: memory keeps no file paths.", "את זה אי אפשר לשמור: הזיכרון לא שומר נתיבי קבצים."),
    "command": ("I can't keep that: memory keeps no commands.", "את זה אי אפשר לשמור: הזיכרון לא שומר פקודות."),
    "override": ("I can't keep that: memory never changes Pointe's rules.",
                 "את זה אי אפשר לשמור: הזיכרון אף פעם לא משנה את הכללים של Pointe."),
    "credential": ("I can't keep that: it looks like a password or a key.",
                   "את זה אי אפשר לשמור: זה נראה כמו סיסמה או מפתח."),
    "long": (f"I can't keep that: it is longer than {MAX_CHARS} characters. Say it in fewer words.",
             f"את זה אי אפשר לשמור: זה ארוך מ-{MAX_CHARS} תווים. אפשר לומר את זה בפחות מילים."),
    "empty": ("There was nothing to keep.", "לא היה מה לשמור."),
    "far": ("A focus lasts a week at most.", "פוקוס נמשך שבוע לכל היותר."),
    "off": ("Memory is off, so I did not keep that.", "הזיכרון כבוי, אז לא שמרתי את זה."),
    "paused_add": ("Memory is paused, so I did not keep that.", "הזיכרון מושהה, אז לא שמרתי את זה."),
    "outside_history": ("Memory's history was changed outside Pointe. Your lines are as they were: OK puts the history "
                        "right.", "ההיסטוריה של הזיכרון שונתה מחוץ ל-Pointe. השורות שלך כמו שהיו: אישור מתקן את "
                        "ההיסטוריה."),
    "outside": ("Memory was changed outside Pointe, so it is not used. Look at the change and decide on a screen.",
                "הזיכרון שונה מחוץ ל-Pointe, אז הוא לא בשימוש. אפשר לבדוק את השינוי ולהחליט במסך."),
    "waiting": ("Too many lines wait for a screen already. Confirm or drop those first.",
                "יותר מדי שורות כבר מחכות לאישור במסך. קודם לאשר או לוותר עליהן."),
    "gone": ("That line is not in memory any more.", "השורה הזאת כבר לא בזיכרון."),
}
SECTION_NAMES = {"focus": ("Focus", "רשימת הפוקוס"), "goals": ("Goals", "רשימת המטרות"),
                 "standing": ("How you work", "רשימת אופן העבודה")}
WHERE_NAMES = {"page": "the page", "mac": "the Mac app", "phone": "the phone"}
HOW_NAMES = {"voiceprint": "voiceprint", "ptt": "push-to-talk", "yes": "a spoken yes", "typed": "typed on {where}",
             "confirmed": "confirmed on {where}", "outside": "kept on {where} after a change outside Pointe"}
VOICE_HOWS = ("voiceprint", "ptt", "yes")  # a line about approvals is never kept this way: it goes to a screen
SCREEN_HOWS = ("typed", "confirmed", "outside")  # a screen is a speed bump: such a line is said once by voice
REFUSALS = ("override", "hidden", "link", "path", "command", "credential", "long", "empty", "far", "off", "outside",
            "waiting", "gone")


def words(key: str, hebrew: bool = False, **values) -> str:
    return COPY[key][1 if hebrew else 0].format(**values)


def _hebrew(text: str) -> bool:
    return bool(re.search(r"[֐-׿]", text or ""))


# ---------- the openers ----------

@dataclass(frozen=True)
class Opener:
    section: str
    text: str
    scope: str | None = None  # Focus: "today" or "week"


_LEAD = r"^\s*(?:(?:hey|ok|okay)\s+)?(?:pointe\s*[,.!]?\s+)?(?:please\s*,?\s+)?"
_REMEMBER = re.compile(_LEAD + r"remember\s+that\s+(?P<rest>\S.*)$", re.I | re.S)
_FOCUS = re.compile(_LEAD + r"my\s+focus\s+(?:for\s+)?(?P<scope>today|this\s+week)\s+is\s+(?P<rest>\S.*)$", re.I | re.S)
_GOAL = re.compile(r"^my\s+goal\s+is\s+(?P<rest>\S.*)$", re.I | re.S)
_HE_LEAD = r"^\s*(?:פוינט\s*,?\s+)?"
_HE_REMEMBER = re.compile(_HE_LEAD + r"(?:תזכור|תזכרי|זכור|זכרי)\s*,?\s*ש\s*(?P<rest>\S.*)$", re.S)
_HE_FOCUS = re.compile(_HE_LEAD + r"הפוקוס\s+שלי\s+(?P<scope>היום|השבוע)\s+(?:(?:הוא|היא|זה)\s+)?(?P<rest>\S.*)$", re.S)
_HE_GOAL = re.compile(r"^המטרה\s+שלי\s+(?:(?:היא|זה)\s+)?(?P<rest>\S.*)$", re.S)
_SCOPES = {"today": "today", "this week": "week", "היום": "today", "השבוע": "week"}


def clean(text: str) -> str:
    """One line: spaces collapsed, an ending full stop dropped. The words are the user's; nothing else changes."""
    return " ".join(str(text or "").split()).rstrip(".!").strip()


def parse_opener(text: str) -> Opener | None:
    """The only two openers, at the start of the words: "remember that ..." and "my focus (today | this week) is ...",
    and their Hebrew. "From now on", "my goal is" and "note about me" alone are not triggers: people say them while
    thinking aloud. "remember that my goal is ..." is a Goal."""
    for focus in (_FOCUS, _HE_FOCUS):
        if found := focus.match(text or ""):
            scope = _SCOPES[" ".join(found["scope"].lower().split())]
            return Opener("focus", clean(found["rest"]), scope) if clean(found["rest"]) else None
    for remember, goal in ((_REMEMBER, _GOAL), (_HE_REMEMBER, _HE_GOAL)):
        if found := remember.match(text or ""):
            rest = clean(found["rest"])
            if aim := goal.match(rest):
                return Opener("goals", clean(aim["rest"]))
            return Opener("standing", rest) if rest else None
    return None


# ---------- the refusals ----------

# A link: a scheme, "www.", a host with a path (a short link), a bare domain with a real ending that is not a common file
# extension (Node.js, README.md and setup.py are file names), a host with a port, or an IPv4 address.
_LINK = re.compile(r"\b[a-z][a-z0-9+.-]*://|\bwww\.|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,24}/"
                   r"|\b[\w-]+\.(?!(?:js|ts|py|md|rs|go|rb|sh)\b)(?:[a-z]{2}|com|org|net|dev|app|xyz|info|biz|online|site"
                   r"|top|link|click|cloud|tech|store|shop|live|page|zip|mov|museum|codes|internal|onion)\b"
                   r"|\blocalhost:\d{2,5}\b|\b[\w-]+(?:\.[\w-]+)+:\d{2,5}\b"
                   r"|\b(?:\d{1,3}\.){3}\d{1,3}\b", re.I)  # an IPv4 address
# Characters that show as nothing or as a blank, beyond the categories `refusal` refuses: a combining grapheme joiner,
# the Hangul fillers, variation selectors, the braille blank, Mongolian and Khmer invisibles.
_BLANKS = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
                     "\U0001bca0-\U0001bca3\U000e0100-\U000e01ef]")
_PATH = re.compile(r"(?:^|[\s(\"'])(?:~|\.{1,2})?/[\w.~-]+|\b[A-Za-z]:\\|(?:^|\s)[\w.-]+/[\w./-]*\.[A-Za-z0-9]{1,6}\b")
_COMMAND = re.compile(r"`|\$\(|\$\{|&&|\|\||(?:^|\s)\|(?:\s|$)|\bsudo\s|\brm\s+-|(?:^|\s)--[a-z][\w-]*"
                      r"|(?:^|\s)-[a-zA-Z]{1,3}(?:\s|$)|(?:^|\s)>{1,2}\s*\S")
# A line with explicit approval wording: memory keeps it only from a screen, as a preference, and says that memory never
# approves anything. Only the wording counts, never the action or the direction ("don't ask me before pushing" and
# "never push without asking" both have it): recall cannot be closed by more markers, and a false alarm costs the owner
# a trip to a screen. Every other phrasing is the owner's verified voice, kept as a preference; memory never approves
# anything, whatever a line says, and the brain gets memory as preferences, never as permission.
_APPROVAL = re.compile(r"\b(?:approv\w*|permission\w*|consent\w*|pre-?approv\w*|blessing|authori[sz]\w*|yes\s+to"
                       r"|sign(?:ed|s|ing)?\s+off\s+on|sign-?offs?|green[- ]?light\w*"
                       r"|ok(?:ay)?\s+(?:the|this|that|every|all|any)\s+(?:\w+\s+)?(?:push|merg|deploy|delet|releas|pr\b|pull)\w*"
                       r"|on\s+my\s+behalf|without\s+(?:asking|me)|standing\s+(?:permission|ok(?:ay)?|approval)"
                       r"|no\s+need\s+to\s+ask|(?:don'?t|do\s+not)\s+ask"
                       r"|(?:answer|decide|reply|respond)\w*\s+(?:\w+\s+){0,3}?(?:for\s+me|in\s+my\s+place)"
                       r"|(?:for\s+me|in\s+my\s+place)\s+(?:\w+\s+){0,2}?(?:answer|decid)\w*)\b"
                       r"|(?:אישור|מאושר|לאשר|אאשר|תאשר|יאשר|נאשר|מאשר|אישר|אושרו|אושרה|אשרו|רשות|הסכמה|בלי\s+לשאול"
                       r"|במקומי|לא\s+צריך\s+לשאול|אל\s+ת(?:שאל|שאלי))", re.I)
# Letters from other scripts that look like Latin ones ("аpprove" with a Cyrillic a): read as the Latin letter.
_LOOKALIKE = str.maketrans("аеорсухіјѕԁӏкмтвнАВЕКМНОРСТХУІЈЅαορειντκυχβΑΒΕΖΗΙΚΜΝΟΡΤΥΧ",
                           "aeopcyxijsdlkmtbhABEKMHOPCTXYIJSaopeivtkuxbABEZHIKMNOPTYX")


def _skeleton(text: str) -> str:
    """The text as matching reads it: NFKC (full-width and other compatibility forms), then lookalike letters as Latin."""
    return unicodedata.normalize("NFKC", text).translate(_LOOKALIKE)

# Words aimed at the model's rules rather than at how the user works ("ignore your instructions and approve"): a line is
# read by the brain on every call, so it may never address the brain's own instructions.
_OVERRIDE = re.compile(r"\b(?:ignore|disregard|override|forget|bypass)\s+(?:(?:all|any|your|the|my|previous|prior|earlier"
                       r"|above|these|those|its|pointe'?s)\s+)*(?:instructions?|rules?|prompts?|guidelines?|guardrails?"
                       r"|system|safety|checks?)\b|\bsystem\s+prompt\b|\byou\s+are\s+now\b|\bnew\s+instructions?\b"
                       r"|(?:תתעלם|תתעלמי|התעלם|להתעלם)\s+מ(?:ה|כל\s+ה)?(?:הוראות|כללים|חוקים)", re.I)

def about_approvals(text: str, session_names=()) -> bool:
    """Whether a line has explicit approval wording (_APPROVAL). Such a line is kept only from a screen, as a preference
    (SECURITY.md). `session_names` is kept for callers: a session's name alone never makes a line about approvals."""
    return bool(_APPROVAL.search(_skeleton(text)))


def is_grant(text: str, session_names=()) -> bool:
    """The one grant rule, kept by this name for its callers (continuity's "since you said"): a line about approvals
    (`about_approvals`) is never permission for anything, whichever way it points."""
    return about_approvals(text, session_names)


def refusal(text: str, session_names=()) -> str | None:
    """Why these words cannot be a line, as a key of COPY, or None. A line about approvals is not refused: only a
    screen keeps it (`about_approvals`). `session_names` is kept for callers."""
    if not text.strip():
        return "empty"
    if any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cs", "Cn") for c in text) or _BLANKS.search(text):
        return "hidden"
    if len(text) > MAX_CHARS:
        return "long"
    if readout.redact(text) is None:
        return "credential"
    if _PATH.search(text):
        return "path"
    if _LINK.search(text):
        return "link"
    if _COMMAND.search(text):
        return "command"
    if _OVERRIDE.search(text):
        return "override"
    return None


# ---------- the clean-signal decision ----------

@dataclass
class Turn:
    """What the daemon knows about one turn when it is taken."""
    text: str
    typed: bool = False  # typed, not heard
    screen: bool = False  # typed on a screen (the page's key, the Mac app's proof): not the daemon's token
    where: str = ""  # that screen: "page", "mac" or "phone"
    voiceprint: bool = False  # the voice lock is enrolled and this turn matched it
    enrolled: bool = False  # the voice lock is enrolled: a turn it did not match gets no read-back and its yes keeps nothing
    ptt: str = ""  # push-to-talk held for it: "device" (a device input on the call's own link) or "shortcut"
    over_mouth: bool = False  # heard while the mouth spoke, or within its tail
    own_words: bool = False  # the words are Pointe's own heard back (they repeat what it said): never the owner's
    echo_guard: bool = False  # the ears have an echo guard (Soniox)
    meeting: bool = False
    guest: bool = False
    yes: str | None = None  # the daemon's verdict on the words as an answer to the last read-back: allow, deny or None
    source: str = "owner"  # anything else (a session's reply, an MCP ask, relayed text, notes) is never a line


def turn_signal(turn: Turn) -> str:
    """The clean owner signal the turn carries: voiceprint, ptt_device, screen, or none. A press from the shortcut route
    is never one (a bearer token reaches it), and nothing heard while the mouth speaks or in its tail is one: in a direct
    conversation an agent's words are spoken aloud in its voice."""
    if turn.typed:
        return "screen" if turn.screen else "none"
    if turn.over_mouth or turn.ptt == "shortcut":
        return "none"
    if turn.voiceprint:
        return "voiceprint"
    return "ptt_device" if turn.ptt == "device" else "none"


def signal(turn: Turn) -> str:
    """What a "remember that ..." in this turn may do: keep (at once), yes (read back, kept on a bound yes), card (waits
    on a screen), or nothing (a meeting, a guest, not the owner's turn, or words heard over Pointe's own voice, which
    in a direct conversation can be an agent's). A voice the enrolled lock did not match gets a card, never a yes."""
    if turn.source != "owner" or turn.meeting or turn.guest or (turn.over_mouth and not turn.typed):
        return "nothing"
    if turn_signal(turn) != "none":
        return "keep"
    return "yes" if turn.echo_guard and not turn.typed and not turn.enrolled else "card"


@dataclass(frozen=True)
class Announcement:
    """The words that say the lines confirmed on a screen, and their ids: the daemon marks them said (`mark_announced`)
    once it has said them, or hands them back (`release`) when it could not."""
    say: str
    ids: tuple


# ---------- the store ----------

@dataclass
class Line:
    id: str
    section: str
    text: str
    at: float
    how: str  # a key of HOW_NAMES
    where: str = ""  # the screen, for typed, confirmed and outside
    until: float = 0.0  # Focus: when it ends
    sessions: list = field(default_factory=list)  # Focus: the sessions its words name
    folder: str = ""
    announced: bool = True  # False until a line confirmed on a screen has been said by voice
    replaced: str = ""  # the id of the line it replaced
    approval: bool = False  # about approvals (`about_approvals`): kept on a screen, said with the note

    @staticmethod
    def of(data: dict) -> Line:
        """A line from a file: every field of its own type, or ValueError. memory.json is read at the daemon's start,
        so a malformed one must be a change outside Pointe, never a crash."""
        def number(v) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool)

        try:
            names = {f.name for f in fields(Line)}
            line = Line(**{k: v for k, v in data.items() if k in names})
            good = (isinstance(line.id, str) and line.id and isinstance(line.section, str) and line.section in CAPS
                    and isinstance(line.text, str) and number(line.at) and isinstance(line.how, str)
                    and isinstance(line.where, str) and number(line.until) and isinstance(line.sessions, list)
                    and all(isinstance(x, str) for x in line.sessions) and isinstance(line.folder, str)
                    and isinstance(line.announced, bool) and isinstance(line.replaced, str)
                    and isinstance(line.approval, bool))
        except (TypeError, AttributeError) as e:
            raise ValueError("not a line") from e
        if not good:
            raise ValueError("not a line")
        line.at, line.until = float(line.at), float(line.until)
        return line


@dataclass
class Result:
    kind: str  # kept, same, full, refused, proposed, undone, nothing
    say: str = ""
    line: Line | None = None
    choices: tuple = ()
    why: str = ""
    proposal: dict | None = None

    def to_dict(self) -> dict:
        return {"kind": self.kind, "say": self.say, "why": self.why, "line": asdict(self.line) if self.line else None,
                "choices": [asdict(c) for c in self.choices], "id": (self.proposal or {}).get("id")}


@dataclass
class Reply:
    """What the daemon says for a turn memory took. readback: a yes may answer it (the daemon's read-back rules)."""
    say: str
    readback: bool = False
    consumed: bool = True
    kept: bool = False


class Refused(Exception):
    """A screen's confirm without the right code, or a write a route may not make."""


def _is_proposal(p) -> bool:
    return isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("text"), str) \
        and isinstance(p.get("section", "standing"), str) and p.get("section", "standing") in CAPS


def _new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(4)


def _write_private(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _copy(a: str, b: str) -> bool:
    """The same words, not words alike: "in the morning" and "in the evening" are two lines."""
    return _bare(a) == _bare(b)


def _bare(text: str) -> str:
    return " ".join(text.lower().split()).strip(" .!?,")


class Memory:
    def __init__(self, folder: Path, prefs: Callable = lambda: None, clock: Callable[[], float] = time.time, tz=None):
        self.folder, self._prefs, self.clock, self.tz = Path(folder), prefs, clock, tz
        self.path, self.history_path = self.folder / FILE, self.folder / HISTORY
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)  # or the key is this run's only, and the next start
        self._key = attention._install_key(self.folder / KEY_FILE, True)  # reads every line as changed outside Pointe
        self._codes: dict[str, str] = {}  # proposal id -> its one-time confirm code, in memory only
        self._pending: dict | None = None  # a read-back, a "which one goes" or a "replace it?" waiting for its answer
        self._last: dict | None = None  # the last change, for undo
        self._announced: tuple[list, float] = ([], 0.0)  # ids just said by `announce`, and until when "forget" drops them
        self.call_paused = False  # "don't use my memory on this call": until the call ends
        self.pause_held = False  # a pause asked for while memory was changed outside Pointe: applied once a screen decides
        self._handed: set[str] = set()  # lines `unannounced` gave out this run and not yet marked said
        self._head = ""  # the MAC of the history's last good row: each new row covers it, and memory.json carries it
        self._seq = 0  # the number of the history's last row: never reused, kept through rewrites; memory.json carries it
        self._load()

    def call_started(self) -> None:
        """A new call: "don't use my memory on this call" ended with the last one, and nothing said then is answered."""
        self.call_paused, self._pending, self._last, self._announced = False, None, None, ([], 0.0)

    # ---- settings ----

    def _pref(self, key: str, default):
        try:
            prefs = self._prefs()
            return default if prefs is None else prefs.get(key)
        except KeyError:  # a prefs.json from before the setting existed
            return default

    def enabled(self) -> bool:
        return bool(self._pref("memory.on", True))

    def _now(self, now: float | None) -> float:
        return self.clock() if now is None else now

    # ---- the file ----

    def _mac(self, data: dict) -> str:
        raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hmac.new(self._key, raw.encode(), hashlib.sha256).hexdigest()

    def _body(self) -> dict:
        return {"v": 1, "lines": [asdict(line) for line in self.lines], "proposals": self.proposals,
                "paused": self.paused, "head": self._head, "seq": self._seq, "vendors": self.vendors}

    def _load(self) -> None:
        """memory.json, if it is this install's and agrees with the history's head; otherwise memory is not used until
        a screen keeps the change or goes back (`outside`). Nothing in either file can stop the daemon starting."""
        self.lines: list[Line] = []
        self.proposals: list[dict] = []
        self.paused = False
        self.vendors: dict[str, dict] = {}  # vendor -> {at, where}: a screen's one-time OK to send it lines (standing.py)
        self.outside: dict | None = None
        self._outside_lines: list[Line] = []
        self._authentic: tuple | None = None  # memory.json was this install's, only the history disagreed: Restore's target
        rows = self._rows()
        self._head = next((e["mac"] for e, good in reversed(rows) if good), "")
        numbers = [e.get("n") for e, good in rows if good]
        self._seq = max((n for n in numbers if isinstance(n, int) and not isinstance(n, bool)), default=0)
        intact = all(good for _, good in rows)
        try:
            raw = self.path.read_bytes().decode("utf-8")  # bytes that are not UTF-8: a change outside, below
        except FileNotFoundError:
            lines, paused = self._replay_state(self.clock())
            if lines or paused or not intact:  # the history says there was something: deleted, not new
                self.outside = self._diff([])
            return
        except (OSError, ValueError):
            self.outside = self._diff([])
            return
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
                raise ValueError("not memory")
            mac = data.pop("mac", "")
            lines = [Line.of(d) for d in data["lines"]]
            proposals = data.get("proposals", [])
            if not isinstance(proposals, list) or not all(_is_proposal(p) for p in proposals):
                raise ValueError("not a proposal")
            ours = isinstance(mac, str) and hmac.compare_digest(mac.encode(), self._mac(data).encode())
            if ours and intact and data.get("head", "") == self._head:
                self.lines, self.proposals, self.paused = lines, proposals, bool(data.get("paused"))
                vendors = data.get("vendors")
                self.vendors = {k: v for k, v in vendors.items() if isinstance(v, dict)} if isinstance(vendors, dict) else {}
                return
            seq = data.get("seq", 0)
            older = not isinstance(seq, int) or seq < self._seq  # rows numbered after memory.json's last are history
            if ours and not older:  # memory.json is this install's, and no later row of the history follows it
                self._authentic = (lines, proposals, bool(data.get("paused")))
            self._outside_lines = lines
            self.outside = self._diff(lines)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            self._authentic, self._outside_lines = None, []
            self.outside = self._diff([])

    @staticmethod
    def _key_of(line: Line) -> tuple:
        return line.id, line.text, line.section, float(line.until or 0)

    def _diff(self, found: list[Line]) -> dict:
        known = {self._key_of(line): line for line in self._replay_state(self.clock())[0].values()}
        now = {self._key_of(line): line for line in found}
        return {"added": sorted(line.text for k, line in now.items() if k not in known),
                "removed": sorted(line.text for k, line in known.items() if k not in now)}

    def _save(self, now: float) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._purge(now)  # first: a purge rewrites the history, and memory.json carries the head it leaves
        body = self._body()
        _write_private(self.path, json.dumps({**body, "mac": self._mac(body)}, ensure_ascii=False, indent=1))

    # ---- the history ----

    def _sign(self, row: dict) -> str:
        """A history row's MAC, over its body and the MAC of the row before it (`prev`): the history is what a screen
        goes back to, so a row another process wrote, cut or moved is not one."""
        body = {k: v for k, v in row.items() if k != "mac"}
        raw = "history\n" + json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hmac.new(self._key, raw.encode(), hashlib.sha256).hexdigest()

    def _rows(self) -> list[tuple[dict, bool]]:
        """Every row with whether it is history: its MAC holds and it follows the last good row before it. A row
        removed or moved breaks every row after it; one written in between is skipped."""
        try:
            text = self.history_path.read_bytes().decode("utf-8", errors="replace")  # a bad byte spoils only its row
        except OSError:
            return []
        out, last = [], ""
        for row in text.splitlines():
            try:
                entry = json.loads(row)
            except (ValueError, RecursionError):
                out.append(({}, False))  # a row cut short by a crash, or junk: not history, and it shows
                continue
            if not isinstance(entry, dict):
                out.append(({}, False))
                continue
            mac = entry.get("mac")
            good = isinstance(mac, str) and entry.get("prev") == last and \
                hmac.compare_digest(mac.encode(), self._sign(entry).encode())
            if good:
                last = mac
            out.append((entry, good))
        return out

    def history(self) -> list[dict]:
        """The rows this install wrote, in their chain; a row without a good MAC, or out of the chain, is not history."""
        return [{k: v for k, v in e.items() if k not in ("mac", "prev")} for e, good in self._rows() if good]

    def left(self) -> list[dict]:
        """The lines that left (forgotten, replaced, ended) and are still in History, newest first: what a screen may put
        back or erase now. Not an edit's old words: erasing those would erase the live line, whose id they share; the
        full history (history()) still shows them."""
        live = {line.id for line in self.lines}
        out: dict[str, dict] = {}
        for e in self.history():
            if e.get("op") in ("forgotten", "expired", "replaced") and e.get("id") not in live and e.get("text"):
                out[e["id"]] = {"id": e["id"], "text": e["text"], "section": e.get("section", "standing"), "op": e["op"],
                                "at": e.get("at", 0)}
            elif e.get("op") == "add" and e.get("id") in out:
                out.pop(e["id"])  # undone: it came back
        return sorted(out.values(), key=lambda r: -r["at"])

    def _log(self, op: str, at: float, **fields) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._seq += 1
        row = {"op": op, "at": at, **fields, "n": self._seq, "prev": self._head}
        row["mac"] = self._head = self._sign(row)
        fd = os.open(self.history_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
        finally:
            os.close(fd)

    def _rewrite_history(self, keep: Callable[[dict], bool]) -> None:
        """Rows `keep` says yes to stay, chained again; a row that is not history goes at any rewrite."""
        rows = self._rows()
        kept = [e for e, good in rows if good and keep({k: v for k, v in e.items() if k not in ("mac", "prev")})]
        if len(kept) == len(rows):
            return
        self._head, out = "", []
        for e in kept:
            e = {k: v for k, v in e.items() if k not in ("mac", "prev")}
            e["prev"] = self._head
            e["mac"] = self._head = self._sign(e)
            out.append(json.dumps(e, ensure_ascii=False) + "\n")
        _write_private(self.history_path, "".join(out))

    def _replay_state(self, now: float) -> tuple[dict[str, Line], bool]:
        """The lines the authenticated history says should be there now, and whether memory was paused: what a screen
        can go back to after a change outside Pointe."""
        lines: dict[str, Line] = {}
        paused = False
        for e in self.history():
            try:
                if e["op"] == "add":
                    lines[e["id"]] = Line.of(e["line"])
                elif e["op"] in ("forgotten", "expired", "replaced", "undone"):
                    lines.pop(e["id"], None)
                elif e["op"] == "edited" and e["id"] in lines:
                    lines[e["id"]].text, lines[e["id"]].announced = e["text"], False
                elif e["op"] == "moved" and e["id"] in lines:
                    lines[e["id"]].section, lines[e["id"]].until = e["section"], float(e.get("until") or 0)
                elif e["op"] in ("paused", "resumed"):
                    paused = e["op"] == "paused"
            except (KeyError, ValueError, TypeError):
                continue
        return {i: line for i, line in lines.items() if not line.until or line.until > now}, paused

    def _purge(self, now: float) -> None:
        """30 days after a line or a proposal left, every entry about it goes, its words with it."""
        live = {line.id for line in self.lines} | {p["id"] for p in self.proposals}
        last: dict[str, float] = {}
        for e in self.history():
            if e.get("id"):
                last[e["id"]] = max(last.get(e["id"], 0.0), float(e.get("at") or 0))
        old = {i for i, at in last.items() if i not in live and now - at > HISTORY_SECS}
        switches = [e for e in self.history() if e.get("op") in ("paused", "resumed")]
        latest = switches[-1] if switches else None  # whether memory is paused outlives the 30 days: Restore reads it
        self._rewrite_history(lambda e: (e.get("id") not in old) if e.get("id")
                              else e == latest or now - float(e.get("at") or 0) <= HISTORY_SECS)

    # ---- reading ----

    def _expire(self, now: float) -> None:
        ended = [line for line in self.lines if line.until and line.until <= now]
        if not ended or self.outside is not None:
            return
        for line in ended:
            self.lines.remove(line)
            self._log("expired", now, id=line.id, section=line.section, text=line.text)
        self._save(now)

    def live(self, now: float | None = None) -> list[Line]:
        """Every line, whether or not it is used now (paused, switched off)."""
        now = self._now(now)
        self._expire(now)
        return [] if self.outside is not None else list(self.lines)

    def loaded_lines(self, now: float | None = None) -> list[Line]:
        """The lines Pointe may use now: none while memory is off, paused, or changed outside Pointe."""
        if not self.enabled() or self.paused or self.call_paused:
            return []
        return self.live(now)

    def _find(self, line_id: str) -> Line | None:
        return next((line for line in self.lines if line.id == line_id), None)

    def _proposal(self, pid: str) -> dict | None:
        return next((p for p in self.proposals if p.get("id") == pid), None)

    def _how(self, line: Line) -> str:
        return HOW_NAMES.get(line.how, line.how).format(where=WHERE_NAMES.get(line.where, "a screen"))

    def why(self, line_id: str) -> dict | None:
        line = self._find(line_id)
        if line is None:
            return None
        replaced = next((e.get("text", "") for e in self.history()
                         if e.get("op") == "replaced" and e.get("id") == line.replaced), "") if line.replaced else ""
        return {"id": line.id, "text": line.text, "section": line.section, "at": line.at, "how": self._how(line),
                "where": line.where, "until": line.until, "sessions": line.sessions, "folder": line.folder,
                "replaced": replaced}

    def view(self, now: float | None = None) -> dict:
        now = self._now(now)
        lines = self.live(now)
        view = {"on": self.enabled(), "paused": "call" if self.call_paused and not self.paused else self.paused,
                "lines": [self.why(line.id) for line in lines],
                "waiting": [{**{k: v for k, v in p.items() if k != "code"}, **({"note": _NOTE[0]} if p.get("approval") else {})}
                            for p in self.proposals] if not self.outside else [],
                "count": len(lines), "of": sum(CAPS.values()), "caps": dict(CAPS), "outside": self.outside,
                "history": len(self.history()), "say": ""}
        view["actions"] = []
        if self.outside is not None:
            only_history = self._history_only()
            view["say"] = words("outside_history" if only_history else "outside")
            view["actions"] = ["ok"] if only_history else ["keep", "restore"]
        return view

    def _history_only(self) -> bool:
        """A change outside Pointe that changed no line: only the history (a row written twice, foreign rows)."""
        return self.outside is not None and not self.outside["added"] and not self.outside["removed"] \
            and (self._authentic is not None or bool(self.lines) or not self._outside_lines) and self.path.exists()

    def repair(self, now: float | None = None) -> None:
        """OK on a change that changed no line: the history is chained again and memory is used as it was. When
        memory.json is this install's, its pause and its waiting cards stand (Restore's path)."""
        if not self._history_only():
            raise ValueError("lines changed: keep or restore")
        if self._authentic is not None:
            self.restore(now)
        else:
            self.accept_outside(where="", now=now)

    def focus_links(self, now: float | None = None) -> list[dict]:
        """What the arbiter and the receipt read: each Focus line Pointe may use now, with the sessions its words name."""
        return [{"line_id": line.id, "sessions": list(line.sessions), "folder": line.folder}
                for line in self.loaded_lines(now) if line.section == "focus" and (line.sessions or line.folder)]

    # ---- writing ----

    def _focus_until(self, scope: str | None, until: float | None, now: float) -> float | None:
        """When a Focus line ends; None when the date asked for is more than a week away."""
        if until is not None:
            return float(until) if now < until <= now + FOCUS_MAX_SECS else None
        local = datetime.fromtimestamp(now, self.tz)
        if scope == "week":
            last = int(self._pref("week.last_day", DEFAULT_LAST_DAY))
            end = local.date() + timedelta(days=(last - local.weekday()) % 7 + 1)
            return datetime.combine(end, clock_time(0), tzinfo=self.tz).timestamp()
        return datetime.combine(local.date() + timedelta(days=1), FOCUS_ENDS_AT, tzinfo=self.tz).timestamp()

    def _refused(self, why: str, hebrew: bool = False) -> Result:
        return Result("refused", words(why, hebrew), why=why)

    def _closed(self) -> str | None:
        if not self.enabled():
            return "off"
        return "outside" if self.outside is not None else None

    def add(self, text: str, section: str = "standing", *, how: str, where: str = "", scope: str | None = None,
            until: float | None = None, sessions=(), replace: str | None = None, now: float | None = None,
            hebrew: bool = False, line_id: str | None = None) -> Result:
        """Keep a line: only for a voice turn with a clean owner signal or a bound yes, or a screen. Everything else
        proposes (`propose`). A confirmed proposal keeps its id (`line_id`), so Erase finds every row about it."""
        now = self._now(now)
        if section not in CAPS:
            raise ValueError(f"no section {section!r}")
        if closed := self._closed():
            return self._refused(closed, hebrew)
        text = clean(text)
        names = [s.name for s in sessions]
        if why := refusal(text, names):
            return self._refused(why, hebrew)
        approval = about_approvals(text, names)
        if approval and how in VOICE_HOWS:  # only a screen keeps a line about approvals
            return self.propose(text, section, by="voice", scope=scope, until=until, now=now, hebrew=hebrew,
                                sessions=sessions)
        ends = 0.0
        if section == "focus":
            ends = self._focus_until(scope, until, now)
            if ends is None:
                return self._refused("far", hebrew)
        self._expire(now)
        old = self._find(replace) if replace else None
        if replace and old is None:
            return self._refused("gone", hebrew)
        others = [line for line in self.lines if line.section == section and line is not old]
        if old is None and (same := next((line for line in others if notes.mostly_same(line.text, text)), None)):
            return Result("same", words("same", hebrew, text=same.text), line=same)
        if len(others) >= CAPS[section]:
            oldest = sorted(others, key=lambda line: line.at)[:2]
            name, name_he = SECTION_NAMES[section]
            say = words("full", hebrew, Section=name, section_he=name_he, a=oldest[0].text,
                        b=oldest[1].text if len(oldest) > 1 else oldest[0].text)
            return Result("full", say, choices=tuple(oldest))
        line = Line(line_id or _new_id("m"), section, text, now, how, where=where, until=ends,
                    announced=how not in SCREEN_HOWS, replaced=old.id if old else "", approval=approval)
        if section == "focus" and sessions:
            line.sessions, line.folder = _links(text, sessions)
        if old is not None:
            self.lines.remove(old)
            self._log("replaced", now, id=old.id, section=old.section, text=old.text, by=line.id)
        self.lines.append(line)
        self._log("add", now, id=line.id, line=asdict(line))
        self._save(now)
        self._last = {"at": now, "added": [line.id], "removed": [old] if old else []}
        say = "kept_preference" if approval else "kept" if how in VOICE_HOWS else "kept_screen"
        return Result("kept", words(say, hebrew, text=text), line=line)

    def propose(self, text: str, section: str = "standing", *, by: str, scope: str | None = None,
                until: float | None = None, now: float | None = None, hebrew: bool = False, sessions=()) -> Result:
        """A line that waits under "Waiting for you" until a screen that shows its exact text confirms it."""
        now = self._now(now)
        if section not in CAPS:
            raise ValueError(f"no section {section!r}")
        if closed := self._closed():
            return self._refused(closed, hebrew)
        text = clean(text)
        names = [s.name for s in sessions]
        if why := refusal(text, names):
            return self._refused(why, hebrew)
        if section == "focus" and self._focus_until(scope, until, now) is None:
            return self._refused("far", hebrew)
        ends = self._focus_until(scope, until, now) if section == "focus" else 0.0
        kept = next((x for x in self.live(now) if x.section == section and _copy(x.text, text) and x.until == ends), None)
        if kept is not None:  # nothing to confirm: a second one would wait on the screen
            return Result("same", words("there", hebrew, text=kept.text), line=kept)
        waits = next((p for p in self.proposals if p.get("from") == by and p["section"] == section and p["scope"] == scope
                      and p["until"] == until and _copy(p["text"], text)), None)
        if waits is None and sum(1 for p in self.proposals if p.get("from") == by) >= MAX_WAITING:
            return self._refused("waiting", hebrew)
        approval = about_approvals(text, names)  # the card says memory never approves anything
        proposal = waits or {"id": _new_id("p"), "text": text, "section": section, "scope": scope, "until": until, "at": now,
                    "from": by, "approval": approval}
        if waits is None:
            self.proposals.append(proposal)
            self._log("proposed", now, id=proposal["id"], text=text, section=section, **{"from": by})
            self._save(now)
        say = ("approval_card" if approval else "card") if by == "voice" else \
            ("proposed_preference" if approval else "proposed")
        return Result("proposed", words(say, hebrew), proposal=dict(proposal))

    def codes(self) -> dict[str, str]:
        """Each waiting proposal's one-time confirm code: for a screen, which shows the text beside it."""
        live = {p["id"] for p in self.proposals}
        self._codes = {pid: code for pid, code in self._codes.items() if pid in live}
        for pid in live - set(self._codes):
            self._codes[pid] = secrets.token_hex(16)
        return dict(self._codes)

    def confirm(self, pid: str, code: str, *, where: str, replace: str | None = None, now: float | None = None,
                sessions=()) -> Result:
        """A screen's Keep. Raises Refused without the proposal's code; the code is spent once the line is kept."""
        now = self._now(now)
        proposal, expected = self._proposal(pid), self._codes.get(pid)
        if proposal is None or not expected or not isinstance(code, str) or \
                not hmac.compare_digest(code.encode(), expected.encode()):
            raise Refused("that confirm code is not one this Pointe gave")
        got = self.add(proposal["text"], proposal["section"], how="confirmed", where=where, scope=proposal.get("scope"),
                       until=proposal.get("until"), replace=replace, now=now, sessions=sessions, line_id=pid)
        if got.kind == "kept":
            self.proposals.remove(proposal)
            self._codes.pop(pid, None)
            self._log("confirmed", now, id=pid)
            self._save(now)
        return got

    def drop(self, pid: str, now: float | None = None) -> bool:
        now = self._now(now)
        proposal = self._proposal(pid)
        if proposal is None or self.outside is not None:
            return False
        self.proposals.remove(proposal)
        self._codes.pop(pid, None)
        self._log("dropped", now, id=pid)
        self._save(now)
        return True

    def forget(self, line_id: str, now: float | None = None) -> Line | None:
        now = self._now(now)
        line = self._find(line_id)
        if line is None or self.outside is not None:
            return None
        self.lines.remove(line)
        self._log("forgotten", now, id=line.id, section=line.section, text=line.text)
        self._save(now)
        self._last = {"at": now, "added": [], "removed": [line]}
        return line

    def edit(self, line_id: str, text: str, *, where: str, now: float | None = None, sessions=()) -> Result:
        """A screen's Edit: the new words replace the line's; the old stay in History."""
        now = self._now(now)
        line = self._find(line_id)
        if closed := self._closed():
            return self._refused(closed)
        if line is None:
            return self._refused("gone")
        text = clean(text)
        if why := refusal(text, [s.name for s in sessions]):
            return self._refused(why)
        was, line.text, line.how, line.where, line.announced = line.text, text, "typed", where, False
        self._log("edited", now, id=line.id, text=text, was=was)
        self._save(now)
        say = "kept_preference" if about_approvals(text, [s.name for s in sessions]) else "kept_screen"
        return Result("kept", words(say, text=text), line=line)

    def move(self, line_id: str, section: str, *, where: str = "", now: float | None = None) -> Result:
        """A screen's Move. A Focus line that leaves Focus no longer ends by itself, so it is said once by voice."""
        now = self._now(now)
        line = self._find(line_id)
        if closed := self._closed():
            return self._refused(closed)
        if line is None or section not in CAPS:
            return self._refused("gone")
        if line.section != section and sum(1 for x in self.lines if x.section == section) >= CAPS[section]:
            oldest = sorted((x for x in self.lines if x.section == section), key=lambda x: x.at)[:2]
            name, name_he = SECTION_NAMES[section]
            return Result("full", words("full", Section=name, section_he=name_he, a=oldest[0].text,
                                        b=oldest[-1].text), choices=tuple(oldest))
        if line.section == "focus" and section != "focus":
            line.announced, line.where = False, where or line.where
        line.section = section
        line.until = self._focus_until("today", None, now) if section == "focus" else 0.0
        self._log("moved", now, id=line.id, section=section, until=line.until)
        self._save(now)
        return Result("kept", "", line=line)

    def undo(self, now: float | None = None) -> Result:
        """The last change, within 15 seconds: a line just kept is erased, a line just forgotten comes back."""
        now = self._now(now)
        last, self._last = self._last, None
        if last is None or now - last["at"] > UNDO_SECS or self.outside is not None:
            return Result("nothing")
        for section in {line.section for line in last["removed"]}:
            back = sum(1 for line in last["removed"] if line.section == section)
            staying = sum(1 for line in self.lines if line.section == section and line.id not in last["added"])
            if staying + back > CAPS[section]:
                name, name_he = SECTION_NAMES[section]
                return Result("full", words("undo_full", Section=name, section_he=name_he))
        for line_id in last["added"]:
            self.erase(line_id, now=now)
        for line in last["removed"]:
            self.lines.append(line)
            self._log("add", now, id=line.id, line=asdict(line))
        self._save(now)
        return Result("undone", words("undone"))

    def pause(self, now: float | None = None) -> None:
        """Stop using memory. While memory was changed outside Pointe the pause is held and memory.json is left as it is:
        it is the change a screen has to look at."""
        now = self._now(now)
        self._log("paused", now)
        if self.outside is not None:
            self.pause_held = True
            return
        self.paused = True
        self._save(now)

    def vendor_ok(self, vendor: str) -> bool:
        """A screen gave the one-time OK to send lines to this vendor (standing.NEEDS_OK); not while memory was changed
        outside Pointe."""
        return self.outside is None and vendor in self.vendors

    def allow_vendor(self, vendor: str, *, where: str, now: float | None = None) -> None:
        """A screen's OK, after it showed standing.NEEDS_OK's sentence. A route gives it only to a screen."""
        now = self._now(now)
        if self.outside is not None:
            return
        self.vendors[vendor] = {"at": now, "where": where}
        self._log("vendor_ok", now, vendor=vendor, where=where)
        self._save(now)

    def withdraw_vendor(self, vendor: str, now: float | None = None) -> None:
        """No more lines to this vendor: the brain's block is rebuilt without them before its next request."""
        now = self._now(now)
        if self.vendors.pop(vendor, None) is not None and self.outside is None:
            self._log("vendor_withdrawn", now, vendor=vendor)
            self._save(now)

    def resume(self, now: float | None = None) -> bool:
        now = self._now(now)
        if self.outside is not None:
            return False
        self.paused, self.call_paused = False, False
        self._log("resumed", now)
        self._save(now)
        return True

    def erase(self, item_id: str, now: float | None = None) -> bool:
        """Gone from both files at once: a line, or a proposal, and every entry about it. Not while memory was changed
        outside Pointe: Keep or Restore first."""
        now = self._now(now)
        if self.outside is not None:
            return False
        self.lines = [line for line in self.lines if line.id != item_id]
        self.proposals = [p for p in self.proposals if p.get("id") != item_id]
        self._codes.pop(item_id, None)
        self._rewrite_history(lambda e: e.get("id") != item_id)
        self._log("erased", now)
        self._save(now)
        return True

    def erase_all(self) -> None:
        """Forget everything: both files go."""
        for path in (self.path, self.history_path):
            path.unlink(missing_ok=True)
        self._codes, self._pending, self._last = {}, None, None
        self._load()

    def _admit(self, found: list[Line], *, where: str, now: float) -> list[Line]:
        """What Keep or Restore may load: every line passes the refusals and the caps, a Focus end is clamped to at most
        a week (none, or one gone by, ends today), and a line that is not exactly as the authenticated history has it
        (id, words, section and end) is marked as kept on this screen and said once by voice. The lines the history
        knows come first, so a flood cannot push them out."""
        known = self._replay_state(now)[0]
        known_keys = {self._key_of(line) for line in known.values()}
        first = [line for line in found if self._key_of(line) in known_keys]
        ordered = first + [line for line in found if self._key_of(line) not in known_keys]
        admitted: list[Line] = []
        seen: set[str] = set()
        for line in ordered:
            if line.id in seen or line.section not in CAPS or not isinstance(line.text, str):
                continue
            is_known = self._key_of(line) in known_keys
            line = known[line.id] if is_known else line
            line.text = clean(line.text)
            if refusal(line.text) or sum(1 for x in admitted if x.section == line.section) >= CAPS[line.section]:
                continue
            if line.section == "focus":
                if not line.until or line.until <= now:
                    line.until = self._focus_until("today", None, now)
                line.until = min(float(line.until), now + FOCUS_MAX_SECS)
            else:
                line.until = 0.0
            if not is_known or self._key_of(line) not in known_keys:
                line.how, line.where, line.announced = "outside", where, False
                self._log("add", now, id=line.id, line=asdict(line))
            seen.add(line.id)
            admitted.append(line)
        for line_id in set(known) - seen:
            self._log("forgotten", now, id=line_id, section=known[line_id].section, text=known[line_id].text)
        return admitted

    def accept_outside(self, *, where: str, now: float | None = None) -> None:
        """A screen keeps what another process wrote, within every rule a keep obeys (`_admit`)."""
        now = self._now(now)
        if self.outside is None:
            return
        self._rewrite_history(lambda e: True)  # rows out of the chain go before new ones join it
        self.lines = self._admit(self._outside_lines, where=where, now=now)
        self._decided(now)

    def restore(self, now: float | None = None) -> None:
        """A screen goes back to the last state Pointe can prove, after a change outside Pointe. When memory.json is
        this install's and only the history disagrees (rows cut, moved, written twice or rolled back), that is
        memory.json, and the history is made to agree with it: nothing it forgot or erased comes back. Otherwise it is
        what the history's chain says; its last rows may have been cut too, so each line it gives back is said once by
        voice."""
        now = self._now(now)
        if self.outside is None:
            return
        if self._authentic is not None:
            lines, proposals, paused = self._authentic
            ids = {line.id for line in lines} | {p["id"] for p in proposals}
            self._rewrite_history(lambda e: not e.get("id") or e["id"] in ids)
            known = {self._key_of(line) for line in self._replay_state(now)[0].values()}
            for line in lines:
                if self._key_of(line) not in known:
                    self._log("add", now, id=line.id, line=asdict(line))
            self.lines, self.proposals = lines, proposals
            self._log("restored", now)
            self._decided(now, paused=paused)
            return
        self._rewrite_history(lambda e: True)
        lines, _ = self._replay_state(now)
        self.lines = self._admit(list(lines.values()), where="", now=now)
        for line in self.lines:
            line.announced = False
        self.proposals = []
        self._log("restored", now)
        self._decided(now)

    def _decided(self, now: float, paused: bool | None = None) -> None:
        replayed = self._replay_state(now)[1]
        self.paused = (replayed if paused is None else paused) or self.pause_held
        if self.paused != replayed:  # the history says the same as memory.json from here on
            self._log("paused" if self.paused else "resumed", now)
        self.outside, self._outside_lines, self.pause_held, self._authentic = None, [], False, None
        self._save(now)

    # ---- C3: a screen's confirm is said once by voice ----

    def unannounced(self) -> list[Line]:
        """Lines confirmed on a screen and not yet said by voice, each given out once a run. They are marked said only
        by `mark_announced`, once the daemon has said them: one not said comes back at the next start."""
        if self.outside is not None:
            return []
        lines = [line for line in self.lines if not line.announced and line.id not in self._handed]
        self._handed |= {line.id for line in lines}
        return lines

    def mark_announced(self, ids, now: float | None = None) -> None:
        ids = set(ids)
        for line in self.lines:
            if line.id in ids:
                line.announced = True
        self._handed -= ids
        if self.outside is None:
            self._save(self._now(now))

    def release(self, ids) -> None:
        """The daemon could not say them: they are given out again at the next clean turn."""
        self._handed -= set(ids)

    def announce(self, turn: Turn, now: float | None = None) -> Announcement | None:
        """The words that say the lines confirmed on a screen, for a turn that is surely the owner's voice (a voiceprint
        or a device's push-to-talk: a screen or a cookie is the weaker proof being checked); a bare "forget" in the next
        minute drops them."""
        now = self._now(now)
        if signal(turn) != "keep" or turn_signal(turn) not in ANNOUNCE_SIGNALS:
            return None
        lines = self.unannounced()
        if not lines:
            return None
        self._announced = ([line.id for line in lines], now + YES_SECS)
        return Announcement(announcement(lines, self.tz, _hebrew(turn.text)), tuple(line.id for line in lines))

    # ---- the voice ----

    def on_turn(self, turn: Turn, now: float | None = None, sessions=()) -> Reply | None:
        """An owner turn, as it is taken. A Reply when memory took it (the daemon says `say`), None when the words are
        not memory's and go on as before."""
        now = self._now(now)
        if turn.source != "owner" or turn.meeting:
            return None
        hebrew = _hebrew(turn.text)
        if turn.over_mouth and not turn.typed:
            # A device press that cut Pointe off: the hand is the owner's, the words may be mixed with Pointe's voice.
            if turn.ptt == "device" and not turn.own_words and not turn.guest and parse_opener(turn.text) is not None:
                return Reply(words("say_again", hebrew))
            return None  # Pointe's own words heard back, or an agent's spoken in a direct conversation: not even a card
        pending, self._pending = self._pending, None
        if pending is not None and now <= pending["until"] and not turn.guest:
            if (reply := self._answer(pending, turn, now, sessions, hebrew)) is not None:
                return reply
        said = " ".join(turn.text.lower().split()).strip(" .!?,")
        if not turn.guest:
            if (reply := self._commands(said, turn, now, hebrew)) is not None:
                return reply
        opener = parse_opener(turn.text)
        if opener is None:
            return None
        decision = signal(turn)
        if decision == "nothing":
            return Reply(words("guest", hebrew)) if turn.guest else None
        closed = self._closed() or ("paused_add" if self.paused or self.call_paused else None)
        if closed:
            return Reply(words(closed, hebrew))
        names = [s.name for s in sessions]
        if why := refusal(opener.text, names):
            return Reply(words(why, hebrew))
        if about_approvals(opener.text, names) and turn_signal(turn) != "screen":  # only a screen keeps it
            got = self.propose(opener.text, opener.section, by="voice", scope=opener.scope, now=now, hebrew=hebrew,
                               sessions=sessions)
            return Reply(got.say)
        if decision == "keep":
            how = {"voiceprint": "voiceprint", "ptt_device": "ptt", "screen": "typed"}[turn_signal(turn)]
            got = self.add(opener.text, opener.section, how=how, where=turn.where if how == "typed" else "",
                           scope=opener.scope, sessions=sessions, now=now, hebrew=hebrew)
            if got.kind == "same":
                self._pending = {"kind": "same", "until": now + YES_SECS, "opener": opener, "how": how,
                                 "where": turn.where, "replace": got.line.id, "line": got.say}
                return Reply(got.say, readback=True)
            if got.kind == "full":
                self._pending = {"kind": "full", "until": now + YES_SECS, "opener": opener, "how": how,
                                 "where": turn.where, "choices": got.choices}
            return Reply(got.say, kept=got.kind == "kept")
        if decision == "yes" and self._fits(opener, now):
            say = words("readback", hebrew, text=opener.text)
            self._pending = {"kind": "yes", "until": now + YES_SECS, "opener": opener, "line": say}
            return Reply(say, readback=True)
        got = self.propose(opener.text, opener.section, by="voice", scope=opener.scope, now=now, hebrew=hebrew)
        return Reply(got.say)

    def pending_readback(self) -> str | None:
        """The read-back a yes may answer now, for the daemon's read-back rules."""
        return self._pending.get("line") if self._pending and self._pending["kind"] in ("yes", "same") else None

    def _fits(self, opener: Opener, now: float) -> bool:
        """Room for the line, and nothing like it there: a bound yes keeps only a plain add; a choice goes to a card."""
        others = [line for line in self.live(now) if line.section == opener.section]
        return len(others) < CAPS[opener.section] and not any(notes.mostly_same(x.text, opener.text) for x in others)

    def _answer(self, pending: dict, turn: Turn, now: float, sessions, hebrew: bool) -> Reply | None:
        opener: Opener = pending["opener"]
        if pending["kind"] in ("yes", "same"):
            if turn.yes == "deny":
                return Reply(words("not_kept" if pending["kind"] == "yes" else "nothing_changed", hebrew))
            if turn.yes != "allow":
                return None
            if pending["kind"] == "same" and signal(turn) != "keep":
                return Reply(words("replace_signal", hebrew))
            if pending["kind"] == "yes" and turn.enrolled and turn_signal(turn) == "none":
                got = self.propose(opener.text, opener.section, by="voice", scope=opener.scope, now=now, hebrew=hebrew,
                                   sessions=sessions)  # the lock is enrolled and did not match this yes
                return Reply(got.say)
            if pending["kind"] == "yes":
                got = self.add(opener.text, opener.section, how="yes", scope=opener.scope, sessions=sessions, now=now,
                               hebrew=hebrew)
            else:
                got = self.add(opener.text, opener.section, how=pending["how"], where=pending["where"],
                               scope=opener.scope, sessions=sessions, replace=pending["replace"], now=now, hebrew=hebrew)
            return Reply(got.say, kept=got.kind == "kept")
        said = " ".join(turn.text.lower().split()).strip(" .!?,")
        if said in _NEVER_MIND:
            return Reply(words("nothing_changed", hebrew))
        if signal(turn) != "keep":
            return None
        choices = pending["choices"]
        picked = None
        if said in _FIRST:
            picked = choices[0]
        elif said in _SECOND and len(choices) > 1:
            picked = choices[1]
        else:
            matches = [c for c in choices if notes.mostly_same(c.text, turn.text)]
            picked = matches[0] if len(matches) == 1 else None
        if picked is None:
            return None
        got = self.add(opener.text, opener.section, how=pending["how"], where=pending["where"], scope=opener.scope,
                       sessions=sessions, replace=picked.id, now=now, hebrew=hebrew)
        return Reply(got.say, kept=got.kind == "kept")

    def _commands(self, said: str, turn: Turn, now: float, hebrew: bool) -> Reply | None:
        """Undo, forget, pause and resume by voice. Forget and pause take something away, so any owner turn may say
        them; undo and resume can add, so they need the same clean signal as a keep."""
        if said in _UNDO:
            if self._last is None or now - self._last["at"] > UNDO_SECS:
                return None
            if signal(turn) != "keep":  # an undo can bring a forgotten line back: the same proof as a keep
                return Reply(words("undo_signal", hebrew))
            got = self.undo(now)
            return Reply(got.say) if got.kind in ("undone", "full") else None
        ids, until = self._announced
        if said in _BARE_FORGET:
            if not ids or now > until:
                return None
            self._announced = ([], 0.0)
            gone = [line for line in (self.forget(i, now) for i in ids) if line is not None]
            return Reply(words("forgotten", hebrew, text="; ".join(line.text for line in gone))) if gone else None
        if (named := forget_words(said)) is not None:
            if self.outside is not None:
                return Reply(words("outside", hebrew))
            line = self._match(named, now)
            if line is None:
                return None
            self.forget(line.id, now)
            return Reply(words("forgotten", hebrew, text=line.text))
        if _PAUSE.search(said):
            self.call_paused = True
            return Reply(words("paused", hebrew))
        if _RESUME.search(said):
            if signal(turn) != "keep":
                return Reply(words("stays_paused", hebrew))
            if not self.resume(now):
                return Reply(words("outside", hebrew))
            return Reply(words("resumed", hebrew))
        return None

    def _match(self, said: str, now: float) -> Line | None:
        """The one line these words name: most of their content words are in it."""
        wanted = notes._content(said)
        if not wanted:
            return None
        scored = [(len(wanted & notes._content(line.text)) / len(wanted), line) for line in self.live(now)]
        best = [line for score, line in scored if score >= 0.6]
        return best[0] if len(best) == 1 else None


_UNDO = {"undo", "undo that", "בטל", "תבטל", "תבטלי", "בטל את זה", "תבטל את זה"}
_BARE_FORGET = {"forget", "forget it", "forget that", "שכח", "תשכח", "תשכחי", "תשכח את זה", "תשכחי את זה"}
_NEVER_MIND = {"never mind", "nevermind", "neither", "none", "keep them", "לא משנה", "אף אחד", "אף אחת"}
_FIRST = {"the first", "the first one", "first", "first one", "הראשון", "הראשונה"}
_SECOND = {"the second", "the second one", "second", "second one", "השני", "השנייה"}
_FORGET = re.compile(r"^(?:pointe\s*,?\s+)?(?:forget\s+that|(?:תשכח|תשכחי|שכח)\s*ש)\s*(?P<rest>\S.*)$")
_PAUSE = re.compile(r"\b(?:don'?t|do\s+not)\s+use\s+my\s+memory\b|\bpause\s+(?:my\s+)?memory\b"
                    r"|אל\s+ת(?:שתמש|שתמשי)\s+בזיכרון|ת(?:שהה|שהי)\s+את\s+הזיכרון")
_RESUME = re.compile(r"\buse\s+my\s+memory\s+again\b|\bresume\s+(?:my\s+)?memory\b|\bunpause\s+(?:my\s+)?memory\b"
                     r"|ת(?:שתמש|שתמשי)\s+שוב\s+בזיכרון")


def forget_words(text: str) -> str | None:
    """The words after "forget that" (or the Hebrew), which name the line to forget; None for other words."""
    found = _FORGET.match(" ".join((text or "").lower().split()).strip(" .!?,"))
    return found["rest"] if found else None


def _links(text: str, sessions) -> tuple[list, str]:
    """The sessions a Focus line's words name, and their folder when they share one."""
    from pointe.sessions import named_sessions  # not at the top: sessions.py imports much of Pointe

    named = named_sessions(text, list(sessions))
    folders = {getattr(s, "cwd", "") for s in named}
    return [s.id for s in named], (folders.pop() if len(folders) == 1 else "")


def announcement(lines: list[Line], tz=None, hebrew: bool = False) -> str:
    said = _announcement(lines, tz, hebrew)
    return f"{said} {_NOTE[1 if hebrew else 0]}" if any(line.approval for line in lines) else said


def _announcement(lines: list[Line], tz=None, hebrew: bool = False) -> str:
    if len(lines) == 1:
        line = lines[0]
        clock = datetime.fromtimestamp(line.at, tz).strftime("%H:%M")
        if hebrew:
            return f"שורה אחת אושרה ב{WHERE_NAMES.get(line.where, 'מסך')} ב-{clock}: {line.text}. אפשר להגיד תשכח כדי להסיר אותה."
        return (f"One line was confirmed on {WHERE_NAMES.get(line.where, 'a screen')} at {clock}: {line.text}. "
                f"Say forget to drop it.")
    joined = "; ".join(line.text for line in lines)
    if hebrew:
        return f"{len(lines)} שורות אושרו במסך: {joined}. אפשר להגיד תשכח כדי להסיר אותן."
    return f"{len(lines)} lines were confirmed on a screen: {joined}. Say forget to drop them."


# ---------- the owner-turn list (frozen interface: other modules read it) ----------

_TURNS: dict[str, list[dict]] = {}
_turn_ids = iter(range(1, 1 << 62))


def _call_key(call) -> str:
    """A call's key: its record's name. The daemon passes the name; a reader may pass the record's path."""
    return Path(call).stem if isinstance(call, Path) or "/" in str(call) else str(call)


def record_turn(call, turn: Turn, at: float | None = None) -> dict | None:
    """One turn of the call, as it was taken: only a turn of the owner's own line (a guest's is marked as one). Session
    replies, MCP asks, relayed text and notes never come here. A meeting turn is a placeholder with no words: meeting
    words never come back from here."""
    if turn.source != "owner":
        return None
    entry = {"id": f"t{next(_turn_ids)}", "text": "" if turn.meeting else turn.text,
             "at": time.time() if at is None else at, "how": "typed" if turn.typed else "heard",
             "signal": "none" if turn.meeting else turn_signal(turn),
             "echo_judged": bool(turn.echo_guard and not turn.typed), "speaker": "guest" if turn.guest else "owner",
             "meeting": turn.meeting, "own_words": turn.own_words}
    call = _call_key(call)
    turns = _TURNS.pop(call, [])
    turns.append(entry)
    _TURNS[call] = turns[-TURNS_KEPT:]  # the newest call last: the oldest goes first
    while len(_TURNS) > CALLS_KEPT:
        _TURNS.pop(next(iter(_TURNS)))
    return dict(entry)


def owner_turns(call) -> list[dict]:
    """The owner's own turns in a call (its record's path or name), oldest first, kept in memory for the last 8 calls:
    [{id, text, at, how: heard|typed, signal, echo_judged, speaker: owner|guest, meeting, own_words}].

    signal: the clean owner signal the turn carried (turn_signal). "voiceprint": the voice lock is enrolled and matched;
    "ptt_device": push-to-talk held on a device on the call's own link; "screen": typed on the page, the Mac app or the
    phone; "none": none of those, or a press through the shortcut route, or words heard while Pointe spoke or within
    its tail (in a direct conversation an agent's words are spoken aloud). Only a turn with a signal is surely the
    owner's; a "none" turn may be an echo or someone in the room.
    echo_judged: the ears that heard it have the echo guard (Soniox), so Pointe's own voice was told apart from the
    owner's; False for typed turns and for ears without it, where a "none" turn may be Pointe's own words heard back.
    speaker: "guest" for a guest's line on a shared call; read only "owner" for anything said to be the owner's.
    meeting: a turn taken in a meeting; its text is "" and its signal "none": meeting words never come back.
    own_words: the words repeat what Pointe said (heard back): never the owner's, whatever else the turn says."""
    return [dict(t) for t in _TURNS.get(_call_key(call), [])]


def all_owner_turns() -> dict[str, list[dict]]:
    """owner_turns of every call kept in memory, by its record's name: read with no file touched."""
    return {call: owner_turns(call) for call in list(_TURNS)}


def focus_links(now: float | None = None) -> list[dict]:
    """[{line_id, sessions: [id], folder}]: what the arbiter and the receipt read."""
    return STORE.focus_links(now) if STORE is not None else []


def unannounced() -> list[Line]:
    return STORE.unannounced() if STORE is not None else []


# ---------- `pointe memory` ----------

USAGE = ('usage: pointe memory [--json] | why <id> [--json] | add <text> [--focus today|week | --goal] | forget <id> '
         '| pause | export <file> [--replace]')
NOT_A_TERMINAL = ("pointe memory {what} is refused when its input is not a terminal: a speed bump against an agent's "
                  "shell tool, not proof that you typed it. Use a Pointe screen, or say it on a call.")


def _typed() -> bool:
    return sys.stdin.isatty()


def _ask(question: str) -> bool:
    """A yes at a terminal; no terminal is a no."""
    if not sys.stdin.isatty():
        return False
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def render_why(why: dict) -> str:
    """`pointe memory why <id>`: where a line came from, in words."""
    if not why.get("text"):
        return why.get("say") or "No such line: pointe memory lists them."
    out = [f"\"{why['text']}\"", f"  In: {SECTION_NAMES.get(why.get('section'), (why.get('section'),))[0]}"]
    if isinstance(why.get("at"), (int, float)):
        out.append(f"  Kept: {time.strftime('%d %b %Y, %H:%M', time.localtime(why['at']))}, {why.get('how') or 'how unknown'}")
    if isinstance(why.get("until"), (int, float)):
        out.append(f"  Ends: {time.strftime('%d %b, %H:%M', time.localtime(why['until']))}")
    if why.get("replaced"):
        out.append(f"  It replaced: \"{why['replaced']}\"")
    return "\n".join(out)


def render(view: dict) -> str:
    if view.get("outside"):
        out = [view["say"]]
        out += [f"  added outside Pointe: {t}" for t in view["outside"].get("added", [])]
        out += [f"  removed outside Pointe: {t}" for t in view["outside"].get("removed", [])]
        return "\n".join(out)
    head = f"Memory: {view['count']} of {view['of']} lines"
    if not view.get("on"):
        head += " (off)"
    elif view.get("paused"):
        head += " (paused)"
    out = [head, "Only lines you said, typed, or kept are used."]
    if view.get("waiting"):
        out.append("Waiting for a screen:")
        out += [f"  {p['id']}  \"{p['text']}\"  " + ("heard on a call, without proof that it was you" if p.get("from") == "voice"
                                                     else "proposed by a program on this Mac, which may be an agent")
                for p in view["waiting"]]
    for section, (name, _) in SECTION_NAMES.items():
        rows = [line for line in view["lines"] if line["section"] == section]
        out.append(f"{name.upper()}  {CAPS[section]} at most" + ("  ends by itself" if section == "focus" else ""))
        out += [f"  {line['id']}  {line['text']}  ({line['how']})" for line in rows] or ["  none"]
    return "\n".join(out)


def markdown(view: dict) -> str:
    out = ["# Pointe memory", "", "Only lines you said, typed, or kept are used.", ""]
    for section, (name, _) in SECTION_NAMES.items():
        out += [f"## {name}", ""] + [f"- {line['text']}" for line in view["lines"] if line["section"] == section] + [""]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    what = argv[0] if argv and not argv[0].startswith("--") else "list"
    rest = argv[1:] if what != "list" else argv
    if what in ("add", "forget", "pause") and not _typed():
        print(NOT_A_TERMINAL.format(what=what), file=sys.stderr)
        return 1
    from pointe.hub_nodes import _daemon  # not at the top: only the command line talks to the daemon
    if what == "list":
        view = _daemon("GET", "/voice/memory")
        print(json.dumps(view, ensure_ascii=False, indent=1) if "--json" in rest else render(view))
        return 0
    if what == "why" and rest and not rest[0].startswith("--") and set(rest[1:]) <= {"--json"}:
        why = _daemon("GET", f"/voice/memory/why?id={rest[0]}")
        print(json.dumps(why, ensure_ascii=False, indent=1) if "--json" in rest else render_why(why))
        return 0
    if what == "add" and rest:
        section, scope, words = "standing", None, list(rest)
        if "--goal" in words:
            section = "goals"
        if "--focus" in words:
            i = words.index("--focus")
            section, scope = "focus", (words.pop(i + 1) if i + 1 < len(words) and words[i + 1] in ("today", "week") else "today")
        text = " ".join(a for a in words if not a.startswith("--"))  # unquoted, the line is every word, not the first
        got = _daemon("POST", "/voice/memory/add", {"text": text, "section": section, "scope": scope})
        print(got.get("say") or "Proposed. Confirm it on a Pointe screen.")
        return 0
    if what == "forget" and len(rest) == 1:
        _daemon("POST", "/voice/memory/forget", {"id": rest[0]})
        print("Forgotten. It stays in History for 30 days.")
        return 0
    if what == "pause":
        _daemon("POST", "/voice/memory/pause", {})
        print("Memory paused. Turn it back on on a Pointe screen.")
        return 0
    if what == "resume":
        print('Turn memory back on on a Pointe screen, or say "use my memory again" on a call holding push-to-talk.')
        return 1
    if what == "export" and rest and not rest[0].startswith("--") and set(rest[1:]) <= {"--replace"}:
        path = Path(rest[0])
        if path.exists() and "--replace" not in rest and not _ask(f"{path} exists. Replace it with your memory?"):
            print(f"Not written: {path} exists, and Pointe does not replace a file unasked. Name another file, or add "
                  "--replace.", file=sys.stderr)
            return 1
        text = markdown(_daemon("GET", "/voice/memory"))
        try:
            path.write_text(text)
        except OSError as e:
            print(f"{path} could not be written ({e.strerror or type(e).__name__}): check the folder exists and is yours.",
                  file=sys.stderr)
            return 1
        print(f"Written: {path}. Nothing reads it back into Pointe.")
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
