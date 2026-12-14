"""A direct conversation with an agent (docs/features/direct-conversation.md): the owner's words reach the agent as
they were said, and the agent's own words are read as written, in the agent's voice. No model stands between them.

This module holds the rules, in code, with no model and no I/O; the daemon wires them to the call:

- `command`: the few whole short utterances Pointe catches itself instead of sending ("back", "stop", "again", "go on").
- `split`: which part of a reply is said and which is only shown.
- `Ledger`: one record per reply, a state per sentence. A sentence goes to the mouth once; only "again" says it twice.
- the fixed lines Pointe says in its own voice, in English and Hebrew.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

# ---------- what Pointe catches locally ----------

COMMAND_WORDS = 6  # a catch is a whole short utterance: anything longer is words for the agent

_LEAD = r"^\W*(?:(?:ok(?:ay)?|so|and|please|now|אוקיי|אוקי|טוב|בבקשה)\W+)*"
_TAIL = r"(?:\W+(?:please|now|בבקשה|עכשיו))*\W*$"
_COMMANDS = {
    "back": r"back|go back|orchestrator mode|all sessions(?: mode)?|back to (?:pointe|the orchestrator|orchestrator mode|all sessions(?: mode)?)|"
            r"ת?חזו?רי?|ת?חזו?רי? (?:לפוינט|אחורה|למצב מתזמר|למתזמר)|מצב מתזמר",
    "stop": r"stop|stop it|stop that|quiet|be quiet|enough|hush|"
            r"ת?עצרי|ת?עצור|די|שקט|מספיק|תפסיקי?",
    "again": r"again|say (?:that|it) again|repeat (?:that|it)|one more time|come again|"
             r"שוב|עוד פעם|ת?חזו?רי? על זה|תגידי? (?:את זה )?שוב",
    "go_on": r"go on|continue|keep going|carry on|go ahead and continue|"
             r"ת?משיכי|ת?משיך|המשך|המשיכי",
}
_COMPILED = {kind: re.compile(_LEAD + "(?:" + words + ")" + _TAIL, re.I) for kind, words in _COMMANDS.items()}
_POINTE = re.compile(r"^\W*(?:hey\W+|היי\W+)?(?:pointe|פוינט)\b\W*(?P<rest>\S.*)$", re.I | re.S)
_RELAY = re.compile(r"^\W*(?:(?:please|now)\W+)*(?:send|give|pass|forward|relay|tell)\s+(?:that|this|it|(?:her|his|its|their|the)"
                    r"\s+(?:answer|reply))\s+to\s+\S|^\W*(?:ת?עבירי?|ת?שלחי?|שלח|העבר)\s+את\s+(?:זה|התשובה)\s+ל", re.I)


@dataclass(frozen=True)
class Command:
    kind: str  # back | stop | again | go_on | pointe | relay
    rest: str = ""  # "pointe": the words after the name


def command(text: str) -> Command | None:
    """What these words ask of Pointe itself, or None: they are words for the agent. Only a whole short utterance is a
    command ("go back"); the same words inside a sentence ("go back to the second option") go through."""
    said = (text or "").strip()
    if not said:
        return None
    if (m := _POINTE.match(said)) is not None:
        return Command("pointe", m.group("rest").strip())
    if _RELAY.match(said):
        return Command("relay")
    if len(re.findall(r"[\w']+", said)) > COMMAND_WORDS:
        return None
    for kind, pattern in _COMPILED.items():
        if pattern.match(said):
            return Command(kind)
    return None


CAUGHT = {  # what the screen says a catch did, beside "Send to <name> instead"
    "back": "Left the conversation", "stop": "Stopped", "again": "Said the last reply again",
    "go_on": "Went on with the reply", "pointe": "Asked Pointe", "relay": "Asked Pointe to pass it on",
    "switch": "Moved to another agent", "approval": "Answered the approval", "listening": "Only listening: not sent",
    "quick": "Changed a setting",
}

# ---------- the fixed lines, always in Pointe's voice ----------

HEBREW = re.compile(r"[֐-׿]")
_WORKS_HE = {"she": "עובדת", "he": "עובד", "they": "עובדים", "it": "עובד"}
_OBJECT = {"she": "her", "he": "him", "they": "them", "it": "it"}
_OBJECT_HE = {"she": "אותה", "he": "אותו", "they": "אותם", "it": "אותו"}


def hebrew(text: str) -> bool:
    return bool(HEBREW.search(text or ""))


def line(key: str, name: str = "", refer: str = "it", he: bool = False) -> str:
    """One of Pointe's own lines in a direct conversation. Fixed words: no model writes them, and no agent text is in
    them but the agent's name."""
    refer = refer if refer in _OBJECT else "it"
    if he:
        return {
            "entered": f"{name}.",
            "entered_first": f"{name}. כדי לצאת, אמור חזור.",
            "back": "חזרתי.",
            "stopped": "עצרתי.",
            "not_stopped": f"לא הצלחתי לעצור {_OBJECT_HE[refer]}. לא אקרא את התשובה.",
            "on_screen": "זה על המסך שלך.",
            "still_working": f"{name} עדיין {_WORKS_HE[refer]}.",
            "nothing_again": "אין עדיין תשובה לחזור עליה.",
            "nothing_more": "אין המשך לקרוא.",
            "more_on_screen": "השאר על המסך.",
        }[key]
    return {
        "entered": f"{name}.",
        "entered_first": f"{name}. Say back to leave.",
        "back": "Back.",
        "stopped": "Stopped.",
        "not_stopped": f"I could not stop {_OBJECT[refer]}. I will not read the answer.",
        "on_screen": "It is on your screen.",
        "still_working": f"{name} is still working.",
        "nothing_again": "There is no reply to say again yet.",
        "nothing_more": "There is nothing more to read.",
        "more_on_screen": "The rest is on your screen.",
    }[key]


