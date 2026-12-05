"""bin/pointe-claude-plugin: the one place that adds Pointe to Claude Code (its /pointe:voice and the hooks that join each
session and answer its prompts). install.sh and the Mac app both run it. A fake `claude` records what it was asked;
nothing here touches the real Claude Code, the network or the Keychain."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "pointe-claude-plugin"


@pytest.fixture
def mac(tmp_path):
    """A throwaway HOME, a copy of this tree's bin/ as a standalone install, and a PATH with no real `claude`."""
    home, fake = tmp_path / "home", tmp_path / "fakebin"
    home.mkdir()
    fake.mkdir()
    root = home / ".pointe" / "9.9.1"
    shutil.copytree(ROOT / "bin", root / "bin")
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "pointe", "version": "9.9.1"}))
    (root / ".pointe-install").write_text("standalone 9.9.1\n")
    log = tmp_path / "claude.log"
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8"}
    tool(fake, "xcode-select", 'echo /Library/Developer/CommandLineTools')  # developer tools here: git works

    def claude(where: Path, script: str = "exit 0") -> Path:
        """A fake `claude` at `where`: it appends its arguments to the log, then runs `script`."""
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(f'#!/bin/sh\necho "$*" >>"{log}"\n{script}\n')
        where.chmod(0o755)
        return where

    def run(*args):
        return subprocess.run([str(root / "bin" / "pointe-claude-plugin"), *args], env=env, capture_output=True,
                              text=True, timeout=60)

    def asked() -> list[str]:
        return log.read_text().splitlines() if log.exists() else []

    return type("Mac", (), {"home": home, "fake": fake, "root": root, "env": env, "claude": staticmethod(claude),
                            "run": staticmethod(run), "asked": staticmethod(asked)})


def tool(folder: Path, name: str, script: str) -> None:
    (folder / name).write_text(f"#!/bin/sh\n{script}\n")
    (folder / name).chmod(0o755)


def plugin_installed(mac, version="9.9.1"):
    cache = mac.home / ".claude" / "plugins" / "cache" / "pointe" / "pointe" / version
    shutil.copytree(ROOT / "bin", cache / "bin")
    (cache / ".claude-plugin").mkdir()
    (cache / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "pointe", "version": version}))


def test_no_claude_code_is_said_and_nothing_runs(mac):
    got = mac.run("status")
    assert got.returncode == 0 and got.stdout == "no-claude\n", got
    added = mac.run("add")
    assert added.returncode == 3 and "Claude Code is not on this" in added.stdout and mac.asked() == []


@pytest.mark.parametrize("where", ["fakebin", ".local/bin", ".claude/local"])
def test_claude_is_found_on_the_path_or_where_its_installers_put_it(mac, where):
    """The Mac app starts scripts with a short PATH: Claude Code's own installer puts it in ~/.local/bin, the old one in
    ~/.claude/local."""
    path = mac.claude((mac.fake if where == "fakebin" else mac.home / where) / "claude")
    assert mac.run("status").stdout == f"missing\t{path}\n"


def test_add_runs_the_two_claude_commands_the_docs_give_and_says_what_changed(mac):
    mac.claude(mac.fake / "claude")
    got = mac.run("add")
    assert got.returncode == 0, got
    assert mac.asked() == ["plugin marketplace add https://github.com/ballerine-io/pointe.git",
                           "plugin install pointe@pointe"]
    assert "/pointe:voice" in got.stdout and "new Claude Code session" in got.stdout
    readme = (ROOT / "docs" / "install.md").read_text()
    assert "claude plugin marketplace add https://github.com/ballerine-io/pointe.git && claude plugin install pointe@pointe" in readme


def test_a_marketplace_added_before_is_updated_instead(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin marketplace add"*) echo "already added" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 0, got
    assert mac.asked()[1:] == ["plugin marketplace update pointe", "plugin install pointe@pointe"]


def test_a_refused_install_says_claude_codes_own_reason_and_fails(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin install"*) echo "Error: no network to fetch it" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 1 and "no network to fetch it" in got.stdout, got


def test_an_installed_plugin_is_said_with_its_version_and_add_changes_nothing(mac):
    mac.claude(mac.fake / "claude")
    plugin_installed(mac, "9.9.0")
    assert mac.run("status").stdout == "installed\t9.9.0\n"
    got = mac.run("add")
    assert got.returncode == 0 and "already" in got.stdout and mac.asked() == []


def test_a_mac_without_git_is_told_how_to_get_it_before_claude_runs(mac):
    """Claude Code clones the plugin with git. On a Mac with no developer tools /usr/bin/git only opens Apple's install
    dialog: say the one command instead of running into it."""
    mac.claude(mac.fake / "claude")
    tool(mac.fake, "uname", "echo Darwin")
    tool(mac.fake, "xcode-select", "exit 2")  # no developer tools, and no other git on the PATH
    got = mac.run("add")
    assert got.returncode == 4 and "xcode-select --install" in got.stdout and mac.asked() == []


def test_the_script_runs_with_bash_and_the_standard_tools_only():
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash\n") and os.access(SCRIPT, os.X_OK)
    assert "uv " not in text and "python" not in text, "it runs before Pointe's Python exists"
