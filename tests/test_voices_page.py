"""Voices on the page (ui.html, ui_voices.html): Settings, Voices draws the Mac's one answer. What the voice in use
cannot do is greyed with the reason and the key that does it best; a voice is chosen, starred and heard; two who sound
alike are named. Headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed.

uv run --locked pytest -q --runslow tests/test_voices_page.py
"""

import asyncio
import base64
import os
import re
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_matrix  # noqa: E402
import voices  # noqa: E402
from aiohttp import web  # noqa: E402
from page_rig import CHROME, ROOT, Browser, StubMac, fixture  # noqa: E402

SHOTS = os.environ.get("POINTE_VOICES_SHOTS")
JESSICA, BRIAN = "cgSgspJ2msm6clMCkdW9", "nPczCjzI2devNBz1zQrb"


def test_the_pages_words_are_the_tables_word_for_word():
    script = (ROOT / "pointe" / "ui_voices.html").read_text()
    block = script[script.index("const VOICES_COPY = {"):]
    block = block[:block.index("\n  };")]
    page = {k: v.replace("\\'", "'") for k, v in re.findall(r"(\w+): '((?:[^'\\]|\\.)*)'", block)}
    assert page == voice_matrix.COPY
    assert "—" not in "".join(voice_matrix.COPY.values())


def test_the_apps_words_are_the_tables_word_for_word():
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "Voices.swift").read_text()
    block = swift[swift.index("enum VoicesCopy"):]
    block = block[:block.index("\n}\n")]
    app = {k: v.replace('\\"', '"') for k, v in re.findall(r'static let (\w+) = "((?:[^"\\]|\\.)*)"', block)}
    assert app == voice_matrix.COPY


def _answer(mouth: str, present: set, agents=("mika", "luke"), same=False) -> dict:
    """What the Mac would answer, made by the Mac's own code with settings of its own."""
    from prefs import Prefs
    import tempfile

    keep = (voices.PREFS, voices.MOUTH, voices.AGENTS)
    voices.PREFS, voices.MOUTH, voices.AGENTS = Prefs(Path(tempfile.mkdtemp()) / "prefs.json"), (lambda: mouth), (lambda: list(agents))
    try:
        if same:
            for name in agents:
                voices.choose(name, BRIAN)
        return voices.status(present, owner="Dana")
    finally:
        voices.PREFS, voices.MOUTH, voices.AGENTS = keep


class _VoicesMac(StubMac):
    answer: dict = {}
    previews = 0

    def routes(self, app):
        super().routes(app)
        app.router.add_get("/voice/voices", self._voices)
        app.router.add_get("/voice/voices/all", self._voices)

    async def _voices(self, request):
        return web.json_response(self.answer)

    async def _post(self, request):
        if request.path == "/voice/voices":
            body = await request.json()
            self.posts.append((request.path, body, 0.0))
            if body.get("favourite"):
                for v in self.answer["voices"]:
                    if v["id"] == body["favourite"]:
                        v["favourite"] = body.get("on", True)
            if body.get("who") == "pointe":
                self.answer["pointe"][body["language"]] = next(v for v in self.answer["voices"] if v["id"] == body["voice"])
            return web.json_response(self.answer)
        if request.path == "/voice/voices/preview":
            body = await request.json()
            self.posts.append((request.path, body, 0.0))
            _VoicesMac.previews += 1
            return web.Response(body=voices.wav(b"\0\0" * 240), content_type="audio/wav", headers={"X-Pointe-Preview": "made"})
        return await super()._post(request)


READ = """(() => ({
  who: [...document.querySelectorAll('#voices-who button')].map(b => [b.textContent, b.getAttribute('aria-selected'), b.className]),
  rows: [...document.querySelectorAll('#voices-list li')].map(li => [li.querySelector('.vname span').textContent,
         li.querySelector('.vdesc').textContent, li.querySelector('.vuse').textContent, li.querySelector('.vplay').disabled,
         [...li.querySelectorAll('.vtag')].map(t => t.textContent).join('|'), li.querySelector('.vstar').getAttribute('aria-pressed')]),
  greyed: document.getElementById('voices-greyed').hidden ? '' : document.getElementById('voices-greyed').textContent,
  features: [...document.querySelectorAll('#voices-features li')].map(li => [li.className, li.textContent]),
  vendors: [...document.querySelectorAll('#voices-vendors tr')].map(tr => [...tr.children].map(td => td.textContent)),
  alike: [...document.querySelectorAll('#voices-alike .valike')].map(r => r.textContent),
  sample: document.getElementById('voices-sample').textContent,
  err: document.getElementById('voices-err').textContent,
  heHe: document.getElementById('voices-f-he').disabled,
  label: document.querySelector('#voices-list .vplay').getAttribute('aria-label'),
}))()"""


async def _run(answer, script, shot=None):
    stub = await _VoicesMac().start()
    stub.status = fixture(sessions=2, connected=True)
    stub.answer = answer
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            await asyncio.sleep(0.6)
            await page.eval("openSettings().then(() => settingsJump('g-voices')); true")
            await asyncio.sleep(0.9)
            got = await script(page, stub)
            if shot and SHOTS:
                data = (await page.cdp("Page.captureScreenshot", {"format": "png"}))["data"]
                Path(SHOTS, f"{shot}.png").write_bytes(base64.b64decode(data))
            return got
    finally:
        await stub.stop()


