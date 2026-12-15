"""Write the site's pictures of the inbox, site/pointe/img/inbox-*.jpg: the real page (pointe/ui.html) in a headless
Chrome, drawn by the stub Mac of the page's own tests (tests/page_rig.py) from three invented sessions. The landing page
and the README show them.

    uv run --locked --group test-tools python tools/site_shots.py            rewrite the four pictures
    uv run --locked --group test-tools python tools/site_shots.py <folder>   write them there instead, to look first

Run it again after the inbox's look or words change, and after a version bump (the page shows its version).
"""

import asyncio
import base64
import io
import json
import sys
import time
from pathlib import Path

from aiohttp import web
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "tests"), str(ROOT)]
from page_rig import Browser, StubMac, fixture, until  # noqa: E402

OUT = ROOT / "site" / "pointe" / "img"
SIZES = {"desktop": (1200, 750), "phone": (390, 780)}
COMMAND = "git push --force-with-lease origin retry-fix"


def status() -> dict:
    """billing waits for a yes, docs works, shop is idle: its turn ended two minutes ago (`done`). docs is Claude Code: with
    no call up the page knows that only Claude Code is working (codex.py and opencode.py say it on a call)."""
    s = fixture(sessions=3)
    for row, name, agent in zip(s["sessions"], ("billing", "docs", "shop"), ("claude-code", "claude-code", "codex")):
        row.update(id=f"id-{name}", name=name, harness=agent, working=name == "docs", needs=None)
    s["sessions"][0].update(waiting=True, request="Bash\n" + json.dumps({"command": COMMAND}), request_id="perm-1", voice_can_approve=True,
                            request_note="Update the pull request after the rebase")
    s["attention"] = [{"id": "permission:perm-1", "kind": "permission", "session": "billing", "request_id": "perm-1",
                       "title": "billing needs approval", "body": f"Bash: {COMMAND}", "text": f"Bash: {COMMAND}", "approvable": True,
                       "at": time.time() - 60, "item": "0a1b2c3d4e5f", "trust": "held", "action_digest": "a" * 64, "quiet": False}]
    s.update(active="billing", recent=[], version=json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"])
    return s


class Mac(StubMac):
    def routes(self, app) -> None:
        app.router.add_get("/voice/inbox", self._inbox)

    async def _inbox(self, request):
        at = time.time() - 120
        return web.json_response({"since": float(request.query.get("since", "0")), "epoch": "e1", "seq": 9, "done": [
            {"session": "shop", "machine": "", "source": "session", "turns": 1, "first_at": at, "last_at": at}]})


async def shoot(out: Path) -> None:
    mac = await Mac().start()
    mac.status = status()
    async with Browser() as browser:
        page = await browser.open(mac.url)
        for name, (width, height) in SIZES.items():
            for look in ("light", "dark"):
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": width < 600})
                await page.cdp("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": look},
                                                                          {"name": "prefers-reduced-motion", "value": "reduce"}]})
                assert await until(page, "document.querySelectorAll('#inbox .ib-card.held').length === 1 && document.querySelectorAll('#inbox li.done').length === 1")
                await asyncio.sleep(1.5)  # past the wait of a card just drawn: its buttons as they are used
                shot = await page.cdp("Page.captureScreenshot", {"format": "png"})
                picture = Image.open(io.BytesIO(base64.b64decode(shot["data"]))).convert("RGB")
                picture.save(out / f"inbox-{name}-{look}.jpg", quality=86, optimize=True)
                print(f"inbox-{name}-{look}.jpg {picture.width} x {picture.height}")
    await mac.stop()


if __name__ == "__main__":
    asyncio.run(shoot(Path(sys.argv[1]) if sys.argv[1:] else OUT))
