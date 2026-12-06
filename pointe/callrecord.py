"""The call's text record on disk, and where each send went (NEXT.md L10).

One file per call, `<state folder>/calls/<local start time>.jsonl`, one JSON line per event, appended when it happens so
a crash loses nothing said before it. No view reads it yet.

    {"t": 1765000000.1, "kind": "user", "text": "tell billing to run the tests"}
    {"t": 1765000001.4, "kind": "send", "text": "Run the tests", "to": ["billing"], "how": "named"}
    {"t": 1765000001.6, "kind": "pointe", "text": "Sent to billing."}
    {"t": 1765000020.0, "kind": "approval", "session": "billing", "decision": "allow", "by": "voice", "request": "Bash ..."}

A send that did not go has `"to": []` and `how` says why. Every text is masked as the journal is (readout.mask). In a
meeting the words are the room's: a line says that something was said, never what. The newest KEEP files stay, and a
file stops at MAX_BYTES with a last line `{"kind": "cut"}`: at most about 200 MB, where a call is usually a few KB.

`targets` is the other half: the sessions each of the user's turns was sent to, by turn id, for the conversation on the
page (daemon._talk). It outlives a call, as the conversation does.
"""

import json
import os
import time
from pathlib import Path

from loguru import logger

from readout import mask

KEEP = 100  # call files kept; the oldest go first
MAX_BYTES = 2_000_000  # one call's file; past it the call goes on unrecorded
TARGET_TURNS = 50  # turns whose targets are kept for the page; it shows the last 12


class CallRecord:
    def __init__(self, folder: Path):
        self.folder = folder
        self.path: Path | None = None
        self.targets: dict[int, list[str]] = {}
        self._failed = False
        self._cut = False

    def start(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            path, n = self.folder / f"{stamp}.jsonl", 1
            while path.exists():  # two calls in one second
                n += 1
                path = self.folder / f"{stamp}-{n}.jsonl"
            self.path, self._failed, self._cut = path, False, False
            older = sorted(self.folder.glob("*.jsonl"))
            for old in older[:max(0, len(older) - (KEEP - 1))]:  # this call's file is the KEEPth
                old.unlink(missing_ok=True)
        except OSError as e:
            self.path = None
            logger.warning(f"call record: not started ({type(e).__name__})")

    def end(self) -> None:
        self.path = None

    def said(self, who: str, text: str, meeting: bool = False) -> None:
        if not text.strip():
            return
        kind = "user" if who == "user" else "pointe"
        self._write({"kind": kind, "meeting": True} if meeting else {"kind": kind, "text": mask(text.strip())})

    def sent(self, message: str, to: list[str], how: str, turn: int | None = None, meeting: bool = False,
             shown: list[str] | None = None) -> None:
        """`shown`: the targets as the page shows them ("shop (Codex)"); the file keeps the names in `to`."""
        line = {"kind": "send", "to": list(to), "how": mask(how)}
        self._write({**line, "meeting": True, "chars": len(message)} if meeting else {**line, "text": mask(message)})
        if to and turn is not None:
            names = self.targets.setdefault(turn, [])
            names += [n for n in (shown or to) if n not in names]
            for old in sorted(self.targets)[:-TARGET_TURNS]:
                del self.targets[old]

    def answered(self, session: str, decision: str, by: str, request: str) -> None:
        self._write({"kind": "approval", "session": session, "decision": decision, "by": by, "request": mask(request)})

    def _write(self, line: dict) -> None:
        if self.path is None or self._cut:
            return
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                text = _line({"t": round(time.time(), 3), **line})
                if f.tell() + len(text.encode()) > MAX_BYTES - 64:  # room for the cut line itself
                    self._cut = True
                    text = _line({"t": round(time.time(), 3), "kind": "cut"})
                f.write(text)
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
