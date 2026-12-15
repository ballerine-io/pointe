"""What waits for the user, and what became of it: one item per thing that waits (docs/design/attention-items.md).

Every change to an item is an event, appended to attention.jsonl in the state folder with a sequence number when it
happens; the items are rebuilt from those events at start. Nothing here reads the journal, which rotates on its own
schedule: deleting it loses no item and no answer.

Three rules live in this module, so no client can get them wrong:
- `held` (Pointe's answer is the gate) and `reported` (an agent told us) are different types whose answers do not
  overlap: a held item takes allow or deny, a reported one reply or dismiss. A reported item can never be approved.
- An answer names the action digest it answers, and is refused when that is not the item's. The daemon claims the item
  with that digest before it delivers anything, and commits the answer once the verdict arrived.
- Ingest opens items, clients answer them, sinks read them through a `Reader`, which has no way to answer.

The daemon is the only writer: the store takes an exclusive lock on the state folder's attention.lock, and a second
store on the same folder (another daemon, a test) keeps its events in memory only. Another process reads the files
(`read`) and opens or answers items through the daemon's HTTP routes.

Durability: each event is one line written whole (a short write is finished; a failed one is cut back off the file) to
the file opened O_APPEND, then fsync(2). That survives the daemon crashing. On macOS fsync does not flush the drive's
own cache, so a power cut can lose the last events; F_FULLFSYNC would, at several milliseconds per event on the
daemon's event loop, for a record that does not claim to be tamper-proof. A line cut short by a crash is dropped at the
next start. Past MAX_BYTES the file moves to attention.jsonl.1 (one older file is kept, as for the journal) and what
still waits is carried into the new one.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import fcntl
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

from pointe import local_proof

FILE = "attention.jsonl"
KEY_FILE = "attention.key"  # the per-install key of the action digests, 0600
LOCK_FILE = "attention.lock"
MAX_BYTES = 4_000_000  # with the older file, about 2,000 answered requests: ten times what the approvals record lists
MAX_TEXT = 200  # a title or a body: fixed words and names, never more
SYNC_SECS = 5.0  # how often the daemon brings the store in line with its sessions when no client asks
KINDS = ("permission", "question", "terminal", "failed", "agent_reply", "conflict", "hand", "briefing")
SOURCES = ("session", "agent", "machine")
TRUSTS = ("held", "reported")
STATES = ("open", "answered", "expired", "handed_back", "snoozed")
VIAS = ("voice", "page", "mac", "cli", "phone", "terminal")
_WAITING = ("open", "snoozed")
_TOOL = re.compile(r"^[\w.:-]{1,64}$")
# A reported alert's key before alert ids named the session by its id (alerts.py): alert:<id>:<kind>:<name>:<n>.
_NAME_KEY = re.compile(r"alert:(?P<sid>[^:]+):(?P<kind>question|terminal|agent_reply):(?P<name>.*):(?P<n>-?\d+)")

# What the file keeps as a reported item's body: fixed words. The live entry on /voice/status keeps its own words (an
# agent's question, a meeting line), which can hold anything and must not sit on disk for months.
BODIES = {"question": "Open Pointe to see what it needs.", "terminal": "It waits at its terminal. Answer it there.",
          "failed": "It stopped on an error. Open Pointe to reply.",
          "agent_reply": "Open Pointe to read it.", "conflict": "Open Pointe to see both claims.",
          "hand": "Open Pointe to hear it.", "briefing": "Your briefing is ready."}


class Refused(ValueError):
    """An answer the store does not take. The message says why, in words a client can show."""


@dataclass
class Answer:
    decision: str
    principal: str  # "owner", "person:<name>", or "pointe" for a rule of Pointe's (a scoped yes, a request taken back)
    via: str
    at: float
    digest: str
    text: str = ""  # a reply's words
    record: dict | None = None  # a permission's approvals record (approvals.py), so the record outlives the journal

    @staticmethod
    def from_dict(d: dict) -> Answer:
        return Answer(**{k: v for k, v in d.items() if k in _ANSWER_FIELDS})


@dataclass
class Item:
    trust: ClassVar[str]
    DECISIONS: ClassVar[tuple[str, ...]]

    id: str
    kind: str
    source: str
    action_digest: str
    key: str  # ingest's own name for the thing that waits: one key, one item
    opened_at: float
    session: str = ""
    session_id: str = ""
    machine: str = ""
    title: str = ""
    body: str = ""  # words safe on a lock screen: never a request's text, never an agent's words, never a credential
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
        item = cls(**{k: v for k, v in d.items() if k in _ITEM_FIELDS and k != "answer"})
        item.answer = Answer.from_dict(d["answer"]) if d.get("answer") else None
        return item


class Held(Item):
    """Pointe holds the request and its answer is the gate."""
    trust = "held"
    DECISIONS = ("allow", "deny")


class Reported(Item):
    """An agent told us it waits. Answering it gives words back; it never approves anything."""
    trust = "reported"
    DECISIONS = ("reply", "dismiss")


_ITEM_FIELDS = {f.name for f in fields(Item)}
_ANSWER_FIELDS = {f.name for f in fields(Answer)}


class Store:
    def __init__(self, folder: Path):
        self.path = folder / FILE
        self.older = folder / f"{FILE}.1"
        self.epoch = secrets.token_hex(4)  # new at each start: a sequence number lost with a failed write may come again
        self.seq = 0
        self.items: dict[str, Item] = {}
        self.events: list[dict] = []
        self._keys: dict[str, str] = {}
        self._claims: dict[str, Answer] = {}
        self._listeners: list[Callable[[dict], None]] = []
        self._lock_path = folder / LOCK_FILE
        self._lock = _lock(self._lock_path)
        if self._lock is None:
            logger.warning(f"attention: {self._lock_path} is held by another process: nothing is written until it is free")
        self.writer = self._lock is not None
        self._key_path = folder / KEY_FILE
        self._key = _install_key(self._key_path, self.writer)
        self._load()

    def close(self) -> None:
        """Gives up the writer's lock (a test that opens the folder again)."""
        if self._lock is not None:
            os.close(self._lock)
            self._lock, self.writer = None, False

    def digest(self, **what) -> str:
        """The action digest: a keyed hash of exactly what an answer would allow. Keyed per install, so a digest that
        leaves this machine confirms no guess of the command behind it."""
        raw = json.dumps(what, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hmac.new(self._key, raw.encode(), hashlib.sha256).hexdigest()

    # ---- ingest ----

    def open(self, *, kind: str, trust: str, source: str, action_digest: str, key: str, session: str = "",
             session_id: str = "", machine: str = "", title: str = "", body: str = "", at: float | None = None) -> Item:
        """The item under `key`. One that waits is returned as it is; an expired one opens again; one answered or
        handed back is returned as it is, never opened again (a sink would post twice). Another action under a key
        that waits closes the old item (a permission is handed back: the agent asks again) and opens a new one; under a
        closed key it is refused: it takes a new key. A reported item's body is always BODIES[kind], whatever ingest
        gives: an agent's words never reach the file."""
        if kind not in KINDS or trust not in TRUSTS or source not in SOURCES or (trust == "held") != (kind == "permission"):
            raise ValueError(f"not an item: kind {kind!r}, trust {trust!r}, source {source!r}")
        found = self.find(key)
        if found is not None:
            if (found.kind, found.trust) != (kind, trust):
                raise ValueError(f"key {key!r} is a {found.trust} {found.kind}, not a {trust} {kind}")
            same = hmac.compare_digest(found.action_digest.encode(), action_digest.encode())
            if same and found.state == "expired":
                self._emit("reopened", item=found.id)  # not "opened": a sink has already told the user about it
                return found
            if same:
                return found
            if not found.waiting() and found.state != "expired":
                raise ValueError(f"key {key!r} was {found.state}: another action takes a new key")
            if found.waiting():
                self.close_item(found.id, "handed_back" if trust == "held" else "expired")
        item = (Held if trust == "held" else Reported)(
            id=secrets.token_hex(6), kind=kind, source=source, action_digest=action_digest, key=key,
            opened_at=time.time() if at is None else at, session=session, session_id=session_id, machine=machine,
            title=title[:MAX_TEXT], body=(body if trust == "held" else BODIES[kind])[:MAX_TEXT])
        self._emit("opened", item=item.to_dict())
        return self.items[item.id]

    def close_item(self, item_id: str, state: str, at: float | None = None) -> None:
        """It stopped waiting with no answer through Pointe: `expired`, or `handed_back` to the agent's own prompt."""
        if state not in ("expired", "handed_back"):
            raise ValueError(f"close as expired or handed_back, not {state!r}")
        item = self.items.get(item_id)
        if item is not None and item.waiting():
            self._claims.pop(item_id, None)
            self._emit("closed", item=item_id, state=state, at=at)

    def done(self, session: str, source: str, machine: str = "", at: float | None = None, session_id: str = "",
             ended: float | None = None) -> None:
        """A session finished a turn: what "done since" lists. Names and the session's id only: a report can hold
        anything. `ended`: when, for a turn that is told later than it ended; `at` stays when it is told, so it is news
        to a user who looked in between."""
        self._emit("done", session=session, session_id=session_id, source=source, machine=machine, at=at,
                   **({} if ended is None else {"ended": ended}))

    # ---- clients ----

    def claim(self, item_id: str, *, digest: str, decision: str, principal: str, via: str, text: str = "") -> Answer:
        """Every check of an answer, before it is delivered: the item waits and nobody else is answering it, the
        decision is one of its type's, the digest is its own. Nothing is written until `commit`; `release` gives it
        up when the answer did not arrive. A claimed item is not closed meanwhile."""
        item = self.items.get(item_id)
        if item is None or not item.waiting():
            raise Refused("that is no longer waiting")
        if item_id in self._claims:
            raise Refused("that is being answered")
        if decision not in item.DECISIONS:
            raise Refused(f"a {item.trust} item is answered with {' or '.join(item.DECISIONS)}, not {decision!r}")
        if not hmac.compare_digest(str(digest).encode(), item.action_digest.encode()):
            raise Refused("that answer is for another action")
        if via not in VIAS or not principal:
            raise Refused("an answer names who gave it and where")
        if decision == "reply" and not text.strip():
            raise Refused("a reply has words")
        claimed = self._claims[item_id] = Answer(decision=decision, principal=principal, via=via, at=0.0, digest=digest,
                                                 text=text)
        return claimed

    def commit(self, item_id: str, record: dict | None = None, at: float | None = None) -> Item:
        """The claimed answer arrived. A record that names another decision than the claim's is refused: it is not
        the answer that was claimed."""
        claimed = self._claims.get(item_id)
        item = self.items.get(item_id)
        if claimed is None or item is None or not item.waiting():
            raise Refused("that was not claimed")
        if record is not None and record.get("decision", claimed.decision) != claimed.decision:
            raise Refused(f"the claim is for {claimed.decision}, the record for {record.get('decision')!r}")
        del self._claims[item_id]
        claimed.at = time.time() if at is None else at
        claimed.record = record
        self._emit("answered", item=item_id, at=claimed.at, answer=asdict(claimed))
        return item

    def release(self, item_id: str, claimed: Answer | None = None) -> None:
        """`claimed`: what `claim` returned: only that claim is given up, never one another answer made since."""
        if claimed is None or self._claims.get(item_id) is claimed:
            self._claims.pop(item_id, None)

    def claimed(self, item_id: str) -> bool:
        return item_id in self._claims

    def answer(self, item_id: str, *, digest: str, decision: str, principal: str, via: str, text: str = "",
               record: dict | None = None, at: float | None = None) -> Item:
        """`claim` and `commit` at once, for an answer with nothing to deliver (a reply to a reported question)."""
        self.claim(item_id, digest=digest, decision=decision, principal=principal, via=via, text=text)
        return self.commit(item_id, record, at)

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
        if self.writer and not _holds(self._lock, self._lock_path):
            # Its lock file was deleted or replaced: another store may lock the new one. Let go and lock it again.
            logger.warning(f"attention: {self._lock_path} changed under this store: locking it again")
            os.close(self._lock)
            self._lock, self.writer = None, False
        if not self.writer:
            self._take_over()
        event = {"seq": self.seq + 1, "epoch": self.epoch, "at": time.time() if at is None else at, "type": kind, **body}
        written = self._write([event])
        self._apply(event)
        if written and self._size() > MAX_BYTES:
            self._rotate()
        for fn in list(self._listeners):
            try:
                fn(copy.deepcopy(event))
            except Exception as e:  # a sink that fails must not stop what waits from being recorded
                logger.warning(f"attention: a listener failed on event {event['seq']}: {type(e).__name__}: {e}")

    def _apply(self, event: dict) -> None:
        """Raises before changing anything when the event is not whole."""
        kind = event["type"]
        seq = event["seq"]
        if not isinstance(seq, int):
            raise TypeError("seq")
        if kind in ("opened", "carried"):
            item = self._keyed_by_id(Item.from_dict(event["item"]))
            self.items[item.id] = item
            self._keys[item.key] = item.id
        elif (item := self.items.get(event.get("item"))) is None:
            pass
        elif kind == "reopened":
            item.state, item.closed_at = "open", None
        elif kind == "answered":
            item.answer, item.state, item.closed_at = Answer.from_dict(event["answer"]), "answered", event["at"]
        elif kind == "closed":
            item.state, item.closed_at = event["state"], event["at"]
        elif kind == "snoozed":
            item.snoozed_until, item.state = event["until"], "snoozed"
        self.seq = max(self.seq, seq)
        self.events.append(event)

    def _keyed_by_id(self, item: Item) -> Item:
        """An alert stored under its session's name is keyed and digested as sync asks for it now, so what waits is
        found again after the update instead of opened a second time. Only reported items: a held item's key and
        digest always named the session's id, and an approval stays bound to the digest the user saw."""
        m = _NAME_KEY.fullmatch(item.key)
        if item.trust == "reported" and m and m["sid"] == item.session_id and m["name"] == item.session != m["sid"]:
            item.key = f"alert:{m['sid']}:{m['kind']}:{m['sid']}:{m['n']}"
            item.action_digest = self.digest(key=item.key)
        return item

    def _write(self, events: list[dict]) -> bool:
        if not self.writer:
            return False
        data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events).encode()
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        except OSError as e:  # kept in memory: the daemon goes on, and the record misses this event
            logger.warning(f"attention: {self.path} not written: {type(e).__name__}: {e}")
            return False
        start = None
        try:
            start = os.fstat(fd).st_size
            left = memoryview(data)
            while left:
                left = left[os.write(fd, left):]
            os.fsync(fd)
            return True
        except OSError as e:
            if start is not None:
                with contextlib.suppress(OSError):
                    os.ftruncate(fd, start)  # a part of a line would join the next event's line
            logger.warning(f"attention: {self.path} not written: {type(e).__name__}: {e}")
            return False
        finally:
            os.close(fd)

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
        self._write([{"seq": self.seq + 1 + n, "epoch": self.epoch, "at": time.time(), "type": "carried",
                      "item": item.to_dict()} for n, item in enumerate(waiting)])
        self._reload()

    def _take_over(self) -> None:
        """The daemon before this one held the file while this one started, and has let it go: what it wrote last is
        read again, and this store writes from here. What this one did meanwhile was never written: a sync opens the
        reported items again."""
        if (lock := _lock(self._lock_path)) is None:
            return
        self._lock, self.writer, self.epoch = lock, True, secrets.token_hex(4)
        self._key = _install_key(self._key_path, True)
        self._reload()

    def _reload(self) -> None:
        claims = self._claims
        self.seq, self.items, self.events, self._keys = 0, {}, [], {}
        self._load()
        self._claims = {k: v for k, v in claims.items() if k in self.items}

    def _load(self) -> None:
        for path in (self.older, self.path):
            for event in _events(path, mend=path == self.path and self.writer):
                try:
                    self._apply(event)
                except Exception:  # a broken event is skipped; its number is never used again
                    self.seq = max(self.seq, event["seq"])


