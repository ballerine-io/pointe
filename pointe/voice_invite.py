"""The invite to teach Pointe the owner's voice (docs/features/voice-lock.md, "The invite").

"You said" and keeping a line by voice need a voice Pointe can verify. With the default open microphone and no
voiceprint they go to a screen instead, so the screens offer enrolment: at most twice, each offer on one call.

- "first": the first call after setup, once Pointe has answered its hello.
- "fallback": the first call where a voice feature fell back to a screen because no voiceprint is stored.

Skip ends it for good. With two offers, Not now twice ends it too. An offer a screen showed and nobody answered is over when its call
is. The daemon decides whether an invite can apply at all (a call, no voiceprint, ears the lock can score); this file
only keeps what the owner answered. A damaged file reads as Skip: an invite lost is cheaper than one that nags.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

KINDS = ("first", "fallback")
ACTIONS = ("seen", "teach", "not_now", "skip")


class Invite:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = self._load()

    def _load(self) -> dict:
        blank = {"skipped": False, "done": [], "seen": {}, "fell_back": None}
        try:
            got = json.loads(self.path.read_text())
        except FileNotFoundError:
            return blank
        except (OSError, ValueError):
            return {**blank, "skipped": True}
        if not isinstance(got, dict):
            return {**blank, "skipped": True}
        return {**blank, **got}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.state, f)
        os.replace(tmp, self.path)

    def _over(self, kind: str, call: float) -> bool:
        seen = self.state["seen"].get(kind)
        return kind in self.state["done"] or (seen is not None and seen != call)

    def offer(self, call: float) -> str | None:
        """The offer to show on this call, if any. One per call: an offer answered on it leaves no second card."""
        s = self.state
        if s["skipped"]:
            return None
        if any(k in s["done"] and s["seen"].get(k) == call for k in KINDS):
            return None
        if not self._over("first", call):
            return "first"
        if not self._over("fallback", call) and s["fell_back"] == call:
            return "fallback"
        return None

    def seen(self, kind: str, call: float) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
        if self.state["seen"].get(kind) is None:
            self.state["seen"][kind] = call
            self._save()

    def answer(self, kind: str, action: str, call: float) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
        if action not in ACTIONS:
            raise ValueError(f"action must be one of: {', '.join(ACTIONS)}")
        if action == "seen":
            return self.seen(kind, call)
        s = self.state
        s["seen"].setdefault(kind, call)
        if kind not in s["done"]:
            s["done"].append(kind)
        if action == "skip":
            s["skipped"] = True
        self._save()

    def fell_back(self, call: float) -> None:
        """A voice feature went to a screen on this call for want of a voiceprint: the one more offer, on this call."""
        if not self._over("fallback", call) and self.state["fell_back"] != call:
            self.state["fell_back"] = call
            self._save()
