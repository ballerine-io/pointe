"""What a fresh Linux machine met after install.sh, with no key, no Claude Code and no Node.js.

Without procps (Debian's container images, some minimal servers) there is no pgrep and no ps: the daemon's scripts find
its child through /proc. `uv run` starts Python from a thread of its own, so the child is listed under that thread, not
the main one: a fresh Debian 12 said "voice-daemon: did not start" (and "pgrep: command not found" 117 times) about a
Pointe that was running, and voice-ours refused it. Those tests read /proc, so they run on Linux only.

    uv run pytest -q tests/test_fresh_linux.py
"""

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from ports import free_port

ROOT = Path(__file__).resolve().parents[1]
linux_proc = pytest.mark.skipif(not Path("/proc/self/task").is_dir(), reason="needs Linux's /proc")

# `uv run ... daemon.py` as uv does it: the Python child is started from a thread, not the main one.
UV = f"""#!{sys.executable}
import subprocess, sys, threading
if not any(a.endswith("daemon.py") for a in sys.argv):
    sys.exit(0)
SERVER = '''
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''
box = {{}}
t = threading.Thread(target=lambda: box.update(p=subprocess.Popen([sys.executable, "-c", SERVER, sys.argv[sys.argv.index("--port") + 1]])))
t.start(); t.join()
sys.exit(box["p"].wait())
"""
GONE = "#!/bin/sh\necho \"$0: command not found\" >&2\nexit 127\n"  # what the shell does for a tool that is not there


@pytest.fixture
def rig(tmp_path):
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("voice-daemon", "voice-listeners", "voice-ours", "pointe-installs"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    for name in ("uv-sync", "link-pointe", "voice-node"):
        (bin_ / name).write_text("#!/bin/sh\nexit 0\n")
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(UV)
    for tool in ("pgrep", "ps"):
        (fake / tool).write_text(GONE)
    for f in (*bin_.iterdir(), *fake.iterdir()):
        f.chmod(0o755)
    port, state = free_port(), tmp_path / "state"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "CLAUDE_VOICE_STATE": str(state),
           "CLAUDE_VOICE_DAEMON_PORT": str(port), "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"}
    env.pop("POINTE_LAUNCHD_LABEL", None)
    yield type("Rig", (), {"bin": bin_, "env": env, "port": port, "state": state})
    pids = []
    try:
        pid = int((state / "daemon.pid").read_text())
        pids = [pid, *(int(c) for t in Path(f"/proc/{pid}/task").iterdir() for c in (t / "children").read_text().split())]
    except (OSError, ValueError):
        pass
    subprocess.run([str(bin_ / "voice-daemon"), "stop"], env=env, capture_output=True, timeout=60)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

@linux_proc
def test_without_pgrep_a_daemon_whose_child_listens_is_ours_and_starts(rig):
    got = subprocess.run([str(rig.bin / "voice-daemon"), "ensure"], env=rig.env, capture_output=True, text=True, timeout=120)
    assert got.returncode == 0 and got.stdout.strip() == f"http://127.0.0.1:{rig.port}", got.stdout + got.stderr
    assert "command not found" not in got.stderr, got.stderr
    ours = subprocess.run([str(rig.bin / "voice-ours")], env=rig.env, capture_output=True, text=True, timeout=60)
    assert ours.returncode == 0, ours.stderr


@linux_proc
def test_without_pgrep_pointe_stop_ends_the_child_too(rig):
    assert subprocess.run([str(rig.bin / "voice-daemon"), "ensure"], env=rig.env, capture_output=True, timeout=120).returncode == 0
    stopped = subprocess.run([str(rig.bin / "voice-daemon"), "stop"], env=rig.env, capture_output=True, text=True, timeout=60)
    assert "command not found" not in stopped.stderr, stopped.stderr
    taken = subprocess.run([str(rig.bin / "voice-listeners"), "taken", str(rig.port)], capture_output=True, timeout=30)
    assert taken.returncode != 0, "nothing listens on the port after pointe stop"


