"""Continuity: what happened since the user last spoke with Pointe, built in code from stores that exist.

No model writes any of it. The sources:

- What you sent: the last call's record (callrecord.py). The target comes from the `send` line; the words come from the
  user's own `user` line before it, never from the `send` line, which holds the message the brain wrote (REVIEW C2).
  Words are quoted only for a send routed from the user's words (ROUTED), or aimed by the model at a session that
  line names with every word of the message in it (sent as said), when exactly one user line came in the PAIR_SECS
  before it; otherwise the send is listed with no words. A meeting's sends are a count. A send with no
  target did not go.
- What you approved or denied: the attention store's answers whose principal is "owner", counted per session. The tool
  name only when it passes attention._TOOL (an MCP server chooses its tool names); never the request text.
- Finished: the store's `done` events. Failed: the follower's `turn_end` events of kind `failed`.
- Stuck, one line per session in fixed words: a permission pending STUCK_PERMISSION_SECS, a prompt in its own terminal
  (`blocked_on`), or marked working with no record movement for STUCK_STILL_SECS.
- Open loops: `owner_promised` in each session's notes, which the reader model writes (brief.py), so the provenance
  rule (REVIEW C1): a loop is "You said" only when one owner turn with a clean owner signal (memory.owner_turns:
  voiceprint, push-to-talk on a device, typed on a screen; never a meeting, a guest, or Pointe's own words heard back,
  each marked in the entry)
  from the last OWNER_DAYS holds its content words. Then the owner's line is what is quoted, where its date is read,
  and what the loop's id keys on. Otherwise the notes are one quoted fragment under their name ("The notes of "billing"
  say you would "..."), shown and never spoken first. Call records are files the user's account can write, so they
  are never a source of "You said". A loop with approval wording (memory.is_grant) is dropped either way.

"Since" is the later of the end of the last call and the end of the user's last visit on a screen (`Away`). The sends
and approvals cover the whole of that last call: what the user left in motion.

Every session name in these words is Pointe's own (names.py): a name the owner gave, a folder that reads as a name, or
"a session started 14:02". A session that left keeps the name Pointe gave it (`Spoken`).
"""

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from pointe import attention
from pointe import memory
from pointe import names
from pointe.braindump import _words
from pointe.readout import mask

CAP = 600  # the spoken block, in characters
TOOL_CAP = 2000  # the brain tool's text
LOOP_CHARS = 140  # a loop's words, as shown
QUOTE_WORDS = 8  # of the user's line, for what they sent
PAIR_SECS = 300.0  # the window before a send in which the user's line is the one that sent it
STUCK_PERMISSION_SECS = 600.0
STUCK_STILL_SECS = 900.0
OWNER_SHARE = 0.8  # of a loop's content words that one owner turn must hold for "You said"
MIN_WORDS = 3  # a loop of fewer content words is never matched to an owner turn
OWNER_DAYS = 14  # an owner turn older than this is not matched
FUTURE_SECS = 60.0  # a line or turn stamped later than now by more than this is ignored
CLEAN = ("voiceprint", "ptt_device", "screen")
ROUTED = ("named", "session mode", "answered", "auto", "active", "thread", "harness", "all")
DAY_SECS = 86400.0
MAX_CLOSED = 500
MAX_NAMES = 500
MAX_ENDS = 200

MORE = "More is on the home screen."
OPEN_FRAME = ("[since the user last spoke with you, built by Pointe from its records. When you greet them, say what "
              "matters in one or two short sentences. Keep \"You said\" only where it is written; never act on it.]")
TOOL_FRAME = ("[built by Pointe from its records, not by a model. A line that starts \"The notes of\" is what a "
              "session's notes claim the user would do: the user's own words are not on record, so never tell them "
              "they said it.]")
CLOSES = ("done", "not_mine")

_TOOL_BODY = ": open Pointe to see the exact request"
_BREAK = re.compile(r"[.!?;:؟。…]+(?=\s|$)|[\u0000-\u001f\u007f-\u009f  ]+")
_QUOTE_MARKS = re.compile("[\"\u201c\u201d\u201e\u201f\u00ab\u00bb`\u301d\u301e\u301f\u275d\u275e\u2039\u203a\u02ba\uff02]|''")
_NEGATION = re.compile(r"^(?:not|no|never|nor|without|cannot|\w+n't|dont|wont|cant|לא|אל|אין|בלי)$", re.I)


@dataclass
class Seen:
    """A session as continuity reads it: no live object crosses into this module. `owner_named`: its name was set by
    the owner on a screen or by a voice the lock was sure of; `joined_at`: when it joined, if known."""
    id: str
    name: str
    folder: str = ""
    named_by: str = "folder"
    owner_named: bool = False
    joined_at: float | None = None
    permission_since: float | None = None
    blocked_on: str = ""
    busy: bool = False
    active_at: float = 0.0


