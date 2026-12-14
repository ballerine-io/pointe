"""pointe service: keep Pointe running, so the phone reaches this machine after a log out, a crash or a reboot.

    pointe service install      Linux: a systemd user unit, pointe.service, that runs `pointe serve`, starts it with
                                your user's systemd and again 30 s after it dies; enabled now
    pointe service uninstall    stop it and remove the unit (everything install added)
    pointe service status       whether it is on and running, whether it starts at boot (lingering), and where the
                                service finds its keys

On a Mac the Mac app's launch agent does this (docs/design/mac-login-item.md): status shows it; install and uninstall
say where its switch is. docs/keep-running.md is the guide.

The unit runs only the default state folder and port, as the Mac's launch agent does; `voice-daemon ensure` starts
Pointe through it while it is enabled, so systemd is the one parent. Install never turns on lingering (a decision for
the machine's owner, and one an administrator may have to make): it says the command. No key is ever in the unit, its
command line or this output: the service reads the key file (keyfile.py) or the login keyring, as any start does.

Standard library only, and Python 3.9, like footprint and uninstall: it runs on the system's python3.
"""
from __future__ import annotations

import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # run with python -I
from pointe import childenv  # noqa: E402
from pointe import keyfile  # noqa: E402

UNIT = "pointe.service"
MARK = "# Written by Pointe (pointe service install)"  # how a unit Pointe wrote is told: never touch another
LINK_MARK = "# Written by Pointe (bin/link-pointe)"  # footprint.LINK_MARK: the command the unit runs
LAUNCH_AGENT = "io.ballerine.pointe.daemon"  # footprint.LAUNCH_AGENT, the Mac app's KeepRunning.label
DEFAULT_PORT = "7860"
RESTART_SECS = 30  # as the Mac's ThrottleInterval: a port taken or no network at boot is tried again, never in a tight loop
SHOW = ("LoadState", "ActiveState", "SubState", "UnitFileState", "MainPID", "NRestarts", "ExecMainStatus", "Result")


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def user() -> str:
    return pwd.getpwuid(os.getuid()).pw_name


def link() -> Path:
    """~/.local/bin/pointe, where bin/link-pointe writes it: the newest installed Pointe's own command."""
    return Path(os.environ.get("POINTE_LINK_DIR") or home() / ".local" / "bin") / "pointe"


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or home() / ".config") / "systemd" / "user"


def unit_path() -> Path:
    return unit_dir() / UNIT


def wants_link() -> Path:
    """What `systemctl --user enable` makes for WantedBy=default.target."""
    return unit_dir() / "default.target.wants" / UNIT


def ours(path: Path) -> bool:
    try:
        return path.read_text().startswith(MARK)
    except (OSError, UnicodeDecodeError):
        return False


def _word(text: str, exec_line: bool = False) -> str:
    """One word of a unit file, in double quotes: systemd's own escapes, `%` as a specifier and, on an Exec line, `$`
    as a variable doubled so each stays itself."""
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"' + (text.replace("$", "$$") if exec_line else text) + '"'


def clean_path(value: str) -> str:
    """The PATH for the unit: the absolute folders of `value`, once each, in order. systemd starts user services with a
    short PATH of its own; this one lets a session Pointe starts find claude, codex and opencode where this shell does."""
    seen: list[str] = []
    for folder in value.split(":"):
        if folder.startswith("/") and folder.isprintable() and folder not in seen:
            seen.append(folder)
    return ":".join(seen)


def unit_text(command: Path, path_env: str) -> str:
    """The unit. `serve` exits 0 when stopped on purpose or when a retry cannot help (no key, a node), non-zero when the
    daemon died: Restart=on-failure means exactly that (bin/voice-daemon). KillMode=process: a stop ends serve, which
    ends the daemon, and nothing else; the Claude Code sessions Pointe started in tmux live in this unit's cgroup and
    must outlive a restart of Pointe."""
    return f"""{MARK}. pointe service uninstall removes it.
# Keeps Pointe running for this account (docs/keep-running.md). It holds no key: Pointe reads its keys itself.
[Unit]
Description=Pointe, a voice for your coding agents
ConditionPathExists={str(command).replace('%', '%%')}

[Service]
Type=simple
Environment={_word("PATH=" + clean_path(path_env))}
ExecStart={_word(str(command), exec_line=True)} serve
ExecStop={_word(str(command), exec_line=True)} stop
Restart=on-failure
RestartSec={RESTART_SECS}
KillMode=process
TimeoutStopSec=60

[Install]
WantedBy=default.target
"""