@linux_proc
def test_without_ps_a_stop_from_the_running_daemon_still_ends_the_turn(tmp_path):
    """bin/voice-stop-hook keeps a stop only while its pid is pointe/daemon.py: without ps it reads /proc's cmdline."""
    import json
    import time

    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "ps").write_text(GONE)
    (fake / "ps").chmod(0o755)
    daemon = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)", "pointe/daemon.py"])
    try:
        (tmp_path / "state" / "stop").mkdir(parents=True)
        (tmp_path / "state" / "stop" / "c0ffee-1234").write_text(f"{time.time()} {daemon.pid}\n")
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_VOICE")},
               "PATH": f"{fake}:{os.environ['PATH']}", "CLAUDE_VOICE_STATE": str(tmp_path / "state")}
        got = subprocess.run([str(ROOT / "bin" / "voice-stop-hook")], capture_output=True, text=True, env=env, timeout=10,
                             input=json.dumps({"hook_event_name": "PostToolUse", "session_id": "c0ffee-1234"}))
        assert json.loads(got.stdout or "{}").get("continue") is False, got.stdout + got.stderr
    finally:
        daemon.kill()
        daemon.wait()


def _trimmed_path(tmp: Path, *tools: str) -> str:
    """A PATH with only these tools: a machine without Claude Code or Node.js, whatever this one has."""
    bindir = tmp / "path"
    bindir.mkdir(exist_ok=True)
    for tool in ("bash", "tr", "dirname", *tools):
        (bindir / tool).symlink_to(shutil.which(tool) or f"/nonexistent/{tool}")
    return str(bindir)


@pytest.mark.parametrize("has, missing", [((), "Claude Code is not installed"), (("claude",), "Node.js is missing")])
def test_pointe_start_without_claude_code_or_node_says_what_it_needs_and_how_to_start_pointe(tmp_path, has, missing):
    fake = tmp_path / "fake"
    fake.mkdir()
    for tool in has:
        (fake / tool).write_text("#!/bin/sh\nexit 0\n")
        (fake / tool).chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": f"{fake}:{_trimmed_path(tmp_path)}", "CLAUDE_VOICE_STATE": str(tmp_path / "state")}
    got = subprocess.run([str(ROOT / "bin" / "claude-voice")], env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 1 and got.stderr.startswith(f"pointe start: {missing}"), got.stderr
    assert "To start Pointe and open its page: pointe open" in got.stderr
    assert not (tmp_path / "state").exists(), "nothing started"


def test_pointe_uninstall_on_linux_names_this_computer_not_a_mac(monkeypatch, capsys):
    sys.path.insert(0, str(ROOT))
    from pointe import uninstall

    monkeypatch.setattr(uninstall, "plan", lambda: {"own": [], "keys": [], "shared": [], "by_hand": []})
    monkeypatch.setattr(uninstall, "plugin_left", lambda: False)
    monkeypatch.setattr(uninstall.sys, "platform", "linux")
    assert uninstall.main(["--dry-run"]) == 0
    said = capsys.readouterr().out
    assert said.startswith("Pointe added these to this computer:") and "Mac" not in said


@linux_proc
def test_pointe_setup_free_with_no_key_says_the_key_is_not_saved_yet(tmp_path):
    """bin/pointe runs setups.py with `python -I`, which puts no script folder on sys.path: its `import vendors` failed,
    so it could never tell a key was missing, and a fresh machine was told to restart instead of to save the key. Linux
    only: on a Mac the lookup would read the real Keychain. secret-tool here answers "no such item"."""
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "secret-tool").write_text("#!/bin/sh\nexit 1\n")
    (fake / "secret-tool").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and not k.startswith("CLAUDE_VOICE")}
    env.update(PATH=f"{fake}:{os.environ['PATH']}", CLAUDE_VOICE_STATE=str(tmp_path / "state"), HOME=str(tmp_path))
    got = subprocess.run([sys.executable, "-I", str(ROOT / "pointe" / "setups.py"), "free"], env=env, capture_output=True,
                         text=True, timeout=60)
    assert got.returncode == 0 and "Not saved yet: the Gemini key" in got.stdout, got.stdout + got.stderr
    assert "a Mac window" not in got.stdout and "hidden typing" in got.stdout
