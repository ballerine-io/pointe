"""`pointe footprint`: every file Pointe placed outside its folder, its Claude Code hooks, and the hosts the daemon
reached. The list must be exact: a file Pointe writes outside its folder that footprint does not name fails here, and
`pointe uninstall` must leave none of the listed files behind.

Every run has a throwaway HOME and state folder. The Keychain is never asked: footprint's lookup is replaced, and a fake
`security` and `secret-tool` first on the PATH would record a call if anything still made one."""

import json
import os
import re
import socket
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import footprint  # noqa: E402
KEYCHAIN_ENTRIES = footprint.keychain_entries if hasattr(footprint, "keychain_entries") else None  # before box stubs it
from pointe import shell_alias  # noqa: E402


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A HOME and a state folder of their own, a fake claude, codex, defaults, security and secret-tool first on the
    PATH, and no Keychain lookup."""
    home, state, fake = tmp_path / "home", tmp_path / "home" / ".claude-voice", tmp_path / "fakebin"
    for folder in (home, state, fake):
        folder.mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "keychain-asked"
    for name in ("security", "secret-tool"):
        (fake / name).write_text(f'#!/bin/sh\necho "$0 $*" >> "{marker}"\nexit 1\n')
    # Claude Code's own uninstall takes its records out; the folders footprint lists are removed by uninstall after it.
    (fake / "claude").write_text('#!/bin/sh\ncase "$1 $2" in\n'
                                 '  "plugin uninstall") rm -f "$HOME/.claude/plugins/installed_plugins.json" ;;\n'
                                 '  "plugin marketplace") rm -f "$HOME/.claude/plugins/known_marketplaces.json" ;;\n'
                                 'esac\n')
    (fake / "codex").write_text("#!/bin/sh\nexit 0\n")
    # never the real one: `defaults delete` acts on this account's preferences, whatever HOME says
    (fake / "defaults").write_text(f'#!/bin/sh\n[ "$1" = delete ] && rm -f "$HOME/Library/Preferences/$2.plist"\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(state), "SHELL": "/bin/zsh",
           "CLAUDE_VOICE_DAEMON_PORT": "7988"}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    for name in ("POINTE_LINK_DIR", "POINTE_SYSTEM_APPLICATIONS", "CLAUDE_CONFIG_DIR", "ZDOTDIR", "HF_HOME", "HF_HUB_CACHE",
                 "UV_CACHE_DIR", "POINTE_HOME", "XDG_CONFIG_HOME", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(footprint, "_in_keychain", lambda name: False)
    monkeypatch.setattr(footprint, "keychain_entries", lambda: [])
    yield type("Box", (), {"home": home, "state": state, "env": env, "fake": fake, "monkeypatch": monkeypatch})
    assert not marker.exists(), f"the Keychain was asked: {marker.read_text()}"
    if REAL_UV:  # the real uv runs in these tests: nothing may write through to it
        assert (lambda s: (s.st_size, s.st_mtime_ns))(os.stat(REAL_UV)) == REAL_UV_STAT, f"{REAL_UV} was changed"


def _files(home: Path) -> set[Path]:
    """Every file and link under HOME. A folder made only to hold one (mkdir -p) is not a file Pointe placed."""
    found = set()
    for folder, dirs, files in os.walk(home):
        found |= {Path(folder) / name for name in files}
        found |= {Path(folder) / name for name in dirs if (Path(folder) / name).is_symlink() or not any((Path(folder) / name).iterdir())}
    return found


def _covered(path: Path, groups: dict) -> bool:
    for item in (i for items in groups.values() for i in items):
        if item.rc == path or path in item.inside or (item.path and (path == item.path or item.path in path.parents)):
            return True
    return False


REAL_UV = shutil.which("uv")  # read before any test narrows PATH: `uv tool update-shell` runs for real in a fake HOME
REAL_UV_STAT = (lambda s: (s.st_size, s.st_mtime_ns))(os.stat(REAL_UV)) if REAL_UV else None
SHELLS = [s for s in ("/bin/zsh", "/bin/bash", shutil.which("fish")) if s and os.access(s, os.X_OK)]


def _uv_installer(box) -> Path:
    """uv 0.12.21's installer, as far as it touches HOME: it records its arguments, puts uv in ~/.local/bin (the real
    uv, run by a script: never a link, which a test writing there would follow into the real one), and edits the PATH only when ~/.local/bin is not on the PATH it runs with: ~/.local/bin/env and
    env.fish, `. "$HOME/.local/bin/env"` in ~/.profile and in ~/.zshrc (under $ZDOTDIR when set), and fish's
    conf.d/uv.env.fish."""
    args, script = box.home.parent / "uv-installer-args", box.home.parent / "uv-installer.sh"
    script.write_text(f"""echo "$*" > "{args}"
