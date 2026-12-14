"""Join every Claude Code session on the screens: a switch in Settings → New sessions on the page, the iPhone and the
Mac. The words are auto_join.COPY everywhere, and the page saves the daemon's key, sending it only when changed (turning
it on is refused from a page opened over the network, and that must not refuse the rest of Settings).

    uv run --locked --group test-tools pytest -q tests/test_auto_join_ui.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT), str(Path(__file__).parent)]

from pointe import auto_join  # noqa: E402
from test_new_session_ui import PAGE, page_dict, swift_enum  # noqa: E402

SWIFT = ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "AutoJoin.swift"
SETTINGS = ROOT / "apps" / "PointeKit" / "Sources" / "PointeUI" / "CallSettings.swift"


def test_the_page_the_iphone_and_the_mac_say_the_daemons_words():
    assert page_dict("AUTO_JOIN_COPY") == auto_join.COPY
    assert swift_enum(SWIFT, "AutoJoinCopy") == auto_join.COPY


def test_the_switch_is_in_new_sessions_and_saves_the_daemons_key_when_changed():
    group = PAGE[PAGE.index('<section class="group" id="g-newsessions">'):]
    group = group[:group.index("</section>")]
    assert f'<input type="checkbox" id="pref-auto-join"> {auto_join.COPY["setting"]}</label>' in group
    assert f"autoJoinLoaded = prefs['{auto_join.PREF}'] !== false;" in PAGE  # absent is on: the default
    assert f"return on === autoJoinLoaded ? {{}} : {{'{auto_join.PREF}': on}};" in PAGE
    assert "...autoJoinPrefs()" in PAGE


def test_both_apps_have_the_switch_beside_the_new_sessions_setting():
    view = SETTINGS.read_text()
    assert 'accessibilityIdentifier("autoJoinSetting")' in view
    assert "Label(AutoJoinCopy.setting" in view and "Text(AutoJoinCopy.hint)" in view
    assert view.index('"autoJoinSetting"') < view.index('"newSessionPermissionsSetting"')
