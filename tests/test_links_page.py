"""A web address in a reply is a link on the page (ui.html `linked`), in a headless Chrome against the stub Mac
(tests/page_rig.py). Skipped where that Chrome is not installed.

The page finds links by the rule the daemon and the apps follow (tests/fixtures/links.json): only http and https, a
markdown link's text as its name, a long address shortened and still whole in its href. A link opens in a new tab with
no opener and no referrer; the reply's words are text, never markup, whatever they hold. Synthetic addresses.

uv run --locked pytest -q tests/test_links_page.py --runslow
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME  # noqa: E402
from test_mute_page import _close, _page, _until  # noqa: E402
from page_rig import fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "links.json").read_text())
HASHED = "https://pages.example.net/i/0123456789abcdef0123456789abcdef"
HOSTILE = ('Open [the notes](https://docs.example.org/n) or ' + HASHED + '. Not these: [x](javascript:alert(1)) '
           '<img src=x onerror="window.pwned=1"> file:///etc/hosts "><script>window.pwned=2</script>')


def _status():
    s = fixture(sessions=1, connected=True)
    s["talk"] = [{"id": 1, "who": "user", "text": "Where are the pages?", "typed": False, "corrected": False},
                 {"id": 2, "who": "assistant", "text": HOSTILE, "typed": False, "corrected": False, "unread": False}]
    return s


def test_the_page_finds_and_names_links_by_the_shared_rule():
    async def run():
        stub, browser, page = await _page(_status())
        try:
            cases = json.dumps([c["text"] for c in FIXTURE["cases"]])
            got = await page.eval(f"""{cases}.map(t => linkParts(t).map(p => p[0] === 'text' ? p : [p[0], p[1], p[2], linkShown(p[1], p[2])]))""")
            return got, await page.eval("LINK_SHOWN_MAX")
        finally:
            await _close(stub, browser)
    got, most = asyncio.run(run())
    assert most == FIXTURE["shown_max"]
    for case, parts in zip(FIXTURE["cases"], got):
        assert parts == case["parts"], case["text"]


def test_a_reply_shows_its_links_tappable_and_its_words_as_text():
    async def run():
        stub, browser, page = await _page(_status())
        try:
            await _until(page, "document.querySelectorAll('#talk li.bot a').length === 2")
            links = await page.eval("""[...document.querySelectorAll('#talk li.bot a')].map(a =>
                [a.getAttribute('href'), a.target, a.rel, a.textContent, a.title])""")
            line = await page.eval("""(() => { const li = document.querySelector('#talk li.bot');
                return [li.querySelectorAll('img, script').length, li.textContent, window.pwned || 0]; })()""")
            return links, line
        finally:
            await _close(stub, browser)
    links, (markup, text, pwned) = asyncio.run(run())
    assert links == [["https://docs.example.org/n", "_blank", "noopener noreferrer", "the notes", "https://docs.example.org/n"],
                     [HASHED, "_blank", "noopener noreferrer", "pages.example.net/i/0123456789abcdef012…", HASHED]]
    assert markup == 0 and pwned == 0, "a reply's words are never markup"
    assert "[x](javascript:alert(1))" in text and "file:///etc/hosts" in text, "another scheme stays text"
