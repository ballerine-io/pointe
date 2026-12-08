"""Screenshots of the Memory view (ui_memory.html) for review: light and dark, 390 and 1440 wide, three states (a full
notebook with two proposals (one about approvals) and a Hebrew line, an empty one, and a Gemini setup that has not given the OK), a change outside Pointe that touched only
the history (OK alone), and the call screen's "Memory paused" chip. Headless Chrome
against the stub Mac of tests/test_memory_page.py, with the real memory routes and a throwaway store. Every line is
made up. Not a test (no test_ prefix): kept beside the page tests it borrows from.

    uv run --locked --group test-tools python tests/memory_page_shots.py <out-dir>
"""

import asyncio
import base64
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "tests"), str(ROOT / "pointe"), str(ROOT)]

import memory  # noqa: E402
from page_rig import until  # noqa: E402
from test_memory_page import GEMINI, PAID, MemoryMac, close, opened, outside_history_only, seeded, token_client  # noqa: E402


def full(folder: Path) -> memory.Memory:
    store = seeded(folder, focus=["The billing migration", "Get the docs site ready for the launch post"],
                   goals=["Ship the v2 API by January", "Fewer than five open bugs in the shop before the holidays"],
                   standing=["Failures first, then the rest", "Works Sunday to Thursday, Israel time",
                             "Short answers in the morning; details only when I ask",
                             "Say the session's name before its news", "תשובות קצרות, בלי רשימות ארוכות"])
    first = next(line for line in store.lines if line.text == "The billing migration")
    first.folder = "/Users/sam/work/billing"
    store._save(time.time())
    return store


async def shoot(store, models, name: str, out: Path, setup=None):
    stub = MemoryMac(store, models)
    if setup:
        setup(stub)
    browser, page = await opened(stub)
    try:
        for theme in ("light", "dark"):
            for width in (390, 1440):
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 2,
                                                                      "mobile": width < 600})
                await page.eval(f"(() => {{ document.documentElement.dataset.theme = '{theme}'; "
                                "document.documentElement.style.colorScheme = '" + theme + "'; return true; })()")
                await page.eval("memLoad().then(() => true)")
                if name == "full":
                    await page.eval("(() => { const b = document.querySelector('#mem-sections .mline .more'); "
                                    "if (b.getAttribute('aria-expanded') !== 'true') b.click(); return true; })()")
                await until(page, "[...document.querySelectorAll('#mem-waiting-list button[data-keep]')].every(b => !b.disabled)",
                            timeout=5)
                # the whole sheet, not the 90vh window onto it
                height = await page.eval("(() => { const s = document.querySelector('#memsheet .sheetbox'); s.style.maxHeight = 'none'; "
                                         "return Math.ceil(s.getBoundingClientRect().height + 64); })()")
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": max(900, height),
                                                                      "deviceScaleFactor": 2, "mobile": width < 600})
                await asyncio.sleep(0.3)
                shot = await page.cdp("Page.captureScreenshot", {"format": "png"})
                path = out / f"memory-{name}-{theme}-{width}.png"
                path.write_bytes(base64.b64decode(shot["data"]))
                print(path)
    finally:
        await close(stub, browser)


async def chip(store, out: Path):
    """The call screen with memory paused for this call: the chip under the state line."""
    stub = MemoryMac(store)
    stub.status["connected"], stub.status["memory_paused"] = True, "call"
    browser, page = await opened(stub)
    try:
        await page.eval("(() => { document.getElementById('memsheet').classList.remove('open'); return true; })()")
        for theme in ("light", "dark"):
            for width in (390, 1440):
                await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 2,
                                                                      "mobile": width < 600})
                await page.eval(f"(() => {{ document.documentElement.dataset.theme = '{theme}'; "
                                "document.documentElement.style.colorScheme = '" + theme + "'; return true; })()")
                shown = await until(page, "!document.getElementById('mempaused').hidden")
                assert shown, "no chip under the state line"
                await asyncio.sleep(0.3)
                shot = await page.cdp("Page.captureScreenshot", {"format": "png"})
                path = out / f"memory-chip-{theme}-{width}.png"
                path.write_bytes(base64.b64decode(shot["data"]))
                print(path)
    finally:
        await close(stub, browser)


async def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        store = full(tmp / "full")

        def propose(stub):
            for text in ("Always run the tests before you report a fix", "Ask for my approval before any deploy to production"):
                token_client(stub).post("/voice/memory/add", json={"text": text})

        await shoot(store, PAID, "full", out, propose)
        await shoot(seeded(tmp / "empty"), PAID, "empty", out)
        await shoot(seeded(tmp / "gemini", focus=["The billing migration"], standing=["Failures first, then the rest"]),
                    GEMINI, "gemini", out)
        await shoot(outside_history_only(seeded(tmp / "outside-ok", focus=["The billing migration"],
                                                standing=["Failures first, then the rest"])), PAID, "outside-ok", out)
        await chip(seeded(tmp / "chip", standing=["Failures first, then the rest"]), out)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
