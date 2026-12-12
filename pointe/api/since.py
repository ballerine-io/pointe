"""The routes of continuity (since.py, receipt.py). The daemon's LocalAuth guards them as every route.

    GET  /voice/since           the home block (since.home)
    GET  /voice/receipt         the morning receipt: the card, and its counts-only share and sink forms
    POST /voice/since/loops     {id, close: done|not_mine}: a screen closes an open loop

Closing a loop only hides a reminder: it approves nothing and sends nothing, so the daemon's token may do it too.
"""

from dataclasses import dataclass
from typing import Awaitable, Callable

from pointe import receipt
from pointe import since

MAX_ID = 64


@dataclass
class Deps:
    block: Callable[[], Awaitable[dict]]  # built off the event loop: it reads the call files
    closed: Callable[[], since.Closed]
    memory: Callable[[float], dict]  # receipt.from_memory of the daemon's store, from a time: {focus, ended, goals}
    clock: Callable[[], float]


def install(app, deps: Deps) -> None:
    from fastapi import HTTPException, Request

    @app.get("/voice/since")
    async def since_route():
        block = await deps.block()
        return {**since.home(block), "text": since.written(block)}

    @app.get("/voice/receipt")
    async def receipt_route():
        block = await deps.block()
        c = receipt.card(block, **deps.memory(block["since_at"]), now=deps.clock())
        return {"card": c, "hear": receipt.hear(c), "share": receipt.share(c), "sink": receipt.sink(c)}

    @app.post("/voice/since/loops")
    async def close_loop(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if (not isinstance(body, dict) or not isinstance(body.get("id"), str) or not 0 < len(body["id"]) <= MAX_ID
                or body.get("close") not in since.CLOSES):
            raise HTTPException(status_code=400, detail=f"id and close ({' or '.join(since.CLOSES)}) are required")
        deps.closed().close(body["id"], body["close"], deps.clock())
        return {"closed": body["id"]}
