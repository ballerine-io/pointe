"""Put this folder on PYTHONPATH and a Python process, and every Python child that inherits it, refuses to start the
system's secret tools (macOS `security`, Linux `secret-tool`, `osascript`): the start raises PermissionError before the
tool runs, and the attempt, with its stack, is appended to $POINTE_NO_KEYCHAIN_LOG as a JSON line. For a script or rig
that runs Pointe's code outside pytest (tests/test_no_keychain_outside_pytest.py). An audit hook, so nothing in the
process can take it off, and it sees every way Python starts a program (subprocess, asyncio, os.exec*, os.posix_spawn*,
os.spawn*, os.system)."""

import json
import os
import re
import sys
import traceback

TOOLS = ("security", "secret-tool", "osascript")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")


def in_a_line(tools) -> re.Pattern:
    """One of them as a word in a shell's command line (`sh -c "security find-generic-password ..."`, os.system)."""
    return re.compile(r"(?:^|[\s;&|()`'\"/=])(?:" + "|".join(map(re.escape, tools)) + r")(?:$|[\s;&|)`'\"])")


IN_A_LINE = in_a_line(TOOLS)


def _words(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, bytes, os.PathLike)):
        return [os.fsdecode(value)]
    return [os.fsdecode(v) for v in value]


def _started(event: str, args: tuple) -> list[str] | None:
    """The program and arguments a start would run, or None for an event that starts nothing."""
    if event == "subprocess.Popen":  # (executable, args, cwd, env)
        return _words(args[0]) + _words(args[1])
    if event in ("os.exec", "os.posix_spawn"):  # (path, args, env)
        return _words(args[0]) + _words(args[1])
    if event == "os.spawn":  # (mode, path, args, env)
        return _words(args[1]) + _words(args[2])
    if event == "os.system":  # (command,): run by the shell
        return ["/bin/sh", "-c", *_words(args[0])]
    return None


def refused(words: list[str], also: tuple = ()) -> bool:
    """The program or any argument is one of the tools (`env security ...` too), or a shell's line names one. `also`:
    more programs refused the same way (tests/fuzz/fuzz_rig.py: no page, no speech)."""
    tools, line = (TOOLS, IN_A_LINE) if not also else ((*TOOLS, *also), in_a_line((*TOOLS, *also)))
    if any(os.path.basename(w) in tools for w in words):
        return True
    return bool(words) and os.path.basename(words[0]) in SHELLS and any(line.search(w) for w in words[1:])


def _shown(words: list[str]) -> list[str]:
    """The words a log may keep: a value after -w or -X (`add-generic-password -w <secret>`) is never written."""
    return [("<hidden>" if before in ("-w", "-X") else w) for before, w in zip(["", *words], words)][:6]


def _hook(event: str, args: tuple) -> None:
    words = _started(event, args)
    if not words or not refused(words):
        return
    log = os.environ.get("POINTE_NO_KEYCHAIN_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"event": event, "argv": _shown(words), "stack": traceback.format_stack()[:-1]}) + "\n")
    raise PermissionError(f"refused: {event} {_shown(words)[:3]} (tests/no_keychain)")


if __name__ != "no_keychain_rules":  # loaded under that name for its rules alone (tests/fuzz/fuzz_rig.py): no hook
    sys.addaudithook(_hook)
