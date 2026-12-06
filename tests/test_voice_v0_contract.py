"""`/voice/*` is frozen as v0 (docs/api/voice-v0.md): the iPhone app, the Mac app, the page, the CLI and the hooks were
built against docs/api/voice-v0.json, which tools/voice_v0.py writes from the code. A route, parameter, body key, status
key or call message key that goes or changes breaks a client in the field and fails here, as does a body key or
parameter that becomes required or a status value of another type; one that is only new fails here too, until it is
recorded with `tools/voice_v0.py --write` (which refuses while anything breaks)."""

import json
import re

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


def _app(words: bool = False, path: str = "/voice/say", required: bool = False, needs: bool = False) -> FastAPI:
    """A /voice/say as v0 has it (reads "text", client_id optional), or changed one way."""
    app = FastAPI()
    if needs:
        @app.post(path)
        async def say(request: Request, client_id: str | None = None):
            body = await request.json()
            return body.get("text"), body["voice"]  # a new key, required
    elif required:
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


STATUS = {"active": "string", "sessions": "list", "phone": "null"}
MESSAGES = {"ping": ["heard_ms", "id", "rtt_ms"], "duck": ["gain"]}


def _schema(app: FastAPI, status: dict = STATUS, messages: dict = MESSAGES) -> dict:
    return {"version": "v0", "status": dict(status), "messages": dict(messages), "routes": voice_v0.routes(app)}


def test_the_shape_read_from_a_route():
    route = next(r for r in voice_v0.routes(_app()) if r["path"] == "/voice/say")
    assert route == {"method": "POST", "path": "/voice/say", "path_params": [], "query": {"client_id": {"required": False}},
                     "headers": {}, "body": {}, "body_keys": {"text": {"required": False}}}
    route = next(r for r in voice_v0.routes(_app(needs=True)) if r["path"] == "/voice/say")
    assert route["body_keys"] == {"text": {"required": False}, "voice": {"required": True}}


def test_what_breaks_a_client_and_what_is_only_new():
    frozen = _schema(_app())
    assert voice_v0.differences(frozen, _schema(_app())) == ([], [])
    breaks, new = voice_v0.differences(frozen, _schema(_app(path="/voice/speak")))
    assert breaks == ["POST /voice/say: gone"] and new == ["POST /voice/speak: new route"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(words=True)))
    assert breaks == ["POST /voice/say: body key text no longer read", "POST /voice/say: body key words read, required"]
    assert new == []
    breaks, _ = voice_v0.differences(frozen, _schema(_app(required=True)))
    assert breaks == ["POST /voice/say: query parameter client_id is now required"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(needs=True)))
    assert breaks == ["POST /voice/say: body key voice read, required"] and new == []
    breaks, new = voice_v0.differences(frozen, _schema(_app(), status={"sessions": "list", "phone": "null", "inbox": "list"}))
    assert breaks == ["GET /voice/status: key active gone"] and new == ["GET /voice/status: key inbox new"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(), status={**STATUS, "sessions": "object", "phone": "object"}))
    assert breaks == ["GET /voice/status: key sessions is object, was list"]
    assert new == ["GET /voice/status: key phone is object, was null"]
    breaks, new = voice_v0.differences(frozen, _schema(_app(), messages={"ping": ["id", "rtt_ms"], "phase": ["name"]}))
    assert breaks == ["call message duck: no longer sent", "call message ping: key heard_ms gone"]
    assert new == ["call message phase: new"]


def test_a_write_that_breaks_v0_is_refused_unless_it_is_meant(tmp_path, monkeypatch, capsys):
    frozen = tmp_path / "voice-v0.json"
    frozen.write_text(json.dumps(_schema(_app())))
    monkeypatch.setattr(voice_v0, "SCHEMA", frozen)
    monkeypatch.setattr(voice_v0, "ROOT", tmp_path)
    monkeypatch.setattr(voice_v0, "schema", lambda: _schema(_app(words=True)))
    assert voice_v0.main(["--write"]) == 1 and json.loads(frozen.read_text()) == _schema(_app())
    assert "breaks v0: POST /voice/say: body key text no longer read" in capsys.readouterr().out
    assert voice_v0.main(["--write", "--allow-break"]) == 0 and json.loads(frozen.read_text()) == _schema(_app(words=True))
    monkeypatch.setattr(voice_v0, "schema", lambda: _schema(_app(words=True), status={**STATUS, "inbox": "list"}))
    assert voice_v0.main(["--write"]) == 0, "only new: written"


def test_every_call_message_the_apps_decode_is_frozen_with_the_keys_they_read():
    """Wire.swift's Control decodes the daemon's text on a call's socket by "type": each type and key it reads is in the
    frozen file, so a change to one fails above."""
    frozen = json.loads((ROOT / "docs" / "api" / "voice-v0.json").read_text())["messages"]
    wire = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "Wire.swift").read_text()
    control = wire[wire.index("public init?(_ text: String)"):wire.index("default: return nil")]
    cases = re.split(r'case "(\w+)":', control)[1:]
    decoded = {kind: set(re.findall(r'message\["(\w+)"\]', body)) for kind, body in zip(cases[::2], cases[1::2])}
    assert set(decoded) == {"interrupt", "ptt", "ping", "call", "duck"}, decoded
    for kind, keys in decoded.items():
        assert kind in frozen and keys <= set(frozen[kind]), (kind, keys, frozen.get(kind))


def test_a_body_handed_to_a_helper_is_read_there():
    """/voice/register hands its body to _join; the keys _join reads are the route's."""
    frozen = json.loads((ROOT / "docs" / "api" / "voice-v0.json").read_text())
    register = next(r for r in frozen["routes"] if r["path"] == "/voice/register")
    assert {"id", "name"} <= set(register["body_keys"]), register
    assert len(frozen["routes"]) >= 80 and frozen["status"]["sessions"] == "list"