mkdir -p "$HOME/.local/bin" && printf '#!/bin/sh\\nexec "%s" "$@"\\n' "{REAL_UV}" > "$HOME/.local/bin/uv" && chmod 755 "$HOME/.local/bin/uv"
case ":$PATH:" in *":$HOME/.local/bin:"*) exit 0 ;; esac
case " $* " in *" --no-modify-path "*) exit 0 ;; esac
echo 'export PATH="$HOME/.local/bin:$PATH"' > "$HOME/.local/bin/env"; echo 'fish_add_path "$HOME/.local/bin"' > "$HOME/.local/bin/env.fish"
for rc in "$HOME/.profile" "${{ZDOTDIR:-$HOME}}/.zshrc"; do printf '\\n. "$HOME/.local/bin/env"\\n' >> "$rc"; done
mkdir -p "$HOME/.config/fish/conf.d" && echo 'source "$HOME/.local/bin/env.fish"' > "$HOME/.config/fish/conf.d/uv.env.fish"
""")
    return script


def _install_uv(box, path: str | None = None) -> subprocess.CompletedProcess:
    """bin/install-uv as on a computer without uv: curl and shasum are fakes, so nothing is downloaded; curl hands over
    _uv_installer, which passes the pinned SHA-256."""
    if not REAL_UV:
        pytest.skip("no uv on the PATH")
    pinned = re.search(r'INSTALLER_SHA256="([0-9a-f]{64})"', (ROOT / "bin" / "install-uv").read_text()).group(1)
    (box.fake / "curl").write_text(f'#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\ncp "{_uv_installer(box)}" "$2"\n')
    (box.fake / "shasum").write_text(f'#!/bin/sh\necho "{pinned}  $3"\n')
    for name in ("curl", "shasum"):
        (box.fake / name).chmod(0o755)
    env = {**box.env, "PATH": path or box.env["PATH"]}
    return subprocess.run([str(ROOT / "bin" / "install-uv")], env=env, capture_output=True, text=True, timeout=120)


def _new_terminal(box, shell: str, command: str) -> str:
    """What a new terminal's shell does: a login, interactive shell that inherits nothing of this process's PATH."""
    env = {"HOME": str(box.home), "TERM": "dumb", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
           **({"ZDOTDIR": box.env["ZDOTDIR"]} if "ZDOTDIR" in box.env else {})}
    return subprocess.run([shell, "-l", "-i", "-c", command], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=60).stdout


def _run_the_writers(box) -> None:
    """Each thing Pointe does that writes outside its folder and runs offline, as a person would start it."""
    env = box.env
    assert _install_uv(box).returncode == 0  # /pointe:setup, install.sh: uv when it is missing, then link-pointe
    subprocess.run([str(ROOT / "bin" / "link-pointe"), "--quiet"], env=env, check=True)  # install-uv, install.sh, each start
    assert shell_alias.install("cc", env=env, compiler=False) == 0  # pointe alias install
    from pointe import terminal_setup

    box.monkeypatch.setattr(terminal_setup, "ask", lambda *a, **k: True)
    box.monkeypatch.setattr(terminal_setup, "say", lambda *a, **k: None)
    assert terminal_setup.codex() == 0  # pointe setup codex
    subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = [{str(ROOT)!r}]; "
                    "from pointe.harnesses import opencode; opencode.install_command()"],
                   env=env, check=True, capture_output=True)  # pointe join opencode --install-command
    for hook in ("voice-stop-hook", "voice-first-run", "voice-auto-join", "voice-permission-hook"):  # each Claude Code hook
        subprocess.run([str(ROOT / "bin" / hook)], env=env, input='{"session_id": "s1", "hook_event_name": "PreToolUse"}',
                       capture_output=True, text=True, timeout=30)


APP_PLIST = __import__("plistlib").dumps({"CFBundleIdentifier": footprint.MAC_APP_ID, "CFBundleExecutable": "Pointe"}).decode()


def _plant_the_rest(box) -> list[Path]:
    """What is written by something that cannot run here (a download, the Mac app, Claude Code, install.sh), as it
    looks on a Mac that has it."""
    home = box.home
    planted = {
        ".cache/pipecat/kokoro-onnx/kokoro-v1.0.onnx": "",  # assets.ensure_kokoro (vendors.py, local.py)
        ".local/bin/uv": "",  # bin/install-uv, when uv is missing: listed as kept
        ".cache/huggingface/hub/models--mlx-community--whisper-large-v3-turbo/refs/main": "",  # assets.snapshot
        ".pointe/0.12.6/.pointe-install": "",  # install.sh
        "Applications/Pointe.app/Contents/Info.plist": APP_PLIST,  # pointe apps mac
        f"Library/Preferences/{footprint.MAC_APP_ID}.plist": "",  # the Mac app's settings
        f"Library/Caches/{footprint.MAC_APP_ID}/Cache.db": "",  # macOS, for the Mac app
        f"Library/HTTPStorages/{footprint.MAC_APP_ID}.binarycookies": "",
        ".claude/plugins/cache/pointe/pointe/0.12.6/hooks/hooks.json": (ROOT / "hooks" / "hooks.json").read_text(),
        ".claude/plugins/marketplaces/pointe/README.md": "",
        ".claude/plugins/data/pointe-pointe/.keep": "",
        ".cache/huggingface/hub/.locks/models--mlx-community--whisper-large-v3-turbo/x.lock": "",  # huggingface_hub
        ".cache/huggingface/xet/chunk-cache/a/b": "",  # hf-xet, under huggingface_hub
        ".cache/huggingface/hub/models--someone--chosen-4bit/refs/main": "",  # pointe local --model someone/chosen-4bit
        "Library/Developer/Xcode/UserData/Provisioning Profiles/1a2b.mobileprovision":  # Xcode, for pointe apps ios
            "<string>ABCDE12345.io.ballerine.pointe.abcde12345</string>",
    }
    (box.state / "config.json").write_text(json.dumps({"brain": "local:someone/chosen-4bit", "reader": "local:someone/chosen-4bit"}))
    for name, text in planted.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text)
    (home / ".claude" / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {"pointe@pointe": [
        {"installPath": str(home / ".claude/plugins/cache/pointe/pointe/0.12.6")}]}}))
    (home / ".claude" / "plugins" / "known_marketplaces.json").write_text(json.dumps({"pointe": {}}))
    return [home / name for name in planted]


def test_every_file_pointe_writes_outside_its_folder_is_listed(box):
    before = _files(box.home)
    _run_the_writers(box)
    planted = _plant_the_rest(box)
    new = {p for p in _files(box.home) - before if box.state not in p.parents and p != box.state}
    assert box.home / ".local" / "bin" / "pointe" in new and box.home / ".zshrc" in new, "the writers ran"
    assert box.home / ".config" / "opencode" / "plugins" / "pointe-voice.ts" in new
    groups = footprint.plan()
    unlisted = sorted(str(p.relative_to(box.home)) for p in new if not _covered(p, groups))
    assert not unlisted, f"written outside {box.state} and missing from pointe footprint: {unlisted}"
    shown = "\n".join(footprint.report())
    for path in planted + [box.home / ".local" / "bin" / "pointe"]:
        top = next(i.path for items in groups.values() for i in items if i.path and (i.path == path or i.path in path.parents))
        assert footprint._tilde(str(top)) in shown, top
    assert "The codex alias (pointe setup codex) and the cc shortcut (pointe alias) in ~/.zshrc" in shown


def test_uninstall_leaves_none_of_the_listed_files(box, capsys):
    from pointe import uninstall

    _run_the_writers(box)
    _plant_the_rest(box)
    listed = [i for i in footprint.plan()["own"] if i.shown]
    assert len(listed) >= 12, [i.what for i in listed]
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    left = [i.what for i in footprint.plan()["own"] if i.shown]
    assert not left, left
    assert "Outside it, 0 items" in "\n".join(footprint.report())
    for path in (box.home / ".local/bin/pointe", box.home / ".config/opencode/plugins/pointe-voice.ts",
                 box.home / ".claude/plugins/cache/pointe", box.home / ".pointe", box.state):
        assert not path.exists(), path
    rc = (box.home / ".zshrc").read_text()
    assert shell_alias.installed(rc) is None and footprint.RC_MARK not in rc, rc
    if os.access("/bin/zsh", os.X_OK):  # the box's login shell; without it install-uv says what to run instead
        assert f'export PATH="{box.home}/.local/bin:$PATH"' in (box.home / ".zshenv").read_text(), \
            "uv's line (uv tool update-shell, run by install-uv) is kept: claude and other tools live in ~/.local/bin too"
    for shared in (".cache/huggingface/hub/models--mlx-community--whisper-large-v3-turbo", ".cache/pipecat/kokoro-onnx",
                   ".cache/huggingface/xet", ".cache/huggingface/hub/models--someone--chosen-4bit"):
        assert (box.home / shared).exists(), f"shared: only on its own yes: {shared}"


def test_what_another_tool_may_share_is_asked_for_separately(box):
    _plant_the_rest(box)
    shared = "\n".join(i.what for i in footprint.plan()["shared"])
    for what in ("pipecat/kokoro-onnx (", "models--someone--chosen-4bit (", "chosen with pointe local --model",
                 ".locks/models--mlx-community--whisper-large-v3-turbo (huggingface_hub's lock files", "huggingface/xet (",
                 "1a2b.mobileprovision (a provisioning profile Xcode made for Pointe's app"):
        assert what in shared, what
    assert not [i for i in footprint.plan()["own"] if "kokoro" in i.what]


def test_the_hugging_face_folders_follow_huggingface_hubs_rules(box):
    box.monkeypatch.setenv("XDG_CACHE_HOME", str(box.home / "xdg"))
    assert (footprint.hf_hub(), footprint.hf_xet()) == (box.home / "xdg/huggingface/hub", box.home / "xdg/huggingface/xet")
    box.monkeypatch.setenv("HF_HOME", str(box.home / "hf"))
    box.monkeypatch.setenv("HF_XET_CACHE", str(box.home / "x"))
    assert (footprint.hf_hub(), footprint.hf_xet()) == (box.home / "hf/hub", box.home / "x")


def test_the_pointe_command_is_looked_for_where_link_pointe_wrote_it(box):
    box.monkeypatch.setenv("POINTE_LINK_DIR", str(box.home / "tools"))
    box.env["POINTE_LINK_DIR"] = str(box.home / "tools")
    subprocess.run([str(ROOT / "bin" / "link-pointe"), "--quiet"], env=box.env, check=True)
    assert [i.path for i in footprint.plan()["own"] if "the pointe command" in i.what] == [box.home / "tools" / "pointe"]


def test_a_state_folder_that_is_a_link_loses_the_link_and_keeps_its_target_with_the_command_to_remove_it(box, tmp_path, capsys):
    from pointe import uninstall

    target = tmp_path / "dotfiles" / "pointe-state"
    target.mkdir(parents=True)
    (target / "journal.jsonl").write_text("{}\n")
    box.state.rmdir()
    box.state.symlink_to(target)
    shown = "\n".join(footprint.report())
    assert shown.startswith(f"Pointe's own folder: ~/.claude-voice/, a link to {target}") and f"rm -r {target}" in shown
    assert uninstall.main(["--yes"]) == 0
    assert not box.state.is_symlink() and (target / "journal.jsonl").exists()
    assert f"pointe uninstall removes the link only: rm -r {target}" in capsys.readouterr().out


def test_what_is_elsewhere_is_said(box):
    shown = "\n".join(footprint.report())
    for what in ("Codex's shared app-server", "pairing, which the iPhone keeps in its Keychain", "VPN & Device Management",
                 "iPhone Simulator"):
        assert what in shown, what


def test_claude_codes_records_are_found_without_the_plugin_folders_and_removed_in_each_config_folder(box, capsys):
    """A second Claude Code folder (CLAUDE_CONFIG_DIR) whose cache is gone but whose settings still enable pointe@pointe:
    listed, and the claude commands run once for each folder, with CLAUDE_CONFIG_DIR naming it."""
    from pointe import uninstall

    work = box.home / ".claude-work"
    work.mkdir()
    (work / "settings.json").write_text(json.dumps({"enabledPlugins": {"pointe@pointe": True}}))
    (box.home / ".claude" / "plugins" / "cache" / "pointe" / "pointe" / "0.12.6").mkdir(parents=True)
    box.monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(work))
    calls = box.home.parent / "claude-calls"
    (box.fake / "claude").write_text(f'#!/bin/sh\necho "${{CLAUDE_CONFIG_DIR:-unset}} $*" >> "{calls}"\n')
    assert "The lines for pointe@pointe in ~/.claude-work/settings.json" in "\n".join(footprint.report())
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert calls.read_text().splitlines() == [f"{work} plugin uninstall pointe@pointe", f"{work} plugin marketplace remove pointe",
                                             "unset plugin uninstall pointe@pointe", "unset plugin marketplace remove pointe"]


def test_a_pointe_command_or_a_plugin_folder_that_is_not_pointes_is_not_listed(box):
    (box.home / ".local" / "bin").mkdir(parents=True)
    (box.home / ".local" / "bin" / "pointe").write_text("#!/bin/sh\necho another tool\n")
    (box.home / ".claude" / "plugins" / "cache" / "someone-else" / "pointe").mkdir(parents=True)
    assert not [i for i in footprint.plan()["own"] if i.shown and i.path != box.state]


# ---------- uv's installer ----------

def test_uvs_own_path_lines_are_listed_as_kept_and_uninstall_leaves_them(box, capsys):
    """uv installed by the person, whose installer put ~/.local/bin on the PATH its own way. Those lines serve uv,
    claude and whatever else lives in ~/.local/bin, so they are listed as kept, with uv, and never edited by pointe
    uninstall."""
    from pointe import uninstall

    zdot = box.home / "zdot"
    zdot.mkdir()
    box.env["ZDOTDIR"] = str(zdot)
    box.monkeypatch.setenv("ZDOTDIR", str(zdot))
    got = subprocess.run(["sh", str(_uv_installer(box))], env=box.env, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stdout + got.stderr
    written = {p: p.read_text() for p in (box.home / ".profile", zdot / ".zshrc", box.home / ".config/fish/conf.d/uv.env.fish",
                                           box.home / ".local/bin/env", box.home / ".local/bin/env.fish")}
    kept = "\n".join(i.what for i in footprint.plan()["kept"])
    for path in written:
        assert str(path) in kept, (path, kept)
    assert not [i for i in footprint.plan()["own"] if "local/bin/env" in i.what]
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert {p: p.read_text() for p in written} == written


@pytest.mark.parametrize("shell", SHELLS)
def test_a_new_terminal_finds_pointe_and_uv_after_install_uv(box, shell, capsys):
    """install-uv, install.sh and the Mac app all run with ~/.local/bin on their PATH, and uv's installer then edits no
    startup file. So install-uv asks the login shell, started without that PATH, and when a new terminal would lack
    ~/.local/bin it runs `uv tool update-shell`: uv's own lines, listed as kept, never edited by pointe uninstall."""
    from pointe import uninstall

    box.env["SHELL"] = shell
    got = _install_uv(box)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "uv tool update-shell" in got.stdout, got.stdout
    found = _new_terminal(box, shell, "command -v pointe; command -v uv")
    assert f"{box.home}/.local/bin/pointe" in found and f"{box.home}/.local/bin/uv" in found, found
    rcs = [i.rc for i in footprint.plan()["kept"] if i.rc]
    written = {rc: rc.read_text() for rc in rcs}
    assert written and all(str(box.home / ".local" / "bin") in text for text in written.values()), written
    again = _install_uv(box)
    assert again.returncode == 0 and "update-shell" not in again.stdout, again.stdout
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert {rc: rc.read_text() for rc in rcs} == written


