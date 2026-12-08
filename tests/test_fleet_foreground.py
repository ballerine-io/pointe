"""The fleet tier a session is in by an event (scale.py) was called "focus". With the arbiter, the user's Focus
(memory.focus_links) decides what is said, and the model would read both words in one call: list_sessions' state
"focus" and "outside your focus". So from the switch-over the tier is "foreground" (dev/patches/fleet-foreground.patch,
applied with dev/patches/arbiter.patch). Before it, these are skipped. Names are invented.

uv run pytest -q tests/test_fleet_foreground.py
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT / "pointe"), str(ROOT)]
sys.path.insert(0, str(Path(__file__).parent))

import scale  # noqa: E402
from test_orchestrator import d  # noqa: E402,F401  (d is the daemon fixture)


@pytest.fixture
def switched(d):  # noqa: F811
    if not hasattr(d, "_arbiter_item"):
        pytest.skip("the switch-over patches are not applied to this tree (dev/patches)")
    return d


def test_no_session_state_the_model_can_ask_for_is_called_focus(switched):
    assert "focus" not in scale.STATES and "foreground" in scale.STATES
    tool = next(t for t in switched.TOOLS.standard_tools if t.name == "list_sessions")
    assert tool.properties["state"]["enum"] == list(scale.STATES)


def test_the_tiers_in_voice_context_say_foreground(switched):
    assert set(switched.fleet_view()["tiers"]) == {"foreground", "background", "quiet"}


def test_list_sessions_keeps_the_foreground_rows_for_the_new_word(switched):
    rows = [{"name": "juniper", "tier": scale.FOCUS}, {"name": "skiff", "tier": scale.BACKGROUND}]
    assert [r["name"] for r in scale.select(rows, state="foreground")[0]] == ["juniper"]


def test_the_old_word_is_still_understood_when_a_model_sends_it(switched):
    """A model that learned "focus" before the rename, or a client that saved it, still gets the foreground rows."""
    rows = [{"name": "juniper", "tier": scale.FOCUS}, {"name": "skiff", "tier": scale.BACKGROUND}]
    assert [r["name"] for r in scale.select(rows, state="focus")[0]] == ["juniper"]
