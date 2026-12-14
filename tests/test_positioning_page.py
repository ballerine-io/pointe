"""The page's words for the modes and the sessions, and a held request in the sessions list.

The modes are "All sessions" and "One session"; the line under the state counts sessions ("3 sessions · 1 needs
you"), as the apps' line does (CallView.subtitle). A held request in the sessions list reads like the first lines of
its inbox card, tool then what runs ("Bash: rm -rf build && make test"), never the JSON the daemon sends. The page
runs in a headless Chrome against the stub Mac (tests/page_rig.py); skipped where that Chrome is not installed.
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

LIVE = "call.state = 'live'; call.rtt = 23; render();"
SHOWN = """(() => ({
  modes: [...document.querySelectorAll('#modesec .seg button')].filter(b => !b.hidden).map(b => b.textContent),
  help: document.getElementById('modehelp').textContent,
  sub: document.getElementById('sub').textContent,
  why: [...document.querySelectorAll('#list .s .why')].map(e => e.textContent),
  label: [...document.querySelectorAll('#list .s .nm')].map(e => e.getAttribute('aria-label')),
  body: document.body.innerText,
}))()"""


def _shown(status: dict) -> dict:
    async def run():
        stub = await StubMac().start()
        stub.status = status
        try:
            async with Browser() as browser:
                page = await browser.open(stub.url)
                await page.eval(LIVE)
                await asyncio.sleep(0.6)
                return await page.eval(SHOWN)
        finally:
            await stub.stop()
    return asyncio.run(run())


def _held(request: str) -> dict:
    status = fixture(sessions=3, connected=True, approval=True)
    status["sessions"][1]["request"] = request
    return status


def test_the_modes_and_the_line_under_the_state_count_sessions_in_plain_words():
    got = _shown(fixture(sessions=3, connected=True, approval=True))
    assert got["modes"] == ["All sessions", "One session"], got["modes"]
    assert got["sub"].startswith("3 sessions · 1 needs you"), got["sub"]
    assert "rchestrat" not in got["body"], [line for line in got["body"].splitlines() if "rchestrat" in line]
    focused = fixture(sessions=3, connected=True)
    focused["mode"] = "session"
    assert _shown(focused)["sub"].startswith("Focused on s0-shop")


def test_a_held_command_in_the_sessions_list_reads_like_its_inbox_card():
    got = _shown(_held('Bash\n' + json.dumps({"command": "rm -rf build && make test", "timeout": 120000})))
    assert got["why"] == ["Bash: rm -rf build && make test"], got["why"]
    assert any(l and l.endswith("needs approval: Bash: rm -rf build && make test") for l in got["label"]), got["label"]


def test_a_file_tool_shows_its_path_and_a_tool_run_elsewhere_its_folder():
    assert _shown(_held('Edit\n' + json.dumps({"file_path": "/p/repo/src/app.py", "old_string": "a", "new_string": "b"})))["why"] \
        == ["Edit: /p/repo/src/app.py"]
    assert _shown(_held('Bash in /p/other\n' + json.dumps({"command": "ls"})))["why"] == ["Bash in /p/other: ls"]
    assert _shown(_held('WebFetch\n' + json.dumps({"url": "https://a.example", "prompt": "read"})))["why"] \
        == ["WebFetch: prompt: read · url: https://a.example"]


def test_a_long_or_multi_line_command_is_cut_and_never_hides_a_second_line():
    long = "pytest -q " + " ".join(f"tests/test_{i}.py" for i in range(40))
    why = _shown(_held('Bash\n' + json.dumps({"command": long})))["why"][0]
    assert why.startswith("Bash: pytest -q tests/test_0.py") and why.endswith("…") and len(why) <= 121, why
    two = _shown(_held('Bash\n' + json.dumps({"command": "echo a\nrm -rf ~"})))["why"][0]
    assert two == "Bash: echo a ↳ rm -rf ~", two


def test_a_request_from_an_older_mac_is_shown_as_it_came():
    assert _shown(_held("Bash(rm -rf build && make test)"))["why"] == ["Bash(rm -rf build && make test)"]
