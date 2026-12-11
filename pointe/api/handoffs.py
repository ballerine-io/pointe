"""The routes of tell (pointe/handoffs.py) and of the "Send this to" card (docs/features/handoffs.md). In daemon.py:

    api.handoffs.install(app, api.handoffs.Host(handoffs=HANDOFFS, page_key=PAGE_KEY, ...))

    GET  /voice/handoffs           what is watched (`watching`; `armed` for older apps), what a command line proposed, the
                                   outcomes not dismissed
    GET  /voice/handoffs/codes     each proposal's one-time code: a screen; the phone, only a voice's proposals
    POST /voice/handoffs/tell      {id} or {session}: a screen arms at once; the daemon's token alone only proposes
    POST /voice/handoffs/confirm   {id, code}: a screen confirms a proposal; the phone, a voice's
    POST /voice/handoffs/drop      {id}: a proposal is taken away; over the TLS listener, only a voice's, by the phone
    POST /voice/handoffs/cancel    {id} or {session}: stop watching; not from a screen, the inbox says so
    GET  /voice/relay/card         ?source=: the whole reply that would go, what code found in it, and its digest
    POST /voice/relay/send         {source, target, digest}: a screen sends what the card showed, through the relay

A session is named by its id (what the screens send) or by its registered name, which is unique (sessions.Registry.add):
never by the name Pointe says it by, which two sessions in one folder can share.

Who may do what (SECURITY.md, "Handoffs"). A request with only the daemon's token (`pointe watch`, `curl`, an agent's
shell) may read, propose, drop and cancel: none of those makes Pointe watch or send anything. Arming, confirming and
sending need a screen: the page on this machine (its cookie) or the Mac app (its per-request proof, which LocalAuth
checked). Both are speed bumps against code running as the user, which can read the page key; the Mac app and the page
are the only screens for it. Nothing else here answers over the TLS listener. The phone app (its key, guards marks the
request) confirms or drops only a proposal a voice on a call made (the voice lock off), which the status lists for its
call screen: a program with the daemon's token cannot make one, and the phone never reads the list of watches.
"""

import hmac
from dataclasses import dataclass
from typing import Awaitable, Callable

import agent_relay
import follow
import handoffs as store

MAX_NAME = 200
CHANGED = "That reply changed since it was shown. Look at it again before you send it."
NO_REPLY = "That session has no finished reply to pass on yet."
TOO_MANY_HOPS = "That reply has already been passed between agents three times. Tell the other session in your own words."
SENDING = "That reply is on its way already."
UNSURE = "Pointe cannot be sure that turn ended, so it sends nothing from it. Read it in the session instead."


def screen_of(request, page_key: str) -> str | None:
    """The screen a request came from: the page on this machine ("page", its cookie) or the Mac app ("mac", its
    per-request proof, which LocalAuth checked). None for the daemon's token alone, a phone, or the TLS listener.
    The same rule as memory's routes (api/memory.py)."""
    from guards import LOCAL_COOKIE
    from remote import Remote

    state = request.scope.get("state", {})
    if Remote.on_tls_listener(request.scope) or state.get("pointe_phone"):
        return None
    if state.get("pointe_page"):
        return "mac"
    cookie = request.cookies.get(LOCAL_COOKIE, "")
    return "page" if page_key and hmac.compare_digest(cookie.encode(), page_key.encode()) else None


@dataclass
class Host:
    handoffs: store.Handoffs
    page_key: str
    source: Callable[[str], "store.Source | None"]  # a session by its id or its registered name, as tell reads it
    made: Callable[["store.Source"], str]  # Pointe's own name for it (Source.made): what a terminal is told
    sendable: Callable[[str], bool]  # a source's reply may be sent on: its last end was certain (Handoffs.sendable)
    followable: Callable[[str], "str | None"]  # follow.followable's words for a session id, or None
    changed: Callable[[], None]  # what is watched changed: the daemon brings the follower in line
    reply: Callable[[str], "tuple[str, int] | None"]  # a session's last finished reply and its hop (agent_relay.last_final)
    relay: Callable[["store.Source", "store.Source", str, int], Awaitable[tuple[bool, str]]]  # the relay's own send
    # The voice's line for a session on another machine (source() gives None for one), or None: relays stay on one
    # machine until relays across machines are designed, and say so rather than "No such session."
    elsewhere: Callable[[str], "str | None"] = lambda ref: None
    # A session to watch, on any machine (follow.followable says which can be followed); None: `source`
    watch_source: "Callable[[str], store.Source | None] | None" = None