@pytest.mark.skipif(not os.access("/bin/zsh", os.X_OK), reason="the box's login shell is zsh")
def test_install_uv_edits_no_startup_file_when_a_new_terminal_has_local_bin(box):
    zprofile = box.home / ".zprofile"
    zprofile.write_text('export PATH="$HOME/.local/bin:$PATH"\n')
    got = _install_uv(box)
    assert got.returncode == 0 and "update-shell" not in got.stdout, got.stdout
    assert sorted(p.name for p in box.home.iterdir() if p.name.startswith(".z")) == [".zprofile"]


def test_install_uv_says_what_to_run_when_it_cannot_read_the_login_shells_path(box):
    box.env["SHELL"] = str(box.home / "no-such-shell")
    got = _install_uv(box)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "uv tool update-shell" in got.stdout and "could not" in got.stdout, got.stdout
    assert not [p for p in box.home.iterdir() if p.name.startswith((".z", ".bash", ".profile"))]


@pytest.mark.parametrize("shell", SHELLS)
def test_when_uv_cannot_add_local_bin_install_uv_gives_the_line_for_this_shell(box, shell):
    """uv tool update-shell gives up when it cannot tell the shell (a GitHub runner's Ubuntu: "updating PowerShell is
    currently unsupported"). install-uv said only "add it yourself"; it now gives the one line for the login shell, and
    that line is enough for a new terminal to find pointe."""
    box.env["SHELL"] = shell
    (box.fake / "uv").write_text(f'#!/bin/sh\n[ "$1 $2" = "tool update-shell" ] && {{ echo "error: the current shell could not be '
                                 f'determined" >&2; exit 2; }}\nexec "{REAL_UV}" "$@"\n')
    (box.fake / "uv").chmod(0o755)
    got = _install_uv(box)
    assert got.returncode == 0, got.stdout + got.stderr
    name = Path(shell).name
    line = ("fish_add_path ~/.local/bin" if name == "fish" else
            "echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> ~/" + (".zshrc" if name == "zsh" else ".bash_profile" if sys.platform == "darwin" else ".bashrc"))
    assert line in got.stdout and "add it yourself" not in got.stdout, got.stdout
    subprocess.run([shell, "-c", line.replace("~/", str(box.home) + "/")], env={"HOME": str(box.home), "PATH": "/usr/bin:/bin"}, check=True)
    if name == "bash" and sys.platform != "darwin":  # a Linux terminal's bash is interactive, not a login shell: ~/.bashrc
        found = subprocess.run([shell, "-i", "-c", "echo $PATH"], env={"HOME": str(box.home), "TERM": "dumb", "PATH": "/usr/bin:/bin"},
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60).stdout
    else:
        found = _new_terminal(box, shell, "echo $PATH" if name != "fish" else "string join : $PATH")
    assert f"{box.home}/.local/bin" in found, found


@pytest.mark.keychain  # calls code that would run the keychain tool (tests/test_keychain_guard.py)
def test_uninstall_replaces_a_startup_file_whole_or_leaves_it(box):
    """A shell startup file cut short would break every new terminal: the edited text is written beside it and renamed
    over it (shell_alias._write), so a failure leaves the file as it was."""
    from pointe import uninstall

    assert shell_alias.install("cc", env=box.env, compiler=False) == 0
    rc = box.home / ".zshrc"
    before = rc.read_text()
    item = next(i for i in footprint.plan()["own"] if i.rc == rc)

    def fail(*args):
        raise OSError("disk full")

    box.monkeypatch.setattr(os, "replace", fail)
    assert uninstall.remove(item).startswith("failed") and rc.read_text() == before


# ---------- keys ----------

def _logging(box, *names: str) -> Path:
    """Fake Keychain tools that record each call, and whether the state folder was still there at the time."""
    log = box.home.parent / "key-calls"
    for name in names:
        (box.fake / name).write_text(f'#!/bin/sh\n[ -d "{box.state}" ] && s=with-state || s=no-state\necho "$* $s" >> "{log}"\n')
        (box.fake / name).chmod(0o755)
    return log


@pytest.mark.keychain  # runs `security delete-generic-password`, the box's fake first on PATH (tests/test_keychain_guard.py)
@pytest.mark.skipif(sys.platform != "darwin", reason="security's exit 44 (errSecItemNotFound) is macOS's")
def test_a_keychain_delete_that_fails_is_counted_as_failed_and_only_exit_44_is_not_found(box, capsys):
    """`security delete-generic-password` exits 44 when the item is not there; any other non-zero exit (a locked
    Keychain, a password dialog cancelled) left it in place. It may wait on a password dialog: 120 seconds."""
    from pointe import uninstall

    gone, stuck = "pointe.gemini-api-key", "pointe.openai-api-key"
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: name in (gone, stuck))
    (box.fake / "security").write_text(f'#!/bin/sh\ncase "$*" in *{gone}*) exit 44 ;; *{stuck}*) echo "user canceled" >&2; exit 128 ;; esac\n')
    (box.fake / "security").chmod(0o755)
    waits, real = [], subprocess.run

    def run(command, *args, **kwargs):
        if command[0] == "security":
            waits.append(kwargs.get("timeout"))
        return real(command, *args, **kwargs)

    box.monkeypatch.setattr(subprocess, "run", run)
    code = uninstall.main(["--yes", "--delete-keys"])
    out = capsys.readouterr().out
    assert code == 1 and "Pointe is removed." not in out, out
    assert re.search(rf"not found +Keychain item {gone}", out) and re.search(rf"failed: user canceled +Keychain item {stuck}", out), out
    assert waits and set(waits) == {120}, waits


@pytest.mark.keychain  # runs `security delete-generic-password`, the box's fake first on PATH (tests/test_keychain_guard.py)
def test_every_keychain_item_of_pointes_is_listed_and_deleted_while_the_state_folder_still_names_them(box, capsys):
    """An agent's credential and device key are named only in agents.json, inside the state folder: listed from there,
    and found by name too, so one left by a removed folder (or a second state folder) is not missed."""
    from pointe import uninstall

    (box.state / "agents.json").write_text(json.dumps({"agents": [{"name": "Claw", "kind": "openclaw", "url": "http://x"}]}))
    held = {"pointe.gemini-api-key", "pointe.agent.Claw", "pointe.agent.Claw.device", "pointe.agent.Claw.token"}
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: name in held)
    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: [("pointe.0123456789ab.agent.Old", "a"), ("pointe.agent.Claw", "a")])
    keys = [i.keychain for i in footprint.plan()["keys"]]
    assert keys == ["pointe.gemini-api-key", "pointe.agent.Claw", "pointe.agent.Claw.device", "pointe.agent.Claw.token",
                    "pointe.0123456789ab.agent.Old"]
    shown = "\n".join(footprint.report())
    assert "pointe.agent.Claw.device (the device key of the agent Claw)" in shown
    assert "pointe.agent.Claw.token (the device token of the agent Claw)" in shown
    assert "pointe.0123456789ab.agent.Old (the credential of the agent Old (saved by a Pointe with another state folder))" in shown
    log = _logging(box, "security", "secret-tool")
    assert uninstall.main(["--yes", "--delete-keys"]) == 0, capsys.readouterr().out
    calls = log.read_text().splitlines()
    assert len(calls) == 5 and all(c.endswith("with-state") for c in calls), calls
    assert [c.split()[-2] for c in calls] == keys and not box.state.exists()


def test_without_a_yes_to_the_keys_none_is_deleted(box, capsys):
    from pointe import uninstall

    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: [("pointe.agent.Claw", "a")])
    log = _logging(box, "security", "secret-tool")
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert not log.exists() and not box.state.exists()


MAC_DUMP = """keychain: "/Users/a/Library/Keychains/login.keychain-db"
version: 512
class: "genp"
attributes:
    "acct"<blob>="a"
    "svce"<blob>="pointe.agent.My Claw"
keychain: "/Users/a/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "acct"<blob>="mac-studio.7860"
    "svce"<blob>="io.ballerine.pointe.pairing"
keychain: "/Users/a/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "acct"<blob>=<NULL>
    "svce"<blob>="io.ballerine.pointe.pairing"
keychain: "/Users/a/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "acct"<blob>="a"
    "svce"<blob>="gemini-api-key"
keychain: "/Users/a/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "svce"<blob>="pointe.gemini-api-key"
keychain: "/Users/a/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "acct"<blob>="x"
    "svce"<blob>="pointe.notes-sync"
    "svce"<blob>="other.pointe.x"
"""