# ---------- which part of a reply is said ----------

TTS_OPEN, TTS_CLOSE = "[[tts:text]]", "[[/tts:text]]"
_RULE = re.compile(r"(?m)^[ \t]*-{3,}[ \t]*$")
_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"'”’)]*\s+|\n{2,}")
OVER = 1.5  # the agent may run this far over its length before Pointe stops reading and shows the rest


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text.strip()) if s and s.strip()]


def words(text: str) -> int:
    return len(re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text))


@dataclass
class Parts:
    spoken: list[str]  # the sentences to say, cleaned for speech, in order
    screen: str  # what is only shown ("On screen, not read aloud"); "" when everything is said
    how: str  # tts (the agent's own spoken block) | rule (before its "---" line) | fit (the leading sentences) | screen
    closed: bool = True  # the spoken part is whole: no later text of this reply can add to it


def split(text: str, limit_words: int, limit_sentences: int, clean: Callable[[str], str | None] | None = None,
          final: bool = True) -> Parts:
    """The said part and the shown part of an agent's reply, in code: its `[[tts:text]]` block when it wrote one; else
    what stands before a `---` line; else the leading sentences that fit its reply length. `clean` makes a sentence
    speakable (markdown out, code names as words) or returns None for one that cannot be read (code, a table, a link):
    reading stops there. `final` False: the reply is still arriving, so its last sentence is held back.

    The same text always gives the same parts, and a longer text of the same reply only adds sentences."""
    clean = clean or (lambda s: s)
    raw = text or ""
    if TTS_OPEN in raw:
        how = "tts"
        head, _, rest = raw.partition(TTS_OPEN)
        inside, close, tail = rest.partition(TTS_CLOSE)
        source, closed = inside, bool(close) or final
        shown = (head + tail).strip() if close or final else head.strip()
    elif (rule := _RULE.search(raw)) is not None:
        how, source, closed, shown = "rule", raw[:rule.start()], True, raw[rule.end():].strip()
    else:
        how, source, closed, shown = "fit", raw, final, ""
    found = sentences(source)
    if not closed and found:
        found = found[:-1]  # it may still grow, or be corrected: never said before the next one starts
    spoken: list[str] = []
    count = at = 0
    for at, sentence in enumerate(found):
        said = clean(sentence)
        n = words(said or "")
        over = count + n > limit_words * OVER or len(spoken) >= limit_sentences * (1 if how == "fit" else 2)
        if said is None or not said.strip() or (spoken and over) or (not spoken and n > limit_words * 3):
            break
        spoken.append(said.strip())
        count += n
    else:
        at = len(found)
    rest_unsaid = " ".join(found[at:]).strip() if closed else ""
    if closed:
        shown = "\n\n".join(p for p in (rest_unsaid, shown) if p)
    if closed and not spoken:
        how = "screen"
        shown = shown or raw.strip()
    return Parts(spoken, shown, how, closed)


