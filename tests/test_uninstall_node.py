"""`pointe uninstall` on a node paired with a hub tells the hub first (`pointe node leave`), while the node still runs:
uninstalled without it, the hub listed the machine for ever. footprint's list is replaced here, so nothing asks the
Keychain; the commands are stand-ins that record their order."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import footprint  # noqa: E402
from pointe import uninstall  # noqa: E402


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(uninstall.footprint, "plan", lambda keys=True: {"own": [], "keys": [], "shared": [], "kept": []})
    return tmp_path / "state"


def _pair(state: Path) -> None:
    (state / "node.json").write_text('{"name": "laptop", "hub": {"name": "studio", "host": "10.0.0.2", "port": 7443}}')


def test_a_paired_node_leaves_its_hub_before_pointe_stops(state):
    _pair(state)
    own = uninstall.plan()["own"]
    leave = next(i for i in own if "pointe node leave" in i.what)
    assert "studio" in leave.what and leave.command == (str(ROOT / "bin" / "pointe"), "node", "leave")
    assert own.index(leave) < next(n for n, i in enumerate(own) if i.what == uninstall.STOP_WHAT)


def test_a_machine_that_is_no_node_has_nothing_to_leave(state):
    assert not [i for i in uninstall.plan()["own"] if "node leave" in i.what]
    (state / "node.json").write_text("not json")
    assert not [i for i in uninstall.plan()["own"] if "node leave" in i.what]


def test_the_leave_runs_first_and_its_words_are_shown(state, tmp_path, monkeypatch, capsys):
    """What `pointe node leave` printed (whether the hub was told) is the line a person needs, not a bare done."""
    _pair(state)
    order = tmp_path / "order"
    leave = footprint.Item("Leave the hub studio (pointe node leave)", tell=True,
                           command=("sh", "-c", f'echo leave >> "{order}"; echo "Left studio. The node was not running, so '
                                                f'studio still lists this machine: pointe hub revoke laptop there."'))
    stop = footprint.Item(uninstall.STOP_WHAT, command=("sh", "-c", f'echo stop >> "{order}"'))
    rest = footprint.Item("a file", command=("sh", "-c", f'echo rest >> "{order}"'))
    monkeypatch.setattr(uninstall, "plan", lambda: {"own": [leave, stop, rest], "keys": [], "shared": [], "by_hand": []})
    monkeypatch.setattr(uninstall, "plugin_left", lambda: False)
    assert uninstall.main(["--yes"]) == 0
    assert order.read_text().split() == ["leave", "stop", "rest"]
    assert "pointe hub revoke laptop there" in capsys.readouterr().out