class Reader:
    """The store as a sink sees it: copies of what waits and what happened, with no way to open, answer or close an
    item."""

    def __init__(self, store: Store):
        self._store = store

    @property
    def seq(self) -> int:
        return self._store.seq

    @property
    def epoch(self) -> str:
        return self._store.epoch

    def get(self, item_id: str) -> Item | None:
        return copy.deepcopy(self._store.get(item_id))

    def open_items(self, now: float | None = None) -> list[Item]:
        return copy.deepcopy(self._store.open_items(now))

    def events_since(self, seq: int) -> list[dict]:
        return copy.deepcopy(self._store.events_since(seq))

    def done_since(self, at: float) -> list[dict]:
        return copy.deepcopy(self._store.done_since(at))

    def listen(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        return self._store.listen(fn)


def read(folder: Path) -> list[dict]:
    """Every event in the state folder's files, oldest first, read from disk (a reader in another process). Read again
    when the file moved aside between reading the older file and the current one."""
    for _ in range(3):
        before = _identity(folder / FILE)
        older, current = _events(folder / f"{FILE}.1"), _events(folder / FILE)
        if _identity(folder / FILE) == before:
            break
    return older + current


def _identity(path: Path) -> tuple[int, int] | None:
    """Which file is at `path`: moving the file aside puts a new one there."""
    try:
        st = path.stat()
        return st.st_dev, st.st_ino
    except OSError:
        return None


def _events(path: Path, mend: bool = False) -> list[dict]:
    """The events in one file. Lines are split on a newline byte only: an event's text may hold U+2028 or U+0085,
    which json.dumps leaves as they are. `mend`: a last line cut short by a crash is cut off the file, so the next
    append starts on a line of its own."""
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if mend and data and not data.endswith(b"\n"):
        data = data[:data.rfind(b"\n") + 1]
        with contextlib.suppress(OSError):
            os.truncate(path, len(data))
    found = []
    for line in data.split(b"\n"):
        try:
            event = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("seq"), int) and isinstance(event.get("type"), str):
            found.append(event)
    return found


