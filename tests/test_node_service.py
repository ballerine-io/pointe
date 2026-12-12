"""`pointe node service` (pointe/node_service.py): the unit or launch agent it writes, what it asks systemd or launchd,
what it says when there is no service manager, that `pointe node leave` takes it out, and that `pointe uninstall`
lists it and removes it for real. systemctl and launchctl are stand-ins here: no test touches this machine's own."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]
from pointe import footprint  # noqa: E402
from pointe import node_service  # noqa: E402


class Manager:
    """systemctl or launchctl, recorded: each command answers `ok` unless named in `fails`."""

    def __init__(self, fails=(), lingers=False):
        self.calls, self.fails, self.lingers = [], set(fails), lingers

    def __call__(self, args, **_kw):
        self.calls.append(args)
        bad = any(" ".join(args).startswith(f) for f in self.fails) or (args[0] == "sh" and not self.lingers)
        return subprocess.CompletedProcess(args, 1 if bad else 0, "", "")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("POINTE_LINK_DIR", str(tmp_path / ".local" / "bin"))
    monkeypatch.setenv("CLAUDE_VOICE_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("CLAUDE_VOICE_DAEMON_PORT", "7966")
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    (tmp_path / ".local" / "bin" / "pointe").write_text("#!/bin/sh\n")
    monkeypatch.setattr(node_service.shutil, "which", lambda name: f"/usr/bin/{name}")
    return tmp_path


def test_on_linux_a_user_unit_runs_the_node_through_the_pointe_command_and_restarts_it(home):
    systemd = Manager()
    said = node_service.install(run=systemd, platform="linux")
    unit = (home / ".config" / "systemd" / "user" / "pointe-node.service").read_text()
    assert f"ExecStart={home}/.local/bin/pointe node run" in unit and "Restart=on-failure" in unit, \
        "a failure is started again; a clean end (revoked, not paired) is not, so nothing loops"
    assert f'Environment="CLAUDE_VOICE_STATE={home}/state"' in unit and 'CLAUDE_VOICE_DAEMON_PORT=7966' in unit
    assert "WantedBy=default.target" in unit
    assert ["systemctl", "--user", "daemon-reload"] in systemd.calls
    assert ["systemctl", "--user", "enable", "--now", "pointe-node.service"] in systemd.calls
    assert "again after a crash" in said and "enable-linger" in said, "without lingering it says how to start at boot"
    assert "enable-linger" not in node_service.install(run=Manager(lingers=True), platform="linux")


def test_on_linux_a_node_ended_by_a_plain_kill_starts_again(home):
    """systemd counts SIGTERM as a clean end, so under on-failure alone `kill <pid>` left the machine off the voice until
    the next login. `systemctl stop` (pointe stop, node leave, a logout) still stops it."""
    node_service.install(run=Manager(), platform="linux")
    service = node_service.unit_path().read_text().split("[Service]")[1].split("[Install]")[0]
    assert "RestartForceExitStatus=SIGTERM" in service.splitlines()


def test_with_no_systemd_user_session_it_says_so_and_writes_nothing(home):
    with pytest.raises(RuntimeError, match="no systemd user session"):
        node_service.install(run=Manager(fails={"systemctl --user show-environment"}), platform="linux")
    assert not (home / ".config" / "systemd").exists()


def test_on_a_mac_a_launch_agent_keeps_the_node_alive(home, monkeypatch):
    launchd = Manager()
    said = node_service.install(run=launchd, platform="darwin")
    agent = plistlib.loads((home / "Library" / "LaunchAgents" / "io.ballerine.pointe.node.plist").read_bytes())
    assert agent["ProgramArguments"] == [f"{home}/.local/bin/pointe", "node", "run"]
    assert agent["KeepAlive"] == {"SuccessfulExit": False} and agent["RunAtLoad"] is True
    assert agent["EnvironmentVariables"]["CLAUDE_VOICE_STATE"] == f"{home}/state"
    assert ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(node_service.agent_path())] in launchd.calls
    assert "launch agent" in said
    with pytest.raises(RuntimeError, match="launchd did not load"):
        node_service.install(run=Manager(fails={"launchctl bootstrap"}), platform="darwin")


def test_remove_stops_it_and_takes_the_file_out(home):
    node_service.install(run=Manager(), platform="linux")
    systemd = Manager()
    node_service.remove(run=systemd, platform="linux")
    assert ["systemctl", "--user", "disable", "--now", "pointe-node.service"] in systemd.calls
    assert not node_service.unit_path().exists()
    assert "No node service" in node_service.status(run=Manager(), platform="linux")


def test_leaving_the_hub_takes_the_service_out_so_it_does_not_start_an_unpaired_node(home, monkeypatch):
    from pointe import node_cli

    (home / "state").mkdir()
    (home / "state" / "node.json").write_text('{"id": "n1", "name": "devbox", "hub": {"id": "1111111111111111", '
                                               '"name": "studio", "host": "127.0.0.1", "port": 7443, "fp": "ab"}}')
    node_service.install(run=Manager(), platform="linux")
    removed = []
    monkeypatch.setattr(node_service, "remove", lambda: removed.append(True) or "removed")
    monkeypatch.setattr(node_cli, "_local", lambda *a, **k: None)
    node_cli.leave(state=home / "state", port=7966)
    assert removed == [True]


def test_uninstall_lists_the_service_and_removes_it_for_real(home, tmp_path):
    node_service.install(run=Manager(), platform="linux")
    node_service._write(node_service.agent_path(), node_service.agent_plist())
    items = footprint.node_service_items()
    assert [i.what.split(" (")[0] for i in items] == [str(node_service.unit_path()), str(node_service.agent_path())]
    fake = tmp_path / "fakebin"  # systemctl and launchctl that do nothing: never this machine's
    fake.mkdir()
    for tool in ("systemctl", "launchctl"):
        (fake / tool).write_text("#!/bin/sh\nexit 0\n")
        (fake / tool).chmod(0o755)
    for item in items:
        got = subprocess.run(item.command, capture_output=True, text=True, env={**os.environ, "PATH": f"{fake}:/usr/bin:/bin"})
        assert got.returncode == 0, got.stderr
    assert not node_service.unit_path().exists() and not node_service.agent_path().exists()
    assert footprint.node_service_items() == []


def test_run_ends_cleanly_on_what_a_restart_cannot_fix_and_ensure_says_it_failed(tmp_path):
    """Not paired: `voice-node run` (the service) exits 0, so systemd's on-failure and launchd's SuccessfulExit leave it
    stopped; `ensure` still exits 1."""
    root = Path(__file__).resolve().parents[1]
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(tmp_path / "state"),
           "CLAUDE_VOICE_DAEMON_PORT": "7966"}
    run = subprocess.run([str(root / "bin" / "voice-node"), "run"], env=env, capture_output=True, text=True, timeout=30)
    ensure = subprocess.run([str(root / "bin" / "voice-node"), "ensure"], env=env, capture_output=True, text=True, timeout=30)
    assert run.returncode == 0 and "not paired" in run.stderr
    assert ensure.returncode == 1 and "not paired" in ensure.stderr


def test_with_the_service_installed_stop_goes_through_systemd(tmp_path):
    """A stop, a restart or an update must not leave a node outside the service: stop asks systemd, not only kill."""
    root = Path(__file__).resolve().parents[1]
    fake = tmp_path / "bin"
    fake.mkdir()
    calls = tmp_path / "calls"
    (fake / "systemctl").write_text(f'#!/bin/sh\necho "$*" >> "{calls}"\nexit 0\n')
    (fake / "systemctl").chmod(0o755)
    unit = tmp_path / ".config" / "systemd" / "user" / "pointe-node.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\n")
    env = {"HOME": str(tmp_path), "PATH": f"{fake}:/usr/bin:/bin", "CLAUDE_VOICE_STATE": str(tmp_path / "state"),
           "CLAUDE_VOICE_DAEMON_PORT": "7966"}
    got = subprocess.run([str(root / "bin" / "voice-node"), "stop"], env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 0 and "--user stop pointe-node.service" in calls.read_text()
