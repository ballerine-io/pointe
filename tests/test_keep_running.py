"""`voice-daemon serve` is what launchd runs for the Mac app's "Keep Pointe running" (docs/design/mac-login-item.md).

launchd restarts it only on a non-zero exit (KeepAlive SuccessfulExit false), so serve must say which end was which:
`pointe stop` (and launchd's own stop) is 0, a daemon that died is not. While the job is loaded, `voice-daemon ensure`
starts the daemon through launchd, so there is never a second daemon beside launchd's.
"""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from ports import free_port

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("lsof") or sys.platform == "win32", reason="needs lsof")

SERVER = """
import http.server, sys, time
time.sleep(0.5)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""

# launchd, as far as voice-daemon asks it: `print` answers while the job is loaded, `kickstart` runs the job's program.
LAUNCHCTL = """#!/bin/bash
echo "launchctl $*" >> "$CALLS"
case "$1" in
  print) [ -f "$JOBDIR/loaded" ] || exit 113
         if [ -f "$JOBDIR/pid" ] && kill -0 "$(cat "$JOBDIR/pid")" 2>/dev/null; then echo "state = running"; else echo "state = not running"; fi ;;
  kickstart) [ -f "$JOBDIR/broken" ] && exit 0
             nohup "$JOBPROGRAM" serve >/dev/null 2>&1 </dev/null & echo $! > "$JOBDIR/pid" ;;
esac
exit 0
"""

# systemd's user manager, as far as voice-daemon asks it (pointe service install's unit, POINTE_SYSTEMD_UNIT): is-enabled
# while the unit is enabled; start runs the unit's program once, as systemd does for an active unit.
SYSTEMCTL = """#!/bin/bash
echo "systemctl $*" >> "$CALLS"
[ "$1" = --user ] || exit 9
alive() { [ -f "$JOBDIR/pid" ] && kill -0 "$(cat "$JOBDIR/pid")" 2>/dev/null; }
case "$2" in
  is-enabled) [ -f "$JOBDIR/enabled" ] ;;
  is-active) alive ;;
  start) [ -f "$JOBDIR/broken" ] && exit 0
         alive || { nohup "$JOBPROGRAM" serve >/dev/null 2>&1 </dev/null & echo $! > "$JOBDIR/pid"; } ;;
  *) exit 2 ;;
