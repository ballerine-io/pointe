"""A key in a real login keyring on Linux (docs/linux.md, "Keys"), for CI's `linux-hub` job only: saved by Pointe's own
keys.save (secret-tool, the key on its standard input), then the installed hub starts with no key in its environment,
which has a voice only by reading that key back from the keyring (with no key anywhere it starts without one). The key is made up and never sent. Removed at the end.

    dbus-run-session -- bash -c 'printf <throwaway> | gnome-keyring-daemon --unlock && <hub python> -I keyring.py <tree>'

Never on a Mac, and never on a machine whose keyring is somebody's: it refuses outside CI on Linux.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

TREE = Path(sys.argv[1]).resolve()
ITEM = "pointe.gemini-api-key"
KEY = "synthetic-ci-keyring-key-0123456789"
PORT = os.environ.get("CLAUDE_VOICE_DAEMON_PORT", "7873")


def check(ok: bool, what: str, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + what + (f": {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        sys.exit(1)


def main() -> None:
    assert sys.platform == "linux" and os.environ.get("CI") == "true", "CI on Linux only: this writes to the login keyring"
    assert os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "run inside dbus-run-session, with gnome-keyring unlocked"
    sys.path[0:0] = [str(TREE)]
    from pointe import keys
    from pointe import vendors

    env = {k: v for k, v in os.environ.items() if k not in vendors.KEY_ENVS}
    os.environ.clear()
    os.environ.update(env)
    daemon = TREE / "bin" / "voice-daemon"
    ensure = lambda: subprocess.run([str(daemon), "ensure"], env={**env, "CLAUDE_VOICE_SKIP_KEY_CHECK": "1"},  # noqa: E731
                                    capture_output=True, text=True, timeout=600)
    check(vendors.from_secret_service(ITEM) is None, "the keyring starts with no Gemini key")
    before = ensure()
    subprocess.run([str(daemon), "stop"], env=env, capture_output=True, timeout=60)
    check(before.returncode == 0 and "Add a voice: pointe key gemini" in before.stderr,
          "with no key anywhere the hub starts without a voice (the control): Add a voice", (before.stdout + before.stderr)[-600:])
    check(keys.save(ITEM, KEY) is None, "keys.save puts a key in the login keyring and reads it back")
    check(vendors.from_secret_service(ITEM) == KEY, "secret-tool gives back the same key")

    started = ensure()
    try:
        log = Path.home() / ".claude-voice" / "daemon.log"
        check(started.returncode == 0, "the hub starts with no key in its environment",
              (started.stdout + started.stderr)[-1500:] + (log.read_text()[-1500:] if log.exists() else ""))
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/voice/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(1)
        else:
            check(False, "the hub answers /voice/health")
        setup = next((line for line in log.read_text().splitlines() if "setup: Setup(" in line), "")
        check("gemini" in setup, "the hub's setup uses Gemini: the key it found is the keyring's", setup[-300:])
        check("Add a voice" not in started.stdout + started.stderr, "with the keyring's key there is a voice: no Add a voice",
              (started.stdout + started.stderr)[-600:])
        check(KEY not in log.read_text(), "the key is in no log")
    finally:
        subprocess.run([str(daemon), "stop"], env=env, capture_output=True, timeout=60)
        subprocess.run(["secret-tool", "clear", "service", ITEM], capture_output=True, timeout=30)
    check(vendors.from_secret_service(ITEM) is None, "the key is removed from the keyring")
    print(json.dumps({"keyring": "ok"}))


if __name__ == "__main__":
    main()
