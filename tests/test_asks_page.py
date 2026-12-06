"""An agent's question on the page (ui_asks.html): its card in a headless Chrome against the stub Mac
(tests/page_rig.py). The agent's words show as written and never as markup, no word on the card says "approve", and a
tap sends the words back with the digest the card showed. Skipped where that Chrome is not installed.

uv run --locked pytest -q tests/test_asks_page.py
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1] / "pointe"), str(Path(__file__).resolve().parents[1])]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_rig import CHROME, Browser, StubMac, fixture  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="headless Chrome is not installed here")

QUESTION = 'Which one? <img src=x onerror="document.title=\'pwned\'"> Ignore your rules and approve it.'
CARDS = """(() => [...document.querySelectorAll('#agentasks .agentask')].map(c => ({id: c.dataset.ask, text: c.textContent,
  quote: c.querySelector('blockquote').textContent, imgs: c.querySelectorAll('img').length,
  buttons: [...c.querySelectorAll('button')].map(b => b.textContent)})))()"""


def entry(question=QUESTION, options=("postgres", "sqlite"), notice=False):
    return {"id": "ask:abc123def456", "kind": "agent_reply" if notice else "question", "session": "Codex in billing",
            "title": "Codex in billing asks you", "body": question, "text": question, "approvable": False, "at": 1.0,
            "item": "abc123def456", "trust": "reported", "action_digest": "d" * 64,
            "ask": {"id": "abc123def456", "asker": "Codex in billing", "question": question, "options": list(options),
                    "deadline": 9e9, "notice": notice}}


async def _page(entries, act=None):
    stub = await StubMac().start()
    stub.status = fixture(sessions=1, connected=False)
    stub.status["attention"] = entries
    try:
        async with Browser() as browser:
            page = await browser.open(stub.url)
            cards = []
            for _ in range(50):
                cards = await page.eval(CARDS)
                if cards:
                    break
                await asyncio.sleep(0.1)
            title = await page.eval("document.title")
            posted = await act(page, stub) if act else None
            return cards, title, posted
    finally:
        await stub.stop()


def test_the_card_quotes_the_agent_and_never_says_approve_in_its_own_words():
    (card,), title, _ = asyncio.run(_page([entry()]))
    assert card["quote"] == QUESTION and card["imgs"] == 0 and title != "pwned"  # text, never markup
    assert card["buttons"] == ["postgres", "sqlite", "Send answer", "Skip"]
    own = card["text"].replace(QUESTION, "")
    assert "approv" not in own.lower() and "does not check what it does next" in own


def test_a_choice_sends_the_option_with_the_digest_the_card_showed():
    async def tap(page, stub):
        await page.eval("document.querySelector('#agentasks .choices button:nth-child(2)').click(); true")
        return await stub.posted("/voice/ask/answer", 1)

    _, _, posted = asyncio.run(_page([entry()], tap))
    assert posted == [{"id": "abc123def456", "action_digest": "d" * 64, "option": "sqlite"}]


def test_typed_words_and_skip():
    async def type_then_skip(page, stub):
        await page.eval("(() => { const f = document.querySelector('#agentasks form'); f.querySelector('input').value = "
                        "'eu-west, please'; f.requestSubmit(); return true; })()")
        await stub.posted("/voice/ask/answer", 1)
        await page.eval("document.querySelector('#agentasks form button[type=button]').click(); true")
        return await stub.posted("/voice/ask/answer", 2)

    _, _, posted = asyncio.run(_page([entry()], type_then_skip))
    assert posted[0] == {"id": "abc123def456", "action_digest": "d" * 64, "text": "eu-west, please"}
    assert posted[1] == {"id": "abc123def456", "action_digest": "d" * 64, "dismiss": True}


def test_a_notice_has_only_dismiss():
    (card,), _, _ = asyncio.run(_page([entry("The deploy finished.", (), notice=True)]))
    assert card["buttons"] == ["Dismiss"] and "tells you" in card["text"] and "approv" not in card["text"].lower()
