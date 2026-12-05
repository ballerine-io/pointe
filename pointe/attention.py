"""What waits for the user, and what became of it: one item per thing that waits (docs/design/attention-items.md).

Every change to an item is an event, appended to attention.jsonl in the state folder with a sequence number when it
happens; the items are rebuilt from those events at start. Nothing here reads the journal, which rotates on its own
schedule: deleting it loses no item and no answer.

Three rules live in this module, so no client can get them wrong:
- `held` (Pointe's answer is the gate) and `reported` (an agent told us) are different types whose answers do not
  overlap: a held item takes allow or deny, a reported one reply or dismiss. A reported item can never be approved.
- An answer names the action digest it answers, and is refused when that is not the item's.
- Ingest opens items, clients answer them, sinks read them through a `Reader`, which has no way to answer.

Durability: each event is one write(2) of one line to the file opened O_APPEND, then fsync(2). That survives the daemon
crashing. On macOS fsync does not flush the drive's own cache, so a power cut can lose the last events; F_FULLFSYNC
would, at several milliseconds per event on the daemon's event loop, for a record that does not claim to be
tamper-proof. A line cut short by a crash is dropped at the next start. Past MAX_BYTES the file moves to
attention.jsonl.1 (one older file is kept, as for the journal) and what still waits is carried into the new one.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Callable, ClassVar

from loguru import logger

import local_proof

FILE = "attention.jsonl"
MAX_BYTES = 4_000_000  # with the older file, about 2,000 answered requests: ten times what the approvals record lists
KINDS = ("permission", "question", "terminal", "agent_reply", "conflict", "hand", "briefing")
SOURCES = ("session", "agent", "machine")
TRUSTS = ("held", "reported")
STATES = ("open", "answered", "expired", "handed_back", "snoozed")
VIAS = ("voice", "page", "mac", "cli", "phone", "terminal")
_WAITING = ("open", "snoozed")
_TOOL = re.compile(r"^[\w.:-]{1,64}$")


class Refused(ValueError):
    """An answer the store does not take. The message says why, in words a client can show."""


def digest(**what) -> str:
    """The action digest: a hash of exactly what an answer would allow, the same for the same parts on any machine."""
    raw = json.dumps(what, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class Answer:
    decision: str
    principal: str  # "owner", "person:<name>", or "pointe" for a rule Pointe applied (a request taken back)
    via: str
    at: float
    digest: str
    text: str = ""  # a reply's words
    record: dict | None = None  # a permission's approvals record (approvals.py), so the record outlives the journal


@dataclass
class Item:
    trust: ClassVar[str]
    DECISIONS: ClassVar[tuple[str, ...]]

    id: str
    kind: str
    source: str
    action_digest: str
    key: str  # ingest's own name for the thing that waits: the same key never opens a second item while one waits
    opened_at: float
    session: str = ""
    machine: str = ""
    title: str = ""
    body: str = ""  # words safe on a lock screen: never a request's text, never a credential
    state: str = "open"
    closed_at: float | None = None
    snoozed_until: float | None = None
    answer: Answer | None = None

    def waiting(self, now: float | None = None) -> bool:
        """Still waits for the user. With `now`, a snoozed item waits only once its time is up."""
        if self.state == "snoozed" and now is not None:
            return (self.snoozed_until or 0.0) <= now
        return self.state in _WAITING

    def to_dict(self) -> dict:
        return {**asdict(self), "trust": self.trust}

    @staticmethod
    def from_dict(d: dict) -> Item:
        cls = Held if d.get("trust") == "held" else Reported
        known = {f.name for f in fields(Item)}
        item = cls(**{k: v for k, v in d.items() if k in known and k != "answer"})
        item.answer = Answer(**d["answer"]) if d.get("answer") else None
        return item


class Held(Item):
    """Pointe holds the request and its answer is the gate."""
    trust = "held"
    DECISIONS = ("allow", "deny")


class Reported(Item):
    """An agent told us it waits. Answering it gives words back; it never approves anything."""
    trust = "reported"
    DECISIONS = ("reply", "dismiss")


class Store:
    def __init__(self, folder: Path):
        self.path = folder / FILE
        self.older = folder / f"{FILE}.1"
        self.seq = 0
        self.items: dict[str, Item] = {}
        self.events: list[dict] = []
        self._keys: dict[str, str] = {}
        self._listeners: list[Callable[[dict], None]] = []
        self._load()

    # ---- ingest ----

    def open(self, *, kind: str, trust: str, source: str, action_digest: str, key: str, session: str = "",
             machine: str = "", title: str = "", body: str = "", at: float | None = None) -> Item:
        """The item waiting under `key`: the one already open, one that had expired opened again, or a new one."""
        if kind not in KINDS or trust not in TRUSTS or source not in SOURCES:
            raise ValueError(f"not an item: kind {kind!r}, trust {trust!r}, source {source!r}")
        found = self.find(key)
        if found is not None and found.waiting():
            return found
        if found is not None and found.state == "expired":
            self._emit("reopened", item=found.id)  # not "opened": a sink has already told the user about it
            return found
        item = (Held if trust == "held" else Reported)(
            id=secrets.token_hex(6), kind=kind, source=source, action_digest=action_digest, key=key,
            opened_at=time.time() if at is None else at, session=session, machine=machine, title=title, body=body)
        self._emit("opened", item=item.to_dict())
        return self.items[item.id]

    def close(self, item_id: str, state: str, at: float | None = None) -> None:
        """It stopped waiting with no answer through Pointe: `expired`, or `handed_back` to the agent's own prompt."""
        if state not in ("expired", "handed_back"):
            raise ValueError(f"close as expired or handed_back, not {state!r}")
        item = self.items.get(item_id)
        if item is not None and item.waiting():
            self._emit("closed", item=item_id, state=state, at=at)

    def done(self, session: str, source: str, machine: str = "", at: float | None = None) -> None:
        """A session finished a turn: what "done since" lists. Names only: a report can hold anything."""
        self._emit("done", session=session, source=source, machine=machine, at=at)

    # ---- clients ----

    def answer(self, item_id: str, *, digest: str, decision: str, principal: str, via: str, text: str = "",
               record: dict | None = None, at: float | None = None) -> Item:
        item = self.items.get(item_id)
        if item is None or not item.waiting():
            raise Refused("that is no longer waiting")
        if decision not in item.DECISIONS:
            raise Refused(f"a {item.trust} item is answered with {' or '.join(item.DECISIONS)}, not {decision!r}")
        if not hmac.compare_digest(str(digest).encode(), item.action_digest.encode()):
            raise Refused("that answer is for another action")
        if via not in VIAS or not principal:
            raise Refused("an answer names who gave it and where")
        if decision == "reply" and not text.strip():
            raise Refused("a reply has words")
        when = time.time() if at is None else at
        self._emit("answered", item=item_id, at=when, answer=asdict(Answer(
            decision=decision, principal=principal, via=via, at=when, digest=digest, text=text, record=record)))
        return item

    def snooze(self, item_id: str, until: float, at: float | None = None) -> None:
        item = self.items.get(item_id)
        if item is not None and item.waiting():
            self._emit("snoozed", item=item_id, until=until, at=at)

    # ---- reading ----

    def get(self, item_id: str) -> Item | None:
        return self.items.get(item_id)

    def find(self, key: str) -> Item | None:
        return self.items.get(self._keys.get(key, ""))

    def open_items(self, now: float | None = None) -> list[Item]:
        """What waits now, oldest first. A snoozed item is here once its time is up."""
        now = time.time() if now is None else now
        return sorted((i for i in self.items.values() if i.waiting(now)), key=lambda i: i.opened_at)

    def events_since(self, seq: int) -> list[dict]:
        """Every event after `seq`, in order. When the first one returned is past seq + 1, older events were rotated
        away: read open_items() again."""
        return [e for e in self.events if e["seq"] > seq]

    def done_since(self, at: float) -> list[dict]:
        return [e for e in self.events if e["type"] == "done" and e["at"] >= at]

    def listen(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        """`fn(event)` after each event is written. Returns the call that stops it."""
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def reader(self) -> Reader:
        return Reader(self)

    # ---- the file ----

    def _emit(self, kind: str, at: float | None = None, **body) -> None:
        event = {"seq": self.seq + 1, "at": time.time() if at is None else at, "type": kind, **body}
        written = self._write([event])
        self._apply(event)
        if written and self._size() > MAX_BYTES:
            self._rotate()
        for fn in list(self._listeners):
            try:
                fn(event)
            except Exception as e:  # a sink that fails must not stop what waits from being recorded
                logger.warning(f"attention: a listener failed on event {event['seq']}: {type(e).__name__}: {e}")

    def _apply(self, event: dict) -> None:
        """Raises (KeyError, TypeError) before changing anything when the event is not whole."""
        kind = event["type"]
        item = self.items.get(str(event.get("item", ""))) if kind not in ("opened", "carried") else None
        if kind in ("opened", "carried"):
            item = Item.from_dict(event["item"])
            self.items[item.id] = item
            self._keys[item.key] = item.id
        elif item is None:
            pass
        elif kind == "reopened":
            item.state, item.closed_at = "open", None
        elif kind == "answered":
            item.answer, item.state, item.closed_at = Answer(**event["answer"]), "answered", event["at"]
        elif kind == "closed":
            item.state, item.closed_at = event["state"], event["at"]
        elif kind == "snoozed":
            item.snoozed_until, item.state = event["until"], "snoozed"
        self.seq = max(self.seq, event["seq"])
        self.events.append(event)

    def _write(self, events: list[dict]) -> bool:
        data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events).encode()
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            return True
        except OSError as e:  # kept in memory: the daemon goes on, and the record misses this event
            logger.warning(f"attention: {self.path} not written: {type(e).__name__}: {e}")
            return False

    def _size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    def _rotate(self) -> None:
        try:
            os.replace(self.path, self.older)
        except OSError as e:
            logger.warning(f"attention: {self.path} not rotated: {type(e).__name__}: {e}")
            return
        waiting = [i for i in self.items.values() if i.waiting()]
        self._write([{"seq": self.seq + 1 + n, "at": time.time(), "type": "carried", "item": item.to_dict()}
                     for n, item in enumerate(waiting)])
        self.seq, self.items, self.events, self._keys = 0, {}, [], {}
        self._load()

    def _load(self) -> None:
        for path in (self.older, self.path):
            for event in _events(path, mend=path == self.path):
                try:
                    self._apply(event)
                except (KeyError, TypeError, ValueError):  # a broken event is skipped; its number is never used again
                    self.seq = max(self.seq, event["seq"])


