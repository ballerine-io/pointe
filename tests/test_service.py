"""`pointe service`: a systemd user unit that keeps a Linux hub running (docs/keep-running.md), and on a Mac the status
of the Mac app's launch agent. Fakes of systemctl, loginctl and launchctl first on the PATH play systemd and launchd: no
test reaches this machine's own. Every key here is invented."""

import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import footprint  # noqa: E402
from pointe import keyfile  # noqa: E402
from pointe import service  # noqa: E402

SECRET = "AIza-synthetic-service-0123456789"

# systemd's user manager, as far as service.py and voice-daemon ask it. $SD holds its state: `down` (no manager),
# `active`, and the unit's restarts. enable makes the WantedBy link, as systemctl does.
SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "$CALLS"
[ "$1" = --user ] || exit 9
shift
[ -f "$SD/down" ] && { echo "Failed to connect to bus: No medium found" >&2; exit 1; }
WANTS="$UNITDIR/default.target.wants/pointe.service"
case "$1" in
  show) if [ "$2" = --property=Version ]; then echo "Version=255.4-1ubuntu8"; exit 0; fi
        if [ -f "$SD/active" ]; then echo "ActiveState=active"; echo "SubState=running"; echo "MainPID=4242"
        else echo "ActiveState=inactive"; echo "SubState=dead"; echo "MainPID=0"; fi
        echo "LoadState=loaded"
        [ -L "$WANTS" ] && echo "UnitFileState=enabled" || echo "UnitFileState=disabled"
        echo "NRestarts=${RESTARTS:-0}"; echo "ExecMainStatus=0"; echo "Result=success" ;;
  enable) [ -f "$UNITDIR/pointe.service" ] || exit 1
          mkdir -p "$(dirname "$WANTS")" && ln -sf "$UNITDIR/pointe.service" "$WANTS"; touch "$SD/active" ;;
  disable) rm -f "$WANTS" "$SD/active"; rmdir "$(dirname "$WANTS")" 2>/dev/null || true ;;
  is-enabled) [ -L "$WANTS" ] ;;
  daemon-reload|reset-failed) ;;
  *) exit 2 ;;
