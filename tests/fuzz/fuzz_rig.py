"""The daemon the listener fuzzer attacks: daemon.py's app (every route, every guard, the TLS listener) with its voice
replaced and its keys made up, as tests/join_hub.py runs it. Nothing here reaches a Keychain, a keyring, a dialog or a
vendor, even for a request that got in with the token:

- an audit hook refuses the Keychain, keyring, dialog, page and sound tools by any path and any way of starting them
  (tests/no_keychain's rules, plus RIG_ONLY), and any `pointe key|setup|restart`: pointe runs /usr/bin/osascript and
  /usr/bin/security itself, from a shell no hook in this process sees;
- daemon._run_on_the_mac, the only way the daemon starts those (/voice/key, /voice/setup), is replaced, and bin/pointe
  is a path to nothing;
- the key lookups answer a made-up key or nothing, and a call that got in runs a stand-in that says nothing.

Each refusal is a JSON line in $POINTE_NO_KEYCHAIN_LOG: a clean run leaves none. Its route table goes to
<state>/fuzz-routes.json for the fuzzer.

    python -I tests/fuzz/fuzz_rig.py <port>      with CLAUDE_VOICE_STATE and CLAUDE_VOICE_TLS_PORT set (listener_fuzz.Daemon)
"""

import importlib.util
import json
import os
import re
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIVE = {"7860", "7443"}
RIG_ONLY = ("open", "say", "afplay")  # no page, no speech, no sound either
POINTE_RUNS = ("key", "setup", "restart")  # a Keychain write, a setup that reads keys, a daemon no hook is in
NOWHERE = Path("/nonexistent-pointe-fuzz-rig")  # every stand-in path: had a refusal failed, nothing would run
POINTE_IN_A_LINE = re.compile(r"(?:^|[\s;&|()`'\"/=])pointe['\"]?\s+['\"]?(?:key|setup|restart)\b")


def _rules():
    """tests/no_keychain's rules, loaded under a name that installs no hook of its own."""
    spec = importlib.util.spec_from_file_location("no_keychain_rules", ROOT / "tests" / "no_keychain" / "sitecustomize.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RULES = _rules()


def refused(words: list[str]) -> bool:
    if RULES.refused(words, also=RIG_ONLY):
        return True
    if any(os.path.basename(a) == "pointe" and b in POINTE_RUNS for a, b in zip(words, words[1:])):
        return True
    return bool(words) and os.path.basename(words[0]) in RULES.SHELLS and any(POINTE_IN_A_LINE.search(w) for w in words[1:])


def _record(log, event: str, argv) -> None:
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"event": event, "argv": argv, "stack": traceback.format_stack()[:-2]}) + "\n")


def stand_ins(log) -> dict:
    """The daemon's attributes the rig replaces: its way of running bin/pointe on the Mac, and bin/pointe itself."""
    def run_on_the_mac(*commands: list[str]) -> None:
        _record(log, "_run_on_the_mac", [[str(part) for part in cmd] for cmd in commands])
        raise PermissionError("refused: daemon._run_on_the_mac in the fuzz rig")

    return {"_run_on_the_mac": run_on_the_mac, "POINTE_CLI": NOWHERE / "bin" / "pointe"}


def arm_daemon(daemon, log) -> None:
    for name, value in stand_ins(log).items():
        setattr(daemon, name, value)


SELF_CHECK = str(NOWHERE / "security")  # refused, and not recorded: the start that shows the hook is on


def arm_process(log) -> None:
    """Every start in this process, by any path (subprocess, asyncio, os.exec*, os.posix_spawn*, os.spawn*, os.system),
    goes through refused(): a refused one raises PermissionError before anything runs. Nothing can take the hook off."""
    def hook(event: str, args: tuple) -> None:
        words = RULES._started(event, args)
        if words and refused(words):
            if words[0] != SELF_CHECK:
                _record(log, event, RULES._shown(words))
            raise PermissionError(f"refused: {event} {RULES._shown(words)[:3]} (tests/fuzz/fuzz_rig.py)")

    sys.addaudithook(hook)


def armed() -> bool:
    import subprocess

    try:
        subprocess.run([SELF_CHECK], capture_output=True)
    except PermissionError:
        return True
    except OSError:
        return False
    return False


async def no_call(transport) -> None:
    """daemon.run_call's place: nothing speaks, nothing reaches a vendor. The fuzzer never holds a secret, so reaching
    this is itself a finding (an accepted /voice/call or /voice/phone)."""
    print("fuzz rig: a call reached run_call", file=sys.stderr, flush=True)


def main() -> None:
    state = Path(os.environ["CLAUDE_VOICE_STATE"])
    assert ".claude-voice" not in str(state) and ".pointe" not in str(state), "never the owner's state"
    assert sys.argv[1] not in LIVE and os.environ.get("CLAUDE_VOICE_TLS_PORT") not in LIVE | {None}, "never the owner's ports"
    log = os.environ.get("POINTE_NO_KEYCHAIN_LOG") or str(state / "refused.jsonl")
    arm_process(log)
    if not armed():
        sys.exit("fuzz rig: the start guard is not on")
    sys.path[0:0] = [str(ROOT), str(HERE)]

    from pointe import vendors

    vendors._stored = lambda vendor, keep=True: f"made-up-{vendor}-key"  # these keys reach nothing
    vendors.from_store = lambda name, timeout=5: None
    from pointe import harnesses; import pointe.harnesses.claude_code

    harnesses.claude_code.ROSTER = False
    harnesses.claude_code.DEFAULT_HOME = state / "claude-home"
    harnesses.claude_code.MANAGED_SETTINGS = state / "managed-settings.json"
    from pointe import mac

    mac.SYSTEM = False
    from pointe import sinks

    sinks.SYSTEM = False  # no sink's Keychain item, no post to ntfy, Telegram or a webhook
    from pointe import daemon
    from pointe import harnesses; import pointe.harnesses.agent

    harnesses.agent.DEVICE = lambda _agent: None  # agent_routes pointed it at the Keychain
    harnesses.agent.DEVICE_TOKEN = lambda _agent: None
    harnesses.agent.KEEP_DEVICE_TOKEN = lambda _agent, _record: None
    daemon.COPY_SESSIONS = False
    arm_daemon(daemon, log)
    daemon.run_call = no_call
    daemon.PREFS.update(dict.fromkeys(daemon.labs.KEYS, True), by="pointe")  # the Labs routes' handlers too

    import listener_fuzz
    from dataclasses import asdict

    (state / "fuzz-routes.json").write_text(json.dumps([asdict(r) for r in listener_fuzz.routes_of(daemon.app)]))
    sys.argv = ["daemon.py", "--port", sys.argv[1]]
    daemon.main()


if __name__ == "__main__":
    main()
