"""All voices and changing the vendor, on the page (ui_voices.html; voice_routes.py): All voices asks the Mac for the
vendor's own list, shows the search, and the search narrows the list by name or description; a voice chosen from it is
posted as any other. A vendor's Use posts the id /voice/voices takes as "mouth" and says the next call speaks with it;
a refusal is shown in the Mac's words. What the stub answers is made by voices.status with a vendor list of its own.
Headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed. Every voice in the
vendor list is made up.

uv run --locked --group test-tools pytest -q tests/test_voices_all_page.py --runslow
"""

import asyncio
import copy
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest
from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from pointe import vendors  # noqa: E402
from pointe import voice_matrix  # noqa: E402
from pointe import voices  # noqa: E402
from page_rig import CHROME, Browser, StubMac, fixture, until  # noqa: E402
from pointe.prefs import Prefs  # noqa: E402
from pointe.voice_casts import Voice  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

MOUTH = "elevenlabs:eleven_v4_turbo"
LIBRARY = [Voice(id="lib-orchid", name="Orchid", vendor="elevenlabs", character="warm narrator"),
           Voice(id="lib-quill", name="Quill", vendor="elevenlabs", character="crisp newsreader", own=True)]
UNREAD = "The vendor's list of voices could not be read just now. The voices above still work."  # voice_routes.voices_all, 502
LOCAL_ON = f"{vendors.VOICE_LOCAL} is on, so the voice runs only on this Mac. Turn it off: pointe local off"  # _use_mouth


def answer(present: set, library: list | None = None) -> dict:
    """voices.status as the Mac answers it, on settings of its own; `library`: the vendor's list as voices.library read it."""
    keep = (voices.PREFS, voices.MOUTH, voices.AGENTS, dict(voices._library))
    voices.PREFS, voices.MOUTH, voices.AGENTS = Prefs(Path(tempfile.mkdtemp()) / "prefs.json"), (lambda: MOUTH), (lambda: ["mika"])
    voices._library.clear()
    if library:
        voices._library["elevenlabs"] = (time.time(), library)
    try:
        return voices.status(present, owner="Dana")
    finally:
        voices.PREFS, voices.MOUTH, voices.AGENTS = keep[:3]
        voices._library.clear()
        voices._library.update(keep[3])


class VoicesMac(StubMac):
    """GET /voice/voices and /voice/voices/all, POST /voice/voices: what voice_routes answers."""

    def __init__(self, present: set):
        super().__init__()
        self.answer = answer(present)
        self.full = answer(present, LIBRARY)
        self.all_fails = False
        self.mouth_refused = ""
        self.asked_all = 0

    def routes(self, app) -> None:
        app.router.add_get("/voice/voices", self._voices)
        app.router.add_get("/voice/voices/all", self._all)

    async def _voices(self, request):
        return web.json_response(self.answer)

    async def _all(self, request):
        self.asked_all += 1
        if self.all_fails:
            return web.json_response({"detail": UNREAD}, status=502)
        self.answer = copy.deepcopy(self.full)  # the list is kept: what the Mac answers next includes it
        return web.json_response(self.answer)

    async def _post(self, request):
        if request.path != "/voice/voices":
            return await super()._post(request)
        body = await request.json()
        self.posts.append((request.path, body, 0.0))
        if "mouth" in body:
            if self.mouth_refused:
                return web.json_response({"detail": self.mouth_refused}, status=409)
            return web.json_response(self.answer)  # the call in progress keeps its voice: the next call builds the new one
        if body.get("who") == "pointe":
            chosen = next(v for v in self.answer["voices"] if v["id"] == body["voice"])
            self.answer["pointe"][body["language"]] = {k: chosen[k] for k in ("id", "name", "vendor", "describe")}
            for v in self.answer["voices"]:
                tag = "Pointe, English" if body["language"] == "en" else "Pointe, Hebrew"
                v["used_by"] = [u for u in v["used_by"] if u != tag] + ([tag] if v["id"] == body["voice"] else [])
        return web.json_response(self.answer)


ROWS = "[...document.querySelectorAll('#voices-list li')].map(li => li.querySelector('.vname span').textContent)"
READ = """({rows: %s, search: !document.getElementById('voices-search').hidden, all: !document.getElementById('voices-all').hidden,
  allText: document.getElementById('voices-all').textContent, err: document.getElementById('voices-err').textContent,
  next: document.getElementById('voices-next').textContent,
  vendors: [...document.querySelectorAll('#voices-vendors tr')].map(tr => [tr.children[0].textContent, tr.lastElementChild.textContent])})""" % ROWS


async def _run(script, present=frozenset({"elevenlabs"}), prepare=None):
    stub = VoicesMac(set(present))
    stub.status = fixture(sessions=2, connected=True)
    if prepare:
        prepare(stub)
    await stub.start()
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await page.eval("openSettings().then(() => settingsJump('g-voices')); true")
            await until(page, "document.querySelectorAll('#voices-list li').length > 0")
            return await script(page, stub)
    finally:
        await stub.stop()