def test_keychain_items_are_found_by_name_only():
    assert footprint.entries(MAC_DUMP) == [("io.ballerine.pointe.pairing", None), ("io.ballerine.pointe.pairing", "mac-studio.7860"),
                                           ("pointe.agent.My Claw", "a"), ("pointe.gemini-api-key", None),
                                           ("pointe.notes-sync", "x")]
    linux = ("[/org/freedesktop/secrets/collection/login/12]\nlabel = Pointe: pointe.agent.Claw.device\nsecret = s3cr3t\n"
             "attribute.service = pointe.agent.Claw.device\nattribute.account = a\nattribute.application = pointe\n"
             "[/org/freedesktop/secrets/collection/login/13]\nattribute.service = gemini-api-key\n")
    assert footprint.entries(linux) == [("pointe.agent.Claw.device", "a")]


@pytest.mark.keychain  # runs `security delete-generic-password`, the box's fake first on PATH (tests/test_keychain_guard.py)
def test_a_pointe_item_saved_twice_under_two_accounts_is_deleted_once_per_account(box, capsys):
    """`security delete-generic-password -s` deletes the first item of that name only: a key saved twice (two
    accounts) would be left behind while the run said done."""
    from pointe import uninstall

    dump = "".join(f'keychain: "/Users/a/Library/Keychains/login.keychain-db"\nclass: "genp"\nattributes:\n    "acct"<blob>="{a}"\n    "svce"<blob>="pointe.openai-api-key"\n'
                   for a in ("sam", "work"))
    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: footprint.entries(dump))
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: name == "pointe.openai-api-key")
    assert [(i.keychain, i.account) for i in uninstall.plan()["keys"]] == [
        ("pointe.openai-api-key", "sam"), ("pointe.openai-api-key", "work")]
    log = _logging(box, "security", "secret-tool")
    box.monkeypatch.setattr(uninstall.sys, "platform", "darwin")
    assert uninstall.main(["--yes", "--delete-keys"]) == 0, capsys.readouterr().out
    assert [c.rsplit(" ", 1)[0] for c in log.read_text().splitlines()] == [
        "delete-generic-password -s pointe.openai-api-key -a sam", "delete-generic-password -s pointe.openai-api-key -a work"]


@pytest.mark.keychain  # runs `security delete-generic-password`, the box's fake first on PATH (tests/test_keychain_guard.py)
def test_only_names_of_pointes_own_shapes_are_deleted_and_another_pointe_name_is_only_listed(box, capsys):
    """Pointe's items: pointe.<vendor>-api-key, pointe.agent.*, pointe.<12 hex>.*, pointe.sink.*, and the Mac app's
    io.ballerine.pointe.* (its pairings with other machines, one item per machine). Any other name starting with pointe. may be
    another tool's: listed as shared, with how to remove it, and never deleted here."""
    from pointe import uninstall

    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: footprint.entries(MAC_DUMP))
    groups = uninstall.plan()
    assert [(i.keychain, i.account) for i in groups["keys"]] == [
        ("io.ballerine.pointe.pairing", "mac-studio.7860"), ("io.ballerine.pointe.pairing", None),
        ("pointe.agent.My Claw", None), ("pointe.gemini-api-key", None)]
    shown = "\n".join(footprint.report())
    assert ("io.ballerine.pointe.pairing (the Mac app's pairing with the machine mac-studio.7860: it opens a microphone "
            "into that machine's sessions; macOS may ask for your password to delete it)") in shown, shown
    assert "phone pairing" not in "\n".join(i.what for i in groups["keys"])
    unknown = [i for i in footprint.plan()["shared"] if "pointe.notes-sync" in i.what]
    assert len(unknown) == 1 and unknown[0].by_hand and not unknown[0].keychain
    assert [i for i in groups["by_hand"] if "pointe.notes-sync" in i.what] and "pointe.notes-sync" not in [
        i.keychain for i in groups["shared"]]
    log = _logging(box, "security", "secret-tool")
    box.monkeypatch.setattr(uninstall.sys, "platform", "darwin")
    box.monkeypatch.setattr(uninstall.sys.stdin, "isatty", lambda: True)
    box.monkeypatch.setattr("builtins.input", lambda question: "y")
    assert uninstall.main(["--delete-keys"]) == 0, capsys.readouterr().out
    calls = [c.rsplit(" ", 1)[0] for c in log.read_text().splitlines()]
    assert calls[:2] == ["delete-generic-password -s io.ballerine.pointe.pairing -a mac-studio.7860",
                         "delete-generic-password -s io.ballerine.pointe.pairing"], calls
    assert not [c for c in calls if "notes-sync" in c], calls


def test_on_linux_the_keyring_is_searched_for_pointes_items_only_and_the_words_say_values_pass_through(box, monkeypatch):
    """secret-tool has no listing without values: a search by account (every app's items for this user) would load
    other programs' secrets. Pointe's items carry application=pointe (keys.save_linux), and only those are searched."""
    asked = []

    def run(command, **kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(footprint.sys, "platform", "linux")
    monkeypatch.setattr(footprint.subprocess, "run", run)
    KEYCHAIN_ENTRIES()  # the real one: the box stands in for it everywhere else
    assert asked == [["secret-tool", "search", "--all", "application", "pointe"]]
    box.monkeypatch.setattr(footprint, "key_items", lambda in_keychain: ([], []))
    keys_header = next(line for line in footprint.report() if line.startswith("Keys and credentials ("))
    assert "values never read" not in keys_header and "not shown or kept" in keys_header, keys_header


@pytest.mark.keychain  # calls code that would run the keychain tool (tests/test_keychain_guard.py)
def test_a_key_saved_on_linux_carries_pointes_application_attribute(monkeypatch):
    from pointe import keys

    stored = []
    monkeypatch.setattr(keys.vendors.shutil, "which", lambda name: "/fake/secret-tool")
    monkeypatch.setattr(keys.subprocess, "run", lambda command, **kw: stored.append(command) or subprocess.CompletedProcess(command, 0))
    monkeypatch.setattr(keys.vendors, "from_secret_service", lambda item, timeout=5: "s3cr3t")
    monkeypatch.setattr(keys.vendors, "session_bus", lambda: True)  # secret-tool is run only with one
    assert keys.save_linux("pointe.gemini-api-key", "s3cr3t") is None
    assert stored[0][-2:] == ["application", "pointe"] and stored[0][3:5] == ["service", "pointe.gemini-api-key"], stored


def test_an_agents_device_token_item_is_named_for_what_it_holds():
    assert footprint._key_label("pointe.agent.Claw.token") == "the device token of the agent Claw"
    assert footprint._key_label("pointe.agent.Claw.device") == "the device key of the agent Claw"
    assert footprint._key_label("pointe.agent.Claw") == "the credential of the agent Claw"


def test_the_agent_item_names_follow_agents_py(box):
    from pointe import agents

    assert (footprint.AGENT_ITEM, footprint.DEVICE_SUFFIX, footprint.TOKEN_SUFFIX) == (
        agents.ITEM_PREFIX, agents.DEVICE_SUFFIX, agents.TOKEN_SUFFIX)
    assert footprint.agent_prefix() == agents.item_prefix() == "pointe.agent."
    box.monkeypatch.setenv("CLAUDE_VOICE_STATE", str(box.home / "demo"))
    assert footprint.agent_prefix() == agents.item_prefix() != "pointe.agent."


def test_the_standalone_install_is_listed_with_its_python_and_the_link_claude_code_reads_the_plugin_through(box, capsys):
    """install.sh keeps each version's Python in ~/.pointe/.venvs/<version> and points ~/.pointe/.claude-marketplace at
    the version installed; Claude Code copies the plugin from there into its cache. All of it goes."""
    from pointe import uninstall

    install = box.home / ".pointe"
    (install / "0.13.0" / ".claude-plugin").mkdir(parents=True)
    (install / ".venvs" / "0.13.0" / "bin").mkdir(parents=True)
    (install / ".claude-marketplace").symlink_to("0.13.0")
    cache = box.home / ".claude" / "plugins" / "cache" / "pointe" / "pointe" / "0.13.0"
    (cache / "hooks").mkdir(parents=True)
    (cache / "hooks" / "hooks.json").write_text((ROOT / "hooks" / "hooks.json").read_text())
    shown = "\n".join(footprint.report())
    assert "~/.pointe (" in shown and ".venvs/<version>" in shown and ".claude-marketplace" in shown, shown
    assert "~/.claude/plugins/cache/pointe" in shown
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert not install.exists() and not install.is_symlink()


def _standalone(box) -> tuple[Path, Path]:
    """~/.pointe with one version, its Python and the .claude-marketplace link; the plugin in Claude Code's cache; and a
    claude that records each call and whether the link was still there."""
    install = box.home / ".pointe"
    (install / "0.13.0" / ".claude-plugin").mkdir(parents=True)
    (install / ".venvs" / "0.13.0" / "bin").mkdir(parents=True)
    (install / ".claude-marketplace").symlink_to("0.13.0")
    cache = box.home / ".claude" / "plugins" / "cache" / "pointe" / "pointe" / "0.13.0"
    (cache / "hooks").mkdir(parents=True)
    (cache / "hooks" / "hooks.json").write_text((ROOT / "hooks" / "hooks.json").read_text())
    calls = box.home.parent / "claude-calls"
    (box.fake / "claude").write_text(f'#!/bin/sh\n[ -L "{install}/.claude-marketplace" ] && s=link-there || s=link-gone\n'
                                     f'echo "$* $s" >> "{calls}"\n')
    (box.fake / "claude").chmod(0o755)
    return install, calls


def test_a_linked_pointe_home_is_removed_as_a_link_and_its_target_is_said_to_be_kept(box, capsys):
    from pointe import uninstall

    target = box.home.parent / "elsewhere"
    (target / "0.13.0").mkdir(parents=True)
    (box.home / ".pointe").symlink_to(target)
    item = next(i for i in footprint.plan()["own"] if i.path == box.home / ".pointe")
    assert f"a link to {target}: pointe uninstall removes the link only; {target} is kept (rm -r {target})" in item.what, item.what
    uninstall.main(["--yes"])
    assert not (box.home / ".pointe").is_symlink() and (target / "0.13.0").is_dir()


def test_claude_code_removes_the_plugin_before_the_install_its_marketplace_links_to_is_deleted(box, capsys):
    from pointe import uninstall

    install, calls = _standalone(box)
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert calls.read_text().splitlines() == ["plugin uninstall pointe@pointe link-there",
                                              "plugin marketplace remove pointe link-there"], calls.read_text()
    assert not install.exists()


def test_with_pointe_still_running_the_standalone_install_is_kept_and_said_why(box, capsys):
    """voice-daemon stop failed: Pointe's Python in ~/.pointe/.venvs is in use. Deleting it under a running process
    would break it mid-call; kept, as install.sh keeps a version Pointe still runs from."""
    import dataclasses

    from pointe import uninstall

    install, _ = _standalone(box)
    real = uninstall.plan

    def plan():
        groups = real()
        groups["own"][0] = dataclasses.replace(groups["own"][0], command=("/bin/sh", "-c", "echo still running >&2; exit 1"))
        return groups

    box.monkeypatch.setattr(uninstall, "plan", plan)
    code = uninstall.main(["--yes"])
    out = capsys.readouterr().out
    assert code == 1 and install.is_dir() and (install / ".venvs" / "0.13.0").is_dir(), out
    assert re.search(r"kept +.*\.pointe.*Pointe still runs from it", out) and "Pointe is removed." not in out, out


# ---------- alert sinks ----------

@pytest.mark.keychain  # runs `security delete-generic-password`, the box's fake first on PATH (tests/test_keychain_guard.py)
def test_the_sinks_secrets_are_pointes_keys_listed_by_what_each_holds_and_deleted_on_their_yes(box, capsys):
    from pointe import sinks
    from pointe import uninstall

    assert set(footprint.SINK_ITEMS) == set(sinks.ITEMS.values())
    assert footprint.NTFY_SERVER == sinks.NTFY_SERVER and sinks.TELEGRAM_API == f"https://{footprint.TELEGRAM_HOST}"
    from pointe import prefs as prefs_module

    assert {"sinks.ntfy", "sinks.ntfy_server", "sinks.ntfy_topic", "sinks.telegram", "sinks.telegram_chat",
            "sinks.webhook"} <= set(prefs_module.SCHEMA)
    held = {sinks.ITEMS["telegram"], sinks.ITEMS["webhook"], sinks.ITEMS["webhook_secret"], sinks.ITEMS["ntfy"]}
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: name in held)
    shown = "\n".join(footprint.report())
    for name, what in ((sinks.ITEMS["ntfy"], "the ntfy server's access token"), (sinks.ITEMS["telegram"], "the Telegram bot's token"),
                       (sinks.ITEMS["webhook"], "the webhook's URL"), (sinks.ITEMS["webhook_secret"], "the webhook's signing secret")):
        assert f"{name} ({what})" in shown, (name, shown)
    log = _logging(box, "security", "secret-tool")
    assert uninstall.main(["--yes", "--delete-keys"]) == 0, capsys.readouterr().out
    assert {c.split()[-2] for c in log.read_text().splitlines()} == held


