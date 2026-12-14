"""The daemon's side of voices (docs/features/voices.md): the routes the page and the apps use. In daemon.py:

    voice_routes.install(app, host)

`host` gives: state_dir, prefs() (the settings), mouth() (the call's mouth, "" when no setup can run), agents() (the names of the
agents in the voice), present() (the vendors whose key is saved), voice_local(), owner() (the person's name, "" when
not set), at_the_mac(request) and changed() (the mouth setting changed: the
next call builds its mouth anew).

Only the owner's screens reach these: the page on this machine and the owner's phone, as for agents. A voice is the
owner's choice, and a preview spends the owner's own key.
"""

import json
from pathlib import Path

from loguru import logger

from pointe import phone_check
from pointe import quick
from pointe import voice_matrix
from pointe import voices


def install(app, host) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse, Response

    from pointe.remote import Remote

    voices.PREFS = host.prefs
    voices.MOUTH = host.mouth
    voices.AGENTS = host.agents

    def agents() -> list:
        return voices.AGENTS()

    def prefs():
        return voices._store()
    voices.STATE_DIR = Path(host.state_dir)

    def owner(request: Request) -> bool:
        """The page on this machine, a script with its token, or the owner's phone; never a person's key."""
        return not Remote.on_tls_listener(request.scope) or bool(request.scope.get("state", {}).get("pointe_phone"))

    refused = JSONResponse({"detail": "forbidden"}, status_code=403)

    def no(words: str, status: int = 409):
        """Why not, in words a screen shows as they are: {"detail": ...}, as the apps read a refusal."""
        return JSONResponse({"detail": words}, status_code=status)

    def status() -> dict:
        return voices.status(host.present(), host.voice_local(), host.owner())

    def no_key(vendor: str):
        name = voice_matrix.VENDOR_NAMES.get(vendor, vendor)
        return no(f"No {name} key is saved, so nothing was sent. Add one: {voice_matrix.key_command(vendor)}")

    async def body_of(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return body if isinstance(body, dict) else {}

    @app.get("/voice/voices")
    async def voices_get(request: Request):
        return status() if owner(request) else refused

    @app.get("/voice/voices/all")
    async def voices_all(request: Request):
        """"All voices": the vendor's own list, read with the owner's key."""
        if not owner(request):
            return refused
        try:
            await voices.library()
        except voices.NoKey as e:
            return no_key(str(e))
        except Exception as e:
            logger.warning(f"the vendor's list of voices was not read ({type(e).__name__})")
            return no("The vendor's list of voices could not be read just now. The voices above still work.", 502)
        return status()

    @app.post("/voice/voices")
    async def voices_set(request: Request):
        if not owner(request):
            return refused
        body = await body_of(request)
        try:
            if "mouth" in body:
                if not host.at_the_mac(request):
                    return no(phone_check.at_the_machine("Change where voices come from", f'"mouth": "vendor:model" in '
                                                         f'{Path(host.state_dir) / "config.json"}, then pointe restart'), 403)
                if why := await _use_mouth(str(body["mouth"])):
                    return no(why)
            elif "who" in body:
                who, language = str(body["who"]), str(body.get("language") or voices.EN)
                if who != "pointe" and who not in agents():
                    return no(f"No agent is called {who}.", 404)
                if language not in voices.LANGUAGES:
                    return no("language must be en or he", 400)
                voices.choose(who, str(body.get("voice") or ""), language)
                logger.info("a voice was chosen")
            elif "favourite" in body:
                voices.favourite(str(body["favourite"]), body.get("on") is not False)
            elif "pick_for" in body:
                if str(body["pick_for"]) not in agents():
                    return no(f"No agent is called {body['pick_for']}.", 404)
                voices.pick_for(str(body["pick_for"]))
            elif "sample" in body and isinstance(body["sample"], dict):
                kept = {**prefs().get("voices.sample"), **body["sample"]}
                prefs().update({"voices.sample": {k: v for k, v in kept.items() if str(v).strip()}})
            else:
                return no("nothing to change", 400)
        except ValueError as e:
            return no(str(e), 400)
        return status()

    async def _use_mouth(wanted: str) -> str | None:
        """Speak with another vendor from the next call on: config.json "mouth". The words that say why not, or None."""
        from pointe import setups
        from pointe import vendors

        row = voice_matrix.BY_ID.get(wanted)
        if wanted != "auto" and (row is None or not row.built):
            return "Pointe cannot speak with that."
        if wanted != "auto" and not row.local:
            if vendors.voice_local():
                return f"{vendors.VOICE_LOCAL} is on, so the voice runs only on this Mac. Turn it off: pointe local off"
            if not vendors.has(row.vendor):
                return f"No {voice_matrix.VENDOR_NAMES[row.vendor]} key is saved. Add one: {voice_matrix.key_command(row.vendor)}"
        if wanted != "auto" and row.vendor == "cartesia" and not (prefs().get("voices.pointe").get("cartesia") or {}).get(voices.EN):
            try:  # Cartesia has no voice of its own to start with: the first English one its list gives is Pointe's
                listed = await voices.library("cartesia:sonic-3.6", fresh=True)
            except Exception as e:
                return f"Cartesia's list of voices could not be read ({type(e).__name__}), so no voice could be chosen."
            first = next((v for v in listed if v.speaks(voices.EN)), None)
            if first is None:
                return "Cartesia gave no voice to speak with."
            kept = prefs().get("voices.pointe")
            prefs().update({"voices.pointe": {**kept, "cartesia": {voices.EN: first.id}}}, by="pointe")
        path = setups.state() / "config.json"
        try:
            current = json.loads(path.read_text())
        except FileNotFoundError:
            current = {}
        if wanted == "auto":
            current.pop("mouth", None)
        else:
            current["mouth"] = wanted if not row.local else vendors.LOCAL_MOUTH.rsplit(":", 1)[0]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, indent=2) + "\n")
        host.changed()
        logger.info("the voice's vendor was changed on a screen: the next call speaks with it")
        return None

    @app.post("/voice/voices/preview")
    async def voices_preview(request: Request):
        """A voice saying the sample line, as a WAV file for the device in the person's hand: never into the call."""
        if not owner(request):
            return refused
        body = await body_of(request)
        language = str(body.get("language") or voices.EN)
        who = str(body.get("who") or "")
        name = who if who in agents() else ""
        text = voices.sample_line(language, name=name, owner=host.owner())
        speed = body.get("speed", 1.0)  # the device's own speaking speed (quick settings): a preview is heard as a call would be
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or round(float(speed), 1) not in quick.SPEEDS:
            return no("speed must be one of the speaking speeds", 400)
        try:
            audio, kept = await voices.preview(str(body.get("voice") or ""), text, round(float(speed), 1))
        except voices.NoKey as e:
            return no_key(str(e))
        except ValueError as e:
            return no(str(e), 400)
        except Exception as e:
            logger.warning(f"a preview was not made ({type(e).__name__})")
            return no("The preview could not be made just now.", 502)
        cost = 0.0 if kept else voices.preview_cost(voices.MOUTH(), text)
        return Response(audio, media_type="audio/wav", headers={
            "Cache-Control": "no-store", "X-Pointe-Preview": "kept" if kept else "made",
            "X-Pointe-Cost": f"{cost:.4f}" if cost >= voices.NOTABLE_USD else ""})
