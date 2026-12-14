"""pointe alias: a short command that starts Claude Code, written to the shell's startup file. With Join every Claude Code
session on (auto_join.py) that session is on Pointe from its start, so the shortcut needs nothing but `claude "$@"`.
`claude` itself is never redefined.

    pointe alias install [--name NAME]   add NAME() { claude "$@"; } (cc by default) to ~/.zshrc or ~/.bashrc
    pointe alias remove                  take it out again
    pointe alias status                  whether it is there, and under which name

`cc` is the C compiler's name on most Macs (/usr/bin/cc). A shell function only shadows it where you type it: build
tools run cc through their own non-interactive shell, which does not read these files. Still, install warns when
/usr/bin/cc exists and asks, at a terminal, whether to use cl instead. Standard library only.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BEGIN = "# >>> pointe alias >>>"
END = "# <<< pointe alias <<<"
NOTE = "# Added by `pointe alias install`: starts Claude Code, joined to Pointe. `pointe alias remove` takes it out."
DEFAULT, OTHER = "cc", "cl"
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,15}")
_BLOCK = re.compile(rf"\n?{re.escape(BEGIN)}\n.*?{re.escape(END)}\n?", re.S)
COMPILER = Path("/usr/bin/cc")


def rc_file(env=os.environ) -> Path | None:
    """The interactive shell's startup file: zsh ~/.zshrc (or $ZDOTDIR/.zshrc), bash ~/.bashrc. None for another shell.
    Bash takes ~/.bash_profile only when it is there already and does not source ~/.bashrc (login shells, as a Mac's
    Terminal opens, read it alone). Never a new ~/.bash_profile: it would hide ~/.profile, which on Ubuntu puts
    ~/.local/bin on PATH and sources ~/.bashrc."""
    shell = os.path.basename(env.get("SHELL", ""))
    home = Path(env.get("HOME") or Path.home())
    if shell == "zsh":
        return Path(env.get("ZDOTDIR") or home) / ".zshrc"
    if shell == "bash":
        try:
            login = (home / ".bash_profile").read_text(errors="replace")
        except OSError:
            return home / ".bashrc"
        return home / (".bashrc" if ".bashrc" in login else ".bash_profile")
    return None


def block(name: str) -> str:
    return f"{BEGIN}\n{NOTE}\n{name}() {{ claude \"$@\"; }}\n{END}\n"


def installed(text: str) -> str | None:
    """The shortcut's name, when the file has Pointe's block."""
    found = _BLOCK.search(text)
    m = found and re.search(r"^([A-Za-z][A-Za-z0-9_-]*)\(\) \{ claude", found.group(0), re.M)
    return m.group(1) if m else None


def _write(rc: Path, text: str) -> None:
    """In place of the file a symlink points to (a dotfiles repository), keeping its mode."""
    real = rc.resolve()
    tmp = real.with_name(real.name + ".pointe-tmp")
    tmp.write_text(text)
    if real.exists():
        os.chmod(tmp, real.stat().st_mode & 0o7777)
    os.replace(tmp, real)


def with_block(text: str, name: str) -> str:
    """The file with exactly one block, for `name`: added at the end, or put in place of the one there."""
    rest = _BLOCK.sub("\n", text) if _BLOCK.search(text) else text
    rest = rest.rstrip("\n")
    return (rest + "\n\n" if rest else "") + block(name)


def without_block(text: str) -> str:
    rest = _BLOCK.sub("\n", text)
    return rest.rstrip("\n") + "\n" if rest.strip() else ""


def _say(line: str = "") -> None:
    print(line, flush=True)


def _choose(asked: str | None, compiler: bool, ask) -> str | None:
    if asked:
        return asked
    if not compiler:
        return DEFAULT
    _say(f"Note: {COMPILER} is the C compiler. A cc shortcut hides it where you type cc in a terminal (builds are not "
         f"affected: they do not read your shell's startup file).")
    if ask is None:
        _say(f"Using cc. For {OTHER} instead: pointe alias install --name {OTHER}")
        return DEFAULT
    answer = ask(f"Name the shortcut cc or {OTHER}? [cc/{OTHER}] ").strip().lower() or DEFAULT
    return answer if answer in (DEFAULT, OTHER) else None


def install(name: str | None = None, env=os.environ, ask=None, compiler: bool | None = None) -> int:
    rc = rc_file(env)
    shell = os.path.basename(env.get("SHELL", "")) or "your shell"
    chosen = _choose(name, COMPILER.exists() if compiler is None else compiler, ask)
    if chosen is None:
        _say(f"Not added: choose cc or {OTHER}.")
        return 2
    if not _NAME.fullmatch(chosen) or chosen == "claude":
        _say(f"Not added: {chosen!r} cannot be the shortcut (letters, digits, - or _, and never claude itself).")
        return 2
    line = block(chosen).splitlines()[2]
    if rc is None:
        _say(f"Pointe adds the shortcut for zsh and bash; {shell} is neither. Add this to its startup file yourself:\n\n  {line}\n")
        return 1
    text = rc.read_text() if rc.exists() else ""
    was = installed(text)
    if was == chosen:
        _say(f"ok       {rc} has it already: {line}")
        return 0
    _write(rc, with_block(text, chosen))
    _say(f"{'Replaced' if was else 'Added'} in {rc}:\n\n{block(chosen)}")
    _say(f"Open a new terminal (or run: source {rc}), then type {chosen} to start Claude Code. pointe alias remove takes it out.")
    if not _auto_join_on(env):
        _say("Join every Claude Code session is off, so a session started this way does not join Pointe by itself: "
             "pointe auto-join on, or /pointe:voice in the session.")
    return 0


def remove(env=os.environ) -> int:
    rc = rc_file(env)
    text = rc.read_text() if rc and rc.exists() else ""
    if rc is None or installed(text) is None:
        _say(f"No Pointe shortcut in {rc or 'a zsh or bash startup file'}: nothing to remove.")
        return 0
    _write(rc, without_block(text))
    _say(f"Removed the Pointe shortcut from {rc}. Open a new terminal for it to take effect.")
    return 0


def status(env=os.environ) -> int:
    rc = rc_file(env)
    name = installed(rc.read_text()) if rc and rc.exists() else None
    _say(f"The Pointe shortcut is {name}, in {rc}." if name else "No Pointe shortcut. pointe alias install adds cc.")
    return 0


def _auto_join_on(env) -> bool:
    import json

    state = Path(env.get("CLAUDE_VOICE_STATE") or Path(env.get("HOME") or Path.home()) / ".claude-voice")
    try:
        return json.loads((state / "prefs.json").read_text()).get("sessions.auto_join", True) is not False
    except (OSError, ValueError, AttributeError):
        return True  # the default


def main(argv: list[str]) -> int:
    what, rest = (argv[0], argv[1:]) if argv else ("status", [])
    if what == "install":
        name = None
        if rest[:1] == ["--name"] and len(rest) == 2:
            name = rest[1]
        elif rest:
            _say("usage: pointe alias install [--name NAME]")
            return 2
        terminal = sys.stdin.isatty() and sys.stdout.isatty()
        return install(name, ask=input if terminal else None)
    if what in ("remove", "status") and not rest:
        return remove() if what == "remove" else status()
    _say("usage: pointe alias install [--name NAME] | remove | status")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