esac
"""
LOGINCTL = r"""#!/bin/bash
echo "loginctl $*" >> "$CALLS"
[ -n "$LINGER" ] || { echo "Failed to get user: User ID 1000 is not logged in or lingering" >&2; exit 1; }
echo "$LINGER"
"""
# `launchctl print gui/<uid>/io.ballerine.pointe.daemon` as macOS 15 prints a running job (abridged).
LAUNCHCTL_PRINT = """gui/501/io.ballerine.pointe.daemon = {
\tactive count = 1
\tpath = /Applications/Pointe.app/Contents/Library/LaunchAgents/io.ballerine.pointe.daemon.plist
\ttype = LaunchAgent
\tstate = running

\tprogram = /bin/sh
\targuments = {
\t\t/bin/sh
\t}
\truns = 3
\tpid = 8123
\tlast exit code = 1
\tspawn type = interactive (4)
}
"""
LAUNCHCTL = f"""#!/bin/bash
echo "launchctl $*" >> "$CALLS"
[ -f "$SD/loaded" ] || exit 113
cat <<'PRINT'
{LAUNCHCTL_PRINT}PRINT
"""


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A HOME with Pointe's command in ~/.local/bin, the default state folder and port, the fakes first on the PATH,
    this process as if on Linux, and three keys in the environment that must reach no file and no command."""
    home, fake, sd = tmp_path / "home", tmp_path / "fake", tmp_path / "sd"
    for folder in (home / ".local" / "bin", home / ".config", fake, sd):  # every Linux home has ~/.config
        folder.mkdir(parents=True)
    link = home / ".local" / "bin" / "pointe"
    link.write_text(f"#!/bin/bash\n{footprint.LINK_MARK}: runs an installed Pointe's own bin/pointe.\nexit 0\n")
    link.chmod(0o755)
    for name, text in (("systemctl", SYSTEMCTL), ("loginctl", LOGINCTL), ("launchctl", LAUNCHCTL)):
        (fake / name).write_text(text)
        (fake / name).chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(home / ".claude-voice"),
           "CALLS": str(tmp_path / "calls"), "SD": str(sd), "UNITDIR": str(home / ".config" / "systemd" / "user"),
           "XDG_RUNTIME_DIR": str(tmp_path / "run"), "LINGER": "no",
           "GOOGLE_API_KEY": SECRET, "ANTHROPIC_API_KEY": SECRET + "-a", "OPENAI_API_KEY": SECRET + "-o"}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    for name in ("XDG_CONFIG_HOME", "POINTE_LINK_DIR", "CLAUDE_VOICE_DAEMON_PORT", "DBUS_SESSION_BUS_ADDRESS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(service.sys, "platform", "linux")
    return type("Box", (), {"home": home, "link": link, "sd": sd, "calls": tmp_path / "calls", "env": env,
                            "unit": home / ".config" / "systemd" / "user" / "pointe.service",
                            "monkeypatch": monkeypatch})


def _calls(box) -> list[str]:
    return box.calls.read_text().splitlines() if box.calls.exists() else []


def _tree(home: Path) -> set[str]:
    """Every file, link and folder under HOME."""
    return {str(p.relative_to(home)) for p in home.rglob("*")}


def test_the_unit_runs_pointes_serve_and_systemd_restarts_it_only_after_a_crash():
    text = service.unit_text(Path("/home/avi/.local/bin/pointe"), "/usr/bin:/bin")
    assert text.startswith(service.MARK)
    lines = text.splitlines()
    for line in ('ExecStart="/home/avi/.local/bin/pointe" serve', 'ExecStop="/home/avi/.local/bin/pointe" stop',
                 "Restart=on-failure", "RestartSec=30", "KillMode=process", "WantedBy=default.target",
                 "ConditionPathExists=/home/avi/.local/bin/pointe", 'Environment="PATH=/usr/bin:/bin"'):
        assert line in lines, line
    assert "Restart=always" not in text  # pointe stop (serve exits 0) must stay stopped


def test_the_unit_keeps_percent_signs_dollars_and_quotes_as_themselves():
    text = service.unit_text(Path('/home/a b/100%/$x"/pointe'), '/opt/50%/bin:relative:/usr/bin:/odd\nline:/usr/bin')
    assert 'ExecStart="/home/a b/100%%/$$x\\"/pointe" serve' in text
    assert "ConditionPathExists=/home/a b/100%%/$x\"/pointe" in text  # a condition expands no variable
    assert 'Environment="PATH=/opt/50%%/bin:/usr/bin"' in text  # relative, unprintable and repeated folders dropped


def test_install_writes_the_unit_enables_it_now_and_says_lingering_and_keys(box, capsys):
    assert service.main(["install"]) == 0
    out = capsys.readouterr().out
    assert box.unit.read_text().startswith(service.MARK)
    assert stat.S_IMODE(box.unit.stat().st_mode) == 0o644
    assert f'ExecStart="{box.link}" serve' in box.unit.read_text()
    calls = [c for c in _calls(box) if c.startswith("systemctl")]
    assert calls[:3] == ["systemctl --user show --property=Version", "systemctl --user daemon-reload",
                         "systemctl --user enable --now pointe.service"]
    assert "Now: active (running)" in out
    assert "lingering is off" in out and f"loginctl enable-linger {service.user()}" in out
    assert "pointe key <vendor> --file" in out


def test_the_unit_and_what_install_says_hold_no_key(box, capsys):
    assert service.main(["install"]) == 0
    assert service.main(["status"]) == 0
    said = capsys.readouterr().out + box.unit.read_text() + "\n".join(_calls(box))
    assert SECRET not in said
    for name in ("GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        assert name not in box.unit.read_text()


def test_install_again_keeps_one_unit_and_starts_nothing_twice(box):
    assert service.main(["install"]) == 0
    assert service.main(["install"]) == 0
    assert [c for c in _calls(box) if "enable" in c] == ["systemctl --user enable --now pointe.service"] * 2
    assert list((box.unit.parent / "default.target.wants").iterdir()) == [box.unit.parent / "default.target.wants" / "pointe.service"]


def test_install_leaves_a_unit_it_did_not_write(box, capsys):
    box.unit.parent.mkdir(parents=True)
    box.unit.write_text("[Service]\nExecStart=/usr/bin/something-else\n")
    assert service.main(["install"]) == 1
    assert "was not written by Pointe" in capsys.readouterr().out
    assert box.unit.read_text() == "[Service]\nExecStart=/usr/bin/something-else\n"
    assert not [c for c in _calls(box) if "enable" in c]
    assert service.main(["uninstall"]) == 1 and box.unit.exists()


@pytest.mark.parametrize("name,value,said", [("CLAUDE_VOICE_STATE", "/tmp/another-state", "state folder of its own"),
                                             ("CLAUDE_VOICE_DAEMON_PORT", "7870", "port of its own")])
def test_install_refuses_a_pointe_with_a_folder_or_port_of_its_own(box, capsys, name, value, said):
    """voice-daemon hands a start to the unit for the default folder and port only, as it does to launchd."""
    box.monkeypatch.setenv(name, value)
    assert service.main(["install"]) == 1
    assert said in capsys.readouterr().out and not box.unit.exists()


def test_install_without_pointes_command_says_to_install_pointe_first(box, capsys):
    box.link.write_text("#!/bin/sh\necho another tool\n")
    assert service.main(["install"]) == 1
    assert "Install Pointe first" in capsys.readouterr().out and not box.unit.exists()



@pytest.mark.parametrize("how", ["role", "paired"])
def test_on_a_node_install_refuses_in_one_sentence_and_writes_nothing(box, capsys, how):
    """A node's `pointe serve` exits 0 at once (a node is not the voice), so the unit "ran Pointe now" and nothing ran."""
    state = Path(box.env["CLAUDE_VOICE_STATE"])
    state.mkdir()
    if how == "role":
        (state / "role").write_text("node\n")
    else:
        (state / "node.json").write_text('{"hub": {"name": "studio"}}')
    before = _tree(box.home)
    assert service.main(["install"]) == 1
    said = capsys.readouterr().out
    assert said.startswith("Not installed: this computer is a node") and said.count("\n") == 1, said
    assert _tree(box.home) == before and not any("enable" in c for c in _calls(box))

def test_without_a_user_manager_install_says_why_and_writes_nothing(box, capsys):
    (box.sd / "down").touch()
    box.monkeypatch.delenv("XDG_RUNTIME_DIR")  # a shell from su
    assert service.main(["install"]) == 1
    assert "XDG_RUNTIME_DIR" in capsys.readouterr().out and not box.unit.exists()
    box.monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert service.main(["install"]) == 1
    assert "pointe serve under your own supervisor" in capsys.readouterr().out


def test_uninstall_removes_everything_install_added_and_stops_it_through_systemd(box, capsys):
    before = _tree(box.home)
    assert service.main(["install"]) == 0
    assert _tree(box.home) - before  # the unit, its folders and the WantedBy link
    assert service.main(["uninstall"]) == 0
    assert _tree(box.home) == before
    assert "systemctl --user disable --now pointe.service" in _calls(box)  # its ExecStop is pointe stop
    assert "Removed pointe.service" in capsys.readouterr().out


def test_uninstall_removes_the_unit_even_when_systemd_does_not_answer(box, capsys):
    before = _tree(box.home)
    assert service.main(["install"]) == 0
    (box.sd / "down").touch()
    assert service.main(["uninstall"]) == 0
    assert _tree(box.home) == before
    assert "pointe stop stops it" in capsys.readouterr().out


def test_uninstall_keeps_folders_that_hold_something_else(box):
    other = box.home / ".config" / "systemd" / "user" / "syncthing.service"
    other.parent.mkdir(parents=True)
    other.write_text("[Service]\n")
    assert service.main(["install"]) == 0
    assert service.main(["uninstall"]) == 0
    assert other.exists() and not box.unit.exists()


def test_uninstall_says_lingering_stays_when_it_is_on(box, capsys):
    box.monkeypatch.setenv("LINGER", "yes")
    assert service.main(["install"]) == 0
    assert "lingering is on" in capsys.readouterr().out
    assert service.main(["uninstall"]) == 0
    assert f"loginctl disable-linger {service.user()}" in capsys.readouterr().out
    assert not [c for c in _calls(box) if "enable-linger" in c or "disable-linger" in c]  # never changed here


def test_status_says_on_running_restarts_lingering_and_which_keys_never_their_values(box, capsys):
    keyfile.save("GOOGLE_API_KEY", SECRET)
    assert service.main(["install"]) == 0
    capsys.readouterr()
    box.monkeypatch.setenv("RESTARTS", "2")
    assert service.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Keep Pointe running: on" in out and "active (running), pid 4242, restarted 2 times" in out
    assert "~/.config/pointe/keys.env (readable only by you) holds GOOGLE_API_KEY" in out
    assert SECRET not in out
    assert "Pointe: stopped." in out  # voice-daemon status, of the box's state folder


def test_status_with_no_unit_is_off(box, capsys):
    assert service.main(["status"]) == 1
    assert "Keep Pointe running: off" in capsys.readouterr().out


def test_status_names_a_key_file_others_can_read_and_does_not_read_it(box, capsys):
    keyfile.save("GOOGLE_API_KEY", SECRET)
    keyfile.path().chmod(0o644)
    assert service.main(["install"]) == 0
    out = capsys.readouterr().out
    assert "keys.env is not read: others can read or change it" in out and "chmod 600" in out
    assert "GOOGLE_API_KEY" not in out


def test_with_lingering_on_and_no_key_file_install_says_the_keyring_is_locked_at_boot(box, capsys):
    box.monkeypatch.setenv("LINGER", "yes")
    assert service.main(["install"]) == 0
    assert "login keyring stays locked" in capsys.readouterr().out


@pytest.mark.parametrize("text,value", [("yes\n", "yes"), ("Linger=no\n", "no"), ("", None), ("maybe", None)])
def test_lingering_is_read_from_either_form_loginctl_prints(text, value):
    assert service.parse_linger(text) == value


def test_systemctl_show_and_launchctl_print_are_read_by_name():
    assert service.parse_show("ActiveState=active\nMainPID=12\nExecStart={ path=/x ; argv[]=/x serve }\n") == {
        "ActiveState": "active", "MainPID": "12", "ExecStart": "{ path=/x ; argv[]=/x serve }"}
    job = service.parse_launchctl(LAUNCHCTL_PRINT)
    assert (job["state"], job["pid"], job["runs"], job["last exit code"]) == ("running", "8123", "3", "1")
    assert "arguments" not in job or job["arguments"] == "{"  # nested lines are not the job's own


def test_on_a_mac_status_shows_the_mac_apps_launch_agent(box, capsys):
    box.monkeypatch.setattr(service.sys, "platform", "darwin")
    assert service.main(["status"]) == 1
    out = capsys.readouterr().out
    assert "Keep Pointe running: off" in out and "Settings, This Mac, Keep Pointe running" in out
    (box.sd / "loaded").touch()
    assert service.main(["status"]) == 0
    out = capsys.readouterr().out
    assert f"launch agent {service.LAUNCH_AGENT}: running, pid 8123, started 3 times, last exit 1" in out
    assert not [c for c in _calls(box) if c.startswith("systemctl")]


def test_on_a_mac_install_and_uninstall_point_to_the_mac_apps_switch_and_write_nothing(box, capsys):
    box.monkeypatch.setattr(service.sys, "platform", "darwin")
    before = _tree(box.home)
    assert service.main(["install"]) == 1
    assert service.main(["uninstall"]) == 0
    out = capsys.readouterr().out
    assert "open Pointe, Settings, This Mac, Keep Pointe running" in out
    assert "turn it off in Pointe, Settings, This Mac, Keep Pointe running" not in out  # it is off: nothing to turn off
    assert _tree(box.home) == before
    assert not [c for c in _calls(box) if c.startswith("systemctl")]


def test_footprint_lists_the_unit_and_the_key_file_and_pointe_uninstall_removes_both(box, capsys):
    """The unit is Pointe's own; the key file is a key, deleted only on its own yes (--delete-keys)."""
    from pointe import uninstall

    before = _tree(box.home)
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    assert service.main(["install"]) == 0
    groups = footprint.plan(keys=False)
    assert [i.path for i in groups["own"] if "pointe service" in i.what] == [box.unit]
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: False)
    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: [])
    keys = footprint.plan()["keys"]
    assert [(i.what, i.path) for i in keys] == [(f"{keyfile.path()} (Pointe's key file: GOOGLE_API_KEY)", keyfile.folder())]
    shown = "\n".join(footprint.report())
    assert "pointe service" in shown and "keys.env" in shown and SECRET not in shown
    capsys.readouterr()
    assert uninstall.main(["--yes", "--delete-keys"]) == 0, capsys.readouterr().out
    assert SECRET not in capsys.readouterr().out
    left = _tree(box.home) - before
    assert not {p for p in left if ".config" in p}, left
    assert "systemctl --user disable --now pointe.service" in _calls(box)


