"""The key file: a headless Linux hub's keys, for a box with no unlocked login keyring (a server, a hub kept running by
`pointe service install` that restarts with nobody logged in). docs/keep-running.md.

    ~/.config/pointe/keys.env      (XDG_CONFIG_HOME when set)

One `NAME=value` per line, as systemd's EnvironmentFile reads it: `GOOGLE_API_KEY=...`. Only the vendor key variables
(childenv.KEY_ENVS) are read; any other line is ignored. The file is read only when it is a plain file (not a link),
owned by this account, and neither it nor its folder can be read or changed by anybody else (0600 in a 0700 folder):
otherwise it is refused, with the reason, and no key in it is used. The values stay in the reading process's memory:
never in its environment, so nothing it starts inherits one. `pointe key <vendor> --file` writes it.

Standard library only, and Python 3.9: `pointe service` and `pointe uninstall` run on the system's python3.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run with python -I
from pointe import childenv  # noqa: E402

NAME = "keys.env"


def folder() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.environ.get("HOME") or os.path.expanduser("~"), ".config")
    return Path(config) / "pointe"


def path() -> Path:
    return folder() / NAME


def problem(file: Path | None = None) -> str | None:
    """Why the file may not be read, in words that hold no part of a key; None when it is safe, or not there."""
    file = file or path()
    try:
        st = os.lstat(file)
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"it cannot be read ({type(e).__name__})"
    if stat.S_ISLNK(st.st_mode):
        return "it is a link: Pointe reads only a plain file"
    if not stat.S_ISREG(st.st_mode):
        return "it is not a plain file"
    if st.st_uid != os.getuid():
        return "another account owns it"
    if st.st_mode & 0o077:
        return f"others can read or change it (mode {stat.S_IMODE(st.st_mode):o}): chmod 600 {file}"
    try:
        parent = os.stat(file.parent)
    except OSError:
        return "its folder cannot be read"
    if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        return f"others can change its folder: chmod 700 {file.parent}"
    return None


def parse(text: str) -> dict[str, str]:
    """The vendor key variables in the text: `NAME=value`, `export NAME=value`, a value in matching quotes. Blank lines,
    `#` comments and any other name are skipped."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name in childenv.KEY_ENVS and value:
            found[name] = value
    return found


def read(file: Path | None = None) -> tuple[dict[str, str], str | None]:
    """(the keys in the file, why it was refused). A refused or missing file gives no keys."""
    file = file or path()
    why = problem(file)
    if why is not None:
        return {}, why
    try:
        return parse(file.read_text()), None
    except FileNotFoundError:
        return {}, None
    except (OSError, UnicodeDecodeError) as e:
        return {}, f"it cannot be read ({type(e).__name__})"


def names(file: Path | None = None) -> list[str]:
    """The variables the file holds, never their values: what `pointe service status` says."""
    return sorted(read(file)[0])


def save(name: str, secret: str, file: Path | None = None) -> str | None:
    """`name=secret` into the file, the other lines kept, then read back. None when the file gives back exactly
    `secret`, else why not, in words that hold no part of it. The folder is made 0700 and the file written 0600 beside
    it and renamed over it, so no moment exists when it is readable by others or half written."""
    if name not in childenv.KEY_ENVS:
        return f"{name} is not a key variable"
    if not (secret.isascii() and secret.isprintable()) or any(c in secret for c in " \"'#\\"):
        return "it has a character no key has (a space, a quote, a line break or one outside plain ASCII)"
    file = file or path()
    if (why := problem(file)) is not None:
        return why
    try:
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(file.parent, 0o700)
        try:
            old = file.read_text().splitlines()
        except FileNotFoundError:
            old = ["# Pointe's keys (pointe key <vendor> --file). Readable only by you; pointe uninstall deletes it."]
        lines = [line for line in old if parse(line).keys() != {name}] + [f"{name}={secret}"]
        tmp = file.with_name(f".{NAME}.{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w") as out:
                out.write("\n".join(lines) + "\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, file)
        finally:
            if tmp.exists():
                tmp.unlink()
    except OSError as e:
        return f"it could not be written ({type(e).__name__})"
    saved, why = read(file)
    if why is not None:
        return why
    if saved.get(name) != secret:
        return "the file gave back a different key from the one pasted"
    return None
