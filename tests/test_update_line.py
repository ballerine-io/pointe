"""What the screens need to say "Pointe was updated to 0.13.0: <subject>" (pointe/changelog.py): the running version's
line from CHANGELOG.md, which the plugin ships, and its section's anchor on GitHub. No network. /voice/status carries it
as `changelog`; nothing for a version the file has no line for (a development checkout).

    uv run pytest -q tests/test_update_line.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pointe import changelog  # noqa: E402

TEXT = """# Changelog

Intro.

## 0.13 (beta)

- **0.13.0** (2026-12-15, beta): The inbox on the iPhone, a line when Pointe was updated, and tell me when it is done
## 0.12 (beta)

- **0.12.6** (2026-12-03, beta): An ordinary word no longer picks a session
- **0.12.5** (2026-12-02, beta): Older words

  What is in it:
  - **0.12.4** (not a version line: indented)
"""


def test_a_versions_line_is_its_subject_and_its_sections_anchor():
    assert changelog.line("0.13.0", TEXT) == {
        "version": "0.13.0", "subject": "The inbox on the iPhone, a line when Pointe was updated, and tell me when it is done",
        "anchor": "013-beta"}
    assert changelog.line("0.12.6", TEXT)["anchor"] == "012-beta"


def test_a_version_with_no_line_has_none():
    assert changelog.line("0.12.4", TEXT) is None, "an indented line is not a version's"
    assert changelog.line("dev", TEXT) is None and changelog.line("", TEXT) is None


def test_the_shipped_changelog_has_a_line_for_the_shipped_version():
    import json

    version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
    got = changelog.running(version)
    assert got and got["version"] == version and got["subject"] and "—" not in got["subject"]
    assert got["anchor"].replace("-", "").replace("beta", "").isdigit(), got["anchor"]


def test_the_github_anchor_is_the_headings_slug():
    assert changelog.slug("0.12 (beta)") == "012-beta"
    assert changelog.slug("1.0") == "10"


def test_the_daemons_status_carries_it(monkeypatch):
    from pointe import daemon

    monkeypatch.setattr(daemon, "VERSION", "0.12.6")
    view = daemon._changelog_view()
    assert view["version"] == "0.12.6" and view["anchor"] == "012-beta" and view["subject"]
    monkeypatch.setattr(daemon, "VERSION", "dev")
    assert daemon._changelog_view() is None
