"""The running version's line from CHANGELOG.md, which the plugin ships beside this code: its subject, and the anchor of
its section on GitHub (CHANGELOG.md#013-beta), so a screen can say "Pointe was updated to 0.13.0: <subject>" with a
"What's new" link. No network. Standard library only."""

import re
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
_SECTION = re.compile(r"^## (.+?)\s*$")
_LINE = re.compile(r"^- \*\*([^*\s]+)\*\* \([^)]*\): (.+?)\s*$")  # "- **0.12.6** (2026-12-03, beta): subject"


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, only letters, digits, spaces and hyphens kept, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def line(version: str, text: str) -> dict | None:
    """{version, subject, anchor} for `version`'s line in `text`; None when it has none (a development checkout)."""
    if not version:
        return None
    section = ""
    for raw in text.splitlines():
        if m := _SECTION.match(raw):
            section = m.group(1)
        elif (m := _LINE.match(raw)) and m.group(1) == version:
            return {"version": version, "subject": m.group(2), "anchor": slug(section)}
    return None


@lru_cache(maxsize=4)
def running(version: str) -> dict | None:
    """The line of the version this Pointe runs, read once from the shipped file."""
    try:
        return line(version, FILE.read_text(encoding="utf-8"))
    except OSError:
        return None
