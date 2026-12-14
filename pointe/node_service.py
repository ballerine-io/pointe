"""Keep this machine's node running: a systemd user unit on Linux, a launch agent on a Mac. Usage:

  pointe node service install   start the node now, after a crash, and at each login (at boot too on Linux, with
                                lingering on: sudo loginctl enable-linger $USER)
  pointe node service remove    stop it and take the unit or agent out
  pointe node service status    whether it is installed and running

Without it, `pointe node join` starts the node once (bin/voice-node ensure), and nothing starts it again. The unit runs
`pointe node run`: the node in the foreground, through the `pointe` command, so `pointe update` keeps it pointing at the
version that is there. `pointe uninstall` takes it out (footprint.py).
"""

import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pointe import childenv  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LABEL = "io.ballerine.pointe.node"
UNIT = "pointe-node.service"


def unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / UNIT


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def command() -> str:
    """The `pointe` command the service runs: the link bin/link-pointe made, else this copy's own."""
    link = Path(os.environ.get("POINTE_LINK_DIR") or Path.home() / ".local" / "bin") / "pointe"
    return str(link if link.exists() else ROOT / "bin" / "pointe")


def _service_env() -> dict:
    """What the node needs to find its state and port, as this shell has them."""
    keep = ("CLAUDE_VOICE_STATE", "CLAUDE_VOICE_DAEMON_PORT")
    return {k: os.environ[k] for k in keep if os.environ.get(k)}


def unit_text() -> str:
    env = "".join(f'Environment="{k}={v}"\n' for k, v in sorted(_service_env().items()))
    return ("[Unit]\nDescription=Pointe node: this machine's sessions on your Pointe hub\nAfter=network-online.target\n\n"
            f"[Service]\nExecStart={command()} node run\n{env}Restart=on-failure\n"
            # a plain kill is a clean end to systemd; a stop asked of systemd is never started again
            "RestartForceExitStatus=SIGTERM\nRestartSec=5\n\n"
            "[Install]\nWantedBy=default.target\n")


def agent_plist() -> bytes:
    # Again after a failure, not after a clean end: `voice-node run` ends with 0 on what starting again cannot fix.
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": [command(), "node", "run"], "RunAtLoad": True,
                           "KeepAlive": {"SuccessfulExit": False}, "EnvironmentVariables": _service_env(),
                           "ThrottleInterval": 5})


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _ok(run, *args) -> bool:
    try:
        return run(list(args), capture_output=True, text=True, timeout=30, env=childenv.child_env()).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def install(run=subprocess.run, platform: str = sys.platform) -> str:
    """The sentence to print. RuntimeError, with what to do, when this machine has no service manager to use."""
    if platform == "darwin":
        path = agent_path()
        _write(path, agent_plist())
        domain = f"gui/{os.getuid()}"
        if _ok(run, "launchctl", "bootout", f"{domain}/{LABEL}"):  # an older copy of the agent was loaded
            for _ in range(20):  # bootout returns before launchd lets go of the label: bootstrap then fails
                if not _ok(run, "launchctl", "print", f"{domain}/{LABEL}"):
                    break
                time.sleep(0.25)
        if not _ok(run, "launchctl", "bootstrap", domain, str(path)):
            raise RuntimeError(f"launchd did not load {path}: run launchctl bootstrap {domain} {path}")
        return f"The node runs now, and again after a crash or at login (launch agent {LABEL})."
    if not shutil.which("systemctl") or not _ok(run, "systemctl", "--user", "show-environment"):
        raise RuntimeError("no systemd user session here (a container, or a login without one): the node runs until the "
                           "machine restarts; start it again with pointe node join's ensure, or run it under your own "
                           "supervisor as: pointe node run")
    path = unit_path()
    _write(path, unit_text().encode())
    if not (_ok(run, "systemctl", "--user", "daemon-reload")
            and _ok(run, "systemctl", "--user", "enable", "--now", UNIT)):
        raise RuntimeError(f"systemd did not start {UNIT}: systemctl --user status {UNIT}")
    user = os.environ.get("USER") or ""
    lingers = _ok(run, "sh", "-c", f'loginctl show-user "{user}" -p Linger 2>/dev/null | grep -qx Linger=yes')
    boot = "" if lingers else (" It starts at your login; for it to start at boot with nobody logged in: "
                               "sudo loginctl enable-linger $USER")
    return f"The node runs now, and again after a crash ({UNIT}).{boot}"


def remove(run=subprocess.run, platform: str = sys.platform) -> str:
    if platform == "darwin":
        _ok(run, "launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}")
        agent_path().unlink(missing_ok=True)
        return "The node's launch agent is removed; the node stops."
    if shutil.which("systemctl"):
        _ok(run, "systemctl", "--user", "disable", "--now", UNIT)
    unit_path().unlink(missing_ok=True)
    if shutil.which("systemctl"):
        _ok(run, "systemctl", "--user", "daemon-reload")
    return f"{UNIT} is removed; the node stops."


def status(run=subprocess.run, platform: str = sys.platform) -> str:
    if platform == "darwin":
        if not agent_path().exists():
            return "No node service: pointe node service install"
        up = _ok(run, "launchctl", "print", f"gui/{os.getuid()}/{LABEL}")
        return f"Launch agent {LABEL}: {'loaded' if up else 'not loaded'}."
    if not unit_path().exists():
        return "No node service: pointe node service install"
    up = _ok(run, "systemctl", "--user", "is-active", "--quiet", UNIT)
    return f"{UNIT}: {'running' if up else 'not running'}."


def main(argv: list[str]) -> None:
    what = argv[0] if argv else "status"
    try:
        print({"install": install, "remove": remove, "status": status}[what]())
    except KeyError:
        raise SystemExit(__doc__.strip())
    except RuntimeError as e:
        raise SystemExit(f"Not installed: {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
