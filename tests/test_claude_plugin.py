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


def stable(mac) -> Path:
    return mac.root.resolve().parent / ".claude-marketplace"


def listing(*markets: dict) -> str:
    """A fake `claude` that answers `plugin marketplace list --json` as Claude Code 2.1.337 does."""
    return f"""case "$*" in "plugin marketplace list --json") cat <<'JSON'
{json.dumps(list(markets), indent=2)}
JSON
;; esac"""


def test_add_takes_the_plugin_through_a_path_that_never_moves(mac):
    """The marketplace is ~/.pointe/.claude-marketplace, a link to the installed version: an update moves the link, so
    Claude Code never reads a folder that was removed (its "failed to load: cache-miss"). No git, no network."""
    mac.claude(mac.fake / "claude", listing())
    got = mac.run("add")
    assert got.returncode == 0, got
    assert mac.asked() == ["plugin marketplace list --json", f"plugin marketplace add {stable(mac)}",
                           "plugin install pointe@pointe"]
    assert os.readlink(stable(mac)) == "9.9.1", "relative: the folder may move with the home folder"
    assert "/pointe:voice" in got.stdout and "New Claude Code sessions join the voice" in got.stdout and "hook" in got.stdout


def test_the_marketplace_is_registered_by_the_home_folders_own_path(mac, tmp_path):
    """$POINTE_HOME/.claude-marketplace as the person's home names it, not the physical path a link resolves to."""
    os.symlink(mac.home, tmp_path / "home-link")
    mac.env["HOME"] = str(tmp_path / "home-link")
    mac.claude(mac.fake / "claude", listing())
    assert mac.run("add").returncode == 0
    assert mac.asked()[1] == f"plugin marketplace add {tmp_path / 'home-link' / '.pointe' / '.claude-marketplace'}"


def test_a_link_left_dangling_is_pointed_at_this_install(mac):
    os.symlink("9.8.0", stable(mac))
    mac.claude(mac.fake / "claude", listing())
    assert mac.run("add").returncode == 0 and os.readlink(stable(mac)) == "9.9.1"


def test_the_marketplace_at_the_stable_path_is_read_again_not_added(mac):
    mac.claude(mac.fake / "claude", listing({"name": "pointe", "source": "directory", "path": str(stable(mac))}))
    assert mac.run("add").returncode == 0
    assert mac.asked()[1:] == ["plugin marketplace update pointe", "plugin install pointe@pointe"]


def test_a_marketplace_on_an_old_install_folder_is_moved_to_the_stable_path(mac):
    old = mac.root.resolve().parent / "9.9.0"
    mac.claude(mac.fake / "claude", listing({"name": "pointe", "source": "directory", "path": str(old)}))
    plugin_installed(mac, "9.9.0")
    assert mac.run("update").returncode == 0
    assert mac.asked()[1:] == [f"plugin marketplace add {stable(mac)}", "plugin update pointe@pointe"]


@pytest.mark.parametrize("theirs", [{"name": "pointe", "source": "github", "repo": "ballerine-io/pointe"},
                                    {"name": "pointe", "source": "directory", "path": "/Users/x/src/pointe"}])
def test_a_marketplace_the_person_chose_is_never_moved(mac, theirs):
    """A GitHub marketplace, or a clone of their own: added by them, it updates through Claude Code (pointe help update)."""
    mac.claude(mac.fake / "claude", listing(theirs))
    got = mac.run("add")
    assert got.returncode == 0 and mac.asked()[1:] == ["plugin install pointe@pointe"], got
    assert "updates through Claude Code" in got.stdout
    plugin_installed(mac, "9.9.0")
    got = mac.run("update")
    assert got.returncode == 1 and not any("marketplace add" in a or "plugin update" in a for a in mac.asked()), mac.asked()
    assert "claude plugin marketplace update pointe && claude plugin update pointe@pointe" in got.stdout, got.stdout


def test_add_moves_an_installed_plugins_marketplace_off_an_old_folder(mac):
    """install.sh keeps an old folder a Claude Code marketplace still reads, and says to run add with that Claude Code."""
    old = mac.root.resolve().parent / "9.9.0"
    mac.claude(mac.fake / "claude", listing({"name": "pointe", "source": "directory", "path": str(old)}))
    plugin_installed(mac, "9.9.1")
    got = mac.run("add")
    assert got.returncode == 0 and mac.asked() == ["plugin marketplace list --json", f"plugin marketplace add {stable(mac)}"], got