def default_instance() -> str | None:
    """Why this Pointe cannot be the service, or None. The unit runs the default state folder and port only, and a hub:
    a node's `pointe serve` exits at once (bin/voice-daemon), so its unit would say it runs while nothing does."""
    folder = home() / ".claude-voice"
    if (folder / "role").is_file() and (folder / "role").read_text(errors="replace").strip() == "node" \
            or '"hub"' in _text(folder / "node.json"):
        return ("this computer is a node: its sessions join the hub's voice, and pointe service keeps a hub running. "
                "On a node, /pointe:voice or pointe restart starts it")
    state = os.environ.get("CLAUDE_VOICE_STATE")
    if state and os.path.realpath(state) != os.path.realpath(home() / ".claude-voice"):
        return f"this Pointe has a state folder of its own (CLAUDE_VOICE_STATE={state}); the service runs ~/.claude-voice only"
    port = os.environ.get("CLAUDE_VOICE_DAEMON_PORT")
    if port and port != DEFAULT_PORT:
        return f"this Pointe has a port of its own (CLAUDE_VOICE_DAEMON_PORT={port}); the service runs port {DEFAULT_PORT} only"
    return None


def _text(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def _run(*command: str, timeout: float = 90) -> subprocess.CompletedProcess | None:
    """A command with no key in its environment; None when it is missing or does not answer in time."""
    try:
        return subprocess.run(list(command), capture_output=True, text=True, timeout=timeout, env=childenv.child_env())
    except (OSError, subprocess.TimeoutExpired):
        return None


def systemctl(*args: str, timeout: float = 90) -> subprocess.CompletedProcess | None:
    if shutil.which("systemctl") is None:
        return None
    return _run("systemctl", "--user", *args, timeout=timeout)


def parse_show(text: str) -> dict[str, str]:
    """`systemctl show`'s `Name=value` lines."""
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def show() -> dict[str, str]:
    got = systemctl("show", UNIT, *(f"--property={p}" for p in SHOW))
    return parse_show(got.stdout) if got is not None and got.returncode == 0 else {}


def manager() -> str | None:
    """Why systemd's user manager cannot run the unit, or None when it answers."""
    if shutil.which("systemctl") is None:
        return "this machine has no systemctl: pointe service needs systemd. Run pointe serve under your own supervisor"
    got = systemctl("show", "--property=Version", timeout=30)
    if got is not None and got.returncode == 0:
        return None
    if not os.environ.get("XDG_RUNTIME_DIR"):
        return ("systemd's user manager does not answer, and XDG_RUNTIME_DIR is not set (a shell from su or sudo has "
                "none): log in as this user directly (a desktop login or SSH), then run this again")
    return ("systemd's user manager does not answer (systemctl --user). A container or WSL without systemd has none: run "
            "pointe serve under your own supervisor there")


def parse_linger(text: str) -> str | None:
    """loginctl's answer, `yes` or `Linger=yes`, as yes or no."""
    value = text.strip().split("=", 1)[-1].strip()
    return value if value in ("yes", "no") else None


def linger() -> str | None:
    """Whether systemd starts this user's manager at boot and keeps it after the last log out: yes, no, or None when
    loginctl cannot tell."""
    if shutil.which("loginctl") is None:
        return None
    got = _run("loginctl", "show-user", user(), "--property=Linger", "--value", timeout=30)
    if got is None:
        return None
    if got.returncode != 0:  # "not logged in or lingering": no manager kept for this user, so no lingering
        return "no" if "lingering" in (got.stderr or "") else None
    return parse_linger(got.stdout)


def parse_launchctl(text: str) -> dict[str, str]:
    """The top-level `name = value` lines of `launchctl print` for a job: state, pid, runs, last exit code."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("\t") and not line.startswith("\t\t") and " = " in line:
            name, value = line.strip().split(" = ", 1)
            found.setdefault(name, value.strip())
    return found


def _tilde(path: Path) -> str:
    text, here = str(path), str(home())
    return "~" + text[len(here):] if text == here or text.startswith(here + "/") else text


def key_lines(lingers: str | None) -> list[str]:
    """Where the service will find its keys, by name only."""
    file = keyfile.path()
    found, why = keyfile.read(file)
    if why is not None:
        return [f"Keys: {_tilde(file)} is not read: {why}."]
    if found:
        return [f"Keys: {_tilde(file)} (readable only by you) holds {', '.join(sorted(found))}."]
    nobody = ("With nobody logged in (after a reboot) the login keyring stays locked, so the service cannot read a key "
              "there: save it in the key file, readable only by you: pointe key <vendor> --file.")
    if lingers == "yes":
        return [f"Keys: no key file. {nobody}"]
    return ["Keys: from the login keyring while you are logged in. " + nobody]


def daemon_line() -> str:
    got = _run(str(ROOT / "bin" / "voice-daemon"), "status", timeout=30)
    said = got.stdout.strip() if got is not None and got.returncode == 0 else "unknown"
    return f"Pointe: {said}."


def linger_line(lingers: str | None) -> str:
    who = user()
    if lingers == "yes":
        return "At boot and after you log out: yes, lingering is on, so systemd starts it with nobody logged in."
    turn_on = (f"loginctl enable-linger {who} turns that on (where your account may not: sudo loginctl enable-linger "
               f"{who}). It is the machine owner's choice: your services then run with nobody logged in.")
    if lingers == "no":
        return f"At boot and after you log out: no, lingering is off, so it runs only while you are logged in. {turn_on}"
    return f"At boot and after you log out: unknown (loginctl did not say). {turn_on}"


def mac_status() -> tuple[bool, list[str]]:
    got = _run("launchctl", "print", f"gui/{os.getuid()}/{LAUNCH_AGENT}", timeout=30) if shutil.which("launchctl") else None
    if got is None or got.returncode != 0:
        return False, ["Keep Pointe running: off. On a Mac the Mac app keeps Pointe running: open Pointe, Settings, This "
                       "Mac, Keep Pointe running (docs/mac-app.md)."]
    job = parse_launchctl(got.stdout)
    state = job.get("state", "unknown")
    more = [f"pid {job['pid']}" if "pid" in job else "", f"started {job['runs']} times" if "runs" in job else "",
            f"last exit {job['last exit code']}" if job.get("last exit code") not in (None, "(never exited)") else ""]
    detail = ", ".join(m for m in more if m)
    return True, [f"Keep Pointe running: on. launchd runs the Mac app's launch agent {LAUNCH_AGENT}: {state}"
                  f"{', ' + detail if detail else ''}. Its switch: the Mac app, Settings, This Mac."]


def status() -> int:
    if sys.platform == "darwin":
        on, lines = mac_status()
        print("\n".join(lines + [daemon_line()]))
        return 0 if on else 1
    path = unit_path()
    if not path.exists():
        print(f"Keep Pointe running: off. No {UNIT} for this user: pointe service install adds it.")
        print(daemon_line())
        return 1
    if not ours(path):
        print(f"Keep Pointe running: unknown. {_tilde(path)} was not written by Pointe: pointe service leaves it alone.")
        return 1
    unit = show()
    if not unit:
        print(f"Keep Pointe running: installed ({_tilde(path)}), but systemd's user manager did not answer. "
              f"{manager() or ''}".rstrip())
        return 1
    enabled = unit.get("UnitFileState") == "enabled"
    active = f"{unit.get('ActiveState', 'unknown')} ({unit.get('SubState', 'unknown')})"
    more = [f"pid {unit['MainPID']}" if unit.get("MainPID", "0") != "0" else "",
            f"restarted {unit['NRestarts']} times" if unit.get("NRestarts", "0") != "0" else "",
            f"last exit {unit['ExecMainStatus']}" if unit.get("ExecMainStatus", "0") != "0" else ""]
    detail = ", ".join(m for m in more if m)
    lingers = linger()
    print(f"Keep Pointe running: {'on' if enabled else 'off (installed, not enabled)'}. systemd (your user) runs {UNIT}: "
          f"{active}{', ' + detail if detail else ''}.")
    print(linger_line(lingers))
    print("\n".join(key_lines(lingers)))
    print(daemon_line())
    return 0 if enabled else 1


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def install() -> int:
    if sys.platform == "darwin":
        on, lines = mac_status()
        print("On a Mac the Mac app keeps Pointe running: open Pointe, Settings, This Mac, Keep Pointe running.")
        print("\n".join(lines))
        return 0 if on else 1
    for why in (default_instance(), manager()):
        if why:
            print(f"Not installed: {why}.")
            return 1
    command = link()
    try:
        is_pointes = LINK_MARK in command.read_text()
    except (OSError, UnicodeDecodeError):
        is_pointes = False
    if not is_pointes:
        print(f"Not installed: {_tilde(command)} is not Pointe's command yet. Install Pointe first (install.sh, or "
              f"/pointe:setup), then run this again.")
        return 1
    path = unit_path()
    if path.exists() and not ours(path):
        print(f"Not installed: {_tilde(path)} exists and was not written by Pointe. Move it away, then run this again.")
        return 1
    _write(path, unit_text(command, os.environ.get("PATH", "")))
    for step in (("daemon-reload",), ("enable", "--now", UNIT)):
        got = systemctl(*step)
        if got is None or got.returncode != 0:
            said = (got.stderr or got.stdout).strip()[:300] if got is not None else "no answer"
            print(f"Wrote {_tilde(path)}, but systemctl --user {' '.join(step)} failed: {said}")
            return 1
    unit = show()
    print(f"Installed: {_tilde(path)}. systemd (your user) runs Pointe now, at each login, and again {RESTART_SECS} s "
          f"after it dies. pointe stop stops it until the next start; pointe service uninstall removes it.")
    print(f"Now: {unit.get('ActiveState', 'unknown')} ({unit.get('SubState', 'unknown')}).")
    lingers = linger()
    print(linger_line(lingers))
    print("\n".join(key_lines(lingers)))
    return 0


def _rmdir_empty(*folders: Path) -> None:
    """Each folder, innermost first, while it is empty: what install made to hold the unit. ~/.config itself stays."""
    for folder in folders:
        try:
            folder.rmdir()
        except FileNotFoundError:
            continue
        except OSError:
            return  # it holds something else, and so does its parent


def uninstall() -> int:
    """The unit wherever it is (pointe uninstall runs this when footprint finds one); the Mac app's agent is its own."""
    path = unit_path()
    if not path.exists() and not wants_link().is_symlink():
        if sys.platform == "darwin":
            on, lines = mac_status()
            if not on:
                print("Nothing to remove: Keep Pointe running is off on this Mac.")
                return 0
            print("On a Mac the Mac app keeps Pointe running: turn it off in Pointe, Settings, This Mac, Keep Pointe "
                  "running.")
            print("\n".join(lines))
            return 1
        print(f"Nothing to remove: no {UNIT} for this user.")
        return 0
    if path.exists() and not ours(path):
        print(f"Not removed: {_tilde(path)} was not written by Pointe.")
        return 1
    # Stopped through systemd: its ExecStop is pointe stop, so serve ends with 0 and nothing starts it again.
    got = systemctl("disable", "--now", UNIT)
    stopped = got is not None and got.returncode == 0
    for leftover in (wants_link(), path):  # what disable removes, and the unit: also when systemd did not answer
        if leftover.is_symlink() or leftover.exists():
            leftover.unlink()
    systemctl("daemon-reload")
    systemctl("reset-failed", UNIT)
    _rmdir_empty(wants_link().parent, unit_dir(), unit_dir().parent)
    print(f"Removed {UNIT}." + ("" if stopped else " systemd's user manager did not answer: if Pointe still runs, "
                                                  "pointe stop stops it."))
    print("Pointe no longer starts by itself: /pointe:voice, pointe open or pointe restart start it.")
    if linger() == "yes":
        print(f"Lingering stays on (pointe service never turned it on): loginctl disable-linger {user()} turns it off.")
    return 0


def main(argv: list[str]) -> int:
    commands = {"install": install, "uninstall": uninstall, "status": status}
    if len(argv) != 1 or argv[0] not in commands:
        print("usage: pointe service install | uninstall | status")
        return 2
    return commands[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