def test_pointe_uninstall_without_its_yes_for_keys_keeps_the_key_file(box):
    from pointe import uninstall

    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    box.monkeypatch.setattr(footprint, "_in_keychain", lambda name: False)
    box.monkeypatch.setattr(footprint, "keychain_entries", lambda: [])
    assert uninstall.main(["--yes"]) == 0
    assert keyfile.read()[0] == {"GOOGLE_API_KEY": SECRET}


def test_the_key_file_item_names_the_file_only_when_its_folder_holds_more(box):
    assert keyfile.save("GOOGLE_API_KEY", SECRET) is None
    (keyfile.folder() / "notes.txt").write_text("mine\n")
    assert [i.path for i in footprint.key_file_items()] == [keyfile.path()]


def test_os_environ_keys_stay_where_they_were(box):
    """Nothing here takes a key out of, or puts one into, this process's environment."""
    assert service.main(["install"]) == 0
    assert os.environ["GOOGLE_API_KEY"] == SECRET


# ---------- bin/voice-daemon's own start: what it leaves in the state folder for the next start and for a person
# reading it. The daemon here is a tiny server behind a fake uv (tests/test_start_race.py's rig): nothing calls a vendor.

import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

from test_start_race import _kill_listeners, _make  # noqa: E402

NEEDS_LSOF = pytest.mark.skipif(not shutil.which("lsof") or sys.platform == "win32", reason="needs lsof")


