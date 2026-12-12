"""install.sh's update is recoverable: a new version counts as installed only once it is set up and, where Pointe ran,
the restarted Pointe answers from it. A failed setup, a failed restart, or a restart that leaves another version
answering puts the old version back (folder, command, running Pointe) and ends with an error, never "updated". A run
stopped half way is set up again by the next one. A version is a release number, never a path.

The releases here are small synthetic ones: this tree's install.sh, bin/pointe-installs, bin/link-pointe and
bin/pointe-python, and fakes for uv, the daemon and `pointe restart` whose behaviour a file in the state folder picks.
Nothing reaches the network, a keychain or a real daemon (tests/test_install.py runs the real release in CI)."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.sh"
REAL = ("install.sh", "bin/pointe-installs", "bin/link-pointe", "bin/pointe-python")
REAL_AS = {"bin/pointe.real": "bin/pointe"}  # `pointe update` itself

FAKES = {
    # uv and the Python packages: a file in the state folder makes one version's sync fail, or stop the whole run
    "bin/install-uv": '#!/bin/sh\nexec "$(dirname "$0")/link-pointe"\n',
    "bin/uv-sync": """#!/bin/sh
case "$(cat "$CLAUDE_VOICE_STATE/sync-$V" 2>/dev/null)" in
  fail) echo "error: synthetic network failure" >&2; exit 1 ;;
  kill) kill -9 "$(ps -o ppid= -p "$PPID" | tr -d ' ')" "$PPID"; exit 1 ;;  # the update itself is stopped
  term) kill -TERM "$(ps -o ppid= -p "$PPID" | tr -d ' ')"; exit 1 ;;  # Ctrl-C, a closed terminal
esac
exit 0
""",
    "bin/voice-daemon": """#!/bin/sh
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"; S="$CLAUDE_VOICE_STATE"
running() { [ -f "$S/daemon.pid" ] && kill -0 "$(cat "$S/daemon.pid")" 2>/dev/null; }
case "$1" in
  status) running && echo "running (pid $(cat "$S/daemon.pid"))" || echo stopped ;;
  stop) running && kill "$(cat "$S/daemon.pid")"; rm -f "$S/daemon.pid" "$S/daemon.root"; echo stopped ;;
  ensure) running && exit 0
          if [ "$("$ROOT/bin/pointe-installs" kind)" != clone ]; then  # the newest installed copy starts, as the real one
            N="$("$ROOT/bin/pointe-installs" newest || true)"; [ -n "$N" ] && [ "$N" != "$ROOT" ] && exec "$N/bin/voice-daemon" ensure
          fi
          [ "$(cat "$S/start-$V" 2>/dev/null)" = fail ] && { echo "voice-daemon: did not start" >&2; exit 1; }
          nohup sleep 600 >/dev/null 2>&1 </dev/null &
          echo $! >"$S/daemon.pid"; echo $! >>"$S/pids"; echo "$ROOT" >"$S/daemon.root" ;;
esac
""",
    # `pointe restart` as bin/pointe's: exit 3 for a live call, 1 for a preflight that keeps the old one running, else
    # stop and start (which can fail, leaving nothing running)
    "bin/pointe": """#!/bin/sh
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"; S="$CLAUDE_VOICE_STATE"
case "$1" in
  version) echo "Pointe $V" ;;
  update) exec "$ROOT/bin/pointe.real" "$@" ;;
  restart) head -1 "$ROOT/.pointe-install" >"$S/marker-at-restart"; readlink "$HOME/.pointe/.claude-marketplace" >"$S/market-at-restart"
           case "$(cat "$S/restart-$V" 2>/dev/null)" in
             call) echo "A call is live" >&2; exit 3 ;;
             refused) echo "Not restarted: Pointe keeps running as it was." >&2; exit 1 ;;
           esac
           "$ROOT/bin/voice-daemon" stop >/dev/null; "$ROOT/bin/voice-daemon" ensure || exit
           [ "$(cat "$S/restart-$V" 2>/dev/null)" = kill ] && kill -9 "$PPID"  # the update stopped after its restart
           exit 0 ;;