class Reader:
    """The store as a sink sees it: what waits and what happened, with no way to open, answer or close an item."""

    def __init__(self, store: Store):
        self._store = store

    @property
    def seq(self) -> int:
        return self._store.seq

    def get(self, item_id: str) -> Item | None:
        return self._store.get(item_id)

    def open_items(self, now: float | None = None) -> list[Item]:
        return self._store.open_items(now)

    def events_since(self, seq: int) -> list[dict]:
        return self._store.events_since(seq)

    def done_since(self, at: float) -> list[dict]:
        return self._store.done_since(at)

    def listen(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        return self._store.listen(fn)


def read(folder: Path) -> list[dict]:
    """Every event in the state folder's files, oldest first, read from disk (for a reader in another process)."""
    return [e for path in (folder / f"{FILE}.1", folder / FILE) for e in _events(path)]


def _events(path: Path, mend: bool = False) -> list[dict]:
    """The events in one file. `mend`: a last line cut short by a crash is cut off the file, so the next append starts
    on a line of its own."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if mend and data and not data.endswith(b"\n"):
        data = data[:data.rfind(b"\n") + 1]
        try:
            os.truncate(path, len(data))
        except OSError:
            pass
    found = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("seq"), int) and isinstance(event.get("type"), str):
            found.append(event)
    return found


# ---- the daemon's seams: what it calls at its hook points ----

def permission_key(session_id: str, request_id: str) -> str:
    return f"permission:{session_id}:{request_id}"


def source(session) -> str:
    """Who raised it: a coding session here, an agent framework, or a machine (a session on another machine, or Pointe
    itself when there is no session)."""
    if session is None or session.machine:
        return "machine"
    import harnesses
    return "agent" if getattr(harnesses.of(session), "framework", False) else "session"


def open_permission(store: Store, session, request_id: str, tool_name: str, preview: str, run_in: str | None) -> Item:
    """A permission request Pointe now holds. The digest covers what an allow lets run: this session, this request,
    the tool and its input exactly as the agent sent them, and the folder it runs in."""
    return store.open(kind="permission", trust="held", source=source(session),
                      action_digest=digest(session=session.id, request=request_id, tool=tool_name, input=preview,
                                           run_in=run_in or ""),
                      key=permission_key(session.id, request_id), session=session.name, machine=session.machine or "",
                      title=f"{session.name} needs approval",
                      body=f"{_tool_word(tool_name)}: open Pointe to see the exact request")


def sync(store: Store, entries: list[dict], sessions) -> None:
    """Brings the store in line with what `_attention` finds waiting now, and marks each entry with its item.

    An entry seen for the first time opens a reported item; a reported item no longer found has stopped waiting
    (answered in its terminal, heard, gone) and expires. A permission is opened by `open_permission`, never here; once
    its request is no longer pending it was handed back, unless an answer to it is on its way (`_in_flight`)."""
    by_name = {s.name: s for s in sessions}
    live = set()
    for entry in entries:
        s = by_name.get(entry.get("session") or "")
        if entry.get("kind") == "permission":
            item = store.find(permission_key(s.id, str(entry.get("request_id")))) if s is not None else None
            if item is None or not item.waiting():
                continue
        elif entry.get("kind") in KINDS:
            key = f"alert:{s.id if s is not None else ''}:{entry['id']}"
            body = str(entry.get("body") or "")
            item = store.open(kind=entry["kind"], trust="reported", source=source(s),
                              action_digest=digest(key=key, body=body), key=key, session=str(entry.get("session") or ""),
                              machine=(s.machine or "") if s else "", title=str(entry.get("title") or ""), body=body,
                              at=entry.get("at"))
        else:
            continue
        live.add(item.key)
        entry.update(item=item.id, trust=item.trust, action_digest=item.action_digest)
    for item in [i for i in store.items.values() if i.waiting() and i.key not in live]:
        if item.trust == "reported" and item.key.startswith("alert:"):
            store.close(item.id, "expired")
        elif item.kind == "permission" and not _in_flight(by_name.get(item.session)):
            store.close(item.id, "handed_back")


def _in_flight(session) -> bool:
    """`_apply_answer` clears the request id before it delivers the verdict and the start time after: in between, the
    request is answered and not yet recorded, not handed back."""
    return session is not None and session.permission_id is None and session.permission_since is not None


def _tool_word(tool_name: str) -> str:
    """The tool's name when it is a plain name (alerts.py's rule), else "a tool": an agent picks the name."""
    return tool_name if _TOOL.match(tool_name or "") else "a tool"


def tap_via(request) -> str:
    """The screen a tap came from: the phone app (it holds a pairing key), the Mac app (it signs each request,
    local_proof.py), else the page. Read with defaults: naming the screen must never stop an answer."""
    if (getattr(request, "scope", None) or {}).get("state", {}).get("pointe_phone"):
        return "phone"
    return "mac" if (getattr(request, "headers", None) or {}).get(local_proof.HEADER) is not None else "page"