def install(app, host: Host) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse

    from remote import Remote

    def here(request: Request) -> bool:
        return not Remote.on_tls_listener(request.scope)

    def screen(request: Request) -> str | None:
        return screen_of(request, host.page_key)

    def phone(request: Request) -> bool:
        """The phone app, by its key (guards.LocalAuth marks it): never a screen, and only for a voice's proposals."""
        return bool(request.scope.get("state", {}).get("pointe_phone"))

    def refused(words: str = "forbidden", status: int = 403):
        return JSONResponse({"detail": words}, status_code=status)

    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return body if isinstance(body, dict) else {}

    def watched(ref: str) -> "store.Source | None":
        return (host.watch_source or host.source)(ref)

    def text_of(body: dict, key: str) -> str:
        value = body.get(key)
        return value if isinstance(value, str) and 0 < len(value) <= MAX_NAME else ""

    sending: set[str] = set()  # sources whose reply a card is sending now: a second tap is refused, not sent twice

    def ref(body: dict) -> str:
        return text_of(body, "id") or text_of(body, "session")

    def answer(result: store.Result):
        if result.kind == "refused":
            return refused(result.say, {"rate": 429, "follow": 409, "gone": 404}.get(result.why, 409))
        return JSONResponse(result.to_dict())

    @app.get("/voice/handoffs")
    async def handoffs_view(request: Request):
        return host.handoffs.view() if here(request) else refused()

    @app.get("/voice/handoffs/codes")
    async def handoffs_codes(request: Request):
        if screen(request):
            return host.handoffs.codes()
        return host.handoffs.codes(voice_only=True) if phone(request) else refused()

    @app.post("/voice/handoffs/tell")
    async def handoffs_tell(request: Request):
        if not here(request):
            return refused()
        name = ref(await body_of(request))
        if not name:
            return refused("session is required", 400)
        src = watched(name)
        if src is None and host.elsewhere(name):
            return refused(follow.CANNOT_FOLLOW, 409)
        if src is None:
            return refused(f"No session called {store.quote(store.shown_name(name))}.", 404)
        where = screen(request)
        if where is None:
            client = str(request.headers.get("x-pointe-client") or "token")
            return answer(host.handoffs.propose(src, host.followable(src.id), client=client, said=host.made(src)))
        got = host.handoffs.arm(src, where, host.followable(src.id))
        if got.kind == "watching":
            host.changed()
        return answer(got)

    @app.post("/voice/handoffs/confirm")
    async def handoffs_confirm(request: Request):
        body = await body_of(request)
        where = screen(request) or ("phone" if phone(request) and host.handoffs.by_voice(text_of(body, "id")) else None)
        if where is None:
            return refused()
        proposal = next((p for p in host.handoffs.proposals if p["id"] == text_of(body, "id")), None)
        src = watched(proposal["source"]) if proposal else None
        try:
            got = host.handoffs.confirm(text_of(body, "id"), text_of(body, "code"), where, src,
                                        host.followable(src.id) if src else None)
        except store.Refused:
            return refused()
        if got.kind == "watching":
            host.changed()
        return answer(got)

    @app.post("/voice/handoffs/drop")
    async def handoffs_drop(request: Request):
        pid = text_of(await body_of(request), "id")
        if not here(request) and not (phone(request) and host.handoffs.by_voice(pid)):
            return refused()
        return {"dropped": pid} if host.handoffs.drop(pid) else refused("No such proposal.", 404)

    @app.post("/voice/handoffs/cancel")
    async def handoffs_cancel(request: Request):
        if not here(request):
            return refused()
        body = await body_of(request)
        which = text_of(body, "id")
        src = watched(which or text_of(body, "session"))
        which = which or (src.id if src is not None else "")
        on_screen = screen(request) is not None
        said = host.made(src) if src is not None else None  # its answer is Pointe's own name, wherever it is read
        got = host.handoffs.cancel(which, screen=on_screen, said=said) if which else \
            store.Result("refused", store.words("not_armed"), why="gone")
        if got.kind == "canceled":
            host.changed()
        return answer(got)

    @app.get("/voice/relay/card")
    async def relay_card(request: Request, source: str = ""):
        if not here(request):
            return refused()
        src = host.source(source) if 0 < len(source) <= MAX_NAME else None
        if src is None and (line := host.elsewhere(source)):
            return refused(line, 409)
        last = host.reply(src.id) if src else None
        if last is None:
            return refused(NO_REPLY, 404)
        text, depth = last
        clean, hidden = agent_relay.strip_hidden(text)
        return {"source": src.shown, "source_id": src.id, "text": clean[:agent_relay.MAX_CHARS],
                "cut": max(0, len(clean) - agent_relay.MAX_CHARS), "hidden": hidden, "depth": depth,
                "sendable": bool(host.sendable(src.id)),
                "describe": agent_relay.describe(text)["line"], "digest": agent_relay.card_digest(src.id, text, depth)}

    @app.post("/voice/relay/send")
    async def relay_send(request: Request):
        """Send this to X: what the card showed, from a screen, through the relay's own path (the frame, the hop, the
        same-text guard). A reply that is no longer the one the card showed is refused."""
        if screen(request) is None:
            return refused()
        body = await body_of(request)
        refs = text_of(body, "source"), text_of(body, "target")
        src, target = (host.source(r) for r in refs)
        if src is None or target is None:
            line = next((line for r in refs if r and (line := host.elsewhere(r))), None)
            return refused(line, 409) if line else refused("No such session.", 404)
        if src.id == target.id:
            return refused("A reply is not sent back to its own session.", 409)
        last = host.reply(src.id)
        if last is None:
            return refused(NO_REPLY, 409)
        text, depth = last
        digest = body.get("digest") if isinstance(body.get("digest"), str) else ""
        if not hmac.compare_digest(digest.encode(), agent_relay.card_digest(src.id, text, depth).encode()):
            return refused(CHANGED, 409)
        if depth >= agent_relay.MAX_HOPS:
            return refused(TOO_MANY_HOPS, 409)
        if not host.sendable(src.id):  # follow's gate: only an end its harness reported itself lets a reply go on
            return refused(UNSURE, 409)
        if src.id in sending:
            return refused(SENDING, 409)
        sending.add(src.id)
        try:
            ok, said = await host.relay(src, target, text, depth)
        finally:
            sending.discard(src.id)
        return {"sent": True, "say": said} if ok else refused(said, 409)