def search(words: str) -> str:
    return f"(s => {{ s.value = {words!r}; s.dispatchEvent(new Event('input')); return true; }})(document.getElementById('voices-search'))"


def test_all_voices_brings_the_vendors_list_and_the_search_narrows_it():
    async def browse(page, stub):
        before = await page.eval(READ)
        await page.eval("document.getElementById('voices-all').click(); true")
        await until(page, f"{ROWS}.includes('Orchid')")
        opened = await page.eval(READ)
        found = {}
        for words in ("orch", "NEWSREADER", "zzz", ""):
            await page.eval(search(words))
            found[words] = await page.eval(ROWS)
        quill = await page.eval("[...document.querySelector('#voices-list li[data-voice=\"lib-quill\"]').querySelectorAll('.vtag')].map(t => t.textContent)")
        return before, opened, found, quill, stub.asked_all
    before, opened, found, quill, asked = asyncio.run(_run(browse))
    assert before["all"] and before["allText"] == voice_matrix.COPY["allVoices"] == "All voices"
    assert not before["search"], "the search comes with the long list"
    assert asked == 1 and opened["search"] and opened["err"] == ""
    assert len(opened["rows"]) == len(before["rows"]) + 2 and opened["rows"][-2:] == ["Quill", "Orchid"], "the person's own first"
    assert found["orch"] == ["Orchid"], "by name"
    assert found["NEWSREADER"] == ["Quill"], "by description, in any case"
    assert found["zzz"] == [] and found[""] == opened["rows"]
    assert quill == [voice_matrix.COPY["yours"]]


def test_a_voice_chosen_from_all_voices_is_posted_and_shown_in_use():
    async def choose(page, stub):
        await page.eval("document.getElementById('voices-all').click(); true")
        await until(page, f"{ROWS}.includes('Orchid')")
        await page.eval(search("orch"))
        await page.eval("document.querySelector('#voices-list li[data-voice=\"lib-orchid\"] .vuse').click(); true")
        posted = [b for b in await stub.posted("/voice/voices", 1)]
        row = await until(page, """(li => li.querySelector('.vuse').disabled && [li.querySelector('.vuse').textContent,
          [...li.querySelectorAll('.vtag')].map(t => t.textContent)])(document.querySelector('#voices-list li[data-voice="lib-orchid"]'))""")
        return posted, row, await page.eval(ROWS)
    posted, row, rows = asyncio.run(_run(choose))
    assert posted == [{"who": "pointe", "language": "en", "voice": "lib-orchid"}]
    assert row == ["✓", ["Pointe, English"]]
    assert rows == ["Orchid"], "the search stays as typed"


def test_a_list_the_mac_could_not_read_says_so_and_the_voices_above_stay():
    async def fail(page, stub):
        before = await page.eval(ROWS)
        await page.eval("document.getElementById('voices-all').click(); true")
        await until(page, "document.getElementById('voices-err').textContent")
        return before, await page.eval(READ)
    before, got = asyncio.run(_run(fail, prepare=lambda stub: setattr(stub, "all_fails", True)))
    assert got["err"] == UNREAD and got["rows"] == before


GEMINI = "gemini:gemini-3.8-flash-lite-tts"


def test_use_on_a_vendor_posts_its_id_and_says_the_next_call_speaks_with_it():
    async def change(page, stub):
        before = await page.eval(READ)
        await page.eval("""[...document.querySelectorAll('#voices-vendors tr')].find(tr => tr.children[0].textContent === 'Gemini Flash-Lite')
          .querySelector('button').click(); true""")
        posted = await stub.posted("/voice/voices", 1)
        await until(page, "document.getElementById('voices-next').textContent")
        return before, posted, await page.eval(READ)
    before, posted, after = asyncio.run(_run(change, present={"elevenlabs", "gemini"}))
    assert ["Gemini Flash-Lite", "Use"] in before["vendors"] and before["next"] == ""
    assert posted == [{"mouth": GEMINI}]
    assert voice_matrix.BY_ID[GEMINI].built, "an id the daemon's _use_mouth takes"
    assert after["next"] == voice_matrix.COPY["nextCall"] == "The next call speaks with it." and after["err"] == ""
    assert after["vendors"][0] == ["ElevenLabs v4 Turbo", "In use"], "the call in progress keeps its voice"


def test_a_vendor_change_the_mac_refuses_is_shown_in_its_words():
    async def change(page, stub):
        await page.eval("""[...document.querySelectorAll('#voices-vendors tr')].find(tr => tr.children[0].textContent === 'Gemini Flash-Lite')
          .querySelector('button').click(); true""")
        await stub.posted("/voice/voices", 1)
        await until(page, "document.getElementById('voices-err').textContent")
        return await page.eval(READ)
    got = asyncio.run(_run(change, present={"elevenlabs", "gemini"}, prepare=lambda stub: setattr(stub, "mouth_refused", LOCAL_ON)))
    assert got["err"] == LOCAL_ON and got["next"] == ""