# ---------- the reply ledger ----------

WAITING, SPEAKING, HEARD, CUT, SHOWN = "waiting", "speaking", "heard", "cut", "shown"


def _norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


@dataclass
class Sentence:
    text: str
    state: str = WAITING
    said: int = 0  # how many times it went to the mouth
    cuts: int = 0  # how many times it was cut while being said (it may then be said again, on "go on")
    out: bool = False  # handed to the mouth, and its utterance has not ended yet (each sentence is its own)


@dataclass
class Record:
    id: str
    session: str
    at: float = field(default_factory=time.time)
    text: str = ""  # the whole reply as the agent wrote it (so far, while it arrives)
    sentences: list[Sentence] = field(default_factory=list)
    screen: str = ""
    how: str = "fit"
    final: bool = False
    error: bool = False  # Pointe's own words about a failed turn: said in Pointe's voice, never the agent's
    silenced: bool = False  # a stop that could not be confirmed: its answer is shown, never read
    replays: int = 0
    _confirm: str = ""  # words the mouth reported said that do not complete a sentence yet

    def state(self) -> str:
        states = {s.state for s in self.sentences}
        if SPEAKING in states:
            return "speaking"
        if CUT in states:
            return "cut"
        if WAITING in states:
            return "waiting"
        return "heard" if HEARD in states else "shown"

    def view(self) -> dict:
        return {"id": self.id, "session": self.session, "at": self.at, "text": self.text, "final": self.final,
                "state": self.state(), "screen": self.screen, "how": self.how, "error": self.error,
                "silenced": self.silenced, "sentences": [{"text": s.text, "state": s.state} for s in self.sentences]}


