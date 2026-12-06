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
    """A throwaway HOME, a copy of this tree's bin/ as a standalone install, and no way to the real `claude`: a PATH
    without it, system folders under the test's own root, and a login shell that sees only that PATH."""
    home, fake = tmp_path / "home", tmp_path / "fakebin"
    home.mkdir()
    fake.mkdir()
    root = home / ".pointe" / "9.9.1"
    shutil.copytree(ROOT / "bin", root / "bin")
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "pointe", "version": "9.9.1"}))
    (root / ".claude-plugin" / "marketplace.json").write_text((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    (root / ".pointe-install").write_text("standalone 9.9.1\n")
    log = tmp_path / "claude.log"
    system = tmp_path / "system"
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8",
           "POINTE_SYSTEM_ROOT": str(system), "SHELL": str(fake / "login-shell")}
    tool(fake, "login-shell", 'exec /bin/sh -c "$2"')  # `$SHELL -lc '<command>'`, with the test's PATH only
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

    return type("Mac", (), {"home": home, "fake": fake, "root": root, "env": env, "system": system, "claude": staticmethod(claude),
                            "run": staticmethod(run), "asked": staticmethod(asked)})


def tool(folder: Path, name: str, script: str) -> None:
    (folder / name).write_text(f"#!/bin/sh\n{script}\n")
    (folder / name).chmod(0o755)


def plugin_installed(mac, version="9.9.1", market="pointe"):
    cache = mac.home / ".claude" / "plugins" / "cache" / market / "pointe" / version
    shutil.copytree(ROOT / "bin", cache / "bin")
    (cache / ".claude-plugin").mkdir()
    (cache / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "pointe", "version": version}))


def test_no_claude_code_is_said_and_nothing_runs(mac):
    got = mac.run("status")
    assert got.returncode == 0 and got.stdout == "no-claude\n", got
    added = mac.run("add")
    assert added.returncode == 3 and "Claude Code is not on this" in added.stdout and mac.asked() == []


@pytest.mark.parametrize("where", ["fakebin", ".local/bin", ".claude/local", ".npm-global/bin", ".volta/bin",
                                   ".nvm/versions/node/v22.11.0/bin", ".bun/bin", "system:/opt/homebrew/bin"])
def test_claude_is_found_on_the_path_or_where_its_installers_put_it(mac, where):
    """The Mac app starts scripts with a short PATH: Claude Code's own installer puts it in ~/.local/bin, the old one in
    ~/.claude/local, npm under nvm, Volta or a global prefix, Homebrew in its own folder."""
    folder = mac.fake if where == "fakebin" else mac.system / where[8:].lstrip("/") if where.startswith("system:") \
        else mac.home / where
    path = mac.claude(folder / "claude")
    assert mac.run("status").stdout == f"missing\t{path}\n"


def test_claude_is_found_where_the_login_shell_finds_it(mac, tmp_path):
    """Anywhere else a person's own login shell puts on the PATH (a custom npm prefix)."""
    path = mac.claude(tmp_path / "custom" / "bin" / "claude")
    tool(mac.fake, "login-shell", f'PATH="{path.parent}:$PATH" exec /bin/sh -c "$2"')
    assert mac.run("status").stdout == f"missing\t{path}\n"


def test_add_takes_the_plugin_from_this_installed_folder_so_it_is_this_version(mac):
    """The installed folder is the marketplace: the plugin is the version this install is, checked as it was, and no git
    or network is needed (a GitHub marketplace takes main, and needs git)."""
    mac.claude(mac.fake / "claude")
    got = mac.run("add")
    assert got.returncode == 0, got
    assert mac.asked() == [f"plugin marketplace add {mac.root.resolve()}", "plugin marketplace update pointe",
                           "plugin install pointe@pointe"]
    assert "/pointe:voice" in got.stdout and "New Claude Code sessions join the voice" in got.stdout and "hook" in got.stdout