esac
""",
    # the running Pointe's own answer: its folder's version, or what the state folder says it answers
    "bin/voice-ask": """#!/bin/sh
S="$CLAUDE_VOICE_STATE"
[ -f "$S/daemon.pid" ] && kill -0 "$(cat "$S/daemon.pid")" 2>/dev/null || exit 22
[ "$(cat "$S/answers" 2>/dev/null)" = none ] && { echo '{"node": true}'; exit 0; }
v="$(cat "$S/answers" 2>/dev/null || sed -n 's/.*"version": *"\\([^"]*\\)".*/\\1/p' "$(cat "$S/daemon.root")/.claude-plugin/plugin.json")"
printf '{"connected": false, "version": "%s"}\\n' "$v"
""",
}


def release(out: Path, version: str) -> tuple[Path, str]:
    top = out / f"src-{version}" / f"pointe-{version}"
    (top / "bin").mkdir(parents=True)
    (top / ".claude-plugin").mkdir()
    (top / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "pointe", "version": version}))
    for name in REAL:
        shutil.copy(ROOT / name, top / name)
    for name, real in REAL_AS.items():
        shutil.copy(ROOT / real, top / name)
    for name, body in FAKES.items():
        (top / name).write_text(body.replace("#!/bin/sh\n", f"#!/bin/sh\nV={version}\n", 1))
        (top / name).chmod(0o755)
    archive = out / f"pointe-{version}.tar.gz"
    with tarfile.open(archive, "w:gz") as t:
        t.add(top, arcname=top.name)
    return archive, hashlib.sha256(archive.read_bytes()).hexdigest()


@pytest.fixture
def box(tmp_path):
    home, fake, state = tmp_path / "home", tmp_path / "fakebin", tmp_path / "state"
    for d in (home, fake, state):
        d.mkdir()
    (fake / "security").write_text("#!/bin/sh\nexit 44\n")  # never a real keychain
    (fake / "security").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{fake}:/usr/bin:/bin:/usr/sbin:/sbin", "CLAUDE_VOICE_STATE": str(state),
           "LANG": "C.UTF-8"}
    rel = {v: release(tmp_path, v) for v in ("9.9.1", "9.9.2", "9.9.3")}

    def run(*args):
        return subprocess.run([str(a) for a in args], env=env, capture_output=True, text=True, timeout=120)

    def install(version, *extra):
        archive, sha = rel[version]
        return run("bash", INSTALL, "--yes", "--version", version, "--url", archive.as_uri(), "--sha256", sha, *extra)

    b = type("Box", (), {"home": home, "state": state, "fake": fake, "pointe_home": home / ".pointe", "run": staticmethod(run),
                         "install": staticmethod(install), "link": home / ".local" / "bin" / "pointe", "rel": rel})
    yield b
    for pid in (state / "pids").read_text().split() if (state / "pids").exists() else []:
        try:
            os.kill(int(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass


def folders(b) -> list[str]:
    return sorted(p.name for p in b.pointe_home.iterdir() if not p.name.startswith("."))


def runs_from(b) -> str:
    pid = (b.state / "daemon.pid").read_text().strip()
    os.kill(int(pid), 0)  # alive
    return Path((b.state / "daemon.root").read_text().strip()).name


def command_runs(b) -> str:
    return b.run(b.link, "version").stdout.strip()


def running_on_9_9_1(b):
    got = b.install("9.9.1")
    assert got.returncode == 0, got.stdout + got.stderr
    assert b.run(b.pointe_home / "9.9.1" / "bin" / "voice-daemon", "ensure").returncode == 0
    assert runs_from(b) == "9.9.1"
    return (b.state / "daemon.pid").read_text()


def update(b):
    return b.install("9.9.2", "--update")


def put_back(b, got):
    out = got.stdout + got.stderr
    assert got.returncode == 1, out
    assert "updated" not in got.stdout, out
    assert "so the update was undone: Pointe 9.9.1 is installed, and Pointe 9.9.1 runs." in got.stderr, out
    assert folders(b) == ["9.9.1"] and not (b.pointe_home / ".venvs" / "9.9.2").exists()
    assert command_runs(b) == "Pointe 9.9.1"
    assert runs_from(b) == "9.9.1"
    assert (b.pointe_home / ".claude-marketplace").resolve().name == "9.9.1"
    assert (b.pointe_home / "9.9.1" / ".pointe-install").read_text().startswith("standalone 9.9.1 ")


def test_an_update_that_restarts_and_answers_as_the_new_version_is_updated(box):
    running_on_9_9_1(box)
    got = update(box)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "ok       Pointe restarted on 9.9.2" in got.stdout and "Pointe is updated to 9.9.2." in got.stdout
    assert folders(box) == ["9.9.2"] and runs_from(box) == "9.9.2" and command_runs(box) == "Pointe 9.9.2"
    assert (box.pointe_home / "9.9.2" / ".pointe-install").read_text().startswith("standalone 9.9.2 sha256 ")
    assert (box.pointe_home / ".claude-marketplace").resolve().name == "9.9.2"


def test_a_restart_that_leaves_nothing_running_puts_the_old_version_back_and_starts_it(box):
    running_on_9_9_1(box)
    (box.state / "start-9.9.2").write_text("fail")
    got = update(box)
    put_back(box, got)
    assert "did not start" in got.stderr
    started = int((box.state / "daemon.pid").read_text())  # by the undo: it still stops on TERM
    os.kill(started, signal.SIGTERM)
    for _ in range(50):
        if subprocess.run(["kill", "-0", str(started)], capture_output=True).returncode:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the Pointe the undo started ignores SIGTERM")
    box.run(box.pointe_home / "9.9.1" / "bin" / "voice-daemon", "ensure")

    (box.state / "start-9.9.2").unlink()  # the next update is not told it is up to date: it updates
    again = update(box)
    assert again.returncode == 0 and "Pointe is updated to 9.9.2." in again.stdout, again.stdout + again.stderr
    assert runs_from(box) == "9.9.2"


def test_a_restart_refused_before_it_stops_anything_keeps_the_old_one_running(box):
    pid = running_on_9_9_1(box)
    (box.state / "restart-9.9.2").write_text("refused")
    got = update(box)
    put_back(box, got)
    assert "Not restarted: Pointe keeps running as it was." in got.stderr
    assert (box.state / "daemon.pid").read_text() == pid


def test_a_restart_after_which_another_version_answers_is_undone(box):
    running_on_9_9_1(box)
    (box.state / "answers").write_text("9.9.0")
    got = update(box)
    (box.state / "answers").unlink()
    put_back(box, got)
    assert "did not answer from its own folder after the restart" in got.stderr


def test_a_setup_that_fails_puts_the_old_version_back_and_the_next_update_sets_it_up(box):
    pid = running_on_9_9_1(box)
    (box.state / "sync-9.9.2").write_text("fail")
    got = update(box)
    put_back(box, got)
    assert "synthetic network failure" in got.stderr and "could not be set up" in got.stderr
    assert (box.state / "daemon.pid").read_text() == pid

    (box.state / "sync-9.9.2").unlink()
    again = update(box)
    assert again.returncode == 0 and "Pointe is updated to 9.9.2." in again.stdout, again.stdout + again.stderr


def test_an_update_stopped_half_way_is_not_an_installed_version(box):
    running_on_9_9_1(box)
    (box.state / "sync-9.9.2").write_text("kill")
    stopped = update(box)
    assert stopped.returncode != 0 and "updated" not in stopped.stdout
    (box.state / "sync-9.9.2").unlink()

    again = update(box)
    assert "up to date" not in again.stdout, again.stdout
    assert again.returncode == 0 and "Pointe is updated to 9.9.2." in again.stdout, again.stdout + again.stderr
    assert folders(box) == ["9.9.2"] and runs_from(box) == "9.9.2"
    assert (box.pointe_home / "9.9.2" / ".pointe-install").read_text().startswith("standalone 9.9.2 ")


def test_a_first_install_that_fails_to_set_up_leaves_no_folder_and_no_command(box):
    (box.state / "sync-9.9.1").write_text("fail")
    got = box.install("9.9.1")
    assert got.returncode == 1 and "so it was not installed: run this again to retry." in got.stderr, got.stdout + got.stderr
    assert folders(box) == [] and not box.link.exists()
    (box.state / "sync-9.9.1").unlink()
    assert box.install("9.9.1").returncode == 0 and command_runs(box) == "Pointe 9.9.1"


def test_an_update_during_a_call_installs_and_says_the_old_one_runs_on_never_updated(box):
    running_on_9_9_1(box)
    (box.state / "restart-9.9.2").write_text("call")
    got = update(box)
    assert got.returncode == 3, got.stdout + got.stderr
    assert "updated" not in got.stdout
    assert "Pointe 9.9.2 is installed, and Pointe 9.9.1 runs until the call is over. Then: pointe restart" in got.stdout
    assert folders(box) == ["9.9.1", "9.9.2"] and runs_from(box) == "9.9.1"


@pytest.mark.parametrize("version", ["../x", "9.9", "9.9.2/../..", "9.9.2 ", "v", "9.9.2-rc1", "1.2.3\n"])
def test_a_version_that_is_not_a_release_number_is_refused_before_anything_is_fetched(box, version):
    (box.fake / "curl").write_text(f'#!/bin/sh\necho called >"{box.state}/curl"\nexit 1\n')
    (box.fake / "curl").chmod(0o755)
    got = box.run("bash", INSTALL, "--yes", "--version", version)
    assert got.returncode == 1 and "--version takes a release number such as 0.13.0" in got.stderr, got.stderr
    assert not (box.state / "curl").exists() and not box.pointe_home.exists()


def test_a_newest_release_that_is_not_a_release_number_is_refused(box):
    running_on_9_9_1(box)
    (box.fake / "curl").write_text(
        f'#!/bin/sh\ncase "$*" in *releases/latest*) '
        f'echo "https://github.com/ballerine-io/pointe/releases/tag/v99.0.0/../../x"; exit 0 ;; esac\n'
        f'echo called >"{box.state}/curl"; exit 1\n')
    (box.fake / "curl").chmod(0o755)
    got = box.run("bash", INSTALL, "--yes", "--update")
    assert got.returncode == 1 and "github.com did not name a release" in got.stderr, got.stdout + got.stderr
    assert not (box.state / "curl").exists() and folders(box) == ["9.9.1"]


def test_the_new_version_is_still_unfinished_while_its_restart_runs(box):
    running_on_9_9_1(box)
    assert update(box).returncode == 0
    assert (box.state / "marker-at-restart").read_text().startswith("staged 9.9.2 ")
    assert (box.state / "market-at-restart").read_text().strip() == "9.9.1"


def test_an_install_the_mac_app_runs_over_a_running_older_one_is_undone_the_same_way(box):
    running_on_9_9_1(box)
    (box.state / "start-9.9.2").write_text("fail")
    put_back(box, box.install("9.9.2"))


def test_an_update_stopped_by_a_signal_puts_the_old_version_back(box):
    pid = running_on_9_9_1(box)
    (box.state / "sync-9.9.2").write_text("term")
    got = update(box)
    put_back(box, got)
    assert "was stopped before it finished" in got.stderr
    assert (box.state / "daemon.pid").read_text() == pid


def test_an_update_stopped_after_its_restart_is_checked_by_the_next_one(box):
    running_on_9_9_1(box)
    (box.state / "restart-9.9.2").write_text("kill")
    assert update(box).returncode != 0
    assert runs_from(box) == "9.9.2"  # running, and never checked
    assert (box.pointe_home / "9.9.2" / ".pointe-install").read_text().startswith("staged ")
    assert box.run(box.pointe_home / "9.9.1" / "bin" / "pointe-installs", "list").stdout.split("\t")[:2] == ["standalone", "9.9.1"]

    (box.state / "restart-9.9.2").unlink()
    (box.state / "start-9.9.2").write_text("fail")  # its next start fails: the folder it ran from goes, 9.9.1 runs
    put_back(box, update(box))
    (box.state / "start-9.9.2").unlink()
    (box.state / "restart-9.9.2").write_text("kill")
    update(box)
    (box.state / "restart-9.9.2").unlink()
    got = update(box)
    assert got.returncode == 0 and "Pointe is updated to 9.9.2." in got.stdout, got.stdout + got.stderr
    assert folders(box) == ["9.9.2"] and runs_from(box) == "9.9.2"


def test_a_newer_unfinished_folder_never_takes_over_the_start(box):
    running_on_9_9_1(box)
    (box.state / "sync-9.9.3").write_text("kill")
    box.install("9.9.3", "--update")  # left unfinished
    assert "9.9.3" in folders(box)
    got = update(box)
    assert got.returncode == 0 and "Pointe is updated to 9.9.2." in got.stdout, got.stdout + got.stderr
    assert runs_from(box) == "9.9.2" and folders(box) == ["9.9.2"]


def test_a_hub_whose_restarted_pointe_names_no_version_is_undone(box):
    running_on_9_9_1(box)
    (box.state / "answers").write_text("none")
    got = update(box)
    (box.state / "answers").unlink()
    put_back(box, got)


@pytest.fixture
def linux(box):
    (box.fake / "uname").write_text('#!/bin/sh\n[ "$1" = -s ] && { echo Linux; exit 0; }\nexec /usr/bin/uname "$@"\n')
    (box.fake / "uname").chmod(0o755)
    return box


def test_a_node_whose_status_names_no_version_is_updated(linux):
    linux.install("9.9.1", "--node")
    assert linux.run(linux.pointe_home / "9.9.1" / "bin" / "voice-daemon", "ensure").returncode == 0
    (linux.state / "answers").write_text("none")
    got = update(linux)
    assert got.returncode == 0 and "Pointe is updated to 9.9.2." in got.stdout, got.stdout + got.stderr


def test_a_failed_switch_to_a_node_gives_the_hub_its_role_back(linux):
    running_on_9_9_1(linux)
    assert not (linux.state / "role").exists()
    (linux.state / "start-9.9.2").write_text("fail")
    got = linux.install("9.9.2", "--node")
    put_back(linux, got)
    assert not (linux.state / "role").exists()


def test_a_version_may_start_with_v(box):
    archive, sha = box.rel["9.9.1"]
    got = box.run("bash", INSTALL, "--yes", "--version", "v9.9.1", "--url", archive.as_uri(), "--sha256", sha)
    assert got.returncode == 0 and command_runs(box) == "Pointe 9.9.1", got.stdout + got.stderr


def test_pointe_update_from_a_copy_left_unfinished_sets_it_up_never_calls_it_up_to_date(box):
    running_on_9_9_1(box)
    (box.state / "sync-9.9.2").write_text("kill")
    update(box)
    (box.state / "sync-9.9.2").unlink()
    assert command_runs(box) == "Pointe 9.9.2"  # the command was moved to it before it was cut off
    box.run(box.pointe_home / "9.9.1" / "bin" / "voice-daemon", "stop")  # no call to ask about: no daemon
    # 9.9.1 as a release from before unfinished folders: its install.sh counts any marker as installed
    (box.pointe_home / "9.9.1" / "install.sh").write_text('#!/bin/sh\necho "Pointe 9.9.2 is up to date: 9.9.2 is not newer."\n')
    archive, sha = box.rel["9.9.2"]
    got = box.run(box.link, "update", "--yes", "--version", "9.9.2", "--url", archive.as_uri(), "--sha256", sha)
    assert "up to date" not in got.stdout and got.returncode == 0, got.stdout + got.stderr
    assert "Pointe is updated to 9.9.2." in got.stdout and folders(box) == ["9.9.2"]


def test_undoing_a_version_an_earlier_run_finished_during_a_call_moves_the_marketplace_back(box):
    running_on_9_9_1(box)
    (box.state / "restart-9.9.2").write_text("call")
    assert box.install("9.9.2").returncode == 0  # installed; 9.9.1 runs on
    assert (box.pointe_home / ".claude-marketplace").resolve().name == "9.9.2"
    (box.state / "restart-9.9.2").unlink()
    (box.state / "start-9.9.2").write_text("fail")
    put_back(box, box.install("9.9.2"))
