"""The scoped yes on the screens: the setting "Never approve for the whole session" in Settings → Permissions, and each
request a scoped yes approves again as a line with Stop. The words are scoped_yes.COPY on the page and in both apps, and
the page saves the daemon's key.

    uv run --locked --group test-tools pytest -q tests/test_scoped_yes_ui.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).parent)]

from pointe import scoped_yes  # noqa: E402
from test_new_session_ui import PAGE, page_dict, swift_enum  # noqa: E402

SWIFT = ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "ScopedYes.swift"


def test_the_page_the_iphone_and_the_mac_say_the_daemons_words():
    page = page_dict("SCOPED_COPY")
    assert page == scoped_yes.COPY
    apps = swift_enum(SWIFT, "ScopedYesCopy")
    for key, words in scoped_yes.COPY.items():
        if "{n}" in words:  # a function in the apps: its words around the number
            head, tail = words.split("{n}")
            assert f'"{head}\\(n){tail}"' in SWIFT.read_text(), key
        else:
            assert apps[key] == words, f"{key}: the apps and the daemon differ"


def test_the_setting_is_in_settings_permissions_and_saves_the_daemons_key():
    group = PAGE[PAGE.index('<section class="group" id="g-permissions">'):]
    group = group[:group.index("</section>")]
    assert f"<h3>{scoped_yes.COPY['section']}</h3>" in group
    assert f'<input type="checkbox" id="pref-never-session"> {scoped_yes.COPY["setting"]}</label>' in group
    assert "settingsJump('g-permissions')\">Permissions</button>" in PAGE
    assert f"'{scoped_yes.PREF}': $('pref-never-session').checked" in PAGE
    assert f"$('pref-never-session').checked = prefs['{scoped_yes.PREF}'] === true" in PAGE


def test_stop_on_the_card_calls_the_revoke_route():
    line = PAGE[PAGE.index("function scopedLine("):]
    line = line[:line.index("\n  }\n")]
    assert "'/voice/scoped-yes/revoke'" in line and "session: x.name, id: v.id" in line
    assert re.search(r"x\.approving_again \|\| \[\]", PAGE)