esac
"""


@pytest.fixture
def rig(tmp_path):
    """bin/voice-daemon as shipped; a uv whose daemon.py is a tiny server and whose preflight answers $PREFLIGHT_RC; a
    launchctl that plays launchd for one job (POINTE_LAUNCHD_LABEL), not loaded until a test says so."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("voice-daemon", "voice-listeners", "pointe-installs"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    for name in ("uv-sync", "link-pointe", "voice-node"):
        (bin_ / name).write_text(f"#!/bin/bash\necho {name} >> \"$CALLS\"\nexit 0\n")
    (tmp_path / "server.py").write_text(SERVER)
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(
        '#!/bin/bash\nfor a in "$@"; do case "$a" in\n'
        f'  *daemon.py) exec {sys.executable} {tmp_path / "server.py"} "$PORT_FOR_TEST" ;;\n'
        '  --preflight) echo "preflight skip=${CLAUDE_VOICE_SKIP_KEY_CHECK:-}" >> "$CALLS"; exit "${PREFLIGHT_RC:-0}" ;;\n'
        'esac; done\nexit 0\n')
    (fake / "launchctl").write_text(LAUNCHCTL)
    (fake / "systemctl").write_text(SYSTEMCTL)
    for f in (*bin_.iterdir(), fake / "uv", fake / "launchctl", fake / "systemctl"):
        f.chmod(0o755)
    port, state, jobdir = free_port(), tmp_path / "state", tmp_path / "job"
    jobdir.mkdir()
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_VOICE_DAEMON_PORT": str(port), "PORT_FOR_TEST": str(port), "CALLS": str(tmp_path / "calls"),
           "JOBDIR": str(jobdir), "JOBPROGRAM": str(bin_ / "voice-daemon"), "POINTE_LAUNCHD_LABEL": "test.pointe.daemon"}
    env.pop("CLAUDE_VOICE_SKIP_KEY_CHECK", None)
    started: list[subprocess.Popen] = []

    def serve() -> subprocess.Popen:
        p = subprocess.Popen([str(bin_ / "voice-daemon"), "serve"], env=env)
        started.append(p)
        return p

    yield type("Rig", (), {"script": bin_ / "voice-daemon", "env": env, "port": port, "state": state, "jobdir": jobdir,
                           "calls": tmp_path / "calls", "serve": staticmethod(serve)})
    for p in started:
        if p.poll() is None:
            p.kill()
    for pid in _listeners(port):
        os.kill(int(pid), signal.SIGKILL)
    if (jobdir / "pid").exists():
        try:
            os.kill(int((jobdir / "pid").read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def _listeners(port: int) -> list[str]:
    return subprocess.run(["lsof", "-nP", f"-tiTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()


def _until(check, timeout: float = 20.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return False


def _run(rig, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(rig.script), *args], env=rig.env, capture_output=True, text=True, timeout=120)


def _log(rig) -> str:
    return (rig.state / "keep-running.log").read_text()


def test_serve_runs_the_daemon_under_itself_and_pointe_stop_ends_it_with_0(rig):
    serve = rig.serve()
    assert _until(lambda: len(_listeners(rig.port)) == 1)
    pid = int((rig.state / "daemon.pid").read_text())
    ppid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout)
    assert ppid == serve.pid  # launchd's child is the daemon's parent: launchd sees the daemon end
    assert _run(rig, "status").stdout.startswith("running")
    _run(rig, "stop")
    assert serve.wait(timeout=20) == 0, _log(rig)
    assert not _listeners(rig.port) and not (rig.state / "stop.requested").exists()
    with open(rig.state / "start.flock", "a") as lock:  # nothing holds the start lock, the daemon least of all
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a_daemon_that_dies_ends_serve_non_zero_so_launchd_starts_it_again(rig):
    serve = rig.serve()
    assert _until(lambda: len(_listeners(rig.port)) == 1)
    os.kill(int((rig.state / "daemon.pid").read_text()), signal.SIGKILL)
    assert serve.wait(timeout=20) != 0
    assert "launchd starts it again" in _log(rig)


def test_launchds_own_stop_reaches_the_daemon_and_is_not_a_crash(rig):
    serve = rig.serve()
    assert _until(lambda: len(_listeners(rig.port)) == 1)
    serve.send_signal(signal.SIGTERM)  # logging out, or the switch turned off (SMAppService unregister)
    assert serve.wait(timeout=20) == 0, _log(rig)
    assert _until(lambda: not _listeners(rig.port))


@pytest.mark.slow
def test_serve_waits_for_a_daemon_started_elsewhere_and_takes_over_only_when_it_dies(rig):
    assert _run(rig, "ensure").returncode == 0
    first = _listeners(rig.port)
    serve = rig.serve()
    time.sleep(3)
    assert serve.poll() is None and _listeners(rig.port) == first  # no second daemon: it waits
    os.kill(int(first[0]), signal.SIGKILL)  # the terminal's daemon dies
    assert _until(lambda: _listeners(rig.port) not in ([], first)), _log(rig)
    assert len(_listeners(rig.port)) == 1
    _run(rig, "stop")
    assert serve.wait(timeout=20) == 0


@pytest.mark.slow
def test_pointe_stop_of_a_daemon_started_elsewhere_ends_serve_without_a_start(rig):
    assert _run(rig, "ensure").returncode == 0
    serve = rig.serve()
    time.sleep(1)
    _run(rig, "stop")
    assert serve.wait(timeout=20) == 0
    assert not _listeners(rig.port)
    assert "not starting it again" in _log(rig)


def test_serve_ends_with_0_when_a_retry_cannot_help_and_never_calls_a_vendor(rig):
    rig.env["PREFLIGHT_RC"] = "1"  # a refused key or a setting that cannot run (a missing key starts it: test_no_voice.py)
    serve = rig.serve()
    assert serve.wait(timeout=60) == 0
    assert not _listeners(rig.port)
    assert "preflight skip=1" in rig.calls.read_text()  # no live key check each time launchd tries
    assert "pointe restart" in _log(rig)


def test_serve_on_a_node_ends_with_0_and_starts_nothing(rig):
    rig.state.mkdir()
    (rig.state / "role").write_text("node\n")
    serve = rig.serve()
    assert serve.wait(timeout=20) == 0
    assert "voice-node" not in (rig.calls.read_text() if rig.calls.exists() else "")


def test_with_the_job_loaded_ensure_starts_it_through_launchd(rig):
    (rig.jobdir / "loaded").touch()
    got = _run(rig, "ensure")
    assert got.returncode == 0 and got.stdout.strip() == f"http://127.0.0.1:{rig.port}", got.stderr
    assert "launchctl kickstart gui/" in rig.calls.read_text()
    job = int((rig.jobdir / "pid").read_text())
    pid = int((rig.state / "daemon.pid").read_text())
    assert int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout) == job
    assert len(_listeners(rig.port)) == 1
    assert _run(rig, "ensure").returncode == 0 and rig.calls.read_text().count("kickstart") == 1  # running: no second start
    _run(rig, "stop")
    assert _until(lambda: subprocess.run(["kill", "-0", str(job)], capture_output=True).returncode != 0)


def test_with_the_job_loaded_but_failing_ensure_starts_it_itself(rig):
    (rig.jobdir / "loaded").touch()
    (rig.jobdir / "broken").touch()  # launchd's start ends at once
    got = _run(rig, "ensure")
    assert got.returncode == 0, got.stderr
    assert len(_listeners(rig.port)) == 1


def test_with_no_job_ensure_starts_it_as_before(rig):
    got = _run(rig, "ensure")
    assert got.returncode == 0
    assert "kickstart" not in rig.calls.read_text()


def test_a_folder_or_port_of_its_own_never_asks_launchd(rig):
    del rig.env["POINTE_LAUNCHD_LABEL"]  # the real job runs the default folder and port only
    (rig.jobdir / "loaded").touch()
    assert _run(rig, "ensure").returncode == 0
    assert "launchctl" not in rig.calls.read_text()


def _systemd(rig) -> None:
    """The rig's job as pointe service install's unit instead of the Mac app's launch agent."""
    del rig.env["POINTE_LAUNCHD_LABEL"]
    rig.env["POINTE_SYSTEMD_UNIT"] = "test-pointe.service"


def test_with_the_unit_enabled_ensure_starts_it_through_systemd(rig):
    _systemd(rig)
    (rig.jobdir / "enabled").touch()
    got = _run(rig, "ensure")
    assert got.returncode == 0 and got.stdout.strip() == f"http://127.0.0.1:{rig.port}", got.stderr
    assert "systemctl --user start test-pointe.service" in rig.calls.read_text()
    job = int((rig.jobdir / "pid").read_text())
    pid = int((rig.state / "daemon.pid").read_text())
    assert int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout) == job
    assert _run(rig, "ensure").returncode == 0 and rig.calls.read_text().count("--user start") == 1  # running: one start
    assert "launchctl" not in rig.calls.read_text()
    _run(rig, "stop")  # pointe stop: serve ends with 0, which Restart=on-failure leaves stopped
    assert _until(lambda: subprocess.run(["kill", "-0", str(job)], capture_output=True).returncode != 0)
    assert "stopped on purpose" in _log(rig)


def test_with_the_unit_enabled_but_failing_ensure_starts_it_itself(rig):
    _systemd(rig)
    (rig.jobdir / "enabled").touch()
    (rig.jobdir / "broken").touch()  # the unit's start ends at once (no key, say)
    got = _run(rig, "ensure")
    assert got.returncode == 0, got.stderr
    assert len(_listeners(rig.port)) == 1


def test_with_the_unit_not_enabled_ensure_starts_it_as_before(rig):
    _systemd(rig)
    assert _run(rig, "ensure").returncode == 0
    calls = rig.calls.read_text()
    assert "systemctl --user is-enabled --quiet test-pointe.service" in calls and "--user start" not in calls
