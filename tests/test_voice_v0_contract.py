"""`/voice/*` is frozen as v0 (docs/api/voice-v0.md): the iPhone app, the Mac app, the page, the CLI and the hooks were
built against docs/api/voice-v0.json, which tools/voice_v0.py writes from the code. A route, parameter, body key or
status key that goes or changes breaks a client in the field and fails here; one that is only new fails here too, until
it is recorded with `tools/voice_v0.py --write`."""

import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, Request

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "tools"), str(ROOT / "pointe")]
import voice_v0  # noqa: E402


def test_the_code_has_the_frozen_v0_shape():
    """The daemon imported fresh, against a throwaway state folder, as `tools/voice_v0.py` reads it."""
    got = subprocess.run([sys.executable, str(ROOT / "tools" / "voice_v0.py")], capture_output=True, text=True, timeout=300)
    lines = [line for line in got.stdout.splitlines() if line.startswith(("breaks v0:", "new, not recorded:"))]
    assert got.returncode == 0, (
        "the /voice API differs from docs/api/voice-v0.json. A 'breaks v0' line breaks apps already installed: keep the "
        "old shape (add a route or an optional key instead). Only 'new' lines: record them with "
        "`uv run --locked python tools/voice_v0.py --write`.\n" + "\n".join(lines or [got.stdout[-2000:], got.stderr[-2000:]]))


def _app(words: bool = False, path: str = "/voice/say", required: bool = False) -> FastAPI:
    """A /voice/say as v0 has it (reads "text", client_id optional), or changed one way."""
    app = FastAPI()
    if required:
        @app.post(path)
        async def say(request: Request, client_id: str):
            return (await request.json()).get("text")
    elif words:
        @app.post(path)
        async def say(request: Request, client_id: str | None = None):
            body = await request.json()
            return body["words"]
    else:
        @app.post(path)
        async def say(request: Request, client_id: str | None = None):
            body = await request.json()
            return body.get("text")

    @app.get("/voice/status")
    async def status():
        return {}

    return app


def _schema(app: FastAPI, status: list[str] = ("active", "sessions")) -> dict:
    return {"version": "v0", "status_keys": list(status), "routes": voice_v0.routes(app)}


def test_the_shape_read_from_a_route():
    route = next(r for r in voice_v0.routes(_app()) if r["path"] == "/voice/say")
    assert route == {"method": "POST", "path": "/voice/say", "path_params": [], "query": {"client_id": {"required": False}},
                     "headers": {}, "body": {}, "body_keys": ["text"]}


def test_what_breaks_a_client_and_what_is_only_new():
    frozen = _schema(_app())
    assert voice_v0.differences(frozen, _schema(_app())) == ([], [])
    breaks, new = voice_v0.differences(frozen, _schema(_app(path="/voice/speak")))
    assert breaks == ["POST /voice/say: gone"] and new == ["POST /voice/speak: new route"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(words=True)))
    assert breaks == ["POST /voice/say: body key text no longer read"] and new == ["POST /voice/say: body key words read"]
    breaks, _ = voice_v0.differences(frozen, _schema(_app(required=True)))
    assert breaks == ["POST /voice/say: query parameter client_id is now required"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(), status=["sessions", "inbox"]))
    assert breaks == ["GET /voice/status: key active gone"] and new == ["GET /voice/status: key inbox new"]


def test_a_body_handed_to_a_helper_is_read_there():
    """/voice/register hands its body to _join; the keys _join reads are the route's."""
    import json

    frozen = json.loads((ROOT / "docs" / "api" / "voice-v0.json").read_text())
    register = next(r for r in frozen["routes"] if r["path"] == "/voice/register")
    assert {"id", "name"} <= set(register["body_keys"]), register
    assert len(frozen["routes"]) >= 80 and "sessions" in frozen["status_keys"]
