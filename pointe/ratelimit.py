"""Write limits per client and route, on both listeners.

One token bucket per (client, method and path): CAPACITY writes, refilled at CAPACITY a WINDOW. Reads are never
counted: the page asks for the status several times a second. The client is the secret that passed LocalAuth
(`pointe_client` in the scope's state, guards.py): `token` for every script, hook and agent on this machine (they share
the daemon's token, so a limit is per route, never global: one flooding a route cannot block another), `page`, `mac`,
`phone:<id>`, `node:<address>`, `remote` for a paired browser. A request with none (the open health route) is not
counted; one with no secret was refused before it got here.

Three classes of write route:
- NEW: memory, watches (handoffs), relays, side chats, continuity's loops, the sessions in focus and the Sessions
  manager's Keep quiet and Forget, and any `/api/v1/` route. Past CAPACITY a minute the
  answer is 429, with Retry-After and one sentence a command line can print.
- NEVER: an approval, a revoke, a hang-up, a skip: these must always work, above all under a call. The pairing routes
  keep their own per-address bucket (hub_nodes.Invites).
- OLD: every other route Pointe had before limits. A backstop of BACKSTOP a minute that only logs, until a log shows
  what real clients send.

Buckets live in memory, at most MAX_KEYS (the oldest dropped); a restart empties them. A refusal is logged once per
key a minute, never with the body. tests/test_ratelimit.py holds every write route of the daemon to one class."""

import json
import math
import time
from collections import OrderedDict

from loguru import logger

CAPACITY = 30
WINDOW = 60.0
BACKSTOP = 120
MAX_KEYS = 4096
MAX_PATH = 200  # of a path in a key: a long made-up path costs no more memory than a real one
WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})

NEW_PREFIXES = ("/voice/memory/", "/voice/handoffs/", "/api/v1/")
NEW = frozenset({"/voice/relay/send", "/voice/since/loops", "/voice/focus", "/voice/quiet", "/voice/forget", "/voice/side-chat"})
NEVER = frozenset({"/voice/permission-hook", "/voice/risky-hook", "/voice/permission", "/voice/approve", "/voice/scoped-yes/revoke",
                   "/voice/hung-up", "/voice/disconnect", "/voice/skip",
                   "/voice/node/pair", "/voice/phone/pair", "/voice/host/pair", "/voice/enroll"})
OLD = frozenset({
    "/voice/dictionary", "/voice/add-sessions", "/voice/agents", "/voice/agents/{name}", "/voice/agents/seen",
    "/voice/agents/{name}/profile",
    "/voice/agents/{name}/replies", "/voice/ask", "/voice/ask/answer", "/voice/ask/{ask_id}/cancel", "/voice/attention",
    "/voice/briefings", "/voice/briefings/schedule", "/voice/challenge", "/voice/conflicts", "/voice/correct",
    "/voice/direct", "/voice/drive", "/voice/dump", "/voice/fleets", "/voice/held", "/voice/hub/invite",
    "/voice/hub/revoke", "/voice/key", "/voice/link/allow", "/voice/link/deny", "/voice/listen", "/voice/machines/add",
    "/voice/meeting", "/voice/mode", "/voice/new-session", "/voice/night-shift", "/voice/notes", "/voice/page-event",
    "/voice/people/grant", "/voice/people/invite", "/voice/people/remove", "/voice/people/settings",
    "/voice/phone/invite", "/voice/phone/unpair", "/voice/polish", "/voice/prefs", "/voice/presence", "/voice/read",
    "/voice/reading", "/voice/recheck", "/voice/register", "/voice/rename", "/voice/say", "/voice/setup",
    "/voice/share", "/voice/sinks", "/voice/sinks/test", "/voice/switch", "/voice/talk", "/voice/voice-invite",
    "/voice/voiceprint", "/voice/voices", "/voice/voices/preview"})


def route_class(path: str) -> str:
    """never, new or old. A path in no list counts as old: the route-table test keeps every route in one."""
    if path in NEVER:
        return "never"
    if path in NEW or path.startswith(NEW_PREFIXES):
        return "new"
    return "old"


def now() -> float:
    return time.monotonic()


class Buckets:
    """Token buckets by key, each (tokens, when last filled), at most MAX_KEYS."""

    def __init__(self) -> None:
        self._held: OrderedDict[tuple, tuple[float, float]] = OrderedDict()
        self._said: dict[tuple, float] = {}

    def __len__(self) -> int:
        return len(self._held)

    def clear(self) -> None:
        self._held.clear()
        self._said.clear()

    def take(self, key: tuple, capacity: int, at: float) -> float:
        """Take one token: 0 when there was one, else the seconds until there is."""
        rate = capacity / WINDOW
        tokens, filled = self._held.pop(key, (float(capacity), at))
        tokens = min(float(capacity), tokens + (at - filled) * rate)
        wait = 0.0 if tokens >= 1.0 else (1.0 - tokens) / rate
        self._held[key] = (tokens - 1.0 if not wait else tokens, at)
        while len(self._held) > MAX_KEYS:
            self._held.popitem(last=False)
        return wait

    def first_in_a_minute(self, key: tuple, at: float) -> bool:
        """Whether a refusal on this key is the first this minute: only that one is logged."""
        if at - self._said.get(key, -WINDOW) < WINDOW:
            return False
        self._said[key] = at
        if len(self._said) > MAX_KEYS:
            self._said.pop(next(iter(self._said)))
        return True


BUCKETS = Buckets()


def refusal(wait: float) -> tuple[int, str]:
    """Retry-After in whole seconds, and the sentence said with it."""
    secs = max(1, math.ceil(wait))
    return secs, f"Too many requests to this route in a minute: try again in {secs} second{'' if secs == 1 else 's'}."


class RateLimit:
    """ASGI, inside LocalAuth and Remote.guard (a request with no secret has its 403 before any bucket is touched) and
    outside JsonPosts and the routes (a 429 reads no body and runs no handler)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in WRITES:
            return await self.app(scope, receive, send)
        client = (scope.get("state") or {}).get("pointe_client")
        path = scope.get("path", "")
        kind = route_class(path)
        if not client or kind == "never":
            return await self.app(scope, receive, send)
        key, at = (client, scope["method"], path[:MAX_PATH]), now()
        wait = BUCKETS.take((kind, *key), CAPACITY if kind == "new" else BACKSTOP, at)
        if not wait:
            return await self.app(scope, receive, send)
        if kind == "old":
            if BUCKETS.first_in_a_minute(("old", *key), at):
                logger.warning(f"rate: {client} sent more than {BACKSTOP} {scope['method']} {key[2]} in a minute "
                               "(not refused: old routes are only counted)")
            return await self.app(scope, receive, send)
        if BUCKETS.first_in_a_minute(("new", *key), at):
            logger.warning(f"rate: {client} sent more than {CAPACITY} {scope['method']} {key[2]} in a minute: 429")
        secs, words = refusal(wait)
        body = json.dumps({"detail": words}).encode()
        await send({"type": "http.response.start", "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                (b"retry-after", str(secs).encode())]})
        await send({"type": "http.response.body", "body": body})
