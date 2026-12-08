"""`tell`: "tell me when billing is done" (docs/features/handoffs.md). One arm on one session, and one
outcome for each end of its turn: finished, stopped with an error, or stuck. It sends nothing to any agent.

The rules, each in code with a test (tests/test_handoffs*.py):
- Only the user arms one. `arm` takes a proof of where the words came from: a live voice turn of the owner ("voice"),
  or a screen ("page", "mac", which pointe/api/handoffs.py checks). A request with only the daemon's token (`pointe
  when`, `curl`, an agent's shell) can only `propose`: nothing is armed until a screen confirms it with the proposal's
  one-time code. At most CLI_PER_HOUR proposals an hour. The screen is a speed bump against code running as the user,
  as for memory (SECURITY.md).
- The ends come from the follower's `turn_end` events (pointe/follow.py). Only `done_candidate` is "finished".
  `failed` is "stopped with an error". `partial` (work it started still runs) is "not done", said once; the arm stays.
  `interrupted` (the user stopped it) tells nothing; the arm stays. Stuck is read here from the session's state, by
  continuity's rule: a permission pending STUCK_PERMISSION_SECS, a prompt in its own terminal, or working
  with no record movement for STUCK_STILL_SECS. Said once; the arm stays.
- One shot: the arm's new state and its outcome are one write to handoffs.json, fsynced, before the outcome is handed
  out. The inbox entry, and the sink post made from it, come from that file; the sink remembers what it posted by the
  entry's key (sinks.py). So a restart or a crash loop tells an end once.
- Every word is Pointe's: a sentence of WORDS with the session's name, cleaned and quoted. A session named by its
  agent's own title (Claude Code's model writes it) goes by its folder. An event's own keys are never
  read for words: an end appended to a record by another process can move a time, never carry text.
- One armed handoff per source. An arm ends after EXPIRE_SECS.

The file is kept with a keyed hash, as memory.json is: an arm written into it by another process is not loaded. Code
running as the user can read the key; it is a speed bump, not a lock.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from loguru import logger

FILE = "handoffs.json"
KEY_FILE = "handoffs.key"
EXPIRE_SECS = 12 * 3600.0  # notify_when_idle's lifetime
PROPOSAL_SECS = 3600.0  # a proposal not confirmed within this is dropped
CLI_PER_HOUR = 6  # proposals from one client of the daemon's token in one hour (x-pointe-client)
ALL_PER_HOUR = 20  # from all of them: a client names itself, so this is the limit a program cannot step around
LEFT_SECS = 60.0  # a watched session missing this long has left: a rescan brings a session back sooner
STUCK_PERMISSION_SECS = 600.0  # since.py's rule
STUCK_STILL_SECS = 900.0
NAME_CHARS = 40
KEEP_OUTCOMES = 50
OUTCOME_SECS = 7 * 86400.0
KEEP_CLOSED = 50
HOWS = ("voice", "page", "mac")  # what proves an arm was the user's
# Each end: the keys of its spoken line (the first is the default) and of its title. An outcome keeps only its end, the
# line's key, a number and the name; the words are made from these each time they are read, never read from the file.
ENDS = {
    "done": (("done",), "title_done"),
    "failed": (("failed",), "title_failed"),
    "stuck": (("stuck_permission", "stuck_prompt", "stuck_still"), "title_stuck"),
    "not_done": (("not_done",), "title_not_done"),
    "asked": (("asked",), "title_asked"),
    "expired": (("expired",), "title_expired"),
    "unsure": (("unsure",), "title_unsure"),
    "left": (("left",), "title_left"),
    "canceled_outside": (("canceled_outside",), "title_canceled_outside"),
}

# Pointe's own words. {n} is the session's name, cleaned and quoted: its sidebar name on screens (Source.shown), the
# name it is spoken by in a spoken line (Source.said). {m} is a number.
WORDS = {
    "armed": "I will tell you when {n} finishes, stops with an error, or gets stuck. Keep the computer awake.",
    "armed_codex": "I will tell you when {n} finishes, stops with an error, or gets stuck. Keep the computer awake. "
                   "Watching a Codex session names Pointe as its client for hooks and plugins.",
    "already": "I am already watching {n}.",
    "canceled": "I stopped watching {n}.",
    "proposed": "A command line asked me to watch {n}. Confirm it on a Pointe screen.",
    "confirm_cli": "Asked. Confirm it on a Pointe screen: the page or the Mac app.",
    "too_many": "Six watch requests came from a command line in the last hour. Ask on a screen or by voice instead.",
    "not_armed": "I am not watching {n}.",
    "done": "{n} finished.",
    "failed": "{n} stopped with an error.",
    "stuck_permission": "{n} is stuck: it has waited for your approval for {m} minutes.",
    "stuck_prompt": "{n} is stuck: it waits at a prompt in its terminal.",
    "stuck_still": "{n} is stuck: it has not moved for {m} minutes.",
    "not_done": "{n} is not done: it ended its turn with work still running.",
    "asked": "{n} asked you something.",
    "expired": "I stopped watching {n} after 12 hours. I can't tell whether it finished.",
    "unsure": "I can't tell whether {n} finished: Pointe was not watching the whole time.",
    "left": "{n} left before it finished.",
    "canceled_outside": "A program on this Mac stopped your watch on {n}.",
    "set_aside": "Pointe set its list of watches aside: it was changed outside Pointe, so nothing in it is watched.",
    "proposed_voice": "I will watch {n} once you confirm it on a Pointe screen: with the voice lock off, I cannot tell "
                      "your voice from another.",
    "title_done": "{n} finished",
    "title_failed": "{n} stopped with an error",
    "title_stuck": "{n} is stuck",
    "title_not_done": "{n} is not done yet",
    "title_asked": "{n} asked you something",
    "title_expired": "Stopped watching {n}",
    "title_unsure": "Not sure whether {n} finished",
    "title_left": "{n} left",
    "title_canceled_outside": "Your watch on {n} was stopped",
    "title_set_aside": "Watches set aside",
    "voice_not_owner": "I only take that from your voice. Tap Tell me on its row instead.",
    "voice_over_speech": "I heard that while I was talking. Say it again when I am quiet.",
    "cancel_needs_owner": "I stop a watch only for your own voice. Nothing changed: tap Stop watching under Armed on "
                          "a Pointe screen instead.",
}
# An outcome's body on the page: the same as what is said, so a screen and a call agree word for word.
BODIES = {"sink": "Open Pointe to read it."}  # attention.BODIES["agent_reply"]: what a reported item's file keeps
KIND = "agent_reply"  # tell adds no attention kind: an outcome travels as this existing reported kind

# Never in a name. A control or line break becomes a space; a character that shows nothing or reorders what shows
# (zero-width, bidi, soft hyphen, combining grapheme joiner, Hangul fillers, the braille blank, Mongolian vowel
# separator, variation selectors, interlinear annotation marks, tag characters) is taken out, so a name can never read
# as one thing and be another.
_CONTROL = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029]")
_HIDDEN = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164"
                     "\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb\U000e0000-\U000e007f\U000e0100-\U000e01ef]")
_QUOTES = re.compile(r"[\"“”„‟«»]")


class Refused(ValueError):
    """A confirm the store does not take: the words say why."""


@dataclass
class Source:
    """A session as tell reads it: no live object crosses into this module (since.Seen's shape, and its stuck facts)."""
    id: str
    name: str
    folder: str = ""
    named_by: str = "folder"
    harness: str = "claude-code"
    permission_since: float | None = None
    blocked_on: str = ""
    busy: bool = False
    active_at: float = 0.0

    @property
    def shown(self) -> str:
        """Its name on every screen, in the inbox and in a notification: the sidebar's (its registered name), cleaned."""
        return shown_name(self.name)



def _folder(path: str) -> str:
    return shown_name(os.path.basename((path or "").rstrip("/")))


# A folder's name is Pointe's own name for a session only when it reads as a name: anything can be a folder's name, and
# whatever set it (an agent, a program with the daemon's token) could make it read as Pointe's words or as a yes.
_SENTENCE = re.compile(r"[.!?:;\u061f\u3002]")
_YES_NO = {"yes", "no", "yeah", "yep", "yup", "nope", "nah", "ok", "okay", "sure", "approve", "approved", "allow",
           "allowed", "deny", "denied", "confirm", "confirmed", "go", "כן", "לא", "בטח", "אשר", "מאשר"}


def looks_like_a_name(text: str) -> bool:
    """At most 3 words, no sentence punctuation (. ! ? : ;), no yes or no word."""
    words_ = [w for w in re.split(r"[\s_\-/]+", text or "") if w]
    return 0 < len(words_) <= 3 and not _SENTENCE.search(text) and not any(w.lower() in _YES_NO for w in words_)


def started(at: float | None, now: float) -> str:
    """When a session joined, on the local clock: "14:02", with the day when it was not today ("Dec 5 14:02")."""
    if not isinstance(at, (int, float)) or at <= 0:
        return ""
    t = time.localtime(at)
    clock = time.strftime("%H:%M", t)
    return clock if t[:3] == time.localtime(now)[:3] else f"{time.strftime('%b', t)} {t.tm_mday} {clock}"


def made_name(base: str, joined_at: float | None, clash: bool, now: float) -> str:
    """Pointe's own name for a session from Pointe's own facts (`base`: Handoffs.base, a name the owner set or a folder
    that reads as one; "" for none), quoted: '"shop"'; with `clash` (another session goes by it too, or it left),
    '"shop" (started 14:02)'; with no base, 'a session started 14:02'."""
    when = started(joined_at, now)
    if not base:
        return f"a session started {when}" if when else "a session"
    return f'"{base}" (started {when})' if clash and when else quote(base)


def source_of(session) -> Source:
    """A sessions.Session as tell reads it."""
    import harnesses

    return Source(id=session.id, name=session.name, folder=session.cwd or "", named_by=session.named_by,
                  harness=harnesses.of(session).name,
                  permission_since=session.permission_since if session.permission_id else None,
                  blocked_on=session.blocked_on or "", busy=bool(session.busy), active_at=session.active_at or 0.0)


def shown_name(name: str) -> str:
    """A name as Pointe's words carry it: no control, hidden, bidi or quote character; at most NAME_CHARS."""
    raw = _QUOTES.sub("'", _CONTROL.sub(" ", _HIDDEN.sub("", name or "")))
    return " ".join(raw.split())[:NAME_CHARS].strip()


def quote(shown: str) -> str:
    return f'"{shown}"' if shown else "a session"


def words(key: str, name: str = "", minutes: int = 0) -> str:
    """A line with a session's sidebar name: for the page."""
    return WORDS[key].format(n=quote(name), m=minutes)


def made_words(key: str, made: str, minutes: int = 0) -> str:
    """A line with Pointe's own name for a session (Handoffs.made, already quoted): to be said, or posted outside the
    page."""
    line = WORDS[key].format(n=made, m=minutes)
    return line[:1].upper() + line[1:]


_ORDER = ("first", "second", "third", "fourth", "fifth", "sixth")


# ---------- does a reply ask the user something ----------

_YN = re.compile(r"\((?:y\s*/\s*n|yes\s*/\s*no)\)", re.I)
_CLOSER = re.compile(r"^(?:let me know|thoughts|your call|please confirm|what do you think|which one)\W*$", re.I)
_CHOICE = re.compile(r"^\(?(?:\d{1,2}|[a-e])[.)]\s+\S")
_CHOOSE = re.compile(r"\b(?:choose|pick|which|prefer|options?|choices?)\b", re.I)


def asks_user(text: str) -> bool:
    """A reply ends by asking the user something: a last line that is a question; a (y/n); a closing "Let
    me know." after a question; or a numbered list of choices after a question or a "pick one:"."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return False
    if any(_YN.search(line) for line in lines[-3:]) or lines[-1].endswith(("?", "\u061f")):
        return True
    if _CLOSER.match(lines[-1]) and len(lines) > 1 and lines[-2].endswith(("?", "\u061f")):
        return True
    i = len(lines)
    while i > 0 and _CHOICE.match(lines[i - 1]):
        i -= 1
    lead = lines[i - 1] if i > 0 else ""
    return len(lines) - i >= 2 and (lead.endswith(("?", "\u061f")) or (lead.endswith(":") and bool(_CHOOSE.search(lead))))


def _line(key: str, name: str, said: str | None) -> str:
    return words(key, name) if said is None else made_words(key, said)


# ---------- by voice ----------
# Only an utterance that opens with it, and only the owner's live turn: the daemon calls these on the words it took as
# the user's turn, never on a session's reply, a relayed text or an agent's MCP ask. "Tell billing to ..." is a send.
_LEAD = r"^\W*(?:(?:hey|ok|okay|and|so|please|pointe)\b[\s,]*)*"
_END = (r"(?:is|'s|are|gets?|has)?\s*(?:done|finished|finishes|finish|through|over|ready|complete[sd]?|ends?|ended|"
        r"stops?|wraps?\s+up)\b")
_TELL = re.compile(_LEAD + r"(?:tell|let|ping|notify|alert|call)\s+me(?:\s+know)?\s+(?:when|once|as\s+soon\s+as)\s+"
                   r"(?P<who>.{1,60}?)\s*" + _END + r"\W*$", re.I)
_TELL_HE = re.compile(r"^\W*(?:תגיד|תגידי|תודיע|תודיעי|תעדכן|תעדכני)\s+לי\s+(?:כש|ברגע\s+ש)(?P<who>.{1,60}?)\s*"
                      r"(?:מסיים|מסיימת|יסיים|תסיים|גומר|גומרת|יגמור|תגמור|מוכן|מוכנה|נגמר|נגמרת)\W*$")
_CANCEL = re.compile(_LEAD + r"(?:(?:stop|quit)\s+watching|(?:don'?t|do\s+not)\s+tell\s+me\s+(?:when|about)|"
                     r"cancel\s+(?:the\s+)?(?:watch|alert|tell)\w*\s+(?:on|for|about))\s+(?P<who>.{1,60}?)"
                     r"(?:\s+" + _END + r")?\W*$", re.I)
_CANCEL_HE = re.compile(r"^\W*(?:תפסיק|תפסיקי)\s+לעקוב\s+אחרי\s+(?P<who>.{1,60}?)\W*$")
_IT = re.compile(r"^(?:it|that|this(?:\s+one)?|that\s+one|the\s+session|זה|הוא|היא)$", re.I)


def intent(text: str) -> tuple[str, str] | None:
    """("tell", the words naming the session) for "tell me when billing is done", ("cancel", ...) for "stop watching
    billing", else None."""
    said = (text or "").strip()
    for kind, rule in (("tell", _TELL), ("tell", _TELL_HE), ("cancel", _CANCEL), ("cancel", _CANCEL_HE)):
        if m := rule.match(said):
            return kind, m.group("who").strip()
    return None


def pick(who: str, sessions: list, named: Callable):
    """The one session `who` names (sessions.named_sessions). None when it names none, or more than one: the words then
    go on to the voice as ordinary speech ("let me know when dinner is ready")."""
    if _IT.match(who.strip()):
        return None
    found = named(who, sessions)
    return found[0] if len(found) == 1 else None


def voice_verdict(*, lock_on: bool, owner: bool, clean: bool, echo: bool) -> str:
    """What a spoken tell does. "arm": the words were clean (not begun over Pointe's speech or in its tail, the send
    gate's time window; a push-to-talk press counts as clean), not Pointe's own words heard back, and the voice lock is
    on and sure it is the owner. "propose": clean, but the voice lock is off, so a screen confirms. Else the WORDS key
    that says why not. In a direct conversation an agent's words are spoken aloud, so words heard over the mouth may be
    the agent's (REVIEW C4)."""
    if not clean or echo:
        return "voice_over_speech"
    if not lock_on:
        return "propose"
    return "arm" if owner else "voice_not_owner"


@dataclass
class Result:
    kind: str  # armed | already | proposed | refused | canceled
    say: str
    id: str = ""
    why: str = ""

    def to_dict(self) -> dict:
        return {"kind": self.kind, "say": self.say, "id": self.id, "why": self.why}


def stuck(src: Source, now: float) -> tuple[str, int] | None:
    """(the WORDS key, minutes) when the session is stuck by continuity's rule, else None."""
    if src.permission_since is not None and now - src.permission_since >= STUCK_PERMISSION_SECS:
        return "stuck_permission", int((now - src.permission_since) // 60)
    if src.blocked_on:
        return "stuck_prompt", 0
    if src.busy and src.active_at and now - src.active_at >= STUCK_STILL_SECS:
        return "stuck_still", int((now - src.active_at) // 60)
    return None


@dataclass
class Handoffs:
    folder: Path
    clock: Callable[[], float] = time.time
    handoffs: list[dict] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    outcomes: list[dict] = field(default_factory=list)
    asks: list[list] = field(default_factory=list)  # [client, at] per proposal that was taken: the limit survives a restart
    join_times: dict[str, float] = field(default_factory=dict)  # session id -> when it joined: Pointe's own fact
    owner_names: dict[str, str] = field(default_factory=dict)  # session id -> a name the owner gave it (owner_named)
    notice: bool = False  # the set-aside notice is up: kept on disk until the user dismisses it on a screen
    changed_outside: bool = False

    def __post_init__(self):
        self.folder = Path(self.folder)
        self.path = self.folder / FILE
        self._key = _key(self.folder / KEY_FILE)
        self._codes: dict[str, str] = {}  # proposal id -> its one-time code: in memory only, for a screen
        self._missing: dict[str, float] = {}  # arm id -> when its source was first not among the sessions
        self._seen_saved = 0.0  # when record movement Pointe saw was last written (tick)
        try:
            self._load()
        except Exception as e:  # a bad file never stops Pointe: it is set aside, and the inbox says so
            logger.warning(f"handoffs: {FILE} set aside ({type(e).__name__}): nothing armed")
            self.handoffs, self.proposals, self.outcomes, self.asks, self.join_times = [], [], [], [], {}
            self.owner_names = {}
            self.changed_outside = self.notice = True

    # ---------- when each session joined ----------

    def note_joined(self, session_id: str, at: float | None = None) -> None:
        """When a session joined, by id: the daemon calls this where it registers one (`at`), and each round for one it
        had not (the first time Pointe saw it). What tells two sessions of one name apart in Pointe's words."""
        if session_id and session_id not in self.join_times:
            self.join_times[session_id] = float(at if at is not None else self.clock())
            self._save()

    def joined(self, session_id: str) -> float:
        self.note_joined(session_id)
        return self.join_times.get(session_id, 0.0)

    def owner_named(self, session_id: str, name: str) -> None:
        """The owner named this session on a screen, or by a voice the voice lock was sure of: its name is then
        Pointe's own for it, as long as it keeps that name. A name set any other way (the daemon's token, an agent's
        title) never is."""
        if session_id and self.owner_names.get(session_id) != name:
            self.owner_names[session_id] = name
            self._save()

    def base(self, src: Source) -> str:
        """What Pointe's own name for a session is made from: the name the owner gave it, else its folder's when that
        reads as a name (looks_like_a_name), else nothing."""
        if src.name and self.owner_names.get(src.id) == src.name:
            return shown_name(src.name)
        folder = _folder(src.folder)
        return folder if looks_like_a_name(folder) else ""

    def made(self, src: Source, others: list[Source]) -> str:
        """Pointe's own name for a session, quoted: for what is said, posted outside the page, or sent to
        another agent. When another registered session goes by the same, it is told apart by when it joined, and two
        that joined in the same minute by their order: 'the earlier "shop" session'."""
        now = self.clock()
        mine = self.base(src)
        same = [o for o in others if o.id != src.id and self.base(o).lower() == mine.lower()]
        joined = self.joined(src.id)
        if not same:
            return made_name(mine, joined, False, now)
        when = started(joined, now)
        tied = [o for o in same if started(self.joined(o.id), now) == when]
        if not tied:
            return made_name(mine, joined, True, now)
        group = sorted([src, *tied], key=lambda o: (self.joined(o.id), o.id))
        rank = [o.id for o in group].index(src.id)
        order = ("earlier", "later")[rank] if len(group) == 2 else (_ORDER[rank] if rank < len(_ORDER) else f"no. {rank + 1}")
        return f'the {order} "{mine}" session' if mine else f"the {order} session started {when}"

    # ---------- arming ----------

    def armed(self) -> list[dict]:
        return [h for h in self.handoffs if h["state"] == "armed"]

    def watched(self) -> set[str]:
        """The sessions whose turn ends the follower must follow for tell (follow.Follower.want / drop)."""
        return {h["source"] for h in self.armed()}

    def _armed_for(self, source_id: str) -> dict | None:
        return next((h for h in self.armed() if h["source"] == source_id), None)

    def arm(self, src: Source, how: str, why_not: str | None = None, said: str | None = None) -> Result:
        """Arm a tell on `src`. `how` is the proof the user asked: "voice" (a live turn of the owner, taken in the
        daemon), "page" or "mac" (a screen, checked by the route). `why_not`: follow.followable's words when the
        session cannot be followed with no call."""
        if how not in HOWS:
            raise ValueError(f"an arm needs a proof it was the user ({', '.join(HOWS)}), not {how!r}")
        name = src.shown  # kept, and shown on the page; `said` (Source.made) is the name its line is said by, when said
        if why_not:
            return Result("refused", why_not, why="follow")
        if (found := self._armed_for(src.id)) is not None:
            return Result("already", _line("already", name, said), id=found["id"], why="already")
        now = self.clock()
        h = {"id": "h-" + secrets.token_hex(6), "mode": "tell", "target": "me", "source": src.id, "name": name,
             "harness": src.harness, "armed_at": now, "armed_how": how, "expires_at": now + EXPIRE_SECS,
             "state": "armed", "told": [], "closed_at": None, "gap": False, "last_active": 0.0,
             "base": self.base(src), "joined_at": float(self.joined(src.id))}
        self.handoffs.append(h)
        self.proposals = [p for p in self.proposals if p["source"] != src.id]
        self._save()
        logger.info(f"tell armed on {name} ({how})")
        return Result("armed", _line("armed_codex" if src.harness == "codex" else "armed", name, said), id=h["id"])

    def propose(self, src: Source, why_not: str | None = None, client: str = "token", by: str = "cli",
                said: str | None = None) -> Result:
        """A request that is not proof the user asked (the daemon's token alone; a voice with the voice lock off): a
        proposal, never an arm. The page shows it; a screen confirms it with its one-time code. At most CLI_PER_HOUR an
        hour from one `client`, ALL_PER_HOUR from all; an ask refused for another reason does not count."""
        now = self.clock()
        self._prune(now)
        if why_not:
            return Result("refused", why_not, why="follow")
        if (found := self._armed_for(src.id)) is not None:
            return Result("already", _line("already", src.shown, said), id=found["id"], why="already")
        client = str(client)[:40]
        if by != "voice":  # the owner's own voice never spends a program's budget
            if len([a for a in self.asks if a[0] == client]) >= CLI_PER_HOUR or len(self.asks) >= ALL_PER_HOUR:
                return Result("refused", WORDS["too_many"], why="rate")
            self.asks.append([client, now])
        same = next((p for p in self.proposals if p["source"] == src.id), None)
        if same is None:
            same = {"id": "p-" + secrets.token_hex(6), "source": src.id, "name": src.shown, "harness": src.harness,
                    "at": now, "by": by, "base": self.base(src), "joined_at": float(self.joined(src.id))}
            self.proposals.append(same)
            self._codes[same["id"]] = secrets.token_urlsafe(16)
        self._save()
        return Result("proposed", _line("proposed_voice" if by == "voice" else "proposed", src.shown, said), id=same["id"])

    def codes(self) -> dict[str, str]:
        """Each waiting proposal's one-time code: only for a screen, which shows the proposal beside it."""
        self._prune(self.clock())
        return {p["id"]: self._codes[p["id"]] for p in self.proposals if p["id"] in self._codes}

    def confirm(self, proposal_id: str, code: str, where: str, src: Source | None, why_not: str | None = None) -> Result:
        """A screen confirms a proposal: `code` must be the one `codes` gave for it. Then it is armed as from `where`."""
        self._prune(self.clock())
        p = next((p for p in self.proposals if p["id"] == proposal_id), None)
        want = self._codes.get(proposal_id, "")
        if p is None or not want or not isinstance(code, str) or not hmac.compare_digest(code.encode(), want.encode()):
            raise Refused("that is not a proposal waiting with that code")
        self.proposals.remove(p)
        self._codes.pop(proposal_id, None)
        if src is None:
            self._save()
            return Result("refused", words("not_armed", p["name"]), why="gone")
        return self.arm(src, where, why_not)

    def drop(self, proposal_id: str) -> bool:
        p = next((p for p in self.proposals if p["id"] == proposal_id), None)
        if p is None:
            return False
        self.proposals.remove(p)
        self._codes.pop(proposal_id, None)
        self._save()
        return True

    def cancel(self, which: str, screen: bool = True, said: str | None = None) -> Result:
        """By the arm's id or its source's id. Taking a watch away needs no proof, but one not taken on a screen (the
        daemon's token: `pointe handoffs cancel`, or any program running as the user) leaves an inbox item that says
        so: a watch never goes quietly."""
        h = next((h for h in self.armed() if which in (h["id"], h["source"])), None)
        if h is None:
            return Result("refused", words("not_armed", ""), why="gone")
        if not screen:
            self._outcome(h, "canceled_outside", "canceled_outside", self.clock())
        self._close(h, "canceled")
        self._save()
        return Result("canceled", _line("canceled", h["name"], said), id=h["id"])

    # ---------- ends ----------

    def end(self, event, asking: bool = False) -> list[dict]:
        """A follower's turn_end. Returns the outcomes it gave, already on disk. A replayed end tells nothing twice:
        done and failed close the arm, and not done is told once per arm. `asking`: the source's turn ended on a
        question or a request for the user (the daemon reads it from the session): told as one, and the arm stays."""
        if not isinstance(event, dict) or event.get("type") != "turn_end":
            return []
        kind = event.get("kind")
        h = self._armed_for(str(event.get("session_id") or ""))
        at = event.get("at")
        if h is None or kind not in ("done_candidate", "failed", "partial", "interrupted") \
                or not isinstance(at, (int, float)) or at < h["armed_at"]:
            return []
        out = []
        # follow's gate: "send" only on a done its harness reported itself; only that end lets a reply be sent on
        gate = "send" if kind == "done_candidate" and event.get("gate") == "send" else "tell_only"
        if kind == "done_candidate" and asking:
            out.append(self._outcome(h, "asked", "asked", float(at)))
        elif kind == "done_candidate":
            out.append(self._outcome(h, "done", "done", float(at), gate=gate))
            self._close(h, "done")
        elif kind == "failed":
            out.append(self._outcome(h, "failed", "failed", float(at)))
            self._close(h, "failed")
        elif kind == "partial" and "not_done" not in h["told"]:
            h["told"].append("not_done")
            out.append(self._outcome(h, "not_done", "not_done", float(at)))
        h["gap"] = False
        self._save()
        return out

    def tick(self, sources: list[Source], live_ids: set[str] | None = None) -> list[dict]:
        """Each round: an arm past its lifetime ends; a source that is stuck is told once; one that left is told so.
        After a restart (`gap`: Pointe was not watching the whole time), a source idle now with record movement since
        Pointe last saw it (`last_active`, kept on disk) may have finished or not, and Pointe says it cannot tell; one
        whose record is not read yet (no active_at) is judged once it is. `live_ids`: every session id now registered,
        when the caller knows them."""
        now = self.clock()
        by_id = {s.id: s for s in sources}
        out = []
        moved = False
        for h in self.armed():
            if now >= h["expires_at"]:
                out.append(self._outcome(h, "expired", "expired", now, sink=False))
                self._close(h, "expired")
                continue
            if live_ids is not None and h["source"] not in live_ids:
                first = self._missing.setdefault(h["id"], now)
                if now - first >= LEFT_SECS:
                    end = "unsure" if h.get("gap") else "left"
                    out.append(self._outcome(h, end, end, now))
                    self._close(h, end)
                continue
            self._missing.pop(h["id"], None)
            src = by_id.get(h["source"])
            if src is None:
                continue
            if h.get("gap"):
                if src.active_at <= 0:
                    continue  # its record is not read yet: busy and active_at say nothing so far
                h["gap"] = False
                if not src.busy and src.active_at > max(h["armed_at"], h["last_active"]):
                    out.append(self._outcome(h, "unsure", "unsure", now))
                    self._close(h, "unsure")
                    continue
            if src.active_at > h["last_active"]:
                h["last_active"], moved = src.active_at, True
            if "stuck" in h["told"] or (why := stuck(src, now)) is None:
                continue
            h["told"].append("stuck")
            out.append(self._outcome(h, "stuck", why[0], now, minutes=why[1]))
        if live_ids is not None:
            keep = live_ids | self.watched() | {p["source"] for p in self.proposals}
            if gone := [sid for sid in {*self.join_times, *self.owner_names} if sid not in keep]:
                for sid in gone:
                    self.join_times.pop(sid, None)
                    self.owner_names.pop(sid, None)
                self._save()
        if out or self._prune(now) or (moved and now - self._seen_saved >= 60.0):
            self._seen_saved = now
            self._save()
        return out

    def _close(self, h: dict, state: str) -> None:
        h["state"], h["closed_at"] = state, self.clock()
        self._missing.pop(h["id"], None)

    def _outcome(self, h: dict, end: str, say: str, at: float, minutes: int = 0, sink: bool = True,
                 gate: str = "tell_only") -> dict:
        o = {"id": secrets.token_hex(6), "handoff": h["id"], "source": h["source"], "name": h["name"], "end": end,
             "say": say, "minutes": int(minutes), "at": at, "sink": sink, "dismissed": False,
             "base": h["base"], "joined_at": h["joined_at"], "gate": gate}
        self.outcomes.append(o)
        return self._shown(o, made_name(shown_name(h["base"]), h["joined_at"], False, self.clock()))

    def _made(self, row: dict) -> str:
        return made_name(shown_name(row["base"]), row["joined_at"], True, self.clock())

    # ---------- what the screens read ----------

    def _shown(self, o: dict, made: str | None = None, left: bool = True) -> dict | None:
        """An outcome as it is shown: its words made now from its end, the key of its line and its name, cleaned again.
        Nothing a file holds is shown as it is. None for an end Pointe has no words for. `line` names the session as
        the sidebar does, for the page; `title`, `say` and `body` by Pointe's own name for it (`made`, Source.made, or
        else from what Pointe kept: its folder and when it joined), for a notification and a voice."""
        end = o.get("end")
        if end not in ENDS:
            return None
        says, title = ENDS[end]
        key = o.get("say") if o.get("say") in says else says[0]
        name = shown_name(str(o.get("name") or ""))
        if made is None:  # from what Pointe kept of it; a session that left is told with when it joined
            made = made_name(shown_name(str(o.get("base") or "")), o.get("joined_at"), left, self.clock())
        minutes = o.get("minutes") if isinstance(o.get("minutes"), int) and 0 <= o.get("minutes") < 100000 else 0
        say = made_words(key, made, minutes)
        return {**{k: o.get(k) for k in ("id", "handoff", "source", "end", "at", "sink")}, "name": name, "said": made,
                "gate": "send" if o.get("gate") == "send" and end == "done" else "tell_only",
                "line": words(key, name, minutes), "title": made_words(title, made), "say": say, "body": say}

    def entries(self, names: dict[str, str] | None = None, made: dict[str, str] | None = None) -> list[dict]:
        """The outcomes not dismissed, as `_attention` entries: each becomes one reported item (attention.sync), and a
        sink posts it once, by its key, while the user is away. An expiry is on the page only (`quiet`). `names`: each
        registered session's id and its name now. An entry's `session` is its source's registered name, by id, so its
        item is that session's and no other's; a source that left has none. `made`: each registered session's id and
        Pointe's own name for it (Source.made): the title, body and text a sink posts carry that, never an agent's
        title; the page's line (`tell.line`) carries the sidebar's name."""
        names, made = names or {}, made or {}
        out = []
        for o in self.outcomes:
            source = str(o.get("source"))
            shown = None if o.get("dismissed") else self._shown(o, made.get(source), left=source not in names)
            if shown is None:
                continue
            out.append({"id": f"tell:{o['id']}", "kind": KIND, "session": names.get(source, ""),
                        "session_id": source if source in names else "",  # attention.sync keys items by id
                        "title": shown["title"], "body": shown["body"], "text": shown["body"], "approvable": False,
                        "at": shown["at"], "tell": {"end": shown["end"], "handoff": shown["handoff"],
                                                    "source": shown["source"], "name": shown["name"],
                                                    "line": shown["line"], "gate": shown["gate"]},
                        **({} if o.get("sink") else {"quiet": True})})
        if self.notice:
            out.append({"id": "tell:set-aside", "kind": KIND, "session": "", "title": WORDS["title_set_aside"],
                        "body": WORDS["set_aside"], "text": WORDS["set_aside"], "approvable": False, "at": None,
                        "tell": {"end": "set_aside", "handoff": "", "source": "", "name": "", "line": WORDS["set_aside"]},
                        "quiet": True})
        return out

    def sendable(self, source_id: str) -> bool:
        """Its reply may be sent on (Send this to): the source's latest outcome not dismissed is a done whose end was
        certain (follow's gate "send"). A Claude Code turn ended by end_turn and a wait is told, never sent on."""
        latest = next((o for o in reversed(self.outcomes) if o.get("source") == source_id), None)  # dismissed or not:
        # a card sends the source's latest reply, so an older certain end never vouches for a newer one
        return latest is not None and not latest.get("dismissed") and latest.get("end") == "done" \
            and latest.get("gate") == "send"

    def dismiss(self, entry_id: str) -> bool:
        if not isinstance(entry_id, str) or not entry_id.startswith("tell:"):
            return False
        if entry_id == "tell:set-aside" and self.notice:
            self.notice = False
            self._save()
            return True
        o = next((o for o in self.outcomes if o["id"] == entry_id[5:] and not o["dismissed"]), None)
        if o is None:
            return False
        o["dismissed"] = True
        self._save()
        return True

    def since_armed(self) -> list[dict]:
        """For continuity (since.build's `armed`)."""
        return [{"session": h["name"], "since": h["armed_at"]} for h in self.armed()]

    def view(self) -> dict:
        self._prune(self.clock())
        shown = [self._shown(o) for o in self.outcomes if not o.get("dismissed")]
        # `name`: the sidebar's, for the page; `said`, `title` and `say`: Pointe's own, for a terminal
        return {"armed": [{**{k: h[k] for k in ("id", "source", "name", "harness", "armed_at", "armed_how", "expires_at")},
                           "said": self._made(h)} for h in self.armed()],
                "proposals": [{**{k: p[k] for k in ("id", "source", "name", "harness", "at", "by")}, "said": self._made(p)}
                              for p in self.proposals],
                "outcomes": [{k: o[k] for k in ("id", "handoff", "source", "name", "said", "line", "end", "gate", "title",
                                                "say", "at")}
                             for o in shown if o is not None],
                "changed_outside": self.changed_outside}

    # ---------- the file ----------

    def _prune(self, now: float) -> bool:
        before = (len(self.proposals), len(self.outcomes), len(self.handoffs), len(self.asks))
        for p in [p for p in self.proposals if now - p["at"] >= PROPOSAL_SECS]:
            self.proposals.remove(p)
            self._codes.pop(p["id"], None)
        self.outcomes = [o for o in self.outcomes if now - o["at"] < OUTCOME_SECS][-KEEP_OUTCOMES:]
        closed = [h for h in self.handoffs if h["state"] != "armed"]
        drop = {h["id"] for h in closed[:-KEEP_CLOSED]} if len(closed) > KEEP_CLOSED else set()
        self.handoffs = [h for h in self.handoffs if h["id"] not in drop]
        self.asks = [a for a in self.asks if now - a[1] < 3600.0]
        return before != (len(self.proposals), len(self.outcomes), len(self.handoffs), len(self.asks))

    def _data(self) -> dict:
        return {"version": 2, "handoffs": self.handoffs, "proposals": self.proposals, "outcomes": self.outcomes,
                "asks": self.asks, "joined": self.join_times, "owner_names": self.owner_names, "notice": self.notice}

    def _mac(self, data: dict) -> bytes:
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hmac.new(self._key, raw.encode(), hashlib.sha256).hexdigest().encode()

    def _save(self) -> None:
        """One write, whole or not at all, fsynced: the one-shot mark and its outcome go to disk together."""
        data = self._data()
        tmp = self.path.with_name(f".{FILE}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"data": data, "mac": self._mac(data).decode()}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        self.changed_outside = False

    def _load(self) -> None:
        """Only a file this install signed, of the shapes it writes. Anything else is set aside (the caller catches)."""
        try:
            raw = json.loads(self.path.read_text())
        except FileNotFoundError:
            return
        data = raw.get("data") if isinstance(raw, dict) else None
        mac = raw.get("mac") if isinstance(raw, dict) else None
        if not isinstance(data, dict) or not isinstance(mac, str) \
                or not hmac.compare_digest(mac.encode("utf-8", "replace"), self._mac(data)):
            raise ValueError("changed outside Pointe")
        handoffs = [_checked(h, _HANDOFF) for h in data.get("handoffs") or []]
        proposals = [_checked(p, _PROPOSAL) for p in data.get("proposals") or []]
        outcomes = [_checked(o, _OUTCOME) for o in data.get("outcomes") or []]
        asks = [[str(a[0]), float(a[1])] for a in data.get("asks") or []
                if isinstance(a, list) and len(a) == 2 and isinstance(a[1], (int, float))]
        joined, owned, notice = data.get("joined") or {}, data.get("owner_names") or {}, data.get("notice", False)
        if not isinstance(joined, dict) or any(not isinstance(v, _NUM) for v in joined.values()) \
                or not isinstance(owned, dict) or any(not isinstance(v, str) for v in owned.values()) \
                or not isinstance(notice, bool):
            raise ValueError("not a shape Pointe writes")
        for h in handoffs:
            h["gap"] = h["state"] == "armed"  # Pointe stopped after this was armed: it was not watching the whole time
        self.handoffs, self.proposals, self.outcomes, self.asks = handoffs, proposals, outcomes, asks
        self.join_times = {str(k): float(v) for k, v in joined.items()}
        self.owner_names, self.notice = {str(k): v for k, v in owned.items()}, notice
        for p in self.proposals:  # a code is never on disk: a screen asks for new ones after a restart
            self._codes[p["id"]] = secrets.token_urlsafe(16)


_NUM = (int, float)
_MADE = {"base": str, "joined_at": _NUM}  # what Pointe's own name for a session is made from
_HANDOFF = {"id": str, "source": str, "name": str, "harness": str, "armed_at": _NUM, "armed_how": str,
            "expires_at": _NUM, "state": str, "told": list, "last_active": _NUM, **_MADE}
_PROPOSAL = {"id": str, "source": str, "name": str, "harness": str, "at": _NUM, "by": str, **_MADE}
_OUTCOME = {"id": str, "handoff": str, "source": str, "name": str, "end": str, "at": _NUM, "dismissed": bool, "gate": str,
            **_MADE}


def _checked(row, shape: dict) -> dict:
    if not isinstance(row, dict) or any(not isinstance(row.get(k), t) for k, t in shape.items()):
        raise ValueError("not a shape Pointe writes")
    return row


def _key(path: Path) -> bytes:
    """The per-install key of the file's hash, 0600, made once, and again when it is not 32 bytes."""
    try:
        key = bytes.fromhex(path.read_text().strip())
        if len(key) == 32:
            return key
    except (OSError, ValueError):
        pass
    key = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key.hex())
    os.replace(tmp, path)
    return key
