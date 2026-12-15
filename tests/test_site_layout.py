"""The site's pages in headless Chrome, served from site/: what a reader sees at a phone's and a laptop's width, with the
keyboard, without scripts, and when the film cannot play."""

import asyncio
import functools
import http.server
import os
import threading
from pathlib import Path

import pytest

import page_rig
from page_rig import CHROME, Browser

SITE = Path(__file__).resolve().parents[1] / "site"
pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")


@pytest.fixture
def site(monkeypatch):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    async def loaded(self):  # the rig waits for the call page's first status; these pages have none
        for _ in range(600):  # complete: the deferred page.js ran
            if await self.eval("document.readyState === 'complete'"):
                return
            await asyncio.sleep(0.05)
        raise AssertionError("the page did not finish loading in 30 s")

    monkeypatch.setattr(page_rig.Chrome, "wait_for_page", loaded)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def on(url: str, steps, width: int = 1440, scripts: bool = True, dark: bool = False):
    async def run():
        async with Browser() as browser:
            page = await browser.open("about:blank")
            await page.cdp("Emulation.setDeviceMetricsOverride", {"width": width, "height": 844, "deviceScaleFactor": 1, "mobile": False})
            await page.cdp("Emulation.setEmulatedMedia", {"features": [
                {"name": "prefers-color-scheme", "value": "dark" if dark else "light"}, {"name": "prefers-reduced-motion", "value": "reduce"}]})
            await page.cdp("Emulation.setScriptExecutionDisabled", {"value": not scripts})
            await page.cdp("Page.navigate", {"url": url})
            await until(page, f"location.href.startsWith({url!r})")
            await page.wait_for_page()
            return await steps(page)
    return asyncio.run(run())


async def until(page, js: str, secs: float = 10.0):
    """The value of `js` once it is true, or its last value: a loaded machine needs longer, not another answer."""
    for _ in range(int(secs / 0.1)):
        if value := await page.eval(js):
            return value
        await asyncio.sleep(0.1)
    return value


async def key(page, name: str, code: int, text: str = ""):
    for kind in ("keyDown", "keyUp"):
        await page.cdp("Input.dispatchKeyEvent", {"type": kind, "key": name, "code": name, "windowsVirtualKeyCode": code,
                                                  **({"text": text} if text and kind == "keyDown" else {})})


def test_the_limits_list_is_one_column_on_a_phone_and_no_page_runs_past_the_screen(site):
    async def steps(page):
        return await page.eval("""[...document.querySelectorAll('.rows--cols')].map(l =>
            new Set([...l.children].map(c => Math.round(c.getBoundingClientRect().left))).size)"""), \
            await page.eval("document.documentElement.scrollWidth - innerWidth"), \
            await page.eval("document.querySelector('.wordmark img').getBoundingClientRect().width")
    columns, over, logo = on(f"{site}/pointe/", steps, width=390)
    assert columns and set(columns) == {1} and over <= 0, (columns, over)
    assert logo >= 110, f"the header squeezes the logo to {logo} px"


@pytest.mark.parametrize("path", ["/pointe/", "/pointe/features/", "/pointe/docs/", "/pointe/benchmarks/"])
def test_the_menu_opens_by_keyboard_holds_its_links_and_closes_on_escape(site, path):
    async def steps(page):
        seen = "(() => { const m = document.querySelector('[data-menu]'); return [m.open, m.querySelector('summary').offsetHeight, " \
               "[...m.querySelectorAll('nav a')].filter(a => a.offsetParent).length, document.activeElement === m.querySelector('summary')]; })()"
        await page.eval("document.querySelector('[data-menu] summary').focus(); true")
        closed = await page.eval(seen)
        await key(page, "Enter", 13, "\r")
        opened = await page.eval(seen)
        inside = await page.eval("""(() => { const r = document.querySelector('[data-menu] nav').getBoundingClientRect();
            return r.left >= 0 && r.right <= innerWidth; })()""")
        await key(page, "Tab", 9)
        first = await page.eval("document.activeElement.closest('[data-menu] nav') !== null")
        await key(page, "Escape", 27)
        return closed, opened, inside, first, await page.eval(seen)
    closed, opened, inside, first, after = on(site + path, steps, width=390)
    assert closed[0] is False and closed[1] >= 24 and closed[3], closed
    assert opened[0] is True and opened[2] >= 4 and inside and first, (opened, inside, first)
    assert after[0] is False and after[3], "Escape closes it and gives the focus back"