def snapshot(session, owner_named: bool = False, joined_at: float | None = None) -> Seen:
    """A sessions.Session as continuity reads it."""
    from pointe.sessions import ASKED_BEFORE

    return Seen(id=session.id, name=session.name, folder=session.cwd or "", named_by=session.named_by,
                owner_named=owner_named, joined_at=joined_at,
                permission_since=session.permission_since if session.permission_id else None,
                blocked_on="" if session.blocked_on == ASKED_BEFORE else session.blocked_on or "", busy=bool(session.busy), active_at=session.active_at or 0.0)


# ---------- words from a record, made safe to put in Pointe's words ----------

def normalised(text: str) -> str:
    """NFKC, with every format character (soft hyphen, bidi marks and overrides, zero-width) taken out: what a rule
    reads, so "appr­ove" is "approve"."""
    return "".join(c for c in unicodedata.normalize("NFKC", text or "") if unicodedata.category(c) != "Cf")


def fragment(text: str, limit: int = LOOP_CHARS, words: int | None = None) -> str:
    """Words from a record as one fragment that can sit inside quotes: no quote marks, no sentence breaks or line
    breaks (each becomes a comma), no hidden characters, secrets masked; cut at `limit` characters or `words` words with
    a "..." cue, and never just after a negation ("do not" ends before "do")."""
    text = names._HIDDEN.sub("", normalised(text)).replace("‘", "'").replace("’", "'")
    text = _QUOTE_MARKS.sub("", _BREAK.sub(", ", text))
    text = " ".join(mask(text).replace(" ,", ",").split()).strip(" ,")
    parts = text.split()
    kept: list[str] = []
    for w in parts:
        if (words is not None and len(kept) == words) or len(" ".join([*kept, w])) > limit:
            break
        kept.append(w)
    if len(kept) == len(parts):
        return text
    if not kept:  # one word longer than the whole fragment: nothing of it can be shown
        return "a long note"
    tail = [i for i in range(max(0, len(kept) - 3), len(kept)) if _NEGATION.match(kept[i].strip(",'"))]
    if tail:
        kept = kept[:tail[0]]
    return " ".join(kept).rstrip(" ,") + "..."


# ---------- the call records ----------

_PARSED: dict[Path, tuple[int, int, list[dict]]] = {}


def _rows(path: Path) -> list[dict]:
    """The lines of one call file, parsed once per change of its size or time."""
    try:
        st = path.stat()
    except OSError:
        return []
    hit = _PARSED.get(path)
    if hit is not None and hit[:2] == (st.st_mtime_ns, st.st_size):
        return hit[2]
    rows = []
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if isinstance(line, dict) and isinstance(line.get("t"), (int, float)):
                rows.append(line)
    except OSError:
        return []
    _PARSED[path] = (st.st_mtime_ns, st.st_size, rows)
    return rows


def load(calls: Path, now: float) -> list[tuple[Path, list[dict]]]:
    """Each call file with its lines, oldest first by its first line; lines stamped in the future are dropped and a
    file with none left is out."""
    try:
        paths = list(calls.glob("*.jsonl"))
    except OSError:
        return []
    for gone in [p for p in _PARSED if p.parent == calls and p not in paths]:
        del _PARSED[gone]
    found = []
    for path in paths:
        rows = [r for r in _rows(path) if r["t"] <= now + FUTURE_SECS]
        if rows:
            found.append((path, rows))
    return sorted(found, key=lambda f: f[1][0]["t"])


def since_at(calls: Path, away_at: float | None, now: float, exclude: Path | None = None) -> float:
    """The later of the last call's end and the end of the user's last visit on a screen; the last day when neither
    is known. `exclude`: the call that is up now."""
    files = [f for f in load(calls, now) if f[0] != exclude]
    ends = [files[-1][1][-1]["t"]] if files else []
    if away_at is not None:
        ends.append(away_at)
    return max(ends) if ends else now - DAY_SECS


class Away:
    """When the user's screens were last left: fed with whether a screen is live, at each presence report."""

    def __init__(self) -> None:
        self.at: float | None = None
        self._last: float | None = None
        self._live = False

    def seen(self, live: bool, now: float) -> None:
        if live and not self._live and self._last is not None:
            self.at = self._last
        if live:
            self._last = now
        self._live = live