def test_a_marketplace_added_before_is_pointed_here_and_updated(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin marketplace add"*) echo "already added" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 0, got
    assert mac.asked()[1:] == ["plugin marketplace update pointe", "plugin install pointe@pointe"]


def test_an_older_plugin_is_stale_and_update_brings_it_to_this_version(mac):
    """After pointe update the plugin follows the new folder: Claude Code reads a folder marketplace from where it is,
    so the update points it at the new one before the old folder goes."""
    mac.claude(mac.fake / "claude")
    plugin_installed(mac, "9.9.0")
    assert mac.run("status").stdout == "stale\t9.9.0\tpointe\n"
    got = mac.run("update")
    assert got.returncode == 0, got
    assert mac.asked() == [f"plugin marketplace add {mac.root.resolve()}", "plugin marketplace update pointe",
                           "plugin update pointe@pointe"]
    assert mac.run("add").returncode == 0 and len(mac.asked()) == 6, "add of a stale plugin updates it too"


def test_a_plugin_from_another_marketplace_counts_and_is_never_added_twice(mac):
    mac.claude(mac.fake / "claude")
    plugin_installed(mac, "9.9.1", market="friends")
    assert mac.run("status").stdout == "installed\t9.9.1\tfriends\n"
    got = mac.run("add")
    assert got.returncode == 0 and "friends" in got.stdout and mac.asked() == [], got
    plugin_installed(mac, "9.9.0", market="friends")
    for f in (mac.home / ".claude" / "plugins" / "cache" / "friends" / "pointe" / "9.9.1").iterdir():
        shutil.rmtree(f) if f.is_dir() else f.unlink()
    (mac.home / ".claude" / "plugins" / "cache" / "friends" / "pointe" / "9.9.1").rmdir()
    got = mac.run("update")
    assert got.returncode == 1 and "claude plugin uninstall pointe@friends" in got.stdout and mac.asked() == [], got


def test_a_refused_install_says_claude_codes_own_reason_and_fails(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin install"*) echo "Error: no network to fetch it" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 1 and "no network to fetch it" in got.stdout, got


def test_an_installed_plugin_is_said_with_its_version_and_add_changes_nothing(mac):
    mac.claude(mac.fake / "claude")
    plugin_installed(mac, "9.9.2")
    assert mac.run("status").stdout == "installed\t9.9.2\tpointe\n"
    got = mac.run("add")
    assert got.returncode == 0 and "already" in got.stdout and mac.asked() == []


def test_a_mac_without_the_developer_tools_still_gets_the_plugin(mac):
    """The plugin comes from the installed folder: no git, so no "install the developer tools" dialog."""
    mac.claude(mac.fake / "claude")
    tool(mac.fake, "uname", "echo Darwin")
    tool(mac.fake, "xcode-select", "exit 2")
    assert mac.run("add").returncode == 0 and mac.asked()[-1] == "plugin install pointe@pointe"


def test_the_script_runs_with_bash_and_the_standard_tools_only():
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash\n") and os.access(SCRIPT, os.X_OK)
    assert "uv " not in text and "python" not in text, "it runs before Pointe's Python exists"


def test_the_mac_app_and_the_installer_say_what_the_plugin_adds():
    """Under the default-on "Also add Pointe to Claude Code" box and in install.sh's plan: one line, the same words."""
    import re
    copy = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "MacCopy.swift").read_text()
    line = re.search(r'static let claudeCodeJoins = "([^"]*)"', copy).group(1)
    assert "join the voice" in line and "permission prompts" in line and "hook" in line
    assert line in (ROOT / "install.sh").read_text()
    panels = (ROOT / "apps" / "macos" / "PointeMac" / "Panels.swift").read_text()
    assert "MacCopy.claudeCodeJoins" in panels
    missing = re.search(r'static let claudeCodeMissing = "([^"]*)"', copy).group(1)
    assert "README" not in missing, "a person who installed the app from a DMG has no README"
