"""Links are never read out, and always tappable on a screen (pointe/links.py).

A reply that held two web addresses was read aloud character by character, hashes included, and showed on no screen
as a link. The voice now says a short name for each link (its markdown text, a title a session gave it, else "a link
on <host>", links side by side counted), on every path to the mouth; the brain keeps the address in its words so the
screens can show it. tests/fixtures/links.json holds the rule the page (ui.html) and the apps (Links.swift) follow
too. Synthetic addresses throughout.

uv run pytest -q tests/test_links.py
"""

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]

from pointe import brain as brain_module  # noqa: E402
from pointe import links, voices  # noqa: E402

FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "links.json").read_text())
HASHED = "https://pages.example.net/i/0123456789abcdef0123456789abcdef"
OTHER = "https://pages.example.net/i/fedcba9876543210fedcba9876543210"


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda c: c["text"][:40])
def test_the_shared_rule_finds_and_names_each_link(case):
    got = [["text", p[1]] if p[0] == "text" else ["link", p[1], p[2], links.shown(p[1], p[2])] for p in links.parts(case["text"])]
    assert got == case["parts"]
    assert links.spoken(case["text"], {}) == case["spoken"]
    assert "".join(p[1] if p[0] == "text" else p[3] for p in links.parts(case["text"])) == case["text"], "nothing lost"
    assert FIXTURE["shown_max"] == links.SHOWN_MAX


def test_no_address_and_no_hash_is_ever_said():
    said = links.spoken(f"I should have sent these. Summary: {HASHED} Walkthrough: {OTHER} Both need sign-in.", {})
    assert "://" not in said and "0123456789" not in said and "fedcba" not in said
    assert said == ("I should have sent these. Summary: a link on pages.example.net Walkthrough: a link on "
                    "pages.example.net Both need sign-in.")


def test_a_title_a_session_gave_the_link_is_said_when_it_comes_back_bare():
    links.TITLES.clear()
    links.learn(f"Both are up.\n- **Lessons:** [Guided lessons]({OTHER}) has 9 lessons.\n- **Summary:** [Research notes]({HASHED})")
    assert links.spoken(f"Summary: {HASHED} Walkthrough: {OTHER}") == "Summary: Research notes Walkthrough: Guided lessons"
    links.learn(f"[{'a very long name ' * 6}](https://example.com/long)")
    assert "https://example.com/long" not in links.TITLES, "a paragraph is no name"
    for n in range(links.TITLES_KEPT + 5):
        links.learn(f"[page {n}](https://example.com/p/{n})")
    assert len(links.TITLES) == links.TITLES_KEPT and "https://example.com/p/0" not in links.TITLES
    links.TITLES.clear()


def test_the_text_around_a_link_is_changed_and_the_link_kept_whole():
    url = "https://example.com/a_b/c_d.md?x__y=1"
    out = links.shielded(f"Fixed **dedupe_rows** in [the guide]({url}) and {url}.", lambda t: t.replace("_", " ").replace("**", ""))
    assert out == f"Fixed dedupe rows in [the guide]({url}) and {url}."


def test_the_frame_for_the_mouth_says_the_name_and_a_read_out_stays_exact():
    """voices.speak_as builds every line the mouth gets (Pointe's voice and an agent's): the last guard."""
    ref = voices.voice_for(None, "en")
    (frame,) = voices.speak_as(ref, f"It is at {HASHED}.")
    assert frame.text == "It is at a link on pages.example.net."
    (exact,) = voices.speak_as(ref, f"run, word for word: curl {HASHED}", exact=True)
    assert exact.text == f"run, word for word: curl {HASHED}", "a yes approves what was said: a read-out is never shortened"


def test_only_speak_as_makes_a_line_for_the_mouth():
    """A new path to the mouth that built its own frame would skip the link guard."""
    made = {p.name: len(re.findall(r"\bTTSSpeakFrame\(", p.read_text())) for p in (ROOT / "pointe").rglob("*.py")}
    assert {k: v for k, v in made.items() if v} == {"voices.py": 2}, "speak_as, and the voice preview (Settings, Voices)"
    preview = (ROOT / "pointe" / "voices.py").read_text()
    assert "TTSSpeakFrame(text, append_to_context=False)" in preview and "def preview" in preview


def test_the_brain_keeps_the_address_in_what_it_says_and_the_screen_shows():
    url = "https://example.com/search?q=dedupe_rows&x__y=1"
    said = brain_module.speakable(f"**Done.** See [the `retry_count` notes]({url}) or {url}.")
    assert said == f"Done. See [the retry count notes]({url}) or {url}.", "markdown and code names as words, the link whole"


def test_a_link_is_no_path_or_code_to_the_brains_checks():
    async def speak(text):
        pass

    b = brain_module.Brain("gemini:x", "system", [], lambda: "[right now]", speak)
    b.may_stay_silent = lambda: False
    b.append("where is the guide?")
    b._trigger = "where is the guide?"
    assert b.speech_problem("It is in [the guide](https://example.com/docs/guide.md).", False) is None
    assert "path" in b.speech_problem("It is in docs/guide.md.", False), "a path said is still sent back"