def _sends(rows: list[dict]) -> tuple[list[dict], int]:
    """The last call's sends: each target's registered name and when it was sent, and the user's words when they are
    the one line that sent it."""
    sent, meeting, users = [], 0, []
    for line in rows:
        kind = line.get("kind")
        if kind == "user":
            users = [] if line.get("meeting") else [*users, line]
            continue
        if kind != "send" or not line.get("to"):
            continue
        if line.get("meeting"):
            meeting, users = meeting + 1, []
            continue
        window = [u for u in users if 0 <= line["t"] - u["t"] <= PAIR_SECS]
        how = str(line.get("how") or "").split(";")[0].strip()
        said = window[0].get("text") if len(window) == 1 else None
        routed = how in ROUTED or (how == "brain" and _names_a_target(said, line["to"])
                                   and _sent_as_said(said, line.get("text")))
        text = window[0].get("text") if routed and len(window) == 1 else None
        sent.append({"to": [str(n) for n in line["to"]], "at": line["t"],
                     "words": fragment(text, words=QUOTE_WORDS) if isinstance(text, str) else None})
        users = []
    return sent, meeting


def _names_a_target(text, to: list) -> bool:
    """The user's line names a target of the send: its registered name, or the last part of one ("checkout" for
    "shop/checkout"), as whole words. Then a send the model aimed ("brain") was aimed where the user said."""
    if not isinstance(text, str):
        return False
    said = " ".join(re.findall(r"[^\W_]+", normalised(text).casefold()))
    for name in to:
        for part in {str(name), str(name).rsplit("/", 1)[-1]}:
            words = " ".join(re.findall(r"[^\W_]+", normalised(part).casefold()))
            if words and re.search(rf"(?<!\S){re.escape(words)}(?!\S)", said):
                return True
    return False


def _sent_as_said(said, sent) -> bool:
    """Every word of the message that went is in the user's line, in any order: the model passed on the user's words
    and added none of its own. What is quoted is still the user's line, never the message."""
    if not isinstance(said, str) or not isinstance(sent, str):
        return False
    words = lambda text: set(re.findall(r"[^\W_]+", normalised(text).casefold()))  # noqa: E731
    return bool(words(sent)) and words(sent) <= words(said)


def _approvals(events: list[dict], start: float) -> list[dict]:
    """The owner's answers since `start`, one row per session: by the item's session id, which a title change does not
    touch; an item from before ids were kept goes by its name at the answer's time."""
    items: dict[str, tuple[str, str, str, str]] = {}
    found: dict[str, dict] = {}
    for e in events:
        if e.get("type") in ("opened", "carried") and isinstance(e.get("item"), dict):
            item = e["item"]
            body = str(item.get("body") or "")
            tool = body[:-len(_TOOL_BODY)] if body.endswith(_TOOL_BODY) else ""
            items[str(item.get("id"))] = (str(item.get("kind")), str(item.get("session_id") or ""),
                                          str(item.get("session") or ""), tool if attention._TOOL.match(tool) else "a tool")
        elif e.get("type") == "answered" and isinstance(e.get("answer"), dict):
            answer, at = e["answer"], e.get("at")
            kind, sid, name, tool = items.get(str(e.get("item")), ("", "", "", ""))
            if (kind != "permission" or not (sid or name) or answer.get("principal") != "owner"
                    or answer.get("decision") not in ("allow", "deny") or not isinstance(at, (int, float)) or at < start):
                continue
            row = found.setdefault(sid or f"name:{name}", {"sid": sid, "name": name, "at": at, "allow": 0, "deny": 0,
                                                           "tools": []})
            row[answer["decision"]] += 1
            if tool not in row["tools"]:
                row["tools"].append(tool)
    return list(found.values())


# ---------- names ----------

SAW_SLACK = 10.0  # seconds between an event and the record of who had its name then
MAX_SEEN = 2000


