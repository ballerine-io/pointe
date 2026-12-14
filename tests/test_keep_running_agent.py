"""The Mac app's launch agent (apps/macos/LaunchAgents), what it runs, and that the app, the plist and voice-daemon name
the same job (docs/design/mac-login-item.md)."""

import plistlib
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLIST = ROOT / "apps" / "macos" / "LaunchAgents" / "io.ballerine.pointe.daemon.plist"
SWIFT = (ROOT / "apps" / "PointeKit" / "Sources" / "PointeMacKit" / "KeepRunning.swift").read_text()
DAEMON = (ROOT / "bin" / "voice-daemon").read_text()
AGENT = plistlib.loads(PLIST.read_bytes())


def swift_let(name: str) -> str:
    return re.search(rf'static let {name} = "([^"]*)"', SWIFT).group(1)


def test_launchd_restarts_it_only_after_it_died_and_not_in_a_tight_loop():
    assert AGENT["KeepAlive"] == {"SuccessfulExit": False}  # 0 is a stop on purpose (voice-daemon serve)
    assert AGENT["RunAtLoad"] is True
    assert AGENT["ThrottleInterval"] >= 30
    assert AGENT["ProcessType"] == "Interactive"  # a call's audio: never Background's throttled CPU and I/O
    assert AGENT["LimitLoadToSessionType"] == "Aqua"  # the logged-in session, where the login Keychain is open
    assert not {"StandardOutPath", "StandardErrorPath", "EnvironmentVariables"} & AGENT.keys()  # no ~ in launchd: serve logs


def test_the_app_the_plist_and_voice_daemon_name_one_job():
    assert PLIST.name == f"{AGENT['Label']}.plist"
    assert swift_let("label") == AGENT["Label"]
    assert f"${{POINTE_LAUNCHD_LABEL:-{AGENT['Label']}}}" in DAEMON
    assert any(line.startswith(swift_let("capability")) for line in DAEMON.splitlines())  # PluginInstall.canServe


def test_the_project_copies_it_where_smappservice_looks():
    project = (ROOT / "apps" / "macos" / "PointeMac.xcodeproj" / "project.pbxproj").read_text()
    phase = project[project.index("isa = PBXCopyFilesBuildPhase;"):]
    phase = phase[:phase.index("};")]
    assert "dstPath = Contents/Library/LaunchAgents;" in phase and "dstSubfolderSpec = 1;" in phase  # 1: the bundle itself
    assert PLIST.name in phase


def _launch(tmp_path, link: str | None) -> subprocess.CompletedProcess:
    """The plist's program, as launchd runs it for a person whose home is tmp_path."""
    if link is not None:
        (tmp_path / ".local" / "bin").mkdir(parents=True)
        target = tmp_path / ".local" / "bin" / "pointe"
        target.write_text(link)
        target.chmod(0o755)
    return subprocess.run(AGENT["ProgramArguments"], env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=10)


def test_it_runs_the_installed_pointes_serve(tmp_path):
    got = _launch(tmp_path, '#!/bin/bash\n# Written by Pointe (bin/link-pointe): runs an installed Pointe\'s own bin/pointe.\n'
                            'echo "ran $* path=$PATH"\nexit 7\n')
    assert got.returncode == 7 and got.stdout.startswith("ran serve ")  # exec: launchd sees serve's own exit
    assert f"path={tmp_path}/.local/bin:/opt/homebrew/bin:/usr/local/bin:" in got.stdout  # uv, as the app's own start has it


def test_with_nothing_installed_or_a_command_not_pointes_it_ends_with_0(tmp_path):
    assert _launch(tmp_path, None).returncode == 0  # launchd does not try again
    foreign = _launch(tmp_path, "#!/bin/bash\necho ran\nexit 3\n")
    assert foreign.returncode == 0 and "ran" not in foreign.stdout
