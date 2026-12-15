"""A command on the list of risky.py waits for the user's yes: the half that runs in the daemon.

The session's hook (risky_hook.py) posts the command here and keeps the connection open. It is held as any permission
request is, with the same card, read-out, alerts and checks of a yes, and these differences: it waits 12 hours whether or
not a screen is live, because no prompt in the terminal stands behind it; only an answer, a stop or the hook's end ends it; the
read-out, the page's cards and `pointe inbox` say why it is asked (inbox.risky_why; the Mac and iPhone apps' cards do not
yet); only the owner is asked; and a yes is for this one command, never the session.

The reply names the request and the command it was given for. The hook runs the command only when both are its own.
"""

import time

from fastapi import HTTPException, Request

from pointe import attention, nightshift, presence, risky, risky_hook

STOPPED = "it was stopped in its terminal"
TURN_STOPPED = "you stopped its turn"
SAME_STEP_SECS = 5.0  # the stop hook and this one start together: how much later this one's request may come
SAME_RUN_SECS = 60.0
_HEBREW = {  # each reason of risky.py, as the Hebrew read-out says it
    risky.OUTSIDE: "זה מוחק קבצים מחוץ לפרויקט", risky.WHOLE: "זה מוחק את כל הפרויקט", risky.HISTORY: "זה מוחק את היסטוריית ה-Git של הפרויקט",
    risky.REMOTE: "זה משכתב או מוחק ענף בשרת המרוחק", risky.DISCARDS: "זה מוחק עבודה שלא נשמרה ב-commit", risky.PUBLISHES: "זה מפרסם חבילה",
    risky.GITHUB: "זה מוחק ב-GitHub", risky.LIVE: "זה משנה או מוחק תשתית פעילה", risky.ADMIN: "זה רץ בהרשאות מנהל",
    risky.DISK: "זה מוחק דיסק", risky.SCRIPT: "זה מריץ סקריפט מהאינטרנט", risky.UNREAD: "לא הצלחתי לבדוק את הפקודה"}
_YES: dict[str, tuple[str, float]] = {}  # session id: the command its last yes was for, and when


def spoken(reason: str, hebrew: bool) -> str:
    """The words before the read-out of a risky request: one utterance with it, so the yes window stays its own."""
    return f"בטוח? {_HEBREW[reason]}. " if hebrew else f"Are you sure? It {reason}. "


def confirmed(session, tool_name: str, tool_input: dict, cwd: str | None, mode: str | None) -> bool:
    """Claude Code's own prompt for the command the user just said yes to: it asks about a few (`rm -rf ~`) in every mode,
    after its hooks. Answered with that yes, once; every later run of the command passes the hook first. In a session
    that was since switched to a mode that asks, its prompt is a new question."""
    digest, at = _YES.pop(session.id, ("", 0.0))
    return tool_name == "Bash" and (mode or risky_hook.SKIPS) == risky_hook.SKIPS and time.time() - at < SAME_RUN_SECS \
        and digest == risky_hook.digest(str(tool_input.get("command")), cwd or "")


def _turn_stopped(session) -> bool:
    """The user said stop. It lands at the agent's next step, and Claude Code waits for every hook of a step: a command
    still held here would keep the turn open until it is answered."""
    return session.stop_asked_at is not None or time.time() - session.stop_landed_at < SAME_STEP_SECS


def _id(store, session, asked: str) -> str:
    """The hook's own id for the request, so that asking again after a restart shows the same one; another when the
    store has closed that one."""
    item = store.find(attention.permission_key(session.id, asked))
    return asked if item is None or item.waiting() or item.state == "expired" else f"{asked}-{int(time.time())}"


def install(app, deps) -> None:
    """`POST /voice/risky-hook`, for the hook alone. `deps`: auth, find (a session by its id), hold
    (daemon.hold_permission), store (the attention items) and stopping (the server waits for this request to end before it
    stops), the daemon's, looked up at each call."""

    @app.post(risky_hook.ROUTE)
    async def risky_hook_route(request: Request):
        deps.auth(request.headers.get("authorization"))
        try:
            p = await request.json()
            asked, cwd, tool_input = p["id"], p.get("cwd") or "", p["tool_input"]
            command, risk = tool_input["command"], p["risk"]
            if not all(isinstance(x, str) for x in (asked, cwd, command)) or not asked.isalnum() or p["tool_name"] not in risky_hook.TOOLS:
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(status_code=400, detail="not a command that waits for a yes") from None
        digest = risky_hook.digest(command, cwd)  # of what is shown here, not what the hook says it sent
        session = deps.find(p.get("session_id"))
        if session is None:  # it left the voice: no screen shows it
            return {"id": asked, "digest": digest, "verdict": None, "left": True}

        async with presence.connection(request) as left:
            async def gone() -> str | bool:
                if await left() or deps.stopping():
                    return STOPPED
                return TURN_STOPPED if _turn_stopped(session) else False

            verdict = await deps.hold(session, "Bash", tool_input, gone, deadline_secs=nightshift.PARK_SECS, run_in=cwd or None,
                                      risk=risk if risk in risky.REASONS else risky.UNREAD,
                                      request_id=_id(deps.store(), session, asked))
        if verdict is None and deps.stopping():
            raise HTTPException(status_code=503, detail="Pointe is stopping: the hook asks the next one")
        if verdict == "allow":
            _YES[session.id] = (digest, time.time())
        return {"id": asked, "digest": digest, "verdict": verdict}
