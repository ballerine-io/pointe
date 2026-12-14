"""Memory's routes (docs/features/memory.md). In daemon.py:

    api.memory.install(app, api.memory.Host(memory=MEMORY, page_key=PAGE_KEY, inbox_open=..., inbox_close=...,
                                            sessions=lambda: list(REGISTRY.sessions.values())))

Who may do what (SECURITY.md, "Memory"). A request with only the daemon's token (`pointe memory`, `curl`, an agent's
shell) may read, propose, forget, drop a proposal and pause: each of those adds nothing to what Pointe uses. Keeping a
line, confirming a proposal, editing, moving, resuming and erasing need a screen: the page on this machine (its cookie)
or the Mac app (its per-request proof, which LocalAuth checked). A confirm also needs the proposal's one-time code, which
only a screen is given. Both are speed bumps against code running as the user, which can read the page key; a line kept
on a screen is therefore said once by voice at the next call (memory.Memory.announce). Nothing here answers over the TLS
listener: memory is for this machine's owner, at this machine.
"""

import hmac
from dataclasses import dataclass
from typing import Callable

from pointe import memory as store
from pointe import standing


def screen_of(request, page_key: str) -> str | None:
    """The screen a request came from: the page on this machine ("page", its cookie) or the Mac app ("mac", its
    per-request proof, which LocalAuth checked). None for the daemon's token alone, a phone, or the TLS listener."""
    from pointe.guards import LOCAL_COOKIE
    from pointe.remote import Remote

    state = request.scope.get("state", {})
    if Remote.on_tls_listener(request.scope) or state.get("pointe_phone"):
        return None
    if state.get("pointe_page"):
        return "mac"
    cookie = request.cookies.get(LOCAL_COOKIE, "")
    return "page" if page_key and hmac.compare_digest(cookie.encode(), page_key.encode()) else None


@dataclass
class Host:
    memory: store.Memory
    page_key: str
    inbox_open: Callable[[str], None]  # one inbox item: "a command line proposed a memory line"
    inbox_close: Callable[[str], None]
    sessions: Callable[[], list]
    models: Callable[[], dict] = dict  # {"brain": choice, "reader": choice}: who receives the lines (standing.recipients)


