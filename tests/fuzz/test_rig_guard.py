"""The fuzz rig's guard (tests/fuzz/fuzz_rig.py): what the daemon it runs may never start, whatever request gets in.

The daemon's own way to the Keychain is not a tool it names: /voice/key and /voice/setup hand `bin/pointe key|setup|restart`
to `/bin/sh -c` (daemon._run_on_the_mac), and pointe then runs /usr/bin/osascript and /usr/bin/security itself, out of
reach of any hook in the daemon. So the rig replaces that function, points bin/pointe at nothing, and refuses the shell
line too. Every program named here is a path to nothing: had a refusal failed, nothing would have run."""

import json
import shlex
import subprocess
import sys
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[0:0] = [str(HERE)]
import fuzz_rig as rig  # noqa: E402

NOWHERE = "/nonexistent-pointe-fuzz"
POINTE = f"{NOWHERE}/plug in/bin/pointe"  # a space, as a real checkout's path may have: shlex quotes it


def daemon_line(*commands: list[str]) -> list[str]:
    """What daemon._run_on_the_mac starts, built as it builds it."""
    script = " && ".join(" ".join(shlex.quote(part) for part in cmd) for cmd in commands)
    return ["/bin/sh", "-c", f"( {script} ) >/dev/null 2>&1 </dev/null &"]


REFUSED = {
    "a keychain tool by its absolute path": [f"{NOWHERE}/usr/bin/security", "find-generic-password", "-s", "x"],
    "a keychain tool as an argument, absolute": ["env", f"{NOWHERE}/usr/bin/security", "dump-keychain"],
    "a keychain tool in a shell line": ["/bin/sh", "-c", "true && security add-generic-password -s x"],
    "a dialog tool in a shell line, absolute": ["/bin/bash", "-c", f"( {NOWHERE}/usr/bin/osascript -e 1 )"],
    "pointe key, as the daemon starts it": daemon_line([POINTE, "key", "gemini"]),
    "pointe setup then restart, as the daemon starts it": daemon_line([POINTE, "setup", "two"], [POINTE, "restart"]),
    "pointe restart, run directly": [POINTE, "restart"],
    "pointe key, found on the PATH": ["pointe", "key", "openai"],
    "a page opened in the browser": ["open", "https://example.invalid"],
    "the Mac speaking": [f"{NOWHERE}/usr/bin/say", "hello"],
    "a sound played from a shell line": ["/bin/zsh", "-c", f"afplay {NOWHERE}/x.wav"],
}
ALLOWED = {
    "git": ["git", "status"],
    "a shell line naming none of them": ["/bin/sh", "-c", "echo pointe is fine"],
    "pointe asked for its status": [POINTE, "status"],
    "a shell line asking pointe for its version": ["/bin/sh", "-c", f"{shlex.quote(POINTE)} --version"],
}


@pytest.mark.parametrize("words", REFUSED.values(), ids=REFUSED.keys())
def test_the_rig_refuses(words):
    assert rig.refused(words)


@pytest.mark.parametrize("words", ALLOWED.values(), ids=ALLOWED.keys())
def test_the_rig_lets_through(words):
    assert not rig.refused(words)


def test_the_daemons_mac_commands_are_replaced_and_point_at_nothing(tmp_path):
    log = tmp_path / "refused.jsonl"
    stand_ins = rig.stand_ins(log)
    assert set(stand_ins) == {"_run_on_the_mac", "POINTE_CLI"}
    assert not Path(stand_ins["POINTE_CLI"]).exists() and Path(stand_ins["POINTE_CLI"]).name == "pointe"
    with pytest.raises(PermissionError):
        stand_ins["_run_on_the_mac"]([str(stand_ins["POINTE_CLI"]), "setup", "free"], [str(stand_ins["POINTE_CLI"]), "restart"])
    (entry,) = [json.loads(line) for line in log.read_text().splitlines()]
    assert entry["event"] == "_run_on_the_mac" and entry["argv"][0][1:] == ["setup", "free"]


def test_the_rig_installs_its_stand_ins_on_the_daemon(tmp_path, monkeypatch):
    fake = types.SimpleNamespace(_run_on_the_mac=lambda *c: pytest.fail("the real one ran"), POINTE_CLI=Path("/x/bin/pointe"))
    rig.arm_daemon(fake, tmp_path / "refused.jsonl")
    with pytest.raises(PermissionError):
        fake._run_on_the_mac(["/x/bin/pointe", "key", "gemini"])
    assert not fake.POINTE_CLI.exists()


def test_the_rig_knows_whether_its_hook_is_on():
    """The rig checks it at start (fuzz_rig.main): a rig started without its hook ends before it serves."""
    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import fuzz_rig as rig; print(rig.armed()); rig.arm_process(None); print(rig.armed())"
    got = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert got.stdout.split() == ["False", "True"], got.stdout + got.stderr[-2000:]


def test_in_a_process_of_its_own_the_hook_refuses_every_way_of_starting_and_records_each(tmp_path):
    """The rig's hook, as the rig installs it, in a child: subprocess, a shell string, os.system, os.posix_spawn and
    asyncio. The child is told nothing else: a refusal that failed would run a program at a path that does not exist."""
    log = tmp_path / "refused.jsonl"
    line = daemon_line([POINTE, "setup", "free"], [POINTE, "restart"])
    code = f"""
import asyncio, os, subprocess, sys
sys.path.insert(0, {str(HERE)!r})
import fuzz_rig as rig
rig.arm_process({str(log)!r})
refused = 0
def start(run):
    global refused
    try:
        run()
    except PermissionError:
        refused += 1
start(lambda: subprocess.run({line!r}))
start(lambda: subprocess.run({line[2]!r}, shell=True))
start(lambda: os.system({f"{NOWHERE}/usr/bin/security find-generic-password"!r}))
start(lambda: os.posix_spawn({f"{NOWHERE}/usr/bin/osascript"!r}, ["osascript"], os.environ))
start(lambda: asyncio.run(asyncio.create_subprocess_exec({POINTE!r}, "key", "gemini")))
print("refused", refused)
subprocess.run(["true"], check=True)
print("others start")
"""
    got = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert "refused 5" in got.stdout and "others start" in got.stdout, got.stdout + got.stderr[-2000:]
    assert len(log.read_text().splitlines()) == 5