def test_the_hosts_a_sink_contacts_are_said_only_while_it_is_on(box):
    """The sinks run inside the daemon, so what they reached is in its record; this says which hosts each would contact
    now, from prefs.json, without reading a secret (a webhook's URL is one)."""
    prefs = box.state / "prefs.json"
    lines = lambda: "\n".join(footprint.report())
    assert "No alert sink is on: none contacts a host." in lines()
    prefs.write_text(json.dumps({"sinks.ntfy": True, "sinks.ntfy_topic": "pointe-abc", "sinks.telegram": False,
                                 "sinks.telegram_chat": "42", "sinks.webhook": False}))
    shown = lines()
    after = shown.split("Alert sinks")[1]
    assert "ntfy: on, posts to ntfy.sh" in shown and "Telegram" not in after and "Webhook" not in after, "off: not said"
    prefs.write_text(json.dumps({"sinks.ntfy": True, "sinks.ntfy_server": "https://ntfy.example.org/", "sinks.ntfy_topic": "t",
                                 "sinks.telegram": True, "sinks.telegram_chat": "42", "sinks.webhook": True}))
    shown = lines()
    assert "Telegram: on, but its bot token is not in the Keychain: it contacts nothing" in shown, shown
    assert "Webhook: on, but its URL is not in the Keychain: it contacts nothing" in shown, shown
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: name in footprint.SINK_ITEMS)
    shown = lines()
    assert "ntfy: on, posts to ntfy.example.org" in shown and "Telegram: on, posts to api.telegram.org" in shown
    assert "Webhook: on, posts to the host of its URL" in shown and "not read here" in shown


# ---------- the Mac app's login items ----------

def _mac_app(box, folder: Path, bundle: str = footprint.MAC_APP_ID, knows: bool = True, hangs: bool = False) -> Path:
    """A Pointe.app whose executable records how it was started, and whether the app was still there. knows=False: a
    released app (0.12.6 and before), whose binary has no UNREGISTER_FLAG; started with it, it would open its window.
    hangs: it never exits."""
    app = folder / "Pointe.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(__import__("plistlib").dumps({"CFBundleIdentifier": bundle,
                                                                               "CFBundleExecutable": "Pointe"}))
    log = box.home.parent / "app-calls"
    (app / "Contents" / "MacOS" / "Pointe").write_text(
        f'#!/bin/sh\n{"# handles " + footprint.UNREGISTER_FLAG if knows else "# a released app"}\n'
        f'echo "$* $(ls -d "{app}" >/dev/null 2>&1 && echo app-there)" >> "{log}"\n{"sleep 300" if hangs else ""}\n')
    (app / "Contents" / "MacOS" / "Pointe").chmod(0o755)
    return log


def test_a_released_app_that_does_not_know_the_flag_is_never_started(box, capsys):
    """Started with a flag it does not know, a released app opens its window and may register Keep Pointe running
    again, which would start Pointe after its folder was deleted. So it is not started: a step by hand instead, and
    the launch agent is still booted out."""
    from pointe import uninstall

    log = _mac_app(box, box.home / "Applications", knows=False)
    launchd = box.home.parent / "launchd"
    (box.fake / "launchctl").write_text(f'#!/bin/sh\ncase "$1" in\n  bootout) echo "$2" > "{launchd}" ;;\n'
                                        f'  print) [ ! -f "{launchd}" ] ;;\nesac\n')
    (box.fake / "launchctl").chmod(0o755)
    box.monkeypatch.setattr(footprint, "launch_agent_loaded", lambda: True)
    groups = uninstall.plan()
    assert not [i for i in groups["own"] if footprint.UNREGISTER_FLAG in i.command]
    step = [i.by_hand for i in groups["by_hand"] if "login items" in i.what]
    assert step and "Keep Pointe running" in step[0] and "System Settings" in step[0], groups["by_hand"]
    box.monkeypatch.setattr(uninstall.sys, "platform", "darwin")
    uninstall.main(["--yes"])
    assert not log.exists(), "the released app was started"
    assert launchd.read_text().strip() == f"gui/{os.getuid()}/{footprint.LAUNCH_AGENT}"


def test_a_debug_build_whose_code_is_in_a_dylib_beside_the_executable_counts(box):
    """Xcode's Debug builds put the app's code in Contents/MacOS/<name>.debug.dylib and leave a stub executable."""
    _mac_app(box, box.home / "Applications", knows=False)
    macos = box.home / "Applications" / "Pointe.app" / "Contents" / "MacOS"
    assert not footprint.supports_unregister(macos.parent.parent)
    (macos / "Pointe.debug.dylib").write_bytes(b"\0" + footprint.UNREGISTER_FLAG.encode() + b"\0")
    assert footprint.supports_unregister(macos.parent.parent)


@pytest.mark.keychain  # calls code that would run the keychain tool (tests/test_keychain_guard.py)
def test_an_app_that_hangs_on_the_flag_is_cut_off_in_seconds(box):
    from pointe import uninstall

    _mac_app(box, box.home / "Applications", hangs=True)
    item = next(i for i in footprint.plan()["own"] if footprint.UNREGISTER_FLAG in i.command)
    assert item.timeout <= 10
    item.timeout = 1
    start = time.monotonic()
    assert uninstall.remove(item).startswith("failed") and time.monotonic() - start < 5


def test_with_the_app_already_gone_its_login_items_are_still_named(box):
    """The app was used here (macOS keeps its settings) and deleted by hand: its login items may still be on."""
    (box.home / "Library" / "Preferences").mkdir(parents=True)
    (box.home / "Library" / "Preferences" / f"{footprint.MAC_APP_ID}.plist").write_bytes(b"")
    step = [i for i in footprint.plan()["own"] if "login items" in i.what]
    assert len(step) == 1 and "System Settings" in step[0].by_hand and not step[0].command
    assert "Login Items & Extensions" in "\n".join(footprint.report())


