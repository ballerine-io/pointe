"""GET /voice/history: the conversation as it was about some sessions, older pages first asked for by the screens
(pointe/history.py has the rules). In daemon.py:

    api.history.install(app, api.history.Host(turns=..., calls=STATE_DIR / "calls", ...))

    GET /voice/history?sessions=<id>,<id>&before=<cursor>&limit=30   a page, oldest first, and the cursor before it
    GET /voice/history?entry=<key>                                    one entry whole (Show all)

The live tail stays in the status (`talk`, the last 12 turns with `about` and `at`); a screen filters it itself and
asks here only for what is older. `sessions` takes ids or registered names; with none, the conversation alone.

Who may read it: the callers of /voice/status (the page, the Mac app, the phone app's key, the daemon's token).
Nothing new is readable: the conversation is in the status and the call records, and a session's own words are on the
page through its reports and its inbox. A session's own words (`who` agent or terminal) leave the Mac only with Show on
phone on (`may_show`), as Show while it says does. Every text is masked.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from fastapi import HTTPException, Request

from pointe import history


@dataclass
class Host:
    turns: Callable[[], list]  # the turns kept in memory (history.Turns.all)
    resolve: Callable[[int], list[str]]  # a turn's id -> its `about` (history.Turns.about)
    calls: Callable[[], Path]  # the call records' folder (callrecord.py)
    sessions: Callable[[], list]  # the sessions on the voice and those that left, for names and their own records
    records: Callable[[object, float | None, int], tuple[list[dict], float | None]]  # sessions.history_scan
    record_at: Callable[[object, int], dict | None]  # sessions.history_entry_at
    may_show: Callable[[Request], bool]  # a session's own words may go to this screen
    mask: Callable[[str], str]
    labels: Callable[[], dict] = dict  # each live session's id -> its label for the screens (pointe/labels.py)


def _agent(e: dict, session) -> history.Entry:
    return history.Entry(f"r:{session.id}:{int(e['offset'])}", float(e["at"]), e["who"], e["text"], [session.id],
                         "terminal" if e["who"] == "terminal" else "report", session=session.name)


def install(app, host: Host) -> None:
    def one(key: str, show: bool, turns: list, resolved: dict, everyone: dict, ids_of) -> history.Entry | None:
        kind, _, rest = key.partition(":")
        if kind == "c":
            return next((e for e in history.from_turns(turns, resolved.get) if e.key == key), None)
        if kind == "f":
            name = rest.rsplit(":", 1)[0]
            if not history.CALL_FILE.match(name):
                return None
            return next((e for e in history.from_call(host.calls() / name, ids_of) if e.key == key), None)
        if kind == "r" and show:
            sid, _, offset = rest.rpartition(":")
            session = everyone.get(sid)
            if session is None or not offset.isdigit():
                return None
            found = host.record_at(session, int(offset))
            return _agent(found, session) if found else None
        return None

    @app.get("/voice/history")
    async def history_route(request: Request, sessions: str = "", before: str = "", limit: int = history.PAGE,
                            entry: str = ""):
        """Read in a thread: up to the call records' 200 MB and a session's record are read from disk."""
        show = host.may_show(request)
        turns = list(host.turns())  # taken here, on the loop that changes them
        resolved = {t.id: host.resolve(t.id) for t in turns}
        everyone = {s.id: s for s in host.sessions()}
        tags = host.labels()  # here, on the loop: a label is made, and saved, the first time it is asked for
        return await asyncio.to_thread(read, sessions, before, limit, entry, show, turns, resolved, everyone, tags)

    def read(sessions: str, before: str, limit: int, entry: str, show: bool, turns: list, resolved: dict,
             everyone: dict, tags: dict) -> dict:
        by_name_all = {s.name: i for i, s in everyone.items()}

        def ids_of(names: list) -> list[str]:
            return [by_name_all[n] for n in names if isinstance(n, str) and n in by_name_all]

        names = {i: s.name for i, s in everyone.items()}
        if entry:
            found = one(entry[:300], show, turns, resolved, everyone, ids_of)
            if found is None:
                raise HTTPException(status_code=404, detail="no such entry")
            return {"entry": found.view(host.mask, names, whole=True, labels=tags)}
        by_name = {s.name: i for i, s in everyone.items()}
        ids = {by_name.get(x, x) for x in (p.strip() for p in sessions.split(",")) if x}
        cut = history.parse_cursor(before) if before else None
        if before and cut is None:
            raise HTTPException(status_code=400, detail="before must be a cursor this route gave")
        limit = max(1, min(int(limit), history.MAX_PAGE))
        kept = history.from_turns(turns, resolved.get)
        oldest = min((e.at for e in kept), default=float("inf"))
        entries = [e for e in kept if history.matches(e, ids)]
        older = 0
        for path in history.call_files(host.calls()):
            found = [e for e in history.from_call(path, ids_of) if e.at < oldest and history.matches(e, ids)
                     and (cut is None or (e.at, e.key) < cut)]
            entries += found
            older += len(found)
            if older > limit:
                break  # the files are newest first: an older one has nothing for this page
        floor = None  # a session's record was read only back to here: this page stops there, the next reads on
        if show:
            for sid in ids & set(everyone):
                session = everyone[sid]
                got, stopped = host.records(session, cut[0] if cut else None, limit + 1)
                entries += [_agent(e, session) for e in got]
                floor = stopped if stopped is not None and (floor is None or stopped > floor) else floor
        if floor is not None:
            entries = [e for e in entries if e.at >= floor]
        shown, nxt = history.page(history.fold(sorted(entries, key=lambda e: (e.at, e.key))), cut, limit)
        if floor is not None and nxt is None:
            nxt = f"{floor!r}|"  # nothing shown below it yet: the next page reads the record on from there
        return {"entries": [e.view(host.mask, names, labels=tags) for e in shown], "before": nxt}
