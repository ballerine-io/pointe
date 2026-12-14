"""Files in Pointe's state folder that hold a secret (a token, a key), written so no other user can read one and no
reader sees one half written. phones.json, nodes.json and people.json also have two writers, the daemon and `pointe
pair rotate` or `off` in a terminal: each writes them under `locked`, and the daemon only over the file it last read
(`write_if_unchanged`), so a save never puts back what a sign-out just removed."""

import contextlib
import fcntl
import os
from pathlib import Path

LOCK = ".state.lock"


def write_private(path: Path, text: str) -> None:
    """Temp and replace, 0600 from the first byte, whatever the umask. The temp file's name is this process's own, so
    two writers never share one."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)  # a temp file left by a crash keeps its mode through O_CREAT
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def signature(path: Path) -> tuple | None:
    """Which file is there now: inode, change time and size, or None for none."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


@contextlib.contextmanager
def locked(state_dir: Path):
    """The state folder's one writers' lock, held across a read, a compare and a replace. A writer holds it for
    milliseconds."""
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)  # `pointe pair off` on a machine never set up
    fd = os.open(state_dir / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # the lock goes with it


def write_if_unchanged(path: Path, text: str, seen: tuple | None) -> tuple | None:
    """`path` replaced with `text` (write_private), under the lock, only while it is still the file last read (`seen`,
    its signature). The new file's signature; None when another writer changed it since: theirs stands."""
    with locked(path.parent):
        if signature(path) != seen:
            return None
        write_private(path, text)
        return signature(path)
