"""The sinks' card on the page (pointe/ui_sinks.html, Settings, Alerts). Offline: the page as the daemon serves it.

uv run pytest -q tests/test_sinks_page.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))


def test_the_settings_card_is_on_the_page_and_its_words_follow_the_rules():
    import daemon as d
    from test_orchestrator import client_for

    page = client_for(d).get("/voice").text
    assert 'id="sinks"' in page and "{{SINKS}}" in (ROOT / "pointe" / "ui.html").read_text()
    alerts = page.split('id="g-alerts"', 1)[1].split("</section>", 1)[0]
    assert 'id="sinks"' in alerts, "in the Alerts group"
    words = (ROOT / "pointe" / "ui_sinks.html").read_text()
    assert "—" not in words and "approve" not in words.lower()


# ---------- in headless Chrome, against the stub Mac (tests/page_rig.py) ----------

import asyncio  # noqa: E402
import os  # noqa: E402

import pytest  # noqa: E402
from aiohttp import web  # noqa: E402
from page_rig import CHROME, Browser, StubMac  # noqa: E402

VIEW = {"ntfy": {"on": True, "server": "https://ntfy.sh", "topic": "pointe-abc", "subscribe": "https://ntfy.sh/pointe-abc",
                 "token": False},
        "telegram": {"on": False, "chat": "", "token": None}, "webhook": {"on": False, "host": "", "secret": None},
        "readout": False, "link": "pointe://open", "hosts": ["ntfy.sh"]}


class _SinksMac(StubMac):
    def routes(self, app) -> None:
        self.view, self.saves = json_copy(VIEW), []
        app.router.add_get("/voice/sinks", lambda r: web.json_response(self.view))
        app.router.add_post("/voice/sinks", self._save)

    async def _save(self, request):
        body = await request.json()
        self.saves.append(body)
        self.view["telegram"] = {"on": body["telegram"]["on"], "chat": body["telegram"]["chat"], "token": True}
        self.view["hosts"] = ["api.telegram.org", "ntfy.sh"]
        return web.json_response(self.view)


def json_copy(v):
    import json

    return json.loads(json.dumps(v))


@pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")
def test_the_card_shows_the_topic_and_saves_a_secret_it_never_shows_again():
    async def go():
        stub = await _SinksMac().start()
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await asyncio.sleep(0.6)
                await page.eval("openSettings().then(() => settingsJump('g-alerts')); true")
                await asyncio.sleep(0.9)
                shown = await page.eval("[document.getElementById('sink-ntfy-sub').textContent, "
                                        "document.getElementById('sink-telegram').hasAttribute('data-off'), "
                                        "document.getElementById('sink-status').textContent]")
                await page.eval("const t = document.getElementById('sink-telegram-on'); t.click();"
                                "document.getElementById('sink-telegram-token').value = '123:tg-secret';"
                                "document.getElementById('sink-telegram-chat').value = '-1001';"
                                "document.getElementById('sink-save').click(); true")
                await asyncio.sleep(0.8)
                after = await page.eval("[document.getElementById('sink-telegram-token').value, "
                                        "document.getElementById('sink-telegram-token').placeholder, "
                                        "document.getElementById('sink-status').textContent]")
                return shown, stub.saves, after
        finally:
            await stub.stop()

    shown, saves, after = asyncio.run(go())
    assert shown == ["https://ntfy.sh/pointe-abc", True, "Contacts now: ntfy.sh."]
    assert saves and saves[-1]["telegram"] == {"on": True, "chat": "-1001", "token": "123:tg-secret"}
    assert "token" not in saves[-1]["ntfy"], "an empty secret field sends nothing: the saved one stays"
    assert after[0] == "" and after[1].startswith("Saved") and "api.telegram.org" in after[2]