def test_the_login_items_are_unregistered_by_the_app_before_it_is_deleted(box, capsys):
    from pointe import uninstall

    log = _mac_app(box, box.home / "Applications")
    launchd = box.home.parent / "launchd"
    (box.fake / "launchctl").write_text(f'#!/bin/sh\ncase "$1" in\n  bootout) echo "$2" > "{launchd}" ;;\n'
                                        f'  print) [ ! -f "{launchd}" ] ;;\nesac\n')
    (box.fake / "launchctl").chmod(0o755)
    box.monkeypatch.setattr(footprint, "launch_agent_loaded", lambda: True)
    shown = "\n".join(footprint.report())
    assert "login items, when turned on: Open at login, and Keep Pointe running" in shown
    assert f"The launch agent {footprint.LAUNCH_AGENT}, loaded in launchd now" in shown
    box.monkeypatch.setattr(uninstall.sys, "platform", "darwin")
    assert uninstall.main(["--yes"]) == 0
    out = capsys.readouterr().out
    assert log.read_text() == f"{footprint.UNREGISTER_FLAG} app-there\n", "unregistered while the app is there"
    assert launchd.read_text().strip() == f"gui/{os.getuid()}/{footprint.LAUNCH_AGENT}"
    assert not (box.home / "Applications" / "Pointe.app").exists() and "Login Items & Extensions" in out


def test_each_copy_of_the_app_unregisters_its_own_login_items(box, capsys):
    """~/Applications and /Applications may each hold a Pointe.app, and each registers its own Open at login."""
    from pointe import uninstall

    system = box.home.parent / "system-apps"
    system.mkdir()
    box.monkeypatch.setenv("POINTE_SYSTEM_APPLICATIONS", str(system))
    log = _mac_app(box, box.home / "Applications")
    _mac_app(box, system)
    unregister = [i for i in footprint.plan()["own"] if i.command and footprint.UNREGISTER_FLAG in i.command]
    assert sorted(i.command[0] for i in unregister) == sorted(str(a / "Pointe.app" / "Contents" / "MacOS" / "Pointe")
                                                             for a in (box.home / "Applications", system))
    assert uninstall.main(["--yes"]) in (0, 1)
    assert log.read_text() == f"{footprint.UNREGISTER_FLAG} app-there\n" * 2


def test_another_apps_pointe_app_and_a_throwaway_homes_launchd_are_left_alone(box):
    _mac_app(box, box.home / "Applications", bundle="com.example.pointe")
    calls = box.home.parent / "launchctl-calls"
    (box.fake / "launchctl").write_text(f'#!/bin/sh\necho "$*" >> "{calls}"\n')
    (box.fake / "launchctl").chmod(0o755)
    assert not [i for i in footprint.plan()["own"] if "Pointe.app" in i.what or "launch agent" in i.what]
    assert not calls.exists(), "this account's launchd is asked only with its own HOME"


def test_the_flag_and_the_label_are_the_apps():
    swift = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeMacKit" / "KeepRunning.swift").read_text()
    assert f'unregisterFlag = "{footprint.UNREGISTER_FLAG}"' in swift and f'label = "{footprint.LAUNCH_AGENT}"' in swift
    app = (ROOT / "apps" / "macos" / "PointeMac" / "PointeMacApp.swift").read_text()
    assert "CommandLine.arguments.contains(KeepRunning.unregisterFlag)" in app and "LoginItems.unregisterAll()" in app


# ---------- the Twingate connector ----------

def _docker(box, container: bool = True, image: bool = True, down: bool = False, label: str = "voice-connector",
            context: str = "colima", current: str | None = None, saved: bool = True) -> Path:
    """A fake docker whose container and image are in the context `context` (`current` is the one `docker context show`
    names now; `saved`: voice-connector wrote the context beside the name): the container (with the label
    io.ballerine.pointe=`label`) and the image exist or not. Each command that changes something is recorded, with
    whether the state folder (which names the container) was still there. `ps` answers the container's id only for the
    label and the name it was asked for."""
    log = box.home.parent / "docker-calls"
    (box.fake / "docker").write_text(f"""#!/bin/sh
[ -d "{box.state}" ] && s=with-state || s=no-state
{'echo "Cannot connect to the Docker daemon" >&2; exit 1' if down else ''}
if [ "$1" = --context ]; then [ "$2" = "{context}" ] || exit 9; shift 2; elif [ "$1 $2" != "context show" ]; then exit 9; fi
case "$1 $2" in
  "context show") echo "{current or context}" ;;
  "container inspect") {f'echo "{label} twingate/connector:1"' if container else 'echo "Error: No such container: tg-pointe" >&2; exit 1'} ;;
  "image inspect") {'echo sha256:1' if image else 'exit 1'} ;;
  "ps -aq") case "$*" in *"label=io.ballerine.pointe=voice-connector"*"name=^/tg-pointe$"*) {'echo 0f1e2d' if container and label == "voice-connector" else ':'} ;; esac ;;
  *) echo "$* $s" >> "{log}" ;;
esac
""")
    (box.fake / "docker").chmod(0o755)
    (box.state / "twingate-connector.name").write_text("tg-pointe\n")
    if saved:
        (box.state / "twingate-connector.context").write_text(f"{context}\n")
    return log


def test_the_connector_container_is_listed_and_removed_before_the_folder_that_names_it(box, capsys):
    """Only the container voice-connector labelled, in the Docker context named, and found again by that label at the
    time it is removed: a container of the same name in another context, or of another program, is never touched."""
    from pointe import uninstall

    log = _docker(box)
    groups = footprint.plan()
    shown = "\n".join(footprint.report())
    assert "The Docker container tg-pointe in the Docker context colima (the Twingate connector" in shown
    assert [i for i in groups["shared"] if i.command and "rmi" in i.command and "colima" in i.command]
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert log.read_text() == "rm -f 0f1e2d with-state\n", "the container goes first; the image is shared: asked"


def test_a_connector_in_another_docker_context_than_the_current_one_is_found_where_it_was_started(box, capsys):
    from pointe import uninstall

    log = _docker(box, context="colima", current="desktop-linux")
    shown = "\n".join(footprint.report())
    assert "The Docker container tg-pointe in the Docker context colima (the Twingate connector" in shown, shown
    assert uninstall.main(["--yes"]) == 0, capsys.readouterr().out
    assert log.read_text() == "rm -f 0f1e2d with-state\n"


def test_a_connector_whose_context_was_not_saved_is_looked_for_in_the_current_one_and_says_so(box, capsys):
    _docker(box, saved=False)
    shown = "\n".join(footprint.report())
    assert "in the Docker context colima, the current one (voice-connector did not save the context it was started in)" in shown, shown


