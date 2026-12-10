"""The words the docs use for a control are the words the screen shows: a renamed button left the docs teaching the old
name ("Enrol my voice" after the page and the apps said "Teach my voice")."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _page_button(element: str) -> str:
    """The idle label the page gives a button, from its own `text('<id>', cond ? 'when set' : 'idle')` call."""
    page = (ROOT / "pointe" / "ui.html").read_text()
    found = re.search(rf"text\('{element}', [^?]+\? '[^']*' : '([^']+)'\)", page)
    assert found, f"ui.html no longer labels #{element} this way: update this test"
    return found.group(1)


def _prose(path: Path) -> str:
    """The doc without code spans, fenced code and its API sections: wire names (`enrol`, `enrolled`) stay."""
    text = re.sub(r"```.*?```", "", path.read_text(), flags=re.S)
    text = text.split("\n## API", 1)[0]
    return re.sub(r"`[^`]*`", "", text)


def test_the_voice_lock_docs_name_the_pages_button_and_its_verb():
    button = _page_button("vl-enrolbtn")
    doc = ROOT / "docs" / "features" / "voice-lock.md"
    assert f"Settings → Voice lock → {button}" in doc.read_text(), button
    for path in (doc, ROOT / "docs" / "features" / "README.md"):
        stale = re.findall(r"\b[Ee]nrol\w*", _prose(path))
        assert not stale, f"{path.name} says {sorted(set(stale))}; the screens say {button!r}"
