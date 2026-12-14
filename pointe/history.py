"""A conversation's history by session, pure (no daemon, no HTTP): which sessions each turn was about, and the entries
GET /voice/history merges for the screens (pointe/api/history.py).

Every conversation turn carries `about`, the ids of the sessions it is about, set by code when it is recorded
(daemon._remember): a turn of the user's, the sessions it was sent to, else in One session the pinned one, else the
sessions its words name; Pointe's update, the sessions of what it reports; Pointe's answer, its question's. `several`
marks Pointe's one line made from updates of several sessions: a model wrote it, so it cannot be cut to one session,
and a focus shows it only when every session it is about is in it. A turn about nothing is shown in a focus only while
it is the newest exchange; that is the screens' rule on the live tail.

Three sources make the history: the turns kept in memory (`Turns`, the newest KEEP), the call records on disk for
earlier ones (callrecord.py), and each session's own record (sessions.history_entries): its finished replies and the
prompts typed in its terminal. They are merged by time. A call's file is read only for what is older than the oldest
turn in memory, so a turn is never listed twice. Every text is masked (readout.mask) and cut to SHOWN_CHARS; `entry`
gives one whole. Nothing is stored here that the call record and the session's record do not already hold.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

KEEP = 200  # turns kept in memory with their tags; the status shows the last 12
PAGE, MAX_PAGE = 30, 100
SHOWN_CHARS = 1500
FOLD_SECS = 120.0  # Pointe's report of a reply this soon after it is folded under the reply
CALL_FILE = re.compile(r"^[0-9T:Z-]+(?:-\d+)?\.jsonl$")


@dataclass
class Turn:
    id: int
    who: str  # user | assistant
    text: str
    at: float
    about: list[str] = field(default_factory=list)
    via: str = "voice"  # voice | typed | report
    several: bool = False
    meeting: bool = False  # a meeting's words: the record keeps none, so no history entry either
    answers: int | None = None  # the user turn this answers: its `about` is that turn's
    sent: bool = False  # a user turn that went to sessions: `about` is where it went


class Turns:
    """The conversation's newest turns with their tags, oldest first. It outlives a call, as the conversation does."""

    def __init__(self, keep: int = KEEP):
        self.keep = keep
        self._turns: dict[int, Turn] = {}

    def add(self, turn: Turn) -> None:
        self._turns.pop(turn.id, None)  # newest last, also for an id seen before
        self._turns[turn.id] = turn
        while len(self._turns) > self.keep:
            del self._turns[next(iter(self._turns))]

    def grow(self, turn_id: int, text: str, meeting: bool = False) -> None:
        """Pointe's words arrive a sentence at a time and join one turn (daemon._remember). A part that holds a meeting's
        words makes the whole turn a meeting's."""
        if (t := self._turns.get(turn_id)) is not None:
            t.text, t.meeting = text, t.meeting or meeting

    def sent(self, turn_id: int, ids: list[str]) -> None:
        """The user's turn went to these sessions: they are what it is about, whatever its words named."""
        t = self._turns.get(turn_id)
        if t is None or not ids:
            return
        t.about = list(dict.fromkeys([*(t.about if t.sent else []), *ids]))
        t.sent = True

    def get(self, turn_id: int) -> Turn | None:
        return self._turns.get(turn_id)

    def about(self, turn_id: int) -> list[str]:
        t = self._turns.get(turn_id)
        if t is None:
            return []
        if not t.about and t.answers is not None and (q := self._turns.get(t.answers)) is not None:
            return list(q.about)
        return list(t.about)

    def all(self) -> list[Turn]:
        return list(self._turns.values())


@dataclass
class Entry:
    key: str
    at: float
    who: str  # you | pointe | agent | terminal
    text: str
    about: list[str] = field(default_factory=list)  # session ids; one for an agent's or a terminal's entry
    via: str = "voice"  # voice | typed | report | relay | side_chat | terminal
    session: str = ""  # its name, for an agent's or a terminal's entry
    turn_id: int | None = None
    several: bool = False
    folded: list[dict] = field(default_factory=list)

    def view(self, mask, names: dict[str, str], whole: bool = False, labels: dict | None = None) -> dict:
        text = mask(self.text)
        cut = not whole and len(text) > SHOWN_CHARS
        sid = self.about[0] if self.who in ("agent", "terminal") and self.about else ""
        one = self.about[0] if len(self.about) == 1 else ""
        label = (labels or {}).get(one, "")
        return {"key": self.key, "at": self.at, "who": self.who, "session": self.session or names.get(sid, ""),
                "session_id": sid, "about": list(self.about), "via": self.via,
                "text": text[:SHOWN_CHARS].rstrip() + "…" if cut else text, "cut": cut, "turn_id": self.turn_id,
                **({"several": True} if self.several else {}),
                **({"session_id": one, "session_label": label} if label else {}),
                "folded": [{"who": f["who"], "text": mask(f["text"])[:SHOWN_CHARS], "turn_id": f.get("turn_id")}
                           for f in self.folded]}