class Ledger:
    """Every reply of a direct conversation, one record each, whoever wants to say it. The player takes sentences from
    here and only from here, so no two speakers can say the same reply."""

    KEEP = 60

    def __init__(self) -> None:
        self.records: dict[str, Record] = {}
        self.playing: str | None = None  # the record whose sentences the mouth holds now

    def get(self, reply_id: str) -> Record | None:
        return self.records.get(reply_id)

    def last(self, session: str) -> Record | None:
        return next((r for r in reversed(self.records.values()) if r.session == session and not r.error), None)

    def of(self, session: str, keep: int = 12) -> list[Record]:
        return [r for r in self.records.values() if r.session == session][-keep:]

    def sync(self, reply_id: str, session: str, text: str, parts: Parts, final: bool = True, error: bool = False) -> Record:
        """The reply as it stands now: a first look, more of a reply that is arriving, or its final text. The same id is
        the same record. Sentences that already went to the mouth stay as they were said, in their place; only the
        ones still waiting follow the new text (a correction never re-says a sentence, the screen shows the final)."""
        record = self.records.get(reply_id)
        if record is None:
            record = self.records[reply_id] = Record(reply_id, session, error=error)
            while len(self.records) > self.KEEP:
                del self.records[next(iter(self.records))]
        if record.final and not final:
            return record  # a late piece of a reply already whole
        started = [s for s in record.sentences if s.state != WAITING and s.state != SHOWN]
        tail = parts.spoken[len(started):]
        record.sentences = started + [Sentence(t, SHOWN if record.silenced else WAITING) for t in tail]
        record.text, record.screen, record.how, record.final = text, parts.screen, parts.how, final
        return record

    def take(self, reply_id: str) -> list[str]:
        """The sentences that wait, in order, handed to the mouth now. Each is handed over once."""
        record = self.records.get(reply_id)
        if record is None or record.silenced:
            return []
        out = []
        for s in record.sentences:
            if s.state == WAITING:
                s.state, s.said, s.out = SPEAKING, s.said + 1, True
                out.append(s.text)
        if out:
            self.playing = reply_id
        return out

    def mouth_said(self, text: str) -> None:
        """The mouth reports words it played (the only writer of "heard"): each sentence they complete is heard."""
        record = self.records.get(self.playing or "")
        said = _norm(text)
        if record is None or not said:
            return
        speaking = [s for s in record.sentences if s.state == SPEAKING]
        buffer = (record._confirm + " " + said).strip()
        if not speaking or not (_norm(speaking[0].text).startswith(buffer) or buffer.startswith(_norm(speaking[0].text))):
            return  # a line of Pointe's own, or words out of order: not this reply's
        for s in speaking:
            norm = _norm(s.text)
            if not buffer.startswith(norm):
                break
            s.state, buffer = HEARD, buffer[len(norm):].strip()
        record._confirm = buffer

    def mouth_stopped(self, interrupted: bool = False, heard_chars: int | None = None) -> Record | None:
        """The mouth went quiet. Not interrupted: one utterance ended, the first sentence still out: it was heard (each
        sentence goes to the mouth as its own utterance, and the call goes quiet after each). Interrupted: what it had
        not reported said is cut (`heard_chars`, for a mouth that reports no words: an estimate of how far it got)."""
        record = self.records.get(self.playing or "")
        if record is None:
            self.playing = None
            return None
        if not interrupted:
            ended = next((s for s in record.sentences if s.out), None)
            if ended is not None:
                ended.out = False
                if ended.state == SPEAKING:
                    ended.state = HEARD
            if not any(s.out for s in record.sentences):
                self.playing, record._confirm = None, ""
            return record
        self.playing = None
        speaking = [s for s in record.sentences if s.state == SPEAKING]
        if interrupted and heard_chars is not None and all(s.state != HEARD for s in record.sentences):
            at = 0
            for s in speaking:
                at += len(s.text) + 1
                s.state = HEARD if at <= heard_chars else CUT
                s.cuts += s.state == CUT
        else:
            for s in speaking:
                s.state, s.cuts = CUT, s.cuts + 1
        for s in record.sentences:
            s.out = False
        record._confirm = ""
        return record

    def cut(self, reply_id: str) -> None:
        """The owner spoke over it with words of their own: what was not heard stays on the screen, and is not said
        unless they ask ("go on")."""
        record = self.records.get(reply_id)
        if record is None:
            return
        for s in record.sentences:
            if s.state in (SPEAKING, WAITING):
                s.cuts += s.state == SPEAKING
                s.state = CUT
            s.out = False
        record._confirm = ""
        if self.playing == reply_id:
            self.playing = None

    def go_on(self, reply_id: str) -> list[str]:
        """"Go on", or a cough that cut it: the sentences not heard, from the first, handed to the mouth."""
        record = self.records.get(reply_id)
        if record is None or record.silenced:
            return []
        for s in record.sentences:
            if s.state == CUT:
                s.state = WAITING
        return self.take(reply_id)

    def again(self, reply_id: str) -> list[str]:
        """"Again": the one way a sentence is said twice. The said part of the reply, whole."""
        record = self.records.get(reply_id)
        if record is None or record.silenced:
            return []
        out = []
        for s in record.sentences:
            if s.state != SHOWN:
                s.state, s.said, s.out = SPEAKING, s.said + 1, True
                out.append(s.text)
        if out:
            record.replays += 1
            record._confirm = ""
            self.playing = reply_id
        return out

    def silence(self, reply_id: str) -> None:
        """A stop the agent's framework did not confirm: its answer is shown and never read."""
        record = self.records.get(reply_id)
        if record is None:
            return
        record.silenced = True
        for s in record.sentences:
            if s.state in (WAITING, CUT, SPEAKING):
                s.state = SHOWN
            s.out = False

    def unheard(self, session: str) -> Record | None:
        """The newest reply of this agent with something not yet heard."""
        return next((r for r in reversed(self.records.values()) if r.session == session and not r.silenced
                     and any(s.state in (WAITING, CUT) for s in r.sentences)), None)

    def said_twice(self) -> list[tuple[str, str]]:
        """(reply id, sentence) for every sentence that went to the mouth more often than the rules allow: once, once
        more for each time it was cut, and once per "again". Empty, by construction; the tests and the bench check it."""
        return [(r.id, s.text) for r in self.records.values() for s in r.sentences if s.said > 1 + s.cuts + r.replays]
