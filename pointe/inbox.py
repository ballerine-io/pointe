"""The inbox: Pointe's home screen when no call is up, on the page (ui_inbox.html) and in the Mac menu bar
(Inbox.swift). docs/features/inbox.md.

Three parts: "Needs you" (what waits: the status's attention list, each entry joined to its session), "Working" (the
sessions at work), and "Done since" (the sessions that finished a turn since the user last looked). The first two come
from /voice/status as before; the third is `view`, served at GET /voice/inbox?since=<epoch seconds>, from the attention
store's `done` events (attention.py). Each screen keeps its own "last looked": the page when its tab was last left, the
Mac when its menu last closed.

The words are here once; the page's INBOX_COPY and the apps' InboxCopy hold the same, word for word
(tests/test_inbox.py). A `held` card says Approve; a `reported` card never does: its words are Reply, Hear it or Dismiss.
"""

import math
import time

COPY = {
    "tagline": "One voice for all your coding agents",
    "needs_you": "Needs you",
    "working": "Working",
    "done_since": "Done since",
    "done_recent": "Done in the last 12 hours",
    "nothing_needs": "Nothing needs you.",
    "nothing_working": "No session is working.",
    "nothing_done": "Nothing has finished since then.",
    "idle": "Idle",
    "offline": "Offline",
    # what each kind of item is, in words: the card's state, never a dot
    "needs_approval": "Needs approval",
    "asks": "Asks you",
    "at_terminal": "Waiting at its terminal",
    "replied": "Replied",
    # a held card's answers
    "approve": "Approve",
    "deny": "Deny",
    # a reported card's: words back to the agent, or out of view. Never "approve".
    "reply": "Reply",
    "hear_it": "Hear it",
    "dismiss": "Dismiss",
    "not_held": "Pointe does not hold this request. A reply goes to the agent as words.",
    "its_words": "Its words",
    "changed": "That request changed. Look at it again before you answer.",
    "cut_short": "Cut short: not all of what runs is here. Approve it in its terminal, or deny it here.",
    "offline_answer": "Offline: answer it in its terminal.",
    "too_long": "Too long for the menu. Open Pointe to read all of it before you approve.",
    "finished_at": "Finished at",
    "turns_last": "turns, last at",
    "clear": "Clear",
    "open_to_answer": "Open Pointe to answer it",
    "more_below": "More below: scroll the box to read all of it before you approve.",
    "tool": "Tool",
    "read_first": "Read it first.",
    "keys": "⌘↩ approves the first request, ⌘⌫ denies it",
}

LIMIT = 50  # sessions listed under "Done since"; more is a briefing's work


def view(reader, since: float, now: float | None = None) -> dict:
    """What finished since `since`: one entry per session (and machine), newest first, with how many turns it finished
    and when the first and the last of them were. Names and times only, never what the session said: a `done` event
    keeps nothing else. A `since` that is not a number, or is in the future, reads as now."""
    now = time.time() if now is None else now
    since = since if isinstance(since, (int, float)) and math.isfinite(since) and since <= now else now
    groups: dict[tuple[str, str], dict] = {}
    for e in reader.done_since(since):
        key = (str(e.get("session") or ""), str(e.get("machine") or ""))
        at = float(e.get("at") or 0)
        g = groups.setdefault(key, {"session": key[0], "machine": key[1], "source": str(e.get("source") or ""),
                                    "turns": 0, "first_at": at, "last_at": at})
        g["turns"] += 1
        g["first_at"], g["last_at"] = min(g["first_at"], at), max(g["last_at"], at)
    done = sorted(groups.values(), key=lambda g: -g["last_at"])[:LIMIT]
    return {"since": since, "done": done, "epoch": reader.epoch, "seq": reader.seq}