def test_a_claude_code_that_cannot_list_its_marketplaces_is_not_guessed_at(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin marketplace list --json") echo "unknown option" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 1 and "update Claude Code" in got.stdout, got
    assert mac.asked() == ["plugin marketplace list --json"], "no marketplace a person added is moved on a guess"


def compact(*markets: dict) -> str:
    return f"""case "$*" in "plugin marketplace list --json") echo '{json.dumps(list(markets), separators=(",", ":"))}';; esac"""


def test_a_listing_on_one_line_is_never_read_as_no_marketplace(mac):
    """Without Python to read it, JSON on one line (another Claude Code) that names pointe fails closed: a GitHub
    marketplace is never moved because a parse found nothing."""
    mac.claude(mac.fake / "claude", compact({"name": "pointe", "source": "github", "repo": "ballerine-io/pointe"}))
    got = mac.run("add")
    assert got.returncode == 1 and "update Claude Code" in got.stdout, got
    assert mac.asked() == ["plugin marketplace list --json"]


@pytest.mark.parametrize("said,ok", [("", True), ("Configured marketplaces: pointe (GitHub)", False)])
def test_with_the_installs_python_an_empty_listing_is_none_and_text_fails_closed(mac, said, ok):
    import sys
    (mac.root / ".venv" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, mac.root / ".venv" / "bin" / "python")
    mac.claude(mac.fake / "claude", f'case "$*" in "plugin marketplace list --json") echo "{said}";; esac')
    got = mac.run("add")
    assert (got.returncode == 0) is ok and (f"plugin marketplace add {stable(mac)}" in mac.asked()) is ok, got


def test_the_installs_own_python_reads_the_listing_however_it_is_laid_out(mac):
    import sys
    (mac.root / ".venv" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, mac.root / ".venv" / "bin" / "python")
    mac.claude(mac.fake / "claude", compact({"name": "pointe", "source": "github", "repo": "ballerine-io/pointe"}))
    got = mac.run("add")
    assert got.returncode == 0 and mac.asked()[1:] == ["plugin install pointe@pointe"], got
    assert "ballerine-io/pointe" in got.stdout


def test_an_older_plugin_is_stale_and_update_brings_it_to_this_version(mac):
    mac.claude(mac.fake / "claude", listing({"name": "pointe", "source": "directory", "path": str(stable(mac))}))
    plugin_installed(mac, "9.9.0")
    assert mac.run("status").stdout == "stale\t9.9.0\tpointe\n"
    got = mac.run("update")
    assert got.returncode == 0 and "from 9.9.0 to 9.9.1" in got.stdout, got
    assert mac.asked() == ["plugin marketplace list --json", "plugin marketplace update pointe", "plugin update pointe@pointe"]
    assert mac.run("add").returncode == 0 and mac.asked()[-1] == "plugin update pointe@pointe", "add of a stale one updates"


def test_pointes_own_marketplace_is_the_one_said_even_beside_a_newer_one(mac):
    """pointe@pointe is the plugin this install keeps current: a newer one from elsewhere does not hide it."""
    mac.claude(mac.fake / "claude", listing())
    plugin_installed(mac, "9.9.0")
    plugin_installed(mac, "9.9.5", market="friends")
    assert mac.run("status").stdout == "stale\t9.9.0\tpointe\n"


def test_a_plugin_from_another_marketplace_counts_and_is_never_added_twice(mac):
    mac.claude(mac.fake / "claude", listing())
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


def test_a_slow_login_shell_holds_the_search_up_for_seconds_only(mac):
    tool(mac.fake, "login-shell", "sleep 30")
    import time
    t = time.monotonic()
    assert mac.run("status").stdout == "no-claude\n"
    assert time.monotonic() - t < 25  # 50 looks, 0.1 s apart, take longer on a busy machine; the shell sleeps 30


def test_a_refused_install_says_claude_codes_own_reason_and_fails(mac):
    mac.claude(mac.fake / "claude", 'case "$*" in "plugin install"*) echo "Error: no network to fetch it" >&2; exit 1;; esac')
    got = mac.run("add")
    assert got.returncode == 1 and "no network to fetch it" in got.stdout, got


def test_an_installed_plugin_is_said_with_its_version_and_add_changes_nothing(mac):
    mac.claude(mac.fake / "claude", listing())
    plugin_installed(mac, "9.9.2")
    assert mac.run("status").stdout == "installed\t9.9.2\tpointe\n"
    got = mac.run("add")
    assert got.returncode == 0 and "already" in got.stdout and mac.asked() == ["plugin marketplace list --json"]


def test_after_an_uninstall_the_copy_left_in_claude_codes_cache_is_not_installed(mac):
    """Claude Code's uninstall takes pointe@pointe out of its record (installed_plugins.json) and can leave the copy in
    its cache, unmarked: the record says what is installed, so add installs it again."""
    mac.claude(mac.fake / "claude", listing())
    plugin_installed(mac, "9.9.1")
    (mac.home / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"other@elsewhere": [{"scope": "user", "installPath": "/nowhere", "version": "1.0"}]}}))
    assert mac.run("status").stdout.startswith("missing\t")
    got = mac.run("add")
    assert got.returncode == 0 and "already" not in got.stdout, got
    assert mac.asked()[-1] == "plugin install pointe@pointe" and "is added to Claude Code" in got.stdout