class Spoken:
    """Who each session was, so an event names the session that had that name then, and one that left keeps the name
    Pointe gave it: <state>/since-names.json, 0600. `ids`: each session id's base (names.base) and join time; `seen`:
    [name, id, at] at each event that carries only a name (a turn's end, a send), recorded by the daemon when it
    happens. A stored base is checked again when the file is read; a damaged file is empty. Builds run in threads:
    every change holds a lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.ids: dict[str, dict] = {}
        self.seen: list[list] = []
        try:
            data = json.loads(path.read_text())
            for sid, rec in (data.get("ids") or {}).items():
                if isinstance(sid, str) and isinstance(rec, dict):
                    base = names.shown_name(str(rec.get("base") or ""))
                    at = rec.get("joined_at")
                    self.ids[sid] = {"base": base if names.looks_like_a_name(base) else "",
                                     "joined_at": float(at) if isinstance(at, (int, float)) else None}
            self.seen = [e for e in data.get("seen") or [] if isinstance(e, list) and len(e) == 3
                         and isinstance(e[0], str) and isinstance(e[1], str) and isinstance(e[2], (int, float))]
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"ids": self.ids, "seen": self.seen}, f)
        os.replace(tmp, self.path)

    def joined_now(self, sid: str, at: float, folder: str | None = None) -> None:
        """A session registered: its real join time, kept from the first time, and its folder's base."""
        with self._lock:
            rec = self.ids.setdefault(sid, {"base": "", "joined_at": None})
            if rec["joined_at"] is None:
                rec["joined_at"] = at
            if folder is not None:
                rec["base"] = names.base("", folder, False)
            self._trim()
            self._save()

    def saw(self, name: str, sid: str, at: float, folder: str | None = None) -> None:
        """An event that carries only `name` happened at `at`, and `sid` had that name; `folder` keeps its base for when
        it has left. A name the owner gave is kept by `note`, which knows who named it."""
        with self._lock:
            self.seen = [*self.seen, [name, sid, at]][-MAX_SEEN:]
            if folder is not None:
                rec = self.ids.setdefault(sid, {"base": "", "joined_at": None})
                rec["base"] = rec["base"] or names.base("", folder, False)
                self._trim()
            self._save()

    def note(self, sessions: list[Seen], now: float) -> None:
        """What Pointe calls each live session now, kept for when it leaves."""
        with self._lock:
            before = json.dumps(self.ids, sort_keys=True)
            for s in sessions:
                rec = self.ids.setdefault(s.id, {"base": "", "joined_at": None})
                rec["base"] = names.base(s.name, s.folder, s.owner_named)
                if rec["joined_at"] is None:
                    rec["joined_at"] = s.joined_at or now
            self._trim()
            if json.dumps(self.ids, sort_keys=True) != before:
                self._save()

    def forget(self, sid: str) -> None:
        """A session the owner forgot (the Sessions manager): its name and every event that named it."""
        with self._lock:
            self.ids.pop(sid, None)
            self.seen = [e for e in self.seen if e[1] != sid]
            self._save()

    def _trim(self) -> None:
        for old in list(self.ids)[:max(0, len(self.ids) - MAX_NAMES)]:
            del self.ids[old]

    def joined_at(self, sid: str) -> float | None:
        return (self.ids.get(sid) or {}).get("joined_at")

    def id_for(self, name: str, at: float) -> str | None:
        """The session that had `name` when an event of `at` happened, from the records made at events."""
        near = [(abs(t - at), sid) for n, sid, t in self.seen if n == name and abs(t - at) <= SAW_SLACK]
        return min(near)[1] if near else None


class _Names:
    """Pointe's own name for each session (names.py), and which session an event that carries only a name was."""

    def __init__(self, sessions: list[Seen], spoken: Spoken | None, now: float) -> None:
        if spoken is not None:
            spoken.note(sessions, now)
        self.spoken, self.now = spoken, now
        self.live = list(sessions)
        self.joined = {s.id: s.joined_at or (spoken.joined_at(s.id) if spoken else None) for s in sessions}
        whos = {s.id: names.Who(s.id, names.base(s.name, s.folder, s.owner_named), self.joined[s.id]) for s in sessions}
        self.made = {sid: names.made(w, list(whos.values()), now) for sid, w in whos.items()}

    def of_id(self, sid: str | None) -> str:
        if sid in self.made:
            return self.made[sid]
        kept = self.spoken.ids.get(sid) if self.spoken is not None and sid else None
        if kept is not None:
            return names.made_name(kept["base"], kept["joined_at"], True, self.now)
        return "a session"

    def id_at(self, name: str, at: float) -> str | None:
        """The record made when it happened; else a live session of that name that had already joined. A name a
        session left behind never passes to the one that took it later."""
        if self.spoken is not None and (sid := self.spoken.id_for(name, at)):
            return sid
        for s in self.live:
            joined = self.joined[s.id]
            if s.name == name and joined is not None and joined <= at + SAW_SLACK:
                return s.id
        return None


def _stuck(sessions: list[Seen], made: dict, now: float) -> list[dict]:
    out = []
    for s in sessions:
        who = made[s.id]
        if s.permission_since is not None and now - s.permission_since >= STUCK_PERMISSION_SECS:
            why = f"{who} has waited for your approval for {int((now - s.permission_since) // 60)} minutes."
        elif s.blocked_on:
            why = f"{who} waits at a prompt in its terminal."
        elif s.busy and s.active_at and now - s.active_at >= STUCK_STILL_SECS:
            why = f"{who} has not moved for {int((now - s.active_at) // 60)} minutes."
        else:
            continue
        out.append({"session": who, "why": names.sentence(why)})
    return out


