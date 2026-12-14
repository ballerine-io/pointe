"""`pointe page-key rotate`: a new page key, so every browser that holds the old one is signed out. The daemon reads
the key once, at its start: a running Pointe restarts on the new one, never over a live call. The Mac app reads the key
at each connect, so its proof follows the new key.

uv run pytest -q tests/test_page_key_rotate.py
"""

import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[0:0] = [str(ROOT)]
from pointe import local_proof  # noqa: E402
from pointe.guards import LOCAL_COOKIE, LocalAuth, page_host  # noqa: E402

OLD = "synthetic-old-page-key"
CALL = ('*"keys.py guard"*) echo "A call from the iPhone is live, on lantern: restarting Pointe now would end it, so '
        'Pointe keeps running as it is."; exit 3 ;; ')


def _bin(tmp_path, running: bool, guard: str = "") -> tuple[Path, Path, Path, dict]:
    """bin/pointe beside a fake voice-daemon that writes down each call and the key on disk at that moment, runs while
    its flag file is there, and fails a stop or a start when told (STOP_FAILS, ENSURE_FAILS); a uv whose guard says a
    call is live when told, and whose preflight fails with PREFLIGHT_FAILS; and a listener check that finds another
    program on the port with FOREIGN."""
    bin_ = tmp_path / "plugin" / "bin"
    bin_.mkdir(parents=True)
    for name in ("pointe", "uv-sync", "pointe-python"):
        shutil.copy(ROOT / "bin" / name, bin_ / name)
    state, calls, flag = tmp_path / "state", tmp_path / "calls", tmp_path / "running"
    state.mkdir()
    (state / "page_key").write_text(OLD)
    (state / "page_key").chmod(0o600)
    if running:
        flag.touch()
    (bin_ / "voice-daemon").write_text(f"""#!/bin/bash
echo "daemon $* key=$(cat {state}/page_key)" >> {calls}
case "$1" in
  status) if [ -e {flag} ]; then echo "running (pid 1)"; else echo stopped; fi ;;
  stop) [ -n "${{STOP_FAILS:-}}" ] || rm -f {flag}; echo stopped ;;
  ensure) [ -n "${{ENSURE_FAILS:-}}" ] && {{ echo "not started: fix the above, then pointe restart"; exit 1; }}; touch {flag} ;;
esac
exit 0
""")
    (bin_ / "voice-listeners").write_text('#!/bin/bash\n[ -n "${FOREIGN:-}" ]\n')
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "uv").write_text(f'#!/bin/bash\necho "uv $*" >> {calls}\ncase "$*" in {guard}'
                             '*"doctor.py --preflight --restart"*) [ -n "${PREFLIGHT_FAILS:-}" ] && '
                             '{ echo "The Gemini key was refused." >&2; exit 1; } ;; esac\nexit 0\n')
    for f in (*bin_.iterdir(), fake / "uv"):
        f.chmod(0o755)
    return bin_ / "pointe", state, calls, {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path),
                                           "CLAUDE_VOICE_STATE": str(state), "CLAUDE_VOICE_DAEMON_PORT": "7999"}


def _rotate(pointe: Path, env: dict, **extra) -> subprocess.CompletedProcess:
    return subprocess.run([str(pointe), "page-key", "rotate"], env={**env, **extra}, capture_output=True, text=True,
                          timeout=60, stdin=subprocess.DEVNULL)


SIGNED_OUT = "signed out"


def _daemon_calls(calls: Path) -> list[str]:
    return [line for line in calls.read_text().splitlines() if line.startswith("daemon ")] if calls.exists() else []


def test_with_pointe_stopped_a_rotate_writes_a_new_private_key_and_starts_nothing(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=False)
    got = _rotate(pointe, env)
    new = (state / "page_key").read_text().strip()
    assert got.returncode == 0, got
    assert new != OLD and len(new) >= 43 and new not in got.stdout + got.stderr
    assert stat.S_IMODE(os.stat(state / "page_key").st_mode) == 0o600
    assert not (state / "page_key.new").exists()
    assert all(not line.startswith(("daemon stop", "daemon ensure")) for line in _daemon_calls(calls))


