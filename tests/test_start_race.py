"""Two daemon starts at the same moment leave one daemon, the one the pidfile names, so status and stop see it. QA round
2: two /pointe:voice at once left an orphan holding the port, status said stopped, stop left it, and every later start
failed on the port (3 of 3)."""

import fcntl
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from ports import free_port as _free_port

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("lsof") or sys.platform == "win32", reason="needs lsof")

SERVER = """
import http.server, sys, time
time.sleep(1.0)  # a real daemon takes seconds to bind: the window two starts used to race in
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def _make(tmp_path: Path, uv_sync: str = "#!/bin/bash\nexit 0\n"):
    """bin/voice-daemon and bin/voice-listeners as shipped; a uv whose `run ... daemon.py --port N` is a tiny server and
    notes each such launch in hooks/launches. Real executables are reached through wrappers, never linked."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("voice-daemon", "voice-listeners", "pointe-installs"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    (bin_ / "link-pointe").write_text("#!/bin/bash\nexit 0\n")
    (bin_ / "uv-sync").write_text(uv_sync)
    (tmp_path / "server.py").write_text(SERVER)
    fake, hooks = tmp_path / "fake", tmp_path / "hooks"
    fake.mkdir()
    hooks.mkdir()
    (fake / "uv").write_text(f'#!/bin/bash\nfor a in "$@"; do case "$a" in *daemon.py) shift $#; echo $$ >>"$HOOKS/launches"; '
                             f'exec {sys.executable} {tmp_path / "server.py"} "$PORT_FOR_TEST" ;; esac; done\nexit 0\n')
    for tool in ("flock", "perl"):  # whichever takes the kernel lock: each call is a start reaching the lock
        if real := shutil.which(tool):
            (fake / tool).write_text(f'#!/bin/bash\necho $$ >>"$HOOKS/lockers"\nexec {real} "$@"\n')
    for f in (*bin_.iterdir(), *fake.iterdir()):
        f.chmod(0o755)
    port, state = _free_port(), tmp_path / "state"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_VOICE_DAEMON_PORT": str(port), "PORT_FOR_TEST": str(port), "HOOKS": str(hooks)}
    return bin_ / "voice-daemon", env, port, state, fake, hooks


def _kill_listeners(port: int) -> None:
    for pid in _listeners(port):
        os.kill(int(pid), signal.SIGKILL)


# A start's download waits until all three starts are in a download or at the lock: with no lock, all three are past
# the "is one running?" check before any of them launches, every run (it was 1 run in 3 that caught a missing lock).
ALL_THREE_SYNC = """#!/bin/bash
echo $$ >>"$HOOKS/syncs"
n() { [ -f "$HOOKS/$1" ] && wc -l <"$HOOKS/$1" | tr -d ' ' || echo 0; }
until [ "$(n syncs)" -ge 3 ] || [ "$(n lockers)" -ge 3 ]; do sleep 0.01; done
"""