def test_a_mac_without_the_developer_tools_still_gets_the_plugin(mac):
    """The plugin comes from the installed folder: no git, so no "install the developer tools" dialog."""
    mac.claude(mac.fake / "claude")
    tool(mac.fake, "uname", "echo Darwin")
    tool(mac.fake, "xcode-select", "exit 2")
    assert mac.run("add").returncode == 0 and mac.asked()[-1] == "plugin install pointe@pointe"


def test_the_script_runs_with_bash_and_the_standard_tools_only():
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash\n") and os.access(SCRIPT, os.X_OK)
    assert "uv " not in text, "it runs before Pointe's Python exists"
    assert 'py="$HERE/.venv/bin/python"' in text and '[ -x "$py" ]' in text
    assert "python" not in text.replace('py="$HERE/.venv/bin/python"', ""), "only the install's own Python, when it is there"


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


def test_the_mac_app_and_the_installer_say_install_uv_may_add_local_bin_to_a_new_terminals_path():
    """install-uv may run `uv tool update-shell`, uv there or not, on an update too. The Mac app runs install.sh with no
    plan of its own, so its install screen shows install.sh's plan line, the same words."""
    import re
    copy = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeKit" / "MacCopy.swift").read_text()
    line = re.search(r'static let pathLine = "([^"]*)"', copy).group(1)
    assert "uv tool update-shell" in line and "~/.local/bin" in line
    assert f'say "  - add       {line}"' in (ROOT / "install.sh").read_text()
    assert "MacCopy.pathLine" in (ROOT / "apps" / "macos" / "PointeMac" / "Panels.swift").read_text()


def test_a_script_started_through_the_link_stays_on_its_version_folder(mac, tmp_path):
    """install.sh moves ~/.pointe/.claude-marketplace to the next version: a daemon started through it must keep
    importing its own version's code, and KEEP protects the folder it really runs from."""
    os.symlink("9.9.1", stable(mac))
    tool(mac.root / "bin", "voice-node", 'echo "$0"')
    state = tmp_path / "state"
    state.mkdir()
    (state / "role").write_text("node\n")
    got = subprocess.run([str(stable(mac) / "bin" / "voice-daemon"), "status"], env={**mac.env, "CLAUDE_VOICE_STATE": str(state)},
                         capture_output=True, text=True, timeout=30)
    assert got.stdout.strip() == str(mac.root.resolve() / "bin" / "voice-node"), got


def test_every_script_finds_its_folder_without_links():
    """`pwd -P`: a script run through a link (the marketplace link, ~/.local/bin/pointe) works in its real folder."""
    import re
    for script in sorted((ROOT / "bin").iterdir()):
        text = script.read_text(errors="replace")
        assert "&& pwd)" not in text, f"{script.name}: pwd without -P"


def test_a_newer_plugin_from_this_installs_marketplace_is_brought_back_to_this_version(mac):
    """A downgrade (an older install over a removed newer one): Claude Code follows the marketplace down, so its copy
    matches the install again (claude plugin update goes to the marketplace's version, older too)."""
    mac.claude(mac.fake / "claude", listing({"name": "pointe", "source": "directory", "path": str(stable(mac))}))
    plugin_installed(mac, "9.9.5")
    got = mac.run("update")
    assert got.returncode == 0 and "from 9.9.5 to 9.9.1" in got.stdout, got
    assert mac.asked()[-1] == "plugin update pointe@pointe"


def test_a_plugin_copy_without_its_python_is_never_handed_over_to_beside_an_install(mac):
    """voice-daemon hands over to the newest copy: a cache copy of this install's plugin has no Python (it lives in
    ~/.pointe/.venvs), and starting there would download 180 MB into Claude Code's cache."""
    plugin_installed(mac, "9.9.5")
    newest = lambda: subprocess.run([str(mac.root / "bin" / "pointe-installs"), "newest"], env=mac.env,
                                    capture_output=True, text=True).stdout.strip()
    assert newest() == str(mac.root.resolve())
    cache = mac.home / ".claude" / "plugins" / "cache" / "pointe" / "pointe" / "9.9.5"
    (cache / ".venv").mkdir()
    assert newest() == str(cache.resolve()), "a copy that has its Python (a GitHub plugin after its first start) still wins"