def test_the_instructions_tell_the_brain_how_to_give_a_link():
    from pointe import daemon
    rule = next(line for line in daemon.INSTRUCTIONS.splitlines() if "link" in line.lower() and "markdown" in line.lower())
    assert "never" in rule.lower() and "[" in rule and "](" in rule


def test_the_echo_guard_hears_the_name_the_voice_says(monkeypatch):
    from pointe import daemon
    heard = []
    monkeypatch.setattr(daemon.ECHO, "bot_said", heard.append)
    monkeypatch.setattr(daemon.state.floor, "said", lambda text, at: heard.append(text))
    daemon._bot_says(f"It is at {HASHED}.")
    assert heard == ["It is at a link on pages.example.net."] * 2
    assert daemon.state.conversation[-1][1].strip().endswith(f"It is at {HASHED}."), "the screen keeps the address"


def test_a_session_message_names_its_links_for_later(monkeypatch):
    from pointe import daemon
    links.TITLES.clear()
    injector = daemon.FeedInjector.__new__(daemon.FeedInjector)
    monkeypatch.setattr(daemon.FeedInjector, "_parked", lambda self, text: True)
    asyncio.run(injector.inject(f"[shop: claude-code's full final message] Deployed: [Research notes]({HASHED})", True))
    assert links.TITLES == {HASHED: "Research notes"}
    links.TITLES.clear()


def test_every_scan_is_linear_on_hostile_text():
    import time
    for hostile in ("http://-" * 8000, "https://a" + ")" * 80000, "[a](x" * 10000, "[a](" + "(" * 50000):
        started = time.perf_counter()
        links.parts(hostile)
        links.spoken(hostile, {})
        assert time.perf_counter() - started < 2.0, hostile[:12]  # linear: well under 0.1 s; quadratic took seconds


def test_a_nul_in_the_text_never_breaks_the_shield():
    assert brain_module.speakable(f"see \x007\x00 and \x000\x00 {OTHER}") == f"see 7 and 0 {OTHER}"


def test_length_limits_count_a_link_as_its_name():
    from pointe import conversation
    assert conversation.count_words(f"Both are up: [the summary]({HASHED}) and [the walkthrough]({OTHER}).") == 8


def test_a_session_name_is_never_rewritten_inside_an_address(monkeypatch):
    from pointe import daemon
    from pointe.sessions import Session
    s = Session(id="id-p", name="pelican/search-reindex", cwd="/tmp/pelican")
    monkeypatch.setattr(daemon.REGISTRY, "sessions", {s.id: s})
    url = "https://code.example.com/?repo=pelican/search-reindex"
    assert daemon._spoken_names(f"pelican/search-reindex is done: {url}") == f"search reindex is done: {url}"


def _front(monkeypatch):
    from pointe import daemon
    front = daemon.BrainFront.__new__(daemon.BrainFront)
    frames = []

    async def push(frame, *direction):
        frames.append(frame.text)
    front.push_frame = push
    monkeypatch.setattr(daemon.state, "readback", None)
    monkeypatch.setattr(daemon.state, "voice_cut_at", 0.0)
    return daemon, front, frames


def test_what_a_yes_approves_is_said_exact_and_everything_else_by_name(monkeypatch):
    daemon, front, frames = _front(monkeypatch)
    asyncio.run(front._speak(f"run, word for word: curl {HASHED}", "perm-1"))  # a permission's read-out
    asyncio.run(front._speak(f"The question: open {HASHED}?", "ask:7"))  # an agent's question
    asyncio.run(daemon._speak_exact(front, f"Tonight: check {HASHED}. Start it?"))  # a read-back
    asyncio.run(front._speak(f"It is at {HASHED}."))  # the brain's reply
    assert frames == [f"run, word for word: curl {HASHED}", "The question: open a link on pages.example.net?",
                      f"Tonight: check {HASHED}. Start it?", "It is at a link on pages.example.net."]
    assert daemon.state.bot_spoke[-1][1] == f"It is at {HASHED}.", "kept as written: a resume says the rest again"


def test_a_turn_says_the_name_and_the_screen_keeps_the_address(monkeypatch):
    from types import SimpleNamespace
    said = []

    async def speak(text, request_id=None):
        said.append(text)

    async def step(choice, instructions, messages, decls):
        return SimpleNamespace(calls=[{"id": "c1", "name": "speak", "args": {"text": f"**Done.** It is at [the `retry_log` notes]({OTHER}_x)."}}],
                               said="", raw=None, vendor="fake", usage={})

    monkeypatch.setattr(brain_module.vendors, "step", step)
    b = brain_module.Brain("fake:model", "instructions", [], lambda: "[right now]", speak, None)
    b.may_stay_silent = lambda: False
    asyncio.run(b.turn("Where are the notes?"))
    assert said == [f"Done. It is at [the retry log notes]({OTHER}_x)."]