def test_voice_connector_saves_the_docker_context_it_starts_the_connector_in(tmp_path):
    fake = tmp_path / "fakebin"
    fake.mkdir()
    for name, body in {"uname": "echo Linux", "hostname": "echo box",
                       "docker": 'case "$1 $2" in "context show") echo colima ;; esac'}.items():
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    (tmp_path / "state").mkdir()
    command = ('docker run -d --env TWINGATE_NETWORK="n" --env TWINGATE_ACCESS_TOKEN="a" --env TWINGATE_REFRESH_TOKEN="r" '
               '--name "tg-pointe" twingate/connector:1')
    got = subprocess.run([str(ROOT / "bin" / "voice-connector")], input=command, capture_output=True, text=True, timeout=30,
                         env={"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path), "CLAUDE_VOICE_STATE": str(tmp_path / "state")})
    assert got.returncode == 0, got.stderr
    assert (tmp_path / "state" / "twingate-connector.context").read_text().strip() == "colima"


def test_a_connector_without_pointes_label_is_left_to_you(box, capsys):
    """Started before voice-connector labelled its container: probably Pointe's, so listed, with the command."""
    from pointe import uninstall

    log = _docker(box, label="")
    shown = "\n".join(footprint.report())
    assert "probably Pointe's" in shown and "docker --context colima rm -f tg-pointe" in shown
    assert uninstall.main(["--yes"]) == 0
    assert not log.exists(), "a container without the label is never removed here"


def test_a_connector_that_is_gone_is_not_listed_and_one_docker_cannot_see_is_left_to_you(box, capsys):
    from pointe import uninstall

    _docker(box, container=False)
    assert "tg-pointe" not in "\n".join(footprint.report())
    _docker(box, down=True)
    assert "when it runs, docker rm -f tg-pointe" in "\n".join(footprint.report())
    assert uninstall.main(["--yes"]) == 0
    out = capsys.readouterr().out
    assert "when it runs, docker rm -f tg-pointe" in out and "Pointe is removed." not in out


def test_voice_connector_labels_its_container_with_the_label_footprint_removes_by():
    run = (ROOT / "bin" / "voice-connector").read_text()
    assert f"--label {footprint.CONNECTOR_LABEL}" in run and footprint.CONNECTOR_LABEL == "io.ballerine.pointe=voice-connector"


@pytest.mark.parametrize("where", [".local/bin", ".claude/local", ".npm-global/bin", ".volta/bin", ".bun/bin",
                                   ".nvm/versions/node/v22.3.0/bin"])
def test_uninstall_finds_claude_wherever_pointe_claude_plugin_does(box, where):
    """bin/pointe-claude-plugin adds the plugin with the claude it finds off the PATH too (a Mac app's PATH is short);
    uninstall must find that claude to take the plugin out again."""
    plugin = (ROOT / "bin" / "pointe-claude-plugin").read_text()
    assert f'$HOME/{where.split("/v")[0] if "nvm" in where else where}' in plugin.replace('"$HOME"/', "$HOME/")
    (box.home / where).mkdir(parents=True)
    (box.home / where / "claude").write_text("#!/bin/sh\n")
    (box.home / where / "claude").chmod(0o755)
    box.monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert footprint._claude() == str(box.home / where / "claude")


# ---------- every path in the source is either listed or only read ----------

# A path under HOME that the source names but Pointe never writes, and why. A path written outside the state folder
# belongs in footprint.plan() instead, and in _run_the_writers or _plant_the_rest above.
READ_ONLY = {
    ".claude": "Claude Code's folder: transcripts and settings are read (harnesses/claude_code.py, discovery.py)",
    ".claude/local/claude": "where Claude Code's installer puts claude: run by uninstall",
    ".local/bin/claude": "the same",
    ".npm-global/bin/claude": "where npm puts claude: run by uninstall, as by pointe-claude-plugin",
    ".volta/bin/claude": "where Volta puts claude: the same",
    ".bun/bin/claude": "where Bun puts claude: the same",
    ".codex": "Codex's folder: its app-server socket is connected to (harnesses/codex.py)",
    ".config/opencode/service.json": "OpenCode's own service file, read for its address (harnesses/opencode.py)",
    ".local/bin": "on the PATH of each script, so uv and pointe are found; the folder itself is not written",
    "Applications": "where Chrome and the Mac app are looked for; pointe apps mac writes Applications/Pointe.app",
    "Library": "the parent of the provisioning-profile folders, read by pointe apps",
    "Library/LaunchAgents": "read by the phone check: a launch agent that holds the phone port",
    "Library/Keychains": "checked for a keychain to save a key in (keys.py); never written",
    ".claude/plugins/cache/pointe": "uninstall.plugin_left: whether the plugin is still installed",
    ".pointe/": "a message naming the standalone install's folder (install.sh)",
}
# Written outside the folder, and listed: tests above make each and check footprint names it.
WRITTEN = {".local/bin/pointe", ".zshrc", ".bashrc", ".bash_profile", ".config/opencode/plugins/pointe-voice.ts",
           # pointe node service install: footprint.node_service_items (tests/test_node_service.py makes each)
           ".config/systemd/user/pointe-node.service", "Library/LaunchAgents/io.ballerine.pointe.node.plist",
           ".config/systemd/user",
           ".pointe", ".cache/huggingface", "Applications/Pointe.app", ".local/bin/uv",
           # Xcode writes a profile there when pointe apps signs for your team: footprint.profiles()
           "Library/Developer/Xcode/UserData/Provisioning Profiles", "Library/MobileDevice/Provisioning Profiles"}

_PY = re.compile(r'''Path\.home\(\)\s*((?:/\s*["'][^"'\n]*["']\s*)*)|expanduser\(\s*["']~/([^"'\n]*)["']''')
_SH = re.compile(r'''(?:\$HOME|\$\{HOME\})/([A-Za-z0-9._@-][A-Za-z0-9._/@-]*)''')


def _named_paths() -> dict[str, set[str]]:
    sources = [p for p in (ROOT / "pointe").rglob("*.py") if p.name not in ("footprint.py", "uninstall.py")]
    sources += [p for p in (ROOT / "bin").iterdir() if p.is_file()] + [ROOT / "install.sh"]
    found: dict[str, set[str]] = {}
    for source in sources:
        text = source.read_text(errors="replace")
        if source.suffix == ".py":
            for m in _PY.finditer(text):
                parts = re.findall(r'''["']([^"'\n]*)["']''', m.group(1) or "") + [m.group(2) or ""]
                path = "/".join(p.strip("/") for p in parts if p.strip("/"))
                if path:
                    found.setdefault(path, set()).add(source.name)
        else:
            for m in _SH.finditer(text):
                found.setdefault(m.group(1).rstrip("."), set()).add(source.name)
    return found


def test_every_home_path_in_the_source_is_listed_or_only_read():
    state = {".claude-voice"}
    unknown = {path: sorted(files) for path, files in _named_paths().items()
               if path.split("/")[0] not in state and path not in READ_ONLY and path not in WRITTEN}
    assert not unknown, ("a path under HOME that footprint does not account for: list it in footprint.plan() and make it "
                         f"in this file's writers, or add it to READ_ONLY with why: {unknown}")


def test_the_downloads_land_where_footprint_looks(tmp_path):
    """Kokoro's folder is Pipecat's (KOKORO_CACHE_DIR, read from its source: kokoro-onnx itself is an optional extra) and
    the model cache is huggingface_hub's, as local.py reads it: footprint's paths follow theirs, with and without HF_HOME."""
    import importlib.util

    source = Path(importlib.util.find_spec("pipecat").submodule_search_locations[0]) / "services" / "kokoro" / "tts.py"
    assert 'KOKORO_CACHE_DIR = Path(os.path.expanduser("~/.cache/pipecat/kokoro-onnx"))' in source.read_text()
    assert 'home() / ".cache" / "pipecat" / "kokoro-onnx"' in (ROOT / "pointe" / "footprint.py").read_text()
    probe = (f"import sys; sys.path[:0] = [{str(ROOT)!r}]; from pointe import footprint, local; "
             "print(local._hub_repo('a/b').parent); print(footprint.hf_hub())")
    for extra, hub in (({}, tmp_path / ".cache" / "huggingface" / "hub"), ({"HF_HOME": str(tmp_path / "hf")}, tmp_path / "hf" / "hub")):
        got = subprocess.run([sys.executable, "-c", probe], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", **extra},
                             capture_output=True, text=True, timeout=120)
        assert got.stdout.strip().split("\n")[-2:] == [str(hub), str(hub)], got.stderr[-800:]


# ---------- hooks ----------

def test_each_hook_is_listed_with_what_it_does():
    lines = footprint.hook_lines(ROOT / "hooks" / "hooks.json")
    events = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    for event, groups in events.items():
        for group in groups:
            for hook in group["hooks"]:
                script = footprint.hook_script(hook["command"])
                assert script in footprint.DOES, f"{script}: say what it does in footprint.DOES"
                assert any(line.split()[:2] == [event, script] for line in lines), (event, script)
    assert footprint.hook_count(ROOT / "hooks" / "hooks.json") == sum(1 for line in lines if line.split()[0] in events)


def test_with_pointe_stopped_the_permission_hook_never_runs_lsof(box):
    """Set up, then stopped: a pid file whose process is gone. lsof (100 to 200 ms) is not needed to know nothing of
    ours listens."""
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    (box.state / "token").write_text("t")
    (box.state / "daemon.pid").write_text(f"{gone.pid}\n")
    calls = box.home.parent / "lsof-calls"
    for name in ("lsof", "ss", "curl"):
        (box.fake / name).write_text(f'#!/bin/sh\necho {name} >> "{calls}"\nexit 1\n')
        (box.fake / name).chmod(0o755)
    for script in ("voice-permission-hook", "voice-ours"):
        got = subprocess.run([str(ROOT / "bin" / script)], env=box.env, input="{}", capture_output=True, text=True, timeout=30)
        assert got.stdout == "" and not calls.exists(), (script, calls.read_text() if calls.exists() else "")


# ---------- hosts ----------

def test_the_daemon_and_the_node_record_their_hosts_from_the_moment_their_port_is_bound():
    """Not before: a second start that cannot bind leaves the running one's record alone. Never in a test process:
    an audit hook stays for the process's life."""
    for source, run in (("daemon.py", "SERVER.run("), ("node.py", "server = uvicorn.Server(")):
        text = (ROOT / "pointe" / source).read_text()
        body = text[text.index("loopback_sockets(port)"):]
        assert body.index("footprint.record_hosts(") < body.index(run), source
    assert (ROOT / "pointe" / "daemon.py").read_text().rstrip().endswith('main(record_hosts=True)')
    assert "serve(parser.parse_args(argv).port, record_hosts=True)" in (ROOT / "pointe" / "node.py").read_text()


def _recording(tmp_path, body: str, every: float = 0.05) -> dict:
    """`body` run in a process of its own after record_hosts, with every name looked up answering 127.0.0.1."""
    script = f"""
import socket, sys, time
sys.path[:0] = [{str(ROOT)!r}]
from pointe import footprint
real = socket.getaddrinfo
socket.getaddrinfo = lambda host, *a, **k: real("127.0.0.1", *a, **k)
footprint.record_hosts(__import__('pathlib').Path({str(tmp_path)!r}), every={every})
server = socket.socket(); server.bind(("127.0.0.1", 0)); server.listen()
port = server.getsockname()[1]
{body}
"""
    got = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=30)
    assert got.returncode == 0, got.stderr
    assert (tmp_path / footprint.HOSTS_FILE).stat().st_mode & 0o777 == 0o600
    return json.loads((tmp_path / footprint.HOSTS_FILE).read_text())


def test_each_connection_and_datagram_is_recorded_with_every_name_its_address_was_looked_up_by(tmp_path):
    record = _recording(tmp_path, """
socket.create_connection(("127.0.0.1", port)).close()  # by number: no name for it yet
socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", 9))
socket.getaddrinfo("api.example.com", port)  # two names for one address, both looked up before the connection
socket.create_connection(("ENG.Ballerine.com.", port)).close()  # kept as DNS compares names
time.sleep(0.5)
""")
    seen = record["addresses"]["127.0.0.1"]
    assert seen["names"] == ["api.example.com", "eng.ballerine.com"] and seen["count"] == 3 and 9 in seen["ports"], record
    assert record["who"] == "daemon"


def test_the_last_seconds_are_saved_at_exit(tmp_path):
    record = _recording(tmp_path, 'socket.create_connection(("api.example.com", port)).close()', every=60)
    assert record["addresses"]["127.0.0.1"]["names"] == ["api.example.com"], record


def test_past_16_names_for_one_address_a_ballerine_name_is_still_kept(tmp_path):
    """A shared CDN address answers for many names, and the list per address is capped; a name of Ballerine's is kept
    past the cap, or "0 hosts run by Ballerine" could be said of an address that served one."""
    record = _recording(tmp_path, """
for i in range(20):
    socket.getaddrinfo(f"site{i}.example.com", port)
socket.getaddrinfo("eng.ballerine.com", port)
socket.create_connection(("127.0.0.1", port)).close()
""")
    names = record["addresses"]["127.0.0.1"]["names"]
    assert "eng.ballerine.com" in names and len(names) == 17, names


def test_a_record_whose_pid_now_belongs_to_another_program_is_not_called_running(tmp_path):
    """After a restart the daemon's old pid may be another process's: running means that pid is Pointe's daemon or node."""
    (tmp_path / footprint.HOSTS_FILE).write_text(json.dumps({"pid": os.getpid(), "who": "daemon", "started": 1, "addresses": {}}))
    assert footprint.read_hosts(tmp_path)["running"] is False
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "pointe/daemon.py"])
    try:
        (tmp_path / footprint.HOSTS_FILE).write_text(json.dumps({"pid": proc.pid, "who": "daemon", "started": 1, "addresses": {}}))
        assert footprint.read_hosts(tmp_path)["running"] is True
    finally:
        proc.kill()
        proc.wait()