def _lock(path: Path) -> int | None:
    """The writer's lock, or None when another store holds it."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


def _holds(lock: int | None, path: Path) -> bool:
    """The locked file is still the one at `path`."""
    try:
        a, b = os.fstat(lock), os.stat(path)
        return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)
    except (OSError, TypeError):
        return False


def _install_key(path: Path, writer: bool) -> bytes:
    """32 random bytes, kept once per state folder. Only the writer makes or repairs the file (it holds the lock, so two
    starts never make two keys): written whole to a temporary file, synced, then renamed over a missing or broken one.
    Until a key is kept, one for this run only: a reported item's digest is computed again at each sync, so a key that
    changes at each start would close and open every waiting item again."""
    try:
        key = bytes.fromhex(path.read_text().strip())
        if len(key) == 32:
            return key
    except (OSError, ValueError):
        pass
    key = secrets.token_bytes(32)
    if not writer:
        return key
    temporary = path.with_name(path.name + ".tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, key.hex().encode())  # 64 bytes: one write
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, path)
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except OSError as e:
        logger.warning(f"attention: {path} not kept: {type(e).__name__}: {e}")
        with contextlib.suppress(OSError):
            temporary.unlink()
    return key


async def every(secs: float, work: Callable[[], object]) -> None:
    """Runs `work` every `secs` seconds until cancelled. A failing pass is logged and the next one runs."""
    while True:
        await asyncio.sleep(secs)
        try:
            work()
        except Exception as e:
            logger.warning(f"attention: a periodic pass failed: {type(e).__name__}: {e}")


# ---- the daemon's seams: what it calls at its hook points. None of them raises: a store that fails is logged, and
# the status, the permission request and the answer go on as if there were no store.

def permission_key(session_id: str, request_id: str) -> str:
    return f"permission:{session_id}:{request_id}"


def source(session) -> str:
    """Who raised it: a coding session here, an agent framework, or a machine (a session on another machine, or Pointe
    itself when there is no session)."""
    if session is None or session.machine:
        return "machine"
    from pointe import harnesses
    return "agent" if getattr(harnesses.of(session), "framework", False) else "session"


def open_permission(store: Store, session, request_id: str, tool_name: str, preview: str, run_in: str | None) -> None:
    """A permission request Pointe now holds. The digest covers what an allow lets run: this session, this request,
    the tool and its input as the agent sent it (for a session on another machine, the masked preview its machine
    sent), and the folder it runs in."""
    try:
        store.open(kind="permission", trust="held", source=source(session),
                   action_digest=store.digest(session=session.id, request=request_id, tool=tool_name, input=preview,
                                              run_in=run_in or ""),
                   key=permission_key(session.id, request_id), session=session.name, session_id=session.id,
                   machine=session.machine or "", title=f"{session.name} needs approval",
                   body=f"{tool_name if _TOOL.match(tool_name or '') else 'a tool'}: open Pointe to see the exact request")
    except Exception as e:
        logger.warning(f"attention: permission {session.name}/{request_id} not opened: {type(e).__name__}: {e}")


def finished(store: Store, session, ended: float | None = None) -> None:
    """A session finished a turn, at `ended` if it is known."""
    try:
        store.done(session.name, source(session), session.machine or "", session_id=session.id, ended=ended)
    except Exception as e:
        logger.warning(f"attention: {session.name} done not recorded: {type(e).__name__}: {e}")


def sync(store: Store, entries: list[dict], sessions) -> None:
    """Brings the store in line with what `_attention` finds waiting now, and marks each entry with its item.

    An entry seen for the first time opens a reported item; a reported item no longer found has stopped waiting
    (answered in its terminal, heard, gone) and expires. A permission is opened by `open_permission`, never here; once
    its request is no longer pending it was handed back, unless an answer to it is claimed and on its way."""
    try:
        _sync(store, entries, sessions)
    except Exception as e:
        logger.warning(f"attention: not in line with the sessions: {type(e).__name__}: {e}")


def _sync(store: Store, entries: list[dict], sessions) -> None:
    by_id = {s.id: s for s in sessions}  # never by name: a name is free again once its session leaves
    live = set()
    for entry in entries:
        try:
            _sync_entry(store, entry, by_id, live)
        except Exception as e:  # one entry refused: the others still sync
            logger.warning(f"attention: {entry.get('kind')} {entry.get('id')} not synced: {type(e).__name__}: {e}")
    for item in [i for i in store.items.values() if i.waiting() and i.key not in live and not store.claimed(i.id)]:
        if item.trust == "reported" and item.key.startswith("alert:"):
            store.close_item(item.id, "expired")
        elif item.kind == "permission":
            store.close_item(item.id, "handed_back")


def _sync_entry(store: Store, entry: dict, by_id: dict, live: set) -> None:
    s = by_id.get(entry.get("session_id") or "")
    sid = s.id if s is not None else ""
    if entry.get("kind") == "permission":
        item = store.find(permission_key(sid, str(entry.get("request_id")))) if s is not None else None
    elif entry.get("kind") in KINDS:
        key = f"alert:{sid}:{entry['id']}"
        item = store.open(kind=entry["kind"], trust="reported", source=source(s), action_digest=store.digest(key=key),
                          key=key, session=str(entry.get("session") or ""), session_id=sid,
                          machine=(s.machine or "") if s else "", title=str(entry.get("title") or ""),
                          body=BODIES[entry["kind"]], at=entry.get("at"))
    else:
        return
    if item is None or not item.waiting():
        return
    live.add(item.key)
    entry.update(item=item.id, trust=item.trust, action_digest=item.action_digest)


def tap_via(request) -> str:
    """The screen a tap came from: the phone app (it holds a pairing key), `pointe approve` (the daemon's token, and
    voice-ask's `cli` client name), the Mac app (it signs each request, local_proof.py), else the page. Read with
    defaults: naming the screen must never stop an answer."""
    if (getattr(request, "scope", None) or {}).get("state", {}).get("pointe_phone"):
        return "phone"
    headers = getattr(request, "headers", None) or {}
    if str(headers.get("authorization") or "").startswith("Bearer ") and \
            str(headers.get("x-pointe-client") or "").startswith("cli/"):
        return "cli"
    return "mac" if headers.get(local_proof.HEADER) is not None else "page"