def from_turns(turns: list[Turn], resolve) -> list[Entry]:
    """The turns kept in memory as entries; a meeting's leave none. `resolve`: a turn's id -> its `about`."""
    return [Entry(f"c:{t.id}:{int(t.at)}", t.at, "you" if t.who == "user" else "pointe", t.text.strip(), resolve(t.id),
                  "report" if t.via == "report" else ("typed" if t.via == "typed" else "voice"), turn_id=t.id,
                  several=t.several)
            for t in turns if not t.meeting and t.via != "side_chat" and t.text.strip()]


def from_call(path: Path, ids_of) -> list[Entry]:
    """One call's file as entries: the user's and Pointe's lines, a user line taking the sessions the send after it
    went to. A line from before tags ("about", "to_ids") is matched by name (`ids_of`: names -> ids). A meeting's
    lines hold no words and leave none; a damaged line is skipped."""
    out: list[Entry] = []
    last_user: Entry | None = None
    sent: set[str] = set()  # user lines a send went from: where it went is what they are about, as in memory
    answers: dict[str, Entry] = {}  # Pointe's line -> the user line it answers, for an answer with no tags of its own
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return []
    for n, raw in enumerate(lines):
        try:
            line = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if not isinstance(line, dict) or not isinstance(line.get("t"), (int, float)):  # a meeting's lines hold no text
            continue
        kind, text = line.get("kind"), line.get("text")
        about = [str(i) for i in line.get("about") or [] if isinstance(i, str)]
        if line.get("via") == "side_chat":
            continue  # a side chat's own words: in its store, under its Erase
        if kind in ("user", "pointe") and isinstance(text, str) and text.strip():
            entry = Entry(f"f:{path.name}:{n}", float(line["t"]), "you" if kind == "user" else "pointe", text, about,
                          "report" if line.get("via") == "report" else "voice", several=bool(line.get("several")))
            if kind == "pointe" and not about and last_user is not None and out and out[-1] is last_user:
                answers[entry.key] = last_user  # an answer is about its question, once the question's send is known
            out.append(entry)
            if kind == "user":
                last_user = entry
        elif kind == "send" and last_user is not None and line.get("words", True) and not line.get("meeting"):
            to = [str(i) for i in line.get("to_ids") or [] if isinstance(i, str)] or ids_of(line.get("to") or [])
            if to:
                last_user.about = list(dict.fromkeys([*(last_user.about if last_user.key in sent else []), *to]))
                sent.add(last_user.key)
    for e in out:
        if e.key in answers:
            e.about = list(answers[e.key].about)
    return out


def call_files(folder: Path) -> list[Path]:
    """The call files, newest first by name: the start time in UTC, then the -2, -3 of a second call in that second."""
    def order(p: Path) -> tuple[str, int]:
        stem, _, n = p.stem.partition("Z-")
        return (stem + "Z" if n else p.stem, int(n) if n.isdigit() else 1)
    try:
        return sorted((p for p in folder.iterdir() if CALL_FILE.match(p.name)), key=order, reverse=True)
    except OSError:
        return []


def matches(entry: Entry, ids: set[str]) -> bool:
    """In the history of these sessions: a turn about one of them, a line of several only when all are among them, a
    turn about nothing never (older than the live tail, it is not the newest exchange)."""
    if not ids:
        return True  # the conversation alone: a session's own entries are read only for the sessions asked
    if entry.several:
        return set(entry.about) <= ids
    return bool(set(entry.about) & ids)


def fold(entries: list[Entry]) -> list[Entry]:
    """Oldest first. Pointe's report of one session's reply, said soon after the reply and before the user spoke again,
    is folded under the reply: the agent's own words stay, shown once."""
    out: list[Entry] = []
    for e in entries:
        if e.who == "pointe" and e.via == "report" and len(e.about) == 1 and not e.several:
            reply = next((x for x in reversed(out) if x.who == "agent" and x.about == e.about), None)
            spoke = any(x.who == "you" for x in out[out.index(reply) + 1:]) if reply is not None else True
            if reply is not None and not spoke and 0 <= e.at - reply.at <= FOLD_SECS:
                reply.folded.append({"who": "pointe", "text": e.text, "turn_id": e.turn_id})
                continue
        out.append(e)
    return out


def cursor(entry: Entry) -> str:
    return f"{entry.at!r}|{entry.key}"  # the time exactly as kept: a rounded one lets its own entry pass again


def parse_cursor(text: str) -> tuple[float, str] | None:
    at, _, key = (text or "").partition("|")
    try:
        return float(at), key
    except ValueError:
        return None


def page(entries: list[Entry], before: tuple[float, str] | None, limit: int) -> tuple[list[Entry], str | None]:
    """The newest `limit` entries older than `before`, oldest first, and the cursor for the page before them (None
    when there is no older entry)."""
    order = sorted(entries, key=lambda e: (e.at, e.key))
    if before is not None:
        order = [e for e in order if (e.at, e.key) < before]
    shown = order[-limit:] if limit > 0 else []
    return shown, (cursor(shown[0]) if shown and len(order) > len(shown) else None)