def _record(*addresses, running: bool = True) -> dict:
    """Each address as "ip" or ("ip", ["name", ...])."""
    rows = [a if isinstance(a, tuple) else (a, []) for a in addresses]
    return {"pid": 1, "who": "daemon", "started": time.time(), "running": running,
            "addresses": {ip: {"names": names, "ports": [443], "count": 2} for ip, names in rows}}


ANTHROPIC = ("160.79.104.10", ["api.anthropic.com"])


def test_zero_hosts_run_by_ballerine_is_said_only_when_it_is_true(box):
    vendors = _record(ANTHROPIC, ("34.1.2.3", ["stt-rt.soniox.com"]), "127.0.0.1", "192.168.1.20", "100.101.102.103")
    assert footprint.host_lines(vendors)[-1].strip().startswith("The daemon reached 0 hosts run by Ballerine")
    for name in ("eng.ballerine.com", "ENG.ballerine.com.", "pointe.Ballerine.IO"):
        ours = "\n".join(footprint.host_lines(_record(ANTHROPIC, ("104.18.1.1", ["cdn.example.net", name]))))
        assert "1 host run by Ballerine" in ours and "0 hosts" not in ours, name
    unnamed = "\n".join(footprint.host_lines(_record(ANTHROPIC, "8.8.8.8")))
    assert "cannot say" in unnamed and "0 hosts" not in unnamed, unnamed


def test_the_standalone_install_says_where_install_sh_came_from(box):
    (box.home / ".pointe").mkdir()
    lines = footprint.host_lines(_record(ANTHROPIC))
    assert lines[-2].strip().startswith("The daemon reached 0 hosts run by Ballerine")
    assert "install.sh" in lines[-1] and "eng.ballerine.com, which Ballerine runs" in lines[-1]


def test_a_host_outside_the_egress_allowlist_is_marked(box):
    lines = "\n".join(footprint.host_lines(_record(ANTHROPIC, ("52.1.2.3", ["collector.example.net"]),
                                                    ("160.79.104.11", ["API.Anthropic.com."]))))
    assert "collector.example.net (52.1.2.3)" in lines and "not in docs/security/egress-allowlist.txt" in lines
    assert "api.anthropic.com (160.79.104.10)" in lines and lines.count("not in docs/security/egress-allowlist.txt") == 1


def test_each_address_says_where_it_is():
    assert footprint.where("127.0.0.1") == footprint.where("::1") == footprint.where("localhost") == "this computer"
    assert footprint.where("192.168.1.20") == footprint.where("fe80::1") == "your network"
    assert footprint.where("100.101.102.103") == footprint.where("fd7a:115c:a1e0::1") == "tailnet or VPN"
    assert footprint.where("8.8.8.8") == "internet"
    named = "\n".join(footprint.host_lines(_record(("100.101.102.103", ["phone.example.internal"]), ("127.0.0.1", ["localhost"]))))
    assert re.search(r"phone.example.internal \(100.101.102.103\)\s+tailnet or VPN", named), named


def test_with_no_record_it_says_so(box):
    assert "No record" in "\n".join(footprint.report())


# ---------- the command ----------

@pytest.mark.parametrize("python", [sys.executable, "/usr/bin/python3"])
def test_pointe_footprint_runs_on_the_python_macos_ships(box, python):
    """bin/pointe runs it with python3 -I, as uninstall: no uv, nothing but the standard library; on a new Mac that
    python3 is Apple's 3.9."""
    if not Path(python).exists():
        pytest.skip(f"no {python}")
    got = subprocess.run([python, "-I", "-c", "import runpy, sys; sys.path.insert(0, sys.argv[1]); from pointe import footprint; "
                          "footprint._in_keychain = lambda name: False; footprint.keychain_entries = lambda: []; "
                          "sys.exit(footprint.main([]))", str(ROOT)],
                         env=box.env, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert got.stdout.startswith("Pointe's own folder: ~/.claude-voice/") and "Claude Code hooks" in got.stdout
    text = (ROOT / "pointe" / "footprint.py").read_text()
    imports = set(re.findall(r"^import (\w+)|^from (?!pointe\b)(\w+) import|^from pointe import (\w+)", text, re.M))
    assert {name for pair in imports for name in pair if name} <= set(sys.stdlib_module_names) | {"shell_alias", "__future__"}


def test_doctor_shows_the_same_list(box):
    from pointe import doctor

    _run_the_writers(box)
    lines = "\n".join(doctor.footprint_lines())
    for item in (i for i in footprint.plan()["own"] if i.shown and i.path != box.state):
        assert footprint._shown(item) in lines, item.what
    assert "pointe footprint" in lines


def test_the_state_folder_says_it_holds_each_calls_text_record(box):
    """callrecord.py writes calls/ there: what was said, sent and answered in each call."""
    (box.state / "calls").mkdir()
    (box.state / "calls" / "2026-12-06-090000.jsonl").write_text("{}\n")
    shown = "\n".join(footprint.report())
    assert "\n  calls/: 1 call record (" in shown and "each send and each answer to a permission" in shown


def test_pointe_mcp_added_to_an_agent_is_listed_with_how_to_remove_it(box):
    """docs/harnesses.md tells a person to add `pointe mcp` to their agents. Pointe never writes those files, but once
    it is uninstalled each entry is a server that fails at the agent's start: footprint names each, and how."""
    home = box.home
    (home / ".claude.json").write_text(json.dumps({
        "mcpServers": {"pointe": {"type": "stdio", "command": "pointe", "args": ["mcp"]},
                       "other": {"command": "npx", "args": ["-y", "something", "mcp"]}},
        "projects": {"/w/billing": {"mcpServers": {"ask": {"command": "/u/.claude-voice/bin/pointe", "args": ["mcp"]}}}}}))
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text('model = "x"\n\n[mcp_servers.pointe]\ncommand = "pointe"\nargs = ["mcp"]\n'
                                                 'tool_timeout_sec = 900\n\n[mcp_servers.pointe.env]\nA = "b"\n\n'
                                                 '[mcp_servers.docs]\ncommand = "docs-mcp"\n')
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.jsonc").write_text(
        '{\n  // mine\n  "mcp": {"servers": {"pointe": {"type": "local", "command": ["pointe", "mcp"],},},\n'
        '          "old": {"type": "local", "command": ["pointe", "mcp"], "enabled": true}},\n}\n')
    (home / ".cursor").mkdir()
    (home / ".cursor" / "mcp.json").write_text('{"mcpServers": {"pointe": {"command": "pointe", "args": ["mcp"]}}}')
    desktop = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    desktop.parent.mkdir(parents=True)
    desktop.write_text('{"mcpServers": {"pointe": {"command": "/opt/homebrew/bin/pointe", "args": ["mcp"]}}}')
    listed = {i.what.split(" (")[0]: i.by_hand for i in footprint.plan(keys=False)["own"] if "MCP server" in i.what}
    assert listed == {
        f"The MCP server pointe in {home / '.claude.json'}": "claude mcp remove --scope user pointe",
        f"The MCP server ask in {home / '.claude.json'}, for /w/billing": "in /w/billing: claude mcp remove --scope local ask",
        f"The MCP server pointe in {home / '.codex' / 'config.toml'}": "codex mcp remove pointe",
        f"The MCP server pointe in {home / '.config' / 'opencode' / 'opencode.jsonc'}":
            f"delete the pointe entry under \"mcp\" in {home / '.config' / 'opencode' / 'opencode.jsonc'}",
        f"The MCP server old in {home / '.config' / 'opencode' / 'opencode.jsonc'}":
            f"delete the old entry under \"mcp\" in {home / '.config' / 'opencode' / 'opencode.jsonc'}",
        f"The MCP server pointe in {home / '.cursor' / 'mcp.json'}":
            f"delete the pointe entry under \"mcpServers\" in {home / '.cursor' / 'mcp.json'}",
        f"The MCP server pointe in {desktop}": f"delete the pointe entry under \"mcpServers\" in {desktop}"}
    from pointe import uninstall
    assert sum("MCP server" in i.what for i in uninstall.plan()["by_hand"]) == 7
