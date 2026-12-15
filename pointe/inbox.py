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

from __future__ import annotations  # `pointe inbox` imports this on macOS's own python3 (3.9)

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
    "tells": "Tells you",  # an agent's message through pointe mcp (asks.py)
    # a held card's answers
    "approve": "Approve",
    "deny": "Deny",
    # a reported card's: words back to the agent, or out of view. Never "approve".
    "reply": "Reply",
    "hear_it": "Hear it",
    "dismiss": "Dismiss",
    "not_held": "Pointe does not hold this request. A reply goes to the agent as words.",
    "its_words": "Its words",
    "changed": "The request changed. Review it again.",
    "cut_short": "Cut short: not all of what runs is here. Approve it in its terminal, or deny it here.",
    "masked": "Part of this request is hidden because it looks like a secret. Approve it in its terminal, or deny it here.",
    "tap_only": "Approve by tap: this request can change files Pointe can't show here.",
    "offline_answer": "Offline: answer it in its terminal.",
    "too_long": "Too long for the menu. Open Pointe to read all of it before you approve.",
    "finished_at": "Finished at",
    "turns_last": "turns, last at",
    "stopped_at": "Stopped on an error at",
    "clear": "Clear",
    "open_to_answer": "Open Pointe to answer it",
    "more_below": "More below: scroll the box to read all of it before you approve.",
    "tool": "Tool",
    "read_first": "Read it first.",
    "keys": "⌘↩ approves the first request, ⌘⌫ denies it",
}
HIDDEN = COPY["masked"]

LIMIT = 50  # sessions listed under "Done since"; more is a briefing's work


def view(reader, since: float, now: float | None = None) -> dict:
    """What finished since `since`: one entry per session (and machine), newest first, with how many turns it finished
    and when the first and the last of them were. Names, ids and times only, never what the session said: a `done` event
    keeps nothing else. A `since` that is not a number, or is in the future, reads as now."""
    now = time.time() if now is None else now
    since = since if isinstance(since, (int, float)) and math.isfinite(since) and since <= now else now
    groups: dict[tuple[str, str], dict] = {}
    for e in reader.done_since(since):
        # By the session's id: a new session under a departed one's name has a row of its own. A `done` written
        # before events named the id has none: its name stands in.
        sid, name = str(e.get("session_id") or ""), str(e.get("session") or "")
        key = (sid or f"name:{name}", str(e.get("machine") or ""))
        at = float(e.get("at") or 0)
        g = groups.setdefault(key, {"session": name, "session_id": sid, "machine": key[1],
                                    "source": str(e.get("source") or ""), "turns": 0, "first_at": at, "last_at": at})
        g["turns"] += 1
        g["first_at"], g["last_at"] = min(g["first_at"], at), max(g["last_at"], at)
    done = sorted(groups.values(), key=lambda g: -g["last_at"])[:LIMIT]
    return {"since": since, "done": done, "epoch": reader.epoch, "seq": reader.seq}


def failed(ends: list[dict], since: float, named: dict[str, str], sessions: dict, now: float | None = None) -> list[dict]:
    """Whose turn stopped on an error since `since`: one row per session, newest first, with how many times and when
    last. `ends`: the failed turn ends kept (since.Ends), which name a session only by its id; `named`: the name each id
    had, also of one that left; `sessions`: the registry's, by id. An end whose session has no name left is not shown."""
    now = time.time() if now is None else now
    since = since if isinstance(since, (int, float)) and math.isfinite(since) and since <= now else now
    rows: dict[str, dict] = {}
    for e in ends:
        sid, at = e["session_id"], float(e["at"])
        live = sessions.get(sid)
        name = live.name if live else named.get(sid)
        if at < since or not name:
            continue
        row = rows.setdefault(sid, {"session": name, "session_id": sid, "machine": (live.machine or "") if live else "",
                                    "turns": 0, "last_at": at})
        row["turns"] += 1
        row["last_at"] = max(row["last_at"], at)
    return sorted(rows.values(), key=lambda r: -r["last_at"])[:LIMIT]


def needs(entries: list[dict], sessions, *, working, online, asked_first) -> dict:
    """"Needs you" and "Working" as `pointe inbox` prints them (inbox_cli.py). `entries`: the live status entries
    (`daemon._attention()`), each carrying its `item`, `trust` and `action_digest`; `sessions`: the registry's.
    A held entry names the exact request and whether it can be approved or denied from here; a reported one never can.
    Numbered from 1, oldest first: `pointe approve <n>`."""
    by_id = {s.id: s for s in sessions}  # never by name: a name is free again once its session leaves
    rows = []
    for e in sorted(entries, key=lambda e: e.get("at") or 0):
        if not e.get("item"):
            continue  # not in the store (an entry it could not open): nothing an answer could name
        s = by_id.get(e.get("session_id") or "")
        row = {"kind": e["kind"], "trust": e["trust"], "item": e["item"], "action_digest": e["action_digest"],
               "session": e.get("session") or "", "title": e.get("title") or "", "at": e.get("at")}
        if e["trust"] == "held" and s is not None and s.permission_id == e.get("request_id"):
            first = asked_first(s) if s.machine else None  # at its own machine the owner's tap always counts
            row.update(request_id=s.permission_id, request=s.permission_full, note=s.permission_note,
                       can_deny=online(s) and not first,
                       can_approve=online(s) and not first and not s.permission_truncated and not s.permission_masked,
                       why=(COPY["offline_answer"] if not online(s) else
                            f"{first['name']} is asked first. You can answer in a moment." if first else
                            HIDDEN if s.permission_masked else COPY["cut_short"] if s.permission_truncated else ""))
        else:
            row.update(words=e.get("text") or e.get("body") or "", can_approve=False, can_deny=False)
            if isinstance(e.get("ask"), dict):  # an agent through pointe mcp: its own words, shown quoted
                row.update(question=str(e["ask"].get("question") or ""), notice=e["ask"].get("notice") is True)
        rows.append(row)
    for n, row in enumerate(rows, 1):
        row["n"] = n
    waiting = {row["session"] for row in rows}
    return {"needs_you": rows, "working": [{"session": s.name} for s in sessions if working(s) and s.name not in waiting]}