async def _read(page, stub):
    return await page.eval(READ)


needs_chrome = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")


@needs_chrome
@pytest.mark.slow
def test_the_voice_in_use_is_shown_with_what_it_can_do_and_who_has_which_voice():
    got = asyncio.run(_run(_answer("elevenlabs:eleven_v4_turbo", {"elevenlabs"}), _read, shot="page-voices-elevenlabs"))
    assert [w[0] for w in got["who"]] == ["Pointe, English", "Pointe, Hebrew", "mika", "luke"] and got["who"][0][1] == "true"
    assert len(got["rows"]) == 12 and got["rows"][0][:4] == ["Eric", "Smooth · mid pitch", "✓", False]
    assert got["rows"][0][4] == "Pointe, English|Pointe, Hebrew" and got["greyed"] == "" and got["err"] == ""
    assert [f[0] for f in got["features"]].count("greyed") == 1 and got["alike"] == []
    assert got["vendors"][0] == ["ElevenLabs v4 Turbo", "Hebrew", "0.2 s", "$0.04", "In use"]
    assert ["Gemini Flash-Lite", "Hebrew", "0.4 s", "$0.012", "pointe key gemini"] in got["vendors"]
    assert ["Cartesia Sonic (not run by Pointe)", "Hebrew", "", "$0.05", "pointe key cartesia"] in got["vendors"]
    assert got["vendors"][-1][:4] == ["This Mac (Kokoro)", "English only", "0.2 s", "free"]
    assert got["sample"] == "Hi Dana, this is Pointe. I finished, and two things are waiting for you."
    assert got["label"] == "Eric, Smooth · mid pitch, in use by Pointe, English, Pointe, Hebrew, Play sample"


@needs_chrome
@pytest.mark.slow
def test_what_the_voice_cannot_do_is_greyed_with_the_reason_and_the_key_that_does_it_best():
    async def hebrew(page, stub):
        await page.eval("document.querySelectorAll('#voices-who button')[1].click(); true")
        await asyncio.sleep(0.2)
        return await page.eval(READ)
    got = asyncio.run(_run(_answer("local:kokoro-mlx", {"anthropic"}), hebrew, shot="page-voices-local-hebrew"))
    assert got["who"][1] == ["Pointe, Hebrew", "true", "greyed"] and got["heHe"] is True
    assert got["greyed"] == "The voice on this Mac speaks English only. Hebrew voices: add an ElevenLabs key, pointe key elevenlabs."
    hebrew_row = next(f for f in got["features"] if f[0] == "greyed" and f[1].startswith("Hebrew voices"))
    assert "Not with this voice" in hebrew_row[1] and "pointe key elevenlabs" in hebrew_row[1]
    assert len(got["rows"]) == 7 and not got["rows"][0][3], "the voice on this Mac needs no key for a preview"


@needs_chrome
@pytest.mark.slow
def test_without_the_vendors_key_no_preview_can_be_asked_for():
    got = asyncio.run(_run(_answer("gemini:gemini-3.8-flash-lite-tts", set()), _read))
    assert all(row[3] for row in got["rows"]), "every play button is off"
    assert got["greyed"] == ("A preview is made with your own Gemini key, and none is saved. Hear a voice before you choose: "
                             "add a Gemini key, pointe key gemini.")


@needs_chrome
@pytest.mark.slow
def test_two_who_sound_alike_are_named_with_a_way_out():
    async def fix(page, stub):
        before = await page.eval(READ)
        await page.eval("document.querySelector('#voices-alike button').click(); true")
        await asyncio.sleep(0.3)
        return before, [body for path, body, _ in stub.posts if path == "/voice/voices"]
    got, posts = asyncio.run(_run(_answer("elevenlabs:eleven_v4_turbo", {"elevenlabs"}, same=True), fix, shot="page-voices-alike"))
    assert got["alike"] == ["mika and luke sound alike. In one call you may not tell them apart.Pick for me"]
    assert posts == [{"pick_for": "luke"}]


@needs_chrome
@pytest.mark.slow
def test_a_voice_is_chosen_starred_and_heard_from_its_row():
    async def use(page, stub):
        _VoicesMac.previews = 0
        row = f"#voices-list li[data-voice=\"{JESSICA}\"]"
        await page.eval("document.querySelectorAll('#voices-who button')[1].click(); true")
        await page.eval(f"document.querySelector('{row} .vstar').click(); true")
        await asyncio.sleep(0.3)
        await page.eval(f"document.querySelector('{row} .vuse').click(); true")
        await asyncio.sleep(0.3)
        await page.eval(f"document.querySelector('{row} .vplay').click(); true")
        await asyncio.sleep(0.5)
        return await page.eval(READ), [body for path, body, _ in stub.posts if path.startswith("/voice/voices")]
    got, posts = asyncio.run(_run(_answer("elevenlabs:eleven_v4_turbo", {"elevenlabs"}), use))
    assert posts == [{"favourite": JESSICA, "on": True}, {"who": "pointe", "language": "he", "voice": JESSICA},
                     {"voice": JESSICA, "language": "he", "who": "", "speed": 1}]
    assert got["rows"][0][:3] == ["Jessica", "Playful · higher pitch", "✓"] and got["rows"][0][5] == "true", "favourites first"
    assert got["sample"] == "היי Dana, כאן פוינט. סיימתי, ושני דברים מחכים לך." and _VoicesMac.previews == 1
