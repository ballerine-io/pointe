"""A Mac paired as a node (its node.json names its hub) stays one through an update. Before, every update on a Mac took the
hub's path: it installed the voice packages, took the node's role away, and, with the node running, waited for a
version a node's status never names, so the update was undone each time. Nothing here reaches a keychain: install.sh
calls no `security`, and the `mac` fixture's PATH holds a fake one."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install import UV, install, mac, releases, sha_of  # noqa: E402,F401

pytestmark = pytest.mark.skipif(UV is None, reason="needs uv")
LINE = "pointe://hub?v=1&host=127.0.0.1&port=1&fp=" + "ab" * 32 + "&code=ABCD-EFGH"


@pytest.fixture
def darwin(mac):
    """The same throwaway HOME, with `uname` saying Darwin (CI also runs this file on Linux)."""
    (mac.fake / "uname").write_text('#!/bin/sh\n[ "$1" = -s ] && echo Darwin || /usr/bin/uname "$@"\n')
    (mac.fake / "uname").chmod(0o755)
    return mac


def test_an_update_of_a_mac_that_joined_a_hub_stays_a_node(darwin, releases):
    install(darwin, releases["9.9.1"], "9.9.1", "--sha256", sha_of(releases["9.9.1"]), "--join", LINE)
    state = Path(darwin.env["CLAUDE_VOICE_STATE"])
    assert (state / "role").read_text().strip() == "node"
    (state / "node.json").write_text('{"hub": {"name": "studio", "host": "127.0.0.1", "port": 1, "fp": "' + "ab" * 32 + '"}}')
    got = darwin.sh(darwin.link, "update", "--yes", "--version", "9.9.2", "--url", releases["9.9.2"].as_uri())
    assert got.returncode == 0, got.stdout + got.stderr
    assert "skip      the voice packages" in got.stdout and "install   Pointe's Python packages" not in got.stdout
    assert not (darwin.pointe_home / ".venvs" / "9.9.2").exists()
    assert (state / "role").read_text().strip() == "node"


def test_a_mac_that_left_its_hub_becomes_a_hub_again(darwin, releases):
    install(darwin, releases["9.9.1"], "9.9.1", "--sha256", sha_of(releases["9.9.1"]), "--join", LINE)
    state = Path(darwin.env["CLAUDE_VOICE_STATE"])
    assert (state / "role").read_text().strip() == "node" and not (state / "node.json").exists()  # as after node leave
    got = darwin.sh(darwin.link, "update", "--yes", "--version", "9.9.2", "--url", releases["9.9.2"].as_uri())
    assert got.returncode == 0, got.stdout + got.stderr
    assert "install   Pointe's Python packages" in got.stdout and not (state / "role").exists()


def test_a_mac_node_known_only_by_its_node_json_stays_a_node(darwin, releases):
    install(darwin, releases["9.9.1"], "9.9.1", "--sha256", sha_of(releases["9.9.1"]), "--join", LINE)
    state = Path(darwin.env["CLAUDE_VOICE_STATE"])
    (state / "role").unlink()  # a node that paired with pointe node join after a plain install has no role file
    (state / "node.json").write_text('{"hub": {"name": "studio", "host": "127.0.0.1", "port": 1, "fp": "' + "ab" * 32 + '"}}')
    got = darwin.sh(darwin.link, "update", "--yes", "--version", "9.9.2", "--url", releases["9.9.2"].as_uri())
    assert got.returncode == 0 and "skip      the voice packages" in got.stdout, got.stdout + got.stderr