def test_a_running_pointe_restarts_on_the_new_key(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = _rotate(pointe, env)
    new = (state / "page_key").read_text().strip()
    assert got.returncode == 0 and new != OLD and SIGNED_OUT in got.stdout, got
    restarts = [line for line in _daemon_calls(calls) if line.startswith(("daemon stop", "daemon ensure"))]
    assert restarts == [f"daemon stop key={new}", f"daemon ensure key={new}"], calls.read_text()  # never on the old key
    assert "keys.py guard" in calls.read_text()  # the live call was asked about first


def test_a_rotate_over_a_live_call_changes_nothing_and_says_to_rotate_after_it(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=True, guard=CALL)
    got = _rotate(pointe, env)
    assert got.returncode == 3, got
    assert "A call from the iPhone is live" in got.stderr and "pointe page-key rotate" in got.stderr
    assert (state / "page_key").read_text() == OLD
    assert all(not line.startswith(("daemon stop", "daemon ensure")) for line in _daemon_calls(calls))


@pytest.mark.parametrize("args", [[], ["now"], ["rotate", "extra"]])
def test_page_key_without_rotate_changes_nothing(tmp_path, args):
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = subprocess.run([str(pointe), "page-key", *args], env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 2 and "pointe page-key rotate" in got.stdout + got.stderr, got
    assert (state / "page_key").read_text() == OLD and not calls.exists()


def test_after_a_rotate_the_old_cookie_is_refused_and_the_mac_apps_proof_follows_the_new_key(tmp_path):
    """The daemon started on the new file is LocalAuth with the new key (daemon.py reads page_key at its start)."""
    pointe, state, _, env = _bin(tmp_path, running=False)
    assert _rotate(pointe, env).returncode == 0
    new = (state / "page_key").read_text().strip()
    app = FastAPI()
    app.get("/voice/status")(lambda: {"ok": True})
    app.add_middleware(LocalAuth, token="synthetic-token", page_key=new)

    def with_cookie(key):
        client = TestClient(app, base_url=f"http://{page_host(new)}:7860")
        client.cookies.set(LOCAL_COOKIE, key)
        return client.get("/voice/status").status_code

    def with_proof(key):
        ts, nonce = int(time.time()), os.urandom(16).hex()
        proof = local_proof.sign(key, "synthetic-token", ts, nonce, "GET", "/voice/status", "", b"")
        client = TestClient(app, base_url="http://localhost:7860")
        return client.get("/voice/status", headers={local_proof.HEADER: proof}).status_code

    assert (with_cookie(OLD), with_cookie(new)) == (403, 200)
    assert (with_proof(OLD), with_proof(new)) == (403, 200)


def test_a_running_pointe_says_signed_out_only_once_it_restarted_after_its_preflight(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = _rotate(pointe, env)
    assert got.returncode == 0 and SIGNED_OUT in got.stdout, got
    said = calls.read_text()
    assert said.index("doctor.py --preflight --restart") < said.index("daemon stop"), said


def test_a_preflight_that_fails_changes_nothing(tmp_path):
    """What pointe restart refuses: a Pointe that would not start again keeps running on its key."""
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = _rotate(pointe, env, PREFLIGHT_FAILS="1")
    assert got.returncode == 1 and SIGNED_OUT not in got.stdout + got.stderr, got
    assert "The Gemini key was refused." in got.stderr and "the old one stays" in got.stderr
    assert (state / "page_key").read_text() == OLD
    assert not [line for line in _daemon_calls(calls) if line.startswith(("daemon stop", "daemon ensure"))]


def test_a_pointe_that_did_not_stop_is_said_and_nothing_claims_success(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = _rotate(pointe, env, STOP_FAILS="1")
    assert got.returncode == 1 and SIGNED_OUT not in got.stdout + got.stderr, got
    assert "did not stop" in got.stderr and "pointe restart" in got.stderr
    assert not [line for line in _daemon_calls(calls) if line.startswith("daemon ensure")]


def test_a_pointe_that_did_not_start_again_is_said_and_nothing_claims_success(tmp_path):
    pointe, state, calls, env = _bin(tmp_path, running=True)
    got = _rotate(pointe, env, ENSURE_FAILS="1")
    assert got.returncode == 1 and SIGNED_OUT not in got.stdout + got.stderr, got
    assert "did not start again" in got.stderr and "pointe doctor" in got.stderr


def test_another_program_on_the_port_is_named_not_claimed_signed_out(tmp_path):
    """No Pointe from this state folder runs (a stale pid file), yet something listens on its port: perhaps a Pointe
    of another state folder, whose key this does not change."""
    pointe, state, calls, env = _bin(tmp_path, running=False)
    got = _rotate(pointe, env, FOREIGN="1")
    assert got.returncode == 0 and (state / "page_key").read_text() != OLD, got
    assert "port 7999" in got.stdout and "keeps its own key" in got.stdout and SIGNED_OUT not in got.stdout


def test_the_new_key_replaces_the_file_by_a_rename_never_a_write_into_it(tmp_path):
    """A write into page_key could leave half a key for a daemon starting at that moment; a rename swaps it whole. A
    second name for the old file (a hard link) keeps the old content only when the file was replaced, not written."""
    pointe, state, _, env = _bin(tmp_path, running=False)
    os.link(state / "page_key", tmp_path / "old-name")
    leftover = state / "page_key.new"
    leftover.write_text("half")
    leftover.chmod(0o644)
    assert _rotate(pointe, env).returncode == 0
    assert (tmp_path / "old-name").read_text() == OLD and (state / "page_key").read_text().strip() != OLD
    assert stat.S_IMODE(os.stat(state / "page_key").st_mode) == 0o600 and not leftover.exists()