def _lock_free(state: Path) -> bool:
    """Nothing holds the start lock: no start, and no daemon that inherited it."""
    with open(state / "start.flock", "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(f, fcntl.LOCK_UN)
        return True


@pytest.fixture
def plugin(tmp_path):
    script, env, port, state, _, hooks = _make(tmp_path, ALL_THREE_SYNC)
    yield script, env, port, state, hooks
    _kill_listeners(port)


def _listeners(port: int) -> list[str]:
    return subprocess.run(["lsof", "-nP", f"-tiTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()


def _said(starts, results, port: int, state: Path) -> str:
    """Everything a failure needs, whole: CI once saw all three starts fail in 1.7 s with a traceback in daemon.log,
    and pytest's cut of the assertion and the tmp folder gone left no way to tell which start launched what."""
    log, pid = state / "daemon.log", state / "daemon.pid"
    lines = [f"start {i}: rc {p.returncode}, pid {p.pid}\nstdout: {out}\nstderr: {err}" for i, (p, (out, err)) in enumerate(zip(starts, results))]
    lines += [f"daemon.pid: {pid.read_text().strip() if pid.exists() else '(none)'}", f"listening on {port}: {_listeners(port)}",
              f"daemon.log:\n{log.read_text() if log.exists() else '(none)'}"]
    return "\n".join(lines)


@pytest.mark.slow
def test_two_starts_at_once_leave_one_daemon_that_status_and_stop_see(plugin):
    script, env, port, state, hooks = plugin
    starts = [subprocess.Popen([str(script), "ensure"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
              for _ in range(3)]
    results = [p.communicate(timeout=120) for p in starts]
    said = _said(starts, results, port, state)
    assert _lines(hooks / "launches") == 1, said
    assert [p.returncode for p in starts] == [0, 0, 0], said
    assert _lock_free(state), "the daemon must not inherit the start lock"
    assert all(out.strip() == f"http://127.0.0.1:{port}" for out, _ in results), said
    assert _listeners(port) == [(state / "daemon.pid").read_text().strip()], said
    assert subprocess.run([str(script), "status"], env=env, capture_output=True, text=True).stdout.startswith("running")
    subprocess.run([str(script), "stop"], env=env, capture_output=True, text=True, timeout=60)
    assert not _listeners(port) and _lock_free(state)


def test_a_start_that_died_holding_the_lock_leaves_it_free(plugin):
    """A start killed while it held the lock (kill -9, a crash) holds nothing: the kernel drops its lock. The directory
    an older version locked with, left behind, stops nothing either."""
    script, env, port, state, _ = plugin
    (script.parent / "uv-sync").write_text("#!/bin/bash\nexit 0\n")  # one start here: nothing to wait for
    (state / "start.lock").mkdir(parents=True)
    (state / "start.lock" / "pid").write_text("999999")
    holder = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time; f = open(sys.argv[1], 'a'); "
                               "fcntl.flock(f, fcntl.LOCK_EX); print('held', flush=True); time.sleep(600)", str(state / "start.flock")],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "held" and not _lock_free(state)
    holder.kill()
    holder.wait()
    got = subprocess.run([str(script), "ensure"], env=env, capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    subprocess.run([str(script), "stop"], env=env, capture_output=True, text=True, timeout=60)


def _lines(path: Path) -> int:
    return len(path.read_text().split()) if path.exists() else 0


def _until(what, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.01)


# The first start's download waits for release-a, then fails; the second start in it waits for release-2; any later one
# goes on. Each says so in hooks/: a barrier the test opens, not a time it guesses.
ORDERED_SYNC = """#!/bin/bash
echo $$ >>"$HOOKS/syncs"
case "$(wc -l <"$HOOKS/syncs" | tr -d ' ')" in
  1) until [ -e "$HOOKS/release-a" ]; do sleep 0.01; done; exit 1 ;;
  2) : >"$HOOKS/sync2"; until [ -e "$HOOKS/release-2" ]; do sleep 0.01; done ;;
  *) : >"$HOOKS/sync3" ;;
esac
"""


@pytest.mark.slow
def test_a_start_that_ends_while_another_waits_leaves_the_lock_to_one_start_only(tmp_path):
    """A holds the start lock and its first-run download fails; B was waiting, C starts just after A ends. One daemon is
    started, and both B and C report it. A waiter that read A's pid just before A ended used to find A gone and delete
    the lock C had just taken: B and C each started a daemon, and one of them lost the port."""
    script, env, port, state, fake, hooks = _make(tmp_path, ORDERED_SYNC)
    # B's read of the lock's holder pauses until release-b: A ends and C takes the lock in between (the old mkdir lock).
    (fake / "cat").write_text('#!/bin/bash\ncase "$*" in *start.lock/pid*) if mkdir "$HOOKS/read-holder" 2>/dev/null; then\n'
                              '  out="$(/bin/cat "$@")"; until [ -e "$HOOKS/release-b" ]; do sleep 0.01; done; printf %s "$out"; exit 0; fi ;; esac\n'
                              'exec /bin/cat "$@"\n')
    (fake / "cat").chmod(0o755)
    start = lambda: subprocess.Popen([str(script), "ensure"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: E731
    gates = ("release-a", "release-b", "release-2")
    try:
        a = start()
        _until(lambda: _lines(hooks / "syncs") == 1)  # A holds the lock, downloading
        b = start()
        _until(lambda: (hooks / "read-holder").exists() or _lines(hooks / "lockers") >= 2)  # B waits for it
        (hooks / "release-a").touch()
        assert a.wait(timeout=30) == 1  # A's download failed: it ends, and its lock with it
        c = start()
        _until(lambda: (hooks / "sync2").exists())  # the next start holds the lock, downloading
        (hooks / "release-b").touch()
        if (hooks / "read-holder").exists():  # B read A's pid before A ended: let it act on that before C goes on
            _until(lambda: (hooks / "sync3").exists() or b.poll() is not None)
        (hooks / "release-2").touch()
        results = [p.communicate(timeout=60) for p in (b, c)]
        said = _said([b, c], results, port, state)
        assert _lines(hooks / "launches") == 1, said
        assert [p.returncode for p in (b, c)] == [0, 0], said
        assert _listeners(port) == [(state / "daemon.pid").read_text().strip()], said
    finally:
        for gate in gates:
            (hooks / gate).touch()
        subprocess.run([str(script), "stop"], env=env, capture_output=True, timeout=60)
        _kill_listeners(port)