def test_the_menu_shows_only_where_the_header_hides_its_links(site):
    shown = """(() => ['.site-nav a[href="docs/"]', '[data-menu] summary'].map(q => !!document.querySelector(q).offsetParent))()"""

    async def steps(page):
        return await page.eval(shown)
    assert on(f"{site}/pointe/", steps, width=1440) == [True, False]
    assert on(f"{site}/pointe/", steps, width=1000) == [False, True]


def test_the_menu_opens_with_no_script(site):
    async def steps(page):  # the rig's eval is the inspector's, so it works with the page's own scripts off
        before = await page.eval("document.querySelector('[data-menu]').open")
        box = await page.eval("(() => { const r = document.querySelector('[data-menu] summary').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        for kind in ("mousePressed", "mouseReleased"):
            await page.cdp("Input.dispatchMouseEvent", {"type": kind, "x": box[0], "y": box[1], "button": "left", "clickCount": 1})
        return before, await page.eval("document.querySelector('[data-menu]').open")
    assert on(f"{site}/pointe/", steps, width=390, scripts=False) == (False, True)


CONTRAST = """(el => { const px = c => { const x = document.createElement('canvas').getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 1, 1);
    return [...x.getImageData(0, 0, 1, 1).data]; };
  const lum = c => { const f = v => { v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
    return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const over = (top, under) => top.slice(0, 3).map((v, i) => v * top[3] / 255 + under[i] * (1 - top[3] / 255));
  const chain = []; let opacity = 1; for (let n = el; n; n = n.parentElement) { chain.unshift(n); opacity *= +getComputedStyle(n).opacity; }
  let back = [255, 255, 255]; for (const n of chain) back = over(px(getComputedStyle(n).backgroundColor), back);
  let ink = px(getComputedStyle(el).color); ink = over([...ink.slice(0, 3), ink[3] * opacity], back);
  const [a, b] = [lum(ink), lum(back)].sort((x, y) => y - x); return (a + .05) / (b + .05); })"""


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
def test_every_step_of_the_day_is_readable_and_the_current_one_is_marked(site, dark):
    """The steps not on stage were text at 36% opacity: about 1.8 to 1."""
    async def steps(page):
        await page.eval("document.querySelector('#beat-workout .beat-copy').scrollIntoView({block: 'center', behavior: 'instant'}); true")
        assert await until(page, "!!document.querySelector('#beat-workout.is-active')"), "scrolled to, it is the current step"
        ratios = await page.eval(f"[...document.querySelectorAll('.beat-copy p, .beat-copy h3')].filter(e => e.offsetParent).map({CONTRAST})")
        marks = await page.eval("[...document.querySelectorAll('.beat-copy')].map(c => getComputedStyle(c).boxShadow)")
        return ratios, marks
    ratios, marks = on(f"{site}/pointe/", steps, dark=dark)
    assert ratios and min(ratios) >= 4.5, sorted(ratios)[:5]
    assert len(set(marks)) == 2 and sorted(map(marks.count, set(marks)))[0] == 1, "one step is marked, the others alike"


def test_no_line_of_the_headline_holds_a_single_word(site):
    async def steps(page):
        return await page.eval("""(() => { const h = document.querySelector('.h-hero'), lines = {}, r = document.createRange();
            const walk = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
            for (let n; n = walk.nextNode();) for (const m of n.data.matchAll(/\\S+/g)) {
              r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
              const top = Math.round(r.getBoundingClientRect().top); (lines[top] ||= []).push(m[0]); }
            return Object.values(lines); })()""")
    lines = on(f"{site}/pointe/", steps)
    assert len(lines) > 1 and all(len(line) > 1 for line in lines), lines


def test_the_benchmark_tables_fit_a_laptop_and_no_fact_stands_alone(site):
    async def steps(page):
        over = await page.eval("""[...document.querySelectorAll('table')].filter(t => t.offsetParent).map(t => {
            let box = t.parentElement; while (box && getComputedStyle(box).overflowX === 'visible') box = box.parentElement;
            return box ? t.scrollWidth - box.clientWidth : t.getBoundingClientRect().right - innerWidth; })""")
        facts = await page.eval("""(() => { const f = document.querySelector('.pg-how'); if (!f) return null;
            const tops = [...f.children].map(c => Math.round(c.getBoundingClientRect().top)); return tops.map(t => tops.filter(x => x === t).length); })()""")
        return over, facts
    over, facts = on(f"{site}/pointe/benchmarks/", steps)
    assert over and max(over) <= 1, over
    assert facts and min(facts) > 1, facts


def test_a_film_that_cannot_play_gives_its_picture_back_and_a_retry(site):
    async def steps(page):
        await page.cdp("Network.enable")
        await page.cdp("Network.setBlockedURLs", {"urls": ["*.mp4", "*.webm"]})
        state = """(() => { const f = document.querySelector('[data-film]'), on = q => { const e = f.querySelector(q); return !!e && e.getClientRects().length > 0; };
            return [on('picture img'), on('.film-play'), on('video'), on('.film-failed'), f.querySelector('.film-play').innerText.trim(), document.activeElement === f.querySelector('.film-play')]; })()"""
        await page.eval("document.querySelector('[data-film]').scrollIntoView({block: 'center'}); true")
        before = await page.eval(state)
        for _ in range(2):  # and the retry fails the same way
            await page.eval("document.querySelector('.film-failed').hidden = true; document.querySelector('.film-play').click(); true")
            await until(page, "!document.querySelector('.film-failed').hidden")
        return before, await page.eval(state)
    before, after = on(f"{site}/pointe/", steps)
    assert before[:4] == [True, True, False, False], before
    assert after[:4] == [True, True, False, True] and "Try again" in after[4], after


def test_a_copy_button_copies_the_command_without_its_prompt(site):
    async def steps(page):
        return await page.eval("""(async () => { const got = []; navigator.clipboard.writeText = async t => { got.push(t); };
            const boxes = [...document.querySelectorAll('[data-cmd]')], buttons = boxes.map(b => b.querySelector('button.copy'));
            for (const b of buttons) b.click(); await new Promise(r => setTimeout(r, 50));
            return [got, buttons.every(b => !b.hidden), buttons[0].textContent]; })()""")
    got, shown, label = on(f"{site}/pointe/", steps)
    assert shown and label == "Copied" and len(got) >= 3, got
    assert not any(line.startswith(("$ ", "> ")) for command in got for line in command.splitlines()), got


@pytest.mark.parametrize("path", ["/pointe/", "/pointe/contribute/", "/pointe/docs/install/"])
def test_a_long_command_never_clips_without_a_cue(site, path):
    """On a phone a command wraps, or its box says there is more: the docs pages' code scrolls, with a shadow at its edge."""
    async def steps(page):
        return await page.eval("""[...document.querySelectorAll('pre')].filter(p => p.offsetParent).filter(p => {
            const box = [p, ...p.querySelectorAll('*')].find(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible' ) ;
            return box && !/gradient/.test(getComputedStyle(box).backgroundImage); }).map(p => p.textContent.slice(0, 80))""")
    assert on(site + path, steps, width=390) == []