def install(app, host: Host) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    from pointe.remote import Remote

    def here(request: Request) -> bool:
        return not Remote.on_tls_listener(request.scope)

    def screen(request: Request) -> str | None:
        return screen_of(request, host.page_key)

    def refused(words: str = "forbidden", status: int = 403):
        return JSONResponse({"detail": words}, status_code=status)

    def answer(result: store.Result):
        if result.kind == "refused":
            return refused(result.say, 429 if result.why == "waiting" else 404 if result.why == "gone" else 409)
        return JSONResponse(result.to_dict())

    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return body if isinstance(body, dict) else {}

    def text_of(body: dict, key: str) -> str:
        value = body.get(key)
        return value if isinstance(value, str) else ""

    def section_of(body: dict) -> str | None:
        section = body.get("section", "standing")
        return section if section in store.CAPS else None

    def scope_of(body: dict) -> tuple[str | None, float | None]:
        scope = body.get("scope") if body.get("scope") in ("today", "week") else None
        until = body.get("until")
        return scope, float(until) if isinstance(until, (int, float)) and not isinstance(until, bool) else None

    def view() -> dict:
        part = standing.memory_part(host.memory.loaded_lines())
        shown = host.memory.view()
        names = [s.name for s in host.sessions()]
        # a line about approvals carries, on the page, the sentence its keep said (waiting cards carry it from memory.py)
        shown["lines"] = [{**line, **({"note": store.PREFERENCE_NOTE} if store.about_approvals(line["text"], names) else {})}
                          for line in shown["lines"]]
        return {**shown, "sent_to": standing.recipients(host.models(), host.memory),
                "tokens": standing.tokens(part) if part else 0, "left": len(host.memory.left())}

    @app.get("/voice/memory")
    async def memory_view(request: Request):
        return view() if here(request) else refused()

    @app.get("/voice/memory/history")
    async def memory_history(request: Request):
        return {"history": host.memory.history(), "left": host.memory.left()} if here(request) else refused()

    @app.post("/voice/memory/vendor")
    async def memory_vendor(request: Request):
        """The one-time OK to send lines to a vendor that may review them (standing.NEEDS_OK): given only on a screen,
        which showed the sentence. Withdrawing it adds nothing to what Pointe sends, so the token may do that."""
        body = await body_of(request)
        vendor = text_of(body, "vendor")
        if vendor not in standing.NEEDS_OK:
            return refused("that vendor needs no OK", 400)
        if body.get("ok") is True:
            where = screen(request)
            if where is None:
                return refused()
            if host.memory.outside is not None:  # the OK lives in memory.json, which a screen must settle first
                return refused(store.words("outside"), 409)
            host.memory.allow_vendor(vendor, where=where)
        elif not here(request):
            return refused()
        else:
            host.memory.withdraw_vendor(vendor)
        return view()

    @app.get("/voice/memory/why")
    async def memory_why(request: Request, id: str = ""):
        if not here(request):
            return refused()
        why = host.memory.why(id)
        return why if why is not None else refused(store.words("gone"), 404)

    @app.get("/voice/memory/codes")
    async def memory_codes(request: Request):
        """Each waiting proposal's one-time confirm code: for a screen, which shows the text beside it."""
        return host.memory.codes() if screen(request) else refused()

    @app.post("/voice/memory/add")
    async def memory_add(request: Request):
        """A screen keeps the line at once; the token alone proposes it, with one inbox item."""
        if not here(request):
            return refused()
        body = await body_of(request)
        section = section_of(body)
        if section is None:
            return refused("section must be focus, goals or standing", 400)
        scope, until = scope_of(body)
        where = screen(request)
        if where is not None:
            replace = body.get("replace") if isinstance(body.get("replace"), str) else None
            return answer(host.memory.add(text_of(body, "text"), section, how="typed", where=where, scope=scope,
                                          until=until, sessions=host.sessions(), replace=replace))
        got = host.memory.propose(text_of(body, "text"), section, by="cli", scope=scope, until=until,
                                  sessions=host.sessions())
        if got.kind != "proposed":
            return answer(got)
        host.inbox_open(got.proposal["id"])
        return JSONResponse({"id": got.proposal["id"], "say": got.say}, status_code=202)

    @app.post("/voice/memory/confirm")
    async def memory_confirm(request: Request):
        where = screen(request)
        if where is None:
            return refused()
        body = await body_of(request)
        pid = text_of(body, "id")
        replace = body.get("replace") if isinstance(body.get("replace"), str) else None
        try:
            got = host.memory.confirm(pid, text_of(body, "code"), where=where, replace=replace, sessions=host.sessions())
        except store.Refused:
            return refused()
        if got.kind == "kept":
            host.inbox_close(pid)
        return answer(got)

    @app.post("/voice/memory/drop")
    async def memory_drop(request: Request):
        """No: a proposal is dropped. Anyone on this machine may take a proposal away."""
        if not here(request):
            return refused()
        pid = text_of(await body_of(request), "id")
        if host.memory.outside is not None:
            return refused(store.words("outside"), 409)
        if not host.memory.drop(pid):
            return refused(store.words("gone"), 404)
        host.inbox_close(pid)
        return {"dropped": pid}

    @app.post("/voice/memory/forget")
    async def memory_forget(request: Request):
        if not here(request):
            return refused()
        if host.memory.outside is not None:
            return refused(store.words("outside"), 409)
        gone = host.memory.forget(text_of(await body_of(request), "id"))
        return {"forgotten": gone.id} if gone is not None else refused(store.words("gone"), 404)

    @app.post("/voice/memory/edit")
    async def memory_edit(request: Request):
        where = screen(request)
        if where is None:
            return refused()
        body = await body_of(request)
        return answer(host.memory.edit(text_of(body, "id"), text_of(body, "text"), where=where,
                                       sessions=host.sessions()))

    @app.post("/voice/memory/move")
    async def memory_move(request: Request):
        where = screen(request)
        if where is None:
            return refused()
        body = await body_of(request)
        return answer(host.memory.move(text_of(body, "id"), text_of(body, "section"), where=where))

    @app.post("/voice/memory/pause")
    async def memory_pause(request: Request):
        if not here(request):
            return refused()
        host.memory.pause()
        return {"paused": True}

    @app.post("/voice/memory/resume")
    async def memory_resume(request: Request):
        if screen(request) is None:
            return refused()
        if not host.memory.resume():
            return refused(store.words("outside"), 409)
        return {"paused": False}

    @app.post("/voice/memory/erase")
    async def memory_erase(request: Request):
        """Erase now, from a History row: gone from both files at once. The words may also be in that call's record and
        Pointe's log: the answer says so."""
        if screen(request) is None:
            return refused()
        if not host.memory.erase(text_of(await body_of(request), "id")):
            return refused(store.words("outside"), 409)
        return {"erased": True, "say": store.words("erased")}

    @app.post("/voice/memory/erase-all")
    async def memory_erase_all(request: Request):
        """Forget everything: only with the word "forget" typed on a screen. Never by voice."""
        if screen(request) is None:
            return refused()
        if text_of(await body_of(request), "word").strip().lower() != "forget":
            return refused('type the word "forget" to erase all of memory', 400)
        for proposal in host.memory.proposals:
            host.inbox_close(proposal["id"])
        host.memory.erase_all()
        return {"erased": True}

    @app.post("/voice/memory/outside")
    async def memory_outside(request: Request):
        """After a change outside Pointe: keep what the file says now, or go back to what the history says; OK when the
        change touched only the history (the view's `actions` says which)."""
        where = screen(request)
        if where is None:
            return refused()
        action = text_of(await body_of(request), "action")
        if action == "keep":
            host.memory.accept_outside(where=where)
        elif action == "restore":
            host.memory.restore()
        elif action == "ok":  # a change that changed no line: the history is chained again
            try:
                host.memory.repair()
            except ValueError:
                return refused(store.words("outside"), 409)
        else:
            return refused("action must be keep, restore or ok", 400)
        return view()