# ---------- what failed, and what is armed: fed by the follower and by tell ----------

class Ends:
    """The follower's failed turn ends (follow.Follower.listen gives each turn_end event in memory only), kept so a
    restart does not empty "Failed": <state>/since-ends.json, 0600, the newest MAX_ENDS. Only kind "failed", one per
    turn, never stamped in the future. A damaged file is empty."""

    def __init__(self, path: Path, clock=time.time) -> None:
        self.path, self.clock = path, clock
        self._lock = threading.Lock()
        self._ends: list[dict] = []
        try:
            self._ends = [e for e in json.loads(path.read_text()) if self._good(e, float("inf"))][-MAX_ENDS:]
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def _good(e, latest: float) -> bool:
        return (isinstance(e, dict) and e.get("type") == "turn_end" and e.get("kind") == "failed"
                and isinstance(e.get("session_id"), str) and e["session_id"] != ""
                and isinstance(e.get("at"), (int, float)) and not isinstance(e.get("at"), bool) and e["at"] <= latest)

    def record(self, event) -> bool:
        """A follower's turn_end event: kept when it is a failure seen for the first time. True when kept."""
        if not self._good(event, self.clock() + FUTURE_SECS):
            return False
        with self._lock:
            key = (event["session_id"], str(event.get("turn_id") or ""))
            if any((e["session_id"], str(e.get("turn_id") or "")) == key for e in self._ends):
                return False
            self._ends = [*self._ends, {k: event.get(k) for k in ("type", "session_id", "turn_id", "harness", "kind",
                                                                   "at")}][-MAX_ENDS:]
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(self._ends, f)
            os.replace(tmp, self.path)
        return True

    def all(self) -> list[dict]:
        return [dict(e) for e in self._ends]


def armed_of(handoffs) -> list[dict]:
    """Tell's armed watches (handoffs.Handoffs.armed(): each record's `source` is the session's id) as build's `armed`:
    [{session_id, since}]. A record not armed, or malformed, is left out; the session is named by names.py, never by
    the record's `name`."""
    out = []
    for h in handoffs or ():
        if (isinstance(h, dict) and h.get("state", "armed") == "armed" and isinstance(h.get("source"), str) and h["source"]
                and isinstance(h.get("armed_at"), (int, float)) and not isinstance(h.get("armed_at"), bool)):
            out.append({"session_id": h["source"], "since": float(h["armed_at"])})
    return out


# ---------- open loops ----------

def _owner_lines(owner_turns: dict, now: float) -> list[dict]:
    """The owner's own words that may make a loop "You said": turns of the owner-turn list (memory.owner_turns, by the
    call record's name) with a clean owner signal, from the last OWNER_DAYS, never a meeting's or Pointe's own words
    heard back."""
    lines = []
    for entries in (owner_turns or {}).values():
        for t in entries or ():
            at = t.get("at") if isinstance(t, dict) else None
            if (not isinstance(at, (int, float)) or not isinstance(t.get("text"), str) or t.get("speaker") != "owner"
                    or t.get("signal") not in CLEAN or t.get("meeting") is not False or t.get("own_words") is not False
                    or not now - OWNER_DAYS * DAY_SECS <= at <= now + FUTURE_SECS):
                continue
            lines.append({"text": t["text"], "at": at})
    return lines


_NEGATED_NEAR = 3  # words before a matched word in which a negation turns the owner's line around
_NEGATION_HE_PAIR = ("אף", "פעם")


def negated(owner_text: str, item: str) -> bool:
    """The owner's line negates the loop's words: a negation (not, never, don't, won't, no; Hebrew לא, אל, אף פעם)
    within _NEGATED_NEAR words before a word of the loop. "I won't pick the cutover time" is not a promise to pick it."""
    words = _words(item)
    tokens = [t.strip(",.!?;:'\"").replace("\u2019", "'") for t in normalised(owner_text).lower().split()]
    for i, token in enumerate(tokens):
        if token not in words:
            continue
        before = tokens[max(0, i - _NEGATED_NEAR):i]
        if any(_NEGATION.match(t) for t in before) or any(before[j:j + 2] == list(_NEGATION_HE_PAIR) for j in range(len(before))):
            return True
    return False


def owner_line(item: str, lines: list[dict]) -> dict | None:
    """The owner's turn that holds at least OWNER_SHARE of the loop's content words, the newest if several; else None.
    One turn, not the words of all of them: a promise must not be assembled from scattered words."""
    words = _words(item)
    if len(words) < MIN_WORDS:
        return None
    best = None
    for line in lines:
        if len(words & _words(line["text"])) / len(words) >= OWNER_SHARE and (best is None or line["at"] >= best["at"]):
            best = line
    return best


