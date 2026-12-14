"""The call's text record on disk, and where each send went.

One file per call, `<state folder>/calls/<start time in UTC>.jsonl`, one JSON line per event, appended when it happens
so a crash loses nothing said before it. GET /voice/history reads it for a session's earlier calls (pointe/history.py).

    {"t": 1765000000.1, "kind": "user", "text": "tell billing to run the tests", "about": ["<billing's id>"]}
    {"t": 1765000001.4, "kind": "send", "text": "Run the tests", "to": ["billing"], "to_ids": ["<id>"], "how": "named"}
    {"t": 1765000001.6, "kind": "pointe", "text": "Sent to billing.", "about": ["<billing's id>"]}
    {"t": 1765000020.0, "kind": "approval", "session": "billing", "decision": "allow", "by": "voice", "request": "Bash ..."}

`about` lists the ids of the sessions a line is about (pointe/history.py; absent when none), `several` marks Pointe's one
line made of several sessions' updates, and a send's `to_ids` are its targets' ids: a rename leaves them. A send that
did not go has `"to": []` and `how` says why. An answer names the person when an invited person gave it,
and has `"delivered": false` when it did not reach the session. Every text goes through readout.mask (secret-looking
values), and each value `secrets` returns (the daemon's vendor keys, page key and token) is written as [key]. In a
meeting the words are the room's: a line says that something was said or sent, never what. The newest KEEP files stay
(by when they were last written), and a file stops at MAX_BYTES with a last line `{"kind": "cut"}`: at most about
200 MB, where a call is usually a few KB.

`targets` is the other half: the sessions each of the user's turns was sent to, by turn id, for the conversation on the
page (daemon._talk). It outlives a call, as the conversation does.
"""

import json
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from loguru import logger

from pointe.readout import mask

KEEP = 100  # call files kept; the oldest go first
MAX_BYTES = 2_000_000  # one call's file; past it the call goes on unrecorded
TARGET_TURNS = 50  # turns whose targets are kept for the page; it shows the last 12


class CallRecord:
    def __init__(self, folder: Path, secrets: Callable[[], Iterable[str]] = tuple):
        self.folder = folder
        self.secrets = secrets
        self.path: Path | None = None
        self.targets: dict[int, list[str]] = {}
        self._failed = False
        self._cut = False
        self._room: set[str] = set()  # lines Pointe is about to say that hold a meeting's words (room)
        self._wrote = False

    def start(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self.end()  # a call that came back without its end: the last one's file, if empty, goes
        stamp = time.strftime("%Y-%m-%dT%H%M%SZ", time.gmtime(now))
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(self.folder, 0o700)  # one made looser by hand or by an older build
            older = sorted(self.folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            for old in older[:max(0, len(older) - (KEEP - 1))]:  # this call's file is the KEEPth
                old.unlink(missing_ok=True)
            n = 1
            while True:  # made here, so a second call in the same second takes the next name
                path = self.folder / (f"{stamp}.jsonl" if n == 1 else f"{stamp}-{n}.jsonl")
                try:
                    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
                    break
                except FileExistsError:
                    n += 1
            self.path, self._failed, self._cut, self._wrote = path, False, False, False
        except OSError as e:
            self.path = None
            logger.warning(f"call record: not started ({type(e).__name__})")

    def end(self) -> None:
        """A call that wrote nothing leaves no file: a run of reconnects would push real calls out of the newest KEEP."""
        if self.path is not None and not self._wrote:
            self.path.unlink(missing_ok=True)
        self.path = None
        self._room.clear()

    def room(self, text: str) -> None:
        """`text`, when Pointe says it, holds a meeting's words (the action items read back after it): kept as their
        length only, as a meeting's lines are."""
        self._room.add(text.strip())

    def is_room(self, text: str) -> bool:
        """`text` is a line Pointe says that holds a meeting's words (room): kept as its length only, nowhere else."""
        return text.strip() in self._room

    def said(self, who: str, text: str, meeting: bool = False, about: list[str] | None = None,
             several: bool = False, at: float | None = None, via: str = "") -> None:
        """`at`: the time to stamp the line with, the turn's own (history.Turn.at), so the two are one moment."""
        if not text.strip():
            return
        kind, text = "user" if who == "user" else "pointe", text.strip()
        if text in self._room:
            self._room.discard(text)
            meeting = True
        tags = {**({"about": list(about)} if about else {}), **({"several": True} if several else {}),
                **({"via": via} if via else {})}
        self._write({"kind": kind, "meeting": True, "chars": len(text)} if meeting else {"kind": kind, "text": mask(text), **tags},
                    at)

    def sent(self, message: str, to: list[str], how: str, turn: int | None = None, meeting: bool = False,
             shown: list[str] | None = None, to_ids: list[str] | None = None, words: bool = True) -> None:
        """`shown`: the targets as the page shows them ("shop (Codex)"); the file keeps the names in `to`, their ids in
        `to_ids`. `words`: the send carries the user's last words, so where it went is what that turn was about."""
        line = {"kind": "send", "to": list(to), **({"to_ids": list(to_ids)} if to_ids else {}), "how": mask(how),
                **({} if words else {"words": False})}
        self._write({**line, "meeting": True, "chars": len(message)} if meeting else {**line, "text": mask(message)})
        if to and turn is not None:
            names = self.targets.setdefault(turn, [])
            names += [n for n in (shown or to) if n not in names]
            for old in sorted(self.targets)[:-TARGET_TURNS]:
                del self.targets[old]

    def side_chat(self, line: dict) -> None:
        """A side chat's start, message or end: who, to whom, which message. Never its text: that is in side-chats.json
        and in each session's own record."""
        self._write({k: line[k] for k in ("kind", "id", "event", "from", "to", "n") if k in line})

    def answered(self, session: str, decision: str, by: str, request: str, person: str = "",
                 delivered: bool = True) -> None:
        self._write({"kind": "approval", "session": session, "decision": decision, "by": by, "request": mask(request),
                     **({"person": person} if person else {}), **({} if delivered else {"delivered": False})})

    def _write(self, line: dict, at: float | None = None) -> None:
        if self.path is None or self._cut:
            return
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                text = _line({"t": round(time.time(), 3) if at is None else at, **line})
                for value in filter(None, self.secrets()):
                    text = text.replace(value, "[key]")
                if f.tell() + len(text.encode()) > MAX_BYTES - 64:  # room for the cut line itself
                    self._cut = True
                    text = _line({"t": round(time.time(), 3), "kind": "cut"})
                f.write(text)
                self._wrote = True
        except OSError as e:
            if not self._failed:  # once per call: the call goes on without it
                logger.warning(f"call record: a line was not written ({type(e).__name__})")
            self._failed = True


def _line(event: dict) -> str:
    """One JSON line. U+0085, U+2028 and U+2029 are escaped: str.splitlines would cut the line there."""
    text = json.dumps(event, ensure_ascii=False)
    for c in "\u0085\u2028\u2029":
        text = text.replace(c, f"\\u{ord(c):04x}")
    return text + "\n"