@pytest.fixture
def plugin(tmp_path):
    made = _make(tmp_path)
    yield made
    script, env, port, *_ = made
    subprocess.run([str(script), "stop"], env=env, capture_output=True, timeout=60)
    _kill_listeners(port)


def _start(script: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([str(script), "ensure"], env=env, capture_output=True, text=True, timeout=60)


@NEEDS_LSOF
def test_a_start_keeps_the_last_runs_log_beside_the_new_one(plugin):
    """The log of a run that crashed is the evidence, and the start that recovers from the crash used to delete it."""
    script, env, port, state, *_ = plugin
    state.mkdir(parents=True, exist_ok=True)
    (state / "daemon.log").write_text("the run before: Traceback (most recent call last)\n")
    got = _start(script, env)
    assert got.returncode == 0, got.stdout + got.stderr
    assert (state / "daemon.log.1").read_text() == "the run before: Traceback (most recent call last)\n"
    assert "the run before" not in (state / "daemon.log").read_text()
    assert oct((state / "daemon.log.1").stat().st_mode & 0o777) == "0o600"  # it holds session content
    subprocess.run([str(script), "stop"], env=env, capture_output=True, timeout=60)
    assert _start(script, env).returncode == 0
    assert "the run before" not in (state / "daemon.log.1").read_text(), "one run kept, not every run"


@NEEDS_LSOF
def test_the_token_is_made_without_openssl(plugin):
    """A Linux box may have no openssl: the token comes from Pointe's own Python, and a start never leaves an empty one."""
    script, env, port, state, fake, _ = plugin
    (fake / "openssl").write_text("#!/bin/sh\nexit 127\n")
    (fake / "openssl").chmod(0o755)
    venv = script.parents[1] / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')  # a wrapper, never a link to a real binary
    (venv / "python").chmod(0o755)
    got = _start(script, env)
    assert got.returncode == 0, got.stdout + got.stderr
    assert re.fullmatch(r"[0-9a-f]{48}", (state / "token").read_text().strip())
    assert oct((state / "token").stat().st_mode & 0o777) == "0o600"


@NEEDS_LSOF
def test_a_start_that_cannot_make_a_token_says_so_and_leaves_none(plugin):
    script, env, port, state, fake, _ = plugin
    (fake / "openssl").write_text("#!/bin/sh\nexit 127\n")
    (fake / "openssl").chmod(0o755)
    got = _start(script, env)  # no .venv in this copy, and no openssl
    assert got.returncode == 1 and "token" in got.stderr, got.stdout + got.stderr
    assert not (state / "token").exists()