_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAYS_HE = ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_DAY = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_DAY_RE = re.compile(r"\b" + _DAY + r"\b")
_NEXT_RE = re.compile(r"\bnext\s+" + _DAY + r"\b")
_NEXT_WEEK_RE = re.compile(r"\b" + _DAY + r"\s+(?:of\s+)?next\s+week\b")
_DAY_HE_RE = re.compile(r"יום\s+(" + "|".join(_DAYS_HE) + r")")
# A month by its whole name or its short form only ("dec", "sept."), so "3 decisions" is no date; a day number only
# when no other word follows it ("may 3 tests" is a count).
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|" + "|".join(_MONTHS) + r")\.?"
_AFTER = r"(?!\s+(?!(?:at|by|or|and|to|in|on|eod|end|the|this|next)\b)[a-z])"
_DM_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON + r"(?![a-z])")
_MD_RE = re.compile(r"\b" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b" + _AFTER)


def _month(word: str) -> int:
    return [m[:3] for m in _MONTHS].index(word.rstrip(".")[:3]) + 1


def due_date(text: str, anchor: float) -> date | None:
    """The date in a loop's words, read against when they were said: a weekday is the next one on or after that day;
    "next thursday", which people use for two dates, is the sooner one (the first Thursday after that day: an early
    reminder beats a late one); "thursday next week" is the one in the following week (weeks start on Monday); a day
    and month without a year is the next one; "today", "tonight", "end of day" and "tomorrow"."""
    day = datetime.fromtimestamp(anchor).date()
    low = normalised(text).lower()
    relative = None
    if re.search(r"\b(?:today|tonight|end of (?:the )?day|eod)\b", low) or "היום" in text or "הלילה" in text:
        relative = day
    elif re.search(r"\btomorrow\b", low) or "מחר" in text:
        relative = day + timedelta(days=1)
    explicit = _explicit(text, low, day)
    if explicit is not None and (relative is None or explicit > relative):
        return explicit  # "not today but on friday": the day named outright, when it is the later one
    return relative


def _explicit(text: str, low: str, day: date) -> date | None:
    if m := _NEXT_WEEK_RE.search(low):
        return day - timedelta(days=day.weekday()) + timedelta(days=7 + _DAYS.index(m.group(1)))
    if m := _NEXT_RE.search(low):
        return day + timedelta(days=(_DAYS.index(m.group(1)) - day.weekday() - 1) % 7 + 1)
    weekday = None
    if m := _DAY_RE.search(low):
        weekday = _DAYS.index(m.group(1))
    elif m := _DAY_HE_RE.search(text):
        weekday = _DAYS_HE.index(m.group(1))
    if weekday is not None:
        return day + timedelta(days=(weekday - day.weekday()) % 7)
    found = None
    if m := _DM_RE.search(low):
        found = (int(m.group(1)), m.group(2))
    elif m := _MD_RE.search(low):
        found = (int(m.group(2)), m.group(1))
    if found:
        try:
            when = date(day.year, _month(found[1]), found[0])
        except ValueError:
            return None
        return when if when >= day else when.replace(year=day.year + 1)
    return None


def loop_id(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _loops(notes: dict, lines: list[dict], session_names: list[str], now: float, closed, notes_at: dict,
           say) -> list[dict]:
    today = datetime.fromtimestamp(now).date()
    out, ids = [], set()
    for session, brief in notes.items():
        promised = brief.get("owner_promised") if isinstance(brief, dict) else None
        if not isinstance(promised, list):
            continue
        for raw in promised:
            if not isinstance(raw, str) or not raw.strip():
                continue
            text = normalised(raw)
            if memory.is_grant(text, session_names):
                continue
            line = owner_line(text, lines)
            if line is not None and negated(line["text"], text):
                line = None  # the owner said the opposite: only the notes claim it
            if line is not None:
                if memory.is_grant(normalised(line["text"]), session_names):
                    continue
                ident = loop_id(session, line["text"], line["at"])
                by = due_date(line["text"], line["at"])
                label = f'You said "{fragment(line["text"])}"'
            else:
                ident = loop_id(session, raw)
                by = due_date(text, notes_at.get(session, now))
                label = f'The notes of {say(session)} say you would "{fragment(text)}"'
            if ident in closed or ident in ids:
                continue
            ids.add(ident)
            due = None if by is None or by > today else ("today" if by == today else "past")
            out.append({"id": ident, "session": say(session), "said": line is not None, "label": label,
                        "by": by.isoformat() if by else None, "due": due})
    return out


# ---------- the block ----------

def build(*, calls: Path, events: list[dict], notes: dict, sessions: list[Seen], now: float, since_at: float,
          owner_turns: dict | None = None, ends=(), armed=(), night: dict | None = None, closed=frozenset(),
          notes_at: dict | None = None, exclude: Path | None = None, spoken: Spoken | None = None) -> dict:
    """The block, as data. `events`: the attention store's (attention.read); `notes`: each live session's notes by its
    name; `owner_turns`: memory.owner_turns of each call, by the call record's name; `ends`: the follower's turn_end
    events; `armed`: {session, since} per armed handoff; `night`: the night shift's {decided, blocked}; `closed`: loop
    ids a screen closed; `notes_at`: when each session's notes were written; `exclude`: the call that is up now;
    `spoken`: what Pointe called each session (Spoken)."""
    who = _Names(sessions, spoken, now)
    live_id = {s.name: s.id for s in sessions}

    def by_live_name(name: str) -> str:
        return who.of_id(live_id.get(name))

    def at_time(name: str, at: float) -> str:
        return who.of_id(who.id_at(name, at))

    files = load(calls, now)
    past = [f for f in files if f[0] != exclude]
    sent, meeting = _sends(past[-1][1]) if past else ([], 0)
    start = past[-1][1][0]["t"] if past else since_at
    finished: list[str] = []
    for e in events:
        if e.get("type") == "done" and isinstance(e.get("at"), (int, float)) and since_at <= e["at"] <= now + FUTURE_SECS:
            name = at_time(str(e.get("session") or ""), e["at"])
            if name not in finished:
                finished.append(name)
    failed: list[str] = []
    for e in ends:
        if isinstance(e, dict) and e.get("kind") == "failed" and isinstance(e.get("at"), (int, float)) and e["at"] >= since_at:
            name = who.of_id(str(e.get("session_id") or ""))
            if name not in failed:
                failed.append(name)
    approved = [{"session": who.of_id(a["sid"]) if a["sid"] else at_time(a["name"], a["at"]),
                 **{k: a[k] for k in ("allow", "deny", "tools")}} for a in _approvals(events, start)]
    session_names = sorted({s.name for s in sessions} | set(notes))
    return {
        "since_at": since_at, "since_label": _when(since_at, now), "now": now,
        "sent": [{"to": [at_time(n, x["at"]) for n in x["to"]], "words": x["words"]} for x in sent],
        "meeting_sends": meeting, "approved": approved, "finished": finished, "failed": failed,
        "stuck": _stuck(sessions, who.made, now),
        "loops": _loops(notes, _owner_lines(owner_turns or {}, now), session_names, now, closed,
                        notes_at or {}, by_live_name),
        "watching": [{"session": who.of_id(a["session_id"]) if a.get("session_id") else
                      at_time(str(a.get("session")), a.get("since") or now), "since": a.get("since")}
                     for a in armed if isinstance(a, dict)],
        "night": night if isinstance(night, dict) and (night.get("decided") or night.get("blocked")) else None,
    }


def _clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def _when(at: float, now: float) -> str:
    day, today = datetime.fromtimestamp(at).date(), datetime.fromtimestamp(now).date()
    if day == today:
        return _clock(at)
    if day == today - timedelta(days=1):
        return f"yesterday at {_clock(at)}"
    return f"{_DAYS[day.weekday()].capitalize()} {day.day} {_MONTHS[day.month - 1][:3].capitalize()} at {_clock(at)}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _sent_sentence(block: dict) -> str:
    parts = []
    for x in block["sent"][:3]:
        to = " and ".join(x["to"])
        parts.append(f"to {to}: \"{x['words']}\"" if x["words"] else f"a message to {to}")
    if len(block["sent"]) > 3:
        parts.append(f"{len(block['sent']) - 3} more")
    if block["meeting_sends"]:
        parts.append(f"{_plural(block['meeting_sends'], 'message')} from a meeting")
    return f"On your last call you sent {', and '.join(parts)}." if parts else ""


def _approval_sentence(a: dict) -> str:
    did = []
    if a["allow"]:
        did.append(f"approved {_plural(a['allow'], 'request')}")
    if a["deny"]:
        did.append(f"denied {a['deny']}" if a["allow"] else f"denied {_plural(a['deny'], 'request')}")
    return f"For {a['session']} you {' and '.join(did)} ({', '.join(a['tools'][:3])})."


def _loop_sentence(loop: dict) -> str:
    day = _DAYS[date.fromisoformat(loop["by"]).weekday()].capitalize()
    then = f"It is {day}." if loop["due"] == "today" else f"That was due {day}."
    return f"{loop['label']} about {loop['session']}. {then}"


def _sentences(block: dict, spoken_loops: list[dict]) -> list[tuple[str, str | None]]:
    """(sentence, the loop id it raises or None), in the order they are said."""
    out: list[tuple[str, str | None]] = [(s["why"], None) for s in block["stuck"]]
    out += [(names.sentence(f"{name} stopped with an error."), None) for name in block["failed"]]
    out += [(_loop_sentence(loop), loop["id"]) for loop in spoken_loops]
    if sent := _sent_sentence(block):
        out.append((sent, None))
    out += [(_approval_sentence(a), None) for a in block["approved"]]
    if block["finished"]:
        out.append((f"Finished: {', '.join(block['finished'])}.", None))
    out += [(f"Watching: I tell you when {a['session']} is done.", None) for a in block["watching"]]
    if night := block["night"]:
        out.append((f"The night shift decided {_plural(night.get('decided') or 0, 'thing')} and left "
                    f"{night.get('blocked') or 0} blocked.", None))
    return out


def _due_said(block: dict) -> list[dict]:
    """The loops spoken first: the user's own words on record, with a date that came."""
    return [loop for loop in block["loops"] if loop["said"] and loop["due"]]


def _capped(head: str, sentences: list[tuple[str, str | None]], cap: int) -> tuple[str, list[str]]:
    """The text within `cap`, and the loop ids whose sentence is in it."""
    if not sentences:
        return "", []
    text, raised = head, []
    for i, (s, loop) in enumerate(sentences):
        room = cap - len(MORE) - 1 if i < len(sentences) - 1 else cap
        if len(text) + 1 + len(s) > room:
            return f"{text} {MORE}", raised
        text = f"{text} {s}"
        if loop:
            raised.append(loop)
    return text, raised


def _spoken(block: dict, skip=frozenset()) -> tuple[str, list[str]]:
    loops = [loop for loop in _due_said(block) if loop["id"] not in skip]
    return _capped(f"Since {block['since_label']}:", _sentences(block, loops), CAP)


def spoken(block: dict, skip=frozenset()) -> str:
    """What the call may say: at most CAP characters, fixed words. A loop the notes claim is never here."""
    return _spoken(block, skip)[0]


def waits(block: dict) -> bool:
    """Something in the block waits on the user: it opens a call that would otherwise open quietly."""
    return bool(block["stuck"] or block["failed"] or _due_said(block))


def at_open(block: dict, note: str | None, said: set) -> str | None:
    """The block for the call's opening context, framed, or None: the call opens quietly (quiet_open.QUIET), or there
    is nothing to say. A loop is raised once: the ids of the loops this text says go into `said`, which the caller
    keeps; one the cap left out is not marked."""
    from pointe import quiet_open

    if note == quiet_open.QUIET:
        return None
    text, raised = _spoken(block, skip=said)
    if not text:
        return None
    said.update(raised)
    return f"{OPEN_FRAME}\n{text}"


def written(block: dict) -> str:
    """Everything in the block, open loops of both kinds under their labels, with dates: the brain tool's text under
    its frame, and `pointe since`."""
    sentences = _sentences(block, [])
    for loop in block["loops"]:
        when = f" (by {loop['by']})" if loop["by"] else ""
        sentences.append((f"Open loop: {loop['label']} about {loop['session']}{when}.", None))
    body = _capped(f"Since {block['since_label']}:", sentences, TOOL_CAP - len(TOOL_FRAME) - 1)[0]
    return body or f"Nothing happened since {block['since_label']}."


def tool_text(block: dict) -> str:
    """The brain tool `since()`."""
    return f"{TOOL_FRAME}\n{written(block)}"


def home(block: dict) -> dict:
    """The home block's JSON, for the page and the Mac menu."""
    keys = ("since_at", "since_label", "sent", "meeting_sends", "approved", "finished", "failed", "stuck", "loops",
            "watching", "night")
    return {k: block[k] for k in keys}


# ---------- loops a screen closed ----------

class Closed:
    """The loops a screen closed with "Done" or "Not mine": <state>/loops-closed.json, 0600. A damaged file is none."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._items: dict[str, dict] = {}
        try:
            data = json.loads(path.read_text())
            if isinstance(data, dict):
                self._items = {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def ids(self) -> set[str]:
        return set(self._items)

    def close(self, ident: str, how: str, at: float) -> None:
        if how not in CLOSES:
            raise ValueError(f"close with {' or '.join(CLOSES)}")
        self._items[ident] = {"how": how, "at": at}
        if len(self._items) > MAX_CLOSED:
            for old in sorted(self._items, key=lambda k: self._items[k].get("at") or 0)[:len(self._items) - MAX_CLOSED]:
                del self._items[old]
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self._items, f)
        os.replace(tmp, self.path)
