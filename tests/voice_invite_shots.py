"""Screenshots of the voice invite (ui_voice_invite.html) for review: light and dark, 390 and 1440 wide. The first offer,
the one-line offer after a fallback, and Settings, Voice lock after Teach my voice. Headless Chrome against the stub Mac
of tests/test_voice_invite_page.py; every name is made up. Not a test (no test_ prefix).

    uv run --locked --group test-tools python tests/voice_invite_shots.py <out-dir>
"""

import asyncio
import base64
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "tests"), str(ROOT / "pointe"), str(ROOT)]

from page_rig import until  # noqa: E402
from test_voice_invite_page import CARD, closed, opened  # noqa: E402


async def shoot(kind: str, name: str, out: Path, teach: bool = False) -> None:
    for theme in ("light", "dark"):
        for width in (390, 1440):
            stub, browser, page = await opened(kind, width)
            try:
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844 if width < 600 else 900,
                                                                      "deviceScaleFactor": 2, "mobile": width < 600})
                await page.eval(f"(() => {{ document.documentElement.dataset.theme = '{theme}'; "
                                f"document.documentElement.style.colorScheme = '{theme}'; return true; }})()")
                await until(page, CARD)
                if teach:
                    await page.eval("document.getElementById('invite-teach').click(), true")
                    await until(page, "document.getElementById('settingssheet').classList.contains('open') && "
                                      "!document.getElementById('vl-enrol').hidden")
                await asyncio.sleep(0.8)  # the sheet's slide and the settings scroll settle
                shot = await page.cdp("Page.captureScreenshot", {"format": "png"})
                path = out / f"voice-invite-{name}-{theme}-{width}.png"
                path.write_bytes(base64.b64decode(shot["data"]))
                print(path)
            finally:
                await closed(stub, browser)


async def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    await shoot("first", "first", out)
    await shoot("fallback", "fallback", out)
    await shoot("first", "teach", out, teach=True)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
